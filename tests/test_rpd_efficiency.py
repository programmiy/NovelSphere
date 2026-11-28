import datetime
import zoneinfo

from fastapi.testclient import TestClient

import server.database as sdb
from server.models import ApiCallLog, ManualTranslationNovel, Translation
from server.quota import (
    CHUNK_HARD_CHAR_LIMIT,
    CHUNK_SOFT_CHAR_TARGET,
    compute_rpd_efficiency,
    get_quota_summary,
    get_rpd_daily_history,
    invalidate_quota_cache,
)
from server.routers.unclassified import ensure_novel_works_table
from server.server import app

client = TestClient(app)
_LA_TZ = zoneinfo.ZoneInfo("America/Los_Angeles")


def test_compute_rpd_efficiency_unit_cases():
    # 1. 고밀도 서술(평균 JP 46자 -> para_target=50): 글자 축 주도 100%
    dense = compute_rpd_efficiency(
        total_calls=10,
        ok_calls=10,
        paragraphs=400,
        jp_chars=18400,
        kr_chars=22080,
        remaining_rpd=490,
    )
    assert dense["char_target"] == CHUNK_SOFT_CHAR_TARGET
    assert dense["char_hard_limit"] == CHUNK_HARD_CHAR_LIMIT
    assert dense["para_target"] == 50
    assert dense["density_label"] == "고밀도 서술"
    assert dense["eff_pct"] == 100.0
    assert dense["char_eff_pct"] == 100.0
    assert dense["para_eff_pct"] == 80.0
    assert dense["dominant_axis"] == "chars"
    assert dense["dominant_axis_label"] == "글자"
    assert dense["grade"] == "optimal"
    assert dense["pure_eff_pct"] == 100.0
    assert dense["error_loss_pct"] == 0.0
    assert dense["est_remaining_jp_chars_max"] == 490 * 1840
    assert dense["est_remaining_jp_chars_hard_max"] == 490 * 2000
    assert dense["est_remaining_jp_chars_pace"] == 490 * 1840
    assert dense["est_remaining_kr_chars_pace"] == 490 * 2208

    # 2. 짧은 대사(평균 JP ~12.8자 -> para_target=70): 문단 축 주도 100%
    dialogue = compute_rpd_efficiency(
        total_calls=2,
        ok_calls=2,
        paragraphs=140,
        jp_chars=1800,
        kr_chars=2100,
    )
    assert dialogue["para_target"] == 70
    assert dialogue["density_label"] == "짧은 대사"
    assert dialogue["eff_pct"] == 100.0
    assert dialogue["para_eff_pct"] == 100.0
    assert dialogue["char_eff_pct"] == 48.9
    assert dialogue["dominant_axis"] == "paragraphs"
    assert dialogue["dominant_axis_label"] == "문단"

    # 3. 균형 (두 축 차이 <= 5%p)
    balanced = compute_rpd_efficiency(
        total_calls=2,
        ok_calls=2,
        paragraphs=100,
        jp_chars=3000,  # avg 30 -> para_target=55, para_eff=90.9%, char_eff=81.5% -> 9.4%p 차이
        kr_chars=3480,
    )
    assert balanced["dominant_axis"] == "paragraphs"
    balanced_close = compute_rpd_efficiency(
        total_calls=2,
        ok_calls=2,
        paragraphs=88,
        jp_chars=2944,  # avg 33.5 -> para_target=51, para_eff=86.3%, char_eff=80.0% -> 6.3%p
        kr_chars=3400,
    )
    assert balanced_close["dominant_axis"] == "paragraphs"
    balanced_exact = compute_rpd_efficiency(
        total_calls=2,
        ok_calls=2,
        paragraphs=82,
        jp_chars=2944,  # avg 35.9 -> para_target=50, para_eff=82.0%, char_eff=80.0% -> 2.0%p
        kr_chars=3400,
    )
    assert balanced_exact["dominant_axis"] == "balanced"
    assert balanced_exact["dominant_axis_label"] == "균형"

    # 4. 503 오류 손실 반영 (총 5회 중 성공 4회)
    with_err = compute_rpd_efficiency(
        total_calls=5,
        ok_calls=4,
        paragraphs=160,
        jp_chars=6624,  # ok 기준 1656자/회(90.0%), total 기준 1324.8자/회(72.0%)
        kr_chars=7600,
        remaining_rpd=100,
    )
    assert with_err["eff_pct"] == 72.0
    assert with_err["grade"] == "warn"
    assert with_err["pure_eff_pct"] == 90.0
    assert with_err["error_calls"] == 1
    assert with_err["error_loss_pct"] == 18.0

    # 5. 저효율 (< 55%)
    low_eff = compute_rpd_efficiency(
        total_calls=10,
        ok_calls=10,
        paragraphs=80,
        jp_chars=4000,
        kr_chars=4800,
    )
    assert low_eff["grade"] == "low"
    assert low_eff["eff_pct"] < 55.0

    # 6. 100% 초과 원샷/fast-pass 구간 raw_eff_pct 보존, eff_pct 캡
    over_cap = compute_rpd_efficiency(
        total_calls=1,
        ok_calls=1,
        paragraphs=40,
        jp_chars=2000,
        kr_chars=2400,
    )
    assert over_cap["raw_eff_pct"] == 108.7
    assert over_cap["eff_pct"] == 100.0

    # 7. 0콜 대기 상태
    idle = compute_rpd_efficiency(
        total_calls=0,
        ok_calls=0,
        paragraphs=0,
        jp_chars=0,
        kr_chars=0,
        remaining_rpd=500,
    )
    assert idle["eff_pct"] is None
    assert idle["pure_eff_pct"] is None
    assert idle["dominant_axis"] == "none"
    assert idle["dominant_axis_label"] == "대기"
    assert idle["grade"] == "idle"
    assert idle["est_remaining_jp_chars_pace"] == 500 * 1840


