<script lang="ts">
  import { untrack } from 'svelte';
  import { get } from 'svelte/store';
  import { createVirtualizer } from '@tanstack/svelte-virtual';
  import { translationsStore, normalizeUrlKey } from '../../stores/translations.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import DotMatrixLoader from '../../lib/fx/DotMatrixLoader.svelte';
  import ParagraphRow from './ParagraphRow.svelte';

  let scrollEl: HTMLDivElement | undefined = $state();
  let editingTitle = $state(false);
  let titleDraft = $state('');
  let activeHighlightPid = $state<string | null>(null);

  const items = $derived(translationsStore.currentEpisodeItems);
  const epSummary = $derived(translationsStore.currentEpisodeSummary);
  const isApplied = $derived(
    translationsStore.selectedUrl
      ? translationsStore.appliedUrlsSet.has(normalizeUrlKey(translationsStore.selectedUrl))
      : false
  );
  const allSelected = $derived(
    items.length > 0 && items.every((it) => translationsStore.selectedIds.has(it.id))
  );

  const virtualizer = createVirtualizer<HTMLDivElement, HTMLDivElement>({
    count: 0,
    getScrollElement: () => scrollEl ?? null,
    estimateSize: () => 136,
    overscan: 6,
  });

  $effect(() => {
    const count = items.length;
    const currentItems = items;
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
    const targetPid = translationsStore.pendingHighlightPid;
    if (!targetPid || items.length === 0) return;
    const idx = items.findIndex((it) => it.pid === targetPid);
    if (idx >= 0) {
      activeHighlightPid = targetPid;
      translationsStore.pendingHighlightPid = null;
      queueMicrotask(() => {
        get(virtualizer).scrollToIndex(idx, { align: 'center' });
      });
      setTimeout(() => {
        if (activeHighlightPid === targetPid) activeHighlightPid = null;
      }, 3200);
    }
  });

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
          <input type="checkbox" checked={allSelected} onchange={() => translationsStore.toggleSelectAllCurrent()} />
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
        <span class="cyber-badge badge-purple">{items.length}문단</span>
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
  {/if}

  <div class="virtual-scroll-viewport" bind:this={scrollEl}>
    {#if translationsStore.isLoadingEpisode || translationsStore.isLoadingMode}
      <div class="center-state">
        <DotMatrixLoader label="단락 데이터를 로드하는 중..." />
      </div>
    {:else if translationsStore.episodeError}
      <div class="center-state error-state">
        <p>단락 로딩 실패: {translationsStore.episodeError}</p>
      </div>
    {:else if items.length === 0}
      <div class="center-state empty-state">
        <span class="material-icons" style="font-size:40px; opacity:0.45">auto_stories</span>
        <p>
          {translationsStore.viewMode === 'all'
            ? '좌측 탐색기에서 작품과 회차를 선택하면 단락 편집기가 열립니다.'
            : '조건에 해당하는 항목이 없습니다.'}
        </p>
      </div>
    {:else}
      {@const vItems = $virtualizer.getVirtualItems()}
      <div class="virtual-total-height" style:height={`${$virtualizer.getTotalSize()}px`}>
        {#each vItems as row (row.key)}
          {@const item = items[row.index]}
          {#if item}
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
              />
            </div>
          {/if}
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

  .error-state {
    color: var(--accent-ruby);
  }
</style>
