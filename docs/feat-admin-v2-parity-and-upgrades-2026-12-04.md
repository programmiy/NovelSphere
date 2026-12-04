# Admin V2(`/v2`) 레거시 패리티 해소 및 V2 특화 6대 기능 구현 (2026-12-04)

## 1. 작업 개요
- 기존 V1 관리자 콘솔(`/admin`) 대비 Admin V2(`/v2`, Svelte 5 + TypeScript + Vite)의 기능적 공백(레거시 패리티)을 해소하고, 바뀐 Cyber HUD 레이아웃에 맞춘 V2 특화 6대 기능(#1, #3, #4, #5, #6, #7 — 추천 #2 제외)을 구현했다.
- 모든 백엔드/프론트엔드 변경 후 `npm run check`(0 errors / 0 warnings), `npm test`(20 tests passed), `npm run build`(`server/static/v2/`), 격리 DB `pytest`(30 passed)를 모두 통과했다.

---

## 2. 백엔드 신규 API (`server/`)
1. **`server/routers/translation.py`**
   - `GET /translations/excluded_list`: `ExcludedSentence` 영구 제외 문장 목록을 `TranslationTrash` 및 `Translation` 메타데이터와 결합해 페이징(`limit`/`offset`)·작품(`folder`)·키워드(`search`) 필터로 조회 (`has_trash_backup` 포함).
   - `POST /translations/excluded/restore_by_ids` (`RestoreExcludedByIdsRequest`): 선택된 제외 ID 목록의 `ExcludedSentence` 레코드를 제거하고, 백업된 `TranslationTrash` 데이터가 있으면 원본 `timestamp`를 보존하고 `updated_at`만 갱신한 채 `Translation`으로 복원(부분 복원 시 `invalidate_quota_cache()` 호출).
2. **`server/routers/separators.py`**
   - `POST /api/separators` 응답에 `retro_batch_id` 추가.
   - `GET /api/separators/retro_batches`: `sep_auto_%` 구분선 소급 제외 배치 목록(작품, 회차·단락 수, 샘플, 실행 시각) 최신순 조회.
   - `POST /api/separators/retro_undo` (`SeparatorRetroUndoRequest`): 소급 배치 단위로 제외/휴지통 문단을 일괄 복원(`undo_separator_retroactive_batch`).
3. **`tests/test_admin_v2_endpoints.py`**: 격리 테스트 DB(`tests/conftest.py`)에서 위 4개 엔드포인트 검증.

---

## 3. 레거시 패리티 해소 내역 (Admin V1 → Admin V2)

### A. 번역 브라우저 · 검색 · 편집 (`frontend/src/components/translations/`, `FindReplaceModal.svelte`)
- **검색 UX**: 검색 시 작품 폴더 강제 전개를 유지(접힘)하고 네온 일치 램프(`.novel-match-lamp`, `일치 N단락 (M화)`) 표시; `Enter`/`Shift+Enter`로 일반 서재↔검열 서재 구분 없이 일치 작품을 순환 점프하며 일반/검열 서재 탭에 일치 작품 수 배지 표시. 회차 목록에도 건수 강조(`N건`) 적용.
- **루비 & 검색어 하이라이트 (`src/lib/ruby.ts`)**: `renderHighlightedRubyHtml(text, query)`로 HTML 태그 및 `<rt>`/`<rp>` 내부를 제외한 본문 텍스트에만 `<mark class="search-mark">` 하이라이트 적용. 원문(`col-original`)에도 루비 상단 렌더링 + 드래그 선택 유사 검색(`onmouseup`) 적용.
- **이상번역 워크플로우**: `ParagraphRow`에 `untranslated_keywords` 클릭 칩(`🔍 {kw}`) 추가 → `appStore.openFindReplace(folder, kw)` 자동 프리필; `EpisodeEditorPane` 이상번역 툴바 및 `BulkActionBar`에 `[🛡️ 이상 제외]` (`whitelistAbnormalItems`), `[📦 원문 정리 이동]` (`moveToCleanup`) 추가.
- **SimilarDock**: 열린 편집창이 있을 때 `[✨ 편집창 적용]` 버튼으로 원클릭 덮어쓰기(`activeEditItemId` / `pendingApplyText`).
- **폴더 관리·다중 선택**: `NovelExplorerPane` 폴더별 `[전체 단락 선택]`(`selectFolderAll`) 및 3지선다 폴더 삭제(`confirmStore.choose`: 미분류 이동 `unclassify` vs 폴더+번역 영구 삭제 `delete_all` vs 취소); `BulkActionBar`에 `__no_folder__` 미분류 이동 추가 및 `getSelectedItems()`로 회차 간 다중 선택 유지(원문 복사·찾아바꾸기 포함); `FindReplaceModal` 실행 시 `translationsStore` + `unclassifiedStore` 동시 로컬 동기화.

### B. 셸 · 딥링크 · 텔레메트리 · 앱 배포 (`components/shell/`, `modals/`, `router.svelte.ts`)
- **딥링크 (`router.svelte.ts`, `App.svelte`)**: `?folder=`, `?search=`, `?open_stats=1|decisions`, `?tab=...`, `?restore_tab=...` URL 쿼리 파라미터 초기 소비 및 뷰/검색 자동 진입.
- **자동 실행 스위치 (`CyberRail.svelte`)**: 읽기 전용 배지를 클릭 가능한 `role="switch"` 토글(`appStore.toggleAutoStart`)로 교체.
- **실시간 HUD (`TelemetryHud.svelte`)**: 문단당 `평균` 글자 수 칩 추가, RPD 쿼터 리셋 시각(`quota_reset_hour`) 툴팁·팝오버 푸터 표기, 활성 번역 작업 칩 클릭 시 진행률·RPM 상세 인라인 팝오버 표시.
- **앱 릴리즈 (`AppReleaseModal.svelte`)**: `file_name`, 파일 크기(bytes/MB), `updated_at` 표시, `/download` 및 `/api/app/download` 링크 제공, APK 드래그앤드롭 업로드 존 구현.
- **복원 센터 공통 (`RestoreView.svelte`)**: `reason_category` 한국어 레이블 매핑, 휴지통 다중 체크박스 선택+일괄 복원, 복원 후 `translationsStore.loadTreeSummary()`·`appStore.refreshTelemetry()` 동기화, SSE(`sseEventSeq`)·창 포커스 자동 새로고침.

### C. 통계 & 심층 분석 전면 복원 (`AnalyticsView.svelte`, `EChart.svelte`)
- `EChart.svelte`에 `MarkAreaComponent`, `MarkPointComponent` 등록 및 `onAxisHover` 크로스헤어 인덱스 콜백 추가.
- **Activity 탭**: 5 KPI + 확정 실측 RPD 4카드 덱(`/rpd` 링크), `180d`/누적 합계/회차 밀도(`density`: `avg_chars_per_ep`) 지원, Throughput 4 KPI + 24h Throughput EChart 추가.
- **확대 트렌드 `<dialog>`**: 차트 타입(`Area`/`Bar`/`Spline`/`Step`), `AVG 선`·`Peak 점`·`주말 밴드` 토글, `onAxisHover` 연동 크로스헤어 인스펙터 HUD 바 구현.
- **Quality 탭**: `GRADE S+/A/B` 배지, JP→KR 팽창률 스펙트럼 바, 4대 AI 정제 지표, 클릭 가능한 품질 위생 4대 바로가기(이상번역·원문정리·미분류·휴지통) 구현.
- **Novels 탭**: Top-5 집중도 스펙트럼, 4개 규모 티어 카드, `avg_paragraphs_per_ep`·`density_badge`·`[📂 브라우저]` 점프, 드릴다운 `min_episode`/`max_episode` 칩 및 적용/미적용 색상 구분+평균선 차트.
- **Scale & Performance 탭**: 3단계 독서 속도, 물리 책장·일일/주말 정주행 루틴, 24h 분당 속도 곡선(CPM) EChart·엔진 감사 카드.
- **Decisions 탭**: `quota.py` 실제 응답 키(`calls`, `hits_count`, `eval_total`, `eval_applied` 등) 정렬, 8 KPI, 기간/지표 셀렉터, Decisions CSV 내보내기, `/decisions?open_stats=1` 링크, 확장 모듈 테이블, `daily_history` 일자별 이력 테이블 추가.

---

## 4. 신규 V2 특화 6대 기능 요약 (#2 제외)
1. **#1 인라인 검색/가상 미니맵/연속 편집**: `EpisodeEditorPane` 일치 단락 필터 토글 + `prev/next` 점프 + 우측 가상 스크롤 미니맵 틱; `Ctrl+Shift+Enter` 저장 후 다음 단락 자동 편집, `Alt+↑/↓` 회차 이동, 전역 `Ctrl+Z` 세션 되돌리기.
2. **#3 작품 통합 설정 Drawer & 인라인 삽화**: `BookSettingsDrawer.svelte` 네이티브 `<dialog>` 드로어(구분선+소급 제외+즉시 배치 undo / 연재 워처+즉시확인+검열·검수·숨김 토글 / EPUB 3.0 / 삽화 갤러리) 및 `ParagraphRow` 인라인 삽화 썸네일+라이트박스.
3. **#4 `CommandPalette` 파워 커맨드**: 80개 작품 상한 해제, `#<pid>` 단락 점프, `? <term>` 디바운스 No-AI 코퍼스/사전 조회(`/api/dictionary/lookup`), `> epub` / `> sep` 즉시 서랍 진입, 모바일/태블릿 Handoff(`/api/remote/handoff`) 실행.
4. **#5 엔진 분리(`Gemini` vs `hdTrans` 0-RPD) + 인라인 Diff + Undo**: `ParagraphRow`, `BulkActionBar`, `UnclassifiedView` 전체에 `hdTrans` 재번역 추가; `src/lib/diff.ts`(`computeInlineDiff`) 기반 수정 전후 토큰 Diff 토글 및 단건/세션 Undo(`lastDiffMap`, `undoStack`).
5. **#6 `RestoreView` 제4탭(`제외 · 구분자 소급`)**: `RetroBatch` 배치 단위 되돌리기 + `ExcludedSentence` 검색·페이징·일괄 복원.
6. **#7 `HighlightsView` 완결형 검수**: 작품 필터 칩, 앞뒤 `±2` 문맥 인라인 펼치기, AI/`hdTrans` 초안 재번역(즉시 저장 전 검토), 편집 없이 해결, 삭제, 원문 링크 통합.

- *Modern Web Guidance*: 모든 모달/드로어는 네이티브 `<dialog>`의 Top Layer에서 `closedby="any"`, `transition-behavior: allow-discrete`, `overlay`, `@starting-style` 및 중복 ARIA 역할 제거/`autofocus` 안전 닫기 규칙을 따르도록 설계했다.
