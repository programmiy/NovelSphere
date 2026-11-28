<script lang="ts">
  import type { EpisodeItem } from '../../lib/api';
  import type { ParagraphRowHandlers } from '../../lib/paragraphHandlers';
  import { renderNovelRubyHtml } from '../../lib/ruby';
  import { translationsStore } from '../../stores/translations.svelte';
  import { toast } from '../../lib/toast.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { cyberSound } from '../../lib/fx/sound';

  let {
    item,
    isHighlighted = false,
    showEpisodeContext = false,
    handlers,
  }: {
    item: EpisodeItem;
    isHighlighted?: boolean;
    showEpisodeContext?: boolean;
    handlers?: ParagraphRowHandlers;
  } = $props();

  let editing = $state(false);
  let draftText = $state('');
  let saving = $state(false);
  let retranslating = $state(false);

  const isSelected = $derived(
    handlers ? handlers.isSelected(item.id) : translationsStore.selectedIds.has(item.id)
  );
  const showAbnormalActions = $derived(
    handlers?.showAbnormalActions ?? translationsStore.viewMode === 'abnormal'
  );
  const renderedRuby = $derived(renderNovelRubyHtml(item.translated || ''));
  const targetUrl = $derived.by(() => {
    const base = (item.url || '').split('#')[0];
    return item.pid ? `${base}#${item.pid}` : base;
  });

  function beginEdit() {
    draftText = item.translated || '';
    editing = true;
    const kws = item.untranslated_keywords || [];
    if (kws.length > 0) {
      void translationsStore.openSimilarForKeyword(
        kws[0],
        item.folderName || '',
        kws,
        item.id,
        item.id
      );
    } else if (translationsStore.viewMode === 'abnormal') {
      const m = (item.original || '').match(/[\u30a0-\u30ff]{2,}|[\u4e00-\u9faf]{2,}/);
      if (m) {
        void translationsStore.openSimilarForKeyword(m[0], item.folderName || '', [m[0]], item.id, item.id);
      }
    }
  }

  async function saveEdit() {
    if (saving) return;
    saving = true;
    try {
      if (handlers) {
        await handlers.onSave(item, draftText);
      } else {
        await translationsStore.saveItemTranslation(item, draftText);
      }
      editing = false;
    } catch (err) {
      toast.show(`저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      saving = false;
    }
  }

  function handleTextareaKey(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      void saveEdit();
    } else if (e.key === 'Escape') {
      e.preventDefault();
      editing = false;
    }
  }

  async function handleRetranslate() {
    const ok = await confirmStore.ask({
      title: '고성능 모델 재번역',
      message: `이 단락을 재번역하시겠습니까?\n\n원문: ${item.original}`,
      confirmText: '재번역 실행',
    });
    if (!ok) return;
    retranslating = true;
    try {
      const next = handlers
        ? await handlers.onRetranslate(item)
        : await translationsStore.retranslateItem(item);
      if (next !== null && editing) {
        draftText = next;
      }
    } catch (err) {
      toast.show(`재번역 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      retranslating = false;
    }
  }

  async function handleExclude() {
    const ok = await confirmStore.ask({
      title: '단락 영구 제외',
      message: '이 문장을 번역에서 영구적으로 제외하고 삭제하시겠습니까?',
      confirmText: '제외 및 삭제',
      danger: true,
    });
    if (!ok) return;
    if (handlers) await handlers.onExclude([item.id]);
    else await translationsStore.excludeItems([item.id]);
  }

  async function handleDelete() {
    const ok = await confirmStore.ask({
      title: '번역 단락 삭제',
      message: '이 번역 단락을 삭제하시겠습니까?',
      confirmText: '삭제',
      danger: true,
    });
    if (!ok) return;
    if (handlers) await handlers.onDelete([item.id]);
    else await translationsStore.deleteItems([item.id]);
  }

  function handleCopyOriginal() {
    if (!item.original) return;
    void navigator.clipboard.writeText(item.original);
    toast.show('원문이 클립보드에 복사되었습니다.', 'success');
  }

  function handleSelectionSearch() {
    const sel = window.getSelection();
    if (!sel || sel.isCollapsed) return;
    const text = sel.toString().trim();
    if (text.length < 2 || text.length > 80) return;
    void translationsStore.openSimilarForKeyword(
      text,
      item.folderName || '',
      [text],
      item.id,
      item.id
    );
  }

  function formatDate(ts: number): string {
    if (!ts) return '-';
    return new Date(ts * 1000).toLocaleString('ko-KR', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    });
  }
</script>

<article
  class="para-row"
  class:is-selected={isSelected}
  class:is-highlighted={isHighlighted}
  id={`v2-row-${item.pid}`}
