# Decisions Hub 4대 개선: 웹 진단 1문단 스텝퍼 · hdTrans 검수 초안 · 가나다순 작품 순회(검열서재 예외) · 번역 수정창 확대 (2026-11-21)

## 1. 해결한 4가지 요구사항

### ① 원문 웹 강세점·개정·DOM 경계 진단(`web_page_audit`) 팝업 1문단씩 집중 보기
- **원인:** 기존 `#evalFocusPopupModal`의 1문단씩 집중 스텝퍼는 `semantic_audit`에만 적용되어 있었고, `web_page_audit`은 `emphasis_pids`와 `revision_diff.modified` 전체를 세로로 일괄 나열(및 `added_on_web`/`removed_from_web` 미분리)하고 있었습니다.
- **조치:**
  - `server/templates/decisions.html`: `webPageSegIdxMap`·`webPageShowAllMap` 기반 1문단씩 집중 스텝퍼를 `web_page_audit`에 적용(`문단 1 / N`, `◀ 이전 문단 [[]` / `다음 문단 []] ▶`, PID 퀵점프 칩, `전체 펼치기` 토글, `[` / `]` 단축키).
  - 강세점(`emphasis_pids`)·개정 변경(`modified` + 원문 Diff)·웹 신규 추가(`added_on_web`)·웹 삭제(`removed_from_web`)를 통합 문단 리스트로 1건씩 검토하고, `translation_id`가 있는 문단은 번역 수정 및 `DB 원문을 웹 최신 원문으로 동기화` 체크 후 DB 반영 가능하도록 확장.
  - `server/services/decision_web_inspector.py`: `revision_modified`에 `db_translated` 함께 저장.
  - `server/services/decision_modules.py`: `apply_evaluation_record` / `undo_evaluation_record`에 `web_page_audit_edits` 스냅샷 지원 추가(100% Undo 복원).

### ② AI 검수 대기열 자동 판정(`ai_review_triage`) `tools/hdtrans` 검수 초안 생성
- **목적:** AI 검수 대기열 자동 판정 실행 및 기존 대기 항목 검수 시, 로컬 오프라인 엔진(`tools/hdtrans/hdtrans.exe`)을 사용해 API 쿼터 0 소모로 한국어 검수 초안을 즉시 생성·제시.
- **조치:**
  - `server/services/decision_modules.py`:
    - `generate_hdtrans_drafts_for_texts()`·`ensure_hdtrans_drafts_for_evaluations()` 신설 (`tools/hdtrans/hdtrans.exe --each` 1회 일괄 호출, `payload_json['hdtrans_draft']` 영속 캐싱).
    - `_step_ai_review_triage()` 배치 실행 시 1회 호출로 `hdtrans_draft`를 사전 생성·저장하고, `ai_translated_text`가 비어 있거나 `old_translated_text`와 동일한 항목(`Decision-Audit` 적재분 등)은 `hdtrans_draft`를 검수 초안 후보로 자동 채움.
  - `server/routers/decisions.py`:
    - `POST /api/decisions/evaluations/hdtrans_drafts` (최대 30건 일괄 생성·캐시) 및 `POST /api/decisions/evaluations/{eval_id}/hdtrans_draft` (단건 재생성) 엔드포인트 추가.
  - `server/templates/decisions.html`:
    - `ai_review_triage` 집중 카드·팝업에 `⚡ hdTrans 검수 초안` 박스(`#hdtransDraftBox-*`) 추가, 열람 시 현재 카드 포함 최대 10건 자동 프리페치(`prefetchHdtransDraftsForTriage`), `⬇️ 수정창에 초안 적용` / `🔄 초안 재생성` / `⚡ 자동 채우기` 토글 제공.
    - `재재번역 거절(reject_reretranslate)` 선택 시 `edited_translated: null`을 전송해 의도치 않은 승인 전환 방지.

