# LANOVEL 전체 아키텍처 심층 분석 및 개선·확장 리포트

> **분석 범위:** `server/`, `tools/`, `extension/`, `mobile_app/lib/` 및 루트 설정 파일 (`pyproject.toml`, `requirements.txt`, `main.py`)  
> **분석 관점:** 멀티 클라이언트(Chrome MV3 확장 · PC 웹 어드민 · Flutter 모바일/태블릿 앱) ↔ Python FastAPI 백엔드 ↔ 로컬 유틸리티(`hdTrans`, `Corpus AI`) 간의 **데이터 파이프라인 정합성, 상태 동기화, 리소스 병목, 결합도 및 확장성**

---

## 0. 시스템 전체 데이터 흐름 및 결합도 진단 요약

LANOVEL은 **① 브라우저 확장(`extension/`)의 DOM 실시간 수집·번역**, **② FastAPI 백엔드(`server/`)의 Gemini/hdTrans 하이브리드 번역·검수·백업 허브**, **③ Flutter 앱(`mobile_app/`)의 오프라인 Zlib 압축 리더 및 양방향 증분 동기화**라는 3축 구조로 설계되어 있습니다.

```mermaid
flowchart LR
    subgraph EXT["Chrome Extension (MV3)"]
        CS["content.ts / page_translator.ts"]
        SW["background/index.ts & remote_ws.ts"]
        SCR["scrapers/* (Syosetu/Kakuyomu/...)"]
    end

    subgraph SRV["FastAPI Backend (server/)"]
        SEC["security.py (PBKDF2 Auth)"]
        TR["routers/translation.py & ai_review.py"]
        SYNC["routers/sync.py & data_crud.py"]
        ENG["translation_engine.py & quota.py"]
        CORP["corpus_ai_service.py (corpus_ai.db)"]
        DB[("translations.db (WAL / NullPool)")]
        BK["backup_utils.py & cleanup_trash_service.py"]
        RH["remote_control.py & novel_queue.py"]
    end

    subgraph TOOLS["Local Tools (tools/)"]
        HD["hdtrans.exe (Offline Ja->Ko)"]
    end

    subgraph MOB["Flutter App (mobile_app/lib/)"]
        LDB[("local_db_service.dart (Zlib Chapters)")]
        SS["sync_service.dart (Pull / Push Queue)"]
        UI["reader_screen.dart & library_screen.dart"]
    end

    SCR --> CS
    CS <-->|"sendMessage (AbortSignal 유실)"| SW
    SW <-->|"HTTP /translate_batch, /upsert"| SEC
    SW <-->|"WS /api/remote/ws/extension"| RH
    SEC --> TR & SYNC & RH
    TR --> ENG
    ENG -->|"Subprocess cold spawn"| HD
    TR & SYNC <--> DB
    DB <--> BK
    CORP -.->|"실시간 파이프라인 미연결"| TR
    SS <-->|"HTTP /api/sync/pull, /push + SSE"| SEC
    SS <--> LDB
    LDB <--> UI
```

### 핵심 구조적 진단 요약
1. **상태 동기화 비대칭성:** PC 서버는 문단(`translations` row) 단위로 CRUD를 수행하는 반면, 모바일 앱은 회차(`chapters.compressed_content` Zlib BLOB) 단위로 데이터를 보관합니다. 이 경계에서 **`updated_at` 갱신 누락**, **단일 문단 삭제 시 회차 전체 Tombstone 발행**, **타임스탬프 단위(초 vs 밀리초) 혼재**가 맞물려 데이터 유실 및 동기화 불일치를 유발합니다.
2. **로컬 실행 리소스 비효율:** 550MB+ 규모의 `translations` 테이블에서 `timestamp` 인덱스가 누락된 채 매 청크 저장·상태 폴링마다 중복 스캔이 발생하며, `NullPool` 매 요청 커넥션 재생성과 `100,000`회 반복 PBKDF2 동기 해싱이 메인 이벤트 루프를 압박하고 있습니다.
3. **도메인 로직 파편화 및 자산 미활용:** 소설 사이트 파서와 URL 정규화기가 백엔드·확장 전반에 5중으로 복제되어 있고, 이미 구현된 고가치 모듈(`corpus_ai_service.py`, `character_rules.json`, `/api/sync/tts-pack`, `TtsAudioService`)이 핵심 번역·생성 파이프라인과 단절되어 있습니다.

---

## Part 1. 현재 시스템 구조적 개선점

### 1.1 아키텍처 및 데이터 파이프라인

#### [A-1] 단락 부분 삭제 시 챕터 Tombstone 오발행으로 인한 모바일 회차 증발 및 유령 문단 잔류
- **[해당 파일/모듈 경로]**
  - `server/routers/data_crud.py` (`delete_translations`, L520–540)
  - `server/services/separator_service.py` (`apply_separators_retroactively`, L239–265)
  - `server/routers/translation.py` (`exclude_translations`, L641–717)
  - `mobile_app/lib/services/sync_service.dart` (`performIncrementalDownload`, L309–313)
- **[문제 원인]**
  - `data_crud.py`의 `delete_translations()`는 삭제 대상 문단 ID들의 `DISTINCT url`을 조회한 뒤, 해당 회차에 남은 문단이 수백 개 존재하더라도 무조건 `record_tombstone("chapter", d_url)`을 기록합니다.
  - 모바일 `sync_service.dart`의 `performIncrementalDownload()`는 `eType == 'chapter'` Tombstone 수신 시 `delBatch.delete('chapters', where: 'url = ?', whereArgs: [eId])`를 실행하므로, **PC 어드민에서 오역 문단 1개만 삭제해도 모바일에서는 해당 회차 전체(연결된 인라인 삽화 표시 흐름 포함)가 통째로 삭제**됩니다(동일 폴링 주기 내 다른 문단이 수정되지 않은 한 복구 불가).
  - 반대로 `separator_service.py`(구분선 소급 삭제)와 `translation.py`의 `exclude_translations()`(작가 후기·공지 제외 삭제)는 문단 삭제 후 Tombstone도 발행하지 않고 잔여 문단의 `updated_at`도 갱신하지 않아, 모바일 `chapters.compressed_content` 내부에 삭제된 후기/공지 문단이 영구 잔류합니다.
- **[구체적 개선 방안]**
  1. 공통 헬퍼 `server/services/sync_mutation_helper.py::notify_chapter_paragraphs_deleted(conn, affected_urls, affected_folders)`를 신설합니다.
  2. 삭제 트랜잭션 직후 각 `url`별 잔여 문단 수(`SELECT COUNT(*), MIN(id) FROM translations WHERE url = ?`)를 확인하여:
     - 잔여 문단이 `0`개일 때만 `record_tombstone("chapter", url)`을 발행합니다.
     - 잔여 문단이 `1`개 이상이면 대표 문단 1건(`id = MIN(id)`)의 `updated_at = int(time.time())`을 터치하여 `/api/sync/pull`의 `dirty_urls`에 자동 포함시키고, 모바일이 재압축된 최신 회차 BLOB으로 원자적 덮어쓰기(`ConflictAlgorithm.replace`)하도록 일원화합니다.
  3. `delete_translations`, `apply_separators_retroactively`, `exclude_translations`, `delete_cleanup_queue_items` 모두 이 헬퍼를 호출하도록 통합합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 부분 문단 삭제 시 모바일 회차 전체가 증발하는 치명적 데이터 유실 원천 차단 및 PC↔모바일 문단 구성 100% 정합성 보장.
  - **우선순위:** **상**

---

