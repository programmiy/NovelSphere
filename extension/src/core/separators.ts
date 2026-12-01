import { serverFetch } from './api_client.ts';
// separators.ts: 소설별 상/하단 구분선 관리 및 영역 분석 모듈
import type {
  ParagraphItem,
  SeparatorConfig,
  SeparatorAnalysis,
  SeparatorMatch,
  SeparatorVerificationResult,
} from '../types/novel';

export const DEFAULT_GLOBAL_SEPARATORS: string[] = [
  '＜あとがき＞',
  '&lt;あとがき&gt;',
  '【あとがき】',
  'あとがき',
  '＜解説＞',
  '【大事なお知らせ】',
  '【宣伝】',
  'お読み頂きありがとうございます！',
];

export const PRESET_SEPARATORS: Array<{ name: string; sep: string }> = [
  { name: '◎◎◎', sep: '◎◎◎' },
  { name: '----------', sep: '----------' },
  { name: '++', sep: '++' },
  { name: '　☆☆☆☆☆', sep: '　☆☆☆☆☆' },
  { name: '――――', sep: '――――' },
  { name: '***', sep: '***' },
  { name: '◆◇◆◇', sep: '◆◇◆◇' },
  { name: '◇◆◇◆', sep: '◇◆◇◆' },
  { name: '＊＊＊', sep: '＊＊＊' },
];

const _PIPE_RUBY_STRIP_RE = /[|｜]([^|｜《》\r\n]+)《[^《》\r\n]+》/g;
// 가타카나 장음(ー, U+30FC)과 가운뎃점(・, U+30FB)은 기호 구분선(ーーー, ・・・)으로 쓰이므로 단어 문자에서 제외한다.
const SEPARATOR_WORD_CHAR_RE = /[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf\uac00-\ud7a3A-Za-z0-9\uff10-\uff19\uff21-\uff3a\uff41-\uff5a]/;

export function isSymbolOnlySeparator(sep: string): boolean {
  if (!sep || sep === '— (em-dash)' || sep === '^[\\s—]+$') {
    return true;
  }
  return !SEPARATOR_WORD_CHAR_RE.test(sep);
}

function selectBottomSeparatorHit<T extends { index: number; sep: string }>(candidates: T[]): T {
  if (candidates.length === 1) {
    return candidates[0];
  }

  // 텍스트/키워드 구분선이 존재하면 가장 먼저 등장하는 텍스트 구분선을 우선 기준으로 삼고,
  // 바로 앞(문단 거리 <= 2)에 붙은 장식 기호 구분선(예: ―――― + あとがき)도 함께 포함한다.
  const firstTextIdx = candidates.findIndex((h) => !isSymbolOnlySeparator(h.sep));
  if (firstTextIdx !== -1) {
    let chosenIdx = firstTextIdx;
    while (
      chosenIdx > 0 &&
      isSymbolOnlySeparator(candidates[chosenIdx - 1].sep) &&
      candidates[chosenIdx].index - candidates[chosenIdx - 1].index <= 2
    ) {
      chosenIdx -= 1;
    }
    return candidates[chosenIdx];
  }

  // 모든 후보가 순수 기호 구분선인 경우 본문 중간 장면 전환선은 건너뛰고 마지막 구분선을 선택하되,
  // 빈틈없이 연속 배치된 장식선(문단 거리 === 1)은 하나의 경계로 묶어 시작점을 채택한다.
  let chosenIdx = candidates.length - 1;
  while (
    chosenIdx > 0 &&
    candidates[chosenIdx].index - candidates[chosenIdx - 1].index === 1
  ) {
    chosenIdx -= 1;
  }
  return candidates[chosenIdx];
}

