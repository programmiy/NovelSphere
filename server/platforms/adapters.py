"""
LANOVEL 통합 소설 플랫폼 어댑터 (5대+1 지원: Kakuyomu, Syosetu/Nocturne, NovelUp+, Alphapolis, Hameln).
URL 정규화 및 목차(Episode List) 추출을 단일 지점으로 일원화합니다.
"""

import json
import logging
import re
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup
from fastapi import HTTPException

from server.platforms.base import DEFAULT_HEADERS, PlatformWorkInfo, normalize_episode_key
from server.security import is_safe_external_url

logger = logging.getLogger(__name__)


def normalize_overview_url(raw: str) -> Optional[PlatformWorkInfo]:
    """
    임의의 작품 또는 회차 URL을 정규화된 (site, work_id, overview_url)로 변환합니다.
    지원하지 않는 URL이면 None을 반환합니다.
    """
    url = (raw or "").strip()
    if not url:
        return None
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    segments = [s for s in parsed.path.split("/") if s]

    if host in ("kakuyomu.jp", "www.kakuyomu.jp"):
        if len(segments) >= 2 and segments[0] == "works" and segments[1].isdigit():
            wid = segments[1]
            return PlatformWorkInfo("kakuyomu", wid, f"https://kakuyomu.jp/works/{wid}")
        return None

    if host == "ncode.syosetu.com":
        if segments and re.fullmatch(r"n\w+", segments[0], re.I):
            wid = segments[0].lower()
            return PlatformWorkInfo("ncode", wid, f"https://ncode.syosetu.com/{wid}")
        return None

    if host in ("noc.syosetu.com", "novel18.syosetu.com"):
        if segments and re.fullmatch(r"n\w+", segments[0], re.I):
            wid = segments[0].lower()
            return PlatformWorkInfo("nocturne", wid, f"https://{host}/{wid}")
        return None

    if host in ("novelup.plus", "www.novelup.plus"):
        if len(segments) >= 2 and segments[0] == "story" and segments[1].isdigit():
            wid = segments[1]
            return PlatformWorkInfo("novelup", wid, f"https://novelup.plus/story/{wid}")
        return None

    if host in ("alphapolis.co.jp", "www.alphapolis.co.jp"):
        if len(segments) >= 3 and segments[0] == "novel" and segments[1].isdigit() and segments[2].isdigit():
            wid = f"{segments[1]}/{segments[2]}"
            return PlatformWorkInfo("alphapolis", wid, f"https://www.alphapolis.co.jp/novel/{wid}")
        return None

    if host in ("syosetu.org", "www.syosetu.org"):
        if len(segments) >= 2 and segments[0] == "novel" and segments[1].isdigit():
            wid = segments[1]
            return PlatformWorkInfo("hameln", wid, f"https://syosetu.org/novel/{wid}/")
        return None

    return None


