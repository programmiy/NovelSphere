"""
LANOVEL 관심 연재작 신간 자동 감지 워처 서비스.
- watch_updates = 1 로 구독된 작품만 주기적으로 원격 목차(TOC)와 번역 DB를 대조합니다.
- 신규 회차가 감지되면 모바일/웹 SSE 알림을 발송하고, auto_enqueue = 1 인 경우
  일일 쿼터 여유를 확인하여 번역 대기열(novel_queue)에 자동 등록합니다.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from server.database import get_sqlite_conn
from server.platforms import fetch_episodes_for_work, normalize_episode_key, normalize_overview_url

logger = logging.getLogger(__name__)


def infer_overview_url_for_book(conn, folder_name: str) -> Optional[str]:
    """book_activity.overview_url -> summary_source_url -> translations.url 순으로 개요 URL을 추론합니다."""
    cur = conn.cursor()
    cur.execute(
        "SELECT overview_url, summary_source_url FROM book_activity WHERE folderName = ?",
        (folder_name,),
    )
    row = cur.fetchone()
    if row:
        ov = row["overview_url"] if isinstance(row, dict) else row[0]
        su = row["summary_source_url"] if isinstance(row, dict) else row[1]
        for candidate in (ov, su):
            if candidate:
                info = normalize_overview_url(str(candidate))
                if info:
                    return info.overview_url

    cur.execute(
        "SELECT url FROM translations WHERE folderName = ? AND url IS NOT NULL AND url != '' LIMIT 5",
        (folder_name,),
    )
    for r in cur.fetchall():
        u = r["url"] if isinstance(r, dict) else r[0]
        info = normalize_overview_url(str(u or ""))
        if info:
            return info.overview_url
    return None


def check_book_updates(folder_name: str, allow_auto_enqueue: bool = True) -> Dict[str, Any]:
    """단일 작품의 원격 목차와 DB 번역 회차를 비교해 신규 회차를 감지합니다."""
    conn = get_sqlite_conn(as_dict=True)
    now_ts = int(time.time())
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT watch_updates, auto_enqueue, overview_url, new_episodes_count FROM book_activity WHERE folderName = ?",
            (folder_name,),
        )
        act = cur.fetchone() or {}
        overview_url = (act.get("overview_url") or "").strip()
        if not overview_url:
            overview_url = infer_overview_url_for_book(conn, folder_name) or ""

        if not overview_url:
            return {
                "folder_name": folder_name,
                "checked": False,
                "reason": "개요 URL을 찾을 수 없습니다.",
                "new_episodes_count": 0,
            }

        episodes = fetch_episodes_for_work(overview_url)
        cur.execute(
            """
            SELECT DISTINCT url
            FROM translations
            WHERE folderName = ? AND url IS NOT NULL AND url != ''
              AND translated IS NOT NULL AND translated != ''
            """,
            (folder_name,),
        )
        translated_keys = {normalize_episode_key(r["url"]) for r in cur.fetchall() if r.get("url")}

        new_episodes = [
            ep for ep in episodes
            if normalize_episode_key(ep.get("url", "")) not in translated_keys
        ]
        new_count = len(new_episodes)
        remote_count = len(episodes)
        prev_new_count = int(act.get("new_episodes_count") or 0)

        cur.execute(
            """
            INSERT INTO book_activity (folderName, overview_url, last_checked_at, remote_episode_count, new_episodes_count)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(folderName) DO UPDATE SET
                overview_url = COALESCE(excluded.overview_url, book_activity.overview_url),
                last_checked_at = excluded.last_checked_at,
                remote_episode_count = excluded.remote_episode_count,
                new_episodes_count = excluded.new_episodes_count
            """,
            (folder_name, overview_url, now_ts, remote_count, new_count),
        )
        conn.commit()
    finally:
        conn.close()

    if new_count > 0 and new_count > prev_new_count:
        try:
            from server.notifications import record_notification
            first_ep = new_episodes[0].get("title") or ""
            record_notification(
                title=f"🆕 [{folder_name}] 신규 {new_count}화 업데이트",
                message=f"미번역 신규 회차 {new_count}화 감지 ({first_ep})" if first_ep else f"미번역 신규 회차 {new_count}화 감지",
                event_type="novel_update",
                book_title=folder_name,
                chapter_title=first_ep or None,
                click_url="/",
                priority="high",
            )
        except Exception as ne:
            logger.warning(f"[Watcher] 신간 알림 발송 실패: {ne}")

    enqueued = False
    if allow_auto_enqueue and int(act.get("auto_enqueue") or 0) == 1 and new_count > 0:
        try:
            from server.quota import get_quota_summary
            q = get_quota_summary()
            remaining = int(q.get("quota_limit", 500)) - int(q.get("api_calls_today", 0))
            if remaining >= 20:
                from server.routers.remote import runner
                runner.add_urls([overview_url])
                enqueued = True
        except Exception as qe:
            logger.warning(f"[Watcher] 자동 큐 등록 실패 ({folder_name}): {qe}")

    return {
        "folder_name": folder_name,
        "checked": True,
        "overview_url": overview_url,
        "remote_episode_count": remote_count,
        "new_episodes_count": new_count,
        "new_episodes": new_episodes[:10],
        "auto_enqueued": enqueued,
        "last_checked_at": now_ts,
    }


def check_all_watched_books(delay_between_sec: float = 2.0) -> Dict[str, Any]:
    """watch_updates = 1로 구독 중인 작품들을 순차 점검합니다."""
    conn = get_sqlite_conn(as_dict=True)
    try:
        cur = conn.cursor()
        cur.execute("SELECT folderName FROM book_activity WHERE watch_updates = 1 ORDER BY folderName ASC")
        watched = [r["folderName"] for r in cur.fetchall() if r.get("folderName")]
    finally:
        conn.close()

    results: List[Dict[str, Any]] = []
    for idx, folder in enumerate(watched):
        if idx > 0 and delay_between_sec > 0:
            time.sleep(delay_between_sec)
        try:
            res = check_book_updates(folder)
            results.append(res)
        except Exception as e:
            logger.warning(f"[Watcher] '{folder}' 신간 확인 실패: {e}")
            results.append({"folder_name": folder, "checked": False, "reason": str(e), "new_episodes_count": 0})

    return {
        "watched_count": len(watched),
        "updated_books": sum(1 for r in results if (r.get("new_episodes_count") or 0) > 0),
        "results": results,
    }


def get_watcher_status_list() -> List[Dict[str, Any]]:
    """구독 중인 작품 현황 목록을 반환합니다."""
    conn = get_sqlite_conn(as_dict=True)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT folderName, watch_updates, auto_enqueue, overview_url,
                   last_checked_at, remote_episode_count, new_episodes_count
            FROM book_activity
            WHERE watch_updates = 1 OR COALESCE(new_episodes_count, 0) > 0
            ORDER BY COALESCE(new_episodes_count, 0) DESC, folderName ASC
            """
        )
        return cur.fetchall()
    finally:
        conn.close()
