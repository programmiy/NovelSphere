# 구분선 규칙 추가·반영 시 원문 페이지 새로고침 없는 전 회차 DB 자동 소급 제외 & 열린 탭 실시간 동기화 (2026-11-19)

## 1. 기존 문제 원인
- `separator_detect`(`apply_evaluation_record`), `POST /api/separators`, 실시간 `#1` 구분선 감지가 `novel_separator_settings` 테이블에 구분선 문자열만 등록할 뿐, 이미 번역되어 `translations` DB에 저장된 기존 회차의 머리말·구분선·후기 문단을 서버에서 자동으로 솎아내지 못했습니다.
- 실제 기존 번역 제외(`checkAndExcludeSeparatorTranslations` → `POST /translations/exclude`)가 크롬 확장(`extension/src/ui/separator_panel.ts`) 쪽에만 있어, 사용자가 원문 소설 페이지에 직접 접속해 새로고침해야만 기존 번역문에서 머리말·후기가 제거되는 구조였습니다.

---

## 2. 구현 내용

### A. 백엔드 전 회차 DB 자동 소급 제외 & 100% Undo (`server/services/separator_service.py`)
- **`analyze_separator_sections_rows()`**: 크롬 확장 `analyzeSeparatorSections()`와 1:1 동일한 상단 머리말/하단 후기 판별 알고리즘을 Python으로 통합했습니다(`p1..p10`/`L1..L10` 숫자형 PID 자연 정렬, 합성 ID `la*`/`lp*` 제외, 파이프 루비 `｜단어《루비》` 제거 폴백 매칭 지원).
- **`apply_separators_retroactively()`**:
  - `POST /api/separators`, `separator_detect` DB 반영(`apply_evaluation_record`), 실시간 `#1` 구분선 저장(`_save_auto_detected_separators`) 직후 호출되어 해당 소설의 기존 번역 전 회차(`translations`)를 자동 스캔합니다.
  - 실제 번역문이 존재하는 머리말·구분선·후기 문단을 `excluded_sentences` 및 `translations_trash`(`reason_category="excluded"`, `cleanup_batch_id`)로 즉시 이전하고 `record_legitimate_deletion()`으로 정상 삭제 장부를 갱신합니다(미번역 `raw_collector` 원문 행은 보존).
- **`undo_separator_retroactive_batch()`**: `/decisions`에서 `separator_detect` **Undo** 실행 시 `NovelSeparatorSetting` 복원뿐 아니라 해당 `cleanup_batch_id`로 제외된 기존 회차 문단과 `ExcludedSentence`까지 100% 원복합니다.

### B. 열린 브라우저 탭 새로고침 없는 실시간 동기화 (`remote_control.py` · `remote.py` · `extension/`)
- **`refresh_separators` 원격 브로드캐스트**: DB 커밋 후 연결된 확장 WebSocket(`/api/remote/ws`) 또는 폴링 큐에 `refresh_separators` 명령을 즉시 푸시합니다([remote.py](../server/routers/remote.py) `broadcast_remote_command_if_online`).
- **확장 백그라운드 전파 (`extension/src/background/remote_ws.ts`)**: `refresh_separators` 수신 시 열린 모든 웹소설 탭에 전달합니다.
- **확장 콘텐츠 스크립트 무새로고침 동기화 (`extension/src/content.ts` · `state.ts` · `core/page_translator.ts`)**:
  - `syncLiveSeparatorsFromServer()`가 서버 최신 구분선·제외 목록·번역을 재조회해 본문 DOM(`.lanovel-applied-text` → 원문 복원)과 사이드바 번역 표를 **새로고침 없이 즉시 동기화**합니다.
  - WebSocket 수신(`state.onRefreshSeparators`), 브라우저 탭 복귀(`visibilitychange`), 번역 시작 직전(`translateAllPTags` 내부 `loadNovelSeparators` 재조회) 3중 경로로 항상 최신 구분선을 보장합니다.

### C. 테스트
- [test_separators.py](../tests/test_separators.py): `test_save_separator_retroactively_excludes_existing_translations`
- [test_decisions.py](../tests/test_decisions.py): `test_separator_detect_apply_retroactively_excludes_and_undo_restores` (`L10` 정렬 및 Apply 소급 제외 → Undo 100% 복원 검증)
