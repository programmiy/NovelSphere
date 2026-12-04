"""
LANOVEL Translation Router
Coordinates translation requests, quota reset boundaries, and translation CRUD endpoints.
Underlying translation engine, RPM management, and recovery mechanisms are modularized in server.services.
"""

import datetime
import json
import logging
import re
import threading
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
import requests
from sqlalchemy import func, text
from sqlalchemy.orm import Session

from server.database import get_db
from server.models import ExcludedSentence, Translation, TranslationTrash
from server.notifications import notify_api_error
from server.quota import (
    is_us_dst,
    get_quota_reset_hour,
    get_next_quota_reset_dt,
    get_current_quota_window_start_ts,
)
from server.rule_classifier import (
    is_pure_punctuation_only,
    restore_brackets,
)
from server.settings import settings

# --- Modularized Services Re-exports for Backward Compatibility ---
from server.services.rpm_manager import (
    _CALL_TIMESTAMPS,  # noqa: F401
    _EPISODE_RECORDS,  # noqa: F401
    _RPM_LOCK,  # noqa: F401
    _record_call_timestamp,  # noqa: F401
    calculate_episode_adaptive_delay,
    get_current_rpm,
    get_recent_episode_count,
    proactive_rpm_rest,  # noqa: F401
    recycle_gemini_session,  # noqa: F401
    record_episode_translation,
)
from server.services.translation_engine import (
    TRANSLATION_SYSTEM_INSTRUCTION,  # noqa: F401
    TranslationItemInput,
    _build_translation_prompt,
    call_gemini_api,
    is_safety_blocked,
    parse_translation_response,
    post_process_translated_text,
    process_repeated_chars,
    strip_html_hallucinations,
)
from server.services.translation_recovery import (
    _recover_verbatim_items,
    _translate_sub_batch_with_safety_split,
    handle_verbatim_cleanup_items,
)
from server.services.hdtrans_service import is_hdtrans_available, translate_paragraphs

router = APIRouter()
logger = logging.getLogger(__name__)

# --- Global State for Quota Reset Stop Condition ---
class _QuotaStopState:
    """
    일일 쿼터 초기화(16시/17시) 정각 도달 시 안전 중단 플래그를 스레드 안전하게 관리하는 상태 컨테이너.
    서머타임 시작(3월) 및 해제(11월) 전환일에도 정확한 리셋 타임스탬프 기준으로 정각 진입 시 1회 중단합니다.
    """
    BURST_GUARD_SECONDS = 3

    def __init__(self):
        self.lock = threading.Lock()
        self._target_reset_ts = 0
        self._armed = False
        self._last_triggered_ts = 0
        self._last_triggered_url = ""

    def check_and_update(self, now: datetime.datetime, next_reset_dt: datetime.datetime, url: str = "") -> bool:
        """
        현재 시각과 다음 리셋 정각 시각(next_reset_dt)을 비교하여 정각 중단 여부를 반환합니다.
        - 리셋 시각 1시간 전 이내에 번역 중이면 무장(_armed = True).
        - 정각 도달 시 get_next_quota_reset_dt(now)가 익일 리셋 시각으로 넘어가더라도,
          이미 무장된 이전 타깃(_target_reset_ts) 돌파 여부를 먼저 판별하여 최초 1회 중단(True) 반환 후 무장 해제.
        - 정각 중단 직후 BURST_GUARD_SECONDS(3초) 이내에 동일 URL로 재진입하는 이중 초기화 요청도 함께 차단합니다.
        """
        now_ts = int(now.timestamp())
        reset_ts = int(next_reset_dt.timestamp())
        normalized_url = (url or "").split('#')[0].strip()

        with self.lock:
            # 0. 정각 중단 발동 직후 짧은 버스트 구간(3초 이내) 동일 URL 이중 요청 차단
            if (
                normalized_url
                and self._last_triggered_ts > 0
                and self._last_triggered_url == normalized_url
                and 0 <= (now_ts - self._last_triggered_ts) <= self.BURST_GUARD_SECONDS
            ):
                return True

            # 1. 이미 무장된 타깃 리셋 시각(_target_reset_ts)에 도달(정각~10분 이내)한 경우:
            #    next_reset_dt가 익일 정각으로 바뀌더라도 덮어쓰기 전에 즉시 1회 중단 발동 후 무장 해제
            if self._armed and self._target_reset_ts > 0:
                if self._target_reset_ts <= now_ts < (self._target_reset_ts + 600):
                    self._armed = False
                    self._target_reset_ts = reset_ts
                    self._last_triggered_ts = now_ts
                    self._last_triggered_url = normalized_url
                    return True
                if now_ts >= (self._target_reset_ts + 600) or now_ts < (self._target_reset_ts - 3600):
                    self._armed = False

            if self._target_reset_ts != reset_ts:
                self._target_reset_ts = reset_ts
                self._armed = False

            # 2. 리셋 60분 전부터 리셋 직전까지 번역 중이면 무장
            if (reset_ts - 3600) <= now_ts < reset_ts:
                self._armed = True
            elif now_ts < (reset_ts - 3600) or now_ts >= (reset_ts + 600):
                self._armed = False

            # 3. 무장된 상태에서 정각 타임스탬프 도달 시 즉시 1회 중단 발동
            if self._armed and now_ts >= reset_ts:
                self._armed = False
                self._last_triggered_ts = now_ts
                self._last_triggered_url = normalized_url
                return True
        return False

    def reset(self):
        with self.lock:
            self._target_reset_ts = 0
            self._armed = False
            self._last_triggered_ts = 0
            self._last_triggered_url = ""

_stop_state = _QuotaStopState()

# Backward compatibility aliases (외부에서 직접 참조하는 코드가 있을 경우를 위해 유지)
_stop_lock = _stop_state.lock



# --- Pydantic Request Models ---
class TranslateRequest(BaseModel):
    items: List[TranslationItemInput]
    url: str
    is_retranslation: Optional[bool] = False
    model: Optional[str] = None
    force_hdtrans: Optional[bool] = False


class ExcludeRequest(BaseModel):
    ids: Optional[List[int]] = []
    url: Optional[str] = None
    originals: Optional[List[str]] = []


class RestoreExcludedItem(BaseModel):
    pid: Optional[str] = None
    original: str
    translated: Optional[str] = None
    timestamp: Optional[int] = None
    folderName: Optional[str] = None
    title: Optional[str] = None
    toc_sort_order: Optional[int] = None


class RestoreExcludedRequest(BaseModel):
    url: str
    originals: Optional[List[str]] = None
    items: Optional[List[RestoreExcludedItem]] = None


class RestoreExcludedByIdsRequest(BaseModel):
    ids: List[int]


class FindReplaceRequest(BaseModel):
    find_text: str
    replace_text: Optional[str] = ""
    condition_text: Optional[str] = None
    folder_scope: Optional[str] = None
    folder: Optional[str] = None
    use_regex: Optional[bool] = False
    case_sensitive: Optional[bool] = False
    target_ids: Optional[List[int]] = None


class UpdateTitleRequest(BaseModel):
    url: str
    title: str


# --- Helper Functions ---
def _get_excluded_sentences_for_url(url: str, db: Session) -> set:
    """특정 URL에 대해 제외 처리된 원문 문장 세트를 반환합니다."""
    excluded_originals = {
        item.original
        for item in db.query(ExcludedSentence).filter(ExcludedSentence.url == url).all()
    }
    return excluded_originals



