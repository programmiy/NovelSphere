from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import server.database as sdb
from server.models import (
    DeletedRecord,
    ExcludedSentence,
    NovelSeparatorSetting,
    Translation,
    TranslationTrash,
)
from server.server import app


def _cleanup(urls: list[str], folders: list[str]) -> None:
    with sdb.SessionLocal() as db:
        if urls:
            db.query(Translation).filter(Translation.url.in_(urls)).delete(synchronize_session=False)
            db.query(ExcludedSentence).filter(ExcludedSentence.url.in_(urls)).delete(synchronize_session=False)
            db.query(TranslationTrash).filter(TranslationTrash.url.in_(urls)).delete(synchronize_session=False)
            db.query(DeletedRecord).filter(DeletedRecord.entity_id.in_(urls)).delete(synchronize_session=False)
        if folders:
            db.query(Translation).filter(Translation.folderName.in_(folders)).delete(synchronize_session=False)
            db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title.in_(folders)).delete(
                synchronize_session=False
            )
            db.query(DeletedRecord).filter(DeletedRecord.parent_scope.in_(folders)).delete(
                synchronize_session=False
            )
        db.commit()


def test_excluded_list_and_restore_by_ids():
    client = TestClient(app)
    folder = "__v2_test_excluded_book__"
    ep_url = "https://example.com/v2_test_excluded/1"
    orig_ts = 1700001234

    _cleanup([ep_url], [folder])
    try:
        with sdb.SessionLocal() as db:
            t = Translation(
                url=ep_url,
                pid="p1",
                original="著者あとがきです。",
                translated="작가 후기입니다.",
                timestamp=orig_ts,
                updated_at=orig_ts,
                folderName=folder,
                title="제1화 테스트",
                toc_sort_order=1,
            )
            db.add(t)
            db.commit()
            t_id = t.id

        # 1. 영구 제외 실행 (/translations/exclude)
        ex_res = client.post("/translations/exclude", json={"ids": [t_id]})
        assert ex_res.status_code == 200

        # 2. 전역 제외 목록 조회 + 검색/폴더 필터 검증
        list_res = client.get("/translations/excluded_list", params={"folder": folder, "search": "작가 후기"})
        assert list_res.status_code == 200
        body = list_res.json()
        assert body["total"] == 1
        assert len(body["items"]) == 1
        item = body["items"][0]
        assert item["url"] == ep_url
        assert item["original"] == "著者あとがきです。"
        assert item["translated"] == "작가 후기입니다."
        assert item["folderName"] == folder
        assert item["has_trash_backup"] is True
        excluded_id = item["id"]

        # 검색어 미일치 시 0건
        miss_res = client.get("/translations/excluded_list", params={"folder": folder, "search": "없는단어_xyz"})
        assert miss_res.status_code == 200
        assert miss_res.json()["total"] == 0

        # 3. ID 기반 복원 실행 -> ExcludedSentence 삭제, Translation 복원(원본 timestamp 보존), TranslationTrash 정리
        rest_res = client.post("/translations/excluded/restore_by_ids", json={"ids": [excluded_id]})
        assert rest_res.status_code == 200
        rest_body = rest_res.json()
        assert rest_body["removed_excluded_count"] == 1
        assert rest_body["restored_translation_count"] == 1

        with sdb.SessionLocal() as db:
            assert db.query(ExcludedSentence).filter(ExcludedSentence.id == excluded_id).first() is None
            assert (
                db.query(TranslationTrash)
                .filter(TranslationTrash.url == ep_url, TranslationTrash.original == "著者あとがきです。")
                .first()
                is None
            )
            restored = (
                db.query(Translation)
                .filter(Translation.url == ep_url, Translation.pid == "p1")
                .first()
            )
            assert restored is not None
            assert restored.translated == "작가 후기입니다."
            assert restored.timestamp == orig_ts
            assert restored.folderName == folder
    finally:
        _cleanup([ep_url], [folder])


def test_separator_retro_batches_and_undo():
    client = TestClient(app)
    folder = "__v2_test_sep_book__"
    ep_url = "https://example.com/v2_test_sep/1"
    orig_ts = 1700005678

    _cleanup([ep_url], [folder])
    try:
        with sdb.SessionLocal() as db:
            db.add_all(
                [
                    Translation(
                        url=ep_url,
                        pid="p1",
                        original="本編の本文です。",
                        translated="본편 본문입니다.",
                        timestamp=orig_ts,
                        updated_at=orig_ts,
                        folderName=folder,
                        title="제1화",
                    ),
                    Translation(
                        url=ep_url,
                        pid="p2",
                        original="CUSTOM_SEP_MARK",
                        translated="CUSTOM_SEP_MARK",
                        timestamp=orig_ts,
                        updated_at=orig_ts,
                        folderName=folder,
                        title="제1화",
                    ),
                    Translation(
                        url=ep_url,
                        pid="p3",
                        original="作者の後書きコメント。",
                        translated="작가의 후기 코멘트.",
                        timestamp=orig_ts,
                        updated_at=orig_ts,
                        folderName=folder,
                        title="제1화",
                    ),
                ]
            )
            db.commit()

        # 1. 구분선 저장 + 소급 제외 실행 (Decisions 검증 off로 결정론적 검증)
        save_res = client.post(
            "/api/separators",
            json={
                "novel_title": folder,
                "separators": ["CUSTOM_SEP_MARK"],
                "use_defaults": True,
                "apply_retroactively": True,
                "verify_with_decisions": False,
            },
        )
        assert save_res.status_code == 200
        save_data = save_res.json()
        assert save_data["retro_excluded_count"] == 2
        batch_id = save_data.get("retro_batch_id")
        assert batch_id and batch_id.startswith("sep_auto_")

        # 2. 소급 제외 배치 목록 조회
        batches_res = client.get("/api/separators/retro_batches")
        assert batches_res.status_code == 200
        batches = batches_res.json()["batches"]
        matched = [b for b in batches if b["batch_id"] == batch_id]
        assert len(matched) == 1
        assert matched[0]["folderName"] == folder
        assert matched[0]["episode_count"] == 1
        assert matched[0]["paragraph_count"] == 2

        # 3. 배치 Undo 실행 -> Translation 복원 & ExcludedSentence/TranslationTrash 정리
        undo_res = client.post("/api/separators/retro_undo", json={"batch_id": batch_id})
        assert undo_res.status_code == 200
        assert undo_res.json()["restored_count"] == 2

        with sdb.SessionLocal() as db:
            rows = db.query(Translation).filter(Translation.url == ep_url).all()
            assert len(rows) == 3
            assert (
                db.query(TranslationTrash)
                .filter(TranslationTrash.cleanup_batch_id == batch_id)
                .count()
                == 0
            )
            assert (
                db.query(ExcludedSentence)
                .filter(ExcludedSentence.url == ep_url)
                .count()
                == 0
            )
    finally:
        _cleanup([ep_url], [folder])
