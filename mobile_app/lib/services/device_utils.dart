import 'package:flutter/widgets.dart';

/// 디바이스 폼팩터(바형 스마트폰 vs 태블릿) 판별 및 사용자 UI 모드 제어 유틸리티.
///
/// 기본 `shortestSide >= 600.0` 외에도 안드로이드 화면 확대(Screen Zoom)가 적용된
/// 16:10 / 4:3 태블릿(`shortestSide >= 480dp`, `aspectRatio <= 1.82~1.90`)까지 정확히 감지합니다.
class DeviceUtils {
  DeviceUtils._();

  static const double tabletShortestSideThreshold = 600.0;

  /// 사용자 지정 UI 모드 (`'auto'` | `'tablet'` | `'phone'`).
  /// 변경 시 `LibraryScreen`이 즉시 리빌드됩니다.
  static final ValueNotifier<String> uiModeNotifier = ValueNotifier<String>('auto');

  /// 논리 픽셀 기준 최단 변(`shortestSide`)이 태블릿 기준인지 판별합니다.
  static bool isTabletWidth(double shortestSide) {
    return shortestSide >= tabletShortestSideThreshold;
  }

  /// 논리 화면 크기(`Size`)와 화면비(`aspectRatio`)를 함께 고려해 태블릿 여부를 판별합니다.
  static bool isTabletSize(Size size) {
    final shortest = size.shortestSide;
    final longest = size.longestSide;
    if (shortest <= 0) return false;
    final aspectRatio = longest / shortest;

    if (shortest >= tabletShortestSideThreshold) return true;
    if (shortest >= 540.0 && aspectRatio <= 1.90) return true;
    if (shortest >= 480.0 && longest >= 760.0 && aspectRatio <= 1.82) return true;
    return false;
  }

  /// 현재 `BuildContext`와 설정 오버라이드(`auto`/`tablet`/`phone`)를 기반으로 태블릿 여부를 반환합니다.
  ///
  /// 주의: `initState()` 내부에서는 동기 호출하지 말고 `build()`나 사용자 이벤트 핸들러에서 호출하세요.
  static bool isTablet(BuildContext context, {String? overrideMode}) {
    final mode = overrideMode ?? uiModeNotifier.value;
    if (mode == 'tablet') return true;
    if (mode == 'phone') return false;
    return isTabletSize(MediaQuery.of(context).size);
  }

  /// 현재 활성화된 UI 모드 표시 라벨을 반환합니다.
  static String activeModeLabel(BuildContext context, {String? overrideMode}) {
    final mode = overrideMode ?? uiModeNotifier.value;
    final tabletActive = isTablet(context, overrideMode: mode);
    if (mode == 'tablet') return '태블릿 UI (고정)';
    if (mode == 'phone') return '바형 폰 UI (고정)';
    return tabletActive ? '태블릿 UI (자동)' : '바형 폰 UI (자동)';
  }
}
