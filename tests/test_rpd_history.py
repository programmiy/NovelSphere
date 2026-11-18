import datetime
import zoneinfo

from fastapi.testclient import TestClient

import server.database as sdb
from server.models import ApiCallLog, DecisionCallLog, ManualTranslationNovel, Translation
from server.quota import (
    get_rpd_cumulative_stats,
    get_rpd_daily_history,
    get_rpd_day_detail,
)
from server.server import app

client = TestClient(app)

_LA_TZ = zoneinfo.ZoneInfo("America/Los_Angeles")
_KST_TZ = zoneinfo.ZoneInfo("Asia/Seoul")


def _ts_la(year: int, month: int, day: int, hour: int = 12, minute: int = 0) -> int:
    return int(datetime.datetime(year, month, day, hour, minute, 0, tzinfo=_LA_TZ).timestamp())


def _clear_rpd_test_tables():
    with sdb.SessionLocal() as db:
        db.query(ApiCallLog).delete()
        db.query(DecisionCallLog).delete()
        db.query(Translation).filter(
            Translation.folderName.in_(["RPD일반작", "RPD검열작"])
        ).delete(synchronize_session=False)
        db.query(ManualTranslationNovel).filter(
            ManualTranslationNovel.folderName == "RPD검열작"
        ).delete(synchronize_session=False)
        db.commit()


