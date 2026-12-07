"""
LANOVEL Data CRUD Router
Coordinates basic translation CRUD, chapter title normalization, abnormal detection,
cleanup queues, trash restoration, and similar translation example queries.
Underlying services are cleanly modularized in server.services.
"""

import asyncio
from collections import defaultdict
from datetime import datetime
import json
import logging
import sqlite3
import time
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from server.database import get_db, get_sqlite_conn
from server.models import (
    AppliedUrl,
    CleanupQueuedItem,
    ManualTranslationNovel,
    SentenceHighlight,
    Translation,
    TranslationTrash,
    UrlMetadata,
)
from server.notifications import update_translation_status
from server.routers.translation import handle_verbatim_cleanup_items
from server.rule_classifier import (
    classify_translation,
    is_verbatim_copy,
    restore_brackets,
)
from server.services.translation_engine import strip_html_hallucinations
from server.utils import natural_sort_key, get_url_variants
from server.services.search_helper import search_translation_ids

# --- Sub-Services Re-exports for High Cohesion & Backward Compatibility ---
from server.services.chapter_service import clean_chapter_title
from server.services.abnormal_service import (
    AbnormalWhitelistRequest,
    add_abnormal_whitelist_items,
    clear_abnormal_whitelist_data,
    get_abnormal_translations_data,
    get_abnormal_whitelist_data,
    remove_abnormal_whitelist_items,
)
from server.services.cleanup_trash_service import (
    CleanupDeleteRequest,
    MoveToCleanupRequest,
    RestoreRequest,
    delete_cleanup_queue_items,
    dismiss_all_cleanup_notifications,
    dismiss_cleanup_notification,
    get_cleanup_notifications_data,
    get_cleanup_queue_data,
    get_cleanup_review_targets_data,
    get_translation_trash_data,
    move_items_to_cleanup,
    restore_trash_items,
)
from server.services.similarity_service import get_similar_examples_data

router = APIRouter()
logger = logging.getLogger(__name__)

CHUNK_SIZE = 999


# --- Pydantic Models ---
class TranslationItem(BaseModel):
    url: str
    pid: Optional[str] = None
    original: str
    translated: str
    timestamp: int
    folderName: Optional[str] = None
    title: Optional[str] = None
    toc_sort_order: Optional[int] = None


class MoveRequest(BaseModel):
    ids: List[int]
    folder_name: Optional[str]


class DeleteRequest(BaseModel):
    ids: List[int]


# =========================================================================
# 1. Basic Translation CRUD Endpoints
# =========================================================================

@router.get(
    "/translations",
    tags=["Data CRUD"],
    summary="번역 기록 조회",
    description="데이터베이스에서 번역 기록을 조회합니다. 폴더, 검색어, URL로 필터링할 수 있습니다."
)
def get_translations(
    skip: int = 0,
    limit: int = 100,
    folder: Optional[str] = None,
    search: Optional[str] = None,
    url: Optional[str] = None
):
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    base_query = "FROM translations"
    count_query = "SELECT COUNT(*) as total_count " + base_query
    data_query = "SELECT * " + base_query

    conditions = []
    params = []

    if folder:
        if folder == '폴더 없음':
            conditions.append("folderName IS NULL")
        else:
            conditions.append("folderName = ?")
            params.append(folder)

    if search:
        matched_ids = search_translation_ids(
            conn,
            query=search,
            limit=1000,
            folder=folder if folder != 'unclassified' else None
        )
        if matched_ids:
            placeholders = ', '.join('?' * len(matched_ids))
            conditions.append(f"id IN ({placeholders})")
            params.extend(matched_ids)
        else:
            conditions.append("1 = 0")

    if url:
        url_list = get_url_variants(url)
        placeholders = ', '.join('?' * len(url_list))
        conditions.append(f"url IN ({placeholders})")
        params.extend(url_list)

    if conditions:
        where_clause = " WHERE " + " AND ".join(conditions)
        count_query += where_clause
        data_query += where_clause

    total_count = cursor.execute(count_query, tuple(params)).fetchone()['total_count']

    data_query += " ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    params.extend([limit, skip])

    translations = cursor.execute(data_query, tuple(params)).fetchall()
    conn.close()

    return JSONResponse(content={
        "total_count": total_count,
        "translations": translations
    })


