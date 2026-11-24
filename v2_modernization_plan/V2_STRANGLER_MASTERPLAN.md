# LANOVEL V2 전체 스트랭글러(Strangler) 현대화 마스터플랜 (개정 2판)

> **문서 목적**: 1인 사용자의 라노벨 번역 & 독서 경험을 위해, 엔터프라이즈 오버엔지니어링을 배제하고 기존 시스템(V1)의 무중단 일상을 보장하면서 레거시를 점진적으로 도려내어 V2로 전환하는 스트랭글러(Strangler Fig) 실행 계획을 정의합니다.
> **작성 일자**: 2026-11-02 (초안) / **개정 1판**: 2026-11-02 (원안 기술 검토 반영) / **개정 2판**: 2026-11-02 (서버·모바일·확장 실코드 대조 검토 반영)
> **아키텍처 성격**: 1인 전용 (Single-User), 로컬 퍼스트 (Local-First), 무인 자율화 (Headless Autonomous)
> **상태**: 개정안 — 각 Phase 착수 전 PoC(§6) 통과 시 확정

---

## 0. 개정 요약

### 0-1. 개정 1판 (원안 대비)

| 항목 | 원안 | 개정안 | 사유 |
| :--- | :--- | :--- | :--- |
| 실행 순서 | 번역기 → Svelte → libSQL → 싱크 | **DB 타임머신 → 번역기 → 싱크 보강 → Svelte(+확장 완전 폐기)** | 최저비용·최대안전 항목 선행, 확장 폐기 의존성 모순 해소 |
| 무인 번역 수단 | Playwright Stealth 전면 도입 | **httpx + 파서 기본**, Playwright는 필요 사이트 한정 폴백 | 대상 사이트 SSR, `toc_importer.py`가 이미 HTTP로 수집 중 |
| 확장 폐기 시점 | Phase 1 완료 즉시 전체 폐기 | **Phase 1: 번역 실행 역할만 이관** / 독서 보조 기능은 Phase 4에서 폐기 | 확장이 독서 UX·원본 점프 기능까지 담당 |
| DB 안전 | `libsql_experimental` 교체 + 로컬 WAL PITR | **드라이버 유지 + Litestream 연속 복제/시점 복원** | libSQL 전제 다수가 사실과 다름(§5-A-4) |
| 성공 기준 | "렉 0", "0초", "위험 0%" | **측정 가능한 수치 KPI** | 검증 불가능한 목표 제거 |

### 0-2. 개정 2판 (실코드 대조 반영)

| 항목 | 개정 1판 | 개정 2판 | 근거 |
| :--- | :--- | :--- | :--- |
| Phase 0 PoC | 유휴 72시간 복제 | **동시 부하(번역 쓰기 + 1시간 백업 + `/full-pack`) 조건 72시간** + 허브 Graceful Stop | `NullPool` + `mmap 256MB`, 허브 `taskkill /F /T` |
| Phase 0 대안 | 5분 주기 전체 스냅샷 | **트리거 기반 Append-only 변경 저널 + 기존 1시간 백업 유지** | DB 실측 1,182MB → 5분 스냅샷 시 하루 약 340GB |
| Phase 2 정의 | 증분 `/pull` 신설, `/push` 폐기 | **기존 증분 파이프라인의 결함 수리**, `/push`는 **영구 유지** | `pull_changes_from_pc`·`performIncrementalSync`·`push_changes_to_pc` 이미 가동 중 |
| Phase 2 커서 | `timestamp` 재사용 | **신규 `updated_at` 컬럼 + 트리거 자동 갱신 + `(updated_at, id)` 인덱스** | `timestamp` 갱신 시 통계(`TO_QUOTA_DATE(timestamp)`) 왜곡 |
| Phase 2 실시간 알림 | `/api/remote/ws` 재사용 | **모바일 전용 인증 소켓 `WS /api/sync/ws` 신설** | `/api/remote/ws`는 루프백 + `chrome-extension://` 외 4403 차단 |
| Phase 1 신데렐라 | 서버 기존 로직 경유 | **서버 측 신데렐라 루프 신규 구현** | 실제 대기/재개는 확장 `queue_session.ts`가 수행 |
| Phase 1 사이트 | 3개 | **6종 스크래퍼 + 녹턴 R18 쿠키** 범위 확정 | `scrapers/index.ts`, `normalize_overview_url` |
| Phase 1 호출 구조 | 내부 함수 직접 호출 | **공통 번역 서비스 레이어**로 부수효과 일원화 | 리모컨 상태·현황판·`ApiCallLog`·`toc_sort_order` 누락 위험 |
| Phase 3 범위 | 검수 템플릿 4종 전체 후속 | **4종의 `[🔗 원본 ↗]` href만 V2 뷰어로 재바인딩**을 패리티 필수 항목에 추가 | 확장 폐기 시 4개 검수 화면 점프 먹통 |
| V2 원문 뷰어 | DB 원문 렌더링 | **원문 스냅샷 테이블(`source_paragraphs`) 신설**로 제외 단락까지 순서대로 렌더링 | `excluded_sentences`에 `pid`/순서 컬럼 없음 |

---

## 1. 비전 및 핵심 설계 원칙

1. **철저한 1인 사용자 중심 (No Over-engineering)**:
   - 외부 배포나 다중 사용자를 위한 거창한 백엔드 재작성(Go/Rust 전면 전환 등)은 배제합니다.
   - Python의 빠른 AI 프롬프트 튜닝 및 비즈니스 로직 유연성을 유지하되, **나의 귀찮음(Toil)을 제로화하는 데 모든 자원을 집중**합니다.
