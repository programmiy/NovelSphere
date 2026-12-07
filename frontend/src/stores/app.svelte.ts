import { apiGet, apiPost, type NotificationsSummary } from '../lib/api';
import { toast } from '../lib/toast.svelte';

const RAIL_STORAGE_KEY = 'lanovel_v2_rail_collapsed';

class AppStore {
  summary = $state<NotificationsSummary | null>(null);
  treeStats = $state<{
    total_books: number;
    total_episodes: number;
    total_count: number;
    total_length: number;
  } | null>(null);

  highlightsCount = $state(0);
  unclassifiedCount = $state(0);
  restoreNotifCount = $state(0);
  trashCount = $state(0);
  whitelistCount = $state(0);
  excludedCount = $state(0);
  retroBatchCount = $state(0);
  revisionAlertCount = $state(0);

  autoStart = $state(false);
  railCollapsed = $state(false);
  sseConnected = $state(false);
  sseEventSeq = $state(0);

  // Global dialog & drawer states
  commandPaletteOpen = $state(false);
  findReplaceOpen = $state(false);
  findReplacePresetScope = $state<string | null>(null);
  findReplacePresetFind = $state('');
  appReleaseOpen = $state(false);
  bookSettingsFolder = $state<string | null>(null);
  bookSettingsInitialTab = $state<'separators' | 'watcher' | 'epub' | 'illustrations'>('separators');

  // Cross-view handoff/deeplink states
  analyticsInitialSource = $state<'translation' | 'decisions' | null>(null);
  analyticsInitialFolder = $state<string | null>(null);
  restoreInitialTab = $state<'notifications' | 'trash' | 'whitelist' | 'excluded' | null>(null);
  integrityInitialTab = $state<'drift' | 'shift' | 'revisions' | null>(null);
  integrityInitialFolder = $state<string | null>(null);

  private sse: EventSource | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private backoffMs = 1500;
  private summaryDebounceTimer: ReturnType<typeof setTimeout> | null = null;

  constructor() {
    if (typeof window !== 'undefined') {
      try {
        const stored = localStorage.getItem(RAIL_STORAGE_KEY);
        if (stored === 'true') this.railCollapsed = true;
        else if (window.innerWidth < 1280) this.railCollapsed = true;
      } catch {
        // ignore
      }
    }
  }

  toggleRail() {
    this.railCollapsed = !this.railCollapsed;
    try {
      localStorage.setItem(RAIL_STORAGE_KEY, String(this.railCollapsed));
    } catch {
      // ignore
    }
  }

  openFindReplace(presetScope: string | null = null, presetFind = '') {
    this.findReplacePresetScope = presetScope;
    this.findReplacePresetFind = presetFind;
    this.findReplaceOpen = true;
  }

  openBookSettings(
    folderName: string,
    tab: 'separators' | 'watcher' | 'epub' | 'illustrations' = 'separators'
  ) {
    if (!folderName) return;
    this.bookSettingsInitialTab = tab;
    this.bookSettingsFolder = folderName;
  }

  async refreshTelemetry() {
    const ts = Date.now();
    const results = await Promise.allSettled([
      apiGet<NotificationsSummary>(`/api/notifications/summary?t=${ts}`),
      apiGet<{ total?: number }>(`/api/highlights/counts?t=${ts}`),
      apiGet<{ total_unclassified_novels?: number }>(`/api/unclassified_novels?t=${ts}`),
      apiGet<{ active_notifications?: unknown[] }>(`/cleanup/notifications?t=${ts}`),
      apiGet<{ trash?: unknown[] }>(`/translations/trash?t=${ts}`),
      apiGet<{ whitelist?: unknown[] }>(`/translations/abnormal_whitelist?t=${ts}`),
      apiGet<{ autostart?: boolean }>(`/api/settings/autostart?t=${ts}`),
      apiGet<{ total?: number }>(`/translations/excluded_list?limit=1&t=${ts}`),
      apiGet<{ batches?: unknown[] }>(`/api/separators/retro_batches?t=${ts}`),
      apiGet<{ summary?: { total?: number } }>(`/api/revisions/alerts?t=${ts}`),
    ]);

    if (results[0].status === 'fulfilled') this.summary = results[0].value;
    if (results[1].status === 'fulfilled') this.highlightsCount = Number(results[1].value.total || 0);
    if (results[2].status === 'fulfilled') {
      this.unclassifiedCount = Number(results[2].value.total_unclassified_novels || 0);
    }
    if (results[3].status === 'fulfilled') {
      this.restoreNotifCount = (results[3].value.active_notifications || []).length;
    }
    if (results[4].status === 'fulfilled') {
      this.trashCount = (results[4].value.trash || []).length;
    }
    if (results[5].status === 'fulfilled') {
      this.whitelistCount = (results[5].value.whitelist || []).length;
    }
    if (results[6].status === 'fulfilled') {
      this.autoStart = Boolean(results[6].value.autostart);
    }
    if (results[7].status === 'fulfilled') {
      this.excludedCount = Number(results[7].value.total || 0);
    }
    if (results[8].status === 'fulfilled') {
      this.retroBatchCount = (results[8].value.batches || []).length;
    }
    if (results[9].status === 'fulfilled') {
      this.revisionAlertCount = Number(results[9].value.summary?.total || 0);
    }
  }

