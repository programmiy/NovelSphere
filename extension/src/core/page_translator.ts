import { serverFetch } from './api_client';
// page_translator.ts: 웹소설 페이지 번역 실행, 청크 전송, 재시도, DOM 주입 및 서버 동기화 코어 엔진
import { state } from './state';
import { TranslationRecord, ParagraphItem } from '../types/novel';
import {
  isTranslatableText,
  isPurePunctuationOnly,
  isPureMathOrPunctuation,
  updateBracketDepth,
  hasJapaneseText,
  checkIsVerbatimOrParaphrased,
  getPendingEmptyItems,
  extractParagraphTextWithRuby,
  stripRubyPipeSyntax,
  shouldAutoAdvanceOnNonStorySkip,
  PID_REGEX,
} from './filters';
import {
  createBudgetChunks,
  chunkArray,
  selectSafePiggybackItems,
  CHUNK_BUDGET_CHARACTERS,
  CHUNK_BUDGET_MAX_ITEMS,
} from './chunker';
import {
  detectCutoffInfo,
  calculateNextCutoffTimestamp,
  checkCutoffTimeReached,
} from './turbo';
import {
  analyzeSeparatorSections,
  applySeparatorVerification,
  buildSeparatorCacheSignature,
  checkSeparatorMatch,
  isSymbolOnlySeparator,
  loadCachedSeparatorVerification,
  loadNovelSeparators,
  saveCachedSeparatorVerification,
} from './separators';
import {
  recordRecentEpisode,
  getRecentEpisodeCount,
  calculateAdaptiveEpisodeDelay,
  calculateAdaptiveChunkDelay,
  updateAndGetBatchCount,
  sendProgressNotification,
  sendCompleteNotification,
} from './adaptive_throttle';
import {
  logToSidebar,
  updateSidebarWithTranslations,
  addEntryToSidebar,
  addPlaceholderRows,
  sortSidebar,
  sortSidebarDescending,
  updateEmptyState,
  populateSidebar,
  updateApplyButtonUI,
  updateTurboModeUI,
  updateTurboBadgeUI,
  showSidebar,
  syncDecisionToggleUI,
} from '../ui/sidebar';
import {
  showLanovelHud,
  showLanovelProgressHud,
  startLanovelCountdownHud,
  hideLanovelHud,
} from '../ui/hud';
import { updateReviewCardTranslation } from '../ui/review_panel';
import { getScraper } from '../scrapers';
import { onNothingToTranslate, onNonStoryEpisodeSkipped, reportNovelFinished, onAbortTurbo } from './queue_session';
import {
  MAX_COMMUNICATION_RETRIES,
  createResponseError,
  decideChunkRetryAction,
  isServiceUnavailable503Error,
} from './retry_policy';
import {
  getCleanUrl,
  getTargetParagraphs,
  applyTranslationsToPage,
  restoreOriginalPage,
  setPageApplyStatus,
  togglePageApplyStatus,
  setupParagraphInteraction,
  jumpToParagraph,
} from './dom_applier';

export {
  getCleanUrl,
  getTargetParagraphs,
  applyTranslationsToPage,
  restoreOriginalPage,
  setPageApplyStatus,
  togglePageApplyStatus,
  setupParagraphInteraction,
  jumpToParagraph,
};

export function sleepResponsive(getDelayFn: (() => number) | number): Promise<void> {
  return new Promise((resolve) => {
    state.currentDelayStart = Date.now();
    state.activeDelayFn = getDelayFn;
    const checkInterval = 50;

    const intervalId = setInterval(() => {
      if (state.isTranslationCancelled) {
        clearInterval(intervalId);
        state.currentDelayResolver = null;
        state.activeDelayFn = null;
        resolve();
        return;
      }

      const elapsed = Date.now() - state.currentDelayStart;
      const targetDelay = typeof getDelayFn === 'function' ? getDelayFn() : getDelayFn;

      if (elapsed >= targetDelay) {
        clearInterval(intervalId);
        state.currentDelayResolver = null;
        state.activeDelayFn = null;
        resolve();
      }
    }, checkInterval);

    state.currentDelayResolver = () => {
      const elapsed = Date.now() - state.currentDelayStart;
      const targetDelay = typeof getDelayFn === 'function' ? getDelayFn() : getDelayFn;
      if (elapsed >= targetDelay) {
        clearInterval(intervalId);
        state.currentDelayResolver = null;
        state.activeDelayFn = null;
        resolve();
      }
    };
  });
}

export async function loadTurboModeState(): Promise<void> {
  try {
    const stored = await chrome.storage.local.get([
      'lanovel_turbo_mode',
      'lanovel_turbo_cutoff',
      'lanovel_turbo_target',
      'lanovel_realtime_decisions',
      'lanovel_skip_nonstory_episode',
    ]);
    state.isTurboMode = !!stored.lanovel_turbo_mode;
    state.turboCutoffHour = stored.lanovel_turbo_cutoff || null;
    state.turboTargetTimestamp = stored.lanovel_turbo_target || 0;
    if (typeof stored.lanovel_realtime_decisions === 'boolean') {
      state.enableRealtimeDecisions = stored.lanovel_realtime_decisions;
    }
    if (typeof stored.lanovel_skip_nonstory_episode === 'boolean') {
      state.enableSkipNonStoryEpisode = stored.lanovel_skip_nonstory_episode;
    }

    syncDecisionToggleUI();

    if (state.isTurboMode) {
      if (!state.turboTargetTimestamp || Date.now() >= state.turboTargetTimestamp) {
        state.turboAbortedOnLoad = true;
        await abortTurboMode('초기화 시간 도달');
        return;
      }
    }
    updateTurboModeUI(state.isTurboMode);
    updateTurboBadgeUI();
  } catch (e) {
    console.warn('[TurboMode] Error loading state from storage:', e);
  }
}

export async function setTurboMode(enabled: boolean, manual = true): Promise<void> {
  state.isTurboMode = enabled;
  const info = detectCutoffInfo(state.turboCutoffHour);
  if (enabled) {
    state.turboTargetTimestamp = calculateNextCutoffTimestamp(info.hour);
  } else {
    state.turboTargetTimestamp = 0;
  }

  try {
    await chrome.storage.local.set({
      lanovel_turbo_mode: state.isTurboMode,
      lanovel_turbo_cutoff: state.turboCutoffHour,
      lanovel_turbo_target: state.turboTargetTimestamp,
    });
  } catch (e) {
    console.warn('[TurboMode] Failed to save state:', e);
  }

  updateTurboModeUI(state.isTurboMode);
  updateTurboBadgeUI();

  if (state.currentDelayResolver) {
    state.currentDelayResolver();
  }

  if (manual) {
    if (state.isTurboMode) {
      const targetDate = new Date(state.turboTargetTimestamp);
      const targetTimeStr = `${targetDate.getHours()}:${String(targetDate.getMinutes()).padStart(2, '0')}`;
      logToSidebar(
        `⚡ [쾌속모드 활성화] 번역간 대기 2초, 다음화 넘어가기 8초로 설정되었습니다. (초기화 기준: ${info.label}, ${targetTimeStr} 정각 도달 시 즉시 중단)`
      );
    } else {
      logToSidebar(`⚡ [쾌속모드 비활성화] 일반 번역 모드로 전환되었습니다.`);
    }
  }
  state.broadcastStatus();
}

export async function abortTurboMode(reason = '초기화 시간 도달'): Promise<void> {
  const wasTurbo = state.isTurboMode;   // 신데렐라 새로고침 후 쾌속모드 복원용
  state.isTranslationCancelled = true;
  if (reason === '초기화 시간 도달') {
    state.turboAbortedOnLoad = true;
  }
  state.isTurboMode = false;
  state.turboTargetTimestamp = 0;
  try {
    await chrome.storage.local.set({
      lanovel_turbo_mode: false,
      lanovel_turbo_target: 0,
    });
  } catch (e) {}

  updateTurboModeUI(false);

  const stopBtn = document.getElementById('stop-translation-btn');
  if (stopBtn) stopBtn.style.display = 'none';
  const retryBtn = document.getElementById('retry-translation-btn');
  if (retryBtn) retryBtn.style.display = 'inline-block';

  logToSidebar(`⏰ [쾌속모드 자동 중단] 사유: ${reason}. 자동 번역 및 다음 화 이동이 차단되었습니다.`, 'log-error');
  hideLanovelHud(true);
  showLanovelHud(`쾌속모드 자동 중단 (${reason})`, '⏰', 3500);
  void onAbortTurbo(reason, wasTurbo);   // 목록 작업 + 신데렐라 ON이면 새로고침으로 이어가기
  state.broadcastStatus();
}

