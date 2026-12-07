"""
#8 전 서재 0-RPD 수치·단위 오기 & PID 밀림 레이더 + 회차 건강도 서비스.

- 186만 병렬 문단을 Gemini 호출 0회(0-RPD)로 스캔하여:
  1) 자릿수/배율 오역(10万 -> 1만), 단위 불일치(3年 -> 3일), KV/상태창 수치 드리프트,
     한자 수사 배율 오역(三百 -> 30), 다자리 숫자 손상을 정밀 탐지합니다.
  2) PID 정렬 기준 회차 내 대화 부호·길이비·문장끝 부호 교차 검증으로 PID 밀림(±1, ±2)을 탐지하고
     미리보기·적용·1클릭 Undo를 제공합니다.
  3) 회차별 번역 건강도(hdTrans 비율, 이상번역, 수치오기, 길이 이상, 밀림)를 0~100점 등급으로 집계합니다.
- 사용자가 명시적으로 요청할 때만 선택 건(최대 20건)을 Decisions API(10,000 RPD)로 배치 검증합니다.
"""

from collections import Counter, defaultdict
import json
import logging
import math
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

import server.database as sdb
from server.models import DecisionEvaluation, IntegrityUndoLog, Translation
from server.rule_classifier import classify_translation, is_pure_punctuation_only, is_verbatim_copy
from server.services.decision_client import call_decisions_api
from server.services.reviewed_service import reviewed_service
from server.services.status_window_service import (
    _row_pid_sort_key,
    detect_numeric_drift as detect_kv_numeric_drift,
    is_known_status_key,
    normalize_nfkc,
    parse_key_value_line,
)
from server.utils import natural_sort_key

logger = logging.getLogger(__name__)

_SCAN_CACHE_TTL_SEC = 120.0
_HEALTH_CACHE_TTL_SEC = 60.0

_SCAN_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_HEALTH_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def invalidate_integrity_cache(folder_name: Optional[str] = None) -> None:
    """번역 수정/삭제/복구 시 수치 레이더 및 회차 건강도 캐시를 무효화합니다."""
    if folder_name is None:
        _SCAN_CACHE.clear()
        _HEALTH_CACHE.clear()
        return
    _SCAN_CACHE.pop(folder_name, None)
    _SCAN_CACHE.pop("__ALL__", None)
    _HEALTH_CACHE.pop(folder_name, None)


# ---------------------------------------------------------------------------
# 숫자·배율·단위·한자수사 정밀 정규화 및 0-RPD 오기 탐지
# ---------------------------------------------------------------------------

_HAS_NUM_HINT_RE = re.compile(r"[0-9０-９百千万億]")
_RUBY_STRIP_RE = re.compile(r"《[^《》\r\n]*》")
_BOUTEN_STRIP_RE = re.compile(r"[（(][・·•丶﹅]+[）)]")
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_URL_RE = re.compile(r"https?://", re.IGNORECASE)
_ARABIC_NUM_RE = re.compile(r"\d+(?:\.\d+)?")

_JP_MULT_MAP = {"億": 100_000_000, "万": 10_000, "千": 1_000, "百": 100}
_KO_MULT_MAP = {"조": 1_000_000_000_000, "억": 100_000_000, "만": 10_000, "천": 1_000, "백": 100}

_JP_SCALED_CHAIN_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*[億万千百]+(?:\s*\d+(?:\.\d+)?\s*[億万千百]+)*(?:\s*\d{2,4}(?![.\d]))?)"
)
_KO_SCALED_CHAIN_RE = re.compile(
    r"(?:\d+(?:\.\d+)?\s*[조억만천백]+(?:\s*\d+(?:\.\d+)?\s*[조억만천백]+)*(?:\s+\d{2,4}(?![.\d]*[조억만천백]))?)"
)
_SCALED_PART_JP_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([億万千百]+)")
_SCALED_PART_KO_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([조억만천백]+)")
_TRAILING_BARE_INT_RE = re.compile(r"(\d{2,4})$")

_JP_WARI_RE = re.compile(r"(\d+(?:\.\d+)?)\s*割")
_JP_24H_RE = re.compile(r"(?<!\d)(1[3-9]|2[0-4]|0)\s*時")
_KO_PM_RE = re.compile(r"(?:오후|저녁|밤|PM|pm|오전|새벽|AM|am|자정)")
_JP_2D_DATE_RE = re.compile(r"(?<!\d)(\d{2})[/\.\-](\d{1,2})[/\.\-](\d{1,2})(?!\d)")

_BARE_KO_SCALE_WORDS = (
    ("천만", 10_000_000),
    ("백만", 1_000_000),
    ("십만", 100_000),
    ("천억", 100_000_000_000),
    ("백억", 10_000_000_000),
    ("십억", 1_000_000_000),
)
_BARE_KO_MAN_UNIT_RE = re.compile(r"(?<![가-힣0-9])만\s*(?:원|엔|명|개|발|회|번|점|골드|년|일)")

_JP_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(年(?!生|組|度)|年間|歳|才|階(?!段)|km|cm|mm|m(?![a-zA-Z])|%|％)")
_KO_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(년(?!생|도)|세|살|층|km|cm|mm|m(?![a-zA-Z])|%|퍼센트|배|명|개|일|개월|달|주|시간|분|초)")

_JP_UNIT_CLASS = {
    "年": "year", "年間": "year",
    "歳": "age", "才": "age",
    "階": "floor",
    "km": "km",
    "m": "m", "cm": "cm", "mm": "mm",
    "%": "percent", "％": "percent",
}
_KO_UNIT_CLASS = {
    "년": "year",
    "세": "age", "살": "age",
    "층": "floor",
    "km": "km",
    "m": "m", "cm": "cm", "mm": "mm",
    "%": "percent", "퍼센트": "percent",
    "배": "multiplier",
    "명": "headcount",
    "개": "count",
    "일": "day", "개월": "month", "달": "month", "주": "week",
    "시간": "hour", "분": "minute", "초": "second",
}
_ALLOWED_UNIT_TRANSITIONS: Dict[str, Set[str]] = {
    "year": {"year"},
    "age": {"age"},
    "floor": {"floor"},
    "km": {"km"},
    "m": {"m"},
    "cm": {"cm"},
    "mm": {"mm"},
    "percent": {"percent"},
}