@router.post(
    "/translations/upsert",
    tags=["Data CRUD"],
    summary="번역 기록 추가 또는 업데이트",
    description="번역 기록을 데이터베이스에 추가하거나 업데이트하고, URL 최초 접근 시간을 기록합니다."
)
def upsert_translations(items: List[TranslationItem], db: Session = Depends(get_db)):
    updated_count = 0
    inserted_count = 0

    # 0. 모든 항목의 URL에서 #lanovel_review 등 해시를 완벽히 제거하여 정규화
    for item in items:
        if item.url:
            item.url = item.url.split('#')[0].strip()

    # 1. 처리할 모든 URL 수집 및 새 메타데이터 일괄 등록
    urls_in_batch = {item.url for item in items}
    existing_metadata = db.query(UrlMetadata).filter(UrlMetadata.url.in_(urls_in_batch)).all()
    existing_metadata_urls = {meta.url for meta in existing_metadata}

    new_metadata_list = [
        UrlMetadata(url=url, first_accessed_at=int(time.time()))
        for url in urls_in_batch if url not in existing_metadata_urls
    ]
    if new_metadata_list:
        db.add_all(new_metadata_list)

    # 2. 배치 내 URL에 해당하는 기존 번역 데이터를 1번 쿼리로 일괄 조회하여 N+1 제거
    existing_translations = db.query(Translation).filter(Translation.url.in_(urls_in_batch)).all()
    existing_map = {(t.url, t.pid): t for t in existing_translations}
    manual_folders = {r[0] for r in db.query(ManualTranslationNovel.folderName).all()}

    # 검수완료된 회차/도서의 수정/삽입 차단 가드
    from server.services.reviewed_service import reviewed_service
    for item in items:
        if item.url:
            folder = item.folderName
            if not folder and (item.url, item.pid) in existing_map:
                folder = existing_map[(item.url, item.pid)].folderName
            if reviewed_service.is_chapter_reviewed(item.url, folder):
                raise HTTPException(
                    status_code=403,
                    detail=f"검수 완료된 회차({item.url})는 원문 및 번역문을 수정할 수 없습니다. 수정을 원하시면 먼저 검수완료를 해제해주세요."
                )

    # URL별 기존 제목 맵 및 이번 배치에서 새로 적용할 최신 제목 맵 구성
    url_to_title = {}
    for t in existing_translations:
        if t.url and t.title and t.url not in url_to_title:
            url_to_title[t.url] = t.title

    for item in items:
        if item.url and item.title:
            cleaned_title = clean_chapter_title(item.title, item.url)
            if cleaned_title:
                url_to_title[item.url] = cleaned_title

    url_to_toc_order = {}
    for t in existing_translations:
        if t.url and t.toc_sort_order is not None and t.url not in url_to_toc_order:
            url_to_toc_order[t.url] = t.toc_sort_order

    for item in items:
        if item.url and item.toc_sort_order is not None:
            url_to_toc_order[item.url] = item.toc_sort_order

    # URL별 기존 폴더명 맵 구성 (소설 폴더 자동 상속용: 'Unknown', '미분류' 제외)
    url_to_folder = {}
    for t in existing_translations:
        if t.url and t.folderName and t.folderName.strip() and t.folderName.strip() not in ('Unknown', '미분류'):
            if t.url not in url_to_folder:
                url_to_folder[t.url] = t.folderName.strip()

    for item in items:
        if item.url and item.folderName and item.folderName.strip() and item.folderName.strip() not in ('Unknown', '미분류'):
            url_to_folder[item.url] = item.folderName.strip()

    missing_folder_urls = urls_in_batch - set(url_to_folder.keys())
    if missing_folder_urls:
        inherited_rows = db.query(Translation.url, Translation.folderName).filter(
            Translation.url.in_(missing_folder_urls),
            Translation.folderName.isnot(None),
            Translation.folderName != "",
            Translation.folderName != "Unknown",
            Translation.folderName != "미분류"
        ).all()
        for u, f in inherited_rows:
            if u not in url_to_folder and f and f.strip():
                url_to_folder[u] = f.strip()

    # URL별 기존 번역 일시 맵 구성 (동일 회차 기존 번역 일시 상속용: 과거 회차 재검수/복원 시 오늘 번역 실적 왜곡 원천 차단)
    url_to_base_timestamp = {}
    for t in existing_translations:
        if t.url and t.timestamp and t.url not in url_to_base_timestamp:
            url_to_base_timestamp[t.url] = t.timestamp

    missing_ts_urls = urls_in_batch - set(url_to_base_timestamp.keys())
    if missing_ts_urls:
        inherited_ts_rows = db.query(Translation.url, Translation.timestamp).filter(
            Translation.url.in_(missing_ts_urls),
            Translation.timestamp.isnot(None)
        ).all()
        for u, ts in inherited_ts_rows:
            if u not in url_to_base_timestamp and ts:
                url_to_base_timestamp[u] = ts

    # 휴지통(TranslationTrash)에 보관되었던 단락의 원본 timestamp 맵 조회
    trash_items = db.query(TranslationTrash.url, TranslationTrash.pid, TranslationTrash.timestamp).filter(
        TranslationTrash.url.in_(urls_in_batch)
    ).all()
    trash_ts_map = {(row.url, row.pid): row.timestamp for row in trash_items if row.timestamp}

    verbatim_items_to_clean = []
    target_title = None
    deleted_existing_count = 0

    for item in items:
        key = (item.url, item.pid)
        existing_translation = existing_map.get(key)
        target_title = url_to_title.get(item.url) if item.url else (clean_chapter_title(item.title, item.url) if item.title else None)
        target_toc_order = item.toc_sort_order if item.toc_sort_order is not None else url_to_toc_order.get(item.url)
        inherited_folder = url_to_folder.get(item.url) if item.url else None

        target_trans = item.translated
        # 환각 HTML 태그/취소선 제거 및 룰베이스 원문 괄호(「」, 『』) 누락 복원
        if target_trans:
            target_trans = strip_html_hallucinations(target_trans)
            target_trans = restore_brackets(item.original, target_trans)

        # 원문 복붙(글자만 일치) 및 원문 변형(일본어/중국어) 방어
        cls_cat = classify_translation(item.original, target_trans)
        if target_trans and (is_verbatim_copy(item.original, target_trans) or cls_cat in ('verbatim_or_empty', 'paraphrased_jp', 'paraphrased_zh')):
            item_cat = cls_cat if (cls_cat in ('paraphrased_jp', 'paraphrased_zh')) else 'verbatim'
            verbatim_items_to_clean.append({
                "id": item.pid,
                "original": item.original,
                "translated": target_trans,
                "url": item.url,
                "folderName": item.folderName or inherited_folder,
                "title": target_title or item.title,
                "category": item_cat
            })
            if existing_translation:
                db.delete(existing_translation)
                deleted_existing_count += 1
                if key in existing_map:
                    del existing_map[key]
            continue

        # 수동 번역 및 검열 회피 소설 여부 확인
        is_manual_novel = bool(
            (item.folderName and item.folderName.strip() in manual_folders) or
            (inherited_folder and inherited_folder in manual_folders)
        )

        # 번역문이 빈 문자열이거나 None인 경우:
        # 일반 소설은 적재하지 않고 삭제하지만, 수동 번역 소설은 원문 보존을 위해 빈 레코드("")로 정상 유지
        if not target_trans or not str(target_trans).strip():
            if not is_manual_novel:
                if existing_translation:
                    db.delete(existing_translation)
                    deleted_existing_count += 1
                    if key in existing_map:
                        del existing_map[key]
                continue
            else:
                target_trans = ""

        explicit_folder = item.folderName.strip() if (item.folderName and item.folderName.strip() and item.folderName.strip() not in ('Unknown', '미분류')) else None
        target_folder = explicit_folder or inherited_folder

        if existing_translation:
            existing_translation.translated = target_trans
            # 기존 번역 텍스트 수정 시 원래 번역 일시(timestamp) 보존 (신규 번역이 아니므로 오늘 번역 실적 왜곡 방지)
            if not existing_translation.timestamp:
                existing_translation.timestamp = item.timestamp
            existing_translation.updated_at = int(time.time())

            # 태블릿/모바일에서 꽂아둔 수정 대기 하이라이트가 있다면 수정 완료(is_resolved=1)로 자동 해제
            db.query(SentenceHighlight).filter(
                SentenceHighlight.url == item.url,
                SentenceHighlight.pid == item.pid,
                SentenceHighlight.is_resolved == 0,
            ).update(
                {"is_resolved": 1, "updated_at": int(time.time())},
                synchronize_session=False,
            )

            # 폴더명 보정: 검열 회피/수동 소설만 폴더명 강제 귀속 허용. 일반 소설은 기존 폴더(미분류는 계속 미분류) 보존
            if is_manual_novel:
                if explicit_folder:
                    existing_translation.folderName = explicit_folder
                elif (not existing_translation.folderName or existing_translation.folderName.strip() in ('Unknown', '미분류')) and target_folder:
                    existing_translation.folderName = target_folder

            if target_title:
                existing_translation.title = target_title
            if target_toc_order is not None:
                existing_translation.toc_sort_order = target_toc_order
            updated_count += 1
        else:
            # 검열 소설 일괄 저장을 제외한 모든 정상 번역은 무조건 100% 미분류 보관함(folderName=None)으로 적재
            if is_manual_novel:
                new_folder = target_folder if target_folder else None
            else:
                new_folder = None
            # timestamp 상속: 1순위 휴지통 원본 시각, 2순위 동일 URL 기존 회차 시각, 3순위 신규 회차 시각(item.timestamp)
            inherited_ts = trash_ts_map.get(key) or url_to_base_timestamp.get(item.url)
            final_ts = inherited_ts if inherited_ts else item.timestamp

            new_translation = Translation(
                url=item.url,
                pid=item.pid,
                original=item.original,
                translated=target_trans,
                timestamp=final_ts,
                updated_at=final_ts,
                folderName=new_folder,
                title=target_title or item.title,
                toc_sort_order=target_toc_order
            )
            db.add(new_translation)
            existing_map[key] = new_translation
            inserted_count += 1

    # 동일 URL을 공유하는 모든 단락의 제목, toc_sort_order 및 유효 소설 폴더명을 최신 상태로 원자적 동기화
    all_target_urls = set(url_to_title.keys()).union(set(url_to_toc_order.keys())).union(set(url_to_folder.keys()))
    for u in all_target_urls:
        update_data = {}
        if u in url_to_title and url_to_title[u]:
            update_data[Translation.title] = url_to_title[u]
        if u in url_to_toc_order and url_to_toc_order[u] is not None:
            update_data[Translation.toc_sort_order] = url_to_toc_order[u]
        if u in url_to_folder and url_to_folder[u] and (url_to_folder[u] in manual_folders):
            # 오직 검열 소설일 때만 동일 URL 미분류 레코드를 유효 소설 폴더명으로 일괄 동기화 (일반 소설은 미분류 100% 보존)
            db.query(Translation).filter(
                Translation.url == u,
                (Translation.folderName.is_(None) | (Translation.folderName == '') | (Translation.folderName == 'Unknown') | (Translation.folderName == '미분류'))
            ).update(
                {Translation.folderName: url_to_folder[u]},
                synchronize_session=False
            )
        if update_data:
            db.query(Translation).filter(Translation.url == u).update(
                update_data,
                synchronize_session=False
            )

    # 복붙/변형 감지 항목이 있다면 handle_verbatim_cleanup_items를 통해 휴지통 및 알림에 등록
    if verbatim_items_to_clean:
        grouped = defaultdict(list)
        for v in verbatim_items_to_clean:
            grouped[v["url"]].append(v)
        for v_url, v_items in grouped.items():
            handle_verbatim_cleanup_items(
                db=db,
                url=v_url,
                verbatim_items=[{
                    "id": x["id"],
                    "original": x["original"],
                    "translated": x["translated"],
                    "category": x.get("category", "verbatim")
                } for x in v_items],
                folder_name=v_items[0]["folderName"],
                title=v_items[0]["title"]
            )

    db.commit()

    if deleted_existing_count > 0:
        from server.backup_utils import record_legitimate_deletion
        record_legitimate_deletion(deleted_existing_count, reason="upsert_filtered_exclusion")

    if inserted_count > 0 or updated_count > 0 or deleted_existing_count > 0:
        from server.quota import invalidate_quota_cache
        from server.services.integrity_radar_service import invalidate_integrity_cache
        invalidate_quota_cache()
        invalidate_integrity_cache()

    if items:
        latest_item = items[-1]
        t_title = target_title or latest_item.title
        b_title = latest_item.folderName or (t_title.split()[0] if t_title else "번역 작업")
        update_translation_status(
            book_title=b_title,
            episode_title=t_title,
            current_sentence=inserted_count + updated_count,
            total_sentences=len(items),
            percentage=None,
            is_active=True,
            status_text=None
        )

    return {
        "inserted": inserted_count,
        "updated": updated_count,
        "verbatim_count": len(verbatim_items_to_clean)
    }