def test_quota_summary_notifications_and_rpd_history_integration():
    la_now = datetime.datetime.now(_LA_TZ)
    cur_date = la_now.date()
    cur_ts = int(datetime.datetime(cur_date.year, cur_date.month, cur_date.day, 1, 15, tzinfo=_LA_TZ).timestamp())
    old_ts = cur_ts - 86400 * 5

    folders = ["효율테스트일반작", "효율테스트검열작"]
    urls = [
        "https://ncode.syosetu.com/n9001ef/1/",
        "https://ncode.syosetu.com/n9001ef/2/",
        "https://novel18.syosetu.com/n9002ef/1/",
    ]

    with sdb.SessionLocal() as db:
        db.query(ApiCallLog).delete()
        db.query(Translation).filter(Translation.url.in_(urls)).delete(synchronize_session=False)
        db.query(ManualTranslationNovel).filter(
            ManualTranslationNovel.folderName == "효율테스트검열작"
        ).delete(synchronize_session=False)
        db.commit()

    invalidate_quota_cache()

    try:
        with sdb.SessionLocal() as db:
            # 오늘 호출 3회: 200 x2, 503 x1 (+ Decisions 1회는 제외되어야 함)
            db.add_all([
                ApiCallLog(timestamp=cur_ts, model="gemini-3.5-flash-lite", status_code=200),
                ApiCallLog(timestamp=cur_ts + 10, model="gemini-3.5-flash-lite", status_code=200),
                ApiCallLog(timestamp=cur_ts + 20, model="gemini-3.5-flash-lite", status_code=503),
                ApiCallLog(timestamp=cur_ts + 30, model="gemini-decision-1", status_code=200),
            ])
            db.add(ManualTranslationNovel(
                folderName="효율테스트검열작",
                source_url="https://novel18.syosetu.com/n9002ef/",
                created_at=cur_ts,
            ))
            # 신규 회차 일반작 2문단(JP 100+50=150? 크게 넣어보자: JP 1840x2=3680자, KR 4000자)
            # + 과거 회차 수정(timestamp=cur_ts이지만 과거 timestamp 레코드 존재 -> 오늘 신규에서 제외)
            # + 검열작(영구 제외)
            db.add_all([
                Translation(
                    url=urls[0],
                    pid="p1",
                    original="あ" * 1840,
                    translated="가" * 2000,
                    timestamp=cur_ts,
                    folderName=folders[0],
                ),
                Translation(
                    url=urls[0],
                    pid="p2",
                    original="い" * 1840,
                    translated="나" * 2000,
                    timestamp=cur_ts + 15,
                    folderName=folders[0],
                ),
                Translation(
                    url=urls[1],
                    pid="p1",
                    original="う" * 100,
                    translated="다" * 100,
                    timestamp=old_ts,
                    folderName=folders[0],
                ),
                Translation(
                    url=urls[1],
                    pid="p2",
                    original="え" * 100,
                    translated="라" * 100,
                    timestamp=cur_ts,
                    folderName=folders[0],
                ),
                Translation(
                    url=urls[2],
                    pid="p1",
                    original="お" * 500,
                    translated="마" * 500,
                    timestamp=cur_ts,
                    folderName=folders[1],
                ),
            ])
            db.commit()

        invalidate_quota_cache()
        summary = get_quota_summary(quota_limit=500)
        assert summary["api_calls_today"] == 3
        assert summary["ok_calls_today"] == 2
        assert summary["error_calls_today"] == 1
        assert summary["error_503_calls_today"] == 1
        assert summary["remaining_rpd"] == 497
        assert summary["today_episodes_count"] == 1
        assert summary["today_translations_count"] == 2
        assert summary["today_jp_chars"] == 3680
        assert summary["today_kr_chars"] == 4000

        eff = summary["rpd_efficiency"]
        assert eff is not None
        assert eff["pure_eff_pct"] == 100.0  # 3680 / 2 / 1840 = 100%
        assert eff["eff_pct"] == 66.7  # 3680 / 3 / 1840 = 66.7%
        assert eff["dominant_axis"] == "chars"
        assert eff["error_loss_pct"] == 33.3

        for endpoint in ("/api/notifications/summary", "/api/status/summary"):
            res = client.get(endpoint)
            assert res.status_code == 200
            payload = res.json()
            assert payload["today_kr_chars"] == 4000
            assert payload["today_jp_chars"] == 3680
            assert payload["ok_calls_today"] == 2
            assert payload["error_503_calls_today"] == 1
            assert payload["remaining_rpd"] == 497
            assert payload["rpd_efficiency"]["eff_pct"] == 66.7

        # /api/rpd/history & /rpd HTML 확인
        # get_rpd_daily_history는 일자별 GROUP BY qd 집계를 사용하므로 cur_ts에 기록된 일반작 3건(3680+100 JP, 4000+100 KR) 반영
        history = get_rpd_daily_history(quota_limit=500)
        cur_row = next(r for r in history if r["quota_date"] == cur_date.isoformat())
        assert cur_row["jp_chars"] == 3780
        assert cur_row["kr_chars"] == 4100
        assert cur_row["jp_chars_per_call"] == 1890
        assert cur_row["rpd_efficiency"]["eff_pct"] == 68.5  # (3780 / 3) / 1840 * 100

        rpd_api = client.get("/api/rpd/history")
        assert rpd_api.status_code == 200
        rpd_item = rpd_api.json()["items"][0]
        assert rpd_item["rpd_efficiency"]["pure_eff_pct"] == 100.0
        assert rpd_item["rpd_efficiency"]["pure_raw_eff_pct"] == 102.7

        rpd_page = client.get("/rpd")
        assert rpd_page.status_code == 200
        assert "rpd_efficiency" in rpd_page.text
        assert "formatCompactChars" in rpd_page.text
    finally:
        with sdb.SessionLocal() as db:
            db.query(ApiCallLog).delete()
            db.query(Translation).filter(Translation.url.in_(urls)).delete(synchronize_session=False)
            db.query(ManualTranslationNovel).filter(
                ManualTranslationNovel.folderName == "효율테스트검열작"
            ).delete(synchronize_session=False)
            db.commit()
        invalidate_quota_cache()


