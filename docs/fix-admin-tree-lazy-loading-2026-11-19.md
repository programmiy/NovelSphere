# 관리자 페이지(`/admin`) 대용량 JSON 초과 로딩 실패 해결 및 3-Tier 지연 로딩 전환 (2026-11-19)

> **작업 일자**: 2026-11-19  
> **증상**: `/admin` 접속 시 `Failed to load data: SyntaxError: Unexpected end of JSON input` (`admin-tree.js:174`) 및 `Service Worker: Fetch failed. TypeError: Failed to fetch` 발생하며 번역 목록 로딩 실패.

---

## 1. 근본 원인

1. **단일 모놀리식 JSON 페이로드가 Chrome V8 문자열 상한(512M chars) 초과**:
   - DB가 **1,617,493행(132작품 · 15,568화)** 규모로 성장하면서, 기존 `/translations_by_folder` 전체 조회가 모든 문장의 원문/번역문을 하나의 JSON으로 직렬화해 **UTF-8 약 827 MB / JS 디코딩 문자열 약 543.6M chars**에 도달(서버 응답 36~43초 소요).
   - Chrome V8의 최대 문자열 길이(`536,870,888` chars = 512M)를 초과하며 `translationsRes.json()`이 스트림 중단/`SyntaxError: Unexpected end of JSON input`으로 실패.
2. **Service Worker의 대용량 `/translations_by_folder` 강제 캐싱 간섭**:
   - `server/static/service-worker.js`의 `url.pathname.startsWith('/translations')` 분기가 `/translations_by_folder?t=...`까지 가로채 `networkResponse.clone()` + `cache.put()`을 시도하며 스트림 중단 및 `Fetch failed` 유발.
3. **ES 모듈 중복 로드**:
   - `admin-restore.js`가 쿼리 없는 `./admin-tree.js`를 import해 `admin-tree.js?v=5.6`과 이중 인스턴스 로드됨.

---

## 2. 수정 내역

### 2-1. 백엔드 경량 3-Tier API & 찾아바꾸기 집계 (`server/routers/data_crud.py`, `server/routers/translation.py`)
- `GET /api/admin/tree_summary` (`data_crud.py`):
  - 본문 텍스트(`original`/`translated`) 없이 SQLite `GROUP BY folderName, url` 집계만으로 폴더·회차 목록과 전체 통계(`total_books`, `total_episodes`, `total_count`, `total_length`)를 **~3.0 MB JSON / ~2.2초**에 반환(기존 827 MB 대비 **약 275배 축소**).
  - `search` 파라미터 전달 시 FTS5 Trigram 인덱스(3글자 이상, 20ms) + LIKE 폴백(1~2글자)으로 일치 회차 및 일치 단락 건수만 즉시 집계 반환.
- `GET /api/admin/episode_items` (`data_crud.py`):
  - 회차 아코디언 클릭 시 해당 `url`의 단락만 `ix_translations_url` 인덱스로 **~30ms** 만에 온디맨드 조회.
- `POST /translations/find_replace_count` (`translation.py`):
  - 지연 로딩 환경에서도 전역 찾아바꾸기 모달의 `(N개)` 미리보기 카운트가 전체 160만+ DB 대상으로 정확히 집계되도록 읽기 전용 서버측 카운트 API 추가 (`FindReplaceRequest`에 `folder` 폴백 및 `replace_text` 기본값 보강).

### 2-2. 관리자 프론트엔드 & Service Worker (`server/static/admin/`, `server/static/service-worker.js`, `server/templates/admin.html`)
- `admin-state.js`: `treeStats`, `searchGroupedTranslations`, `loadedFolders` 상태 추가 및 `getCurrentDataSource()` / `findTranslationById()` 연동.
- `admin-tree.js`:
  - `loadAndRenderGrouped()`가 `/api/admin/tree_summary`를 사용하도록 전환.
  - `renderUrlGroupContent()`, `ensureEpisodeItemsLoaded()`, `ensureFolderLoaded()`, `searchGroupedTranslationsOnServer()` 구현: 회차 클릭 시 단락 온디맨드 로딩, `모든 회차 펼치기` / `폴더 전체 선택` 시 해당 단일 소설만 `/translations_by_folder?folder=...`로 로드.
- `admin-main.js`: 일반 모드 검색(`performSearch`, `clearSearch`, 폴더 드롭다운 변경)을 서버측 `searchGroupedTranslationsOnServer`와 연동.
- `admin-find-replace.js`: `countOccurrences()`가 일반 모드에서 `POST /translations/find_replace_count`를 비동기(시퀀스 가드) 호출하고 `executeGlobalFindReplace`에 `folder_scope` 전달.
- **ES 모듈 싱글턴 통일**: `admin-main.js`, `admin-tree.js`, `admin-restore.js`, `admin-drawer.js`, `admin-find-replace.js`, `admin-dock.js`, `admin-analytics.js` 전 모듈의 import 캐시 쿼리를 `?v=5.7`로 일원화 (`admin.html`은 `admin-main.js?v=5.8`).
- `service-worker.js`: `/translations_by_folder`, `/translations/by_folder`, `/translations/abnormal`, `/translations/trash`, `/translations/cleanup`, `/api/admin/`, `/api/decisions/`, `/cleanup/` 경로를 Service Worker 캐싱에서 완전 우회하고 `CACHE_NAME`을 `lanovel-cache-v8-__GIT_HASH__`로 범프.

---

## 3. 검증 결과

- **단위 테스트 (`pytest`)**: `tests/test_admin_tree_lazy.py` → **1 passed (0.83s)** (`tree_summary`, FTS5/LIKE `search`, `episode_items`, `find_replace_count` 검증).
- **정적 검증**: `ruff check server/routers/data_crud.py server/routers/translation.py tests/test_admin_tree_lazy.py` → `All checks passed!`, `node --check` 전 관리자 JS·`viewer.js`·`service-worker.js` 구문 오류 0건.
- **실서버 계측 (`http://127.0.0.1:8001`, 1,617,493행 실DB 기준)**:
  - `GET /api/admin/tree_summary`: **3.02 MB / 2.21s** (`132작품 · 15,568화 · 1,617,493단락`)
  - `GET /api/admin/tree_summary?search=過剰回復`: **0.02s** (`16화` 일치)
  - `GET /api/admin/episode_items`: **30.7ms** (`71단락`)
  - `POST /translations/find_replace_count`: **34.7ms** (`47건 / 45행`)
- **사용자 실사용 확인**: `/admin` 데이터 정상 로딩 확인 완료.
