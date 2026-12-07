import asyncio
import sqlite3
import os
import json
import re
import requests
import logging
import time
from datetime import datetime
from fastapi import APIRouter, HTTPException, BackgroundTasks
from fastapi.responses import JSONResponse, HTMLResponse, Response
from pydantic import BaseModel
from typing import List, Optional
from urllib.parse import unquote
from fastapi.templating import Jinja2Templates

from server.settings import settings
from server.database import get_sqlite_conn
from server.utils import natural_sort_key
from server.security import is_safe_external_url

router = APIRouter()
logger = logging.getLogger(__name__)

templates = Jinja2Templates(directory=settings.templates_dir)

# Pydantic Models
class PinRequest(BaseModel):
    folderName: str

class FolderCreate(BaseModel):
    folder_name: str

class FolderUpdate(BaseModel):
    new_name: str

class BookTagUpdate(BaseModel):
    tag_ids: List[int]

class BookActivityUpdate(BaseModel):
    last_read_timestamp: Optional[int] = None
    last_read_pid: Optional[str] = None
    last_read_chapter_title: Optional[str] = None
    is_completed: Optional[bool] = None
    is_visible: Optional[bool] = None
    is_bookmarked: Optional[bool] = None
    notes: Optional[str] = None
    summary: Optional[str] = None
    summary_source_url: Optional[str] = None

class BookVisibilityUpdate(BaseModel):
    is_visible: bool

class BookCensoredUpdate(BaseModel):
    is_censored: bool
    source_url: Optional[str] = None

class BookReviewUpdate(BaseModel):
    is_reviewed: bool

class ChapterReviewUpdate(BaseModel):
    url: str
    is_reviewed: bool
    folder_name: Optional[str] = None

class TocUrlItem(BaseModel):
    title: str
    url: str

class TocUrlUpdate(BaseModel):
    urls: List[TocUrlItem]

class CheckUrlsRequest(BaseModel):
    urls: List[str]


class BookWatchUpdate(BaseModel):
    watch_updates: bool
    auto_enqueue: Optional[bool] = None
    overview_url: Optional[str] = None


class WatcherCheckRequest(BaseModel):
    folder_name: Optional[str] = None

from server.services.book_service import get_all_folders, update_book_toc_order
from server.services.reviewed_service import reviewed_service

# Endpoints
@router.put(
    "/api/books/{folder_name}/urls",
    tags=["Books"],
    summary="책 URL 순서 업데이트",
    description="지정된 폴더(책) 내 URL들의 순서를 업데이트하고, 제목을 변경합니다."
)
def update_book_urls_order(folder_name: str, req: TocUrlUpdate):
    decoded_folder_name = unquote(folder_name)
    try:
        urls_dict = [{"url": u.url, "title": u.title} for u in req.urls]
        updated_count = update_book_toc_order(decoded_folder_name, urls_dict)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"데이터베이스 오류: {e}")

    return {"message": f"'{decoded_folder_name}'의 순서 업데이트 완료. 총 {len(req.urls)}개 중 {updated_count}개가 일치했습니다."}

@router.get(
    "/folders",
    tags=["Books"],
    summary="모든 폴더(책) 목록 조회",
    description="모든 폴더(책) 목록과 각 폴더의 고정 상태, 태그, 활동 정보를 조회합니다. include_hidden=True 지정 시 숨김 처리된 책도 포함합니다."
)
def get_folders(include_hidden: bool = False):
    sorted_folders = get_all_folders(include_hidden=include_hidden)
    
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=sorted_folders, headers=headers)

@router.get(
    "/api/books",
    tags=["Books"],
    summary="모든 책 목록 조회 (폴더와 동일)",
    description="모든 책 목록을 조회합니다. 이는 /folders 엔드포인트와 동일한 기능을 제공합니다."
)
def get_books(include_hidden: bool = False):
    return get_folders(include_hidden=include_hidden)

@router.post(
    "/api/folders",
    tags=["Books"],
    summary="새 폴더(책) 생성",
    description="새로운 폴더(책)를 생성합니다."
)
def create_folder(req: FolderCreate):
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO book_activity (folderName) VALUES (?)", (req.folder_name,))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        return {"message": f"폴더 ''{req.folder_name}''가 이미 존재합니다."}
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"데이터베이스 오류: {e}")
    finally:
        conn.close()
    return {"message": f"폴더 ''{req.folder_name}''가 생성되었습니다."}

@router.put(
    "/api/folders/{folder_name}",
    tags=["Books"],
    summary="폴더(책) 이름 변경",
    description="기존 폴더(책)의 이름을 변경합니다."
)
def update_folder_name(folder_name: str, req: FolderUpdate):
    old_name = unquote(folder_name)
    new_name = req.new_name

    if not new_name or old_name == new_name:
        raise HTTPException(status_code=400, detail="잘못된 폴더 이름입니다.")

    conn = get_sqlite_conn()
    cursor = conn.cursor()

    try:
        cursor.execute("SELECT 1 FROM translations WHERE folderName = ? LIMIT 1", (new_name,))
        if cursor.fetchone():
            raise HTTPException(status_code=409, detail=f"폴더 '{new_name}'이(가) 이미 존재합니다.")
        cursor.execute("SELECT 1 FROM book_activity WHERE folderName = ? LIMIT 1", (new_name,))
        if cursor.fetchone():
            raise HTTPException(status_code=409, detail=f"폴더 '{new_name}'이(가) 이미 존재합니다.")

        try:
            now_ts = int(time.time())
        except Exception:
            now_ts = int(datetime.utcnow().timestamp())
        cursor.execute("UPDATE translations SET folderName = ?, updated_at = ? WHERE folderName = ?", (new_name, now_ts, old_name))
        cursor.execute("UPDATE book_activity SET folderName = ? WHERE folderName = ?", (new_name, old_name))
        cursor.execute("UPDATE pinned_books SET folderName = ? WHERE folderName = ?", (new_name, old_name))
        cursor.execute("UPDATE book_tags SET book_folderName = ? WHERE book_folderName = ?", (new_name, old_name))
        try:
            cursor.execute(
                "UPDATE novel_illustrations SET book_name = ?, updated_at = ? WHERE book_name = ?",
                (new_name, now_ts, old_name),
            )
        except Exception as ie:
            logger.debug(f"Skip novel_illustrations rename update: {ie}")

        try:
            cursor.execute(
                "UPDATE manual_translation_novels SET folderName = ? WHERE folderName = ?",
                (new_name, old_name),
            )
        except Exception as me:
            logger.debug(f"Skip manual_translation_novels rename update: {me}")

        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"데이터베이스 오류: {e}")
    finally:
        conn.close()

    return {"message": f"폴더 이름이 '{old_name}'에서 '{new_name}'(으)로 변경되었습니다."}


