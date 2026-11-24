import json
import time
from fastapi import Request
from sqlalchemy import text

import server.database as sdb
from server.models import (
    CleanupNotification,
    CleanupQueuedItem,
    DeletedRecord,
    SpecialBatchQueue,
    Translation,
    TranslationTrash,
)
from server.novel_queue import default_notify
from server.notifications import get_recent_notifications
from server.quota import get_quota_summary, invalidate_quota_cache
from server.routers.data_crud import DeleteRequest, delete_translations
from server.routers.special_batch import BatchApproveRequest, batch_approve_staged
from server.routers.sync import push_changes_to_pc
from server.routers.translation import (
    ExcludeRequest,
    _build_translate_response,
    exclude_translations,
)
from server.services.book_service import get_all_folders
from server.services.cleanup_trash_service import (
    CleanupDeleteRequest,
    delete_cleanup_queue_items,
    get_cleanup_review_targets_data,
)
from server.services.separator_service import apply_separators_retroactively
from server.services.translation_recovery import handle_verbatim_cleanup_items
from server.services.translator_realtime_decisions import run_realtime_precheck


_TEST_FOLDERS = ["부분삭제작품", "구분선작품", "동기화작품", "배치작품", "휴지통작품", "동명회차작품"]
_TEST_URLS = [
    "https://kakuyomu.jp/works/100/episodes/1",
    "https://ncode.syosetu.com/n8881sep/1/",
    "https://ncode.syosetu.com/n8881sep/2/",
    "https://kakuyomu.jp/works/200/episodes/1",
    "https://kakuyomu.jp/works/300/episodes/1",
    "https://kakuyomu.jp/works/400/episodes/1",
    "https://kakuyomu.jp/works/500/episodes/1",
    "https://kakuyomu.jp/works/500/episodes/2",
]


def _clear_tables(db):
    try:
        target_tids = [
            r[0]
            for r in db.query(Translation.id).filter(
                (Translation.folderName.in_(_TEST_FOLDERS)) | (Translation.url.in_(_TEST_URLS))
            ).all()
        ]
        if target_tids:
            db.query(CleanupQueuedItem).filter(
                CleanupQueuedItem.translation_id.in_(target_tids)
            ).delete(synchronize_session=False)
        db.query(Translation).filter(
            (Translation.folderName.in_(_TEST_FOLDERS)) | (Translation.url.in_(_TEST_URLS))
        ).delete(synchronize_session=False)
        db.query(DeletedRecord).filter(
            (DeletedRecord.entity_id.in_(_TEST_URLS)) | (DeletedRecord.parent_scope.in_(_TEST_FOLDERS))
        ).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(
            (TranslationTrash.url.in_(_TEST_URLS)) | (TranslationTrash.folderName.in_(_TEST_FOLDERS))
        ).delete(synchronize_session=False)
        db.query(CleanupNotification).filter(CleanupNotification.url.in_(_TEST_URLS)).delete(synchronize_session=False)
        db.query(SpecialBatchQueue).filter(SpecialBatchQueue.folder_name.in_(_TEST_FOLDERS)).delete(synchronize_session=False)
        if db.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='reading_logs'")).fetchone():
            db.execute(text("DELETE FROM reading_logs WHERE book_title = '동기화작품'"))
        db.commit()
    except Exception:
        db.rollback()
        raise
    invalidate_quota_cache()


def _cleanup_all():
    cleanup_db = sdb.SessionLocal()
    try:
        _clear_tables(cleanup_db)
    finally:
        cleanup_db.close()


def test_a1_partial_delete_does_not_emit_chapter_tombstone():
    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        url = "https://kakuyomu.jp/works/100/episodes/1"
        t1 = Translation(url=url, pid="p1", original="원문1", translated="번역1", timestamp=1000, updated_at=1000, folderName="부분삭제작품", title="1화")
        t2 = Translation(url=url, pid="p2", original="원문2", translated="번역2", timestamp=1000, updated_at=1000, folderName="부분삭제작품", title="1화")
        db.add_all([t1, t2])
        db.commit()
        id1, id2 = t1.id, t2.id
    finally:
        db.close()

    try:
        # 1건만 부분 삭제 -> tombstone은 발행되지 않고 남은 t2의 updated_at이 갱신되어야 함
        delete_translations(DeleteRequest(ids=[id1]))

        db = sdb.SessionLocal()
        try:
            tomb = db.query(DeletedRecord).filter(DeletedRecord.entity_id == url).first()
            assert tomb is None
            remain = db.query(Translation).filter(Translation.id == id2).first()
            assert remain is not None
            assert remain.timestamp == 1000
            assert remain.updated_at > 1000
        finally:
            db.close()

        # 나머지 마지막 1건 삭제 -> 이제서야 chapter tombstone 발행
        delete_translations(DeleteRequest(ids=[id2]))
        db = sdb.SessionLocal()
        try:
            tomb = db.query(DeletedRecord).filter(DeletedRecord.entity_type == "chapter", DeletedRecord.entity_id == url).first()
            assert tomb is not None
            assert tomb.parent_scope == "부분삭제작품"
        finally:
            db.close()
    finally:
        _cleanup_all()


