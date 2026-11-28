# 1 RPD당 번역 효율(%) & 글자 수·밀도 가시화 (V2 HUD · 미분류 보관함 · `/rpd`)

> **작업 일자**: 2026-11-28  
> **범위**: `server/quota.py`, `server/notifications.py`, `server/routers/{notifications,unclassified}.py`, `server/templates/rpd_history.html`, Admin V2(`frontend/src/` → `server/static/v2/`), 테스트(`tests/test_rpd_efficiency.py`, `frontend/src/lib/__tests__/formatMetrics.test.ts`)

---

## 1. 배경 및 설계 합의

- 기존 미분류 보관함·상단 HUD(`TelemetryHud.svelte`)·`/rpd` 일별 이력이 주로 **문단 수** 위주로 표시되어, 문단 수는 적지만 원문 글자 수가 긴 고밀도 서술 소설에서 청커 상한(원문 JP 소프트 `1,840자` / 절대 `2,000자`, 밀도 연동 `50~70문단` / 절대 `75문단`) 대비 실제 RPD 소모 효율을 직관적으로 파악하기 어려웠다.
- 이에 **1 RPD당 번역 충전 효율(%)**을 단일 진실 공급원(SSOT) 공식으로 정형화하고, V2 상단 HUD · 미분류 보관함 · `/rpd` 일별 이력 전반에 원문/번역 글자 수 및 밀도를 가시화했다.

---

## 2. 1 RPD당 번역 효율 공식 (`server/quota.py:compute_rpd_efficiency`)

- **글자 목표 상한 (원문 JP)**: `CHUNK_SOFT_CHAR_TARGET = 1840` (`CHUNK_HARD_CHAR_LIMIT = 2000`)
- **문단 목표 상한 (밀도 연동)**:
  - 문단당 평균 원문 길이 `avg_jp = jp_chars / paragraphs`
  - `density_ratio = clamp((avg_jp - 18.0) / 16.0, 0.0, 1.0)`
  - `para_target = round(70 - density_ratio * 20)` (`50 ~ 70문단`, `paragraphs == 0` 시 기본 `60`)
- **병목 기준 종합 효율**:
  - `raw_char_eff = (jp_chars / denom) / 1840 * 100`
  - `raw_para_eff = (paragraphs / denom) / para_target * 100`
  - `eff_pct = min(max(raw_char_eff, raw_para_eff), 100.0)` (`0`콜 시 `None`)
  - **주도 축(`dominant_axis`)**: `|raw_char_eff - raw_para_eff| <= 5.0` → `balanced`(`균형`), `raw_char_eff > raw_para_eff` → `chars`(`글자`), 그 외 → `paragraphs`(`문단`)
  - **등급(`grade`)**: `optimal`(≥80%), `warn`(55~79.9%), `low`(<55%), `idle`(0콜)
- **분모 이중 계측 및 잔여 예측**:
  - **메인 표시**: 총 소모 RPD (`total_calls`, `503`/`429` 포함) 기준 실효 효율
  - **상세 병기**: 성공 호출(`ok_calls`, `200 OK`) 기준 순수 청킹 효율(`pure_eff_pct`) 및 오류 손실분(`error_loss_pct`)
  - **잔여 RPD 예상 처리량**: `remaining_rpd` 기준 현재 페이스(`est_remaining_kr_chars_pace`/`est_remaining_jp_chars_pace`)와 목표 최대치(`est_remaining_kr_chars_max`/`est_remaining_jp_chars_max`) 산출

---

## 3. 주요 변경 파일 및 기능

| 구분 | 파일 | 변경 요약 |
| :--- | :--- | :--- |
| **백엔드 SSOT** | `server/quota.py` | `compute_rpd_efficiency`, `get_today_api_call_breakdown` 신설; `_get_today_translation_stats` 4-튜플(`trans_count, episodes_count, kr_chars, jp_chars`) & `updated_at` 캐시 키 확장; `get_quota_summary`·`get_rpd_daily_history`에 글자·효율 필드 통합 |
| **알림/요약 API** | `server/notifications.py`<br>`server/routers/notifications.py` | `/api/notifications/summary`·`/api/status/summary`에 `ok_calls_today`, `error_calls_today`, `error_503_calls_today`, `error_429_calls_today`, `remaining_rpd`, `today_kr_chars`, `today_jp_chars`, `rpd_efficiency` 노출 |
| **미분류 API** | `server/routers/unclassified.py` | `get_unclassified_novels` SQL에 `kr_chars`/`jp_chars` 추가, 회차·작품별 `avg_kr_chars_per_para`·`avg_jp_chars_per_para`·`is_high_density`(`avg_jp >= 34.0`) 및 최상위 누적 글자 수 반환 |
| **V2 상단 HUD** | `frontend/src/lib/{api.ts,formatMetrics.ts}`<br>`frontend/src/components/shell/TelemetryHud.svelte` | `오늘` 칩에 한글 축약 글자 수 병기; 전용 `효율` 칩(실효 % + 주도 축 + 등급 색상/미니바) 및 네이티브 `popover="auto"` + CSS Anchor Positioning(`@supports (position-area: block-end)` 가드 및 구형 폴백) 상세 팝오버(실효 vs 순수 비교, JP/문단 듀얼 게이지, 잔여 RPD 예상 처리량, `/rpd` 링크) 구현 |
| **V2 미분류 보관함** | `frontend/src/stores/unclassified.svelte.ts`<br>`frontend/src/views/UnclassifiedView.svelte` | `totalKrChars`/`totalJpChars` 상태 및 단락 편집/삭제 시 작품·회차 글자·밀도 실시간 증감 동기화; 마스터 헤더·작품 카드·상세 헤더·회차 스트립·편집기 헤더에 글자 수·평균 밀도(`자/단락`)·`고밀도` 배지 표시 |
| **`/rpd` 일별 이력** | `server/templates/rpd_history.html` | 차트 툴팁 및 테이블 `번역 실적 (수율)` 열에 한글/원문 글자 수·효율 배지(`% · 주도축`)·호출당 JP 글자 수 표시 및 CSV 내보내기 컬럼 확장 |
| **빌드 & 테스트** | `server/static/v2/`<br>`tests/test_rpd_efficiency.py`<br>`frontend/src/lib/__tests__/formatMetrics.test.ts` | Vite 프로덕션 빌드 반영 및 단위·통합 테스트 추가 |
