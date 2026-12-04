<script lang="ts">
  import { tick } from 'svelte';
  import type { EpisodeItem, IllustrationItem } from '../../lib/api';
  import type { ParagraphRowHandlers, RetranslateEngine } from '../../lib/paragraphHandlers';
  import { computeInlineDiff } from '../../lib/diff';
  import { cyberDialog } from '../../lib/dialog';
  import { renderHighlightedRubyHtml } from '../../lib/ruby';
  import { appStore } from '../../stores/app.svelte';
  import { translationsStore } from '../../stores/translations.svelte';
  import { toast } from '../../lib/toast.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { cyberSound } from '../../lib/fx/sound';

  let {
    item,
    isHighlighted = false,
    showEpisodeContext = false,
    handlers,
    searchQuery = '',
    illustrations = [],
    onSaveAndNext,
  }: {
    item: EpisodeItem;
    isHighlighted?: boolean;
    showEpisodeContext?: boolean;
    handlers?: ParagraphRowHandlers;
    searchQuery?: string;
    illustrations?: IllustrationItem[];
    onSaveAndNext?: () => void;
  } = $props();

  let editing = $state(false);
  let draftText = $state('');
  let saving = $state(false);
  let retranslating = $state(false);
  let showDiff = $state(false);
  let lightboxIll = $state<IllustrationItem | null>(null);
  let textareaEl: HTMLTextAreaElement | undefined = $state();
  let lightboxDialogEl: HTMLDialogElement | undefined = $state();
  let lastAppliedSeq = 0;

  const isSelected = $derived(
    handlers ? handlers.isSelected(item.id) : translationsStore.selectedIds.has(item.id)
  );
  const showAbnormalActions = $derived(
    handlers?.showAbnormalActions ?? translationsStore.viewMode === 'abnormal'
  );
  const renderedOriginal = $derived(renderHighlightedRubyHtml(item.original || '', searchQuery));
  const renderedTranslated = $derived(renderHighlightedRubyHtml(item.translated || '', searchQuery));
  const diffEntry = $derived(!handlers ? (translationsStore.lastDiffMap.get(item.id) ?? null) : null);
  const diffSegments = $derived(
    showDiff && diffEntry ? computeInlineDiff(diffEntry.before, diffEntry.after) : []
  );
  const targetUrl = $derived.by(() => {
    const base = (item.url || '').split('#')[0];
    return item.pid ? `${base}#${item.pid}` : base;
  });

  $effect(() => {
    const id = item.id;
    return () => {
      if (!handlers && translationsStore.activeEditItemId === id) {
        translationsStore.activeEditItemId = null;
      }
    };
  });

  $effect(() => {
    if (!handlers && translationsStore.activeEditItemId === item.id && !editing) {
      beginEdit(false);
      void tick().then(() => textareaEl?.focus());
    }
  });

  $effect(() => {
    if (handlers) return;
    const pending = translationsStore.pendingApplyText;
    if (pending && pending.itemId === item.id && pending.seq !== lastAppliedSeq) {
      lastAppliedSeq = pending.seq;
      draftText = pending.text;
      if (!editing) {
        editing = true;
        translationsStore.activeEditItemId = item.id;
      }
      void tick().then(() => textareaEl?.focus());
    }
  });

  $effect(() => {
    const el = lightboxDialogEl;
    if (!el) return;
    if (lightboxIll && !el.open) {
      el.showModal();
    } else if (!lightboxIll && el.open) {
      el.close();
    }
  });

  function beginEdit(focusBox = true) {
    draftText = item.translated || '';
    editing = true;
    showDiff = false;
    if (!handlers) {
      translationsStore.activeEditItemId = item.id;
    }
    if (focusBox) {
      void tick().then(() => textareaEl?.focus());
    }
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

  function cancelEdit() {
    editing = false;
    if (!handlers && translationsStore.activeEditItemId === item.id) {
      translationsStore.activeEditItemId = null;
    }
  }

  async function saveEdit(advanceNext = false) {
    if (saving) return;
    saving = true;
    try {
      if (handlers) {
        await handlers.onSave(item, draftText);
      } else {
        await translationsStore.saveItemTranslation(item, draftText);
      }
      editing = false;
      if (!handlers && advanceNext && onSaveAndNext) {
        onSaveAndNext();
      } else if (!handlers && translationsStore.activeEditItemId === item.id) {
        translationsStore.activeEditItemId = null;
      }
    } catch (err) {
      toast.show(`저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      saving = false;
    }
  }

  function handleTextareaKey(e: KeyboardEvent) {
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      e.preventDefault();
      void saveEdit(e.shiftKey);
    } else if (e.key === 'Escape') {
      e.preventDefault();
      cancelEdit();
    }
  }

  async function handleRetranslate(engine: RetranslateEngine = 'gemini') {
    const label = engine === 'hdtrans' ? '⚡ hdTrans (0-RPD)' : '고성능 AI 모델';
    const ok = await confirmStore.ask({
      title: `${label} 재번역`,
      message: `이 단락을 ${label}로 재번역하시겠습니까?\n\n원문: ${item.original}`,
      confirmText: '재번역 실행',
    });
    if (!ok) return;
    retranslating = true;
    try {
      const next = handlers
        ? await handlers.onRetranslate(item, engine)
        : await translationsStore.retranslateItem(item, engine);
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

    {#if item.untranslated_keywords && item.untranslated_keywords.length > 0}
      <div class="kw-chip-row">
        {#each item.untranslated_keywords as kw}
          <button
            type="button"
            class="btn btn-xs kw-find-chip font-jp"
            onclick={() => appStore.openFindReplace(item.folderName || '__all__', kw)}
            title={`찾아 바꾸기에 '${kw}' 채워서 열기`}
          >
            🔍 {kw}
          </button>
        {/each}
      </div>
    {/if}

    <span class="row-date font-mono">{formatDate(item.timestamp)}</span>

    <div class="row-actions">
      {#if editing}
        <button type="button" class="btn btn-xs btn-primary" onclick={() => void saveEdit(false)} disabled={saving}>
          {saving ? '저장 중...' : '💾 저장'}
        </button>
        {#if !handlers && onSaveAndNext}
          <button type="button" class="btn btn-xs btn-emerald" onclick={() => void saveEdit(true)} disabled={saving} title="저장 후 다음 단락 편집 (Ctrl+Shift+Enter)">
            ⏭ 다음
          </button>
        {/if}
        <button type="button" class="btn btn-xs btn-ghost" onclick={cancelEdit}>취소</button>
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

      {#if diffEntry && !editing}
        <button
          type="button"
          class="btn btn-xs"
          class:btn-purple={showDiff}
          onclick={() => (showDiff = !showDiff)}
          title="수정 전후 인라인 Diff 비교"
        >
          ± Diff
        </button>
        <button
          type="button"
          class="btn btn-xs btn-amber"
          onclick={() => void translationsStore.undoItemDiff(item.id)}
          title="이 단락을 직전 번역으로 되돌리기"
        >
          ↩ 되돌리기
        </button>
      {/if}

      <button
        type="button"
        class="btn btn-xs"
        onclick={() => void handleRetranslate('gemini')}
        disabled={retranslating}
        title="고성능 모델 재번역"
      >
        {retranslating ? '⏳' : '🔄 재번역'}
      </button>
      <button
        type="button"
        class="btn btn-xs"
        onclick={() => void handleRetranslate('hdtrans')}
        disabled={retranslating}
        title="AI 쿼터를 소모하지 않는 hdTrans 재번역 (0-RPD)"
      >
        ⚡ hdTrans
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
    <!-- svelte-ignore a11y_no_static_element_interactions -->
    <div
      class="col-original font-jp"
      onmouseup={handleSelectionSearch}
      title="드래그하여 유사 번역 검색"
    >
      {@html renderedOriginal}
    </div>

    <div class="col-translated">
      {#if editing}
        <textarea
          bind:this={textareaEl}
          class="cyber-textarea edit-box"
          bind:value={draftText}
          onkeydown={handleTextareaKey}
          rows={Math.min(10, Math.max(2, Math.ceil((draftText.length || 40) / 48)))}
          aria-label="번역문 편집"
        ></textarea>
        <div class="edit-hint font-mono">
          {!handlers && onSaveAndNext
            ? 'Ctrl+Enter 저장 · Ctrl+Shift+Enter 저장+다음 · Esc 취소'
            : 'Ctrl+Enter 저장 · Esc 취소'}
        </div>
      {:else if showDiff && diffEntry}
        <div class="translated-display diff-display" title="직전 수정 전후 Diff">
          {#each diffSegments as seg}
            {#if seg.type === 'del'}
              <del class="diff-del">{seg.text}</del>
            {:else if seg.type === 'add'}
              <ins class="diff-add">{seg.text}</ins>
            {:else}
              <span>{seg.text}</span>
            {/if}
          {/each}
        </div>
      {:else}
        <!-- svelte-ignore a11y_no_static_element_interactions -->
        <div
          class="translated-display"
          ondblclick={() => beginEdit()}
          onmouseup={handleSelectionSearch}
          title="더블클릭하여 편집 · 드래그하여 유사 번역 검색"
        >
          {#if item.translated}
            {@html renderedTranslated}
          {:else}
            <span class="empty-trans">(번역문 없음)</span>
          {/if}
        </div>
      {/if}
    </div>
  </div>

  {#if illustrations.length > 0}
    <div class="inline-ill-strip">
      {#each illustrations as ill (ill.id)}
        <button
          type="button"
          class="ill-thumb-btn"
          onclick={() => (lightboxIll = ill)}
          title={ill.caption || `${ill.after_pid} 삽화 확대`}
        >
          <img src={ill.image_url} alt={ill.caption || '인라인 삽화'} loading="lazy" />
          <span class="ill-cap font-mono">{ill.caption || `after:${ill.after_pid || 'top'}`}</span>
        </button>
      {/each}
    </div>

    <dialog
      bind:this={lightboxDialogEl}
      class="cyber-dialog ill-lightbox"
      closedby="any"
      aria-label="삽화 크게 보기"
      use:cyberDialog={{
        lightDismiss: true,
        onClose: () => {
          lightboxIll = null;
        },
      }}
    >
      {#if lightboxIll}
        <header class="ill-light-head">
          <strong class="font-mono">{lightboxIll.caption || `${lightboxIll.book_name} · ${lightboxIll.after_pid}`}</strong>
          <!-- svelte-ignore a11y_autofocus -->
          <button type="button" class="btn btn-xs btn-ghost" autofocus onclick={() => (lightboxIll = null)}>
            닫기 ✕
          </button>
        </header>
        <div class="ill-light-body">
          <img src={lightboxIll.image_url} alt={lightboxIll.caption || '삽화 원본'} />
        </div>
      {/if}
    </dialog>
  {/if}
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

  .kw-chip-row {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    flex-wrap: wrap;
  }

  .kw-find-chip {
    background: var(--tint-amber);
    border-color: color-mix(in srgb, var(--accent-amber) 45%, transparent);
    color: var(--accent-amber);
  }

  .inline-ill-strip {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding-top: 4px;
    border-top: 1px dashed var(--border-subtle);
  }

  .ill-thumb-btn {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 8px 4px 4px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    cursor: pointer;
  }

  .ill-thumb-btn:hover {
    border-color: var(--accent-cyan);
  }

  .ill-thumb-btn img {
    width: 44px;
    height: 44px;
    object-fit: cover;
    border-radius: 4px;
  }

  .ill-cap {
    font-size: 11px;
    color: var(--text-secondary);
    max-width: 160px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ill-lightbox {
    max-width: 92vw;
    width: fit-content;
    padding: 0;
  }

  .ill-light-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 10px 14px;
    border-bottom: 1px solid var(--border-subtle);
  }

  .ill-light-body {
    padding: 12px;
    text-align: center;
  }

  .ill-light-body img {
    max-width: 85vw;
    max-height: 78vh;
    object-fit: contain;
    border-radius: var(--radius-sm);
  }

  @media (max-width: 960px) {
    .row-grid {
      grid-template-columns: 1fr;
    }
  }
</style>
