# LANOVEL 아키텍처 고위험 버그 수정 및 4대 핵심 기능 확장 (2026-11-24)

> **작업 일자**: 2026-11-24  
> **요청 요약**: 아키텍처 점검 리포트 기반 100% 실존 고위험 버그 5종(`A-1`~`A-4`, `P-1`) 즉시 수정 및 Part 2 우선순위 1~4위 확장 기능(인물 사전 프롬프트+hdTrans 브릿지, 표준 EPUB 3.0 내보내기, 실시간 크로스 디바이스 핸드오프+3-Way Diff 충돌 해결, 5+1 플랫폼 통합 어댑터+연재 신간 워처) 구현

---

## 1. 즉시 수정 완료 (고위험 무결성·계약·성능 버그 5종)

### [A-1] 부분 삭제 Tombstone 오발행 및 제외·정리 동기화 누락 방지
- **신규 헬퍼**: `server/services/sync_mutation_helper.py` (`notify_chapter_paragraphs_deleted`)
  - 부분 문단 삭제/제외 시 동일 회차(`url`)에 잔여 문단이 1건 이상 남아 있으면 `deleted_records`에 챕터 전체 Tombstone을 발행하지 않고, 대표 문단 1건의 `updated_at`만 갱신하여 원본 `timestamp`(오늘 번역 실적)를 보존한 채 모바일 증분 동기화(`/api/sync/pull`)가 최신 회차를 재전송하도록 정합화.
  - 잔여 문단이 `0`건이 된 경우에만 동일 트랜잭션(`conn_or_session`) 내에서 직접 `deleted_records(entity_type='chapter')` Tombstone을 기록해 SQLite 별도 커넥션 락 경합(`database is locked`)을 원천 제거.
- **적용 경로**: `server/routers/data_crud.py` (`delete_translations`), `server/services/separator_service.py` (`apply_separators_retroactively`), `server/routers/translation.py` (`exclude_translations`), `server/services/cleanup_trash_service.py` (`delete_cleanup_queue_items`), `server/services/translation_recovery.py` (`handle_verbatim_cleanup_items`).

### [A-2] 모바일 Push / 괄호 복원 / 일괄 승인 시 `timestamp` 보존·`updated_at` 갱신 및 `reading_logs` 멱등 Upsert
- **원본 실적 보호**: `server/routers/sync.py` (`push_changes_to_pc`), `server/routers/special_batch.py` (`batch_approve_staged`), `server/rule_classifier.py` (`batch_restore_brackets_in_db`, `PRAGMA table_info(translations)` 스키마 가드 포함)에서 수정 시 `timestamp` 덮어쓰기를 차단하고 `updated_at`만 최신 Unix Epoch(초)로 갱신.
- **독서 기록 중복 방지**: `server/models.py` (`ReadingLog` + `UniqueConstraint('date', 'book_title', name='uq_reading_logs_date_book')`), `server/server.py` 마이그레이션 시 기존 중복 행 정리 + `UNIQUE` 인덱스 부여, `server/routers/sync.py` (`INSERT ... ON CONFLICT(date, book_title) DO UPDATE` 멱등 업서트).
- **모바일 용어집 롤백**: `mobile_app/lib/services/local_db_service.dart`에 `glossary_undo_log` 스냅샷 기반 Undo 복원 구축.

### [A-3] 휴지통/정리 알림 타임스탬프 초(sec) 통일 & 백업 동결 오경보 방지
- `server/services/cleanup_trash_service.py`, `server/services/translation_recovery.py`에서 `TranslationTrash.deleted_at` 및 `CleanupNotification.created_at`/`dismissed_at`을 Unix Epoch **초(seconds)** 단위로 통일(`server/server.py` 기동 시 기존 밀리초 값 `> 10_000_000_000` 자동 정규화 마이그레이션 포함).
- 정리·삭제 경로 전반에 `record_legitimate_deletion()` 호출을 연동해 정상 정리 작업이 백업 무결성 감시에서 비정상 대량 삭제로 오판되어 백업이 동결되는 문제 차단.

