import json

from fastapi.testclient import TestClient

import server.database as sdb
from server.notifications import clear_recent_notifications, get_recent_notifications
from server.models import (
    BookActivity,
    IntegrityUndoLog,
    ManualTranslationNovel,
    RemoteTocSnapshot,
    Translation,
    TranslationTrash,
)
from server.platforms import (
    fetch_all_alphapolis_chapters,
    fetch_all_hameln_chapters,
    fetch_all_novelup_chapters,
    fetch_all_syosetu_chapters,
    parse_kakuyomu,
)
from server.server import app
from server.services import collector_service, revision_sentinel_service, update_watcher_service
from server.services.reviewed_service import reviewed_service


class _FakeResp:
    def __init__(self, text: str, status_code: int = 200):
        self.text = text
        self.status_code = status_code
        self.apparent_encoding = "utf-8"
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_five_platform_adapters_extract_updated_at_and_is_revised():
    # 1. Kakuyomu __NEXT_DATA__
    kaku_html = """
    <html><body><script id="__NEXT_DATA__" type="application/json">
    {
      "props": {
        "pageProps": {
          "__APOLLO_STATE__": {
            "ROOT_QUERY": {"work({\\\"id\\\":\\\"111\\\"})": {"__ref": "Work:111"}},
            "Work:111": {"tableOfContentsV2": [{"__ref": "Chapter:1"}]},
            "Chapter:1": {"episodeUnions": [{"__ref": "Episode:10"}, {"__ref": "Episode:11"}]},
            "Episode:10": {"id": "10", "title": "제1화", "publishedAt": "2026-01-01T10:00:00Z"},
            "Episode:11": {"id": "11", "title": "제2화", "publishedAt": "2026-01-02T10:00:00Z", "revisedAt": "2026-01-05T12:00:00Z"}
          }
        }
      }
    }
    </script></body></html>
    """
    kaku_eps = parse_kakuyomu(kaku_html, "https://kakuyomu.jp/works/111")
    assert len(kaku_eps) == 2
    assert kaku_eps[0]["is_revised"] is False
    assert kaku_eps[0]["updated_at"] == "2026-01-01T10:00:00Z"
    assert kaku_eps[1]["is_revised"] is True
    assert kaku_eps[1]["updated_at"] == "2026-01-05T12:00:00Z"

    # 2. Syosetu 신형 TOC (.p-eplist)
    syo_html = """
    <html><body><div class="p-eplist">
      <div class="p-eplist__sublist">
        <a class="p-eplist__subtitle" href="/n1234aa/1/">제1화</a>
        <div class="p-eplist__update">2026/02/01 12:00</div>
      </div>
      <div class="p-eplist__sublist">
        <a class="p-eplist__subtitle" href="/n1234aa/2/">제2화</a>
        <div class="p-eplist__update">2026/02/02 12:00 <span title="2026/02/03 18:30 改稿">（改）</span></div>
      </div>
    </div></body></html>
    """
    syo_eps = fetch_all_syosetu_chapters(
        "https://ncode.syosetu.com/n1234aa/",
        {},
        {},
        http_get=lambda *a, **kw: _FakeResp(syo_html),
    )
    assert len(syo_eps) == 2
    assert syo_eps[0]["is_revised"] is False
    assert syo_eps[0]["updated_at"] == "2026/02/01 12:00"
    assert syo_eps[1]["is_revised"] is True
    assert syo_eps[1]["updated_at"] == "2026/02/03 18:30"

    # 3. NovelUp
    nu_html = """
    <html><body>
      <div class="episodeListItem">
        <a class="episodeTitle" href="/story/555/1">제1화</a>
        <span class="update_date">2026/03/01 10:00</span>
      </div>
      <div class="episodeListItem">
        <a class="episodeTitle" href="/story/555/2">제2화</a>
        <span class="update_date">2026/03/02 10:00（改）</span>
      </div>
    </body></html>
    """
    nu_eps = fetch_all_novelup_chapters(
        "https://novelup.plus/story/555",
        {},
        http_get=lambda *a, **kw: _FakeResp(nu_html),
    )
    assert len(nu_eps) == 2
    assert nu_eps[0]["is_revised"] is False
    assert nu_eps[1]["is_revised"] is True
    assert "2026/03/02" in nu_eps[1]["updated_at"]

    # 4. Alphapolis (#app-cover-data <script>)
    alpha_json = json.dumps({
        "chapterEpisodes": [{
            "episodes": [
                {"title": "제1화", "url": "/novel/1/2/episode/100", "publishDate": "2026-04-01 09:00"},
                {"title": "제2화", "url": "/novel/1/2/episode/101", "publishDate": "2026-04-02 09:00", "updateDate": "2026-04-04 15:00"},
            ]
        }]
    })
    alpha_html = f'<html><body><script id="app-cover-data" type="application/json">{alpha_json}</script></body></html>'
    alpha_eps = fetch_all_alphapolis_chapters(
        "https://www.alphapolis.co.jp/novel/1/2",
        {},
        http_get=lambda *a, **kw: _FakeResp(alpha_html),
    )
    assert len(alpha_eps) == 2
    assert alpha_eps[0]["is_revised"] is False
    assert alpha_eps[1]["is_revised"] is True
    assert alpha_eps[1]["updated_at"] == "2026-04-04 15:00"

    # 5. Hameln
    ham_html = """
    <html><body><table>
      <tr><td><a href="./1.html">제1화</a></td><td>2026年05月01日 12:00</td></tr>
      <tr><td><a href="./2.html">제2화</a></td><td>2026年05月02日 12:00 <span title="2026/05/03 20:00 改稿">(改)</span></td></tr>
    </table></body></html>
    """
    ham_eps = fetch_all_hameln_chapters(
        "https://syosetu.org/novel/777/",
        {},
        http_get=lambda *a, **kw: _FakeResp(ham_html),
    )
    assert len(ham_eps) == 2
    assert ham_eps[0]["is_revised"] is False
    assert ham_eps[1]["is_revised"] is True
    assert ham_eps[1]["updated_at"] == "2026/05/03 20:00"


