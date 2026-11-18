# Gemini Decisions API `prohibited_content` 배치 분할 격리 및 검열 서재 제외 기준 보정

- **작업 일자**: 2026-11-19
- **발생 원인**:
  1. `ai_review_queue` `#2~#81` 항목은 `manual_translation_novels`에 미등록된 일반 번역 소설(`감금왕`, URL `novel18.syosetu.com`) 소속이며, 30건 묶음 안에 포함된 일부 수위 문장이 Google 정책(`prohibited_content`)에 걸려 묶음 전체가 `HTTP 400`으로 실패함. (`감금왕` 같은 정상 번역 소설은 도메인으로 제외하면 안 되고, 원문수집기 `ManualTranslationNovel`만 검열 서재로 제외해야 함.)
  2. 일반 소설 배치(30건 등) 중 1건의 금칙어 포함 시 전체 배치가 실패하고 `decision_evaluations`에 마킹되지 않아 동일 배치를 반복 재시도할 수 있는 구조적 공백 존재.

---

## 수정 내역

1. **검열 서재(`ManualTranslationNovel`) 전용 제외 기준 확정 ([decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py))**
   - `_get_excluded_decision_folders(db)`: 원문수집기로 번역·등록된 `ManualTranslationNovel` 폴더만 제외(`novel18.syosetu.com` 등 성인 도메인 URL 소설이라도 일반 번역 소설이면 정상 처리).
   - `_apply_safe_translation_filter`: `ai_review_triage`, `reretranslate_routing` 대기 건수 산출 및 배치 조회에서 `ManualTranslationNovel` 소속만 제외하고, 일반 번역 소설(`감금왕` 포함)은 모두 포함.

2. **정책/안전 차단 재귀 이진 분할 및 1건 영구 격리 ([decision_client.py](file:///c:/LANOVEL/server/services/decision_client.py), [decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py))**
   - `call_decisions_api`의 HTTP 400+ 안전/정책 차단 판별 키워드를 `prohibited_content`, `prohibited`, `safety`, `input blocked`, `use-policy`로 확장.
   - `_execute_with_safety_split` 공용 헬퍼를 신설하여 `ai_review_triage`, `reretranslate_routing`, `character_disambig` 배치에서 `is_safety_blocked` 발생 시 반씩 분할 재시도해 정상 문장을 구제하고, 1건 단위에서 차단될 경우 `decision_evaluations(verdict='safety_blocked', applied=-1)`로 영구 격리.
   - 단건 모듈(`separator_detect`, `book_tagging`, `illustration_match`) 역시 `is_safety_blocked` 시 `safety_blocked` 마킹 후 다음 항목으로 즉시 진행.
   - `run_decisions_sweep_bg`: 비안전 오류 반복 시 `errored_modules`로 해당 모듈을 이번 실행에서 제외해 무한 재시도 차단.

3. **검증 ([test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py))**
   - `test_censored_novel_only_exclusion_and_prohibited_content_binary_split`로 검증: `ManualTranslationNovel`만 제외되고 `novel18` 도메인 일반 번역 소설(`감금왕` 유형)은 정상 포함되며, 4건 중 1건 `prohibited_content` 포함 시 이진 분할 격리 후 `novel18` 내 정상 2건 + 일반 1건(총 3건) 정상 승인 확인 (`45 passed`, `ruff check` 0 errors).
