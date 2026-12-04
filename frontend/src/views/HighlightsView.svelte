<script lang="ts">
  import { onMount } from 'svelte';
  import { apiDelete, apiGet, apiPost, type EpisodeItem, type HighlightItem } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { router } from '../lib/router.svelte';
  import { confirmStore } from '../lib/confirm.svelte';
  import { toast } from '../lib/toast.svelte';

  let items = $state<HighlightItem[]>([]);
  let drafts = $state<Record<number, string>>({});
  let loading = $state(false);
  let savingId = $state<number | null>(null);
  let retranslatingKey = $state<string | null>(null);
  let selectedBook = $state<string>('__all__');

  let contextMap = $state<Map<string, EpisodeItem[]>>(new Map());
  let expandedContextIds = $state<Set<number>>(new Set());
  let loadingContextIds = $state<Set<number>>(new Set());

  const bookCounts = $derived.by(() => {
    const counts = new Map<string, number>();
    for (const it of items) {
      counts.set(it.book_name, (counts.get(it.book_name) || 0) + 1);
    }
    return Array.from(counts.entries()).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'));
  });

  const visibleItems = $derived(
    selectedBook === '__all__' ? items : items.filter((it) => it.book_name === selectedBook)
  );

  function episodeKey(book: string, url: string): string {
    return `${book}::${(url || '').split('#')[0]}`;
  }

  async function loadList() {
    loading = true;
    try {
      const list = await apiGet<HighlightItem[]>(`/api/highlights?is_resolved=0&t=${Date.now()}`);
      items = list;
      appStore.highlightsCount = list.length;
      if (selectedBook !== '__all__' && !list.some((it) => it.book_name === selectedBook)) {
        selectedBook = '__all__';
      }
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

  function getContextSlice(item: HighlightItem): EpisodeItem[] {
    const epList = contextMap.get(episodeKey(item.book_name, item.url));
    if (!epList || epList.length === 0) return [];
    const idx = epList.findIndex((p) => p.pid === item.pid);
    if (idx < 0) return epList.slice(0, 5);
    return epList.slice(Math.max(0, idx - 2), idx + 3);
  }

  async function toggleContext(item: HighlightItem) {
    const nextExp = new Set(expandedContextIds);
    if (nextExp.has(item.id)) {
      nextExp.delete(item.id);
      expandedContextIds = nextExp;
      return;
    }
    nextExp.add(item.id);
    expandedContextIds = nextExp;

    const k = episodeKey(item.book_name, item.url);
    if (contextMap.has(k)) return;

    const nextLoad = new Set(loadingContextIds);
    nextLoad.add(item.id);
    loadingContextIds = nextLoad;
    try {
      const cleanUrl = (item.url || '').split('#')[0];
      const params = new URLSearchParams({ url: cleanUrl, folder: item.book_name });
      const res = await apiGet<{ items: EpisodeItem[] }>(`/api/admin/episode_items?${params.toString()}`);
      const nextMap = new Map(contextMap);
      nextMap.set(k, Array.isArray(res.items) ? res.items : []);
      contextMap = nextMap;
    } catch (err) {
      toast.show(`앞뒤 문맥 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      const doneLoad = new Set(loadingContextIds);
      doneLoad.delete(item.id);
      loadingContextIds = doneLoad;
    }
  }

  async function retranslateToDraft(item: HighlightItem, engine: 'gemini' | 'hdtrans') {
    const key = `${item.id}:${engine}`;
    retranslatingKey = key;
    try {
      const data = await apiPost<{ translations?: Array<{ id: string; translated: string }> }>('/translate', {
        items: [{ id: String(item.pid || item.id), text: item.original }],
        url: (item.url || '').split('#')[0],
        is_retranslation: true,
        force_hdtrans: engine === 'hdtrans',
      });
      const nextText = data.translations?.[0]?.translated;
      if (!nextText) {
        throw new Error('재번역 결과를 받지 못했습니다.');
      }
      drafts = { ...drafts, [item.id]: nextText };
      toast.show(
        `${engine === 'hdtrans' ? '⚡ hdTrans' : '🤖 AI'} 재번역 초안을 입력창에 반영했습니다. 검토 후 저장하세요.`,
        'info'
      );
    } catch (err) {
      toast.show(`재번역 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      retranslatingKey = null;
    }
  }

  async function saveAndResolve(item: HighlightItem) {
    const nextText = (drafts[item.id] ?? '').trim();
    if (!nextText) {
      toast.show('번역문을 입력해주세요.', 'warning');
      return;
    }
    savingId = item.id;
    try {
      const cleanUrl = (item.url || '').split('#')[0];
      const epItems = contextMap.get(episodeKey(item.book_name, item.url));
      const matchedEpItem = epItems?.find((p) => p.pid === item.pid);
      await apiPost('/translations/upsert', [
        {
          url: cleanUrl,
          pid: item.pid,
          original: item.original,
          translated: nextText,
          folderName: item.book_name,
          title: item.chapter_title,
          timestamp: matchedEpItem?.timestamp || item.created_at || Math.floor(Date.now() / 1000),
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

  async function resolveWithoutEdit(item: HighlightItem) {
    savingId = item.id;
    try {
      await apiPost('/api/highlights/resolve', { id: item.id });
      items = items.filter((it) => it.id !== item.id);
      appStore.highlightsCount = items.length;
      toast.show('번역 변경 없이 마킹을 해결 처리했습니다.', 'success');
    } catch (err) {
      toast.show(`해결 처리 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      savingId = null;
    }
  }

  async function deleteHighlight(item: HighlightItem) {
    const ok = await confirmStore.ask({
      title: '마킹 삭제',
      message: `'${item.book_name}' (${item.pid}) 수정 대기 마킹을 삭제하시겠습니까?`,
      confirmText: '삭제',
      danger: true,
    });
    if (!ok) return;
    savingId = item.id;
    try {
      await apiDelete(`/api/highlights/${item.id}`);
      items = items.filter((it) => it.id !== item.id);
      appStore.highlightsCount = items.length;
      toast.show('마킹이 삭제되었습니다.', 'info');
    } catch (err) {
      toast.show(`마킹 삭제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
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
      <p class="head-desc">태블릿/모바일 독서 중 마킹한 문장을 앞뒤 문맥·초안 재번역과 함께 즉시 검수하고 해결합니다.</p>
    </div>
    <button type="button" class="btn btn-sm btn-cyber touch-target" onclick={() => void loadList()} disabled={loading}>
      🔄 새로고침
    </button>
  </header>

  {#if bookCounts.length > 0}
    <div class="book-filter-bar cyber-panel" role="group" aria-label="작품별 필터">
      <button
        type="button"
        class="btn btn-xs"
        class:btn-cyber={selectedBook === '__all__'}
        onclick={() => (selectedBook = '__all__')}
      >
        전체 ({items.length})
      </button>
      {#each bookCounts as [book, cnt] (book)}
        <button
          type="button"
          class="btn btn-xs"
          class:btn-amber={selectedBook === book}
          onclick={() => (selectedBook = book)}
        >
          {book} ({cnt})
        </button>
      {/each}
    </div>
  {/if}

  <div class="highlights-list">
    {#if loading && items.length === 0}
      <div class="empty-box cyber-panel font-mono">수정 대기 마킹 불러오는 중...</div>
    {:else if visibleItems.length === 0}
      <div class="empty-box cyber-panel">
        <span class="material-icons" style="font-size:40px; color:var(--accent-emerald)">check_circle</span>
        <strong>수정 대기 중인 마킹이 없습니다.</strong>
        <p>태블릿에서 독서 중 어색한 문장을 마킹하면 이곳에 실시간으로 표시됩니다.</p>
      </div>
    {:else}
      {#each visibleItems as item (item.id)}
        {@const baseUrl = (item.url || '').split('#')[0]}
        {@const targetUrl = item.pid ? `${baseUrl}#${item.pid}` : baseUrl}
        {@const ctxOpen = expandedContextIds.has(item.id)}
        {@const ctxSlice = ctxOpen ? getContextSlice(item) : []}
        <article class="hl-card cyber-panel">
          <div class="hl-head">
            <div class="hl-meta">
              <span class="cyber-badge badge-amber">{item.book_name}</span>
              <span class="hl-ep">{item.chapter_title}</span>
              <span class="font-mono hl-pid">({item.pid})</span>
            </div>
            <div class="hl-head-actions">
              <button
                type="button"
                class="btn btn-xs"
                class:btn-purple={ctxOpen}
                onclick={() => void toggleContext(item)}
              >
                📖 앞뒤 ±2 문맥
              </button>
              <button type="button" class="btn btn-xs btn-cyber" onclick={() => void jumpToBrowser(item)}>
                🔗 본문 행 점프
              </button>
              <a href={targetUrl} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
                원문 ↗
              </a>
            </div>
          </div>

          {#if ctxOpen}
            <div class="ctx-box">
              {#if loadingContextIds.has(item.id)}
                <div class="ctx-loading font-mono">앞뒤 문맥 단락 로딩 중...</div>
              {:else if ctxSlice.length === 0}
                <div class="ctx-loading">일치하는 회차 문맥을 찾지 못했습니다.</div>
              {:else}
                {#each ctxSlice as ctx (ctx.id)}
                  <div class="ctx-line" class:is-target={ctx.pid === item.pid}>
                    <span class="ctx-pid font-mono">{ctx.pid}</span>
                    <div class="ctx-texts">
                      <div class="ctx-ori font-jp">{ctx.original}</div>
                      <div class="ctx-tra">{ctx.translated || '(번역 없음)'}</div>
                    </div>
                  </div>
                {/each}
              {/if}
            </div>
          {/if}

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
            <div class="hl-btn-col">
              <button
                type="button"
                class="btn btn-sm btn-amber touch-target"
                disabled={savingId === item.id}
                onclick={() => void saveAndResolve(item)}
              >
                {savingId === item.id ? '저장 중...' : '💾 저장 & 해결'}
              </button>
              <div class="hl-sub-btns">
                <button
                  type="button"
                  class="btn btn-xs"
                  disabled={retranslatingKey === `${item.id}:gemini`}
                  onclick={() => void retranslateToDraft(item, 'gemini')}
                  title="AI 재번역 결과를 위 초안 상자에 불러옵니다 (즉시 저장 안 함)"
                >
                  {retranslatingKey === `${item.id}:gemini` ? '⏳' : '🔄 AI→초안'}
                </button>
                <button
                  type="button"
                  class="btn btn-xs btn-cyber"
                  disabled={retranslatingKey === `${item.id}:hdtrans`}
                  onclick={() => void retranslateToDraft(item, 'hdtrans')}
                  title="0-RPD hdTrans 결과를 위 초안 상자에 불러옵니다"
                >
                  {retranslatingKey === `${item.id}:hdtrans` ? '⏳' : '⚡ hdTrans→초안'}
                </button>
                <button
                  type="button"
                  class="btn btn-xs btn-emerald"
                  disabled={savingId === item.id}
                  onclick={() => void resolveWithoutEdit(item)}
                  title="번역문 수정 없이 해결됨으로 표시"
                >
                  ✅ 편집 없이 해결
                </button>
                <button
                  type="button"
                  class="btn btn-xs btn-danger"
                  disabled={savingId === item.id}
                  onclick={() => void deleteHighlight(item)}
                  title="마킹 자체 삭제"
                >
                  🗑️ 삭제
                </button>
              </div>
            </div>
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
    gap: 10px;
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

  .book-filter-bar {
    padding: 8px 12px;
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
    flex-shrink: 0;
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

  .hl-meta,
  .hl-head-actions {
    display: flex;
    align-items: center;
    gap: 6px;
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

  .ctx-box {
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px dashed var(--border-cyber);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .ctx-loading {
    font-size: 12px;
    color: var(--text-muted);
  }

  .ctx-line {
    display: grid;
    grid-template-columns: 52px 1fr;
    gap: 8px;
    padding: 5px 8px;
    border-radius: 4px;
    opacity: 0.78;
    font-size: 12px;
  }

  .ctx-line.is-target {
    opacity: 1;
    background: var(--tint-amber);
    border-left: 2px solid var(--accent-amber);
  }

  .ctx-pid {
    font-size: 11px;
    color: var(--accent-cyan);
  }

  .ctx-ori {
    color: var(--text-muted);
    font-size: 11.5px;
  }

  .ctx-tra {
    color: var(--text-primary);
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

  .hl-btn-col {
    display: flex;
    flex-direction: column;
    gap: 6px;
    flex-shrink: 0;
  }

  .hl-sub-btns {
    display: flex;
    gap: 4px;
    flex-wrap: wrap;
  }
</style>
