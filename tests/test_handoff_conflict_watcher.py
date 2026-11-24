import asyncio
import json
import time
from fastapi import Request

import server.database as sdb
from server.models import BookActivity, Translation
from server.platforms import normalize_episode_key, normalize_overview_url
from server.remote_control import hub
from server.routers.books import BookActivityUpdate, update_book_activity
from server.routers.remote import HandoffRequest, get_reading_handoff, post_reading_handoff
from server.routers.sync import push_changes_to_pc
from server.services import update_watcher_service


def _make_push_request(payload_dict: dict) -> Request:
    raw = json.dumps(payload_dict, ensure_ascii=False).encode("utf-8")

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/sync/push",
        "headers": [(b"content-type", b"application/json")],
    }
    return Request(scope, receive)


def test_handoff_broadcast_and_open_on_pc():
    hub.last_handoff = None
    dummy_req = Request({"type": "http", "client": ("127.0.0.1", 12345), "headers": []})

    # 1. PC -> 모바일 핸드오프
    res = asyncio.run(
        post_reading_handoff(
            HandoffRequest(
                book_name="핸드오프 소설",
                chapter_url="https://kakuyomu.jp/works/1/episodes/10#L15",
                chapter_title="10화",
                pid="L15",
                device_name="PC Web",
                source="viewer",
                open_on_pc=False,
            ),
            _=None,
        )
    )
    assert res["ok"] is True
    assert res["handoff"]["chapter_url"] == "https://kakuyomu.jp/works/1/episodes/10"
    assert res["handoff"]["pid"] == "L15"

    fetched = asyncio.run(get_reading_handoff(_=None))
    assert fetched["handoff"]["book_name"] == "핸드오프 소설"

    # 2. 모바일 -> PC 브라우저 열기 (goto 명령 큐잉 확인)
    res2 = asyncio.run(
        post_reading_handoff(
            HandoffRequest(
                book_name="핸드오프 소설",
                chapter_url="https://kakuyomu.jp/works/1/episodes/11",
                chapter_title="11화",
                pid="p20",
                device_name="Mobile",
                source="mobile",
                open_on_pc=True,
            ),
            _=None,
        )
    )
    assert res2["ok"] is True
    recent = hub.recent_commands(1)
    assert recent and recent[0]["type"] == "goto"
    assert recent[0]["params"]["url"] == "https://kakuyomu.jp/works/1/episodes/11#p20"
    hub.last_handoff = None


def test_3way_diff_conflict_detection_and_force_overwrite():
    book_name = "충돌작품"
    url = "https://kakuyomu.jp/works/888/episodes/1"
    db = sdb.SessionLocal()
    try:
        db.query(Translation).filter(
            (Translation.folderName == book_name) | (Translation.url == url)
        ).delete(synchronize_session=False)
        t = Translation(
            url=url,
            pid="p1",
            original="原文",
            translated="PC에서먼저수정한텍스트",
            timestamp=1000,
            updated_at=2000,
            folderName=book_name,
            title="1화",
        )
        db.add(t)
        db.commit()
        tid = t.id
    finally:
        db.close()

    try:
        # 모바일이 알던 before_translated와 서버 현재값이 다르면 덮어쓰지 않고 충돌 반환
        conflict_payload = {
            "push_timestamp": int(time.time()),
            "modified_translations": [
                {
                    "id": tid,
                    "queue_id": 77,
                    "url": url,
                    "pid": "p1",
                    "before_translated": "옛날초기번역",
                    "translated": "모바일에서수정한텍스트",
                    "timestamp": int(time.time()),
                }
            ],
        }

        db = sdb.SessionLocal()
        try:
            res = asyncio.run(push_changes_to_pc(_make_push_request(conflict_payload), db=db))
            assert res["updated_translations"] == 0
            assert res["conflict_count"] == 1
            assert res["conflicts"][0]["queue_id"] == 77
            assert res["conflicts"][0]["server_text"] == "PC에서먼저수정한텍스트"
            assert res["conflicts"][0]["mobile_text"] == "모바일에서수정한텍스트"
        finally:
            db.close()

        # force_overwrite=True 로 재전송 시 정상 반영
        conflict_payload["modified_translations"][0]["force_overwrite"] = True
        db = sdb.SessionLocal()
        try:
            res2 = asyncio.run(push_changes_to_pc(_make_push_request(conflict_payload), db=db))
            assert res2["updated_translations"] == 1
            assert res2["conflict_count"] == 0
            row = db.query(Translation).filter(Translation.id == tid).first()
            assert row.translated == "모바일에서수정한텍스트"
        finally:
            db.close()
    finally:
        cleanup_db = sdb.SessionLocal()
        try:
            cleanup_db.query(Translation).filter(
                (Translation.folderName == book_name) | (Translation.url == url)
            ).delete(synchronize_session=False)
            cleanup_db.commit()
        finally:
            cleanup_db.close()


