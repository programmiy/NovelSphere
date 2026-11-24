# 전 화면 글자 상단 루비(`<ruby><rt>`) 및 방점(傍点) 출판 스타일 렌더링 통합 (2026-11-19)

> **작업 일자**: 2026-11-19  
> **작업 범위**: 렌더링 계층 전 화면 (웹 뷰어 `/viewer`, 디시전 허브 `/decisions`, 번역 관리 `/admin`, 크롬 확장 `extension/`, Flutter 모바일 앱 `mobile_app/`) + 백엔드 한글 루비 괄호 자동 변환·HTML 방점 수집/추출 (`decision_web_inspector.py`, `collector_service.py`, `decision_modules.py`) + 서비스 워커 캐시 갱신 (`service-worker.js`)  

---

## 1. 공통 루비·방점·후리가나 파싱 규격 (한글·일본어·HTML 통합 지원)

모든 웹 프론트, 크롬 확장, Flutter 모바일 뷰어·디시전 화면에 동일한 **6대 패턴 파서**를 적용해, 단순 괄호(`단어(루비)`, 일본어 `漢字（かんじ）`)와 다중 방점(`단어(・・・)`, `처(·)리(·)`, `《・・・》`)을 **글자 상단 첨자 루비(`<ruby><rt>`) 및 방점(`.novel-bouten`)**으로 렌더링하도록 통일했습니다.

1. **방점(傍点)**: 단일 방점·다중 점 묶음·순수 점 루비 통합 처리  
   - **단일 글자 방점**: `글(・)`·`글（・）` 및 가운뎃점/장식점 변형(`[・·•丶﹅]`, 예: `처(·)리(·)`) 연속 블록.
   - **다중 점 묶음 방점**: `단어(・・・)`·`제1왕자(・・・・)`·`かつてのはるき（・・・）` 및 대괄호 베이스(`【サンタクロース】（・・・・・・・・・）`)를 공백·어절 기준으로 분해해 각 글자 상단 방점으로 변환.
   - **순수 점 루비 방점**: `《・・・・》`, `｜구절《・・・》`, `<ruby>원문<rt>・・・</rt></ruby>`처럼 루비 영역이 방점 문자로만 이뤄진 경우에도 작은 점 텍스트가 아니라 정식 방점(`.novel-bouten` / `NovelSpanType.bouten`)으로 렌더링 (웹 CSS `text-emphasis: filled dot` + `font-style: normal`, Flutter `Column`).
2. **파이프 명시 다중 어절·대괄호 루비**: `|베이스 텍스트《루비》` 또는 `｜베이스 텍스트《루비》`  
   - 띄어쓰기가 포함된 한글 구절(예: `｜성감 전이《컷＆페이스트》`, `|약속된 승리의 검《엑스칼리버》`), 공백 없는 일본어 문장 내부 루비(예: `彼女は|超電磁砲《レールガン》を放った`) 및 **대괄호·꺽쇠·소괄호 포함 스킬/명칭 베이스(`｜【過剰回復】《エクセシブ・ヒール》`, `｜【과잉 회복】《엑세시브 힐》`, `｜[과잉 회복]《엑세시브 힐》`, `｜【魂喰い《ソールイーター》`)** 지원 (`【...｜...】` 상태창 파이프 비오탐 유지). `<rp>｜</rp>` 보존.
3. **파이프 없는 무공백 부착 루비 (`단어《루비》`, `【단어】《루비》`, `[명사]의 [명사]《루비》`)**:  
   - 한글·영문/숫자(전각 포함 `ＧＪ《グッジョブ》`)·중점(`·`/`・`) 복합어·대괄호(`【付与】《エンチャント》`, `[부여]《인챈트》`)·소유격 복합명사(`(?:[가-힣]{1,10}의[ \t]+)?`, 예: `일루화의 꿀《녹턴 넥타》`) 지원.
   - `_isLikelyNonRubyAnglePrefix` / `isLikelyNonRubyAnglePrefix` 가드(대괄호 래핑 32자 / 일반 16자 초과 또는 `에서의/에게서/으로부터/로부터/한테서/까지도/까지는/부터는/이라고/이라는/라며/라고` 조사 어미)로 일반 겹화살괄호 오탐 방지.
   - `ruby_paren_audit`의 `angle_not_ruby_fix` 규약과 일관되게, 파이프 없이 `《` 앞에 공백이 있는 `단어 《내용》`(예: `성녀의 《비밀》`, `고유 스킬 《능력 대여》`, `그녀는 《성공 보수》`)은 일반 겹화살괄호로 보존.