2. **빅뱅(Big Bang) 재작성 절대 금지**:
   - 기존 코드를 다 지우고 0부터 다시 짜면 일상이 마비되고 수많은 예외 처리(서머타임 쿼터 중단, 괄호 복원 룰 등)가 유실됩니다.
   - **V1은 평소대로 가동하며, 옆에 V2를 세워 기능 단위로 흡수하고 레거시를 하나씩 폐기**합니다.
3. **신규 인프라보다 기존 자산 재사용 우선**:
   - 이미 존재하는 `toc_importer.py`(HTTP 수집), `novel_queue.py`(`QueueRunner`), `sync.py` 증분 파이프라인(`/pull`·`/push`), `database.py` 보안 가드를 최대한 재사용합니다.
4. **V1 안전장치 승계 의무**:
   - 어떤 Phase도 기존 안전장치를 약화시켜서는 안 됩니다(§7 체크리스트).
5. **착수 전 실코드 대조 의무** *(개정 2판 추가)*:
   - 각 Phase 착수 전, 계획이 전제한 "현재 상태"를 실제 코드와 대조하여 사실 오인을 제거합니다(§5-B 사례).

---

## 2. 청산할 레거시 vs 도입할 V2 솔루션

| 영역 | 현재 V1의 실제 상태 및 피로도 | V2 솔루션 | 체감 혜택 |
| :--- | :--- | :--- | :--- |
| **0. 데이터 안전** | 1시간 주기 전체 백업(`create_unified_backup`, 매회 `integrity_check`) → 최대 1시간 유실 가능 | **Litestream 연속 WAL 복제 + `restore -timestamp`** (드라이버 무변경), 실패 시 트리거 변경 저널 | "N분 전 상태"를 **스테이징 파일**로 복원 |
| **1. 번역 파이프라인** | 크롬 창 상시 필요, 절전/백그라운드 스로틀링 취약, 신데렐라 대기도 확장이 담당 | **서버 내장 Headless 워커** + 서버 측 신데렐라 루프 | 폰에서 URL만 넣으면 PC 화면 없이 파싱-번역-적재 |
| **2. 모바일 동기화** | 증분 `/pull`(키셋 커서)·`/push`는 **이미 가동 중**. 단, 수동 트리거, `timestamp` 미갱신 변경 누락, 인덱스 부재, 페이로드 중복, 삭제 미전파 결함 | **기존 파이프라인 결함 수리 + 인증 WS 자동 트리거** | 동기화 버튼 없이 새 회차·수정분·삭제분 자동 반영 |
| **3. 프론트엔드 UI** | 바닐라 JS 8개 파일(약 6,700줄) 수동 DOM 조작 | **Svelte 듀얼 뷰어/관리자** (`/v2`, Vite 정적 빌드) | 상태-DOM 불일치 제거, 가상 스크롤 |

---

## 3. 전체 로드맵

```
[Phase 0] Litestream 타임머신 ────▶ 1시간 백업 공백 해소 (드라이버 무변경, 허브 Graceful Stop)
    │
[Phase 1] Headless 번역 워커 ─────▶ 확장의 "번역 실행" + 신데렐라 대기 이관 (확장 독서 기능은 유지)
    │
[Phase 2] 증분 싱크 결함 수리 ────▶ updated_at 커서·삭제 전파·인증 WS 자동 트리거 (/push 영구 유지)
    │
[Phase 3] Svelte 듀얼 뷰어/관리자 ─▶ admin-*.js 폐기, 검수 4종 원본 링크 재바인딩
    │
[Phase 4] 최종 정리 ──────────────▶ extension/ 완전 폐기 (V2 완성)
```

| Phase | 예상 공수 | 효과 | 선행 조건 |
| :--- | :--- | :--- | :--- |
| 0 | 1~2일 | 안전 ▲▲▲ | 없음 |
| 1 | 8~12일 | Toil ▲▲▲ | Phase 0 (워커 버그 시 즉시 복원 가능해야 함) |
| 2 | 4~6일 | Toil ▲▲ / 데이터 정합성 ▲▲ | Phase 0 (스키마 마이그레이션 전 복원 지점 확보) |
| 3 | 10~15일 | 유지보수성 ▲▲ | Phase 1 원문 스냅샷 테이블, 기능 패리티 체크리스트 확정 |
| 4 | 1~2일 | 정리 | Phase 3 컷오버 후 2주 무사고 |

> 공수는 추정치이며 각 Phase PoC 완료 시 재산정합니다.

---

### Phase 0. [데이터 안전] Litestream 타임머신

* **실행 내용**:
  - `server/database.py` 드라이버(표준 `sqlite3`)는 **변경하지 않음** → `create_function`(REGEXP, TO_QUOTA_*), `set_authorizer`(DROP 차단), `query_only` 가드 100% 보존.
  - Litestream을 `C:\ServerHub` 허브에서 서버와 함께 기동/종료 관리, 복제 대상은 로컬 별도 디스크(또는 외장/NAS) 디렉터리.
  - **허브 Graceful Stop 추가**: 현재 `server_hub.pyw`의 `ServiceProcess.stop`은 `taskkill /F /T`로 즉시 강제 종료함. Litestream 서비스는 **정상 종료 신호(CTRL_BREAK_EVENT 등) → 최대 10초 대기 → 미종료 시에만 `taskkill /F`** 순서로 처리하여 마지막 WAL 세그먼트 플러시 중 복제본 인덱스 손상을 방지.
  - `scripts/restore_to_staging.ps1`: `litestream restore -timestamp <ISO8601> -o server/staging/restore_<ts>.db` 래퍼. **복원은 항상 신규 파일로만** 생성(Litestream은 대상 파일이 존재하면 복원 거부 → 운영 DB 덮어쓰기 원천 불가).
  - 기존 1시간 주기 `create_unified_backup`은 **병행 유지**(이중 안전망).
