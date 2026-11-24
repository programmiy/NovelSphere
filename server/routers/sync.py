import os
import gzip
import zlib
import json
import time
import base64
import sqlite3
import logging
from collections import defaultdict
from typing import List, Optional, Dict, Any
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException, Depends, Request, Response, BackgroundTasks
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from server.settings import settings
from server.database import get_db, get_sqlite_conn, dict_factory, get_db_path

router = APIRouter(prefix="/api/sync", tags=["Mobile Sync"])
logger = logging.getLogger(__name__)

# 임시 생성된 시드 파일 경로 추적 (다운로드 완료 후 삭제용)
_ACTIVE_TEMP_PACKS: Dict[str, str] = {}

class LocalChangeItem(BaseModel):
    id: Optional[int] = None
    queue_id: Optional[int] = None
    url: Optional[str] = None
    pid: Optional[str] = None
    original: Optional[str] = None
    translated: str
    before_translated: Optional[str] = None
    force_overwrite: bool = False
    timestamp: int
    title: Optional[str] = None
    folderName: Optional[str] = None

class ActivitySyncItem(BaseModel):
    folderName: str
    last_read_timestamp: Optional[int] = None
    last_read_pid: Optional[str] = None
    last_read_chapter_title: Optional[str] = None
    is_completed: Optional[int] = None
    is_visible: Optional[int] = None
    is_bookmarked: Optional[int] = None
    notes: Optional[str] = None
    summary: Optional[str] = None

class ReadingLogItem(BaseModel):
    date: str # YYYY-MM-DD
    read_seconds: int
    pages_count: int
    book_title: Optional[str] = None
    chapter_title: Optional[str] = None

class PushPayload(BaseModel):
    client_id: Optional[str] = None
    push_timestamp: int
    modified_translations: Optional[List[LocalChangeItem]] = []
    activities: Optional[List[ActivitySyncItem]] = []
    reading_logs: Optional[List[ReadingLogItem]] = []
    pinned_books: Optional[List[str]] = None
    censored_books: Optional[List[str]] = None
    censored_updates: Optional[List[Dict[str, Any]]] = None
    glossary_rules: Optional[List[Dict[str, Any]]] = []
    highlights: Optional[List[Dict[str, Any]]] = []
    deleted_highlights: Optional[List[Dict[str, Any]]] = []

class RescueChapterItem(BaseModel):
    book_name: str
    title: str
    url: str
    sort_order: Optional[int] = 0
    sentence_count: Optional[int] = 0
    compressed_content: str  # Base64-encoded zlib compressed JSON

class RescuePayload(BaseModel):
    client_id: Optional[str] = "mobile_rescue"
    chapters: List[RescueChapterItem] = []

@router.get("/ping")
def ping_sync_server():
    """
    모바일 앱이 지정된 Wi-Fi 환경에서 PC 서버와의 통신 가능 여부를 0.05초 만에 확인하는 핑 엔드포인트
    """
    conn = get_sqlite_conn()
    cursor = conn.cursor()
    cursor.execute("SELECT MAX(timestamp) FROM translations")
    latest_trans_ts = cursor.fetchone()[0] or int(time.time())
    cursor.execute("SELECT COUNT(*) FROM translations")
    total_count = cursor.fetchone()[0]
    conn.close()

    return {
        "status": "online",
        "app_name": "LANOVEL",
        "server_time": int(time.time()),
        "latest_translation_ts": latest_trans_ts,
        "total_translations": total_count,
        "version": "mobile-sync-v1"
    }

