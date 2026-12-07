"""
LANOVEL 표준 EPUB 3.0 내보내기 엔진.
Python 표준 라이브러리(zipfile, xml.sax.saxutils)만으로 다음 요소를 통합 패키징합니다:
1. 6대 루비(Ruby)/방점(傍点) 규칙 → 표준 XHTML5 <ruby>/<rt> 및 <span class="novel-bouten">
2. 회차 본문 인라인 삽화(NovelIllustration) → TOP / after_pid / END 위치 <figure> 삽입
3. 작품 표지(data/covers 또는 COVER 삽화, 미존재 시 SVG 타이포그래피 표지 자동 생성)
4. EPUB 3.0(nav.xhtml + content.opf) 및 EPUB 2 호환(toc.ncx), mimetype 무압축 첫 엔트리 보장
"""

import hashlib
import io
import os
import re
import uuid
import zipfile
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape as xml_escape

from server.database import get_sqlite_conn
from server.services.illustration_service import resolve_illustration_abs_path
from server.services.status_window_service import detect_status_blocks
from server.settings import settings

# --- 6대 루비/방점 파싱 정규식 (mobile_app/lib/ui/viewer/novel_ruby_text.dart 동기화) ---
_BOUTEN_PURE_RE = re.compile(r"^\s*[・·•丶﹅][・·•丶﹅\s]*$")
_BOUTEN_CHAR_RE = re.compile(r"([^\s(（])\s*[（(][・·•丶﹅][）)](\s*)")
_NON_RUBY_PARTICLE_SUFFIX_RE = re.compile(
    r"(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$"
)
_BRACKET_ANGLE_BASE_RE = re.compile(r"^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$")
_HAS_KANA_RE = re.compile(r"[\u3040-\u309F\u30A0-\u30FF]")
_HAS_KANJI_RE = re.compile(r"[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]")
_HAS_HANGUL_RE = re.compile(r"[가-힣]")
_QUICK_TRIGGER_RE = re.compile(r"[・·•丶﹅《（(<]")

_COMBINED_RUBY_RE = re.compile(
    r"((?:[^\s(（]\s*[（(][・·•丶﹅][）)]\s*)+)"
    r"|(?:((?:【[^|｜《》【】\r\n]{1,20}】|\[[^|｜《》\[\]\r\n]{1,20}\]|『[^|｜《》『』\r\n]{1,20}』|[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・·]{1,20}))([（(][・·•丶﹅]{2,20}[）)]))"
    r"|(?:[|｜]((?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?))[ \t]*《([^《》\r\n]+)》)"
    r"|(?:((?:【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의[ \t]+)?[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*))《([^《》\r\n]+)》)"
    r"|(?:((?:【[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}】|『[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}』|[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10}(?:[の・][\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10})*))([（(])([\u3040-\u309F\u30A0-\u30FFー・]{1,24})([）)]))"
    r"|(?:<ruby[^>]*>\s*(?:<rb[^>]*>)?([^<]+?)(?:</rb>)?\s*(?:<rp[^>]*>[^<]*</rp>\s*)?<rt[^>]*>([^<]+?)</rt>\s*(?:<rp[^>]*>[^<]*</rp>\s*)?</ruby>)",
    re.IGNORECASE,
)


def _is_likely_non_ruby_angle_prefix(base: str) -> bool:
    clean = (base or "").strip()
    if not clean:
        return True
    if _BRACKET_ANGLE_BASE_RE.match(clean):
        return len(clean) > 32
    if len(clean) > 16:
        return True
    return bool(_NON_RUBY_PARTICLE_SUFFIX_RE.search(clean))


def _split_grouped_bouten_base(base: str, dot_count: int) -> Tuple[str, str]:
    if len(base) <= dot_count or (_HAS_HANGUL_RE.search(base) and len(base) <= dot_count + 1):
        return "", base
    return base[:-dot_count], base[-dot_count:]


def _bouten_spans_html(text: str) -> str:
    parts = []
    for ch in text:
        if ch.strip():
            parts.append(f'<span class="novel-bouten">{xml_escape(ch)}</span>')
        else:
            parts.append(xml_escape(ch))
    return "".join(parts)


def _ruby_tag_html(base: str, ruby: str) -> str:
    return f"<ruby>{xml_escape(base)}<rp>(</rp><rt>{xml_escape(ruby)}</rt><rp>)</rp></ruby>"