def _build_translate_response(final_translations: list) -> dict:
    """번역 결과 목록에 실시간 RPM 및 Zone 상태를 동봉하여 클라이언트 HUD에 피드백을 제공합니다."""
    rpm = get_current_rpm(60.0)
    recent_episodes = get_recent_episode_count(300.0)
    turbo_delay_s = calculate_episode_adaptive_delay(recent_episodes, is_turbo=True)
    if rpm >= 12 or (recent_episodes >= 7 and rpm >= 9) or (recent_episodes >= 4 and rpm >= 11):
        zone = "red"
    elif rpm >= 9 or (recent_episodes >= 4 and rpm >= 7):
        zone = "yellow"
    else:
        zone = "green"
    return {
        "translations": final_translations,
        "recommended_turbo_delay_ms": int(round(turbo_delay_s * 1000)),
        "rpm_status": {
            "current_rpm": rpm,
            "recent_episodes_5m": recent_episodes,
            "zone": zone,
            "recommended_turbo_delay": turbo_delay_s,
        }
    }


def _post_process_translated_text(item_text: str, raw_trans: str) -> tuple:
    """
    번역문 공통 후처리: 화살표 분리 → HTML 환각 태그 제거 → 반복문자 제거 → 괄호복원 → 품질분류.
    반환: (processed_text: str, is_verbatim: bool, verbatim_cat: str | None)
    """
    return post_process_translated_text(item_text, raw_trans)


