<script lang="ts">
  import { onMount } from 'svelte';
  import { appStore } from '../../stores/app.svelte';
  import { theme } from '../../lib/fx/theme.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import { router } from '../../lib/router.svelte';

  let liveClock = $state('--:--:--');
  let sfxEnabled = $state(cyberSound.enabled);

  onMount(() => {
    const updateClock = () => {
      const now = new Date();
      liveClock = now.toLocaleTimeString('ko-KR', {
        hour12: false,
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
      });
    };
    updateClock();
    const timer = setInterval(updateClock, 1000);
    return () => clearInterval(timer);
  });

  const quotaCalls = $derived(appStore.summary?.api_calls_today ?? 0);
  const quotaLimit = $derived(appStore.summary?.api_quota_limit ?? 500);
  const quotaPct = $derived.by(() => {
    if (quotaCalls <= 0) return 0;
    if (typeof appStore.summary?.quota_percentage === 'number') return appStore.summary.quota_percentage;
    return Number(((quotaCalls / Math.max(quotaLimit, 1)) * 100).toFixed(1));
  });

  const todayEpisodes = $derived(appStore.summary?.today_episodes_count ?? 0);
  const todayParagraphs = $derived(appStore.summary?.today_translations_count ?? 0);

  const pageTitle = $derived.by(() => {
    switch (router.current) {
      case 'translations':
        return '번역 데이터 브라우저';
      case 'analytics':
        return '통계 & 품질 심층 분석';
      case 'unclassified':
        return '미분류 소설 보관소';
      case 'restore':
        return '알림 · 휴지통 · 예외 센터';
      case 'highlights':
        return '태블릿 수정 대기 마킹';
    }
  });
</script>

