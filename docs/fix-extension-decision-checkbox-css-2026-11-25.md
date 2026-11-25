# 크롬 확장 사이드바 체크박스 호스트 CSS 간섭 차단 및 실시간 보조 토글 동기화 (2026-11-25)

## 1. 문제 원인
1. **체크박스 시각 무력화 (`kakuyomu.jp` 등 호스트 사이트 전역 CSS 충돌)**:
   - 카쿠요무 전역 스타일(`kakuyomu.css`)의 `input, textarea { -webkit-appearance: none; border: 2px solid var(--ccc); background: var(--fff); }` 및 `input:focus { border-color: var(--dc-blue); }` 규칙이 확장 사이드바 내부의 네이티브 `<input type="checkbox">`까지 덮어썼음.
   - [`extension/content.css`](../extension/content.css)에서 `accent-color`만 지정하고 `appearance`를 방어하지 않아, `#sidebar-realtime-decisions-toggle`(`🤖 AI 실시간 보조`)과 `#sidebar-skip-nonstory-toggle`(`⏭️ 공지 화 스킵`)이 기본값 `checked = true` 상태임에도 체크 표시(✓)가 보이지 않는 빈 네모로 렌더링되었고, 클릭으로 포커스가 머문 쪽 1개만 파란 테두리가 표시되어 라디오 버튼처럼 둘 중 하나만 선택되는 것처럼 보이는 UI 착시가 발생함.
2. **토글 UI 상태 동기화 분산**:
   - [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts) `loadTurboModeState()`가 체크박스 `.checked`/`.disabled`만 갱신하고 `.is-disabled`·`.is-checked` 래퍼 클래스를 갱신하지 않았으며, [`extension/src/content.ts`](../extension/src/content.ts) `chrome.storage.onChanged`에 실시간 보조 토글 키 동기화가 빠져 있었음.

---

## 2. 수정 내역
1. **방탄 커스텀 체크박스 CSS (`extension/content.css`)**:
   - `.sidebar-decision-bar`에 `flex-shrink: 0 !important;` 추가, `.decision-opt-label`을 `.is-checked` / `.is-disabled` 필(pill) 상태로 구분.
   - `.decision-opt-label input[type="checkbox"]` 및 `.sep-checkbox-label input[type="checkbox"]`에 `appearance: none !important; -webkit-appearance: none !important;`, 고정 크기(`15px × 15px`), `padding: 0 !important; margin: 0 !important;`, `:focus` 테두리 덮어쓰기 차단(`outline: none !important`), `:focus-visible` 링, `:checked` 배경색 및 `:checked::after` 순수 CSS 체크마크(✓) 구현.
   - `.turbo-switch input`에 `padding: 0 !important; border: none !important; margin: 0 !important;` 보강.
2. **토글 UI 동기화 단일화 & 멀티탭 동기화**:
   - [`extension/src/ui/sidebar.ts`](../extension/src/ui/sidebar.ts): `#sidebar-realtime-decisions-wrap` ID 부여 및 `syncDecisionToggleUI()` export 추가(체크박스 상태와 `.is-checked`/`.is-disabled` 클래스 일괄 동기화).
   - [`extension/src/core/page_translator.ts`](../extension/src/core/page_translator.ts): `loadTurboModeState()`에서 중복 DOM 조작 대신 `syncDecisionToggleUI()` 호출로 통일.
   - [`extension/src/content.ts`](../extension/src/content.ts): `chrome.storage.onChanged`에 `lanovel_realtime_decisions`, `lanovel_skip_nonstory_episode` 변경 감지 및 `syncDecisionToggleUI()` 반영 추가.
3. **회귀 테스트 추가 (`extension/tests/core.test.ts`)**:
   - `css: decision and separator checkboxes isolate host site input/focus overrides` 테스트 추가.

---

## 3. 검증 결과
- `cd c:\LANOVEL\extension && npm run typecheck` → 오류 0건 통과
- `cd c:\LANOVEL\extension && npm run build` → `content.js`, `background.js` 정상 번들링
- `cd c:\LANOVEL\extension && npm test` → **32/32 PASS**