def render_novel_ruby_xhtml(text: str) -> str:
    """라노벨 루비/방점 마크업을 표준 XHTML5 인라인 태그로 변환합니다."""
    if not text:
        return ""
    if not _QUICK_TRIGGER_RE.search(text):
        return xml_escape(text).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")

    out: List[str] = []
    last_idx = 0
    for m in _COMBINED_RUBY_RE.finditer(text):
        if m.start() > last_idx:
            out.append(xml_escape(text[last_idx:m.start()]))

        g1, g2, g3, g4, g5, g6, g7, g8, _, g10, _, g12, g13 = m.groups()
        if g1 is not None:
            for cm in _BOUTEN_CHAR_RE.finditer(g1):
                ch, trailing = cm.group(1), cm.group(2) or ""
                out.append(f'<span class="novel-bouten">{xml_escape(ch)}</span>')
                if trailing:
                    out.append(xml_escape(trailing))
        elif g2 is not None and g3 is not None:
            dot_count = max(1, len(g3) - 2)
            prefix, emph = _split_grouped_bouten_base(g2, dot_count)
            if prefix:
                out.append(xml_escape(prefix))
            out.append(_bouten_spans_html(emph))
        elif g4 is not None and g5 is not None:
            base = g4.strip()
            ruby = g5.strip()
            if base and ruby:
                if _BOUTEN_PURE_RE.match(g5):
                    out.append(_bouten_spans_html(base))
                else:
                    out.append(_ruby_tag_html(base, ruby))
            else:
                out.append(xml_escape(m.group(0)))
        elif g6 is not None and g7 is not None:
            if _BOUTEN_PURE_RE.match(g7):
                out.append(_bouten_spans_html(g6))
            elif _is_likely_non_ruby_angle_prefix(g6):
                out.append(xml_escape(m.group(0)))
            else:
                out.append(_ruby_tag_html(g6, g7))
        elif g8 is not None and g10 is not None:
            if not (_HAS_KANJI_RE.search(g8) and _HAS_KANA_RE.search(g10)):
                out.append(xml_escape(m.group(0)))
            else:
                out.append(_ruby_tag_html(g8, g10))
        elif g12 is not None and g13 is not None:
            base = g12.strip()
            ruby = g13.strip()
            if base and ruby:
                if _BOUTEN_PURE_RE.match(ruby):
                    out.append(_bouten_spans_html(base))
                else:
                    out.append(_ruby_tag_html(base, ruby))
            else:
                out.append(xml_escape(m.group(0)))
        else:
            out.append(xml_escape(m.group(0)))

        last_idx = m.end()

    if last_idx < len(text):
        out.append(xml_escape(text[last_idx:]))

    joined = "".join(out)
    return joined.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "<br/>")


def _pid_sort_key(pid: Optional[str]) -> Tuple[int, str]:
    p = (pid or "").strip()
    m = re.match(r"^[pPlL](\d+)$", p)
    if m:
        return (int(m.group(1)), p)
    return (999999, p)


def _find_book_cover_file(book_name: str, illustrations: List[Dict[str, Any]]) -> Optional[Tuple[bytes, str, str]]:
    """
    작품 표지 이미지 탐색:
    1) settings.data_dir/covers/<sha1_12>.(png|jpg|jpeg|webp) 또는 <safe_name>.(png|jpg|jpeg|webp)
    2) NovelIllustration 중 after_pid == 'COVER'
    반환: (bytes, media_type, ext) or None
    """
    covers_dir = os.path.join(settings.data_dir, "covers")
    digest = hashlib.sha1((book_name or "").encode("utf-8")).hexdigest()[:12]
    safe_name = re.sub(r'[\\/:*?"<>|]+', "_", book_name or "").strip()
    ext_mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }
    if os.path.isdir(covers_dir):
        for stem in (digest, f"b_{digest}", safe_name):
            if not stem:
                continue
            for ext, mime in ext_mime.items():
                cand = os.path.join(covers_dir, f"{stem}{ext}")
                if os.path.isfile(cand):
                    with open(cand, "rb") as f:
                        return (f.read(), mime, ext)

    for illu in illustrations:
        if str(illu.get("after_pid") or "").upper() == "COVER":
            abs_p = resolve_illustration_abs_path(illu.get("file_rel_path") or "")
            if abs_p and os.path.isfile(abs_p):
                ext = os.path.splitext(abs_p)[1].lower() or ".png"
                mime = illu.get("mime_type") or ext_mime.get(ext, "image/png")
                with open(abs_p, "rb") as f:
                    return (f.read(), mime, ext)
    return None


