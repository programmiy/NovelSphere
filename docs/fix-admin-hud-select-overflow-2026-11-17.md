# `/admin` HUD 컨트롤 패널 긴 폴더명 `<select>` 가로 팽창 및 우측 패널 밀림 수정

- **작업 일자**: 2026-11-17
- **대상 페이지 / 라우트**: `/admin` (`server/templates/admin.html`, `server/static/admin.css`)

---

## 1. 원인 분석

`/admin` 대시보드 접속 시 초기 로딩 중에는 정상적인 2컬럼 HUD 레이아웃으로 표시되다가, 데이터 로딩 완료 직후 좌측 `SEARCH & REPOSITORY CONTROLS` 패널이 가로로 팽창하며 우측 `DIAGNOSTIC & WORKFLOW HUB` 패널이 화면 밖으로 밀려 잘리는 현상이 간헐적(긴 제목 소설이 DB에 존재할 때)으로 발생했습니다.

1. **긴 일본어 원제 `<option>` 주입에 따른 `<select>` 고유 너비 팽창**:
   - `server/static/admin/admin-tree.js`의 `populateFolderDropdowns()`가 `/folders` 응답을 받아 `#folderFilterDropdown`에 폴더 목록을 채울 때, 최대 98자 길이의 일본어 소설 제목(`[🛡️검열]` 접미 포함)이 `<option>`으로 삽입됩니다.
   - 기존 `.cyber-select`에는 `min-width: 210px`만 있고 고정 `width`/`max-width` 및 말줄임(`text-overflow: ellipsis`) 제한이 없어 브라우저가 `<select>` 요소의 고유 너비(intrinsic width)를 최장 `<option>` 길이에 맞춰 약 1,300px 이상으로 확장했습니다.
2. **CSS Grid 아이템 최소 너비(`min-width: 0`) 누락으로 인한 우측 패널 밀림**:
   - `.hud-deck-row`는 `grid-template-columns: 1fr 1fr`로 2열 배치되지만, 그리드 직계 자식인 `.hud-deck`에 `min-width: 0`이 지정되어 있지 않아 기본값 `min-width: auto`로 동작했습니다.
   - 그 결과 내부 `<select>`가 커질 때 좌측 `.hud-deck-search` 패널 자체가 함께 팽창하면서 우측 `.hud-deck-tools`(`DIAGNOSTIC & WORKFLOW HUB`)를 컨테이너 바깥으로 밀어냈고, `.master-controls`의 `overflow: hidden`에 의해 우측 패널이 잘려 사라졌습니다.
3. **일괄 이동 드롭다운(`.bulk-folder-select`) 잠재 위험**:
   - 하단 플로팅 액션 독(`#bulk-actions`) 내 `#moveSelectedToFolderDropdown` 역시 동일한 폴더 목록을 렌더링하지만 최대 너비 제한이 없었습니다.

---

## 2. 수정 내역

### 2.1 `server/static/admin.css`
- **`.hud-deck`**: `min-width: 0;`을 추가하여 `1fr 1fr` 그리드 컬럼이 내부 자식 콘텐츠의 고유 너비에 의해 비정상 팽창하지 않도록 고정했습니다.
- **`.search-input-wrapper`**: `flex: 1 1 340px; min-width: 280px;`를 `flex: 1 1 260px; min-width: 220px;`로 조정하여 좌측 데크 첫 줄에 검색창·검색 버튼·폴더 필터 드롭다운이 여유 있게 한 줄로 유지되도록 했습니다.
- **`.cyber-select`**: `width: 220px; max-width: 100%; flex: 0 1 220px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`를 추가해 긴 폴더명이 추가되어도 드롭다운 너비가 고정되고 말줄임 처리되도록 수정했습니다.
- **`.bulk-folder-select`**: `max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`를 추가해 하단 플로팅 독 내 일괄 폴더 이동 드롭다운의 가로 팽창을 함께 차단했습니다.

### 2.2 `server/templates/admin.html`
- 브라우저 캐시 무효화를 위해 `<link rel="stylesheet" href="/static/admin.css?v=3.6">`를 `admin.css?v=3.7`로 상향했습니다.

---

## 3. 검증 결과

1. `admin.css` 중괄호 균형 검사 (`braces_balanced: True 660 660`) 확인
2. `.\venv\Scripts\python.exe -m pytest tests/test_censored_library.py tests/test_admin_analytics.py -q` → **6 passed**