def _build_mobile_optimized_db(temp_db_path: str):
    """
    PC의 340MB DB에서 불필요한 테이블/컬럼을 제거하고,
    챕터 단위로 본문을 zlib 압축한 초경량 하이브리드 SQLite DB를 생성합니다.
    (모바일 내에서 약 35MB 크기로 보관되며 챕터 오픈 시 1ms 이내 초고속 압축 해제 가능)
    """
    if os.path.exists(temp_db_path):
        try:
            os.remove(temp_db_path)
        except Exception:
            pass

    src_conn = sqlite3.connect(get_db_path(), timeout=30)
    src_conn.row_factory = dict_factory
    dst_conn = sqlite3.connect(temp_db_path)

    # 1. 모바일 최적화 스키마 구축
    dst_conn.executescript("""
        PRAGMA page_size = 4096;
        PRAGMA journal_mode = WAL;

        -- 책 메타데이터 테이블 (비압축 인덱스, 0ms 즉시 로딩)
        CREATE TABLE books (
            folder_name TEXT PRIMARY KEY,
            total_chapters INTEGER DEFAULT 0,
            last_read_chapter_title TEXT,
            last_read_pid TEXT,
            last_read_timestamp INTEGER,
            is_completed INTEGER DEFAULT 0,
            is_visible INTEGER DEFAULT 1,
            is_bookmarked INTEGER DEFAULT 0,
            is_pinned INTEGER DEFAULT 0,
            notes TEXT,
            summary TEXT,
            tags TEXT,
            is_censored INTEGER DEFAULT 0,
            watch_updates INTEGER DEFAULT 0,
            new_episodes_count INTEGER DEFAULT 0
        );
        CREATE INDEX ix_books_pinned ON books(is_pinned);
        CREATE INDEX ix_books_visible ON books(is_visible);
        CREATE INDEX ix_books_last_read ON books(last_read_timestamp);
        CREATE INDEX ix_books_censored ON books(is_censored);

        -- 챕터 목록 및 본문 압축 BLOB 테이블
        CREATE TABLE chapters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            book_name TEXT NOT NULL,
            title TEXT NOT NULL,
            url TEXT NOT NULL,
            sort_order INTEGER DEFAULT 0,
            sentence_count INTEGER DEFAULT 0,
            compressed_content BLOB NOT NULL
        );
        CREATE INDEX ix_chapters_book ON chapters(book_name);
        CREATE INDEX ix_chapters_book_sort ON chapters(book_name, sort_order);

        -- 독서 통계 및 캘린더 히트맵 테이블
        CREATE TABLE reading_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            read_seconds INTEGER DEFAULT 0,
            pages_count INTEGER DEFAULT 0,
            book_title TEXT NOT NULL DEFAULT '',
            chapter_title TEXT,
            created_at INTEGER
        );
        CREATE INDEX ix_reading_logs_date ON reading_logs(date);
        CREATE UNIQUE INDEX uq_reading_logs_date_book ON reading_logs(date, book_title);

        -- 오프라인 일괄 찾아바꾸기 (용어 사전) 규칙 테이블
        CREATE TABLE local_glossary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            folder_scope TEXT DEFAULT '__all__',
            find_text TEXT NOT NULL,
            replace_text TEXT NOT NULL,
            use_regex INTEGER DEFAULT 0,
            case_sensitive INTEGER DEFAULT 0,
            applied_at INTEGER
        );

        -- 오프라인 로컬 변경사항 큐 (서버 연결 시 업로드 후 비워짐)
        CREATE TABLE offline_change_queue (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            change_type TEXT NOT NULL,
            target_id TEXT,
            payload_json TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );

        -- 회차 본문 인라인 삽화 메타데이터 테이블 (실제 이미지 파일은 앱 캐시로 별도 동기화)
        CREATE TABLE novel_illustrations (
            id INTEGER PRIMARY KEY,
            book_name TEXT NOT NULL,
            chapter_url TEXT NOT NULL,
            chapter_title TEXT DEFAULT '',
            after_pid TEXT DEFAULT 'END',
            sort_order INTEGER DEFAULT 0,
            caption TEXT,
            file_rel_path TEXT NOT NULL,
            mime_type TEXT DEFAULT 'image/png',
            width INTEGER,
            height INTEGER,
            file_size INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        );
        CREATE INDEX ix_m_illu_book ON novel_illustrations(book_name);
        CREATE INDEX ix_m_illu_url ON novel_illustrations(chapter_url);
    """)

    src_cursor = src_conn.cursor()
    dst_cursor = dst_conn.cursor()

    # 2. 책 목록 & 북마크 & 태그 정보 통합 추출
    src_cursor.execute("SELECT folderName FROM pinned_books")
    pinned_set = {row['folderName'] for row in src_cursor.fetchall()}

    src_cursor.execute("SELECT * FROM book_activity")
    activity_map = {row['folderName']: row for row in src_cursor.fetchall()}

    src_cursor.execute("SELECT bt.book_folderName, t.name FROM book_tags bt JOIN tags t ON bt.tag_id = t.id")
    tags_map = {}
    for row in src_cursor.fetchall():
        tags_map.setdefault(row['book_folderName'], []).append(row['name'])

    # 책별 챕터 수 및 책 목록 취합 (URL 고유 개수 기준)
    src_cursor.execute("""
        SELECT folderName, COUNT(DISTINCT url) as chap_count 
        FROM translations 
        WHERE folderName IS NOT NULL AND url IS NOT NULL AND url != ''
        GROUP BY folderName
    """)
    book_chap_counts = {row['folderName']: row['chap_count'] for row in src_cursor.fetchall()}

    try:
        src_cursor.execute("SELECT folderName FROM manual_translation_novels")
        censored_set = {row['folderName'] for row in src_cursor.fetchall() if row.get('folderName')}
    except Exception:
        censored_set = set()

    all_books_set = set(book_chap_counts.keys()).union(set(activity_map.keys())).union(censored_set)

    book_rows = []
    for f in all_books_set:
        act = activity_map.get(f, {})
        tag_list = tags_map.get(f, [])
        book_rows.append((
            f,
            book_chap_counts.get(f, 0),
            act.get('last_read_chapter_title'),
            act.get('last_read_pid'),
            act.get('last_read_timestamp'),
            act.get('is_completed', 0),
            act.get('is_visible', 1),
            act.get('is_bookmarked', 0),
            1 if f in pinned_set else 0,
            act.get('notes'),
            act.get('summary'),
            json.dumps(tag_list, ensure_ascii=False),
            1 if f in censored_set else 0,
            int(act.get('watch_updates') or 0),
            int(act.get('new_episodes_count') or 0),
        ))

    dst_cursor.executemany("""
        INSERT INTO books VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, book_rows)

    # 3. 챕터별 문장 추출 및 Zlib BLOB 압축 패킹
    # URL(회차) 기준으로 그룹화하여 압축 (회차 분리 및 단락 실종 원천 차단)
    src_cursor.execute("""
        SELECT 
            t1.folderName, 
            t1.url,
            COALESCE(
                (SELECT t2.title FROM translations t2 
                 WHERE t2.url = t1.url AND t2.folderName = t1.folderName AND t2.title IS NOT NULL AND t2.title != ''
                 ORDER BY t2.timestamp DESC LIMIT 1),
                t1.title,
                t1.url
            ) as title,
            MIN(COALESCE(t1.toc_sort_order, 999999)) as sort_order,
            MIN(t1.id) as min_id
        FROM translations t1
        WHERE t1.folderName IS NOT NULL AND t1.url IS NOT NULL AND t1.url != ''
        GROUP BY t1.folderName, t1.url
        ORDER BY t1.folderName, sort_order ASC
    """)
    chapters_meta = src_cursor.fetchall()

    # PC books.py와 100% 동일한 자연 정렬: folderName -> sort_order -> min_id -> url -> title
    from server.utils import natural_sort_key
    chapters_meta.sort(key=lambda x: (
        x['folderName'],
        x['sort_order'],
        x.get('min_id', 0),
        natural_sort_key(x.get('url') or ''),
        natural_sort_key(x.get('title') or '')
    ))

    # 4. 단 1회의 Bulk 쿼리로 모든 회차 문장 일괄 로드 (N+1 쿼리 폭포 완전 제거)
    src_cursor.execute("""
        SELECT folderName, url, id, pid, original, translated, timestamp
        FROM translations
        WHERE folderName IS NOT NULL AND url IS NOT NULL AND url != ''
        ORDER BY folderName, url,
                 CASE WHEN lower(pid) LIKE 'p%' OR lower(pid) LIKE 'l%' 
                      THEN CAST(SUBSTR(pid, 2) AS INTEGER) 
                      ELSE 999999 END ASC, timestamp ASC
    """)

    sentences_by_chap = defaultdict(list)
    for row in src_cursor:
        sentences_by_chap[(row['folderName'], row['url'])].append({
            'id': row['id'],
            'pid': row['pid'],
            'original': row['original'],
            'translated': row['translated'],
            'timestamp': row['timestamp']
        })

    # 5. 챕터 순서(sort_order ASC)를 완벽히 유지하며 zlib 압축 및 배치 executemany 일괄 적재
    chapter_rows = []
    for chap in chapters_meta:
        b_name = chap['folderName']
        c_title = chap['title']
        c_url = chap['url']
        s_order = chap['sort_order']

        sentences = sentences_by_chap.get((b_name, c_url), [])
        raw_json = json.dumps(sentences, ensure_ascii=False).encode('utf-8')
        compressed_blob = zlib.compress(raw_json, level=6)

        chapter_rows.append((b_name, c_title, c_url, s_order, len(sentences), compressed_blob))
        if len(chapter_rows) >= 300:
            dst_cursor.executemany("""
                INSERT INTO chapters (book_name, title, url, sort_order, sentence_count, compressed_content)
                VALUES (?, ?, ?, ?, ?, ?)
            """, chapter_rows)
            chapter_rows.clear()

    if chapter_rows:
        dst_cursor.executemany("""
            INSERT INTO chapters (book_name, title, url, sort_order, sentence_count, compressed_content)
            VALUES (?, ?, ?, ?, ?, ?)
        """, chapter_rows)
        chapter_rows.clear()

    del sentences_by_chap

    # 6. 본문 인라인 삽화 메타데이터 적재
    try:
        src_cursor.execute("""
            SELECT id, book_name, chapter_url, chapter_title, after_pid, sort_order,
                   caption, file_rel_path, mime_type, width, height, file_size, created_at, updated_at
            FROM novel_illustrations
            ORDER BY id ASC
        """)
        illu_rows = [
            (
                r['id'],
                r['book_name'],
                r['chapter_url'],
                r['chapter_title'] or '',
                r['after_pid'] or 'END',
                r['sort_order'] or 0,
                r['caption'],
                r['file_rel_path'],
                r['mime_type'] or 'image/png',
                r['width'],
                r['height'],
                r['file_size'],
                r['created_at'],
                r['updated_at'],
            )
            for r in src_cursor.fetchall()
        ]
        if illu_rows:
            dst_cursor.executemany(
                "INSERT INTO novel_illustrations VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                illu_rows,
            )
    except Exception as ie:
        logger.warning(f"Skip copying novel_illustrations into seed DB: {ie}")

    dst_conn.commit()
    dst_conn.execute("VACUUM")

    src_conn.close()
    dst_conn.close()
    logger.info(f"Built mobile seed DB at {temp_db_path}, size: {os.path.getsize(temp_db_path) / (1024*1024):.2f} MB")


def _get_temp_sync_dir() -> str:
    base_dir = getattr(settings, 'data_dir', None)
    if not base_dir:
        base_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
    temp_dir = os.path.join(base_dir, "temp_sync")
    os.makedirs(temp_dir, exist_ok=True)
    return temp_dir


@router.get("/full-pack")
async def download_full_mobile_pack(background_tasks: BackgroundTasks):
    """
    모바일 앱 최초 설치 시 1회 호출되는 전체 압축 패키지 다운로드 엔드포인트.
    사용자의 요청대로, 전송 후 클라이언트의 확인 요청 또는 전송 스트림 완료 시 임시 파일을 안전하게 삭제합니다.
    """
    temp_dir = _get_temp_sync_dir()

    pack_id = f"mobile_seed_{int(time.time())}_{os.getpid()}"
    temp_db_path = os.path.join(temp_dir, f"{pack_id}.db")
    temp_gz_path = os.path.join(temp_dir, f"{pack_id}.db.gz")

    try:
        # 1. 모바일 최적화 하이브리드 DB 빌드 및 Gzip 압축 (별도 스레드에서 비동기 처리하여 이벤트 루프 프리징 방지)
        import anyio

        def _build_and_compress(db_path: str, gz_path: str):
            _build_mobile_optimized_db(db_path)
            with open(db_path, 'rb') as f_in:
                with gzip.open(gz_path, 'wb', compresslevel=6) as f_out:
                    while chunk := f_in.read(1024 * 1024):
                        f_out.write(chunk)
            if os.path.exists(db_path):
                os.remove(db_path)

        await anyio.to_thread.run_sync(_build_and_compress, temp_db_path, temp_gz_path)

        _ACTIVE_TEMP_PACKS[pack_id] = temp_gz_path

        def iterfile():
            try:
                with open(temp_gz_path, mode="rb") as file_like:
                    while chunk := file_like.read(256 * 1024):
                        yield chunk
            finally:
                # 스트리밍 완료 후 파일 자동 삭제 태스크
                def cleanup():
                    try:
                        if os.path.exists(temp_gz_path):
                            os.remove(temp_gz_path)
                            logger.info(f"Cleaned up temp sync pack: {temp_gz_path}")
                        _ACTIVE_TEMP_PACKS.pop(pack_id, None)
                    except Exception as e:
                        logger.error(f"Error cleaning up sync pack: {e}")
                background_tasks.add_task(cleanup)

        file_size = os.path.getsize(temp_gz_path)
        headers = {
            'Content-Disposition': f'attachment; filename="lanovel_seed_{pack_id}.db.gz"',
            'Content-Length': str(file_size),
            'X-Pack-Id': pack_id,
            'Cache-Control': 'no-cache, no-store, must-revalidate'
        }
        return StreamingResponse(iterfile(), media_type="application/gzip", headers=headers)

    except Exception as e:
        if os.path.exists(temp_db_path):
            os.remove(temp_db_path)
        if os.path.exists(temp_gz_path):
            os.remove(temp_gz_path)
        _ACTIVE_TEMP_PACKS.pop(pack_id, None)
        logger.error(f"Failed to generate mobile sync pack: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"시드 패키지 생성 실패: {e}")


@router.delete("/full-pack/{pack_id}")
def cleanup_temp_pack(pack_id: str):
    """
    모바일 앱에서 다운로드 및 로컬 DB 압축 해제 무결성 확인 후 호출하여
    PC 서버 상의 임시 압축 파일을 즉시 완전히 제거합니다. (사용자 코멘트 반영)
    """
    file_path = _ACTIVE_TEMP_PACKS.pop(pack_id, None)
    if not file_path:
        temp_dir = os.path.abspath(_get_temp_sync_dir())
        clean_pack_id = os.path.basename(str(pack_id).replace("\\", "/"))
        potential_path = os.path.abspath(os.path.join(temp_dir, f"{clean_pack_id}.db.gz"))
        if potential_path.startswith(temp_dir) and os.path.exists(potential_path):
            file_path = potential_path

    if file_path and os.path.exists(file_path):
        try:
            os.remove(file_path)
            return {"message": f"패키지 {pack_id} 정리 완료", "status": "deleted"}
        except Exception as e:
            return {"message": f"삭제 오류: {e}", "status": "error"}

    return {"message": "정리할 파일이 이미 없거나 삭제되었습니다.", "status": "not_found"}


@router.get("/pull")
def pull_changes_from_pc(since: int = 0, last_id: int = 0, limit: int = 10000):
    """
    [PC -> 모바일] 증분 동기화 (분할 배치 지원):
    지정된 `since` 및 `last_id` 이후의 번역문을 최대 `limit`(기본 10,000건)씩 분할 반환하여
    대량 데이터 동기화 시에도 메모리 폭증과 타임아웃 없이 안전하게 순차 수신할 수 있도록 합니다.
    """
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()

    # 1. since/last_id 이후 신규/수정된 번역문 (updated_at 기반 Keyset Pagination)
    # 오늘 번역 통계(timestamp)를 훼손하지 않으면서도 폴더 저장, 오타 수정, 목차 순서 변경이 100% 감지됩니다.
    cursor.execute("""
        SELECT id, url, pid, original, translated, timestamp, updated_at, folderName, title, toc_sort_order,
               COALESCE(updated_at, timestamp) as sync_ts
        FROM translations
        WHERE (COALESCE(updated_at, timestamp) > ?) OR (COALESCE(updated_at, timestamp) = ? AND id > ?)
        ORDER BY sync_ts ASC, id ASC
        LIMIT ?
    """, (since, since, last_id, limit))
    new_translations = cursor.fetchall()

    has_more = len(new_translations) >= limit
    next_since = new_translations[-1]['sync_ts'] if new_translations else since
    next_last_id = new_translations[-1]['id'] if new_translations else last_id

    # 총 대기 중인 번역문 수 추정 (최초 배치 시 진행률 안내용)
    total_remaining = len(new_translations)
    if has_more:
        try:
            cursor.execute("""
                SELECT COUNT(*) as cnt
                FROM translations
                WHERE (COALESCE(updated_at, timestamp) > ?) OR (COALESCE(updated_at, timestamp) = ? AND id > ?)
            """, (since, since, last_id))
            row = cursor.fetchone()
            if row:
                total_remaining = row['cnt']
        except Exception:
            total_remaining = len(new_translations)

    # 2. 이번 배치에 포함된 회차들의 완전한 챕터 BLOB 패킹
    import base64
    updated_url_set = {(t['folderName'], t['url']) for t in new_translations if t.get('folderName') and t.get('url')}

    # 검열/수동 소설의 과거 timestamp=0 / updated_at=None 회차도 신규 분류 시 증분 패킹 보장
    if last_id == 0 and since > 0:
        try:
            cursor.execute(
                "SELECT folderName FROM manual_translation_novels WHERE created_at > ?",
                (since,),
            )
            recent_censored_folders = [r['folderName'] for r in cursor.fetchall() if r.get('folderName')]
            if recent_censored_folders:
                placeholders = ','.join('?' for _ in recent_censored_folders)
                cursor.execute(
                    f"""
                    SELECT DISTINCT folderName, url
                    FROM translations
                    WHERE folderName IN ({placeholders}) AND url IS NOT NULL AND url != ''
                    """,
                    tuple(recent_censored_folders),
                )
                for cr in cursor.fetchall():
                    updated_url_set.add((cr['folderName'], cr['url']))
        except Exception as ce:
            logger.debug(f"Skip checking recent censored chapters for pull: {ce}")

    updated_url_tuples = list(updated_url_set)
    updated_chapters = []
    for f_name, c_url in updated_url_tuples:
        cursor.execute("""
            SELECT 
                COALESCE(
                    (SELECT t2.title FROM translations t2 
                     WHERE t2.url = ? AND t2.folderName = ? AND t2.title IS NOT NULL AND t2.title != ''
                     ORDER BY t2.timestamp DESC LIMIT 1),
                    MIN(title),
                    ?
                ) as title,
                MIN(COALESCE(toc_sort_order, 999999)) as sort_order
            FROM translations
            WHERE folderName = ? AND url = ?
        """, (c_url, f_name, c_url, f_name, c_url))
        meta = cursor.fetchone()
        if not meta or not meta['title']:
            continue
        c_title = meta['title']
        s_order = meta['sort_order']

        cursor.execute("""
            SELECT id, pid, original, translated, timestamp
            FROM translations
            WHERE folderName = ? AND url = ?
            ORDER BY CASE WHEN lower(pid) LIKE 'p%' OR lower(pid) LIKE 'l%' 
                          THEN CAST(SUBSTR(pid, 2) AS INTEGER) 
                          ELSE 999999 END ASC, timestamp ASC
        """, (f_name, c_url))
        sentences = cursor.fetchall()

        raw_json = json.dumps(sentences, ensure_ascii=False).encode('utf-8')
        compressed_blob = zlib.compress(raw_json, level=6)
        updated_chapters.append({
            "book_name": f_name,
            "title": c_title,
            "url": c_url,
            "sort_order": s_order,
            "sentence_count": len(sentences),
            "compressed_content": base64.b64encode(compressed_blob).decode('ascii')
        })

    # 3. 책 활동 정보 및 메타데이터 (첫 번째 배치일 때만 전송하여 대역폭 최적화)
    activities = []
    pinned = []
    censored_books: Optional[List[str]] = None
    book_tags = defaultdict(list)

    if last_id == 0:
        if since == 0:
            cursor.execute("SELECT * FROM book_activity")
        else:
            cursor.execute("SELECT * FROM book_activity WHERE last_read_timestamp > ?", (since,))
        activities = cursor.fetchall()

        cursor.execute("SELECT folderName FROM pinned_books")
        pinned = [row['folderName'] for row in cursor.fetchall()]

        try:
            cursor.execute("SELECT folderName FROM manual_translation_novels ORDER BY id ASC")
            censored_books = [row['folderName'] for row in cursor.fetchall() if row.get('folderName')]
        except Exception:
            censored_books = []

        cursor.execute("SELECT bt.book_folderName, t.name FROM book_tags bt JOIN tags t ON bt.tag_id = t.id")
        for row in cursor.fetchall():
            book_tags[row['book_folderName']].append(row['name'])

    # 4. 삭제 장부 (Tombstone) 조회: PC에서 삭제된 소설/회차를 모바일에 전달하여 로컬에서도 제거
    deletions = []
    if last_id == 0:
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS deleted_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    entity_type TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    parent_scope TEXT,
                    deleted_at INTEGER NOT NULL
                )
            """)
            cursor.execute("""
                SELECT entity_type, entity_id, parent_scope, deleted_at
                FROM deleted_records
                WHERE deleted_at > ?
                ORDER BY deleted_at ASC
            """, (since,))
            deletions = cursor.fetchall()
        except Exception as de:
            logger.warning(f"Error fetching deleted_records for sync: {de}")

    # 5. 하이라이트(수정 대기 및 해결 목록) 동기화
    highlights = []
    if last_id == 0:
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sentence_highlights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter_title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    pid TEXT NOT NULL,
                    original TEXT NOT NULL,
                    translated TEXT NOT NULL,
                    note TEXT,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER,
                    is_resolved INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(url, pid)
                )
            """)
            cursor.execute("""
                SELECT id, book_name, chapter_title, url, pid, original, translated, note, created_at, updated_at, is_resolved
                FROM sentence_highlights
                WHERE (updated_at IS NOT NULL AND updated_at > ?) OR (created_at > ?)
                ORDER BY id ASC
            """, (since, since))
            highlights = cursor.fetchall()
        except Exception as he:
            logger.warning(f"Error fetching sentence_highlights for sync: {he}")

    # 6. 본문 인라인 삽화 메타데이터 증분 동기화
    illustrations = []
    if last_id == 0:
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS novel_illustrations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter_url TEXT NOT NULL,
                    chapter_title TEXT NOT NULL DEFAULT '',
                    after_pid TEXT NOT NULL DEFAULT 'END',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    caption TEXT,
                    file_rel_path TEXT NOT NULL,
                    mime_type TEXT NOT NULL DEFAULT 'image/png',
                    width INTEGER,
                    height INTEGER,
                    file_size INTEGER,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                )
            """)
            cursor.execute("""
                SELECT id, book_name, chapter_url, chapter_title, after_pid, sort_order,
                       caption, file_rel_path, mime_type, width, height, file_size, created_at, updated_at
                FROM novel_illustrations
                WHERE updated_at > ? OR created_at > ?
                ORDER BY id ASC
            """, (since, since))
            illustrations = cursor.fetchall()
        except Exception as ie:
            logger.warning(f"Error fetching novel_illustrations for sync: {ie}")

    conn.close()

    payload = {
        "sync_time": int(time.time()) if not has_more else next_since,
        "next_since": next_since,
        "next_last_id": next_last_id,
        "has_more": has_more,
        "total_remaining": total_remaining,
        "since": since,
        "translations_count": len(new_translations),
        "translations": new_translations,
        "updated_chapters": updated_chapters,
        "deletions": deletions,
        "highlights": highlights,
        "illustrations": illustrations,
        "activities": activities,
        "pinned_books": pinned,
        "censored_books": censored_books,
        "book_tags": dict(book_tags)
    }

    # 압축 전송
    compressed_bytes = gzip.compress(json.dumps(payload, ensure_ascii=False).encode('utf-8'))
    return Response(content=compressed_bytes, media_type="application/gzip")


