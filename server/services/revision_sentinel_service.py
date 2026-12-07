"""
#7 작가 개고(改稿)·서적화 삭제 감지기 & 차분(Delta) 재번역 서비스.

- 원격 연재처 목차 스냅샷(remote_toc_snapshots)과 로컬 DB를 비교해
  회차 삭제/비공개(missing), 개고(revised), 제목 변경(title_changed)을 추적합니다.
- 회차 비공개 징후 시 Gemini 쿼터 0회로 원문만 긴급 수집(start_emergency_evacuation)할 수 있으며,
  기존 서재 분류(일반/검열)를 원치 않게 변경하지 않도록 register_manual 옵션을 제공합니다.
- 개고된 회차는 difflib 문단 Diff로 변경/추가 문단만 부분 번역(hdTrans 또는 Gemini)하여
  기존 수제 교정·timestamp를 보존하고 UniqueConstraint 충돌 없이 2단계 PID 리매핑을 수행합니다.
"""

from datetime import datetime, timezone
import difflib
import json
import logging
import math
import re
import time
import uuid
import zoneinfo
from typing import Any, Dict, List, Optional, Set, Tuple

import server.database as sdb
from server.backup_utils import record_legitimate_deletion
from server.models import IntegrityUndoLog, RemoteTocSnapshot, Translation, TranslationTrash
from server.platforms import normalize_episode_key, normalize_overview_url
from server.quota import get_quota_summary, invalidate_quota_cache
from server.security import is_safe_external_url
from server.services.collector_service import fetch_episode_paragraphs, raw_collector
from server.services.glossary_context_service import extract_matching_glossary
from server.services.hdtrans_service import is_hdtrans_available, translate_paragraphs as hdtrans_translate_paragraphs
from server.services.reviewed_service import reviewed_service
from server.services.status_window_service import _row_pid_sort_key
from server.services.sync_mutation_helper import notify_chapter_paragraphs_deleted
from server.services.translation_engine import (
    _build_translation_prompt,
    call_gemini_api,
    is_safety_blocked,
    parse_translation_response,
    post_process_translated_text,
)
from server.settings import settings

logger = logging.getLogger(__name__)

_JST_TZ = zoneinfo.ZoneInfo("Asia/Tokyo")
_SOFT_CHAR_LIMIT = 1840
_SOFT_PARA_LIMIT = 50


