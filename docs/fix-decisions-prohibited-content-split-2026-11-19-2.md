# Gemini Decisions API 전 모듈 1회 반분할·대기 거치·다음 묶음 이동 전환

- **작업 일자**: 2026-11-19
- **변경 배경**:
  1. 기존 `_execute_with_safety_split`는 재귀 이진 분할로 단건(`1건`)까지 계속 쪼개어 수위 문단이 다수 섞인 배치에서 RPD·RPM 호출이 과도하게 소모되고, 차단된 문장을 `safety_blocked(applied=-1)`로 영구 격리해버리는 문제가 있었음.
  2. 일부 다중 문맥/배치형 모듈(`separator_detect`, `semantic_audit`, `book_tagging`, `illustration_match`)은 분할 자체 없이 단번에 `safety_blocked`로 폐기되고 있었음.

---

## 수정 내역

1. **딱 1회 반씩 쪼개기 + 실패 시 대기 거치 & 다음 묶음 이동 ([decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py))**
   - `_run_with_one_half_split`: 안전/정책 차단(`is_safety_blocked`) 발생 시 `len(items) >= 2`이면 **딱 1번만 반으로 분할(`left`, `right`)** 하여 각각 1회씩만 호출하고, 실패해도 추가 재귀 분할을 절대 하지 않음.
   - `_execute_batch_with_single_safety_split`: 다건 배치 모듈(`ai_review_triage`, `reretranslate_routing`, `character_disambig`)에 적용. 1회 분할에서 실패한 반쪽(또는 두 묶음 모두 실패 시 전체)은 `DecisionEvaluation`에 `safety_blocked`를 기록하지 않고 **원본 대기열 상태 그대로 거치(`defer`)** 하며, 같은 작업 세션의 `skip_keys`에 등록해 즉시 다음 묶음으로 넘어감.
   - `_execute_context_with_single_safety_split`: 단일 엔티티 컨텍스트 분할 모듈(`separator_detect`, `semantic_audit`, `book_tagging`, `illustration_match`)에 적용. 대표 회차 문단/감사용 문단/줄거리·도입부/삽화 본문 조각을 **1회만 반으로 쪼개어** 한쪽이라도 성공하면 결과를 저장하고, 두 묶음 모두 실패(또는 1개 이하 실패) 시 DB 기록 없이 대기에 거치 후 다음 작품/회차/삽화로 넘어감.
   - `_extract_prefixed_ids`, `_fetch_pending_queue_batch`: `skip_keys` 및 기평가 ID 합집합이 400건을 초과해도 SQLite SQL 변수 상한을 넘지 않도록 `yield_per(200)` 안전 조회 적용.
   - `run_decisions_sweep_bg`: 모듈별 `skip_keys_by_module`, 소진 모듈 추적(`exhausted_modules`), 보류 합계(`total_deferred`) 관리로 스킵 후 무한 재시도 없이 다음 묶음·다음 순위 모듈로 매끄럽게 전환.

2. **전 7대 모듈 검증 ([test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py))**
   - `test_one_time_safety_split_and_defer_on_both_failed_triage`: `ai_review_triage`에서 한쪽 성공·한쪽 실패 시 정확히 3콜로 종료·실패쪽 대기 거치 확인, 30건 양쪽 모두 차단 시 3콜 종료 후 다음 묶음(`#31~#32`) 1콜로 이동해 총 4콜 처리 확인.
   - `test_all_other_decision_modules_one_time_split_and_defer_to_next`: 나머지 6대 모듈(`separator_detect`, `semantic_audit`, `book_tagging`, `illustration_match`, `reretranslate_routing`, `character_disambig`) 전부에서 1회 반분할(3콜) → 대기 거치(`safety_blocked` 0건) → 다음 대상(1콜) 성공 검증 (`46 passed`, `ruff check` 0 errors).
