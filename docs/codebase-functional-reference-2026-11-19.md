# LANOVEL 종합 코드베이스 기능 및 함수 레퍼런스 (Architectural & Functional Reference)

> **문서 목적**: AI 어시스턴트가 사용자 요구사항 및 구어체 지시를 입력받았을 때, 혼선이나 회귀(Regression) 없이 전체 아키텍처와 1:1 타깃 코드를 즉시 파악할 수 있도록 압축 정리한 단일 진실 공급원(SSOT) 기술 레퍼런스입니다.
> **최신 동기화 일자**: 2026-11-19 (디시전 허브 전용 누적·일별 통계 모달 구축 및 `/admin` 번역 관리 통계 모달과 상호 원클릭 전환 연동)

## 📚 레퍼런스 문서 구성 (반드시 함께 확인)

| 문서 | 역할 | 갱신 방식 |
| :--- | :--- | :--- |
| **본 문서** `docs/codebase-functional-reference-YYYY-MM-DD.md` | 모듈·라우터 맵(Fast Lookup) + 시스템 아키텍처/데이터 흐름 = **현재 상태 스냅샷** | 구조·함수·API 변경 시 해당 행을 **덮어써서** 최신화 (이력 누적 금지) 후 파일명 날짜/접미사 갱신 |
| [`docs/reference/intent-routing-dictionary.md`](reference/intent-routing-dictionary.md) | 사용자 발화 ↔ 관련 파일·함수 1:1 매핑 사전 = **작업 이력 색인** | 작업 완료 시 표 **최상단에 1행 추가** (파일명 고정, 날짜 갱신 불필요) |
| `docs/archive/reference/` | 과거 레퍼런스 버전 보관소 | 새 버전 생성 시 직전 버전을 이곳으로 `git mv` (삭제 금지) |
| `docs/[기능]-[YYYY-MM-DD].md` | 개별 변경 작업 상세 문서 | 작업 단위로 신규 생성 |

> [!NOTE]
> 최근 작업 이력의 상세 맥락(배경, 원인, 수정 내역)은 발화-코드 매핑 사전과 개별 작업 문서를 참조하십시오. 본 문서에는 "지금 코드가 어떻게 생겼는가"만 유지합니다.

---

## ⚡ 빠른 탐색용 핵심 모듈 & 라우터 맵 (Fast Lookup)

