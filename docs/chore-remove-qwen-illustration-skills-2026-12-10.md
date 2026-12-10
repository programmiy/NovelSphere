# 로컬 이미지 생성 모델(`Qwen-Image-2.1` / `ComfyUI`) 연동 스킬·테스트 제거 및 기존 삽화 보존 (2026-12-10)

## 1. 작업 배경 및 원칙
- 로컬 이미지 생성 모델(`C:\qwen loRa`, `Qwen-Image-2.1 Q4` + `ComfyUI 127.0.0.1:8188`)이 삭제됨에 따라, LANOVEL 프로젝트 내부에 남아 있던 해당 모델 전용 워크스페이스 스킬·헬퍼·단위 테스트·활성 참조 문서를 제거했습니다.
- **기존 삽화 및 인라인 삽화 기능은 100% 보존**: 이미 등록된 이미지 파일·DB 레코드와 웹/모바일/EPUB 본문 삽화 서빙·관리·동기화 기능은 일절 수정하지 않았습니다.

---

## 2. 제거 및 아카이브 내역

| 구분 | 대상 경로 | 처리 |
| :--- | :--- | :--- |
| **장면 삽화 생성 스킬** | `.agents/skills/novel-illustration/` (`SKILL.md`, `references/prompt_presets.md`, `scripts/novel_scene_helper.py`, `__pycache__`) | 삭제 |
| **단행본 표지 생성 스킬** | `.agents/skills/novel-cover/` (`SKILL.md`, `references/cover_design_presets.md`, `scripts/novel_cover_helper.py`, `__pycache__`) | 삭제 |
| **전용 헬퍼 단위 테스트** | `tests/test_novel_illustration_helper.py`, `tests/test_novel_cover_helper.py` | 삭제 |
| **스킬 관련 기능 문서** | `docs/feat-novel-illustration-skill-2026-11-13.md`<br>`docs/feat-novel-cover-skill-2026-11-13.md`<br>`docs/feat-novel-character-anchor-registry-2026-11-14.md`<br>`docs/feat-novel-cover-preset-and-character-sync-2026-11-14.md` | `docs/archive/`로 이동 보관 (`git mv`) |
| **레퍼런스 · 매핑 사전** | [codebase-functional-reference-2026-12-10.md](./codebase-functional-reference-2026-12-10.md)<br>[intent-routing-dictionary.md](./reference/intent-routing-dictionary.md) | 삭제된 스킬 참조 제거 (`2026-12-08-2`는 `docs/archive/reference/`로 이동) |

---

## 3. 보존 확인 (기존 삽화 및 관련 인프라)
- **백엔드·API·DB 모델**: `server/routers/illustrations.py`, `server/services/illustration_service.py`, `server/models.py` (`NovelIllustration`), `server/database.py`, `server/routers/books.py`, `server/routers/sync.py`, `server/routers/decisions.py`, `tests/test_illustrations.py`
- **웹·모바일 뷰어/관리 UI**: `server/templates/{library,library_mobile,viewer}.html`, `server/static/{library,library_mobile,viewer}.{js,css}`, `frontend/` Admin V2(`BookSettingsDrawer`), `mobile_app/` Flutter 인라인 삽화 뷰어·캐시·동기화
- **기존 등록 삽화 데이터**: `server/translations.db` (`novel_illustrations` 6건) 및 `server/data/illustrations/b_0cd6c76eba80/` PNG 파일 6건 무변경 보존

---

## 4. 검증 결과
- `pytest tests/test_sync_router.py tests/test_folder_delete.py tests/test_db_safety_guards.py tests/test_app_release.py -q`: **28 passed** (`0 failed`)
- `pytest tests/test_illustrations.py -v`: **2 passed, 1 failed** (`test_web_ui_templates_expose_illustration_elements` — 기존 `library.html` 캐시버스팅 `v=4.1` 대비 테스트 문자열 `"library.js?v=3.9"` 불일치로 인한 기존 현상, 본 작업과 무관)
- `ruff check tests/test_illustrations.py server/routers/illustrations.py server/services/illustration_service.py`: **All checks passed** (`0 errors`)
- 남은 워크스페이스 스킬 확인(`.agents/skills/`): `mobile-release-build`, `novel-lookup`
- `server/translations.db` (`?mode=ro`) `novel_illustrations` 6건, `http://127.0.0.1:8001/api/illustrations` 6건, 디스크 PNG 6건 무결성 유지 확인