* **주의사항**:
  - Litestream의 Windows 빌드는 **공식 미지원(편의 제공)**.
  - `database.py`는 `poolclass=NullPool`(요청마다 연결 생성/해제) + `PRAGMA mmap_size=268435456`(256MB)을 사용 → Litestream의 WAL 읽기·체크포인트와 **Windows 파일 공유 위반(WinError 32) 또는 `SQLITE_BUSY`** 경합 가능성을 부하 조건에서 검증해야 함.
  - Litestream이 체크포인트를 관리하므로 운영 DB에 수동 `wal_checkpoint(TRUNCATE)`/in-place `VACUUM` 금지(필요 시 `VACUUM INTO`). 현재 `sync.py`의 `VACUUM`은 팩 사본(`dst_conn`) 대상이라 무관.
* **실패 시 대안 (개정 2판)**:
  - ~~5분 주기 `sqlite3.backup()` 전체 스냅샷~~ → **폐기**. DB 실측 **1,182MB**(70만 행 + FTS5)이며 `create_unified_backup`은 매회 전체 복사 + `PRAGMA integrity_check` 풀스캔을 수행 → 5분 주기 시 5분마다 1GB+ 쓰기 + 전체 B-Tree 스캔, 하루치(288개) 보관만으로 **약 340GB** 소모.
  - **채택 대안**: `translations`(및 `book_activity`)의 `UPDATE`/`DELETE` 트리거로 변경 전 행을 **Append-only 변경 저널 테이블**(`change_journal`: table, row_id, op, old_row_json, changed_at)에 기록 + 기존 1시간 스마트 백업 유지 → "최근 1시간 백업 + 저널 역적용"으로 I/O 부하 없이 시점 복원. 저널은 백업 성공 시점 이전분을 주기적으로 정리.
* **검증 및 컷오버 (KPI)**:
  - `test_isolated.db` 복제본에서 고의 오염 → 오염 1분 전 시점으로 스테이징 복원 → 행 수/체크섬 일치.
  - 복원 소요 ≤ 1분, 데이터 손실 구간(RPO) ≤ 10초.
  - 운영 DB 반영은 GEMINI.md 규칙대로 **스테이징 결과 보고 → 사용자 승인 후** 수행.

---

### Phase 1. [무인 번역 흡수] 확장의 "번역 실행" 역할 이관

* **실행 내용**:
  - `server/services/headless_worker.py` 신설: **httpx + BeautifulSoup/lxml** 기반 본문 수집. `toc_importer.py`의 목차 수집 로직 재사용.
  - Playwright는 JS 렌더링이 필수인 사이트에 한해 **폴백 어댑터**로만 도입. "Stealth(봇 탐지 우회)"는 사용하지 않고, 정중한 요청 간격·User-Agent 명시로 차단 위험 최소화.
  - `extension/src/core/chunker.ts`(DP 균형 청킹, TTFB 0.92x, `selectSafePiggybackItems` 캡) → `server/services/chunker.py` 이식.
  - `extension/src/scrapers/*`, `filters.ts`, `separators.ts`(구분선 차단) 로직 이식.
  - `QueueRunner`에 실행 모드 플래그 추가: `executor = "extension" | "headless"` (기본값 `extension`, 회차 단위 전환 가능).
* **대상 플랫폼 범위 (개정 2판 확정 필요)**:

  | 티어 | 플랫폼 | 근거 / 특이사항 |
  | :--- | :--- | :--- |
  | 1 (필수) | 카쿠요무 | `KakuyomuScraper`, Apollo State |
  | 1 (필수) | 소설가가 되자 | `SyosetuScraper`, 100화 단위 목차 페이징 |
  | 1 (필수) | 녹턴 (`noc.syosetu.com`, `novel18.syosetu.com`) | 큐 러너 `normalize_overview_url`·`import_toc` 이미 지원, **`over18=yes` 쿠키 필수** |
  | 1 (필수) | NovelUp+ | `NovelUpScraper`, 큐 러너 공식 바인딩 |
  | 2 (선택) | 하멜른 | `HamelnScraper` |
  | 2 (선택) | 알파폴리스 | `AlphapolisScraper`, **`<br>` 기반 문단 분할 전처리** 이식 필요 |
  | — | Generic | `GenericScraper` 폴백. 이식 여부 결정 필요(미이식 시 Phase 4 확장 폐기 범위에 영향) |

* **서버 측 신데렐라 루프 신규 구현 (개정 2판)**:
  - 현재 `novel_queue.py`는 `cinderella` 설정값과 3회 실패 시 건너뛰기만 담당하며, **정각 대기 및 재개는 확장 `queue_session.ts`**(`CINDERELLA_COOLDOWN_MS`, sessionStorage 플래그, 페이지 리로드)가 수행함.
  - Headless 워커에 `quota.get_next_quota_reset_dt()`까지 `asyncio.sleep` 후 자동 재개하는 **서버 측 신데렐라 루프**를 신규 구현(서버 재시작 시 대기 상태 복원 포함).
* **공통 번역 서비스 레이어 (개정 2판)**:
  - 워커가 HTTP `/translate`를 우회해 내부 함수를 직접 호출하면 다음 부수효과가 누락될 수 있음:
    - 모바일 리모컨 상태 갱신 (`remote.py`의 hub 상태 업데이트)
    - 알림 현황판 (`notifications.update_translation_status`)
    - 통계용 `ApiCallLog` 적재 (`quota.py`) → 관리자 통계 5탭 의존
    - `toc_sort_order` 상속 로직
    - `_QuotaStopState` 정각 중단, `rpm_manager` 적응형 지연
  - → `/translate` 라우터와 워커가 **동일한 서비스 함수**(`services/translation_service.py`)를 호출하도록 먼저 리팩터링한 뒤 워커를 연결.
