# 관리자 페이지(V1/V2) 폴더 삭제 API 및 UI 구현 (2026-12-01)

## 1. 문제 원인
1. **백엔드 폴더 삭제 엔드포인트 부재**: [`server/routers/books.py`](../server/routers/books.py)에 폴더 생성(`POST /api/folders`) 및 이름 변경(`PUT /api/folders/{folder_name}`)만 존재하고, 폴더 삭제(`DELETE /api/folders/{folder_name}`) 라우트가 구현되어 있지 않았음.
2. **빈 폴더 잔존 구조**: [`server/services/book_service.py`](../server/services/book_service.py)의 `get_all_folders()`가 `translations ∪ book_activity ∪ manual_translation_novels` 합집합을 반환하므로, 번역을 모두 다른 폴더로 이동(`PUT /translations/move`)하거나 삭제(`POST /translations/delete`)해도 `book_activity` 등의 메타데이터가 남아 `0화` 빈 폴더를 제거할 수 없었음.
3. **V1/V2 관리자 UI 미구현 및 오류 무시**: V2([`NovelExplorerPane.svelte`](../frontend/src/components/translations/NovelExplorerPane.svelte))에는 이름 변경 버튼만 있었고, V1([`server/static/admin/admin-tree.js`](../server/static/admin/admin-tree.js))에는 폴더 헤더의 이름 변경·삭제 버튼이 모두 누락되어 있었으며 단건/일괄 삭제 호출 시 `!response.ok` 검사도 빠져 있었음.

---

## 2. 수정 내역
1. **백엔드 폴더 삭제 API 신설 ([`server/routers/books.py`](../server/routers/books.py))**:
   - `DELETE /api/folders/{folder_name:path}` (`delete_folder`) 추가: `mode=empty_only`(기본값), `mode=unclassify`, `mode=delete_all` 및 `delete_translations=true` 지원.
   - 공백·`"미분류"`(`400`), 미존재 폴더(`404`), `reviewed_service` 도서·회차 검수완료 잠금(`403`), 비어있지 않은 폴더의 기본 `empty_only` 삭제 차단(`409`) 가드 적용.
   - 단일 트랜잭션 내에서 `book_activity`, `pinned_books`, `book_tags`, `manual_translation_novels`, `novel_separator_settings`, `sentence_highlights` 정리, `novel_works`의 `matched_folder`/`custom_folder_name` 초기화, `deleted_records('novel', ...)` 모바일 Tombstone 기록 수행.
   - `mode=delete_all` 시 `cleanup_queued_items`/`ai_review_queue`/`abnormal_whitelist`/`translations`/`novel_illustrations` 및 실제 이미지 파일(`delete_stored_file`) 정리, `record_legitimate_deletion`·`invalidate_quota_cache` 연동.
   - `mode=unclassify` 시 `translations.folderName`을 `NULL`로 변경(`updated_at` 갱신·원본 `timestamp` 보존)하고 `novel_illustrations.book_name`을 `'미분류'`로 이관해 삽화 보존.
2. **Admin V2 폴더 삭제 UI & 번들 갱신 ([`frontend/src/lib/api.ts`](../frontend/src/lib/api.ts), [`frontend/src/stores/translations.svelte.ts`](../frontend/src/stores/translations.svelte.ts), [`frontend/src/components/translations/NovelExplorerPane.svelte`](../frontend/src/components/translations/NovelExplorerPane.svelte), [`server/static/v2/`](../server/static/v2/))**:
   - `apiDelete<T>` 및 `TranslationsStore.deleteFolder()` 추가(선택/확장/캐시 상태 정리 및 `loadTreeSummary()`·`refreshTelemetry()` 동기화).
   - `NovelExplorerPane` 폴더 행에 삭제 아이콘 버튼을 추가하고, 검색 필터 상태에서도 전체 `treeFolders`와 `chapter_count` 기준으로 빈 폴더/비어있지 않은 폴더를 정확히 판별해 `confirmStore.ask()` 분기 확인 후 삭제 호출.
3. **Admin V1 폴더 관리 버튼 복원 & 캐시 버스팅 ([`server/static/admin/admin-tree.js`](../server/static/admin/admin-tree.js), [`admin-main.js`](../server/static/admin/admin-main.js), [`admin-drawer.js`](../server/static/admin/admin-drawer.js), [`admin-find-replace.js`](../server/static/admin/admin-find-replace.js), [`admin-restore.js`](../server/static/admin/admin-restore.js), [`server/templates/admin.html`](../server/templates/admin.html))**:
   - 일반 보기 폴더 헤더에 `✏️ 이름 변경`(`.edit-folder-name-btn`) 및 `🗑️ 폴더 삭제`(`.delete-folder-btn`) 버튼을 추가하고 `deleteFolder()` 함수 구현·내보내기.
   - 단건 `.delete-btn` 및 `deleteSelectedTranslations()`의 `fetch('/translations/delete')`에도 `!response.ok` 에러 처리 보강.
   - ES 모듈 중복 로드를 방지하기 위해 4개 임포터의 `admin-tree.js?v=5.8` 및 `admin.html`의 `admin-main.js?v=5.9` 캐시 버스팅 일괄 갱신.
4. **격리 DB 테스트 추가 ([`tests/test_folder_delete.py`](../tests/test_folder_delete.py))**:
   - 빈 폴더 삭제, 이동 후 빈 폴더 삭제(일본어·전각공백 포함 폴더명), 비어있지 않은 폴더 `409` 보호, `mode=delete_all`/`delete_translations=true` 종속·삽화 파일 삭제, `mode=unclassify` 보존, 도서/회차 검수완료 `403` 잠금, `404`/`400`/슬래시(`%2F`) 폴더명 등 8건의 검증 테스트 작성.

---

## 3. 검증 결과
- `.\venv\Scripts\python.exe -m pytest tests/test_folder_delete.py tests/test_v2_ui_route.py tests/test_admin_tree_lazy.py tests/test_data_crud.py tests/test_censored_library.py tests/test_reviewed_service.py tests/test_book_toc_order.py -q`: **전원 PASS** (`test_folder_delete.py` 8/8 포함)
- `cd frontend; npm run check; npm test; npm run build`:
  - `svelte-check && tsc --noEmit`: **0 errors, 0 warnings**
  - `vitest run`: **4 files, 13 tests PASS**
  - `vite build`: [`server/static/v2/`](../server/static/v2/) 빌드 산출물 갱신 완료
