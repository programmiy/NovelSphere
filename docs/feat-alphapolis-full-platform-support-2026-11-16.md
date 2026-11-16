# 알파폴리스(AlphaPolis) 전체 확장·백엔드 파이프라인 완전 동기화

> **작업 일자**: 2026-11-16  
> **관련 발화**: "카쿠요무, 소설가가되자, 노벨업플러스, 녹턴노벨스는 모든 확장 관련기능이 잘 돌아가는데 알파폴리스는 아무것도 안된걸로알아 위 4개를 포함해서 무슨기능들에 연결되있는지 보고, 알파폴리스도 위 4개와 같은 환경을 쓰게해줘"

---

## 1. 기존 4대 플랫폼(카쿠요무 · 소설가가 되자 · 노벨업플러스 · 녹턴노벨스) 연결 기능 현황

4개 플랫폼은 크롬 확장 프로그램과 FastAPI 백엔드 전반의 **12개 핵심 기능 파이프라인**에 유기적으로 연결되어 동작합니다.

| 구분 | 기능 파이프라인 | 핵심 모듈 및 함수 |
| :---: | :--- | :--- |
| **1** | **크롬 확장 DOM 스크래퍼** | `extension/src/scrapers/*.ts`, `extension/src/content.ts` (`detectNovelTitle`, `extractEpisodeTitle`, `getWorkKey`, `isTocPage`, `prepareContent`, `findNextEpisodeLink`, `findPrevEpisodeLink`, `findTocLink`, `getTocEpisodes`) |
| **2** | **목차(TOC) 상태 배지 & 미번역 퀵 점프 서랍(`N`)** | `extension/src/ui/toc_quick_jump.ts` (`initTocPageFeatures`, `getNovelTocUrl`, `loadRemoteTocEpisodes`) |
| **3** | **적응형 스로틀링 & 연속 번역 세션 카운터** | `extension/src/core/adaptive_throttle.ts` (`getNovelWorkKey`), `server/routers/translation.py` (`/api/translation_session_count`) |
| **4** | **본문 자동 번역 · 호버 제외 위젯 · 단락 점프(`#PID`)** | `extension/src/core/page_translator.ts`, `extension/src/core/dom_applier.ts`, `extension/src/core/row_actions.ts` |
| **5** | **백엔드 목차 임포터 (`POST /api/import-toc`)** | `server/routers/toc_importer.py` (`import_toc`) |
| **6** | **원격 소설 연속 번역 큐 & 신데렐라 모드** | `server/novel_queue.py` (`normalize_overview_url`, `QueueRunner`) |
| **7** | **미분류 소설 보관함 & 스마트 폴더 매칭** | `server/routers/unclassified.py` (`parse_work_metadata`, `fetch_novel_title_from_web`), `server/static/admin/admin-drawer.js`, `server/static/admin.css` |
| **8** | **소설 폴더명 & 구분선 설정 자동 상속 (`GET /api/novel_info`)** | `server/routers/separators.py` (`get_novel_info`), `server/services/translation_recovery.py` (`handle_verbatim_cleanup_items`) |
| **9** | **번역 적용(Apply) 상태 작품 단위 조회** | `server/routers/url_config.py` (`get_apply_status`) |
| **10** | **회차 제목 정제 서비스** | `server/services/chapter_service.py` (`clean_chapter_title`) |
| **11** | **서재 줄거리(Synopsis) 자동 크롤링** | `server/routers/books.py` (`_crawl_and_update_summary_worker`) |
| **12** | **원문 전용 수집기 (`/raw_collector`)** | `server/services/collector_service.py` (`fetch_toc_and_title`, `fetch_episode_paragraphs`) |

---

## 2. 알파폴리스가 아무것도 동작하지 않았던 5가지 핵심 원인

1. **본문(`#novelBody`) 비동기 AJAX 로딩 미대기**: 알파폴리스 에피소드 페이지는 초기 HTML의 `<div id="novelBody">`가 비어 있고, 페이지 로드 후 `POST /novel/episode_body` AJAX 응답으로 본문이 비동기 주입됩니다. 기존 확장은 동기 `prepareContent()`만 1회 실행해 빈 본문을 스캔하고 종료했습니다.
2. **사이트 전면 리뉴얼(Vue + `p-*` BEM 클래스) 셀렉터 불일치**: 기존 스크래퍼와 백엔드가 구형 셀렉터(`.title`, `.novel-title`, `.episode a`, `.next a`)만 참조하여 신형 마크업(`h1.p-content-info__title`, `h2.p-novel-episode__episode-title`, `a.p-novel-episode__navigation-button--next`, `#app-cover-data` JSON, `.p-table-of-contents__episode-link`)을 전혀 인식하지 못했습니다.
3. **목차 배지 형제 DOM 간섭**: 알파폴리스 목차는 모든 `<a class="p-table-of-contents__episode-link">`가 단일 `.p-table-of-contents__episode-wrap` 부모 아래 형제로 나열됩니다. `toc_quick_jump.ts`의 `item.element.parentNode?.querySelector('.lanovel-toc-badge')`가 1화 배지를 감지해 2화 이후 배지가 전부 생성되지 않는 구조적 충돌이 있었습니다.
4. **작품 URL 식별 키(`/novel/{작가ID}/{소설ID}`) 오추출**: 첫 번째 숫자 세그먼트는 작가 ID이고 두 번째가 소설 ID인데, 기존 `getWorkKey`와 `/api/translation_session_count`가 `/novel/(\d+)`만 추출해 작가 단위로 키가 충돌했습니다.
5. **백엔드 7대 연동 파이프라인 미등록 및 단절**: `toc_importer.py`, `novel_queue.py`, `unclassified.py`, `separators.py`, `url_config.py`, `chapter_service.py`, `books.py`에 알파폴리스 처리가 누락되어 있었고, `collector_service.py`도 비동기 `/novel/episode_body` 로딩에 대응하지 못했습니다.

