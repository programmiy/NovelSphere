"""
Gemini Decisions API (gemini-decision-1) 기반 7대 모듈(사용자 1~4번 적용 포인트 통합),
동적 효율 순위(ROI) 계산기, 및 남는 RPD 효율순 자동 실행기(Auto-Sweep).
"""

import base64
import json
import logging
import math
import os
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import server.database as sdb
from server.models import (
    AiReviewQueue,
    BookActivity,
    BookTag,
    DecisionEvaluation,
    ManualTranslationNovel,
    NovelIllustration,
    NovelSeparatorSetting,
    SentenceHighlight,
    Tag,
    Translation,
)
from server.quota import get_decision_quota_summary
from server.rule_classifier import is_pure_punctuation_only
from server.routers.db_editor import check_rule_missing_status, load_character_rules, save_character_rules
from server.services.separator_service import (
    DEFAULT_GLOBAL_SEPARATORS,
    apply_separators_retroactively,
    compute_effective_separators,
    notify_separators_updated,
    undo_separator_retroactive_batch,
)
from server.services.decision_client import (
    DecisionApiError,
    call_decisions_api,
    run_with_one_half_split,
)
from server.services.decision_web_inspector import (
    ATTACHED_PAREN_TOKEN_RE as _ATTACHED_PAREN_TOKEN_RE,
    BOUTEN_TOKEN_RE as _BOUTEN_TOKEN_RE,
    PIPE_RUBY_TOKEN_RE as _PIPE_RUBY_TOKEN_RE,
    UNPIPED_ANGLE_TOKEN_RE as _UNPIPED_ANGLE_TOKEN_RE,
    WEB_MODULE_SPECS,
    download_and_store_web_illustration,
    get_all_web_books_with_meta,
    run_web_module_step,
    suggest_ruby_paren_rewrite as _suggest_ruby_paren_rewrite,
)
from server.services.hdtrans_service import (
    is_hdtrans_available,
    translate_paragraphs as hdtrans_translate_paragraphs,
)
from server.services.illustration_service import delete_stored_file, normalize_after_pid, store_illustration_image
from server.services.reviewed_service import reviewed_service
from server.services.task_manager import task_manager
from server.services.translation_engine import strip_html_hallucinations
from server.settings import settings

logger = logging.getLogger(__name__)


STANDARD_NOVEL_TAGS = [
    "판타지", "이세계", "전생/회귀", "학원", "러브코미디",
    "현대물", "액션/배틀", "일상/치유", "다크판타지", "하렘",
    "순애", "백합", "TS/성전환", "먼치킨/최강", "영지/경영",
    "던전/헌터", "추리/미스터리", "SF/메카", "코미디", "드라마",
]

AI_REVIEW_TRIAGE_BATCH_SIZE = 10
SEMANTIC_AUDIT_CHUNK_SIZE = 40
RUBY_PAREN_AUDIT_BATCH_SIZE = 15

# 모듈별 메타데이터 (1~4번 매핑 + ROI 기본 가중치)
MODULE_SPECS: Dict[str, Dict[str, Any]] = {
    "ai_review_triage": {
        "module_key": "ai_review_triage",
        "point_badge": "2번 핵심",
        "title": "AI 검수 대기열 자동 판정",
        "description": "ai_review_queue 미검수 항목을 10건씩 묶어 승인/직접확인/재번역 거절 확률을 채점합니다.",
        "impact_weight": 95.0,
        "items_per_call": 10,
        "est_tokens_per_call": 1800,
    },
    "separator_detect": {
        "module_key": "separator_detect",
        "point_badge": "1번",
        "title": "머리말·후기 구분선 자동 탐지",
        "description": "구분선 미설정 소설의 상·하단 문단에서 작가 후기/공지 경계를 탐지해 메인 번역 500 RPD를 절약합니다.",
        "impact_weight": 90.0,
        "items_per_call": 1,
        "est_tokens_per_call": 2800,
    },
    "semantic_audit": {
        "module_key": "semantic_audit",
        "point_badge": "2번+",
        "title": "회차 의미 오역·누락 전수 감사",
        "description": "룰베이스가 못 잡는 문맥 이탈·의미 누락·환각을 40문단 청크 단위로 스캔해 검수 큐에 적재합니다.",
        "impact_weight": 85.0,
        "items_per_call": 1,
        "est_tokens_per_call": 4500,
    },
    "ruby_paren_audit": {
        "module_key": "ruby_paren_audit",
        "point_badge": "괄호·루비",
        "title": "전 번역문 일반 괄호 vs 루비 괄호 구분",
        "description": "기존 레거시 번역문 전체의 `단어(내용)`·`단어《내용》`을 스캔해 일반 부연 괄호와 루비 괄호(`｜단어《루비》`)를 구분·정규화합니다.",
        "impact_weight": 80.0,
        "items_per_call": 15,
        "est_tokens_per_call": 1500,
    },
    "reretranslate_routing": {
        "module_key": "reretranslate_routing",
        "point_badge": "2번+",
        "title": "재재번역 난이도 스마트 라우팅",
        "description": "거절된 문장을 단순 글자 수 대신 구문 난이도 기반으로 gemini-3.5~3.8-flash 모델에 배정합니다.",
        "impact_weight": 75.0,
        "items_per_call": 40,
        "est_tokens_per_call": 2600,
    },
    "character_disambig": {
        "module_key": "character_disambig",
        "point_badge": "3번",
        "title": "인명·고유명사 오탐(동형이의어) 필터링",
        "description": "인명 교정 스캔 후보 중 실제 인물명과 일반 명사 오탐을 판별합니다.",
        "impact_weight": 55.0,
        "items_per_call": 35,
        "est_tokens_per_call": 2500,
    },
    "book_tagging": {
        "module_key": "book_tagging",
        "point_badge": "4번-A",
        "title": "도서 자동 장르·소재 태깅",
        "description": "작품 줄거리 및 도입부를 분석해 표준 장르/소재 태그를 자동 추천·부여합니다.",
        "impact_weight": 50.0,
        "items_per_call": 1,
        "est_tokens_per_call": 2600,
    },
    "illustration_match": {
        "module_key": "illustration_match",
        "point_badge": "4번-B",
        "title": "인라인 삽화 위치(PID) 멀티모달 매칭",
        "description": "삽화 이미지와 회차 본문을 함께 분석해 가장 자연스러운 삽입 문단(after_pid)을 추천합니다.",
        "impact_weight": 45.0,
        "items_per_call": 1,
        "est_tokens_per_call": 5500,
    },
}

ALL_MODULE_SPECS: Dict[str, Dict[str, Any]] = {**MODULE_SPECS, **WEB_MODULE_SPECS}

# 빠른 상태 조회용 경량 TTL 캐시 (폴링 부하 방지)
_NORMAL_EP_CACHE: Dict[str, Any] = {"ts": 0.0, "count": 0}
_CHAR_CAND_CACHE: Dict[str, Any] = {"ts": 0.0, "count": 0}
_RUBY_PAREN_CACHE: Dict[str, Any] = {"ts": 0.0, "count": 0}
_HEAVY_CACHE_TTL_SEC: float = 300.0


def _has_ruby_paren_candidate(original: Optional[str], translated: Optional[str]) -> bool:
    """방점 `(・)` 및 이미 명시된 `｜...《...》`를 제외한 뒤, 구분 판정이 필요한 괄호/화살괄호 부착 토큰이 있는지 검사."""
    for txt in (translated or "", original or ""):
        if not txt:
            continue
        if "(" not in txt and "（" not in txt and "《" not in txt:
            continue
        cleaned = _BOUTEN_TOKEN_RE.sub("", _PIPE_RUBY_TOKEN_RE.sub("", txt))
        if _ATTACHED_PAREN_TOKEN_RE.search(cleaned) or _UNPIPED_ANGLE_TOKEN_RE.search(cleaned):
            return True
    return False


def invalidate_overview_cache(include_heavy_scans: bool = False) -> None:
    """개별 반영/무시 시 160만 행 풀스캔 캐시는 유지하고, 명시적 초기화(reset) 시에만 비웁니다."""
    if include_heavy_scans:
        _NORMAL_EP_CACHE["ts"] = 0.0
        _CHAR_CAND_CACHE["ts"] = 0.0
        _RUBY_PAREN_CACHE["ts"] = 0.0


def adjust_ruby_paren_cache(delta: int) -> None:
    """풀스캔 캐시를 유지한 채 루비·괄호 대기 건수만 증감 보정합니다."""
    if float(_RUBY_PAREN_CACHE.get("ts") or 0.0) > 0.0:
        cur = int(_RUBY_PAREN_CACHE.get("count") or 0)
        _RUBY_PAREN_CACHE["count"] = max(0, cur + int(delta))


def _get_censored_folders(db: Session) -> Set[str]:
    rows = db.query(ManualTranslationNovel.folderName).filter(
        ManualTranslationNovel.folderName.isnot(None)
    ).all()
    return {r[0] for r in rows if r[0]}


def _get_excluded_decision_folders(db: Session) -> Set[str]:
    """Decisions API 호출에서 제외할 검열 서재(ManualTranslationNovel) 폴더 집합."""
    return _get_censored_folders(db)


def _apply_safe_translation_filter(query, excluded_folders: Set[str]):
    """AiReviewQueue + Translation 아우터 조인 쿼리에서 검열 서재(ManualTranslationNovel) 항목을 제외합니다."""
    if excluded_folders:
        query = query.filter(
            or_(
                Translation.folderName.is_(None),
                Translation.folderName.notin_(excluded_folders),
            )
        )
    return query


def _extract_prefixed_ids(keys: Optional[Set[str]], prefix: str) -> Set[int]:
    """prefix:<int> 문자열 집합에서 정수 ID 집합을 추출합니다."""
    out: Set[int] = set()
    if not keys:
        return out
    plen = len(prefix)
    for ek in keys:
        if ek and ek.startswith(prefix):
            raw_id = ek[plen:]
            if raw_id.isdigit():
                out.add(int(raw_id))
    return out


def _get_evaluated_id_set(db: Session, module_key: str, prefix: str) -> Set[int]:
    """decision_evaluations에서 prefix:<int> 형태의 기평가 ID 집합을 안전하게 추출합니다."""
    rows = (
        db.query(DecisionEvaluation.entity_key)
        .filter(DecisionEvaluation.module_key == module_key)
        .all()
    )
    return _extract_prefixed_ids({ek for (ek,) in rows if ek}, prefix)


def _fetch_pending_queue_batch(
    db: Session,
    *,
    status: str,
    excluded_folders: Set[str],
    excluded_ids: Set[int],
    limit: int,
) -> List[Tuple[AiReviewQueue, Optional[str], Optional[str]]]:
    """SQLite 변수 상한을 넘지 않으면서 미평가·미보류 AiReviewQueue 배치를 조회합니다."""
    q = (
        db.query(AiReviewQueue, Translation.folderName, Translation.url)
        .outerjoin(Translation, AiReviewQueue.translation_id == Translation.id)
        .filter(AiReviewQueue.status == status)
    )
    q = _apply_safe_translation_filter(q, excluded_folders)
    if len(excluded_ids) <= 400:
        if excluded_ids:
            q = q.filter(AiReviewQueue.id.notin_(excluded_ids))
        return q.order_by(AiReviewQueue.id.asc()).limit(limit).all()

    collected: List[Tuple[AiReviewQueue, Optional[str], Optional[str]]] = []
    for row in q.order_by(AiReviewQueue.id.asc()).yield_per(200):
        if row[0].id in excluded_ids:
            continue
        collected.append(row)
        if len(collected) >= limit:
            break
    return collected


def _get_normal_books(db: Session) -> List[str]:
    excluded = _get_excluded_decision_folders(db)
    rows = (
        db.query(Translation.folderName)
        .filter(Translation.folderName.isnot(None), Translation.folderName != "", Translation.folderName != "미분류")
        .distinct()
        .all()
    )
    return sorted(r[0] for r in rows if r[0] and r[0] not in excluded)


def _count_normal_episodes(db: Session, normal_books: List[str]) -> int:
    now = time.monotonic()
    if (now - _NORMAL_EP_CACHE["ts"]) < _HEAVY_CACHE_TTL_SEC and _NORMAL_EP_CACHE["ts"] > 0:
        return int(_NORMAL_EP_CACHE["count"])

    normal_set = set(normal_books or [])
    if not normal_set:
        _NORMAL_EP_CACHE["ts"] = now
        _NORMAL_EP_CACHE["count"] = 0
        return 0

    rows = (
        db.query(Translation.folderName, func.count(func.distinct(Translation.url)))
        .filter(
            Translation.folderName.isnot(None),
            Translation.folderName != "",
            Translation.folderName != "미분류",
            Translation.url.isnot(None),
        )
        .group_by(Translation.folderName)
        .all()
    )
    total = sum(int(cnt or 0) for fname, cnt in rows if fname in normal_set)
    _NORMAL_EP_CACHE["ts"] = now
    _NORMAL_EP_CACHE["count"] = total
    return total


def _count_character_candidates(db: Session, normal_books_set: Set[str]) -> int:
    now = time.monotonic()
    if (now - _CHAR_CAND_CACHE["ts"]) < _HEAVY_CACHE_TTL_SEC and _CHAR_CAND_CACHE["ts"] > 0:
        return int(_CHAR_CAND_CACHE["count"])

    all_rules = load_character_rules()
    if not all_rules:
        _CHAR_CAND_CACHE["ts"] = now
        _CHAR_CAND_CACHE["count"] = 0
        return 0
    evaluated_keys = {
        r[0]
        for r in db.query(DecisionEvaluation.entity_key)
        .filter(DecisionEvaluation.module_key == "character_disambig")
        .all()
    }
    count = 0
    for folder_name, rules in all_rules.items():
        if folder_name not in normal_books_set:
            continue
        active_rules = [r for r in (rules or []) if isinstance(r, dict) and r.get("enabled", True)]
        if not active_rules:
            continue
        for rule in active_rules:
            src = (rule.get("source") or "").strip()
            tgt = (rule.get("target") or "").strip()
            if not src or not tgt:
                continue
            rows = (
                db.query(Translation.id, Translation.original, Translation.translated)
                .filter(
                    Translation.folderName == folder_name,
                    Translation.original.contains(src),
                )
                .limit(200)
                .all()
            )
            for tid, orig, trans in rows:
                ek = f"char:{tid}:{src}"
                if ek in evaluated_keys:
                    continue
                is_miss, _, _ = check_rule_missing_status(orig or "", trans or "", rule)
                if is_miss:
                    count += 1
    _CHAR_CAND_CACHE["ts"] = now
    _CHAR_CAND_CACHE["count"] = count
    return count


def _count_ruby_paren_candidates(db: Session, excluded_folders: Set[str]) -> int:
    """전 번역문(검열 서재 제외) 중 일반 괄호 vs 루비 괄호 구분 스캔 대기 문장 수를 집계합니다(300s TTL)."""
    now = time.monotonic()
    if (now - _RUBY_PAREN_CACHE["ts"]) < _HEAVY_CACHE_TTL_SEC and _RUBY_PAREN_CACHE["ts"] > 0:
        return int(_RUBY_PAREN_CACHE["count"])

    evaluated_ids = _get_evaluated_id_set(db, "ruby_paren_audit", "rp:")
    q = db.query(Translation.id, Translation.original, Translation.translated).filter(
        Translation.translated.isnot(None),
        Translation.translated != "",
        or_(
            Translation.translated.like("%(%"),
            Translation.translated.like("%（%"),
            Translation.translated.like("%《%"),
            Translation.original.like("%(%"),
            Translation.original.like("%（%"),
            Translation.original.like("%《%"),
        ),
    )
    if excluded_folders:
        q = q.filter(
            or_(
                Translation.folderName.is_(None),
                Translation.folderName.notin_(excluded_folders),
            )
        )
    cnt = 0
    for tid, orig, trans in q.yield_per(2000):
        if tid in evaluated_ids:
            continue
        if _has_ruby_paren_candidate(orig, trans):
            cnt += 1
    _RUBY_PAREN_CACHE["ts"] = now
    _RUBY_PAREN_CACHE["count"] = cnt
    return cnt


def _fetch_ruby_paren_batch(
    db: Session,
    *,
    excluded_folders: Set[str],
    excluded_ids: Set[int],
    limit: int = RUBY_PAREN_AUDIT_BATCH_SIZE,
    target_url: Optional[str] = None,
) -> List[Translation]:
    """전 번역문(또는 특정 회차 URL)에서 일반 괄호·루비 구분 검수 대상 문단을 추출합니다."""
    q = db.query(Translation).filter(
        Translation.translated.isnot(None),
        Translation.translated != "",
        or_(
            Translation.translated.like("%(%"),
            Translation.translated.like("%（%"),
            Translation.translated.like("%《%"),
            Translation.original.like("%(%"),
            Translation.original.like("%（%"),
            Translation.original.like("%《%"),
        ),
    )
    if target_url:
        q = q.filter(Translation.url == target_url)
    elif excluded_folders:
        q = q.filter(
            or_(
                Translation.folderName.is_(None),
                Translation.folderName.notin_(excluded_folders),
            )
        )
    out: List[Translation] = []
    # 최신 회차부터 역순으로(또는 특정 회차는 ID 오름차순으로) 탐색
    ordered_q = q.order_by(Translation.id.asc() if target_url else Translation.id.desc())
    for row in ordered_q.yield_per(500):
        if row.id in excluded_ids:
            continue
        if _has_ruby_paren_candidate(row.original, row.translated):
            out.append(row)
            if len(out) >= limit:
                break
    return out