# --- API Endpoints ---
@router.post(
    "/translate",
    tags=["Translation"],
    summary="텍스트 번역",
    description="Gemini API를 호출하여 텍스트를 번역합니다. ID 기반 매칭과 재시도 로직으로 안정성을 높였습니다."
)
def translate_texts(req: TranslateRequest, db: Session = Depends(get_db)):
    now = datetime.datetime.now()
    next_reset_dt = get_next_quota_reset_dt(now)
    # URL에서 #lanovel_review 등 해시를 완벽히 제거하여 정규화
    clean_url = (req.url or "").split('#')[0].strip()
    req.url = clean_url

    # --- Quota Reset Boundary-Crossing Logic (Thread-safe via _QuotaStopState) ---
    if _stop_state.check_and_update(now, next_reset_dt, url=clean_url):
        cutoff_hour = get_quota_reset_hour(now)
        display_hour = cutoff_hour if cutoff_hour <= 12 else cutoff_hour - 12
        logger.critical(f"초기화 시간(오후 {display_hour}시)이 되어, 이전에 시작된 자동 번역 프로세스를 중지합니다.")
        raise HTTPException(
            status_code=503,
            detail=f"오후 {display_hour}시(쿼터 초기화 시간)가 되어 자동 번역을 중지합니다. 새로고침 후 다시 시도해주세요."
        )

    # 최근 회차 번역 슬라이딩 윈도우에 회차 기록 (과열 방지용 속도 추적)
    if clean_url:
        record_episode_translation(clean_url)

    translatable_items = [item for item in req.items if item.id != 'tagCount']

    if translatable_items:
        excluded_originals = _get_excluded_sentences_for_url(clean_url, db)
        items_to_translate = [item for item in translatable_items if item.text not in excluded_originals]
    else:
        items_to_translate = []

    if not items_to_translate:
        return _build_translate_response([
            {"id": item.id, "original": item.text, "translated": item.text} for item in req.items
        ])

    # 순수 문장부호/기호 문장(「……」 등)은 Gemini API 호출 없이 원문 그대로 즉시 반환(Fast-path)
    fast_pass_results = {}
    actual_items_to_translate = []
    for item in items_to_translate:
        if is_pure_punctuation_only(item.text):
            fast_pass_results[str(item.id)] = {
                "id": item.id,
                "original": item.text,
                "translated": item.text,
                "censored": False,
                "verbatim": False,
                "verbatim_category": None
            }
        else:
            actual_items_to_translate.append(item)

    if not actual_items_to_translate:
        return _build_translate_response([
            fast_pass_results.get(
                str(item.id),
                {"id": item.id, "original": item.text, "translated": item.text, "censored": False, "verbatim": False, "verbatim_category": None}
            )
            for item in req.items
        ])

    items_to_translate = actual_items_to_translate

    from server.services.glossary_context_service import (
        resolve_folder_name_for_url,
        extract_matching_glossary,
    )
    resolved_folder_name = resolve_folder_name_for_url(db, clean_url)

    # ⚡ [hdTrans 오프라인 직접 번역 가드: force_hdtrans 또는 모델이 hdtrans인 경우]
    # 마지막 번역 꾸러미 이후 발생하는 보완 번역이나 실패 재시도 시 Gemini API 쿼터 소모를 방지하기 위해
    # 로컬 hdTrans 오프라인 엔진으로 직접 초고속 번역을 수행합니다. (API 쿼터 소모 0건)
    if getattr(req, "force_hdtrans", False) or (req.model and "hdtrans" in req.model.lower()):
        if is_hdtrans_available():
            logger.info(
                f"[hdTrans 오프라인 직접 번역] {len(items_to_translate)}개 문장을 로컬 hdTrans 엔진으로 번역합니다. (Gemini API 쿼터 소모 0건)"
            )
            try:
                paragraphs = [it.text for it in items_to_translate]
                hd_translations = translate_paragraphs(paragraphs, folder_name=resolved_folder_name)
                translated_results = {}
                for it, trans in zip(items_to_translate, hd_translations, strict=False):
                    cleaned = strip_html_hallucinations(trans) or ""
                    cleaned = process_repeated_chars(cleaned)
                    cleaned = restore_brackets(it.text, cleaned)
                    translated_results[str(it.id)] = {
                        "id": it.id,
                        "original": it.text,
                        "translated": cleaned,
                        "censored": False,
                        "verbatim": False,
                        "verbatim_category": None,
                        "engine": "hdtrans"
                    }
                final_translations = []
                for item in req.items:
                    if str(item.id) in translated_results:
                        final_translations.append(translated_results[str(item.id)])
                    elif str(item.id) in fast_pass_results:
                        final_translations.append(fast_pass_results[str(item.id)])
                    else:
                        final_translations.append({
                            "id": item.id,
                            "original": item.text,
                            "translated": item.text,
                            "censored": False,
                            "verbatim": False,
                            "verbatim_category": None,
                            "engine": "hdtrans"
                        })
                return _build_translate_response(final_translations)
            except Exception as e:
                logger.error(f"[hdTrans 직접 번역 실패] {e}. Gemini API 호출로 폴백합니다.")
        else:
            logger.warning("[hdTrans 직접 번역 요청] 로컬 hdtrans.exe를 찾을 수 없어 Gemini API로 폴백합니다.")

    if not settings.gemini_api_key or "YOUR_GEMINI_API_KEY_HERE" in settings.gemini_api_key:
        raise HTTPException(status_code=500, detail="Gemini API 키가 설정되지 않았습니다. .env 파일을 확인해주세요.")

    selected_model = req.model or (settings.gemini_retranslation_model if req.is_retranslation else settings.gemini_default_model)
    logger.debug(f"Using Gemini Model: {selected_model} (is_retranslation={req.is_retranslation})")
    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent"

    glossary_entries = extract_matching_glossary(
        resolved_folder_name,
        [it.text for it in items_to_translate],
    )
    prompt = _build_translation_prompt(items_to_translate, glossary_entries=glossary_entries)
    logger.debug(f"Gemini API URL: {api_url}")
    logger.debug(f"Gemini API Prompt (first 500 chars): {prompt[:500]}...")

    # --- Manual Retry Logic ---
    data = None
    last_exception = None
    max_attempts = 5

    for attempt in range(max_attempts):
        try:
            data = call_gemini_api(api_url, prompt)
            break  # Success, exit loop
        except requests.exceptions.HTTPError as e:
            last_exception = e
            if e.response.status_code == 503:
                logger.error("503 Overload 에러가 발생하여 재시도 없이 즉시 실패 처리합니다. (RPM 소모 방지)")
                notify_api_error(
                    error_title="번역 API 과부하 (503)",
                    message="API 과부하(503)로 요청이 실패했습니다. RPM 한도를 확인하거나 잠시 후 다시 시도하세요.",
                    error_type="503 OVERLOAD",
                    url=req.url
                )
                raise HTTPException(status_code=503, detail="API 과부하(503) 에러입니다. RPM 소모 방지를 위해 재시도하지 않습니다.")

            logger.warning(f"HTTP 오류 발생 (시도 {attempt + 1}/{max_attempts}): {e}")
            if e.response.status_code == 429:
                notify_api_error(
                    error_title="번역 API 요청 한도 초과 (429)",
                    message="Gemini API 요청 한도를 초과했습니다. 잠시 후 다시 시도해주세요.",
                    error_type="429 RATE LIMIT",
                    url=req.url
                )
                raise HTTPException(status_code=429, detail="API 요청 한도 초과. 잠시 후 다시 시도해주세요.")

        except requests.exceptions.RequestException as e:
            last_exception = e
            logger.error(f"Gemini API 연결 오류 (시도 {attempt + 1}/{max_attempts}): {e}")

        except Exception as e:
            last_exception = e
            logger.error(f"예상치 못한 오류 발생 (시도 {attempt + 1}/{max_attempts}): {e}")
            raise HTTPException(status_code=500, detail=f"API 호출 중 예상치 못한 오류 발생: {e}")

        # Wait before retrying for non-503 errors
        if attempt < max_attempts - 1:
            wait_time = 2 ** attempt
            logger.info(f"API 오류. {wait_time}초 후 재시도합니다...")
            time.sleep(wait_time)

    # All retries failed
    if data is None:
        if last_exception:
            raise HTTPException(status_code=500, detail=f"Gemini API 요청 최종 실패 (재시도 후): {last_exception}")
        else:
            raise HTTPException(status_code=500, detail="알 수 없는 오류로 API 호출에 실패했습니다.")

    # --- Process Response ---
    try:
        blocked, block_reason = is_safety_blocked(data)
        if blocked:
            logger.warning(f"배치 번역이 차단되었습니다 ({block_reason}). 40초 대기 후 분할 번역을 시도합니다.")
            time.sleep(40)

            if len(items_to_translate) > 1:
                mid = len(items_to_translate) // 2
                first_half = items_to_translate[:mid]
                second_half = items_to_translate[mid:]

                censored_overload_state = {"consecutive_503": 0}
                res1, cens1 = _translate_sub_batch_with_safety_split(
                    first_half, api_url, wait_time_on_block=40, depth=1, overload_state=censored_overload_state
                )
                time.sleep(2.0)
                res2, cens2 = _translate_sub_batch_with_safety_split(
                    second_half, api_url, wait_time_on_block=40, depth=1, overload_state=censored_overload_state
                )

                translated_map = {**res1, **res2}
                censored_ids = cens1.union(cens2)
            else:
                # Fast-Fail on single item
                single_item = items_to_translate[0]
                logger.warning(
                    f"[검열 Fast-Fail] 단일 문장(ID: {single_item.id})에서 검열 발생 ({block_reason})."
                )
                if is_hdtrans_available():
                    logger.warning(
                        f"[hdTrans 대체 번역] 검열 발생한 단일 문장(ID: {single_item.id})을 hdTrans 엔진으로 대체 번역합니다."
                    )
                    try:
                        hd_texts = translate_paragraphs([single_item.text])
                        translated_map = {str(single_item.id): hd_texts[0]}
                        censored_ids = set()
                    except Exception as e:
                        logger.error(f"[hdTrans 대체 번역 실패] {e}. 기존 생략 처리로 폴백합니다.")
                        translated_map = {str(single_item.id): "[검열로 인해 번역 생략]"}
                        censored_ids = {str(single_item.id)}
                else:
                    translated_map = {str(single_item.id): "[검열로 인해 번역 생략]"}
                    censored_ids = {str(single_item.id)}

            # Prepare the results
            translated_results = {}
            verbatim_detected_items = []

            for item in items_to_translate:
                is_censored = str(item.id) in censored_ids or translated_map.get(str(item.id)) == "[검열로 인해 번역 생략]"
                raw_trans = translated_map.get(str(item.id))

                if raw_trans is None:
                    translated_text = ""
                else:
                    translated_text = raw_trans

                is_verbatim = False
                verbatim_cat = None
                if not is_censored and translated_text:
                    translated_text, is_verbatim, verbatim_cat = _post_process_translated_text(item.text, translated_text)
                    if is_verbatim:
                        logger.warning(f"[검열 분할 중 {verbatim_cat} 감지] ID: {item.id} -> 번역문을 즉시 삭제합니다.")
                        verbatim_detected_items.append({
                            "id": item.id,
                            "original": item.text,
                            "translated": translated_text,
                            "category": verbatim_cat
                        })
                        translated_text = ""

                translated_results[str(item.id)] = {
                    "id": item.id,
                    "original": item.text,
                    "translated": translated_text,
                    "censored": is_censored,
                    "verbatim": is_verbatim,
                    "verbatim_category": verbatim_cat
                }

            if verbatim_detected_items:
                verbatim_detected_items = _recover_verbatim_items(
                    verbatim_detected_items,
                    items_to_translate,
                    translated_results,
                    api_url
                )

            if verbatim_detected_items:
                handle_verbatim_cleanup_items(db, req.url, verbatim_detected_items)

            final_translations = []
            for item in req.items:
                if str(item.id) in translated_results:
                    final_translations.append(translated_results[str(item.id)])
                elif str(item.id) in fast_pass_results:
                    final_translations.append(fast_pass_results[str(item.id)])
                else:
                    final_translations.append({
                        "id": item.id,
                        "original": item.text,
                        "translated": "",
                        "censored": False,
                        "verbatim": False,
                        "verbatim_category": None
                    })

            return _build_translate_response(final_translations)

        raw_text = None
        if data.get('candidates') and isinstance(data['candidates'], list) and data['candidates']:
            candidate = data['candidates'][0]

            finish_reason = candidate.get('finishReason')
            if finish_reason and finish_reason != 'STOP':
                logger.warning(f"API finishReason이 '{finish_reason}'입니다. 분할 번역으로 복구를 시도합니다.")

            if candidate.get('content') and candidate['content'].get('parts') and isinstance(candidate['content']['parts'], list) and candidate['content']['parts']:
                raw_text = candidate['content']['parts'][0].get('text')

        if raw_text is None:
            logger.warning("API 응답에서 번역 텍스트를 추출할 수 없습니다. 분할 번역으로 자동 복구합니다.")
            if len(items_to_translate) > 1:
                mid = len(items_to_translate) // 2
                res1, cens1 = _translate_sub_batch_with_safety_split(items_to_translate[:mid], api_url, wait_time_on_block=2, depth=1)
                time.sleep(1.0)
                res2, cens2 = _translate_sub_batch_with_safety_split(items_to_translate[mid:], api_url, wait_time_on_block=2, depth=1)
                translated_map = {**res1, **res2}
            else:
                single_item = items_to_translate[0]
                translated_map = {str(single_item.id): ""}
        else:
            try:
                translated_map = parse_translation_response(raw_text)
            except Exception as parse_err:
                logger.warning(
                    f"배치 번역 파싱 실패 ({parse_err}). 원본: '{raw_text[:200]}...'. "
                    f"분할 번역(Safety/Resilience Split)으로 자동 복구합니다."
                )
                if len(items_to_translate) > 1:
                    mid = len(items_to_translate) // 2
                    res1, cens1 = _translate_sub_batch_with_safety_split(items_to_translate[:mid], api_url, wait_time_on_block=2, depth=1)
                    time.sleep(1.0)
                    res2, cens2 = _translate_sub_batch_with_safety_split(items_to_translate[mid:], api_url, wait_time_on_block=2, depth=1)
                    translated_map = {**res1, **res2}
                else:
                    single_item = items_to_translate[0]
                    logger.warning(f"[Fast-Fail] 단일 문장(ID: {single_item.id}) 파싱 실패로 빈 번역문으로 처리합니다.")
                    translated_map = {str(single_item.id): ""}

        translated_results = {}
        verbatim_detected_items = []

        for item in items_to_translate:
            raw_trans = translated_map.get(str(item.id))
            if raw_trans is None:
                translated_text = ""
            else:
                translated_text = raw_trans

            is_censored = False
            is_verbatim = False
            verbatim_cat = None
            if translated_text:
                translated_text, is_verbatim, verbatim_cat = _post_process_translated_text(item.text, translated_text)
                if is_verbatim:
                    logger.warning(f"[{verbatim_cat} 감지] ID: {item.id}, 원문: '{item.text[:40]}...' -> 번역문을 즉시 삭제합니다.")
                    verbatim_detected_items.append({
                        "id": item.id,
                        "original": item.text,
                        "translated": translated_text,
                        "category": verbatim_cat
                    })
                    translated_text = ""

            translated_results[str(item.id)] = {
                "id": item.id,
                "original": item.text,
                "translated": translated_text,
                "censored": is_censored,
                "verbatim": is_verbatim,
                "verbatim_category": verbatim_cat
            }

        # 원문 복붙/변형 항목이 있는 경우 단일 재시도 및 상위 모델 자동 복구 시도
        if verbatim_detected_items:
            verbatim_detected_items = _recover_verbatim_items(
                verbatim_detected_items,
                items_to_translate,
                translated_results,
                api_url
            )

        # 복구되지 않고 남은 원문 복붙/변형 항목은 즉시 삭제 및 알림 시스템으로 이전
        if verbatim_detected_items:
            handle_verbatim_cleanup_items(db, req.url, verbatim_detected_items)

        final_translations = []
        for item in req.items:
            if str(item.id) in translated_results:
                final_translations.append(translated_results[str(item.id)])
            elif str(item.id) in fast_pass_results:
                final_translations.append(fast_pass_results[str(item.id)])
            else:
                final_translations.append({
                    "id": item.id,
                    "original": item.text,
                    "translated": "",
                    "censored": False,
                    "verbatim": False,
                    "verbatim_category": None
                })

        return _build_translate_response(final_translations)

    except (KeyError, IndexError, json.JSONDecodeError) as e:
        error_detail = f"API 응답 처리 오류: {e}. Original response: '{data.get('candidates', 'N/A') if 'data' in locals() else 'Response not available'}'"
        raise HTTPException(status_code=500, detail=error_detail)


