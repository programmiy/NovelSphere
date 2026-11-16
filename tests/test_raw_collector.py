import time
from unittest.mock import patch, MagicMock
import pytest
from fastapi.testclient import TestClient

from server.server import app
from server.models import Translation, ManualTranslationNovel
from server.services.reviewed_service import reviewed_service
from server.services.collector_service import (
    fetch_toc_and_title,
    fetch_episode_paragraphs,
)
from server.services.cleanup_trash_service import get_cleanup_queue_data
import server.database as sdb


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db_session():
    db = sdb.SessionLocal()
    try:
        yield db
    finally:
        db.close()


def test_models_manual_translation_novel_crud(db_session):
    """ManualTranslationNovel 모델의 DB 생성 및 조회 검증"""
    folder = "테스트_검열회피_소설"
    novel = ManualTranslationNovel(
        folderName=folder,
        source_url="https://ncode.syosetu.com/n9999xx/",
        created_at=int(time.time()),
        is_completed=0
    )
    db_session.add(novel)
    db_session.commit()

    saved = db_session.query(ManualTranslationNovel).filter_by(folderName=folder).first()
    assert saved is not None
    assert saved.folderName == folder
    assert saved.source_url == "https://ncode.syosetu.com/n9999xx/"


def test_upsert_translations_preserves_empty_for_manual_novel(db_session, client):
    """
    일반 소설은 translated=''일 때 upsert 시 삭제/스킵되지만,
    ManualTranslationNovel로 등록된 소설은 translated='' 빈칸이 정상 보존되는지 검증.
    """
    manual_folder = "검열회피_보존소설"
    reg = ManualTranslationNovel(
        folderName=manual_folder,
        source_url="https://ncode.syosetu.com/n1111aa/",
        created_at=int(time.time())
    )
    db_session.add(reg)
    db_session.commit()

    # 1. 수동 번역 소설 데이터 upsert (translated='')
    items = [
        {
            "url": "https://ncode.syosetu.com/n1111aa/1/",
            "pid": "p1",
            "original": "これは検閲回避のテスト文章です。",
            "translated": "",  # 빈칸!
            "timestamp": int(time.time()),
            "folderName": manual_folder,
            "title": "제 1화",
            "toc_sort_order": 1
        }
    ]

    res = client.post("/translations/upsert", json=items)
    assert res.status_code == 200

    db_session.expire_all()
    # DB에 빈칸 번역문('') 상태로 정상 저장되었는지 확인
    saved = db_session.query(Translation).filter_by(
        url="https://ncode.syosetu.com/n1111aa/1/",
        pid="p1"
    ).first()
    assert saved is not None
    assert saved.original == "これは検閲回避のテスト文章です。"
    assert saved.translated == ""
    assert saved.folderName == manual_folder


def test_cleanup_trash_service_excludes_manual_novel(db_session):
    """
    복원센터/휴지통의 빈칸 감지기(get_cleanup_queue_data)에서
    ManualTranslationNovel에 등록된 소설의 translated='' 항목이 완전히 제외되는지 검증.
    """
    manual_folder = "휴지통_제외_수동소설"
    normal_folder = "일반_이상치_소설"

    # 수동 소설 등록
    db_session.add(ManualTranslationNovel(
        folderName=manual_folder,
        created_at=int(time.time())
    ))

    # 수동 소설 레코드 (빈칸 번역)
    db_session.add(Translation(
        url="https://ncode.syosetu.com/n2222bb/1/",
        pid="p1",
        original="手動翻訳のテキストです。",
        translated="",
        timestamp=int(time.time()),
        folderName=manual_folder,
        title="1화"
    ))

    # 일반 소설 레코드 (빈칸 번역 -> 이상치 감지 대상)
    db_session.add(Translation(
        url="https://ncode.syosetu.com/n3333cc/1/",
        pid="p1",
        original="一般小説のテキストです。",
        translated="",
        timestamp=int(time.time()),
        folderName=normal_folder,
        title="1화"
    ))
    db_session.commit()

    # get_cleanup_queue_data 호출
    cleanup_data = get_cleanup_queue_data(db_session)

    # 수동 소설은 정리 대기열에 절대 나타나지 않아야 함
    assert manual_folder not in cleanup_data
    # 일반 소설은 나타남
    assert normal_folder in cleanup_data


