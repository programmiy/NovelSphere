<script lang="ts">
  import { onMount } from 'svelte';
  import { cyberDialog } from '../../lib/dialog';
  import { router } from '../../lib/router.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { translationsStore } from '../../stores/translations.svelte';
  import { theme } from '../../lib/fx/theme.svelte';
  import { cyberSound } from '../../lib/fx/sound';

  interface PaletteAction {
    id: string;
    group: string;
    label: string;
    hint?: string;
    icon: string;
    run: () => void;
  }

  let dialogEl: HTMLDialogElement | undefined = $state();
  let query = $state('');
  let activeIndex = $state(0);
  let inputEl: HTMLInputElement | undefined = $state();

  const actions = $derived.by<PaletteAction[]>(() => {
    const list: PaletteAction[] = [
      { id: 'nav-trans', group: '워크스페이스', label: '번역 데이터 브라우저 열기', icon: 'library_books', run: () => router.navigate('translations') },
      { id: 'nav-analytics', group: '워크스페이스', label: '통계 & 품질 심층 분석 열기', icon: 'insights', run: () => router.navigate('analytics') },
      { id: 'nav-unclassified', group: '워크스페이스', label: '미분류 소설 보관소 열기', icon: 'inventory_2', run: () => router.navigate('unclassified') },
      { id: 'nav-restore', group: '워크스페이스', label: '알림 · 휴지통 · 예외 복원 센터 열기', icon: 'notifications_active', run: () => router.navigate('restore') },
      { id: 'nav-highlights', group: '워크스페이스', label: '태블릿 수정 대기 마킹 열기', icon: 'edit_note', run: () => router.navigate('highlights') },
      { id: 'tool-fr', group: '도구', label: '전체 찾아 바꾸기 (정규식 일괄 치환)', icon: 'find_replace', run: () => appStore.openFindReplace(null) },
      { id: 'tool-apk', group: '도구', label: '안드로이드 앱 릴리즈 관리', icon: 'smartphone', run: () => (appStore.appReleaseOpen = true) },
      { id: 'tool-abnormal', group: '도구', label: '이상번역 탐지 모드 토글', icon: 'troubleshoot', run: () => { router.navigate('translations'); void translationsStore.setViewMode('abnormal'); } },
      { id: 'tool-cleanup', group: '도구', label: '원문 복제·변형 정리 대기열 열기', icon: 'cleaning_services', run: () => { router.navigate('translations'); void translationsStore.setViewMode('cleanup'); } },
      { id: 'sys-theme', group: '시스템', label: '다크 / 라이트 테마 전환', icon: 'dark_mode', run: () => theme.toggleScheme() },
      { id: 'sys-fx', group: '시스템', label: `FX 레벨 순환 (현재: ${theme.fxLevel})`, icon: 'auto_awesome', run: () => theme.cycleFxLevel() },
      { id: 'sys-cache', group: '시스템', label: '제목 캐시 초기화 실행', icon: 'bolt', run: () => void appStore.clearTitleCache() },
      { id: 'ext-dec', group: 'V1 연계 콘솔', label: 'Gemini Decisions 허브 (/decisions)', icon: 'balance', run: () => (window.location.href = '/decisions') },
      { id: 'ext-rpd', group: 'V1 연계 콘솔', label: 'RPD 일별 이력 (/rpd)', icon: 'bar_chart', run: () => (window.location.href = '/rpd') },
      { id: 'ext-db', group: 'V1 연계 콘솔', label: '인명·용어 교정기 (/db_editor)', icon: 'menu_book', run: () => (window.location.href = '/db_editor') },
      { id: 'ext-rev', group: 'V1 연계 콘솔', label: 'AI 번역 검수 (/ai_review)', icon: 'psychology', run: () => (window.location.href = '/ai_review') },
      { id: 'ext-lib', group: '이동', label: '서재 차분기관으로 귀환 (/)', icon: 'home', run: () => (window.location.href = '/') },
    ];

    for (const folder of translationsStore.folders.slice(0, 80)) {
      list.push({
        id: `book-${folder.name}`,
        group: folder.is_censored ? '검열 서재 소설' : '소설 바로가기',
        label: folder.name,
        hint: `${folder.chapter_count}화`,
        icon: folder.is_censored ? 'shield' : 'book',
        run: () => {
          router.navigate('translations');
          translationsStore.viewMode = 'all';
          translationsStore.showCensored = folder.is_censored;
          translationsStore.toggleFolderExpand(folder.name);
          const eps = translationsStore.treeFolders[folder.name];
          if (eps && eps.length > 0) {
            void translationsStore.selectEpisode(folder.name, eps[0].url);
          }
        },
      });
    }
    return list;
  });

  const filtered = $derived.by(() => {
    const q = query.trim().toLowerCase();
    if (!q) return actions.slice(0, 14);
    return actions.filter(
      (a) => a.label.toLowerCase().includes(q) || a.group.toLowerCase().includes(q)
    ).slice(0, 20);
  });

  $effect(() => {
    const el = dialogEl;
    if (!el) return;
    if (appStore.commandPaletteOpen && !el.open) {
      query = '';
      activeIndex = 0;
      el.showModal();
      queueMicrotask(() => inputEl?.focus());
    } else if (!appStore.commandPaletteOpen && el.open) {
      el.close();
    }
  });

  onMount(() => {
    const onGlobalKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        appStore.commandPaletteOpen = !appStore.commandPaletteOpen;
      }
    };
    window.addEventListener('keydown', onGlobalKey);
    return () => window.removeEventListener('keydown', onGlobalKey);
  });

  function execute(act: PaletteAction) {
    cyberSound.play('click');
    appStore.commandPaletteOpen = false;
    act.run();
  }

  function onInputKey(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      activeIndex = Math.min(Math.max(filtered.length - 1, 0), activeIndex + 1);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      activeIndex = Math.max(0, activeIndex - 1);
    } else if (e.key === 'Enter' && filtered[activeIndex]) {
      e.preventDefault();
      execute(filtered[activeIndex]);
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="cyber-dialog"
  closedby="any"
  aria-labelledby="cmd-palette-label"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      appStore.commandPaletteOpen = false;
    },
  }}