export function checkSeparatorMatch(text: string, separators: string[]): string | null {
  if (!text || !separators || separators.length === 0) return null;
  let strippedPipe: string | null = null;
  for (const sep of separators) {
    if (!sep) continue;
    if (sep === '— (em-dash)' || sep === '^[\\s—]+$') {
      if (/^[\s—]+$/.test(text)) return sep;
    } else if (text.includes(sep)) {
      return sep;
    } else if (text.includes('｜') || text.includes('|')) {
      if (strippedPipe === null) {
        strippedPipe = text.replace(_PIPE_RUBY_STRIP_RE, '$1');
      }
      if (strippedPipe.includes(sep)) {
        return sep;
      }
    }
  }
  return null;
}

export function analyzeSeparatorSections(validParagraphs: ParagraphItem[], separators: string[]): SeparatorAnalysis {
  const result: SeparatorAnalysis = {
    prefacePids: new Set<string>(),
    afterwordPids: new Set<string>(),
    separatorPids: new Set<string>(),
    excludedPidMap: new Map(),
    topSeparator: null,
    bottomSeparator: null,
  };

  if (!validParagraphs || validParagraphs.length === 0 || !separators || separators.length === 0) {
    return result;
  }

  const N = validParagraphs.length;
  const separatorHits: Array<{ index: number; item: ParagraphItem; sep: string }> = [];
  for (let i = 0; i < N; i++) {
    const item = validParagraphs[i];
    const matchedSep = checkSeparatorMatch(item.text, separators);
    if (matchedSep) {
      separatorHits.push({ index: i, item, sep: matchedSep });
    }
  }

  if (separatorHits.length === 0) {
    return result;
  }

  const firstHit = separatorHits[0];

  // 상단 머리말 구분선 판정:
  // 1) 전체 문단 수 대비 앞쪽 15~20% 이내 (최대 15문단 상한선 Cap 적용)
  // 2) 잔여 본문 단락 수가 5개 이상이고, 머리말 문단 수보다 본문이 더 길 것
  const maxPrefaceCount = Math.max(5, Math.min(15, Math.floor(N * 0.20)));
  const isTopPosition = (idx: number): boolean => {
    const remainingAfter = N - 1 - idx;
    return idx <= maxPrefaceCount && remainingAfter >= 5 && remainingAfter > idx;
  };

  if (isTopPosition(firstHit.index)) {
    let topHitIdx = 0;
    while (topHitIdx + 1 < separatorHits.length) {
      const nextHit = separatorHits[topHitIdx + 1];
      if (
        nextHit.index === separatorHits[topHitIdx].index + 1 &&
        isTopPosition(nextHit.index) &&
        isSymbolOnlySeparator(nextHit.sep)
      ) {
        topHitIdx += 1;
      } else {
        break;
      }
    }

    const topHit = separatorHits[topHitIdx];
    const topIndex = topHit.index;
    result.topSeparator = { index: topIndex, sep: topHit.sep, pid: topHit.item.pid };
    result.separatorPids.add(topHit.item.pid);

    // 상단 구분선 이전 단락들 (머리말/잡글)
    for (let i = 0; i < topIndex; i++) {
      const pItem = validParagraphs[i];
      result.prefacePids.add(pItem.pid);
      result.excludedPidMap.set(pItem.pid, {
        matchedSep: topHit.sep,
        isSubsequent: false,
        isPreface: true,
      });
    }

    // 상단 구분선 단락 자체
    result.excludedPidMap.set(topHit.item.pid, {
      matchedSep: topHit.sep,
      isSubsequent: false,
      isPreface: false,
    });

    // 상단 구분선 이후에 또 다른 구분선이 존재하는지 확인 (하단 후기 구분선)
    const remainingHits = separatorHits.slice(topHitIdx + 1);
    if (remainingHits.length > 0) {
      const bottomHit = selectBottomSeparatorHit(remainingHits);
      const lastIndex = bottomHit.index;

      if (lastIndex > topIndex) {
        result.bottomSeparator = { index: lastIndex, sep: bottomHit.sep, pid: bottomHit.item.pid };
        result.separatorPids.add(bottomHit.item.pid);

        // 하단 구분선 단락 자체
        result.excludedPidMap.set(bottomHit.item.pid, {
          matchedSep: bottomHit.sep,
          isSubsequent: false,
          isPreface: false,
        });

        // 하단 구분선 이후 단락들 (후기/작가의 말)
        for (let j = lastIndex + 1; j < N; j++) {
          const nextItem = validParagraphs[j];
          result.afterwordPids.add(nextItem.pid);
          result.excludedPidMap.set(nextItem.pid, {
            matchedSep: bottomHit.sep,
            isSubsequent: true,
            isPreface: false,
          });
        }
      }
    }
  } else {
    // 첫 번째 구분선이 상단이 아닌 경우 -> 본문 중간 장면 전환선을 피해 하단 후기 시작선을 선택
    const bottomHit = selectBottomSeparatorHit(separatorHits);
    const lastIndex = bottomHit.index;
    result.bottomSeparator = { index: lastIndex, sep: bottomHit.sep, pid: bottomHit.item.pid };
    result.separatorPids.add(bottomHit.item.pid);

    // 하단 구분선 단락 자체
    result.excludedPidMap.set(bottomHit.item.pid, {
      matchedSep: bottomHit.sep,
      isSubsequent: false,
      isPreface: false,
    });

    // 첫 번째 유효 단락(lastIndex === 0)이 아닐 때만 그 이후의 모든 단락들을 같이 제외 대상에 포함
    if (lastIndex > 0) {
      for (let j = lastIndex + 1; j < N; j++) {
        const nextItem = validParagraphs[j];
        result.afterwordPids.add(nextItem.pid);
        result.excludedPidMap.set(nextItem.pid, {
          matchedSep: bottomHit.sep,
          isSubsequent: true,
          isPreface: false,
        });
      }
    }
  }

  return result;
}