>
  <div class="row-meta">
    <label class="row-check touch-target">
      <input
        type="checkbox"
        checked={isSelected}
        onchange={() =>
          handlers ? handlers.onToggleSelect(item.id) : translationsStore.toggleSelectId(item.id)
        }
        aria-label={`${item.pid} 선택`}
      />
      <span class="pid-chip font-mono">{item.pid || `#${item.id}`}</span>
    </label>

    {#if showEpisodeContext}
      <span class="ctx-label">
        <strong>[{item.folderName || '미분류'}]</strong> {item.title || item.url}
      </span>
    {/if}

    {#if item.category_label}
      <span
        class="cyber-badge"
        class:badge-amber={item.category === 'partial_untranslated'}
        class:badge-ruby={item.category !== 'partial_untranslated'}
      >
        {item.category_label}
      </span>
    {/if}

    <span class="row-date font-mono">{formatDate(item.timestamp)}</span>

    <div class="row-actions">
      {#if editing}
        <button type="button" class="btn btn-xs btn-primary" onclick={() => void saveEdit()} disabled={saving}>
          {saving ? '저장 중...' : '💾 저장'}
        </button>
        <button type="button" class="btn btn-xs btn-ghost" onclick={() => (editing = false)}>취소</button>
      {:else}
        <button
          type="button"
          class="btn btn-xs btn-cyber"
          onclick={() => {
            cyberSound.play('click');
            beginEdit();
          }}
        >
          ✏️ 편집
        </button>
      {/if}

      <button
        type="button"
        class="btn btn-xs"
        onclick={() => void handleRetranslate()}
        disabled={retranslating}
        title="고성능 모델 재번역"
      >
        {retranslating ? '⏳' : '🔄 재번역'}
      </button>

      <button type="button" class="btn btn-xs" onclick={handleCopyOriginal} title="원문 복사">
        📋 원문
      </button>

      <a href={targetUrl} target="_blank" rel="noopener noreferrer" class="btn btn-xs" title="원본 페이지 해당 단락 열기">
        🔗 원본 ↗
      </a>

      {#if showAbnormalActions}
        <button
          type="button"
          class="btn btn-xs btn-emerald"
          onclick={() => void translationsStore.whitelistAbnormalItems([item.id])}
          title="이상번역 검사에서 영구 제외"
        >
          🛡️ 제외
        </button>
        <button
          type="button"
          class="btn btn-xs btn-amber"
          onclick={() => void translationsStore.moveToCleanup([item.id])}
          title="원문 정리 대기열로 이동"
        >
          🧹 정리이동
        </button>
      {:else}
        <button type="button" class="btn btn-xs" onclick={() => void handleExclude()} title="번역 제외">
          🚫 제외
        </button>
        <button type="button" class="btn btn-xs btn-danger" onclick={() => void handleDelete()} title="삭제">
          🗑️
        </button>
      {/if}
    </div>
  </div>

  <div class="row-grid">
    <div class="col-original font-jp">{item.original}</div>

    <div class="col-translated">
      {#if editing}
        <textarea
          class="cyber-textarea edit-box"
          bind:value={draftText}
          onkeydown={handleTextareaKey}
          rows={Math.min(10, Math.max(2, Math.ceil((draftText.length || 40) / 48)))}
          aria-label="번역문 편집"
        ></textarea>
        <div class="edit-hint font-mono">Ctrl+Enter 저장 · Esc 취소</div>
      {:else}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <div
          class="translated-display"
          ondblclick={beginEdit}
          onmouseup={handleSelectionSearch}
          title="더블클릭하여 편집 · 드래그하여 유사 번역 검색"
        >
          {#if item.translated}
            {@html renderedRuby}
          {:else}
            <span class="empty-trans">(번역문 없음)</span>
          {/if}
        </div>
      {/if}
    </div>
  </div>
</article>

<style>
  .para-row {
    padding: 12px 14px;
    border-radius: var(--radius-md);
    background: var(--surface-panel);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 8px;
    transition: border-color 0.15s ease, background-color 0.15s ease;
  }

  .para-row:hover {
    border-color: var(--border-cyber);
  }

  .para-row.is-selected {
    border-color: var(--accent-cyan);
    background: color-mix(in srgb, var(--tint-cyan) 40%, var(--surface-panel));
  }

  .para-row.is-highlighted {
    border-color: var(--accent-amber);
    box-shadow: var(--glow-amber);
  }

  .row-meta {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
  }

  .row-check {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
  }

  .pid-chip {
    padding: 2px 6px;
    border-radius: 4px;
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    font-size: 11px;
    color: var(--accent-cyan);
  }

  .ctx-label {
    font-size: 12px;
    color: var(--text-secondary);
    max-width: 340px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .row-date {
    font-size: 11px;
    color: var(--text-muted);
    margin-left: auto;
  }

  .row-actions {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
  }

  .row-grid {
    display: grid;
    grid-template-columns: minmax(220px, 0.92fr) minmax(260px, 1.08fr);
    gap: 12px;
    align-items: stretch;
  }

  .col-original {
    padding: 9px 11px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    font-size: 13.5px;
    line-height: 1.65;
    color: var(--text-secondary);
    white-space: pre-wrap;
    word-break: break-word;
  }

  .col-translated {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .translated-display {
    flex: 1;
    padding: 9px 11px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid transparent;
    font-size: 14px;
    line-height: 1.78;
    color: var(--text-primary);
    white-space: pre-wrap;
    word-break: break-word;
    cursor: text;
  }

  .translated-display:hover {
    border-color: var(--border-subtle);
  }

  .empty-trans {
    color: var(--text-muted);
    font-style: italic;
  }

  .edit-box {
    line-height: 1.65;
    resize: vertical;
  }

  .edit-hint {
    font-size: 11px;
    color: var(--text-muted);
    text-align: right;
  }

  @media (max-width: 960px) {
    .row-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
