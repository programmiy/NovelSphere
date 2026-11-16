# 원문 수집기(RAW NOVEL COLLECTOR) 수집 속도 최적화 (`1.2s / 30화 / 30s` + Session Keep-Alive)

- **작업 일자**: 2026-11-16
- **대상 파일**:
  - `server/routers/collector.py` (`StartRequest`)
  - `server/services/collector_service.py` (`fetch_episode_paragraphs`, `RawCollectorRunner.start_collection`, `_run_collection_worker`)
  - `server/templates/raw_collector.html`
  - `tests/test_raw_collector.py` (`test_raw_collector_speed_tuning_and_session_keep_alive`)

---

## 1. 변경 배경

기존 원문 수집기는 Gemini API 쿼터를 사용하지 않는 순수 웹 크롤링임에도 기본 설정이 **회차 간 2.5초 지연 + 12화마다 120초(2분) 휴식**으로 보수적으로 설정되어 있어 100화 수집 기준 약 21분이 소요되었습니다. 또한 매 회차마다 단발성 `requests.get()` / 신규 `requests.Session()`을 생성하여 불필요한 TCP/SSL 핸드셰이크 오버헤드가 발생했습니다.

---

## 2. 수정 내역

### 2.1 권장 속도 프리셋 적용 (`5배+ 속도 향상`)
- **회차 간 대기 (`delay_sec`)**: `2.5초` → **`1.2초`**
- **쿨다운 배치 크기 (`batch_size`)**: `12화` → **`30화`**
- **쿨다운 휴식 시간 (`rest_sec`)**: `120초` → **`30초`**
- `server/routers/collector.py` (`StartRequest`), `server/services/collector_service.py` (`RawCollectorRunner.start_collection`), `server/templates/raw_collector.html` (정책 배지 및 `#cooldownAlert` 안내/초기 타이머 `30s`) 일괄 반영.
- 0으로 나누기 방어를 위해 쿨다운 조건에 `batch_size > 0` 가드를 추가했습니다.

### 2.2 HTTP Session Keep-Alive 연결 재사용
- `fetch_episode_paragraphs(ep_url, session=None)` 시그니처에 선택적 `session: Optional[requests.Session]` 파라미터를 도입했습니다.
  - 알파폴리스(`alphapolis.co.jp`): `nullcontext(session)` 또는 신규 `requests.Session()`으로 단일 경로 처리.
  - 일반 사이트: `session`이 전달되면 `session.get(...)` 사용, 미전달(`None`) 시 기존과 동일하게 `requests.get(...)` 호출(단위 테스트 호환 유지).
- `_run_collection_worker` 루프에서 `with requests.Session() as http_session:`을 열어 `fetch_episode_paragraphs(ep_url, session=http_session)`을 호출하도록 개선해 회차당 TCP/TLS 핸드셰이크 비용을 제거했습니다.

### 2.3 단위 테스트 추가
- `tests/test_raw_collector.py`에 `test_raw_collector_speed_tuning_and_session_keep_alive`를 추가해 `StartRequest`·`start_collection` 기본값, `session.get` Keep-Alive 재사용, `/raw_collector` UI 정책 문구를 검증했습니다.

---

## 3. 검증 결과
1. `.\venv\Scripts\python.exe -m pytest tests/test_raw_collector.py tests/test_alphapolis_support.py -q` → **16 passed** (3 warnings)
2. `.\venv\Scripts\ruff.exe check server/routers/collector.py server/services/collector_service.py tests/test_raw_collector.py` → **All checks passed!**
