<script lang="ts">
  import { onMount } from 'svelte';
  import {
    apiGet,
    apiPost,
    type CleanupNotificationItem,
    type TrashItem,
    type WhitelistItem,
  } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { toast } from '../lib/toast.svelte';
  import { confirmStore } from '../lib/confirm.svelte';
  import { cyberSound } from '../lib/fx/sound';

  type RestoreTab = 'notifications' | 'trash' | 'whitelist';

  let activeTab = $state<RestoreTab>('notifications');
  let loading = $state(false);
  let showDismissed = $state(false);

  let activeNotifications = $state<CleanupNotificationItem[]>([]);
  let recentDismissed = $state<CleanupNotificationItem[]>([]);
  let trashItems = $state<TrashItem[]>([]);
  let whitelistItems = $state<WhitelistItem[]>([]);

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

  async function refreshCurrent() {
    if (activeTab === 'notifications') await loadNotifications();
    else if (activeTab === 'trash') await loadTrash();
    else await loadWhitelist();
  }

  onMount(() => {
    void Promise.all([loadNotifications(), loadTrash(), loadWhitelist()]);
  });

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

  async function restoreOne(trashId: number) {
    const res = await apiPost<{ message?: string }>('/translations/trash/restore', { trash_ids: [trashId] });
    toast.show(res.message || '항목이 복원되었습니다.', 'success');
    await loadTrash();
    await loadNotifications();
    translationsStore.episodeCache = new Map();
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
    await loadTrash();
    await loadNotifications();
    translationsStore.episodeCache = new Map();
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
        <button type="button" class="btn btn-sm btn-primary touch-target" onclick={() => void restoreAll()}>
          전체 복원
        </button>
      {:else if activeTab === 'whitelist' && whitelistItems.length > 0}
        <button type="button" class="btn btn-sm btn-danger touch-target" onclick={() => void clearAllWhitelist()}>
          예외 전체 해제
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
            <tr><td colspan="6" class="empty-cell">휴지통이 비어 있습니다. (7일 경과 시 자동 정리)</td></tr>
          {:else}
            {#each trashItems as item (item.id)}
              <tr>
                <td>
                  <div class="cell-title">{item.folderName || '미분류'}</div>
                  <div class="cell-sub">{item.title || item.url}</div>
                </td>
                <td><div class="cell-scroll font-jp">{item.original}</div></td>
                <td><div class="cell-scroll">{item.translated || '(없음)'}</div></td>
                <td><span class="cyber-badge badge-amber">{item.reason_category}</span></td>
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
    {:else}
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

  .empty-cell {
    text-align: center !important;
    padding: 36px !important;
    color: var(--text-muted);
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

  .dismissed-drawer {
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px dashed var(--border-subtle);
  }

  .sub-table {
    margin-top: 8px;
  }
</style>
