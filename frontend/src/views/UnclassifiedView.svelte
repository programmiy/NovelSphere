<script lang="ts">
  import { onMount } from 'svelte';
  import {
    apiGet,
    apiPost,
    type EpisodeItem,
    type UnclassifiedNovel,
    type UnclassifiedResponse,
  } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { toast } from '../lib/toast.svelte';
  import { confirmStore } from '../lib/confirm.svelte';
  import ParagraphRow from '../components/translations/ParagraphRow.svelte';

  const LAST_WORK_KEY = 'lanovel:last-unclassified-work-id';

  let loading = $state(false);
  let novels = $state<UnclassifiedNovel[]>([]);
  let totalParagraphs = $state(0);
  let searchQuery = $state('');
  let selectedWorkId = $state<string | null>(null);

  let editingTitle = $state(false);
  let titleDraft = $state('');
  let newFolderInput = $state('');
  let existingFolderSelect = $state('');
  let expandedEpisodeUrls = $state<Set<string>>(new Set());
  let episodeParagraphs = $state<Record<string, EpisodeItem[]>>({});
  let loadingEpUrl = $state<string | null>(null);
  let busy = $state(false);

  const filteredNovels = $derived.by(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return novels;
    return novels.filter(
      (n) =>
        n.novel_title.toLowerCase().includes(q) ||
        (n.matched_existing_folder || '').toLowerCase().includes(q) ||
        n.platform.toLowerCase().includes(q)
    );
  });

  const selectedNovel = $derived.by(
    () => novels.find((n) => n.work_id === selectedWorkId) ?? null
  );

  async function loadNovels() {
    loading = true;
    try {
      const res = await apiGet<UnclassifiedResponse>(`/api/unclassified_novels?t=${Date.now()}`);
      novels = res.novels || [];
      totalParagraphs = res.total_unclassified_paragraphs || 0;
      appStore.unclassifiedCount = res.total_unclassified_novels || novels.length;

      if (!selectedWorkId || !novels.some((n) => n.work_id === selectedWorkId)) {
        let savedId: string | null = null;
        try {
          savedId = localStorage.getItem(LAST_WORK_KEY);
        } catch {}
        const match = novels.find((n) => n.work_id === savedId) ?? novels[0] ?? null;
        if (match) selectNovel(match);
        else selectedWorkId = null;
      } else if (selectedNovel) {
        newFolderInput = selectedNovel.custom_folder_name || selectedNovel.novel_title;
      }
    } catch (err) {
      toast.show(`미분류 목록 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  function selectNovel(novel: UnclassifiedNovel) {
    selectedWorkId = novel.work_id;
    editingTitle = false;
    newFolderInput = novel.custom_folder_name || novel.novel_title;
    existingFolderSelect = novel.matched_existing_folder || '';
    expandedEpisodeUrls = new Set();
    try {
      localStorage.setItem(LAST_WORK_KEY, novel.work_id);
    } catch {}
  }

  onMount(() => {
    void loadNovels();
    if (translationsStore.folders.length === 0) {
      void translationsStore.loadTreeSummary();
    }
  });

  async function toggleEpisode(url: string) {
    const next = new Set(expandedEpisodeUrls);
    if (next.has(url)) {
      next.delete(url);
      expandedEpisodeUrls = next;
      return;
    }
    next.add(url);
    expandedEpisodeUrls = next;
    if (!episodeParagraphs[url]) {
      loadingEpUrl = url;
      try {
        const res = await apiGet<{ items?: EpisodeItem[] }>(
          `/api/unclassified_novels/paragraphs?url=${encodeURIComponent(url)}`
        );
        episodeParagraphs = { ...episodeParagraphs, [url]: res.items || [] };
      } catch (err) {
        toast.show(`단락 로드 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      } finally {
        loadingEpUrl = null;
      }
    }
  }

  async function saveTitle() {
    if (!selectedNovel || !titleDraft.trim()) return;
    busy = true;
    try {
      const res = await apiPost<{ novel_title: string }>('/api/unclassified_novels/rename', {
        work_id: selectedNovel.work_id,
        new_title: titleDraft.trim(),
      });
      selectedNovel.novel_title = res.novel_title;
      novels = [...novels];
      editingTitle = false;
      toast.show('원제가 수정되었습니다.', 'success');
    } catch (err) {
      toast.show(`제목 수정 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  async function saveCustomFolderName(clear = false) {
    if (!selectedNovel) return;
    const val = clear ? '' : newFolderInput.trim();
    if (!clear && !val) {
      toast.show('예약 저장할 폴더 이름을 입력해주세요.', 'warning');
      return;
    }
    busy = true;
    try {
      const res = await apiPost<{ custom_folder_name: string | null; message?: string }>(
        '/api/unclassified_novels/save_custom_folder',
        {
          work_id: selectedNovel.work_id,
          custom_folder_name: val,
          work_url: selectedNovel.work_url,
        }
      );
      selectedNovel.custom_folder_name = res.custom_folder_name;
      novels = [...novels];
      toast.show(res.message || '예약 저장 상태가 업데이트되었습니다.', 'success');
    } catch (err) {
      toast.show(`예약 저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  async function assignFolder(targetFolder: string) {
    if (!selectedNovel) return;
    const clean = targetFolder.trim();
    if (!clean) {
      toast.show('대상 폴더를 지정해주세요.', 'warning');
      return;
    }
    const ok = await confirmStore.ask({
      title: '미분류 소설 폴더 귀속',
      message: `'${selectedNovel.novel_title}'의 모든 미분류 회차(${selectedNovel.total_episodes}화, ${selectedNovel.total_paragraphs}단락)를 '${clean}' 폴더로 등록하시겠습니까?`,
      confirmText: '등록 및 귀속',
    });
    if (!ok) return;

    busy = true;
    try {
      const res = await apiPost<{ message?: string }>('/api/unclassified_novels/assign_folder', {
        work_id: selectedNovel.work_id,
        target_folder: clean,
        work_url: selectedNovel.work_url,
      });
      toast.show(res.message || '폴더 귀속이 완료되었습니다.', 'success');
      selectedWorkId = null;
      await Promise.all([loadNovels(), translationsStore.loadTreeSummary(), appStore.refreshTelemetry()]);
    } catch (err) {
      toast.show(`폴더 귀속 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }

  async function deleteNovel() {
    if (!selectedNovel) return;
    const ok = await confirmStore.ask({
      title: '미분류 소설 전체 삭제',
      message: `'${selectedNovel.novel_title}'의 미분류 번역 단락 ${selectedNovel.total_paragraphs}개를 모두 삭제하시겠습니까?`,
      confirmText: '전체 삭제',
      danger: true,
    });
    if (!ok) return;
    busy = true;
    try {
      const res = await apiPost<{ message?: string }>('/api/unclassified_novels/delete', {
        work_id: selectedNovel.work_id,
        work_url: selectedNovel.work_url,
      });
      toast.show(res.message || '삭제되었습니다.', 'success');
      selectedWorkId = null;
      await Promise.all([loadNovels(), appStore.refreshTelemetry()]);
    } catch (err) {
      toast.show(`삭제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      busy = false;
    }
  }
</script>

<div class="unclassified-view">
  <aside class="master-pane cyber-panel">
    <div class="master-head">
      <div class="master-title-row">
        <span class="cyber-badge badge-cyan">{novels.length}개 소설 · {totalParagraphs.toLocaleString()}단락</span>
        <button type="button" class="btn btn-xs btn-cyber" onclick={() => void loadNovels()} disabled={loading}>
          🔄
        </button>
      </div>
      <input
        type="search"
        class="cyber-input"
        placeholder="소설 제목 검색..."
        bind:value={searchQuery}
        aria-label="미분류 소설 검색"
      />
    </div>

    <div class="master-list">
      {#if loading && novels.length === 0}
        <div class="pane-empty font-mono">미분류 소설 스캔 중...</div>
      {:else if filteredNovels.length === 0}
        <div class="pane-empty">미분류 소설이 없습니다.</div>
      {:else}
        {#each filteredNovels as novel (novel.work_id)}
          <button
            type="button"
            class="novel-card touch-target"
            class:is-active={selectedWorkId === novel.work_id}
            onclick={() => selectNovel(novel)}
          >
            <div class="card-top">
              <span class="cyber-badge badge-purple">{novel.platform}</span>
              {#if novel.matched_existing_folder}
                <span class="cyber-badge badge-emerald">자동 매칭</span>
              {:else if novel.custom_folder_name}
                <span class="cyber-badge badge-amber">이름 예약</span>
              {/if}
            </div>
            <div class="card-title">{novel.novel_title}</div>
            <div class="card-meta font-mono">
              {novel.total_episodes}화 · {novel.total_paragraphs.toLocaleString()}단락
            </div>
          </button>
        {/each}
      {/if}
    </div>
  </aside>

  <section class="detail-pane cyber-panel">
    {#if !selectedNovel}
      <div class="pane-empty">좌측에서 소설을 선택하면 회차 미리보기 및 폴더 귀속 작업을 진행할 수 있습니다.</div>
    {:else}
      <header class="detail-head">
        <div class="detail-title-row">
          <span class="cyber-badge badge-purple">{selectedNovel.platform}</span>
          {#if editingTitle}
            <input type="text" class="cyber-input title-edit-inp" bind:value={titleDraft} />
            <button type="button" class="btn btn-sm btn-primary" disabled={busy} onclick={() => void saveTitle()}>
              저장
            </button>
            <button type="button" class="btn btn-sm" onclick={() => (editingTitle = false)}>취소</button>
          {:else}
            <h2>{selectedNovel.novel_title}</h2>
            <button
              type="button"
              class="btn btn-xs"
              onclick={() => {
                titleDraft = selectedNovel.novel_title;
                editingTitle = true;
              }}
            >
              ✏️ 제목 수정
            </button>
          {/if}
          <a href={selectedNovel.work_url} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
            🔗 원작 홈 ↗
          </a>
        </div>

        <div class="assign-grid">
          {#if selectedNovel.matched_existing_folder}
            <button
              type="button"
              class="btn btn-emerald touch-target"
              disabled={busy}
              onclick={() => void assignFolder(selectedNovel.matched_existing_folder!)}
            >
              ✨ 기존 '{selectedNovel.matched_existing_folder}'로 자동 병합
            </button>
          {/if}

          <div class="action-cluster">
            <input
              type="text"
              class="cyber-input"
              placeholder="새 폴더 이름 입력"
              bind:value={newFolderInput}
            />
            <button
              type="button"
              class="btn btn-sm"
              disabled={busy}
              onclick={() => void saveCustomFolderName(false)}
              title="폴더명 예약 저장"
            >
              💾 예약
            </button>
            {#if selectedNovel.custom_folder_name}
              <button
                type="button"
                class="btn btn-sm btn-ghost"
                disabled={busy}
                onclick={() => void saveCustomFolderName(true)}
                title="예약 해제"
              >
                ✕
              </button>
            {/if}
            <button
              type="button"
              class="btn btn-sm btn-primary"
              disabled={busy || !newFolderInput.trim()}
              onclick={() => void assignFolder(newFolderInput)}
            >
              📁 새 폴더 등록
            </button>
          </div>

          <div class="action-cluster">
            <select class="cyber-select" bind:value={existingFolderSelect} aria-label="기존 폴더 선택">
              <option value="">기존 폴더 선택...</option>
              {#each translationsStore.folders as f (f.name)}
                <option value={f.name}>{f.name}</option>
              {/each}
            </select>
            <button
              type="button"
              class="btn btn-sm btn-cyber"
              disabled={busy || !existingFolderSelect}
              onclick={() => void assignFolder(existingFolderSelect)}
            >
              이동
            </button>
            <button type="button" class="btn btn-sm btn-danger" disabled={busy} onclick={() => void deleteNovel()}>
              🗑️ 전체 삭제
            </button>
          </div>
        </div>
      </header>

      <div class="detail-episodes">
        {#each selectedNovel.episodes as ep (ep.url)}
          {@const isExp = expandedEpisodeUrls.has(ep.url)}
          <div class="ep-acc">
            <button type="button" class="ep-acc-head touch-target" onclick={() => void toggleEpisode(ep.url)}>
              <span class="material-icons">{isExp ? 'expand_more' : 'chevron_right'}</span>
              <span class="ep-acc-title">{ep.title || ep.url}</span>
              <span class="cyber-badge badge-cyan">{ep.paragraph_count}단락</span>
            </button>

            {#if isExp}
              <div class="ep-acc-body">
                {#if loadingEpUrl === ep.url}
                  <div class="pane-empty font-mono">단락 로드 중...</div>
                {:else}
                  {#each episodeParagraphs[ep.url] || [] as item (item.id)}
                    <ParagraphRow {item} />
                  {/each}
                {/if}
              </div>
            {/if}
          </div>
        {/each}
      </div>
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
    width: 320px;
    flex-shrink: 0;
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
  }

  .novel-card:hover {
    border-color: var(--border-cyber);
  }

  .novel-card.is-active {
    background: var(--tint-cyan);
    border-color: var(--accent-cyan);
  }

  .card-top {
    display: flex;
    gap: 5px;
    flex-wrap: wrap;
  }

  .card-title {
    font-size: 13px;
    font-weight: 700;
    line-height: 1.35;
  }

  .card-meta {
    font-size: 11.5px;
    color: var(--text-muted);
  }

  .detail-pane {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    overflow: hidden;
  }

  .detail-head {
    padding: 14px 16px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-original);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .detail-title-row {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .detail-title-row h2 {
    font-size: 16px;
    font-weight: 700;
  }

  .title-edit-inp {
    max-width: 360px;
  }

  .assign-grid {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .action-cluster {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .action-cluster .cyber-input,
  .action-cluster .cyber-select {
    flex: 1;
    min-width: 180px;
  }

  .detail-episodes {
    flex: 1;
    overflow-y: auto;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .ep-acc {
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    overflow: hidden;
  }

  .ep-acc-head {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 9px 12px;
    text-align: left;
  }

  .ep-acc-title {
    flex: 1;
    font-size: 13px;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ep-acc-body {
    padding: 10px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .pane-empty {
    padding: 36px 20px;
    text-align: center;
    color: var(--text-muted);
    font-size: 13px;
  }
</style>