* **원문 스냅샷 저장 (개정 2판, Phase 3 선행 조건)**:
  - 워커가 회차 수집 시 **전체 원문 단락 목록**을 `source_paragraphs`(url, pid, order, original, excluded_reason) 테이블에 저장 → Phase 3 V2 원문 뷰어가 번역 제외 단락까지 원래 순서대로 렌더링 가능.
* **검증 및 컷오버 (KPI)**:
  - **청킹 패리티 테스트**: `extension/tests/core.test.ts`의 입력 세트를 JSON 픽스처로 추출 → Python 결과와 청크 경계 100% 일치.
  - **파서 패리티 테스트**: 티어 1 플랫폼별 저장 HTML 픽스처 10건에서 확장 파싱 결과와 단락 수·텍스트 일치.
  - **부수효과 패리티**: 워커 1화 번역 시 리모컨 상태·현황판·`ApiCallLog` 건수·`toc_sort_order`가 확장 경유와 동일.
  - **신데렐라 검증**: 쿼터 리셋 시각을 모킹하여 정각 중단 → 리셋 후 자동 재개 확인.
  - 스테이징 DB 대상 10화 연속 완역 → 운영 DB에서 `headless` 모드 30화 무사고 → 기본값 전환.
  - **이 단계에서 `extension/`은 폐기하지 않음.** 번역 실행 코드 경로만 비활성(플래그) 처리.

---

### Phase 2. [동기화 보강] 기존 증분 파이프라인 결함 수리 + 자동 트리거

> **전제 정정**: 증분 동기화는 이미 존재합니다. 서버 `sync.py`의 `pull_changes_from_pc`(`GET /api/sync/pull?since=&last_id=&limit=10000`, 키셋 커서)와 모바일 `sync_service.dart`의 `performIncrementalSync`가 가동 중이며, 모바일의 읽던 위치(`book_activity`), 독서 잔디(`reading_logs`), 고정핀(`pinned_books`), 오프라인 수정 큐는 `push_changes_to_pc`(`POST /api/sync/push`)로 올라옵니다. **Phase 2의 목표는 신설이 아니라 결함 수리와 자동화입니다.**

* **결함 1 — 커서 사각지대 (변경분 영구 누락)**:
  - `rule_classifier.batch_restore_brackets_in_db`(30분 주기, `UPDATE translations SET translated = ? WHERE id = ?`), `find_replace_all`, `update_title_for_url`이 `translations.timestamp`를 갱신하지 않아 증분 커서가 이 변경분을 놓침.
  - **해결**: `timestamp`를 갱신하지 **않습니다** — `timestamp`는 통계(`admin.py`의 `TO_QUOTA_DATE(timestamp)`, `TO_KST_HOUR(timestamp)`)와 회차 제목 선택(`ORDER BY timestamp DESC`)의 기준이라 갱신 시 일별 추이·24시간 분포가 왜곡됨.
  - 대신 **신규 `translations.updated_at` 컬럼 + `AFTER UPDATE` 트리거**로 자동 갱신 → 원시 SQL을 포함한 모든 쓰기 경로를 코드 수정 없이 포착(향후 신규 쓰기 경로도 자동 커버).
* **결함 2 — 인덱스 부재 & 페이로드 중복**:
  - `Translation` 모델에 커서용 복합 인덱스 없음 → 70만 행 커서 조회 시 풀스캔. **`(updated_at, id)` 복합 인덱스** 추가.
  - `pull_changes_from_pc`가 `updated_chapters`(회차 전체 zlib BLOB)와 `translations` 원시 배열을 **중복 전송** → 모바일 소비 경로 확인 후 v2 응답에서 `translations` 원시 배열 제거.
* **결함 3 — 삭제(Tombstone) 미전파 → 안전장치 데드락**:
  - PC에서 오번역 회차를 삭제해도 모바일엔 남음 → 서버 문단 수 < 모바일 문단 수 → 모바일 안전장치(`sync_service.dart`)가 동기화를 **영구 차단**.
  - **해결**: `TranslationTrash.deleted_at`(인덱스 존재) 기반 삭제 목록을 `/pull` v2 응답에 포함하여 모바일에서 반영. 안전장치 판정은 "삭제 반영 후 문단 수" 기준으로 보정.
  - `BookActivity`는 `last_read_timestamp`만 있어 숨김/완독/북마크/메모 변경이 커서에 잡히지 않음 → **`updated_at` 컬럼 추가**(트리거 자동 갱신).
* **결함 4 — 실시간 알림 채널 부재**:
  - `/api/remote/ws`(`extension_ws`)는 루프백(127.0.0.1) + `chrome-extension://` Origin 외에는 **4403으로 즉시 종료** → 모바일 재사용 불가.
  - **해결**: 모바일 LAN 전용 인증 소켓 **`WS /api/sync/ws`**(`require_token` 적용) 신설. 신규 적재·수정·삭제 시 `{"type":"sync_hint","cursor":N}` 푸시 → 모바일이 증분 `/pull` 자동 실행. 소켓 단절 시 포그라운드 진입·주기 폴링으로 보정.
* **하위 호환**:
  - 구버전 모바일 앱은 `since`=`timestamp` 의미로 호출하므로, 기존 `/pull` 동작은 유지하고 **`/pull?v=2`(updated_at 커서 + tombstone)** 로 분기. 신규 앱 OTA 배포 후 구버전 경로는 Phase 4에서 정리.