### ③ 원문 웹페이지 방문 특화 모듈 가나다순 작품 단위 순회 + 검열 서재 예외 방문 + 신규 작품 대기열
- **목적:** 하단 원문 웹페이지 방문 특화 모듈(`web_ruby_audit`, `web_illustration_scan`, `web_page_audit`)을 기존 회차 횟수(`20회`/`100회`)·최신 ID 역순 방식에서 **가나다순 작품 단위 순회**로 전환하고, 오직 이 모듈에서만 **검열 서재(`ManualTranslationNovel`)**를 예외적으로 포함.
- **조치:**
  - `server/services/decision_web_inspector.py`:
    - `get_all_web_books_with_meta()`: 검열 서재 포함 전체 작품을 가나다순 정렬 및 회차 수 집계(코어 8대 모듈은 검열 서재 제외 유지).
    - `RemoteSetting(key="decisions_web_traversal_state")` 영속 상태 관리: `DEFAULT_LAST_WEB_BOOK = "음침남이었던 나의 청춘 리벤지 ~천사 그자체 그녀와 함께하는 Re라이프~"`, `known_books`, `queued_books`, `visited_books`.
    - `get_web_traversal_status()`, `queue_new_web_books()`, `acknowledge_new_web_books()`, `remove_from_web_queue()`, `set_web_last_book()`, `run_web_books_traversal_bg()` 구현.
    - `mode='from_last'`는 마지막 완료 작품 다음 가나다순부터 지정 `작품 개수(book_count)`만큼 순회 후 `last_book` 자동 갱신; `mode='queue_only'`는 새로 추가되어 대기열에 담긴 작품만 순회하되 기존 `last_book` 커서는 유지.
    - `run_web_module_step()`도 검열 서재 예외 포함 + `folderName ASC` 가나다순 순회로 통일.
  - `server/services/decision_modules.py`: `get_web_modules_status()`에 검열 서재 포함 전체 작품 수(`total_books`, `pending_books`, `censored_books_count`) 집계 반영.
  - `server/routers/decisions.py`: `GET /api/decisions/web_traversal`, `POST /api/decisions/web_traversal/run`, `/queue_new`, `/ack_new`, `/queue/remove`, `/set_last_book` 신설 및 `/api/decisions/overview`에 `web_traversal` 포함.
  - `server/templates/decisions.html`: `#webTraversalPanel` 구축(전체 작품 수·검열서재 카운트, 마지막으로 한 작품 원클릭 다음 가나다순 실행 배너, 작품 개수·작품당 회차 범위·모듈 선택, `🆕 새로 추가된 작품` 표시 및 `📥 새로 추가된 작품만 대기에 넣기` / `▶ 대기열만 실행`), `#webModulesGrid` 카드 `다음 N작품`·`대기열(M)` 버튼 전환, Tab 2 드롭다운 검열 서재 포함 가나다순 확장.

### ④ 번역 수정 텍스트 영역 크기 확대 및 자동 리사이즈
- **원인:** `.edit-textarea`가 `min-height: 86px`, `semantic_audit`은 `rows="2" min-height: 62px`로 지나치게 좁아 장문 번역 수정 시 가독성과 편집 편의성이 저하됨.
- **조치:**
  - `server/templates/decisions.html`: `.edit-textarea` `min-height: 156px`, `padding: 15px 18px`, `line-height: 1.85`로 확대하고, 전 모듈 번역 수정창을 `rows="5"` + `.edit-field-label`(13.5px) + `autoResizeEditTextarea()` 자동 높이 확장(최대 460px, 수동 리사이즈 가능)으로 개선. `.card-stage`(`1080px`) 및 `.focus-popup-dialog`(`1140px`) 가로 폭도 확대.

## 2. 변경 파일 목록
- `server/services/decision_web_inspector.py`
- `server/services/decision_modules.py`
- `server/routers/decisions.py`
- `server/templates/decisions.html`
- `tests/test_decisions.py`

## 3. 검증 결과
- `node --check`로 `decisions.html` 전체 JS 구문 오류 0건 확인.
- 격리 DB 환경 `pytest tests/test_decisions.py -v`: 기존 18건 + 신규 3건 = **총 21건 전원 통과**.
