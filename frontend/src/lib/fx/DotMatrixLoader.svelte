<script lang="ts">
  import { onMount } from 'svelte';
  import { theme } from '../fx/theme.svelte';

  let { label = 'SYNCING NEURAL DATA...', size = 96 }: { label?: string; size?: number } = $props();
  let canvasEl: HTMLCanvasElement | undefined = $state();

  onMount(() => {
    const canvas = canvasEl;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    let rafId: number | null = null;
    let tick = 0;

    const draw = () => {
      if (document.hidden || theme.fxLevel === 'minimal') {
        rafId = null;
        return;
      }
      tick++;
      const cols = 16;
      const rows = 16;
      const cell = canvas.width / cols;
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const t = tick * 0.14;
      const cx = (cols - 1) / 2;
      const cy = (rows - 1) / 2;

      for (let y = 0; y < rows; y++) {
        for (let x = 0; x < cols; x++) {
          const dist = Math.hypot(x - cx, y - cy);
          const wave = Math.sin(dist * 0.9 - t) * 0.5 + 0.5;
          const isLit = wave > 0.48;
          ctx.fillStyle = isLit
            ? wave > 0.82
              ? '#f59e0b'
              : '#00f2fe'
            : 'rgba(100, 116, 139, 0.22)';
          const r = cell * (isLit ? 0.34 : 0.2);
          ctx.beginPath();
          ctx.arc(x * cell + cell / 2, y * cell + cell / 2, r, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      rafId = requestAnimationFrame(draw);
    };

    if (theme.fxLevel !== 'minimal') {
      rafId = requestAnimationFrame(draw);
    }

    return () => {
      if (rafId !== null) cancelAnimationFrame(rafId);
    };
  });
</script>

<div class="dot-loader" role="status" aria-live="polite">
  {#if theme.fxLevel !== 'minimal'}
    <canvas bind:this={canvasEl} width={size} height={size} class="dot-canvas"></canvas>
  {:else}
    <div class="minimal-spinner" aria-hidden="true"></div>
  {/if}
  <span class="dot-label font-mono">{label}</span>
</div>

<style>
  .dot-loader {
    display: inline-flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 20px;
    color: var(--accent-cyan);
  }

  .dot-canvas {
    border-radius: var(--radius-md);
    border: 1px solid var(--border-cyber);
    background: rgba(6, 10, 20, 0.72);
    padding: 6px;
  }

  .minimal-spinner {
    width: 28px;
    height: 28px;
    border-radius: 50%;
    border: 2px solid var(--border-cyber);
    border-top-color: var(--accent-cyan);
    animation: spin 0.8s linear infinite;
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  .dot-label {
    font-size: 12px;
    letter-spacing: 0.06em;
    color: var(--text-secondary);
  }
</style>