export function applySeparatorVerification(
  sepAnalysis: SeparatorAnalysis,
  verification: SeparatorVerificationResult | null | undefined
): { releasedTop: boolean; releasedBottom: boolean } {
  let releasedTop = false;
  let releasedBottom = false;
  if (!sepAnalysis || !verification) {
    return { releasedTop, releasedBottom };
  }

  const topDecision = verification.top;
  if (
    topDecision &&
    topDecision.action === 'keep' &&
    sepAnalysis.topSeparator &&
    sepAnalysis.topSeparator.pid === topDecision.pid
  ) {
    const topPid = sepAnalysis.topSeparator.pid;
    sepAnalysis.prefacePids.forEach((pid) => {
      if (!sepAnalysis.afterwordPids.has(pid) && sepAnalysis.bottomSeparator?.pid !== pid) {
        sepAnalysis.excludedPidMap.delete(pid);
      }
    });
    sepAnalysis.prefacePids.clear();
    if (topPid && sepAnalysis.bottomSeparator?.pid !== topPid) {
      sepAnalysis.separatorPids.delete(topPid);
      sepAnalysis.excludedPidMap.delete(topPid);
    }
    sepAnalysis.topSeparator = null;
    releasedTop = true;
  }

  const botDecision = verification.bottom;
  if (
    botDecision &&
    botDecision.action === 'keep' &&
    sepAnalysis.bottomSeparator &&
    sepAnalysis.bottomSeparator.pid === botDecision.pid
  ) {
    const botPid = sepAnalysis.bottomSeparator.pid;
    sepAnalysis.afterwordPids.forEach((pid) => {
      if (!sepAnalysis.prefacePids.has(pid) && sepAnalysis.topSeparator?.pid !== pid) {
        sepAnalysis.excludedPidMap.delete(pid);
      }
    });
    sepAnalysis.afterwordPids.clear();
    if (botPid && sepAnalysis.topSeparator?.pid !== botPid) {
      sepAnalysis.separatorPids.delete(botPid);
      sepAnalysis.excludedPidMap.delete(botPid);
    }
    sepAnalysis.bottomSeparator = null;
    releasedBottom = true;
  }

  return { releasedTop, releasedBottom };
}