def _build_svg_cover(book_name: str, tags: List[str]) -> bytes:
    title_esc = xml_escape(book_name or "LANOVEL")
    tag_line = xml_escape(" · ".join(tags[:4])) if tags else "LANOVEL EDITION"
    # 긴 제목은 18자 단위로 최대 3줄 분할
    chunks = [book_name[i:i + 16] for i in range(0, min(len(book_name), 48), 16)] or ["LANOVEL"]
    tspans = ""
    start_y = 480 - (len(chunks) - 1) * 28
    for idx, ch in enumerate(chunks):
        tspans += f'<tspan x="450" y="{start_y + idx * 56}">{xml_escape(ch)}</tspan>'

    svg = f"""<?xml version="1.0" encoding="UTF-8"?>
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 1280" width="900" height="1280">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#1e2430"/>
      <stop offset="100%" stop-color="#322820"/>
    </linearGradient>
  </defs>
  <rect width="900" height="1280" fill="url(#bg)"/>
  <rect x="44" y="44" width="812" height="1192" fill="none" stroke="#c89d54" stroke-width="4" rx="12"/>
  <rect x="60" y="60" width="780" height="1160" fill="none" stroke="#c89d54" stroke-opacity="0.45" stroke-width="1.5" rx="8"/>
  <text x="450" y="180" text-anchor="middle" fill="#c89d54" font-family="serif" font-size="24" letter-spacing="6">LANOVEL ARCHIVE</text>
  <line x1="250" y1="220" x2="650" y2="220" stroke="#c89d54" stroke-opacity="0.6" stroke-width="1.5"/>
  <text text-anchor="middle" fill="#f5efe2" font-family="sans-serif" font-size="40" font-weight="bold">{tspans}</text>
  <line x1="280" y1="980" x2="620" y2="980" stroke="#c89d54" stroke-opacity="0.6" stroke-width="1.5"/>
  <text x="450" y="1035" text-anchor="middle" fill="#d8c39e" font-family="sans-serif" font-size="22">{tag_line}</text>
  <text x="450" y="1140" text-anchor="middle" fill="#9a8b74" font-family="serif" font-size="18">{title_esc[:30]}</text>
</svg>"""
    return svg.encode("utf-8")


