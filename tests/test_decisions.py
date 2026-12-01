import io
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

import server.database as sdb
from server.models import (
    AiReviewQueue,
    ApiCallLog,
    Base,
    BookActivity,
    BookTag,
    DecisionCallLog,
    DecisionEvaluation,
    ManualTranslationNovel,
    NovelIllustration,
    NovelSeparatorSetting,
    RemoteSetting,
    Tag,
    Translation,
)
from server.quota import (
    DECISION_DAILY_RPD_LIMIT,
    DECISION_MODEL_NAME,
    get_decision_quota_summary,
    get_decision_usage_history,
    get_today_api_call_count,
    record_api_call,
)
from server.routers import decisions as decisions_router
from server.services import decision_modules as dm
from server.services.decision_client import DecisionRateLimiter, call_decisions_api
from server.services.reviewed_service import reviewed_service


def _clear_decision_tables():
    with sdb.SessionLocal() as db:
        db.query(DecisionCallLog).delete()
        db.query(DecisionEvaluation).delete()
        db.query(AiReviewQueue).delete()
        db.query(BookTag).delete()
        db.query(Tag).delete()
        db.query(NovelSeparatorSetting).delete()
        db.query(NovelIllustration).delete()
        db.query(ManualTranslationNovel).delete()
        db.query(BookActivity).delete()
        db.query(RemoteSetting).filter(RemoteSetting.key == "decisions_web_traversal_state").delete(synchronize_session=False)
        db.query(Translation).filter(
            Translation.folderName.in_(
                [
                    "정상소설", "검열소설", "테스트작품", "스윕소설", "성인도메인소설",
                    "일반소설A", "A_차단책", "B_정상책", "루비소설", "실시간테스트소설", "일반성인소설",
                    "가_일반작품", "나_검열작품", "다_신규추가작품", "의외걸레", "자_일반작품",
                    "음침남이었던 나의 청춘 리벤지 ~천사 그자체 그녀와 함께하는 Re라이프~",
                    "웹페이지편집소설", "하드트랜스소설", "청크감사소설", "웹루비청크소설",
                ]
            )
        ).delete(synchronize_session=False)
        db.query(ApiCallLog).delete()
        db.commit()
    dm.invalidate_overview_cache()


class _FakeResp:
    def __init__(self, status_code: int, payload: dict):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload


