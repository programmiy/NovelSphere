"""
LitRPG 상태창·감정·프로필 블록 룰베이스 감지기, 0-RPD 수치 오기 감지기,
및 스포일러-제로 회차 간 스탯 Diff 산출 서비스.

- translations DB의 원문/번역 텍스트는 절대 수정하지 않는 비파괴 뷰 레이어 분석입니다.
- Python / Web JS (server/static/status_hud.js) / Mobile Dart (mobile_app/lib/services/status_window_parser.dart)
  3개 런타임이 tests/fixtures/status_window_vectors.json 공통 테스트 벡터로 동일 동작을 보장합니다.
"""

from collections import Counter
import re
import unicodedata
from typing import Any, Dict, List, Optional, Set, Tuple

from server.database import get_sqlite_conn
from server.utils import natural_sort_key


# ---------------------------------------------------------------------------
# 상수 & 사전
# ---------------------------------------------------------------------------

MAX_FRAMED_BLOCK_LEN = 45
MAX_UNFRAMED_BLOCK_LEN = 50
MAX_CONTINUATION_RUN = 12
MAX_CONTINUATION_LEN = 60

_BORDER_CHARS = set(
    "=-─━―_*~□■◇◆△▲▽▼○●★☆+|｜※#/"
    "┏┓┗┛┌┐└┘╔╗╚╝╭╮╰╯═║"
)

_ELLIPSIS_ONLY_RE = re.compile(r"^[.…・·•\s]+$")
_URL_SCHEME_RE = re.compile(r"https?://", re.IGNORECASE)
_TIME_OR_RATIO_START_RE = re.compile(r"^\d+\s*:\s*\d+")
_PURE_DIGITS_RE = re.compile(r"^\d+$")

_BRACKET_KV_TOKEN_RE = re.compile(r"[【［]([^【】［］\r\n]{1,28})[】］]\s*(?::\s*)?")
_ENTITY_HEADER_PREFIX_RE = re.compile(r"^[◆◇■□▼▽★☆◎●▶▷]+")
_BRACKET_HEADER_RE = re.compile(r"^[【［\[『〈《]([^】］\]』〉》\r\n]{1,36})[】］\]』〉》]$")
_SECTION_ONLY_RE = re.compile(r"^[【［\[]([^】］\]\r\n]{1,24})[】］\]]$")
_LEADING_BULLET_RE = re.compile(r"^[・·•\-*]+\s*")

_HEADER_HINT_RE = re.compile(
    r"(?:스테이터스|상태창|상태|감정\s*결과|감정|프로필|자기소개|능력치|스킬\s*일람|스탯|카드|정보|"
    r"ステータス|鑑定結果|鑑定|プロフィール|自己紹介|status|profile|appraisal)",
    re.IGNORECASE,
)
_BARE_HEADER_RE = re.compile(
    r"^(?:스테이터스|상태창|감정\s*결과|감정|프로필|능력치|자기소개|스킬\s*일람|"
    r"ステータス|鑑定結果|プロフィール|STATUS|PROFILE|APPRAISAL)(?:\s*[:\-]?\s*)$",
    re.IGNORECASE,
)
_APPRAISAL_HINT_RE = re.compile(r"(?:감정|아이템|무기|장비|마도구|아티팩트|鑑定|appraisal)", re.IGNORECASE)
_PROFILE_HINT_RE = re.compile(r"(?:프로필|자기소개|소개\s*카드|プロフィール|自己紹介|profile)", re.IGNORECASE)

_SENTENCE_END_PUNCT_RE = re.compile(r"(?:[。.!?…~][a-zA-Z0-9\s]*$|……|\.\.\.)")
_KOREAN_PROSE_ENDING_RE = re.compile(
    r"(?:입니다|습니다|ㅂ니다|했다|였다|이다|있다|없다|된다|한다|갔다|왔다|봤다|"
    r"한다네|라네|구나|잖아|거든|군요|네요|해요|돼요|할까|일까|인가요|나요|"
    r"라니|다니|다니요|걸요|군요|건가|인가)\s*[.!?~a-zA-Z]*$"
)

_RUBY_ANGLE_STRIP_RE = re.compile(r"《[^《》\r\n]*》")
_BOUTEN_PAREN_STRIP_RE = re.compile(r"[（(][・·•丶﹅]+[）)]")
_THOUSANDS_COMMA_RE = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_NUMBER_TOKEN_RE = re.compile(r"\d+(?:\.\d+)?")
_CJK_NUMERAL_RE = re.compile(r"[一二三四五六七八九十百千万億兆零〇]")

_ENTITY_MODIFIER_PAREN_RE = re.compile(
    r"\s*[(\[（【]\s*(?:before|after|전|후|前|後|구|신|초기|현재|\d+)\s*[)\]）】]\s*$",
    re.IGNORECASE,
)
_PAREN_CONTENT_RE = re.compile(r"\([^)]*\)")
_PID_DIGITS_RE = re.compile(r"^[pPlL]?(\d+)$")

_ENTITY_NAME_KEYS: Set[str] = {
    "이름", "성명", "명칭", "개체명", "진명", "name", "名前",
}

_LIST_KEYS: Set[str] = {
    "스킬", "고유 스킬", "특수 스킬", "통상 스킬", "내성 스킬", "레어 스킬",
    "기능 스킬", "직종 스킬", "유니크 스킬", "엑스트라 스킬", "패시브 스킬", "액티브 스킬",
    "패시브", "액티브", "마법", "어빌리티", "아츠", "기프트", "특성", "칭호",
    "장비", "무기", "방어구", "장신구", "소지품", "아이템", "가호", "축복", "권속",
    "skills", "skill", "titles", "equipment", "items",
    "スキル", "固有スキル", "特殊スキル", "通常スキル", "耐性スキル", "レアスキル",
    "職種スキル", "称号", "装備", "特性", "魔法",
}

_LONG_VALUE_KEYS: Set[str] = _LIST_KEYS | {
    "상세", "설명", "효과", "비고", "내용", "정보", "특기", "퍼스낼리티", "성격",
    "좋아하는 것", "싫어하는 것", "반 친구들에게 한마디", "한마디", "소속", "지위",
    "detail", "description", "effect", "personality",
    "詳細", "説明", "効果", "備考", "パーソナリティ", "好きなもの", "嫌いなもの", "地位",
}