_EPUB_CSS = """@charset "UTF-8";
body {
  font-family: "Noto Serif KR", "Pretendard", "Apple SD Gothic Neo", "Malgun Gothic", serif;
  line-height: 1.85;
  margin: 1.2em 1.1em;
  color: #1f1f1f;
  word-break: keep-all;
}
h1.chapter-title {
  font-size: 1.35em;
  line-height: 1.4;
  margin: 0.6em 0 1.2em 0;
  padding-bottom: 0.45em;
  border-bottom: 1px solid #d4cfc4;
}
p.novel-para {
  margin: 0.55em 0;
  text-indent: 0;
}
p.novel-orig {
  margin: 0.15em 0 0.65em 0;
  font-size: 0.85em;
  color: #6b6b6b;
}
ruby rt {
  font-size: 0.62em;
  line-height: 1.1;
}
.novel-bouten {
  text-emphasis: dot;
  text-emphasis-position: over right;
  -webkit-text-emphasis: dot;
  -webkit-text-emphasis-position: over;
  font-style: normal;
  font-weight: 600;
}
figure.novel-illu {
  margin: 1.2em auto;
  text-align: center;
  page-break-inside: avoid;
}
figure.novel-illu img {
  max-width: 100%;
  height: auto;
  border-radius: 4px;
}
figure.novel-illu figcaption {
  margin-top: 0.4em;
  font-size: 0.85em;
  color: #666;
}
.cover-page {
  text-align: center;
  margin: 0;
  padding: 0;
}
.cover-page img {
  max-width: 100%;
  max-height: 92vh;
}
.synopsis-box {
  margin-top: 1.2em;
  padding: 0.9em 1.1em;
  background: #f7f4ed;
  border-left: 3px solid #9c7a3c;
  font-size: 0.92em;
}
aside.status-hud-card {
  margin: 1.2em 0;
  padding: 0.85em 1em;
  border: 1px solid #b89f6d;
  border-left: 4px solid #8c6227;
  border-radius: 6px;
  background: #f8f5ec;
  page-break-inside: avoid;
}
aside.status-hud-appraisal {
  border-left-color: #2f6f73;
  background: #f1f6f6;
}
aside.status-hud-profile {
  border-left-color: #6b5b95;
  background: #f5f3f9;
}
aside.status-hud-quest {
  border-left-color: #b45309;
  background: #fbf5eb;
}
aside.status-hud-thread {
  border-left-color: #0284c7;
  background: #f2f7fb;
}
aside.status-hud-chat {
  border-left-color: #059669;
  background: #f2f9f6;
}
aside.status-hud-letter {
  border-left-color: #6d28d9;
  background: #f7f4fb;
}
.status-hud-post-header {
  margin-top: 0.45em;
  font-size: 0.88em;
  font-weight: 700;
  color: #0369a1;
}
.status-hud-reply-row {
  margin: 0.2em 0 0.2em 0.5em;
  font-size: 0.92em;
}
.status-hud-reply-chip {
  font-weight: 700;
  color: #0284c7;
  margin-right: 0.35em;
}
.status-hud-thread-msg {
  margin: 0.2em 0 0.35em 0.4em;
  padding-left: 0.55em;
  border-left: 2px solid #cbd5e1;
  font-size: 0.93em;
}
.status-hud-chat-line {
  margin: 0.3em 0;
  font-size: 0.92em;
}
.status-hud-chat-right {
  text-align: right;
}
.status-hud-chat-bubble {
  display: inline-block;
  padding: 0.25em 0.65em;
  border-radius: 8px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
}
.status-hud-chat-time {
  font-size: 0.78em;
  color: #64748b;
  margin-left: 0.35em;
}
.status-hud-system-line {
  text-align: center;
  font-size: 0.82em;
  color: #64748b;
  margin: 0.35em 0;
}
.status-hud-letter-sal {
  font-weight: 700;
  font-style: italic;
  margin-bottom: 0.45em;
}
.status-hud-letter-body {
  margin: 0.35em 0;
  line-height: 1.75;
}
.status-hud-letter-sig {
  text-align: right;
  font-weight: 600;
  font-style: italic;
  margin-top: 0.5em;
}
.status-hud-header {
  display: flex;
  align-items: center;
  gap: 0.5em;
  padding-bottom: 0.45em;
  margin-bottom: 0.5em;
  border-bottom: 1px solid #dcd3be;
  font-weight: 700;
}
.status-hud-badge {
  font-size: 0.72em;
  letter-spacing: 0.06em;
  padding: 0.12em 0.45em;
  border-radius: 3px;
  background: #3d3529;
  color: #fff;
}
.status-hud-title {
  font-size: 0.98em;
}
.status-hud-section {
  margin-top: 0.55em;
  margin-bottom: 0.2em;
  font-size: 0.86em;
  font-weight: 700;
  color: #5d4a2f;
  border-bottom: 1px dashed #d4c9b0;
}
.status-hud-kv-row {
  margin: 0.25em 0;
  font-size: 0.92em;
  line-height: 1.5;
}
.status-hud-kv-item {
  display: inline-block;
  margin-right: 0.9em;
}
.status-hud-key {
  font-weight: 700;
  color: #4a3f31;
  margin-right: 0.35em;
}
.status-hud-key::after {
  content: ":";
}
.status-hud-val {
  color: #1f1b18;
}
.status-hud-empty {
  color: #888;
}
.status-hud-cont {
  margin: 0.18em 0;
}
.status-hud-chip {
  display: inline-block;
  padding: 0.1em 0.48em;
  font-size: 0.88em;
  border: 1px solid #cfc4ab;
  border-radius: 4px;
  background: #fffdf8;
}
.status-hud-orig {
  margin-top: 0.1em;
  margin-bottom: 0.35em;
}
"""


