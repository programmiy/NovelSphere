"""
#7 개고·서적화 삭제 감지기 & #8 전 서재 0-RPD 수치·밀림 레이더 + 건강도 라우터.
"""

import asyncio
from typing import List, Optional
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from server.database import get_db
from server.services.abnormal_service import AbnormalWhitelistRequest, add_abnormal_whitelist_items
from server.services.decision_client import DecisionApiError
from server.services.integrity_radar_service import (
    apply_episode_shift,
    get_book_chapter_health,
    invalidate_integrity_cache,
    preview_episode_shift,
    scan_library_integrity,
    verify_drift_items_with_decisions,
)
from server.services.revision_sentinel_service import (
    acknowledge_revision_alerts,
    apply_episode_delta_retranslation,
    compute_episode_delta_diff,
    list_integrity_undo_batches,
    list_revision_alerts,
    start_emergency_evacuation,
    undo_integrity_batch,
)

router = APIRouter(tags=["Integrity & Revisions"])


class ShiftApplyRequest(BaseModel):
    folder_name: str
    url: str
    offset: int
    start_idx: int = 0
    end_idx: Optional[int] = None


class VerifyDecisionsRequest(BaseModel):
    translation_ids: List[int] = Field(..., description="최대 20건")


class RevisionAckRequest(BaseModel):
    ids: Optional[List[int]] = None
    folder_name: Optional[str] = None
    episode_urls: Optional[List[str]] = None


class EmergencyEvacuateRequest(BaseModel):
    folder_name: str
    overview_url: Optional[str] = None
    register_manual: bool = False


class DeltaDiffRequest(BaseModel):
    folder_name: str
    episode_url: str


class DeltaApplyRequest(BaseModel):
    folder_name: str
    episode_url: str
    engine: str = "hdtrans"
    model: Optional[str] = None
    selected_hunk_indices: Optional[List[int]] = None
    delete_removed: bool = False
    update_title: bool = False


# ---------------------------------------------------------------------------
# #8 0-RPD 무결성 레이더 · PID 밀림 · 회차 건강도 API
# ---------------------------------------------------------------------------

@router.get("/api/integrity/scan")
async def api_integrity_scan(
    folder_name: Optional[str] = Query(None),
    refresh: bool = Query(False),
    severity: str = Query("all"),
    limit: int = Query(200, ge=1, le=1000),
):
    return await asyncio.to_thread(
        scan_library_integrity,
        folder_name=folder_name,
        force_refresh=refresh,
        severity=severity,
        limit=limit,
    )


@router.get("/api/integrity/shift/preview")
def api_shift_preview(
    folder_name: str = Query(...),
    url: str = Query(...),
    offset: int = Query(...),
):
    try:
        return preview_episode_shift(folder_name=folder_name, url=url, offset=offset)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/api/integrity/shift/apply")
def api_shift_apply(req: ShiftApplyRequest):
    try:
        return apply_episode_shift(
            folder_name=req.folder_name,
            url=req.url,
            offset=req.offset,
            start_idx=req.start_idx,
            end_idx=req.end_idx,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/api/integrity/shift/undo/{batch_id}")
def api_shift_undo(batch_id: str):
    try:
        return undo_integrity_batch(batch_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/api/integrity/undo-batches")
def api_integrity_undo_batches(
    action_type: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
):
    return {"batches": list_integrity_undo_batches(action_type=action_type, limit=limit)}


@router.post("/api/integrity/verify-decisions")
async def api_integrity_verify_decisions(req: VerifyDecisionsRequest):
    try:
        return await asyncio.to_thread(verify_drift_items_with_decisions, req.translation_ids)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except DecisionApiError as e:
        raise HTTPException(status_code=e.status_code or 502, detail=str(e))


@router.post("/api/integrity/whitelist")
def api_integrity_whitelist(req: AbnormalWhitelistRequest, db: Session = Depends(get_db)):
    res = add_abnormal_whitelist_items(req.ids, db)
    invalidate_integrity_cache()
    return res


@router.get("/api/books/{folder_name}/health")
async def api_book_chapter_health(
    folder_name: str,
    refresh: bool = Query(False),
):
    decoded = unquote(folder_name)
    return await asyncio.to_thread(get_book_chapter_health, decoded, force_refresh=refresh)


# ---------------------------------------------------------------------------
# #7 작가 개고·서적화 삭제 감지기 & 차분(Delta) 재번역 API
# ---------------------------------------------------------------------------

@router.get("/api/revisions/alerts")
def api_revisions_alerts(
    folder_name: Optional[str] = Query(None),
    include_acked: bool = Query(False),
):
    return list_revision_alerts(folder_name=folder_name, include_acked=include_acked)


@router.post("/api/revisions/ack")
def api_revisions_ack(req: RevisionAckRequest):
    return acknowledge_revision_alerts(
        ids=req.ids,
        folder_name=req.folder_name,
        episode_urls=req.episode_urls,
    )


@router.post("/api/revisions/evacuate")
def api_revisions_evacuate(req: EmergencyEvacuateRequest):
    try:
        return start_emergency_evacuation(
            folder_name=req.folder_name,
            overview_url=req.overview_url,
            register_manual=req.register_manual,
        )
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/api/revisions/diff")
async def api_revisions_diff(req: DeltaDiffRequest):
    try:
        return await asyncio.to_thread(
            compute_episode_delta_diff,
            folder_name=req.folder_name,
            episode_url=req.episode_url,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"원격 본문 조회/비교 실패: {e}")


@router.post("/api/revisions/apply-delta")
async def api_revisions_apply_delta(req: DeltaApplyRequest):
    try:
        return await asyncio.to_thread(
            apply_episode_delta_retranslation,
            folder_name=req.folder_name,
            episode_url=req.episode_url,
            engine=req.engine,
            model=req.model,
            selected_hunk_indices=req.selected_hunk_indices,
            delete_removed=req.delete_removed,
            update_title=req.update_title,
        )
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        msg = str(e)
        code = 429 if "RPD" in msg else 502
        raise HTTPException(status_code=code, detail=msg)


@router.post("/api/revisions/undo/{batch_id}")
def api_revisions_undo(batch_id: str):
    try:
        return undo_integrity_batch(batch_id)
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except KeyError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