#### [A-2] 증분 동기화 기준 시각(`updated_at`) 갱신 누락, 원본 `timestamp` 오염 및 `reading_logs` 무한 중복 적재
- **[해당 파일/모듈 경로]**
  - `server/routers/sync.py` (`push_changes_to_pc`, L788–810, L897–901, L924–949)
  - `server/routers/special_batch.py` (`approve_staged_item` L268–277, `batch_approve_staged` L393–400)
  - `server/rule_classifier.py` (`batch_restore_brackets_in_db`, L386–390)
  - `mobile_app/lib/services/sync_service.dart` (`uploadPendingChanges`, L596–607)
  - `mobile_app/lib/services/local_db_service.dart` (`rollbackGlossaryRule`, L1288–1307)
- **[문제 원인]**
  1. **모바일 수정본 재전파 단절 및 통계 왜곡:** `sync.py` L788–810에서 모바일 문장 편집을 반영할 때 `UPDATE translations SET translated = ?, timestamp = ?`를 실행하여 **`updated_at`을 갱신하지 않고 최초 번역 시각인 `timestamp`를 덮어씁니다.** 이미 `updated_at`이 설정된 문단은 `/api/sync/pull`의 `COALESCE(updated_at, timestamp) > since` 조건에서 과거 `updated_at`으로 평가되어 제2 기기(태블릿↔스마트폰)로 전파되지 않으며, `admin.py`·`quota.py`의 일일 번역량 통계까지 오염됩니다.
  2. **일괄 치환·승인 건 동기화 누락:** `sync.py` L924–949(`glossary_rules` `replace()`), `special_batch.py` 승격 루틴, `rule_classifier.py` 괄호 복원 루틴 모두 `SET translated = ...` 실행 시 `updated_at = now_ts`를 누락하여 변경 내역이 모바일 증분 다운로드 대상에서 누락됩니다.
  3. **`reading_logs` 매 업로드 50건 중복 삽입:** `sync_service.dart` L596–607은 매 수동 업로드마다 `db.query('reading_logs', orderBy: 'id DESC', limit: 50)` 전체를 전송하고, 서버 `sync.py` L897–901은 중복 검사 없이 무조건 `INSERT INTO reading_logs`를 수행하여 업로드 횟수에 비례해 독서 잔디(히트맵) 시간이 부풀려집니다.
  4. **역치환 롤백의 부수 손상:** `local_db_service.dart`의 `rollbackGlossaryRule()`은 단순 역방향(`replaceText -> findText`) 전체 치환을 수행해 원래부터 `replaceText`였던 정상 번역문까지 훼손합니다.
- **[구체적 개선 방안]**
  1. `translations.translated`를 변경하는 모든 `UPDATE` 쿼리(`sync.py`, `special_batch.py`, `rule_classifier.py`)에서 원본 `timestamp`는 불변으로 보존하고 `updated_at = int(time.time())`만 갱신하도록 표준화합니다.
  2. 서버 `reading_logs` 테이블에 `UNIQUE(date, book_title)` 인덱스를 추가하고, `INSERT INTO reading_logs ... ON CONFLICT(date, book_title) DO UPDATE SET read_seconds = MAX(reading_logs.read_seconds, excluded.read_seconds), pages_count = MAX(reading_logs.pages_count, excluded.pages_count)` 멱등(Idempotent) Upsert로 전환합니다.
  3. `local_glossary` 적용 시 치환 대상 `(chapter_id, pid, before_text)` 스냅샷 저널 테이블(`glossary_undo_log`)을 로컬 DB에 기록하여 `rollbackGlossaryRule()`이 정확히 변경된 문단만 원복하도록 수정합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 다중 기기(PC·폰·태블릿) 간 증분 동기화 누락 제로화, 일일 번역량/독서 히트맵 지표 왜곡 해소, 찾아바꾸기 롤백 무결성 확보.
  - **우선순위:** **상**

---

#### [A-3] 휴지통·정리 파이프라인의 타임스탬프 단위(s/ms) 혼용 및 정당 삭제 미등록으로 인한 자동 백업 동결
- **[해당 파일/모듈 경로]**
  - `server/services/translation_recovery.py` (`handle_verbatim_cleanup_items`, L89, L124–128, L149, L174, L200)
  - `server/services/cleanup_trash_service.py` (`delete_cleanup_queue_items` L190–236, `get_cleanup_notifications_data` L347–357, `get_cleanup_review_targets_data` L522–526)
  - `server/backup_utils.py` (`create_unified_backup`, L252–288)
- **[문제 원인]**
  1. **초(s) vs 밀리초(ms) 혼용 버그:** `translation_recovery.py`는 `TranslationTrash.deleted_at`과 `CleanupNotification.created_at`을 **밀리초(`int(time.time() * 1000)` ≈ `1.76e12`)**로 저장하는 반면, `cleanup_trash_service.py`와 `routers/translation.py`는 **초(`int(time.time())` ≈ `1.76e9`)**로 저장합니다.
     - 그 결과 `get_cleanup_notifications_data()`의 7일 만료 정리(`deleted_at < now - 7*86400`, 초 기준)에서 밀리초 레코드는 영원히 만료되지 않아 무한 누적됩니다.
     - 반대로 `get_cleanup_review_targets_data()`는 밀리초 기준(`deleted_at >= seven_days_ago_ms`)으로 조회하므로, `delete_cleanup_queue_items()`로 수동 정리한 초 단위 항목들은 확장 프로그램 검수 대상 목록에서 **100% 누락**됩니다.
  2. **자동 백업 오탐 중단(`negative_diff_anomaly`):** `cleanup_trash_service.py` L222와 `translation_recovery.py` L128에서 `translations` 행을 삭제할 때 `backup_utils.record_legitimate_deletion()`을 호출하지 않습니다. 이로 인해 직전 백업 대비 행 수가 감소하면 `create_unified_backup()`이 비정상 유실(`unaccounted > 0`)로 오판하여 **정기 자동 백업을 전면 중단하고 허위 긴급 `db_alert` 알림을 발송**합니다.
- **[구체적 개선 방안]**
  1. 프로젝트 전체 SQLite 정수 시각 규약을 **Unix Epoch Seconds(`int(time.time())`)**로 통일합니다. `translation_recovery.py`의 `* 1000`을 제거하고, 기존 데이터 호환을 위해 조회/만료 경계에서 `CASE WHEN deleted_at > 100000000000 THEN deleted_at / 1000 ELSE deleted_at END` 정규화 마이그레이션(또는 1회 보정 UPDATE)을 적용합니다.
  2. `delete_cleanup_queue_items()` 및 `handle_verbatim_cleanup_items()`의 삭제 트랜잭션 내부에 `record_legitimate_deletion(deleted_count, reason="cleanup_queue", conn=...)` 호출을 의무화합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 수동 정리 후 자동 백업이 멈추는 운영 장애 해결, 휴지통 복구 UI 누락 해소 및 만료 가비지 컬렉션 정상화.
  - **우선순위:** **상**

---

#### [A-4] 백그라운드 큐 알림 `ImportError` 침묵 장애 및 모듈 간 API 데이터 계약 불일치
- **[해당 파일/모듈 경로]**
  - `server/novel_queue.py` (`default_notify`, L154–158, L236–239) ↔ `server/notifications.py` (L287, L321, L375)
  - `server/services/translator_realtime_decisions.py` (`evaluate_episode_precheck`, L255) ↔ `server/quota.py` (`get_rpm_summary`, L465)
  - `extension/src/background/index.ts` (L332) ↔ `server/routers/translation.py` (`get_rpm_status`, L200–205)
  - `server/services/book_service.py` (L47) ↔ `server/routers/sync.py` (L227) & `server/routers/admin.py` (L143)
