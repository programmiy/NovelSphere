# 확정 실측 RPD 통계 통합 및 매일 RPD 이력 대시보드(`/rpd`) 구축

- **작업 일자**: 2026-11-18
- **배경**: API 초기화 시각(PST 17:00 KST / PDT 16:00 KST)이 지나면 `/admin` 상단 쿼터 타일이 `0 / 500`으로 초기화되어 직전 주기 및 과거 일자별·누적 RPD 실측치를 확인하기 어려웠음. `api_call_logs`에 로깅 도입 시점(`2026-09-26 21:30 KST`) 이후 데이터가 영속 보존되고 있으므로, 백필 시드(`gemini-default`)·별도 쿼터(`gemini-decision%`)를 제외한 **확정 실측 RPD**를 기존 통계에 통합하고 별도 일별 이력 전용 페이지를 구축함.

---

## 1. 주요 변경 내역

### 1) 확정 실측 RPD 집계 및 일별·시간대별 이력 엔진 (`server/quota.py`)
- `_real_translation_call_filter()` / `_REAL_TRANSLATION_FILTER_SQL`: `gemini-default`(초기 가짜 시드)와 `gemini-decision%`(별도 10,000 RPD Decisions API)를 제외한 실제 번역 API 호출 필터 SSOT 통합.
- `_get_quota_date_window_info(quota_date)`: `zoneinfo("America/Los_Angeles")` 및 `Asia/Seoul` 기반으로 서머타임(DST) 전환일(23h/25h)까지 1초 오차 없이 LA 자정 ↔ KST 구간(`16:00`/`17:00`) 산출.
- `get_rpd_cumulative_stats()`: 계측 시작일시(`MIN(timestamp)`), 전체 누적 RPD(`total_calls`, `ok_calls`, `error_calls`, `503`/`429`/기타, 성공률/오류율), 활동일수, 일평균/최고 RPD, 모델별 분포, 현재 주기(`current_cycle`)·직전 마감 주기(`prev_cycle`) 요약 산출.
- `get_rpd_daily_history()`: LA 쿼터 주기(`TO_QUOTA_DATE`)별 일자 목록을 최신순으로 반환하며, 상태별 호출 수·사용 모델·호출 시간대(KST)·해당 주기 번역 실적(화수·문단·글자·수율)·`decision_calls`·배지(`현재`/`직전`/`시작일`) 포함.
- `get_rpd_day_detail(quota_date)`: 특정 일자의 24시간대별(리셋 정각 시작 정렬) 호출 분포 및 모델·상태코드별 내역 반환.

### 2) 기존 통계 파이프라인 통합 (`server/routers/admin.py`, `admin.html`, `admin-analytics.js`, `admin-tree.js`)
- `GET /admin/analytics`:
  - 최상위 `rpd_stats`(확정 실측 요약 + `daily_series` 시계열) 추가.
  - `activity.daily_trends`에 `api_calls`, `api_ok_calls`, `api_error_calls`, `cum_api_calls`, `ma7_api_calls` 통합 (로깅 도입 이전 날짜 및 특정 작품 필터 시에는 `None` 유지).
  - `efficiency`에 계측 시작 이후 실측 기간 기준 `confirmed_total_api_calls`, `confirmed_ok_api_calls`, `confirmed_chars_per_call`, `confirmed_paras_per_call`, `confirmed_avg_rpd` 추가.
  - `performance.retry_rate_pct`에 실제 오류/재시도율 연동.
- `/admin` 대시보드 & `통계 & 품질 분석` 모달:
  - 상단 헤더 `[📊 RPD 일별 이력 →]` 버튼 추가 및 `#apiQuotaStatItem` 클릭 시 `/rpd` 즉시 이동 연결.
  - `활동 & 생산성 추이` 탭에 **확정 실측 API (RPD) 사용 통계** 4종 KPI 카드(누적 실측 RPD, 직전 마감 주기 RPD, 현재 주기 RPD, 일평균/최고 RPD) 및 `[📅 매일 이력 보기 ↗]` 링크 추가.
  - `일별 번역 활동 추이` 및 `심층 뷰어(큰창)`에 **`API 호출 (RPD)`** 지표 토글 및 CSV RPD 컬럼 내보내기 통합.
  - 캐시 버스팅: `admin.css?v=3.8`, `admin-main.js?v=5.2`, `admin-tree.js?v=5.2`, `admin-analytics.js?v=4.8`.

### 3) 별도 매일 RPD 이력 페이지 구축 (`server/routers/rpd.py`, `server/templates/rpd_history.html`, `server/server.py`)
- `GET /rpd`, `GET /api/rpd/history` (`days`, `month`, `status_filter` 필터 지원), `GET /api/rpd/day/{quota_date}` 라우터 신설 및 `server/server.py` 등록.
- `rpd_history.html`:
  - 현재 주기(실시간 리셋 카운트다운)·직전 마감 주기·확정 실측 누적·일평균/최고 RPD 및 모델별 분포 카드.
  - 일별 성공(`200 OK`) / `503` / `429·기타` 스택 바 차트 + 500 RPD 기준선.
  - 월별·상태별·검색 필터 테이블 및 CSV 내보내기, 행 클릭 시 해당 일자 24시간대별 상세 모달 드릴다운.

---

## 2. 검증 내역
- [test_rpd_history.py](file:///c:/LANOVEL/tests/test_rpd_history.py) 신규 작성:
  - 가짜 시드(`gemini-default`)·Decisions(`gemini-decision-1`)·검열 서재 제외 및 누적/직전/현재 주기 집계 검증
  - `/admin/analytics` `rpd_stats`·`daily_trends` 통합 및 로깅 이전/작품 스코프 `None` 가드 검증
  - `/rpd`, `/api/rpd/history`, `/api/rpd/day/{quota_date}` 엔드포인트 및 DST 전환일(`2026-11-01`) 25시간 윈도우 검증
- `pytest tests/test_rpd_history.py tests/test_admin_analytics.py tests/test_quota_logic.py tests/test_quota_reset_guard.py tests/test_decisions.py -v` 19건 통과, `ruff check` 및 `node --check` 0 에러 확인.
