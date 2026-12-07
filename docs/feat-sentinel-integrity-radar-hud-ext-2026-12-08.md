# #7 개고·삭제 감지기 · #8 0-RPD 무결성 레이더 & 회차 건강도 · Status HUD 확장팩 (2026-12-08)

## 1. 구현 개요
LANOVEL의 연재 안정성, 번역 무결성, 몰입형 뷰어 렌더링을 한 번에 강화하기 위해 다음 3대 기능을 풀스택(백엔드·DB·Admin V2 Svelte·PC 웹 뷰어·모바일 Flutter·EPUB 3.0)으로 구현했습니다.

1. **#7 작가 개고(改稿)·서적화 삭제 감지기 & 차분(Delta) 재번역**
   - 5대 연재 플랫폼 어댑터(`Kakuyomu`, `Syosetu`, `NovelUp+`, `Alphapolis`, `Hameln`)에서 회차별 `updated_at` / `is_revised` 메타데이터를 추출하고, `remote_toc_snapshots` 테이블로 `present` / `missing` / `revised` / `title_changed` / `archived_missing` 상태를 추적합니다.
   - 연재처 `404`/`410` 응답 시 `book_activity.takedown_alert = 1` 및 `novel_takedown` 알림을 발행하며, 기존 원격 회차 수 `>= 5`에서 빈 목차(`0`)가 내려올 때는 부분 스크래핑 오탐 방어(`partial_scrape_guarded`)로 일괄 누락 처리를 보류합니다.
   - 서적화/비공개 경보 시 **`0-RPD 긴급 원문 피난` (`POST /api/revisions/evacuate`, 기본 `register_manual=False`)** 으로 기존 서재 분류(일반 vs 검열)를 훼손하지 않고 미수집 원문만 `RawCollectorRunner`로 백업합니다.
   - 개고된 회차는 `difflib.SequenceMatcher` 기반 문단 Diff (`POST /api/revisions/diff`, 0 RPD)로 변경된 문단(`replace`/`insert`/`delete`)만 선별해 `hdtrans`(0 RPD) · `gemini` · `raw_only`로 부분 반영하며, 중간 문단 삽입/삭제로 PID가 밀려도 2단계 임시 PID(`__tmp_delta_*`) 리매핑으로 `UNIQUE(url, pid)` 충돌 없이 기존 번역·`timestamp`를 보존하고 `IntegrityUndoLog`를 통한 1클릭 Undo를 지원합니다.

2. **#8 전 서재 0-RPD 수치·단위 오기 & PID 밀림 레이더 (+ 회차 건강도 바)**
   - **수치·단위 오기 레이더**: `detect_prose_numeric_drift()`가 전 서재를 0 RPD로 스캔하여 `scale_mismatch`(critical), `unit_mismatch`(high), `kv_numeric_drift`(high), `kanji_scale_mismatch`(high), `digit_mismatch`(medium)를 탐지하되 `2000 ↔ 2천`, `10960 ↔ 1만 960`, `5千万円 ↔ 5천만 엔`, `0264 ↔ 264`, `15時 ↔ 오후 3시`, `万が一 ↔ 만의 하나` 등 정상 환산·관용표현 오탐을 정교하게 제외합니다.
   - **PID 밀림 감지기 & 복구**: `_row_pid_sort_key` 숫자 정렬(문자열 정렬 `p1, p10, p2` 오차 방지) 기반으로 `±1~±2`칸 대사/구조 밀림을 탐지하고, `preview_episode_shift` / `apply_episode_shift` (`-5..+5`, 검수 잠금 403 방어, Undo 지원)를 제공합니다.
   - **선택형 Decisions 검증 & 회차 건강도 바**: 최대 20건 배치 `POST /api/integrity/verify-decisions` (`module_key="integrity_numeric_audit"`, `10,000 RPD` 쿼터) 및 작품별 `GET /api/books/{folder_name}/health` (`good`/`hdtrans`/`warn`/`bad` 4등급, 결함 점수와 `hdtrans_ratio` 감점을 분리해 순수 `hdTrans` 회차가 `warn`으로 오강등되지 않도록 설계)를 Admin V2 탐색기와 웹 뷰어(`/viewer`) 목차에 컬러 바로 표시합니다.

3. **보너스: Status HUD 확장팩 (`quest` · `thread` · `chat` · `letter`)**
   - Python(`status_window_service.py`), Web ESM(`status_hud.js`), Mobile Dart(`status_window.dart` + `status_window_parser.dart`) 3개 런타임 파서와 공통 테스트 벡터(`tests/fixtures/status_window_vectors.json`)를 확장해 길드 의뢰서(`quest`), 인터넷 스레(`thread`), 메신저/방송 채팅(`chat`, `chat_mode`: `dm`/`stream`), 서한/왕명서(`letter`)를 비파괴 카드로 렌더링합니다.
   - 확장 카드 4종은 모두 `entity_key == ""`로 고정되어 RPG `status` 회차 간 스탯 Diff(`/status-snapshots`)에 간섭하지 않으며, 웹 뷰어 · Flutter `StatusHudCard` · EPUB 3.0 XHTML5까지 동일하게 지원합니다.

