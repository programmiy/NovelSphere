import json
from urllib.parse import quote

from fastapi.testclient import TestClient

import server.database as sdb
from server.models import AbnormalWhitelist, DecisionEvaluation, IntegrityUndoLog, Translation
from server.server import app
from server.services import integrity_radar_service
from server.services.reviewed_service import reviewed_service


def test_prose_numeric_drift_rules_and_false_positive_exclusions():
    # 탐지되어야 하는 실제 수치·단위·배율 오역 케이스
    hits = [
        ("統率：56", "통솔: 6", "kv_numeric_drift", "high"),
        ("報酬は1万円だった。", "보상은 1000엔이었다.", "scale_mismatch", "critical"),
        ("距離は5km先だ。", "거리는 5m 앞이다.", "unit_mismatch", "high"),
        ("三百人の兵士が並んだ。", "30명의 병사가 줄지어 섰다.", "kanji_scale_mismatch", "high"),
        ("識別番号は12345だ。", "식별 번호는 12346이다.", "digit_mismatch", "medium"),
    ]
    for orig, trans, exp_type, exp_sev in hits:
        res = integrity_radar_service.detect_prose_numeric_drift(orig, trans)
        assert res["has_drift"] is True, f"Expected drift for {orig} -> {trans}, got {res}"
        assert res["drift_type"] == exp_type, f"{orig} -> {trans}: {res}"
        assert res["severity"] == exp_sev, f"{orig} -> {trans}: {res}"

    # 정상 의역/단위 환산/관용표현 오탐 방지 케이스
    non_drifts = [
        ("損害額は5千万円に達した。", "손해액은 5천만 엔에 달했다."),
        ("軍勢は2000人だ。", "군세는 2천 명이다."),
        ("報酬は10960ゴールド。", "보상은 1만 960골드."),
        ("機体ナンバー0264が起動した。", "기체 넘버 264가 기동했다."),
        ("15時に広場へ集合する。", "오후 3시에 광장으로 집합한다."),
        ("万が一の場合は撤退する。", "만의 하나의 경우에는 철수한다."),
    ]
    for orig, trans in non_drifts:
        res = integrity_radar_service.detect_prose_numeric_drift(orig, trans)
        assert res["has_drift"] is False, f"Unexpected false positive for {orig} -> {trans}: {res}"


