# #4 소멸 쿼터 자동 태우기 — 독서 비축분(Runway) 예측 프리페처 세부 설계서

> **작성 일자**: 2026-12-08  
> **상태**: 설계 확정(구현 대기) — 서버 헤드리스 직접 번역 방식 (`V2_STRANGLER_MASTERPLAN.md` Phase 1 MVP 연계)  
> **목표**: LA 자정 일일 쿼터 리셋 직전에 소멸되는 잔여 번역 RPD(500 한도)를, 사용자가 실제로 읽고 있는 작품의 **남은 완역 비축분(Runway)** 이 가장 짧은 순서대로 서버 백그라운드가 자율 수집·번역하여 내일 당장 읽을 회차로 선제 전환한다.

---

## 1. 목적 및 배경

1. **현행 한계**:
   - 번역 API 일일 한도(`500 RPD`, `server/quota.py`)는 매일 `America/Los_Angeles` 자정(KST 기준 서머타임 16:00 / 표준시 17:00)에 리셋되며 미사용 RPD는 그대로 소멸된다.
   - 크롬 확장(`extension/`) 및 `QueueRunner`(`server/novel_queue.py`)는 브라우저 탭 유지와 사용자 수동 대기열 등록에 의존한다.
   - 이미 읽고 있는 작품은 독서 진도(`BookActivity`)와 최근 독서 속도(`ReadingLog`)가 DB에 누적되어 있음에도, 진도 앞쪽 비축 회차가 떨어지기 전에 잔여 RPD로 미리 번역해 두는 자동화 루프가 없다.
2. **해결 방향 (서버 헤드리스 직접 번역)**:
   - 크롬 확장 없이 서버가 직접 원격 목차·본문을 수집하고, 구분선/제외 문장 필터링 후 공통 Gemini 번역 서비스와 DB 업서트를 수행한다.
   - 추후 `V2_STRANGLER_MASTERPLAN.md` Phase 1의 무인 번역 워커 기반 레이어를 공유하므로 일회성 우회 코드가 아니라 V2 코어 자산으로 직결된다.

---

## 2. 기존 자산 재사용 매핑

| 역할 | 기존 모듈 / 심볼 | 재사용 범위 및 주의사항 |
| :--- | :--- | :--- |
| **독서 위치 & 구독 상태** | `server/models.py` (`BookActivity`) | `last_read_timestamp`, `last_read_chapter_title`, `last_read_pid`, `is_completed`, `is_visible`, `watch_updates`, `overview_url`, `remote_episode_count`, `new_episodes_count`. **주의**: 갱신 시 `ON CONFLICT(folderName) DO UPDATE SET` 유지(`INSERT OR REPLACE` 금지). |
| **일일 독서 속도** | `server/models.py` (`ReadingLog`) | `date`, `book_title`, `read_seconds`, `pages_count`, `chapter_title` (`uq_reading_logs_date_book`). 최근 14일 작품별 소비 회차 산출. |
| **검열 서재 제외** | `server/models.py` (`ManualTranslationNovel`) | **필수 제외**: 검열 회피 수동/오프라인 전용 작품은 Runway 자동 번역 후보에서 원천 배제. |
| **설정·이력 저장** | `server/models.py` (`RemoteSetting`) | `autopilot_config`, `autopilot_history` 키로 스키마 마이그레이션 없이 JSON 영속화. |
| **플랫폼 목차·정규화** | `server/platforms/` (`normalize_overview_url`, `normalize_episode_key`, `fetch_episodes_for_work`)<br>`server/services/update_watcher_service.py` (`infer_overview_url_for_book`) | 5+1 지원 사이트(Kakuyomu / Syosetu·Nocturne / NovelUp+ / Alphapolis / Hameln) 개요 URL 추론 및 원격 회차 목록 조회. |
| **본문 수집 & 루비 보존** | `server/services/collector_service.py` (`fetch_episode_paragraphs`) | 6대 사이트 DOM/AJAX 파싱, 녹턴 `over18` 쿠키, `_extract_node_text_with_ruby`로 `｜단어《루비》`/`글(・)` 보존, `Keep-Alive` 세션 재사용, 알파폴리스 `reCAPTCHA` 예외 감지. |
| **머리말·후기 구분선** | `server/services/separator_service.py` (`compute_effective_separators`, `analyze_separator_sections_detail`, `DEFAULT_GLOBAL_SEPARATORS`, `decide_separator_action`) | 번역 전 원문 문단(Pseudo-`Translation` 목록)에 작품별 구분선을 적용해 후기/공지 제외 + `verify_with_decisions` 연계 시 본문 장면 전환 보존. |
| **번역·사전·RPM·쿼터** | `server/routers/translation.py` (`translate_texts`, `_QuotaStopState`)<br>`server/services/translation_engine.py`<br>`server/services/glossary_context_service.py`<br>`server/services/rpm_manager.py`<br>`server/quota.py` | `_build_translation_prompt`(매칭 인명사전 최대 20건), `call_gemini_api`(`proactive_rpm_rest`, `ApiCallLog` 기록), `_recover_verbatim_items`, `handle_verbatim_cleanup_items`, `get_quota_summary`, `get_next_quota_reset_dt`, `invalidate_quota_cache`. |
| **번역 DB 저장 & 현황판** | `server/routers/data_crud.py` (`upsert_translations`)<br>`server/notifications.py` (`update_translation_status`, `record_notification`) | `translations` 저장(`toc_sort_order` 반영, 기존 번역 `timestamp` 보존·`updated_at` 갱신), 배민 스타일 현황판 및 모바일/웹 SSE 알림. |

