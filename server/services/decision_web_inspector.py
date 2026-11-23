"""
원문 웹페이지 방문 정밀 진단 & Gemini Decisions API 연계 모듈.

요구사항 #10 대응:
1. 본문 내장 삽화 탐지 (`illustrations_found`) + 삽입 위치(`after_pid`) 매칭 + `NovelIllustration` 등록
2. 본문 내 `<ruby>` 루비 표현 탐지 및 정확한 `pid` 반환 (`ruby_paragraphs`) + 루비 병합 오염/이중의미 번역 검수
3. 그 외 원문 DOM 특화 진단:
   - 강세점(傍点 / Emphasis Dots) 문단 `pid` 추출
   - 작가 원문 개정(改稿) Diff (웹 원문 vs DB 저장 원문 비교)
   - 네이티브 머리말(`#novel_p` / `.p-novel__text--preface`) 및 후기(`#novel_a` / `.p-novel__text--afterword`) 경계 탐지
"""

import json
import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, NavigableString, Tag as BsTag
from sqlalchemy import func
from sqlalchemy.orm import Session

import server.database as sdb
from server.models import (
    DecisionEvaluation,
    ManualTranslationNovel,
    NovelIllustration,
    RemoteSetting,
    Translation,
)
from server.quota import get_decision_quota_summary
from server.security import is_safe_external_url
from server.services.collector_service import (
    DEFAULT_HEADERS,
    _extract_alphapolis_ajax_body,
    _extract_episode_title_from_soup,
    _get_request_cookies,
)
from server.services.decision_client import DecisionApiError, call_decisions_api, run_with_one_half_split
from server.services.illustration_service import normalize_after_pid, store_illustration_image
from server.services.task_manager import task_manager

logger = logging.getLogger(__name__)

WEB_RUBY_CHUNK_SIZE = 12

WEB_MODULE_SPECS: Dict[str, Dict[str, Any]] = {
    "web_ruby_audit": {
        "module_key": "web_ruby_audit",
        "point_badge": "원문-루비",
        "title": "원문 웹 <ruby> 표현·PID 검수",
        "description": "원문 회차 페이지에 방문해 <ruby> 루비 표현과 해당 PID를 찾고 이중의미·고유명사 번역 누락을 판정합니다.",
        "impact_weight": 68.0,
        "items_per_call": 1,
        "est_tokens_per_call": 1600,
    },
    "web_illustration_scan": {
        "module_key": "web_illustration_scan",
        "point_badge": "원문-삽화",
        "title": "원문 웹 내장 삽화 발굴 & PID 매칭",
        "description": "원문 페이지 본문의 내장 삽화 이미지와 위치(after_pid)를 찾아 서재 본문 삽화로 즉시 등록할 수 있게 합니다.",
        "impact_weight": 64.0,
        "items_per_call": 1,
        "est_tokens_per_call": 3200,
    },
    "web_page_audit": {
        "module_key": "web_page_audit",
        "point_badge": "원문-진단",
        "title": "원문 웹 강세점·개정·DOM 경계 진단",
        "description": "원문 HTML의 방점 강세점(傍点) PID, 작가 개정(改稿) Diff, 네이티브 머리말·후기 DOM 경계를 진단합니다.",
        "impact_weight": 52.0,
        "items_per_call": 1,
        "est_tokens_per_call": 2800,
    },
}

_EMPHASIS_DOT_RE = re.compile(r"^[・·•丶﹅、●○◦◉▲△※.\s]+$")
_NON_ILLUST_IMG_RE = re.compile(
    r"(icon|emoji|avatar|profile|logo|favicon|badge|button|arrow|spacer|spinner|loading|ad_|ads/|banner)",
    re.IGNORECASE,
)

BOUTEN_TOKEN_RE = re.compile(r"[（(][・·•丶﹅]+[）)]")
PIPE_RUBY_TOKEN_RE = re.compile(
    r"[|｜](?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?)[ \t]*《[^《》\r\n]{1,60}》"
)
_BRACKET_INNER_PAREN_RE = re.compile(
    r"([【\[『])"
    r"([가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・· \t]{0,30}?)"
    r"[ \t]*[（(](?!\s*[・·•丶﹅]+\s*[）)])([^）)\r\n]{1,40})[）)]"
    r"([】\]』])"
)
_WORD_CORE_PATTERN = (
    r"[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+"
    r"(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*"
)
ATTACHED_PAREN_TOKEN_RE = re.compile(
    rf"(?:([가-힣]{{1,10}})([ \t]+))?"
    rf"(【[^|｜《》【】()\r\n]{{1,30}}】|\[[^|｜《》\[\]()\r\n]{{1,30}}\]|『[^|｜《》『』()\r\n]{{1,30}}』|{_WORD_CORE_PATTERN})"
    rf"[（(](?!\s*[・·•丶﹅]+\s*[）)])([^）)\r\n]{{1,40}})[）)]"
)
UNPIPED_ANGLE_TOKEN_RE = re.compile(
    rf"(?<![|｜])(【[^|｜《》【】\r\n]{{1,30}}】|\[[^|｜《》\[\]\r\n]{{1,30}}\]|『[^|｜《》『』\r\n]{{1,30}}』|(?:[가-힣]{{1,10}}의[ \t]+)?{_WORD_CORE_PATTERN})"
    rf"《([^《》\r\n]{{1,60}})》"
)
_NON_COMPOUND_W1_SET = {
    "그런", "이런", "저런", "어떤", "모든", "다른", "같은", "작은", "많은", "적은", "높은", "낮은",
    "깊은", "넓은", "짧은", "빠른", "느린", "나쁜", "좋은", "싫은", "크게", "작게", "다시", "이미",
    "아직", "모두", "함께", "같이", "매우", "아주", "너무", "가장", "제일", "특히", "물론", "설마",
    "혹시", "과연", "역시", "결국", "마침", "방금", "지금", "오늘", "내일", "어제", "여기", "거기",
    "저기", "어디", "누구", "무엇", "우리", "너희", "그들", "자신", "서로", "혼자", "위해", "인해",
    "통해", "대해", "향해", "위한", "대한", "향한", "따른", "관한", "의한", "닮은", "내겐", "이건",
    "그건", "저건", "나의", "너의", "그의", "년의", "명의", "나도", "너도", "그도", "이도", "말도",
    "힘도", "몸도", "눈도", "손도",
}
_NON_COMPOUND_W1_END_RE = re.compile(
    r"[은는이가을를에만과와로면며고서해겐건게른운인던할한될된진신본쓴간온선힌린친긴]$"
)
_COMPOUND_CORE_RE = re.compile(r"^[가-힣・·]{1,12}$")


def suggest_ruby_paren_rewrite(translated: str, verdict: str) -> str:
    """판정 결과(legacy_paren_to_ruby / ruby_add_pipe / angle_not_ruby_fix)에 따른 안전 치환안 생성."""
    src = str(translated or "")
    if not src:
        return src
    if verdict == "legacy_paren_to_ruby":
        def _repl_attached(mm: re.Match) -> str:
            prefix = mm.group(1) or ""
            sp = mm.group(2) or ""
            core = mm.group(3)
            inside = mm.group(4).strip()
            if not inside or inside.isdigit():
                return mm.group(0)
            if prefix:
                is_bracket = core[0] in ("【", "[", "『")
                is_possessive = not is_bracket and prefix.endswith("의")
                is_compound = (
                    not is_bracket
                    and len(prefix) == 2
                    and prefix not in _NON_COMPOUND_W1_SET
                    and not _NON_COMPOUND_W1_END_RE.search(prefix)
                    and bool(_COMPOUND_CORE_RE.match(core))
                )
                if is_possessive or is_compound:
                    return f"｜{prefix}{sp}{core}《{inside}》"
                return f"{prefix}{sp}｜{core}《{inside}》"
            return f"｜{core}《{inside}》"

        def _conv_seg(seg: str) -> str:
            s1 = _BRACKET_INNER_PAREN_RE.sub(
                lambda mm: (
                    mm.group(0)
                    if (not mm.group(3).strip() or not mm.group(2).strip() or mm.group(3).strip().isdigit())
                    else f"{mm.group(1)}｜{mm.group(2).strip()}《{mm.group(3).strip()}》{mm.group(4)}"
                ),
                seg,
            )
            return ATTACHED_PAREN_TOKEN_RE.sub(_repl_attached, s1)

        parts: List[str] = []
        last = 0
        for m in PIPE_RUBY_TOKEN_RE.finditer(src):
            parts.append(_conv_seg(src[last:m.start()]))
            parts.append(m.group(0))
            last = m.end()
        parts.append(_conv_seg(src[last:]))
        return "".join(parts)
    if verdict == "ruby_add_pipe":
        return UNPIPED_ANGLE_TOKEN_RE.sub(r"｜\1《\2》", src)
    if verdict == "angle_not_ruby_fix":
        def _repl_space(mm: re.Match) -> str:
            base = mm.group(1)
            rt = mm.group(2)
            # 소유격 '일루화의 꿀' 등이 섞였더라도 앞 단어와 공백 분리
            return f"{base} 《{rt}》"

        return UNPIPED_ANGLE_TOKEN_RE.sub(_repl_space, src)
    return src


