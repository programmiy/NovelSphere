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

_ORIG_SESSION_LOCAL = SessionLocal

logger = logging.getLogger(__name__)
_QUOTA_LOCK = threading.Lock()
_QUOTA_STATS_LOCK = threading.Lock()
_QUOTA_STATS_CACHE: Dict[str, Any] = {
    "key": None,
    "expires_at": 0.0,
    "trans_count": 0,
    "episodes_count": 0,
    "kr_chars": 0,
    "jp_chars": 0,
}


def invalidate_quota_cache() -> None:
    """번역 문단 추가/삭제/동기화 직후 일일 번역량 캐시를 무효화합니다."""
    with _QUOTA_STATS_LOCK:
        _QUOTA_STATS_CACHE["key"] = None
        _QUOTA_STATS_CACHE["expires_at"] = 0.0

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
    "CHUNK_SOFT_CHAR_TARGET",
    "CHUNK_HARD_CHAR_LIMIT",
    "compute_rpd_efficiency",
    "get_today_api_call_breakdown",
    "DECISION_MODEL_NAME",
    "DECISION_DAILY_RPD_LIMIT",
    "DECISION_RPM_LIMIT",
    "DECISION_TPM_LIMIT",
    "get_decision_quota_summary",
    "get_decision_usage_history",
    "get_decision_analytics_stats",
    "get_decision_day_detail",
    "get_rpd_cumulative_stats",
    "get_rpd_daily_history",
    "get_rpd_day_detail",
]

# 번역용 실제 Gemini API 호출 필터 (과거 가짜 시드 'gemini-default' 및 분리 쿼터 'gemini-decision%' 제외)
_REAL_TRANSLATION_FILTER_SQL = (
    "(model IS NULL OR (model != 'gemini-default' AND model NOT LIKE 'gemini-decision%'))"
)
_WEEKDAY_KR = ("월", "화", "수", "목", "금", "토", "일")


def _real_translation_call_filter():
    return or_(
        ApiCallLog.model.is_(None),
        (ApiCallLog.model != "gemini-default") & (~ApiCallLog.model.like("gemini-decision%")),
    )


def _get_quota_date_window_info(quota_date: str) -> Dict[str, Any]:
    """LA 기준 YYYY-MM-DD 쿼터 일자에 해당하는 정확한 KST 시작/종료 시각 및 DST 정보를 산출합니다."""
    d = datetime.date.fromisoformat(quota_date)
    start_la = datetime.datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=_LA_TZ)
    next_d = d + datetime.timedelta(days=1)
    end_la = datetime.datetime(next_d.year, next_d.month, next_d.day, 0, 0, 0, tzinfo=_LA_TZ)

    start_kst = start_la.astimezone(_KST_TZ)
    end_kst = end_la.astimezone(_KST_TZ)
    dst_td = start_la.dst()
    dst_flag = bool(dst_td is not None and dst_td.total_seconds() > 0)

    return {
        "quota_date": quota_date,
        "weekday_kr": _WEEKDAY_KR[d.weekday()],
        "window_start_ts": int(start_kst.timestamp()),
        "window_end_ts": int(end_kst.timestamp()),
        "window_kst_start": start_kst.strftime("%Y-%m-%d %H:%M"),
        "window_kst_end": end_kst.strftime("%Y-%m-%d %H:%M"),
        "window_kst_label": f"{start_kst.strftime('%m-%d %H:%M')} ~ {end_kst.strftime('%m-%d %H:%M')}",
        "reset_hour": start_kst.hour,
        "is_dst": dst_flag,
    }

# 쿼터 기본 할당량 (기본 모델 기준 500회)
DEFAULT_QUOTA_LIMIT = 500

# 청커(extension/src/core/chunker.ts) 1회 호출당 목표 및 상한 기준
CHUNK_SOFT_CHAR_TARGET = 1840
CHUNK_HARD_CHAR_LIMIT = 2000
CHUNK_DENSITY_LOW_CHARS = 18.0
CHUNK_DENSITY_HIGH_CHARS = 34.0
CHUNK_DIALOGUE_PARA_TARGET = 70
CHUNK_DENSE_PARA_TARGET = 50
CHUNK_HARD_PARA_LIMIT = 75

# Gemini Decisions API 무료 티어 기준 할당량 (기존 번역 모델과 완전 분리)
DECISION_MODEL_NAME = "gemini-decision-1"
DECISION_DAILY_RPD_LIMIT = 10000
DECISION_RPM_LIMIT = 200
DECISION_TPM_LIMIT = 50000


def compute_rpd_efficiency(
    *,
    total_calls: int,
    ok_calls: int,
    paragraphs: int,
    jp_chars: int,
    kr_chars: int,
    remaining_rpd: Optional[int] = None,
) -> Dict[str, Any]:
    """
    청커(chunker.ts)의 실제 목표 상한(원문 JP 1,840자, 밀도 연동 50~70문단) 기준으로
    1 RPD당 번역 충전 효율(%) 및 주도 축, 순수 청킹 효율(200 OK), 잔여 예상치를 산출합니다.
    """
    total_c = max(0, int(total_calls or 0))
    ok_c = max(0, int(ok_calls or 0))
    err_c = max(0, total_c - ok_c)
    paras = max(0, int(paragraphs or 0))
    jp_c = max(0, int(jp_chars or 0))
    kr_c = max(0, int(kr_chars or 0))

    avg_jp_per_para = round(jp_c / paras, 1) if paras > 0 else 0.0
    avg_kr_per_para = round(kr_c / paras, 1) if paras > 0 else 0.0

    if paras == 0:
        para_target = 60
        density_label = "대기"
    else:
        density_ratio = max(
            0.0,
            min(
                1.0,
                (avg_jp_per_para - CHUNK_DENSITY_LOW_CHARS)
                / (CHUNK_DENSITY_HIGH_CHARS - CHUNK_DENSITY_LOW_CHARS),
            ),
        )
        para_target = round(
            CHUNK_DIALOGUE_PARA_TARGET
            - density_ratio * (CHUNK_DIALOGUE_PARA_TARGET - CHUNK_DENSE_PARA_TARGET)
        )
        if avg_jp_per_para >= CHUNK_DENSITY_HIGH_CHARS:
            density_label = "고밀도 서술"
        elif avg_jp_per_para <= CHUNK_DENSITY_LOW_CHARS:
            density_label = "짧은 대사"
        else:
            density_label = "균형 서술"

    def _calc_axis(denom: int) -> Dict[str, Any]:
        if denom <= 0:
            return {
                "eff_pct": None,
                "raw_eff_pct": None,
                "char_eff_pct": None,
                "raw_char_eff_pct": None,
                "para_eff_pct": None,
                "raw_para_eff_pct": None,
                "jp_chars_per_call": 0,
                "kr_chars_per_call": 0,
                "paras_per_call": 0.0,
                "dominant_axis": "none",
                "dominant_axis_label": "대기",
            }
        jp_per = jp_c / denom
        kr_per = kr_c / denom
        p_per = paras / denom
        raw_char = round((jp_per / CHUNK_SOFT_CHAR_TARGET) * 100.0, 1)
        raw_para = round((p_per / max(1, para_target)) * 100.0, 1)
        raw_eff = max(raw_char, raw_para)
        eff = round(min(raw_eff, 100.0), 1)
        char_eff = round(min(raw_char, 100.0), 1)
        para_eff = round(min(raw_para, 100.0), 1)

        if jp_c == 0 and paras == 0:
            dom = "none"
            dom_label = "대기"
        elif abs(raw_char - raw_para) <= 5.0:
            dom = "balanced"
            dom_label = "균형"
        elif raw_char > raw_para:
            dom = "chars"
            dom_label = "글자"
        else:
            dom = "paragraphs"
            dom_label = "문단"

        return {
            "eff_pct": eff,
            "raw_eff_pct": round(raw_eff, 1),
            "char_eff_pct": char_eff,
            "raw_char_eff_pct": raw_char,
            "para_eff_pct": para_eff,
            "raw_para_eff_pct": raw_para,
            "jp_chars_per_call": round(jp_per),
            "kr_chars_per_call": round(kr_per),
            "paras_per_call": round(p_per, 1),
            "dominant_axis": dom,
            "dominant_axis_label": dom_label,
        }

    eff_data = _calc_axis(total_c)
    pure_data = _calc_axis(ok_c)

    if eff_data["eff_pct"] is None:
        grade = "idle"
    elif eff_data["eff_pct"] >= 80.0:
        grade = "optimal"
    elif eff_data["eff_pct"] >= 55.0:
        grade = "warn"
    else:
        grade = "low"

    if eff_data["eff_pct"] is not None and pure_data["eff_pct"] is not None:
        error_loss_pct = round(max(0.0, pure_data["eff_pct"] - eff_data["eff_pct"]), 1)
    else:
        error_loss_pct = 0.0

    rem = max(0, int(remaining_rpd)) if remaining_rpd is not None else None
    if rem is not None:
        expansion = (kr_c / jp_c) if (jp_c > 0 and kr_c > 0) else 1.16
        est_max_jp = rem * CHUNK_SOFT_CHAR_TARGET
        est_max_kr = round(est_max_jp * expansion)
        est_hard_max_jp = rem * CHUNK_HARD_CHAR_LIMIT
        if total_c > 0 and eff_data["jp_chars_per_call"] > 0:
            est_pace_jp = rem * eff_data["jp_chars_per_call"]
            est_pace_kr = rem * eff_data["kr_chars_per_call"]
        else:
            est_pace_jp = est_max_jp
            est_pace_kr = est_max_kr
    else:
        est_pace_jp = None
        est_pace_kr = None
        est_max_jp = None
        est_max_kr = None
        est_hard_max_jp = None

    return {
        "total_calls": total_c,
        "ok_calls": ok_c,
        "error_calls": err_c,
        "char_target": CHUNK_SOFT_CHAR_TARGET,
        "char_hard_limit": CHUNK_HARD_CHAR_LIMIT,
        "para_target": para_target,
        "para_hard_limit": CHUNK_HARD_PARA_LIMIT,
        "avg_jp_per_para": avg_jp_per_para,
        "avg_kr_per_para": avg_kr_per_para,
        "density_label": density_label,
        "eff_pct": eff_data["eff_pct"],
        "raw_eff_pct": eff_data["raw_eff_pct"],
        "char_eff_pct": eff_data["char_eff_pct"],
        "raw_char_eff_pct": eff_data["raw_char_eff_pct"],
        "para_eff_pct": eff_data["para_eff_pct"],
        "raw_para_eff_pct": eff_data["raw_para_eff_pct"],
        "jp_chars_per_call": eff_data["jp_chars_per_call"],
        "kr_chars_per_call": eff_data["kr_chars_per_call"],
        "paras_per_call": eff_data["paras_per_call"],
        "dominant_axis": eff_data["dominant_axis"],
        "dominant_axis_label": eff_data["dominant_axis_label"],
        "grade": grade,
        "pure_eff_pct": pure_data["eff_pct"],
        "pure_raw_eff_pct": pure_data["raw_eff_pct"],
        "pure_char_eff_pct": pure_data["char_eff_pct"],
        "pure_para_eff_pct": pure_data["para_eff_pct"],
        "pure_jp_chars_per_call": pure_data["jp_chars_per_call"],
        "pure_kr_chars_per_call": pure_data["kr_chars_per_call"],
        "pure_paras_per_call": pure_data["paras_per_call"],
        "error_loss_pct": error_loss_pct,
        "remaining_rpd": rem,
        "est_remaining_jp_chars_pace": est_pace_jp,
        "est_remaining_kr_chars_pace": est_pace_kr,
        "est_remaining_jp_chars_max": est_max_jp,
        "est_remaining_kr_chars_max": est_max_kr,
        "est_remaining_jp_chars_hard_max": est_hard_max_jp,
    }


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
        with sdb.SessionLocal() as db:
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


