# RAW NOVEL COLLECTOR 긴 소설 제목 우측 UI 깨짐(Overflow) 수정

- **작업 일자**: 2026-11-16
- **대상 페이지 / 라우트**: `/raw_collector` (`server/templates/raw_collector.html`)
- **관련 테스트**: `tests/test_raw_collector.py` (`test_raw_collector_long_title_ui_overflow_guards`)

---

## 1. 원인 분석

일본 웹소설(소설가가 되자, 카쿠요무, 알파폴리스 등)은 띄어쓰기 없이 80~150자 이상으로 이어지는 긴 제목이 흔합니다. `server/templates/raw_collector.html` 내 Flex/Table/Inline-Flex 요소들에 최소 너비 축소(`min-width: 0`) 및 말줄임(`text-overflow: ellipsis`) 가드가 누락되어 있어 다음과 같은 우측 UI 뚫림(Overflow) 현상이 발생했습니다.

1. **`⚡ hdTrans 초벌 번역기` 탭 소설 선택 `<select>` (`#studioNovelSelect`)**:
   - `<select>` 요소의 브라우저 기본 고유 너비(intrinsic width)가 가장 긴 `<option>` 텍스트 폭으로 잡히면서, `flex: 1` 및 상위 컨테이너의 `min-width: 300px`와 결합해 우측 `[새로고침]`, `[번역관리(/admin)에서 편집]` 버튼을 화면 밖으로 밀어냈습니다.
2. **`원문 일괄 수집` 탭 작품 제목 배지 (`#chipTitle` / `#novelTitleText`)**:
   - `.badge-chip`이 `display: inline-flex`로 동작하면서 최대 너비 제한과 `#novelTitleText` 말줄임 처리가 없어 배지 바 오른쪽 바운더리를 넘어섰습니다.
3. **실시간 진행률 헤더 (`#progressEpisodeText`, `#hdProgressEpText`)**:
   - Flex 좌측 제목 영역에 `min-width: 0` 및 말줄임이 없고, 우측 퍼센트 배지에 `flex-shrink: 0`이 누락되어 긴 회차/작품명 출력 시 우측 수치가 밀리거나 깨졌습니다.
4. **공통 컨테이너·버튼 및 회차 목록 테이블 (`#studioEpTableBody`)**:
   - `body`, `.collector-container`, `.card`, `.input-group`, `.text-input`, `.btn-action`에 `min-width: 0`, `overflow-x: hidden`, `flex-shrink: 0` 가드가 부족했고, 테이블 회차 제목 셀이 고정 `max-width: 400px`에만 의존했습니다.

---

## 2. 수정 내역

### 2.1 `server/templates/raw_collector.html`
- **전역/공통 레이아웃 방어**:
  - `body`: `overflow-x: hidden;` 추가
  - `.collector-container`, `.card`, `.card-header`, `.input-group`, `.text-input`: `min-width: 0; max-width: 100%; box-sizing: border-box;` 등 축소/바운더리 제약 추가
  - `.btn-action`: `flex-shrink: 0; white-space: nowrap;` 추가로 버튼 찌그러짐 및 밀림 차단
- **소설 선택 드롭다운 (`#studioNovelSelect`, `select.text-input`)**:
  - `width: 0; flex: 1 1 0%; min-width: 0; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;` 적용
  - `#paneStudio` 상단 바의 좌측 wrapper `min-width: 300px`를 `flex: 1 1 300px; min-width: 0; max-width: 100%;`로 변경하고 우측 링크 wrapper에 `flex-shrink: 0;` 적용
- **작품 제목 배지 (`#chipTitle`, `#novelTitleText`)**:
  - `.badge-bar`, `.badge-chip`에 `min-width: 0; max-width: 100%;` 적용
  - `#chipTitle`에 `overflow: hidden; white-space: nowrap;`, `#novelTitleText`에 `display: inline-block; flex: 0 1 auto; min-width: 0; max-width: min(560px, 70vw); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; vertical-align: bottom;` 적용
- **진행률 헤더 및 회차 테이블**:
  - `.progress-header` 및 `#hdProgressEpText` 부모 행에 `gap: 12px; align-items: center; min-width: 0;` 적용
  - `#progressEpisodeText`, `#hdProgressEpText`에 `flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;` 적용, 퍼센트 텍스트에 `flex-shrink: 0; white-space: nowrap;` 적용
  - `#studioEpTableBody` 회차 제목 셀 `<td>`를 `max-width: 0; width: 100%;` + 내부 `div` `max-width: 100%;`로 반응형 말줄임 개선
- **JS `title` 툴팁 동기화**:
  - `prepareNovel()`, `updateCollectorUI()`, `loadStudioNovels()`, `loadStudioEpisodes()`, `checkHdTransStatus()`에서 말줄임될 수 있는 `#novelTitleText`, `#chipTitle`, `#studioNovelSelect`, `<option>`, `#progressEpisodeText`, `#hdProgressEpText`에 전체 문자열을 `title` 속성으로 설정해 마우스 호버 시 원제목 확인 가능

### 2.2 `tests/test_raw_collector.py`
- `test_raw_collector_long_title_ui_overflow_guards` 단위 테스트를 추가하여 `/raw_collector` HTML 응답에 긴 제목 오버플로우 방지 CSS 및 구조가 포함되어 있는지 회귀 검증합니다.

---

## 3. 검증 결과

1. `.\venv\Scripts\python.exe -m pytest tests/test_raw_collector.py -q` → **9 passed** (2 warnings)
2. `.\venv\Scripts\ruff.exe check server/ tests/test_raw_collector.py` → **All checks passed!**
