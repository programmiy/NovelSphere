# Gemini Nano Banana 3 소설 삽화 프롬프트 프리셋 레퍼런스

`models/gemini-nano-banana-3` (`generateContent` REST) 환경에서 라노벨 스타일 인라인 삽화를 안정적으로 생성하기 위한 프롬프트 구조와 프리셋입니다.

---

## 1. 5블록 서술형 영어 자연어 구조

Nano Banana 3는 태그 나열(Danbooru 스타일)보다 **카메라·동작·재질·조명을 문장으로 연결한 서술형 영어 프롬프트**에서 구도와 손동작, 시선 일관성이 가장 뛰어납니다.

```text
[1. 화풍 앵커] + [2. 캐릭터 외형·의상 앵커] + [3. 구도·카메라·렌즈] + [4. 핵심 동작·표정·소품] + [5. 배경·시간대·조명·분위기]
```

### 블록 1: 기본 라노벨 화풍 앵커
```text
High-detail modern Japanese light novel color illustration, premium anime key visual quality, refined delicate lineart, rich painterly cel-shading with translucent ambient gradients, soft atmospheric depth, and subtle filmic bloom.
```

### 블록 2: 캐릭터 외형 앵커 고정 (`character-save`)
같은 작품의 여러 화를 그릴 때는 외형 문장을 `server/data/illustrations/characters_registry.json`에 등록해 재사용하고, **승인된 첫 번째 삽화를 `--ref-image`(또는 `--use-char-refs`, 최대 14장)로 첨부**합니다.
- 연령·인상: 원작 설정에 맞는 체형과 분위기 명시
- 헤어: 길이, 색감, 앞머리, 묶음/장식, 빛 반사
- 눈: 홍채 색상, 눈매, 감정선 표현
- 의상: 소재, 색 배색, 핏, 계절감 (장면별 변형 시 프롬프트 본문에 명확히 덮어쓰기 지시)

### 블록 3: `16:9` 와이드 컷 구도 가이드 (`--preset wide`)
- **삼분할(rule of thirds)**: 인물을 중앙에서 약간 좌/우로 배치하고, 반대쪽 여백에 공간·날씨·실내 소품·상대 인물 실루엣을 채웁니다.
- **깊이감 3레이어**: 전경 보케(창틀, 빗방울, 커튼, 나뭇잎) → 중경 주 인물 → 원경 환경(석양 거리, 비 내리는 정류장, 저녁 식탁) 순으로 명시합니다.
- **시네마틱 앵글**: `wide cinematic two-shot`, `over-the-shoulder medium-wide shot`, `low-angle wide interior frame` 등을 구체적으로 적습니다.

### 블록 4~5: 동작 · 조명 · 배제 지시
- **배제 지시(`--negative` / `--avoid`)**: Gemini 네이티브 이미지 모델에는 별도 `negativePrompt` 파라미터가 없으므로 헬퍼가 `Avoid including: ...` 자연어 절로 끝에 병합합니다.
- **기본 배제 문구 예시**:
  ```text
  speech bubbles, manga panels, subtitle text, overlaid typography, watermarks, brand logos, extra limbs, distorted fingers, flat unshaded colors, photorealistic photography, 3D CGI render, cluttered artifacts
  ```

---

## 2. 비율 프리셋 (`--preset`)

`--aspect-ratio`를 명시하면 프리셋 비율을 덮어씁니다.

| 프리셋 | 기본 비율 | 권장 용도 | 비고 |
| :--- | :---: | :--- | :--- |
| **`illust`** (기본값) | `3:4` | 단행본 인라인 삽화, 인물 3/4~전신 | 기존 등록 삽화(`896×1152`)와 동일 비율 |
| **`wide`** | `16:9` | 배경 비중이 큰 장면, 2인 대면, 시네마틱 컷 | PC/태블릿 가로 감상에 유리 |
| **`tall`** | `2:3` | 전신 강조, 세로 구도 명장면 | 포스터형 비율 |
| **`classic`** | `4:3` | 실내 대화·식탁·교실 균형 구도 | 3:4와 16:9의 중간 |
| **`square`** | `1:1` | 인물 클로즈업, 프로필·썸네일 | 정방형 |
| **`vertical`** | `9:16` | 모바일 풀스크린 세로 컷 | 스마트폰 세로 꽉 참 |
| **`cinematic`** | `21:9` | 초광각 풍경·회상 신 | 파노라마 |
| **`cover`** | `2:3` | 표지형 키 비주얼 | 상단 1/3 타이틀 여백 + 무텍스트 지시 자동 추가 |

---

## 3. 해상도 등급 (`--size`) 및 참고 단가

`gemini-nano-banana-3` Developer API 이미지 출력 기준 참고치입니다 (입력 텍스트/레퍼런스 이미지·추론 토큰 별도).

| `--size` | 대략적 해상도 | 참고 이미지 단가 (USD/장) | 권장 사용 시점 |
| :---: | :---: | :---: | :--- |
| `1K` | ~1 MP (예: `1024×1024`) | `~$0.034` | 빠른 시안·테스트 생성 |
| `2K` | ~4 MP (예: `2048×2048`) | `~$0.050` | 실사용 고화질 인라인 삽화 권장 |
| `4K` | ~16 MP (예: `4096×4096`) | `~$0.113` | 키 비주얼·확대 감상용 |
| `8K` | ~67 MP (예: `8192×8192`) | `~$0.340` | 특수 초대형 출력 전용 |
