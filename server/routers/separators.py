import json
import time
import logging
from typing import List, Optional, Dict, Any
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
import server.database as sdb
from server.database import get_sqlite_conn
from server.models import TranslationTrash
from server.services.separator_service import (
    DEFAULT_GLOBAL_SEPARATORS,
    PRESET_SEPARATORS,
    apply_separators_retroactively,
    compute_effective_separators,
    notify_separators_updated,
    undo_separator_retroactive_batch,
)
from server.utils import normalize_url

router = APIRouter()
logger = logging.getLogger(__name__)

class SeparatorSettingRequest(BaseModel):
    novel_title: str
    separators: List[str]
    use_defaults: Optional[bool] = True
    apply_retroactively: Optional[bool] = True
    verify_with_decisions: Optional[bool] = True


class SeparatorRetroUndoRequest(BaseModel):
    batch_id: str

def ensure_table_exists(cursor):
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS novel_separator_settings (
            novel_title TEXT PRIMARY KEY,
            separators TEXT NOT NULL DEFAULT '[]',
            use_defaults INTEGER DEFAULT 1,
            updated_at INTEGER
        )
    """)

@router.get(
    "/api/separators",
    tags=["Separators"],
    summary="구분선 설정 조회",
    description="전체 소설의 구분선 설정 목록 또는 특정 소설의 구분선 설정을 조회합니다."
)
def get_separators(novel_title: Optional[str] = Query(None, description="소설 제목")):
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        ensure_table_exists(cursor)
        
        if novel_title:
            novel_title_clean = novel_title.strip()
            cursor.execute(
                "SELECT novel_title, separators, use_defaults, updated_at FROM novel_separator_settings WHERE novel_title = ?",
                (novel_title_clean,)
            )
            row = cursor.fetchone()
            
            if row:
                try:
                    custom_seps = json.loads(row["separators"])
                except Exception:
                    custom_seps = []
                use_defs = bool(row["use_defaults"])
                
                effective = []
                if use_defs:
                    effective.extend(DEFAULT_GLOBAL_SEPARATORS)
                for s in custom_seps:
                    if s not in effective:
                        effective.append(s)
                        
                return {
                    "novel_title": row["novel_title"],
                    "is_custom": True,
                    "use_defaults": use_defs,
                    "custom_separators": custom_seps,
                    "effective_separators": effective,
                    "global_defaults": DEFAULT_GLOBAL_SEPARATORS,
                    "presets": PRESET_SEPARATORS,
                    "updated_at": row["updated_at"]
                }
            else:
                return {
                    "novel_title": novel_title_clean,
                    "is_custom": False,
                    "use_defaults": True,
                    "custom_separators": [],
                    "effective_separators": DEFAULT_GLOBAL_SEPARATORS,
                    "global_defaults": DEFAULT_GLOBAL_SEPARATORS,
                    "presets": PRESET_SEPARATORS,
                    "updated_at": None
                }
        else:
            cursor.execute("SELECT novel_title, separators, use_defaults, updated_at FROM novel_separator_settings ORDER BY novel_title ASC")
            rows = cursor.fetchall()
            novels: Dict[str, Any] = {}
            for r in rows:
                try:
                    seps = json.loads(r["separators"])
                except Exception:
                    seps = []
                use_defs = bool(r["use_defaults"])
                effective = []
                if use_defs:
                    effective.extend(DEFAULT_GLOBAL_SEPARATORS)
                for s in seps:
                    if s not in effective:
                        effective.append(s)
                novels[r["novel_title"]] = {
                    "novel_title": r["novel_title"],
                    "custom_separators": seps,
                    "use_defaults": use_defs,
                    "effective_separators": effective,
                    "updated_at": r["updated_at"]
                }
            return {
                "global_defaults": DEFAULT_GLOBAL_SEPARATORS,
                "presets": PRESET_SEPARATORS,
                "novels": novels
            }
    finally:
        conn.close()

@router.post(
    "/api/separators",
    tags=["Separators"],
    summary="소설별 구분선 설정 저장",
    description="특정 소설의 번역 중단 구분선 설정을 저장하거나 업데이트합니다."
)
def save_separator_setting(req: SeparatorSettingRequest):
    novel_title = req.novel_title.strip()
    if not novel_title:
        raise HTTPException(status_code=400, detail="novel_title은 비어 있을 수 없습니다.")

    cleaned_seps = []
    seen = set()
    for s in req.separators:
        s_clean = s.strip()
        if s_clean and s_clean not in seen:
            seen.add(s_clean)
            cleaned_seps.append(s_clean)

    use_defaults_int = 1 if req.use_defaults else 0
    now_ts = int(time.time())

    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        ensure_table_exists(cursor)
        cursor.execute(
            """
            INSERT INTO novel_separator_settings (novel_title, separators, use_defaults, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(novel_title) DO UPDATE SET
                separators=excluded.separators,
                use_defaults=excluded.use_defaults,
                updated_at=excluded.updated_at
            """,
            (novel_title, json.dumps(cleaned_seps, ensure_ascii=False), use_defaults_int, now_ts)
        )
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Error saving separator setting for {novel_title}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()

    effective = compute_effective_separators(cleaned_seps, bool(req.use_defaults))
    retro = {"episodes_scanned": 0, "episodes_affected": 0, "excluded_count": 0, "batch_id": None}
    if req.apply_retroactively is not False:
        with sdb.SessionLocal() as db:
            retro = apply_separators_retroactively(
                db,
                novel_title,
                effective,
                reason_tag="api_separator_save",
                verify_with_decisions=(req.verify_with_decisions is not False),
            )
            db.commit()

    notify_separators_updated(novel_title)
    extra_msg = (
        f" (기존 {retro['episodes_affected']}화 {retro['excluded_count']}문단 자동 제외)"
        if retro["excluded_count"] > 0
        else ""
    )
    return {
        "message": f"'{novel_title}' 구분선 설정이 저장되었습니다.{extra_msg}",
        "novel_title": novel_title,
        "custom_separators": cleaned_seps,
        "use_defaults": bool(req.use_defaults),
        "effective_separators": effective,
        "retro_excluded_count": retro["excluded_count"],
        "retro_episodes_affected": retro["episodes_affected"],
        "retro_batch_id": retro.get("batch_id"),
        "updated_at": now_ts,
    }


@router.get(
    "/api/separators/retro_batches",
    tags=["Separators"],
    summary="구분선 소급 제외 배치 이력 조회",
    description="구분선 저장 시 자동으로 휴지통·제외 처리된 배치 목록을 최신순으로 조회합니다."
)
def list_separator_retro_batches():
    with sdb.SessionLocal() as db:
        rows = (
            db.query(TranslationTrash)
            .filter(TranslationTrash.cleanup_batch_id.like("sep_auto_%"))
            .order_by(TranslationTrash.deleted_at.desc(), TranslationTrash.id.desc())
            .all()
        )
        grouped: Dict[str, Dict[str, Any]] = {}
        for tr in rows:
            bid = tr.cleanup_batch_id
            if not bid:
                continue
            if bid not in grouped:
                if len(grouped) >= 50:
                    continue
                grouped[bid] = {
                    "batch_id": bid,
                    "folderName": tr.folderName or "미분류",
                    "episode_urls": set(),
                    "paragraph_count": 0,
                    "deleted_at": tr.deleted_at or 0,
                    "sample_original": (tr.original or "")[:100],
                    "sample_title": tr.title or tr.url or "",
                }
            entry = grouped[bid]
            if (not entry["folderName"] or entry["folderName"] == "미분류") and tr.folderName:
                entry["folderName"] = tr.folderName
            if tr.url:
                entry["episode_urls"].add(tr.url)
            entry["paragraph_count"] += 1
            if (tr.deleted_at or 0) > entry["deleted_at"]:
                entry["deleted_at"] = tr.deleted_at or 0
            if not entry["sample_title"] and (tr.title or tr.url):
                entry["sample_title"] = tr.title or tr.url or ""

        batches = []
        for entry in grouped.values():
            batches.append({
                "batch_id": entry["batch_id"],
                "folderName": entry["folderName"],
                "episode_count": len(entry["episode_urls"]),
                "paragraph_count": entry["paragraph_count"],
                "deleted_at": entry["deleted_at"],
                "sample_original": entry["sample_original"],
                "sample_title": entry["sample_title"],
            })

    return {"batches": batches}


@router.post(
    "/api/separators/retro_undo",
    tags=["Separators"],
    summary="구분선 소급 제외 배치 되돌리기",
    description="구분선 소급 제외 배치 ID로 제외·휴지통 처리되었던 문단을 일괄 복원합니다."
)
def undo_separator_retro_batch_endpoint(req: SeparatorRetroUndoRequest):
    clean_batch_id = (req.batch_id or "").strip()
    if not clean_batch_id:
        raise HTTPException(status_code=400, detail="batch_id가 필요합니다.")

    with sdb.SessionLocal() as db:
        restored_cnt = undo_separator_retroactive_batch(db, clean_batch_id)
        db.commit()

    if restored_cnt > 0:
        from server.quota import invalidate_quota_cache
        invalidate_quota_cache()
        return {
            "success": True,
            "restored_count": restored_cnt,
            "message": f"구분선 소급 제외 배치에서 {restored_cnt}개 문단을 복원했습니다.",
        }
    return {
        "success": True,
        "restored_count": 0,
        "message": "되돌릴 항목이 없거나 이미 복원되었습니다.",
    }

@router.delete(
    "/api/separators",
    tags=["Separators"],
    summary="소설별 구분선 설정 삭제",
    description="특정 소설의 커스텀 구분선 설정을 삭제하여 기본값으로 되돌립니다."
)
def delete_separator_setting(novel_title: str = Query(..., description="소설 제목")):
    novel_title = novel_title.strip()
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        ensure_table_exists(cursor)
        cursor.execute("DELETE FROM novel_separator_settings WHERE novel_title = ?", (novel_title,))
        conn.commit()
    except Exception as e:
        conn.rollback()
        logger.error(f"Error deleting separator setting for {novel_title}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()

    notify_separators_updated(novel_title)
    return {
        "message": f"'{novel_title}' 설정이 삭제되어 기본 설정으로 복원되었습니다.",
        "novel_title": novel_title,
        "effective_separators": DEFAULT_GLOBAL_SEPARATORS
    }

@router.get(
    "/api/novel_info",
    tags=["Separators"],
    summary="URL에 해당하는 소설 정보/폴더명 조회",
    description="URL을 기반으로 기존 번역 DB에서 매칭되는 folderName(소설명)을 조회합니다."
)
def get_novel_info(url: str = Query(..., description="페이지 URL")):
    conn = get_sqlite_conn(as_dict=True)
    cursor = conn.cursor()
    try:
        normalized = normalize_url(url)
        clean_url = url.split('#')[0].rstrip('/')
        
        # 1. 정확한 URL 일치 검사
        cursor.execute(
            "SELECT folderName, title FROM translations WHERE folderName IS NOT NULL AND (url = ? OR url = ? OR url = ?) LIMIT 1",
            (url, normalized, clean_url)
        )
        row = cursor.fetchone()
        if row and row["folderName"]:
            return {
                "url": url,
                "folderName": row["folderName"],
                "matched_by": "exact_url"
            }

        # 2. 동일 작품의 다른 에피소드 URL 프리픽스로 조회
        import re
        kakuyomu_match = re.search(r'(https?://kakuyomu\.jp/works/\d+)', url)
        syosetu_match = re.search(r'(https?://[^/]+\.syosetu\.com/n\w+)', url)
        novelup_match = re.search(r'(https?://novelup\.plus/story/\d+)', url)
        hameln_match = re.search(r'(https?://syosetu\.org/novel/\d+)', url)
        alphapolis_match = re.search(r'alphapolis\.co\.jp/novel/(\d+/\d+)', url)

        base_prefix = None
        if kakuyomu_match:
            base_prefix = kakuyomu_match.group(1) + '%'
        elif syosetu_match:
            base_prefix = syosetu_match.group(1) + '%'
        elif novelup_match:
            base_prefix = novelup_match.group(1) + '%'
        elif hameln_match:
            base_prefix = hameln_match.group(1) + '%'
        elif alphapolis_match:
            base_prefix = f"%alphapolis.co.jp/novel/{alphapolis_match.group(1)}%"

        if base_prefix:
            cursor.execute(
                "SELECT folderName, COUNT(*) as cnt FROM translations WHERE folderName IS NOT NULL AND url LIKE ? GROUP BY folderName ORDER BY cnt DESC LIMIT 1",
                (base_prefix,)
            )
            prefix_row = cursor.fetchone()
            if prefix_row and prefix_row["folderName"]:
                return {
                    "url": url,
                    "folderName": prefix_row["folderName"],
                    "matched_by": "series_prefix"
                }

        return {
            "url": url,
            "folderName": None,
            "matched_by": "none"
        }
    finally:
        conn.close()