def test_sync_snapshots_partial_guard_404_takedown_ack_and_folder_delete(monkeypatch):
    client = TestClient(app)
    book_name = "__sentinel_watcher_book__"
    work_url = "https://kakuyomu.jp/works/77001"
    ep1 = "https://kakuyomu.jp/works/77001/episodes/1"
    ep2 = "https://kakuyomu.jp/works/77001/episodes/2"
    ep3 = "https://kakuyomu.jp/works/77001/episodes/3"
    other_work_ep = "https://kakuyomu.jp/works/99999/episodes/1"

    def _cleanup():
        clear_recent_notifications()
        with sdb.SessionLocal() as db:
            db.query(RemoteTocSnapshot).filter(RemoteTocSnapshot.folder_name == book_name).delete(synchronize_session=False)
            db.query(BookActivity).filter(BookActivity.folderName == book_name).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        # local_ts = 2026-01-01T10:00:00Z (1767261600)
        local_ts_ep2 = 1767261600
        with sdb.SessionLocal() as db:
            db.add_all([
                Translation(url=ep1, pid="p1", original="A", translated="에이", timestamp=local_ts_ep2, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep2, pid="p1", original="B", translated="비", timestamp=local_ts_ep2, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=other_work_ep, pid="p1", original="외부", translated="외부번역", timestamp=local_ts_ep2, folderName=book_name, title="합본 타작품", toc_sort_order=3),
                BookActivity(folderName=book_name, overview_url=work_url, watch_updates=1),
            ])
            db.commit()

        # 1) 최초 스냅샷: ep2에 이미 (改) 표시 + local_ts 이후 updated_at -> 즉시 revised 판정
        conn = sdb.get_sqlite_conn(as_dict=True)
        try:
            res1 = revision_sentinel_service.sync_remote_toc_snapshots(
                conn,
                book_name,
                work_url,
                [
                    {"title": "제1화", "url": ep1, "updated_at": "2026-01-01T10:00:00Z", "is_revised": False},
                    {"title": "제2화", "url": ep2, "updated_at": "2026-01-03T10:00:00Z", "is_revised": True},
                    {"title": "제3화", "url": ep3, "updated_at": "2026-01-04T10:00:00Z", "is_revised": False},
                ],
                now_ts=1767500000,
            )
            conn.commit()
            assert res1["revised_count"] == 1
            assert res1["missing_count"] == 0  # other_work_ep는 다른 작품 ID이므로 missing 오탐 금지!

            # 2) 후속 실행: ep1 제목 변경, ep2 missing, ep3은 미번역이므로 missing 아님
            res2 = revision_sentinel_service.sync_remote_toc_snapshots(
                conn,
                book_name,
                work_url,
                [
                    {"title": "제1화(수정제목)", "url": ep1, "updated_at": "2026-01-01T10:00:00Z", "is_revised": False},
                ],
                now_ts=1767500100,
            )
            conn.commit()
            assert len(res2["title_changed_episodes"]) == 1
            assert res2["missing_count"] == 1

            # 3) 부분/빈 스크래핑 방어 (prev_remote_count >= 5, now == 0)
            conn.execute("UPDATE book_activity SET remote_episode_count = 10 WHERE folderName = ?", (book_name,))
            conn.commit()
            res3 = revision_sentinel_service.sync_remote_toc_snapshots(conn, book_name, work_url, [], now_ts=1767500200)
            assert res3["partial_scrape_guarded"] is True
        finally:
            conn.close()

        # 4) /api/revisions/alerts 조회 및 ack 처리
        alerts_res = client.get("/api/revisions/alerts", params={"folder_name": book_name})
        assert alerts_res.status_code == 200
        alerts_json = alerts_res.json()
        statuses = {it["episode_url"]: it["status"] for it in alerts_json["items"]}
        assert statuses[ep1] == "title_changed"
        assert statuses[ep2] == "missing"

        ack_res = client.post("/api/revisions/ack", json={"folder_name": book_name})
        assert ack_res.status_code == 200
        assert client.get("/api/revisions/alerts", params={"folder_name": book_name}).json()["summary"]["total"] == 0

        # 5) 404/410 Takedown 감지 테스트
        def _raise_404(url):
            raise RuntimeError("404 Client Error: Not Found")

        monkeypatch.setattr(update_watcher_service, "fetch_episodes_for_work", _raise_404)
        w_res = update_watcher_service.check_book_updates(book_name)
        assert w_res["work_unavailable"] is True
        assert w_res["takedown_alert"] is True
        notifs = [
            n for n in get_recent_notifications(limit=20)
            if n.get("book_title") == book_name and n.get("type") == "novel_takedown"
        ]
        assert len(notifs) >= 1

        # 6) 폴더 삭제 시 remote_toc_snapshots 정리
        del_res = client.delete(f"/api/folders/{book_name}", params={"mode": "delete_all"})
        assert del_res.status_code == 200
        with sdb.SessionLocal() as db:
            assert db.query(RemoteTocSnapshot).filter(RemoteTocSnapshot.folder_name == book_name).count() == 0
    finally:
        _cleanup()