def test_pid_shift_detect_numeric_order_preview_apply_lock_and_undo():
    client = TestClient(app)
    book_name = "__integrity_shift_book__"
    ep_url = "https://kakuyomu.jp/works/99001/episodes/1"

    pairs = [
        ("「準備はいいか？」", '「준비는 되었나?」'),
        ("彼は剣をゆっくりと抜いた。", "그는 검을 천천히 뽑았다."),
        ("「もちろん。いつでも行ける」", '「물론이지. 언제든 갈 수 있어」'),
        ("冷たい風が広場を吹き抜けた。", "차가운 바람이 광장을 스쳐 지나갔다."),
        ("「敵は北門から来るぞ」", '「적은 북문으로 온다」'),
        ("見張りの兵士が声を張り上げた。", "보초 병사가 큰 소리로 외쳤다."),
        ("「全員、陣形を整えろ！」", '「전원, 진형을 갖춰라!」'),
        ("重い足音が石畳に響き渡る。", "무거운 발소리가 돌바닥에 울려 퍼진다."),
        ("「弓兵は城壁の上へ！」", '「궁병은 성벽 위로!」'),
        ("火矢の準備が次々と完了する。", "불화살 준비가 차례차례 완료된다."),
        ("「今だ、放て！」", '「지금이다, 쏴라!」'),
        ("無数の矢が夜空を切り裂いた。", "무수한 화살이 밤하늘을 갈랐다."),
        ("「第一陣、突破されたぞ！」", '「제1진, 돌파당했다!」'),
        ("騎士団長が馬に跨り前線へ駆けた。", "기사단장이 말에 올라 전선으로 달렸다."),
    ]

    def _cleanup():
        reviewed_service.set_chapter_reviewed(ep_url, False, folder_name=book_name, all_book_urls=[ep_url])
        with sdb.SessionLocal() as db:
            db.query(IntegrityUndoLog).filter(IntegrityUndoLog.folder_name == book_name).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()
        integrity_radar_service.invalidate_integrity_cache()

    _cleanup()
    try:
        # 문자열 정렬("p1", "p10", "p11", ...)을 깨뜨리는 p1..p14에서 번역문이 +1칸 아래로 밀린 상태 구성
        # (orig[i]의 번역이 row[i + 1]에 들어가 있음 -> 복구 offset = +1)
        with sdb.SessionLocal() as db:
            for idx, (orig, _) in enumerate(pairs):
                shifted_trans = pairs[(idx - 1) % len(pairs)][1]
                db.add(
                    Translation(
                        url=ep_url,
                        pid=f"p{idx + 1}",
                        original=orig,
                        translated=shifted_trans,
                        timestamp=1000 + idx,
                        folderName=book_name,
                        title="제1화 성벽 공방",
                        toc_sort_order=1,
                    )
                )
            db.commit()

        # 1) 스캔: PID 밀림 탐지 + recommended_offset == 1
        scan_res = client.get("/api/integrity/scan", params={"folder_name": book_name, "refresh": "true"})
        assert scan_res.status_code == 200
        scan_json = scan_res.json()
        assert len(scan_json["shifted_chapters"]) == 1
        sh = scan_json["shifted_chapters"][0]
        assert sh["recommended_offset"] == 1
        assert sh["best_dlg_acc"] > sh["base_dlg_acc"]

        # 2) 미리보기
        prev_res = client.get(
            "/api/integrity/shift/preview",
            params={"folder_name": book_name, "url": ep_url, "offset": 1},
        )
        assert prev_res.status_code == 200
        prev_json = prev_res.json()
        assert prev_json["preview_rows"][0]["pid"] == "p1"
        assert prev_json["preview_rows"][1]["pid"] == "p2"  # 문자열 정렬이 아닌 숫자 순서 확인
        assert prev_json["preview_rows"][0]["after_translated"] == pairs[0][1]

        # 3) 검수 잠금 시 403 차단
        reviewed_service.set_chapter_reviewed(ep_url, True, folder_name=book_name, all_book_urls=[ep_url])
        locked_res = client.post(
            "/api/integrity/shift/apply",
            json={"folder_name": book_name, "url": ep_url, "offset": 1, "start_idx": 0},
        )
        assert locked_res.status_code == 403

        # 4) 잠금 해제 후 적용 -> 회전 정렬 및 timestamp 불변 검증
        reviewed_service.set_chapter_reviewed(ep_url, False, folder_name=book_name, all_book_urls=[ep_url])
        apply_res = client.post(
            "/api/integrity/shift/apply",
            json={"folder_name": book_name, "url": ep_url, "offset": 1, "start_idx": 0},
        )
        assert apply_res.status_code == 200
        apply_json = apply_res.json()
        batch_id = apply_json["batch_id"]
        assert apply_json["changed_count"] == len(pairs)

        with sdb.SessionLocal() as db:
            after_rows = db.query(Translation).filter(Translation.folderName == book_name).all()
            by_pid = {r.pid: r for r in after_rows}
            for i in range(len(pairs) - 1):
                assert by_pid[f"p{i + 1}"].translated == pairs[i][1]
                assert by_pid[f"p{i + 1}"].timestamp == 1000 + i
            assert by_pid[f"p{len(pairs)}"].translated == ""

        # 5) Undo 실행 -> 적용 전 번역으로 정확히 복원
        undo_res = client.post(f"/api/integrity/shift/undo/{batch_id}")
        assert undo_res.status_code == 200
        assert undo_res.json()["restored_count"] == len(pairs)

        with sdb.SessionLocal() as db:
            restored_rows = db.query(Translation).filter(Translation.folderName == book_name).all()
            by_pid = {r.pid: r for r in restored_rows}
            for idx in range(len(pairs)):
                assert by_pid[f"p{idx + 1}"].translated == pairs[(idx - 1) % len(pairs)][1]
    finally:
        _cleanup()


