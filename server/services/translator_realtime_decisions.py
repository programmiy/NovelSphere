"""
실시간 번역 파이프라인 전용 Gemini Decisions API 연동 서비스.

승인된 실시간 적용 포인트:
- #1: 번역 직전 머리말·후기 구분선 자동 감지 (신규 소설 또는 미매칭 회차 대상, DB 자동 저장)
- #4: 회차 번역 완료 직후 백그라운드 의미 오역·누락 + 괄호/루비 즉시 감사 (`semantic_audit` + `ruby_paren_audit`)
- #A-5: 회차 번역 완료 직후 내장 삽화 & 원문 `<ruby>` 즉시 처리 (`web_illustration_scan` + `web_ruby_audit`)
- #B-8: 비본문 회차(휴재 공지·단행본 홍보·설정/Q&A 전용 화) 사전 스킵 (ON/OFF 옵션)
- #B-9: 구분선 없는 본문 중간·끝의 홍보/외부 링크/잡담 문단 사전 제외
"""

import json
import logging
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

import server.database as sdb
from server.models import DecisionEvaluation, ManualTranslationNovel, NovelSeparatorSetting, Translation
from server.quota import get_decision_quota_summary
from server.routers.separators import DEFAULT_GLOBAL_SEPARATORS
from server.services.separator_service import (
    SYMBOL_SEP_NOTICE_THRESHOLD,
    apply_separators_retroactively,
    compute_effective_separators,
    decide_separator_action,
    is_symbol_only_separator,
    notify_separators_updated,
)
from server.services.decision_client import DecisionApiError, call_decisions_api
from server.services.decision_modules import (
    _fetch_ruby_paren_batch,
    apply_evaluation_record,
    audit_ruby_paren_rows,
    audit_single_episode_semantic,
    invalidate_overview_cache,
)
from server.services.decision_web_inspector import inspect_original_episode_web
from server.settings import settings

logger = logging.getLogger(__name__)

_INLINE_NOISE_HINT_RE = re.compile(
    r"(https?://|twitter\.com|x\.com|pixiv\.net|fanbox|skeb|youtube\.com|nico"
    r"|お知らせ|告知|宣伝|書籍化|単行本|発売|重版|コミカライズ|フォロー|ブックマーク"
    r"|お礼|感想|レビュー|誤字|脱字|報告|更新|次回|前回|追伸|あとがき|活動報告|アンケート"
    r"|^[★☆◆◇■□●○※【▼▲\-＝=─―]{2,}|[★☆◆◇■□●○※【】])",
    re.IGNORECASE,
)

# 사전 스캔 시 TPM 과부하(50,000 TPM) 직전에는 대기 대신 즉시 fail-open으로 번역 지연 차단
_REALTIME_PRECHECK_TPM_CEILING = 45000


def _normalize_url(url: Optional[str]) -> str:
    return (url or "").split("#")[0].strip()


def _is_censored_novel(db: Session, url: str, novel_title: Optional[str]) -> bool:
    """검열 서재(ManualTranslationNovel) 소속 작품 여부 검사 (Decisions API 호출 전면 제외)."""
    manual_folders = {
        r[0].strip()
        for r in db.query(ManualTranslationNovel.folderName)
        .filter(ManualTranslationNovel.folderName.isnot(None))
        .all()
        if r[0]
    }
    if not manual_folders:
        return False
    if novel_title and novel_title.strip() in manual_folders:
        return True
    clean_u = _normalize_url(url)
    if clean_u:
        hit = (
            db.query(Translation.folderName)
            .filter(Translation.url == clean_u, Translation.folderName.isnot(None))
            .first()
        )
        if hit and hit[0] and hit[0].strip() in manual_folders:
            return True
    return False