def test_rpd_cumulative_and_daily_history_excludes_seeds_and_decisions():
    _clear_rpd_test_tables()

    la_now = datetime.datetime.now(_LA_TZ)
    cur_date = la_now.date()
    prev_date = cur_date - datetime.timedelta(days=1)
    old_date = cur_date - datetime.timedelta(days=2)
    pre_track_date = cur_date - datetime.timedelta(days=10)

    cur_ts = int(datetime.datetime(cur_date.year, cur_date.month, cur_date.day, 1, 10, tzinfo=_LA_TZ).timestamp())
    prev_ts1 = int(datetime.datetime(prev_date.year, prev_date.month, prev_date.day, 2, 0, tzinfo=_LA_TZ).timestamp())
    prev_ts2 = int(datetime.datetime(prev_date.year, prev_date.month, prev_date.day, 15, 30, tzinfo=_LA_TZ).timestamp())
    old_ts = int(datetime.datetime(old_date.year, old_date.month, old_date.day, 10, 0, tzinfo=_LA_TZ).timestamp())
    pre_ts = int(datetime.datetime(pre_track_date.year, pre_track_date.month, pre_track_date.day, 10, 0, tzinfo=_LA_TZ).timestamp())

    try:
        with sdb.SessionLocal() as db:
            # 1) 실제 번역용 호출 기록
            db.add_all([
                # old_date: 2건 (200 x1, 429 x1)
                ApiCallLog(timestamp=old_ts, model="gemini-3.5-flash-lite", status_code=200),
                ApiCallLog(timestamp=old_ts + 5, model="gemini-3.5-flash-lite", status_code=429),
                # prev_date: 3건 (200 x2, 503 x1)
                ApiCallLog(timestamp=prev_ts1, model="gemini-3.5-flash-lite", status_code=200),
                ApiCallLog(timestamp=prev_ts2, model="gemini-3.5-flash-lite", status_code=200),
                ApiCallLog(timestamp=prev_ts2 + 10, model="gemini-3.5-flash-lite", status_code=503),
                # cur_date: 1건 (200 x1)
                ApiCallLog(timestamp=cur_ts, model="gemini-3.8-flash", status_code=200),
                # 제외 대상: 가짜 백필 시드 & Decisions API
                ApiCallLog(timestamp=old_ts + 20, model="gemini-default", status_code=200),
                ApiCallLog(timestamp=prev_ts1 + 20, model="gemini-decision-1", status_code=200),
            ])
            db.add(DecisionCallLog(
                timestamp=prev_ts1 + 30,
                module_key="ai_review_triage",
                model="gemini-decision-1",
                status_code=200,
                input_tokens=100,
            ))

            # 2) 번역 결과 (로깅 이전 1건 + 직전 주기 일반 2문단 + 직전 주기 검열 1문단)
            db.add(ManualTranslationNovel(folderName="RPD검열작", source_url="https://novel18.syosetu.com/n9999zz/", created_at=prev_ts1))
            db.add_all([
                Translation(url="https://ncode.syosetu.com/n1/1/", pid="p1", original="a", translated="가", timestamp=pre_ts, folderName="RPD일반작"),
                Translation(url="https://ncode.syosetu.com/n1/2/", pid="p1", original="b", translated="나나", timestamp=prev_ts1, folderName="RPD일반작"),
                Translation(url="https://ncode.syosetu.com/n1/2/", pid="p2", original="c", translated="다다다", timestamp=prev_ts2, folderName="RPD일반작"),
                Translation(url="https://novel18.syosetu.com/n9999zz/1/", pid="p1", original="d", translated="라", timestamp=prev_ts1, folderName="RPD검열작"),
            ])
            db.commit()

        stats = get_rpd_cumulative_stats(quota_limit=500)
        assert stats["total_calls"] == 6
        assert stats["ok_calls"] == 4
        assert stats["error_calls"] == 2
        assert stats["error_503_calls"] == 1
        assert stats["error_429_calls"] == 1
        assert stats["excluded_seed_calls"] == 1
        assert stats["active_days"] == 3
        assert stats["avg_rpd"] == 2.0
        assert stats["peak_date"] == prev_date.isoformat()
        assert stats["peak_calls"] == 3
        assert stats["tracking_started_quota_date"] == old_date.isoformat()
        assert stats["prev_cycle"]["total_calls"] == 3
        assert stats["prev_cycle"]["ok_calls"] == 2
        assert stats["prev_cycle"]["error_503_calls"] == 1
        assert stats["current_cycle"]["total_calls"] == 1
        assert stats["current_cycle"]["remaining_rpd"] == 499

        history = get_rpd_daily_history(quota_limit=500)
        assert len(history) == 3
        assert [h["quota_date"] for h in history] == [cur_date.isoformat(), prev_date.isoformat(), old_date.isoformat()]

        prev_row = history[1]
        assert prev_row["is_prev_cycle"] is True
        assert prev_row["episodes"] == 1
        assert prev_row["paragraphs"] == 2
        assert prev_row["kr_chars"] == 5
        assert prev_row["decision_calls"] == 1

        # /admin/analytics 통합 확인
        res = client.get("/admin/analytics")
        assert res.status_code == 200
        analytics = res.json()
        assert analytics["rpd_stats"]["total_calls"] == 6
        assert analytics["efficiency"]["confirmed_total_api_calls"] == 6
        assert analytics["efficiency"]["confirmed_ok_api_calls"] == 4

        trends = analytics["activity"]["daily_trends"]
        by_date = {t["date"]: t for t in trends}
        assert by_date[pre_track_date.isoformat()]["api_calls"] is None
        assert by_date[pre_track_date.isoformat()]["cum_api_calls"] is None
        assert by_date[prev_date.isoformat()]["api_calls"] == 3
        assert by_date[prev_date.isoformat()]["api_ok_calls"] == 2
        assert by_date[prev_date.isoformat()]["api_error_calls"] == 1
        assert by_date[prev_date.isoformat()]["cum_api_calls"] == 5  # old(2) + prev(3)

        # 특정 소설 스코프 시 일별 api_calls는 None 유지
        res_scoped = client.get("/admin/analytics?folder_name=RPD일반작")
        assert res_scoped.status_code == 200
        scoped_trends = res_scoped.json()["activity"]["daily_trends"]
        assert all(t["api_calls"] is None for t in scoped_trends)

        # /rpd 페이지 및 /api/rpd/* 엔드포인트 검증
        page_res = client.get("/rpd")
        assert page_res.status_code == 200
        assert "Gemini API RPD 일별 사용 이력" in page_res.text

        hist_res = client.get("/api/rpd/history?status_filter=has_429")
        assert hist_res.status_code == 200
        hist_data = hist_res.json()
        assert hist_data["total_days"] == 3
        assert hist_data["filtered_days"] == 1
        assert hist_data["items"][0]["quota_date"] == old_date.isoformat()

        detail = get_rpd_day_detail(prev_date.isoformat())
        assert len(detail["hourly"]) == 24
        assert sum(h["total_calls"] for h in detail["hourly"]) == 3

        detail_res = client.get(f"/api/rpd/day/{prev_date.isoformat()}")
        assert detail_res.status_code == 200
        assert detail_res.json()["summary"]["total_calls"] == 3

        bad_detail = client.get("/api/rpd/day/not-a-date")
        assert bad_detail.status_code == 400
    finally:
        _clear_rpd_test_tables()


def test_rpd_empty_db_and_dst_transition_window():
    _clear_rpd_test_tables()
    empty_stats = get_rpd_cumulative_stats()
    assert empty_stats["total_calls"] == 0
    assert empty_stats["tracking_started_ts"] is None

    # 2026-11-01은 LA DST 종료 전환일(16:00 KST 시작 ~ 익일 17:00 KST 종료)
    dst_detail = get_rpd_day_detail("2026-11-01")
    assert dst_detail["window_kst_label"] == "11-01 16:00 ~ 11-02 17:00"
    assert dst_detail["summary"]["reset_hour"] == 16
    assert dst_detail["summary"]["is_dst"] is True