_KNOWN_KEYS: Set[str] = _ENTITY_NAME_KEYS | _LONG_VALUE_KEYS | {
    "성별", "나이", "연령", "신장", "키", "체중", "몸무게", "쓰리 사이즈", "쓰리사이즈",
    "생년월일", "생일", "출신", "출신 중", "계급", "작위", "직위", "종족", "직업", "직종",
    "클래스", "메인 직업", "서브 직업", "메인 좁", "서브 좁", "이명", "별명",
    "상태", "컨디션", "배드 스테이터스", "상태이상", "제작자", "제작", "품질",
    "레어도", "희귀도", "등급", "랭크", "탐색 자격", "자격", "취미", "종합 평가", "평가",
    "전투력", "위험도", "현상금", "소지금", "골드", "속성", "적성", "동료", "파티",
    "계약", "저주", "업", "카르마",
    "레벨", "lv", "level", "hp", "mp", "sp", "str", "vit", "agi", "dex",
    "int", "mnd", "luk", "atk", "def", "spd", "exp", "경험치", "체력", "생명력",
    "마력", "마나", "기력", "스태미나", "근력", "완력", "힘", "내구", "내구력",
    "체질", "민첩", "민첩성", "속도", "재주", "손재주", "기용", "지능", "지력", "마공",
    "정신", "정신력", "운", "행운", "매력", "무용", "통솔", "내정",
    "공격", "공격력", "방어", "방어력", "마법 공격력", "마법 방어력", "회피", "명중",
    "치명타", "크리티컬", "숙련도", "능력치", "스탯", "포인트", "스탯 포인트",
    "스킬 포인트", "남은 포인트",
    "race", "job", "class", "rank", "age", "gender", "sex", "status", "maker",
    "種族", "職業", "職種", "年齢", "性別", "身長", "体重", "スリーサイズ",
    "レベル", "総合評価", "筋力", "耐久力", "敏捷度", "器用度", "魔力", "精神力", "幸運",
    "武勇", "統率", "知力", "内政", "魅力", "熟練度", "探索資格", "バッドステータス",
    "制作者", "出身中", "趣味",
}

_KNOWN_KEY_SUFFIXES = (
    "내성", "스킬", "마법", "공격력", "방어력", "포인트", "랭크", "등급",
    "레벨", "적성", "보정", "저항", "경험치", "스테이터스", "파라미터",
    "자격", "사이즈", "한마디", "耐性", "スキル", "魔法",
)

_RANK_ORDER: Dict[str, int] = {
    "G-": 1, "G": 2, "G+": 3,
    "F-": 4, "F": 5, "F+": 6,
    "E-": 7, "E": 8, "E+": 9,
    "D-": 10, "D": 11, "D+": 12,
    "C-": 13, "C": 14, "C+": 15,
    "B-": 16, "B": 17, "B+": 18,
    "A-": 19, "A": 20, "A+": 21,
    "AA": 22, "AAA": 23,
    "S-": 24, "S": 25, "S+": 26,
    "SS-": 27, "SS": 28, "SS+": 29,
    "SSS-": 30, "SSS": 31, "SSS+": 32,
    "EX": 35,
}


# ---------------------------------------------------------------------------
# 정규화 & 라인 분류 순수 함수
# ---------------------------------------------------------------------------

def normalize_nfkc(text: str) -> str:
    """전각 영숫자·공백·기호를 반각으로 정규화(매칭 전용)."""
    if not text:
        return ""
    return unicodedata.normalize("NFKC", text)


def _norm_key_for_lookup(key: str) -> str:
    k = normalize_nfkc(key or "").strip()
    k = _LEADING_BULLET_RE.sub("", k)
    k = k.strip("【】[]［］")
    k = re.sub(r"\s+", " ", k).strip().lower()
    return k


def is_known_status_key(key: str) -> bool:
    norm = _norm_key_for_lookup(key)
    if not norm:
        return False
    if norm in _KNOWN_KEYS:
        return True
    stripped_paren = re.sub(r"\s+", " ", _PAREN_CONTENT_RE.sub("", norm)).strip()
    if stripped_paren and stripped_paren in _KNOWN_KEYS:
        return True
    compact = stripped_paren.replace(" ", "")
    if compact in _KNOWN_KEYS:
        return True
    return any(compact.endswith(suf) for suf in _KNOWN_KEY_SUFFIXES)


def _is_list_key(key: str) -> bool:
    norm = _norm_key_for_lookup(key)
    if norm in _LIST_KEYS:
        return True
    compact = norm.replace(" ", "")
    return any(compact.endswith(s) for s in ("스킬", "칭호", "장비", "특성", "마법", "아이템", "소지품", "권속", "スキル"))


def _is_long_value_key(key: str) -> bool:
    norm = _norm_key_for_lookup(key)
    if norm in _LONG_VALUE_KEYS:
        return True
    stripped_paren = re.sub(r"\s+", " ", _PAREN_CONTENT_RE.sub("", norm)).strip()
    return stripped_paren in _LONG_VALUE_KEYS or _is_list_key(norm)