---

## 3. 공통 번역 서비스 추출 설계 (`server/services/headless_translator.py`)

현재 `server/routers/translation.py`의 `translate_texts`는 FastAPI 라우터 함수 내부에 인명사전 주입, Gemini 재시도/503/429 처리, 검열 분할(`_translate_sub_batch_with_safety_split`), 원문 복붙 2단계 복구(`_recover_verbatim_items`), `handle_verbatim_cleanup_items`가 결합되어 있다.

1. **서비스 분리 원칙**:
   - `server/services/headless_translator.py` (신규)에 순수 서비스 함수를 둔다.
   - `translate_texts`와 Runway 오토파일럿 워커가 모두 이 공통 레이어를 호출하여 **부수효과 100% 일관성**(`ApiCallLog`, `glossary_context_service`, `rpm_manager`, 현황판, `toc_sort_order`, `timestamp`/`updated_at` 불변 규칙)을 보장한다.
2. **핵심 오케스트레이션 파이프라인 (`translate_and_save_episode`)**:
   ```
   [1] fetch_episode_paragraphs(ep_url, session)
        └─ 실패/reCAPTCHA/빈 본문 -> 해당 작품 스킵 & 이력 기록
   [2] 제외 문장 & 구분선 필터링
        ├─ ExcludedSentence (url 기준) 제거
        ├─ separator_service: 상/하단 구분선 히트 분석 + verify_with_decisions(Decisions 한도 내 선택)
        └─ is_pure_punctuation_only() 패스트패스 분리
   [3] (선택) Decisions 실시간 공지화 스킵 사전 판별 (translator_realtime_decisions.py)
   [4] 청킹 (기존 확장/쿼터 SSOT 상한 준수)
        ├─ CHUNK_SOFT_CHAR_TARGET = 1,840자 (CHUNK_HARD_CHAR_LIMIT 기준)
        ├─ 밀도 연동 문단 상한 (50~70문단)
        └─ 청크 간 rpm_manager.calculate_episode_adaptive_delay() + proactive_rpm_rest()
   [5] translate_batch_core(items, url, db, ...)
        ├─ 인명사전 extract_matching_glossary(folder_name, texts) 주입
        ├─ call_gemini_api() -> post_process_translated_text() -> verbatim 2단계 복구
        └─ 503 연속 2회 / 429 발생 시 즉시 Abort (남은 청크 부분 커밋 금지 — 원자성 유지)
   [6] DB 원자적 저장 + 동기화 후처리
        ├─ 회차 전 청크 완료 시 단일 트랜잭션으로 translations UPSERT
        │   (신규: timestamp=now, updated_at=now, toc_sort_order=ep.sort_order)
        ├─ url_metadata.sort_order & applied_urls 동기화
        ├─ book_activity.new_episodes_count 재계산 (ON CONFLICT DO UPDATE)
        └─ invalidate_quota_cache() + update_translation_status()
   ```