* **`/push`는 영구 유지**: 모바일 → PC 역방향(읽던 위치, 독서 잔디, 고정핀, 오프라인 수정)의 유일한 경로.
* **스키마 마이그레이션 절차**: `ALTER TABLE ADD COLUMN updated_at`, 백필(`updated_at = timestamp`), 인덱스·트리거 생성은 70만 행 대상 대량 변경이므로 **스테이징 복제본에서 먼저 실행 → 소요 시간·결과 보고 → 사용자 승인 후 운영 반영**(Phase 0 복원 지점 확보 상태에서).
* **검증 및 컷오버 (KPI)**:
  - 괄호 복원/찾아바꾸기/제목 수정/회차 삭제 각각이 다음 `/pull?v=2`에 100% 포함.
  - 70만 행 DB에서 커서 조회 ≤ 50ms.
  - PC 1개 회차 번역 완료 → 폰 반영 ≤ 5초(같은 Wi-Fi).
  - 증분 1회 전송량 ≤ 신규 데이터 × 1.2.
  - PC 회차 삭제 후 모바일 동기화 차단 미발생.
  - 2주 실사용 무사고 후 `/full-pack`은 **초기 설치/재구축 비상용**으로만 잔존.

---

### Phase 3. [뷰어/관리자 흡수] Svelte 듀얼 뷰어 & 관리자

* **실행 내용**:
  - `/v2` 라우트에 Svelte(Vite 정적 빌드) 배포, 기존 `admin.html` 병행 유지.
  - **듀얼 패널 뷰어**: 좌측 원문은 외부 사이트 iframe이 아닌 **DB 원문 렌더링**(X-Frame-Options 차단 회피), 우측 번역/실시간 진행 HUD.
    - 원문 소스: Phase 1의 `source_paragraphs`(순서·제외 사유 포함). 스냅샷이 없는 과거 회차는 `translations` + `excluded_sentences` + `translation_trash` 병합으로 폴백하되, `excluded_sentences`에는 `pid`/순서 컬럼이 없으므로 제외 단락은 **회차 말미 별도 섹션**에 표시.
  - 확장의 독서 보조 기능 흡수: 키보드 이동(`]`/`[`/`N`), 미번역 퀵점프, 단락 해시 점프(`#pid`), 검수 패널, 구분선 복원.
  - `@tanstack/svelte-virtual` 가상 스크롤.
  - **범위 명시**: `admin-*.js` 8개(`admin-analytics`, `admin-dock`, `admin-drawer`, `admin-find-replace`, `admin-main`, `admin-restore`, `admin-state`, `admin-tree`). `viewer.js`, `library.js`, 검수 템플릿 4종(`ai_review`, `ai_reretranslate`, `db_editor`, `special_batch`)의 **화면 재작성**은 후속 범위.
* **기능 패리티 체크리스트 (컷오버 필수)**:
  - [ ] 트리 검색(Enter 검색, 일치 표시등, 다음/이전 소설 순환, 폴더 비자동 펼침)
  - [ ] 단락 편집/저장, 찾아바꾸기(DISTINCT 일괄 치환)
  - [ ] 분석 5개 탭 + 트렌드 큰창(집계 주기, 4종 차트, 줌, PNG/CSV)
  - [ ] 복원 센터(휴지통/알림), 드로어, 독
  - [ ] admin 단락 행 `[🔗 원본 ↗]` → V2 뷰어 내부 점프로 대체
  - [ ] **검수 템플릿 4종(`ai_review`, `ai_reretranslate`, `db_editor`, `special_batch`)의 `[🔗 원본 ↗]` href를 `${url}#${pid}` → `/v2/viewer?url=...&pid=...`로 재바인딩** (각 파일 수 줄 수정, 확장 `jumpToParagraph` 의존 제거)
  - [ ] 구분선 제외 단락 표시 및 복원
* **검증 및 컷오버 (KPI)**:
  - 단락 50,000개 로드 상태 스크롤 ≥ 50fps, 초기 로드 ≤ 1.5초.
  - 체크리스트 100% 통과 후 `/admin` → V2 리다이렉트, 2주 병행 후 `admin-*.js` 폐기.

---

### Phase 4. [최종 정리] V2 완성

* `extension/` 완전 폐기. **전제 조건**:
  - Phase 1 번역 실행 이관 완료 (티어 1 플랫폼 + Generic 처리 방침 확정)
  - Phase 3 독서 기능 흡수 + 검수 4종 원본 링크 재바인딩 완료
* `/pull` 구버전(v1) 경로 정리(신규 앱 OTA 보급 확인 후). **`/push`는 유지.**
* `/full-pack`은 비상 재구축용 유지 여부 최종 결정.
* 레퍼런스 문서(`docs/codebase-functional-reference-*.md`) 아키텍처 다이어그램 전면 갱신.

---

## 4. 운영 및 데이터베이스 절대 안전 규칙

1. **운영 DB 무결성 최우선**:
   - V2 워커 및 싱크 테스트는 반드시 스테이징 DB(`test_isolated.db` 또는 복제본)에서 1차 검증 후 운영 DB에 연결.
   - 복원/마이그레이션(Phase 2 스키마 변경 포함)은 스테이징 파일에 먼저 반영 → 사용자 보고 → 명시적 승인 후 반영.
2. **무중단 원칙**:
   - 각 Phase가 KPI로 가동을 입증하기 전까지는 이전 V1 경로를 절대 선제 삭제하지 않음.
3. **기능 플래그 & 롤백**:
   - 모든 전환은 플래그(`executor`, `/admin` 리다이렉트, `/pull?v=2`)로 수행하며, 플래그 원복만으로 V1 복귀 가능해야 함.
   - 코드 삭제는 컷오버 후 **최소 2주 무사고** 경과 시에만 진행.

---