---

## 2. 주요 변경 파일 및 신규 구성 요소

| 영역 | 파일 | 핵심 변경 내용 |
| :--- | :--- | :--- |
| **DB·모델·서버** | `server/models.py`, `server/database.py`, `server/server.py` | `BookActivity` 3개 컬럼(`missing_episodes_count`, `revised_episodes_count`, `takedown_alert`), `RemoteTocSnapshot`, `IntegrityUndoLog` 모델 및 부가 `ALTER TABLE` 마이그레이션, `PROTECTED_TABLES` 추가, `integrity.router` 등록 |
| **어댑터·수집·워처** | `server/platforms/adapters.py`, `server/services/collector_service.py`, `server/services/update_watcher_service.py`, `server/routers/books.py` | 5대 플랫폼 `updated_at`/`is_revised` 추출, `RawCollectorRunner` `register_manual` 인자 및 정규화 URL 스킵, 워처 404/410·부분스크래핑 방어·`novel_takedown`/`novel_revision` 알림, 폴더 삭제 시 스냅샷 정리 |
| **#7·#8 코어·라우터** | `server/services/revision_sentinel_service.py`, `server/services/integrity_radar_service.py`, `server/routers/integrity.py`, `server/routers/data_crud.py` | 원격 TOC 스냅샷 동기화, 0-RPD 원문 피난, 문단 Delta Diff·리매핑·Undo, 수치 오기 & PID 밀림 스캔/적용/Decisions 검증/건강도 API, 번역 CRUD 캐시 무효화 훅 |
| **HUD 파서·렌더러** | `server/services/status_window_service.py`, `server/static/status_hud.js`, `mobile_app/lib/{models/status_window,services/status_window_parser,ui/viewer/status_hud_card}.dart`, `server/services/epub_builder_service.py` | `quest`/`thread`/`chat`/`letter` 파싱 및 웹/모바일/EPUB 3.0 카드 렌더링 (`format_status_hud` XHTML5) |
| **웹 뷰어 건강도 바** | `server/static/viewer.{js,css}`, `server/templates/viewer.html` | `/api/books/{book}/health` 조회 후 목차 항목에 `good`/`hdtrans`/`warn`/`bad` 좌측 컬러 바 및 툴팁 렌더링 (`?v=4.0`/`?v=3.9`) |
| **Admin V2 UI** | `frontend/src/views/IntegrityView.svelte`, `frontend/src/lib/{api.ts,router.svelte.ts}`, `frontend/src/stores/app.svelte.ts`, `frontend/src/components/shell/CyberRail.svelte`, `frontend/src/App.svelte`, `frontend/src/components/modals/{CommandPalette.svelte,BookSettingsDrawer.svelte}`, `frontend/src/components/translations/NovelExplorerPane.svelte`, `server/static/v2/` | `/v2/integrity` 3탭 워크스페이스, `<dialog use:cyberDialog>` PID Shift 미리보기·Delta Diff 모달, `> radar` 커맨드 팔레트, 서랍 0-RPD 긴급 피난 버튼, 탐색기 3px 건강도 컬러 바 |
| **테스트** | `tests/fixtures/status_window_vectors.json`, `tests/{test_status_window_hud,test_integrity_radar,test_revision_sentinel}.py`, `tests/test_status_hud.mjs`, `mobile_app/test/status_window_parser_test.dart` | 3개 런타임 HUD 확장 벡터, 수치 오기·PID 밀림·건강도·Decisions·Undo, 5대 플랫폼·워처 404/부분스크래핑 방어·Delta 리매핑·EPUB XHTML5 종합 검증 |

---

## 3. 검증 결과
- **Ruff 정적 검사 (`venv/Scripts/ruff.exe check`)**: 변경/신규 Python 16개 파일 전체 **0 errors**
- **Pytest (`test_status_window_hud.py`, `test_integrity_radar.py`, `test_revision_sentinel.py`, `test_glossary_and_epub.py`, `test_handoff_conflict_watcher.py`)**: **16 passed** (`1.57s`, 격리 DB 환경)
- **Frontend (`npm run check; npm test; npm run build`)**: `svelte-check` **0 errors, 0 warnings**, `tsc --noEmit` **0 errors**, Vitest **5 files / 20 passed**, Vite 프로덕션 빌드 완료(`server/static/v2/`)
- **Web Viewer JS (`node --check server/static/viewer.js; node --test tests/test_status_hud.mjs`)**: **3/3 passed**
- **Flutter (`flutter test --no-pub`, `flutter analyze --no-pub`)**: **8/8 passed**, **0 errors / 0 warnings**
- **실 DB 읽기 전용(`?mode=ro` + `PRAGMA query_only = ON`) 스모크**: 8개 작품 113,127행(`eps=962`) 수치 오기 스캔 `{'medium': 3}` 및 HUD 샘플(`4,000행`) `{'thread': 3}` 정상 동작 확인