@router.get(
    "/excluded_sentences",
    tags=["Translation"],
    summary="제외된 문장 조회",
    description="특정 URL에 대해 제외된 모든 원문 텍스트 목록을 반환합니다."
)
def get_excluded_sentences(url: str, db: Session = Depends(get_db)):
    excluded_originals = _get_excluded_sentences_for_url(url, db)
    return {"excluded_texts": list(excluded_originals)}


@router.post(
    "/translations/exclude",
    tags=["Translation"],
    summary="번역 기록 제외",
    description="지정된 ID 또는 URL/원문 목록의 번역 기록을 제외 목록에 추가하고 휴지통에 보관 후 삭제합니다."
)
def exclude_translations(req: ExcludeRequest, db: Session = Depends(get_db)):
    excluded_count = 0
    now = int(time.time())
    batch_id = f"exclude_{int(now * 1000)}"
    deleted_url_pairs = set()

    # 1. ID 기반 제외 (기존 동작 100% 보존)
    if req.ids:
        for translation_id in req.ids:
            translation_to_exclude = db.query(Translation).filter(Translation.id == translation_id).first()
            if translation_to_exclude:
                if translation_to_exclude.url:
                    deleted_url_pairs.add((translation_to_exclude.url, translation_to_exclude.folderName))
                existing_excluded = db.query(ExcludedSentence).filter(
                    ExcludedSentence.url == translation_to_exclude.url,
                    ExcludedSentence.original == translation_to_exclude.original
                ).first()
                if not existing_excluded:
                    new_excluded = ExcludedSentence(
                        url=translation_to_exclude.url,
                        original=translation_to_exclude.original
                    )
                    db.add(new_excluded)

                trash_item = TranslationTrash(
                    original_translation_id=translation_to_exclude.id,
                    url=translation_to_exclude.url,
                    pid=translation_to_exclude.pid,
                    original=translation_to_exclude.original,
                    translated=translation_to_exclude.translated,
                    timestamp=translation_to_exclude.timestamp,
                    folderName=translation_to_exclude.folderName,
                    title=translation_to_exclude.title,
                    toc_sort_order=translation_to_exclude.toc_sort_order,
                    reason_category="excluded",
                    deleted_at=now,
                    cleanup_batch_id=batch_id
                )
                db.add(trash_item)
                db.delete(translation_to_exclude)
                excluded_count += 1

    # 2. URL + 원문 텍스트 목록 기반 제외 (미번역 문장 및 번역 완료 문장 모두 커버)
    if req.url and req.originals:
        clean_url = req.url.split('#')[0].strip()
        for original_text in req.originals:
            if not original_text or not original_text.strip():
                continue
            text = original_text.strip()
            # 2-1. ExcludedSentence 테이블에 등록
            existing_excluded = db.query(ExcludedSentence).filter(
                ExcludedSentence.url == clean_url,
                ExcludedSentence.original == text
            ).first()
            if not existing_excluded:
                new_excluded = ExcludedSentence(
                    url=clean_url,
                    original=text
                )
                db.add(new_excluded)

            # 2-2. translations 테이블에 이미 번역 레코드가 있다면 휴지통 보관 후 삭제
            active_translations = db.query(Translation).filter(
                Translation.url == clean_url,
                Translation.original == text
            ).all()
            for trans in active_translations:
                if trans.url:
                    deleted_url_pairs.add((trans.url, trans.folderName))
                trash_item = TranslationTrash(
                    original_translation_id=trans.id,
                    url=trans.url,
                    pid=trans.pid,
                    original=trans.original,
                    translated=trans.translated,
                    timestamp=trans.timestamp,
                    folderName=trans.folderName,
                    title=trans.title,
                    toc_sort_order=trans.toc_sort_order,
                    reason_category="excluded",
                    deleted_at=now,
                    cleanup_batch_id=batch_id
                )
                db.add(trash_item)
                db.delete(trans)
                excluded_count += 1

    if deleted_url_pairs:
        db.flush()
        from server.services.sync_mutation_helper import notify_chapter_paragraphs_deleted
        notify_chapter_paragraphs_deleted(db, deleted_url_pairs, now_ts=now)

    db.commit()
    if excluded_count > 0:
        from server.backup_utils import record_legitimate_deletion
        record_legitimate_deletion(excluded_count, reason="exclude_translation")
        from server.quota import invalidate_quota_cache
        invalidate_quota_cache()
    return {"message": f"{excluded_count}개의 항목이 제외 목록 및 휴지통에 안전하게 보관되었습니다."}