## 5. 검토 기록 — 식별된 문제점 (기록 보존)

### 5-A. 1차 검토: 원안 기술 검토 (2026-11-02)

> **원안 평점: 6/10** (방향성 우수, 실행 전제 결함).

#### 원안의 강점
- 문제 정의와 우선순위가 정확함. 크롬 창 상시 대기라는 최대 Toil을 Phase 1로 둔 판단이 올바름.
- Go/Rust 전면 재작성 배제는 이전 `V2_ARCHITECTURE_PROPOSAL.md`(Rust/DuckDB)보다 ROI 측면에서 현실적.
- 안전 규칙(4장)이 프로젝트 DB 규칙과 정합.

#### 🚨 치명적 문제

##### 5-A-1. Phase 1: 확장 폐기 범위 오류 → **§3 Phase 1·4에서 해결**
- `extension/`은 번역 파이프라인만이 아니라 **원문 페이지 독서 증강 레이어**이기도 함.
  - 사이드바, 키보드 내비(`]`/`L`/`N`), 목차 배지·미번역 퀵점프
  - `jumpToParagraph`: admin 및 검수 4종의 `[🔗 원본 ↗]` 링크가 이 기능에 의존
  - 검수 패널, 구분선 복원 패널, HUD
- 이 기능들은 Phase 2(원안) Svelte 뷰어가 나와야 대체 가능한데, 원안은 Phase 1에서 확장을 먼저 폐기 → **단계 간 의존성 모순**.

##### 5-A-2. Phase 1: Playwright Stealth는 과잉 → **§3 Phase 1에서 해결**
- 카쿠요무/소설가가 되자는 SSR이며, `toc_importer.py`도 브라우저 없이 HTTP 요청으로 수집 중.
- **httpx + 파서 + rate limit**으로 충분. Chromium 의존성·메모리 비용 불필요, "Stealth(봇 탐지 우회)"는 차단·약관 리스크만 증가.

##### 5-A-3. Phase 1: 청킹 로직 이식 리스크 누락 → **§3 Phase 1 패리티 테스트로 해결**
- `chunker.ts`의 DP 균형 청킹, TTFB 보정, 피기백 캡 등을 Python으로 옮길 때 **동일 입력 → 동일 출력 패리티 테스트** 계획이 없었음.
- 쿼터 정각 중단(`_QuotaStopState`), 적응형 지연, 신데렐라 모드와 워커의 통합 설계가 공백이었음.

##### 5-A-4. Phase 3(원안): libSQL 전제 오류 → **§3 Phase 0(Litestream)으로 대체**

| 원안 주장 | 실제 |
| :--- | :--- |
| `libsql_experimental`로 교체 | 해당 패키지는 **deprecated**. 현행은 `libsql` + `sqlalchemy-libsql` |
| 로컬 WAL 프레임 기반 PITR | libSQL PITR은 **Turso 클라우드 기능**. 로컬 SQLite WAL은 체크포인트 시 프레임이 소멸되어 과거 시점이 남지 않음 |
| 동시 쓰기 락 해소 | libSQL도 단일 writer. 현재 WAL + `busy_timeout`과 본질적으로 동일 |
| 기존 DB 100% 호환 | `database.py`의 `create_function`(REGEXP, TO_QUOTA_*)과 **`set_authorizer`(DROP 차단 보안 가드)**를 libSQL Python 바인딩이 지원하는지 미검증. 미지원 시 **기존 DB 보호 장치 상실** |

- 대안: 드라이버를 유지하고 **Litestream**(WAL 연속 복제 + 시점 복원) 도입 → 원래 목표인 "N분 전 롤백"을 코드 변경 없이 달성.

##### 5-A-5. Phase 4(원안): 동기화 구현 수단·충돌 정책 부재 → **§3 Phase 2에서 해결**
- 기술 선택(PowerSync / cr-sqlite / 자체 변경 로그 등) 미정.
- 폰에서 발생하는 쓰기(읽던 위치, 북마크)의 충돌 해결 정책 없음.
- 기존 안전장치("서버 문단 수 < 모바일이면 동기화 차단", `rescue-from-mobile`) 승계 언급 없음.
- ※ 2차 검토에서 "증분 `/pull`·`/push`가 이미 존재"함이 확인되어 해결 방향이 "신설"에서 "결함 수리"로 재정의됨(§5-B-2).

#### ⚠️ 보완 필요 사항

| 문제 | 개정 반영 |
| :--- | :--- |
| Svelte 범위 모호: 실제 admin JS는 **8개**(`admin-drawer.js` 포함, 약 6,700줄)인데 원안은 7개로 표기. `viewer.js`/`library.js`/검수 템플릿 포함 여부 불명. "100% 대체" 판정 기준 없음 | §3 Phase 3 범위 명시 + 기능 패리티 체크리스트 |
| "좌측 원문 페이지 렌더링"은 외부 사이트 iframe 시 `X-Frame-Options`로 차단될 가능성 높음 | §3 Phase 3: DB 원문 렌더링 |
| 성공 기준이 측정 불가("렉 0", "0초", "위험 0%", "100만 행") | 각 Phase KPI 수치화 |
| 롤백 절차, 기능 플래그, 공수, 단계 간 의존성, V1 안전장치 승계 목록 누락 | §3 공수표, §4-3, §7 |

---

### 5-B. 2차 검토: 서버·모바일·확장 실코드 대조 (2026-11-02)

> 개정 1판을 실제 코드와 대조한 결과 **5가지 중대한 사실 오인(Fact Mismatch)과 설계 사각지대**가 확인되었습니다. 괄호 안은 코드 확인 위치입니다.