export function buildSeparatorCacheSignature(
  separators: string[],
  topSep?: SeparatorMatch | null,
  bottomSep?: SeparatorMatch | null
): string {
  if (!topSep && !bottomSep) {
    return '';
  }
  const sortedSeps = [...(separators || [])].sort().join('\u001f');
  return `${sortedSeps}||T:${topSep?.pid || ''}:${topSep?.sep || ''}||B:${bottomSep?.pid || ''}:${bottomSep?.sep || ''}`;
}

const SEP_VERIFY_CACHE_TTL_MS = 30 * 24 * 60 * 60 * 1000;
interface CachedSepVerifyEntry {
  sig: string;
  verification: SeparatorVerificationResult;
  ts: number;
}
const _sepVerifyMemoryCache = new Map<string, CachedSepVerifyEntry>();

function _hasChromeStorageLocal(): boolean {
  return typeof chrome !== 'undefined' && Boolean(chrome?.storage?.local);
}

export async function loadCachedSeparatorVerification(
  cleanUrl: string,
  sig: string
): Promise<SeparatorVerificationResult | null> {
  if (!cleanUrl || !sig) return null;
  const cacheKey = `sep_verify_${cleanUrl}`;
  const now = Date.now();

  const mem = _sepVerifyMemoryCache.get(cacheKey);
  if (mem) {
    if (mem.sig === sig && now - mem.ts < SEP_VERIFY_CACHE_TTL_MS) {
      return mem.verification;
    }
    if (mem.sig !== sig || now - mem.ts >= SEP_VERIFY_CACHE_TTL_MS) {
      _sepVerifyMemoryCache.delete(cacheKey);
    }
  }

  if (_hasChromeStorageLocal()) {
    try {
      const stored = await chrome.storage.local.get(cacheKey);
      const entry = stored?.[cacheKey] as CachedSepVerifyEntry | undefined;
      if (entry && entry.sig === sig && entry.verification && now - (entry.ts || 0) < SEP_VERIFY_CACHE_TTL_MS) {
        _sepVerifyMemoryCache.set(cacheKey, entry);
        return entry.verification;
      }
    } catch (_) {}
  }
  return null;
}

export async function saveCachedSeparatorVerification(
  cleanUrl: string,
  sig: string,
  verification: SeparatorVerificationResult
): Promise<void> {
  if (!cleanUrl || !sig || !verification) return;
  const cacheKey = `sep_verify_${cleanUrl}`;
  const entry: CachedSepVerifyEntry = {
    sig,
    verification,
    ts: Date.now(),
  };
  _sepVerifyMemoryCache.set(cacheKey, entry);
  if (_hasChromeStorageLocal()) {
    try {
      await chrome.storage.local.set({ [cacheKey]: entry });
    } catch (_) {}
  }
}

export async function clearCachedSeparatorVerification(cleanUrl: string): Promise<void> {
  if (!cleanUrl) return;
  const cacheKey = `sep_verify_${cleanUrl}`;
  _sepVerifyMemoryCache.delete(cacheKey);
  if (_hasChromeStorageLocal()) {
    try {
      await chrome.storage.local.remove(cacheKey);
    } catch (_) {}
  }
}