<header class="telemetry-hud">
  <div class="hud-left">
    <div class="hud-live-pill" class:is-offline={!appStore.sseConnected} title="실시간 SSE 텔레메트리 상태">
      <span class="live-dot"></span>
      <span class="font-mono">{appStore.sseConnected ? 'LIVE' : 'SYNC'}</span>
    </div>
    <h1 class="hud-title font-hud">{pageTitle}</h1>
    {#if appStore.summary?.is_active}
      <div class="active-job-chip">
        <span class="material-icons spin-icon">sync</span>
        <span class="active-job-text">
          {appStore.summary.book_title || '번역 진행 중'} · {appStore.summary.current_sentence}/{appStore.summary.total_sentences}
        </span>
      </div>
    {/if}
  </div>

  <div class="hud-metrics" aria-label="핵심 번역 지표">
    <div class="metric-chip" title="등록된 전체 소설 수">
      <span class="m-label">작품</span>
      <span class="m-val font-mono">{(appStore.treeStats?.total_books ?? 0).toLocaleString()}</span>
    </div>
    <div class="metric-chip" title="번역된 전체 회차 수">
      <span class="m-label">회차</span>
      <span class="m-val font-mono">{(appStore.treeStats?.total_episodes ?? 0).toLocaleString()}</span>
    </div>
    <div class="metric-chip" title="전체 번역 문단 수">
      <span class="m-label">문단</span>
      <span class="m-val font-mono">{(appStore.treeStats?.total_count ?? 0).toLocaleString()}</span>
    </div>
    <div class="metric-chip hide-tablet" title="누적 번역 글자 수">
      <span class="m-label">글자</span>
      <span class="m-val font-mono">{(appStore.treeStats?.total_length ?? 0).toLocaleString()}</span>
    </div>
    <div class="metric-chip metric-today" title="오늘 번역된 회차 및 문단 수">
      <span class="m-label">오늘</span>
      <span class="m-val font-mono">{todayEpisodes}화 · {todayParagraphs.toLocaleString()}</span>
    </div>
    <a
      href="/rpd"
      class="metric-chip metric-quota"
      class:is-warn={quotaPct >= 70 && quotaPct < 90}
      class:is-danger={quotaPct >= 90}
      title="오늘 Gemini API 쿼터 사용량 · 클릭하여 /rpd 일별 이력 보기"
    >
      <span class="m-label">RPD</span>
      <span class="m-val font-mono">{quotaCalls}/{quotaLimit} ({quotaPct}%)</span>
      <span class="quota-track" aria-hidden="true">
        <span class="quota-fill" style:width={`${Math.min(100, Math.max(0, quotaPct))}%`}></span>
      </span>
    </a>
  </div>

  <div class="hud-controls">
    <button
      type="button"
      class="btn btn-sm btn-cyber touch-target"
      onclick={() => {
        cyberSound.play('click');
        appStore.commandPaletteOpen = true;
      }}
      title="커맨드 팔레트 열기 (Ctrl+K)"
    >
      <span class="material-icons" style="font-size:16px">search</span>
      <span class="font-mono cmd-kbd">Ctrl+K</span>
    </button>

    <button
      type="button"
      class="btn btn-sm touch-target fx-badge-btn"
      onclick={() => {
        cyberSound.play('toggle');
        theme.cycleFxLevel();
      }}
      title={`시각 효과 레벨 전환 (현재: ${theme.fxLevel})`}
    >
      <span class="material-icons" style="font-size:16px">auto_awesome</span>
      <span class="font-mono hide-tablet">{theme.fxLevel.toUpperCase()}</span>
    </button>

    <button
      type="button"
      class="btn btn-sm touch-target"
      onclick={() => {
        sfxEnabled = !sfxEnabled;
        cyberSound.setEnabled(sfxEnabled);
      }}
      title={sfxEnabled ? '효과음 끄기' : '효과음 켜기'}
      aria-label={sfxEnabled ? '효과음 끄기' : '효과음 켜기'}
    >
      <span class="material-icons" style="font-size:17px">{sfxEnabled ? 'volume_up' : 'volume_off'}</span>
    </button>

    <button
      type="button"
      class="btn btn-sm touch-target"
      onclick={() => {
        cyberSound.play('toggle');
        theme.toggleScheme();
      }}
      title={`테마 전환 (현재: ${theme.resolvedScheme === 'dark' ? 'Deep Space 다크' : 'Crystal 라이트'})`}
      aria-label="라이트/다크 테마 전환"
    >
      <span class="material-icons" style="font-size:17px">
        {theme.resolvedScheme === 'dark' ? 'light_mode' : 'dark_mode'}
      </span>
    </button>

    <span class="hud-clock font-mono hide-tablet">{liveClock}</span>
  </div>
</header>

<style>
  .telemetry-hud {
    height: var(--hud-height);
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding: 0 16px;
    background: var(--surface-hud);
    border-bottom: 1px solid var(--border-cyber);
    backdrop-filter: blur(12px);
    z-index: 15;
  }

  .hud-left {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }

  .hud-live-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 8px;
    border-radius: 999px;
    background: var(--tint-emerald);
    border: 1px solid color-mix(in srgb, var(--accent-emerald) 45%, transparent);
    color: var(--accent-emerald);
    font-size: 11px;
    font-weight: 700;
  }

  .hud-live-pill.is-offline {
    background: var(--tint-amber);
    border-color: var(--border-amber);
    color: var(--accent-amber);
  }

  .live-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
    box-shadow: 0 0 8px currentColor;
  }

  .hud-title {
    font-size: 16px;
    font-weight: 700;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .active-job-chip {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 3px 10px;
    border-radius: 999px;
    background: var(--tint-cyan);
    border: 1px solid var(--border-cyber);
    color: var(--accent-cyan);
    font-size: 12px;
    max-width: 260px;
  }

  .active-job-text {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .spin-icon {
    font-size: 14px;
    animation: spin 1.6s linear infinite;
  }

  @keyframes spin {
    to {
      transform: rotate(360deg);
    }
  }

  .hud-metrics {
    display: flex;
    align-items: center;
    gap: 6px;
    overflow-x: auto;
  }

  .metric-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 4px 9px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    font-size: 12px;
    white-space: nowrap;
  }

  .m-label {
    color: var(--text-muted);
    font-weight: 600;
  }

  .m-val {
    font-weight: 700;
    color: var(--text-primary);
  }

  .metric-today .m-val {
    color: var(--accent-emerald);
  }

  .metric-quota {
    position: relative;
    padding-bottom: 6px;
    overflow: hidden;
    border-color: var(--border-cyber);
  }

  .metric-quota.is-warn {
    border-color: var(--border-amber);
  }

  .metric-quota.is-danger {
    border-color: var(--border-danger);
  }

  .quota-track {
    position: absolute;
    left: 0;
    right: 0;
    bottom: 0;
    height: 3px;
    background: rgba(148, 163, 184, 0.2);
  }

  .quota-fill {
    display: block;
    height: 100%;
    background: var(--accent-cyan);
    transition: width 0.3s ease;
  }

  .metric-quota.is-warn .quota-fill {
    background: var(--accent-amber);
  }

  .metric-quota.is-danger .quota-fill {
    background: var(--accent-ruby);
  }

  .hud-controls {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }

  .cmd-kbd {
    font-size: 11px;
  }

  .hud-clock {
    font-size: 12px;
    color: var(--text-muted);
    padding-left: 4px;
  }

  @media (max-width: 1199px) {
    .hide-tablet {
      display: none;
    }
  }
</style>
