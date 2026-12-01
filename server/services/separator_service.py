"""
소설별 머리말·후기 구분선 판별 및 DB 전 회차 소급 제외 / Undo / 확장 실시간 동기화 서비스.

크롬 확장(extension/src/core/separators.ts)과 동일한 경계 판별 알고리즘을 백엔드에서 수행하여
구분선 규칙 저장/적용 직후 원문 페이지를 방문·새로고침하지 않아도 이미 번역된 전 회차 DB에서
머리말·구분선·후기 문단을 자동으로 제외(휴지통 보관 + ExcludedSentence 등록)합니다.
"""

import logging
import re
import time
import uuid
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from server.backup_utils import record_legitimate_deletion
from server.models import (
    ExcludedSentence,
    ManualTranslationNovel,
    NovelSeparatorSetting,
    Translation,
    TranslationTrash,
)

logger = logging.getLogger(__name__)

# 구분선 공지/후기 유동 판정 임계치 SSOT
SYMBOL_SEP_NOTICE_THRESHOLD: float = 0.65
TEXT_SEP_KEEP_THRESHOLD: float = 0.15

# 기본 공통 구분선: 명백한 후기 및 공지 키워드 (routers/separators.py SSOT)
DEFAULT_GLOBAL_SEPARATORS: List[str] = [
    "＜あとがき＞",
    "&lt;あとがき&gt;",
    "【あとがき】",
    "あとがき",
    "＜解説＞",
    "【大事なお知らせ】",
    "【宣伝】",
    "お読み頂きありがとうございます！",
]

PRESET_SEPARATORS: List[str] = [
    "◎◎◎",
    "----------",
    "++",
    "　☆☆☆☆☆",
    "――――",
    "***",
]

_NATURAL_PID_RE = re.compile(r"^([pPlL]?)(\d+)$")
_SYNTHETIC_PID_RE = re.compile(r"^(la|lp)\d+$", re.IGNORECASE)
_EM_DASH_LINE_RE = re.compile(r"^[\s—]+$")
_PIPE_RUBY_STRIP_RE = re.compile(r"[|｜]([^|｜《》\r\n]+)《[^《》\r\n]+》")
# 가타카나 장음(ー, U+30FC)과 가운뎃점(・, U+30FB)은 기호 구분선(ーーー, ・・・)으로 쓰이므로 단어 문자에서 제외한다.
_SEPARATOR_WORD_CHAR_RE = re.compile(
    r"[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf\uac00-\ud7a3A-Za-z0-9\uff10-\uff19\uff21-\uff3a\uff41-\uff5a]"
)


def is_symbol_only_separator(sep: str) -> bool:
    """구분선 문자열이 문자/숫자 없이 순수 기호·공백만으로 이루어졌는지 판별합니다."""
    if not sep or sep in ("— (em-dash)", "^[\\s—]+$"):
        return True
    return not bool(_SEPARATOR_WORD_CHAR_RE.search(sep))


def decide_separator_action(is_symbol_only: bool, notice_prob: float) -> str:
    """
    Decisions API 공지/후기 확률(`noul`)과 구분선 성격을 결합해 제외(`exclude`) vs 본문 보존(`keep`)을 결정합니다.
    - 순수 기호 구분선: 장면 전환 오제외를 막기 위해 확신 있는 경우(>= 0.65)만 제외합니다.
    - 텍스트/키워드 구분선: 명백한 후기 키워드 신뢰를 유지하되, 대사 내 우연 일치(<= 0.15)만 예외적으로 보존합니다.
    """
    if is_symbol_only:
        return "exclude" if notice_prob >= SYMBOL_SEP_NOTICE_THRESHOLD else "keep"
    return "keep" if notice_prob <= TEXT_SEP_KEEP_THRESHOLD else "exclude"


