# LANOVEL Admin V2 통합 콘솔 프론트엔드 구축 (Svelte 5 + TypeScript + Vite)

> **작업 일자**: 2026-11-28  
> **전략**: Strangler Fig 병행 구축 (`/admin` V1 무손상 유지, `/v2` SPA 병행 서빙)  
> **스택**: Svelte 5 (Runes) + TypeScript + Vite + `@tanstack/svelte-virtual` + Apache ECharts + 시맨틱 CSS 레이어(`@layer`)

---

## 1. 최종 설계 합의 요약

- **범위 (M1)**: 공통 Cyber HUD 통합 셸 구축 및 기존 `/admin` 기능 100% 패리티 달성. 하위 콘솔(`/rpd`, `/decisions`, `/db_editor`, `/ai_review`, `/special_batch`, `/ai_reretranslate`)은 좌측 사이버 레일에서 즉시 연결하며 M2+에서 순차 흡수(서재 `/`·뷰어 `/viewer` 스팀펑크 영역은 별도 유지).
- **디자인 컨셉 (Refined Cyber HUD + FX 토글)**: Deep Space Obsidian 다크 / Crystal Hologram 라이트 듀얼 테마, 네온 사이안(`#00f2fe`)·앰버(`#f59e0b`)·퍼플(`#a855f7`)·에메랄드(`#10b981`) 팔레트, `Pretendard` + `Orbitron` + `Rajdhani` + `JetBrains Mono` 타이포 및 챔퍼 감성을 계승하고, 과잉 글로우·상시 블러·중첩 카드를 정제. FX 레벨(`full` | `balanced` | `minimal`) 및 지연 초기화(Lazy) 오디오·배경음 제어 지원.
- **레이아웃 & IA**:
  - 접이식 좌측 사이버 레일(`CyberRail.svelte`) + 슬림 상단 텔레메트리 HUD(`TelemetryHud.svelte`) + `Ctrl+K` 커맨드 팔레트(`CommandPalette.svelte`).
  - 대형 워크플로우 4종(`통계 & 품질 분석`, `미분류 보관함`, `알림·복원 센터`, `태블릿 마킹`)을 풀페이지 라우트로 승격해 모달 중첩과 스크롤 피로 해소.
  - 번역 데이터 브라우저(`TranslationsView.svelte`)는 **2단 Master-Detail** + **`@tanstack/svelte-virtual` 가상 스크롤** + 루비 상단 렌더링 + `<textarea>` 인라인 편집(`Ctrl+Enter` 저장)으로 재구성.
- **백엔드 연동**: 기존 FastAPI API 100% 재사용 + `server/routers/ui.py`에 `/v2` 및 `/v2/{full_path:path}` SPA 서빙 라우트 추가 + SSE `/api/notifications/stream` 실시간 HUD 연동.

---

## 2. 주요 구현 파일

| 구분 | 경로 | 핵심 역할 |
| :--- | :--- | :--- |
| **빌드·설정** | `frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `index.html` | Svelte 5 + Vite 정적 번들러(`../server/static/v2`), `/api` 프록시, `color-scheme` FOUC 방지 |
| **디자인·FX** | `frontend/src/styles/{layers,tokens,components}.css`<br>`frontend/src/lib/fx/{theme.svelte.ts,sound.ts,ParticleCanvas.svelte,DotMatrixLoader.svelte}` | `@layer` 기반 `light-dark()` 시맨틱 토큰, 6대 루비/방점, 지연 오디오 풀, `contentvisibilityautostatechange` 기반 rAF 정지 파티클 |
| **유틸·다이얼로그** | `frontend/src/lib/{api.ts,ruby.ts,dialog.ts,router.svelte.ts,toast.svelte.ts,confirm.svelte.ts,paragraphHandlers.ts,unclassifiedUtils.ts}` | 타입 안전 API 래퍼, 6대 루비·방점 XSS 안전 파서, 네이티브 `<dialog>` 액션(`closedby` 폴백 & `returnValue` 리셋), History 라우터, `ParagraphRow` 핸들러 인터페이스, 미분류 정렬/표시제목/플랫폼 톤 유틸 |
| **상태 스토어** | `frontend/src/stores/{app.svelte.ts,translations.svelte.ts,unclassified.svelte.ts}` | SSE `/api/notifications/stream`·배지·모달 상태, 3-Tier 트리/캐시·이상번역·원문정리·선택·유사문장 독 상태, 미분류 소설·회차·단락 캐시 및 일괄/개별 CRUD 동기화 스토어 |
| **셸 & 모달** | `frontend/src/components/shell/{CyberRail,TelemetryHud,ToastHost}.svelte`<br>`frontend/src/components/modals/{CommandPalette,FindReplaceModal,AppReleaseModal,ConfirmDialog}.svelte` | 접이식 레일, 54px 상단 HUD, `Ctrl+K` 팔레트, 정규식 찾아바꾸기, APK XHR 진행률 업로드/릴리즈 관리 |
| **번역 브라우저** | `frontend/src/views/TranslationsView.svelte`<br>`frontend/src/components/translations/{NovelExplorerPane,EpisodeEditorPane,ParagraphRow,BulkActionBar,SimilarDock}.svelte` | 2단 탐색기(일반/검열 분리·FTS5 검색·모드 탭), `@tanstack/svelte-virtual` 단락 편집기(`handlers` 주입 지원), 벌크 독, 유사 번역 추천 독 |
| **승격 워크스페이스** | `frontend/src/views/{AnalyticsView,UnclassifiedView,RestoreView,HighlightsView}.svelte`<br>`frontend/src/components/charts/EChart.svelte` | ECharts 5탭 번역 통계 + Decisions 통계 스위처 + 트렌드 확대 `<dialog>`, 미분류 2단 회차·가상 스크롤 편집·예약/자동매칭·벌크/유사독 통합 뷰, 알림/휴지통/예외 3탭, 태블릿 마킹 점프 |
| **서버·테스트** | `server/routers/ui.py` (`_serve_v2_spa`, `/v2`, `/v2/{full_path:path}`)<br>`server/static/v2/`<br>`frontend/src/lib/__tests__/{ruby,theme,unclassified}.test.ts`<br>`tests/test_v2_ui_route.py` | SPA 서빙 + V1 무손상 유지 검증, 루비/다크모드/미분류/라우트 테스트 |

---

## 3. M1 기능 패리티 & M2+ 후속 흡수 로드맵

- **M1 완료**: 번역 브라우저(3모드·검색·일반/검열·폴더 생성/이름변경·회차 제목/적용 토글·인라인 편집/저장/재번역/원문복사/제외/삭제/일괄이동/찾아바꾸기/유사번역 독), 통계 5탭(+Decisions 스위처·차트 확대·PNG/CSV·작품 드릴다운), 미분류 보관함, 알림·복원 센터(알림/휴지통/예외), 태블릿 마킹(인라인 수정·해결·본문 행 점프), 앱 릴리즈 관리.
- **M2+ 후속 흡수 순서**: `/rpd` → `/decisions` → `/db_editor` → `/ai_review` → `/special_batch` → `/ai_reretranslate` 순으로 V2 셸 내부 뷰로 흡수한 뒤, 전 기능 안정화 후 `/admin` 컷오버 여부 결정.