def get_today_api_call_breakdown(window_start_ts: Optional[int] = None) -> Dict[str, int]:
    """현재 쿼터 주기 내 번역용 API 호출의 총계·성공(200)·오류 분포를 단일 집계로 반환합니다."""
    resolved_start_ts = (
        window_start_ts if window_start_ts is not None else get_current_quota_window_start_ts()
    )
    session_factory = SessionLocal if SessionLocal is not _ORIG_SESSION_LOCAL else sdb.SessionLocal
    try:
        from sqlalchemy import case
        with session_factory() as db:
            row = db.query(
                func.count(ApiCallLog.id),
                func.coalesce(func.sum(case((ApiCallLog.status_code == 200, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiCallLog.status_code != 200, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiCallLog.status_code == 503, 1), else_=0)), 0),
                func.coalesce(func.sum(case((ApiCallLog.status_code == 429, 1), else_=0)), 0),
            ).filter(
                ApiCallLog.timestamp >= resolved_start_ts,
                _real_translation_call_filter(),
            ).one()
            return {
                "total_calls": int(row[0] or 0),
                "ok_calls": int(row[1] or 0),
                "error_calls": int(row[2] or 0),
                "error_503_calls": int(row[3] or 0),
                "error_429_calls": int(row[4] or 0),
            }
    except Exception as e:
        logger.warning(f"[QuotaTracker] API 호출 분포 집계 실패: {e}")
        return {
            "total_calls": 0,
            "ok_calls": 0,
            "error_calls": 0,
            "error_503_calls": 0,
            "error_429_calls": 0,
        }


def get_today_api_call_count() -> int:
    """현재 쿼터 주기(오후 4시/5시 기준) 내의 번역용 API 호출 횟수를 반환합니다 (Decisions 모델 및 가짜 시드 제외)."""
    window_start_ts = get_current_quota_window_start_ts()
    with sdb.SessionLocal() as db:
        # gemini-default(과거 시드)와 gemini-decision-1(별도 10,000 RPD 쿼터)은 번역 쿼터에서 제외
        count = db.query(ApiCallLog).filter(
            ApiCallLog.timestamp >= window_start_ts,
            _real_translation_call_filter(),
        ).count()
        return count


def _get_today_translation_stats(window_ts: Optional[int] = None) -> tuple:
    """
    단일 DB 세션으로 오늘 신규 번역 문단 수, 회차(URL) 수, 한글(KR)/원문(JP) 글자 수를 동시 산출합니다.
    (db_url, window_ts, max_id, max_ts, max_upd, manual_count) 워터마크 + 3초 TTL 캐시로
    반복 폴링 시 중복 풀스캔을 방지하면서도 테스트/실시간 반영 정확도를 유지합니다.
    """
    resolved_window_ts = window_ts if window_ts is not None else get_current_quota_window_start_ts()
    try:
        session_factory = SessionLocal if SessionLocal is not _ORIG_SESSION_LOCAL else sdb.SessionLocal
        with session_factory() as db:
            bind = db.get_bind()
            db_key = (str(getattr(bind, "url", "")), id(bind))
            max_id, max_ts, max_upd = db.query(
                func.coalesce(func.max(Translation.id), 0),
                func.coalesce(func.max(Translation.timestamp), 0),
                func.coalesce(func.max(Translation.updated_at), 0),
            ).one()
            manual_folders = {r[0] for r in db.query(ManualTranslationNovel.folderName).all() if r[0]}
            cache_key = (
                db_key,
                resolved_window_ts,
                int(max_id or 0),
                int(max_ts or 0),
                int(max_upd or 0),
                len(manual_folders),
            )

            now_mono = time.monotonic()
            with _QUOTA_STATS_LOCK:
                if (
                    _QUOTA_STATS_CACHE["key"] == cache_key
                    and now_mono < _QUOTA_STATS_CACHE["expires_at"]
                ):
                    return (
                        _QUOTA_STATS_CACHE["trans_count"],
                        _QUOTA_STATS_CACHE["episodes_count"],
                        _QUOTA_STATS_CACHE["kr_chars"],
                        _QUOTA_STATS_CACHE["jp_chars"],
                    )

            q = db.query(Translation.url).filter(
                Translation.timestamp >= resolved_window_ts,
                Translation.url.isnot(None),
                Translation.translated.isnot(None),
                Translation.translated != ""
            )
            if manual_folders:
                q = q.filter((Translation.folderName.is_(None)) | (Translation.folderName.notin_(manual_folders)))
            today_urls = [u[0] for u in q.distinct().all() if u[0]]
            if not today_urls:
                trans_count, episodes_count, kr_chars, jp_chars = 0, 0, 0, 0
            else:
                past_urls = set()
                for i in range(0, len(today_urls), 900):
                    chunk = today_urls[i:i + 900]
                    past_rows = db.query(Translation.url).filter(
                        Translation.url.in_(chunk),
                        Translation.timestamp < resolved_window_ts
                    ).distinct().all()
                    past_urls.update(row[0] for row in past_rows if row[0])

                pure_today_urls = [u for u in today_urls if u not in past_urls]
                episodes_count = len(pure_today_urls)
                if not pure_today_urls:
                    trans_count, kr_chars, jp_chars = 0, 0, 0
                else:
                    trans_count = 0
                    kr_chars = 0
                    jp_chars = 0
                    for i in range(0, len(pure_today_urls), 900):
                        chunk = pure_today_urls[i:i + 900]
                        agg_q = db.query(
                            func.count(Translation.id),
                            func.coalesce(func.sum(func.length(Translation.translated)), 0),
                            func.coalesce(func.sum(func.length(Translation.original)), 0),
                        ).filter(
                            Translation.timestamp >= resolved_window_ts,
                            Translation.url.in_(chunk),
                            Translation.translated.isnot(None),
                            Translation.translated != ""
                        )
                        if manual_folders:
                            agg_q = agg_q.filter((Translation.folderName.is_(None)) | (Translation.folderName.notin_(manual_folders)))
                        row_cnt, row_kr, row_jp = agg_q.one()
                        trans_count += int(row_cnt or 0)
                        kr_chars += int(row_kr or 0)
                        jp_chars += int(row_jp or 0)

            with _QUOTA_STATS_LOCK:
                _QUOTA_STATS_CACHE["key"] = cache_key
                _QUOTA_STATS_CACHE["expires_at"] = time.monotonic() + 3.0
                _QUOTA_STATS_CACHE["trans_count"] = trans_count
                _QUOTA_STATS_CACHE["episodes_count"] = episodes_count
                _QUOTA_STATS_CACHE["kr_chars"] = kr_chars
                _QUOTA_STATS_CACHE["jp_chars"] = jp_chars

            return (trans_count, episodes_count, kr_chars, jp_chars)
    except Exception as e:
        logger.warning(f"[QuotaTracker] 오늘 번역 통계 조회 실패: {e}")
        return (0, 0, 0, 0)


