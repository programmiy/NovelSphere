# LitRPG 상태창·감정 HUD 렌더러 & 스탯 Diff + #4 Runway 설계서 (2026-12-08)

## 1. 작업 개요
- **#4 소멸 쿼터 자동 태우기 (Runway 예측 프리페처)**: 이번 작업에서는 구현하지 않고 서버 헤드리스 직접 번역 방식의 세부 설계서([`docs/design-runway-autopilot-2026-12-08.md`](design-runway-autopilot-2026-12-08.md))를 작성했다.
- **#5 LitRPG 상태창·감정·프로필 HUD & 스탯 Diff & 0-RPD 수치 오기 감지기**: Python 백엔드·EPUB 3.0·Admin V2·PC 웹 뷰어(`/viewer`)·모바일 Flutter 뷰어 전체에 비파괴 뷰 레이어 기반으로 구현했다.
- **비파괴 불변 원칙**: `translations.translated` DB 원문·번역 데이터는 일절 수정하지 않으며, 모든 블록 내 행은 원본 `id`/`pid`/`Sentence` 참조를 그대로 유지한다.

---

## 2. 3언어 공통 룰베이스 엔진 및 테스트 벡터 SSOT
- **공통 테스트 벡터**: `tests/fixtures/status_window_vectors.json` (블록 탐지 11건, 수치 오기 8건, 스탯 Diff 1건).
- **동일 구현체 3종**:
  1. Python: `server/services/status_window_service.py`
  2. Web ESM JS: `server/static/status_hud.js`
  3. Mobile Dart: `mobile_app/lib/services/status_window_parser.dart` & `mobile_app/lib/models/status_window.dart`
- **핵심 판별 규칙**:
  - **NFKC 정규화**: 전각 영숫자·콜론·슬래시·괄호·공백을 매칭 시 정규화(Dart는 `\u3000` 및 `U+FF01..U+FF5E` 직접 변환 구현).
  - **프레임형 / 무프레임형 탐지**: `＝＝＝＝`·`────` 등 반복 경계선 내부 구조화 비율(≥0.65) 및 무프레임 다중 `키: 값`·`【키】 값`·섹션 헤더 탐지. 대사(`「...」`, 카드 제목 예외 `『... 카드』`)·시각(`12:30`)·URL(`https://`)·말줄임표(`……`/`...` 및 한국어 서술 종결어미) 오탐 차단.
  - **동일 화 다중 개체 분할**: `◆...` 헤더 또는 두 번째 `이름`/`【이름】` 행 등장 시 이전 블록을 닫고 새 블록 시작(`before`/`after` 분리).
  - **0-RPD 수치 오기 감지 (`detect_numeric_drift`)**: 루비(`《...》`)·방점(`(・)`) 토큰 제외 비교 + 루비 포함 보조 비교로 오탐을 막고, 원문 한자 수사(`第一`)→아라비아 숫자 변환을 허용하면서 `56 → 6`, `1200 → 120` 같은 숫자 오기/누락을 검출.
  - **스탯 Diff (`compute_status_diff`)**: 숫자 증감(`delta`), 랭크 상승/하락(`G-..EX`), 리스트(`스킬`/`장비`/`칭호`/`특성`) 추가/삭제, 일반 텍스트 변경 산출. 익명 블록(`entity_key == ""`)은 오매칭 방지를 위해 교차 Diff 대상에서 제외.

---

## 3. 백엔드 API · EPUB 3.0 · Admin V2
1. **`server/routers/books.py`**
   - `GET /api/books/{folder_name}/status-snapshots`: 쿼리 `up_to_url`, `up_to_title`, `chapter_only=true`. `get_book_chapters`와 동일 순서로 회차를 정렬한 뒤 대상 회차 인덱스(`<= target_idx`)까지만 슬라이싱해 **미래 회차 스포일러를 원천 차단**하고 동일 `entity_key` 직전 스냅샷(동일 화 선행 블록 포함) 대비 Diff 반환.
   - `GET /api/books/{folder_name}/export/epub`: `format_status_hud: bool = True` 쿼리 파라미터 추가.
2. **`server/services/epub_builder_service.py` & `frontend/src/components/modals/BookSettingsDrawer.svelte`**
   - `build_epub_bytes(..., format_status_hud=True)` 시 상태창 블록을 `<aside class="status-hud-card">` XHTML5/CSS 카드로 렌더링(루비/방점·원문 병기 유지, 블록 내부 `after_pid`에 묶인 인라인 삽화는 `</aside>` 직후 누락 없이 출력).
   - Admin V2 `BookSettingsDrawer.svelte` EPUB 탭에 `상태창·감정 HUD 카드 서식 적용` 체크박스 추가 및 `server/static/v2/` 빌드 반영.