def is_low_confidence_clean(
    module_key: str,
    verdict: str,
    confidence: Optional[float],
    payload: Optional[Dict[str, Any]] = None,
) -> bool:
    """
    신뢰도가 낮은 Clean/Pass 판정 여부 판단 (요구사항 #6).
    1차 대기열이 모두 소진된 뒤 2차 정밀 재검사 대상으로 기록합니다.
    """
    p = payload or {}
    conf = float(confidence) if confidence is not None else 1.0
    if module_key == "semantic_audit":
        return verdict == "clean" and (conf < 0.70 or bool(p.get("partial_safety_skipped")))
    if module_key == "separator_detect":
        pref_p = float(p.get("has_preface_prob") or 0.0)
        aft_p = float(p.get("has_afterword_prob") or 0.0)
        return verdict == "none_detected" and (conf < 0.72 or max(pref_p, aft_p) >= 0.35)
    if module_key == "ai_review_triage":
        return verdict == "approve_ai" and conf < 0.75
    return False


def get_low_conf_clean_counts_by_module(db: Session) -> Dict[str, int]:
    """2차 재검사 대기 중인 저신뢰 Clean 항목 건수를 모듈별로 집계합니다."""
    rows = (
        db.query(DecisionEvaluation.module_key, DecisionEvaluation.payload_json)
        .filter(DecisionEvaluation.payload_json.like('%"low_conf_clean": true%'))
        .all()
    )
    counts: Dict[str, int] = {}
    for m_key, p_json in rows:
        try:
            p = json.loads(p_json or "{}")
        except Exception:
            continue
        if p.get("low_conf_clean") is True and int(p.get("recheck_count") or 0) == 0:
            counts[m_key] = counts.get(m_key, 0) + 1
    return counts


def generate_hdtrans_drafts_for_texts(texts: List[str]) -> List[str]:
    """로컬 tools/hdtrans(hdtrans.exe)를 이용해 일본어 원문 목록의 한국어 검수 초안을 일괄 생성합니다."""
    if not texts:
        return []
    if not is_hdtrans_available():
        return ["" for _ in texts]
    try:
        translated = hdtrans_translate_paragraphs([str(t or "") for t in texts])
        out: List[str] = []
        for idx in range(len(texts)):
            raw = translated[idx] if idx < len(translated) else ""
            cleaned = (strip_html_hallucinations(raw or "") or "").strip()
            out.append(cleaned)
        return out
    except Exception as exc:
        logger.warning(f"[Decisions/hdTrans] 검수 초안 생성 실패 (폴백 유지): {exc}")
        return ["" for _ in texts]


def ensure_hdtrans_drafts_for_evaluations(
    db: Session,
    eval_ids: List[int],
    *,
    force: bool = False,
) -> Dict[str, Any]:
    """지정된 DecisionEvaluation 항목들에 대해 tools/hdtrans 검수 초안을 일괄 생성·저장합니다."""
    avail = is_hdtrans_available()
    clean_ids: List[int] = []
    for eid in eval_ids or []:
        try:
            iv = int(eid)
            if iv > 0 and iv not in clean_ids:
                clean_ids.append(iv)
        except Exception:
            continue
    clean_ids = clean_ids[:30]
    if not clean_ids:
        return {"available": avail, "drafts": {}, "generated_count": 0}

    rows = (
        db.query(DecisionEvaluation)
        .filter(DecisionEvaluation.id.in_(clean_ids))
        .all()
    )
    row_by_id = {r.id: r for r in rows}

    drafts: Dict[str, str] = {}
    need_rows: List[Tuple[DecisionEvaluation, Dict[str, Any], str]] = []
    for eid in clean_ids:
        ev = row_by_id.get(eid)
        if not ev:
            continue
        try:
            payload = json.loads(ev.payload_json or "{}")
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}

        existing_draft = str(payload.get("hdtrans_draft") or "").strip()
        if existing_draft and not force:
            drafts[str(ev.id)] = existing_draft
            continue

        orig = str(
            payload.get("original_text")
            or payload.get("original")
            or payload.get("plain_original")
            or payload.get("clean_original_with_parens")
            or ""
        ).strip()
        if orig:
            need_rows.append((ev, payload, orig))
        else:
            drafts[str(ev.id)] = ""

    generated_count = 0
    if need_rows and avail:
        translated_list = generate_hdtrans_drafts_for_texts([orig for _, _, orig in need_rows])
        now_ts = int(time.time())
        for (ev, payload, _), hd_text in zip(need_rows, translated_list, strict=False):
            drafts[str(ev.id)] = hd_text
            if hd_text:
                payload["hdtrans_draft"] = hd_text
                payload["hdtrans_draft_at"] = now_ts
                _save_eval_payload(ev, payload)
                generated_count += 1
        if generated_count > 0:
            db.commit()
    else:
        for ev, _, _ in need_rows:
            drafts[str(ev.id)] = ""

    return {
        "available": avail,
        "drafts": drafts,
        "generated_count": generated_count,
    }


def get_web_modules_status(db: Session) -> List[Dict[str, Any]]:
    """
    원문 웹페이지 방문 특화 모듈 상태 목록을 반환합니다.
    (예외적으로 검열 서재 `ManualTranslationNovel` 작품까지 모두 포함해 작품/회차 수를 집계합니다.)
    """
    all_web_books, censored_set = get_all_web_books_with_meta(db)
    total_web_books = len(all_web_books)
    total_web_eps = sum(b["episode_count"] for b in all_web_books)
    book_ep_map = {b["folder_name"]: b["episode_count"] for b in all_web_books}

    ready_rows = (
        db.query(DecisionEvaluation.module_key, func.count(DecisionEvaluation.id))
        .filter(DecisionEvaluation.applied == 0, DecisionEvaluation.module_key.in_(list(WEB_MODULE_SPECS.keys())))
        .group_by(DecisionEvaluation.module_key)
        .all()
    )
    ready_map = {k: int(v or 0) for k, v in ready_rows}

    done_rows = (
        db.query(DecisionEvaluation.module_key, func.count(func.distinct(DecisionEvaluation.target_url)))
        .filter(
            DecisionEvaluation.module_key.in_(list(WEB_MODULE_SPECS.keys())),
            DecisionEvaluation.target_url.isnot(None),
        )
        .group_by(DecisionEvaluation.module_key)
        .all()
    )
    done_map = {k: int(v or 0) for k, v in done_rows}

    done_by_mod_book = (
        db.query(
            DecisionEvaluation.module_key,
            DecisionEvaluation.folder_name,
            func.count(func.distinct(DecisionEvaluation.target_url)),
        )
        .filter(
            DecisionEvaluation.module_key.in_(list(WEB_MODULE_SPECS.keys())),
            DecisionEvaluation.folder_name.isnot(None),
            DecisionEvaluation.target_url.isnot(None),
        )
        .group_by(DecisionEvaluation.module_key, DecisionEvaluation.folder_name)
        .all()
    )
    completed_books_by_mod: Dict[str, int] = {k: 0 for k in WEB_MODULE_SPECS}
    for mkey, fname, cnt in done_by_mod_book:
        tot_ep = book_ep_map.get(fname, 0)
        if tot_ep > 0 and int(cnt or 0) >= tot_ep:
            completed_books_by_mod[mkey] = completed_books_by_mod.get(mkey, 0) + 1

    out: List[Dict[str, Any]] = []
    for idx, (mkey, spec) in enumerate(WEB_MODULE_SPECS.items(), start=1):
        done_urls = done_map.get(mkey, 0)
        pending = max(0, total_web_eps - done_urls)
        pending_books = max(0, total_web_books - completed_books_by_mod.get(mkey, 0))
        out.append({
            **spec,
            "rank": idx,
            "pending_count": pending,
            "pending_books": pending_books,
            "total_books": total_web_books,
            "censored_books_count": len(censored_set),
            "est_calls_needed": 0 if mkey == "web_page_audit" else pending,
            "ready_to_apply_count": ready_map.get(mkey, 0),
            "recheck_pending_count": 0,
            "efficiency_score": round(spec["impact_weight"] + min(10.0, math.log10(pending + 1) * 2.5), 1) if pending > 0 else 0.0,
        })
    return out


def get_ranked_modules_status(db: Session) -> List[Dict[str, Any]]:
    """
    1~4번 전체 적용 모듈의 실시간 대기 물량과 동적 효율 점수(ROI)를 산출해
    가장 효율이 높은 순으로 내림차순 정렬하여 반환합니다.
    """
    normal_books = _get_normal_books(db)
    normal_books_set = set(normal_books)
    excluded_folders = _get_excluded_decision_folders(db)

    # 1. ai_review_triage 대기 건수 (검열 서재 제외)
    evaluated_triage_ids = _get_evaluated_id_set(db, "ai_review_triage", "queue:")
    triage_q = (
        db.query(func.count(AiReviewQueue.id))
        .outerjoin(Translation, AiReviewQueue.translation_id == Translation.id)
        .filter(AiReviewQueue.status == "pending_review")
    )
    triage_q = _apply_safe_translation_filter(triage_q, excluded_folders)
    if evaluated_triage_ids:
        triage_q = triage_q.filter(AiReviewQueue.id.notin_(evaluated_triage_ids))
    triage_pending = int(triage_q.scalar() or 0)

    # 2. reretranslate_routing 대기 건수 (검열 서재 제외)
    evaluated_reret_ids = _get_evaluated_id_set(db, "reretranslate_routing", "reret:")
    reret_q = (
        db.query(func.count(AiReviewQueue.id))
        .outerjoin(Translation, AiReviewQueue.translation_id == Translation.id)
        .filter(AiReviewQueue.status == "pending_reretranslate")
    )
    reret_q = _apply_safe_translation_filter(reret_q, excluded_folders)
    if evaluated_reret_ids:
        reret_q = reret_q.filter(AiReviewQueue.id.notin_(evaluated_reret_ids))
    reret_pending = int(reret_q.scalar() or 0)

    # 3. separator_detect 대기 권수
    sep_configured = {r[0] for r in db.query(NovelSeparatorSetting.novel_title).all() if r[0]}
    sep_evaluated = {
        r[0]
        for r in db.query(DecisionEvaluation.folder_name)
        .filter(DecisionEvaluation.module_key == "separator_detect", DecisionEvaluation.folder_name.isnot(None))
        .all()
    }
    sep_pending = len([b for b in normal_books if b not in sep_configured and b not in sep_evaluated])

    # 4. semantic_audit 대기 회차 수
    total_normal_eps = _count_normal_episodes(db, normal_books)
    audited_eps = int(
        db.query(func.count(DecisionEvaluation.id))
        .filter(DecisionEvaluation.module_key == "semantic_audit")
        .scalar()
        or 0
    )
    audit_pending = max(0, total_normal_eps - audited_eps)

    # 5. character_disambig 대기 문장 수
    char_pending = _count_character_candidates(db, normal_books_set)

    # 6. book_tagging 대기 권수
    tagged_books = {r[0] for r in db.query(BookTag.book_folderName).distinct().all() if r[0]}
    tag_evaluated = {
        r[0]
        for r in db.query(DecisionEvaluation.folder_name)
        .filter(DecisionEvaluation.module_key == "book_tagging", DecisionEvaluation.folder_name.isnot(None))
        .all()
    }
    tag_pending = len([b for b in normal_books if b not in tagged_books and b not in tag_evaluated])

    # 7. illustration_match 대기 삽화 수
    illust_evaluated = int(
        db.query(func.count(DecisionEvaluation.id))
        .filter(DecisionEvaluation.module_key == "illustration_match")
        .scalar()
        or 0
    )
    total_illusts = int(db.query(func.count(NovelIllustration.id)).scalar() or 0)
    illust_pending = max(0, total_illusts - illust_evaluated)

    # 8. ruby_paren_audit 대기 문장 수 (전 번역문 대상)
    ruby_paren_pending = _count_ruby_paren_candidates(db, excluded_folders)

    pending_map = {
        "ai_review_triage": triage_pending,
        "separator_detect": sep_pending,
        "semantic_audit": audit_pending,
        "ruby_paren_audit": ruby_paren_pending,
        "reretranslate_routing": reret_pending,
        "character_disambig": char_pending,
        "book_tagging": tag_pending,
        "illustration_match": illust_pending,
    }

    # 이미 평가되어 DB 반영 대기중인(applied == 0) 건수
    ready_to_apply_rows = (
        db.query(DecisionEvaluation.module_key, func.count(DecisionEvaluation.id))
        .filter(DecisionEvaluation.applied == 0)
        .group_by(DecisionEvaluation.module_key)
        .all()
    )
    ready_map = {k: int(v or 0) for k, v in ready_to_apply_rows}
    recheck_map = get_low_conf_clean_counts_by_module(db)

    ranked: List[Dict[str, Any]] = []
    for key, spec in MODULE_SPECS.items():
        pending = pending_map.get(key, 0)
        per_call = max(1, int(spec["items_per_call"]))
        est_calls = math.ceil(pending / per_call) if pending > 0 else 0
        if pending <= 0:
            roi_score = 0.0
        else:
            # 대기 물량이 많고 1호출당 처리량이 많을수록 가점 부여
            backlog_bonus = min(12.0, math.log10(pending + 1) * 3.0)
            roi_score = round(spec["impact_weight"] + backlog_bonus, 1)

        ranked.append({
            **spec,
            "pending_count": pending,
            "est_calls_needed": est_calls,
            "ready_to_apply_count": ready_map.get(key, 0),
            "recheck_pending_count": recheck_map.get(key, 0),
            "efficiency_score": roi_score,
        })

    ranked.sort(key=lambda item: (item["efficiency_score"], item["pending_count"]), reverse=True)
    for idx, item in enumerate(ranked, start=1):
        item["rank"] = idx
    return ranked


def _upsert_evaluation(
    db: Session,
    *,
    module_key: str,
    entity_key: str,
    folder_name: Optional[str],
    target_url: Optional[str],
    verdict: str,
    confidence: Optional[float],
    score: Optional[float],
    applied: int,
    payload: Dict[str, Any],
) -> DecisionEvaluation:
    now_ts = int(time.time())
    enriched = dict(payload or {})
    recheck_cnt = int(enriched.get("recheck_count") or 0)
    enriched["recheck_count"] = recheck_cnt
    if "low_conf_clean" not in enriched:
        enriched["low_conf_clean"] = is_low_confidence_clean(module_key, verdict, confidence, enriched)
    payload_str = json.dumps(enriched, ensure_ascii=False)
    existing = (
        db.query(DecisionEvaluation)
        .filter(
            DecisionEvaluation.module_key == module_key,
            DecisionEvaluation.entity_key == entity_key,
        )
        .first()
    )
    if existing:
        existing.folder_name = folder_name
        existing.target_url = target_url
        existing.verdict = verdict
        existing.confidence = confidence
        existing.score = score
        existing.applied = applied
        existing.payload_json = payload_str
        existing.updated_at = now_ts
        return existing

    row = DecisionEvaluation(
        module_key=module_key,
        entity_key=entity_key,
        folder_name=folder_name,
        target_url=target_url,
        verdict=verdict,
        confidence=confidence,
        score=score,
        applied=applied,
        payload_json=payload_str,
        created_at=now_ts,
        updated_at=now_ts,
    )
    db.add(row)
    return row


# ---------------------------------------------------------------------------
# 개별 적용(Apply) & 되돌리기(Undo) 핸들러
# ---------------------------------------------------------------------------

def _save_eval_payload(ev: DecisionEvaluation, payload: Dict[str, Any]) -> None:
    ev.payload_json = json.dumps(payload, ensure_ascii=False)


