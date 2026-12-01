from fastapi.testclient import TestClient
from server.server import app
from server.routers.separators import DEFAULT_GLOBAL_SEPARATORS

client = TestClient(app)

def test_default_global_separators_contains_atogaki():
    """기본 공통 구분선 목록에 'あとがき' 키워드가 포함되어 있는지 검증"""
    assert "あとがき" in DEFAULT_GLOBAL_SEPARATORS
    assert "＜あとがき＞" in DEFAULT_GLOBAL_SEPARATORS
    assert "【あとがき】" in DEFAULT_GLOBAL_SEPARATORS

def test_save_and_get_separator_setting_with_atogaki():
    """구분선 설정 저장 및 조회 시 'あとがき'가 effective_separators에 올바르게 포함되는지 검증"""
    novel_title = "테스트_후기소설_20261107"
    
    # 1. 소설별 커스텀 구분선 저장 (기본값 포함 모드)
    save_resp = client.post(
        "/api/separators",
        json={
            "novel_title": novel_title,
            "separators": ["―――", "◇◇◇"],
            "use_defaults": True
        }
    )
    assert save_resp.status_code == 200
    save_data = save_resp.json()
    assert save_data["novel_title"] == novel_title
    assert "あとがき" in save_data["effective_separators"]
    assert "―――" in save_data["effective_separators"]
    assert "◇◇◇" in save_data["effective_separators"]
    assert "―――" in save_data["custom_separators"]
    
    # 2. 조회 검증
    get_resp = client.get(f"/api/separators?novel_title={novel_title}")
    assert get_resp.status_code == 200
    get_data = get_resp.json()
    assert get_data["novel_title"] == novel_title
    assert get_data["is_custom"] is True
    assert get_data["use_defaults"] is True
    assert "あとがき" in get_data["effective_separators"]
    assert "あとがき" in get_data["global_defaults"]
    
    # 3. 설정 삭제(기본값 복원) 검증
    del_resp = client.delete(f"/api/separators?novel_title={novel_title}")
    assert del_resp.status_code == 200
    del_data = del_resp.json()
    assert "あとがき" in del_data["effective_separators"]


