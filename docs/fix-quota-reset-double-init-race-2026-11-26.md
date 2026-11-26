# 쿼터 초기화 정각(17시) 이중 초기화 경합 및 일반 모드 재개 차단 수정 (2026-11-26)

## 1. 문제 원인
1. **확장 페이지 초기화 이중 발사 (Race Condition)**:
   - 다음 화 자동 이동 시 [`extension/src/content.ts`](../extension/src/content.ts) 상단(`checkAutoTranslateNextTrigger`, 500ms 타이머)과 하단(`init()` 끝부분 `hasUntranslatedParagraphs()`) 두 곳에서 `translateAllPTags(false)`가 호출되었음.
   - 평소에는 1차 `POST /translate`가 Gemini API 응답 대기로 7~10초가 걸려 `isTranslatingInProgress` 가드에 의해 2차 호출이 무시되었으나, 오후 5시 정각 직후 서버가 1ms 만에 `503 초기화 시간 중지`를 반환하면 1차가 즉시 종료되며 `isTranslatingInProgress = false`가 해제되고 1초 뒤 2차 호출이 통과함.
2. **일반 모드(쾌속 OFF) 정각 중단 플래그 누락**:
   - [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts)의 `abortTurboMode('초기화 시간 도달')`가 `state.isTranslationCancelled = true`만 설정하고 `state.turboAbortedOnLoad = true`는 설정하지 않았음.
   - `content.ts` 하단 진입부는 `state.turboAbortedOnLoad`와 `state.isTurboMode`만 검사해 일반 모드 상태에서 1차 503 중단을 맞은 뒤 2차 호출이 `state.isTranslationCancelled = false`로 덮어쓰며 재개됨.
3. **서버 `_QuotaStopState`의 1회성 무장 해제**:
   - [`server/routers/translation.py`](../server/routers/translation.py)의 `_QuotaStopState.check_and_update`가 최초 1건에 `503`을 반환한 즉시 `_armed = False`로 무장을 해제해, 1초 뒤 동일 회차 URL로 들어온 2차 이중 초기화 요청을 차단하지 못함.

---

## 2. 수정 내역
1. **크롬 확장 단일 진입점 통합 & 일반 모드 정각 차단 ([`extension/src/core/turbo.ts`](../extension/src/core/turbo.ts), [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts), [`extension/src/ui/key_nav.ts`](../extension/src/ui/key_nav.ts), [`extension/src/content.ts`](../extension/src/content.ts))**:
   - `turbo.ts`에 `shouldBlockAutoTranslationOnInit()` 판별 헬퍼를 신설하여 `turboAbortedOnLoad || isTranslationCancelled`이면 일반 모드에서도 자동 번역을 차단.
   - `page_translator.ts`의 `abortTurboMode('초기화 시간 도달')`에서 `state.turboAbortedOnLoad = true`를 설정하고, 수동 재번역(`startFullRetranslation`, `isRetranslation=true`) 진입 시에만 해제하도록 보강.
   - `key_nav.ts`에 `consumeAutoTranslateNextFlag()`를 추가하고, `content.ts`의 조기 `checkAutoTranslateNextTrigger` 타이머를 제거해 초기화 완료 후 단일 진입점에서만 `translateAllPTags(false)`를 1회 실행하도록 통합.
2. **서버 정각 중단 직후 동일 URL 버스트 재요청 방어 ([`server/routers/translation.py`](../server/routers/translation.py))**:
   - `_QuotaStopState.check_and_update(now, next_reset_dt, url="")`에 `BURST_GUARD_SECONDS = 3` 가드를 추가하여 정각 503 발동 직후 3초 이내 동일 URL로 유입되는 이중 요청을 연속 `503`으로 차단(5초 뒤 신데렐라 새로고침 복구 및 타 URL 요청은 정상 통과).
   - `translate_texts()`에서 `clean_url` 정규화를 `_stop_state.check_and_update(..., url=clean_url)` 직전으로 이동.
3. **미분류 보관함 시간 기준 부분 폴더 귀속 지원 ([`server/routers/unclassified.py`](../server/routers/unclassified.py))**:
   - `AssignFolderRequest`에 선택 필드 `max_timestamp: Optional[int] = None`을 추가하여 특정 시각 이전 미분류 단락만 지정 폴더로 이동하고 잔여 미분류가 남아있을 경우 `custom_folder_name` 예약을 유지하도록 보강.
4. **회귀 테스트 추가 ([`extension/tests/core.test.ts`](../extension/tests/core.test.ts), [`tests/test_quota_reset_guard.py`](../tests/test_quota_reset_guard.py))**:
   - `shouldBlockAutoTranslationOnInit` 단위 테스트 및 `content.ts`/`page_translator.ts` 단일 진입점·플래그 고정 소스 회귀 테스트 추가.
   - `test_quota_stop_state_same_url_burst_guard` 및 `test_assign_unclassified_novel_folder_max_timestamp_isolation` 테스트 추가.

---

## 3. 검증 결과
- `.\venv\Scripts\python.exe -m pytest tests/test_quota_reset_guard.py -v`: **8/8 PASS**
- `cmd /c "cd extension && npm run typecheck && npm run build && npm test"`:
  - `tsc --noEmit`: 오류 0건
  - `node build.js`: `content.js` (`333.5kb`) 정상 번들링
  - `node --experimental-strip-types --test tests/core.test.ts`: **34/34 PASS**