3. **불변 규칙 준수**:
   - 이미 번역문이 존재하는 회차(`translations`에 non-empty `translated`가 존재하는 URL)는 수집 전 0초 스킵.
   - 기존 문단이 존재해 덮어써야 하는 경우라도 원본 `timestamp`는 보존하고 `updated_at`만 갱신한다.
   - `server/translations.db`에 대한 어떠한 파괴적 SQL(`DROP`, 무조건 `DELETE`)도 허용하지 않는다.

---

## 4. 독서 비축분(Runway) 우선순위 산출 공식

`server/services/runway_autopilot_service.py`의 `compute_runway_plan(db, config)`는 외부 네트워크 없이 **DB 로컬 계산(1차)** + 필요 후보 상위 작품에 한한 **원격 목차 조회(2차, 1.5초 간격)** 2단계로 동작해 드라이런 비용을 최소화한다.

### 4-1. 후보 작품 필터
1. `BookActivity.is_visible == 1` AND `BookActivity.is_completed == 0`
2. `folderName NOT IN (SELECT folderName FROM manual_translation_novels)` (검열 서재 **제외**)
3. `folderName NOT IN config.excluded_books`
4. 활성 독서 작품 조건: `last_read_timestamp >= now - config.active_lookback_days * 86400` (기본 30일) OR `watch_updates == 1`
5. 유효 `overview_url` 존재 (`overview_url` → `summary_source_url` → `translations.url` 추론 가능)

### 4-2. 비축분(Runway) 계산
각 후보 작품에 대해 회차를 `get_book_chapters`와 동일한 자연 정렬(`toc_sort_order`, `min_id`, `min_url`, `title`)로 나열한 인덱스를 `0..N-1`이라 할 때:
- **현재 독서 위치 인덱스 `read_idx`**:
  - `last_read_chapter_title`과 일치하는 회차의 인덱스. 미존재 시 `0`.
- **번역 완료 비축 회차 수 `buffer_eps`**:
  - `read_idx` **이후**(`idx > read_idx`) 회차 중 유효 번역문(`translated != ''`)을 보유한 회차 수.
  - (`last_read_chapter_title` 자체가 미완역이면 `idx >= read_idx`로 `buffer_eps = 0` 취급 가능)
- **일일 독서 속도 `daily_pace` (화/일)**:
  - 최근 14일 `ReadingLog`에서 해당 `book_title`의 일별 기록 집계:
    - 유효 일수 ≥ 2일이면: `(최근 14일 추정 소비 화수) / 경과 일수`를 `[0.5, 25.0]` 범위로 클램프.
    - `ReadingLog`에 챕터 변화 추적치가 부족하거나 기록이 2일 미만이면: `config.default_daily_pace` (기본 `3.0`화/일) 사용.
- **비축 잔여 일수 `runway_days`**:
  $$\text{runway\_days} = \frac{\text{buffer\_eps}}{\max(0.5, \text{daily\_pace})}$$
- **원격 후속 미번역 확인**:
  - 로컬 우선순위 상위 `K`개(기본 15작품)에 대해 `fetch_episodes_for_work(overview_url)` 호출 후 `normalize_episode_key` 차집합으로 **현재 읽는 위치 이후의 실제 미번역 회차 목록(`pending_episodes`)** 산출.
  - `pending_episodes`가 비어있는 완결/최신화 도달 작품은 큐에서 자동 제외하고 `book_activity.new_episodes_count = 0`만 갱신.

### 4-3. 정렬 기준
1. `buffer_eps == 0`인 작품(당장 다음 화가 없음) 최우선
2. `runway_days` 오름차순 (비축분이 가장 빨리 바닥나는 작품 우선)
3. `last_read_timestamp` 내림차순 (가장 최근에 읽은 작품 우선)
4. `folderName` 가나다순