def is_border_line(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    norm = normalize_nfkc(raw).strip()
    if _ELLIPSIS_ONLY_RE.match(norm):
        return False
    non_space = re.sub(r"\s+", "", norm)
    if len(non_space) < 3:
        return False
    return all(ch in _BORDER_CHARS for ch in non_space)


def is_dialogue_line(text: str) -> bool:
    raw = (text or "").strip()
    if not raw:
        return False
    first = raw[0]
    if first in ('「', '」', '"', "'", '“', '‘'):
        return True
    if first == '『':
        # 『자기소개 카드』처럼 카드/상태창 제목은 대사로 간주하지 않는다.
        return not bool(_BRACKET_HEADER_RE.match(raw) and _HEADER_HINT_RE.search(raw))
    return False


def is_section_line(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or is_dialogue_line(raw):
        return False
    if _ENTITY_HEADER_PREFIX_RE.match(raw):
        body = _ENTITY_HEADER_PREFIX_RE.sub("", raw).strip()
        return 1 <= len(body) <= 40 and not _SENTENCE_END_PUNCT_RE.search(body)
    m = _SECTION_ONLY_RE.match(raw)
    if m:
        inner = m.group(1).strip()
        return bool(inner) and not _PURE_DIGITS_RE.match(inner)
    return False


def is_header_line(text: str) -> bool:
    raw = (text or "").strip()
    if not raw or len(raw) > 45 or is_dialogue_line(raw) or is_border_line(raw):
        return False
    if _ENTITY_HEADER_PREFIX_RE.match(raw):
        body = _ENTITY_HEADER_PREFIX_RE.sub("", raw).strip()
        return 1 <= len(body) <= 40 and not _SENTENCE_END_PUNCT_RE.search(body)
    m = _BRACKET_HEADER_RE.match(raw)
    if m:
        inner = m.group(1).strip()
        return bool(_HEADER_HINT_RE.search(inner))
    if _BARE_HEADER_RE.match(normalize_nfkc(raw)):
        return True
    return False


def _validate_kv_key(raw_key: str) -> Optional[str]:
    key = re.sub(r"\s+", " ", _LEADING_BULLET_RE.sub("", raw_key or "")).strip()
    if not key or len(key) > 28:
        return None
    if _PURE_DIGITS_RE.match(key):
        return None
    if re.search(r"https?$", key, re.IGNORECASE):
        return None
    outside_paren = _PAREN_CONTENT_RE.sub("", key)
    if re.search(r"[。.!?「」『』,…]", outside_paren):
        return None
    if not re.search(r"[가-힣a-zA-Z\u3040-\u30FF\u4E00-\u9FFF]", key):
        return None
    return key


def _clean_kv_value(raw_val: str) -> str:
    val = re.sub(r"\s+", " ", (raw_val or "")).strip()
    return val


def _split_colon_single(segment: str) -> Optional[Dict[str, str]]:
    idx = segment.find(":")
    if idx <= 0:
        return None
    if segment[idx : idx + 3] == "://":
        return None
    raw_key = segment[:idx].strip()
    raw_val = segment[idx + 1 :].strip()
    key = _validate_kv_key(raw_key)
    if not key:
        return None
    if raw_val and _PURE_DIGITS_RE.match(raw_key[-1]) and _PURE_DIGITS_RE.match(raw_val[0]):
        return None
    max_len = 320 if _is_long_value_key(key) else 140
    if len(raw_val) > max_len:
        return None
    return {"key": key, "value": _clean_kv_value(raw_val)}


def _split_inline_multi_colon(segment: str) -> Optional[List[Dict[str, str]]]:
    """`나이: 28 성별: 남 종족: 인족` 또는 `무용: 12 통솔: 14 ...` 한 줄 다중 쌍 분할."""
    colon_matches = list(re.finditer(r":(?!//)", segment))
    if len(colon_matches) <= 1:
        single = _split_colon_single(segment)
        return [single] if single else None

    # 첫 콜론이 서술 키(상세/설명 등)이면 문장 내부 콜론 오분할 방지를 위해 단일 쌍 우선 검사
    first_key = _validate_kv_key(segment[: colon_matches[0].start()].strip())
    if not first_key:
        return None
    if _is_long_value_key(first_key) and len(segment) > 90:
        single = _split_colon_single(segment)
        return [single] if single else None

    # 각 콜론 직전 마지막 토큰(또는 알려진 키 2어절)의 시작 오프셋 찾기
    boundaries: List[Tuple[int, int, str]] = []  # (key_start, colon_pos, key)
    for idx_m, m in enumerate(colon_matches):
        cpos = m.start()
        if idx_m == 0:
            boundaries.append((0, cpos, first_key))
            continue

        prev_colon = colon_matches[idx_m - 1].start()
        between = segment[prev_colon + 1 : cpos]
        # 뒤쪽에서 1~2어절 후보를 검사해 키 시작점 판별
        cand_m2 = re.search(r"(?:^|\s)([^\s:]{1,12}\s+[^\s:]{1,12})\s*$", between)
        cand_m1 = re.search(r"(?:^|\s)([^\s:]{1,16})\s*$", between)

        chosen_start: Optional[int] = None
        chosen_key: Optional[str] = None
        if cand_m2:
            k2 = _validate_kv_key(cand_m2.group(1))
            if k2 and is_known_status_key(k2):
                offset_in_between = cand_m2.start(1)
                chosen_start = prev_colon + 1 + offset_in_between
                chosen_key = k2
        if chosen_key is None and cand_m1:
            k1 = _validate_kv_key(cand_m1.group(1))
            if k1:
                # 2개 이상 쌍을 만들려면 후속 키가 알려진 키이거나 공백 2칸 이상으로 분리되어야 함
                prefix_before_k1 = between[: cand_m1.start(1)]
                if is_known_status_key(k1) or re.search(r"\s{2,}$", prefix_before_k1) or idx_m == 1 and prefix_before_k1.strip():
                    chosen_start = prev_colon + 1 + cand_m1.start(1)
                    chosen_key = k1

        if chosen_key is not None and chosen_start is not None:
            boundaries.append((chosen_start, cpos, chosen_key))

    if len(boundaries) <= 1:
        single = _split_colon_single(segment)
        return [single] if single else None

    pairs: List[Dict[str, str]] = []
    for b_idx, (_, cpos, key) in enumerate(boundaries):
        val_end = boundaries[b_idx + 1][0] if b_idx + 1 < len(boundaries) else len(segment)
        val = _clean_kv_value(segment[cpos + 1 : val_end])
        max_len = 320 if _is_long_value_key(key) else 140
        if len(val) > max_len:
            return None
        pairs.append({"key": key, "value": val})
    return pairs


def parse_key_value_line(text: str) -> List[Dict[str, str]]:
    """한 줄에서 하나 이상의 `키: 값` 또는 `【키】 값` 쌍을 추출합니다."""
    raw = (text or "").strip()
    if not raw or is_dialogue_line(raw) or is_border_line(raw):
        return []

    norm = normalize_nfkc(raw).strip()
    if _TIME_OR_RATIO_START_RE.match(norm):
        return []
    if _URL_SCHEME_RE.match(norm):
        return []

    # 1. 【키】 / ［키］ 형식 (【이름】：미나세 유즈키  【종합 평가】：73,100 / 【특수 스킬】 없음)
    bracket_matches = list(_BRACKET_KV_TOKEN_RE.finditer(norm))
    if bracket_matches and bracket_matches[0].start() == 0:
        # 단일 【제목】만 있고 뒤 텍스트가 없으며 콜론도 없으면 헤더/섹션이지 KV가 아님
        if len(bracket_matches) == 1 and not norm[bracket_matches[0].end() :].strip() and ":" not in bracket_matches[0].group(0):
            return []
        pairs: List[Dict[str, str]] = []
        for idx_b, bm in enumerate(bracket_matches):
            key = _validate_kv_key(bm.group(1))
            if not key:
                return []
            val_end = bracket_matches[idx_b + 1].start() if idx_b + 1 < len(bracket_matches) else len(norm)
            val = _clean_kv_value(norm[bm.end() : val_end].strip().rstrip("/"))
            max_len = 320 if _is_long_value_key(key) else 140
            if len(val) > max_len:
                return []
            pairs.append({"key": key, "value": val})
        return pairs

    # 2. `/` 또는 `｜` 다중 구분선 (각 분할 조각에 모두 콜론이 있을 때만 분할; `HP: 340 / 340` 보호)
    if "/" in norm and not _URL_SCHEME_RE.search(norm):
        parts = [p.strip() for p in norm.split("/") if p.strip()]
        if len(parts) >= 2 and all(":" in p for p in parts):
            all_pairs: List[Dict[str, str]] = []
            valid_all = True
            for part in parts:
                sub = _split_inline_multi_colon(part)
                if not sub:
                    valid_all = False
                    break
                all_pairs.extend(sub)
            if valid_all and all_pairs:
                return all_pairs

    if ":" not in norm:
        return []
    return _split_inline_multi_colon(norm) or []


def is_continuation_line(text: str, active_list_key: Optional[str]) -> bool:
    if not active_list_key:
        return False
    raw = (text or "").strip()
    if not raw or len(raw) > MAX_CONTINUATION_LEN:
        return False
    if is_border_line(raw) or is_dialogue_line(raw) or is_header_line(raw) or is_section_line(raw):
        return False
    if parse_key_value_line(raw):
        return False
    if _SENTENCE_END_PUNCT_RE.search(raw):
        return False
    if _KOREAN_PROSE_ENDING_RE.search(raw):
        return False
    return True


def _strip_ruby_tokens(text: str) -> str:
    s = _RUBY_ANGLE_STRIP_RE.sub("", text or "")
    s = _BOUTEN_PAREN_STRIP_RE.sub("", s)
    return s


def _extract_number_tokens(text: str) -> List[str]:
    norm = normalize_nfkc(text)
    norm = _THOUSANDS_COMMA_RE.sub("", norm)
    return _NUMBER_TOKEN_RE.findall(norm)


def _is_sub_multiset(sub: List[str], sup: List[str]) -> bool:
    c_sub = Counter(sub)
    c_sup = Counter(sup)
    return all(c_sup[k] >= v for k, v in c_sub.items())


def detect_numeric_drift(original: str, translated: str) -> Dict[str, Any]:
    """
    원문과 번역문의 숫자 멀티셋을 비교해 숫자 오기/누락 의심 여부를 반환합니다.
    - 루비(`《...》`)·방점(`(・)`) 토큰을 제외한 기본 비교 + 루비 포함 보조 비교로 오탐을 차단합니다.
    - 원문에 아라비아/전각 숫자가 없고 한자 수사(第一 등)가 번역에서 아라비아 숫자가 된 경우는 정상으로 간주합니다.
    """
    orig = (original or "").strip()
    trans = (translated or "").strip()
    if not orig or not trans:
        return {"has_drift": False, "original_numbers": [], "translated_numbers": []}

    orig_base = _extract_number_tokens(_strip_ruby_tokens(orig))
    if not orig_base:
        return {"has_drift": False, "original_numbers": [], "translated_numbers": []}

    trans_base = _extract_number_tokens(_strip_ruby_tokens(trans))
    if orig_base == trans_base:
        return {"has_drift": False, "original_numbers": orig_base, "translated_numbers": trans_base}

    orig_all = _extract_number_tokens(orig)
    trans_all = _extract_number_tokens(trans)
    if orig_all == trans_all or orig_base == trans_all:
        return {"has_drift": False, "original_numbers": orig_base, "translated_numbers": trans_all}

    if _CJK_NUMERAL_RE.search(orig) and _is_sub_multiset(orig_base, trans_base):
        return {"has_drift": False, "original_numbers": orig_base, "translated_numbers": trans_base}

    return {
        "has_drift": True,
        "original_numbers": orig_base,
        "translated_numbers": trans_base,
    }


def extract_entity_key(header: str, pairs: List[Dict[str, str]]) -> Tuple[str, str]:
    """개체 식별용 (표시 라벨, 정규화 키) 튜플을 반환합니다. 식별 불가 시 ('', '')."""
    for pair in pairs:
        if _norm_key_for_lookup(pair.get("key", "")) in _ENTITY_NAME_KEYS:
            raw_val = _RUBY_ANGLE_STRIP_RE.sub("", pair.get("value") or "").strip()
            raw_val = raw_val.replace("｜", "").replace("|", "").strip()
            if raw_val:
                norm_key = re.sub(r"\s+", "", normalize_nfkc(raw_val)).lower()
                return raw_val, norm_key

    hdr = (header or "").strip()
    if hdr and _ENTITY_HEADER_PREFIX_RE.match(hdr):
        label = _ENTITY_HEADER_PREFIX_RE.sub("", hdr).strip()
        label = _RUBY_ANGLE_STRIP_RE.sub("", label).replace("｜", "").replace("|", "").strip()
        label = _ENTITY_MODIFIER_PAREN_RE.sub("", label).strip()
        if label and not _HEADER_HINT_RE.fullmatch(label):
            norm_key = re.sub(r"\s+", "", normalize_nfkc(label)).lower()
            return label, norm_key

    return "", ""


def _split_list_values(raw_val: str) -> List[str]:
    val = (raw_val or "").strip()
    if not val or val in ("없음", "なし", "-", "—", "없다"):
        return []
    # 《화염 마법》《감정》 형태
    angle_matches = re.findall(r"《([^《》\r\n]+)》", val)
    if angle_matches and not _RUBY_ANGLE_STRIP_RE.sub("", val).replace("｜", "").replace("|", "").strip():
        return [m.strip() for m in angle_matches if m.strip()]

    # 콤마/가운뎃구분자/2칸 이상 공백 분할 (괄호 안 콤마는 보존)
    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in val:
        if ch in "(（[【《":
            depth += 1
        elif ch in ")）]】》":
            depth = max(0, depth - 1)
        if depth == 0 and ch in (",", "、", "/"):
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)

    if len(parts) == 1 and re.search(r"[\u3000 ]{2,}", parts[0]):
        sub = [s.strip() for s in re.split(r"[\u3000 ]{2,}", parts[0]) if s.strip()]
        if len(sub) > 1:
            return sub
    return parts


def _row_display_text(row: Dict[str, Any]) -> str:
    trans = (row.get("translated") or "").strip()
    if trans:
        return trans
    return (row.get("original") or "").strip()


def _infer_block_kind(title: str, pairs: List[Dict[str, str]]) -> str:
    keys = {_norm_key_for_lookup(p.get("key", "")) for p in pairs}
    has_combat_core = bool(keys & {"hp", "mp", "sp", "레벨", "lv", "level", "근력", "민첩", "민첩성", "마력", "내구력", "고유 스킬", "통상 스킬", "내성 스킬"})
    if _PROFILE_HINT_RE.search(title or "") or (
        bool(keys & {"취미", "생년월일", "생일", "좋아하는 것", "싫어하는 것", "반 친구들에게 한마디", "한마디", "퍼스낼리티", "출신 중", "쓰리 사이즈", "쓰리사이즈"})
        and not has_combat_core
    ):
        return "profile"
    if _APPRAISAL_HINT_RE.search(title or "") or (
        bool(keys & {"상세", "제작자", "제작", "품질", "효과"})
        and not bool(keys & {"hp", "mp", "레벨", "lv", "종족", "직업", "직종"})
    ):
        return "appraisal"
    return "status"


def _finalize_block(
    block_index: int,
    start_idx: int,
    end_idx: int,
    framed: bool,
    raw_rows: List[Dict[str, Any]],
    row_metas: List[Dict[str, Any]],
) -> Dict[str, Any]:
    all_pairs: List[Dict[str, str]] = []
    stats_map: Dict[str, str] = {}
    list_map: Dict[str, List[str]] = {}
    header_text = ""
    drift_count = 0
    built_rows: List[Dict[str, Any]] = []

    for row, meta in zip(raw_rows, row_metas, strict=True):
        rtype = meta["row_type"]
        pairs = meta.get("pairs") or []
        drift = detect_numeric_drift(row.get("original") or "", row.get("translated") or "")
        if drift["has_drift"]:
            drift_count += 1

        if rtype == "header" and not header_text:
            header_text = _row_display_text(row)

        if rtype == "kv":
            for p in pairs:
                k = p["key"]
                v = p["value"]
                all_pairs.append(p)
                if _is_list_key(k):
                    items = _split_list_values(v)
                    list_map.setdefault(k, [])
                    for it in items:
                        if it not in list_map[k]:
                            list_map[k].append(it)
                else:
                    stats_map[k] = v
        elif rtype == "section":
            sec_name = meta.get("section_name") or _row_display_text(row).strip("【】[]［］")
            if _is_list_key(sec_name):
                list_map.setdefault(sec_name, [])
        elif rtype == "continuation":
            target_k = meta.get("list_key") or ""
            item = _row_display_text(row)
            if target_k and item:
                list_map.setdefault(target_k, [])
                if item not in list_map[target_k]:
                    list_map[target_k].append(item)

        built_rows.append(
            {
                "id": row.get("id"),
                "pid": row.get("pid") or "",
                "original": row.get("original") or "",
                "translated": row.get("translated") or "",
                "row_type": rtype,
                "pairs": pairs,
                "list_key": meta.get("list_key"),
                "section_name": meta.get("section_name"),
                "drift": drift,
            }
        )

    entity_label, entity_key = extract_entity_key(header_text, all_pairs)
    kind = _infer_block_kind(header_text, all_pairs)

    if not header_text:
        if entity_label:
            header_text = entity_label
        elif kind == "appraisal":
            header_text = "감정 결과"
        elif kind == "profile":
            header_text = "프로필"
        else:
            header_text = "스테이터스"

    pids = [str(r.get("pid") or "") for r in raw_rows if r.get("pid")]
    start_pid = pids[0] if pids else ""
    end_pid = pids[-1] if pids else ""

    return {
        "block_index": block_index,
        "start_idx": start_idx,
        "end_idx": end_idx,
        "start_pid": start_pid,
        "end_pid": end_pid,
        "pids": pids,
        "framed": framed,
        "kind": kind,
        "title": header_text,
        "entity_label": entity_label,
        "entity_key": entity_key,
        "rows": built_rows,
        "drift_count": drift_count,
        "stats_map": stats_map,
        "list_map": list_map,
    }


def _collect_unframed_candidate(rows: List[Dict[str, Any]], start_idx: int) -> Tuple[int, List[Dict[str, Any]]]:
    n = len(rows)
    limit = min(n, start_idx + MAX_UNFRAMED_BLOCK_LEN)
    metas: List[Dict[str, Any]] = []
    kv_lines = 0
    seen_entity_name_kv = False
    active_list_key: Optional[str] = None
    cont_run = 0

    cur = start_idx
    while cur < limit:
        text = _row_display_text(rows[cur])
        if not text:
            break
        if is_border_line(text) or is_dialogue_line(text):
            break

        pairs = parse_key_value_line(text)
        if pairs:
            has_entity_name = any(_norm_key_for_lookup(p["key"]) in _ENTITY_NAME_KEYS for p in pairs)
            if has_entity_name and seen_entity_name_kv and kv_lines >= 1:
                break
            if has_entity_name:
                seen_entity_name_kv = True

            metas.append({"row_type": "kv", "pairs": pairs, "list_key": None, "section_name": None})
            kv_lines += 1
            last_key = pairs[-1]["key"]
            active_list_key = last_key if _is_list_key(last_key) else None
            cont_run = 0
            cur += 1
            continue

        if is_section_line(text):
            is_ent_hdr = bool(_ENTITY_HEADER_PREFIX_RE.match(text))
            if is_ent_hdr and (kv_lines >= 1 or (cur > start_idx and metas)):
                break
            sec_name = _ENTITY_HEADER_PREFIX_RE.sub("", text).strip().strip("【】[]［］")
            rtype = "header" if (cur == start_idx and (is_ent_hdr or is_header_line(text))) else "section"
            metas.append({"row_type": rtype, "pairs": [], "list_key": None, "section_name": sec_name})
            active_list_key = sec_name if _is_list_key(sec_name) else None
            cont_run = 0
            cur += 1
            continue

        if is_header_line(text):
            if kv_lines >= 1 or (metas and cur > start_idx):
                break
            metas.append({"row_type": "header", "pairs": [], "list_key": None, "section_name": None})
            active_list_key = None
            cont_run = 0
            cur += 1
            continue

        if active_list_key and cont_run < MAX_CONTINUATION_RUN and is_continuation_line(text, active_list_key):
            metas.append({"row_type": "continuation", "pairs": [], "list_key": active_list_key, "section_name": None})
            cont_run += 1
            cur += 1
            continue

        break

    return cur, metas


def _evaluate_candidate(metas: List[Dict[str, Any]], require_ratio: bool = False) -> bool:
    kv_lines = sum(1 for m in metas if m["row_type"] == "kv")
    total_pairs = sum(len(m.get("pairs") or []) for m in metas if m["row_type"] == "kv")
    known_keys = sum(
        1
        for m in metas
        if m["row_type"] == "kv"
        for p in (m.get("pairs") or [])
        if is_known_status_key(p["key"])
    )
    has_hdr_or_sec = any(m["row_type"] in ("header", "section") for m in metas)

    if require_ratio:
        non_border = [m for m in metas if m["row_type"] != "border"]
        if not non_border or kv_lines < 2 or known_keys < 1:
            return False
        structured = sum(1 for m in non_border if m["row_type"] in ("header", "section", "kv", "continuation"))
        return (structured / len(non_border)) >= 0.65

    if kv_lines >= 3 and known_keys >= 2:
        return True
    if kv_lines >= 2 and total_pairs >= 4 and known_keys >= 2:
        return True
    if has_hdr_or_sec and kv_lines >= 2 and known_keys >= 2:
        return True
    return False


def detect_status_blocks(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    회차 내 정렬된 문단 행 리스트에서 상태창·감정·프로필 블록 목록을 감지합니다.
    """
    n = len(rows)
    if n < 2:
        return []

    blocks: List[Dict[str, Any]] = []
    i = 0
    while i < n:
        text = _row_display_text(rows[i])
        if not text:
            i += 1
            continue

        # 1. 프레임형 (border ... border) 탐색
        if is_border_line(text):
            end_limit = min(n, i + MAX_FRAMED_BLOCK_LEN)
            j = i + 1
            aborted = False
            matched_end: Optional[int] = None
            while j < end_limit:
                inner_txt = _row_display_text(rows[j])
                if not inner_txt or is_dialogue_line(inner_txt):
                    aborted = True
                    break
                if is_border_line(inner_txt):
                    if j - i >= 3:
                        matched_end = j
                        break
                if len(inner_txt) > 150 and not parse_key_value_line(inner_txt):
                    aborted = True
                    break
                j += 1

            if not aborted and matched_end is not None:
                metas: List[Dict[str, Any]] = [{"row_type": "border", "pairs": [], "list_key": None, "section_name": None}]
                active_list_key: Optional[str] = None
                valid_inner = True
                for k in range(i + 1, matched_end):
                    kt = _row_display_text(rows[k])
                    if is_border_line(kt):
                        metas.append({"row_type": "border", "pairs": [], "list_key": None, "section_name": None})
                        active_list_key = None
                        continue
                    pairs = parse_key_value_line(kt)
                    if pairs:
                        metas.append({"row_type": "kv", "pairs": pairs, "list_key": None, "section_name": None})
                        last_k = pairs[-1]["key"]
                        active_list_key = last_k if _is_list_key(last_k) else None
                        continue
                    if is_header_line(kt) and k == i + 1:
                        metas.append({"row_type": "header", "pairs": [], "list_key": None, "section_name": None})
                        active_list_key = None
                        continue
                    if is_section_line(kt):
                        sec_name = _ENTITY_HEADER_PREFIX_RE.sub("", kt).strip().strip("【】[]［］")
                        metas.append({"row_type": "section", "pairs": [], "list_key": None, "section_name": sec_name})
                        active_list_key = sec_name if _is_list_key(sec_name) else None
                        continue
                    if is_header_line(kt):
                        metas.append({"row_type": "header", "pairs": [], "list_key": None, "section_name": None})
                        active_list_key = None
                        continue
                    if active_list_key and is_continuation_line(kt, active_list_key):
                        metas.append({"row_type": "continuation", "pairs": [], "list_key": active_list_key, "section_name": None})
                        continue
                    valid_inner = False
                    break

                if valid_inner and _evaluate_candidate(metas, require_ratio=True):
                    metas.append({"row_type": "border", "pairs": [], "list_key": None, "section_name": None})
                    blocks.append(
                        _finalize_block(
                            block_index=len(blocks),
                            start_idx=i,
                            end_idx=matched_end,
                            framed=True,
                            raw_rows=rows[i : matched_end + 1],
                            row_metas=metas,
                        )
                    )
                    i = matched_end + 1
                    continue

            i += 1
            continue

        # 2. 무프레임형 탐색 (헤더 또는 KV 시작)
        if is_header_line(text) or is_section_line(text) or parse_key_value_line(text):
            end_cur, metas = _collect_unframed_candidate(rows, i)
            if end_cur > i and _evaluate_candidate(metas, require_ratio=False):
                blocks.append(
                    _finalize_block(
                        block_index=len(blocks),
                        start_idx=i,
                        end_idx=end_cur - 1,
                        framed=False,
                        raw_rows=rows[i:end_cur],
                        row_metas=metas,
                    )
                )
                i = end_cur
                continue

        i += 1

    return blocks


# ---------------------------------------------------------------------------
# 회차 간 스탯 Diff 계산
# ---------------------------------------------------------------------------

def _parse_numeric_value(val: str) -> Optional[float]:
    v = normalize_nfkc(val or "").strip()
    v = _THOUSANDS_COMMA_RE.sub("", v)
    if re.fullmatch(r"-?\d+(?:\.\d+)?", v):
        try:
            return float(v)
        except ValueError:
            return None
    return None


def _parse_ratio_value(val: str) -> Optional[Tuple[float, float]]:
    v = normalize_nfkc(val or "").strip()
    v = _THOUSANDS_COMMA_RE.sub("", v)
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*/\s*(-?\d+(?:\.\d+)?)", v)
    if not m:
        return None
    try:
        return float(m.group(1)), float(m.group(2))
    except ValueError:
        return None


def _parse_rank_value(val: str) -> Optional[Tuple[str, int]]:
    norm = normalize_nfkc(val or "").strip().upper()
    if norm in _RANK_ORDER:
        return norm, _RANK_ORDER[norm]
    return None


def compute_status_diff(
    prev_block: Optional[Dict[str, Any]],
    curr_block: Dict[str, Any],
    prev_chapter_title: str = "",
    prev_chapter_index: Optional[int] = None,
) -> Dict[str, Any]:
    """동일 개체의 직전 상태창 블록과 현재 블록 간 수치·랭크·스킬 증감을 계산합니다."""
    if not prev_block:
        return {
            "has_previous": False,
            "has_changes": False,
            "prev_chapter_title": "",
            "prev_chapter_index": None,
            "entries": [],
            "added_skills": [],
            "removed_skills": [],
            "added_items": [],
            "removed_items": [],
        }

    prev_stats: Dict[str, str] = prev_block.get("stats_map") or {}
    curr_stats: Dict[str, str] = curr_block.get("stats_map") or {}
    prev_lists: Dict[str, List[str]] = prev_block.get("list_map") or {}
    curr_lists: Dict[str, List[str]] = curr_block.get("list_map") or {}

    # 키 순서 보존 합집합 (현재 블록 키 우선)
    seen_keys: Set[str] = set()
    ordered_keys: List[str] = []
    for k in list(curr_stats.keys()) + list(prev_stats.keys()):
        if k not in seen_keys:
            seen_keys.add(k)
            ordered_keys.append(k)

    entries: List[Dict[str, Any]] = []
    for key in ordered_keys:
        if _norm_key_for_lookup(key) in _ENTITY_NAME_KEYS:
            continue
        p_val = (prev_stats.get(key) or "").strip()
        c_val = (curr_stats.get(key) or "").strip()
        if not p_val and not c_val:
            continue
        if normalize_nfkc(p_val) == normalize_nfkc(c_val):
            continue

        if not p_val and c_val:
            entries.append({"key": key, "kind": "added", "prev": "", "curr": c_val, "direction": "up"})
            continue
        if p_val and not c_val:
            continue

        p_num = _parse_numeric_value(p_val)
        c_num = _parse_numeric_value(c_val)
        if p_num is not None and c_num is not None:
            diff_val = c_num - p_num
            if abs(diff_val) > 1e-9:
                clean_delta: Any = int(round(diff_val)) if abs(diff_val - round(diff_val)) < 1e-9 else round(diff_val, 2)
                entries.append(
                    {
                        "key": key,
                        "kind": "numeric",
                        "prev": p_val,
                        "curr": c_val,
                        "delta": clean_delta,
                        "direction": "up" if diff_val > 0 else "down",
                    }
                )
            continue

        p_ratio = _parse_ratio_value(p_val)
        c_ratio = _parse_ratio_value(c_val)
        if p_ratio is not None and c_ratio is not None:
            diff_max = c_ratio[1] - p_ratio[1]
            diff_cur = c_ratio[0] - p_ratio[0]
            ref_diff = diff_max if abs(diff_max) > 1e-9 else diff_cur
            if abs(ref_diff) > 1e-9:
                clean_delta = int(round(ref_diff)) if abs(ref_diff - round(ref_diff)) < 1e-9 else round(ref_diff, 2)
                entries.append(
                    {
                        "key": key,
                        "kind": "numeric",
                        "prev": p_val,
                        "curr": c_val,
                        "delta": clean_delta,
                        "direction": "up" if ref_diff > 0 else "down",
                    }
                )
            continue

        p_rank = _parse_rank_value(p_val)
        c_rank = _parse_rank_value(c_val)
        if p_rank is not None and c_rank is not None:
            if c_rank[1] != p_rank[1]:
                entries.append(
                    {
                        "key": key,
                        "kind": "rank",
                        "prev": p_val,
                        "curr": c_val,
                        "direction": "up" if c_rank[1] > p_rank[1] else "down",
                    }
                )
            continue

        entries.append({"key": key, "kind": "text", "prev": p_val, "curr": c_val, "direction": "changed"})

    added_skills: List[str] = []
    removed_skills: List[str] = []
    added_items: List[Dict[str, str]] = []
    removed_items: List[Dict[str, str]] = []

    list_keys = list(dict.fromkeys(list(curr_lists.keys()) + list(prev_lists.keys())))
    for lk in list_keys:
        p_items = prev_lists.get(lk) or []
        c_items = curr_lists.get(lk) or []
        p_norm = {normalize_nfkc(x).strip() for x in p_items}
        c_norm = {normalize_nfkc(x).strip() for x in c_items}
        is_skill_cat = "스킬" in lk or "skill" in lk.lower() or "마법" in lk or "특성" in lk or "어빌리티" in lk or "아츠" in lk or "기프트" in lk

        for item in c_items:
            if normalize_nfkc(item).strip() not in p_norm:
                added_items.append({"category": lk, "item": item})
                if is_skill_cat and item not in added_skills:
                    added_skills.append(item)

        for item in p_items:
            if normalize_nfkc(item).strip() not in c_norm:
                removed_items.append({"category": lk, "item": item})
                if is_skill_cat and item not in removed_skills:
                    removed_skills.append(item)

    has_changes = bool(entries or added_items or removed_items)
    return {
        "has_previous": True,
        "has_changes": has_changes,
        "prev_chapter_title": prev_chapter_title,
        "prev_chapter_index": prev_chapter_index,
        "entries": entries,
        "added_skills": added_skills,
        "removed_skills": removed_skills,
        "added_items": added_items,
        "removed_items": removed_items,
    }


# ---------------------------------------------------------------------------
# 스포일러-제로 회차 스냅샷 & Diff 조회 서비스
# ---------------------------------------------------------------------------

def _norm_ep_url(url: Optional[str]) -> str:
    return (url or "").split("#")[0].strip().rstrip("/")


def _row_pid_sort_key(row: Dict[str, Any]) -> Tuple[int, int, int, int]:
    pid = (row.get("pid") or "").strip()
    m = _PID_DIGITS_RE.match(pid)
    if m:
        return (0, int(m.group(1)), int(row.get("timestamp") or 0), int(row.get("id") or 0))
    return (1, 999999, int(row.get("timestamp") or 0), int(row.get("id") or 0))


def _group_and_sort_chapters(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """books.py get_book_chapters 와 동일한 정렬 순서로 회차를 묶고 문단 PID 순 정렬합니다."""
    groups: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        raw_url = (r.get("url") or "").strip()
        raw_title = (r.get("title") or "").strip()
        if not raw_url and not raw_title:
            continue
        key = raw_url or raw_title
        grp = groups.get(key)
        ts = int(r.get("timestamp") or 0)
        rid = int(r.get("id") or 0)
        toc_ord = r.get("toc_sort_order")
        norm_toc = toc_ord if toc_ord is not None else 999999
        if grp is None:
            groups[key] = {
                "url": raw_url,
                "norm_url": _norm_ep_url(raw_url),
                "title": raw_title or raw_url,
                "best_title_ts": ts if raw_title else -1,
                "sort_order": norm_toc,
                "min_id": rid,
                "rows": [r],
            }
        else:
            grp["rows"].append(r)
            if norm_toc < grp["sort_order"]:
                grp["sort_order"] = norm_toc
            if rid < grp["min_id"]:
                grp["min_id"] = rid
            if raw_title and ts >= grp["best_title_ts"]:
                grp["title"] = raw_title
                grp["best_title_ts"] = ts

    def _chapter_sort_key(grp: Dict[str, Any]) -> Tuple[Any, ...]:
        so = grp["sort_order"]
        has_valid_toc = so is not None and so < 999999
        return (
            not has_valid_toc,
            so if has_valid_toc else 0,
            grp["min_id"],
            natural_sort_key(grp["url"] or ""),
            natural_sort_key(grp["title"] or ""),
        )

    ordered = sorted(groups.values(), key=_chapter_sort_key)
    for grp in ordered:
        grp["rows"].sort(key=_row_pid_sort_key)
    return ordered


def get_book_status_snapshots(
    folder_name: str,
    up_to_url: Optional[str] = None,
    up_to_title: Optional[str] = None,
    chapter_only: bool = True,
) -> Dict[str, Any]:
    """
    작품 내 상태창 스냅샷과 동일 개체 직전 스냅샷 대비 Diff를 반환합니다.
    - up_to_url / up_to_title 이 주어지면 해당 회차 이하(<= target_idx)만 스캔하여 미래 스포일러를 원천 차단합니다.
    """
    conn = get_sqlite_conn(as_dict=True)
    try:
        cur = conn.cursor()
        where_clause = "folderName IS NULL" if folder_name == "미분류" else "folderName = ?"
        params = () if folder_name == "미분류" else (folder_name,)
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

    chapters = _group_and_sort_chapters(rows)
    if not chapters:
        return {
            "book_name": folder_name,
            "target_chapter_title": up_to_title or "",
            "target_chapter_index": None,
            "blocks": [],
            "total_snapshots": 0,
        }

    # 스포일러-제로 하드 컷오프 인덱스 결정
    target_idx: Optional[int] = None
    norm_target_url = _norm_ep_url(up_to_url)
    clean_target_title = (up_to_title or "").strip()

    if norm_target_url:
        for idx, ch in enumerate(chapters):
            if ch["norm_url"] and ch["norm_url"] == norm_target_url:
                target_idx = idx
                break
    if target_idx is None and clean_target_title:
        for idx, ch in enumerate(chapters):
            if (ch["title"] or "").strip() == clean_target_title:
                target_idx = idx
                break

    if (norm_target_url or clean_target_title) and target_idx is None:
        return {
            "book_name": folder_name,
            "target_chapter_title": clean_target_title,
            "target_chapter_index": None,
            "blocks": [],
            "total_snapshots": 0,
        }

    if target_idx is None:
        target_idx = len(chapters) - 1

    # 이후 회차는 즉시 절단해 접근 자체를 차단
    allowed_chapters = chapters[: target_idx + 1]

    if chapter_only:
        target_ch = allowed_chapters[target_idx]
        target_blocks = detect_status_blocks(target_ch["rows"])
        if not target_blocks:
            return {
                "book_name": folder_name,
                "target_chapter_title": target_ch["title"],
                "target_chapter_index": target_idx,
                "blocks": [],
                "total_snapshots": 0,
            }

        # 같은 화 내부의 선행 블록 매칭 + 과거 회차 역순 탐색(필요 키 모두 찾으면 조기 중단)
        needed_keys = {b["entity_key"] for b in target_blocks if b.get("entity_key")}
        prior_by_key: Dict[str, Tuple[Dict[str, Any], str, int]] = {}
        if needed_keys:
            remaining_keys = set(needed_keys)
            for back_idx in range(target_idx - 1, -1, -1):
                if not remaining_keys:
                    break
                ch = allowed_chapters[back_idx]
                prev_blocks = detect_status_blocks(ch["rows"])
                # 같은 회차에 여러 번 등장했을 수 있으므로 뒤쪽 블록(최신)부터 확인
                for pb in reversed(prev_blocks):
                    ek = pb.get("entity_key") or ""
                    if ek in remaining_keys:
                        prior_by_key[ek] = (pb, ch["title"], back_idx)
                        remaining_keys.remove(ek)

        same_chapter_latest: Dict[str, Dict[str, Any]] = {}
        result_blocks: List[Dict[str, Any]] = []
        for blk in target_blocks:
            ek = blk.get("entity_key") or ""
            prev_blk: Optional[Dict[str, Any]] = None
            prev_title = ""
            prev_idx: Optional[int] = None
            if ek:
                if ek in same_chapter_latest:
                    prev_blk = same_chapter_latest[ek]
                    prev_title = f"{target_ch['title']} (동일 회차 이전)"
                    prev_idx = target_idx
                elif ek in prior_by_key:
                    prev_blk, prev_title, prev_idx = prior_by_key[ek]
                same_chapter_latest[ek] = blk

            diff = compute_status_diff(prev_blk, blk, prev_chapter_title=prev_title, prev_chapter_index=prev_idx)
            result_blocks.append(
                {
                    "chapter_index": target_idx,
                    "chapter_title": target_ch["title"],
                    "chapter_url": target_ch["url"],
                    "block_index": blk["block_index"],
                    "start_pid": blk["start_pid"],
                    "end_pid": blk["end_pid"],
                    "framed": blk["framed"],
                    "kind": blk["kind"],
                    "title": blk["title"],
                    "entity_label": blk["entity_label"],
                    "entity_key": ek,
                    "drift_count": blk["drift_count"],
                    "stats_map": blk["stats_map"],
                    "list_map": blk["list_map"],
                    "diff": diff,
                }
            )

        return {
            "book_name": folder_name,
            "target_chapter_title": target_ch["title"],
            "target_chapter_index": target_idx,
            "blocks": result_blocks,
            "total_snapshots": len(result_blocks),
        }

    # chapter_only=False: 0..target_idx 전체 스냅샷 타임라인 구축
    latest_by_key: Dict[str, Tuple[Dict[str, Any], str, int]] = {}
    all_snapshots: List[Dict[str, Any]] = []
    for ch_idx, ch in enumerate(allowed_chapters):
        ch_blocks = detect_status_blocks(ch["rows"])
        for blk in ch_blocks:
            ek = blk.get("entity_key") or ""
            prev_blk = None
            prev_title = ""
            prev_idx = None
            if ek and ek in latest_by_key:
                prev_blk, prev_title, prev_idx = latest_by_key[ek]
            diff = compute_status_diff(prev_blk, blk, prev_chapter_title=prev_title, prev_chapter_index=prev_idx)
            if ek:
                latest_by_key[ek] = (blk, ch["title"], ch_idx)
            all_snapshots.append(
                {
                    "chapter_index": ch_idx,
                    "chapter_title": ch["title"],
                    "chapter_url": ch["url"],
                    "block_index": blk["block_index"],
                    "start_pid": blk["start_pid"],
                    "end_pid": blk["end_pid"],
                    "framed": blk["framed"],
                    "kind": blk["kind"],
                    "title": blk["title"],
                    "entity_label": blk["entity_label"],
                    "entity_key": ek,
                    "drift_count": blk["drift_count"],
                    "stats_map": blk["stats_map"],
                    "list_map": blk["list_map"],
                    "diff": diff,
                }
            )

    return {
        "book_name": folder_name,
        "target_chapter_title": allowed_chapters[target_idx]["title"],
        "target_chapter_index": target_idx,
        "blocks": all_snapshots,
        "total_snapshots": len(all_snapshots),
    }
