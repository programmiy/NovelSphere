<script lang="ts">
  import { onMount } from 'svelte';
  import { appStore } from '../../stores/app.svelte';
  import { theme } from '../../lib/fx/theme.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import { router } from '../../lib/router.svelte';
  import { formatCompactChars, getEfficiencyTone } from '../../lib/formatMetrics';

  let liveClock = $state('--:--:--');
  let sfxEnabled = $state(cyberSound.enabled);
  let supportsNativePopover = $state(true);
  let manualPopoverOpen = $state(false);
  let activeJobOpen = $state(false);
  let popoverEl: HTMLDivElement | undefined = $state();
  let triggerBtnEl: HTMLButtonElement | undefined = $state();

  const POPOVER_ID = 'rpd-efficiency-popover';

  onMount(() => {
    supportsNativePopover =
      typeof HTMLElement !== 'undefined' && Object.hasOwn(HTMLElement.prototype, 'popover');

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

    const onDocClick = (e: MouseEvent) => {
      if (supportsNativePopover || !manualPopoverOpen) return;
      const target = e.target as Node | null;
      if (
        target &&
        !popoverEl?.contains(target) &&
        !triggerBtnEl?.contains(target)
      ) {
        manualPopoverOpen = false;
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (!supportsNativePopover && manualPopoverOpen && e.key === 'Escape') {
        manualPopoverOpen = false;
      }
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onKeyDown);

    return () => {
      clearInterval(timer);
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKeyDown);
    };
  });

  const quotaCalls = $derived(appStore.summary?.api_calls_today ?? 0);
  const quotaLimit = $derived(appStore.summary?.api_quota_limit ?? 500);
  const remainingRpd = $derived(
    appStore.summary?.remaining_rpd ?? Math.max(0, quotaLimit - quotaCalls)
  );
  const quotaPct = $derived.by(() => {
    if (quotaCalls <= 0) return 0;
    if (typeof appStore.summary?.quota_percentage === 'number') {
      return appStore.summary.quota_percentage;
    }
    return Number(((quotaCalls / Math.max(quotaLimit, 1)) * 100).toFixed(1));
  });

  const todayEpisodes = $derived(appStore.summary?.today_episodes_count ?? 0);
  const todayParagraphs = $derived(appStore.summary?.today_translations_count ?? 0);
  const todayKrChars = $derived(appStore.summary?.today_kr_chars ?? 0);
  const todayJpChars = $derived(appStore.summary?.today_jp_chars ?? 0);
  const eff = $derived(appStore.summary?.rpd_efficiency ?? null);
  const effTone = $derived(getEfficiencyTone(eff));
  const effDisplayPct = $derived(eff && eff.eff_pct !== null ? eff.eff_pct : null);
  const effAxisShort = $derived(
    eff && eff.dominant_axis !== 'none' ? eff.dominant_axis_label : ''
  );
  const avgCharsPerPara = $derived(
    appStore.treeStats && appStore.treeStats.total_count > 0
      ? Math.round(appStore.treeStats.total_length / appStore.treeStats.total_count)
      : 0
  );
  const resetHour = $derived(appStore.summary?.quota_reset_hour ?? 17);
  const err503 = $derived(appStore.summary?.error_503_calls_today ?? 0);
  const err429 = $derived(appStore.summary?.error_429_calls_today ?? 0);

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

  function handleEfficiencyClick() {
    cyberSound.play('click');
    if (!supportsNativePopover) {
      manualPopoverOpen = !manualPopoverOpen;
    }
  }
</script>