def test_a1_exclude_and_separator_touch_updated_at():
    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        url = "https://ncode.syosetu.com/n8881sep/1/"
        url2 = "https://ncode.syosetu.com/n8881sep/2/"
        rows = [
            Translation(url=url, pid="p1", original="본문1", translated="본문번역1", timestamp=1000, updated_at=1000, folderName="구분선작품", title="1화"),
            Translation(url=url, pid="p2", original="あとがき", translated="후기", timestamp=1000, updated_at=1000, folderName="구분선작품", title="1화"),
            Translation(url=url, pid="p3", original="후기내용", translated="후기번역", timestamp=1000, updated_at=1000, folderName="구분선작품", title="1화"),
            Translation(url=url2, pid="p1", original="본문2", translated="본문번역2", timestamp=1000, updated_at=1000, folderName="구분선작품", title="2화"),
            Translation(url=url2, pid="p2", original="잡문단", translated="잡문단번역", timestamp=1000, updated_at=1000, folderName="구분선작품", title="2화"),
        ]
        db.add_all(rows)
        db.commit()
        url2_p2_id = rows[4].id

        res_sep = apply_separators_retroactively(db, "구분선작품", ["あとがき"])
        assert res_sep["excluded_count"] == 2
        db.commit()

        # 1화 p1의 updated_at이 갱신되었는지 확인
        p1_row = db.query(Translation).filter(Translation.url == url, Translation.pid == "p1").first()
        assert p1_row.updated_at > 1000

        # 2화 p2 exclude_translations 호출 시 2화 p1 updated_at 갱신 검증
        u2_p1 = db.query(Translation).filter(Translation.url == url2, Translation.pid == "p1").first()
        u2_p1.updated_at = 1000
        db.commit()
        exclude_translations(ExcludeRequest(ids=[url2_p2_id]), db=db)
        db.refresh(u2_p1)
        assert u2_p1.updated_at > 1000
    finally:
        try:
            _clear_tables(db)
        finally:
            db.close()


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


def test_a2_push_preserves_timestamp_and_dedupes_reading_logs():
    import asyncio

    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        t = Translation(
            url="https://kakuyomu.jp/works/200/episodes/1",
            pid="p1",
            original="テスト",
            translated="원래번역",
            timestamp=123456,
            updated_at=123456,
            folderName="동기화작품",
            title="1화",
        )
        db.add(t)
        db.commit()
        tid = t.id
    finally:
        db.close()

    payload = {
        "push_timestamp": int(time.time()),
        "modified_translations": [
            {
                "id": tid,
                "url": "https://kakuyomu.jp/works/200/episodes/1",
                "pid": "p1",
                "translated": "모바일수정",
                "timestamp": 9999999,
            }
        ],
        "reading_logs": [
            {"date": "2026-11-24", "read_seconds": 120, "pages_count": 5, "book_title": "동기화작품"},
            {"date": "2026-11-24", "read_seconds": 300, "pages_count": 12, "book_title": "동기화작품"},
        ],
    }

    db = sdb.SessionLocal()
    try:
        res1 = asyncio.run(push_changes_to_pc(_make_push_request(payload), db=db))
        assert res1["updated_translations"] == 1
        res2 = asyncio.run(push_changes_to_pc(_make_push_request(payload), db=db))
        assert res2["updated_translations"] == 1
    finally:
        db.close()

    db = sdb.SessionLocal()
    try:
        updated = db.query(Translation).filter(Translation.id == tid).first()
        assert updated.translated == "모바일수정"
        assert updated.timestamp == 123456
        assert updated.updated_at > 123456

        logs = db.execute(
            text("SELECT read_seconds, pages_count FROM reading_logs WHERE date = '2026-11-24' AND book_title = '동기화작품'")
        ).fetchall()
        assert len(logs) == 1
        assert logs[0][0] == 300
        assert logs[0][1] == 12
    finally:
        try:
            _clear_tables(db)
        finally:
            db.close()