export async function fetchTranslationsForUrl(url: string): Promise<TranslationRecord[] | null> {
  try {
    const fetchUrl = `http://127.0.0.1:8001/translations?url=${encodeURIComponent(url)}&limit=5000`;
    const response = await serverFetch(fetchUrl);
    if (!response.ok) {
      console.warn(`[fetchTranslationsForUrl] Server responded with ${response.status}`);
      return null;
    }
    const data = await response.json();
    return data.translations;
  } catch (error) {
    console.error('Error fetching translations for URL:', error);
    logToSidebar('서버에서 번역을 불러오는 데 실패했습니다.', 'log-error');
    return null;
  }
}

export async function fetchExclusionsForUrl(url: string): Promise<string[] | null> {
  try {
    const fetchUrl = `http://127.0.0.1:8001/excluded_sentences?url=${encodeURIComponent(url)}`;
    const response = await serverFetch(fetchUrl);
    if (!response.ok) {
      console.warn(`[fetchExclusionsForUrl] Server responded with ${response.status}`);
      return null;
    }
    const data = await response.json();
    return data.excluded_texts;
  } catch (error) {
    console.error('Error fetching exclusions for URL:', error);
    return null;
  }
}

export async function ensureTranslationsLoaded(): Promise<TranslationRecord[] | null> {
  if (state.translationsLoadedPromise) {
    return state.translationsLoadedPromise;
  }

  state.translationsLoadedPromise = (async () => {
    const url = getCleanUrl();
    logToSidebar('저장된 번역을 서버에서 불러오는 중...');
    try {
      const [translations, excluded] = await Promise.all([
        fetchTranslationsForUrl(url),
        fetchExclusionsForUrl(url),
      ]);

      if (excluded) {
        state.exclusionSet = new Set(excluded);
      }

      if (translations && Array.isArray(translations) && translations.length > 0) {
        state.translationCache.clear();
        translations.forEach((t) => {
          if (t.pid && t.translated && t.translated.trim()) {
            state.translationCache.set(t.pid, t);
          }
        });
        populateSidebar(translations);
        logToSidebar(`서버에서 ${translations.length}개의 저장된 번역을 불러왔습니다.`);
      } else {
        logToSidebar('서버에 저장된 기존 번역이 없습니다.');
      }
      return translations;
    } catch (e: any) {
      console.error('[ensureTranslationsLoaded] 번역 로드 실패:', e);
      logToSidebar(`저장된 번역 로드 실패: ${e.message}`, 'log-error');
      return null;
    }
  })();

  return state.translationsLoadedPromise;
}

function isExcludedByOriginalText(cleanedText: string): boolean {
  if (!cleanedText) return false;
  if (state.exclusionSet.has(cleanedText)) return true;
  if (cleanedText.includes('｜') || cleanedText.includes('《')) {
    const stripped = stripRubyPipeSyntax(cleanedText);
    if (state.exclusionSet.has(stripped.withParens) || state.exclusionSet.has(stripped.baseOnly)) {
      return true;
    }
  }
  return false;
}

function captureLightweightDomSnapshot(): { html: string | null; hasRubyOrImages: boolean } {
  if (typeof document === 'undefined') return { html: null, hasRubyOrImages: false };
  const container = document.querySelector<HTMLElement>(
    '.p-novel__body, #novel_honbun, .widget-episodeBody, #episode_content, #honbun, #novelBoby, #novelBody, .novel-body, .p-novel-episode__text, article, main, .content'
  );
  if (!container) return { html: null, hasRubyOrImages: false };
  const clone = container.cloneNode(true) as HTMLElement;
  clone.querySelectorAll<HTMLElement>('p[id]').forEach((pEl) => {
    const origEl = document.getElementById(pEl.id);
    if (origEl?.dataset?.lanovelOriginalHtml) {
      pEl.innerHTML = origEl.dataset.lanovelOriginalHtml;
    }
  });
  const hasRuby = !!clone.querySelector('ruby');
  const hasImages = !!clone.querySelector('img');
  if (!hasRuby && !hasImages) {
    return { html: null, hasRubyOrImages: false };
  }
  const serialized = clone.outerHTML;
  return {
    html: serialized.length <= 350000 ? serialized : null,
    hasRubyOrImages: true,
  };
}

export async function hasUntranslatedParagraphs(): Promise<boolean> {
  const allParagraphs = getTargetParagraphs();
  const validParagraphs: ParagraphItem[] = [];
  allParagraphs.forEach((p) => {
    if (!p || p.id === 'tagCount' || /^(la|lp)\d+$/i.test(p.id)) return;
    const text = extractParagraphTextWithRuby(p);
    if (text) {
      validParagraphs.push({ element: p, text: text, pid: p.id });
    }
  });

  const sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
  const sig = buildSeparatorCacheSignature(
    state.activeSeparators,
    sepAnalysis.topSeparator,
    sepAnalysis.bottomSeparator
  );
  const cachedVerify = sig ? await loadCachedSeparatorVerification(getCleanUrl(), sig) : null;
  if (cachedVerify) {
    applySeparatorVerification(sepAnalysis, cachedVerify);
  }

  const hasUnverifiedTopSymbol = Boolean(
    !cachedVerify &&
      state.enableRealtimeDecisions &&
      sepAnalysis.topSeparator &&
      sepAnalysis.topSeparator.index > 0 &&
      isSymbolOnlySeparator(sepAnalysis.topSeparator.sep)
  );
  const hasUnverifiedBottomSymbol = Boolean(
    !cachedVerify &&
      state.enableRealtimeDecisions &&
      sepAnalysis.bottomSeparator &&
      sepAnalysis.bottomSeparator.index < validParagraphs.length - 1 &&
      isSymbolOnlySeparator(sepAnalysis.bottomSeparator.sep)
  );
  const unverifiedTopPid = hasUnverifiedTopSymbol ? sepAnalysis.topSeparator?.pid : null;
  const unverifiedBottomPid = hasUnverifiedBottomSymbol ? sepAnalysis.bottomSeparator?.pid : null;

  let bracketDepth = 0;
  let consecutiveBracketLines = 0;
  for (const item of validParagraphs) {
    if (!hasUnverifiedTopSymbol && sepAnalysis.prefacePids.has(item.pid)) continue;
    if (!hasUnverifiedBottomSymbol && sepAnalysis.afterwordPids.has(item.pid)) continue;
    if (
      sepAnalysis.separatorPids.has(item.pid) &&
      item.pid !== unverifiedTopPid &&
      item.pid !== unverifiedBottomPid
    ) {
      continue;
    }

    const cleanedText = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, '$1ー');
    const wasInBracket = bracketDepth > 0;
    bracketDepth = updateBracketDepth(bracketDepth, cleanedText);
    const inBracket = wasInBracket || bracketDepth > 0;

    if (inBracket && !hasJapaneseText(cleanedText)) {
      consecutiveBracketLines++;
      if (consecutiveBracketLines > 30) {
        bracketDepth = 0;
        consecutiveBracketLines = 0;
      }
    } else {
      consecutiveBracketLines = 0;
    }

    const cached = state.translationCache.get(item.pid);
    if (cached && cached.translated && cached.translated.trim()) {
      continue;
    }

    if (isExcludedByOriginalText(cleanedText)) continue;

    if (isTranslatableText(cleanedText, inBracket)) {
      return true;
    }
  }
  return false;
}

