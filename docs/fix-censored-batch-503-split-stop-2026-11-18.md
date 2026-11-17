# 검열 배치 번역 중 503 과부하 연쇄 분할 차단 및 2회 연속 중단 적용

- **작업 일자**: 2026-11-18
- **대상 모듈**: `server/services/translation_recovery.py`, `server/routers/translation.py`, `extension/src/core/retry_policy.ts`
- **관련 테스트**: `tests/test_censorship_hdtrans_fallback.py`, `extension/tests/core.test.ts`

---

## 1. 원인 분석

일반 배치 요청(`server/routers/translation.py` 354행)과 확장 프로그램(`retry_policy.ts`)에는 503 과부하 시 반갈 분할 차단 로직이 이미 적용되어 있었으나, **배치 검열(`PROHIBITED_CONTENT`) 차단 후 진입하는 서버 내부 분할 복구 함수(`_translate_sub_batch_with_safety_split`)**에는 `429` 체크만 있고 `503` 중단 처리가 누락되어 있었습니다.

이로 인해 검열 배치 분할 중 Gemini API가 `503 Service Unavailable`을 반환하면 `sub_data = None`으로 처리되어 **배치를 계속 반으로 쪼개며 Gemini를 재귀 호출**해, 1개 묶음이 10회 이상의 연쇄 API 호출 및 503 폭주로 번지는 현상이 발생했습니다.

---

## 2. 수정 내역

### 2.1 서버 검열 분할 503 연속 중단 가드
- **`server/routers/translation.py`**
  - `if blocked:` 분기에서 `censored_overload_state = {"consecutive_503": 0}`를 생성해 `_translate_sub_batch_with_safety_split` 호출(`first_half`, `second_half`)에 공유 전달합니다.
  - 비검열(JSON 파싱/응답 추출 실패) 분할 호출에는 `overload_state`를 전달하지 않아 기존 동작을 그대로 유지합니다.
- **`server/services/translation_recovery.py`**
  - `_translate_sub_batch_with_safety_split(..., overload_state=None, max_consecutive_503=2, retry_delay_on_503=3.0)` 및 공통 분할 헬퍼 `_split_sub_batch`를 추가해 분할 트리 전체가 `overload_state`를 공유하도록 구성했습니다.
  - `overload_state`가 전달된 검열 배치 분할 번역 중에만 `HTTPError(503)` 발생 시:
    - 하위 2분할로 쪼개지 않고 `3.0`초 대기 후 동일 묶음을 1회 재시도합니다. (재시도 성공 시 `consecutive_503` 0으로 리셋)
    - **2회 연속 `503`**(`consecutive_503 >= 2`) 도달 시 `notify_api_error` 기록 후 즉시 `HTTPException(status_code=503, detail="검열 분할 번역 중 API 과부하(503)가 2회 연속 발생하여 번역을 일시 중지합니다.")`를 발생시켜 중단합니다.

### 2.2 확장 프로그램 중복 재시도 방지 및 일반 503 점진 백오프
- **`extension/src/core/retry_policy.ts`**
  - `isCensoredSplitOverload503Error()`를 추가해 서버가 검열 분할 번역 중 연속 503으로 중단시킨 응답(`"검열 분할 번역 중"`)을 받으면, 확장이 40초 검열 대기 루프를 2회 더 반복하지 않고 `attempt === 0`에서 즉시 `pause_503`(`pauseTranslationForManualResume`)으로 일시정지하도록 처리했습니다.
  - 일반(비검열) 503 오류는 최대 시도 상한(`MAX_503_ATTEMPTS = 3`)을 유지하면서, 재시도 대기 시간을 고정 `5초`에서 `OVERLOAD_503_RETRY_DELAYS_MS = [5000, 15000]`(`1차 5초 → 2차 15초` 점진 백오프 + 0~500ms 지터)으로 조정했습니다(`getOverload503RetryDelayMs`).
- `extension` 번들(`content.js`, `content.js.map`) 재빌드 완료.

---

## 3. 검증 결과

1. `.\venv\Scripts\python.exe -m pytest tests/test_censorship_hdtrans_fallback.py tests/test_verbatim_cleanup.py tests/test_services_modularization.py tests/test_rpm_breather.py -q` → **48 passed**
2. `.\venv\Scripts\ruff.exe check server/services/translation_recovery.py server/routers/translation.py` → **All checks passed!**
3. `extension`: `npm run typecheck` 통과, `npm test` → **29 passed / 0 failed**, `npm run build` 성공
