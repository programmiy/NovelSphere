# Gemini Decisions API `prohibited_content` 배치 분할 격리 및 성인 도메인 필터링 보강

- **작업 일자**: 2026-11-19
- **발생 원인**:
  1. `ai_review_queue` `#2~#81` 항목이 `manual_translation_novels`에는 미등록되었으나 URL이 `novel18.syosetu.com`인 성인 소설(`감금왕`) 소속이었고, `_step_ai_review_triage`·`_step_reretranslate_routing` 및 `get_ranked_modules_status`가 URL 기반 성인 도메인 제외를 수행하지 않아 호출 즉시 `HTTP 400 prohibited_content` 차단 발생.
  2. 일반 소설 배치(30건 등) 중 1건의 금칙어 포함 시 전체 배치가 실패하고 `decision_evaluations`에 마킹되지 않아 동일 배치를 반복 재시도할 수 있는 구조적 공백 존재.

---

## 수정 내역

1. **성인 도메인·검열 소설 통합 필터링 ([decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py))**
   - `_get_excluded_decision_folders(db)`: `ManualTranslationNovel` 폴더 + `ADULT_DOMAIN_KEYWORDS` (`novel18.syosetu.com`, `noc.syosetu.com`, `mid.syosetu.com`, `mnlt.syosetu.com`) URL을 가진 소설 폴더 전체를 60초 TTL 캐시로 수집.
   - `_apply_safe_translation_filter`: `ai_review_triage`, `reretranslate_routing` 대기 건수 산출 및 배치 조회에서 검열 폴더와 성인 도메인 URL을 모두 제외(약 2,534건의 성인 도메인 대기열 자동 격리).

2. **정책/안전 차단 재귀 이진 분할 및 1건 영구 격리 ([decision_client.py](file:///c:/LANOVEL/server/services/decision_client.py), [decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py))**
   - `call_decisions_api`의 HTTP 400+ 안전/정책 차단 판별 키워드를 `prohibited_content`, `prohibited`, `safety`, `input blocked`, `use-policy`로 확장.
   - `_execute_with_safety_split` 공용 헬퍼를 신설하여 `ai_review_triage`, `reretranslate_routing`, `character_disambig` 배치에서 `is_safety_blocked` 발생 시 반씩 분할 재시도해 정상 문장을 구제하고, 1건 단위에서 차단될 경우 `decision_evaluations(verdict='safety_blocked', applied=-1)`로 영구 격리.
   - 단건 모듈(`separator_detect`, `book_tagging`, `illustration_match`) 역시 `is_safety_blocked` 시 `safety_blocked` 마킹 후 다음 항목으로 즉시 진행.
   - `run_decisions_sweep_bg`: 비안전 오류 반복 시 `errored_modules`로 해당 모듈을 이번 실행에서 제외해 무한 재시도 차단.

3. **검증 ([test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py))**
   - `test_adult_url_exclusion_and_prohibited_content_binary_split` 추가: `novel18` 도메인 제외 및 3건 배치 중 1건 `prohibited_content` 포함 시 이진 분할 격리 후 나머지 2건 정상 승인 확인 (`45 passed`, `ruff check` 0 errors).