@router.delete(
    "/api/folders/{folder_name:path}",
    tags=["Books"],
    summary="폴더(책) 삭제",
    description="지정된 폴더(책)와 관련 메타데이터를 삭제합니다. 기본값(mode=empty_only)은 빈 폴더만 삭제하며, 내부 번역까지 삭제하려면 mode=delete_all(또는 delete_translations=true), 미분류로 전환하려면 mode=unclassify를 지정합니다."
)
def delete_folder(
    folder_name: str,
    mode: str = "empty_only",
    delete_translations: bool = False,
):
    decoded_name = unquote(folder_name)
    if not decoded_name or not decoded_name.strip():
        raise HTTPException(status_code=400, detail="잘못된 폴더 이름입니다.")
    if decoded_name.strip() == "미분류":
        raise HTTPException(status_code=400, detail="특수 폴더('미분류')는 삭제할 수 없습니다.")

    effective_mode = "delete_all" if delete_translations else (mode or "empty_only").strip().lower()
    if effective_mode not in ("empty_only", "unclassify", "delete_all"):
        raise HTTPException(
            status_code=400,
            detail="지원하지 않는 삭제 모드입니다. (empty_only, unclassify, delete_all)",
        )

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    illust_rel_paths: List[str] = []
    deleted_translations = 0
    unclassified_count = 0

    try:
        exists = False
        for check_sql in (
            "SELECT 1 FROM translations WHERE folderName = ? LIMIT 1",
            "SELECT 1 FROM book_activity WHERE folderName = ? LIMIT 1",
            "SELECT 1 FROM pinned_books WHERE folderName = ? LIMIT 1",
            "SELECT 1 FROM book_tags WHERE book_folderName = ? LIMIT 1",
            "SELECT 1 FROM manual_translation_novels WHERE folderName = ? LIMIT 1",
            "SELECT 1 FROM novel_separator_settings WHERE novel_title = ? LIMIT 1",
            "SELECT 1 FROM novel_illustrations WHERE book_name = ? LIMIT 1",
            "SELECT 1 FROM sentence_highlights WHERE book_name = ? LIMIT 1",
        ):
            try:
                cursor.execute(check_sql, (decoded_name,))
                if cursor.fetchone():
                    exists = True
                    break
            except sqlite3.OperationalError:
                continue

        if not exists:
            raise HTTPException(status_code=404, detail=f"폴더 '{decoded_name}'을(를) 찾을 수 없습니다.")

        if reviewed_service.is_book_reviewed(decoded_name):
            raise HTTPException(
                status_code=403,
                detail=f"검수 완료된 작품('{decoded_name}')은 삭제할 수 없습니다. 삭제를 원하시면 먼저 검수완료를 해제해주세요.",
            )

        cursor.execute(
            "SELECT DISTINCT url FROM translations WHERE folderName = ? AND url IS NOT NULL",
            (decoded_name,),
        )
        for row in cursor.fetchall():
            if row and row[0] and reviewed_service.is_chapter_reviewed(row[0], decoded_name):
                raise HTTPException(
                    status_code=403,
                    detail=f"검수 완료된 회차({row[0]})가 포함된 폴더는 삭제할 수 없습니다. 삭제를 원하시면 먼저 검수완료를 해제해주세요.",
                )

        cursor.execute(
            """
            SELECT COUNT(*), COUNT(DISTINCT CASE WHEN url IS NOT NULL AND url != '' THEN url END)
            FROM translations
            WHERE folderName = ?
            """,
            (decoded_name,),
        )
        count_row = cursor.fetchone()
        translation_count = int((count_row[0] if count_row else 0) or 0)
        episode_count = int((count_row[1] if count_row else 0) or 0)

        if translation_count > 0 and effective_mode == "empty_only":
            raise HTTPException(
                status_code=409,
                detail=f"폴더 '{decoded_name}'에 {episode_count}개 회차({translation_count}개 단락)가 남아 있습니다. 내부 번역까지 함께 삭제하려면 mode=delete_all을 지정하세요.",
            )

        try:
            now_ts = int(time.time())
        except Exception:
            now_ts = int(datetime.utcnow().timestamp())

        if translation_count > 0:
            if effective_mode == "unclassify":
                cursor.execute(
                    "UPDATE translations SET folderName = NULL, updated_at = ? WHERE folderName = ?",
                    (now_ts, decoded_name),
                )
                unclassified_count = cursor.rowcount
            elif effective_mode == "delete_all":
                for cleanup_sql in (
                    "DELETE FROM cleanup_queued_items WHERE translation_id IN (SELECT id FROM translations WHERE folderName = ?)",
                    "DELETE FROM ai_review_queue WHERE translation_id IN (SELECT id FROM translations WHERE folderName = ?)",
                    "DELETE FROM abnormal_whitelist WHERE translation_id IN (SELECT id FROM translations WHERE folderName = ?)",
                ):
                    try:
                        cursor.execute(cleanup_sql, (decoded_name,))
                    except sqlite3.OperationalError:
                        pass

                cursor.execute("DELETE FROM translations WHERE folderName = ?", (decoded_name,))
                deleted_translations = cursor.rowcount

        cursor.execute("DELETE FROM book_activity WHERE folderName = ?", (decoded_name,))
        cursor.execute("DELETE FROM pinned_books WHERE folderName = ?", (decoded_name,))
        cursor.execute("DELETE FROM book_tags WHERE book_folderName = ?", (decoded_name,))

        for opt_sql in (
            "DELETE FROM manual_translation_novels WHERE folderName = ?",
            "DELETE FROM novel_separator_settings WHERE novel_title = ?",
            "DELETE FROM sentence_highlights WHERE book_name = ?",
            "DELETE FROM remote_toc_snapshots WHERE folder_name = ?",
        ):
            try:
                cursor.execute(opt_sql, (decoded_name,))
            except sqlite3.OperationalError:
                pass

        if effective_mode == "unclassify":
            try:
                cursor.execute(
                    "UPDATE novel_illustrations SET book_name = '미분류', updated_at = ? WHERE book_name = ?",
                    (now_ts, decoded_name),
                )
            except sqlite3.OperationalError:
                pass
        else:
            try:
                cursor.execute(
                    "SELECT file_rel_path FROM novel_illustrations WHERE book_name = ?",
                    (decoded_name,),
                )
                illust_rel_paths = [r[0] for r in cursor.fetchall() if r and r[0]]
                cursor.execute("DELETE FROM novel_illustrations WHERE book_name = ?", (decoded_name,))
            except sqlite3.OperationalError:
                illust_rel_paths = []

        for nw_sql in (
            "UPDATE novel_works SET matched_folder = NULL WHERE matched_folder = ?",
            "UPDATE novel_works SET custom_folder_name = NULL WHERE custom_folder_name = ?",
        ):
            try:
                cursor.execute(nw_sql, (decoded_name,))
            except sqlite3.OperationalError:
                pass

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS deleted_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entity_type TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                parent_scope TEXT,
                deleted_at INTEGER NOT NULL
            )
        """)
        cursor.execute(
            """
            INSERT INTO deleted_records (entity_type, entity_id, parent_scope, deleted_at)
            VALUES (?, ?, NULL, ?)
            """,
            ("novel", decoded_name, now_ts),
        )

        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"데이터베이스 오류: {e}")
    finally:
        conn.close()

    if illust_rel_paths:
        from server.services.illustration_service import delete_stored_file
        for rel_path in illust_rel_paths:
            delete_stored_file(rel_path)

    if deleted_translations > 0:
        from server.backup_utils import record_legitimate_deletion
        from server.quota import invalidate_quota_cache
        record_legitimate_deletion(deleted_translations, reason=f"delete_folder_{decoded_name}")
        invalidate_quota_cache()

    if effective_mode == "unclassify":
        msg = f"폴더 '{decoded_name}'이(가) 삭제되었고 {unclassified_count}개 단락이 미분류로 이동되었습니다."
    elif effective_mode == "delete_all":
        msg = f"폴더 '{decoded_name}'과(와) 번역 {deleted_translations}개 단락이 삭제되었습니다."
    else:
        msg = f"빈 폴더 '{decoded_name}'이(가) 삭제되었습니다."

    return {
        "success": True,
        "folder_name": decoded_name,
        "mode": effective_mode,
        "deleted_translations": deleted_translations,
        "unclassified_translations": unclassified_count,
        "deleted_illustrations": len(illust_rel_paths),
        "message": msg,
    }

@router.post(
    "/api/books/pin",
    tags=["Books"],
    summary="책 고정/고정 해제",
    description="지정된 책(폴더)을 고정하거나 고정을 해제합니다."
)
def toggle_pin_book(req: PinRequest):
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT folderName FROM pinned_books WHERE folderName = ?", (req.folderName,))
    is_pinned = cursor.fetchone()
    if is_pinned:
        cursor.execute("DELETE FROM pinned_books WHERE folderName = ?", (req.folderName,))
        message = f"'{req.folderName}' 책 고정을 해제했습니다."
    else:
        cursor.execute("INSERT INTO pinned_books (folderName) VALUES (?)", (req.folderName,))
        message = f"'{req.folderName}' 책을 고정했습니다."
    conn.commit()
    conn.close()
    return {"message": message}

@router.get(
    "/api/books/{folder_name}/urls",
    tags=["Books"],
    summary="책의 URL 목록 조회",
    description="지정된 폴더(책)에 속한 URL 목록을 조회합니다."
)
def get_book_urls(folder_name: str):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    folder_clause = "folderName IS NULL" if decoded_folder_name == "미분류" else "folderName = ?"
    params = [] if decoded_folder_name == "미분류" else [decoded_folder_name]

    query = f"""
        SELECT 
            url, 
            COALESCE(
                (SELECT t2.title FROM translations t2 
                 WHERE t2.url = t1.url AND ({folder_clause}) AND t2.title IS NOT NULL AND t2.title != ''
                 ORDER BY t2.timestamp DESC LIMIT 1),
                title,
                url
            ) as title,
            COUNT(*) as count, 
            MIN(toc_sort_order) as toc_sort_order,
            MIN(id) as min_id
        FROM translations t1
        WHERE {folder_clause}
        GROUP BY url
    """

    cursor.execute(query, tuple(params + params))
    urls = cursor.fetchall()

    illu_counts = {}
    try:
        cursor.execute(
            "SELECT chapter_url, COUNT(*) as cnt FROM novel_illustrations WHERE book_name = ? GROUP BY chapter_url",
            (decoded_folder_name,),
        )
        for row in cursor.fetchall():
            ch_key = (row.get('chapter_url') or '').rstrip('/')
            if ch_key:
                illu_counts[ch_key] = illu_counts.get(ch_key, 0) + (row.get('cnt') or 0)
    except Exception:
        illu_counts = {}

    conn.close()

    # 각 회차의 검수완료(잠금) 여부 및 삽화 건수 주입
    for u in urls:
        u['is_reviewed'] = reviewed_service.is_chapter_reviewed(u.get('url'), decoded_folder_name)
        u['illustration_count'] = illu_counts.get((u.get('url') or '').rstrip('/'), 0)

    # 자연 정렬: toc_sort_order 우선, 없으면 min_id 우선, 그 다음 URL 및 제목 자연 정렬 (001 -> 002 -> 010 -> 100)
    urls.sort(key=lambda x: (
        x.get('toc_sort_order') is None,
        x.get('toc_sort_order') if x.get('toc_sort_order') is not None else 0,
        x.get('min_id', 0),
        natural_sort_key(x.get('url') or ''),
        natural_sort_key(x.get('title') or '')
    ))
    
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=urls, headers=headers)

@router.get(
    "/api/books/{folder_name}/chapters",
    tags=["Books"],
    summary="책의 챕터 목록 조회",
    description="지정된 폴더(책)에 속한 챕터(제목) 목록을 조회합니다."
)
def get_book_chapters(folder_name: str):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    folder_clause = "folderName IS NULL" if decoded_folder_name == "미분류" else "folderName = ?"
    params = [] if decoded_folder_name == "미분류" else [decoded_folder_name]

    # 관리자 페이지와 동일하게: URL(회차) 기준으로 그룹화하여 챕터 목록을 구성
    # URL 내 단락별 제목 불일치가 있더라도 단일 회차로 병합되며 최신 제목을 대표 제목으로 사용
    query = f"""
        SELECT 
            COALESCE(url, title) as chapter_key,
            url,
            COALESCE(
                (SELECT t2.title FROM translations t2 
                 WHERE t2.url = t1.url AND ({folder_clause}) AND t2.title IS NOT NULL AND t2.title != ''
                 ORDER BY t2.timestamp DESC LIMIT 1),
                title,
                url
            ) as title,
            MIN(COALESCE(toc_sort_order, 999999)) as sort_order,
            MIN(id) as min_id,
            MIN(url) as min_url
        FROM translations t1
        WHERE {folder_clause} AND (title IS NOT NULL OR url IS NOT NULL)
        GROUP BY COALESCE(url, title)
    """

    cursor.execute(query, tuple(params + params))
    rows = cursor.fetchall()
    conn.close()

    # 자연 정렬: toc_sort_order 우선, 없으면 min_id 우선, 그 다음 URL 및 제목 자연 정렬 (001 -> 002 -> 010 -> 100)
    def chapter_sort_key(row):
        sort_order = row.get('sort_order')
        has_valid_toc = sort_order is not None and sort_order < 999999
        return (
            not has_valid_toc,
            sort_order if has_valid_toc else 0,
            row.get('min_id', 0),
            natural_sort_key(row.get('min_url') or ''),
            natural_sort_key(row.get('title') or '')
        )

    rows.sort(key=chapter_sort_key)
    chapters = [row['title'] for row in rows if row.get('title')]

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=chapters, headers=headers)

@router.get(
    "/api/books/{folder_name}/chapter",
    tags=["Books"],
    summary="특정 챕터 내용 조회",
    description="지정된 폴더(책)의 특정 챕터 내용을 조회합니다."
)
def get_chapter_content(folder_name: str, title: str, url: Optional[str] = None):
    decoded_folder_name = unquote(folder_name)
    decoded_title = unquote(title) if title else ""
    decoded_url = unquote(url) if url else None
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    order_by_clause = "ORDER BY CASE WHEN lower(pid) LIKE 'p%' OR lower(pid) LIKE 'l%' THEN CAST(SUBSTR(pid, 2) AS INTEGER) ELSE 999999 END ASC, timestamp ASC"
    folder_filter = "folderName IS NULL" if decoded_folder_name == "미분류" else "folderName = ?"
    folder_params = [] if decoded_folder_name == "미분류" else [decoded_folder_name]

    # 관리자 페이지와 데이터 불러오기 일치화:
    # URL이 직접 지정되었거나, title을 통해 해당 회차의 URL을 조회하여 해당 URL의 모든 단락을 함께 불러옴
    matched_urls = []
    if decoded_url:
        matched_urls = [decoded_url]
    elif decoded_title:
        cursor.execute(
            f"SELECT DISTINCT url FROM translations WHERE {folder_filter} AND title = ? AND url IS NOT NULL AND url != ''",
            tuple(folder_params + [decoded_title])
        )
        matched_urls = [row['url'] for row in cursor.fetchall() if row['url']]

    if matched_urls:
        placeholders = ', '.join(['?'] * len(matched_urls))
        query = f"SELECT * FROM translations WHERE {folder_filter} AND (url IN ({placeholders}) OR title = ?) {order_by_clause}"
        params = folder_params + matched_urls + [decoded_title]
    else:
        query = f"SELECT * FROM translations WHERE {folder_filter} AND title = ? {order_by_clause}"
        params = folder_params + [decoded_title]

    cursor.execute(query, tuple(params))
    content = cursor.fetchall()
    conn.close()

    # 단락 항목들에 해당 회차의 검수완료 여부 주입
    for item in content:
        item['is_reviewed'] = reviewed_service.is_chapter_reviewed(item.get('url'), decoded_folder_name)

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=content, headers=headers)

@router.get(
    "/api/books/{folder_name}/export",
    tags=["Books"],
    summary="책을 HTML로 내보내기",
    description="지정된 폴더(책)의 내용을 HTML 파일로 내보냅니다."
)
async def export_book_as_html(folder_name: str):
    decoded_folder_name = unquote(folder_name)
    
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    order_by_clause = "ORDER BY CASE WHEN lower(pid) LIKE 'p%' OR lower(pid) LIKE 'l%' THEN CAST(SUBSTR(pid, 2) AS INTEGER) ELSE 999999 END ASC, timestamp ASC"
    
    query = f"SELECT * FROM translations WHERE folderName = ? {order_by_clause}"
    params = [decoded_folder_name]
    if decoded_folder_name == "미분류":
        query = f"SELECT * FROM translations WHERE folderName IS NULL {order_by_clause}"
        params = []

    cursor.execute(query, tuple(params))
    book_data = cursor.fetchall()
    conn.close()

    if not book_data:
        raise HTTPException(status_code=404, detail="Book not found or has no content.")

    try:
        with open(os.path.join(settings.static_dir, "viewer.css"), "r", encoding="utf-8") as f:
            viewer_css = f.read()
        with open(os.path.join(settings.static_dir, "viewer.js"), "r", encoding="utf-8") as f:
            viewer_js = f.read()
    except FileNotFoundError:
        raise HTTPException(status_code=500, detail="Viewer assets (CSS/JS) not found.")

    raw_json = json.dumps(book_data, ensure_ascii=False)
    safe_json = raw_json.replace("</", "<\\/")
    template_context = {
        "request": None,
        "book_name": decoded_folder_name,
        "viewer_css": viewer_css,
        "book_data_json": safe_json,
        "viewer_js": viewer_js
    }
    
    html_content = templates.get_template("export_template.html").render(template_context)
    
    safe_filename = "".join(c for c in decoded_folder_name if c.isalnum() or c in (' ', '_')).rstrip()
    headers = {
        'Content-Disposition': f'attachment; filename="{safe_filename}.html"'
    }
    return HTMLResponse(content=html_content, headers=headers)


@router.get(
    "/api/books/{folder_name}/export/epub",
    tags=["Books"],
    summary="책을 표준 EPUB 3.0으로 내보내기",
    description="루비/방점, 본문 인라인 삽화, 상태창 HUD 카드, 표지를 통합한 EPUB 3.0 전자책 파일을 생성하여 반환합니다."
)
async def export_book_as_epub(
    folder_name: str,
    start_ep: Optional[int] = None,
    end_ep: Optional[int] = None,
    include_illustrations: bool = True,
    include_original: bool = False,
    format_status_hud: bool = True,
):
    from urllib.parse import quote
    from server.services.epub_builder_service import build_epub_bytes

    decoded_folder_name = unquote(folder_name)
    try:
        epub_bytes, filename = await asyncio.to_thread(
            build_epub_bytes,
            decoded_folder_name,
            start_ep=start_ep,
            end_ep=end_ep,
            include_illustrations=include_illustrations,
            include_original=include_original,
            format_status_hud=format_status_hud,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"EPUB 생성 중 오류: {e}")

    ascii_fallback = "".join(c for c in filename if ord(c) < 128 and (c.isalnum() or c in (' ', '_', '-', '.'))).strip()
    if not ascii_fallback or not ascii_fallback.lower().endswith(".epub"):
        ascii_fallback = "lanovel_book.epub"
    encoded_name = quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_name}"
    }
    return Response(content=epub_bytes, media_type="application/epub+zip", headers=headers)


@router.get(
    "/api/books/{folder_name}/status-snapshots",
    tags=["Books"],
    summary="스포일러-제로 상태창 스냅샷 및 스탯 Diff 조회",
    description="지정된 회차 이하(up_to_url/up_to_title)까지만 스캔해 동일 개체의 직전 상태창 대비 증감 Diff를 반환합니다."
)
async def get_book_status_snapshots_api(
    folder_name: str,
    up_to_url: Optional[str] = None,
    up_to_title: Optional[str] = None,
    chapter_only: bool = True,
):
    from server.services.status_window_service import get_book_status_snapshots

    decoded_folder_name = unquote(folder_name)
    decoded_url = unquote(up_to_url) if up_to_url else None
    decoded_title = unquote(up_to_title) if up_to_title else None

    data = await asyncio.to_thread(
        get_book_status_snapshots,
        decoded_folder_name,
        up_to_url=decoded_url,
        up_to_title=decoded_title,
        chapter_only=chapter_only,
    )
    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=data, headers=headers)

@router.put(
    "/api/books/{folder_name}/tags",
    tags=["Books"],
    summary="책 태그 업데이트",
    description="지정된 폴더(책)의 태그를 업데이트합니다."
)
def update_book_tags(folder_name: str, req: BookTagUpdate):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM book_tags WHERE book_folderName = ?", (decoded_folder_name,))
        if req.tag_ids:
            values = [(decoded_folder_name, tag_id) for tag_id in req.tag_ids]
            cursor.executemany("INSERT INTO book_tags (book_folderName, tag_id) VALUES (?, ?)", values)
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Database error: {e}")
    finally:
        conn.close()
    return {"message": f"Tags for '{decoded_folder_name}' updated successfully."}

@router.put(
    "/api/books/{folder_name}/activity",
    tags=["Books"],
    summary="책 활동 정보 업데이트",
    description="지정된 폴더(책)의 마지막 읽은 시간, PID, 북마크 여부, 완료 여부, 노출 여부, 노트, 요약 등 활동 정보를 업데이트합니다."
)
def update_book_activity(folder_name: str, req: BookActivityUpdate):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM book_activity WHERE folderName = ?", (decoded_folder_name,))
    activity = cursor.fetchone()
    if not activity:
        activity = {'folderName': decoded_folder_name, 'is_visible': 1}
    if hasattr(req, "model_dump"):
        update_data = req.model_dump(exclude_unset=True)
    else:
        update_data = req.dict(exclude_unset=True)
    activity.update(update_data)
    is_bookmarked_int = 1 if activity.get('is_bookmarked') else 0
    is_completed_int = 1 if activity.get('is_completed') else 0
    
    # is_visible: 명시적으로 False/0인 경우 0, 그 외(None 등)는 기존 값 또는 기본 1
    raw_visible = activity.get('is_visible')
    if raw_visible is not None:
        is_visible_int = 0 if not raw_visible else 1
    else:
        is_visible_int = 1

    cursor.execute("""
        INSERT INTO book_activity (
            folderName, last_read_timestamp, last_read_pid, last_read_chapter_title, 
            is_completed, is_visible, is_bookmarked, notes, summary, summary_source_url
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(folderName) DO UPDATE SET
            last_read_timestamp = excluded.last_read_timestamp,
            last_read_pid = excluded.last_read_pid,
            last_read_chapter_title = excluded.last_read_chapter_title,
            is_completed = excluded.is_completed,
            is_visible = excluded.is_visible,
            is_bookmarked = excluded.is_bookmarked,
            notes = excluded.notes,
            summary = excluded.summary,
            summary_source_url = excluded.summary_source_url
    """, (
        decoded_folder_name, 
        activity.get('last_read_timestamp'), 
        activity.get('last_read_pid'), 
        activity.get('last_read_chapter_title'),
        is_completed_int,
        is_visible_int,
        is_bookmarked_int, 
        activity.get('notes'), 
        activity.get('summary'), 
        activity.get('summary_source_url')
    ))
    conn.commit()
    conn.close()
    activity['is_completed'] = is_completed_int
    activity['is_visible'] = is_visible_int
    activity['is_bookmarked'] = is_bookmarked_int
    return {"message": f"Activity for '{decoded_folder_name}' updated.", "activity": activity}

@router.put(
    "/api/books/{folder_name}/visibility",
    tags=["Books"],
    summary="책 숨김/표시 상태 업데이트",
    description="지정된 폴더(책)의 is_visible 상태를 변경하여 서재 및 목록에서 숨기거나 다시 표시합니다."
)
def update_book_visibility(folder_name: str, req: BookVisibilityUpdate):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT * FROM book_activity WHERE folderName = ?", (decoded_folder_name,))
        activity = cursor.fetchone()
        is_visible_int = 1 if req.is_visible else 0
        if activity:
            cursor.execute("UPDATE book_activity SET is_visible = ? WHERE folderName = ?", (is_visible_int, decoded_folder_name))
        else:
            cursor.execute("INSERT INTO book_activity (folderName, is_visible) VALUES (?, ?)", (decoded_folder_name, is_visible_int))
        conn.commit()
    finally:
        conn.close()
    return {"message": f"'{decoded_folder_name}'의 표시 상태가 변경되었습니다.", "is_visible": req.is_visible}

@router.put(
    "/api/books/{folder_name}/censored",
    tags=["Books"],
    summary="책 검열 소설(별도 서재) 분류 상태 업데이트",
    description="지정된 폴더(책)를 검열/수동 번역 레지스트리(manual_translation_novels)에 등록하거나 해제합니다."
)
def update_book_censored_status(folder_name: str, req: BookCensoredUpdate):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        now_ts = int(time.time())
        if req.is_censored:
            cursor.execute(
                "SELECT id, source_url FROM manual_translation_novels WHERE folderName = ?",
                (decoded_folder_name,),
            )
            existing = cursor.fetchone()
            if not existing:
                source_url = (req.source_url or "").strip() or None
                if not source_url:
                    cursor.execute(
                        "SELECT summary_source_url FROM book_activity WHERE folderName = ?",
                        (decoded_folder_name,),
                    )
                    act_row = cursor.fetchone()
                    if act_row and act_row.get("summary_source_url"):
                        source_url = act_row["summary_source_url"]
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO manual_translation_novels
                        (folderName, source_url, created_at, is_completed)
                    VALUES (?, ?, ?, 0)
                    """,
                    (decoded_folder_name, source_url, now_ts),
                )
            elif req.source_url and not existing.get("source_url"):
                cursor.execute(
                    "UPDATE manual_translation_novels SET source_url = ? WHERE folderName = ?",
                    (req.source_url.strip(), decoded_folder_name),
                )
        else:
            cursor.execute(
                "DELETE FROM manual_translation_novels WHERE folderName = ?",
                (decoded_folder_name,),
            )
        conn.commit()
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"데이터베이스 오류: {e}")
    finally:
        conn.close()

    return {
        "success": True,
        "folder_name": decoded_folder_name,
        "is_censored": req.is_censored,
        "message": (
            f"'{decoded_folder_name}' 소설이 검열 서재로 분류되었습니다."
            if req.is_censored
            else f"'{decoded_folder_name}' 소설이 일반 서재로 복원되었습니다."
        ),
    }

