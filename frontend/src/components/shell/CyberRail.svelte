<script lang="ts">
  import { router, type V2Route } from '../../lib/router.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { AMBIENT_TRACKS, cyberSound, type AmbientTrackId } from '../../lib/fx/sound';
  import { theme, type FxLevel } from '../../lib/fx/theme.svelte';

  let settingsOpen = $state(false);
  let sfxEnabled = $state(cyberSound.enabled);
  let sfxVol = $state(Math.round(cyberSound.sfxVolume * 100));
  let ambientTrack = $state<AmbientTrackId>(cyberSound.ambientTrack);
  let ambientVol = $state(Math.round(cyberSound.ambientVolume * 100));

  const v2NavItems: Array<{ route: V2Route; icon: string; label: string; badgeType?: 'unclassified' | 'restore' | 'highlights' | 'integrity' }> = [
    { route: 'translations', icon: 'library_books', label: '번역 브라우저' },
    { route: 'analytics', icon: 'insights', label: '통계 & 품질 분석' },
    { route: 'unclassified', icon: 'inventory_2', label: '미분류 보관함', badgeType: 'unclassified' },
    { route: 'restore', icon: 'notifications_active', label: '알림·복원 센터', badgeType: 'restore' },
    { route: 'highlights', icon: 'edit_note', label: '태블릿 마킹', badgeType: 'highlights' },
    { route: 'integrity', icon: 'radar', label: '무결성 레이더', badgeType: 'integrity' },
  ];

  const externalConsoles = [
    { href: '/decisions', icon: 'balance', label: 'Decisions 허브' },
    { href: '/rpd', icon: 'bar_chart', label: 'RPD 일별 이력' },
    { href: '/db_editor', icon: 'menu_book', label: '인명·용어 교정기' },
    { href: '/ai_review', icon: 'psychology', label: 'AI 번역 검수' },
    { href: '/special_batch', icon: 'bolt', label: '특별 적재 검수' },
    { href: '/ai_reretranslate', icon: 'autorenew', label: 'AI 재재번역 센터' },
  ];

  function getBadgeCount(type?: 'unclassified' | 'restore' | 'highlights' | 'integrity'): number {
    if (type === 'unclassified') return appStore.unclassifiedCount;
    if (type === 'restore') return appStore.restoreNotifCount;
    if (type === 'highlights') return appStore.highlightsCount;
    if (type === 'integrity') return appStore.revisionAlertCount;
    return 0;
  }

  function handleNav(route: V2Route) {
    cyberSound.play('click');
    router.navigate(route);
  }
</script>

