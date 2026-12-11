# Gemini Nano Banana 3 기반 `novel-illustration` 스킬 재구축 및 삽화 등록 (2026-12-12)

## 1. 작업 배경
- `2026-12-10` (`9104970`)에 제거된 로컬 `Qwen-Image-2.1`/`ComfyUI` 기반 `.agents/skills/novel-illustration/` 스킬을 **Gemini Nano Banana 3 (`gemini-nano-banana-3`) Developer API REST (`generateContent`)** 기반으로 재구축했습니다.
- 기존 백엔드·DB·웹/모바일 인라인 삽화 인프라(`server/routers/illustrations.py`, `server/services/illustration_service.py`) 및 기존 등록 삽화 6건(`술 선배 동거 러브코미디`)은 그대로 유지했습니다.

---

## 2. 추가 파일 및 주요 설계

| 경로 | 역할 및 주요 변경 |
| :--- | :--- |
| `.agents/skills/novel-illustration/SKILL.md` | Nano Banana 3 런북 (`env-check` → 읽기 전용 본문 조회 → 캐릭터 앵커 저장 → `generate` / `--dry-run` → `read_file` 검수 → `register-illustration`), 유료 API 확인, 학원/미성년 안전 가드레일, 무료 티어 `HTTP 429 (limit: 0)` 대응 절차 |
| `.agents/skills/novel-illustration/references/prompt_presets.md` | Nano Banana 3용 5블록 서술형 영어 프롬프트 구조, `16:9` 와이드 컷 구도 팁, 비율 프리셋 8종(`illust`/`wide`/`tall`/`classic`/`square`/`vertical`/`cinematic`/`cover`), 해상도 등급(`1K`~`8K`) 및 참고 이미지 단가 |
| `.agents/skills/novel-illustration/scripts/novel_scene_helper.py` | 표준 라이브러리 `urllib` + Pillow 기반 CLI(추가 SDK 의존성 없음). `open_readonly_db`(`?mode=ro` + `PRAGMA query_only = ON`), `list_books`, `list_chapters`(`novel_illustrations` 회차별 건수 집계 포함, 미존재 스키마 호환), `extract_scene`(`p`/`L` 숫자 PID 정렬), `env-check`(API 키 비노출, 모델 메타·LANOVEL 서버 점검), `generate`(`generateContent` REST, 최대 14장 멀티 레퍼런스 `inlineData`, 캐릭터 앵커/`ref_images` 병합, `--avoid`/`--negative` 자연어 `Avoid including:` 병합, `--thinking-level`, `--dry-run`, `PIL.Image.verify()`, `.meta.json` 사이드카, 안전 필터 및 무료 티어 `HTTP 429 limit: 0` 한국어 안내), `character-save`/`character-list`, `register-illustration` |
| `tests/test_novel_illustration_helper.py` | 격리 임시 SQLite DB 및 HTTP 모킹 기반 단위 테스트 9건 (읽기 전용 조회·PID 숫자 정렬·쓰기 차단·캐릭터 병합·프롬프트/페이로드 검증·`dry-run` 및 정상 생성·안전 필터 차단·무료 티어 `429 limit: 0`·`env-check` 키 비노출·루프백/원격 등록 페이로드) |

### 저장 경로 (`.gitignore` 제외)
- 드래프트 이미지·`.meta.json`: `server/data/illustrations/_drafts/<book_slug>/`
- 캐릭터 외형 시트 레지스트리: `server/data/illustrations/characters_registry.json` (`book_dir_slug`는 `server/services/illustration_service.py`와 동일한 `b_{sha1[:12]}` 규칙)

---

## 3. 실작품 삽화 제작 및 등록 결과
- **대상 작품**: `전교 1등 완벽녀와의 비밀 동거 생활 ~사고 때문이라기엔 그녀의 헌신이 너무 무겁다~` (`197화`, 초반 회차 읽기 전용 스캔 후 `16:9` 후보 5곳 제시 → 1번 채택)
- **Nano Banana 3 API 호출 확인**: `GET /v1beta/models/gemini-nano-banana-3`는 정상 조회(`generateContent`, `thinking=true`)되었으나, 현재 `.env`의 `GEMINI_API_KEY`가 **무료 티어(Free Tier)**라 실제 생성 시 `HTTP 429 (generate_content_free_tier_requests, limit: 0)`가 반환됨.
- **사용자 승인 폴백 생성 및 등록**:
  - 생성기: Antigravity 내장 `image-generator` (향후 유료 API 키/결제 연동 시 `novel_scene_helper.py generate`로 `2K`/`4K` 직접 생성 가능)
  - 등록 ID: **`id=7`** (`POST http://127.0.0.1:8001/api/illustrations`, 총 등록 삽화 6건 → 7건)
  - 삽입 위치: **제3화 `第3話　見覚えのある制服`** (`https://kakuyomu.jp/works/822139838367619769/episodes/822139838368850635`), **`after_pid: p64`**
  - 캡션: `사고 후 눈을 뜬 심야의 병실, 울다 지친 쿠죠 아오이 (3화)`
  - 저장 정본: `server/data/illustrations/b_e1e27a439c3e/illu_1797007086_6466b839.jpg` (`1344×756`, `16:9` JPEG, 513,190 bytes)
  - 캐릭터 외형 시트: `쿠죠 아오이`(위 저장 정본을 `ref_images`에 연결) · `미나즈키 소우` 저장 완료

---

## 4. 검증 결과
- `pytest tests/test_novel_illustration_helper.py -v`: **9 passed** (`0 failed`)
- `ruff check .agents/skills/novel-illustration/scripts/novel_scene_helper.py tests/test_novel_illustration_helper.py`: **All checks passed** (`0 errors`)
- `novel_scene_helper.py env-check`: `gemini-nano-banana-3` 메타 조회 정상, `http://127.0.0.1:8001/api/illustrations` 정상
- 등록 검증: `GET /api/illustrations` 총 7건, `GET /api/illustrations/7/image` → `200 OK` (`image/jpeg`, 513,190 bytes)
