// key_nav.ts: 키보드 단축키 내비게이션 및 자동 번역 트리거 모듈
import { PlatformScraper } from '../scrapers/base';
import { state } from '../core/state';
import { showLanovelHud } from './hud';
import {
  handleQuickJumpNKey,
  moveQuickJumpFocus,
  toggleQuickJumpDrawer,
  toggleQuickJumpFromSidebar,
  quickJumpFocusedIndex,
  untranslatedEpisodesCache,
} from './toc_quick_jump';

export function setupLanovelKeyboardNavigation(
  scraper: PlatformScraper,
  onShowSidebar: () => void
): void {
  document.addEventListener('keydown', (e) => {
    const target = e.target as HTMLElement | null;
    if (target) {
      const tagName = target.tagName ? target.tagName.toUpperCase() : '';
      if (tagName === 'INPUT' || tagName === 'SELECT' || target.isContentEditable) {
        return;
      }
      // TEXTAREA의 경우 Esc 키는 단축키(서랍 닫기 등)를 위해 허용할 수 있으나 기본적으로 타이핑 필드는 패스
      if (tagName === 'TEXTAREA' && e.key !== 'Escape') {
        return;
      }
    }
    if (e.ctrlKey || e.altKey || e.metaKey) return;

    const key = e.key;
    const lowerKey = key.toLowerCase();

    // [다음 화 이동] ] 또는 L
    if (key === ']' || lowerKey === 'l') {
      const nextLink = scraper.findNextEpisodeLink();
      if (nextLink && nextLink.href) {
        e.preventDefault();
        sessionStorage.setItem('lanovel_auto_translate_next', '1');
        showLanovelHud('다음 화로 이동 및 자동 번역...', '⚡');
        setTimeout(() => {
          window.location.href = nextLink.href;
        }, 150);
      } else {
        showLanovelHud('다음 화가 없습니다 (마지막 페이지입니다)', '🏁');
      }
      return;
    }

    // [이전 화 이동] [ 또는 H
    if (key === '[' || lowerKey === 'h') {
      const prevLink = scraper.findPrevEpisodeLink();
      if (prevLink && prevLink.href) {
        e.preventDefault();
        showLanovelHud('이전 화로 이동 중...', '⏮️');
        setTimeout(() => {
          window.location.href = prevLink.href;
        }, 150);
      } else {
        showLanovelHud('첫 번째 회차입니다', '🏁');
      }
      return;
    }

    // [소설 목차 이동] O 또는 T
    if (lowerKey === 'o' || lowerKey === 't') {
      if (!scraper.isTocPage(window.location.href, window.location.pathname)) {
        const tocLink = scraper.findTocLink();
        if (tocLink && tocLink.href) {
          e.preventDefault();
          showLanovelHud('소설 목차로 이동 중...', '📑');
          setTimeout(() => {
            window.location.href = tocLink.href;
          }, 150);
        } else {
          showLanovelHud('목차 링크를 찾을 수 없습니다', '❓');
        }
      }
      return;
    }

    // [미번역 서랍 및 목차 단축키] N / 화살표 / Enter / ESC
    const quickJumpDrawer = document.getElementById('lanovel-quick-jump-drawer');
    const isDrawerOpen = !!(quickJumpDrawer && quickJumpDrawer.classList.contains('open'));

    if (lowerKey === 'n') {
      e.preventDefault();
      // 목차 페이지이거나 이미 서랍이 열려 있는 상태: 순차 N 탐색
      if (scraper.isTocPage(window.location.href, window.location.pathname) || isDrawerOpen) {
        handleQuickJumpNKey();
      } else {
        // 본문 회차 페이지에서 서랍이 닫혀 있거나 미생성된 상태: 즉시 원격 목차 서랍 로드 및 열기
        toggleQuickJumpFromSidebar();
      }
      return;
    }

    if (isDrawerOpen) {
      if (key === 'ArrowDown') {
        e.preventDefault();
        moveQuickJumpFocus(1);
      } else if (key === 'ArrowUp') {
        e.preventDefault();
        moveQuickJumpFocus(-1);
      } else if (key === 'Enter') {
        if (quickJumpFocusedIndex >= 0 && quickJumpFocusedIndex < untranslatedEpisodesCache.length) {
          e.preventDefault();
          const targetEp = untranslatedEpisodesCache[quickJumpFocusedIndex];
          if (targetEp && targetEp.url) {
            if (targetEp.isExcluded) {
              showLanovelHud(`'${targetEp.title}'은(는) 제외된 회차입니다.`, '⚠️', 2000);
              return;
            }
            sessionStorage.setItem('lanovel_auto_translate_next', '1');
            showLanovelHud(`'${targetEp.title}' 진입 및 자동 번역...`, '⚡');
            setTimeout(() => {
              window.location.href = targetEp.url;
            }, 150);
          }
        }
      } else if (key === 'Escape') {
        e.preventDefault();
        toggleQuickJumpDrawer(false);
      }
    }
  });
}

export function consumeAutoTranslateNextFlag(): boolean {
  if (sessionStorage.getItem('lanovel_auto_translate_next') === '1') {
    sessionStorage.removeItem('lanovel_auto_translate_next');
    return true;
  }
  return false;
}

export function checkAutoTranslateNextTrigger(onShowSidebar: () => void): void {
  if (consumeAutoTranslateNextFlag()) {
    if (state.turboAbortedOnLoad || state.isTranslationCancelled) {
      console.log('[checkAutoTranslateNextTrigger] 쾌속모드 정각 도달로 새 회차 자동 번역 취소');
      return;
    }
    showLanovelHud('새 회차 자동 번역을 시작합니다!', '⚡', 2500);
    setTimeout(() => {
      if (!state.turboAbortedOnLoad && !state.isTranslationCancelled) {
        onShowSidebar();
      }
    }, 500);
  }
}