def _save_auto_detected_separators(db: Session, novel_title: str, new_seps: List[str]) -> List[str]:
    """실시간 감지(#1)된 구분선을 NovelSeparatorSetting에 병합 저장합니다."""
    clean_title = (novel_title or "").strip()
    if not clean_title or clean_title in ("기본 소설", "미분류") or not new_seps:
        return []

    now_ts = int(time.time())
    row = (
        db.query(NovelSeparatorSetting)
        .filter(NovelSeparatorSetting.novel_title == clean_title)
        .first()
    )
    added: List[str] = []
    use_defaults_flag = True
    final_custom: List[str] = []
    if row:
        use_defaults_flag = bool(row.use_defaults)
        try:
            cur = json.loads(row.separators or "[]")
            if not isinstance(cur, list):
                cur = []
        except Exception:
            cur = []
        for s in new_seps:
            if s and s not in DEFAULT_GLOBAL_SEPARATORS and s not in cur:
                cur.append(s)
                added.append(s)
        final_custom = list(cur)
        if added:
            row.separators = json.dumps(cur, ensure_ascii=False)
            row.updated_at = now_ts
    else:
        filtered = [s for s in new_seps if s and s not in DEFAULT_GLOBAL_SEPARATORS]
        final_custom = list(filtered)
        if filtered:
            db.add(
                NovelSeparatorSetting(
                    novel_title=clean_title,
                    separators=json.dumps(filtered, ensure_ascii=False),
                    use_defaults=1,
                    updated_at=now_ts,
                )
            )
            added = list(filtered)
    if added:
        effective = compute_effective_separators(final_custom, use_defaults_flag)
        apply_separators_retroactively(
            db,
            clean_title,
            effective,
            reason_tag="realtime_separator_detect",
        )
        db.commit()
        notify_separators_updated(clean_title)
    return added


def _compute_boundary_pids(
    paragraphs: List[Dict[str, str]],
    top_sep_text: Optional[str],
    bottom_sep_text: Optional[str],
) -> Tuple[List[str], List[str], List[str]]:
    """감지된 상·하단 구분선 텍스트를 기준으로 현재 회차의 제외 PID 목록을 계산합니다."""
    total = len(paragraphs)
    if total == 0:
        return [], [], []

    preface_pids: List[str] = []
    afterword_pids: List[str] = []
    separator_pids: List[str] = []

    top_idx: Optional[int] = None
    bot_idx: Optional[int] = None
    if top_sep_text:
        max_top = min(15, max(2, int(total * 0.35)), max(1, total - 3))
        for idx in range(min(total, max_top + 1)):
            if top_sep_text in (paragraphs[idx].get("text") or ""):
                top_idx = idx
                break
    if bottom_sep_text:
        min_bot = max(0, total - 30)
        start_scan = (top_idx + 1) if top_idx is not None else min_bot
        for idx in range(total - 1, max(start_scan - 1, min_bot - 1), -1):
            if bottom_sep_text in (paragraphs[idx].get("text") or ""):
                bot_idx = idx
                break

    if top_idx is not None and (total - 1 - top_idx) >= 3:
        separator_pids.append(paragraphs[top_idx]["pid"])
        for i in range(top_idx):
            preface_pids.append(paragraphs[i]["pid"])
    if bot_idx is not None and bot_idx > 0:
        separator_pids.append(paragraphs[bot_idx]["pid"])
        for j in range(bot_idx + 1, total):
            afterword_pids.append(paragraphs[j]["pid"])

    return preface_pids, afterword_pids, separator_pids


