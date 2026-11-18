"""
Gemini Decisions API 전용 허브 라우터 (/decisions, /api/decisions/*).
- 1~4번 7대 핵심 모듈 + 원문 웹페이지 방문 3대 진단 모듈 관리
- 남는 RPD 예산 기반 자동 실행(Auto-Sweep) 및 저신뢰 Clean 2차 재검사
- DB 반영 전 수정(Override) 적용, 100% 복원 Undo, 드롭다운별 실시간 건수(Facet Counts) 제공
- 일일 RPD/RPM/TPM 및 호출별 API 사용량 기록·심층 통계 조회
"""

import datetime
import json
import logging
import threading
import time
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import server.database as sdb
from server.models import DecisionEvaluation
from server.quota import (
    get_decision_analytics_stats,
    get_decision_day_detail,
    get_decision_quota_summary,
    get_decision_usage_history,
)
from server.services.decision_client import DecisionApiError
from server.services.decision_modules import (
    ALL_MODULE_SPECS,
    _get_normal_books,
    apply_evaluation_record,
    get_low_conf_clean_counts_by_module,
    get_ranked_modules_status,
    get_web_modules_status,
    invalidate_overview_cache,
    run_decisions_sweep_bg,
    run_low_conf_clean_recheck_step,
    undo_evaluation_record,
)
from server.services.decision_web_inspector import inspect_original_episode_web
from server.services.task_manager import task_manager
from server.settings import settings

logger = logging.getLogger(__name__)
router = APIRouter()
templates = Jinja2Templates(directory=settings.templates_dir)

_TASK_LOCK = threading.Lock()
_LAST_DECISION_TASK_ID: Optional[str] = None


class RunDecisionRequest(BaseModel):
    module_key: Optional[str] = Field(None, description="실행할 특정 모듈 키 (미지정 시 효율 순위 전체 자동 실행)")
    max_calls: int = Field(100, ge=1, le=10000, description="이번 작업 최대 API 호출 횟수")
    reserve_rpd: int = Field(500, ge=0, le=10000, description="보존할 일일 예비 RPD")
    auto_apply: bool = Field(False, description="고신뢰 판정 결과 자동 DB 반영 여부")
    stop_at_reset: bool = Field(True, description="API 초기화 정각(오후 4/5시) 도달 시 자동 안전 중지 여부")


class BatchApplyRequest(BaseModel):
    module_key: Optional[str] = None
    min_confidence: float = Field(0.85, ge=0.0, le=1.0)
    limit: int = Field(500, ge=1, le=5000)


class ApplyDecisionRequest(BaseModel):
    override: Optional[Dict[str, Any]] = Field(None, description="DB 반영 전 사용자가 수정한 내용 및 작업 종류")


class UpdatePayloadRequest(BaseModel):
    payload: Dict[str, Any] = Field(default_factory=dict)
    verdict: Optional[str] = None


class WebInspectRequest(BaseModel):
    url: Optional[str] = Field(None, description="방문할 원문 회차 URL")
    folder_name: Optional[str] = Field(None, description="URL 미지정 시 최근 회차를 조회할 소설 폴더명")
    run_decision_api: bool = Field(True, description="Decisions API를 호출해 루비/삽화 판정 수행 여부")
    auto_save_eval: bool = Field(True, description="결과를 DecisionEvaluation 대기열로 저장 여부")


class RecheckLowCleanRequest(BaseModel):
    module_key: Optional[str] = None
    auto_apply: bool = False
    max_calls: int = Field(10, ge=1, le=200)


def _get_active_task_info() -> Optional[Dict[str, Any]]:
    with _TASK_LOCK:
        tid = _LAST_DECISION_TASK_ID
    if not tid:
        return None
    st = task_manager.get_status(tid)
    return st