@router.post("/push")
async def push_changes_to_pc(request: Request, db: Session = Depends(get_db)):
    """
    [모바일 -> PC] 증분 동기화:
    앱에서 오프라인 중 수정한 번역문, 읽은 진도(book_activity), 독서 통계(reading_logs),
    그리고 모바일 '전체 찾아바꾸기' 룰을 압축 수신하여 PC의 SQLite DB에 일괄 Upsert 반영합니다.
    """
    try:
        # 클라이언트가 gzip으로 보낸 경우 자동 압축 해제
        body_bytes = await request.body()
        content_encoding = request.headers.get("content-encoding", "").lower()
        if content_encoding == "gzip" or body_bytes[:2] == b'\x1f\x8b':
            decompressed = gzip.decompress(body_bytes)
            data_dict = json.loads(decompressed.decode('utf-8'))
        else:
            data_dict = json.loads(body_bytes.decode('utf-8'))

        payload = PushPayload(**data_dict)
    except Exception as e:
        logger.error(f"Push sync invalid payload: {e}")
        raise HTTPException(status_code=400, detail=f"데이터 포맷 오류: {e}")

    conn = get_sqlite_conn()
    cursor = conn.cursor()
    updated_trans_count = 0
    updated_act_count = 0
    conflicts: List[Dict[str, Any]] = []
    now_ts = int(time.time())

    try:
        # 1. 모바일에서 편집한 번역문 Upsert (검수완료 챕터 보호 + 3-Way Diff 충돌 감지)
        from server.services.reviewed_service import reviewed_service
        if payload.modified_translations:
            for item in payload.modified_translations:
                row_data = None
                if item.id:
                    cursor.execute(
                        "SELECT id, url, pid, original, translated, folderName, title FROM translations WHERE id = ?",
                        (item.id,),
                    )
                    row_data = cursor.fetchone()
                if not row_data and item.url and item.pid:
                    cursor.execute(
                        "SELECT id, url, pid, original, translated, folderName, title FROM translations WHERE url = ? AND pid = ?",
                        (item.url, item.pid),
                    )
                    row_data = cursor.fetchone()

                if not row_data:
                    continue

                if isinstance(row_data, dict):
                    row_id = row_data["id"]
                    chk_url = row_data["url"]
                    row_pid = row_data["pid"]
                    row_orig = row_data["original"]
                    server_text = row_data["translated"] or ""
                    chk_folder = row_data["folderName"]
                    row_title = row_data["title"]
                else:
                    row_id, chk_url, row_pid, row_orig, raw_trans, chk_folder, row_title = row_data
                    server_text = raw_trans or ""

                chk_url = chk_url or item.url
                chk_folder = chk_folder or item.folderName

                if chk_url and (reviewed_service.is_chapter_reviewed(chk_url, chk_folder) or (chk_folder and reviewed_service.is_book_reviewed(chk_folder))):
                    logger.info(f"[Push Sync] Skip locked/reviewed chapter or book translation: {chk_url} ({chk_folder})")
                    continue

                # 3-Way Diff 충돌 검사: 모바일이 편집 시작 시 알던 텍스트(before_translated)와 서버 현재값이 다르면 덮어쓰지 않고 충돌 보고
                if not item.force_overwrite and item.before_translated is not None:
                    if server_text != item.before_translated and server_text != item.translated:
                        conflicts.append({
                            "queue_id": item.queue_id,
                            "id": row_id,
                            "url": chk_url,
                            "pid": row_pid or item.pid,
                            "folderName": chk_folder or item.folderName,
                            "title": row_title or item.title,
                            "original": row_orig or item.original,
                            "before_text": item.before_translated,
                            "server_text": server_text,
                            "mobile_text": item.translated,
                        })
                        continue

                # 원본 timestamp는 불변으로 보존하고 updated_at만 갱신
                cursor.execute("""
                    UPDATE translations
                    SET translated = ?, updated_at = ?
                    WHERE id = ?
                """, (item.translated, now_ts, row_id))
                if cursor.rowcount > 0:
                    updated_trans_count += 1
                    target_pid = row_pid or item.pid
                    if chk_url and target_pid:
                        try:
                            cursor.execute("""
                                UPDATE sentence_highlights
                                SET is_resolved = 1, updated_at = ?
                                WHERE url = ? AND pid = ? AND is_resolved = 0
                            """, (now_ts, chk_url, target_pid))
                        except Exception:
                            pass

        # 2. 독서 활동 정보 동기화 (앱에서 읽은 최신 위치/진도/북마크 우선 반영)
        if payload.activities:
            for act in payload.activities:
                cursor.execute("""
                    INSERT INTO book_activity (
                        folderName, last_read_timestamp, last_read_pid, last_read_chapter_title,
                        is_completed, is_visible, is_bookmarked, notes, summary
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(folderName) DO UPDATE SET
                        last_read_timestamp = COALESCE(excluded.last_read_timestamp, book_activity.last_read_timestamp),
                        last_read_pid = COALESCE(excluded.last_read_pid, book_activity.last_read_pid),
                        last_read_chapter_title = COALESCE(excluded.last_read_chapter_title, book_activity.last_read_chapter_title),
                        is_completed = COALESCE(excluded.is_completed, book_activity.is_completed),
                        is_visible = COALESCE(excluded.is_visible, book_activity.is_visible),
                        is_bookmarked = COALESCE(excluded.is_bookmarked, book_activity.is_bookmarked),
                        notes = COALESCE(excluded.notes, book_activity.notes),
                        summary = COALESCE(excluded.summary, book_activity.summary);
                """, (
                    act.folderName, act.last_read_timestamp, act.last_read_pid, act.last_read_chapter_title,
                    act.is_completed, act.is_visible, act.is_bookmarked, act.notes, act.summary
                ))
                updated_act_count += 1

        # 2-2. 상단 고정(pinned_books) 동기화 반영
        if payload.pinned_books is not None:
            cursor.execute("DELETE FROM pinned_books")
            for pf in payload.pinned_books:
                cursor.execute("INSERT OR IGNORE INTO pinned_books (folderName) VALUES (?)", (pf,))

        # 2-2b. 검열 소설(manual_translation_novels) 분류 동기화 반영
        updated_censored_count = 0
        if payload.censored_books is not None:
            now_ts = int(time.time())
            target_set = {str(cf).strip() for cf in payload.censored_books if cf and str(cf).strip()}
            cursor.execute("SELECT folderName FROM manual_translation_novels")
            current_set = {row[0] for row in cursor.fetchall() if row[0]}
            for to_add in (target_set - current_set):
                cursor.execute(
                    "INSERT OR IGNORE INTO manual_translation_novels (folderName, source_url, created_at, is_completed) VALUES (?, NULL, ?, 0)",
                    (to_add, now_ts),
                )
                updated_censored_count += 1
            for to_remove in (current_set - target_set):
                cursor.execute("DELETE FROM manual_translation_novels WHERE folderName = ?", (to_remove,))
                updated_censored_count += 1

        if payload.censored_updates:
            now_ts = int(time.time())
            for item in payload.censored_updates:
                f_name = (item.get("folderName") or item.get("folder_name") or "").strip()
                if not f_name:
                    continue
                is_cens = bool(item.get("is_censored"))
                if is_cens:
                    cursor.execute(
                        "INSERT OR IGNORE INTO manual_translation_novels (folderName, source_url, created_at, is_completed) VALUES (?, NULL, ?, 0)",
                        (f_name, now_ts),
                    )
                else:
                    cursor.execute("DELETE FROM manual_translation_novels WHERE folderName = ?", (f_name,))
                updated_censored_count += 1

        # 2-3. 독서 통계 및 캘린더 히트맵(reading_logs) 멱등 Upsert 동기화
        if payload.reading_logs:
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS reading_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    read_seconds INTEGER DEFAULT 0,
                    pages_count INTEGER DEFAULT 0,
                    book_title TEXT NOT NULL DEFAULT '',
                    chapter_title TEXT,
                    created_at INTEGER
                );
            ''')
            cursor.execute('CREATE INDEX IF NOT EXISTS ix_reading_logs_date ON reading_logs(date);')
            # 기존 NULL book_title 보정 및 중복 병합 후 UNIQUE 인덱스 보장
            cursor.execute("UPDATE reading_logs SET book_title = '' WHERE book_title IS NULL;")
            cursor.execute('''
                DELETE FROM reading_logs
                WHERE id NOT IN (
                    SELECT MIN(id) FROM reading_logs GROUP BY date, book_title
                );
            ''')
            cursor.execute('''
                CREATE UNIQUE INDEX IF NOT EXISTS uq_reading_logs_date_book
                ON reading_logs(date, book_title);
            ''')
            for rlog in payload.reading_logs:
                norm_book = (rlog.book_title or "").strip()
                cursor.execute('''
                    INSERT INTO reading_logs (date, read_seconds, pages_count, book_title, chapter_title, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(date, book_title) DO UPDATE SET
                        read_seconds = MAX(reading_logs.read_seconds, excluded.read_seconds),
                        pages_count = MAX(reading_logs.pages_count, excluded.pages_count),
                        chapter_title = COALESCE(excluded.chapter_title, reading_logs.chapter_title)
                ''', (rlog.date, rlog.read_seconds, rlog.pages_count, norm_book, rlog.chapter_title, now_ts))

        conn.commit()

        # 3. 모바일에서 실행한 일괄 찾아바꾸기 룰이 있다면 PC 서버 DB에도 동일하게 적용 (검수완료 도서/챕터 보호 + updated_at 갱신)
        applied_rules_count = 0
        if payload.glossary_rules:
            reviewed_chapters = list(reviewed_service.get_reviewed_chapters())
            reviewed_books = list(reviewed_service.get_reviewed_books())
            for rule in payload.glossary_rules:
                find_txt = rule.get("find_text")
                repl_txt = rule.get("replace_text", "")
                scope = rule.get("folder_scope")
                if not find_txt:
                    continue

                if scope and scope != '__all__':
                    if reviewed_service.is_book_reviewed(scope):
                        logger.info(f"[Push Sync] Skip glossary replace for locked book: {scope}")
                        continue
                    if reviewed_chapters:
                        placeholders = ','.join('?' for _ in reviewed_chapters)
                        cursor.execute(f"""
                            UPDATE translations 
                            SET translated = replace(translated, ?, ?), updated_at = ? 
                            WHERE folderName = ? AND instr(translated, ?) > 0
                              AND url NOT IN ({placeholders})
                        """, [find_txt, repl_txt, now_ts, scope, find_txt] + reviewed_chapters)
                    else:
                        cursor.execute("""
                            UPDATE translations 
                            SET translated = replace(translated, ?, ?), updated_at = ? 
                            WHERE folderName = ? AND instr(translated, ?) > 0
                        """, (find_txt, repl_txt, now_ts, scope, find_txt))
                else:
                    where_clauses = ["instr(translated, ?) > 0"]
                    params = [find_txt, repl_txt, now_ts, find_txt]
                    if reviewed_books:
                        placeholders_b = ','.join('?' for _ in reviewed_books)
                        where_clauses.append(f"folderName NOT IN ({placeholders_b})")
                        params.extend(reviewed_books)
                    if reviewed_chapters:
                        placeholders_c = ','.join('?' for _ in reviewed_chapters)
                        where_clauses.append(f"url NOT IN ({placeholders_c})")
                        params.extend(reviewed_chapters)

                    sql = f"UPDATE translations SET translated = replace(translated, ?, ?), updated_at = ? WHERE {' AND '.join(where_clauses)}"
                    cursor.execute(sql, tuple(params))
                applied_rules_count += 1
            conn.commit()

        # 4. 모바일/태블릿에서 등록한 하이라이트(수정 대기 마킹) 반영
        applied_highlights_count = 0
        if payload.highlights:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sentence_highlights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter_title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    pid TEXT NOT NULL,
                    original TEXT NOT NULL,
                    translated TEXT NOT NULL,
                    note TEXT,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER,
                    is_resolved INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(url, pid)
                )
            """)
            for h in payload.highlights:
                cursor.execute("""
                    INSERT INTO sentence_highlights (book_name, chapter_title, url, pid, original, translated, note, created_at, updated_at, is_resolved)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(url, pid) DO UPDATE SET
                        book_name = excluded.book_name,
                        chapter_title = excluded.chapter_title,
                        original = excluded.original,
                        translated = excluded.translated,
                        note = excluded.note,
                        updated_at = excluded.updated_at,
                        is_resolved = excluded.is_resolved
                """, (
                    h.get('book_name', ''),
                    h.get('chapter_title', ''),
                    h.get('url', ''),
                    h.get('pid', ''),
                    h.get('original', ''),
                    h.get('translated', ''),
                    h.get('note'),
                    h.get('created_at', int(time.time())),
                    h.get('updated_at', int(time.time())),
                    h.get('is_resolved', 0),
                ))
                applied_highlights_count += 1
            conn.commit()

        # 5. 모바일/태블릿에서 해제(삭제)한 하이라이트 반영
        deleted_highlights_count = 0
        if payload.deleted_highlights:
            now_ts = int(time.time())
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sentence_highlights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    book_name TEXT NOT NULL,
                    chapter_title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    pid TEXT NOT NULL,
                    original TEXT NOT NULL,
                    translated TEXT NOT NULL,
                    note TEXT,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER,
                    is_resolved INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(url, pid)
                )
            """)
            for dh in payload.deleted_highlights:
                d_url = (dh.get("url") or "").strip()
                d_pid = (dh.get("pid") or "").strip()
                if not d_url or not d_pid:
                    continue
                cursor.execute(
                    "UPDATE sentence_highlights SET is_resolved = 1, updated_at = ? WHERE url = ? AND pid = ?",
                    (now_ts, d_url, d_pid),
                )
                deleted_highlights_count += cursor.rowcount
            conn.commit()

        logger.info(
            f"[Sync Push Success] Translations: {updated_trans_count}, Activities: {updated_act_count}, "
            f"Rules: {applied_rules_count}, Highlights: {applied_highlights_count}, DeletedHighlights: {deleted_highlights_count}"
        )
        if updated_trans_count > 0 or applied_rules_count > 0:
            from server.quota import invalidate_quota_cache
            invalidate_quota_cache()

        return {
            "status": "success",
            "server_ack_time": int(time.time()),
            "updated_translations": updated_trans_count,
            "updated_activities": updated_act_count,
            "updated_censored": updated_censored_count,
            "applied_glossary_rules": applied_rules_count,
            "applied_highlights": applied_highlights_count,
            "deleted_highlights": deleted_highlights_count,
            "conflicts": conflicts,
            "conflict_count": len(conflicts),
        }

    except Exception as e:
        conn.rollback()
        logger.error(f"Error executing push sync: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"서버 동기화 반영 중 오류: {e}")
    finally:
        conn.close()


@router.post("/rescue-from-mobile")
async def rescue_from_mobile(request: Request):
    """
    [모바일 -> PC 비파괴적 긴급 복구]
    모바일 앱 로컬 DB에 존재하는 챕터 데이터를 수신하여,
    PC DB에 이미 존재하는 데이터는 1글자도 변경/삭제하지 않고(100% 보존),
    PC DB에 없는 순수 유실된 문장/챕터만 계산하여 안전하게 추가(INSERT OR IGNORE)합니다.
    """
    try:
        body_bytes = await request.body()
        content_encoding = request.headers.get("content-encoding", "").lower()
        if content_encoding == "gzip" or body_bytes[:2] == b'\x1f\x8b':
            decompressed = gzip.decompress(body_bytes)
            data_dict = json.loads(decompressed.decode('utf-8'))
        else:
            data_dict = json.loads(body_bytes.decode('utf-8'))

        payload = RescuePayload(**data_dict)
    except Exception as e:
        logger.error(f"[Rescue] Payload parse error: {e}")
        raise HTTPException(status_code=400, detail=f"데이터 포맷 오류: {e}")

    conn = get_sqlite_conn()
    cursor = conn.cursor()

    rescued_sentences_count = 0
    rescued_chapters_count = 0
    skipped_chapters_count = 0
    rescued_details = []

    try:
        now_ts = int(time.time())

        for chap in payload.chapters:
            try:
                blob_bytes = base64.b64decode(chap.compressed_content)
                raw_json = zlib.decompress(blob_bytes)
                sentences = json.loads(raw_json.decode('utf-8'))
            except Exception as dec_err:
                logger.warning(f"[Rescue] Failed to decompress chapter {chap.title}: {dec_err}")
                continue

            if not sentences:
                continue

            c_url = chap.url.strip()
            # PC DB의 해당 URL에 이미 존재하는 (pid, original) 목록 조회
            cursor.execute("SELECT pid, original FROM translations WHERE url = ?", (c_url,))
            existing_items = set((row[0], row[1]) for row in cursor.fetchall())

            missing_sentences = []
            for s in sentences:
                if isinstance(s, dict):
                    s_pid = s.get('pid')
                    s_orig = s.get('original')
                elif isinstance(s, (list, tuple)) and len(s) >= 4:
                    s_pid = s[2]
                    s_orig = s[3]
                else:
                    continue

                if (s_pid, s_orig) not in existing_items:
                    missing_sentences.append(s)

            if not missing_sentences:
                skipped_chapters_count += 1
                continue

            # PC에 없는 문장들만 안전하게 INSERT OR IGNORE
            for s in missing_sentences:
                if isinstance(s, dict):
                    s_pid = s.get('pid')
                    s_orig = s.get('original')
                    s_trans = s.get('translated')
                    s_time = s.get('timestamp') or now_ts
                    s_folder = s.get('folderName') or chap.book_name
                    s_title = s.get('title') or chap.title
                    s_toc = s.get('toc_sort_order') if s.get('toc_sort_order') is not None else chap.sort_order
                else:
                    s_pid = s[2]
                    s_orig = s[3]
                    s_trans = s[4] if len(s) > 4 else None
                    s_time = s[5] if len(s) > 5 and s[5] else now_ts
                    s_folder = (s[6] if len(s) > 6 and s[6] else chap.book_name)
                    s_title = (s[7] if len(s) > 7 and s[7] else chap.title)
                    s_toc = s[8] if len(s) > 8 and s[8] is not None else chap.sort_order

                cursor.execute("""
                    INSERT OR IGNORE INTO translations 
                    (url, pid, original, translated, timestamp, folderName, title, toc_sort_order)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (c_url, s_pid, s_orig, s_trans, s_time, s_folder, s_title, s_toc))
                if cursor.rowcount > 0:
                    rescued_sentences_count += 1

            # applied_urls 등록
            cursor.execute("""
                INSERT OR IGNORE INTO applied_urls (url)
                VALUES (?)
            """, (c_url,))

            # url_metadata 등록
            cursor.execute("""
                INSERT OR IGNORE INTO url_metadata (url, sort_order, first_accessed_at)
                VALUES (?, ?, ?)
            """, (c_url, chap.sort_order, now_ts))

            rescued_chapters_count += 1
            rescued_details.append({
                "book": chap.book_name,
                "chapter": chap.title,
                "url": c_url,
                "rescued_count": len(missing_sentences)
            })

        conn.commit()

        # FTS5 가상 검색 인덱스 rebuild 1회 수행 (복원된 번역문 검색 색인 반영)
        try:
            cursor.execute("INSERT INTO translations_fts(translations_fts) VALUES('rebuild');")
            conn.commit()
            logger.info("[Rescue] translations_fts search index rebuilt successfully.")
        except Exception as fts_err:
            logger.warning(f"[Rescue] FTS rebuild warning: {fts_err}")

        logger.info(
            f"[Rescue Complete] Rescued {rescued_chapters_count} chapters, "
            f"{rescued_sentences_count} sentences. Skipped {skipped_chapters_count} existing chapters."
        )

        return {
            "status": "success",
            "message": f"복구 완료! {rescued_chapters_count}개 챕터 ({rescued_sentences_count}건 문장) 복원 완료 (기존 {skipped_chapters_count}개 챕터 보존)",
            "rescued_chapters": rescued_chapters_count,
            "rescued_sentences": rescued_sentences_count,
            "skipped_chapters": skipped_chapters_count,
            "details": rescued_details
        }
    except Exception as e:
        conn.rollback()
        logger.error(f"Error in rescue_from_mobile: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"복구 중 서버 오류: {e}")
    finally:
        conn.close()


@router.get("/tts-pack")
def get_chapter_tts_audio(book: str, chapter: str):
    """
    [PC -> 모바일 TTS 전송] (사용자 코멘트 반영)
    PC에서 고품질로 생성된 챕터별 TTS 오디오 파일이 보관된 디렉토리에서
    해당 챕터의 오디오(예: mp3/opus)를 압축/스트리밍하여 모바일 앱으로 전송합니다.
    """
    decoded_book = os.path.basename(unquote(book).replace("\\", "/"))
    decoded_chapter = unquote(chapter)

    # PC 서버 내 TTS 오디오 저장 디렉토리 (기본값: server/tts_cache/)
    base_data = getattr(settings, 'data_dir', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data"))
    base_tts_cache = os.path.abspath(os.path.join(base_data, "tts_cache"))
    tts_dir = os.path.abspath(os.path.join(base_tts_cache, decoded_book))

    # Path traversal 방어: base_tts_cache 하위 디렉토리인지 검증
    if not tts_dir.startswith(base_tts_cache):
        raise HTTPException(status_code=400, detail="Invalid book path")

    safe_filename = "".join(c for c in decoded_chapter if c.isalnum() or c in (' ', '_', '-')).rstrip()
    
    # mp3, m4a, ogg 탐색
    found_path = None
    for ext in [".mp3", ".m4a", ".ogg", ".opus"]:
        candidate = os.path.abspath(os.path.join(tts_dir, f"{safe_filename}{ext}"))
        if candidate.startswith(base_tts_cache) and os.path.exists(candidate):
            found_path = candidate
            break

    if not found_path:
        raise HTTPException(status_code=404, detail=f"TTS audio not found for book: {decoded_book}, chapter: {decoded_chapter}")

    def iterfile():
        with open(found_path, "rb") as f:
            while chunk := f.read(64 * 1024):
                yield chunk

    media_type = "audio/mpeg" if found_path.endswith(".mp3") else "audio/ogg"
    headers = {
        'Content-Disposition': f'inline; filename="{os.path.basename(found_path)}"',
        'Content-Length': str(os.path.getsize(found_path)),
        'Cache-Control': 'public, max-age=86400'
    }
    return StreamingResponse(iterfile(), media_type=media_type, headers=headers)