- **[문제 원인]**
  1. **큐 알림 완전 불능:** `novel_queue.py`의 `default_notify()`가 `from server.notifications import record_notification, send_ntfy`를 임포트하지만, `notifications.py`에는 `send_ntfy` 함수가 존재하지 않습니다. `ImportError`가 `try...except`에 잡혀 `record_notification()`조차 실행되지 않으므로, **대기열 소설 번역 실패·건너뛰기·전체 완료 알림이 SSE와 모바일 푸시 모두에서 100% 침묵**합니다.
  2. **실시간 TPM 보호 가드 무력화:** `translator_realtime_decisions.py` L255는 `q_summary.get("tpm_60s") >= 45000`을 검사하지만, `quota.py`의 `get_rpm_summary()`는 `"tpm_current"` 키를 반환하여 `tpm_60s`는 항상 `0`으로 평가됩니다.
  3. **확장 쾌속모드 딜레이 계약 불일치:** `extension/src/background/index.ts` L332는 `/rpm_status` 응답에서 `data.recommended_turbo_delay_ms`를 읽으나, 서버는 `data.rpm_status.recommended_turbo_delay`(초 단위)로 반환하여 항상 기본값 `2000ms`로 고정됩니다.
  4. **모바일 알림 클릭 URL 루프백 하드코딩 및 회차 집계 기준 상이:** `notifications.py`가 `click_url = "http://127.0.0.1:8001/..."`을 고정 저장하여 원격 모바일에서 링크 열기가 실패하며, `book_service.py`는 `COUNT(DISTINCT title)`로 회차 수를 세어 동명 소제목(예: `幕間`, `プロローグ`)이 있는 작품에서 `sync.py`(`COUNT(DISTINCT url)`)와 회차 수가 어긋납니다.
- **[구체적 개선 방안]**
  1. `novel_queue.py`에서 존재하지 않는 `send_ntfy` 임포트를 제거하고 `record_notification()`만 직접 호출합니다.
  2. `translator_realtime_decisions.py`의 키를 `q_summary.get("tpm_current", 0)`로 수정하고, `/rpm_status` 응답 스키마에 최상위 `recommended_turbo_delay_ms: int(delay_sec * 1000)` 필드를 명시적으로 포함하거나 확장 클라이언트의 파싱 경로를 일치시킵니다.
  3. `notifications.py`는 상대 경로(`"/admin#..."`)를 저장해 클라이언트가 자신의 `serverUrl` 기준으로 해석하게 변경하고, `book_service.py`의 회차 집계를 `COUNT(DISTINCT url)`로 통일합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 무인 번역 큐의 장애/완료 알림 즉시 복구, Gemini TPM 스파이크 방어선 정상 작동, 클라이언트 간 회차 수 및 스로틀링 일관성 확보.
  - **우선순위:** **상**

---

#### [A-5] 브라우저 확장 메시지 브리지의 `AbortSignal` 소실로 인한 무한 대기 및 비활성 탭 상시 폴링
- **[해당 파일/모듈 경로]**
  - `extension/src/core/api_client.ts` (`serverFetch`, L29–41)
  - `extension/src/background/index.ts` (`serverFetch` 핸들러, L233–254)
  - `extension/src/content.ts` (L68–95) & `extension/src/core/page_translator.ts` (L360–390)
  - `extension/src/core/state.ts` (`startStatusReporting`, L182–191)
- **[문제 원인]**
  1. **타임아웃 무력화:** `content.ts`(1.2s/1.0s)와 `page_translator.ts`(14s 사전 판별)는 `AbortController`를 생성해 `serverFetch(url, { signal: controller.signal })`에 전달하지만, `api_client.ts`가 `chrome.runtime.sendMessage`로 직렬화할 때 `options.signal`을 버리고 `background/index.ts`의 `fetch()`에는 타임아웃이 없습니다. 서버가 일시 지연되면 콘텐츠 스크립트가 타임아웃 없이 무한 대기하며 번역 파이프라인이 멈춥니다.
  2. **MV3 서비스 워커 슬립 방해 및 DOM 부하:** `state.ts`의 `startStatusReporting()`이 번역이 끝난 백그라운드 소설 탭에서도 영구적으로 `setInterval(..., 2000)`을 돌리며 매 2초마다 전체 `tr[data-pid]` DOM을 순회하고 `chrome.runtime.sendMessage`를 발송합니다. 열린 탭이 10개면 초당 5회의 불필요한 IPC와 서비스 워커 강제 활성 상태가 유지됩니다.
- **[구체적 개선 방안]**
  1. `serverFetch(path, options & { timeoutMs?: number })` 인터페이스로 개편하여 직렬화 가능한 `timeoutMs`를 백그라운드로 전달하고, `background/index.ts`에서 `AbortSignal.timeout(msg.timeoutMs ?? 30000)`을 `fetch()`에 바인딩합니다.
  2. `startStatusReporting()`의 고정 2초 타이머를 제거하고, `state.inflight > 0 || state.isTurboMode`인 활성 번역 구간에서만 디바운스(500ms) 보고를 수행하며 `document.visibilityState === 'hidden'`이고 유휴 상태일 때는 타이머를 자동 해제(`clearInterval`)합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 네트워크 지연 시 확장 멈춤(Hang) 현상 제거 및 다중 탭 오픈 시 브라우저 CPU/메모리 점유율 대폭 절감.
  - **우선순위:** **중**

---

#### [A-6] 코퍼스 AI DB(`corpus_ai.db`)의 `UNIQUE` 제약 누락으로 인한 중복 행 폭증 및 파이프라인 단절
- **[해당 파일/모듈 경로]**
  - `server/database_corpus.py` (`init_corpus_db`, L31–68)
  - `server/services/corpus_ai_service.py` (`sync_translation_to_corpus`, L482–530)
- **[문제 원인]**
  - `corpus_ai_service.py` L498–512는 어미 스타일 빈도 누적을 위해 `INSERT INTO style_profiles (...) VALUES (...) ON CONFLICT(id) DO UPDATE SET count = count + 1`을 실행하지만, `INSERT` 컬럼에 `id`를 넣지 않고 `database_corpus.py`의 `style_profiles` 테이블에는 `UNIQUE(folder_name, is_dialogue, ja_ending, ko_ending)` 제약이 없습니다.
  - 이로 인해 `ON CONFLICT` 분기가 절대 실행되지 않고 매번 `count = 1`인 중복 행이 무한 삽입되며, `corpus_templates` 역시 동일 패턴 중복 저장이 발생합니다.
- **[구체적 개선 방안]**
  1. `database_corpus.py`의 `style_profiles`에 `UNIQUE(folder_name, is_dialogue, ja_ending, ko_ending)`를, `corpus_templates`에 `UNIQUE(folder_name, pattern_ja, pattern_ko)` 제약을 선언하고, 기존 중복 행을 `GROUP BY` 합산 정리하는 초기화 보정 루틴을 추가합니다.
  2. `ON CONFLICT(folder_name, is_dialogue, ja_ending, ko_ending) DO UPDATE SET count = style_profiles.count + 1`로 Upsert 타겟 컬럼을 정정합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** `corpus_ai.db` 용량 비대화 방지 및 작품별 문체/어미 통계 신뢰도 정상화(Part 2 하이브리드 번역 기능의 기반 확보).
  - **우선순위:** **중**

---

