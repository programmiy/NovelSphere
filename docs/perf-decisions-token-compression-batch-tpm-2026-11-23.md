# Decisions API 토큰 압축 · 배치 소형화 · TPM 실측 보정 최적화 (2026-11-23)

## 1. 배경 및 실측 진단
- Gemini Decisions API(`gemini-decision-1`) 무료 티어 한도는 `10,000 RPD / 200 RPM / 50,000 TPM`이며, 일일 호출(RPD)은 약 7,000건 이상 여분이 남는 반면 60초 `TPM` 브리더 제한에 자주 걸리는 병목이 존재했습니다.
- `decision_call_logs` 실측 분석 결과:
  - `HTTP 429` 실제 API 한도 초과는 **0건**이었던 반면, 로컬 브리더 상한(`42,000 TPM`)과 과도한 사전 추정(`non_ascii * 1.25`), 응답 후 실측 토큰 미보정으로 예산을 불필요하게 점유하고 있었습니다.
  - 대형 배치(`ai_review_triage` 30건, `semantic_audit` 최대 120문단, `web_ruby_audit` 35 PID)에서 민감 문장 1줄만 섞여도 전체 배치가 `HTTP 400` 안전 필터로 차단된 뒤 1회 반분할까지 추가 소비해 대량의 TPM을 낭비하고 있었습니다(`ai_review_triage` 차단율 70.8%, `semantic_audit` 31.2%).
  - 모든 문항(`questions`)마다 장황한 `instructions`와 `criteria` 설명이 반복 전송되어 질문 메타데이터만으로 요청 토큰의 큰 비중을 차지하고 있었습니다.

## 2. 개선 내역

### ① 프롬프트 · 질문(`questions`) 메타데이터 압축
- **공통 규칙 상단 1회 명시 + 문항별 설명 축약:**
  - `server/services/decision_modules.py`:
    - `_step_ai_review_triage`: 공통 판정 기준을 `input` 상단에 1회 기술하고 문항별 `instructions`(`ID:{id} 판정`) 및 `criteria`를 핵심 라벨로 압축. 또한 이미 별도 `ai_translated_text`가 존재하는 항목에는 중복 `hdTrans초안`을 프롬프트에 첨부하지 않도록 개선(DB `payload.hdtrans_draft` 캐싱·UI 표시는 100% 유지).
    - `audit_single_episode_semantic` & `run_low_conf_clean_recheck_step`: 공통 감사 지시문을 `input` 상단에 1회 명시하고 문항별 `instructions`를 `#{p.id}: 오역·누락?` / `#{p.id}: 오역·누락·왜곡?`으로 압축.
    - `audit_ruby_paren_rows`: `ruby_add_pipe` 포함 4종 분류 설명을 상단에 정리하고 문항별 `instructions`·`criteria` 압축.
    - `_step_reretranslate_routing`, `_step_character_disambig`, `_step_book_tagging`: 모델 등급/인명/태그 기준을 상단에 요약하고 문항별 `instructions`·`criteria` 압축.
  - `server/services/decision_web_inspector.py`:
    - `inspect_original_episode_web` (`web_ruby_audit`): 루비 유형·수정 기준을 `input` 상단에 1회 배치하고 `cat_*` / `fix_*` 문항별 `instructions`·`criteria` 압축.

### ② 배치 크기 축소 및 청크 분할 (400 차단 오염 반경 축소 + 남는 RPD 활용)
- `server/services/decision_modules.py`:
  - `AI_REVIEW_TRIAGE_BATCH_SIZE = 10` (`ai_review_triage`: `30 → 10건`)
  - `SEMANTIC_AUDIT_CHUNK_SIZE = 40` (`audit_single_episode_semantic`: 최대 120문단을 `40문단` 청크 단위로 순회하며 청크별 1회 반분할 적용; 전 청크 실패 시에만 `deferred`, 일부 성공 청크만으로도 감사 결과 저장 + `partial_safety_skipped=True`)
  - `RUBY_PAREN_AUDIT_BATCH_SIZE = 15` (`ruby_paren_audit`: `30 → 15건`)
  - `MODULE_SPECS`의 `items_per_call`·`est_tokens_per_call` 최신화.
- `server/services/decision_web_inspector.py`:
  - `WEB_RUBY_CHUNK_SIZE = 12` (`web_ruby_audit`: 최대 `36 PID`를 `12 PID` 청크로 순회하며 청크별 1회 반분할 적용; 통과한 청크만 부분 저장 + `partial_blocked_modules` 기록).
  - `WEB_MODULE_SPECS["web_ruby_audit"]["est_tokens_per_call"]`: `3600 → 1600`.

### ③ `DecisionRateLimiter` 실측 토큰 보정 및 TPM 상한 현실화 (`server/services/decision_client.py`)
- `estimate_text_tokens()`: 가중치를 `non_ascii * 1.25 + ascii * 0.35 → non_ascii * 1.05 + ascii * 0.30`으로 현실화.
- `DecisionRateLimiter`:
  - 기본 `max_tpm`을 `42,000 → 47,500`으로 상향 (`50,000 TPM`의 95%).
  - `_events`에 고유 `event_id`를 부여해 `wait_for_budget()`이 `event_id`를 반환하고, 신규 `reconcile_tokens(event_id, actual_tokens)` 및 `current_window_usage()` 메서드 추가.
  - `call_decisions_api()`에서 200 OK·451 응답 수신 시 응답의 `promptTokenCount`로 예약 토큰 즉시 교정, HTTP 400 등 거절 시 `min(est_tokens // 4, 500)`으로 윈도우 점유 축소, 네트워크 예외(`RequestException`) 시 `0`으로 즉시 해제.

## 3. 변경 파일 목록
- `server/services/decision_client.py`
- `server/services/decision_modules.py`
- `server/services/decision_web_inspector.py`
- `tests/test_decisions.py`

## 4. 검증 결과
- `estimate_request_tokens()` 질문 오버헤드 측정:
  - `semantic_audit` (82문항): `3,548 → 1,908`
  - `ai_review_triage` (30문항 vs 10문항 압축): `2,702 → 602` (동일 30문항 기준 `2,702 → 1,742`)
  - `ruby_paren_audit` (30문항 vs 15문항 압축): `6,572 → 1,562`
  - `web_ruby_audit` (35 PID vs 12 PID 청크 압축): `6,428 → 1,196`
- 격리 테스트 DB 환경 `pytest tests/test_decisions.py -v`: 기존 21건 + 신규 `test_token_compression_chunking_and_rate_limiter_reconciliation` = **총 22건 전원 통과 (`22 passed in 16.01s`)**.