@router.get(
    "/api/books/{folder_name}/activity",
    tags=["Books"],
    summary="책 활동 정보 조회",
    description="지정된 폴더(책)의 활동 정보를 조회합니다."
)
def get_book_activity(folder_name: str):
    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM book_activity WHERE folderName = ?", (decoded_folder_name,))
    activity = cursor.fetchone()

    # last_read_chapter_title이 DB에 비어있을 때만 pid 기반 보조 조회 (기존 챕터 타이틀 오염 방지)
    if activity and not activity.get('last_read_chapter_title') and activity.get('last_read_pid'):
        cursor.execute("SELECT title FROM translations WHERE folderName = ? AND pid = ? LIMIT 1", (decoded_folder_name, activity['last_read_pid']))
        title_result = cursor.fetchone()
        if title_result and title_result.get('title'):
            activity['last_read_chapter_title'] = title_result['title']

    conn.close()
    if not activity:
        return {"folderName": decoded_folder_name, "last_read_pid": None}
    return activity

def _crawl_and_update_summary_worker(folder_name: str, url: str):
    # This function is not an endpoint, but a helper for an endpoint.
    # It's kept here as it's tightly coupled with the crawl-summary endpoint.
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        }
        # NovelUp: 에피소드 URL일 경우 작품 목차 URL로 변환하여 완전한 줄거리 원문 요청
        target_url = url
        if "novelup.plus" in url:
            nup_match = re.search(r'https?://novelup\.plus/story/(\d+)', url)
            if nup_match:
                target_url = f"https://novelup.plus/story/{nup_match.group(1)}"
        elif "alphapolis.co.jp" in url:
            alpha_match = re.search(r'alphapolis\.co\.jp/novel/(\d+/\d+)', url)
            if alpha_match:
                target_url = f"https://www.alphapolis.co.jp/novel/{alpha_match.group(1)}"

        if not is_safe_external_url(target_url):
            logger.warning(f"[줄거리 수집 차단] 안전하지 않거나 내부망 URL입니다: '{folder_name}' ({target_url})")
            return False

        with requests.Session() as s:
            s.headers.update(headers)
            if "novel18.syosetu.com" in target_url:
                s.cookies.set("over18", "yes", domain=".syosetu.com")
            response = s.get(target_url, timeout=15)
        response.raise_for_status()
        html_content = response.text

        summary = None
        # 1. Syosetu (novel_ex) 줄거리 원문 추출 (축약/요약 없이 원문 그대로 보존)
        summary_match = re.search(r'<div id="novel_ex">(.*?)</div>', html_content, re.DOTALL)
        if summary_match:
            summary_html = summary_match.group(1).strip()
            summary = summary_html.replace('<br />', '\n').replace('<br>', '\n').replace('<br/>', '\n')
            summary = re.sub(r'<.*?>', '', summary).strip()
        
        # 2. Kakuyomu 줄거리 원문 추출
        if not summary:
            kakuyomu_match = re.search(r'<div[^>]*class="[^"]*WorkIntroductionText[^"]*"[^>]*>(.*?)</div>', html_content, re.DOTALL)
            if kakuyomu_match:
                k_html = kakuyomu_match.group(1).strip()
                summary = k_html.replace('<br />', '\n').replace('<br>', '\n').replace('<br/>', '\n')
                summary = re.sub(r'<.*?>', '', summary).strip()

        # 3. NovelUp 줄거리 원문 추출 (.novel_synopsis)
        if not summary:
            novelup_match = re.search(r'<div[^>]*class="[^"]*novel_synopsis[^"]*"[^>]*>(.*?)</div>', html_content, re.DOTALL)
            if novelup_match:
                n_html = novelup_match.group(1).strip()
                summary = n_html.replace('<br />', '\n').replace('<br>', '\n').replace('<br/>', '\n')
                summary = re.sub(r'<.*?>', '', summary).strip()

        # 4. Alphapolis 줄거리 원문 추출 (.p-content-info__abstract, .abstract)
        if not summary:
            alpha_match = re.search(
                r'<div[^>]*class="[^"]*(?:p-content-info__abstract|abstract)[^"]*"[^>]*>(.*?)</div>',
                html_content,
                re.DOTALL,
            )
            if alpha_match:
                a_html = alpha_match.group(1).strip()
                summary = a_html.replace('<br />', '\n').replace('<br>', '\n').replace('<br/>', '\n')
                summary = re.sub(r'<.*?>', '', summary).strip()

        # 5. Meta description 폴백
        if not summary:
            meta_match = re.search(r'<meta\s+name=["\']description["\']\s+content=["\'](.*?)["\']', html_content, re.IGNORECASE)
            if meta_match:
                summary = meta_match.group(1).strip()

        if summary:
            conn = get_sqlite_conn()
            cursor = conn.cursor()
            cursor.execute("""INSERT INTO book_activity (folderName, summary) VALUES (?, ?) ON CONFLICT(folderName) DO UPDATE SET summary = excluded.summary;""", (folder_name, summary))
            conn.commit()
            conn.close()
            logger.info(f"[줄거리 수집 성공] '{folder_name}' ({url}) - {len(summary)}자 원문 저장 완료")
            return True
        else:
            logger.warning(f"[줄거리 수집 실패] 본문에서 줄거리를 찾을 수 없습니다: '{folder_name}' ({url})")
            return False

    except requests.exceptions.RequestException as e:
        logger.error(f"[줄거리 수집 네트워크 오류] '{folder_name}' ({url}): {e}")
        return False
    except Exception as e:
        logger.error(f"[줄거리 수집 예외 발생] '{folder_name}' ({url}): {e}", exc_info=True)
        return False