def test_quota_isolation_and_decision_usage_logging(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    trans_before = get_today_api_call_count()
    # Even if ApiCallLog receives a decision model entry, translation 500 RPD quota stays isolated
    record_api_call(model=DECISION_MODEL_NAME, status_code=200)
    assert get_today_api_call_count() == trans_before

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {
            k: {"type": "noul", "noul": 0.92, "confidence": 0.92}
            for k in qs
        }
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 321, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    res = call_decisions_api(
        "테스트 입력",
        {"q1": {"type": "noul", "instructions": "테스트 질문"}},
        module_key="ai_review_triage",
        target_label="테스트 배치",
        items_processed=1,
        hits_counter=lambda a: len(a),
        rate_limiter=DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )
    assert res["prompt_tokens"] == 321
    assert res["hits_count"] == 1
    assert get_today_api_call_count() == trans_before

    summary = get_decision_quota_summary()
    assert summary["calls_today"] == 1
    assert summary["remaining_rpd"] == DECISION_DAILY_RPD_LIMIT - 1
    assert summary["input_tokens_today"] == 321
    assert summary["hits_today"] == 1
    assert summary["by_module"]["ai_review_triage"]["calls"] == 1

    hist = get_decision_usage_history(limit=10)
    assert hist["total"] == 1
    assert hist["items"][0]["target_label"] == "테스트 배치"


def test_dynamic_efficiency_ranking_and_censored_exclusion():
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    with sdb.SessionLocal() as db:
        # Normal book vs Censored book
        t1 = Translation(
            url="https://kakuyomu.jp/works/1/episodes/1",
            pid="L1",
            original="こんにちは",
            translated="안녕하세요",
            timestamp=now,
            updated_at=now,
            folderName="정상소설",
            title="1화",
        )
        t_cens = Translation(
            url="https://novel18.syosetu.com/n9999aa/1/",
            pid="L1",
            original="秘密",
            translated="",
            timestamp=0,
            updated_at=now,
            folderName="검열소설",
            title="1화",
        )
        db.add_all([t1, t_cens])
        db.flush()

        db.add(ManualTranslationNovel(folderName="검열소설", source_url="https://novel18.syosetu.com/n9999aa/", created_at=now))
        db.add(
            AiReviewQueue(
                translation_id=t1.id,
                original_text="こんにちは",
                old_translated_text="곤니치와",
                ai_translated_text="안녕하세요",
                status="pending_review",
                model_used="gemini-3.8-flash",
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

        ranked = dm.get_ranked_modules_status(db)
        assert ranked[0]["module_key"] == "ai_review_triage"
        assert ranked[0]["pending_count"] == 1

        sep_item = next(m for m in ranked if m["module_key"] == "separator_detect")
        tag_item = next(m for m in ranked if m["module_key"] == "book_tagging")
        audit_item = next(m for m in ranked if m["module_key"] == "semantic_audit")
        reret_item = next(m for m in ranked if m["module_key"] == "reretranslate_routing")

        # Censored book must be excluded from separator_detect, book_tagging, semantic_audit
        assert sep_item["pending_count"] == 1
        assert tag_item["pending_count"] == 1
        assert audit_item["pending_count"] == 1
        assert reret_item["pending_count"] == 0
        assert reret_item["efficiency_score"] == 0.0
        assert ranked[-1]["efficiency_score"] == 0.0


def test_all_modules_execution_and_apply_with_mocks(monkeypatch, tmp_path):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr("server.services.decision_modules.settings.data_dir", str(tmp_path))

    # Create sample illustration image on isolated tmp_path
    illu_dir = tmp_path / "illustrations" / "book_a"
    illu_dir.mkdir(parents=True, exist_ok=True)
    img_file = illu_dir / "scene.png"
    img = Image.new("RGB", (32, 32), color=(120, 80, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    img_file.write_bytes(buf.getvalue())

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L1",
            original="悠は学校へ行った。",
            translated="하루토는 학교에 갔다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t2 = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L2",
            original="魔法の剣が光った。",
            translated="마법의 검이 빛났다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t_char = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L3",
            original="悠が走る。",
            translated="하루가 달린다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t_after = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L4",
            original="★★★あとがき★★★",
            translated="★★★후기★★★",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t_locked = Translation(
            url="https://kakuyomu.jp/works/2/episodes/locked",
            pid="L1",
            original="テスト",
            translated="잠긴 원번역",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="잠긴화",
        )
        db.add_all([t1, t2, t_char, t_after, t_locked])
        db.flush()

        q_ok = AiReviewQueue(
            translation_id=t1.id,
            original_text=t1.original,
            old_translated_text="하루토는 학교에 갔다.",
            ai_translated_text="유우는 학교에 갔다.",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_locked = AiReviewQueue(
            translation_id=t_locked.id,
            original_text=t_locked.original,
            old_translated_text="잠긴 원번역",
            ai_translated_text="바뀐 번역",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_reret = AiReviewQueue(
            translation_id=t2.id,
            original_text=t2.original,
            old_translated_text="검이 빛났다.",
            ai_translated_text="마법검 빛남",
            status="pending_reretranslate",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        illu = NovelIllustration(
            book_name="테스트작품",
            chapter_url="https://kakuyomu.jp/works/2/episodes/1",
            chapter_title="1화",
            after_pid="END",
            sort_order=0,
            caption="마법검 장면",
            file_rel_path="book_a/scene.png",
            mime_type="image/png",
            created_at=now,
            updated_at=now,
        )
        db.add_all([q_ok, q_locked, q_reret, illu])
        db.commit()
        q_ok_id, q_locked_id, t1_id, t_locked_id, illu_id = (
            q_ok.id,
            q_locked.id,
            t1.id,
            t_locked.id,
            illu.id,
        )

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            qtype = spec.get("type")
            if qtype == "choice":
                crit = spec.get("criteria") or {}
                if "approve_ai" in crit:
                    answers[k] = {"type": "choice", "choice": "approve_ai", "confidence": 0.96, "probabilities": {"approve_ai": 0.96}}
                elif "gemini-3.7-flash" in crit:
                    answers[k] = {"type": "choice", "choice": "gemini-3.7-flash", "confidence": 0.91, "probabilities": {"gemini-3.7-flash": 0.91}}
                elif k == "afterword_sep":
                    # Pick the L3 key pointing to ★★★あとがき★★★
                    chosen = next((ck for ck, cv in crit.items() if "あとがき" in str(cv)), "NONE")
                    answers[k] = {"type": "choice", "choice": chosen, "confidence": 0.95, "probabilities": {chosen: 0.95}}
                elif k == "preface_sep":
                    answers[k] = {"type": "choice", "choice": "NONE", "confidence": 0.95, "probabilities": {"NONE": 0.95}}
                elif k == "best_pid":
                    answers[k] = {"type": "choice", "choice": "L2", "confidence": 0.93, "probabilities": {"L2": 0.93}}
                else:
                    first_k = next(iter(crit.keys()), "NONE")
                    answers[k] = {"type": "choice", "choice": first_k, "confidence": 0.90}
            else:
                instr = spec.get("instructions") or ""
                if f"#{t1_id}:" in instr:
                    answers[k] = {"type": "noul", "noul": 0.91, "confidence": 0.91}
                elif "판타지" in instr or "액션" in instr:
                    answers[k] = {"type": "noul", "noul": 0.89, "confidence": 0.89}
                elif "실제 인명" in instr:
                    answers[k] = {"type": "noul", "noul": 0.94, "confidence": 0.94}
                else:
                    answers[k] = {"type": "noul", "noul": 0.08, "confidence": 0.92}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 500, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )
    monkeypatch.setattr(
        "server.services.decision_modules.load_character_rules",
        lambda: {"테스트작품": [{"id": "r1", "source": "悠", "target": "유우", "enabled": True, "description": "주인공"}]},
    )

    with patch.object(
        reviewed_service,
        "is_chapter_reviewed",
        side_effect=lambda u, f=None: "locked" in (u or ""),
    ):
        with sdb.SessionLocal() as db:
            r1 = dm.STEP_RUNNERS["ai_review_triage"](db, auto_apply=True)
            assert r1["calls"] == 1
            assert r1["applied"] == 1  # q_ok applied, q_locked protected!
            assert db.query(Translation).filter(Translation.id == t1_id).first().translated == "유우는 학교에 갔다."
            assert db.query(Translation).filter(Translation.id == t_locked_id).first().translated == "잠긴 원번역"
            assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_ok_id).first().status == "approved"
            assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_locked_id).first().status == "pending_review"

            r2 = dm.STEP_RUNNERS["separator_detect"](db, auto_apply=True)
            assert r2["calls"] == 1 and r2["hits"] == 1 and r2["applied"] == 1
            sep_row = db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == "테스트작품").first()
            assert sep_row is not None and "★★★あとがき★★★" in sep_row.separators

            r3_a = dm.STEP_RUNNERS["semantic_audit"](db, auto_apply=True)
            r3_b = dm.STEP_RUNNERS["semantic_audit"](db, auto_apply=True)
            assert r3_a["calls"] == 1 and r3_b["calls"] == 1
            assert (r3_a["hits"] + r3_b["hits"]) == 1
            assert db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "semantic_audit").count() == 2

            r4 = dm.STEP_RUNNERS["reretranslate_routing"](db, auto_apply=True)
            assert r4["calls"] == 1 and r4["applied"] == 1

            r5 = dm.STEP_RUNNERS["character_disambig"](db, auto_apply=True)
            assert r5["calls"] == 1 and r5["hits"] == 1

            r6 = dm.STEP_RUNNERS["book_tagging"](db, auto_apply=True)
            assert r6["calls"] == 1 and r6["applied"] == 1
            assigned_tags = [
                t.name
                for t in db.query(Tag).join(BookTag, BookTag.tag_id == Tag.id).filter(BookTag.book_folderName == "테스트작품").all()
            ]
            assert "판타지" in assigned_tags

            r7 = dm.STEP_RUNNERS["illustration_match"](db, auto_apply=True)
            assert r7["calls"] == 1 and r7["applied"] == 1
            assert db.query(NovelIllustration).filter(NovelIllustration.id == illu_id).first().after_pid == "L2"


def test_auto_sweep_respects_reserve_rpd_and_router_endpoints(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://kakuyomu.jp/works/3/episodes/1",
            pid="L1",
            original="テスト文",
            translated="테스트 문장",
            timestamp=now,
            updated_at=now,
            folderName="스윕소설",
            title="1화",
        )
        db.add(t1)
        db.flush()
        db.add(
            AiReviewQueue(
                translation_id=t1.id,
                original_text="テスト文",
                old_translated_text="구번역",
                ai_translated_text="테스트 문장",
                status="pending_review",
                model_used="gemini-3.8-flash",
                created_at=now,
                updated_at=now,
            )
        )
        db.commit()

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "choice":
                first_k = next(iter((spec.get("criteria") or {}).keys()), "NONE")
                answers[k] = {"type": "choice", "choice": first_k, "confidence": 0.95}
            else:
                answers[k] = {"type": "noul", "noul": 0.1, "confidence": 0.9}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 250, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    # Reserve 9,998 of 10,000 => only 2 calls allowed!
    res = dm.run_decisions_sweep_bg(max_calls=10, reserve_rpd=DECISION_DAILY_RPD_LIMIT - 2, auto_apply=False)
    assert res["calls_made"] == 2
    assert "reserve_rpd_reached" in res["stop_reason"]

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    page_res = client.get("/decisions")
    assert page_res.status_code == 200
    assert "Gemini Decisions Studio" in page_res.text
    assert "escapeHtml(preview)" not in page_res.text
    assert "lines.join('<br>')" in page_res.text

    ov = client.get("/api/decisions/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["quota"]["calls_today"] == 2
    assert len(ov_data["modules"]) == 8

    usage = client.get("/api/decisions/usage")
    assert usage.status_code == 200
    assert usage.json()["history"]["total"] == 2

    evals = client.get("/api/decisions/evaluations")
    assert evals.status_code == 200
    assert evals.json()["total"] >= 1

    # Verify /decisions is also mounted in server.server.app
    from server.server import app as prod_app
    route_paths = {getattr(r, "path", "") for r in prod_app.routes}
    assert "/decisions" in route_paths
    assert "/api/decisions/overview" in route_paths


def test_one_time_safety_split_and_defer_on_both_failed_triage(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    # Part A: Single step splits ONCE (left clean passes, right half with toxic stays pending_review in DB)
    with sdb.SessionLocal() as db:
        t_cens = Translation(
            url="https://kakuyomu.jp/works/999/episodes/1",
            pid="L1",
            original="検閲テスト",
            translated="",
            timestamp=0,
            updated_at=now,
            folderName="검열소설",
            title="1화",
        )
        t_rows = [
            Translation(
                url="https://novel18.syosetu.com/n4913gc/1/",
                pid="L1",
                original="おはよう",
                translated="좋은 아침",
                timestamp=now,
                updated_at=now,
                folderName="성인도메인소설",
                title="1화",
            ),
            Translation(
                url="https://novel18.syosetu.com/n4913gc/1/",
                pid="L2",
                original="こんにちは",
                translated="안녕하세요",
                timestamp=now,
                updated_at=now,
                folderName="성인도메인소설",
                title="1화",
            ),
            Translation(
                url="https://novel18.syosetu.com/n4913gc/1/",
                pid="L3",
                original="SENSITIVE_TRIGGER_TEXT",
                translated="금칙어 포함 문장",
                timestamp=now,
                updated_at=now,
                folderName="성인도메인소설",
                title="1화",
            ),
            Translation(
                url="https://novel18.syosetu.com/n4913gc/1/",
                pid="L4",
                original="さようなら",
                translated="안녕히 가세요",
                timestamp=now,
                updated_at=now,
                folderName="성인도메인소설",
                title="1화",
            ),
        ]
        db.add_all([t_cens, *t_rows])
        db.flush()
        db.add(ManualTranslationNovel(folderName="검열소설", source_url="https://kakuyomu.jp/works/999", created_at=now))

        q_cens = AiReviewQueue(
            translation_id=t_cens.id,
            original_text=t_cens.original,
            old_translated_text="원문",
            ai_translated_text="검열 테스트",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_items = [
            AiReviewQueue(
                translation_id=tr.id,
                original_text=tr.original,
                old_translated_text=f"old_{i}",
                ai_translated_text=tr.translated,
                status="pending_review",
                model_used="gemini-3.8-flash",
                created_at=now,
                updated_at=now,
            )
            for i, tr in enumerate(t_rows)
        ]
        db.add_all([q_cens, *q_items])
        db.commit()
        q_cens_id = q_cens.id
        q_ids = [q.id for q in q_items]

    def fake_post(url, json=None, headers=None, timeout=60):
        inp = str((json or {}).get("input") or "")
        if "SENSITIVE_TRIGGER_TEXT" in inp:
            return _FakeResp(
                400,
                {
                    "error": {
                        "message": "Input blocked: The prompt could not be submitted.",
                        "code": "prohibited_content",
                    }
                },
            )
        qs = (json or {}).get("questions") or {}
        answers = {
            k: {"type": "choice", "choice": "approve_ai", "confidence": 0.95, "probabilities": {"approve_ai": 0.95}}
            for k in qs
        }
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 200, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    with sdb.SessionLocal() as db:
        ranked = dm.get_ranked_modules_status(db)
        triage_stat = next(m for m in ranked if m["module_key"] == "ai_review_triage")
        assert triage_stat["pending_count"] == 4

        res = dm.STEP_RUNNERS["ai_review_triage"](db, auto_apply=True)
        # Exactly 3 calls: 1 full batch (blocked) + 1 left half (ok) + 1 right half (blocked, no deeper split!)
        assert res["calls"] == 3
        assert res["applied"] == 2
        assert res["deferred"] == 2

        # ManualTranslationNovel untouched
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.entity_key == f"queue:{q_cens_id}").first() is None
        # Left half approved
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_ids[0]).first().status == "approved"
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_ids[1]).first().status == "approved"
        # Right half deferred back to pending_review WITHOUT creating safety_blocked DecisionEvaluation
        for qid in q_ids[2:]:
            assert db.query(DecisionEvaluation).filter(DecisionEvaluation.entity_key == f"queue:{qid}").first() is None
            assert db.query(AiReviewQueue).filter(AiReviewQueue.id == qid).first().status == "pending_review"

    # Part B: 10-item batch where BOTH halves are blocked + 2 clean items in next batch ->
    # sweep splits ONCE (3 calls), leaves 10 in pending_review, advances to next batch (1 call) -> total 4 calls!
    _clear_decision_tables()
    with sdb.SessionLocal() as db:
        first_batch_ids = []
        second_batch_ids = []
        for idx in range(12):
            is_toxic = idx in (2, 7)  # index 2 in left half (0..4), index 7 in right half (5..9)
            orig = f"SENSITIVE_TRIGGER_TEXT_{idx}" if is_toxic else f"clean_sentence_{idx}"
            tr = Translation(
                url="https://novel18.syosetu.com/n4913gc/2/",
                pid=f"L{idx+1}",
                original=orig,
                translated=f"번역문_{idx}",
                timestamp=now,
                updated_at=now,
                folderName="성인도메인소설",
                title="2화",
            )
            db.add(tr)
            db.flush()
            qi = AiReviewQueue(
                translation_id=tr.id,
                original_text=orig,
                old_translated_text=f"old_{idx}",
                ai_translated_text=f"번역문_{idx}",
                status="pending_review",
                model_used="gemini-3.8-flash",
                created_at=now,
                updated_at=now,
            )
            db.add(qi)
            db.flush()
            if idx < 10:
                first_batch_ids.append(qi.id)
            else:
                second_batch_ids.append(qi.id)
        db.commit()

    sweep = dm.run_decisions_sweep_bg(module_key="ai_review_triage", max_calls=20, reserve_rpd=0, auto_apply=True)
    # 3 calls for first batch (1 initial + 1 left + 1 right, NO recursive split) + 1 call for next batch = 4!
    assert sweep["calls_made"] == 4
    assert sweep["total_deferred"] == 10
    assert sweep["total_applied"] == 2
    assert sweep["stop_reason"] == "all_queues_empty"

    with sdb.SessionLocal() as db:
        # First 10 remain pending_review with zero DecisionEvaluation rows (returned to queue)
        assert db.query(DecisionEvaluation).count() == 2
        for qid in first_batch_ids:
            assert db.query(AiReviewQueue).filter(AiReviewQueue.id == qid).first().status == "pending_review"
        for qid in second_batch_ids:
            assert db.query(AiReviewQueue).filter(AiReviewQueue.id == qid).first().status == "approved"
        ranked_after = dm.get_ranked_modules_status(db)
        assert next(m for m in ranked_after if m["module_key"] == "ai_review_triage")["pending_count"] == 10


def test_all_other_decision_modules_one_time_split_and_defer_to_next(monkeypatch, tmp_path):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr("server.services.decision_modules.settings.data_dir", str(tmp_path))

    img_dir = tmp_path / "illustrations" / "book_test"
    img_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("illu_bad.png", "illu_ok.png"):
        img = Image.new("RGB", (8, 8), color=(80, 120, 200))
        img.save(img_dir / fname)

    with sdb.SessionLocal() as db:
        # Clean book (B_정상책) and blocked book (A_차단책) - 1 episode each
        # sorted(normal_books) picks "A_차단책" first, then "B_정상책"
        b_ok_paras = [
            Translation(
                url="https://kakuyomu.jp/works/ok/episodes/1",
                pid="L1",
                original="異世界ファンタジー冒険",
                translated="이세계 판타지 모험이 시작되었다.",
                timestamp=now,
                updated_at=now,
                folderName="B_정상책",
                title="1화",
            ),
            Translation(
                url="https://kakuyomu.jp/works/ok/episodes/1",
                pid="L2",
                original="★★★あとがき★★★",
                translated="★★★후기★★★",
                timestamp=now,
                updated_at=now,
                folderName="B_정상책",
                title="1화",
            ),
        ]
        a_bad_paras = [
            Translation(
                url="https://novel18.syosetu.com/n1111aa/1/",
                pid=f"L{idx+1}",
                original=f"BLOCKED_TRIGGER_PARAGRAPH_{idx}",
                translated=f"BLOCKED_TRIGGER_PARAGRAPH_{idx} 수위 문단",
                timestamp=now,
                updated_at=now,
                folderName="A_차단책",
                title="1화",
            )
            for idx in range(4)
        ]
        db.add_all([*b_ok_paras, *a_bad_paras])
        db.flush()

        illu_bad = NovelIllustration(
            book_name="A_차단책",
            chapter_url="https://novel18.syosetu.com/n1111aa/1/",
            chapter_title="1화",
            after_pid="END",
            sort_order=0,
            caption="차단장면",
            file_rel_path="book_test/illu_bad.png",
            mime_type="image/png",
            created_at=now,
            updated_at=now,
        )
        illu_ok = NovelIllustration(
            book_name="B_정상책",
            chapter_url="https://kakuyomu.jp/works/ok/episodes/1",
            chapter_title="1화",
            after_pid="END",
            sort_order=1,
            caption="정상장면",
            file_rel_path="book_test/illu_ok.png",
            mime_type="image/png",
            created_at=now,
            updated_at=now,
        )
        db.add_all([illu_bad, illu_ok])
        db.commit()
        illu_bad_id, illu_ok_id = illu_bad.id, illu_ok.id

    def fake_post(url, json=None, headers=None, timeout=60):
        inp_str = str((json or {}).get("input") or "")
        if any(tok in inp_str for tok in ("BLOCKED_TRIGGER_PARAGRAPH", "BLOCKED_RERET_", "BLOCKED_CHAR_")):
            return _FakeResp(
                400,
                {
                    "error": {
                        "message": "Input blocked: policy prohibited_content",
                        "code": "prohibited_content",
                    }
                },
            )
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "choice":
                crit = spec.get("criteria") or {}
                if "gemini-3.7-flash" in crit:
                    answers[k] = {"type": "choice", "choice": "gemini-3.7-flash", "confidence": 0.92}
                elif k == "afterword_sep":
                    chosen = next((ck for ck, cv in crit.items() if "あとがき" in str(cv)), "NONE")
                    answers[k] = {"type": "choice", "choice": chosen, "confidence": 0.95}
                elif k == "preface_sep":
                    answers[k] = {"type": "choice", "choice": "NONE", "confidence": 0.95}
                elif k == "best_pid":
                    answers[k] = {"type": "choice", "choice": "L2", "confidence": 0.94}
                else:
                    first_k = next(iter(crit.keys()), "NONE")
                    answers[k] = {"type": "choice", "choice": first_k, "confidence": 0.91}
            else:
                instr = spec.get("instructions") or ""
                if "판타지" in instr or "실제 인명" in instr:
                    answers[k] = {"type": "noul", "noul": 0.90, "confidence": 0.90}
                else:
                    answers[k] = {"type": "noul", "noul": 0.10, "confidence": 0.90}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 150, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )
    monkeypatch.setattr(
        "server.services.decision_modules.load_character_rules",
        lambda: {"B_정상책": [{"id": "r1", "source": "悠", "target": "유우", "enabled": True, "description": "주인공"}]},
    )

    # Phase 1: Book/Episode/Illustration modules (each tries A_차단책 -> 1 half-split -> defers -> succeeds on B_정상책)
    for mkey in (
        "separator_detect",
        "semantic_audit",
        "book_tagging",
        "illustration_match",
    ):
        sw = dm.run_decisions_sweep_bg(module_key=mkey, max_calls=20, reserve_rpd=0, auto_apply=True)
        assert sw["calls_made"] == 4, f"{mkey}: expected 4 calls (3 split + 1 next), got {sw}"
        assert sw["total_deferred"] == 1, f"{mkey}: expected 1 deferred entity, got {sw}"
        assert sw["stop_reason"] == "all_queues_empty", f"{mkey}: got {sw['stop_reason']}"

    # Phase 2: Multi-item batch modules (reretranslate_routing 41 items, character_disambig 36 items)
    with sdb.SessionLocal() as db:
        for idx in range(41):
            is_bad = idx in (2, 30)  # batch 1 = 0..39 -> left(0..19) & right(20..39) both blocked; batch 2 = idx 40 clean!
            t_r = Translation(
                url="https://kakuyomu.jp/works/ok/episodes/1",
                pid=f"R{idx}",
                original=f"BLOCKED_RERET_{idx}" if is_bad else f"clean_reret_{idx}",
                translated=f"기존번역_{idx}",
                timestamp=now,
                updated_at=now,
                folderName="B_정상책",
                title="1화",
            )
            db.add(t_r)
            db.flush()
            db.add(
                AiReviewQueue(
                    translation_id=t_r.id,
                    original_text=t_r.original,
                    old_translated_text=f"old_{idx}",
                    ai_translated_text="",
                    status="pending_reretranslate",
                    model_used="gemini-3.8-flash",
                    created_at=now,
                    updated_at=now,
                )
            )

        for idx in range(36):
            is_bad = idx in (2, 25)
            db.add(
                Translation(
                    url="https://kakuyomu.jp/works/ok/episodes/1",
                    pid=f"C{idx}",
                    original=f"悠 BLOCKED_CHAR_{idx}" if is_bad else f"悠 走る {idx}",
                    translated=f"하루가 달린다 {idx}",
                    timestamp=now,
                    updated_at=now,
                    folderName="B_정상책",
                    title="1화",
                )
            )
        db.commit()

    for mkey, expected_deferred in (("reretranslate_routing", 40), ("character_disambig", 35)):
        sw = dm.run_decisions_sweep_bg(module_key=mkey, max_calls=20, reserve_rpd=0, auto_apply=True)
        assert sw["calls_made"] == 4, f"{mkey}: expected 4 calls (3 split + 1 next), got {sw}"
        assert sw["total_deferred"] == expected_deferred, f"{mkey}: got {sw}"
        assert sw["stop_reason"] == "all_queues_empty", f"{mkey}: got {sw['stop_reason']}"

    with sdb.SessionLocal() as db:
        # None of the modules wrote any safety_blocked rows!
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.verdict == "safety_blocked").count() == 0
        # A_차단책 remained deferred (untouched in DB) for separator_detect, book_tagging, semantic_audit, illustration_match
        assert (
            db.query(DecisionEvaluation)
            .filter(DecisionEvaluation.folder_name == "A_차단책")
            .count()
            == 0
        )
        # B_정상책 succeeded across all of them!
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "reretranslate_routing").count() == 1
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "character_disambig").count() == 1
        assert db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == "B_정상책").first() is not None
        assert db.query(BookTag).filter(BookTag.book_folderName == "B_정상책").count() >= 1
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "semantic_audit", DecisionEvaluation.folder_name == "B_정상책").count() == 1
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.entity_key == f"illust:{illu_bad_id}").first() is None
        assert db.query(NovelIllustration).filter(NovelIllustration.id == illu_ok_id).first().after_pid == "L2"