@router.put(
    "/translations/move",
    tags=["Data CRUD"],
    summary="번역 기록 이동",
    description="지정된 ID의 번역 기록들을 새 폴더로 이동합니다."
)
def move_translations(req: MoveRequest):
    if not req.ids:
        return {"message": "0개의 항목이 이동되었습니다."}

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    updated_count = 0
    try:
        for i in range(0, len(req.ids), CHUNK_SIZE):
            chunk = req.ids[i:i + CHUNK_SIZE]
            placeholders = ', '.join('?' * len(chunk))
            now_ts = int(time.time())
            query = f"UPDATE translations SET folderName = ?, updated_at = ? WHERE id IN ({placeholders})"
            params = [req.folder_name, now_ts] + chunk
            cursor.execute(query, params)
            updated_count += cursor.rowcount
        conn.commit()
    finally:
        conn.close()

    return {"message": f"{updated_count}개의 항목이 이동되었습니다."}


@router.post(
    "/translations/delete",
    tags=["Data CRUD"],
    summary="번역 기록 삭제",
    description="지정된 ID의 번역 기록들을 삭제합니다."
)
def delete_translations(req: DeleteRequest):
    if not req.ids:
        return {"message": "0개의 항목이 삭제되었습니다."}

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    deleted_count = 0
    try:
        from server.services.reviewed_service import reviewed_service
        # 검수완료된 회차/도서 항목 삭제 차단 가드
        for i in range(0, len(req.ids), CHUNK_SIZE):
            chunk = req.ids[i:i + CHUNK_SIZE]
            placeholders = ', '.join('?' * len(chunk))
            cursor.execute(f"SELECT url, folderName FROM translations WHERE id IN ({placeholders})", chunk)
            for row in cursor.fetchall():
                if reviewed_service.is_chapter_reviewed(row[0], row[1]):
                    raise HTTPException(
                        status_code=403,
                        detail=f"검수 완료된 회차({row[0]})의 번역문은 삭제할 수 없습니다. 삭제를 원하시면 먼저 검수완료를 해제해주세요."
                    )

        deleted_urls = set()
        for i in range(0, len(req.ids), CHUNK_SIZE):
            chunk = req.ids[i:i + CHUNK_SIZE]
            placeholders = ', '.join('?' * len(chunk))
            cursor.execute(f"SELECT DISTINCT url, folderName FROM translations WHERE id IN ({placeholders})", chunk)
            for r in cursor.fetchall():
                if r[0]:
                    deleted_urls.add((r[0], r[1]))

        for i in range(0, len(req.ids), CHUNK_SIZE):
            chunk = req.ids[i:i + CHUNK_SIZE]
            placeholders = ', '.join('?' * len(chunk))
            query = f"DELETE FROM translations WHERE id IN ({placeholders})"
            cursor.execute(query, chunk)
            deleted_count += cursor.rowcount
            cursor.execute(f"DELETE FROM cleanup_queued_items WHERE translation_id IN ({placeholders})", chunk)

        from server.services.sync_mutation_helper import notify_chapter_paragraphs_deleted
        notify_chapter_paragraphs_deleted(conn, deleted_urls)
        conn.commit()
        from server.backup_utils import record_legitimate_deletion
        record_legitimate_deletion(deleted_count, reason="data_crud_delete_translations")
        from server.quota import invalidate_quota_cache
        from server.services.integrity_radar_service import invalidate_integrity_cache
        invalidate_quota_cache()
        invalidate_integrity_cache()
    finally:
        conn.close()

    return {"message": f"{deleted_count}개의 항목이 삭제되었습니다."}