4. **일본어 한자 + 가나 후리가나 괄호 (`漢字（かんじ）` / `【漢字】（かんじ）` / `漢字(かんじ)`)**:  
   - 기존 크롤러가 `<ruby>`에서 변환해 DB `translations.original`에 저장된 일본어 후리가나 괄호(`幾何学（きかがく）`, `一宵華の蜜（ノクターン・ネクター）`, `金剛寺(こんごうじ)`) 및 **대괄호·중점 스킬/기술명 후리가나(`【過剰回復】（エクセシブ・ヒール）`, `【過剰回復・竜角】（エクセシブ・ドラゴンホーン）`)**를 자동 인식해 `<ruby class="novel-ruby">` 상단 루비로 렌더링(베이스 한자 1자 이상 및 괄호 내부 히라가나/가타카나 1자 이상 포함 검증으로 일반 주석 괄호 제외).
5. **인라인 HTML `<ruby>` 태그**: `<ruby>베이스<rp>(</rp><rt>루비</rt><rp>)</rp></ruby>`  
   - 모든 텍스트는 이스케이프 처리해 XSS를 차단하면서 `<ruby><rt>`로 안전 변환.
6. **웹 `<rp>` 원문 마크업 보존**:  
   - `<rp>` 태그 + `display: none` CSS를 조합하여 화면에는 상단 루비/방점만 표시하고 `element.textContent` 조회·복사·편집 시 원문 마크업이 소실되지 않도록 보장.

---

## 1-1. 한글 루비 시인성(크기·선명도·폰트 렌더링) 개선

- **웹 CSS (`viewer.css`, `decisions.html`, `admin.css`, `extension/content.css`)**:
  - `.novel-ruby`에 `font-style: normal` 추가(`.original-text` 이탤릭 상속에 의한 작은 한글 루비 획 뭉개짐 방지).
  - `.novel-ruby rt`를 산세리프 고딕 패밀리(`'Pretendard', 'Noto Sans KR', 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif`), `font-size: max(0.68em, 11.5px)` (`/decisions`는 `max(0.70em, 11.5px)`), `font-weight: 600`(`700`), `letter-spacing: 0.02em`, `opacity: 0.98~1`, `-webkit-font-smoothing: antialiased`, `text-rendering: optimizeLegibility`로 상향해 8px대 흐림 현상 제거.
  - `viewer.css` `.original-text` `line-height`를 `2.05`로 확대해 상단 루비 간격 확보.
- **Flutter 모바일 앱 (`mobile_app/lib/ui/viewer/novel_ruby_text.dart`)**:
  - `rubyFontSize`를 `(baseFontSize * 0.65).clamp(11.5, 22.0)`로, `boutenFontSize`를 `(baseFontSize * 0.60).clamp(10.5, 22.0)`로 상향.
  - 상단 루비 `Text` 스타일을 `FontWeight.w600`, `FontStyle.normal`, `withOpacity(0.95)`, `height: 1.1`, `letterSpacing: 0.2`로 보강.

---

## 2. 플랫폼별 세부 구현 내역

### 2-1. 백엔드 한글 루비 괄호 자동 변환 & HTML 방점 추출 (`decision_web_inspector.py`, `collector_service.py`, `decision_modules.py`)
- `server/services/decision_web_inspector.py`:
  - 공용 `PIPE_RUBY_TOKEN_RE`, `_BRACKET_INNER_PAREN_RE`, `ATTACHED_PAREN_TOKEN_RE`, `UNPIPED_ANGLE_TOKEN_RE`, `BOUTEN_TOKEN_RE` 및 `suggest_ruby_paren_rewrite()`를 정의해 소유격 복합명사(`[가-힣]{1,10}의\s+...`), **대괄호 외곽(`【과잉 회복】(엑세시브 힐)`, `[과잉 회복](엑세시브 힐)`)**, **대괄호 내부 다중 어절(`【과잉 회복(엑세시브 힐)】` → `【｜과잉 회복《엑세시브 힐》】`)**, **중점 복합어(`과잉 회복·용각(엑세시브 드래곤혼)`)**, **비조사 2음절 복합어(`과잉 회복(엑세시브 힐)` → `｜과잉 회복《엑세시브 힐》`)**를 정확히 변환 (`decision_modules.py`에서도 동일 헬퍼 import).
  - `_EMPHASIS_DOT_RE`에 `·•﹅` 변형을 추가하고 `_extract_ruby_and_emphasis_from_node`에서 `em/span.emphasisDots`와 dot 개수가 베이스 글자 수와 다른 `<ruby><rt>・・・・・</rt></ruby>`까지 모두 `ch(・)` 방점 표기로 추출 (`clone_marked_root` 포함).
  - `parse_episode_web_features` 및 `inspect_original_episode_web`의 `web_ruby_audit` payload에 `suggested_translated` 필드 저장.
