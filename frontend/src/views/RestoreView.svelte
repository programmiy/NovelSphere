<script lang="ts">
  import { onMount } from 'svelte';
  import {
    apiGet,
    apiPost,
    type CleanupNotificationItem,
    type ExcludedListItem,
    type ExcludedListResponse,
    type SeparatorRetroBatch,
    type TrashItem,
    type WhitelistItem,
  } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { toast } from '../lib/toast.svelte';
  import { confirmStore } from '../lib/confirm.svelte';
  import { cyberSound } from '../lib/fx/sound';

  type RestoreTab = 'notifications' | 'trash' | 'whitelist' | 'excluded';

  let activeTab = $state<RestoreTab>('notifications');
  let loading = $state(false);
  let showDismissed = $state(false);

  let activeNotifications = $state<CleanupNotificationItem[]>([]);
  let recentDismissed = $state<CleanupNotificationItem[]>([]);
  let trashItems = $state<TrashItem[]>([]);
  let whitelistItems = $state<WhitelistItem[]>([]);

  // Trash batch selection
  let selectedTrashIds = $state<Set<number>>(new Set());

  // Excluded sentences & separator retro batches
  let excludedItems = $state<ExcludedListItem[]>([]);
  let excludedTotal = $state(0);
  let excludedSearch = $state('');
  let excludedFolder = $state('');
  let excludedOffset = $state(0);
  const EXCLUDED_LIMIT = 80;
  let selectedExcludedIds = $state<Set<number>>(new Set());
  let retroBatches = $state<SeparatorRetroBatch[]>([]);

  const allTrashSelected = $derived(
    trashItems.length > 0 && trashItems.every((it) => selectedTrashIds.has(it.id))
  );
  const allExcludedSelected = $derived(
    excludedItems.length > 0 && excludedItems.every((it) => selectedExcludedIds.has(it.id))
  );

  function reasonLabel(code: string | null | undefined): string {
    const map: Record<string, string> = {
      manual_delete: '수동 삭제',
      cleanup_verbatim: '원문 그대로 정리',
      cleanup_paraphrased: '원문 변형 정리',
      cleanup_moved: '원문 정리 대기열 이동',
      separator_auto: '구분선 소급 제외',
      excluded_sentence: '영구 제외 문장',
      user_exclude: '사용자 영구 제외',
      batch_cleanup: '일괄 정리 삭제',
    };
    return (code && map[code]) || code || '기타 삭제';
  }

  async function loadNotifications() {
    loading = true;
    try {
      const res = await apiGet<{
        active_notifications?: CleanupNotificationItem[];
        recent_dismissed?: CleanupNotificationItem[];
      }>(`/cleanup/notifications?t=${Date.now()}`);
      activeNotifications = res.active_notifications || [];
      recentDismissed = res.recent_dismissed || [];
      appStore.restoreNotifCount = activeNotifications.length;
    } catch (err) {
      toast.show(`알림 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function loadTrash() {
    loading = true;
    try {
      const res = await apiGet<{ trash?: TrashItem[] }>(`/translations/trash?t=${Date.now()}`);
      trashItems = res.trash || [];
      appStore.trashCount = trashItems.length;
      const validIds = new Set(trashItems.map((t) => t.id));
      selectedTrashIds = new Set(Array.from(selectedTrashIds).filter((id) => validIds.has(id)));
    } catch (err) {
      toast.show(`휴지통 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function loadWhitelist() {
    loading = true;
    try {
      const res = await apiGet<{ whitelist?: WhitelistItem[] }>(`/translations/abnormal_whitelist?t=${Date.now()}`);
      whitelistItems = res.whitelist || [];
      appStore.whitelistCount = whitelistItems.length;
    } catch (err) {
      toast.show(`예외 목록 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function loadExcluded(resetOffset = false) {
    if (resetOffset) excludedOffset = 0;
    loading = true;
    try {
      const params = new URLSearchParams({
        limit: String(EXCLUDED_LIMIT),
        offset: String(excludedOffset),
        t: String(Date.now()),
      });
      if (excludedSearch.trim()) params.set('search', excludedSearch.trim());
      if (excludedFolder.trim()) params.set('folder', excludedFolder.trim());

      const [excRes, batchRes] = await Promise.all([
        apiGet<ExcludedListResponse>(`/translations/excluded_list?${params.toString()}`),
        apiGet<{ batches?: SeparatorRetroBatch[] }>(`/api/separators/retro_batches?t=${Date.now()}`),
      ]);
      excludedItems = excRes.items || [];
      excludedTotal = Number(excRes.total || 0);
      retroBatches = batchRes.batches || [];
      appStore.excludedCount = excludedTotal;
      appStore.retroBatchCount = retroBatches.length;

      const validIds = new Set(excludedItems.map((it) => it.id));
      selectedExcludedIds = new Set(Array.from(selectedExcludedIds).filter((id) => validIds.has(id)));
    } catch (err) {
      toast.show(`제외 문장 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function refreshCurrent() {
    if (activeTab === 'notifications') await loadNotifications();
    else if (activeTab === 'trash') await loadTrash();
    else if (activeTab === 'whitelist') await loadWhitelist();
    else await loadExcluded();
  }

  onMount(() => {
    if (appStore.restoreInitialTab) {
      activeTab = appStore.restoreInitialTab;
      appStore.restoreInitialTab = null;
    }
    void Promise.all([loadNotifications(), loadTrash(), loadWhitelist(), loadExcluded()]);

    const onFocus = () => void refreshCurrent();
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  });

  let prevSseSeq = 0;
  $effect(() => {
    const seq = appStore.sseEventSeq;
    if (seq > 0 && seq !== prevSseSeq) {
      prevSseSeq = seq;
      void refreshCurrent();
    }
  });

  async function syncBrowserAfterRestore() {
    translationsStore.episodeCache = new Map();
    await Promise.allSettled([translationsStore.loadTreeSummary(), appStore.refreshTelemetry()]);
  }

  async function dismissOne(id: number) {
    try {
      await apiPost(`/cleanup/notifications/${id}/dismiss`);
      toast.show('삭제 알림이 해제되었습니다. (7일 보관 이력에 유지)', 'info');
      await loadNotifications();
    } catch (err) {
      toast.show(`해제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  async function dismissAll() {
    const ok = await confirmStore.ask({
      title: '모든 알림 해제',
      message: '활성화된 모든 삭제 알림을 해제하시겠습니까?',
      confirmText: '전체 해제',
    });
    if (!ok) return;
    await apiPost('/cleanup/notifications/dismiss_all');
    toast.show('모든 알림이 해제되었습니다.', 'info');
    await loadNotifications();
  }

  function toggleTrashId(id: number) {
    const next = new Set(selectedTrashIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selectedTrashIds = next;
  }

  function toggleAllTrash() {
    if (allTrashSelected) {
      selectedTrashIds = new Set();
    } else {
      selectedTrashIds = new Set(trashItems.map((it) => it.id));
    }
  }

  async function restoreOne(trashId: number) {
    const res = await apiPost<{ message?: string }>('/translations/trash/restore', { trash_ids: [trashId] });
    toast.show(res.message || '항목이 복원되었습니다.', 'success');
    await Promise.all([loadTrash(), loadNotifications()]);
    await syncBrowserAfterRestore();
  }

  async function restoreSelectedTrash() {
    const ids = Array.from(selectedTrashIds);
    if (ids.length === 0) return;
    const res = await apiPost<{ message?: string }>('/translations/trash/restore', { trash_ids: ids });
    toast.show(res.message || `${ids.length}개 항목이 복원되었습니다.`, 'success');
    selectedTrashIds = new Set();
    await Promise.all([loadTrash(), loadNotifications()]);
    await syncBrowserAfterRestore();
  }

  async function restoreAll() {
    const ok = await confirmStore.ask({
      title: '휴지통 전체 복원',
      message: `휴지통의 ${trashItems.length}개 항목을 모두 원래 번역 목록으로 복원하시겠습니까?`,
      confirmText: '전체 복원',
    });
    if (!ok) return;
    const res = await apiPost<{ message?: string }>('/translations/trash/restore', { all_trash: true });
    toast.show(res.message || '휴지통 전체 항목이 복원되었습니다.', 'success');
    selectedTrashIds = new Set();
    await Promise.all([loadTrash(), loadNotifications()]);
    await syncBrowserAfterRestore();
  }

  async function removeWhitelist(translationId: number) {
    const res = await apiPost<{ message?: string }>('/translations/abnormal_whitelist/remove', {
      ids: [translationId],
    });
    toast.show(res.message || '이상번역 제외가 해제되었습니다.', 'success');
    await loadWhitelist();
  }

  async function clearAllWhitelist() {
    const ok = await confirmStore.ask({
      title: '이상번역 예외 전체 해제',
      message: '등록된 모든 이상번역 예외 항목을 일괄 해제하시겠습니까?',
      confirmText: '전체 해제',
      danger: true,
    });
    if (!ok) return;
    const res = await apiPost<{ message?: string }>('/translations/abnormal_whitelist/clear');
    toast.show(res.message || '모든 예외 항목이 해제되었습니다.', 'success');
    await loadWhitelist();
  }

  function toggleExcludedId(id: number) {
    const next = new Set(selectedExcludedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selectedExcludedIds = next;
  }

  function toggleAllExcluded() {
    if (allExcludedSelected) {
      selectedExcludedIds = new Set();
    } else {
      selectedExcludedIds = new Set(excludedItems.map((it) => it.id));
    }
  }

  async function restoreExcludedIds(ids: number[]) {
    if (ids.length === 0) return;
    const ok = await confirmStore.ask({
      title: '제외 문장 복원',
      message: `선택한 ${ids.length}개 문장의 영구 제외를 해제하고 번역 목록으로 복원하시겠습니까?`,
      confirmText: '복원 실행',
    });
    if (!ok) return;
    const res = await apiPost<{ message?: string; restored_count?: number }>(
      '/translations/excluded/restore_by_ids',
      { ids }
    );
    toast.show(res.message || `${res.restored_count ?? ids.length}건 복원되었습니다.`, 'success');
    selectedExcludedIds = new Set();
    await Promise.all([loadExcluded(), loadTrash()]);
    await syncBrowserAfterRestore();
  }

  async function undoRetroBatch(batch: SeparatorRetroBatch) {
    const ok = await confirmStore.ask({
      title: '구분선 소급 제외 배치 되돌리기',
      message: `'${batch.folderName}' 배치(${batch.batch_id}, ${batch.paragraph_count}단락 / ${batch.episode_count}화)를 일괄 복원하시겠습니까?`,
      confirmText: '일괄 복원',
    });
    if (!ok) return;
    const res = await apiPost<{ message?: string; restored_count?: number }>(
      '/api/separators/retro_undo',
      { batch_id: batch.batch_id }
    );
    toast.show(res.message || `${res.restored_count ?? 0}개 단락을 복원했습니다.`, 'success');
    await Promise.all([loadExcluded(), loadTrash()]);
    await syncBrowserAfterRestore();
  }

  function formatTs(ts: number | null): string {
    if (!ts) return '-';
    return new Date(ts * 1000).toLocaleString('ko-KR', { dateStyle: 'short', timeStyle: 'short' });
  }
</script>

<div class="restore-view">
  <header class="view-toolbar cyber-panel">
    <div class="tab-strip" role="tablist">
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'notifications'}
        class="tab-btn touch-target"
        class:is-active={activeTab === 'notifications'}
        onclick={() => {
          cyberSound.play('click');
          activeTab = 'notifications';
          void loadNotifications();
        }}
      >
        🔔 삭제 알림
        <span class="cyber-badge badge-ruby">{activeNotifications.length}</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'trash'}
        class="tab-btn touch-target"
        class:is-active={activeTab === 'trash'}
        onclick={() => {
          cyberSound.play('click');
          activeTab = 'trash';
          void loadTrash();
        }}
      >
        ♻️ 휴지통 복원
        <span class="cyber-badge badge-amber">{trashItems.length}</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'whitelist'}
        class="tab-btn touch-target"
        class:is-active={activeTab === 'whitelist'}
        onclick={() => {
          cyberSound.play('click');
          activeTab = 'whitelist';
          void loadWhitelist();
        }}
      >
        🛡️ 이상번역 예외
        <span class="cyber-badge badge-cyan">{whitelistItems.length}</span>
      </button>
      <button
        type="button"
        role="tab"
        aria-selected={activeTab === 'excluded'}
        class="tab-btn touch-target"
        class:is-active={activeTab === 'excluded'}
        onclick={() => {
          cyberSound.play('click');
          activeTab = 'excluded';
          void loadExcluded();
        }}
      >
        🚫 제외 · 구분자 소급
        <span class="cyber-badge badge-purple">{excludedTotal + retroBatches.length}</span>
      </button>
    </div>

    <div class="toolbar-actions">
      <button type="button" class="btn btn-sm touch-target" onclick={() => void refreshCurrent()} disabled={loading}>
        🔄 새로고침
      </button>
      {#if activeTab === 'notifications' && activeNotifications.length > 0}
        <button type="button" class="btn btn-sm btn-danger touch-target" onclick={() => void dismissAll()}>
          모두 해제
        </button>
      {:else if activeTab === 'trash' && trashItems.length > 0}
        {#if selectedTrashIds.size > 0}
          <button type="button" class="btn btn-sm btn-cyber touch-target" onclick={() => void restoreSelectedTrash()}>
            ♻️ 선택 복원 ({selectedTrashIds.size})
          </button>
        {/if}
        <button type="button" class="btn btn-sm btn-primary touch-target" onclick={() => void restoreAll()}>
          전체 복원
        </button>
      {:else if activeTab === 'whitelist' && whitelistItems.length > 0}
        <button type="button" class="btn btn-sm btn-danger touch-target" onclick={() => void clearAllWhitelist()}>
          예외 전체 해제
        </button>
      {:else if activeTab === 'excluded' && selectedExcludedIds.size > 0}
        <button
          type="button"
          class="btn btn-sm btn-primary touch-target"
          onclick={() => void restoreExcludedIds(Array.from(selectedExcludedIds))}
        >
          ♻️ 선택 복원 ({selectedExcludedIds.size})
        </button>
      {/if}
    </div>
  </header>

  <div class="restore-body cyber-panel">
    {#if activeTab === 'notifications'}
      <table class="cyber-table">
        <thead>
          <tr>
            <th>소설</th>
            <th>회차</th>
            <th>삭제 건수</th>
            <th>검수</th>
            <th>작업</th>
          </tr>
        </thead>
        <tbody>
          {#if activeNotifications.length === 0}
            <tr><td colspan="5" class="empty-cell">활성화된 삭제 알림이 없습니다.</td></tr>
          {:else}
            {#each activeNotifications as n (n.id)}
              {@const reviewUrl = `${(n.url || '').split('#')[0]}#lanovel_review=${encodeURIComponent(n.batch_id || String(n.id))}`}
              <tr>
                <td><strong>{n.novel_title || '미분류'}</strong></td>
                <td>{n.episode_title || n.url}</td>
                <td><span class="cyber-badge badge-ruby">{n.deleted_count}건</span></td>
                <td>
                  <a href={reviewUrl} target="lanovel_novel_reader" class="btn btn-xs btn-cyber">
                    🔍 검수 회차 열기 ↗
                  </a>
                </td>
                <td>
                  <button type="button" class="btn btn-xs" onclick={() => void dismissOne(n.id)}>해제</button>
                </td>
              </tr>
            {/each}
          {/if}
        </tbody>
      </table>

      <div class="dismissed-drawer">
        <button type="button" class="btn btn-sm btn-ghost" onclick={() => (showDismissed = !showDismissed)}>
          {showDismissed ? '▼' : '▶'} 최근 7일간 해제된 이력 ({recentDismissed.length}건)
        </button>
        {#if showDismissed}
          <table class="cyber-table sub-table">
            <thead>
              <tr>
                <th>소설</th>
                <th>회차</th>
                <th>건수</th>
                <th>해제 시각</th>
                <th>열기</th>
              </tr>
            </thead>
            <tbody>
              {#if recentDismissed.length === 0}
                <tr><td colspan="5" class="empty-cell">최근 7일간 해제된 이력이 없습니다.</td></tr>
              {:else}
                {#each recentDismissed as d (d.id)}
                  {@const reviewUrl = `${(d.url || '').split('#')[0]}#lanovel_review=${encodeURIComponent(d.batch_id || String(d.id))}`}
                  <tr>
                    <td>{d.novel_title || '미분류'}</td>
                    <td>{d.episode_title || d.url}</td>
                    <td>{d.deleted_count}건</td>
                    <td class="font-mono">{formatTs(d.dismissed_at)}</td>
                    <td><a href={reviewUrl} target="lanovel_novel_reader" class="btn btn-xs">열기 ↗</a></td>
                  </tr>
                {/each}
              {/if}
            </tbody>
          </table>
        {/if}
      </div>
    {:else if activeTab === 'trash'}
      <table class="cyber-table">
        <thead>
          <tr>
            <th class="chk-col">
              <input type="checkbox" checked={allTrashSelected} onchange={toggleAllTrash} aria-label="휴지통 전체 선택" />
            </th>
            <th>소설 · 회차</th>
            <th>원문</th>
            <th>번역문</th>
            <th>사유</th>
            <th>삭제 일시</th>
            <th>복원</th>
          </tr>
        </thead>
        <tbody>
          {#if trashItems.length === 0}
            <tr><td colspan="7" class="empty-cell">휴지통이 비어 있습니다. (7일 경과 시 자동 정리)</td></tr>
          {:else}
            {#each trashItems as item (item.id)}
              <tr>
                <td class="chk-col">
                  <input
                    type="checkbox"
                    checked={selectedTrashIds.has(item.id)}
                    onchange={() => toggleTrashId(item.id)}
                    aria-label={`${item.pid} 선택`}
                  />
                </td>
                <td>
                  <div class="cell-title">{item.folderName || '미분류'}</div>
                  <div class="cell-sub">{item.title || item.url}</div>
                </td>
                <td><div class="cell-scroll font-jp">{item.original}</div></td>
                <td><div class="cell-scroll">{item.translated || '(없음)'}</div></td>
                <td>
                  <span class="cyber-badge badge-amber" title={item.reason_category}>
                    {reasonLabel(item.reason_category)}
                  </span>
                </td>
                <td class="font-mono">{formatTs(item.deleted_at)}</td>
                <td>
                  <button type="button" class="btn btn-xs btn-primary" onclick={() => void restoreOne(item.id)}>
                    복원
                  </button>
                </td>
              </tr>
            {/each}
          {/if}
        </tbody>
      </table>
    {:else if activeTab === 'whitelist'}
      <table class="cyber-table">
        <thead>
          <tr>
            <th>소설 · 회차</th>
            <th>원문</th>
            <th>번역문</th>
            <th>등록 일시</th>
            <th>작업</th>
          </tr>
        </thead>
        <tbody>
          {#if whitelistItems.length === 0}
            <tr><td colspan="5" class="empty-cell">이상번역에서 제외된 단락이 없습니다.</td></tr>
          {:else}
            {#each whitelistItems as wl (wl.id)}
              <tr>
                <td>
                  <div class="cell-title">{wl.folderName || '미분류'}</div>
                  <div class="cell-sub">{wl.title || wl.url || ''}</div>
                </td>
                <td><div class="cell-scroll font-jp">{wl.original || ''}</div></td>
                <td><div class="cell-scroll">{wl.translated || '(없음)'}</div></td>
                <td class="font-mono">{formatTs(wl.created_at)}</td>
                <td>
                  <button type="button" class="btn btn-xs btn-danger" onclick={() => void removeWhitelist(wl.translation_id)}>
                    해제
                  </button>
                </td>
              </tr>
            {/each}
          {/if}
        </tbody>
      </table>
    {:else}
      <div class="excluded-sections">
        <section class="retro-section">
          <div class="sec-head">
            <h2 class="font-hud">✂️ 구분선 소급 제외 배치 ({retroBatches.length}건)</h2>
            <span class="sec-hint">구분선 저장 시 자동으로 제외된 문단들을 배치 단위로 원복합니다.</span>
          </div>
          {#if retroBatches.length === 0}
            <div class="empty-inline">보관 중인 구분선 소급 제외 배치가 없습니다.</div>
          {:else}
            <table class="cyber-table sub-table">
              <thead>
                <tr>
                  <th>작품</th>
                  <th>배치 ID · 샘플</th>
                  <th>규모</th>
                  <th>실행 일시</th>
                  <th>작업</th>
                </tr>
              </thead>
              <tbody>
                {#each retroBatches as batch (batch.batch_id)}
                  <tr>
                    <td><strong>{batch.folderName}</strong></td>
                    <td>
                      <div class="cell-title font-mono">{batch.batch_id}</div>
                      <div class="cell-sub">{batch.sample_title || batch.sample_original}</div>
                    </td>
                    <td><span class="cyber-badge badge-amber">{batch.paragraph_count}단락 ({batch.episode_count}화)</span></td>
                    <td class="font-mono">{formatTs(batch.deleted_at)}</td>
                    <td>
                      <button type="button" class="btn btn-xs btn-amber" onclick={() => void undoRetroBatch(batch)}>
                        ↩ 배치 되돌리기
                      </button>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          {/if}
        </section>

        <section class="excluded-list-section">
          <div class="sec-head">
            <h2 class="font-hud">🚫 영구 제외 문장 관리 ({excludedTotal.toLocaleString()}건)</h2>
            <form
              class="exc-filter-form"
              onsubmit={(e) => {
                e.preventDefault();
                void loadExcluded(true);
              }}
            >
              <input
                type="text"
                class="cyber-input"
                placeholder="작품명 필터..."
                bind:value={excludedFolder}
                style="width:150px"
              />
              <input
                type="search"
                class="cyber-input font-mono"
                placeholder="원문 · URL 검색..."
                bind:value={excludedSearch}
                style="width:200px"
              />
              <button type="submit" class="btn btn-xs btn-cyber">조회</button>
            </form>
          </div>

          <table class="cyber-table">
            <thead>
              <tr>
                <th class="chk-col">
                  <input
                    type="checkbox"
                    checked={allExcludedSelected}
                    onchange={toggleAllExcluded}
                    aria-label="제외 문장 전체 선택"
                  />
                </th>
                <th>작품 · 회차</th>
                <th>원문</th>
                <th>보관 번역문</th>
                <th>사유 · 백업</th>
                <th>일시</th>
                <th>복원</th>
              </tr>
            </thead>
            <tbody>
              {#if excludedItems.length === 0}
                <tr><td colspan="7" class="empty-cell">영구 제외된 문장이 없습니다.</td></tr>
              {:else}
                {#each excludedItems as item (item.id)}
                  <tr>
                    <td class="chk-col">
                      <input
                        type="checkbox"
                        checked={selectedExcludedIds.has(item.id)}
                        onchange={() => toggleExcludedId(item.id)}
                        aria-label={`제외 문장 #${item.id} 선택`}
                      />
                    </td>
                    <td>
                      <div class="cell-title">{item.folderName || '미분류'}</div>
                      <div class="cell-sub">{item.title || item.url}</div>
                    </td>
                    <td><div class="cell-scroll font-jp">{item.original}</div></td>
                    <td><div class="cell-scroll">{item.translated || '(원문만 보관)'}</div></td>
                    <td>
                      <div class="badge-col">
                        <span class="cyber-badge badge-ruby">{reasonLabel(item.reason_category)}</span>
                        <span
                          class="cyber-badge"
                          class:badge-emerald={item.has_trash_backup}
                          class:badge-cyan={!item.has_trash_backup}
                        >
                          {item.has_trash_backup ? '번역본 보관됨' : '제외만 해제'}
                        </span>
                      </div>
                    </td>
                    <td class="font-mono">{formatTs(item.deleted_at)}</td>
                    <td>
                      <button
                        type="button"
                        class="btn btn-xs btn-primary"
                        onclick={() => void restoreExcludedIds([item.id])}
                      >
                        복원
                      </button>
                    </td>
                  </tr>
                {/each}
              {/if}
            </tbody>
          </table>

          {#if excludedTotal > EXCLUDED_LIMIT}
            <div class="pager-row font-mono">
              <button
                type="button"
                class="btn btn-xs"
                disabled={excludedOffset <= 0 || loading}
                onclick={() => {
                  excludedOffset = Math.max(0, excludedOffset - EXCLUDED_LIMIT);
                  void loadExcluded();
                }}
              >
                ◀ 이전
              </button>
              <span>
                {excludedOffset + 1} - {Math.min(excludedTotal, excludedOffset + EXCLUDED_LIMIT)} / {excludedTotal.toLocaleString()}
              </span>
              <button
                type="button"
                class="btn btn-xs"
                disabled={excludedOffset + EXCLUDED_LIMIT >= excludedTotal || loading}
                onclick={() => {
                  excludedOffset += EXCLUDED_LIMIT;
                  void loadExcluded();
                }}
              >
                다음 ▶
              </button>
            </div>
          {/if}
        </section>
      </div>
    {/if}
  </div>
</div>

<style>
  .restore-view {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow: hidden;
  }

  .view-toolbar {
    padding: 10px 14px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .tab-strip,
  .toolbar-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
  }

  .tab-btn {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 7px 12px;
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-subtle);
    background: var(--surface-tile);
    color: var(--text-secondary);
    font-weight: 600;
    font-size: 13px;
  }

  .tab-btn.is-active {
    background: var(--tint-cyan);
    border-color: var(--border-cyber);
    color: var(--accent-cyan);
  }

  .restore-body {
    flex: 1;
    overflow: auto;
    padding: 12px;
  }

  .cyber-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
  }

  .cyber-table th,
  .cyber-table td {
    padding: 10px 10px;
    border-bottom: 1px solid var(--border-subtle);
    text-align: left;
    vertical-align: top;
  }

  .cyber-table th {
    color: var(--text-muted);
    font-weight: 700;
    background: var(--surface-original);
    position: sticky;
    top: 0;
  }

  .chk-col {
    width: 34px;
    text-align: center !important;
  }

  .empty-cell {
    text-align: center !important;
    padding: 36px !important;
    color: var(--text-muted);
  }

  .empty-inline {
    padding: 12px;
    font-size: 12.5px;
    color: var(--text-muted);
    background: var(--surface-tile);
    border-radius: var(--radius-sm);
    text-align: center;
  }

  .cell-title {
    font-weight: 700;
    color: var(--text-primary);
  }

  .cell-sub {
    font-size: 11.5px;
    color: var(--text-muted);
    max-width: 240px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .cell-scroll {
    max-width: 280px;
    max-height: 72px;
    overflow-y: auto;
    line-height: 1.45;
  }

  .badge-col {
    display: flex;
    flex-direction: column;
    gap: 4px;
    align-items: flex-start;
  }

  .excluded-sections {
    display: flex;
    flex-direction: column;
    gap: 18px;
  }

  .retro-section,
  .excluded-list-section {
    display: flex;
    flex-direction: column;
    gap: 8px;
  }

  .sec-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .sec-head h2 {
    font-size: 13.5px;
    font-weight: 700;
  }

  .sec-hint {
    font-size: 12px;
    color: var(--text-muted);
  }

  .exc-filter-form {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .pager-row {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 12px;
    padding-top: 8px;
    font-size: 12px;
  }

  .dismissed-drawer {
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px dashed var(--border-subtle);
  }

  .sub-table {
    margin-top: 8px;
  }
</style>