  async refreshSummaryLight() {
    try {
      const ts = Date.now();
      const [sum, hl, notifs, rev] = await Promise.allSettled([
        apiGet<NotificationsSummary>(`/api/notifications/summary?t=${ts}`),
        apiGet<{ total?: number }>(`/api/highlights/counts?t=${ts}`),
        apiGet<{ active_notifications?: unknown[] }>(`/cleanup/notifications?t=${ts}`),
        apiGet<{ summary?: { total?: number } }>(`/api/revisions/alerts?t=${ts}`),
      ]);
      if (sum.status === 'fulfilled') this.summary = sum.value;
      if (hl.status === 'fulfilled') this.highlightsCount = Number(hl.value.total || 0);
      if (notifs.status === 'fulfilled') {
        this.restoreNotifCount = (notifs.value.active_notifications || []).length;
      }
      if (rev.status === 'fulfilled') {
        this.revisionAlertCount = Number(rev.value.summary?.total || 0);
      }
    } catch {
      // silent
    }
  }

  async toggleAutoStart(next: boolean) {
    const prev = this.autoStart;
    this.autoStart = next;
    try {
      await apiPost('/api/settings/autostart', { autostart: next });
      toast.show(`자동 실행 설정이 ${next ? '활성화' : '비활성화'}되었습니다.`, 'success');
    } catch (err) {
      this.autoStart = prev;
      toast.show(`자동 실행 설정 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  async clearTitleCache() {
    try {
      const res = await apiPost<{ message?: string }>('/fetch_missing_titles');
      toast.show(res.message || '백그라운드 제목 캐시 갱신을 시작했습니다.', 'success');
    } catch (err) {
      toast.show(`제목 캐시 초기화 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  startSse() {
    if (typeof window === 'undefined' || this.sse) return;

    const connect = () => {
      if (document.hidden) return;
      try {
        const es = new EventSource('/api/notifications/stream');
        this.sse = es;

        es.onopen = () => {
          this.sseConnected = true;
          this.backoffMs = 1500;
        };

        const handlePayload = () => {
          this.sseEventSeq += 1;
          if (this.summaryDebounceTimer) clearTimeout(this.summaryDebounceTimer);
          this.summaryDebounceTimer = setTimeout(() => {
            void this.refreshSummaryLight();
          }, 400);
        };

        es.addEventListener('notification', handlePayload);
        es.onmessage = handlePayload;

        es.onerror = () => {
          this.sseConnected = false;
          es.close();
          if (this.sse === es) this.sse = null;
          if (!document.hidden) {
            const delay = this.backoffMs;
            this.backoffMs = Math.min(30000, this.backoffMs * 2);
            this.reconnectTimer = setTimeout(connect, delay);
          }
        };
      } catch {
        this.sseConnected = false;
      }
    };

    connect();

    const onVisibility = () => {
      if (document.hidden) {
        this.stopSse();
      } else {
        void this.refreshSummaryLight();
        if (!this.sse) connect();
      }
    };

    const onFocus = () => {
      this.sseEventSeq += 1;
      void this.refreshSummaryLight();
    };

    document.addEventListener('visibilitychange', onVisibility);
    window.addEventListener('focus', onFocus);

    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      window.removeEventListener('focus', onFocus);
      this.stopSse();
    };
  }

  stopSse() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.summaryDebounceTimer) {
      clearTimeout(this.summaryDebounceTimer);
      this.summaryDebounceTimer = null;
    }
    if (this.sse) {
      this.sse.close();
      this.sse = null;
    }
    this.sseConnected = false;
  }
}

export const appStore = new AppStore();
