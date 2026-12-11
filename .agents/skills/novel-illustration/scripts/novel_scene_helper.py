"""Read-only LANOVEL novel scene lookup and Gemini Nano Banana 3 illustration CLI.

Strictly opens SQLite databases in read-only URI mode (?mode=ro) with
PRAGMA query_only = ON so production databases are never locked or modified.
Calls the Gemini Developer API REST endpoint (generateContent) using stdlib
urllib plus Pillow so no extra image SDK dependency is required.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

REPO_ROOT = Path(__file__).resolve().parents[4]
DEFAULT_ENV_PATH = REPO_ROOT / ".env"
DEFAULT_DB_PATH = REPO_ROOT / "server" / "translations.db"
DEFAULT_LANOVEL_URL = "http://127.0.0.1:8001"
DEFAULT_ILLUSTRATIONS_ROOT = REPO_ROOT / "server" / "data" / "illustrations"
DEFAULT_DRAFTS_DIR = DEFAULT_ILLUSTRATIONS_ROOT / "_drafts"
DEFAULT_CHARACTERS_PATH = DEFAULT_ILLUSTRATIONS_ROOT / "characters_registry.json"

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-nano-banana-3"
DEFAULT_IMAGE_SIZE = "1K"
DEFAULT_PRESET = "illust"
MAX_REFERENCE_IMAGES = 14
MAX_REFERENCE_BYTES = 20 * 1024 * 1024

ASPECT_PRESETS: dict[str, dict[str, str]] = {
    "illust": {
        "aspect_ratio": "3:4",
        "suffix": "",
        "description": "기본 라노벨 인라인 삽화 (세로 3:4)",
    },
    "wide": {
        "aspect_ratio": "16:9",
        "suffix": "",
        "description": "배경·2인 구도·시네마틱 와이드 컷 (가로 16:9)",
    },
    "tall": {
        "aspect_ratio": "2:3",
        "suffix": "",
        "description": "전신·포스터 세로 컷 (세로 2:3)",
    },
    "classic": {
        "aspect_ratio": "4:3",
        "suffix": "",
        "description": "실내 대화·균형형 가로 컷 (가로 4:3)",
    },
    "square": {
        "aspect_ratio": "1:1",
        "suffix": "",
        "description": "클로즈업·프로필·썸네일 (정사각 1:1)",
    },
    "vertical": {
        "aspect_ratio": "9:16",
        "suffix": "",
        "description": "모바일 전체화면 세로 컷 (세로 9:16)",
    },
    "cinematic": {
        "aspect_ratio": "21:9",
        "suffix": "",
        "description": "초광각 풍경·파노라마 컷 (가로 21:9)",
    },
    "cover": {
        "aspect_ratio": "2:3",
        "suffix": "Leave clean uncluttered negative space in the upper third for book title placement, with no text or typography.",
        "description": "표지형 키 비주얼 (세로 2:3, 상단 여백)",
    },
}

SUPPORTED_IMAGE_SIZES = ("1K", "2K", "4K", "8K")
SUPPORTED_THINKING_LEVELS = ("minimal", "medium", "high")
ESTIMATED_IMAGE_COST_USD: dict[str, float] = {
    "1K": 0.0336,
    "2K": 0.0504,
    "4K": 0.1130,
    "8K": 0.3402,
}

_FORMAT_META: dict[str, tuple[str, str]] = {
    "PNG": (".png", "image/png"),
    "JPEG": (".jpg", "image/jpeg"),
    "WEBP": (".webp", "image/webp"),
}
_ASPECT_RE = re.compile(r"^[1-9]\d?:[1-9]\d?$")
_PID_NUM_RE = re.compile(r"^[a-zA-Z]+(\d+)$")


def book_dir_slug(book_name: str) -> str:
    """Match server/services/illustration_service.py directory slug format."""
    digest = hashlib.sha1((book_name or "").encode("utf-8")).hexdigest()[:12]
    return f"b_{digest}"


def _parse_env_file(env_path: Path) -> dict[str, str]:
    """Read key=value entries from a dotenv file without mutating os.environ."""
    if not env_path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        cleaned = value.strip()
        if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ("'", '"'):
            cleaned = cleaned[1:-1]
        values[key.strip()] = cleaned
    return values


def load_gemini_api_key(env_path: Path = DEFAULT_ENV_PATH) -> str:
    """Resolve GEMINI_API_KEY from process env first, then the workspace .env file."""
    from_env = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if from_env:
        return from_env
    return (_parse_env_file(env_path).get("GEMINI_API_KEY") or "").strip()


def open_readonly_db(db_path: Path) -> sqlite3.Connection:
    """Open an SQLite database strictly in read-only URI mode with query_only enabled."""
    resolved = db_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"데이터베이스 파일을 찾을 수 없습니다: {resolved}")
    uri = f"{resolved.as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def list_books(conn: sqlite3.Connection, search: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """Return available books with chapter and sentence counts."""
    params: list[Any] = []
    where = "WHERE folderName IS NOT NULL AND folderName != ''"
    if search.strip():
        where += " AND folderName LIKE ?"
        params.append(f"%{search.strip()}%")
    params.append(limit)
    rows = conn.execute(
        f"""
        SELECT
            folderName AS book,
            COUNT(DISTINCT url) AS chapters,
            COUNT(*) AS sentences,
            SUM(CASE WHEN translated IS NOT NULL AND translated != '' THEN 1 ELSE 0 END) AS translated_count
        FROM translations
        {where}
        GROUP BY folderName
        ORDER BY MAX(timestamp) DESC
        LIMIT ?
        """,
        params,
    ).fetchall()
    return [dict(row) for row in rows]


def list_chapters(conn: sqlite3.Connection, book: str, limit: int = 200) -> list[dict[str, Any]]:
    """Return chapters of a book ordered by TOC sort order then insertion order."""
    rows = conn.execute(
        """
        SELECT
            url,
            COALESCE(NULLIF(MAX(title), ''), url) AS title,
            COUNT(*) AS sentences,
            MIN(COALESCE(toc_sort_order, 999999)) AS sort_order
        FROM translations
        WHERE folderName = ?
        GROUP BY url
        ORDER BY sort_order ASC, MIN(id) ASC
        LIMIT ?
        """,
        (book, limit),
    ).fetchall()

    counts_by_url: dict[str, int] = {}
    if _table_exists(conn, "novel_illustrations"):
        illu_rows = conn.execute(
            "SELECT chapter_url FROM novel_illustrations WHERE book_name = ?",
            (book,),
        ).fetchall()
        for row in illu_rows:
            key = (row["chapter_url"] or "").rstrip("/")
            if key:
                counts_by_url[key] = counts_by_url.get(key, 0) + 1

    return [
        {
            "index": idx,
            "title": row["title"],
            "url": row["url"],
            "sentences": row["sentences"],
            "illustration_count": counts_by_url.get((row["url"] or "").rstrip("/"), 0),
        }
        for idx, row in enumerate(rows, start=1)
    ]


def _pid_matches_bound(pid_value: str | None, target: str) -> bool:
    """Compare PID tokens case-insensitively with exact string match."""
    return (pid_value or "").strip().lower() == target.strip().lower()


def _pid_sort_key(row: sqlite3.Row) -> tuple[int, int, int]:
    """Order p1/L1 tokens numerically first, preserving row id order as tiebreaker."""
    pid = (row["pid"] or "").strip()
    match = _PID_NUM_RE.match(pid)
    if match:
        return (0, int(match.group(1)), int(row["id"]))
    return (1, 999999, int(row["id"]))


def extract_scene(
    conn: sqlite3.Connection,
    book: str,
    chapter_query: str = "",
    url: str = "",
    pid_start: str = "",
    pid_end: str = "",
    limit: int = 150,
) -> dict[str, Any]:
    """Extract ordered [pid] lines from a specific novel chapter."""
    target_url = url.strip()
    target_title = ""

    if not target_url:
        chapters = list_chapters(conn, book, limit=2000)
        if not chapters:
            raise ValueError(f"소설 '{book}'의 회차를 찾지 못했습니다.")

        q = chapter_query.strip()
        if not q:
            chosen = chapters[0]
        elif q.isdigit():
            idx = int(q)
            if idx < 1 or idx > len(chapters):
                raise ValueError(f"회차 번호 {idx}가 범위를 벗어났습니다 (1~{len(chapters)}).")
            chosen = chapters[idx - 1]
        else:
            q_lower = q.lower()
            exact = [c for c in chapters if c["title"].lower() == q_lower]
            partial = [c for c in chapters if q_lower in c["title"].lower()]
            matches = exact or partial
            if not matches:
                raise ValueError(f"제목 '{q}'와 일치하는 회차를 찾지 못했습니다.")
            chosen = matches[0]
        target_url = chosen["url"]
        target_title = chosen["title"]

    rows = conn.execute(
        """
        SELECT id, pid, original, translated, title
        FROM translations
        WHERE folderName = ? AND url = ?
        ORDER BY id ASC
        """,
        (book, target_url),
    ).fetchall()

    if not rows:
        raise ValueError(f"소설 '{book}' / URL '{target_url}'에 문장이 없습니다.")

    ordered_rows = sorted(rows, key=_pid_sort_key)

    if not target_title:
        target_title = next((r["title"] for r in ordered_rows if r["title"]), target_url)

    lines: list[dict[str, str]] = []
    started = not bool(pid_start.strip())
    for row in ordered_rows:
        pid = (row["pid"] or "").strip()
        if not started:
            if _pid_matches_bound(pid, pid_start):
                started = True
            else:
                continue

        text = (row["translated"] or "").strip() or (row["original"] or "").strip()
        if text:
            lines.append({"pid": pid, "text": text})

        if pid_end.strip() and _pid_matches_bound(pid, pid_end):
            break
        if len(lines) >= limit:
            break

    return {
        "book": book,
        "title": target_title,
        "url": target_url,
        "line_count": len(lines),
        "lines": lines,
    }


def check_gemini_model(
    model: str = DEFAULT_MODEL,
    env_path: Path = DEFAULT_ENV_PATH,
    timeout_sec: float = 10.0,
) -> dict[str, Any]:
    """Verify GEMINI_API_KEY presence and fetch target model metadata (never returns the key)."""
    api_key = load_gemini_api_key(env_path)
    clean_model = model.strip().removeprefix("models/")
    if not api_key:
        return {
            "api_key_configured": False,
            "available": False,
            "model": clean_model,
            "error": f"GEMINI_API_KEY가 환경 변수 또는 {env_path}에 설정되어 있지 않습니다.",
        }

    url = f"{GEMINI_API_BASE}/models/{urllib.parse.quote(clean_model, safe='')}"
    req = urllib.request.Request(url, headers={"x-goog-api-key": api_key}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        return {
            "api_key_configured": True,
            "available": False,
            "model": clean_model,
            "error": f"HTTP {exc.code}: {body}",
        }
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {
            "api_key_configured": True,
            "available": False,
            "model": clean_model,
            "error": str(exc),
        }

    methods = meta.get("supportedGenerationMethods") or []
    return {
        "api_key_configured": True,
        "available": "generateContent" in methods,
        "model": clean_model,
        "display_name": meta.get("displayName", ""),
        "version": meta.get("version", ""),
        "thinking": bool(meta.get("thinking", False)),
        "supported_methods": methods,
    }


def check_lanovel_server(server_url: str = DEFAULT_LANOVEL_URL, timeout_sec: float = 5.0) -> dict[str, Any]:
    """Check whether the LANOVEL FastAPI illustration endpoint is reachable."""
    base = server_url.rstrip("/")
    try:
        with urllib.request.urlopen(f"{base}/api/illustrations", timeout=timeout_sec) as resp:
            items = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"up": False, "server_url": base, "error": str(exc)}
    return {
        "up": True,
        "server_url": base,
        "registered_count": len(items) if isinstance(items, list) else None,
    }


def check_environment(
    *,
    model: str = DEFAULT_MODEL,
    lanovel_url: str = DEFAULT_LANOVEL_URL,
    env_path: Path = DEFAULT_ENV_PATH,
    drafts_dir: Path = DEFAULT_DRAFTS_DIR,
    registry_path: Path = DEFAULT_CHARACTERS_PATH,
) -> dict[str, Any]:
    """Check Gemini Nano Banana 3 API access, LANOVEL server health, and storage paths."""
    gemini = check_gemini_model(model=model, env_path=env_path)
    lanovel = check_lanovel_server(server_url=lanovel_url)
    return {
        "gemini": gemini,
        "lanovel": lanovel,
        "paths": {
            "drafts_dir": str(drafts_dir),
            "drafts_exists": drafts_dir.is_dir(),
            "characters_registry": str(registry_path),
            "characters_registry_exists": registry_path.is_file(),
        },
        "ready_to_generate": bool(gemini.get("available")),
        "ready_to_register": bool(lanovel.get("up")),
    }


def resolve_aspect_ratio(preset: str = DEFAULT_PRESET, aspect_ratio: str = "") -> tuple[str, str]:
    """Resolve final aspect ratio and optional preset prompt suffix."""
    preset_key = (preset or DEFAULT_PRESET).strip().lower()
    if preset_key not in ASPECT_PRESETS:
        raise ValueError(f"지원하지 않는 프리셋입니다: {preset_key} (허용: {', '.join(ASPECT_PRESETS)})")
    preset_meta = ASPECT_PRESETS[preset_key]
    override = (aspect_ratio or "").strip()
    if override:
        if not _ASPECT_RE.match(override):
            raise ValueError(f"유효하지 않은 aspect_ratio 형식입니다: {override} (예: 16:9, 3:4)")
        return override, preset_meta["suffix"]
    return preset_meta["aspect_ratio"], preset_meta["suffix"]


def compose_prompt(
    prompt: str,
    *,
    preset_suffix: str = "",
    character_entries: list[dict[str, Any]] | None = None,
    negative: str = "",
) -> str:
    """Compose a descriptive Nano Banana 3 prompt with optional character anchors and avoid clause."""
    base_prompt = (prompt or "").strip()
    if not base_prompt:
        raise ValueError("생성 프롬프트(--prompt 또는 --prompt-file)는 비어 있을 수 없습니다.")

    sections: list[str] = []
    avoid_items: list[str] = []

    if character_entries:
        char_lines: list[str] = []
        for entry in character_entries:
            name = (entry.get("name") or "").strip()
            anchor = (entry.get("anchor") or "").strip()
            outfit = (entry.get("outfit") or "").strip()
            char_neg = (entry.get("negative") or "").strip()
            desc = anchor
            if outfit:
                desc = f"{desc}; default outfit: {outfit}" if desc else f"default outfit: {outfit}"
            if desc:
                char_lines.append(f"- {name}: {desc}" if name else f"- {desc}")
            if char_neg:
                avoid_items.append(char_neg)
        if char_lines:
            sections.append("Consistent character appearance:\n" + "\n".join(char_lines))

    sections.append(base_prompt)

    if preset_suffix.strip():
        sections.append(preset_suffix.strip())

    if negative.strip():
        avoid_items.append(negative.strip())
    if avoid_items:
        sections.append("Avoid including: " + ", ".join(avoid_items) + ".")

    return "\n\n".join(sections)


def _encode_reference_image(path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Validate and base64-encode a local PNG/JPEG/WEBP reference image for inlineData."""
    resolved = path.expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"참조 이미지 파일을 찾을 수 없습니다: {resolved}")
    raw = resolved.read_bytes()
    if not raw:
        raise ValueError(f"참조 이미지가 비어 있습니다: {resolved}")
    if len(raw) > MAX_REFERENCE_BYTES:
        raise ValueError(f"참조 이미지 크기가 20MB 제한을 초과했습니다: {resolved}")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise ValueError(f"손상되었거나 지원하지 않는 참조 이미지입니다 ({resolved}): {exc}") from exc
    if fmt not in _FORMAT_META:
        raise ValueError(f"지원하지 않는 참조 이미지 형식입니다: {fmt} (PNG/JPEG/WEBP만 허용)")
    _, mime_type = _FORMAT_META[fmt]
    part = {
        "inlineData": {
            "mimeType": mime_type,
            "data": base64.b64encode(raw).decode("ascii"),
        }
    }
    summary = {
        "path": str(resolved),
        "mime_type": mime_type,
        "width": int(width),
        "height": int(height),
        "bytes": len(raw),
    }
    return part, summary


