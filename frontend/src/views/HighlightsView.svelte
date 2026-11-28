<script lang="ts">
  import { onMount } from 'svelte';
  import { apiGet, apiPost, type HighlightItem } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { router } from '../lib/router.svelte';
  import { toast } from '../lib/toast.svelte';

  let items = $state<HighlightItem[]>([]);
  let drafts = $state<Record<number, string>>({});
  let loading = $state(false);
  let savingId = $state<number | null>(null);

  async function loadList() {
    loading = true;
    try {
      const list = await apiGet<HighlightItem[]>(`/api/highlights?is_resolved=0&t=${Date.now()}`);
      items = list;
      appStore.highlightsCount = list.length;
      const nextDrafts: Record<number, string> = {};
      for (const it of list) {
        nextDrafts[it.id] = it.translated || '';
      }
      drafts = nextDrafts;
    } catch (err) {
      toast.show(`마킹 목록 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  onMount(() => {
    void loadList();
  });

  async function saveAndResolve(item: HighlightItem) {
    const nextText = (drafts[item.id] ?? '').trim();
    if (!nextText) {
      toast.show('번역문을 입력해주세요.', 'warning');
      return;
    }
    savingId = item.id;
    try {
      await apiPost('/translations/upsert', [
        {
          url: item.url,
          pid: item.pid,
          original: item.original,
          translated: nextText,
          folderName: item.book_name,
          title: item.chapter_title,
          timestamp: Math.floor(Date.now() / 1000),
        },
      ]);
      await apiPost('/api/highlights/resolve', { id: item.id });
      items = items.filter((it) => it.id !== item.id);
      appStore.highlightsCount = items.length;
      translationsStore.episodeCache = new Map();
      toast.show('번역 수정 및 마킹 해결이 완료되었습니다.', 'success');
    } catch (err) {
      toast.show(`저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      savingId = null;
    }
  }

  async function jumpToBrowser(item: HighlightItem) {
    router.navigate('translations');
    await translationsStore.jumpToHighlight(item.book_name, item.url, item.pid);
  }
</script>

<div class="highlights-view">
  <header class="view-head cyber-panel">
    <div class="head-info">
      <span class="cyber-badge badge-amber">수정 대기 {items.length}건</span>
      <p class="head-desc">태블릿/모바일 독서 중 롱프레스 마킹한 문장을 원문과 대조해 즉시 수정하거나 본문 행으로 이동합니다.</p>
    </div>
    <button type="button" class="btn btn-sm btn-cyber touch-target" onclick={() => void loadList()} disabled={loading}>
      🔄 새로고침
    </button>
  </header>

  <div class="highlights-list">
    {#if loading && items.length === 0}
      <div class="empty-box cyber-panel font-mono">수정 대기 마킹 불러오는 중...</div>
    {:else if items.length === 0}
      <div class="empty-box cyber-panel">
        <span class="material-icons" style="font-size:40px; color:var(--accent-emerald)">check_circle</span>
        <strong>수정 대기 중인 마킹이 없습니다.</strong>
        <p>태블릿에서 독서 중 어색한 문장을 마킹하면 이곳에 실시간으로 표시됩니다.</p>
      </div>
    {:else}
      {#each items as item (item.id)}
        <article class="hl-card cyber-panel">
          <div class="hl-head">
            <div class="hl-meta">
              <span class="cyber-badge badge-amber">{item.book_name}</span>
              <span class="hl-ep">{item.chapter_title}</span>
              <span class="font-mono hl-pid">({item.pid})</span>
            </div>
            <button type="button" class="btn btn-xs btn-cyber" onclick={() => void jumpToBrowser(item)}>
              🔗 본문 행 점프
            </button>
          </div>

          <div class="hl-original font-jp">
            <span class="ori-tag">[원문]</span> {item.original}
          </div>

          <div class="hl-edit-row">
            <textarea
              class="cyber-textarea"
              rows={2}
              value={drafts[item.id] ?? item.translated}
              oninput={(e) => (drafts[item.id] = (e.currentTarget as HTMLTextAreaElement).value)}
              aria-label="번역문 수정"
            ></textarea>
            <button
              type="button"
              class="btn btn-amber touch-target"
              disabled={savingId === item.id}
              onclick={() => void saveAndResolve(item)}
            >
              {savingId === item.id ? '저장 중...' : '💾 저장 & 해결'}
            </button>
          </div>
        </article>
      {/each}
    {/if}
  </div>
</div>

<style>
  .highlights-view {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow: hidden;
  }

  .view-head {
    padding: 12px 16px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .head-info {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-wrap: wrap;
  }

  .head-desc {
    font-size: 13px;
    color: var(--text-secondary);
  }

  .highlights-list {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 10px;
    padding-right: 4px;
  }

  .empty-box {
    padding: 48px 24px;
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 8px;
    color: var(--text-muted);
    text-align: center;
  }

  .hl-card {
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 9px;
    border-color: var(--border-amber);
  }

  .hl-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }

  .hl-meta {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .hl-ep {
    font-weight: 700;
    font-size: 13.5px;
  }

  .hl-pid {
    font-size: 11.5px;
    color: var(--text-muted);
  }

  .hl-original {
    padding: 8px 11px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border-left: 3px solid var(--accent-cyan);
    font-size: 13px;
    color: var(--text-secondary);
    line-height: 1.55;
  }

  .ori-tag {
    color: var(--accent-cyan);
    font-weight: 700;
    margin-right: 4px;
  }

  .hl-edit-row {
    display: flex;
    gap: 8px;
    align-items: stretch;
  }
</style>