def test_platform_normalization_and_update_watcher(monkeypatch):
    # 5대+1 플랫폼 URL 정규화 검증
    assert normalize_overview_url("https://kakuyomu.jp/works/12345/episodes/99").overview_url == "https://kakuyomu.jp/works/12345"
    assert normalize_overview_url("https://ncode.syosetu.com/N1234AB/5/").overview_url == "https://ncode.syosetu.com/n1234ab"
    assert normalize_overview_url("https://novelup.plus/story/555/99").overview_url == "https://novelup.plus/story/555"
    assert normalize_overview_url("https://www.alphapolis.co.jp/novel/111/222/episode/333").overview_url == "https://www.alphapolis.co.jp/novel/111/222"
    ham = normalize_overview_url("https://syosetu.org/novel/98765/12.html")
    assert ham is not None and ham.site == "hameln" and ham.overview_url == "https://syosetu.org/novel/98765/"
    assert normalize_episode_key("http://kakuyomu.jp/works/1/episodes/2/#L1") == "https://kakuyomu.jp/works/1/episodes/2"

    book = "워처 테스트 작품"
    ep1_url = "https://kakuyomu.jp/works/900/episodes/1"
    db = sdb.SessionLocal()
    try:
        db.query(Translation).filter(
            (Translation.folderName == book) | (Translation.url == ep1_url)
        ).delete(synchronize_session=False)
        db.query(BookActivity).filter(BookActivity.folderName == book).delete(synchronize_session=False)
        db.add(
            Translation(
                url=ep1_url,
                pid="p1",
                original="1화",
                translated="1화 번역",
                timestamp=1000,
                folderName=book,
                title="1화",
            )
        )
        db.add(
            BookActivity(
                folderName=book,
                watch_updates=1,
                auto_enqueue=0,
                overview_url="https://kakuyomu.jp/works/900",
                new_episodes_count=0,
            )
        )
        db.commit()
    finally:
        db.close()

    try:
        # 목차 API 모킹 (1화는 번역됨, 2~3화 신간)
        monkeypatch.setattr(
            update_watcher_service,
            "fetch_episodes_for_work",
            lambda url: [
                {"title": "1화", "url": "https://kakuyomu.jp/works/900/episodes/1"},
                {"title": "2화", "url": "https://kakuyomu.jp/works/900/episodes/2"},
                {"title": "3화", "url": "https://kakuyomu.jp/works/900/episodes/3"},
            ],
        )

        result = update_watcher_service.check_book_updates(book, allow_auto_enqueue=False)
        assert result["checked"] is True
        assert result["remote_episode_count"] == 3
        assert result["new_episodes_count"] == 2

        # update_book_activity 호출 시 워처 컬럼이 덮어써져 날아가지 않는지 회귀 검증
        update_book_activity(book, BookActivityUpdate(notes="메모 수정"))
        db = sdb.SessionLocal()
        try:
            act = db.query(BookActivity).filter(BookActivity.folderName == book).first()
            assert act.notes == "메모 수정"
            assert act.watch_updates == 1
            assert act.new_episodes_count == 2
            assert act.overview_url == "https://kakuyomu.jp/works/900"
        finally:
            db.close()
    finally:
        cleanup_db = sdb.SessionLocal()
        try:
            cleanup_db.query(Translation).filter(
                (Translation.folderName == book) | (Translation.url == ep1_url)
            ).delete(synchronize_session=False)
            cleanup_db.query(BookActivity).filter(BookActivity.folderName == book).delete(synchronize_session=False)
            cleanup_db.commit()
        finally:
            cleanup_db.close()
