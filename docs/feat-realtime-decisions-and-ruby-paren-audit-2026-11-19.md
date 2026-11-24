# 실시간 번역 Gemini Decisions API 통합 & 일반 괄호·루비(`｜단어《루비》`) 구분 / 레거시 전수 재스캔 (2026-11-19)

## 1. 작업 배경 및 승인 범위
1. **실시간 번역 파이프라인 Decisions API 연동(승인 항목만 구현)**:
   - **1차 #1**: 번역 직전 `머리말·후기 구분선` 실시간 자동 감지 및 `novel_separator_settings` 자동 저장
   - **1차 #4**: 회차 번역 완료 직후 백그라운드 비동기 감사(`semantic_audit` + `ruby_paren_audit`, 번역 속도 지연 0)
   - **2차 A-5**: 회차 번역 완료 직후 내장 삽화(`web_illustration_scan`) & `<ruby>` 루비(`web_ruby_audit`) 즉시 처리 및 고신뢰 자동 DB 반영
   - **2차 B-8**: 비본문 회차(휴재 공지·단행본 홍보·Q&A 전용 화) 사전 스킵 및 사이드바 ON/OFF 토글(`#sidebar-decision-bar`)
   - **2차 B-9**: 구분선 없는 본문 중간·말미 홍보/외부 링크/잡문단 사전 제외
   - *(제외 유지: 1차 #2/#3, 2차 A-6/A-7, C-10/C-11 미구현)*
2. **일반 괄호 vs 루비용 괄호 원천 분리**:
   - `<rp>(</rp>` 추출 또는 `<rp>` 누락으로 `漢字(かんじ)`(설명용 일반 소괄호와 혼재)나 `漢字かんじ`(결합 오염)가 발생하던 문제를 해소하기 위해 원문 수집·확장 스크래핑·웹 인스펙터·프롬프트 단계부터 **`｜원문《루비》`** 표기 체계를 표준화.
   - 뷰어 파서(`viewer.js`, `novel_ruby_text.dart`)에 `isLikelyNonRubyAnglePrefix` 가드를 추가해 조사 뒤/장문/단독 `《...》` 오탐 방지.
3. **기존 루비 판정 안전 리셋 & 전 번역문 괄호·루비 스캔(`ruby_paren_audit`)**:
   - 기존 DB 내 `web_ruby_audit` 판정 11건을 안전 원복 후 재스캔할 수 있는 `reset_module_evaluations` API(`POST /api/decisions/modules/{module_key}/reset`) 및 UI `🔄 초기화` 버튼 구현.
   - `web_ruby_audit`의 300개 URL 상한을 제거하고, 검열 서재 제외 전 번역문의 일반 괄호(`(...)`/`（...）`) 및 레거시 화살괄호(`《...》`) 부착 후보를 전수 스캔해 일반 설명 괄호 유지 vs `｜단어《루비》` 전환을 판별하는 8번째 코어 모듈 **`ruby_paren_audit`** 신설.

---

## 2. 주요 변경 파일 및 구현 상세

### A. 실시간 Decisions API (`server/services/translator_realtime_decisions.py`, `server/routers/decisions.py`)
- **`run_realtime_precheck` (`POST /api/decisions/realtime/precheck`)**:
  - 단일 Decisions API 호출로 **B-8**(`is_non_story_episode`: 대사가 많은 본편 회차는 `0.92` 상향 임계치 적용), **#1**(`preface_sep`/`afterword_sep` 감지 후 `_save_auto_detected_separators` 저장 및 `_compute_boundary_pids` 계산 — 단문 회차 6문단 이상에서도 상·하단 구분선 구간이 겹쳐 누락되지 않도록 `max_top` 및 `bot_start` 보정), **B-9**(`_select_inline_noise_candidates` 홍보/링크 잡문단 제외) 통합 판정.
  - `ManualTranslationNovel` 검열 서재 자동 제외, 남은 RPD 0 또는 `tpm_60s >= 45,000` / API 오류 / 타임아웃(`12s`) 시 즉시 **fail-open**으로 번역 차단 없음.
- **`run_realtime_postcheck_sync` / `spawn_realtime_postcheck_thread` (`POST /api/decisions/realtime/postcheck`)**:
  - 번역 완료 직후 비동기 데몬 스레드로 **#4**(`audit_single_episode_semantic` + 동일 URL 대상 `ruby_paren_audit`) 및 **#A-5**(`inspect_original_episode_web` — 브라우저 DOM HTML 스냅샷 활용, `story_illustration`/`web_ruby_audit` `confidence >= 0.85` 시 `apply_evaluation_record` 자동 반영) 실행.

### B. 일반 괄호 vs `｜단어《루비》` 분리 및 전 번역문 감사
- **확장 (`extension/src/core/filters.ts`, `row_actions.ts`, `page_translator.ts`)**:
  - `extractRubyMarkedTextFromHtml` / `extractParagraphTextWithRuby`: `<ruby>漢字<rp>(</rp><rt>かんじ</rt><rp>)</rp></ruby>` → `｜漢字《かんじ》`, 방점 `<rt>・</rt>` → `글(・)`, 기존 일반 소괄호 `(설명)` 보존(`&lt;` 등 HTML 엔티티는 글로벌 구분선 매칭과 일치하도록 유지).
  - `stripRubyPipeSyntax`: `｜` 없는 레거시 텍스트·제외 비교용 헬퍼.
- **확장 사이드바 & 번역 루프 (`extension/src/ui/sidebar.ts`, `content.css`, `state.ts`, `queue_session.ts`, `page_translator.ts`)**:
  - `#sidebar-decision-bar`에 **`🤖 AI 실시간 보조`**(`enableRealtimeDecisions`) 및 **`⏭️ 공지 화 스킵`**(`enableSkipNonStoryEpisode`) 토글 추가(`chrome.storage.local` 영속화 + `loadTurboModeState` 동기화).
  - B-8 비본문 회차 스킵 시 `onNonStoryEpisodeSkipped`로 원격 연속 큐 자동 진행/종료.
- **원문 수집기 (`server/services/collector_service.py`)**:
  - `_extract_node_text_with_ruby` 추가 및 `_split_br_html_to_paragraphs`, `fetch_episode_paragraphs` 전 경로 적용(BeautifulSoup 베어 HTML 프래그먼트 잘림 방지를 위해 루트 `BeautifulSoup` 직접 순회).
- **번역 프롬프트 (`server/services/translation_engine.py`)**:
  - `TRANSLATION_SYSTEM_INSTRUCTION` 4항에 `｜base《reading》` 루비 구문과 일반 설명 소괄호 `(...)`를 혼동하지 않도록 명시.
- **웹 인스펙터 (`server/services/decision_web_inspector.py`)**:
  - `_extract_ruby_and_emphasis_from_node`가 `ruby_marked_text`(`｜base《rt》`)를 별도 생성해 `web_ruby_audit` 기본 교정안으로 제공(`apply_evaluation_record`에 반영).
  - `parse_episode_web_features`가 `has_paren_ruby_in_db` 검출; `run_web_module_step` `.limit(300)` 제거.
- **8번째 코어 모듈 & 안전 리셋 (`server/services/decision_modules.py`, `server/templates/decisions.html`)**:
  - `ruby_paren_audit` 모듈 등록(`_RUBY_PAREN_CACHE` 60s TTL, `audit_ruby_paren_rows`, `_step_ruby_paren_audit`, `apply_evaluation_record`/`undo_evaluation_record`, `decisions.html` 전용 검수 카드/Diff/Override UI).
  - `reset_module_evaluations(db, module_key, undo_applied=True)`: `_undo_snapshot` 기준 DB 변경분을 먼저 원복한 뒤 해당 모듈 `DecisionEvaluation` 레코드를 안전 삭제(UI 모듈 카드 `🔄 초기화` 버튼 연동).
- **뷰어 가드 (`server/static/viewer.js`, `mobile_app/lib/ui/viewer/novel_ruby_text.dart`)**:
  - `isLikelyNonRubyAnglePrefix` 추가로 파이프 없는 한국어 조사 뒤·14자 초과 `《...》` 일반 화살괄호 오탐 차단.