def apply_evaluation_record(
    db: Session,
    ev: DecisionEvaluation,
    override: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """
    DecisionEvaluation 레코드 1건을 실제 LANOVEL DB에 안전하게 반영합니다.
    - override가 전달되면 DB 반영 전 사용자가 수정한 내용/작업 종류를 우선 반영합니다.
    - 반영 직전 원본 상태를 payload['_undo_snapshot']에 저장해 100% Undo를 지원합니다.
    """
    if ev.applied == 1:
        return True, "이미 반영됨"

    try:
        payload = json.loads(ev.payload_json or "{}")
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    ov = override if isinstance(override, dict) else {}
    now_ts = int(time.time())

    if ev.module_key == "ai_review_triage":
        queue_id = payload.get("queue_id")
        if not queue_id and ev.entity_key.startswith("queue:"):
            queue_id = int(ev.entity_key.split(":", 1)[1])
        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == queue_id).first()
        if not q_item:
            ev.applied = -1
            ev.updated_at = now_ts
            return False, "AiReviewQueue 항목이 존재하지 않아 스킵함"

        eff_verdict = (ov.get("verdict") or ev.verdict or "").strip()
        edited_text = ov.get("edited_translated")

        if eff_verdict == "approve_ai" or edited_text is not None:
            trans = db.query(Translation).filter(Translation.id == q_item.translation_id).first()
            if not trans:
                ev.applied = -1
                ev.updated_at = now_ts
                return False, "원본 Translation 레코드 없음"
            if reviewed_service.is_chapter_reviewed(trans.url, trans.folderName) and not ov.get("force_if_reviewed"):
                ev.applied = -1
                ev.updated_at = now_ts
                return False, f"검수완료 잠금 회차 보호({trans.url})"

            raw_final = edited_text if edited_text is not None else q_item.ai_translated_text
            final_text = (strip_html_hallucinations(raw_final or "") or "").strip()
            if not final_text:
                return False, "AI 번역문이 비어 있어 승인 불가"

            payload["_undo_snapshot"] = {
                "kind": "ai_review_triage_approve",
                "queue_id": q_item.id,
                "translation_id": q_item.translation_id,
                "prev_ev_verdict": ev.verdict,
                "prev_queue_status": q_item.status,
                "prev_old_translated": q_item.old_translated_text,
                "prev_ai_translated": q_item.ai_translated_text,
                "prev_trans_translated": trans.translated,
                "prev_trans_timestamp": trans.timestamp,
                "prev_trans_updated_at": trans.updated_at,
            }
            q_item.old_translated_text = trans.translated
            q_item.ai_translated_text = final_text
            trans.translated = final_text
            trans.timestamp = now_ts
            trans.updated_at = now_ts
            q_item.status = "approved"
            q_item.updated_at = now_ts
            if edited_text is not None:
                payload["ai_translated_text"] = final_text
                payload["user_edited"] = True
            ev.verdict = "approve_ai"
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "AI 번역 수정/승인 반영 완료" if edited_text is not None else "AI 번역 자동 승인 반영 완료"

        if eff_verdict == "reject_reretranslate":
            payload["_undo_snapshot"] = {
                "kind": "ai_review_triage_reject",
                "queue_id": q_item.id,
                "prev_ev_verdict": ev.verdict,
                "prev_queue_status": q_item.status,
            }
            q_item.status = "pending_reretranslate"
            q_item.updated_at = now_ts
            ev.verdict = "reject_reretranslate"
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "재재번역 대기열(pending_reretranslate)로 이동 완료"

        return False, "수동 확인 필요(needs_human) 항목은 자동 반영 대상이 아닙니다"

    if ev.module_key == "semantic_audit":
        flagged = payload.get("flagged") or []
        near_misses = payload.get("near_miss_candidates") or []
        all_candidates = list(flagged) + [
            nm for nm in near_misses
            if nm.get("translation_id") not in {f.get("translation_id") for f in flagged}
        ]
        selected_tids = ov.get("selected_tids")
        edited_paras = ov.get("edited_paragraphs") or {}
        target_action = (ov.get("target_action") or "ai_review").strip()

        if selected_tids is not None:
            sel_set = {int(x) for x in selected_tids if str(x).isdigit()}
            target_items = [it for it in all_candidates if int(it.get("translation_id") or 0) in sel_set]
            # 사용자가 edited_paragraphs에 직접 입력했으나 candidate에 없으면 tid 기준으로도 보충
            existing_tids = {int(it.get("translation_id") or 0) for it in target_items}
            for tid_val in sel_set:
                if tid_val not in existing_tids:
                    target_items.append({"translation_id": tid_val})
        else:
            target_items = list(flagged)

        if not target_items and not edited_paras:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "이상 없음(clean)"

        if ev.target_url and reviewed_service.is_chapter_reviewed(ev.target_url, ev.folder_name) and not ov.get("force_if_reviewed"):
            ev.applied = -1
            ev.updated_at = now_ts
            return False, "검수완료 잠금 회차 보호"

        created_queue_ids: List[int] = []
        updated_queue_prevs: List[Dict[str, Any]] = []
        prev_translations: Dict[str, Dict[str, Any]] = {}
        created_highlight_ids: List[int] = []
        updated_highlight_prevs: List[Dict[str, Any]] = []
        added_or_saved = 0

        for item in target_items:
            tid = item.get("translation_id")
            if not tid:
                continue
            trans = db.query(Translation).filter(Translation.id == tid).first()
            if not trans:
                continue

            custom_txt = edited_paras.get(str(tid))
            if custom_txt is None:
                custom_txt = edited_paras.get(tid)
            cleaned_custom = (strip_html_hallucinations(custom_txt) or "").strip() if custom_txt is not None else None

            if target_action == "direct_save":
                new_trans_txt = cleaned_custom if cleaned_custom is not None else (trans.translated or "")
                if not new_trans_txt:
                    continue
                prev_translations[str(trans.id)] = {
                    "translated": trans.translated,
                    "timestamp": trans.timestamp,
                    "updated_at": trans.updated_at,
                }
                trans.translated = new_trans_txt
                trans.timestamp = now_ts
                trans.updated_at = now_ts
                added_or_saved += 1
            elif target_action == "highlight":
                pid_val = (trans.pid or item.get("pid") or f"T{trans.id}").strip()
                hl = (
                    db.query(SentenceHighlight)
                    .filter(SentenceHighlight.url == trans.url, SentenceHighlight.pid == pid_val)
                    .first()
                )
                if hl:
                    updated_highlight_prevs.append({
                        "id": hl.id,
                        "is_resolved": hl.is_resolved,
                        "note": hl.note,
                        "translated": hl.translated,
                        "updated_at": hl.updated_at,
                    })
                    hl.is_resolved = 0
                    hl.note = (ov.get("note") or f"Decisions 감사 (확률 {item.get('prob', '-')})")
                    hl.translated = cleaned_custom or trans.translated or ""
                    hl.updated_at = now_ts
                else:
                    hl = SentenceHighlight(
                        book_name=trans.folderName or ev.folder_name or "미분류",
                        chapter_title=trans.title or payload.get("episode_title") or "",
                        url=trans.url,
                        pid=pid_val,
                        original=trans.original or "",
                        translated=cleaned_custom or trans.translated or "",
                        note=ov.get("note") or f"Decisions 감사 (확률 {item.get('prob', '-')})",
                        created_at=now_ts,
                        updated_at=now_ts,
                        is_resolved=0,
                    )
                    db.add(hl)
                    db.flush()
                    created_highlight_ids.append(hl.id)
                added_or_saved += 1
            else:
                q_status = "pending_reretranslate" if target_action == "reretranslate" else "pending_review"
                exists_q = db.query(AiReviewQueue).filter(AiReviewQueue.translation_id == tid).first()
                if exists_q:
                    updated_queue_prevs.append({
                        "id": exists_q.id,
                        "status": exists_q.status,
                        "ai_translated_text": exists_q.ai_translated_text,
                        "updated_at": exists_q.updated_at,
                    })
                    exists_q.status = q_status
                    if cleaned_custom:
                        exists_q.ai_translated_text = cleaned_custom
                    exists_q.updated_at = now_ts
                    added_or_saved += 1
                else:
                    new_q = AiReviewQueue(
                        translation_id=trans.id,
                        original_text=trans.original or "",
                        old_translated_text=trans.translated or "",
                        ai_translated_text=cleaned_custom or trans.translated or "",
                        status=q_status,
                        model_used="Decision-Audit",
                        created_at=now_ts,
                        updated_at=now_ts,
                    )
                    db.add(new_q)
                    db.flush()
                    created_queue_ids.append(new_q.id)
                    added_or_saved += 1

        payload["_undo_snapshot"] = {
            "kind": "semantic_audit",
            "target_action": target_action,
            "created_queue_ids": created_queue_ids,
            "updated_queue_prevs": updated_queue_prevs,
            "prev_translations": prev_translations,
            "created_highlight_ids": created_highlight_ids,
            "updated_highlight_prevs": updated_highlight_prevs,
        }
        if edited_paras:
            payload["edited_paragraphs"] = edited_paras
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        action_msg = {
            "direct_save": f"의심 문단 {added_or_saved}건의 수정 번역문을 본 DB에 직접 반영함",
            "highlight": f"의심 문단 {added_or_saved}건을 수정 대기 마킹으로 등록함",
            "reretranslate": f"의심 문단 {added_or_saved}건을 재재번역 대기열에 등록함",
        }.get(target_action, f"의심 문단 {added_or_saved}건을 AI 검수 큐에 등록함")
        return True, action_msg

    if ev.module_key == "separator_detect":
        folder_name = (ev.folder_name or "").strip()
        raw_seps = ov.get("separators") if isinstance(ov.get("separators"), list) else (payload.get("detected_separators") or [])
        valid_seps = [
            s.strip()
            for s in raw_seps
            if isinstance(s, str) and 1 <= len(s.strip()) <= 40 and s.strip() not in DEFAULT_GLOBAL_SEPARATORS
        ]
        if not folder_name or not valid_seps:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "추가 등록할 고유 구분선 없음"

        setting_row = (
            db.query(NovelSeparatorSetting)
            .filter(NovelSeparatorSetting.novel_title == folder_name)
            .first()
        )
        undo_snap: Dict[str, Any] = {
            "kind": "separator_detect",
            "folder_name": folder_name,
            "existed": bool(setting_row),
            "prev_separators": setting_row.separators if setting_row else None,
            "prev_updated_at": setting_row.updated_at if setting_row else None,
            "excluded_batch_id": None,
            "excluded_count": 0,
        }
        existing_seps: List[str] = []
        if setting_row:
            try:
                existing_seps = json.loads(setting_row.separators or "[]")
            except Exception:
                existing_seps = []
        merged = list(dict.fromkeys(existing_seps + valid_seps))
        use_defaults_flag = bool(setting_row.use_defaults) if setting_row else True
        if setting_row:
            setting_row.separators = json.dumps(merged, ensure_ascii=False)
            setting_row.updated_at = now_ts
        else:
            db.add(
                NovelSeparatorSetting(
                    novel_title=folder_name,
                    separators=json.dumps(merged, ensure_ascii=False),
                    use_defaults=1,
                    updated_at=now_ts,
                )
            )

        effective_seps = compute_effective_separators(merged, use_defaults_flag)
        retro = apply_separators_retroactively(
            db,
            folder_name,
            effective_seps,
            reason_tag="decision_separator_apply",
        )
        undo_snap["excluded_batch_id"] = retro["batch_id"]
        undo_snap["excluded_count"] = retro["excluded_count"]
        payload["_undo_snapshot"] = undo_snap
        payload["detected_separators"] = valid_seps
        payload["retro_excluded_count"] = retro["excluded_count"]
        payload["retro_episodes_affected"] = retro["episodes_affected"]
        ev.verdict = "detected"
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        if retro["excluded_count"] > 0:
            return (
                True,
                f"구분선 {len(valid_seps)}개 등록 + 기존 {retro['episodes_affected']}화 {retro['excluded_count']}문단 자동 제외 완료",
            )
        return True, f"구분선 {len(valid_seps)}개 등록 완료"

    if ev.module_key == "book_tagging":
        folder_name = (ev.folder_name or "").strip()
        raw_tags = ov.get("tags") if isinstance(ov.get("tags"), list) else (payload.get("recommended_tags") or [])
        rec_tags = [t.strip() for t in raw_tags if isinstance(t, str) and t.strip()]
        if not folder_name or not rec_tags:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "추천 태그 없음"

        added_tag_ids: List[int] = []
        for tag_name in rec_tags[:10]:
            tag_row = db.query(Tag).filter(Tag.name == tag_name).first()
            if not tag_row:
                tag_row = Tag(name=tag_name)
                db.add(tag_row)
                db.flush()
            exists_bt = (
                db.query(BookTag)
                .filter(BookTag.book_folderName == folder_name, BookTag.tag_id == tag_row.id)
                .first()
            )
            if not exists_bt:
                db.add(BookTag(book_folderName=folder_name, tag_id=tag_row.id))
                added_tag_ids.append(tag_row.id)

        payload["_undo_snapshot"] = {
            "kind": "book_tagging",
            "folder_name": folder_name,
            "added_tag_ids": added_tag_ids,
        }
        payload["recommended_tags"] = rec_tags[:10]
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, f"태그 {len(rec_tags[:10])}개 적용 완료 (신규 {len(added_tag_ids)}개)"

    if ev.module_key == "illustration_match":
        illu_id = payload.get("illustration_id")
        rec_pid = normalize_after_pid(ov.get("recommended_pid") or payload.get("recommended_pid") or "")
        if not illu_id or not rec_pid:
            return False, "추천 PID 정보 없음"
        illu = db.query(NovelIllustration).filter(NovelIllustration.id == illu_id).first()
        if not illu:
            ev.applied = -1
            ev.updated_at = now_ts
            return False, "삽화 레코드 없음"
        payload["_undo_snapshot"] = {
            "kind": "illustration_match",
            "illustration_id": illu.id,
            "prev_after_pid": illu.after_pid,
            "prev_caption": illu.caption,
            "prev_updated_at": illu.updated_at,
        }
        illu.after_pid = rec_pid
        if ov.get("caption") is not None:
            illu.caption = str(ov.get("caption") or "").strip()
        illu.updated_at = now_ts
        payload["recommended_pid"] = rec_pid
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, f"삽화 after_pid를 '{rec_pid}'로 업데이트 완료"

    if ev.module_key == "reretranslate_routing":
        queue_id = payload.get("queue_id")
        if not queue_id and ev.entity_key.startswith("reret:"):
            raw_q = ev.entity_key.split(":", 1)[1]
            if raw_q.isdigit():
                queue_id = int(raw_q)
        rec_model = (ov.get("recommended_model") or payload.get("recommended_model") or ev.verdict or "gemini-3.6-flash").strip()
        edited_text = ov.get("edited_translated")

        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == queue_id).first() if queue_id else None
        trans = db.query(Translation).filter(Translation.id == q_item.translation_id).first() if q_item else None
        payload["_undo_snapshot"] = {
            "kind": "reretranslate_routing",
            "queue_id": q_item.id if q_item else None,
            "prev_ev_verdict": ev.verdict,
            "prev_model_used": q_item.model_used if q_item else None,
            "prev_queue_status": q_item.status if q_item else None,
            "prev_ai_translated": q_item.ai_translated_text if q_item else None,
            "translation_id": trans.id if trans else None,
            "prev_trans_translated": trans.translated if trans else None,
            "prev_trans_timestamp": trans.timestamp if trans else None,
            "prev_trans_updated_at": trans.updated_at if trans else None,
        }

        if edited_text is not None and str(edited_text).strip():
            final_txt = (strip_html_hallucinations(str(edited_text)) or "").strip()
            if trans:
                if reviewed_service.is_chapter_reviewed(trans.url, trans.folderName) and not ov.get("force_if_reviewed"):
                    return False, f"검수완료 잠금 회차 보호({trans.url})"
                trans.translated = final_txt
                trans.timestamp = now_ts
                trans.updated_at = now_ts
            if q_item:
                q_item.ai_translated_text = final_txt
                q_item.status = "approved"
                q_item.updated_at = now_ts
            msg = "직접 수정한 번역문을 DB에 즉시 반영하고 재번역 대기열을 완료 처리했습니다"
        else:
            if q_item:
                q_item.model_used = rec_model
                q_item.updated_at = now_ts
            payload["recommended_model"] = rec_model
            ev.verdict = rec_model
            msg = f"재재번역 추천 모델 '{rec_model}' 배정 완료"

        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, msg

    if ev.module_key == "character_disambig":
        tid = payload.get("translation_id")
        edited_text = ov.get("edited_translated")
        action = (ov.get("action") or ("apply_translation" if (edited_text is not None and str(edited_text).strip()) else "confirm_only")).strip()
        exc_word = (ov.get("exception_word") or "").strip()
        src_word = (payload.get("source") or "").strip()

        if action == "apply_translation" and tid:
            trans = db.query(Translation).filter(Translation.id == tid).first()
            if not trans:
                return False, "원본 Translation 레코드 없음"
            if reviewed_service.is_chapter_reviewed(trans.url, trans.folderName) and not ov.get("force_if_reviewed"):
                return False, f"검수완료 잠금 회차 보호({trans.url})"
            final_txt = (strip_html_hallucinations(str(edited_text if edited_text is not None else trans.translated or "")) or "").strip()
            if not final_txt:
                return False, "수정할 번역문이 비어 있습니다"
            payload["_undo_snapshot"] = {
                "kind": "character_disambig_trans",
                "translation_id": trans.id,
                "prev_translated": trans.translated,
                "prev_timestamp": trans.timestamp,
                "prev_updated_at": trans.updated_at,
            }
            trans.translated = final_txt
            trans.timestamp = now_ts
            trans.updated_at = now_ts
            payload["translated"] = final_txt
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "인명 교정 번역문 DB 반영 완료"

        if action == "add_exception":
            word_to_add = exc_word or src_word
            folder_name = (ev.folder_name or "").strip()
            if not folder_name or not word_to_add:
                return False, "제외 단어 또는 소설 폴더 정보가 없습니다"
            all_rules = load_character_rules()
            book_rules = all_rules.get(folder_name) or []
            added_to_rule = False
            for r in book_rules:
                if not isinstance(r, dict):
                    continue
                if not src_word or (r.get("source") or "").strip() == src_word:
                    excs = r.setdefault("exceptions", [])
                    if isinstance(excs, list) and word_to_add not in excs:
                        excs.append(word_to_add)
                        added_to_rule = True
            if added_to_rule:
                save_character_rules(all_rules)
            payload["_undo_snapshot"] = {
                "kind": "character_disambig_exception",
                "folder_name": folder_name,
                "source": src_word,
                "word": word_to_add if added_to_rule else None,
            }
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            invalidate_overview_cache()
            return True, f"오탐 예외 단어 '{word_to_add}' 규칙에 등록 완료"

        payload["_undo_snapshot"] = {"kind": "clean_ack"}
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, "인명 판정 확인/확정 완료"

    if ev.module_key == "web_ruby_audit":
        tid = payload.get("translation_id")
        trans = db.query(Translation).filter(Translation.id == tid).first() if tid else None
        if not trans and ev.target_url and payload.get("pid"):
            trans = (
                db.query(Translation)
                .filter(Translation.url == ev.target_url, Translation.pid == payload["pid"])
                .first()
            )
        if not trans:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "루비 판정 확인 완료 (매칭 DB 단락 없음)"

        if reviewed_service.is_chapter_reviewed(trans.url, trans.folderName) and not ov.get("force_if_reviewed"):
            return False, f"검수완료 잠금 회차 보호({trans.url})"

        edited_text = ov.get("edited_translated")
        if edited_text is None and ev.verdict != "standard_furigana":
            fresh_sugg = _suggest_ruby_paren_rewrite(trans.translated or "", "legacy_paren_to_ruby")
            edited_text = (
                fresh_sugg
                if fresh_sugg != (trans.translated or "")
                else payload.get("suggested_translated")
            )
        apply_clean_orig = bool(ov.get("apply_clean_original", True))

        payload["_undo_snapshot"] = {
            "kind": "web_ruby_audit",
            "translation_id": trans.id,
            "prev_translated": trans.translated,
            "prev_original": trans.original,
            "prev_timestamp": trans.timestamp,
            "prev_updated_at": trans.updated_at,
        }
        changed_parts: List[str] = []
        if edited_text is not None and str(edited_text).strip():
            final_txt = (strip_html_hallucinations(str(edited_text)) or "").strip()
            trans.translated = final_txt
            trans.timestamp = now_ts
            trans.updated_at = now_ts
            payload["db_translated"] = final_txt
            changed_parts.append("번역문 수정")
        clean_orig_src = (
            payload.get("clean_original_with_parens")
            if ov.get("use_paren_format")
            else (payload.get("ruby_marked_original") or payload.get("clean_original_with_parens"))
        )
        if apply_clean_orig and clean_orig_src:
            trans.original = str(clean_orig_src)
            trans.updated_at = now_ts
            payload["db_original"] = trans.original
            changed_parts.append("원문 루비 정제(｜단어《루비》)")

        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, f"원문 루비 검수 반영 완료 ({', '.join(changed_parts) or '확인'})"

    if ev.module_key == "ruby_paren_audit":
        tid = payload.get("translation_id")
        if not tid and ev.entity_key.startswith("rp:"):
            raw_tid = ev.entity_key.split(":", 1)[1]
            if raw_tid.isdigit():
                tid = int(raw_tid)
        trans = db.query(Translation).filter(Translation.id == tid).first() if tid else None
        if not trans:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "괄호·루비 판정 확인 완료 (매칭 DB 단락 없음)"

        if reviewed_service.is_chapter_reviewed(trans.url, trans.folderName) and not ov.get("force_if_reviewed"):
            return False, f"검수완료 잠금 회차 보호({trans.url})"

        eff_verdict = (ov.get("verdict") or ev.verdict or "normal_paren_keep").strip()
        if eff_verdict == "normal_paren_keep" and ov.get("edited_translated") is None:
            payload["_undo_snapshot"] = {"kind": "clean_ack"}
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, "일반 괄호 보존 확인 완료"

        raw_new = ov.get("edited_translated")
        if raw_new is None:
            fresh_sugg = _suggest_ruby_paren_rewrite(trans.translated or "", eff_verdict)
            raw_new = (
                fresh_sugg
                if fresh_sugg != (trans.translated or "")
                else payload.get("suggested_translated")
            )
        final_txt = (strip_html_hallucinations(str(raw_new or "")) or "").strip()
        if not final_txt:
            return False, "수정할 번역문이 비어 있어 반영할 수 없습니다"

        payload["_undo_snapshot"] = {
            "kind": "ruby_paren_audit",
            "translation_id": trans.id,
            "prev_ev_verdict": ev.verdict,
            "prev_translated": trans.translated,
            "prev_timestamp": trans.timestamp,
            "prev_updated_at": trans.updated_at,
        }
        trans.translated = final_txt
        trans.timestamp = now_ts
        trans.updated_at = now_ts
        payload["suggested_translated"] = final_txt
        payload["translated"] = final_txt
        ev.verdict = eff_verdict
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        invalidate_overview_cache()
        return True, f"괄호·루비 분리 반영 완료 ({eff_verdict})"

    if ev.module_key == "web_illustration_scan":
        book_name = (ev.folder_name or "미분류").strip()
        chapter_url = (ev.target_url or "").strip()
        chapter_title = (payload.get("episode_title") or "").strip()
        rec_pid = normalize_after_pid(ov.get("recommended_pid") or payload.get("recommended_pid") or "END")
        caption = str(ov.get("caption") if ov.get("caption") is not None else (payload.get("caption") or "")).strip()

        if payload.get("image_base64"):
            stored = store_illustration_image(book_name, image_base64=payload["image_base64"])
            illu = NovelIllustration(
                book_name=book_name,
                chapter_url=chapter_url,
                chapter_title=chapter_title,
                after_pid=rec_pid,
                sort_order=0,
                caption=caption,
                file_rel_path=stored["file_rel_path"],
                mime_type=stored["mime_type"],
                width=stored["width"],
                height=stored["height"],
                file_size=stored["file_size"],
                created_at=now_ts,
                updated_at=now_ts,
            )
            db.add(illu)
            db.flush()
        else:
            img_url = (ov.get("img_url") or payload.get("img_url") or "").strip()
            if not img_url:
                return False, "삽화 이미지 URL이 없습니다"
            illu = download_and_store_web_illustration(
                db,
                book_name=book_name,
                chapter_url=chapter_url,
                chapter_title=chapter_title,
                img_url=img_url,
                after_pid=rec_pid,
                caption=caption,
            )

        payload["_undo_snapshot"] = {
            "kind": "web_illustration_scan",
            "created_illustration_id": illu.id,
            "file_rel_path": illu.file_rel_path,
        }
        payload["recommended_pid"] = rec_pid
        payload["illustration_id"] = illu.id
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, f"원문 웹 삽화를 본문({rec_pid})에 등록 완료"

    if ev.module_key == "web_page_audit":
        edited_paras = ov.get("edited_paragraphs") if isinstance(ov.get("edited_paragraphs"), dict) else {}
        sync_origs = ov.get("sync_web_originals") if isinstance(ov.get("sync_web_originals"), dict) else {}
        prev_translations: Dict[str, Dict[str, Any]] = {}
        updated_cnt = 0

        target_tids: Set[int] = set()
        for k in list(edited_paras.keys()) + list(sync_origs.keys()):
            if str(k).isdigit():
                target_tids.add(int(k))

        if target_tids and ev.target_url and reviewed_service.is_chapter_reviewed(ev.target_url, ev.folder_name) and not ov.get("force_if_reviewed"):
            return False, f"검수완료 잠금 회차 보호({ev.target_url})"

        for tid_val in sorted(target_tids):
            trans = db.query(Translation).filter(Translation.id == tid_val).first()
            if not trans:
                continue
            new_t_raw = edited_paras.get(str(tid_val))
            if new_t_raw is None:
                new_t_raw = edited_paras.get(tid_val)
            new_o_raw = sync_origs.get(str(tid_val))
            if new_o_raw is None:
                new_o_raw = sync_origs.get(tid_val)

            changed_this = False
            snap_entry = {
                "original": trans.original,
                "translated": trans.translated,
                "timestamp": trans.timestamp,
                "updated_at": trans.updated_at,
            }
            if new_t_raw is not None:
                cleaned_t = (strip_html_hallucinations(str(new_t_raw)) or "").strip()
                if cleaned_t and cleaned_t != (trans.translated or ""):
                    trans.translated = cleaned_t
                    trans.timestamp = now_ts
                    trans.updated_at = now_ts
                    changed_this = True
            if new_o_raw is not None:
                cleaned_o = str(new_o_raw).strip()
                if cleaned_o and cleaned_o != (trans.original or ""):
                    trans.original = cleaned_o
                    trans.updated_at = now_ts
                    changed_this = True
            if changed_this:
                prev_translations[str(trans.id)] = snap_entry
                updated_cnt += 1

        if prev_translations:
            payload["_undo_snapshot"] = {
                "kind": "web_page_audit_edits",
                "prev_translations": prev_translations,
            }
            payload["applied_edits_count"] = updated_cnt
            ev.applied = 1
            ev.updated_at = now_ts
            _save_eval_payload(ev, payload)
            return True, f"원문 웹 진단 수정사항 {updated_cnt}개 문단 DB 반영 완료"

        payload["_undo_snapshot"] = {"kind": "clean_ack"}
        ev.applied = 1
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        return True, "원문 웹 진단 결과 확인 완료"

    return False, f"지원하지 않는 모듈: {ev.module_key}"