### 1.2 성능 및 리소스 최적화

#### [P-1] 대용량 `translations` 테이블의 `timestamp`·표현식 인덱스 부재 및 쿼터 조회 시 3중 중복 스캔
- **[해당 파일/모듈 경로]**
  - `server/models.py` (`Translation`, L22–30) & `server/server.py` (`_ensure_indexes`, L270–284)
  - `server/quota.py` (`get_today_translations_count`, `get_today_episodes_count`, `get_quota_summary`, L250–355)
  - `server/notifications.py` (`/api/status/summary`, L95–145)
  - `server/routers/sync.py` (`/api/sync/pull`, L501–528) & `server/routers/admin.py` (L170–220)
- **[문제 원인]**
  1. **핵심 인덱스 누락:** 수십만~백만 행(550MB+)을 보유한 `translations` 테이블에 `updated_at`, `url`, `folderName`, `title` 인덱스는 존재하지만, **`timestamp` 컬럼 인덱스가 전혀 없습니다.** 또한 `/api/sync/pull`이 사용하는 `WHERE COALESCE(updated_at, timestamp) > ?` 조건은 함수 표현식이므로 기존 `ix_translations_updated_at` 인덱스를 타지 못하고 매 동기화마다 풀 테이블 스캔을 유발합니다.
  2. **매 폴링/업서트마다 2회 연속 풀 스캔:** 청크 저장 알림 및 모바일 5초 주기 `/api/status/summary` 호출 시마다 실행되는 `get_quota_summary()`가 별도 DB 세션 3개를 연속 생성하며, `get_today_translations_count()`와 `get_today_episodes_count()`에서 `WHERE timestamp >= window_ts` 풀 스캔 + 수백 개 `url IN (...)` 서브쿼리를 **캐시 없이 2번 반복 실행**합니다.
- **[구체적 개선 방안]**
  1. `server.py::_ensure_indexes()` 및 `models.py`에 아래 두 인덱스를 즉시 추가합니다 (`IF NOT EXISTS`로 무중단 생성):
     - `CREATE INDEX IF NOT EXISTS ix_translations_timestamp ON translations (timestamp);`
     - `CREATE INDEX IF NOT EXISTS ix_translations_sync_ts ON translations (COALESCE(updated_at, timestamp), url);`
  2. `quota.py::get_quota_summary()` 내부의 문단 수·회차 수 집계를 **단일 세션·단일 SQL(`SELECT COUNT(*), COUNT(DISTINCT url) ...`)**로 병합하고, 프로세스 메모리에 3초 TTL 캐시(신규 번역 Upsert 시에만 invalidate)를 두어 반복 폴링 시 DB 부하를 0으로 줄입니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** `/api/status/summary` 및 `/api/sync/pull` 쿼리 응답 시간 수백 ms → 수 ms 이내로 단축, 번역 중 디스크 I/O 및 CPU 스파이크 80% 이상 감소.
  - **우선순위:** **상**

---

#### [P-2] `NullPool` 기반 매 요청 SQLite 커넥션 재생성 및 PRAGMA·9종 Python UDF 반복 등록 오버헤드
- **[해당 파일/모듈 경로]**
  - `server/database.py` (`engine`, `set_sqlite_pragma`, `get_sqlite_conn`, L200–281)
- **[문제 원인]**
  - SQLAlchemy `engine`이 `poolclass=NullPool`로 설정되어 있고 `get_sqlite_conn()` 역시 매 호출마다 새로운 파일 디스크립터를 열고 닫습니다.
  - 커넥션이 열릴 때마다 `PRAGMA journal_mode=WAL`(DB 헤더 락 확인 수반)을 포함한 6개 PRAGMA 실행, `REGEXP`·`SIMILARITY`·`NORM_TITLE` 등 **9개의 Python 사용자 정의 함수(`create_function`) 등록**, `_sqlite_authorizer` 바인딩이 매 API 호출마다 반복되어 로컬 환경 I/O 레이턴시를 누적시킵니다.
- **[구체적 개선 방안]**
  1. DB 헤더에 영구 기록되는 `PRAGMA journal_mode=WAL`은 서버 부팅 시(`lifespan`) **단 1회**만 실행하도록 분리합니다.
  2. SQLAlchemy 엔진을 소규모 `QueuePool(pool_size=8, max_overflow=8, pool_pre_ping=True)`(`check_same_thread=False`, `busy_timeout=30000` 유지)로 전환하여 커넥션당 PRAGMA·UDF·Authorizer 등록이 최초 생성 시 1회만 일어나게 합니다.
  3. Raw `get_sqlite_conn(need_udfs: bool = False)`에 옵션을 두어 일반 CRUD/Sync 경로에서는 무거운 텍스트 유사도 UDF 등록을 생략하고, 검색/비정상 탐지 쿼리에서만 등록하도록 경량화합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 고빈도 API(`/check_translated_batch`, `/upsert_Status`, `/api/sync/*`) 처리량 향상 및 SQLite 파일 핸들 경합 감소.
  - **우선순위:** **상**

---

#### [P-3] `async def` 엔드포인트 내 동기 DB 블로킹 및 매 요청 `100,000`회 PBKDF2 동기 해시 연산
- **[해당 파일/모듈 경로]**
  - `server/server.py` (`lanovel_security_middleware` L399–450, 주기 작업 `batch_restore_brackets_in_db` L212)
  - `server/security.py` (`verify_token`, L39–53) & `server/routers/remote.py` (`require_token`, L51–58)
  - `server/routers/ai_review.py` (`get_ai_review_stats`, `trigger_initial_retranslate`, `get_reretranslate_queue`, `get_cause_reference`, L68–520)
  - `server/rule_classifier.py` (`batch_restore_brackets_in_db`, L367–395)
- **[문제 원인]**
  1. **메인 루프 PBKDF2 CPU 병목:** 비동기 미들웨어 `lanovel_security_middleware`가 모바일/원격 LAN 요청마다 `verify_token()`을 동기 호출하여 `hashlib.pbkdf2_hmac('sha256', ..., 100_000)`을 메인 이벤트 루프에서 반복 계산합니다. 모바일 앱이 삽화 수십 장을 병렬 로드하거나 상태 폴링을 수행할 때 이벤트 루프가 직접 블로킹되며, `/api/remote/*` 라우트는 미들웨어 검증 직후 `require_token`에서 **동일 요청당 2회 중복 해싱**까지 수행합니다.
  2. **`async def` 내 동기 풀 스캔:** `ai_review.py`의 다수 라우트가 `async def`로 선언된 상태에서 내부적으로 동기 SQLAlchemy 쿼리와 Python `REGEXP` UDF 전체 스캔(`get_abnormal_translations_data`)을 직접 호출해, 검수 통계 조회 중 전체 서버의 SSE/WebSocket/번역 응답이 함께 멈춥니다.
  3. **30분 주기 무인덱스 전체 스캔:** `batch_restore_brackets_in_db()`가 30분마다 `WHERE TRIM(original) LIKE '「%」'`로 전 테이블을 반복 스캔합니다.