def _select_inline_noise_candidates(
    paragraphs: List[Dict[str, str]],
    skip_pids: Set[str],
    limit: int = 25,
) -> List[Dict[str, str]]:
    """구분선 바깥이 아닌 본문 중간/말미에서 공지·홍보·링크 잡문단 의심 후보만 가볍게 선별합니다."""
    total = len(paragraphs)
    candidates: List[Dict[str, str]] = []
    seen: Set[str] = set()
    tail_cutoff = max(0, total - 10)

    for idx, p in enumerate(paragraphs):
        pid = str(p.get("pid") or "")
        txt = (p.get("text") or "").strip()
        if not pid or not txt or pid in skip_pids or pid in seen:
            continue

        is_hint = bool(_INLINE_NOISE_HINT_RE.search(txt))
        is_tail_non_dialogue = idx >= tail_cutoff and not txt.startswith(("「", "『", "（")) and len(txt) <= 140
        if is_hint or is_tail_non_dialogue:
            seen.add(pid)
            candidates.append(p)
            if len(candidates) >= limit:
                break
    return candidates


def _resolve_matched_separator_target(
    paragraphs: List[Dict[str, str]],
    candidate: Optional[Dict[str, Any]],
    *,
    side: str,
) -> Optional[Dict[str, Any]]:
    """전달된 상/하단 매칭 구분선 후보의 문단 인덱스와 검증 필요 여부를 정규화합니다."""
    if not candidate or not isinstance(candidate, dict) or not paragraphs:
        return None
    pid = str(candidate.get("pid") or "").strip()
    sep = str(candidate.get("sep") or "").strip()
    if not pid or not sep:
        return None

    total_p = len(paragraphs)
    resolved_idx: Optional[int] = None
    raw_idx = candidate.get("index")
    if isinstance(raw_idx, int) and 0 <= raw_idx < total_p:
        if str(paragraphs[raw_idx].get("pid") or "").strip() == pid:
            resolved_idx = raw_idx
    if resolved_idx is None:
        for i, p in enumerate(paragraphs):
            if str(p.get("pid") or "").strip() == pid:
                resolved_idx = i
                break
    if resolved_idx is None:
        return None

    if side == "top" and not (0 < resolved_idx < total_p):
        return None
    if side == "bottom" and not (0 <= resolved_idx < total_p - 1):
        return None

    is_sym = (
        is_symbol_only_separator(sep)
        if candidate.get("is_symbol_only") is None
        else bool(candidate.get("is_symbol_only"))
    )
    return {
        "pid": pid,
        "sep": sep,
        "index": resolved_idx,
        "is_symbol_only": is_sym,
    }


