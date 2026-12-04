<script lang="ts">
  import { apiPost } from '../../lib/api';
  import { cyberDialog } from '../../lib/dialog';
  import { escapeRegExp } from '../../lib/ruby';
  import { appStore } from '../../stores/app.svelte';
  import { translationsStore } from '../../stores/translations.svelte';
  import { unclassifiedStore } from '../../stores/unclassified.svelte';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { toast } from '../../lib/toast.svelte';

  let dialogEl: HTMLDialogElement | undefined = $state();
  let findInputEl: HTMLInputElement | undefined = $state();

  let findText = $state('');
  let replaceText = $state('');
  let conditionText = $state('');
  let folderScope = $state('__all__');
  let useRegex = $state(false);
  let caseSensitive = $state(false);
  let matchStatus = $state('(0개)');
  let running = $state(false);

  let countSeq = 0;
  let debounceTimer: ReturnType<typeof setTimeout> | null = null;

  $effect(() => {
    const el = dialogEl;
    if (!el) return;
    if (appStore.findReplaceOpen && !el.open) {
      const presetFind = (appStore.findReplacePresetFind || '').trim();
      findText = presetFind;
      replaceText = '';
      conditionText = '';
      useRegex = false;
      caseSensitive = false;
      matchStatus = '(0개)';
      folderScope =
        appStore.findReplacePresetScope === '__selected__' && translationsStore.selectedIds.size > 0
          ? '__selected__'
          : appStore.findReplacePresetScope || '__all__';
      el.showModal();
      queueMicrotask(() => {
        findInputEl?.focus();
        if (presetFind) {
          scheduleCount();
        }
      });
    } else if (!appStore.findReplaceOpen && el.open) {
      appStore.findReplacePresetFind = '';
      el.close();
    }
  });

  function scheduleCount() {
    if (debounceTimer) clearTimeout(debounceTimer);
    debounceTimer = setTimeout(() => {
      void updateCount();
    }, 240);
  }

  async function updateCount() {
    if (!findText) {
      matchStatus = '(0개)';
      return;
    }

    const flags = caseSensitive ? 'g' : 'gi';
    let re: RegExp;
    try {
      re = new RegExp(useRegex ? findText : escapeRegExp(findText), flags);
    } catch {
      matchStatus = '(유효하지 않은 정규식)';
      return;
    }

    const isSelected = folderScope === '__selected__';
    if (!isSelected && translationsStore.viewMode === 'all') {
      const seq = ++countSeq;
      matchStatus = '(집계 중...)';
      try {
        const res = await apiPost<{ count?: number }>('/translations/find_replace_count', {
          find_text: findText,
          replace_text: '',
          condition_text: conditionText || null,
          folder_scope: folderScope,
          use_regex: useRegex,
          case_sensitive: caseSensitive,
        });
        if (seq !== countSeq) return;
        matchStatus = `(${Number(res.count || 0).toLocaleString()}개)`;
      } catch (err) {
        if (seq === countSeq) {
          matchStatus = `(${err instanceof Error ? err.message : '집계 오류'})`;
        }
      }
      return;
    }

    let cnt = 0;
    const pool = isSelected ? translationsStore.getSelectedItems() : translationsStore.currentEpisodeItems;
    for (const item of pool) {
      if (!isSelected && folderScope !== '__all__' && item.folderName !== folderScope) continue;
      if (conditionText) {
        const ori = caseSensitive ? item.original || '' : (item.original || '').toLowerCase();
        const cond = caseSensitive ? conditionText : conditionText.toLowerCase();
        if (!ori.includes(cond)) continue;
      }
      if (item.translated) {
        const m = item.translated.match(re);
        if (m) cnt += m.length;
      }
    }
    matchStatus = `(${cnt.toLocaleString()}개)`;
  }

  async function executeReplace(e: SubmitEvent) {
    e.preventDefault();
    if (!findText) {
      toast.show('찾을 내용을 입력하세요.', 'warning');
      return;
    }
    const isSelected = folderScope === '__selected__';
    const targetIds = isSelected ? Array.from(translationsStore.selectedIds) : null;
    const scopeLabel = isSelected
      ? `선택된 ${targetIds?.length || 0}개 항목`
      : folderScope === '__all__'
        ? '전체 번역 기록'
        : `'${folderScope}' 폴더`;

    const ok = await confirmStore.ask({
      title: '찾아 바꾸기 실행 확인',
      message: `[${scopeLabel}] 범위에서 "${findText}"을(를) "${replaceText}"(으)로 치환하시겠습니까?`,
      confirmText: '치환 실행',
      danger: true,
    });
    if (!ok) return;

    running = true;
    try {
      const payload: Record<string, unknown> = {
        find_text: findText,
        replace_text: replaceText,
        condition_text: conditionText,
        folder_scope: folderScope,
        folder: folderScope,
        use_regex: useRegex,
        case_sensitive: caseSensitive,
      };
      if (targetIds && targetIds.length > 0) {
        payload.target_ids = targetIds;
      }

      const res = await apiPost<{ message?: string }>('/translations/find_replace', payload);
      const replaceParams = {
        findText,
        replaceText,
        conditionText,
        folderScope,
        useRegex,
        caseSensitive,
        targetIds,
      };
      translationsStore.applyFindReplaceLocal(replaceParams);
      unclassifiedStore.applyFindReplaceLocal(replaceParams);
      toast.show(res.message || '치환이 완료되었습니다.', 'success');
      appStore.findReplacePresetFind = '';
      appStore.findReplaceOpen = false;
    } catch (err) {
      toast.show(`치환 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      running = false;
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="cyber-dialog"
  closedby="any"
  aria-labelledby="fr-modal-title"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      appStore.findReplacePresetFind = '';
      appStore.findReplaceOpen = false;
    },
  }}
>
  <header class="modal-head">
    <h1 id="fr-modal-title" class="font-hud">🔄 전체 찾아 바꾸기</h1>
    <button type="button" class="btn btn-xs btn-ghost" onclick={() => (appStore.findReplaceOpen = false)}>✕</button>
  </header>

  <form class="modal-body" onsubmit={executeReplace}>
    <label class="field">
      <span class="field-lbl">적용 범위</span>
      <select
        class="cyber-select"
        bind:value={folderScope}
        onchange={() => void updateCount()}
      >
        {#if translationsStore.selectedIds.size > 0}
          <option value="__selected__">선택된 {translationsStore.selectedIds.size}개 항목</option>
        {/if}
        <option value="__all__">모든 폴더</option>
        {#each translationsStore.folders as f (f.name)}
          <option value={f.name}>{f.name}</option>
        {/each}
      </select>
    </label>

    <label class="field">
      <span class="field-lbl">
        찾을 내용 (번역문)
        <strong class="match-count font-mono">{matchStatus}</strong>
      </span>
      <input
        bind:this={findInputEl}
        type="text"
        class="cyber-input font-mono"
        placeholder="검색할 문자열 또는 정규식..."
        bind:value={findText}
        oninput={scheduleCount}
      />
    </label>

    <label class="field">
      <span class="field-lbl">바꿀 내용</span>
      <input
        type="text"
        class="cyber-input font-mono"
        placeholder="치환할 문자열 (빈칸 가능)..."
        bind:value={replaceText}
      />
    </label>

    <label class="field">
      <span class="field-lbl">원문 조건 (선택 사항: 원문에 이 단어가 포함된 경우만 치환)</span>
      <input
        type="text"
        class="cyber-input font-jp"
        placeholder="예: 田中"
        bind:value={conditionText}
        oninput={scheduleCount}
      />
    </label>

    <div class="opt-row">
      <label class="check-opt">
        <input type="checkbox" bind:checked={useRegex} onchange={() => void updateCount()} />
        <span>정규표현식(RegEx) 사용</span>
      </label>
      <label class="check-opt">
        <input type="checkbox" bind:checked={caseSensitive} onchange={() => void updateCount()} />
        <span>대소문자 구분</span>
      </label>
    </div>

    <footer class="modal-foot">
      <button type="button" class="btn" onclick={() => (appStore.findReplaceOpen = false)}>취소</button>
      <button type="submit" class="btn btn-primary" disabled={running || !findText}>
        {running ? '치환 중...' : '일괄 치환 실행'}
      </button>
    </footer>
  </form>
</dialog>

<style>
  .modal-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .modal-head h1 {
    font-size: 16px;
    font-weight: 700;
  }

  .modal-body {
    padding: 18px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow-y: auto;
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .field-lbl {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12.5px;
    font-weight: 600;
    color: var(--text-secondary);
  }

  .match-count {
    color: var(--accent-cyan);
  }

  .opt-row {
    display: flex;
    gap: 18px;
    flex-wrap: wrap;
    padding-top: 4px;
  }

  .check-opt {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    cursor: pointer;
  }

  .modal-foot {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    padding-top: 10px;
    border-top: 1px solid var(--border-subtle);
  }
</style>
