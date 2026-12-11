---
name: novel-illustration
description: >-
  Use this skill whenever the user wants to find illustration-worthy scenes from
  LANOVEL novels or user-provided text, generate inline chapter scene
  illustrations using Gemini Nano Banana 3 (gemini-nano-banana-3 via the Gemini
  Developer API), manage per-book character visual anchor sheets, and optionally
  register approved images into LANOVEL chapters via /api/illustrations.
---

# LANOVEL 소설 삽화 생성 스킬 (Gemini Nano Banana 3 Runbook)

LANOVEL DB(`server/translations.db`, **읽기 전용**)에서 장면을 선별해 **Gemini Nano Banana 3 (`gemini-nano-banana-3`)** REST API로 라노벨 삽화를 생성하고, 검수 후 실행 중인 LANOVEL 서버(`/api/illustrations`)에 본문 인라인 삽화로 등록하는 표준 런북입니다.

---

## 핵심 경로 및 안전 수칙

| 항목 | 경로 / 규칙 |
| :--- | :--- |
| **이미지 생성 모델** | `gemini-nano-banana-3` (`.env` 또는 환경 변수의 `GEMINI_API_KEY` 사용, **키 값 출력 절대 금지**) |
| **LANOVEL DB (읽기 전용)** | `c:\LANOVEL\server\translations.db` — 반드시 [novel_scene_helper.py](./scripts/novel_scene_helper.py)로 `?mode=ro` + `PRAGMA query_only = ON` 조회 (직접 쓰기 연결 금지) |
| **드래프트 출력 폴더** | `c:\LANOVEL\server\data\illustrations\_drafts\<작품슬러그>\` (`.gitignore` 제외 대상, `.meta.json` 함께 저장) |
| **캐릭터 외형 레지스트리** | `c:\LANOVEL\server\data\illustrations\characters_registry.json` (작품별 앵커·의상·배제어·`ref_images` 보관) |
| **유료 API 호출 확인** | 실제 `generate` 호출 전 대상 장면·비율·해상도(`1K`/`2K`/`4K`/`8K`)·장수를 사용자에게 명확히 확인 (사전 검증은 `--dry-run` 사용) |
| **연령/안전 가드레일** | 모든 삽화는 건전한 상업 라노벨 톤을 유지하며, 미성년·학원물 등장인물의 선정적·노출 묘사나 성적 상황은 절대 후보로 선정하거나 생성하지 않음 |

---

## 단계별 실행 절차

### Step 1. API · LANOVEL 서버 상태 점검
```powershell
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py env-check
```

### Step 2. 소설·회차·본문 조회 (Read-Only)
```powershell
# 1. 소설 검색
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py books --search "검색어"

# 2. 회차 목록 및 기존 삽화 건수 확인
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py chapters --book "소설폴더명"

# 3. 특정 회차 본문 및 PID 구간 추출 (p/L 숫자 정렬)
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py scene --book "소설폴더명" --chapter "1" --pid-start "p1" --pid-end "p60"
```

- 사용자가 특정 장면을 지정하지 않았다면 **서사 전환점·시각적 대비(날씨/조명/소품)·감정선·2인 구도**가 뚜렷한 후보 **3~5곳**을 회차 번호, 삽입 기준 `after_pid`, 한 줄 요약, 추천 구도와 함께 제시해 선택받습니다.

### Step 3. 캐릭터 외형 앵커 저장 · 일관성 유지
작품의 첫 삽화를 만들기 전 원문에서 확인된 외형 묘사를 영어로 정리해 레지스트리에 저장합니다.

```powershell
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py character-list --book "소설폴더명"

c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py character-save `
  --book "소설폴더명" `
  --name "캐릭터명" `
  --anchor "<고정 영어 외형 묘사>" `
  --outfit "<기본 의상 묘사>"
```

- 검수를 통과한 삽화가 생기면 `--ref-image "<이미지경로>"`로 캐릭터 시트에 연결하고, 이후 장면 생성 시 `--use-char-refs`(또는 `--ref-image` 직접 지정, 최대 14장)로 캐릭터·화풍 일관성을 유지합니다.

### Step 4. 프롬프트 작성 및 Nano Banana 3 생성
상세 템플릿과 비율/해상도 프리셋은 [prompt_presets.md](./references/prompt_presets.md)를 따릅니다.

```powershell
# (선택) 비용 0 사전 요청 검증
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py generate `
  --book "소설폴더명" `
  --character "캐릭터명" `
  --preset wide --size 2K `
  --out-name "ch01_p45_scene" `
  --prompt "<5블록 서술형 영어 프롬프트>" `
  --negative "speech bubbles, text, watermarks, extra limbs, distorted fingers, photorealistic, 3D render" `
  --dry-run

# 실제 생성 (로컬 쿨다운 불필요)
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py generate `
  --book "소설폴더명" `
  --character "캐릭터명" `
  --preset wide --size 2K `
  --out-name "ch01_p45_scene" `
  --prompt "<5블록 서술형 영어 프롬프트>" `
  --negative "speech bubbles, text, watermarks, extra limbs, distorted fingers, photorealistic, 3D render"
```

- 긴 프롬프트는 임시 UTF-8 텍스트 파일에 기록한 뒤 `--prompt-file`로 전달해 PowerShell 이스케이프 오류를 방지합니다.
- 안전 필터(`blockReason` 또는 `IMAGE_SAFETY` 등)가 발생하면 노출·접촉 표현을 제거하고 배경·시선·감정 중심으로 순화해 재시도합니다.
- `.env` 키가 무료 티어라 `HTTP 429 (free_tier_requests, limit: 0)`가 반환되면 호출을 즉시 중단하고 사용자에게 보고합니다(Google AI Studio 결제 연동·유료 키 교체, 또는 사용자 승인 시 Antigravity 내장 `image-generator` 폴백).

### Step 5. 결과 이미지 검수
1. 생성된 이미지를 `read_file`로 직접 열어 손가락/사지 왜곡, 캐릭터 외형·원작 소품 일치, 텍스트/말풍선 혼입, 비율(`16:9`, `3:4` 등)을 점검합니다.
2. 결과 이미지 경로(`file:///...`), 실제 해상도(`width × height`), 모델명(`gemini-nano-banana-3`), 소요 시간, 토큰/예상 비용을 간결히 보고하고 등록 여부를 확인합니다.

### Step 6. LANOVEL 본문 삽화 등록 (승인 또는 요청 시)
직접 DB를 수정하지 않고 반드시 FastAPI 엔드포인트(`/api/illustrations`)로 등록합니다.

```powershell
c:\LANOVEL\venv\Scripts\python.exe .agents/skills/novel-illustration/scripts/novel_scene_helper.py register-illustration `
  --book "소설폴더명" `
  --chapter-url "회차URL" `
  --after-pid "p45" `
  --image "c:\LANOVEL\server\data\illustrations\_drafts\<작품슬러그>\ch01_p45_scene.png" `
  --caption "장면 캡션"
```

- `after_pid`는 지정한 문단 바로 뒤에 삽입되며 `TOP` / `END`도 지원합니다.
- 등록 후 웹 서재 **책 설정 → `본문 삽화` 탭**에서 위치·캡션 수정 및 삭제가 가능합니다.