---

## 5. 스케줄러 및 안전 가드

`server/server.py` `lifespan`에 `runway_autopilot_loop(interval_seconds=600)`(10분 주기) 백그라운드 태스크를 등록한다. (전역 `threading.Lock` 및 `asyncio.Lock`으로 중복 실행 차단)

### 5-1. 자동 발동 조건 (AND 조건 모두 충족 시 실행)
1. `autopilot_config.enabled == True`
2. **소멸 임박 시간 창**:
   - `next_reset = get_next_quota_reset_dt(now)` 기준 `mins_to_reset = (next_reset - now).total_seconds() / 60`
   - `hard_stop_margin_min (기본 5) < mins_to_reset <= trigger_window_min (기본 90)`
   - 예: 표준시(17:00 리셋)에는 **15:30 ~ 16:55**, 서머타임(16:00 리셋)에는 **14:30 ~ 15:55** 구간에만 자동 발동.
3. **잔여 RPD 여유**:
   - `remaining_rpd = quota_limit - api_calls_today > reserve_rpd (기본 15)`
   - 즉 최소 `reserve_rpd`만큼 비상 버퍼를 남겨둔 채 초과분(`usable_rpd = remaining_rpd - reserve_rpd`)만 소진.
4. **사용자 수동 작업 충돌 방지 (유휴 가드)**:
   - `NovelQueue` (`queue_running == 1`)가 실행 중이 아닐 것.
   - 최근 `idle_cooldown_min (기본 5분)` 이내에 수동 번역 `ApiCallLog`가 없을 것.
   - 당일 동일 쿼터 윈도우(`quota_date`)에 이미 `halted_reason`이 `'manual_stop'`/`'quota_exhausted'`/`'429'`로 마감되지 않았을 것.

### 5-2. 실행 중 안전 상한 & 예외 처리
- **작품당 상한**: 1사이클당 작품별 최대 `max_eps_per_book (기본 10화)`까지만 번역해 단일 작품이 모든 잔여 RPD를 독식하지 않도록 분산(예: Runway 1일 미만 작품들에 골고루 3~5화씩 분배).
- **리셋 직전 의무 정지**: 매 회차/청크 시작 전 `mins_to_reset <= hard_stop_margin_min` 또는 `_QuotaStopState` 트리거 시 즉시 루프 종료(익일 새 쿼터 침범 원천 차단).
- **사이트 과부하 방지**: `collector_service` 기준 회차 간 `1.2초` 지연 + 누적 30화마다 `30초` 쿨다운.
- **에러 격리**:
  - 알파폴리스 `reCAPTCHA` / HTTP 403 / 404 → 해당 작품만 당일 스킵하고 다음 Runway 작품 진행.
  - Gemini `429 Rate Limit` 또는 연속 `503 Overload` 2회 → 즉시 전체 오토파일럿 사이클 중단 및 `record_notification` 알림 발송.
- **완료 알림**: 사이클 종료 시 `"🔥 소멸 예정 쿼터로 N개 작품 · M화 선제 번역 완료 (잔여 RPD: K)"` 요약 알림 1건만 발송(회차마다 스팸 금지).

---

## 6. 설정 스키마 & REST API 명세 (`server/routers/autopilot.py`)

### 6-1. `RemoteSetting` 저장 키
- **`autopilot_config`** (JSON):
  ```json
  {
    "enabled": false,
    "trigger_window_min": 90,
    "hard_stop_margin_min": 5,
    "reserve_rpd": 15,
    "max_eps_per_book": 10,
    "default_daily_pace": 3.0,
    "active_lookback_days": 30,
    "idle_cooldown_min": 5,
    "verify_separators_with_decisions": true,
    "excluded_books": []
  }
  ```
- **`autopilot_history`** (JSON Array, 최대 최근 50회 사이클 요약 보관):
  - `{ run_id, quota_date, trigger_mode("auto"|"manual"), started_at, ended_at, episodes_translated, rpd_used, books: [{folderName, count, runway_before, runway_after}], stop_reason }`