<aside class="cyber-rail" class:is-collapsed={appStore.railCollapsed} aria-label="관리자 주 내비게이션">
  <div class="rail-brand">
    {#if !appStore.railCollapsed}
      <div class="brand-lockup">
        <span class="brand-tag font-cyber">LANOVEL</span>
        <span class="brand-ver badge-cyan cyber-badge">V2 HUD</span>
      </div>
    {/if}
    <button
      type="button"
      class="btn btn-ghost btn-sm rail-collapse-btn touch-target"
      onclick={() => {
        cyberSound.play('toggle');
        appStore.toggleRail();
      }}
      title={appStore.railCollapsed ? '사이드바 펼치기' : '사이드바 접기'}
      aria-label={appStore.railCollapsed ? '사이드바 펼치기' : '사이드바 접기'}
    >
      <span class="material-icons">{appStore.railCollapsed ? 'chevron_right' : 'chevron_left'}</span>
    </button>
  </div>

  <div class="rail-scroll">
    <section class="rail-section">
      {#if !appStore.railCollapsed}
        <h2 class="rail-heading font-hud">CORE WORKSPACES</h2>
      {/if}
      <ul class="rail-list">
        {#each v2NavItems as item}
          {@const count = getBadgeCount(item.badgeType)}
          <li>
            <button
              type="button"
              class="rail-item touch-target"
              class:is-active={router.current === item.route}
              onclick={() => handleNav(item.route)}
              title={item.label}
            >
              <span class="material-icons rail-icon">{item.icon}</span>
              {#if !appStore.railCollapsed}
                <span class="rail-label">{item.label}</span>
              {/if}
              {#if count > 0}
                <span
                  class="rail-badge cyber-badge"
                  class:badge-amber={item.badgeType === 'highlights'}
                  class:badge-ruby={item.badgeType === 'restore' || item.badgeType === 'integrity'}
                  class:badge-cyan={item.badgeType === 'unclassified'}
                >
                  {count}
                </span>
              {/if}
            </button>
          </li>
        {/each}
      </ul>
    </section>

    <section class="rail-section">
      {#if !appStore.railCollapsed}
        <h2 class="rail-heading font-hud">UTILITIES &amp; OPS</h2>
      {/if}
      <ul class="rail-list">
        <li>
          <button
            type="button"
            class="rail-item touch-target"
            onclick={() => {
              cyberSound.play('click');
              appStore.openFindReplace(null);
            }}
            title="전체 찾아 바꾸기"
          >
            <span class="material-icons rail-icon">find_replace</span>
            {#if !appStore.railCollapsed}
              <span class="rail-label">전체 찾아 바꾸기</span>
            {/if}
          </button>
        </li>
        <li>
          <button
            type="button"
            class="rail-item touch-target"
            onclick={() => {
              cyberSound.play('click');
              appStore.appReleaseOpen = true;
            }}
            title="안드로이드 앱 릴리즈"
          >
            <span class="material-icons rail-icon">smartphone</span>
            {#if !appStore.railCollapsed}
              <span class="rail-label">앱 릴리즈 관리</span>
            {/if}
          </button>
        </li>
        <li>
          <a href="/logs" class="rail-item touch-target" title="실시간 서버 로그 뷰어">
            <span class="material-icons rail-icon">terminal</span>
            {#if !appStore.railCollapsed}
              <span class="rail-label">서버 로그 뷰어</span>
            {/if}
          </a>
        </li>
        <li>
          <button
            type="button"
            class="rail-item touch-target"
            class:is-active={settingsOpen}
            onclick={() => {
              cyberSound.play('click');
              settingsOpen = !settingsOpen;
            }}
            title="FX · 사운드 · 시스템 설정"
          >
            <span class="material-icons rail-icon">tune</span>
            {#if !appStore.railCollapsed}
              <span class="rail-label">FX &amp; 시스템 설정</span>
            {/if}
          </button>
        </li>
      </ul>

      {#if settingsOpen && !appStore.railCollapsed}
        <div class="rail-settings-box">
          <div class="setting-row">
            <span class="setting-key font-hud">FX 레벨</span>
            <div class="fx-pills">
              {#each (['full', 'balanced', 'minimal'] as FxLevel[]) as lvl}
                <button
                  type="button"
                  class="fx-pill"
                  class:is-selected={theme.fxLevel === lvl}
                  onclick={() => {
                    cyberSound.play('toggle');
                    theme.setFxLevel(lvl);
                  }}
                >
                  {lvl === 'full' ? 'Full' : lvl === 'balanced' ? 'Balanced' : 'Minimal'}
                </button>
              {/each}
            </div>
          </div>

          <div class="setting-row">
            <label class="setting-check">
              <input
                type="checkbox"
                checked={sfxEnabled}
                onchange={(e) => {
                  sfxEnabled = (e.currentTarget as HTMLInputElement).checked;
                  cyberSound.setEnabled(sfxEnabled);
                }}
              />
              <span>인터랙션 사운드 ({sfxVol}%)</span>
            </label>
            <input
              type="range"
              min="0"
              max="100"
              value={sfxVol}
              oninput={(e) => {
                sfxVol = Number((e.currentTarget as HTMLInputElement).value);
                cyberSound.setSfxVolume(sfxVol / 100);
              }}
            />
          </div>

          <div class="setting-row">
            <span class="setting-key font-hud">배경음 ({ambientVol}%)</span>
            <select
              class="cyber-select"
              value={ambientTrack}
              onchange={(e) => {
                ambientTrack = (e.currentTarget as HTMLSelectElement).value as AmbientTrackId;
                cyberSound.startAmbient(ambientTrack);
              }}
            >
              {#each AMBIENT_TRACKS as tr}
                <option value={tr.id}>{tr.label}</option>
              {/each}
            </select>
            <input
              type="range"
              min="0"
              max="100"
              value={ambientVol}
              oninput={(e) => {
                ambientVol = Number((e.currentTarget as HTMLInputElement).value);
                cyberSound.setAmbientVolume(ambientVol / 100);
              }}
            />
          </div>

          <div class="setting-row setting-inline">
            <span class="setting-key font-hud">시작 시 자동 실행</span>
            <button
              type="button"
              role="switch"
              aria-checked={appStore.autoStart}
              class="autostart-switch cyber-badge touch-target"
              class:badge-emerald={appStore.autoStart}
              class:badge-amber={!appStore.autoStart}
              onclick={() => {
                cyberSound.play('toggle');
                void appStore.toggleAutoStart(!appStore.autoStart);
              }}
              title="Windows/서버 시작 시 자동 실행 전환"
            >
              {appStore.autoStart ? 'ON' : 'OFF'}
            </button>
          </div>

          <button
            type="button"
            class="btn btn-sm btn-cyber"
            onclick={() => appStore.clearTitleCache()}
          >
            <span class="material-icons" style="font-size:15px">bolt</span>
            제목 캐시 초기화
          </button>
        </div>
      {/if}
    </section>

    <section class="rail-section">
      {#if !appStore.railCollapsed}
        <h2 class="rail-heading font-hud">LINKED CONSOLES (V1)</h2>
      {/if}
      <ul class="rail-list">
        {#each externalConsoles as ext}
          <li>
            <a href={ext.href} class="rail-item touch-target" title={`${ext.label} (V1 콘솔 열기)`}>
              <span class="material-icons rail-icon">{ext.icon}</span>
              {#if !appStore.railCollapsed}
                <span class="rail-label">{ext.label}</span>
                <span class="material-icons ext-arrow">north_east</span>
              {/if}
            </a>
          </li>
        {/each}
      </ul>
    </section>
  </div>

  <div class="rail-footer">
    <a href="/" class="rail-item touch-target" title="서재 차분기관으로 귀환">
      <span class="material-icons rail-icon">home</span>
      {#if !appStore.railCollapsed}
        <span class="rail-label">서재로 귀환</span>
      {/if}
    </a>
    <a href="/admin" class="rail-item touch-target" title="기존 V1 관리자 대시보드로 전환">
      <span class="material-icons rail-icon">history</span>
      {#if !appStore.railCollapsed}
        <span class="rail-label">V1 구버전 (/admin)</span>
      {/if}
    </a>
  </div>
</aside>

<style>
  .cyber-rail {
    width: var(--rail-width);
    flex-shrink: 0;
    height: 100%;
    display: flex;
    flex-direction: column;
    background: var(--surface-rail);
    border-right: 1px solid var(--border-cyber);
    backdrop-filter: blur(14px);
    z-index: 20;
    transition: width 0.2s ease;
  }

  .cyber-rail.is-collapsed {
    width: var(--rail-collapsed);
  }

  .rail-brand {
    height: var(--hud-height);
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 0 12px;
    border-bottom: 1px solid var(--border-subtle);
  }

  .cyber-rail.is-collapsed .rail-brand {
    justify-content: center;
    padding: 0 6px;
  }

  .brand-lockup {
    display: flex;
    align-items: center;
    gap: 8px;
    overflow: hidden;
  }

  .brand-tag {
    font-size: 15px;
    font-weight: 800;
    color: var(--accent-cyan);
    text-shadow: 0 0 12px color-mix(in srgb, var(--accent-cyan) 40%, transparent);
  }

  .brand-ver {
    font-size: 10px;
  }

  .rail-scroll {
    flex: 1;
    overflow-y: auto;
    padding: 10px 8px;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .rail-section {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .rail-heading {
    padding: 2px 10px 4px;
    font-size: 10.5px;
    font-weight: 700;
    letter-spacing: 0.08em;
    color: var(--text-muted);
  }

  .rail-list {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .rail-item {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 10px;
    border-radius: var(--radius-sm);
    color: var(--text-secondary);
    font-size: 13px;
    font-weight: 600;
    border: 1px solid transparent;
    transition: background-color 0.14s ease, color 0.14s ease, border-color 0.14s ease;
    position: relative;
  }

  .cyber-rail.is-collapsed .rail-item {
    justify-content: center;
    padding: 9px 6px;
  }

  .rail-item:hover {
    background: var(--surface-row-hover);
    color: var(--text-primary);
  }

  .rail-item.is-active {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
    color: var(--accent-cyan);
    box-shadow: var(--glow-cyan);
  }

  .rail-icon {
    font-size: 19px;
    flex-shrink: 0;
  }

  .rail-label {
    flex: 1;
    text-align: left;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .rail-badge {
    font-size: 10.5px;
    padding: 1px 6px;
  }

  .cyber-rail.is-collapsed .rail-badge {
    position: absolute;
    top: 3px;
    right: 4px;
    padding: 0 4px;
    font-size: 9.5px;
  }

  .ext-arrow {
    font-size: 14px;
    opacity: 0.55;
  }

  .rail-settings-box {
    margin-top: 6px;
    padding: 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 10px;
    font-size: 12px;
  }

  .setting-row {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .setting-inline {
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
  }

  .setting-key {
    font-size: 11px;
    font-weight: 700;
    color: var(--text-muted);
    letter-spacing: 0.04em;
  }

  .setting-check {
    display: flex;
    align-items: center;
    gap: 6px;
    cursor: pointer;
    color: var(--text-secondary);
  }

  .fx-pills {
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 4px;
  }

  .fx-pill {
    padding: 4px 6px;
    border-radius: 5px;
    border: 1px solid var(--border-subtle);
    font-size: 11px;
    font-weight: 600;
    color: var(--text-secondary);
    background: var(--surface-tile);
  }

  .fx-pill.is-selected {
    border-color: var(--accent-cyan);
    background: var(--tint-cyan);
    color: var(--accent-cyan);
  }

  .rail-footer {
    padding: 8px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
</style>