- **[구체적 개선 방안]**
  1. `security.py::verify_token()`에 검증 통과 토큰의 단방향 다이제스트(`hmac.compare_digest` 기반 SHA-256 키 → 만료/무효화 시 clear되는 인메모리 캐시)를 도입하여 최초 1회만 PBKDF2를 수행하고 이후 요청은 `O(1)` 마이크로초 단위로 검증하며, `remote.py`는 `request.state.authenticated` 플래그를 재사용합니다.
  2. `ai_review.py`에서 `await`가 없는 순수 동기 DB 라우트는 FastAPI가 스레드풀에서 실행하도록 `def`로 변경하거나, `await starlette.concurrency.run_in_threadpool(...)`로 감쌉니다.
  3. `batch_restore_brackets_in_db()`는 마지막 검사 `last_checked_id`(메모리/메타 테이블 워터마크) 이후 추가·수정된 행(`WHERE id > ? OR updated_at > ?`)만 증분 검사하도록 변경합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** LAN 원격 접속·삽화 다중 로딩 시 응답 지연 해소 및 검수 스캔 중 WebSocket/SSE 끊김 방지.
  - **우선순위:** **상**

---

#### [P-4] 모바일 메인 UI Isolate의 전 챕터 Zlib 일괄 해제·재압축 및 포그라운드 중복 폴링
- **[해당 파일/모듈 경로]**
  - `mobile_app/lib/services/local_db_service.dart` (`applyGlossaryRule` L993–1096, `previewFindReplace` L1100–1199, `searchSimilarTranslations` L1462–1539)
  - `mobile_app/lib/services/status_dashboard_service.dart` (`enterForeground`, L120–140)
- **[문제 원인]**
  1. **UI 스레드 프리징 및 메모리 피크:** `applyGlossaryRule()`과 `previewFindReplace()`에서 `folderScope == '__all__'`일 때 `db.query('chapters', columns: ['id', 'compressed_content'])`로 수천 개 회차의 압축 BLOB 전체를 한 번에 메모리에 올린 뒤, Flutter **메인 UI Isolate**에서 동기 `ZLibDecoder` → `utf8.decode` → `jsonDecode` → 정규식 치환 → `ZLibEncoder` 루프를 실행하여 화면 멈춤(Jank/ANR)과 OOM 위험을 초래합니다.
  2. **SSE 연결 중 불필요한 5초 폴링 및 외부망 타임아웃:** 포그라운드 진입 시 `NotificationService`가 이미 SSE 스트림을 유지하고 있음에도 `StatusDashboardService`가 무조건 5초마다 `/api/status/summary`를 HTTP 폴링하며, 외출 중(비신뢰 셀룰러 네트워크)에도 사설 LAN IP로 5초마다 4초 타임아웃 요청을 반복 발생시킵니다.
- **[구체적 개선 방안]**
  1. `local_db_service.dart`에서 회차 조회를 `LIMIT 100 OFFSET ?` 커서 배치로 분할하고, Zlib 압축 해제·정규식 매칭·Diff 생성·재압축 연산을 `Isolate.run()` 워커로 오프로딩합니다.
  2. `StatusDashboardService.syncStatus()` 실행 전 `SyncService.isConnectedToTrustedWifi()`(또는 Tailscale 대역 감지) 게이트를 적용하고, SSE가 정상 연결(`isConnected`)된 상태에서는 폴링 주기를 60초로 늦추며 SSE 이벤트를 통해 진행률을 즉시 반영합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 모바일 대량 찾아바꾸기·유사 번역 검색 시 60/120fps UI 반응성 유지 및 모바일 배터리/네트워크 소모 절감.
  - **우선순위:** **중**

---

#### [P-5] `hdtrans.exe` 매 청크 콜드 프로세스 생성 오버헤드 및 도메인 용어집 단절
- **[해당 파일/모듈 경로]**
  - `server/services/hdtrans_service.py` (`translate_lines`, L40–95)
  - `tools/hdtrans/README.txt` & `tools/hdtrans/hdtrans-data/user/hdtrans.config.example.yaml`
- **[문제 원인]**
  - `hdtrans_service.py`가 호출될 때마다 `subprocess.run([exe_path, "--each"], input=...)`으로 신규 프로세스를 띄워 한일 사전 데이터를 매번 디스크에서 다시 적재하며, LANOVEL이 보유한 작품별 인명 규칙(`character_rules.json`)이 `hdtrans-data/user/names.txt`·`userdict.txt`에 전달되지 않아 고유명사 오역이 발생합니다.
- **[구체적 개선 방안]**
  - 회차 단위 일괄 호출로 서브프로세스 생성 횟수를 최소화하거나 장기 실행 stdin/stdout 파이프 워커 풀(1 프로세스 상주, 크래시 시 자동 재기동)을 두고, 작품 전환 시 `names.txt`를 동기화하는 어댑터를 추가합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 오프라인 기계번역 레이턴시 단축 및 조사 자동 보정 기반 인명 번역 정확도 향상.
  - **우선순위:** **하**

---

### 1.3 유지보수성 및 확장성

#### [M-1] 소설 플랫폼 파서·URL 정규화 로직의 5중 파편화 및 `GET` 요청 내 직렬 외부 스크래핑 결합
- **[해당 파일/모듈 경로]**
  - `server/services/collector_service.py`, `server/routers/toc_importer.py`, `server/routers/unclassified.py` (`get_unclassified_novels`, L95–210), `server/routers/books.py` (L245–315), `server/novel_queue.py` (`normalize_overview_url`, L60–115)
  - `extension/src/scrapers/*` & `extension/src/core/adaptive_throttle.ts` (`getNovelWorkKey`)
- **[문제 원인]**
  - 동일한 소설 플랫폼(Syosetu/Nocturne, Kakuyomu, Alphapolis, Hameln)의 URL 정규화와 목차/제목 추출 로직이 5개 서버 모듈과 확장 스크립트에 각기 다른 HTML 파서(`BeautifulSoup`, `selectolax`, 취약한 정규식 `<div ...>(.*?)</div>`)로 중복 구현되어 있습니다. 그 결과 Kakuyomu `__NEXT_DATA__` `tableOfContentsV2` 파싱은 `toc_importer.py`에만 있고, Hameln 지원은 `toc_importer.py`와 `novel_queue.py`에서 빠져 있는 등 기능 편차가 심각합니다.
  - 특히 `GET /api/unclassified_novels`는 조회 요청 도중 미캐시 URL들에 대해 외부 소설 사이트 HTTP 요청을 **직렬 루프**로 직접 수행하여 페이지 로딩 지연을 유발합니다.
- **[구체적 개선 방안]**
  1. `server/platforms/` 패키지(`base.py`, `syosetu.py`, `kakuyomu.py`, `alphapolis.py`, `hameln.py`)를 신설하여 `normalize_work_url()`, `normalize_episode_url()`, `parse_toc_and_metadata()` 인터페이스를 단일 `selectolax` 기반 어댑터로 통합합니다.
  2. `GET /api/unclassified_novels`는 DB 캐시(`novel_title_cache`)만 즉시 반환하고, 미확인 URL은 `TaskManager` 백그라운드 잡으로 비동기 수집하도록 분리합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 신규 소설 사이트 추가 및 DOM 변경 대응 시 수정 지점을 5곳 → 1곳으로 축소, 미분류 목록 조회 즉시 응답 보장.
  - **우선순위:** **상**

---

#### [M-2] ORM·Raw SQLite 이중 접근 구조, 핫 패스 런타임 DDL 난립 및 스키마 정의 누락
- **[해당 파일/모듈 경로]**
  - `server/models.py`, `server/database.py`, `server/alembic/`
  - `server/routers/sync.py` (L630, L654, L684, L885, L956), `server/backup_utils.py` (L46), `server/routers/unclassified.py` (L22)
