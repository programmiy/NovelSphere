# 다중 구분선 회차에서 본문 중간 첫 번째 구분선 및 후반부 본문 오제외 버그 수정 (2026-12-01)

## 1. 문제 원인
1. **다중 구분선 시 `else` 분기에서 첫 번째 구분선(`firstHit`)을 하단 경계로 오선택 ([`extension/src/core/separators.ts`](../extension/src/core/separators.ts), [`server/services/separator_service.py`](../server/services/separator_service.py))**:
   - 카쿠요무 제758話(`https://kakuyomu.jp/works/16817330665625262475/episodes/822139839934609383`)처럼 본문 중간 장면 전환 구분선(`p66`, `――――――――――――`, idx=46/91)과 하단 홍보/후기 구분선(`p116`, `――――――――――`, idx=83/91)이 함께 존재하고, 첫 번째 구분선이 상단 머리말 범위(`<= maxPrefaceCount`, 최대 15문단/20%) 밖일 때 `else` 분기로 진입함.
   - 이때 `separatorHits`에 하단 구분선이 별도로 존재함에도 `separatorHits[0]`(`firstHit`, `p66`)을 `bottomSeparator`로 고정해 첫 번째 구분선부터 회차 끝까지 본문 후반부 전체가 후기로 오인·제외되었음.
2. **기존 번역 자동 제외 시 DOM 보존 문단 폴백 재차단 버그 ([`extension/src/ui/separator_panel.ts`](../extension/src/ui/separator_panel.ts))**:
   - `checkAndExcludeSeparatorTranslations()`에서 `t.pid`가 `validParagraphs` 안에 존재해 `analyzeSeparatorSections()`가 이미 보존 판정을 내린 문단임에도 `excludedPidMap.has(t.pid)`가 `false`이면 `else if (t.original)`로 `checkSeparatorMatch()`를 재실행해 첫 번째 구분선(`p66`)마저 `/translations/exclude`로 제외했음.
   - 또한 DOM 원문 추출에 `p.innerHTML`을 직접 사용해 번역문이 이미 적용된 상태의 `dataset.lanovelOriginalHtml` 원문을 정확히 반영하지 못했음.
3. **복합/연속 다중 구분선 회귀 방지 필요**:
   - 실제 DB 다중 매칭 회차 전수 조사 결과, 하단 후기 영역 내부에 `――――` + `あとがき`가 연달아 배치(`gap <= 2`)되거나 `あとがき`·안내 문구가 반복 등장하는 사례가 있어 단순 `lastHit` 고정 시 기존 작품 후기가 누락될 위험이 확인됨.

---

## 2. 수정 내역
1. **크롬 확장 상/하단 다중 구분선 경계 판별 고도화 ([`extension/src/core/separators.ts`](../extension/src/core/separators.ts))**:
   - `isSymbolOnlySeparator()` 및 `selectBottomSeparatorHit()` 추가:
     - 단어 문자 정규식(`SEPARATOR_WORD_CHAR_RE`)에서 가타카나 장음(`ー`, `\u30fc`)과 가운뎃점(`・`, `\u30fb`)을 제외해 `ーーー`·`・・・`·`――――――――――` 등을 순수 기호 구분선으로 정확히 판별.
     - 하단 후보 중 텍스트/키워드 구분선이 있으면 첫 텍스트 구분선을 우선 기준으로 삼고 직전(`gap <= 2`) 장식 기호 구분선을 함께 흡수해 `――――` + `あとがき` 복합 후기를 보존 없이 제외.
     - 모든 후보가 순수 기호 구분선이면 본문 중간 장면 전환선은 보존하고 마지막 구분선(문단 거리 `=== 1` 연속 장식선 포함)만 하단 후기 경계로 채택.
   - `analyzeSeparatorSections()` 상단 분기에서도 연속 상단 순수 기호 구분선(`gap === 1`, 상단 범위 내)을 흡수한 뒤 잔여 후보에 `selectBottomSeparatorHit()` 적용.
   - `checkSeparatorMatch()`에 파이프 루비(`｜단어《루비》`) 제거 폴백을 백엔드와 1:1 동일하게 추가.
2. **크롬 확장 기존 번역 제외 폴백 가드 & 원문 추출 정교화 ([`extension/src/ui/separator_panel.ts`](../extension/src/ui/separator_panel.ts))**:
   - `checkAndExcludeSeparatorTranslations()`가 `extractParagraphTextWithRuby(p)`로 원문을 추출하도록 개선하고, `validPidSet`에 없는 고아/레거시 레코드(`!t.pid || !validPidSet.has(t.pid)`)에만 `checkSeparatorMatch()` 폴백을 제한.
3. **백엔드 소급 제외 서비스 1:1 동기화 ([`server/services/separator_service.py`](../server/services/separator_service.py))**:
   - `is_symbol_only_separator()` 및 `_select_bottom_separator_hit()`을 추가하고 `analyze_separator_sections_rows()`를 확장 `analyzeSeparatorSections()`와 1:1 동일한 경계 판별 로직으로 동기화.
4. **단위·통합 테스트 보강 & 확장 번들 재빌드**:
   - [`extension/tests/core.test.ts`](../extension/tests/core.test.ts): 제보 사례(`p66`+`p116`), 순수 기호 3개, 하단 기호+인접 `あとがき`, 중간+하단 기호+`あとがき`, 상단 연속 기호+하단 복합, 하단 연속 기호 2줄, `isSymbolOnlySeparator`·파이프 루비 매칭 검증 추가.
   - [`tests/test_separators.py`](../tests/test_separators.py): `test_multi_divider_preserves_mid_body_scene_breaks_and_excludes_only_afterword` 추가(격리 DB `POST /api/separators` 통합 검증 + 복합 패턴 검증).
   - [`extension/content.js`](../extension/content.js) 및 [`extension/content.js.map`](../extension/content.js.map) 재빌드 완료.

---

## 3. 검증 결과
- `Set-Location c:\LANOVEL\extension; npm run typecheck; npm test; npm run build`:
  - `tsc --noEmit`: **오류 0건**
  - `node --experimental-strip-types --test tests/core.test.ts`: **35/35 PASS**
  - `node build.js`: `content.js` (`335.5kb`), `background.js` (`25.7kb`) 및 소스맵 정상 빌드
- `.\venv\Scripts\pytest.exe tests/test_separators.py tests/test_decisions.py -k "separator"`: **6/6 PASS** (`test_separators.py` 4/4 + `test_decisions.py` 구분선 2/2)
