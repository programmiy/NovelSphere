import io
import json
import os
import zipfile

from PIL import Image

import server.database as sdb
from server.models import BookActivity, BookTag, NovelIllustration, Tag, Translation
from server.services import glossary_context_service
from server.services.epub_builder_service import build_epub_bytes, render_novel_ruby_xhtml
from server.services.translation_engine import _build_translation_prompt
from server.settings import settings


def test_glossary_prompt_injection_and_hdtrans_sync(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    glossary_context_service.invalidate_cache()

    rules_data = {
        "테스트 소설": [
            {"id": "r1", "source": "悠", "target": "유우", "enabled": True, "description": "남주"},
            {"id": "r2", "source": "百合華", "target": "유리카", "enabled": True, "description": "여주"},
            {"id": "r3", "source": "미등장인물", "target": "없음", "enabled": True},
            {"id": "r4", "source": "비활성", "target": "무시", "enabled": False},
        ]
    }
    rules_path = os.path.join(tmp_path, "character_rules.json")
    with open(rules_path, "w", encoding="utf-8") as f:
        json.dump(rules_data, f, ensure_ascii=False)

    matched = glossary_context_service.extract_matching_glossary(
        "테스트 소설",
        ["「悠、おはよう」と百合華が言った。"],
    )
    sources = [m["source"] for m in matched]
    assert "悠" in sources
    assert "百合華" in sources
    assert "미등장인물" not in sources

    prompt = _build_translation_prompt(
        [{"id": "p1", "text": "「悠、おはよう」と百合華が言った。"}],
        glossary_entries=matched,
    )
    assert "CHARACTER & PROPER NOUN GLOSSARY" in prompt
    assert "悠 => 유우" in prompt
    assert "百合華 => 유리카" in prompt

    # hdTrans 사전 동기화 검증
    hd_user_dir = tmp_path / "hdtrans_user"
    hd_user_dir.mkdir(parents=True, exist_ok=True)
    sync_res = glossary_context_service.sync_hdtrans_names_dict(
        rules_data=rules_data,
        user_dir_override=str(hd_user_dir),
    )
    assert sync_res["synced"] is True
    assert sync_res["book_files"] == 1
    assert sync_res["global_entries"] == 3
    global_txt = (hd_user_dir / "names_lanovel_auto.txt").read_text(encoding="utf-8")
    assert "悠\t유우" in global_txt
    assert "비활성\t무시" not in global_txt


def test_epub_ruby_rendering_and_packaging(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))

    # 루비/방점/이스케이프 검증
    xhtml = render_novel_ruby_xhtml("｜유우《悠》와 <시스템> 그리고 강조(・) & 단어(・・)")
    assert "<ruby>유우<rp>(</rp><rt>悠</rt><rp>)</rp></ruby>" in xhtml
    assert "&lt;시스템&gt;" in xhtml
    assert "&amp;" in xhtml
    assert 'class="novel-bouten"' in xhtml

    # 테스트용 삽화 이미지 파일 생성
    illu_dir = tmp_path / "illustrations" / "b_test"
    illu_dir.mkdir(parents=True, exist_ok=True)
    illu_file = illu_dir / "scene1.png"
    img = Image.new("RGB", (64, 64), color=(120, 80, 40))
    img.save(illu_file, format="PNG")

    book_name = "EPUB 테스트 소설"
    ep1 = "https://kakuyomu.jp/works/777/episodes/1"
    ep2 = "https://kakuyomu.jp/works/777/episodes/2"

    def _cleanup_epub_book(session):
        session.query(NovelIllustration).filter(NovelIllustration.book_name == book_name).delete(synchronize_session=False)
        session.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
        session.query(BookActivity).filter(BookActivity.folderName == book_name).delete(synchronize_session=False)
        session.query(BookTag).filter(BookTag.book_folderName == book_name).delete(synchronize_session=False)

    db = sdb.SessionLocal()
    try:
        _cleanup_epub_book(db)
        db.add_all([
            Translation(url=ep1, pid="p1", original="第1話", translated="｜과잉 회복《엑세시브 힐》", timestamp=100, folderName=book_name, title="제1화", toc_sort_order=1),
            Translation(url=ep1, pid="p2", original="終わり", translated="끝이다.", timestamp=101, folderName=book_name, title="제1화", toc_sort_order=1),
            Translation(url=ep2, pid="p1", original="第2話", translated="두 번째 화.", timestamp=102, folderName=book_name, title="제2화", toc_sort_order=2),
            BookActivity(folderName=book_name, summary="이것은 테스트 시놉시스입니다."),
            NovelIllustration(
                book_name=book_name,
                chapter_url=ep1,
                chapter_title="제1화",
                after_pid="p1",
                sort_order=0,
                caption="1화 핵심 삽화",
                file_rel_path="b_test/scene1.png",
                mime_type="image/png",
                created_at=100,
                updated_at=100,
            ),
        ])
        db.commit()
    finally:
        db.close()

    try:
        epub_bytes, filename = build_epub_bytes(book_name, include_illustrations=True)
        assert filename == "EPUB 테스트 소설.epub"

        with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
            infos = zf.infolist()
            assert infos[0].filename == "mimetype"
            assert infos[0].compress_type == zipfile.ZIP_STORED
            assert zf.read("mimetype") == b"application/epub+zip"

            names = set(zf.namelist())
            assert "META-INF/container.xml" in names
            assert "OEBPS/content.opf" in names
            assert "OEBPS/nav.xhtml" in names
            assert "OEBPS/toc.ncx" in names
            assert "OEBPS/text/ch_0001.xhtml" in names
            assert "OEBPS/text/ch_0002.xhtml" in names

            ch1_xml = zf.read("OEBPS/text/ch_0001.xhtml").decode("utf-8")
            assert "<ruby>과잉 회복<rp>(</rp><rt>엑세시브 힐</rt><rp>)</rp></ruby>" in ch1_xml
            assert "<figure class=\"novel-illu\">" in ch1_xml
            assert "1화 핵심 삽화" in ch1_xml

        # 회차 범위 슬라이싱 검증 (2화만)
        slice_bytes, slice_name = build_epub_bytes(book_name, start_ep=2, end_ep=2)
        assert "(2-2화)" in slice_name
        with zipfile.ZipFile(io.BytesIO(slice_bytes), "r") as zf:
            names = set(zf.namelist())
            assert "OEBPS/text/ch_0001.xhtml" in names
            assert "OEBPS/text/ch_0002.xhtml" not in names

        # FastAPI EPUB 내보내기 엔드포인트 실제 응답 검증
        from urllib.parse import quote
        from fastapi.testclient import TestClient
        from server.server import app

        with TestClient(app) as client:
            res = client.get(f"/api/books/{quote(book_name)}/export/epub?include_illustrations=true")
            assert res.status_code == 200
            assert "application/epub+zip" in res.headers.get("content-type", "")
            with zipfile.ZipFile(io.BytesIO(res.content), "r") as zf:
                assert zf.infolist()[0].filename == "mimetype"
                assert zf.read("mimetype") == b"application/epub+zip"
    finally:
        cleanup_db = sdb.SessionLocal()
        try:
            _cleanup_epub_book(cleanup_db)
            cleanup_db.commit()
        finally:
            cleanup_db.close()