def parse_kakuyomu(html_content: str, base_url: str) -> List[Dict[str, str]]:
    soup = BeautifulSoup(html_content, "html.parser")
    next_data_script = soup.find("script", id="__NEXT_DATA__")

    if not next_data_script:
        raise HTTPException(status_code=404, detail="Kakuyomu 페이지에서 __NEXT_DATA__ 스크립트를 찾을 수 없습니다.")

    try:
        json_data = json.loads(next_data_script.string)
        apollo_state = json_data["props"]["pageProps"]["__APOLLO_STATE__"]

        root_query = apollo_state.get("ROOT_QUERY", {})
        work_key = next((k for k in root_query if k.startswith("work(")), None)
        if work_key and "__ref" in root_query[work_key]:
            work_ref = root_query[work_key]["__ref"]
            work_id = work_ref.split(":")[1] if ":" in work_ref else work_ref
        else:
            work_ref = next((k for k in apollo_state if k.startswith("Work:")), None)
            if not work_ref:
                raise HTTPException(status_code=404, detail="작품 메타데이터(Work)를 찾을 수 없습니다.")
            work_id = work_ref.split(":")[1]

        work_obj = apollo_state.get(work_ref, {})
        all_episodes: List[Dict[str, str]] = []

        def get_episode_details(episode_ref):
            ref_key = episode_ref.get("__ref") if isinstance(episode_ref, dict) else episode_ref
            episode_data = apollo_state.get(ref_key)
            if not episode_data:
                return None
            episode_id = episode_data.get("id")
            title = episode_data.get("title")
            if episode_id and title:
                url = f"https://kakuyomu.jp/works/{work_id}/episodes/{episode_id}"
                return {"title": title, "url": url}
            return None

        def process_chapter(chapter_ref):
            ref_key = chapter_ref.get("__ref") if isinstance(chapter_ref, dict) else chapter_ref
            chapter_data = apollo_state.get(ref_key)
            if not chapter_data:
                return
            for ep_ref in chapter_data.get("episodeUnions") or []:
                details = get_episode_details(ep_ref)
                if details:
                    all_episodes.append(details)
            for child_ref in chapter_data.get("childChapterUnions") or []:
                process_chapter(child_ref)

        root_toc_refs = work_obj.get("tableOfContentsV2") or work_obj.get("tableOfContents") or []
        for toc_ref in root_toc_refs:
            process_chapter(toc_ref)

        if not all_episodes and work_obj.get("episodeUnions"):
            for ep_ref in work_obj["episodeUnions"]:
                ep_details = get_episode_details(ep_ref)
                if ep_details:
                    all_episodes.append(ep_details)

        if not all_episodes:
            raise HTTPException(status_code=404, detail="JSON 데이터에서 챕터 목록을 찾을 수 없습니다.")

        return all_episodes
    except HTTPException:
        raise
    except (KeyError, json.JSONDecodeError, StopIteration) as e:
        raise HTTPException(status_code=500, detail=f"Kakuyomu JSON 데이터 파싱 중 오류 발생: {e}")


def fetch_all_syosetu_chapters(start_url: str, headers: dict, cookies: dict, http_get=None) -> List[Dict[str, str]]:
    chapters: List[Dict[str, str]] = []
    current_url = start_url
    page = 1
    max_pages = 100
    getter = http_get or requests.get

    while current_url and page <= max_pages:
        try:
            response = getter(current_url, headers=headers, cookies=cookies, timeout=20)
            response.raise_for_status()
            response.encoding = response.apparent_encoding
        except requests.exceptions.RequestException as e:
            if page > 1 and chapters:
                logger.warning(f"쇼세츠 페이지 {page} 가져오기 실패 ({e}), 지금까지 수집된 {len(chapters)}개 챕터를 반환합니다.")
                break
            raise HTTPException(status_code=400, detail=f"Syosetu 페이지를 가져오는 데 실패했습니다: {e}")

        soup = BeautifulSoup(response.text, "html.parser")
        page_chapters: List[Dict[str, str]] = []

        eplist = soup.find("div", class_="p-eplist")
        if eplist:
            for link in eplist.find_all("a", class_="p-eplist__subtitle"):
                title = link.text.strip()
                relative_url = link.get("href")
                if title and relative_url:
                    page_chapters.append({"title": title, "url": urljoin(current_url, relative_url)})

        if not page_chapters:
            index_box = soup.find("div", class_="index_box")
            if index_box:
                for chapter_dd in index_box.find_all("dd", class_="subtitle"):
                    link = chapter_dd.find("a")
                    if link:
                        title = link.text.strip()
                        relative_url = link.get("href")
                        if title and relative_url:
                            page_chapters.append({"title": title, "url": urljoin(current_url, relative_url)})

        if not page_chapters:
            chapter_list = soup.find("div", class_="chapter_list")
            if chapter_list:
                for link in chapter_list.find_all("a"):
                    title = link.text.strip()
                    relative_url = link.get("href")
                    if title and relative_url:
                        page_chapters.append({"title": title, "url": urljoin(current_url, relative_url)})

        if not page_chapters:
            if page == 1:
                raise HTTPException(status_code=404, detail="Syosetu 목차를 찾을 수 없습니다. 지원되는 페이지 구조가 아닙니다.")
            break

        chapters.extend(page_chapters)

        next_link = (
            soup.find("a", class_="c-pager__item--next")
            or soup.find("a", rel="next")
            or soup.select_one('.c-pager__pager a[href*="?p="]:has(span:-soup-contains("次")), a:-soup-contains("次へ")')
        )

        if next_link and next_link.get("href"):
            next_url = urljoin(current_url, next_link.get("href"))
            if next_url == current_url:
                break
            current_url = next_url
            page += 1
        else:
            break

    return chapters