@router.post(
    "/translations/restore_excluded",
    tags=["Translation"],
    summary="제외된 번역 복원 (제외 해제)",
    description="제외 목록에서 원문을 제거하고, 휴지통 또는 전달된 번역 데이터를 바탕으로 translations 테이블로 복원합니다."
)
def restore_excluded(req: RestoreExcludedRequest, db: Session = Depends(get_db)):
    # 1. 대상 original 목록 확인
    target_originals = set(req.originals) if req.originals else set()
    if not target_originals and req.items:
        target_originals = {item.original for item in req.items}

    # 대상이 없으면 해당 URL의 모든 제외 항목 대상
    if not target_originals:
        excluded_rows = db.query(ExcludedSentence).filter(ExcludedSentence.url == req.url).all()
        target_originals = {row.original for row in excluded_rows}

    if not target_originals:
        return {"success": True, "restored_count": 0, "message": "복원할 제외 항목이 없습니다.", "restored_items": []}

    # 2. ExcludedSentence 테이블에서 삭제 (제외 해제)
    db.query(ExcludedSentence).filter(
        ExcludedSentence.url == req.url,
        ExcludedSentence.original.in_(list(target_originals))
    ).delete(synchronize_session=False)

    restored_items = []
    now = int(time.time())

    # 3-A. TranslationTrash에서 백업된 항목 복원
    trash_items = db.query(TranslationTrash).filter(
        TranslationTrash.url == req.url,
        TranslationTrash.original.in_(list(target_originals))
    ).all()

    restored_from_trash_originals = set()
    for trash in trash_items:
        existing = db.query(Translation).filter(
            Translation.url == trash.url,
            Translation.pid == trash.pid,
            Translation.original == trash.original
        ).first()

        if existing:
            existing.translated = trash.translated
            existing.timestamp = trash.timestamp or now
            if trash.folderName:
                existing.folderName = trash.folderName
            if trash.title:
                existing.title = trash.title
            if trash.toc_sort_order is not None:
                existing.toc_sort_order = trash.toc_sort_order
        else:
            new_t = Translation(
                url=trash.url,
                pid=trash.pid,
                original=trash.original,
                translated=trash.translated,
                timestamp=trash.timestamp or now,
                folderName=trash.folderName,
                title=trash.title,
                toc_sort_order=trash.toc_sort_order
            )
            db.add(new_t)

        restored_items.append({
            "pid": trash.pid,
            "original": trash.original,
            "translated": trash.translated,
            "timestamp": trash.timestamp or now
        })
        restored_from_trash_originals.add(trash.original)
        db.delete(trash)

    # 3-B. 만약 클라이언트가 items를 넘겨주었고 휴지통에 없던 항목이면 직접 복원
    if req.items:
        for item in req.items:
            if item.original in restored_from_trash_originals:
                continue
            if item.original not in target_originals:
                continue

            existing = db.query(Translation).filter(
                Translation.url == req.url,
                Translation.pid == item.pid,
                Translation.original == item.original
            ).first()

            if existing:
                if item.translated:
                    existing.translated = item.translated
                existing.timestamp = item.timestamp or now
            else:
                new_t = Translation(
                    url=req.url,
                    pid=item.pid,
                    original=item.original,
                    translated=item.translated,
                    timestamp=item.timestamp or now,
                    folderName=item.folderName,
                    title=item.title,
                    toc_sort_order=item.toc_sort_order
                )
                db.add(new_t)

            restored_items.append({
                "pid": item.pid,
                "original": item.original,
                "translated": item.translated,
                "timestamp": item.timestamp or now
            })

    db.commit()
    return {
        "success": True,
        "restored_count": len(restored_items),
        "message": f"{len(restored_items)}개의 번역 항목이 정상 복원되었습니다.",
        "restored_items": restored_items
    }


@router.get(
    "/translations/excluded_details",
    tags=["Translation"],
    summary="제외된 문장 상세 정보 조회",
    description="특정 URL에 대해 제외된 문장들과 휴지통에 보관된 번역문 정보를 함께 조회합니다."
)
def get_excluded_details(url: str, db: Session = Depends(get_db)):
    excluded_rows = db.query(ExcludedSentence).filter(ExcludedSentence.url == url).all()
    if not excluded_rows:
        return {"url": url, "excluded_items": []}

    originals = [r.original for r in excluded_rows]
    trash_items = db.query(TranslationTrash).filter(
        TranslationTrash.url == url,
        TranslationTrash.original.in_(originals)
    ).all()
    trash_map = {t.original: t for t in trash_items}

    items = []
    for r in excluded_rows:
        t_match = trash_map.get(r.original)
        items.append({
            "id": r.id,
            "original": r.original,
            "pid": t_match.pid if t_match else None,
            "translated": t_match.translated if t_match else None,
            "deleted_at": t_match.deleted_at if t_match else None,
            "reason_category": t_match.reason_category if t_match else "excluded"
        })

    return {"url": url, "excluded_items": items}