def test_save_manual_translations_with_review_completion(db_session, client, tmp_path, monkeypatch):
    """
    수동 번역 저장 API 호출 시:
    1. folderName이 확실히 유지되어 미분류 보관함으로 들어가지 않는지
    2. 서재 검수완료(reviewed_service)가 즉시 자동 적용되는지 검증
    """
    temp_registry = tmp_path / "reviewed_registry.json"
    monkeypatch.setattr(reviewed_service, "file_path", str(temp_registry))
    monkeypatch.setattr(reviewed_service, "_reviewed_books", set())
    monkeypatch.setattr(reviewed_service, "_reviewed_chapters", set())

    folder = "직접_번역할_소설"
    ep_url = "https://ncode.syosetu.com/n4444dd/1/"

    # 원문 적재
    db_session.add(ManualTranslationNovel(
        folderName=folder,
        created_at=int(time.time())
    ))
    t1 = Translation(
        url=ep_url,
        pid="p1",
        original="日本語の第1文です。",
        translated="",
        timestamp=int(time.time()),
        folderName=folder,
        title="제 1화",
        toc_sort_order=1
    )
    t2 = Translation(
        url=ep_url,
        pid="p2",
        original="日本語の第2文です。",
        translated="",
        timestamp=int(time.time()),
        folderName=folder,
        title="제 1화",
        toc_sort_order=1
    )
    db_session.add_all([t1, t2])
    db_session.commit()

    # 수동 번역 저장 요청
    payload = {
        "url": ep_url,
        "folder_name": folder,
        "mark_as_reviewed": True,
        "items": [
            {"id": t1.id, "translated": "한국어 첫 번째 문장입니다."},
            {"id": t2.id, "translated": "한국어 두 번째 문장입니다."}
        ]
    }

    res = client.post("/api/collector/save_manual_translations", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["updated_count"] == 2
    assert data["is_chapter_reviewed"] is True

    # 1. DB 확인 (최신 커밋 반영 위해 expire_all)
    db_session.expire_all()
    reloaded_t1 = db_session.query(Translation).filter_by(id=t1.id).first()
    assert reloaded_t1.translated == "한국어 첫 번째 문장입니다."
    assert reloaded_t1.folderName == folder  # 미분류 방지 검증

    # 2. 서재 검수완료 레지스트리 확인
    assert reviewed_service.is_chapter_reviewed(ep_url, folder) is True


def test_collector_api_endpoints(client, db_session):
    """원문 수집기 라우터 및 상태/목록 엔드포인트 동작 검증"""
    # 1. 웹 UI 페이지 렌더링
    res = client.get("/raw_collector")
    assert res.status_code == 200
    assert "RAW NOVEL COLLECTOR" in res.text

    # 2. 상태 조회
    res_status = client.get("/api/collector/status")
    assert res_status.status_code == 200
    data_status = res_status.json()
    assert "status" in data_status
    assert "progress_percent" in data_status

    # 3. 등록된 수동 소설 목록
    res_novels = client.get("/api/collector/manual_novels")
    assert res_novels.status_code == 200
    assert "novels" in res_novels.json()

    # 4. 회차 목록 조회 엔드포인트 검증 (SQLAlchemy case 집계)
    res_eps = client.get("/api/collector/episodes?folder_name=테스트_검열회피_소설")
    assert res_eps.status_code == 200
    assert "episodes" in res_eps.json()

    # 5. hdTrans 초벌 번역 상태 및 단건/전체 엔드포인트 검증
    res_hd_status = client.get("/api/collector/hdtrans/status")
    assert res_hd_status.status_code == 200
    assert "status" in res_hd_status.json()

    res_hd_stop = client.post("/api/collector/hdtrans/stop")
    assert res_hd_stop.status_code == 200
    assert res_hd_stop.json()["status"] == "stopped"

    # 6. 확장 프로그램 인식 차단 여부 검사 엔드포인트 검증
    test_folder = "테스트_확장차단_소설"
    novel = ManualTranslationNovel(
        folderName=test_folder,
        source_url="https://ncode.syosetu.com/n12345/",
        created_at=int(time.time()),
        is_completed=0
    )
    db_session.add(novel)
    db_session.commit()

    # 6-1. 원문 수집기에 등록된 소설 (목차 URL) -> 차단(True)
    res_exc_toc = client.get("/api/collector/check_extension_excluded?url=https://ncode.syosetu.com/n12345/")
    assert res_exc_toc.status_code == 200
    assert res_exc_toc.json()["excluded"] is True
    assert res_exc_toc.json()["folder_name"] == test_folder

    # 6-2. 원문 수집기에 등록된 소설 (회차 URL) -> 차단(True)
    res_exc_ep = client.get("/api/collector/check_extension_excluded?url=https://ncode.syosetu.com/n12345/1/")
    assert res_exc_ep.status_code == 200
    assert res_exc_ep.json()["excluded"] is True

    # 6-3. 동일 사이트의 다른 소설 URL -> 차단 안 함(False - 정상 인식 허용)
    res_non_exc = client.get("/api/collector/check_extension_excluded?url=https://ncode.syosetu.com/n99999/1/")
    assert res_non_exc.status_code == 200
    assert res_non_exc.json()["excluded"] is False

    # 7. prepare 엔드포인트 필드명 호환성 검증 (undefined 방어)
    with patch("server.routers.collector.fetch_toc_and_title") as mock_fetch:
        mock_fetch.return_value = ("테스트작품", [{"title": "1화", "url": "https://ncode.syosetu.com/n12345/1/"}])
        res_prep = client.post("/api/collector/prepare", json={"url": "https://ncode.syosetu.com/n12345/"})
        assert res_prep.status_code == 200
        pdata = res_prep.json()
        assert pdata["clean_url"] == "https://ncode.syosetu.com/n12345/"
        assert pdata["title"] == "테스트작품"
        assert pdata["novel_title"] == "테스트작품"
        assert pdata["folder_name"] == "테스트작품"
        assert pdata["total_episodes"] == 1
        assert pdata["existing_episodes"] == 0
        assert pdata["new_episodes"] == 1
        assert pdata["existing_count"] == 0
        assert pdata["new_count"] == 1





@patch("server.services.collector_service.requests.get")
def test_syosetu_toc_and_paragraph_scraper(mock_get):
    """소설가가 되자 목차 및 본문 파서 유닛 테스트"""
    # 1. 목차 HTML 목업
    toc_html = """
    <html>
      <head><title>테스트 소설 제목 - 小説家になろう</title></head>
      <body>
        <div class="p-novel__title">테스트 소설 제목</div>
        <div class="p-eplist__sublist">
          <a href="/n12345/1/">제 1화 프롤로그</a>
          <a href="/n12345/2/">제 2화 모험의 시작</a>
        </div>
      </body>
    </html>
    """
    mock_resp_toc = MagicMock()
    mock_resp_toc.text = toc_html
    mock_resp_toc.apparent_encoding = "utf-8"
    mock_resp_toc.raise_for_status = MagicMock()

    # 2. 본문 HTML 목업
    ep_html = """
    <html>
      <body>
        <div class="p-novel__title">제 1화 프롤로그</div>
        <div class="p-novel__body">
          <p id="L1">かつて世界には魔王がいた。</p>
          <p id="L2">勇者は立ち上がった。</p>
        </div>
      </body>
    </html>
    """
    mock_resp_ep = MagicMock()
    mock_resp_ep.text = ep_html
    mock_resp_ep.apparent_encoding = "utf-8"
    mock_resp_ep.raise_for_status = MagicMock()

    mock_get.side_effect = [mock_resp_toc, mock_resp_ep]

    # 목차 파싱 테스트
    title, episodes = fetch_toc_and_title("https://ncode.syosetu.com/n12345/")
    assert title == "테스트 소설 제목"
    assert len(episodes) == 2
    assert episodes[0]["title"] == "제 1화 프롤로그"
    assert episodes[0]["url"] == "https://ncode.syosetu.com/n12345/1/"

    # 본문 파싱 테스트
    ep_title, paragraphs = fetch_episode_paragraphs("https://ncode.syosetu.com/n12345/1/")
    assert ep_title == "제 1화 프롤로그"
    assert len(paragraphs) == 2
    assert paragraphs[0]["pid"] == "L1"
    assert paragraphs[0]["text"] == "かつて世界には魔王がいた。"
    assert paragraphs[1]["pid"] == "L2"
    assert paragraphs[1]["text"] == "勇者は立ち上がった。"


def test_admin_analytics_and_today_excludes_censored_novel(client, db_session):
    """검열/초벌 소설이 admin 통계 및 오늘 번역 통계에서 원천 배제되는지 검증"""
    now = int(time.time())
    censored_folder = "테스트_검열_배제_소설"
    normal_folder = "테스트_일반_소설"

    # 1. 검열 소설 등록
    db_session.add(ManualTranslationNovel(
        folderName=censored_folder,
        source_url="https://novel.test/censored/",
        created_at=now,
        is_completed=0
    ))

    # 2. 검열 소설 문단 (오늘 시점 번역)
    db_session.add(Translation(
        url="https://novel.test/censored/1",
        title="1화",
        pid=1,
        original="こんにちは",
        translated="안녕하세요",
        folderName=censored_folder,
        timestamp=now,
        toc_sort_order=1
    ))

    # 3. 일반 소설 문단 (오늘 시점 번역)
    db_session.add(Translation(
        url="https://novel.test/normal/1",
        title="1화",
        pid=1,
        original="さようなら",
        translated="안녕히 가세요",
        folderName=normal_folder,
        timestamp=now,
        toc_sort_order=1
    ))
    db_session.commit()

    # 4. 전체 admin analytics 조회 시 검열 소설 제외 검증
    res_analytics = client.get("/admin/analytics")
    assert res_analytics.status_code == 200
    data = res_analytics.json()
    assert "summary" in data

    # 검열 소설 단독 조회 시 오늘 번역 0건 확인
    res_censored = client.get(f"/admin/analytics?folder_name={censored_folder}")
    assert res_censored.status_code == 200
    assert res_censored.json()["summary"]["today_paragraphs"] == 0

    # 5. /folders 조회 시 is_censored 플래그 확인
    from server.services.book_service import get_all_folders
    all_folders = get_all_folders(include_hidden=True)
    f_censored = next((f for f in all_folders if f["name"] == censored_folder), None)
    f_normal = next((f for f in all_folders if f["name"] == normal_folder), None)

    if f_censored:
        assert f_censored["is_censored"] is True
    if f_normal:
        assert f_normal["is_censored"] is False


@patch("server.services.collector_service.requests.get")
def test_syosetu_toc_multipage_with_404_or_disabled_pager(mock_get):
    """다중 목차 페이지 끝에서 404가 발생하거나 페이저가 비활성일 때 안전 종료 검증"""
    import requests

    # 1페이지 목차 HTML
    page1_html = """
    <html>
      <head><title>다중 페이지 소설 - 小説家になろう</title></head>
      <body>
        <div class="p-novel__title">다중 페이지 소설</div>
        <div class="p-eplist__sublist">
          <a href="/n123/1/">1화</a>
        </div>
        <a class="c-pager__item--next" href="/n123/?p=2">次へ</a>
      </body>
    </html>
    """
    mock_resp1 = MagicMock()
    mock_resp1.status_code = 200
    mock_resp1.text = page1_html
    mock_resp1.apparent_encoding = "utf-8"
    mock_resp1.raise_for_status = MagicMock()

    # 2페이지 목차 HTML (끝에 도달하여 次へ가 비활성화된 상태)
    page2_html = """
    <html>
      <head><title>다중 페이지 소설 - 小説家になろう</title></head>
      <body>
        <div class="p-novel__title">다중 페이지 소설</div>
        <div class="p-eplist__sublist">
          <a href="/n123/2/">2화</a>
        </div>
        <span class="c-pager__item--next is-disabled">次へ</span>
      </body>
    </html>
    """
    mock_resp2 = MagicMock()
    mock_resp2.status_code = 200
    mock_resp2.text = page2_html
    mock_resp2.apparent_encoding = "utf-8"
    mock_resp2.raise_for_status = MagicMock()

    mock_get.side_effect = [mock_resp1, mock_resp2]

    title, eps = fetch_toc_and_title("https://novel18.syosetu.com/n123/")
    assert title == "다중 페이지 소설"
    assert len(eps) == 2
    assert eps[0]["title"] == "1화"
    assert eps[1]["title"] == "2화"

    # 시나리오 B: 2페이지 다음 3페이지를 요청했으나 404가 발생했을 때 안전 종료
    mock_resp3_404 = MagicMock()
    mock_resp3_404.status_code = 404
    mock_resp3_404.raise_for_status.side_effect = requests.exceptions.HTTPError(response=mock_resp3_404)

    # 1페이지에서 a 태그로 2페이지 링크가 있고, 2페이지 요청 시 404 발생
    mock_get.side_effect = [mock_resp1, mock_resp3_404]

    title_b, eps_b = fetch_toc_and_title("https://novel18.syosetu.com/n123/")
    assert title_b == "다중 페이지 소설"
    assert len(eps_b) == 1
    assert eps_b[0]["title"] == "1화"


def test_raw_collector_long_title_ui_overflow_guards(client):
    """RAW NOVEL COLLECTOR 페이지에 긴 소설 제목 우측 오버플로우 방지 CSS/구조가 포함되는지 검증"""
    res = client.get("/raw_collector")
    assert res.status_code == 200
    html = res.text

    # 1. 전역 오버플로우 및 Flex/Select 축소 가드 확인
    assert "overflow-x: hidden;" in html
    assert "select.text-input" in html
    assert "text-overflow: ellipsis;" in html
    assert "min-width: 0;" in html
    assert "flex-shrink: 0;" in html

    # 2. 작품 제목 배지(#chipTitle / #novelTitleText), 소설 선택(#studioNovelSelect), 진행률 헤더 가드 확인
    assert "#chipTitle" in html
    assert "#novelTitleText" in html
    assert 'id="studioNovelSelect"' in html
    assert "flex: 1 1 0%; min-width: 0; width: 0; max-width: 100%;" in html
    assert "#progressEpisodeText" in html
    assert "#hdProgressEpText" in html
    assert "max-width: 0; width: 100%;" in html


def test_raw_collector_speed_tuning_and_session_keep_alive(client):
    """원문 수집기 권장 속도 설정(1.2초 · 30화 · 30초) 및 Session Keep-Alive 재사용 검증"""
    import inspect
    from server.routers.collector import StartRequest
    from server.services.collector_service import raw_collector

    # 1. StartRequest 및 RawCollectorRunner 기본값 확인
    req = StartRequest(url="https://ncode.syosetu.com/n1234/")
    assert req.delay_sec == 1.2
    assert req.batch_size == 30
    assert req.rest_sec == 30

    sig = inspect.signature(raw_collector.start_collection)
    assert sig.parameters["delay_sec"].default == 1.2
    assert sig.parameters["batch_size"].default == 30
    assert sig.parameters["rest_sec"].default == 30

    # 2. Session Keep-Alive 전달 시 session.get 사용 검증
    mock_session = MagicMock()
    mock_resp = MagicMock()
    mock_resp.text = """
    <html>
      <body>
        <div class="p-novel__title">제 1화 Keep-Alive</div>
        <div class="p-novel__body">
          <p id="L1">テスト本文です。</p>
        </div>
      </body>
    </html>
    """
    mock_resp.apparent_encoding = "utf-8"
    mock_resp.raise_for_status = MagicMock()
    mock_session.get.return_value = mock_resp

    ep_title, paragraphs = fetch_episode_paragraphs(
        "https://ncode.syosetu.com/n1234/1/",
        session=mock_session,
    )
    assert mock_session.get.called is True
    assert ep_title == "제 1화 Keep-Alive"
    assert len(paragraphs) == 1
    assert paragraphs[0]["text"] == "テスト本文です。"

    # 3. 대시보드 UI 정책 안내 문구 반영 확인
    res = client.get("/raw_collector")
    assert res.status_code == 200
    assert "1.2초 간격 · 30화마다 30초 쿨다운" in res.text
    assert "연속 30화 수집을 완료하여" in res.text