- **[문제 원인]**
  - 동일 테이블을 라우터마다 SQLAlchemy ORM(`SessionLocal`)과 Raw `sqlite3`(`get_sqlite_conn`)로 혼용해 접근하며, `reading_logs`·`legitimate_deletions`·`novel_title_cache` 등은 `models.py`에 선언조차 되지 않은 채 각 API 요청 핸들러 내부에서 매 요청마다 `CREATE TABLE IF NOT EXISTS` DDL을 실행하고 있습니다.
- **[구체적 개선 방안]**
  1. 모든 영속 테이블(`ReadingLog`, `LegitimateDeletion`, `NovelTitleCache` 등)을 `server/models.py`에 명시적으로 등록하고, 요청 핸들러 내부의 런타임 `CREATE TABLE` 문을 전량 제거하여 `lifespan` 초기화 및 Alembic 마이그레이션으로 일원화합니다.
  2. 라우터 계층의 직접 SQL 작성을 `server/repositories/` 계층으로 단계적 캡슐화합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 스키마 가시성 확보, 마이그레이션 누락 방지 및 SQLite 스키마 락 경합 제거.
  - **우선순위:** **중**

---

#### [M-3] 네트워크 주소·특정 작품 인명 규칙 하드코딩 및 비원자적 JSON 상태 파일 입출력
- **[해당 파일/모듈 경로]**
  - `extension/src/core/api_client.ts` 외 10개 TS 파일 (`http://127.0.0.1:8001`), `server/settings.py` (L68–73), `mobile_app/lib/services/preferences_service.dart` (L77)
  - `server/routers/db_editor.py` (`CHARACTER_RULES_FILE`, L30–82, L399–465)
  - `server/services/reviewed_service.py` (`reviewed_registry.json`, L25–95)
- **[문제 원인]**
  1. 확장 프로그램 내 10여 개 파일에 `127.0.0.1:8001`이 개별 하드코딩되어 있고(`README.md`는 `8000`으로 표기 불일치), `settings.py`와 `preferences_service.dart`에 개발자 개인 사설/Tailscale IP(`192.168.219.103`, `100.126.88.22`)가 기본값으로 박혀 있습니다.
  2. `db_editor.py` 파이썬 소스 코드 내부에 특정 소설 캐릭터 고유명사(`悠 -> 유우`, `百合華 -> 유리카` 등) 판별 휴리스틱이 하드코딩되어 있어 범용 엔진 구조를 해칩니다.
  3. `character_rules.json`과 `reviewed_registry.json`을 락 없이 `open(..., "w")`로 직접 덮어써, 동시 요청 시 JSON 파일 손상(절단) 위험이 있습니다.
- **[구체적 개선 방안]**
  1. 확장 프로그램의 서버 URL을 `extension/src/core/config.ts`(`chrome.storage.local` 기반 동적 조회, 기본 `http://127.0.0.1:8001`) 단일 상수로 통합하고 문서 포트 표기를 일치시킵니다.
  2. `db_editor.py`의 특정 작품 인명 휴리스틱을 외부 데이터 파일(`data/character_rules.json`의 `context_hints` 필드)로 분리합니다.
  3. JSON 상태 파일 저장 시 `threading.RLock` + 임시 파일 기록 후 `os.replace()` 원자적 교체 패턴을 적용합니다(장기적으로 SQLite 테이블로 이관).
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 환경 이식성 향상, 동시 요청 시 설정/검수 레지스트리 파일 파손 원천 방지, 코드-데이터 분리 달성.
  - **우선순위:** **중**

---

#### [M-4] 초대형 단일 파일(God File) 집중 및 레거시 백업 산출물의 소스 트리 혼재
- **[해당 파일/모듈 경로]**
  - `server/services/decision_modules.py` (3,653줄), `server/templates/decisions.html` (313KB)
  - `mobile_app/lib/ui/library/library_screen.dart` (4,098줄), `mobile_app/lib/ui/viewer/reader_screen.dart` (2,584줄), `mobile_app/lib/ui/decisions/decisions_hub_screen.dart` (138KB)
  - `server/static/admin.js.bak` (211KB), `extension/legacy_backup/*`
- **[문제 원인]**
  - 단일 파일에 UI 렌더링·비즈니스 상태·다이얼로그·네트워크 호출이 모두 결합되어 수정 시 사이드 이펙트 추적이 어렵고 Flutter 위젯 부분 리빌드 최적화가 제한됩니다. 또한 Git으로 버전 관리 중임에도 `.bak` 파일과 `legacy_backup/` 폴더가 워크스페이스에 남아 탐색 비용을 높입니다.
- **[구체적 개선 방안]**
  1. `decision_modules.py`를 도메인별 서브모듈(`server/services/decisions/{glossary,style,abnormal,episode}.py`)로 분리합니다.
  2. Flutter `LibraryScreen`과 `ReaderScreen`에서 컨트롤러 상태(`ChangeNotifier` / `ValueNotifier`)와 바텀시트·드로어·카드 위젯을 개별 파일로 분리합니다.
  3. 불필요한 `.bak` 및 `legacy_backup/` 산출물을 아카이브 정리합니다.
- **[기대 효과 및 우선순위]**
  - **기대 효과:** 코드 탐색·리뷰 속도 향상, Flutter 불필요한 전체 화면 `setState` 리빌드 감소.
  - **우선순위:** **중**

---

## Part 2. 실용적 추가 기능 추천안

현재 LANOVEL에 이미 구축되어 있는 핵심 자산(`translation_engine`, `character_rules`, `local_glossary`, `corpus_ai_service`, `hdtrans_service`, `novel_queue`, `RemoteHub`, `NovelIllustration`, `TtsAudioService`)을 유기적으로 연결하여 최소 비용으로 최대 가치를 창출할 수 있는 **6가지 실용 확장 기능**입니다.

---

### [추천 1] 작품별 인명·용어집 프롬프트 자동 주입 및 `hdTrans` 사용자 사전 실시간 브리지
- **핵심 개념:** 사후 교정(번역이 끝난 뒤 찾아바꾸기나 `db_editor`로 오역을 고치는 방식)에 머물러 있는 용어·인명 데이터를 **사전 예방형(Pre-Translation Context Injection)**으로 전환합니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **용어 레지스트리 통합 로더 (`server/services/glossary_context_service.py` 신설):**
     - `routers/db_editor.py`가 관리하는 `character_rules.json`(작품별 `source -> target` 인명 매핑)과 `routers/sync.py`의 `glossary_rules`(모바일↔PC 동기화 용어 규칙), `services/dictionary_service.py`를 단일 메모리 캐시로 조회합니다.
  2. **Gemini 프롬프트 초경량 필터링 주입 (`server/services/translation_engine.py` 확장):**
     - `_build_translation_prompt()` 호출 시 작품의 수백 개 용어를 전부 넣지 않고, **현재 번역할 청크(`texts` 배열 합본)에 실제로 등장(`term in chunk_ja_text`)하는 고유명사·호칭 규칙만 추출**하여 `[고유명사/인명 표기 준수 규칙]` 블록으로 시스템 프롬프트에 동적 삽입합니다(청크당 추가 토큰 30~80개 미만).
  3. **`hdTrans` 사전 자동 컴파일 (`server/services/hdtrans_service.py` 연결):**
     - `character_rules.json` 저장 이벤트 발생 시 `tools/hdtrans/hdtrans-data/user/names.txt` 및 `userdict.txt` 포맷으로 자동 내보내어, `hdTrans` 오프라인 엔진도 한국어 조사(`은/는`, `이/가`, `을/를`)를 인명 받침에 맞춰 정확히 변환하도록 연결합니다.
