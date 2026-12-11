"""Isolated unit tests for the Nano Banana 3 novel-illustration helper script."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import sqlite3
import sys
from pathlib import Path

import pytest
from PIL import Image

HELPER_PATH = (
    Path(__file__).resolve().parents[1]
    / ".agents"
    / "skills"
    / "novel-illustration"
    / "scripts"
    / "novel_scene_helper.py"
)

SPEC = importlib.util.spec_from_file_location("novel_scene_helper", HELPER_PATH)
assert SPEC and SPEC.loader
helper = importlib.util.module_from_spec(SPEC)
sys.modules["novel_scene_helper"] = helper
SPEC.loader.exec_module(helper)


def _make_png_bytes(width: int = 16, height: int = 9, color: tuple[int, int, int] = (40, 80, 140)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeHttpResp:
    def __init__(self, body: dict):
        self._raw = json.dumps(body, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _create_isolated_db(db_path: Path, with_illustrations: bool = True) -> None:
    """Create a small isolated SQLite DB matching LANOVEL translations schema."""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            CREATE TABLE translations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                url TEXT NOT NULL,
                pid TEXT,
                original TEXT NOT NULL,
                translated TEXT,
                timestamp INTEGER NOT NULL,
                folderName TEXT,
                title TEXT,
                toc_sort_order INTEGER
            )
            """
        )
        rows = [
            ("https://example.com/1", "p10", "orig3", "빗속에서 우산을 내밀었다", 102, "테스트 소설", "제1화 만남", 1),
            ("https://example.com/1", "p1", "orig1", "1화 첫 줄", 100, "테스트 소설", "제1화 만남", 1),
            ("https://example.com/1", "p2", "orig2", "창밖으로 비가 내렸다", 101, "테스트 소설", "제1화 만남", 1),
            ("https://example.com/1", "p15", "orig4", "1화 끝 줄", 103, "테스트 소설", "제1화 만남", 1),
            ("https://example.com/2", "p1", "orig5", "2화 첫 줄", 200, "테스트 소설", "제2화 밤", 2),
            ("https://example.com/2", "p5", "orig6", "", 201, "테스트 소설", "제2화 밤", 2),
        ]
        conn.executemany(
            """
            INSERT INTO translations (url, pid, original, translated, timestamp, folderName, title, toc_sort_order)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
        if with_illustrations:
            conn.execute(
                """
                CREATE TABLE novel_illustrations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter_url TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT INTO novel_illustrations (book_name, chapter_url) VALUES (?, ?)",
                ("테스트 소설", "https://example.com/1/"),
            )
        conn.commit()
    finally:
        conn.close()


def test_readonly_books_chapters_and_numeric_pid_scene_range(tmp_path: Path) -> None:
    """Verify read-only queries list books, chapter illustration counts, and numeric PID slices."""
    db_file = tmp_path / "isolated_novels.db"
    _create_isolated_db(db_file, with_illustrations=True)

    conn = helper.open_readonly_db(db_file)
    try:
        books = helper.list_books(conn, search="테스트")
        assert len(books) == 1
        assert books[0]["chapters"] == 2
        assert books[0]["sentences"] == 6

        chapters = helper.list_chapters(conn, "테스트 소설")
        assert [c["title"] for c in chapters] == ["제1화 만남", "제2화 밤"]
        assert [c["illustration_count"] for c in chapters] == [1, 0]

        scene = helper.extract_scene(
            conn,
            book="테스트 소설",
            chapter_query="1",
            pid_start="p2",
            pid_end="p10",
        )
        assert scene["lines"] == [
            {"pid": "p2", "text": "창밖으로 비가 내렸다"},
            {"pid": "p10", "text": "빗속에서 우산을 내밀었다"},
        ]

        ch2 = helper.extract_scene(conn, book="테스트 소설", chapter_query="제2화")
        assert ch2["lines"][1] == {"pid": "p5", "text": "orig6"}
    finally:
        conn.close()


def test_readonly_connection_blocks_writes(tmp_path: Path) -> None:
    """Ensure open_readonly_db rejects write operations at the SQLite level."""
    db_file = tmp_path / "isolated_ro.db"
    _create_isolated_db(db_file, with_illustrations=False)

    conn = helper.open_readonly_db(db_file)
    try:
        assert helper.list_chapters(conn, "테스트 소설")[0]["illustration_count"] == 0
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM translations")
    finally:
        conn.close()