@router.post(
    "/api/books/{folder_name}/crawl-summary",
    tags=["Books"],
    summary="책 요약 정보 크롤링 시작",
    description="지정된 폴더(책)의 요약 정보를 백그라운드에서 크롤링합니다."
)
async def crawl_summary_endpoint(folder_name: str, background_tasks: BackgroundTasks):
    decoded_folder_name = unquote(folder_name)

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT summary_source_url FROM book_activity WHERE folderName = ?", (decoded_folder_name,))
    result = cursor.fetchone()
    conn.close()

    if not result or not result[0]:
        raise HTTPException(status_code=404, detail="Summary source URL is not set for this book.")

    source_url = result[0]
    
    background_tasks.add_task(_crawl_and_update_summary_worker, decoded_folder_name, source_url)
    
    return {"message": "Summary crawling started in the background."}

@router.post(
    "/api/check_translated_urls",
    tags=["Books"],
    summary="URL 목록의 번역 여부 배치 확인",
    description="주어진 URL 목록 중 번역 DB에 데이터가 존재하는 URL들을 일괄 조회합니다."
)
def check_translated_urls(req: CheckUrlsRequest):
    if not req.urls:
        return {"translated_urls": []}
    
    # URL 정규화 (해시 제거, 슬래시 양방향 및 상대 경로/절대 경로 상호 매칭 준비)
    normalized_map = {}
    for raw_url in req.urls:
        if not raw_url:
            continue
        clean = raw_url.split('#')[0].strip()
        stripped = clean.rstrip('/')
        normalized_map[stripped] = raw_url
        normalized_map[stripped + '/'] = raw_url
        if '://' in clean:
            after_proto = clean.split('://', 1)[1]
            if '/' in after_proto:
                path_part = '/' + after_proto.split('/', 1)[1]
                path_stripped = path_part.rstrip('/')
                normalized_map[path_stripped] = raw_url
                normalized_map[path_stripped + '/'] = raw_url

    lookup_keys = list(normalized_map.keys())
    if not lookup_keys:
        return {"translated_urls": []}

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    
    translated_urls = set()
    chunk_size = 900
    for i in range(0, len(lookup_keys), chunk_size):
        chunk = lookup_keys[i:i + chunk_size]
        placeholders = ','.join(['?'] * len(chunk))
        cursor.execute(f"SELECT DISTINCT url FROM translations WHERE url IN ({placeholders})", chunk)
        for row in cursor.fetchall():
            if row[0]:
                val = str(row[0]).strip()
                val_stripped = val.rstrip('/')
                orig = (
                    normalized_map.get(val) or
                    normalized_map.get(val_stripped) or
                    normalized_map.get(val_stripped + '/')
                )
                if not orig and '://' in val:
                    after_p = val.split('://', 1)[1]
                    if '/' in after_p:
                        pp = ('/' + after_p.split('/', 1)[1]).rstrip('/')
                        orig = normalized_map.get(pp) or normalized_map.get(pp + '/')
                if orig:
                    translated_urls.add(orig)

    conn.close()
    return {"translated_urls": list(translated_urls)}


