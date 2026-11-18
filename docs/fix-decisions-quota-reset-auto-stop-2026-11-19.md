# 디시전 허브 Auto-Sweep API 초기화 정각 자동 안전 중단 (`stop_at_reset`) 구현

- **작업 일자**: 2026-11-19
- **발생 원인**:
  - 기존 `run_decisions_sweep_bg`는 시작 시점의 `max_calls`와 매 루프의 `q["remaining_rpd"] <= reserve_rpd`만 검사해, 실행 도중 일일 쿼터 초기화 정각(LA 자정 / KST 16·17시)이 지나면 `remaining_rpd`가 `10,000`으로 초기화되면서 멈추지 않고 다음 날 새 쿼터를 이어서 소모하는 문제가 있었음.

---

## 수정 내역

1. **초기화 경계 감지 및 자동 안전 중지 ([decision_modules.py](file:///c:/LANOVEL/server/services/decision_modules.py), [decisions.py](file:///c:/LANOVEL/server/routers/decisions.py))**
   - `_check_sweep_quota_stop`: 시작 시점 `initial_window_start_ts`와 현재 쿼터 주기 `window_start_ts`를 비교해 `stop_at_reset=True`일 때 정각 통과 즉시 `"quota_reset_reached (API 초기화 정각 오후 N시 도달로 안전 중지)"` 사유로 중지.
   - `run_decisions_sweep_bg`: 라운드 시작, 모듈 스텝 직전, 2차 저신뢰 Clean 재검사(`Pass 2`) 직전 3개 경계에서 모두 `_check_sweep_quota_stop` 검사.
   - `RunDecisionRequest.stop_at_reset` (`default=True`) 추가 및 `/api/decisions/run` 전달.

2. **UI 체크박스 옵션 연동 ([decisions.html](file:///c:/LANOVEL/server/templates/decisions.html))**
   - Auto-Sweep 제어 영역에 `[초기화 정각 도달 시 자동 중지]` 체크박스(`#stopAtResetCheck`, 기본 체크) 추가 및 실행 요청에 포함.

3. **검증 ([test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py))**
   - `test_auto_sweep_stops_on_quota_reset_boundary` 추가: `stop_at_reset=True` 시 새 쿼터 윈도우 전환 즉시 `quota_reset_reached`로 중단(1콜), `stop_at_reset=False` 시 남은 회차 계속 진행 확인 (`12 passed`, `ruff check` 0 errors, `decisions.html` 인라인 JS 문법 검사 통과).