def test_delta_diff_apply_pid_remap_trash_lock_and_undo(monkeypatch):
    client = TestClient(app)
    book_name = "__sentinel_delta_book__"
    ep_url = "https://kakuyomu.jp/works/77002/episodes/1"

    def _cleanup():
        reviewed_service.set_chapter_reviewed(ep_url, False, folder_name=book_name, all_book_urls=[ep_url])
        with sdb.SessionLocal() as db:
            db.query(IntegrityUndoLog).filter(IntegrityUndoLog.folder_name == book_name).delete(synchronize_session=False)
            db.query(TranslationTrash).filter(TranslationTrash.folderName == book_name).delete(synchronize_session=False)
            db.query(RemoteTocSnapshot).filter(RemoteTocSnapshot.folder_name == book_name).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        # 로컬: p1(A), p2(B), p3(C), p4(D)
        # 원격: p1(X_NEW -> insert), p2(A -> equal with pid shift!), p3(B_MOD -> replace), p4(D -> equal) (C -> delete)
        with sdb.SessionLocal() as db:
            db.add_all([
                Translation(url=ep_url, pid="p1", original="段落A", translated="문단 A", timestamp=101, folderName=book_name, title="구제목", toc_sort_order=1),
                Translation(url=ep_url, pid="p2", original="段落B", translated="문단 B", timestamp=102, folderName=book_name, title="구제목", toc_sort_order=1),
                Translation(url=ep_url, pid="p3", original="段落C", translated="문단 C", timestamp=103, folderName=book_name, title="구제목", toc_sort_order=1),
                Translation(url=ep_url, pid="p4", original="段落D", translated="문단 D", timestamp=104, folderName=book_name, title="구제목", toc_sort_order=1),
                RemoteTocSnapshot(
                    folder_name=book_name,
                    episode_key=ep_url,
                    episode_url=ep_url,
                    remote_title="신제목",
                    status="revised",
                    first_seen_at=100,
                    last_seen_at=200,
                ),
            ])
            db.commit()

        remote_paras = [
            {"pid": "p1", "text": "新規冒頭文"},
            {"pid": "p2", "text": "段落A"},
            {"pid": "p3", "text": "段落B改訂版"},
            {"pid": "p4", "text": "段落D"},
        ]

        monkeypatch.setattr(revision_sentinel_service, "is_safe_external_url", lambda u: True)
        monkeypatch.setattr(revision_sentinel_service, "fetch_episode_paragraphs", lambda u: ("신제목", remote_paras))
        monkeypatch.setattr(revision_sentinel_service, "is_hdtrans_available", lambda: True)
        monkeypatch.setattr(
            revision_sentinel_service,
            "hdtrans_translate_paragraphs",
            lambda texts, folder_name="": [f"HD({t})" for t in texts],
        )

        # 1) Diff 계산 확인
        diff_res = client.post("/api/revisions/diff", json={"folder_name": book_name, "episode_url": ep_url})
        assert diff_res.status_code == 200
        djson = diff_res.json()
        assert djson["counts"] == {"local_total": 4, "remote_total": 4, "equal": 2, "replace": 1, "insert": 1, "delete": 1}
        assert djson["saved_ratio_pct"] == 50.0

        # 2) 검수 잠금 시 403 차단
        reviewed_service.set_chapter_reviewed(ep_url, True, folder_name=book_name, all_book_urls=[ep_url])
        lock_res = client.post(
            "/api/revisions/apply-delta",
            json={"folder_name": book_name, "episode_url": ep_url, "engine": "hdtrans"},
        )
        assert lock_res.status_code == 403

        # 3) 잠금 해제 후 차분 반영 (hdtrans + delete_removed + update_title + 2단계 PID 리매핑)
        reviewed_service.set_chapter_reviewed(ep_url, False, folder_name=book_name, all_book_urls=[ep_url])
        app_res = client.post(
            "/api/revisions/apply-delta",
            json={
                "folder_name": book_name,
                "episode_url": ep_url,
                "engine": "hdtrans",
                "delete_removed": True,
                "update_title": True,
            },
        )
        assert app_res.status_code == 200
        aj = app_res.json()
        batch_id = aj["batch_id"]
        assert aj["inserted_count"] == 1
        assert aj["updated_count"] == 1
        assert aj["deleted_count"] == 1

        with sdb.SessionLocal() as db:
            cur_rows = db.query(Translation).filter(Translation.folderName == book_name).all()
            by_pid = {r.pid: r for r in cur_rows}
            assert set(by_pid.keys()) == {"p1", "p2", "p3", "p4"}
            assert by_pid["p1"].translated == "HD(新規冒頭文)"
            assert by_pid["p2"].original == "段落A"
            assert by_pid["p2"].translated == "문단 A"
            assert by_pid["p2"].timestamp == 101  # 기존 문단 리매핑 시 원본 timestamp 보존!
            assert by_pid["p3"].translated == "HD(段落B改訂版)"
            assert by_pid["p4"].translated == "문단 D"
            assert by_pid["p4"].timestamp == 104
            assert by_pid["p4"].title == "신제목"

            trash_rows = db.query(TranslationTrash).filter(TranslationTrash.folderName == book_name).all()
            assert len(trash_rows) == 1
            assert trash_rows[0].original == "段落C"

        # 4) Undo 실행 -> 원복 + 휴지통 정리 + 스냅샷 status 복원
        undo_res = client.post(f"/api/revisions/undo/{batch_id}")
        assert undo_res.status_code == 200
        with sdb.SessionLocal() as db:
            restored = {r.pid: r for r in db.query(Translation).filter(Translation.folderName == book_name).all()}
            assert set(restored.keys()) == {"p1", "p2", "p3", "p4"}
            assert restored["p1"].original == "段落A" and restored["p1"].translated == "문단 A"
            assert restored["p3"].original == "段落C" and restored["p3"].translated == "문단 C"
            assert db.query(TranslationTrash).filter(TranslationTrash.folderName == book_name).count() == 0
            snap = db.query(RemoteTocSnapshot).filter(RemoteTocSnapshot.folder_name == book_name).first()
            assert snap.status == "revised"

        # 5) Gemini & raw_only 모드 테스트 (mock Gemini)
        monkeypatch.setattr(
            revision_sentinel_service,
            "_translate_texts_with_gemini_chunks",
            lambda fname, texts, model=None: [f"GEM({t})" for t in texts],
        )
        gem_res = client.post(
            "/api/revisions/apply-delta",
            json={"folder_name": book_name, "episode_url": ep_url, "engine": "gemini"},
        )
        assert gem_res.status_code == 200
        with sdb.SessionLocal() as db:
            by_pid_gem = {r.pid: r for r in db.query(Translation).filter(Translation.folderName == book_name).all()}
            assert by_pid_gem["p1"].translated == "GEM(新規冒頭文)"

        raw_res = client.post(
            "/api/revisions/apply-delta",
            json={"folder_name": book_name, "episode_url": ep_url, "engine": "raw_only"},
        )
        assert raw_res.status_code == 200
        assert raw_res.json()["engine"] == "raw_only"
    finally:
        _cleanup()