def run_realtime_precheck(
    db: Session,
    *,
    url: str,
    novel_title: Optional[str],
    episode_title: Optional[str],
    paragraphs: List[Dict[str, str]],
    has_saved_separators: bool = False,
    top_sep_matched: bool = False,
    bottom_sep_matched: bool = False,
    enable_separator_detect: bool = True,
    enable_skip_non_story: bool = True,
    enable_inline_noise_filter: bool = True,
    matched_top_sep: Optional[Dict[str, Any]] = None,
    matched_bottom_sep: Optional[Dict[str, Any]] = None,
    enable_separator_verify: bool = True,
) -> Dict[str, Any]:
    """
    실시간 번역 시작 전 단일 Decisions API 호출(#1 + B-8 + B-9 + 구분선 유동 검증 통합)로 사전 필터링을 수행합니다.
    한도 도달/오류/검열 서재 시 절대 번역을 막지 않고 즉시 fail-open 기본값을 반환합니다.
    """
    base_resp: Dict[str, Any] = {
        "ok": True,
        "skipped_precheck": False,
        "skip_episode": False,
        "skip_reason": "",
        "skip_confidence": 0.0,
        "detected_separators": [],
        "preface_pids": [],
        "afterword_pids": [],
        "separator_pids": [],
        "excluded_pids": [],
        "verified_top_sep": None,
        "verified_bottom_sep": None,
        "calls_used": 0,
    }

    if not getattr(settings, "gemini_api_key", None):
        base_resp["skipped_precheck"] = True
        return base_resp

    clean_url = _normalize_url(url)
    if _is_censored_novel(db, clean_url, novel_title):
        base_resp["skipped_precheck"] = True
        return base_resp

    q_summary = get_decision_quota_summary()
    if int(q_summary.get("remaining_rpd") or 0) <= 0:
        base_resp["skipped_precheck"] = True
        return base_resp
    if int(q_summary.get("tpm_current") or q_summary.get("tpm_60s") or 0) >= _REALTIME_PRECHECK_TPM_CEILING:
        base_resp["skipped_precheck"] = True
        return base_resp

    total_p = len(paragraphs)
    if total_p == 0:
        return base_resp

    need_sep_detect = bool(
        enable_separator_detect
        and (not has_saved_separators or (not top_sep_matched and not bottom_sep_matched))
        and total_p >= 6
    )

    verify_top_target = (
        _resolve_matched_separator_target(paragraphs, matched_top_sep, side="top")
        if enable_separator_verify
        else None
    )
    verify_bot_target = (
        _resolve_matched_separator_target(paragraphs, matched_bottom_sep, side="bottom")
        if enable_separator_verify
        else None
    )
    need_sep_verify = bool(verify_top_target or verify_bot_target)

    noise_candidates = (
        _select_inline_noise_candidates(paragraphs, skip_pids=set(), limit=25)
        if enable_inline_noise_filter
        else []
    )
    if not enable_skip_non_story and not need_sep_detect and not need_sep_verify and not noise_candidates:
        return base_resp

    # 단일 호출 입력 구성: 제목 + 상·하단 + 중간/검증 구분선 앞뒤 샘플 + 잡문단 후보 압축 전송
    context_lines: List[str] = [
        f"작품: {(novel_title or '미상')[:80]}",
        f"회차 제목: {(episode_title or '')[:120]}",
        f"전체 문단 수: {total_p}",
    ]
    if verify_top_target:
        t_pid = verify_top_target["pid"]
        t_idx = verify_top_target["index"]
        t_sep = verify_top_target["sep"]
        context_lines.append(
            f"[검증 대상 상단 구분선] [{t_pid} #{t_idx + 1}] ('{t_sep[:25]}'): #1~#{t_idx} 구간이 본문(프롤로그)인지 작가 머리말/공지인지 판별"
        )
    if verify_bot_target:
        b_pid = verify_bot_target["pid"]
        b_idx = verify_bot_target["index"]
        b_sep = verify_bot_target["sep"]
        context_lines.append(
            f"[검증 대상 하단 구분선] [{b_pid} #{b_idx + 1}] ('{b_sep[:25]}'): #{b_idx + 2}~#{total_p} 구간이 본문(장면 전환)인지 작가 후기/홍보/공지인지 판별"
        )
    context_lines.append("")

    sample_indices: List[int] = []
    sample_indices.extend(range(min(12, total_p)))
    if total_p > 24:
        mid = total_p // 2
        sample_indices.extend(range(max(12, mid - 2), min(total_p - 12, mid + 3)))
    if total_p > 12:
        sample_indices.extend(range(max(0, total_p - 15), total_p))
    if verify_top_target:
        t_idx = verify_top_target["index"]
        sample_indices.extend(range(0, min(total_p, t_idx + 4)))
    if verify_bot_target:
        b_idx = verify_bot_target["index"]
        sample_indices.extend(range(max(0, b_idx - 2), min(total_p, b_idx + 7)))

    seen_idx: Set[int] = set()
    for i in sample_indices:
        seen_idx.add(i)
    ordered_samples = sorted(seen_idx)

    for i in ordered_samples:
        p = paragraphs[i]
        context_lines.append(f"[{p['pid']} #{i+1}] {(p.get('text') or '')[:180]}")

    noise_q_map: Dict[str, str] = {}
    if noise_candidates:
        context_lines.append("\n=== 본문 내 공지/홍보/잡문단 의심 후보 ===")
        for idx, cand in enumerate(noise_candidates, start=1):
            qk = f"noise_{idx}"
            noise_q_map[qk] = cand["pid"]
            context_lines.append(f"[{cand['pid']}] {(cand.get('text') or '')[:180]}")

    questions: Dict[str, Dict[str, Any]] = {}
    if enable_skip_non_story:
        questions["is_non_story_episode"] = {
            "type": "noul",
            "instructions": (
                "이 회차 전체가 소설 본편 스토리가 아니라 휴재 공지, 연재 일정 안내, "
                "서적화/단행본/굿즈 홍보, Q&A·잡담 공지 전용 회차입니까? "
                "(대화나 서사가 포함된 본편 에피소드는 아니요로 답하세요)"
            ),
        }

    top_sep_key_map: Dict[str, str] = {}
    bot_sep_key_map: Dict[str, str] = {}
    if need_sep_detect:
        top_crit: Dict[str, str] = {"NONE": "머리말 구분선 없음"}
        bot_crit: Dict[str, str] = {"NONE": "후기 구분선 없음"}
        max_top = min(15, max(2, int(total_p * 0.35)), max(1, total_p - 3))
        for idx in range(max_top):
            txt = (paragraphs[idx].get("text") or "").strip()
            if txt and len(txt) <= 45 and len(top_crit) < 30:
                k = f"T_{paragraphs[idx]['pid']}"
                top_crit[k] = txt[:45]
                top_sep_key_map[k] = txt
        for idx in range(max(1, max_top, total_p - 25), total_p):
            txt = (paragraphs[idx].get("text") or "").strip()
            if txt and len(txt) <= 45 and len(bot_crit) < 40:
                k = f"B_{paragraphs[idx]['pid']}"
                bot_crit[k] = txt[:45]
                bot_sep_key_map[k] = txt

        if len(top_crit) > 1:
            questions["preface_sep"] = {
                "type": "choice",
                "instructions": "머리말/공지와 본문을 가르는 상단 구분선 키를 고르세요(없으면 NONE).",
                "criteria": top_crit,
            }
        if len(bot_crit) > 1:
            questions["afterword_sep"] = {
                "type": "choice",
                "instructions": "본문과 작가 후기를 가르는 하단 구분선 키를 고르세요(없으면 NONE).",
                "criteria": bot_crit,
            }

    if verify_top_target:
        t_pid = verify_top_target["pid"]
        t_idx = verify_top_target["index"]
        questions["verify_top_sep"] = {
            "type": "noul",
            "instructions": (
                f"구분선 [{t_pid} #{t_idx + 1}] 이전 상단 구간(#1~#{t_idx})이 소설 본편 서사/대화가 아니라 "
                f"작가의 머리말·인사말·공지·지난화 요약·홍보입니까? "
                f"(소설 이야기가 시작되고 구분선이 단순 장면·시점 전환이면 아니요)"
            ),
        }
    if verify_bot_target:
        b_pid = verify_bot_target["pid"]
        b_idx = verify_bot_target["index"]
        questions["verify_bottom_sep"] = {
            "type": "noul",
            "instructions": (
                f"구분선 [{b_pid} #{b_idx + 1}] 이후 하단 구간(#{b_idx + 2}~#{total_p})이 소설 본편 서사/대화가 아니라 "
                f"작가의 후기·감사인사·홍보·공지·활동보고입니까? "
                f"(소설 본편 이야기가 계속 이어지는 단순 장면·시점 전환이면 아니요)"
            ),
        }

    for qk, pid in noise_q_map.items():
        questions[qk] = {
            "type": "noul",
            "instructions": f"{pid} 문단은 소설 본문 서사/대사가 아닌 작가 공지·외부 URL 링크·홍보·감사/독자요청 잡문단입니까?",
        }

    if not questions:
        return base_resp

    try:
        res = call_decisions_api(
            "\n".join(context_lines),
            questions,
            module_key="realtime_precheck",
            target_label=f"실시간 사전검수: {(novel_title or '작품')[:30]} / {(episode_title or clean_url)[:40]}",
            items_processed=1,
            hits_counter=lambda ans: 1
            if (
                float((ans.get("is_non_story_episode") or {}).get("noul") or 0.0) >= 0.85
                or (ans.get("preface_sep") or {}).get("choice", "NONE") != "NONE"
                or (ans.get("afterword_sep") or {}).get("choice", "NONE") != "NONE"
                or float((ans.get("verify_top_sep") or {}).get("noul") or 0.0) >= SYMBOL_SEP_NOTICE_THRESHOLD
                or float((ans.get("verify_bottom_sep") or {}).get("noul") or 0.0) >= SYMBOL_SEP_NOTICE_THRESHOLD
                or any(
                    float((ans.get(k) or {}).get("noul") or 0.0) >= 0.85
                    for k in ans
                    if k.startswith("noise_")
                )
            )
            else 0,
            timeout=12,
        )
    except Exception as exc:
        logger.warning(f"[RealtimePrecheck] Fail-open으로 일반 번역 진행: {exc}")
        base_resp["ok"] = False
        base_resp["skipped_precheck"] = True
        return base_resp

    answers = res.get("answers") or {}
    base_resp["calls_used"] = 1

    # 1) B-8 비본문 회차 판별 (서사 대화가 많은 회차는 오스킵 방지를 위해 더 높은 임계치 적용)
    if enable_skip_non_story:
        ns_ans = answers.get("is_non_story_episode") or {}
        ns_prob = float(ns_ans.get("noul") or 0.0)
        dialogue_count = sum(1 for p in paragraphs if (p.get("text") or "").lstrip().startswith(("「", "『")))
        threshold = 0.92 if (total_p >= 25 and dialogue_count >= 6) else 0.85
        if ns_prob >= threshold:
            base_resp["skip_episode"] = True
            base_resp["skip_reason"] = "작가 공지/휴재/홍보 전용 비본문 회차로 판별됨"
            base_resp["skip_confidence"] = round(ns_prob, 3)
            return base_resp

    # 2) #1 구분선 자동 감지 및 DB 저장
    top_sep_text: Optional[str] = None
    bot_sep_text: Optional[str] = None
    detected_seps: List[str] = []
    if need_sep_detect:
        pref_ans = answers.get("preface_sep") or {}
        aft_ans = answers.get("afterword_sep") or {}
        p_choice = str(pref_ans.get("choice") or "NONE")
        a_choice = str(aft_ans.get("choice") or "NONE")
        if p_choice != "NONE" and p_choice in top_sep_key_map and float(pref_ans.get("confidence") or 0.0) >= 0.82:
            top_sep_text = top_sep_key_map[p_choice]
            if top_sep_text not in detected_seps:
                detected_seps.append(top_sep_text)
        if a_choice != "NONE" and a_choice in bot_sep_key_map and float(aft_ans.get("confidence") or 0.0) >= 0.82:
            bot_sep_text = bot_sep_key_map[a_choice]
            if bot_sep_text not in detected_seps:
                detected_seps.append(bot_sep_text)

        if detected_seps and novel_title:
            _save_auto_detected_separators(db, novel_title, detected_seps)

        pre_pids, aft_pids, sep_pids = _compute_boundary_pids(paragraphs, top_sep_text, bot_sep_text)
        base_resp["detected_separators"] = detected_seps
        base_resp["preface_pids"] = pre_pids
        base_resp["afterword_pids"] = aft_pids
        base_resp["separator_pids"] = sep_pids

    # 2-B) 기존 매칭 구분선의 공지/후기 vs 본문(장면 전환) 유동 검증
    kept_sep_pids: Set[str] = set()
    verified_excl_pids: Set[str] = set()
    if verify_top_target and "verify_top_sep" in answers:
        t_ans = answers.get("verify_top_sep") or {}
        t_prob = float(t_ans.get("noul") or 0.0)
        t_action = decide_separator_action(bool(verify_top_target["is_symbol_only"]), t_prob)
        base_resp["verified_top_sep"] = {
            "pid": verify_top_target["pid"],
            "sep": verify_top_target["sep"],
            "is_notice": t_action == "exclude",
            "prob": round(t_prob, 4),
            "action": t_action,
        }
        if t_action == "keep":
            kept_sep_pids.add(verify_top_target["pid"])
        else:
            for idx in range(0, verify_top_target["index"] + 1):
                verified_excl_pids.add(str(paragraphs[idx]["pid"]))

    if verify_bot_target and "verify_bottom_sep" in answers:
        b_ans = answers.get("verify_bottom_sep") or {}
        b_prob = float(b_ans.get("noul") or 0.0)
        b_action = decide_separator_action(bool(verify_bot_target["is_symbol_only"]), b_prob)
        base_resp["verified_bottom_sep"] = {
            "pid": verify_bot_target["pid"],
            "sep": verify_bot_target["sep"],
            "is_notice": b_action == "exclude",
            "prob": round(b_prob, 4),
            "action": b_action,
        }
        if b_action == "keep":
            kept_sep_pids.add(verify_bot_target["pid"])
        else:
            for idx in range(verify_bot_target["index"], total_p):
                verified_excl_pids.add(str(paragraphs[idx]["pid"]))

    # 3) B-9 본문 내 홍보/링크 잡문단 제외
    if noise_q_map:
        boundary_set = (
            set(base_resp["preface_pids"])
            | set(base_resp["afterword_pids"])
            | set(base_resp["separator_pids"])
            | verified_excl_pids
            | kept_sep_pids
        )
        excluded_pids: List[str] = []
        for qk, pid in noise_q_map.items():
            if pid in boundary_set:
                continue
            n_ans = answers.get(qk) or {}
            if float(n_ans.get("noul") or 0.0) >= 0.85:
                excluded_pids.append(pid)
        base_resp["excluded_pids"] = excluded_pids

    return base_resp