- **기대 가치:** 회차 간 인명·호칭 표기 흔들림(예: `유우`/`하루카`/`유우키` 혼재)을 초벌 번역 단계에서 원천 차단하여 사후 검수(`CharacterFixerScreen`) 작업량을 70% 이상 절감하고 API 재번역(Reroll) 쿼터를 아낍니다.

---

### [추천 2] 3계층 하이브리드 제로-쿼터 번역 캐스케이드 및 백그라운드 코퍼스 자동 학습
- **핵심 개념:** 현재 일일 500회(`api_quota_limit = 500`)로 제한된 Gemini API 쿼터를 극대화하기 위해, 이미 구축되어 있으나 번역 라우터와 분리된 **`corpus_ai_service.py` + `hdtrans_service.py` + `translation_engine.py`를 3단계 캐스케이드 파이프라인으로 직결**합니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **Tier-0 코퍼스 즉시 치환 (`routers/translation.py::translate_batch` 앞단 연결):**
     - 청크 유입 시 `corpus_ai_service.synthesize_translation(folder_name, line)`을 먼저 호출하여, 작품 내 반복 정형구(상태창 스탯 표기, 짧은 감탄사 `「……！」`, 의성어, 고정 대사 패턴 등 신뢰도 `>= 0.92` 매칭 문장)는 API 호출 없이 즉시 확정하고 미매칭 문장만 Gemini 배치로 보냅니다.
  2. **Tier-1 쿼터 임계치 스마트 폴백 (`quota.py` + `hdtrans_service.py` 연동):**
     - `quota.py::get_quota_summary()` 기준 일일 쿼터 소진율이 90% 이상이거나 `429 RESOURCE_EXHAUSTED` 발생 시, 번역 중단 대신 `hdtrans_service.translate_lines()`로 초벌 번역을 생성해 `special_batch_staging`(`routers/special_batch.py`) 또는 `[초벌]` 플래그로 적재하고 다음 초기화 시간(`quota_reset_hour`) 이후 `ai_review` 큐에서 고품질 모델로 자동 승격합니다.
  3. **백그라운드 증분 학습 워커 (`services/task_manager.py` 연동):**
     - 사용자가 모바일/PC에서 번역을 승인·수정(`approve`, `push_changes_to_pc`)할 때 `TaskManager` 백그라운드 큐를 통해 `corpus_ai_service.sync_translation_to_corpus()`([A-6] `UNIQUE` 수정본)를 비동기 실행해, 읽고 고칠수록 해당 작품의 말투·어미 정확도가 실시간으로 진화하게 만듭니다.
- **기대 가치:** 동일 일일 API 쿼터(500 RPD)로 번역 가능한 실질 회차 처리량 20~35% 증대 및 쿼터 소진 시에도 끊김 없는 열람 경험 제공.

---

### [추천 3] 서버 사이드 뉴럴 TTS 오디오북 배치 생성기 및 문장(`pid`) 타임스탬프 싱크 리더
- **핵심 개념:** 현재 프로젝트에는 모바일 `TtsAudioService`(`tts_audio_service.dart`), `tts_player_panel.dart`, 그리고 서버 다운로드 엔드포인트 `GET /api/sync/tts-pack`(`routers/sync.py` L1170~)이 **이미 구현되어 있으나, 정작 서버의 `{data_dir}/tts_cache/{md5(url)}.mp3` 파일을 생성하는 백엔드 생성기가 비어 있는 상태**입니다. 이를 완성하여 고품질 오디오북 + 문장 하이라이트 싱크 리더로 확장합니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **TTS 배치 합성 서비스 신설 (`server/services/tts_generator_service.py`):**
     - `edge-tts`(무료 한국어 뉴럴 음성 `ko-KR-SunHiNeural` / 대화문 화자 분리 옵션) 또는 로컬 TTS 백엔드를 사용하여 회차별 `translations` 문단들을 순차 합성합니다.
     - 합성 시 각 문단(`pid`)의 시작·종료 오디오 오프셋을 기록한 `{url_hash}.cues.json`(`[{"pid": "p1", "start_ms": 0, "end_ms": 2840}, ...]`)과 `{url_hash}.mp3`를 `settings.data_dir/tts_cache/`에 함께 저장합니다.
  2. **생성 트리거 및 상태 알림 (`TaskManager` + `notifications.py`):**
     - PC 어드민 도서 상세 및 모바일 목차 드로어(`toc_drawer.dart`)에서 "선택 회차 오디오팩 생성" 요청 시 `POST /api/tts/enqueue` → `TaskManager`가 백그라운드 합성 후 완료 시 `record_notification("tts_ready", ...)`으로 모바일 SSE 알림을 발송합니다.
  3. **모바일 싱크 하이라이트 재생 (`TtsAudioService` + `ReaderScreen`):**
     - 기존 `/api/sync/tts-pack` ZIP 응답에 `.cues.json`을 함께 패키징하고, `TtsAudioService`의 `player.positionStream`과 `cues.json`을 매칭해 현재 읽고 있는 `pid`를 `ValueNotifier<String?> activeTtsPid`로 방출하면 `ReaderScreen`이 해당 문단을 자동 포커싱·스크롤합니다.
- **기대 가치:** 이미 80% 구축된 모바일 오디오 인프라를 즉시 활성화하여 이동/운전 중 백그라운드 청취 및 화면 복귀 시 정확한 읽던 문장(`pid`) 자동 연동 달성.

---

### [추천 4] 관심 연재작 신간 자동 감지 워처 및 무인 번역 큐 스케줄러
- **핵심 개념:** 연재 중인 일본 웹소설의 최신 화 업로드를 일일이 브라우저로 들어가 확인할 필요 없이, 서버가 주기적으로 목차(TOC)를 대조해 신규 회차를 감지하고 유휴 쿼터 시간대에 자동 번역을 준비합니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **구독 플래그 확장 (`models.py::BookMetadata` + `novel_works`):**
     - `BookMetadata`에 `watch_updates` (`Boolean`), `overview_url`, `last_checked_at`, `remote_episode_count` 컬럼을 추가합니다.
  2. **경량 증분 TOC 폴러 (`server/platforms/` 통합 파서 + `server.py` 주기 태스크):**
     - [M-1]에서 통합한 `PlatformAdapter.parse_toc_and_metadata()`를 재사용하여 `watch_updates=True`인 작품들의 목차 URL 목록을 하루 2~3회(지터 적용) 조회하고, `SELECT DISTINCT url FROM translations WHERE folderName = ?`와 차집합을 계산해 미번역 신규 회차 수를 산출합니다.
  3. **모바일 배지 및 무인 큐 자동 적재 (`novel_queue.py` + `remote_control.py` 연동):**
     - 신규 회차 발견 시 `notifications.py::record_notification()`으로 모바일에 `"『작품명』 신규 2화 업데이트"` 알림 및 서재 카드 `NEW` 배지를 표시합니다.
     - 사용자가 `auto_enqueue` 옵션을 켠 작품은 쿼터 리셋(`quota_reset_hour` 직전 잔여 쿼터 보유 시) 구간에 `novel_queue.py` 대기열에 첫 미번역 회차 URL을 자동 등록하고 `RemoteHub`를 통해 열려 있는 Chrome 확장의 큐 세션을 트리거합니다.
- **기대 가치:** 다수 연재작 추적 자동화 및 잉여 일일 Gemini 쿼터의 낭비 없는 무인 야간/백그라운드 소진.

---