def _select_bottom_separator_hit(
    candidates: List[Tuple[int, Translation, str]],
) -> Tuple[int, Translation, str]:
    """하단 후기 시작 경계로 가장 적합한 구분선 히트를 선택합니다."""
    if len(candidates) == 1:
        return candidates[0]

    first_text_idx = next(
        (i for i, h in enumerate(candidates) if not is_symbol_only_separator(h[2])),
        -1,
    )
    if first_text_idx != -1:
        chosen_idx = first_text_idx
        while (
            chosen_idx > 0
            and is_symbol_only_separator(candidates[chosen_idx - 1][2])
            and candidates[chosen_idx][0] - candidates[chosen_idx - 1][0] <= 2
        ):
            chosen_idx -= 1
        return candidates[chosen_idx]

    chosen_idx = len(candidates) - 1
    while chosen_idx > 0 and candidates[chosen_idx][0] - candidates[chosen_idx - 1][0] == 1:
        chosen_idx -= 1
    return candidates[chosen_idx]


def _pid_sort_key(row: Translation) -> Tuple[int, int, int]:
    """문단 PID(L1..Ln / p1..pn / 숫자)를 문서 내 실제 출현 순으로 정렬하기 위한 키."""
    pid = (row.pid or "").strip()
    m = _NATURAL_PID_RE.match(pid)
    if m:
        return (0, int(m.group(2)), int(row.id or 0))
    return (1, 0, int(row.id or 0))


def check_separator_match(text: str, separators: List[str]) -> Optional[str]:
    """확장 checkSeparatorMatch()와 동일한 규칙으로 단락과 구분선 일치를 판별합니다."""
    if not text or not separators:
        return None
    stripped_pipe: Optional[str] = None
    for sep in separators:
        if not sep:
            continue
        if sep in ("— (em-dash)", "^[\\s—]+$"):
            if _EM_DASH_LINE_RE.match(text):
                return sep
        elif sep in text:
            return sep
        elif "｜" in text or "|" in text:
            if stripped_pipe is None:
                stripped_pipe = _PIPE_RUBY_STRIP_RE.sub(r"\1", text)
            if sep in stripped_pipe:
                return sep
    return None


def compute_effective_separators(
    custom_separators: List[str],
    use_defaults: bool = True,
) -> List[str]:
    effective: List[str] = list(DEFAULT_GLOBAL_SEPARATORS) if use_defaults else []
    for s in custom_separators:
        clean = (s or "").strip()
        if clean and clean not in effective:
            effective.append(clean)
    return effective


def get_effective_separators_for_novel(db: Session, novel_title: str) -> List[str]:
    import json

    clean_title = (novel_title or "").strip()
    if not clean_title:
        return list(DEFAULT_GLOBAL_SEPARATORS)
    row = (
        db.query(NovelSeparatorSetting)
        .filter(NovelSeparatorSetting.novel_title == clean_title)
        .first()
    )
    if not row:
        return list(DEFAULT_GLOBAL_SEPARATORS)
    try:
        custom = json.loads(row.separators or "[]")
        if not isinstance(custom, list):
            custom = []
    except Exception:
        custom = []
    return compute_effective_separators([str(x) for x in custom], bool(row.use_defaults))


