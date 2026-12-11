# LANOVEL 종합 코드베이스 기능 및 함수 레퍼런스 (Architectural & Functional Reference)

> **문서 목적**: AI 어시스턴트가 사용자 요구사항 및 구어체 지시를 입력받았을 때, 혼선이나 회귀(Regression) 없이 전체 아키텍처와 1:1 타깃 코드를 즉시 파악할 수 있도록 압축 정리한 단일 진실 공급원(SSOT) 기술 레퍼런스입니다.
> **최신 동기화 일자**: 2026-12-12 (`Gemini Nano Banana 3` REST 기반 워크스페이스 스킬 `novel-illustration`·프롬프트 프리셋·헬퍼·격리 테스트 재구축, 드래프트/캐릭터 시트 경로 `server/data/illustrations/` 내부 통합)

## 📚 레퍼런스 문서 구성 (반드시 함께 확인)

| 문서 | 역할 | 갱신 방식 |
| :--- | :--- | :--- |
| **`docs/codebase-functional-reference-2026-12-12.md`** (본 문서) | 현재 코드베이스 전체 아키텍처, 정책 불변 규칙, 모듈별 최신 함수·API 매핑 SSOT | 기능 수정/추가 시 최신 상태로 유지 및 파일명 날짜·버전 갱신 (이전 버전은 `docs/archive/reference/` 보관) |
| **`docs/feat-nano-banana-3-novel-illustration-skill-2026-12-12.md`** | `gemini-nano-banana-3` REST 기반 `novel-illustration` 스킬·헬퍼·테스트 재구축 및 실작품 삽화(`id=7`) 등록 리포트 | 작업 완료 리포트 |
| **`docs/chore-remove-qwen-illustration-skills-2026-12-10.md`** | 삭제된 `Qwen-Image-2.1`/`ComfyUI` 이미지 생성 스킬·헬퍼·테스트 정리 및 기존 삽화 보존 내역 | 작업 완료 리포트 |
| **`docs/reference/intent-routing-dictionary.md`** | 사용자 구어체 발화 ↔ 코드·문서 1:1 매핑 및 작업 이력 색인 | 작업 완료 시 표 최상단에 1행 추가 (파일명 고정) |
| **`docs/feat-sentinel-integrity-radar-hud-ext-2026-12-08.md`** | #7 개고·삭제 감지기, #8 무결성 레이더·건강도 바, Status HUD 확장팩 상세 구현 문서 | 기능 검증 완료 리포트 |
| **`docs/design-runway-autopilot-2026-12-08.md`** | #4 소멸 쿼터 Runway 예측 프리페처(서버 헤드리스 직접 번역) 세부 설계서 | 구현 착수 시 참조·갱신 |
| `docs/archive/reference/` | 과거 시점(`2026-11-16` ~ `2026-12-10`) 레퍼런스 스냅샷 보관소 | 아카이빙 전용 (수정 안 함) |

> ⚠️ **최상단 맵을 확인한 뒤에도 세부 구현·파라미터가 필요하면 반드시 해당 파일과 최근 작업 문서(`docs/*.md`)를 직접 읽어 검증하십시오.**

---

## ⚡ 빠른 탐색용 핵심 모듈 & 라우터 맵 (Fast Lookup)