@router.get(
    "/paged_translations",
    tags=["Data CRUD"],
    summary="페이지별 번역 기록 조회"
)
@router.get(
    "/translations/paged",
    tags=["Data CRUD"],
    summary="페이지별 번역 기록 조회 (별칭)"
)
def get_paged_translations(page: int = 1, per_page: int = 20):
    offset = (page - 1) * per_page
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    total_records = cursor.execute("SELECT COUNT(*) as count FROM translations").fetchone()['count']
    translations = cursor.execute(
        "SELECT * FROM translations ORDER BY timestamp DESC LIMIT ? OFFSET ?",
        (per_page, offset)
    ).fetchall()

    conn.close()

    total_pages = (total_records + per_page - 1) // per_page
    return {
        "page": page,
        "per_page": per_page,
        "total_records": total_records,
        "total_pages": total_pages,
        "translations": translations
    }


@router.get(
    "/translations_by_folder",
    tags=["Data CRUD"],
    summary="폴더별 번역 기록 조회 (관리자 UI용 - 레거시 호환)"
)
@router.get(
    "/translations/by_folder",
    tags=["Data CRUD"],
    summary="폴더별 번역 기록 조회 (관리자 UI용)",
    description="번역 기록을 폴더와 URL별로 그룹화하여 계층 구조로 반환합니다."
)
def get_translations_by_folder(
    folder: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db)
):
    queued_ids = {row.translation_id for row in db.query(CleanupQueuedItem).all()}

    query = db.query(
        Translation.id,
        Translation.url,
        Translation.pid,
        Translation.original,
        Translation.translated,
        Translation.timestamp,
        Translation.folderName,
        Translation.title,
        Translation.toc_sort_order
    )

    if folder:
        query = query.filter(Translation.folderName == folder)
    else:
        # 미분류 번역(folderName IS NULL 또는 빈 문자열)은 우측 '미분류 보관함' 전용 드로어에서 관리하므로
        # 메인 관리자 대시보드에서는 정식 등록된 폴더만 표시합니다.
        query = query.filter(Translation.folderName.isnot(None)).filter(Translation.folderName != '')

    if search:
        matched_ids = search_translation_ids(db, query=search, limit=1000, folder=folder)
        # Also check title matches (index-assisted)
        title_q = db.query(Translation.id).filter(Translation.title.contains(search))
        if folder:
            title_q = title_q.filter(Translation.folderName == folder)
        title_ids = [r[0] for r in title_q.limit(500).all()]
        all_ids = set(matched_ids).union(title_ids)
        if all_ids:
            query = query.filter(Translation.id.in_(all_ids))
        else:
            query = query.filter(Translation.id == -1)

    all_translations = query.all()

    grouped_by_folder = defaultdict(lambda: defaultdict(list))
    for t in all_translations:
        if not t.folderName:
            continue
        folder_name = t.folderName
        url = t.url
        if url:
            grouped_by_folder[folder_name][url].append({
                "id": t.id,
                "url": t.url,
                "pid": t.pid,
                "original": t.original,
                "translated": t.translated,
                "timestamp": t.timestamp,
                "folderName": t.folderName,
                "title": t.title,
                "toc_sort_order": t.toc_sort_order,
                "is_queued_for_cleanup": t.id in queued_ids
            })

    applied_urls_set = {row.url for row in db.query(AppliedUrl).all()}

    final_response = {}
    for folder_name, url_groups in grouped_by_folder.items():
        url_group_list = []
        for url, items in url_groups.items():
            sort_order = items[0]['toc_sort_order'] if items and items[0]['toc_sort_order'] is not None else None
            min_id = min((t['id'] for t in items if t.get('id')), default=0)
            url_group_list.append({"url": url, "items": items, "toc_sort_order": sort_order, "min_id": min_id})

        url_group_list.sort(key=lambda x: (
            x['toc_sort_order'] is None,
            x['toc_sort_order'] if x['toc_sort_order'] is not None else 0,
            x.get('min_id', 0),
            natural_sort_key(x['url'])
        ))
        final_response[folder_name] = url_group_list

    final_response["_applied_urls"] = list(applied_urls_set)

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content=final_response, headers=headers)