export async function saveAllTranslations(itemsToSave: any[]): Promise<void> {
  const validItems = itemsToSave.filter((item) => item.translated && item.translated.trim());
  if (validItems.length === 0) return;

  const url = getCleanUrl();
  const scraper = getScraper();
  const title = scraper.extractEpisodeTitle() || document.title;
  const records = validItems.map((item) => ({
    url: url,
    pid: item.id || item.pid,
    original: item.original,
    translated: item.translated,
    timestamp: Math.floor(Date.now() / 1000),
    folderName: null,
    title: title,
  }));

  try {
    const response = await serverFetch('http://127.0.0.1:8001/translations/upsert', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(records),
    });
    if (!response.ok) {
      throw new Error(`Server returned status ${response.status}`);
    }
    logToSidebar(`${records.length}개의 번역을 서버에 저장했습니다.`);
  } catch (error: any) {
    console.error('Error saving all translations to server:', error);
    logToSidebar(`서버에 일괄 저장 실패: ${error.message}`, 'log-error');
  }
}

/**
 * 전체 재번역(🔄 버튼 또는 원격 재번역 명령) 실행 시 기존 캐시와 테이블을 초기화하고 고성능 모델로 재번역을 시작합니다.
 */
export function startFullRetranslation(): void {
  logToSidebar('번역을 처음부터 다시 시작합니다.');
  state.turboAbortedOnLoad = false;
  const tableBody = document.getElementById('translation-table-body');
  if (tableBody) tableBody.innerHTML = '';
  state.translationCache.clear();
  state.userDeletedTranslationPids.clear();
  state.translationsLoadedPromise = null;
  state.hasScannedForPTags = false;
  translateAllPTags(true);
  showSidebar();
}

let isTranslatingInProgress = false;
let isNonStorySkipNavigating = false;

