import gzip
import json
import os
import sqlite3
import tempfile
import time
from urllib.parse import quote

from fastapi.testclient import TestClient

from server.database import get_sqlite_conn
from server.server import app

client = TestClient(app)


def test_censored_novel_classification_books_api_and_folder_rename():
    """
    검열 소설 분류 API 및 서재/폴더명 변경 연동 검증:
    1. ManualTranslationNovel 등록 소설이 /api/books 에서 is_censored=True로 반환되는지 확인
    2. PUT /api/books/{folder_name}/censored 로 검열 지정 및 해제 정상 동작 확인
    3. 폴더명 변경 시 manual_translation_novels의 folderName도 함께 갱신되는지 확인
    """
    normal_book = "일반소설_테스트"
    censored_book = "검열소설_테스트"
    renamed_censored_book = "검열소설_변경됨"
    test_names = (normal_book, censored_book, renamed_censored_book)

    def _cleanup():
        c = get_sqlite_conn(as_dict=True)
        cur = c.cursor()
        for name in test_names:
            cur.execute("DELETE FROM translations WHERE folderName = ?", (name,))
            cur.execute("DELETE FROM book_activity WHERE folderName = ?", (name,))
            cur.execute("DELETE FROM manual_translation_novels WHERE folderName = ?", (name,))
        c.commit()
        c.close()

    _cleanup()
    try:
        conn = get_sqlite_conn(as_dict=True)
        cursor = conn.cursor()
        now_ts = int(time.time())

        cursor.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order)
            VALUES (?, 'p1', '원문A', '번역A', ?, ?, ?, '1화', 1)
            """,
            ("https://kakuyomu.jp/works/111/episodes/1", now_ts, now_ts, normal_book),
        )
        cursor.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order)
            VALUES (?, 'p1', '원문B', '', 0, ?, ?, '1화', 1)
            """,
            ("https://novel18.syosetu.com/n9999zz/1/", now_ts, censored_book),
        )
        conn.commit()
        conn.close()

        # 1. 검열 소설 지정
        res = client.put(
            f"/api/books/{quote(censored_book, safe='')}/censored",
            json={"is_censored": True, "source_url": "https://novel18.syosetu.com/n9999zz/"},
        )
        assert res.status_code == 200
        assert res.json()["is_censored"] is True

        # 2. /api/books 에서 일반/검열 구분 확인
        books_res = client.get("/api/books?include_hidden=true")
        assert books_res.status_code == 200
        books_map = {b["name"]: b for b in books_res.json()}
        assert books_map[normal_book]["is_censored"] is False
        assert books_map[censored_book]["is_censored"] is True

        # 3. 폴더 이름 변경 시 manual_translation_novels 동기화 확인
        rename_res = client.put(
            f"/api/folders/{quote(censored_book, safe='')}",
            json={"new_name": renamed_censored_book},
        )
        assert rename_res.status_code == 200

        books_res2 = client.get("/api/books?include_hidden=true")
        books_map2 = {b["name"]: b for b in books_res2.json()}
        assert renamed_censored_book in books_map2
        assert books_map2[renamed_censored_book]["is_censored"] is True

        # 4. 검열 소설 지정 해제
        unres = client.put(
            f"/api/books/{quote(renamed_censored_book, safe='')}/censored",
            json={"is_censored": False},
        )
        assert unres.status_code == 200
        assert unres.json()["is_censored"] is False

        books_res3 = client.get("/api/books?include_hidden=true")
        books_map3 = {b["name"]: b for b in books_res3.json()}
        assert books_map3[renamed_censored_book]["is_censored"] is False
    finally:
        _cleanup()


