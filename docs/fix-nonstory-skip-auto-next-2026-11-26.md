# 공지 화 스킵(B-8) 시 쾌속모드 무관 즉시 다음 화 이동 및 중복 사전검수 차단 (2026-11-26)

## 1. 문제 원인
1. **쾌속모드 ON 조건 오적용**:
   - [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts)의 `if (pre.skip_episode)` 분기에서 원격 목록 작업 탭이 아닐 경우 `if (state.isTurboMode)` 내부에서만 `findNextEpisodeLink()`로 다음 페이지 이동을 수행하도록 제한되어 있었음.
   - 일반 번역 완료 경로와 달리 쾌속모드 OFF 상태에서는 공지·홍보 회차 스킵 판정(`skip_episode: true`)이 내려져도 다음 페이지로 넘어가지 않고 멈춤.
2. **스킵 이동 대기 중 중복 `realtime_precheck` 호출 가능성**:
   - 이동 타이머(기존 `1600ms`) 대기 중 `translateAllPTags`가 다시 호출될 경우 `isTranslatingInProgress`가 이미 해제되어 동일한 공지 회차에 대해 `/api/decisions/realtime/precheck`가 한 번 더 호출될 수 있었음.

---

## 2. 수정 내역
1. **쾌속모드 무관 자동 다음 화 이동 ([`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts), [`extension/src/core/filters.ts`](../extension/src/core/filters.ts))**:
   - 순수 판별 헬퍼 `shouldAutoAdvanceOnNonStorySkip(isReviewMode, isCancelled)`를 [`extension/src/core/filters.ts`](../extension/src/core/filters.ts)에 추가(`!isReviewMode && !isCancelled`).
   - `if (pre.skip_episode)` 분기에서 `if (state.isTurboMode)` 제약을 제거하고, 검수/중지 상태가 아니면 쾌속모드 ON/OFF와 무관하게 `prepScraper.findNextEpisodeLink()`를 탐색(미발견 시 `300ms` 후 1회 재탐색)하여 `1.2초` 뒤 다음 페이지로 자동 이동(`lanovel_auto_translate_next = '1'`)하도록 수정.
   - 다음 화 링크가 없을 때는 연속 번역 종료(`reportNovelFinished('마지막 화 (공지 스킵)')`) 처리.
2. **이동 예약 중 중복 실행 차단 (`isNonStorySkipNavigating`)**:
   - 공지 스킵으로 다음 화 이동이 예약되면 `isNonStorySkipNavigating = true`를 설정해 일반 재진입 `translateAllPTags(false)` 호출의 중복 `realtime_precheck`를 차단(`isRetranslation === true`이거나 사용자 중지 취소 시 해제).
3. **회귀 테스트 추가 ([`extension/tests/core.test.ts`](../extension/tests/core.test.ts))**:
   - `page_translator: non-story skip advances to next episode regardless of turbo mode` 테스트 추가(판별 헬퍼 단위 검증 + `if (pre.skip_episode)` 분기 내 `state.isTurboMode` 종속 금지 소스 검증).

---

## 3. 검증 결과
- `cmd /c "cd /d c:\LANOVEL\extension && npm run typecheck && npm run build && npm test"`
  - `tsc --noEmit`: 오류 0건
  - `node build.js`: `content.js` (`333.1kb`) 정상 번들링
  - `node --experimental-strip-types --test tests/core.test.ts`: **33/33 PASS**
