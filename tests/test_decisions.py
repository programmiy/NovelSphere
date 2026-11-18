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
        db.query(Translation).filter(Translation.folderName.in_(["정상소설", "검열소설", "테스트작품", "스윕소설", "성인도메인소설", "일반소설A"])).delete(synchronize_session=False)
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
        t_after = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L3",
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
        t_char = Translation(
            url="https://kakuyomu.jp/works/2/episodes/1",
            pid="L4",
            original="悠が走る。",
            translated="하루가 달린다.",
            timestamp=now,
            updated_at=now,
            folderName="테스트작품",
            title="1화",
        )
        db.add_all([t1, t2, t_after, t_locked, t_char])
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

    ov = client.get("/api/decisions/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["quota"]["calls_today"] == 2
    assert len(ov_data["modules"]) == 7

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


def test_censored_novel_only_exclusion_and_prohibited_content_binary_split(monkeypatch):
    Base.metadata.create_all(bind=sdb.engine)
    _clear_decision_tables()
    now = int(time.time())
    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")

    with sdb.SessionLocal() as db:
        # 1. Censored novel registered in ManualTranslationNovel (MUST be excluded)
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
        # 2. Normal translated book on novel18 domain NOT in ManualTranslationNovel (like 감금왕)
        #    MUST NOT be excluded; safe lines approved, only prohibited line quarantined via binary split
        t_adult_c1 = Translation(
            url="https://novel18.syosetu.com/n4913gc/1/",
            pid="L1",
            original="おはよう",
            translated="좋은 아침",
            timestamp=now,
            updated_at=now,
            folderName="성인도메인소설",
            title="1화",
        )
        t_adult_toxic = Translation(
            url="https://novel18.syosetu.com/n4913gc/1/",
            pid="L2",
            original="SENSITIVE_TRIGGER_TEXT",
            translated="금칙어 포함 문장",
            timestamp=now,
            updated_at=now,
            folderName="성인도메인소설",
            title="1화",
        )
        t_adult_c2 = Translation(
            url="https://novel18.syosetu.com/n4913gc/1/",
            pid="L3",
            original="さようなら",
            translated="안녕히 가세요",
            timestamp=now,
            updated_at=now,
            folderName="성인도메인소설",
            title="1화",
        )
        # 3. Normal non-adult book
        t_norm = Translation(
            url="https://kakuyomu.jp/works/99/episodes/1",
            pid="L1",
            original="ありがとう",
            translated="감사합니다",
            timestamp=now,
            updated_at=now,
            folderName="일반소설A",
            title="1화",
        )
        db.add_all([t_cens, t_adult_c1, t_adult_toxic, t_adult_c2, t_norm])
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
        q_ac1 = AiReviewQueue(
            translation_id=t_adult_c1.id,
            original_text=t_adult_c1.original,
            old_translated_text="오하요",
            ai_translated_text="좋은 아침",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_atox = AiReviewQueue(
            translation_id=t_adult_toxic.id,
            original_text=t_adult_toxic.original,
            old_translated_text="금칙어",
            ai_translated_text="금칙어 포함 문장",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_ac2 = AiReviewQueue(
            translation_id=t_adult_c2.id,
            original_text=t_adult_c2.original,
            old_translated_text="사요나라",
            ai_translated_text="안녕히 가세요",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        q_norm = AiReviewQueue(
            translation_id=t_norm.id,
            original_text=t_norm.original,
            old_translated_text="아리가또",
            ai_translated_text="감사합니다",
            status="pending_review",
            model_used="gemini-3.8-flash",
            created_at=now,
            updated_at=now,
        )
        db.add_all([q_cens, q_ac1, q_atox, q_ac2, q_norm])
        db.commit()
        q_cens_id, q_ac1_id, q_atox_id, q_ac2_id, q_norm_id = q_cens.id, q_ac1.id, q_atox.id, q_ac2.id, q_norm.id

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
        # ManualTranslationNovel item excluded, but normal novel18 items (3) + normal book (1) MUST be included!
        assert triage_stat["pending_count"] == 4

        res = dm.STEP_RUNNERS["ai_review_triage"](db, auto_apply=True)
        assert res["calls"] >= 3  # 1 initial blocked + splits
        assert res["applied"] == 3  # q_ac1, q_ac2 (both on novel18!), and q_norm approved!

        # ManualTranslationNovel item untouched and never evaluated
        assert db.query(DecisionEvaluation).filter(DecisionEvaluation.entity_key == f"queue:{q_cens_id}").first() is None
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_cens_id).first().status == "pending_review"
        # Toxic item on novel18 quarantined as safety_blocked (applied == -1)
        tox_ev = db.query(DecisionEvaluation).filter(DecisionEvaluation.entity_key == f"queue:{q_atox_id}").first()
        assert tox_ev is not None and tox_ev.verdict == "safety_blocked" and tox_ev.applied == -1
        # Clean items on novel18 and normal book approved
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_ac1_id).first().status == "approved"
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_ac2_id).first().status == "approved"
        assert db.query(AiReviewQueue).filter(AiReviewQueue.id == q_norm_id).first().status == "approved"

        # Next run sees 0 pending items (neither censored book nor quarantined toxic item!)
        ranked_after = dm.get_ranked_modules_status(db)
        triage_after = next(m for m in ranked_after if m["module_key"] == "ai_review_triage")
        assert triage_after["pending_count"] == 0