def test_sync_full_pack_and_pull_censored_books():
    """
    모바일 동기화(/api/sync/full-pack & /api/sync/pull & /api/sync/push) 검열 소설 지원 검증:
    1. 시드 DB books 테이블에 is_censored 컬럼이 생성되고 검열 소설이 1로 적재되는지 확인
    2. /api/sync/pull 응답에 censored_books 목록 및 timestamp=0 회차가 포함되는지 확인
    3. /api/sync/push 의 censored_updates 반영 확인
    """
    cens_name = "동기화_검열소설"
    norm_name = "동기화_일반소설"

    def _cleanup():
        c = get_sqlite_conn(as_dict=True)
        cur = c.cursor()
        for name in (cens_name, norm_name):
            cur.execute("DELETE FROM translations WHERE folderName = ?", (name,))
            cur.execute("DELETE FROM book_activity WHERE folderName = ?", (name,))
            cur.execute("DELETE FROM manual_translation_novels WHERE folderName = ?", (name,))
        c.commit()
        c.close()

    _cleanup()
    try:
        conn = get_sqlite_conn(as_dict=True)
        cursor = conn.cursor()
        now_ts = int(time.time())
        since_ts = now_ts - 100

        cursor.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order)
            VALUES (?, 'p1', '일반원문', '일반번역', ?, ?, ?, '1화', 1)
            """,
            ("https://kakuyomu.jp/works/222/episodes/1", now_ts - 500, now_ts - 500, norm_name),
        )
        # 과거 timestamp=0, updated_at=None 으로 수집된 검열 소설 회차
        cursor.execute(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order)
            VALUES (?, 'p1', '검열원문', '검열초벌', 0, NULL, ?, '1화', 1)
            """,
            ("https://novel18.syosetu.com/n8888aa/1/", cens_name),
        )
        cursor.execute(
            """
            INSERT INTO manual_translation_novels (folderName, source_url, created_at, is_completed)
            VALUES (?, 'https://novel18.syosetu.com/n8888aa/', ?, 0)
            """,
            (cens_name, now_ts),
        )
        conn.commit()
        conn.close()

        # 1. /api/sync/full-pack 시드 DB 검증
        pack_res = client.get("/api/sync/full-pack")
        assert pack_res.status_code == 200
        pack_id = pack_res.headers.get("x-pack-id")

        decompressed = gzip.decompress(pack_res.content)
        fd, tmp_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        try:
            with open(tmp_db, "wb") as f:
                f.write(decompressed)
            seed_conn = sqlite3.connect(tmp_db)
            seed_conn.row_factory = sqlite3.Row
            cols = [r["name"] for r in seed_conn.execute("PRAGMA table_info(books)").fetchall()]
            assert "is_censored" in cols

            rows = {
                r["folder_name"]: r["is_censored"]
                for r in seed_conn.execute("SELECT folder_name, is_censored FROM books").fetchall()
            }
            assert rows[cens_name] == 1
            assert rows[norm_name] == 0
            seed_conn.close()
        finally:
            if os.path.exists(tmp_db):
                os.remove(tmp_db)
            if pack_id:
                client.delete(f"/api/sync/full-pack/{pack_id}")

        # 2. /api/sync/pull 에서 censored_books 및 timestamp=0 신규 분류 회차 포함 검증
        pull_res = client.get(f"/api/sync/pull?since={since_ts}&last_id=0&limit=1000")
        assert pull_res.status_code == 200
        pull_data = json.loads(gzip.decompress(pull_res.content).decode("utf-8"))
        assert cens_name in pull_data["censored_books"]
        assert norm_name not in pull_data["censored_books"]
        chap_books = {c["book_name"] for c in pull_data["updated_chapters"]}
        assert cens_name in chap_books

        # 3. /api/sync/push 에서 censored_updates 반영 검증
        push_payload = {
            "push_timestamp": now_ts,
            "censored_updates": [
                {"folderName": norm_name, "is_censored": True},
                {"folderName": cens_name, "is_censored": False},
            ],
        }
        push_res = client.post("/api/sync/push", json=push_payload)
        assert push_res.status_code == 200
        assert push_res.json()["updated_censored"] == 2

        pull_res2 = client.get(f"/api/sync/pull?since={since_ts}&last_id=0&limit=1000")
        pull_data2 = json.loads(gzip.decompress(pull_res2.content).decode("utf-8"))
        assert norm_name in pull_data2["censored_books"]
        assert cens_name not in pull_data2["censored_books"]
    finally:
        _cleanup()


def test_web_library_and_admin_censored_shelf_markers():
    """
    PC 서재, 모바일 웹 서재, 번역관리 페이지에 검열 소설 별도 서재 UI/필터가 구비되어 있는지 정적 검증
    """
    with open("server/templates/library.html", "r", encoding="utf-8") as f:
        pc_html = f.read()
    with open("server/static/library.js", "r", encoding="utf-8") as f:
        pc_js = f.read()
    with open("server/templates/library_mobile.html", "r", encoding="utf-8") as f:
        mob_html = f.read()
    with open("server/static/library_mobile.js", "r", encoding="utf-8") as f:
        mob_js = f.read()
    with open("server/templates/admin.html", "r", encoding="utf-8") as f:
        admin_html = f.read()
    with open("server/static/admin/admin-tree.js", "r", encoding="utf-8") as f:
        admin_js = f.read()
    with open("server/static/admin/admin-state.js", "r", encoding="utf-8") as f:
        admin_state_js = f.read()

    assert 'data-status="censored"' in pc_html
    assert 'id="toggle-censored-library-btn"' in pc_html
    assert 'id="book-is-censored-toggle"' not in pc_html

    assert "activeStatusFilter === 'censored'" in pc_js
    assert "!b.is_censored" in pc_js
    assert "/censored" not in pc_js

    assert 'data-status="censored"' in mob_html
    assert 'id="m-book-is-censored-toggle"' not in mob_html

    assert "activeStatusFilter === 'censored'" in mob_js
    assert "!b.is_censored" in mob_js
    assert "/censored" not in mob_js

    assert "__censored_only__" not in admin_html
    assert "__normal_only__" not in admin_html
    assert "__censored_only__" not in admin_js
    assert "__normal_only__" not in admin_js
    assert "censored-novels-toggle-bar" in admin_js
    assert "censored-novels-group-body" in admin_js
    assert "censored-bar-toggle-pill" in admin_js
    assert "toggle-folder-censored-btn" not in admin_js
    assert "isCensoredSectionExpanded" in admin_state_js