def test_decision_analytics_cumulative_daily_detail_and_modal_cross_links():
    import datetime
    import zoneinfo

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    la_tz = zoneinfo.ZoneInfo("America/Los_Angeles")
    la_now = datetime.datetime.now(la_tz)
    cur_date = la_now.date()
    prev_date = cur_date - datetime.timedelta(days=1)
    cur_ts = int(datetime.datetime(cur_date.year, cur_date.month, cur_date.day, 1, 15, tzinfo=la_tz).timestamp())
    prev_ts = int(datetime.datetime(prev_date.year, prev_date.month, prev_date.day, 10, 30, tzinfo=la_tz).timestamp())

    with sdb.SessionLocal() as db:
        # 1) Previous LA quota day: 2 decision calls (200 ok + 451 safety)
        db.add_all([
            DecisionCallLog(
                timestamp=prev_ts,
                module_key="ai_review_triage",
                target_label="이전주기 배치",
                status_code=200,
                input_tokens=1200,
                question_count=30,
                items_processed=30,
                hits_count=25,
                latency_ms=420,
            ),
            DecisionCallLog(
                timestamp=prev_ts + 60,
                module_key="semantic_audit",
                target_label="이전주기 감사 차단",
                status_code=451,
                input_tokens=800,
                question_count=20,
                items_processed=20,
                hits_count=0,
                latency_ms=310,
                error_detail="SAFETY_BLOCKED",
            ),
            # 2) Current LA quota day: 2 decision calls (200 ok + 400 err)
            DecisionCallLog(
                timestamp=cur_ts,
                module_key="ai_review_triage",
                target_label="오늘 배치",
                status_code=200,
                input_tokens=1500,
                question_count=30,
                items_processed=30,
                hits_count=28,
                latency_ms=380,
            ),
            DecisionCallLog(
                timestamp=cur_ts + 30,
                module_key="book_tagging",
                target_label="오늘 태깅 오류",
                status_code=400,
                input_tokens=400,
                question_count=10,
                items_processed=0,
                hits_count=0,
                latency_ms=250,
                error_detail="HTTP 400",
            ),
            # 3) Evaluations (2 applied, 1 pending, 1 dismissed)
            DecisionEvaluation(
                module_key="ai_review_triage",
                entity_key="queue:101",
                folder_name="일반소설A",
                verdict="approve_ai",
                confidence=0.96,
                applied=1,
                created_at=cur_ts,
                updated_at=cur_ts,
            ),
            DecisionEvaluation(
                module_key="ai_review_triage",
                entity_key="queue:102",
                folder_name="일반소설A",
                verdict="approve_ai",
                confidence=0.92,
                applied=1,
                created_at=prev_ts,
                updated_at=prev_ts,
            ),
            DecisionEvaluation(
                module_key="semantic_audit",
                entity_key="ep:https://kakuyomu.jp/works/1/episodes/1",
                folder_name="일반소설A",
                verdict="mistranslated",
                confidence=0.88,
                applied=0,
                created_at=cur_ts,
                updated_at=cur_ts,
            ),
            DecisionEvaluation(
                module_key="book_tagging",
                entity_key="book:일반소설A",
                folder_name="일반소설A",
                verdict="tags_recommended",
                confidence=0.78,
                applied=-1,
                created_at=cur_ts,
                updated_at=cur_ts,
            ),
            # 4) Translation ApiCallLog (must remain strictly separated from Decisions stats!)
            ApiCallLog(timestamp=cur_ts, model="gemini-3.5-flash-lite", status_code=200),
        ])
        db.commit()

    from server.server import app as prod_app

    client = TestClient(prod_app)

    res = client.get("/api/decisions/analytics")
    assert res.status_code == 200
    data = res.json()
    s = data["summary"]
    assert s["total_calls"] == 4
    assert s["ok_calls"] == 2
    assert s["safety_blocked_calls"] == 1
    assert s["error_calls"] == 2  # status != 200 (451 + 400)
    assert s["total_input_tokens"] == 3900
    assert s["total_items_processed"] == 80
    assert s["total_hits"] == 53
    assert s["active_days"] == 2
    assert s["avg_rpd"] == 2.0
    assert s["current_cycle"]["total_calls"] == 2
    assert s["prev_cycle"]["total_calls"] == 2
    assert s["evaluations"]["total"] == 4
    assert s["evaluations"]["applied"] == 2
    assert s["evaluations"]["pending"] == 1
    assert s["evaluations"]["dismissed"] == 1

    assert [d["quota_date"] for d in data["daily_series"]] == [prev_date.isoformat(), cur_date.isoformat()]
    assert [d["quota_date"] for d in data["daily_history"]] == [cur_date.isoformat(), prev_date.isoformat()]
    assert data["daily_history"][0]["applied_count"] == 1
    assert len(data["hourly_distribution"]["hours"]) == 24
    assert len(data["dow_distribution"]["days"]) == 7

    by_mod = {m["module_key"]: m for m in data["by_module"]}
    assert by_mod["ai_review_triage"]["calls"] == 2
    assert by_mod["ai_review_triage"]["eval_applied"] == 2
    assert by_mod["ai_review_triage"]["module_title"]

    # Day detail endpoint
    day_res = client.get(f"/api/decisions/analytics/day/{cur_date.isoformat()}")
    assert day_res.status_code == 200
    day_data = day_res.json()
    assert day_data["summary"]["total_calls"] == 2
    assert len(day_data["hourly"]) == 24
    assert len(day_data["by_module_status"]) == 2

    bad_day = client.get("/api/decisions/analytics/day/not-a-date")
    assert bad_day.status_code == 400

    # Strict separation: /admin/analytics translation RPD sees only 1 translation call, not 4 decision calls
    adm_res = client.get("/admin/analytics")
    assert adm_res.status_code == 200
    assert adm_res.json()["rpd_stats"]["total_calls"] == 1

    # Modals & cross-switcher links present in both /decisions and /admin
    dec_html = client.get("/decisions")
    assert dec_html.status_code == 200
    assert "decisionStatsModal" in dec_html.text
    assert "switchDecisionStatsSource" in dec_html.text
    assert "/admin?open_stats=1" in dec_html.text
    assert "evalFocusPopupModal" in dec_html.text
    assert "globalCompletionOverlay" in dec_html.text
    assert "webInspectFolderSelect" in dec_html.text
    assert "undoLastAction" in dec_html.text

    adm_html = client.get("/admin")
    assert adm_html.status_code == 200
    assert "switchStatsSourceDecisionsBtn" in adm_html.text
    assert "adminDecisionStatsPane" in adm_html.text
    assert "/decisions?open_stats=1" in adm_html.text