@router.put(
    "/api/books/{folder_name}/review",
    tags=["Books"],
    summary="도서 전체 검수완료 상태 토글",
    description="지정된 도서(폴더) 전체의 검수완료(수정 잠금) 상태를 변경하고 모든 회차를 동기화합니다."
)
def update_book_review_status(folder_name: str, req: BookReviewUpdate):
    decoded_folder_name = unquote(folder_name)

    # 안전하게 읽기 전용으로 해당 도서의 모든 회차 URL 목록 수집 (DB 구조 변경 절대 없음)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        folder_clause = "folderName IS NULL" if decoded_folder_name == "미분류" else "folderName = ?"
        params = [] if decoded_folder_name == "미분류" else [decoded_folder_name]
        cursor.execute(f"SELECT DISTINCT url FROM translations WHERE {folder_clause} AND url IS NOT NULL", tuple(params))
        chapter_urls = [row['url'] for row in cursor.fetchall() if row.get('url')]
    finally:
        conn.close()

    reviewed_service.set_book_reviewed(decoded_folder_name, req.is_reviewed, chapter_urls)
    return {
        "success": True,
        "folder_name": decoded_folder_name,
        "is_reviewed": req.is_reviewed,
        "chapter_count": len(chapter_urls),
        "message": f"'{decoded_folder_name}' 검수 상태가 {'검수완료' if req.is_reviewed else '검수대기'}(으)로 변경되었습니다."
    }