def _serialize_evaluation(ev: DecisionEvaluation) -> Dict[str, Any]:
    try:
        raw_payload = json.loads(ev.payload_json or "{}")
    except Exception:
        raw_payload = {}
    if not isinstance(raw_payload, dict):
        raw_payload = {}

    has_snapshot = isinstance(raw_payload.get("_undo_snapshot"), dict)
    public_payload = {k: v for k, v in raw_payload.items() if k != "_undo_snapshot"}
    spec = ALL_MODULE_SPECS.get(ev.module_key, {})

    return {
        "id": ev.id,
        "module_key": ev.module_key,
        "module_title": spec.get("title", ev.module_key),
        "point_badge": spec.get("point_badge", ""),
        "entity_key": ev.entity_key,
        "folder_name": ev.folder_name,
        "target_url": ev.target_url,
        "verdict": ev.verdict,
        "confidence": round(float(ev.confidence), 4) if ev.confidence is not None else None,
        "score": round(float(ev.score), 4) if ev.score is not None else None,
        "applied": ev.applied,
        "can_undo": ev.applied != 0,
        "has_undo_snapshot": has_snapshot,
        "low_conf_clean": bool(public_payload.get("low_conf_clean")),
        "recheck_count": int(public_payload.get("recheck_count") or 0),
        "payload": public_payload,
        "created_at": ev.created_at,
        "updated_at": ev.updated_at,
    }


def _apply_eval_filters(
    q,
    *,
    module_key: Optional[str] = None,
    applied: Optional[int] = None,
    verdict: Optional[str] = None,
    min_confidence: Optional[float] = None,
    max_confidence: Optional[float] = None,
    folder_name: Optional[str] = None,
    search: Optional[str] = None,
    low_conf_clean_only: bool = False,
):
    if module_key:
        q = q.filter(DecisionEvaluation.module_key == module_key)
    if applied is not None:
        q = q.filter(DecisionEvaluation.applied == applied)
    if verdict:
        q = q.filter(DecisionEvaluation.verdict == verdict)
    if min_confidence is not None:
        q = q.filter(DecisionEvaluation.confidence >= min_confidence)
    if max_confidence is not None:
        q = q.filter(DecisionEvaluation.confidence < max_confidence)
    if folder_name:
        q = q.filter(DecisionEvaluation.folder_name == folder_name)
    if low_conf_clean_only:
        q = q.filter(DecisionEvaluation.payload_json.like('%"low_conf_clean": true%'))
    if search and search.strip():
        kw = f"%{search.strip()}%"
        q = q.filter(
            or_(
                DecisionEvaluation.folder_name.ilike(kw),
                DecisionEvaluation.entity_key.ilike(kw),
                DecisionEvaluation.target_url.ilike(kw),
                DecisionEvaluation.verdict.ilike(kw),
                DecisionEvaluation.payload_json.ilike(kw),
            )
        )
    return q


def _compute_evaluation_facets(
    db: Session,
    *,
    module_key: Optional[str],
    applied: Optional[int],
    verdict: Optional[str],
    min_confidence: Optional[float],
    max_confidence: Optional[float],
    folder_name: Optional[str],
    search: Optional[str],
    low_conf_clean_only: bool,
) -> Dict[str, Any]:
    """드롭다운(모듈/진행상태/신뢰도/소설) 각각에 표시할 실시간 건수를 계산합니다 (요구사항 #4)."""
    # 1. 상태(applied)별 건수 (applied 필터 제외)
    q_applied = _apply_eval_filters(
        db.query(DecisionEvaluation.applied, func.count(DecisionEvaluation.id)),
        module_key=module_key,
        verdict=verdict,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        folder_name=folder_name,
        search=search,
        low_conf_clean_only=low_conf_clean_only,
    ).group_by(DecisionEvaluation.applied)
    by_applied: Dict[str, int] = {"0": 0, "1": 0, "-1": 0, "all": 0}
    for app_val, cnt in q_applied.all():
        c = int(cnt or 0)
        by_applied["all"] += c
        if app_val in (0, 1, -1):
            by_applied[str(app_val)] = c

    # 2. 모듈별 건수 (module_key 필터 제외)
    q_mod = _apply_eval_filters(
        db.query(DecisionEvaluation.module_key, func.count(DecisionEvaluation.id)),
        applied=applied,
        verdict=verdict,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        folder_name=folder_name,
        search=search,
        low_conf_clean_only=low_conf_clean_only,
    ).group_by(DecisionEvaluation.module_key)
    by_module: Dict[str, int] = {k: 0 for k in ALL_MODULE_SPECS}
    mod_total = 0
    for mk, cnt in q_mod.all():
        c = int(cnt or 0)
        by_module[mk] = c
        mod_total += c
    by_module["__all__"] = mod_total

    # 3. 신뢰도 구간별 건수 (confidence 필터 제외)
    q_conf_base = _apply_eval_filters(
        db.query(DecisionEvaluation),
        module_key=module_key,
        applied=applied,
        verdict=verdict,
        folder_name=folder_name,
        search=search,
    )
    conf_all = q_conf_base.count()
    conf_90 = q_conf_base.filter(DecisionEvaluation.confidence >= 0.90).count()
    conf_80 = q_conf_base.filter(DecisionEvaluation.confidence >= 0.80).count()
    conf_70 = q_conf_base.filter(DecisionEvaluation.confidence >= 0.70).count()
    conf_low_70 = q_conf_base.filter(
        or_(DecisionEvaluation.confidence < 0.70, DecisionEvaluation.confidence.is_(None))
    ).count()
    conf_low_clean = q_conf_base.filter(
        DecisionEvaluation.payload_json.like('%"low_conf_clean": true%')
    ).count()

    # 4. 소설별 건수 (folder_name 필터 제외)
    q_folder = _apply_eval_filters(
        db.query(DecisionEvaluation.folder_name, func.count(DecisionEvaluation.id)),
        module_key=module_key,
        applied=applied,
        verdict=verdict,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        search=search,
        low_conf_clean_only=low_conf_clean_only,
    ).group_by(DecisionEvaluation.folder_name)
    by_folder: List[Dict[str, Any]] = []
    folder_total = 0
    for fname, cnt in q_folder.all():
        c = int(cnt or 0)
        folder_total += c
        if fname:
            by_folder.append({"folder_name": fname, "count": c})
    by_folder.sort(key=lambda x: (-x["count"], x["folder_name"]))

    return {
        "by_applied": by_applied,
        "by_module": by_module,
        "by_confidence": {
            "all": conf_all,
            "0.90": conf_90,
            "0.80": conf_80,
            "0.70": conf_70,
            "low_70": conf_low_70,
            "low_clean": conf_low_clean,
        },
        "by_folder": by_folder,
        "folder_total": folder_total,
    }