def test_pre_apply_override_and_undo_across_modules(monkeypatch, tmp_path):
    from server.models import SentenceHighlight

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    with sdb.SessionLocal() as db:
        db.query(SentenceHighlight).delete()
        db.commit()

    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )
    monkeypatch.setattr("server.services.illustration_service.settings.data_dir", str(tmp_path))

    fake_rules_store = {
        "테스트작품": [{"source": "さくら", "target": "사쿠라", "exceptions": []}],
    }
    monkeypatch.setattr("server.services.decision_modules.load_character_rules", lambda: json.loads(json.dumps(fake_rules_store)))

    def fake_save_rules(new_rules):
        fake_rules_store.clear()
        fake_rules_store.update(new_rules)

    monkeypatch.setattr("server.services.decision_modules.save_character_rules", fake_save_rules)

    now = int(time.time())

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://ncode.syosetu.com/n9900xx/1/",
            pid="p1",
            original="これはテスト文です。",
            translated="이것은 구번역입니다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t2 = Translation(
            url="https://ncode.syosetu.com/n9900xx/1/",
            pid="p2",
            original="さくらが咲いた。",
            translated="사쿠라 꽃이 피었다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        db.add_all([t1, t2])
        db.flush()

        q1 = AiReviewQueue(
            translation_id=t1.id,
            original_text=t1.original,
            old_translated_text=t1.translated,
            ai_translated_text="이것은 AI 기본 번역입니다.",
            status="pending_review",
            model_used="gemini-2.5-flash",
            created_at=now,
            updated_at=now,
        )
        db.add(q1)
        db.flush()

        ev_triage = DecisionEvaluation(
            module_key="ai_review_triage",
            entity_key=f"queue:{q1.id}",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="approve_ai",
            confidence=0.92,
            payload_json=json.dumps(
                {
                    "queue_id": q1.id,
                    "translation_id": t1.id,
                    "original_text": t1.original,
                    "old_translated_text": t1.translated,
                    "ai_translated_text": q1.ai_translated_text,
                },
                ensure_ascii=False,
            ),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_sem_save = DecisionEvaluation(
            module_key="semantic_audit",
            entity_key=f"ep:{t1.url}",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="suspect",
            confidence=0.88,
            payload_json=json.dumps(
                {
                    "flagged": [
                        {
                            "translation_id": t2.id,
                            "pid": "p2",
                            "prob": 0.9,
                            "original": t2.original,
                            "translated": t2.translated,
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_sem_hl = DecisionEvaluation(
            module_key="semantic_audit",
            entity_key=f"ep_hl:{t1.url}",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="suspect",
            confidence=0.86,
            payload_json=json.dumps(
                {
                    "flagged": [
                        {
                            "translation_id": t2.id,
                            "pid": "p2",
                            "prob": 0.86,
                            "original": t2.original,
                            "translated": t2.translated,
                        }
                    ]
                },
                ensure_ascii=False,
            ),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_sep = DecisionEvaluation(
            module_key="separator_detect",
            entity_key="book:테스트작품",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="detected",
            confidence=0.95,
            payload_json=json.dumps({"detected_separators": ["◇◇◇"]}, ensure_ascii=False),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_tag = DecisionEvaluation(
            module_key="book_tagging",
            entity_key="book:테스트작품",
            folder_name="테스트작품",
            target_url=None,
            verdict="tagged",
            confidence=0.93,
            payload_json=json.dumps({"recommended_tags": ["판타지"]}, ensure_ascii=False),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ill0 = NovelIllustration(
            book_name="테스트작품",
            chapter_url=t1.url,
            chapter_title="1화",
            after_pid="p1",
            sort_order=0,
            caption="초기 캡션",
            file_rel_path="test/ill0.png",
            mime_type="image/png",
            width=32,
            height=32,
            file_size=128,
            created_at=now,
            updated_at=now,
        )
        db.add(ill0)
        db.flush()

        ev_illu = DecisionEvaluation(
            module_key="illustration_match",
            entity_key=f"illu:{ill0.id}",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="matched",
            confidence=0.91,
            payload_json=json.dumps({"illustration_id": ill0.id, "recommended_pid": "p1", "caption": "초기 캡션"}, ensure_ascii=False),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_rere = DecisionEvaluation(
            module_key="reretranslate_routing",
            entity_key=f"queue:{q1.id}",
            folder_name="테스트작품",
            target_url=t1.url,
            verdict="gemini-2.5-pro",
            confidence=0.90,
            payload_json=json.dumps(
                {
                    "queue_id": q1.id,
                    "translation_id": t1.id,
                    "recommended_model": "gemini-2.5-pro",
                    "original_text": t1.original,
                    "translated": t1.translated,
                },
                ensure_ascii=False,
            ),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        ev_char = DecisionEvaluation(
            module_key="character_disambig",
            entity_key=f"char:{t2.id}:さくら",
            folder_name="테스트작품",
            target_url=t2.url,
            verdict="false_positive",
            confidence=0.89,
            payload_json=json.dumps(
                {"translation_id": t2.id, "source": "さくら", "translated": t2.translated},
                ensure_ascii=False,
            ),
            applied=0,
            created_at=now,
            updated_at=now,
        )
        db.add_all([ev_triage, ev_sem_save, ev_sem_hl, ev_sep, ev_tag, ev_illu, ev_rere, ev_char])
        db.commit()
        ids = {
            "t1": t1.id,
            "t2": t2.id,
            "q1": q1.id,
            "triage": ev_triage.id,
            "sem_save": ev_sem_save.id,
            "sem_hl": ev_sem_hl.id,
            "sep": ev_sep.id,
            "tag": ev_tag.id,
            "illu": ev_illu.id,
            "rere": ev_rere.id,
            "char": ev_char.id,
        }

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # 1) ai_review_triage with pre-apply edited_translated + Undo
    r = client.post(
        f"/api/decisions/evaluations/{ids['triage']}/apply",
        json={"override": {"verdict": "approve_ai", "edited_translated": "사용자가 직접 수정한 번역"}},
    )
    assert r.status_code == 200 and r.json()["success"] is True
    assert r.json()["item"]["can_undo"] is True
    with sdb.SessionLocal() as db:
        assert db.get(Translation, ids["t1"]).translated == "사용자가 직접 수정한 번역"
        assert db.get(AiReviewQueue, ids["q1"]).status == "approved"
    ru = client.post(f"/api/decisions/evaluations/{ids['triage']}/undo")
    assert ru.status_code == 200 and ru.json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.get(Translation, ids["t1"]).translated == "이것은 구번역입니다."
        assert db.get(AiReviewQueue, ids["q1"]).status == "pending_review"
        assert db.get(DecisionEvaluation, ids["triage"]).applied == 0

    # 2) semantic_audit direct_save override + Undo, then highlight override + Undo
    r2 = client.post(
        f"/api/decisions/evaluations/{ids['sem_save']}/apply",
        json={
            "override": {
                "target_action": "direct_save",
                "selected_tids": [ids["t2"]],
                "edited_paragraphs": {str(ids["t2"]): "벚꽃이 활짝 피었다."},
            }
        },
    )
    assert r2.status_code == 200 and r2.json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.get(Translation, ids["t2"]).translated == "벚꽃이 활짝 피었다."
    assert client.post(f"/api/decisions/evaluations/{ids['sem_save']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.get(Translation, ids["t2"]).translated == "사쿠라 꽃이 피었다."

    r2b = client.post(
        f"/api/decisions/evaluations/{ids['sem_hl']}/apply",
        json={"override": {"target_action": "highlight", "selected_tids": [ids["t2"]], "note": "표시 메모"}},
    )
    assert r2b.status_code == 200 and r2b.json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(SentenceHighlight).count() == 1
    assert client.post(f"/api/decisions/evaluations/{ids['sem_hl']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(SentenceHighlight).count() == 0

    # 3) separator_detect override + Undo
    r3 = client.post(
        f"/api/decisions/evaluations/{ids['sep']}/apply",
        json={"override": {"separators": ["***", "◇◇◇"]}},
    )
    assert r3.status_code == 200 and r3.json()["success"] is True
    with sdb.SessionLocal() as db:
        sep_row = db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == "테스트작품").first()
        assert "***" in json.loads(sep_row.separators)
    assert client.post(f"/api/decisions/evaluations/{ids['sep']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == "테스트작품").first() is None

    # 4) book_tagging override + Undo
    r4 = client.post(
        f"/api/decisions/evaluations/{ids['tag']}/apply",
        json={"override": {"tags": ["이세계", "힐링"]}},
    )
    assert r4.status_code == 200 and r4.json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(BookTag).filter(BookTag.book_folderName == "테스트작품").count() == 2
    assert client.post(f"/api/decisions/evaluations/{ids['tag']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(BookTag).filter(BookTag.book_folderName == "테스트작품").count() == 0

    # 5) illustration_match override + Undo
    r5 = client.post(
        f"/api/decisions/evaluations/{ids['illu']}/apply",
        json={"override": {"recommended_pid": "p2", "caption": "수정된 캡션"}},
    )
    assert r5.status_code == 200 and r5.json()["success"] is True
    with sdb.SessionLocal() as db:
        ill = db.query(NovelIllustration).first()
        assert ill is not None and ill.after_pid == "p2" and ill.caption == "수정된 캡션"
    assert client.post(f"/api/decisions/evaluations/{ids['illu']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        ill = db.query(NovelIllustration).first()
        assert ill is not None and ill.after_pid == "p1" and ill.caption == "초기 캡션"

    # 6) reretranslate_routing override (model update + Undo)
    r6 = client.post(
        f"/api/decisions/evaluations/{ids['rere']}/apply",
        json={"override": {"recommended_model": "gemini-3.6-pro"}},
    )
    assert r6.status_code == 200 and r6.json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.get(AiReviewQueue, ids["q1"]).model_used == "gemini-3.6-pro"
    assert client.post(f"/api/decisions/evaluations/{ids['rere']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.get(AiReviewQueue, ids["q1"]).model_used == "gemini-2.5-flash"

    # 7) character_disambig add_exception override + Undo
    r7 = client.post(
        f"/api/decisions/evaluations/{ids['char']}/apply",
        json={"override": {"action": "add_exception", "exception_word": "さくらが咲いた"}},
    )
    assert r7.status_code == 200 and r7.json()["success"] is True
    assert "さくらが咲いた" in fake_rules_store["테스트작품"][0]["exceptions"]
    assert client.post(f"/api/decisions/evaluations/{ids['char']}/undo").json()["success"] is True
    assert "さくらが咲いた" not in fake_rules_store["테스트작품"][0]["exceptions"]


def test_evaluations_facet_counts_and_filters():
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    with sdb.SessionLocal() as db:
        db.add_all(
            [
                DecisionEvaluation(
                    module_key="ai_review_triage",
                    entity_key="f1",
                    folder_name="소설A",
                    target_url="https://example.com/1",
                    verdict="approve_ai",
                    confidence=0.95,
                    payload_json=json.dumps({"reason": "알파"}, ensure_ascii=False),
                    applied=0,
                    created_at=now,
                    updated_at=now,
                ),
                DecisionEvaluation(
                    module_key="semantic_audit",
                    entity_key="f2",
                    folder_name="소설B",
                    target_url="https://example.com/2",
                    verdict="clean",
                    confidence=0.62,
                    payload_json=json.dumps({"low_conf_clean": True, "recheck_count": 0}, ensure_ascii=False),
                    applied=0,
                    created_at=now,
                    updated_at=now,
                ),
                DecisionEvaluation(
                    module_key="book_tagging",
                    entity_key="f3",
                    folder_name="소설A",
                    target_url=None,
                    verdict="tagged",
                    confidence=0.82,
                    payload_json=json.dumps({"reason": "베타"}, ensure_ascii=False),
                    applied=1,
                    created_at=now,
                    updated_at=now,
                ),
            ]
        )
        db.commit()

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    res = client.get("/api/decisions/evaluations", params={"applied": 0})
    assert res.status_code == 200
    data = res.json()
    assert data["total"] == 2
    facets = data["facet_counts"]
    assert facets["by_applied"]["0"] == 2
    assert facets["by_applied"]["1"] == 1
    assert facets["by_applied"]["all"] == 3
    assert facets["by_module"]["ai_review_triage"] == 1
    assert facets["by_module"]["semantic_audit"] == 1
    assert facets["by_confidence"]["0.90"] == 1
    assert facets["by_confidence"]["low_70"] == 1
    assert facets["by_confidence"]["low_clean"] == 1
    assert facets["folder_total"] == 2
    folder_map = {f["folder_name"]: f["count"] for f in facets["by_folder"]}
    assert folder_map == {"소설A": 1, "소설B": 1}

    # Verify low_conf_clean_only & max_confidence & search filters
    low_clean_res = client.get("/api/decisions/evaluations", params={"low_conf_clean_only": "true"})
    assert low_clean_res.json()["total"] == 1
    assert low_clean_res.json()["items"][0]["folder_name"] == "소설B"

    search_res = client.get("/api/decisions/evaluations", params={"search": "알파"})
    assert search_res.json()["total"] == 1
    assert search_res.json()["items"][0]["folder_name"] == "소설A"

    max_conf_res = client.get("/api/decisions/evaluations", params={"max_confidence": 0.70})
    assert max_conf_res.json()["total"] == 1
    assert max_conf_res.json()["items"][0]["folder_name"] == "소설B"


def test_low_confidence_clean_recorded_and_rechecked_after_queues_empty(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://ncode.syosetu.com/n7777aa/1/",
            pid="p1",
            original="彼が静かに歩いた。",
            translated="그가 조용히 걸었다.",
            timestamp=now,
            updated_at=now,
            folderName="정상소설",
            title="1화",
        )
        db.add(t1)
        db.flush()
        tid = t1.id
        db.commit()

    pass_state = {"call_idx": 0}

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        pass_state["call_idx"] += 1
        answers = {}
        for k, spec in qs.items():
            # Pass 1: semantic_audit returns near-miss uncertain probability (0.42 < 0.85, conf 0.58 < 0.70)
            if k.startswith("p_") and spec.get("type") == "noul":
                answers[k] = {"type": "noul", "noul": 0.42, "confidence": 0.58}
            # Pass 2 recheck: finds a suspect translation
            elif k.startswith("rc_") and spec.get("type") == "noul":
                answers[k] = {"type": "noul", "noul": 0.88, "confidence": 0.91}
            elif spec.get("type") == "choice":
                first_k = next(iter((spec.get("criteria") or {}).keys()), "NONE")
                answers[k] = {"type": "choice", "choice": first_k, "confidence": 0.90}
            elif spec.get("type") == "bool":
                answers[k] = {"type": "bool", "bool": False, "confidence": 0.92}
            else:
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.95}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 180, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    with sdb.SessionLocal() as db:
        step1 = dm._step_semantic_audit(db, auto_apply=False)
        assert step1["calls"] == 1
        assert step1["hits"] == 0
        ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "semantic_audit").first()
        assert ev is not None
        assert ev.verdict == "clean"
        p1 = json.loads(ev.payload_json)
        assert p1.get("low_conf_clean") is True
        assert int(p1.get("recheck_count") or 0) == 0

        # Pass 2 recheck finds high-prob issue on rc_<tid> and sets recheck_count=1 so it won't loop
        rec1 = dm.run_low_conf_clean_recheck_step(db, module_key="semantic_audit", auto_apply=False)
        assert rec1["calls"] == 1
        assert rec1["rechecked"] == 1
        assert rec1["hits"] == 1

        db.refresh(ev)
        p2 = json.loads(ev.payload_json)
        assert int(p2.get("recheck_count") or 0) == 1
        assert p2.get("low_conf_clean") is False
        assert ev.verdict == "mistranslated"
        assert any(f.get("translation_id") == tid for f in (p2.get("flagged") or []))

        # Calling recheck again skips already rechecked items (exhausted=True)
        rec2 = dm.run_low_conf_clean_recheck_step(db, module_key="semantic_audit", auto_apply=False)
        assert rec2["exhausted"] is True


def test_web_inspector_illustrations_ruby_pids_and_apply_undo(monkeypatch, tmp_path):
    from server.services import decision_web_inspector as dwi

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )
    monkeypatch.setattr("server.services.illustration_service.settings.data_dir", str(tmp_path))

    ep_url = "https://ncode.syosetu.com/n8888bb/1/"
    sample_html = """
    <html><head><title>웹 검사 테스트</title></head><body>
      <h1 class="p-novel__title">제1화 웹 진단</h1>
      <div class="p-novel__text p-novel__text--preface"><p id="Lp1">작가 머리말</p></div>
      <div class="p-novel__text js-novel-text">
        <p id="L1">普通の段落です。</p>
        <p id="L2"><ruby>魔法<rt>まほう</rt></ruby>と<ruby>剣<rt>つるぎ</rt></ruby>の世界だ。</p>
        <p id="L3"><img src="https://img.example.com/scene01.png" alt="삽화1" /></p>
        <p id="L4"><em class="emphasisDots"><span>強</span><span>調</span></em>の場面。</p>
      </div>
    </body></html>
    """

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url=ep_url,
            pid="p1",
            original="普通の段落です。",
            translated="평범한 문단입니다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t2 = Translation(
            url=ep_url,
            pid="p2",
            # Simulate ruby-concatenated DB corruption: 魔法まほう + 剣つるぎ
            original="魔法まほうと剣つるぎの世界だ。",
            translated="마법마호우와 검츠루기의 세계다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        t4 = Translation(
            url=ep_url,
            pid="p4",
            original="強調の場面。",
            translated="강조의 장면.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        db.add_all([t1, t2, t4])
        db.flush()
        t2_id = t2.id
        db.commit()

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "noul":
                answers[k] = {"type": "noul", "noul": 0.91, "confidence": 0.93}
            else:
                answers[k] = {"type": "choice", "choice": "p2", "confidence": 0.94}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 220, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    with sdb.SessionLocal() as db:
        report = dwi.inspect_original_episode_web(
            db,
            url=ep_url,
            folder_name="테스트작품",
            html_override=sample_html,
            run_decision_api=True,
            auto_save_eval=True,
        )

    assert report["reachable"] is True
    assert report["platform"] == "syosetu"
    assert report["ruby_pids"] == ["p2"]
    assert len(report["ruby_paragraphs"]) == 1
    assert report["ruby_paragraphs"][0]["has_concatenated_in_db"] is True
    assert len(report["illustrations_found"]) == 1
    assert report["illustrations_found"][0]["after_pid"] == "p2"
    assert any(ep.get("pid") == "p4" for ep in (report["extra_diagnostics"].get("emphasis_pids") or []))
    assert len(report["created_evaluations"]) >= 2

    # Mock image download for web_illustration_scan apply + Undo
    img_bytes_io = io.BytesIO()
    Image.new("RGB", (40, 40), color=(200, 60, 40)).save(img_bytes_io, format="PNG")
    raw_png = img_bytes_io.getvalue()
    monkeypatch.setattr(
        dwi,
        "requests",
        SimpleNamespace(
            get=lambda *a, **kw: SimpleNamespace(status_code=200, content=raw_png, raise_for_status=lambda: None)
        ),
    )

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    evals = client.get("/api/decisions/evaluations").json()["items"]
    ill_ev = next(x for x in evals if x["module_key"] == "web_illustration_scan")
    ruby_ev = next(x for x in evals if x["module_key"] == "web_ruby_audit")

    # Apply web_illustration_scan + verify NovelIllustration created + Undo deletes it
    app_res = client.post(
        f"/api/decisions/evaluations/{ill_ev['id']}/apply",
        json={"override": {"recommended_pid": "p2", "caption": "웹 삽화 등록"}},
    )
    assert app_res.status_code == 200 and app_res.json()["success"] is True
    with sdb.SessionLocal() as db:
        ill = db.query(NovelIllustration).first()
        assert ill is not None and ill.after_pid == "p2" and ill.caption == "웹 삽화 등록"
    assert client.post(f"/api/decisions/evaluations/{ill_ev['id']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(NovelIllustration).count() == 0

    # Apply web_ruby_audit with clean original + edited translation + Undo restores DB
    ruby_res = client.post(
        f"/api/decisions/evaluations/{ruby_ev['id']}/apply",
        json={"override": {"edited_translated": "｜마법《마호우》와 ｜검《츠루기》의 세계다.", "apply_clean_original": True}},
    )
    assert ruby_res.status_code == 200 and ruby_res.json()["success"] is True
    with sdb.SessionLocal() as db:
        row = db.get(Translation, t2_id)
        assert row.translated == "｜마법《마호우》와 ｜검《츠루기》의 세계다."
        assert "｜魔法《まほう》" in row.original
    assert client.post(f"/api/decisions/evaluations/{ruby_ev['id']}/undo").json()["success"] is True
    with sdb.SessionLocal() as db:
        row = db.get(Translation, t2_id)
        assert row.translated == "마법마호우와 검츠루기의 세계다."
        assert row.original == "魔法まほうと剣つるぎの世界だ。"


def test_auto_sweep_stops_on_quota_reset_boundary(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    with sdb.SessionLocal() as db:
        for i in range(4):
            t = Translation(
                url=f"https://kakuyomu.jp/works/reset_test/episodes/{i+1}",
                pid="L1",
                original=f"テスト文 {i}",
                translated=f"테스트 문장 {i}",
                timestamp=now,
                updated_at=now,
                folderName="스윕소설",
                title=f"{i+1}화",
            )
            db.add(t)
        db.commit()

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {k: {"type": "noul", "noul": 0.1, "confidence": 0.9} for k in qs}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 120, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    call_counter = {"n": 0}

    def fake_quota_summary():
        call_counter["n"] += 1
        # Initial check (1) + loop round 1 (2,3): previous quota window
        # Subsequent checks (>=4): simulate crossing 16:00/17:00 reset into a new 10,000-RPD window
        if call_counter["n"] <= 3:
            return {"window_start_ts": 1000, "quota_reset_hour": 16, "remaining_rpd": 3000}
        return {"window_start_ts": 87400, "quota_reset_hour": 16, "remaining_rpd": 10000}

    monkeypatch.setattr("server.services.decision_modules.get_decision_quota_summary", fake_quota_summary)

    res = dm.run_decisions_sweep_bg(
        module_key="semantic_audit",
        max_calls=10,
        reserve_rpd=500,
        auto_apply=False,
        stop_at_reset=True,
    )
    assert res["calls_made"] == 1
    assert "quota_reset_reached" in res["stop_reason"]

    # When stop_at_reset=False, continues across the boundary to consume remaining episodes
    call_counter["n"] = 0
    res_cont = dm.run_decisions_sweep_bg(
        module_key="semantic_audit",
        max_calls=10,
        reserve_rpd=500,
        auto_apply=False,
        stop_at_reset=False,
    )
    assert res_cont["calls_made"] == 3
    assert res_cont["stop_reason"] == "all_queues_empty"


def test_ruby_paren_audit_and_module_reset_and_undo(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )

    with sdb.SessionLocal() as db:
        t_ruby = Translation(
            url="https://kakuyomu.jp/works/rp1/episodes/1",
            pid="p1",
            original="これは｜氷弾丸《アイスバレット》だ。",
            translated="이것은 빙탄환(아이스 불릿)이다.",
            timestamp=now,
            updated_at=now,
            folderName="루비소설",
            title="1화",
        )
        t_normal = Translation(
            url="https://kakuyomu.jp/works/rp1/episodes/1",
            pid="p2",
            original="彼女（幼馴染）が笑った。",
            translated="그녀(소꿉친구)가 웃었다.",
            timestamp=now,
            updated_at=now,
            folderName="루비소설",
            title="1화",
        )
        t_angle_fake = Translation(
            url="https://kakuyomu.jp/works/rp1/episodes/1",
            pid="p3",
            original="聖女の《秘密》を知る。",
            translated="성녀의《비밀》을 안다.",
            timestamp=now,
            updated_at=now,
            folderName="루비소설",
            title="1화",
        )
        db.add_all([t_ruby, t_normal, t_angle_fake])
        db.flush()
        id_ruby, id_norm, id_angle = t_ruby.id, t_normal.id, t_angle_fake.id
        db.commit()

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == f"rp_{id_ruby}":
                answers[k] = {"type": "choice", "choice": "legacy_paren_to_ruby", "confidence": 0.96}
            elif k == f"rp_{id_angle}":
                answers[k] = {"type": "choice", "choice": "angle_not_ruby_fix", "confidence": 0.94}
            else:
                answers[k] = {"type": "choice", "choice": "normal_paren_keep", "confidence": 0.95}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 200, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    with sdb.SessionLocal() as db:
        step_res = dm._step_ruby_paren_audit(db, auto_apply=False)
        assert step_res["items"] == 3
        assert step_res["hits"] == 2

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # Normal parentheses kept clean(applied=1); legacy ruby & misattached angle queued(applied=0)
    pending = client.get("/api/decisions/evaluations", params={"module_key": "ruby_paren_audit", "applied": 0}).json()["items"]
    assert len(pending) == 2

    # Apply both pending items and verify DB normalization + reset endpoint restores original DB & deletes evals
    for ev in pending:
        assert client.post(f"/api/decisions/evaluations/{ev['id']}/apply", json={}).json()["success"] is True

    with sdb.SessionLocal() as db:
        assert db.get(Translation, id_ruby).translated == "이것은 ｜빙탄환《아이스 불릿》이다."
        assert db.get(Translation, id_angle).translated == "성녀의 《비밀》을 안다."
        assert db.get(Translation, id_norm).translated == "그녀(소꿉친구)가 웃었다."

    reset_res = client.post("/api/decisions/modules/ruby_paren_audit/reset?undo_applied=true")
    assert reset_res.status_code == 200
    r_data = reset_res.json()
    assert r_data["success"] is True
    assert r_data["deleted_count"] == 3
    assert r_data["undone_count"] >= 2

    with sdb.SessionLocal() as db:
        assert db.get(Translation, id_ruby).translated == "이것은 빙탄환(아이스 불릿)이다."
        assert db.get(Translation, id_angle).translated == "성녀의《비밀》을 안다."
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.module_key == "ruby_paren_audit").count() == 0

    from server.services.decision_web_inspector import suggest_ruby_paren_rewrite

    assert suggest_ruby_paren_rewrite("【과잉 회복】(엑세시브 힐)", "legacy_paren_to_ruby") == "｜【과잉 회복】《엑세시브 힐》"
    assert suggest_ruby_paren_rewrite("[과잉 회복](엑세시브 힐)", "legacy_paren_to_ruby") == "｜[과잉 회복]《엑세시브 힐》"
    assert suggest_ruby_paren_rewrite("【과잉 회복(엑세시브 힐)】", "legacy_paren_to_ruby") == "【｜과잉 회복《엑세시브 힐》】"
    assert suggest_ruby_paren_rewrite("과잉 회복·용각(엑세시브 드래곤혼)", "legacy_paren_to_ruby") == "｜과잉 회복·용각《엑세시브 드래곤혼》"
    assert suggest_ruby_paren_rewrite("새로 익힌 과잉 회복(엑세시브 힐)으로", "legacy_paren_to_ruby") == "새로 익힌 ｜과잉 회복《엑세시브 힐》으로"
    assert suggest_ruby_paren_rewrite("그녀의 【과잉 회복】(엑세시브 힐)", "legacy_paren_to_ruby") == "그녀의 ｜【과잉 회복】《엑세시브 힐》"
    assert suggest_ruby_paren_rewrite("[부여]《인챈트》", "ruby_add_pipe") == "｜[부여]《인챈트》"
    assert suggest_ruby_paren_rewrite("【유감】(1)", "legacy_paren_to_ruby") == "【유감】(1)"

    assert (
        dm._suggest_ruby_paren_rewrite("이것은 일루화의 꿀(녹턴 넥타)이다.", "legacy_paren_to_ruby")
        == "이것은 ｜일루화의 꿀《녹턴 넥타》이다."
    )


def test_realtime_precheck_and_postcheck_and_collector_ruby(monkeypatch, tmp_path):
    from server.services import collector_service as cs
    from server.services import translator_realtime_decisions as trd

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )
    monkeypatch.setattr("server.services.illustration_service.settings.data_dir", str(tmp_path))

    # 0) Collector service separates <ruby> into ｜base《rt》 and preserves emphasis dots cleanly
    br_paras = cs._split_br_html_to_paragraphs(
        "<ruby>魔術<rp>(</rp><rt>まじゅつ</rt><rp>)</rp></ruby>と普通(説明)<br>"
        "<em class=\"emphasisDots\"><span>姫</span><span>川</span></em>と"
        "<ruby>アレクサ王国<rt>・・・・・</rt></ruby>"
    )
    assert br_paras[0]["text"] == "｜魔術《まじゅつ》と普通(説明)"
    assert br_paras[1]["text"] == "姫(・)川(・)とア(・)レ(・)ク(・)サ(・)王(・)国(・)"

    # 1) Precheck: B-8 non-story skip
    def fake_post_skip(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == "is_non_story_episode":
                answers[k] = {"type": "noul", "noul": 0.94, "confidence": 0.95}
            else:
                answers[k] = {"type": "choice", "choice": "NONE", "confidence": 0.9}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 140, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_skip),
    )

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    skip_res = client.post(
        "/api/decisions/realtime/precheck",
        json={
            "url": "https://ncode.syosetu.com/n9999zz/50/",
            "novel_title": "테스트작품",
            "episode_title": "【お知らせ】書籍化＆休載のお知らせ",
            "paragraphs": [
                {"pid": "L1", "text": "いつも応援ありがとうございます。来週は休載します。"},
                {"pid": "L2", "text": "単行本1巻が発売中です！ https://example.com/book"},
            ],
            "enable_skip_non_story": True,
        },
    )
    assert skip_res.status_code == 200
    assert skip_res.json()["skip_episode"] is True

    # 2) Precheck: #1 separator detect + B-9 inline noise exclude
    def fake_post_sep_noise(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == "is_non_story_episode":
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.95}
            elif k == "afterword_sep":
                answers[k] = {"type": "choice", "choice": "B_L5", "confidence": 0.93}
            elif k == "preface_sep":
                answers[k] = {"type": "choice", "choice": "NONE", "confidence": 0.9}
            elif k.startswith("noise_"):
                answers[k] = {"type": "noul", "noul": 0.91, "confidence": 0.92}
            else:
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.9}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 180, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_sep_noise),
    )
    pre_res = client.post(
        "/api/decisions/realtime/precheck",
        json={
            "url": "https://ncode.syosetu.com/n9999zz/51/",
            "novel_title": "실시간테스트소설",
            "episode_title": "第51話 本編",
            "paragraphs": [
                {"pid": "L1", "text": "「今日も冒険に出発だ！」"},
                {"pid": "L2", "text": "主人公たちは森へ入った。"},
                {"pid": "L3", "text": "【PR】新作コミック発売中 https://example.com/pr"},
                {"pid": "L4", "text": "強敵を倒した。"},
                {"pid": "L5", "text": "◆◇◆◇"},
                {"pid": "L6", "text": "読んでいただきありがとうございました！"},
            ],
            "has_saved_separators": False,
        },
    ).json()
    assert pre_res["skip_episode"] is False
    assert "◆◇◆◇" in pre_res["detected_separators"]
    assert "L6" in pre_res["afterword_pids"]
    assert "L3" in pre_res["excluded_pids"]

    # 3) Postcheck sync (#4 semantic_audit + ruby_paren_audit + A-5 web_illustration_scan & web_ruby_audit)
    ep_url = "https://ncode.syosetu.com/n9999zz/52/"
    dom_html = """
    <div class="p-novel__body"><div class="p-novel__text">
      <p id="L1">普通の冒険だ。</p>
      <p id="L2"><ruby>魔法<rt>まほう</rt></ruby>を放った。</p>
      <p id="L3"><img src="https://img.example.com/boss.png" alt="보스삽화" /></p>
    </div></div>
    """
    with sdb.SessionLocal() as db:
        db.add_all([
            Translation(
                url=ep_url,
                pid="L1",
                original="普通の冒険だ。",
                translated="평범한 모험이다.",
                timestamp=now,
                updated_at=now,
                folderName="실시간테스트소설",
                title="52화",
            ),
            Translation(
                url=ep_url,
                pid="L2",
                original="魔法(まほう)を放った。",
                translated="마법(마호우)을 쏘았다.",
                timestamp=now,
                updated_at=now,
                folderName="실시간테스트소설",
                title="52화",
            ),
        ])
        db.commit()

    img_bytes_io = io.BytesIO()
    Image.new("RGB", (32, 32), color=(80, 140, 220)).save(img_bytes_io, format="PNG")
    raw_png = img_bytes_io.getvalue()
    monkeypatch.setattr(
        "server.services.decision_web_inspector.requests",
        SimpleNamespace(
            get=lambda *a, **kw: SimpleNamespace(status_code=200, content=raw_png, raise_for_status=lambda: None)
        ),
    )

    def fake_post_check(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "choice":
                if k.startswith("cat_"):
                    answers[k] = {"type": "choice", "choice": "double_meaning", "confidence": 0.92}
                elif k.startswith("rp_"):
                    answers[k] = {"type": "choice", "choice": "legacy_paren_to_ruby", "confidence": 0.93}
                else:
                    answers[k] = {"type": "choice", "choice": "L2", "confidence": 0.93}
            elif k.startswith("is_illu_"):
                answers[k] = {"type": "noul", "noul": 0.95, "confidence": 0.95}
            elif k.startswith("fix_"):
                answers[k] = {"type": "noul", "noul": 0.91, "confidence": 0.92}
            else:
                answers[k] = {"type": "noul", "noul": 0.1, "confidence": 0.9}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 160, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_check),
    )

    post_summary = trd.run_realtime_postcheck_sync(
        url=ep_url,
        folder_name="실시간테스트소설",
        episode_title="52화",
        dom_body_html=dom_html,
        has_ruby_or_images=True,
    )
    assert post_summary["semantic_calls"] >= 1
    assert post_summary["ruby_paren_calls"] >= 1
    assert post_summary["web_calls"] >= 1
    assert post_summary["auto_applied_illus"] == 1
    assert post_summary["auto_applied_rubies"] == 1

    with sdb.SessionLocal() as db:
        assert db.query(NovelIllustration).filter(NovelIllustration.chapter_url == ep_url).count() == 1
        l2 = db.query(Translation).filter(Translation.url == ep_url, Translation.pid == "L2").first()
        assert "｜魔法《まほう》" in l2.original


def test_web_inspector_and_sweep_one_time_safety_split_and_defer_to_next(monkeypatch):
    from server.services import decision_web_inspector as dwi

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )

    page_blocked_both = "https://novel18.syosetu.com/n9000cc/2/"
    page_clean = "https://novel18.syosetu.com/n9000cc/1/"

    html_by_url = {
        page_blocked_both: """
        <div class="p-novel__text js-novel-text">
          <p id="L1"><ruby>禁忌<rt>きんき</rt></ruby>の一撃 SENSITIVE_TRIGGER_TEXT。</p>
          <p id="L2"><ruby>普通<rt>ふつう</rt></ruby>の動作だ。</p>
          <p id="L3"><ruby>背徳<rt>はいとく</rt></ruby>の儀式 SENSITIVE_TRIGGER_TEXT。</p>
          <p id="L4"><ruby>魔法<rt>まほう</rt></ruby>を使った。</p>
          <p id="L5"><img src="https://img.example.com/illu_bad1.png" alt="SENSITIVE_TRIGGER_TEXT_1" /></p>
          <p id="L6"><ruby>安全<rt>あんぜん</rt></ruby>な間合い。</p>
          <p id="L7"><img src="https://img.example.com/illu_bad2.png" alt="SENSITIVE_TRIGGER_TEXT_2" /></p>
        </div>""",
        page_clean: """
        <div class="p-novel__text js-novel-text">
          <p id="L1"><ruby>希望<rt>きぼう</rt></ruby>の光が差した。</p>
          <p id="L2"><ruby>剣<rt>つるぎ</rt></ruby>を抜いた。</p>
          <p id="L3"><img src="https://img.example.com/illu_ok.png" alt="정상삽화" /></p>
        </div>""",
    }

    monkeypatch.setattr(
        dwi,
        "fetch_episode_html_for_inspection",
        lambda target_url, html_override=None: {
            "reachable": True,
            "http_status": 200,
            "platform": "syosetu",
            "html": html_override or html_by_url[target_url],
            "ajax_body_html": None,
            "error": None,
        },
    )

    def fake_post(url, json=None, headers=None, timeout=60):
        inp = str((json or {}).get("input") or "")
        if "SENSITIVE_TRIGGER_TEXT" in inp:
            return _FakeResp(
                400,
                {
                    "error": {
                        "message": "Input blocked: The prompt could not be submitted.",
                        "code": "prohibited_content",
                    }
                },
            )
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "choice":
                answers[k] = {"type": "choice", "choice": "double_meaning", "confidence": 0.92}
            else:
                answers[k] = {"type": "noul", "noul": 0.91, "confidence": 0.93}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 180, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    # 1) Partial block on direct inspection: only right/blocked half skipped, clean half saved
    partial_url = "https://novel18.syosetu.com/n9000cc/3/"
    partial_html = """
    <div class="p-novel__text js-novel-text">
      <p id="L1"><ruby>剣<rt>つるぎ</rt></ruby>を構える。</p>
      <p id="L2"><ruby>盾<rt>たて</rt></ruby>で防ぐ。</p>
      <p id="L3"><ruby>危険<rt>きけん</rt></ruby>な場面 SENSITIVE_TRIGGER_TEXT。</p>
      <p id="L4"><ruby>突破<rt>とっぱ</rt></ruby>する。</p>
    </div>"""
    with sdb.SessionLocal() as db:
        rep_part = dwi.inspect_original_episode_web(
            db,
            url=partial_url,
            folder_name="일반성인소설",
            html_override=partial_html,
            run_decision_api=True,
            auto_save_eval=True,
            target_modules={"web_ruby_audit"},
        )
        # full (400) + left clean (200) + right toxic (400) = 3 calls
        assert rep_part["decisions_api_used"] == 3
        assert rep_part["partial_blocked_modules"] == ["web_ruby_audit"]
        assert rep_part["deferred_modules"] == []
        assert len(rep_part["created_evaluations"]) == 2
        saved_pids = {
            json.loads(ev.payload_json).get("pid")
            for ev in db.query(DecisionEvaluation).filter(DecisionEvaluation.target_url == partial_url).all()
        }
        assert saved_pids == {"L1", "L2"}

    # 2) Both halves fail on newest page -> defer without web_clean & advance to next page for web_ruby_audit and web_illustration_scan
    _clear_decision_tables()
    with sdb.SessionLocal() as db:
        # Insert clean (older id) first, then blocked_both (newer id) so order_by desc picks blocked_both first
        db.add_all([
            Translation(
                url=page_clean,
                pid="L1",
                original="希望の光が差した。",
                translated="희망의 빛이 비췄다.",
                timestamp=now,
                updated_at=now,
                folderName="일반성인소설",
                title="1화",
            ),
            Translation(
                url=page_blocked_both,
                pid="L1",
                original="禁忌の一撃。",
                translated="금기의 일격.",
                timestamp=now,
                updated_at=now,
                folderName="일반성인소설",
                title="2화",
            ),
        ])
        db.commit()

    sweep_ruby = dm.run_decisions_sweep_bg(
        module_key="web_ruby_audit",
        max_calls=15,
        reserve_rpd=0,
        auto_apply=False,
    )
    # 3 calls for page_blocked_both (full + left + right, NO further split) + 1 call for page_clean = 4 calls
    assert sweep_ruby["calls_made"] == 4
    assert sweep_ruby["total_deferred"] == 1
    assert sweep_ruby["stop_reason"] == "all_queues_empty"

    with sdb.SessionLocal() as db:
        # Blocked page must NOT have any web_clean or DecisionEvaluation row (stays in pending queue)
        assert (
            db.query(DecisionEvaluation)
            .filter(
                DecisionEvaluation.module_key == "web_ruby_audit",
                DecisionEvaluation.target_url == page_blocked_both,
            )
            .count()
            == 0
        )
        # Clean next page WAS inspected and saved
        assert (
            db.query(DecisionEvaluation)
            .filter(
                DecisionEvaluation.module_key == "web_ruby_audit",
                DecisionEvaluation.target_url == page_clean,
            )
            .count()
            == 2
        )

    # 3) web_illustration_scan sweep: both halves blocked on page_blocked_both -> defer & move to page_clean
    sweep_illu = dm.run_decisions_sweep_bg(
        module_key="web_illustration_scan",
        max_calls=15,
        reserve_rpd=0,
        auto_apply=False,
    )
    assert sweep_illu["calls_made"] == 4
    assert sweep_illu["total_deferred"] == 1
    assert sweep_illu["stop_reason"] == "all_queues_empty"

    with sdb.SessionLocal() as db:
        assert (
            db.query(DecisionEvaluation)
            .filter(
                DecisionEvaluation.module_key == "web_illustration_scan",
                DecisionEvaluation.target_url == page_blocked_both,
            )
            .count()
            == 0
        )
        illu_clean_ev = (
            db.query(DecisionEvaluation)
            .filter(
                DecisionEvaluation.module_key == "web_illustration_scan",
                DecisionEvaluation.target_url == page_clean,
            )
            .first()
        )
        assert illu_clean_ev is not None
        assert illu_clean_ev.verdict == "story_illustration"


def test_separator_detect_apply_retroactively_excludes_and_undo_restores():
    from server.models import ExcludedSentence, TranslationTrash

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    book = "소급구분선테스트소설"
    ep1 = "https://ncode.syosetu.com/n8888zz/1/"
    ep2 = "https://ncode.syosetu.com/n8888zz/2/"

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.folderName == book).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == book).delete(synchronize_session=False)
        db.query(ExcludedSentence).filter(ExcludedSentence.url.in_([ep1, ep2])).delete(synchronize_session=False)

        # ep1: top preface (L1, L2) + body (L3..L8) + bottom divider & afterword (L9, L10) — tests numeric L10 ordering too
        ep1_data = [
            ("L1", "作家の挨拶です", "작가 인사말입니다"),
            ("L2", "▲▼▲▼", "▲▼▲▼"),
            ("L3", "物語の始まり。", "이야기의 시작."),
            ("L4", "旅に出た。", "여행을 떠났다."),
            ("L5", "森を進む。", "숲을 나아간다."),
            ("L6", "敵が現れた。", "적이 나타났다."),
            ("L7", "勝負がついた。", "승부가 났다."),
            ("L8", "次へ続く。", "다음으로 계속."),
            ("L9", "▽△▽△", "▽△▽△"),
            ("L10", "また次回お会いしましょう！", "다음 화에 또 뵙겠습니다!"),
        ]
        # ep2: bottom divider only at L7 + afterword at L8
        ep2_data = [
            ("L1", "第二話本文1", "2화 본문 1"),
            ("L2", "第二話本文2", "2화 본문 2"),
            ("L3", "第二話本文3", "2화 본문 3"),
            ("L4", "第二話本文4", "2화 본문 4"),
            ("L5", "第二話本文5", "2화 본문 5"),
            ("L6", "第二話本文6", "2화 본문 6"),
            ("L7", "▽△▽△", "▽△▽△"),
            ("L8", "感想お待ちしてます", "감상 기다립니다"),
        ]
        for u, rows in ((ep1, ep1_data), (ep2, ep2_data)):
            for pid, orig, trans in rows:
                db.add(
                    Translation(
                        url=u,
                        pid=pid,
                        original=orig,
                        translated=trans,
                        timestamp=now,
                        updated_at=now,
                        folderName=book,
                        title="테스트화",
                    )
                )

        ev = DecisionEvaluation(
            module_key="separator_detect",
            entity_key=f"book:{book}",
            folder_name=book,
            target_url=ep1,
            verdict="detected",
            confidence=0.95,
            applied=0,
            payload_json=json.dumps({"detected_separators": ["▲▼▲▼", "▽△▽△"]}, ensure_ascii=False),
            created_at=now,
            updated_at=now,
        )
        db.add(ev)
        db.commit()
        ev_id = ev.id

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    apply_res = client.post(f"/api/decisions/evaluations/{ev_id}/apply").json()
    assert apply_res["success"] is True
    assert apply_res["item"]["payload"]["retro_episodes_affected"] == 2
    assert apply_res["item"]["payload"]["retro_excluded_count"] == 6  # ep1: L1,L2,L9,L10 + ep2: L7,L8

    with sdb.SessionLocal() as db:
        assert {r.pid for r in db.query(Translation).filter(Translation.url == ep1).all()} == {
            "L3", "L4", "L5", "L6", "L7", "L8",
        }
        assert {r.pid for r in db.query(Translation).filter(Translation.url == ep2).all()} == {
            "L1", "L2", "L3", "L4", "L5", "L6",
        }
        assert db.query(ExcludedSentence).filter(ExcludedSentence.url.in_([ep1, ep2])).count() == 6

    # Undo restores NovelSeparatorSetting AND all 6 Translation rows + cleans ExcludedSentence
    undo_res = client.post(f"/api/decisions/evaluations/{ev_id}/undo").json()
    assert undo_res["success"] is True
    with sdb.SessionLocal() as db:
        assert db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == book).first() is None
        assert db.query(Translation).filter(Translation.url == ep1).count() == 10
        assert db.query(Translation).filter(Translation.url == ep2).count() == 8
        assert db.query(ExcludedSentence).filter(ExcludedSentence.url.in_([ep1, ep2])).count() == 0
        db.query(Translation).filter(Translation.folderName == book).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == book).delete(synchronize_session=False)
        db.commit()


def test_separator_detect_resolves_matched_episode_target_url(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    book = "소급구분선매칭화소설"
    ep_prev = "https://ncode.syosetu.com/n7777aa/1/"
    ep_next = "https://ncode.syosetu.com/n7777aa/2/"

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.folderName == book).delete(synchronize_session=False)
        # Insert ep_prev first (older id -> ep_urls[1]), containing custom preface divider in top_slice
        prev_lines = [
            ("L1", "前書きの挨拶です。", "머리말 인사입니다."),
            ("L2", "◈◈◈구분선◈◈◈", "◈◈◈구분선◈◈◈"),
            ("L3", "一話の本文その1。", "1화 본문 1."),
            ("L4", "一話の本文その2。", "1화 본문 2."),
            ("L5", "一話の本文その3。", "1화 본문 3."),
            ("L6", "一話の本文その4。", "1화 본문 4."),
        ]
        for pid, orig, trans in prev_lines:
            db.add(Translation(url=ep_prev, pid=pid, original=orig, translated=trans, timestamp=now, updated_at=now, folderName=book, title="1화"))
        # Insert ep_next second (newer max(id) -> ep_urls[0]), body only
        next_lines = [
            ("L1", "二話の始まり。", "2화의 시작."),
            ("L2", "会話が続く。", "대화가 이어진다."),
            ("L3", "本編の展開。", "본편 전개."),
            ("L4", "物語は進む。", "이야기는 진행된다."),
        ]
        for pid, orig, trans in next_lines:
            db.add(Translation(url=ep_next, pid=pid, original=orig, translated=trans, timestamp=now, updated_at=now, folderName=book, title="2화"))
        db.commit()

    def fake_sep_call(context_text, questions, **kwargs):
        preface_criteria = (questions.get("preface_sep") or {}).get("criteria") or {}
        # Find the key corresponding to "◈◈◈구분선◈◈◈" (T2_2 since ep_prev is ep_idx=2)
        chosen_key = next((k for k, v in preface_criteria.items() if "◈◈◈구분선◈◈◈" in v), "NONE")
        return {
            "answers": {
                "has_preface": {"type": "noul", "noul": 0.94, "confidence": 0.94},
                "has_afterword": {"type": "noul", "noul": 0.10, "confidence": 0.90},
                "preface_sep": {"type": "choice", "choice": chosen_key, "confidence": 0.96},
                "afterword_sep": {"type": "choice", "choice": "NONE", "confidence": 0.90},
            }
        }

    monkeypatch.setattr(dm, "_get_normal_books", lambda _db: [book])
    monkeypatch.setattr(dm, "call_decisions_api", fake_sep_call)

    with sdb.SessionLocal() as db:
        res = dm._step_separator_detect(db, auto_apply=False)
        assert res["hits"] >= 1
        ev = (
            db.query(DecisionEvaluation)
            .filter(DecisionEvaluation.module_key == "separator_detect", DecisionEvaluation.folder_name == book)
            .first()
        )
        assert ev is not None
        assert ev.target_url == ep_prev
        payload = json.loads(ev.payload_json or "{}")
        assert payload.get("preface_url") == ep_prev
        assert payload.get("sample_urls") == [ep_next, ep_prev]
        assert any(
            m.get("role") == "preface" and m.get("ep_url") == ep_prev and m.get("separator") == "◈◈◈구분선◈◈◈"
            for m in (payload.get("matched_samples") or [])
        )
        db.query(Translation).filter(Translation.folderName == book).delete(synchronize_session=False)
        db.commit()


def test_decisions_status_endpoint_and_cache_preservation(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    with sdb.SessionLocal() as db:
        ev = DecisionEvaluation(
            module_key="book_tagging",
            entity_key="book:테스트작품",
            folder_name="테스트작품",
            target_url="",
            verdict="tags_ready",
            confidence=0.95,
            applied=0,
            payload_json=json.dumps({"recommended_tags": ["판타지"]}, ensure_ascii=False),
            created_at=now,
            updated_at=now,
        )
        db.add(ev)
        db.commit()
        ev_id = ev.id

    # Warm up heavy caches artificially to verify apply/undo don't wipe 1.6M-row full scans
    dm._RUBY_PAREN_CACHE["ts"] = time.monotonic()
    dm._RUBY_PAREN_CACHE["count"] = 321
    dm._NORMAL_EP_CACHE["ts"] = time.monotonic()
    dm._NORMAL_EP_CACHE["count"] = 5000

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    status_res = client.get("/api/decisions/status").json()
    assert "quota" in status_res
    assert "remaining_rpd" in status_res["quota"]
    assert "evaluation_summary" in status_res
    assert status_res["evaluation_summary"].get("book_tagging", {}).get("pending") == 1

    client.post(f"/api/decisions/evaluations/{ev_id}/apply")
    assert dm._RUBY_PAREN_CACHE["ts"] > 0.0
    assert dm._NORMAL_EP_CACHE["ts"] > 0.0

    client.post(f"/api/decisions/evaluations/{ev_id}/undo")
    assert dm._RUBY_PAREN_CACHE["ts"] > 0.0
    assert dm._NORMAL_EP_CACHE["ts"] > 0.0

    # Verify reset invalidates heavy scan caches cleanly
    dm.reset_module_evaluations(sdb.SessionLocal(), "book_tagging", undo_applied=False)
    assert dm._RUBY_PAREN_CACHE["ts"] == 0.0
    assert dm._NORMAL_EP_CACHE["ts"] == 0.0

    # Verify auto_sweep + max_calls=0 is accepted cleanly and sets enriched active_task metadata
    with decisions_router._TASK_LOCK:
        decisions_router._LAST_DECISION_TASK_ID = None
        decisions_router._LAST_DECISION_MODULE_KEY = None

    monkeypatch.setattr(decisions_router.task_manager, "enqueue", lambda *a, **kw: "mock-task-77")
    monkeypatch.setattr(
        decisions_router.task_manager,
        "get_status",
        lambda tid: {
            "task_id": tid,
            "state": "PROGRESS",
            "status": "처리 중...",
            "meta": {"percentage": 35, "current": 7, "total": 20, "status": "7/20 진행 중"},
        },
    )
    run_res = client.post(
        "/api/decisions/run",
        json={"module_key": "auto_sweep", "max_calls": 0, "reserve_rpd": 30, "auto_apply": False},
    )
    assert run_res.status_code == 200
    assert run_res.json()["task_id"] == "mock-task-77"
    st_after = client.get("/api/decisions/status").json()
    at = st_after["active_task"]
    assert at["running"] is True
    assert at["module_key"] == "auto_sweep"
    assert at["percentage"] == 35
    assert at["current"] == 7
    assert at["total"] == 20


def test_hdtrans_draft_generation_in_triage_and_endpoints(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    hd_calls = []

    def fake_hdtrans_translate(paragraphs):
        hd_calls.append(list(paragraphs))
        return [f"[HD초안]{p}" for p in paragraphs]

    monkeypatch.setattr(dm, "is_hdtrans_available", lambda: True)
    monkeypatch.setattr(dm, "hdtrans_translate_paragraphs", fake_hdtrans_translate)

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {
            k: {"type": "choice", "choice": "needs_human", "confidence": 0.88, "probabilities": {"needs_human": 0.88}}
            for k in qs
        }
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 180, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post),
    )

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://kakuyomu.jp/works/hd/episodes/1",
            pid="L1",
            original="これはテスト文です。",
            translated="기존 오역1",
            timestamp=now,
            updated_at=now,
            folderName="하드트랜스소설",
            title="1화",
        )
        t2 = Translation(
            url="https://kakuyomu.jp/works/hd/episodes/1",
            pid="L2",
            original="明日は晴れるかな。",
            translated="기존 오역2",
            timestamp=now,
            updated_at=now,
            folderName="하드트랜스소설",
            title="1화",
        )
        db.add_all([t1, t2])
        db.flush()

        # q1: distinct ai_translated_text, q2: identical old & ai (e.g., Decision-Audit queued item)
        q1 = AiReviewQueue(
            translation_id=t1.id,
            original_text=t1.original,
            old_translated_text="기존 오역1",
            ai_translated_text="AI 개선 번역1",
            status="pending_review",
            model_used="Antigravity-AI",
            created_at=now,
            updated_at=now,
        )
        q2 = AiReviewQueue(
            translation_id=t2.id,
            original_text=t2.original,
            old_translated_text="기존 오역2",
            ai_translated_text="기존 오역2",
            status="pending_review",
            model_used="Decision-Audit",
            created_at=now,
            updated_at=now,
        )
        db.add_all([q1, q2])
        db.commit()

        res = dm.STEP_RUNNERS["ai_review_triage"](db, auto_apply=False)
        assert res["calls"] == 1
        assert len(hd_calls) == 1

        evs = (
            db.query(DecisionEvaluation)
            .filter(DecisionEvaluation.module_key == "ai_review_triage")
            .order_by(DecisionEvaluation.id.asc())
            .all()
        )
        assert len(evs) == 2
        p1 = json.loads(evs[0].payload_json)
        p2 = json.loads(evs[1].payload_json)
        assert p1["hdtrans_draft"] == "[HD초안]これはテスト文です。"
        assert p1["ai_translated_text"] == "AI 개선 번역1"
        assert p2["hdtrans_draft"] == "[HD초안]明日は晴れるかな。"
        # When ai_translated_text matched old_translated_text, hdTrans draft becomes the review draft
        assert p2["ai_translated_text"] == "[HD초안]明日は晴れるかな。"

        # Add legacy evaluation without hdtrans_draft to test batch & single endpoints
        legacy_ev = DecisionEvaluation(
            module_key="ai_review_triage",
            entity_key="queue:999999",
            folder_name="하드트랜스소설",
            target_url=t1.url,
            verdict="needs_human",
            confidence=0.65,
            applied=0,
            payload_json=json.dumps({
                "queue_id": 999999,
                "original_text": "こんにちは世界",
                "old_translated_text": "곤니치와",
                "ai_translated_text": "안녕 세상",
            }, ensure_ascii=False),
            created_at=now,
            updated_at=now,
        )
        db.add(legacy_ev)
        db.commit()
        legacy_id = legacy_ev.id
        ev1_id = evs[0].id

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # Batch endpoint: ev1_id already cached, legacy_id newly generated
    batch_res = client.post(
        "/api/decisions/evaluations/hdtrans_drafts",
        json={"eval_ids": [ev1_id, legacy_id], "force": False},
    )
    assert batch_res.status_code == 200
    bd = batch_res.json()
    assert bd["available"] is True
    assert bd["generated_count"] == 1
    assert bd["drafts"][str(ev1_id)] == "[HD초안]これはテスト文です。"
    assert bd["drafts"][str(legacy_id)] == "[HD초안]こんにちは世界"

    # Single endpoint with force=True regenerates
    single_res = client.post(f"/api/decisions/evaluations/{legacy_id}/hdtrans_draft?force=true")
    assert single_res.status_code == 200
    assert single_res.json()["hdtrans_draft"] == "[HD초안]こんにちは世界"
    assert single_res.json()["generated"] is True


def test_web_page_audit_stepper_ui_edit_apply_undo_and_large_textarea():
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())

    with sdb.SessionLocal() as db:
        t1 = Translation(
            url="https://ncode.syosetu.com/n5555wp/1/",
            pid="L5",
            original="古い本文。",
            translated="옛날 본문.",
            timestamp=now,
            updated_at=now,
            folderName="웹페이지편집소설",
            title="1화",
        )
        db.add(t1)
        db.flush()
        t1_id = t1.id

        ev = DecisionEvaluation(
            module_key="web_page_audit",
            entity_key=f"webp:{t1.url}",
            folder_name="웹페이지편집소설",
            target_url=t1.url,
            verdict="web_findings_detected",
            confidence=0.92,
            applied=0,
            payload_json=json.dumps({
                "episode_title": "1화",
                "platform": "syosetu",
                "emphasis_pids": [],
                "revision_diff": {
                    "changed_count": 1,
                    "modified": [{
                        "pid": "L5",
                        "translation_id": t1_id,
                        "web_text": "改稿された新しい本文。",
                        "db_original": "古い本文。",
                        "db_translated": "옛날 본문.",
                    }],
                    "added_on_web": [],
                    "removed_from_web": [],
                },
                "dom_sections": {"has_native_preface": False, "preface_pids": [], "has_native_afterword": False, "afterword_pids": []},
            }, ensure_ascii=False),
            created_at=now,
            updated_at=now,
        )
        db.add(ev)
        db.commit()
        ev_id = ev.id

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # Verify HTML includes web_page_audit 1-paragraph stepper, hdTrans draft UI, web traversal UI, and larger textarea
    html = client.get("/decisions").text
    assert "webPageSegIdxMap" in html
    assert "toggleWebPageShowAll" in html
    assert "prefetchHdtransDraftsForTriage" in html
    assert "renderWebTraversalPanel" in html
    assert "min-height: 156px" in html

    # Apply edits (both translated + sync_web_originals) & verify DB update + 100% Undo
    apply_res = client.post(
        f"/api/decisions/evaluations/{ev_id}/apply",
        json={
            "override": {
                "edited_paragraphs": {str(t1_id): "개정된 새로운 본문."},
                "sync_web_originals": {str(t1_id): "改稿された新しい本文。"},
            }
        },
    ).json()
    assert apply_res["success"] is True

    with sdb.SessionLocal() as db:
        tr = db.query(Translation).filter(Translation.id == t1_id).first()
        assert tr.original == "改稿された新しい本文。"
        assert tr.translated == "개정된 새로운 본문."

    undo_res = client.post(f"/api/decisions/evaluations/{ev_id}/undo").json()
    assert undo_res["success"] is True

    with sdb.SessionLocal() as db:
        tr = db.query(Translation).filter(Translation.id == t1_id).first()
        assert tr.original == "古い本文。"
        assert tr.translated == "옛날 본문."


def test_web_traversal_alphabetical_censored_exception_last_book_and_new_queue(monkeypatch):
    from server.services import decision_web_inspector as dwi

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr(dwi, "_WEB_TRAVERSAL_SLEEP_SEC", 0.0)

    default_last = dwi.DEFAULT_LAST_WEB_BOOK
    initial_books = [
        ("가_일반작품", "https://ncode.syosetu.com/n0001aa/1/", False),
        ("나_검열작품", "https://novel18.syosetu.com/n0002bb/1/", True),
        (default_last, "https://ncode.syosetu.com/n0003cc/1/", False),
        ("의외걸레", "https://ncode.syosetu.com/n0004dd/1/", False),
        ("자_일반작품", "https://ncode.syosetu.com/n0005ee/1/", False),
    ]
    with sdb.SessionLocal() as db:
        for fname, u, is_cens in initial_books:
            db.add(Translation(
                url=u,
                pid="L1",
                original="テスト本文。",
                translated="테스트 본문.",
                timestamp=now,
                updated_at=now,
                folderName=fname,
                title="1화",
            ))
            if is_cens:
                db.add(ManualTranslationNovel(folderName=fname, source_url=u, created_at=now))
        db.commit()

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # 1) Core ranked modules MUST STILL exclude censored library ("나_검열작품")
    with sdb.SessionLocal() as db:
        ranked = dm.get_ranked_modules_status(db)
        sep_mod = next(m for m in ranked if m["module_key"] == "separator_detect")
        assert sep_mod["pending_count"] == 4  # 5 total - 1 censored = 4!

    # 2) Web traversal EXCEPTIONAL inclusion of censored library + default last_book cursor
    wt_res = client.get("/api/decisions/web_traversal").json()
    assert wt_res["total_books"] == 5
    assert wt_res["normal_book_count"] == 4
    assert wt_res["censored_book_count"] == 1
    assert wt_res["last_book"] == default_last
    assert wt_res["next_book"] == "의외걸레"
    assert [b["folder_name"] for b in wt_res["all_books"]] == sorted(b[0] for b in initial_books)
    # Censored book newly unlocked appears in newly_added_books initially
    assert [b["folder_name"] for b in wt_res["newly_added_books"]] == ["나_검열작품"]

    # 3) Add a brand-new book after initial snapshot -> immediately detected in newly_added_books
    with sdb.SessionLocal() as db:
        db.add(Translation(
            url="https://ncode.syosetu.com/n0006ff/1/",
            pid="L1",
            original="新作本文。",
            translated="신작 본문.",
            timestamp=now,
            updated_at=now,
            folderName="다_신규추가작품",
            title="1화",
        ))
        db.commit()

    wt2 = client.get("/api/decisions/web_traversal").json()
    assert wt2["total_books"] == 6
    assert [b["folder_name"] for b in wt2["newly_added_books"]] == ["나_검열작품", "다_신규추가작품"]

    # 4) Queue ONLY newly added books
    q_res = client.post("/api/decisions/web_traversal/queue_new", json={}).json()
    assert q_res["added_count"] == 2
    assert [b["folder_name"] for b in q_res["web_traversal"]["queued_books"]] == ["나_검열작품", "다_신규추가작품"]
    assert q_res["web_traversal"]["newly_added_count"] == 0

    # Mock webpage fetch & run queue_only traversal (API-free web_page_audit mode)
    visited_order = []

    def fake_fetch(ep_url, html_override=None, timeout=20):
        visited_order.append(ep_url)
        return {
            "reachable": True,
            "http_status": 200,
            "platform": "syosetu",
            "html": '<div class="p-novel__text"><p id="L1">テスト本文。</p></div>',
            "ajax_body_html": None,
            "error": None,
        }

    monkeypatch.setattr(dwi, "fetch_episode_html_for_inspection", fake_fetch)

    # 5) Run queue_only: visits censored book ("나_검열작품") and new book ("다_신규추가작품") in 가나다순
    #    AND preserves last_book cursor at default_last!
    run_q = dwi.run_web_books_traversal_bg(
        mode="queue_only",
        module_key="web_page_audit",
        book_count=0,
        episodes_per_book=0,
        run_decision_api=False,
    )
    assert run_q["books_completed"] == 2
    assert run_q["completed_books"] == ["나_검열작품", "다_신규추가작품"]
    assert run_q["last_book"] == default_last  # cursor preserved!
    assert visited_order == [
        "https://novel18.syosetu.com/n0002bb/1/",
        "https://ncode.syosetu.com/n0006ff/1/",
    ]

    # Queue should now be empty
    wt3 = client.get("/api/decisions/web_traversal").json()
    assert wt3["queued_count"] == 0
    assert wt3["last_book"] == default_last

    # 6) Run from_last (book_count=2): starts from next 가나다순 book after default_last -> ["의외걸레", "자_일반작품"]
    visited_order.clear()
    run_next = dwi.run_web_books_traversal_bg(
        mode="from_last",
        module_key="web_page_audit",
        book_count=2,
        episodes_per_book=0,
        run_decision_api=False,
    )
    assert run_next["books_completed"] == 2
    assert run_next["completed_books"] == ["의외걸레", "자_일반작품"]
    assert run_next["last_book"] == "자_일반작품"
    assert visited_order == [
        "https://ncode.syosetu.com/n0004dd/1/",
        "https://ncode.syosetu.com/n0005ee/1/",
    ]

    # 7) Manual set_last_book cursor update
    set_res = client.post("/api/decisions/web_traversal/set_last_book", json={"folder_name": "가_일반작품"}).json()
    assert set_res["success"] is True
    assert set_res["web_traversal"]["last_book"] == "가_일반작품"
    assert set_res["web_traversal"]["next_book"] == "나_검열작품"


def test_token_compression_chunking_and_rate_limiter_reconciliation(monkeypatch):
    from server.services import decision_web_inspector as dwi

    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    # 1) DecisionRateLimiter max_tpm=47500 & reconcile_tokens for 200 OK and HTTP 400
    default_limiter = DecisionRateLimiter()
    assert default_limiter.max_tpm == 47500

    custom_limiter = DecisionRateLimiter(max_rpm=100, max_tpm=50000)

    def fake_post_reconcile(url, json=None, headers=None, timeout=60):
        inp = str((json or {}).get("input") or "")
        if "BLOCK_400_TRIGGER" in inp:
            return _FakeResp(
                400,
                {"error": {"message": "Input blocked: policy prohibited_content", "code": "prohibited_content"}},
            )
        qs = (json or {}).get("questions") or {}
        answers = {k: {"type": "noul", "noul": 0.1, "confidence": 0.9} for k in qs}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 420, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_reconcile),
    )

    # First call: 200 OK reconciles estimated tokens down/exact to actual promptTokenCount=420
    big_text = "あ" * 2000
    call_decisions_api(
        big_text,
        {"q1": {"type": "noul", "instructions": "오역?"}},
        module_key="semantic_audit",
        rate_limiter=custom_limiter,
    )
    usage_after_ok = custom_limiter.current_window_usage()
    assert usage_after_ok["rpm"] == 1
    assert usage_after_ok["tpm"] == 420

    # Second call: HTTP 400 safety block reconciles reservation to capped small penalty (<= 500)
    try:
        call_decisions_api(
            "BLOCK_400_TRIGGER " + ("あ" * 2000),
            {"q1": {"type": "noul", "instructions": "오역?"}},
            module_key="semantic_audit",
            rate_limiter=custom_limiter,
        )
        assert False, "Expected DecisionApiError"
    except dm.DecisionApiError as exc:
        assert exc.is_safety_blocked is True

    usage_after_400 = custom_limiter.current_window_usage()
    assert usage_after_400["rpm"] == 2
    assert usage_after_400["tpm"] == 420 + 500

    # 2) semantic_audit 45-paragraph chunking (40 + 5): chunk 1 (0..39) blocked on both halves, chunk 2 (40..44) succeeds
    monkeypatch.setattr(
        "server.services.decision_client._DEFAULT_RATE_LIMITER",
        DecisionRateLimiter(max_rpm=1000, max_tpm=1000000),
    )
    ep_sem_url = "https://kakuyomu.jp/works/chunk_sem/episodes/1"
    with sdb.SessionLocal() as db:
        for i in range(45):
            # Poison indices 5 (in left half 0..19) and 25 (in right half 20..39) of chunk 1
            orig = f"SEM_BLOCK_TRIGGER_{i}" if i in (5, 25) else f"正常な本文段落_{i}"
            db.add(
                Translation(
                    url=ep_sem_url,
                    pid=f"L{i+1}",
                    original=orig,
                    translated=f"정상 본문 문단 {i}",
                    timestamp=now,
                    updated_at=now,
                    folderName="청크감사소설",
                    title="청크 1화",
                )
            )
        db.commit()

    def fake_post_sem_chunk(url, json=None, headers=None, timeout=60):
        inp = str((json or {}).get("input") or "")
        if "SEM_BLOCK_TRIGGER_" in inp:
            return _FakeResp(
                400,
                {"error": {"message": "Input blocked: policy prohibited_content", "code": "prohibited_content"}},
            )
        qs = (json or {}).get("questions") or {}
        answers = {k: {"type": "noul", "noul": 0.12, "confidence": 0.91} for k in qs}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 300, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_sem_chunk),
    )

    with sdb.SessionLocal() as db:
        sem_res = dm.audit_single_episode_semantic(
            db,
            ep_url=ep_sem_url,
            folder_name="청크감사소설",
            ep_title="청크 1화",
            auto_apply=False,
        )
        # chunk 1: 3 calls (full + left + right blocked), chunk 2: 1 call (5 items clean) => 4 calls
        assert sem_res["calls"] == 4
        assert sem_res["items"] == 5
        assert sem_res["deferred"] == 0
        ev_sem = (
            db.query(DecisionEvaluation)
            .filter(DecisionEvaluation.module_key == "semantic_audit", DecisionEvaluation.target_url == ep_sem_url)
            .first()
        )
        assert ev_sem is not None
        p_sem = json.loads(ev_sem.payload_json)
        assert p_sem["checked_count"] == 5
        assert p_sem["partial_safety_skipped"] is True

    # 3) web_ruby_audit 15-paragraph chunking (12 + 3): chunk 1 (0..11) blocked on both halves, chunk 2 (12..14) succeeds
    ep_ruby_url = "https://ncode.syosetu.com/n7777ck/1/"
    p_tags = []
    for i in range(15):
        if i in (2, 8):  # left (0..5) and right (6..11) of first 12-item chunk
            p_tags.append(f'<p id="L{i+1}">RUBY_BLOCK_TRIGGER <ruby>魔術<rt>まじゅつ</rt></ruby> {i}</p>')
        else:
            p_tags.append(f'<p id="L{i+1}"><ruby>剣<rt>けん</rt></ruby>の閃光 {i}</p>')
    ruby_html = f'<div class="p-novel__text js-novel-text">{"".join(p_tags)}</div>'

    def fake_post_ruby_chunk(url, json=None, headers=None, timeout=60):
        inp = str((json or {}).get("input") or "")
        if "RUBY_BLOCK_TRIGGER" in inp:
            return _FakeResp(
                400,
                {"error": {"message": "Input blocked: policy prohibited_content", "code": "prohibited_content"}},
            )
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            if spec.get("type") == "choice":
                answers[k] = {"type": "choice", "choice": "double_meaning", "confidence": 0.93}
            else:
                answers[k] = {"type": "noul", "noul": 0.88, "confidence": 0.92}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 250, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_ruby_chunk),
    )

    with sdb.SessionLocal() as db:
        rep_ruby = dwi.inspect_original_episode_web(
            db,
            url=ep_ruby_url,
            folder_name="웹루비청크소설",
            html_override=ruby_html,
            run_decision_api=True,
            auto_save_eval=True,
            target_modules={"web_ruby_audit"},
        )
        # chunk 1: 3 calls (12 blocked), chunk 2: 1 call (3 ok) => 4 calls
        assert rep_ruby["decisions_api_used"] == 4
        assert rep_ruby["deferred_modules"] == []
        assert "web_ruby_audit" in rep_ruby["partial_blocked_modules"]
        assert len(rep_ruby["created_evaluations"]) == 3
        saved_pids = {
            json.loads(ev.payload_json).get("pid")
            for ev in db.query(DecisionEvaluation)
            .filter(DecisionEvaluation.module_key == "web_ruby_audit", DecisionEvaluation.target_url == ep_ruby_url)
            .all()
        }
        assert saved_pids == {"L13", "L14", "L15"}