def test_verify_decisions_batch_max20_whitelist_and_chapter_health(monkeypatch):
    client = TestClient(app)
    book_name = "__integrity_health_book__"
    ep_good = "https://kakuyomu.jp/works/99002/episodes/1"
    ep_hd = "https://kakuyomu.jp/works/99002/episodes/2"
    ep_warn = "https://kakuyomu.jp/works/99002/episodes/3"
    ep_bad = "https://kakuyomu.jp/works/99002/episodes/4"

    def _cleanup():
        with sdb.SessionLocal() as db:
            db.query(DecisionEvaluation).filter(DecisionEvaluation.folder_name == book_name).delete(synchronize_session=False)
            db.query(AbnormalWhitelist).filter(
                AbnormalWhitelist.url.in_([ep_good, ep_hd, ep_warn, ep_bad])
            ).delete(synchronize_session=False)
            db.query(Translation).filter(Translation.folderName == book_name).delete(synchronize_session=False)
            db.commit()
        integrity_radar_service.invalidate_integrity_cache()

    _cleanup()
    try:
        drift_ids = []
        with sdb.SessionLocal() as db:
            rows = [
                Translation(url=ep_good, pid="p1", original="朝の光が差す。", translated="아침 햇살이 비친다.", timestamp=100, folderName=book_name, title="1화 양호", toc_sort_order=1),
                Translation(url=ep_hd, pid="p1", original="彼は歩いた。", translated="그는 걸었다.", timestamp=0, folderName=book_name, title="2화 hdTrans", toc_sort_order=2),
                Translation(url=ep_hd, pid="p2", original="彼女も続いた。", translated="그녀도 뒤따랐다.", timestamp=0, folderName=book_name, title="2화 hdTrans", toc_sort_order=2),
                Translation(url=ep_warn, pid="p1", original="統率：56", translated="통솔: 6", timestamp=200, folderName=book_name, title="3화 주의", toc_sort_order=3),
                Translation(url=ep_bad, pid="p1", original="報酬は1万円だった。", translated="보상은 1000엔이었다.", timestamp=300, folderName=book_name, title="4화 위험", toc_sort_order=4),
                Translation(url=ep_bad, pid="p2", original="距離は5km先だ。", translated="거리는 5m 앞이다.", timestamp=301, folderName=book_name, title="4화 위험", toc_sort_order=4),
            ]
            db.add_all(rows)
            db.commit()
            for r in rows:
                if r.url in (ep_warn, ep_bad):
                    drift_ids.append(r.id)

        # 1) 회차 건강도 4등급 (good, hdtrans, warn, bad) 확인
        health_res = client.get(f"/api/books/{quote(book_name)}/health", params={"refresh": "true"})
        assert health_res.status_code == 200
        h_json = health_res.json()
        grades = {c["url"]: c["grade"] for c in h_json["chapters"]}
        assert grades[ep_good] == "good"
        assert grades[ep_hd] == "hdtrans"
        assert grades[ep_warn] == "warn"
        assert grades[ep_bad] == "bad"
        assert h_json["summary"] == {"total": 4, "good": 1, "hdtrans": 1, "warn": 1, "bad": 1}

        # 2) Decisions 검증 (mock 1회 호출 + 20건 상한 가드)
        called = {}

        def _fake_decisions(prompt_text, questions, **kwargs):
            called["count"] = len(questions)
            ans = {
                qk: {"choice": "confirmed_drift", "confidence": 0.94}
                for qk in questions
            }
            return {"answers": ans}

        monkeypatch.setattr(integrity_radar_service, "call_decisions_api", _fake_decisions)

        too_many = client.post("/api/integrity/verify-decisions", json={"translation_ids": list(range(1, 22))})
        assert too_many.status_code == 400

        ok_ver = client.post("/api/integrity/verify-decisions", json={"translation_ids": drift_ids[:2]})
        assert ok_ver.status_code == 200
        assert ok_ver.json()["verified_count"] == 2
        assert called["count"] == 2
        with sdb.SessionLocal() as db:
            evs = db.query(DecisionEvaluation).filter(
                DecisionEvaluation.module_key == "integrity_numeric_audit",
                DecisionEvaluation.folder_name == book_name,
            ).all()
            assert len(evs) == 2

        # 3) 화이트리스트 등록 후 재스캔 제외 확인
        wl_id = drift_ids[0]
        wl_res = client.post("/api/integrity/whitelist", json={"ids": [wl_id]})
        assert wl_res.status_code == 200
        scan2 = client.get("/api/integrity/scan", params={"folder_name": book_name, "refresh": "true"}).json()
        remaining_ids = {d["id"] for d in scan2["drifts"]}
        assert wl_id not in remaining_ids
        assert drift_ids[1] in remaining_ids

        # 응답 JSON 구조 직렬화 확인
        assert json.loads(json.dumps(scan2))["summary"]["total_drifts"] == 2
    finally:
        _cleanup()