def analyze_separator_sections_detail(
    rows: List[Translation],
    separators: List[str],
) -> Dict[str, Any]:
    """
    한 회차의 Translation 목록을 PID 문서 순으로 정렬한 뒤 상단/하단 경계 히트와
    머리말·후기 제외 인덱스 집합을 함께 반환합니다.
    """
    empty_res: Dict[str, Any] = {
        "valid_rows": [],
        "top_hit": None,
        "bottom_hit": None,
        "preface_indices": set(),
        "afterword_indices": set(),
        "target_indices": set(),
    }
    if not rows or not separators:
        return empty_res

    valid_rows = [
        r
        for r in rows
        if (r.original or "").strip()
        and not _SYNTHETIC_PID_RE.match((r.pid or "").strip())
    ]
    if not valid_rows:
        return empty_res

    valid_rows.sort(key=_pid_sort_key)
    n_total = len(valid_rows)
    hits: List[Tuple[int, Translation, str]] = []
    for idx, row in enumerate(valid_rows):
        matched = check_separator_match((row.original or "").strip(), separators)
        if matched:
            hits.append((idx, row, matched))

    if not hits:
        empty_res["valid_rows"] = valid_rows
        return empty_res

    first_idx, _, _ = hits[0]
    max_preface_count = max(5, min(15, int(n_total * 0.20)))

    def _is_top_pos(idx: int) -> bool:
        remaining_after = n_total - 1 - idx
        return idx <= max_preface_count and remaining_after >= 5 and remaining_after > idx

    top_hit: Optional[Tuple[int, Translation, str]] = None
    bottom_hit: Optional[Tuple[int, Translation, str]] = None
    preface_indices: Set[int] = set()
    afterword_indices: Set[int] = set()

    if _is_top_pos(first_idx):
        top_hit_idx = 0
        while top_hit_idx + 1 < len(hits):
            next_hit = hits[top_hit_idx + 1]
            if (
                next_hit[0] == hits[top_hit_idx][0] + 1
                and _is_top_pos(next_hit[0])
                and is_symbol_only_separator(next_hit[2])
            ):
                top_hit_idx += 1
            else:
                break

        top_hit = hits[top_hit_idx]
        top_idx = top_hit[0]
        for i in range(0, top_idx + 1):
            preface_indices.add(i)

        remaining_hits = hits[top_hit_idx + 1 :]
        if remaining_hits:
            candidate_bottom = _select_bottom_separator_hit(remaining_hits)
            last_idx = candidate_bottom[0]
            if last_idx > top_idx:
                bottom_hit = candidate_bottom
                for j in range(last_idx, n_total):
                    afterword_indices.add(j)
    else:
        bottom_hit = _select_bottom_separator_hit(hits)
        last_idx = bottom_hit[0]
        afterword_indices.add(last_idx)
        if last_idx > 0:
            for j in range(last_idx + 1, n_total):
                afterword_indices.add(j)

    return {
        "valid_rows": valid_rows,
        "top_hit": top_hit,
        "bottom_hit": bottom_hit,
        "preface_indices": preface_indices,
        "afterword_indices": afterword_indices,
        "target_indices": preface_indices | afterword_indices,
    }


def analyze_separator_sections_rows(
    rows: List[Translation],
    separators: List[str],
) -> List[Translation]:
    """
    한 회차의 Translation 목록을 PID 문서 순으로 정렬한 뒤
    extension analyzeSeparatorSections()와 1:1 동일한 상단 머리말/하단 후기 경계 규칙으로
    제외 대상 Translation 행 목록을 반환합니다.
    """
    detail = analyze_separator_sections_detail(rows, separators)
    valid_rows = detail["valid_rows"]
    return [valid_rows[i] for i in sorted(detail["target_indices"])]