>
  <div class="cmd-wrap">
    <div class="cmd-search-bar">
      <span class="material-icons cmd-ic">terminal</span>
      <input
        bind:this={inputEl}
        type="search"
        class="cmd-input font-mono"
        placeholder="명령어, 워크스페이스 또는 소설 이름 검색..."
        bind:value={query}
        oninput={() => (activeIndex = 0)}
        onkeydown={onInputKey}
        aria-label="커맨드 팔레트 검색"
      />
      <button
        type="button"
        class="btn btn-xs btn-ghost"
        onclick={() => (appStore.commandPaletteOpen = false)}
      >
        ESC
      </button>
    </div>
    <h1 id="cmd-palette-label" class="sr-only">커맨드 팔레트</h1>

    <ul class="cmd-results" role="listbox">
      {#if filtered.length === 0}
        <li class="cmd-empty">일치하는 명령이나 소설이 없습니다.</li>
      {:else}
        {#each filtered as act, idx (act.id)}
          <li>
            <button
              type="button"
              class="cmd-row"
              class:is-selected={idx === activeIndex}
              onclick={() => execute(act)}
              onmouseenter={() => (activeIndex = idx)}
            >
              <span class="material-icons cmd-row-ic">{act.icon}</span>
              <span class="cmd-row-label">{act.label}</span>
              {#if act.hint}
                <span class="cyber-badge badge-cyan">{act.hint}</span>
              {/if}
              <span class="cmd-row-group font-hud">{act.group}</span>
            </button>
          </li>
        {/each}
      {/if}
    </ul>
  </div>
</dialog>

<style>
  .sr-only {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip: rect(0, 0, 0, 0);
  }

  .cmd-wrap {
    display: flex;
    flex-direction: column;
    max-height: 75dvh;
  }

  .cmd-search-bar {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 14px 16px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .cmd-ic {
    color: var(--accent-cyan);
    font-size: 20px;
  }

  .cmd-input {
    flex: 1;
    border: 0;
    background: transparent;
    font-size: 14px;
    outline: none;
    color: var(--text-primary);
  }

  .cmd-results {
    overflow-y: auto;
    padding: 8px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .cmd-row {
    width: 100%;
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 9px 12px;
    border-radius: var(--radius-sm);
    text-align: left;
    border: 1px solid transparent;
  }

  .cmd-row.is-selected {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
    color: var(--accent-cyan);
  }

  .cmd-row-ic {
    font-size: 18px;
    opacity: 0.85;
  }

  .cmd-row-label {
    flex: 1;
    font-size: 13.5px;
    font-weight: 600;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .cmd-row-group {
    font-size: 11px;
    color: var(--text-muted);
  }

  .cmd-empty {
    padding: 28px;
    text-align: center;
    color: var(--text-muted);
    font-size: 13px;
  }
</style>
