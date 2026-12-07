<script lang="ts">
  import { tick } from 'svelte';
  import { translationsStore, normalizeUrlKey } from '../../stores/translations.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import { apiGet, type BookChapterHealthItem, type BookChapterHealthResponse } from '../../lib/api';

  let searchInput = $state(translationsStore.searchQuery);
  let newFolderName = $state('');
  let creatingFolder = $state(false);
  let editingFolder = $state<string | null>(null);
  let renameValue = $state('');
  let deletingFolder = $state<string | null>(null);
  let treeEl = $state<HTMLElement | null>(null);
  let pulsedFolder = $state<string | null>(null);
  let pulseTimer: ReturnType<typeof setTimeout> | null = null;
  let healthByFolder = $state<Record<string, Record<string, BookChapterHealthItem>>>({});
  const healthInFlight = new Set<string>();

  async function ensureBookHealth(folderName: string) {
    if (!folderName || healthByFolder[folderName] || healthInFlight.has(folderName)) return;
    healthInFlight.add(folderName);
    try {
      const res = await apiGet<BookChapterHealthResponse>(`/api/books/${encodeURIComponent(folderName)}/health`);
      const map: Record<string, BookChapterHealthItem> = {};
      for (const ch of res.chapters || []) {
        map[normalizeUrlKey(ch.url)] = ch;
      }
      healthByFolder = { ...healthByFolder, [folderName]: map };
    } catch {
      // silent progressive enhancement
    } finally {
      healthInFlight.delete(folderName);
    }
  }

  $effect(() => {
    for (const folderName of translationsStore.expandedFolders) {
      void ensureBookHealth(folderName);
    }
  });

  $effect(() => {
    searchInput = translationsStore.searchQuery;
  });

  $effect(() => {
    const seq = translationsStore.lastJumpedSeq;
    const target = translationsStore.lastJumpedFolder;
    if (!seq || !target || !treeEl) return;
    void tick().then(() => {
      if (!treeEl) return;
      const rows = treeEl.querySelectorAll<HTMLElement>('[data-folder-name]');
      for (const row of rows) {
        if (row.dataset.folderName === target) {
          row.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
          break;
        }
      }
      pulsedFolder = target;
      if (pulseTimer) clearTimeout(pulseTimer);
      pulseTimer = setTimeout(() => {
        if (pulsedFolder === target) pulsedFolder = null;
      }, 1500);
    });
  });

  function handleSearchKey(e: KeyboardEvent) {
    if (e.isComposing) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      const trimmed = searchInput.trim();
      if (!trimmed) {
        translationsStore.clearSearch();
        return;
      }
      if (trimmed !== translationsStore.activeSearchQuery) {
        void translationsStore.runSearch(trimmed).then(() => {
          if (translationsStore.activeSearchQuery) {
            translationsStore.jumpToMatchingNovel(e.shiftKey ? 'prev' : 'first');
          }
        });
      } else {
        translationsStore.jumpToMatchingNovel(e.shiftKey ? 'prev' : 'next');
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      searchInput = '';
      translationsStore.clearSearch();
    }
  }

  function handleSearchInput() {
    if (searchInput.trim() === '' && translationsStore.activeSearchQuery !== '') {
      translationsStore.clearSearch();
    }
  }

  async function submitCreateFolder(e: SubmitEvent) {
    e.preventDefault();
    if (!newFolderName.trim() || creatingFolder) return;
    creatingFolder = true;
    const ok = await translationsStore.createFolder(newFolderName);
    if (ok) newFolderName = '';
    creatingFolder = false;
  }

  function startRename(folderName: string, e: MouseEvent) {
    e.stopPropagation();
    editingFolder = folderName;
    renameValue = folderName;
  }

  async function commitRename(oldName: string) {
    const next = renameValue.trim();
    editingFolder = null;
    if (next && next !== oldName) {
      await translationsStore.renameFolder(oldName, next);
    }
  }

  async function handleDeleteFolder(folderName: string, e: MouseEvent) {
    e.stopPropagation();
    if (deletingFolder) return;

    const realEps = translationsStore.treeFolders[folderName] || [];
    const folderMeta = translationsStore.folders.find((f) => f.name === folderName);
    const realEpCount = Math.max(realEps.length, folderMeta?.chapter_count || 0);
    const realItemCount = realEps.reduce((acc, ep) => acc + (ep.item_count || 0), 0);
    const isEmpty = realEpCount === 0 && realItemCount === 0;

    if (isEmpty) {
      const ok = await confirmStore.ask({
        title: '빈 폴더 삭제',
        message: `'${folderName}' 빈 폴더를 삭제하시겠습니까?\n(서재·고정·태그 등 폴더 메타데이터가 함께 정리됩니다.)`,
        confirmText: '폴더 삭제',
        danger: true,
      });
      if (!ok) return;

      deletingFolder = folderName;
      try {
        await translationsStore.deleteFolder(folderName, 'empty_only');
      } finally {
        deletingFolder = null;
      }
      return;
    }

    const choice = await confirmStore.choose({
      title: '폴더 삭제 방식 선택',
      message: `'${folderName}' 폴더에는 ${realEpCount.toLocaleString()}개 회차(${realItemCount.toLocaleString()}개 단락)가 남아 있습니다.\n처리 방식을 선택하세요.`,
      cancelText: '취소',
      danger: true,
      choices: [
        { value: 'unclassify', label: '폴더만 삭제 (미분류로 이동)', variant: 'amber' },
        { value: 'delete_all', label: '폴더 + 번역 영구 삭제', variant: 'danger' },
      ],
    });
    if (choice !== 'unclassify' && choice !== 'delete_all') return;

    deletingFolder = folderName;
    try {
      await translationsStore.deleteFolder(folderName, choice);
    } finally {
      deletingFolder = null;
    }
  }
