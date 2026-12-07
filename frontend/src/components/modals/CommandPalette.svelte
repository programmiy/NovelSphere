<script lang="ts">
  import { onMount } from 'svelte';
  import { apiGet, apiPost, type DictionaryLookupResponse } from '../../lib/api';
  import { cyberDialog } from '../../lib/dialog';
  import { router } from '../../lib/router.svelte';
  import { appStore } from '../../stores/app.svelte';
  import { translationsStore } from '../../stores/translations.svelte';
  import { toast } from '../../lib/toast.svelte';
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
  let dictLoading = $state(false);
  let dictResult = $state<DictionaryLookupResponse | null>(null);
  let dictSeq = 0;
  let dictTimer: ReturnType<typeof setTimeout> | null = null;

  const isDictMode = $derived(query.trim().startsWith('?'));
  const dictTerm = $derived(isDictMode ? query.trim().slice(1).trim() : '');

  $effect(() => {
    const active = appStore.commandPaletteOpen && isDictMode;
    const term = dictTerm;
    if (dictTimer) clearTimeout(dictTimer);
    if (!active || !term) {
      dictResult = null;
      dictLoading = false;
      return;
    }
    const seq = ++dictSeq;
    dictLoading = true;
    dictTimer = setTimeout(() => {
      void apiGet<DictionaryLookupResponse>(
        `/api/dictionary/lookup?keyword=${encodeURIComponent(term)}`
      )
        .then((res) => {
          if (seq === dictSeq) dictResult = res;
        })
        .catch(() => {
          if (seq === dictSeq) dictResult = null;
        })
        .finally(() => {
          if (seq === dictSeq) dictLoading = false;
        });
    }, 220);
  });

  const actions = $derived.by<PaletteAction[]>(() => {
    const list: PaletteAction[] = [
      { id: 'nav-trans', group: '워크스페이스', label: '번역 데이터 브라우저 열기', icon: 'library_books', run: () => router.navigate('translations') },
      { id: 'nav-analytics', group: '워크스페이스', label: '통계 & 품질 심층 분석 열기', icon: 'insights', run: () => router.navigate('analytics') },
      { id: 'nav-unclassified', group: '워크스페이스', label: '미분류 소설 보관소 열기', icon: 'inventory_2', run: () => router.navigate('unclassified') },
      { id: 'nav-restore', group: '워크스페이스', label: '알림 · 휴지통 · 예외 복원 센터 열기', icon: 'notifications_active', run: () => router.navigate('restore') },
      { id: 'nav-highlights', group: '워크스페이스', label: '태블릿 수정 대기 마킹 열기', icon: 'edit_note', run: () => router.navigate('highlights') },
      { id: 'nav-integrity', group: '워크스페이스', label: '무결성 레이더 · 개고·삭제 감시 열기', icon: 'radar', run: () => router.navigate('integrity') },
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

    const curFolder = translationsStore.selectedFolder;
    const curEp = translationsStore.currentEpisodeSummary;
    if (curFolder) {
      list.unshift({
        id: 'cur-settings',
        group: '현재 작품',
        label: `'${curFolder}' 통합 설정 열기 (구분선·워처·EPUB·삽화)`,
        icon: 'tune',
        run: () => appStore.openBookSettings(curFolder, 'separators'),
      });
    }
    if (curEp) {
      list.unshift({
        id: 'cur-handoff',
        group: '현재 회차',
        label: `모바일/태블릿 이어보기 Handoff (${curEp.title || curEp.url})`,
        icon: 'send_to_mobile',
        run: () => {
          void apiPost('/api/remote/handoff', {
            book_name: curFolder || translationsStore.currentEpisodeItems[0]?.folderName || '',
            chapter_url: curEp.url,
            chapter_title: curEp.title || curEp.url,
            pid: translationsStore.currentEpisodeItems[0]?.pid || 'p1',
            source: 'command_palette',
            open_on_pc: false,
          })
            .then(() => toast.show('모바일/태블릿 이어보기 좌표를 전송했습니다.', 'success'))
            .catch((err) => toast.show(`Handoff 실패: ${err instanceof Error ? err.message : String(err)}`, 'error'));
        },
      });
    }

    for (const folder of translationsStore.folders) {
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

  const filtered = $derived.by<PaletteAction[]>(() => {
    const raw = query.trim();
    const q = raw.toLowerCase();
    if (!q) return actions.slice(0, 14);

    if (q.startsWith('#')) {
      const pidTerm = q.slice(1).trim();
      return translationsStore.currentEpisodeItems
        .filter((it) => !pidTerm || (it.pid || '').toLowerCase().includes(pidTerm) || (it.translated || '').toLowerCase().includes(pidTerm))
        .slice(0, 20)
        .map((it) => ({
          id: `pid-${it.id}`,
          group: '현재 회차 단락 점프',
          label: `${it.pid}: ${(it.translated || it.original || '').slice(0, 56)}`,
          icon: 'my_location',
          run: () => {
            router.navigate('translations');
            translationsStore.pendingHighlightPid = it.pid;
          },
        }));
    }

    if (q.startsWith('> radar')) {
      const bookFilter = q.replace(/^>\s*radar\s*/, '').trim();
      if (!bookFilter) {
        return [
          {
            id: 'cmd-radar-all',
            group: '무결성 레이더',
            label: '전 서재 무결성 레이더 스캔 열기',
            icon: 'radar',
            run: () => router.navigate('integrity'),
          },
        ];
      }
      return translationsStore.folders
        .filter((f) => f.name.toLowerCase().includes(bookFilter))
        .slice(0, 20)
        .map((f) => ({
          id: `cmd-radar-${f.name}`,
          group: '무결성 레이더 (작품 필터)',
          label: f.name,
          hint: `${f.chapter_count}화`,
          icon: 'radar',
          run: () => {
            appStore.integrityInitialFolder = f.name;
            router.navigate('integrity');
          },
        }));
    }

    if (q.startsWith('> epub') || q.startsWith('> sep')) {
      const isEpub = q.startsWith('> epub');
      const bookFilter = q.replace(/^>\s*(epub|sep)\s*/, '').trim();
      return translationsStore.folders
        .filter((f) => !bookFilter || f.name.toLowerCase().includes(bookFilter))
        .slice(0, 24)
        .map((f) => ({
          id: `cmd-${isEpub ? 'epub' : 'sep'}-${f.name}`,
          group: isEpub ? 'EPUB 3.0 내보내기' : '구분선 설정 열기',
          label: f.name,
          hint: `${f.chapter_count}화`,
          icon: isEpub ? 'menu_book' : 'content_cut',
          run: () => appStore.openBookSettings(f.name, isEpub ? 'epub' : 'separators'),
        }));
    }

    if (q.startsWith('?')) {
      return (dictResult?.examples || []).slice(0, 10).map((ex) => ({
        id: `dict-ex-${ex.id}`,
        group: `코퍼스 용례 (${ex.folderName || '소설'})`,
        label: ex.translated || ex.original,
        hint: ex.pid || '',
        icon: 'translate',
        run: () => {
          void navigator.clipboard.writeText(ex.translated || '');
          toast.show('코퍼스 용례 번역을 클립보드에 복사했습니다.', 'success');
        },
      }));
    }

    return actions
      .filter((a) => a.label.toLowerCase().includes(q) || a.group.toLowerCase().includes(q))
      .slice(0, 40);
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
        placeholder="검색어 · #p12 단락점프 · ? 용어조회 · > epub / > sep..."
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

    {#if isDictMode}
      <div class="dict-bar">
        {#if !dictTerm}
          <span class="font-mono dict-muted">? 뒤에 일본어/한국어 단어를 입력하면 No-AI 코퍼스 빈도와 사전 링크를 즉시 조회합니다.</span>
        {:else if dictLoading}
          <span class="font-mono dict-muted">코퍼스 &amp; 사전 조회 중...</span>
        {:else if dictResult}
          <div class="dict-summary font-mono">
            <span><strong>"{dictResult.keyword}"</strong> · {dictResult.total_occurrences.toLocaleString()}회 ({dictResult.novel_count}작품)</span>
            <span class="cyber-badge badge-purple">{dictResult.frequency_level}</span>
          </div>
          {#if dictResult.candidate_terms.length > 0}
            <div class="dict-terms">
              {#each dictResult.candidate_terms.slice(0, 6) as term}
                <button
                  type="button"
                  class="btn btn-xs btn-cyber"
                  onclick={() => {
                    void navigator.clipboard.writeText(term);
                    toast.show(`후보 역어 '${term}' 복사됨`, 'success');
                  }}
                >
                  {term}
                </button>
              {/each}
            </div>
          {/if}
          <div class="dict-links">
            {#if dictResult.dictionary_links.naver}
              <a href={dictResult.dictionary_links.naver} target="_blank" rel="noopener noreferrer" class="btn btn-xs">네이버 ↗</a>
            {/if}
            {#if dictResult.dictionary_links.weblio}
              <a href={dictResult.dictionary_links.weblio} target="_blank" rel="noopener noreferrer" class="btn btn-xs">Weblio ↗</a>
            {/if}
            {#if dictResult.dictionary_links.jisho}
              <a href={dictResult.dictionary_links.jisho} target="_blank" rel="noopener noreferrer" class="btn btn-xs">Jisho ↗</a>
            {/if}
            {#if dictResult.dictionary_links.goo}
              <a href={dictResult.dictionary_links.goo} target="_blank" rel="noopener noreferrer" class="btn btn-xs">goo ↗</a>
            {/if}
          </div>
        {/if}
      </div>
    {/if}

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

  .dict-bar {
    padding: 10px 14px;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-tile);
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .dict-muted {
    font-size: 12px;
    color: var(--text-muted);
  }

  .dict-summary {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 12.5px;
  }

  .dict-terms,
  .dict-links {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .cmd-empty {
    padding: 28px;
    text-align: center;
    color: var(--text-muted);
    font-size: 13px;
  }
</style>
