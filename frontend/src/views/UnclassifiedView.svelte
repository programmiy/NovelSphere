<script lang="ts">
  import { onMount, untrack } from 'svelte';
  import { get } from 'svelte/store';
  import { createVirtualizer } from '@tanstack/svelte-virtual';
  import { unclassifiedStore } from '../stores/unclassified.svelte';
  import { translationsStore, normalizeUrlKey } from '../stores/translations.svelte';
  import {
    getPlatformTone,
    getUnclassifiedDisplayTitle,
    getUnclassifiedRawTitle,
    type UnclassifiedFilterPreset,
  } from '../lib/unclassifiedUtils';
  import { formatCompactChars, getDensityMeta } from '../lib/formatMetrics';
  import type { ParagraphRowHandlers, RetranslateEngine } from '../lib/paragraphHandlers';
  import { confirmStore } from '../lib/confirm.svelte';
  import { toast } from '../lib/toast.svelte';
  import { cyberSound } from '../lib/fx/sound';
  import DotMatrixLoader from '../lib/fx/DotMatrixLoader.svelte';
  import ParagraphRow from '../components/translations/ParagraphRow.svelte';
  import SimilarDock from '../components/translations/SimilarDock.svelte';

  let editingNovelTitle = $state(false);
  let novelTitleDraft = $state('');
  let newFolderInput = $state('');
  let existingFolderSelect = $state('');
  let lastSyncedKey = $state('');

  let editingEpTitle = $state(false);
  let epTitleDraft = $state('');
  let bulkMoveTarget = $state('');
  let bulkWorking = $state(false);
  let scrollEl: HTMLDivElement | undefined = $state();

  const rowHandlers: ParagraphRowHandlers = {
    isSelected: (id) => unclassifiedStore.selectedIds.has(id),
    onToggleSelect: (id) => unclassifiedStore.toggleSelectId(id),
    onSave: (item, nextText) => unclassifiedStore.saveParagraph(item, nextText),
    onRetranslate: (item, engine = 'gemini') => unclassifiedStore.retranslateParagraph(item, engine),
    onDelete: (ids) => unclassifiedStore.deleteParagraphs(ids),
    onExclude: (ids) => unclassifiedStore.excludeParagraphs(ids),
    showAbnormalActions: false,
  };

  const novel = $derived(unclassifiedStore.selectedNovel);
  const selectedEp = $derived(unclassifiedStore.selectedEpisode);
  const items = $derived(unclassifiedStore.currentItems);
  const epKrChars = $derived(
    items.length > 0
      ? items.reduce((sum, it) => sum + (it.translated?.length ?? 0), 0)
      : (selectedEp?.kr_chars ?? 0)
  );
  const epJpChars = $derived(
    items.length > 0
      ? items.reduce((sum, it) => sum + (it.original?.length ?? 0), 0)
      : (selectedEp?.jp_chars ?? 0)
  );
  const epDensity = $derived(
    getDensityMeta(
      epKrChars,
      epJpChars,
      items.length > 0 ? items.length : (selectedEp?.paragraph_count ?? 0)
    )
  );
  const selectedCount = $derived(unclassifiedStore.selectedIds.size);
  const allSelected = $derived(
    items.length > 0 && items.every((it) => unclassifiedStore.selectedIds.has(it.id))
  );
  const isEpApplied = $derived(
    selectedEp ? translationsStore.appliedUrlsSet.has(normalizeUrlKey(selectedEp.url)) : false
  );
  const selectableFolders = $derived(
    translationsStore.folders.filter((f) => f.name && f.name !== '폴더 추가 대기 상태')
  );

  $effect(() => {
    if (!novel) {
      lastSyncedKey = '';
      return;
    }
    const key = `${novel.work_id}::${novel.custom_folder_name ?? ''}::${novel.novel_title}::${novel.matched_existing_folder ?? ''}`;
    if (key !== lastSyncedKey) {
      lastSyncedKey = key;
      editingNovelTitle = false;
      newFolderInput = novel.custom_folder_name || novel.novel_title;
      existingFolderSelect = novel.matched_existing_folder || '';
    }
  });

  $effect(() => {
    void selectedEp?.url;
    editingEpTitle = false;
  });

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

  function measureRow(node: HTMLDivElement, _index: number) {
    get(virtualizer).measureElement(node);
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

  onMount(() => {
    void unclassifiedStore.loadNovels();
    if (translationsStore.folders.length === 0) {
      void translationsStore.loadTreeSummary();
    }
  });

  async function submitNovelTitle() {
    if (!novel || !novelTitleDraft.trim()) return;
    const ok = await unclassifiedStore.renameNovel(novel.work_id, novelTitleDraft);
    if (ok) editingNovelTitle = false;
  }

  async function savePreset(clear = false) {
    if (!novel) return;
    if (!clear && !newFolderInput.trim()) {
      toast.show('예약 저장할 폴더 이름을 입력해주세요.', 'warning');
      return;
    }
    await unclassifiedStore.saveCustomFolderName(
      novel.work_id,
      novel.work_url,
      clear ? '' : newFolderInput
    );
  }

  async function handleAssign(targetFolder: string) {
    if (!novel) return;
    const clean = targetFolder.trim();
    if (!clean) {
      toast.show('대상 폴더를 지정해주세요.', 'warning');
      return;
    }
    const ok = await confirmStore.ask({
      title: '미분류 소설 폴더 귀속',
      message: `'${novel.novel_title}'의 모든 미분류 회차(${novel.total_episodes}화, ${novel.total_paragraphs.toLocaleString()}단락)를 '${clean}' 폴더로 등록하시겠습니까?`,
      confirmText: '등록 및 귀속',
    });
    if (!ok) return;
    await unclassifiedStore.assignFolder(novel.work_id, novel.work_url, clean);
  }

  async function handleDeleteNovel() {
    if (!novel) return;
    const ok = await confirmStore.ask({
      title: '미분류 소설 전체 삭제',
      message: `정말로 '${novel.novel_title}'의 미분류 번역 ${novel.total_paragraphs.toLocaleString()}개 단락을 영구 삭제하시겠습니까?`,
      confirmText: '전체 삭제',
      danger: true,
    });
    if (!ok) return;
    await unclassifiedStore.deleteNovel(novel.work_id, novel.work_url);
  }

  async function commitEpTitle() {
    if (!selectedEp || !epTitleDraft.trim()) return;
    const ok = await unclassifiedStore.renameEpisodeTitle(selectedEp.url, epTitleDraft);
    if (ok) editingEpTitle = false;
  }

  async function handleBulkMove() {
    if (!bulkMoveTarget || selectedCount === 0) return;
    const ok = await confirmStore.ask({
      title: '선택 단락 폴더 이동',
      message: `선택한 ${selectedCount}개 단락을 '${bulkMoveTarget}' 폴더로 이동하시겠습니까?`,
      confirmText: '이동',
    });
    if (!ok) return;
    bulkWorking = true;
    await unclassifiedStore.moveParagraphsToFolder(
      Array.from(unclassifiedStore.selectedIds),
      bulkMoveTarget
    );
    bulkMoveTarget = '';
    bulkWorking = false;
  }

  async function handleBulkRetranslate(engine: RetranslateEngine = 'gemini') {
    const label = engine === 'hdtrans' ? 'hdTrans (0-RPD)' : '고성능 AI 모델';
    const ok = await confirmStore.ask({
      title: `일괄 ${label} 재번역`,
      message: `선택한 ${selectedCount}개의 단락을 ${label}로 일괄 재번역하시겠습니까?`,
      confirmText: '재번역 시작',
    });
    if (!ok) return;
    bulkWorking = true;
    await unclassifiedStore.bulkRetranslateSelected(engine);
    bulkWorking = false;
  }

  function handleBulkCopyOriginals() {
    const idSet = unclassifiedStore.selectedIds;
    const list = items.filter((it) => idSet.has(it.id) && it.original).map((it) => it.original);
    if (list.length === 0) {
      toast.show('복사할 원문이 없습니다.', 'warning');
      return;
    }
    void navigator.clipboard.writeText(list.join('\n\n'));
    toast.show(`${list.length}개 단락의 원문이 클립보드에 복사되었습니다.`, 'success');
  }

  async function handleBulkExclude() {
    const ok = await confirmStore.ask({
      title: '선택 단락 영구 제외',
      message: `선택한 ${selectedCount}개 문장을 번역에서 영구 제외하고 삭제하시겠습니까?`,
      confirmText: '제외 및 삭제',
      danger: true,
    });
    if (!ok) return;
    await unclassifiedStore.excludeParagraphs(Array.from(unclassifiedStore.selectedIds));
  }

  async function handleBulkDelete() {
    const ok = await confirmStore.ask({
      title: '선택 단락 삭제',
      message: `선택한 ${selectedCount}개의 번역을 삭제하시겠습니까?`,
      confirmText: '삭제',
      danger: true,
    });
    if (!ok) return;
    await unclassifiedStore.deleteParagraphs(Array.from(unclassifiedStore.selectedIds));
  }
</script>

<div class="unclassified-view">
  <aside class="master-pane cyber-panel" aria-label="미분류 소설 목록">
    <div class="master-head">
      <div class="master-title-row">
        <span
          class="cyber-badge badge-cyan"
          title={`미분류 총 ${unclassifiedStore.novels.length}개 작품 · ${unclassifiedStore.totalParagraphs.toLocaleString()}단락 · 한글 ${unclassifiedStore.totalKrChars.toLocaleString()}자 (원문 ${unclassifiedStore.totalJpChars.toLocaleString()}자)`}
        >
          {unclassifiedStore.novels.length}작품 · {unclassifiedStore.totalParagraphs.toLocaleString()}단락 · {formatCompactChars(unclassifiedStore.totalKrChars)}
        </span>
        <button
          type="button"
          class="btn btn-xs btn-cyber touch-target"
          onclick={() => {
            cyberSound.play('click');
            void unclassifiedStore.loadNovels({ clearCache: true });
          }}
          disabled={unclassifiedStore.loading}
          title="미분류 목록 새로고침"
        >
          🔄
        </button>
      </div>

      <input
        type="search"
        class="cyber-input"
        placeholder="제목 · 예약명 · 플랫폼 · URL 검색..."
        bind:value={unclassifiedStore.searchQuery}
        aria-label="미분류 소설 검색"
      />

      <div class="preset-filter-row" role="tablist" aria-label="미분류 필터">
        {#each ([
          ['all', `전체 (${unclassifiedStore.novels.length})`],
          ['preset', `🔖 예약 (${unclassifiedStore.presetCount})`],
          ['matched', `✨ 매칭 (${unclassifiedStore.matchedCount})`],
        ] as Array<[UnclassifiedFilterPreset, string]>) as [id, label]}
          <button
            type="button"
            role="tab"
            aria-selected={unclassifiedStore.filterPreset === id}
            class="filter-chip"
            class:is-active={unclassifiedStore.filterPreset === id}
            onclick={() => (unclassifiedStore.filterPreset = id)}
          >
            {label}
          </button>
        {/each}
      </div>
    </div>

    <div class="master-list">
      {#if unclassifiedStore.loading && unclassifiedStore.novels.length === 0}
        <div class="pane-empty font-mono">미분류 소설 스캔 중...</div>
      {:else if unclassifiedStore.filteredNovels.length === 0}
        <div class="pane-empty">
          {unclassifiedStore.searchQuery || unclassifiedStore.filterPreset !== 'all'
            ? '조건에 맞는 미분류 소설이 없습니다.'
            : '미분류 소설이 없습니다.'}
        </div>
      {:else}
        {#each unclassifiedStore.filteredNovels as item (item.work_id)}
          {@const tone = getPlatformTone(item.platform)}
          {@const displayTitle = getUnclassifiedDisplayTitle(item)}
          {@const rawTitle = getUnclassifiedRawTitle(item)}
          {@const hasPreset = Boolean(item.custom_folder_name)}
          <button
            type="button"
            class="novel-card touch-target"
            class:is-active={unclassifiedStore.selectedWorkId === item.work_id}
            onclick={() => {
              cyberSound.play('click');
              void unclassifiedStore.selectNovel(item.work_id);
            }}
          >
            <div class="card-top">
              <span class={`cyber-badge badge-${tone}`}>{item.platform}</span>
              <div class="card-badges">
                {#if item.is_high_density}
                  <span
                    class="cyber-badge badge-purple"
                    title={`고밀도 서술 · 원문 평균 ${item.avg_jp_chars_per_para ?? 0}자/단락 (34자 이상)`}
                  >
                    고밀도
                  </span>
                {/if}
                {#if item.matched_existing_folder}
                  <span
                    class="cyber-badge badge-emerald match-badge"
                    title={`기존 폴더 '${item.matched_existing_folder}'와 일치`}
                  >
                    ✨ {item.matched_existing_folder}
                  </span>
                {/if}
                {#if hasPreset}
                  <span
                    class="cyber-badge badge-amber"
                    title={`예약 폴더명: ${item.custom_folder_name}`}
                  >
                    🔖 예약됨
                  </span>
                {/if}
              </div>
            </div>
            <div class="card-title" class:is-preset={hasPreset} title={displayTitle}>
              {#if hasPreset}🔖 {/if}{displayTitle}
            </div>
            {#if hasPreset}
              <div class="card-sub" title={`원제: ${rawTitle}`}>원제: {rawTitle}</div>
            {/if}
            <div
              class="card-meta font-mono"
              title={`한글 ${(item.total_kr_chars ?? 0).toLocaleString()}자 · 원문 ${(item.total_jp_chars ?? 0).toLocaleString()}자 (원문 평균 ${item.avg_jp_chars_per_para ?? 0}자/단락)`}
            >
              <span>{item.total_episodes}화 · {item.total_paragraphs.toLocaleString()}단락</span>
              <span>
                {formatCompactChars(item.total_kr_chars ?? 0)} · {Math.round(item.avg_kr_chars_per_para ?? 0)}자/단락
              </span>
            </div>
          </button>
        {/each}
      {/if}
    </div>
  </aside>

  <section class="detail-workspace" aria-label="선택된 미분류 소설 작업 공간">
    {#if !novel}
      <div class="detail-empty cyber-panel">
        <span class="material-icons" style="font-size:40px; opacity:0.45">inventory_2</span>
        <p>좌측에서 미분류 소설을 선택하면 회차 목록과 단락 편집기를 확인할 수 있습니다.</p>
      </div>
    {:else}
      <header class="detail-head cyber-panel">
        <div class="detail-title-row">
          <span class={`cyber-badge badge-${getPlatformTone(novel.platform)}`}>{novel.platform}</span>

          {#if editingNovelTitle}
            <input
              type="text"
              class="cyber-input title-edit-inp"
              bind:value={novelTitleDraft}
              onkeydown={(e) => {
                if (e.key === 'Enter') void submitNovelTitle();
                else if (e.key === 'Escape') editingNovelTitle = false;
              }}
            />
            <button
              type="button"
              class="btn btn-xs btn-primary"
              disabled={unclassifiedStore.busy}
              onclick={() => void submitNovelTitle()}
            >
              저장
            </button>
            <button type="button" class="btn btn-xs" onclick={() => (editingNovelTitle = false)}>
              취소
            </button>
          {:else}
            <h2 class="novel-head-title" title={novel.novel_title}>{novel.novel_title}</h2>
            <button
              type="button"
              class="btn btn-xs"
              onclick={() => {
                novelTitleDraft = novel.novel_title;
                editingNovelTitle = true;
              }}
              title="소설 원제 수정"
            >
              ✏️ 제목
            </button>
          {/if}

          <a
            href={novel.work_url}
            target="_blank"
            rel="noopener noreferrer"
            class="btn btn-xs"
            title="원작 소설 웹페이지 열기"
          >
            🔗 원작 홈 ↗
          </a>
          <span
            class="cyber-badge badge-purple"
            title={`한글 ${(novel.total_kr_chars ?? 0).toLocaleString()}자 · 원문 ${(novel.total_jp_chars ?? 0).toLocaleString()}자`}
          >
            {novel.total_episodes}화 · {novel.total_paragraphs.toLocaleString()}단락 · {formatCompactChars(novel.total_kr_chars ?? 0)}
          </span>
          <span
            class={`cyber-badge ${novel.is_high_density ? 'badge-amber' : 'badge-blue'}`}
            title={`문단당 평균 밀도: 한글 ${novel.avg_kr_chars_per_para ?? 0}자 · 원문 ${novel.avg_jp_chars_per_para ?? 0}자/단락`}
          >
            {novel.is_high_density
              ? `🔥 고밀도 · ${Math.round(novel.avg_kr_chars_per_para ?? 0)}자/단락`
              : `평균 ${Math.round(novel.avg_kr_chars_per_para ?? 0)}자/단락`}
          </span>

          <button
            type="button"
            class="btn btn-xs btn-danger delete-novel-btn"
            disabled={unclassifiedStore.busy}
            onclick={() => void handleDeleteNovel()}
            title="이 소설의 모든 미분류 단락 삭제"
          >
            🗑️ 소설 삭제
          </button>
        </div>

        <div class="assign-toolbar">
          {#if novel.matched_existing_folder}
            <button
              type="button"
              class="btn btn-sm btn-emerald smart-merge-btn touch-target"
              disabled={unclassifiedStore.busy}
              onclick={() => void handleAssign(novel.matched_existing_folder!)}
              title={`기존 폴더 '${novel.matched_existing_folder}'(으)로 자동 병합`}
            >
              ✨ '{novel.matched_existing_folder}' 자동 합치기
            </button>
          {/if}

          <div class="action-cluster preset-cluster">
            <input
              type="text"
              class="cyber-input preset-input"
              placeholder="새 폴더 이름 입력 (Enter로 예약)"
              bind:value={newFolderInput}
              onkeydown={(e) => {
                if (e.isComposing) return;
                if (e.key === 'Enter') {
                  e.preventDefault();
                  void savePreset(false);
                }
              }}
            />
            <button
              type="button"
              class="btn btn-sm btn-amber touch-target"
              disabled={unclassifiedStore.busy}
              onclick={() => void savePreset(false)}
              title="입력한 이름을 예약 저장해 두고 추후 원클릭으로 등록"
            >
              {novel.custom_folder_name ? '💾 수정 저장' : '💾 예약'}
            </button>
            {#if novel.custom_folder_name}
              <button
                type="button"
                class="btn btn-sm btn-ghost touch-target"
                disabled={unclassifiedStore.busy}
                onclick={() => void savePreset(true)}
                title="예약된 폴더명 해제"
              >
                ✕
              </button>
            {/if}
            <button
              type="button"
              class="btn btn-sm btn-primary touch-target"
              disabled={unclassifiedStore.busy || !newFolderInput.trim()}
              onclick={() => void handleAssign(novel.custom_folder_name || newFolderInput)}
            >
              {novel.custom_folder_name
                ? `📁 '${novel.custom_folder_name}' 즉시 등록`
                : '📁 새 폴더 등록'}
            </button>
          </div>

          <div class="action-cluster existing-cluster">
            <select
              class="cyber-select existing-select"
              bind:value={existingFolderSelect}
              aria-label="기존 폴더 선택"
            >
              <option value="">기존 폴더 선택...</option>
              {#each selectableFolders as f (f.name)}
                <option value={f.name}>{f.name}</option>
              {/each}
            </select>
            <button
              type="button"
              class="btn btn-sm btn-cyber touch-target"
              disabled={unclassifiedStore.busy || !existingFolderSelect}
              onclick={() => void handleAssign(existingFolderSelect)}
            >
              이동
            </button>
          </div>
        </div>

        {#if novel.custom_folder_name}
          <div class="preset-banner">
            <span class="material-icons" style="font-size:15px">bookmark_added</span>
            <span>예약 저장된 폴더명: <strong>{novel.custom_folder_name}</strong></span>
          </div>
        {/if}
      </header>

      <div class="split-body">
        <aside class="episode-strip cyber-panel" aria-label="미분류 회차 목록">
          <div class="ep-strip-head">
            <span class="font-hud strip-title">회차 ({novel.episodes.length})</span>
            {#if novel.episodes.length > 6}
              <input
                type="search"
                class="cyber-input ep-search-inp"
                placeholder="회차 검색..."
                bind:value={unclassifiedStore.episodeSearch}
                aria-label="회차 목록 검색"
              />
            {/if}
          </div>

          <ul class="ep-strip-list">
            {#each unclassifiedStore.filteredEpisodes as ep, idx (ep.url)}
              {@const isEpActive = unclassifiedStore.selectedEpisodeUrl === ep.url}
              {@const isApplied = translationsStore.appliedUrlsSet.has(normalizeUrlKey(ep.url))}
              <li>
                <button
                  type="button"
                  class="ep-strip-item touch-target"
                  class:is-active={isEpActive}
                  onclick={() => {
                    cyberSound.play('click');
                    void unclassifiedStore.selectEpisode(ep.url);
                  }}
                  title={`${ep.title || ep.url}\n${ep.paragraph_count}단락 · 한글 ${(ep.kr_chars ?? 0).toLocaleString()}자 · 원문 ${(ep.jp_chars ?? 0).toLocaleString()}자 (평균 JP ${ep.avg_jp_chars_per_para ?? 0}자/단락)`}
                >
                  <span class="ep-dot" class:is-applied={isApplied}></span>
                  <span class="ep-strip-title">{ep.title || `제 ${idx + 1}화`}</span>
                  <span class="ep-strip-cnt font-mono" class:is-dense={Boolean(ep.is_high_density)}>
                    {ep.paragraph_count} · {formatCompactChars(ep.kr_chars ?? 0)}
                  </span>
                </button>
              </li>
            {/each}
          </ul>
        </aside>

        <section class="para-editor cyber-panel" aria-label="미분류 단락 편집기">
          {#if selectedEp}
            <header class="ep-editor-head">
              <div class="ep-head-left">
                <label class="select-all-lbl touch-target" title="현재 회차 전체 단락 선택">
                  <input
                    type="checkbox"
                    checked={allSelected}
                    onchange={() => unclassifiedStore.toggleSelectAllCurrent()}
                  />
                </label>

                {#if editingEpTitle}
                  <input
                    type="text"
                    class="cyber-input ep-title-inp"
                    bind:value={epTitleDraft}
                    onkeydown={(e) => {
                      if (e.key === 'Enter') void commitEpTitle();
                      else if (e.key === 'Escape') editingEpTitle = false;
                    }}
                  />
                  <button type="button" class="btn btn-xs btn-primary" onclick={() => void commitEpTitle()}>
                    저장
                  </button>
                  <button type="button" class="btn btn-xs" onclick={() => (editingEpTitle = false)}>
                    취소
                  </button>
                {:else}
                  <h3 class="ep-head-title" title={selectedEp.title || selectedEp.url}>
                    {selectedEp.title || selectedEp.url}
                  </h3>
                  <button
                    type="button"
                    class="btn btn-xs btn-ghost"
                    onclick={() => {
                      epTitleDraft = selectedEp.title || selectedEp.url;
                      editingEpTitle = true;
                    }}
                    title="회차 제목 수정"
                  >
                    ✏️
                  </button>
                {/if}
              </div>

              <div class="ep-head-right">
                <span
                  class="cyber-badge badge-cyan"
                  title={`한글 ${epKrChars.toLocaleString()}자 · 원문 ${epJpChars.toLocaleString()}자`}
                >
                  {items.length}단락 · {epKrChars.toLocaleString()}자
                </span>
                <span
                  class={`cyber-badge ${epDensity.isHighDensity ? 'badge-amber' : 'badge-blue'}`}
                  title={`문단당 평균 밀도: 한글 ${epDensity.avgKr}자 · 원문 ${epDensity.avgJp}자/단락`}
                >
                  {epDensity.isHighDensity
                    ? `🔥 고밀도 ${Math.round(epDensity.avgKr)}자/단락`
                    : `${Math.round(epDensity.avgKr)}자/단락`}
                </span>
                <button
                  type="button"
                  class="btn btn-sm touch-target"
                  class:btn-emerald={isEpApplied}
                  onclick={() => {
                    cyberSound.play('toggle');
                    void translationsStore.toggleApplyUrl(selectedEp.url);
                  }}
                >
                  {isEpApplied ? '✅ 적용됨' : '⬜ 미적용'}
                </button>
                <a
                  href={selectedEp.url}
                  target="lanovel_novel_reader"
                  rel="noopener noreferrer"
                  class="btn btn-sm touch-target"
                >
                  🔗 원본 ↗
                </a>
                <button
                  type="button"
                  class="btn btn-sm btn-ghost touch-target"
                  onclick={() => void unclassifiedStore.selectEpisode(selectedEp.url, true)}
                  title="회차 단락 새로고침"
                >
                  <span class="material-icons" style="font-size:17px">refresh</span>
                </button>
              </div>
            </header>
          {/if}

          <div class="virtual-viewport" bind:this={scrollEl}>
            {#if unclassifiedStore.loadingEpUrl}
              <div class="center-state">
                <DotMatrixLoader label="미분류 단락을 불러오는 중..." />
              </div>
            {:else if unclassifiedStore.episodeError}
              <div class="center-state error-state">
                <p>단락 로딩 실패: {unclassifiedStore.episodeError}</p>
              </div>
            {:else if items.length === 0}
              <div class="center-state">
                <p>좌측 회차 목록에서 회차를 선택해주세요.</p>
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
                      <ParagraphRow {item} handlers={rowHandlers} />
                    </div>
                  {/if}
                {/each}
              </div>
            {/if}
          </div>
        </section>
      </div>

      {#if selectedCount > 0}
        <div class="bulk-dock cyber-panel" role="region" aria-label="미분류 선택 단락 일괄 작업">
          <span class="cyber-badge badge-cyan">{selectedCount}개 선택됨</span>
          <button
            type="button"
            class="btn btn-xs btn-ghost"
            onclick={() => unclassifiedStore.clearSelection()}
          >
            선택 해제
          </button>

          <div class="bulk-move">
            <select
              class="cyber-select move-select"
              bind:value={bulkMoveTarget}
              aria-label="선택 단락 이동 대상 폴더"
            >
              <option value="">폴더로 부분 이동...</option>
              {#each selectableFolders as f (f.name)}
                <option value={f.name}>{f.name}</option>
              {/each}
            </select>
            <button
              type="button"
              class="btn btn-xs btn-cyber"
              disabled={!bulkMoveTarget || bulkWorking}
              onclick={() => void handleBulkMove()}
            >
              이동
            </button>
          </div>

          <button
            type="button"
            class="btn btn-xs btn-amber"
            disabled={bulkWorking}
            onclick={() => void handleBulkRetranslate('gemini')}
          >
            {bulkWorking ? '⏳ 진행 중...' : '🔄 일괄 재번역'}
          </button>
          <button
            type="button"
            class="btn btn-xs btn-cyber"
            disabled={bulkWorking}
            onclick={() => void handleBulkRetranslate('hdtrans')}
            title="AI 쿼터를 소모하지 않는 hdTrans 일괄 재번역"
          >
            ⚡ hdTrans 일괄
          </button>
          <button type="button" class="btn btn-xs" onclick={handleBulkCopyOriginals}>
            📋 원문 복사
          </button>
          <button type="button" class="btn btn-xs" onclick={() => void handleBulkExclude()}>
            🚫 제외
          </button>
          <button type="button" class="btn btn-xs btn-danger" onclick={() => void handleBulkDelete()}>
            🗑️ 삭제
          </button>
        </div>
      {/if}

      <SimilarDock />
    {/if}
  </section>
</div>

<style>
  .unclassified-view {
    height: 100%;
    display: flex;
    gap: 12px;
    overflow: hidden;
  }

  .master-pane {
    width: 300px;
    flex-shrink: 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .master-head {
    padding: 12px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .master-title-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }

  .preset-filter-row {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 4px;
  }

  .filter-chip {
    padding: 5px 4px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-subtle);
    background: var(--surface-tile);
    color: var(--text-secondary);
    font-size: 11px;
    font-weight: 600;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .filter-chip.is-active {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
    color: var(--accent-cyan);
  }

  .master-list {
    flex: 1;
    overflow-y: auto;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .novel-card {
    text-align: left;
    padding: 10px 11px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 5px;
    min-width: 0;
  }

  .novel-card:hover {
    border-color: var(--border-cyber);
  }

  .novel-card.is-active {
    background: var(--tint-cyan);
    border-color: var(--accent-cyan);
    box-shadow: var(--glow-cyan);
  }

  .card-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 4px;
    min-width: 0;
  }

  .card-badges {
    display: flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    overflow: hidden;
  }

  .match-badge {
    max-width: 124px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .card-title {
    font-size: 13px;
    font-weight: 700;
    line-height: 1.35;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .card-title.is-preset {
    color: var(--accent-amber);
  }

  .card-sub {
    font-size: 11px;
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .card-meta {
    display: flex;
    justify-content: space-between;
    font-size: 11.5px;
    color: var(--text-muted);
  }

  .detail-workspace {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 10px;
    overflow: hidden;
  }

  .detail-empty {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    color: var(--text-muted);
    text-align: center;
    padding: 32px;
  }

  .detail-head {
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    flex-shrink: 0;
    min-width: 0;
  }

  .detail-title-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    min-width: 0;
  }

  .novel-head-title {
    font-size: 15px;
    font-weight: 700;
    flex: 1 1 200px;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title-edit-inp {
    flex: 1 1 220px;
    max-width: 420px;
    min-width: 0;
  }

  .delete-novel-btn {
    margin-left: auto;
  }

  .assign-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    min-width: 0;
  }

  .smart-merge-btn {
    max-width: 280px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .action-cluster {
    display: flex;
    align-items: center;
    gap: 5px;
    min-width: 0;
    flex-wrap: wrap;
  }

  .preset-cluster {
    flex: 1 1 320px;
  }

  .preset-input {
    width: 0;
    flex: 1 1 160px;
    min-width: 140px;
  }

  .existing-cluster {
    flex: 0 1 280px;
  }

  .existing-select {
    width: 0;
    flex: 1 1 160px;
    min-width: 140px;
    max-width: 220px;
  }

  .preset-banner {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 5px 10px;
    border-radius: var(--radius-sm);
    background: var(--tint-amber);
    border: 1px dashed var(--border-amber);
    color: var(--accent-amber);
    font-size: 12px;
  }

  .split-body {
    flex: 1;
    min-height: 0;
    display: flex;
    gap: 10px;
    overflow: hidden;
  }

  .episode-strip {
    width: 245px;
    flex-shrink: 0;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .ep-strip-head {
    padding: 10px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .strip-title {
    font-size: 12px;
    font-weight: 700;
    color: var(--text-muted);
  }

  .ep-search-inp {
    padding: 5px 8px;
    font-size: 12px;
  }

  .ep-strip-list {
    flex: 1;
    overflow-y: auto;
    padding: 6px;
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .ep-strip-item {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 7px 8px;
    border-radius: var(--radius-sm);
    text-align: left;
    font-size: 12.5px;
    color: var(--text-secondary);
    border: 1px solid transparent;
  }

  .ep-strip-item:hover {
    background: var(--surface-row-hover);
    color: var(--text-primary);
  }

  .ep-strip-item.is-active {
    background: var(--tint-blue);
    border-color: color-mix(in srgb, var(--accent-blue) 45%, transparent);
    color: var(--text-primary);
    font-weight: 600;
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

  .ep-strip-title {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ep-strip-cnt {
    font-size: 11px;
    color: var(--text-muted);
    flex-shrink: 0;
  }

  .ep-strip-cnt.is-dense {
    color: var(--accent-amber);
    font-weight: 700;
  }

  .para-editor {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .ep-editor-head {
    padding: 9px 12px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-original);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }

  .ep-head-left {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
    flex: 1;
  }

  .ep-head-title {
    font-size: 13.5px;
    font-weight: 700;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ep-title-inp {
    max-width: 340px;
  }

  .ep-head-right {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }

  .select-all-lbl {
    display: inline-flex;
    align-items: center;
    cursor: pointer;
  }

  .virtual-viewport {
    flex: 1;
    overflow-y: auto;
    padding: 12px;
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
    min-height: 240px;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    color: var(--text-muted);
    text-align: center;
  }

  .error-state {
    color: var(--accent-ruby);
  }

  .bulk-dock {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    padding: 9px 14px;
    border-color: var(--accent-cyan);
    box-shadow: var(--glow-cyan);
    flex-shrink: 0;
  }

  .bulk-move {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  .move-select {
    width: 170px;
    padding: 4px 8px;
    font-size: 12px;
  }

  .pane-empty {
    padding: 32px 14px;
    text-align: center;
    color: var(--text-muted);
    font-size: 12.5px;
  }

  @media (max-width: 1120px) {
    .master-pane {
      width: 248px;
    }

    .episode-strip {
      width: 196px;
    }
  }
</style>
