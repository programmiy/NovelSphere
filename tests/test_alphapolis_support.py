import json
import time
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import server.database as sdb
from server.models import Translation
from server.routers.books import _crawl_and_update_summary_worker
from server.routers.unclassified import fetch_novel_title_from_web, parse_work_metadata
from server.server import app
from server.services.chapter_service import clean_chapter_title
from server.services.collector_service import fetch_episode_paragraphs, fetch_toc_and_title

client = TestClient(app)


def test_alphapolis_clean_chapter_title():
    ep_url = "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"
    raw_title = "2話 | 【完結】あなたの愛はもう要りません。 | 恋愛小説 | 小説投稿サイトのアルファポリス"
    assert clean_chapter_title(raw_title, ep_url) == "2話"
    assert clean_chapter_title(raw_title) == "2話"


def test_alphapolis_toc_importer_from_app_cover_data():
    cover_payload = {
        "content": {
            "id": 133004006,
            "title": "【完結】あなたの愛はもう要りません。",
            "url": "/novel/86946617/133004006",
        },
        "chapterEpisodes": [
            {
                "episodes": [
                    {
                        "episodeNo": 10335895,
                        "url": "/novel/86946617/133004006/episode/10335895",
                        "mainTitle": "1話",
                    },
                    {
                        "episodeNo": 10358191,
                        "url": "/novel/86946617/133004006/episode/10358191",
                        "mainTitle": "2話",
                    },
                ],
                "extraEpisode": None,
            }
        ],
    }
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.apparent_encoding = "utf-8"
    mock_resp.text = (
        '<html><body><script type="application/json" id="app-cover-data">'
        + json.dumps(cover_payload, ensure_ascii=False)
        + "</script></body></html>"
    )

    with patch("server.routers.toc_importer.requests.get", return_value=mock_resp) as mock_get:
        resp = client.post(
            "/api/import-toc",
            json={"toc_url": "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"},
        )

    assert resp.status_code == 200
    assert mock_get.call_args[0][0] == "https://www.alphapolis.co.jp/novel/86946617/133004006"
    data = resp.json()
    assert data == [
        {"title": "1話", "url": "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895"},
        {"title": "2話", "url": "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"},
    ]


