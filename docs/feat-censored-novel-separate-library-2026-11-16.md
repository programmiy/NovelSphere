# 검열 소설(`ManualTranslationNovel`) 별도 서재 분리 구현 (PC 서재 · 모바일 웹 · 모바일 앱 · 번역관리)

- **작업 일자**: 2026-11-16
- **영향 범위**: 백엔드 서재/동기화 API, PC 서재(`/`), 모바일 웹 서재(`/m`), 번역관리 대시보드(`/admin`), Flutter 모바일/태블릿 앱(`mobile_app`)
- **관련 테스트**: `tests/test_censored_library.py`, `mobile_app/test/censored_library_test.dart`

---

## 1. 개요 및 요구사항

PC 번역관리 페이지(`/admin`)에서 검열/수동 번역(`ManualTranslationNovel`, `[🛡️검열]`)으로 분류된 소설들이 기존에는 PC 서재, 모바일 웹 서재, 모바일 앱(바형 폰/태블릿)의 일반 서재에 함께 섞여 노출되고 통계/이어보기에도 포함되었습니다.
이를 개선하여 **일반 서재(`!is_censored`)**와 **검열 서재(`is_censored`)**를 전 플랫폼에서 완전히 분리하고, 사용자가 별도 서재(`🛡️ 검열 서재`)에서 해당 작품들을 독립적으로 열람·관리하며 PC/모바일 양방향으로 분류 상태를 지정·해제할 수 있도록 구현했습니다.

---

## 2. 주요 변경 사항

### 2.1 백엔드 API & 동기화 파이프라인 (`server/`)
- **`server/services/book_service.py`**:
  - `get_all_folders()`에서 `manual_translation_novels` 테이블의 `folderName` 집합(`censored_set`)을 전체 폴더 목록에 합집합(`union`)으로 포함해 누락을 방지하고 `is_censored` 불리언 필드를 일관되게 반환합니다.
- **`server/routers/books.py`**:
  - `BookCensoredUpdate` 모델 및 `PUT /api/books/{folder_name}/censored` 엔드포인트를 신설하여 도서의 검열 서재 분류 등록(`manual_translation_novels` INSERT) 및 해제(DELETE)를 지원합니다.
  - `update_folder_name()`(`PUT /api/folders/{folder_name}`) 실행 시 `manual_translation_novels.folderName`도 함께 갱신해 폴더명 변경 후에도 검열 분류가 유지되도록 보완했습니다.
- **`server/services/collector_service.py`, `server/services/hdtrans_service.py`, `server/routers/collector.py`**:
  - 원문 수집 저장(`timestamp=0`) 및 `hdTrans` 초벌 번역(`timestamp=0`), 수동 번역 저장 시 `updated_at`을 현재 Unix 타임스탬프로 기록해 오늘 번역 통계 제외 원칙을 유지하면서도 모바일 증분 동기화(`/api/sync/pull`)에 즉시 감지되도록 개선했습니다.
- **`server/routers/sync.py`**:
  - `/api/sync/full-pack` (`_build_mobile_optimized_db`): 모바일 시드 DB의 `books` 테이블에 `is_censored INTEGER DEFAULT 0` 컬럼과 `ix_books_censored` 인덱스를 추가하고, `manual_translation_novels` 기준 초기값을 적재합니다.
  - `/api/sync/pull` (`pull_changes_from_pc`): 첫 배치(`last_id == 0`) 응답에 `censored_books` 목록을 포함하고, `created_at > since`로 신규 검열 분류된 과거 `timestamp=0, updated_at=None` 회차들도 `updated_chapters`에 포함시켜 증분 누락을 차단합니다.
  - `/api/sync/push` (`PushPayload`, `push_changes_to_pc`): `censored_updates` 및 `censored_books` 수신 시 `manual_translation_novels`에 안전 반영합니다.

### 2.2 PC 서재 & 번역관리 대시보드 (`server/templates/`, `server/static/`)
- **PC 서재 (`server/templates/library.html`, `server/static/library.js`, `server/static/library.css`)**:
  - 상단 헤더 빠른 전환 버튼(`#toggle-censored-library-btn`), 상태 탭(`🛡️ 검열 서재`, `data-status="censored"`), 헤더 모드 배지(`#libraryModeHeaderBadge`)를 추가했습니다.
  - `updateStatsBar()`, `getFilteredAndSortedBooks()`, `renderHeroContinueReading()`, `renderTagFilters()`에서 일반 서재(`!b.is_censored`)와 검열 서재(`Boolean(b.is_censored)`)를 완전히 분리해, 일반 서재 통계/게이지/이어보기 Hero/태그 바에 검열 소설이 노출되지 않도록 처리했습니다.
  - 책 설정 모달에 `#book-is-censored-toggle` 스위치를 추가해 `/api/books/{folder_name}/censored`와 연동했습니다.