def test_character_registry_save_merge_and_list(tmp_path: Path) -> None:
    """Verify saving, merging, and listing per-book character anchor sheets."""
    registry_path = tmp_path / "nested" / "characters_registry.json"

    saved = helper.save_character_anchor(
        book="테스트 소설",
        name="아오이",
        anchor="long glossy dark hair and composed deep blue eyes",
        outfit="neat blazer school uniform",
        ref_images=["ref1.png"],
        notes="첫 등록",
        registry_path=registry_path,
    )
    assert registry_path.is_file()
    assert saved["outfit"] == "neat blazer school uniform"

    updated = helper.save_character_anchor(
        book="테스트 소설",
        name="아오이",
        anchor="long glossy dark hair with soft bangs and deep blue eyes",
        notes="메모 갱신",
        registry_path=registry_path,
    )
    assert updated["outfit"] == "neat blazer school uniform"
    assert updated["ref_images"] == ["ref1.png"]
    assert updated["notes"] == "메모 갱신"

    helper.save_character_anchor(
        book="다른 소설",
        name="리나",
        anchor="silver-haired mage",
        registry_path=registry_path,
    )
    assert len(helper.list_character_anchors(book="테스트 소설", registry_path=registry_path)) == 1
    assert len(helper.list_character_anchors(registry_path=registry_path)) == 2


