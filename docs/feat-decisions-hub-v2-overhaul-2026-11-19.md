# Gemini Decisions Hub v2 대규모 고도화 및 모바일 통합 (2026-11-19)

> **작업 일자**: 2026-11-19  
> **요구사항 범위**: 1~13번 전 항목 (모듈별 수정 후 DB 반영, 1건 집중 틴더형 팝업/카드 리뷰, 드롭다운 건수 연동, 100% Undo 복원, 저신뢰 Clean 2차 재확인, 스크롤 무관 전체 완료 축하 이펙트, DB 반영 응답 지연 버그 수정, Flutter 모바일 디시전 허브, 원문 웹페이지 방문 정밀 진단, 고가독성 CJK 라이트·다크·세피아 테마 재설계)

---

## 1. 백엔드 핵심 확장 (`decision_modules.py`, `decision_web_inspector.py`, `routers/decisions.py`)

### 1.1 전 모듈 반영 전 편집(`override`) 및 실제 DB 쓰기 확대
`apply_evaluation_record(db, ev, override=None)` 및 `POST /api/decisions/evaluations/{eval_id}/apply` (`ApplyDecisionRequest`)를 통해 DB 반영 직전 사용자가 수정한 파라미터를 우선 적용합니다.

| 모듈 키 | 지원 `override` 파라미터 & DB 반영 동작 |
| :--- | :--- |
| `ai_review_triage` | `verdict` (`approve_ai` / `reject_reretranslate` / `needs_human`), `edited_translated` (수정문 직접 승인) |
| `semantic_audit` | `target_action` (`ai_review` / `direct_save` / `reretranslate` / `highlight`), `selected_tids`, `edited_paragraphs` (`Translation` 직접 저장 또는 `SentenceHighlight` 마킹) |
| `separator_detect` | `separators` 리스트 편집 → `NovelSeparatorSetting` 반영 |
| `book_tagging` | `tags` 리스트 편집 → `Tag` / `BookTag` 동기화 |
| `illustration_match` | `recommended_pid` (`normalize_after_pid`), `caption` 수정 → `NovelIllustration` 갱신 |
| `reretranslate_routing` | `recommended_model` → `AiReviewQueue.model_used` 실제 DB 반영 + `edited_translated` 직접 저장 지원 |
| `character_disambig` | `action` (`apply_translation` / `add_exception` / `confirm_only`), `edited_translated`, `exception_word` (`character_rules.json` 오탐 예외 등록) |
| `web_ruby_audit` | `edited_translated`, `apply_clean_original` (루비 결합 오염 DB 원문 정제 복원) |
| `web_illustration_scan` | `recommended_pid`, `caption`, `img_url` (원문 `<img>` 다운로드 및 `NovelIllustration` 등록) |
| `web_page_audit` | `action` 및 확인 처리 스냅샷 |

### 1.2 스냅샷 기반 100% Undo (`undo_evaluation_record`)
- DB 반영 직전 원본 상태를 `payload["_undo_snapshot"]`에 직렬화 저장하며 `_serialize_evaluation` 응답에서는 내부 스냅샷을 마스킹하고 `can_undo` / `has_undo_snapshot` 플래그를 노출합니다.
- `POST /api/decisions/evaluations/{eval_id}/undo`는 `Translation` 원문/번역/타임스탬프, `AiReviewQueue.status`/`model_used`/`ai_translated_text`, `NovelSeparatorSetting`, `BookTag`, `NovelIllustration`(생성된 이미지 파일 포함 삭제), `SentenceHighlight`, `character_rules.json` 예외 목록까지 100% 원복하고 `ev.applied = 0` 상태로 되돌립니다.

### 1.3 저신뢰 Clean 추적 및 Pass-2 자동 재확인
- `is_low_confidence_clean(module_key, verdict, confidence, payload)`로 저신뢰 정상/통과 판정(`semantic_audit < 0.70` 또는 `partial_safety_skipped`, `separator_detect < 0.72` 또는 머리말/후기 확률 `>= 0.35`, `ai_review_triage approve_ai < 0.75`)을 식별하고 `_upsert_evaluation`에서 `low_conf_clean=True`와 `near_miss_candidates`(`0.25 <= prob < 0.85`)를 저장합니다.
- `run_decisions_sweep_bg`는 1차 대기열이 모두 소진되면 `run_low_conf_clean_recheck_step`을 1회(Pass-2, `recheck_count = 1` 상한으로 무한 루프 차단) 자동 실행하며, `POST /api/decisions/recheck_low_clean` 수동 실행도 제공합니다.