### 6-2. 엔드포인트 설계
| 메서드 & 경로 | 설명 | 주요 응답/동작 |
| :--- | :--- | :--- |
| `GET /api/autopilot/plan` | **드라이런 예측 플랜** | `check_remote: bool = true` 옵션. 현재 잔여 RPD, 소모 가능 RPD, 리셋까지 남은 분, 후보 작품별 `buffer_eps`/`daily_pace`/`runway_days`/`pending_eps_count`/`est_rpd_needed` 반환. (DB/API 쓰기 0건) |
| `POST /api/autopilot/run` | **즉시 수동 실행** | 백그라운드 태스크로 1사이클 즉시 기동 (`max_rpd`, `target_books` 선택 오버라이드). 이미 실행 중이면 `409 Conflict`. |
| `POST /api/autopilot/stop` | **실행 즉시 중단** | 취소 플래그 세트 → 현재 진행 중인 청크 완료 후 안전 정지. |
| `GET /api/autopilot/config` | **설정·현재 상태 조회** | `autopilot_config` + 실시간 실행 상태(`running`, `current_book`, `current_episode`, `rpd_used_in_run`). |
| `PUT /api/autopilot/config` | **설정 저장** | 범위 검증(`trigger_window_min: 15..240`, `reserve_rpd: 0..100`, `max_eps_per_book: 1..30`) 후 `RemoteSetting` 저장. |
| `GET /api/autopilot/history` | **실행 이력 조회** | 최근 사이클 이력 목록 반환. |

---

## 7. Admin V2 (`/v2`) UI 및 격리 테스트 전략

1. **Admin V2 (`/v2`) 연동**:
   - `TelemetryHud.svelte`: 기존 `효율` 팝오버 또는 옆 칩에 `오토파일럿 대기 (리셋 90분 전 자동)` / `실행 중 (작품명 N/M화)` 상태 표시.
   - `AnalyticsView.svelte` (또는 `TranslationsView` 상단 도구 모음) 내 **Runway 프리페처 패널**:
     - 상위 후보 작품 테이블: `[작품명 | 진도/총화 | 비축(N화 / M일치) | 원격 미번역 | 예상 RPD | 제외 토글]`
     - `[지금 잔여 쿼터 태우기]`(수동 1회 실행), `[중단]`, `[드라이런 새로고침]`, 설정 폼(`리셋 N분 전`, `비상 RPD 보존`, `작품당 최대 화수`).
2. **격리 테스트 전략 (`tests/test_runway_autopilot.py`)**:
   - `tests/conftest.py`의 격리 DB만 사용 (`server/translations.db` 접근 금지).
   - `ReadingLog` 0건 폴백(`default_daily_pace`), `buffer_eps` 0화 최우선 정렬, `ManualTranslationNovel` 검열 서재 절대 배제 검증.
   - 시간 경계 테스트: 리셋 91분 전(미실행) vs 리셋 89분 전(실행) vs 리셋 4분 전(하드 스톱) vs 서머타임 전환일 검증.
   - Mock `fetch_episodes_for_work`, `fetch_episode_paragraphs`, `call_gemini_api`로 503 연속 2회 중단 및 회차 부분 실패 시 부분 커밋 방지 검증.

---

## 8. 단계별 구현 로드맵

1. **Phase A (기반·드라이런)**: `runway_autopilot_service.py` 우선순위 계산기 + `routers/autopilot.py` (`config`, `plan`, `history`) + `test_runway_autopilot.py` 플랜 단위 테스트.
2. **Phase B (헤드리스 번역 엔진 분리)**: `translation.py` 코어를 `services/headless_translator.py`로 추출하고, 기존 `/translate` 회귀 테스트(`test_quota_reset_guard.py` 등) 100% 통과 확인.
3. **Phase C (자율 워커 + V2 UI)**: `runway_autopilot_loop` 등록, 수동 `/run`·`/stop` 엔드포인트 완성, Admin V2 Runway 패널 및 `TelemetryHud` 연동.
