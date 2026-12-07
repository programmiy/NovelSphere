<script lang="ts">
  import {
    apiDelete,
    apiGet,
    apiPost,
    apiPut,
    type IllustrationItem,
    type SeparatorSaveResponse,
    type SeparatorSettingResponse,
  } from '../../lib/api';
  import { cyberDialog } from '../../lib/dialog';
  import { confirmStore } from '../../lib/confirm.svelte';
  import { toast } from '../../lib/toast.svelte';
  import { cyberSound } from '../../lib/fx/sound';
  import { appStore } from '../../stores/app.svelte';
  import { translationsStore } from '../../stores/translations.svelte';
  import { router } from '../../lib/router.svelte';

  type DrawerTab = 'separators' | 'watcher' | 'epub' | 'illustrations';

  let dialogEl: HTMLDialogElement | undefined = $state();
  let activeTab = $state<DrawerTab>('separators');

  // Separators state
  let sepLoading = $state(false);
  let sepSaving = $state(false);
  let useDefaults = $state(true);
  let customSeparators = $state<string[]>([]);
  let presets = $state<string[]>([]);
  let globalDefaults = $state<string[]>([]);
  let newSepInput = $state('');
  let applyRetroactively = $state(true);
  let lastRetroResult = $state<{
    excluded: number;
    episodes: number;
    batchId: string;
  } | null>(null);

  // Watcher & meta state
  let watchUpdates = $state(false);
  let autoEnqueue = $state(false);
  let overviewUrl = $state('');
  let isCensored = $state(false);
  let isReviewed = $state(false);
  let isVisible = $state(true);
  let metaBusy = $state(false);
  let watcherChecking = $state(false);
  let watcherCheckNote = $state('');
  let evacuating = $state(false);

  // EPUB 3.0 export state
  let startEp = $state('');
  let endEp = $state('');
  let includeIllustrations = $state(true);
  let includeOriginal = $state(false);
  let formatStatusHud = $state(true);

  // Illustrations state
  let illustrations = $state<IllustrationItem[]>([]);
  let illLoading = $state(false);

  const folder = $derived(appStore.bookSettingsFolder);
  const folderMeta = $derived(
    folder ? (translationsStore.folders.find((f) => f.name === folder) ?? null) : null
  );

  const epubDownloadUrl = $derived.by(() => {
    if (!folder) return '#';
    const params = new URLSearchParams();
    const s = startEp.trim();
    const e = endEp.trim();
    if (s && /^\d+$/.test(s)) params.set('start_ep', s);
    if (e && /^\d+$/.test(e)) params.set('end_ep', e);
    params.set('include_illustrations', String(includeIllustrations));
    params.set('include_original', String(includeOriginal));
    params.set('format_status_hud', String(formatStatusHud));
    return `/api/books/${encodeURIComponent(folder)}/export/epub?${params.toString()}`;
  });

  function closeDrawer() {
    appStore.bookSettingsFolder = null;
  }

  function openIntegrityRevisions() {
    if (!folder) return;
    cyberSound.play('click');
    appStore.integrityInitialTab = 'revisions';
    appStore.integrityInitialFolder = folder;
    closeDrawer();
    router.navigate('integrity');
  }

  async function evacuateBook() {
    if (!folder) return;
    const ok = await confirmStore.ask({
      title: '긴급 0-RPD 원문 피난 수집',
      message: `'${folder}'의 미수집 원문 회차를 0-RPD 원문 수집기로 즉시 피난 백업하시겠습니까? (기본: 검열 서재 자동 등록 비활성화)`,
      confirmText: '원문 피난 시작',
      danger: false,
    });
    if (!ok) return;
    evacuating = true;
    try {
      const res = await apiPost<{ message?: string }>('/api/revisions/evacuate', {
        folder_name: folder,
        overview_url: (folderMeta?.activity?.overview_url as string | undefined) || undefined,
        register_manual: false,
      });
      watcherCheckNote = res.message || '긴급 0-RPD 원문 피난 수집이 시작되었습니다.';
      toast.show(watcherCheckNote, 'success');
    } catch (err) {
      toast.show(`원문 피난 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      evacuating = false;
    }
  }

  $effect(() => {
    const el = dialogEl;
    const currentFolder = folder;
    if (!el) return;
    if (currentFolder && !el.open) {
      activeTab = appStore.bookSettingsInitialTab || 'separators';
      lastRetroResult = null;
      watcherCheckNote = '';
      syncBookMeta();
      el.showModal();
      void loadSeparators(currentFolder);
      void loadIllustrations(currentFolder);
    } else if (!currentFolder && el.open) {
      el.close();
    }
  });

  $effect(() => {
    if (folder && folderMeta) {
      syncBookMeta();
    }
  });

  function syncBookMeta() {
    const meta = folderMeta;
    const act = meta?.activity;
    isCensored = Boolean(meta?.is_censored);
    isReviewed = Boolean(meta?.is_reviewed);
    isVisible = meta ? meta.is_visible !== 0 : true;
    watchUpdates = Boolean(act?.watch_updates);
    autoEnqueue = Boolean(act?.auto_enqueue);
    overviewUrl = typeof act?.overview_url === 'string' ? act.overview_url : '';
  }

  async function loadSeparators(bookName: string) {
    sepLoading = true;
    try {
      const res = await apiGet<SeparatorSettingResponse>(
        `/api/separators?novel_title=${encodeURIComponent(bookName)}&t=${Date.now()}`
      );
      useDefaults = res.use_defaults;
      customSeparators = [...(res.custom_separators || [])];
      presets = [...(res.presets || [])];
      globalDefaults = [...(res.global_defaults || [])];
    } catch (err) {
      toast.show(`구분자 로드 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      sepLoading = false;
    }
  }

  async function loadIllustrations(bookName: string) {
    illLoading = true;
    try {
      illustrations = await apiGet<IllustrationItem[]>(
        `/api/illustrations?book_name=${encodeURIComponent(bookName)}&t=${Date.now()}`
      );
    } catch (err) {
      toast.show(`삽화 목록 로드 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      illLoading = false;
    }
  }

  function toggleSepItem(token: string) {
    if (customSeparators.includes(token)) {
      customSeparators = customSeparators.filter((x) => x !== token);
    } else {
      customSeparators = [...customSeparators, token];
    }
  }

  function addCustomSep(e: SubmitEvent) {
    e.preventDefault();
    const tok = newSepInput.trim();
    if (!tok) return;
    if (!customSeparators.includes(tok)) {
      customSeparators = [...customSeparators, tok];
    }
    newSepInput = '';
  }

  async function saveSeparators() {
    if (!folder || sepSaving) return;
    sepSaving = true;
    lastRetroResult = null;
    try {
      const res = await apiPost<SeparatorSaveResponse>('/api/separators', {
        novel_title: folder,
        separators: customSeparators,
        use_defaults: useDefaults,
        apply_retroactively: applyRetroactively,
      });
      toast.show(res.message || '구분선 설정이 저장되었습니다.', 'success');
      if (res.retro_batch_id && res.retro_excluded_count > 0) {
        lastRetroResult = {
          excluded: res.retro_excluded_count,
          episodes: res.retro_episodes_affected,
          batchId: res.retro_batch_id,
        };
        void translationsStore.loadTreeSummary();
        void appStore.refreshTelemetry();
      }
    } catch (err) {
      toast.show(`구분선 저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      sepSaving = false;
    }
  }

  async function undoLastRetro() {
    if (!lastRetroResult) return;
    sepSaving = true;
    try {
      const res = await apiPost<{ restored_count?: number; message?: string }>(
        '/api/separators/retro_undo',
        { batch_id: lastRetroResult.batchId }
      );
      toast.show(res.message || `${res.restored_count ?? 0}개 단락을 즉시 복원했습니다.`, 'success');
      lastRetroResult = null;
      await translationsStore.loadTreeSummary();
      void appStore.refreshTelemetry();
    } catch (err) {
      toast.show(`소급 되돌리기 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      sepSaving = false;
    }
  }

  async function resetSeparatorsToDefault() {
    if (!folder) return;
    const ok = await confirmStore.ask({
      title: '구분선 기본값 초기화',
      message: `'${folder}'의 커스텀 구분선을 삭제하고 전역 기본값으로 되돌리시겠습니까?`,
      confirmText: '초기화',
      danger: true,
    });
    if (!ok) return;
    sepSaving = true;
    try {
      await apiDelete(`/api/separators?novel_title=${encodeURIComponent(folder)}`);
      await loadSeparators(folder);
      toast.show('구분선 설정이 기본값으로 초기화되었습니다.', 'success');
    } catch (err) {
      toast.show(`초기화 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      sepSaving = false;
    }
  }

  async function saveWatcherSettings(e: SubmitEvent) {
    e.preventDefault();
    if (!folder || metaBusy) return;
    metaBusy = true;
    try {
      await apiPut(`/api/books/${encodeURIComponent(folder)}/watch`, {
        watch_updates: watchUpdates,
        auto_enqueue: autoEnqueue,
        overview_url: overviewUrl.trim() || null,
      });
      toast.show('연재 업데이트 워처 설정이 저장되었습니다.', 'success');
      void translationsStore.loadTreeSummary();
    } catch (err) {
      toast.show(`워처 설정 저장 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      metaBusy = false;
    }
  }

  async function checkUpdatesNow() {
    if (!folder || watcherChecking) return;
    watcherChecking = true;
    watcherCheckNote = '';
    try {
      const res = await apiPost<{
        checked?: boolean;
        reason?: string;
        remote_episode_count?: number;
        new_episodes_count?: number;
        auto_enqueued?: number;
      }>('/api/watcher/check', { folder_name: folder });
      if (res.checked) {
        watcherCheckNote = `원격 ${res.remote_episode_count ?? 0}화 · 신규 ${res.new_episodes_count ?? 0}화 감지 (자동 대기열 ${res.auto_enqueued ?? 0}건)`;
        toast.show(watcherCheckNote, 'success');
      } else {
        watcherCheckNote = res.reason || '연재처 개요 URL이 없어 확인하지 못했습니다.';
        toast.show(watcherCheckNote, 'warning');
      }
      void translationsStore.loadTreeSummary();
    } catch (err) {
      toast.show(`신규 회차 확인 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      watcherChecking = false;
    }
  }

  async function toggleCensored() {
    if (!folder || metaBusy) return;
    metaBusy = true;
    const next = !isCensored;
    try {
      await apiPut(`/api/books/${encodeURIComponent(folder)}/censored`, { is_censored: next });
      isCensored = next;
      toast.show(next ? '검열 서재로 이동했습니다.' : '일반 서재로 복원했습니다.', 'success');
      await translationsStore.loadTreeSummary();
    } catch (err) {
      toast.show(`검열 상태 변경 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      metaBusy = false;
    }
  }

  async function toggleReviewed() {
    if (!folder || metaBusy) return;
    metaBusy = true;
    const next = !isReviewed;
    try {
      await apiPut(`/api/books/${encodeURIComponent(folder)}/review`, { is_reviewed: next });
      isReviewed = next;
      toast.show(next ? '검수 완료로 표시했습니다.' : '미검수 상태로 변경했습니다.', 'info');
      await translationsStore.loadTreeSummary();
    } catch (err) {
      toast.show(`검수 상태 변경 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      metaBusy = false;
    }
  }

  async function toggleVisibility() {
    if (!folder || metaBusy) return;
    metaBusy = true;
    const next = !isVisible;
    try {
      await apiPut(`/api/books/${encodeURIComponent(folder)}/visibility`, { is_visible: next });
      isVisible = next;
      toast.show(next ? '서재에 공개 표시됩니다.' : '서재에서 숨김 처리했습니다.', 'info');
      await translationsStore.loadTreeSummary();
    } catch (err) {
      toast.show(`공개 상태 변경 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      metaBusy = false;
    }
  }

  async function deleteIll(ill: IllustrationItem) {
    if (!folder) return;
    const ok = await confirmStore.ask({
      title: '삽화 삭제',
      message: `선택한 삽화(${ill.chapter_title || ill.after_pid})를 영구 삭제하시겠습니까?`,
      confirmText: '삭제',
      danger: true,
    });
    if (!ok) return;
    try {
      await apiDelete(`/api/illustrations/${ill.id}`);
      toast.show('삽화가 삭제되었습니다.', 'success');
      translationsStore.invalidateBookIllustrations(folder);
      await loadIllustrations(folder);
    } catch (err) {
      toast.show(`삽화 삭제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }
</script>

<dialog
  bind:this={dialogEl}
  class="cyber-dialog cyber-drawer book-drawer"
  closedby="any"
  aria-labelledby="book-drawer-title"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: closeDrawer,
  }}
>
  <header class="drawer-head">
    <div class="drawer-title-wrap">
      <span class="cyber-badge badge-cyan font-hud">작품 통합 설정</span>
      <h1 id="book-drawer-title" title={folder || ''}>{folder || '-'}</h1>
    </div>
    <!-- svelte-ignore a11y_autofocus -->
    <button type="button" class="btn btn-xs btn-ghost" autofocus onclick={closeDrawer} aria-label="설정 서랍 닫기">
      ✕ 닫기
    </button>
  </header>

  <nav class="drawer-tabs" aria-label="작품 설정 섹션">
    <button
      type="button"
      class="d-tab"
      class:is-active={activeTab === 'separators'}
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'separators';
      }}
    >
      ✂️ 구분선
    </button>
    <button
      type="button"
      class="d-tab"
      class:is-active={activeTab === 'watcher'}
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'watcher';
      }}
    >
      🔔 워처·상태
    </button>
    <button
      type="button"
      class="d-tab"
      class:is-active={activeTab === 'epub'}
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'epub';
      }}
    >
      📚 EPUB 3.0
    </button>
    <button
      type="button"
      class="d-tab"
      class:is-active={activeTab === 'illustrations'}
      onclick={() => {
        cyberSound.play('click');
        activeTab = 'illustrations';
      }}
    >
      🖼️ 삽화 ({illustrations.length})
    </button>
  </nav>

  <div class="drawer-body">
    {#if activeTab === 'separators'}
      <section class="drawer-sec">
        <p class="sec-desc">
          번역 중단 및 원문 자동 제외에 사용할 작가의 말/경계 구분선을 작품별로 커스터마이징합니다.
        </p>

        {#if sepLoading}
          <div class="drawer-empty font-mono">구분선 설정 로드 중...</div>
        {:else}
          <label class="check-line">
            <input type="checkbox" bind:checked={useDefaults} />
            <span>전역 기본 구분선 ({globalDefaults.length}개) 함께 사용</span>
          </label>

          {#if presets.length > 0}
            <div class="sub-block">
              <div class="sub-lbl font-hud">프리셋 빠른 토글</div>
              <div class="chip-grid">
                {#each presets as preset}
                  <button
                    type="button"
                    class="btn btn-xs font-mono"
                    class:btn-cyber={customSeparators.includes(preset)}
                    onclick={() => toggleSepItem(preset)}
                  >
                    {customSeparators.includes(preset) ? '✓ ' : '+ '}{preset}
                  </button>
                {/each}
              </div>
            </div>
          {/if}

          <div class="sub-block">
            <div class="sub-lbl font-hud">커스텀 구분선 ({customSeparators.length}개)</div>
            <form class="add-row" onsubmit={addCustomSep}>
              <input
                type="text"
                class="cyber-input font-mono"
                bind:value={newSepInput}
                placeholder="예: ◇◇◇ 또는 ★☆★"
              />
              <button type="submit" class="btn btn-sm btn-cyber">+ 추가</button>
            </form>
            <div class="chip-grid">
              {#each customSeparators as tok}
                <span class="sep-tag font-mono">
                  <span>{tok}</span>
                  <button type="button" onclick={() => toggleSepItem(tok)} aria-label={`${tok} 제거`}>✕</button>
                </span>
              {/each}
              {#if customSeparators.length === 0}
                <span class="muted-note">등록된 커스텀 구분선이 없습니다.</span>
              {/if}
            </div>
          </div>

          <label class="check-line">
            <input type="checkbox" bind:checked={applyRetroactively} />
            <span>저장 시 기존 DB 번역 단락에 소급 적용 (일괄 제외)</span>
          </label>

          {#if lastRetroResult}
            <div class="retro-banner">
              <div class="font-mono">
                소급 제외 완료: <strong>{lastRetroResult.excluded}</strong>단락 ({lastRetroResult.episodes}화)
              </div>
              <button type="button" class="btn btn-xs btn-amber" disabled={sepSaving} onclick={() => void undoLastRetro()}>
                ↩ 방금 소급 배치 되돌리기
              </button>
            </div>
          {/if}

          <div class="sec-actions">
            <button type="button" class="btn btn-sm btn-primary" disabled={sepSaving} onclick={() => void saveSeparators()}>
              {sepSaving ? '저장 중...' : '💾 구분선 저장 및 적용'}
            </button>
            <button type="button" class="btn btn-sm btn-danger" disabled={sepSaving} onclick={() => void resetSeparatorsToDefault()}>
              기본값 초기화
            </button>
          </div>
        {/if}
      </section>
    {:else if activeTab === 'watcher'}
      <section class="drawer-sec">
        <form class="watch-form" onsubmit={saveWatcherSettings}>
          <label class="check-line">
            <input type="checkbox" bind:checked={watchUpdates} />
            <span>연재 업데이트 감시(Watcher) 활성화</span>
          </label>
          <label class="check-line">
            <input type="checkbox" bind:checked={autoEnqueue} />
            <span>신규 회차 감지 시 번역 대기열 자동 등록</span>
          </label>
          <label class="field-lbl">
            <span>작품 개요 URL (소설가 되자 / 카쿠요무 등)</span>
            <input
              type="url"
              class="cyber-input font-mono"
              bind:value={overviewUrl}
              placeholder="https://ncode.syosetu.com/n..."
            />
          </label>
          <div class="sec-actions">
            <button type="submit" class="btn btn-sm btn-primary" disabled={metaBusy}>워처 설정 저장</button>
            <button type="button" class="btn btn-sm btn-cyber" disabled={watcherChecking} onclick={() => void checkUpdatesNow()}>
              {watcherChecking ? '확인 중...' : '🔍 지금 신규 회차 확인'}
            </button>
            <button type="button" class="btn btn-sm btn-danger" disabled={evacuating} onclick={() => void evacuateBook()}>
              {evacuating ? '피난 요청 중...' : '🛡️ 긴급 0-RPD 원문 피난'}
            </button>
            <button type="button" class="btn btn-sm btn-amber" onclick={openIntegrityRevisions}>
              차분 재번역·상세 열기
            </button>
          </div>
        </form>

        {#if watcherCheckNote || folderMeta?.activity}
          <div class="meta-card font-mono">
            {#if watcherCheckNote}
              <div class="check-highlight">{watcherCheckNote}</div>
            {/if}
            {#if folderMeta?.activity}
              <div>
                원격 회차 수: {folderMeta.activity.remote_episode_count ?? '-'}화 · 미번역 신규: {folderMeta.activity.new_episodes_count ?? 0}화
                · 삭제 의심: {folderMeta.activity.missing_episodes_count ?? 0}화 · 개고 감지: {folderMeta.activity.revised_episodes_count ?? 0}화
              </div>
              {#if Number(folderMeta.activity.takedown_alert || 0) === 1}
                <div style="color: var(--accent-ruby); font-weight: 700; margin-top: 4px;">
                  ⚠️ 원작 404/410 또는 대량 비공개 경보 감지됨 — 즉시 0-RPD 원문 피난을 권장합니다.
                </div>
              {/if}
            {/if}
          </div>
        {/if}

        <div class="sub-block">
          <div class="sub-lbl font-hud">작품 서재 상태 제어</div>
          <div class="toggle-grid">
            <button
              type="button"
              class="btn btn-sm"
              class:btn-purple={isCensored}
              disabled={metaBusy}
              onclick={() => void toggleCensored()}
            >
              {isCensored ? '🛡️ 검열 서재 지정됨' : '일반 서재 (검열 해지)'}
            </button>
            <button
              type="button"
              class="btn btn-sm"
              class:btn-emerald={isReviewed}
              disabled={metaBusy}
              onclick={() => void toggleReviewed()}
            >
              {isReviewed ? '✅ 검수 완료됨' : '⬜ 미검수 상태'}
            </button>
            <button
              type="button"
              class="btn btn-sm"
              class:btn-amber={!isVisible}
              disabled={metaBusy}
              onclick={() => void toggleVisibility()}
            >
              {isVisible ? '👁️ 서재 공개 중' : '🙈 서재 숨김 중'}
            </button>
          </div>
        </div>
      </section>
    {:else if activeTab === 'epub'}
      <section class="drawer-sec">
        <p class="sec-desc">
          루비/방점·인라인 삽화·표지를 포함한 표준 EPUB 3.0 전자책 파일을 생성해 다운로드합니다.
          (전체 회차: {folderMeta?.chapter_count ?? 0}화)
        </p>

        <div class="epub-range-grid">
          <label class="field-lbl">
            <span>시작 회차 번호 (선택)</span>
            <input type="number" min="1" class="cyber-input font-mono" bind:value={startEp} placeholder="1" />
          </label>
          <label class="field-lbl">
            <span>끝 회차 번호 (선택)</span>
            <input type="number" min="1" class="cyber-input font-mono" bind:value={endEp} placeholder="끝까지" />
          </label>
        </div>

        <label class="check-line">
          <input type="checkbox" bind:checked={includeIllustrations} />
          <span>본문 인라인 삽화 포함</span>
        </label>
        <label class="check-line">
          <input type="checkbox" bind:checked={includeOriginal} />
          <span>일본어 원문 병기</span>
        </label>
        <label class="check-line">
          <input type="checkbox" bind:checked={formatStatusHud} />
          <span>상태창·감정 HUD 카드 서식 적용</span>
        </label>

        <div class="sec-actions">
          <a href={epubDownloadUrl} target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-primary">
            📚 EPUB 3.0 생성 및 다운로드 ↗
          </a>
        </div>
      </section>
    {:else if activeTab === 'illustrations'}
      <section class="drawer-sec">
        {#if illLoading}
          <div class="drawer-empty font-mono">삽화 갤러리 로드 중...</div>
        {:else if illustrations.length === 0}
          <div class="drawer-empty">이 작품에 등록된 인라인 삽화가 없습니다.</div>
        {:else}
          <div class="ill-gallery">
            {#each illustrations as ill (ill.id)}
              <div class="ill-card">
                <img src={ill.image_url} alt={ill.caption || '작품 삽화'} loading="lazy" />
                <div class="ill-meta">
                  <strong class="ill-ep">{ill.chapter_title || ill.chapter_url}</strong>
                  <span class="font-mono ill-pid">after:{ill.after_pid || 'top'}</span>
                  {#if ill.caption}
                    <span class="ill-caption">{ill.caption}</span>
                  {/if}
                </div>
                <button type="button" class="btn btn-xs btn-danger" onclick={() => void deleteIll(ill)}>
                  🗑️ 삭제
                </button>
              </div>
            {/each}
          </div>
        {/if}
      </section>
    {/if}
  </div>
</dialog>

<style>
  .book-drawer {
    padding: 0;
    color: var(--text-primary);
  }

  .drawer-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    padding: 14px 16px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .drawer-title-wrap {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .drawer-title-wrap h1 {
    font-size: 15px;
    font-weight: 700;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .drawer-tabs {
    display: flex;
    border-bottom: 1px solid var(--border-subtle);
    background: var(--surface-tile);
  }

  .d-tab {
    flex: 1;
    padding: 10px 8px;
    font-size: 12px;
    font-weight: 600;
    color: var(--text-secondary);
    border-bottom: 2px solid transparent;
    cursor: pointer;
  }

  .d-tab.is-active {
    color: var(--accent-cyan);
    border-bottom-color: var(--accent-cyan);
    background: var(--tint-cyan);
  }

  .drawer-body {
    flex: 1;
    overflow-y: auto;
    padding: 16px;
  }

  .drawer-sec {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .sec-desc {
    font-size: 12.5px;
    line-height: 1.55;
    color: var(--text-secondary);
  }

  .check-line {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 13px;
    cursor: pointer;
  }

  .sub-block {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
  }

  .sub-lbl {
    font-size: 11px;
    letter-spacing: 0.05em;
    color: var(--text-muted);
  }

  .chip-grid {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .add-row {
    display: flex;
    gap: 6px;
  }

  .sep-tag {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 8px;
    border-radius: var(--radius-sm);
    background: var(--tint-cyan);
    border: 1px solid var(--border-cyber);
    font-size: 12px;
  }

  .sep-tag button {
    font-size: 11px;
    color: var(--text-muted);
    cursor: pointer;
  }

  .muted-note,
  .drawer-empty {
    font-size: 12.5px;
    color: var(--text-muted);
    padding: 12px 0;
    text-align: center;
  }

  .retro-banner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    background: var(--tint-amber);
    border: 1px solid var(--border-amber);
    font-size: 12px;
  }

  .sec-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .watch-form {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .field-lbl {
    display: flex;
    flex-direction: column;
    gap: 5px;
    font-size: 12px;
    color: var(--text-secondary);
  }

  .meta-card {
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    font-size: 11.5px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .check-highlight {
    color: var(--accent-cyan);
    font-weight: 600;
  }

  .toggle-grid {
    display: flex;
    flex-direction: column;
    gap: 6px;
  }

  .epub-range-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 10px;
  }

  .ill-gallery {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .ill-card {
    display: grid;
    grid-template-columns: 64px 1fr auto;
    align-items: center;
    gap: 10px;
    padding: 8px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
  }

  .ill-card img {
    width: 64px;
    height: 64px;
    object-fit: cover;
    border-radius: 4px;
  }

  .ill-meta {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
  }

  .ill-ep,
  .ill-caption {
    font-size: 12px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ill-pid {
    font-size: 11px;
    color: var(--accent-cyan);
  }
</style>