### [A-4] 잠복 런타임/계약 버그 4종 수정
- `server/novel_queue.py`: 존재하지 않던 `send_ntfy` 임포트 제거 후 실제 `default_notify`로 교체.
- `server/services/translator_realtime_decisions.py`: 쿼터 요약 딕셔너리 키 불일치(`tpm_60s` → `tpm_current`) 수정.
- `server/routers/translation.py` & `extension/src/background/index.ts`: `_build_translate_response`에서 `recommended_turbo_delay_ms` 명시 반환 및 확장 프로그램 폴백 동기화.
- `server/notifications.py` & `server/services/book_service.py`: 알림 `click_url`을 상대 경로(`/viewer?url=...`)로 통일하고, `book_service.get_all_folders()`의 회차 수 산출을 동명 소제목(`幕間` 등) 누락 없는 `COUNT(DISTINCT url)` 기준으로 통일.

### [P-1] 번역 동기화·쿼터 조회 인덱스 & 단일 세션 워터마크 캐시
- `server/models.py` & `server/server.py`: `ix_translations_timestamp` 및 `COALESCE(updated_at, timestamp), url` 복합 표현식 인덱스 `ix_translations_sync_ts` 추가.
- `server/quota.py`: `_get_today_translation_stats` 단일 세션 쿼리 통합 및 `(bind_key, window_ts, max_id, max_ts, len(manual_folders))` 워터마크 + 3초 TTL 캐시(`invalidate_quota_cache`) 구현, 삭제·승인·동기화 경로에 무효화 연동.

---

## 2. Part 2 핵심 기능 1~4순위 구현

### [1순위] 작품별 인명/고유명사 사전 프롬프트 주입 & `hdTrans` 브릿지
- **신규 서비스**: `server/services/glossary_context_service.py`
  - `load_cached_character_rules`, `extract_matching_glossary` (청크 원문에 실제 등장하는 용어 최대 20건 추출), `format_glossary_prompt_block`, `get_book_hdtrans_names_file`, `sync_hdtrans_names_dict` (원자적 `RLock` + `os.replace()`로 작품별 `names.txt` 및 전역 `names_lanovel_auto.txt` 동기화).
- **연동**: `server/services/translation_engine.py` (`_build_translation_prompt`), `server/routers/translation.py` (`translate_texts`), `server/services/hdtrans_service.py` (`--names` 작품별 사전 경로 전달), `server/routers/db_editor.py` (규칙 저장/수정 시 캐시 무효화 및 `hdTrans` 자동 동기화).

### [2순위] 표준 EPUB 3.0 전자책 내보내기
- **신규 서비스**: `server/services/epub_builder_service.py` (`build_epub_bytes`, `render_novel_ruby_xhtml`)
  - Python 표준 라이브러리 `zipfile`만으로 `mimetype`(비압축 선두 배치)·`META-INF/container.xml`·`OEBPS/content.opf`·`nav.xhtml`·`toc.ncx`·장별 XHTML5 생성.
  - 6대 루비/방점 패턴(`<ruby><rp>(</rp><rt>...</rt><rp>)</rp></ruby>`, `.novel-bouten`) 및 `NovelIllustration`(`TOP`, `after_pid`, `END`) 인라인 삽화·커버 이미지/SVG 폴백·회차 범위(`start_ep`~`end_ep`) 슬라이싱 지원.
- **API & UI**: `server/routers/books.py` (`GET /api/books/{folder_name}/export/epub`), PC 서재(`server/templates/library.html`, `server/static/library.js`), Flutter(`mobile_app/lib/services/sync_service.dart` `downloadBookEpub`, `library_screen.dart`).

