"""
LANOVEL 작품별 인명/용어집 컨텍스트 주입 및 hdTrans 사전 브리지 서비스.

1. character_rules.json을 mtime 기반 메모리 캐시로 안전하게 로드합니다.
2. 번역 요청 URL/폴더명에 해당하는 작품 규칙 중 현재 청크 원문에 실제로 등장하는 항목만 선별(상한 20개)하여
   Gemini 번역 프롬프트에 동적으로 주입합니다.
3. 규칙 저장 시 tools/hdtrans/hdtrans-data/user/ 아래에 전역 자동 사전(names_lanovel_auto.txt)과
   작품별 격리 사전(lanovel_books/{book_slug}/names.txt)을 원자적으로 기록합니다.
"""

import hashlib
import json
import logging
import os
import re
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from server.models import Translation
from server.settings import settings

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.RLock()
_RULES_CACHE: Dict[str, Any] = {
    "path": None,
    "mtime": None,
    "data": {},
}


def get_rules_file_path() -> str:
    return os.path.join(settings.data_dir, "character_rules.json")


def get_hdtrans_user_dir() -> str:
    base_dir = os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "tools", "hdtrans", "hdtrans-data", "user")
    )
    return base_dir


def book_names_slug(folder_name: str) -> str:
    digest = hashlib.sha1((folder_name or "").encode("utf-8")).hexdigest()[:12]
    return f"b_{digest}"


def invalidate_cache() -> None:
    with _CACHE_LOCK:
        _RULES_CACHE["path"] = None
        _RULES_CACHE["mtime"] = None
        _RULES_CACHE["data"] = {}