- **PC 번역관리 (`/admin`, `server/templates/admin.html`, `server/static/admin/admin-state.js`, `server/static/admin/admin-tree.js`, `server/static/admin.css`)**:
  - 별도 서재/드롭다운 분리(`__normal_only__`/`__censored_only__`) 대신, 검열 소설들을 한곳에 모아 보여주는 접이식 토글바 섹션(`.censored-novels-master-section` > `.censored-novels-toggle-bar` + `.censored-novels-group-body`)을 추가했습니다 (`state.isCensoredSectionExpanded` 기본 `false` OFF 상태, 클릭 시 `ON/OFF` 토글).
  - 토글바 헤더에 작품/회차/단락 집계 배지 및 검색 일치 표시등을 제공하고, 검색 결과 점프(`jumpToMatchingNovel`) 또는 드롭다운 직접 선택 시 검열 토글바를 자동 전개합니다.
  - 각 소설 폴더 헤더에 `🛡️ 검열 분류` / `🛡️ 검열 해제`(`.toggle-folder-censored-btn`) 원클릭 전환 버튼을 유지해 즉시 보관함으로 모으거나 일반 목록으로 복원할 수 있습니다.

### 2.3 모바일 웹 서재 (`/m`, `server/templates/library_mobile.html`, `server/static/library_mobile.js`, `server/static/library_mobile.css`)
- 상단 가로 스크롤 통계 스트립(`#mStatsStrip`)에 `🛡️ 검열 서재` 칩(`#mTabCensoredBooks`, `#statCensoredBooks`)을 추가하고, 일반 칩·Hero 배너·태그 필터·목록에서 검열 소설을 완전 분리했습니다.
- 모바일 책 설정 바텀시트에 `#m-book-is-censored-toggle` 토글 스위치를 추가했습니다.

### 2.4 모바일/태블릿 Flutter 앱 (`mobile_app/lib/`)
- **`models/book.dart` & `models/pending_upload.dart`**: `Book.isCensored` 필드 및 JSON/SQLite 매핑, 오프라인 `censored` 변경 큐 병합·요약(`PendingUploadSummary`)을 추가했습니다.
- **`services/local_db_service.dart` & `services/sync_service.dart`**:
  - 로컬 `books` 테이블에 `is_censored INTEGER DEFAULT 0` 스키마 및 기존 DB 마이그레이션(`ALTER TABLE books ADD COLUMN is_censored INTEGER DEFAULT 0;`)을 추가했습니다.
  - `buildBooksQueryFilter()` / `getBooks()`에 `censoredOnly` 파라미터를 도입해 일반 서재(`COALESCE(is_censored, 0) = 0`)와 검열 서재(`COALESCE(is_censored, 0) = 1`) 내부 각각에서 `all`, `pinned`, `reading`, `unread`, `completed`, `hidden` 하위 필터 및 검색이 독립적으로 동작하도록 분리했습니다.
  - `syncCensoredBooksFromPc()`, `getCensoredBookCount()`, `toggleCensoredBook()`, `updateBookCensoredOnServer()`를 구현하고 `/pull`·`/push`에 연결했습니다.
- **`ui/library/library_screen.dart`**:
  - **바형 스마트폰 UI**: 기존 4개 하단 플로팅 네비게이션 독을 5개 탭(`서재 · 🛡️ 검열 서재 · 찾아바꾸기 · 검수 센터 · 설정`)으로 확장해 상단 방패 버튼/필터 칩 대신 하단 탭에서 일반↔검열 서재를 전환하도록 재구성했고, 상단 헤더 엠블럼/부제목(`🛡️ 검열 소설 별도 서재`)과 그리드/리스트 `🛡️ 검열` 배지를 연동했습니다.
  - **태블릿(탭 S8) UI**: 좌측 메인 사이드 네비게이션 레일을 5대 탭(`전자책 서가 · 🛡️ 검열 서재 · 찾아바꾸기 · 검수 센터 · 설정`)으로 확장하고(`검열 서재` 권수 배지 포함), 각 서재 내 Hero 이어 읽기 데스크·통합 필터 칩·양장본 카드/와이드 리스트 배지가 선택된 탭(`_isCensoredTab`)에 따라 독립 표시됩니다.
  - 책 길게 누르기 액션 시트에 `검열 서재로 이동` / `일반 서재로 복원` 메뉴를 추가해 PC 서버 및 오프라인 큐와 즉시 연동됩니다.

---

## 3. 검증 결과 (`venv` 사용)

1. `.\venv\Scripts\pytest.exe tests/test_censored_library.py -v` → **3 passed** (토글바 반영 이후 재검증; 직전 전체 조합: `tests/test_censored_library.py tests/test_snapshot_sync.py` 4 passed, `tests/test_censored_library.py tests/test_sync_router.py tests/test_raw_collector.py` 17 passed)
2. `.\venv\Scripts\pytest.exe tests/test_app_release.py -v` → **7 passed**
3. `.\venv\Scripts\ruff.exe check server/ tests/test_censored_library.py` → **All checks passed!** (`admin-state.js` / `admin-tree.js` `node --check` 구문 검사 통과)
4. `mobile_app` `flutter test` → **44 passed (All tests passed!)** (`censoredOnly` 하위 필터 조합 포함)
5. `mobile_app` `flutter analyze --no-pub` → **No issues found!**
6. `.\venv\Scripts\pytest.exe tests/test_book_toc_order.py -v` → **3 passed**
7. **모바일 릴리즈 APK 빌드 & OTA 배포** (`v1.8.7+2026111701`):
   - `.\venv\Scripts\python.exe .agents/skills/mobile-release-build/scripts/bump_and_build.py --version "1.8.7" --notes ... --build` 성공
   - 산출물: `mobile_app\build\app\outputs\flutter-apk\app-release.apk`, `server\static\lanovel-reader-release.apk` (`26.39 MB`, `2026-11-17 00:14:04`) & Wi-Fi OTA SSE 업데이트 브로드캐스트 완료