- `server/services/collector_service.py`:
  - `_COLLECTOR_EMPHASIS_DOT_RE`에 `·•﹅` 추가 및 `_extract_node_text_with_ruby`에서 `em.emphasisDots`, `span.emphasisDots`, `em[class*='emphasis']`와 길이 불일치 `<ruby>` 방점을 `ch(・)`로 보존 추출.
- `server/services/decision_modules.py`:
  - `apply_evaluation_record`의 `web_ruby_audit` 및 `ruby_paren_audit` 분기에서 `edited_translated` 미지정 시 `payload.get("suggested_translated")`보다 최신 `_suggest_ruby_paren_rewrite()` 계산 결과를 우선 반영해 구형 DB 평가 항목도 최신 대괄호·복합어 치환 규칙으로 즉시 교정.

### 2-2. 웹 서재 뷰어 (`/viewer`) 및 Service Worker
- `server/static/viewer.js`: `renderNovelRubyHtml`에 대괄호·중점·전각 영숫자·일본어 `【한자】（가나）` 한자 검증을 통합해 `｜【過剰回復】《エクセシブ・ヒール》`, `｜【과잉 회복】《엑세시브 힐》`, `【付与】《エンチャント》`, `【過剰回復】（エクセシブ・ヒール）`, `｜【魂喰い《ソールイーター》` 및 방점 6대 패턴을 완전 지원 (`【...｜...】` 상태창 파이프 비오탐 가드 포함).
- `server/static/viewer.css`: `.novel-ruby rp, .novel-bouten rp { display: none; }`, `.novel-bouten { font-style: normal; ... }`, `.original-text` `line-height: 2.05`, 한글 시인성 개선 `.novel-ruby rt` 스타일 보강.
- `server/templates/viewer.html`: 에셋 캐시 버스팅 (`viewer.css?v=3.8`, `viewer.js?v=3.7`).
- `server/static/service-worker.js`: `CACHE_NAME`을 `lanovel-cache-v7-__GIT_HASH__`로 범프.

### 2-3. 디시전 허브 웹 (`/decisions`)
- `server/templates/decisions.html`:
  - `.novel-ruby`, `.novel-ruby rp`, `.novel-ruby rt`(`max(0.70em, 11.5px)`, Pretendard/Noto Sans KR 산세리프), `.novel-bouten`(`font-style: normal` 포함), `.ruby-insert-chip` CSS 적용.
  - `_BOUTEN_PURE_RE`, `_splitGroupedBoutenBase`, `_toCharBoutenMarkup` 추가 및 `renderNovelRubyHtml` 대괄호·중점·전각·일본어 `【한자】（가나）`·방점 6대 패턴 확장, `convertKoParenToRubyPipe` 대괄호 내/외곽·중점·2음절 복합어 변환 고도화.
  - `web_ruby_audit` 및 `ruby_paren_audit` 집중 카드: `getDraft`에서 구형 `p.suggested_translated`가 있어도 최신 `convertKoParenToRubyPipe` 결과를 우선 적용해 `【과잉 회복(엑세시브 힐)】`·`[과잉 회복](엑세시브 힐)` 등 즉시 정상 프리뷰, `[🔤 한글 괄호() → ｜단어《루비》 자동변환]` / `[↩️ 기존 번역 복원]` 버튼, 상단 루비 칩 클릭 삽입(`insertRubyMarkup`), 실시간 상단 루비 미리보기(`#rubyPreview-...`).
  - `web_page_audit` 집중 카드 및 `renderWebInspectReport`: `emphasis_pids` 방점 배지 및 상단 루비/방점 렌더링(`renderNovelRubyHtml`) 지원.
  - `setRubyParenVerdict`의 `ruby_add_pipe`/`angle_not_ruby_fix`도 대괄호·중점·전각 베이스를 지원하도록 통일.