---

## 3. 적용된 변경 사항

### A. 크롬 확장 프로그램 (`extension/`)
- **`extension/src/scrapers/base.ts` & `extension/src/content.ts`**:
  - `PlatformScraper.prepareContent`가 `Promise<void> | void`를 반환하도록 확장하고 `content.ts` 초기화/재시도 루프에서 `await scraper.prepareContent()` 대기 적용.
- **`extension/src/scrapers/alphapolis.ts`**:
  - `#app-cover-data` 및 `.app-episode-bookmark` JSON 파싱과 신형 `p-*` BEM 셀렉터를 결합해 `detectNovelTitle`, `extractEpisodeTitle`, `isTocPage`, `findNextEpisodeLink`, `findPrevEpisodeLink`, `findTocLink`, `getTocEpisodes` 전면 현대화.
  - `getWorkKey`가 `/novel/{작가ID}/{소설ID}`를 추출해 `alphapolis_{작가ID}_{소설ID}` 반환.
  - 비동기 `prepareContent()`에서 `#LoadingEpisode` 해제 및 `#novelBody` 본문 주입을 최대 8초(100ms × 80회) 대기한 뒤 `<br>` 분할로 `<p id="L1">...</p>` 정규화.
- **`extension/src/ui/toc_quick_jump.ts`**:
  - Vue 마운트 대기를 위해 재시도 횟수(최대 10회) 및 DOM 요소 확인 보강.
  - `existingBadge` 검사 시 형제 노드 오염을 차단하고 `.p-table-of-contents__episode-title` 내부에 `[완료 / 미번역 / 제외]` 배지 부착.
- **`extension/src/core/adaptive_throttle.ts`**:
  - `getNovelWorkKey`가 `alphapolis_{작가ID}_{소설ID}`를 반환하도록 개선.

### B. 백엔드 서버 & 프론트엔드 (`server/`)
- **`server/routers/toc_importer.py`**: `/api/import-toc`에 `fetch_all_alphapolis_chapters` 추가 (`#app-cover-data` JSON 우선 + DOM 폴백).
- **`server/novel_queue.py`**: `normalize_overview_url`에 `alphapolis.co.jp/novel/{작가ID}/{소설ID}` 정규화 및 `"alphapolis"` 사이트 지원 추가.
- **`server/routers/unclassified.py` & `server/static/admin/admin-drawer.js` & `server/static/admin.css`**:
  - `parse_work_metadata`에 `alphapolis:{aid}_{nid}` / `Alphapolis` 플랫폼 매핑 추가.
  - `fetch_novel_title_from_web`에 `.p-content-info__title` / `#app-cover-data` 스크래핑 추가 및 관리자 드로어 배지(`.card-platform-badge.alphapolis`) 스타일링 적용.
- **`server/routers/separators.py`, `server/routers/translation.py`, `server/services/translation_recovery.py`, `server/routers/url_config.py`**:
  - `get_novel_info` 시리즈 프리픽스 매칭(`%alphapolis.co.jp/novel/{aid}/{nid}%`) 및 하멜른 추가.
  - `get_translation_session_count`의 `alphapolis_{aid}_{nid}` 및 URL 매칭 정교화.
  - `translation_recovery.py` 미분류 방지 프리픽스 역조회 정규식에 `/novel/\d+/\d+` 포함.
  - `get_apply_status`에 `alphapolis.co.jp/novel/{aid}/{nid}` 및 `www.` 유무 교차 매칭 추가.
- **`server/services/chapter_service.py`**: `clean_chapter_title`에서 알파폴리스 타이틀의 사이트명·장르·소설명 파이프(`|`) 접미사를 제거해 순수 회차 제목 추출.
- **`server/routers/books.py`**: `_crawl_and_update_summary_worker`에 알파폴리스 작품 목차 URL 정규화 및 `.p-content-info__abstract` 줄거리 원문 추출 추가.
- **`server/services/collector_service.py`**: `_parse_alphapolis_toc`의 `#app-cover-data` 파싱 및 `fetch_episode_paragraphs`의 알파폴리스 전용 세션 + `POST /novel/episode_body` 비동기 본문 수집(`_extract_alphapolis_ajax_body`, `_split_br_html_to_paragraphs`) 구현.

---

## 4. 검증 내역

1. **확장 프로그램 (`cd extension`)**:
   - `npm run typecheck` (`tsc --noEmit`): 0 에러 통과.
   - `npm test` (`node --experimental-strip-types --test tests/core.test.ts`): 신규 알파폴리스 테스트 2건 포함 총 29건 전체 통과.
   - `npm run build`: `content.js` (302.7kb), `background.js` (24.6kb) 정상 번들링 완료.
   - Biome Lint: 수정된 확장 TS 파일 6종 0 에러.
2. **백엔드 (`venv`)**:
   - `ruff check server/ scripts/ tests/test_alphapolis_support.py`: 0 에러 통과.
   - `pytest tests/test_corpus_ai_service.py tests/test_character_fixer.py tests/test_sync_router.py tests/test_unclassified.py tests/test_dictionary_service.py tests/test_alphapolis_support.py tests/test_novel_queue.py tests/test_novelup_integration.py tests/test_raw_collector.py tests/test_separators.py tests/test_verbatim_cleanup.py -q`: **110건 전체 통과**.