def _render_status_hud_xhtml(block: Dict[str, Any], include_original: bool = False) -> str:
    kind = block.get("kind") or "status"
    chat_mode = block.get("chat_mode") or ""
    badge_map = {
        "status": "STATUS",
        "appraisal": "APPRAISAL",
        "profile": "PROFILE",
        "quest": "QUEST",
        "thread": "THREAD",
        "chat": "CHAT" if chat_mode == "dm" else "STREAM",
        "letter": "LETTER",
    }
    badge = badge_map.get(kind, "STATUS")
    title = str(block.get("title") or "스테이터스")

    chat_speaker_order: Dict[str, int] = {}
    if kind == "chat":
        for row in block.get("rows") or []:
            sp = str(row.get("speaker") or "").strip().lower()
            if sp and sp not in chat_speaker_order:
                chat_speaker_order[sp] = len(chat_speaker_order)

    inner: List[str] = [
        f'<div class="status-hud-header"><span class="status-hud-badge">{badge}</span>'
        f'<span class="status-hud-title">{render_novel_ruby_xhtml(title)}</span></div>'
    ]
    rendered_first_header = False
    for row in block.get("rows") or []:
        rtype = row.get("row_type")
        trans = (row.get("translated") or "").strip()
        orig = (row.get("original") or "").strip()
        display = trans or orig

        if rtype == "border":
            continue
        if rtype == "header":
            if not rendered_first_header and display == title:
                rendered_first_header = True
                continue
            inner.append(f'<div class="status-hud-section">{render_novel_ruby_xhtml(display)}</div>')
        elif rtype == "section":
            sec = row.get("section_name") or display
            if kind == "chat":
                sp_key = str(row.get("speaker") or sec).strip().lower()
                is_right = chat_mode == "dm" and (chat_speaker_order.get(sp_key, 0) % 2 == 1)
                cls = "status-hud-section status-hud-chat-right" if is_right else "status-hud-section"
                inner.append(f'<div class="{cls}">{render_novel_ruby_xhtml(sec)}</div>')
            else:
                inner.append(f'<div class="status-hud-section">{render_novel_ruby_xhtml(sec)}</div>')
        elif rtype == "kv":
            items_html: List[str] = []
            for p in row.get("pairs") or []:
                k_html = render_novel_ruby_xhtml(p.get("key") or "")
                v_raw = (p.get("value") or "").strip()
                v_html = render_novel_ruby_xhtml(v_raw) if v_raw else '<span class="status-hud-empty">—</span>'
                items_html.append(
                    f'<span class="status-hud-kv-item"><span class="status-hud-key">{k_html}</span>'
                    f'<span class="status-hud-val">{v_html}</span></span>'
                )
            inner.append(f'<div class="status-hud-kv-row">{"".join(items_html)}</div>')
        elif rtype == "post_header":
            pno = f"#{xml_escape(row.get('post_no') or '')} " if row.get("post_no") else ""
            sp = row.get("speaker") or display
            inner.append(f'<div class="status-hud-post-header">{pno}{render_novel_ruby_xhtml(sp)}</div>')
        elif rtype == "reply_anchor":
            rto = f'<span class="status-hud-reply-chip">&gt;&gt;{xml_escape(row.get("reply_to") or "")}</span>' if row.get("reply_to") else ""
            body_txt = re.sub(r"^(?:>>|＞＞|≫)\s*\d+(?:\s*[-~〜,]\s*\d+)*\s*", "", display).strip()
            inner.append(f'<div class="status-hud-reply-row">{rto}{render_novel_ruby_xhtml(body_txt) if body_txt else ""}</div>')
        elif rtype == "system":
            inner.append(f'<div class="status-hud-system-line">{render_novel_ruby_xhtml(display)}</div>')
        elif rtype == "message":
            if kind == "chat":
                sp_key = str(row.get("speaker") or "").strip().lower()
                is_right = chat_mode == "dm" and (chat_speaker_order.get(sp_key, 0) % 2 == 1)
                ts_html = f'<span class="status-hud-chat-time">{xml_escape(row.get("timestamp_label") or "")}</span>' if row.get("timestamp_label") else ""
                cls = "status-hud-chat-line status-hud-chat-right" if is_right else "status-hud-chat-line"
                inner.append(f'<div class="{cls}"><span class="status-hud-chat-bubble">{render_novel_ruby_xhtml(display)}</span>{ts_html}</div>')
            else:
                inner.append(f'<div class="status-hud-thread-msg">{render_novel_ruby_xhtml(display)}</div>')
        elif rtype == "salutation":
            inner.append(f'<div class="status-hud-letter-sal">{render_novel_ruby_xhtml(display)}</div>')
        elif rtype == "body":
            inner.append(f'<p class="status-hud-letter-body">{render_novel_ruby_xhtml(display)}</p>')
        elif rtype == "signature":
            inner.append(f'<div class="status-hud-letter-sig">{render_novel_ruby_xhtml(display)}</div>')
        else:
            inner.append(f'<div class="status-hud-cont"><span class="status-hud-chip">{render_novel_ruby_xhtml(display)}</span></div>')

        if include_original and orig and trans:
            inner.append(f'<p class="novel-orig status-hud-orig">{render_novel_ruby_xhtml(orig)}</p>')

    return f'<aside class="status-hud-card status-hud-{xml_escape(kind)}">\n{"".join(p + chr(10) for p in inner)}</aside>'


