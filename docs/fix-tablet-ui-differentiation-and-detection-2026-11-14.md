# 태블릿(탭 S8) 전용 UI 차별화 및 안드로이드 화면 확대 대응 폼팩터 감지/전환 구축

- **작성일**: 2026-11-14
- **작업 브랜치**: `extra`
- **릴리즈 버전**: `v1.8.5+2026111401`

---

## 1. 문제 원인 분석 (Root Cause)

1. **화면 확대(Screen Zoom) 환경에서 `shortestSide >= 600` 단일 임계값 오판**
   - `DeviceUtils.isTablet`이 `MediaQuery.of(context).size.shortestSide >= 600.0`만 확인하여, 16:10 태블릿(갤럭시 탭 S8 등)에서 안드로이드 화면 확대를 높이거나 분할 화면을 사용할 때 논리 `shortestSide`가 `533dp ~ 585dp`로 낮아지면 바형 스마트폰으로 분류되었습니다.
   - 그 결과 바형 폰 서재(`_buildPhoneLibraryView`)와 하단 플로팅 독이 노출되고 태블릿 마킹 기능까지 숨겨졌습니다.
   - 사용자가 UI 모드를 직접 고정/전환(`auto` / `tablet` / `phone`)할 수 있는 수단도 없었습니다.

2. **태블릿 판정 시에도 바형 폰과 구분되지 않던 UI 레이아웃**
   - `LibraryScreen`: 태블릿에서도 폰과 동일한 하단 플로팅 네비게이션 독, 검색/정렬 바, 유사한 카드 레이아웃을 사용했습니다.
   - `ReaderScreen`: 태블릿과 바형 폰의 본문/상단바 UI가 동일하여 태블릿 전용 전자책 시트 및 원터치 마킹 경험이 드러나지 않았습니다.

---

## 2. 구현 변경 사항

### 1) 스마트 태블릿 감지 및 실시간 UI 모드 오버라이드
- [`mobile_app/lib/services/device_utils.dart`](../mobile_app/lib/services/device_utils.dart)
  - `DeviceUtils.uiModeNotifier` (`'auto'` | `'tablet'` | `'phone'`) 및 `activeModeLabel(context)` 추가.
  - `DeviceUtils.isTabletSize(Size)`: `shortest >= 600.0` 외에도 화면비(`longest / shortest`)를 함께 반영(`shortest >= 540 && aspectRatio <= 1.90`, `shortest >= 480 && longest >= 760 && aspectRatio <= 1.82`)해 화면 확대된 16:10/4:3 태블릿을 정확히 태블릿으로 판별하면서 19.5:9~20:9 바형 스마트폰은 엄격히 분리.
- [`mobile_app/lib/services/preferences_service.dart`](../mobile_app/lib/services/preferences_service.dart)
  - `deviceUiMode` / `setDeviceUiMode(String)` 추가 및 `PreferencesService.init()` 시 `DeviceUtils.uiModeNotifier` 동기화.

