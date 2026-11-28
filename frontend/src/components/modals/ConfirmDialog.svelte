<script lang="ts">
  import { cyberDialog } from '../../lib/dialog';
  import { confirmStore } from '../../lib/confirm.svelte';

  let dialogEl: HTMLDialogElement | undefined = $state();

  $effect(() => {
    const el = dialogEl;
    if (!el) return;
    if (confirmStore.current && !el.open) {
      el.showModal();
    } else if (!confirmStore.current && el.open) {
      el.close();
    }
  });

  function handleClose(returnValue: string) {
    if (confirmStore.current) {
      confirmStore.finish(returnValue === 'confirm');
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="cyber-dialog dialog-sm"
  aria-labelledby="confirm-dialog-title"
  use:cyberDialog={{ lightDismiss: true, onClose: handleClose }}
>
  {#if confirmStore.current}
    <div class="confirm-head" class:is-danger={confirmStore.current.danger}>
      <span class="material-icons">{confirmStore.current.danger ? 'warning' : 'help_outline'}</span>
      <h1 id="confirm-dialog-title" class="font-hud">{confirmStore.current.title}</h1>
    </div>
    <div class="confirm-body">
      <p>{confirmStore.current.message}</p>
    </div>
    <form method="dialog" class="confirm-actions">
      <!-- svelte-ignore a11y_autofocus -->
      <button type="submit" value="cancel" class="btn touch-target" autofocus>
        {confirmStore.current.cancelText}
      </button>
      <button
        type="submit"
        value="confirm"
        class="btn touch-target"
        class:btn-danger={confirmStore.current.danger}
        class:btn-primary={!confirmStore.current.danger}
      >
        {confirmStore.current.confirmText}
      </button>
    </form>
  {/if}
</dialog>

<style>
  .confirm-head {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 16px 20px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--tint-cyan);
    color: var(--accent-cyan);
  }

  .confirm-head.is-danger {
    background: var(--tint-ruby);
    color: var(--accent-ruby);
  }

  .confirm-head h1 {
    font-size: 16px;
    font-weight: 700;
  }

  .confirm-body {
    padding: 18px 20px;
    font-size: 13.5px;
    line-height: 1.6;
    color: var(--text-secondary);
    white-space: pre-line;
  }

  .confirm-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
    padding: 12px 20px 16px;
    border-top: 1px solid var(--border-subtle);
    background: var(--surface-original);
  }
</style>