#### 5-B-1. [Phase 0] Windows Litestream & "5분 주기 백업" 대안의 함정 → **§3 Phase 0에서 해결**
- **NullPool 및 mmap과의 파일 잠금 경합**: `database.py`는 `poolclass=NullPool`과 `PRAGMA mmap_size=268435456`(256MB)을 사용. 유휴 72시간 테스트만으로는 부족하며, **연속 번역 쓰기 + 1시간 온라인 백업(`perform_sqlite_backup`) + `/full-pack` 생성이 동시에 겹칠 때** WinError 32나 `SQLITE_BUSY`가 발생하지 않는지 부하 조건을 PoC에 명시해야 함.
- **ServerHub의 강제 종료 방식**: `server_hub.pyw`의 `ServiceProcess.stop`은 `taskkill /F /T`로 즉시 강제 종료. Litestream을 동일 방식으로 종료하면 마지막 WAL 세그먼트 플러시 중 로컬 복제본 인덱스가 깨질 수 있음 → **Graceful Stop 대기 후 강제 종료** 로직 필요.
- **실패 시 대안의 I/O·용량 폭발**: `create_unified_backup`은 매번 전체 파일 복사와 `PRAGMA integrity_check` 풀스캔을 수행. 5분 주기로 줄이면 5분마다 대용량 디스크 쓰기 + 전체 B-Tree 스캔.
  - ※ 검토 의견서는 DB를 약 340MB(하루 약 98GB)로 산정했으나, **실측 `translations.db`는 1,182MB**로 하루 288개 보관 시 **약 340GB** — 문제는 더 심각함.
- **권장 보완**: 트리거 기반 경량 변경 저널(Append-only Delta) + 기존 1시간 스마트 백업 유지.

#### 5-B-2. [Phase 2·4] 최대 사실 오인: 증분 `/pull`·`/push`는 이미 구현되어 있음 → **§3 Phase 2 전면 재정의**
- **증분 파이프라인은 이미 가동 중**: `sync.py`의 `pull_changes_from_pc`에 키셋 커서(`?since=&last_id=&limit=10000`) 증분 응답이 있고, 모바일 `sync_service.dart`의 `performIncrementalSync`도 구현되어 있음.
- **`/push`는 폐기 불가**: 모바일의 읽던 위치(`book_activity`), 독서 잔디(`reading_logs`), 고정핀(`pinned_books`), 오프라인 수정 큐가 모두 `push_changes_to_pc`(`/api/sync/push`)로 올라옴. Phase 4에서 `/push`를 제거하면 모바일 → PC 역방향 동기화가 깨짐.
- **Phase 2가 실제로 고쳐야 할 결함 4가지**:
  1. **모바일 WS 접속 차단(4403)**: `extension_ws`는 루프백 + `chrome-extension://` Origin 외에는 4403으로 즉시 종료(`remote.py` 273~274행). 모바일 LAN용 인증 소켓(`WS /api/sync/ws`, `require_token`) 별도 필요.
  2. **timestamp 미갱신 사각지대**: 30분 주기 괄호 복원(`batch_restore_brackets_in_db`), 일괄 찾아바꾸기(`find_replace_all`), 회차 제목 수정(`update_title_for_url`)이 `translations.timestamp`를 갱신하지 않아 증분 커서가 변경분을 영구 누락.
     - ※ 보정 의견: 해결책으로 `timestamp`를 갱신하면 통계(`admin.py`의 `TO_QUOTA_DATE(timestamp)`·`TO_KST_HOUR(timestamp)`)가 왜곡되므로, **별도 `updated_at` 컬럼 + 트리거**로 해결해야 함.
  3. **인덱스 부재 & 페이로드 중복**: `Translation`에 커서용 복합 인덱스가 없어 풀스캔 발생. `pull_changes_from_pc`가 `updated_chapters`(회차 전체 BLOB)와 `translations` 배열을 중복 전송하여, `translations` 원시 목록을 제거하지 않으면 KPI(신규 데이터 × 1.2 이하) 달성 불가.
  4. **삭제(Tombstone) 미전파로 인한 안전장치 데드락**: PC에서 회차를 삭제해도 모바일엔 남아, 서버 문단 수 < 모바일 문단 수가 되어 모바일 안전장치가 동기화를 영구 차단. `TranslationTrash.deleted_at` 기반 삭제 목록 전파와 `BookActivity.updated_at` 추가 필수.

#### 5-B-3. [Phase 1] Headless 워커의 숨은 의존성 3가지 → **§3 Phase 1에서 해결**
- **신데렐라 모드는 서버가 아니라 확장에 구현됨**: `novel_queue.py`는 `cinderella` 설정값만 보유하고, 실제 정각 대기 및 재시작은 `queue_session.ts`가 수행. 워커 내부에 `get_next_quota_reset_dt`까지 `asyncio.sleep` 후 자동 재개하는 서버 측 루프 신규 구현 필요.
- **지원 플랫폼 누락**: 큐 러너(`normalize_overview_url`)와 `import_toc`는 녹턴(`noc.syosetu.com`, `novel18.syosetu.com` — `over18=yes` 쿠키 필수)을 지원하며, 확장 스크래퍼(`scrapers/index.ts`)에는 하멜른(`HamelnScraper`)·알파폴리스(`AlphapolisScraper`, `<br>` 문단 분할 전처리 포함)까지 총 6종(+Generic)이 있음. 이식 및 PoC 대상 범위 확정 필요.
- **내부 함수 직접 호출 시 상태 브로드캐스트 누락**: HTTP `/translate`를 우회하면 모바일 리모컨 상태 갱신, 알림 현황판(`update_translation_status`), 통계용 `ApiCallLog` 적재, `toc_sort_order` 상속이 빠질 수 있음 → 공통 서비스 레이어로 묶어야 리모컨과 관리자 통계 5탭이 유지됨.

