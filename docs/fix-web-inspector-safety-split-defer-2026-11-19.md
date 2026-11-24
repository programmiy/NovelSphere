# 원문 웹 방문 진단 모듈 400 안전 차단 1회 반분할 및 대기 거치·다음 페이지 이동 (2026-11-19)

## 1. 문제 원인
1. 코어 8대 Decisions 모듈과 달리 원문 웹 방문 모듈(`web_ruby_audit`, `web_illustration_scan`, `web_page_audit`)의 `run_web_module_step()`([decision_web_inspector.py](../server/services/decision_web_inspector.py))이 `DecisionApiError` 중 `is_safety_blocked`(HTTP 400 `prohibited_content` / 451)를 반분할·보류하지 않고 그대로 `raise`하고 있었습니다.
2. `run_decisions_sweep_bg()`([decision_modules.py](../server/services/decision_modules.py))가 이를 모듈 오류로 간주해 `errored_modules.add(mkey)`로 모듈 전체를 중단시켰으며, 차단된 URL에 DB 기록이 남지 않아 다음 실행 때도 동일 URL에서 반복 중단되는 문제가 있었습니다.
3. `inspect_original_episode_web()` 역시 루비·삽화 배치를 단일 호출로 전송해 일부 검열 문단만으로 페이지 전체와 DOM 진단 결과까지 400으로 실패했습니다.

---

## 2. 수정 내역
1. **공통 1회 반분할 실행기 통합 (`server/services/decision_client.py` · `decision_modules.py`)**:
   - `run_with_one_half_split(items, try_fn, stop_check)`를 `decision_client.py`로 승격하여 코어 모듈(`decision_modules.py` `_run_with_one_half_split` 위임)과 웹 인스펙터가 동일 로직을 재사용하도록 통일했습니다.
2. **원문 웹 진단 1회 반분할 & 부분 저장/대기 보류 (`server/services/decision_web_inspector.py`)**:
   - `inspect_original_episode_web(..., target_modules=...)` 내 `web_ruby_audit`와 `web_illustration_scan` API 호출에 각각 `run_with_one_half_split`을 적용했습니다.
   - 한쪽 반쪽만 통과하면 통과한 항목만 `DecisionEvaluation`(`partial_safety_skipped=True`)으로 저장하고 차단된 반쪽은 거짓 `clean`/`applied=1`로 덮지 않습니다.
   - 양쪽 반묶음 모두(또는 단건) 400 안전 차단되면 `deferred_modules`·`safety_errors`에 기록하고 해당 모듈 DB 저장은 생략한 채 나머지 웹/DOM 진단 결과는 정상 반환합니다.
   - `run_web_module_step()`은 `target_modules={module_key}`로 해당 모듈만 수행하며, `deferred_modules`에 포함되거나 `DecisionApiError(is_safety_blocked=True)` 발생 시 가짜 `web_clean` 레코드를 쓰지 않고(`DecisionEvaluation` 미생성 = 대기 유지) `skip_set`을 유지한 채 `deferred=1, exhausted=False`를 반환해 동일 실행 내에서 즉시 다음 페이지로 넘어갑니다.
3. **UI 안내 (`server/templates/decisions.html`)**:
   - 수동 `/api/decisions/web_inspect` 실행 시 일부 모듈이 안전 필터로 반분할/보류되면 토스트 및 리포트 상단 배너(`⚠️ Gemini 안전 필터(400) 분할/대기 거치 안내`)로 알리고 DOM 진단 결과는 정상 표시합니다.
4. **테스트 (`tests/test_decisions.py`)**:
   - `test_web_inspector_and_sweep_one_time_safety_split_and_defer_to_next`: 부분 차단 1회 반분할(3회 호출·정상 반쪽만 저장), 양쪽 반묶음 모두 400 차단 시 `web_clean` 미생성(대기 유지) 및 동일 Sweep 내 다음 페이지 정상 진행(`calls_made=4`, `total_deferred=1`, `stop_reason="all_queues_empty"`) 검증.