def load_cached_character_rules() -> Dict[str, List[Dict[str, Any]]]:
    """character_rules.json을 mtime 기반 캐시로 로드합니다."""
    path = get_rules_file_path()
    with _CACHE_LOCK:
        if not os.path.exists(path):
            _RULES_CACHE["path"] = path
            _RULES_CACHE["mtime"] = None
            _RULES_CACHE["data"] = {}
            return {}
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            return _RULES_CACHE["data"] if isinstance(_RULES_CACHE["data"], dict) else {}

        if _RULES_CACHE["path"] == path and _RULES_CACHE["mtime"] == mtime:
            return _RULES_CACHE["data"]

        try:
            with open(path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            data = loaded if isinstance(loaded, dict) else {}
        except Exception as e:
            logger.warning(f"[GlossaryContext] character_rules.json 로드 실패: {e}")
            data = {}

        _RULES_CACHE["path"] = path
        _RULES_CACHE["mtime"] = mtime
        _RULES_CACHE["data"] = data
        return data


def _extract_work_prefix(clean_url: str) -> Optional[str]:
    if not clean_url:
        return None
    m = re.search(
        r"(https?://[^/]+/(?:works/\d+|n[a-z0-9]+|story/\d+|novels/\d+|novel/\d+/\d+|novel/\d+))",
        clean_url,
        re.IGNORECASE,
    )
    return m.group(1) if m else None


def resolve_folder_name_for_url(db: Optional[Session], url: Optional[str]) -> Optional[str]:
    """번역 URL(또는 동일 작품 시리즈 프리픽스)로부터 DB상의 유효한 folderName을 조회합니다."""
    if db is None or not url:
        return None
    clean_url = str(url).split("#")[0].strip()
    if not clean_url:
        return None

    try:
        row = (
            db.query(Translation.folderName)
            .filter(
                (Translation.url == clean_url) | (Translation.url == clean_url.rstrip("/")),
                Translation.folderName.isnot(None),
                Translation.folderName != "",
                Translation.folderName != "Unknown",
                Translation.folderName != "미분류",
            )
            .first()
        )
        if row and row[0]:
            return str(row[0]).strip()

        prefix = _extract_work_prefix(clean_url)
        if prefix:
            row2 = (
                db.query(Translation.folderName)
                .filter(
                    Translation.url.startswith(prefix),
                    Translation.folderName.isnot(None),
                    Translation.folderName != "",
                    Translation.folderName != "Unknown",
                    Translation.folderName != "미분류",
                )
                .first()
            )
            if row2 and row2[0]:
                return str(row2[0]).strip()
    except Exception as e:
        logger.debug(f"[GlossaryContext] folderName 역조회 생략: {e}")
    return None


def extract_matching_glossary(
    folder_name: Optional[str],
    texts: List[str],
    max_entries: int = 20,
    rules_data: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> List[Dict[str, str]]:
    """
    작품(folder_name)의 활성 규칙 중 현재 번역 청크(texts)에 실제로 등장하는 항목만 선별 반환합니다.
    """
    if not folder_name or not texts:
        return []

    data = rules_data if rules_data is not None else load_cached_character_rules()
    raw_rules = data.get(folder_name)
    if not isinstance(raw_rules, list) or not raw_rules:
        return []

    combined = "\n".join(str(t) for t in texts if t)
    if not combined:
        return []

    candidates: List[Dict[str, str]] = []
    seen_sources = set()
    sorted_rules = sorted(
        (r for r in raw_rules if isinstance(r, dict)),
        key=lambda r: len(str(r.get("source") or "")),
        reverse=True,
    )
    for r in sorted_rules:
        if r.get("enabled") is False:
            continue
        src = str(r.get("source") or "").strip()
        tgt = str(r.get("target") or "").strip()
        if not src or not tgt or src in seen_sources:
            continue
        if src in combined:
            seen_sources.add(src)
            entry = {"source": src, "target": tgt}
            desc = str(r.get("description") or "").strip()
            if desc:
                entry["description"] = desc[:60]
            candidates.append(entry)
            if len(candidates) >= max_entries:
                break

    return candidates


def format_glossary_prompt_block(entries: List[Dict[str, str]]) -> str:
    """선별된 용어집 목록을 Gemini 프롬프트 지침 블록으로 포맷합니다."""
    if not entries:
        return ""
    lines = ["[CHARACTER & PROPER NOUN GLOSSARY — MUST FOLLOW EXACTLY]:"]
    for ent in entries:
        src = ent.get("source", "")
        tgt = ent.get("target", "")
        desc = ent.get("description", "")
        if not src or not tgt:
            continue
        if desc:
            lines.append(f"- {src} => {tgt} ({desc})")
        else:
            lines.append(f"- {src} => {tgt}")
    return "\n".join(lines) if len(lines) > 1 else ""


def _atomic_write_text(target_path: str, content: str) -> None:
    os.makedirs(os.path.dirname(target_path), exist_ok=True)
    tmp_path = f"{target_path}.tmp.{os.getpid()}"
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(content)
    os.replace(tmp_path, target_path)


def _format_hdtrans_names_lines(rules: List[Dict[str, Any]]) -> List[str]:
    lines = ["# Auto-generated by LANOVEL (Do not edit manually)"]
    seen = set()
    for r in rules:
        if not isinstance(r, dict) or r.get("enabled") is False:
            continue
        src = str(r.get("source") or "").replace("\t", " ").replace("\r", "").replace("\n", "").strip()
        tgt = str(r.get("target") or "").replace("\t", " ").replace("\r", "").replace("\n", "").strip()
        if not src or not tgt or src in seen:
            continue
        seen.add(src)
        lines.append(f"{src}\t{tgt}")
    return lines


def get_book_hdtrans_names_file(folder_name: Optional[str]) -> Optional[str]:
    """특정 작품 전용 hdTrans --names 파일 경로를 반환합니다(존재 시)."""
    if not folder_name:
        return None
    user_dir = get_hdtrans_user_dir()
    candidate = os.path.join(user_dir, "lanovel_books", book_names_slug(folder_name), "names.txt")
    return candidate if os.path.isfile(candidate) else None


def sync_hdtrans_names_dict(
    rules_data: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    user_dir_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    character_rules.json 데이터를 기반으로 hdTrans 사용자 이름 사전을 원자적으로 갱신합니다.
    - 작품별 격리 파일: <user_dir>/lanovel_books/<slug>/names.txt (--names 인자로 사용)
    - 충돌 없는 전역 파일: <user_dir>/names_lanovel_auto.txt
    """
    user_dir = user_dir_override or get_hdtrans_user_dir()
    if not os.path.isdir(user_dir):
        return {"synced": False, "reason": "hdtrans_user_dir_missing"}

    data = rules_data if rules_data is not None else load_cached_character_rules()
    if not isinstance(data, dict):
        return {"synced": False, "reason": "invalid_rules_data"}

    book_files_written = 0
    global_source_targets: Dict[str, set] = {}
    global_rules_flat: List[Dict[str, Any]] = []

    for book_name, rules in data.items():
        if not isinstance(rules, list):
            continue
        lines = _format_hdtrans_names_lines(rules)
        if len(lines) > 1:
            book_path = os.path.join(user_dir, "lanovel_books", book_names_slug(book_name), "names.txt")
            _atomic_write_text(book_path, "\n".join(lines) + "\n")
            book_files_written += 1

        for r in rules:
            if not isinstance(r, dict) or r.get("enabled") is False:
                continue
            src = str(r.get("source") or "").strip()
            tgt = str(r.get("target") or "").strip()
            if src and tgt:
                global_source_targets.setdefault(src, set()).add(tgt)
                global_rules_flat.append(r)

    # 전역 파일은 서로 다른 작품 간 target 충돌이 없는 항목만 안전하게 수록
    unambiguous_rules = [
        r for r in global_rules_flat
        if len(global_source_targets.get(str(r.get("source") or "").strip(), set())) == 1
    ]
    global_lines = _format_hdtrans_names_lines(unambiguous_rules)
    global_path = os.path.join(user_dir, "names_lanovel_auto.txt")
    _atomic_write_text(global_path, "\n".join(global_lines) + "\n")

    return {
        "synced": True,
        "book_files": book_files_written,
        "global_entries": max(0, len(global_lines) - 1),
        "global_path": global_path,
    }