export async function requestSeparatorVerification(params: {
  url: string;
  novelTitle?: string;
  episodeTitle?: string;
  paragraphs: Array<{ pid: string; text: string }>;
  topSep?: SeparatorMatch | null;
  bottomSep?: SeparatorMatch | null;
}): Promise<SeparatorVerificationResult | null> {
  if (!params.topSep && !params.bottomSep) return null;
  const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), 12000) : null;
  try {
    const resp = await serverFetch('http://127.0.0.1:8001/api/decisions/realtime/precheck', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      signal: controller?.signal,
      body: JSON.stringify({
        url: params.url,
        novel_title: params.novelTitle || '',
        episode_title: params.episodeTitle || '',
        paragraphs: params.paragraphs,
        has_saved_separators: true,
        top_sep_matched: Boolean(params.topSep),
        bottom_sep_matched: Boolean(params.bottomSep),
        enable_separator_detect: false,
        enable_skip_non_story: false,
        enable_inline_noise_filter: false,
        enable_separator_verify: true,
        matched_top_sep:
          params.topSep && params.topSep.pid
            ? {
                pid: params.topSep.pid,
                sep: params.topSep.sep,
                index: params.topSep.index,
                is_symbol_only: isSymbolOnlySeparator(params.topSep.sep),
              }
            : null,
        matched_bottom_sep:
          params.bottomSep && params.bottomSep.pid
            ? {
                pid: params.bottomSep.pid,
                sep: params.bottomSep.sep,
                index: params.bottomSep.index,
                is_symbol_only: isSymbolOnlySeparator(params.bottomSep.sep),
              }
            : null,
      }),
    });
    if (!resp.ok) return null;
    const data = await resp.json();
    if (data?.skipped_precheck) return null;
    if (!data?.verified_top_sep && !data?.verified_bottom_sep) return null;
    return {
      top: data.verified_top_sep || null,
      bottom: data.verified_bottom_sep || null,
    };
  } catch (e) {
    console.warn('[requestSeparatorVerification] Failed (fail-open):', e);
    return null;
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

export async function loadNovelSeparators(novelTitle: string): Promise<SeparatorConfig> {
  const title = novelTitle || '기본 소설';
  try {
    const resp = await serverFetch(`http://127.0.0.1:8001/api/separators?novel_title=${encodeURIComponent(title)}`);
    if (resp.ok) {
      const data = await resp.json();
      const config: SeparatorConfig = {
        useDefaults: data.use_defaults,
        customSeparators: data.custom_separators || [],
        effectiveSeparators: data.effective_separators || [],
      };
      const cacheKey = `separators_${title}`;
      chrome.storage.local.set({ [cacheKey]: config });
      return config;
    }
  } catch (e) {
    console.warn('[loadNovelSeparators] Server request failed, falling back to local storage:', e);
  }

  try {
    const cacheKey = `separators_${title}`;
    const stored = await chrome.storage.local.get(cacheKey);
    if (stored[cacheKey]) {
      return stored[cacheKey];
    }
  } catch (e) {
    console.error('[loadNovelSeparators] Local storage get failed:', e);
  }

  return {
    useDefaults: true,
    customSeparators: [],
    effectiveSeparators: [...DEFAULT_GLOBAL_SEPARATORS],
  };
}

export async function saveNovelSeparators(
  novelTitle: string,
  customSeparators: string[],
  useDefaults: boolean
): Promise<SeparatorConfig> {
  const payload = {
    novel_title: novelTitle,
    separators: customSeparators,
    use_defaults: useDefaults,
  };

  let effective: string[] = [];
  if (useDefaults) {
    effective.push(...DEFAULT_GLOBAL_SEPARATORS);
  }
  for (const s of customSeparators) {
    if (!effective.includes(s)) effective.push(s);
  }

  const config: SeparatorConfig = {
    useDefaults,
    customSeparators,
    effectiveSeparators: effective,
  };

  const cacheKey = `separators_${novelTitle}`;
  await chrome.storage.local.set({ [cacheKey]: config });

  try {
    const resp = await serverFetch('http://127.0.0.1:8001/api/separators', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    if (!resp.ok) {
      console.warn('Failed to persist separators to server, stored locally:', resp.status);
    }
  } catch (e) {
    console.warn('[saveNovelSeparators] Server save failed:', e);
  }

  return config;
}

export async function resetNovelSeparators(novelTitle: string): Promise<SeparatorConfig> {
  try {
    await serverFetch(`http://127.0.0.1:8001/api/separators?novel_title=${encodeURIComponent(novelTitle)}`, {
      method: 'DELETE',
    });
  } catch (e) {
    console.warn('Server delete request failed:', e);
  }

  const cacheKey = `separators_${novelTitle}`;
  try {
    await chrome.storage.local.remove(cacheKey);
  } catch (_) {}

  return {
    useDefaults: true,
    customSeparators: [],
    effectiveSeparators: [...DEFAULT_GLOBAL_SEPARATORS],
  };
}

