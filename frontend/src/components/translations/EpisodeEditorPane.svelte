<script lang="ts">
  import { untrack } from 'svelte';
  import { get } from 'svelte/store';
  import { createVirtualizer } from '@tanstack/svelte-virtual';
  import { apiPost } from '../../lib/api';
  import { translationsStore, normalizeUrlKey } from '../../stores/translations.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { toast } from '../../lib/toast.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import DotMatrixLoader from '../../lib/fx/DotMatrixLoader.svelte';
  import ParagraphRow from './ParagraphRow.svelte';

  let scrollEl: HTMLDivElement | undefined = $state();
  let editingTitle = $state(false);
  let titleDraft = $state('');
  let activeHighlightPid = $state<string | null>(null);
  let highlightTimer: ReturnType<typeof setTimeout> | null = null;
  let currentMatchPtr = $state(-1);
  let sendingHandoff = $state(false);

  const items = $derived(translationsStore.currentEpisodeItems);
  const epSummary = $derived(translationsStore.currentEpisodeSummary);
  const activeSearchLower = $derived(
    translationsStore.viewMode === 'all' ? translationsStore.activeSearchQuery.trim().toLowerCase() : ''
  );
  const matchedIndices = $derived.by<number[]>(() => {
    if (!activeSearchLower) return [];
    const hits: number[] = [];
    for (let i = 0; i < items.length; i += 1) {
      const it = items[i];
      if (
        (it.original || '').toLowerCase().includes(activeSearchLower) ||
        (it.translated || '').toLowerCase().includes(activeSearchLower)
      ) {
        hits.push(i);
      }
    }
    return hits;
  });
  const visibleItems = $derived(
    translationsStore.filterSearchMatchesOnly && activeSearchLower
      ? matchedIndices.map((i) => items[i])
      : items
  );
  const isApplied = $derived(
    translationsStore.selectedUrl
      ? translationsStore.appliedUrlsSet.has(normalizeUrlKey(translationsStore.selectedUrl))
      : false
  );
  const allSelected = $derived(
    visibleItems.length > 0 && visibleItems.every((it) => translationsStore.selectedIds.has(it.id))
  );
  const selectedAbnormalIds = $derived(
    translationsStore.viewMode === 'abnormal'
      ? items.filter((it) => translationsStore.selectedIds.has(it.id)).map((it) => it.id)
      : []
  );

  const virtualizer = createVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: 0,
    getScrollElement: () => scrollEl ?? null,
    estimateSize: () => 136,
    overscan: 6,
  });

  $effect(() => {
    const count = visibleItems.length;
    const currentItems = visibleItems;
    const el = scrollEl;
    untrack(() => {
      get(virtualizer).setOptions({
        count,
        getScrollElement: () => el ?? null,
        estimateSize: () => 136,
        overscan: 6,
        getItemKey: (idx) => currentItems[idx]?.id ?? idx,
      });
    });
  });

  $effect(() => {
    void activeSearchLower;
    void items;
    currentMatchPtr = -1;
  });

  function pulsePid(pid: string) {
    activeHighlightPid = pid;
    if (highlightTimer) clearTimeout(highlightTimer);
    highlightTimer = setTimeout(() => {
      if (activeHighlightPid === pid) activeHighlightPid = null;
    }, 3200);
  }

  $effect(() => {
    const targetPid = translationsStore.pendingHighlightPid;
    if (!targetPid || visibleItems.length === 0) return;
    const idx = visibleItems.findIndex((it) => it.pid === targetPid);
    if (idx >= 0) {
      translationsStore.pendingHighlightPid = null;
      pulsePid(targetPid);
      queueMicrotask(() => {
        get(virtualizer).scrollToIndex(idx, { align: 'center' });
      });
    }
  });

  function jumpToRowIndex(rowIndex: number) {
    const rowItem = visibleItems[rowIndex];
    if (!rowItem) return;
    get(virtualizer).scrollToIndex(rowIndex, { align: 'center' });
    pulsePid(rowItem.pid);
  }

  function jumpMatchInEpisode(dir: 'prev' | 'next') {
    if (matchedIndices.length === 0) return;
    if (dir === 'next') {
      currentMatchPtr = currentMatchPtr < 0 ? 0 : (currentMatchPtr + 1) % matchedIndices.length;
    } else {
      currentMatchPtr = currentMatchPtr <= 0 ? matchedIndices.length - 1 : currentMatchPtr - 1;
    }
    const rawIdx = matchedIndices[currentMatchPtr];
    const targetIdx = translationsStore.filterSearchMatchesOnly ? currentMatchPtr : rawIdx;
    jumpToRowIndex(targetIdx);
  }

  function isEditableTarget(target: EventTarget | null): boolean {
    if (!(target instanceof HTMLElement)) return false;
    const tag = target.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
  }

  function handleWindowKeydown(e: KeyboardEvent) {
    if (e.isComposing || isEditableTarget(e.target)) return;
    if (translationsStore.viewMode === 'all' && e.altKey && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
      e.preventDefault();
      void translationsStore.navigateEpisode(e.key === 'ArrowUp' ? -1 : 1);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === 'z') {
      if (translationsStore.undoStack.length > 0) {
        e.preventDefault();
        void translationsStore.undoLastEdit();
      }
    }
  }

  async function handleHandoff() {
    if (!epSummary || sendingHandoff) return;
    sendingHandoff = true;
    try {
      const pid = activeHighlightPid || visibleItems[0]?.pid || 'p1';
      await apiPost('/api/remote/handoff', {
        book_name: translationsStore.selectedFolder || visibleItems[0]?.folderName || '',
        chapter_url: epSummary.url,
        chapter_title: epSummary.title || epSummary.url,
        pid,
        source: 'admin_v2',
        open_on_pc: false,
      });
      toast.show('모바일/태블릿 뷰어 Handoff 위치를 전송했습니다.', 'success');
    } catch (err) {
      toast.show(`Handoff 전송 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      sendingHandoff = false;
    }
  }

  function measureRow(node: HTMLDivElement, _index: number) {
    const v = get(virtualizer);
    v.measureElement(node);
    const ro = new ResizeObserver(() => {
      get(virtualizer).measureElement(node);
    });
    ro.observe(node);
    return {
      update(_nextIndex: number) {
        get(virtualizer).measureElement(node);
      },
      destroy() {
        ro.disconnect();
      },
    };
  }

  function startTitleEdit() {
    if (!epSummary) return;
    titleDraft = epSummary.title || epSummary.url;
    editingTitle = true;
  }

  async function commitTitleEdit() {
    if (!epSummary) return;
    const ok = await translationsStore.renameEpisodeTitle(epSummary.url, titleDraft);
    if (ok) editingTitle = false;
  }

  async function deleteAllCleanupQueue() {
    const ok = await confirmStore.ask({
      title: '원문 정리 대기열 전체 삭제',
      message: '원문 정리 대기열의 모든 항목을 삭제하여 휴지통으로 이동하시겠습니까?',
      confirmText: '전체 삭제',
      danger: true,
    });
    if (!ok) return;
    await translationsStore.deleteCleanupItems({ allQueue: true });
  }
</script>

<svelte:window onkeydown={handleWindowKeydown} />

<section class="editor-pane cyber-panel" aria-label="회차 및 단락 편집기">
  {#if translationsStore.viewMode === 'abnormal'}
    <div class="mode-toolbar mode-toolbar-amber">
      <div class="filter-chips">
        <button
          type="button"
          class="btn btn-sm"
          class:btn-amber={translationsStore.abnormalFilter === 'all'}
          onclick={() => (translationsStore.abnormalFilter = 'all')}
        >
          전체 이상번역 ({translationsStore.abnormalCounts.total})
        </button>
        <button
          type="button"
          class="btn btn-sm"
          class:btn-amber={translationsStore.abnormalFilter === 'partial_untranslated'}
          onclick={() => (translationsStore.abnormalFilter = 'partial_untranslated')}
        >
          일부 번역 안 함 ({translationsStore.abnormalCounts.partial_untranslated})
        </button>
        <button
          type="button"
          class="btn btn-sm"
          class:btn-amber={translationsStore.abnormalFilter === 'other_language'}
          onclick={() => (translationsStore.abnormalFilter = 'other_language')}
        >
          다른 언어 번역 ({translationsStore.abnormalCounts.other_language})
        </button>
      </div>
      <div class="mode-actions">
        <label class="select-all-lbl">
          <input type="checkbox" checked={allSelected} onchange={() => translationsStore.toggleSelectAllCurrent()} />
          <span>현재 목록 전체 선택 ({items.length})</span>
        </label>
        <button
          type="button"
          class="btn btn-sm btn-emerald"
          disabled={selectedAbnormalIds.length === 0}
          onclick={() => void translationsStore.whitelistAbnormalItems(selectedAbnormalIds)}
        >
          🛡️ 선택 이상 제외 ({selectedAbnormalIds.length})
        </button>
        <button
          type="button"
          class="btn btn-sm btn-amber"
          disabled={selectedAbnormalIds.length === 0}
          onclick={() => void translationsStore.moveToCleanup(selectedAbnormalIds)}
        >
          📦 선택 원문 정리 이동 ({selectedAbnormalIds.length})
        </button>
        <button type="button" class="btn btn-sm" onclick={() => void translationsStore.loadAbnormal()}>
          새로고침
        </button>
      </div>
    </div>
  {:else if translationsStore.viewMode === 'cleanup'}
    <div class="mode-toolbar mode-toolbar-ruby">
      <div class="cleanup-summary font-mono">
        원문 그대로 {translationsStore.cleanupSummary.verbatim_count}건 · 원문 변형 {translationsStore.cleanupSummary.paraphrased_count}건 · 이동됨 {translationsStore.cleanupSummary.moved_count}건 (총 {translationsStore.cleanupSummary.total}건)
      </div>
      <div class="mode-actions">
        <label class="select-all-lbl">
          <input type="checkbox" checked={allSelected} onchange={() => translationsStore.toggleSelectAllCurrent()} />
          <span>전체 선택</span>
        </label>
        <button
          type="button"
          class="btn btn-sm btn-danger"
          disabled={translationsStore.selectedIds.size === 0}
          onclick={() =>
            void translationsStore.deleteCleanupItems({
              ids: Array.from(translationsStore.selectedIds),
            })
          }
        >
          선택 삭제 ({translationsStore.selectedIds.size})
        </button>
        <button type="button" class="btn btn-sm btn-danger" onclick={() => void deleteAllCleanupQueue()}>
          대기열 전체 삭제
        </button>
      </div>
    </div>
  {:else if epSummary}
    <header class="ep-header">
      <div class="ep-head-main">
        <label class="select-all-lbl touch-target" title="이 회차의 모든 단락 선택">
          <input type="checkbox" checked={allSelected} onchange={() => translationsStore.toggleSelectAllCurrent(visibleItems)} />
        </label>
        <span class="cyber-badge badge-cyan">{translationsStore.selectedFolder}</span>

        {#if editingTitle}
          <div class="title-edit-inline">
            <input
              type="text"
              class="cyber-input"
              bind:value={titleDraft}
              onkeydown={(e) => {
                if (e.key === 'Enter') void commitTitleEdit();
                else if (e.key === 'Escape') editingTitle = false;
              }}
            />
            <button type="button" class="btn btn-sm btn-primary" onclick={() => void commitTitleEdit()}>저장</button>
            <button type="button" class="btn btn-sm" onclick={() => (editingTitle = false)}>취소</button>
          </div>
        {:else}
          <h2 class="ep-head-title" title={epSummary.title || epSummary.url}>{epSummary.title || epSummary.url}</h2>
          <button type="button" class="btn btn-xs btn-ghost" onclick={startTitleEdit} title="회차 제목 수정">
            ✏️
          </button>
        {/if}
      </div>

      <div class="ep-head-actions">
        <div class="ep-nav-group">
          <button
            type="button"
            class="btn btn-xs btn-ghost"
            onclick={() => void translationsStore.navigateEpisode(-1)}
            title="이전 회차 (Alt+↑)"
          >
            ◀
          </button>
          <button
            type="button"
            class="btn btn-xs btn-ghost"
            onclick={() => void translationsStore.navigateEpisode(1)}
            title="다음 회차 (Alt+↓)"
          >
            ▶
          </button>
        </div>
        {#if translationsStore.undoStack.length > 0}
          <button
            type="button"
            class="btn btn-xs btn-amber"
            onclick={() => void translationsStore.undoLastEdit()}
            title="최근 수정 되돌리기 (Ctrl+Z)"
          >
            ↩ 되돌리기 ({translationsStore.undoStack.length})
          </button>
        {/if}
        <span class="cyber-badge badge-purple">{items.length}문단</span>
        {#if translationsStore.selectedFolder}
          <button
            type="button"
            class="btn btn-xs"
            onclick={() => appStore.openBookSettings(translationsStore.selectedFolder!)}
            title="작품 통합 설정"
          >
            ⚙️ 설정
          </button>
        {/if}
        <button
          type="button"
          class="btn btn-xs btn-cyber"
          disabled={sendingHandoff}
          onclick={() => void handleHandoff()}
          title="모바일/태블릿 리더에 현재 회차 이어보기 좌표 전송"
        >
          {sendingHandoff ? '전송 중...' : '📱 이어보기'}
        </button>
        <button
          type="button"
          class="btn btn-sm touch-target"
          class:btn-emerald={isApplied}
          onclick={() => {
            cyberSound.play('toggle');
            void translationsStore.toggleApplyUrl(epSummary.url);
          }}
        >
          {isApplied ? '✅ 적용됨' : '⬜ 미적용'}
        </button>
        <a href={epSummary.url} target="_blank" rel="noopener noreferrer" class="btn btn-sm touch-target">
          🔗 원문 ↗
        </a>
        <button
          type="button"
          class="btn btn-sm btn-ghost touch-target"
          onclick={() => void translationsStore.selectEpisode(translationsStore.selectedFolder!, epSummary.url, true)}
          title="회차 단락 새로고침"
        >
          <span class="material-icons" style="font-size:17px">refresh</span>
        </button>
      </div>
    </header>
    {#if activeSearchLower && items.length > 0}
      <div class="inline-search-bar">
        <span class="font-mono search-hit-info">
          일치 <strong>{matchedIndices.length}</strong>건
          {#if matchedIndices.length > 0 && currentMatchPtr >= 0}
            · {currentMatchPtr + 1}/{matchedIndices.length}
          {/if}
        </span>
        <button
          type="button"
          class="btn btn-xs"
          class:btn-cyber={translationsStore.filterSearchMatchesOnly}
          onclick={() => (translationsStore.filterSearchMatchesOnly = !translationsStore.filterSearchMatchesOnly)}
        >
          일치 단락만 보기
        </button>
        {#if matchedIndices.length > 0}
          <button type="button" class="btn btn-xs btn-ghost" onclick={() => jumpMatchInEpisode('prev')}>
            ◀ 이전 일치
          </button>
          <button type="button" class="btn btn-xs btn-ghost" onclick={() => jumpMatchInEpisode('next')}>
            ▶ 다음 일치
          </button>
        {/if}
      </div>
    {/if}
  {/if}

  <div class="virtual-viewport-wrap">
    <div class="virtual-scroll-viewport" bind:this={scrollEl}>
      {#if translationsStore.isLoadingEpisode || translationsStore.isLoadingMode}
        <div class="center-state">
          <DotMatrixLoader label="단락 데이터를 로드하는 중..." />
        </div>
      {:else if translationsStore.episodeError}
        <div class="center-state error-state">
          <p>단락 로딩 실패: {translationsStore.episodeError}</p>
        </div>
      {:else if visibleItems.length === 0}
        <div class="center-state empty-state">
          <span class="material-icons" style="font-size:40px; opacity:0.45">auto_stories</span>
          <p>
            {translationsStore.viewMode === 'all'
              ? activeSearchLower && items.length > 0
                ? '이 회차에는 검색어와 일치하는 단락이 없습니다.'
                : '좌측 탐색기에서 작품과 회차를 선택하면 단락 편집기가 열립니다.'
              : '조건에 해당하는 항목이 없습니다.'}
          </p>
        </div>
      {:else}
        {@const vItems = $virtualizer.getVirtualItems()}
        <div class="virtual-total-height" style:height={`${$virtualizer.getTotalSize()}px`}>
          {#each vItems as row (row.key)}
            {@const item = visibleItems[row.index]}
            {#if item}
              {@const rowIllustrations =
                translationsStore.viewMode === 'all'
                  ? translationsStore.currentEpisodeIllustrations.filter(
                      (ill) =>
                        (ill.after_pid || '') === (item.pid || '') ||
                        (row.index === 0 && (ill.after_pid === '__top__' || !ill.after_pid))
                    )
                  : []}
              <div
                class="virtual-row-slot"
                data-index={row.index}
                use:measureRow={row.index}
                style:transform={`translateY(${row.start}px)`}
              >
                <ParagraphRow
                  {item}
                  isHighlighted={activeHighlightPid !== null && item.pid === activeHighlightPid}
                  showEpisodeContext={translationsStore.viewMode !== 'all'}
                  searchQuery={translationsStore.activeSearchQuery}
                  illustrations={rowIllustrations}
                  onSaveAndNext={() => translationsStore.openNextParagraphEdit(item.id, visibleItems)}
                />
              </div>
            {/if}
          {/each}
        </div>
      {/if}
    </div>

    {#if matchedIndices.length > 0 && !translationsStore.filterSearchMatchesOnly && visibleItems.length > 0}
      <div class="minimap-track" aria-label="검색 일치 위치 미니맵">
        {#each matchedIndices as mIdx, i (mIdx)}
          <button
            type="button"
            class="minimap-tick"
            class:is-current={i === currentMatchPtr}
            style:top={`${Math.min(97, Math.max(2, (mIdx / visibleItems.length) * 100))}%`}
            onclick={() => {
              currentMatchPtr = i;
              jumpToRowIndex(mIdx);
            }}
            title={`일치 단락 #${mIdx + 1}`}
            aria-label={`일치 단락 #${mIdx + 1}로 이동`}
          ></button>
        {/each}
      </div>
    {/if}
  </div>
</section>

<style>
  .editor-pane {
    flex: 1;
    min-width: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .ep-header {
    padding: 10px 14px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-original);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .ep-head-main {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    flex: 1;
  }

  .ep-head-title {
    font-size: 14.5px;
    font-weight: 700;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title-edit-inline {
    display: flex;
    align-items: center;
    gap: 6px;
    flex: 1;
    max-width: 480px;
  }

  .ep-head-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }

  .mode-toolbar {
    padding: 10px 14px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .mode-toolbar-amber {
    background: var(--tint-amber);
  }

  .mode-toolbar-ruby {
    background: var(--tint-ruby);
  }

  .filter-chips,
  .mode-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .cleanup-summary {
    font-size: 12.5px;
    font-weight: 600;
  }

  .select-all-lbl {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12.5px;
    cursor: pointer;
  }

  .virtual-scroll-viewport {
    flex: 1;
    overflow-y: auto;
    padding: 12px 14px;
    position: relative;
  }

  .virtual-total-height {
    position: relative;
    width: 100%;
  }

  .virtual-row-slot {
    position: absolute;
    top: 0;
    left: 0;
    width: 100%;
    padding-bottom: 10px;
  }

  .center-state {
    height: 100%;
    min-height: 280px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-muted);
    text-align: center;
  }

  .ep-nav-group {
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }

  .inline-search-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 14px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--tint-cyan);
    font-size: 12px;
    flex-wrap: wrap;
  }

  .search-hit-info strong {
    color: var(--accent-cyan);
  }

  .virtual-viewport-wrap {
    flex: 1;
    min-height: 0;
    position: relative;
    display: flex;
    overflow: hidden;
  }

  .minimap-track {
    position: absolute;
    top: 8px;
    right: 6px;
    bottom: 8px;
    width: 10px;
    z-index: 6;
    pointer-events: none;
  }

  .minimap-tick {
    position: absolute;
    left: 0;
    width: 10px;
    height: 6px;
    border-radius: 3px;
    background: var(--accent-cyan);
    opacity: 0.72;
    pointer-events: auto;
    cursor: pointer;
    box-shadow: 0 0 6px var(--accent-cyan);
  }

  .minimap-tick:hover,
  .minimap-tick.is-current {
    opacity: 1;
    background: var(--accent-amber);
    box-shadow: 0 0 8px var(--accent-amber);
  }

  .error-state {
    color: var(--accent-ruby);
  }
</style>