<header class="telemetry-hud">
  <div class="hud-left">
    <div class="hud-live-pill" class:is-offline={!appStore.sseConnected} title="실시간 SSE 텔레메트리 상태">
      <span class="live-dot"></span>
      <span class="font-mono">{appStore.sseConnected ? 'LIVE' : 'SYNC'}</span>
    </div>
    <h1 class="hud-title font-hud">{pageTitle}</h1>
    {#if appStore.summary?.is_active}
      <div class="active-job-wrap">
        <button
          type="button"
          class="active-job-chip"
          onclick={() => (activeJobOpen = !activeJobOpen)}
          title="클릭하여 진행 중인 작업 상세 보기"
        >
          <span class="material-icons spin-icon">sync</span>
          <span class="active-job-text">
            {appStore.summary.book_title || '번역 진행 중'} · {appStore.summary.current_sentence}/{appStore.summary.total_sentences}
          </span>
        </button>
        {#if activeJobOpen}
          <div class="active-job-popover cyber-panel" role="status">
            <div class="aj-head">
              <strong class="font-hud">{appStore.summary.book_title || '번역 작업'}</strong>
              <button type="button" class="btn btn-xs btn-ghost" onclick={() => (activeJobOpen = false)}>✕</button>
            </div>
            <div class="aj-ep">{appStore.summary.current_episode_title || appStore.summary.status_text}</div>
            <div class="aj-stats font-mono">
              <span>진행 {appStore.summary.current_sentence}/{appStore.summary.total_sentences} ({appStore.summary.percentage}%)</span>
              <span>RPM {appStore.summary.current_rpm ?? 0}</span>
            </div>
            <div class="aj-track">
              <div class="aj-fill" style:width={`${Math.min(100, Math.max(0, appStore.summary.percentage || 0))}%`}></div>
            </div>
          </div>
        {/if}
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
    <div class="metric-chip hide-tablet" title="문단당 평균 번역 글자 수">
      <span class="m-label">평균</span>
      <span class="m-val font-mono">{avgCharsPerPara}자</span>
    </div>
    <div
      class="metric-chip metric-today"
      title={`오늘 번역 실적: ${todayEpisodes}화 · ${todayParagraphs.toLocaleString()}문단 · 한글 ${todayKrChars.toLocaleString()}자 (원문 ${todayJpChars.toLocaleString()}자)`}
    >
      <span class="m-label">오늘</span>
      <span class="m-val font-mono">
        {todayEpisodes}화 · {todayParagraphs.toLocaleString()} · {formatCompactChars(todayKrChars)}
      </span>
    </div>
    <a
      href="/rpd"
      class="metric-chip metric-quota"
      class:is-warn={quotaPct >= 70 && quotaPct < 90}
      class:is-danger={quotaPct >= 90}
      title={`오늘 Gemini API 쿼터 사용량 · 리셋 매일 ${resetHour}:00 KST · 클릭하여 /rpd 이력 보기`}
    >
      <span class="m-label">RPD</span>
      <span class="m-val font-mono">{quotaCalls}/{quotaLimit} ({quotaPct}%)</span>
      <span class="quota-track" aria-hidden="true">
        <span class="quota-fill" style:width={`${Math.min(100, Math.max(0, quotaPct))}%`}></span>
      </span>
    </a>

    <button
      bind:this={triggerBtnEl}
      type="button"
      class="metric-chip metric-efficiency"
      class:is-idle={effTone === 'idle'}
      class:is-optimal={effTone === 'optimal'}
      class:is-warn={effTone === 'warn'}
      class:is-low={effTone === 'low'}
      onclick={handleEfficiencyClick}
      title={eff && effDisplayPct !== null
        ? `1 RPD당 번역 효율 ${effDisplayPct}% (${eff.dominant_axis_label} 주도 · 순수 ${eff.pure_eff_pct ?? '-'}%) · 클릭하여 상세 보기`
        : '1 RPD당 번역 효율 상세 보기 (오늘 호출 대기 중)'}
      {...({ popovertarget: POPOVER_ID } as Record<string, string>)}
    >
      <span class="m-label">효율</span>
      <span class="m-val font-mono">
        {effDisplayPct !== null ? `${effDisplayPct}%` : '-'}
      </span>
      {#if effAxisShort}
        <span class="eff-axis-tag">{effAxisShort}</span>
      {/if}
      <span class="quota-track" aria-hidden="true">
        <span
          class="quota-fill eff-fill"
          style:width={`${effDisplayPct !== null ? Math.min(100, Math.max(0, effDisplayPct)) : 0}%`}
        ></span>
      </span>
    </button>
  </div>

  <div
    bind:this={popoverEl}
    id={POPOVER_ID}
    class="eff-popover cyber-panel"
    class:is-open-fallback={!supportsNativePopover && manualPopoverOpen}
    {...({ popover: 'auto' } as Record<string, string>)}
  >
    <div class="eff-pop-head">
      <div class="eff-pop-title">
        <span class="material-icons eff-bolt">bolt</span>
        <span class="font-hud">1 RPD당 번역 효율</span>
      </div>
      {#if eff && eff.dominant_axis !== 'none'}
        <span
          class="cyber-badge"
          class:badge-emerald={effTone === 'optimal'}
          class:badge-amber={effTone === 'warn'}
          class:badge-ruby={effTone === 'low'}
        >
          {eff.dominant_axis_label} 주도 · {eff.density_label}
        </span>
      {:else}
        <span class="cyber-badge badge-cyan">호출 대기 중</span>
      {/if}
    </div>

    {#if eff}
      <div class="eff-compare-grid">
        <div class="eff-stat-box">
          <span class="eff-stat-lbl">실효 효율 (총 RPD)</span>
          <strong
            class="eff-stat-val font-mono"
            class:tone-optimal={effTone === 'optimal'}
            class:tone-warn={effTone === 'warn'}
            class:tone-low={effTone === 'low'}
          >
            {eff.eff_pct !== null ? `${eff.eff_pct}%` : '-'}
          </strong>
          <span class="eff-stat-sub font-mono">
            {eff.total_calls}회 소모{#if eff.raw_eff_pct !== null && eff.raw_eff_pct > 100} (실측 {eff.raw_eff_pct}%){/if}
          </span>
        </div>

        <div class="eff-stat-box">
          <span class="eff-stat-lbl">순수 청킹 (200 OK)</span>
          <strong class="eff-stat-val font-mono">
            {eff.pure_eff_pct !== null ? `${eff.pure_eff_pct}%` : '-'}
          </strong>
          <span class="eff-stat-sub font-mono">
            {#if eff.error_calls > 0}
              손실 -{eff.error_loss_pct}%p (503:{err503} · 429:{err429})
            {:else}
              성공 {eff.ok_calls}회 · 오류 0건
            {/if}
          </span>
        </div>
      </div>

      <div class="eff-axis-list">
        <div class="eff-axis-row">
          <div class="eff-axis-head">
            <span class="eff-axis-name">
              글자 축 (원문 JP)
              {#if eff.dominant_axis === 'chars'}
                <span class="mini-lead-pill">주도</span>
              {/if}
            </span>
            <span class="font-mono eff-axis-nums">
              {eff.jp_chars_per_call.toLocaleString()} / {eff.char_target.toLocaleString()}자 ({eff.char_eff_pct ?? 0}%)
            </span>
          </div>
          <div class="eff-bar-track">
            <div
              class="eff-bar-fill fill-cyan"
              style:width={`${Math.min(100, Math.max(0, eff.char_eff_pct ?? 0))}%`}
            ></div>
          </div>
          <div class="eff-axis-foot font-mono">
            번역 KR {eff.kr_chars_per_call.toLocaleString()}자/회 · 절대 상한 {eff.char_hard_limit.toLocaleString()}자
          </div>
        </div>

        <div class="eff-axis-row">
          <div class="eff-axis-head">
            <span class="eff-axis-name">
              문단 축 (밀도 연동)
              {#if eff.dominant_axis === 'paragraphs'}
                <span class="mini-lead-pill">주도</span>
              {/if}
            </span>
            <span class="font-mono eff-axis-nums">
              {eff.paras_per_call} / {eff.para_target}문단 ({eff.para_eff_pct ?? 0}%)
            </span>
          </div>
          <div class="eff-bar-track">
            <div
              class="eff-bar-fill fill-purple"
              style:width={`${Math.min(100, Math.max(0, eff.para_eff_pct ?? 0))}%`}
            ></div>
          </div>
          <div class="eff-axis-foot font-mono">
            평균 JP {eff.avg_jp_per_para}자 · KR {eff.avg_kr_per_para}자/문단 (상한 {eff.para_hard_limit})
          </div>
        </div>
      </div>

      <div class="eff-forecast-box">
        <div class="eff-forecast-title">
          <span>잔여 <strong class="font-mono">{remainingRpd} RPD</strong> 예상 처리량</span>
        </div>
        <div class="eff-forecast-grid font-mono">
          <div>
            <span class="fc-lbl">현재 페이스</span>
            <strong>약 {formatCompactChars(eff.est_remaining_kr_chars_pace ?? 0)}</strong>
            <span class="fc-sub">원문 {formatCompactChars(eff.est_remaining_jp_chars_pace ?? 0)}</span>
          </div>
          <div>
            <span class="fc-lbl">목표 최대 (1,840자)</span>
            <strong>최대 {formatCompactChars(eff.est_remaining_kr_chars_max ?? 0)}</strong>
            <span class="fc-sub">원문 {formatCompactChars(eff.est_remaining_jp_chars_max ?? 0)}</span>
          </div>
        </div>
      </div>
    {/if}

    <div class="eff-pop-foot">
      <span class="font-mono eff-today-chars">
        오늘 KR {todayKrChars.toLocaleString()}자 · JP {todayJpChars.toLocaleString()}자 · 리셋 {resetHour}:00
      </span>
      <a href="/rpd" class="btn btn-xs btn-cyber">/rpd 이력 ↗</a>
    </div>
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
    color: var(--text-primary);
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

  .metric-quota,
  .metric-efficiency {
    position: relative;
    padding-bottom: 6px;
    overflow: hidden;
    border-color: var(--border-cyber);
  }

  .metric-efficiency {
    cursor: pointer;
    transition: border-color 0.15s ease, box-shadow 0.15s ease;
  }

  .metric-efficiency:hover {
    box-shadow: var(--glow-cyan);
  }

  .metric-efficiency.is-optimal {
    border-color: color-mix(in srgb, var(--accent-emerald) 55%, transparent);
  }

  .metric-efficiency.is-optimal .m-val {
    color: var(--accent-emerald);
  }

  .metric-efficiency.is-optimal .eff-fill {
    background: var(--accent-emerald);
  }

  .metric-quota.is-warn,
  .metric-efficiency.is-warn {
    border-color: var(--border-amber);
  }

  .metric-efficiency.is-warn .m-val {
    color: var(--accent-amber);
  }

  .metric-quota.is-danger,
  .metric-efficiency.is-low {
    border-color: var(--border-danger);
  }

  .metric-efficiency.is-low .m-val {
    color: var(--accent-ruby);
  }

  .metric-efficiency.is-idle {
    border-color: var(--border-subtle);
  }

  .metric-efficiency.is-idle .m-val {
    color: var(--text-muted);
  }

  .eff-axis-tag {
    font-size: 10.5px;
    font-weight: 700;
    padding: 1px 5px;
    border-radius: 999px;
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    color: var(--text-secondary);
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

  .metric-quota.is-warn .quota-fill,
  .metric-efficiency.is-warn .eff-fill {
    background: var(--accent-amber);
  }

  .metric-quota.is-danger .quota-fill,
  .metric-efficiency.is-low .eff-fill {
    background: var(--accent-ruby);
  }

  /* Popover panel for RPD efficiency breakdown */
  .eff-popover {
    width: min(92vw, 384px);
    padding: 14px;
    background: var(--surface-modal);
    color: var(--text-primary);
    border: 1px solid var(--border-cyber);
    box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45), var(--glow-cyan);
  }

  .eff-popover:is(:popover-open, .\:popover-open) {
    display: flex;
    flex-direction: column;
    gap: 11px;
  }

  .eff-popover::backdrop {
    background: transparent;
  }

  @supports not selector(:popover-open) {
    .eff-popover:not(.\:popover-open) {
      display: none;
    }

    .eff-popover.is-open-fallback {
      position: fixed;
      top: calc(var(--hud-height) + 8px);
      right: 16px;
      z-index: 60;
      display: flex;
      flex-direction: column;
      gap: 11px;
    }
  }

  @supports (position-area: block-end) {
    [popover].eff-popover {
      inset: auto;
      margin: 0;
      margin-top: 8px;
      position-area: block-end span-inline-start;
      position-try-fallbacks: flip-block, flip-inline, flip-block flip-inline;
    }
  }

  .eff-pop-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .eff-pop-title {
    display: flex;
    align-items: center;
    gap: 5px;
    font-size: 13.5px;
    font-weight: 700;
  }

  .eff-bolt {
    font-size: 17px;
    color: var(--accent-amber);
  }

  .eff-compare-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }

  .eff-stat-box {
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .eff-stat-lbl {
    font-size: 11px;
    color: var(--text-muted);
    font-weight: 600;
  }

  .eff-stat-val {
    font-size: 18px;
    font-weight: 800;
    color: var(--accent-cyan);
  }

  .eff-stat-val.tone-optimal {
    color: var(--accent-emerald);
  }

  .eff-stat-val.tone-warn {
    color: var(--accent-amber);
  }

  .eff-stat-val.tone-low {
    color: var(--accent-ruby);
  }

  .eff-stat-sub {
    font-size: 10.5px;
    color: var(--text-secondary);
  }

  .eff-axis-list {
    display: flex;
    flex-direction: column;
    gap: 9px;
  }

  .eff-axis-row {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .eff-axis-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 11.5px;
  }

  .eff-axis-name {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-weight: 700;
    color: var(--text-primary);
  }

  .eff-axis-nums {
    font-size: 11.5px;
    font-weight: 700;
    color: var(--text-secondary);
  }

  .mini-lead-pill {
    font-size: 10px;
    font-weight: 700;
    padding: 0 5px;
    border-radius: 999px;
    background: var(--tint-cyan);
    border: 1px solid var(--border-cyber);
    color: var(--accent-cyan);
  }

  .eff-bar-track {
    height: 6px;
    border-radius: 999px;
    background: rgba(148, 163, 184, 0.22);
    overflow: hidden;
  }

  .eff-bar-fill {
    height: 100%;
    border-radius: 999px;
    transition: width 0.25s ease;
  }

  .eff-bar-fill.fill-cyan {
    background: linear-gradient(90deg, var(--accent-blue), var(--accent-cyan));
  }

  .eff-bar-fill.fill-purple {
    background: linear-gradient(90deg, var(--accent-indigo), var(--accent-purple));
  }

  .eff-axis-foot {
    font-size: 10.5px;
    color: var(--text-muted);
  }

  .eff-forecast-box {
    padding: 9px 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .eff-forecast-title {
    font-size: 11.5px;
    color: var(--text-secondary);
  }

  .eff-forecast-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    font-size: 11.5px;
  }

  .eff-forecast-grid > div {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }

  .fc-lbl {
    font-size: 10.5px;
    color: var(--text-muted);
  }

  .fc-sub {
    font-size: 10.5px;
    color: var(--text-secondary);
  }

  .eff-pop-foot {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding-top: 6px;
    border-top: 1px solid var(--border-subtle);
  }

  .eff-today-chars {
    font-size: 10.5px;
    color: var(--text-muted);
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

  .active-job-wrap {
    position: relative;
  }

  .active-job-popover {
    position: absolute;
    top: calc(100% + 8px);
    left: 0;
    width: 300px;
    padding: 10px 12px;
    z-index: 40;
    display: flex;
    flex-direction: column;
    gap: 6px;
    border-color: var(--accent-cyan);
    box-shadow: var(--glow-cyan);
  }

  .aj-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 12.5px;
  }

  .aj-ep {
    font-size: 11.5px;
    color: var(--text-secondary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .aj-stats {
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: var(--accent-cyan);
  }

  .aj-track {
    height: 6px;
    border-radius: 999px;
    background: var(--surface-original);
    overflow: hidden;
  }

  .aj-fill {
    height: 100%;
    background: linear-gradient(90deg, var(--accent-blue), var(--accent-cyan));
  }

  @media (max-width: 1199px) {
    .hide-tablet {
      display: none;
    }
  }
</style>
