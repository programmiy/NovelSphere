"""
Gemini API 일일 쿼터(RPD) 및 사용량 추적 모듈.
- 기본 번역 모델 일일 할당량(기본 500회)을 기준점으로 사용량 백분율 산출.
- 미국 태평양 자정(서머타임: 16:00 KST, 표준시: 17:00 KST)에 일일 쿼터 주기 자동 초기화.
- DB(api_call_logs)를 통해 영속적으로 API 호출 내역 보존.
"""

import time
import datetime
import logging
import threading
import zoneinfo
from typing import Optional, Dict, Any, List
from sqlalchemy import text, func, or_
import server.database as sdb
from server.database import SessionLocal, engine
from server.models import (
    ApiCallLog,
    Base,
    Translation,
    ManualTranslationNovel,
    DecisionCallLog,
)

logger = logging.getLogger(__name__)
_QUOTA_LOCK = threading.Lock()

try:
    _LA_TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
    _KST_TZ = zoneinfo.ZoneInfo("Asia/Seoul")
except Exception:
    # tzdata 부재 환경 대비 완벽한 UTC 오프셋 fallback
    from datetime import timezone, timedelta
    _LA_TZ = timezone(timedelta(hours=-8))
    _KST_TZ = timezone(timedelta(hours=9))

__all__ = [
    "Base",
    "engine",
    "is_us_dst",
    "get_quota_reset_hour",
    "get_next_quota_reset_dt",
    "get_next_quota_reset_hour",
    "get_current_quota_window_start",
    "get_current_quota_window_start_ts",
    "get_quota_summary",
    "record_api_call",
    "DEFAULT_QUOTA_LIMIT",
    "DECISION_MODEL_NAME",
    "DECISION_DAILY_RPD_LIMIT",
    "DECISION_RPM_LIMIT",
    "DECISION_TPM_LIMIT",
    "get_decision_quota_summary",
    "get_decision_usage_history",
]

# 쿼터 기본 할당량 (기본 모델 기준 500회)
DEFAULT_QUOTA_LIMIT = 500

# Gemini Decisions API 무료 티어 기준 할당량 (기존 번역 모델과 완전 분리)
DECISION_MODEL_NAME = "gemini-decision-1"
DECISION_DAILY_RPD_LIMIT = 10000
DECISION_RPM_LIMIT = 200
DECISION_TPM_LIMIT = 50000


def _to_kst_datetime(dt: Optional[datetime.datetime] = None) -> datetime.datetime:
    """입력 datetime을 KST 타임존(tz-aware) 객체로 표준화."""
    if dt is None:
        return datetime.datetime.now(_KST_TZ)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_KST_TZ)
    return dt.astimezone(_KST_TZ)


def is_us_dst(dt: Optional[datetime.datetime] = None) -> bool:
    """
    미국 서머타임(Daylight Saving Time, PDT) 적용 여부 실시간 판별.
    IANA 타임존(America/Los_Angeles) 기준 실제 일광절약시간 적용 여부(dst != 0)를 판정합니다.
    """
    kst_dt = _to_kst_datetime(dt)
    la_dt = kst_dt.astimezone(_LA_TZ)
    dst = la_dt.dst()
    if dst is not None:
        return dst.total_seconds() > 0

    # Fallback (tzdata가 없는 초경량 환경): UTC 기준 정확한 서머타임 룰
    # 시작: 3월 둘째 일요일 02:00 PST (10:00 UTC)
    # 종료: 11월 첫째 일요일 02:00 PDT (09:00 UTC)
    utc_dt = kst_dt.astimezone(datetime.timezone.utc)
    year = utc_dt.year
    first_sun_mar = (6 - datetime.date(year, 3, 1).weekday()) % 7 + 1
    second_sun_mar = first_sun_mar + 7
    first_sun_nov = (6 - datetime.date(year, 11, 1).weekday()) % 7 + 1

    dst_start_utc = datetime.datetime(year, 3, second_sun_mar, 10, 0, tzinfo=datetime.timezone.utc)
    dst_end_utc = datetime.datetime(year, 11, first_sun_nov, 9, 0, tzinfo=datetime.timezone.utc)
    return dst_start_utc <= utc_dt < dst_end_utc