def fetch_all_novelup_chapters(start_url: str, headers: dict, http_get=None) -> List[Dict[str, str]]:
    match = re.search(r"https?://novelup\.plus/story/(\d+)", start_url)
    if not match:
        raise HTTPException(status_code=400, detail="유효한 NovelUp 작품 URL이 아닙니다. (예: https://novelup.plus/story/...)")

    story_id = match.group(1)
    base_story_url = f"https://novelup.plus/story/{story_id}"
    chapters: List[Dict[str, str]] = []
    page = 1
    max_pages = 100
    getter = http_get or requests.get

    while page <= max_pages:
        url = base_story_url if page == 1 else f"{base_story_url}?p={page}"
        try:
            resp = getter(url, headers=headers, timeout=20)
            resp.raise_for_status()
            resp.encoding = resp.apparent_encoding
        except requests.exceptions.RequestException as e:
            if page > 1 and chapters:
                logger.warning(f"NovelUp 페이지 {page} 가져오기 실패 ({e}), 지금까지 수집된 {len(chapters)}개 챕터를 반환합니다.")
                break
            raise HTTPException(status_code=400, detail=f"NovelUp 페이지를 가져오는 데 실패했습니다: {e}")

        soup = BeautifulSoup(resp.text, "html.parser")
        ep_links = soup.select(".episodeListItem a.episodeTitle, #section_episode a.episodeTitle")
        if not ep_links:
            ep_links = [
                a for a in soup.select(f'a[href*="/story/{story_id}/"]')
                if re.search(rf"/story/{story_id}/\d+$", a.get("href", ""))
            ]

        page_chapters: List[Dict[str, str]] = []
        for a in ep_links:
            title = a.get_text(strip=True)
            href = a.get("href")
            if title and href:
                full_url = urljoin(base_story_url, href)
                if not any(c["url"] == full_url for c in chapters) and not any(c["url"] == full_url for c in page_chapters):
                    page_chapters.append({"title": title, "url": full_url})

        if not page_chapters:
            if page == 1:
                raise HTTPException(status_code=404, detail="NovelUp 목차를 찾을 수 없습니다. 지원되는 페이지 구조가 아닙니다.")
            break

        chapters.extend(page_chapters)

        has_next_page = any(
            f"p={page + 1}" in plink.get("href", "")
            for plink in soup.select(".pagination a, .section_pagination a")
        )
        if not has_next_page:
            break
        page += 1

    return chapters


def fetch_all_alphapolis_chapters(start_url: str, headers: dict, http_get=None) -> List[Dict[str, str]]:
    match = re.search(r"alphapolis\.co\.jp/novel/(\d+/\d+)", start_url)
    if not match:
        raise HTTPException(
            status_code=400,
            detail="유효한 Alphapolis 작품 URL이 아닙니다. (예: https://www.alphapolis.co.jp/novel/작가ID/소설ID)",
        )

    base_toc_url = f"https://www.alphapolis.co.jp/novel/{match.group(1)}"
    getter = http_get or requests.get
    try:
        resp = getter(base_toc_url, headers=headers, timeout=20)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding
    except requests.exceptions.RequestException as e:
        raise HTTPException(status_code=400, detail=f"Alphapolis 페이지를 가져오는 데 실패했습니다: {e}")

    soup = BeautifulSoup(resp.text, "html.parser")
    chapters: List[Dict[str, str]] = []
    seen_urls = set()

    cover_script = soup.find("script", id="app-cover-data")
    if cover_script and cover_script.string:
        try:
            cover_data = json.loads(cover_script.string)
            for ch in cover_data.get("chapterEpisodes") or []:
                for ep in ch.get("episodes") or []:
                    ep_url = ep.get("url")
                    ep_title = (ep.get("mainTitle") or ep.get("title") or "").strip()
                    if ep_url:
                        full_url = urljoin("https://www.alphapolis.co.jp", ep_url).split("#")[0]
                        if full_url not in seen_urls:
                            seen_urls.add(full_url)
                            chapters.append({"title": ep_title or "제목 없음", "url": full_url})
                extra = ch.get("extraEpisode")
                if isinstance(extra, dict) and extra.get("url"):
                    full_url = urljoin("https://www.alphapolis.co.jp", extra["url"]).split("#")[0]
                    if full_url not in seen_urls:
                        seen_urls.add(full_url)
                        chapters.append({"title": (extra.get("title") or "번외편").strip(), "url": full_url})
        except (json.JSONDecodeError, TypeError, AttributeError) as e:
            logger.warning(f"Alphapolis #app-cover-data 파싱 실패, DOM 폴백 진행: {e}")

    if not chapters:
        for a in soup.select(".p-table-of-contents__episode-link, .episode a, .episode-list a, .episodes a"):
            href = a.get("href")
            if not href or "/episode/" not in href:
                continue
            title_el = a.select_one(".p-table-of-contents__episode-title, .title")
            title = title_el.get_text(strip=True) if title_el else a.get_text(strip=True)
            full_url = urljoin(base_toc_url, href).split("#")[0]
            if title and full_url not in seen_urls:
                seen_urls.add(full_url)
                chapters.append({"title": title, "url": full_url})

    if not chapters:
        raise HTTPException(status_code=404, detail="Alphapolis 목차를 찾을 수 없습니다. 지원되는 페이지 구조가 아닙니다.")

    return chapters