### [추천 5] 루비(`<ruby>`)·인라인 삽화(`NovelIllustration`)·표지 통합 표준 EPUB 3.0 내보내기 엔진
- **핵심 개념:** 현재 `routers/books.py`의 내보내기 기능은 평문/단순 포맷 수준에 머물러 있어, LANOVEL의 강점인 **일본어 루비(후리가나) 표기**, **문단 위치(`after_pid`) 지정 인라인 삽화**, **작품 표지·시놉시스 메타데이터**를 외부 전자책 단말기(이북 리더기, Apple Books, Google Play 북)로 가져갈 수 없습니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **루비 파서 서버 공유 모듈화 (`server/services/epub_builder_service.py`):**
     - `extension/src/core/ruby_renderer.ts` 및 `mobile_app/lib/ui/viewer/novel_ruby_text.dart`에 구현된 루비 마크업 정규식(`｜한자《루비》`, `한자(루비)` 등)을 Python으로 동일하게 이식해 표준 XHTML5 `<ruby>한자<rt>루비</rt></ruby>` 태그로 변환합니다.
  2. **인라인 삽화 및 메타데이터 결합 (`illustration_service.py` + `BookMetadata`):**
     - `NovelIllustration` 테이블에서 해당 작품의 삽화를 조회하여 `resolve_illustration_abs_path()`로 이미지 바이너리를 `OEBPS/images/`에 패킹하고, 각 회차 XHTML 생성 시 `after_pid`(`TOP`, 특정 `pid`, `END`) 위치에 `<figure><img .../><figcaption>caption</figcaption></figure>`를 정확히 삽입합니다.
     - `BookMetadata`의 `cover_image`, `author`, `tags`, `synopsis`를 `content.opf` 및 표지 XHTML에 매핑합니다.
  3. **PC/모바일 원클릭 다운로드 (`GET /api/books/{folder_name}/export/epub`):**
     - 외부 무거운 의존성 없이 Python 표준 `zipfile` + `xml.etree.ElementTree`만으로 EPUB 3.0 컨테이너를 스트리밍 생성하며, 원하는 권/회차 범위(예: 1~50화 분권) 지정 옵션을 지원합니다.
- **기대 가치:** E-Ink 리더기 완벽 호환, AI 생성 표지·삽화(`novel-cover`, `novel-illustration` 워크플로우 결과물)가 결합된 소장용 정식 라이트노벨 전자책 패키징 완성.

---

### [추천 6] 기기 간 실시간 독서 위치 핸드오프(Continuity) 및 충돌 인지형(3-Way Diff) 동기화 스튜디오
- **핵심 개념:** PC 웹 뷰어/브라우저 확장에서 읽거나 검수하던 정확한 문단(`#pid`)을 태블릿에서 1탭으로 이어 열고, 반대로 PC와 모바일에서 같은 문장을 동시에 수정했을 때 무작정 덮어쓰지 않고 인라인 Diff로 선택 병합합니다.
- **아키텍처 관점 구현 방향 (기존 모듈 재사용/연결)**
  1. **실시간 핸드오프 브로드캐스트 (`remote_control.py` + `RemoteControlService`):**
     - 이미 연결되어 있는 WebSocket 허브(`RemoteHub`: 확장 `remote_ws.ts` ↔ 서버 `remote_control.py` ↔ 모바일 `remote_control_service.dart`)에 경량 이벤트 `reading_handoff`(`{book_name, chapter_url, chapter_title, pid, device_name}`)를 추가합니다.
     - 모바일 `LibraryScreen` 상단 배너 또는 `ReaderScreen` 메뉴에서 "PC 브라우저 현재 화 열기" / "모바일로 현재 문단 보내기" 실행 시 `ReaderScreen(bookName: ..., initialChapterTitle: ..., initialPid: ...)`(이미 생성자에 `initialPid` 지원 완비!)로 즉시 점프합니다.
  2. **낙관적 동시성 제어 기반 충돌 감지 (`local_db_service.dart` + `sync.py` + `text_diff_helper.dart`):**
     - `local_db_service.dart::updateSentence()`가 `offline_change_queue`에 이미 저장하고 있는 `before_translated` 필드(L837)를 서버 `push_changes_to_pc`(`sync.py`)에서 검증합니다.
     - 서버 DB의 현재 `translated`가 모바일이 알고 있던 `before_translated`와 다를 경우(PC에서 그사이 수정됨), 덮어쓰기 대신 `conflicts: [{id, pid, original, server_text, mobile_text}]` 배열을 응답으로 반환하고, 모바일의 기존 `TextDiffHelper`(`text_diff_helper.dart`) UI를 재사용해 사용자가 1탭으로 PC본/모바일본/직접병합을 선택하게 합니다.
- **기대 가치:** PC 검수 ↔ 태블릿 독서 전환 마찰 제로화 및 양방향 오프라인 편집 시 데이터 덮어쓰기 사고 완벽 방지.

---

## 3. 단계별 실행 로드맵 (Action Plan)

| 단계 | 목표 | 대상 항목 | 예상 난이도 | 핵심 검증 포인트 |
| :--- | :--- | :--- | :---: | :--- |
| **Phase 1**<br>(즉시 조치) | **데이터 무결성 및 침묵 버그 긴급 복구** | **[A-1]** 부분 삭제 Tombstone 분리<br>**[A-2]** `updated_at` 갱신 및 `reading_logs` 멱등화<br>**[A-3]** 휴지통 타임스탬프(초) 통일 및 정당 삭제 등록<br>**[A-4]** `novel_queue` `send_ntfy` 제거 및 키 정합화 | 낮음~중간 | 단락 1개 삭제 후 모바일 동기화 시 회차 보존 확인, 정리 작업 후 백업 정상 수행 확인 |
| **Phase 2**<br>(성능 가속) | **로컬 DB·인증·UI 병목 제거** | **[P-1]** `timestamp` 및 `COALESCE` 인덱스 + 쿼터 캐시<br>**[P-2]** `QueuePool` 전환 및 WAL 1회 실행<br>**[P-3]** PBKDF2 토큰 캐시 및 `ai_review` 스레드풀 분리<br>**[P-4]** 모바일 Zlib `Isolate.run()` 오프로딩 | 중간 | `/api/status/summary`·`/api/sync/pull` 쿼리 플랜(`SEARCH` 전환) 확인, 모바일 전체 치환 시 프레임 드롭 제로 확인 |
| **Phase 3**<br>(구조 정돈) | **결합도 완화 및 유지보수 기반 확립** | **[A-5]** 확장 `timeoutMs` 직렬화 및 유휴 폴링 중단<br>**[A-6]** `corpus_ai.db` `UNIQUE` 제약 보강<br>**[M-1]** `server/platforms/` 파서 단일화<br>**[M-2]** `models.py` 스키마 일원화 & **[M-3]/[M-4]** 모듈 분리 | 중간~높음 | 4개 소설 플랫폼 URL/목차 단위 테스트 통과, 확장 다중 탭 오픈 시 백그라운드 워커 유휴 전환 확인 |
| **Phase 4**<br>(가치 확장) | **핵심 신규 기능 순차 도입** | **[추천 1]** 인명/용어집 프롬프트 동적 주입<br>**[추천 2]** 3계층 코퍼스+hdTrans+Gemini 캐스케이드<br>**[추천 3]** 서버 뉴럴 TTS 배치 & `pid` 싱크 리더<br>**[추천 5]** 루비·삽화 통합 EPUB 3.0 내보내기<br>**[추천 4]** 연재 워처 & **[추천 6]** 핸드오프/3-Way 병합 | 단계별 선택 | 인명 표기 일관성 지수, 일일 동일 쿼터당 번역 문단 수 증가율, EPUB 3.0 리더기 렌더링 호환성 |