### 2-4. 번역 관리 페이지 (`/admin`)
- `server/static/admin.css`: `.original-text`·`.translated-text` `line-height: 1.95` 상향, `.novel-bouten { font-style: normal; }`, 고가독성 `.novel-ruby rt`(`max(0.68em, 11.5px)`) 스타일 적용 (`admin.html` `admin.css?v=4.2`, `admin-main.js?v=5.7`, `admin-main.js`/`admin-drawer.js`/`admin-find-replace.js` 내 `admin-tree.js?v=5.6` 캐시 버스팅).
- `server/static/admin/admin-tree.js`: 대괄호·중점·전각·방점·일본어 `【한자】（가나）` 6대 패턴 `renderNovelRubyHtml` 구현·export, 문단 행 `.original-text`/`.translated-text` 및 단건 AI 재번역 결과에 상단 루비·방점 렌더링 적용.
- `server/static/admin/admin-main.js` & `admin-drawer.js`: `contenteditable` `.translated-text`의 `focusin` 시 마크업 편집을 위해 평문 펼침(`el.textContent = el.textContent`), `focusout` 시 상단 루비 재렌더링(`renderNovelRubyHtml`) 적용.
- `server/static/admin/admin-find-replace.js`: 전역 찾아바꾸기 후 DOM 갱신 시 `renderNovelRubyHtml` 유지.

### 2-5. 크롬 확장 프로그램 (`extension/`)
- `extension/src/core/ruby_renderer.ts` (신규): `escapeHtml`, 대괄호·중점·전각·방점·일본어 `【한자】（가나）` 6대 패턴 `renderNovelRubyHtml` 공통 모듈 생성.
- `extension/src/core/filters.ts`: `EMPHASIS_DOT_ONLY_RE` 및 `extractRubyMarkedTextFromHtml`에서 `<em/span class="*emphasis*">`와 글자 수가 다른 `<ruby><rt>・・・・・</rt></ruby>` → `ch(・)` 방점 추출 지원.
- `extension/content.css`: `#translation-table .original-text`/`.translated-text` `line-height: 1.85 !important`, `.novel-bouten { font-style: normal !important; }`, 고가독성 `.novel-ruby rt` (`max(0.68em, 11.5px) !important`, `!important` 스타일로 원본 사이트 CSS 차단).
- `extension/src/core/dom_applier.ts` & `extension/src/ui/sidebar.ts`: 본문 및 사이드바 테이블 상단 루비·방점 렌더링·`focus`/`blur` 편집 복원.
- `extension/tests/core.test.ts`: 6대 패턴, 대괄호·중점·전각(`｜【過剰回復】《エクセシブ・ヒール》`, `｜【과잉 회복】《엑세시브 힐》`, `【過剰回復】（エクセシブ・ヒール）`, `ＧＪ《グッジョブ》`), 상태창 파이프(`【대상：카스가노 유이｜성욕치：96 / 100】`) 비오탐, 공백 분리 `《》` 보존, 다중 방점·`<em class="emphasisDots">`·`<ruby>` 방점 단위 테스트 추가.

### 2-6. Flutter 모바일 앱 (`mobile_app/`)
- `mobile_app/lib/ui/viewer/novel_ruby_text.dart`:
  - `NovelRubyParser` 6대 패턴 통합(대괄호·중점·전각 영숫자·일본어 `【한자】（가나）` 한자 검증·방점 `[・·•丶﹅]`/묶음/순수점 `《・・・》`·소유격 복합명사 포함) 및 `NovelRubyText` 한글 시인성 상향 (`0.65x`, `clamp(11.5, 22.0)`, `FontWeight.w600`, `FontStyle.normal`, `letterSpacing: 0.2`), `maxLines`/`overflow` 지원.
  - **베이스라인 수평 정렬 교정 (`IgnoreBaseline` + `PlaceholderAlignment.baseline`)**: 기존 `PlaceholderAlignment.middle` 사용 시 루비 포함 `Column`의 중앙이 본문 중앙에 맞춰져 본문 단어가 주변 문장보다 내려앉던 문제를 해결하기 위해 `WidgetSpan`을 `PlaceholderAlignment.baseline` / `baseline: TextBaseline.alphabetic`으로 전환하고 상단 루비·방점 `Text`를 `IgnoreBaseline`으로 감싸며 하단 본문 `Text`에 `height: 1.0`을 적용해 주변 문장과 알파벳 베이스라인을 수평 정렬.
