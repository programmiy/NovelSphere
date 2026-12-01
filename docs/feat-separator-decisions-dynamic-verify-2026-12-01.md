# Gemini Decisions API 기반 단일·다중 구분선 공지/본문 유동 판별 구현 (2026-12-01)

## 1. 문제 원인
1. **단일 구분선의 정적 위치 판별 한계**:
   - 카쿠요무 제765話(`https://kakuyomu.jp/works/16817330665625262475/episodes/822139840258971142`), 제763話(`822139840141863084`)처럼 한 회차 안에 구분선(`―――――――――――`)이 **단 1개만** 존재하고 그 구분선이 상단 머리말 범위 밖 본문 중간(장면·시점 전환)에 위치한 경우, 정적 규칙(`analyzeSeparatorSections` / `analyze_separator_sections_rows`)만으로는 해당 선이 **후기/공지 시작점**인지 **소설 본문 장면 전환선**인지 구분할 수 없어 후반부 본문 전체가 자동 제외되는 문제가 재발했습니다.
2. **소급 제외·기존 번역 검사 경로의 일괄 차단 위험**:
   - 구분선 규칙을 저장할 때 호출되는 백엔드 소급 제외(`apply_separators_retroactively`)와 페이지 접속/실시간 동기화 시 호출되는 `checkAndExcludeSeparatorTranslations` 역시 정적 경계 판정에만 의존해 이미 번역된 장면 전환 후반부를 삭제할 위험이 있었습니다.

---

## 2. 수정 내역
1. **공용 판정 임계치 SSOT & 백엔드 소급 제외 배치 검증 ([`server/services/separator_service.py`](../server/services/separator_service.py), [`server/routers/separators.py`](../server/routers/separators.py))**:
   - `SYMBOL_SEP_NOTICE_THRESHOLD = 0.65`, `TEXT_SEP_KEEP_THRESHOLD = 0.15`, `decide_separator_action(is_symbol_only, notice_prob)` 신설:
     - 순수 기호 구분선은 장면 전환 오제외 방지를 위해 `noul >= 0.65`일 때만 `exclude`, `< 0.65`면 `keep`.
     - 텍스트/키워드 구분선은 `noul <= 0.15`인 대사 내 우연 일치만 `keep`, 그 외 `exclude`.
   - `analyze_separator_sections_detail()` 분리 및 `verify_retroactive_boundaries_with_decisions()` 추가(검열 서재·API 키 미설정·RPD/TPM 한도 도달·오류 시 정적 규칙 fail-open 폴백, 최대 10건 배치 × 8배치 = 80경계 검증).
   - `apply_separators_retroactively(..., verify_with_decisions=True)` 및 `POST /api/separators` (`verify_with_decisions`)가 `keep` 판정된 상단/하단 경계 문단을 자동 보존하도록 개선.
2. **실시간 사전검수 1콜 합승 유동 검증 ([`server/routers/decisions.py`](../server/routers/decisions.py), [`server/services/translator_realtime_decisions.py`](../server/services/translator_realtime_decisions.py))**:
   - `MatchedSeparatorCandidate` 및 `RealtimePrecheckRequest` 확장(`matched_top_sep`, `matched_bottom_sep`, `enable_separator_verify`).
   - `run_realtime_precheck()`가 일반 번역 직전 기존 `#1 + B-8 + B-9` 단일 호출에 `verify_top_sep` / `verify_bottom_sep` 질문을 합승시켜 **추가 RPD 0회**로 상·하단 구분선 앞/뒤 문맥을 판별하고 `verified_top_sep` / `verified_bottom_sep` 반환(경량 검증 전용 모드도 동일 엔드포인트로 지원).
   - `keep` 판정 구분선 PID가 `B-9` 잡문단 제외(`excluded_pids`)와 충돌해 단독 제외되지 않도록 `kept_sep_pids`를 `boundary_set`에 포함해 보호.
3. **크롬 확장 유동 해제, 30일 시그니처 캐시 & 3대 호출 지점 연동 ([`extension/src/types/novel.ts`](../extension/src/types/novel.ts), [`extension/src/core/separators.ts`](../extension/src/core/separators.ts), [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts), [`extension/src/ui/separator_panel.ts`](../extension/src/ui/separator_panel.ts), [`extension/src/content.ts`](../extension/src/content.ts))**:
   - `applySeparatorVerification()`, `buildSeparatorCacheSignature()`, `loadCachedSeparatorVerification()` / `saveCachedSeparatorVerification()` / `clearCachedSeparatorVerification()` (`sep_verify_${cleanUrl}`, TTL 30일), `requestSeparatorVerification()` 구현.
   - `hasUntranslatedParagraphs()`를 비동기화하여 미검증 순수 기호 구분선 뒤 미번역 본문이 있으면 자동 번역을 진입시키고, `translateAllPTags()`에서 캐시 미스 시 `matched_top_sep`/`matched_bottom_sep`를 전달해 `keep` 판정 시 즉시 제외를 해제한 뒤 본문을 번역·캐싱.
   - `checkAndExcludeSeparatorTranslations()`에서도 캐시 조회 후 미캐싱 시 `requestSeparatorVerification()`으로 본문 장면 전환 여부를 먼저 검증하고, 설정 저장/초기화 시 해당 URL 검증 캐시를 무효화.
4. **테스트 외부 API 격리 및 단위·통합 테스트 보강 ([`tests/conftest.py`](../tests/conftest.py), [`extension/tests/core.test.ts`](../extension/tests/core.test.ts), [`tests/test_separators.py`](../tests/test_separators.py), [`tests/test_decisions.py`](../tests/test_decisions.py))**:
   - `tests/conftest.py`에서 `decision_client.get_decision_session`을 기본 차단 스텁으로 격리해 mock 없는 테스트가 실외부 Decisions API를 호출하지 않고 0ms fail-open 되도록 보호(`/translate` 테스트용 `settings.gemini_api_key`는 유지).
   - 확장 `applySeparatorVerification`·캐시 시그니처·소스 가드 테스트, 백엔드 `decide_separator_action`·소급 검증 통합 테스트, `realtime/precheck` 유동 판별 4종 테스트 추가 및 번들 재빌드 완료.

---

## 3. 검증 결과
- `Set-Location c:\LANOVEL\extension; npm run typecheck; npm test; npm run build`:
  - `tsc --noEmit`: **오류 0건**
  - `node --experimental-strip-types --test tests/core.test.ts`: **36/36 PASS**
  - `node build.js`: `content.js` (`349.2kb`), `content.js.map` (`613.2kb`) 등 정상 빌드
- `.\venv\Scripts\pytest.exe tests/test_separators.py tests/test_decisions.py -k "separator or realtime_decisions or realtime_precheck"`: **9/9 PASS**
- `.\venv\Scripts\pytest.exe tests/test_censorship_hdtrans_fallback.py tests/test_services_modularization.py`: **17/17 PASS**
- `.\venv\Scripts\pytest.exe tests/test_sync_integrity_fixes.py`: **6/6 PASS**
