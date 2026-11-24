import time
from fastapi import FastAPI
from fastapi.testclient import TestClient

import server.database as sdb
from server.models import AppliedUrl, CleanupQueuedItem, Translation
from server.routers import data_crud, translation as translation_router


def _build_client() -> TestClient:
    app = FastAPI()
    app.include_router(data_crud.router)
    app.include_router(translation_router.router)
    return TestClient(app)


def test_admin_tree_summary_episode_items_and_find_replace_count():
    now = int(time.time())
    with sdb.SessionLocal() as db:
        db.query(CleanupQueuedItem).filter(CleanupQueuedItem.translation_id >= 0).delete()
        db.query(AppliedUrl).filter(AppliedUrl.url.isnot(None)).delete()
        db.query(Translation).filter(Translation.id >= 0).delete()

        t1 = Translation(
            url="https://ncode.syosetu.com/n9999zz/1/",
            pid="p1",
            original="｜【過剰回復】《エクセシブ・ヒール》を発動した。",
            translated="｜【과잉 회복】《엑세시브 힐》을 발동했다.",
            timestamp=now,
            updated_at=now,
            folderName="초회복 테스트",
            title="1화. 각성",
            toc_sort_order=1,
        )
        t2 = Translation(
            url="https://ncode.syosetu.com/n9999zz/1/",
            pid="p2",
            original="敵の攻撃を防いだ。",
            translated="적의 공격을 막아냈다. 과잉 회복은 강력했다.",
            timestamp=now,
            updated_at=now,
            folderName="초회복 테스트",
            title="1화. 각성",
            toc_sort_order=1,
        )
        t3 = Translation(
            url="https://ncode.syosetu.com/n9999zz/2/",
            pid="p1",
            original="次の章へ進む。",
            translated="다음 장으로 나아간다.",
            timestamp=now,
            updated_at=now,
            folderName="초회복 테스트",
            title="2화. 전진",
            toc_sort_order=2,
        )
        t_unclassified = Translation(
            url="https://ncode.syosetu.com/n0000aa/1/",
            pid="p1",
            original="未分類テキスト",
            translated="미분류 텍스트",
            timestamp=now,
            updated_at=now,
            folderName="",
            title="미분류",
        )
        db.add_all([t1, t2, t3, t_unclassified])
        db.flush()
        db.add(CleanupQueuedItem(translation_id=t2.id, queued_at=now))
        db.add(AppliedUrl(url="https://ncode.syosetu.com/n9999zz/1"))
        db.commit()

    client = _build_client()

    # 1. 경량 트리 요약 (/api/admin/tree_summary)
    res = client.get("/api/admin/tree_summary")
    assert res.status_code == 200
    data = res.json()
    assert data["search_active"] is False
    assert "초회복 테스트" in data["folders"]
    eps = data["folders"]["초회복 테스트"]
    assert len(eps) == 2
    assert eps[0]["url"] == "https://ncode.syosetu.com/n9999zz/1/"
    assert eps[0]["item_count"] == 2
    assert eps[0]["items"] is None  # 본문 미포함 지연 로딩 보장
    assert eps[1]["url"] == "https://ncode.syosetu.com/n9999zz/2/"
    assert eps[1]["item_count"] == 1
    assert data["stats"]["total_books"] == 1
    assert data["stats"]["total_episodes"] == 2
    assert data["stats"]["total_count"] == 3
    assert data["stats"]["total_length"] > 0
    assert "https://ncode.syosetu.com/n9999zz/1" in data["_applied_urls"]

    # 2. 서버측 검색 (/api/admin/tree_summary?search=...) — 3글자 FTS5 & 2글자 LIKE 모두 지원
    s_fts = client.get("/api/admin/tree_summary", params={"search": "엑세시브"})
    assert s_fts.status_code == 200
    s_fts_data = s_fts.json()
    assert s_fts_data["search_active"] is True
    assert len(s_fts_data["folders"]["초회복 테스트"]) == 1
    assert s_fts_data["folders"]["초회복 테스트"][0]["item_count"] == 1

    s_short = client.get("/api/admin/tree_summary", params={"search": "장으"})
    assert s_short.status_code == 200
    assert len(s_short.json()["folders"]["초회복 테스트"]) == 1
    assert s_short.json()["folders"]["초회복 테스트"][0]["url"] == "https://ncode.syosetu.com/n9999zz/2/"

    # 3. 단일 회차 온디맨드 조회 (/api/admin/episode_items)
    ep_res = client.get(
        "/api/admin/episode_items",
        params={"url": "https://ncode.syosetu.com/n9999zz/1/", "folder": "초회복 테스트"},
    )
    assert ep_res.status_code == 200
    ep_items = ep_res.json()["items"]
    assert len(ep_items) == 2
    by_pid = {it["pid"]: it for it in ep_items}
    assert by_pid["p1"]["is_queued_for_cleanup"] is False
    assert by_pid["p2"]["is_queued_for_cleanup"] is True

    # 4. 전역 찾아바꾸기 서버측 건수 집계 (/translations/find_replace_count)
    cnt_res = client.post(
        "/translations/find_replace_count",
        json={
            "find_text": "과잉 회복",
            "folder_scope": "초회복 테스트",
            "use_regex": False,
            "case_sensitive": False,
        },
    )
    assert cnt_res.status_code == 200
    assert cnt_res.json()["count"] == 2
    assert cnt_res.json()["row_count"] == 2