---

## 4. PC 웹 뷰어 (`/viewer`) & 모바일 Flutter 뷰어
1. **PC 웹 뷰어 (`server/templates/viewer.html`, `server/static/viewer.js`, `server/static/viewer.css`, `server/static/service-worker.js`)**
   - `buildChapterFlowItems`에서 상태창 블록을 단일 카드 아이템으로 묶고 내부 `after_pid` 삽화를 카드 직후에 보존.
   - 비동기로 `/api/books/{folder}/status-snapshots`를 호출해 Diff 배지(`Δ 변화 있음`)와 `[Δ 변화 보기]` 패널을 패치(오프라인 시 조용히 스킵).
   - **Modern Web Guidance 적용**: `<article>` 루트(`container-type: inline-size` 2열 그리드) 내 `<details class="status-hud-details" open>`의 `<summary>`에 heading/button을 중첩하지 않고, `details::details-content`에 `block-size`/`content-visibility` 전환(`display: none` 미사용)을 적용해 접힌 카드도 브라우저 `Ctrl+F` 찾기에서 자동 열림 유지. 액션 버튼은 `<footer>`에 분리 배치.
   - 카드별 `[원문 보기]` 토글, `.status-hud-row` 더블클릭/롱프레스 인라인 편집 저장 시 카드 재빌드·수치 경고/Diff 즉시 갱신, 설정 드로어 전역/작품별 HUD 비활성 토글 지원.
2. **모바일 / 태블릿 Flutter (`mobile_app/lib/`)**
   - `NovelIllustration` 흐름 모델에 `ReaderFlowItemType.statusBlock` 추가(`enableStatusHud` 기본값 `false`로 기존 단위 테스트 하위 호환).
   - `StatusHudCard` (`mobile_app/lib/ui/viewer/status_hud_card.dart`): 12종 `ReaderThemeData` 대응, `maxWidth >= 500` 태블릿 2열 / 바형 폰 1열 자동 전환, `NovelRubyText`, 원문 병기/롱프레스 액션 시트, 태블릿 1-탭 마킹·하이라이트 강조, `[Δ 변화]`·`[원문 보기]` 토글.
   - `ReaderScreen` (`_computeOfflineStatusDiffsForChapter`): 로컬 DB에서 같은 화 앞선 블록 + 직전 최대 60화 역순 스캔(모든 키 매칭 시 조기 종료, `> _currentChapterIndex` 절대 미조회)으로 오프라인 스포일러-제로 Diff 구현. `ReaderSettingsSheet` 전역/작품별 토글 시 `_rebuildFlowItems()` 즉시 반영.

---

## 5. 검증 결과
- **Ruff**: `server/services/status_window_service.py`, `epub_builder_service.py`, `routers/books.py` — `All checks passed!` (`RUFF=0`).
- **Python Pytest (격리 DB)**: `tests/test_status_window_hud.py`, `tests/test_glossary_and_epub.py` — **5 passed** (`PYTEST=0`).
- **Node JS**: `node --check server/static/viewer.js` (`EXIT=0`), `node --test tests/test_status_hud.mjs` — **3 passed, 0 failed**.
- **Admin V2 (`frontend/`)**: `npm run check` (0 errors/warnings), `npm test` (**20 passed**), `npm run build` (`server/static/v2/` 빌드 성공).
- **Flutter (`mobile_app/`)**: `flutter test --no-pub test/status_window_parser_test.dart test/novel_illustration_test.dart` — **All tests passed (+8)** *(참고: Windows 환경 Developer Mode 미활성으로 `flutter test` 기본 `pub get` 단계의 플러그인 symlink 검사를 우회하기 위해 `--no-pub` 사용)*; `flutter analyze --no-pub --no-fatal-infos ...` — 0 errors, 0 warnings (`FA_NOFATAL=0`, 기존/SDK `deprecated_member_use` `info` 58건만 존재).
- **실데이터 읽기 전용(`?mode=ro`, `PRAGMA query_only = ON`) 스모크 검증**: `콜일남충` 0블록, `전생했더니 초반에 죽는 중간보스` 6블록/3 diff, `얀데레 세계에 환생했더니 익애받는 건에 대해` 8블록/2 diff, `백작영애 봉사 메이드` 1블록(`p6->p16`), `최강아내는 낮이밤져` 28블록 중 `第七章01　不遇王子の取り込み` `p13`의 실제 수치 누락(`統率：56` → `통솔: 6`) 검출 확인(DB 무수정).