@router.get(
    "/api/admin/tree_summary",
    tags=["Data CRUD"],
    summary="관리자 대시보드 3-Tier 지연 로딩용 경량 폴더·회차 요약 트리",
    description="160만+ 단락 원문/번역문 본문 없이 폴더·회차 메타데이터와 전체 집계 통계만 ~2~3MB 경량 JSON으로 반환합니다."
)
def get_admin_tree_summary(
    folder: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db)
):
    clean_search = (search or "").strip()
    clean_folder = (folder or "").strip() or None

    raw_rows = []
    if clean_search:
        used_fts = False
        if len(clean_search) >= 3:
            try:
                escaped_q = '"' + clean_search.replace('"', '""') + '"'
                fts_sql = """
                    SELECT t.folderName, t.url,
                           MIN(t.title) AS title,
                           COUNT(*) AS item_count,
                           MIN(t.toc_sort_order) AS toc_sort_order,
                           MIN(t.id) AS min_id,
                           0 AS trans_len
                    FROM translations_fts f
                    JOIN translations t ON f.rowid = t.id
                    WHERE translations_fts MATCH :fts_q
                      AND t.folderName IS NOT NULL AND t.folderName != ''
                      AND t.url IS NOT NULL AND t.url != ''
                """
                fts_params = {"fts_q": escaped_q}
                if clean_folder:
                    fts_sql += " AND t.folderName = :folder_name"
                    fts_params["folder_name"] = clean_folder
                fts_sql += " GROUP BY t.folderName, t.url"
                raw_rows = db.execute(text(fts_sql), fts_params).fetchall()
                used_fts = True
            except Exception:
                used_fts = False

        if not used_fts:
            like_pat = f"%{clean_search}%"
            like_sql = """
                SELECT folderName, url,
                       MIN(title) AS title,
                       COUNT(*) AS item_count,
                       MIN(toc_sort_order) AS toc_sort_order,
                       MIN(id) AS min_id,
                       0 AS trans_len
                FROM translations
                WHERE folderName IS NOT NULL AND folderName != ''
                  AND url IS NOT NULL AND url != ''
                  AND (original LIKE :like_pat OR translated LIKE :like_pat)
            """
            like_params = {"like_pat": like_pat}
            if clean_folder:
                like_sql += " AND folderName = :folder_name"
                like_params["folder_name"] = clean_folder
            like_sql += " GROUP BY folderName, url"
            raw_rows = db.execute(text(like_sql), like_params).fetchall()
    else:
        base_sql = """
            SELECT folderName, url,
                   MIN(title) AS title,
                   COUNT(*) AS item_count,
                   MIN(toc_sort_order) AS toc_sort_order,
                   MIN(id) AS min_id,
                   SUM(LENGTH(COALESCE(translated, ''))) AS trans_len
            FROM translations
            WHERE folderName IS NOT NULL AND folderName != ''
              AND url IS NOT NULL AND url != ''
        """
        base_params = {}
        if clean_folder:
            base_sql += " AND folderName = :folder_name"
            base_params["folder_name"] = clean_folder
        base_sql += " GROUP BY folderName, url"
        raw_rows = db.execute(text(base_sql), base_params).fetchall()

    grouped = defaultdict(list)
    total_episodes = 0
    total_count = 0
    total_length = 0
    for r in raw_rows:
        fn = r[0]
        url = r[1]
        if not fn or not url:
            continue
        cnt = int(r[3] or 0)
        tlen = int(r[6] or 0)
        total_episodes += 1
        total_count += cnt
        total_length += tlen
        grouped[fn].append({
            "url": url,
            "title": r[2] or url,
            "item_count": cnt,
            "toc_sort_order": r[4],
            "min_id": int(r[5] or 0),
            "items": None,
        })

    folders_out = {}
    for fn, url_group_list in grouped.items():
        url_group_list.sort(key=lambda x: (
            x["toc_sort_order"] is None,
            x["toc_sort_order"] if x["toc_sort_order"] is not None else 0,
            x.get("min_id", 0),
            natural_sort_key(x["url"])
        ))
        folders_out[fn] = url_group_list

    applied_urls_set = {row.url for row in db.query(AppliedUrl).all()}

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(
        content={
            "folders": folders_out,
            "_applied_urls": list(applied_urls_set),
            "stats": None if clean_search else {
                "total_books": len(folders_out),
                "total_episodes": total_episodes,
                "total_count": total_count,
                "total_length": total_length,
            },
            "search_active": bool(clean_search),
            "search_query": clean_search,
        },
        headers=headers,
    )