export async function translateAllPTags(isRetranslation = false): Promise<void> {
  if (isRetranslation) {
    isNonStorySkipNavigating = false;
    state.turboAbortedOnLoad = false;
  }
  if (isTranslatingInProgress || (!isRetranslation && isNonStorySkipNavigating)) {
    console.log('[translateAllPTags] 이미 번역 또는 공지 스킵 이동이 진행 중이므로 중복 실행을 차단합니다.');
    return;
  }
  if (state.turboAbortedOnLoad) {
    console.log('[translateAllPTags] 쾌속모드 정각 도달로 번역이 차단되었습니다.');
    return;
  }
  isTranslatingInProgress = true;
  state.hasScannedForPTags = true;
  state.isTranslationCancelled = false;
  state.isAfterLastChunk = false; // ⚡ 새 페이지/새 회차 번역 시작 시 갱신(초기화)
  state.notifyInflightStart();

  const stopBtn = document.getElementById('stop-translation-btn');
  if (stopBtn) stopBtn.style.display = 'inline-block';
  const retryBtn = document.getElementById('retry-translation-btn');
  if (retryBtn) retryBtn.style.display = 'none';

  try {
    if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
      await abortTurboMode('초기화 시간 도달');
      return;
    }

    if (!isRetranslation) {
      state.manualExcludedPids.clear();
      await ensureTranslationsLoaded();
    }

    if (state.currentNovelTitle) {
      try {
        const latestSepConfig = await loadNovelSeparators(state.currentNovelTitle);
        state.separatorConfig = latestSepConfig;
        state.activeSeparators = latestSepConfig.effectiveSeparators;
      } catch (_) {}
    }

    const prepScraper = getScraper();
    if (prepScraper.prepareContent) {
      prepScraper.prepareContent();
    }

    const domSnap = captureLightweightDomSnapshot();
    const allParagraphs = getTargetParagraphs();
    const validParagraphs: ParagraphItem[] = [];
    allParagraphs.forEach((p) => {
      if (!p || p.id === 'tagCount' || /^(la|lp)\d+$/i.test(p.id)) return;
      const text = extractParagraphTextWithRuby(p);
      if (text) {
        validParagraphs.push({ element: p, text: text, pid: p.id });
      }
    });

    let sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
    const preUrl = getCleanUrl();
    const initialSig = buildSeparatorCacheSignature(
      state.activeSeparators,
      sepAnalysis.topSeparator,
      sepAnalysis.bottomSeparator
    );
    const cachedVerify =
      !isRetranslation && initialSig
        ? await loadCachedSeparatorVerification(preUrl, initialSig)
        : null;
    if (cachedVerify) {
      const { releasedTop, releasedBottom } = applySeparatorVerification(sepAnalysis, cachedVerify);
      if (releasedTop) {
        logToSidebar(
          `🤖 [AI 구분선 검증 캐시] 상단 구분선 이전 구간이 본문으로 확인되어 번역에 포함합니다.`
        );
      }
      if (releasedBottom) {
        logToSidebar(
          `🤖 [AI 구분선 검증 캐시] 하단 구분선 이후 구간이 본문(장면 전환)으로 확인되어 번역에 포함합니다.`
        );
      }
    }

    const isItemPendingToTranslate = (item: ParagraphItem): boolean => {
      const cleaned = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, '$1ー');
      const cached = state.translationCache.get(item.pid);
      if (cached && cached.translated && cached.translated.trim()) return false;
      if (isExcludedByOriginalText(cleaned)) return false;
      return isTranslatableText(cleaned, false);
    };

    const hasPendingToTranslate = validParagraphs.some((item) => {
      if (
        sepAnalysis.prefacePids.has(item.pid) ||
        sepAnalysis.afterwordPids.has(item.pid) ||
        sepAnalysis.separatorPids.has(item.pid)
      ) {
        return false;
      }
      return isItemPendingToTranslate(item);
    });

    const needTopVerify = Boolean(
      !cachedVerify &&
        state.enableRealtimeDecisions &&
        sepAnalysis.topSeparator &&
        sepAnalysis.topSeparator.index > 0
    );
    const needBottomVerify = Boolean(
      !cachedVerify &&
        state.enableRealtimeDecisions &&
        sepAnalysis.bottomSeparator &&
        sepAnalysis.bottomSeparator.index < validParagraphs.length - 1
    );
    const needSepVerify = needTopVerify || needBottomVerify;

    const hasUnverifiedSepPending = Boolean(
      needSepVerify &&
        validParagraphs.some((item) => {
          const inTopCandidate =
            needTopVerify &&
            (sepAnalysis.prefacePids.has(item.pid) || sepAnalysis.topSeparator?.pid === item.pid);
          const inBotCandidate =
            needBottomVerify &&
            (sepAnalysis.afterwordPids.has(item.pid) || sepAnalysis.bottomSeparator?.pid === item.pid);
          if (!inTopCandidate && !inBotCandidate) return false;
          return isItemPendingToTranslate(item);
        })
    );

    const shouldRunFullPrecheck =
      !isRetranslation &&
      state.enableRealtimeDecisions &&
      (hasPendingToTranslate || hasUnverifiedSepPending);
    const shouldRunVerifyOnlyPrecheck =
      isRetranslation && state.enableRealtimeDecisions && needSepVerify;

    const realtimeExcludedPids = new Set<string>();
    if (shouldRunFullPrecheck || shouldRunVerifyOnlyPrecheck) {
      try {
        const epTitleForPre = prepScraper.extractEpisodeTitle() || document.title || '';
        const preController = new AbortController();
        const preTimer = setTimeout(() => preController.abort(), 14000);
        const preResp = await serverFetch('http://127.0.0.1:8001/api/decisions/realtime/precheck', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          signal: preController.signal,
          body: JSON.stringify({
            url: preUrl,
            novel_title: state.currentNovelTitle || '',
            episode_title: epTitleForPre,
            paragraphs: validParagraphs.map((v) => ({ pid: v.pid, text: v.text })),
            has_saved_separators: (state.separatorConfig?.customSeparators?.length || 0) > 0,
            top_sep_matched: Boolean(sepAnalysis.topSeparator),
            bottom_sep_matched: Boolean(sepAnalysis.bottomSeparator),
            enable_separator_detect: shouldRunFullPrecheck,
            enable_skip_non_story: shouldRunFullPrecheck && !!state.enableSkipNonStoryEpisode,
            enable_inline_noise_filter: shouldRunFullPrecheck,
            enable_separator_verify: needSepVerify,
            matched_top_sep:
              needTopVerify && sepAnalysis.topSeparator?.pid
                ? {
                    pid: sepAnalysis.topSeparator.pid,
                    sep: sepAnalysis.topSeparator.sep,
                    index: sepAnalysis.topSeparator.index,
                    is_symbol_only: isSymbolOnlySeparator(sepAnalysis.topSeparator.sep),
                  }
                : null,
            matched_bottom_sep:
              needBottomVerify && sepAnalysis.bottomSeparator?.pid
                ? {
                    pid: sepAnalysis.bottomSeparator.pid,
                    sep: sepAnalysis.bottomSeparator.sep,
                    index: sepAnalysis.bottomSeparator.index,
                    is_symbol_only: isSymbolOnlySeparator(sepAnalysis.bottomSeparator.sep),
                  }
                : null,
          }),
        });
        clearTimeout(preTimer);

        if (preResp.ok) {
          const pre = await preResp.json();
          if (shouldRunFullPrecheck) {
            if (pre.skip_episode) {
              const pct = Math.round((pre.skip_confidence || 0) * 100);
              logToSidebar(
                `⏭️ [AI 사전 판별 B-8] ${pre.skip_reason || '비본문 공지 회차'} (${pct}%) → 500 RPD 사용 없이 건너뜁니다.`
              );
              showLanovelHud('비본문 공지 회차 감지 — 번역 스킵 (500 RPD 보호)', '⏭️', 2800);
              if (onNonStoryEpisodeSkipped(pre.skip_reason || '공지/홍보 회차')) {
                isNonStorySkipNavigating = true;
                return;
              }
              if (!shouldAutoAdvanceOnNonStorySkip(state.isReviewMode(), state.isTranslationCancelled)) {
                logToSidebar('🔔 [검수/중지 상태] 공지 화 스킵 후 자동 다음 화 이동을 생략합니다.');
                return;
              }
              let nextLink = prepScraper.findNextEpisodeLink();
              if (!nextLink) {
                await new Promise((r) => setTimeout(r, 300));
                nextLink = prepScraper.findNextEpisodeLink();
              }
              if (state.isTranslationCancelled) return;
              if (nextLink && nextLink.href) {
                isNonStorySkipNavigating = true;
                sessionStorage.setItem('lanovel_auto_translate_next', '1');
                logToSidebar(`⏭️ 다음 페이지로 이동합니다: ${nextLink.href}`);
                setTimeout(() => {
                  if (!state.isTranslationCancelled) {
                    window.location.href = nextLink.href;
                  } else {
                    isNonStorySkipNavigating = false;
                  }
                }, 1200);
              } else {
                logToSidebar('다음 페이지 버튼을 찾을 수 없습니다. (공지 스킵 후 연속 번역 종료)');
                reportNovelFinished('마지막 화 (공지 스킵)');
              }
              return;
            }

            if (Array.isArray(pre.detected_separators) && pre.detected_separators.length > 0) {
              const newlyAdded: string[] = [];
              for (const s of pre.detected_separators) {
                if (s && !state.activeSeparators.includes(s)) {
                  state.activeSeparators.push(s);
                  newlyAdded.push(s);
                }
              }
              if (newlyAdded.length > 0) {
                if (state.separatorConfig) {
                  state.separatorConfig.customSeparators = [
                    ...(state.separatorConfig.customSeparators || []),
                    ...newlyAdded.filter((s) => !state.separatorConfig.customSeparators.includes(s)),
                  ];
                  state.separatorConfig.effectiveSeparators = [...state.activeSeparators];
                }
                sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
                logToSidebar(`🛡️ [AI 구분선 감지 #1] 새 구분선 자동 저장·적용: ${newlyAdded.join(', ')}`);
              }
            }
          }

          if (!pre.skipped_precheck && (pre.verified_top_sep || pre.verified_bottom_sep)) {
            const verification = {
              top: pre.verified_top_sep || null,
              bottom: pre.verified_bottom_sep || null,
            };
            const { releasedTop, releasedBottom } = applySeparatorVerification(sepAnalysis, verification);
            if (initialSig) {
              await saveCachedSeparatorVerification(preUrl, initialSig, verification);
            }
            if (releasedTop) {
              logToSidebar(
                `🤖 [AI 구분선 검증] '${verification.top?.sep || ''}' 이전 상단 구간이 본문(프롤로그)으로 판별되어 번역에 포함합니다.`
              );
            }
            if (releasedBottom) {
              logToSidebar(
                `🤖 [AI 구분선 검증] '${verification.bottom?.sep || ''}' 이후 하단 구간이 본문(장면 전환)으로 판별되어 번역에 포함합니다.`
              );
            }
          }

          if (shouldRunFullPrecheck) {
            if (Array.isArray(pre.preface_pids)) {
              pre.preface_pids.forEach((pid: string) => sepAnalysis.prefacePids.add(String(pid)));
            }
            if (Array.isArray(pre.afterword_pids)) {
              pre.afterword_pids.forEach((pid: string) => sepAnalysis.afterwordPids.add(String(pid)));
            }
            if (Array.isArray(pre.separator_pids)) {
              pre.separator_pids.forEach((pid: string) => sepAnalysis.separatorPids.add(String(pid)));
            }
            if (Array.isArray(pre.excluded_pids) && pre.excluded_pids.length > 0) {
              pre.excluded_pids.forEach((pid: string) => realtimeExcludedPids.add(String(pid)));
              logToSidebar(
                `🧹 [AI 잡문단 제외 B-9] 공지·홍보·링크 ${pre.excluded_pids.length}개 문단을 번역에서 제외합니다.`
              );
            }
          }
        }
      } catch (preErr) {
        console.warn('[LANOVEL] 실시간 AI 사전 검수 실패(일반 번역으로 즉시 폴백):', preErr);
      }
    }

    if (sepAnalysis.topSeparator) {
      logToSidebar(
        `[상단 구분선 감지] '${sepAnalysis.topSeparator.sep}' 이전 잡글 ${sepAnalysis.prefacePids.size}개 문단(구분선 포함)을 번역에서 자동 제외합니다.`
      );
    }
    if (sepAnalysis.bottomSeparator) {
      logToSidebar(
        `[하단 구분선 감지] '${sepAnalysis.bottomSeparator.sep}' 이후 후기 ${sepAnalysis.afterwordPids.size}개 문단(구분선 포함)을 번역에서 자동 제외합니다.`
      );
    }

    const textsToTranslate: Array<{ id: string; text: string }> = [];
    const instantPunctuationItems: Array<{ id: string; original: string; translated: string }> = [];

    let bracketDepth = 0;
    let consecutiveBracketLines = 0;
    validParagraphs.forEach((item) => {
      if (sepAnalysis.prefacePids.has(item.pid)) return;
      if (sepAnalysis.afterwordPids.has(item.pid)) return;
      if (sepAnalysis.separatorPids.has(item.pid)) return;
      if (realtimeExcludedPids.has(item.pid)) return;

      const cleanedText = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, '$1ー');
      const wasInBracket = bracketDepth > 0;
      bracketDepth = updateBracketDepth(bracketDepth, cleanedText);
      const inBracket = wasInBracket || bracketDepth > 0;

      if (inBracket && !hasJapaneseText(cleanedText)) {
        consecutiveBracketLines++;
        if (consecutiveBracketLines > 30) {
          bracketDepth = 0;
          consecutiveBracketLines = 0;
        }
      } else {
        consecutiveBracketLines = 0;
      }

      const cached = state.translationCache.get(item.pid);
      if (cached && cached.translated && cached.translated.trim()) {
        return;
      }

      if (isExcludedByOriginalText(cleanedText)) return;

      if (cleanedText && isTranslatableText(cleanedText, inBracket)) {
        if (isPureMathOrPunctuation(cleanedText)) {
          instantPunctuationItems.push({ id: item.pid, original: cleanedText, translated: cleanedText });
        } else {
          textsToTranslate.push({ id: item.pid, text: cleanedText });
        }
      }
    });

    // ⚡ 순수 문장부호/기호/수식 문장 즉시 대입 (Fast-Path)
    if (instantPunctuationItems.length > 0) {
      instantPunctuationItems.forEach((item) => {
        state.userDeletedTranslationPids.delete(String(item.id));
        state.translationCache.set(item.id, { pid: item.id, original: item.original, translated: item.translated });
        addEntryToSidebar({ pid: item.id, original: item.original, translated: item.translated });
      });
      updateSidebarWithTranslations(instantPunctuationItems);
      // sortSidebar deferred until completion
      if (state.isPageApplied) {
        applyTranslationsToPage(instantPunctuationItems, false);
      }
      await saveAllTranslations(instantPunctuationItems);
      logToSidebar(`[즉시 대입] 순수 기호/수식 문장 ${instantPunctuationItems.length}개를 API 호출 없이 즉시 적용했습니다.`);
    }

    if (textsToTranslate.length === 0) {
      if (instantPunctuationItems.length > 0) {
        sortSidebar(allParagraphs.map((p) => p.id));
        logToSidebar('모든 번역 작업이 완료되었습니다. (순수 문장부호 즉시 대입 완료)');
        showLanovelHud(`기호/문장부호 ${instantPunctuationItems.length}문장 즉시 적용 완료`, '⚡', 2500);
        onNothingToTranslate(validParagraphs.length);
      } else {
        sortSidebar(allParagraphs.map((p) => p.id));
        logToSidebar('번역할 새로운 내용이 없습니다.');
        showLanovelHud('번역할 새로운 문장이 없습니다 (이미 번역 완료됨)', '✅', 2500);
        onNothingToTranslate(validParagraphs.length);
      }
      if (stopBtn) stopBtn.style.display = 'none';
      if (retryBtn) retryBtn.style.display = 'inline-block';
      return;
    }

    const sepCount = state.activeSeparators ? state.activeSeparators.length : 0;
    const sepPreview = sepCount > 0 ? state.activeSeparators.slice(0, 3).join(', ') + (sepCount > 3 ? ` 외 ${sepCount - 3}개` : '') : '없음';
    const modelDesc = isRetranslation ? '고성능 모델(Gemini 3.0 Flash)' : '기본 엔진';
    const turboDesc = state.isTurboMode ? ' ⚡쾌속모드' : '';
    const chunks = createBudgetChunks(textsToTranslate, CHUNK_BUDGET_CHARACTERS, CHUNK_BUDGET_MAX_ITEMS, {
      isRetranslation,
    });
    const totalChars = textsToTranslate.reduce((sum, item) => sum + (item.text ? item.text.length : 0), 0);
    logToSidebar(
      `[소설: ${state.currentNovelTitle || '기본'}] 총 ${textsToTranslate.length}개 문장(약 ${totalChars.toLocaleString()}자) 글자 수·토큰 예산 기반 ${chunks.length}개 최적 묶음으로 번역을 시작합니다. (${modelDesc}${turboDesc}, 구분선: ${sepPreview})`
    );

    showLanovelProgressHud({
      title: state.isTurboMode ? '번역 시작 (⚡쾌속)' : '번역 시작',
      current: 0,
      total: textsToTranslate.length,
      chunkIndex: 0,
      chunkTotal: chunks.length,
      icon: '⚡',
      subtext: `총 ${textsToTranslate.length}문장 (${chunks.length}개 묶음, 약 ${totalChars.toLocaleString()}자)`,
    });

    addPlaceholderRows(textsToTranslate);
    sortSidebarDescending(allParagraphs.map((p) => p.id));

    // 일시 중지(429 한도 초과 / 지속적 503 과부하) 후 사용자 재개(▶️)를 대기하는 공통 헬퍼
    async function pauseTranslationForManualResume(
      targetItems: Array<{ id: string; text: string }>,
      chunkSize: number,
      isCurrentChunkLast: boolean,
      logMessage?: string,
      hudMessage?: string
    ): Promise<void> {
      targetItems.forEach((item) => {
        const row = document.querySelector<HTMLTableRowElement>(`tr[data-pid="${item.id}"]`);
        if (row) {
          const cell = row.querySelector('.translated-text');
          if (cell && cell.textContent?.includes('번역 중')) {
            cell.textContent = '';
          }
        }
      });
      state.retryDelayUntil = 0;
      if (logMessage) {
        logToSidebar(logMessage, 'log-error');
      }
      if (hudMessage) {
        showLanovelHud(hudMessage, '⏸️', 4000);
      }
      if (stopBtn) stopBtn.style.display = 'none';
      const resumeBtn = document.getElementById('resume-translation-btn');
      if (resumeBtn) resumeBtn.style.display = 'inline-block';
      logToSidebar('번역이 일시 중지되었습니다. 재개 버튼(▶️)을 눌러주세요.');

      await new Promise((resolve) => {
        state.resolveResume = resolve as () => void;
        state.broadcastStatus();
      });
      return await translateChunk(targetItems, chunkSize, isCurrentChunkLast);
    }

    // 묶음 번역 헬퍼
    async function translateChunk(
      items: Array<{ id: string; text: string }>,
      chunkSize: number,
      isCurrentChunkLast = false
    ): Promise<void> {
      if (state.isTranslationCancelled) return;

      // ⚡ 실시간 번역 제외 반영: 사용자가 번역 진행 중 제외한 문단(및 그 이후 문단)은 API 호출 목록에서 즉시 필터링
      const activeItems = items.filter((item) => !state.isPidExcluded(item.id, item.text));
      if (activeItems.length === 0) {
        logToSidebar(`[실시간 제외] 묶음의 모든 문단(${items.length}개)이 번역 제외되어 Gemini API 호출을 건너뜁니다.`);
        if (isCurrentChunkLast) {
          state.isAfterLastChunk = true;
        }
        return;
      }
      if (activeItems.length < items.length) {
        logToSidebar(
          `[실시간 제외] 묶음 내 ${items.length - activeItems.length}개 제외 문단을 배제하고 ${activeItems.length}문장만 번역합니다.`
        );
      }
      items = activeItems;

      for (let attempt = 0; attempt < MAX_COMMUNICATION_RETRIES; attempt++) {
        try {
          const shouldUseHdTrans = state.isAfterLastChunk;
          if (shouldUseHdTrans) {
            logToSidebar(
              `⚡ [hdTrans 오프라인 번역] 마지막 번역 꾸러미 이후 요청(${items.length}문장)을 로컬 hdTrans로 번역합니다. (API 쿼터 소모 0회)`,
              'info'
            );
          }

          const response = await chrome.runtime.sendMessage({
            action: 'batchTranslate',
            items: items,
            isRetranslation: isRetranslation,
            forceHdtrans: shouldUseHdTrans,
          });

          if (state.isTranslationCancelled) return;

          if (chrome.runtime.lastError) {
            throw new Error(chrome.runtime.lastError.message);
          }

          if (response && response.error) {
            if (response.error.includes('초기화 시간') || response.error.includes('자동 번역을 중지')) {
              await abortTurboMode('초기화 시간 도달');
              return;
            }
            throw createResponseError(response.error, response.status);
          }

          if (response && response.notification) {
            logToSidebar(response.notification, 'log-error');
            if (response.stop) {
              if (response.isQuotaResetStop || response.isServerOffline) {
                await abortTurboMode(response.isServerOffline ? '서버 오프라인' : '초기화 시간 도달');
                return;
              }
              return await pauseTranslationForManualResume(items, chunkSize, isCurrentChunkLast);
            }
            return;
          }

          if (response && response.rpm_status) {
            state.lastServerRpmStatus = response.rpm_status;
            if (response.rpm_status.zone === 'red') {
              logToSidebar(`🛡️ [서버 RPM 과열 방어] 서버 슬라이딩 RPM(${response.rpm_status.current_rpm}회) 과열 구간. 쿨다운이 자동 연계됩니다.`);
            } else if (response.rpm_status.zone === 'yellow') {
              logToSidebar(`⚡ [서버 RPM 주의] 서버 슬라이딩 RPM(${response.rpm_status.current_rpm}회) 주의 구간. 안전 지연을 유지합니다.`);
            }
          }

          if (response && response.translations) {
            // 정규 마지막 청크의 최초 1회 요청이 완료된 시점부터는 '마지막 꾸러미 진행 이후'로 트리거 발동
            if (isCurrentChunkLast) {
              state.isAfterLastChunk = true;
            }

            // 요청 중 사용자가 제외를 눌렀을 수 있으므로 실시간 제외 필터링
            response.translations = response.translations.filter(
              (t: any) => !state.isPidExcluded(String(t.id), t.original)
            );
            const censoredItems = response.translations.filter(
              (t: any) => t.censored || (t.translated && t.translated.includes('[검열로 인해 번역 생략]'))
            );
            if (censoredItems.length > 0) {
              censoredItems.forEach((item: any) => {
                const preview = item.original ? (item.original.length > 25 ? item.original.slice(0, 25) + '...' : item.original) : '';
                logToSidebar(`⚠️ [검열 감지] 문장(ID: ${item.id}) 번역이 검열로 인해 생략되었습니다. (원문: ${preview})`, 'log-error');
              });
            }

            const verbatimItems = response.translations.filter(
              (t: any) => Boolean(t.verbatim) || (t.translated && checkIsVerbatimOrParaphrased(t.original, t.translated))
            );
            if (verbatimItems.length > 0) {
              verbatimItems.forEach((item: any) => {
                const preview = item.original ? (item.original.length > 25 ? item.original.slice(0, 25) + '...' : item.original) : '';
                logToSidebar(
                  `⚠️ [원문 복제·변형 감지] 문장(ID: ${item.id})이 원문과 동일/변형되어 자동 삭제 및 휴지통으로 이전되었습니다. (원문: ${preview})`,
                  'log-error'
                );
                state.translationCache.delete(item.id);
                if (state.isPageApplied) {
                  const pTag = document.getElementById(item.id);
                  if (pTag && pTag.dataset.lanovelOriginalHtml) {
                    pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
                    pTag.classList.remove('lanovel-applied-text');
                    pTag.removeAttribute('style');
                    if (pTag.dataset.lanovelOriginalStyle) {
                      pTag.setAttribute('style', pTag.dataset.lanovelOriginalStyle);
                    }
                  }
                }
                const row = document.querySelector<HTMLTableRowElement>(`tr[data-pid="${item.id}"]`);
                if (row) {
                  const cell = row.querySelector('.translated-text');
                  if (cell) {
                    cell.textContent = '';
                    cell.setAttribute('contenteditable', 'true');
                  }
                  const saveBtnEl = row.querySelector<HTMLButtonElement>('.save-btn');
                  if (saveBtnEl) saveBtnEl.disabled = false;
                  const retransBtnEl = row.querySelector<HTMLButtonElement>('.retranslate-row-btn');
                  if (retransBtnEl) retransBtnEl.disabled = false;
                }
                if (state.reviewTargetPids && state.reviewTargetPids.has(item.id)) {
                  updateReviewCardTranslation(item.id, '번역: (원문 복제·변형 감지되어 자동 삭제됨)', true);
                }
              });
              updateApplyButtonUI(state.isPageApplied);
            }
            const verbatimIdSet = new Set(verbatimItems.map((v: any) => String(v.id)));

            const successes = response.translations.filter(
              (t: any) => !verbatimIdSet.has(String(t.id)) && t.translated !== null && !t.translated.includes('번역 실패')
            );
            const failures = response.translations.filter(
              (t: any) => !verbatimIdSet.has(String(t.id)) && (t.translated === null || t.translated.includes('번역 실패'))
            );

            if (successes.length > 0) {
              updateSidebarWithTranslations(successes);
              successes.forEach((s: any) => {
                state.translationCache.set(s.id, { pid: s.id, original: s.original, translated: s.translated });
              });
              if (state.isPageApplied) {
                applyTranslationsToPage(successes, false);
              }
              await saveAllTranslations(successes);
            }

            if (failures.length > 0) {
              const failedOriginalItems = items.filter((originalItem) =>
                failures.some((failedItem: any) => failedItem.id === originalItem.id)
              );
              logToSidebar(`${failedOriginalItems.length}개 항목 번역 실패. 더 작은 단위로 재시도합니다.`, 'log-error');
              await handleFailure(failedOriginalItems, chunkSize);
            }
            return;
          } else {
            throw new Error('Malformed response from background script');
          }
        } catch (error: any) {
          if (error.message && (error.message.includes('초기화 시간') || error.message.includes('자동 번역을 중지'))) {
            await abortTurboMode('초기화 시간 도달');
            return;
          }
          const decision = decideChunkRetryAction(attempt, error);
          if (decision.action === 'retry') {
            const retrySec = Math.round(decision.delayMs / 1000);
            if (decision.isOverload503) {
              logToSidebar(
                `API 과부하(503) 감지. 서버 세션 초기화 후 ${retrySec}초 후 재시도... (${decision.attempt}/${decision.maxAttempts})`,
                'log-error'
              );
            } else {
              logToSidebar(
                `통신 오류. ${retrySec}초 후 재시도... (${decision.attempt}/${decision.maxAttempts})`,
                'log-error'
              );
            }
            await sleepResponsive(decision.delayMs);
            state.retryDelayUntil = 0;
            if (state.isTranslationCancelled) return;
          } else if (decision.action === 'pause_503') {
            return await pauseTranslationForManualResume(
              items,
              chunkSize,
              isCurrentChunkLast,
              `❌ API 과부하(503)가 ${decision.maxAttempts}회 연속 발생하여 재분할 없이 번역을 일시 중지했습니다.`,
              'API 과부하(503) 지속으로 일시 중지됨'
            );
          } else {
            state.retryDelayUntil = 0;
            if (isCurrentChunkLast) {
              state.isAfterLastChunk = true;
            }
            logToSidebar(`${items.length}개 항목 통신 최종 실패. 단위를 줄여 재시도합니다.`, 'log-error');
            await handleFailure(items, chunkSize);
          }
        }
      }
    }

    async function handleFailure(failedItems: Array<{ id: string; text: string }>, currentChunkSize: number): Promise<void> {
      if (state.isTranslationCancelled) return;
      failedItems = failedItems.filter((item) => !state.isPidExcluded(item.id, item.text));
      if (failedItems.length === 0) return;
      if (currentChunkSize > 1 && failedItems.length > 1) {
        const newChunkSize = Math.ceil(currentChunkSize / 2);
        logToSidebar(`묶음 단위를 ${newChunkSize}으로 줄여 재시도합니다.`);
        const subChunks = chunkArray(failedItems, newChunkSize);
        for (const [index, subChunk] of subChunks.entries()) {
          if (state.isTranslationCancelled) break;
          await translateChunk(subChunk, newChunkSize);
          if (index < subChunks.length - 1) {
            await new Promise((resolve) => setTimeout(resolve, 3000));
          }
        }
      } else if (failedItems.length > 0) {
        for (const item of failedItems) {
          if (state.isTranslationCancelled) break;
          const sentences = item.text.split('。').filter((s) => s.trim().length > 0);
          if (sentences.length > 1) {
            logToSidebar(`문장 분할 재시도... (ID: ${item.id})`, 'info');
            const subItems = sentences.map((sentence, idx) => ({
              id: `${item.id}-part${idx}`,
              text: sentence + '。',
            }));
            try {
              const res = await chrome.runtime.sendMessage({
                action: 'batchTranslate',
                items: subItems,
                isRetranslation: true,
                forceHdtrans: state.isAfterLastChunk,
              });
              if (res && res.error) {
                if (res.error.includes('초기화 시간') || res.error.includes('자동 번역을 중지')) {
                  await abortTurboMode('초기화 시간 도달');
                  return;
                }
                if (isServiceUnavailable503Error({ status: res.status, message: res.error })) {
                  return await pauseTranslationForManualResume(
                    [item],
                    1,
                    false,
                    '❌ 문장 분할 재시도 중 API 과부하(503)가 발생해 추가 분할 시도를 중지했습니다.',
                    'API 과부하(503) 발생으로 일시 중지됨'
                  );
                }
              }
              if (res && res.notification && res.stop) {
                if (res.isQuotaResetStop || res.isServerOffline) {
                  await abortTurboMode(res.isServerOffline ? '서버 오프라인' : '초기화 시간 도달');
                  return;
                }
                return await pauseTranslationForManualResume([item], 1, false, res.notification);
              }
              if (res && res.translations) {
                const combined = res.translations.map((t: any) => t.translated || '').join(' ');
                const finalResult = { id: item.id, original: item.text, translated: combined };
                updateSidebarWithTranslations([finalResult]);
                await saveAllTranslations([finalResult]);
              }
            } catch (e) {
              console.error('Sentence split retry failed:', e);
            }
          }
        }
      }
    }

    // 묶음 순차 번역 루프
    const recentEpCount = await getRecentEpisodeCount(5);
    const chunkDelay = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);

    logToSidebar(
      state.isTurboMode
        ? recentEpCount >= 4
          ? `⚡ [쾌속모드] 최근 번역 회차(${recentEpCount}화) 과열 방지: 묶음 간 대기 시간을 ${(chunkDelay / 1000).toFixed(1)}초로 완충합니다.`
          : `⚡ [쾌속모드] 번역 묶음 간 대기 시간을 ${(chunkDelay / 1000).toFixed(1)}초로 설정합니다.`
        : `RPM 제한을 피하기 위해 묶음 간 대기 시간을 ${(chunkDelay / 1000).toFixed(1)}초로 설정합니다.`
    );

    let progress = 0;
    for (const [index, chunk] of chunks.entries()) {
      if (state.isTranslationCancelled) break;

      let currentChunk = chunk;
      const isLastChunk = index === chunks.length - 1;

      // [번역 완료 한스텝전: 이전 꾸러미 빈칸 번역 통합]
      if (isLastChunk) {
        const currentChunkIdSet = new Set(chunk.map((c) => String(c.id)));
        const emptyItems = getPendingEmptyItems(
          textsToTranslate,
          currentChunkIdSet,
          state.translationCache,
          state.userDeletedTranslationPids,
          state.exclusionSet,
          state.activeSeparators
        );
        if (emptyItems.length > 0) {
          const { fitted, deferred } = selectSafePiggybackItems(chunk, emptyItems);
          if (fitted.length > 0) {
            const deferredMsg =
              deferred.length > 0 ? ` (예산 초과 ${deferred.length}개는 보완 꾸러미로 자동 이관)` : '';
            logToSidebar(
              `[마지막 꾸러미 포함] 번역 완료 한스텝전, 이전 번역 중 빈칸(미완료) 문장 ${fitted.length}개를 안전 예산 내에서 마지막 번역꾸러미에 포함합니다.${deferredMsg}`
            );
            fitted.forEach((item) => {
              const row = document.querySelector<HTMLTableRowElement>(`tr[data-pid="${item.id}"]`);
              if (row) {
                const cell = row.querySelector('.translated-text');
                if (cell) {
                  cell.textContent = '⏳ 번역 중...';
                  (cell as HTMLElement).style.color = '';
                }
              }
            });
            currentChunk = [...chunk, ...fitted];
          }
        }
      }

      const currentChunkChars = currentChunk.reduce((sum, it) => sum + (it.text ? it.text.length : 0), 0);
      const prevProgress = progress;
      progress += chunk.length;
      logToSidebar(
        `(${progress}/${textsToTranslate.length}문장, 묶음 ${index + 1}/${chunks.length} [약 ${currentChunkChars.toLocaleString()}자]) 번역 진행 중...${
          currentChunk.length > chunk.length ? ` (빈칸 문장 ${currentChunk.length - chunk.length}개 추가 포함)` : ''
        }`
      );

      showLanovelProgressHud({
        title: state.isTurboMode ? '번역 진행 중 (⚡쾌속)' : '번역 진행 중',
        current: prevProgress,
        total: textsToTranslate.length,
        chunkIndex: index + 1,
        chunkTotal: chunks.length,
        icon: '📖',
        subtext: `묶음 ${index + 1}/${chunks.length} 요청 중 (약 ${currentChunkChars.toLocaleString()}자)`,
      });

      await translateChunk(currentChunk, currentChunk.length, isLastChunk);

      showLanovelProgressHud({
        title: state.isTurboMode ? '번역 진행 중 (⚡쾌속)' : '번역 진행 중',
        current: Math.min(progress, textsToTranslate.length),
        total: textsToTranslate.length,
        chunkIndex: index + 1,
        chunkTotal: chunks.length,
        icon: '📖',
        subtext: `${progress}/${textsToTranslate.length}문장 번역 완료`,
      });

      if (index < chunks.length - 1 && !state.isTranslationCancelled) {
        const currentDelay = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);
        let actualDelay = currentDelay;
        if (state.lastServerRpmStatus?.zone === 'red') {
          actualDelay = Math.max(actualDelay, 5000);
        } else if (state.lastServerRpmStatus?.zone === 'yellow') {
          actualDelay = Math.max(actualDelay, 3000);
        }
        const chunkDelaySec = Math.round(actualDelay / 1000);
        logToSidebar(`${(actualDelay / 1000).toFixed(1)}초 후 다음 묶음을 번역합니다.${state.lastServerRpmStatus?.zone === 'red' ? ' (🛡️ 서버 과열 완충)' : ''}`);

        let cancelChunkCountdown = null;
        if (chunkDelaySec >= 2) {
          cancelChunkCountdown = startLanovelCountdownHud({
            title: state.lastServerRpmStatus?.zone === 'red' ? '서버 과열 방어 대기 중' : '다음 묶음 대기 중',
            totalSeconds: chunkDelaySec,
            icon: state.lastServerRpmStatus?.zone === 'red' ? '🛡️' : '⏳',
            subtext: `묶음 ${index + 1}/${chunks.length} 완료 (${chunkDelaySec}초 대기${state.lastServerRpmStatus?.zone === 'red' ? ', 서버 과열 완충' : ''})`,
          });
        }
        await sleepResponsive(() => {
          const base = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);
          if (state.lastServerRpmStatus?.zone === 'red') return Math.max(base, 5000);
          if (state.lastServerRpmStatus?.zone === 'yellow') return Math.max(base, 3000);
          return base;
        });
        if (cancelChunkCountdown) cancelChunkCountdown();

        if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
          await abortTurboMode('초기화 시간 도달');
          break;
        }
      }
    }

    // ⚡ 정규 청크 순회 완료: 이후 발생하는 보완 번역꾸러미 및 잔여 재시도는 hdTrans 오프라인 모드로 확실히 전환
    state.isAfterLastChunk = true;

    // [번역 완료 직전 최종 빈칸 확인 및 보완 마지막 번역꾸러미]
    if (!state.isTranslationCancelled) {
      const remainingEmptyItems = getPendingEmptyItems(
        textsToTranslate,
        new Set(),
        state.translationCache,
        state.userDeletedTranslationPids,
        state.exclusionSet,
        state.activeSeparators
      );
      if (remainingEmptyItems.length > 0) {
        logToSidebar(
          `[보완 번역꾸러미 - hdTrans] 번역 완료 직전, 미완료 빈칸 번역 ${remainingEmptyItems.length}개를 hdTrans 오프라인 엔진으로 추가 번역합니다. (API 쿼터 소모 0회)`
        );
        showLanovelProgressHud({
          title: '보완 번역 진행 중',
          current: textsToTranslate.length,
          total: textsToTranslate.length,
          icon: '⏳',
          subtext: `미완료 빈칸 ${remainingEmptyItems.length}문장 보완 번역 중`,
        });
        remainingEmptyItems.forEach((item) => {
          const row = document.querySelector<HTMLTableRowElement>(`tr[data-pid="${item.id}"]`);
          if (row) {
            const cell = row.querySelector('.translated-text');
            if (cell) {
              cell.textContent = '⏳ 번역 중...';
              (cell as HTMLElement).style.color = '';
            }
          }
        });
        const recoveryChunks = createBudgetChunks(
          remainingEmptyItems,
          CHUNK_BUDGET_CHARACTERS,
          CHUNK_BUDGET_MAX_ITEMS,
          { isRetranslation }
        );
        for (const [rIdx, rChunk] of recoveryChunks.entries()) {
          if (state.isTranslationCancelled) break;
          await translateChunk(rChunk, rChunk.length);
          if (rIdx < recoveryChunks.length - 1 && !state.isTranslationCancelled) {
            await new Promise((resolve) => setTimeout(resolve, 2500));
          }
        }
      }
    }

    // sortSidebar deferred until completion
    sortSidebar(allParagraphs.map((p) => p.id));
    logToSidebar('모든 번역 작업이 완료되었습니다.');

    // 번역 완료 후 다음 화 자동 이동 및 알림 처리
    if (!state.isTranslationCancelled) {
      const currentUrl = getCleanUrl();
      const scraper = getScraper();
      const episodeTitle = scraper.extractEpisodeTitle() || document.title || '';

      // ⚡ #4(오역·누락/괄호 즉시 감사) + #A-5(내장 삽화·루비 즉시 처리): 백그라운드 비동기 실행 (지연 0ms)
      if (!isRetranslation && !state.isReviewSession && state.enableRealtimeDecisions && textsToTranslate.length > 0) {
        try {
          void serverFetch('http://127.0.0.1:8001/api/decisions/realtime/postcheck', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              url: currentUrl,
              folder_name: state.currentNovelTitle || '',
              episode_title: episodeTitle,
              dom_body_html: domSnap.html,
              has_ruby_or_images: domSnap.hasRubyOrImages,
              enable_semantic_audit: true,
              enable_web_ruby_illustration: true,
            }),
          }).catch(() => {});
        } catch (_) {}
      }

      if (
        state.isReviewSession ||
        window.location.hash.includes('lanovel_review') ||
        (state.reviewTargetPids && state.reviewTargetPids.size > 0)
      ) {
        logToSidebar('🔔 [알림 센터 검수 모드] 재번역 검수 회차이므로 다음 페이지 자동 넘기기가 비활성화되었습니다.');
        return;
      }

      // [10화 단위 번역 진행 알림 (100% 완료 시에만)]
      // 30분 세션 타임아웃, 중복 방지, 이번 연속 번역 및 일일 누적 통계 조회
      const batchStats = await updateAndGetBatchCount(
        currentUrl,
        logToSidebar,
        state.currentNovelTitle,
        state.turboCutoffHour
      );
      const consecutiveCount = batchStats.consecutiveCount;
      const novelTodayCount = batchStats.novelTodayCount;
      const totalTodayCount = batchStats.totalTodayCount;

      const totalTodayMsg = totalTodayCount ? ` / 전체: ${totalTodayCount}화` : '';
      logToSidebar(
        `[번역 진행 카운터] 현재 소설 이번 연속: ${consecutiveCount}화 완료 (오늘 이 소설: ${novelTodayCount}화${totalTodayMsg})`
      );
      showLanovelHud(
        `번역 완료! (총 ${textsToTranslate.length}문장 / 이번 연속 ${consecutiveCount}화)`,
        '🎉',
        3000
      );

      // 10의 배수(10, 20, 30, ...) 화가 100% 완료되었을 때만 진행 알림 발송!
      if (consecutiveCount > 0 && consecutiveCount % 10 === 0) {
        logToSidebar(`🔔 [알림] 이번 연속 ${consecutiveCount}화 달성! 10화 단위 번역 진행 알림을 발송합니다.`);
        sendProgressNotification(
          state.currentNovelTitle,
          episodeTitle,
          textsToTranslate.length,
          textsToTranslate.length,
          100,
          currentUrl,
          consecutiveCount
        );
      } else {
        logToSidebar(
          `[알림] 10화 단위 알림 정책 적용 중 (현재 이번 연속: ${consecutiveCount}화, 다음 알림: ${Math.ceil(consecutiveCount / 10) * 10}화)`
        );
      }

      await recordRecentEpisode(currentUrl);
      const completedRecentCount = await getRecentEpisodeCount(5);

      const targetDelay = calculateAdaptiveEpisodeDelay(completedRecentCount, state.isTurboMode);
      const delaySec = Math.round(targetDelay / 1000);

      if (state.isTurboMode) {
        if (completedRecentCount >= 3) {
          logToSidebar(
            `⚡ [RPM 적응형 보호] 최근 5분간 번역 회차: ${completedRecentCount}화 감지 (과열 방지 구간) → 다음 회차 대기 시간을 ${delaySec}초로 자동 연장합니다.`
          );
        } else {
          logToSidebar(
            `⚡ [쾌속모드] 번역 완료 (최근 5분: ${completedRecentCount}화, 안전 구간). ${delaySec}초 후 다음 페이지로 이동합니다.`
          );
        }
      } else {
        if (completedRecentCount >= 5) {
          logToSidebar(
            `[RPM 적응형 보호] 최근 5분간 번역 회차: ${completedRecentCount}화 감지 → 다음 회차 대기 시간을 ${delaySec}초로 연장합니다.`
          );
        } else {
          logToSidebar(`번역 완료. ${delaySec}초 후 페이지 끝으로 자동 스크롤합니다.`);
        }
      }

      const isRpmWarning = state.isTurboMode ? completedRecentCount >= 3 : completedRecentCount >= 5;
      const cancelEpisodeCountdown = startLanovelCountdownHud({
        title: state.isTurboMode ? '다음 화 자동 이동 대기' : '페이지 스크롤 대기',
        totalSeconds: delaySec,
        icon: isRpmWarning ? '🛡️' : '⏳',
        subtext: isRpmWarning
          ? `RPM 과열 방지 지연 (최근 5분: ${completedRecentCount}화)`
          : `최근 5분: ${completedRecentCount}화 (안전 구간)`,
      });

      await sleepResponsive(() => calculateAdaptiveEpisodeDelay(completedRecentCount, state.isTurboMode));
      cancelEpisodeCountdown();

      if (state.isTranslationCancelled) {
        hideLanovelHud();
        return;
      }

      if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
        await abortTurboMode('초기화 시간 도달');
        return;
      }

      logToSidebar('페이지 끝으로 스크롤 후 다음 페이지 액션을 실행합니다.');
      showLanovelHud('페이지 끝으로 이동 중...', '📜', 1500);
      const scrollTarget = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
      window.scrollTo({ top: scrollTarget, behavior: 'smooth' });

      await new Promise<void>((resolve) => {
        let scrollCheckAttempts = 0;
        const checkScrollEndInterval = setInterval(() => {
          if (state.isTranslationCancelled) {
            clearInterval(checkScrollEndInterval);
            resolve();
            return;
          }
          scrollCheckAttempts++;
          const currentScroll = window.innerHeight + window.scrollY;
          const maxScroll = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
          if (currentScroll >= maxScroll - 50 || scrollCheckAttempts >= 30) {
            clearInterval(checkScrollEndInterval);
            resolve();
          }
        }, 100);
      });

      if (state.isTranslationCancelled) return;

      const nextLink = scraper.findNextEpisodeLink();
      if (nextLink && nextLink.href) {
        const navDelay = Math.floor(Math.random() * 1000) + 1500;
        logToSidebar(`다음 페이지로 이동합니다 (${(navDelay / 1000).toFixed(1)}초 대기): ${nextLink.href}`);
        sessionStorage.setItem('lanovel_auto_translate_next', '1');
        showLanovelHud('다음 화로 자동 이동...', '⚡');
        setTimeout(() => {
          window.location.href = nextLink.href;
        }, navDelay);
      } else {
        logToSidebar('다음 페이지 버튼을 찾을 수 없습니다. (소설 연속 번역 종료)');
        reportNovelFinished('마지막 화');
        sendCompleteNotification(
          state.currentNovelTitle,
          episodeTitle,
          textsToTranslate.length,
          currentUrl,
          consecutiveCount
        );
      }
    }
  } finally {
    isTranslatingInProgress = false;
    state.notifyInflightEnd();
    if (stopBtn) stopBtn.style.display = 'none';
    if (retryBtn) retryBtn.style.display = 'inline-block';
  }
}