def get_today_translations_count() -> int:
    """오늘(Gemini API 쿼터 초기화 16시/17시 KST 기준) 새로 번역된 총 문단 수를 반환합니다 (과거 회차의 단순 수정/재검수/복원 문단 및 검열 소설 영구 제외)."""
    trans_count, _, _, _ = _get_today_translation_stats()
    return trans_count


def get_today_episodes_count() -> int:
    """오늘(Gemini API 쿼터 초기화 16시/17시 KST 기준) 번역된 총 신규 회차(distinct URL) 수를 반환합니다 (과거 회차의 단순 수정/재검수/복원 회차 및 검열 소설 영구 제외)."""
    _, episodes_count, _, _ = _get_today_translation_stats()
    return episodes_count


def get_quota_summary(quota_limit: int = DEFAULT_QUOTA_LIMIT) -> Dict[str, Any]:
    """
    현재 쿼터 주기 요약 정보를 반환합니다:
    - api_calls_today: 오늘 API 호출 횟수
    - ok_calls_today / error_calls_today / error_503_calls_today / error_429_calls_today / remaining_rpd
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
    - today_kr_chars / today_jp_chars: 현재 주기 내 신규 번역 한글/원문 글자 수
    - rpd_efficiency: 1 RPD당 번역 충전 효율(%) 및 주도 축·순수 효율·잔여 예상치
    - is_us_dst: 서머타임 적용 여부
    """
    window_start_ts = get_current_quota_window_start_ts()
    breakdown = get_today_api_call_breakdown(window_start_ts)
    calls = breakdown["total_calls"]
    ok_calls = breakdown["ok_calls"]
    limit = quota_limit if quota_limit > 0 else DEFAULT_QUOTA_LIMIT
    remaining_rpd = max(0, limit - calls)
    raw_pct = round((calls / limit) * 100, 1)
    pct = min(raw_pct, 100.0)
    reset_hour = get_quota_reset_hour()
    next_reset_dt = get_next_quota_reset_dt()
    next_reset_hour = next_reset_dt.hour
    next_reset_ts = int(next_reset_dt.timestamp())
    trans_count, episodes_count, kr_chars, jp_chars = _get_today_translation_stats(window_start_ts)
    rpd_efficiency = compute_rpd_efficiency(
        total_calls=calls,
        ok_calls=ok_calls,
        paragraphs=trans_count,
        jp_chars=jp_chars,
        kr_chars=kr_chars,
        remaining_rpd=remaining_rpd,
    )

    return {
        "api_calls_today": calls,
        "ok_calls_today": ok_calls,
        "error_calls_today": breakdown["error_calls"],
        "error_503_calls_today": breakdown["error_503_calls"],
        "error_429_calls_today": breakdown["error_429_calls"],
        "quota_limit": limit,
        "remaining_rpd": remaining_rpd,
        "percentage": pct,
        "raw_percentage": raw_pct,
        "quota_reset_hour": reset_hour,
        "next_reset_hour": next_reset_hour,
        "next_reset_ts": next_reset_ts,
        "window_start_ts": window_start_ts,
        "today_start_ts": window_start_ts,
        "today_translations_count": trans_count,
        "today_episodes_count": episodes_count,
        "today_kr_chars": kr_chars,
        "today_jp_chars": jp_chars,
        "rpd_efficiency": rpd_efficiency,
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


def _get_current_and_prev_quota_dates(now: Optional[datetime.datetime] = None) -> tuple[str, str]:
    """현재 및 직전 LA 쿼터 주기 날짜 문자열(YYYY-MM-DD)을 반환합니다."""
    la_now = _to_kst_datetime(now).astimezone(_LA_TZ)
    cur_date = la_now.date()
    prev_date = cur_date - datetime.timedelta(days=1)
    return cur_date.isoformat(), prev_date.isoformat()


def _summarize_cycle_window(
    cursor,
    quota_date: str,
    quota_limit: int,
    *,
    end_ts_exclusive: Optional[int] = None,
    next_reset_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """특정 쿼터 일자 윈도우의 API 호출 통계 요약을 산출합니다."""
    win = _get_quota_date_window_info(quota_date)
    start_ts = win["window_start_ts"]
    end_ts = end_ts_exclusive if end_ts_exclusive is not None else win["window_end_ts"]

    row = cursor.execute(
        f"""
        SELECT
            COUNT(*),
            COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code NOT IN (200, 503, 429) THEN 1 ELSE 0 END), 0)
        FROM api_call_logs
        WHERE timestamp >= ? AND timestamp < ?
          AND {_REAL_TRANSLATION_FILTER_SQL}
        """,
        (start_ts, end_ts),
    ).fetchone()

    total_calls = int((row[0] if row else 0) or 0)
    ok_calls = int((row[1] if row else 0) or 0)
    error_calls = int((row[2] if row else 0) or 0)
    err_503 = int((row[3] if row else 0) or 0)
    err_429 = int((row[4] if row else 0) or 0)
    err_other = int((row[5] if row else 0) or 0)

    limit = quota_limit if quota_limit > 0 else DEFAULT_QUOTA_LIMIT
    raw_pct = round((total_calls / limit) * 100, 1)
    return {
        "quota_date": quota_date,
        "weekday_kr": win["weekday_kr"],
        "window_start_ts": start_ts,
        "window_end_ts": win["window_end_ts"],
        "window_kst_label": win["window_kst_label"],
        "reset_hour": win["reset_hour"],
        "is_dst": win["is_dst"],
        "next_reset_ts": next_reset_ts,
        "quota_limit": limit,
        "total_calls": total_calls,
        "remaining_rpd": max(0, limit - total_calls),
        "percentage": min(raw_pct, 100.0),
        "raw_percentage": raw_pct,
        "ok_calls": ok_calls,
        "error_calls": error_calls,
        "error_503_calls": err_503,
        "error_429_calls": err_429,
        "error_other_calls": err_other,
        "success_rate_pct": round((ok_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
    }


def get_rpd_cumulative_stats(quota_limit: int = DEFAULT_QUOTA_LIMIT) -> Dict[str, Any]:
    """
    api_call_logs 기반 확정 실측 누적 RPD 통계, 모델별 분포, 현재/직전 주기 요약을 반환합니다.
    가짜 백필 시드('gemini-default') 및 별도 쿼터('gemini-decision%')는 제외됩니다.
    """
    limit = quota_limit if quota_limit > 0 else DEFAULT_QUOTA_LIMIT
    cur_qdate, prev_qdate = _get_current_and_prev_quota_dates()
    next_reset_ts = int(get_next_quota_reset_dt().timestamp())

    try:
        with sdb.db_connection() as conn:
            cursor = conn.cursor()

            agg = cursor.execute(
                f"""
                SELECT
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code NOT IN (200, 503, 429) THEN 1 ELSE 0 END), 0),
                    MIN(timestamp),
                    MAX(timestamp)
                FROM api_call_logs
                WHERE {_REAL_TRANSLATION_FILTER_SQL}
                """
            ).fetchone()

            total_calls = int((agg[0] if agg else 0) or 0)
            ok_calls = int((agg[1] if agg else 0) or 0)
            error_calls = int((agg[2] if agg else 0) or 0)
            err_503 = int((agg[3] if agg else 0) or 0)
            err_429 = int((agg[4] if agg else 0) or 0)
            err_other = int((agg[5] if agg else 0) or 0)
            min_ts = int(agg[6]) if agg and agg[6] is not None else None
            max_ts = int(agg[7]) if agg and agg[7] is not None else None

            seed_row = cursor.execute(
                "SELECT COUNT(*) FROM api_call_logs WHERE model = 'gemini-default'"
            ).fetchone()
            excluded_seed_calls = int((seed_row[0] if seed_row else 0) or 0)

            day_rows = cursor.execute(
                f"""
                SELECT TO_QUOTA_DATE(timestamp) AS qd, COUNT(*) AS cnt
                FROM api_call_logs
                WHERE {_REAL_TRANSLATION_FILTER_SQL}
                GROUP BY qd
                ORDER BY cnt DESC, qd DESC
                """
            ).fetchall()

            active_days = sum(1 for r in day_rows if r[0])
            peak_date = day_rows[0][0] if day_rows and day_rows[0][0] else None
            peak_calls = int(day_rows[0][1]) if day_rows and day_rows[0][1] else 0

            model_rows = cursor.execute(
                f"""
                SELECT
                    COALESCE(model, 'unknown') AS m,
                    COUNT(*) AS total_cnt,
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0) AS ok_cnt,
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0) AS err_cnt,
                    COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0) AS err_503,
                    COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0) AS err_429
                FROM api_call_logs
                WHERE {_REAL_TRANSLATION_FILTER_SQL}
                GROUP BY m
                ORDER BY total_cnt DESC
                """
            ).fetchall()

            by_model = [
                {
                    "model": r[0],
                    "total_calls": int(r[1] or 0),
                    "ok_calls": int(r[2] or 0),
                    "error_calls": int(r[3] or 0),
                    "error_503_calls": int(r[4] or 0),
                    "error_429_calls": int(r[5] or 0),
                }
                for r in model_rows
            ]

            current_cycle = _summarize_cycle_window(
                cursor,
                cur_qdate,
                limit,
                end_ts_exclusive=next_reset_ts,
                next_reset_ts=next_reset_ts,
            )
            prev_cycle = _summarize_cycle_window(
                cursor,
                prev_qdate,
                limit,
            )

        started_at = (
            datetime.datetime.fromtimestamp(min_ts, tz=_KST_TZ).strftime("%Y-%m-%d %H:%M:%S")
            if min_ts is not None
            else None
        )
        started_qdate = (
            datetime.datetime.fromtimestamp(min_ts, tz=_LA_TZ).strftime("%Y-%m-%d")
            if min_ts is not None
            else None
        )
        latest_at = (
            datetime.datetime.fromtimestamp(max_ts, tz=_KST_TZ).strftime("%Y-%m-%d %H:%M:%S")
            if max_ts is not None
            else None
        )

        return {
            "tracking_started_ts": min_ts,
            "tracking_started_at": started_at,
            "tracking_started_quota_date": started_qdate,
            "latest_call_ts": max_ts,
            "latest_call_at": latest_at,
            "quota_limit": limit,
            "total_calls": total_calls,
            "ok_calls": ok_calls,
            "error_calls": error_calls,
            "error_503_calls": err_503,
            "error_429_calls": err_429,
            "error_other_calls": err_other,
            "success_rate_pct": round((ok_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
            "error_rate_pct": round((error_calls / total_calls) * 100, 2) if total_calls > 0 else 0.0,
            "active_days": active_days,
            "avg_rpd": round(total_calls / active_days, 1) if active_days > 0 else 0.0,
            "peak_date": peak_date,
            "peak_calls": peak_calls,
            "excluded_seed_calls": excluded_seed_calls,
            "by_model": by_model,
            "current_cycle": current_cycle,
            "prev_cycle": prev_cycle,
        }
    except Exception as e:
        logger.warning(f"[QuotaTracker] 누적 RPD 통계 조회 실패: {e}")
        cur_win = _get_quota_date_window_info(cur_qdate)
        prev_win = _get_quota_date_window_info(prev_qdate)
        return {
            "tracking_started_ts": None,
            "tracking_started_at": None,
            "tracking_started_quota_date": None,
            "latest_call_ts": None,
            "latest_call_at": None,
            "quota_limit": limit,
            "total_calls": 0,
            "ok_calls": 0,
            "error_calls": 0,
            "error_503_calls": 0,
            "error_429_calls": 0,
            "error_other_calls": 0,
            "success_rate_pct": 0.0,
            "error_rate_pct": 0.0,
            "active_days": 0,
            "avg_rpd": 0.0,
            "peak_date": None,
            "peak_calls": 0,
            "excluded_seed_calls": 0,
            "by_model": [],
            "current_cycle": {**cur_win, "next_reset_ts": next_reset_ts, "quota_limit": limit, "total_calls": 0, "remaining_rpd": limit, "percentage": 0.0, "raw_percentage": 0.0, "ok_calls": 0, "error_calls": 0, "error_503_calls": 0, "error_429_calls": 0, "error_other_calls": 0, "success_rate_pct": 0.0},
            "prev_cycle": {**prev_win, "next_reset_ts": None, "quota_limit": limit, "total_calls": 0, "remaining_rpd": limit, "percentage": 0.0, "raw_percentage": 0.0, "ok_calls": 0, "error_calls": 0, "error_503_calls": 0, "error_429_calls": 0, "error_other_calls": 0, "success_rate_pct": 0.0},
        }


def get_rpd_daily_history(
    quota_limit: int = DEFAULT_QUOTA_LIMIT,
    days: Optional[int] = None,
    include_translation_stats: bool = True,
) -> List[Dict[str, Any]]:
    """
    쿼터 주기(LA 자정 / KST 16·17시) 일자별 확정 실측 RPD 이력을 최신순으로 반환합니다.
    """
    limit = quota_limit if quota_limit > 0 else DEFAULT_QUOTA_LIMIT
    cur_qdate, prev_qdate = _get_current_and_prev_quota_dates()

    try:
        with sdb.db_connection() as conn:
            cursor = conn.cursor()

            min_ts_row = cursor.execute(
                f"SELECT MIN(timestamp) FROM api_call_logs WHERE {_REAL_TRANSLATION_FILTER_SQL}"
            ).fetchone()
            tracking_started_ts = int(min_ts_row[0]) if min_ts_row and min_ts_row[0] is not None else None
            tracking_started_qdate = (
                datetime.datetime.fromtimestamp(tracking_started_ts, tz=_LA_TZ).strftime("%Y-%m-%d")
                if tracking_started_ts is not None
                else None
            )

            rows = cursor.execute(
                f"""
                SELECT
                    TO_QUOTA_DATE(timestamp) AS qd,
                    COUNT(*) AS total_calls,
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0) AS ok_calls,
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0) AS error_calls,
                    COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0) AS err_503,
                    COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0) AS err_429,
                    COALESCE(SUM(CASE WHEN status_code NOT IN (200, 503, 429) THEN 1 ELSE 0 END), 0) AS err_other,
                    MIN(timestamp) AS first_ts,
                    MAX(timestamp) AS last_ts
                FROM api_call_logs
                WHERE {_REAL_TRANSLATION_FILTER_SQL}
                GROUP BY qd
                ORDER BY qd DESC
                """
            ).fetchall()

            model_rows = cursor.execute(
                f"""
                SELECT
                    TO_QUOTA_DATE(timestamp) AS qd,
                    COALESCE(model, 'unknown') AS m,
                    COUNT(*) AS cnt
                FROM api_call_logs
                WHERE {_REAL_TRANSLATION_FILTER_SQL}
                GROUP BY qd, m
                ORDER BY qd DESC, cnt DESC
                """
            ).fetchall()

            models_by_date: Dict[str, List[Dict[str, Any]]] = {}
            for qd, m_name, cnt in model_rows:
                if qd:
                    models_by_date.setdefault(qd, []).append({"model": m_name, "calls": int(cnt or 0)})

            trans_by_date: Dict[str, Dict[str, int]] = {}
            decision_by_date: Dict[str, int] = {}
            if include_translation_stats:
                t_rows = cursor.execute(
                    """
                    SELECT
                        TO_QUOTA_DATE(timestamp) AS qd,
                        COUNT(DISTINCT url) AS episodes,
                        COUNT(*) AS paragraphs,
                        COALESCE(SUM(LENGTH(translated)), 0) AS kr_chars,
                        COALESCE(SUM(LENGTH(original)), 0) AS jp_chars
                    FROM translations
                    WHERE timestamp > 0
                      AND (folderName IS NULL OR folderName NOT IN (SELECT folderName FROM manual_translation_novels))
                    GROUP BY qd
                    """
                ).fetchall()
                for qd, eps, paras, chars, jp_c in t_rows:
                    if qd:
                        trans_by_date[qd] = {
                            "episodes": int(eps or 0),
                            "paragraphs": int(paras or 0),
                            "kr_chars": int(chars or 0),
                            "jp_chars": int(jp_c or 0),
                        }

                try:
                    d_rows = cursor.execute(
                        "SELECT TO_QUOTA_DATE(timestamp) AS qd, COUNT(*) FROM decision_call_logs GROUP BY qd"
                    ).fetchall()
                    for qd, cnt in d_rows:
                        if qd:
                            decision_by_date[qd] = int(cnt or 0)
                except Exception:
                    pass

            history: List[Dict[str, Any]] = []
            for r in rows:
                qd = r[0]
                if not qd:
                    continue
                win = _get_quota_date_window_info(qd)
                total_calls = int(r[1] or 0)
                ok_calls = int(r[2] or 0)
                error_calls = int(r[3] or 0)
                err_503 = int(r[4] or 0)
                err_429 = int(r[5] or 0)
                err_other = int(r[6] or 0)
                first_ts = int(r[7]) if r[7] is not None else None
                last_ts = int(r[8]) if r[8] is not None else None

                raw_pct = round((total_calls / limit) * 100, 1)
                day_models = models_by_date.get(qd, [])
                t_info = trans_by_date.get(qd, {})
                episodes = t_info.get("episodes", 0)
                paragraphs = t_info.get("paragraphs", 0)
                kr_chars = t_info.get("kr_chars", 0)
                jp_chars = t_info.get("jp_chars", 0)
                day_efficiency = compute_rpd_efficiency(
                    total_calls=total_calls,
                    ok_calls=ok_calls,
                    paragraphs=paragraphs,
                    jp_chars=jp_chars,
                    kr_chars=kr_chars,
                )

                is_partial = bool(
                    tracking_started_qdate == qd
                    and tracking_started_ts is not None
                    and tracking_started_ts > win["window_start_ts"]
                )

                history.append({
                    "quota_date": qd,
                    "weekday_kr": win["weekday_kr"],
                    "window_start_ts": win["window_start_ts"],
                    "window_end_ts": win["window_end_ts"],
                    "window_kst_label": win["window_kst_label"],
                    "reset_hour": win["reset_hour"],
                    "is_dst": win["is_dst"],
                    "total_calls": total_calls,
                    "quota_limit": limit,
                    "usage_pct": min(raw_pct, 100.0),
                    "raw_usage_pct": raw_pct,
                    "ok_calls": ok_calls,
                    "error_calls": error_calls,
                    "error_503_calls": err_503,
                    "error_429_calls": err_429,
                    "error_other_calls": err_other,
                    "success_rate_pct": round((ok_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
                    "first_call_ts": first_ts,
                    "last_call_ts": last_ts,
                    "first_call_kst": (
                        datetime.datetime.fromtimestamp(first_ts, tz=_KST_TZ).strftime("%m-%d %H:%M:%S")
                        if first_ts is not None
                        else None
                    ),
                    "last_call_kst": (
                        datetime.datetime.fromtimestamp(last_ts, tz=_KST_TZ).strftime("%m-%d %H:%M:%S")
                        if last_ts is not None
                        else None
                    ),
                    "models": day_models,
                    "primary_model": day_models[0]["model"] if day_models else "-",
                    "episodes": episodes,
                    "paragraphs": paragraphs,
                    "kr_chars": kr_chars,
                    "jp_chars": jp_chars,
                    "paras_per_call": round(paragraphs / ok_calls, 1) if ok_calls > 0 and paragraphs > 0 else 0.0,
                    "chars_per_call": round(kr_chars / ok_calls) if ok_calls > 0 and kr_chars > 0 else 0,
                    "jp_chars_per_call": round(jp_chars / ok_calls) if ok_calls > 0 and jp_chars > 0 else 0,
                    "rpd_efficiency": day_efficiency,
                    "decision_calls": decision_by_date.get(qd, 0),
                    "is_current_cycle": qd == cur_qdate,
                    "is_prev_cycle": qd == prev_qdate,
                    "is_partial_tracking_start": is_partial,
                })

            if days is not None and days > 0:
                cutoff_date = (datetime.date.fromisoformat(cur_qdate) - datetime.timedelta(days=days - 1)).isoformat()
                history = [item for item in history if item["quota_date"] >= cutoff_date]

            return history
    except Exception as e:
        logger.warning(f"[QuotaTracker] 일별 RPD 이력 조회 실패: {e}")
        return []


def get_rpd_day_detail(quota_date: str, quota_limit: int = DEFAULT_QUOTA_LIMIT) -> Dict[str, Any]:
    """특정 쿼터 일자(YYYY-MM-DD)의 KST 24시간대별·모델별 RPD 세부 분포를 반환합니다."""
    win = _get_quota_date_window_info(quota_date)
    start_ts = win["window_start_ts"]
    end_ts = win["window_end_ts"]
    reset_hour = win["reset_hour"]

    with sdb.db_connection() as conn:
        cursor = conn.cursor()
        summary = _summarize_cycle_window(cursor, quota_date, quota_limit)

        hour_rows = cursor.execute(
            f"""
            SELECT
                TO_KST_HOUR(timestamp) AS kst_hour,
                COUNT(*) AS total_calls,
                COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0) AS ok_calls,
                COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0) AS err_503,
                COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0) AS err_429,
                COALESCE(SUM(CASE WHEN status_code NOT IN (200, 503, 429) THEN 1 ELSE 0 END), 0) AS err_other
            FROM api_call_logs
            WHERE timestamp >= ? AND timestamp < ?
              AND {_REAL_TRANSLATION_FILTER_SQL}
            GROUP BY kst_hour
            """,
            (start_ts, end_ts),
        ).fetchall()

        hour_map = {
            int(r[0]): {
                "total_calls": int(r[1] or 0),
                "ok_calls": int(r[2] or 0),
                "error_503_calls": int(r[3] or 0),
                "error_429_calls": int(r[4] or 0),
                "error_other_calls": int(r[5] or 0),
            }
            for r in hour_rows
            if r[0] is not None
        }

        ordered_hours = [(reset_hour + i) % 24 for i in range(24)]
        hourly = []
        for h in ordered_hours:
            info = hour_map.get(h, {})
            hourly.append({
                "hour": h,
                "is_reset_start": h == reset_hour,
                "total_calls": info.get("total_calls", 0),
                "ok_calls": info.get("ok_calls", 0),
                "error_503_calls": info.get("error_503_calls", 0),
                "error_429_calls": info.get("error_429_calls", 0),
                "error_other_calls": info.get("error_other_calls", 0),
            })

        model_rows = cursor.execute(
            f"""
            SELECT
                COALESCE(model, 'unknown') AS m,
                status_code,
                COUNT(*) AS cnt
            FROM api_call_logs
            WHERE timestamp >= ? AND timestamp < ?
              AND {_REAL_TRANSLATION_FILTER_SQL}
            GROUP BY m, status_code
            ORDER BY cnt DESC
            """,
            (start_ts, end_ts),
        ).fetchall()

        by_model_status = [
            {"model": r[0], "status_code": r[1], "count": int(r[2] or 0)}
            for r in model_rows
        ]

    return {
        "quota_date": quota_date,
        "window_kst_label": win["window_kst_label"],
        "summary": summary,
        "hourly": hourly,
        "by_model_status": by_model_status,
    }


def _summarize_decision_cycle_window(
    cursor,
    quota_date: str,
    quota_limit: int,
    *,
    end_ts_exclusive: Optional[int] = None,
    next_reset_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """특정 쿼터 일자 윈도우의 Decisions API 호출 통계를 산출합니다."""
    win = _get_quota_date_window_info(quota_date)
    start_ts = win["window_start_ts"]
    end_ts = end_ts_exclusive if end_ts_exclusive is not None else win["window_end_ts"]

    row = cursor.execute(
        """
        SELECT
            COUNT(*),
            COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code = 451 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(CASE WHEN status_code NOT IN (200, 451, 429, 503) THEN 1 ELSE 0 END), 0),
            COALESCE(SUM(input_tokens), 0),
            COALESCE(SUM(items_processed), 0),
            COALESCE(SUM(hits_count), 0),
            COALESCE(AVG(latency_ms), 0)
        FROM decision_call_logs
        WHERE timestamp >= ? AND timestamp < ?
        """,
        (start_ts, end_ts),
    ).fetchone()

    total_calls = int((row[0] if row else 0) or 0)
    ok_calls = int((row[1] if row else 0) or 0)
    error_calls = int((row[2] if row else 0) or 0)
    safety_blocked = int((row[3] if row else 0) or 0)
    err_429 = int((row[4] if row else 0) or 0)
    err_503 = int((row[5] if row else 0) or 0)
    err_other = int((row[6] if row else 0) or 0)
    input_tokens = int((row[7] if row else 0) or 0)
    items_processed = int((row[8] if row else 0) or 0)
    hits_count = int((row[9] if row else 0) or 0)
    avg_latency_ms = round(float((row[10] if row else 0.0) or 0.0), 1)

    limit = quota_limit if quota_limit > 0 else DECISION_DAILY_RPD_LIMIT
    raw_pct = round((total_calls / limit) * 100, 2)
    return {
        "quota_date": quota_date,
        "weekday_kr": win["weekday_kr"],
        "window_start_ts": start_ts,
        "window_end_ts": win["window_end_ts"],
        "window_kst_label": win["window_kst_label"],
        "reset_hour": win["reset_hour"],
        "is_dst": win["is_dst"],
        "next_reset_ts": next_reset_ts,
        "quota_limit": limit,
        "total_calls": total_calls,
        "remaining_rpd": max(0, limit - total_calls),
        "percentage": min(raw_pct, 100.0),
        "raw_percentage": raw_pct,
        "ok_calls": ok_calls,
        "error_calls": error_calls,
        "safety_blocked_calls": safety_blocked,
        "error_429_calls": err_429,
        "error_503_calls": err_503,
        "error_other_calls": err_other,
        "success_rate_pct": round((ok_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
        "input_tokens": input_tokens,
        "items_processed": items_processed,
        "hits_count": hits_count,
        "avg_latency_ms": avg_latency_ms,
    }


def get_decision_analytics_stats(
    days: Optional[int] = None,
    quota_limit: int = DECISION_DAILY_RPD_LIMIT,
) -> Dict[str, Any]:
    """
    Gemini Decisions API(gemini-decision-1) 누적 통계, 일별(쿼터 주기별) 사용 추이,
    모듈별 DB 반영 성과, KST 24시간·요일별 분포를 산출합니다.
    """
    limit = quota_limit if quota_limit > 0 else DECISION_DAILY_RPD_LIMIT
    cur_qdate, prev_qdate = _get_current_and_prev_quota_dates()
    next_reset_ts = int(get_next_quota_reset_dt().timestamp())

    try:
        with sdb.db_connection() as conn:
            cursor = conn.cursor()

            agg = cursor.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 451 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code NOT IN (200, 451, 429, 503) THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(question_count), 0),
                    COALESCE(SUM(items_processed), 0),
                    COALESCE(SUM(hits_count), 0),
                    COALESCE(AVG(latency_ms), 0),
                    MIN(timestamp),
                    MAX(timestamp)
                FROM decision_call_logs
                """
            ).fetchone()

            total_calls = int((agg[0] if agg else 0) or 0)
            ok_calls = int((agg[1] if agg else 0) or 0)
            error_calls = int((agg[2] if agg else 0) or 0)
            safety_blocked_calls = int((agg[3] if agg else 0) or 0)
            err_429 = int((agg[4] if agg else 0) or 0)
            err_503 = int((agg[5] if agg else 0) or 0)
            err_other = int((agg[6] if agg else 0) or 0)
            total_tokens = int((agg[7] if agg else 0) or 0)
            total_questions = int((agg[8] if agg else 0) or 0)
            total_items = int((agg[9] if agg else 0) or 0)
            total_hits = int((agg[10] if agg else 0) or 0)
            avg_latency = round(float((agg[11] if agg else 0.0) or 0.0), 1)
            min_ts = int(agg[12]) if agg and agg[12] is not None else None
            max_ts = int(agg[13]) if agg and agg[13] is not None else None

            # 판정 결과(decision_evaluations) 누적 및 모듈별 집계
            eval_agg = cursor.execute(
                """
                SELECT
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN applied = 1 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN applied = 0 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN applied = -1 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN verdict = 'safety_blocked' THEN 1 ELSE 0 END), 0)
                FROM decision_evaluations
                """
            ).fetchone()
            eval_summary = {
                "total": int((eval_agg[0] if eval_agg else 0) or 0),
                "applied": int((eval_agg[1] if eval_agg else 0) or 0),
                "pending": int((eval_agg[2] if eval_agg else 0) or 0),
                "dismissed": int((eval_agg[3] if eval_agg else 0) or 0),
                "safety_blocked": int((eval_agg[4] if eval_agg else 0) or 0),
            }

            eval_mod_rows = cursor.execute(
                """
                SELECT
                    module_key,
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN applied = 1 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN applied = 0 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN applied = -1 THEN 1 ELSE 0 END), 0)
                FROM decision_evaluations
                GROUP BY module_key
                """
            ).fetchall()
            eval_by_mod = {
                r[0]: {
                    "eval_total": int(r[1] or 0),
                    "eval_applied": int(r[2] or 0),
                    "eval_pending": int(r[3] or 0),
                    "eval_dismissed": int(r[4] or 0),
                }
                for r in eval_mod_rows
                if r[0]
            }

            applied_by_date_rows = cursor.execute(
                """
                SELECT TO_QUOTA_DATE(updated_at) AS qd, COUNT(*)
                FROM decision_evaluations
                WHERE applied = 1 AND updated_at > 0
                GROUP BY qd
                """
            ).fetchall()
            applied_by_date = {r[0]: int(r[1] or 0) for r in applied_by_date_rows if r[0]}

            mod_rows = cursor.execute(
                """
                SELECT
                    module_key,
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 451 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(items_processed), 0),
                    COALESCE(SUM(hits_count), 0),
                    COALESCE(AVG(latency_ms), 0)
                FROM decision_call_logs
                GROUP BY module_key
                ORDER BY COUNT(*) DESC
                """
            ).fetchall()

            seen_mods = set()
            by_module: List[Dict[str, Any]] = []
            for r in mod_rows:
                mk = r[0]
                if not mk:
                    continue
                seen_mods.add(mk)
                m_calls = int(r[1] or 0)
                m_ok = int(r[2] or 0)
                em = eval_by_mod.get(mk, {})
                by_module.append({
                    "module_key": mk,
                    "calls": m_calls,
                    "ok_calls": m_ok,
                    "error_calls": int(r[3] or 0),
                    "safety_blocked_calls": int(r[4] or 0),
                    "success_rate_pct": round((m_ok / m_calls) * 100, 1) if m_calls > 0 else 0.0,
                    "input_tokens": int(r[5] or 0),
                    "items_processed": int(r[6] or 0),
                    "hits_count": int(r[7] or 0),
                    "avg_latency_ms": round(float(r[8] or 0.0), 1),
                    "eval_total": em.get("eval_total", 0),
                    "eval_applied": em.get("eval_applied", 0),
                    "eval_pending": em.get("eval_pending", 0),
                    "eval_dismissed": em.get("eval_dismissed", 0),
                })

            for mk, em in eval_by_mod.items():
                if mk in seen_mods:
                    continue
                by_module.append({
                    "module_key": mk,
                    "calls": 0,
                    "ok_calls": 0,
                    "error_calls": 0,
                    "safety_blocked_calls": 0,
                    "success_rate_pct": 0.0,
                    "input_tokens": 0,
                    "items_processed": 0,
                    "hits_count": 0,
                    "avg_latency_ms": 0.0,
                    "eval_total": em.get("eval_total", 0),
                    "eval_applied": em.get("eval_applied", 0),
                    "eval_pending": em.get("eval_pending", 0),
                    "eval_dismissed": em.get("eval_dismissed", 0),
                })

            # 일자별 집계 (오래된 순)
            day_rows = cursor.execute(
                """
                SELECT
                    TO_QUOTA_DATE(timestamp) AS qd,
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code != 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 451 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 429 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code = 503 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(CASE WHEN status_code NOT IN (200, 451, 429, 503) THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(input_tokens), 0),
                    COALESCE(SUM(items_processed), 0),
                    COALESCE(SUM(hits_count), 0),
                    COALESCE(AVG(latency_ms), 0),
                    MIN(timestamp),
                    MAX(timestamp)
                FROM decision_call_logs
                GROUP BY qd
                ORDER BY qd ASC
                """
            ).fetchall()

            day_mod_rows = cursor.execute(
                """
                SELECT TO_QUOTA_DATE(timestamp) AS qd, module_key, COUNT(*) AS cnt
                FROM decision_call_logs
                GROUP BY qd, module_key
                ORDER BY qd ASC, cnt DESC
                """
            ).fetchall()
            mods_by_date: Dict[str, List[Dict[str, Any]]] = {}
            for qd, mk, cnt in day_mod_rows:
                if qd and mk:
                    mods_by_date.setdefault(qd, []).append({"module_key": mk, "calls": int(cnt or 0)})

            all_daily_asc: List[Dict[str, Any]] = []
            running_calls = 0
            running_tokens = 0
            running_items = 0
            running_hits = 0
            peak_date = None
            peak_calls = 0

            for r in day_rows:
                qd = r[0]
                if not qd:
                    continue
                win = _get_quota_date_window_info(qd)
                d_calls = int(r[1] or 0)
                d_ok = int(r[2] or 0)
                d_err = int(r[3] or 0)
                d_safety = int(r[4] or 0)
                d_429 = int(r[5] or 0)
                d_503 = int(r[6] or 0)
                d_other = int(r[7] or 0)
                d_tokens = int(r[8] or 0)
                d_items = int(r[9] or 0)
                d_hits = int(r[10] or 0)
                d_lat = round(float(r[11] or 0.0), 1)
                first_ts = int(r[12]) if r[12] is not None else None
                last_ts = int(r[13]) if r[13] is not None else None

                running_calls += d_calls
                running_tokens += d_tokens
                running_items += d_items
                running_hits += d_hits

                if d_calls > peak_calls or (d_calls == peak_calls and (peak_date is None or qd > peak_date)):
                    peak_calls = d_calls
                    peak_date = qd

                day_mods = mods_by_date.get(qd, [])
                raw_pct = round((d_calls / limit) * 100, 2)
                all_daily_asc.append({
                    "quota_date": qd,
                    "weekday_kr": win["weekday_kr"],
                    "window_kst_label": win["window_kst_label"],
                    "total_calls": d_calls,
                    "quota_limit": limit,
                    "usage_pct": min(raw_pct, 100.0),
                    "raw_usage_pct": raw_pct,
                    "ok_calls": d_ok,
                    "error_calls": d_err,
                    "safety_blocked_calls": d_safety,
                    "error_429_calls": d_429,
                    "error_503_calls": d_503,
                    "error_other_calls": d_other,
                    "success_rate_pct": round((d_ok / d_calls) * 100, 1) if d_calls > 0 else 0.0,
                    "input_tokens": d_tokens,
                    "items_processed": d_items,
                    "hits_count": d_hits,
                    "applied_count": applied_by_date.get(qd, 0),
                    "avg_latency_ms": d_lat,
                    "modules": day_mods,
                    "primary_module": day_mods[0]["module_key"] if day_mods else "-",
                    "first_call_ts": first_ts,
                    "last_call_ts": last_ts,
                    "first_call_kst": (
                        datetime.datetime.fromtimestamp(first_ts, tz=_KST_TZ).strftime("%m-%d %H:%M:%S")
                        if first_ts is not None
                        else None
                    ),
                    "last_call_kst": (
                        datetime.datetime.fromtimestamp(last_ts, tz=_KST_TZ).strftime("%m-%d %H:%M:%S")
                        if last_ts is not None
                        else None
                    ),
                    "cum_calls": running_calls,
                    "cum_tokens": running_tokens,
                    "cum_items": running_items,
                    "cum_hits": running_hits,
                    "is_current_cycle": qd == cur_qdate,
                    "is_prev_cycle": qd == prev_qdate,
                })

            active_days = len(all_daily_asc)
            avg_rpd = round(total_calls / active_days, 1) if active_days > 0 else 0.0

            filtered_asc = all_daily_asc
            if days is not None and days > 0:
                cutoff_date = (datetime.date.fromisoformat(cur_qdate) - datetime.timedelta(days=days - 1)).isoformat()
                filtered_asc = [d for d in all_daily_asc if d["quota_date"] >= cutoff_date]
            daily_history_desc = list(reversed(filtered_asc))

            now_ts = int(time.time())
            cur_cycle = _summarize_decision_cycle_window(
                cursor,
                cur_qdate,
                limit,
                end_ts_exclusive=now_ts + 1,
                next_reset_ts=next_reset_ts,
            )
            prev_cycle = _summarize_decision_cycle_window(cursor, prev_qdate, limit)

            # KST 24시간대별 누적 분포
            hour_rows = cursor.execute(
                """
                SELECT
                    TO_KST_HOUR(timestamp) AS h,
                    COUNT(*),
                    COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                    COALESCE(SUM(items_processed), 0),
                    COALESCE(SUM(hits_count), 0),
                    COALESCE(SUM(input_tokens), 0)
                FROM decision_call_logs
                GROUP BY h
                """
            ).fetchall()
            hour_map = {
                int(r[0]): {
                    "calls": int(r[1] or 0),
                    "ok_calls": int(r[2] or 0),
                    "items_processed": int(r[3] or 0),
                    "hits_count": int(r[4] or 0),
                    "input_tokens": int(r[5] or 0),
                }
                for r in hour_rows
                if r[0] is not None
            }
            hourly_list = []
            peak_hour = 0
            peak_hour_calls = 0
            for h in range(24):
                hm = hour_map.get(h, {})
                hc = hm.get("calls", 0)
                if hc > peak_hour_calls:
                    peak_hour_calls = hc
                    peak_hour = h
                hourly_list.append({
                    "hour": h,
                    "calls": hc,
                    "ok_calls": hm.get("ok_calls", 0),
                    "items_processed": hm.get("items_processed", 0),
                    "hits_count": hm.get("hits_count", 0),
                    "input_tokens": hm.get("input_tokens", 0),
                })

            # 요일별 분포 (월~일 순서: strftime("%w") 1,2,3,4,5,6,0)
            dow_rows = cursor.execute(
                """
                SELECT
                    TO_QUOTA_DOW(timestamp) AS dw,
                    COUNT(*),
                    COALESCE(SUM(items_processed), 0),
                    COALESCE(SUM(hits_count), 0)
                FROM decision_call_logs
                GROUP BY dw
                """
            ).fetchall()
            dow_map = {
                int(r[0]): {
                    "calls": int(r[1] or 0),
                    "items_processed": int(r[2] or 0),
                    "hits_count": int(r[3] or 0),
                }
                for r in dow_rows
                if r[0] is not None
            }
            dow_order = [(1, "월"), (2, "화"), (3, "수"), (4, "목"), (5, "금"), (6, "토"), (0, "일")]
            dow_list = []
            weekday_calls = 0
            weekend_calls = 0
            peak_dow_label = "-"
            peak_dow_calls = -1
            for dw_num, dw_lbl in dow_order:
                dm = dow_map.get(dw_num, {})
                dc = dm.get("calls", 0)
                if dw_num in (0, 6):
                    weekend_calls += dc
                else:
                    weekday_calls += dc
                if dc > peak_dow_calls:
                    peak_dow_calls = dc
                    peak_dow_label = dw_lbl
                dow_list.append({
                    "dow": dw_num,
                    "label": dw_lbl,
                    "calls": dc,
                    "items_processed": dm.get("items_processed", 0),
                    "hits_count": dm.get("hits_count", 0),
                })
            dow_total = weekday_calls + weekend_calls
            weekday_pct = round((weekday_calls / dow_total) * 100, 1) if dow_total > 0 else 0.0
            weekend_pct = round((weekend_calls / dow_total) * 100, 1) if dow_total > 0 else 0.0

            tracking_started_at = (
                datetime.datetime.fromtimestamp(min_ts, tz=_KST_TZ).strftime("%Y-%m-%d %H:%M:%S")
                if min_ts is not None
                else None
            )
            tracking_started_qdate = (
                datetime.datetime.fromtimestamp(min_ts, tz=_LA_TZ).strftime("%Y-%m-%d")
                if min_ts is not None
                else None
            )

            return {
                "summary": {
                    "model": DECISION_MODEL_NAME,
                    "quota_limit": limit,
                    "total_calls": total_calls,
                    "ok_calls": ok_calls,
                    "error_calls": error_calls,
                    "safety_blocked_calls": safety_blocked_calls,
                    "error_429_calls": err_429,
                    "error_503_calls": err_503,
                    "error_other_calls": err_other,
                    "success_rate_pct": round((ok_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
                    "error_rate_pct": round((error_calls / total_calls) * 100, 1) if total_calls > 0 else 0.0,
                    "total_input_tokens": total_tokens,
                    "total_question_count": total_questions,
                    "total_items_processed": total_items,
                    "total_hits": total_hits,
                    "hit_rate_pct": round((total_hits / total_items) * 100, 1) if total_items > 0 else 0.0,
                    "avg_latency_ms": avg_latency,
                    "active_days": active_days,
                    "avg_rpd": avg_rpd,
                    "peak_date": peak_date,
                    "peak_calls": peak_calls,
                    "tracking_started_ts": min_ts,
                    "tracking_started_at": tracking_started_at,
                    "tracking_started_quota_date": tracking_started_qdate,
                    "last_call_ts": max_ts,
                    "current_cycle": cur_cycle,
                    "prev_cycle": prev_cycle,
                    "evaluations": eval_summary,
                },
                "by_module": by_module,
                "daily_series": filtered_asc,
                "daily_history": daily_history_desc,
                "hourly_distribution": {
                    "hours": hourly_list,
                    "peak_hour": peak_hour if total_calls > 0 else None,
                    "peak_hour_calls": peak_hour_calls,
                },
                "dow_distribution": {
                    "days": dow_list,
                    "peak_dow_label": peak_dow_label if total_calls > 0 else "-",
                    "weekday_pct": weekday_pct,
                    "weekend_pct": weekend_pct,
                },
            }
    except Exception as e:
        logger.warning(f"[DecisionQuota] 누적/일별 통계 산출 실패: {e}")
        cur_win = _get_quota_date_window_info(cur_qdate)
        prev_win = _get_quota_date_window_info(prev_qdate)
        empty_cycle = {
            "quota_limit": limit,
            "total_calls": 0,
            "remaining_rpd": limit,
            "percentage": 0.0,
            "raw_percentage": 0.0,
            "ok_calls": 0,
            "error_calls": 0,
            "safety_blocked_calls": 0,
            "error_429_calls": 0,
            "error_503_calls": 0,
            "error_other_calls": 0,
            "success_rate_pct": 0.0,
            "input_tokens": 0,
            "items_processed": 0,
            "hits_count": 0,
            "avg_latency_ms": 0.0,
        }
        return {
            "summary": {
                "model": DECISION_MODEL_NAME,
                "quota_limit": limit,
                "total_calls": 0,
                "ok_calls": 0,
                "error_calls": 0,
                "safety_blocked_calls": 0,
                "error_429_calls": 0,
                "error_503_calls": 0,
                "error_other_calls": 0,
                "success_rate_pct": 0.0,
                "error_rate_pct": 0.0,
                "total_input_tokens": 0,
                "total_question_count": 0,
                "total_items_processed": 0,
                "total_hits": 0,
                "hit_rate_pct": 0.0,
                "avg_latency_ms": 0.0,
                "active_days": 0,
                "avg_rpd": 0.0,
                "peak_date": None,
                "peak_calls": 0,
                "tracking_started_ts": None,
                "tracking_started_at": None,
                "tracking_started_quota_date": None,
                "last_call_ts": None,
                "current_cycle": {**cur_win, "next_reset_ts": next_reset_ts, **empty_cycle},
                "prev_cycle": {**prev_win, "next_reset_ts": None, **empty_cycle},
                "evaluations": {"total": 0, "applied": 0, "pending": 0, "dismissed": 0, "safety_blocked": 0},
            },
            "by_module": [],
            "daily_series": [],
            "daily_history": [],
            "hourly_distribution": {
                "hours": [{"hour": h, "calls": 0, "ok_calls": 0, "items_processed": 0, "hits_count": 0, "input_tokens": 0} for h in range(24)],
                "peak_hour": None,
                "peak_hour_calls": 0,
            },
            "dow_distribution": {
                "days": [{"dow": dw, "label": lbl, "calls": 0, "items_processed": 0, "hits_count": 0} for dw, lbl in [(1, "월"), (2, "화"), (3, "수"), (4, "목"), (5, "금"), (6, "토"), (0, "일")]],
                "peak_dow_label": "-",
                "weekday_pct": 0.0,
                "weekend_pct": 0.0,
            },
        }


def get_decision_day_detail(
    quota_date: str,
    quota_limit: int = DECISION_DAILY_RPD_LIMIT,
) -> Dict[str, Any]:
    """특정 쿼터 일자(YYYY-MM-DD)의 Decisions API KST 24시간대별·모듈별 세부 분포를 반환합니다."""
    win = _get_quota_date_window_info(quota_date)
    start_ts = win["window_start_ts"]
    end_ts = win["window_end_ts"]
    reset_hour = win["reset_hour"]

    with sdb.db_connection() as conn:
        cursor = conn.cursor()
        summary = _summarize_decision_cycle_window(cursor, quota_date, quota_limit)

        hour_rows = cursor.execute(
            """
            SELECT
                TO_KST_HOUR(timestamp) AS kst_hour,
                COUNT(*),
                COALESCE(SUM(CASE WHEN status_code = 200 THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN status_code = 451 THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN status_code != 200 AND status_code != 451 THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(input_tokens), 0),
                COALESCE(SUM(items_processed), 0),
                COALESCE(SUM(hits_count), 0)
            FROM decision_call_logs
            WHERE timestamp >= ? AND timestamp < ?
            GROUP BY kst_hour
            """,
            (start_ts, end_ts),
        ).fetchall()

        hour_map = {
            int(r[0]): {
                "total_calls": int(r[1] or 0),
                "ok_calls": int(r[2] or 0),
                "safety_blocked_calls": int(r[3] or 0),
                "error_other_calls": int(r[4] or 0),
                "input_tokens": int(r[5] or 0),
                "items_processed": int(r[6] or 0),
                "hits_count": int(r[7] or 0),
            }
            for r in hour_rows
            if r[0] is not None
        }

        ordered_hours = [(reset_hour + i) % 24 for i in range(24)]
        hourly = []
        for h in ordered_hours:
            info = hour_map.get(h, {})
            hourly.append({
                "hour": h,
                "is_reset_start": h == reset_hour,
                "total_calls": info.get("total_calls", 0),
                "ok_calls": info.get("ok_calls", 0),
                "safety_blocked_calls": info.get("safety_blocked_calls", 0),
                "error_other_calls": info.get("error_other_calls", 0),
                "input_tokens": info.get("input_tokens", 0),
                "items_processed": info.get("items_processed", 0),
                "hits_count": info.get("hits_count", 0),
            })

        mod_rows = cursor.execute(
            """
            SELECT
                module_key,
                status_code,
                COUNT(*) AS cnt,
                COALESCE(SUM(input_tokens), 0),
                COALESCE(SUM(items_processed), 0),
                COALESCE(SUM(hits_count), 0)
            FROM decision_call_logs
            WHERE timestamp >= ? AND timestamp < ?
            GROUP BY module_key, status_code
            ORDER BY cnt DESC
            """,
            (start_ts, end_ts),
        ).fetchall()

        by_module_status = [
            {
                "module_key": r[0],
                "status_code": int(r[1] or 0),
                "count": int(r[2] or 0),
                "input_tokens": int(r[3] or 0),
                "items_processed": int(r[4] or 0),
                "hits_count": int(r[5] or 0),
            }
            for r in mod_rows
        ]

    return {
        "quota_date": quota_date,
        "window_kst_label": win["window_kst_label"],
        "summary": summary,
        "hourly": hourly,
        "by_module_status": by_module_status,
    }