@router.get(
    "/translations/excluded_list",
    tags=["Translation"],
    summary="전체 영구 제외 문장 목록 조회",
    description="ExcludedSentence 테이블의 제외 문장들을 작품·회차·휴지통 백업 정보와 결합해 전역 조회합니다."
)
def get_all_excluded_sentences(
    search: Optional[str] = Query(None, description="원문/번역문/소설/회차/URL 검색어"),
    folder: Optional[str] = Query(None, description="특정 소설 폴더 필터"),
    limit: int = Query(200, ge=1, le=1000, description="최대 반환 건수"),
    offset: int = Query(0, ge=0, description="오프셋"),
    db: Session = Depends(get_db),
):
    excluded_rows = db.query(ExcludedSentence).order_by(ExcludedSentence.id.desc()).all()
    if not excluded_rows:
        return {"total": 0, "items": []}

    unique_urls = list({r.url for r in excluded_rows if r.url})
    trash_map = {}
    url_folder_map = {}
    url_title_map = {}

    chunk_size = 900
    for i in range(0, len(unique_urls), chunk_size):
        chunk = unique_urls[i:i + chunk_size]
        trash_rows = (
            db.query(TranslationTrash)
            .filter(TranslationTrash.url.in_(chunk))
            .order_by(TranslationTrash.deleted_at.desc(), TranslationTrash.id.desc())
            .all()
        )
        for tr in trash_rows:
            k = (tr.url, tr.original)
            if k not in trash_map:
                trash_map[k] = tr
            if tr.url and tr.folderName and tr.folderName not in ("Unknown", "미분류") and tr.url not in url_folder_map:
                url_folder_map[tr.url] = tr.folderName
            if tr.url and tr.title and tr.url not in url_title_map:
                url_title_map[tr.url] = tr.title

        trans_meta_rows = (
            db.query(
                Translation.url,
                func.max(Translation.folderName).label("folderName"),
                func.max(Translation.title).label("title"),
            )
            .filter(Translation.url.in_(chunk))
            .group_by(Translation.url)
            .all()
        )
        for u, fn, ttl in trans_meta_rows:
            if u not in url_folder_map and fn and fn not in ("Unknown", "미분류"):
                url_folder_map[u] = fn
            if u not in url_title_map and ttl:
                url_title_map[u] = ttl

    clean_folder = (folder or "").strip()
    clean_search = (search or "").strip().lower()

    filtered = []
    for r in excluded_rows:
        tr = trash_map.get((r.url, r.original))
        resolved_folder = (
            tr.folderName if tr and tr.folderName and tr.folderName not in ("Unknown", "미분류")
            else url_folder_map.get(r.url)
        )
        resolved_title = (tr.title if tr and tr.title else url_title_map.get(r.url))

        if clean_folder:
            if clean_folder == "미분류":
                if resolved_folder:
                    continue
            elif resolved_folder != clean_folder:
                continue

        if clean_search:
            haystack = "\n".join([
                r.original or "",
                (tr.translated if tr and tr.translated else ""),
                resolved_folder or "",
                resolved_title or "",
                r.url or "",
            ]).lower()
            if clean_search not in haystack:
                continue

        filtered.append({
            "id": r.id,
            "url": r.url,
            "original": r.original,
            "pid": tr.pid if tr else None,
            "translated": tr.translated if tr else None,
            "folderName": resolved_folder,
            "title": resolved_title,
            "deleted_at": tr.deleted_at if tr else None,
            "reason_category": tr.reason_category if tr else "excluded",
            "cleanup_batch_id": tr.cleanup_batch_id if tr else None,
            "has_trash_backup": bool(tr),
        })

    return {
        "total": len(filtered),
        "items": filtered[offset:offset + limit],
    }


@router.post(
    "/translations/excluded/restore_by_ids",
    tags=["Translation"],
    summary="선택한 영구 제외 문장 ID 기반 복원",
    description="ExcludedSentence ID 목록을 기반으로 제외를 해제하고, 휴지통 백업이 존재하면 원래 번역 테이블로 복원합니다."
)
def restore_excluded_by_ids(req: RestoreExcludedByIdsRequest, db: Session = Depends(get_db)):
    if not req.ids:
        return {
            "success": True,
            "removed_excluded_count": 0,
            "restored_translation_count": 0,
            "message": "복원할 항목이 선택되지 않았습니다.",
        }

    excluded_rows = db.query(ExcludedSentence).filter(ExcludedSentence.id.in_(req.ids)).all()
    if not excluded_rows:
        return {
            "success": True,
            "removed_excluded_count": 0,
            "restored_translation_count": 0,
            "message": "일치하는 영구 제외 항목을 찾을 수 없습니다.",
        }

    target_pairs = {(r.url, r.original) for r in excluded_rows}
    target_urls = list({r.url for r in excluded_rows if r.url})
    now = int(time.time())

    url_to_folder = {}
    trash_rows = []
    if target_urls:
        valid_folders = db.query(Translation.url, Translation.folderName).filter(
            Translation.url.in_(target_urls),
            Translation.folderName.isnot(None),
            Translation.folderName != "",
            Translation.folderName != "Unknown",
            Translation.folderName != "미분류",
        ).all()
        for u, fn in valid_folders:
            if u not in url_to_folder and fn and fn.strip():
                url_to_folder[u] = fn.strip()

        trash_rows = (
            db.query(TranslationTrash)
            .filter(TranslationTrash.url.in_(target_urls))
            .order_by(TranslationTrash.deleted_at.desc(), TranslationTrash.id.desc())
            .all()
        )

    restored_translation_count = 0
    restored_pair_keys = set()
    for tr in trash_rows:
        pair_key = (tr.url, tr.original)
        if pair_key not in target_pairs:
            continue
        if pair_key in restored_pair_keys:
            db.delete(tr)
            continue

        inherited_folder = url_to_folder.get(tr.url) if tr.url else None
        target_folder = (
            tr.folderName.strip()
            if (tr.folderName and tr.folderName.strip() and tr.folderName.strip() not in ("Unknown", "미분류"))
            else inherited_folder
        )

        existing = db.query(Translation).filter(
            Translation.url == tr.url,
            Translation.pid == tr.pid,
            Translation.original == tr.original,
        ).first()

        if existing:
            existing.translated = tr.translated
            if not existing.timestamp:
                existing.timestamp = tr.timestamp or now
            existing.updated_at = now
            if target_folder:
                existing.folderName = target_folder
            if tr.title and not existing.title:
                existing.title = tr.title
            if tr.toc_sort_order is not None and existing.toc_sort_order is None:
                existing.toc_sort_order = tr.toc_sort_order
        else:
            db.add(Translation(
                url=tr.url,
                pid=tr.pid,
                original=tr.original,
                translated=tr.translated,
                timestamp=tr.timestamp or now,
                updated_at=now,
                folderName=target_folder,
                title=tr.title,
                toc_sort_order=tr.toc_sort_order,
            ))

        restored_pair_keys.add(pair_key)
        restored_translation_count += 1
        db.delete(tr)

    removed_excluded_count = 0
    for r in excluded_rows:
        db.delete(r)
        removed_excluded_count += 1

    db.commit()
    if restored_translation_count > 0:
        from server.quota import invalidate_quota_cache
        invalidate_quota_cache()

    return {
        "success": True,
        "removed_excluded_count": removed_excluded_count,
        "restored_translation_count": restored_translation_count,
        "message": f"제외 해제 {removed_excluded_count}건 (번역문 복원 {restored_translation_count}건) 완료되었습니다.",
    }


