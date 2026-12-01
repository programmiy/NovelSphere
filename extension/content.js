"use strict";
(() => {
  var __defProp = Object.defineProperty;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __esm = (fn, res) => function __init() {
    return fn && (res = (0, fn[__getOwnPropNames(fn)[0]])(fn = 0)), res;
  };
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };

  // src/core/api_client.ts
  async function serverFetch(urlOrPath, options) {
    const targetUrl = urlOrPath.startsWith("http") ? urlOrPath : `http://127.0.0.1:8001${urlOrPath.startsWith("/") ? "" : "/"}${urlOrPath}`;
    if (typeof chrome !== "undefined" && chrome.runtime && typeof chrome.runtime.sendMessage === "function") {
      return new Promise((resolve) => {
        chrome.runtime.sendMessage(
          {
            action: "serverFetch",
            url: targetUrl,
            options: {
              method: options?.method || "GET",
              headers: options?.headers,
              body: options?.body
            }
          },
          (resp) => {
            if (chrome.runtime.lastError) {
              const errMsg = chrome.runtime.lastError.message || "Background communication error";
              resolve({
                ok: false,
                status: 0,
                statusText: errMsg,
                error: errMsg,
                json: async () => {
                  throw new Error(errMsg);
                },
                text: async () => errMsg
              });
              return;
            }
            if (!resp) {
              const errMsg = "No response from background service worker";
              resolve({
                ok: false,
                status: 0,
                statusText: errMsg,
                error: errMsg,
                json: async () => {
                  throw new Error(errMsg);
                },
                text: async () => errMsg
              });
              return;
            }
            resolve({
              ok: resp.ok,
              status: resp.status,
              statusText: resp.statusText || "",
              error: resp.error,
              json: async () => {
                if (resp.data !== null && resp.data !== void 0) {
                  return resp.data;
                }
                return JSON.parse(resp.text || "{}");
              },
              text: async () => resp.text || ""
            });
          }
        );
      });
    }
    const directResponse = await fetch(targetUrl, options);
    return {
      ok: directResponse.ok,
      status: directResponse.status,
      statusText: directResponse.statusText,
      json: async () => await directResponse.json(),
      text: async () => await directResponse.text()
    };
  }
  var init_api_client = __esm({
    "src/core/api_client.ts"() {
      "use strict";
    }
  });

  // src/core/separators.ts
  var separators_exports = {};
  __export(separators_exports, {
    DEFAULT_GLOBAL_SEPARATORS: () => DEFAULT_GLOBAL_SEPARATORS,
    PRESET_SEPARATORS: () => PRESET_SEPARATORS,
    analyzeSeparatorSections: () => analyzeSeparatorSections,
    applySeparatorVerification: () => applySeparatorVerification,
    buildSeparatorCacheSignature: () => buildSeparatorCacheSignature,
    checkSeparatorMatch: () => checkSeparatorMatch,
    clearCachedSeparatorVerification: () => clearCachedSeparatorVerification,
    isSymbolOnlySeparator: () => isSymbolOnlySeparator,
    loadCachedSeparatorVerification: () => loadCachedSeparatorVerification,
    loadNovelSeparators: () => loadNovelSeparators,
    requestSeparatorVerification: () => requestSeparatorVerification,
    resetNovelSeparators: () => resetNovelSeparators,
    saveCachedSeparatorVerification: () => saveCachedSeparatorVerification,
    saveNovelSeparators: () => saveNovelSeparators
  });
  function isSymbolOnlySeparator(sep) {
    if (!sep || sep === "\u2014 (em-dash)" || sep === "^[\\s\u2014]+$") {
      return true;
    }
    return !SEPARATOR_WORD_CHAR_RE.test(sep);
  }
  function selectBottomSeparatorHit(candidates) {
    if (candidates.length === 1) {
      return candidates[0];
    }
    const firstTextIdx = candidates.findIndex((h) => !isSymbolOnlySeparator(h.sep));
    if (firstTextIdx !== -1) {
      let chosenIdx2 = firstTextIdx;
      while (chosenIdx2 > 0 && isSymbolOnlySeparator(candidates[chosenIdx2 - 1].sep) && candidates[chosenIdx2].index - candidates[chosenIdx2 - 1].index <= 2) {
        chosenIdx2 -= 1;
      }
      return candidates[chosenIdx2];
    }
    let chosenIdx = candidates.length - 1;
    while (chosenIdx > 0 && candidates[chosenIdx].index - candidates[chosenIdx - 1].index === 1) {
      chosenIdx -= 1;
    }
    return candidates[chosenIdx];
  }
  function checkSeparatorMatch(text, separators) {
    if (!text || !separators || separators.length === 0) return null;
    let strippedPipe = null;
    for (const sep of separators) {
      if (!sep) continue;
      if (sep === "\u2014 (em-dash)" || sep === "^[\\s\u2014]+$") {
        if (/^[\s—]+$/.test(text)) return sep;
      } else if (text.includes(sep)) {
        return sep;
      } else if (text.includes("\uFF5C") || text.includes("|")) {
        if (strippedPipe === null) {
          strippedPipe = text.replace(_PIPE_RUBY_STRIP_RE, "$1");
        }
        if (strippedPipe.includes(sep)) {
          return sep;
        }
      }
    }
    return null;
  }
  function analyzeSeparatorSections(validParagraphs, separators) {
    const result = {
      prefacePids: /* @__PURE__ */ new Set(),
      afterwordPids: /* @__PURE__ */ new Set(),
      separatorPids: /* @__PURE__ */ new Set(),
      excludedPidMap: /* @__PURE__ */ new Map(),
      topSeparator: null,
      bottomSeparator: null
    };
    if (!validParagraphs || validParagraphs.length === 0 || !separators || separators.length === 0) {
      return result;
    }
    const N = validParagraphs.length;
    const separatorHits = [];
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
    const maxPrefaceCount = Math.max(5, Math.min(15, Math.floor(N * 0.2)));
    const isTopPosition = (idx) => {
      const remainingAfter = N - 1 - idx;
      return idx <= maxPrefaceCount && remainingAfter >= 5 && remainingAfter > idx;
    };
    if (isTopPosition(firstHit.index)) {
      let topHitIdx = 0;
      while (topHitIdx + 1 < separatorHits.length) {
        const nextHit = separatorHits[topHitIdx + 1];
        if (nextHit.index === separatorHits[topHitIdx].index + 1 && isTopPosition(nextHit.index) && isSymbolOnlySeparator(nextHit.sep)) {
          topHitIdx += 1;
        } else {
          break;
        }
      }
      const topHit = separatorHits[topHitIdx];
      const topIndex = topHit.index;
      result.topSeparator = { index: topIndex, sep: topHit.sep, pid: topHit.item.pid };
      result.separatorPids.add(topHit.item.pid);
      for (let i = 0; i < topIndex; i++) {
        const pItem = validParagraphs[i];
        result.prefacePids.add(pItem.pid);
        result.excludedPidMap.set(pItem.pid, {
          matchedSep: topHit.sep,
          isSubsequent: false,
          isPreface: true
        });
      }
      result.excludedPidMap.set(topHit.item.pid, {
        matchedSep: topHit.sep,
        isSubsequent: false,
        isPreface: false
      });
      const remainingHits = separatorHits.slice(topHitIdx + 1);
      if (remainingHits.length > 0) {
        const bottomHit = selectBottomSeparatorHit(remainingHits);
        const lastIndex = bottomHit.index;
        if (lastIndex > topIndex) {
          result.bottomSeparator = { index: lastIndex, sep: bottomHit.sep, pid: bottomHit.item.pid };
          result.separatorPids.add(bottomHit.item.pid);
          result.excludedPidMap.set(bottomHit.item.pid, {
            matchedSep: bottomHit.sep,
            isSubsequent: false,
            isPreface: false
          });
          for (let j = lastIndex + 1; j < N; j++) {
            const nextItem = validParagraphs[j];
            result.afterwordPids.add(nextItem.pid);
            result.excludedPidMap.set(nextItem.pid, {
              matchedSep: bottomHit.sep,
              isSubsequent: true,
              isPreface: false
            });
          }
        }
      }
    } else {
      const bottomHit = selectBottomSeparatorHit(separatorHits);
      const lastIndex = bottomHit.index;
      result.bottomSeparator = { index: lastIndex, sep: bottomHit.sep, pid: bottomHit.item.pid };
      result.separatorPids.add(bottomHit.item.pid);
      result.excludedPidMap.set(bottomHit.item.pid, {
        matchedSep: bottomHit.sep,
        isSubsequent: false,
        isPreface: false
      });
      if (lastIndex > 0) {
        for (let j = lastIndex + 1; j < N; j++) {
          const nextItem = validParagraphs[j];
          result.afterwordPids.add(nextItem.pid);
          result.excludedPidMap.set(nextItem.pid, {
            matchedSep: bottomHit.sep,
            isSubsequent: true,
            isPreface: false
          });
        }
      }
    }
    return result;
  }
  function applySeparatorVerification(sepAnalysis, verification) {
    let releasedTop = false;
    let releasedBottom = false;
    if (!sepAnalysis || !verification) {
      return { releasedTop, releasedBottom };
    }
    const topDecision = verification.top;
    if (topDecision && topDecision.action === "keep" && sepAnalysis.topSeparator && sepAnalysis.topSeparator.pid === topDecision.pid) {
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
    if (botDecision && botDecision.action === "keep" && sepAnalysis.bottomSeparator && sepAnalysis.bottomSeparator.pid === botDecision.pid) {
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
  function buildSeparatorCacheSignature(separators, topSep, bottomSep) {
    if (!topSep && !bottomSep) {
      return "";
    }
    const sortedSeps = [...separators || []].sort().join("");
    return `${sortedSeps}||T:${topSep?.pid || ""}:${topSep?.sep || ""}||B:${bottomSep?.pid || ""}:${bottomSep?.sep || ""}`;
  }
  function _hasChromeStorageLocal() {
    return typeof chrome !== "undefined" && Boolean(chrome?.storage?.local);
  }
  async function loadCachedSeparatorVerification(cleanUrl, sig) {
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
        const entry = stored?.[cacheKey];
        if (entry && entry.sig === sig && entry.verification && now - (entry.ts || 0) < SEP_VERIFY_CACHE_TTL_MS) {
          _sepVerifyMemoryCache.set(cacheKey, entry);
          return entry.verification;
        }
      } catch (_) {
      }
    }
    return null;
  }
  async function saveCachedSeparatorVerification(cleanUrl, sig, verification) {
    if (!cleanUrl || !sig || !verification) return;
    const cacheKey = `sep_verify_${cleanUrl}`;
    const entry = {
      sig,
      verification,
      ts: Date.now()
    };
    _sepVerifyMemoryCache.set(cacheKey, entry);
    if (_hasChromeStorageLocal()) {
      try {
        await chrome.storage.local.set({ [cacheKey]: entry });
      } catch (_) {
      }
    }
  }
  async function clearCachedSeparatorVerification(cleanUrl) {
    if (!cleanUrl) return;
    const cacheKey = `sep_verify_${cleanUrl}`;
    _sepVerifyMemoryCache.delete(cacheKey);
    if (_hasChromeStorageLocal()) {
      try {
        await chrome.storage.local.remove(cacheKey);
      } catch (_) {
      }
    }
  }
  async function requestSeparatorVerification(params) {
    if (!params.topSep && !params.bottomSep) return null;
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timer = controller ? setTimeout(() => controller.abort(), 12e3) : null;
    try {
      const resp = await serverFetch("http://127.0.0.1:8001/api/decisions/realtime/precheck", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: controller?.signal,
        body: JSON.stringify({
          url: params.url,
          novel_title: params.novelTitle || "",
          episode_title: params.episodeTitle || "",
          paragraphs: params.paragraphs,
          has_saved_separators: true,
          top_sep_matched: Boolean(params.topSep),
          bottom_sep_matched: Boolean(params.bottomSep),
          enable_separator_detect: false,
          enable_skip_non_story: false,
          enable_inline_noise_filter: false,
          enable_separator_verify: true,
          matched_top_sep: params.topSep && params.topSep.pid ? {
            pid: params.topSep.pid,
            sep: params.topSep.sep,
            index: params.topSep.index,
            is_symbol_only: isSymbolOnlySeparator(params.topSep.sep)
          } : null,
          matched_bottom_sep: params.bottomSep && params.bottomSep.pid ? {
            pid: params.bottomSep.pid,
            sep: params.bottomSep.sep,
            index: params.bottomSep.index,
            is_symbol_only: isSymbolOnlySeparator(params.bottomSep.sep)
          } : null
        })
      });
      if (!resp.ok) return null;
      const data = await resp.json();
      if (data?.skipped_precheck) return null;
      if (!data?.verified_top_sep && !data?.verified_bottom_sep) return null;
      return {
        top: data.verified_top_sep || null,
        bottom: data.verified_bottom_sep || null
      };
    } catch (e) {
      console.warn("[requestSeparatorVerification] Failed (fail-open):", e);
      return null;
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }
  async function loadNovelSeparators(novelTitle) {
    const title = novelTitle || "\uAE30\uBCF8 \uC18C\uC124";
    try {
      const resp = await serverFetch(`http://127.0.0.1:8001/api/separators?novel_title=${encodeURIComponent(title)}`);
      if (resp.ok) {
        const data = await resp.json();
        const config = {
          useDefaults: data.use_defaults,
          customSeparators: data.custom_separators || [],
          effectiveSeparators: data.effective_separators || []
        };
        const cacheKey = `separators_${title}`;
        chrome.storage.local.set({ [cacheKey]: config });
        return config;
      }
    } catch (e) {
      console.warn("[loadNovelSeparators] Server request failed, falling back to local storage:", e);
    }
    try {
      const cacheKey = `separators_${title}`;
      const stored = await chrome.storage.local.get(cacheKey);
      if (stored[cacheKey]) {
        return stored[cacheKey];
      }
    } catch (e) {
      console.error("[loadNovelSeparators] Local storage get failed:", e);
    }
    return {
      useDefaults: true,
      customSeparators: [],
      effectiveSeparators: [...DEFAULT_GLOBAL_SEPARATORS]
    };
  }
  async function saveNovelSeparators(novelTitle, customSeparators, useDefaults) {
    const payload = {
      novel_title: novelTitle,
      separators: customSeparators,
      use_defaults: useDefaults
    };
    let effective = [];
    if (useDefaults) {
      effective.push(...DEFAULT_GLOBAL_SEPARATORS);
    }
    for (const s of customSeparators) {
      if (!effective.includes(s)) effective.push(s);
    }
    const config = {
      useDefaults,
      customSeparators,
      effectiveSeparators: effective
    };
    const cacheKey = `separators_${novelTitle}`;
    await chrome.storage.local.set({ [cacheKey]: config });
    try {
      const resp = await serverFetch("http://127.0.0.1:8001/api/separators", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (!resp.ok) {
        console.warn("Failed to persist separators to server, stored locally:", resp.status);
      }
    } catch (e) {
      console.warn("[saveNovelSeparators] Server save failed:", e);
    }
    return config;
  }
  async function resetNovelSeparators(novelTitle) {
    try {
      await serverFetch(`http://127.0.0.1:8001/api/separators?novel_title=${encodeURIComponent(novelTitle)}`, {
        method: "DELETE"
      });
    } catch (e) {
      console.warn("Server delete request failed:", e);
    }
    const cacheKey = `separators_${novelTitle}`;
    try {
      await chrome.storage.local.remove(cacheKey);
    } catch (_) {
    }
    return {
      useDefaults: true,
      customSeparators: [],
      effectiveSeparators: [...DEFAULT_GLOBAL_SEPARATORS]
    };
  }
  var DEFAULT_GLOBAL_SEPARATORS, PRESET_SEPARATORS, _PIPE_RUBY_STRIP_RE, SEPARATOR_WORD_CHAR_RE, SEP_VERIFY_CACHE_TTL_MS, _sepVerifyMemoryCache;
  var init_separators = __esm({
    "src/core/separators.ts"() {
      "use strict";
      init_api_client();
      DEFAULT_GLOBAL_SEPARATORS = [
        "\uFF1C\u3042\u3068\u304C\u304D\uFF1E",
        "&lt;\u3042\u3068\u304C\u304D&gt;",
        "\u3010\u3042\u3068\u304C\u304D\u3011",
        "\u3042\u3068\u304C\u304D",
        "\uFF1C\u89E3\u8AAC\uFF1E",
        "\u3010\u5927\u4E8B\u306A\u304A\u77E5\u3089\u305B\u3011",
        "\u3010\u5BA3\u4F1D\u3011",
        "\u304A\u8AAD\u307F\u9802\u304D\u3042\u308A\u304C\u3068\u3046\u3054\u3056\u3044\u307E\u3059\uFF01"
      ];
      PRESET_SEPARATORS = [
        { name: "\u25CE\u25CE\u25CE", sep: "\u25CE\u25CE\u25CE" },
        { name: "----------", sep: "----------" },
        { name: "++", sep: "++" },
        { name: "\u3000\u2606\u2606\u2606\u2606\u2606", sep: "\u3000\u2606\u2606\u2606\u2606\u2606" },
        { name: "\u2015\u2015\u2015\u2015", sep: "\u2015\u2015\u2015\u2015" },
        { name: "***", sep: "***" },
        { name: "\u25C6\u25C7\u25C6\u25C7", sep: "\u25C6\u25C7\u25C6\u25C7" },
        { name: "\u25C7\u25C6\u25C7\u25C6", sep: "\u25C7\u25C6\u25C7\u25C6" },
        { name: "\uFF0A\uFF0A\uFF0A", sep: "\uFF0A\uFF0A\uFF0A" }
      ];
      _PIPE_RUBY_STRIP_RE = /[|｜]([^|｜《》\r\n]+)《[^《》\r\n]+》/g;
      SEPARATOR_WORD_CHAR_RE = /[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf\uac00-\ud7a3A-Za-z0-9\uff10-\uff19\uff21-\uff3a\uff41-\uff5a]/;
      SEP_VERIFY_CACHE_TTL_MS = 30 * 24 * 60 * 60 * 1e3;
      _sepVerifyMemoryCache = /* @__PURE__ */ new Map();
    }
  });

  // src/core/state.ts
  var ExtensionState, state;
  var init_state = __esm({
    "src/core/state.ts"() {
      "use strict";
      init_separators();
      ExtensionState = class {
        // 번역 수명주기 상태
        hasScannedForPTags = false;
        isTranslationCancelled = false;
        resolveResume = null;
        translationCache = /* @__PURE__ */ new Map();
        exclusionSet = /* @__PURE__ */ new Set();
        isPageApplied = false;
        translationsLoadedPromise = null;
        userDeletedTranslationPids = /* @__PURE__ */ new Set();
        manualExcludedPids = /* @__PURE__ */ new Set();
        // ⚡ hdTrans 폴백 트리거 (마지막 번역 꾸러미를 진행한 이후 발생하는 모든 번역은 로컬 hdTrans로 전환, 새 페이지/다음 회차 번역시 갱신)
        isAfterLastChunk = false;
        // 소설 및 구분선 상태
        currentNovelTitle = "";
        activeSeparators = [...DEFAULT_GLOBAL_SEPARATORS];
        separatorConfig = {
          useDefaults: true,
          customSeparators: [],
          effectiveSeparators: [...DEFAULT_GLOBAL_SEPARATORS]
        };
        separatorExcludedItems = [];
        // 알림 센터 검수 상태
        reviewTargetsData = null;
        reviewTargetPids = /* @__PURE__ */ new Set();
        isReviewSession = false;
        // ⚡ 쾌속모드 상태
        isTurboMode = false;
        turboCutoffHour = null;
        turboTargetTimestamp = 0;
        turboAbortedOnLoad = false;
        currentDelayResolver = null;
        currentDelayStart = 0;
        // 🤖 실시간 디시전 AI 보조 상태 (#1, #4, A-5, B-8, B-9)
        enableRealtimeDecisions = true;
        enableSkipNonStoryEpisode = true;
        // 원격 제어 및 관찰 상태
        inflight = 0;
        remoteNextPending = false;
        nextDeadlineTimer = null;
        lastLogText = "";
        censorSplitUntil = 0;
        retryDelayUntil = 0;
        activeDelayFn = null;
        lastServerRpmStatus = null;
        // 원격 제어 핸들러 주입
        onNextEpisode = null;
        onPrevEpisode = null;
        onRetranslate = null;
        onResumeTranslation = null;
        onStartTranslation = null;
        onToggleTurboMode = null;
        onExtractEpisodeTitle = null;
        onRefreshSeparators = null;
        reportIntervalTimer = null;
        constructor() {
          this.startStatusReporting();
        }
        isPidExcluded(pid, originalText) {
          if (this.manualExcludedPids.has(String(pid))) return true;
          if (originalText) {
            const cleaned = originalText.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC").trim();
            if (this.exclusionSet.has(cleaned) || this.exclusionSet.has(originalText.trim())) {
              return true;
            }
          }
          return false;
        }
        isReviewMode() {
          const hasHash = typeof window !== "undefined" && window.location && window.location.hash.includes("lanovel_review");
          return this.isReviewSession || hasHash || Boolean(this.reviewTargetPids && this.reviewTargetPids.size > 0);
        }
        recordLog(message) {
          const text = String(message || "");
          this.lastLogText = text.slice(0, 120);
          if (text.includes("\uBB38\uC7A5 \uBD84\uD560 \uC7AC\uC2DC\uB3C4") || text.includes("\uAC80\uC5F4 \uAC10\uC9C0")) {
            this.censorSplitUntil = Date.now() + 2e4;
          }
          const m = text.match(/(\d+)초 후 재시도/);
          if (m) {
            this.retryDelayUntil = Date.now() + parseInt(m[1], 10) * 1e3;
          }
          this.broadcastStatus();
        }
        notifyInflightStart() {
          this.inflight++;
          this.broadcastStatus();
        }
        notifyInflightEnd() {
          this.inflight = Math.max(0, this.inflight - 1);
          this.broadcastStatus();
        }
        computeProgress() {
          const rows = document.querySelectorAll("#translation-table-body tr[data-pid]");
          if (!rows.length) return 0;
          let done = 0;
          rows.forEach((tr) => {
            const cell = tr.querySelector(".translated-text");
            const t = cell ? (cell.textContent || "").trim() : "";
            if (t && !t.includes("\uBC88\uC5ED \uC911") && !t.includes("\uC7AC\uBC88\uC5ED \uC911")) done++;
          });
          return Math.round(done / rows.length * 100);
        }
        delayRemainingSec() {
          let remaining = 0;
          try {
            if (this.currentDelayResolver && this.activeDelayFn) {
              const target = typeof this.activeDelayFn === "function" ? this.activeDelayFn() : this.activeDelayFn;
              remaining = Math.max(remaining, target - (Date.now() - this.currentDelayStart));
            }
          } catch (e) {
          }
          remaining = Math.max(remaining, this.retryDelayUntil - Date.now());
          return Math.max(0, Math.ceil(remaining / 1e3));
        }
        buildStatusPayload() {
          const cancelled = this.isTranslationCancelled;
          const turboAborted = this.turboAbortedOnLoad;
          const delaySec = this.delayRemainingSec();
          let phase = "idle";
          if (turboAborted) phase = "turbo_wait";
          else if (cancelled || this.resolveResume) phase = "paused";
          else if (Date.now() < this.censorSplitUntil && this.inflight > 0) phase = "censor_split";
          else if (delaySec > 0) phase = "delay_wait";
          else if (this.inflight > 0) phase = "translating";
          let chapterTitle = "";
          try {
            chapterTitle = this.onExtractEpisodeTitle && this.onExtractEpisodeTitle() || document.title || "";
          } catch (e) {
            chapterTitle = document.title || "";
          }
          return {
            phase,
            text: this.lastLogText,
            url: window.location.href.split("#")[0],
            book_title: this.currentNovelTitle || "",
            chapter_title: chapterTitle,
            percentage: this.computeProgress(),
            delay_remaining_sec: phase === "delay_wait" ? delaySec : 0,
            next_scheduled: this.remoteNextPending,
            turbo: this.isTurboMode
          };
        }
        broadcastStatus() {
          if (!document.getElementById("jp-translator-sidebar")) return;
          try {
            const payload = this.buildStatusPayload();
            chrome.runtime.sendMessage({ action: "remoteStatus", data: payload }, () => {
              void chrome.runtime.lastError;
            });
          } catch (e) {
          }
        }
        startStatusReporting() {
          if (typeof document === "undefined") return;
          if (this.reportIntervalTimer) clearInterval(this.reportIntervalTimer);
          this.reportIntervalTimer = setInterval(() => {
            this.broadcastStatus();
          }, 2e3);
          if (this.reportIntervalTimer && typeof this.reportIntervalTimer.unref === "function") {
            this.reportIntervalTimer.unref();
          }
        }
        handleRemoteCommand(type, _params = {}) {
          const sidebar = document.getElementById("jp-translator-sidebar");
          if (!sidebar) return { ok: false, message: "\uC774 \uD0ED\uC740 \uBC88\uC5ED \uD398\uC774\uC9C0\uAC00 \uC544\uB2D9\uB2C8\uB2E4." };
          switch (type) {
            case "next":
              if (this.inflight > 0) {
                this.remoteNextPending = true;
                return { ok: true, message: "\uD604\uC7AC \uD654 \uBC88\uC5ED\uC774 \uB05D\uB098\uBA74 \uB2E4\uC74C \uD654\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4." };
              }
              if (this.isTranslationCancelled) {
                this.remoteNextPending = true;
                return { ok: true, message: "\uC77C\uC2DC\uC815\uC9C0 \uC0C1\uD0DC\uC785\uB2C8\uB2E4. \uC7AC\uAC1C \uD6C4 \uBC88\uC5ED\uC774 \uB05D\uB098\uBA74 \uC774\uB3D9\uD569\uB2C8\uB2E4." };
              }
              if (this.onNextEpisode) return this.onNextEpisode();
              return { ok: false, message: "\uB2E4\uC74C \uD654 \uC774\uB3D9 \uD578\uB4E4\uB7EC\uAC00 \uB4F1\uB85D\uB418\uC9C0 \uC54A\uC558\uC2B5\uB2C8\uB2E4." };
            case "cancel_next":
              this.remoteNextPending = false;
              if (this.nextDeadlineTimer) {
                clearTimeout(this.nextDeadlineTimer);
                this.nextDeadlineTimer = null;
              }
              return { ok: true, message: "\uB2E4\uC74C\uD654 \uC608\uC57D\uC744 \uCDE8\uC18C\uD588\uC2B5\uB2C8\uB2E4." };
            case "prev":
              if (this.onPrevEpisode) return this.onPrevEpisode();
              return { ok: false, message: "\uC774\uC804 \uD654 \uC774\uB3D9 \uD578\uB4E4\uB7EC\uAC00 \uB4F1\uB85D\uB418\uC9C0 \uC54A\uC558\uC2B5\uB2C8\uB2E4." };
            case "pause":
              if (this.isTranslationCancelled) return { ok: true, message: "\uC774\uBBF8 \uC77C\uC2DC\uC815\uC9C0 \uC0C1\uD0DC\uC785\uB2C8\uB2E4." };
              this.isTranslationCancelled = true;
              const stopBtn = document.getElementById("stop-translation-btn");
              if (stopBtn) stopBtn.click();
              this.broadcastStatus();
              return { ok: true, message: "\uC77C\uC2DC\uC815\uC9C0\uD588\uC2B5\uB2C8\uB2E4." };
            case "resume":
              if (this.resolveResume) {
                const resumeBtn = document.getElementById("resume-translation-btn");
                if (resumeBtn) resumeBtn.click();
                this.broadcastStatus();
                return { ok: true, message: "\uBC88\uC5ED\uC744 \uC7AC\uAC1C\uD569\uB2C8\uB2E4." };
              }
              if (this.isTranslationCancelled) {
                this.isTranslationCancelled = false;
                const retryBtn = document.getElementById("retry-translation-btn");
                if (retryBtn) retryBtn.style.display = "none";
                if (this.onStartTranslation) {
                  this.onStartTranslation(false);
                  this.broadcastStatus();
                  return { ok: true, message: "\uB0A8\uC740 \uBB38\uC7A5\uBD80\uD130 \uBC88\uC5ED\uC744 \uB2E4\uC2DC \uC2DC\uC791\uD569\uB2C8\uB2E4." };
                }
              }
              return { ok: true, message: "\uC774\uBBF8 \uC9C4\uD589 \uC911\uC785\uB2C8\uB2E4." };
            case "turbo_on":
              if (this.onToggleTurboMode) this.onToggleTurboMode(true, true);
              this.broadcastStatus();
              return { ok: true, message: "\uD130\uBCF4 \uBAA8\uB4DC\uB97C \uCF30\uC2B5\uB2C8\uB2E4." };
            case "turbo_off":
              if (this.onToggleTurboMode) this.onToggleTurboMode(false, true);
              this.broadcastStatus();
              return { ok: true, message: "\uD130\uBCF4 \uBAA8\uB4DC\uB97C \uAED0\uC2B5\uB2C8\uB2E4." };
            case "retranslate":
              if (this.onRetranslate) return this.onRetranslate();
              const retryEl = document.getElementById("retry-translation-btn");
              if (retryEl) {
                retryEl.click();
                return { ok: true, message: "\uD604\uC7AC \uD654 \uC804\uCCB4 \uC7AC\uBC88\uC5ED\uC744 \uC2DC\uC791\uD569\uB2C8\uB2E4." };
              }
              return { ok: false, message: "\uC7AC\uBC88\uC5ED \uBC84\uD2BC\uC744 \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4." };
            case "refresh_separators": {
              const reqTitle = String(_params && _params.novel_title || "").trim();
              if (reqTitle && this.currentNovelTitle && reqTitle !== this.currentNovelTitle) {
                return { ok: true, message: "\uB2E4\uB978 \uC791\uD488 \uD0ED\uC774\uBBC0\uB85C \uAD6C\uBD84\uC120 \uB3D9\uAE30\uD654\uB97C \uAC74\uB108\uB701\uB2C8\uB2E4." };
              }
              if (this.onRefreshSeparators) {
                void this.onRefreshSeparators(reqTitle || void 0);
                return { ok: true, message: "\uC0C8 \uAD6C\uBD84\uC120 \uC124\uC815\uC744 \uD604\uC7AC \uD398\uC774\uC9C0\uC5D0 \uBC18\uC601\uD569\uB2C8\uB2E4." };
              }
              return { ok: false, message: "\uAD6C\uBD84\uC120 \uAC31\uC2E0 \uD578\uB4E4\uB7EC\uAC00 \uC900\uBE44\uB418\uC9C0 \uC54A\uC558\uC2B5\uB2C8\uB2E4." };
            }
            default:
              return { ok: false, message: `\uC774 \uD0ED\uC5D0\uC11C \uCC98\uB9AC\uD558\uC9C0 \uC54A\uB294 \uBA85\uB839: ${type}` };
          }
        }
      };
      state = new ExtensionState();
    }
  });

  // src/scrapers/kakuyomu.ts
  var KakuyomuScraper;
  var init_kakuyomu = __esm({
    "src/scrapers/kakuyomu.ts"() {
      "use strict";
      KakuyomuScraper = class {
        name = "kakuyomu";
        matches(_url, host) {
          return host.includes("kakuyomu.jp");
        }
        detectNovelTitle() {
          const heading = document.querySelector(
            'h1[class*="WorkHeader"], h1[class*="Title"], .widget-toc-main-title, header h1, h1'
          );
          if (heading && heading.textContent && heading.textContent.trim()) {
            return heading.textContent.trim();
          }
          const workLink = Array.from(document.querySelectorAll('header a[href*="/works/"]')).find((a) => {
            const txt = (a.textContent || "").trim();
            const aria = a.getAttribute("aria-label") || "";
            const href = a.getAttribute("href") || "";
            return txt && !txt.includes("\u9589\u3058\u308B") && !aria.includes("\u9589\u3058\u308B") && !txt.includes("\u76EE\u6B21") && !txt.includes("TOP") && /\/works\/\d+$/.test(href.split("?")[0]);
          }) || document.querySelector('a[href^="/works/"][class*="Title"]') || document.querySelector('header a[class*="workTitle"]');
          if (workLink && workLink.textContent && workLink.textContent.trim()) {
            const candidate = workLink.textContent.trim();
            if (candidate && !candidate.includes("\u9589\u3058\u308B")) {
              return candidate;
            }
          }
          const titleText = document.title.replace(/\s*-\s*カクヨム.*$/i, "").trim();
          const parts = titleText.split(/\s*-\s*/);
          if (parts.length > 1) {
            let novelPart = parts[parts.length - 1].trim();
            novelPart = novelPart.replace(/（[^）]+）$/, "").trim();
            novelPart = novelPart.replace(/\([^)]+\)$/, "").trim();
            if (novelPart && !novelPart.includes("\u9589\u3058\u308B")) return novelPart;
          } else if (parts.length > 0 && parts[0].trim()) {
            return parts[0].trim();
          }
          return null;
        }
        extractEpisodeTitle() {
          const candidates = Array.from(
            document.querySelectorAll(
              '#contentMain-header .widget-episodeTitle, #contentMain-header p, .widget-episodeTitle, [class*="widget-episodeTitle"], h2.widget-episodeTitle, h2[class*="episodeTitle"]'
            )
          );
          for (const el of candidates) {
            if (!el.closest("a") && !el.closest("#contentMain-readPreviousEpisode") && !el.closest("#contentMain-readNextEpisode") && !el.closest('[class*="pager"]') && !el.closest('[class*="episodeNavigation"]')) {
              const txt = (el.textContent || "").trim();
              if (txt) return txt;
            }
          }
          if (document.title) {
            const clean = document.title.replace(/\s*-\s*カクヨム.*$/i, "").trim();
            const parts = clean.split(/\s*-\s*/);
            if (parts.length > 1 && parts[0].trim()) {
              return parts[0].trim();
            }
            if (parts[0].trim()) return parts[0].trim();
          }
          return "";
        }
        getWorkKey(url) {
          const match = url.match(/\/works\/(\d+)/);
          return match ? `kakuyomu_${match[1]}` : null;
        }
        isTocPage(_url, path) {
          if (path.includes("/episodes/")) {
            return false;
          }
          if (typeof document !== "undefined") {
            if (document.querySelector('.widget-episodeBody, [class*="Episode_body"], [class*="episodeBody"]')) {
              return false;
            }
            if (document.querySelector(
              '.widget-toc-episode, [class*="WorkTocSection"], [class*="WorkToc"], a[href*="/works/"][href*="/episodes/"]'
            )) {
              return true;
            }
          }
          return /\/works\/\d+\/?$/.test(path);
        }
        findNextEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.getElementById("contentMain-nextEpisode") || document.querySelector("a.widget-episodeNavigation-next") || document.querySelector("#contentMain-readNextEpisode") || document.querySelector("a.js-read-next-episode") || document.querySelector('a[data-link-click-action-name="WorksEpisodesEpisodeFooterNextEpisode"]') || document.querySelector('a[class*="nextEpisode"], a[class*="NextEpisode"]');
          if (direct && direct.href) return direct;
          const candidates = Array.from(document.querySelectorAll('a[href*="/episodes/"]'));
          const found = candidates.find((a) => (a.textContent || "").includes("\u6B21\u306E\u30A8\u30D4\u30BD\u30FC\u30C9") || (a.textContent || "").includes("\u6B21\u3078"));
          if (found && found.href) return found;
          const relNext = document.querySelector('a[rel="next"], link[rel="next"]');
          if (relNext && relNext.href) return relNext;
          return null;
        }
        findPrevEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.getElementById("contentMain-previousEpisode") || document.querySelector("a.widget-episodeNavigation-previous") || document.querySelector('a[class*="previousEpisode"], a[class*="PreviousEpisode"]');
          if (direct && direct.href) return direct;
          const candidates = Array.from(document.querySelectorAll('a[href*="/episodes/"]'));
          const found = candidates.find((a) => (a.textContent || "").includes("\u524D\u306E\u30A8\u30D4\u30BD\u30FC\u30C9") || (a.textContent || "").includes("\u524D\u3078"));
          if (found && found.href) return found;
          return null;
        }
        findTocLink() {
          if (typeof document === "undefined") return null;
          const links = Array.from(
            document.querySelectorAll(
              'header a[href*="/works/"], a.widget-toc-main-title, a[class*="workTitle"], a[class*="WorkHeader"], a[href*="/works/"]'
            )
          );
          const found = links.find((a) => /\/works\/\d+\/?$/.test((a.getAttribute("href") || "").split("?")[0]));
          return found || null;
        }
        getTocEpisodes(rootDoc = document) {
          const nextDataScript = rootDoc.querySelector("#__NEXT_DATA__");
          if (nextDataScript && nextDataScript.textContent) {
            try {
              const nextData = JSON.parse(nextDataScript.textContent);
              const apollo = nextData?.props?.pageProps?.__APOLLO_STATE__ || nextData?.props?.apolloState || {};
              let workId = nextData?.query?.workId;
              let mainWork = workId ? apollo[`Work:${workId}`] : null;
              if (!mainWork || !mainWork.tableOfContentsV2) {
                for (const key of Object.keys(apollo)) {
                  if (key.startsWith("Work:") && apollo[key]?.tableOfContentsV2) {
                    mainWork = apollo[key];
                    workId = mainWork.id || key.replace("Work:", "");
                    break;
                  }
                }
              }
              if (mainWork && mainWork.tableOfContentsV2 && workId) {
                const episodes = [];
                const toc = mainWork.tableOfContentsV2;
                const domElements = Array.from(
                  rootDoc.querySelectorAll('a[href*="/works/"][href*="/episodes/"]')
                );
                const elementMap = /* @__PURE__ */ new Map();
                domElements.forEach((el) => {
                  const rawHref = el.getAttribute("href") || el.href || "";
                  const clean = rawHref.split("#")[0].split("?")[0];
                  const epMatch = clean.match(/\/episodes\/(\d+)/);
                  if (epMatch) {
                    elementMap.set(epMatch[1], el);
                  }
                });
                if (Array.isArray(toc)) {
                  for (const itemRef of toc) {
                    const refKey = itemRef?.__ref;
                    if (!refKey) continue;
                    const chapterOrEp = apollo[refKey];
                    if (!chapterOrEp) continue;
                    if (chapterOrEp.__typename === "TableOfContentsChapter") {
                      const epUnions = chapterOrEp.episodeUnions || [];
                      for (const epRef of epUnions) {
                        const epKey = epRef?.__ref;
                        if (!epKey) continue;
                        const ep = apollo[epKey];
                        if (ep && ep.id) {
                          const epId = String(ep.id);
                          episodes.push({
                            element: elementMap.get(epId),
                            url: `https://kakuyomu.jp/works/${workId}/episodes/${epId}`,
                            title: ep.title || "\uC81C\uBAA9 \uC5C6\uC74C"
                          });
                        }
                      }
                    } else if (chapterOrEp.__typename === "Episode" && chapterOrEp.id) {
                      const epId = String(chapterOrEp.id);
                      episodes.push({
                        element: elementMap.get(epId),
                        url: `https://kakuyomu.jp/works/${workId}/episodes/${epId}`,
                        title: chapterOrEp.title || "\uC81C\uBAA9 \uC5C6\uC74C"
                      });
                    }
                  }
                }
                if (episodes.length > 0) {
                  return episodes;
                }
              }
            } catch (e) {
              console.warn("[LANOVEL] \uCE74\uCFE0\uC694\uBB34 __NEXT_DATA__ \uD30C\uC2F1 \uC2E4\uD328, DOM \uD3F4\uBC31\uC744 \uC2DC\uB3C4\uD569\uB2C8\uB2E4:", e);
            }
          }
          let elements = Array.from(
            rootDoc.querySelectorAll(
              'a[class*="WorkTocSection_link"], [class*="WorkTocSection"] a, .widget-toc-episode a, a.widget-toc-episode-episodeTitle, [class*="widget-toc-episode"] a'
            )
          );
          if (!elements.length) {
            elements = Array.from(
              rootDoc.querySelectorAll('a[href*="/works/"][href*="/episodes/"]')
            ).filter((a) => {
              const isHeaderButton = a.closest("header") || a.closest(".widget-workCard-actions") || a.closest('[class*="ReadButton"]') || (a.textContent || "").includes("1\u8A71\u76EE\u304B\u3089\u8AAD\u3080");
              return !isHeaderButton && (a.getAttribute("href") || a.href);
            });
          }
          return elements.map((el) => {
            const titleEl = el.querySelector(
              '[class*="WorkTocSection_title"], .widget-toc-episode-episodeTitle, [class*="episodeTitle"]'
            );
            let title = titleEl && titleEl.textContent ? titleEl.textContent.trim() : (el.textContent || "").trim();
            title = title.replace(/\s*\d{4}年\d{1,2}月\d{1,2}日.*$/, "").trim();
            const rawHref = el.getAttribute("href") || el.href || "";
            const fullUrl = rawHref.startsWith("http") ? rawHref : `https://kakuyomu.jp${rawHref.startsWith("/") ? "" : "/"}${rawHref}`;
            return {
              element: el,
              url: fullUrl.split("#")[0],
              title: title || "\uC81C\uBAA9 \uC5C6\uC74C"
            };
          });
        }
      };
    }
  });

  // src/scrapers/syosetu.ts
  var SyosetuScraper;
  var init_syosetu = __esm({
    "src/scrapers/syosetu.ts"() {
      "use strict";
      SyosetuScraper = class {
        name = "syosetu";
        matches(_url, host) {
          return host.includes("syosetu.com");
        }
        detectNovelTitle() {
          if (typeof document === "undefined") return null;
          const candidates = Array.from(
            document.querySelectorAll(
              ".c-announce:not(.c-announce--note) a, .novel_title a, a.p-novel__series-link, .p-novel__series-link a, a.margin_r20"
            )
          );
          for (const a of candidates) {
            const rawHref = a.getAttribute("href") || a.href || "";
            const clean = rawHref.split("?")[0].split("#")[0];
            if (!/(login|novelview|infotop|notice|mypage)/i.test(clean) && /^\/?(https?:\/\/[^\/]+)?\/?n\d+[a-z]+\/?$/i.test(clean)) {
              const text = (a.textContent || "").trim();
              if (text) return text;
            }
          }
          const novelLink = document.querySelector(".p-novel__series-link") || document.querySelector(".novel_title") || document.querySelector("a.margin_r20");
          if (novelLink && novelLink.textContent && novelLink.textContent.trim()) {
            return novelLink.textContent.trim();
          }
          const parts = document.title.split(/\s*-\s*/);
          if (parts.length > 1) {
            return parts[parts.length - 1].trim();
          } else if (parts.length > 0 && parts[0].trim()) {
            return parts[0].trim();
          }
          return null;
        }
        extractEpisodeTitle() {
          if (typeof document === "undefined") return "";
          const epEl = document.querySelector('.p-novel__title, .novel_subtitle, [class*="novel__title"]');
          if (epEl && !epEl.closest("a") && epEl.textContent && epEl.textContent.trim()) {
            return epEl.textContent.trim();
          }
          if (document.title) {
            const clean = document.title.replace(/\s*-\s*(小説家になろう|ノクターンノベルズ|ムーンライトノベルズ|ミッドナイトノベルズ).*$/i, "").trim();
            const parts = clean.split(/\s*-\s*/);
            if (parts.length > 1 && parts[parts.length - 1].trim()) {
              return parts[parts.length - 1].trim();
            }
            if (parts[0].trim()) return parts[0].trim();
          }
          return "";
        }
        getWorkKey(url) {
          const match = url.match(/\/(n\d+[a-z]+)(\/|$)/i);
          return match ? `syosetu_${match[1].toLowerCase()}` : null;
        }
        isTocPage(_url, path) {
          if (typeof document !== "undefined" && document.querySelector(".p-novel__body, #novel_honbun, .p-novel__text")) {
            return false;
          }
          return /\/n[a-z0-9]+\/?$/i.test(path) && !/\/\d+\/?$/.test(path) || typeof document !== "undefined" && !!document.querySelector(".p-eplist, .index_box");
        }
        findNextEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.querySelector(".c-pager__item--next") || document.querySelector("a.novel_bn_next") || document.querySelector(".novel_bn a.c-pager__item--next") || document.querySelector("a.c-pager__item.c-pager__item--next") || document.querySelector("a.novelview_pager-next");
          if (direct && direct.href) return direct;
          const links = Array.from(document.querySelectorAll(".novel_bn a, .c-pager a, a.c-pager__item"));
          const found = links.find((a) => (a.textContent || "").includes("\u6B21\u3078"));
          return found || null;
        }
        findPrevEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.querySelector(".c-pager__item--before") || document.querySelector("a.novel_bn_prev");
          if (direct && direct.href) return direct;
          const links = Array.from(document.querySelectorAll(".novel_bn a, .c-pager a, a.c-pager__item"));
          const found = links.find((a) => (a.textContent || "").includes("\u524D\u3078"));
          return found || null;
        }
        findTocLink() {
          if (typeof document === "undefined") return null;
          const pagerLinks = Array.from(
            document.querySelectorAll(".c-pager a, a.c-pager__item, .novel_bn a")
          );
          const tocPagerLink = pagerLinks.find((a) => (a.textContent || "").includes("\u76EE\u6B21"));
          if (tocPagerLink && tocPagerLink.href) {
            return tocPagerLink;
          }
          const candidates = Array.from(
            document.querySelectorAll(
              ".c-announce:not(.c-announce--note) a, .novel_title a, a.p-novel__series-link, .p-novel__series-link a"
            )
          );
          for (const a of candidates) {
            const rawHref = a.getAttribute("href") || a.href || "";
            const clean = rawHref.split("?")[0].split("#")[0];
            if (!/(login|novelview|infotop|notice|mypage)/i.test(clean) && /^\/?(https?:\/\/[^\/]+)?\/?n\d+[a-z]+\/?$/i.test(clean)) {
              return a;
            }
          }
          return null;
        }
        getTocEpisodes(rootDoc) {
          const doc = rootDoc || (typeof document !== "undefined" ? document : null);
          if (!doc) return [];
          const elements = Array.from(
            doc.querySelectorAll(
              "a.p-eplist__subtitle, .p-eplist a.p-eplist__subtitle, .p-eplist__sublist a, .p-eplist a, .index_box .subtitle a, .subtitle a"
            )
          ).filter((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            const cleanHref = rawHref.split("#")[0].split("?")[0];
            return /\/\d+\/?$/.test(cleanHref);
          });
          return elements.map((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            return {
              element: el,
              url: rawHref.split("#")[0],
              title: (el.textContent || "").trim()
            };
          });
        }
      };
    }
  });

  // src/scrapers/novelup.ts
  var NovelUpScraper;
  var init_novelup = __esm({
    "src/scrapers/novelup.ts"() {
      "use strict";
      NovelUpScraper = class {
        name = "novelup";
        matches(_url, host) {
          return host.includes("novelup.plus");
        }
        detectNovelTitle() {
          const novelTitleEl = document.querySelector(".episodeHeader .storyTitle") || document.querySelector(".storyTitle") || document.querySelector(".story_title");
          if (novelTitleEl && novelTitleEl.textContent && novelTitleEl.textContent.trim()) {
            return novelTitleEl.textContent.trim();
          }
          const titleText = document.title.replace(/\s*\|\s*小説投稿サイトノベルアップ.*$/i, "").trim();
          const parts = titleText.split(/\s*-\s*/);
          if (parts.length > 0 && parts[0].trim()) {
            let novelPart = parts[0].trim();
            novelPart = novelPart.replace(/（[^）]+）$/, "").trim();
            novelPart = novelPart.replace(/\([^)]+\)$/, "").trim();
            if (novelPart) return novelPart;
          }
          return null;
        }
        extractEpisodeTitle() {
          const epEl = document.querySelector(".episode_title, #section_episode .episode_title, h1");
          if (epEl && !epEl.closest("a") && epEl.textContent && epEl.textContent.trim()) {
            return epEl.textContent.trim();
          }
          if (document.title) {
            const clean = document.title.replace(/\s*\|\s*小説投稿サイトノベルアップ.*$/i, "").trim();
            const parts = clean.split(/\s*-\s*/);
            if (parts.length > 1 && parts[parts.length - 1].trim()) {
              return parts[parts.length - 1].trim();
            }
            if (parts[0].trim()) return parts[0].trim();
          }
          return "";
        }
        getWorkKey(url) {
          const match = url.match(/\/story\/(\d+)/);
          return match ? `novelup_${match[1]}` : null;
        }
        isTocPage(_url, path) {
          if (document.getElementById("episode_content") || /\/story\/\d+\/\d+/.test(path)) {
            return false;
          }
          return /\/story\/\d+\/?$/.test(path) && !/\/\d+\/\d+/.test(path) || !!document.querySelector(".storyList, .episodeListItem, a.episodeTitle");
        }
        findNextEpisodeLink() {
          const direct = document.querySelector(".episodeNavi .nextEpisode a") || document.querySelector(".btn_next") || document.querySelector(".episode_navigation .next a");
          if (direct && direct.href) return direct;
          const allLinks = Array.from(document.querySelectorAll("a"));
          const contextual = allLinks.find(
            (a) => (a.closest(".episodeHeaderPager") || a.closest("#section_episode") || a.closest(".storyIndexFooter")) && (a.textContent || "").includes("\u6B21\u3078") && a.href && !(a.textContent || "").includes("\u524D\u3078")
          );
          if (contextual) return contextual;
          const storyLink = allLinks.find(
            (a) => (a.textContent || "").includes("\u6B21\u3078") && a.href && a.href.includes("/story/") && !(a.textContent || "").includes("\u524D\u3078")
          );
          return storyLink || null;
        }
        findPrevEpisodeLink() {
          const direct = document.querySelector(".episodeNavi .prevEpisode a") || document.querySelector(".btn_prev") || document.querySelector(".episode_navigation .prev a");
          if (direct && direct.href) return direct;
          const allLinks = Array.from(document.querySelectorAll("a"));
          const contextual = allLinks.find(
            (a) => (a.closest(".episodeHeaderPager") || a.closest("#section_episode") || a.closest(".storyIndexFooter")) && (a.textContent || "").includes("\u524D\u3078") && a.href && !(a.textContent || "").includes("\u6B21\u3078")
          );
          return contextual || null;
        }
        findTocLink() {
          const direct = document.querySelector(".episodeHeader .storyTitle a") || document.querySelector(".storyTitle a") || document.querySelector(".story_title a") || document.querySelector("a.storyTitle");
          if (direct && direct.href) return direct;
          const candidates = Array.from(document.querySelectorAll('a[href*="/story/"]'));
          const found = candidates.find(
            (a) => /\/story\/\d+\/?$/.test((a.getAttribute("href") || "").split("?")[0].split("#")[0])
          );
          return found && found.href ? found : null;
        }
        prepareContent() {
          const epContent = document.getElementById("episode_content");
          if (!epContent || epContent.dataset.lanovelPreprocessed) return;
          if (epContent.tagName.toLowerCase() === "div" && epContent.querySelectorAll("p[id]").length > 0) {
            return;
          }
          const rawHtml = epContent.innerHTML;
          let lines = rawHtml.split(/\r?\n/);
          if (epContent.querySelectorAll("p").length > 1) {
            epContent.querySelectorAll("p").forEach((p, idx) => {
              if (!p.id) p.id = `L${idx + 1}`;
            });
            epContent.dataset.lanovelPreprocessed = "true";
            return;
          }
          if (lines.length <= 1 && /<br\s*\/?>/i.test(rawHtml)) {
            lines = rawHtml.split(/<br\s*\/?>/i);
          }
          const container = document.createElement("div");
          container.id = "episode_content";
          container.dataset.lanovelPreprocessed = "true";
          container.className = epContent.className;
          if (epContent.getAttribute("style")) {
            container.setAttribute("style", epContent.getAttribute("style") || "");
          }
          lines.forEach((line, index) => {
            const p = document.createElement("p");
            p.id = `L${index + 1}`;
            const trimmed = line.replace(/<[^>]*>/g, "").trim();
            if (!trimmed) {
              p.className = "blank";
              p.innerHTML = "<br>";
            } else {
              p.innerHTML = line;
            }
            container.appendChild(p);
          });
          epContent.replaceWith(container);
          console.log(`[LANOVEL] NovelUp content transformed into ${lines.length} paragraphs for translation.`);
        }
        getTocEpisodes(rootDoc = document) {
          let elements = Array.from(
            rootDoc.querySelectorAll(
              '.episodeListItem a.episodeTitle, #section_episode a.episodeTitle, .episodeListItem a, a.episodeTitle, .storyList .episode a, .episode_list a, .storyList a[href*="/story/"]'
            )
          ).filter((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            const cleanHref = rawHref.split("#")[0].split("?")[0];
            return /\/story\/\d+\/\d+\/?$/.test(cleanHref);
          });
          if (!elements.length) {
            elements = Array.from(rootDoc.querySelectorAll('a[href*="/story/"]')).filter((el) => {
              const rawHref = el.getAttribute("href") || el.href || "";
              const cleanHref = rawHref.split("#")[0].split("?")[0];
              return /\/story\/\d+\/\d+\/?$/.test(cleanHref);
            });
          }
          return elements.map((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            return {
              element: el,
              url: rawHref.split("#")[0],
              title: (el.textContent || "").trim()
            };
          });
        }
      };
    }
  });

  // src/scrapers/hameln.ts
  var HamelnScraper;
  var init_hameln = __esm({
    "src/scrapers/hameln.ts"() {
      "use strict";
      HamelnScraper = class {
        name = "hameln";
        matches(_url, host) {
          return host.includes("syosetu.org");
        }
        detectNovelTitle() {
          const titleLink = document.querySelector('a[href*="/novel/"][style*="font-weight:bold"], span.novel_title a');
          if (titleLink && titleLink.textContent && titleLink.textContent.trim()) {
            return titleLink.textContent.trim();
          }
          const parts = document.title.split(/\s*-\s*/);
          if (parts.length > 1) {
            return parts[parts.length - 1].trim();
          }
          return null;
        }
        extractEpisodeTitle() {
          const epEl = document.querySelector('span[style*="font-size:120%"], h2, .ss');
          if (epEl && !epEl.closest("a") && epEl.textContent && epEl.textContent.trim()) {
            return epEl.textContent.trim();
          }
          const parts = document.title.split(/\s*-\s*/);
          if (parts.length > 0 && parts[0].trim()) {
            return parts[0].trim();
          }
          return "";
        }
        getWorkKey(url) {
          const match = url.match(/\/novel\/(\d+)/);
          return match ? `hameln_${match[1]}` : null;
        }
        isTocPage(_url, path) {
          if (document.getElementById("honbun")) {
            return false;
          }
          return /\/novel\/\d+\/?$/.test(path) || !path.endsWith(".html") && document.querySelectorAll('table a[href*="/novel/"]').length > 3;
        }
        prepareContent() {
          const honbun = document.getElementById("honbun");
          if (!honbun || honbun.dataset.lanovelPreprocessed) return;
          const paragraphs = honbun.querySelectorAll("p");
          if (paragraphs.length > 0) {
            paragraphs.forEach((p, idx) => {
              if (!p.id) {
                p.id = `L${idx + 1}`;
              } else if (/^\d+$/.test(p.id)) {
                p.id = `L${p.id}`;
              }
            });
            honbun.dataset.lanovelPreprocessed = "true";
          }
        }
        findNextEpisodeLink() {
          const links = Array.from(document.querySelectorAll("a"));
          return links.find((a) => (a.textContent || "").trim() === "\u6B21\u3078" && a.href) || null;
        }
        findPrevEpisodeLink() {
          const links = Array.from(document.querySelectorAll("a"));
          return links.find((a) => (a.textContent || "").trim() === "\u524D\u3078" && a.href) || null;
        }
        findTocLink() {
          const links = Array.from(document.querySelectorAll("a"));
          return links.find((a) => {
            const txt = (a.textContent || "").trim();
            return (txt === "\u76EE\u6B21" || txt === "TOP") && a.href;
          }) || null;
        }
        getTocEpisodes(rootDoc = document) {
          const elements = Array.from(rootDoc.querySelectorAll('table a[href*="/novel/"]'));
          return elements.map((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            return {
              element: el,
              url: rawHref.split("#")[0],
              title: (el.textContent || "").trim()
            };
          });
        }
      };
    }
  });

  // src/scrapers/alphapolis.ts
  function toAbsoluteAlphapolisUrl(rawUrl) {
    const clean = rawUrl.split("#")[0].trim();
    if (!clean) return "";
    if (clean.startsWith("http://") || clean.startsWith("https://")) {
      return clean;
    }
    return `https://www.alphapolis.co.jp${clean.startsWith("/") ? "" : "/"}${clean}`;
  }
  function createSyntheticAnchor(url) {
    const absUrl = toAbsoluteAlphapolisUrl(url);
    if (!absUrl) return null;
    if (typeof document !== "undefined" && typeof document.createElement === "function") {
      const anchor = document.createElement("a");
      anchor.href = absUrl;
      return anchor;
    }
    return { href: absUrl };
  }
  function parseJsonScript(el) {
    if (!el || !el.textContent) return null;
    try {
      return JSON.parse(el.textContent);
    } catch {
      return null;
    }
  }
  var SITE_TITLE_SUFFIX_REGEX, GENRE_PART_REGEX, AlphapolisScraper;
  var init_alphapolis = __esm({
    "src/scrapers/alphapolis.ts"() {
      "use strict";
      SITE_TITLE_SUFFIX_REGEX = /\s*\|\s*(小説投稿サイトのアルファポリス|アルファポリス).*$/i;
      GENRE_PART_REGEX = /(小説|エッセイ|ノンフィクション|詩・童話|その他)$/;
      AlphapolisScraper = class {
        name = "alphapolis";
        matches(_url, host) {
          return host.includes("alphapolis.co.jp");
        }
        parseAppCoverData(rootDoc = document) {
          if (!rootDoc || typeof rootDoc.querySelector !== "function") return null;
          return parseJsonScript(rootDoc.querySelector("#app-cover-data"));
        }
        parseBookmarkData(rootDoc = document) {
          if (!rootDoc || typeof rootDoc.querySelector !== "function") return null;
          return parseJsonScript(
            rootDoc.querySelector('.app-episode-bookmark script[type="application/json"]')
          );
        }
        flattenEpisodes(coverData) {
          if (!coverData || !Array.isArray(coverData.chapterEpisodes)) return [];
          const list = [];
          for (const ch of coverData.chapterEpisodes) {
            if (Array.isArray(ch.episodes)) {
              for (const ep of ch.episodes) {
                if (!ep || !ep.url) continue;
                list.push({
                  episodeNo: ep.episodeNo !== void 0 && ep.episodeNo !== null ? String(ep.episodeNo) : "",
                  url: toAbsoluteAlphapolisUrl(ep.url),
                  title: (ep.mainTitle || ep.title || "\uC81C\uBAA9 \uC5C6\uC74C").trim(),
                  isExtra: false
                });
              }
            }
            if (ch.extraEpisode && ch.extraEpisode.url) {
              list.push({
                episodeNo: ch.extraEpisode.extraEpisodeNo !== void 0 && ch.extraEpisode.extraEpisodeNo !== null ? String(ch.extraEpisode.extraEpisodeNo) : "",
                url: toAbsoluteAlphapolisUrl(ch.extraEpisode.url),
                title: (ch.extraEpisode.title || "\uBC88\uC678\uD3B8").trim(),
                isExtra: true
              });
            }
          }
          return list;
        }
        detectNovelTitle() {
          if (typeof document !== "undefined") {
            const titleSelectors = [
              ".p-novel-episode__title a",
              "h1.p-novel-episode__title",
              "h1.p-content-info__title",
              ".p-sidebar-content-info__title",
              ".p-viewer-table-of-contents__title",
              ".title a",
              ".novel-title",
              "h1.title",
              ".title"
            ];
            for (const sel of titleSelectors) {
              const el = document.querySelector(sel);
              if (el && !el.classList.contains("p-novel-episode__episode-title") && el.textContent && el.textContent.trim()) {
                return el.textContent.trim();
              }
            }
            const coverData = this.parseAppCoverData(document);
            if (coverData?.content?.title && coverData.content.title.trim()) {
              return coverData.content.title.trim();
            }
            const bookmarkData = this.parseBookmarkData(document);
            if (bookmarkData?.contentTitle && bookmarkData.contentTitle.trim()) {
              return bookmarkData.contentTitle.trim();
            }
            if (document.title) {
              const cleanedTitle = document.title.replace(SITE_TITLE_SUFFIX_REGEX, "").trim();
              const pipeParts = cleanedTitle.split(/\s*\|\s*/).map((p) => p.trim()).filter(Boolean);
              if (pipeParts.length >= 2) {
                const isEpisode = typeof window !== "undefined" && window.location?.pathname?.includes("/episode/");
                if (isEpisode) {
                  return pipeParts[1];
                }
                if (GENRE_PART_REGEX.test(pipeParts[pipeParts.length - 1])) {
                  return pipeParts[0];
                }
                return pipeParts[pipeParts.length - 1];
              }
              if (pipeParts.length === 1) {
                return pipeParts[0];
              }
              const slashParts = cleanedTitle.split(/\s*[\/|-]\s*/).map((p) => p.trim()).filter(Boolean);
              if (slashParts.length > 1) {
                return slashParts[slashParts.length - 1];
              }
            }
          }
          return null;
        }
        extractEpisodeTitle() {
          if (typeof document !== "undefined") {
            const epSelectors = [
              "h2.p-novel-episode__episode-title",
              ".p-novel-episode__episode-title",
              ".episode-title",
              "h2.title",
              ".novel-sub-title",
              ".sub-title"
            ];
            for (const sel of epSelectors) {
              const epEl = document.querySelector(sel);
              if (epEl && !epEl.closest("a") && epEl.textContent && epEl.textContent.trim()) {
                return epEl.textContent.trim();
              }
            }
            const bookmarkData = this.parseBookmarkData(document);
            if (bookmarkData?.episodeTitle && bookmarkData.episodeTitle.trim()) {
              return bookmarkData.episodeTitle.trim();
            }
            if (document.title) {
              const pipeParts = document.title.replace(SITE_TITLE_SUFFIX_REGEX, "").split(/\s*\|\s*/).map((p) => p.trim()).filter(Boolean);
              if (pipeParts.length > 0) {
                return pipeParts[0];
              }
              const parts = document.title.split(/\s*[\/|-]\s*/);
              if (parts.length > 0 && parts[0].trim()) {
                return parts[0].trim();
              }
            }
          }
          return "";
        }
        getWorkKey(url) {
          const fullMatch = url.match(/\/novel\/(\d+)\/(\d+)/);
          if (fullMatch) {
            return `alphapolis_${fullMatch[1]}_${fullMatch[2]}`;
          }
          const fallbackMatch = url.match(/\/novel\/(\d+)/);
          return fallbackMatch ? `alphapolis_${fallbackMatch[1]}` : null;
        }
        isTocPage(_url, path) {
          if (path.includes("/episode/") || typeof document !== "undefined" && document.querySelector("#novelBoby, #novelBody, .novel-body, #TextBody, .p-novel-episode__body")) {
            return false;
          }
          return /\/novel\/\d+\/\d+\/?$/.test(path) || typeof document !== "undefined" && !!document.querySelector(".p-table-of-contents, #app-cover-episode, .content-statuses, .episode-list, .episodes");
        }
        async prepareContent() {
          if (typeof document === "undefined") return;
          const bodyEl = document.querySelector("#novelBoby, #novelBody, .novel-body, .p-novel-episode__text");
          if (!bodyEl || bodyEl.dataset.lanovelPreprocessed) return;
          if (bodyEl.querySelectorAll("p[id]").length > 0) return;
          if ((bodyEl.textContent || "").trim().length === 0 && typeof window !== "undefined") {
            const maxAttempts = 80;
            for (let i = 0; i < maxAttempts; i++) {
              const hasLoadingMarker = document.getElementById("LoadingEpisode") !== null;
              const hasBodyHtml = (bodyEl.innerHTML || "").trim().length > 0;
              const hasBodyText = (bodyEl.textContent || "").trim().length > 0;
              if (hasBodyText && !hasLoadingMarker) {
                break;
              }
              if (!hasLoadingMarker && hasBodyHtml) {
                break;
              }
              await new Promise((resolve) => setTimeout(resolve, 100));
            }
          }
          if ((bodyEl.innerHTML || "").trim().length === 0) {
            return;
          }
          const existingPs = bodyEl.querySelectorAll("p");
          if (existingPs.length > 1) {
            existingPs.forEach((p, idx) => {
              if (!p.id) p.id = `L${idx + 1}`;
            });
            bodyEl.dataset.lanovelPreprocessed = "true";
            return;
          }
          const rawHtml = bodyEl.innerHTML;
          const lines = /<br\s*\/?>/i.test(rawHtml) ? rawHtml.split(/<br\s*\/?>/i) : rawHtml.split(/\r?\n/);
          if (lines.length === 0) return;
          if (lines.length === 1 && !lines[0].replace(/<[^>]*>/g, "").trim()) return;
          bodyEl.innerHTML = "";
          lines.forEach((line, index) => {
            const p = document.createElement("p");
            p.id = `L${index + 1}`;
            const trimmed = line.replace(/<[^>]*>/g, "").trim();
            if (!trimmed) {
              p.className = "blank";
              p.innerHTML = "<br>";
            } else {
              p.innerHTML = line.trim();
            }
            bodyEl.appendChild(p);
          });
          bodyEl.dataset.lanovelPreprocessed = "true";
        }
        findAdjacentEpisodeFromJson(direction) {
          if (typeof document === "undefined") return null;
          const coverData = this.parseAppCoverData(document);
          const episodes = this.flattenEpisodes(coverData);
          if (!episodes.length) return null;
          let currentIdx = -1;
          const curEp = coverData?.currentEpisode;
          if (curEp && curEp.episodeNo !== void 0 && curEp.episodeNo !== null) {
            const curNo = String(curEp.episodeNo);
            const isExtra = !!curEp.isExtraEpisode;
            currentIdx = episodes.findIndex((ep) => ep.episodeNo === curNo && ep.isExtra === isExtra);
            if (currentIdx === -1) {
              currentIdx = episodes.findIndex((ep) => ep.episodeNo === curNo);
            }
          }
          if (currentIdx === -1 && typeof window !== "undefined" && window.location?.pathname) {
            const m = window.location.pathname.match(/\/episode\/(\d+)/);
            if (m) {
              currentIdx = episodes.findIndex((ep) => ep.episodeNo === m[1] || ep.url.includes(`/episode/${m[1]}`));
            }
          }
          if (currentIdx === -1) return null;
          const targetIdx = direction === "next" ? currentIdx + 1 : currentIdx - 1;
          if (targetIdx < 0 || targetIdx >= episodes.length) return null;
          return createSyntheticAnchor(episodes[targetIdx].url);
        }
        findNextEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.querySelector("a.p-novel-episode__navigation-button--next") || document.querySelector(".next a") || document.querySelector("a.btn-next") || document.querySelector(".navigation .next a") || document.querySelector('a[rel="next"]');
          if (direct && direct.href) return direct;
          const navLinks = Array.from(document.querySelectorAll(".p-novel-episode__navigation a"));
          const navMatch = navLinks.find((a) => {
            const txt = (a.textContent || "").trim();
            return (txt.includes("\u6B21\u306E\u8A71") || txt.includes("\u6B21\u3078")) && !!a.href;
          });
          if (navMatch) return navMatch;
          return this.findAdjacentEpisodeFromJson("next");
        }
        findPrevEpisodeLink() {
          if (typeof document === "undefined") return null;
          const direct = document.querySelector("a.p-novel-episode__navigation-button--prev") || document.querySelector(".prev a") || document.querySelector("a.btn-prev") || document.querySelector(".navigation .prev a") || document.querySelector('a[rel="prev"]');
          if (direct && direct.href) return direct;
          const navLinks = Array.from(document.querySelectorAll(".p-novel-episode__navigation a"));
          const navMatch = navLinks.find((a) => {
            const txt = (a.textContent || "").trim();
            return (txt.includes("\u524D\u306E\u8A71") || txt.includes("\u524D\u3078")) && !!a.href;
          });
          if (navMatch) return navMatch;
          return this.findAdjacentEpisodeFromJson("prev");
        }
        findTocLink() {
          if (typeof document === "undefined") return null;
          const directSelectors = [
            "h1.p-novel-episode__title a",
            "a.p-novel-episode__navigation-button--cover",
            '.p-viewer-table-of-contents__header a[href*="/novel/"]',
            ".header-novel-title a"
          ];
          for (const sel of directSelectors) {
            const el = document.querySelector(sel);
            if (el && el.href) return el;
          }
          const candidates = Array.from(document.querySelectorAll('a[href*="/novel/"]'));
          const exactNovelLink = candidates.find((a) => {
            const rawHref = (a.getAttribute("href") || a.href || "").split("?")[0].split("#")[0];
            return /\/novel\/\d+\/\d+\/?$/.test(rawHref) && !!a.href;
          });
          if (exactNovelLink) return exactNovelLink;
          const coverData = this.parseAppCoverData(document);
          if (coverData?.content?.url) {
            return createSyntheticAnchor(coverData.content.url);
          }
          if (typeof window !== "undefined" && window.location?.pathname) {
            const pathMatch = window.location.pathname.match(/\/novel\/(\d+\/\d+)/);
            if (pathMatch) {
              return createSyntheticAnchor(`/novel/${pathMatch[1]}`);
            }
          }
          return null;
        }
        getTocEpisodes(rootDoc = document) {
          if (!rootDoc || typeof rootDoc.querySelectorAll !== "function") return [];
          const domElements = Array.from(
            rootDoc.querySelectorAll(
              'a.p-table-of-contents__episode-link, a.p-viewer-table-of-contents__episode-link, .episode a, .episode-list a, .episodes a, a[href*="/episode/"]'
            )
          );
          const elementMap = /* @__PURE__ */ new Map();
          for (const el of domElements) {
            const rawHref = el.getAttribute("href") || el.href || "";
            const cleanHref = rawHref.split("#")[0].split("?")[0];
            const epMatch = cleanHref.match(/\/episode\/(\d+)/);
            if (epMatch && !elementMap.has(epMatch[1])) {
              elementMap.set(epMatch[1], el);
            }
          }
          const coverData = this.parseAppCoverData(rootDoc);
          const jsonEpisodes = this.flattenEpisodes(coverData);
          if (jsonEpisodes.length > 0) {
            return jsonEpisodes.map((ep) => ({
              element: ep.episodeNo ? elementMap.get(ep.episodeNo) : void 0,
              url: ep.url,
              title: ep.title
            }));
          }
          return domElements.filter((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            return rawHref.includes("/episode/");
          }).map((el) => {
            const rawHref = el.getAttribute("href") || el.href || "";
            const titleEl = el.querySelector(
              ".p-table-of-contents__episode-title, .p-viewer-table-of-contents__episode-title, .title"
            );
            const titleText = titleEl && titleEl.textContent ? titleEl.textContent.trim() : (el.textContent || "").trim();
            return {
              element: el,
              url: toAbsoluteAlphapolisUrl(rawHref),
              title: titleText || "\uC81C\uBAA9 \uC5C6\uC74C"
            };
          });
        }
      };
    }
  });

  // src/scrapers/generic.ts
  var GenericScraper;
  var init_generic = __esm({
    "src/scrapers/generic.ts"() {
      "use strict";
      GenericScraper = class {
        name = "generic";
        matches(_url, _host) {
          return true;
        }
        detectNovelTitle() {
          const cleanDocTitle = document.title.split(/[-|–—]/)[0].trim();
          if (cleanDocTitle && cleanDocTitle !== "\u9589\u3058\u308B") {
            return cleanDocTitle;
          }
          return "\uAE30\uBCF8 \uC18C\uC124";
        }
        extractEpisodeTitle() {
          if (document.title) {
            let clean = document.title.replace(/\s*-\s*(カクヨム|小説家になろう|ノクターンノベルズ|ムーンライトノベルズ|ミッドナイトノベルズ|ノベルアップ).*$/i, "").trim();
            clean = clean.replace(/\s*\|\s*小説投稿サイトノベルアップ.*$/i, "").trim();
            const parts = clean.split(/\s*-\s*/);
            if (parts.length > 1 && parts[0].trim()) {
              return parts[0].trim();
            }
            return clean;
          }
          return "";
        }
        getWorkKey(_url) {
          return null;
        }
        isTocPage(_url, _path) {
          return false;
        }
        findNextEpisodeLink() {
          const relNext = document.querySelector('a[rel="next"]');
          if (relNext && relNext.href) return relNext;
          const allLinks = Array.from(document.querySelectorAll("a"));
          return allLinks.find((a) => {
            const txt = (a.textContent || "").trim();
            return txt === "\u6B21\u3078" || txt === "\uB2E4\uC74C\uD654" || txt === "\uB2E4\uC74C \uD654" || txt === "\uB2E4\uC74C";
          }) || null;
        }
        findPrevEpisodeLink() {
          const relPrev = document.querySelector('a[rel="prev"]');
          if (relPrev && relPrev.href) return relPrev;
          const allLinks = Array.from(document.querySelectorAll("a"));
          return allLinks.find((a) => {
            const txt = (a.textContent || "").trim();
            return txt === "\u524D\u3078" || txt === "\uC774\uC804\uD654" || txt === "\uC774\uC804 \uD654" || txt === "\uC774\uC804";
          }) || null;
        }
        findTocLink() {
          const relIndex = document.querySelector('a[rel="index"]');
          if (relIndex && relIndex.href) return relIndex;
          const allLinks = Array.from(document.querySelectorAll("a"));
          return allLinks.find((a) => {
            const txt = (a.textContent || "").trim();
            return txt === "\u76EE\u6B21" || txt === "\uBAA9\uCC28" || txt === "TOC";
          }) || null;
        }
        getTocEpisodes() {
          return [];
        }
      };
    }
  });

  // src/scrapers/index.ts
  function getScraper(url = window.location.href) {
    try {
      const parsed = new URL(url);
      const host = parsed.hostname;
      for (const scraper of scrapers) {
        if (scraper.matches(url, host)) {
          return scraper;
        }
      }
    } catch (e) {
    }
    return genericScraper;
  }
  var scrapers, genericScraper;
  var init_scrapers = __esm({
    "src/scrapers/index.ts"() {
      "use strict";
      init_kakuyomu();
      init_syosetu();
      init_novelup();
      init_hameln();
      init_alphapolis();
      init_generic();
      scrapers = [
        new KakuyomuScraper(),
        new SyosetuScraper(),
        new NovelUpScraper(),
        new HamelnScraper(),
        new AlphapolisScraper()
      ];
      genericScraper = new GenericScraper();
    }
  });

  // src/core/filters.ts
  function toCharBoutenMarkup(text) {
    return Array.from(text).map((ch) => /\s/.test(ch) ? ch : `${ch}(\u30FB)`).join("");
  }
  function extractRubyMarkedTextFromHtml(rawHtml) {
    if (!rawHtml) return "";
    const withEmphasis = String(rawHtml).replace(
      /<(em|span)\b[^>]*class=["'][^"']*(?:emphasisDots|emphasis)[^"']*["'][^>]*>([\s\S]*?)<\/\1>/gi,
      (_full, _tag, inner) => {
        const plain = inner.replace(/<[^>]*>/g, "").trim();
        return plain ? toCharBoutenMarkup(plain) : "";
      }
    );
    const withRuby = withEmphasis.replace(
      /<ruby\b[^>]*>([\s\S]*?)<\/ruby>/gi,
      (_full, inner) => {
        const noRp = inner.replace(/<rp\b[^>]*>[\s\S]*?<\/rp>/gi, "");
        const rtMatches = [...noRp.matchAll(/<rt\b[^>]*>([\s\S]*?)<\/rt>/gi)];
        const rtText = rtMatches.map((m) => String(m[1] || "").replace(/<[^>]*>/g, "")).join("").trim();
        const baseText = noRp.replace(/<rt\b[^>]*>[\s\S]*?<\/rt>/gi, "").replace(/<[^>]*>/g, "").trim();
        if (!baseText && !rtText) return "";
        if (rtText && EMPHASIS_DOT_ONLY_RE.test(rtText)) {
          return baseText ? toCharBoutenMarkup(baseText) : "";
        }
        if (baseText && rtText) {
          return `\uFF5C${baseText}\u300A${rtText}\u300B`;
        }
        return baseText || rtText;
      }
    );
    return withRuby.replace(/<br\s*\/?>/gi, " ").replace(/<[^>]*>/g, "").trim();
  }
  function extractParagraphTextWithRuby(p) {
    if (!p) return "";
    const sourceHtml = p.dataset?.lanovelOriginalHtml || p.innerHTML || "";
    return extractRubyMarkedTextFromHtml(sourceHtml);
  }
  function stripRubyPipeSyntax(text) {
    if (!text || !text.includes("\uFF5C") && !text.includes("\u300A")) {
      return { withParens: text, baseOnly: text };
    }
    const withParens = text.replace(/[|｜]([^《\n]+)《([^》\n]+)》/g, "$1($2)");
    const baseOnly = text.replace(/[|｜]([^《\n]+)《([^》\n]+)》/g, "$1");
    return { withParens, baseOnly };
  }
  function updateBracketDepth(currentDepth, text) {
    if (!text) return currentDepth;
    const opens = (text.match(/[「『（(【《〈〔“]/g) || []).length;
    const closes = (text.match(/[」』）)】》〉〕”]/g) || []).length;
    const quotes = (text.match(/"/g) || []).length;
    let nextDepth = currentDepth + opens - closes;
    if (quotes % 2 !== 0) {
      nextDepth += currentDepth > 0 ? -1 : 1;
    }
    return Math.max(0, nextDepth);
  }
  function isTranslatableText(text, inBracket = false) {
    if (!text || typeof text !== "string") return false;
    const trimmed = text.trim();
    if (!trimmed) return false;
    if (inBracket) {
      return true;
    }
    if (JAPANESE_REGEX.test(trimmed)) {
      return true;
    }
    if (/[「」『』【】《》〈〉〔〕（）“”"']/.test(trimmed)) {
      return true;
    }
    if (/^[…‥・―—ー~～!?！？\s]+$/.test(trimmed)) {
      if (/[…‥―—]/.test(trimmed) || trimmed.length >= 2) {
        return true;
      }
    }
    return false;
  }
  function isPurePunctuationOnly(text) {
    if (!text || typeof text !== "string") return false;
    const trimmed = text.trim();
    if (!trimmed) return false;
    if (/[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf\uac00-\ud7a3a-zA-Z]/.test(trimmed)) {
      return false;
    }
    return true;
  }
  function isPureMathOrPunctuation(text) {
    if (!text || typeof text !== "string") return false;
    const trimmed = text.trim();
    if (!trimmed) return false;
    if (/[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf\uac00-\ud7a3]/.test(trimmed)) {
      return false;
    }
    if (!/[a-zA-Z]/.test(trimmed)) {
      return true;
    }
    const words = trimmed.match(/[a-zA-Z]+/g) || [];
    const isAllShortVariables = words.every((w) => w.length <= 2);
    if (isAllShortVariables && /[0-9+\-*/=<>:.,＋＝]/.test(trimmed)) {
      return true;
    }
    return false;
  }
  function hasJapaneseText(text) {
    if (!text) return false;
    if (/^[っッ\s]+$/.test(text)) return false;
    return JAPANESE_REGEX.test(text);
  }
  function isSymbolOrPunctOnly(text) {
    if (!text) return true;
    return isPureMathOrPunctuation(text);
  }
  function containsChinese(text) {
    if (!text) return false;
    if (/[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff]/.test(text)) return false;
    for (const ch of text) {
      if (SIMPLIFIED_CHINESE_CHARS.has(ch)) return true;
    }
    const hasHangul = /[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/.test(text);
    const hasHanja = /[\u4e00-\u9faf\u3400-\u4dbf]/.test(text);
    if (!hasHangul && hasHanja) {
      for (const ch of text) {
        if (CHINESE_INDICATOR_CHARS.has(ch)) return true;
      }
      if (/[，：“”]/.test(text)) return true;
    }
    return false;
  }
  function checkIsVerbatimOrParaphrased(original, translated) {
    if (!original || !translated) return false;
    const cleanOri = original.trim();
    const cleanTra = translated.trim();
    if (!cleanTra) return false;
    if (!hasJapaneseText(cleanOri) || isSymbolOrPunctOnly(cleanOri)) {
      return false;
    }
    const noSpaceOri = cleanOri.replace(/\s+/g, "");
    const noSpaceTra = cleanTra.replace(/\s+/g, "");
    if (noSpaceOri === noSpaceTra) return true;
    if (containsChinese(cleanTra)) return true;
    const hasHangul = /[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]/.test(cleanTra);
    const hasKana = /[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff]/.test(cleanTra);
    if (!hasHangul && hasKana) {
      if (noSpaceOri.includes(noSpaceTra) || noSpaceTra.includes(noSpaceOri)) {
        return true;
      }
      return true;
    }
    return false;
  }
  function isItemEmptyTranslation(item, translationCache, userDeletedPids, exclusionSet, activeSeparators) {
    if (!item) return false;
    const pid = String(item.id || item.pid || "");
    if (pid && userDeletedPids && userDeletedPids.has(pid)) return false;
    if (pid && typeof document !== "undefined") {
      const row = document.querySelector(`tr[data-pid="${pid}"]`);
      if (row && (row.dataset.userDeleted === "true" || row.getAttribute("data-user-deleted") === "true")) {
        return false;
      }
    }
    const original = (item.original || item.text || "").trim();
    if (!original) return false;
    if (exclusionSet && exclusionSet.has(original)) return false;
    if (isPurePunctuationOnly(original)) return false;
    let hasValidCached = false;
    if (pid && translationCache) {
      const cached = translationCache.get(pid);
      const cachedText = cached && cached.translated ? String(cached.translated).trim() : "";
      if (cachedText.length > 0 && !cachedText.includes("\uBC88\uC5ED \uC2E4\uD328") && !cachedText.includes("API \uC624\uB958") && !cachedText.includes("[\uAC80\uC5F4\uB85C \uC778\uD574 \uBC88\uC5ED \uC0DD\uB7B5]")) {
        hasValidCached = true;
      }
    }
    let hasValidDOM = false;
    if (pid && typeof document !== "undefined") {
      const row = document.querySelector(`tr[data-pid="${pid}"]`);
      if (row) {
        const cell = row.querySelector(".translated-text");
        const domText = cell ? (cell.textContent || "").trim() : "";
        if (domText.length > 0 && !domText.includes("\u23F3 \uBC88\uC5ED \uC911") && !domText.includes("\u23F3 \uC7AC\uBC88\uC5ED \uC911") && !domText.includes("\uBC88\uC5ED \uC2E4\uD328") && !domText.includes("API \uC624\uB958") && !domText.includes("[\uAC80\uC5F4\uB85C \uC778\uD574 \uBC88\uC5ED \uC0DD\uB7B5]")) {
          hasValidDOM = true;
        }
      }
    }
    const itemTranslated = (item.translated || "").trim();
    const hasValidItem = itemTranslated.length > 0 && !itemTranslated.includes("\uBC88\uC5ED \uC2E4\uD328") && !itemTranslated.includes("API \uC624\uB958");
    if (hasValidCached || hasValidDOM || hasValidItem) {
      return false;
    }
    return true;
  }
  function getPendingEmptyItems(candidateItems, excludeItemIds = /* @__PURE__ */ new Set(), translationCache, userDeletedPids, exclusionSet, activeSeparators) {
    if (!Array.isArray(candidateItems) || candidateItems.length === 0) return [];
    const pending = [];
    const seenIds = /* @__PURE__ */ new Set();
    for (const item of candidateItems) {
      if (!item) continue;
      const pid = String(item.id || item.pid || "");
      if (!pid || excludeItemIds.has(pid) || seenIds.has(pid)) continue;
      if (isItemEmptyTranslation(item, translationCache, userDeletedPids, exclusionSet, activeSeparators)) {
        pending.push({
          id: pid,
          text: (item.original || item.text || "").trim()
        });
        seenIds.add(pid);
      }
    }
    return pending;
  }
  function shouldAutoAdvanceOnNonStorySkip(isReviewMode, isCancelled) {
    return !isReviewMode && !isCancelled;
  }
  var JAPANESE_REGEX, PID_REGEX, EMPHASIS_DOT_ONLY_RE, SIMPLIFIED_CHINESE_CHARS, CHINESE_INDICATOR_CHARS;
  var init_filters = __esm({
    "src/core/filters.ts"() {
      "use strict";
      JAPANESE_REGEX = /[\u3040-\u309f\u30a0-\u30fa\u30fd-\u30ff\u4e00-\u9faf\u3400-\u4dbf]/;
      PID_REGEX = /^[a-zA-Z][a-zA-Z0-9]*$/;
      EMPHASIS_DOT_ONLY_RE = /^[・·•丶﹅、●○◦◉▲△※.\s]+$/;
      SIMPLIFIED_CHINESE_CHARS = new Set(
        "\u4F24\u4F53\u56FD\u7231\u65F6\u95E8\u5B66\u4E66\u7535\u89C1\u540E\u53D1\u957F\u6C14\u8F66\u5F00\u4E3A\u8FC7\u4E48\u8FD9\u5934\u7ECF\u52A8\u95EE\u5E94\u73B0\u5B9E\u5173\u70B9\u8FDB\u4ECE\u603B\u5C06\u5185\u95F4\u6765\u8BF4\u8BDD\u5BF9\u7ED9\u4F1A\u628A\u6CA1\u8BA9\u6837\u600E\u4E48\u53BB\u91CC\u4E24\u8D77\u5E26\u542C\u8BF4\u53D8\u4EEC\u8FD9\u4E3A\u4E48\u7740\u8BF4\u5BF9\u8BA9\u7ED9\u6837\u600E\u4E24\u5E26\u542C\u53D8\u5934\u7ECF\u52A8\u95EE\u5E94\u5173\u8FDB\u4ECE\u95F4\u957F\u8F66\u95E8\u89C1\u4E66\u7535\u4F24\u53D1\u8FC7\u65F6\u8FD8\u5F00\u5199\u8BDD\u8FB9\u4E1C\u5904\u529E\u5E2E\u5B9D\u5907\u7B14\u4EA7\u573A\u89C6\u8BA4\u673A\u4E1A\u5F20\u8282\u8BED\u867D\u968F\u5C81\u5B59\u635F\u7F29\u9501\u6001\u644A\u8D2A\u6EE9\u575B\u53F9\u6C64\u70EB\u6D9B\u8BA8\u817E\u94C1\u5385\u94DC\u7EDF\u56FE\u6D82\u56E2\u9893\u817F\u6258\u8131\u6D3C\u889C\u7F51\u4F2A\u8FDD\u56F4\u7EAC\u4F1F\u536B\u6E29\u95FB\u7A33\u6DA1\u7A9D\u545C\u575E\u59A9\u96FE\u52A1\u8BEF\u9521\u727A\u88AD\u4E60\u620F\u7EC6\u867E\u5413\u663E\u9669\u7EBF\u5BAA\u53BF\u54CD\u9879\u9500\u6653\u4E9B\u6CC4\u8C22\u950C\u5174\u6C79\u7EE3\u9508\u987B\u865A\u5618\u8BB8\u53D9\u7EEA\u7EED\u8F69\u60AC\u9009\u8BE2\u5BFB\u8BAD\u8BAF\u900A\u538B\u9E26\u9E2D\u54D1\u4E9A\u8BB6\u4E25\u5CA9\u76D0\u538C\u626C\u9633\u517B\u7476\u6447\u5C27\u9065\u7A91\u836F\u7237\u9875\u53F6\u533B\u4EBF\u4E49\u827A\u8BAE\u8BD1\u5F02\u836B\u9634\u94F6\u996E\u9690\u9E70\u5A74\u83B9\u8425\u8367\u8747\u8D62\u9896\u54DF\u62E5\u4F63\u548F\u8E0A\u6D8C\u75C8\u4F18\u72B9\u6CB9\u90AE\u94C0\u6E38\u8BF1\u9C7C\u6E14\u5A31\u4E0E\u5C7F\u5401\u9A6D\u72F1\u8A89\u9884\u6E0A\u5458\u5706\u56ED\u8F95\u8FDC\u6028\u613F\u7EA6\u8DC3\u94A5\u5CB3\u7CA4\u60A6\u9605\u4E91\u5300\u9668\u8FD0\u8574\u915D\u6655\u97F5\u6742\u707E\u8F7D\u6512\u6682\u8D5E\u51FF\u7076\u5219\u62E9\u6CFD\u8D23\u8D3C\u95F8\u624E\u658B\u503A\u6BE1\u6218\u6808\u5360\u7C98\u6DA8\u5E10\u8D26\u80C0\u8D75\u7167\u6298\u54F2\u9488\u4FA6\u73CD\u771F\u8BCA\u9547\u9635\u4E89\u5F81\u6323\u7741\u72F0\u8BC1\u652F\u53EA\u7EC7\u804C\u6267\u7EB8\u6307\u63B7\u5E1C\u8D28\u949F\u7EC8\u79CD\u80BF\u91CD\u5468\u6D32\u663C\u6731\u732A\u8BF8\u8BDB\u70DB\u77A9\u5C5E\u8457\u52A9\u94F8\u7B51\u6293\u62FD\u4E13\u7816\u8F6C\u8D5A\u5E84\u6869\u88C5\u58EE\u72B6\u9525\u8FFD\u51C6\u6D4A\u7EB5\u90B9\u963B\u7EC4\u94BB\u522B\u6CA1\u4E48\u4E3A\u4EC0\u4E48\u600E\u4E48\u5982\u679C\u56E0\u4E3A\u6240\u4EE5\u4F46\u662F\u800C\u4E14\u7136\u540E\u77E5\u9053\u770B\u89C1\u89C9\u5F97"
      );
      CHINESE_INDICATOR_CHARS = new Set(
        "\u7684\u4E86\u662F\u5728\u6211\u6709\u4E2A\u4EBA\u8FD9\u4E3A\u8BF4\u548C\u65F6\u8981\u4F60\u3479\u540E\u5BF9\u7740\u91CC\u53BB\u8FC7\u53D1\u90FD\u7ECF\u5F53\u4E0E\u5B66\u8FDB\u8FD8\u6CA1\u73B0\u5979\u4ED6\u4EEC\u5199\u542C\u5934\u95EE\u8BDD\u5E26\u8BA9\u6837\u7ED9\u4ECE\u5173\u53D8\u603B\u4E24\u5E94\u95F4\u957F\u8F66\u95E8\u89C1\u4E66\u7535\u4F24\u52A8\u5F00\u6761\u8FB9\u4E1C\u5904\u529E\u5E2E\u5B9D\u5907\u7B14\u4EA7\u573A\u89C6\u8BA4\u673A\u5B9E\u4E1A\u5F20\u8282\u8BED\u867D\u968F\u5C81\u5B59\u635F\u7F29\u9501\u6001\u6EE9\u575B\u53F9\u6C64\u8BA8\u4F53\u94C1\u5385\u7EDF\u56FE\u56E2\u8131\u7F51\u4F2A\u8FDD\u56F4\u536B\u95FB\u7A33\u52A1\u8BEF\u88AD\u4E60\u620F\u7EC6\u663E\u9669\u7EBF\u53BF\u54CD\u9879\u9500\u4E9B\u8C22\u5174\u987B\u865A\u8BB8\u53D9\u7EED\u9009\u8BE2\u5BFB\u8BAD\u538B\u4E25\u5CA9\u76D0\u538C\u626C\u9633\u517B\u836F\u9875\u53F6\u533B\u4EBF\u4E49\u827A\u8BAE\u8BD1\u5F02\u9690\u9E70\u5A74\u8425\u8D62\u4F18\u72B9\u6CB9\u90AE\u6CB9\u6E38\u8BF1\u9C7C\u6E14\u5A31\u4E0E\u5C7F\u8BED\u5401\u72F1\u8A89\u9884\u5458\u5706\u56ED\u8FDC\u6028\u613F\u7EA6\u8DC3\u8FD0\u6742\u707E\u8F7D\u6682\u8D5E\u5219\u62E9\u6CFD\u8D23\u8D3C\u6218\u5F20\u8D75\u7167\u9488\u4FA6\u73CD\u8BCA\u9547\u9635\u4E89\u5F81\u6323\u7741\u8BC1\u53EA\u7EC7\u804C\u6267\u7EB8\u6307\u8D28\u949F\u7EC8\u79CD\u91CD\u5468\u663C\u8BF8\u6731\u73E0\u77A9\u52A9\u4E13\u7816\u8F6C\u8D5A\u5E84\u88C5\u58EE\u72B6\u8FFD\u51C6\u603B\u7EC4\u5417\u5427\u5462\u554A\u4E48\u600E\u8C01\u4E3A\u4EC0\u4E48\u600E\u4E48\u56E0\u4E3A\u6240\u4EE5\u5982\u679C\u4F46\u662F"
      );
    }
  });

  // src/core/chunker.ts
  function chunkArray(array, size) {
    const chunks = [];
    for (let i = 0; i < array.length; i += size) {
      chunks.push(array.slice(i, i + size));
    }
    return chunks;
  }
  function isDialogueLine(text) {
    if (!text) return false;
    return DIALOGUE_START_RE.test(text);
  }
  function isSceneBreakLine(text) {
    if (!text) return true;
    const trimmed = text.trim();
    if (trimmed.length === 0) return true;
    if (trimmed.length > 24) return false;
    return !SCENE_BREAK_CONTENT_RE.test(trimmed);
  }
  function selectSafePiggybackItems(baseChunk, candidateEmptyItems, maxChars = CHUNK_BUDGET_CHARACTERS, maxItems = CHUNK_PIGGYBACK_MAX_ITEMS) {
    if (!candidateEmptyItems || candidateEmptyItems.length === 0) {
      return { fitted: [], deferred: [] };
    }
    let currentChars = baseChunk.reduce((sum, it) => sum + (it.text ? it.text.length : 0), 0);
    let currentCount = baseChunk.length;
    const fitted = [];
    const deferred = [];
    for (const item of candidateEmptyItems) {
      const itemLen = item.text ? item.text.length : 0;
      if (currentCount + 1 <= maxItems && currentChars + itemLen <= maxChars) {
        fitted.push(item);
        currentCount += 1;
        currentChars += itemLen;
      } else {
        deferred.push(item);
      }
    }
    return { fitted, deferred };
  }
  function solveBalancedPartition(seg, prefixChars, initialK, effectiveHardCharLimit, effectiveSoftCharLimit, resolvedHardLimit, isCustomLimits, enableNaturalBoundary, firstChunkWeightFactor) {
    const n = seg.length;
    const totalChars = prefixChars[n];
    const boundaryAdjust = new Float64Array(n + 1);
    if (enableNaturalBoundary) {
      for (let i = 1; i < n; i++) {
        const prevText = seg[i - 1].text || "";
        const nextText = seg[i].text || "";
        if (isSceneBreakLine(prevText) || isSceneBreakLine(nextText)) {
          boundaryAdjust[i] = -0.08;
        } else {
          const prevDiag = isDialogueLine(prevText);
          const nextDiag = isDialogueLine(nextText);
          if (prevDiag && nextDiag) {
            boundaryAdjust[i] = 0.06;
          } else if (prevDiag && !nextDiag) {
            boundaryAdjust[i] = -0.03;
          }
        }
      }
    }
    const charPressure = totalChars > 0 ? Math.min(1, totalChars / Math.max(1, effectiveHardCharLimit)) : 0;
    const charWeight = totalChars > 0 ? isCustomLimits ? 0.65 * charPressure : 0.65 : 0;
    const itemWeight = 1 - charWeight;
    for (let targetK = Math.max(1, Math.min(initialK, n)); targetK <= n; targetK++) {
      const targetShares = new Float64Array(targetK + 1);
      if (!isCustomLimits && targetK >= 2 && firstChunkWeightFactor < 1) {
        const firstShare = 1 / targetK * firstChunkWeightFactor;
        const restShare = (1 - firstShare) / (targetK - 1);
        targetShares[1] = firstShare;
        for (let c = 2; c <= targetK; c++) targetShares[c] = restShare;
      } else {
        for (let c = 1; c <= targetK; c++) targetShares[c] = 1 / targetK;
      }
      const stride = n + 1;
      const dp = new Float64Array((targetK + 1) * stride);
      dp.fill(Infinity);
      const parent = new Int32Array((targetK + 1) * stride);
      dp[0] = 0;
      for (let c = 1; c <= targetK; c++) {
        const maxI = n - (targetK - c);
        const prevRowOffset = (c - 1) * stride;
        const currRowOffset = c * stride;
        const targetShare = targetShares[c];
        for (let i = c; i <= maxI; i++) {
          const minP = Math.max(c - 1, i - resolvedHardLimit);
          let bestCost = Infinity;
          let bestP = -1;
          for (let p = i - 1; p >= minP; p--) {
            const segChars = prefixChars[i] - prefixChars[p];
            if (segChars > effectiveHardCharLimit) {
              break;
            }
            const prevCost = dp[prevRowOffset + p];
            if (prevCost === Infinity) continue;
            const segLen = i - p;
            const actualShare = charWeight * (totalChars > 0 ? segChars / totalChars : 0) + itemWeight * (segLen / n);
            const diff = actualShare - targetShare;
            let cost = prevCost + diff * diff * 100;
            if (!isCustomLimits) {
              if (n >= 30 && segLen < 12) {
                const shortfall = 12 - segLen;
                cost += shortfall * shortfall * 0.25;
              }
              if (segChars > effectiveSoftCharLimit) {
                const overRatio = (segChars - effectiveSoftCharLimit) / Math.max(1, effectiveHardCharLimit);
                cost += overRatio * overRatio * 25;
              }
            }
            if (i < n) {
              cost += boundaryAdjust[i];
            }
            if (cost < bestCost) {
              bestCost = cost;
              bestP = p;
            }
          }
          if (bestP !== -1) {
            dp[currRowOffset + i] = bestCost;
            parent[currRowOffset + i] = bestP;
          }
        }
      }
      if (dp[targetK * stride + n] < Infinity) {
        const result = new Array(targetK);
        let curr = n;
        for (let c = targetK; c >= 1; c--) {
          const p = parent[c * stride + curr];
          result[c - 1] = seg.slice(p, curr);
          curr = p;
        }
        return result;
      }
    }
    const fallback = [];
    let cur = [];
    let curChars = 0;
    for (const item of seg) {
      const len = item.text ? item.text.length : 0;
      if (cur.length > 0 && (curChars + len > effectiveHardCharLimit || cur.length >= resolvedHardLimit)) {
        fallback.push(cur);
        cur = [];
        curChars = 0;
      }
      cur.push(item);
      curChars += len;
    }
    if (cur.length > 0) fallback.push(cur);
    return fallback;
  }
  function createBudgetChunks(items, maxChars = CHUNK_BUDGET_CHARACTERS, maxItems = CHUNK_BUDGET_MAX_ITEMS, hardMaxItemsOrOptions, denseCharsThreshold) {
    if (!items || items.length === 0) return [];
    if (items.length === 1) return [[items[0]]];
    const opts = typeof hardMaxItemsOrOptions === "object" && hardMaxItemsOrOptions !== null ? hardMaxItemsOrOptions : { hardMaxItems: hardMaxItemsOrOptions, denseCharsThreshold };
    const explicitHardMax = opts.hardMaxItems;
    const isCustomLimits = maxChars !== CHUNK_BUDGET_CHARACTERS || maxItems !== CHUNK_BUDGET_MAX_ITEMS || explicitHardMax !== void 0 || opts.denseCharsThreshold !== void 0;
    const isRetranslation = Boolean(opts.isRetranslation);
    const resolvedHardLimit = Math.max(
      1,
      explicitHardMax ?? (maxItems !== CHUNK_BUDGET_MAX_ITEMS ? maxItems : isRetranslation ? 60 : CHUNK_HARD_MAX_ITEMS)
    );
    const effectiveHardCharLimit = Math.max(
      1,
      !isCustomLimits && isRetranslation ? Math.min(maxChars, 1750) : maxChars
    );
    const effectiveSoftCharLimit = isCustomLimits ? effectiveHardCharLimit : isRetranslation ? 1550 : CHUNK_SOFT_BUDGET_CHARACTERS;
    const singleShotCharLimit = isCustomLimits ? effectiveHardCharLimit : isRetranslation ? 1600 : CHUNK_SINGLE_SHOT_MAX_CHARS;
    const enableNaturalBoundary = !isCustomLimits && opts.enableNaturalBoundary !== false;
    const firstChunkWeightFactor = opts.firstChunkWeightFactor ?? 0.92;
    const lengths = new Int32Array(items.length);
    for (let i = 0; i < items.length; i++) {
      lengths[i] = items[i].text ? items[i].text.length : 0;
    }
    const partitionNormalSegment = (seg) => {
      const n = seg.length;
      if (n === 0) return [];
      if (n === 1) return [seg];
      const prefixChars = new Int32Array(n + 1);
      for (let i = 0; i < n; i++) {
        prefixChars[i + 1] = prefixChars[i] + (seg[i].text ? seg[i].text.length : 0);
      }
      const totalChars = prefixChars[n];
      if (isCustomLimits) {
        if (n <= resolvedHardLimit && totalChars <= effectiveHardCharLimit) {
          return [seg];
        }
        const k2 = Math.max(
          2,
          Math.ceil(totalChars / effectiveHardCharLimit),
          Math.ceil(n / resolvedHardLimit)
        );
        return solveBalancedPartition(
          seg,
          prefixChars,
          k2,
          effectiveHardCharLimit,
          effectiveSoftCharLimit,
          resolvedHardLimit,
          true,
          false,
          1
        );
      }
      const avgChars = totalChars / n;
      const densityRatio = Math.max(0, Math.min(1, (avgChars - 18) / (34 - 18)));
      const maxDialogueSingle = isRetranslation ? 58 : 74;
      const maxDenseSingle = isRetranslation ? 45 : CHUNK_SINGLE_SHOT_DENSE_ITEMS;
      const singleShotItemCap = Math.min(
        resolvedHardLimit,
        Math.round(maxDialogueSingle - densityRatio * (maxDialogueSingle - maxDenseSingle))
      );
      if (n <= singleShotItemCap && totalChars <= singleShotCharLimit && totalChars + n * 2 <= effectiveHardCharLimit) {
        return [seg];
      }
      const maxDialogueMulti = isRetranslation ? 52 : 70;
      const maxDenseMulti = isRetranslation ? 42 : 50;
      const multiChunkItemCap = Math.min(
        resolvedHardLimit,
        Math.round(maxDialogueMulti - densityRatio * (maxDialogueMulti - maxDenseMulti))
      );
      const k = Math.max(
        2,
        Math.ceil(totalChars / effectiveSoftCharLimit),
        Math.ceil(n / multiChunkItemCap)
      );
      return solveBalancedPartition(
        seg,
        prefixChars,
        k,
        effectiveHardCharLimit,
        effectiveSoftCharLimit,
        resolvedHardLimit,
        false,
        enableNaturalBoundary,
        firstChunkWeightFactor
      );
    };
    const outlierCharCutoff = isRetranslation ? 1250 : CHUNK_OUTLIER_CHAR_THRESHOLD;
    const allChunks = [];
    let normalBuffer = [];
    for (let i = 0; i < items.length; i++) {
      const len = lengths[i];
      const cannotMergePrev = i === 0 || lengths[i - 1] + len > effectiveHardCharLimit;
      const cannotMergeNext = i === items.length - 1 || len + lengths[i + 1] > effectiveHardCharLimit;
      const isOutlier = len >= effectiveHardCharLimit || !isCustomLimits && len >= outlierCharCutoff || cannotMergePrev && cannotMergeNext;
      if (isOutlier) {
        if (normalBuffer.length > 0) {
          allChunks.push(...partitionNormalSegment(normalBuffer));
          normalBuffer = [];
        }
        allChunks.push([items[i]]);
      } else {
        normalBuffer.push(items[i]);
      }
    }
    if (normalBuffer.length > 0) {
      allChunks.push(...partitionNormalSegment(normalBuffer));
    }
    return allChunks;
  }
  var CHUNK_BUDGET_CHARACTERS, CHUNK_SOFT_BUDGET_CHARACTERS, CHUNK_SINGLE_SHOT_MAX_CHARS, CHUNK_BUDGET_MAX_ITEMS, CHUNK_SINGLE_SHOT_DENSE_ITEMS, CHUNK_HARD_MAX_ITEMS, CHUNK_OUTLIER_CHAR_THRESHOLD, CHUNK_PIGGYBACK_MAX_ITEMS, DIALOGUE_START_RE, SCENE_BREAK_CONTENT_RE;
  var init_chunker = __esm({
    "src/core/chunker.ts"() {
      "use strict";
      CHUNK_BUDGET_CHARACTERS = 2e3;
      CHUNK_SOFT_BUDGET_CHARACTERS = 1840;
      CHUNK_SINGLE_SHOT_MAX_CHARS = 1850;
      CHUNK_BUDGET_MAX_ITEMS = 45;
      CHUNK_SINGLE_SHOT_DENSE_ITEMS = 54;
      CHUNK_HARD_MAX_ITEMS = 75;
      CHUNK_OUTLIER_CHAR_THRESHOLD = 1400;
      CHUNK_PIGGYBACK_MAX_ITEMS = 68;
      DIALOGUE_START_RE = /^[\s\u3000]*[「『（(“"']/u;
      SCENE_BREAK_CONTENT_RE = /[\p{L}\p{N}]/u;
    }
  });

  // src/core/turbo.ts
  function isUsDstRule(d = /* @__PURE__ */ new Date()) {
    const utcMs = d.getTime();
    const year = new Date(utcMs).getUTCFullYear();
    const march1 = new Date(Date.UTC(year, 2, 1));
    const firstSunMarch = (7 - march1.getUTCDay()) % 7 + 1;
    const secondSunMarch = firstSunMarch + 7;
    const dstStartUtc = Date.UTC(year, 2, secondSunMarch, 10, 0, 0);
    const nov1 = new Date(Date.UTC(year, 10, 1));
    const firstSunNov = (7 - nov1.getUTCDay()) % 7 + 1;
    const dstEndUtc = Date.UTC(year, 10, firstSunNov, 9, 0, 0);
    return utcMs >= dstStartUtc && utcMs < dstEndUtc;
  }
  function getNextLaMidnightTimestamp(now = /* @__PURE__ */ new Date()) {
    try {
      const currentLaDate = new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Los_Angeles"
      }).format(now);
      let low = now.getTime();
      let high = now.getTime() + 27 * 3600 * 1e3;
      while (high - low > 1e3) {
        const mid = Math.floor((low + high) / 2);
        const midDate = new Intl.DateTimeFormat("en-CA", {
          timeZone: "America/Los_Angeles"
        }).format(new Date(mid));
        if (midDate === currentLaDate) {
          low = mid;
        } else {
          high = mid;
        }
      }
      return Math.ceil(high / 1e3) * 1e3;
    } catch (_) {
      const target = new Date(now.getTime());
      target.setHours(isUsDstRule(now) ? 16 : 17, 0, 0, 0);
      if (now.getTime() >= target.getTime()) {
        target.setDate(target.getDate() + 1);
      }
      return target.getTime();
    }
  }
  function detectCutoffInfo(turboCutoffHour = null) {
    if (turboCutoffHour === 16) {
      return { hour: 16, isDst: true, label: "16:00 (\uC218\uB3D9)" };
    }
    if (turboCutoffHour === 17) {
      return { hour: 17, isDst: false, label: "17:00 (\uC218\uB3D9)" };
    }
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: "America/Los_Angeles",
        timeZoneName: "short"
      }).formatToParts(/* @__PURE__ */ new Date());
      const tzName = parts.find((p) => p.type === "timeZoneName")?.value || "";
      const isDst = tzName.includes("PDT") || !tzName.includes("PST") && isUsDstRule(/* @__PURE__ */ new Date());
      return {
        hour: isDst ? 16 : 17,
        isDst,
        label: isDst ? "16:00 (\uC368\uBA38\uD0C0\uC784)" : "17:00 (\uD45C\uC900\uC2DC)"
      };
    } catch (e) {
      const isDst = isUsDstRule(/* @__PURE__ */ new Date());
      return {
        hour: isDst ? 16 : 17,
        isDst,
        label: isDst ? "16:00 (\uC368\uBA38\uD0C0\uC784)" : "17:00 (\uD45C\uC900\uC2DC)"
      };
    }
  }
  function calculateNextCutoffTimestamp(cutoffHour) {
    if (cutoffHour === 16 || cutoffHour === 17) {
      const now = /* @__PURE__ */ new Date();
      const target = new Date(now.getFullYear(), now.getMonth(), now.getDate(), cutoffHour, 0, 0, 0);
      if (now.getTime() >= target.getTime()) {
        target.setDate(target.getDate() + 1);
      }
      return target.getTime();
    }
    return getNextLaMidnightTimestamp(/* @__PURE__ */ new Date());
  }
  function checkCutoffTimeReached(turboCutoffHour, turboTargetTimestamp) {
    let target = turboTargetTimestamp;
    if (!target) {
      const info = detectCutoffInfo(turboCutoffHour);
      target = calculateNextCutoffTimestamp(info.hour);
    }
    return Date.now() >= target;
  }
  function shouldBlockAutoTranslationOnInit(flags) {
    if (flags.turboAbortedOnLoad || flags.isTranslationCancelled) {
      return { blocked: true, shouldAbortTurbo: false };
    }
    if (flags.isTurboMode && checkCutoffTimeReached(flags.turboCutoffHour, flags.turboTargetTimestamp)) {
      return { blocked: true, shouldAbortTurbo: true };
    }
    return { blocked: false, shouldAbortTurbo: false };
  }
  function getCurrentQuotaWindow(now = /* @__PURE__ */ new Date(), turboCutoffHour = null) {
    if (turboCutoffHour === 16 || turboCutoffHour === 17) {
      const year = now.getFullYear();
      const month = String(now.getMonth() + 1).padStart(2, "0");
      const day = String(now.getDate()).padStart(2, "0");
      const hour = now.getHours();
      if (hour < turboCutoffHour) {
        const prev = new Date(now.getTime() - 24 * 3600 * 1e3);
        const pYear = prev.getFullYear();
        const pMonth = String(prev.getMonth() + 1).padStart(2, "0");
        const pDay = String(prev.getDate()).padStart(2, "0");
        return `${pYear}-${pMonth}-${pDay}_${turboCutoffHour}`;
      }
      return `${year}-${month}-${day}_${turboCutoffHour}`;
    }
    try {
      const laDate = new Intl.DateTimeFormat("en-CA", {
        timeZone: "America/Los_Angeles"
      }).format(now);
      const info = detectCutoffInfo(turboCutoffHour);
      return `${laDate}_${info.hour}`;
    } catch (_) {
      const info = detectCutoffInfo(turboCutoffHour);
      const cutoffHour = info.hour;
      const hour = now.getHours();
      if (hour < cutoffHour) {
        const prev = new Date(now.getTime() - 24 * 3600 * 1e3);
        return `${prev.getFullYear()}-${String(prev.getMonth() + 1).padStart(2, "0")}-${String(prev.getDate()).padStart(2, "0")}_${cutoffHour}`;
      }
      return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}_${cutoffHour}`;
    }
  }
  var init_turbo = __esm({
    "src/core/turbo.ts"() {
      "use strict";
    }
  });

  // src/core/adaptive_throttle.ts
  async function recordRecentEpisode(cleanUrl) {
    if (!cleanUrl) return;
    const now = Date.now();
    const tenMinutesAgo = now - 10 * 60 * 1e3;
    try {
      const data = await chrome.storage.local.get(RECENT_EPISODES_STORAGE_KEY);
      let list = Array.isArray(data[RECENT_EPISODES_STORAGE_KEY]) ? data[RECENT_EPISODES_STORAGE_KEY].filter((item) => item && item.timestamp >= tenMinutesAgo) : [];
      const existingIndex = list.findIndex((item) => item.url === cleanUrl);
      if (existingIndex >= 0) {
        list[existingIndex].timestamp = now;
      } else {
        list.push({ url: cleanUrl, timestamp: now });
      }
      recentEpisodesMemoryCache = list;
      await chrome.storage.local.set({ [RECENT_EPISODES_STORAGE_KEY]: list });
    } catch (e) {
      console.warn("[recordRecentEpisode] Failed to save recent episode:", e);
    }
  }
  async function getRecentEpisodeCount(windowMinutes = 5) {
    const now = Date.now();
    const cutoffTime = now - windowMinutes * 60 * 1e3;
    try {
      const data = await chrome.storage.local.get(RECENT_EPISODES_STORAGE_KEY);
      const list = Array.isArray(data[RECENT_EPISODES_STORAGE_KEY]) ? data[RECENT_EPISODES_STORAGE_KEY] : recentEpisodesMemoryCache;
      recentEpisodesMemoryCache = list;
      const recentItems = list.filter((item) => item && item.timestamp >= cutoffTime && item.url);
      const uniqueUrls = new Set(recentItems.map((item) => item.url));
      return uniqueUrls.size;
    } catch (e) {
      console.warn("[getRecentEpisodeCount] Fallback to memory cache:", e);
      const recentItems = recentEpisodesMemoryCache.filter((item) => item && item.timestamp >= cutoffTime && item.url);
      return new Set(recentItems.map((item) => item.url)).size;
    }
  }
  function calculateAdaptiveEpisodeDelay(recentCount, isTurbo) {
    if (isTurbo) {
      if (recentCount <= 2) return 8e3;
      if (recentCount === 3) return 15e3;
      if (recentCount === 4) return 22e3;
      if (recentCount === 5) return 3e4;
      if (recentCount === 6) return 4e4;
      return 55e3;
    }
    if (recentCount <= 4) return 6e4;
    if (recentCount <= 6) return 75e3;
    return 9e4;
  }
  function calculateAdaptiveChunkDelay(recentCount, isTurbo) {
    if (isTurbo) {
      if (recentCount <= 3) return 2e3;
      if (recentCount <= 5) return 3e3;
      return 4500;
    }
    if (recentCount <= 4) return 5e3;
    return 6500;
  }
  function getNovelWorkKey(customUrl, customNovelTitle) {
    const url = customUrl ?? (typeof window !== "undefined" ? window.location.href : "");
    let host = "";
    try {
      host = customUrl ? new URL(customUrl).hostname : typeof window !== "undefined" ? window.location.hostname : "";
    } catch (_) {
      host = typeof window !== "undefined" ? window.location.hostname : "";
    }
    if (host.includes("kakuyomu.jp")) {
      const match = url.match(/\/works\/(\d+)/);
      if (match) return `kakuyomu_${match[1]}`;
    }
    if (host.includes("syosetu.com")) {
      const match = url.match(/\/(n\d+[a-z]+)(\/|$)/i);
      if (match) return `syosetu_${match[1].toLowerCase()}`;
    }
    if (host.includes("novelup.plus")) {
      const match = url.match(/\/story\/(\d+)/);
      if (match) return `novelup_${match[1]}`;
    }
    if (host.includes("syosetu.org")) {
      const match = url.match(/\/novel\/(\d+)/);
      if (match) return `hameln_${match[1]}`;
    }
    if (host.includes("alphapolis.co.jp")) {
      const match = url.match(/\/novel\/(\d+)\/(\d+)/);
      if (match) return `alphapolis_${match[1]}_${match[2]}`;
      const fallbackMatch = url.match(/\/novel\/(\d+)/);
      if (fallbackMatch) return `alphapolis_${fallbackMatch[1]}`;
    }
    const novelTitle = customNovelTitle || "";
    if (novelTitle && novelTitle !== "\uAE30\uBCF8 \uC18C\uC124" && novelTitle !== "\u9589\u3058\u308B") {
      const sanitized = novelTitle.trim().replace(/[^a-zA-Z0-9가-힣\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff_]/g, "_");
      if (sanitized && sanitized.replace(/_/g, "").length > 0) {
        return `novel_${sanitized}`;
      }
    }
    return "default";
  }
  async function updateAndGetBatchCount(currentCleanUrl, onLog, novelTitle = "", turboCutoffHour = null) {
    const workKey = getNovelWorkKey(currentCleanUrl, novelTitle);
    const stateKey = `lanovel_batch_state_${workKey}`;
    try {
      const allKeys = await chrome.storage.local.get(null);
      const legacyKeys = Object.keys(allKeys).filter((k) => k.startsWith("lanovel_batch_count_"));
      if (legacyKeys.length > 0) {
        await chrome.storage.local.remove(legacyKeys);
      }
    } catch (_) {
    }
    const currentWindow = getCurrentQuotaWindow(/* @__PURE__ */ new Date(), turboCutoffHour);
    const cutoffInfo = detectCutoffInfo(turboCutoffHour);
    const cutoffHour = cutoffInfo.hour;
    const now = Date.now();
    const SESSION_TIMEOUT_MS = 30 * 60 * 1e3;
    const batchState = {
      consecutiveCount: 0,
      lastUpdated: 0,
      lastUrl: "",
      window: currentWindow
    };
    try {
      const stored = await chrome.storage.local.get(stateKey);
      if (stored && stored[stateKey]) {
        const s = stored[stateKey];
        batchState.consecutiveCount = typeof s.consecutiveCount === "number" ? s.consecutiveCount : 0;
        batchState.lastUpdated = s.lastUpdated || 0;
        batchState.lastUrl = s.lastUrl || "";
        batchState.window = s.window || currentWindow;
      }
    } catch (e) {
      console.warn("[Notification] Failed to read batch state from storage:", e);
    }
    if (batchState.window && batchState.window !== currentWindow) {
      if (onLog) {
        onLog(`\u{1F504} [\uC77C\uC77C \uAC31\uC2E0] Gemini API \uCFFC\uD130 \uCD08\uAE30\uD654 \uC2DC\uAC04(${cutoffHour}\uC2DC)\uC5D0 \uB3C4\uB2EC\uD558\uC5EC \uC774\uBC88 \uC138\uC158 \uC5F0\uC18D \uBC88\uC5ED \uCE74\uC6B4\uD130\uB97C \uC0C8\uB85C \uC2DC\uC791\uD569\uB2C8\uB2E4.`);
      }
      batchState.consecutiveCount = 0;
      batchState.lastUrl = "";
      batchState.window = currentWindow;
    }
    const isSessionExpired = !batchState.lastUpdated || now - batchState.lastUpdated > SESSION_TIMEOUT_MS;
    if (isSessionExpired) {
      batchState.consecutiveCount = 0;
      batchState.lastUrl = "";
    }
    const isSameEpisode = Boolean(batchState.lastUrl && batchState.lastUrl === currentCleanUrl);
    if (isSameEpisode) {
      if (!batchState.consecutiveCount || batchState.consecutiveCount < 1) {
        batchState.consecutiveCount = 1;
      }
      if (onLog) {
        onLog(`[\uBC88\uC5ED \uC9C4\uD589 \uCE74\uC6B4\uD130] \uB3D9\uC77C \uD68C\uCC28 \uC7AC\uBC88\uC5ED \uAC10\uC9C0: \uC774\uBC88 \uC5F0\uC18D \uBC88\uC5ED \uCE74\uC6B4\uD130\uB97C \uC720\uC9C0\uD569\uB2C8\uB2E4. (${batchState.consecutiveCount}\uD654)`);
      }
    } else {
      batchState.consecutiveCount = (batchState.consecutiveCount || 0) + 1;
    }
    batchState.lastUpdated = now;
    batchState.lastUrl = currentCleanUrl;
    batchState.window = currentWindow;
    try {
      await chrome.storage.local.set({ [stateKey]: batchState });
    } catch (e) {
      console.warn("[Notification] Failed to save batch state:", e);
    }
    let novelTodayCount = batchState.consecutiveCount;
    let totalTodayCount = cachedTodayTotalEpisodes || 0;
    try {
      const syncUrl = `/api/translation_session_count?url=${encodeURIComponent(currentCleanUrl)}&work_key=${encodeURIComponent(workKey)}&novel_title=${encodeURIComponent(novelTitle || "")}`;
      const serverResp = await serverFetch(syncUrl);
      if (serverResp.ok) {
        const serverData = await serverResp.json();
        if (typeof serverData.total_today_count === "number") {
          totalTodayCount = serverData.total_today_count;
          cachedTodayTotalEpisodes = totalTodayCount;
        }
        if (typeof serverData.count === "number" && serverData.count > 0) {
          novelTodayCount = serverData.count;
        }
      }
    } catch (_) {
    }
    return {
      consecutiveCount: batchState.consecutiveCount,
      novelTodayCount,
      totalTodayCount
    };
  }
  async function sendProgressNotification(novelTitle, episodeTitle, current, total, percentage, url, episodeCount = null) {
    try {
      const payload = {
        novel_title: novelTitle || "",
        episode_title: episodeTitle || "",
        current,
        total,
        percentage,
        url: url || ""
      };
      if (episodeCount !== null && episodeCount !== void 0) {
        payload.episode_count = episodeCount;
      }
      await serverFetch("http://127.0.0.1:8001/api/notifications/progress", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
    } catch (e) {
    }
  }
  async function sendCompleteNotification(novelTitle, episodeTitle, totalCount, url, episodeCount = null) {
    try {
      const payload = {
        novel_title: novelTitle || "",
        episode_title: episodeTitle || "",
        total_count: totalCount,
        url: url || ""
      };
      if (episodeCount !== null && episodeCount !== void 0) {
        payload.episode_count = episodeCount;
      }
      await serverFetch("http://127.0.0.1:8001/api/notifications/complete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
    } catch (e) {
    }
  }
  var RECENT_EPISODES_STORAGE_KEY, recentEpisodesMemoryCache, cachedTodayTotalEpisodes;
  var init_adaptive_throttle = __esm({
    "src/core/adaptive_throttle.ts"() {
      "use strict";
      init_api_client();
      init_turbo();
      RECENT_EPISODES_STORAGE_KEY = "lanovel_recent_episodes";
      recentEpisodesMemoryCache = [];
      cachedTodayTotalEpisodes = 0;
    }
  });

  // src/ui/review_panel.ts
  function focusAndScrollToPid(pid) {
    if (!pid) return;
    const targetP = document.getElementById(pid);
    if (targetP) {
      targetP.scrollIntoView({ behavior: "smooth", block: "center" });
      targetP.classList.remove("lanovel-highlight-pulse");
      void targetP.offsetWidth;
      targetP.classList.add("lanovel-highlight-pulse");
      setTimeout(() => {
        targetP.classList.remove("lanovel-highlight-pulse");
      }, 1800);
    }
    const row = document.querySelector(`tr[data-pid="${pid}"]`);
    if (row) {
      showSidebar();
      row.scrollIntoView({ behavior: "smooth", block: "center" });
      row.classList.remove("lanovel-row-highlight");
      void row.offsetWidth;
      row.classList.add("lanovel-row-highlight");
      setTimeout(() => {
        row.classList.remove("lanovel-row-highlight");
      }, 1800);
    }
  }
  function highlightReviewTargetDOMs() {
    if (!state.reviewTargetPids || state.reviewTargetPids.size === 0) return;
    state.reviewTargetPids.forEach((pid) => {
      const p = document.getElementById(pid);
      if (p) {
        p.classList.add("review-target-dom");
        p.title = "\u26A1 [\uC54C\uB9BC \uC13C\uD130] \uC7AC\uBC88\uC5ED \uAC80\uC218 \uB300\uC0C1 \uBB38\uC7A5\uC785\uB2C8\uB2E4. \uD074\uB9AD \uC2DC \uC0AC\uC774\uB4DC\uBC14\uC5D0\uC11C \uD655\uC778\uD569\uB2C8\uB2E4.";
      }
    });
  }
  function updateSidebarReviewTargetHighlights() {
    if (!state.reviewTargetPids || state.reviewTargetPids.size === 0) return;
    state.reviewTargetPids.forEach((pid) => {
      const row = document.querySelector(`tr[data-pid="${pid}"]`);
      if (row) {
        row.classList.add("review-target-row");
        const oriCell = row.querySelector(".original-text");
        if (oriCell && !oriCell.querySelector(".review-badge")) {
          const badge = document.createElement("span");
          badge.className = "review-badge";
          badge.textContent = "\u26A1\uC7AC\uAC80\uC218";
          oriCell.prepend(badge);
        }
      }
    });
  }
  function updateReviewCardTranslation(pid, text, isWaiting = false) {
    const reviewTraEl = document.getElementById(`review-tra-${pid}`);
    if (!reviewTraEl) return;
    reviewTraEl.textContent = text;
    if (isWaiting) {
      reviewTraEl.classList.add("waiting");
    } else {
      reviewTraEl.classList.remove("waiting");
    }
  }
  function renderReviewTargetPanel() {
    const panel = document.getElementById("review-target-panel");
    if (!panel) return;
    if (!state.reviewTargetsData || !state.reviewTargetsData.targets || state.reviewTargetsData.targets.length === 0) {
      panel.style.display = "none";
      return;
    }
    const targets = state.reviewTargetsData.targets;
    const notifId = state.reviewTargetsData.notif_id;
    let cardsHtml = "";
    targets.forEach((t) => {
      const cached = state.translationCache.get(t.pid);
      const transText = cached && cached.translated ? cached.translated : "";
      const isWaiting = !transText || transText.includes("\uBC88\uC5ED \uC911");
      cardsHtml += `
      <div class="review-card" data-pid="${escapeHtml(t.pid)}" title="\uD074\uB9AD\uD558\uBA74 \uBCF8\uBB38 \uBC0F \uC0AC\uC774\uB4DC\uBC14\uC758 \uD574\uB2F9 \uBB38\uC7A5\uC73C\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4">
        <div class="review-card-pid">ID: ${escapeHtml(t.pid)} ${t.reason_category ? `(${escapeHtml(t.reason_category)})` : ""}</div>
        <div class="review-card-ori">\uC6D0\uBB38: ${escapeHtml(t.original || "")}</div>
        <div class="review-card-tra ${isWaiting ? "waiting" : ""}" id="review-tra-${escapeHtml(t.pid)}">
          ${isWaiting ? "\u23F3 \uBC88\uC5ED \uB300\uAE30 \uB610\uB294 \uC7AC\uBC88\uC5ED \uC9C4\uD589 \uC911..." : `\uBC88\uC5ED: ${escapeHtml(transText)}`}
        </div>
      </div>
    `;
    });
    panel.innerHTML = `
    <div class="review-panel-header">
      <div class="review-panel-title">
        <span>\u{1F514} \uC7AC\uBC88\uC5ED \uAC80\uC218 \uB300\uC0C1 (${targets.length}\uAC74)</span>
      </div>
      <div class="review-panel-actions">
        ${notifId ? `<button id="review-dismiss-notif-btn" class="review-dismiss-btn" title="\uAC80\uC218\uB97C \uC644\uB8CC\uD558\uACE0 \uC54C\uB9BC \uC13C\uD130\uC5D0\uC11C \uC774 \uC54C\uB9BC\uC744 \uB2EB\uC2B5\uB2C8\uB2E4">\u2713 \uAC80\uC218 \uC644\uB8CC</button>` : ""}
        <button id="review-panel-close-btn" class="review-panel-close-btn" title="\uD328\uB110 \uC811\uAE30">&times;</button>
      </div>
    </div>
    <div class="review-panel-body">
      ${cardsHtml}
    </div>
  `;
    panel.style.display = "block";
    panel.querySelectorAll(".review-card").forEach((card) => {
      card.addEventListener("click", () => {
        const pid = card.getAttribute("data-pid");
        if (pid) focusAndScrollToPid(pid);
      });
    });
    const closeBtn = document.getElementById("review-panel-close-btn");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        panel.style.display = "none";
      });
    }
    const dismissBtn = document.getElementById("review-dismiss-notif-btn");
    if (dismissBtn && notifId) {
      dismissBtn.addEventListener("click", async () => {
        try {
          dismissBtn.disabled = true;
          dismissBtn.textContent = "\uCC98\uB9AC \uC911...";
          await serverFetch(`http://127.0.0.1:8001/cleanup/notifications/${notifId}/dismiss`, {
            method: "POST"
          });
          try {
            await chrome.storage.local.set({ lastNotificationDismissed: Date.now() });
          } catch (storageErr) {
            console.warn("[ReviewTarget] Failed to notify popup via storage:", storageErr);
          }
          panel.style.display = "none";
          logToSidebar("\u2713 \uC7AC\uBC88\uC5ED \uAC80\uC218\uAC00 \uC644\uB8CC \uCC98\uB9AC\uB418\uC5B4 \uC54C\uB9BC\uC774 \uD574\uC81C\uB418\uC5C8\uC2B5\uB2C8\uB2E4.");
        } catch (e) {
          console.error("Failed to dismiss notification:", e);
          dismissBtn.disabled = false;
          dismissBtn.textContent = "\u2713 \uAC80\uC218 \uC644\uB8CC";
        }
      });
    }
  }
  async function checkAndLoadReviewTargets(cleanUrl) {
    try {
      let batchId = null;
      if (window.location.hash.includes("lanovel_review=")) {
        state.isReviewSession = true;
        const hashMatch = window.location.hash.match(/lanovel_review=([^&]+)/);
        if (hashMatch) {
          batchId = decodeURIComponent(hashMatch[1]);
        }
      } else if (window.location.hash.includes("lanovel_review")) {
        state.isReviewSession = true;
      }
      let apiUrl = `http://127.0.0.1:8001/cleanup/review_targets?url=${encodeURIComponent(cleanUrl)}`;
      if (batchId) {
        apiUrl += `&batch_id=${encodeURIComponent(batchId)}`;
      }
      const res = await serverFetch(apiUrl);
      if (!res.ok) return;
      const data = await res.json();
      if (data.has_targets && Array.isArray(data.targets) && data.targets.length > 0) {
        state.isReviewSession = true;
        state.reviewTargetsData = data;
        state.reviewTargetPids = new Set(data.targets.map((t) => t.pid).filter(Boolean));
        renderReviewTargetPanel();
        highlightReviewTargetDOMs();
        updateSidebarReviewTargetHighlights();
        if (window.location.hash.includes("lanovel_review")) {
          showSidebar();
          logToSidebar(
            `\u{1F514} [\uC54C\uB9BC \uC13C\uD130 \uC5F0\uACC4] \uC7AC\uBC88\uC5ED \uAC80\uC218 \uB300\uC0C1 ${data.targets.length}\uAC74\uC774 \uAC10\uC9C0\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`
          );
          const firstPid = data.targets[0].pid;
          if (firstPid) {
            setTimeout(() => focusAndScrollToPid(firstPid), 600);
          }
        }
      }
    } catch (e) {
      console.warn("[checkAndLoadReviewTargets] Failed to load review targets:", e);
    }
  }
  var init_review_panel = __esm({
    "src/ui/review_panel.ts"() {
      "use strict";
      init_api_client();
      init_state();
      init_sidebar();
    }
  });

  // src/ui/hud.ts
  function escapeHtml2(text) {
    const map = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;"
    };
    return text.replace(/[&<>"']/g, (m) => map[m]);
  }
  function getOrCreateHud() {
    let hud = document.getElementById("lanovel-hud");
    if (!hud) {
      hud = document.createElement("div");
      hud.id = "lanovel-hud";
      document.body.appendChild(hud);
    }
    return hud;
  }
  function clearLanovelHudTimers() {
    if (hudTimer) {
      clearTimeout(hudTimer);
      hudTimer = null;
    }
    if (countdownInterval) {
      clearInterval(countdownInterval);
      countdownInterval = null;
    }
  }
  function hideLanovelHud(immediate = false) {
    clearLanovelHudTimers();
    const hud = document.getElementById("lanovel-hud");
    if (!hud) return;
    if (immediate) {
      hud.classList.remove("visible", "detailed");
      hud.innerHTML = "";
    } else {
      hud.classList.remove("visible");
      hudTimer = setTimeout(() => {
        hud.classList.remove("detailed");
        hud.innerHTML = "";
        hudTimer = null;
      }, 260);
    }
  }
  function showLanovelHud(message, icon = "\u{1F4D6}", durationMs = 2200) {
    clearLanovelHudTimers();
    const hud = getOrCreateHud();
    hud.classList.remove("detailed");
    hud.innerHTML = `<span class="hud-icon">${icon}</span><span class="hud-message">${escapeHtml2(message)}</span>`;
    hud.classList.add("visible");
    if (durationMs > 0) {
      hudTimer = setTimeout(() => {
        hideLanovelHud(false);
      }, durationMs);
    }
  }
  function showLanovelProgressHud(options) {
    clearLanovelHudTimers();
    const hud = getOrCreateHud();
    const icon = options.icon || "\u{1F4D6}";
    const title = options.title || "\uBC88\uC5ED \uC9C4\uD589 \uC911";
    const total = Math.max(1, options.total);
    const current = Math.max(0, Math.min(options.current, total));
    const pct = Math.min(100, Math.round(current / total * 100));
    let chunkInfo = "";
    if (options.chunkIndex !== void 0 && options.chunkTotal !== void 0 && options.chunkTotal > 0) {
      chunkInfo = `<span class="hud-chunk-info">${options.chunkIndex}/${options.chunkTotal} \uBB36\uC74C</span>`;
    }
    const subtext = options.subtext ? escapeHtml2(options.subtext) : `${current}/${total}\uBB38\uC7A5 (${pct}%)`;
    hud.classList.add("detailed");
    hud.innerHTML = `
    <div class="hud-detailed-wrapper">
      <div class="hud-header-row">
        <div class="hud-header-left">
          <span class="hud-icon">${icon}</span>
          <span class="hud-title">${escapeHtml2(title)}</span>
        </div>
        <span class="hud-badge hud-badge-progress">${pct}%</span>
      </div>
      <div class="hud-progress-track">
        <div class="hud-progress-fill" style="width: ${pct}%;"></div>
      </div>
      <div class="hud-footer-row">
        <span class="hud-subtext">${subtext}</span>
        ${chunkInfo}
      </div>
    </div>
  `;
    hud.classList.add("visible");
    if (options.durationMs && options.durationMs > 0) {
      hudTimer = setTimeout(() => {
        hideLanovelHud(false);
      }, options.durationMs);
    }
  }
  function startLanovelCountdownHud(options) {
    clearLanovelHudTimers();
    const hud = getOrCreateHud();
    const icon = options.icon || "\u23F3";
    const title = options.title || "\uB2E4\uC74C \uC791\uC5C5 \uB300\uAE30 \uC911";
    const totalSeconds = Math.max(1, options.totalSeconds);
    let remaining = totalSeconds;
    const renderCountdown = (sec) => {
      const pct = Math.max(0, Math.min(100, Math.round(sec / totalSeconds * 100)));
      const subtext = options.subtext ? escapeHtml2(options.subtext) : `\uB0A8\uC740 \uC2DC\uAC04: ${sec}\uCD08`;
      hud.classList.add("detailed");
      hud.innerHTML = `
      <div class="hud-detailed-wrapper">
        <div class="hud-header-row">
          <div class="hud-header-left">
            <span class="hud-icon">${icon}</span>
            <span class="hud-title">${escapeHtml2(title)}</span>
          </div>
          <span class="hud-badge hud-badge-timer">${sec}\uCD08</span>
        </div>
        <div class="hud-progress-track">
          <div class="hud-progress-fill hud-fill-timer" style="width: ${pct}%;"></div>
        </div>
        <div class="hud-footer-row">
          <span class="hud-subtext">${subtext}</span>
          <span class="hud-chunk-info">\uB300\uAE30 \uC911</span>
        </div>
      </div>
    `;
      hud.classList.add("visible");
    };
    renderCountdown(remaining);
    countdownInterval = setInterval(() => {
      remaining--;
      if (remaining > 0) {
        const badge = hud.querySelector(".hud-badge-timer");
        if (badge) badge.textContent = `${remaining}\uCD08`;
        const fill = hud.querySelector(".hud-fill-timer");
        if (fill) {
          const pct = Math.max(0, Math.min(100, Math.round(remaining / totalSeconds * 100)));
          fill.style.width = `${pct}%`;
        }
      } else {
        clearLanovelHudTimers();
        const badge = hud.querySelector(".hud-badge-timer");
        if (badge) badge.textContent = "0\uCD08";
        const fill = hud.querySelector(".hud-fill-timer");
        if (fill) fill.style.width = "0%";
        if (options.onFinish) {
          options.onFinish();
        }
      }
    }, 1e3);
    return () => {
      clearLanovelHudTimers();
      hideLanovelHud(false);
    };
  }
  var hudTimer, countdownInterval;
  var init_hud = __esm({
    "src/ui/hud.ts"() {
      "use strict";
      hudTimer = null;
      countdownInterval = null;
    }
  });

  // src/core/ruby_renderer.ts
  function escapeHtml(text) {
    if (!text) return "";
    const map = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;"
    };
    return text.replace(/[&<>"']/g, (m) => map[m]);
  }
  function splitGroupedBoutenBase(base, dotCount) {
    const chars = Array.from(base);
    if (chars.length <= dotCount || /[가-힣]/.test(base) && chars.length <= dotCount + 1) {
      return { prefix: "", emph: base };
    }
    return {
      prefix: chars.slice(0, chars.length - dotCount).join(""),
      emph: chars.slice(chars.length - dotCount).join("")
    };
  }
  function isLikelyNonRubyAnglePrefix(base) {
    if (!base) return true;
    const clean = base.trim();
    if (!clean) return true;
    if (/^(?:【[^【】]+】|\[[^\[\]]+\]|『[^『』]+』)$/.test(clean)) {
      return clean.length > 32;
    }
    if (clean.length > 16) return true;
    return /(?:에서의|에게서|으로부터|로부터|한테서|까지도|까지는|부터는|이라고|이라는|라며|라고)$/.test(clean);
  }
  function renderNovelRubyHtml(text) {
    if (text === null || text === void 0) return "";
    const str = String(text);
    if (!str) return "";
    if (!/[・·•丶﹅《（(<]/.test(str)) {
      return escapeHtml(str);
    }
    const combinedRegex = /((?:[^\s(（]\s*[（(][・·•丶﹅][）)]\s*)+)|(?:((?:【[^|｜《》【】\r\n]{1,20}】|\[[^|｜《》\[\]\r\n]{1,20}\]|『[^|｜《》『』\r\n]{1,20}』|[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ・·]{1,20}))([（(][・·•丶﹅]{2,20}[）)]))|(?:[|｜]((?:【[^|｜《》【】\r\n]{1,40}?】?|\[[^|｜《》\[\]\r\n]{1,40}?\]?|『[^|｜《》『』\r\n]{1,40}?』?|「[^|｜《》「」\r\n]{1,40}?」?|[〈＜<][^|｜《》〈〉＜＞<>\r\n]{1,40}?[〉＞>]?|[（(][^|｜《》（）()\r\n]{1,40}?[）)]?|[^|｜《》\[\]【】「」『』()\r\n]{1,40}?))[ \t]*《([^《》\r\n]+)》)|(?:((?:【[^|｜《》【】\r\n]{1,30}】|\[[^|｜《》\[\]\r\n]{1,30}\]|『[^|｜《》『』\r\n]{1,30}』|(?:[가-힣]{1,10}의[ \t]+)?[가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+(?:[・·][가-힣a-zA-Z0-9_\uFF10-\uFF19\uFF21-\uFF3A\uFF41-\uFF5A\u3040-\u309F\u30A0-\u30FF\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]+)*))《([^《》\r\n]+)》)|(?:((?:【[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}】|『[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ\u3040-\u309F\u30A0-\u30FFー・]{1,20}』|[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10}(?:[の・][\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]{1,10})*))([（(])([\u3040-\u309F\u30A0-\u30FFー・]{1,24})([）)]))|(?:<ruby[^>]*>\s*(?:<rb[^>]*>)?([^<]+?)(?:<\/rb>)?\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<rt[^>]*>([^<]+?)<\/rt>\s*(?:<rp[^>]*>[^<]*<\/rp>\s*)?<\/ruby>)/gi;
    const boutenCharRegex = /([^\s(（])\s*([（(][・·•丶﹅][）)])(\s*)/g;
    let result = "";
    let lastIndex = 0;
    let match;
    while ((match = combinedRegex.exec(str)) !== null) {
      if (match.index > lastIndex) {
        result += escapeHtml(str.substring(lastIndex, match.index));
      }
      if (match[1]) {
        const boutenBlock = match[1];
        let bMatch;
        boutenCharRegex.lastIndex = 0;
        while ((bMatch = boutenCharRegex.exec(boutenBlock)) !== null) {
          const char = bMatch[1];
          const parenDot = bMatch[2];
          const trailingSpace = bMatch[3] || "";
          result += `<span class="novel-bouten">${escapeHtml(char)}<rp>${escapeHtml(parenDot)}</rp></span>${escapeHtml(trailingSpace)}`;
        }
      } else if (match[2] && match[3]) {
        const dotCount = Array.from(match[3]).length - 2;
        const { prefix, emph } = splitGroupedBoutenBase(match[2], dotCount);
        result += `${escapeHtml(prefix)}<span class="novel-bouten">${escapeHtml(emph)}<rp>${escapeHtml(match[3])}</rp></span>`;
      } else if (match[4] && match[5]) {
        const base = match[4].trim();
        const rt = match[5].trim();
        if (BOUTEN_PURE_RE.test(match[5])) {
          result += `<span class="novel-bouten"><rp>\uFF5C</rp>${escapeHtml(base)}<rp>\u300A${escapeHtml(rt)}\u300B</rp></span>`;
        } else {
          result += `<ruby class="novel-ruby"><rp>\uFF5C</rp>${escapeHtml(base)}<rp>\u300A</rp><rt>${escapeHtml(rt)}</rt><rp>\u300B</rp></ruby>`;
        }
      } else if (match[6] && match[7]) {
        if (BOUTEN_PURE_RE.test(match[7])) {
          result += `<span class="novel-bouten">${escapeHtml(match[6])}<rp>\u300A${escapeHtml(match[7])}\u300B</rp></span>`;
        } else if (isLikelyNonRubyAnglePrefix(match[6])) {
          result += escapeHtml(match[0]);
        } else {
          result += `<ruby class="novel-ruby">${escapeHtml(match[6])}<rp>\u300A</rp><rt>${escapeHtml(match[7])}</rt><rp>\u300B</rp></ruby>`;
        }
      } else if (match[8] && match[10]) {
        if (!/[\u4E00-\u9FFF\u3400-\u4DBF々ヶヵ]/.test(match[8]) || !/[\u3040-\u309F\u30A0-\u30FF]/.test(match[10])) {
          result += escapeHtml(match[0]);
        } else {
          result += `<ruby class="novel-ruby">${escapeHtml(match[8])}<rp>${escapeHtml(match[9])}</rp><rt>${escapeHtml(match[10])}</rt><rp>${escapeHtml(match[11])}</rp></ruby>`;
        }
      } else if (match[12] && match[13]) {
        const base = match[12].trim();
        const rt = match[13].trim();
        if (BOUTEN_PURE_RE.test(match[13])) {
          result += `<span class="novel-bouten"><rp>\uFF5C</rp>${escapeHtml(base)}<rp>\u300A${escapeHtml(rt)}\u300B</rp></span>`;
        } else {
          result += `<ruby class="novel-ruby"><rp>\uFF5C</rp>${escapeHtml(base)}<rp>\u300A</rp><rt>${escapeHtml(rt)}</rt><rp>\u300B</rp></ruby>`;
        }
      }
      lastIndex = combinedRegex.lastIndex;
    }
    if (lastIndex < str.length) {
      result += escapeHtml(str.substring(lastIndex));
    }
    return result;
  }
  var BOUTEN_PURE_RE;
  var init_ruby_renderer = __esm({
    "src/core/ruby_renderer.ts"() {
      "use strict";
      BOUTEN_PURE_RE = /^\s*[・·•丶﹅][・·•丶﹅\s]*$/;
    }
  });

  // src/core/dom_applier.ts
  function getCleanUrl() {
    return window.location.href.split("#")[0].trim();
  }
  function getTargetParagraphs() {
    const allParagraphs = document.querySelectorAll("p[id]");
    return Array.from(allParagraphs).filter((p) => !p.classList.contains("blank") && PID_REGEX.test(p.id));
  }
  function applyTranslationsToPage(translations, logNotification = true) {
    if (!translations || translations.length === 0) return;
    const translationMap = new Map(translations.map((t) => [t.pid || t.id, t.translated]));
    const paragraphs = getTargetParagraphs();
    let replacementCount = 0;
    paragraphs.forEach((p) => {
      if (translationMap.has(p.id)) {
        const translatedText = translationMap.get(p.id);
        if (translatedText && !translatedText.includes("\uBC88\uC5ED \uC2E4\uD328") && !translatedText.includes("API \uC624\uB958")) {
          if (!p.dataset.lanovelOriginalHtml) {
            p.dataset.lanovelOriginalHtml = p.innerHTML;
            p.dataset.lanovelOriginalStyle = p.getAttribute("style") || "";
          }
          p.innerHTML = renderNovelRubyHtml(translatedText);
          p.classList.add("lanovel-applied-text");
          const appliedStyle = { color: "#E2E8F0", fontFamily: "TwoCon" };
          Object.assign(p.style, appliedStyle);
          replacementCount++;
        }
      }
    });
    if (logNotification && replacementCount > 0) {
      logToSidebar(`\uD398\uC774\uC9C0\uC5D0 \uBC88\uC5ED ${replacementCount}\uAC1C\uB97C \uC801\uC6A9\uD588\uC2B5\uB2C8\uB2E4.`);
    }
    updateApplyButtonUI(true, paragraphs.length);
    setupParagraphInteraction();
  }
  function restoreOriginalPage() {
    const paragraphs = getTargetParagraphs();
    let restoredCount = 0;
    paragraphs.forEach((p) => {
      if (p.dataset.lanovelOriginalHtml) {
        p.innerHTML = p.dataset.lanovelOriginalHtml;
        if (p.dataset.lanovelOriginalStyle) {
          p.setAttribute("style", p.dataset.lanovelOriginalStyle);
        } else {
          p.removeAttribute("style");
        }
        p.classList.remove("lanovel-applied-text");
        restoredCount++;
      }
    });
    logToSidebar(`\uBCF8\uBB38\uC744 \uC6D0\uBB38\uC73C\uB85C \uBCF5\uC6D0\uD588\uC2B5\uB2C8\uB2E4 (${restoredCount}\uAC1C \uBB38\uB2E8).`);
    updateApplyButtonUI(false, paragraphs.length);
    setupParagraphInteraction();
  }
  async function setPageApplyStatus(applied, syncStorageAndServer = true) {
    state.isPageApplied = applied;
    if (state.isPageApplied) {
      const allTranslations = Array.from(state.translationCache.values());
      applyTranslationsToPage(allTranslations, true);
    } else {
      restoreOriginalPage();
    }
    const paragraphs = getTargetParagraphs();
    updateApplyButtonUI(state.isPageApplied, paragraphs.length);
    if (syncStorageAndServer) {
      const cleanUrl = getCleanUrl();
      const currentUrl = window.location.href;
      try {
        await serverFetch("http://127.0.0.1:8001/api/urls/apply", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: cleanUrl, apply: state.isPageApplied })
        });
      } catch (e) {
        console.warn("[setPageApplyStatus] Failed to sync apply status to server:", e);
      }
      try {
        const statusObj = { applied: state.isPageApplied, timestamp: Date.now() };
        await chrome.storage.local.set({
          ["status-" + cleanUrl]: statusObj,
          ["status-" + currentUrl]: statusObj
        });
      } catch (e) {
        console.warn("[setPageApplyStatus] Failed to sync apply status to chrome storage:", e);
      }
    }
  }
  function ensureParagraphActionPill() {
    if (pillElement && document.body.contains(pillElement)) {
      return pillElement;
    }
    pillElement = document.createElement("div");
    pillElement.id = "lanovel-p-action-pill";
    pillElement.className = "lanovel-p-action-pill";
    pillElement.innerHTML = `
    <div class="pill-btn-group">
      <button id="lanovel-pill-exclude-before-btn" class="pill-exclude-btn pill-btn-before" title="\uCCAB \uBB38\uB2E8\uBD80\uD130 \uC774 \uBB38\uB2E8\uAE4C\uC9C0 (\uC704\uCABD \uBA38\uB9AC\uB9D0/\uACF5\uC9C0) \uBC88\uC5ED \uC81C\uC678">
        <span class="pill-btn-icon">\u2B06\uFE0F</span>
        <span class="pill-btn-text">\uC704\uB85C \uC81C\uC678</span>
      </button>
      <button id="lanovel-pill-exclude-after-btn" class="pill-exclude-btn pill-btn-after" title="\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 (\uC544\uB798\uCABD \uD6C4\uAE30/\uC0AC\uC124) \uBC88\uC5ED \uC81C\uC678">
        <span class="pill-btn-icon">\u2B07\uFE0F</span>
        <span class="pill-btn-text">\uC544\uB798\uB85C \uC81C\uC678</span>
      </button>
      <button id="lanovel-pill-restore-btn" class="pill-exclude-btn pill-btn-restore is-excluded" style="display: none;" title="\uC774 \uBB38\uB2E8 \uBC88\uC5ED \uC81C\uC678 \uD574\uC81C (\uBCF5\uC6D0)">
        <span class="pill-btn-icon">\u21A9\uFE0F</span>
        <span class="pill-btn-text">\uC81C\uC678 \uD574\uC81C</span>
      </button>
    </div>
  `;
    document.body.appendChild(pillElement);
    const beforeBtn = pillElement.querySelector("#lanovel-pill-exclude-before-btn");
    const afterBtn = pillElement.querySelector("#lanovel-pill-exclude-after-btn");
    const restoreBtn = pillElement.querySelector("#lanovel-pill-restore-btn");
    if (beforeBtn) {
      beforeBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (!currentHoverPid) return;
        const targetPid = currentHoverPid;
        const { excludeParagraphAndBefore: excludeParagraphAndBefore2 } = await Promise.resolve().then(() => (init_row_actions(), row_actions_exports));
        await excludeParagraphAndBefore2(targetPid);
        updatePillState(targetPid, true);
      });
    }
    if (afterBtn) {
      afterBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (!currentHoverPid) return;
        const targetPid = currentHoverPid;
        const { excludeParagraphAndAfter: excludeParagraphAndAfter2 } = await Promise.resolve().then(() => (init_row_actions(), row_actions_exports));
        await excludeParagraphAndAfter2(targetPid);
        updatePillState(targetPid, true);
      });
    }
    if (restoreBtn) {
      restoreBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        e.preventDefault();
        if (!currentHoverPid) return;
        const targetPid = currentHoverPid;
        const { restoreExcludedParagraphAndAfter: restoreExcludedParagraphAndAfter2 } = await Promise.resolve().then(() => (init_row_actions(), row_actions_exports));
        await restoreExcludedParagraphAndAfter2(targetPid);
        updatePillState(targetPid, false);
      });
    }
    pillElement.addEventListener("mouseenter", () => {
      if (pillHideTimer) {
        clearTimeout(pillHideTimer);
        pillHideTimer = null;
      }
    });
    pillElement.addEventListener("mouseleave", () => {
      pillHideTimer = setTimeout(() => {
        if (pillElement) pillElement.style.display = "none";
        currentHoverPid = null;
      }, 250);
    });
    return pillElement;
  }
  function updatePillState(pid, isExcluded) {
    if (!pillElement) return;
    const beforeBtn = pillElement.querySelector("#lanovel-pill-exclude-before-btn");
    const afterBtn = pillElement.querySelector("#lanovel-pill-exclude-after-btn");
    const restoreBtn = pillElement.querySelector("#lanovel-pill-restore-btn");
    if (isExcluded) {
      if (beforeBtn) beforeBtn.style.display = "none";
      if (afterBtn) afterBtn.style.display = "none";
      if (restoreBtn) restoreBtn.style.display = "inline-flex";
    } else {
      if (beforeBtn) beforeBtn.style.display = "inline-flex";
      if (afterBtn) afterBtn.style.display = "inline-flex";
      if (restoreBtn) restoreBtn.style.display = "none";
    }
  }
  function positionPillForParagraph(p) {
    const pill = ensureParagraphActionPill();
    currentHoverPid = p.id;
    const isExcluded = state.manualExcludedPids.has(p.id) || Boolean(p.textContent && state.exclusionSet.has(p.textContent.trim()));
    updatePillState(p.id, isExcluded);
    const rect = p.getBoundingClientRect();
    const scrollTop = window.scrollY || document.documentElement.scrollTop;
    const scrollLeft = window.scrollX || document.documentElement.scrollLeft;
    const pillTop = scrollTop + rect.top - 16;
    const pillLeft = scrollLeft + Math.max(rect.left + 5, rect.right - 170);
    pill.style.top = `${Math.max(10, pillTop)}px`;
    pill.style.left = `${pillLeft}px`;
    pill.style.display = "block";
    if (pillHideTimer) {
      clearTimeout(pillHideTimer);
      pillHideTimer = null;
    }
  }
  function setupParagraphInteraction() {
    const paragraphs = getTargetParagraphs();
    paragraphs.forEach((p) => {
      if (p.dataset.lanovelLinked) return;
      p.dataset.lanovelLinked = "true";
      p.addEventListener("mouseenter", () => {
        positionPillForParagraph(p);
      });
      p.addEventListener("mouseleave", () => {
        pillHideTimer = setTimeout(() => {
          if (pillElement && !pillElement.matches(":hover")) {
            pillElement.style.display = "none";
            currentHoverPid = null;
          }
        }, 250);
      });
      p.addEventListener("click", async (e) => {
        if (e.altKey) {
          e.preventDefault();
          e.stopPropagation();
          const { excludeParagraphAndAfter: excludeParagraphAndAfter2, restoreExcludedParagraphAndAfter: restoreExcludedParagraphAndAfter2 } = await Promise.resolve().then(() => (init_row_actions(), row_actions_exports));
          if (state.manualExcludedPids.has(p.id)) {
            await restoreExcludedParagraphAndAfter2(p.id);
          } else {
            await excludeParagraphAndAfter2(p.id);
          }
          return;
        }
        const selection = window.getSelection();
        if (selection && selection.toString().trim().length > 0) return;
        p.classList.remove("lanovel-highlight-pulse");
        void p.offsetWidth;
        p.classList.add("lanovel-highlight-pulse");
        setTimeout(() => {
          p.classList.remove("lanovel-highlight-pulse");
        }, 1600);
        const row = document.querySelector(`tr[data-pid="${p.id}"]`);
        if (row) {
          showSidebar();
          row.scrollIntoView({ behavior: "smooth", block: "center" });
          row.classList.remove("lanovel-row-highlight");
          void row.offsetWidth;
          row.classList.add("lanovel-row-highlight");
          setTimeout(() => {
            row.classList.remove("lanovel-row-highlight");
          }, 1600);
        }
      });
    });
  }
  function jumpToParagraph(rawPid) {
    if (!rawPid) return false;
    const cleanPid = rawPid.replace(/^#/, "").trim();
    if (!cleanPid) return false;
    let targetP = document.getElementById(cleanPid);
    if (!targetP && cleanPid.startsWith("p")) {
      targetP = document.getElementById(cleanPid.slice(1));
    }
    if (!targetP && !cleanPid.startsWith("p") && !cleanPid.startsWith("L")) {
      targetP = document.getElementById("p" + cleanPid) || document.getElementById("L" + cleanPid);
    }
    if (!targetP) {
      targetP = document.querySelector(`[data-pid="${cleanPid}"]`) || document.querySelector(`p#${cleanPid}`);
    }
    if (!targetP) return false;
    targetP.scrollIntoView({ behavior: "smooth", block: "center" });
    targetP.classList.remove("lanovel-highlight-pulse");
    void targetP.offsetWidth;
    targetP.classList.add("lanovel-highlight-pulse");
    setTimeout(() => {
      targetP?.classList.remove("lanovel-highlight-pulse");
    }, 1600);
    const availWidth = window.screen && (window.screen.availWidth || window.screen.width) || 1920;
    const screenRatio = window.innerWidth / availWidth;
    if (screenRatio >= 0.65) {
      const row = document.querySelector(`tr[data-pid="${cleanPid}"]`) || document.querySelector(`tr[data-pid="${targetP.id}"]`);
      if (row) {
        showSidebar();
        row.scrollIntoView({ behavior: "smooth", block: "center" });
        row.classList.remove("lanovel-row-highlight");
        void row.offsetWidth;
        row.classList.add("lanovel-row-highlight");
        setTimeout(() => {
          row?.classList.remove("lanovel-row-highlight");
        }, 1600);
      }
    }
    return true;
  }
  var pillElement, currentHoverPid, pillHideTimer;
  var init_dom_applier = __esm({
    "src/core/dom_applier.ts"() {
      "use strict";
      init_api_client();
      init_state();
      init_filters();
      init_ruby_renderer();
      init_sidebar();
      pillElement = null;
      currentHoverPid = null;
      pillHideTimer = null;
    }
  });

  // src/core/row_actions.ts
  var row_actions_exports = {};
  __export(row_actions_exports, {
    excludeParagraphAndAfter: () => excludeParagraphAndAfter,
    excludeParagraphAndBefore: () => excludeParagraphAndBefore,
    restoreExcludedParagraphAndAfter: () => restoreExcludedParagraphAndAfter,
    retranslateSingleRow: () => retranslateSingleRow,
    saveSingleTranslation: () => saveSingleTranslation
  });
  async function saveSingleTranslation(pid, originalText, newTranslatedText) {
    const url = getCleanUrl();
    const scraper = getScraper();
    const title = scraper.extractEpisodeTitle() || document.title;
    const record = {
      url,
      pid,
      original: originalText,
      translated: newTranslatedText,
      timestamp: Math.floor(Date.now() / 1e3),
      folderName: null,
      title
    };
    if (!newTranslatedText || !newTranslatedText.trim()) {
      state.userDeletedTranslationPids.add(String(pid));
      state.translationCache.delete(pid);
      if (state.isPageApplied) {
        const pTag = document.getElementById(pid);
        if (pTag && pTag.dataset.lanovelOriginalHtml) {
          pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
          pTag.classList.remove("lanovel-applied-text");
          pTag.removeAttribute("style");
          if (pTag.dataset.lanovelOriginalStyle) {
            pTag.setAttribute("style", pTag.dataset.lanovelOriginalStyle);
          }
        }
      }
    } else {
      state.userDeletedTranslationPids.delete(String(pid));
      state.translationCache.set(pid, {
        pid,
        original: originalText,
        translated: newTranslatedText
      });
      if (state.isPageApplied) {
        const pTag = document.getElementById(pid);
        if (pTag) {
          if (!pTag.dataset.lanovelOriginalHtml) {
            pTag.dataset.lanovelOriginalHtml = pTag.innerHTML;
            pTag.dataset.lanovelOriginalStyle = pTag.getAttribute("style") || "";
          }
          pTag.innerHTML = newTranslatedText;
          pTag.classList.add("lanovel-applied-text");
          Object.assign(pTag.style, { color: "#E2E8F0", fontFamily: "TwoCon" });
        }
      }
    }
    updateApplyButtonUI(state.isPageApplied);
    if (state.reviewTargetPids && state.reviewTargetPids.has(pid)) {
      if (newTranslatedText && newTranslatedText.trim()) {
        updateReviewCardTranslation(pid, `\uBC88\uC5ED: ${newTranslatedText}`, false);
      } else {
        updateReviewCardTranslation(pid, "\u23F3 \uBC88\uC5ED \uB300\uAE30 \uB610\uB294 \uC7AC\uBC88\uC5ED \uC9C4\uD589 \uC911...", true);
      }
    }
    try {
      const response = await serverFetch("http://127.0.0.1:8001/translations/upsert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify([record])
      });
      if (!response.ok) {
        throw new Error(`Server returned status ${response.status}`);
      }
      logToSidebar(`\uBC88\uC5ED(ID: ${pid})\uC744 \uC11C\uBC84\uC5D0 \uC800\uC7A5\uD588\uC2B5\uB2C8\uB2E4.`);
    } catch (error) {
      console.error(`Error saving single translation for ${pid} to server:`, error);
      logToSidebar(`\uC11C\uBC84\uC5D0 \uC800\uC7A5 \uC2E4\uD328 (ID: ${pid}): ${error.message}`, "log-error");
    }
  }
  async function retranslateSingleRow(pid, originalText) {
    if (!pid || !originalText) return;
    const row = document.querySelector(`tr[data-pid="${pid}"]`);
    const translatedCell = row ? row.querySelector(".translated-text") : null;
    const retranslateBtn = row ? row.querySelector(".retranslate-row-btn") : null;
    const saveBtn = row ? row.querySelector(".save-btn") : null;
    if (retranslateBtn) retranslateBtn.disabled = true;
    if (saveBtn) saveBtn.disabled = true;
    if (translatedCell) {
      translatedCell.textContent = "\u23F3 \uC7AC\uBC88\uC5ED \uC911...";
      translatedCell.style.color = "#64748b";
    }
    const cleanedText = originalText.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
    logToSidebar(`\uB2E8\uC77C \uBB38\uC7A5 \uC7AC\uBC88\uC5ED \uC694\uCCAD \uC911... (ID: ${pid})`);
    try {
      const response = await chrome.runtime.sendMessage({
        action: "batchTranslate",
        items: [{ id: pid, text: cleanedText }],
        isRetranslation: true
      });
      if (chrome.runtime.lastError) {
        throw new Error(chrome.runtime.lastError.message);
      }
      if (response && response.error) {
        throw new Error(response.error);
      }
      if (response && response.notification) {
        logToSidebar(response.notification, "log-error");
        if (translatedCell) {
          const cached = state.translationCache.get(pid);
          translatedCell.textContent = cached ? cached.translated : "\u26A0\uFE0F \uC7AC\uBC88\uC5ED \uC77C\uC2DC \uC911\uB2E8\uB428";
          translatedCell.style.color = "";
        }
        return;
      }
      if (response && response.translations && response.translations.length > 0) {
        const result = response.translations[0];
        const newTranslation = result.translated;
        const isVerbatim = Boolean(result.verbatim) || newTranslation && checkIsVerbatimOrParaphrased(originalText, newTranslation);
        if (isVerbatim) {
          logToSidebar(
            `\u26A0\uFE0F [\uC6D0\uBB38 \uBCF5\uC81C\xB7\uBCC0\uD615 \uAC10\uC9C0] \uB2E8\uC77C \uC7AC\uBC88\uC5ED \uBB38\uC7A5(ID: ${pid})\uC774 \uC6D0\uBB38\uACFC \uB3D9\uC77C/\uBCC0\uD615\uB418\uC5B4 \uC790\uB3D9 \uC0AD\uC81C \uBC0F \uD734\uC9C0\uD1B5\uC73C\uB85C \uC774\uC804\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`,
            "log-error"
          );
          state.translationCache.delete(pid);
          if (translatedCell) {
            translatedCell.textContent = "";
            translatedCell.style.color = "";
            translatedCell.setAttribute("contenteditable", "true");
          }
          if (saveBtn) saveBtn.disabled = false;
          if (state.isPageApplied) {
            const pTag = document.getElementById(pid);
            if (pTag && pTag.dataset.lanovelOriginalHtml) {
              pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
              pTag.classList.remove("lanovel-applied-text");
              pTag.removeAttribute("style");
              if (pTag.dataset.lanovelOriginalStyle) {
                pTag.setAttribute("style", pTag.dataset.lanovelOriginalStyle);
              }
            }
          }
          updateApplyButtonUI(state.isPageApplied);
          if (state.reviewTargetPids && state.reviewTargetPids.has(pid)) {
            updateReviewCardTranslation(pid, "\uBC88\uC5ED: (\uC6D0\uBB38 \uBCF5\uC81C\xB7\uBCC0\uD615 \uAC10\uC9C0\uB418\uC5B4 \uC790\uB3D9 \uC0AD\uC81C\uB428)", true);
          }
          await saveSingleTranslation(pid, originalText, "");
        } else if (newTranslation && !newTranslation.includes("\uBC88\uC5ED \uC2E4\uD328")) {
          if (translatedCell) {
            translatedCell.textContent = newTranslation;
            translatedCell.style.color = "";
            translatedCell.setAttribute("contenteditable", "true");
          }
          state.userDeletedTranslationPids.delete(String(pid));
          state.translationCache.set(pid, {
            pid,
            original: originalText,
            translated: newTranslation
          });
          if (state.isPageApplied) {
            const pTag = document.getElementById(pid);
            if (pTag) {
              if (!pTag.dataset.lanovelOriginalHtml) {
                pTag.dataset.lanovelOriginalHtml = pTag.innerHTML;
                pTag.dataset.lanovelOriginalStyle = pTag.getAttribute("style") || "";
              }
              pTag.innerHTML = newTranslation;
              pTag.classList.add("lanovel-applied-text");
              Object.assign(pTag.style, { color: "#E2E8F0", fontFamily: "TwoCon" });
            }
          }
          updateApplyButtonUI(state.isPageApplied);
          if (state.reviewTargetPids && state.reviewTargetPids.has(pid)) {
            updateReviewCardTranslation(pid, `\uBC88\uC5ED: ${newTranslation}`, false);
          }
          await saveSingleTranslation(pid, originalText, newTranslation);
          logToSidebar(`\uB2E8\uC77C \uBB38\uC7A5 \uC7AC\uBC88\uC5ED \uC644\uB8CC (ID: ${pid})`);
        } else {
          throw new Error(newTranslation || "\uBC88\uC5ED \uC2E4\uD328");
        }
      } else {
        throw new Error("\uBC88\uC5ED \uACB0\uACFC\uB97C \uBC1B\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4.");
      }
    } catch (err) {
      console.error(`[retranslateSingleRow] Error for ${pid}:`, err);
      logToSidebar(`\uB2E8\uC77C \uC7AC\uBC88\uC5ED \uC2E4\uD328 (ID: ${pid}): ${err.message}`, "log-error");
      if (translatedCell) {
        const cached = state.translationCache.get(pid);
        translatedCell.textContent = cached ? cached.translated : `\u274C \uC7AC\uBC88\uC5ED \uC2E4\uD328: ${err.message}`;
        translatedCell.style.color = cached ? "" : "#ef4444";
      }
    } finally {
      if (retranslateBtn) retranslateBtn.disabled = false;
    }
  }
  async function applyExclusionToParagraphs(targets, pivotPid, directionLabel, icon) {
    if (!targets || targets.length === 0) return;
    const url = getCleanUrl();
    const allParagraphs = getTargetParagraphs();
    const targetPids = [];
    const targetOriginals = [];
    const existingTranslationIds = [];
    targets.forEach((p) => {
      const pid = p.id;
      targetPids.push(pid);
      state.manualExcludedPids.add(pid);
      state.userDeletedTranslationPids.add(pid);
      const rawText = extractParagraphTextWithRuby(p);
      const cached = state.translationCache.get(pid);
      const originalText = cached && cached.original || rawText;
      if (originalText) {
        const cleanedText = originalText.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
        state.exclusionSet.add(cleanedText);
        state.exclusionSet.add(originalText);
        targetOriginals.push(originalText);
      }
      if (cached && cached.id) {
        existingTranslationIds.push(cached.id);
      }
      state.translationCache.delete(pid);
      if (p.dataset.lanovelOriginalHtml) {
        p.innerHTML = p.dataset.lanovelOriginalHtml;
        p.classList.remove("lanovel-applied-text");
        if (p.dataset.lanovelOriginalStyle) {
          p.setAttribute("style", p.dataset.lanovelOriginalStyle);
        } else {
          p.removeAttribute("style");
        }
      }
      p.classList.add("lanovel-excluded-paragraph");
      const row = document.querySelector(`tr[data-pid="${pid}"]`);
      if (row) {
        row.classList.add("lanovel-excluded-row");
        row.dataset.userDeleted = "true";
        const cell = row.querySelector(".translated-text");
        if (cell) {
          cell.textContent = "\u{1F6AB} [\uBC88\uC5ED \uC81C\uC678\uB428]";
          cell.style.color = "#ef4444";
          cell.setAttribute("contenteditable", "false");
        }
        const saveBtn = row.querySelector(".save-btn");
        if (saveBtn) saveBtn.disabled = true;
        const retransBtn = row.querySelector(".retranslate-row-btn");
        if (retransBtn) retransBtn.disabled = true;
        const excludeAfterBtn = row.querySelector(".exclude-after-btn");
        if (excludeAfterBtn) {
          excludeAfterBtn.classList.add("is-excluded");
          excludeAfterBtn.textContent = "\u21A9\uFE0F";
          excludeAfterBtn.title = "\uC774 \uBB38\uB2E8 \uBC88\uC5ED \uC81C\uC678 \uD574\uC81C (\uBCF5\uC6D0)";
        }
        const excludeBeforeBtn = row.querySelector(".exclude-before-btn");
        if (excludeBeforeBtn) {
          excludeBeforeBtn.style.display = "none";
        }
      }
      if (state.reviewTargetPids && state.reviewTargetPids.has(pid)) {
        updateReviewCardTranslation(pid, "\u{1F6AB} [\uC0AC\uC6A9\uC790\uC5D0 \uC758\uD574 \uBC88\uC5ED \uC81C\uC678\uB428]", true);
      }
    });
    updateApplyButtonUI(state.isPageApplied, allParagraphs.length);
    showLanovelHud(
      `\uBB38\uB2E8(${pivotPid}) \uAE30\uC900 ${directionLabel} ${targets.length}\uAC1C \uBB38\uB2E8\uC744 \uC81C\uC678\uD588\uC2B5\uB2C8\uB2E4. (\uCC28\uB840 \uC2DC \uAC74\uB108\uB700)`,
      icon,
      3e3
    );
    logToSidebar(
      `${icon} [\uBB38\uB2E8 ${directionLabel} \uC81C\uC678] \uBB38\uB2E8(${pivotPid}) \uAE30\uC900 ${targets.length}\uAC1C \uBB38\uB2E8\uC744 \uBC88\uC5ED \uB300\uC0C1\uC5D0\uC11C \uC81C\uC678\uD588\uC2B5\uB2C8\uB2E4. (\uC9C4\uD589 \uC911 \uCC28\uB840 \uC2DC \uC790\uB3D9 \uAC74\uB108\uB700)`
    );
    try {
      await serverFetch("http://127.0.0.1:8001/translations/exclude", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          originals: targetOriginals,
          ids: existingTranslationIds
        })
      });
    } catch (e) {
      console.warn("[applyExclusionToParagraphs] Server sync failed:", e);
    }
  }
  async function excludeParagraphAndBefore(endPid) {
    if (!endPid) return;
    const allParagraphs = getTargetParagraphs();
    const endIndex = allParagraphs.findIndex((p) => p.id === endPid);
    if (endIndex === -1) {
      logToSidebar(`[\uC81C\uC678 \uC2E4\uD328] \uB300\uC0C1 \uBB38\uB2E8(${endPid})\uC744 \uBCF8\uBB38\uC5D0\uC11C \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4.`, "log-error");
      return;
    }
    const targets = allParagraphs.slice(0, endIndex + 1);
    await applyExclusionToParagraphs(targets, endPid, "\uC704\uCABD(\uBA38\uB9AC\uB9D0)", "\u2B06\uFE0F");
  }
  async function excludeParagraphAndAfter(startPid) {
    if (!startPid) return;
    const allParagraphs = getTargetParagraphs();
    const startIndex = allParagraphs.findIndex((p) => p.id === startPid);
    if (startIndex === -1) {
      logToSidebar(`[\uC81C\uC678 \uC2E4\uD328] \uB300\uC0C1 \uBB38\uB2E8(${startPid})\uC744 \uBCF8\uBB38\uC5D0\uC11C \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4.`, "log-error");
      return;
    }
    const targets = allParagraphs.slice(startIndex);
    await applyExclusionToParagraphs(targets, startPid, "\uC544\uB798\uCABD(\uD6C4\uAE30)", "\u2B07\uFE0F");
  }
  async function restoreExcludedParagraphAndAfter(startPid) {
    if (!startPid) return;
    const url = getCleanUrl();
    const allParagraphs = getTargetParagraphs();
    const targetIndex = allParagraphs.findIndex((p) => p.id === startPid);
    if (targetIndex === -1) return;
    let startIdx = targetIndex;
    while (startIdx > 0 && state.manualExcludedPids.has(allParagraphs[startIdx - 1].id)) {
      startIdx--;
    }
    let endIdx = targetIndex;
    while (endIdx < allParagraphs.length - 1 && state.manualExcludedPids.has(allParagraphs[endIdx + 1].id)) {
      endIdx++;
    }
    const targets = allParagraphs.slice(startIdx, endIdx + 1);
    if (targets.length === 0) return;
    const restoredOriginals = [];
    targets.forEach((p) => {
      const pid = p.id;
      state.manualExcludedPids.delete(pid);
      state.userDeletedTranslationPids.delete(pid);
      const rawText = extractParagraphTextWithRuby(p);
      if (rawText) {
        const cleanedText = rawText.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
        state.exclusionSet.delete(cleanedText);
        state.exclusionSet.delete(rawText);
        restoredOriginals.push(rawText);
      }
      p.classList.remove("lanovel-excluded-paragraph");
      const row = document.querySelector(`tr[data-pid="${pid}"]`);
      if (row) {
        row.classList.remove("lanovel-excluded-row");
        delete row.dataset.userDeleted;
        row.removeAttribute("data-user-deleted");
        const cell = row.querySelector(".translated-text");
        if (cell) {
          cell.textContent = "";
          cell.style.color = "";
          cell.setAttribute("contenteditable", "true");
        }
        const saveBtn = row.querySelector(".save-btn");
        if (saveBtn) saveBtn.disabled = true;
        const retransBtn = row.querySelector(".retranslate-row-btn");
        if (retransBtn) retransBtn.disabled = false;
        const excludeAfterBtn = row.querySelector(".exclude-after-btn");
        if (excludeAfterBtn) {
          excludeAfterBtn.classList.remove("is-excluded");
          excludeAfterBtn.textContent = "\u2B07\uFE0F";
          excludeAfterBtn.title = "\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 \uBC88\uC5ED \uC81C\uC678";
        }
        const excludeBeforeBtn = row.querySelector(".exclude-before-btn");
        if (excludeBeforeBtn) {
          excludeBeforeBtn.style.display = "inline-block";
        }
      }
    });
    updateApplyButtonUI(state.isPageApplied, allParagraphs.length);
    showLanovelHud(`\uBB38\uB2E8(${startPid}) \uC8FC\uBCC0 ${targets.length}\uAC1C \uBB38\uB2E8\uC758 \uC81C\uC678\uB97C \uD574\uC81C\uD588\uC2B5\uB2C8\uB2E4.`, "\u21A9\uFE0F", 2500);
    logToSidebar(`\u21A9\uFE0F [\uC81C\uC678 \uD574\uC81C] \uBB38\uB2E8(${startPid}) \uC8FC\uBCC0 ${targets.length}\uAC1C \uBB38\uB2E8\uC758 \uBC88\uC5ED \uC81C\uC678\uB97C \uD574\uC81C\uD588\uC2B5\uB2C8\uB2E4.`);
    try {
      await serverFetch("http://127.0.0.1:8001/translations/restore_excluded", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url,
          originals: restoredOriginals
        })
      });
    } catch (e) {
      console.warn("[restoreExcludedParagraphAndAfter] Server sync failed:", e);
    }
  }
  var init_row_actions = __esm({
    "src/core/row_actions.ts"() {
      "use strict";
      init_api_client();
      init_state();
      init_filters();
      init_page_translator();
      init_scrapers();
      init_sidebar();
      init_review_panel();
      init_hud();
      init_dom_applier();
    }
  });

  // src/ui/separator_panel.ts
  var separator_panel_exports = {};
  __export(separator_panel_exports, {
    addSeparatorTag: () => addSeparatorTag,
    bindSeparatorPanelEvents: () => bindSeparatorPanelEvents,
    checkAndExcludeSeparatorTranslations: () => checkAndExcludeSeparatorTranslations,
    openExcludedManager: () => openExcludedManager,
    removeSeparatorTag: () => removeSeparatorTag,
    renderSeparatorExcludePanel: () => renderSeparatorExcludePanel,
    renderSeparatorSettingsPanel: () => renderSeparatorSettingsPanel,
    restoreExcludedItems: () => restoreExcludedItems,
    toggleSeparatorPanel: () => toggleSeparatorPanel
  });
  function toggleSeparatorPanel() {
    const panel = document.getElementById("separator-settings-panel");
    if (!panel) return;
    if (panel.style.display === "none" || !panel.style.display) {
      panel.style.display = "block";
      renderSeparatorSettingsPanel();
    } else {
      panel.style.display = "none";
    }
  }
  function renderSeparatorSettingsPanel() {
    const panel = document.getElementById("separator-settings-panel");
    if (!panel) return;
    const novelNameDisplay = document.getElementById("panel-novel-name-display");
    if (novelNameDisplay) {
      novelNameDisplay.textContent = `'${state.currentNovelTitle || "\uAE30\uBCF8 \uC18C\uC124"}'`;
    }
    const useDefaultsCheck = document.getElementById("use-global-defaults-check");
    if (useDefaultsCheck) {
      useDefaultsCheck.checked = state.separatorConfig.useDefaults !== false;
    }
    const tagsContainer = document.getElementById("active-separators-container");
    if (tagsContainer) {
      tagsContainer.innerHTML = "";
      if (state.activeSeparators.length === 0) {
        tagsContainer.innerHTML = '<span style="color:#94a3b8; font-style:italic; font-size:11px;">\uC124\uC815\uB41C \uAD6C\uBD84\uC120\uC774 \uC5C6\uC2B5\uB2C8\uB2E4.</span>';
      } else {
        state.activeSeparators.forEach((sep) => {
          const isDefault = DEFAULT_GLOBAL_SEPARATORS.includes(sep);
          const tag = document.createElement("span");
          tag.className = "sep-tag" + (isDefault ? "" : " is-custom");
          tag.innerHTML = `<span>${escapeHtml(sep)}</span><span class="sep-tag-remove" title="\uC81C\uAC70">&times;</span>`;
          tag.querySelector(".sep-tag-remove")?.addEventListener("click", () => {
            removeSeparatorTag(sep);
          });
          tagsContainer.appendChild(tag);
        });
      }
    }
    const presetsContainer = document.getElementById("preset-buttons-container");
    if (presetsContainer) {
      presetsContainer.innerHTML = "";
      PRESET_SEPARATORS.forEach((preset) => {
        const isAdded = state.activeSeparators.includes(preset.sep);
        const btn = document.createElement("button");
        btn.className = "sep-preset-btn";
        btn.textContent = (isAdded ? "\u2713 " : "+ ") + preset.name;
        if (isAdded) {
          btn.style.opacity = "0.6";
          btn.style.borderColor = "#10b981";
          btn.style.color = "#059669";
        }
        btn.addEventListener("click", () => {
          if (!isAdded) {
            addSeparatorTag(preset.sep);
          } else {
            removeSeparatorTag(preset.sep);
          }
        });
        presetsContainer.appendChild(btn);
      });
    }
  }
  function addSeparatorTag(sep) {
    const trimmed = sep.trim();
    if (!trimmed) return;
    if (!state.activeSeparators.includes(trimmed)) {
      state.activeSeparators.push(trimmed);
      if (!state.separatorConfig.customSeparators.includes(trimmed)) {
        state.separatorConfig.customSeparators.push(trimmed);
      }
      renderSeparatorSettingsPanel();
    }
  }
  function removeSeparatorTag(sep) {
    state.activeSeparators = state.activeSeparators.filter((s) => s !== sep);
    state.separatorConfig.customSeparators = state.separatorConfig.customSeparators.filter((s) => s !== sep);
    renderSeparatorSettingsPanel();
  }
  function renderSeparatorExcludePanel(excludedItems) {
    const panel = document.getElementById("separator-exclude-panel");
    if (!panel) return;
    if (!excludedItems || excludedItems.length === 0) {
      panel.style.display = "none";
      return;
    }
    let cardsHtml = "";
    excludedItems.forEach((item, idx) => {
      const typeLabel = item.isPreface ? "\uC0C1\uB2E8 \uAD6C\uBD84\uC120 \uC774\uC804 \uC7A1\uAE00" : item.isSubsequent ? "\uAD6C\uBD84\uC120 \uC774\uD6C4 \uD6C4\uAE30 \uB2E8\uB77D" : "\uAD6C\uBD84\uC120 \uC9C1\uC811 \uC77C\uCE58";
      cardsHtml += `
      <div class="separator-exclude-card" data-pid="${escapeHtml(item.pid || "")}" data-idx="${idx}">
        <div class="sep-card-pid">
          <span>ID: ${escapeHtml(item.pid || "-")} (${typeLabel})</span>
          <span class="sep-card-match">\uB9E4\uCE6D: '${escapeHtml(item.matchedSep || "")}'</span>
        </div>
        <div class="sep-card-ori">\uC6D0\uBB38: ${escapeHtml(item.original || "")}</div>
        <div class="sep-card-tra">\uC81C\uC678\uB41C \uBC88\uC5ED: <del>${escapeHtml(item.translated || "(\uBC88\uC5ED\uBB38 \uC5C6\uC74C \u2014 \uC81C\uC678 \uADDC\uCE59 \uC801\uC6A9 \uC911)")}</del></div>
        <div class="sep-card-footer">
          <span class="sep-card-hint">\uD074\uB9AD \uC2DC \uBCF8\uBB38 \uC704\uCE58 \uD655\uC778</span>
          <button class="sep-card-restore-btn" data-idx="${idx}" title="\uC774 \uB2E8\uB77D\uC758 \uBC88\uC5ED \uC81C\uC678\uB97C \uCDE8\uC18C\uD558\uACE0 \uB2E4\uC2DC \uBCF5\uC6D0\uD569\uB2C8\uB2E4">\u21A9\uFE0F \uBCF5\uC6D0</button>
        </div>
      </div>
    `;
    });
    panel.innerHTML = `
    <div class="separator-exclude-header">
      <div class="separator-exclude-title">
        <span>\u2702\uFE0F \uAD6C\uBD84\uC120 \uAE30\uC900 \uBC88\uC5ED \uC790\uB3D9 \uC81C\uC678 (${excludedItems.length}\uAC74)</span>
      </div>
      <div class="separator-exclude-actions">
        <button id="sep-exclude-restore-all-btn" class="sep-exclude-restore-all-btn" title="\uC81C\uC678\uB41C ${excludedItems.length}\uAC74\uC744 \uBAA8\uB450 \uBC88\uC5ED \uC0C1\uD0DC\uB85C \uBCF5\uC6D0\uD569\uB2C8\uB2E4">\u21A9\uFE0F \uC804\uCCB4 \uBCF5\uC6D0</button>
        <button id="sep-exclude-panel-close-btn" class="sep-exclude-close-btn" title="\uD328\uB110 \uB2EB\uAE30">&times;</button>
      </div>
    </div>
    <div class="separator-exclude-desc">
      \uC124\uC815\uB41C \uAD6C\uBD84\uC120\uACFC \uC77C\uCE58\uD558\uAC70\uB098 \uAD6C\uBD84\uC120 \uC774\uD6C4(\uD6C4\uAE30)\uC5D0 \uC704\uCE58\uD558\uC5EC \uAE30\uC874 \uBC88\uC5ED\uC774 \uC81C\uC678(\uC6D0\uBB38 \uBCF5\uC6D0)\uB418\uC5C8\uC2B5\uB2C8\uB2E4. \uC798\uBABB \uC81C\uC678\uB41C \uACBD\uC6B0 [\uBCF5\uC6D0]\uC744 \uB20C\uB7EC \uB418\uB3CC\uB9B4 \uC218 \uC788\uC2B5\uB2C8\uB2E4.
    </div>
    <div class="separator-exclude-body">
      ${cardsHtml}
    </div>
  `;
    panel.style.display = "block";
    panel.querySelectorAll(".separator-exclude-card").forEach((card) => {
      card.addEventListener("click", (e) => {
        const target = e.target;
        if (target && target.closest(".sep-card-restore-btn")) return;
        const pid = card.getAttribute("data-pid");
        if (pid) focusAndScrollToPid(pid);
      });
    });
    panel.querySelectorAll(".sep-card-restore-btn").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const idx = parseInt(btn.getAttribute("data-idx") || "0", 10);
        const targetItem = excludedItems[idx];
        if (!targetItem) return;
        const btnEl = btn;
        btnEl.disabled = true;
        btnEl.textContent = "\uBCF5\uC6D0 \uC911...";
        await restoreExcludedItems([targetItem]);
      });
    });
    const restoreAllBtn = document.getElementById("sep-exclude-restore-all-btn");
    if (restoreAllBtn) {
      restoreAllBtn.addEventListener("click", async () => {
        restoreAllBtn.disabled = true;
        restoreAllBtn.textContent = "\uC804\uCCB4 \uBCF5\uC6D0 \uC911...";
        await restoreExcludedItems([...excludedItems]);
      });
    }
    const closeBtn = document.getElementById("sep-exclude-panel-close-btn");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        panel.style.display = "none";
      });
    }
  }
  async function checkAndExcludeSeparatorTranslations(translationsList) {
    if (!translationsList || !Array.isArray(translationsList) || translationsList.length === 0) return;
    if (!state.activeSeparators || state.activeSeparators.length === 0) return;
    const allParagraphs = getTargetParagraphs();
    const validParagraphs = [];
    allParagraphs.forEach((p) => {
      if (!p || p.id === "tagCount" || /^(la|lp)\d+$/i.test(p.id)) return;
      const text = extractParagraphTextWithRuby(p);
      if (text) {
        validParagraphs.push({ element: p, text, pid: p.id });
      }
    });
    const validPidSet = new Set(validParagraphs.map((v) => v.pid));
    const sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
    const excludedPidMap = sepAnalysis.excludedPidMap;
    const hasBoundaryCandidates = translationsList.some(
      (t) => Boolean(t && t.id && t.pid && t.translated && t.translated.trim()) && !state.exclusionSet.has(t.original) && excludedPidMap.has(t.pid)
    );
    if (hasBoundaryCandidates && state.enableRealtimeDecisions && (sepAnalysis.topSeparator || sepAnalysis.bottomSeparator)) {
      const cleanUrl = getCleanUrl();
      const sig = buildSeparatorCacheSignature(
        state.activeSeparators,
        sepAnalysis.topSeparator,
        sepAnalysis.bottomSeparator
      );
      let verification = sig ? await loadCachedSeparatorVerification(cleanUrl, sig) : null;
      if (!verification) {
        verification = await requestSeparatorVerification({
          url: cleanUrl,
          novelTitle: state.currentNovelTitle || "",
          episodeTitle: document.title || "",
          paragraphs: validParagraphs.map((v) => ({ pid: v.pid, text: v.text })),
          topSep: sepAnalysis.topSeparator && sepAnalysis.topSeparator.index > 0 ? sepAnalysis.topSeparator : null,
          bottomSep: sepAnalysis.bottomSeparator && sepAnalysis.bottomSeparator.index < validParagraphs.length - 1 ? sepAnalysis.bottomSeparator : null
        });
        if (verification && sig) {
          await saveCachedSeparatorVerification(cleanUrl, sig, verification);
        }
      }
      if (verification) {
        applySeparatorVerification(sepAnalysis, verification);
      }
    }
    const targetsToExclude = [];
    const targetIds = [];
    translationsList.forEach((t) => {
      if (!t || !t.id) return;
      if (state.exclusionSet.has(t.original)) return;
      let matchedInfo = null;
      if (t.pid && excludedPidMap.has(t.pid)) {
        matchedInfo = excludedPidMap.get(t.pid);
      } else if ((!t.pid || !validPidSet.has(t.pid)) && t.original) {
        const matchedSep = checkSeparatorMatch(t.original.trim(), state.activeSeparators);
        if (matchedSep) {
          matchedInfo = { matchedSep, isSubsequent: false, isPreface: false };
        }
      }
      if (matchedInfo && t.translated && t.translated.trim()) {
        targetsToExclude.push({
          id: t.id,
          pid: t.pid,
          original: t.original,
          translated: t.translated,
          matchedSep: matchedInfo.matchedSep,
          isSubsequent: matchedInfo.isSubsequent,
          isPreface: matchedInfo.isPreface
        });
        targetIds.push(t.id);
      }
    });
    if (targetsToExclude.length === 0) return;
    try {
      const response = await serverFetch("http://127.0.0.1:8001/translations/exclude", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ids: targetIds })
      });
      if (!response.ok) return;
      targetsToExclude.forEach((item) => {
        if (item.pid) {
          state.userDeletedTranslationPids.add(String(item.pid));
          state.translationCache.delete(item.pid);
        }
        if (item.original) {
          state.exclusionSet.add(item.original);
        }
        const idx = translationsList.findIndex((t) => t.id === item.id);
        if (idx !== -1) {
          translationsList.splice(idx, 1);
        }
        if (item.pid) {
          const row = document.querySelector(`tr[data-pid="${item.pid}"]`);
          if (row) row.remove();
          const pTag = document.getElementById(item.pid);
          if (pTag && pTag.dataset.lanovelOriginalHtml) {
            pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
            pTag.classList.remove("lanovel-applied-text");
            if (pTag.dataset.lanovelOriginalStyle) {
              pTag.setAttribute("style", pTag.dataset.lanovelOriginalStyle);
            } else {
              pTag.removeAttribute("style");
            }
          }
        }
      });
      updateApplyButtonUI(state.isPageApplied);
      state.separatorExcludedItems = targetsToExclude;
      renderSeparatorExcludePanel(targetsToExclude);
      showSidebar();
    } catch (e) {
      console.warn("[checkAndExcludeSeparatorTranslations] Server call failed:", e);
    }
  }
  async function restoreExcludedItems(itemsToRestore) {
    if (!itemsToRestore || itemsToRestore.length === 0) return;
    const cleanUrl = getCleanUrl();
    try {
      const response = await serverFetch("http://127.0.0.1:8001/translations/restore_excluded", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: cleanUrl,
          items: itemsToRestore.map((it) => ({
            id: it.id,
            pid: it.pid,
            original: it.original,
            translated: it.translated
          }))
        })
      });
      if (!response.ok) {
        throw new Error(`Server returned ${response.status}`);
      }
      const allParagraphs = getTargetParagraphs();
      itemsToRestore.forEach((item) => {
        if (item.original) {
          state.exclusionSet.delete(item.original);
        }
        if (item.pid) {
          state.userDeletedTranslationPids.delete(String(item.pid));
          if (item.translated && item.translated.trim()) {
            const restoredEntry = {
              id: item.id,
              pid: item.pid,
              original: item.original,
              translated: item.translated
            };
            state.translationCache.set(item.pid, restoredEntry);
            addEntryToSidebar(restoredEntry);
          }
        }
      });
      sortSidebar(allParagraphs.map((p) => p.id));
      if (state.isPageApplied) {
        const validRestored = itemsToRestore.filter(
          (it) => it.pid && it.translated && it.translated.trim()
        );
        if (validRestored.length > 0) {
          applyTranslationsToPage(validRestored, false);
        }
      }
      updateApplyButtonUI(state.isPageApplied);
      const restoredOriginals = new Set(itemsToRestore.map((it) => it.original));
      state.separatorExcludedItems = state.separatorExcludedItems.filter(
        (it) => !restoredOriginals.has(it.original)
      );
      renderSeparatorExcludePanel(state.separatorExcludedItems);
      logToSidebar(`\u2713 \uC81C\uC678\uB418\uC5C8\uB358 \uB2E8\uB77D ${itemsToRestore.length}\uAC74\uC744 \uB2E4\uC2DC \uBCF5\uC6D0\uD588\uC2B5\uB2C8\uB2E4.`);
    } catch (err) {
      console.error("[restoreExcludedItems] Failed to restore:", err);
      logToSidebar(`\uC81C\uC678 \uB2E8\uB77D \uBCF5\uC6D0 \uC2E4\uD328: ${err.message}`, "log-error");
      renderSeparatorExcludePanel(state.separatorExcludedItems);
    }
  }
  async function openExcludedManager() {
    const cleanUrl = getCleanUrl();
    try {
      const resp = await serverFetch(
        `http://127.0.0.1:8001/translations/excluded_details?url=${encodeURIComponent(cleanUrl)}`
      );
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      const items = data.excluded_items || [];
      if (items.length === 0) {
        alert("\uD604\uC7AC \uD398\uC774\uC9C0(\uD68C\uCC28)\uC5D0\uC11C \uBC88\uC5ED \uC81C\uC678\uB41C \uB2E8\uB77D\uC774 \uC5C6\uC2B5\uB2C8\uB2E4.");
        return;
      }
      state.separatorExcludedItems = items.map((it) => ({
        id: it.id,
        pid: it.pid,
        original: it.original,
        translated: it.translated,
        matchedSep: "\uC81C\uC678\uB428",
        isSubsequent: false
      }));
      renderSeparatorExcludePanel(state.separatorExcludedItems);
      const sepSettingsPanel = document.getElementById("separator-settings-panel");
      if (sepSettingsPanel) sepSettingsPanel.style.display = "none";
      showSidebar();
    } catch (e) {
      console.error("[openExcludedManager] Error:", e);
      logToSidebar(`\uC81C\uC678 \uB2E8\uB77D \uBAA9\uB85D \uC870\uD68C \uC2E4\uD328: ${e.message}`, "log-error");
    }
  }
  function bindSeparatorPanelEvents() {
    const sepBtn1 = document.getElementById("separator-settings-btn");
    const sepBtn2 = document.getElementById("toggle-sep-panel-btn");
    const closeSepBtn = document.getElementById("close-sep-panel-btn");
    if (sepBtn1) sepBtn1.addEventListener("click", toggleSeparatorPanel);
    if (sepBtn2) sepBtn2.addEventListener("click", toggleSeparatorPanel);
    if (closeSepBtn) {
      closeSepBtn.addEventListener("click", () => {
        const panel = document.getElementById("separator-settings-panel");
        if (panel) panel.style.display = "none";
      });
    }
    const useDefaultsCheck = document.getElementById("use-global-defaults-check");
    if (useDefaultsCheck) {
      useDefaultsCheck.addEventListener("change", (e) => {
        const checked = e.target.checked;
        state.separatorConfig.useDefaults = checked;
        if (checked) {
          DEFAULT_GLOBAL_SEPARATORS.forEach((d) => {
            if (!state.activeSeparators.includes(d)) state.activeSeparators.unshift(d);
          });
        } else {
          state.activeSeparators = state.activeSeparators.filter(
            (s) => !DEFAULT_GLOBAL_SEPARATORS.includes(s) || state.separatorConfig.customSeparators.includes(s)
          );
        }
        renderSeparatorSettingsPanel();
      });
    }
    const addSepBtn = document.getElementById("add-separator-btn");
    const newSepInput = document.getElementById("new-separator-input");
    if (addSepBtn && newSepInput) {
      const handleAdd = () => {
        const val = newSepInput.value.trim();
        if (val) {
          addSeparatorTag(val);
          newSepInput.value = "";
        }
      };
      addSepBtn.addEventListener("click", handleAdd);
      newSepInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") handleAdd();
      });
    }
    const saveSepBtn = document.getElementById("save-separators-btn");
    if (saveSepBtn) {
      saveSepBtn.addEventListener("click", async () => {
        const useDefaults = useDefaultsCheck ? useDefaultsCheck.checked : true;
        const customList = state.activeSeparators.filter((s) => !DEFAULT_GLOBAL_SEPARATORS.includes(s));
        const saved = await saveNovelSeparators(
          state.currentNovelTitle,
          useDefaults ? customList : state.activeSeparators,
          useDefaults
        );
        if (saved) {
          await clearCachedSeparatorVerification(getCleanUrl());
          state.separatorConfig = await loadNovelSeparators(state.currentNovelTitle);
          state.activeSeparators = state.separatorConfig.effectiveSeparators;
          renderSeparatorSettingsPanel();
          logToSidebar(
            `[\uAD6C\uBD84\uC120 \uC800\uC7A5 \uC644\uB8CC] '${state.currentNovelTitle}' \uC18C\uC124\uC758 \uAD6C\uBD84\uC120 \uC124\uC815(${state.activeSeparators.length}\uAC1C)\uC774 \uC800\uC7A5\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`
          );
          const panel = document.getElementById("separator-settings-panel");
          if (panel) panel.style.display = "none";
          const currentTranslations = await ensureTranslationsLoaded();
          if (currentTranslations && currentTranslations.length > 0) {
            await checkAndExcludeSeparatorTranslations(currentTranslations);
          }
        } else {
          logToSidebar("[\uC624\uB958] \uAD6C\uBD84\uC120 \uC124\uC815 \uC800\uC7A5\uC5D0 \uC2E4\uD328\uD588\uC2B5\uB2C8\uB2E4.", "log-error");
        }
      });
    }
    const resetSepBtn = document.getElementById("reset-separators-btn");
    if (resetSepBtn) {
      resetSepBtn.addEventListener("click", async () => {
        const ok = await resetNovelSeparators(state.currentNovelTitle);
        if (ok) {
          await clearCachedSeparatorVerification(getCleanUrl());
          state.separatorConfig = await loadNovelSeparators(state.currentNovelTitle);
          state.activeSeparators = state.separatorConfig.effectiveSeparators;
          renderSeparatorSettingsPanel();
          logToSidebar(
            `[\uAD6C\uBD84\uC120 \uCD08\uAE30\uD654] '${state.currentNovelTitle || "\uAE30\uBCF8 \uC18C\uC124"}'\uC758 \uAD6C\uBD84\uC120\uC774 \uAE30\uBCF8\uAC12\uC73C\uB85C \uBCF5\uC6D0\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`
          );
        } else {
          logToSidebar("[\uC624\uB958] \uAD6C\uBD84\uC120 \uCD08\uAE30\uD654\uC5D0 \uC2E4\uD328\uD588\uC2B5\uB2C8\uB2E4.", "log-error");
        }
      });
    }
    const openExcludedBtn = document.getElementById("open-excluded-manager-btn");
    if (openExcludedBtn) {
      openExcludedBtn.addEventListener("click", () => {
        openExcludedManager();
      });
    }
    const headerExcludedBtn = document.getElementById("sidebar-excluded-list-btn");
    if (headerExcludedBtn) {
      headerExcludedBtn.addEventListener("click", () => {
        openExcludedManager();
      });
    }
  }
  var init_separator_panel = __esm({
    "src/ui/separator_panel.ts"() {
      "use strict";
      init_api_client();
      init_state();
      init_filters();
      init_separators();
      init_page_translator();
      init_sidebar();
      init_review_panel();
    }
  });

  // src/ui/toc_quick_jump.ts
  function normalizeUrlKey(url) {
    if (!url) return "";
    return url.split("#")[0].split("?")[0].replace(/\/$/, "");
  }
  async function getExcludedEpisodeUrls() {
    try {
      const stored = await chrome.storage.local.get(EXCLUDED_EPISODES_STORAGE_KEY);
      if (Array.isArray(stored[EXCLUDED_EPISODES_STORAGE_KEY])) {
        return stored[EXCLUDED_EPISODES_STORAGE_KEY];
      }
    } catch (e) {
      console.warn("[LANOVEL] \uC81C\uC678 \uD68C\uCC28 \uBAA9\uB85D \uC870\uD68C \uC2E4\uD328:", e);
    }
    return [];
  }
  async function isEpisodeUrlExcluded(targetUrl) {
    if (!targetUrl) return false;
    const clean = normalizeUrlKey(targetUrl);
    const list = await getExcludedEpisodeUrls();
    const set = new Set(list.map(normalizeUrlKey));
    return set.has(clean);
  }
  async function toggleEpisodeUrlExcluded(targetUrl) {
    if (!targetUrl) return false;
    const clean = normalizeUrlKey(targetUrl);
    const list = await getExcludedEpisodeUrls();
    const set = new Set(list.map(normalizeUrlKey));
    let isNowExcluded = false;
    if (set.has(clean)) {
      set.delete(clean);
      isNowExcluded = false;
    } else {
      set.add(clean);
      isNowExcluded = true;
    }
    try {
      await chrome.storage.local.set({ [EXCLUDED_EPISODES_STORAGE_KEY]: Array.from(set) });
    } catch (e) {
      console.warn("[LANOVEL] \uC81C\uC678 \uD68C\uCC28 \uBAA9\uB85D \uC800\uC7A5 \uC2E4\uD328:", e);
    }
    return isNowExcluded;
  }
  function escapeHtml3(text) {
    const map = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#039;"
    };
    return text.replace(/[&<>"']/g, (m) => map[m]);
  }
  async function initTocPageFeatures(scraper) {
    if (!scraper.isTocPage(window.location.href, window.location.pathname)) return;
    console.log("[LANOVEL] \uBAA9\uCC28 \uD398\uC774\uC9C0 \uAC10\uC9C0: \uD68C\uCC28\uBCC4 \uBC88\uC5ED \uC0C1\uD0DC \uBC30\uC9C0 \uBC0F \uD035 \uC810\uD504 \uD328\uB110\uC744 \uCD08\uAE30\uD654\uD569\uB2C8\uB2E4.");
    let episodeItems = [];
    for (let retry = 0; retry < 10; retry++) {
      if (scraper.getTocEpisodes) {
        episodeItems = scraper.getTocEpisodes();
      }
      const hasDomElements = episodeItems.some((it) => !!it.element);
      if (episodeItems.length > 0 && (hasDomElements || retry >= 6)) break;
      await new Promise((r) => setTimeout(r, 200));
    }
    if (!episodeItems.length) {
      console.log("[LANOVEL] \uBAA9\uCC28 \uD398\uC774\uC9C0\uC774\uB098 \uD68C\uCC28 \uB9C1\uD06C \uC694\uC18C\uB97C \uBC1C\uACAC\uD558\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4.");
      return;
    }
    const episodeDataList = [];
    const urlSet = /* @__PURE__ */ new Set();
    episodeItems.forEach((item) => {
      if (!item.url) return;
      const cleanUrl = new URL(item.url, window.location.href).href.split("#")[0];
      if (!urlSet.has(cleanUrl)) {
        urlSet.add(cleanUrl);
        episodeDataList.push({
          element: item.element,
          url: cleanUrl,
          title: item.title
        });
      }
    });
    if (!episodeDataList.length) return;
    const translatedSet = /* @__PURE__ */ new Set();
    try {
      const controller = new AbortController();
      const timeoutId = setTimeout(() => controller.abort(), 5e3);
      const resp = await serverFetch("/api/check_translated_urls", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ urls: Array.from(urlSet) }),
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (resp.ok) {
        const data = await resp.json();
        const list = data.translated_urls || [];
        list.forEach((u) => {
          const norm = normalizeUrlKey(u);
          translatedSet.add(norm);
          translatedSet.add(norm + "/");
          if (norm.startsWith("http://") || norm.startsWith("https://")) {
            const pathOnly = norm.replace(/^https?:\/\/[^\/]+/, "");
            if (pathOnly) {
              translatedSet.add(pathOnly);
              translatedSet.add(pathOnly + "/");
            }
          }
        });
      }
    } catch (e) {
      console.warn("[LANOVEL] \uC11C\uBC84 \uBC88\uC5ED URL \uD655\uC778 \uC911 \uC624\uB958 \uBC1C\uC0DD (\uAE30\uBCF8 \uC9C4\uD589):", e);
    }
    const excludedUrls = await getExcludedEpisodeUrls();
    const excludedSet = new Set(excludedUrls.map(normalizeUrlKey));
    untranslatedEpisodesCache = [];
    episodeDataList.forEach((item, index) => {
      const cleanNoSlash = normalizeUrlKey(item.url);
      const pathOnly = cleanNoSlash.replace(/^https?:\/\/[^\/]+/, "");
      const isTranslated = translatedSet.has(cleanNoSlash) || translatedSet.has(cleanNoSlash + "/") || pathOnly && (translatedSet.has(pathOnly) || translatedSet.has(pathOnly + "/"));
      const isExcluded = excludedSet.has(cleanNoSlash);
      const badge = document.createElement("span");
      badge.className = `lanovel-toc-badge ${isTranslated ? "translated" : isExcluded ? "excluded" : "untranslated"}`;
      badge.innerHTML = `<span class="badge-dot"></span>${isTranslated ? "\uC644\uB8CC" : isExcluded ? "\uC81C\uC678" : "\uBBF8\uBC88\uC5ED"}`;
      badge.title = isTranslated ? "\uBC88\uC5ED \uC644\uB8CC" : isExcluded ? "\uBC88\uC5ED \uC81C\uC678\uB428 (\uD074\uB9AD\uD558\uC5EC \uD574\uC81C)" : "\uBBF8\uBC88\uC5ED (\uD074\uB9AD\uD558\uC5EC \uBC88\uC5ED \uC81C\uC678)";
      if (!isTranslated) {
        badge.style.cursor = "pointer";
        badge.addEventListener("click", async (e) => {
          e.preventDefault();
          e.stopPropagation();
          await toggleExclusionForItem(item.url, item.title);
        });
      }
      if (item.element) {
        const existingBadge = item.element.querySelector(".lanovel-toc-badge") || (item.element.nextElementSibling?.classList.contains("lanovel-toc-badge") ? item.element.nextElementSibling : null);
        if (!existingBadge) {
          const innerTitleEl = item.element.querySelector(
            ".p-table-of-contents__episode-title, .p-viewer-table-of-contents__episode-title"
          );
          if (innerTitleEl) {
            innerTitleEl.appendChild(badge);
          } else if (item.element.parentNode) {
            item.element.insertAdjacentElement("afterend", badge);
          } else {
            item.element.appendChild(badge);
          }
        }
      }
      if (!isTranslated) {
        untranslatedEpisodesCache.push({
          index: untranslatedEpisodesCache.length,
          tocIndex: index,
          title: item.title,
          url: item.url,
          element: item.element,
          badgeElement: badge,
          isExcluded
        });
      }
    });
    console.log(`[LANOVEL] TOC \uCD08\uAE30\uD654 \uC644\uB8CC: \uCD1D ${episodeDataList.length}\uAC1C \uD68C\uCC28 \uC911 ${untranslatedEpisodesCache.length}\uAC1C \uBBF8\uBC88\uC5ED \uBC1C\uACAC`);
    renderQuickJumpPanel(untranslatedEpisodesCache);
  }
  function renderQuickJumpPanel(untranslatedList) {
    let container = document.getElementById("lanovel-quick-jump-container");
    if (container) container.remove();
    container = document.createElement("div");
    container.id = "lanovel-quick-jump-container";
    const activeCount = untranslatedList.filter((ep) => !ep.isExcluded).length;
    const count = activeCount;
    const sidebarCtrlBtn = document.getElementById("sidebar-quick-jump-toggle-btn");
    if (sidebarCtrlBtn) {
      sidebarCtrlBtn.title = `\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D (${count}\uD654) \uB744\uC6B0\uAE30/\uB2EB\uAE30`;
    }
    const bannerBtn = document.getElementById("banner-quick-jump-btn");
    if (bannerBtn) {
      bannerBtn.textContent = `\u26A1 \uBBF8\uBC88\uC5ED ${count}\uD654`;
    }
    const triggerHtml = `
    <div id="lanovel-quick-jump-trigger" title="\uD074\uB9AD\uD558\uAC70\uB098 'N' \uD0A4\uB97C \uB20C\uB7EC \uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D \uBCF4\uAE30">
      <span class="trigger-icon">\u26A1</span>
      <span>\uBBF8\uBC88\uC5ED <strong id="lanovel-trigger-count">${count}</strong>\uD654</span>
      <span class="trigger-keyhint">N</span>
    </div>
  `;
    const itemsHtml = untranslatedList.length > 0 ? untranslatedList.map(
      (ep, idx) => `
      <li class="quick-jump-item ${ep.isExcluded ? "is-excluded" : ""}" data-jump-index="${idx}" data-url="${escapeHtml3(ep.url)}" title="${escapeHtml3(ep.title)}">
        <span class="item-title ${ep.isExcluded ? "is-excluded" : ""}">${escapeHtml3(ep.title)}</span>
        <div class="item-actions">
          <button type="button" class="quick-jump-exclude-btn ${ep.isExcluded ? "is-excluded" : ""}" data-url="${escapeHtml3(ep.url)}" title="${ep.isExcluded ? "\uBC88\uC5ED \uC81C\uC678 \uCDE8\uC18C" : "\uC774 \uD68C\uCC28 \uBC88\uC5ED \uC81C\uC678"}">
            ${ep.isExcluded ? "\uC81C\uC678\uB428" : "\uC81C\uC678"}
          </button>
          <span class="item-action-hint">Enter \uC774\uB3D9</span>
        </div>
      </li>
    `
    ).join("") : `
      <li class="quick-jump-item" style="justify-content: center; color: #10b981; cursor: default;">
        \u{1F389} \uBAA8\uB4E0 \uD68C\uCC28\uC758 \uBC88\uC5ED\uC774 \uC644\uB8CC\uB418\uC5C8\uC2B5\uB2C8\uB2E4!
      </li>
    `;
    const drawerHtml = `
    <div id="lanovel-quick-jump-drawer">
      <div class="quick-jump-header">
        <div class="title-wrap">
          <span style="color: #f59e0b; font-size: 14px;">\u26A1</span>
          <h4>\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D</h4>
          <span class="count-badge" id="lanovel-header-count">${count}</span>
        </div>
        <button class="close-btn" id="lanovel-quick-jump-close" title="\uB2EB\uAE30 (ESC)">\u2715</button>
      </div>
      <ul class="quick-jump-list" id="lanovel-quick-jump-list">
        ${itemsHtml}
      </ul>
      <div class="quick-jump-footer">
        <span><kbd>N</kbd> / <kbd>\u2191\u2193</kbd> \uC120\uD0DD</span>
        <span><kbd>Enter</kbd> \uC790\uB3D9 \uBC88\uC5ED \uC9C4\uC785</span>
      </div>
    </div>
  `;
    container.innerHTML = triggerHtml + drawerHtml;
    document.body.appendChild(container);
    const trigger = document.getElementById("lanovel-quick-jump-trigger");
    if (trigger) {
      trigger.addEventListener("click", () => {
        toggleQuickJumpDrawer();
      });
    }
    const closeBtn = document.getElementById("lanovel-quick-jump-close");
    if (closeBtn) {
      closeBtn.addEventListener("click", () => {
        toggleQuickJumpDrawer(false);
      });
    }
    const listEl = document.getElementById("lanovel-quick-jump-list");
    if (listEl) {
      listEl.querySelectorAll(".quick-jump-exclude-btn").forEach((btn) => {
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          e.preventDefault();
          const url = btn.getAttribute("data-url");
          if (!url) return;
          const targetEp = untranslatedList.find((it) => it.url === url);
          await toggleExclusionForItem(url, targetEp ? targetEp.title : "");
        });
      });
      listEl.querySelectorAll(".quick-jump-item").forEach((item) => {
        item.addEventListener("click", (e) => {
          if (e.target.closest(".quick-jump-exclude-btn")) return;
          const idx = parseInt(item.getAttribute("data-jump-index") || "-1", 10);
          if (!isNaN(idx) && untranslatedList[idx]) {
            const ep = untranslatedList[idx];
            if (ep.isExcluded) {
              showLanovelHud(`'${ep.title}'\uC740(\uB294) \uC81C\uC678\uB41C \uD68C\uCC28\uC785\uB2C8\uB2E4.`, "\u26A0\uFE0F", 2e3);
              return;
            }
            sessionStorage.setItem("lanovel_auto_translate_next", "1");
            showLanovelHud(`'${ep.title}' \uC9C4\uC785 \uBC0F \uC790\uB3D9 \uBC88\uC5ED...`, "\u26A1");
            setTimeout(() => {
              window.location.href = ep.url;
            }, 150);
          }
        });
      });
    }
  }
  async function toggleExclusionForItem(url, title) {
    if (!url) return;
    const targetEp = untranslatedEpisodesCache.find((it) => normalizeUrlKey(it.url) === normalizeUrlKey(url));
    const nowExcluded = await toggleEpisodeUrlExcluded(url);
    if (targetEp) {
      targetEp.isExcluded = nowExcluded;
      if (targetEp.badgeElement) {
        targetEp.badgeElement.className = `lanovel-toc-badge ${nowExcluded ? "excluded" : "untranslated"}`;
        targetEp.badgeElement.innerHTML = `<span class="badge-dot"></span>${nowExcluded ? "\uC81C\uC678" : "\uBBF8\uBC88\uC5ED"}`;
        targetEp.badgeElement.title = nowExcluded ? "\uBC88\uC5ED \uC81C\uC678\uB428 (\uD074\uB9AD\uD558\uC5EC \uD574\uC81C)" : "\uBBF8\uBC88\uC5ED (\uD074\uB9AD\uD558\uC5EC \uBC88\uC5ED \uC81C\uC678)";
      }
    }
    const listEl = document.getElementById("lanovel-quick-jump-list");
    if (listEl) {
      const itemEl = listEl.querySelector(`.quick-jump-item[data-url="${escapeHtml3(url)}"]`);
      if (itemEl) {
        itemEl.classList.toggle("is-excluded", nowExcluded);
        const titleEl = itemEl.querySelector(".item-title");
        if (titleEl) titleEl.classList.toggle("is-excluded", nowExcluded);
        const btnEl = itemEl.querySelector(".quick-jump-exclude-btn");
        if (btnEl) {
          btnEl.classList.toggle("is-excluded", nowExcluded);
          btnEl.textContent = nowExcluded ? "\uC81C\uC678\uB428" : "\uC81C\uC678";
          btnEl.setAttribute("title", nowExcluded ? "\uBC88\uC5ED \uC81C\uC678 \uCDE8\uC18C" : "\uC774 \uD68C\uCC28 \uBC88\uC5ED \uC81C\uC678");
        }
      }
    }
    const activeCount = untranslatedEpisodesCache.filter((ep) => !ep.isExcluded).length;
    const headerCount = document.getElementById("lanovel-header-count");
    if (headerCount) headerCount.textContent = String(activeCount);
    const triggerCount = document.getElementById("lanovel-trigger-count");
    if (triggerCount) triggerCount.textContent = String(activeCount);
    const sidebarCtrlBtn = document.getElementById("sidebar-quick-jump-toggle-btn");
    if (sidebarCtrlBtn) {
      sidebarCtrlBtn.title = `\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D (${activeCount}\uD654) \uB744\uC6B0\uAE30/\uB2EB\uAE30`;
    }
    const bannerBtn = document.getElementById("banner-quick-jump-btn");
    if (bannerBtn) {
      bannerBtn.textContent = `\u26A1 \uBBF8\uBC88\uC5ED ${activeCount}\uD654`;
    }
    if (nowExcluded) {
      showLanovelHud(`'${title || "\uD68C\uCC28"}' \uBC88\uC5ED \uBAA9\uB85D\uC5D0\uC11C \uC81C\uC678\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`, "\u{1F6AB}", 2200);
    } else {
      showLanovelHud(`'${title || "\uD68C\uCC28"}' \uBC88\uC5ED \uBAA9\uB85D\uC5D0 \uB2E4\uC2DC \uD3EC\uD568\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`, "\u26A1", 2200);
    }
  }
  function toggleQuickJumpDrawer(open) {
    const drawer = document.getElementById("lanovel-quick-jump-drawer");
    if (!drawer) return;
    if (typeof open === "boolean") {
      if (open) {
        drawer.classList.add("open");
      } else {
        drawer.classList.remove("open");
      }
    } else {
      drawer.classList.toggle("open");
    }
  }
  function handleQuickJumpNKey() {
    const activeEpisodes = untranslatedEpisodesCache.map((ep, idx) => ({ ep, idx })).filter((item) => !item.ep.isExcluded);
    if (!activeEpisodes.length) {
      showLanovelHud("\uBAA8\uB4E0 \uD68C\uCC28\uAC00 \uC774\uBBF8 \uBC88\uC5ED \uC644\uB8CC \uB610\uB294 \uC81C\uC678\uB418\uC5C8\uC2B5\uB2C8\uB2E4!", "\u{1F389}");
      return;
    }
    const drawer = document.getElementById("lanovel-quick-jump-drawer");
    if (!drawer) return;
    if (!drawer.classList.contains("open")) {
      drawer.classList.add("open");
      quickJumpFocusedIndex = activeEpisodes[0].idx;
    } else {
      const currentPos = activeEpisodes.findIndex((item) => item.idx === quickJumpFocusedIndex);
      const nextPos = (currentPos + 1) % activeEpisodes.length;
      quickJumpFocusedIndex = activeEpisodes[nextPos].idx;
    }
    updateQuickJumpFocusUI();
  }
  function moveQuickJumpFocus(delta) {
    if (!untranslatedEpisodesCache.length) return;
    quickJumpFocusedIndex = (quickJumpFocusedIndex + delta + untranslatedEpisodesCache.length) % untranslatedEpisodesCache.length;
    updateQuickJumpFocusUI();
  }
  function updateQuickJumpFocusUI() {
    const listEl = document.getElementById("lanovel-quick-jump-list");
    if (!listEl) return;
    const items = listEl.querySelectorAll(".quick-jump-item");
    items.forEach((item, idx) => {
      if (idx === quickJumpFocusedIndex) {
        item.classList.add("focused");
        item.scrollIntoView({ block: "nearest", behavior: "smooth" });
      } else {
        item.classList.remove("focused");
      }
    });
    const targetEp = untranslatedEpisodesCache[quickJumpFocusedIndex];
    if (targetEp && targetEp.element && targetEp.element.isConnected) {
      targetEp.element.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }
  function getNovelTocUrl(scraper, currentUrl = typeof window !== "undefined" ? window.location.href : "") {
    if (!currentUrl) return null;
    try {
      const parsed = new URL(currentUrl);
      const host = parsed.hostname;
      const path = parsed.pathname;
      if (host.includes("kakuyomu.jp")) {
        const m = path.match(/\/works\/(\d+)/);
        if (m) return `https://kakuyomu.jp/works/${m[1]}`;
      }
      if (host.includes("syosetu.com")) {
        const m = path.match(/\/(n[a-z0-9]+)/i);
        if (m) return `${parsed.origin}/${m[1].toLowerCase()}/`;
      }
      if (host.includes("novelup.plus")) {
        const m = path.match(/\/story\/(\d+)/);
        if (m) return `https://novelup.plus/story/${m[1]}`;
      }
      if (host.includes("alphapolis.co.jp")) {
        const m = path.match(/\/novel\/(\d+\/\d+)/);
        if (m) return `https://www.alphapolis.co.jp/novel/${m[1]}`;
      }
      if (host.includes("syosetu.org")) {
        const m = path.match(/\/novel\/(\d+)/);
        if (m) return `https://syosetu.org/novel/${m[1]}/`;
      }
    } catch (e) {
      console.warn("[LANOVEL] URL \uD328\uD134 \uAE30\uBC18 \uBAA9\uCC28 \uC5ED\uC0B0 \uC2E4\uD328:", e);
    }
    if (scraper.findTocLink) {
      const link = scraper.findTocLink();
      if (link && link.href) {
        const clean = link.href.split("#")[0].split("?")[0];
        if (!currentUrl.includes("syosetu.com") || /^\/?(https?:\/\/[^\/]+)?\/?n\d+[a-z]+\/?$/i.test(clean)) {
          if (clean) return clean;
        }
      }
    }
    return null;
  }
  async function loadRemoteTocEpisodes(scraper) {
    const tocUrl = getNovelTocUrl(scraper);
    if (!tocUrl) {
      showLanovelHud("\uC18C\uC124 \uBAA9\uCC28 URL\uC744 \uD655\uC778\uD560 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4.", "\u26A0\uFE0F", 2500);
      return false;
    }
    showLanovelHud("\uC18C\uC124 \uC804\uCCB4 \uBAA9\uCC28 \uBC0F \uBC88\uC5ED \uC0C1\uD0DC\uB97C \uBD88\uB7EC\uC624\uB294 \uC911...", "\u23F3", 8e3);
    try {
      let episodeItems = [];
      try {
        const serverResp = await serverFetch("/api/import-toc", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ toc_url: tocUrl })
        });
        if (serverResp.ok) {
          const importedList = await serverResp.json();
          if (Array.isArray(importedList) && importedList.length > 0) {
            episodeItems = importedList.map((item) => ({
              url: item.url,
              title: item.title
            }));
            console.log(`[LANOVEL] \uBC31\uC5D4\uB4DC /api/import-toc \uC5F0\uB3D9 \uC131\uACF5: \uCD1D ${episodeItems.length}\uAC1C \uCC55\uD130 \uD68D\uB4DD`);
          }
        }
      } catch (apiErr) {
        console.warn("[LANOVEL] \uBC31\uC5D4\uB4DC /api/import-toc \uD638\uCD9C \uC2E4\uD328, \uD504\uB860\uD2B8\uC5D4\uB4DC \uC9C1\uC811 fetch fallback \uC2E4\uD589:", apiErr);
      }
      if (!episodeItems.length) {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 6e3);
        const resp = await fetch(tocUrl, { signal: controller.signal });
        clearTimeout(timeoutId);
        if (!resp.ok) {
          showLanovelHud(`\uBAA9\uCC28 \uC694\uCCAD \uC2E4\uD328 (HTTP ${resp.status})`, "\u26A0\uFE0F", 2500);
          return false;
        }
        const html = await resp.text();
        const parser = new DOMParser();
        const doc = parser.parseFromString(html, "text/html");
        if (scraper.getTocEpisodes) {
          episodeItems = scraper.getTocEpisodes(doc);
        }
      }
      if (!episodeItems.length) {
        showLanovelHud("\uBAA9\uCC28\uC5D0\uC11C \uD68C\uCC28 \uBAA9\uB85D\uC744 \uCC3E\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4.", "\u26A0\uFE0F", 2500);
        return false;
      }
      const episodeDataList = [];
      const urlSet = /* @__PURE__ */ new Set();
      episodeItems.forEach((item) => {
        if (!item.url) return;
        const cleanUrl = new URL(item.url, tocUrl).href.split("#")[0];
        if (!urlSet.has(cleanUrl)) {
          urlSet.add(cleanUrl);
          episodeDataList.push({
            element: item.element,
            url: cleanUrl,
            title: item.title
          });
        }
      });
      if (!episodeDataList.length) return false;
      const translatedSet = /* @__PURE__ */ new Set();
      try {
        const serverCtrl = new AbortController();
        const sTimeout = setTimeout(() => serverCtrl.abort(), 5e3);
        const checkResp = await serverFetch("/api/check_translated_urls", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ urls: Array.from(urlSet) }),
          signal: serverCtrl.signal
        });
        clearTimeout(sTimeout);
        if (checkResp.ok) {
          const data = await checkResp.json();
          const list = data.translated_urls || [];
          list.forEach((u) => {
            const norm = normalizeUrlKey(u);
            translatedSet.add(norm);
            translatedSet.add(norm + "/");
            if (norm.startsWith("http://") || norm.startsWith("https://")) {
              const pathOnly = norm.replace(/^https?:\/\/[^\/]+/, "");
              if (pathOnly) {
                translatedSet.add(pathOnly);
                translatedSet.add(pathOnly + "/");
              }
            }
          });
        }
      } catch (e) {
        console.warn("[LANOVEL] \uC11C\uBC84 \uBC88\uC5ED URL \uD655\uC778 \uC911 \uC624\uB958 \uBC1C\uC0DD:", e);
      }
      const excludedUrls = await getExcludedEpisodeUrls();
      const excludedSet = new Set(excludedUrls.map(normalizeUrlKey));
      untranslatedEpisodesCache = [];
      episodeDataList.forEach((item, index) => {
        const cleanNoSlash = normalizeUrlKey(item.url);
        const pathOnly = cleanNoSlash.replace(/^https?:\/\/[^\/]+/, "");
        const isTranslated = translatedSet.has(cleanNoSlash) || translatedSet.has(cleanNoSlash + "/") || pathOnly && (translatedSet.has(pathOnly) || translatedSet.has(pathOnly + "/"));
        const isExcluded = excludedSet.has(cleanNoSlash);
        if (!isTranslated) {
          untranslatedEpisodesCache.push({
            index: untranslatedEpisodesCache.length,
            tocIndex: index,
            title: item.title,
            url: item.url,
            element: item.element,
            isExcluded
          });
        }
      });
      console.log(`[LANOVEL] \uC6D0\uACA9 \uC804\uCCB4 \uBAA9\uCC28 \uB85C\uB4DC \uC644\uB8CC: \uCD1D ${episodeDataList.length}\uAC1C \uD68C\uCC28 \uC911 ${untranslatedEpisodesCache.length}\uAC1C \uBBF8\uBC88\uC5ED \uBC1C\uACAC`);
      renderQuickJumpPanel(untranslatedEpisodesCache);
      if (untranslatedEpisodesCache.length > 0) {
        showLanovelHud(`\uBBF8\uBC88\uC5ED \uD68C\uCC28 ${untranslatedEpisodesCache.length}\uD654 \uB85C\uB4DC \uC644\uB8CC`, "\u26A1", 1800);
      } else {
        showLanovelHud("\uBAA8\uB4E0 \uD68C\uCC28\uC758 \uBC88\uC5ED\uC774 \uC644\uB8CC\uB418\uC5C8\uC2B5\uB2C8\uB2E4!", "\u{1F389}", 2e3);
      }
      return true;
    } catch (err) {
      console.error("[LANOVEL] \uBE44\uB3D9\uAE30 \uBAA9\uCC28 \uB85C\uB4DC \uC2E4\uD328:", err);
      showLanovelHud("\uBAA9\uCC28\uB97C \uBD88\uB7EC\uC624\uB294 \uC911 \uC624\uB958\uAC00 \uBC1C\uC0DD\uD588\uC2B5\uB2C8\uB2E4.", "\u274C", 2500);
      return false;
    }
  }
  async function toggleQuickJumpFromSidebar() {
    const drawer = document.getElementById("lanovel-quick-jump-drawer");
    const container = document.getElementById("lanovel-quick-jump-container");
    if (drawer && drawer.classList.contains("open")) {
      toggleQuickJumpDrawer(false);
      showLanovelHud("\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uC11C\uB78D\uC744 \uB2EB\uC558\uC2B5\uB2C8\uB2E4.", "\u26A1", 1500);
      return;
    }
    if (drawer && container) {
      toggleQuickJumpDrawer(true);
      if (quickJumpFocusedIndex < 0 && untranslatedEpisodesCache.length > 0) {
        const firstActive = untranslatedEpisodesCache.findIndex((ep) => !ep.isExcluded);
        if (firstActive !== -1) {
          quickJumpFocusedIndex = firstActive;
          updateQuickJumpFocusUI();
        }
      }
      showLanovelHud("\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uC11C\uB78D\uC744 \uC5F4\uC5C8\uC2B5\uB2C8\uB2E4.", "\u26A1", 1500);
      return;
    }
    const scraper = getScraper();
    if (scraper.isTocPage(window.location.href, window.location.pathname)) {
      showLanovelHud("\uBAA9\uCC28 \uD68C\uCC28 \uBAA9\uB85D\uC744 \uBD88\uB7EC\uC624\uB294 \uC911...", "\u23F3", 1500);
      await initTocPageFeatures(scraper);
      const newDrawer = document.getElementById("lanovel-quick-jump-drawer");
      if (newDrawer) {
        toggleQuickJumpDrawer(true);
        if (quickJumpFocusedIndex < 0 && untranslatedEpisodesCache.length > 0) {
          const firstActive = untranslatedEpisodesCache.findIndex((ep) => !ep.isExcluded);
          if (firstActive !== -1) {
            quickJumpFocusedIndex = firstActive;
            updateQuickJumpFocusUI();
          }
        }
        showLanovelHud("\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uC11C\uB78D\uC744 \uC5F4\uC5C8\uC2B5\uB2C8\uB2E4.", "\u26A1", 1500);
      }
    } else {
      const ok = await loadRemoteTocEpisodes(scraper);
      if (ok) {
        toggleQuickJumpDrawer(true);
        if (quickJumpFocusedIndex < 0 && untranslatedEpisodesCache.length > 0) {
          const firstActive = untranslatedEpisodesCache.findIndex((ep) => !ep.isExcluded);
          if (firstActive !== -1) {
            quickJumpFocusedIndex = firstActive;
            updateQuickJumpFocusUI();
          }
        }
        showLanovelHud("\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uC11C\uB78D\uC744 \uC5F4\uC5C8\uC2B5\uB2C8\uB2E4.", "\u26A1", 1500);
      }
    }
  }
  var EXCLUDED_EPISODES_STORAGE_KEY, quickJumpFocusedIndex, untranslatedEpisodesCache;
  var init_toc_quick_jump = __esm({
    "src/ui/toc_quick_jump.ts"() {
      "use strict";
      init_api_client();
      init_scrapers();
      init_hud();
      EXCLUDED_EPISODES_STORAGE_KEY = "lanovel_excluded_urls";
      quickJumpFocusedIndex = -1;
      untranslatedEpisodesCache = [];
    }
  });

  // src/ui/sidebar.ts
  function logToSidebar(message, level = "log") {
    const consoleEl = document.getElementById("sidebar-log-console");
    if (!consoleEl) return;
    const now = /* @__PURE__ */ new Date();
    const timeStr = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}:${String(now.getSeconds()).padStart(2, "0")}`;
    const p = document.createElement("p");
    p.className = `log-entry ${level === "log-error" ? "log-error" : level === "info" ? "log-info" : ""}`;
    p.innerHTML = `<span class="log-time">[${timeStr}]</span><span class="log-msg">${escapeHtml(message)}</span>`;
    consoleEl.prepend(p);
    if (consoleEl.children.length > 60) {
      consoleEl.removeChild(consoleEl.lastChild);
    }
    const scrollContainer = consoleEl.closest(".sidebar-footer") || consoleEl;
    scrollContainer.scrollTop = 0;
    consoleEl.scrollTop = 0;
    state.recordLog(message);
  }
  function showSidebar() {
    const sidebar = document.getElementById("jp-translator-sidebar");
    if (sidebar) {
      sidebar.classList.add("visible");
      updateEmptyState();
      if (!state.hasScannedForPTags && state.onStartTranslation) {
        state.hasScannedForPTags = true;
        state.onStartTranslation(false);
      }
      state.broadcastStatus();
    }
  }
  function hideSidebar() {
    const sidebar = document.getElementById("jp-translator-sidebar");
    if (sidebar) {
      sidebar.classList.remove("visible");
    }
  }
  function toggleSidebar() {
    const sidebar = document.getElementById("jp-translator-sidebar");
    if (sidebar && sidebar.classList.contains("visible")) {
      hideSidebar();
    } else {
      showSidebar();
    }
  }
  function injectSidebar() {
    if (document.getElementById("jp-translator-sidebar")) return;
    const sidebar = document.createElement("div");
    sidebar.id = "jp-translator-sidebar";
    sidebar.innerHTML = `
    <div class="sidebar-header">
      <h3>\u{1F5FE} \uBC88\uC5ED \uC6CC\uD06C\uC2A4\uD398\uC774\uC2A4</h3>
      <div class="sidebar-controls">
        <button id="sidebar-quick-jump-toggle-btn" title="\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D(\uD035 \uC810\uD504 \uC11C\uB78D) \uB744\uC6B0\uAE30/\uB2EB\uAE30">\u26A1</button>
        <button id="sidebar-handoff-btn" title="\uBAA8\uBC14\uC77C\uB85C \uD604\uC7AC \uC77D\uB294 \uC704\uCE58 \uBCF4\uB0B4\uAE30">\u{1F4F1}</button>
        <button id="sidebar-excluded-list-btn" title="\uC81C\uC678\uB41C \uB2E8\uB77D \uD655\uC778 \uBC0F \uBCF5\uC6D0">\u{1F6E1}\uFE0F</button>
        <button id="separator-settings-btn" title="\uC18C\uC124\uBCC4 \uAD6C\uBD84\uC120 \uC124\uC815">\u2699\uFE0F</button>
        <button id="stop-translation-btn" title="\uBC88\uC5ED \uC911\uC9C0" style="display:none;">\u23F9\uFE0F</button>
        <button id="resume-translation-btn" title="\uBC88\uC5ED \uC7AC\uAC1C" style="display:none;">\u25B6\uFE0F</button>
        <button id="retry-translation-btn" title="\uB2E4\uC2DC \uC2DC\uB3C4" style="display:none;">\u{1F504}</button>
        <button id="sidebar-close-btn" title="\uB2EB\uAE30">&times;</button>
      </div>
    </div>
    <div id="sidebar-novel-banner" class="sidebar-novel-banner">
      <div class="novel-banner-info">
        <span class="novel-banner-icon">\u{1F4D6}</span>
        <span id="current-novel-title-display" class="novel-banner-title" title="\uD074\uB9AD\uD558\uC5EC \uC18C\uC124 \uC81C\uBAA9 \uC218\uC815">\uC18C\uC124 \uAC10\uC9C0 \uC911...</span>
        <button id="edit-novel-title-btn" class="novel-banner-btn" title="\uC18C\uC124 \uC81C\uBAA9 \uC9C1\uC811 \uBCC0\uACBD">\u270F\uFE0F</button>
      </div>
      <div style="display: flex; gap: 6px; align-items: center;">
        <button id="banner-quick-jump-btn" class="novel-banner-btn" style="background: rgba(245, 158, 11, 0.18); border: 1px solid rgba(245, 158, 11, 0.4); color: #f59e0b; border-radius: 4px; padding: 2px 8px; font-size: 11px; cursor: pointer;" title="\uBBF8\uBC88\uC5ED \uD68C\uCC28 \uBAA9\uB85D \uB744\uC6B0\uAE30/\uB2EB\uAE30">\u26A1 \uBBF8\uBC88\uC5ED \uBAA9\uB85D</button>
        <button id="toggle-sep-panel-btn" class="novel-banner-sep-toggle" title="\uC774 \uC18C\uC124\uC758 \uAD6C\uBD84\uC120 \uC124\uC815">\u2699\uFE0F \uAD6C\uBD84\uC120 \uC124\uC815</button>
      </div>
    </div>
    <div id="separator-settings-panel" class="separator-settings-panel" style="display: none;">
      <div class="sep-panel-header">
        <span class="sep-panel-title">\u2699\uFE0F \uC18C\uC124\uBCC4 \uBC88\uC5ED \uAD6C\uBD84\uC120(\uC791\uAC00\uC758 \uB9D0) \uC124\uC815</span>
        <button id="close-sep-panel-btn" class="sep-close-btn">&times;</button>
      </div>
      <div class="sep-panel-body">
        <div class="sep-info-box">
          <span class="sep-novel-name" id="panel-novel-name-display"></span>\uC758 \uC791\uAC00\uC758 \uB9D0 \uAD6C\uBD84\uC120 \uC124\uC815\uC785\uB2C8\uB2E4. \uBCF8\uBB38 \uB9E5\uB77D\uC120\uACFC \uACB9\uCE58\uC9C0 \uC54A\uAC8C \uC8FC\uC758\uD558\uC138\uC694.
        </div>
        <div class="sep-form-group">
          <label class="sep-checkbox-label">
            <input type="checkbox" id="use-global-defaults-check" checked>
            <span>\uACF5\uD1B5 \uD6C4\uAE30 \uD0A4\uC6CC\uB4DC \uD3EC\uD568 (\u3042\u3068\u304C\u304D, \uFF1C\u3042\u3068\u304C\u304D\uFF1E, \u3010\u5927\u4E8B\u306A\u304A\u77E5\u3089\u305B\u3011 \uB4F1)</span>
          </label>
        </div>
        <div class="sep-section-title">\uC801\uC6A9 \uC911\uC778 \uAD6C\uBD84\uC120 \uBAA9\uB85D:</div>
        <div id="active-separators-container" class="sep-tags-wrap"></div>
        <div class="sep-section-title">\uC790\uC8FC \uC4F0\uB294 \uAE30\uD638 \uBE60\uB978 \uCD94\uAC00:</div>
        <div id="preset-buttons-container" class="sep-presets-wrap"></div>
        <div class="sep-section-title">\uC0C8 \uAD6C\uBD84\uC120 \uC9C1\uC811 \uCD94\uAC00:</div>
        <div class="sep-input-row">
          <input type="text" id="new-separator-input" placeholder="\uCD94\uAC00\uD560 \uAE30\uD638/\uBB38\uC790\uC5F4 \uC785\uB825 (\uC608: \u25CE\u25CE\u25CE)" class="sep-input">
          <button id="add-separator-btn" class="sep-add-btn">\uCD94\uAC00</button>
        </div>
        <div class="sep-panel-footer">
          <button id="save-separators-btn" class="sep-save-btn">\u{1F4BE} \uC124\uC815 \uC800\uC7A5</button>
          <button id="reset-separators-btn" class="sep-reset-btn">\uAE30\uBCF8\uAC12 \uBCF5\uC6D0</button>
          <button id="open-excluded-manager-btn" class="sep-manage-excluded-btn" title="\uD604\uC7AC \uD398\uC774\uC9C0\uC5D0\uC11C \uC81C\uC678\uB41C \uBAA8\uB4E0 \uB2E8\uB77D\uC744 \uC870\uD68C\uD558\uACE0 \uBCF5\uC6D0\uD569\uB2C8\uB2E4">\u{1F6E1}\uFE0F \uC81C\uC678 \uB2E8\uB77D \uD655\uC778/\uBCF5\uC6D0</button>
        </div>
      </div>
    </div>
    <div id="sidebar-turbo-banner" class="sidebar-turbo-banner">
      <div class="turbo-info">
        <span class="turbo-icon">\u26A1</span>
        <span class="turbo-label">\uCF8C\uC18D\uBAA8\uB4DC</span>
        <span class="turbo-desc" id="turbo-desc-text">\uB300\uAE30: 2\uCD08 / 8\uCD08</span>
      </div>
      <div class="turbo-controls">
        <span id="turbo-cutoff-badge" class="turbo-cutoff-badge" title="\uD074\uB9AD\uD558\uC5EC \uAE30\uC900 \uC2DC\uAC04 \uBCC0\uACBD (\uC790\uB3D9 / 16:00 / 17:00)">\uAE30\uC900 16:00 (\uC368\uBA38\uD0C0\uC784)</span>
        <label class="turbo-switch" title="\uCF8C\uC18D\uBAA8\uB4DC ON/OFF (\uCD08\uAE30\uD654 \uC815\uAC01\uAE4C\uC9C0 \uBE60\uB978 \uBC88\uC5ED)">
          <input type="checkbox" id="sidebar-turbo-toggle">
          <span class="turbo-slider round"></span>
        </label>
      </div>
    </div>
    <div id="sidebar-decision-bar" class="sidebar-decision-bar">
      <label class="decision-opt-label" id="sidebar-realtime-decisions-wrap" title="\uC2E4\uC2DC\uAC04 \uAD6C\uBD84\uC120 \uAC10\uC9C0(#1), \uC7A1\uBB38\uB2E8 \uC81C\uC678(B-9), \uBC88\uC5ED \uC9C1\uD6C4 \uC624\uC5ED\uAC10\uC0AC(#4)\xB7\uC0BD\uD654/\uB8E8\uBE44(A-5)\uB97C \uD65C\uC131\uD654\uD569\uB2C8\uB2E4">
        <input type="checkbox" id="sidebar-realtime-decisions-toggle" checked>
        <span>\u{1F916} AI \uC2E4\uC2DC\uAC04 \uBCF4\uC870</span>
      </label>
      <label class="decision-opt-label" id="sidebar-skip-nonstory-wrap" title="\uD734\uC7AC \uACF5\uC9C0\xB7\uB2E8\uD589\uBCF8 \uD64D\uBCF4\xB7Q&A \uC804\uC6A9 \uD68C\uCC28\uB97C \uBC88\uC5ED RPD \uC18C\uBAA8 \uC5C6\uC774 \uC0AC\uC804 \uC2A4\uD0B5(B-8)">
        <input type="checkbox" id="sidebar-skip-nonstory-toggle" checked>
        <span>\u23ED\uFE0F \uACF5\uC9C0 \uD654 \uC2A4\uD0B5</span>
      </label>
    </div>
    <div id="sidebar-apply-banner" class="sidebar-apply-banner">
      <div class="apply-status-info">
        <span id="apply-status-dot" class="status-dot"></span>
        <span id="apply-status-text" class="apply-status-text">\uC6D0\uBB38 \uD45C\uC2DC \uC911</span>
        <span id="apply-stats-count" class="apply-stats-count">(0\uAC1C \uC801\uC6A9)</span>
      </div>
      <button id="sidebar-apply-toggle-btn" class="sidebar-apply-btn" title="\uC6F9\uD398\uC774\uC9C0 \uBCF8\uBB38\uC5D0 \uBC88\uC5ED\uC744 \uC989\uC2DC \uC801\uC6A9\uD558\uAC70\uB098 \uC6D0\uBB38\uC73C\uB85C \uBCF5\uC6D0\uD569\uB2C8\uB2E4">
        <span id="apply-btn-icon" class="apply-btn-icon">\u{1F4C4}</span>
        <span id="apply-btn-text" class="apply-btn-text">\uD398\uC774\uC9C0\uC5D0 \uC801\uC6A9</span>
      </button>
    </div>
    <div id="review-target-panel" class="review-target-panel" style="display: none;"></div>
    <div id="separator-exclude-panel" class="separator-exclude-panel" style="display: none;"></div>
    <div class="sidebar-content">
      <table id="translation-table">
        <thead>
          <tr>
            <th>\uC6D0\uBB38 (\uC77C\uBCF8\uC5B4)</th>
            <th>\uBC88\uC5ED (\uD55C\uAD6D\uC5B4)</th>
            <th>\uAD00\uB9AC</th>
          </tr>
        </thead>
        <tbody id="translation-table-body"></tbody>
      </table>
      <div id="sidebar-empty-state" style="display: none; text-align: center; padding: 20px; color: #888;">
        <p>\uD398\uC774\uC9C0\uC758 &lt;p&gt; \uD0DC\uADF8\uC5D0\uC11C \uC77C\uBCF8\uC5B4\uB97C \uC2A4\uCE94\uD558\uC5EC \uBC88\uC5ED\uD569\uB2C8\uB2E4.</p>
      </div>
    </div>
    <div class="sidebar-footer">
      <div class="sidebar-footer-header">
        <span class="footer-header-title">\u{1F4CB} \uC2E4\uC2DC\uAC04 \uC54C\uB9BC \uB85C\uADF8</span>
        <button id="clear-sidebar-log-btn" class="footer-clear-btn" title="\uC54C\uB9BC \uB85C\uADF8 \uBE44\uC6B0\uAE30">\uBE44\uC6B0\uAE30</button>
      </div>
      <div id="sidebar-log-console"></div>
    </div>
  `;
    document.body.appendChild(sidebar);
    const toggleButton = document.createElement("button");
    toggleButton.id = "jp-translator-toggle-btn";
    toggleButton.innerHTML = "\u6587";
    document.body.appendChild(toggleButton);
    document.getElementById("sidebar-close-btn")?.addEventListener("click", hideSidebar);
    toggleButton.addEventListener("click", toggleSidebar);
    document.getElementById("clear-sidebar-log-btn")?.addEventListener("click", () => {
      const consoleEl = document.getElementById("sidebar-log-console");
      if (consoleEl) consoleEl.innerHTML = "";
    });
    document.getElementById("sidebar-quick-jump-toggle-btn")?.addEventListener("click", () => {
      toggleQuickJumpFromSidebar();
    });
    document.getElementById("banner-quick-jump-btn")?.addEventListener("click", () => {
      toggleQuickJumpFromSidebar();
    });
    document.getElementById("sidebar-handoff-btn")?.addEventListener("click", async () => {
      try {
        const cleanUrl = window.location.href.split("#")[0];
        const bookTitle = document.getElementById("current-novel-title-display")?.textContent?.trim() || "";
        const chapTitle = document.title || "";
        let visiblePid = "";
        const rows = document.querySelectorAll("tr[data-pid]");
        for (const pEl of document.querySelectorAll('[id^="L"], [id^="p"], [data-pid]')) {
          const pidAttr = pEl.getAttribute("data-pid") || pEl.id || "";
          if (!/^[pLl]\d+$/.test(pidAttr)) continue;
          const rect = pEl.getBoundingClientRect();
          if (rect.bottom >= 0 && rect.top <= window.innerHeight * 0.65) {
            visiblePid = pidAttr;
            break;
          }
        }
        if (!visiblePid && rows.length > 0) {
          visiblePid = rows[0].getAttribute("data-pid") || "";
        }
        const res = await serverFetch("/api/remote/handoff", {
          method: "POST",
          body: {
            book_name: bookTitle === "\uC18C\uC124 \uAC10\uC9C0 \uC911..." ? "" : bookTitle,
            chapter_url: cleanUrl,
            chapter_title: chapTitle,
            pid: visiblePid,
            device_name: "PC Chrome",
            source: "extension",
            open_on_pc: false
          }
        });
        if (res.ok) {
          logToSidebar(`\u{1F4F1} \uBAA8\uBC14\uC77C\uB85C \uC774\uC5B4\uC77D\uAE30 \uC704\uCE58\uB97C \uC804\uC1A1\uD588\uC2B5\uB2C8\uB2E4 (${visiblePid || "\uC0C1\uB2E8"})`);
        } else {
          logToSidebar(`\u26A0\uFE0F \uD578\uB4DC\uC624\uD504 \uC804\uC1A1 \uC2E4\uD328 (HTTP ${res.status})`, "log-error");
        }
      } catch (e) {
        logToSidebar(`\u26A0\uFE0F \uD578\uB4DC\uC624\uD504 \uC804\uC1A1 \uC624\uB958: ${e?.message || e}`, "log-error");
      }
    });
    bindSeparatorPanelEvents();
    const editTitleBtn = document.getElementById("edit-novel-title-btn");
    const titleDisplay = document.getElementById("current-novel-title-display");
    if (editTitleBtn) editTitleBtn.addEventListener("click", promptEditNovelTitle);
    if (titleDisplay) titleDisplay.addEventListener("click", promptEditNovelTitle);
    const turboToggle = document.getElementById("sidebar-turbo-toggle");
    if (turboToggle) {
      turboToggle.addEventListener("change", (e) => {
        const checked = e.target.checked;
        if (state.onToggleTurboMode) {
          state.onToggleTurboMode(checked, true);
        }
      });
    }
    const turboCutoffBadge = document.getElementById("turbo-cutoff-badge");
    if (turboCutoffBadge) {
      turboCutoffBadge.addEventListener("click", () => {
        cycleTurboCutoff();
      });
    }
    const realtimeToggle = document.getElementById("sidebar-realtime-decisions-toggle");
    const skipNonStoryToggle = document.getElementById("sidebar-skip-nonstory-toggle");
    try {
      chrome.storage.local.get(
        ["lanovel_realtime_decisions", "lanovel_skip_nonstory_episode"],
        (res) => {
          if (typeof res?.lanovel_realtime_decisions === "boolean") {
            state.enableRealtimeDecisions = res.lanovel_realtime_decisions;
          }
          if (typeof res?.lanovel_skip_nonstory_episode === "boolean") {
            state.enableSkipNonStoryEpisode = res.lanovel_skip_nonstory_episode;
          }
          syncDecisionToggleUI();
        }
      );
    } catch (_) {
    }
    syncDecisionToggleUI();
    realtimeToggle?.addEventListener("change", (e) => {
      state.enableRealtimeDecisions = !!e.target.checked;
      syncDecisionToggleUI();
      try {
        chrome.storage.local.set({ lanovel_realtime_decisions: state.enableRealtimeDecisions });
      } catch (_) {
      }
    });
    skipNonStoryToggle?.addEventListener("change", (e) => {
      state.enableSkipNonStoryEpisode = !!e.target.checked;
      syncDecisionToggleUI();
      try {
        chrome.storage.local.set({ lanovel_skip_nonstory_episode: state.enableSkipNonStoryEpisode });
      } catch (_) {
      }
    });
  }
  function syncDecisionToggleUI() {
    const realtimeToggle = document.getElementById("sidebar-realtime-decisions-toggle");
    const realtimeWrap = document.getElementById("sidebar-realtime-decisions-wrap");
    const skipNonStoryToggle = document.getElementById("sidebar-skip-nonstory-toggle");
    const skipWrap = document.getElementById("sidebar-skip-nonstory-wrap");
    if (realtimeToggle) realtimeToggle.checked = state.enableRealtimeDecisions;
    if (realtimeWrap) realtimeWrap.classList.toggle("is-checked", state.enableRealtimeDecisions);
    if (skipNonStoryToggle) {
      skipNonStoryToggle.checked = state.enableSkipNonStoryEpisode;
      skipNonStoryToggle.disabled = !state.enableRealtimeDecisions;
    }
    if (skipWrap) {
      skipWrap.classList.toggle("is-disabled", !state.enableRealtimeDecisions);
      skipWrap.classList.toggle("is-checked", state.enableRealtimeDecisions && state.enableSkipNonStoryEpisode);
    }
  }
  function updateEmptyState() {
    const tableBody = document.getElementById("translation-table-body");
    const emptyState = document.getElementById("sidebar-empty-state");
    if (tableBody && emptyState) {
      emptyState.style.display = tableBody.rows.length === 0 ? "block" : "none";
    }
  }
  function updateNovelTitleUI(title) {
    const display = document.getElementById("current-novel-title-display");
    if (display) {
      display.textContent = title || "\uC81C\uBAA9 \uBBF8\uAC10\uC9C0";
      display.title = `\uD604\uC7AC \uC18C\uC124: ${title}
(\uD074\uB9AD\uD558\uC5EC \uC18C\uC124 \uC81C\uBAA9 \uC9C1\uC811 \uC9C0\uC815 \uAC00\uB2A5)`;
    }
  }
  async function promptEditNovelTitle() {
    const nextTitle = prompt("\uC774 \uC18C\uC124\uC758 \uC81C\uBAA9(\uC2DD\uBCC4\uC790)\uC744 \uC785\uB825\uD558\uC138\uC694:", state.currentNovelTitle || "");
    if (nextTitle !== null && nextTitle.trim() !== "") {
      state.currentNovelTitle = nextTitle.trim();
      updateNovelTitleUI(state.currentNovelTitle);
      const { loadNovelSeparators: loadNovelSeparators2 } = await Promise.resolve().then(() => (init_separators(), separators_exports));
      const { renderSeparatorSettingsPanel: renderSeparatorSettingsPanel2 } = await Promise.resolve().then(() => (init_separator_panel(), separator_panel_exports));
      state.separatorConfig = await loadNovelSeparators2(state.currentNovelTitle);
      state.activeSeparators = state.separatorConfig.effectiveSeparators;
      renderSeparatorSettingsPanel2();
      logToSidebar(`[\uC18C\uC124 \uC804\uD658] '${state.currentNovelTitle}'\uC758 \uAD6C\uBD84\uC120 \uC124\uC815\uC744 \uBD88\uB7EC\uC654\uC2B5\uB2C8\uB2E4.`);
    }
  }
  function updateTurboModeUI(enabled) {
    const toggle = document.getElementById("sidebar-turbo-toggle");
    const banner = document.getElementById("sidebar-turbo-banner");
    const desc = document.getElementById("turbo-desc-text");
    if (toggle) toggle.checked = !!enabled;
    if (banner) {
      if (enabled) {
        banner.classList.add("active");
      } else {
        banner.classList.remove("active");
      }
    }
    if (desc) {
      if (enabled) {
        const targetDate = state.turboTargetTimestamp ? new Date(state.turboTargetTimestamp) : null;
        const timeStr = targetDate ? `${targetDate.getHours()}:${String(targetDate.getMinutes()).padStart(2, "0")} \uC815\uAC01 \uC911\uB2E8` : "\uB300\uAE30: 2\uCD08 / 8\uCD08";
        desc.textContent = `ON (${timeStr})`;
      } else {
        desc.textContent = "OFF (\uAE30\uBCF8 \uC9C0\uC5F0)";
      }
    }
  }
  function updateTurboBadgeUI() {
    const badge = document.getElementById("turbo-cutoff-badge");
    if (!badge) return;
    const info = detectCutoffInfo(state.turboCutoffHour);
    badge.textContent = `\uAE30\uC900 ${info.label}`;
  }
  async function cycleTurboCutoff() {
    if (state.turboCutoffHour === null) {
      state.turboCutoffHour = 16;
    } else if (state.turboCutoffHour === 16) {
      state.turboCutoffHour = 17;
    } else {
      state.turboCutoffHour = null;
    }
    const info = detectCutoffInfo(state.turboCutoffHour);
    if (state.isTurboMode) {
      state.turboTargetTimestamp = calculateNextCutoffTimestamp(info.hour);
    }
    try {
      await chrome.storage.local.set({
        lanovel_turbo_cutoff: state.turboCutoffHour,
        lanovel_turbo_target: state.turboTargetTimestamp
      });
    } catch (e) {
    }
    updateTurboBadgeUI();
    updateTurboModeUI(state.isTurboMode);
    logToSidebar(`\u23F0 \uCF8C\uC18D\uBAA8\uB4DC \uC815\uAC01 \uC911\uB2E8 \uAE30\uC900\uC774 [${info.label}]\uC73C\uB85C \uBCC0\uACBD\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`);
  }
  function updateApplyButtonUI(applied, totalTargetCount) {
    const dot = document.getElementById("apply-status-dot");
    const text = document.getElementById("apply-status-text");
    const count = document.getElementById("apply-stats-count");
    const btn = document.getElementById("sidebar-apply-toggle-btn");
    const btnIcon = document.getElementById("apply-btn-icon");
    const btnText = document.getElementById("apply-btn-text");
    const totalTarget = totalTargetCount ?? document.querySelectorAll("p[id]:not(.blank)").length;
    const translatedCount = state.translationCache.size;
    if (count) {
      count.textContent = `(\uBC88\uC5ED ${translatedCount}\uAC1C / \uBCF8\uBB38 ${totalTarget}\uAC1C)`;
    }
    if (applied) {
      if (dot) dot.className = "status-dot applied";
      if (text) {
        text.className = "apply-status-text applied";
        text.textContent = "\uBCF8\uBB38 \uBC88\uC5ED \uC801\uC6A9 \uC911";
      }
      if (btn) {
        btn.className = "sidebar-apply-btn applied";
        btn.title = "\uD074\uB9AD\uD558\uBA74 \uC6F9\uD398\uC774\uC9C0 \uBCF8\uBB38\uC744 \uC6D0\uBB38\uC73C\uB85C \uBCF5\uC6D0\uD569\uB2C8\uB2E4.";
      }
      if (btnIcon) btnIcon.textContent = "\u2705";
      if (btnText) btnText.textContent = "\uC801\uC6A9 \uC911 (\uC6D0\uBB38 \uBCF5\uC6D0)";
    } else {
      if (dot) dot.className = "status-dot";
      if (text) {
        text.className = "apply-status-text";
        text.textContent = "\uC6D0\uBB38 \uD45C\uC2DC \uC911";
      }
      if (btn) {
        btn.className = "sidebar-apply-btn";
        btn.title = "\uD074\uB9AD\uD558\uBA74 \uBC88\uC5ED\uBB38\uC744 \uC6F9\uD398\uC774\uC9C0 \uBCF8\uBB38\uC5D0 \uC801\uC6A9\uD569\uB2C8\uB2E4.";
      }
      if (btnIcon) btnIcon.textContent = "\u{1F4C4}";
      if (btnText) btnText.textContent = "\uD398\uC774\uC9C0\uC5D0 \uC801\uC6A9";
    }
  }
  function bindRowEvents(row, pid, originalText) {
    const translatedCell = row.querySelector(".translated-text");
    const saveBtn = row.querySelector(".save-btn");
    const retranslateBtn = row.querySelector(".retranslate-row-btn");
    if (translatedCell && saveBtn) {
      translatedCell.addEventListener("input", () => {
        saveBtn.disabled = false;
      });
      translatedCell.addEventListener("focus", () => {
        if (translatedCell.querySelector("ruby.novel-ruby, span.novel-bouten")) {
          translatedCell.textContent = translatedCell.textContent || "";
        }
      });
      translatedCell.addEventListener("blur", () => {
        if (translatedCell.getAttribute("contenteditable") === "true") {
          const raw = translatedCell.textContent || "";
          if (raw.includes("\u30FB") || raw.includes("\u300A") || raw.includes("<ruby") || raw.includes("<RUBY")) {
            translatedCell.innerHTML = renderNovelRubyHtml(raw);
          }
        }
      });
      saveBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const newTranslatedText = translatedCell.textContent || "";
        saveSingleTranslation(pid, originalText, newTranslatedText);
        saveBtn.disabled = true;
      });
    }
    if (retranslateBtn) {
      retranslateBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        retranslateSingleRow(pid, originalText);
      });
    }
    const excludeBeforeBtn = row.querySelector(".exclude-before-btn");
    if (excludeBeforeBtn) {
      excludeBeforeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        excludeParagraphAndBefore(pid);
      });
    }
    const excludeBtn = row.querySelector(".exclude-after-btn");
    if (excludeBtn) {
      excludeBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (state.manualExcludedPids.has(pid) || excludeBtn.classList.contains("is-excluded")) {
          restoreExcludedParagraphAndAfter(pid);
        } else {
          excludeParagraphAndAfter(pid);
        }
      });
    }
    row.addEventListener("click", (e) => {
      handleSidebarRowClick(pid, e);
    });
  }
  function populateSidebar(translations) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    tableBody.innerHTML = "";
    const seenPids = /* @__PURE__ */ new Set();
    const uniqueTranslations = [];
    for (let i = translations.length - 1; i >= 0; i--) {
      const t = translations[i];
      if (t.pid && !seenPids.has(t.pid)) {
        seenPids.add(t.pid);
        uniqueTranslations.unshift(t);
      }
    }
    uniqueTranslations.forEach((t) => {
      addEntryToSidebar(t);
    });
    updateEmptyState();
  }
  function addEntryToSidebar(t) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    const pid = t.pid || (t.id !== void 0 ? String(t.id) : "");
    if (!pid) return;
    let isAutoDeleted = false;
    if (t.translated && checkIsVerbatimOrParaphrased(t.original, t.translated)) {
      isAutoDeleted = true;
      state.translationCache.delete(pid);
    }
    const existingRow = tableBody.querySelector(`tr[data-pid="${pid}"]`);
    const isReviewTarget = state.reviewTargetPids && state.reviewTargetPids.has(pid);
    const reviewBadgeHtml = isReviewTarget ? `<span class="review-badge">\u26A1\uC7AC\uAC80\uC218</span>` : "";
    const displayTranslation = isAutoDeleted ? "" : renderNovelRubyHtml(t.translated || "");
    if (existingRow) {
      if (isReviewTarget) existingRow.classList.add("review-target-row");
      const oriCell = existingRow.querySelector(".original-text");
      if (oriCell) {
        oriCell.innerHTML = `${isReviewTarget ? reviewBadgeHtml : ""}${renderNovelRubyHtml(t.original)}`;
      }
      const transCell = existingRow.querySelector(".translated-text");
      if (transCell) {
        transCell.innerHTML = displayTranslation;
        transCell.setAttribute("contenteditable", "true");
      }
      const saveBtn = existingRow.querySelector(".save-btn");
      if (saveBtn) saveBtn.disabled = !isAutoDeleted;
      const retranslateBtn = existingRow.querySelector(".retranslate-row-btn");
      if (retranslateBtn) retranslateBtn.disabled = false;
      return;
    }
    const row = tableBody.insertRow();
    row.dataset.pid = pid;
    if (isReviewTarget) row.classList.add("review-target-row");
    row.innerHTML = `
    <td class="original-text">${reviewBadgeHtml}${renderNovelRubyHtml(t.original)}</td>
    <td class="translated-text" contenteditable="true">${displayTranslation}</td>
    <td>
      <div class="action-btns">
        <button class="save-btn" disabled title="\uC218\uC815\uD55C \uBC88\uC5ED \uC800\uC7A5">\uC800\uC7A5</button>
        <button class="retranslate-row-btn" title="\uC774 \uBB38\uC7A5\uB9CC \uC989\uC2DC \uC7AC\uBC88\uC5ED">\u{1F504}</button>
        <button class="exclude-before-btn" title="\uCCAB \uBB38\uB2E8\uBD80\uD130 \uC774 \uBB38\uB2E8\uAE4C\uC9C0 (\uC704\uCABD \uBA38\uB9AC\uB9D0) \uBC88\uC5ED \uC81C\uC678">\u2B06\uFE0F</button>
        <button class="exclude-after-btn" title="\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 (\uC544\uB798\uCABD \uD6C4\uAE30) \uBC88\uC5ED \uC81C\uC678">\u2B07\uFE0F</button>
      </div>
    </td>
  `;
    bindRowEvents(row, pid, t.original);
  }
  function addPlaceholderRows(items) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    items.forEach((item) => {
      if (tableBody.querySelector(`tr[data-pid="${item.id}"]`)) return;
      const row = tableBody.insertRow(0);
      row.dataset.pid = item.id;
      const isReviewTarget = state.reviewTargetPids && state.reviewTargetPids.has(item.id);
      if (isReviewTarget) row.classList.add("review-target-row");
      const reviewBadgeHtml = isReviewTarget ? `<span class="review-badge">\u26A1\uC7AC\uAC80\uC218</span>` : "";
      const isExcluded = state.manualExcludedPids.has(item.id) || state.exclusionSet.has(item.text);
      if (isExcluded) {
        row.classList.add("lanovel-excluded-row");
        row.dataset.userDeleted = "true";
      }
      row.innerHTML = `
      <td class="original-text">${reviewBadgeHtml}${renderNovelRubyHtml(item.text)}</td>
      <td class="translated-text"${isExcluded ? ' style="color:#ef4444;"' : ""}>${isExcluded ? "\u{1F6AB} [\uBC88\uC5ED \uC81C\uC678\uB428]" : "\u23F3 \uBC88\uC5ED \uC911..."}</td>
      <td>
        <div class="action-btns">
          <button class="save-btn" disabled title="\uC218\uC815\uD55C \uBC88\uC5ED \uC800\uC7A5">\uC800\uC7A5</button>
          <button class="retranslate-row-btn" disabled title="\uC774 \uBB38\uC7A5\uB9CC \uC989\uC2DC \uC7AC\uBC88\uC5ED">\u{1F504}</button>
          <button class="exclude-before-btn"${isExcluded ? ' style="display:none;"' : ""} title="\uCCAB \uBB38\uB2E8\uBD80\uD130 \uC774 \uBB38\uB2E8\uAE4C\uC9C0 (\uC704\uCABD \uBA38\uB9AC\uB9D0) \uBC88\uC5ED \uC81C\uC678">\u2B06\uFE0F</button>
          <button class="exclude-after-btn${isExcluded ? " is-excluded" : ""}" title="${isExcluded ? "\uC774 \uBB38\uB2E8 \uBC88\uC5ED \uC81C\uC678 \uD574\uC81C (\uBCF5\uC6D0)" : "\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 (\uC544\uB798\uCABD \uD6C4\uAE30) \uBC88\uC5ED \uC81C\uC678"}">${isExcluded ? "\u21A9\uFE0F" : "\u2B07\uFE0F"}</button>
        </div>
      </td>
    `;
      bindRowEvents(row, item.id, item.text);
    });
    updateEmptyState();
  }
  function updateSidebarWithTranslations(translations) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody || !translations || translations.length === 0) return;
    translations.forEach((item) => {
      let row = tableBody.querySelector(`tr[data-pid="${item.id}"]`);
      const isReviewTarget = state.reviewTargetPids && state.reviewTargetPids.has(item.id);
      const reviewBadgeHtml = isReviewTarget ? `<span class="review-badge">\u26A1\uC7AC\uAC80\uC218</span>` : "";
      if (!row) {
        row = tableBody.insertRow(0);
        row.dataset.pid = item.id;
        if (isReviewTarget) row.classList.add("review-target-row");
        const isExcluded = state.manualExcludedPids.has(item.id) || state.exclusionSet.has(item.original);
        row.innerHTML = `
        <td class="original-text">${reviewBadgeHtml}${renderNovelRubyHtml(item.original)}</td>
        <td class="translated-text" contenteditable="true">${renderNovelRubyHtml(item.translated)}</td>
        <td>
          <div class="action-btns">
            <button class="save-btn" disabled title="\uC218\uC815\uD55C \uBC88\uC5ED \uC800\uC7A5">\uC800\uC7A5</button>
            <button class="retranslate-row-btn" title="\uC774 \uBB38\uC7A5\uB9CC \uC989\uC2DC \uC7AC\uBC88\uC5ED">\u{1F504}</button>
            <button class="exclude-before-btn"${isExcluded ? ' style="display:none;"' : ""} title="\uCCAB \uBB38\uB2E8\uBD80\uD130 \uC774 \uBB38\uB2E8\uAE4C\uC9C0 (\uC704\uCABD \uBA38\uB9AC\uB9D0) \uBC88\uC5ED \uC81C\uC678">\u2B06\uFE0F</button>
            <button class="exclude-after-btn${isExcluded ? " is-excluded" : ""}" title="${isExcluded ? "\uC774 \uBB38\uB2E8 \uBC88\uC5ED \uC81C\uC678 \uD574\uC81C (\uBCF5\uC6D0)" : "\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 (\uC544\uB798\uCABD \uD6C4\uAE30) \uBC88\uC5ED \uC81C\uC678"}">${isExcluded ? "\u21A9\uFE0F" : "\u2B07\uFE0F"}</button>
          </div>
        </td>
      `;
        bindRowEvents(row, item.id, item.original);
      } else {
        const cell = row.querySelector(".translated-text");
        if (cell) {
          cell.innerHTML = renderNovelRubyHtml(item.translated);
          cell.setAttribute("contenteditable", "true");
          cell.style.color = "";
        }
        const saveBtn = row.querySelector(".save-btn");
        if (saveBtn) saveBtn.disabled = true;
        const retranslateBtn = row.querySelector(".retranslate-row-btn");
        if (retranslateBtn) retranslateBtn.disabled = false;
        let excludeBtn = row.querySelector(".exclude-after-btn");
        if (!excludeBtn) {
          const actionBtns = row.querySelector(".action-btns");
          if (actionBtns) {
            excludeBtn = document.createElement("button");
            excludeBtn.className = "exclude-after-btn";
            excludeBtn.textContent = "\u2702\uFE0F";
            excludeBtn.title = "\uC774 \uBB38\uB2E8\uBD80\uD130 \uBCF8\uBB38 \uB05D\uAE4C\uC9C0 \uBC88\uC5ED \uC81C\uC678";
            actionBtns.appendChild(excludeBtn);
            excludeBtn.addEventListener("click", (e) => {
              e.stopPropagation();
              if (state.manualExcludedPids.has(item.id) || excludeBtn?.classList.contains("is-excluded")) {
                restoreExcludedParagraphAndAfter(item.id);
              } else {
                excludeParagraphAndAfter(item.id);
              }
            });
          }
        }
      }
      if (isReviewTarget) {
        updateReviewCardTranslation(item.id, `\uBC88\uC5ED: ${item.translated}`, false);
      }
    });
  }
  function updateSidebarWithCancelled() {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    const rows = tableBody.querySelectorAll("tr");
    rows.forEach((row) => {
      const translatedCell = row.querySelector(".translated-text");
      if (translatedCell && translatedCell.textContent?.includes("\uBC88\uC5ED \uC911")) {
        translatedCell.textContent = "";
        translatedCell.setAttribute("contenteditable", "true");
        const saveBtn = row.querySelector(".save-btn");
        if (saveBtn) saveBtn.disabled = false;
        const retranslateBtn = row.querySelector(".retranslate-row-btn");
        if (retranslateBtn) retranslateBtn.disabled = false;
      }
    });
  }
  function sortSidebar(paragraphOrderPids) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    const rows = Array.from(tableBody.querySelectorAll("tr[data-pid]"));
    const pidMap = new Map(rows.map((row) => [row.dataset.pid, row]));
    tableBody.innerHTML = "";
    paragraphOrderPids.forEach((pid) => {
      const row = pidMap.get(pid);
      if (row) {
        tableBody.appendChild(row);
        pidMap.delete(pid);
      }
    });
    pidMap.forEach((row) => tableBody.appendChild(row));
  }
  function sortSidebarDescending(paragraphOrderPids) {
    const tableBody = document.getElementById("translation-table-body");
    if (!tableBody) return;
    const rows = Array.from(tableBody.querySelectorAll("tr[data-pid]"));
    const pidMap = new Map(rows.map((row) => [row.dataset.pid, row]));
    tableBody.innerHTML = "";
    for (let i = paragraphOrderPids.length - 1; i >= 0; i--) {
      const pid = paragraphOrderPids[i];
      const row = pidMap.get(pid);
      if (row) {
        tableBody.appendChild(row);
        pidMap.delete(pid);
      }
    }
    pidMap.forEach((row) => tableBody.appendChild(row));
  }
  function handleSidebarRowClick(pid, e) {
    const target = e.target;
    if (target && (target.closest("button") || target.closest(".translated-text") || target.tagName === "INPUT")) {
      return;
    }
    const targetP = document.getElementById(pid);
    if (targetP) {
      targetP.scrollIntoView({ behavior: "smooth", block: "center" });
      targetP.classList.remove("lanovel-highlight-pulse");
      void targetP.offsetWidth;
      targetP.classList.add("lanovel-highlight-pulse");
      setTimeout(() => {
        targetP.classList.remove("lanovel-highlight-pulse");
      }, 1600);
    }
  }
  var init_sidebar = __esm({
    "src/ui/sidebar.ts"() {
      "use strict";
      init_state();
      init_api_client();
      init_turbo();
      init_filters();
      init_row_actions();
      init_review_panel();
      init_separator_panel();
      init_toc_quick_jump();
      init_ruby_renderer();
    }
  });

  // src/core/queue_session.ts
  function sendEvent(kind, extra = {}) {
    const data = { kind, queue_item_id: session ? session.queue_item_id : null, ...extra };
    try {
      chrome.runtime.sendMessage({ action: "remoteQueueEvent", data }, () => {
        void chrome.runtime.lastError;
      });
    } catch (e) {
    }
  }
  async function loadQueueSession() {
    try {
      const res = await chrome.runtime.sendMessage({ action: "remoteQueueSession" });
      session = res && res.session ? res.session : null;
    } catch (e) {
      session = null;
    }
    if (!session) return;
    console.log("[LANOVEL] \uBAA9\uB85D \uC791\uC5C5 \uD0ED\uC785\uB2C8\uB2E4:", session);
    const timer = setTimeout(() => {
      if (!decided && !state.hasScannedForPTags && state.inflight === 0 && !state.isTranslationCancelled) {
        reportPageProblem("\uD398\uC774\uC9C0\uAC00 \uC2DC\uAC04 \uC548\uC5D0 \uC900\uBE44\uB418\uC9C0 \uC54A\uC558\uC2B5\uB2C8\uB2E4. (\uB85C\uADF8\uC778/\uC5F0\uB839 \uD655\uC778 \uD654\uBA74\uC77C \uC218 \uC788\uC5B4\uC694)");
      }
    }, WATCHDOG_MS);
    if (typeof timer.unref === "function") timer.unref();
  }
  function afterInit() {
    let pending = false;
    let wasTurbo = false;
    try {
      pending = sessionStorage.getItem("lanovel_cinderella_pending") === "1";
      wasTurbo = sessionStorage.getItem("lanovel_cinderella_turbo") === "1";
      sessionStorage.removeItem("lanovel_cinderella_pending");
      sessionStorage.removeItem("lanovel_cinderella_turbo");
    } catch (e) {
      return;
    }
    if (!pending || !session) return;
    sendEvent("cinderella");
    logToSidebar("\u{1F319} [\uC2E0\uB370\uB810\uB77C] \uCD08\uAE30\uD654 \uC2DC\uAC04\uC744 \uB118\uACA8 \uBC88\uC5ED\uC744 \uC774\uC5B4\uAC11\uB2C8\uB2E4.");
    if (wasTurbo && !state.isTurboMode && state.onToggleTurboMode) {
      state.onToggleTurboMode(true, false);
    }
  }
  function reportNovelFinished(reason) {
    if (!session || reportedEnd) return;
    reportedEnd = true;
    decided = true;
    logToSidebar(`[\uBAA9\uB85D] \uC18C\uC124 \uBC88\uC5ED\uC774 \uB05D\uB0AC\uC2B5\uB2C8\uB2E4 (${reason}). \uB2E4\uC74C \uC18C\uC124\uB85C \uB118\uC5B4\uAC11\uB2C8\uB2E4.`);
    showLanovelHud("\uBAA9\uB85D: \uC774 \uC18C\uC124 \uC644\uB8CC \u2192 \uB2E4\uC74C \uC18C\uC124", "\u{1F4DA}", 3e3);
    sendEvent("novel_finished");
  }
  function reportPageProblem(reason) {
    if (!session || reportedEnd) return;
    reportedEnd = true;
    decided = true;
    logToSidebar(`[\uBAA9\uB85D] \uD398\uC774\uC9C0 \uBB38\uC81C: ${reason}`, "log-error");
    sendEvent("page_problem", { reason });
  }
  function onNothingToTranslate(paragraphCount) {
    if (!session || !session.skip_translated) return false;
    if (skipScheduled || reportedEnd) return true;
    skipScheduled = true;
    decided = true;
    const scraper = getScraper();
    if (paragraphCount === 0) {
      reportPageProblem("\uBCF8\uBB38\uC744 \uCC3E\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4.");
      return true;
    }
    const delay = 2e3 + Math.floor(Math.random() * 2e3);
    logToSidebar("[\uBAA9\uB85D] \uC774\uBBF8 \uBC88\uC5ED\uB41C \uD68C\uCC28\uC785\uB2C8\uB2E4. \uB2E4\uC74C \uD654\uB85C \uAC74\uB108\uB701\uB2C8\uB2E4.");
    setTimeout(async () => {
      if (state.isTranslationCancelled) {
        skipScheduled = false;
        return;
      }
      let link = scraper.findNextEpisodeLink();
      if (!link) {
        await new Promise((r) => setTimeout(r, 300));
        link = scraper.findNextEpisodeLink();
      }
      if (link && link.href) {
        showLanovelHud("\uBAA9\uB85D: \uBC88\uC5ED\uB41C \uD68C\uCC28 \uAC74\uB108\uB6F0\uAE30", "\u23ED\uFE0F", 1500);
        window.location.href = link.href;
      } else {
        reportNovelFinished("\uB9C8\uC9C0\uB9C9 \uD654");
      }
    }, delay);
    return true;
  }
  function onNonStoryEpisodeSkipped(reason) {
    if (!session) return false;
    if (skipScheduled || reportedEnd) return true;
    skipScheduled = true;
    decided = true;
    const scraper = getScraper();
    const delay = 1500 + Math.floor(Math.random() * 1500);
    logToSidebar(`[\uBAA9\uB85D] \uBE44\uBCF8\uBB38 \uACF5\uC9C0 \uD68C\uCC28 \uC2A4\uD0B5 (${reason}). \uB2E4\uC74C \uD654\uB85C \uAC74\uB108\uB701\uB2C8\uB2E4.`);
    setTimeout(async () => {
      if (state.isTranslationCancelled) {
        skipScheduled = false;
        return;
      }
      let link = scraper.findNextEpisodeLink();
      if (!link) {
        await new Promise((r) => setTimeout(r, 300));
        link = scraper.findNextEpisodeLink();
      }
      if (link && link.href) {
        showLanovelHud("\uBAA9\uB85D: \uACF5\uC9C0 \uD68C\uCC28 \uAC74\uB108\uB6F0\uAE30", "\u23ED\uFE0F", 1500);
        window.location.href = link.href;
      } else {
        reportNovelFinished("\uB9C8\uC9C0\uB9C9 \uD654 (\uACF5\uC9C0 \uC2A4\uD0B5 \uD6C4 \uC885\uB8CC)");
      }
    }, delay);
    return true;
  }
  async function onAbortTurbo(reason, wasTurbo) {
    if (!session || cinderellaScheduled || reason !== RESET_STOP_REASON) return;
    let config;
    try {
      const stored = await chrome.storage.local.get("lanovelRemoteConfig");
      config = stored.lanovelRemoteConfig;
    } catch (e) {
      return;
    }
    if (!config || !config.cinderella) return;
    let last = 0;
    try {
      last = Number(sessionStorage.getItem("lanovel_cinderella_at") || 0);
    } catch (e) {
    }
    if (Date.now() - last < CINDERELLA_COOLDOWN_MS) {
      logToSidebar("\u{1F319} [\uC2E0\uB370\uB810\uB77C] \uBC29\uAE08 \uC774\uC5B4\uD558\uAE30\uB97C \uD588\uB294\uB370 \uB2E4\uC2DC \uC815\uC9C0\uB418\uC5B4, \uC774\uBC88\uC5D0\uB294 \uC0C8\uB85C\uACE0\uCE68\uD558\uC9C0 \uC54A\uC2B5\uB2C8\uB2E4.", "log-error");
      return;
    }
    cinderellaScheduled = true;
    try {
      sessionStorage.setItem("lanovel_cinderella_at", String(Date.now()));
      sessionStorage.setItem("lanovel_cinderella_pending", "1");
      sessionStorage.setItem("lanovel_cinderella_turbo", wasTurbo ? "1" : "0");
    } catch (e) {
    }
    logToSidebar(`\u{1F319} [\uC2E0\uB370\uB810\uB77C] \uCD08\uAE30\uD654 \uC2DC\uAC04\uC744 \uB118\uAE30\uAE30 \uC704\uD574 ${CINDERELLA_RELOAD_DELAY_MS / 1e3}\uCD08 \uB4A4 \uC0C8\uB85C\uACE0\uCE68\uD569\uB2C8\uB2E4.`);
    setTimeout(() => window.location.reload(), CINDERELLA_RELOAD_DELAY_MS);
  }
  var RESET_STOP_REASON, CINDERELLA_COOLDOWN_MS, CINDERELLA_RELOAD_DELAY_MS, WATCHDOG_MS, session, decided, reportedEnd, skipScheduled, cinderellaScheduled;
  var init_queue_session = __esm({
    "src/core/queue_session.ts"() {
      "use strict";
      init_state();
      init_scrapers();
      init_hud();
      init_sidebar();
      RESET_STOP_REASON = "\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC";
      CINDERELLA_COOLDOWN_MS = 12e4;
      CINDERELLA_RELOAD_DELAY_MS = 5e3;
      WATCHDOG_MS = 12e4;
      session = null;
      decided = false;
      reportedEnd = false;
      skipScheduled = false;
      cinderellaScheduled = false;
    }
  });

  // src/core/retry_policy.ts
  function getOverload503RetryDelayMs(attempt) {
    const idx = Math.max(0, Math.min(attempt, OVERLOAD_503_RETRY_DELAYS_MS.length - 1));
    return OVERLOAD_503_RETRY_DELAYS_MS[idx];
  }
  function isServiceUnavailable503Error(error) {
    if (!error || typeof error !== "object") {
      if (typeof error === "string") {
        return /\b503\b/.test(error) && /(HTTP\s*503|과부하|Service Unavailable|overload)/i.test(error);
      }
      return false;
    }
    const errObj = error;
    if (Number(errObj.status) === 503) return true;
    const rawMsg = typeof errObj.message === "string" ? errObj.message : typeof errObj.error === "string" ? errObj.error : "";
    if (!rawMsg) return false;
    return /HTTP\s*503\b/i.test(rawMsg) || /Gemini API 오류\s*\(\s*503\s*\)/i.test(rawMsg) || /503\s*(Service Unavailable|과부하|API 과부하)/i.test(rawMsg) || /(API 과부하|Service Unavailable).*503/i.test(rawMsg);
  }
  function createResponseError(message, status) {
    const err = new Error(message || "Unknown translation error");
    if (typeof status === "number" && !Number.isNaN(status)) {
      err.status = status;
    }
    return err;
  }
  function extractErrorMessage(error) {
    if (typeof error === "string") return error;
    if (!error || typeof error !== "object") return "";
    const errObj = error;
    if (typeof errObj.message === "string") return errObj.message;
    if (typeof errObj.error === "string") return errObj.error;
    return "";
  }
  function isCensoredSplitOverload503Error(error) {
    if (!isServiceUnavailable503Error(error)) return false;
    return /검열 분할 번역 중/.test(extractErrorMessage(error));
  }
  function decideChunkRetryAction(attempt, error, randomFn = Math.random) {
    const safeRandom = Math.max(0, Math.min(1, randomFn()));
    if (isServiceUnavailable503Error(error)) {
      if (isCensoredSplitOverload503Error(error)) {
        return {
          action: "pause_503",
          maxAttempts: 2
        };
      }
      if (attempt < MAX_503_ATTEMPTS - 1) {
        return {
          action: "retry",
          delayMs: getOverload503RetryDelayMs(attempt) + Math.floor(safeRandom * 500),
          attempt: attempt + 1,
          maxAttempts: MAX_503_ATTEMPTS,
          isOverload503: true
        };
      }
      return {
        action: "pause_503",
        maxAttempts: MAX_503_ATTEMPTS
      };
    }
    if (attempt < MAX_COMMUNICATION_RETRIES - 1) {
      return {
        action: "retry",
        delayMs: (40 + Math.pow(2, attempt)) * 1e3 + Math.floor(safeRandom * 1e3),
        attempt: attempt + 1,
        maxAttempts: MAX_COMMUNICATION_RETRIES,
        isOverload503: false
      };
    }
    return {
      action: "split_fallback",
      maxAttempts: MAX_COMMUNICATION_RETRIES
    };
  }
  var MAX_COMMUNICATION_RETRIES, MAX_503_ATTEMPTS, OVERLOAD_503_RETRY_DELAY_MS, OVERLOAD_503_RETRY_DELAYS_MS;
  var init_retry_policy = __esm({
    "src/core/retry_policy.ts"() {
      "use strict";
      MAX_COMMUNICATION_RETRIES = 5;
      MAX_503_ATTEMPTS = 3;
      OVERLOAD_503_RETRY_DELAY_MS = 5e3;
      OVERLOAD_503_RETRY_DELAYS_MS = [OVERLOAD_503_RETRY_DELAY_MS, 15e3];
    }
  });

  // src/core/page_translator.ts
  function sleepResponsive(getDelayFn) {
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
        const targetDelay = typeof getDelayFn === "function" ? getDelayFn() : getDelayFn;
        if (elapsed >= targetDelay) {
          clearInterval(intervalId);
          state.currentDelayResolver = null;
          state.activeDelayFn = null;
          resolve();
        }
      }, checkInterval);
      state.currentDelayResolver = () => {
        const elapsed = Date.now() - state.currentDelayStart;
        const targetDelay = typeof getDelayFn === "function" ? getDelayFn() : getDelayFn;
        if (elapsed >= targetDelay) {
          clearInterval(intervalId);
          state.currentDelayResolver = null;
          state.activeDelayFn = null;
          resolve();
        }
      };
    });
  }
  async function loadTurboModeState() {
    try {
      const stored = await chrome.storage.local.get([
        "lanovel_turbo_mode",
        "lanovel_turbo_cutoff",
        "lanovel_turbo_target",
        "lanovel_realtime_decisions",
        "lanovel_skip_nonstory_episode"
      ]);
      state.isTurboMode = !!stored.lanovel_turbo_mode;
      state.turboCutoffHour = stored.lanovel_turbo_cutoff || null;
      state.turboTargetTimestamp = stored.lanovel_turbo_target || 0;
      if (typeof stored.lanovel_realtime_decisions === "boolean") {
        state.enableRealtimeDecisions = stored.lanovel_realtime_decisions;
      }
      if (typeof stored.lanovel_skip_nonstory_episode === "boolean") {
        state.enableSkipNonStoryEpisode = stored.lanovel_skip_nonstory_episode;
      }
      syncDecisionToggleUI();
      if (state.isTurboMode) {
        if (!state.turboTargetTimestamp || Date.now() >= state.turboTargetTimestamp) {
          state.turboAbortedOnLoad = true;
          await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
          return;
        }
      }
      updateTurboModeUI(state.isTurboMode);
      updateTurboBadgeUI();
    } catch (e) {
      console.warn("[TurboMode] Error loading state from storage:", e);
    }
  }
  async function setTurboMode(enabled, manual = true) {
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
        lanovel_turbo_target: state.turboTargetTimestamp
      });
    } catch (e) {
      console.warn("[TurboMode] Failed to save state:", e);
    }
    updateTurboModeUI(state.isTurboMode);
    updateTurboBadgeUI();
    if (state.currentDelayResolver) {
      state.currentDelayResolver();
    }
    if (manual) {
      if (state.isTurboMode) {
        const targetDate = new Date(state.turboTargetTimestamp);
        const targetTimeStr = `${targetDate.getHours()}:${String(targetDate.getMinutes()).padStart(2, "0")}`;
        logToSidebar(
          `\u26A1 [\uCF8C\uC18D\uBAA8\uB4DC \uD65C\uC131\uD654] \uBC88\uC5ED\uAC04 \uB300\uAE30 2\uCD08, \uB2E4\uC74C\uD654 \uB118\uC5B4\uAC00\uAE30 8\uCD08\uB85C \uC124\uC815\uB418\uC5C8\uC2B5\uB2C8\uB2E4. (\uCD08\uAE30\uD654 \uAE30\uC900: ${info.label}, ${targetTimeStr} \uC815\uAC01 \uB3C4\uB2EC \uC2DC \uC989\uC2DC \uC911\uB2E8)`
        );
      } else {
        logToSidebar(`\u26A1 [\uCF8C\uC18D\uBAA8\uB4DC \uBE44\uD65C\uC131\uD654] \uC77C\uBC18 \uBC88\uC5ED \uBAA8\uB4DC\uB85C \uC804\uD658\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`);
      }
    }
    state.broadcastStatus();
  }
  async function abortTurboMode(reason = "\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC") {
    const wasTurbo = state.isTurboMode;
    state.isTranslationCancelled = true;
    if (reason === "\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC") {
      state.turboAbortedOnLoad = true;
    }
    state.isTurboMode = false;
    state.turboTargetTimestamp = 0;
    try {
      await chrome.storage.local.set({
        lanovel_turbo_mode: false,
        lanovel_turbo_target: 0
      });
    } catch (e) {
    }
    updateTurboModeUI(false);
    const stopBtn = document.getElementById("stop-translation-btn");
    if (stopBtn) stopBtn.style.display = "none";
    const retryBtn = document.getElementById("retry-translation-btn");
    if (retryBtn) retryBtn.style.display = "inline-block";
    logToSidebar(`\u23F0 [\uCF8C\uC18D\uBAA8\uB4DC \uC790\uB3D9 \uC911\uB2E8] \uC0AC\uC720: ${reason}. \uC790\uB3D9 \uBC88\uC5ED \uBC0F \uB2E4\uC74C \uD654 \uC774\uB3D9\uC774 \uCC28\uB2E8\uB418\uC5C8\uC2B5\uB2C8\uB2E4.`, "log-error");
    hideLanovelHud(true);
    showLanovelHud(`\uCF8C\uC18D\uBAA8\uB4DC \uC790\uB3D9 \uC911\uB2E8 (${reason})`, "\u23F0", 3500);
    void onAbortTurbo(reason, wasTurbo);
    state.broadcastStatus();
  }
  async function fetchTranslationsForUrl(url) {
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
      console.error("Error fetching translations for URL:", error);
      logToSidebar("\uC11C\uBC84\uC5D0\uC11C \uBC88\uC5ED\uC744 \uBD88\uB7EC\uC624\uB294 \uB370 \uC2E4\uD328\uD588\uC2B5\uB2C8\uB2E4.", "log-error");
      return null;
    }
  }
  async function fetchExclusionsForUrl(url) {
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
      console.error("Error fetching exclusions for URL:", error);
      return null;
    }
  }
  async function ensureTranslationsLoaded() {
    if (state.translationsLoadedPromise) {
      return state.translationsLoadedPromise;
    }
    state.translationsLoadedPromise = (async () => {
      const url = getCleanUrl();
      logToSidebar("\uC800\uC7A5\uB41C \uBC88\uC5ED\uC744 \uC11C\uBC84\uC5D0\uC11C \uBD88\uB7EC\uC624\uB294 \uC911...");
      try {
        const [translations, excluded] = await Promise.all([
          fetchTranslationsForUrl(url),
          fetchExclusionsForUrl(url)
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
          logToSidebar(`\uC11C\uBC84\uC5D0\uC11C ${translations.length}\uAC1C\uC758 \uC800\uC7A5\uB41C \uBC88\uC5ED\uC744 \uBD88\uB7EC\uC654\uC2B5\uB2C8\uB2E4.`);
        } else {
          logToSidebar("\uC11C\uBC84\uC5D0 \uC800\uC7A5\uB41C \uAE30\uC874 \uBC88\uC5ED\uC774 \uC5C6\uC2B5\uB2C8\uB2E4.");
        }
        return translations;
      } catch (e) {
        console.error("[ensureTranslationsLoaded] \uBC88\uC5ED \uB85C\uB4DC \uC2E4\uD328:", e);
        logToSidebar(`\uC800\uC7A5\uB41C \uBC88\uC5ED \uB85C\uB4DC \uC2E4\uD328: ${e.message}`, "log-error");
        return null;
      }
    })();
    return state.translationsLoadedPromise;
  }
  function isExcludedByOriginalText(cleanedText) {
    if (!cleanedText) return false;
    if (state.exclusionSet.has(cleanedText)) return true;
    if (cleanedText.includes("\uFF5C") || cleanedText.includes("\u300A")) {
      const stripped = stripRubyPipeSyntax(cleanedText);
      if (state.exclusionSet.has(stripped.withParens) || state.exclusionSet.has(stripped.baseOnly)) {
        return true;
      }
    }
    return false;
  }
  function captureLightweightDomSnapshot() {
    if (typeof document === "undefined") return { html: null, hasRubyOrImages: false };
    const container = document.querySelector(
      ".p-novel__body, #novel_honbun, .widget-episodeBody, #episode_content, #honbun, #novelBoby, #novelBody, .novel-body, .p-novel-episode__text, article, main, .content"
    );
    if (!container) return { html: null, hasRubyOrImages: false };
    const clone = container.cloneNode(true);
    clone.querySelectorAll("p[id]").forEach((pEl) => {
      const origEl = document.getElementById(pEl.id);
      if (origEl?.dataset?.lanovelOriginalHtml) {
        pEl.innerHTML = origEl.dataset.lanovelOriginalHtml;
      }
    });
    const hasRuby = !!clone.querySelector("ruby");
    const hasImages = !!clone.querySelector("img");
    if (!hasRuby && !hasImages) {
      return { html: null, hasRubyOrImages: false };
    }
    const serialized = clone.outerHTML;
    return {
      html: serialized.length <= 35e4 ? serialized : null,
      hasRubyOrImages: true
    };
  }
  async function hasUntranslatedParagraphs() {
    const allParagraphs = getTargetParagraphs();
    const validParagraphs = [];
    allParagraphs.forEach((p) => {
      if (!p || p.id === "tagCount" || /^(la|lp)\d+$/i.test(p.id)) return;
      const text = extractParagraphTextWithRuby(p);
      if (text) {
        validParagraphs.push({ element: p, text, pid: p.id });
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
      !cachedVerify && state.enableRealtimeDecisions && sepAnalysis.topSeparator && sepAnalysis.topSeparator.index > 0 && isSymbolOnlySeparator(sepAnalysis.topSeparator.sep)
    );
    const hasUnverifiedBottomSymbol = Boolean(
      !cachedVerify && state.enableRealtimeDecisions && sepAnalysis.bottomSeparator && sepAnalysis.bottomSeparator.index < validParagraphs.length - 1 && isSymbolOnlySeparator(sepAnalysis.bottomSeparator.sep)
    );
    const unverifiedTopPid = hasUnverifiedTopSymbol ? sepAnalysis.topSeparator?.pid : null;
    const unverifiedBottomPid = hasUnverifiedBottomSymbol ? sepAnalysis.bottomSeparator?.pid : null;
    let bracketDepth = 0;
    let consecutiveBracketLines = 0;
    for (const item of validParagraphs) {
      if (!hasUnverifiedTopSymbol && sepAnalysis.prefacePids.has(item.pid)) continue;
      if (!hasUnverifiedBottomSymbol && sepAnalysis.afterwordPids.has(item.pid)) continue;
      if (sepAnalysis.separatorPids.has(item.pid) && item.pid !== unverifiedTopPid && item.pid !== unverifiedBottomPid) {
        continue;
      }
      const cleanedText = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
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
  async function saveAllTranslations(itemsToSave) {
    const validItems = itemsToSave.filter((item) => item.translated && item.translated.trim());
    if (validItems.length === 0) return;
    const url = getCleanUrl();
    const scraper = getScraper();
    const title = scraper.extractEpisodeTitle() || document.title;
    const records = validItems.map((item) => ({
      url,
      pid: item.id || item.pid,
      original: item.original,
      translated: item.translated,
      timestamp: Math.floor(Date.now() / 1e3),
      folderName: null,
      title
    }));
    try {
      const response = await serverFetch("http://127.0.0.1:8001/translations/upsert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(records)
      });
      if (!response.ok) {
        throw new Error(`Server returned status ${response.status}`);
      }
      logToSidebar(`${records.length}\uAC1C\uC758 \uBC88\uC5ED\uC744 \uC11C\uBC84\uC5D0 \uC800\uC7A5\uD588\uC2B5\uB2C8\uB2E4.`);
    } catch (error) {
      console.error("Error saving all translations to server:", error);
      logToSidebar(`\uC11C\uBC84\uC5D0 \uC77C\uAD04 \uC800\uC7A5 \uC2E4\uD328: ${error.message}`, "log-error");
    }
  }
  function startFullRetranslation() {
    logToSidebar("\uBC88\uC5ED\uC744 \uCC98\uC74C\uBD80\uD130 \uB2E4\uC2DC \uC2DC\uC791\uD569\uB2C8\uB2E4.");
    state.turboAbortedOnLoad = false;
    const tableBody = document.getElementById("translation-table-body");
    if (tableBody) tableBody.innerHTML = "";
    state.translationCache.clear();
    state.userDeletedTranslationPids.clear();
    state.translationsLoadedPromise = null;
    state.hasScannedForPTags = false;
    translateAllPTags(true);
    showSidebar();
  }
  async function translateAllPTags(isRetranslation = false) {
    if (isRetranslation) {
      isNonStorySkipNavigating = false;
      state.turboAbortedOnLoad = false;
    }
    if (isTranslatingInProgress || !isRetranslation && isNonStorySkipNavigating) {
      console.log("[translateAllPTags] \uC774\uBBF8 \uBC88\uC5ED \uB610\uB294 \uACF5\uC9C0 \uC2A4\uD0B5 \uC774\uB3D9\uC774 \uC9C4\uD589 \uC911\uC774\uBBC0\uB85C \uC911\uBCF5 \uC2E4\uD589\uC744 \uCC28\uB2E8\uD569\uB2C8\uB2E4.");
      return;
    }
    if (state.turboAbortedOnLoad) {
      console.log("[translateAllPTags] \uCF8C\uC18D\uBAA8\uB4DC \uC815\uAC01 \uB3C4\uB2EC\uB85C \uBC88\uC5ED\uC774 \uCC28\uB2E8\uB418\uC5C8\uC2B5\uB2C8\uB2E4.");
      return;
    }
    isTranslatingInProgress = true;
    state.hasScannedForPTags = true;
    state.isTranslationCancelled = false;
    state.isAfterLastChunk = false;
    state.notifyInflightStart();
    const stopBtn = document.getElementById("stop-translation-btn");
    if (stopBtn) stopBtn.style.display = "inline-block";
    const retryBtn = document.getElementById("retry-translation-btn");
    if (retryBtn) retryBtn.style.display = "none";
    try {
      if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
        await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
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
        } catch (_) {
        }
      }
      const prepScraper = getScraper();
      if (prepScraper.prepareContent) {
        prepScraper.prepareContent();
      }
      const domSnap = captureLightweightDomSnapshot();
      const allParagraphs = getTargetParagraphs();
      const validParagraphs = [];
      allParagraphs.forEach((p) => {
        if (!p || p.id === "tagCount" || /^(la|lp)\d+$/i.test(p.id)) return;
        const text = extractParagraphTextWithRuby(p);
        if (text) {
          validParagraphs.push({ element: p, text, pid: p.id });
        }
      });
      let sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
      const preUrl = getCleanUrl();
      const initialSig = buildSeparatorCacheSignature(
        state.activeSeparators,
        sepAnalysis.topSeparator,
        sepAnalysis.bottomSeparator
      );
      const cachedVerify = !isRetranslation && initialSig ? await loadCachedSeparatorVerification(preUrl, initialSig) : null;
      if (cachedVerify) {
        const { releasedTop, releasedBottom } = applySeparatorVerification(sepAnalysis, cachedVerify);
        if (releasedTop) {
          logToSidebar(
            `\u{1F916} [AI \uAD6C\uBD84\uC120 \uAC80\uC99D \uCE90\uC2DC] \uC0C1\uB2E8 \uAD6C\uBD84\uC120 \uC774\uC804 \uAD6C\uAC04\uC774 \uBCF8\uBB38\uC73C\uB85C \uD655\uC778\uB418\uC5B4 \uBC88\uC5ED\uC5D0 \uD3EC\uD568\uD569\uB2C8\uB2E4.`
          );
        }
        if (releasedBottom) {
          logToSidebar(
            `\u{1F916} [AI \uAD6C\uBD84\uC120 \uAC80\uC99D \uCE90\uC2DC] \uD558\uB2E8 \uAD6C\uBD84\uC120 \uC774\uD6C4 \uAD6C\uAC04\uC774 \uBCF8\uBB38(\uC7A5\uBA74 \uC804\uD658)\uC73C\uB85C \uD655\uC778\uB418\uC5B4 \uBC88\uC5ED\uC5D0 \uD3EC\uD568\uD569\uB2C8\uB2E4.`
          );
        }
      }
      const isItemPendingToTranslate = (item) => {
        const cleaned = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
        const cached = state.translationCache.get(item.pid);
        if (cached && cached.translated && cached.translated.trim()) return false;
        if (isExcludedByOriginalText(cleaned)) return false;
        return isTranslatableText(cleaned, false);
      };
      const hasPendingToTranslate = validParagraphs.some((item) => {
        if (sepAnalysis.prefacePids.has(item.pid) || sepAnalysis.afterwordPids.has(item.pid) || sepAnalysis.separatorPids.has(item.pid)) {
          return false;
        }
        return isItemPendingToTranslate(item);
      });
      const needTopVerify = Boolean(
        !cachedVerify && state.enableRealtimeDecisions && sepAnalysis.topSeparator && sepAnalysis.topSeparator.index > 0
      );
      const needBottomVerify = Boolean(
        !cachedVerify && state.enableRealtimeDecisions && sepAnalysis.bottomSeparator && sepAnalysis.bottomSeparator.index < validParagraphs.length - 1
      );
      const needSepVerify = needTopVerify || needBottomVerify;
      const hasUnverifiedSepPending = Boolean(
        needSepVerify && validParagraphs.some((item) => {
          const inTopCandidate = needTopVerify && (sepAnalysis.prefacePids.has(item.pid) || sepAnalysis.topSeparator?.pid === item.pid);
          const inBotCandidate = needBottomVerify && (sepAnalysis.afterwordPids.has(item.pid) || sepAnalysis.bottomSeparator?.pid === item.pid);
          if (!inTopCandidate && !inBotCandidate) return false;
          return isItemPendingToTranslate(item);
        })
      );
      const shouldRunFullPrecheck = !isRetranslation && state.enableRealtimeDecisions && (hasPendingToTranslate || hasUnverifiedSepPending);
      const shouldRunVerifyOnlyPrecheck = isRetranslation && state.enableRealtimeDecisions && needSepVerify;
      const realtimeExcludedPids = /* @__PURE__ */ new Set();
      if (shouldRunFullPrecheck || shouldRunVerifyOnlyPrecheck) {
        try {
          const epTitleForPre = prepScraper.extractEpisodeTitle() || document.title || "";
          const preController = new AbortController();
          const preTimer = setTimeout(() => preController.abort(), 14e3);
          const preResp = await serverFetch("http://127.0.0.1:8001/api/decisions/realtime/precheck", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            signal: preController.signal,
            body: JSON.stringify({
              url: preUrl,
              novel_title: state.currentNovelTitle || "",
              episode_title: epTitleForPre,
              paragraphs: validParagraphs.map((v) => ({ pid: v.pid, text: v.text })),
              has_saved_separators: (state.separatorConfig?.customSeparators?.length || 0) > 0,
              top_sep_matched: Boolean(sepAnalysis.topSeparator),
              bottom_sep_matched: Boolean(sepAnalysis.bottomSeparator),
              enable_separator_detect: shouldRunFullPrecheck,
              enable_skip_non_story: shouldRunFullPrecheck && !!state.enableSkipNonStoryEpisode,
              enable_inline_noise_filter: shouldRunFullPrecheck,
              enable_separator_verify: needSepVerify,
              matched_top_sep: needTopVerify && sepAnalysis.topSeparator?.pid ? {
                pid: sepAnalysis.topSeparator.pid,
                sep: sepAnalysis.topSeparator.sep,
                index: sepAnalysis.topSeparator.index,
                is_symbol_only: isSymbolOnlySeparator(sepAnalysis.topSeparator.sep)
              } : null,
              matched_bottom_sep: needBottomVerify && sepAnalysis.bottomSeparator?.pid ? {
                pid: sepAnalysis.bottomSeparator.pid,
                sep: sepAnalysis.bottomSeparator.sep,
                index: sepAnalysis.bottomSeparator.index,
                is_symbol_only: isSymbolOnlySeparator(sepAnalysis.bottomSeparator.sep)
              } : null
            })
          });
          clearTimeout(preTimer);
          if (preResp.ok) {
            const pre = await preResp.json();
            if (shouldRunFullPrecheck) {
              if (pre.skip_episode) {
                const pct = Math.round((pre.skip_confidence || 0) * 100);
                logToSidebar(
                  `\u23ED\uFE0F [AI \uC0AC\uC804 \uD310\uBCC4 B-8] ${pre.skip_reason || "\uBE44\uBCF8\uBB38 \uACF5\uC9C0 \uD68C\uCC28"} (${pct}%) \u2192 500 RPD \uC0AC\uC6A9 \uC5C6\uC774 \uAC74\uB108\uB701\uB2C8\uB2E4.`
                );
                showLanovelHud("\uBE44\uBCF8\uBB38 \uACF5\uC9C0 \uD68C\uCC28 \uAC10\uC9C0 \u2014 \uBC88\uC5ED \uC2A4\uD0B5 (500 RPD \uBCF4\uD638)", "\u23ED\uFE0F", 2800);
                if (onNonStoryEpisodeSkipped(pre.skip_reason || "\uACF5\uC9C0/\uD64D\uBCF4 \uD68C\uCC28")) {
                  isNonStorySkipNavigating = true;
                  return;
                }
                if (!shouldAutoAdvanceOnNonStorySkip(state.isReviewMode(), state.isTranslationCancelled)) {
                  logToSidebar("\u{1F514} [\uAC80\uC218/\uC911\uC9C0 \uC0C1\uD0DC] \uACF5\uC9C0 \uD654 \uC2A4\uD0B5 \uD6C4 \uC790\uB3D9 \uB2E4\uC74C \uD654 \uC774\uB3D9\uC744 \uC0DD\uB7B5\uD569\uB2C8\uB2E4.");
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
                  sessionStorage.setItem("lanovel_auto_translate_next", "1");
                  logToSidebar(`\u23ED\uFE0F \uB2E4\uC74C \uD398\uC774\uC9C0\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4: ${nextLink.href}`);
                  setTimeout(() => {
                    if (!state.isTranslationCancelled) {
                      window.location.href = nextLink.href;
                    } else {
                      isNonStorySkipNavigating = false;
                    }
                  }, 1200);
                } else {
                  logToSidebar("\uB2E4\uC74C \uD398\uC774\uC9C0 \uBC84\uD2BC\uC744 \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4. (\uACF5\uC9C0 \uC2A4\uD0B5 \uD6C4 \uC5F0\uC18D \uBC88\uC5ED \uC885\uB8CC)");
                  reportNovelFinished("\uB9C8\uC9C0\uB9C9 \uD654 (\uACF5\uC9C0 \uC2A4\uD0B5)");
                }
                return;
              }
              if (Array.isArray(pre.detected_separators) && pre.detected_separators.length > 0) {
                const newlyAdded = [];
                for (const s of pre.detected_separators) {
                  if (s && !state.activeSeparators.includes(s)) {
                    state.activeSeparators.push(s);
                    newlyAdded.push(s);
                  }
                }
                if (newlyAdded.length > 0) {
                  if (state.separatorConfig) {
                    state.separatorConfig.customSeparators = [
                      ...state.separatorConfig.customSeparators || [],
                      ...newlyAdded.filter((s) => !state.separatorConfig.customSeparators.includes(s))
                    ];
                    state.separatorConfig.effectiveSeparators = [...state.activeSeparators];
                  }
                  sepAnalysis = analyzeSeparatorSections(validParagraphs, state.activeSeparators);
                  logToSidebar(`\u{1F6E1}\uFE0F [AI \uAD6C\uBD84\uC120 \uAC10\uC9C0 #1] \uC0C8 \uAD6C\uBD84\uC120 \uC790\uB3D9 \uC800\uC7A5\xB7\uC801\uC6A9: ${newlyAdded.join(", ")}`);
                }
              }
            }
            if (!pre.skipped_precheck && (pre.verified_top_sep || pre.verified_bottom_sep)) {
              const verification = {
                top: pre.verified_top_sep || null,
                bottom: pre.verified_bottom_sep || null
              };
              const { releasedTop, releasedBottom } = applySeparatorVerification(sepAnalysis, verification);
              if (initialSig) {
                await saveCachedSeparatorVerification(preUrl, initialSig, verification);
              }
              if (releasedTop) {
                logToSidebar(
                  `\u{1F916} [AI \uAD6C\uBD84\uC120 \uAC80\uC99D] '${verification.top?.sep || ""}' \uC774\uC804 \uC0C1\uB2E8 \uAD6C\uAC04\uC774 \uBCF8\uBB38(\uD504\uB864\uB85C\uADF8)\uC73C\uB85C \uD310\uBCC4\uB418\uC5B4 \uBC88\uC5ED\uC5D0 \uD3EC\uD568\uD569\uB2C8\uB2E4.`
                );
              }
              if (releasedBottom) {
                logToSidebar(
                  `\u{1F916} [AI \uAD6C\uBD84\uC120 \uAC80\uC99D] '${verification.bottom?.sep || ""}' \uC774\uD6C4 \uD558\uB2E8 \uAD6C\uAC04\uC774 \uBCF8\uBB38(\uC7A5\uBA74 \uC804\uD658)\uC73C\uB85C \uD310\uBCC4\uB418\uC5B4 \uBC88\uC5ED\uC5D0 \uD3EC\uD568\uD569\uB2C8\uB2E4.`
                );
              }
            }
            if (shouldRunFullPrecheck) {
              if (Array.isArray(pre.preface_pids)) {
                pre.preface_pids.forEach((pid) => sepAnalysis.prefacePids.add(String(pid)));
              }
              if (Array.isArray(pre.afterword_pids)) {
                pre.afterword_pids.forEach((pid) => sepAnalysis.afterwordPids.add(String(pid)));
              }
              if (Array.isArray(pre.separator_pids)) {
                pre.separator_pids.forEach((pid) => sepAnalysis.separatorPids.add(String(pid)));
              }
              if (Array.isArray(pre.excluded_pids) && pre.excluded_pids.length > 0) {
                pre.excluded_pids.forEach((pid) => realtimeExcludedPids.add(String(pid)));
                logToSidebar(
                  `\u{1F9F9} [AI \uC7A1\uBB38\uB2E8 \uC81C\uC678 B-9] \uACF5\uC9C0\xB7\uD64D\uBCF4\xB7\uB9C1\uD06C ${pre.excluded_pids.length}\uAC1C \uBB38\uB2E8\uC744 \uBC88\uC5ED\uC5D0\uC11C \uC81C\uC678\uD569\uB2C8\uB2E4.`
                );
              }
            }
          }
        } catch (preErr) {
          console.warn("[LANOVEL] \uC2E4\uC2DC\uAC04 AI \uC0AC\uC804 \uAC80\uC218 \uC2E4\uD328(\uC77C\uBC18 \uBC88\uC5ED\uC73C\uB85C \uC989\uC2DC \uD3F4\uBC31):", preErr);
        }
      }
      if (sepAnalysis.topSeparator) {
        logToSidebar(
          `[\uC0C1\uB2E8 \uAD6C\uBD84\uC120 \uAC10\uC9C0] '${sepAnalysis.topSeparator.sep}' \uC774\uC804 \uC7A1\uAE00 ${sepAnalysis.prefacePids.size}\uAC1C \uBB38\uB2E8(\uAD6C\uBD84\uC120 \uD3EC\uD568)\uC744 \uBC88\uC5ED\uC5D0\uC11C \uC790\uB3D9 \uC81C\uC678\uD569\uB2C8\uB2E4.`
        );
      }
      if (sepAnalysis.bottomSeparator) {
        logToSidebar(
          `[\uD558\uB2E8 \uAD6C\uBD84\uC120 \uAC10\uC9C0] '${sepAnalysis.bottomSeparator.sep}' \uC774\uD6C4 \uD6C4\uAE30 ${sepAnalysis.afterwordPids.size}\uAC1C \uBB38\uB2E8(\uAD6C\uBD84\uC120 \uD3EC\uD568)\uC744 \uBC88\uC5ED\uC5D0\uC11C \uC790\uB3D9 \uC81C\uC678\uD569\uB2C8\uB2E4.`
        );
      }
      const textsToTranslate = [];
      const instantPunctuationItems = [];
      let bracketDepth = 0;
      let consecutiveBracketLines = 0;
      validParagraphs.forEach((item) => {
        if (sepAnalysis.prefacePids.has(item.pid)) return;
        if (sepAnalysis.afterwordPids.has(item.pid)) return;
        if (sepAnalysis.separatorPids.has(item.pid)) return;
        if (realtimeExcludedPids.has(item.pid)) return;
        const cleanedText = item.text.replace(/([あアいイうウえエおオ])\1{2,}/g, "$1\u30FC");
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
      if (instantPunctuationItems.length > 0) {
        instantPunctuationItems.forEach((item) => {
          state.userDeletedTranslationPids.delete(String(item.id));
          state.translationCache.set(item.id, { pid: item.id, original: item.original, translated: item.translated });
          addEntryToSidebar({ pid: item.id, original: item.original, translated: item.translated });
        });
        updateSidebarWithTranslations(instantPunctuationItems);
        if (state.isPageApplied) {
          applyTranslationsToPage(instantPunctuationItems, false);
        }
        await saveAllTranslations(instantPunctuationItems);
        logToSidebar(`[\uC989\uC2DC \uB300\uC785] \uC21C\uC218 \uAE30\uD638/\uC218\uC2DD \uBB38\uC7A5 ${instantPunctuationItems.length}\uAC1C\uB97C API \uD638\uCD9C \uC5C6\uC774 \uC989\uC2DC \uC801\uC6A9\uD588\uC2B5\uB2C8\uB2E4.`);
      }
      if (textsToTranslate.length === 0) {
        if (instantPunctuationItems.length > 0) {
          sortSidebar(allParagraphs.map((p) => p.id));
          logToSidebar("\uBAA8\uB4E0 \uBC88\uC5ED \uC791\uC5C5\uC774 \uC644\uB8CC\uB418\uC5C8\uC2B5\uB2C8\uB2E4. (\uC21C\uC218 \uBB38\uC7A5\uBD80\uD638 \uC989\uC2DC \uB300\uC785 \uC644\uB8CC)");
          showLanovelHud(`\uAE30\uD638/\uBB38\uC7A5\uBD80\uD638 ${instantPunctuationItems.length}\uBB38\uC7A5 \uC989\uC2DC \uC801\uC6A9 \uC644\uB8CC`, "\u26A1", 2500);
          onNothingToTranslate(validParagraphs.length);
        } else {
          sortSidebar(allParagraphs.map((p) => p.id));
          logToSidebar("\uBC88\uC5ED\uD560 \uC0C8\uB85C\uC6B4 \uB0B4\uC6A9\uC774 \uC5C6\uC2B5\uB2C8\uB2E4.");
          showLanovelHud("\uBC88\uC5ED\uD560 \uC0C8\uB85C\uC6B4 \uBB38\uC7A5\uC774 \uC5C6\uC2B5\uB2C8\uB2E4 (\uC774\uBBF8 \uBC88\uC5ED \uC644\uB8CC\uB428)", "\u2705", 2500);
          onNothingToTranslate(validParagraphs.length);
        }
        if (stopBtn) stopBtn.style.display = "none";
        if (retryBtn) retryBtn.style.display = "inline-block";
        return;
      }
      const sepCount = state.activeSeparators ? state.activeSeparators.length : 0;
      const sepPreview = sepCount > 0 ? state.activeSeparators.slice(0, 3).join(", ") + (sepCount > 3 ? ` \uC678 ${sepCount - 3}\uAC1C` : "") : "\uC5C6\uC74C";
      const modelDesc = isRetranslation ? "\uACE0\uC131\uB2A5 \uBAA8\uB378(Gemini 3.0 Flash)" : "\uAE30\uBCF8 \uC5D4\uC9C4";
      const turboDesc = state.isTurboMode ? " \u26A1\uCF8C\uC18D\uBAA8\uB4DC" : "";
      const chunks = createBudgetChunks(textsToTranslate, CHUNK_BUDGET_CHARACTERS, CHUNK_BUDGET_MAX_ITEMS, {
        isRetranslation
      });
      const totalChars = textsToTranslate.reduce((sum, item) => sum + (item.text ? item.text.length : 0), 0);
      logToSidebar(
        `[\uC18C\uC124: ${state.currentNovelTitle || "\uAE30\uBCF8"}] \uCD1D ${textsToTranslate.length}\uAC1C \uBB38\uC7A5(\uC57D ${totalChars.toLocaleString()}\uC790) \uAE00\uC790 \uC218\xB7\uD1A0\uD070 \uC608\uC0B0 \uAE30\uBC18 ${chunks.length}\uAC1C \uCD5C\uC801 \uBB36\uC74C\uC73C\uB85C \uBC88\uC5ED\uC744 \uC2DC\uC791\uD569\uB2C8\uB2E4. (${modelDesc}${turboDesc}, \uAD6C\uBD84\uC120: ${sepPreview})`
      );
      showLanovelProgressHud({
        title: state.isTurboMode ? "\uBC88\uC5ED \uC2DC\uC791 (\u26A1\uCF8C\uC18D)" : "\uBC88\uC5ED \uC2DC\uC791",
        current: 0,
        total: textsToTranslate.length,
        chunkIndex: 0,
        chunkTotal: chunks.length,
        icon: "\u26A1",
        subtext: `\uCD1D ${textsToTranslate.length}\uBB38\uC7A5 (${chunks.length}\uAC1C \uBB36\uC74C, \uC57D ${totalChars.toLocaleString()}\uC790)`
      });
      addPlaceholderRows(textsToTranslate);
      sortSidebarDescending(allParagraphs.map((p) => p.id));
      async function pauseTranslationForManualResume(targetItems, chunkSize, isCurrentChunkLast, logMessage, hudMessage) {
        targetItems.forEach((item) => {
          const row = document.querySelector(`tr[data-pid="${item.id}"]`);
          if (row) {
            const cell = row.querySelector(".translated-text");
            if (cell && cell.textContent?.includes("\uBC88\uC5ED \uC911")) {
              cell.textContent = "";
            }
          }
        });
        state.retryDelayUntil = 0;
        if (logMessage) {
          logToSidebar(logMessage, "log-error");
        }
        if (hudMessage) {
          showLanovelHud(hudMessage, "\u23F8\uFE0F", 4e3);
        }
        if (stopBtn) stopBtn.style.display = "none";
        const resumeBtn = document.getElementById("resume-translation-btn");
        if (resumeBtn) resumeBtn.style.display = "inline-block";
        logToSidebar("\uBC88\uC5ED\uC774 \uC77C\uC2DC \uC911\uC9C0\uB418\uC5C8\uC2B5\uB2C8\uB2E4. \uC7AC\uAC1C \uBC84\uD2BC(\u25B6\uFE0F)\uC744 \uB20C\uB7EC\uC8FC\uC138\uC694.");
        await new Promise((resolve) => {
          state.resolveResume = resolve;
          state.broadcastStatus();
        });
        return await translateChunk(targetItems, chunkSize, isCurrentChunkLast);
      }
      async function translateChunk(items, chunkSize, isCurrentChunkLast = false) {
        if (state.isTranslationCancelled) return;
        const activeItems = items.filter((item) => !state.isPidExcluded(item.id, item.text));
        if (activeItems.length === 0) {
          logToSidebar(`[\uC2E4\uC2DC\uAC04 \uC81C\uC678] \uBB36\uC74C\uC758 \uBAA8\uB4E0 \uBB38\uB2E8(${items.length}\uAC1C)\uC774 \uBC88\uC5ED \uC81C\uC678\uB418\uC5B4 Gemini API \uD638\uCD9C\uC744 \uAC74\uB108\uB701\uB2C8\uB2E4.`);
          if (isCurrentChunkLast) {
            state.isAfterLastChunk = true;
          }
          return;
        }
        if (activeItems.length < items.length) {
          logToSidebar(
            `[\uC2E4\uC2DC\uAC04 \uC81C\uC678] \uBB36\uC74C \uB0B4 ${items.length - activeItems.length}\uAC1C \uC81C\uC678 \uBB38\uB2E8\uC744 \uBC30\uC81C\uD558\uACE0 ${activeItems.length}\uBB38\uC7A5\uB9CC \uBC88\uC5ED\uD569\uB2C8\uB2E4.`
          );
        }
        items = activeItems;
        for (let attempt = 0; attempt < MAX_COMMUNICATION_RETRIES; attempt++) {
          try {
            const shouldUseHdTrans = state.isAfterLastChunk;
            if (shouldUseHdTrans) {
              logToSidebar(
                `\u26A1 [hdTrans \uC624\uD504\uB77C\uC778 \uBC88\uC5ED] \uB9C8\uC9C0\uB9C9 \uBC88\uC5ED \uAFB8\uB7EC\uBBF8 \uC774\uD6C4 \uC694\uCCAD(${items.length}\uBB38\uC7A5)\uC744 \uB85C\uCEEC hdTrans\uB85C \uBC88\uC5ED\uD569\uB2C8\uB2E4. (API \uCFFC\uD130 \uC18C\uBAA8 0\uD68C)`,
                "info"
              );
            }
            const response = await chrome.runtime.sendMessage({
              action: "batchTranslate",
              items,
              isRetranslation,
              forceHdtrans: shouldUseHdTrans
            });
            if (state.isTranslationCancelled) return;
            if (chrome.runtime.lastError) {
              throw new Error(chrome.runtime.lastError.message);
            }
            if (response && response.error) {
              if (response.error.includes("\uCD08\uAE30\uD654 \uC2DC\uAC04") || response.error.includes("\uC790\uB3D9 \uBC88\uC5ED\uC744 \uC911\uC9C0")) {
                await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
                return;
              }
              throw createResponseError(response.error, response.status);
            }
            if (response && response.notification) {
              logToSidebar(response.notification, "log-error");
              if (response.stop) {
                if (response.isQuotaResetStop || response.isServerOffline) {
                  await abortTurboMode(response.isServerOffline ? "\uC11C\uBC84 \uC624\uD504\uB77C\uC778" : "\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
                  return;
                }
                return await pauseTranslationForManualResume(items, chunkSize, isCurrentChunkLast);
              }
              return;
            }
            if (response && response.rpm_status) {
              state.lastServerRpmStatus = response.rpm_status;
              if (response.rpm_status.zone === "red") {
                logToSidebar(`\u{1F6E1}\uFE0F [\uC11C\uBC84 RPM \uACFC\uC5F4 \uBC29\uC5B4] \uC11C\uBC84 \uC2AC\uB77C\uC774\uB529 RPM(${response.rpm_status.current_rpm}\uD68C) \uACFC\uC5F4 \uAD6C\uAC04. \uCFE8\uB2E4\uC6B4\uC774 \uC790\uB3D9 \uC5F0\uACC4\uB429\uB2C8\uB2E4.`);
              } else if (response.rpm_status.zone === "yellow") {
                logToSidebar(`\u26A1 [\uC11C\uBC84 RPM \uC8FC\uC758] \uC11C\uBC84 \uC2AC\uB77C\uC774\uB529 RPM(${response.rpm_status.current_rpm}\uD68C) \uC8FC\uC758 \uAD6C\uAC04. \uC548\uC804 \uC9C0\uC5F0\uC744 \uC720\uC9C0\uD569\uB2C8\uB2E4.`);
              }
            }
            if (response && response.translations) {
              if (isCurrentChunkLast) {
                state.isAfterLastChunk = true;
              }
              response.translations = response.translations.filter(
                (t) => !state.isPidExcluded(String(t.id), t.original)
              );
              const censoredItems = response.translations.filter(
                (t) => t.censored || t.translated && t.translated.includes("[\uAC80\uC5F4\uB85C \uC778\uD574 \uBC88\uC5ED \uC0DD\uB7B5]")
              );
              if (censoredItems.length > 0) {
                censoredItems.forEach((item) => {
                  const preview = item.original ? item.original.length > 25 ? item.original.slice(0, 25) + "..." : item.original : "";
                  logToSidebar(`\u26A0\uFE0F [\uAC80\uC5F4 \uAC10\uC9C0] \uBB38\uC7A5(ID: ${item.id}) \uBC88\uC5ED\uC774 \uAC80\uC5F4\uB85C \uC778\uD574 \uC0DD\uB7B5\uB418\uC5C8\uC2B5\uB2C8\uB2E4. (\uC6D0\uBB38: ${preview})`, "log-error");
                });
              }
              const verbatimItems = response.translations.filter(
                (t) => Boolean(t.verbatim) || t.translated && checkIsVerbatimOrParaphrased(t.original, t.translated)
              );
              if (verbatimItems.length > 0) {
                verbatimItems.forEach((item) => {
                  const preview = item.original ? item.original.length > 25 ? item.original.slice(0, 25) + "..." : item.original : "";
                  logToSidebar(
                    `\u26A0\uFE0F [\uC6D0\uBB38 \uBCF5\uC81C\xB7\uBCC0\uD615 \uAC10\uC9C0] \uBB38\uC7A5(ID: ${item.id})\uC774 \uC6D0\uBB38\uACFC \uB3D9\uC77C/\uBCC0\uD615\uB418\uC5B4 \uC790\uB3D9 \uC0AD\uC81C \uBC0F \uD734\uC9C0\uD1B5\uC73C\uB85C \uC774\uC804\uB418\uC5C8\uC2B5\uB2C8\uB2E4. (\uC6D0\uBB38: ${preview})`,
                    "log-error"
                  );
                  state.translationCache.delete(item.id);
                  if (state.isPageApplied) {
                    const pTag = document.getElementById(item.id);
                    if (pTag && pTag.dataset.lanovelOriginalHtml) {
                      pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
                      pTag.classList.remove("lanovel-applied-text");
                      pTag.removeAttribute("style");
                      if (pTag.dataset.lanovelOriginalStyle) {
                        pTag.setAttribute("style", pTag.dataset.lanovelOriginalStyle);
                      }
                    }
                  }
                  const row = document.querySelector(`tr[data-pid="${item.id}"]`);
                  if (row) {
                    const cell = row.querySelector(".translated-text");
                    if (cell) {
                      cell.textContent = "";
                      cell.setAttribute("contenteditable", "true");
                    }
                    const saveBtnEl = row.querySelector(".save-btn");
                    if (saveBtnEl) saveBtnEl.disabled = false;
                    const retransBtnEl = row.querySelector(".retranslate-row-btn");
                    if (retransBtnEl) retransBtnEl.disabled = false;
                  }
                  if (state.reviewTargetPids && state.reviewTargetPids.has(item.id)) {
                    updateReviewCardTranslation(item.id, "\uBC88\uC5ED: (\uC6D0\uBB38 \uBCF5\uC81C\xB7\uBCC0\uD615 \uAC10\uC9C0\uB418\uC5B4 \uC790\uB3D9 \uC0AD\uC81C\uB428)", true);
                  }
                });
                updateApplyButtonUI(state.isPageApplied);
              }
              const verbatimIdSet = new Set(verbatimItems.map((v) => String(v.id)));
              const successes = response.translations.filter(
                (t) => !verbatimIdSet.has(String(t.id)) && t.translated !== null && !t.translated.includes("\uBC88\uC5ED \uC2E4\uD328")
              );
              const failures = response.translations.filter(
                (t) => !verbatimIdSet.has(String(t.id)) && (t.translated === null || t.translated.includes("\uBC88\uC5ED \uC2E4\uD328"))
              );
              if (successes.length > 0) {
                updateSidebarWithTranslations(successes);
                successes.forEach((s) => {
                  state.translationCache.set(s.id, { pid: s.id, original: s.original, translated: s.translated });
                });
                if (state.isPageApplied) {
                  applyTranslationsToPage(successes, false);
                }
                await saveAllTranslations(successes);
              }
              if (failures.length > 0) {
                const failedOriginalItems = items.filter(
                  (originalItem) => failures.some((failedItem) => failedItem.id === originalItem.id)
                );
                logToSidebar(`${failedOriginalItems.length}\uAC1C \uD56D\uBAA9 \uBC88\uC5ED \uC2E4\uD328. \uB354 \uC791\uC740 \uB2E8\uC704\uB85C \uC7AC\uC2DC\uB3C4\uD569\uB2C8\uB2E4.`, "log-error");
                await handleFailure(failedOriginalItems, chunkSize);
              }
              return;
            } else {
              throw new Error("Malformed response from background script");
            }
          } catch (error) {
            if (error.message && (error.message.includes("\uCD08\uAE30\uD654 \uC2DC\uAC04") || error.message.includes("\uC790\uB3D9 \uBC88\uC5ED\uC744 \uC911\uC9C0"))) {
              await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
              return;
            }
            const decision = decideChunkRetryAction(attempt, error);
            if (decision.action === "retry") {
              const retrySec = Math.round(decision.delayMs / 1e3);
              if (decision.isOverload503) {
                logToSidebar(
                  `API \uACFC\uBD80\uD558(503) \uAC10\uC9C0. \uC11C\uBC84 \uC138\uC158 \uCD08\uAE30\uD654 \uD6C4 ${retrySec}\uCD08 \uD6C4 \uC7AC\uC2DC\uB3C4... (${decision.attempt}/${decision.maxAttempts})`,
                  "log-error"
                );
              } else {
                logToSidebar(
                  `\uD1B5\uC2E0 \uC624\uB958. ${retrySec}\uCD08 \uD6C4 \uC7AC\uC2DC\uB3C4... (${decision.attempt}/${decision.maxAttempts})`,
                  "log-error"
                );
              }
              await sleepResponsive(decision.delayMs);
              state.retryDelayUntil = 0;
              if (state.isTranslationCancelled) return;
            } else if (decision.action === "pause_503") {
              return await pauseTranslationForManualResume(
                items,
                chunkSize,
                isCurrentChunkLast,
                `\u274C API \uACFC\uBD80\uD558(503)\uAC00 ${decision.maxAttempts}\uD68C \uC5F0\uC18D \uBC1C\uC0DD\uD558\uC5EC \uC7AC\uBD84\uD560 \uC5C6\uC774 \uBC88\uC5ED\uC744 \uC77C\uC2DC \uC911\uC9C0\uD588\uC2B5\uB2C8\uB2E4.`,
                "API \uACFC\uBD80\uD558(503) \uC9C0\uC18D\uC73C\uB85C \uC77C\uC2DC \uC911\uC9C0\uB428"
              );
            } else {
              state.retryDelayUntil = 0;
              if (isCurrentChunkLast) {
                state.isAfterLastChunk = true;
              }
              logToSidebar(`${items.length}\uAC1C \uD56D\uBAA9 \uD1B5\uC2E0 \uCD5C\uC885 \uC2E4\uD328. \uB2E8\uC704\uB97C \uC904\uC5EC \uC7AC\uC2DC\uB3C4\uD569\uB2C8\uB2E4.`, "log-error");
              await handleFailure(items, chunkSize);
            }
          }
        }
      }
      async function handleFailure(failedItems, currentChunkSize) {
        if (state.isTranslationCancelled) return;
        failedItems = failedItems.filter((item) => !state.isPidExcluded(item.id, item.text));
        if (failedItems.length === 0) return;
        if (currentChunkSize > 1 && failedItems.length > 1) {
          const newChunkSize = Math.ceil(currentChunkSize / 2);
          logToSidebar(`\uBB36\uC74C \uB2E8\uC704\uB97C ${newChunkSize}\uC73C\uB85C \uC904\uC5EC \uC7AC\uC2DC\uB3C4\uD569\uB2C8\uB2E4.`);
          const subChunks = chunkArray(failedItems, newChunkSize);
          for (const [index, subChunk] of subChunks.entries()) {
            if (state.isTranslationCancelled) break;
            await translateChunk(subChunk, newChunkSize);
            if (index < subChunks.length - 1) {
              await new Promise((resolve) => setTimeout(resolve, 3e3));
            }
          }
        } else if (failedItems.length > 0) {
          for (const item of failedItems) {
            if (state.isTranslationCancelled) break;
            const sentences = item.text.split("\u3002").filter((s) => s.trim().length > 0);
            if (sentences.length > 1) {
              logToSidebar(`\uBB38\uC7A5 \uBD84\uD560 \uC7AC\uC2DC\uB3C4... (ID: ${item.id})`, "info");
              const subItems = sentences.map((sentence, idx) => ({
                id: `${item.id}-part${idx}`,
                text: sentence + "\u3002"
              }));
              try {
                const res = await chrome.runtime.sendMessage({
                  action: "batchTranslate",
                  items: subItems,
                  isRetranslation: true,
                  forceHdtrans: state.isAfterLastChunk
                });
                if (res && res.error) {
                  if (res.error.includes("\uCD08\uAE30\uD654 \uC2DC\uAC04") || res.error.includes("\uC790\uB3D9 \uBC88\uC5ED\uC744 \uC911\uC9C0")) {
                    await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
                    return;
                  }
                  if (isServiceUnavailable503Error({ status: res.status, message: res.error })) {
                    return await pauseTranslationForManualResume(
                      [item],
                      1,
                      false,
                      "\u274C \uBB38\uC7A5 \uBD84\uD560 \uC7AC\uC2DC\uB3C4 \uC911 API \uACFC\uBD80\uD558(503)\uAC00 \uBC1C\uC0DD\uD574 \uCD94\uAC00 \uBD84\uD560 \uC2DC\uB3C4\uB97C \uC911\uC9C0\uD588\uC2B5\uB2C8\uB2E4.",
                      "API \uACFC\uBD80\uD558(503) \uBC1C\uC0DD\uC73C\uB85C \uC77C\uC2DC \uC911\uC9C0\uB428"
                    );
                  }
                }
                if (res && res.notification && res.stop) {
                  if (res.isQuotaResetStop || res.isServerOffline) {
                    await abortTurboMode(res.isServerOffline ? "\uC11C\uBC84 \uC624\uD504\uB77C\uC778" : "\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
                    return;
                  }
                  return await pauseTranslationForManualResume([item], 1, false, res.notification);
                }
                if (res && res.translations) {
                  const combined = res.translations.map((t) => t.translated || "").join(" ");
                  const finalResult = { id: item.id, original: item.text, translated: combined };
                  updateSidebarWithTranslations([finalResult]);
                  await saveAllTranslations([finalResult]);
                }
              } catch (e) {
                console.error("Sentence split retry failed:", e);
              }
            }
          }
        }
      }
      const recentEpCount = await getRecentEpisodeCount(5);
      const chunkDelay = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);
      logToSidebar(
        state.isTurboMode ? recentEpCount >= 4 ? `\u26A1 [\uCF8C\uC18D\uBAA8\uB4DC] \uCD5C\uADFC \uBC88\uC5ED \uD68C\uCC28(${recentEpCount}\uD654) \uACFC\uC5F4 \uBC29\uC9C0: \uBB36\uC74C \uAC04 \uB300\uAE30 \uC2DC\uAC04\uC744 ${(chunkDelay / 1e3).toFixed(1)}\uCD08\uB85C \uC644\uCDA9\uD569\uB2C8\uB2E4.` : `\u26A1 [\uCF8C\uC18D\uBAA8\uB4DC] \uBC88\uC5ED \uBB36\uC74C \uAC04 \uB300\uAE30 \uC2DC\uAC04\uC744 ${(chunkDelay / 1e3).toFixed(1)}\uCD08\uB85C \uC124\uC815\uD569\uB2C8\uB2E4.` : `RPM \uC81C\uD55C\uC744 \uD53C\uD558\uAE30 \uC704\uD574 \uBB36\uC74C \uAC04 \uB300\uAE30 \uC2DC\uAC04\uC744 ${(chunkDelay / 1e3).toFixed(1)}\uCD08\uB85C \uC124\uC815\uD569\uB2C8\uB2E4.`
      );
      let progress = 0;
      for (const [index, chunk] of chunks.entries()) {
        if (state.isTranslationCancelled) break;
        let currentChunk = chunk;
        const isLastChunk = index === chunks.length - 1;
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
              const deferredMsg = deferred.length > 0 ? ` (\uC608\uC0B0 \uCD08\uACFC ${deferred.length}\uAC1C\uB294 \uBCF4\uC644 \uAFB8\uB7EC\uBBF8\uB85C \uC790\uB3D9 \uC774\uAD00)` : "";
              logToSidebar(
                `[\uB9C8\uC9C0\uB9C9 \uAFB8\uB7EC\uBBF8 \uD3EC\uD568] \uBC88\uC5ED \uC644\uB8CC \uD55C\uC2A4\uD15D\uC804, \uC774\uC804 \uBC88\uC5ED \uC911 \uBE48\uCE78(\uBBF8\uC644\uB8CC) \uBB38\uC7A5 ${fitted.length}\uAC1C\uB97C \uC548\uC804 \uC608\uC0B0 \uB0B4\uC5D0\uC11C \uB9C8\uC9C0\uB9C9 \uBC88\uC5ED\uAFB8\uB7EC\uBBF8\uC5D0 \uD3EC\uD568\uD569\uB2C8\uB2E4.${deferredMsg}`
              );
              fitted.forEach((item) => {
                const row = document.querySelector(`tr[data-pid="${item.id}"]`);
                if (row) {
                  const cell = row.querySelector(".translated-text");
                  if (cell) {
                    cell.textContent = "\u23F3 \uBC88\uC5ED \uC911...";
                    cell.style.color = "";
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
          `(${progress}/${textsToTranslate.length}\uBB38\uC7A5, \uBB36\uC74C ${index + 1}/${chunks.length} [\uC57D ${currentChunkChars.toLocaleString()}\uC790]) \uBC88\uC5ED \uC9C4\uD589 \uC911...${currentChunk.length > chunk.length ? ` (\uBE48\uCE78 \uBB38\uC7A5 ${currentChunk.length - chunk.length}\uAC1C \uCD94\uAC00 \uD3EC\uD568)` : ""}`
        );
        showLanovelProgressHud({
          title: state.isTurboMode ? "\uBC88\uC5ED \uC9C4\uD589 \uC911 (\u26A1\uCF8C\uC18D)" : "\uBC88\uC5ED \uC9C4\uD589 \uC911",
          current: prevProgress,
          total: textsToTranslate.length,
          chunkIndex: index + 1,
          chunkTotal: chunks.length,
          icon: "\u{1F4D6}",
          subtext: `\uBB36\uC74C ${index + 1}/${chunks.length} \uC694\uCCAD \uC911 (\uC57D ${currentChunkChars.toLocaleString()}\uC790)`
        });
        await translateChunk(currentChunk, currentChunk.length, isLastChunk);
        showLanovelProgressHud({
          title: state.isTurboMode ? "\uBC88\uC5ED \uC9C4\uD589 \uC911 (\u26A1\uCF8C\uC18D)" : "\uBC88\uC5ED \uC9C4\uD589 \uC911",
          current: Math.min(progress, textsToTranslate.length),
          total: textsToTranslate.length,
          chunkIndex: index + 1,
          chunkTotal: chunks.length,
          icon: "\u{1F4D6}",
          subtext: `${progress}/${textsToTranslate.length}\uBB38\uC7A5 \uBC88\uC5ED \uC644\uB8CC`
        });
        if (index < chunks.length - 1 && !state.isTranslationCancelled) {
          const currentDelay = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);
          let actualDelay = currentDelay;
          if (state.lastServerRpmStatus?.zone === "red") {
            actualDelay = Math.max(actualDelay, 5e3);
          } else if (state.lastServerRpmStatus?.zone === "yellow") {
            actualDelay = Math.max(actualDelay, 3e3);
          }
          const chunkDelaySec = Math.round(actualDelay / 1e3);
          logToSidebar(`${(actualDelay / 1e3).toFixed(1)}\uCD08 \uD6C4 \uB2E4\uC74C \uBB36\uC74C\uC744 \uBC88\uC5ED\uD569\uB2C8\uB2E4.${state.lastServerRpmStatus?.zone === "red" ? " (\u{1F6E1}\uFE0F \uC11C\uBC84 \uACFC\uC5F4 \uC644\uCDA9)" : ""}`);
          let cancelChunkCountdown = null;
          if (chunkDelaySec >= 2) {
            cancelChunkCountdown = startLanovelCountdownHud({
              title: state.lastServerRpmStatus?.zone === "red" ? "\uC11C\uBC84 \uACFC\uC5F4 \uBC29\uC5B4 \uB300\uAE30 \uC911" : "\uB2E4\uC74C \uBB36\uC74C \uB300\uAE30 \uC911",
              totalSeconds: chunkDelaySec,
              icon: state.lastServerRpmStatus?.zone === "red" ? "\u{1F6E1}\uFE0F" : "\u23F3",
              subtext: `\uBB36\uC74C ${index + 1}/${chunks.length} \uC644\uB8CC (${chunkDelaySec}\uCD08 \uB300\uAE30${state.lastServerRpmStatus?.zone === "red" ? ", \uC11C\uBC84 \uACFC\uC5F4 \uC644\uCDA9" : ""})`
            });
          }
          await sleepResponsive(() => {
            const base = calculateAdaptiveChunkDelay(recentEpCount, state.isTurboMode);
            if (state.lastServerRpmStatus?.zone === "red") return Math.max(base, 5e3);
            if (state.lastServerRpmStatus?.zone === "yellow") return Math.max(base, 3e3);
            return base;
          });
          if (cancelChunkCountdown) cancelChunkCountdown();
          if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
            await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
            break;
          }
        }
      }
      state.isAfterLastChunk = true;
      if (!state.isTranslationCancelled) {
        const remainingEmptyItems = getPendingEmptyItems(
          textsToTranslate,
          /* @__PURE__ */ new Set(),
          state.translationCache,
          state.userDeletedTranslationPids,
          state.exclusionSet,
          state.activeSeparators
        );
        if (remainingEmptyItems.length > 0) {
          logToSidebar(
            `[\uBCF4\uC644 \uBC88\uC5ED\uAFB8\uB7EC\uBBF8 - hdTrans] \uBC88\uC5ED \uC644\uB8CC \uC9C1\uC804, \uBBF8\uC644\uB8CC \uBE48\uCE78 \uBC88\uC5ED ${remainingEmptyItems.length}\uAC1C\uB97C hdTrans \uC624\uD504\uB77C\uC778 \uC5D4\uC9C4\uC73C\uB85C \uCD94\uAC00 \uBC88\uC5ED\uD569\uB2C8\uB2E4. (API \uCFFC\uD130 \uC18C\uBAA8 0\uD68C)`
          );
          showLanovelProgressHud({
            title: "\uBCF4\uC644 \uBC88\uC5ED \uC9C4\uD589 \uC911",
            current: textsToTranslate.length,
            total: textsToTranslate.length,
            icon: "\u23F3",
            subtext: `\uBBF8\uC644\uB8CC \uBE48\uCE78 ${remainingEmptyItems.length}\uBB38\uC7A5 \uBCF4\uC644 \uBC88\uC5ED \uC911`
          });
          remainingEmptyItems.forEach((item) => {
            const row = document.querySelector(`tr[data-pid="${item.id}"]`);
            if (row) {
              const cell = row.querySelector(".translated-text");
              if (cell) {
                cell.textContent = "\u23F3 \uBC88\uC5ED \uC911...";
                cell.style.color = "";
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
      sortSidebar(allParagraphs.map((p) => p.id));
      logToSidebar("\uBAA8\uB4E0 \uBC88\uC5ED \uC791\uC5C5\uC774 \uC644\uB8CC\uB418\uC5C8\uC2B5\uB2C8\uB2E4.");
      if (!state.isTranslationCancelled) {
        const currentUrl = getCleanUrl();
        const scraper = getScraper();
        const episodeTitle = scraper.extractEpisodeTitle() || document.title || "";
        if (!isRetranslation && !state.isReviewSession && state.enableRealtimeDecisions && textsToTranslate.length > 0) {
          try {
            void serverFetch("http://127.0.0.1:8001/api/decisions/realtime/postcheck", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({
                url: currentUrl,
                folder_name: state.currentNovelTitle || "",
                episode_title: episodeTitle,
                dom_body_html: domSnap.html,
                has_ruby_or_images: domSnap.hasRubyOrImages,
                enable_semantic_audit: true,
                enable_web_ruby_illustration: true
              })
            }).catch(() => {
            });
          } catch (_) {
          }
        }
        if (state.isReviewSession || window.location.hash.includes("lanovel_review") || state.reviewTargetPids && state.reviewTargetPids.size > 0) {
          logToSidebar("\u{1F514} [\uC54C\uB9BC \uC13C\uD130 \uAC80\uC218 \uBAA8\uB4DC] \uC7AC\uBC88\uC5ED \uAC80\uC218 \uD68C\uCC28\uC774\uBBC0\uB85C \uB2E4\uC74C \uD398\uC774\uC9C0 \uC790\uB3D9 \uB118\uAE30\uAE30\uAC00 \uBE44\uD65C\uC131\uD654\uB418\uC5C8\uC2B5\uB2C8\uB2E4.");
          return;
        }
        const batchStats = await updateAndGetBatchCount(
          currentUrl,
          logToSidebar,
          state.currentNovelTitle,
          state.turboCutoffHour
        );
        const consecutiveCount = batchStats.consecutiveCount;
        const novelTodayCount = batchStats.novelTodayCount;
        const totalTodayCount = batchStats.totalTodayCount;
        const totalTodayMsg = totalTodayCount ? ` / \uC804\uCCB4: ${totalTodayCount}\uD654` : "";
        logToSidebar(
          `[\uBC88\uC5ED \uC9C4\uD589 \uCE74\uC6B4\uD130] \uD604\uC7AC \uC18C\uC124 \uC774\uBC88 \uC5F0\uC18D: ${consecutiveCount}\uD654 \uC644\uB8CC (\uC624\uB298 \uC774 \uC18C\uC124: ${novelTodayCount}\uD654${totalTodayMsg})`
        );
        showLanovelHud(
          `\uBC88\uC5ED \uC644\uB8CC! (\uCD1D ${textsToTranslate.length}\uBB38\uC7A5 / \uC774\uBC88 \uC5F0\uC18D ${consecutiveCount}\uD654)`,
          "\u{1F389}",
          3e3
        );
        if (consecutiveCount > 0 && consecutiveCount % 10 === 0) {
          logToSidebar(`\u{1F514} [\uC54C\uB9BC] \uC774\uBC88 \uC5F0\uC18D ${consecutiveCount}\uD654 \uB2EC\uC131! 10\uD654 \uB2E8\uC704 \uBC88\uC5ED \uC9C4\uD589 \uC54C\uB9BC\uC744 \uBC1C\uC1A1\uD569\uB2C8\uB2E4.`);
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
            `[\uC54C\uB9BC] 10\uD654 \uB2E8\uC704 \uC54C\uB9BC \uC815\uCC45 \uC801\uC6A9 \uC911 (\uD604\uC7AC \uC774\uBC88 \uC5F0\uC18D: ${consecutiveCount}\uD654, \uB2E4\uC74C \uC54C\uB9BC: ${Math.ceil(consecutiveCount / 10) * 10}\uD654)`
          );
        }
        await recordRecentEpisode(currentUrl);
        const completedRecentCount = await getRecentEpisodeCount(5);
        const targetDelay = calculateAdaptiveEpisodeDelay(completedRecentCount, state.isTurboMode);
        const delaySec = Math.round(targetDelay / 1e3);
        if (state.isTurboMode) {
          if (completedRecentCount >= 3) {
            logToSidebar(
              `\u26A1 [RPM \uC801\uC751\uD615 \uBCF4\uD638] \uCD5C\uADFC 5\uBD84\uAC04 \uBC88\uC5ED \uD68C\uCC28: ${completedRecentCount}\uD654 \uAC10\uC9C0 (\uACFC\uC5F4 \uBC29\uC9C0 \uAD6C\uAC04) \u2192 \uB2E4\uC74C \uD68C\uCC28 \uB300\uAE30 \uC2DC\uAC04\uC744 ${delaySec}\uCD08\uB85C \uC790\uB3D9 \uC5F0\uC7A5\uD569\uB2C8\uB2E4.`
            );
          } else {
            logToSidebar(
              `\u26A1 [\uCF8C\uC18D\uBAA8\uB4DC] \uBC88\uC5ED \uC644\uB8CC (\uCD5C\uADFC 5\uBD84: ${completedRecentCount}\uD654, \uC548\uC804 \uAD6C\uAC04). ${delaySec}\uCD08 \uD6C4 \uB2E4\uC74C \uD398\uC774\uC9C0\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4.`
            );
          }
        } else {
          if (completedRecentCount >= 5) {
            logToSidebar(
              `[RPM \uC801\uC751\uD615 \uBCF4\uD638] \uCD5C\uADFC 5\uBD84\uAC04 \uBC88\uC5ED \uD68C\uCC28: ${completedRecentCount}\uD654 \uAC10\uC9C0 \u2192 \uB2E4\uC74C \uD68C\uCC28 \uB300\uAE30 \uC2DC\uAC04\uC744 ${delaySec}\uCD08\uB85C \uC5F0\uC7A5\uD569\uB2C8\uB2E4.`
            );
          } else {
            logToSidebar(`\uBC88\uC5ED \uC644\uB8CC. ${delaySec}\uCD08 \uD6C4 \uD398\uC774\uC9C0 \uB05D\uC73C\uB85C \uC790\uB3D9 \uC2A4\uD06C\uB864\uD569\uB2C8\uB2E4.`);
          }
        }
        const isRpmWarning = state.isTurboMode ? completedRecentCount >= 3 : completedRecentCount >= 5;
        const cancelEpisodeCountdown = startLanovelCountdownHud({
          title: state.isTurboMode ? "\uB2E4\uC74C \uD654 \uC790\uB3D9 \uC774\uB3D9 \uB300\uAE30" : "\uD398\uC774\uC9C0 \uC2A4\uD06C\uB864 \uB300\uAE30",
          totalSeconds: delaySec,
          icon: isRpmWarning ? "\u{1F6E1}\uFE0F" : "\u23F3",
          subtext: isRpmWarning ? `RPM \uACFC\uC5F4 \uBC29\uC9C0 \uC9C0\uC5F0 (\uCD5C\uADFC 5\uBD84: ${completedRecentCount}\uD654)` : `\uCD5C\uADFC 5\uBD84: ${completedRecentCount}\uD654 (\uC548\uC804 \uAD6C\uAC04)`
        });
        await sleepResponsive(() => calculateAdaptiveEpisodeDelay(completedRecentCount, state.isTurboMode));
        cancelEpisodeCountdown();
        if (state.isTranslationCancelled) {
          hideLanovelHud();
          return;
        }
        if (state.isTurboMode && checkCutoffTimeReached(state.turboCutoffHour, state.turboTargetTimestamp)) {
          await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
          return;
        }
        logToSidebar("\uD398\uC774\uC9C0 \uB05D\uC73C\uB85C \uC2A4\uD06C\uB864 \uD6C4 \uB2E4\uC74C \uD398\uC774\uC9C0 \uC561\uC158\uC744 \uC2E4\uD589\uD569\uB2C8\uB2E4.");
        showLanovelHud("\uD398\uC774\uC9C0 \uB05D\uC73C\uB85C \uC774\uB3D9 \uC911...", "\u{1F4DC}", 1500);
        const scrollTarget = Math.max(document.body.scrollHeight, document.documentElement.scrollHeight);
        window.scrollTo({ top: scrollTarget, behavior: "smooth" });
        await new Promise((resolve) => {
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
          const navDelay = Math.floor(Math.random() * 1e3) + 1500;
          logToSidebar(`\uB2E4\uC74C \uD398\uC774\uC9C0\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4 (${(navDelay / 1e3).toFixed(1)}\uCD08 \uB300\uAE30): ${nextLink.href}`);
          sessionStorage.setItem("lanovel_auto_translate_next", "1");
          showLanovelHud("\uB2E4\uC74C \uD654\uB85C \uC790\uB3D9 \uC774\uB3D9...", "\u26A1");
          setTimeout(() => {
            window.location.href = nextLink.href;
          }, navDelay);
        } else {
          logToSidebar("\uB2E4\uC74C \uD398\uC774\uC9C0 \uBC84\uD2BC\uC744 \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4. (\uC18C\uC124 \uC5F0\uC18D \uBC88\uC5ED \uC885\uB8CC)");
          reportNovelFinished("\uB9C8\uC9C0\uB9C9 \uD654");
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
      if (stopBtn) stopBtn.style.display = "none";
      if (retryBtn) retryBtn.style.display = "inline-block";
    }
  }
  var isTranslatingInProgress, isNonStorySkipNavigating;
  var init_page_translator = __esm({
    "src/core/page_translator.ts"() {
      "use strict";
      init_api_client();
      init_state();
      init_filters();
      init_chunker();
      init_turbo();
      init_separators();
      init_adaptive_throttle();
      init_sidebar();
      init_hud();
      init_review_panel();
      init_scrapers();
      init_queue_session();
      init_retry_policy();
      init_dom_applier();
      isTranslatingInProgress = false;
      isNonStorySkipNavigating = false;
    }
  });

  // src/content.ts
  init_api_client();
  init_state();
  init_scrapers();
  init_page_translator();
  init_separators();
  init_turbo();
  init_sidebar();
  init_review_panel();
  init_separator_panel();

  // src/ui/key_nav.ts
  init_state();
  init_hud();
  init_toc_quick_jump();
  function setupLanovelKeyboardNavigation(scraper, onShowSidebar) {
    document.addEventListener("keydown", (e) => {
      const target = e.target;
      if (target) {
        const tagName = target.tagName ? target.tagName.toUpperCase() : "";
        if (tagName === "INPUT" || tagName === "SELECT" || target.isContentEditable) {
          return;
        }
        if (tagName === "TEXTAREA" && e.key !== "Escape") {
          return;
        }
      }
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      const key = e.key;
      const lowerKey = key.toLowerCase();
      if (key === "]" || lowerKey === "l") {
        const nextLink = scraper.findNextEpisodeLink();
        if (nextLink && nextLink.href) {
          e.preventDefault();
          sessionStorage.setItem("lanovel_auto_translate_next", "1");
          showLanovelHud("\uB2E4\uC74C \uD654\uB85C \uC774\uB3D9 \uBC0F \uC790\uB3D9 \uBC88\uC5ED...", "\u26A1");
          setTimeout(() => {
            window.location.href = nextLink.href;
          }, 150);
        } else {
          showLanovelHud("\uB2E4\uC74C \uD654\uAC00 \uC5C6\uC2B5\uB2C8\uB2E4 (\uB9C8\uC9C0\uB9C9 \uD398\uC774\uC9C0\uC785\uB2C8\uB2E4)", "\u{1F3C1}");
        }
        return;
      }
      if (key === "[" || lowerKey === "h") {
        const prevLink = scraper.findPrevEpisodeLink();
        if (prevLink && prevLink.href) {
          e.preventDefault();
          showLanovelHud("\uC774\uC804 \uD654\uB85C \uC774\uB3D9 \uC911...", "\u23EE\uFE0F");
          setTimeout(() => {
            window.location.href = prevLink.href;
          }, 150);
        } else {
          showLanovelHud("\uCCAB \uBC88\uC9F8 \uD68C\uCC28\uC785\uB2C8\uB2E4", "\u{1F3C1}");
        }
        return;
      }
      if (lowerKey === "o" || lowerKey === "t") {
        if (!scraper.isTocPage(window.location.href, window.location.pathname)) {
          const tocLink = scraper.findTocLink();
          if (tocLink && tocLink.href) {
            e.preventDefault();
            showLanovelHud("\uC18C\uC124 \uBAA9\uCC28\uB85C \uC774\uB3D9 \uC911...", "\u{1F4D1}");
            setTimeout(() => {
              window.location.href = tocLink.href;
            }, 150);
          } else {
            showLanovelHud("\uBAA9\uCC28 \uB9C1\uD06C\uB97C \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4", "\u2753");
          }
        }
        return;
      }
      const quickJumpDrawer = document.getElementById("lanovel-quick-jump-drawer");
      const isDrawerOpen = !!(quickJumpDrawer && quickJumpDrawer.classList.contains("open"));
      if (lowerKey === "n") {
        e.preventDefault();
        if (scraper.isTocPage(window.location.href, window.location.pathname) || isDrawerOpen) {
          handleQuickJumpNKey();
        } else {
          toggleQuickJumpFromSidebar();
        }
        return;
      }
      if (isDrawerOpen) {
        if (key === "ArrowDown") {
          e.preventDefault();
          moveQuickJumpFocus(1);
        } else if (key === "ArrowUp") {
          e.preventDefault();
          moveQuickJumpFocus(-1);
        } else if (key === "Enter") {
          if (quickJumpFocusedIndex >= 0 && quickJumpFocusedIndex < untranslatedEpisodesCache.length) {
            e.preventDefault();
            const targetEp = untranslatedEpisodesCache[quickJumpFocusedIndex];
            if (targetEp && targetEp.url) {
              if (targetEp.isExcluded) {
                showLanovelHud(`'${targetEp.title}'\uC740(\uB294) \uC81C\uC678\uB41C \uD68C\uCC28\uC785\uB2C8\uB2E4.`, "\u26A0\uFE0F", 2e3);
                return;
              }
              sessionStorage.setItem("lanovel_auto_translate_next", "1");
              showLanovelHud(`'${targetEp.title}' \uC9C4\uC785 \uBC0F \uC790\uB3D9 \uBC88\uC5ED...`, "\u26A1");
              setTimeout(() => {
                window.location.href = targetEp.url;
              }, 150);
            }
          }
        } else if (key === "Escape") {
          e.preventDefault();
          toggleQuickJumpDrawer(false);
        }
      }
    });
  }
  function consumeAutoTranslateNextFlag() {
    if (sessionStorage.getItem("lanovel_auto_translate_next") === "1") {
      sessionStorage.removeItem("lanovel_auto_translate_next");
      return true;
    }
    return false;
  }

  // src/content.ts
  init_toc_quick_jump();
  init_hud();
  init_queue_session();
  var DEFAULT_ALLOWED_DOMAINS = [
    "kakuyomu.jp",
    "syosetu.com",
    "novel18.syosetu.com",
    "ncode.syosetu.com",
    "noc.syosetu.com",
    "mid.syosetu.com",
    "mnlt.syosetu.com",
    "novelup.plus",
    "syosetu.org",
    "alphapolis.co.jp"
  ];
  async function init() {
    try {
      const hostname = window.location.hostname;
      if (hostname === "localhost" || hostname === "127.0.0.1" || hostname.startsWith("192.168.")) {
        return;
      }
      const currentUrl = window.location.href;
      let isAllowed = false;
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 1200);
        const response = await serverFetch("http://127.0.0.1:8001/api/allowed_origins", { signal: controller.signal });
        clearTimeout(timeoutId);
        if (response.ok) {
          const allowedOrigins = await response.json();
          isAllowed = allowedOrigins.some((origin) => currentUrl.startsWith(origin));
        }
      } catch (e) {
        console.warn("[LANOVEL] \uD5C8\uC6A9 \uB3C4\uBA54\uC778 \uBAA9\uB85D \uC870\uD68C \uC2E4\uD328 (\uAE30\uBCF8 \uB3C4\uBA54\uC778 \uBAA9\uB85D \uD3F4\uBC31 \uC9C4\uD589)");
      }
      if (!isAllowed) {
        const isDefaultDomain = DEFAULT_ALLOWED_DOMAINS.some(
          (domain) => hostname === domain || hostname.endsWith("." + domain)
        );
        if (isDefaultDomain) {
          isAllowed = true;
        }
      }
      if (!isAllowed) {
        console.log(`[LANOVEL] \uD604\uC7AC URL(${currentUrl})\uC774 \uD5C8\uC6A9 \uBAA9\uB85D\uC5D0 \uC5C6\uC5B4 \uD655\uC7A5\uC744 \uBE44\uD65C\uC131\uD654\uD569\uB2C8\uB2E4.`);
        return;
      }
      try {
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 1e3);
        const checkResp = await serverFetch(
          "http://127.0.0.1:8001/api/collector/check_extension_excluded?url=" + encodeURIComponent(currentUrl),
          { signal: controller.signal }
        );
        clearTimeout(timeoutId);
        if (checkResp.ok) {
          const checkData = await checkResp.json();
          if (checkData.excluded) {
            console.log(
              "[LANOVEL] \uC6D0\uBB38 \uC218\uC9D1 \uC804\uC6A9 \uC18C\uC124 \uAC10\uC9C0 (" + (checkData.folder_name || "") + "): \uD655\uC7A5\uC744 \uC644\uC804\uD788 \uBE44\uD65C\uC131\uD654\uD569\uB2C8\uB2E4. URL: " + currentUrl
            );
            return;
          }
        }
      } catch (_) {
      }
      console.log("[LANOVEL] \uC6F9\uC18C\uC124 \uBC88\uC5ED \uD655\uC7A5 \uD504\uB85C\uADF8\uB7A8 \uCD08\uAE30\uD654 \uC2DC\uC791...");
      const scraper = getScraper();
      state.onExtractEpisodeTitle = () => scraper.extractEpisodeTitle();
      if (scraper.prepareContent) {
        await scraper.prepareContent();
      }
      injectSidebar();
      setupLanovelKeyboardNavigation(scraper, () => {
        showSidebar();
        translateAllPTags(false);
      });
      if (scraper.isTocPage(window.location.href, window.location.pathname)) {
        console.log("[LANOVEL] \uBAA9\uCC28(TOC) \uD398\uC774\uC9C0 \uAC10\uC9C0: \uBAA9\uCC28 \uAE30\uB2A5(\uBC30\uC9C0 \uBC0F \uD035 \uC810\uD504 \uC11C\uB78D)\uC744 \uC989\uC2DC \uCD08\uAE30\uD654\uD569\uB2C8\uB2E4.");
        try {
          const title = await scraper.detectNovelTitle() || "\uAE30\uBCF8 \uC18C\uC124";
          state.currentNovelTitle = title;
          updateNovelTitleUI(title);
        } catch (_) {
        }
        await initTocPageFeatures(scraper);
        return;
      }
      await loadQueueSession();
      await loadTurboModeState();
      const currentCleanUrl = getCleanUrl();
      const isExcluded = await isEpisodeUrlExcluded(currentCleanUrl);
      if (isExcluded) {
        console.log(`[LANOVEL] \uC81C\uC678\uB41C \uD68C\uCC28 \uAC10\uC9C0: ${currentCleanUrl} - \uBC88\uC5ED\uC744 \uC218\uD589\uD558\uC9C0 \uC54A\uC2B5\uB2C8\uB2E4.`);
        let nextLink = scraper.findNextEpisodeLink ? scraper.findNextEpisodeLink() : null;
        if (!nextLink) {
          await new Promise((r) => setTimeout(r, 300));
          nextLink = scraper.findNextEpisodeLink ? scraper.findNextEpisodeLink() : null;
        }
        if (nextLink && nextLink.href) {
          showLanovelHud("\uBC88\uC5ED \uC81C\uC678 \uD68C\uCC28\uC785\uB2C8\uB2E4. \uB2E4\uC74C \uD398\uC774\uC9C0\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4...", "\u23ED\uFE0F", 2e3);
          sessionStorage.setItem("lanovel_auto_translate_next", "1");
          setTimeout(() => {
            window.location.href = nextLink.href;
          }, 600);
          return;
        } else {
          sessionStorage.removeItem("lanovel_auto_translate_next");
          showLanovelHud("\uB9C8\uC9C0\uB9C9 \uD398\uC774\uC9C0\uC785\uB2C8\uB2E4. (\uC18C\uC124 \uC5F0\uC18D \uBC88\uC5ED \uC885\uB8CC)", "\u{1F3C1}", 5e3);
          logToSidebar("\uB2E4\uC74C \uD398\uC774\uC9C0 \uBC84\uD2BC\uC744 \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4. (\uB9C8\uC9C0\uB9C9 \uD398\uC774\uC9C0\uC785\uB2C8\uB2E4)");
          reportNovelFinished("\uB9C8\uC9C0\uB9C9 \uD654");
          return;
        }
      }
      const cleanUrl = getCleanUrl();
      let novelTitle = "";
      try {
        const resp = await serverFetch(`http://127.0.0.1:8001/api/novel_info?url=${encodeURIComponent(cleanUrl)}`);
        if (resp.ok) {
          const data = await resp.json();
          if (data.folderName) novelTitle = data.folderName;
        }
      } catch (e) {
      }
      if (!novelTitle) {
        novelTitle = await scraper.detectNovelTitle() || "\uAE30\uBCF8 \uC18C\uC124";
      }
      state.currentNovelTitle = novelTitle;
      updateNovelTitleUI(novelTitle);
      state.separatorConfig = await loadNovelSeparators(novelTitle);
      state.activeSeparators = state.separatorConfig.effectiveSeparators;
      renderSeparatorSettingsPanel();
      const translations = await ensureTranslationsLoaded();
      if (translations) {
        await checkAndExcludeSeparatorTranslations(translations);
      }
      const hasAutoTranslateNext = consumeAutoTranslateNextFlag();
      await checkAndLoadReviewTargets(cleanUrl);
      let initialApplied = false;
      try {
        const resp = await serverFetch(`http://127.0.0.1:8001/api/urls/apply_status?url=${encodeURIComponent(cleanUrl)}`);
        if (resp.ok) {
          const status = await resp.json();
          initialApplied = !!status.applied;
        }
      } catch (e) {
        const storageResult = await chrome.storage.local.get(["status-" + cleanUrl, "status-" + window.location.href]);
        const localStatus = storageResult["status-" + cleanUrl] || storageResult["status-" + window.location.href];
        if (localStatus && typeof localStatus.applied === "boolean") {
          initialApplied = localStatus.applied;
        }
      }
      state.isPageApplied = initialApplied;
      updateApplyButtonUI(state.isPageApplied);
      if (state.isPageApplied && translations) {
        applyTranslationsToPage(translations, false);
      }
      setupParagraphInteraction();
      state.onExtractEpisodeTitle = () => scraper.extractEpisodeTitle();
      state.onNextEpisode = () => {
        const link = scraper.findNextEpisodeLink();
        if (!link || !link.href) return { ok: false, message: "\uB2E4\uC74C \uD654 \uB9C1\uD06C\uB97C \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4." };
        sessionStorage.setItem("lanovel_auto_translate_next", "1");
        showLanovelHud("\uC6D0\uACA9: \uB2E4\uC74C \uD654\uB85C \uC774\uB3D9", "\u27A1\uFE0F");
        setTimeout(() => {
          window.location.href = link.href;
        }, 300);
        return { ok: true, message: "\uB2E4\uC74C \uD654\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4." };
      };
      state.onPrevEpisode = () => {
        const link = scraper.findPrevEpisodeLink();
        if (!link || !link.href) return { ok: false, message: "\uC774\uC804 \uD654 \uB9C1\uD06C\uB97C \uCC3E\uC744 \uC218 \uC5C6\uC2B5\uB2C8\uB2E4." };
        sessionStorage.setItem("lanovel_auto_translate_next", "1");
        showLanovelHud("\uC6D0\uACA9: \uC774\uC804 \uD654\uB85C \uC774\uB3D9", "\u23EE\uFE0F");
        setTimeout(() => {
          window.location.href = link.href;
        }, 300);
        return { ok: true, message: "\uC774\uC804 \uD654\uB85C \uC774\uB3D9\uD569\uB2C8\uB2E4." };
      };
      state.onRetranslate = () => {
        startFullRetranslation();
        return { ok: true, message: "\uC7AC\uBC88\uC5ED\uC744 \uC2DC\uC791\uD569\uB2C8\uB2E4." };
      };
      state.onStartTranslation = async (isRetrans = false) => {
        await translateAllPTags(isRetrans);
      };
      state.onToggleTurboMode = (enabled, save) => {
        setTurboMode(enabled, save);
      };
      afterInit();
      const stopBtn = document.getElementById("stop-translation-btn");
      if (stopBtn) {
        stopBtn.addEventListener("click", () => {
          state.isTranslationCancelled = true;
          stopBtn.style.display = "none";
          const retryBtn2 = document.getElementById("retry-translation-btn");
          if (retryBtn2) retryBtn2.style.display = "inline-block";
          logToSidebar("\uBC88\uC5ED\uC774 \uC911\uC9C0\uB418\uC5C8\uC2B5\uB2C8\uB2E4.");
          updateSidebarWithCancelled();
          showLanovelHud("\uBC88\uC5ED\uC774 \uC911\uC9C0\uB418\uC5C8\uC2B5\uB2C8\uB2E4.", "\u23F9\uFE0F", 2500);
          state.broadcastStatus();
        });
      }
      const retryBtn = document.getElementById("retry-translation-btn");
      if (retryBtn) {
        retryBtn.addEventListener("click", () => {
          showLanovelHud("\uC804\uCCB4 \uC7AC\uBC88\uC5ED\uC744 \uC2DC\uC791\uD569\uB2C8\uB2E4...", "\u{1F504}", 2e3);
          startFullRetranslation();
        });
      }
      const resumeBtn = document.getElementById("resume-translation-btn");
      if (resumeBtn) {
        resumeBtn.addEventListener("click", () => {
          if (state.resolveResume) {
            resumeBtn.style.display = "none";
            if (stopBtn) stopBtn.style.display = "inline-block";
            const resolver = state.resolveResume;
            state.resolveResume = null;
            showLanovelHud("\uBC88\uC5ED\uC744 \uC7AC\uAC1C\uD569\uB2C8\uB2E4...", "\u25B6\uFE0F", 2e3);
            resolver();
          }
        });
      }
      const applyToggleBtn = document.getElementById("sidebar-apply-toggle-btn");
      if (applyToggleBtn) {
        applyToggleBtn.addEventListener("click", () => {
          setPageApplyStatus(!state.isPageApplied, true);
        });
      }
      if (getTargetParagraphs().length === 0) {
        for (let retry = 0; retry < 3; retry++) {
          await new Promise((r) => setTimeout(r, 250));
          if (scraper.prepareContent) {
            await scraper.prepareContent();
          }
          if (getTargetParagraphs().length > 0) {
            setupParagraphInteraction();
            break;
          }
        }
      }
      if (getTargetParagraphs().length === 0) {
        reportPageProblem("\uBCF8\uBB38 \uBB38\uB2E8\uC744 \uCC3E\uC9C0 \uBABB\uD588\uC2B5\uB2C8\uB2E4. (\uB85C\uADF8\uC778/\uC5F0\uB839 \uD655\uC778 \uD654\uBA74\uC77C \uC218 \uC788\uC5B4\uC694)");
      }
      const initBlock = shouldBlockAutoTranslationOnInit({
        turboAbortedOnLoad: state.turboAbortedOnLoad,
        isTranslationCancelled: state.isTranslationCancelled,
        isTurboMode: state.isTurboMode,
        turboCutoffHour: state.turboCutoffHour,
        turboTargetTimestamp: state.turboTargetTimestamp
      });
      if (initBlock.blocked) {
        if (initBlock.shouldAbortTurbo) {
          await abortTurboMode("\uCD08\uAE30\uD654 \uC2DC\uAC04 \uB3C4\uB2EC");
        }
        logToSidebar("\u23F0 [\uC815\uAC01 \uB3C4\uB2EC] \uCF8C\uC18D\uBAA8\uB4DC \uCD08\uAE30\uD654 \uC815\uAC01\uC5D0 \uB3C4\uB2EC\uD558\uC5EC \uC790\uB3D9 \uBC88\uC5ED\uC774 \uC911\uB2E8\uB418\uC5C8\uC2B5\uB2C8\uB2E4.", "log-error");
      } else {
        if (hasAutoTranslateNext) {
          showLanovelHud("\uC0C8 \uD68C\uCC28 \uC790\uB3D9 \uBC88\uC5ED\uC744 \uC2DC\uC791\uD569\uB2C8\uB2E4!", "\u26A1", 2500);
        }
        if (await hasUntranslatedParagraphs()) {
          showSidebar();
          translateAllPTags(false);
        } else {
          if (retryBtn) retryBtn.style.display = "inline-block";
          console.log("[LANOVEL] \uBAA8\uB4E0 \uBB38\uC7A5\uC774 \uC774\uBBF8 \uBC88\uC5ED\uB418\uC5B4 \uC788\uC5B4 \uC790\uB3D9 \uBC88\uC5ED\uC744 \uC0DD\uB7B5\uD569\uB2C8\uB2E4.");
          onNothingToTranslate(getTargetParagraphs().length);
        }
      }
      await initTocPageFeatures(scraper);
      handleParagraphJumpFromHash();
      state.onRefreshSeparators = async () => {
        await syncLiveSeparatorsFromServer(true);
      };
    } catch (error) {
      console.error("[LANOVEL] \uD655\uC7A5 \uD504\uB85C\uADF8\uB7A8 \uCD08\uAE30\uD654 \uC624\uB958:", error);
    }
  }
  var lastLiveSepSyncAt = 0;
  var isSyncingLiveSeparators = false;
  async function syncLiveSeparatorsFromServer(forceRefresh = false) {
    if (isSyncingLiveSeparators || !state.currentNovelTitle) return;
    const now = Date.now();
    if (!forceRefresh && now - lastLiveSepSyncAt < 3e3) return;
    isSyncingLiveSeparators = true;
    lastLiveSepSyncAt = now;
    try {
      const latestConfig = await loadNovelSeparators(state.currentNovelTitle);
      const prevKey = JSON.stringify(state.activeSeparators || []);
      const nextKey = JSON.stringify(latestConfig.effectiveSeparators || []);
      if (!forceRefresh && prevKey === nextKey) return;
      state.separatorConfig = latestConfig;
      state.activeSeparators = latestConfig.effectiveSeparators;
      renderSeparatorSettingsPanel();
      const cleanUrl = getCleanUrl();
      const [freshTrans, freshExcl] = await Promise.all([
        fetchTranslationsForUrl(cleanUrl),
        fetchExclusionsForUrl(cleanUrl)
      ]);
      if (freshExcl) {
        state.exclusionSet = new Set(freshExcl);
      }
      if (freshTrans && Array.isArray(freshTrans)) {
        state.translationsLoadedPromise = Promise.resolve(freshTrans);
        state.translationCache.clear();
        const activePidSet = /* @__PURE__ */ new Set();
        freshTrans.forEach((t) => {
          if (t.pid && t.translated && t.translated.trim()) {
            state.translationCache.set(String(t.pid), t);
            activePidSet.add(String(t.pid));
          }
        });
        document.querySelectorAll("p.lanovel-applied-text[id]").forEach((pTag) => {
          if (!activePidSet.has(pTag.id)) {
            state.userDeletedTranslationPids.add(pTag.id);
            if (pTag.dataset.lanovelOriginalHtml) {
              pTag.innerHTML = pTag.dataset.lanovelOriginalHtml;
            }
            pTag.classList.remove("lanovel-applied-text");
            if (pTag.dataset.lanovelOriginalStyle) {
              pTag.setAttribute("style", pTag.dataset.lanovelOriginalStyle);
            } else {
              pTag.removeAttribute("style");
            }
          }
        });
        document.querySelectorAll("#translation-table-body tr[data-pid]").forEach((row) => {
          const rpid = row.dataset.pid || "";
          if (rpid && !activePidSet.has(rpid)) {
            row.remove();
          }
        });
        populateSidebar(freshTrans);
        await checkAndExcludeSeparatorTranslations(freshTrans);
        updateApplyButtonUI(state.isPageApplied);
        if (state.isPageApplied && freshTrans.length > 0) {
          applyTranslationsToPage(freshTrans, false);
        }
      }
      logToSidebar(
        `\u{1F6E1}\uFE0F [\uAD6C\uBD84\uC120 \uC790\uB3D9 \uBC18\uC601] '${state.currentNovelTitle}' \uCD5C\uC2E0 \uAD6C\uBD84\uC120(${state.activeSeparators.length}\uAC1C)\uC744 \uC0C8\uB85C\uACE0\uCE68 \uC5C6\uC774 \uC989\uC2DC \uB3D9\uAE30\uD654\uD588\uC2B5\uB2C8\uB2E4.`
      );
    } catch (_) {
    } finally {
      isSyncingLiveSeparators = false;
    }
  }
  if (typeof document !== "undefined") {
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && state.inflight === 0 && state.currentNovelTitle) {
        void syncLiveSeparatorsFromServer(false);
      }
    });
  }
  chrome.runtime.onMessage.addListener((request, _sender, sendResponse) => {
    if (request && request.action === "remoteCommand") {
      try {
        const result = state.handleRemoteCommand(request.type, request.params || {});
        sendResponse(result);
      } catch (e) {
        sendResponse({ ok: false, message: String(e && e.message || e) });
      }
      return false;
    }
    return false;
  });
  chrome.storage.onChanged.addListener((changes, namespace) => {
    if (namespace !== "local") return;
    const cleanUrl = getCleanUrl();
    const statusKey = "status-" + window.location.href;
    const cleanStatusKey = "status-" + cleanUrl;
    const change = changes[statusKey] || changes[cleanStatusKey];
    if (change && change.newValue) {
      const targetApplied = !!change.newValue.applied;
      if (targetApplied !== state.isPageApplied) {
        setPageApplyStatus(targetApplied, false);
      }
    }
    if (changes.lanovel_turbo_mode) {
      const newTurbo = !!changes.lanovel_turbo_mode.newValue;
      if (newTurbo !== state.isTurboMode) {
        state.isTurboMode = newTurbo;
        updateTurboModeUI(state.isTurboMode);
        if (state.currentDelayResolver) state.currentDelayResolver();
      }
    }
    if (changes.lanovel_turbo_cutoff) {
      state.turboCutoffHour = changes.lanovel_turbo_cutoff.newValue;
      updateTurboBadgeUI();
    }
    if (changes.lanovel_turbo_target) {
      state.turboTargetTimestamp = changes.lanovel_turbo_target.newValue || 0;
    }
    if (changes.lanovel_realtime_decisions && typeof changes.lanovel_realtime_decisions.newValue === "boolean") {
      state.enableRealtimeDecisions = changes.lanovel_realtime_decisions.newValue;
      syncDecisionToggleUI();
    }
    if (changes.lanovel_skip_nonstory_episode && typeof changes.lanovel_skip_nonstory_episode.newValue === "boolean") {
      state.enableSkipNonStoryEpisode = changes.lanovel_skip_nonstory_episode.newValue;
      syncDecisionToggleUI();
    }
  });
  function handleParagraphJumpFromHash() {
    const hash = window.location.hash;
    if (!hash || hash === "#") return;
    let attempts = 0;
    const tryJump = () => {
      const success = jumpToParagraph(hash);
      if (!success && attempts < 10) {
        attempts++;
        setTimeout(tryJump, 250);
      }
    };
    tryJump();
  }
  window.addEventListener("hashchange", () => {
    handleParagraphJumpFromHash();
  });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
//# sourceMappingURL=content.js.map
