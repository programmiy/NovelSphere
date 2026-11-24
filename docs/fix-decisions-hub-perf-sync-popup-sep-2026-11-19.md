# Decisions Hub 성능·PC 연동·구분선 원문 링크·팝업 1문단 검수 개선 (2026-11-19)

## 1. 해결한 4가지 문제 및 근본 원인

### ① 모바일 앱 UI 및 PC 진행사항 실시간 미연동
- **원인:**
  1. `DecisionsHubScreen`이 `quota['rpd_remaining']`, `quota['rpd_limit']` 키를 조회했으나 실제 백엔드 `server/quota.py`는 `remaining_rpd`, `quota_limit`을 반환해 RPD가 `0 / 0`으로 표시되었습니다.
  2. 백엔드 `_get_active_task_info()`가 Celery 호환 키(`state`, `meta`)만 반환했고 모바일은 `activeTask['running']`, `activeTask['module_key']`, `activeTask['status_text']`를 기대해 PC 작업 진행 상태를 인식하지 못했습니다.
  3. 모바일 폴링 타이머가 `if (_isRunningTask)` 조건으로만 동작하여 PC에서 시작한 Auto-Sweep을 모바일이 전혀 감지하지 못했습니다.
  4. 모바일 `Auto-Sweep 시작` 버튼이 `moduleKey: 'auto_sweep', maxCalls: 0`을 전송했으나 백엔드 `RunDecisionRequest`(`ge=1`, `module_key not in ALL_MODULE_SPECS`)에서 거부되는 결함이 있었습니다.
- **조치:**
  - `server/routers/decisions.py`: `_LAST_DECISION_MODULE_KEY` 추적, `RunDecisionRequest.max_calls` `ge=0` 허용 및 `'auto_sweep'` → `None` 정규화, `_get_active_task_info()`에 `running`·`module_key`·`module_title`·`status_text`·`percentage`·`current`·`total` 보강, 초경량 `GET /api/decisions/status` 엔드포인트 신설.
  - `mobile_app/lib/services/decisions_service.dart` & `decisions_hub_screen.dart`: `fetchStatus()` 추가, 백엔드·테스트 양쪽 쿼터/태스크 키 정규화 헬퍼 적용, 상시 4초 경량 상태 폴링 및 전체 3개 탭 상단 고정 `PC 연동 진행 중` 라이브 배너(진행률·`%`·모듈명·상태·중지 버튼) 추가, AppBar RPD 배지 및 접이식 검색·깔끔한 원문 URL 액션 칩으로 모바일 UI 전면 정돈.

### ② DB 반영 / Undo / 무시 시 4~7초 랙(Lag) 현상
- **원인:**
  - DB 손상이나 잠금 문제가 아니라, 단건 `apply` / `undo` / `dismiss` / `requeue` 호출마다 `invalidate_overview_cache()`가 `_NORMAL_EP_CACHE`·`_CHAR_CAND_CACHE`·`_RUBY_PAREN_CACHE` 타임스탬프를 0으로 초기화해, 직후 호출되는 `/api/decisions/overview`가 160만 행 `translations` 테이블을 `LIKE '%(%'` 조건으로 풀스캔(~2.4초) + 전 작품 `COUNT(DISTINCT url)` 루프(~1.6초)를 매번 재실행하고 프론트엔드가 그 완료까지 `isApplyingNow` / `_isApplying`을 잠갔기 때문입니다.
  - `_compute_evaluation_facets()` 역시 신뢰도 구간별 6회 `.count()` 쿼리를 개별 실행하고 있었습니다.
- **조치:**
  - `server/services/decision_modules.py`: `invalidate_overview_cache(include_heavy_scans: bool = False)` 기본값으로 단건 반영·무시 시 160만 행 풀스캔 캐시(`300s` TTL)를 유지하고 `reset_module_evaluations`에서만 전체 캐시를 비우며 `adjust_ruby_paren_cache()`로 대기 건수를 증감 보정. `_count_normal_episodes`와 `get_web_modules_status`도 `GROUP BY` 1회 쿼리로 통합.
  - `server/routers/decisions.py`: `_compute_evaluation_facets` 신뢰도 6종 집계를 `SUM(CASE ...)` 단일 쿼리로 축소하고 `GET /api/decisions/status` 분리.
  - `decisions.html` & `decisions_hub_screen.dart`: 반영/무시/재검토/Undo 시 POST 완료 직후 로컬 리스트에서 즉시 전환하고 잠금을 해제한 뒤 백그라운드에서 경량 `/api/decisions/status`만 비동기 갱신하도록 변경.

### ③ 머리말·후기 구분선 감지(`separator_detect`) 시 원문 링크가 다음 회차를 가리키던 문제
- **원인:**
  - `_step_separator_detect()`가 최신 회차 2개 `[ep_urls[0], ep_urls[1]]` (`ORDER BY MAX(id) DESC`, `ep_urls[0]`이 최신/다음 회차)을 함께 전달하고도 결과 저장 시 항상 `target_url=ep_urls[0]`을 하드코딩하여, 실제 머리말/후기 구분선이 `ep_urls[1]`에서 발견되어도 다음 화 URL을 링크로 연결하고 있었습니다.
- **조치:**
  - `server/services/decision_modules.py`: 각 `para_fragments`에 `ep_idx`·`ep_url` 메타데이터를 보존해 Gemini가 선택한 `preface_sep` / `afterword_sep` 키의 실제 출처 URL을 역추적하고, `target_url = preface_url or afterword_url or ep_urls[0]`로 우선 결정(`preface_url`, `afterword_url`, `matched_samples` 함께 페이로드에 저장).
  - `decisions.html` & `decisions_hub_screen.dart`: 구분선 카드에 `머리말 감지 회차` / `후기 감지 회차` 개별 링크(모바일은 복사 칩) 및 `matched_samples` 출처 요약 블록 표시.

### ④ 집중 검수 팝업·카드에서 의심 문단을 한 문단씩 보여주지 않던 문제
- **원인:**
  - `#evalFocusPopupModal` 및 집중 검수 카드의 `semantic_audit` 렌더러가 회차 내 모든 `flagged` + `near_miss_candidates` 문단을 세로로 한꺼번에 전부 나열해 스크롤 압박이 컸습니다.
- **조치:**
  - `decisions.html` & `decisions_hub_screen.dart`: `semantic_audit`에 `1문단씩 집중 보기`(`문단 i / N`, `◀ 이전 문단` / `다음 문단 ▶`, PID 퀵 점프 칩, 실시간 단어 Diff, 체크박스·수정 입력) 스텝퍼를 기본 적용하고, 필요 시 언제든 1클릭으로 `전체 펼치기` 전환 가능하도록 개선.

## 2. 변경 파일 목록
- `server/services/decision_modules.py` (`web_ruby_audit` `apply_clean_original` 기본값 `True` 반영 포함)
- `server/routers/decisions.py`
- `server/templates/decisions.html` (`web_ruby_audit` `apply_clean_original` 기본 체크 `true` 반영 포함)
- `mobile_app/lib/services/decisions_service.dart`
- `mobile_app/lib/ui/decisions/decisions_hub_screen.dart` (`web_ruby_audit` `apply_clean_original` 기본 체크 `true` 반영 포함)
- `tests/test_decisions.py`
- `mobile_app/test/decisions_hub_test.dart`
