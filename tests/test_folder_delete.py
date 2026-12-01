from __future__ import annotations

import os
import time
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from server.backup_utils import get_legitimate_deletions_since
from server.database import get_sqlite_conn
from server.routers import books as books_router
from server.routers.unclassified import ensure_novel_works_table
from server.server import app
from server.services.reviewed_service import ReviewedRegistryService
from server.settings import settings

TEST_TAG_NAME = "__folder_delete_test_tag__"


def _cleanup_test_rows(
    folders: list[str],
    urls: list[str],
    work_ids: list[str],
) -> None:
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        if urls:
            u_ph = ", ".join(["?"] * len(urls))
            cur.execute(
                f"DELETE FROM cleanup_queued_items WHERE translation_id IN (SELECT id FROM translations WHERE url IN ({u_ph}))",
                tuple(urls),
            )
            cur.execute(
                f"DELETE FROM ai_review_queue WHERE translation_id IN (SELECT id FROM translations WHERE url IN ({u_ph}))",
                tuple(urls),
            )
            cur.execute(
                f"DELETE FROM abnormal_whitelist WHERE translation_id IN (SELECT id FROM translations WHERE url IN ({u_ph}))",
                tuple(urls),
            )
            cur.execute(f"DELETE FROM translations WHERE url IN ({u_ph})", tuple(urls))
            cur.execute(f"DELETE FROM sentence_highlights WHERE url IN ({u_ph})", tuple(urls))
            cur.execute(f"DELETE FROM novel_illustrations WHERE chapter_url IN ({u_ph})", tuple(urls))

        if folders:
            f_ph = ", ".join(["?"] * len(folders))
            cur.execute(f"DELETE FROM translations WHERE folderName IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM book_activity WHERE folderName IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM pinned_books WHERE folderName IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM book_tags WHERE book_folderName IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM manual_translation_novels WHERE folderName IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM novel_separator_settings WHERE novel_title IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM sentence_highlights WHERE book_name IN ({f_ph})", tuple(folders))
            cur.execute(f"DELETE FROM novel_illustrations WHERE book_name IN ({f_ph})", tuple(folders))
            cur.execute(
                f"DELETE FROM deleted_records WHERE entity_type = 'novel' AND entity_id IN ({f_ph})",
                tuple(folders),
            )

        if work_ids:
            w_ph = ", ".join(["?"] * len(work_ids))
            cur.execute(f"DELETE FROM novel_works WHERE work_id IN ({w_ph})", tuple(work_ids))

        cur.execute("DELETE FROM tags WHERE name = ?", (TEST_TAG_NAME,))
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def folder_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ensure_novel_works_table()

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "data_dir", str(data_dir))

    temp_registry = ReviewedRegistryService(str(tmp_path / "reviewed_registry.json"))
    monkeypatch.setattr(books_router, "reviewed_service", temp_registry)

    tracked_folders: list[str] = []
    tracked_urls: list[str] = []
    tracked_works: list[str] = []

    def track(
        folders: list[str] | None = None,
        urls: list[str] | None = None,
        works: list[str] | None = None,
    ) -> None:
        if folders:
            tracked_folders.extend(folders)
        if urls:
            tracked_urls.extend(urls)
        if works:
            tracked_works.extend(works)

    client = TestClient(app)
    yield client, data_dir, temp_registry, track

    _cleanup_test_rows(
        list(dict.fromkeys(tracked_folders)),
        list(dict.fromkeys(tracked_urls)),
        list(dict.fromkeys(tracked_works)),
    )


def _insert_tag_for_book(cur, folder_name: str) -> None:
    cur.execute("INSERT OR IGNORE INTO tags (name) VALUES (?)", (TEST_TAG_NAME,))
    cur.execute("SELECT id FROM tags WHERE name = ?", (TEST_TAG_NAME,))
    tag_id = cur.fetchone()[0]
    cur.execute(
        "INSERT OR IGNORE INTO book_tags (book_folderName, tag_id) VALUES (?, ?)",
        (folder_name, tag_id),
    )


