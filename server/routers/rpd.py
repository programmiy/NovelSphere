"""
Gemini API 확정 실측 RPD 누적 통계 및 매일 사용 이력 허브 라우터 (/rpd, /api/rpd/*).
- api_call_logs 기반 2026-09-26 21:30 이후 확정 실측치만 집계 (가짜 시드·Decisions API 제외)
- LA 자정(KST 16시/17시 DST 자동 반영) 쿼터 주기 단위 일자별/시간대별 상세 이력 제공
"""

import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from server.quota import (
    get_rpd_cumulative_stats,
    get_rpd_daily_history,
    get_rpd_day_detail,
)
from server.settings import settings

router = APIRouter()
templates = Jinja2Templates(directory=settings.templates_dir)


@router.get(
    "/rpd",
    response_class=HTMLResponse,
    tags=["RPD"],
    summary="Gemini API 일별 RPD 사용 이력 대시보드 페이지",
)
async def rpd_history_page(request: Request):
    response = templates.TemplateResponse(request=request, name="rpd_history.html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@router.get(
    "/api/rpd/history",
    tags=["RPD"],
    summary="확정 실측 누적 RPD 요약 및 매일 사용 이력 조회",
)
def get_rpd_history_api(
    days: Optional[int] = Query(None, ge=1, le=3650, description="최근 N일 필터"),
    month: Optional[str] = Query(None, description="월별 필터 (YYYY-MM)"),
    status_filter: Optional[str] = Query("all", description="상태 필터 (all, hit_limit, has_429, has_503)"),
) -> Dict[str, Any]:
    summary = get_rpd_cumulative_stats()
    all_days = get_rpd_daily_history(include_translation_stats=True)
    available_months = sorted({d["quota_date"][:7] for d in all_days if d.get("quota_date")}, reverse=True)

    filtered: List[Dict[str, Any]] = all_days
    if days is not None and days > 0:
        cur_qdate = summary["current_cycle"]["quota_date"]
        cutoff = (datetime.date.fromisoformat(cur_qdate) - datetime.timedelta(days=days - 1)).isoformat()
        filtered = [d for d in filtered if d["quota_date"] >= cutoff]

    if month:
        clean_month = month.strip()
        if clean_month and clean_month != "all":
            filtered = [d for d in filtered if d["quota_date"].startswith(clean_month)]

    chart_series = list(reversed(filtered))

    sf = (status_filter or "all").strip().lower()
    if sf == "hit_limit":
        items = [d for d in filtered if d["total_calls"] >= d["quota_limit"]]
    elif sf == "has_429":
        items = [d for d in filtered if d["error_429_calls"] > 0]
    elif sf == "has_503":
        items = [d for d in filtered if d["error_503_calls"] > 0]
    else:
        items = filtered

    return {
        "status": "success",
        "summary": summary,
        "available_months": available_months,
        "total_days": len(all_days),
        "filtered_days": len(items),
        "chart_series": chart_series,
        "items": items,
    }


@router.get(
    "/api/rpd/day/{quota_date}",
    tags=["RPD"],
    summary="특정 쿼터 일자의 24시간대별·모델별 RPD 상세 분포 조회",
)
def get_rpd_day_detail_api(quota_date: str) -> Dict[str, Any]:
    try:
        datetime.date.fromisoformat(quota_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="quota_date는 YYYY-MM-DD 형식이어야 합니다.")

    detail = get_rpd_day_detail(quota_date)
    return {"status": "success", **detail}