def _detect_platform(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    if "kakuyomu.jp" in host:
        return "kakuyomu"
    if "syosetu.com" in host:
        return "syosetu"
    if "novelup.plus" in host:
        return "novelup"
    if "syosetu.org" in host:
        return "hameln"
    if "alphapolis.co.jp" in host:
        return "alphapolis"
    return "generic"


def _normalize_url_variants(url: str) -> List[str]:
    clean = (url or "").split("#")[0].strip()
    if not clean:
        return []
    stripped = clean.rstrip("/")
    variants = [clean, stripped, f"{stripped}/"]
    if stripped.startswith("https://"):
        variants.append("http://" + stripped[len("https://"):])
        variants.append("http://" + stripped[len("https://"):] + "/")
    elif stripped.startswith("http://"):
        variants.append("https://" + stripped[len("http://"):])
        variants.append("https://" + stripped[len("http://"):] + "/")
    return list(dict.fromkeys(v for v in variants if v))


def _norm_compare_text(text: str) -> str:
    return re.sub(r"[\s\u3000]+", "", text or "")


def _extract_ruby_and_emphasis_from_node(node: BsTag) -> Tuple[str, str, str, List[Dict[str, str]], List[str]]:
    """
    DOM 문단 노드에서:
    - plain_text: 기존 스크래퍼와 유사한 순수 텍스트
    - paren_text: <ruby>漢字<rt>かんじ</rt></ruby> 를 '漢字(かんじ)' 형태로 보존한 원문 (하위 호환)
    - ruby_marked_text: 일반 괄호와 구분되도록 '｜漢字《かんじ》' 형태로 분리 보존한 원문
    - rubies: 실제 루비 정보 리스트 [{"base": ..., "rt": ..., "formatted": ..., "ruby_marked": ...}]
    - emphasis_texts: 방점/강세점 강조 텍스트 리스트
    """
    rubies: List[Dict[str, str]] = []
    emphasis_texts: List[str] = []

    # 1. 방점 em/span 탐색
    for em_el in node.select("em.emphasisDots, span.emphasisDots, em[class*='emphasis']"):
        txt = em_el.get_text(strip=True)
        if txt:
            emphasis_texts.append(txt)

    # 2. <ruby> 태그 순회하며 분류 및 paren_text / ruby_marked_text 조립
    # BeautifulSoup copy()는 얕은 복사이므로 문자열 재파싱으로 안전 복제
    clone_paren_root = BeautifulSoup(str(node), "html.parser")
    clone_marked_root = BeautifulSoup(str(node), "html.parser")

    for ruby_el, marked_el in zip(clone_paren_root.find_all("ruby"), clone_marked_root.find_all("ruby"), strict=False):
        rt_parts: List[str] = []
        base_parts: List[str] = []
        for child in ruby_el.children:
            if isinstance(child, NavigableString):
                base_parts.append(str(child))
            elif isinstance(child, BsTag):
                cname = (child.name or "").lower()
                if cname == "rt":
                    rt_parts.append(child.get_text())
                elif cname == "rp":
                    continue
                elif cname == "rb":
                    base_parts.append(child.get_text())
                else:
                    # 중첩 태그(예: <span class="rb"> 또는 내부 span)
                    for sub_rt in child.find_all("rt"):
                        rt_parts.append(sub_rt.get_text())
                        sub_rt.decompose()
                    for sub_rp in child.find_all("rp"):
                        sub_rp.decompose()
                    base_parts.append(child.get_text())

        base_str = "".join(base_parts).strip()
        rt_str = "".join(rt_parts).strip()

        if not base_str and not rt_str:
            continue

        if rt_str and _EMPHASIS_DOT_RE.match(rt_str):
            if base_str and base_str not in emphasis_texts:
                emphasis_texts.append(base_str)
            ruby_el.replace_with(base_str)
            if base_str:
                marked_el.replace_with("".join(ch if ch.isspace() else f"{ch}(・)" for ch in base_str))
            else:
                marked_el.replace_with("")
        elif rt_str and base_str:
            formatted = f"{base_str}({rt_str})"
            ruby_marked = f"｜{base_str}《{rt_str}》"
            rubies.append({
                "base": base_str,
                "rt": rt_str,
                "formatted": formatted,
                "ruby_marked": ruby_marked,
                "concatenated": f"{base_str}{rt_str}",
            })
            ruby_el.replace_with(formatted)
            marked_el.replace_with(ruby_marked)
        else:
            fallback_txt = base_str or rt_str
            ruby_el.replace_with(fallback_txt)
            marked_el.replace_with(fallback_txt)

    for em_el in clone_marked_root.select("em.emphasisDots, span.emphasisDots, em[class*='emphasis']"):
        txt = em_el.get_text().strip()
        if txt:
            em_el.replace_with("".join(ch if ch.isspace() else f"{ch}(・)" for ch in txt))
        else:
            em_el.decompose()

    plain_text = node.get_text().strip()
    paren_text = clone_paren_root.get_text().strip()
    ruby_marked_text = clone_marked_root.get_text().strip()
    return plain_text, paren_text, ruby_marked_text, rubies, list(dict.fromkeys(emphasis_texts))


def _resolve_img_url(img_el: BsTag, page_url: str) -> Optional[str]:
    src = (
        img_el.get("src")
        or img_el.get("data-src")
        or img_el.get("data-original")
        or img_el.get("data-lazy-src")
        or ""
    ).strip()
    if not src or src.startswith("data:image/gif"):
        return None
    if _NON_ILLUST_IMG_RE.search(src):
        return None
    cls_str = " ".join(img_el.get("class") or [])
    if _NON_ILLUST_IMG_RE.search(cls_str):
        return None
    for attr in ("width", "height"):
        raw_dim = str(img_el.get(attr) or "").strip().rstrip("px")
        if raw_dim.isdigit() and int(raw_dim) <= 24:
            return None

    if src.startswith("//"):
        src = "https:" + src
    abs_url = urljoin(page_url, src)

    # mitemin 등은 부모 <a>가 큰 이미지 뷰 페이지나 원본 이미지를 가리키는 경우가 있음
    parent_a = img_el.find_parent("a")
    if parent_a and parent_a.get("href"):
        href = str(parent_a.get("href") or "").strip()
        if href.startswith("//"):
            href = "https:" + href
        if re.search(r"\.(png|jpe?g|webp|gif)(\?|$)", href, re.IGNORECASE):
            abs_url = urljoin(page_url, href)
    return abs_url


def fetch_episode_html_for_inspection(
    ep_url: str,
    *,
    html_override: Optional[str] = None,
    timeout: int = 20,
) -> Dict[str, Any]:
    """원문 웹페이지에 방문해 HTML 텍스트와 플랫폼 정보를 안전하게 가져옵니다."""
    platform = _detect_platform(ep_url)
    if html_override is not None:
        return {
            "reachable": True,
            "http_status": 200,
            "platform": platform,
            "html": html_override,
            "ajax_body_html": None,
            "error": None,
        }

    if not is_safe_external_url(ep_url):
        raise ValueError("안전하지 않은 외부 URL입니다.")

    cookies = _get_request_cookies(ep_url)
    try:
        with requests.Session() as sess:
            resp = sess.get(ep_url, headers=DEFAULT_HEADERS, cookies=cookies, timeout=timeout)
            status_code = int(resp.status_code)
            if status_code >= 400:
                return {
                    "reachable": False,
                    "http_status": status_code,
                    "platform": platform,
                    "html": "",
                    "ajax_body_html": None,
                    "error": f"HTTP {status_code} 응답",
                }
            resp.encoding = resp.apparent_encoding
            html_text = resp.text
            ajax_html = None
            if platform == "alphapolis":
                soup = BeautifulSoup(html_text, "html.parser")
                body_el = soup.select_one("#novelBoby, #novelBody, .novel-body, .p-novel-episode__text")
                if body_el is None or not body_el.get_text(strip=True):
                    try:
                        ajax_html = _extract_alphapolis_ajax_body(sess, ep_url, html_text, soup)
                    except Exception as ajax_err:
                        logger.warning(f"[WebInspect] Alphapolis AJAX 본문 수집 실패: {ajax_err}")
            return {
                "reachable": True,
                "http_status": status_code,
                "platform": platform,
                "html": html_text,
                "ajax_body_html": ajax_html,
                "error": None,
            }
    except Exception as exc:
        return {
            "reachable": False,
            "http_status": 0,
            "platform": platform,
            "html": "",
            "ajax_body_html": None,
            "error": str(exc),
        }


def _match_db_translation(
    dom_pid: Optional[str],
    para_idx: int,
    plain_text: str,
    paren_text: str,
    db_rows: List[Translation],
    by_pid_lower: Dict[str, Translation],
    by_norm_orig: Dict[str, Translation],
) -> Tuple[Optional[Translation], str]:
    """웹 문단에 대응하는 DB Translation 행과 정규화된 PID를 찾습니다."""
    candidates_pid: List[str] = []
    if dom_pid:
        candidates_pid.append(dom_pid.strip())
    candidates_pid.extend([f"L{para_idx}", f"p{para_idx}"])

    for cand in candidates_pid:
        hit = by_pid_lower.get(cand.lower())
        if hit:
            return hit, (hit.pid or cand)

    for txt in (plain_text, paren_text):
        n_txt = _norm_compare_text(txt)
        if n_txt and n_txt in by_norm_orig:
            hit = by_norm_orig[n_txt]
            return hit, (hit.pid or dom_pid or f"L{para_idx}")

    fallback_pid = dom_pid.strip() if dom_pid else f"L{para_idx}"
    return None, fallback_pid


def parse_episode_web_features(
    ep_url: str,
    html_text: str,
    db_rows: List[Translation],
    existing_illu_rows: List[NovelIllustration],
    *,
    ajax_body_html: Optional[str] = None,
) -> Dict[str, Any]:
    """HTML에서 삽화·루비(PID)·강세점·개정 Diff·DOM 머리말/후기 경계를 정밀 추출합니다."""
    soup = BeautifulSoup(html_text or "", "html.parser")
    ep_title = _extract_episode_title_from_soup(soup)

    by_pid_lower: Dict[str, Translation] = {}
    by_norm_orig: Dict[str, Translation] = {}
    for row in db_rows:
        if row.pid:
            by_pid_lower[row.pid.strip().lower()] = row
        norm_o = _norm_compare_text(row.original or "")
        if norm_o and norm_o not in by_norm_orig:
            by_norm_orig[norm_o] = row

    existing_illu_pids = {normalize_after_pid(it.after_pid) for it in existing_illu_rows}
    existing_illu_captions = {(it.caption or "").strip() for it in existing_illu_rows if it.caption}

    # 1. 네이티브 머리말/후기 DOM 경계 탐지
    preface_els = soup.select(".p-novel__text--preface, #novel_p")
    afterword_els = soup.select(".p-novel__text--afterword, #novel_a")
    preface_pids: List[str] = []
    afterword_pids: List[str] = []

    for idx, p_el in enumerate(soup.select(".p-novel__text--preface p, #novel_p p"), start=1):
        pid = str(p_el.get("id") or f"Lp{idx}")
        if p_el.get_text(strip=True):
            preface_pids.append(pid)

    for idx, p_el in enumerate(soup.select(".p-novel__text--afterword p, #novel_a p"), start=1):
        pid = str(p_el.get("id") or f"La{idx}")
        if p_el.get_text(strip=True):
            afterword_pids.append(pid)

    # 2. 본문 컨테이너 결정
    body_containers: List[BsTag] = []
    if ajax_body_html:
        ajax_soup = BeautifulSoup(ajax_body_html, "html.parser")
        body_containers = [ajax_soup]
    else:
        syo_texts = soup.select(".p-novel__body .p-novel__text, .p-novel__text")
        if syo_texts:
            main_texts = [
                el for el in syo_texts
                if "p-novel__text--preface" not in (el.get("class") or [])
                and "p-novel__text--afterword" not in (el.get("class") or [])
            ]
            body_containers = main_texts or syo_texts
        else:
            single_body = soup.select_one(
                ".p-novel__body, #novel_honbun, .widget-episodeBody, #episode_content, "
                "#honbun, #novelBoby, #novelBody, .novel-body, .p-novel-episode__text, "
                "article, main, .content"
            )
            if single_body is not None:
                body_containers = [single_body]

    illustrations_found: List[Dict[str, Any]] = []
    ruby_paragraphs: List[Dict[str, Any]] = []
    emphasis_pids: List[Dict[str, Any]] = []
    parsed_paragraphs: List[Dict[str, Any]] = []
    seen_img_urls: Set[str] = set()

    last_pid = "TOP"
    para_idx = 0
    matched_db_ids: Set[int] = set()
    revision_modified: List[Dict[str, Any]] = []
    revision_missing_in_db: List[Dict[str, Any]] = []

    def _record_image(img_el: BsTag, after_pid_val: str, context_before_txt: str):
        img_url = _resolve_img_url(img_el, ep_url)
        if not img_url or img_url in seen_img_urls:
            return
        seen_img_urls.add(img_url)
        norm_pid = normalize_after_pid(after_pid_val)
        alt = (img_el.get("alt") or "").strip()
        already_reg = (norm_pid in existing_illu_pids) or (img_url in existing_illu_captions)
        illustrations_found.append({
            "index": len(illustrations_found) + 1,
            "img_url": img_url,
            "alt": alt,
            "after_pid": norm_pid,
            "context_before": context_before_txt[:180],
            "context_after": "",
            "already_registered": already_reg,
        })

    def _handle_paragraph_fragment(frag_soup: BsTag, dom_pid: Optional[str]):
        nonlocal last_pid, para_idx
        imgs_in_para = frag_soup.find_all("img")
        plain_text, paren_text, ruby_marked_text, rubies, emph_list = _extract_ruby_and_emphasis_from_node(frag_soup)

        # 텍스트가 없는 순수 이미지 문단인 경우 직전 문단 PID 직후로 삽화 기록
        if not plain_text:
            for img_el in imgs_in_para:
                prev_ctx = parsed_paragraphs[-1]["plain_text"] if parsed_paragraphs else ""
                _record_image(img_el, last_pid, prev_ctx)
            return

        para_idx += 1
        db_row, resolved_pid = _match_db_translation(
            dom_pid,
            para_idx,
            plain_text,
            ruby_marked_text,
            db_rows,
            by_pid_lower,
            by_norm_orig,
        )
        if not db_row and paren_text != ruby_marked_text:
            db_row, resolved_pid = _match_db_translation(
                dom_pid,
                para_idx,
                plain_text,
                paren_text,
                db_rows,
                by_pid_lower,
                by_norm_orig,
            )
        if db_row:
            matched_db_ids.add(db_row.id)

        # 직전 삽화의 context_after 채우기
        for illu in reversed(illustrations_found):
            if not illu["context_after"]:
                illu["context_after"] = plain_text[:180]
            else:
                break

        # 문단 내 이미지 처리 (텍스트와 이미지가 함께 있는 경우 해당 문단 직후)
        for img_el in imgs_in_para:
            _record_image(img_el, resolved_pid, plain_text)

        last_pid = resolved_pid
        parsed_paragraphs.append({
            "pid": resolved_pid,
            "translation_id": db_row.id if db_row else None,
            "plain_text": plain_text,
            "paren_text": paren_text,
            "ruby_marked_text": ruby_marked_text,
            "db_original": db_row.original if db_row else None,
            "db_translated": db_row.translated if db_row else None,
        })

        # 루비 표현 발견 시 PID 기반 기록
        if rubies:
            db_orig = (db_row.original if db_row else "") or ""
            annotated_rubies: List[Dict[str, Any]] = []
            has_concat = False
            has_paren_ruby = False
            for rb in rubies:
                concat_hit = bool(
                    db_orig
                    and rb["concatenated"] in db_orig
                    and rb["formatted"] not in db_orig
                    and rb["ruby_marked"] not in db_orig
                )
                paren_hit = bool(
                    db_orig
                    and rb["formatted"] in db_orig
                    and rb["ruby_marked"] not in db_orig
                )
                if concat_hit:
                    has_concat = True
                if paren_hit:
                    has_paren_ruby = True
                annotated_rubies.append({
                    **rb,
                    "is_concatenated_in_db": concat_hit,
                    "is_paren_ruby_in_db": paren_hit,
                })
            db_trans = db_row.translated if db_row else None
            suggested_trans = None
            if db_trans and ("(" in db_trans or "（" in db_trans):
                cand = suggest_ruby_paren_rewrite(db_trans, "legacy_paren_to_ruby")
                if cand != db_trans:
                    suggested_trans = cand
            ruby_paragraphs.append({
                "pid": resolved_pid,
                "translation_id": db_row.id if db_row else None,
                "rubies": annotated_rubies,
                "has_concatenated_in_db": has_concat,
                "has_paren_ruby_in_db": has_paren_ruby,
                "plain_original": plain_text,
                "clean_original_with_parens": paren_text,
                "ruby_marked_original": ruby_marked_text,
                "db_original": db_row.original if db_row else None,
                "db_translated": db_trans,
                "suggested_translated": suggested_trans,
            })

        if emph_list:
            emphasis_pids.append({
                "pid": resolved_pid,
                "translation_id": db_row.id if db_row else None,
                "emphasized_texts": emph_list,
                "original": paren_text,
                "translated": db_row.translated if db_row else None,
            })

        # 원문 개정 Diff 체크
        if db_row is None and db_rows:
            revision_missing_in_db.append({
                "pid": resolved_pid,
                "web_text": paren_text[:220],
            })
        elif db_row is not None:
            norm_web_plain = _norm_compare_text(plain_text)
            norm_web_paren = _norm_compare_text(paren_text)
            norm_db_orig = _norm_compare_text(db_row.original or "")
            if norm_db_orig and norm_db_orig not in (norm_web_plain, norm_web_paren):
                revision_modified.append({
                    "pid": resolved_pid,
                    "translation_id": db_row.id,
                    "web_text": paren_text[:220],
                    "db_original": (db_row.original or "")[:220],
                    "db_translated": (db_row.translated or "")[:300],
                })

    for container in body_containers:
        p_tags = container.find_all("p")
        if p_tags:
            # 컨테이너 내 <p> 밖의 직계 <img> + <p> 순서대로 순회
            for node in container.descendants:
                if isinstance(node, BsTag):
                    if node.name == "p":
                        raw_id = str(node.get("id") or "").strip() or None
                        if raw_id and raw_id.isdigit():
                            raw_id = f"L{raw_id}"
                        _handle_paragraph_fragment(node, raw_id)
                    elif node.name == "img" and node.find_parent("p") is None:
                        prev_ctx = parsed_paragraphs[-1]["plain_text"] if parsed_paragraphs else ""
                        _record_image(node, last_pid, prev_ctx)
        else:
            raw_html = container.decode_contents() if isinstance(container, BsTag) else str(container)
            if re.search(r"<br\s*/?>", raw_html, flags=re.IGNORECASE):
                chunks = re.split(r"<br\s*/?>", raw_html, flags=re.IGNORECASE)
            else:
                chunks = raw_html.splitlines()
            for c_idx, chunk in enumerate(chunks, start=1):
                c_soup = BeautifulSoup(f"<div>{chunk}</div>", "html.parser")
                div_el = c_soup.find("div")
                if div_el:
                    _handle_paragraph_fragment(div_el, f"L{c_idx}")

    removed_from_web = [
        {
            "pid": r.pid or "",
            "translation_id": r.id,
            "db_original": (r.original or "")[:220],
        }
        for r in db_rows
        if r.id not in matched_db_ids
    ]

    # 본문 외 머리말/후기 링크 등 기타 정보
    external_links: List[str] = []
    for box in (*preface_els, *afterword_els):
        for a_el in box.find_all("a", href=True):
            href = str(a_el.get("href") or "").strip()
            if href.startswith("http") and href not in external_links:
                external_links.append(href)

    return {
        "episode_title": ep_title,
        "total_web_paragraphs": len(parsed_paragraphs),
        "total_db_paragraphs": len(db_rows),
        "illustrations_found": illustrations_found,
        "ruby_paragraphs": ruby_paragraphs,
        "ruby_pids": [r["pid"] for r in ruby_paragraphs],
        "extra_diagnostics": {
            "emphasis_pids": emphasis_pids,
            "revision_diff": {
                "changed_count": len(revision_modified) + len(revision_missing_in_db) + len(removed_from_web),
                "modified": revision_modified[:20],
                "added_on_web": revision_missing_in_db[:20],
                "removed_from_web": removed_from_web[:20],
            },
            "dom_sections": {
                "has_native_preface": bool(preface_els or preface_pids),
                "preface_pids": preface_pids[:30],
                "has_native_afterword": bool(afterword_els or afterword_pids),
                "afterword_pids": afterword_pids[:30],
            },
            "external_links": external_links[:15],
        },
        "parsed_paragraphs": parsed_paragraphs,
    }


def _upsert_web_evaluation(
    db: Session,
    *,
    module_key: str,
    entity_key: str,
    folder_name: Optional[str],
    target_url: Optional[str],
    verdict: str,
    confidence: Optional[float],
    applied: int,
    payload: Dict[str, Any],
) -> DecisionEvaluation:
    now_ts = int(time.time())
    payload_str = json.dumps(payload, ensure_ascii=False)
    existing = (
        db.query(DecisionEvaluation)
        .filter(
            DecisionEvaluation.module_key == module_key,
            DecisionEvaluation.entity_key == entity_key,
        )
        .first()
    )
    if existing:
        existing.folder_name = folder_name
        existing.target_url = target_url
        existing.verdict = verdict
        existing.confidence = confidence
        existing.applied = applied
        existing.payload_json = payload_str
        existing.updated_at = now_ts
        return existing

    row = DecisionEvaluation(
        module_key=module_key,
        entity_key=entity_key,
        folder_name=folder_name,
        target_url=target_url,
        verdict=verdict,
        confidence=confidence,
        score=None,
        applied=applied,
        payload_json=payload_str,
        created_at=now_ts,
        updated_at=now_ts,
    )
    db.add(row)
    db.flush()
    return row


def inspect_original_episode_web(
    db: Session,
    *,
    url: Optional[str] = None,
    folder_name: Optional[str] = None,
    html_override: Optional[str] = None,
    run_decision_api: bool = True,
    auto_save_eval: bool = True,
    stop_check: Optional[Callable[[], bool]] = None,
    target_modules: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    원문 웹페이지를 방문하여:
    1) 삽화 찾기 가능 여부 및 내장 삽화·PID 추출
    2) 본문 내 `<ruby>` 루비 표현 여부 및 PID 목록 반환
    3) 강세점(傍点)·원문 개정 Diff·네이티브 머리말/후기 DOM 경계 진단
    및 선택적으로 Gemini Decisions API를 호출해 검수 대기열(`DecisionEvaluation`)을 생성합니다.
    """
    target_url = (url or "").strip()
    target_folder = (folder_name or "").strip() or None

    if not target_url and target_folder:
        latest_row = (
            db.query(Translation)
            .filter(Translation.folderName == target_folder, Translation.url.isnot(None))
            .order_by(Translation.id.desc())
            .first()
        )
        if latest_row:
            target_url = latest_row.url

    if not target_url:
        raise ValueError("검사할 회차 URL을 입력하거나 번역된 소설 폴더를 선택해주세요.")

    url_variants = _normalize_url_variants(target_url)
    db_rows = (
        db.query(Translation)
        .filter(Translation.url.in_(url_variants))
        .order_by(Translation.id.asc())
        .all()
    )
    if not target_folder and db_rows:
        target_folder = db_rows[0].folderName

    existing_illus = (
        db.query(NovelIllustration)
        .filter(NovelIllustration.chapter_url.in_(url_variants))
        .all()
    )

    fetch_res = fetch_episode_html_for_inspection(target_url, html_override=html_override)
    if not fetch_res["reachable"]:
        return {
            "status": "unreachable",
            "reachable": False,
            "http_status": fetch_res["http_status"],
            "platform": fetch_res["platform"],
            "url": target_url,
            "folder_name": target_folder,
            "error": fetch_res["error"],
            "capabilities": {
                "can_find_illustrations": False,
                "can_find_ruby_pids": False,
                "can_inspect_extras": False,
            },
            "illustrations_found": [],
            "ruby_paragraphs": [],
            "ruby_pids": [],
            "extra_diagnostics": {},
            "created_evaluations": [],
            "decisions_api_used": 0,
        }

    parsed = parse_episode_web_features(
        target_url,
        fetch_res["html"],
        db_rows,
        existing_illus,
        ajax_body_html=fetch_res.get("ajax_body_html"),
    )

    created_eval_ids: List[int] = []
    calls_used = 0
    deferred_modules: List[str] = []
    partial_blocked_modules: List[str] = []
    safety_errors: Dict[str, str] = {}
    active_modules = (
        set(target_modules)
        if target_modules is not None
        else {"web_ruby_audit", "web_illustration_scan", "web_page_audit"}
    )

    ep_title = parsed["episode_title"] or (db_rows[0].title if db_rows else "") or target_url
    ruby_paras = parsed["ruby_paragraphs"]
    illus = parsed["illustrations_found"]
    extras = parsed["extra_diagnostics"]

    # Decisions API 호출: 1) 루비 표현 판정 (12 PID 청크 + 400 안전 차단 시 1회 반분할 후 미통과 시 대기 거치)
    if auto_save_eval and ruby_paras and "web_ruby_audit" in active_modules:
        ruby_batch = ruby_paras[:36]
        indexed_ruby = list(enumerate(ruby_batch))
        ok_ruby_map: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
        partial_ruby_blocked = False
        ruby_items_to_save: List[Tuple[int, Dict[str, Any]]] = indexed_ruby

        if run_decision_api:
            def _call_ruby_sub_batch(
                sub_items: List[Tuple[int, Dict[str, Any]]],
            ) -> Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]]:
                lines = [
                    f"일본어 웹소설 '{target_folder or '미상'}' ({ep_title}) 본문에서 원문 <ruby> 태그가 포함된 문단들입니다.",
                    "루비 유형 기준: double_meaning(작가의 중의적 연출·별명·이명 루비, 번역문에 ｜단어《루비》 병기 필수), proper_noun(인물·지명·스킬 등 고유명사 독음), standard_furigana(일반 일본어 단순 후리가나).",
                    "수정(fix) 기준: 루비 의미 누락·병합 오역 또는 일반 괄호()와의 혼용 때문에 번역문 수정이 필요하면 예, 아니면 아니오.",
                    "",
                ]
                questions: Dict[str, Dict[str, Any]] = {}
                local_map: Dict[int, int] = {}
                for local_idx, (orig_idx, rp) in enumerate(sub_items, start=1):
                    r_desc = ", ".join(f"｜{r['base']}《{r['rt']}》" for r in rp["rubies"][:6])
                    lines.append(
                        f"[PID:{rp['pid']}] 루비=[{r_desc}] | 원문: {rp['ruby_marked_original'][:220]} | "
                        f"현재번역: {(rp['db_translated'] or '(미번역)')[:220]}"
                    )
                    questions[f"cat_{local_idx}"] = {
                        "type": "choice",
                        "instructions": f"{rp['pid']} 루비 유형",
                        "criteria": {
                            "double_meaning": "중의적 연출·이명 루비",
                            "proper_noun": "고유명사 독음",
                            "standard_furigana": "일반 한자 후리가나",
                        },
                    }
                    questions[f"fix_{local_idx}"] = {
                        "type": "noul",
                        "instructions": f"{rp['pid']} 루비 번역 수정 필요?",
                    }
                    local_map[local_idx] = orig_idx

                res = call_decisions_api(
                    "\n".join(lines),
                    questions,
                    module_key="web_ruby_audit",
                    target_label=f"원문 루비 검수 ({ep_title[:45]}, {len(sub_items)}개 PID)",
                    items_processed=len(sub_items),
                    hits_counter=lambda ans: sum(
                        1
                        for k, v in ans.items()
                        if k.startswith("fix_") and isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.65
                    ),
                    stop_check=stop_check,
                )
                answers = res.get("answers") or {}
                out_ans: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
                for local_idx, orig_idx in local_map.items():
                    out_ans[orig_idx] = (
                        answers.get(f"cat_{local_idx}") or {},
                        answers.get(f"fix_{local_idx}") or {},
                    )
                return out_ans

            blocked_ruby: List[Tuple[int, Dict[str, Any]]] = []
            last_ruby_err: Optional[str] = None
            ruby_chunks = [
                indexed_ruby[i : i + WEB_RUBY_CHUNK_SIZE]
                for i in range(0, len(indexed_ruby), WEB_RUBY_CHUNK_SIZE)
            ]
            for ruby_chunk in ruby_chunks:
                split_ruby = run_with_one_half_split(ruby_chunk, _call_ruby_sub_batch, stop_check=stop_check)
                calls_used += int(split_ruby["calls"])
                for ok, sub_items, sub_res, err_msg in split_ruby["outcomes"]:
                    if ok and isinstance(sub_res, dict):
                        ok_ruby_map.update(sub_res)
                    else:
                        blocked_ruby.extend(sub_items)
                        if err_msg:
                            last_ruby_err = err_msg

            if blocked_ruby and not ok_ruby_map:
                deferred_modules.append("web_ruby_audit")
                safety_errors["web_ruby_audit"] = last_ruby_err or "safety_blocked"
                ruby_items_to_save = []
            elif blocked_ruby:
                partial_ruby_blocked = True
                partial_blocked_modules.append("web_ruby_audit")
                safety_errors["web_ruby_audit"] = last_ruby_err or "partial_safety_blocked"
                ruby_items_to_save = [(orig_idx, rp) for orig_idx, rp in indexed_ruby if orig_idx in ok_ruby_map]

        for orig_idx, rp in ruby_items_to_save:
            cat_ans, fix_ans = ok_ruby_map.get(orig_idx, ({}, {}))
            has_orig_issue = bool(rp["has_concatenated_in_db"] or rp.get("has_paren_ruby_in_db"))
            ruby_cat = str(cat_ans.get("choice") or ("proper_noun" if has_orig_issue else "standard_furigana"))
            fix_prob = float(fix_ans.get("noul") or (0.85 if has_orig_issue else 0.35))
            cat_conf = float(cat_ans.get("confidence") or 0.85)
            verdict = ruby_cat if (fix_prob < 0.65 and not has_orig_issue) else f"{ruby_cat}_fix"
            conf = round(max(cat_conf, fix_prob), 4)
            is_actionable = fix_prob >= 0.65 or ruby_cat in ("double_meaning", "proper_noun") or has_orig_issue
            ev = _upsert_web_evaluation(
                db,
                module_key="web_ruby_audit",
                entity_key=f"ruby:{target_url}:{rp['pid']}",
                folder_name=target_folder,
                target_url=target_url,
                verdict=verdict,
                confidence=conf,
                applied=0 if is_actionable else 1,
                payload={
                    "episode_title": ep_title,
                    "pid": rp["pid"],
                    "translation_id": rp["translation_id"],
                    "rubies": rp["rubies"],
                    "has_concatenated_in_db": rp["has_concatenated_in_db"],
                    "has_paren_ruby_in_db": rp.get("has_paren_ruby_in_db", False),
                    "plain_original": rp["plain_original"],
                    "clean_original_with_parens": rp["clean_original_with_parens"],
                    "ruby_marked_original": rp["ruby_marked_original"],
                    "db_original": rp["db_original"],
                    "db_translated": rp["db_translated"],
                    "suggested_translated": rp.get("suggested_translated"),
                    "ruby_category": ruby_cat,
                    "fix_probability": round(fix_prob, 3),
                    "partial_safety_skipped": partial_ruby_blocked,
                },
            )
            created_eval_ids.append(ev.id)

    # Decisions API 호출: 2) 본문 내장 삽화 발굴 & PID 판정 (400 안전 차단 시 1회 반분할 후 미통과 시 대기 거치)
    unregistered_illus = [il for il in illus if not il["already_registered"]]
    if auto_save_eval and unregistered_illus and "web_illustration_scan" in active_modules:
        illus_batch = unregistered_illus[:15]
        indexed_illus = list(enumerate(illus_batch))
        ok_illu_map: Dict[int, Dict[str, Any]] = {}
        partial_illu_blocked = False
        illus_to_save: List[Tuple[int, Dict[str, Any]]] = indexed_illus

        if run_decision_api:
            def _call_illu_sub_batch(sub_items: List[Tuple[int, Dict[str, Any]]]) -> Dict[int, Dict[str, Any]]:
                lines = [
                    f"일본어 웹소설 '{target_folder or '미상'}' ({ep_title}) 원문 페이지에서 감지된 이미지 목록입니다.",
                    "각 이미지가 소설 본문 삽화(스토리 일러스트)인지 아니면 배너/장식 아이콘인지 판별하세요.",
                    "",
                ]
                questions: Dict[str, Dict[str, Any]] = {}
                local_map: Dict[int, int] = {}
                for local_idx, (orig_idx, il) in enumerate(sub_items, start=1):
                    lines.append(
                        f"[IMG_{local_idx}] after_pid={il['after_pid']} | url={il['img_url']} | alt={il['alt']} | "
                        f"이전문단: {il['context_before'][:120]} | 다음문단: {il['context_after'][:120]}"
                    )
                    questions[f"is_illu_{local_idx}"] = {
                        "type": "noul",
                        "instructions": f"IMG_{local_idx}는 작품 본문 흐름에 속한 실제 소설 삽화입니까?",
                    }
                    local_map[local_idx] = orig_idx

                res = call_decisions_api(
                    "\n".join(lines),
                    questions,
                    module_key="web_illustration_scan",
                    target_label=f"원문 삽화 판별 ({ep_title[:45]}, {len(sub_items)}장)",
                    items_processed=len(sub_items),
                    hits_counter=lambda ans: sum(
                        1 for v in ans.values() if isinstance(v, dict) and float(v.get("noul") or 0.0) >= 0.65
                    ),
                    stop_check=stop_check,
                )
                answers = res.get("answers") or {}
                out_ans: Dict[int, Dict[str, Any]] = {}
                for local_idx, orig_idx in local_map.items():
                    out_ans[orig_idx] = answers.get(f"is_illu_{local_idx}") or {}
                return out_ans

            split_illu = run_with_one_half_split(indexed_illus, _call_illu_sub_batch, stop_check=stop_check)
            calls_used += int(split_illu["calls"])
            blocked_illus: List[Tuple[int, Dict[str, Any]]] = []
            last_illu_err: Optional[str] = None
            for ok, sub_items, sub_res, err_msg in split_illu["outcomes"]:
                if ok and isinstance(sub_res, dict):
                    ok_illu_map.update(sub_res)
                else:
                    blocked_illus.extend(sub_items)
                    if err_msg:
                        last_illu_err = err_msg

            if blocked_illus and not ok_illu_map:
                deferred_modules.append("web_illustration_scan")
                safety_errors["web_illustration_scan"] = last_illu_err or "safety_blocked"
                illus_to_save = []
            elif blocked_illus:
                partial_illu_blocked = True
                partial_blocked_modules.append("web_illustration_scan")
                safety_errors["web_illustration_scan"] = last_illu_err or "partial_safety_blocked"
                illus_to_save = [(orig_idx, il) for orig_idx, il in indexed_illus if orig_idx in ok_illu_map]

        for orig_idx, il in illus_to_save:
            ans = ok_illu_map.get(orig_idx) or {}
            prob = float(ans.get("noul") or 0.88)
            verdict = "story_illustration" if prob >= 0.60 else "non_story_image"
            ev = _upsert_web_evaluation(
                db,
                module_key="web_illustration_scan",
                entity_key=f"web_illu:{target_url}:{il['after_pid']}:{il['index']}",
                folder_name=target_folder,
                target_url=target_url,
                verdict=verdict,
                confidence=round(prob if verdict == "story_illustration" else 1.0 - prob, 4),
                applied=0 if verdict == "story_illustration" else 1,
                payload={
                    "episode_title": ep_title,
                    "img_url": il["img_url"],
                    "alt": il["alt"],
                    "recommended_pid": il["after_pid"],
                    "context_before": il["context_before"],
                    "context_after": il["context_after"],
                    "caption": il["alt"] or f"{ep_title} 원문 삽화 #{il['index']}",
                    "partial_safety_skipped": partial_illu_blocked,
                },
            )
            created_eval_ids.append(ev.id)

    # 3) 강세점 · 개정 Diff · DOM 경계 진단 기록
    rev_cnt = int(extras["revision_diff"]["changed_count"])
    emph_cnt = len(extras["emphasis_pids"])
    dom_sec = extras["dom_sections"]
    if (
        auto_save_eval
        and "web_page_audit" in active_modules
        and (rev_cnt > 0 or emph_cnt > 0 or dom_sec["has_native_preface"] or dom_sec["has_native_afterword"])
    ):
        ev = _upsert_web_evaluation(
            db,
            module_key="web_page_audit",
            entity_key=f"webp:{target_url}",
            folder_name=target_folder,
            target_url=target_url,
            verdict="web_findings_detected",
            confidence=0.92,
            applied=0,
            payload={
                "episode_title": ep_title,
                "platform": fetch_res["platform"],
                "emphasis_pids": extras["emphasis_pids"],
                "revision_diff": extras["revision_diff"],
                "dom_sections": dom_sec,
                "external_links": extras["external_links"],
            },
        )
        created_eval_ids.append(ev.id)

    if auto_save_eval:
        db.commit()

    return {
        "status": "success",
        "reachable": True,
        "http_status": fetch_res["http_status"],
        "platform": fetch_res["platform"],
        "url": target_url,
        "folder_name": target_folder,
        "episode_title": ep_title,
        "capabilities": {
            "can_find_illustrations": True,
            "illustrations_count": len(illus),
            "unregistered_illustrations_count": len(unregistered_illus),
            "can_find_ruby_pids": True,
            "ruby_paragraph_count": len(ruby_paras),
            "concatenated_ruby_count": sum(1 for r in ruby_paras if r["has_concatenated_in_db"]),
            "emphasis_paragraph_count": emph_cnt,
            "revision_changed_count": rev_cnt,
            "has_native_preface_or_afterword": bool(dom_sec["has_native_preface"] or dom_sec["has_native_afterword"]),
        },
        "illustrations_found": illus,
        "ruby_paragraphs": ruby_paras,
        "ruby_pids": parsed["ruby_pids"],
        "extra_diagnostics": extras,
        "created_evaluations": created_eval_ids,
        "decisions_api_used": calls_used,
        "deferred_modules": deferred_modules,
        "partial_blocked_modules": partial_blocked_modules,
        "safety_errors": safety_errors,
    }


def download_and_store_web_illustration(
    db: Session,
    *,
    book_name: str,
    chapter_url: str,
    chapter_title: str,
    img_url: str,
    after_pid: str,
    caption: str = "",
) -> NovelIllustration:
    """원문 페이지에서 찾은 삽화 이미지를 다운로드해 NovelIllustration으로 안전하게 등록합니다."""
    import base64

    if not is_safe_external_url(img_url):
        raise ValueError(f"안전하지 않은 이미지 URL입니다: {img_url}")

    cookies = _get_request_cookies(img_url)
    headers = {**DEFAULT_HEADERS, "Referer": chapter_url}
    resp = requests.get(img_url, headers=headers, cookies=cookies, timeout=20)
    resp.raise_for_status()
    if len(resp.content) > 20 * 1024 * 1024:
        raise ValueError("이미지 용량이 20MB 제한을 초과합니다.")

    b64_str = base64.b64encode(resp.content).decode("ascii")
    stored = store_illustration_image(book_name, image_base64=b64_str)
    now_ts = int(time.time())
    norm_pid = normalize_after_pid(after_pid)
    max_sort = (
        db.query(func.max(NovelIllustration.sort_order))
        .filter(NovelIllustration.chapter_url == chapter_url)
        .scalar()
    )
    next_sort = int(max_sort + 1) if max_sort is not None else 0

    illu = NovelIllustration(
        book_name=book_name,
        chapter_url=chapter_url,
        chapter_title=chapter_title or "",
        after_pid=norm_pid,
        sort_order=next_sort,
        caption=(caption or "").strip(),
        file_rel_path=stored["file_rel_path"],
        mime_type=stored["mime_type"],
        width=stored["width"],
        height=stored["height"],
        file_size=stored["file_size"],
        created_at=now_ts,
        updated_at=now_ts,
    )
    db.add(illu)
    db.flush()
    return illu


DEFAULT_LAST_WEB_BOOK = "음침남이었던 나의 청춘 리벤지 ~천사 그자체 그녀와 함께하는 Re라이프~"
WEB_TRAVERSAL_STATE_KEY = "decisions_web_traversal_state"
_WEB_TRAVERSAL_SLEEP_SEC = 0.35


def get_all_web_books_with_meta(db: Session) -> Tuple[List[Dict[str, Any]], Set[str]]:
    """
    원문 웹페이지 방문 특화 모듈 전용 전체 작품 목록을 가나다순으로 반환합니다.
    (다른 모듈과 달리 검열 서재 `ManualTranslationNovel` 작품도 예외적으로 포함합니다.)
    """
    censored_set: Set[str] = {
        r[0]
        for r in db.query(ManualTranslationNovel.folderName)
        .filter(ManualTranslationNovel.folderName.isnot(None))
        .all()
        if r[0]
    }
    rows = (
        db.query(
            Translation.folderName,
            func.count(func.distinct(Translation.url)).label("ep_cnt"),
        )
        .filter(
            Translation.folderName.isnot(None),
            Translation.folderName != "",
            Translation.folderName != "미분류",
            Translation.url.isnot(None),
        )
        .group_by(Translation.folderName)
        .all()
    )
    items = [
        {
            "folder_name": fname,
            "is_censored": fname in censored_set,
            "episode_count": int(ep_cnt or 0),
        }
        for fname, ep_cnt in rows
        if fname
    ]
    items.sort(key=lambda x: x["folder_name"])
    for idx, item in enumerate(items, start=1):
        item["index"] = idx
    return items, censored_set


def _save_web_traversal_state(db: Session, state: Dict[str, Any]) -> None:
    state["updated_at"] = int(time.time())
    raw = json.dumps(state, ensure_ascii=False)
    row = db.get(RemoteSetting, WEB_TRAVERSAL_STATE_KEY)
    if row:
        row.value = raw
    else:
        db.add(RemoteSetting(key=WEB_TRAVERSAL_STATE_KEY, value=raw))
    db.commit()


def _load_or_init_web_traversal_state(
    db: Session,
    all_book_names: List[str],
    censored_set: Set[str],
) -> Dict[str, Any]:
    row = db.get(RemoteSetting, WEB_TRAVERSAL_STATE_KEY)
    if row and row.value:
        try:
            parsed = json.loads(row.value)
            if isinstance(parsed, dict):
                parsed.setdefault("last_book", None)
                parsed.setdefault("known_books", [])
                parsed.setdefault("queued_books", [])
                parsed.setdefault("visited_books", [])
                return parsed
        except Exception:
            pass

    # 최초 초기화: 운영 DB에 기본 마지막 작품이 존재하면 커서를 해당 작품으로 자동 세팅하고
    # 기존 일반 서재 작품만 known_books로 등록해, 신규 편입된 검열서재 작품이 즉시 표시되도록 함.
    if DEFAULT_LAST_WEB_BOOK in all_book_names:
        init_state: Dict[str, Any] = {
            "last_book": DEFAULT_LAST_WEB_BOOK,
            "known_books": [b for b in all_book_names if b not in censored_set],
            "queued_books": [],
            "visited_books": [b for b in all_book_names if b not in censored_set and b <= DEFAULT_LAST_WEB_BOOK],
            "updated_at": int(time.time()),
        }
    else:
        init_state = {
            "last_book": None,
            "known_books": list(all_book_names),
            "queued_books": [],
            "visited_books": [],
            "updated_at": int(time.time()),
        }

    if all_book_names:
        _save_web_traversal_state(db, init_state)
    return init_state


def get_web_traversal_status(db: Session) -> Dict[str, Any]:
    """원문 웹페이지 가나다순 작품 순회 상태(전체 작품·검열서재 포함·마지막 작품·신규 작품·대기열)를 반환합니다."""
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    meta_map = {b["folder_name"]: b for b in books_meta}

    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)
    known_set = set(state.get("known_books") or [])
    visited_set = set(state.get("visited_books") or [])

    # 기존 web_* 평가 기록이 있는 작품도 방문 참고 정보로 집계
    eval_book_rows = (
        db.query(DecisionEvaluation.folder_name, func.count(func.distinct(DecisionEvaluation.target_url)))
        .filter(
            DecisionEvaluation.module_key.in_(list(WEB_MODULE_SPECS.keys())),
            DecisionEvaluation.folder_name.isnot(None),
        )
        .group_by(DecisionEvaluation.folder_name)
        .all()
    )
    eval_eps_map = {fn: int(cnt or 0) for fn, cnt in eval_book_rows if fn}

    queued_names = sorted(b for b in set(state.get("queued_books") or []) if b in meta_map)
    queued_set = set(queued_names)
    newly_added_names = [b for b in all_book_names if b not in known_set and b not in queued_set]

    last_book = state.get("last_book")
    if last_book is not None and not str(last_book).strip():
        last_book = None

    if last_book:
        after_last = [b for b in all_book_names if b > last_book]
    else:
        after_last = list(all_book_names)

    next_book = after_last[0] if after_last else (all_book_names[0] if all_book_names else None)
    last_book_index = meta_map[last_book]["index"] if last_book in meta_map else None
    next_book_index = meta_map[next_book]["index"] if next_book in meta_map else None

    def _enrich(name: str) -> Dict[str, Any]:
        m = meta_map[name]
        return {
            **m,
            "visited": (name in visited_set) or (eval_eps_map.get(name, 0) > 0),
            "evaluated_episodes": eval_eps_map.get(name, 0),
        }

    total_books = len(books_meta)
    censored_book_count = sum(1 for b in books_meta if b["is_censored"])
    normal_book_count = total_books - censored_book_count
    total_episodes = sum(b["episode_count"] for b in books_meta)

    return {
        "total_books": total_books,
        "normal_book_count": normal_book_count,
        "censored_book_count": censored_book_count,
        "total_episodes": total_episodes,
        "last_book": last_book,
        "last_book_index": last_book_index,
        "next_book": next_book,
        "next_book_index": next_book_index,
        "remaining_after_last": len(after_last),
        "newly_added_books": [_enrich(b) for b in newly_added_names],
        "newly_added_count": len(newly_added_names),
        "queued_books": [_enrich(b) for b in queued_names],
        "queued_count": len(queued_names),
        "all_books": [_enrich(b) for b in all_book_names],
    }


def queue_new_web_books(
    db: Session,
    *,
    books: Optional[List[str]] = None,
    replace: bool = False,
) -> Dict[str, Any]:
    """새로 추가된 작품들(또는 지정된 작품 목록)만 웹 순회 대기열에 등록합니다."""
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    valid_set = set(all_book_names)

    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)
    known_set = set(state.get("known_books") or [])
    cur_queue = set() if replace else {b for b in (state.get("queued_books") or []) if b in valid_set}

    if books is not None:
        targets = [b for b in books if b in valid_set]
    else:
        targets = [b for b in all_book_names if b not in known_set and b not in cur_queue]

    for b in targets:
        cur_queue.add(b)
        known_set.add(b)

    state["queued_books"] = sorted(cur_queue)
    state["known_books"] = sorted(known_set)
    _save_web_traversal_state(db, state)
    return {
        "added_count": len(targets),
        "added_books": sorted(targets),
        "status": get_web_traversal_status(db),
    }


def acknowledge_new_web_books(
    db: Session,
    *,
    books: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """새로 추가된 작품 표시를 대기열에 넣지 않고 확인 처리(신규 해제)합니다."""
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    valid_set = set(all_book_names)

    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)
    known_set = set(state.get("known_books") or [])
    targets = [b for b in (books if books is not None else all_book_names) if b in valid_set and b not in known_set]
    for b in targets:
        known_set.add(b)

    state["known_books"] = sorted(known_set)
    _save_web_traversal_state(db, state)
    return {
        "acknowledged_count": len(targets),
        "status": get_web_traversal_status(db),
    }


def remove_from_web_queue(
    db: Session,
    *,
    folder_name: Optional[str] = None,
    clear_all: bool = False,
) -> Dict[str, Any]:
    """웹 순회 대기열에서 특정 작품을 제거하거나 전체 비웁니다."""
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)

    if clear_all:
        state["queued_books"] = []
    elif folder_name:
        state["queued_books"] = [b for b in (state.get("queued_books") or []) if b != folder_name]

    _save_web_traversal_state(db, state)
    return {"status": get_web_traversal_status(db)}


def set_web_last_book(db: Session, folder_name: Optional[str]) -> Dict[str, Any]:
    """웹 순회의 마지막으로 완료한 작품 커서를 지정(또는 None으로 초기화)합니다."""
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)
    clean_name = (folder_name or "").strip() or None
    if clean_name and clean_name not in all_book_names:
        raise ValueError(f"작품을 찾을 수 없습니다: {clean_name}")
    state["last_book"] = clean_name
    _save_web_traversal_state(db, state)
    return {"status": get_web_traversal_status(db)}


def _record_book_traversal_completed(
    db: Session,
    book_name: str,
    *,
    update_last_cursor: bool,
) -> None:
    books_meta, censored_set = get_all_web_books_with_meta(db)
    all_book_names = [b["folder_name"] for b in books_meta]
    state = _load_or_init_web_traversal_state(db, all_book_names, censored_set)
    if update_last_cursor:
        state["last_book"] = book_name
    queued = [b for b in (state.get("queued_books") or []) if b != book_name]
    visited = sorted(set(state.get("visited_books") or []) | {book_name})
    known = sorted(set(state.get("known_books") or []) | {book_name})
    state["queued_books"] = queued
    state["visited_books"] = visited
    state["known_books"] = known
    _save_web_traversal_state(db, state)


def run_web_books_traversal_bg(
    *,
    mode: str = "from_last",
    module_key: Optional[str] = None,
    book_count: int = 5,
    episodes_per_book: int = 0,
    books: Optional[List[str]] = None,
    run_decision_api: bool = True,
    reserve_rpd: int = 500,
    stop_at_reset: bool = True,
    task_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    원문 웹페이지 특화 모듈 전용 가나다순 작품 단위 순회 워커.
    - 검열 서재(`ManualTranslationNovel`)를 예외적으로 포함하여 전체 작품을 가나다순 순회합니다.
    - mode='from_last': 마지막 완료 작품 다음 가나다순부터 `book_count`개 작품 수행 (완료 시 커서 자동 갱신).
    - mode='queue_only': 새로 추가되어 대기열(`queued_books`)에 담긴 작품만 순회 (메인 가나다순 커서는 유지).
    - mode='selected': 지정된 `books` 목록만 가나다순 순회.
    """
    all_web_mods = {"web_ruby_audit", "web_illustration_scan", "web_page_audit"}
    if module_key and module_key in all_web_mods:
        target_modules = {module_key}
    else:
        target_modules = set(all_web_mods)

    needs_api_quota = bool(run_decision_api and target_modules != {"web_page_audit"})
    initial_window_start_ts = int(get_decision_quota_summary().get("window_start_ts") or 0)

    def _is_cancelled() -> bool:
        return bool(task_id and task_manager.is_cancelled(task_id))

    def _check_quota_stop() -> Optional[str]:
        if not needs_api_quota:
            return None
        q_info = get_decision_quota_summary()
        cur_win = int(q_info.get("window_start_ts") or 0)
        if stop_at_reset and initial_window_start_ts and cur_win and cur_win != initial_window_start_ts:
            rh = int(q_info.get("quota_reset_hour") or 16)
            disp_h = rh if rh <= 12 else rh - 12
            return f"quota_reset_reached (API 초기화 정각 오후 {disp_h}시 도달로 안전 중지)"
        if int(q_info.get("remaining_rpd") or 0) <= reserve_rpd:
            return f"reserve_rpd_reached (남은 RPD {q_info['remaining_rpd']} <= 보존 {reserve_rpd})"
        return None

    db = sdb.SessionLocal()
    try:
        status = get_web_traversal_status(db)
        all_book_names = [b["folder_name"] for b in status["all_books"]]
        valid_set = set(all_book_names)

        if mode == "queue_only":
            cand_books = [b["folder_name"] for b in status["queued_books"]]
            target_books = cand_books[:book_count] if book_count > 0 else cand_books
        elif mode == "selected":
            cand_books = sorted(b for b in set(books or []) if b in valid_set)
            target_books = cand_books[:book_count] if book_count > 0 else cand_books
        else:
            last_book = status.get("last_book")
            if last_book:
                after = [b for b in all_book_names if b > last_book]
                before = [b for b in all_book_names if b <= last_book]
                ordered = after + before if book_count > 0 else (after or all_book_names)
            else:
                ordered = list(all_book_names)
            target_books = ordered[:book_count] if book_count > 0 else ordered

        if not target_books:
            if task_id:
                task_manager.report_progress(
                    task_id=task_id,
                    current=0,
                    total=1,
                    status_text="순회할 대상 작품이 없습니다.",
                )
            return {
                "books_completed": 0,
                "completed_books": [],
                "episodes_visited": 0,
                "calls_made": 0,
                "total_hits": 0,
                "total_deferred": 0,
                "stop_reason": "no_target_books",
                "last_book": status.get("last_book"),
            }

        total_target_books = len(target_books)
        books_completed = 0
        completed_books: List[str] = []
        episodes_visited = 0
        calls_made = 0
        total_hits = 0
        total_deferred = 0
        stop_reason = "completed"

        for b_idx, book_name in enumerate(target_books, start=1):
            if _is_cancelled():
                stop_reason = "cancelled"
                break
            q_stop = _check_quota_stop()
            if q_stop:
                stop_reason = q_stop
                break

            ep_rows = (
                db.query(Translation.url)
                .filter(Translation.folderName == book_name, Translation.url.isnot(None))
                .group_by(Translation.url)
                .order_by(func.max(Translation.id).desc())
                .all()
            )
            all_ep_urls = [r[0] for r in ep_rows if r[0]]
            if not all_ep_urls:
                _record_book_traversal_completed(db, book_name, update_last_cursor=(mode == "from_last"))
                books_completed += 1
                completed_books.append(book_name)
                continue

            done_q = db.query(DecisionEvaluation.target_url, DecisionEvaluation.module_key).filter(
                DecisionEvaluation.module_key.in_(list(target_modules)),
                DecisionEvaluation.target_url.isnot(None),
            )
            if len(all_ep_urls) <= 400:
                done_q = done_q.filter(DecisionEvaluation.target_url.in_(all_ep_urls))
            else:
                done_q = done_q.filter(DecisionEvaluation.folder_name == book_name)
            done_pairs = {(u, mk) for u, mk in done_q.all() if u}

            pending_ep_plan: List[Tuple[str, Set[str]]] = []
            for ep_u in all_ep_urls:
                missing_mods = {m for m in target_modules if (ep_u, m) not in done_pairs}
                if missing_mods:
                    pending_ep_plan.append((ep_u, missing_mods))
                    if episodes_per_book > 0 and len(pending_ep_plan) >= episodes_per_book:
                        break

            book_interrupted = False
            total_book_eps = len(pending_ep_plan)
            for ep_idx, (ep_url, missing_mods) in enumerate(pending_ep_plan, start=1):
                if _is_cancelled():
                    stop_reason = "cancelled"
                    book_interrupted = True
                    break
                q_stop = _check_quota_stop()
                if q_stop:
                    stop_reason = q_stop
                    book_interrupted = True
                    break

                if task_id:
                    task_manager.report_progress(
                        task_id=task_id,
                        current=books_completed,
                        total=total_target_books,
                        status_text=(
                            f"[작품 {b_idx}/{total_target_books}] {book_name} "
                            f"({ep_idx}/{total_book_eps}화 · API {calls_made}회 · 적중 {total_hits}건)"
                        ),
                    )

                try:
                    res = inspect_original_episode_web(
                        db,
                        url=ep_url,
                        folder_name=book_name,
                        run_decision_api=run_decision_api,
                        auto_save_eval=True,
                        stop_check=_is_cancelled,
                        target_modules=missing_mods,
                    )
                except DecisionApiError as api_err:
                    if api_err.is_rate_limit:
                        stop_reason = f"rate_limited_429: {api_err}"
                        book_interrupted = True
                        break
                    if api_err.status_code == 499:
                        stop_reason = "cancelled"
                        book_interrupted = True
                        break
                    if api_err.is_safety_blocked:
                        calls_made += 1
                        total_deferred += 1
                        continue
                    logger.warning(f"[WebTraversal] {book_name} / {ep_url} API 오류: {api_err}")
                    total_deferred += 1
                    continue
                except Exception as exc:
                    logger.warning(f"[WebTraversal] {book_name} / {ep_url} 방문 실패: {exc}")
                    total_deferred += 1
                    continue

                episodes_visited += 1
                calls_made += int(res.get("decisions_api_used") or 0)
                deferred_mods = set(res.get("deferred_modules") or [])
                if deferred_mods:
                    total_deferred += len(deferred_mods)

                # 미차단 모듈 중 탐지 0건인 모듈은 web_clean으로 마킹해 재방문 방지
                reachable = bool(res.get("reachable"))
                for mk in missing_mods:
                    if mk in deferred_mods:
                        continue
                    has_eval = (
                        db.query(DecisionEvaluation.id)
                        .filter(DecisionEvaluation.module_key == mk, DecisionEvaluation.target_url == ep_url)
                        .first()
                    )
                    if not has_eval:
                        _upsert_web_evaluation(
                            db,
                            module_key=mk,
                            entity_key=f"web_clean:{mk}:{ep_url}",
                            folder_name=book_name,
                            target_url=ep_url,
                            verdict="clean" if reachable else "unreachable",
                            confidence=0.95 if reachable else 0.0,
                            applied=1 if reachable else -1,
                            payload={"url": ep_url, "capabilities": res.get("capabilities") or {}},
                        )
                db.commit()

                if "web_ruby_audit" in missing_mods:
                    total_hits += len(res.get("ruby_paragraphs") or [])
                if "web_illustration_scan" in missing_mods:
                    total_hits += len(res.get("illustrations_found") or [])
                if "web_page_audit" in missing_mods:
                    cap = res.get("capabilities") or {}
                    if (
                        int(cap.get("revision_changed_count") or 0) > 0
                        or int(cap.get("emphasis_paragraph_count") or 0) > 0
                        or cap.get("has_native_preface_or_afterword")
                    ):
                        total_hits += 1

                if _WEB_TRAVERSAL_SLEEP_SEC > 0 and ep_idx < total_book_eps:
                    time.sleep(_WEB_TRAVERSAL_SLEEP_SEC)

            if book_interrupted:
                break

            _record_book_traversal_completed(db, book_name, update_last_cursor=(mode == "from_last"))
            books_completed += 1
            completed_books.append(book_name)

        final_status = get_web_traversal_status(db)
        if task_id:
            defer_note = f" / 보류 {total_deferred}건" if total_deferred else ""
            task_manager.report_progress(
                task_id=task_id,
                current=books_completed,
                total=total_target_books,
                status_text=(
                    f"웹 순회 완료 ({stop_reason}) — {books_completed}/{total_target_books}작품 · "
                    f"{episodes_visited}화 방문 · API {calls_made}회 · 적중 {total_hits}건{defer_note}"
                ),
            )
        return {
            "books_completed": books_completed,
            "completed_books": completed_books,
            "episodes_visited": episodes_visited,
            "calls_made": calls_made,
            "total_hits": total_hits,
            "total_deferred": total_deferred,
            "stop_reason": stop_reason,
            "last_book": final_status.get("last_book"),
        }
    finally:
        db.close()