def test_delete_empty_folder_cleans_metadata_and_records_tombstone(folder_test_env):
    client, _data_dir, _registry, track = folder_test_env
    empty_book = "__fd_empty_book__"
    other_book = "__fd_other_keep__"
    other_url = "https://ncode.syosetu.com/n9001fd/1/"
    track(folders=[empty_book, other_book], urls=[other_url])

    now = int(time.time())
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (empty_book,))
        cur.execute("INSERT INTO pinned_books (folderName) VALUES (?)", (empty_book,))
        _insert_tag_for_book(cur, empty_book)
        cur.execute(
            "INSERT INTO manual_translation_novels (folderName, source_url, created_at, is_completed) VALUES (?, ?, ?, 0)",
            (empty_book, "https://ncode.syosetu.com/n9000fd/", now),
        )
        cur.execute(
            "INSERT INTO novel_separator_settings (novel_title, separators, use_defaults, updated_at) VALUES (?, '[]', 1, ?)",
            (empty_book, now),
        )
        cur.execute(
            """
            INSERT INTO sentence_highlights (book_name, chapter_title, url, pid, original, translated, created_at, is_resolved)
            VALUES (?, '1화', 'https://ncode.syosetu.com/n9000fd/1/', 'p1', '원문', '번역', ?, 0)
            """,
            (empty_book, now),
        )

        # Preserve another book
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (other_book,))
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '他作品', '타작품', ?, ?, ?, '1화')
            """,
            (other_url, now, now, other_book),
        )
        conn.commit()
    finally:
        conn.close()

    res = client.delete(f"/api/folders/{quote(empty_book, safe='')}")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["mode"] == "empty_only"
    assert body["deleted_translations"] == 0

    folders_res = client.get("/folders?include_hidden=true")
    assert folders_res.status_code == 200
    folder_names = {f["name"] for f in folders_res.json()}
    assert empty_book not in folder_names
    assert other_book in folder_names

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        for sql in (
            "SELECT COUNT(*) FROM book_activity WHERE folderName = ?",
            "SELECT COUNT(*) FROM pinned_books WHERE folderName = ?",
            "SELECT COUNT(*) FROM book_tags WHERE book_folderName = ?",
            "SELECT COUNT(*) FROM manual_translation_novels WHERE folderName = ?",
            "SELECT COUNT(*) FROM novel_separator_settings WHERE novel_title = ?",
            "SELECT COUNT(*) FROM sentence_highlights WHERE book_name = ?",
        ):
            cur.execute(sql, (empty_book,))
            assert cur.fetchone()[0] == 0

        cur.execute(
            "SELECT entity_type, entity_id FROM deleted_records WHERE entity_type = 'novel' AND entity_id = ?",
            (empty_book,),
        )
        assert cur.fetchone() == ("novel", empty_book)

        cur.execute("SELECT COUNT(*) FROM translations WHERE folderName = ?", (other_book,))
        assert cur.fetchone()[0] == 1
    finally:
        conn.close()


def test_delete_folder_emptied_after_move_preserves_moved_translations(folder_test_env):
    client, _data_dir, _registry, track = folder_test_env
    src_book = "風間君の嘘は彼女達にはバレバレです　～入れ替わりは元に戻ってからがラブコメです！～"
    dst_book = "__fd_move_target__"
    ep_url = "https://kakuyomu.jp/works/999000111/episodes/1"
    track(folders=[src_book, dst_book], urls=[ep_url])

    now = int(time.time())
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (src_book,))
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (dst_book,))
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '原文1', '번역1', ?, ?, ?, '제1화')
            """,
            (ep_url, now, now, src_book),
        )
        tid = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    move_res = client.put("/translations/move", json={"ids": [tid], "folder_name": dst_book})
    assert move_res.status_code == 200

    # Empty folder remains in /folders because of book_activity until deleted
    before_names = {f["name"] for f in client.get("/folders").json()}
    assert src_book in before_names

    del_res = client.delete(f"/api/folders/{quote(src_book, safe='')}")
    assert del_res.status_code == 200
    assert del_res.json()["mode"] == "empty_only"

    after_names = {f["name"] for f in client.get("/folders").json()}
    assert src_book not in after_names
    assert dst_book in after_names

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT folderName FROM translations WHERE id = ?", (tid,))
        assert cur.fetchone()[0] == dst_book
    finally:
        conn.close()