@router.get(
    "/decisions",
    response_class=HTMLResponse,
    tags=["Decisions"],
    summary="Gemini Decisions Hub 웹 페이지",
)
async def decisions_page(request: Request):
    response = templates.TemplateResponse(request=request, name="decisions.html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@router.get(
    "/api/decisions/overview",
    tags=["Decisions"],
    summary="Decisions 허브 통합 현황(쿼터·효율순위·웹모듈·최근사용량)",
)
def get_decisions_overview(db: Session = Depends(sdb.get_db)):
    quota = get_decision_quota_summary()
    modules = get_ranked_modules_status(db)
    web_modules = get_web_modules_status(db)
    recent_calls = get_decision_usage_history(limit=25)
    active_task = _get_active_task_info()
    low_clean_counts = get_low_conf_clean_counts_by_module(db)
    normal_books = _get_normal_books(db)

    eval_rows = (
        db.query(
            DecisionEvaluation.module_key,
            DecisionEvaluation.applied,
            func.count(DecisionEvaluation.id),
        )
        .group_by(DecisionEvaluation.module_key, DecisionEvaluation.applied)
        .all()
    )
    eval_summary: Dict[str, Dict[str, int]] = {}
    for m_key, app_state, cnt in eval_rows:
        bucket = eval_summary.setdefault(m_key, {"pending": 0, "applied": 0, "dismissed": 0})
        if app_state == 1:
            bucket["applied"] += int(cnt or 0)
        elif app_state == -1:
            bucket["dismissed"] += int(cnt or 0)
        else:
            bucket["pending"] += int(cnt or 0)

    return {
        "quota": quota,
        "modules": modules,
        "web_modules": web_modules,
        "evaluation_summary": eval_summary,
        "low_conf_clean_counts": low_clean_counts,
        "low_conf_clean_total": sum(low_clean_counts.values()),
        "normal_books": normal_books[:300],
        "recent_calls": recent_calls.get("items", []),
        "total_logged_calls": recent_calls.get("total", 0),
        "active_task": active_task,
    }