| 구분 | 파일 경로 | 핵심 역할 및 주요 함수/클래스 |
| :--- | :--- | :--- |
| **데스크톱** | `main.py` | PyWebView 윈도우 + 시스템 트레이(`Pystray`) + 서버/셀러리 서브프로세스 수명주기 관리 |
| **설정/연결** | `server/settings.py` | Pydantic 환경변수 (.env), Gemini 모델(`gemini-3.5-flash-lite`), 포트(8001), `backup_dir`(`BACKUP_DIR` 오버라이드), CORS 허용 출처, 보안 토큰 해시 |
| **보안 코어** | `server/security.py` | PBKDF2-HMAC-SHA256 (10만 회 솔트 해시), `verify_token` 상수 시간 비교, `is_safe_external_url` SSRF 사설망 방어 |
| **DB 코어** | `server/database.py` | SQLite WAL 모드, `busy_timeout=5000`, `REGEXP`, `TO_QUOTA_DATE`, `TO_QUOTA_HOUR`(`TO_KST_HOUR`), `TO_QUOTA_DOW` 주입, `PROTECTED_TABLES` (`novel_illustrations`, `decision_call_logs`, `decision_evaluations`, `remote_toc_snapshots`, `integrity_undo_logs` 포함), SQLAlchemy 세션 제너레이터 |
| **DB 백업** | `server/backup_utils.py` | **크로스 드라이브 SSD 로컬 스테이징 검증·순차 이동 백업**: `create_unified_backup`(`staging_dir`, 쿨다운·스마트 스킵·음수 역전 감지), `_is_same_filesystem`(다른 드라이브 시 소스 측 `.backup_staging`에서 생성·`PRAGMA integrity_check` 완료 후 `_transfer_verified_backup` 8 MB 순차 스트리밍·`fsync`·`os.replace` 원자적 저장), `perform_sqlite_backup`(`PRAGMA journal_mode=DELETE` 단일 파일 정규화), `_cleanup_sqlite_temp_files`, `rotate_backups`, `get_db_metrics`, `record_legitimate_deletion`, `record_tombstone` |
| **ORM 모델** | `server/models.py` | `Translation`(`ix_translations_timestamp`, `ix_translations_updated_at`, 복합 동기화 인덱스 `ix_translations_sync_ts`), `DeletedRecord`, `BookActivity`(`is_visible`, 연재 워처 컬럼 `watch_updates`·`auto_enqueue`·`overview_url`·`last_checked_at`·`remote_episode_count`·`new_episodes_count` 및 **감시 카운트 `missing_episodes_count`·`revised_episodes_count`·`takedown_alert`**), **`RemoteTocSnapshot`(`remote_toc_snapshots`, 원격 회차 `updated_at`/`is_revised`/상태 추적)**, **`IntegrityUndoLog`(`integrity_undo_logs`, PID 밀림 복구·차분 재번역 1클릭 Undo 스냅샷)**, `ReadingLog`(`uq_reading_logs_date_book`), `ManualTranslationNovel`(**원문 수집기 `/raw_collector` 전용 검열·별도 서재 레지스트리**), `SentenceHighlight`(**태블릿 전용 원문 대조 수정 대기 마킹**), `NovelIllustration`(**회차 본문 인라인 삽화 메타데이터**), `NovelSeparatorSetting`, `TranslationTrash`, `ExcludedSentence`, `SpecialBatchQueue`, `ApiCallLog`, `DecisionCallLog`, `DecisionEvaluation`, `RemoteSetting`(`decisions_web_traversal_state` 포함), `CleanupNotification` 등 29개 모델 클래스 |
| **Decisions 허브** | `server/routers/decisions.py`<br>`server/services/decision_client.py`<br>`server/services/decision_modules.py`<br>`server/services/decision_web_inspector.py`<br>`server/services/translator_realtime_decisions.py`<br>`server/templates/decisions.html` | **Gemini Decisions API (`gemini-decision-1`) 전용 관제 허브 v2(`/decisions`) & 실시간 번역 보조(`tpm_current` 쿼터 가드 수정)**: **8대 코어 모듈(`ai_review_triage`, `semantic_audit`, `ruby_paren_audit` 등)** + **3대 원문 웹페이지 방문 특화 모듈(`web_ruby_audit`, `web_illustration_scan`, `web_page_audit`)**, 원문 웹 전용 가나다순 작품 단위 순회 & 검열 서재 예외 방문, 공용 루비·괄호 치환(`suggest_ruby_paren_rewrite`), 모듈 안전 리셋, `DecisionRateLimiter`(60s `180 RPM`/`47,500 TPM`), 300s TTL 풀스캔 캐시, `GET /api/decisions/status`, `reserve_rpd` & 초기화 정각 자동 중지, Auto-Sweep & Pass-2 저신뢰 Clean 재확인, 공통 1회 반분할(`run_with_one_half_split`), `_step_separator_detect` 매핑, 100% DB Undo, 실시간 `run_realtime_precheck` / `run_realtime_postcheck_sync` |
| **개고·삭제 감시기 & 무결성 레이더 (#7·#8)** | `server/routers/integrity.py`<br>`server/services/revision_sentinel_service.py`<br>`server/services/integrity_radar_service.py` | **#7 개고·서적화 삭제 감지기 & 차분 재번역**: `parse_remote_timestamp`, `recompute_book_revision_counts`, `sync_remote_toc_snapshots`(부분/빈 스크래핑 방어 `prev>=5 & now==0`, `_same_work` 동일 작품 격리), `list_revision_alerts`, `acknowledge_revision_alerts`, `start_emergency_evacuation`(`register_manual=False` 0-RPD 원문 피난), `compute_episode_delta_diff`, `apply_episode_delta_retranslation`(2단계 `__tmp_delta_*` PID 리매핑·`timestamp` 보존·`hdtrans`/`gemini`/`raw_only`·`delete_removed` 휴지통 이동·검수 잠금 403), `list_integrity_undo_batches`, `undo_integrity_batch`.<br>**#8 0-RPD 수치·단위 오기 & PID 밀림 레이더 + 건강도 API**: `detect_prose_numeric_drift`(`scale_mismatch`/`unit_mismatch`/`kv_numeric_drift`/`kanji_scale_mismatch`/`digit_mismatch` + `2000↔2천`·`10960↔1만 960`·`5千万円↔5천만 엔`·`0264↔264`·`15時↔오후 3시`·`万が一` 오탐 차단), `detect_episode_pid_shift`(`_row_pid_sort_key` 숫자 정렬), `preview_episode_shift`, `apply_episode_shift`, `scan_library_integrity`(120s TTL 캐시), `verify_drift_items_with_decisions`(최대 20건 `integrity_numeric_audit`), `get_book_chapter_health`(60s TTL 캐시, `defect_score` 기반 등급 분리로 100% `hdTrans` 깨끗한 회차를 `warn` 대신 `hdtrans` `85점` 유지), `invalidate_integrity_cache`.<br>**API**: `/api/integrity/{scan,shift/preview,shift/apply,shift/undo/{batch_id},undo-batches,verify-decisions,whitelist}`, `/api/books/{folder_name}/health`, `/api/revisions/{alerts,ack,evacuate,diff,apply-delta,undo/{batch_id}}` |
| **RPD 이력 허브** | `server/routers/rpd.py`<br>`server/templates/rpd_history.html` | **확정 실측 RPD 일별 이력 전용 허브(`/rpd`)**: `GET /rpd`, `GET /api/rpd/history`, `GET /api/rpd/day/{quota_date}`, 일별 스택 바 차트(`200`/`503`/`429`), 효율 배지 및 CSV 내보내기 |
| **본문 삽화** | `server/routers/illustrations.py`<br>`server/services/illustration_service.py` | **소설 회차 인라인 삽화 API & 이미지 저장소**: `GET/POST /api/illustrations`, `PUT/DELETE /api/illustrations/{id}`, `GET /api/illustrations/book/{book}/chapters|pids`, `GET /api/illustrations/{id}/image` |
| **상태창 HUD (+확장팩)** | `server/services/status_window_service.py`<br>`server/static/status_hud.js`<br>`mobile_app/lib/models/status_window.dart`<br>`mobile_app/lib/services/status_window_parser.dart`<br>`mobile_app/lib/ui/viewer/status_hud_card.dart`<br>`tests/fixtures/status_window_vectors.json` | **비파괴 뷰 레이어 LitRPG 상태창·감정·프로필 + 확장 4종(`quest` 의뢰서, `thread` 2ch/스레, `chat` `dm`/`stream`, `letter` 서한/왕명서) & 스탯 Diff**: Python/JS/Dart 3언어 공통 벡터 SSOT 기반 1:1 파싱(`detect_status_blocks`, `detect_numeric_drift`, `compute_status_diff`), 확장 4종은 `entity_key == ""`로 스탯 Diff(`GET /api/books/{folder_name}/status-snapshots`) 간섭 배제, 웹 뷰어(`<article>`/`<details>`/DM·스레·퀘스트·서한 카드)·모바일 `StatusHudCard`·EPUB 3.0(`format_status_hud`) 일괄 연동 |
| **하이라이트/마킹** | `server/routers/highlights.py` | **태블릿 원문 대조 수정 대기 마킹 라우터**: `GET /api/highlights`, `GET /api/highlights/counts`, `POST /api/highlights`, `POST /api/highlights/resolve`, `DELETE /api/highlights/{id}` |
| **RPM 관리** | `server/services/rpm_manager.py` | **2단계 슬라이딩 윈도우(API 60초 + 회차 5분)**, [`proactive_rpm_rest`](file:///C:/LANOVEL/server/services/rpm_manager.py), `_SESSION_LOCK` 세션 재생성(`get_gemini_session`, `recycle_gemini_session`), [`calculate_episode_adaptive_delay`](file:///C:/LANOVEL/server/services/rpm_manager.py) |
| **품질/복원** | `server/rule_classifier.py` | 100% 룰베이스 번역 품질 분류(규칙 1~4), 대사 괄호 자동 복원([`restore_brackets`](file:///C:/LANOVEL/server/rule_classifier.py)) 및 `batch_restore_brackets_in_db` |
| **알림/현황판** | `server/notifications.py`<br>`server/routers/notifications.py` | 배민 스타일 단일 번역 현황판([`update_translation_status`](file:///C:/LANOVEL/server/notifications.py)), 상대 경로 `click_url`, SSE 스트림, Gemini API 오류 통계, `get_translation_status`, `/api/notifications/summary`, `/api/status/summary` |
| **쿼터 관리** | `server/quota.py` | LA 자정 윈도우 기반 `get_quota_summary`, `compute_rpd_efficiency`, `get_today_api_call_breakdown`, `_get_today_translation_stats`(3초 TTL 캐시), `invalidate_quota_cache`, `get_rpd_cumulative_stats`, `get_rpd_daily_history`, `get_decision_quota_summary`, `get_decision_analytics_stats` |
| **서버 코어** | `server/server.py`<br>`server/routers/ui.py` | **26개 라우터 등록(`integrity.router` 포함, `ui`는 `/`, `/m`, `/library`, `/viewer`, `/admin`, `/v2`, `/v2/{full_path:path}` 서빙)**, `lanovel_security_middleware`, FTS5 트리거, 기동 시 `book_activity` 워처·감시 컬럼(`missing_episodes_count`/`revised_episodes_count`/`takedown_alert`) 부가 마이그레이션, 30분 괄호복원·백업·큐 루프·12시간 연재 워처 루프 |
| **번역 엔진** | `server/routers/translation.py` | Gemini 호출, RPM/버스트 3초 가드(`_QuotaStopState.check_and_update`), `glossary_context_service` 주입, `force_hdtrans` 직접 번역, `censored_overload_state`, `/translations/excluded_list`, `/translations/find_replace*` |
| **번역 엔진 코어** | `server/services/translation_engine.py`<br>`server/services/translation_recovery.py`<br>`server/services/glossary_context_service.py` | `TRANSLATION_SYSTEM_INSTRUCTION`, `_build_translation_prompt`, `glossary_context_service` (`extract_matching_glossary`, `sync_hdtrans_names_dict`), [`post_process_translated_text`](file:///C:/LANOVEL/server/services/translation_engine.py), `call_gemini_api`, `_recover_verbatim_items`, `handle_verbatim_cleanup_items`, `_translate_sub_batch_with_safety_split` |
| **관리자 통계** | `server/routers/admin.py` | `GET /admin/analytics` & `GET /admin/analytics/novel` (일별 확정 실측, RPD 누적/마감 요약, 효율·처리량) |
| **데이터 CRUD / 동기화 변이** | `server/routers/data_crud.py`<br>`server/services/sync_mutation_helper.py`<br>`server/services/cleanup_trash_service.py`<br>`server/services/chapter_service.py` | FTS5 검색, `upsert_translations`/`move_translations`/`delete_translations`(**`invalidate_integrity_cache` 무결성·건강도 캐시 무효화 훅 추가**), `notify_chapter_paragraphs_deleted`, `cleanup_trash_service`, 관리자 3-Tier 지연 로딩, `clean_chapter_title` |
| **사전/코퍼스** | `server/routers/dictionary.py`<br>`server/services/dictionary_service.py` | 100% No-AI 사전 연동 및 누적 코퍼스 검색 (`GET /api/dictionary/lookup`, `GET /api/dictionary/links`) |
| **서재/책 & EPUB & 연재 워처** | `server/routers/books.py`<br>`server/services/book_service.py`<br>`server/services/epub_builder_service.py`<br>`server/services/update_watcher_service.py` | `get_all_folders`, `DELETE /api/folders/{folder_name:path}`(**`remote_toc_snapshots` 함께 정리**), `build_epub_bytes`(**확장 HUD 카드 4종 XHTML5 렌더링 포함**), `/status-snapshots`, **연재 워처 `check_book_updates` (`sync_remote_toc_snapshots` 연동·404/410 `novel_takedown`·개고 `novel_revision` 알림·`get_watcher_status_list` `takedown_alert`/카운트 반환)**, `update_book_activity` |
| **통합 플랫폼 & 목차 파서** | `server/platforms/` (`base.py`, `adapters.py`)<br>`server/routers/toc_importer.py` | **5+1 통합 플랫폼 어댑터(`updated_at`, `is_revised` 메타데이터 추출 포함)**: Kakuyomu(`__NEXT_DATA__`), Syosetu/Nocturne(`_extract_syosetu_update_meta`), NovelUp+, Alphapolis(`#app-cover-data`), Hameln |
| **동기화** | `server/routers/sync.py` | `/ping`, `/full-pack`, `/pull`, `/push`(3-Way Diff `conflicts` 감지·`reading_logs` `ON CONFLICT` 멱등 업서트), `/rescue-from-mobile` |
| **앱 배포** | `server/routers/app_release.py`<br>`tests/test_app_release.py` | 모바일 OTA 무선 자동 업데이트: `/api/app/version`, `/api/app/download`, `/api/app/broadcast_update`, `/download` |
| **구분선 / URL 설정** | `server/services/separator_service.py`<br>`server/routers/separators.py`<br>`server/routers/url_config.py` | 구분선 CRUD, 다중 구분선 경계 판별 & Decisions 유동 검증 소급 적용·Undo(`/retro_batches`, `/retro_undo`), `/api/novel_info`, `/api/urls/apply_status` |
| **원격 허브 & 큐 러너** | `server/routers/remote.py`<br>`server/remote_control.py`<br>`server/novel_queue.py` | 모바일/웹 리모컨 API, 실시간 이어읽기 Handoff(`/api/remote/handoff`), 연속 번역 큐, 신데렐라 모드 |
| **원문 수집기 & hdTrans** | `server/routers/collector.py`<br>`server/services/collector_service.py`<br>`server/services/hdtrans_service.py`<br>`server/templates/raw_collector.html` | **`RawCollectorRunner.start_collection`/`_run_collection_worker`에 `register_manual: bool = True` 지원(0-RPD 긴급 피난 시 `register_manual=False`로 `ManualTranslationNovel` 편입 없이 수집 + `normalize_episode_key` 중복 방지)**, `hdtrans_service` `--names` 연동 |
| **인명·용어 교정기** | `server/routers/db_editor.py`<br>`server/templates/db_editor.html`<br>`mobile_app/lib/ui/glossary/character_fixer_screen.dart` | 인명·고유명사 검수 & 추천 엔진, 규칙 변경 시 `glossary_context_service` & `hdtrans` 사전 자동 동기화 |
| **특별 적재** | `server/routers/special_batch.py` | 배치 번역 검수 UI(`/special_batch`), 원본 `timestamp` 보존·`strip_html_hallucinations` 정제 |
| **미분류 보관소** | `server/routers/unclassified.py` | 미분류 소설 보관함, 글자/밀도 집계, 폴더 예약·귀속(`assign_unclassified_novel_folder`) |
| **AI 검수 파이프라인** | `server/routers/ai_review.py`<br>`scripts/fetch_unreviewed.py`<br>`scripts/run_ai_review_batch.py` | AI 검수 큐 & 대량 배치 적재 엔진 |
| **크롬 확장** | `extension/` | `background/index.ts`, `content.ts`, `core/{turbo,separators,page_translator,filters,ruby_renderer,dom_applier,retry_policy}.ts`, `ui/{sidebar,separator_panel,key_nav,toc_quick_jump}.ts`, `scrapers/alphapolis.ts`, `background/remote_ws.ts`, `content.css` |
| **모바일 앱 (Flutter)** | `mobile_app/lib/`<br>`mobile_app/shaders/` | `Book`, `StatusWindowBlock`(**`quest`/`thread`/`chat`/`letter` + `chatMode` 확장**)/`StatusWindowParser`/`StatusHudCard`(**4종 카드 UI·오프라인 60화 스캔 Diff**), `LocalDbService`, `SyncService`, `SyncConflictDialog`, `RemoteControlService`, `NotificationService`, `ReaderScreen`, `LibraryScreen`, `SettingsScreen`, `NovelRubyText`, `DecisionsHubScreen` |
| **웹 프론트 (V2 + V1)** | **Admin V2 (`/v2`)**: `frontend/src/` → `server/static/v2/`<br>**V1 웹**: `server/templates/{library,library_mobile,admin,decisions,rpd_history,viewer}.html`<br>`server/static/{library,library_mobile,viewer,status_hud}.{js,css}`, `admin/*` | **Admin V2 (`/v2`, Svelte 5 + TypeScript + Vite)**:<br>- **Shell & 딥링크**: `CyberRail`(`integrity` 무결성 레이더 메뉴·`revisionAlertCount` Ruby 배지), `app.svelte.ts`(`revisionAlertCount`, `integrityInitialTab`/`integrityInitialFolder`), `router.svelte.ts`(`V2Route` `'integrity'` & `/v2/integrity`), `App.svelte`, `CommandPalette`(`> radar` 퀵점프), `TelemetryHud`, `AppReleaseModal`<br>- **신규 워크스페이스 `IntegrityView.svelte`**: 3탭(`수치·단위 오기` 최대 20건 Decisions 검증·인라인 편집·화이트리스트 / `PID 밀림` `<dialog>` 좌우 대조 미리보기·적용 / `개고·삭제 감시` 0-RPD 원문 피난·`<dialog>` Delta Diff & `hdtrans`/`gemini`/`raw_only` 선택 적용), 상단 1클릭 Undo 배치 바<br>- **브라우저·서랍·뷰어 건강도 UI**: `NovelExplorerPane.svelte`(폴더 확장 시 `/api/books/{folder}/health` 지연 조회 + 3px 좌측 건강도 바 `good`/`hdtrans`/`warn`/`bad` & 툴팁), `BookSettingsDrawer.svelte`(삭제/개고 카운트·`takedown_alert` 배너·`긴급 0-RPD 원문 피난` 버튼), **웹 뷰어(`/viewer` `viewer.js`/`viewer.css`)** 목차 건강도 바 및 확장 HUD 4종 카드 렌더링 |
| **스킬/빌드 자동화** | `.agents/skills/`<br>`scripts/setup_mobile.ps1`<br>`scripts/check_all.ps1`<br>`tests/test_novel_illustration_helper.py` | **`novel-illustration`**(`gemini-nano-banana-3` REST `generateContent` 헬퍼 `novel_scene_helper.py`: `env-check`, `books`, `chapters`, `scene`, `generate`, `character-save`/`character-list`, `register-illustration` + 드래프트/레지스트리 `server/data/illustrations/` 내부 관리), `mobile-release-build`, `novel-lookup` 워크스페이스 스킬 및 품질 게이트 |

---

## 1. 시스템 전체 아키텍처 및 데이터 흐름

```
[ 웹소설 플랫폼 (Kakuyomu / Syosetu·Nocturne / NovelUp+ / Hameln / Alphapolis) ]
           ▲
           │ DOM/JSON 파싱 (updated_at / is_revised 메타데이터 포함) + 원문 수집/피난(0-RPD)
           ▼
[ 크롬 확장 프로그램 (extension/src/ -> build.js -> extension/content.js & background.js) ]
           │ HTTP / WS
           ▼
[ FastAPI 백엔드 서버 (server/server.py: 8001 포트, 26개 라우터) ]  ◀──▶  [ Admin V2 SPA (/v2, frontend/ -> server/static/v2/) ]
     - server/routers/integrity.py + revision_sentinel_service.py + integrity_radar_service.py
       (#7 TOC 스냅샷·Takedown·0-RPD 피난·Delta Diff/Undo + #8 0-RPD 수치/PID 밀림·Decisions 20건·건강도 API)
     - server/routers/ui.py & books.py & update_watcher_service.py (12h 워처 + 4종 확장 HUD + 건강도 컬러 바)
     - server/services/status_window_service.py & epub_builder_service.py (status/quest/thread/chat/letter + EPUB 3.0)
     - server/routers/{decisions,rpd,translation,data_crud,unclassified,sync,remote,collector,illustrations}.py
           ▲                                          │
           │ ORM + WAL + sync_ts + 스냅샷/Undo         │ 무음 증분/3-Way 충돌 동기화 & Handoff/EPUB/OTA
           ▼                                          ▼
[ SQLite DB & 데이터 (server/translations.db, BACKUP_DIR) ]      [ 모바일 / 태블릿 (mobile_app/lib/) ]
     - translations, book_activity(+감시카운트)                - SyncConflictDialog, Handoff, EPUB 다운로드
     - remote_toc_snapshots, integrity_undo_logs              - StatusHudCard(status/quest/thread/chat/letter)
```

---

## 2. 핵심 정책 및 불변 규칙 (Invariants)
1. **원본 번역 일시(`timestamp`) 불변 & 증분 동기화 키 분리**: 기존 번역 수정·일괄 승인·괄호 복원·모바일 Push·제외 문장 복원·PID 밀림 회전 복구·Delta 차분 리매핑 시 미변경/기존 행의 원본 `timestamp`는 보존하고 `updated_at`만 갱신한다. 부분 삭제/제외 시 챕터 Tombstone을 발행하지 않고, 완전 삭제 시 동일 트랜잭션 내에서 `deleted_records`를 기록한다.
2. **타임스탬프 단위 표준화**: `TranslationTrash.deleted_at`, `CleanupNotification.created_at`/`dismissed_at`, `DeletedRecord.deleted_at`, `Translation.timestamp`/`updated_at`, `RemoteTocSnapshot.*_at`, `IntegrityUndoLog.*_at`은 모두 **Unix Epoch 초(seconds)** 단위로 저장한다.
3. **`book_activity` 부분 업데이트 보호**: 연재 워처 및 감시 컬럼 보존을 위해 `INSERT OR REPLACE`를 금지하고 `ON CONFLICT(folderName) DO UPDATE SET`을 사용한다.
4. **운영 DB 안전 & 테스트 격리**: 모든 테스트는 `tests/conftest.py` 격리 임시 DB 또는 `:memory:`에서만 실행하며 `server/translations.db`에 대한 파괴적 SQL이나 쓰기 모드를 전면 금지한다. DB 검증은 `?mode=ro` + `PRAGMA query_only = ON` 읽기 전용으로만 수행한다.
5. **상태창 HUD 비파괴 뷰 레이어 & 스포일러-제로**: `status_window_service.py`·`status_hud.js`·`status_window_parser.dart`는 `translations.translated` 원문 DB를 변경하지 않는다. 확장 카드 4종(`quest`, `thread`, `chat`, `letter`)은 항상 `entity_key == ""`로 반환해 RPG `status` 스탯 Diff(`/status-snapshots`)에 절대 간섭하지 않는다.
6. **개고 감시 부분 스크래핑 방어 & 0-RPD 긴급 피난 서재 격리**: `sync_remote_toc_snapshots`는 직전 원격 회차 `>= 5`에서 빈 목차(`0`)가 수신되면 일괄 `missing` 판정을 보류하고(`partial_scrape_guarded`), 타 작품 URL 오탐을 `_same_work`로 차단한다. 긴급 원문 피난(`POST /api/revisions/evacuate`)은 기본 `register_manual=False`로 기존 작품 서재 분류(일반/검열)를 임의 변경하지 않는다.
7. **0-RPD 무결성 레이더 검수 잠금 & Undo 보장**: `apply_episode_shift`와 `apply_episode_delta_retranslation` 및 `undo_integrity_batch`는 모두 `reviewed_service` 검수 잠금 시 HTTP 403으로 차단하며, 변경 전 상태를 `integrity_undo_logs`에 저장해 1클릭 Undo를 보장한다. 수동 Decisions 검증(`verify-decisions`)은 1회 최대 20건으로 제한한다.