### 1.4 다면 필터 건수 집계 (`facet_counts`) 및 성능 캐시
- `GET /api/decisions/evaluations`는 `folder_name`, `search`, `max_confidence`, `low_conf_clean_only` 필터와 함께 `facet_counts` (`by_applied`, `by_module`, `by_confidence`, `by_folder`, `folder_total`)를 반환합니다.
- `_count_character_candidates`에 60초 TTL `_CHAR_CAND_CACHE` (`invalidate_overview_cache()` 시 즉시 무효화)를 도입해 `/api/decisions/overview` 응답 지연을 해소했습니다.

### 1.5 원문 웹페이지 방문 정밀 진단 (`decision_web_inspector.py`)
- `fetch_episode_html_for_inspection`, `parse_episode_web_features`, `inspect_original_episode_web`, `run_web_module_step` 및 `POST /api/decisions/web_inspect` 제공 (5대 플랫폼, Alphapolis AJAX·성인 쿠키 포함).
- `.p-novel__body .p-novel__text, .p-novel__text` 선택자로 머리말/후기를 분리해 본문 `<ruby>`(방점 `・`/`丶` 제외) 포함 정확한 `pid` 목록(`ruby_pids`, `ruby_paragraphs`)과 DB `base+rt` 결합 오염(`has_concatenated_in_db`)을 탐지합니다.
- 본문 내장 `<img>` 탐색 및 직전 문단 `after_pid` 매칭(`illustrations_found`), 방점(`emphasis_pids`), 작가 개정 Diff(`revision_diff`), 네이티브 DOM 머리말/후기 경계(`dom_sections`)까지 통합 진단합니다.

---

## 2. 웹 프론트엔드 고도화 (`server/templates/decisions.html`)
- **테마 & CJK 타이포그래피 개편**: 기본 `☀️ 라이트` 테마 + `🌙 다크` / `👁️ 세피아` 전환, `Pretendard` + `Noto Sans JP` + `JetBrains Mono` 조합, `A-`/`A+` 글꼴 크기 조절 지원.
- **1건 집중 검토 카드 & 팝업 (`#evalFocusPopupModal`)**: `applied == 0`(반영 대기) 뷰에서 표 대신 문단 세그먼트(`renderSegmentedParagraphs`) + 단어 단위 Diff(`computeWordDiffHtml`) + 모듈별 인라인 수정 UI + 전체 복사(`regCopy`/`copyByKey`) + `Undo(Z)` + 이전/건너뛰기/확정을 제공합니다.
- **드롭다운 실시간 건수(`(N건)`)**: 모듈·상태·신뢰도·소설 드롭다운(`updateFilterDropdownCounts`)과 팝업 대기열을 실시간 동기화합니다.
- **DB 반영 클릭 응답성 수정 & 전역 축하 오버레이**: 2초 폴링 중 `skipEvals: true`로 활성 카드 DOM 보호, `isApplyingNow` 중복 클릭 락, 스크롤 위치와 무관하게 고정 뷰포트로 재생되는 `#globalCompletionOverlay` 컨페티 효과를 구현했습니다.

---

## 3. 모바일/태블릿 앱 통합 (`mobile_app/`)
- `lib/services/decisions_service.dart`: `/api/decisions/overview`, `/evaluations`, `/run`, `/stop`, `/apply`, `/undo`, `/dismiss`, `/requeue`, `/batch_apply`, `/recheck_low_clean`, `/web_inspect` HTTP 클라이언트 및 `DecisionEvalItem.segmentParagraphs`/`buildFullCopyText` 제공.
- `lib/ui/decisions/decisions_hub_screen.dart`: `집중 검수`(건수 연동 드롭다운·스와이프/버튼 1건 집중 카드·문단 분할·모듈별 편집·Undo·완료 축하 오버레이), `원격 실행`(RPD/RPM/TPM 계측·Auto-Sweep 시작/중지·개별 20/100콜·Pass-2 재확인), `원문 진단`(웹 방문 진단 결과 및 집중 검수 이동) 3탭 구현.
- `lib/ui/review/review_center_screen.dart`: 검수 센터 요약 배너 및 `디시전 허브 스튜디오 (/decisions)` 카드 연동.

---

## 4. 검증 결과
- `.\venv\Scripts\ruff.exe check server/ scripts/ tests/test_decisions.py`: **All checks passed!** (exit 0)
- `.\venv\Scripts\pytest.exe tests/test_decisions.py -v`: **11 passed in 66.73s** (기존 7개 + 신규 4개 전수 통과)
- `node --check` (`decisions.html` `<script>` 추출 검증): **exit code 0**
- `flutter analyze` (`mobile_app/`): **No issues found! (ran in 4.7s)**
- `flutter test` (`mobile_app/`): **+47: All tests passed!** (`test/decisions_hub_test.dart` 포함 전체 통과)