@router.get(
    "/api/decisions/usage",
    tags=["Decisions"],
    summary="Decisions API 사용량 및 호출 이력 조회",
)
def get_decisions_usage(
    module_key: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return {
        "quota": get_decision_quota_summary(),
        "history": get_decision_usage_history(limit=limit, offset=offset, module_key=module_key or None),
    }


@router.get(
    "/api/decisions/analytics",
    tags=["Decisions"],
    summary="Decisions 허브 누적 · 일별 · 모듈별 · 시간대별 심층 통계 조회",
)
def get_decisions_analytics(
    days: Optional[int] = Query(None, ge=1, le=3650, description="일별 시계열 조회 기간(최근 N일)"),
):
    stats = get_decision_analytics_stats(days=days)
    for mod in stats.get("by_module", []):
        spec = ALL_MODULE_SPECS.get(mod.get("module_key") or "", {})
        mod["module_title"] = spec.get("title", mod.get("module_key"))
        mod["point_badge"] = spec.get("point_badge", "")
    for day_list_key in ("daily_series", "daily_history"):
        for row in stats.get(day_list_key, []):
            pk = row.get("primary_module") or ""
            row["primary_module_title"] = ALL_MODULE_SPECS.get(pk, {}).get("title", pk) if pk and pk != "-" else "-"
            for m in row.get("modules", []):
                m["module_title"] = ALL_MODULE_SPECS.get(m.get("module_key") or "", {}).get("title", m.get("module_key"))
    return {"status": "success", **stats}


@router.get(
    "/api/decisions/analytics/day/{quota_date}",
    tags=["Decisions"],
    summary="특정 쿼터 일자의 Decisions API 24시간대별 · 모듈별 상세 통계 조회",
)
def get_decisions_day_detail_api(quota_date: str):
    try:
        datetime.date.fromisoformat(quota_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="quota_date는 YYYY-MM-DD 형식이어야 합니다.")

    detail = get_decision_day_detail(quota_date)
    for item in detail.get("by_module_status", []):
        spec = ALL_MODULE_SPECS.get(item.get("module_key") or "", {})
        item["module_title"] = spec.get("title", item.get("module_key"))
        item["point_badge"] = spec.get("point_badge", "")
    return {"status": "success", **detail}


@router.get(
    "/api/decisions/evaluations",
    tags=["Decisions"],
    summary="Decisions 판정 결과 목록 및 드롭다운 건수(facet_counts) 조회",
)
def list_decision_evaluations(
    module_key: Optional[str] = Query(None),
    applied: Optional[int] = Query(None, description="0=반영대기, 1=반영완료, -1=무시"),
    verdict: Optional[str] = Query(None),
    min_confidence: Optional[float] = Query(None, ge=0.0, le=1.0),
    max_confidence: Optional[float] = Query(None, ge=0.0, le=1.0),
    folder_name: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    low_conf_clean_only: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(sdb.get_db),
):
    q = _apply_eval_filters(
        db.query(DecisionEvaluation),
        module_key=module_key,
        applied=applied,
        verdict=verdict,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        folder_name=folder_name,
        search=search,
        low_conf_clean_only=low_conf_clean_only,
    )

    total = q.count()
    rows = (
        q.order_by(DecisionEvaluation.updated_at.desc(), DecisionEvaluation.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    facets = _compute_evaluation_facets(
        db,
        module_key=module_key,
        applied=applied,
        verdict=verdict,
        min_confidence=min_confidence,
        max_confidence=max_confidence,
        folder_name=folder_name,
        search=search,
        low_conf_clean_only=low_conf_clean_only,
    )
    return {
        "total": total,
        "items": [_serialize_evaluation(r) for r in rows],
        "facet_counts": facets,
    }


@router.post(
    "/api/decisions/run",
    tags=["Decisions"],
    summary="효율순 남는 RPD 자동 실행 또는 단일 모듈 배치 실행",
)
def start_decisions_run(req: RunDecisionRequest):
    global _LAST_DECISION_TASK_ID

    if req.module_key and req.module_key not in ALL_MODULE_SPECS:
        raise HTTPException(status_code=400, detail=f"알 수 없는 모듈 키입니다: {req.module_key}")

    with _TASK_LOCK:
        if _LAST_DECISION_TASK_ID:
            cur_st = task_manager.get_status(_LAST_DECISION_TASK_ID)
            if cur_st.get("state") in ("PENDING", "PROGRESS"):
                raise HTTPException(
                    status_code=409,
                    detail="이미 Decisions 작업이 실행 중입니다. 완료 또는 중지 후 다시 시도해주세요.",
                )

    quota = get_decision_quota_summary()
    if quota["remaining_rpd"] <= req.reserve_rpd:
        raise HTTPException(
            status_code=400,
            detail=f"남은 RPD({quota['remaining_rpd']}회)가 보존 RPD({req.reserve_rpd}회) 이하입니다.",
        )

    effective_max = min(req.max_calls, quota["remaining_rpd"] - req.reserve_rpd)
    task_id = task_manager.enqueue(
        task_type="decision_sweep",
        func=run_decisions_sweep_bg,
        module_key=req.module_key,
        max_calls=effective_max,
        reserve_rpd=req.reserve_rpd,
        auto_apply=req.auto_apply,
        stop_at_reset=req.stop_at_reset,
        total_items=effective_max,
        pass_task_id=True,
    )
    with _TASK_LOCK:
        _LAST_DECISION_TASK_ID = task_id

    mode_label = (
        ALL_MODULE_SPECS[req.module_key]["title"]
        if req.module_key
        else "전체 모듈 효율 순위 자동 소진"
    )
    reset_note = " (초기화 정각 자동 중지)" if req.stop_at_reset else ""
    return {
        "status": "started",
        "task_id": task_id,
        "effective_max_calls": effective_max,
        "message": f"[{mode_label}] 최대 {effective_max} RPD 범위로 백그라운드 실행을 시작했습니다.{reset_note}",
    }


@router.post(
    "/api/decisions/stop",
    tags=["Decisions"],
    summary="실행 중인 Decisions 작업 중지",
)
def stop_decisions_run():
    with _TASK_LOCK:
        tid = _LAST_DECISION_TASK_ID
    if not tid:
        return {"status": "idle", "message": "실행 중인 작업이 없습니다."}
    ok = task_manager.cancel(tid)
    return {
        "status": "cancelling" if ok else "not_running",
        "task_id": tid,
        "message": "작업 중지를 요청했습니다." if ok else "중지할 실행 중 작업이 없습니다.",
    }


@router.post(
    "/api/decisions/evaluations/{eval_id}/apply",
    tags=["Decisions"],
    summary="개별 판정 결과 DB 반영 (반영 전 사용자 수정 override 지원)",
)
def apply_single_decision(
    eval_id: int,
    req: Optional[ApplyDecisionRequest] = Body(default=None),
    db: Session = Depends(sdb.get_db),
):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    override = req.override if req else None
    ok, msg = apply_evaluation_record(db, ev, override=override)
    db.commit()
    invalidate_overview_cache()
    return {"success": ok, "message": msg, "item": _serialize_evaluation(ev)}


@router.post(
    "/api/decisions/evaluations/{eval_id}/undo",
    tags=["Decisions"],
    summary="DB 반영 완료 또는 무시 처리된 판정 결과 되돌리기(Undo)",
)
def undo_single_decision(eval_id: int, db: Session = Depends(sdb.get_db)):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    ok, msg = undo_evaluation_record(db, ev)
    db.commit()
    invalidate_overview_cache()
    return {"success": ok, "message": msg, "item": _serialize_evaluation(ev)}


@router.post(
    "/api/decisions/evaluations/{eval_id}/update_payload",
    tags=["Decisions"],
    summary="DB 반영 전 판정 결과 페이로드/메모 수정 임시 저장",
)
def update_evaluation_payload(
    eval_id: int,
    req: UpdatePayloadRequest,
    db: Session = Depends(sdb.get_db),
):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    try:
        cur_payload = json.loads(ev.payload_json or "{}")
    except Exception:
        cur_payload = {}
    if not isinstance(cur_payload, dict):
        cur_payload = {}

    for k, v in (req.payload or {}).items():
        if k == "_undo_snapshot":
            continue
        cur_payload[k] = v

    if req.verdict:
        ev.verdict = req.verdict.strip()
    ev.payload_json = json.dumps(cur_payload, ensure_ascii=False)
    ev.updated_at = int(time.time())
    db.commit()
    return {"success": True, "message": "수정 내용이 임시 저장되었습니다.", "item": _serialize_evaluation(ev)}


@router.post(
    "/api/decisions/evaluations/{eval_id}/dismiss",
    tags=["Decisions"],
    summary="개별 판정 결과 무시 처리",
)
def dismiss_single_decision(eval_id: int, db: Session = Depends(sdb.get_db)):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    ev.applied = -1
    ev.updated_at = int(time.time())
    db.commit()
    invalidate_overview_cache()
    return {"success": True, "message": "무시 처리되었습니다.", "item": _serialize_evaluation(ev)}


@router.post(
    "/api/decisions/evaluations/{eval_id}/requeue",
    tags=["Decisions"],
    summary="판정 기록을 삭제하고 재판정 대기열로 복귀",
)
def requeue_single_decision(eval_id: int, db: Session = Depends(sdb.get_db)):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    if ev.applied == 1:
        undo_evaluation_record(db, ev)
    db.delete(ev)
    db.commit()
    invalidate_overview_cache()
    return {"success": True, "message": "재판정 대기열로 복귀되었습니다."}


@router.post(
    "/api/decisions/evaluations/batch_apply",
    tags=["Decisions"],
    summary="미반영 고신뢰 판정 결과 일괄 DB 반영",
)
def batch_apply_decisions(req: BatchApplyRequest, db: Session = Depends(sdb.get_db)):
    q = db.query(DecisionEvaluation).filter(
        DecisionEvaluation.applied == 0,
        DecisionEvaluation.confidence >= req.min_confidence,
    )
    if req.module_key:
        q = q.filter(DecisionEvaluation.module_key == req.module_key)

    rows = q.order_by(DecisionEvaluation.confidence.desc(), DecisionEvaluation.id.asc()).limit(req.limit).all()
    applied_cnt = 0
    skipped_cnt = 0
    for ev in rows:
        ok, _ = apply_evaluation_record(db, ev)
        if ok:
            applied_cnt += 1
        else:
            skipped_cnt += 1

    db.commit()
    invalidate_overview_cache()
    return {
        "success": True,
        "applied_count": applied_cnt,
        "skipped_count": skipped_cnt,
        "message": f"고신뢰(≥{int(req.min_confidence * 100)}%) 결과 {applied_cnt}건 반영 완료 (보류/보호 {skipped_cnt}건)",
    }


@router.post(
    "/api/decisions/recheck_low_clean",
    tags=["Decisions"],
    summary="신뢰도가 낮은 Clean 항목 2차 정밀 재검사 실행",
)
def trigger_recheck_low_clean(
    req: Optional[RecheckLowCleanRequest] = Body(default=None),
    db: Session = Depends(sdb.get_db),
):
    cfg = req or RecheckLowCleanRequest()
    calls_made = 0
    rechecked_count = 0
    hits = 0
    applied = 0
    skip_keys = set()

    for _ in range(cfg.max_calls):
        try:
            res = run_low_conf_clean_recheck_step(
                db,
                module_key=cfg.module_key,
                auto_apply=cfg.auto_apply,
                skip_keys=skip_keys,
            )
        except DecisionApiError as api_err:
            raise HTTPException(status_code=api_err.status_code, detail=str(api_err))
        calls_made += int(res.get("calls", 0))
        rechecked_count += int(res.get("rechecked", 0))
        hits += int(res.get("hits", 0))
        applied += int(res.get("applied", 0))
        if res.get("exhausted"):
            break

    return {
        "status": "success",
        "calls_made": calls_made,
        "rechecked_count": rechecked_count,
        "hits": hits,
        "applied": applied,
        "message": (
            f"저신뢰 Clean {rechecked_count}건 재검사 완료 ({calls_made}호출 / 이상 탐지 {hits}건)"
            if rechecked_count > 0
            else "재검사 대기 중인 저신뢰 Clean 항목이 없습니다."
        ),
    }


@router.post(
    "/api/decisions/web_inspect",
    tags=["Decisions"],
    summary="원문 웹페이지 방문 정밀 진단 (삽화 찾기, 루비 PID 반환, 강세점/개정/DOM 경계 판별)",
)
def inspect_original_web_endpoint(req: WebInspectRequest, db: Session = Depends(sdb.get_db)):
    try:
        report = inspect_original_episode_web(
            db,
            url=req.url,
            folder_name=req.folder_name,
            run_decision_api=req.run_decision_api,
            auto_save_eval=req.auto_save_eval,
        )
        invalidate_overview_cache()
        return report
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except DecisionApiError as api_err:
        raise HTTPException(status_code=api_err.status_code, detail=str(api_err))
    except Exception as exc:
        logger.exception(f"[WebInspect] 진단 중 오류: {exc}")
        raise HTTPException(status_code=500, detail=f"원문 웹페이지 진단 오류: {exc}")
