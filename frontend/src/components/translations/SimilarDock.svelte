<script lang="ts">
  import { translationsStore } from '../../stores/translations.svelte';
  import { escapeHtml, escapeRegExp } from '../../lib/ruby';
  import { toast } from '../../lib/toast.svelte';

  const dock = $derived(translationsStore.similarDock);

  function highlight(text: string, kw: string): string {
    const safe = escapeHtml(text || '');
    if (!kw) return safe;
    const re = new RegExp(`(${escapeRegExp(escapeHtml(kw))})`, 'gi');
    return safe.replace(re, '<mark class="sim-mark">$1</mark>');
  }

  function copyTranslation(text: string) {
    void navigator.clipboard.writeText(text || '');
    toast.show('추천 번역문이 클립보드에 복사되었습니다.', 'success');
  }

  function applyToActiveEdit(text: string) {
    const ok = translationsStore.applySimilarToActiveEdit(text || '');
    if (ok) {
      toast.show('열려 있는 편집창에 추천 번역을 적용했습니다.', 'success');
    } else {
      toast.show('먼저 단락 편집창을 여세요.', 'warning');
    }
  }
</script>

{#if dock.open}
  <section class="similar-dock cyber-panel" class:is-collapsed={dock.collapsed} aria-label="유사 번역 추천 패널">
    <header class="dock-head">
      <div class="dock-title">
        <span class="cyber-badge badge-purple">유사 번역 추천</span>
        <div class="kw-chips">
          {#each dock.keywords as kw}
            <button
              type="button"
              class="btn btn-xs"
              class:btn-cyber={kw === dock.keyword}
              onclick={() =>
                void translationsStore.openSimilarForKeyword(
                  kw,
                  dock.folder,
                  dock.keywords,
                  dock.targetItemId,
                  dock.targetItemId ?? undefined
                )
              }
            >
              {kw}
            </button>
          {/each}
        </div>
        <span class="font-mono dock-cnt">({dock.examples.length}건)</span>
        {#if dock.keyword}
          {@const enc = encodeURIComponent(dock.keyword)}
          <div class="dict-links">
            <a href={`https://ja.dict.naver.com/#/search?range=all&q=${enc}`} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
              네이버 ↗
            </a>
            <a href={`https://www.weblio.jp/content/${enc}`} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
              Weblio ↗
            </a>
            <a href={`https://jisho.org/search/${enc}`} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
              Jisho ↗
            </a>
          </div>
        {/if}
      </div>

      <div class="dock-ctrls">
        <button
          type="button"
          class="btn btn-xs btn-ghost"
          onclick={() => (translationsStore.similarDock.collapsed = !dock.collapsed)}
        >
          {dock.collapsed ? '▲ 펼치기' : '▼ 접기'}
        </button>
        <button
          type="button"
          class="btn btn-xs btn-ghost"
          onclick={() => (translationsStore.similarDock.open = false)}
          aria-label="추천 패널 닫기"
        >
          ✕
        </button>
      </div>
    </header>

    {#if !dock.collapsed}
      <div class="dock-cards">
        {#if dock.loading}
          <div class="dock-msg font-mono">유사 단락 검색 중...</div>
        {:else if dock.examples.length === 0}
          <div class="dock-msg">'{dock.keyword}'에 대한 다른 번역 사례를 찾지 못했습니다.</div>
        {:else}
          {#each dock.examples as ex (ex.id)}
            {@const targetUrl = ex.pid ? `${(ex.url || '').split('#')[0]}#${ex.pid}` : (ex.url || '').split('#')[0]}
            <div class="sim-card">
              <div class="sim-head">
                <span class="sim-book">[{ex.folderName || '소설'}]</span>
                <span class="sim-ep" title={ex.title || ''}>{ex.title || '회차'}</span>
              </div>
              <div class="sim-ori font-jp">{@html highlight(ex.original, dock.keyword)}</div>
              <div class="sim-tra">{@html highlight(ex.translated, dock.keyword)}</div>
              <div class="sim-actions">
                {#if translationsStore.activeEditItemId !== null}
                  <button type="button" class="btn btn-xs btn-emerald" onclick={() => applyToActiveEdit(ex.translated)}>
                    ✨ 편집창 적용
                  </button>
                {/if}
                <button type="button" class="btn btn-xs btn-cyber" onclick={() => copyTranslation(ex.translated)}>
                  📋 복사
                </button>
                <a href={targetUrl} target="_blank" rel="noopener noreferrer" class="btn btn-xs">
                  🔗 열기 ↗
                </a>
              </div>
            </div>
          {/each}
        {/if}
      </div>
    {/if}
  </section>
{/if}

<style>
  .similar-dock {
    display: flex;
    flex-direction: column;
    overflow: hidden;
    flex-shrink: 0;
  }

  .dock-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 8px 12px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-original);
    flex-wrap: wrap;
  }

  .dock-title,
  .kw-chips,
  .dict-links,
  .dock-ctrls {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .dock-cnt {
    font-size: 11.5px;
    color: var(--text-muted);
  }

  .dock-cards {
    display: flex;
    gap: 10px;
    overflow-x: auto;
    padding: 10px 12px;
  }

  .dock-msg {
    padding: 16px;
    color: var(--text-muted);
    font-size: 12.5px;
  }

  .sim-card {
    width: 300px;
    flex-shrink: 0;
    padding: 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 12px;
  }

  .sim-head {
    display: flex;
    gap: 5px;
    overflow: hidden;
  }

  .sim-book {
    color: var(--accent-cyan);
    font-weight: 700;
    flex-shrink: 0;
  }

  .sim-ep {
    color: var(--text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .sim-ori {
    color: var(--text-secondary);
    max-height: 44px;
    overflow: hidden;
  }

  .sim-tra {
    color: var(--text-primary);
    max-height: 52px;
    overflow: hidden;
  }

  .sim-actions {
    margin-top: auto;
    display: flex;
    gap: 6px;
  }

  :global(mark.sim-mark) {
    background: rgba(245, 158, 11, 0.32);
    color: inherit;
    padding: 0 2px;
    border-radius: 3px;
  }
</style>