def get_current_quota_window_start(now: Optional[datetime.datetime] = None) -> datetime.datetime:
    """
    현재 유효한 Gemini API 일일 쿼터 주기의 시작 시각(KST, tz-naive)을 반환합니다.
    미국 태평양(America/Los_Angeles) 당일 자정(00:00:00)을 KST로 변환하여,
    서머타임 시작(3월) 및 해제(11월) 전환일에도 1초 오차 없이 정확한 시작점을 산출합니다.
    """
    kst_dt = _to_kst_datetime(now)
    la_dt = kst_dt.astimezone(_LA_TZ)
    la_midnight = la_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return la_midnight.astimezone(_KST_TZ).replace(tzinfo=None)


def get_current_quota_window_start_ts(now: Optional[datetime.datetime] = None) -> int:
    """현재 쿼터 주기의 시작 시각을 Unix timestamp(초)로 반환합니다."""
    return int(get_current_quota_window_start(now).timestamp())


def get_next_quota_reset_dt(now: Optional[datetime.datetime] = None) -> datetime.datetime:
    """
    다음 Gemini API 일일 쿼터 리셋 예정 시각(KST, tz-naive)을 반환합니다.
    미국 태평양(America/Los_Angeles) 익일 자정(00:00:00)을 KST로 변환합니다.
    """
    kst_dt = _to_kst_datetime(now)
    la_dt = kst_dt.astimezone(_LA_TZ)
    la_today_midnight = la_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    la_tomorrow_midnight = (la_today_midnight + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return la_tomorrow_midnight.astimezone(_KST_TZ).replace(tzinfo=None)


def get_next_quota_reset_hour(now: Optional[datetime.datetime] = None) -> int:
    """다음 Gemini API 쿼터 리셋 예정 시각의 한국 시각 시간(16 또는 17)을 반환합니다."""
    return get_next_quota_reset_dt(now).hour


def get_quota_reset_hour(dt: Optional[datetime.datetime] = None) -> int:
    """
    현재 유효한 Gemini API 일일 쿼터 주기의 시작 기준 한국 시각 시간(16 또는 17) 반환:
    - 서머타임 윈도우(PDT): 한국 오후 4시 (16시)
    - 표준시 윈도우(PST): 한국 오후 5시 (17시)
    """
    return get_current_quota_window_start(dt).hour


def get_today_start(now: Optional[datetime.datetime] = None) -> datetime.datetime:
    """오늘 한국 시간(KST) 자정(00:00:00)을 반환합니다."""
    if now is None:
        now = datetime.datetime.now()
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


def get_today_start_ts(now: Optional[datetime.datetime] = None) -> int:
    """오늘 한국 시간(KST) 자정(00:00:00)의 Unix timestamp(초)를 반환합니다."""
    return int(get_today_start(now).timestamp())


def record_api_call(model: Optional[str] = None, status_code: int = 200) -> None:
    """Gemini API 호출 내역을 DB에 기록합니다 (구글 게이트웨이에서 503 과부하 응답도 일일 쿼터를 1회 차감하므로 정확한 쿼터 동기화를 위해 전건 기록)."""
    now_ts = int(time.time())
    try:
        with SessionLocal() as db:
            log_entry = ApiCallLog(
                timestamp=now_ts,
                model=model,
                status_code=status_code
            )
            db.add(log_entry)
            db.commit()
    except Exception as e:
        logger.warning(f"[QuotaTracker] API 호출 기록 저장 실패: {e}")


def _seed_calls_from_translations_if_needed(db, window_start_ts: int) -> int:
    """
    최초 적용 시 기존 오늘자 번역 데이터(distinct timestamp)를 API 호출 건수로 동기화.
    """
    try:
        count = db.query(ApiCallLog).filter(ApiCallLog.timestamp >= window_start_ts).count()
        if count == 0:
            batch_times = db.execute(
                text("SELECT DISTINCT timestamp FROM translations WHERE timestamp >= :ts"),
                {"ts": window_start_ts}
            ).scalars().all()
            if batch_times:
                for ts in batch_times:
                    db.add(ApiCallLog(timestamp=ts, model="gemini-default", status_code=200))
                db.commit()
                logger.info(f"[QuotaTracker] 기존 오늘 번역 배치 {len(batch_times)}건을 API 호출 기록으로 자동 초기화했습니다.")
                return len(batch_times)
        return count
    except Exception as e:
        logger.warning(f"[QuotaTracker] API 호출 시드 실패: {e}")
        return 0


def get_today_api_call_count() -> int:
    """현재 쿼터 주기(오후 4시/5시 기준) 내의 번역용 API 호출 횟수를 반환합니다 (Decisions 모델 및 가짜 시드 제외)."""
    window_start_ts = get_current_quota_window_start_ts()
    with SessionLocal() as db:
        # gemini-default(과거 시드)와 gemini-decision-1(별도 10,000 RPD 쿼터)은 번역 쿼터에서 제외
        count = db.query(ApiCallLog).filter(
            ApiCallLog.timestamp >= window_start_ts,
            or_(
                ApiCallLog.model.is_(None),
                (ApiCallLog.model != "gemini-default") & (~ApiCallLog.model.like("gemini-decision%")),
            ),
        ).count()
        return count


def get_today_translations_count() -> int:
    """오늘(Gemini API 쿼터 초기화 16시/17시 KST 기준) 새로 번역된 총 문단 수를 반환합니다 (과거 회차의 단순 수정/재검수/복원 문단 및 검열 소설 영구 제외)."""
    window_ts = get_current_quota_window_start_ts()
    try:
        with SessionLocal() as db:
            manual_folders = {r[0] for r in db.query(ManualTranslationNovel.folderName).all() if r[0]}

            # 1. 오늘 timestamp를 가진 고유 회차 URL 목록 수집 (검열 소설 및 빈칸 레코드 제외)
            q = db.query(Translation.url).filter(
                Translation.timestamp >= window_ts,
                Translation.url.isnot(None),
                Translation.translated.isnot(None),
                Translation.translated != ""
            )
            if manual_folders:
                q = q.filter((Translation.folderName.is_(None)) | (Translation.folderName.notin_(manual_folders)))
            today_urls = [u[0] for u in q.distinct().all() if u[0]]
            if not today_urls:
                return 0

            # 2. 과거(window_ts 이전)에 이미 번역된 이력이 있는 회차(재검수/수정/복원)는 오늘 신규 번역에서 제외
            past_urls = set(
                row[0] for row in db.query(Translation.url).filter(
                    Translation.url.in_(today_urls),
                    Translation.timestamp < window_ts
                ).distinct().all()
            )
            pure_today_urls = [u for u in today_urls if u not in past_urls]
            if not pure_today_urls:
                return 0

            count_q = db.query(Translation).filter(
                Translation.timestamp >= window_ts,
                Translation.url.in_(pure_today_urls),
                Translation.translated.isnot(None),
                Translation.translated != ""
            )
            if manual_folders:
                count_q = count_q.filter((Translation.folderName.is_(None)) | (Translation.folderName.notin_(manual_folders)))
            count = count_q.count()
            return count or 0
    except Exception as e:
        logger.warning(f"[QuotaTracker] 오늘 번역 문단 수 조회 실패: {e}")
        return 0


def get_today_episodes_count() -> int:
    """오늘(Gemini API 쿼터 초기화 16시/17시 KST 기준) 번역된 총 신규 회차(distinct URL) 수를 반환합니다 (과거 회차의 단순 수정/재검수/복원 회차 및 검열 소설 영구 제외)."""
    window_ts = get_current_quota_window_start_ts()
    try:
        with SessionLocal() as db:
            manual_folders = {r[0] for r in db.query(ManualTranslationNovel.folderName).all() if r[0]}

            q = db.query(Translation.url).filter(
                Translation.timestamp >= window_ts,
                Translation.url.isnot(None),
                Translation.translated.isnot(None),
                Translation.translated != ""
            )
            if manual_folders:
                q = q.filter((Translation.folderName.is_(None)) | (Translation.folderName.notin_(manual_folders)))
            today_urls = [u[0] for u in q.distinct().all() if u[0]]
            if not today_urls:
                return 0

            past_urls = set(
                row[0] for row in db.query(Translation.url).filter(
                    Translation.url.in_(today_urls),
                    Translation.timestamp < window_ts
                ).distinct().all()
            )
            pure_today_urls = [u for u in today_urls if u not in past_urls]
            return len(pure_today_urls)
    except Exception as e:
        logger.warning(f"[QuotaTracker] 오늘 번역 회차 수 조회 실패: {e}")
        return 0


def get_quota_summary(quota_limit: int = DEFAULT_QUOTA_LIMIT) -> Dict[str, Any]:
    """
    현재 쿼터 주기 요약 정보를 반환합니다:
    - api_calls_today: 오늘 API 호출 횟수
    - quota_limit: 기본 모델 할당량 (기본 500)
    - percentage: 사용 백분율 (최대 100.0%)
    - raw_percentage: 초과분 포함 순수 백분율
    - quota_reset_hour: 현재 주기 시작 기준 초기화 시각 (16 또는 17)
    - next_reset_hour: 다음 쿼터 리셋 예정 시각 (16 또는 17)
    - next_reset_ts: 다음 쿼터 리셋 예정 Unix timestamp
    - window_start_ts: 현재 주기 시작 timestamp
    - today_start_ts: 현재 주기 시작 timestamp (16시/17시 기준)
    - today_translations_count: 현재 주기 내 번역된 문단 수
    - today_episodes_count: 현재 주기 내 번역된 회차(URL) 수
    - is_us_dst: 서머타임 적용 여부
    """
    calls = get_today_api_call_count()
    limit = quota_limit if quota_limit > 0 else DEFAULT_QUOTA_LIMIT
    raw_pct = round((calls / limit) * 100, 1)
    pct = min(raw_pct, 100.0)
    reset_hour = get_quota_reset_hour()
    next_reset_dt = get_next_quota_reset_dt()
    next_reset_hour = next_reset_dt.hour
    next_reset_ts = int(next_reset_dt.timestamp())
    window_start_ts = get_current_quota_window_start_ts()
    trans_count = get_today_translations_count()
    episodes_count = get_today_episodes_count()

    return {
        "api_calls_today": calls,
        "quota_limit": limit,
        "percentage": pct,
        "raw_percentage": raw_pct,
        "quota_reset_hour": reset_hour,
        "next_reset_hour": next_reset_hour,
        "next_reset_ts": next_reset_ts,
        "window_start_ts": window_start_ts,
        "today_start_ts": window_start_ts,
        "today_translations_count": trans_count,
        "today_episodes_count": episodes_count,
        "is_us_dst": is_us_dst()
    }


def get_decision_quota_summary(quota_limit: int = DECISION_DAILY_RPD_LIMIT) -> Dict[str, Any]:
    """
    Gemini Decisions API(gemini-decision-1)의 현재 쿼터 주기(LA 자정 / KST 16·17시) 및
    실시간 60초 RPM·TPM 사용량, 모듈별 집계 요약을 반환합니다.
    """
    now_ts = int(time.time())
    window_start_ts = get_current_quota_window_start_ts()
    minute_ago_ts = now_ts - 60
    limit = quota_limit if quota_limit > 0 else DECISION_DAILY_RPD_LIMIT

    reset_hour = get_quota_reset_hour()
    next_reset_dt = get_next_quota_reset_dt()
    next_reset_hour = next_reset_dt.hour
    next_reset_ts = int(next_reset_dt.timestamp())

    try:
        with sdb.SessionLocal() as db:
            agg = db.query(
                func.count(DecisionCallLog.id),
                func.coalesce(func.sum(DecisionCallLog.input_tokens), 0),
                func.coalesce(func.sum(DecisionCallLog.items_processed), 0),
                func.coalesce(func.sum(DecisionCallLog.hits_count), 0),
                func.coalesce(func.avg(DecisionCallLog.latency_ms), 0),
            ).filter(DecisionCallLog.timestamp >= window_start_ts).one()

            calls_today = int(agg[0] or 0)
            input_tokens_today = int(agg[1] or 0)
            items_processed_today = int(agg[2] or 0)
            hits_today = int(agg[3] or 0)
            avg_latency_ms = round(float(agg[4] or 0.0), 1)

            error_calls_today = int(
                db.query(func.count(DecisionCallLog.id))
                .filter(
                    DecisionCallLog.timestamp >= window_start_ts,
                    DecisionCallLog.status_code >= 400,
                )
                .scalar()
                or 0
            )

            minute_agg = db.query(
                func.count(DecisionCallLog.id),
                func.coalesce(func.sum(DecisionCallLog.input_tokens), 0),
            ).filter(DecisionCallLog.timestamp >= minute_ago_ts).one()
            rpm_current = int(minute_agg[0] or 0)
            tpm_current = int(minute_agg[1] or 0)

            mod_rows = db.query(
                DecisionCallLog.module_key,
                func.count(DecisionCallLog.id),
                func.coalesce(func.sum(DecisionCallLog.input_tokens), 0),
                func.coalesce(func.sum(DecisionCallLog.items_processed), 0),
                func.coalesce(func.sum(DecisionCallLog.hits_count), 0),
                func.coalesce(func.avg(DecisionCallLog.latency_ms), 0),
            ).filter(
                DecisionCallLog.timestamp >= window_start_ts
            ).group_by(DecisionCallLog.module_key).all()

            by_module: Dict[str, Dict[str, Any]] = {}
            for m_key, m_calls, m_tokens, m_items, m_hits, m_lat in mod_rows:
                by_module[m_key] = {
                    "calls": int(m_calls or 0),
                    "input_tokens": int(m_tokens or 0),
                    "items_processed": int(m_items or 0),
                    "hits_count": int(m_hits or 0),
                    "avg_latency_ms": round(float(m_lat or 0.0), 1),
                }
    except Exception as e:
        logger.warning(f"[DecisionQuota] 사용량 요약 조회 실패: {e}")
        calls_today = 0
        input_tokens_today = 0
        items_processed_today = 0
        hits_today = 0
        avg_latency_ms = 0.0
        error_calls_today = 0
        rpm_current = 0
        tpm_current = 0
        by_module = {}

    remaining_rpd = max(0, limit - calls_today)
    raw_pct = round((calls_today / limit) * 100, 2)
    pct = min(raw_pct, 100.0)

    return {
        "model": DECISION_MODEL_NAME,
        "calls_today": calls_today,
        "quota_limit": limit,
        "remaining_rpd": remaining_rpd,
        "percentage": pct,
        "raw_percentage": raw_pct,
        "rpm_current": rpm_current,
        "rpm_limit": DECISION_RPM_LIMIT,
        "tpm_current": tpm_current,
        "tpm_limit": DECISION_TPM_LIMIT,
        "input_tokens_today": input_tokens_today,
        "items_processed_today": items_processed_today,
        "hits_today": hits_today,
        "error_calls_today": error_calls_today,
        "avg_latency_ms": avg_latency_ms,
        "by_module": by_module,
        "quota_reset_hour": reset_hour,
        "next_reset_hour": next_reset_hour,
        "next_reset_ts": next_reset_ts,
        "window_start_ts": window_start_ts,
        "is_us_dst": is_us_dst(),
    }


def get_decision_usage_history(
    limit: int = 100,
    offset: int = 0,
    module_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Gemini Decisions API 호출 로그 이력을 최신순으로 조회합니다."""
    safe_limit = max(1, min(int(limit or 100), 500))
    safe_offset = max(0, int(offset or 0))
    try:
        with sdb.SessionLocal() as db:
            q = db.query(DecisionCallLog)
            if module_key:
                q = q.filter(DecisionCallLog.module_key == module_key)
            total = q.count()
            rows = (
                q.order_by(DecisionCallLog.timestamp.desc(), DecisionCallLog.id.desc())
                .offset(safe_offset)
                .limit(safe_limit)
                .all()
            )
            items: List[Dict[str, Any]] = []
            for r in rows:
                items.append({
                    "id": r.id,
                    "timestamp": r.timestamp,
                    "module_key": r.module_key,
                    "target_label": r.target_label,
                    "model": r.model,
                    "status_code": r.status_code,
                    "input_tokens": r.input_tokens,
                    "question_count": r.question_count,
                    "items_processed": r.items_processed,
                    "hits_count": r.hits_count,
                    "latency_ms": r.latency_ms,
                    "error_detail": r.error_detail,
                    "summary_json": r.summary_json,
                })
            return {"total": total, "items": items}
    except Exception as e:
        logger.warning(f"[DecisionQuota] 호출 이력 조회 실패: {e}")
        return {"total": 0, "items": []}

