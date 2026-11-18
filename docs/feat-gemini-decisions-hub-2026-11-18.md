# Gemini Decisions API 전용 허브(`/decisions`) 및 효율순 남는 RPD 자동 실행 파이프라인 구축

- **작업 일자**: 2026-11-18
- **대상 모델/API**: Google Gemini Decisions API (`gemini-decision-1`, `POST https://generativelanguage.googleapis.com/v1beta/decisions`)

---

## 1. 핵심 설계 및 아키텍처

1. **별도 전용 페이지 및 라우터 개설 (`/decisions`)**
   - [decisions.py](file:///c:/LANOVEL/server/routers/decisions.py) & [decisions.html](file:///c:/LANOVEL/server/templates/decisions.html) 신설.
   - [server.py](file:///c:/LANOVEL/server/server.py) 라우터 등록 및 [admin.html](file:///c:/LANOVEL/server/templates/admin.html), [ai_review.html](file:///c:/LANOVEL/server/templates/ai_review.html) 상단에 `[⚖️ Decisions 허브]` 바로가기 추가.

2. **기존 번역 500 RPD 쿼터와의 완전 분리 및 사용량/로그 영속 추적**
   - [models.py](file:///c:/LANOVEL/server/models.py)에 `DecisionCallLog`(`decision_call_logs`) 및 `DecisionEvaluation`(`decision_evaluations`) 모델 추가, [database.py](file:///c:/LANOVEL/server/database.py) `PROTECTED_TABLES` 보호 등록.
   - [quota.py](file:///c:/LANOVEL/server/quota.py) `get_today_api_call_count()`에서 `gemini-decision%` 모델을 제외해 기존 번역 쿼터(`DEFAULT_QUOTA_LIMIT = 500`) 왜곡을 원천 차단하고, `get_decision_quota_summary()`(`10,000 RPD` / `200 RPM` / `50,000 TPM`) 및 `get_decision_usage_history()` 신설.
   - [decision_client.py](file:///c:/LANOVEL/server/services/decision_client.py)에 60초 슬라이딩 윈도우 기반 `DecisionRateLimiter`(안전 상한 `180 RPM` / `42,000 TPM`)와 `429`/`503`/안전필터 감지 및 호출별 토큰·지연시간·적중수 기록(`record_decision_call`) 구현.

3. **1~4번 적용 포인트 통합 및 동적 효율 순위(ROI) 정렬**
   - [decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py)에 7대 모듈(1~4번 전체 커버) 구현:
     - `ai_review_triage` (**2번 핵심**): `ai_review_queue` 미검수 대기열 30건 단위 자동 판정(`approve_ai`/`needs_human`/`reject_reretranslate`), 검수완료(`reviewed_service`) 회차 수정 차단.
     - `separator_detect` (**1번**): 구분선 미설정 일반 소설 상·하단 40문단 슬라이스로 작가 머리말/후기 경계 탐지 및 `novel_separator_settings` 등록.
     - `semantic_audit` (**2번+**): 일반 서재 회차 원문↔번역문 의미 오역·누락·환각 전수 감사(1호출 1회차, 의심 문단 `AiReviewQueue` 적재 및 `SAFETY` 차단 회차 재시도 방지).
     - `reretranslate_routing` (**2번+**): `pending_reretranslate` 항목 난이도 기반 `gemini-3.5~3.8-flash` 모델 추천.
     - `character_disambig` (**3번**): `character_rules.json` 스캔 후보 중 실제 인명과 일반 단어 오탐 판별.
     - `book_tagging` (**4번-A**): 줄거리/도입부 기반 표준 장르·소재 태그 자동 추천 및 `tags`/`book_tags` 부여.
     - `illustration_match` (**4번-B**): `novel_illustrations` 이미지(`inlineData`) + 회차 문단 멀티모달 분석으로 최적 삽입 `after_pid` 추천.
   - **동적 효율 정렬 (`get_ranked_modules_status`)**: 각 모듈의 실시간 대기 물량과 파급 가중치(`impact_weight`)로 ROI 점수를 산출해 내림차순 정렬(대기 물량이 0건이 되면 자동으로 최하단 이동).
   - **검열 서재 자동 격리**: 모든 배치 모듈에서 `ManualTranslationNovel` 및 성인 도메인(`novel18`, `noc`, `mid`, `mnlt`) URL을 자동 제외.

4. **남는 RPD 효율순 자동 실행기 (Auto-Sweep)**
   - `run_decisions_sweep_bg`: `TaskManager` 백그라운드 워커로 동작하며, 사용자가 지정한 `reserve_rpd`(기본 500)와 `max_calls` 예산 내에서 효율 1위 모듈부터 남는 RPD를 순차 소진(`auto_apply` 옵션 및 즉시 `[중지]` 지원).

---

## 2. 검증 내역
- [test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py) 신규 작성(격리 테스트 DB + `v1beta/decisions` HTTP 모킹):
  - 쿼터 분리 및 `DecisionCallLog` 토큰/이력 기록 검증
  - 동적 효율 순위 정렬 및 검열 서재 제외 검증
  - 7대 모듈 실행 및 DB 반영(`reviewed_service` 잠금 회차 보호 포함) 검증
  - `reserve_rpd` 기반 Auto-Sweep 정지 및 `/decisions`, `/api/decisions/*` 엔드포인트 검증
- `pytest tests/test_decisions.py tests/test_quota_logic.py -v` 8건 통과, `ruff check` 0 에러 확인.