def test_compose_prompt_and_payload_validation(tmp_path: Path) -> None:
    """Verify character anchor merge, reference inlineData encoding, and input validation."""
    ref_img = tmp_path / "ref.png"
    ref_img.write_bytes(_make_png_bytes(8, 8))

    ratio, suffix = helper.resolve_aspect_ratio(preset="cover")
    assert ratio == "2:3"
    assert "negative space" in suffix

    composed = helper.compose_prompt(
        "Standing beneath cherry blossoms at dusk.",
        preset_suffix=suffix,
        character_entries=[{"name": "아오이", "anchor": "long dark hair", "outfit": "white cardigan", "negative": "glasses"}],
        negative="text, watermark",
    )
    assert "Consistent character appearance:" in composed
    assert "- 아오이: long dark hair; default outfit: white cardigan" in composed
    assert "Avoid including: glasses, text, watermark." in composed

    payload, summaries = helper.build_generate_payload(
        prompt_text=composed,
        aspect_ratio="16:9",
        image_size="2K",
        ref_images=[ref_img],
        thinking_level="medium",
    )
    assert payload["generationConfig"]["responseModalities"] == ["IMAGE"]
    assert payload["generationConfig"]["imageConfig"] == {"aspectRatio": "16:9", "imageSize": "2K"}
    assert payload["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "medium"}
    assert payload["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "image/png"
    assert summaries[0]["width"] == 8

    with pytest.raises(ValueError):
        helper.build_generate_payload(prompt_text="hi", aspect_ratio="16:9", image_size="16K")

    with pytest.raises(ValueError):
        helper.build_generate_payload(
            prompt_text="hi",
            aspect_ratio="16:9",
            ref_images=[ref_img] * (helper.MAX_REFERENCE_IMAGES + 1),
        )


def test_generate_illustration_dry_run_and_mock_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify dry-run skips network calls and successful response writes verified image + meta JSON."""
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=secret-test-token-value\n", encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    registry_path = tmp_path / "characters.json"
    ref_img = tmp_path / "char_ref.png"
    ref_img.write_bytes(_make_png_bytes(10, 10))
    helper.save_character_anchor(
        book="작품A",
        name="히로인",
        anchor="long black hair, gentle blue eyes",
        ref_images=[str(ref_img)],
        registry_path=registry_path,
    )

    dry = helper.generate_illustration(
        prompt="Wide sunset rain scene at a crosswalk.",
        book="작품A",
        preset="wide",
        image_size="2K",
        characters=["히로인"],
        use_char_refs=True,
        out_dir=tmp_path / "out",
        out_name="ch01_scene",
        dry_run=True,
        env_path=env_file,
        registry_path=registry_path,
    )
    assert dry["dry_run"] is True
    assert dry["aspect_ratio"] == "16:9"
    assert dry["image_size"] == "2K"
    assert len(dry["ref_images"]) == 1
    assert "secret-test-token-value" not in json.dumps(dry)

    captured_headers: dict[str, str] = {}
    captured_body: dict = {}
    png_bytes = _make_png_bytes(32, 18)

    def _fake_urlopen(req, timeout=180.0):
        captured_headers.update(dict(req.header_items()))
        captured_body.update(json.loads(req.data.decode("utf-8")))
        return _FakeHttpResp(
            {
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "inlineData": {
                                        "mimeType": "image/png",
                                        "data": base64.b64encode(png_bytes).decode("ascii"),
                                    }
                                }
                            ]
                        },
                    }
                ],
                "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 1680},
            }
        )

    monkeypatch.setattr(helper.urllib.request, "urlopen", _fake_urlopen)

    res = helper.generate_illustration(
        prompt="Wide sunset rain scene at a crosswalk.",
        book="작품A",
        preset="wide",
        image_size="2K",
        out_dir=tmp_path / "out",
        out_name="ch01_scene",
        env_path=env_file,
        registry_path=registry_path,
    )
    assert captured_headers.get("X-goog-api-key") == "secret-test-token-value"
    assert captured_body["generationConfig"]["imageConfig"] == {"aspectRatio": "16:9", "imageSize": "2K"}
    assert Path(res["image_path"]).is_file()
    assert Path(res["meta_path"]).is_file()
    assert (res["width"], res["height"]) == (32, 18)
    assert "secret-test-token-value" not in Path(res["meta_path"]).read_text(encoding="utf-8")


def test_extract_image_from_response_reports_safety_block() -> None:
    """Ensure blocked responses produce an actionable error message."""
    with pytest.raises(RuntimeError, match="blockReason=SAFETY"):
        helper._extract_image_from_response({"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(RuntimeError, match="finishReason=IMAGE_SAFETY"):
        helper._extract_image_from_response({"candidates": [{"finishReason": "IMAGE_SAFETY", "content": {"parts": []}}]})


def test_generate_illustration_reports_free_tier_zero_quota(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify HTTP 429 free_tier_requests limit: 0 emits a concise Korean billing guidance error."""
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=free-tier-key\n", encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    err_payload = b'{"error":{"code":429,"message":"metric: generate_content_free_tier_requests, limit: 0"}}'

    def _fake_urlopen(req, timeout=180.0):
        raise helper.urllib.error.HTTPError(
            req.full_url, 429, "Too Many Requests", {}, io.BytesIO(err_payload)
        )

    monkeypatch.setattr(helper.urllib.request, "urlopen", _fake_urlopen)
    with pytest.raises(RuntimeError, match="무료 티어 요청 한도가 0"):
        helper.generate_illustration(
            prompt="Quiet night scene.",
            preset="wide",
            image_size="2K",
            env_path=env_file,
        )


def test_check_environment_never_exposes_api_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify env-check masks credentials while reporting model and server status."""
    env_file = tmp_path / ".env"
    env_file.write_text("GEMINI_API_KEY=do-not-leak-me\n", encoding="utf-8")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def _fake_urlopen(req, timeout=10.0):
        url = req if isinstance(req, str) else req.full_url
        if "generativelanguage.googleapis.com" in url:
            return _FakeHttpResp(
                {
                    "displayName": "Nano Banana 3",
                    "version": "3.0",
                    "thinking": True,
                    "supportedGenerationMethods": ["generateContent"],
                }
            )
        return _FakeHttpResp([{"id": 1}, {"id": 2}])

    monkeypatch.setattr(helper.urllib.request, "urlopen", _fake_urlopen)
    report = helper.check_environment(env_path=env_file, drafts_dir=tmp_path, registry_path=tmp_path / "c.json")
    assert report["ready_to_generate"] is True
    assert report["ready_to_register"] is True
    assert report["lanovel"]["registered_count"] == 2
    assert "do-not-leak-me" not in json.dumps(report)


def test_register_illustration_builds_payload(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify register_illustration chooses source_path for loopback and base64 for remote."""
    img_path = tmp_path / "sample.png"
    img_path.write_bytes(_make_png_bytes(8, 8))
    captured: list[dict] = []

    def _fake_urlopen(req, timeout=30.0):
        captured.append(json.loads(req.data.decode("utf-8")))
        return _FakeHttpResp({"id": 11, "book_name": "작품A", "after_pid": "p10"})

    monkeypatch.setattr(helper.urllib.request, "urlopen", _fake_urlopen)

    res_local = helper.register_illustration(
        book="작품A",
        image_path=img_path,
        chapter_url="https://example.com/1",
        after_pid="p10",
        caption="빗속 우산 장면",
        server_url="http://127.0.0.1:8001",
    )
    assert res_local["id"] == 11
    assert captured[0]["source_path"] == str(img_path.resolve())
    assert "image_base64" not in captured[0]

    helper.register_illustration(
        book="작품A",
        image_path=img_path,
        chapter_url="https://example.com/1",
        after_pid="END",
        server_url="https://lanovel.tailscale.ts.net:8001",
    )
    assert "image_base64" in captured[1]
    assert "source_path" not in captured[1]
