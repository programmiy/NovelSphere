# 디시전 허브 전용 통계 모달 및 번역 관리 통계 모달 상호 전환 연동

- **작업 일자**: 2026-11-19
- **요구사항**:
  - 디시전 허브(`/decisions`)에서도 누적·일별·모듈별 통계가 기록·조회되도록 확장하고,
  - 디시전 허브 통계 모달은 디시전 허브 페이지 내에 자체 구현하며,
  - 기존 번역 관리(`/admin`)의 통계 모달과 데이터를 분리(페이지별 구분) 유지하되 두 통계 모달 사이를 언제든 원클릭 전환할 수 있게 연동.

---

## 구현 내역

1. **디시전 허브 전용 누적·일별·모듈·시간대별 통계 엔진 ([quota.py](file:///c:/LANOVEL/server/quota.py), [decisions.py](file:///c:/LANOVEL/server/routers/decisions.py))**
   - `get_decision_analytics_stats`: `decision_call_logs`와 `decision_evaluations`에서 일반 번역 통계와 완전히 분리된 누적 호출(RPD)·성공/차단(451)/오류·입력 토큰·처리/적중 건수·DB 반영 성과·활동 일수·일평균/최고 RPD·모듈별 누적 실적·일자별(`TO_QUOTA_DATE`) 시계열·KST 24시간·요일(`월~일`) 분포 산출.
   - `get_decision_day_detail`: 특정 쿼터 일자의 24시간대별 및 모듈·HTTP 상태코드별 상세 분포 조회.
   - 신규 API 라우트: `GET /api/decisions/analytics`, `GET /api/decisions/analytics/day/{quota_date}`.

2. **디시전 허브 내 독립 통계 모달 & 번역 통계 전환 뷰 ([decisions.html](file:///c:/LANOVEL/server/templates/decisions.html))**
   - 상단 `[📊 통계 & 실적 분석]` 버튼 및 `?open_stats=1|decisions|translation` 딥링크 지원.
   - `#decisionStatsModal` 내 8대 KPI 카드, 일별/누적 SVG 추이 차트(막대 클릭 시 일자 상세 드릴다운), 24시간·요일별 분포 차트, 7대 모듈별 DB 반영 성과 표, 매일 쿼터 주기별 통계 표, UTF-8 CSV 내보내기 구현.
   - 상단 스위처(`[⚖️ 디시전 허브 통계]` ↔ `[📚 번역 관리 통계]`) 클릭 시 페이지 이탈 없이 `/admin/analytics` 번역 통계 요약·차트·작품 Top 10 뷰로 즉시 전환되며, `[📚 번역 관리 전체 통계 모달 열기 ↗]`(`/admin?open_stats=1`) 딥링크 제공.
   -(`semantic_audit` 의심 문단 미리보기의 `<br>` 이스케이프 버그 수정도 포함됨.)

3. **번역 관리 통계 모달 상호 전환 연동 ([admin.html](file:///c:/LANOVEL/server/templates/admin.html), [admin-analytics.js](file:///c:/LANOVEL/server/static/admin/admin-analytics.js), [admin-main.js](file:///c:/LANOVEL/server/static/admin/admin-main.js), [admin.css](file:///c:/LANOVEL/server/static/admin.css))**
   - `#statsAnalyticsModal` 상단에 동일 스위처(`[📚 번역 관리 통계]` ↔ `[⚖️ 디시전 허브 통계]`) 추가(`switchStatsSource`).
   - 디시전 통계 선택 시 `#adminDecisionStatsPane`으로 전환해 `/api/decisions/analytics` 기반 KPI·일별 차트·모듈 성과·일별 기록표·CSV 내보내기를 즉시 표시하고, `[⚖️ 디시전 허브 모달에서 열기 ↗]`(`/decisions?open_stats=1`) 링크 제공.
   - `admin-main.js`에서 `?open_stats=1` 또는 `?open_stats=decisions` 자동 오픈 지원 및 에셋 캐시 버스팅(`admin.css?v=3.9`, `admin-main.js?v=5.3`, `admin-analytics.js?v=4.9`).

4. **검증 ([test_decisions.py](file:///c:/LANOVEL/tests/test_decisions.py))**
   - `test_decision_analytics_cumulative_daily_detail_and_modal_cross_links` 추가: 2일치 LA 쿼터 주기 집계, 모듈별 DB 반영 통계, `/api/decisions/analytics/day/{date}`, 번역 `ApiCallLog`와의 엄격한 분리, `/decisions` 및 `/admin` HTML 내 상호 모달·링크 존재 검증.
   - JS 문법 검사(`node --check`), `ruff check` 0 오류, `pytest` `test_decisions.py` + `test_rpd_history.py` + `test_quota_logic.py` `13 passed`.