def build_epub_bytes(
    folder_name: str,
    start_ep: Optional[int] = None,
    end_ep: Optional[int] = None,
    include_illustrations: bool = True,
    include_original: bool = False,
    format_status_hud: bool = True,
) -> Tuple[bytes, str]:
    """
    지정된 작품(folder_name)의 번역 데이터·루비·삽화·메타데이터를 EPUB 3.0 바이트로 빌드합니다.
    반환: (epub_bytes, suggested_filename)
    """
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        where_clause = "folderName IS NULL" if folder_name == "미분류" else "folderName = ?"
        params = () if folder_name == "미분류" else (folder_name,)

        cursor.execute(
            f"""
            SELECT id, url, pid, original, translated, timestamp, title, toc_sort_order
            FROM translations
            WHERE {where_clause}
            ORDER BY COALESCE(toc_sort_order, 999999) ASC, timestamp ASC, id ASC
            """,
            params,
        )
        rows = cursor.fetchall()
        if not rows:
            raise ValueError(f"'{folder_name}' 작품에 내보낼 번역 데이터가 없습니다.")

        cursor.execute("SELECT summary, notes FROM book_activity WHERE folderName = ?", (folder_name,))
        act_row = cursor.fetchone() or {}

        cursor.execute(
            "SELECT t.name FROM book_tags bt JOIN tags t ON bt.tag_id = t.id WHERE bt.book_folderName = ?",
            (folder_name,),
        )
        tags = [r["name"] for r in cursor.fetchall() if r.get("name")]

        illustrations: List[Dict[str, Any]] = []
        try:
            cursor.execute(
                """
                SELECT id, chapter_url, chapter_title, after_pid, sort_order, caption, file_rel_path, mime_type
                FROM novel_illustrations
                WHERE book_name = ?
                ORDER BY sort_order ASC, id ASC
                """,
                (folder_name,),
            )
            illustrations = cursor.fetchall()
        except Exception:
            illustrations = []
    finally:
        conn.close()

    # 회차별 그룹화 (삽입 순서 = 최소 toc_sort_order, 최소 timestamp 순)
    chapters_dict: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        ep_url = (r.get("url") or "").strip() or f"no_url_{r.get('title') or r['id']}"
        grp = chapters_dict.get(ep_url)
        if grp is None:
            grp = {
                "url": ep_url,
                "title": (r.get("title") or "").strip() or f"제 {len(chapters_dict) + 1}화",
                "sort_order": r.get("toc_sort_order") if r.get("toc_sort_order") is not None else 999999,
                "min_ts": r.get("timestamp") or 0,
                "rows": [],
            }
            chapters_dict[ep_url] = grp
        else:
            if not grp["title"] and r.get("title"):
                grp["title"] = r["title"].strip()
        grp["rows"].append(r)

    ordered_chapters = sorted(
        chapters_dict.values(),
        key=lambda c: (c["sort_order"], c["min_ts"], c["url"]),
    )

    # 회차 범위 슬라이싱 (1-based inclusive)
    total_eps = len(ordered_chapters)
    s_idx = max(1, int(start_ep)) if start_ep is not None else 1
    e_idx = min(total_eps, int(end_ep)) if end_ep is not None else total_eps
    if s_idx > e_idx:
        raise ValueError("잘못된 회차 범위입니다.")
    selected_chapters = ordered_chapters[s_idx - 1 : e_idx]

    # 삽화 바이너리 수집
    packed_images: List[Dict[str, Any]] = []
    illu_by_url: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    if include_illustrations and illustrations:
        for illu in illustrations:
            if str(illu.get("after_pid") or "").upper() == "COVER":
                continue
            abs_p = resolve_illustration_abs_path(illu.get("file_rel_path") or "")
            if not abs_p or not os.path.isfile(abs_p):
                continue
            ext = os.path.splitext(abs_p)[1].lower() or ".png"
            img_href = f"images/illu_{illu['id']}{ext}"
            with open(abs_p, "rb") as f:
                img_bytes = f.read()
            packed_images.append({
                "id": f"illu_{illu['id']}",
                "href": img_href,
                "media_type": illu.get("mime_type") or "image/png",
                "bytes": img_bytes,
            })
            c_url = (illu.get("chapter_url") or "").split("#")[0].rstrip("/")
            after_pid = str(illu.get("after_pid") or "END").strip()
            illu_by_url.setdefault(c_url, {}).setdefault(after_pid, []).append({
                "href": f"../{img_href}",
                "caption": illu.get("caption") or "",
            })

    # 표지 준비
    cover_info = _find_book_cover_file(folder_name, illustrations)
    if cover_info:
        cover_bytes, cover_mime, cover_ext = cover_info
        cover_href = f"images/cover{cover_ext}"
    else:
        cover_bytes = _build_svg_cover(folder_name, tags)
        cover_mime = "image/svg+xml"
        cover_href = "images/cover.svg"

    book_uid = f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, f'lanovel:{folder_name}:{s_idx}:{e_idx}')}"
    title_suffix = f" ({s_idx}-{e_idx}화)" if (start_ep is not None or end_ep is not None) else ""
    epub_title = f"{folder_name}{title_suffix}"
    synopsis_text = (act_row.get("summary") or "").strip()

    # ZIP(EPUB 3.0) 패키징
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # 1. mimetype (반드시 첫 번째, 무압축)
        zf.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)

        # 2. META-INF/container.xml
        zf.writestr(
            "META-INF/container.xml",
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">\n'
            '  <rootfiles>\n'
            '    <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>\n'
            '  </rootfiles>\n'
            '</container>\n',
        )

        # 3. CSS & 표지 이미지 & 삽화 이미지
        zf.writestr("OEBPS/styles/novel.css", _EPUB_CSS.encode("utf-8"))
        zf.writestr(f"OEBPS/{cover_href}", cover_bytes)
        for img in packed_images:
            zf.writestr(f"OEBPS/{img['href']}", img["bytes"])

        # 4. cover.xhtml
        synopsis_html = ""
        if synopsis_text:
            synopsis_html = f'<div class="synopsis-box"><strong>줄거리</strong><p>{render_novel_ruby_xhtml(synopsis_text)}</p></div>'
        cover_xhtml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ko">\n'
            '<head><meta charset="UTF-8"/><title>표지</title>'
            '<link rel="stylesheet" type="text/css" href="../styles/novel.css"/></head>\n'
            '<body>\n'
            f'  <div class="cover-page"><img src="../{cover_href}" alt="{xml_escape(epub_title)}"/></div>\n'
            f'  {synopsis_html}\n'
            '</body>\n</html>\n'
        )
        zf.writestr("OEBPS/text/cover.xhtml", cover_xhtml.encode("utf-8"))

        # 5. 회차별 XHTML 생성
        chapter_manifest_items = []
        nav_lis = []
        ncx_navpoints = []

        def _render_figures(fig_list: List[Dict[str, Any]]) -> str:
            html_parts = []
            for fg in fig_list:
                cap = fg.get("caption") or ""
                cap_tag = f"<figcaption>{xml_escape(cap)}</figcaption>" if cap else ""
                html_parts.append(
                    f'<figure class="novel-illu"><img src="{xml_escape(fg["href"])}" alt="{xml_escape(cap or "삽화")}"/>{cap_tag}</figure>'
                )
            return "\n".join(html_parts)

        for idx, chap in enumerate(selected_chapters, 1):
            ch_id = f"ch_{idx:04d}"
            ch_href = f"text/{ch_id}.xhtml"
            ch_title = chap["title"]
            ch_key = chap["url"].split("#")[0].rstrip("/")
            ch_illus = illu_by_url.get(ch_key, {})
            used_illu_pids = set()

            body_parts = [f'<h1 class="chapter-title">{xml_escape(ch_title)}</h1>']
            if "TOP" in ch_illus:
                body_parts.append(_render_figures(ch_illus["TOP"]))
                used_illu_pids.add("TOP")

            sorted_rows = sorted(
                chap["rows"],
                key=lambda r: (_pid_sort_key(r.get("pid")), r.get("timestamp") or 0, r.get("id") or 0),
            )
            blocks = detect_status_blocks(sorted_rows) if format_status_hud else []
            block_by_start = {b["start_idx"]: b for b in blocks}
            row_idx = 0
            while row_idx < len(sorted_rows):
                blk = block_by_start.get(row_idx)
                if blk is not None:
                    body_parts.append(_render_status_hud_xhtml(blk, include_original=include_original))
                    for b_row in blk.get("rows") or []:
                        b_pid = (b_row.get("pid") or "").strip()
                        if b_pid and b_pid in ch_illus and b_pid not in used_illu_pids:
                            body_parts.append(_render_figures(ch_illus[b_pid]))
                            used_illu_pids.add(b_pid)
                    row_idx = int(blk["end_idx"]) + 1
                    continue

                row = sorted_rows[row_idx]
                trans = (row.get("translated") or "").strip()
                orig = (row.get("original") or "").strip()
                pid = (row.get("pid") or "").strip()
                if trans:
                    body_parts.append(f'<p class="novel-para">{render_novel_ruby_xhtml(trans)}</p>')
                elif orig:
                    body_parts.append(f'<p class="novel-para">{render_novel_ruby_xhtml(orig)}</p>')
                if include_original and orig and trans:
                    body_parts.append(f'<p class="novel-orig">{render_novel_ruby_xhtml(orig)}</p>')

                if pid and pid in ch_illus and pid not in used_illu_pids:
                    body_parts.append(_render_figures(ch_illus[pid]))
                    used_illu_pids.add(pid)
                row_idx += 1

            for after_k, figs in ch_illus.items():
                if after_k not in used_illu_pids:
                    body_parts.append(_render_figures(figs))

            ch_xhtml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                '<!DOCTYPE html>\n'
                '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ko">\n'
                f'<head><meta charset="UTF-8"/><title>{xml_escape(ch_title)}</title>'
                '<link rel="stylesheet" type="text/css" href="../styles/novel.css"/></head>\n'
                f'<body>\n{"".join(p + chr(10) for p in body_parts)}</body>\n</html>\n'
            )
            zf.writestr(f"OEBPS/{ch_href}", ch_xhtml.encode("utf-8"))
            chapter_manifest_items.append((ch_id, ch_href, ch_title))
            nav_lis.append(f'      <li><a href="{ch_href}">{xml_escape(ch_title)}</a></li>')
            ncx_navpoints.append(
                f'    <navPoint id="np_{idx}" playOrder="{idx + 1}">\n'
                f'      <navLabel><text>{xml_escape(ch_title)}</text></navLabel>\n'
                f'      <content src="{ch_href}"/>\n'
                f'    </navPoint>'
            )

        # 6. OEBPS/nav.xhtml (EPUB 3 TOC)
        nav_xhtml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE html>\n'
            '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="ko">\n'
            '<head><meta charset="UTF-8"/><title>목차</title></head>\n'
            '<body>\n'
            '  <nav epub:type="toc" id="toc">\n'
            '    <h1>목차</h1>\n'
            '    <ol>\n'
            f'{chr(10).join(nav_lis)}\n'
            '    </ol>\n'
            '  </nav>\n'
            '</body>\n</html>\n'
        )
        zf.writestr("OEBPS/nav.xhtml", nav_xhtml.encode("utf-8"))

        # 7. OEBPS/toc.ncx (EPUB 2 호환)
        toc_ncx = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">\n'
            '  <head>\n'
            f'    <meta name="dtb:uid" content="{xml_escape(book_uid)}"/>\n'
            '    <meta name="dtb:depth" content="1"/>\n'
            '  </head>\n'
            f'  <docTitle><text>{xml_escape(epub_title)}</text></docTitle>\n'
            '  <navMap>\n'
            '    <navPoint id="np_cover" playOrder="1">\n'
            '      <navLabel><text>표지</text></navLabel>\n'
            '      <content src="text/cover.xhtml"/>\n'
            '    </navPoint>\n'
            f'{chr(10).join(ncx_navpoints)}\n'
            '  </navMap>\n'
            '</ncx>\n'
        )
        zf.writestr("OEBPS/toc.ncx", toc_ncx.encode("utf-8"))

        # 8. OEBPS/content.opf
        manifest_lines = [
            '    <item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
            '    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
            '    <item id="css" href="styles/novel.css" media-type="text/css"/>',
            f'    <item id="cover-img" href="{cover_href}" media-type="{cover_mime}" properties="cover-image"/>',
            '    <item id="cover-page" href="text/cover.xhtml" media-type="application/xhtml+xml"/>',
        ]
        for img in packed_images:
            manifest_lines.append(
                f'    <item id="{img["id"]}" href="{img["href"]}" media-type="{img["media_type"]}"/>'
            )
        spine_lines = ['    <itemref idref="cover-page"/>']
        for ch_id, ch_href, _ in chapter_manifest_items:
            manifest_lines.append(
                f'    <item id="{ch_id}" href="{ch_href}" media-type="application/xhtml+xml"/>'
            )
            spine_lines.append(f'    <itemref idref="{ch_id}"/>')

        subjects = "\n".join(f"    <dc:subject>{xml_escape(t)}</dc:subject>" for t in tags)
        desc_tag = f"    <dc:description>{xml_escape(synopsis_text)}</dc:description>" if synopsis_text else ""

        content_opf = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="BookId" xml:lang="ko">\n'
            '  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">\n'
            f'    <dc:identifier id="BookId">{xml_escape(book_uid)}</dc:identifier>\n'
            f'    <dc:title>{xml_escape(epub_title)}</dc:title>\n'
            '    <dc:language>ko</dc:language>\n'
            '    <dc:creator>LANOVEL</dc:creator>\n'
            f'{desc_tag}\n'
            f'{subjects}\n'
            '    <meta name="cover" content="cover-img"/>\n'
            '  </metadata>\n'
            '  <manifest>\n'
            f'{chr(10).join(manifest_lines)}\n'
            '  </manifest>\n'
            '  <spine toc="ncx">\n'
            f'{chr(10).join(spine_lines)}\n'
            '  </spine>\n'
            '</package>\n'
        )
        zf.writestr("OEBPS/content.opf", content_opf.encode("utf-8"))

    safe_file = re.sub(r'[\\/:*?"<>|]+', "_", epub_title).strip() or "lanovel_book"
    return buf.getvalue(), f"{safe_file}.epub"