def undo_evaluation_record(db: Session, ev: DecisionEvaluation) -> Tuple[bool, str]:
    """
    DB 반영 완료(applied=1) 또는 무시(applied=-1) 처리된 판정 결과를
    원래의 반영 대기(applied=0) 상태로 100% 역복원(Undo)합니다 (요구사항 #5).
    """
    now_ts = int(time.time())
    if ev.applied == 0:
        return False, "이미 반영 대기 상태입니다."

    if ev.applied == -1:
        ev.applied = 0
        ev.updated_at = now_ts
        invalidate_overview_cache()
        return True, "무시 처리를 취소하고 반영 대기 상태로 복원했습니다."

    try:
        payload = json.loads(ev.payload_json or "{}")
    except Exception:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    snap = payload.pop("_undo_snapshot", None)
    if not isinstance(snap, dict):
        ev.applied = 0
        ev.updated_at = now_ts
        _save_eval_payload(ev, payload)
        invalidate_overview_cache()
        return True, "반영 상태를 대기열로 되돌렸습니다 (스냅샷 없는 이전 기록)."

    kind = snap.get("kind")

    if kind == "ai_review_triage_approve":
        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == snap.get("queue_id")).first()
        trans = db.query(Translation).filter(Translation.id == snap.get("translation_id")).first()
        if trans:
            trans.translated = snap.get("prev_trans_translated")
            if snap.get("prev_trans_timestamp") is not None:
                trans.timestamp = snap["prev_trans_timestamp"]
            trans.updated_at = snap.get("prev_trans_updated_at")
        if q_item:
            q_item.status = snap.get("prev_queue_status") or "pending_review"
            q_item.old_translated_text = snap.get("prev_old_translated")
            q_item.ai_translated_text = snap.get("prev_ai_translated")
            q_item.updated_at = now_ts
        if snap.get("prev_ev_verdict"):
            ev.verdict = snap["prev_ev_verdict"]

    elif kind == "ai_review_triage_reject":
        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == snap.get("queue_id")).first()
        if q_item:
            q_item.status = snap.get("prev_queue_status") or "pending_review"
            q_item.updated_at = now_ts
        if snap.get("prev_ev_verdict"):
            ev.verdict = snap["prev_ev_verdict"]

    elif kind == "semantic_audit":
        for qid in snap.get("created_queue_ids") or []:
            db.query(AiReviewQueue).filter(AiReviewQueue.id == qid).delete(synchronize_session=False)
        for qprev in snap.get("updated_queue_prevs") or []:
            q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == qprev.get("id")).first()
            if q_item:
                q_item.status = qprev.get("status") or "pending_review"
                q_item.ai_translated_text = qprev.get("ai_translated_text")
                q_item.updated_at = qprev.get("updated_at") or now_ts
        for tid_str, prev_tr in (snap.get("prev_translations") or {}).items():
            trans = db.query(Translation).filter(Translation.id == int(tid_str)).first()
            if trans:
                trans.translated = prev_tr.get("translated")
                if prev_tr.get("timestamp") is not None:
                    trans.timestamp = prev_tr["timestamp"]
                trans.updated_at = prev_tr.get("updated_at")
        for hl_id in snap.get("created_highlight_ids") or []:
            db.query(SentenceHighlight).filter(SentenceHighlight.id == hl_id).delete(synchronize_session=False)
        for hl_prev in snap.get("updated_highlight_prevs") or []:
            hl = db.query(SentenceHighlight).filter(SentenceHighlight.id == hl_prev.get("id")).first()
            if hl:
                hl.is_resolved = hl_prev.get("is_resolved", 0)
                hl.note = hl_prev.get("note")
                hl.translated = hl_prev.get("translated") or ""
                hl.updated_at = hl_prev.get("updated_at")

    elif kind == "separator_detect":
        folder_name = snap.get("folder_name")
        if folder_name:
            row = (
                db.query(NovelSeparatorSetting)
                .filter(NovelSeparatorSetting.novel_title == folder_name)
                .first()
            )
            if snap.get("existed"):
                if row:
                    row.separators = snap.get("prev_separators") or "[]"
                    row.updated_at = snap.get("prev_updated_at")
            elif row:
                db.delete(row)
        excluded_batch_id = snap.get("excluded_batch_id")
        if excluded_batch_id:
            undo_separator_retroactive_batch(db, excluded_batch_id)

    elif kind == "book_tagging":
        folder_name = snap.get("folder_name")
        added_ids = snap.get("added_tag_ids") or []
        if folder_name and added_ids:
            db.query(BookTag).filter(
                BookTag.book_folderName == folder_name,
                BookTag.tag_id.in_(added_ids),
            ).delete(synchronize_session=False)

    elif kind == "illustration_match":
        illu = db.query(NovelIllustration).filter(NovelIllustration.id == snap.get("illustration_id")).first()
        if illu:
            illu.after_pid = snap.get("prev_after_pid") or "END"
            illu.caption = snap.get("prev_caption")
            illu.updated_at = snap.get("prev_updated_at") or now_ts

    elif kind == "reretranslate_routing":
        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == snap.get("queue_id")).first() if snap.get("queue_id") else None
        trans = db.query(Translation).filter(Translation.id == snap.get("translation_id")).first() if snap.get("translation_id") else None
        if trans:
            trans.translated = snap.get("prev_trans_translated")
            if snap.get("prev_trans_timestamp") is not None:
                trans.timestamp = snap["prev_trans_timestamp"]
            trans.updated_at = snap.get("prev_trans_updated_at")
        if q_item:
            q_item.model_used = snap.get("prev_model_used")
            q_item.status = snap.get("prev_queue_status") or "pending_reretranslate"
            q_item.ai_translated_text = snap.get("prev_ai_translated")
            q_item.updated_at = now_ts
        if snap.get("prev_ev_verdict"):
            ev.verdict = snap["prev_ev_verdict"]

    elif kind == "character_disambig_trans":
        trans = db.query(Translation).filter(Translation.id == snap.get("translation_id")).first()
        if trans:
            trans.translated = snap.get("prev_translated")
            if snap.get("prev_timestamp") is not None:
                trans.timestamp = snap["prev_timestamp"]
            trans.updated_at = snap.get("prev_updated_at")

    elif kind == "character_disambig_exception":
        word = snap.get("word")
        folder_name = snap.get("folder_name")
        src_word = snap.get("source")
        if word and folder_name:
            all_rules = load_character_rules()
            modified = False
            for r in all_rules.get(folder_name) or []:
                if isinstance(r, dict) and (not src_word or (r.get("source") or "").strip() == src_word):
                    excs = r.get("exceptions")
                    if isinstance(excs, list) and word in excs:
                        r["exceptions"] = [e for e in excs if e != word]
                        modified = True
            if modified:
                save_character_rules(all_rules)

    elif kind == "web_ruby_audit":
        trans = db.query(Translation).filter(Translation.id == snap.get("translation_id")).first()
        if trans:
            trans.translated = snap.get("prev_translated")
            trans.original = snap.get("prev_original") or trans.original
            if snap.get("prev_timestamp") is not None:
                trans.timestamp = snap["prev_timestamp"]
            trans.updated_at = snap.get("prev_updated_at")

    elif kind == "ruby_paren_audit":
        trans = db.query(Translation).filter(Translation.id == snap.get("translation_id")).first()
        if trans:
            trans.translated = snap.get("prev_translated")
            if snap.get("prev_timestamp") is not None:
                trans.timestamp = snap["prev_timestamp"]
            trans.updated_at = snap.get("prev_updated_at")
        if snap.get("prev_ev_verdict"):
            ev.verdict = snap["prev_ev_verdict"]

    elif kind == "web_illustration_scan":
        illu_id = snap.get("created_illustration_id")
        if illu_id:
            db.query(NovelIllustration).filter(NovelIllustration.id == illu_id).delete(synchronize_session=False)
        if snap.get("file_rel_path"):
            delete_stored_file(snap["file_rel_path"])

    elif kind == "web_page_audit_edits":
        for tid_str, prev_tr in (snap.get("prev_translations") or {}).items():
            trans = db.query(Translation).filter(Translation.id == int(tid_str)).first()
            if trans:
                if prev_tr.get("original") is not None:
                    trans.original = prev_tr["original"]
                trans.translated = prev_tr.get("translated")
                if prev_tr.get("timestamp") is not None:
                    trans.timestamp = prev_tr["timestamp"]
                trans.updated_at = prev_tr.get("updated_at")

    ev.applied = 0
    ev.updated_at = now_ts
    _save_eval_payload(ev, payload)
    invalidate_overview_cache()
    return True, "DB 반영을 취소(Undo)하고 원래 상태로 복원했습니다."