@router.post(
    "/translations/find_replace",
    tags=["Translation"],
    summary="찾아 바꾸기",
    description="모든 번역 기록의 번역된 텍스트에 대해 고성능 일괄 찾아 바꾸기를 수행합니다."
)
def find_replace_all(req: FindReplaceRequest, db: Session = Depends(get_db)):
    if not req.find_text:
        raise HTTPException(status_code=400, detail="찾을 텍스트를 입력해야 합니다.")

    replace_text = req.replace_text if req.replace_text is not None else ""
    flags = re.IGNORECASE if not req.case_sensitive else 0

    has_casing = req.find_text.lower() != req.find_text.upper()
    is_plain_exact = (not req.use_regex) and (req.case_sensitive or not has_casing)

    if req.use_regex:
        try:
            re.compile(req.find_text, flags=flags)
        except re.error as e:
            raise HTTPException(status_code=400, detail=f"유효하지 않은 정규식: {e}")
        pattern = f"(?i){req.find_text}" if not req.case_sensitive else req.find_text
    else:
        pattern = f"(?i){re.escape(req.find_text)}" if not req.case_sensitive else re.escape(req.find_text)

    # 1. SQL WHERE 조건절 및 파라미터 구성
    where_clauses = ["translated IS NOT NULL"]
    params = {
        "replace_text": replace_text
    }

    # 특정 ID 목록 타겟팅 (하단 일괄 작업 선택 항목 지원)
    from server.services.reviewed_service import reviewed_service
    if req.target_ids:
        safe_ids = [int(i) for i in req.target_ids]
        if safe_ids:
            # 타겟 ID 중 검수완료 항목 검사 (DISTINCT 축약 쿼리)
            id_check_sql = text(f"SELECT DISTINCT url, folderName FROM translations WHERE id IN ({','.join(str(i) for i in safe_ids)})")
            id_rows = db.execute(id_check_sql).fetchall()
            for r in id_rows:
                if reviewed_service.is_chapter_reviewed(r[0], r[1]) or (r[1] and reviewed_service.is_book_reviewed(r[1])):
                    raise HTTPException(
                        status_code=403,
                        detail=f"선택한 항목 중 검수 완료된 회차({r[0]})의 번역문이 포함되어 있어 일괄 치환을 수행할 수 없습니다."
                    )
            where_clauses.append(f"id IN ({','.join(str(i) for i in safe_ids)})")
        else:
            return {"message": "0개의 항목에서 내용을 교체했습니다."}

    # 폴더 범위 필터링 (인덱스를 탈 수 있도록 앞부분에 배치)
    eff_folder = req.folder_scope or req.folder
    if eff_folder and eff_folder != "__all__" and eff_folder != "__selected__":
        if reviewed_service.is_book_reviewed(eff_folder):
            raise HTTPException(
                status_code=403,
                detail=f"'{eff_folder}' 소설은 검수 완료(잠금)되어 있어 일괄 치환을 수행할 수 없습니다. 수정을 원하시면 먼저 검수완료를 해제해주세요."
            )
        where_clauses.append("folderName = :folder_scope")
        params["folder_scope"] = eff_folder
    elif not req.target_ids:
        # 전체 범위 치환 시 검수완료된 도서 및 회차는 자동 보호 (치환 대상에서 완벽 제외)
        reviewed_books = reviewed_service.get_reviewed_books()
        reviewed_chapters = reviewed_service.get_reviewed_chapters()
        if reviewed_books:
            book_phs = [f":rb_{i}" for i in range(len(reviewed_books))]
            where_clauses.append(f"(folderName IS NULL OR folderName NOT IN ({','.join(book_phs)}))")
            for i, b in enumerate(reviewed_books):
                params[f"rb_{i}"] = b
        if reviewed_chapters:
            chap_phs = [f":rc_{i}" for i in range(len(reviewed_chapters))]
            where_clauses.append(f"(url IS NULL OR url NOT IN ({','.join(chap_phs)}))")
            for i, c in enumerate(reviewed_chapters):
                params[f"rc_{i}"] = c

    # 원문 조건 필터링
    if req.condition_text:
        cond_has_casing = req.condition_text.lower() != req.condition_text.upper()
        if req.case_sensitive or not cond_has_casing:
            where_clauses.append("instr(original, :condition_text) > 0")
            params["condition_text"] = req.condition_text
        else:
            where_clauses.append("original REGEXP :condition_pattern")
            params["condition_pattern"] = f"(?i){re.escape(req.condition_text)}"

    # 대상 텍스트 매칭 조건 및 치환 함수 표현식
    if is_plain_exact:
        # 한글/기호/대소문자 일치 등 정규식이 불필요한 경우: C레벨 초고속 replace 및 instr
        where_clauses.append("instr(translated, :find_raw) > 0")
        params["find_raw"] = req.find_text
        replace_expr = "replace(translated, :find_raw, :replace_text)"
    elif not req.use_regex:
        # 영문 대소문자 미구분 단순 텍스트 치환: safe plain regex replace
        where_clauses.append("translated REGEXP :pattern")
        params["pattern"] = pattern
        replace_expr = "REGEXP_REPLACE_PLAIN(:pattern, :replace_text, translated)"
    else:
        # 정규식 치환
        where_clauses.append("translated REGEXP :pattern")
        params["pattern"] = pattern
        params["flags"] = int(flags)
        replace_expr = "REGEXP_REPLACE(:pattern, :replace_text, translated, :flags)"

    # 실제 내용이 변경되는 항목만 치환하고 카운트하도록 필터링
    where_clauses.append(f"translated != {replace_expr}")

    where_sql = " AND ".join(where_clauses)
    update_sql = f"""
        UPDATE translations
        SET translated = {replace_expr}
        WHERE {where_sql}
    """

    try:
        result = db.execute(text(update_sql), params)
        db.commit()
        updated_count = result.rowcount if result.rowcount is not None and result.rowcount >= 0 else 0
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"치환 처리 중 오류 발생: {e}")

    return {"message": f"{updated_count}개의 항목에서 내용을 교체했습니다."}


@router.post(
    "/translations/find_replace_count",
    tags=["Translation"],
    summary="찾아 바꾸기 대상 건수 미리보기 집계 (읽기 전용)",
    description="지연 로딩 관리자 UI에서 전체 DB를 대상으로 찾아 바꾸기 매칭 건수를 정확히 집계합니다."
)
def find_replace_count(req: FindReplaceRequest, db: Session = Depends(get_db)):
    if not req.find_text:
        return {"count": 0, "row_count": 0}

    flags = re.IGNORECASE if not req.case_sensitive else 0
    has_casing = req.find_text.lower() != req.find_text.upper()
    is_plain_exact = (not req.use_regex) and (req.case_sensitive or not has_casing)

    try:
        compiled = re.compile(req.find_text if req.use_regex else re.escape(req.find_text), flags=flags)
    except re.error as e:
        raise HTTPException(status_code=400, detail=f"유효하지 않은 정규식: {e}")

    pattern = (
        (f"(?i){req.find_text}" if not req.case_sensitive else req.find_text)
        if req.use_regex
        else (f"(?i){re.escape(req.find_text)}" if not req.case_sensitive else re.escape(req.find_text))
    )

    where_clauses = ["translated IS NOT NULL"]
    params = {}

    if req.target_ids:
        safe_ids = [int(i) for i in req.target_ids]
        if not safe_ids:
            return {"count": 0, "row_count": 0}
        where_clauses.append(f"id IN ({','.join(str(i) for i in safe_ids)})")

    eff_folder = req.folder_scope or req.folder
    if eff_folder and eff_folder != "__all__" and eff_folder != "__selected__":
        where_clauses.append("folderName = :folder_scope")
        params["folder_scope"] = eff_folder

    if req.condition_text:
        cond_has_casing = req.condition_text.lower() != req.condition_text.upper()
        if req.case_sensitive or not cond_has_casing:
            where_clauses.append("instr(original, :condition_text) > 0")
            params["condition_text"] = req.condition_text
        else:
            where_clauses.append("original REGEXP :condition_pattern")
            params["condition_pattern"] = f"(?i){re.escape(req.condition_text)}"

    if is_plain_exact:
        where_clauses.append("instr(translated, :find_raw) > 0")
        params["find_raw"] = req.find_text
    else:
        where_clauses.append("translated REGEXP :pattern")
        params["pattern"] = pattern

    where_sql = " AND ".join(where_clauses)
    rows = db.execute(text(f"SELECT translated FROM translations WHERE {where_sql}"), params).fetchall()

    total_matches = 0
    for (tr_text,) in rows:
        if not tr_text:
            continue
        if is_plain_exact:
            total_matches += tr_text.count(req.find_text)
        else:
            total_matches += len(compiled.findall(tr_text))

    return {"count": total_matches, "row_count": len(rows)}