def build_generate_payload(
    *,
    prompt_text: str,
    aspect_ratio: str,
    image_size: str = DEFAULT_IMAGE_SIZE,
    ref_images: list[Path] | None = None,
    thinking_level: str | None = None,
    include_text: bool = False,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Build the Gemini generateContent JSON request payload and reference metadata summary."""
    size_norm = (image_size or DEFAULT_IMAGE_SIZE).strip().upper()
    if size_norm not in SUPPORTED_IMAGE_SIZES:
        raise ValueError(f"지원하지 않는 해상도 등급입니다: {size_norm} (허용: {', '.join(SUPPORTED_IMAGE_SIZES)})")
    if not _ASPECT_RE.match(aspect_ratio):
        raise ValueError(f"유효하지 않은 aspect_ratio 형식입니다: {aspect_ratio}")

    refs = list(ref_images or [])
    if len(refs) > MAX_REFERENCE_IMAGES:
        raise ValueError(f"참조 이미지는 최대 {MAX_REFERENCE_IMAGES}장까지 첨부할 수 있습니다 (현재 {len(refs)}장).")

    parts: list[dict[str, Any]] = []
    ref_summaries: list[dict[str, Any]] = []
    for ref_path in refs:
        part, summary = _encode_reference_image(ref_path)
        parts.append(part)
        ref_summaries.append(summary)
    parts.append({"text": prompt_text})

    gen_config: dict[str, Any] = {
        "responseModalities": ["TEXT", "IMAGE"] if include_text else ["IMAGE"],
        "imageConfig": {
            "aspectRatio": aspect_ratio,
            "imageSize": size_norm,
        },
    }
    if thinking_level:
        level_norm = thinking_level.strip().lower()
        if level_norm not in SUPPORTED_THINKING_LEVELS:
            raise ValueError(
                f"지원하지 않는 thinking_level입니다: {level_norm} (허용: {', '.join(SUPPORTED_THINKING_LEVELS)})"
            )
        gen_config["thinkingConfig"] = {"thinkingLevel": level_norm}

    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": gen_config,
    }
    return payload, ref_summaries


def _extract_image_from_response(response_data: dict[str, Any]) -> tuple[bytes, list[str]]:
    """Extract the first generated image blob and any text notes from generateContent response."""
    prompt_feedback = response_data.get("promptFeedback") or {}
    block_reason = prompt_feedback.get("blockReason")
    if block_reason:
        raise RuntimeError(f"프롬프트가 Gemini 안전/정책 필터에 의해 차단되었습니다 (blockReason={block_reason}).")

    candidates = response_data.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini 응답에 candidates가 비어 있습니다.")

    image_bytes: bytes | None = None
    notes: list[str] = []
    finish_reasons: list[str] = []

    for candidate in candidates:
        finish = candidate.get("finishReason")
        if finish:
            finish_reasons.append(str(finish))
        parts = ((candidate.get("content") or {}).get("parts")) or []
        for part in parts:
            if not isinstance(part, dict):
                continue
            if part.get("thought"):
                continue
            text_val = part.get("text")
            if isinstance(text_val, str) and text_val.strip():
                notes.append(text_val.strip())
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and image_bytes is None and inline.get("data"):
                image_bytes = base64.b64decode(inline["data"])

    if image_bytes is None:
        reasons_txt = ", ".join(finish_reasons) if finish_reasons else "UNKNOWN"
        notes_txt = f" | model_text={' / '.join(notes)}" if notes else ""
        raise RuntimeError(f"응답에 생성된 이미지가 없습니다 (finishReason={reasons_txt}){notes_txt}")

    return image_bytes, notes


def _sanitize_filename_stem(name: str) -> str:
    cleaned = re.sub(r"[^0-9A-Za-z가-힣._-]+", "_", (name or "").strip()).strip("._-")
    return cleaned[:80] or f"illu_{int(time.time())}"


def _resolve_character_entries(
    book: str,
    character_names: list[str] | None,
    registry_path: Path,
) -> list[dict[str, Any]]:
    names = [n.strip() for n in (character_names or []) if n and n.strip()]
    if not names:
        return []
    if not book.strip():
        raise ValueError("--character 옵션을 사용하려면 --book을 함께 지정해야 합니다.")
    saved = list_character_anchors(book=book, registry_path=registry_path)
    by_name = {item["name"]: item for item in saved}
    missing = [n for n in names if n not in by_name]
    if missing:
        raise ValueError(f"레지스트리에 없는 캐릭터입니다 ({book}): {', '.join(missing)}")
    return [by_name[n] for n in names]


def generate_illustration(
    *,
    prompt: str,
    book: str = "",
    model: str = DEFAULT_MODEL,
    preset: str = DEFAULT_PRESET,
    aspect_ratio: str = "",
    image_size: str = DEFAULT_IMAGE_SIZE,
    negative: str = "",
    characters: list[str] | None = None,
    use_char_refs: bool = False,
    ref_images: list[Path] | None = None,
    thinking_level: str | None = None,
    include_text: bool = False,
    out_dir: Path | None = None,
    out_name: str = "",
    dry_run: bool = False,
    env_path: Path = DEFAULT_ENV_PATH,
    registry_path: Path = DEFAULT_CHARACTERS_PATH,
    timeout_sec: float = 180.0,
) -> dict[str, Any]:
    """Generate a single novel illustration with Gemini Nano Banana 3 and save PNG + metadata JSON."""
    clean_model = model.strip().removeprefix("models/")
    final_ratio, preset_suffix = resolve_aspect_ratio(preset=preset, aspect_ratio=aspect_ratio)
    size_norm = (image_size or DEFAULT_IMAGE_SIZE).strip().upper()
    char_entries = _resolve_character_entries(book, characters, registry_path)
    final_prompt = compose_prompt(
        prompt,
        preset_suffix=preset_suffix,
        character_entries=char_entries,
        negative=negative,
    )

    merged_refs: list[Path] = []
    seen_refs: set[str] = set()
    if use_char_refs:
        for entry in char_entries:
            for raw_ref in entry.get("ref_images") or []:
                p = Path(raw_ref).expanduser().resolve()
                key = str(p).lower()
                if key not in seen_refs:
                    seen_refs.add(key)
                    merged_refs.append(p)
    for raw_ref in ref_images or []:
        p = raw_ref.expanduser().resolve()
        key = str(p).lower()
        if key not in seen_refs:
            seen_refs.add(key)
            merged_refs.append(p)

    payload, ref_summaries = build_generate_payload(
        prompt_text=final_prompt,
        aspect_ratio=final_ratio,
        image_size=size_norm,
        ref_images=merged_refs,
        thinking_level=thinking_level,
        include_text=include_text,
    )

    target_dir = (
        out_dir.expanduser().resolve()
        if out_dir is not None
        else (DEFAULT_DRAFTS_DIR / (book_dir_slug(book) if book.strip() else "general")).resolve()
    )
    ratio_tag = final_ratio.replace(":", "x")
    stem = (
        _sanitize_filename_stem(Path(out_name).stem)
        if out_name.strip()
        else f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{ratio_tag}_{size_norm}"
    )
    endpoint = f"{GEMINI_API_BASE}/models/{urllib.parse.quote(clean_model, safe='')}:generateContent"
    est_cost = ESTIMATED_IMAGE_COST_USD.get(size_norm)

    if dry_run:
        return {
            "dry_run": True,
            "endpoint": endpoint,
            "model": clean_model,
            "book": book.strip(),
            "aspect_ratio": final_ratio,
            "image_size": size_norm,
            "thinking_level": thinking_level.strip().lower() if thinking_level else None,
            "estimated_image_cost_usd": est_cost,
            "characters": [c["name"] for c in char_entries],
            "ref_images": ref_summaries,
            "target_dir": str(target_dir),
            "filename_stem": stem,
            "generation_config": payload["generationConfig"],
            "prompt": final_prompt,
        }

    api_key = load_gemini_api_key(env_path)
    if not api_key:
        raise RuntimeError(f"GEMINI_API_KEY가 환경 변수 또는 {env_path}에 설정되어 있지 않습니다.")

    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    started_at = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            response_data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        if exc.code == 429 and "free_tier_requests" in body and "limit: 0" in body:
            raise RuntimeError(
                f"Gemini 무료 티어 할당량 제한 (HTTP 429): 현재 GEMINI_API_KEY에서 '{clean_model}'의 "
                "무료 티어 요청 한도가 0입니다. Google AI Studio 결제(Pay-as-you-go)를 연동하거나 "
                "유료 API 키로 교체한 뒤 다시 시도하세요 (https://ai.dev/rate-limit)."
            ) from exc
        raise RuntimeError(f"Gemini 이미지 생성 실패 (HTTP {exc.code}): {body[:800]}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError(f"Gemini API 네트워크 오류: {exc}") from exc
    elapsed_sec = round(time.perf_counter() - started_at, 2)

    raw_bytes, model_notes = _extract_image_from_response(response_data)
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise RuntimeError(f"생성된 이미지 바이트가 손상되었습니다: {exc}") from exc

    if fmt not in _FORMAT_META:
        raise RuntimeError(f"예상하지 못한 응답 이미지 형식입니다: {fmt}")
    ext, mime_type = _FORMAT_META[fmt]

    target_dir.mkdir(parents=True, exist_ok=True)
    image_path = target_dir / f"{stem}{ext}"
    counter = 1
    while image_path.exists():
        image_path = target_dir / f"{stem}_{counter}{ext}"
        counter += 1
    image_path.write_bytes(raw_bytes)

    usage = response_data.get("usageMetadata") or {}
    result: dict[str, Any] = {
        "image_path": str(image_path),
        "meta_path": str(image_path.with_suffix(".meta.json")),
        "model": clean_model,
        "book": book.strip(),
        "aspect_ratio": final_ratio,
        "image_size": size_norm,
        "mime_type": mime_type,
        "width": int(width),
        "height": int(height),
        "file_size": len(raw_bytes),
        "elapsed_sec": elapsed_sec,
        "estimated_image_cost_usd": est_cost,
        "characters": [c["name"] for c in char_entries],
        "ref_images": [r["path"] for r in ref_summaries],
        "usage_metadata": usage,
        "model_notes": model_notes,
        "prompt": final_prompt,
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    Path(result["meta_path"]).write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return result


def register_illustration(
    *,
    book: str,
    image_path: Path,
    after_pid: str = "END",
    chapter_url: str = "",
    chapter_title: str = "",
    caption: str = "",
    sort_order: int = 0,
    server_url: str = DEFAULT_LANOVEL_URL,
    use_base64: bool = False,
    timeout_sec: float = 30.0,
) -> dict[str, Any]:
    """Register an illustration image into the running LANOVEL server library."""
    resolved_img = image_path.expanduser().resolve()
    if not resolved_img.is_file():
        raise FileNotFoundError(f"삽화 이미지 파일을 찾을 수 없습니다: {resolved_img}")
    if not chapter_url.strip() and not chapter_title.strip():
        raise ValueError("chapter_url 또는 chapter_title 중 하나 이상이 필요합니다.")

    base = server_url.rstrip("/")
    parsed = urllib.parse.urlparse(base)
    is_loopback = (parsed.hostname or "").lower() in {"127.0.0.1", "localhost", "::1"}

    payload: dict[str, Any] = {
        "book_name": book.strip(),
        "after_pid": (after_pid or "END").strip() or "END",
        "sort_order": int(sort_order),
        "caption": caption.strip() or None,
    }
    if chapter_url.strip():
        payload["chapter_url"] = chapter_url.strip()
    if chapter_title.strip():
        payload["chapter_title"] = chapter_title.strip()

    if use_base64 or not is_loopback:
        payload["image_base64"] = base64.b64encode(resolved_img.read_bytes()).decode("ascii")
    else:
        payload["source_path"] = str(resolved_img)

    req = urllib.request.Request(
        f"{base}/api/illustrations",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"LANOVEL 서버 등록 실패 (HTTP {exc.code}): {body}") from exc


def load_character_registry(registry_path: Path = DEFAULT_CHARACTERS_PATH) -> dict[str, Any]:
    """Load the per-book character visual anchor registry JSON."""
    if not registry_path.is_file():
        return {"books": {}}
    data = json.loads(registry_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {"books": {}}
    if not isinstance(data.get("books"), dict):
        data["books"] = {}
    return data


def save_character_anchor(
    *,
    book: str,
    name: str,
    anchor: str,
    outfit: str = "",
    negative: str = "",
    seed: int | None = None,
    ref_images: list[str] | None = None,
    notes: str = "",
    registry_path: Path = DEFAULT_CHARACTERS_PATH,
) -> dict[str, Any]:
    """Save or merge a character's visual anchor sheet under a novel book entry."""
    book_key = book.strip()
    char_key = name.strip()
    if not book_key or not char_key:
        raise ValueError("소설명(--book)과 캐릭터명(--name)은 비어 있을 수 없습니다.")
    if not anchor.strip():
        raise ValueError("외형 앵커(--anchor)는 비어 있을 수 없습니다.")

    registry = load_character_registry(registry_path)
    characters = registry.setdefault("books", {}).setdefault(book_key, {}).setdefault("characters", {})
    existing = dict(characters.get(char_key) or {})
    merged: dict[str, Any] = {
        "book": book_key,
        "name": char_key,
        "anchor": anchor.strip(),
        "outfit": outfit.strip() if outfit.strip() else existing.get("outfit", ""),
        "negative": negative.strip() if negative.strip() else existing.get("negative", ""),
        "seed": seed if seed is not None else existing.get("seed"),
        "ref_images": list(ref_images) if ref_images else list(existing.get("ref_images") or []),
        "notes": notes.strip() if notes.strip() else existing.get("notes", ""),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    characters[char_key] = merged

    registry_path.parent.mkdir(parents=True, exist_ok=True)
    registry_path.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return merged


def list_character_anchors(
    book: str = "",
    registry_path: Path = DEFAULT_CHARACTERS_PATH,
) -> list[dict[str, Any]]:
    """Return saved character anchor sheets filtered optionally by book name."""
    registry = load_character_registry(registry_path)
    book_filter = book.strip()
    results: list[dict[str, Any]] = []

    for book_name, book_entry in (registry.get("books") or {}).items():
        if book_filter and book_name != book_filter:
            continue
        for char_name, entry in ((book_entry or {}).get("characters") or {}).items():
            item = dict(entry or {})
            item.setdefault("book", book_name)
            item.setdefault("name", char_name)
            results.append(item)
    return results


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        description="LANOVEL Read-Only 소설 장면 조회 및 Gemini Nano Banana 3 삽화 생성 도구"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_env = sub.add_parser("env-check", help="Gemini Nano Banana 3 API·LANOVEL 서버·저장 경로 점검")
    p_env.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini 이미지 모델 ID (기본 {DEFAULT_MODEL})")
    p_env.add_argument("--server", default=DEFAULT_LANOVEL_URL, help=f"LANOVEL 서버 주소 (기본 {DEFAULT_LANOVEL_URL})")
    p_env.add_argument("--env-file", type=Path, default=DEFAULT_ENV_PATH, help=".env 파일 경로")
    p_env.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    p_books = sub.add_parser("books", help="DB 내 소설 목록 조회 (읽기 전용)")
    p_books.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB 경로")
    p_books.add_argument("--search", default="", help="소설 제목 검색어")
    p_books.add_argument("--limit", type=int, default=50, help="최대 표시 건수")

    p_ch = sub.add_parser("chapters", help="특정 소설의 회차 목록 조회 (읽기 전용)")
    p_ch.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB 경로")
    p_ch.add_argument("--book", required=True, help="소설 폴더명(folderName)")
    p_ch.add_argument("--limit", type=int, default=200, help="최대 표시 회차 수")

    p_sc = sub.add_parser("scene", help="회차 본문 및 PID 구간 추출 (읽기 전용)")
    p_sc.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite DB 경로")
    p_sc.add_argument("--book", required=True, help="소설 폴더명(folderName)")
    p_sc.add_argument("--chapter", default="", help="회차 번호(1부터) 또는 회차 제목 일부")
    p_sc.add_argument("--url", default="", help="특정 회차 URL 직접 지정")
    p_sc.add_argument("--pid-start", default="", help="시작 PID (예: L5, p10)")
    p_sc.add_argument("--pid-end", default="", help="종료 PID (예: L20, p40)")
    p_sc.add_argument("--limit", type=int, default=150, help="최대 출력 문장 수")

    p_gen = sub.add_parser("generate", help="Gemini Nano Banana 3로 소설 삽화 이미지 생성")
    p_gen.add_argument("--book", default="", help="소설 폴더명 (저장 슬러그·캐릭터 시트 조회용)")
    p_gen.add_argument("--model", default=DEFAULT_MODEL, help=f"Gemini 이미지 모델 ID (기본 {DEFAULT_MODEL})")
    p_gen.add_argument("--prompt", default="", help="서술형 영어 프롬프트")
    p_gen.add_argument("--prompt-file", type=Path, default=None, help="프롬프트 UTF-8 텍스트 파일 경로")
    p_gen.add_argument("--negative", "--avoid", dest="negative", default="", help="배제 요소 (Avoid including 절로 병합)")
    p_gen.add_argument("--preset", default=DEFAULT_PRESET, choices=list(ASPECT_PRESETS), help="비율 프리셋")
    p_gen.add_argument("--aspect-ratio", default="", help="비율 직접 오버라이드 (예: 16:9, 3:4)")
    p_gen.add_argument("--size", default=DEFAULT_IMAGE_SIZE, choices=list(SUPPORTED_IMAGE_SIZES), help="해상도 등급")
    p_gen.add_argument("--thinking-level", default=None, choices=list(SUPPORTED_THINKING_LEVELS), help="추론 강도 (선택)")
    p_gen.add_argument("--character", action="append", default=[], help="레지스트리 캐릭터명 (반복 지정 가능)")
    p_gen.add_argument("--use-char-refs", action="store_true", help="선택한 캐릭터 시트의 ref_images 자동 첨부")
    p_gen.add_argument("--ref-image", type=Path, action="append", default=[], help="참조 이미지 경로 (최대 14장)")
    p_gen.add_argument("--include-text", action="store_true", help="응답 모달리티에 TEXT 포함")
    p_gen.add_argument("--out-dir", type=Path, default=None, help="출력 폴더 (기본 server/data/illustrations/_drafts/<slug>)")
    p_gen.add_argument("--out-name", default="", help="출력 파일명 (확장자 자동 맞춤)")
    p_gen.add_argument("--registry", type=Path, default=DEFAULT_CHARACTERS_PATH, help="캐릭터 레지스트리 JSON 경로")
    p_gen.add_argument("--env-file", type=Path, default=DEFAULT_ENV_PATH, help=".env 파일 경로")
    p_gen.add_argument("--timeout", type=float, default=180.0, help="API 요청 타임아웃(초)")
    p_gen.add_argument("--dry-run", action="store_true", help="API 호출 없이 요청 요약만 출력")
    p_gen.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    p_reg = sub.add_parser("register-illustration", help="생성된 삽화를 LANOVEL 서재 본문에 자동 등록")
    p_reg.add_argument("--server", default=DEFAULT_LANOVEL_URL, help=f"LANOVEL 서버 주소 (기본 {DEFAULT_LANOVEL_URL})")
    p_reg.add_argument("--book", required=True, help="소설 폴더명(book_name)")
    p_reg.add_argument("--image", type=Path, required=True, help="등록할 PNG/JPG/WEBP 이미지 경로")
    p_reg.add_argument("--chapter-url", default="", help="대상 회차 URL")
    p_reg.add_argument("--chapter-title", default="", help="대상 회차 제목 (URL 미지정 시)")
    p_reg.add_argument("--after-pid", default="END", help="삽입 위치 PID (예: TOP, L10, p15, END)")
    p_reg.add_argument("--sort-order", type=int, default=0, help="동일 위치 정렬 순서")
    p_reg.add_argument("--caption", default="", help="삽화 캡션/설명 (선택)")
    p_reg.add_argument("--base64", action="store_true", help="source_path 대신 image_base64 전송 강제")
    p_reg.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    p_csave = sub.add_parser("character-save", help="작품별 고정 캐릭터 외형 앵커 시트 저장/갱신")
    p_csave.add_argument("--book", required=True, help="소설 폴더명")
    p_csave.add_argument("--name", required=True, help="캐릭터 이름")
    p_csave.add_argument("--anchor", required=True, help="고정 영어 외형 앵커 문장")
    p_csave.add_argument("--outfit", default="", help="기본 의상 영어 묘사 (선택)")
    p_csave.add_argument("--negative", default="", help="캐릭터 전용 배제 요소 (선택)")
    p_csave.add_argument("--seed", type=int, default=None, help="메모용 시드 (선택, 하위 호환)")
    p_csave.add_argument("--ref-image", nargs="*", default=None, help="참조 이미지 경로 목록 (선택)")
    p_csave.add_argument("--notes", default="", help="캐릭터 메모 (선택)")
    p_csave.add_argument("--registry", type=Path, default=DEFAULT_CHARACTERS_PATH, help="레지스트리 JSON 경로")
    p_csave.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    p_clist = sub.add_parser("character-list", help="저장된 캐릭터 외형 앵커 시트 조회")
    p_clist.add_argument("--book", default="", help="특정 소설 폴더명 필터 (미지정 시 전체)")
    p_clist.add_argument("--registry", type=Path, default=DEFAULT_CHARACTERS_PATH, help="레지스트리 JSON 경로")
    p_clist.add_argument("--json", action="store_true", help="JSON 형식으로 출력")

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    args = build_parser().parse_args(argv)

    if args.command == "env-check":
        report = check_environment(model=args.model, lanovel_url=args.server, env_path=args.env_file)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0
        g = report["gemini"]
        s = report["lanovel"]
        p = report["paths"]
        print("=== Nano Banana 3 삽화 생성 환경 상태 ===")
        if g.get("available"):
            print(f"Gemini API : 사용 가능 ({g['model']} | {g.get('display_name', '')} | thinking={g.get('thinking')})")
        else:
            print(f"Gemini API : 불가 ({g['model']} | {g.get('error', 'unknown')})")
        if s.get("up"):
            print(f"LANOVEL    : 실행 중 ({s['server_url']} | 등록 삽화 {s.get('registered_count')}건)")
        else:
            print(f"LANOVEL    : 연결 불가 ({s['server_url']})")
        print(f"드래프트   : {p['drafts_dir']}")
        print(f"캐릭터시트 : {p['characters_registry']}")
        return 0

    if args.command == "generate":
        prompt_text = args.prompt
        if args.prompt_file is not None:
            prompt_text = args.prompt_file.expanduser().read_text(encoding="utf-8")
        result = generate_illustration(
            prompt=prompt_text,
            book=args.book,
            model=args.model,
            preset=args.preset,
            aspect_ratio=args.aspect_ratio,
            image_size=args.size,
            negative=args.negative,
            characters=args.character,
            use_char_refs=args.use_char_refs,
            ref_images=args.ref_image,
            thinking_level=args.thinking_level,
            include_text=args.include_text,
            out_dir=args.out_dir,
            out_name=args.out_name,
            dry_run=args.dry_run,
            env_path=args.env_file,
            registry_path=args.registry,
            timeout_sec=args.timeout,
        )
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if result.get("dry_run"):
            print(
                f"[DRY-RUN] model={result['model']} | ratio={result['aspect_ratio']} | "
                f"size={result['image_size']} | refs={len(result['ref_images'])} | "
                f"est_usd~={result['estimated_image_cost_usd']}"
            )
            print(f"target: {result['target_dir']}\\{result['filename_stem']}.<ext>")
            print("--- prompt ---")
            print(result["prompt"])
            return 0
        print(
            f"생성 완료: {result['image_path']} ({result['width']}x{result['height']}, "
            f"{result['file_size']} bytes, {result['elapsed_sec']}s, model={result['model']})"
        )
        print(f"메타데이터: {result['meta_path']}")
        return 0

    if args.command == "register-illustration":
        created = register_illustration(
            book=args.book,
            image_path=args.image,
            after_pid=args.after_pid,
            chapter_url=args.chapter_url,
            chapter_title=args.chapter_title,
            caption=args.caption,
            sort_order=args.sort_order,
            server_url=args.server,
            use_base64=args.base64,
        )
        if args.json:
            print(json.dumps(created, ensure_ascii=False, indent=2))
        else:
            print(
                f"등록 완료: id={created.get('id')} | book={created.get('book_name')} | "
                f"chapter={created.get('chapter_title') or created.get('chapter_url')} | "
                f"after_pid={created.get('after_pid')} ({created.get('width')}x{created.get('height')})"
            )
        return 0

    if args.command == "character-save":
        saved = save_character_anchor(
            book=args.book,
            name=args.name,
            anchor=args.anchor,
            outfit=args.outfit,
            negative=args.negative,
            seed=args.seed,
            ref_images=args.ref_image,
            notes=args.notes,
            registry_path=args.registry,
        )
        if args.json:
            print(json.dumps(saved, ensure_ascii=False, indent=2))
        else:
            print(f"캐릭터 시트 저장 완료: [{saved['book']}] {saved['name']} -> {args.registry}")
        return 0

    if args.command == "character-list":
        items = list_character_anchors(book=args.book, registry_path=args.registry)
        if args.json:
            print(json.dumps(items, ensure_ascii=False, indent=2))
            return 0
        if not items:
            print("저장된 캐릭터 외형 시트가 없습니다.")
            return 0
        for item in items:
            print(f"[{item['book']}] {item['name']}")
            print(f"  anchor  : {item.get('anchor', '')}")
            if item.get("outfit"):
                print(f"  outfit  : {item['outfit']}")
            if item.get("negative"):
                print(f"  negative: {item['negative']}")
            if item.get("ref_images"):
                print(f"  refs    : {', '.join(item['ref_images'])}")
            if item.get("notes"):
                print(f"  notes   : {item['notes']}")
        return 0

    conn = open_readonly_db(args.db)
    try:
        if args.command == "books":
            for idx, item in enumerate(list_books(conn, search=args.search, limit=args.limit), start=1):
                print(
                    f"{idx:3d}. {item['book']} | ch={item['chapters']} | "
                    f"sent={item['sentences']} (tr={item['translated_count']})"
                )
            return 0

        if args.command == "chapters":
            for ch in list_chapters(conn, book=args.book, limit=args.limit):
                illu_tag = f" | illu={ch['illustration_count']}" if ch["illustration_count"] else ""
                print(f"{ch['index']:3d}. {ch['title']} ({ch['sentences']} sents{illu_tag}) | {ch['url']}")
            return 0

        if args.command == "scene":
            scene = extract_scene(
                conn,
                book=args.book,
                chapter_query=args.chapter,
                url=args.url,
                pid_start=args.pid_start,
                pid_end=args.pid_end,
                limit=args.limit,
            )
            print(f"=== {scene['book']} :: {scene['title']} ({scene['line_count']} lines) ===")
            for line in scene["lines"]:
                print(f"[{line['pid']}] {line['text']}")
            return 0
    finally:
        conn.close()

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