@router.put(
    "/api/chapters/review",
    tags=["Books"],
    summary="개별 회차 검수완료 상태 토글",
    description="지정된 회차 URL의 검수완료(수정 잠금) 상태를 변경합니다. 모든 회차 완료 시 도서도 자동 검수완료됩니다."
)
def update_chapter_review_status(req: ChapterReviewUpdate):
    all_book_urls = None
    decoded_folder_name = unquote(req.folder_name) if req.folder_name else None

    if decoded_folder_name:
        conn = get_sqlite_conn(as_dict=True)
        cursor = conn.cursor()
        try:
            folder_clause = "folderName IS NULL" if decoded_folder_name == "미분류" else "folderName = ?"
            params = [] if decoded_folder_name == "미분류" else [decoded_folder_name]
            cursor.execute(f"SELECT DISTINCT url FROM translations WHERE {folder_clause} AND url IS NOT NULL", tuple(params))
            all_book_urls = [row['url'] for row in cursor.fetchall() if row.get('url')]
        finally:
            conn.close()

    res = reviewed_service.set_chapter_reviewed(
        url=req.url,
        is_reviewed=req.is_reviewed,
        folder_name=decoded_folder_name,
        all_book_urls=all_book_urls
    )
    return res


@router.put(
    "/api/books/{folder_name}/watch",
    tags=["Books"],
    summary="연재작 신간 알림 구독 설정",
    description="작품의 연재 신간 자동 감지 및 자동 큐 등록 여부를 설정합니다."
)
def update_book_watch_setting(folder_name: str, req: BookWatchUpdate):
    from server.services.update_watcher_service import infer_overview_url_for_book
    from server.platforms import normalize_overview_url

    decoded_folder_name = unquote(folder_name)
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        resolved_overview = (req.overview_url or "").strip()
        if resolved_overview:
            info = normalize_overview_url(resolved_overview)
            if not info:
                raise HTTPException(status_code=400, detail="지원되는 소설 개요 페이지 URL이 아닙니다.")
            resolved_overview = info.overview_url
        else:
            resolved_overview = infer_overview_url_for_book(conn, decoded_folder_name) or ""

        cursor.execute(
            "SELECT auto_enqueue, overview_url FROM book_activity WHERE folderName = ?",
            (decoded_folder_name,),
        )
        existing = cursor.fetchone() or {}
        auto_enq_int = (
            (1 if req.auto_enqueue else 0)
            if req.auto_enqueue is not None
            else int(existing.get("auto_enqueue") or 0)
        )
        final_overview = resolved_overview or existing.get("overview_url") or None
        watch_int = 1 if req.watch_updates else 0

        cursor.execute(
            """
            INSERT INTO book_activity (folderName, watch_updates, auto_enqueue, overview_url)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(folderName) DO UPDATE SET
                watch_updates = excluded.watch_updates,
                auto_enqueue = excluded.auto_enqueue,
                overview_url = COALESCE(excluded.overview_url, book_activity.overview_url)
            """,
            (decoded_folder_name, watch_int, auto_enq_int, final_overview),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "success": True,
        "folder_name": decoded_folder_name,
        "watch_updates": req.watch_updates,
        "auto_enqueue": bool(auto_enq_int),
        "overview_url": final_overview,
    }


@router.post(
    "/api/watcher/check",
    tags=["Books"],
    summary="구독 연재작 신간 즉시 확인",
    description="지정 작품 또는 구독 중인 전체 작품의 원격 목차를 대조해 신규 회차를 감지합니다."
)
async def run_watcher_check(req: Optional[WatcherCheckRequest] = None):
    import asyncio
    from server.services.update_watcher_service import check_all_watched_books, check_book_updates

    if req and req.folder_name:
        return await asyncio.to_thread(check_book_updates, req.folder_name)
    return await asyncio.to_thread(check_all_watched_books)


@router.get(
    "/api/watcher/status",
    tags=["Books"],
    summary="연재작 신간 워처 현황 조회"
)
def get_watcher_status():
    from server.services.update_watcher_service import get_watcher_status_list
    items = get_watcher_status_list()
    return {"items": items, "count": len(items)}