@router.get(
    "/api/admin/episode_items",
    tags=["Data CRUD"],
    summary="관리자 대시보드 단일 회차 단락 온디맨드 조회",
    description="회차 아코디언 클릭 시 해당 URL의 번역 단락 목록만 인덱스 히트로 즉시 반환합니다."
)
def get_admin_episode_items(
    url: str,
    folder: Optional[str] = None,
    db: Session = Depends(get_db)
):
    q = db.query(
        Translation.id,
        Translation.url,
        Translation.pid,
        Translation.original,
        Translation.translated,
        Translation.timestamp,
        Translation.folderName,
        Translation.title,
        Translation.toc_sort_order,
    ).filter(Translation.url == url)
    if folder:
        q = q.filter(Translation.folderName == folder)

    rows = q.all()
    row_ids = [r.id for r in rows]
    queued_ids = set()
    if row_ids:
        queued_ids = {
            r[0]
            for r in db.query(CleanupQueuedItem.translation_id)
            .filter(CleanupQueuedItem.translation_id.in_(row_ids))
            .all()
        }

    items = [
        {
            "id": r.id,
            "url": r.url,
            "pid": r.pid,
            "original": r.original,
            "translated": r.translated,
            "timestamp": r.timestamp,
            "folderName": r.folderName,
            "title": r.title,
            "toc_sort_order": r.toc_sort_order,
            "is_queued_for_cleanup": r.id in queued_ids,
        }
        for r in rows
    ]

    headers = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }
    return JSONResponse(content={"url": url, "folder": folder, "items": items}, headers=headers)