def test_alphapolis_unclassified_metadata_and_title():
    ep_url = "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895"
    meta = parse_work_metadata(ep_url)
    assert meta == {
        "work_id": "alphapolis:86946617_133004006",
        "platform": "Alphapolis",
        "work_url": "https://www.alphapolis.co.jp/novel/86946617/133004006",
        "url_pattern": "%alphapolis.co.jp/novel/86946617/133004006%",
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.history = []
    mock_resp.apparent_encoding = "utf-8"
    mock_resp.text = (
        '<html><head><title>テスト | 恋愛小説 | 小説投稿サイトのアルファポリス</title></head>'
        '<body><h1 class="p-content-info__title is-novel">【完結】あなたの愛はもう要りません。</h1></body></html>'
    )
    with patch("server.routers.unclassified.requests.get", return_value=mock_resp):
        title = fetch_novel_title_from_web("Alphapolis", meta["work_url"])
    assert title == "【完結】あなたの愛はもう要りません。"


def test_alphapolis_separators_session_count_and_apply_status():
    db = sdb.SessionLocal()
    ep1_url = "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895"
    ep2_url = "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"
    work_url = "https://www.alphapolis.co.jp/novel/86946617/133004006"
    folder = "테스트_알파폴리스_소설"

    try:
        db.add(
            Translation(
                url=ep1_url,
                pid="L1",
                original="「テスト」",
                translated="「테스트」",
                timestamp=int(time.time()),
                folderName=folder,
                title="1話",
            )
        )
        db.commit()

        # 1. /api/novel_info series prefix 상속
        info_resp = client.get(f"/api/novel_info?url={ep2_url}")
        assert info_resp.status_code == 200
        info_data = info_resp.json()
        assert info_data["folderName"] == folder
        assert info_data["matched_by"] == "series_prefix"

        # 2. /api/translation_session_count work_key 매칭
        cnt_resp = client.get(
            f"/api/translation_session_count?url={ep2_url}&work_key=alphapolis_86946617_133004006"
        )
        assert cnt_resp.status_code == 200
        assert cnt_resp.json()["count"] >= 1

        # 3. /api/urls/apply_status 작품 URL 단위 및 www 비포함 교차 매칭
        apply_resp = client.post("/api/urls/apply", json={"url": work_url, "apply": True})
        assert apply_resp.status_code == 200
        status_resp = client.get(
            "/api/urls/apply_status?url=https://alphapolis.co.jp/novel/86946617/133004006/episode/10358191"
        )
        assert status_resp.status_code == 200
        assert status_resp.json()["applied"] is True
    finally:
        client.post("/api/urls/apply", json={"url": work_url, "apply": False})
        db.query(Translation).filter(Translation.folderName == folder).delete()
        db.commit()
        db.close()


def test_alphapolis_summary_crawler():
    ep_url = "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10335895"
    folder = "테스트_알파폴리스_줄거리"

    mock_resp = MagicMock()
    mock_resp.apparent_encoding = "utf-8"
    mock_resp.text = (
        '<html><body><div class="p-content-info__abstract">'
        "15歳の時に結婚したビアンカ。<br />\nそして卒業を控えていた。"
        "</div></body></html>"
    )
    mock_session = MagicMock()
    mock_session.__enter__.return_value = mock_session
    mock_session.get.return_value = mock_resp

    with patch("server.routers.books.requests.Session", return_value=mock_session):
        ok = _crawl_and_update_summary_worker(folder, ep_url)

    assert ok is True
    assert mock_session.get.call_args[0][0] == "https://www.alphapolis.co.jp/novel/86946617/133004006"

    conn = sdb.get_sqlite_conn()
    try:
        row = conn.execute("SELECT summary FROM book_activity WHERE folderName = ?", (folder,)).fetchone()
        assert row is not None
        assert "15歳の時に結婚したビアンカ。" in row[0]
        assert "そして卒業を控えていた。" in row[0]
        conn.execute("DELETE FROM book_activity WHERE folderName = ?", (folder,))
        conn.commit()
    finally:
        conn.close()


def test_alphapolis_collector_toc_and_ajax_episode_body():
    cover_payload = {
        "content": {"id": 133004006, "title": "【完結】あなたの愛はもう要りません。"},
        "chapterEpisodes": [
            {
                "episodes": [
                    {
                        "episodeNo": 10358191,
                        "url": "/novel/86946617/133004006/episode/10358191",
                        "mainTitle": "2話",
                    }
                ],
                "extraEpisode": None,
            }
        ],
    }
    toc_resp = MagicMock()
    toc_resp.apparent_encoding = "utf-8"
    toc_resp.text = (
        '<html><body><h1 class="p-content-info__title">【完結】あなたの愛はもう要りません。</h1>'
        '<script type="application/json" id="app-cover-data">'
        + json.dumps(cover_payload, ensure_ascii=False)
        + "</script></body></html>"
    )

    with patch("server.services.collector_service.requests.get", return_value=toc_resp):
        novel_title, episodes = fetch_toc_and_title("https://www.alphapolis.co.jp/novel/86946617/133004006")

    assert novel_title == "【完結】あなたの愛はもう要りません。"
    assert len(episodes) == 1
    assert episodes[0]["url"] == "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"

    ep_page_resp = MagicMock()
    ep_page_resp.apparent_encoding = "utf-8"
    ep_page_resp.text = """
    <html><body>
      <h2 class="p-novel-episode__episode-title">2話</h2>
      <div id="novelBody"></div>
      <input type="hidden" name="_token" value="csrf_abc" />
      <script>
        $('div#novelBody').load('https://www.alphapolis.co.jp/novel/episode_body', {'episode': 10358191, 'token': 'tok_xyz'});
      </script>
    </body></html>
    """

    ajax_body_resp = MagicMock()
    ajax_body_resp.apparent_encoding = "utf-8"
    ajax_body_resp.text = (
        "「こんなところで何をしている？」<br />\n"
        "<br />\n"
        "「ダイガット先輩、ビアンカ<em><span>姉</span><span>様</span></em>を叱らないでください」<br />\n"
    )

    mock_session = MagicMock()
    mock_session.__enter__.return_value = mock_session
    mock_session.get.return_value = ep_page_resp
    mock_session.post.return_value = ajax_body_resp

    with patch("server.services.collector_service.requests.Session", return_value=mock_session):
        ep_title, paragraphs = fetch_episode_paragraphs(
            "https://www.alphapolis.co.jp/novel/86946617/133004006/episode/10358191"
        )

    assert ep_title == "2話"
    assert paragraphs == [
        {"pid": "L1", "text": "「こんなところで何をしている？」"},
        {"pid": "L2", "text": "「ダイガット先輩、ビアンカ姉様を叱らないでください」"},
    ]
    assert mock_session.post.call_args[1]["data"] == {"episode": "10358191", "token": "tok_xyz"}
    assert mock_session.post.call_args[1]["headers"]["X-CSRF-TOKEN"] == "csrf_abc"