def test_delete_non_empty_folder_requires_explicit_mode(folder_test_env):
    client, _data_dir, _registry, track = folder_test_env
    book = "__fd_nonempty_guard__"
    ep_url = "https://ncode.syosetu.com/n9002fd/1/"
    track(folders=[book], urls=[ep_url])

    now = int(time.time())
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (book,))
        cur.execute("INSERT INTO pinned_books (folderName) VALUES (?)", (book,))
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '原文', '번역', ?, ?, ?, '1화')
            """,
            (ep_url, now, now, book),
        )
        conn.commit()
    finally:
        conn.close()

    res = client.delete(f"/api/folders/{quote(book, safe='')}")
    assert res.status_code == 409

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM translations WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT COUNT(*) FROM book_activity WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT COUNT(*) FROM pinned_books WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 1
    finally:
        conn.close()


@pytest.mark.parametrize(
    "query_suffix",
    ["?mode=delete_all", "?delete_translations=true"],
)
def test_delete_folder_delete_all_cascades_children_illustrations_and_ledger(
    folder_test_env, query_suffix: str
):
    client, data_dir, _registry, track = folder_test_env
    book = f"__fd_delete_all_{'flag' if 'delete_translations' in query_suffix else 'mode'}__"
    ep_url = f"https://ncode.syosetu.com/n9003fd/{'2' if 'delete_translations' in query_suffix else '1'}/"
    work_id = f"ncode:{'n9003fd_flag' if 'delete_translations' in query_suffix else 'n9003fd_mode'}"
    track(folders=[book], urls=[ep_url], works=[work_id])

    rel_path = f"test_slug/{book}.png"
    illu_dir = data_dir / "illustrations" / "test_slug"
    illu_dir.mkdir(parents=True, exist_ok=True)
    illu_file = illu_dir / f"{book}.png"
    illu_file.write_bytes(b"fake-png-bytes")

    now = int(time.time())
    start_ts = time.time() - 1.0
    before_deletions = get_legitimate_deletions_since(start_ts)

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (book,))
        cur.execute("INSERT INTO pinned_books (folderName) VALUES (?)", (book,))
        _insert_tag_for_book(cur, book)
        cur.execute(
            "INSERT INTO manual_translation_novels (folderName, source_url, created_at, is_completed) VALUES (?, ?, ?, 0)",
            (book, ep_url, now),
        )
        cur.execute(
            "INSERT INTO novel_separator_settings (novel_title, separators, use_defaults, updated_at) VALUES (?, '[]', 1, ?)",
            (book, now),
        )
        cur.execute(
            """
            INSERT INTO sentence_highlights (book_name, chapter_title, url, pid, original, translated, created_at, is_resolved)
            VALUES (?, '1화', ?, 'p1', '원문', '번역', ?, 0)
            """,
            (book, ep_url, now),
        )
        cur.execute(
            """
            INSERT INTO novel_illustrations
                (book_name, chapter_url, chapter_title, after_pid, sort_order, caption, file_rel_path, mime_type, width, height, file_size, created_at, updated_at)
            VALUES (?, ?, '1화', 'p1', 0, '', ?, 'image/png', 10, 10, 14, ?, ?)
            """,
            (book, ep_url, rel_path, now, now),
        )
        cur.execute(
            """
            INSERT INTO novel_works (work_id, platform, novel_title, work_url, matched_folder, custom_folder_name, created_at, updated_at)
            VALUES (?, 'ncode', ?, ?, ?, ?, ?, ?)
            """,
            (work_id, book, ep_url, book, book, now, now),
        )
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '原文1', '번역1', ?, ?, ?, '1화')
            """,
            (ep_url, now, now, book),
        )
        tid1 = cur.lastrowid
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p2', '原文2', '번역2', ?, ?, ?, '1화')
            """,
            (ep_url, now, now, book),
        )
        tid2 = cur.lastrowid

        cur.execute("INSERT INTO cleanup_queued_items (translation_id, queued_at) VALUES (?, ?)", (tid1, now))
        cur.execute(
            """
            INSERT INTO ai_review_queue (translation_id, original_text, old_translated_text, ai_translated_text, status, model_used, created_at, updated_at)
            VALUES (?, '原文1', '번역1', '수정1', 'pending_review', 'test', ?, ?)
            """,
            (tid1, now, now),
        )
        cur.execute(
            "INSERT INTO abnormal_whitelist (translation_id, url, pid, created_at) VALUES (?, ?, 'p2', ?)",
            (tid2, ep_url, now),
        )
        conn.commit()
    finally:
        conn.close()

    res = client.delete(f"/api/folders/{quote(book, safe='')}{query_suffix}")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["mode"] == "delete_all"
    assert body["deleted_translations"] == 2
    assert body["deleted_illustrations"] == 1
    assert not illu_file.exists()

    after_deletions = get_legitimate_deletions_since(start_ts)
    assert after_deletions >= before_deletions + 2

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM translations WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM cleanup_queued_items WHERE translation_id IN (?, ?)", (tid1, tid2))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM ai_review_queue WHERE translation_id IN (?, ?)", (tid1, tid2))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM abnormal_whitelist WHERE translation_id IN (?, ?)", (tid1, tid2))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM novel_illustrations WHERE book_name = ?", (book,))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT matched_folder, custom_folder_name FROM novel_works WHERE work_id = ?", (work_id,))
        assert cur.fetchone() == (None, None)
        cur.execute(
            "SELECT entity_type, entity_id FROM deleted_records WHERE entity_type = 'novel' AND entity_id = ?",
            (book,),
        )
        assert cur.fetchone() == ("novel", book)
    finally:
        conn.close()


def test_delete_folder_unclassify_moves_translations_to_null_and_preserves_illustrations(folder_test_env):
    client, data_dir, _registry, track = folder_test_env
    book = "__fd_unclassify_book__"
    ep_url = "https://ncode.syosetu.com/n9004fd/1/"
    track(folders=[book], urls=[ep_url])

    rel_path = f"test_slug/{book}.png"
    illu_dir = data_dir / "illustrations" / "test_slug"
    illu_dir.mkdir(parents=True, exist_ok=True)
    illu_file = illu_dir / f"{book}.png"
    illu_file.write_bytes(b"keep-png-bytes")

    old_ts = 1700000000
    now = int(time.time())
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (book,))
        cur.execute("INSERT INTO pinned_books (folderName) VALUES (?)", (book,))
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '原文', '번역', ?, ?, ?, '1화')
            """,
            (ep_url, old_ts, old_ts, book),
        )
        tid = cur.lastrowid
        cur.execute(
            """
            INSERT INTO novel_illustrations
                (book_name, chapter_url, chapter_title, after_pid, sort_order, caption, file_rel_path, mime_type, width, height, file_size, created_at, updated_at)
            VALUES (?, ?, '1화', 'p1', 0, '', ?, 'image/png', 10, 10, 14, ?, ?)
            """,
            (book, ep_url, rel_path, old_ts, old_ts),
        )
        conn.commit()
    finally:
        conn.close()

    res = client.delete(f"/api/folders/{quote(book, safe='')}?mode=unclassify")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["mode"] == "unclassify"
    assert body["unclassified_translations"] == 1
    assert body["deleted_translations"] == 0
    assert body["deleted_illustrations"] == 0
    assert illu_file.exists()

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT folderName, updated_at, timestamp FROM translations WHERE id = ?", (tid,))
        row = cur.fetchone()
        assert row[0] is None
        assert row[1] >= now - 5
        assert row[2] == old_ts

        cur.execute("SELECT COUNT(*) FROM book_activity WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT COUNT(*) FROM pinned_books WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 0
        cur.execute("SELECT book_name FROM novel_illustrations WHERE chapter_url = ?", (ep_url,))
        assert cur.fetchone()[0] == "미분류"
    finally:
        conn.close()


def test_delete_folder_blocked_when_book_or_chapter_reviewed(folder_test_env):
    client, _data_dir, registry, track = folder_test_env
    book = "__fd_reviewed_book__"
    ep_url = "https://ncode.syosetu.com/n9005fd/1/"
    track(folders=[book], urls=[ep_url])

    now = int(time.time())
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (book,))
        cur.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title)
            VALUES (?, 'p1', '原文', '번역', ?, ?, ?, '1화')
            """,
            (ep_url, now, now, book),
        )
        conn.commit()
    finally:
        conn.close()

    # (a) Whole book locked
    registry.set_book_reviewed(book, True, [ep_url])
    res_book = client.delete(f"/api/folders/{quote(book, safe='')}?mode=delete_all")
    assert res_book.status_code == 403

    # (b) Book unlocked, single chapter locked
    registry.set_book_reviewed(book, False, [ep_url])
    registry.set_chapter_reviewed(ep_url, True)
    res_ep = client.delete(f"/api/folders/{quote(book, safe='')}?mode=delete_all")
    assert res_ep.status_code == 403

    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM translations WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT COUNT(*) FROM book_activity WHERE folderName = ?", (book,))
        assert cur.fetchone()[0] == 1
    finally:
        conn.close()


def test_delete_folder_edge_cases_and_slash_name(folder_test_env):
    client, _data_dir, _registry, track = folder_test_env
    slash_book = "장르A/작품B"
    track(folders=[slash_book])

    # 404 on missing folder
    res_missing = client.delete(f"/api/folders/{quote('__nonexistent_fd__', safe='')}")
    assert res_missing.status_code == 404

    # 400 on special or blank names and invalid mode
    assert client.delete(f"/api/folders/{quote('미분류', safe='')}").status_code == 400
    assert client.delete("/api/folders/%20%20").status_code == 400
    assert client.delete(f"/api/folders/{quote('anything', safe='')}?mode=bad_mode").status_code == 400

    # Slash-containing folder name encoded as %2F
    conn = get_sqlite_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, 1)", (slash_book,))
        conn.commit()
    finally:
        conn.close()

    res_slash = client.delete(f"/api/folders/{quote(slash_book, safe='')}")
    assert res_slash.status_code == 200
    assert res_slash.json()["folder_name"] == slash_book

    folder_names = {f["name"] for f in client.get("/folders").json()}
    assert slash_book not in folder_names