def run_web_module_step(
    db: Session,
    module_key: str,
    *,
    auto_apply: bool = False,
    stop_check: Optional[Callable[[], bool]] = None,
    skip_keys: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    """
    원문 웹 진단 모듈(web_ruby_audit / web_illustration_scan / web_page_audit) 배치 1스텝 실행.
    - 검열 서재(`ManualTranslationNovel`)를 예외적으로 포함하여 가나다순(folderName ASC)으로 순회합니다.
    """
    skip_set = skip_keys if skip_keys is not None else set()
    evaluated_urls = {
        r[0]
        for r in db.query(DecisionEvaluation.target_url)
        .filter(DecisionEvaluation.module_key == module_key, DecisionEvaluation.target_url.isnot(None))
        .all()
        if r[0]
    }
    cand_rows = (
        db.query(Translation.url, Translation.folderName)
        .filter(
            Translation.url.isnot(None),
            Translation.folderName.isnot(None),
            Translation.folderName != "",
            Translation.folderName != "미분류",
        )
        .group_by(Translation.url)
        .order_by(Translation.folderName.asc(), func.max(Translation.id).desc())
        .all()
    )
    target = next(
        (
            (u, f)
            for u, f in cand_rows
            if u and u not in evaluated_urls and f"web:{u}" not in skip_set
        ),
        None,
    )
    if not target:
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 0, "exhausted": True}

    ep_url, folder_name = target
    skip_set.add(f"web:{ep_url}")
    try:
        res = inspect_original_episode_web(
            db,
            url=ep_url,
            folder_name=folder_name,
            run_decision_api=True,
            auto_save_eval=True,
            stop_check=stop_check,
            target_modules={module_key},
        )
    except DecisionApiError as api_err:
        if api_err.is_safety_blocked:
            logger.info(
                f"[DecisionSplit] {module_key} '{ep_url}' 차단으로 대기 거치 및 다음 페이지 이동 ({str(api_err)[:120]})"
            )
            return {"calls": 1, "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}
        raise
    except Exception as exc:
        logger.warning(f"[WebInspectStep] {ep_url} 방문 실패: {exc}")
        return {"calls": 0, "items": 0, "hits": 0, "applied": 0, "deferred": 1, "exhausted": False}

    if module_key in (res.get("deferred_modules") or []):
        reason = (res.get("safety_errors") or {}).get(module_key, "safety_blocked")
        logger.info(
            f"[DecisionSplit] {module_key} '{ep_url}' 양쪽 반분할 차단으로 대기 거치 및 다음 페이지 이동 ({str(reason)[:120]})"
        )
        return {
            "calls": int(res.get("decisions_api_used") or 0),
            "items": 0,
            "hits": 0,
            "applied": 0,
            "deferred": 1,
            "exhausted": False,
        }

    # 해당 회차에서 특정 web 모듈 평가가 0건이면 clean 기록으로 재방문 방지
    has_eval = (
        db.query(DecisionEvaluation.id)
        .filter(DecisionEvaluation.module_key == module_key, DecisionEvaluation.target_url == ep_url)
        .first()
    )
    if not has_eval:
        _upsert_web_evaluation(
            db,
            module_key=module_key,
            entity_key=f"web_clean:{module_key}:{ep_url}",
            folder_name=folder_name,
            target_url=ep_url,
            verdict="clean" if res.get("reachable") else "unreachable",
            confidence=0.95 if res.get("reachable") else 0.0,
            applied=1 if res.get("reachable") else -1,
            payload={"url": ep_url, "capabilities": res.get("capabilities") or {}},
        )
        db.commit()

    hits = (
        len(res.get("ruby_paragraphs") or [])
        if module_key == "web_ruby_audit"
        else (len(res.get("illustrations_found") or []) if module_key == "web_illustration_scan" else int(res.get("capabilities", {}).get("revision_changed_count", 0)))
    )
    return {
        "calls": int(res.get("decisions_api_used") or 0),
        "items": 1,
        "hits": hits,
        "applied": 0,
        "deferred": 0 if res.get("reachable") else 1,
        "exhausted": False,
    }