def test_unclassified_novels_returns_char_counts_and_high_density():
    ensure_novel_works_table()
    dense_work = "16817139990000000001"
    light_work = "16817139990000000002"
    dense_url = f"https://kakuyomu.jp/works/{dense_work}/episodes/1"
    light_url = f"https://kakuyomu.jp/works/{light_work}/episodes/1"
    test_urls = [dense_url, light_url]
    test_wids = [f"kakuyomu:{dense_work}", f"kakuyomu:{light_work}"]

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.url.in_(test_urls)).delete(synchronize_session=False)
        db.commit()

    conn = sdb.get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM novel_works WHERE work_id IN (?, ?)", tuple(test_wids))
        cur.execute(
            """
            INSERT INTO novel_works (work_id, platform, novel_title, work_url, created_at, updated_at)
            VALUES (?, 'Kakuyomu', '고밀도 테스트작', ?, 100, 100),
                   (?, 'Kakuyomu', '경량 대사작', ?, 100, 100)
            """,
            (
                test_wids[0],
                f"https://kakuyomu.jp/works/{dense_work}",
                test_wids[1],
                f"https://kakuyomu.jp/works/{light_work}",
            ),
        )
        conn.commit()
    finally:
        conn.close()

    try:
        with sdb.SessionLocal() as db:
            db.add_all([
                Translation(
                    url=dense_url,
                    pid="p1",
                    original="あ" * 60,
                    translated="가" * 80,
                    timestamp=1700000100,
                    folderName=None,
                    title="고밀도 1화",
                ),
                Translation(
                    url=dense_url,
                    pid="p2",
                    original="い" * 40,
                    translated="나" * 60,
                    timestamp=1700000101,
                    folderName=None,
                    title="고밀도 1화",
                ),
                Translation(
                    url=light_url,
                    pid="p1",
                    original="う" * 15,
                    translated="다" * 20,
                    timestamp=1700000200,
                    folderName=None,
                    title="대사 1화",
                ),
            ])
            db.commit()

        res = client.get("/api/unclassified_novels")
        assert res.status_code == 200
        data = res.json()
        assert data["total_unclassified_kr_chars"] >= 160
        assert data["total_unclassified_jp_chars"] >= 115

        by_wid = {n["work_id"]: n for n in data["novels"]}
        dense_n = by_wid[test_wids[0]]
        assert dense_n["total_paragraphs"] == 2
        assert dense_n["total_kr_chars"] == 140
        assert dense_n["total_jp_chars"] == 100
        assert dense_n["avg_kr_chars_per_para"] == 70.0
        assert dense_n["avg_jp_chars_per_para"] == 50.0
        assert dense_n["is_high_density"] is True
        assert dense_n["episodes"][0]["kr_chars"] == 140
        assert dense_n["episodes"][0]["is_high_density"] is True

        light_n = by_wid[test_wids[1]]
        assert light_n["total_kr_chars"] == 20
        assert light_n["total_jp_chars"] == 15
        assert light_n["avg_jp_chars_per_para"] == 15.0
        assert light_n["is_high_density"] is False
    finally:
        with sdb.SessionLocal() as db:
            db.query(Translation).filter(Translation.url.in_(test_urls)).delete(synchronize_session=False)
            db.commit()
        conn = sdb.get_sqlite_conn()
        try:
            conn.cursor().execute("DELETE FROM novel_works WHERE work_id IN (?, ?)", tuple(test_wids))
            conn.commit()
        finally:
            conn.close()