</script>

<aside class="explorer-pane cyber-panel" aria-label="소설 및 회차 탐색기">
  <div class="explorer-top">
    <div class="mode-tabs" role="tablist" aria-label="데이터 조회 모드">
      <button
        type="button"
        role="tab"
        aria-selected={translationsStore.viewMode === 'all'}
        class="mode-tab touch-target"
        class:is-active={translationsStore.viewMode === 'all'}
        onclick={() => {
          cyberSound.play('click');
          void translationsStore.setViewMode('all');
        }}
      >
        전체
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={translationsStore.viewMode === 'abnormal'}
        class="mode-tab mode-tab-amber touch-target"
        class:is-active={translationsStore.viewMode === 'abnormal'}
        onclick={() => {
          cyberSound.play('click');
          void translationsStore.setViewMode('abnormal');
        }}
      >
        이상번역
        {#if translationsStore.abnormalCounts.total > 0}
          <span class="cyber-badge badge-amber">{translationsStore.abnormalCounts.total}</span>
        {/if}
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={translationsStore.viewMode === 'cleanup'}
        class="mode-tab mode-tab-ruby touch-target"
        class:is-active={translationsStore.viewMode === 'cleanup'}
        onclick={() => {
          cyberSound.play('click');
          void translationsStore.setViewMode('cleanup');
        }}
      >
        원문정리
        {#if translationsStore.cleanupSummary.total > 0}
          <span class="cyber-badge badge-ruby">{translationsStore.cleanupSummary.total}</span>
        {/if}
      </button>
    </div>

    <div class="search-row">
      <div class="search-box-wrap">
        <span class="material-icons search-ic">search</span>
        <input
          type="search"
          class="cyber-input search-input font-mono"
          placeholder="원문 · 번역 · 제목 (Enter)"
          bind:value={searchInput}
          oninput={handleSearchInput}
          onkeydown={handleSearchKey}
          aria-label="번역 데이터 검색"
        />
      </div>
      <button
        type="button"
        class="btn btn-sm btn-cyber touch-target"
        onclick={() => void translationsStore.runSearch(searchInput)}
        title="검색 실행"
      >
        검색
      </button>
    </div>

    {#if translationsStore.activeSearchQuery}
      {@const summary = translationsStore.searchMatchSummary}
      {@const totalBooks = summary.normalBooks + summary.censoredBooks}
      {@const totalParas = summary.normalParas + summary.censoredParas}
      <div class="search-status-bar">
        <div class="search-summary-info font-mono">
          <span class="search-q-tag">"{translationsStore.activeSearchQuery}"</span>
          <span>{totalBooks}작품 · {totalParas.toLocaleString()}단락</span>
          {#if totalBooks > 0 && translationsStore.currentMatchFolderIndex >= 0}
            <span class="match-pos">({translationsStore.currentMatchFolderIndex + 1}/{totalBooks})</span>
          {/if}
        </div>
        <div class="search-jump-actions">
          {#if totalBooks > 0}
            <button
              type="button"
              class="btn btn-xs btn-ghost"
              onclick={() => translationsStore.jumpToMatchingNovel('prev')}
              title="이전 일치 작품 (Shift+Enter)"
            >
              ◀
            </button>
            <button
              type="button"
              class="btn btn-xs btn-ghost"
              onclick={() => translationsStore.jumpToMatchingNovel('next')}
              title="다음 일치 작품 (Enter)"
            >
              ▶
            </button>
          {/if}
          <button
            type="button"
            class="btn btn-xs btn-ghost"
            onclick={() => {
              searchInput = '';
              translationsStore.clearSearch();
            }}
          >
            초기화
          </button>
        </div>
      </div>
    {/if}

    {#if translationsStore.viewMode === 'all'}
      {@const sSummary = translationsStore.searchMatchSummary}
      <div class="library-split-row">
        <button
          type="button"
          class="split-pill touch-target"
          class:is-active={!translationsStore.showCensored}
          onclick={() => {
            cyberSound.play('toggle');
            translationsStore.showCensored = false;
          }}
        >
          <span>일반 서재</span>
          {#if translationsStore.activeSearchQuery && sSummary.normalBooks > 0}
            <span class="cyber-badge badge-cyan">{sSummary.normalBooks}권</span>
          {/if}
        </button>
        <button
          type="button"
          class="split-pill split-pill-purple touch-target"
          class:is-active={translationsStore.showCensored}
          onclick={() => {
            cyberSound.play('toggle');
            translationsStore.showCensored = true;
          }}
        >
          <span>🛡️ 검열 서재</span>
          {#if translationsStore.activeSearchQuery}
            {#if sSummary.censoredBooks > 0}
              <span class="cyber-badge badge-purple">{sSummary.censoredBooks}권</span>
            {/if}
          {:else}
            <span class="cyber-badge badge-purple">{translationsStore.censoredCounts.books}</span>
          {/if}
        </button>
      </div>

      <form class="create-folder-row" onsubmit={submitCreateFolder}>
        <input
          type="text"
          class="cyber-input"
          placeholder="새 폴더 이름..."
          bind:value={newFolderName}
          aria-label="새 폴더 이름"
        />
        <button type="submit" class="btn btn-sm btn-cyber touch-target" disabled={creatingFolder || !newFolderName.trim()}>
          + 생성
        </button>
      </form>
    {:else}
      <button
        type="button"
        class="btn btn-sm btn-ghost all-filter-btn"
        class:is-selected={translationsStore.selectedFolder === null}
        onclick={() => (translationsStore.selectedFolder = null)}
      >
        전체 작품 ({translationsStore.visibleFolderEntries.length}) 보기
      </button>
    {/if}
  </div>

  <div class="explorer-tree" bind:this={treeEl}>
    {#if translationsStore.isLoadingTree || translationsStore.isLoadingMode}
      <div class="tree-empty font-mono">데이터 스캔 중...</div>
    {:else if translationsStore.visibleFolderEntries.length === 0}
      <div class="tree-empty">표시할 작품이 없습니다.</div>
    {:else}
      {#each translationsStore.visibleFolderEntries as folder (folder.name)}
        {@const isExpanded = translationsStore.expandedFolders.has(folder.name)}
        {@const isFolderSelected = translationsStore.selectedFolder === folder.name}
        <div class="folder-block" data-folder-name={folder.name}>
          <div
            class="folder-header touch-target"
            class:is-selected={isFolderSelected}
            class:is-match-pulsed={pulsedFolder === folder.name}
            role="button"
            tabindex="0"
            onclick={() => {
              cyberSound.play('click');
              if (translationsStore.viewMode === 'all') {
                translationsStore.toggleFolderExpand(folder.name);
                if (translationsStore.expandedFolders.has(folder.name)) {
                  void ensureBookHealth(folder.name);
                }
              } else {
                translationsStore.selectedFolder =
                  translationsStore.selectedFolder === folder.name ? null : folder.name;
              }
            }}
            onkeydown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                if (translationsStore.viewMode === 'all') {
                  translationsStore.toggleFolderExpand(folder.name);
                  if (translationsStore.expandedFolders.has(folder.name)) {
                    void ensureBookHealth(folder.name);
                  }
                } else translationsStore.selectedFolder = folder.name;
              }
            }}
          >
            {#if translationsStore.viewMode === 'all'}
              <span class="material-icons chev">{isExpanded ? 'expand_more' : 'chevron_right'}</span>
            {:else}
              <span class="material-icons chev">folder_open</span>
            {/if}

            {#if editingFolder === folder.name}
              <input
                type="text"
                class="cyber-input rename-input"
                bind:value={renameValue}
                onclick={(e) => e.stopPropagation()}
                onkeydown={(e) => {
                  if (e.key === 'Enter') void commitRename(folder.name);
                  else if (e.key === 'Escape') editingFolder = null;
                }}
                onblur={() => void commitRename(folder.name)}
              />
            {:else}
              <span class="folder-name" title={folder.name}>{folder.name}</span>
              {#if translationsStore.activeSearchQuery && folder.totalItems > 0}
                <span class="novel-match-lamp" title={`검색 일치 ${folder.totalItems}단락 (${folder.episodes.length}화)`}>
                  <span class="match-pulse-dot"></span>
                  일치 {folder.totalItems}단락 ({folder.episodes.length}화)
                </span>
              {:else}
                <span class="folder-count font-mono">
                  {translationsStore.viewMode === 'all' ? `${folder.episodes.length}화` : `${folder.totalItems}건`}
                </span>
              {/if}
              <div class="folder-actions">
                <button
                  type="button"
                  class="folder-icon-btn select-all-btn"
                  title="작품 전체 단락 선택"
                  aria-label={`${folder.name} 전체 단락 선택`}
                  disabled={translationsStore.loadingSelectFolder === folder.name}
                  onclick={(e) => {
                    e.stopPropagation();
                    void translationsStore.selectFolderAll(folder.name);
                  }}
                >
                  <span class="material-icons" style="font-size:14px">
                    {translationsStore.loadingSelectFolder === folder.name ? 'sync' : 'done_all'}
                  </span>
                </button>
                <button
                  type="button"
                  class="folder-icon-btn settings-btn"
                  title="작품 통합 설정 (구분자·워처·EPUB·삽화)"
                  aria-label={`${folder.name} 작품 통합 설정`}
                  onclick={(e) => {
                    e.stopPropagation();
                    appStore.openBookSettings(folder.name);
                  }}
                >
                  <span class="material-icons" style="font-size:14px">tune</span>
                </button>
                {#if translationsStore.viewMode === 'all'}
                  <button
                    type="button"
                    class="folder-icon-btn rename-btn"
                    title="폴더 이름 변경"
                    aria-label={`${folder.name} 이름 변경`}
                    onclick={(e) => startRename(folder.name, e)}
                  >
                    <span class="material-icons" style="font-size:14px">edit</span>
                  </button>
                  <button
                    type="button"
                    class="folder-icon-btn delete-folder-btn"
                    title="폴더 삭제"
                    aria-label={`${folder.name} 폴더 삭제`}
                    disabled={deletingFolder === folder.name}
                    onclick={(e) => void handleDeleteFolder(folder.name, e)}
                  >
                    <span class="material-icons" style="font-size:14px">delete_outline</span>
                  </button>
                {/if}
              </div>
            {/if}
          </div>

          {#if translationsStore.viewMode === 'all' && isExpanded}
            <ul class="episode-list">
              {#each folder.episodes as ep (ep.url)}
                {@const isEpActive =
                  translationsStore.selectedFolder === folder.name && translationsStore.selectedUrl === ep.url}
                {@const isApplied = translationsStore.appliedUrlsSet.has(normalizeUrlKey(ep.url))}
                {@const health = healthByFolder[folder.name]?.[normalizeUrlKey(ep.url)]}
                <li>
                  <button
                    type="button"
                    class="ep-item"
                    class:is-active={isEpActive}
                    class:is-health-good={health?.grade === 'good'}
                    class:is-health-hdtrans={health?.grade === 'hdtrans'}
                    class:is-health-warn={health?.grade === 'warn'}
                    class:is-health-bad={health?.grade === 'bad'}
                    onclick={() => {
                      cyberSound.play('click');
                      void translationsStore.selectEpisode(folder.name, ep.url);
                    }}
                    title={health ? `${ep.title || ep.url} · ${health.summary_tooltip}` : ep.title || ep.url}
                  >
                    <span class="ep-dot" class:is-applied={isApplied} title={isApplied ? '적용됨' : '미적용'}></span>
                    <span class="ep-title">{ep.title || ep.url}</span>
                    <span class="ep-cnt font-mono" class:is-search-hit={Boolean(translationsStore.activeSearchQuery)}>
                      {translationsStore.activeSearchQuery ? `${ep.item_count}건` : ep.item_count}
                    </span>
                  </button>
                </li>
              {/each}
            </ul>
          {/if}
        </div>
      {/each}
    {/if}
  </div>
</aside>

<style>
  .explorer-pane {
    width: 340px;
    flex-shrink: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .explorer-top {
    padding: 12px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .mode-tabs {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 5px;
  }

  .mode-tab {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    padding: 6px 6px;
    border-radius: var(--radius-sm);
    font-size: 12px;
    font-weight: 700;
    border: 1px solid var(--border-subtle);
    background: var(--surface-tile);
    color: var(--text-secondary);
  }

  .mode-tab.is-active {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
    color: var(--accent-cyan);
  }

  .mode-tab-amber.is-active {
    background: var(--tint-amber);
    border-color: var(--border-amber);
    color: var(--accent-amber);
  }

  .mode-tab-ruby.is-active {
    background: var(--tint-ruby);
    border-color: var(--border-danger);
    color: var(--accent-ruby);
  }

  .search-row {
    display: flex;
    gap: 6px;
  }

  .search-box-wrap {
    flex: 1;
    position: relative;
    display: flex;
    align-items: center;
  }

  .search-ic {
    position: absolute;
    left: 9px;
    font-size: 16px;
    color: var(--text-muted);
    pointer-events: none;
  }

  .search-input {
    padding-left: 30px;
    font-size: 12.5px;
  }

  .search-status-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 4px 8px;
    border-radius: var(--radius-sm);
    background: var(--tint-cyan);
    color: var(--accent-cyan);
    font-size: 11.5px;
  }

  .library-split-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 6px;
  }

  .split-pill {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: 5px;
    padding: 5px 8px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-subtle);
    background: var(--surface-original);
    color: var(--text-secondary);
    font-size: 12px;
    font-weight: 600;
  }

  .split-pill.is-active {
    background: var(--tint-blue);
    border-color: var(--accent-blue);
    color: var(--text-primary);
  }

  .split-pill-purple.is-active {
    background: var(--tint-purple);
    border-color: var(--border-purple);
    color: var(--accent-purple);
  }

  .create-folder-row {
    display: flex;
    gap: 6px;
  }

  .all-filter-btn {
    width: 100%;
    justify-content: flex-start;
    border-color: var(--border-subtle);
  }

  .all-filter-btn.is-selected {
    border-color: var(--border-cyber);
    background: var(--tint-cyan);
    color: var(--accent-cyan);
  }

  .explorer-tree {
    flex: 1;
    overflow-y: auto;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .tree-empty {
    padding: 32px 12px;
    text-align: center;
    color: var(--text-muted);
    font-size: 12.5px;
  }

  .folder-block {
    display: flex;
    flex-direction: column;
  }

  .folder-header {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 7px 8px;
    border-radius: var(--radius-sm);
    cursor: pointer;
    border: 1px solid transparent;
    transition: background-color 0.12s ease, border-color 0.12s ease;
  }

  .folder-header:hover {
    background: var(--surface-row-hover);
  }

  .folder-header.is-selected {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
  }

  .chev {
    font-size: 18px;
    color: var(--text-muted);
    flex-shrink: 0;
  }

  .folder-name {
    flex: 1;
    font-size: 13px;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .folder-count {
    font-size: 11px;
    color: var(--text-muted);
    flex-shrink: 0;
  }

  .folder-actions {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex-shrink: 0;
  }

  .folder-icon-btn {
    opacity: 0;
    color: var(--text-muted);
    padding: 2px;
    border-radius: 4px;
    transition: opacity 0.12s ease, color 0.12s ease;
  }

  .folder-header:hover .folder-icon-btn,
  .folder-header:focus-within .folder-icon-btn,
  .folder-header.is-selected .folder-icon-btn {
    opacity: 1;
  }

  .rename-btn:hover {
    color: var(--accent-cyan);
  }

  .delete-folder-btn:hover:not(:disabled) {
    color: var(--accent-ruby);
  }

  @media (hover: none) {
    .folder-icon-btn {
      opacity: 1;
    }
  }

  .rename-input {
    padding: 3px 6px;
    font-size: 12.5px;
  }

  .episode-list {
    margin: 2px 0 6px 18px;
    padding-left: 8px;
    border-left: 1px dashed var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .ep-item {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 6px 8px;
    border-radius: var(--radius-sm);
    text-align: left;
    font-size: 12.5px;
    color: var(--text-secondary);
    border: 1px solid transparent;
    border-left: 3px solid transparent;
  }

  .ep-item:hover {
    background: var(--surface-row-hover);
    color: var(--text-primary);
  }

  .ep-item.is-active {
    background: var(--tint-blue);
    border-color: color-mix(in srgb, var(--accent-blue) 45%, transparent);
    color: var(--text-primary);
    font-weight: 600;
  }

  .ep-item.is-health-good {
    border-left-color: var(--accent-emerald);
  }

  .ep-item.is-health-hdtrans {
    border-left-color: var(--accent-blue);
  }

  .ep-item.is-health-warn {
    border-left-color: var(--accent-amber);
  }

  .ep-item.is-health-bad {
    border-left-color: var(--accent-ruby);
  }

  .ep-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--border-subtle);
    flex-shrink: 0;
  }

  .ep-dot.is-applied {
    background: var(--accent-emerald);
    box-shadow: 0 0 6px var(--accent-emerald);
  }

  .ep-title {
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ep-cnt {
    font-size: 11px;
    color: var(--text-muted);
    flex-shrink: 0;
  }

  .ep-cnt.is-search-hit {
    color: var(--accent-cyan);
    font-weight: 700;
  }

  .search-summary-info {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    flex: 1;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .search-q-tag {
    color: var(--accent-cyan);
    font-weight: 700;
    max-width: 90px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .match-pos {
    color: var(--accent-amber);
  }

  .search-jump-actions {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    flex-shrink: 0;
  }

  .folder-header.is-match-pulsed {
    border-color: var(--accent-cyan);
    box-shadow: 0 0 14px rgba(34, 211, 238, 0.35);
    animation: matchPulseGlow 1.3s ease;
  }

  @keyframes matchPulseGlow {
    0% {
      background: rgba(34, 211, 238, 0.25);
    }
    100% {
      background: var(--tint-cyan);
    }
  }

  .select-all-btn:hover {
    color: var(--accent-emerald);
  }

  .settings-btn:hover {
    color: var(--accent-amber);
  }

  @media (max-width: 1024px) {
    .explorer-pane {
      width: 280px;
    }
  }
</style>
