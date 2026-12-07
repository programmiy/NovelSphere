import io
import json
import os
import zipfile
from urllib.parse import quote
import xml.etree.ElementTree as ET

from fastapi.testclient import TestClient
from PIL import Image

import server.database as sdb
from server.models import BookActivity, NovelIllustration, Translation
from server.server import app
from server.services.epub_builder_service import build_epub_bytes
from server.services.status_window_service import (
    compute_status_diff,
    detect_numeric_drift,
    detect_status_blocks,
)
from server.settings import settings

FIXTURE_PATH = os.path.join(
    os.path.dirname(__file__), "fixtures", "status_window_vectors.json"
)


def _load_vectors():
    with open(FIXTURE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def test_status_window_vectors_python_parity():
    data = _load_vectors()

    for case in data["block_cases"]:
        blocks = detect_status_blocks(case["rows"])
        expected = case["expected_blocks"]
        assert len(blocks) == len(expected), f"{case['name']}: got {len(blocks)} != {len(expected)}"
        for idx, (blk, exp) in enumerate(zip(blocks, expected, strict=True)):
            assert blk["framed"] == exp["framed"], f"{case['name']}[{idx}] framed"
            assert blk["kind"] == exp["kind"], f"{case['name']}[{idx}] kind"
            assert blk["entity_key"] == exp["entity_key"], f"{case['name']}[{idx}] entity_key"
            assert blk["start_pid"] == exp["start_pid"], f"{case['name']}[{idx}] start_pid"
            assert blk["end_pid"] == exp["end_pid"], f"{case['name']}[{idx}] end_pid"
            assert len(blk["rows"]) == exp["row_count"], f"{case['name']}[{idx}] row_count"
            if "chat_mode" in exp:
                assert blk.get("chat_mode") == exp["chat_mode"], f"{case['name']}[{idx}] chat_mode"
            for sk, sv in exp.get("expected_stats", {}).items():
                assert blk["stats_map"].get(sk) == sv, f"{case['name']}[{idx}] stat {sk}"
            for lk in exp.get("list_keys_subset", []):
                assert lk in blk["list_map"], f"{case['name']}[{idx}] list_key {lk}"

    for case in data["numeric_drift_cases"]:
        res = detect_numeric_drift(case["original"], case["translated"])
        assert res["has_drift"] == case["expected_has_drift"], case["name"]
        if "expected_original_numbers" in case:
            assert res["original_numbers"] == case["expected_original_numbers"], case["name"]
        if "expected_translated_numbers" in case:
            assert res["translated_numbers"] == case["expected_translated_numbers"], case["name"]

    for case in data["diff_cases"]:
        prev_blk = detect_status_blocks(case["prev_rows"])[0]
        curr_blk = detect_status_blocks(case["curr_rows"])[0]
        diff = compute_status_diff(prev_blk, curr_blk, prev_chapter_title="제1화", prev_chapter_index=0)
        assert diff["has_previous"] is True
        assert diff["has_changes"] == case["expected_has_changes"]
        entries_by_key = {e["key"]: e for e in diff["entries"]}
        for exp_e in case["expected_entries"]:
            got_e = entries_by_key[exp_e["key"]]
            assert got_e["kind"] == exp_e["kind"]
            assert got_e["prev"] == exp_e["prev"]
            assert got_e["curr"] == exp_e["curr"]
            assert got_e["direction"] == exp_e["direction"]
            if "delta" in exp_e:
                assert got_e["delta"] == exp_e["delta"]
        assert set(diff["added_skills"]) >= set(case.get("expected_added_skills", []))
        assert set(diff["removed_skills"]) >= set(case.get("expected_removed_skills", []))


def test_status_snapshots_spoiler_zero_and_same_chapter_diff():
    client = TestClient(app)
    book_name = "__status_hud_test_book__"
    ep1 = "https://kakuyomu.jp/works/88801/episodes/1"
    ep2 = "https://kakuyomu.jp/works/88801/episodes/2"
    ep3 = "https://kakuyomu.jp/works/88801/episodes/3"

    def _cleanup():
        with sdb.SessionLocal() as db:
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.query(BookActivity).filter(BookActivity.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        with sdb.SessionLocal() as db:
            rows = [
                # Ch1: 아렌 Lv.10 + 익명 상태창
                Translation(url=ep1, pid="p1", original="【ステータス】", translated="【스테이터스】", timestamp=100, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p2", original="名前：アレン", translated="이름: 아렌", timestamp=101, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p3", original="レベル：10", translated="레벨: 10", timestamp=102, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p4", original="スキル：鑑定", translated="스킬: 감정", timestamp=103, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p8", original="近くのスライムも見てみよう。", translated="근처의 슬라임도 살펴보자.", timestamp=103, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p10", original="種族：人間", translated="종족: 인간", timestamp=104, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p11", original="レベル：1", translated="레벨: 1", timestamp=105, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p12", original="職業：村人", translated="직업: 마을 주민", timestamp=106, folderName=book_name, title="제1화", toc_sort_order=1),
                # Ch2: 아렌 Lv.15 + 화염 마법 + 동일 화 내 엘리스 before/after + 익명 블록
                Translation(url=ep2, pid="p1", original="【ステータス】", translated="【스테이터스】", timestamp=200, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p2", original="名前：アレン", translated="이름: 아렌", timestamp=201, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p3", original="レベル：15", translated="레벨: 15", timestamp=202, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p4", original="スキル：鑑定、火炎魔法", translated="스킬: 감정, 화염 마법", timestamp=203, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p8", original="続いてエリスを確認した。", translated="이어서 엘리스를 확인했다.", timestamp=203, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p10", original="◆エリス（before）", translated="◆엘리스（before）", timestamp=204, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p11", original="種族：人間", translated="종족: 인간", timestamp=205, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p12", original="レベル：5", translated="레벨: 5", timestamp=206, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p20", original="◆エリス（after）", translated="◆엘리스（after）", timestamp=207, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p21", original="種族：猫獣人", translated="종족: 고양이 수인", timestamp=208, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p22", original="レベル：9", translated="레벨: 9", timestamp=209, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p25", original="ついでにスライムも鑑定した。", translated="겸사겸사 슬라임도 감정했다.", timestamp=209, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p30", original="種族：スライム", translated="종족: 슬라임", timestamp=210, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p31", original="レベル：3", translated="레벨: 3", timestamp=211, folderName=book_name, title="제2화", toc_sort_order=2),
                Translation(url=ep2, pid="p32", original="職業：無職", translated="직업: 백수", timestamp=212, folderName=book_name, title="제2화", toc_sort_order=2),
                # Ch3 (미래 회차 - 절대 누출 금지)
                Translation(url=ep3, pid="p1", original="【ステータス】", translated="【스테이터스】", timestamp=300, folderName=book_name, title="제3화", toc_sort_order=3),
                Translation(url=ep3, pid="p2", original="名前：アレン", translated="이름: 아렌", timestamp=301, folderName=book_name, title="제3화", toc_sort_order=3),
                Translation(url=ep3, pid="p3", original="レベル：99", translated="레벨: 99", timestamp=302, folderName=book_name, title="제3화", toc_sort_order=3),
                Translation(url=ep3, pid="p4", original="スキル：超越", translated="스킬: 초월", timestamp=303, folderName=book_name, title="제3화", toc_sort_order=3),
            ]
            db.add_all(rows)
            db.commit()

        # 1) Ch2 조회: 아렌 Ch1->Ch2 Diff, 엘리스 before->after 동일 화 Diff, 익명 블록은 매칭 안 됨
        res = client.get(f"/api/books/{quote(book_name)}/status-snapshots", params={"up_to_url": ep2, "chapter_only": "true"})
        assert res.status_code == 200
        payload = res.json()
        assert payload["target_chapter_index"] == 1
        blocks = payload["blocks"]
        assert len(blocks) == 4

        aren_blk = blocks[0]
        assert aren_blk["entity_key"] == "아렌"
        assert aren_blk["diff"]["has_previous"] is True
        assert aren_blk["diff"]["prev_chapter_title"] == "제1화"
        assert aren_blk["diff"]["entries"][0]["delta"] == 5
        assert aren_blk["diff"]["added_skills"] == ["화염 마법"]

        elise_after = blocks[2]
        assert elise_after["entity_key"] == "엘리스"
        assert elise_after["diff"]["has_previous"] is True
        assert "동일 회차 이전" in elise_after["diff"]["prev_chapter_title"]
        assert any(e["key"] == "레벨" and e["delta"] == 4 for e in elise_after["diff"]["entries"])

        anon_blk = blocks[3]
        assert anon_blk["entity_key"] == ""
        assert anon_blk["diff"]["has_previous"] is False

        # 2) 스포일러-제로: chapter_only=false여도 Ch3(Lv.99 / 초월)는 절대 포함되지 않아야 함
        res_tl = client.get(f"/api/books/{quote(book_name)}/status-snapshots", params={"up_to_url": ep2, "chapter_only": "false"})
        assert res_tl.status_code == 200
        tl_dump = json.dumps(res_tl.json(), ensure_ascii=False)
        assert "초월" not in tl_dump
        assert "99" not in tl_dump

        # 3) 존재하지 않는 URL 전달 시 미래 회차 누출 없이 빈 결과
        res_miss = client.get(f"/api/books/{quote(book_name)}/status-snapshots", params={"up_to_url": "https://kakuyomu.jp/works/88801/episodes/999"})
        assert res_miss.status_code == 200
        assert res_miss.json()["blocks"] == []
    finally:
        _cleanup()


def test_epub_status_hud_card_and_embedded_illustration_preservation(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    illu_dir = tmp_path / "illustrations" / "b_hud"
    illu_dir.mkdir(parents=True, exist_ok=True)
    illu_file = illu_dir / "hud_scene.png"
    Image.new("RGB", (64, 64), color=(50, 90, 140)).save(illu_file, format="PNG")

    book_name = "__epub_status_hud_test__"
    ep1 = "https://kakuyomu.jp/works/88802/episodes/1"

    def _cleanup():
        with sdb.SessionLocal() as db:
            db.query(NovelIllustration).filter(NovelIllustration.book_name == book_name).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        with sdb.SessionLocal() as db:
            db.add_all([
                Translation(url=ep1, pid="p1", original="＝＝＝＝＝＝", translated="＝＝＝＝＝＝", timestamp=100, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p2", original="【ステータス】", translated="【스테이터스】", timestamp=101, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p3", original="名前：｜蒼《아오이》", translated="이름: ｜아오이《蒼》", timestamp=102, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p4", original="レベル：12", translated="레벨: 12", timestamp=103, folderName=book_name, title="제1화", toc_sort_order=1),
                Translation(url=ep1, pid="p5", original="＝＝＝＝＝＝", translated="＝＝＝＝＝＝", timestamp=104, folderName=book_name, title="제1화", toc_sort_order=1),
                NovelIllustration(
                    book_name=book_name,
                    chapter_url=ep1,
                    chapter_title="제1화",
                    after_pid="p3",  # 상태창 블록 내부 PID에 삽화 연결 -> 유실 없이 블록 직후 출력되어야 함
                    sort_order=0,
                    caption="상태창 내부 삽입 삽화",
                    file_rel_path="b_hud/hud_scene.png",
                    mime_type="image/png",
                    created_at=100,
                    updated_at=100,
                ),
            ])
            db.commit()

        epub_hud_bytes, _ = build_epub_bytes(book_name, include_illustrations=True, include_original=True, format_status_hud=True)
        with zipfile.ZipFile(io.BytesIO(epub_hud_bytes), "r") as zf:
            ch_xhtml = zf.read("OEBPS/text/ch_0001.xhtml").decode("utf-8")
            assert 'class="status-hud-card status-hud-status"' in ch_xhtml
            assert "<ruby>아오이<rp>(</rp><rt>蒼</rt><rp>)</rp></ruby>" in ch_xhtml
            assert 'class="novel-illu"' in ch_xhtml
            assert "상태창 내부 삽입 삽화" in ch_xhtml
            # XML well-formed 검사
            ET.fromstring(ch_xhtml)

        epub_plain_bytes, _ = build_epub_bytes(book_name, include_illustrations=True, format_status_hud=False)
        with zipfile.ZipFile(io.BytesIO(epub_plain_bytes), "r") as zf:
            plain_xhtml = zf.read("OEBPS/text/ch_0001.xhtml").decode("utf-8")
            assert "status-hud-card" not in plain_xhtml
            assert 'class="novel-para"' in plain_xhtml
            ET.fromstring(plain_xhtml)

        client = TestClient(app)
        resp = client.get(f"/api/books/{quote(book_name)}/export/epub", params={"format_status_hud": "true"})
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "application/epub+zip"
    finally:
        _cleanup()


def test_hud_extension_types_excluded_from_status_diff_and_epub_xhtml5_valid(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    client = TestClient(app)
    book_name = "__hud_ext_book__"
    ep1 = "https://kakuyomu.jp/works/88809/episodes/1"
    ep2 = "https://kakuyomu.jp/works/88809/episodes/2"

    def _cleanup():
        with sdb.SessionLocal() as db:
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.query(BookActivity).filter(BookActivity.folderName == book_name).delete(synchronize_session=False)
            db.commit()

    _cleanup()
    try:
        rows = [
            # Ep1: 아렌 Lv.10
            Translation(url=ep1, pid="p1", original="【ステータス】", translated="【스테이터스】", timestamp=100, folderName=book_name, title="제1화", toc_sort_order=1),
            Translation(url=ep1, pid="p2", original="名前：アレン", translated="이름: 아렌", timestamp=101, folderName=book_name, title="제1화", toc_sort_order=1),
            Translation(url=ep1, pid="p3", original="レベル：10", translated="레벨: 10", timestamp=102, folderName=book_name, title="제1화", toc_sort_order=1),
            # Ep2: Quest + Thread + Chat + Letter + 아렌 Lv.12
            Translation(url=ep2, pid="p1", original="【クエスト：薬草採取】", translated="【퀘스트: 약초 채집】", timestamp=200, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p2", original="依頼人：ギルド", translated="의뢰인: 길드", timestamp=201, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p3", original="報酬：銀貨5枚", translated="보상: 은화 5닢", timestamp=202, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p10", original="1：名無しの冒険者", translated="1: 이름 없는 모험가", timestamp=203, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p11", original="昨日の魔王見た？", translated="어제 마왕 봤냐?", timestamp=204, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p12", original="2：名無しの冒険者", translated="2: 이름 없는 모험가", timestamp=205, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p13", original=">>1 見た。最強だった", translated=">>1 봤다. 최강이었어", timestamp=206, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p20", original="《リナ》", translated="《리나》", timestamp=207, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p21", original="『今どこ？』16:17", translated="『지금 어디야?』16:17", timestamp=208, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p22", original="《カイン》", translated="《카인》", timestamp=208, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p23", original="『王都の門前だ』16:18", translated="『왕도 문 앞이야』16:18", timestamp=208, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p30", original="----------------", translated="----------------", timestamp=209, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p31", original="【書簡】", translated="【서한】", timestamp=210, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p32", original="明日の正午に王城へ参集せよ。", translated="내일 정오에 왕성으로 소집하라.", timestamp=211, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p33", original="遅参は許さぬ。", translated="지각은 용서치 않는다.", timestamp=211, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p34", original="----------------", translated="----------------", timestamp=212, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p40", original="【ステータス】", translated="【스테이터스】", timestamp=213, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p41", original="名前：アレン", translated="이름: 아렌", timestamp=214, folderName=book_name, title="제2화", toc_sort_order=2),
            Translation(url=ep2, pid="p42", original="レベル：12", translated="레벨: 12", timestamp=215, folderName=book_name, title="제2화", toc_sort_order=2),
        ]
        ep2_raw_rows = [{"pid": r.pid, "original": r.original, "translated": r.translated} for r in rows[3:]]
        with sdb.SessionLocal() as db:
            db.add_all(rows)
            db.commit()

        # 1) 파서 직접 확인: 확장 HUD 4종 모두 entity_key == ""
        blocks = detect_status_blocks(ep2_raw_rows)
        kinds = [b["kind"] for b in blocks]
        assert kinds == ["quest", "thread", "chat", "letter", "status"]
        for b in blocks[:4]:
            assert b["entity_key"] == ""

        # 2) status-snapshots Diff 간섭 배제 확인 (아렌 Lv.10 -> Lv.12 정상 delta=2)
        res = client.get(f"/api/books/{quote(book_name)}/status-snapshots", params={"up_to_url": ep2, "chapter_only": "true"})
        assert res.status_code == 200
        snap_blocks = res.json()["blocks"]
        aren_blocks = [b for b in snap_blocks if b["entity_key"] == "아렌"]
        assert len(aren_blocks) == 1
        assert aren_blocks[0]["diff"]["has_previous"] is True
        assert aren_blocks[0]["diff"]["entries"][0]["delta"] == 2
        for b in snap_blocks:
            if b["kind"] in ("quest", "thread", "chat", "letter"):
                assert b["entity_key"] == ""
                assert b["diff"]["has_previous"] is False

        # 3) EPUB 3.0 확장 카드 4종 XHTML5 strict 파싱 무결성 확인
        epub_bytes, _ = build_epub_bytes(book_name, include_illustrations=False, include_original=False, format_status_hud=True)
        with zipfile.ZipFile(io.BytesIO(epub_bytes), "r") as zf:
            ch2_xhtml = zf.read("OEBPS/text/ch_0002.xhtml").decode("utf-8")
            assert "status-hud-quest" in ch2_xhtml
            assert "status-hud-thread" in ch2_xhtml
            assert "status-hud-chat" in ch2_xhtml
            assert "status-hud-letter" in ch2_xhtml
            assert "status-hud-status" in ch2_xhtml
            ET.fromstring(ch2_xhtml)
    finally:
        _cleanup()