### 2) `LibraryScreen` 태블릿 전용 앱 쉘 & 와이드 전자책 서가 전면 개편
- [`mobile_app/lib/ui/library/library_screen.dart`](../mobile_app/lib/ui/library/library_screen.dart)
  - `build()`를 `ValueListenableBuilder<String>(valueListenable: DeviceUtils.uiModeNotifier, ...)`로 감싸 모드 변경 즉시 레이아웃 전환.
  - **좌측 사이드 네비게이션 레일(`_buildTabletSideNavRail`)**: 태블릿에서는 하단 플로팅 독을 제거하고 좌측 사이드 레일(너비 `>= 980` 시 `216px` 확장형, 미만 시 `88px` 컴팩트형)로 전환. UI 모드 전환 버튼, 4대 탭(`[전자책 서가, 찾아바꾸기, 검수 센터, 설정]`), 수정 대기 마킹 필터 토글, 리모컨, 알림 벨, 동기화 배지 배치.
  - **2단 벤토 대시보드(`_buildTabletBentoDashboard`)**: 좌측 **이어 읽기 데스크**(양장본 프리뷰, 진도 바, `[이어서 읽기]`, `[마킹 N건]`) + 우측 **태블릿 마킹 & 동기화 스테이션**(`[마킹된 소설만 보기]` 토글, PC 연결 상태, `[동기화 스튜디오]`).
  - **통합 컨트롤 바 & 필터 칩(`_buildTabletControlBar`, `_buildTabletFilterChips`)**: `'🖊️ 마킹 있음'` 필터 추가 및 그리드/1~2열 와이드 리스트(`_buildTabletWideListSliver`) 실제 전환 지원.
  - **입체 양장본 책 카드(`_buildTabletBookCard`)**: 책등 다중 음영, 우측 페이지 스택 단면, 표지 하단 진행률 바, 선반 Ledge 포인트, 카드 하단 `[마킹 보기]` 퀵 버튼 추가.
  - **바형 폰 헤더**: 우측 컨트롤에 `[UI 모드 전환 (폰/태블릿)]` 아이콘(`_showUiModeSwitchSheet`) 추가(바형 폰의 마킹 UI 비노출은 그대로 유지).

### 3) `ReaderScreen` 태블릿 전자책 종이 시트 & 1-탭 형광펜 마킹 UI
- [`mobile_app/lib/ui/viewer/reader_screen.dart`](../mobile_app/lib/ui/viewer/reader_screen.dart)
  - **전자책 종이 시트**: 태블릿 본문(`_buildPagingView`, `_buildScrollView`)을 중앙 최대 `860dp` 종이 시트 컨테이너로 감싸 시선 집중도 향상.
  - **상단 우측 플로팅 마킹 독(`_buildTabletFloatingMarkDock`) & 탑바 연동**: `[⚡ 형광펜 ON/OFF]` 토글과 `[🖊️ 마킹 N건]` 버튼(탭 시 `_showChapterHighlightsSheet`에서 현재 회차 마킹 목록 조회 및 해당 PID 즉시 점프) 추가.
  - **문단 우측 원터치 마킹 버튼 & 1-탭 형광펜**: 태블릿 각 문단 우측에 상시 마킹 아이콘 배치, 형광펜 모드 ON 시 문장 짧게 탭하면 즉시 마킹 토글 및 원문 펼침.

### 4) `SettingsScreen` 디바이스 레이아웃 모드 카드
- [`mobile_app/lib/ui/settings/settings_screen.dart`](../mobile_app/lib/ui/settings/settings_screen.dart)
  - 최상단에 `화면 레이아웃 & 디바이스 모드`(`_buildDeviceLayoutModeCard`) 섹션 신설: 현재 감지 해상도/화면비·활성 모드 표시 및 `자동 감지 / 태블릿 UI 고정 / 바형 폰 UI 고정` 실시간 전환 지원.

---

## 3. 검증 및 빌드 결과 (`v1.8.5+2026111401`)

- **Flutter 정적 분석**: `flutter analyze` → `No issues found!` (`21.8s`)
- **Flutter 테스트**: `flutter test` (`mobile_app/test/device_separation_and_upload_preview_test.dart` 화면 확대/오버라이드 케이스 포함) → **39 passed** (`All tests passed!`)
- **릴리즈 빌드 & OTA 배포**:
  - `pubspec.yaml`: `1.8.4+2026111303` → `1.8.5+2026111401`
  - `server/static/lanovel-reader-release.apk`: **27,654,904 bytes (`26.37 MB`)** 동기화 및 Wi-Fi SSE OTA 푸시 완료
  - 라이브 `GET http://127.0.0.1:8001/api/app/version`: `version: "1.8.5.2026111401"`, `has_apk: true`, `file_size: 27654904` 확인
- **Python 릴리즈 API 테스트**: `.\venv\Scripts\python.exe -m pytest tests/test_app_release.py -v` → **7 passed in 1.36s**