def test_a2_special_batch_preserves_timestamp_and_updates_updated_at():
    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        url = "https://kakuyomu.jp/works/300/episodes/1"
        t = Translation(
            url=url,
            pid="p1",
            original="原文",
            translated="초기번역",
            timestamp=5000,
            updated_at=5000,
            folderName="배치작품",
            title="1화",
        )
        sb = SpecialBatchQueue(
            batch_id="b1",
            url=url,
            folder_name="배치작품",
            chapter_title="1화",
            chapter_index=1,
            pid="p1",
            original_text="原文",
            translated_text="개선번역",
            status="staged",
            created_at=6000,
        )
        db.add_all([t, sb])
        db.commit()

        batch_approve_staged(BatchApproveRequest(batch_id="b1"), db=db)
        db.refresh(t)
        assert t.translated == "개선번역"
        assert t.timestamp == 5000
        assert t.updated_at > 5000
    finally:
        try:
            _clear_tables(db)
        finally:
            db.close()


def test_a3_trash_seconds_and_legitimate_deletion():
    from server.backup_utils import get_legitimate_deletions_since

    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        since_ts = time.time() - 1
        url = "https://kakuyomu.jp/works/400/episodes/1"
        t1 = Translation(url=url, pid="p1", original="バカ", translated="バカ", timestamp=1000, folderName="휴지통작품", title="1화")
        t2 = Translation(url=url, pid="p2", original="正常", translated="정상", timestamp=1000, folderName="휴지통작품", title="1화")
        db.add_all([t1, t2])
        db.commit()

        handle_verbatim_cleanup_items(db, url, [{"id": "p1", "original": "バカ", "translated": "バカ"}], "휴지통작품", "1화")
        trash_row = db.query(TranslationTrash).filter(TranslationTrash.url == url).first()
        assert trash_row is not None
        assert trash_row.deleted_at < 10_000_000_000  # 초 단위 확인

        review = get_cleanup_review_targets_data(url, None, db)
        assert review["has_targets"] is True
        assert len(review["targets"]) == 1

        # 큐 수동 정리도 정당 삭제 기록 + 초 단위 + 잔여 문단 updated_at 터치
        delete_cleanup_queue_items(CleanupDeleteRequest(ids=[t2.id]), db=db)
        assert get_legitimate_deletions_since(since_ts) >= 2
    finally:
        try:
            _clear_tables(db)
        finally:
            db.close()


def test_a4_and_p1_contracts_and_quota():
    # 1. default_notify 무예외 동작
    default_notify("테스트 제목", "테스트 메시지", "queue_list_done")
    recent = get_recent_notifications(5)
    assert any(n["title"] == "테스트 제목" for n in recent)

    # 2. _build_translate_response recommended_turbo_delay_ms 반환
    resp = _build_translate_response([{"id": "p1", "original": "a", "translated": "b"}])
    assert isinstance(resp.get("recommended_turbo_delay_ms"), int)
    assert resp["recommended_turbo_delay_ms"] >= 0

    # 3. translator_realtime_decisions tpm_current 키 인식
    db = sdb.SessionLocal()
    try:
        import server.services.translator_realtime_decisions as trd
        orig_quota_fn = trd.get_decision_quota_summary
        trd.get_decision_quota_summary = lambda: {"remaining_rpd": 100, "tpm_current": 999999}
        try:
            pre = run_realtime_precheck(
                db,
                url="https://kakuyomu.jp/works/1/episodes/1",
                novel_title="작품",
                episode_title="1화",
                paragraphs=[{"pid": "p1", "text": "あ"}],
            )
            assert pre["skipped_precheck"] is True
        finally:
            trd.get_decision_quota_summary = orig_quota_fn
    finally:
        db.close()

    # 4. book_service 동명 소제목(예: 幕間) 2개 URL 정확 카운트 + P-1 인덱스/쿼터
    db = sdb.SessionLocal()
    try:
        _clear_tables(db)
        now_ts = int(time.time())
        db.add_all([
            Translation(url="https://kakuyomu.jp/works/500/episodes/1", pid="p1", original="a", translated="가", timestamp=now_ts, folderName="동명회차작품", title="幕間"),
            Translation(url="https://kakuyomu.jp/works/500/episodes/2", pid="p1", original="b", translated="나", timestamp=now_ts, folderName="동명회차작품", title="幕間"),
        ])
        db.commit()
        folders = get_all_folders()
        target = next((f for f in folders if f["name"] == "동명회차작품"), None)
        assert target is not None
        assert target["chapter_count"] == 2

        invalidate_quota_cache()
        summary = get_quota_summary()
        assert summary["today_episodes_count"] >= 2
        assert summary["today_translations_count"] >= 2
    finally:
        try:
            _clear_tables(db)
        finally:
            db.close()
