"""
LANOVEL 관심 연재작 신간 자동 감지 워처 서비스.
- watch_updates = 1 로 구독된 작품만 주기적으로 원격 목차(TOC)와 번역 DB를 대조합니다.
- 신규 회차가 감지되면 모바일/웹 SSE 알림을 발송하고, auto_enqueue = 1 인 경우
  일일 쿼터 여유를 확인하여 번역 대기열(novel_queue)에 자동 등록합니다.
"""

from fastapi import HTTPException
import logging
import time
from typing import Any, Dict, List, Optional

from server.database import get_sqlite_conn
from server.platforms import fetch_episodes_for_work, normalize_episode_key, normalize_overview_url
from server.services.revision_sentinel_service import (
    recompute_book_revision_counts,
    sync_remote_toc_snapshots,
)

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


def _is_takedown_http_error(exc: Exception) -> bool:
    if isinstance(exc, HTTPException):
        detail_str = str(exc.detail or "")
        return exc.status_code in (404, 410) or "404" in detail_str or "410" in detail_str
    resp = getattr(exc, "response", None)
    if resp is not None and getattr(resp, "status_code", None) in (404, 410):
        return True
    msg = str(exc)
    return "404 Client Error" in msg or "410 Client Error" in msg


def check_book_updates(folder_name: str, allow_auto_enqueue: bool = True) -> Dict[str, Any]:
    """단일 작품의 원격 목차와 DB 번역 회차를 비교해 신규·개고·삭제 회차를 감지합니다."""
    conn = get_sqlite_conn(as_dict=True)
    now_ts = int(time.time())
    takedown_hit = False
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT watch_updates, auto_enqueue, overview_url, new_episodes_count,
                   missing_episodes_count, revised_episodes_count, takedown_alert
            FROM book_activity
            WHERE folderName = ?
            """,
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
                "missing_episodes_count": int(act.get("missing_episodes_count") or 0),
                "revised_episodes_count": int(act.get("revised_episodes_count") or 0),
                "takedown_alert": bool(act.get("takedown_alert") or 0),
                "work_unavailable": False,
            }

        try:
            episodes = fetch_episodes_for_work(overview_url)
        except Exception as exc:
            if _is_takedown_http_error(exc):
                takedown_hit = True
                prev_alert = int(act.get("takedown_alert") or 0)
                recompute_book_revision_counts(conn, folder_name, force_takedown_alert=True)
                cur.execute(
                    """
                    UPDATE book_activity
                    SET last_checked_at = ?, overview_url = COALESCE(overview_url, ?)
                    WHERE folderName = ?
                    """,
                    (now_ts, overview_url, folder_name),
                )
                conn.commit()
                if prev_alert == 0:
                    try:
                        from server.notifications import record_notification
                        record_notification(
                            title=f"🚨 [{folder_name}] 연재처 작품 접근 불가 (404/410)",
                            message="서적화 비공개 또는 작품 삭제 가능성이 있습니다. 즉시 확인하세요.",
                            event_type="novel_takedown",
                            book_title=folder_name,
                            click_url="/v2/integrity",
                            priority="high",
                        )
                    except Exception as ne:
                        logger.warning(f"[Watcher] 삭제 경보 알림 실패: {ne}")
                return {
                    "folder_name": folder_name,
                    "checked": False,
                    "reason": f"연재처 작품 접근 불가: {exc}",
                    "overview_url": overview_url,
                    "new_episodes_count": 0,
                    "missing_episodes_count": int(act.get("missing_episodes_count") or 0),
                    "revised_episodes_count": int(act.get("revised_episodes_count") or 0),
                    "takedown_alert": True,
                    "work_unavailable": True,
                    "last_checked_at": now_ts,
                }
            raise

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
        prev_missing_count = int(act.get("missing_episodes_count") or 0)
        prev_revised_count = int(act.get("revised_episodes_count") or 0)

        sentinel_res = sync_remote_toc_snapshots(
            conn=conn,
            folder_name=folder_name,
            overview_url=overview_url,
            episodes=episodes,
            now_ts=now_ts,
        )

        # 부분 스크래핑(prev>=5, now=0) 시 remote_episode_count를 0으로 덮어쓰지 않음
        if not sentinel_res.get("partial_scrape_guarded"):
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
        if not takedown_hit:
            conn.close()
        else:
            try:
                conn.close()
            except Exception:
                pass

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

    is_guarded = bool(sentinel_res.get("partial_scrape_guarded"))
    missing_count = prev_missing_count if is_guarded else int(sentinel_res.get("missing_count") or 0)
    revised_count = prev_revised_count if is_guarded else int(sentinel_res.get("revised_count") or 0)

    if missing_count > 0 and missing_count > prev_missing_count:
        try:
            from server.notifications import record_notification
            record_notification(
                title=f"🚨 [{folder_name}] 원격 회차 {missing_count}화 삭제·비공개 감지",
                message="서적화 또는 연재처 비공개 가능성이 있습니다. 미수집 회차 긴급 피난을 권장합니다.",
                event_type="novel_takedown",
                book_title=folder_name,
                click_url="/v2/integrity",
                priority="high",
            )
        except Exception as ne:
            logger.warning(f"[Watcher] 삭제 감지 알림 실패: {ne}")

    if revised_count > 0 and revised_count > prev_revised_count:
        try:
            from server.notifications import record_notification
            record_notification(
                title=f"✏️ [{folder_name}] 작가 개고·제목변경 {revised_count}화 감지",
                message="원문이 수정된 회차가 있습니다. 차분(Delta) 재번역으로 변경 문단만 갱신할 수 있습니다.",
                event_type="novel_revision",
                book_title=folder_name,
                click_url="/v2/integrity",
                priority="high",
            )
        except Exception as ne:
            logger.warning(f"[Watcher] 개고 감지 알림 실패: {ne}")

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
        "missing_episodes_count": missing_count,
        "missing_episodes": (sentinel_res.get("missing_episodes") or [])[:20],
        "revised_episodes_count": revised_count,
        "revised_episodes": (sentinel_res.get("revised_episodes") or [])[:20],
        "title_changed_episodes": (sentinel_res.get("title_changed_episodes") or [])[:20],
        "takedown_alert": missing_count > 0,
        "work_unavailable": False,
        "partial_scrape_guarded": bool(sentinel_res.get("partial_scrape_guarded")),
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
                   last_checked_at, remote_episode_count, new_episodes_count,
                   missing_episodes_count, revised_episodes_count, takedown_alert
            FROM book_activity
            WHERE watch_updates = 1
               OR COALESCE(new_episodes_count, 0) > 0
               OR COALESCE(missing_episodes_count, 0) > 0
               OR COALESCE(revised_episodes_count, 0) > 0
               OR COALESCE(takedown_alert, 0) = 1
            ORDER BY COALESCE(takedown_alert, 0) DESC,
                     COALESCE(missing_episodes_count, 0) DESC,
                     COALESCE(revised_episodes_count, 0) DESC,
                     COALESCE(new_episodes_count, 0) DESC,
                     folderName ASC
            """
        )
        return cur.fetchall()
    finally:
        conn.close()