| 구분 | 파일 경로 | 핵심 역할 및 주요 함수/클래스 |
| :--- | :--- | :--- |
| **통합 허브** | `C:\ServerHub\server_hub.pyw`<br>`C:\ServerHub\log_viewer.pyw`<br>`C:\ServerHub\hub_utils.py` | **공동 서버 관리 트레이 & 실시간 모니터링**: LANOVEL(8001) + ASMR Vault(8000) 동시 제어, Windows Named Mutex 단일 인스턴스 보장, `kill_by_port` 포트 기반 프로세스 종료, `rotate_log_file` 자동 로테이션, `SO_LINGER` 소켓 `TIME_WAIT` 방지, LANOVEL venv 표준 바인딩 |
| **데스크톱** | `main.py` | PyWebView 윈도우 + 시스템 트레이(`Pystray`) + 서버/셀러리 서브프로세스 수명주기 관리 |
| **설정/연결** | `server/settings.py` | Pydantic 환경변수 (.env), Gemini 모델(`gemini-3.5-flash-lite`), 포트(8001), CORS 허용 출처, 보안 토큰 해시 |
| **보안 코어** | `server/security.py` | PBKDF2-HMAC-SHA256 (10만 회 솔트 해시), `verify_token` 상수 시간 비교, `is_safe_external_url` SSRF 사설망 방어 |
| **DB 코어** | `server/database.py` | SQLite WAL 모드, `busy_timeout=5000`, `REGEXP`, `TO_QUOTA_DATE`, `TO_QUOTA_HOUR`(`TO_KST_HOUR`), `TO_QUOTA_DOW` 주입, `PROTECTED_TABLES` (`novel_illustrations`, `decision_call_logs`, `decision_evaluations` 포함), SQLAlchemy 세션 제너레이터 |
| **ORM 모델** | `server/models.py` | `Translation`, `DeletedRecord`, `BookActivity`(`is_visible` 포함), `ManualTranslationNovel`(**원문 수집기 `/raw_collector` 전용 검열·별도 서재 레지스트리**), `SentenceHighlight`(**태블릿 전용 원문 대조 수정 대기 마킹**), `NovelIllustration`(**회차 본문 인라인 삽화 메타데이터**), `NovelSeparatorSetting`, `TranslationTrash`, `ExcludedSentence`, `SpecialBatchQueue`, `ApiCallLog`, `DecisionCallLog`, `DecisionEvaluation`, `CleanupNotification` 등 26개 모델 클래스 |
| **Decisions 허브** | `server/routers/decisions.py`<br>`server/services/decision_client.py`<br>`server/services/decision_modules.py`<br>`server/templates/decisions.html` | **Gemini Decisions API (`gemini-decision-1`) 전용 관제 허브(`/decisions`)**: 1~4번 7대 모듈(`ai_review_triage`, `separator_detect`, `semantic_audit`, `reretranslate_routing`, `character_disambig`, `book_tagging`, `illustration_match`) 실시간 ROI 효율순 자동 정렬, `DecisionRateLimiter`(60s `180 RPM`/`42,000 TPM`), `reserve_rpd` 기반 남는 RPD 효율순 백그라운드 Auto-Sweep(`run_decisions_sweep_bg`), **검열 서재(`ManualTranslationNovel`, 원문수집기 등록 소설)만 제외(`_get_excluded_decision_folders`, `_apply_safe_translation_filter`)**, **전 7대 모듈 `prohibited_content`/안전 차단 시 딱 1회 반분할 후 실패 묶음(또는 양쪽 실패)은 DB 대기열 유지(`defer`) 및 `skip_keys_by_module` 기반 다음 묶음·대상 자동 이동(`_run_with_one_half_split`, `_execute_batch_with_single_safety_split`, `_execute_context_with_single_safety_split`)**, 호출별 API 사용량 로그, 판정 결과 수동/일괄 DB 반영, **허브 내 독립 통계 모달(`#decisionStatsModal` · `GET /api/decisions/analytics`, `GET /api/decisions/analytics/day/{quota_date}`) 및 번역 관리 통계 모달과 상호 원클릭 전환** |
| **RPD 이력 허브** | `server/routers/rpd.py`<br>`server/templates/rpd_history.html` | **확정 실측 RPD 일별 이력 전용 허브(`/rpd`)**: `GET /rpd`, `GET /api/rpd/history`(`days`/`month`/`status_filter`), `GET /api/rpd/day/{quota_date}` (24시간대별·모델별 드릴다운), 현재/직전 마감 주기·누적 실측 요약 카드, 일별 스택 바 차트(`200`/`503`/`429`), CSV 내보내기 |
| **본문 삽화** | `server/routers/illustrations.py`<br>`server/services/illustration_service.py` | **소설 회차 인라인 삽화 API & 이미지 저장소**: `GET/POST /api/illustrations` (Base64 업로드 + 루프백 전용 `source_path`), `PUT/DELETE /api/illustrations/{id}` (`DeletedRecord(entity_type="illustration")` 기록), `GET /api/illustrations/book/{book}/chapters|pids`, `GET /api/illustrations/{id}/image` (`FileResponse`, Pillow 검증/20MB 상한/경로 탈출 차단) |
| **하이라이트/마킹** | `server/routers/highlights.py` | **태블릿 원문 대조 수정 대기 마킹 라우터**: `GET /api/highlights` (미해결 마킹 목록 조회), `GET /api/highlights/counts` (소설별 미해결 마킹 건수 딕셔너리), `POST /api/highlights` (단건/일괄 하이라이트 생성), `POST /api/highlights/resolve` (수정 완료 마킹 해제), `DELETE /api/highlights/{id}` |
| **RPM 관리** | `server/services/rpm_manager.py` | **2단계 슬라이딩 윈도우(API 60초 + 회차 5분)**, 최근 회차 가중 적응형 휴식([`proactive_rpm_rest`](file:///C:/LANOVEL/server/services/rpm_manager.py)), **`_SESSION_LOCK` 기반 스레드 안전 세션 소켓 재생성(`get_gemini_session`, `recycle_gemini_session`)**, 회차 기반 가변 딜레이 계산([`calculate_episode_adaptive_delay`](file:///C:/LANOVEL/server/services/rpm_manager.py)) |
| **품질/복원** | `server/rule_classifier.py` | 100% 룰베이스 번역 품질 분류(규칙 1~4), 대사 괄호(`「%」`) 자동 복원([`restore_brackets`](file:///C:/LANOVEL/server/rule_classifier.py)) |
| **알림/현황판** | `server/notifications.py` | 배민 스타일 단일 번역 현황판([`update_translation_status`](file:///C:/LANOVEL/server/notifications.py)), Gemini API 오류 통계, 인메모리 버퍼 & SSE 스트림, **정각 리셋 및 비활성 시 `percentage` 최신 쿼터 동기화([`get_translation_status`](file:///C:/LANOVEL/server/notifications.py))** |
| **쿼터 관리** | `server/quota.py` | **Gemini API 일일 쿼터 & 타임존·RPD 실측 이력 SSOT**: `zoneinfo("America/Los_Angeles")` 기반 `is_us_dst`, LA 자정 윈도우(`get_current_quota_window_start`, `get_next_quota_reset_dt`, `get_quota_summary`), **확정 실측 누적·현재/직전 주기 요약([`get_rpd_cumulative_stats`](file:///C:/LANOVEL/server/quota.py))**, **일별/24시간별 RPD 이력([`get_rpd_daily_history`](file:///C:/LANOVEL/server/quota.py), [`get_rpd_day_detail`](file:///C:/LANOVEL/server/quota.py))**, **번역 RPD(500)와 Decisions RPD(10,000) 완전 분리([`get_today_api_call_count`](file:///C:/LANOVEL/server/quota.py), [`get_decision_quota_summary`](file:///C:/LANOVEL/server/quota.py), [`get_decision_usage_history`](file:///C:/LANOVEL/server/quota.py))**, **Decisions 전용 누적·일별·모듈별 DB 반영·24시간·요일별 심층 통계([`get_decision_analytics_stats`](file:///C:/LANOVEL/server/quota.py), [`get_decision_day_detail`](file:///C:/LANOVEL/server/quota.py))** |
| **서버 코어** | `server/server.py` | **25개 라우터 등록(`ui`, `translation`, `data_crud`, `books`, `system`, `tasks`, `admin`, `url_config`, `db_editor`, `toc_importer`, `separators`, `notifications`, `sync`, `app_release`, `unclassified`, `dictionary`, `corpus_ai`, `ai_review`, `remote`, `special_batch`, `collector`, `highlights`, `illustrations`, `decisions`, `rpd`)**, `lanovel_security_middleware` (루프백·Tailscale 프리패스 + LAN 토큰 검증 + CSRF 차단), Windows IOCP 접속 끊김 예외 필터링, FTS5 가상테이블/트리거, 30분 괄호복원, 백업, 큐 틱 루프 수명주기 관리 |
| **번역 엔진** | `server/routers/translation.py` | Gemini 호출, 실시간 RPM Zone 피드백 반환, [`_post_process_translated_text`](file:///C:/LANOVEL/server/routers/translation.py) → `post_process_translated_text` 공통 후처리(HTML 환각 제거 포함), 기본모델 verbatim 2단계 자체 복구, **`force_hdtrans` 요청 시 로컬 hdTrans 오프라인 엔진 초고속 직접 번역(쿼터 0회)**, **배치 검열 차단 시 `censored_overload_state` 공유로 503 2회 연속 중단 연동 및 단일 문장 검열 hdTrans 대체 번역**, **타임스탬프 기반 정각 안전 중단([`_QuotaStopState.check_and_update`](file:///C:/LANOVEL/server/routers/translation.py))**, **`/api/translation_session_count` 카쿠요무/쇼세츠/노벨업/하멜른/알파폴리스(`alphapolis_{aid}_{nid}`) 회차 카운트**, **`GET /api/rpm_status`**, **`POST /translations/exclude`**, **`POST /translations/restore_excluded`** |
| **번역 엔진 코어** | `server/services/translation_engine.py`<br>`server/services/translation_recovery.py` | `TRANSLATION_SYSTEM_INSTRUCTION` (**PLAIN TEXT ONLY / HTML·취소선 금지**), [`strip_html_hallucinations`](file:///C:/LANOVEL/server/services/translation_engine.py), [`post_process_translated_text`](file:///C:/LANOVEL/server/services/translation_engine.py), `call_gemini_api`, `_recover_verbatim_items`, `handle_verbatim_cleanup_items` (**동일 회차 활성 알림 UPSERT 및 `/novel/\d+/\d+` 포함 시리즈 프리픽스 역조회**), `_fallback_hdtrans_or_split`, `_translate_sub_batch_with_safety_split` & `_split_sub_batch` (**검열 배치 분할 시 `overload_state`로 503 재분할 차단 및 2회 연속 503 시 즉시 중단**) |
| **관리자 통계** | `server/routers/admin.py` | **`GET /admin/analytics` & `GET /admin/analytics/novel`**: 작품별/전체 통계, **`daily_trends`에 확정 실측 `api_calls`·`cum_api_calls`·`ma7_api_calls` 통합**, **`rpd_stats` 누적·직전/현재 주기 요약**, **`efficiency.confirmed_*` 실측 청킹 수율**, `performance.retry_rate_pct` 실측 오류율 반영 |
| **데이터 CRUD / 제목 정제** | `server/routers/data_crud.py`<br>`server/services/cleanup_trash_service.py`<br>`server/services/chapter_service.py` | FTS5 전문 검색, `upsert_translations`, **검열 회피 소설 외 일반 번역 미분류 적재**, **원본 `timestamp` 보존 및 `SentenceHighlight` 자동 resolve**, `clean_chapter_title`(**카쿠요무/쇼세츠/노벨업/알파폴리스 사이트 접미사·제목 정제**) |
| **사전/코퍼스** | `server/routers/dictionary.py`<br>`server/services/dictionary_service.py` | **100% No-AI 사전 연동 및 누적 코퍼스 검색** (`GET /api/dictionary/lookup`, `GET /api/dictionary/links`) |
| **서재/책** | `server/routers/books.py`<br>`server/services/book_service.py` | 도서 숨김/표시, 검열 상태 API(`PUT /api/books/{folder_name}/censored`, `BookCensoredUpdate`), **`get_all_folders` (`manual_translation_novels` 합집합 포함 및 `is_censored` 반환)**, URL 번역 상태 배치 확인([`check_translated_urls`](file:///C:/LANOVEL/server/routers/books.py)), **Syosetu·Kakuyomu·NovelUp+·Alphapolis(`.p-content-info__abstract`) 줄거리 크롤링**, 회차 내 위치 복원, `update_book_toc_order`, `update_folder_name` (`novel_illustrations.book_name` 및 `manual_translation_novels.folderName` 연쇄 갱신) |
| **목차 파서** | `server/routers/toc_importer.py` | 카쿠요무(Apollo State Next.js), 소설가가 되자 100화 단위 페이징([`fetch_all_syosetu_chapters`](file:///C:/LANOVEL/server/routers/toc_importer.py)), NovelUp+ 목차 수집, **알파폴리스(`#app-cover-data` JSON 우선 + DOM 폴백) 목차 수집([`fetch_all_alphapolis_chapters`](file:///C:/LANOVEL/server/routers/toc_importer.py))** |
| **동기화** | `server/routers/sync.py` | **안전 스냅샷 기반 무음 자동 동기화 & 하이라이트·삽화·검열 서재 양방향 전송**: `/ping`, `/full-pack`(`books.is_censored` 컬럼·`ix_books_censored` 포함), `/pull`(`censored_books` 목록 및 `created_at > since` 신규 검열 소설 회차 패킹 보장), `/push`(`censored_updates`/`censored_books` 반영), `/rescue-from-mobile` |
| **앱 배포** | `server/routers/app_release.py`<br>`tests/test_app_release.py` | 모바일 OTA 무선 자동 업데이트: `/api/app/version` (현재 `v1.8.7.2026111702`), `/api/app/download`, `/api/app/broadcast_update`, 웹 랜딩 페이지(`/download`) |
| **구분선 / URL 설정** | `server/routers/separators.py`<br>`server/routers/url_config.py` | 후기/광고 차단 소설별 구분선 CRUD, **`GET /api/novel_info` (카쿠요무·쇼세츠·노벨업·하멜른·알파폴리스 시리즈 프리픽스 기반 `folderName` 자동 상속)**, **`GET /api/urls/apply_status` (작품 단위 적용 상태 및 알파폴리스 `www.` 교차 매칭)** |
| **원격 허브 & 큐 러너** | `server/routers/remote.py`<br>`server/novel_queue.py` | 모바일/웹 리모컨 API 및 연속 번역 큐 제어; `normalize_overview_url` (**카쿠요무 / ncode / 녹턴노벨즈 / 노벨업플러스 / 알파폴리스 5대 플랫폼 공식 지원**), 신데렐라 모드 |
| **원문 수집기** | `server/routers/collector.py`<br>`server/services/collector_service.py`<br>`server/services/hdtrans_service.py`<br>`server/templates/raw_collector.html` | **검열 소설 유일 진입점 (`ManualTranslationNovel` 자동 등록) & hdTrans 초벌 번역 플랫폼**: Gemini 호출 0회 크롤링, **1.2초 간격 · 30화마다 30초 쿨다운 및 워커 단일 `requests.Session` Keep-Alive 재사용(`fetch_episode_paragraphs(ep_url, session=...)`)**, **원문 수집/`hdTrans`/수동번역 저장 시 `updated_at` 기록(오늘 통계 `timestamp=0` 제외 유지 + 모바일 증분 pull 감지)**, **알파폴리스 `#app-cover-data` 목차 + 세션 유지 `POST /novel/episode_body` 비동기 본문 수집**, **`raw_collector.html` 긴 소설 제목 우측 오버플로우 방어** |
| **인명·용어 교정기** | `server/routers/db_editor.py`<br>`server/templates/db_editor.html`<br>`mobile_app/lib/ui/glossary/character_fixer_screen.dart` | **인명·고유명사 검수 & 잔여 건수 최소 소설 1순위 자동 추천 엔진** |
| **특별 적재** | `server/routers/special_batch.py` | 배치 번역/보정본 검수 UI(`/special_batch`), 단건/일괄 승인 시 `strip_html_hallucinations` 정제 적용 |
| **미분류 보관소** | `server/routers/unclassified.py` | **미분류 소설 보관함 & 폴더 귀속 엔진**: `parse_work_metadata`(**Kakuyomu / Syosetu / NovelUp / Hameln / Alphapolis(`/novel/{aid}/{nid}`)**), `fetch_novel_title_from_web`(**알파폴리스 `.p-content-info__title`·`#app-cover-data` 지원**), 스마트 기존 폴더 매칭, 폴더명 예약 저장 |
| **AI 검수 파이프라인** | `server/routers/ai_review.py`<br>`scripts/fetch_unreviewed.py`<br>`scripts/run_ai_review_batch.py` | **AI 검수 큐 & 대량 배치 적재 엔진**: 이상치 정제·번역 적재, HTML 금지 프롬프트 및 `strip_html_hallucinations` 정제 연동 |
| **크롬 확장** | `extension/` | **TypeScript + esbuild 단일 책임 모듈화 구조**: `scrapers/base.ts` 비동기 `prepareContent` 지원 & `content.ts` `await` 적용; **`scrapers/alphapolis.ts` (`#app-cover-data` JSON/신형 BEM DOM 파싱, `#novelBody` AJAX 로딩 최대 8초 대기 및 `<br>` 문단 분할, `alphapolis_{aid}_{nid}` WorkKey)**; **`ui/toc_quick_jump.ts` (Vue 마운트 재시도 10회, 형제 배지 충돌 차단 및 `.p-table-of-contents__episode-title` 배지 부착)**; `core/adaptive_throttle.ts` (`getNovelWorkKey`); `core/retry_policy.ts` (**503 3회 상한 일시정지 + `OVERLOAD_503_RETRY_DELAYS_MS = [5000, 15000]` 점진 백오프(`getOverload503RetryDelayMs`) + `isCensoredSplitOverload503Error` 검열 분할 503 즉시 일시정지**); 마지막 꾸러미 이후 hdTrans 폴백 |
| **모바일 앱 (Flutter)** | `mobile_app/lib/`<br>`mobile_app/shaders/` | **태블릿 S8 / 바형 폰 UI·UX 완전 이원화, 검열 서재 전용 탭 분리 & 업로드 변경 내역 인스펙터**: `Book.isCensored`, `LocalDbService`(`buildBooksQueryFilter(censoredOnly: ...)` / `getBooks(censoredOnly: ...)`로 일반/검열 서재 각각 내부 필터 독립 동작, `syncCensoredBooksFromPc`, `getCensoredBookCount`), `LibraryScreen`(바형 폰 하단 5탭 플로팅 독 `서재·🛡️ 검열 서재·찾아바꾸기·검수 센터·설정` & 태블릿 좌측 5대 메인 네비게이션 레일·권수 배지 지원, 일반 소설 수동 검열 이동 메뉴 비노출), `DeviceUtils`(`isTabletSize` & `uiModeNotifier`), `PendingChangesSheet`, `novel_illustrations` 오프라인 캐싱, 원문 롱프레스 토글 |
| **웹 프론트** | `server/templates/library.html`, `library_mobile.html`, `admin.html`, `decisions.html`, `rpd_history.html`<br>`server/static/library.js`, `library.css`, `library_mobile.js`, `library_mobile.css`<br>`server/static/admin.css`, `server/static/admin/` | **PC·모바일 웹 서재 일반/검열 서재 완전 분리(`🛡️ 검열 서재` 탭·헤더 퀵 전환·통계/Hero/태그 스코핑; 수동 분류 토글 비노출)**; `/decisions`(**Gemini Decisions Studio**: 실시간 RPD/RPM/TPM 게이지, 효율순 자동 정렬 보드, 남는 RPD Auto-Sweep, 호출 이력·판정 검수/일괄 반영, **허브 내 자체 통계 모달 `#decisionStatsModal`(누적·일별·모듈별·24h·요일별 SVG·CSV) 및 `?open_stats=`·번역 통계 모달 상호 전환**); **`/rpd`(`rpd_history.html`: 현재/직전 주기·누적 확정 실측 RPD 카드, 일별 스택 바 차트, 월·상태 필터 테이블, 24시간 드릴다운)**; `/admin` 헤더 `[📊 RPD 일별 이력]`·`#apiQuotaStatItem` 클릭 이동·**통계 모달(`#statsAnalyticsModal`) 내 `번역 관리 ↔ 디시전 허브` 소스 스위처(`switchStatsSource`, `#adminDecisionStatsPane`)**, `admin-state.js` (`isCensoredSectionExpanded`) & `admin-tree.js` (`🛡️ 검열 소설 보관함` 접이식 ON/OFF 토글바 `.censored-novels-toggle-bar`), `admin.css?v=3.9` / `admin-main.js?v=5.3` / `admin-tree.js?v=5.2` / `admin-analytics.js?v=4.9`; `admin-drawer.js`; `admin-highlights.js`, `viewer.js` |
| **스킬/빌드 자동화** | `.agents/skills/`<br>`scripts/setup_mobile.ps1`<br>`scripts/check_all.ps1` | `mobile-release-build`, `novel-illustration`, `novel-cover` 워크스페이스 스킬 및 품질 게이트 |

---

## 1. 시스템 전체 아키텍처 및 데이터 흐름

```
[ 웹소설 플랫폼 (Kakuyomu / Syosetu·Nocturne / NovelUp+ / Hameln / Alphapolis) ]
           ▲
           │ DOM/JSON 파싱 (p/l 태그·비동기 AJAX #novelBody 대기, 소설명·줄거리, #app-cover-data / __NEXT_DATA__)
           │ 스마트 키보드 내비게이션 (]/L 다음화+자동번역, [/H 이전화, O/T 목차, N 미번역 퀵점프)
           │ 본문 마우스 호버 스마트 플로팅 위젯 [⬆️ 위로 제외] [⬇️ 아래로 제외] [↩️ 제외 해제]
           │ URL 해시(#L15, #p15) 기반 특정 단락 순간이동 + 펄스 발광
           ▼
[ 크롬 확장 프로그램 (extension/src/ -> build.js -> extension/content.js & background.js) ]
     - src/scrapers/alphapolis.ts: async prepareContent()로 AJAX 본문 주입 대기 후 <br> -> <p id="L1"> 변환; #app-cover-data 기반 목차/이전·다음화 탐색
     - src/ui/toc_quick_jump.ts: Vue 마운트 대기(10회), 형제 링크 간섭 없는 개별 회차 배지 및 원격 목차 서랍
     - src/core/adaptive_throttle.ts: getNovelWorkKey (alphapolis_{aid}_{nid} 등 5대 플랫폼 정밀 구분)
     - src/core/retry_policy.ts: HTTP 503 과부하 분리 판별, 최대 3회 연속 허용(1차 5초 → 2차 15초 점진 백오프) 및 검열 분할 503 즉시 일시정지
     - src/core/page_translator.ts: translateChunk 직전 제외 차단, 마지막 꾸러미 이후 hdTrans 폴백
     - src/core/dom_applier.ts: ensureParagraphActionPill, positionPillForParagraph, jumpToParagraph
     - src/background/remote_ws.ts: WebSocket + HTTP 폴링 백오프, 원격 명령 실행
           │ HTTP (POST /translate, GET /api/rpm_status, GET /api/novel_info, GET /api/urls/apply_status, POST /api/check_translated_urls, POST /api/import-toc, WS /api/remote/ws)
           ▼
[ FastAPI 백엔드 서버 (server/server.py: 8001 포트, 25개 라우터) ]
     - server/routers/decisions.py & services/decision_client.py & decision_modules.py: Gemini Decisions Studio(/decisions), 1~4번 7대 모듈 ROI 효율순 정렬, 검열 서재(`ManualTranslationNovel`) 전용 제외, 전 7대 모듈 1회 반분할·실패 시 대기 거치 및 다음 묶음 이동, 남는 RPD Auto-Sweep, RPD/RPM/TPM 계측 분리, 누적·일별 통계 모달(#decisionStatsModal) & /admin 통계 모달 상호 전환
     - server/routers/rpd.py & server/quota.py: 확정 실측 RPD 누적·직전/현재 주기·일자별/24시간별 이력(/rpd, /api/rpd/*) 및 /admin/analytics 통계 통합
     - server/routers/books.py & services/book_service.py: 도서 목록(is_censored)·줄거리 크롤링
     - server/routers/toc_importer.py: Kakuyomu / Syosetu / NovelUp+ / Alphapolis(#app-cover-data) 통합 목차 임포트
     - server/novel_queue.py: Kakuyomu / ncode / nocturne / novelup / alphapolis 원격 연속 번역 큐 & 신데렐라 모드
     - server/routers/unclassified.py: Kakuyomu / Syosetu / NovelUp / Hameln / Alphapolis 미분류 그룹화 및 원제 스크래핑
     - server/routers/separators.py & url_config.py: 시리즈 프리픽스 기반 folderName·구분선 상속 및 적용 상태 조회
     - server/services/collector_service.py & hdtrans_service.py: 원문 수집(ManualTranslationNovel 자동 등록, 1.2s·30화·30s + Session Keep-Alive) & hdTrans 초벌 번역
     - server/routers/illustrations.py & highlights.py & sync.py & app_release.py: 삽화·태블릿 마킹·스냅샷·검열 서재 양방향 동기화·OTA
     - server/routers/translation.py & services/translation_engine.py & translation_recovery.py: Gemini 번역·검열 분할 503 연속 중단·복구·hdTrans·정각 가드
           ▲                                          │
           │ ORM + WAL Mode                           │ 무음 자동 동기화 (/full-pack, /pull, /push) & OTA (/api/app/*)
           ▼                                          ▼
[ SQLite DB & 데이터 (server/translations.db, server/data/illustrations/) ]   [ 모바일 / 태블릿 (mobile_app/lib/) ]
     - translations, manual_translation_novels(검열 서재 SSOT), novel_works   - 5대 네비게이션 탭(하단 독·태블릿 사이드레일)으로 일반/검열 서재 완전 분리
     - api_call_logs(확정 실측 RPD), novel_illustrations, sentence_highlights 등 - DeviceUtils 태블릿/바형 폰 분리, PendingChangesSheet, 본문 삽화, 원문 롱프레스 토글
```

---