def run_realtime_postcheck_sync(
    *,
    url: str,
    folder_name: Optional[str] = None,
    episode_title: Optional[str] = None,
    dom_body_html: Optional[str] = None,
    has_ruby_or_images: bool = True,
    enable_semantic_audit: bool = True,
    enable_web_ruby_illustration: bool = True,
) -> Dict[str, Any]:
    """
    회차 번역 완료 직후 백그라운드에서:
    - #4: 의미 오역·누락 감사(semantic_audit) + 해당 회차 괄호·루비 구분(ruby_paren_audit)
    - #A-5: 내장 삽화 & 원문 `<ruby>` 즉시 처리(web_illustration_scan + web_ruby_audit)
    를 실행합니다. 번역 속도에 전혀 영향을 주지 않습니다.
    """
    clean_url = _normalize_url(url)
    summary: Dict[str, Any] = {
        "url": clean_url,
        "skipped": False,
        "semantic_calls": 0,
        "ruby_paren_calls": 0,
        "web_calls": 0,
        "auto_applied_illus": 0,
        "auto_applied_rubies": 0,
    }
    if not clean_url or not getattr(settings, "gemini_api_key", None):
        summary["skipped"] = True
        return summary

    with sdb.SessionLocal() as db:
        if _is_censored_novel(db, clean_url, folder_name):
            summary["skipped"] = True
            return summary

        q_summary = get_decision_quota_summary()
        if int(q_summary.get("remaining_rpd") or 0) <= 0:
            summary["skipped"] = True
            return summary

        resolved_folder = (folder_name or "").strip() or None
        resolved_title = (episode_title or "").strip() or None
        if not resolved_folder or not resolved_title:
            row = (
                db.query(Translation.folderName, Translation.title)
                .filter(Translation.url == clean_url)
                .first()
            )
            if row:
                resolved_folder = resolved_folder or row[0]
                resolved_title = resolved_title or row[1]

        # 1) #4: 회차 오역·누락 즉시 감사
        if enable_semantic_audit:
            try:
                sem_res = audit_single_episode_semantic(
                    db,
                    ep_url=clean_url,
                    folder_name=resolved_folder,
                    ep_title=resolved_title,
                    auto_apply=False,
                )
                summary["semantic_calls"] = int(sem_res.get("calls") or 0)
            except DecisionApiError as api_err:
                logger.info(f"[RealtimePostcheck] semantic_audit 중단({clean_url}): {api_err}")
                if api_err.is_rate_limit:
                    return summary
            except Exception as exc:
                logger.warning(f"[RealtimePostcheck] semantic_audit 실패({clean_url}): {exc}")

            # 같은 회차 내 괄호/화살괄호 포함 문장이 있으면 즉시 일반 vs 루비 괄호 점검
            try:
                evaluated_ids = {
                    int(ek.split(":", 1)[1])
                    for (ek,) in db.query(DecisionEvaluation.entity_key)
                    .filter(DecisionEvaluation.module_key == "ruby_paren_audit")
                    .all()
                    if ek and ek.startswith("rp:") and ek.split(":", 1)[1].isdigit()
                }
                rp_rows = _fetch_ruby_paren_batch(
                    db,
                    excluded_folders=set(),
                    excluded_ids=evaluated_ids,
                    limit=30,
                    target_url=clean_url,
                )
                if rp_rows:
                    rp_res = audit_ruby_paren_rows(db, rp_rows, auto_apply=False)
                    summary["ruby_paren_calls"] = int(rp_res.get("calls") or 0)
            except Exception as exc:
                logger.warning(f"[RealtimePostcheck] ruby_paren_audit 실패({clean_url}): {exc}")

        # 2) #A-5: 내장 삽화 & <ruby> 즉시 처리
        if enable_web_ruby_illustration and has_ruby_or_images:
            try:
                web_res = inspect_original_episode_web(
                    db,
                    url=clean_url,
                    folder_name=resolved_folder,
                    html_override=dom_body_html,
                    run_decision_api=True,
                    auto_save_eval=True,
                )
                summary["web_calls"] = int(web_res.get("decisions_api_used") or 0)
                created_ids = web_res.get("created_evaluations") or []
                if created_ids:
                    evals = (
                        db.query(DecisionEvaluation)
                        .filter(DecisionEvaluation.id.in_(created_ids))
                        .all()
                    )
                    for ev in evals:
                        if ev.applied != 0:
                            continue
                        if ev.module_key == "web_illustration_scan" and ev.verdict == "story_illustration" and (ev.confidence or 0.0) >= 0.85:
                            ok, _ = apply_evaluation_record(db, ev)
                            if ok:
                                summary["auto_applied_illus"] += 1
                        elif ev.module_key == "web_ruby_audit":
                            try:
                                pl = json.loads(ev.payload_json or "{}")
                            except Exception:
                                pl = {}
                            if (pl.get("has_concatenated_in_db") or pl.get("has_paren_ruby_in_db")) and float(ev.confidence or 0.0) >= 0.85:
                                ok, _ = apply_evaluation_record(db, ev, override={"apply_clean_original": True})
                                if ok:
                                    summary["auto_applied_rubies"] += 1
                    db.commit()
                    invalidate_overview_cache()
            except Exception as exc:
                logger.warning(f"[RealtimePostcheck] A-5 웹 삽화/루비 처리 실패({clean_url}): {exc}")

    return summary


def spawn_realtime_postcheck_thread(**kwargs) -> None:
    """실시간 번역 완료 직후 비동기 데몬 스레드로 사후 감사/웹진단을 실행합니다."""
    t = threading.Thread(
        target=run_realtime_postcheck_sync,
        kwargs=kwargs,
        name=f"RealtimePostcheck-{int(time.time())}",
        daemon=True,
    )
    t.start()