def fetch_all_hameln_chapters(start_url: str, headers: dict, http_get=None) -> List[Dict[str, str]]:
    match = re.search(r"syosetu\.org/novel/(\d+)", start_url)
    if not match:
        raise HTTPException(status_code=400, detail="유효한 Hameln 작품 URL이 아닙니다.")
    novel_id = match.group(1)
    base_url = f"https://syosetu.org/novel/{novel_id}/"
    getter = http_get or requests.get
    try:
        resp = getter(base_url, headers=headers, cookies={"over18": "off"}, timeout=20)
        resp.raise_for_status()
        resp.encoding = resp.apparent_encoding
    except requests.exceptions.RequestException as e:
        raise HTTPException(status_code=400, detail=f"Hameln 페이지를 가져오는 데 실패했습니다: {e}")

    soup = BeautifulSoup(resp.text, "html.parser")
    chapters: List[Dict[str, str]] = []
    seen = set()
    for a in soup.select('table a[href], .ss a[href], #maind a[href]'):
        href = (a.get("href") or "").strip()
        if not re.search(r"(?:^|\./|/)\d+\.html$", href):
            continue
        full_url = urljoin(base_url, href).split("#")[0]
        title = a.get_text(strip=True)
        if title and full_url not in seen:
            seen.add(full_url)
            chapters.append({"title": title, "url": full_url})

    if not chapters:
        raise HTTPException(status_code=404, detail="Hameln 목차를 찾을 수 없습니다.")
    return chapters


def fetch_episodes_for_work(toc_url: str, http_get=None) -> List[Dict[str, str]]:
    """5+1개 플랫폼 통합 목차(회차 목록) 조회 진입점."""
    clean_url = (toc_url or "").strip()
    if not is_safe_external_url(clean_url):
        raise HTTPException(status_code=400, detail="유효하지 않거나 안전하지 않은 외부 URL입니다.")

    headers = dict(DEFAULT_HEADERS)
    cookies = {}
    if "novel18.syosetu.com" in clean_url or "noc.syosetu.com" in clean_url:
        cookies["over18"] = "yes"

    getter = http_get or requests.get
    if "kakuyomu.jp" in clean_url:
        try:
            response = getter(clean_url, headers=headers, cookies=cookies, timeout=20)
            response.raise_for_status()
            response.encoding = response.apparent_encoding
        except requests.exceptions.RequestException as e:
            raise HTTPException(status_code=400, detail=f"Kakuyomu 페이지를 가져오는 데 실패했습니다: {e}")
        return parse_kakuyomu(response.text, clean_url)
    if "syosetu.com" in clean_url:
        return fetch_all_syosetu_chapters(clean_url, headers, cookies, http_get=http_get)
    if "novelup.plus" in clean_url:
        return fetch_all_novelup_chapters(clean_url, headers, http_get=http_get)
    if "alphapolis.co.jp" in clean_url:
        return fetch_all_alphapolis_chapters(clean_url, headers, http_get=http_get)
    if "syosetu.org" in clean_url:
        return fetch_all_hameln_chapters(clean_url, headers, http_get=http_get)

    raise HTTPException(
        status_code=400,
        detail="지원되지 않는 URL입니다. Kakuyomu, Syosetu, NovelUp, Alphapolis 또는 Hameln URL을 제공해주세요.",
    )


__all__ = [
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
