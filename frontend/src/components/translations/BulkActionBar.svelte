<script lang="ts">
  import { translationsStore } from '../../stores/translations.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { toast } from '../../lib/toast.svelte';

  let moveTarget = $state('');
  let working = $state(false);

  const count = $derived(translationsStore.selectedIds.size);

  async function handleMove() {
    if (!moveTarget || count === 0) return;
    const ok = await confirmStore.ask({
      title: '선택 항목 폴더 이동',
      message: `선택한 ${count}개 항목을 '${moveTarget}' 폴더로 이동하시겠습니까?`,
      confirmText: '이동',
    });
    if (!ok) return;
    working = true;
    await translationsStore.moveItemsToFolder(Array.from(translationsStore.selectedIds), moveTarget);
    moveTarget = '';
    working = false;
  }

  async function handleBulkRetranslate() {
    const ok = await confirmStore.ask({
      title: '일괄 AI 재번역',
      message: `선택한 ${count}개의 단락을 고성능 모델로 일괄 재번역하시겠습니까?`,
      confirmText: '재번역 시작',
    });
    if (!ok) return;
    working = true;
    await translationsStore.bulkRetranslateSelected();
    working = false;
  }

  function handleCopyOriginals() {
    const idSet = translationsStore.selectedIds;
    const list = translationsStore.currentEpisodeItems
      .filter((it) => idSet.has(it.id) && it.original)
      .map((it) => it.original);
    if (list.length === 0) {
      toast.show('복사할 원문이 없습니다.', 'warning');
      return;
    }
    void navigator.clipboard.writeText(list.join('\n\n'));
    toast.show(`${list.length}개 단락의 원문이 클립보드에 복사되었습니다.`, 'success');
  }

  async function handleExclude() {
    const ok = await confirmStore.ask({
      title: '일괄 영구 제외',
      message: `선택한 ${count}개 문장을 번역에서 영구 제외하고 삭제하시겠습니까?`,
      confirmText: '제외 및 삭제',
      danger: true,
    });
    if (!ok) return;
    await translationsStore.excludeItems(Array.from(translationsStore.selectedIds));
  }

  async function handleDelete() {
    const ok = await confirmStore.ask({
      title: '선택 항목 삭제',
      message: `정말로 ${count}개의 번역을 삭제하시겠습니까?`,
      confirmText: '삭제',
      danger: true,
    });
    if (!ok) return;
    await translationsStore.deleteItems(Array.from(translationsStore.selectedIds));
  }
</script>

{#if count > 0}
  <div class="bulk-dock cyber-panel" role="region" aria-label="선택 항목 일괄 작업 바">
    <span class="cyber-badge badge-cyan">{count}개 선택됨</span>
    <button type="button" class="btn btn-xs btn-ghost" onclick={() => translationsStore.clearSelection()}>
      선택 해제
    </button>

    <div class="bulk-move">
      <select class="cyber-select move-select" bind:value={moveTarget} aria-label="이동할 대상 폴더">
        <option value="">폴더 이동...</option>
        {#each translationsStore.folders as f (f.name)}
          <option value={f.name}>{f.name}</option>
        {/each}
      </select>
      <button type="button" class="btn btn-xs btn-cyber" disabled={!moveTarget || working} onclick={() => void handleMove()}>
        이동
      </button>
    </div>

    <button type="button" class="btn btn-xs btn-amber" disabled={working} onclick={() => void handleBulkRetranslate()}>
      {working ? '⏳ 진행 중...' : '🔄 일괄 재번역'}
    </button>
    <button type="button" class="btn btn-xs" onclick={handleCopyOriginals}>📋 원문 복사</button>
    <button type="button" class="btn btn-xs btn-purple" onclick={() => appStore.openFindReplace('__selected__')}>
      🔍 찾아바꾸기
    </button>
    <button type="button" class="btn btn-xs" onclick={() => void handleExclude()}>🚫 제외</button>
    <button type="button" class="btn btn-xs btn-danger" onclick={() => void handleDelete()}>🗑️ 삭제</button>
  </div>
{/if}

<style>
  .bulk-dock {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    padding: 9px 14px;
    border-color: var(--accent-cyan);
    box-shadow: var(--glow-cyan);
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
</style>