# ---------------------------------------------------------------------------
# 각 모듈별 단일 배치 스텝 실행기 (1 Step = 1 API Call, TPM/RPD 안전 관리)
# ---------------------------------------------------------------------------

# 공통 1회 반분할 실행기는 decision_client.run_with_one_half_split 재사용
_run_with_one_half_split = run_with_one_half_split


def _execute_batch_with_single_safety_split(
    batch: List[Any],
    run_chunk_fn: Callable[[List[Any]], Dict[str, Any]],
    defer_items_fn: Callable[[List[Any], str], None],
    stop_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    다건 항목 배치 모듈용 1회 반분할 실행기.
    차단 시 딱 1번만 반으로 쪼개 실행하고, 실패한 반쪽(또는 양쪽 모두)은 추가 분할 없이 대기에 거치합니다.
    """
    if not batch:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": False}

    split_res = _run_with_one_half_split(batch, run_chunk_fn, stop_check)
    total_items = 0
    total_hits = 0
    total_applied = 0
    total_deferred = 0

    for ok, sub_items, res, err_msg in split_res["outcomes"]:
        if ok and isinstance(res, dict):
            total_items += int(res.get("items", 0))
            total_hits += int(res.get("hits", 0))
            total_applied += int(res.get("applied", 0))
        else:
            defer_items_fn(sub_items, err_msg or "safety_blocked")
            total_deferred += len(sub_items)

    return {
        "calls": split_res["calls"],
        "items": total_items,
        "hits": total_hits,
        "applied": total_applied,
        "deferred": total_deferred,
        "exhausted": False,
    }


def _execute_context_with_single_safety_split(
    fragments: List[Any],
    call_chunk_fn: Callable[[List[Any]], Any],
    defer_entity_fn: Callable[[str], None],
    stop_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    단일 엔티티(회차/작품/삽화)의 문맥 조각용 1회 반분할 실행기.
    차단 시 문맥 조각을 딱 1번만 반으로 쪼개 시도하고, 쪼갠 두 묶음 모두 실패하면
    추가 분할 없이 대기에 다시 거치(defer_entity_fn)하고 다음 대상으로 넘깁니다.
    """
    split_res = _run_with_one_half_split(fragments, call_chunk_fn, stop_check)
    ok_results = [res for ok, _, res, _ in split_res["outcomes"] if ok]
    if not ok_results:
        last_err = next(
            (err_msg for ok, _, _, err_msg in reversed(split_res["outcomes"]) if not ok and err_msg),
            "safety_blocked",
        )
        defer_entity_fn(last_err)
        return {
            "calls": split_res["calls"],
            "results": [],
            "deferred": True,
            "had_partial_block": False,
        }

    return {
        "calls": split_res["calls"],
        "results": ok_results,
        "deferred": False,
        "had_partial_block": len(split_res["outcomes"]) > len(ok_results),
    }


def _step_ai_review_triage(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    excluded_folders = _get_excluded_decision_folders(db)
    excluded_ids = _get_evaluated_id_set(db, "ai_review_triage", "queue:") | _extract_prefixed_ids(skip_set, "queue:")
    rows = _fetch_pending_queue_batch(
        db,
        status="pending_review",
        excluded_folders=excluded_folders,
        excluded_ids=excluded_ids,
        limit=AI_REVIEW_TRIAGE_BATCH_SIZE,
    )
    if not rows:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    # 로컬 tools/hdtrans 엔진으로 배치 원문 검수 초안을 1회 호출로 사전 생성 (API 쿼터 0 소모)
    hd_draft_by_qid: Dict[int, str] = {}
    hd_drafts_list = generate_hdtrans_drafts_for_texts([q_item.original_text or "" for q_item, _, _ in rows])
    for (q_item, _, _), hd_txt in zip(rows, hd_drafts_list, strict=False):
        if hd_txt:
            hd_draft_by_qid[q_item.id] = hd_txt

    def _run_chunk(sub_rows):
        lines = [
            "다음 일본어 라이트노벨 문단의 [원문], [기존], [AI번역]을 비교해 AI번역의 품질을 판정하세요.",
            "판정 기준: approve_ai(원문 의미·뉘앙스·어조 정상 승인), needs_human(애매함·고유명사 수동 확인), reject_reretranslate(오역·누락·번역투 불량으로 재번역).",
            "",
        ]
        questions: Dict[str, Dict[str, Any]] = {}
        meta_by_qkey: Dict[str, Tuple[AiReviewQueue, Optional[str], Optional[str]]] = {}

        for q_item, folder_name, url in sub_rows:
            qkey = f"q_{q_item.id}"
            hd_draft = hd_draft_by_qid.get(q_item.id, "")
            old_txt = (q_item.old_translated_text or "").strip()
            ai_txt = (q_item.ai_translated_text or "").strip()
            has_distinct_ai = bool(ai_txt and ai_txt != old_txt)
            candidate_txt = ai_txt if has_distinct_ai else (hd_draft or ai_txt)
            lines.append(
                f"[ID:{q_item.id}] 원문: {(q_item.original_text or '')[:300]} | "
                f"기존: {old_txt[:220]} | "
                f"AI번역: {candidate_txt[:300]}"
            )
            questions[qkey] = {
                "type": "choice",
                "instructions": f"ID:{q_item.id} 판정",
                "criteria": {
                    "approve_ai": "정상 승인",
                    "needs_human": "수동 확인",
                    "reject_reretranslate": "오역·재번역",
                },
            }
            meta_by_qkey[qkey] = (q_item, folder_name, url)

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="ai_review_triage",
            target_label=f"AI검수 배치 {len(sub_rows)}건 (#{sub_rows[0][0].id}~#{sub_rows[-1][0].id})",
            items_processed=len(sub_rows),
            hits_counter=lambda ans: sum(
                1 for v in ans.values() if isinstance(v, dict) and v.get("choice") in ("approve_ai", "reject_reretranslate")
            ),
            stop_check=stop_check,
        )

        answers = res.get("answers") or {}
        applied_cnt = 0
        hits = 0
        for qkey, (q_item, folder_name, url) in meta_by_qkey.items():
            ans = answers.get(qkey) or {}
            verdict = str(ans.get("choice") or "needs_human")
            conf = float(ans.get("confidence") or 0.0)
            if verdict in ("approve_ai", "reject_reretranslate"):
                hits += 1
            hd_draft = hd_draft_by_qid.get(q_item.id, "")
            old_txt = (q_item.old_translated_text or "").strip()
            ai_txt = (q_item.ai_translated_text or "").strip()
            # AI 검수 큐에 신규 번역 초안이 없거나 기존 번역과 동일한 경우 hdTrans 초안을 검수 초안으로 채움
            eff_ai_txt = q_item.ai_translated_text
            if hd_draft and (not ai_txt or ai_txt == old_txt):
                eff_ai_txt = hd_draft
                if not q_item.ai_translated_text or q_item.ai_translated_text.strip() == old_txt:
                    q_item.ai_translated_text = hd_draft
            ev = _upsert_evaluation(
                db,
                module_key="ai_review_triage",
                entity_key=f"queue:{q_item.id}",
                folder_name=folder_name,
                target_url=url,
                verdict=verdict,
                confidence=conf,
                score=None,
                applied=0,
                payload={
                    "queue_id": q_item.id,
                    "translation_id": q_item.translation_id,
                    "original_text": q_item.original_text,
                    "old_translated_text": q_item.old_translated_text,
                    "ai_translated_text": eff_ai_txt,
                    "hdtrans_draft": hd_draft,
                    "probabilities": ans.get("probabilities") or {},
                },
            )
            if auto_apply and conf >= 0.90 and verdict in ("approve_ai", "reject_reretranslate"):
                ok, _ = apply_evaluation_record(db, ev)
                if ok:
                    applied_cnt += 1

        db.commit()
        return {"calls": 1, "items": len(sub_rows), "hits": hits, "applied": applied_cnt, "exhausted": False}

    def _defer_rows(failed_rows, err_msg: str):
        for q_item, _, _ in failed_rows:
            skip_set.add(f"queue:{q_item.id}")
        logger.info(
            f"[DecisionSplit] ai_review_triage {len(failed_rows)}건 정책 차단으로 대기 거치 및 다음 묶음 이동 ({err_msg[:120]})"
        )

    return _execute_batch_with_single_safety_split(rows, _run_chunk, _defer_rows, stop_check)


def _step_separator_detect(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    normal_books = _get_normal_books(db)
    sep_configured = {r[0] for r in db.query(NovelSeparatorSetting.novel_title).all() if r[0]}
    sep_evaluated = {
        r[0]
        for r in db.query(DecisionEvaluation.folder_name)
        .filter(DecisionEvaluation.module_key == "separator_detect", DecisionEvaluation.folder_name.isnot(None))
        .all()
    }
    target_book = next(
        (b for b in normal_books if b not in sep_configured and b not in sep_evaluated and f"book:{b}" not in skip_set),
        None,
    )
    if not target_book:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    ep_rows = (
        db.query(Translation.url)
        .filter(Translation.folderName == target_book, Translation.url.isnot(None))
        .group_by(Translation.url)
        .order_by(func.max(Translation.id).desc())
        .limit(5)
        .all()
    )
    ep_urls = [r[0] for r in ep_rows if r[0]][:2]
    para_fragments: List[Dict[str, Any]] = []
    for ep_idx, ep_url in enumerate(ep_urls, start=1):
        paras = (
            db.query(Translation)
            .filter(Translation.folderName == target_book, Translation.url == ep_url)
            .order_by(Translation.id.asc())
            .all()
        )
        if not paras:
            continue
        if len(paras) <= 15:
            split_idx = max(1, len(paras) // 2)
            top_slice = paras[:split_idx]
            bot_slice = paras[split_idx:]
        else:
            top_slice = paras[:15]
            bot_slice = paras[max(15, len(paras) - 25):]
        for idx, p in enumerate(top_slice, start=1):
            txt = (p.original or "").strip()
            if txt:
                para_fragments.append({
                    "section": f"회차 {ep_idx} 상단",
                    "key": f"T{ep_idx}_{idx}",
                    "text": txt,
                    "is_top": True,
                    "ep_idx": ep_idx,
                    "ep_url": ep_url,
                })
        for idx, p in enumerate(bot_slice, start=1):
            txt = (p.original or "").strip()
            if txt:
                para_fragments.append({
                    "section": f"회차 {ep_idx} 하단",
                    "key": f"B{ep_idx}_{idx}",
                    "text": txt,
                    "is_top": False,
                    "ep_idx": ep_idx,
                    "ep_url": ep_url,
                })

    if not ep_urls or not para_fragments:
        _upsert_evaluation(
            db,
            module_key="separator_detect",
            entity_key=f"book:{target_book}",
            folder_name=target_book,
            target_url=ep_urls[0] if ep_urls else None,
            verdict="no_eligible_episode",
            confidence=1.0,
            score=None,
            applied=-1,
            payload={"detected_separators": []},
        )
        db.commit()
        return {"calls": 0, "items": 1, "hits": 0, "applied": 0, "deferred": 0, "exhausted": False}

    def _call_sep_chunk(sub_frags: List[Dict[str, Any]]) -> Tuple[List[str], List[float], Any, Any, List[Dict[str, Any]]]:
        slice_lines: List[str] = [f"소설 '{target_book}'의 대표 회차 상단·하단 문단입니다. 본문과 작가 머리말/후기를 구분하는 경계 문단을 찾으세요."]
        top_criteria: Dict[str, str] = {"NONE": "머리말 구분선 없음"}
        bot_criteria: Dict[str, str] = {"NONE": "후기 구분선 없음"}
        key_to_meta: Dict[str, Dict[str, Any]] = {}
        last_section: Optional[str] = None

        for frag in sub_frags:
            if frag["section"] != last_section:
                slice_lines.append(f"\n=== {frag['section']} ===")
                last_section = frag["section"]
            k = frag["key"]
            txt = frag["text"]
            slice_lines.append(f"[{k}] {txt[:140]}")
            if frag["is_top"]:
                if len(txt) <= 45 and len(top_criteria) < 40:
                    top_criteria[k] = txt[:45]
                    key_to_meta[k] = {
                        "text": txt,
                        "ep_idx": frag.get("ep_idx"),
                        "ep_url": frag.get("ep_url"),
                    }
            else:
                if len(txt) <= 45 and len(bot_criteria) < 60:
                    bot_criteria[k] = txt[:45]
                    key_to_meta[k] = {
                        "text": txt,
                        "ep_idx": frag.get("ep_idx"),
                        "ep_url": frag.get("ep_url"),
                    }

        questions: Dict[str, Dict[str, Any]] = {
            "has_preface": {
                "type": "noul",
                "instructions": "회차 본문 시작 전에 작가 머리말/공지/인사말 영역이 있습니까?",
            },
            "has_afterword": {
                "type": "noul",
                "instructions": "회차 본문 종료 후에 작가 후기/감사인사/홍보/공지 영역이 있습니까?",
            },
        }
        if len(top_criteria) > 1:
            questions["preface_sep"] = {
                "type": "choice",
                "instructions": "머리말과 본문을 가르는 경계 구분선 문단 키를 고르세요(없으면 NONE).",
                "criteria": top_criteria,
            }
        if len(bot_criteria) > 1:
            questions["afterword_sep"] = {
                "type": "choice",
                "instructions": "본문과 작가 후기를 가르는 경계 구분선 문단 키를 고르세요(없으면 NONE).",
                "criteria": bot_criteria,
            }

        res = call_decisions_api(
            "\n".join(slice_lines),
            questions,
            module_key="separator_detect",
            target_label=f"구분선 탐지: {target_book}",
            items_processed=1,
            hits_counter=lambda ans: 1
            if (
                (ans.get("preface_sep") or {}).get("choice", "NONE") != "NONE"
                or (ans.get("afterword_sep") or {}).get("choice", "NONE") != "NONE"
            )
            else 0,
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        part_detected: List[str] = []
        part_confs: List[float] = []
        part_matches: List[Dict[str, Any]] = []
        for qname, role in (("preface_sep", "preface"), ("afterword_sep", "afterword")):
            a = answers.get(qname) or {}
            chosen = a.get("choice")
            c_val = float(a.get("confidence") or 0.0)
            if chosen and chosen != "NONE" and chosen in key_to_meta:
                meta = key_to_meta[chosen]
                sep_txt = str(meta.get("text") or "").strip()
                if sep_txt:
                    part_matches.append({
                        "role": role,
                        "key": chosen,
                        "separator": sep_txt,
                        "ep_idx": meta.get("ep_idx"),
                        "ep_url": meta.get("ep_url"),
                        "confidence": round(c_val, 4),
                    })
                if sep_txt and sep_txt not in DEFAULT_GLOBAL_SEPARATORS and sep_txt not in part_detected:
                    part_detected.append(sep_txt)
                    part_confs.append(c_val)
        pref_prob = (answers.get("has_preface") or {}).get("noul")
        aft_prob = (answers.get("has_afterword") or {}).get("noul")
        if not part_confs:
            part_confs.append(float((answers.get("has_afterword") or {}).get("confidence") or 0.8))
        return part_detected, part_confs, pref_prob, aft_prob, part_matches

    def _defer_book(err_msg: str):
        skip_set.add(f"book:{target_book}")
        logger.info(f"[DecisionSplit] separator_detect '{target_book}' 차단으로 대기 거치 및 다음 작품 이동 ({err_msg[:120]})")

    split_out = _execute_context_with_single_safety_split(para_fragments, _call_sep_chunk, _defer_book, stop_check)
    if split_out["deferred"]:
        return {"calls": split_out["calls"], "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}

    detected: List[str] = []
    confs: List[float] = []
    has_pref_vals: List[float] = []
    has_aft_vals: List[float] = []
    matched_samples: List[Dict[str, Any]] = []
    seen_match_keys: Set[Tuple[Any, Any, Any]] = set()
    preface_urls: List[str] = []
    afterword_urls: List[str] = []
    for part_det, part_confs, pref_p, aft_p, part_matches in split_out["results"]:
        for sep_txt in part_det:
            if sep_txt not in detected:
                detected.append(sep_txt)
        confs.extend(part_confs)
        if pref_p is not None:
            has_pref_vals.append(float(pref_p))
        if aft_p is not None:
            has_aft_vals.append(float(aft_p))
        for m in part_matches:
            mk_tuple = (m.get("role"), m.get("ep_url"), m.get("separator"))
            if mk_tuple not in seen_match_keys:
                seen_match_keys.add(mk_tuple)
                matched_samples.append(m)
            m_url = m.get("ep_url")
            if m.get("role") == "preface" and m_url and m_url not in preface_urls:
                preface_urls.append(m_url)
            elif m.get("role") == "afterword" and m_url and m_url not in afterword_urls:
                afterword_urls.append(m_url)

    resolved_target_url = (
        (preface_urls[0] if preface_urls else None)
        or (afterword_urls[0] if afterword_urls else None)
        or ep_urls[0]
    )
    verdict = "detected" if detected else "none_detected"
    best_conf = max(confs) if confs else 0.8
    ev = _upsert_evaluation(
        db,
        module_key="separator_detect",
        entity_key=f"book:{target_book}",
        folder_name=target_book,
        target_url=resolved_target_url,
        verdict=verdict,
        confidence=best_conf,
        score=None,
        applied=0 if detected else 1,
        payload={
            "detected_separators": detected,
            "has_preface_prob": max(has_pref_vals) if has_pref_vals else None,
            "has_afterword_prob": max(has_aft_vals) if has_aft_vals else None,
            "sample_urls": ep_urls,
            "preface_url": preface_urls[0] if preface_urls else None,
            "afterword_url": afterword_urls[0] if afterword_urls else None,
            "matched_samples": matched_samples,
            "partial_safety_skipped": split_out["had_partial_block"],
        },
    )
    applied_cnt = 0
    if auto_apply and detected and best_conf >= 0.88:
        ok, _ = apply_evaluation_record(db, ev)
        if ok:
            applied_cnt = 1

    db.commit()
    if applied_cnt > 0:
        notify_separators_updated(target_book)
    return {"calls": split_out["calls"], "items": 1, "hits": len(detected), "applied": applied_cnt, "deferred": 0, "exhausted": False}


def audit_single_episode_semantic(
    db: Session,
    *,
    ep_url: str,
    folder_name: Optional[str],
    ep_title: Optional[str],
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """단일 회차(`ep_url`)의 의미 오역·누락·환각 여부를 Decisions API로 감사하고 결과를 저장합니다."""
    skip_set = skip_keys if skip_keys is not None else set()
    paras = (
        db.query(Translation)
        .filter(
            Translation.url == ep_url,
            Translation.translated.isnot(None),
            Translation.translated != "",
        )
        .order_by(Translation.id.asc())
        .all()
    )

    auditable = [
        p for p in paras if not is_pure_punctuation_only(p.original) and len((p.original or "").strip()) >= 2
    ][:120]

    if not auditable:
        _upsert_evaluation(
            db,
            module_key="semantic_audit",
            entity_key=f"ep:{ep_url}",
            folder_name=folder_name,
            target_url=ep_url,
            verdict="clean",
            confidence=1.0,
            score=None,
            applied=1,
            payload={"flagged": [], "episode_title": ep_title},
        )
        db.commit()
        invalidate_overview_cache()
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": False}

    def _call_audit_chunk(sub_paras: List[Translation]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, int]:
        lines = [
            f"일본어 웹소설 '{folder_name}' ({ep_title or ep_url}) 문단별 원문↔한국어 번역문 대조 목록입니다.",
            "각 문단에 원문 대비 심각한 오역·누락·환각·번역거절 오류가 있으면 예, 정상이면 아니오로 답하세요.",
            "",
        ]
        questions: Dict[str, Dict[str, Any]] = {}
        by_qkey: Dict[str, Translation] = {}
        for p in sub_paras:
            qkey = f"p_{p.id}"
            lines.append(f"[#{p.id}] {(p.original or '')[:260]} => {(p.translated or '')[:260]}")
            questions[qkey] = {
                "type": "noul",
                "instructions": f"#{p.id}: 오역·누락?",
            }
            by_qkey[qkey] = p

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="semantic_audit",
            target_label=f"회차 감사: {folder_name} / {(ep_title or ep_url)[:60]} ({len(sub_paras)}문단)",
            items_processed=len(sub_paras),
            hits_counter=lambda ans: sum(
                1 for v in ans.values() if isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.85
            ),
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        part_flagged: List[Dict[str, Any]] = []
        part_near_miss: List[Dict[str, Any]] = []
        part_max_prob = 0.0
        for qkey, p in by_qkey.items():
            ans = answers.get(qkey) or {}
            prob = float(ans.get("noul") or 0.0)
            part_max_prob = max(part_max_prob, prob)
            if prob >= 0.85:
                part_flagged.append({
                    "translation_id": p.id,
                    "pid": p.pid,
                    "prob": round(prob, 3),
                    "original": p.original,
                    "translated": p.translated,
                })
            elif prob >= 0.25:
                part_near_miss.append({
                    "translation_id": p.id,
                    "pid": p.pid,
                    "prob": round(prob, 3),
                    "original": p.original,
                    "translated": p.translated,
                })
        return part_flagged, part_near_miss, part_max_prob, len(sub_paras)

    def _defer_ep(err_msg: str):
        skip_set.add(f"ep:{ep_url}")
        logger.info(f"[DecisionSplit] semantic_audit '{ep_url}' 차단으로 대기 거치 및 다음 회차 이동 ({err_msg[:120]})")

    chunks = [
        auditable[i : i + SEMANTIC_AUDIT_CHUNK_SIZE]
        for i in range(0, len(auditable), SEMANTIC_AUDIT_CHUNK_SIZE)
    ]
    total_calls = 0
    ok_results: List[Tuple[List[Dict[str, Any]], List[Dict[str, Any]], float, int]] = []
    had_any_partial_block = False
    last_chunk_err = "safety_blocked"

    for chunk in chunks:
        chunk_err_holder: List[str] = []
        split_out = _execute_context_with_single_safety_split(
            chunk,
            _call_audit_chunk,
            lambda msg, _h=chunk_err_holder: _h.append(msg),
            stop_check,
        )
        total_calls += int(split_out["calls"])
        if split_out["deferred"]:
            had_any_partial_block = True
            if chunk_err_holder:
                last_chunk_err = chunk_err_holder[-1]
        else:
            ok_results.extend(split_out["results"])
            if split_out["had_partial_block"]:
                had_any_partial_block = True

    if not ok_results:
        _defer_ep(last_chunk_err)
        return {"calls": total_calls, "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}

    flagged: List[Dict[str, Any]] = []
    near_miss_candidates: List[Dict[str, Any]] = []
    max_prob = 0.0
    total_checked = 0
    for part_flagged, part_near, part_max, part_len in ok_results:
        flagged.extend(part_flagged)
        near_miss_candidates.extend(part_near)
        max_prob = max(max_prob, part_max)
        total_checked += part_len

    near_miss_candidates.sort(key=lambda x: x.get("prob", 0.0), reverse=True)
    verdict = "mistranslated" if flagged else "clean"
    conf_val = max_prob if flagged else (1.0 - max_prob)
    ev = _upsert_evaluation(
        db,
        module_key="semantic_audit",
        entity_key=f"ep:{ep_url}",
        folder_name=folder_name,
        target_url=ep_url,
        verdict=verdict,
        confidence=conf_val,
        score=None,
        applied=0 if flagged else 1,
        payload={
            "episode_title": ep_title,
            "checked_count": total_checked,
            "flagged": flagged,
            "near_miss_candidates": near_miss_candidates[:15],
            "max_prob": round(max_prob, 4),
            "partial_safety_skipped": had_any_partial_block,
        },
    )
    applied_cnt = 0
    if auto_apply and flagged:
        ok, _ = apply_evaluation_record(db, ev)
        if ok:
            applied_cnt = len(flagged)

    db.commit()
    invalidate_overview_cache()
    return {"calls": total_calls, "items": total_checked, "hits": len(flagged), "applied": applied_cnt, "deferred": 0, "exhausted": False}


def _step_semantic_audit(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    normal_books = _get_normal_books(db)
    audited_urls = {
        ek[3:]
        for (ek,) in db.query(DecisionEvaluation.entity_key)
        .filter(DecisionEvaluation.module_key == "semantic_audit")
        .all()
        if ek and ek.startswith("ep:")
    }
    target: Optional[Tuple[str, str, Optional[str]]] = None
    for book in normal_books:
        ep_rows = (
            db.query(Translation.url, Translation.title)
            .filter(
                Translation.folderName == book,
                Translation.url.isnot(None),
                Translation.translated.isnot(None),
                Translation.translated != "",
            )
            .group_by(Translation.url)
            .order_by(func.max(Translation.id).desc())
            .all()
        )
        for ep_url, ep_title in ep_rows:
            if ep_url and ep_url not in audited_urls and f"ep:{ep_url}" not in skip_set:
                target = (ep_url, book, ep_title)
                break
        if target:
            break

    if not target:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    ep_url, folder_name, ep_title = target
    return audit_single_episode_semantic(
        db,
        ep_url=ep_url,
        folder_name=folder_name,
        ep_title=ep_title,
        auto_apply=auto_apply,
        stop_check=stop_check,
        skip_keys=skip_set,
    )


def audit_ruby_paren_rows(
    db: Session,
    rows: List[Translation],
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """주어진 Translation 행 묶음에 대해 일반 괄호 vs 루비 괄호 구분 판정을 수행합니다."""
    skip_set = skip_keys if skip_keys is not None else set()
    if not rows:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": False}

    def _run_chunk(sub_rows: List[Translation]) -> Dict[str, Any]:
        lines = [
            "다음 일본어 원문과 한국어 번역문에 포함된 `단어(내용)` 또는 `단어《내용》` 표기가 루비용 괄호인지 일반 부연·강조 괄호인지 구분하세요.",
            "- 일반 설명·속마음·주석 괄호(`그녀(소꿉친구)` 등) 또는 이미 ｜로 표시된 루비는 normal_paren_keep으로 유지합니다.",
            "- 번역문 소괄호에 들어간 고유명사 독음·이명·별칭·외래어 루비(`빙탄환(아이스 불릿)`)는 legacy_paren_to_ruby(`｜단어《루비》`) 대상입니다.",
            "- 앞 단어에 붙여 쓴 일반 이중화살괄호 강조·칭호(`성녀에게서《비밀》`)는 angle_not_ruby_fix로 공백 분리 대상입니다.",
            "- ｜가 빠진 진짜 루비 `단어《루비》`는 ruby_add_pipe 대상입니다.",
            "",
        ]
        questions: Dict[str, Dict[str, Any]] = {}
        meta: Dict[str, Translation] = {}
        for tr in sub_rows:
            qk = f"rp_{tr.id}"
            lines.append(
                f"[#{tr.id} {tr.folderName or '미분류'}] 원문: {(tr.original or '')[:240]} => 번역: {(tr.translated or '')[:260]}"
            )
            questions[qk] = {
                "type": "choice",
                "instructions": f"#{tr.id} 괄호 유형",
                "criteria": {
                    "legacy_paren_to_ruby": "루비 소괄호->｜단어《루비》",
                    "angle_not_ruby_fix": "일반 화살괄호 공백 분리",
                    "ruby_add_pipe": "루비 화살괄호 ｜ 추가",
                    "normal_paren_keep": "일반 괄호·정상 루비 유지",
                },
            }
            meta[qk] = tr

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="ruby_paren_audit",
            target_label=f"괄호·루비 구분 {len(sub_rows)}건 (#{sub_rows[0].id}~#{sub_rows[-1].id})",
            items_processed=len(sub_rows),
            hits_counter=lambda ans: sum(
                1
                for v in ans.values()
                if isinstance(v, dict)
                and v.get("choice") in ("legacy_paren_to_ruby", "angle_not_ruby_fix", "ruby_add_pipe")
            ),
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        applied_cnt = 0
        hits = 0
        for qk, tr in meta.items():
            ans = answers.get(qk) or {}
            verdict = str(ans.get("choice") or "normal_paren_keep")
            conf = float(ans.get("confidence") or 0.0)
            suggested = _suggest_ruby_paren_rewrite(tr.translated or "", verdict)
            needs_change = verdict != "normal_paren_keep" and suggested != (tr.translated or "")
            if needs_change:
                hits += 1
            ev = _upsert_evaluation(
                db,
                module_key="ruby_paren_audit",
                entity_key=f"rp:{tr.id}",
                folder_name=tr.folderName,
                target_url=tr.url,
                verdict=verdict if (needs_change or verdict == "normal_paren_keep") else "normal_paren_keep",
                confidence=conf,
                score=None,
                applied=0 if needs_change else 1,
                payload={
                    "translation_id": tr.id,
                    "pid": tr.pid,
                    "episode_title": tr.title,
                    "original": tr.original,
                    "translated": tr.translated,
                    "suggested_translated": suggested,
                    "probabilities": ans.get("probabilities") or {},
                },
            )
            if auto_apply and needs_change and conf >= 0.90:
                ok, _ = apply_evaluation_record(db, ev)
                if ok:
                    applied_cnt += 1

        db.commit()
        adjust_ruby_paren_cache(-len(sub_rows))
        return {"calls": 1, "items": len(sub_rows), "hits": hits, "applied": applied_cnt, "exhausted": False}

    def _defer_rows(failed_rows: List[Translation], err_msg: str):
        for tr in failed_rows:
            skip_set.add(f"rp:{tr.id}")
        logger.info(
            f"[DecisionSplit] ruby_paren_audit {len(failed_rows)}건 차단으로 대기 거치 및 다음 묶음 이동 ({err_msg[:120]})"
        )

    return _execute_batch_with_single_safety_split(rows, _run_chunk, _defer_rows, stop_check)


def _step_ruby_paren_audit(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    excluded_folders = _get_excluded_decision_folders(db)
    excluded_ids = _get_evaluated_id_set(db, "ruby_paren_audit", "rp:") | _extract_prefixed_ids(skip_set, "rp:")
    rows = _fetch_ruby_paren_batch(
        db,
        excluded_folders=excluded_folders,
        excluded_ids=excluded_ids,
        limit=RUBY_PAREN_AUDIT_BATCH_SIZE,
    )
    if not rows:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}
    return audit_ruby_paren_rows(
        db,
        rows,
        auto_apply=auto_apply,
        stop_check=stop_check,
        skip_keys=skip_set,
    )


def _step_reretranslate_routing(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    excluded_folders = _get_excluded_decision_folders(db)
    excluded_ids = _get_evaluated_id_set(db, "reretranslate_routing", "reret:") | _extract_prefixed_ids(skip_set, "reret:")
    rows = _fetch_pending_queue_batch(
        db,
        status="pending_reretranslate",
        excluded_folders=excluded_folders,
        excluded_ids=excluded_ids,
        limit=40,
    )
    if not rows:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    def _run_chunk(sub_rows):
        lines = [
            "거절된 일본어 문장을 재번역할 때 필요한 모델 등급을 난이도 기준으로 선택하세요.",
            "기준: gemini-3.5-flash(단순 짧은 문장), gemini-3.6-flash(일반 서술·대화), gemini-3.7-flash(감정·구어체·복문), gemini-3.8-flash(고난도 은유·소형가나·고유명사 밀집).",
            "",
        ]
        questions: Dict[str, Dict[str, Any]] = {}
        meta: Dict[str, Tuple[AiReviewQueue, Optional[str], Optional[str]]] = {}
        for q_item, folder_name, url in sub_rows:
            qkey = f"r_{q_item.id}"
            lines.append(f"[ID:{q_item.id}] {(q_item.original_text or '')[:300]}")
            questions[qkey] = {
                "type": "choice",
                "instructions": f"ID:{q_item.id} 모델",
                "criteria": {
                    "gemini-3.5-flash": "단순 문장",
                    "gemini-3.6-flash": "일반 서술·대화",
                    "gemini-3.7-flash": "감정·구어·복문",
                    "gemini-3.8-flash": "고난도 은유·고유명사",
                },
            }
            meta[qkey] = (q_item, folder_name, url)

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="reretranslate_routing",
            target_label=f"재번역 난이도 라우팅 {len(sub_rows)}건",
            items_processed=len(sub_rows),
            hits_counter=lambda ans: len(ans),
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        applied_cnt = 0
        for qkey, (q_item, folder_name, url) in meta.items():
            ans = answers.get(qkey) or {}
            rec_model = str(ans.get("choice") or "gemini-3.6-flash")
            conf = float(ans.get("confidence") or 0.0)
            ev = _upsert_evaluation(
                db,
                module_key="reretranslate_routing",
                entity_key=f"reret:{q_item.id}",
                folder_name=folder_name,
                target_url=url,
                verdict=rec_model,
                confidence=conf,
                score=None,
                applied=0,
                payload={
                    "queue_id": q_item.id,
                    "original_text": q_item.original_text,
                    "old_translated_text": q_item.old_translated_text,
                    "recommended_model": rec_model,
                    "probabilities": ans.get("probabilities") or {},
                },
            )
            if auto_apply:
                ok, _ = apply_evaluation_record(db, ev)
                if ok:
                    applied_cnt += 1
        db.commit()
        return {"calls": 1, "items": len(sub_rows), "hits": len(sub_rows), "applied": applied_cnt, "exhausted": False}

    def _defer_rows(failed_rows, err_msg: str):
        for q_item, _, _ in failed_rows:
            skip_set.add(f"reret:{q_item.id}")
        logger.info(
            f"[DecisionSplit] reretranslate_routing {len(failed_rows)}건 정책 차단으로 대기 거치 및 다음 묶음 이동 ({err_msg[:120]})"
        )

    return _execute_batch_with_single_safety_split(rows, _run_chunk, _defer_rows, stop_check)


def _step_character_disambig(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    normal_books_set = set(_get_normal_books(db))
    all_rules = load_character_rules()
    evaluated_keys = {
        r[0]
        for r in db.query(DecisionEvaluation.entity_key)
        .filter(DecisionEvaluation.module_key == "character_disambig")
        .all()
    }

    candidates: List[Dict[str, Any]] = []
    for folder_name, rules in all_rules.items():
        if folder_name not in normal_books_set:
            continue
        for rule in (rules or []):
            if not isinstance(rule, dict) or not rule.get("enabled", True):
                continue
            src = (rule.get("source") or "").strip()
            tgt = (rule.get("target") or "").strip()
            if not src or not tgt:
                continue
            rows = (
                db.query(Translation)
                .filter(Translation.folderName == folder_name, Translation.original.contains(src))
                .limit(200)
                .all()
            )
            for row in rows:
                ek = f"char:{row.id}:{src}"
                if ek in evaluated_keys or ek in skip_set:
                    continue
                is_miss, _, _ = check_rule_missing_status(row.original or "", row.translated or "", rule)
                if is_miss:
                    candidates.append({
                        "entity_key": ek,
                        "row": row,
                        "source": src,
                        "target": tgt,
                        "desc": rule.get("description") or "",
                    })
                    if len(candidates) >= 35:
                        break
            if len(candidates) >= 35:
                break
        if len(candidates) >= 35:
            break

    if not candidates:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    def _run_chunk(sub_cands):
        lines = ["일본어 원문의 한자/단어가 실제 등장인물·고유명사로 쓰였는지(예) 아니면 일반 단어(아니오)인지 판별하세요.", ""]
        questions: Dict[str, Dict[str, Any]] = {}
        by_qkey: Dict[str, Dict[str, Any]] = {}

        for idx, c in enumerate(sub_cands, start=1):
            row = c["row"]
            qkey = f"c_{idx}"
            lines.append(
                f"[{qkey}] 원문키워드='{c['source']}'(인명:'{c['target']}' {c['desc']}) | "
                f"원문: {(row.original or '')[:200]} | 번역: {(row.translated or '')[:200]}"
            )
            questions[qkey] = {
                "type": "noul",
                "instructions": f"{qkey}: '{c['source']}' 실제 인명?",
            }
            by_qkey[qkey] = c

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="character_disambig",
            target_label=f"인명 오탐 판별 {len(sub_cands)}건",
            items_processed=len(sub_cands),
            hits_counter=lambda ans: sum(
                1 for v in ans.values() if isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.80
            ),
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        hits = 0
        applied_cnt = 0
        for qkey, c in by_qkey.items():
            ans = answers.get(qkey) or {}
            prob = float(ans.get("noul") or 0.0)
            verdict = "character_name" if prob >= 0.70 else ("false_positive" if prob <= 0.30 else "ambiguous")
            if verdict == "character_name":
                hits += 1
            row = c["row"]
            ev = _upsert_evaluation(
                db,
                module_key="character_disambig",
                entity_key=c["entity_key"],
                folder_name=row.folderName,
                target_url=row.url,
                verdict=verdict,
                confidence=max(prob, 1.0 - prob),
                score=prob,
                applied=0,
                payload={
                    "translation_id": row.id,
                    "pid": row.pid,
                    "source": c["source"],
                    "target": c["target"],
                    "original": row.original,
                    "translated": row.translated,
                    "noul_prob": prob,
                },
            )
            if auto_apply and verdict in ("character_name", "false_positive"):
                ok, _ = apply_evaluation_record(db, ev)
                if ok:
                    applied_cnt += 1
        db.commit()
        return {"calls": 1, "items": len(sub_cands), "hits": hits, "applied": applied_cnt, "exhausted": False}

    def _defer_candidates(failed_cands, err_msg: str):
        for c in failed_cands:
            skip_set.add(c["entity_key"])
        logger.info(
            f"[DecisionSplit] character_disambig {len(failed_cands)}건 정책 차단으로 대기 거치 및 다음 묶음 이동 ({err_msg[:120]})"
        )

    return _execute_batch_with_single_safety_split(candidates, _run_chunk, _defer_candidates, stop_check)


def _step_book_tagging(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    normal_books = _get_normal_books(db)
    tagged_books = {r[0] for r in db.query(BookTag.book_folderName).distinct().all() if r[0]}
    evaluated_books = {
        r[0]
        for r in db.query(DecisionEvaluation.folder_name)
        .filter(DecisionEvaluation.module_key == "book_tagging", DecisionEvaluation.folder_name.isnot(None))
        .all()
    }
    target_book = next(
        (b for b in normal_books if b not in tagged_books and b not in evaluated_books and f"book:{b}" not in skip_set),
        None,
    )
    if not target_book:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    act = db.query(BookActivity).filter(BookActivity.folderName == target_book).first()
    summary_text = (act.summary or "").strip() if act else ""
    opening_rows = (
        db.query(Translation)
        .filter(Translation.folderName == target_book)
        .order_by(Translation.id.asc())
        .limit(25)
        .all()
    )
    context_blocks: List[str] = []
    if summary_text:
        context_blocks.append(f"줄거리: {summary_text[:1000]}")
    for r in opening_rows:
        txt = (r.translated or r.original or "").strip()
        if txt:
            context_blocks.append(txt[:200])
    if not context_blocks:
        context_blocks = [f"작품명: {target_book}"]

    existing_tag_names = [r[0] for r in db.query(Tag.name).all() if r[0]]
    candidate_tags = list(dict.fromkeys(existing_tag_names + STANDARD_NOVEL_TAGS))[:50]

    def _call_tagging_chunk(sub_blocks: List[str]) -> Tuple[Dict[str, float], float]:
        questions = {
            f"tag_{i}": {
                "type": "noul",
                "instructions": f"'{tname}' 태그 적합?",
            }
            for i, tname in enumerate(candidate_tags)
        }
        payload_lines = [
            f"작품명: {target_book}",
            "핵심 장르·주요 소재로 적합한 태그만 예로 답하세요.",
        ] + sub_blocks
        res = call_decisions_api(
            "\n".join(payload_lines)[:5000],
            questions,
            module_key="book_tagging",
            target_label=f"도서 태깅: {target_book}",
            items_processed=1,
            hits_counter=lambda ans: sum(
                1 for v in ans.values() if isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.72
            ),
            stop_check=stop_check,
        )
        answers = res.get("answers") or {}
        part_scores: Dict[str, float] = {}
        part_max = 0.0
        for i, tname in enumerate(candidate_tags):
            prob = float((answers.get(f"tag_{i}") or {}).get("noul") or 0.0)
            part_max = max(part_max, prob)
            if prob >= 0.72:
                part_scores[tname] = prob
        return part_scores, part_max

    def _defer_book(err_msg: str):
        skip_set.add(f"book:{target_book}")
        logger.info(f"[DecisionSplit] book_tagging '{target_book}' 차단으로 대기 거치 및 다음 작품 이동 ({err_msg[:120]})")

    split_out = _execute_context_with_single_safety_split(context_blocks, _call_tagging_chunk, _defer_book, stop_check)
    if split_out["deferred"]:
        return {"calls": split_out["calls"], "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}

    merged_scores: Dict[str, float] = {}
    for part_scores, _ in split_out["results"]:
        for tname, prob in part_scores.items():
            merged_scores[tname] = max(merged_scores.get(tname, 0.0), prob)

    scored_tags = sorted(merged_scores.items(), key=lambda x: x[1], reverse=True)
    top_tags = [t for t, _ in scored_tags[:5]]
    top_conf = scored_tags[0][1] if scored_tags else 0.0

    ev = _upsert_evaluation(
        db,
        module_key="book_tagging",
        entity_key=f"book:{target_book}",
        folder_name=target_book,
        target_url=None,
        verdict="tags_recommended" if top_tags else "no_strong_tags",
        confidence=top_conf,
        score=None,
        applied=0 if top_tags else 1,
        payload={
            "recommended_tags": top_tags,
            "tag_scores": {t: round(p, 3) for t, p in scored_tags[:8]},
            "partial_safety_skipped": split_out["had_partial_block"],
        },
    )
    applied_cnt = 0
    if auto_apply and top_tags:
        ok, _ = apply_evaluation_record(db, ev)
        if ok:
            applied_cnt = 1

    db.commit()
    return {"calls": split_out["calls"], "items": 1, "hits": len(top_tags), "applied": applied_cnt, "deferred": 0, "exhausted": False}


def _step_illustration_match(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    skip_set = skip_keys if skip_keys is not None else set()
    excluded = _get_excluded_decision_folders(db)
    evaluated_ids = {
        r[0]
        for r in db.query(DecisionEvaluation.entity_key)
        .filter(DecisionEvaluation.module_key == "illustration_match")
        .all()
    }
    illusts = db.query(NovelIllustration).order_by(NovelIllustration.id.asc()).all()
    target_illu = next(
        (
            it
            for it in illusts
            if f"illust:{it.id}" not in evaluated_ids
            and f"illust:{it.id}" not in skip_set
            and it.book_name not in excluded
        ),
        None,
    )
    if not target_illu:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    img_path = os.path.join(settings.data_dir, "illustrations", target_illu.file_rel_path)
    if not os.path.isfile(img_path):
        _upsert_evaluation(
            db,
            module_key="illustration_match",
            entity_key=f"illust:{target_illu.id}",
            folder_name=target_illu.book_name,
            target_url=target_illu.chapter_url,
            verdict="image_missing",
            confidence=0.0,
            score=None,
            applied=-1,
            payload={"illustration_id": target_illu.id},
        )
        db.commit()
        return {"calls": 0, "items": 1, "hits": 0, "applied": 0, "deferred": 0, "exhausted": False}

    paras = (
        db.query(Translation)
        .filter(Translation.url == target_illu.chapter_url)
        .order_by(Translation.id.asc())
        .limit(220)
        .all()
    )
    para_items: List[Tuple[str, str]] = []
    for idx, p in enumerate(paras, start=1):
        pid = (p.pid or f"P{idx}").strip()
        line_txt = (p.translated or p.original or "").strip()
        if line_txt:
            para_items.append((pid, line_txt))
    if not para_items:
        para_items = [("__EMPTY__", "")]

    with open(img_path, "rb") as f:
        b64_data = base64.b64encode(f.read()).decode("ascii")

    def _call_illust_chunk(sub_para_items: List[Tuple[str, str]]) -> Tuple[str, float, Dict[str, Any]]:
        criteria: Dict[str, str] = {"TOP": "회차 최상단(권두)", "END": "회차 최하단"}
        text_lines = [f"작품: {target_illu.book_name} / 회차: {target_illu.chapter_title}", ""]
        for pid, line_txt in sub_para_items:
            if pid == "__EMPTY__":
                continue
            text_lines.append(f"[{pid}] {line_txt[:150]}")
            if pid not in criteria and len(criteria) < 250:
                criteria[pid] = line_txt[:50]

        input_payload = {
            "parts": [
                {"inlineData": {"mimeType": target_illu.mime_type or "image/png", "data": b64_data}},
                {"text": "\n".join(text_lines)},
            ]
        }
        questions = {
            "best_pid": {
                "type": "choice",
                "instructions": "첨부된 삽화를 본문 흐름상 어느 문단(pid) 직후에 배치하는 것이 가장 자연스럽습니까?",
                "criteria": criteria,
            }
        }
        res = call_decisions_api(
            input_payload,
            questions,
            module_key="illustration_match",
            target_label=f"삽화 매칭 #{target_illu.id} ({target_illu.book_name})",
            items_processed=1,
            hits_counter=lambda ans: 1 if (ans.get("best_pid") or {}).get("choice") else 0,
            stop_check=stop_check,
        )
        ans = (res.get("answers") or {}).get("best_pid") or {}
        return str(ans.get("choice") or "END"), float(ans.get("confidence") or 0.0), (ans.get("probabilities") or {})

    def _defer_illust(err_msg: str):
        skip_set.add(f"illust:{target_illu.id}")
        logger.info(
            f"[DecisionSplit] illustration_match #{target_illu.id} 차단으로 대기 거치 및 다음 삽화 이동 ({err_msg[:120]})"
        )

    split_out = _execute_context_with_single_safety_split(para_items, _call_illust_chunk, _defer_illust, stop_check)
    if split_out["deferred"]:
        return {"calls": split_out["calls"], "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}

    rec_pid, conf, probs = max(split_out["results"], key=lambda r: r[1])
    ev = _upsert_evaluation(
        db,
        module_key="illustration_match",
        entity_key=f"illust:{target_illu.id}",
        folder_name=target_illu.book_name,
        target_url=target_illu.chapter_url,
        verdict="pid_matched",
        confidence=conf,
        score=None,
        applied=0,
        payload={
            "illustration_id": target_illu.id,
            "current_after_pid": target_illu.after_pid,
            "recommended_pid": rec_pid,
            "probabilities": probs,
            "partial_safety_skipped": split_out["had_partial_block"],
        },
    )
    applied_cnt = 0
    if auto_apply and conf >= 0.85:
        ok, _ = apply_evaluation_record(db, ev)
        if ok:
            applied_cnt = 1

    db.commit()
    return {"calls": split_out["calls"], "items": 1, "hits": 1, "applied": applied_cnt, "deferred": 0, "exhausted": False}


def _step_web_ruby_audit(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    return run_web_module_step(db, "web_ruby_audit", auto_apply=auto_apply, stop_check=stop_check, skip_keys=skip_keys)


def _step_web_illustration_scan(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    return run_web_module_step(db, "web_illustration_scan", auto_apply=auto_apply, stop_check=stop_check, skip_keys=skip_keys)


def _step_web_page_audit(
    db: Session,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    return run_web_module_step(db, "web_page_audit", auto_apply=auto_apply, stop_check=stop_check, skip_keys=skip_keys)


def run_low_conf_clean_recheck_step(
    db: Session,
    *,
    module_key: Optional[str] = None,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    요구사항 #6: 1차 대기열이 모두 소진된 뒤, 기록해 둔 '신뢰도 낮은 Clean' 항목들을
    정밀 재검사(Pass 2)합니다.
    """
    skip_set = skip_keys if skip_keys is not None else set()
    q = db.query(DecisionEvaluation).filter(
        DecisionEvaluation.payload_json.like('%"low_conf_clean": true%')
    )
    if module_key:
        q = q.filter(DecisionEvaluation.module_key == module_key)

    candidates = q.order_by(DecisionEvaluation.confidence.asc(), DecisionEvaluation.id.asc()).limit(50).all()
    target_ev: Optional[DecisionEvaluation] = None
    target_payload: Dict[str, Any] = {}
    for ev in candidates:
        if f"recheck:{ev.id}" in skip_set:
            continue
        try:
            p = json.loads(ev.payload_json or "{}")
        except Exception:
            continue
        if isinstance(p, dict) and p.get("low_conf_clean") is True and int(p.get("recheck_count") or 0) == 0:
            target_ev = ev
            target_payload = p
            break

    if not target_ev:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "rechecked": 0, "deferred": 0, "exhausted": True}

    skip_set.add(f"recheck:{target_ev.id}")
    prev_conf = target_ev.confidence

    if target_ev.module_key == "semantic_audit":
        near_misses = target_payload.get("near_miss_candidates") or []
        tids = [nm.get("translation_id") for nm in near_misses if nm.get("translation_id")]
        if tids:
            paras = db.query(Translation).filter(Translation.id.in_(tids)).order_by(Translation.id.asc()).all()
        else:
            paras = (
                db.query(Translation)
                .filter(
                    Translation.url == target_ev.target_url,
                    Translation.translated.isnot(None),
                    Translation.translated != "",
                )
                .order_by(Translation.id.asc())
                .limit(50)
                .all()
            )
            paras = [p for p in paras if not is_pure_punctuation_only(p.original) and len((p.original or "").strip()) >= 2]

        if not paras:
            target_payload["low_conf_clean"] = False
            target_payload["recheck_count"] = 1
            _save_eval_payload(target_ev, target_payload)
            db.commit()
            return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "rechecked": 1, "deferred": 0, "exhausted": False}

        def _call_recheck_audit(sub_paras: List[Translation]) -> Tuple[List[Dict[str, Any]], float, int]:
            lines = [
                f"[2차 정밀 재검사] 1차 Clean 신뢰도가 낮았던 '{target_ev.folder_name}' ({target_payload.get('episode_title') or target_ev.target_url}) 문단 목록입니다.",
                "작은 오역·주어 혼동·누락·어색한 번역투까지 엄격히 판별하세요.",
                "",
            ]
            questions: Dict[str, Dict[str, Any]] = {}
            by_qkey: Dict[str, Translation] = {}
            for p in sub_paras:
                qk = f"rc_{p.id}"
                lines.append(f"[#{p.id}] {(p.original or '')[:280]} => {(p.translated or '')[:280]}")
                questions[qk] = {
                    "type": "noul",
                    "instructions": f"#{p.id}: 오역·누락·왜곡?",
                }
                by_qkey[qk] = p
            res = call_decisions_api(
                "\n".join(lines),
                questions,
                module_key="semantic_audit",
                target_label=f"2차 재검사(저신뢰 Clean): {target_ev.folder_name} ({len(sub_paras)}문단)",
                items_processed=len(sub_paras),
                hits_counter=lambda ans: sum(
                    1 for v in ans.values() if isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.70
                ),
                stop_check=stop_check,
            )
            answers = res.get("answers") or {}
            flagged_out: List[Dict[str, Any]] = []
            max_p = 0.0
            for qk, p in by_qkey.items():
                prob = float((answers.get(qk) or {}).get("noul") or 0.0)
                max_p = max(max_p, prob)
                if prob >= 0.70:
                    flagged_out.append({
                        "translation_id": p.id,
                        "pid": p.pid,
                        "prob": round(prob, 3),
                        "original": p.original,
                        "translated": p.translated,
                    })
            return flagged_out, max_p, len(sub_paras)

        split_out = _execute_context_with_single_safety_split(
            paras,
            _call_recheck_audit,
            lambda _err: None,
            stop_check,
        )
        if split_out["deferred"]:
            target_payload["recheck_count"] = 1
            target_payload["low_conf_clean"] = False
            _save_eval_payload(target_ev, target_payload)
            db.commit()
            return {"calls": split_out["calls"], "items": 0, "hits": 0, "applied": 0, "rechecked": 1, "deferred": 1, "exhausted": False}

        re_flagged: List[Dict[str, Any]] = []
        re_max_prob = 0.0
        re_checked = 0
        for pf, pm, pl in split_out["results"]:
            re_flagged.extend(pf)
            re_max_prob = max(re_max_prob, pm)
            re_checked += pl

        new_verdict = "mistranslated" if re_flagged else "clean"
        new_conf = re_max_prob if re_flagged else (1.0 - re_max_prob)
        target_payload.update({
            "checked_count": re_checked,
            "flagged": re_flagged,
            "max_prob": round(re_max_prob, 4),
            "recheck_count": 1,
            "recheck_prev_confidence": prev_conf,
            "low_conf_clean": False,
        })
        ev = _upsert_evaluation(
            db,
            module_key="semantic_audit",
            entity_key=target_ev.entity_key,
            folder_name=target_ev.folder_name,
            target_url=target_ev.target_url,
            verdict=new_verdict,
            confidence=new_conf,
            score=None,
            applied=0 if re_flagged else 1,
            payload=target_payload,
        )
        applied_cnt = 0
        if auto_apply and re_flagged:
            ok, _ = apply_evaluation_record(db, ev)
            if ok:
                applied_cnt = len(re_flagged)
        db.commit()
        invalidate_overview_cache()
        return {"calls": split_out["calls"], "items": re_checked, "hits": len(re_flagged), "applied": applied_cnt, "rechecked": 1, "deferred": 0, "exhausted": False}

    if target_ev.module_key == "ai_review_triage":
        q_id = target_payload.get("queue_id")
        q_item = db.query(AiReviewQueue).filter(AiReviewQueue.id == q_id).first() if q_id else None
        if not q_item:
            target_payload["low_conf_clean"] = False
            target_payload["recheck_count"] = 1
            _save_eval_payload(target_ev, target_payload)
            db.commit()
            return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "rechecked": 1, "deferred": 0, "exhausted": False}

        prompt = (
            "[2차 정밀 재검사] 1차 승인 신뢰도가 낮았던 항목입니다. 원문과 AI번역을 대조해 재판정하세요.\n"
            f"원문: {(q_item.original_text or '')[:350]}\n"
            f"기존번역: {(q_item.old_translated_text or '')[:250]}\n"
            f"AI번역: {(q_item.ai_translated_text or '')[:350]}"
        )
        questions = {
            "rc_q": {
                "type": "choice",
                "instructions": "2차 정밀 판정",
                "criteria": {
                    "approve_ai": "원문 의미·뉘앙스 정상 번역",
                    "needs_human": "애매하여 수동 확인 필요",
                    "reject_reretranslate": "오역·누락·부자연스러워 재번역 필요",
                },
            }
        }
        try:
            res = call_decisions_api(
                prompt,
                questions,
                module_key="ai_review_triage",
                target_label=f"2차 재검사(저신뢰 Clean): queue #{q_item.id}",
                items_processed=1,
                hits_counter=lambda ans: 1 if (ans.get("rc_q") or {}).get("choice") != "approve_ai" else 0,
                stop_check=stop_check,
            )
        except DecisionApiError as api_err:
            if api_err.is_safety_blocked:
                target_payload["low_conf_clean"] = False
                target_payload["recheck_count"] = 1
                _save_eval_payload(target_ev, target_payload)
                db.commit()
                return {"calls": 1, "items": 0, "hits": 0, "applied": 0, "rechecked": 1, "deferred": 1, "exhausted": False}
            raise

        ans = (res.get("answers") or {}).get("rc_q") or {}
        new_v = str(ans.get("choice") or "needs_human")
        new_c = float(ans.get("confidence") or 0.0)
        target_payload.update({
            "recheck_count": 1,
            "recheck_prev_confidence": prev_conf,
            "low_conf_clean": False,
            "probabilities": ans.get("probabilities") or {},
        })
        ev = _upsert_evaluation(
            db,
            module_key="ai_review_triage",
            entity_key=target_ev.entity_key,
            folder_name=target_ev.folder_name,
            target_url=target_ev.target_url,
            verdict=new_v,
            confidence=new_c,
            score=None,
            applied=0 if target_ev.applied == 0 or new_v != "approve_ai" else target_ev.applied,
            payload=target_payload,
        )
        db.commit()
        return {"calls": 1, "items": 1, "hits": 1 if new_v != "approve_ai" else 0, "applied": 0, "rechecked": 1, "deferred": 0, "exhausted": False}

    # separator_detect 등 기타 저신뢰 Clean 항목 재검사 완료 마킹
    target_payload["recheck_count"] = 1
    target_payload["low_conf_clean"] = False
    target_payload["recheck_prev_confidence"] = prev_conf
    _save_eval_payload(target_ev, target_payload)
    db.commit()
    return {"calls": 0, "items": 1, "hits": 0, "applied": 0, "rechecked": 1, "deferred": 0, "exhausted": False}


STEP_RUNNERS = {
    "ai_review_triage": _step_ai_review_triage,
    "separator_detect": _step_separator_detect,
    "semantic_audit": _step_semantic_audit,
    "ruby_paren_audit": _step_ruby_paren_audit,
    "reretranslate_routing": _step_reretranslate_routing,
    "character_disambig": _step_character_disambig,
    "book_tagging": _step_book_tagging,
    "illustration_match": _step_illustration_match,
    "web_ruby_audit": _step_web_ruby_audit,
    "web_illustration_scan": _step_web_illustration_scan,
    "web_page_audit": _step_web_page_audit,
}


def reset_module_evaluations(
    db: Session,
    module_key: str,
    *,
    undo_applied: bool = True,
) -> Dict[str, Any]:
    """
    지정된 모듈의 기존 판정 결과(`DecisionEvaluation`)를 안전하게 초기화합니다.
    - `undo_applied=True`이면 DB 반영 완료(`applied=1`) 레코드를 먼저 `_undo_snapshot` 기준으로 원복합니다.
    - 원복 후 해당 모듈의 평가 레코드를 삭제하여 전 번역문/대상을 다시 스캔할 수 있게 합니다.
    """
    if module_key not in ALL_MODULE_SPECS:
        raise ValueError(f"지원하지 않는 모듈입니다: {module_key}")

    rows = (
        db.query(DecisionEvaluation)
        .filter(DecisionEvaluation.module_key == module_key)
        .order_by(DecisionEvaluation.id.desc())
        .all()
    )
    undone_count = 0
    for ev in rows:
        if undo_applied and ev.applied == 1:
            ok, _ = undo_evaluation_record(db, ev)
            if ok:
                undone_count += 1
        db.delete(ev)

    db.commit()
    invalidate_overview_cache(include_heavy_scans=True)
    return {
        "module_key": module_key,
        "deleted_count": len(rows),
        "undone_count": undone_count,
    }


def _check_sweep_quota_stop(
    q_info: Dict[str, Any],
    initial_window_start_ts: int,
    stop_at_reset: bool,
    reserve_rpd: int,
) -> Optional[str]:
    """스윕 도중 API 초기화 정각 경계 통과 또는 예비 RPD 하한 도달 여부를 검사합니다."""
    cur_win = int(q_info.get("window_start_ts") or 0)
    if stop_at_reset and initial_window_start_ts and cur_win and cur_win != initial_window_start_ts:
        rh = int(q_info.get("quota_reset_hour") or 16)
        disp_h = rh if rh <= 12 else rh - 12
        return f"quota_reset_reached (API 초기화 정각 오후 {disp_h}시 도달로 안전 중지)"
    if int(q_info.get("remaining_rpd") or 0) <= reserve_rpd:
        return f"reserve_rpd_reached (남은 RPD {q_info['remaining_rpd']} <= 보존 {reserve_rpd})"
    return None


def run_decisions_sweep_bg(
    *,
    module_key: Optional[str] = None,
    max_calls: int = 100,
    reserve_rpd: int = 500,
    auto_apply: bool = False,
    stop_at_reset: bool = True,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    백그라운드 워커: 효율 순위 1위부터(또는 지정 모듈 1개만) 남는 RPD 예산 내에서 순차 소진합니다.
    안전 차단된 묶음은 1회 반분할 후에도 실패 시 대기에 거치하고 같은 작업 내 다음 묶음/대상으로 계속 넘어갑니다.
    모든 1차 대기열이 소진되면 기록된 '신뢰도 낮은 Clean' 항목들의 2차 정밀 재검사를 수행합니다.
    stop_at_reset=True일 경우 실행 중 일일 쿼터 초기화 정각(오후 4/5시)을 넘기면 자동 안전 중지합니다.
    """
    calls_made = 0
    total_items = 0
    total_hits = 0
    total_applied = 0
    total_deferred = 0
    rechecked_count = 0
    stop_reason = "completed"
    errored_modules: Set[str] = set()
    exhausted_modules: Set[str] = set()
    recheck_exhausted = False
    skip_keys_by_module: Dict[str, Set[str]] = {k: set() for k in STEP_RUNNERS}
    skip_keys_by_module["__recheck__"] = set()
    initial_window_start_ts = int(get_decision_quota_summary().get("window_start_ts") or 0)

    def _is_cancelled() -> bool:
        return bool(task_id and task_manager.is_cancelled(task_id))

    db = sdb.SessionLocal()
    try:
        while calls_made < max_calls:
            if _is_cancelled():
                stop_reason = "cancelled"
                break

            q = get_decision_quota_summary()
            quota_stop = _check_sweep_quota_stop(q, initial_window_start_ts, stop_at_reset, reserve_rpd)
            if quota_stop:
                stop_reason = quota_stop
                break

            if module_key:
                ordered_keys = (
                    [module_key]
                    if module_key not in errored_modules and module_key not in exhausted_modules
                    else []
                )
            else:
                ranked = get_ranked_modules_status(db)
                ordered_keys = [
                    m["module_key"]
                    for m in ranked
                    if m["pending_count"] > 0
                    and m["module_key"] not in errored_modules
                    and m["module_key"] not in exhausted_modules
                ]

            if not ordered_keys:
                # 1차 대기열 소진 완료 -> 저신뢰 Clean 2차 재검사(Pass 2) 수행
                if not recheck_exhausted and not errored_modules:
                    q_rc = get_decision_quota_summary()
                    rc_quota_stop = _check_sweep_quota_stop(q_rc, initial_window_start_ts, stop_at_reset, reserve_rpd)
                    if rc_quota_stop:
                        stop_reason = rc_quota_stop
                        break
                    if task_id:
                        task_manager.report_progress(
                            task_id=task_id,
                            current=calls_made,
                            total=max_calls,
                            status_text=f"[2차 정밀 재검사] 저신뢰 Clean 항목 재검증 중 ({calls_made}/{max_calls} 호출)",
                        )
                    try:
                        rc_res = run_low_conf_clean_recheck_step(
                            db,
                            module_key=module_key,
                            auto_apply=auto_apply,
                            stop_check=_is_cancelled,
                            skip_keys=skip_keys_by_module["__recheck__"],
                        )
                    except DecisionApiError as api_err:
                        if api_err.is_rate_limit:
                            stop_reason = f"rate_limited_429: {api_err}"
                            break
                        if api_err.status_code == 499:
                            stop_reason = "cancelled"
                            break
                        recheck_exhausted = True
                        stop_reason = "all_queues_empty"
                        break
                    calls_made += int(rc_res.get("calls", 0))
                    total_items += int(rc_res.get("items", 0))
                    total_hits += int(rc_res.get("hits", 0))
                    total_applied += int(rc_res.get("applied", 0))
                    total_deferred += int(rc_res.get("deferred", 0))
                    rechecked_count += int(rc_res.get("rechecked", 0))
                    if rc_res.get("exhausted", False):
                        recheck_exhausted = True
                        stop_reason = "all_queues_empty"
                        break
                    continue

                stop_reason = "all_queues_empty" if not errored_modules else "errored_or_empty"
                break

            progressed_in_round = False
            for mkey in ordered_keys:
                if _is_cancelled():
                    stop_reason = "cancelled"
                    break
                if calls_made >= max_calls:
                    break

                q_now = get_decision_quota_summary()
                now_quota_stop = _check_sweep_quota_stop(q_now, initial_window_start_ts, stop_at_reset, reserve_rpd)
                if now_quota_stop:
                    stop_reason = now_quota_stop
                    break

                runner = STEP_RUNNERS.get(mkey)
                if not runner:
                    continue

                if task_id:
                    spec_title = ALL_MODULE_SPECS.get(mkey, {}).get("title", mkey)
                    task_manager.report_progress(
                        task_id=task_id,
                        current=calls_made,
                        total=max_calls,
                        status_text=f"[{spec_title}] 실행 중 ({calls_made}/{max_calls} 호출, 적중 {total_hits}건)",
                    )

                try:
                    step_res = runner(
                        db,
                        auto_apply=auto_apply,
                        stop_check=_is_cancelled,
                        skip_keys=skip_keys_by_module[mkey],
                    )
                except DecisionApiError as api_err:
                    if api_err.is_rate_limit:
                        stop_reason = f"rate_limited_429: {api_err}"
                        logger.warning(f"[DecisionSweep] 429 한도 도달로 안전 중지: {api_err}")
                        return {
                            "calls_made": calls_made,
                            "total_items": total_items,
                            "total_hits": total_hits,
                            "total_applied": total_applied,
                            "total_deferred": total_deferred,
                            "rechecked_count": rechecked_count,
                            "stop_reason": stop_reason,
                        }
                    if api_err.status_code == 499:
                        stop_reason = "cancelled"
                        return {
                            "calls_made": calls_made,
                            "total_items": total_items,
                            "total_hits": total_hits,
                            "total_applied": total_applied,
                            "total_deferred": total_deferred,
                            "rechecked_count": rechecked_count,
                            "stop_reason": stop_reason,
                        }
                    logger.warning(f"[DecisionSweep] 모듈 '{mkey}' 오류로 이번 실행에서 제외: {api_err}")
                    errored_modules.add(mkey)
                    continue

                calls_made += int(step_res.get("calls", 0))
                total_items += int(step_res.get("items", 0))
                total_hits += int(step_res.get("hits", 0))
                total_applied += int(step_res.get("applied", 0))
                total_deferred += int(step_res.get("deferred", 0))

                if step_res.get("exhausted", False):
                    exhausted_modules.add(mkey)

                if step_res.get("calls", 0) > 0 or not step_res.get("exhausted", True):
                    progressed_in_round = True
                    # 효율 순위 최우선 모듈에 자원이 남아 있으면 그 모듈을 계속 우선 처리
                    if not module_key and not step_res.get("exhausted", True):
                        break

            if stop_reason != "completed":
                break
            if not progressed_in_round:
                # 이번 라운드에서 1차 대기열이 모두 소진되었으므로 다음 루프에서 Pass 2 재검사 확인
                if recheck_exhausted:
                    stop_reason = "all_queues_empty"
                    break

        if task_id:
            defer_suffix = f" / {total_deferred}건 대기거치" if total_deferred else ""
            recheck_suffix = f" / 2차재검 {rechecked_count}건" if rechecked_count else ""
            task_manager.report_progress(
                task_id=task_id,
                current=calls_made,
                total=max_calls,
                status_text=f"완료 ({stop_reason}) — {calls_made}호출 / {total_items}건 평가 / {total_hits}건 적중 / {total_applied}건 자동반영{recheck_suffix}{defer_suffix}",
            )
        return {
            "calls_made": calls_made,
            "total_items": total_items,
            "total_hits": total_hits,
            "total_applied": total_applied,
            "total_deferred": total_deferred,
            "rechecked_count": rechecked_count,
            "stop_reason": stop_reason,
        }
    finally:
        db.close()