@router.put(
    "/translations/url_title",
    tags=["Translation"],
    summary="URL에 대한 제목 업데이트",
    description="주어진 URL을 가진 모든 항목의 제목을 업데이트합니다."
)
def update_title_for_url(req: UpdateTitleRequest, db: Session = Depends(get_db)):
    updated_count = db.query(Translation).filter(Translation.url == req.url).update(
        {Translation.title: req.title}, synchronize_session=False
    )
    db.commit()
    return {"message": f"Title updated for {updated_count} entries for URL {req.url}."}


@router.get(
    "/api/translation_session_count",
    tags=["Translation"],
    summary="오늘 소설 번역 회차 수 조회",
    description="오늘(00:00 KST 기준) 해당 소설에서 번역 완료된 고유 회차(distinct URL) 수 및 전체 소설 번역 회차 수를 조회합니다."
)
def get_translation_session_count(
    url: Optional[str] = None,
    work_key: Optional[str] = None,
    novel_title: Optional[str] = None,
    db: Session = Depends(get_db)
):
    window_start_ts = get_current_quota_window_start_ts()
    cutoff_hour = get_quota_reset_hour()

    count = 0
    clean_url = (url or "").split("#")[0].strip()
    
    # URL 프리픽스 결정
    prefix = None
    if clean_url:
        k_match = re.search(r'(https?://kakuyomu\.jp/works/\d+)', clean_url)
        s_match = re.search(r'(https?://[^/]+\.syosetu\.com/n\w+)', clean_url)
        nu_match = re.search(r'(https?://novelup\.plus/story/\d+)', clean_url)
        h_match = re.search(r'(https?://syosetu\.org/novel/\d+)', clean_url)
        a_match = re.search(r'(https?://[^/]*alphapolis\.co\.jp/novel/\d+(?:/\d+)?)', clean_url)
        if k_match:
            prefix = k_match.group(1) + "%"
        elif s_match:
            prefix = s_match.group(1) + "%"
        elif nu_match:
            prefix = nu_match.group(1) + "%"
        elif h_match:
            prefix = h_match.group(1) + "%"
        elif a_match:
            alpha_id_match = re.search(r'alphapolis\.co\.jp/novel/(\d+/\d+)', clean_url)
            prefix = f"%alphapolis.co.jp/novel/{alpha_id_match.group(1)}%" if alpha_id_match else a_match.group(1) + "%"

    # work_key를 통한 프리픽스 보완
    if not prefix and work_key:
        if work_key.startswith("kakuyomu_"):
            prefix = f"https://kakuyomu.jp/works/{work_key.split('_')[1]}%"
        elif work_key.startswith("syosetu_"):
            prefix = f"%syosetu.com/{work_key.split('_')[1]}%"
        elif work_key.startswith("novelup_"):
            prefix = f"https://novelup.plus/story/{work_key.split('_')[1]}%"
        elif work_key.startswith("hameln_"):
            prefix = f"https://syosetu.org/novel/{work_key.split('_')[1]}%"
        elif work_key.startswith("alphapolis_"):
            parts = work_key.split("_")
            if len(parts) >= 3:
                prefix = f"%alphapolis.co.jp/novel/{parts[1]}/{parts[2]}%"
            else:
                prefix = f"%alphapolis.co.jp/novel/{parts[1]}%"

    # folderName 조회 (clean_url 또는 prefix로 등록된 folderName 탐색)
    folder_name = None
    if clean_url:
        row = db.execute(
            text("SELECT folderName FROM translations WHERE url = :u AND folderName IS NOT NULL AND folderName != '' LIMIT 1"),
            {"u": clean_url}
        ).fetchone()
        if row and row[0]:
            folder_name = row[0]

    if not folder_name and prefix:
        row = db.execute(
            text("SELECT folderName FROM translations WHERE url LIKE :prefix AND folderName IS NOT NULL AND folderName != '' LIMIT 1"),
            {"prefix": prefix}
        ).fetchone()
        if row and row[0]:
            folder_name = row[0]
            
    if not folder_name and novel_title and novel_title != "기본 소설":
        folder_name = novel_title

    # 해당 소설의 오늘(현재 쿼터 주기, 16시/17시 초기화 기준) 번역 회차 수 조회
    conditions = []
    params = {"ts": window_start_ts}

    if prefix:
        conditions.append("url LIKE :prefix")
        params["prefix"] = prefix
    if folder_name:
        conditions.append("folderName = :folder")
        params["folder"] = folder_name
    if clean_url and not prefix:
        conditions.append("url = :u")
        params["u"] = clean_url

    if conditions:
        where_clause = " OR ".join(conditions)
        count = db.execute(
            text(f"SELECT COUNT(DISTINCT url) FROM translations WHERE timestamp >= :ts AND ({where_clause})"),
            params
        ).scalar() or 0
    else:
        count = 0

    # 소설 불문 전체 고유 URL 현재 쿼터 주기(16시/17시 기준) 번역 회차 수
    total_today_count = db.execute(
        text("""
            SELECT COUNT(DISTINCT url) 
            FROM translations 
            WHERE timestamp >= :ts 
              AND (folderName IS NULL OR folderName NOT IN (SELECT folderName FROM manual_translation_novels))
        """),
        {"ts": window_start_ts}
    ).scalar() or 0

    # 요청된 소설이 검열/초벌 소설인 경우 오늘 번역량 0으로 강제
    if folder_name and folder_name != "__all__":
        from server.models import ManualTranslationNovel
        if db.query(ManualTranslationNovel).filter_by(folderName=folder_name).first():
            count = 0

    return {
        "count": count,
        "novel_today_count": count,
        "total_today_count": total_today_count,
        "window_start_ts": window_start_ts,
        "today_start_ts": window_start_ts,
        "cutoff_hour": cutoff_hour,
        "is_us_dst": is_us_dst()
    }


@router.get(
    "/api/rpm_status",
    tags=["Translation"],
    summary="현재 RPM 및 최근 회차 번역 속도 상태 조회",
    description="최근 60초간의 API 호출 수(RPM)와 최근 5분간의 번역 회차 수를 조회하고 권장 지연 시간을 반환합니다."
)
def get_rpm_status():
    rpm = get_current_rpm(60.0)
    recent_episodes = get_recent_episode_count(300.0)

    turbo_delay_s = calculate_episode_adaptive_delay(recent_episodes, is_turbo=True)
    normal_delay_s = calculate_episode_adaptive_delay(recent_episodes, is_turbo=False)

    if rpm >= 12 or (recent_episodes >= 7 and rpm >= 9) or (recent_episodes >= 4 and rpm >= 11):
        zone = "red"
    elif rpm >= 9 or (recent_episodes >= 4 and rpm >= 7):
        zone = "yellow"
    else:
        zone = "green"

    return {
        "current_rpm": rpm,
        "recent_episodes_5m": recent_episodes,
        "zone": zone,
        "recommended_turbo_delay_seconds": turbo_delay_s,
        "recommended_normal_delay_seconds": normal_delay_s,
    }