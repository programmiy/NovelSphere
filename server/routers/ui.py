from pathlib import Path
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from typing import Optional
from server.settings import settings

router = APIRouter()
templates = Jinja2Templates(directory=settings.templates_dir)
V2_INDEX_PATH = Path(settings.static_dir) / "v2" / "index.html"

@router.get(
    "/book",
    tags=["UI"],
    summary="책 UI 페이지",
    description="책 UI 웹페이지를 렌더링합니다."
)
async def read_book_ui(request: Request):
    return templates.TemplateResponse(request=request, name="book_ui.html")

@router.get(
    "/viewer",
    tags=["UI"],
    summary="뷰어 UI 페이지",
    description="로컬 뷰어 웹페이지를 렌더링합니다."
)
async def read_viewer_ui(request: Request, book: Optional[str] = None):
    return templates.TemplateResponse(request=request, name="viewer.html", context={"book_name": book})

@router.get(
    "/admin",
    tags=["UI"],
    summary="관리자 UI 페이지",
    description="관리자 UI 웹페이지를 렌더링합니다."
)
async def read_admin_ui(request: Request):
    response = templates.TemplateResponse(request=request, name="admin.html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


def _serve_v2_spa():
    if not V2_INDEX_PATH.exists():
        return HTMLResponse(
            content=(
                "<!doctype html><html lang='ko'><body style='background:#060913;color:#e2e8f0;font-family:sans-serif;padding:40px;'>"
                "<h2>LANOVEL Admin V2 번들이 아직 빌드되지 않았습니다.</h2>"
                "<p><code>cd frontend && npm run build</code> 실행 후 다시 접속해주세요.</p>"
                "<p><a href='/admin' style='color:#00f2fe;'>← 기존 V1 관리자(/admin)로 이동</a></p>"
                "</body></html>"
            ),
            status_code=503,
        )
    response = FileResponse(V2_INDEX_PATH, media_type="text/html")
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    return response


@router.get(
    "/v2",
    tags=["UI"],
    summary="관리자 V2 통합 콘솔 (Svelte 5)",
    description="차세대 V2 통합 관리·검수 콘솔 SPA를 서빙합니다."
)
async def read_v2_root():
    return _serve_v2_spa()


@router.get(
    "/v2/{full_path:path}",
    tags=["UI"],
    summary="관리자 V2 SPA 하위 경로",
    description="클라이언트 라우팅(/v2/translations, /v2/analytics 등)에 대해 V2 SPA 엔트리포인트를 서빙합니다."
)
async def read_v2_subpath(full_path: str):
    return _serve_v2_spa()

@router.get(
    "/logs",
    tags=["UI"],
    summary="로그 뷰어 UI 페이지",
    description="로그 뷰어 웹페이지를 렌더링합니다."
)
async def read_logs_ui(request: Request):
    return templates.TemplateResponse(request=request, name="log_viewer.html")

import re

def is_mobile_request(request: Request) -> bool:
    # 1. Query parameter explicit override (?view=mobile or ?view=pc)
    view_param = request.query_params.get("view", "").lower()
    if view_param == "mobile":
        return True
    if view_param == "pc":
        return False

    # 2. User-Agent detection (PC vs Mobile device)
    ua = request.headers.get("user-agent", "")
    is_mobile_device = bool(re.search(r'Mobile|Android|iPhone|iPad|iPod|BlackBerry|IEMobile|Opera Mini', ua, re.I))

    # 3. Cookie override
    cookie_mode = request.cookies.get("lanovel_view_mode", "").lower()
    if cookie_mode == "pc":
        return False
    if cookie_mode == "mobile" and is_mobile_device:
        # Only honor mobile cookie if client is actually a mobile device
        return True

    # 4. PC Desktop is ALWAYS the default unless on mobile device!
    return is_mobile_device

def serve_library_view(request: Request):
    is_mobile = is_mobile_request(request)
    template_name = "library_mobile.html" if is_mobile else "library.html"
    response = templates.TemplateResponse(request=request, name=template_name, context={"is_mobile": is_mobile})
    
    # If explicit view query parameter was passed, persist to cookie
    view_param = request.query_params.get("view", "").lower()
    if view_param in ("mobile", "pc"):
        response.set_cookie(key="lanovel_view_mode", value=view_param, max_age=60*60*24*365)
    elif not is_mobile and request.cookies.get("lanovel_view_mode") == "mobile":
        # If desktop client has leftover mobile cookie, fix it to pc
        response.set_cookie(key="lanovel_view_mode", value="pc", max_age=60*60*24*365)
    return response

@router.get(
    "/library",
    tags=["UI"],
    summary="서재 UI 페이지",
    description="'서재' UI 웹페이지를 렌더링합니다. (루트의 별칭)"
)
async def read_library_ui_alias(request: Request):
    return serve_library_view(request)

@router.get(
    "/m",
    tags=["UI"],
    summary="모바일 전용 서재 UI",
    description="모바일 전용 서재 웹페이지를 렌더링합니다."
)
async def read_mobile_library(request: Request):
    return templates.TemplateResponse(request=request, name="library_mobile.html", context={"is_mobile": True})

@router.get(
    "/",
    tags=["UI"],
    summary="루트 페이지 (서재 UI)",
    description="'서재' UI 웹페이지를 렌더링합니다. 모바일 접속 시 모바일 전용 뷰가 서빙됩니다."
)
async def read_root(request: Request):
    return serve_library_view(request)