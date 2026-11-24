"""
LANOVEL 통합 소설 플랫폼 패키지.
"""

from server.platforms.base import DEFAULT_HEADERS, PlatformWorkInfo, normalize_episode_key
from server.platforms.adapters import (
    fetch_all_alphapolis_chapters,
    fetch_all_hameln_chapters,
    fetch_all_novelup_chapters,
    fetch_all_syosetu_chapters,
    fetch_episodes_for_work,
    normalize_overview_url,
    parse_kakuyomu,
)

__all__ = [
    "DEFAULT_HEADERS",
    "PlatformWorkInfo",
    "normalize_overview_url",
    "normalize_episode_key",
    "fetch_episodes_for_work",
    "parse_kakuyomu",
    "fetch_all_syosetu_chapters",
    "fetch_all_novelup_chapters",
    "fetch_all_alphapolis_chapters",
    "fetch_all_hameln_chapters",
]
