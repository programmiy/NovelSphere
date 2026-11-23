"""
Gemini Decisions API (gemini-decision-1) 전용 REST 클라이언트 및 60초 TPM/RPM 브리더.
- POST https://generativelanguage.googleapis.com/v1beta/decisions 호출
- 무료 티어 한도(10,000 RPD / 200 RPM / 50,000 TPM) 보호용 슬라이딩 윈도우 스로틀링
- 호출마다 DecisionCallLog 테이블에 토큰/지연시간/결과 요약 자동 기록
"""

from collections import deque
import json
import logging
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
import requests

import server.database as sdb
from server.models import DecisionCallLog
from server.quota import DECISION_MODEL_NAME
from server.settings import settings

logger = logging.getLogger(__name__)

DECISIONS_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/decisions"

_SESSION_LOCK = threading.Lock()
_DECISION_SESSION: Optional[requests.Session] = None


class DecisionApiError(RuntimeError):
    """Gemini Decisions API 호출 실패 또는 안전 필터 차단 예외."""

    def __init__(
        self,
        message: str,
        status_code: int = 500,
        is_rate_limit: bool = False,
        is_safety_blocked: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.is_rate_limit = is_rate_limit
        self.is_safety_blocked = is_safety_blocked


def get_decision_session() -> requests.Session:
    """Thread-safe requests.Session 반환."""
    global _DECISION_SESSION
    with _SESSION_LOCK:
        if _DECISION_SESSION is None:
            _DECISION_SESSION = requests.Session()
        return _DECISION_SESSION


def recycle_decision_session() -> None:
    """429/503 또는 네트워크 장애 시 커넥션 풀 재생성."""
    global _DECISION_SESSION
    with _SESSION_LOCK:
        if _DECISION_SESSION is not None:
            try:
                _DECISION_SESSION.close()
            except Exception:
                pass
        _DECISION_SESSION = requests.Session()


def estimate_text_tokens(text: str) -> int:
    """일본어/한국어/영문 혼합 텍스트의 입력 토큰 수를 추정합니다."""
    if not text:
        return 0
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    ascii_cnt = len(text) - non_ascii
    return int(non_ascii * 1.05 + ascii_cnt * 0.30) + 4


def estimate_request_tokens(input_data: Any, questions: Dict[str, Any]) -> int:
    """Decisions API 요청 전체(공유 입력 + 질문 지시문/기준)의 예상 토큰 수를 산출합니다."""
    total = 32
    if isinstance(input_data, str):
        total += estimate_text_tokens(input_data)
    elif isinstance(input_data, dict):
        for part in input_data.get("parts") or []:
            if isinstance(part, dict):
                if "text" in part:
                    total += estimate_text_tokens(str(part["text"]))
                elif "inlineData" in part or "inline_data" in part:
                    # 이미지 1장 기준 보수적 토큰 추정
                    total += 1120
    elif isinstance(input_data, list):
        for item in input_data:
            total += estimate_text_tokens(json.dumps(item, ensure_ascii=False))

    for q_obj in (questions or {}).values():
        if isinstance(q_obj, dict):
            total += estimate_text_tokens(str(q_obj.get("instructions") or ""))
            crit = q_obj.get("criteria")
            if crit:
                total += estimate_text_tokens(json.dumps(crit, ensure_ascii=False))
            total += 12
    return total


class DecisionRateLimiter:
    """60초 슬라이딩 윈도우 기반 RPM(180/200) & TPM(47,500/50,000) 브리더."""

    def __init__(self, max_rpm: int = 180, max_tpm: int = 47500, window_seconds: float = 60.0):
        self.max_rpm = max_rpm
        self.max_tpm = max_tpm
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._events: Deque[Tuple[int, float, int]] = deque()
        self._next_event_id: int = 1

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_seconds
        while self._events and self._events[0][1] <= cutoff:
            self._events.popleft()

    def wait_for_budget(
        self,
        est_tokens: int,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> int:
        """예산이 확보될 때까지 대기하고 이벤트 ID를 반환합니다(취소 시 0 반환)."""
        while True:
            if stop_check and stop_check():
                return 0
            wait_sec = 0.0
            with self._lock:
                now = time.monotonic()
                self._prune(now)
                cur_rpm = len(self._events)
                cur_tpm = sum(tok for _, _, tok in self._events)

                rpm_ok = cur_rpm < self.max_rpm
                tpm_ok = (cur_tpm + est_tokens <= self.max_tpm) or cur_rpm == 0
                if rpm_ok and tpm_ok:
                    event_id = self._next_event_id
                    self._next_event_id += 1
                    self._events.append((event_id, now, est_tokens))
                    return event_id

                if self._events:
                    oldest_ts = self._events[0][1]
                    wait_sec = max(0.25, min((oldest_ts + self.window_seconds) - now + 0.1, 5.0))
                else:
                    wait_sec = 0.5
            time.sleep(wait_sec)

    def reconcile_tokens(self, event_id: Optional[int], actual_tokens: int) -> None:
        """API 응답의 실측 토큰 수로 슬라이딩 윈도우 내 예약 토큰을 즉시 보정합니다."""
        if not event_id:
            return
        normalized = max(0, int(actual_tokens))
        with self._lock:
            for idx, (ev_id, ev_ts, _) in enumerate(self._events):
                if ev_id == event_id:
                    self._events[idx] = (ev_id, ev_ts, normalized)
                    break

    def current_window_usage(self) -> Dict[str, int]:
        """현재 60초 슬라이딩 윈도우의 RPM/TPM 사용량을 반환합니다."""
        with self._lock:
            self._prune(time.monotonic())
            return {
                "rpm": len(self._events),
                "tpm": sum(tok for _, _, tok in self._events),
            }


_DEFAULT_RATE_LIMITER = DecisionRateLimiter()


def record_decision_call(
    *,
    module_key: str,
    target_label: str = "",
    status_code: int = 200,
    input_tokens: int = 0,
    question_count: int = 0,
    items_processed: int = 0,
    hits_count: int = 0,
    latency_ms: int = 0,
    error_detail: Optional[str] = None,
    summary_data: Optional[Dict[str, Any]] = None,
    model: str = DECISION_MODEL_NAME,
) -> None:
    """Decisions API 호출 내역과 사용 토큰을 decision_call_logs에 영속 기록합니다."""
    try:
        summary_str = json.dumps(summary_data, ensure_ascii=False) if summary_data else None
        with sdb.SessionLocal() as db:
            db.add(
                DecisionCallLog(
                    timestamp=int(time.time()),
                    module_key=module_key,
                    target_label=(target_label or "")[:300],
                    model=model,
                    status_code=status_code,
                    input_tokens=max(0, int(input_tokens or 0)),
                    question_count=max(0, int(question_count or 0)),
                    items_processed=max(0, int(items_processed or 0)),
                    hits_count=max(0, int(hits_count or 0)),
                    latency_ms=max(0, int(latency_ms or 0)),
                    error_detail=(error_detail or None),
                    summary_json=summary_str,
                )
            )
            db.commit()
    except Exception as e:
        logger.warning(f"[DecisionLog] 호출 기록 저장 실패: {e}")


def _extract_prompt_tokens(resp_json: Dict[str, Any], fallback_tokens: int) -> int:
    usage = resp_json.get("usage") or resp_json.get("usageMetadata") or {}
    if isinstance(usage, dict):
        for key in ("promptTokenCount", "prompt_token_count", "inputTokens", "totalTokenCount"):
            val = usage.get(key)
            if isinstance(val, (int, float)) and val > 0:
                return int(val)
    return fallback_tokens


def _detect_decision_safety_block(resp_json: Dict[str, Any], expected_questions: int) -> Optional[str]:
    feedback = resp_json.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason"):
        return str(feedback.get("blockReason"))
    answers = resp_json.get("answers")
    if expected_questions > 0 and isinstance(answers, dict) and len(answers) == 0:
        return "EMPTY_ANSWERS_BLOCKED"
    return None


def call_decisions_api(
    input_data: Any,
    questions: Dict[str, Dict[str, Any]],
    *,
    module_key: str,
    target_label: str = "",
    items_processed: int = 0,
    hits_counter: Optional[Callable[[Dict[str, Any]], int]] = None,
    summary_builder: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    timeout: int = 60,
    rate_limiter: Optional[DecisionRateLimiter] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    max_retries: int = 1,
) -> Dict[str, Any]:
    """
    Google Gemini Decisions API (v1beta/decisions)를 호출하고 응답과 토큰/지연 통계를 반환합니다.
    """
    api_key = (getattr(settings, "gemini_api_key", "") or "").strip()
    if not api_key or "YOUR_GEMINI_API_KEY_HERE" in api_key:
        raise DecisionApiError("Gemini API 키가 설정되지 않았습니다. .env 파일을 확인하세요.", status_code=500)

    if not questions:
        return {"answers": {}, "prompt_tokens": 0, "latency_ms": 0}
    if len(questions) > 1000:
        raise ValueError("Decisions API는 요청당 최대 1,000개의 질문만 허용합니다.")

    limiter = rate_limiter or _DEFAULT_RATE_LIMITER
    est_tokens = estimate_request_tokens(input_data, questions)
    payload = {
        "model": DECISION_MODEL_NAME,
        "input": input_data,
        "questions": questions,
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }

    last_err: Optional[DecisionApiError] = None
    for attempt in range(max_retries + 1):
        if stop_check and stop_check():
            raise DecisionApiError("사용자에 의해 작업이 취소되었습니다.", status_code=499)

        event_id = limiter.wait_for_budget(est_tokens, stop_check=stop_check)
        if stop_check and stop_check():
            limiter.reconcile_tokens(event_id, 0)
            raise DecisionApiError("사용자에 의해 작업이 취소되었습니다.", status_code=499)

        started = time.perf_counter()
        status_code = 500
        try:
            session = get_decision_session()
            resp = session.post(DECISIONS_ENDPOINT, json=payload, headers=headers, timeout=timeout)
            status_code = resp.status_code
            latency_ms = int((time.perf_counter() - started) * 1000)

            if status_code in (429, 503):
                recycle_decision_session()
                err_msg = f"HTTP {status_code}: {resp.text[:240]}"
                record_decision_call(
                    module_key=module_key,
                    target_label=target_label,
                    status_code=status_code,
                    input_tokens=est_tokens,
                    question_count=len(questions),
                    items_processed=0,
                    hits_count=0,
                    latency_ms=latency_ms,
                    error_detail=err_msg,
                )
                last_err = DecisionApiError(
                    err_msg,
                    status_code=status_code,
                    is_rate_limit=(status_code == 429),
                )
                if attempt < max_retries:
                    backoff = 10.0 if status_code == 429 else 3.0
                    time.sleep(backoff)
                    continue
                raise last_err

            if status_code >= 400:
                limiter.reconcile_tokens(event_id, min(est_tokens // 4, 500))
                err_msg = f"HTTP {status_code}: {resp.text[:300]}"
                lower_txt = resp.text.lower()
                is_safety = any(
                    tok in lower_txt
                    for tok in ("prohibited_content", "prohibited", "safety", "input blocked", "use-policy")
                )
                record_decision_call(
                    module_key=module_key,
                    target_label=target_label,
                    status_code=status_code,
                    input_tokens=est_tokens,
                    question_count=len(questions),
                    items_processed=0,
                    hits_count=0,
                    latency_ms=latency_ms,
                    error_detail=err_msg,
                )
                raise DecisionApiError(err_msg, status_code=status_code, is_safety_blocked=is_safety)

            resp_json = resp.json()
            prompt_tokens = _extract_prompt_tokens(resp_json, est_tokens)
            limiter.reconcile_tokens(event_id, prompt_tokens)
            block_reason = _detect_decision_safety_block(resp_json, len(questions))
            if block_reason:
                record_decision_call(
                    module_key=module_key,
                    target_label=target_label,
                    status_code=451,
                    input_tokens=prompt_tokens,
                    question_count=len(questions),
                    items_processed=items_processed,
                    hits_count=0,
                    latency_ms=latency_ms,
                    error_detail=f"SAFETY_BLOCKED: {block_reason}",
                )
                raise DecisionApiError(
                    f"안전 필터 차단 ({block_reason})",
                    status_code=451,
                    is_safety_blocked=True,
                )

            answers = resp_json.get("answers") or {}
            hits = hits_counter(answers) if hits_counter else 0
            summary_data = summary_builder(answers) if summary_builder else None

            record_decision_call(
                module_key=module_key,
                target_label=target_label,
                status_code=200,
                input_tokens=prompt_tokens,
                question_count=len(questions),
                items_processed=items_processed,
                hits_count=hits,
                latency_ms=latency_ms,
                summary_data=summary_data,
            )

            return {
                "answers": answers,
                "usage": resp_json.get("usage") or resp_json.get("usageMetadata") or {},
                "prompt_tokens": prompt_tokens,
                "latency_ms": latency_ms,
                "hits_count": hits,
            }

        except DecisionApiError:
            raise
        except requests.exceptions.RequestException as exc:
            limiter.reconcile_tokens(event_id, 0)
            latency_ms = int((time.perf_counter() - started) * 1000)
            recycle_decision_session()
            err_msg = f"네트워크 오류: {exc}"
            record_decision_call(
                module_key=module_key,
                target_label=target_label,
                status_code=500,
                input_tokens=0,
                question_count=len(questions),
                items_processed=0,
                hits_count=0,
                latency_ms=latency_ms,
                error_detail=err_msg,
            )
            last_err = DecisionApiError(err_msg, status_code=500)
            if attempt < max_retries:
                time.sleep(2.0)
                continue
            raise last_err from exc

    raise last_err or DecisionApiError("Decisions API 호출에 실패했습니다.", status_code=500)


def run_with_one_half_split(
    items: List[Any],
    try_fn: Callable[[List[Any]], Any],
    stop_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """
    배치/문맥에서 Gemini 정책 차단(HTTP 400 prohibited_content / SAFETY) 발생 시
    단 1회만 반씩 쪼개기(One-Time Safety Split)를 수행합니다.
    - 1차 호출에서 안전/정책 차단 발생 시 len(items) >= 2면 딱 1번만 반으로 쪼개 실행합니다.
    - 반쪽이 실패하더라도 절대 추가 분할하지 않고 실패 결과를 반환해 원본 대기에 거치하고 다음 대상으로 넘깁니다.
    """
    if not items:
        return {"calls": 0, "outcomes": []}

    def _attempt(sub: List[Any]) -> Tuple[bool, Any, Optional[str]]:
        if stop_check and stop_check():
            raise DecisionApiError("사용자에 의해 작업이 취소되었습니다.", status_code=499)
        try:
            return True, try_fn(sub), None
        except DecisionApiError as err:
            if not err.is_safety_blocked:
                raise
            return False, None, str(err)

    ok, res, err = _attempt(items)
    if ok:
        return {"calls": 1, "outcomes": [(True, items, res, None)]}

    if len(items) <= 1:
        return {"calls": 1, "outcomes": [(False, items, None, err)]}

    mid = len(items) // 2
    left, right = items[:mid], items[mid:]
    l_ok, l_res, l_err = _attempt(left)
    r_ok, r_res, r_err = _attempt(right)
    return {
        "calls": 3,
        "outcomes": [
            (l_ok, left, l_res, l_err),
            (r_ok, right, r_res, r_err),
        ],
    }