def test_realtime_precheck_dynamic_separator_verification(monkeypatch):
    """실시간 /api/decisions/realtime/precheck가 단일/텍스트 구분선을 공지/본문으로 유동 판별하고 B-9와 충돌하지 않는지 검증"""
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    app = FastAPI()
    app.include_router(decisions_router.router)
    client = TestClient(app)

    # 1) 단일 순수 기호 구분선(p55 ―――――――――――) 뒤가 본문(장면 전환, noul=0.03) -> keep, B-9 excluded_pids 미포함
    def fake_post_keep_bottom(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == "verify_bottom_sep":
                answers[k] = {"type": "noul", "noul": 0.03, "confidence": 0.96}
            else:
                answers[k] = {"type": "noul", "noul": 0.04, "confidence": 0.92}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 180, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_keep_bottom),
    )

    paras_scene = [{"pid": f"p{i+1}", "text": "―――――――――――" if i == 36 else f"「台詞 {i}」"} for i in range(80)]
    paras_scene[36]["pid"] = "p55"
    res1 = client.post(
        "/api/decisions/realtime/precheck",
        json={
            "url": "https://kakuyomu.jp/works/16817330665625262475/episodes/822139840258971142",
            "novel_title": "장면전환테스트소설",
            "episode_title": "第765話",
            "paragraphs": paras_scene,
            "has_saved_separators": True,
            "bottom_sep_matched": True,
            "matched_bottom_sep": {"pid": "p55", "sep": "――――――――――", "index": 36, "is_symbol_only": True},
        },
    )
    assert res1.status_code == 200
    d1 = res1.json()
    assert d1["verified_bottom_sep"]["pid"] == "p55"
    assert d1["verified_bottom_sep"]["action"] == "keep"
    assert d1["verified_bottom_sep"]["is_notice"] is False
    assert "p55" not in d1["excluded_pids"]

    # 2) 단일 순수 기호 구분선(p116 ――――――――――) 뒤가 홍보/후기(noul=0.97) -> exclude
    def fake_post_exclude_bottom(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == "verify_bottom_sep":
                answers[k] = {"type": "noul", "noul": 0.97, "confidence": 0.98}
            else:
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.92}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 190, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_exclude_bottom),
    )
    paras_after = [{"pid": f"p{i+1}", "text": "――――――――――" if i == 42 else ("宣伝です！" if i > 42 else f"本文 {i}")} for i in range(50)]
    paras_after[42]["pid"] = "p116"
    res2 = client.post(
        "/api/decisions/realtime/precheck",
        json={
            "url": "https://kakuyomu.jp/works/16817330665625262475/episodes/822139839934609383",
            "novel_title": "후기테스트소설",
            "episode_title": "第758話",
            "paragraphs": paras_after,
            "has_saved_separators": True,
            "bottom_sep_matched": True,
            "matched_bottom_sep": {"pid": "p116", "sep": "――――――――――", "index": 42, "is_symbol_only": True},
        },
    )
    assert res2.status_code == 200
    d2 = res2.json()
    assert d2["verified_bottom_sep"]["pid"] == "p116"
    assert d2["verified_bottom_sep"]["action"] == "exclude"
    assert d2["verified_bottom_sep"]["is_notice"] is True

    # 3) 상단 단일 구분선(p15 ――――――――――) 앞이 프롤로그 본문(noul=0.05) -> verified_top_sep.action == "keep"
    def fake_post_keep_top(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k in qs:
            if k == "verify_top_sep":
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.95}
            else:
                answers[k] = {"type": "noul", "noul": 0.05, "confidence": 0.9}
        return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 160, "candidatesTokenCount": 0}})

    monkeypatch.setattr(
        "server.services.decision_client.get_decision_session",
        lambda: SimpleNamespace(post=fake_post_keep_top),
    )
    paras_top = [{"pid": f"p{i+1}", "text": "――――――――――" if i == 8 else f"プロローグ {i}"} for i in range(45)]
    paras_top[8]["pid"] = "p15"
    res3 = client.post(
        "/api/decisions/realtime/precheck",
        json={
            "url": "https://kakuyomu.jp/works/16817330665625262475/episodes/999000111",
            "novel_title": "프롤로그테스트",
            "episode_title": "第1話",
            "paragraphs": paras_top,
            "has_saved_separators": True,
            "top_sep_matched": True,
            "matched_top_sep": {"pid": "p15", "sep": "――――――――――", "index": 8, "is_symbol_only": True},
        },
    )
    assert res3.status_code == 200
    d3 = res3.json()
    assert d3["verified_top_sep"]["pid"] == "p15"
    assert d3["verified_top_sep"]["action"] == "keep"

    # 4) 텍스트 키워드 구분선(あとがき): 정상 후기(noul=0.92)->exclude, 대사 우연일치(noul=0.05)->keep
    for prob_val, expected_action in ((0.92, "exclude"), (0.05, "keep")):
        def _make_text_post(pv):
            def _fn(url, json=None, headers=None, timeout=60):
                qs = (json or {}).get("questions") or {}
                answers = {
                    k: (
                        {"type": "noul", "noul": pv, "confidence": 0.94}
                        if k == "verify_bottom_sep"
                        else {"type": "noul", "noul": 0.05, "confidence": 0.9}
                    )
                    for k in qs
                }
                return _FakeResp(200, {"answers": answers, "usage": {"promptTokenCount": 150, "candidatesTokenCount": 0}})
            return _fn

        monkeypatch.setattr(
            "server.services.decision_client.get_decision_session",
            lambda pv=prob_val: SimpleNamespace(post=_make_text_post(pv)),
        )
        paras_kw = [{"pid": f"p{i+1}", "text": "あとがき" if i == 25 else f"本文 {i}"} for i in range(30)]
        r_kw = client.post(
            "/api/decisions/realtime/precheck",
            json={
                "url": "https://ncode.syosetu.com/n1111aa/10/",
                "novel_title": "키워드테스트",
                "episode_title": "10화",
                "paragraphs": paras_kw,
                "has_saved_separators": False,
                "bottom_sep_matched": True,
                "enable_separator_detect": False,
                "enable_skip_non_story": False,
                "enable_inline_noise_filter": False,
                "matched_bottom_sep": {"pid": "p26", "sep": "あとがき", "index": 25, "is_symbol_only": False},
            },
        )
        assert r_kw.status_code == 200
        assert r_kw.json()["verified_bottom_sep"]["action"] == expected_action




