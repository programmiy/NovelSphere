<script lang="ts">
  import { onMount } from 'svelte';
  import { theme } from '../fx/theme.svelte';

  let hostEl: HTMLDivElement | undefined = $state();
  let canvasEl: HTMLCanvasElement | undefined = $state();

  onMount(() => {
    const host = hostEl;
    const canvas = canvasEl;
    if (!host || !canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    let reducedMotion = motionQuery.matches;
    let skippedByVisibility = false;
    let rafId: number | null = null;
    let width = 0;
    let height = 0;

    interface Particle {
      x: number;
      y: number;
      vx: number;
      vy: number;
      r: number;
      hue: string;
    }

    let particles: Particle[] = [];

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    const seedParticles = (count: number) => {
      const palette = ['#00f2fe', '#3b82f6', '#a855f7', '#f59e0b'];
      particles = Array.from({ length: count }, (_, idx) => ({
        x: Math.random() * (width || 1280),
        y: Math.random() * (height || 800),
        vx: (Math.random() - 0.5) * 0.36,
        vy: (Math.random() - 0.5) * 0.36,
        r: 1.1 + (idx % 3) * 0.55,
        hue: palette[idx % palette.length],
      }));
    };

    const shouldRun = () =>
      !reducedMotion &&
      !skippedByVisibility &&
      !document.hidden &&
      theme.fxLevel !== 'minimal';

    const stopLoop = () => {
      if (rafId !== null) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
      ctx.clearRect(0, 0, width, height);
    };

    const renderFrame = () => {
      if (!shouldRun()) {
        stopLoop();
        return;
      }

      const targetCount = theme.fxLevel === 'full' ? 42 : 18;
      if (particles.length !== targetCount) {
        seedParticles(targetCount);
      }

      ctx.clearRect(0, 0, width, height);
      const isDark = theme.resolvedScheme === 'dark';
      const dotAlpha = isDark ? 0.55 : 0.32;
      const lineAlpha = isDark ? 0.12 : 0.08;

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];
        p.x += p.vx;
        p.y += p.vy;
        if (p.x < 0 || p.x > width) p.vx *= -1;
        if (p.y < 0 || p.y > height) p.vy *= -1;

        ctx.globalAlpha = dotAlpha;
        ctx.fillStyle = p.hue;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        ctx.fill();

        if (theme.fxLevel === 'full') {
          for (let j = i + 1; j < particles.length; j++) {
            const q = particles[j];
            const dx = p.x - q.x;
            const dy = p.y - q.y;
            const distSq = dx * dx + dy * dy;
            if (distSq < 15000) {
              ctx.globalAlpha = lineAlpha * (1 - distSq / 15000);
              ctx.strokeStyle = isDark ? '#00f2fe' : '#2563eb';
              ctx.lineWidth = 0.7;
              ctx.beginPath();
              ctx.moveTo(p.x, p.y);
              ctx.lineTo(q.x, q.y);
              ctx.stroke();
            }
          }
        }
      }

      ctx.globalAlpha = 1;
      rafId = requestAnimationFrame(renderFrame);
    };

    const syncLoop = () => {
      if (shouldRun()) {
        if (rafId === null) {
          rafId = requestAnimationFrame(renderFrame);
        }
      } else {
        stopLoop();
      }
    };

    const handleContentVisibility = (event: Event) => {
      const cvEvent = event as Event & { skipped?: boolean };
      skippedByVisibility = Boolean(cvEvent.skipped);
      syncLoop();
    };

    const handleVisibilityChange = () => syncLoop();
    const handleMotionChange = (e: MediaQueryListEvent) => {
      reducedMotion = e.matches;
      syncLoop();
    };

    resize();
    window.addEventListener('resize', resize, { passive: true });
    document.addEventListener('visibilitychange', handleVisibilityChange);
    motionQuery.addEventListener('change', handleMotionChange);
    host.addEventListener('contentvisibilityautostatechange', handleContentVisibility);

    $effect(() => {
      // React to fxLevel or resolvedScheme changes
      void theme.fxLevel;
      void theme.resolvedScheme;
      syncLoop();
    });

    return () => {
      stopLoop();
      window.removeEventListener('resize', resize);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      motionQuery.removeEventListener('change', handleMotionChange);
      host.removeEventListener('contentvisibilityautostatechange', handleContentVisibility);
    };
  });
</script>

<div class="cyber-bg-stage" bind:this={hostEl} aria-hidden="true">
  <canvas bind:this={canvasEl} class="cyber-particle-canvas"></canvas>
  <div class="cyber-grid-layer" class:is-minimal={theme.fxLevel === 'minimal'}></div>
  {#if theme.fxLevel !== 'minimal'}
    <div class="cyber-aurora-glow"></div>
  {/if}
  {#if theme.fxLevel === 'full'}
    <div class="cyber-scanlines"></div>
  {/if}
</div>

<style>
  .cyber-bg-stage {
    position: fixed;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    overflow: hidden;
    content-visibility: auto;
    contain-intrinsic-size: auto none auto 100vh;
  }

  .cyber-particle-canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
  }

  .cyber-grid-layer {
    position: absolute;
    inset: 0;
    background-size: 44px 44px;
    background-image:
      linear-gradient(to right, color-mix(in srgb, var(--accent-cyan) 6%, transparent) 1px, transparent 1px),
      linear-gradient(to bottom, color-mix(in srgb, var(--accent-cyan) 6%, transparent) 1px, transparent 1px);
    mask-image: radial-gradient(circle at 50% 45%, black 35%, transparent 96%);
  }

  .cyber-grid-layer.is-minimal {
    opacity: 0.45;
  }

  .cyber-aurora-glow {
    position: absolute;
    inset: 0;
    background:
      radial-gradient(circle at 14% 18%, color-mix(in srgb, var(--accent-blue) 12%, transparent), transparent 44%),
      radial-gradient(circle at 86% 22%, color-mix(in srgb, var(--accent-purple) 11%, transparent), transparent 44%),
      radial-gradient(circle at 52% 88%, color-mix(in srgb, var(--accent-cyan) 9%, transparent), transparent 48%);
  }

  .cyber-scanlines {
    position: absolute;
    inset: 0;
    background: linear-gradient(rgba(18, 16, 16, 0) 50%, rgba(0, 0, 0, 0.14) 50%);
    background-size: 100% 4px;
    opacity: 0.25;
  }
</style>