### [3순위] 실시간 크로스 디바이스 이어읽기 Handoff & 3-Way Diff 충돌 해결
- **실시간 Handoff**: `server/remote_control.py` (`reading_handoff`), `server/routers/remote.py` (`POST/GET /api/remote/handoff`), PC 뷰어(`server/templates/viewer.html`, `server/static/viewer.js`), 크롬 확장(`extension/src/ui/sidebar.ts`), 모바일(`mobile_app/lib/services/remote_control_service.dart`, `notification_service.dart`, `reader_screen.dart` `_getCurrentTopVisiblePid`, `library_screen.dart`, `settings_screen.dart`).
- **3-Way Diff 편집 충돌 감지**:
  - 서버: `server/routers/sync.py` (`PushPayload` 내 `before_translated`, `force_overwrite`, 서버 측 최신값과 불일치 시 덮어쓰지 않고 `conflicts` / `conflict_count` 반환).
  - 모바일: `mobile_app/lib/services/sync_service.dart` (`before_translated` 및 `queue_id` 전송 보존), `mobile_app/lib/ui/sync/sync_conflict_dialog.dart` (`SyncConflictDialog`, `TextDiffHelper` 기반 PC 유지 vs 모바일 강제 덮어쓰기 선택).

### [4순위] 5+1 통합 소설 플랫폼 어댑터 & 연재 신간 자동 워처
- **플랫폼 통합 패키지**: `server/platforms/` (`__init__.py`, `base.py` `PlatformWorkInfo`·`normalize_episode_key`, `adapters.py` Kakuyomu / Syosetu(ncode) / Nocturne / NovelUp+ / Alphapolis / Hameln URL 정규화 및 목차 수집 일원화).
  - `server/routers/toc_importer.py`, `server/novel_queue.py`가 공통 어댑터를 사용하도록 통합 (`http_get` 주입 호환 유지).
- **연재 신간 워처**:
  - DB 스키마(`server/models.py` & `server/server.py` `ALTER TABLE`): `book_activity`에 `watch_updates`, `auto_enqueue`, `overview_url`, `last_checked_at`, `remote_episode_count`, `new_episodes_count` 추가 및 `books.py::update_book_activity`를 `INSERT OR REPLACE`에서 `ON CONFLICT DO UPDATE`로 전환(워처 컬럼 보존).
  - 서비스/API/백그라운드 루프: `server/services/update_watcher_service.py` (`check_book_updates`, `check_all_watched_books`, `get_watcher_status_list`), `server/routers/books.py` (`PUT /api/books/{folder_name}/watch`, `POST /api/watcher/check`, `GET /api/watcher/status`), `server/server.py` 12시간 주기 감시 태스크.
  - UI/동기화: `server/routers/sync.py`, `server/templates/library.html`, `server/static/library.js`, `mobile_app/lib/models/book.dart`, `local_db_service.dart`, `sync_service.dart`, `library_screen.dart` (`NEW +N` 배지 및 구독 토글).

---

## 3. 검증 결과 (격리 임시 DB / 단위·통합 검증)

- **백엔드 타깃 스위트 (13개 파일, 총 108건 전부 통과)**:
  - 11개 스위트(`test_sync_integrity_fixes.py`, `test_glossary_and_epub.py`, `test_handoff_conflict_watcher.py`, `test_alphapolis_support.py`, `test_novelup_integration.py`, `test_censored_vs_normal_strict_parity.py`, `test_notifications.py`, `test_restore_brackets.py`, `test_sync_router.py`, `test_separators.py`, `test_novel_queue.py`): **85 passed**
  - `tests/test_snapshot_sync.py`: **1 passed**
  - `tests/test_decisions.py`: **22 passed**
- **크롬 확장 프로그램 (`extension/`)**:
  - `npm run typecheck`: 오류 없음 (`exit 0`)
  - `npm run test`: **31 passed** (`0 failed`)
  - `npm run build`: `content.js` (`331.3kb`), `background.js` (`25.7kb`) 빌드 성공
- **Flutter 모바일 (`mobile_app/`)**:
  - `flutter analyze`: **No issues found!**
  - `flutter test`: **55 passed** (`All tests passed!`)