# =========================================================================
# 2. Abnormal Detection & Whitelist Endpoints (via abnormal_service)
# =========================================================================

@router.get(
    "/translations/abnormal",
    tags=["Data CRUD"],
    summary="이상 번역 기록 조회 (규칙 3, 4)",
    description="일부 번역 안 함(규칙 4) 및 다른 언어로 번역(규칙 3) 이상 번역 기록을 조회합니다."
)
def get_abnormal_translations(
    category_filter: Optional[str] = None,
    response: Response = None,
    db: Session = Depends(get_db)
):
    data = get_abnormal_translations_data(category_filter, db)
    if response:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return data


@router.post(
    "/translations/abnormal_whitelist/add",
    tags=["Data CRUD"],
    summary="이상 번역 검사에서 단락 제외 (화이트리스트 등록)"
)
def add_to_abnormal_whitelist(req: AbnormalWhitelistRequest, db: Session = Depends(get_db)):
    return add_abnormal_whitelist_items(req.ids, db)


@router.post(
    "/translations/abnormal_whitelist/remove",
    tags=["Data CRUD"],
    summary="이상 번역 화이트리스트에서 제외 해제"
)
def remove_from_abnormal_whitelist(req: AbnormalWhitelistRequest, db: Session = Depends(get_db)):
    return remove_abnormal_whitelist_items(req.ids, db)


@router.get(
    "/translations/abnormal_whitelist",
    tags=["Data CRUD"],
    summary="이상 번역 제외(화이트리스트) 목록 조회"
)
def get_abnormal_whitelist(db: Session = Depends(get_db)):
    return get_abnormal_whitelist_data(db)


@router.post(
    "/translations/abnormal_whitelist/clear",
    tags=["Data CRUD"],
    summary="이상 번역 화이트리스트 전체 해제"
)
def clear_abnormal_whitelist(db: Session = Depends(get_db)):
    return clear_abnormal_whitelist_data(db)


# =========================================================================
# 3. Cleanup Queue & Trash Restoration Endpoints (via cleanup_trash_service)
# =========================================================================

@router.post(
    "/translations/move_to_cleanup",
    tags=["Data CRUD"],
    summary="선택한 이상 번역 항목을 원문 정리 섹션으로 이동"
)
def move_to_cleanup(req: MoveToCleanupRequest, db: Session = Depends(get_db)):
    return move_items_to_cleanup(req.ids, db)


@router.get(
    "/translations/cleanup_queue",
    tags=["Data CRUD"],
    summary="원문 복제·변형 정리 대기열 조회",
    description="규칙 1(원문 그대로), 규칙 2(원문 변형) 및 수동 이동된 항목들을 조회합니다."
)
def get_cleanup_queue(response: Response = None, db: Session = Depends(get_db)):
    data = get_cleanup_queue_data(db)
    if response:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return data


@router.post(
    "/translations/cleanup_queue/delete",
    tags=["Data CRUD"],
    summary="원문 정리 항목 수동 삭제 및 휴지통/알림 생성"
)
def delete_cleanup_queue(req: CleanupDeleteRequest, db: Session = Depends(get_db)):
    return delete_cleanup_queue_items(req, db)


@router.get(
    "/translations/trash",
    tags=["Data CRUD"],
    summary="휴지통 목록 조회"
)
def get_translation_trash(db: Session = Depends(get_db)):
    return get_translation_trash_data(db)


@router.post(
    "/translations/trash/restore",
    tags=["Data CRUD"],
    summary="휴지통 항목 되돌리기 (복원)"
)
def restore_trash(req: RestoreRequest, db: Session = Depends(get_db)):
    return restore_trash_items(req, db)