def test_emergency_evacuate_register_manual_false(monkeypatch):
    client = TestClient(app)
    book_name = "__sentinel_evacuate_book__"
    overview_url = "https://kakuyomu.jp/works/77003"
    ep1 = "https://kakuyomu.jp/works/77003/episodes/1"

    def _cleanup():
        with sdb.SessionLocal() as db:
            db.query(ManualTranslationNovel).filter(ManualTranslationNovel.folderName == book_name).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        captured = {}

        def _fake_start(novel_url, custom_folder_name=None, register_manual=True, **kwargs):
            captured["novel_url"] = novel_url
            captured["folder_name"] = custom_folder_name
            captured["register_manual"] = register_manual
            return {"status": "started", "message": "ok"}

        monkeypatch.setattr(revision_sentinel_service.raw_collector, "start_collection", _fake_start)
        resp = client.post(
            "/api/revisions/evacuate",
            json={"folder_name": book_name, "overview_url": overview_url, "register_manual": False},
        )
        assert resp.status_code == 200
        assert captured == {"novel_url": overview_url, "folder_name": book_name, "register_manual": False}

        # 실제 워커에 register_manual=False 전달 시 ManualTranslationNovel이 생성되지 않는지 검증
        monkeypatch.setattr(
            collector_service,
            "fetch_toc_and_title",
            lambda u: (book_name, [{"title": "제1화", "url": ep1, "sort_order": 1}]),
        )
        monkeypatch.setattr(
            collector_service,
            "fetch_episode_paragraphs",
            lambda u, session=None: ("제1화", [{"pid": "p1", "text": "テスト文"}]),
        )
        runner = collector_service.RawCollectorRunner()
        runner._run_collection_worker(overview_url, book_name, 0.0, 50, 0.0, True, False)

        with sdb.SessionLocal() as db:
            assert db.query(ManualTranslationNovel).filter(ManualTranslationNovel.folderName == book_name).count() == 0
            saved = db.query(Translation).filter(Translation.folderName == book_name).all()
            assert len(saved) == 1
            assert saved[0].original == "テスト文"
            assert saved[0].translated == ""
    finally:
        _cleanup()