def parse_remote_timestamp(raw_str: Optional[str]) -> Optional[int]:
    """원격 연재처 날짜/시간 문자열을 Unix Epoch 초(int)로 변환합니다."""
    txt = (raw_str or "").strip()
    if not txt:
        return None

    # ISO-8601
    if "T" in txt or txt.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$", txt):
        try:
            iso = txt[:-1] + "+00:00" if txt.endswith("Z") else txt
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_JST_TZ)
            return int(dt.astimezone(timezone.utc).timestamp())
        except Exception:
            pass

    patterns = (
        (r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?", True),
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日\s+(\d{1,2}):(\d{2})", True),
        (r"(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})", False),
        (r"(\d{4})年(\d{1,2})月(\d{1,2})日", False),
    )
    for pat, has_time in patterns:
        m = re.search(pat, txt)
        if m:
            try:
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
                hh = int(m.group(4)) if has_time and m.group(4) else 0
                mm = int(m.group(5)) if has_time and m.group(5) else 0
                ss = int(m.group(6)) if has_time and len(m.groups()) >= 6 and m.group(6) else 0
                dt = datetime(y, mo, d, hh, mm, ss, tzinfo=_JST_TZ)
                return int(dt.astimezone(timezone.utc).timestamp())
            except Exception:
                return None
    return None


def recompute_book_revision_counts(
    conn: Any,
    folder_name: str,
    force_takedown_alert: Optional[bool] = None,
) -> Tuple[int, int]:
    """remote_toc_snapshots 집계 결과를 book_activity에 반영합니다."""
    cur = conn.cursor()
    cur.execute(
        """
        SELECT
            SUM(CASE WHEN status = 'missing' THEN 1 ELSE 0 END) AS missing_cnt,
            SUM(CASE WHEN status IN ('revised', 'title_changed') THEN 1 ELSE 0 END) AS revised_cnt
        FROM remote_toc_snapshots
        WHERE folder_name = ?
        """,
        (folder_name,),
    )
    row = cur.fetchone()
    if isinstance(row, dict):
        missing_cnt = int(row.get("missing_cnt") or 0)
        revised_cnt = int(row.get("revised_cnt") or 0)
    elif row:
        missing_cnt = int(row[0] or 0)
        revised_cnt = int(row[1] or 0)
    else:
        missing_cnt = 0
        revised_cnt = 0

    takedown = 1 if (force_takedown_alert is True or missing_cnt > 0) else 0
    cur.execute(
        """
        INSERT INTO book_activity (folderName, missing_episodes_count, revised_episodes_count, takedown_alert)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(folderName) DO UPDATE SET
            missing_episodes_count = excluded.missing_episodes_count,
            revised_episodes_count = excluded.revised_episodes_count,
            takedown_alert = excluded.takedown_alert
        """,
        (folder_name, missing_cnt, revised_cnt, takedown),
    )
    return missing_cnt, revised_cnt


def _same_work(overview_url: str, ep_url: str) -> bool:
    ov = normalize_overview_url(overview_url)
    ep = normalize_overview_url(ep_url)
    if ov and ep:
        return ov.site == ep.site and ov.work_id == ep.work_id
    return False


def sync_remote_toc_snapshots(
    conn: Any,
    folder_name: str,
    overview_url: str,
    episodes: List[Dict[str, Any]],
    now_ts: int,
) -> Dict[str, Any]:
    """
    원격 목차 스냅샷을 갱신하고 개고/제목변경/삭제 회차 목록을 반환합니다.
    - prev_remote_count >= 5 인데 remote_count == 0 이면 부분 스크래핑 오탐 방지를 위해 건너뜁니다.
    """
    cur = conn.cursor()
    cur.execute("SELECT remote_episode_count FROM book_activity WHERE folderName = ?", (folder_name,))
    act_row = cur.fetchone() or {}
    prev_remote_count = int(
        (act_row.get("remote_episode_count") if isinstance(act_row, dict) else act_row[0]) or 0
    )

    if prev_remote_count >= 5 and len(episodes) == 0:
        logger.warning(f"[RevisionSentinel] '{folder_name}' 부분/빈 목차 감지(prev={prev_remote_count}, now=0) - 삭제 판정 보류")
        return {
            "partial_scrape_guarded": True,
            "missing_episodes": [],
            "revised_episodes": [],
            "title_changed_episodes": [],
            "missing_count": 0,
            "revised_count": 0,
        }

    # 로컬 DB 회차 및 최대 timestamp 맵 구축
    cur.execute(
        """
        SELECT url, MAX(timestamp) AS max_ts, MAX(title) AS local_title
        FROM translations
        WHERE folderName = ? AND url IS NOT NULL AND url != ''
        GROUP BY url
        """,
        (folder_name,),
    )
    local_ep_max_ts: Dict[str, int] = {}
    local_ep_raw_urls: Dict[str, str] = {}
    local_ep_titles: Dict[str, str] = {}
    for lr in cur.fetchall():
        u = lr["url"] if isinstance(lr, dict) else lr[0]
        mts = int((lr["max_ts"] if isinstance(lr, dict) else lr[1]) or 0)
        lt = (lr["local_title"] if isinstance(lr, dict) else lr[2]) or ""
        ek = normalize_episode_key(u)
        if not ek:
            continue
        if ek not in local_ep_max_ts or mts > local_ep_max_ts[ek]:
            local_ep_max_ts[ek] = mts
            local_ep_raw_urls[ek] = u
            local_ep_titles[ek] = lt

    # 기존 스냅샷 로드
    cur.execute(
        """
        SELECT id, episode_key, episode_url, remote_title, remote_updated_at, is_revised, status
        FROM remote_toc_snapshots
        WHERE folder_name = ?
        """,
        (folder_name,),
    )
    existing_snaps: Dict[str, Dict[str, Any]] = {}
    for sr in cur.fetchall():
        d = sr if isinstance(sr, dict) else {
            "id": sr[0],
            "episode_key": sr[1],
            "episode_url": sr[2],
            "remote_title": sr[3],
            "remote_updated_at": sr[4],
            "is_revised": sr[5],
            "status": sr[6],
        }
        existing_snaps[d["episode_key"]] = d

    remote_keys: Set[str] = set()
    missing_episodes: List[Dict[str, Any]] = []
    revised_episodes: List[Dict[str, Any]] = []
    title_changed_episodes: List[Dict[str, Any]] = []

    for ep in episodes:
        ep_url = (ep.get("url") or "").strip()
        ek = normalize_episode_key(ep_url)
        if not ek:
            continue
        remote_keys.add(ek)
        r_title = (ep.get("title") or "").strip()
        r_upd = (ep.get("updated_at") or "").strip() or None
        r_is_rev = 1 if ep.get("is_revised") else 0
        has_local = ek in local_ep_max_ts

        prev = existing_snaps.get(ek)
        if prev is None:
            new_status = "present"
            if has_local and r_is_rev:
                local_ts = local_ep_max_ts[ek]
                parsed_upd = parse_remote_timestamp(r_upd)
                if local_ts > 0 and parsed_upd is not None and parsed_upd > local_ts + 300:
                    new_status = "revised"

            cur.execute(
                """
                INSERT INTO remote_toc_snapshots (
                    folder_name, episode_key, episode_url, remote_title,
                    remote_updated_at, is_revised, status, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (folder_name, ek, ep_url, r_title, r_upd, r_is_rev, new_status, now_ts, now_ts),
            )
            if new_status == "revised":
                revised_episodes.append({"url": ep_url, "title": r_title, "updated_at": r_upd, "status": "revised"})
        else:
            prev_status = prev.get("status") or "present"
            prev_upd = (prev.get("remote_updated_at") or "").strip() or None
            prev_title = (prev.get("remote_title") or "").strip()
            prev_is_rev = int(prev.get("is_revised") or 0)

            next_status = prev_status
            if prev_status in ("missing", "archived_missing"):
                next_status = "present"

            upd_changed = bool(r_upd and prev_upd and r_upd != prev_upd)
            newly_flagged_rev = bool(r_is_rev == 1 and prev_is_rev == 0)
            if has_local and (upd_changed or newly_flagged_rev):
                next_status = "revised"
            elif has_local and r_title and prev_title and r_title != prev_title and next_status != "revised":
                next_status = "title_changed"

            cur.execute(
                """
                UPDATE remote_toc_snapshots
                SET episode_url = ?, remote_title = ?, remote_updated_at = ?,
                    is_revised = ?, status = ?, last_seen_at = ?
                WHERE id = ?
                """,
                (ep_url, r_title, r_upd, r_is_rev, next_status, now_ts, prev["id"]),
            )
            if next_status == "revised":
                revised_episodes.append({"url": ep_url, "title": r_title, "updated_at": r_upd, "status": "revised"})
            elif next_status == "title_changed":
                title_changed_episodes.append({"url": ep_url, "title": r_title, "prev_title": prev_title, "status": "title_changed"})

    # 2. 원격 목차에서 사라진 회차(missing) 판정
    # 스냅샷에 있었는데 사라진 회차
    for ek, prev in existing_snaps.items():
        if ek in remote_keys:
            continue
        if prev.get("status") == "archived_missing":
            continue
        if ek not in local_ep_raw_urls:
            # 로컬 번역이 없고 단순히 미래 미수집 회차였다면 missing 알림 대상 제외
            continue
        if not _same_work(overview_url, prev.get("episode_url") or ek):
            continue
        cur.execute(
            "UPDATE remote_toc_snapshots SET status = 'missing' WHERE id = ?",
            (prev["id"],),
        )
        missing_episodes.append({
            "url": local_ep_raw_urls.get(ek) or prev.get("episode_url") or ek,
            "title": prev.get("remote_title") or local_ep_titles.get(ek) or "",
            "status": "missing",
        })

    # 스냅샷에 없던 로컬 회차가 이미 원격에서 사라진 상태 (동일 작품 URL만 비교)
    if episodes:
        for ek, raw_u in local_ep_raw_urls.items():
            if ek in remote_keys or ek in existing_snaps:
                continue
            if not _same_work(overview_url, raw_u):
                continue
            lt = local_ep_titles.get(ek) or ""
            cur.execute(
                """
                INSERT INTO remote_toc_snapshots (
                    folder_name, episode_key, episode_url, remote_title,
                    remote_updated_at, is_revised, status, first_seen_at, last_seen_at
                ) VALUES (?, ?, ?, ?, NULL, 0, 'missing', ?, ?)
                """,
                (folder_name, ek, raw_u, lt, now_ts, now_ts),
            )
            missing_episodes.append({"url": raw_u, "title": lt, "status": "missing"})

    missing_cnt, revised_cnt = recompute_book_revision_counts(conn, folder_name)
    return {
        "partial_scrape_guarded": False,
        "missing_episodes": missing_episodes,
        "revised_episodes": revised_episodes,
        "title_changed_episodes": title_changed_episodes,
        "missing_count": missing_cnt,
        "revised_count": revised_cnt,
    }


def list_revision_alerts(folder_name: Optional[str] = None, include_acked: bool = False) -> Dict[str, Any]:
    """개고/제목변경/삭제 의심 회차 알림 목록을 조회합니다."""
    conn = sdb.get_sqlite_conn(as_dict=True)
    try:
        cur = conn.cursor()
        clauses = []
        params: List[Any] = []
        if include_acked:
            clauses.append("status != 'present'")
        else:
            clauses.append("status IN ('missing', 'revised', 'title_changed')")
        if folder_name:
            clauses.append("folder_name = ?")
            params.append(folder_name)

        where_sql = " AND ".join(clauses)
        cur.execute(
            f"""
            SELECT id, folder_name, episode_key, episode_url, remote_title,
                   remote_updated_at, is_revised, status, first_seen_at, last_seen_at, revision_ack_at
            FROM remote_toc_snapshots
            WHERE {where_sql}
            ORDER BY
                CASE status
                    WHEN 'missing' THEN 0
                    WHEN 'revised' THEN 1
                    WHEN 'title_changed' THEN 2
                    ELSE 3
                END ASC,
                last_seen_at DESC,
                id DESC
            """,
            tuple(params),
        )
        rows = cur.fetchall()
        cur.execute(
            """
            SELECT folderName, takedown_alert, missing_episodes_count, revised_episodes_count, overview_url, last_checked_at
            FROM book_activity
            WHERE takedown_alert = 1 OR COALESCE(missing_episodes_count, 0) > 0 OR COALESCE(revised_episodes_count, 0) > 0
            ORDER BY folderName ASC
            """
        )
        book_alerts = cur.fetchall()
    finally:
        conn.close()

    missing = sum(1 for r in rows if r.get("status") == "missing")
    revised = sum(1 for r in rows if r.get("status") == "revised")
    title_changed = sum(1 for r in rows if r.get("status") == "title_changed")
    affected_books = sorted({r.get("folder_name") for r in rows if r.get("folder_name")} | {b.get("folderName") for b in book_alerts if b.get("folderName")})

    return {
        "items": rows,
        "book_alerts": book_alerts,
        "summary": {
            "total": len(rows),
            "missing": missing,
            "revised": revised,
            "title_changed": title_changed,
            "books_affected": len(affected_books),
            "takedown_books": sum(1 for b in book_alerts if int(b.get("takedown_alert") or 0) == 1),
        },
    }


def acknowledge_revision_alerts(
    ids: Optional[List[int]] = None,
    folder_name: Optional[str] = None,
    episode_urls: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """선택된 개고/삭제 경고를 확인 처리합니다."""
    conn = sdb.get_sqlite_conn(as_dict=True)
    now_ts = int(time.time())
    try:
        cur = conn.cursor()
        target_ids: List[int] = [int(i) for i in (ids or []) if i is not None]
        if target_ids:
            placeholders = ",".join("?" for _ in target_ids)
            cur.execute(
                f"SELECT id, folder_name, status FROM remote_toc_snapshots WHERE id IN ({placeholders})",
                tuple(target_ids),
            )
            matched = cur.fetchall()
        elif episode_urls:
            keys = [normalize_episode_key(u) for u in episode_urls if u]
            if not keys:
                return {"success": True, "updated_count": 0}
            placeholders = ",".join("?" for _ in keys)
            if folder_name:
                cur.execute(
                    f"SELECT id, folder_name, status FROM remote_toc_snapshots WHERE folder_name = ? AND episode_key IN ({placeholders})",
                    tuple([folder_name] + keys),
                )
            else:
                cur.execute(
                    f"SELECT id, folder_name, status FROM remote_toc_snapshots WHERE episode_key IN ({placeholders})",
                    tuple(keys),
                )
            matched = cur.fetchall()
        elif folder_name:
            cur.execute(
                "SELECT id, folder_name, status FROM remote_toc_snapshots WHERE folder_name = ? AND status IN ('missing', 'revised', 'title_changed')",
                (folder_name,),
            )
            matched = cur.fetchall()
        else:
            return {"success": False, "updated_count": 0, "message": "대상 ID 또는 작품명이 필요합니다."}

        affected_folders: Set[str] = set()
        if folder_name:
            affected_folders.add(folder_name)

        updated = 0
        for row in matched:
            rid = row["id"]
            fname = row["folder_name"]
            st = row["status"]
            next_st = "archived_missing" if st in ("missing", "archived_missing") else "present"
            cur.execute(
                "UPDATE remote_toc_snapshots SET status = ?, revision_ack_at = ? WHERE id = ?",
                (next_st, now_ts, rid),
            )
            updated += cur.rowcount
            if fname:
                affected_folders.add(fname)

        for fname in affected_folders:
            recompute_book_revision_counts(conn, fname, force_takedown_alert=False)

        conn.commit()
        return {"success": True, "updated_count": updated, "folders": sorted(affected_folders)}
    finally:
        conn.close()


def start_emergency_evacuation(
    folder_name: str,
    overview_url: Optional[str] = None,
    register_manual: bool = False,
) -> Dict[str, Any]:
    """서적화 비공개 경보 시 0-RPD 원문 수집기로 미수집 회차를 긴급 피난합니다."""
    from server.services.update_watcher_service import infer_overview_url_for_book

    target_url = (overview_url or "").strip()
    if not target_url:
        conn = sdb.get_sqlite_conn(as_dict=True)
        try:
            target_url = infer_overview_url_for_book(conn, folder_name) or ""
        finally:
            conn.close()

    if not target_url:
        raise ValueError(f"'{folder_name}'의 원격 개요 URL을 찾을 수 없습니다.")
    if not is_safe_external_url(target_url):
        raise ValueError("안전하지 않은 외부 URL입니다.")

    res = raw_collector.start_collection(
        novel_url=target_url,
        custom_folder_name=folder_name,
        skip_existing=True,
        register_manual=register_manual,
    )
    return {
        **res,
        "folder_name": folder_name,
        "overview_url": target_url,
        "register_manual": register_manual,
    }


def _norm_orig(text: str) -> str:
    return re.sub(r"[ \t]+", " ", (text or "").replace("\u3000", " ").strip())


def _load_chapter_rows_for_delta(db, folder_name: str, episode_url: str) -> Tuple[str, List[Translation]]:
    norm_key = normalize_episode_key(episode_url)
    url_variants = list({episode_url, norm_key, norm_key + "/", episode_url.rstrip("/")})
    rows = (
        db.query(Translation)
        .filter(Translation.folderName == folder_name, Translation.url.in_(url_variants))
        .all()
    )
    rows_dicts = [
        {"id": r.id, "pid": r.pid, "timestamp": r.timestamp, "_obj": r}
        for r in rows
    ]
    rows_dicts.sort(key=_row_pid_sort_key)
    actual_url = rows[0].url if rows else episode_url
    return actual_url, [d["_obj"] for d in rows_dicts]


def _build_delta_hunks(
    local_rows: List[Translation],
    remote_paragraphs: List[Dict[str, str]],
) -> List[Dict[str, Any]]:
    local_norms = [_norm_orig(r.original) for r in local_rows]
    remote_norms = [_norm_orig(p.get("text") or "") for p in remote_paragraphs]

    sm = difflib.SequenceMatcher(None, local_norms, remote_norms, autojunk=False)
    hunks: List[Dict[str, Any]] = []
    h_idx = 0

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                lr = local_rows[i1 + offset]
                rp = remote_paragraphs[j1 + offset]
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "equal",
                    "local_id": lr.id,
                    "local_pid": lr.pid or "",
                    "remote_pid": rp.get("pid") or lr.pid or "",
                    "pid_changed": (rp.get("pid") or "") != (lr.pid or ""),
                    "local_original": lr.original,
                    "remote_original": rp.get("text") or "",
                    "local_translated": lr.translated or "",
                    "local_timestamp": int(lr.timestamp or 0),
                    "similarity": 1.0,
                })
                h_idx += 1
        elif tag == "replace":
            la = i2 - i1
            rb = j2 - j1
            paired = min(la, rb)
            for k in range(paired):
                lr = local_rows[i1 + k]
                rp = remote_paragraphs[j1 + k]
                sim = round(difflib.SequenceMatcher(None, local_norms[i1 + k], remote_norms[j1 + k], autojunk=False).ratio(), 3)
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "replace",
                    "local_id": lr.id,
                    "local_pid": lr.pid or "",
                    "remote_pid": rp.get("pid") or lr.pid or "",
                    "pid_changed": (rp.get("pid") or "") != (lr.pid or ""),
                    "local_original": lr.original,
                    "remote_original": rp.get("text") or "",
                    "local_translated": lr.translated or "",
                    "local_timestamp": int(lr.timestamp or 0),
                    "similarity": sim,
                })
                h_idx += 1
            for k in range(paired, la):
                lr = local_rows[i1 + k]
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "delete",
                    "local_id": lr.id,
                    "local_pid": lr.pid or "",
                    "remote_pid": "",
                    "pid_changed": False,
                    "local_original": lr.original,
                    "remote_original": "",
                    "local_translated": lr.translated or "",
                    "local_timestamp": int(lr.timestamp or 0),
                    "similarity": 0.0,
                })
                h_idx += 1
            for k in range(paired, rb):
                rp = remote_paragraphs[j1 + k]
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "insert",
                    "local_id": None,
                    "local_pid": "",
                    "remote_pid": rp.get("pid") or f"p{j1 + k + 1}",
                    "pid_changed": True,
                    "local_original": "",
                    "remote_original": rp.get("text") or "",
                    "local_translated": "",
                    "local_timestamp": 0,
                    "similarity": 0.0,
                })
                h_idx += 1
        elif tag == "delete":
            for k in range(i1, i2):
                lr = local_rows[k]
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "delete",
                    "local_id": lr.id,
                    "local_pid": lr.pid or "",
                    "remote_pid": "",
                    "pid_changed": False,
                    "local_original": lr.original,
                    "remote_original": "",
                    "local_translated": lr.translated or "",
                    "local_timestamp": int(lr.timestamp or 0),
                    "similarity": 0.0,
                })
                h_idx += 1
        elif tag == "insert":
            for k in range(j1, j2):
                rp = remote_paragraphs[k]
                hunks.append({
                    "hunk_index": h_idx,
                    "op": "insert",
                    "local_id": None,
                    "local_pid": "",
                    "remote_pid": rp.get("pid") or f"p{k + 1}",
                    "pid_changed": True,
                    "local_original": "",
                    "remote_original": rp.get("text") or "",
                    "local_translated": "",
                    "local_timestamp": 0,
                    "similarity": 0.0,
                })
                h_idx += 1

    return hunks


def compute_episode_delta_diff(
    folder_name: str,
    episode_url: str,
    remote_paragraphs: Optional[List[Dict[str, str]]] = None,
    remote_title: Optional[str] = None,
) -> Dict[str, Any]:
    """개고된 회차의 원격 본문과 로컬 DB 본문을 문단 Diff로 비교합니다 (0 RPD)."""
    fetched_title = remote_title or ""
    if remote_paragraphs is None:
        if not is_safe_external_url(episode_url):
            raise ValueError("안전하지 않은 외부 URL입니다.")
        r_title, r_paras = fetch_episode_paragraphs(episode_url)
        fetched_title = fetched_title or r_title
        remote_paragraphs = r_paras

    db = sdb.SessionLocal()
    try:
        actual_url, local_rows = _load_chapter_rows_for_delta(db, folder_name, episode_url)
        local_title = next((r.title for r in local_rows if r.title), "") or fetched_title
        is_reviewed = reviewed_service.is_chapter_reviewed(actual_url, folder_name)
        hunks = _build_delta_hunks(local_rows, remote_paragraphs)
    finally:
        db.close()

    equal_count = sum(1 for h in hunks if h["op"] == "equal")
    replace_count = sum(1 for h in hunks if h["op"] == "replace")
    insert_count = sum(1 for h in hunks if h["op"] == "insert")
    delete_count = sum(1 for h in hunks if h["op"] == "delete")

    changed_jp_chars = sum(len(h["remote_original"]) for h in hunks if h["op"] in ("replace", "insert"))
    changed_paras = replace_count + insert_count
    est_rpd = (
        max(
            math.ceil(changed_jp_chars / _SOFT_CHAR_LIMIT) if changed_jp_chars > 0 else 0,
            math.ceil(changed_paras / _SOFT_PARA_LIMIT) if changed_paras > 0 else 0,
        )
        if changed_paras > 0
        else 0
    )
    total_remote = max(len(remote_paragraphs), 1)
    saved_ratio_pct = round((equal_count / total_remote) * 100, 1)

    return {
        "folder_name": folder_name,
        "episode_url": actual_url,
        "local_title": local_title,
        "remote_title": fetched_title or local_title,
        "is_reviewed": is_reviewed,
        "hdtrans_available": is_hdtrans_available(),
        "counts": {
            "local_total": len(local_rows),
            "remote_total": len(remote_paragraphs),
            "equal": equal_count,
            "replace": replace_count,
            "insert": insert_count,
            "delete": delete_count,
        },
        "changed_jp_chars": changed_jp_chars,
        "estimated_rpd_calls": est_rpd,
        "saved_ratio_pct": saved_ratio_pct,
        "hunks": hunks,
    }


def _translate_texts_with_gemini_chunks(
    folder_name: str,
    texts: List[str],
    model: Optional[str] = None,
) -> List[str]:
    if not texts:
        return []
    q = get_quota_summary()
    remaining = int(q.get("quota_limit", 500)) - int(q.get("api_calls_today", 0))

    # 소프트 청킹 (1840자 / 50문단)
    chunks: List[List[Tuple[int, str]]] = []
    cur_chunk: List[Tuple[int, str]] = []
    cur_chars = 0
    for idx, txt in enumerate(texts):
        tlen = len(txt)
        if cur_chunk and (len(cur_chunk) >= _SOFT_PARA_LIMIT or cur_chars + tlen > _SOFT_CHAR_LIMIT):
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_chars = 0
        cur_chunk.append((idx, txt))
        cur_chars += tlen
    if cur_chunk:
        chunks.append(cur_chunk)

    if remaining < len(chunks):
        raise RuntimeError(f"일일 Gemini 잔여 RPD({remaining})가 필요 호출 수({len(chunks)})보다 부족합니다.")

    selected_model = model or settings.gemini_default_model
    api_url = f"https://generativelanguage.googleapis.com/v1beta/models/{selected_model}:generateContent"
    results = ["" for _ in texts]

    for chunk in chunks:
        payload_items = [{"id": str(i), "text": txt} for i, txt in chunk]
        glossary_entries = extract_matching_glossary(folder_name, [txt for _, txt in chunk])
        prompt = _build_translation_prompt(payload_items, glossary_entries=glossary_entries)
        resp_data = call_gemini_api(api_url, prompt)
        blocked, reason = is_safety_blocked(resp_data)
        if blocked:
            raise RuntimeError(f"Gemini 안전 필터 차단으로 차분 번역을 중단했습니다 ({reason}).")
        candidates = resp_data.get("candidates") or []
        raw_text = ""
        if candidates and candidates[0].get("content", {}).get("parts"):
            raw_text = candidates[0]["content"]["parts"][0].get("text", "")
        parsed_map = parse_translation_response(raw_text)
        for i, txt in chunk:
            raw_tr = parsed_map.get(str(i), "")
            if not raw_tr:
                raise RuntimeError(f"Gemini 응답에서 문단 ID {i}가 누락되었습니다.")
            processed, _, _ = post_process_translated_text(txt, raw_tr)
            results[i] = processed

    return results


def apply_episode_delta_retranslation(
    folder_name: str,
    episode_url: str,
    engine: str = "hdtrans",
    model: Optional[str] = None,
    selected_hunk_indices: Optional[List[int]] = None,
    delete_removed: bool = False,
    update_title: bool = False,
    remote_paragraphs: Optional[List[Dict[str, str]]] = None,
    remote_title: Optional[str] = None,
) -> Dict[str, Any]:
    """선택된 변경·추가 문단만 부분 번역·리매핑 적용하고 Undo 스냅샷을 저장합니다."""
    if engine not in ("hdtrans", "gemini", "raw_only"):
        raise ValueError("engine은 'hdtrans', 'gemini', 'raw_only' 중 하나여야 합니다.")

    diff_data = compute_episode_delta_diff(
        folder_name=folder_name,
        episode_url=episode_url,
        remote_paragraphs=remote_paragraphs,
        remote_title=remote_title,
    )
    actual_url = diff_data["episode_url"]

    if reviewed_service.is_chapter_reviewed(actual_url, folder_name) or reviewed_service.is_chapter_reviewed(episode_url, folder_name):
        raise PermissionError("검수 완료 잠금된 회차는 차분 재번역을 적용할 수 없습니다.")

    hunks = diff_data["hunks"]
    selected_set: Optional[Set[int]] = set(selected_hunk_indices) if selected_hunk_indices is not None else None

    def _is_selected(h: Dict[str, Any]) -> bool:
        return selected_set is None or h["hunk_index"] in selected_set

    translate_hunks = [h for h in hunks if h["op"] in ("replace", "insert") and _is_selected(h) and (h["remote_original"] or "").strip()]
    translated_by_hunk: Dict[int, str] = {}

    if translate_hunks:
        src_texts = [h["remote_original"] for h in translate_hunks]
        if engine == "hdtrans":
            trans_list = hdtrans_translate_paragraphs(src_texts, folder_name=folder_name)
            for h, tr in zip(translate_hunks, trans_list, strict=True):
                translated_by_hunk[h["hunk_index"]] = tr
        elif engine == "gemini":
            trans_list = _translate_texts_with_gemini_chunks(folder_name, src_texts, model=model)
            for h, tr in zip(translate_hunks, trans_list, strict=True):
                translated_by_hunk[h["hunk_index"]] = tr
        else:
            for h in translate_hunks:
                translated_by_hunk[h["hunk_index"]] = h["local_translated"] if h["op"] == "replace" else ""

    now_ts = int(time.time())
    batch_id = f"delta_{uuid.uuid4().hex[:12]}"

    db = sdb.SessionLocal()
    try:
        actual_url, local_rows = _load_chapter_rows_for_delta(db, folder_name, actual_url)
        row_by_id: Dict[int, Translation] = {r.id: r for r in local_rows}
        base_sort_order = next((r.toc_sort_order for r in local_rows if r.toc_sort_order is not None), None)
        base_title = diff_data["remote_title"] if update_title and diff_data["remote_title"] else (
            next((r.title for r in local_rows if r.title), None) or diff_data["remote_title"]
        )

        # 스냅샷 기존 상태 조회
        norm_key = normalize_episode_key(actual_url)
        snap_rec = (
            db.query(RemoteTocSnapshot)
            .filter(RemoteTocSnapshot.folder_name == folder_name, RemoteTocSnapshot.episode_key == norm_key)
            .first()
        )
        prev_snap_status = snap_rec.status if snap_rec else None

        snapshot_payload = {
            "actual_url": actual_url,
            "trash_batch_id": batch_id,
            "previous_snapshot_status": prev_snap_status,
            "rows": [
                {
                    "id": r.id,
                    "url": r.url,
                    "pid": r.pid,
                    "original": r.original,
                    "translated": r.translated,
                    "timestamp": int(r.timestamp or 0),
                    "updated_at": r.updated_at,
                    "folderName": r.folderName,
                    "title": r.title,
                    "toc_sort_order": r.toc_sort_order,
                }
                for r in local_rows
            ],
        }

        deleted_rows: List[Translation] = []
        target_pids_used: Set[str] = set()
        kept_updates: List[Tuple[Translation, str, str, str, int]] = []  # (obj, final_pid, final_orig, final_trans, final_ts)
        inserts_to_add: List[Dict[str, Any]] = []

        # 1차: 삭제 대상 처리 및 유지/수정/삽입 계획 수립
        for h in hunks:
            op = h["op"]
            if op == "delete":
                lr = row_by_id.get(h["local_id"])
                if lr is None:
                    continue
                if delete_removed and _is_selected(h):
                    deleted_rows.append(lr)
                else:
                    # 삭제 보류 시 기존 행 유지 (추후 PID 충돌 방지 검사)
                    kept_updates.append((lr, lr.pid or f"old_{lr.id}", lr.original, lr.translated or "", int(lr.timestamp or 0)))
                continue

            if op == "equal":
                lr = row_by_id.get(h["local_id"])
                if lr is None:
                    continue
                final_pid = h["remote_pid"] or lr.pid or f"p{h['hunk_index'] + 1}"
                if final_pid in target_pids_used:
                    final_pid = f"{final_pid}_{lr.id}"
                target_pids_used.add(final_pid)
                kept_updates.append((lr, final_pid, lr.original, lr.translated or "", int(lr.timestamp or 0)))
                continue

            if op == "replace":
                lr = row_by_id.get(h["local_id"])
                if lr is None:
                    continue
                final_pid = h["remote_pid"] or lr.pid or f"p{h['hunk_index'] + 1}"
                if final_pid in target_pids_used:
                    final_pid = f"{final_pid}_{lr.id}"
                target_pids_used.add(final_pid)
                if _is_selected(h):
                    new_orig = h["remote_original"]
                    new_trans = translated_by_hunk.get(h["hunk_index"], lr.translated or "")
                else:
                    new_orig = lr.original
                    new_trans = lr.translated or ""
                # 기존 행 수정 시 원본 timestamp 보존
                kept_updates.append((lr, final_pid, new_orig, new_trans, int(lr.timestamp or 0)))
                continue

            if op == "insert" and _is_selected(h):
                final_pid = h["remote_pid"] or f"p{h['hunk_index'] + 1}"
                if final_pid in target_pids_used:
                    final_pid = f"{final_pid}_ins{h['hunk_index']}"
                target_pids_used.add(final_pid)
                inserts_to_add.append({
                    "pid": final_pid,
                    "original": h["remote_original"],
                    "translated": translated_by_hunk.get(h["hunk_index"], ""),
                    "timestamp": now_ts if engine == "gemini" else 0,
                })

        # 삭제 보류된 행이 신규/리매핑된 PID와 겹치면 안전 접미사 부여
        resolved_kept: List[Tuple[Translation, str, str, str, int]] = []
        used_final_pids: Set[str] = {item["pid"] for item in inserts_to_add}
        for lr, fpid, forig, ftrans, fts in kept_updates:
            if fpid in used_final_pids:
                fpid = f"{fpid}_r{lr.id}"
            used_final_pids.add(fpid)
            resolved_kept.append((lr, fpid, forig, ftrans, fts))

        # 2차: 삭제 행 휴지통 이동
        for dr in deleted_rows:
            db.add(
                TranslationTrash(
                    original_translation_id=dr.id,
                    url=dr.url,
                    pid=dr.pid,
                    original=dr.original,
                    translated=dr.translated,
                    timestamp=dr.timestamp,
                    folderName=dr.folderName,
                    title=dr.title,
                    toc_sort_order=dr.toc_sort_order,
                    reason_category="author_revision_removed",
                    deleted_at=now_ts,
                    cleanup_batch_id=batch_id,
                )
            )
            db.delete(dr)
        if deleted_rows:
            db.flush()

        # 3차: UniqueConstraint('url', 'pid', 'original') 충돌 방지를 위한 2단계 임시 PID 리매핑
        orig_pid_by_id = {lr.id: (lr.pid or "") for lr, _, _, _, _ in resolved_kept}
        for idx, (lr, _, _, _, _) in enumerate(resolved_kept):
            lr.pid = f"__tmp_delta_{lr.id}_{idx}__"
        if resolved_kept:
            db.flush()

        updated_count = 0
        remapped_count = 0
        for lr, fpid, forig, ftrans, fts in resolved_kept:
            changed_content = (lr.original != forig) or ((lr.translated or "") != ftrans)
            pid_changed = orig_pid_by_id.get(lr.id) != fpid
            if pid_changed:
                remapped_count += 1
            lr.pid = fpid
            lr.original = forig
            lr.translated = ftrans
            lr.timestamp = fts
            if update_title and base_title:
                lr.title = base_title
            if changed_content or pid_changed:
                lr.updated_at = now_ts
            if changed_content:
                updated_count += 1

        # 4차: 신규 삽입 행 추가
        inserted_count = 0
        for ins in inserts_to_add:
            db.add(
                Translation(
                    url=actual_url,
                    pid=ins["pid"],
                    original=ins["original"],
                    translated=ins["translated"],
                    timestamp=ins["timestamp"],
                    updated_at=now_ts,
                    folderName=folder_name,
                    title=base_title,
                    toc_sort_order=base_sort_order,
                )
            )
            inserted_count += 1

        db.flush()

        if deleted_rows:
            notify_chapter_paragraphs_deleted(db, [(actual_url, folder_name)], now_ts=now_ts)
            record_legitimate_deletion(len(deleted_rows), reason="author_revision_delta")

        if snap_rec is not None:
            snap_rec.status = "present"
            snap_rec.revision_ack_at = now_ts
            if update_title and base_title:
                snap_rec.remote_title = base_title

        summary_txt = f"[{folder_name}] {base_title or actual_url} 차분 적용 (수정 {updated_count}, 추가 {inserted_count}, 삭제 {len(deleted_rows)}, {engine})"
        db.add(
            IntegrityUndoLog(
                batch_id=batch_id,
                action_type="delta_retranslate",
                folder_name=folder_name,
                chapter_url=actual_url,
                summary=summary_txt,
                snapshot_json=json.dumps(snapshot_payload, ensure_ascii=False),
                created_at=now_ts,
                undone_at=None,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # book_activity 재집계 + 캐시 무효화
    raw_conn = sdb.get_sqlite_conn(as_dict=True)
    try:
        recompute_book_revision_counts(raw_conn, folder_name)
        raw_conn.commit()
    finally:
        raw_conn.close()

    invalidate_quota_cache()
    try:
        from server.services.integrity_radar_service import invalidate_integrity_cache
        invalidate_integrity_cache(folder_name)
    except Exception:
        pass

    return {
        "success": True,
        "batch_id": batch_id,
        "folder_name": folder_name,
        "episode_url": actual_url,
        "engine": engine,
        "updated_count": updated_count,
        "inserted_count": inserted_count,
        "deleted_count": len(deleted_rows),
        "remapped_count": remapped_count,
        "saved_ratio_pct": diff_data["saved_ratio_pct"],
    }


def list_integrity_undo_batches(action_type: Optional[str] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """아직 Undo되지 않은 최신 무결성/차분 배치 목록을 조회합니다."""
    db = sdb.SessionLocal()
    try:
        q = db.query(IntegrityUndoLog).filter(IntegrityUndoLog.undone_at.is_(None))
        if action_type:
            q = q.filter(IntegrityUndoLog.action_type == action_type)
        rows = q.order_by(IntegrityUndoLog.created_at.desc()).limit(max(1, min(limit, 100))).all()
        return [
            {
                "batch_id": r.batch_id,
                "action_type": r.action_type,
                "folder_name": r.folder_name,
                "chapter_url": r.chapter_url,
                "summary": r.summary,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    finally:
        db.close()


def undo_integrity_batch(batch_id: str) -> Dict[str, Any]:
    """PID 밀림 복구 또는 차분 재번역을 1클릭으로 원복합니다."""
    now_ts = int(time.time())
    db = sdb.SessionLocal()
    folder_name = ""
    try:
        log = db.query(IntegrityUndoLog).filter(IntegrityUndoLog.batch_id == batch_id).first()
        if not log:
            raise KeyError(f"Undo 배치를 찾을 수 없습니다: {batch_id}")
        if log.undone_at is not None:
            raise ValueError("이미 되돌리기가 완료된 배치입니다.")

        folder_name = log.folder_name
        chapter_url = log.chapter_url
        if reviewed_service.is_chapter_reviewed(chapter_url, folder_name):
            raise PermissionError("검수 완료 잠금된 회차는 되돌릴 수 없습니다.")

        snapshot = json.loads(log.snapshot_json)
        restored_count = 0

        if log.action_type == "pid_shift":
            orig_map = {int(item["id"]): item["translated"] for item in snapshot.get("rows") or []}
            if orig_map:
                cur_rows = db.query(Translation).filter(Translation.id.in_(list(orig_map.keys()))).all()
                for r in cur_rows:
                    r.translated = orig_map[r.id]
                    r.updated_at = now_ts
                    restored_count += 1
        elif log.action_type == "delta_retranslate":
            actual_url = snapshot.get("actual_url") or chapter_url
            _, cur_rows = _load_chapter_rows_for_delta(db, folder_name, actual_url)
            for cr in cur_rows:
                db.delete(cr)
            db.flush()

            saved_rows = snapshot.get("rows") or []
            for item in saved_rows:
                db.add(
                    Translation(
                        url=item["url"],
                        pid=item["pid"],
                        original=item["original"],
                        translated=item["translated"],
                        timestamp=int(item.get("timestamp") or 0),
                        updated_at=now_ts,
                        folderName=item.get("folderName") or folder_name,
                        title=item.get("title"),
                        toc_sort_order=item.get("toc_sort_order"),
                    )
                )
                restored_count += 1

            trash_bid = snapshot.get("trash_batch_id") or batch_id
            db.query(TranslationTrash).filter(TranslationTrash.cleanup_batch_id == trash_bid).delete(synchronize_session=False)

            prev_st = snapshot.get("previous_snapshot_status")
            if prev_st:
                norm_key = normalize_episode_key(actual_url)
                snap_rec = (
                    db.query(RemoteTocSnapshot)
                    .filter(RemoteTocSnapshot.folder_name == folder_name, RemoteTocSnapshot.episode_key == norm_key)
                    .first()
                )
                if snap_rec:
                    snap_rec.status = prev_st

        log.undone_at = now_ts
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    raw_conn = sdb.get_sqlite_conn(as_dict=True)
    try:
        recompute_book_revision_counts(raw_conn, folder_name)
        raw_conn.commit()
    finally:
        raw_conn.close()

    invalidate_quota_cache()
    try:
        from server.services.integrity_radar_service import invalidate_integrity_cache
        invalidate_integrity_cache(folder_name)
    except Exception:
        pass

    return {
        "success": True,
        "batch_id": batch_id,
        "folder_name": folder_name,
        "restored_count": restored_count,
    }