- `mobile_app/lib/ui/viewer/reader_screen.dart`: 인라인 원문 대역 블록 및 문장 액션 시트의 번역문/원문에 `NovelRubyText` 적용.
- `mobile_app/lib/ui/decisions/decisions_hub_screen.dart`: `_convertKoParenToRubyPipe` 대괄호 내/외곽·중점·2음절 복합어 변환 고도화 + `_ensureDraft` 최신 변환 우선 반영 + `_toCharBoutenMarkup` + `web_ruby_audit`/`ruby_paren_audit`/`web_page_audit` 실시간 미리보기 및 `emphasis_pids` 상단 루비/방점(`NovelRubyText`) 적용.
- `mobile_app/test/ruby_parser_test.dart`: 대괄호·중점·전각(`｜【過剰回復】《エクセシブ・ヒール》`, `｜【과잉 회복】《엑세시브 힐》`, `【過剰回復】（エクセシブ・ヒール）`), 상태창 파이프 비오탐, 다중 방점 묶음·`·`·`《・・・》`, 공백 분리 `《》` 보존 및 `NovelRubyText` 베이스라인 수평 정렬 위젯 테스트 추가.

---

## 3. 검증 결과

1. **백엔드 (`pytest` & `ruff`)**:
   - `pytest tests/test_decisions.py -k "ruby or web_inspector" -v`: **4 passed** (`14 deselected in 12.56s` — `test_web_inspector_illustrations_ruby_pids_and_apply_undo`, `test_ruby_paren_audit_and_module_reset_and_undo`, `test_realtime_precheck_and_postcheck_and_collector_ruby`, `test_web_inspector_and_sweep_one_time_safety_split_and_defer_to_next`; 대괄호 내/외곽·중점·2음절 복합어 `suggest_ruby_paren_rewrite` 및 `em.emphasisDots`·길이 불일치 `<ruby><rt>・・・・・</rt></ruby>` 수집·추출 포함).
   - `ruff check server/services/collector_service.py server/services/decision_web_inspector.py server/services/decision_modules.py tests/test_decisions.py`: **`All checks passed!`**.
2. **웹 JS 검증 (`Node`)**:
   - `viewer.js`, `admin-tree.js`, `decisions.html` 추출 단위 검증: `｜【過剰回復】《エクセシブ・ヒール》`, `｜【과잉 회복】《엑세시브 힐》`, `｜[과잉 회복]《엑세시브 힐》`, `【付与】《エンチャント》`, `【過剰回復】（エクセシブ・ヒール）`, 상태창 `【대상：카스가노 유이｜성욕치：96 / 100】` 비오탐 및 `convertKoParenToRubyPipe` 전건 통과.
3. **크롬 확장 (`c:\LANOVEL\extension`)**:
   - `npm run typecheck`: 에러 0건 통과.
   - `npm test`: **31개 테스트 전건 통과** (대괄호·중점·전각·상태창 비오탐·방점 묶음·`·`·`《・・・》`·`<em class="emphasisDots">`·`<ruby>` 방점 테스트 포함).
   - `npm run build`: `content.js` (329.3kb), `background.js` (25.5kb) 번들 생성 완료.
4. **Flutter 모바일 앱 (`c:\LANOVEL\mobile_app`)**:
   - `flutter test test/ruby_parser_test.dart test/decisions_hub_test.dart`: **12개 테스트 전건 통과** (`ruby_parser_test.dart` 8개 + `decisions_hub_test.dart` 4개; 대괄호·중점·전각·상태창 비오탐·다중 방점·`NovelRubyText` 베이스라인 정렬 위젯 테스트 포함).
   - `flutter analyze`: **`No issues found!`**.
   - Android 릴리즈 APK 빌드 (`bump_and_build.py`): `v1.8.8+2026111905` 빌드 및 OTA 동기화 완료 (`mobile_app/build/app/outputs/flutter-apk/app-release.apk`, `server/static/lanovel-reader-release.apk`, `28,057,454 bytes` / `26.76 MB`, `2026-11-19 18:08:39`).