@router.get(
    "/cleanup/notifications",
    tags=["Data CRUD"],
    summary="삭제 알림 및 7일 보존 이력 조회"
)
def get_cleanup_notifications(db: Session = Depends(get_db)):
    return get_cleanup_notifications_data(db)


@router.post(
    "/cleanup/notifications/{notif_id}/dismiss",
    tags=["Data CRUD"],
    summary="삭제 알림 개별 해제"
)
def dismiss_notification(
    notif_id: int,
    url: Optional[str] = None,
    db: Session = Depends(get_db)
):
    return dismiss_cleanup_notification(notif_id, url, db)


@router.post(
    "/cleanup/notifications/dismiss_all",
    tags=["Data CRUD"],
    summary="삭제 알림 전체 해제"
)
def dismiss_all_notifications(db: Session = Depends(get_db)):
    return dismiss_all_cleanup_notifications(db)


@router.get(
    "/cleanup/review_targets",
    tags=["Data CRUD"],
    summary="알림 연계 재번역 검수 대상 조회",
    description="특정 URL(또는 batch_id)에 대해 최근 삭제/정리된 이력(문제 문장 PID 및 원문)과 활성 알림 정보를 반환합니다."
)
def get_cleanup_review_targets(
    url: str,
    batch_id: Optional[str] = None,
    db: Session = Depends(get_db)
):
    return get_cleanup_review_targets_data(url, batch_id, db)


# =========================================================================
# 4. Similarity Search & Streaming & Migration Endpoints
# =========================================================================

@router.get(
    "/translations/similar_examples",
    tags=["Data CRUD"],
    summary="유사 번역 단락 추천"
)
def get_similar_examples(
    keyword: str,
    folder: Optional[str] = None,
    exclude_id: Optional[int] = None,
    limit: int = 8,
    db: Session = Depends(get_db)
):
    return get_similar_examples_data(keyword, folder, exclude_id, limit, db)


async def stream_translations(book: Optional[str] = None):
    """DB에서 번역 데이터를 스트리밍합니다. '미분류' 폴더를 지원합니다."""
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    query = "SELECT * FROM translations"
    params = []
    if book:
        if book == "미분류":
            query += " WHERE folderName IS NULL"
        else:
            query += " WHERE folderName = ?"
            params.append(book)

    query += " ORDER BY timestamp ASC"
    cursor.execute(query, tuple(params))

    try:
        while True:
            record = cursor.fetchone()
            if not record:
                break
            yield f"data: {json.dumps(record)}\n\n"
            await asyncio.sleep(0.05)
    finally:
        conn.close()


@router.get(
    "/stream",
    tags=["Data CRUD"],
    summary="번역 데이터 스트리밍",
    description="번역 데이터를 SSE(Server-Sent Events)로 스트리밍하는 엔드포인트입니다. 특정 책(폴더)의 데이터만 스트리밍할 수 있습니다."
)
async def stream(book: Optional[str] = None):
    return StreamingResponse(stream_translations(book=book), media_type="text/event-stream")


@router.post(
    "/migrate",
    tags=["Data CRUD"],
    summary="데이터 마이그레이션",
    description="`migration_data.json` 파일에서 데이터를 읽어 데이터베이스로 이전합니다."
)
def migrate_data():
    try:
        with open("migration_data.json", "r", encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="migration_data.json 파일을 찾을 수 없습니다.")

    conn = get_sqlite_conn()
    cursor = conn.cursor()

    migrated_count = 0
    skipped_count = 0

    for record in data:
        try:
            date_str = record['날짜']
            if '오후' in date_str:
                parts = date_str.split(' 오후 ')
                is_pm = True
            else:
                parts = date_str.split(' 오전 ')
                is_pm = False

            date_part_str = parts[0]
            time_part_str = parts[1]
            time_parts = time_part_str.split(':')
            hour = int(time_parts[0])
            minute = int(time_parts[1])
            second = int(time_parts[2])

            if is_pm and hour != 12:
                hour += 12
            if not is_pm and hour == 12:
                hour = 0

            date_parts = [p.strip() for p in date_part_str.replace('.', ' ').split()]
            year = int(date_parts[0])
            month = int(date_parts[1])
            day = int(date_parts[2])

            dt_object = datetime(year, month, day, hour, minute, second)
            ts = int(dt_object.timestamp())

            cursor.execute("""
            INSERT INTO translations (url, pid, original, translated, timestamp, folderName)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (
                record['URL'],
                record['PID'],
                record['원문'],
                record['번역'],
                ts,
                record['폴더'] if record['폴더'] != '폴더 없음' else None
            ))
            migrated_count += 1
        except sqlite3.IntegrityError:
            skipped_count += 1
        except Exception as e:
            logger.error(f"레코드 처리 중 오류 발생: {record}, 오류: {e}")
            skipped_count += 1

    conn.commit()
    conn.close()

    return {
        "message": "데이터 이전 완료",
        "total_records": len(data),
        "migrated_count": migrated_count,
        "skipped_count": skipped_count
    }