<script lang="ts">
  import { toast } from '../../lib/toast.svelte';
</script>

<div class="toast-stack" aria-live="polite" aria-atomic="false">
  {#each toast.items as item (item.id)}
    <div class={`cyber-toast toast-${item.type}`} role="status">
      <span class="material-icons toast-ic">
        {item.type === 'success'
          ? 'check_circle'
          : item.type === 'error'
            ? 'error'
            : item.type === 'warning'
              ? 'warning'
              : 'info'}
      </span>
      <span class="toast-msg">{item.message}</span>
      <button type="button" class="toast-x" onclick={() => toast.dismiss(item.id)} aria-label="알림 닫기">
        ×
      </button>
    </div>
  {/each}
</div>

<style>
  .toast-stack {
    position: fixed;
    right: 18px;
    bottom: 18px;
    z-index: 90;
    display: flex;
    flex-direction: column;
    gap: 8px;
    max-width: min(92vw, 400px);
    pointer-events: none;
  }

  .cyber-toast {
    pointer-events: auto;
    display: flex;
    align-items: center;
    gap: 9px;
    padding: 10px 13px;
    border-radius: var(--radius-md);
    background: var(--surface-modal);
    border: 1px solid var(--border-cyber);
    box-shadow: var(--shadow-panel);
    color: var(--text-primary);
    font-size: 13px;
  }

  .toast-success {
    border-color: color-mix(in srgb, var(--accent-emerald) 60%, transparent);
  }
  .toast-success .toast-ic {
    color: var(--accent-emerald);
  }

  .toast-error {
    border-color: var(--border-danger);
  }
  .toast-error .toast-ic {
    color: var(--accent-ruby);
  }

  .toast-warning {
    border-color: var(--border-amber);
  }
  .toast-warning .toast-ic {
    color: var(--accent-amber);
  }

  .toast-info .toast-ic {
    color: var(--accent-cyan);
  }

  .toast-msg {
    flex: 1;
    line-height: 1.4;
  }

  .toast-x {
    font-size: 16px;
    line-height: 1;
    color: var(--text-muted);
    padding: 2px 4px;
  }

  .toast-x:hover {
    color: var(--text-primary);
  }
</style>