def verify_retroactive_boundaries_with_decisions(
    db: Session,
    novel_title: str,
    episode_details: Dict[str, Dict[str, Any]],
) -> Dict[Tuple[str, str], str]:
    """
    소급 제외 대상 회차의 상단/하단 구분선 앞·뒤 문맥을 Gemini Decisions API로 배치 검증하여
    각 경계별 액션(`"keep"` 또는 `"exclude"`)을 반환합니다. 오류/한도 도달 시 `{}`(fail-open).
    """
    clean_title = (novel_title or "").strip()
    if not clean_title or not episode_details:
        return {}

    from server.quota import get_decision_quota_summary
    from server.services.decision_client import call_decisions_api
    from server.settings import settings

    if not getattr(settings, "gemini_api_key", None):
        return {}

    censored_hit = (
        db.query(ManualTranslationNovel.id)
        .filter(ManualTranslationNovel.folderName == clean_title)
        .first()
    )
    if censored_hit:
        return {}

    q_summary = get_decision_quota_summary()
    if int(q_summary.get("remaining_rpd") or 0) <= 0:
        return {}
    if int(q_summary.get("tpm_current") or q_summary.get("tpm_60s") or 0) >= 45000:
        return {}

    boundaries: List[Tuple[str, str, int, Translation, str, List[Translation]]] = []
    for ep_url, detail in episode_details.items():
        valid_rows: List[Translation] = detail.get("valid_rows") or []
        n_total = len(valid_rows)
        if n_total == 0:
            continue

        top_hit = detail.get("top_hit")
        if top_hit and top_hit[0] > 0:
            pref_indices: Set[int] = detail.get("preface_indices") or set()
            if any((valid_rows[i].translated or "").strip() for i in pref_indices):
                boundaries.append((ep_url, "top", top_hit[0], top_hit[1], top_hit[2], valid_rows))

        bottom_hit = detail.get("bottom_hit")
        if bottom_hit and bottom_hit[0] < n_total - 1:
            aft_indices: Set[int] = detail.get("afterword_indices") or set()
            if any((valid_rows[i].translated or "").strip() for i in aft_indices):
                boundaries.append((ep_url, "bottom", bottom_hit[0], bottom_hit[1], bottom_hit[2], valid_rows))

    if not boundaries:
        return {}

    verdicts: Dict[Tuple[str, str], str] = {}
    batch_size = 10
    max_batches = 8

    for batch_idx in range(min(max_batches, (len(boundaries) + batch_size - 1) // batch_size)):
        batch = boundaries[batch_idx * batch_size : (batch_idx + 1) * batch_size]
        context_lines: List[str] = [
            f"소설 '{clean_title[:60]}'의 회차 구분선 앞·뒤가 작가 머리말/후기/공지인지 소설 본편(장면 전환)인지 판별하세요."
        ]
        questions: Dict[str, Dict[str, Any]] = {}
        q_meta: Dict[str, Tuple[str, str, str]] = {}

        for idx_in_batch, (ep_url, side, b_idx, b_row, b_sep, v_rows) in enumerate(batch, start=1):
            n_rows = len(v_rows)
            ep_tag = (ep_url.rstrip("/").split("/")[-1] or ep_url)[:24]
            b_pid = (b_row.pid or f"idx{b_idx}").strip()

            if side == "top":
                ctx_indices = list(range(0, min(n_rows, b_idx + 4)))
            else:
                ctx_indices = list(range(max(0, b_idx - 2), min(n_rows, b_idx + 7)))
                for tail_i in range(max(0, n_rows - 2), n_rows):
                    if tail_i not in ctx_indices:
                        ctx_indices.append(tail_i)

            context_lines.append(f"\n=== 항목 #{idx_in_batch} ({ep_tag}, {side}, 구분선={b_pid}: '{b_sep[:25]}') ===")
            for r_idx in ctx_indices:
                r = v_rows[r_idx]
                r_pid = (r.pid or f"#{r_idx + 1}").strip()
                marker = " <-- [구분선]" if r_idx == b_idx else ""
                orig_s = (r.original or "").strip()[:120]
                context_lines.append(f"[{r_pid} #{r_idx + 1}]{marker} {orig_s}")

            qk = f"v_{idx_in_batch}"
            q_meta[qk] = (ep_url, side, b_sep)
            if side == "top":
                instr = (
                    f"항목 #{idx_in_batch} [{ep_tag}] 구분선 [{b_pid}] 이전 상단 구간이 소설 본편 서사/대화가 아니라 "
                    f"작가 머리말·인사말·공지·요약·홍보입니까? (소설 본편이 시작되고 단순 장면 전환이면 아니요)"
                )
            else:
                instr = (
                    f"항목 #{idx_in_batch} [{ep_tag}] 구분선 [{b_pid}] 이후 하단 구간이 소설 본편 서사/대화가 아니라 "
                    f"작가 후기·감사인사·홍보·공지·활동보고입니까? (소설 본편이 이어지는 단순 장면 전환이면 아니요)"
                )
            questions[qk] = {"type": "noul", "instructions": instr}

        try:
            res = call_decisions_api(
                "\n".join(context_lines),
                questions,
                module_key="separator_verify",
                target_label=f"소급 구분선 검증: {clean_title[:30]} ({len(batch)}건)",
                items_processed=len(batch),
                hits_counter=lambda ans: sum(
                    1
                    for k in ans
                    if float((ans.get(k) or {}).get("noul") or 0.0) >= SYMBOL_SEP_NOTICE_THRESHOLD
                ),
                timeout=15,
                max_retries=0,
            )
        except Exception as exc:
            logger.warning(f"[SeparatorVerify] '{clean_title}' 배치 검증 실패(정적 규칙 폴백): {exc}")
            continue

        answers = res.get("answers") or {}
        for qk, (ep_url, side, b_sep) in q_meta.items():
            if qk not in answers:
                continue
            prob = float((answers.get(qk) or {}).get("noul") or 0.0)
            action = decide_separator_action(is_symbol_only_separator(b_sep), prob)
            verdicts[(ep_url, side)] = action

    return verdicts


def apply_separators_retroactively(
    db: Session,
    novel_title: str,
    effective_separators: Optional[List[str]] = None,
    *,
    reason_tag: str = "separator_auto",
    batch_id: Optional[str] = None,
    verify_with_decisions: bool = True,
) -> Dict[str, Any]:
    """
    소설의 기존 번역본(`translations`) 전 회차를 스캔해 구분선·머리말·후기를
    `excluded_sentences` 및 `translations_trash`로 안전 이전하고 본문에서 제외합니다.
    """
    clean_title = (novel_title or "").strip()
    if not clean_title:
        return {"episodes_scanned": 0, "episodes_affected": 0, "excluded_count": 0, "batch_id": None}

    seps = (
        effective_separators
        if effective_separators is not None
        else get_effective_separators_for_novel(db, clean_title)
    )
    if not seps:
        return {"episodes_scanned": 0, "episodes_affected": 0, "excluded_count": 0, "batch_id": None}

    all_rows = (
        db.query(Translation)
        .filter(Translation.folderName == clean_title, Translation.url.isnot(None))
        .all()
    )
    if not all_rows:
        return {"episodes_scanned": 0, "episodes_affected": 0, "excluded_count": 0, "batch_id": None}

    by_url: Dict[str, List[Translation]] = {}
    for row in all_rows:
        u = (row.url or "").split("#")[0].strip()
        if not u:
            continue
        by_url.setdefault(u, []).append(row)

    candidate_details: Dict[str, Dict[str, Any]] = {}
    for ep_url, ep_rows in by_url.items():
        detail = analyze_separator_sections_detail(ep_rows, seps)
        target_indices: Set[int] = detail["target_indices"]
        if not target_indices:
            continue
        valid_rows: List[Translation] = detail["valid_rows"]
        if any((valid_rows[i].translated or "").strip() for i in target_indices):
            candidate_details[ep_url] = detail

    verdicts: Dict[Tuple[str, str], str] = {}
    if verify_with_decisions and candidate_details:
        verdicts = verify_retroactive_boundaries_with_decisions(db, clean_title, candidate_details)

    to_exclude: List[Translation] = []
    affected_urls: Set[str] = set()
    for ep_url, detail in candidate_details.items():
        valid_rows = detail["valid_rows"]
        preface_indices: Set[int] = detail["preface_indices"]
        afterword_indices: Set[int] = detail["afterword_indices"]
        final_indices: Set[int] = set(detail["target_indices"])

        if verdicts.get((ep_url, "top")) == "keep":
            final_indices -= (preface_indices - afterword_indices)
        if verdicts.get((ep_url, "bottom")) == "keep":
            final_indices -= (afterword_indices - preface_indices)

        # 실제 번역문이 저장된 행만 휴지통 이전 (원문수집기 미번역 원문 행은 보존)
        translated_matches = [
            valid_rows[i]
            for i in sorted(final_indices)
            if (valid_rows[i].translated or "").strip()
        ]
        if translated_matches:
            to_exclude.extend(translated_matches)
            affected_urls.add(ep_url)

    if not to_exclude:
        return {
            "episodes_scanned": len(by_url),
            "episodes_affected": 0,
            "excluded_count": 0,
            "batch_id": None,
        }

    now_ts = int(time.time())
    resolved_batch_id = batch_id or f"sep_auto_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

    existing_excl = (
        db.query(ExcludedSentence.url, ExcludedSentence.original)
        .filter(ExcludedSentence.url.in_(list(affected_urls)))
        .all()
    )
    seen_excl: Set[Tuple[str, str]] = {(u, o) for u, o in existing_excl}

    for row in to_exclude:
        norm_url = (row.url or "").strip()
        orig_text = row.original or ""
        if norm_url and orig_text and (norm_url, orig_text) not in seen_excl:
            db.add(ExcludedSentence(url=norm_url, original=orig_text))
            seen_excl.add((norm_url, orig_text))

        db.add(
            TranslationTrash(
                original_translation_id=row.id,
                url=row.url,
                pid=row.pid,
                original=row.original,
                translated=row.translated,
                timestamp=row.timestamp,
                folderName=row.folderName,
                title=row.title,
                toc_sort_order=row.toc_sort_order,
                reason_category="excluded",
                deleted_at=now_ts,
                cleanup_batch_id=resolved_batch_id,
            )
        )
        db.delete(row)

    deleted_url_pairs = {(row.url, row.folderName) for row in to_exclude if row.url}
    db.flush()
    from server.services.sync_mutation_helper import notify_chapter_paragraphs_deleted
    notify_chapter_paragraphs_deleted(db, deleted_url_pairs, now_ts=now_ts)
    record_legitimate_deletion(len(to_exclude), reason=reason_tag)
    logger.info(
        f"[SeparatorRetro] '{clean_title}' 기존 번역 {len(affected_urls)}화 / {len(to_exclude)}문단 자동 제외 완료 (batch={resolved_batch_id})"
    )
    return {
        "episodes_scanned": len(by_url),
        "episodes_affected": len(affected_urls),
        "excluded_count": len(to_exclude),
        "batch_id": resolved_batch_id,
    }


def undo_separator_retroactive_batch(db: Session, batch_id: Optional[str]) -> int:
    """`apply_separators_retroactively`가 제외 처리한 배치(`cleanup_batch_id`)를 100% 원복합니다."""
    if not batch_id:
        return 0
    trash_rows = (
        db.query(TranslationTrash)
        .filter(TranslationTrash.cleanup_batch_id == batch_id)
        .order_by(TranslationTrash.id.asc())
        .all()
    )
    if not trash_rows:
        return 0

    now_ts = int(time.time())
    urls_to_clean: Set[str] = set()
    originals_by_url: Dict[str, Set[str]] = {}
    for tr in trash_rows:
        if tr.url:
            urls_to_clean.add(tr.url)
            originals_by_url.setdefault(tr.url, set()).add(tr.original or "")

    for ep_url, origs in originals_by_url.items():
        orig_list = [o for o in origs if o]
        if orig_list:
            db.query(ExcludedSentence).filter(
                ExcludedSentence.url == ep_url,
                ExcludedSentence.original.in_(orig_list),
            ).delete(synchronize_session=False)

    existing_keys: Set[Tuple[str, str]] = set()
    if urls_to_clean:
        existing_pairs = (
            db.query(Translation.url, Translation.pid)
            .filter(Translation.url.in_(list(urls_to_clean)))
            .all()
        )
        existing_keys = {(u, p) for u, p in existing_pairs if u and p}

    restored_cnt = 0
    for tr in trash_rows:
        if tr.url and tr.pid and (tr.url, tr.pid) not in existing_keys:
            db.add(
                Translation(
                    url=tr.url,
                    pid=tr.pid,
                    original=tr.original or "",
                    translated=tr.translated or "",
                    timestamp=tr.timestamp if tr.timestamp is not None else now_ts,
                    updated_at=now_ts,
                    folderName=tr.folderName,
                    title=tr.title,
                    toc_sort_order=tr.toc_sort_order,
                )
            )
            existing_keys.add((tr.url, tr.pid))
            restored_cnt += 1
        db.delete(tr)

    db.flush()
    return restored_cnt


def notify_separators_updated(novel_title: Optional[str]) -> bool:
    """연결된 크롬 확장 탭에 구분선 규칙 변경 및 즉시 동기화 명령을 푸시합니다 (DB 커밋 후 호출)."""
    try:
        from server.routers.remote import broadcast_remote_command_if_online

        return broadcast_remote_command_if_online(
            "refresh_separators",
            {"novel_title": (novel_title or "").strip()},
        )
    except Exception as exc:
        logger.debug(f"[SeparatorNotify] 원격 푸시 생략/실패: {exc}")
        return False