def test_save_separator_retroactively_excludes_existing_translations():
    """POST /api/separators 저장 즉시 원문 페이지 새로고침 없이 기존 번역본의 머리말·후기 문단이 DB에서 자동 제외되는지 검증"""
    import time
    import server.database as sdb
    from server.models import ExcludedSentence, NovelSeparatorSetting, Translation, TranslationTrash

    novel_title = "테스트_자동소급제외_20261119"
    ep_url = "https://ncode.syosetu.com/n7777zz/1/"
    now = int(time.time())

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
        db.query(ExcludedSentence).filter(ExcludedSentence.url == ep_url).delete(synchronize_session=False)
        db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)
        rows = [
            ("L1", "作家の挨拶です。", "작가 인사입니다."),
            ("L2", "★☆★☆", "★☆★☆"),
            ("L3", "本文一。", "본문 1."),
            ("L4", "本文二。", "본문 2."),
            ("L5", "本文三。", "본문 3."),
            ("L6", "本文四。", "본문 4."),
            ("L7", "本文五。", "본문 5."),
            ("L8", "本文六。", "본문 6."),
            ("L9", "◆◇◆◇", "◆◇◆◇"),
            ("L10", "後書きありがとう！", "후기 감사합니다!"),
        ]
        for pid, orig, trans in rows:
            db.add(
                Translation(
                    url=ep_url,
                    pid=pid,
                    original=orig,
                    translated=trans,
                    timestamp=now,
                    updated_at=now,
                    folderName=novel_title,
                    title="1화",
                )
            )
        db.commit()

    resp = client.post(
        "/api/separators",
        json={
            "novel_title": novel_title,
            "separators": ["★☆★☆", "◆◇◆◇"],
            "use_defaults": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["retro_episodes_affected"] == 1
    assert data["retro_excluded_count"] == 4  # L1, L2 (preface+top sep) + L9, L10 (bottom sep+afterword)

    with sdb.SessionLocal() as db:
        remaining = [r.pid for r in db.query(Translation).filter(Translation.url == ep_url).all()]
        assert set(remaining) == {"L3", "L4", "L5", "L6", "L7", "L8"}
        excl = [e.original for e in db.query(ExcludedSentence).filter(ExcludedSentence.url == ep_url).all()]
        assert set(excl) == {"作家の挨拶です。", "★☆★☆", "◆◇◆◇", "後書きありがとう！"}
        db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
        db.query(ExcludedSentence).filter(ExcludedSentence.url == ep_url).delete(synchronize_session=False)
        db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)
        db.commit()


def test_multi_divider_preserves_mid_body_scene_breaks_and_excludes_only_afterword():
    """본문 중간 장면전환 구분선과 하단 후기 구분선이 공존할 때 첫 구분선 이후 본문이 보존되고 하단만 제외되는지 검증"""
    import time
    import server.database as sdb
    from server.models import ExcludedSentence, NovelSeparatorSetting, Translation, TranslationTrash
    from server.services.separator_service import (
        DEFAULT_GLOBAL_SEPARATORS,
        analyze_separator_sections_rows,
        is_symbol_only_separator,
    )

    assert is_symbol_only_separator("――――――――――") is True
    assert is_symbol_only_separator("ーーー") is True
    assert is_symbol_only_separator("あとがき") is False

    # 1) 제보 사례: N=91, idx=46 (p66, ――――――――――――) + idx=83 (p116, ――――――――――) + 후기 7문단
    novel_title = "테스트_다중구분선_20261201"
    ep_url = "https://kakuyomu.jp/works/9999999999999999999/episodes/822139839934609383"
    now = int(time.time())
    tail_pids = ["p117", "p119", "p120", "p121", "p122", "p123", "p125"]

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
        db.query(ExcludedSentence).filter(ExcludedSentence.url == ep_url).delete(synchronize_session=False)
        db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)

        for idx in range(91):
            if idx == 46:
                pid, orig, trans = "p66", "――――――――――――", "――――"
            elif idx == 83:
                pid, orig, trans = "p116", "――――――――――", "――――"
            elif idx >= 84:
                pid = tail_pids[idx - 84]
                orig, trans = f"宣伝 {idx}", f"홍보 {idx}"
            elif idx == 47:
                pid, orig, trans = "p68", "後半開始", "후반 시작"
            elif idx == 82:
                pid, orig, trans = "p114", "本文終了", "본문 종료"
            else:
                pid_num = idx + 21 if idx >= 48 else idx + 1
                pid, orig, trans = f"p{pid_num}", f"本文 {idx + 1}", f"본문 {idx + 1}"
            db.add(
                Translation(
                    url=ep_url,
                    pid=pid,
                    original=orig,
                    translated=trans,
                    timestamp=now,
                    updated_at=now,
                    folderName=novel_title,
                    title="758화",
                )
            )
        db.commit()

    try:
        resp = client.post(
            "/api/separators",
            json={
                "novel_title": novel_title,
                "separators": ["――――――――――"],
                "use_defaults": True,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["retro_episodes_affected"] == 1
        assert data["retro_excluded_count"] == 8  # p116 + p117..p125 (7문단)

        with sdb.SessionLocal() as db:
            remaining = {r.pid for r in db.query(Translation).filter(Translation.url == ep_url).all()}
            assert len(remaining) == 83
            assert "p66" in remaining
            assert "p68" in remaining
            assert "p114" in remaining
            assert "p116" not in remaining
            assert "p117" not in remaining
    finally:
        with sdb.SessionLocal() as db:
            db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
            db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
            db.query(ExcludedSentence).filter(ExcludedSentence.url == ep_url).delete(synchronize_session=False)
            db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)
            db.commit()

    # 2) 하단 ―――― + あとがき 연속 및 반복 あとがき 회귀 방지 검증
    rows_adjacent = [
        Translation(
            id=i + 1,
            pid=f"p{i + 1}",
            original="――――――――――――" if i == 42 else ("あとがき" if i in (43, 48) else f"本文 {i + 1}"),
            translated=f"번역 {i + 1}",
        )
        for i in range(50)
    ]
    excl_adj = analyze_separator_sections_rows(rows_adjacent, [*DEFAULT_GLOBAL_SEPARATORS, "――――――"])
    assert [r.pid for r in excl_adj] == [f"p{i}" for i in range(43, 51)]

    # 3) 상단 연속 기호 + 하단 복합 (あとがき 언급 + ～～～～ + ～～～～ + あとがき) 검증
    rows_top_bottom = [
        Translation(
            id=i + 1,
            pid=f"p{i + 1}",
            original=(
                "詳細はあとがきにて" if i == 2
                else ("～～～～～～～～" if i in (3, 52)
                else ("あとがき" if i == 53 else f"本文 {i + 1}"))
            ),
            translated=f"번역 {i + 1}",
        )
        for i in range(60)
    ]
    excl_tb = analyze_separator_sections_rows(rows_top_bottom, [*DEFAULT_GLOBAL_SEPARATORS, "～～～～～～～～"])
    assert [r.pid for r in excl_tb] == ["p1", "p2", "p3", "p4", *[f"p{i}" for i in range(53, 61)]]


def test_decide_separator_action_and_retroactive_decisions_verify(monkeypatch):
    """소급 제외 시 Decisions API로 본문 장면전환 단일 구분선은 보존하고 실제 후기만 제외하는지 검증"""
    import time
    from types import SimpleNamespace
    import server.database as sdb
    from server.models import ExcludedSentence, NovelSeparatorSetting, Translation, TranslationTrash
    from server.services.separator_service import decide_separator_action

    # 1) 임계치 경계값 단위 검증
    assert decide_separator_action(True, 0.64) == "keep"
    assert decide_separator_action(True, 0.65) == "exclude"
    assert decide_separator_action(False, 0.15) == "keep"
    assert decide_separator_action(False, 0.16) == "exclude"

    # 2) 소급 제외 배치 Decisions 검증: ep1(장면전환 keep) vs ep2(후기 exclude)
    novel_title = "테스트_유동구분선_20261201"
    ep_scene = "https://kakuyomu.jp/works/8888888888888888888/episodes/822139840258971142"
    ep_afterword = "https://kakuyomu.jp/works/8888888888888888888/episodes/822139839934609383"
    now = int(time.time())

    with sdb.SessionLocal() as db:
        db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
        db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
        db.query(ExcludedSentence).filter(ExcludedSentence.url.in_([ep_scene, ep_afterword])).delete(synchronize_session=False)
        db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)

        # ep1: 40문단 중 index 18(p19)이 단일 장면전환 구분선, 이후 전부 본문
        for i in range(40):
            orig = "―――――――――――" if i == 18 else f"「会話シーン {i}」"
            trans = "――――" if i == 18 else f"「대화 장면 {i}」"
            db.add(
                Translation(
                    url=ep_scene,
                    pid=f"p{i + 1}",
                    original=orig,
                    translated=trans,
                    timestamp=now,
                    updated_at=now,
                    folderName=novel_title,
                    title="장면전환화",
                )
            )

        # ep2: 40문단 중 index 34(p35)가 단일 하단 후기 구분선, 이후 홍보/후기
        for i in range(40):
            if i == 34:
                orig, trans = "――――――――――", "――――"
            elif i >= 35:
                orig, trans = f"書籍宣伝 {i}", f"서적 홍보 {i}"
            else:
                orig, trans = f"本編 {i}", f"본편 {i}"
            db.add(
                Translation(
                    url=ep_afterword,
                    pid=f"p{i + 1}",
                    original=orig,
                    translated=trans,
                    timestamp=now,
                    updated_at=now,
                    folderName=novel_title,
                    title="후기화",
                )
            )
        db.commit()

    def fake_post(url, json=None, headers=None, timeout=60):
        qs = (json or {}).get("questions") or {}
        answers = {}
        for k, spec in qs.items():
            instr = str(spec.get("instructions") or "")
            if "822139840258971142" in instr:
                answers[k] = {"type": "noul", "noul": 0.04, "confidence": 0.96}
            else:
                answers[k] = {"type": "noul", "noul": 0.96, "confidence": 0.97}
        return SimpleNamespace(
            status_code=200,
            text="{}",
            json=lambda: {"answers": answers, "usage": {"promptTokenCount": 220, "candidatesTokenCount": 0}},
        )

    monkeypatch.setattr("server.services.decision_client.settings.gemini_api_key", "test-key-123")
    monkeypatch.setattr("server.services.decision_client.get_decision_session", lambda: SimpleNamespace(post=fake_post))

    try:
        resp = client.post(
            "/api/separators",
            json={
                "novel_title": novel_title,
                "separators": ["――――――――――"],
                "use_defaults": True,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["retro_episodes_affected"] == 1
        assert data["retro_excluded_count"] == 6  # ep_afterword p35..p40 만 제외

        with sdb.SessionLocal() as db:
            # ep_scene 40문단 100% 보존
            assert db.query(Translation).filter(Translation.url == ep_scene).count() == 40
            # ep_afterword 앞 34문단 보존, p35..p40만 제외
            rem_after = {r.pid for r in db.query(Translation).filter(Translation.url == ep_afterword).all()}
            assert len(rem_after) == 34
            assert "p34" in rem_after
            assert "p35" not in rem_after
            assert "p40" not in rem_after
    finally:
        with sdb.SessionLocal() as db:
            db.query(Translation).filter(Translation.folderName == novel_title).delete(synchronize_session=False)
            db.query(TranslationTrash).filter(TranslationTrash.folderName == novel_title).delete(synchronize_session=False)
            db.query(ExcludedSentence).filter(ExcludedSentence.url.in_([ep_scene, ep_afterword])).delete(synchronize_session=False)
            db.query(NovelSeparatorSetting).filter(NovelSeparatorSetting.novel_title == novel_title).delete(synchronize_session=False)
            db.commit()
