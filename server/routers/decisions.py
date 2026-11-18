"""
Gemini Decisions API 전용 허브 라우터 (/decisions, /api/decisions/*).
- 1~4번 적용 포인트를 효율 순위(ROI)로 정렬하여 관리
- 남는 RPD 예산 기반 자동 실행(Auto-Sweep) 제어
- 일일 RPD/RPM/TPM 및 호출별 API 사용량 기록 조회
- 판정 결과 검토 및 수동/일괄 DB 반영
"""

import datetime
import json
import logging
import threading
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

import server.database as sdb
from server.models import DecisionEvaluation
from server.quota import (
    get_decision_analytics_stats,
    get_decision_day_detail,
    get_decision_quota_summary,
    get_decision_usage_history,
)
from server.services.decision_modules import (
    MODULE_SPECS,
    apply_evaluation_record,
    get_ranked_modules_status,
    invalidate_overview_cache,
    run_decisions_sweep_bg,
)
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


class BatchApplyRequest(BaseModel):
    module_key: Optional[str] = None
    min_confidence: float = Field(0.85, ge=0.0, le=1.0)
    limit: int = Field(500, ge=1, le=5000)


def _get_active_task_info() -> Optional[Dict[str, Any]]:
    with _TASK_LOCK:
        tid = _LAST_DECISION_TASK_ID
    if not tid:
        return None
    st = task_manager.get_status(tid)
    return st


def _serialize_evaluation(ev: DecisionEvaluation) -> Dict[str, Any]:
    try:
        payload = json.loads(ev.payload_json or "{}")
    except Exception:
        payload = {}
    return {
        "id": ev.id,
        "module_key": ev.module_key,
        "module_title": MODULE_SPECS.get(ev.module_key, {}).get("title", ev.module_key),
        "point_badge": MODULE_SPECS.get(ev.module_key, {}).get("point_badge", ""),
        "entity_key": ev.entity_key,
        "folder_name": ev.folder_name,
        "target_url": ev.target_url,
        "verdict": ev.verdict,
        "confidence": round(float(ev.confidence), 4) if ev.confidence is not None else None,
        "score": round(float(ev.score), 4) if ev.score is not None else None,
        "applied": ev.applied,
        "payload": payload,
        "created_at": ev.created_at,
        "updated_at": ev.updated_at,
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
    summary="Decisions 허브 통합 현황(쿼터·효율순위·최근사용량)",
)
def get_decisions_overview(db: Session = Depends(sdb.get_db)):
    quota = get_decision_quota_summary()
    modules = get_ranked_modules_status(db)
    recent_calls = get_decision_usage_history(limit=25)
    active_task = _get_active_task_info()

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
        "evaluation_summary": eval_summary,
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
        spec = MODULE_SPECS.get(mod.get("module_key") or "", {})
        mod["module_title"] = spec.get("title", mod.get("module_key"))
        mod["point_badge"] = spec.get("point_badge", "")
    for day_list_key in ("daily_series", "daily_history"):
        for row in stats.get(day_list_key, []):
            pk = row.get("primary_module") or ""
            row["primary_module_title"] = MODULE_SPECS.get(pk, {}).get("title", pk) if pk and pk != "-" else "-"
            for m in row.get("modules", []):
                m["module_title"] = MODULE_SPECS.get(m.get("module_key") or "", {}).get("title", m.get("module_key"))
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
        spec = MODULE_SPECS.get(item.get("module_key") or "", {})
        item["module_title"] = spec.get("title", item.get("module_key"))
        item["point_badge"] = spec.get("point_badge", "")
    return {"status": "success", **detail}


@router.get(
    "/api/decisions/evaluations",
    tags=["Decisions"],
    summary="Decisions 판정 결과 목록 조회",
)
def list_decision_evaluations(
    module_key: Optional[str] = Query(None),
    applied: Optional[int] = Query(None, description="0=반영대기, 1=반영완료, -1=무시"),
    verdict: Optional[str] = Query(None),
    min_confidence: Optional[float] = Query(None, ge=0.0, le=1.0),
    limit: int = Query(80, ge=1, le=300),
    offset: int = Query(0, ge=0),
    db: Session = Depends(sdb.get_db),
):
    q = db.query(DecisionEvaluation)
    if module_key:
        q = q.filter(DecisionEvaluation.module_key == module_key)
    if applied is not None:
        q = q.filter(DecisionEvaluation.applied == applied)
    if verdict:
        q = q.filter(DecisionEvaluation.verdict == verdict)
    if min_confidence is not None:
        q = q.filter(DecisionEvaluation.confidence >= min_confidence)

    total = q.count()
    rows = (
        q.order_by(DecisionEvaluation.updated_at.desc(), DecisionEvaluation.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "total": total,
        "items": [_serialize_evaluation(r) for r in rows],
    }


@router.post(
    "/api/decisions/run",
    tags=["Decisions"],
    summary="효율순 남는 RPD 자동 실행 또는 단일 모듈 배치 실행",
)
def start_decisions_run(req: RunDecisionRequest):
    global _LAST_DECISION_TASK_ID

    if req.module_key and req.module_key not in MODULE_SPECS:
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
        total_items=effective_max,
        pass_task_id=True,
    )
    with _TASK_LOCK:
        _LAST_DECISION_TASK_ID = task_id

    mode_label = (
        MODULE_SPECS[req.module_key]["title"]
        if req.module_key
        else "전체 모듈 효율 순위 자동 소진"
    )
    return {
        "status": "started",
        "task_id": task_id,
        "effective_max_calls": effective_max,
        "message": f"[{mode_label}] 최대 {effective_max} RPD 범위로 백그라운드 실행을 시작했습니다.",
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
    summary="개별 판정 결과 DB 반영",
)
def apply_single_decision(eval_id: int, db: Session = Depends(sdb.get_db)):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    ok, msg = apply_evaluation_record(db, ev)
    db.commit()
    invalidate_overview_cache()
    return {"success": ok, "message": msg, "item": _serialize_evaluation(ev)}


@router.post(
    "/api/decisions/evaluations/{eval_id}/dismiss",
    tags=["Decisions"],
    summary="개별 판정 결과 무시 처리",
)
def dismiss_single_decision(eval_id: int, db: Session = Depends(sdb.get_db)):
    ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.id == eval_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="판정 결과를 찾을 수 없습니다.")
    import time
    ev.applied = -1
    ev.updated_at = int(time.time())
    db.commit()
    return {"success": True, "message": "무시 처리되었습니다.", "item": _serialize_evaluation(ev)}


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