#### 5-B-4. [Phase 3 ↔ Phase 4] 검수 템플릿 4종 분리로 인한 확장 폐기 모순 → **§3 Phase 3 체크리스트에서 해결**
- **모순점**: 개정 1판 Phase 3에서 검수 템플릿 4종(`ai_review`, `ai_reretranslate`, `db_editor`, `special_batch`)을 후속 범위로 제외했는데, Phase 4에서는 Phase 3 직후 `extension/`을 완전 폐기.
- 4개 템플릿의 `[🔗 원본 ↗]` 버튼은 외부 소설 사이트 `${url}#${pid}`로 링크되어 확장의 `jumpToParagraph`에 의존 → 확장 삭제 시 4개 검수 화면의 문단 점프가 전부 먹통.
- **해결책**: 4개 템플릿 전체 재작성 없이, Phase 3 컷오버 시 `[🔗 원본 ↗]` href만 `/v2/viewer?url=...&pid=...`로 재바인딩(각 파일 수 줄)하는 항목을 패리티 체크리스트에 추가.

#### 5-B-5. [Phase 3] 번역 제외 단락의 원문 렌더링 사각지대 → **§3 Phase 1(원문 스냅샷)·Phase 3에서 해결**
- 구분선 차단 등으로 번역 제외된 단락은 `translations` 테이블에 원문이 없으므로, V2 좌측 원문 뷰어에서 `ExcludedSentence`/`TranslationTrash`까지 합쳐 렌더링할지 명시해야 구분선 복원 기능이 작동함.
  - ※ 보정 의견: `excluded_sentences` 테이블은 `(url, original)`만 보유하고 **`pid`/순서 컬럼이 없어** 병합해도 원래 위치에 배치할 수 없음 → Phase 1 워커가 **원문 스냅샷(`source_paragraphs`)** 을 저장하도록 하고, 과거 회차는 제외 단락을 회차 말미 별도 섹션으로 폴백.

---

## 6. Phase별 착수 전 PoC 항목

| Phase | PoC 항목 | 통과 기준 | 실패 시 대안 |
| :--- | :--- | :--- | :--- |
| 0 | Windows Litestream 72시간 **동시 부하** 복제: 연속 번역 쓰기 + 1시간 `perform_sqlite_backup` + `/full-pack` 생성 중첩 | WinError 32 / `SQLITE_BUSY` 0건, 복원 체크섬 일치 | 트리거 기반 Append-only 변경 저널 + 1시간 백업 |
| 0 | 허브 Graceful Stop 후 재기동 50회 반복 | 복제본 인덱스 손상 0건, 재기동 후 정상 이어쓰기 | Litestream 별도 서비스(허브 비관리)로 분리 |
| 1 | 티어 1 플랫폼 httpx 본문 수집 (녹턴 `over18` 쿠키 포함) | 4개 플랫폼 각 10화 파싱 성공, 차단 0건 | 해당 사이트만 Playwright 폴백 |
| 1 | `chunker.ts` → `chunker.py` 패리티 | 픽스처 100% 일치 | Node 서브프로세스로 TS 청커 직접 호출 |
| 1 | 공통 번역 서비스 레이어 부수효과 패리티 | 리모컨 상태·현황판·`ApiCallLog`·`toc_sort_order` 동일 | — (필수 통과) |
| 1 | 서버 측 신데렐라 루프 | 모킹 리셋 시각 기준 중단 → 자동 재개, 서버 재시작 후 대기 복원 | — (필수 통과) |
| 2 | 스테이징 복제본 스키마 마이그레이션 (`updated_at` 추가·백필·인덱스·트리거) | 소요 시간 측정, 커서 조회 ≤ 50ms, 통계 수치 불변 | 트리거 대신 쓰기 경로별 명시 갱신 |
| 2 | 모바일 인증 WS `sync_hint` → 자동 `/pull?v=2` | 반영 ≤ 5초, 회차 삭제 후 동기화 차단 미발생 | 포그라운드 진입 + 60초 폴링 |
| 3 | Svelte 가상 트리 프로토타입 | 50,000 단락 ≥ 50fps | 기존 바닐라 지연 로딩 유지 + 컴포넌트 부분 도입 |

---

## 7. V1 안전장치 승계 체크리스트

모든 Phase는 아래 항목이 유지됨을 확인한 뒤 컷오버합니다.

- [ ] SQLite C-Authorizer (`DROP TABLE` 차단, `query_only` 해제 시도 차단) — `server/database.py`
- [ ] SQLAlchemy `before_cursor_execute` 전건 `DELETE` 차단
- [ ] 비서버 스크립트 `query_only=ON` 기본값, `ALLOW_PROD_DB_WRITE="1"` 명시 가드
- [ ] `backup_utils.py` 1시간 주기 스마트 백업 및 음수 역전 시 중단 + `db_alert` 모바일 경보
- [ ] `_QuotaStopState` LA 자정 기준 정각 안전 중단, 신데렐라 모드(서버 측 이관 후에도 동일 동작)
- [ ] 모바일 "서버 문단 수 < 모바일" 동기화 차단(삭제 전파 반영 후 판정), `rescue-from-mobile`
- [ ] `/api/sync/push` 모바일 → PC 역방향 동기화 (읽던 위치, 독서 잔디, 고정핀, 오프라인 수정)
- [ ] `translations.timestamp` 의미 불변 (통계 기준 시각) — 변경 추적은 `updated_at`으로만
- [ ] `lanovel_security_middleware` (루프백 프리패스 + LAN 토큰 + CSRF), 신규 `WS /api/sync/ws`의 `require_token` 적용
