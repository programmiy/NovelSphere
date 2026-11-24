"""
LANOVEL 소설 플랫폼 어댑터 공통 유틸리티 및 데이터 구조.
"""

import re
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlparse

DEFAULT_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


@dataclass(frozen=True)
class PlatformWorkInfo:
    site: str          # kakuyomu / ncode / nocturne / novelup / alphapolis / hameln
    work_id: str       # 플랫폼별 작품 식별자
    overview_url: str  # 정규화된 작품 목차(개요) URL


def normalize_episode_key(url: str) -> str:
    """회차 URL 비교용 정규화 키 (#해시 제거, trailing slash 제거, http->https 통일)."""
    clean = (url or "").split("#")[0].strip().rstrip("/")
    if clean.startswith("http://"):
        clean = "https://" + clean[7:]
    return clean