_KANJI_IDIOM_RE = re.compile(
    r"(?:何千万|何百万|何十万|数千万|数百万|数十万|何百|何千|何万|何億|数百|数千|数万|数億|"
    r"一騎当千|千軍万馬|万が一|万一|万全|万年|万能|一万が一|一心|四方|八方|百戦|百発百中|"
    r"百万分|百分|一石二鳥|一瞬|一目|一生|一族|一般|一番|一見|一切|一切合切|一斉|一応|一定|"
    r"一直線|万歳|百鬼|千里眼|百聞|千客万来|一昨日|一昨年)"
)
_KANJI_NUM_RE = re.compile(r"(?<![0-9])[一二三四五六七八九十]+[百千万億][一二三四五六七八九十百千万億]*")
_KANJI_DIGIT_MAP = {"零": 0, "〇": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_KANJI_SMALL_UNIT = {"十": 10, "百": 100, "千": 1000}
_KANJI_BIG_UNIT = {"万": 10_000, "億": 100_000_000}

_ROUND_COMMON_TOKENS = {"10", "20", "30", "40", "50", "60", "70", "80", "90", "100", "1000", "10000"}
_RATIO_TEN_POWERS = (10.0, 100.0, 1000.0, 10000.0, 0.1, 0.01, 0.001, 0.0001)


def _clean_for_num(text: str) -> str:
    s = _RUBY_STRIP_RE.sub("", text or "")
    s = _BOUTEN_STRIP_RE.sub("", s)
    s = normalize_nfkc(s)
    s = _THOUSANDS_COMMA_RE.sub("", s)
    return s.strip()


def _unit_mult(unit_str: str, mult_map: Dict[str, int]) -> float:
    m = 1.0
    for ch in unit_str:
        m *= mult_map[ch]
    return m


def _norm_tok(tok: str) -> str:
    if "." in tok:
        return tok
    return tok.lstrip("0") or "0"


def _parse_scaled_generic(
    text: str,
    chain_re: re.Pattern,
    part_re: re.Pattern,
    mult_map: Dict[str, int],
) -> List[Tuple[float, str, List[str]]]:
    out: List[Tuple[float, str, List[str]]] = []
    for m in chain_re.finditer(text):
        seg = m.group(0)
        parts = list(part_re.finditer(seg))
        if not parts:
            continue
        total = 0.0
        sub_nums: List[str] = []
        for pm in parts:
            num_s, u_str = pm.group(1), pm.group(2)
            total += float(num_s) * _unit_mult(u_str, mult_map)
            sub_nums.append(_norm_tok(num_s))
        tail_seg = seg[parts[-1].end() :].strip()
        if tail_seg:
            tm = _TRAILING_BARE_INT_RE.match(tail_seg)
            if tm:
                tail_num = tm.group(1)
                total += float(tail_num)
                sub_nums.append(_norm_tok(tail_num))
        out.append((total, seg, sub_nums))
    return out


def _parse_jp_scaled(text: str) -> List[Tuple[float, str, List[str]]]:
    return _parse_scaled_generic(text, _JP_SCALED_CHAIN_RE, _SCALED_PART_JP_RE, _JP_MULT_MAP)


def _parse_ko_scaled(text: str) -> List[Tuple[float, str, List[str]]]:
    return _parse_scaled_generic(text, _KO_SCALED_CHAIN_RE, _SCALED_PART_KO_RE, _KO_MULT_MAP)


def _parse_kanji_numeral(token: str) -> Optional[int]:
    if not token:
        return None
    total = 0
    section = 0
    cur = 0
    for ch in token:
        if ch in _KANJI_DIGIT_MAP:
            cur = _KANJI_DIGIT_MAP[ch]
        elif ch in _KANJI_SMALL_UNIT:
            unit = _KANJI_SMALL_UNIT[ch]
            section += (cur if cur > 0 else 1) * unit
            cur = 0
        elif ch in _KANJI_BIG_UNIT:
            unit = _KANJI_BIG_UNIT[ch]
            section += cur
            if section == 0:
                section = 1
            total += section * unit
            section = 0
            cur = 0
        else:
            return None
    val = total + section + cur
    return val if val >= 100 else None


def _is_power10_mismatch(v1: float, v2: float) -> bool:
    if v1 <= 0 or v2 <= 0:
        return False
    ratio = v1 / v2
    for target in _RATIO_TEN_POWERS:
        if abs(ratio - target) <= target * 1e-6:
            return True
    return False


def _values_match(v1: float, v2: float) -> bool:
    return abs(v1 - v2) <= max(1e-6, 1e-6 * max(abs(v1), abs(v2)))


def _num_token_str(val: float) -> str:
    if abs(val - round(val)) < 1e-9:
        return str(int(round(val)))
    return f"{val:g}"


def detect_prose_numeric_drift(original: str, translated: str) -> Dict[str, Any]:
    """
    일반 산문·KV 행을 대상으로 0-RPD 고정밀 수치·배율·단위 오기를 탐지합니다.
    반환: {has_drift, severity, drift_type, reason, original_numbers, translated_numbers}
    """
    orig_raw = (original or "").strip()
    trans_raw = (translated or "").strip()
    if not orig_raw or not trans_raw:
        return {"has_drift": False}
    if not _HAS_NUM_HINT_RE.search(orig_raw):
        return {"has_drift": False}
    if _URL_RE.search(orig_raw) or is_pure_punctuation_only(orig_raw):
        return {"has_drift": False}
    if is_verbatim_copy(orig_raw, trans_raw):
        return {"has_drift": False}
    cls_cat = classify_translation(orig_raw, trans_raw)
    if cls_cat in ("verbatim_or_empty", "paraphrased_jp", "paraphrased_zh"):
        return {"has_drift": False}

    orig_clean = _clean_for_num(orig_raw)
    trans_clean = _clean_for_num(trans_raw)

    # 1. 자릿수/배율 오역 (scale_mismatch) — critical
    jp_scaled = _parse_jp_scaled(orig_clean)
    ko_scaled = _parse_ko_scaled(trans_clean)
    ko_plain_nums = [float(x) for x in _ARABIC_NUM_RE.findall(trans_clean)]
    ko_all_numeric_vals: List[float] = [v for v, _, _ in ko_scaled] + ko_plain_nums
    for word, bval in _BARE_KO_SCALE_WORDS:
        if word in trans_clean:
            ko_all_numeric_vals.append(float(bval))
    if _BARE_KO_MAN_UNIT_RE.search(trans_clean):
        ko_all_numeric_vals.append(10_000.0)

    if jp_scaled:
        for jval, jseg, _ in jp_scaled:
            if any(_values_match(jval, kv) for kv in ko_all_numeric_vals):
                continue
            for kv in [v for v, _, _ in ko_scaled] + [x for x in ko_plain_nums if x >= 10]:
                if _is_power10_mismatch(jval, kv):
                    return {
                        "has_drift": True,
                        "severity": "critical",
                        "drift_type": "scale_mismatch",
                        "reason": f"배율/자릿수 불일치: '{jseg}' ({_num_token_str(jval)}) ↔ '{_num_token_str(kv)}'",
                        "original_numbers": [jseg],
                        "translated_numbers": [_num_token_str(kv)],
                    }

    # 2. 단위 클래스 불일치 (unit_mismatch) — high
    jp_units: List[Tuple[str, str, str]] = []
    for m in _JP_UNIT_RE.finditer(orig_clean):
        num_s, u = m.group(1), m.group(2)
        ucls = _JP_UNIT_CLASS.get(u)
        if ucls:
            jp_units.append((_num_token_str(float(num_s)), u, ucls))

    ko_units_by_num: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    for m in _KO_UNIT_RE.finditer(trans_clean):
        num_s, u = m.group(1), m.group(2)
        ucls = _KO_UNIT_CLASS.get(u)
        if ucls:
            ko_units_by_num[_num_token_str(float(num_s))].append((u, ucls))

    for num_tok, ju_raw, jcls in jp_units:
        k_matches = ko_units_by_num.get(num_tok) or []
        if not k_matches:
            continue
        allowed = _ALLOWED_UNIT_TRANSITIONS.get(jcls)
        if not allowed:
            continue
        if any(kcls in allowed for _, kcls in k_matches):
            continue
        bad_ku, _ = k_matches[0]
        return {
            "has_drift": True,
            "severity": "high",
            "drift_type": "unit_mismatch",
            "reason": f"단위 불일치: '{num_tok}{ju_raw}' ↔ '{num_tok}{bad_ku}'",
            "original_numbers": [f"{num_tok}{ju_raw}"],
            "translated_numbers": [f"{num_tok}{bad_ku}"],
        }

    # 3. KV / 상태창 행 수치 드리프트 — high
    kv_pairs = parse_key_value_line(trans_raw)
    if kv_pairs and any(is_known_status_key(p["key"]) for p in kv_pairs):
        kv_res = detect_kv_numeric_drift(orig_raw, trans_raw)
        if kv_res.get("has_drift"):
            onums = kv_res.get("original_numbers") or []
            tnums = kv_res.get("translated_numbers") or []
            return {
                "has_drift": True,
                "severity": "high",
                "drift_type": "kv_numeric_drift",
                "reason": f"상태창/항목 숫자 불일치: {', '.join(onums)} ↔ {', '.join(tnums) or '누락'}",
                "original_numbers": onums,
                "translated_numbers": tnums,
            }

    # 4. 한자 복합 수사 배율 오역 (kanji_scale_mismatch) — high
    orig_no_idioms = _JP_SCALED_CHAIN_RE.sub("", _KANJI_IDIOM_RE.sub("", orig_clean))
    ko_explicit_vals: List[float] = [v for v, _, _ in ko_scaled] + ko_plain_nums
    if ko_explicit_vals:
        for km in _KANJI_NUM_RE.finditer(orig_no_idioms):
            ktok = km.group(0)
            kval = _parse_kanji_numeral(ktok)
            if kval is None:
                continue
            if any(_values_match(float(kval), kv) for kv in ko_all_numeric_vals):
                continue
            for kv in ko_explicit_vals:
                if _is_power10_mismatch(float(kval), kv):
                    return {
                        "has_drift": True,
                        "severity": "high",
                        "drift_type": "kanji_scale_mismatch",
                        "reason": f"한자 수사 자릿수 오역: '{ktok}' ({kval}) ↔ '{_num_token_str(kv)}'",
                        "original_numbers": [ktok],
                        "translated_numbers": [_num_token_str(kv)],
                    }

    # 5. 다자리 숫자 손상/누락 (digit_mismatch) — medium
    orig_arab = [_norm_tok(x) for x in _ARABIC_NUM_RE.findall(orig_clean)]
    trans_arab = [_norm_tok(x) for x in _ARABIC_NUM_RE.findall(trans_clean)]
    if orig_arab and trans_arab:
        orig_ctr = Counter(orig_arab)
        trans_ctr = Counter(trans_arab)

        # 동일 토큰 소거
        for tok in list(orig_ctr.keys()):
            common = min(orig_ctr[tok], trans_ctr.get(tok, 0))
            if common > 0:
                orig_ctr[tok] -= common
                trans_ctr[tok] -= common

        # 스케일 일치분 소거 (예: 1万 <-> 10000, 1万 <-> 1만)
        for jval, _, j_parts in jp_scaled:
            matched_k_parts: Optional[List[str]] = None
            for kval, _, k_parts in ko_scaled:
                if _values_match(jval, kval):
                    matched_k_parts = k_parts
                    break
            if matched_k_parts is not None:
                for sp in j_parts:
                    if orig_ctr.get(sp, 0) > 0:
                        orig_ctr[sp] -= 1
                for sp in matched_k_parts:
                    if trans_ctr.get(sp, 0) > 0:
                        trans_ctr[sp] -= 1
            else:
                jstr = _num_token_str(jval)
                if trans_ctr.get(jstr, 0) > 0:
                    trans_ctr[jstr] -= 1
                    for sp in j_parts:
                        if orig_ctr.get(sp, 0) > 0:
                            orig_ctr[sp] -= 1

        # 역방향 스케일 일치분 소거 (예: 원문 2000 / 10960 <-> 번역 2천 / 1만 960)
        for kval, _, k_parts in ko_scaled:
            kstr = _num_token_str(kval)
            if orig_ctr.get(kstr, 0) > 0:
                orig_ctr[kstr] -= 1
                for sp in k_parts:
                    if trans_ctr.get(sp, 0) > 0:
                        trans_ctr[sp] -= 1

        # 割 -> % 일치분 소거 (예: 3割 <-> 30%)
        for wm in _JP_WARI_RE.finditer(orig_clean):
            w_orig = wm.group(1)
            pct_str = _num_token_str(float(w_orig) * 10.0)
            if trans_ctr.get(pct_str, 0) > 0:
                if orig_ctr.get(w_orig, 0) > 0:
                    orig_ctr[w_orig] -= 1
                trans_ctr[pct_str] -= 1

        # 24시간 -> 12시간 시각 변환 소거
        if _KO_PM_RE.search(trans_clean):
            for hm in _JP_24H_RE.finditer(orig_clean):
                h_str = hm.group(1)
                h_val = int(h_str)
                h12 = "12" if h_val in (0, 24) else str(h_val - 12)
                if trans_ctr.get(h12, 0) > 0 and orig_ctr.get(h_str, 0) > 0:
                    orig_ctr[h_str] -= 1
                    trans_ctr[h12] -= 1

        # 2자리 연도 -> 4자리 연도 소거
        for dm in _JP_2D_DATE_RE.finditer(orig_clean):
            yy = dm.group(1)
            for century in ("20", "19"):
                yyyy = f"{century}{yy}"
                if trans_ctr.get(yyyy, 0) > 0 and orig_ctr.get(yy, 0) > 0:
                    orig_ctr[yy] -= 1
                    trans_ctr[yyyy] -= 1
                    break

        rem_orig = [k for k, c in orig_ctr.items() if c > 0]
        rem_trans = [k for k, c in trans_ctr.items() if c > 0]

        if rem_orig and rem_trans:
            sig_missing = [
                tok for tok in rem_orig
                if (
                    ("." in tok)
                    or (len(tok) >= 3 and tok not in _ROUND_COMMON_TOKENS)
                    or (len(tok) >= 2 and tok not in _ROUND_COMMON_TOKENS)
                )
            ]
            if sig_missing:
                return {
                    "has_drift": True,
                    "severity": "medium",
                    "drift_type": "digit_mismatch",
                    "reason": f"숫자 불일치 의심: 원문 '{', '.join(sig_missing)}' ≠ 번역 '{', '.join(rem_trans)}'",
                    "original_numbers": orig_arab,
                    "translated_numbers": trans_arab,
                }

    return {"has_drift": False}


# ---------------------------------------------------------------------------
# 회차 PID 밀림(Shift) 감지 · 미리보기 · 적용
# ---------------------------------------------------------------------------

def _is_dlg_line(text: str) -> bool:
    s = (text or "").lstrip()
    return bool(s) and s[0] in ("「", "『", '"', "“", "'", "‘")


def _row_align_score(orig: str, trans: str) -> Tuple[float, bool]:
    """단일 (원문, 번역) 쌍의 구조 정렬 점수와 강한 불일치 여부를 반환합니다."""
    o = (orig or "").strip()
    t = (trans or "").strip()
    if not o or not t:
        return 0.0, False

    o_dlg = _is_dlg_line(o)
    t_dlg = _is_dlg_line(t)
    dlg_mismatch = (o_dlg != t_dlg)
    score = 0.0
    if o_dlg or t_dlg:
        score += 0.45 if not dlg_mismatch else -0.45

    len_ratio_err = abs(math.log((len(t) + 6.0) / ((len(o) + 6.0) * 1.02)))
    score += max(0.0, 0.35 - 0.30 * len_ratio_err)

    o_q = o.endswith(("?", "？", "?!", "？！", "!?", "！？"))
    t_q = t.endswith(("?", "？", "?!", "？！", "!?", "！？"))
    if o_q or t_q:
        score += 0.15 if (o_q == t_q) else -0.15

    onums = set(_ARABIC_NUM_RE.findall(_clean_for_num(o)))
    tnums = set(_ARABIC_NUM_RE.findall(_clean_for_num(t)))
    if onums and tnums and (onums & tnums):
        score += 0.25

    strong_bad = dlg_mismatch or (len_ratio_err > 1.25)
    return score, strong_bad


def _eval_shift_offset(rows: List[Dict[str, Any]], offset: int) -> Dict[str, Any]:
    n = len(rows)
    dlg_total = 0
    dlg_match = 0
    struct_sum = 0.0
    valid_pairs = 0
    strong_bad_cnt = 0

    for idx in range(n):
        j = idx + offset
        if j < 0 or j >= n:
            continue
        o = (rows[idx].get("original") or "").strip()
        t = (rows[j].get("translated") or "").strip()
        if not o or not t:
            continue
        valid_pairs += 1
        if _is_dlg_line(o) or _is_dlg_line(t):
            dlg_total += 1
            if _is_dlg_line(o) == _is_dlg_line(t):
                dlg_match += 1
        sc, sbad = _row_align_score(o, t)
        struct_sum += sc
        if sbad:
            strong_bad_cnt += 1

    avg_struct = (struct_sum / valid_pairs) if valid_pairs > 0 else 0.0
    dlg_acc = (dlg_match / dlg_total) if dlg_total > 0 else 1.0
    return {
        "offset": offset,
        "valid_pairs": valid_pairs,
        "dlg_total": dlg_total,
        "dlg_match": dlg_match,
        "dlg_acc": round(dlg_acc, 3),
        "avg_struct": round(avg_struct, 3),
        "strong_bad": strong_bad_cnt,
    }


def detect_episode_pid_shift(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    회차 내 문단들을 PID 숫자 순(_row_pid_sort_key)으로 정렬한 뒤
    ±1~±2칸 PID 밀림 여부를 0-RPD로 판정합니다.
    규약: offset k 는 `original[i]`가 현재 `translated[i + k]`와 매칭됨을 의미합니다.
    """
    sorted_rows = sorted(rows, key=_row_pid_sort_key)
    non_empty_rows = [r for r in sorted_rows if (r.get("original") or "").strip()]
    non_empty_trans = sum(1 for r in non_empty_rows if (r.get("translated") or "").strip())
    if len(non_empty_rows) < 10 or non_empty_trans < 10:
        return {"is_shifted": False, "recommended_offset": 0}

    orig_dlg_count = sum(1 for r in non_empty_rows if _is_dlg_line(r.get("original") or ""))
    base = _eval_shift_offset(non_empty_rows, 0)

    candidates = [_eval_shift_offset(non_empty_rows, off) for off in (-2, -1, 1, 2)]
    candidates.sort(key=lambda c: (c["avg_struct"], c["dlg_match"]), reverse=True)
    best = candidates[0]

    cond_dlg = (
        orig_dlg_count >= 4
        and best["valid_pairs"] >= 8
        and best["dlg_match"] >= base["dlg_match"] + 4
        and base["dlg_acc"] < 0.78
        and best["dlg_acc"] >= base["dlg_acc"] + 0.14
    )
    cond_struct = (
        non_empty_trans >= 15
        and best["valid_pairs"] >= 12
        and (best["avg_struct"] - base["avg_struct"]) >= 0.22
        and base["strong_bad"] >= 6
    )

    if not (cond_dlg or cond_struct):
        return {
            "is_shifted": False,
            "recommended_offset": 0,
            "base_dlg_acc": base["dlg_acc"],
            "best_offset_candidate": best["offset"],
            "best_dlg_acc": best["dlg_acc"],
        }

    # 밀림 시작 위치 추정
    start_idx = 0
    off = best["offset"]
    for idx in range(len(non_empty_rows)):
        j = idx + off
        if j < 0 or j >= len(non_empty_rows):
            continue
        sc0, bad0 = _row_align_score(non_empty_rows[idx].get("original") or "", non_empty_rows[idx].get("translated") or "")
        sc1, _ = _row_align_score(non_empty_rows[idx].get("original") or "", non_empty_rows[j].get("translated") or "")
        if bad0 and sc1 > sc0 + 0.25:
            start_idx = idx
            break

    return {
        "is_shifted": True,
        "recommended_offset": off,
        "base_dlg_acc": base["dlg_acc"],
        "best_dlg_acc": best["dlg_acc"],
        "base_avg_struct": base["avg_struct"],
        "best_avg_struct": best["avg_struct"],
        "strong_mismatches": base["strong_bad"],
        "start_idx": start_idx,
        "total_rows": len(non_empty_rows),
    }


def _load_sorted_chapter_rows(conn: Any, folder_name: str, url: str) -> List[Dict[str, Any]]:
    cur = conn.cursor()
    norm_u = url.split("#")[0].strip().rstrip("/")
    cur.execute(
        """
        SELECT id, url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order
        FROM translations
        WHERE folderName = ? AND (url = ? OR url = ? OR RTRIM(url, '/') = ?)
        ORDER BY id ASC
        """,
        (folder_name, url, norm_u, norm_u),
    )
    rows = cur.fetchall()
    rows.sort(key=_row_pid_sort_key)
    return rows


def preview_episode_shift(folder_name: str, url: str, offset: int) -> Dict[str, Any]:
    """PID 밀림 복구 적용 전후 좌우 대조 미리보기를 반환합니다."""
    if offset == 0 or offset < -5 or offset > 5:
        raise ValueError("offset은 0이 아닌 -5~+5 정수여야 합니다.")

    conn = sdb.get_sqlite_conn(as_dict=True)
    try:
        rows = _load_sorted_chapter_rows(conn, folder_name, url)
    finally:
        conn.close()

    n = len(rows)
    if n == 0:
        raise KeyError("해당 회차 문단을 찾을 수 없습니다.")

    base_stats = _eval_shift_offset(rows, 0)
    after_stats = _eval_shift_offset(rows, offset)

    preview_rows: List[Dict[str, Any]] = []
    for idx, r in enumerate(rows):
        src_idx = idx + offset
        after_trans = (rows[src_idx].get("translated") or "") if 0 <= src_idx < n else ""
        preview_rows.append({
            "index": idx,
            "id": r.get("id"),
            "pid": r.get("pid") or "",
            "original": r.get("original") or "",
            "before_translated": r.get("translated") or "",
            "after_translated": after_trans,
        })

    return {
        "folder_name": folder_name,
        "url": rows[0].get("url") or url,
        "title": next((r.get("title") for r in rows if r.get("title")), ""),
        "offset": offset,
        "is_reviewed": reviewed_service.is_chapter_reviewed(rows[0].get("url") or url, folder_name),
        "before_stats": base_stats,
        "after_stats": after_stats,
        "total_rows": n,
        "preview_rows": preview_rows,
    }


def apply_episode_shift(
    folder_name: str,
    url: str,
    offset: int,
    start_idx: int = 0,
    end_idx: Optional[int] = None,
) -> Dict[str, Any]:
    """
    회차 내 [start_idx..end_idx] 구간에서 `new_trans[i] = old_trans[i + offset]`로
    번역문만 회전 복구합니다 (original/pid/timestamp 불변, updated_at 갱신, Undo 스냅샷 저장).
    """
    if offset == 0 or offset < -5 or offset > 5:
        raise ValueError("offset은 0이 아닌 -5~+5 정수여야 합니다.")

    db = sdb.SessionLocal()
    now_ts = int(time.time())
    batch_id = f"shift_{uuid.uuid4().hex[:12]}"
    try:
        norm_u = url.split("#")[0].strip().rstrip("/")
        rows = (
            db.query(Translation)
            .filter(
                Translation.folderName == folder_name,
                Translation.url.in_(list({url, norm_u, norm_u + "/"})),
            )
            .all()
        )
        if not rows:
            raise KeyError("해당 회차 문단을 찾을 수 없습니다.")

        actual_url = rows[0].url
        if reviewed_service.is_chapter_reviewed(actual_url, folder_name):
            raise PermissionError("검수 완료 잠금된 회차는 정렬 복구를 적용할 수 없습니다.")

        wrap = [{"id": r.id, "pid": r.pid, "timestamp": r.timestamp, "_obj": r} for r in rows]
        wrap.sort(key=_row_pid_sort_key)
        sorted_objs: List[Translation] = [w["_obj"] for w in wrap]
        n = len(sorted_objs)

        lo = max(0, int(start_idx or 0))
        hi = n - 1 if end_idx is None else min(n - 1, int(end_idx))
        if hi < lo:
            raise ValueError("유효하지 않은 행 구간입니다.")

        target_slice = sorted_objs[lo : hi + 1]
        old_translated = [r.translated or "" for r in target_slice]
        snapshot_rows = [{"id": r.id, "pid": r.pid, "translated": r.translated or ""} for r in target_slice]

        changed_count = 0
        m = len(target_slice)
        for i, row_obj in enumerate(target_slice):
            src_i = i + offset
            new_val = old_translated[src_i] if 0 <= src_i < m else ""
            if (row_obj.translated or "") != new_val:
                row_obj.translated = new_val
                row_obj.updated_at = now_ts
                changed_count += 1

        ch_title = next((r.title for r in sorted_objs if r.title), actual_url)
        summary_txt = f"[{folder_name}] {ch_title} PID 밀림 복구 (offset={offset:+d}, {changed_count}행)"
        db.add(
            IntegrityUndoLog(
                batch_id=batch_id,
                action_type="pid_shift",
                folder_name=folder_name,
                chapter_url=actual_url,
                summary=summary_txt,
                snapshot_json=json.dumps({"rows": snapshot_rows, "offset": offset}, ensure_ascii=False),
                created_at=now_ts,
                undone_at=None,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    invalidate_integrity_cache(folder_name)
    return {
        "success": True,
        "batch_id": batch_id,
        "folder_name": folder_name,
        "url": actual_url,
        "offset": offset,
        "changed_count": changed_count,
    }


# ---------------------------------------------------------------------------
# 전 서재 0-RPD 스캔 & 회차별 건강도 & 수동 Decisions 검증
# ---------------------------------------------------------------------------

def _load_whitelist_sets(cur: Any) -> Tuple[Set[int], Set[Tuple[str, str]]]:
    cur.execute("SELECT translation_id, url, pid FROM abnormal_whitelist")
    wl_ids: Set[int] = set()
    wl_url_pids: Set[Tuple[str, str]] = set()
    for r in cur.fetchall():
        tid = r["translation_id"] if isinstance(r, dict) else r[0]
        u = r["url"] if isinstance(r, dict) else r[1]
        p = r["pid"] if isinstance(r, dict) else r[2]
        if tid is not None:
            wl_ids.add(int(tid))
        if u and p:
            wl_url_pids.add((u, p))
    return wl_ids, wl_url_pids


def scan_library_integrity(
    folder_name: Optional[str] = None,
    force_refresh: bool = False,
    severity: str = "all",
    limit: int = 200,
) -> Dict[str, Any]:
    """전 서재 또는 특정 작품의 수치·단위 오기 및 PID 밀림 후보를 0-RPD로 스캔합니다."""
    cache_key = folder_name or "__ALL__"
    now_mono = time.monotonic()

    base_result: Optional[Dict[str, Any]] = None
    if not force_refresh and cache_key in _SCAN_CACHE:
        ts, cached = _SCAN_CACHE[cache_key]
        if (now_mono - ts) < _SCAN_CACHE_TTL_SEC:
            base_result = cached

    if base_result is None:
        t0 = time.perf_counter()
        conn = sdb.get_sqlite_conn(as_dict=True)
        try:
            cur = conn.cursor()
            wl_ids, wl_url_pids = _load_whitelist_sets(cur)
            if folder_name == "미분류":
                cur.execute(
                    """
                    SELECT id, url, pid, original, translated, timestamp, folderName, title, toc_sort_order
                    FROM translations
                    WHERE folderName IS NULL AND translated IS NOT NULL AND translated != ''
                    """
                )
            elif folder_name:
                cur.execute(
                    """
                    SELECT id, url, pid, original, translated, timestamp, folderName, title, toc_sort_order
                    FROM translations
                    WHERE folderName = ? AND translated IS NOT NULL AND translated != ''
                    """,
                    (folder_name,),
                )
            else:
                cur.execute(
                    """
                    SELECT id, url, pid, original, translated, timestamp, folderName, title, toc_sort_order
                    FROM translations
                    WHERE translated IS NOT NULL AND translated != ''
                    """
                )

            all_drifts: List[Dict[str, Any]] = []
            by_chapter: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
            scanned_rows = 0

            while True:
                batch = cur.fetchmany(4000)
                if not batch:
                    break
                for r in batch:
                    scanned_rows += 1
                    fname = r["folderName"] or "미분류"
                    url = r["url"] or ""
                    by_chapter[(fname, url)].append(r)

                    tid = int(r["id"])
                    pid = r["pid"] or ""
                    if tid in wl_ids or (url, pid) in wl_url_pids:
                        continue

                    drift = detect_prose_numeric_drift(r["original"] or "", r["translated"] or "")
                    if drift.get("has_drift"):
                        all_drifts.append({
                            "id": tid,
                            "folderName": fname,
                            "url": url,
                            "title": r["title"] or url,
                            "pid": pid,
                            "original": r["original"] or "",
                            "translated": r["translated"] or "",
                            "severity": drift["severity"],
                            "drift_type": drift["drift_type"],
                            "reason": drift["reason"],
                            "original_numbers": drift.get("original_numbers") or [],
                            "translated_numbers": drift.get("translated_numbers") or [],
                        })
        finally:
            conn.close()

        # PID 밀림 회차 탐지
        shifted_chapters: List[Dict[str, Any]] = []
        for (fname, url), ch_rows in by_chapter.items():
            shift_res = detect_episode_pid_shift(ch_rows)
            if shift_res.get("is_shifted"):
                ch_title = next((x.get("title") for x in ch_rows if x.get("title")), url)
                toc_ord = next((x.get("toc_sort_order") for x in ch_rows if x.get("toc_sort_order") is not None), None)
                shifted_chapters.append({
                    "folderName": fname,
                    "url": url,
                    "title": ch_title,
                    "toc_sort_order": toc_ord,
                    **shift_res,
                })

        sev_rank = {"critical": 0, "high": 1, "medium": 2}
        all_drifts.sort(key=lambda d: (sev_rank.get(d["severity"], 9), d["folderName"], natural_sort_key(d["url"]), natural_sort_key(d["pid"])))
        shifted_chapters.sort(key=lambda s: (s["folderName"], s["toc_sort_order"] is None, s["toc_sort_order"] or 0, natural_sort_key(s["url"])))

        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        base_result = {
            "scanned_rows": scanned_rows,
            "scanned_chapters": len(by_chapter),
            "scan_ms": elapsed_ms,
            "all_drifts": all_drifts,
            "shifted_chapters": shifted_chapters,
            "summary": {
                "total_drifts": len(all_drifts),
                "critical": sum(1 for d in all_drifts if d["severity"] == "critical"),
                "high": sum(1 for d in all_drifts if d["severity"] == "high"),
                "medium": sum(1 for d in all_drifts if d["severity"] == "medium"),
                "shifted_episodes": len(shifted_chapters),
            },
        }
        _SCAN_CACHE[cache_key] = (now_mono, base_result)

    filtered_drifts = base_result["all_drifts"]
    if severity in ("critical", "high", "medium"):
        filtered_drifts = [d for d in filtered_drifts if d["severity"] == severity]

    safe_limit = max(1, min(int(limit or 200), 1000))
    return {
        "scanned_rows": base_result["scanned_rows"],
        "scanned_chapters": base_result["scanned_chapters"],
        "scan_ms": base_result["scan_ms"],
        "summary": base_result["summary"],
        "filtered_total": len(filtered_drifts),
        "drifts": filtered_drifts[:safe_limit],
        "shifted_chapters": base_result["shifted_chapters"],
    }


def verify_drift_items_with_decisions(translation_ids: List[int]) -> Dict[str, Any]:
    """선택된 수치 오기 의심 건(최대 20건)을 Decisions API(10,000 RPD) 1회 호출로 배치 검증합니다."""
    clean_ids = list(dict.fromkeys(int(i) for i in translation_ids if i is not None))
    if not clean_ids:
        return {"verified_count": 0, "results": []}
    if len(clean_ids) > 20:
        raise ValueError("1회 Decisions 검증은 최대 20건까지만 요청할 수 있습니다.")

    db = sdb.SessionLocal()
    try:
        rows = db.query(Translation).filter(Translation.id.in_(clean_ids)).all()
        if not rows:
            return {"verified_count": 0, "results": []}

        lines: List[str] = []
        questions: Dict[str, Dict[str, Any]] = {}
        row_by_qkey: Dict[str, Translation] = {}

        for r in rows:
            qkey = f"d_{r.id}"
            lines.append(
                f"[ID:{r.id}] 원문: {(r.original or '')[:280]} | 번역: {(r.translated or '')[:280]}"
            )
            questions[qkey] = {
                "type": "choice",
                "instructions": f"ID:{r.id} 수치·단위 오역 여부 판정",
                "criteria": {
                    "confirmed_drift": "실제 숫자 자릿수/배율/단위 오역 또는 누락",
                    "false_positive": "고유어·시각·관용 표현 등 자연스러운 정상 번역",
                    "uncertain": "전후 문맥 추가 확인 필요",
                },
            }
            row_by_qkey[qkey] = r

        res = call_decisions_api(
            "\n".join(lines),
            questions,
            module_key="integrity_numeric_audit",
            target_label=f"수치 레이더 배치 {len(rows)}건",
            items_processed=len(rows),
            hits_counter=lambda ans: sum(
                1 for v in ans.values() if isinstance(v, dict) and v.get("choice") == "confirmed_drift"
            ),
        )
        answers = res.get("answers") or {}
        now_ts = int(time.time())
        verified_results: List[Dict[str, Any]] = []

        for qkey, r in row_by_qkey.items():
            ans = answers.get(qkey) or {}
            verdict = str(ans.get("choice") or "uncertain")
            conf = float(ans.get("confidence") or 0.0)
            entity_key = f"trans:{r.id}"
            ev = (
                db.query(DecisionEvaluation)
                .filter(
                    DecisionEvaluation.module_key == "integrity_numeric_audit",
                    DecisionEvaluation.entity_key == entity_key,
                )
                .first()
            )
            payload_data = {
                "translation_id": r.id,
                "url": r.url,
                "pid": r.pid,
                "original": r.original,
                "translated": r.translated,
                "verdict": verdict,
                "confidence": conf,
            }
            if ev is None:
                ev = DecisionEvaluation(
                    module_key="integrity_numeric_audit",
                    entity_key=entity_key,
                    folder_name=r.folderName,
                    target_url=r.url,
                    verdict=verdict,
                    confidence=conf,
                    score=conf,
                    applied=0,
                    payload_json=json.dumps(payload_data, ensure_ascii=False),
                    created_at=now_ts,
                    updated_at=now_ts,
                )
                db.add(ev)
            else:
                ev.verdict = verdict
                ev.confidence = conf
                ev.score = conf
                ev.payload_json = json.dumps(payload_data, ensure_ascii=False)
                ev.updated_at = now_ts

            verified_results.append({
                "translation_id": r.id,
                "url": r.url,
                "pid": r.pid,
                "verdict": verdict,
                "confidence": conf,
            })

        db.commit()
        return {
            "verified_count": len(verified_results),
            "results": verified_results,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_book_chapter_health(folder_name: str, force_refresh: bool = False) -> Dict[str, Any]:
    """특정 작품의 회차별 번역 건강도(점수·등급·요약 툴팁)를 0-RPD로 산출합니다."""
    now_mono = time.monotonic()
    if not force_refresh and folder_name in _HEALTH_CACHE:
        ts, cached = _HEALTH_CACHE[folder_name]
        if (now_mono - ts) < _HEALTH_CACHE_TTL_SEC:
            return cached

    conn = sdb.get_sqlite_conn(as_dict=True)
    try:
        cur = conn.cursor()
        wl_ids, wl_url_pids = _load_whitelist_sets(cur)
        where_clause = "folderName IS NULL" if folder_name == "미분류" else "folderName = ?"
        params: Tuple[Any, ...] = () if folder_name == "미분류" else (folder_name,)
        cur.execute(
            f"""
            SELECT id, url, pid, original, translated, timestamp, title, toc_sort_order
            FROM translations
            WHERE {where_clause}
            ORDER BY id ASC
            """,
            params,
        )
        rows = cur.fetchall()
    finally:
        conn.close()

    by_url: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        u = (r.get("url") or "").strip()
        if u:
            by_url[u].append(r)

    chapters: List[Dict[str, Any]] = []
    for url, ch_rows in by_url.items():
        ch_rows.sort(key=_row_pid_sort_key)
        total_rows = len(ch_rows)
        empty_count = 0
        hdtrans_count = 0
        abnormal_count = 0
        drift_count = 0
        length_anomaly_count = 0
        ch_title = ""
        best_ts = -1
        toc_ord = None
        min_id = 1 << 60

        for r in ch_rows:
            rid = int(r["id"])
            min_id = min(min_id, rid)
            if r.get("toc_sort_order") is not None and (toc_ord is None or r["toc_sort_order"] < toc_ord):
                toc_ord = r["toc_sort_order"]
            rt = (r.get("title") or "").strip()
            rts = int(r.get("timestamp") or 0)
            if rt and rts >= best_ts:
                ch_title = rt
                best_ts = rts

            orig = r.get("original") or ""
            trans = r.get("translated") or ""
            if not trans.strip():
                empty_count += 1
                continue
            if rts == 0:
                hdtrans_count += 1

            pid = r.get("pid") or ""
            whitelisted = (rid in wl_ids) or ((url, pid) in wl_url_pids)
            if not whitelisted:
                cat = classify_translation(orig, trans)
                if cat in ("partial_untranslated", "other_language", "verbatim_or_empty", "paraphrased_jp", "paraphrased_zh"):
                    abnormal_count += 1
                drift = detect_prose_numeric_drift(orig, trans)
                if drift.get("has_drift"):
                    drift_count += 1

            len_o = len(orig.strip())
            len_t = len(trans.strip())
            if len_o >= 25 and (len_t > len_o * 3.2 + 30 or len_t < len_o * 0.25):
                length_anomaly_count += 1

        shift_res = detect_episode_pid_shift(ch_rows)
        is_shifted = bool(shift_res.get("is_shifted"))
        shift_offset = int(shift_res.get("recommended_offset") or 0)

        non_empty = max(total_rows - empty_count, 1)
        hdtrans_ratio = round(hdtrans_count / total_rows, 3) if total_rows > 0 else 0.0
        abnormal_ratio = abnormal_count / non_empty

        defect_penalty = (
            (35 if is_shifted else 0)
            + min(30, drift_count * 10)
            + min(25, round(abnormal_ratio * 100 * 1.5))
            + min(15, length_anomaly_count * 4)
        )
        hdtrans_penalty = min(15, round(hdtrans_ratio * 15)) if hdtrans_ratio >= 0.5 else 0
        defect_score = int(max(0, min(100, 100 - defect_penalty)))
        score = int(max(0, min(100, 100 - defect_penalty - hdtrans_penalty)))

        if is_shifted or abnormal_count >= 3 or drift_count >= 2 or defect_score < 60:
            grade = "bad"
        elif abnormal_count >= 1 or drift_count >= 1 or length_anomaly_count >= 3 or defect_score < 82:
            grade = "warn"
        elif hdtrans_ratio >= 0.5:
            grade = "hdtrans"
        else:
            grade = "good"

        issues: List[str] = []
        if is_shifted:
            issues.append(f"PID 밀림(offset {shift_offset:+d})")
        if drift_count > 0:
            issues.append(f"수치오기 {drift_count}건")
        if abnormal_count > 0:
            issues.append(f"이상번역 {abnormal_count}건")
        if length_anomaly_count > 0:
            issues.append(f"길이이상 {length_anomaly_count}건")
        if hdtrans_count > 0:
            issues.append(f"hdTrans {round(hdtrans_ratio * 100)}%")
        if empty_count > 0:
            issues.append(f"미번역 {empty_count}행")
        tooltip = f"건강도 {score}점" + (f" · {', '.join(issues)}" if issues else " · 양호")

        chapters.append({
            "url": url,
            "title": ch_title or url,
            "toc_sort_order": toc_ord,
            "min_id": min_id,
            "total_rows": total_rows,
            "empty_count": empty_count,
            "hdtrans_count": hdtrans_count,
            "hdtrans_ratio": hdtrans_ratio,
            "abnormal_count": abnormal_count,
            "drift_count": drift_count,
            "length_anomaly_count": length_anomaly_count,
            "is_shifted": is_shifted,
            "shift_offset": shift_offset,
            "health_score": score,
            "grade": grade,
            "summary_tooltip": tooltip,
        })

    chapters.sort(
        key=lambda x: (
            x["toc_sort_order"] is None,
            x["toc_sort_order"] if x["toc_sort_order"] is not None else 0,
            x["min_id"],
            natural_sort_key(x["url"]),
            natural_sort_key(x["title"]),
        )
    )
    res = {
        "book_name": folder_name,
        "chapters": chapters,
        "summary": {
            "total": len(chapters),
            "good": sum(1 for c in chapters if c["grade"] == "good"),
            "hdtrans": sum(1 for c in chapters if c["grade"] == "hdtrans"),
            "warn": sum(1 for c in chapters if c["grade"] == "warn"),
            "bad": sum(1 for c in chapters if c["grade"] == "bad"),
        },
    }
    _HEALTH_CACHE[folder_name] = (now_mono, res)
    return res
