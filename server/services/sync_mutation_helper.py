"""
LANOVEL 동기화 변이(Mutation) 헬퍼 모듈.
부분 문단 삭제/제외 시 챕터 전체 Tombstone 오발행을 방지하고,
잔여 문단이 존재할 경우 대표 문단의 updated_at만 갱신하여 모바일 증분 동기화(/api/sync/pull)가
해당 회차를 안전하게 재패킹·덮어쓰도록 유도합니다.
"""

import logging
import time
from typing import Dict, Iterable, Optional, Set, Tuple, Any

logger = logging.getLogger(__name__)


def _normalize_url_folder_pairs(
    affected_items: Iterable[Any],
) -> Dict[str, Optional[str]]:
    """(url, folderName) 또는 url 문자열 목록을 clean_url -> folderName 매핑으로 정규화합니다."""
    url_map: Dict[str, Optional[str]] = {}
    for entry in affected_items:
        if isinstance(entry, (tuple, list)):
            raw_url = entry[0] if len(entry) > 0 else None
            folder = entry[1] if len(entry) > 1 else None
        else:
            raw_url = entry
            folder = None

        if not raw_url:
            continue
        clean_url = str(raw_url).split("#")[0].strip()
        if not clean_url:
            continue

        if clean_url not in url_map or (not url_map[clean_url] and folder):
            url_map[clean_url] = folder
    return url_map


def notify_chapter_paragraphs_deleted(
    conn_or_session: Any,
    affected_items: Iterable[Any],
    now_ts: Optional[int] = None,
) -> Dict[str, int]:
    """
    translations 테이블에서 문단이 삭제된 회차들을 점검하여 모바일 증분 동기화 상태를 정합화합니다.

    - 해당 회차(url)에 잔여 문단이 0개면: record_tombstone("chapter", url, parent_scope=folder) 발행
    - 해당 회차(url)에 잔여 문단이 1개 이상이면: 대표 문단 1건의 updated_at만 now_ts로 터치하여
      원본 timestamp(오늘 번역 통계)를 보존한 채 /api/sync/pull이 최신 챕터 BLOB을 재전송하게 함
    """
    url_map = _normalize_url_folder_pairs(affected_items)
    if not url_map:
        return {"tombstones": 0, "touched_chapters": 0}

    ts = int(now_ts if now_ts is not None else time.time())
    is_raw_conn = hasattr(conn_or_session, "cursor")

    tombstone_targets = []
    touched_chapters = 0

    if is_raw_conn:
        cur = conn_or_session.cursor()
        for clean_url, folder_name in url_map.items():
            cur.execute(
                "SELECT COUNT(*), MIN(id) FROM translations WHERE url = ?",
                (clean_url,),
            )
            row = cur.fetchone()
            if isinstance(row, dict):
                vals = list(row.values())
                remaining_cnt = int(vals[0] or 0)
                min_id = vals[1]
            elif row:
                remaining_cnt = int(row[0] or 0)
                min_id = row[1]
            else:
                remaining_cnt = 0
                min_id = None

            if remaining_cnt == 0:
                tombstone_targets.append((clean_url, folder_name))
            elif min_id is not None:
                cur.execute(
                    "UPDATE translations SET updated_at = ? WHERE id = ?",
                    (ts, min_id),
                )
                touched_chapters += 1
        cur.close()
    else:
        from sqlalchemy import func
        from server.models import Translation

        for clean_url, folder_name in url_map.items():
            row = (
                conn_or_session.query(
                    func.count(Translation.id),
                    func.min(Translation.id),
                )
                .filter(Translation.url == clean_url)
                .first()
            )
            remaining_cnt = int((row[0] if row else 0) or 0)
            min_id = row[1] if row else None

            if remaining_cnt == 0:
                tombstone_targets.append((clean_url, folder_name))
            elif min_id is not None:
                conn_or_session.query(Translation).filter(Translation.id == min_id).update(
                    {Translation.updated_at: ts},
                    synchronize_session=False,
                )
                touched_chapters += 1

    if tombstone_targets:
        if is_raw_conn:
            cur = conn_or_session.cursor()
            try:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS deleted_records (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        entity_type TEXT NOT NULL,
                        entity_id TEXT NOT NULL,
                        parent_scope TEXT,
                        deleted_at INTEGER NOT NULL
                    )
                """)
                for clean_url, folder_name in tombstone_targets:
                    cur.execute(
                        """
                        INSERT INTO deleted_records (entity_type, entity_id, parent_scope, deleted_at)
                        VALUES (?, ?, ?, ?)
                        """,
                        ("chapter", clean_url, folder_name, ts),
                    )
            finally:
                cur.close()
        else:
            from server.models import DeletedRecord

            for clean_url, folder_name in tombstone_targets:
                conn_or_session.add(
                    DeletedRecord(
                        entity_type="chapter",
                        entity_id=clean_url,
                        parent_scope=folder_name,
                        deleted_at=ts,
                    )
                )

    return {
        "tombstones": len(tombstone_targets),
        "touched_chapters": touched_chapters,
    }
