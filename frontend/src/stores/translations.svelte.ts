import {
  apiDelete,
  apiGet,
  apiPost,
  apiPut,
  type AbnormalResponse,
  type CleanupQueueResponse,
  type EpisodeItem,
  type EpisodeSummary,
  type FolderInfo,
  type IllustrationItem,
  type SimilarExample,
  type TreeSummaryResponse,
} from '../lib/api';
import type { RetranslateEngine } from '../lib/paragraphHandlers';
import { toast } from '../lib/toast.svelte';
import { appStore } from './app.svelte';

export type BrowserViewMode = 'all' | 'abnormal' | 'cleanup';
export type AbnormalFilter = 'all' | 'partial_untranslated' | 'other_language';

export interface UndoEntry {
  item: EpisodeItem;
  before: string;
  after: string;
  ts: number;
}

export function normalizeUrlKey(url: string): string {
  return (url || '').split('#')[0].replace(/\/$/, '');
}

class TranslationsStore {
  folders = $state<FolderInfo[]>([]);
  treeFolders = $state<Record<string, EpisodeSummary[]>>({});
  searchFolders = $state<Record<string, EpisodeSummary[]> | null>(null);

  abnormalFolders = $state<Record<string, EpisodeSummary[]>>({});
  abnormalCounts = $state({ total: 0, partial_untranslated: 0, other_language: 0 });

  cleanupFolders = $state<Record<string, EpisodeSummary[]>>({});
  cleanupSummary = $state({ total: 0, verbatim_count: 0, paraphrased_count: 0, moved_count: 0 });

  appliedUrlsSet = $state<Set<string>>(new Set());
  episodeCache = $state<Map<string, EpisodeItem[]>>(new Map());
  episodeIllustrations = $state<Map<string, IllustrationItem[]>>(new Map());

  viewMode = $state<BrowserViewMode>('all');
  abnormalFilter = $state<AbnormalFilter>('all');
  showCensored = $state(false);
  searchQuery = $state('');
  activeSearchQuery = $state('');
  filterSearchMatchesOnly = $state(false);

  selectedFolder = $state<string | null>(null);
  selectedUrl = $state<string | null>(null);
  expandedFolders = $state<Set<string>>(new Set());
  selectedIds = $state<Set<number>>(new Set());
  private selectedItemsCache = new Map<number, EpisodeItem>();

  isLoadingTree = $state(false);
  isLoadingEpisode = $state(false);
  isLoadingMode = $state(false);
  loadingSelectFolder = $state<string | null>(null);
  episodeError = $state<string | null>(null);
  pendingHighlightPid = $state<string | null>(null);

  // Search match cycling & explorer jump animation
  currentMatchFolderIndex = $state(-1);
  lastJumpedFolder = $state<string | null>(null);
  lastJumpedSeq = $state(0);

  // Continuous editing, SimilarDock apply, Diff & Undo
  activeEditItemId = $state<number | null>(null);
  pendingApplyText = $state<{ itemId: number; text: string; seq: number } | null>(null);
  private applySeq = 0;
  undoStack = $state<UndoEntry[]>([]);
  lastDiffMap = $state<Map<number, { before: string; after: string }>>(new Map());

  // Similar translation bottom dock
  similarDock = $state<{
    open: boolean;
    collapsed: boolean;
    loading: boolean;
    keyword: string;
    keywords: string[];
    folder: string;
    examples: SimilarExample[];
    targetItemId: number | null;
  }>({
    open: false,
    collapsed: false,
    loading: false,
    keyword: '',
    keywords: [],
    folder: '',
    examples: [],
    targetItemId: null,
  });

  censoredSet = $derived.by(() => {
    const s = new Set<string>();
    for (const f of this.folders) {
      if (f.is_censored) s.add(f.name);
    }
    return s;
  });

  activeFolderMap = $derived.by<Record<string, EpisodeSummary[]>>(() => {
    if (this.viewMode === 'abnormal') return this.abnormalFolders;
    if (this.viewMode === 'cleanup') return this.cleanupFolders;
    if (this.activeSearchQuery && this.searchFolders) return this.searchFolders;
    return this.treeFolders;
  });

  visibleFolderEntries = $derived.by(() => {
    const map = this.activeFolderMap;
    const censored = this.censoredSet;
    const q = this.activeSearchQuery.trim().toLowerCase();
    const allFolderNames =
      this.viewMode === 'all' && !this.activeSearchQuery
        ? Array.from(new Set([...this.folders.map((f) => f.name), ...Object.keys(map)]))
        : Object.keys(map);

    allFolderNames.sort((a, b) => a.localeCompare(b, 'ko'));

    const entries: Array<{
      name: string;
      isCensored: boolean;
      episodes: EpisodeSummary[];
      totalItems: number;
    }> = [];

    for (const name of allFolderNames) {
      const isCensored = censored.has(name);
      if (this.viewMode === 'all' && isCensored !== this.showCensored) {
        continue;
      }
      const rawEps = map[name] || [];
      const eps = rawEps.filter((ep) => {
        if (this.viewMode === 'abnormal' && this.abnormalFilter !== 'all' && Array.isArray(ep.items)) {
          const hasCat = ep.items.some((it) => it.category === this.abnormalFilter);
          if (!hasCat) return false;
        }
        if (this.viewMode !== 'all' && q && Array.isArray(ep.items)) {
          const folderHit = name.toLowerCase().includes(q);
          const epHit = (ep.title || '').toLowerCase().includes(q);
          const itemHit = ep.items.some(
            (it) =>
              (this.viewMode !== 'abnormal' ||
                this.abnormalFilter === 'all' ||
                it.category === this.abnormalFilter) &&
              ((it.original || '').toLowerCase().includes(q) ||
                (it.translated || '').toLowerCase().includes(q))
          );
          return folderHit || epHit || itemHit;
        }
        return ep.item_count > 0 || (Array.isArray(ep.items) && ep.items.length > 0);
      });

      if (eps.length === 0 && (this.activeSearchQuery || this.viewMode !== 'all')) {
        continue;
      }

      const totalItems = eps.reduce((acc, ep) => {
        if (Array.isArray(ep.items)) {
          return (
            acc +
            ep.items.filter((it) => {
              if (
                this.viewMode === 'abnormal' &&
                this.abnormalFilter !== 'all' &&
                it.category !== this.abnormalFilter
              ) {
                return false;
              }
              if (this.viewMode !== 'all' && q) {
                return (
                  name.toLowerCase().includes(q) ||
                  (ep.title || '').toLowerCase().includes(q) ||
                  (it.original || '').toLowerCase().includes(q) ||
                  (it.translated || '').toLowerCase().includes(q)
                );
              }
              return true;
            }).length
          );
        }
        return acc + (ep.item_count || 0);
      }, 0);
      entries.push({ name, isCensored, episodes: eps, totalItems });
    }
    return entries;
  });

  searchMatchSummary = $derived.by(() => {
    if (!this.activeSearchQuery) {
      return {
        normalBooks: 0,
        normalParas: 0,
        censoredBooks: 0,
        censoredParas: 0,
        matchedNormal: [] as Array<{ name: string; episodes: number; paragraphs: number }>,
        matchedCensored: [] as Array<{ name: string; episodes: number; paragraphs: number }>,
      };
    }

    const map = this.activeFolderMap;
    const censored = this.censoredSet;
    const names = Object.keys(map).sort((a, b) => a.localeCompare(b, 'ko'));
    const matchedNormal: Array<{ name: string; episodes: number; paragraphs: number }> = [];
    const matchedCensored: Array<{ name: string; episodes: number; paragraphs: number }> = [];
    let normalParas = 0;
    let censoredParas = 0;

    for (const name of names) {
      const eps = (map[name] || []).filter(
        (ep) => ep.item_count > 0 || (Array.isArray(ep.items) && ep.items.length > 0)
      );
      if (eps.length === 0) continue;
      const paras = eps.reduce(
        (acc, ep) => acc + (Array.isArray(ep.items) ? ep.items.length : ep.item_count || 0),
        0
      );
      if (paras === 0) continue;

      if (censored.has(name) && this.viewMode === 'all') {
        matchedCensored.push({ name, episodes: eps.length, paragraphs: paras });
        censoredParas += paras;
      } else {
        matchedNormal.push({ name, episodes: eps.length, paragraphs: paras });
        normalParas += paras;
      }
    }

    return {
      normalBooks: matchedNormal.length,
      normalParas,
      censoredBooks: matchedCensored.length,
      censoredParas,
      matchedNormal,
      matchedCensored,
    };
  });

  censoredCounts = $derived.by(() => {
    let books = 0;
    let episodes = 0;
    let paragraphs = 0;
    const map = this.activeSearchQuery && this.searchFolders ? this.searchFolders : this.treeFolders;
    for (const name of this.censoredSet) {
      const eps = map[name] || [];
      if (eps.length > 0 || !this.activeSearchQuery) {
        books++;
        episodes += eps.length;
        paragraphs += eps.reduce((acc, e) => acc + (e.item_count || 0), 0);
      }
    }
    return { books, episodes, paragraphs };
  });

  currentEpisodeSummary = $derived.by<EpisodeSummary | null>(() => {
    if (!this.selectedFolder || !this.selectedUrl) return null;
    const list = this.activeFolderMap[this.selectedFolder] || [];
    return list.find((e) => e.url === this.selectedUrl) ?? null;
  });

  currentEpisodeItems = $derived.by<EpisodeItem[]>(() => {
    const q = this.activeSearchQuery.trim().toLowerCase();

    if (this.viewMode === 'abnormal') {
      const result: EpisodeItem[] = [];
      for (const entry of this.visibleFolderEntries) {
        if (this.selectedFolder && entry.name !== this.selectedFolder) continue;
        for (const ep of entry.episodes) {
          for (const it of ep.items || []) {
            if (this.abnormalFilter !== 'all' && it.category !== this.abnormalFilter) continue;
            if (
              q &&
              !entry.name.toLowerCase().includes(q) &&
              !(ep.title || '').toLowerCase().includes(q) &&
              !(it.original || '').toLowerCase().includes(q) &&
              !(it.translated || '').toLowerCase().includes(q)
            ) {
              continue;
            }
            result.push(it);
          }
        }
      }
      return result;
    }

    if (this.viewMode === 'cleanup') {
      const result: EpisodeItem[] = [];
      for (const entry of this.visibleFolderEntries) {
        if (this.selectedFolder && entry.name !== this.selectedFolder) continue;
        for (const ep of entry.episodes) {
          for (const it of ep.items || []) {
            if (
              q &&
              !entry.name.toLowerCase().includes(q) &&
              !(ep.title || '').toLowerCase().includes(q) &&
              !(it.original || '').toLowerCase().includes(q) &&
              !(it.translated || '').toLowerCase().includes(q)
            ) {
              continue;
            }
            result.push(it);
          }
        }
      }
      return result;
    }

    if (!this.selectedFolder || !this.selectedUrl) return [];
    const key = this.cacheKey(this.selectedFolder, this.selectedUrl);
    const cached = this.episodeCache.get(key);
    if (cached) return cached;
    const ep = this.currentEpisodeSummary;
    return Array.isArray(ep?.items) ? ep.items : [];
  });

  currentEpisodeIllustrations = $derived.by<IllustrationItem[]>(() => {
    if (!this.selectedFolder || !this.selectedUrl) return [];
    return this.episodeIllustrations.get(this.cacheKey(this.selectedFolder, this.selectedUrl)) ?? [];
  });

  private cacheKey(folder: string, url: string): string {
    return `${folder}::${url}`;
  }

  async loadTreeSummary() {
    this.isLoadingTree = true;
    try {
      const ts = Date.now();
      const [summary, folders] = await Promise.all([
        apiGet<TreeSummaryResponse>(`/api/admin/tree_summary?t=${ts}`),
        apiGet<FolderInfo[]>(`/folders?t=${ts}`),
      ]);

      this.treeFolders = summary.folders || {};
      this.folders = folders;
      this.appliedUrlsSet = new Set((summary._applied_urls || []).map(normalizeUrlKey));
      if (summary.stats) {
        appStore.treeStats = summary.stats;
      }

      if (!this.selectedFolder && this.visibleFolderEntries.length > 0) {
        const first = this.visibleFolderEntries[0];
        this.selectedFolder = first.name;
        this.expandedFolders = new Set([first.name]);
        if (first.episodes.length > 0) {
          await this.selectEpisode(first.name, first.episodes[0].url);
        }
      }
    } catch (err) {
      toast.show(`트리 로드 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      this.isLoadingTree = false;
    }
  }

  async runSearch(query: string) {
    const clean = query.trim();
    this.searchQuery = query;
    this.activeSearchQuery = clean;
    this.currentMatchFolderIndex = -1;

    if (!clean) {
      this.searchFolders = null;
      this.filterSearchMatchesOnly = false;
      return;
    }

    if (this.viewMode !== 'all') {
      return;
    }

    this.isLoadingTree = true;
    try {
      const params = new URLSearchParams({ search: clean, t: String(Date.now()) });
      const res = await apiGet<TreeSummaryResponse>(`/api/admin/tree_summary?${params.toString()}`);
      this.searchFolders = res.folders || {};
      // 레거시 요구사항: 검색 시 폴더를 강제 자동 전개하지 않고 접힘 유지 + 네온 일치 표시등으로 안내
    } catch (err) {
      toast.show(`검색 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      this.isLoadingTree = false;
    }
  }

  clearSearch() {
    this.searchQuery = '';
    this.activeSearchQuery = '';
    this.searchFolders = null;
    this.filterSearchMatchesOnly = false;
    this.currentMatchFolderIndex = -1;
    this.lastJumpedFolder = null;
  }

  jumpToMatchingNovel(dir: 'first' | 'next' | 'prev' = 'next') {
    const summary = this.searchMatchSummary;
    const allMatched = [...summary.matchedNormal, ...summary.matchedCensored];
    if (allMatched.length === 0) {
      toast.show('일치하는 소설이 없습니다.', 'info');
      return;
    }

    let nextIdx = 0;
    if (dir === 'first') {
      nextIdx = 0;
    } else if (dir === 'next') {
      nextIdx =
        this.currentMatchFolderIndex < 0
          ? 0
          : (this.currentMatchFolderIndex + 1) % allMatched.length;
    } else {
      nextIdx =
        this.currentMatchFolderIndex <= 0
          ? allMatched.length - 1
          : this.currentMatchFolderIndex - 1;
    }

    this.currentMatchFolderIndex = nextIdx;
    const target = allMatched[nextIdx];
    const isCensored = this.censoredSet.has(target.name);
    if (this.viewMode === 'all' && this.showCensored !== isCensored) {
      this.showCensored = isCensored;
    }
    this.selectedFolder = target.name;
    this.lastJumpedFolder = target.name;
    this.lastJumpedSeq += 1;
  }

  async applyDeeplink(folder: string | null, search: string | null) {
    this.viewMode = 'all';
    if (search) {
      await this.runSearch(search);
    }
    if (folder) {
      this.showCensored = this.censoredSet.has(folder);
      const nextExp = new Set(this.expandedFolders);
      nextExp.add(folder);
      this.expandedFolders = nextExp;
      this.selectedFolder = folder;
      const eps = this.activeFolderMap[folder] || this.treeFolders[folder] || [];
      if (eps.length > 0) {
        await this.selectEpisode(folder, eps[0].url, false);
      }
    } else if (search) {
      this.jumpToMatchingNovel('first');
    }
  }

  toggleFolderExpand(folderName: string) {
    const next = new Set(this.expandedFolders);
    if (next.has(folderName)) {
      next.delete(folderName);
    } else {
      next.add(folderName);
    }
    this.expandedFolders = next;
    this.selectedFolder = folderName;
  }

  async selectEpisode(folderName: string, url: string, forceReload = false) {
    this.selectedFolder = folderName;
    this.selectedUrl = url;
    this.episodeError = null;
    this.activeEditItemId = null;
    const nextExp = new Set(this.expandedFolders);
    nextExp.add(folderName);
    this.expandedFolders = nextExp;

    void this.loadEpisodeIllustrations(folderName, url, forceReload);

    const key = this.cacheKey(folderName, url);
    if (!forceReload && this.episodeCache.has(key)) {
      return;
    }

    this.isLoadingEpisode = true;
    try {
      const params = new URLSearchParams({ url, folder: folderName });
      const data = await apiGet<{ items: EpisodeItem[] }>(`/api/admin/episode_items?${params.toString()}`);
      const nextCache = new Map(this.episodeCache);
      nextCache.set(key, Array.isArray(data.items) ? data.items : []);
      this.episodeCache = nextCache;
    } catch (err) {
      this.episodeError = err instanceof Error ? err.message : String(err);
    } finally {
      this.isLoadingEpisode = false;
    }
  }

  async navigateEpisode(delta: -1 | 1) {
    if (this.viewMode !== 'all' || !this.selectedFolder || !this.selectedUrl) return;
    const entry = this.visibleFolderEntries.find((f) => f.name === this.selectedFolder);
    const eps = entry?.episodes || [];
    if (eps.length <= 1) return;
    const idx = eps.findIndex((e) => e.url === this.selectedUrl);
    if (idx < 0) return;
    const nextIdx = idx + delta;
    if (nextIdx < 0 || nextIdx >= eps.length) {
      toast.show(delta < 0 ? '첫 번째 회차입니다.' : '마지막 회차입니다.', 'info');
      return;
    }
    await this.selectEpisode(this.selectedFolder, eps[nextIdx].url);
  }

  async loadEpisodeIllustrations(folderName: string, url: string, forceReload = false) {
    const key = this.cacheKey(folderName, url);
    if (!forceReload && this.episodeIllustrations.has(key)) return;
    try {
      const params = new URLSearchParams({ book_name: folderName, chapter_url: url });
      const list = await apiGet<IllustrationItem[]>(`/api/illustrations?${params.toString()}`);
      const next = new Map(this.episodeIllustrations);
      next.set(key, Array.isArray(list) ? list : []);
      this.episodeIllustrations = next;
    } catch {
      // silent non-blocking illustration fetch
    }
  }

  invalidateBookIllustrations(folderName: string) {
    const prefix = `${folderName}::`;
    const next = new Map(this.episodeIllustrations);
    for (const k of next.keys()) {
      if (k.startsWith(prefix)) next.delete(k);
    }
    this.episodeIllustrations = next;
    if (this.selectedFolder === folderName && this.selectedUrl) {
      void this.loadEpisodeIllustrations(folderName, this.selectedUrl, true);
    }
  }

  async ensureFolderCached(folderName: string): Promise<EpisodeItem[]> {
    const eps = this.activeFolderMap[folderName] || this.treeFolders[folderName] || [];
    const allCached = eps.every((ep) => this.episodeCache.has(this.cacheKey(folderName, ep.url)));
    if (!allCached) {
      const res = await apiGet<Record<string, EpisodeSummary[]>>(
        `/translations_by_folder?folder=${encodeURIComponent(folderName)}&t=${Date.now()}`
      );
      const groups = Array.isArray(res[folderName]) ? res[folderName] : [];
      const nextCache = new Map(this.episodeCache);
      for (const g of groups) {
        nextCache.set(this.cacheKey(folderName, g.url), Array.isArray(g.items) ? g.items : []);
      }
      this.episodeCache = nextCache;
    }

    const q = this.activeSearchQuery.trim().toLowerCase();
    const collected: EpisodeItem[] = [];
    for (const ep of eps) {
      const list = this.episodeCache.get(this.cacheKey(folderName, ep.url)) || ep.items || [];
      for (const it of list) {
        if (
          q &&
          !(it.original || '').toLowerCase().includes(q) &&
          !(it.translated || '').toLowerCase().includes(q)
        ) {
          continue;
        }
        collected.push(it);
      }
    }
    return collected;
  }

  async selectFolderAll(folderName: string) {
    if (this.loadingSelectFolder) return;
    this.loadingSelectFolder = folderName;
    try {
      let folderItems: EpisodeItem[] = [];
      if (this.viewMode === 'all') {
        folderItems = await this.ensureFolderCached(folderName);
      } else {
        const entry = this.visibleFolderEntries.find((f) => f.name === folderName);
        const q = this.activeSearchQuery.trim().toLowerCase();
        for (const ep of entry?.episodes || []) {
          for (const it of ep.items || []) {
            if (
              this.viewMode === 'abnormal' &&
              this.abnormalFilter !== 'all' &&
              it.category !== this.abnormalFilter
            ) {
              continue;
            }
            if (
              q &&
              !folderName.toLowerCase().includes(q) &&
              !(ep.title || '').toLowerCase().includes(q) &&
              !(it.original || '').toLowerCase().includes(q) &&
              !(it.translated || '').toLowerCase().includes(q)
            ) {
              continue;
            }
            folderItems.push(it);
          }
        }
      }

      if (folderItems.length === 0) {
        toast.show(`'${folderName}' 폴더에 선택할 단락이 없습니다.`, 'info');
        return;
      }

      const allSelected = folderItems.every((it) => this.selectedIds.has(it.id));
      const next = new Set(this.selectedIds);
      for (const it of folderItems) {
        if (allSelected) {
          next.delete(it.id);
          this.selectedItemsCache.delete(it.id);
        } else {
          next.add(it.id);
          this.selectedItemsCache.set(it.id, it);
        }
      }
      this.selectedIds = next;
      toast.show(
        allSelected
          ? `'${folderName}' 선택을 해제했습니다.`
          : `'${folderName}' ${folderItems.length.toLocaleString()}개 단락을 선택했습니다.`,
        'info'
      );
    } catch (err) {
      toast.show(
        `폴더 전체 선택 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
    } finally {
      this.loadingSelectFolder = null;
    }
  }

  getSelectedItems(): EpisodeItem[] {
    if (this.selectedIds.size === 0) return [];
    const lookup = new Map<number, EpisodeItem>(this.selectedItemsCache);
    for (const it of this.currentEpisodeItems) {
      if (this.selectedIds.has(it.id)) lookup.set(it.id, it);
    }
    for (const list of this.episodeCache.values()) {
      for (const it of list) {
        if (this.selectedIds.has(it.id) && !lookup.has(it.id)) {
          lookup.set(it.id, it);
        }
      }
    }
    for (const map of [this.abnormalFolders, this.cleanupFolders]) {
      for (const eps of Object.values(map)) {
        for (const ep of eps) {
          for (const it of ep.items || []) {
            if (this.selectedIds.has(it.id) && !lookup.has(it.id)) {
              lookup.set(it.id, it);
            }
          }
        }
      }
    }
    const ordered: EpisodeItem[] = [];
    for (const id of this.selectedIds) {
      const found = lookup.get(id);
      if (found) ordered.push(found);
    }
    return ordered;
  }

  async setViewMode(mode: BrowserViewMode) {
    if (this.viewMode === mode && mode !== 'all') {
      this.viewMode = 'all';
      return;
    }
    this.viewMode = mode;
    this.selectedIds = new Set();
    this.selectedItemsCache.clear();
    this.activeEditItemId = null;
    if (mode === 'abnormal') {
      await this.loadAbnormal();
    } else if (mode === 'cleanup') {
      await this.loadCleanupQueue();
    }
  }

  async loadAbnormal() {
    this.isLoadingMode = true;
    try {
      const data = await apiGet<AbnormalResponse>(`/translations/abnormal?t=${Date.now()}`);
      const folders: Record<string, EpisodeSummary[]> = {};
      for (const [k, v] of Object.entries(data)) {
        if (!k.startsWith('_') && Array.isArray(v)) {
          folders[k] = v as EpisodeSummary[];
        }
      }
      this.abnormalFolders = folders;
      if (data._category_counts) {
        this.abnormalCounts = data._category_counts;
      }
      if (Array.isArray(data._applied_urls)) {
        this.appliedUrlsSet = new Set(data._applied_urls.map(normalizeUrlKey));
      }
      this.selectedFolder = null;
    } catch (err) {
      toast.show(`이상번역 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      this.isLoadingMode = false;
    }
  }

  async loadCleanupQueue() {
    this.isLoadingMode = true;
    try {
      const data = await apiGet<CleanupQueueResponse>(`/translations/cleanup_queue?t=${Date.now()}`);
      const folders: Record<string, EpisodeSummary[]> = {};
      for (const [k, v] of Object.entries(data)) {
        if (!k.startsWith('_') && Array.isArray(v)) {
          folders[k] = v as EpisodeSummary[];
        }
      }
      this.cleanupFolders = folders;
      if (data._summary) {
        this.cleanupSummary = data._summary;
      }
      this.selectedFolder = null;
    } catch (err) {
      toast.show(`원문 정리 목록 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      this.isLoadingMode = false;
    }
  }

  async createFolder(name: string) {
    const clean = name.trim();
    if (!clean) return false;
    try {
      const res = await apiPost<{ message?: string }>('/api/folders', { folder_name: clean });
      toast.show(res.message || `폴더 '${clean}' 생성 완료`, 'success');
      await this.loadTreeSummary();
      return true;
    } catch (err) {
      toast.show(`폴더 생성 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    }
  }

  async renameFolder(oldName: string, newName: string) {
    const clean = newName.trim();
    if (!clean || clean === oldName) return false;
    try {
      const res = await apiPut<{ message?: string }>(`/api/folders/${encodeURIComponent(oldName)}`, {
        new_name: clean,
      });
      toast.show(res.message || '폴더 이름이 변경되었습니다.', 'success');
      if (this.selectedFolder === oldName) this.selectedFolder = clean;
      this.episodeCache = new Map();
      this.episodeIllustrations = new Map();
      await this.loadTreeSummary();
      return true;
    } catch (err) {
      toast.show(`폴더 이름 변경 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    }
  }

  async deleteFolder(
    folderName: string,
    mode: 'empty_only' | 'unclassify' | 'delete_all' = 'empty_only'
  ): Promise<boolean> {
    if (!folderName) return false;
    try {
      const res = await apiDelete<{ message?: string }>(
        `/api/folders/${encodeURIComponent(folderName)}?mode=${encodeURIComponent(mode)}`
      );
      toast.show(res.message || `폴더 '${folderName}'이(가) 삭제되었습니다.`, 'success');

      if (this.selectedFolder === folderName) {
        this.selectedFolder = null;
        this.selectedUrl = null;
        this.selectedIds = new Set();
        this.selectedItemsCache.clear();
      }
      if (this.expandedFolders.has(folderName)) {
        const nextExp = new Set(this.expandedFolders);
        nextExp.delete(folderName);
        this.expandedFolders = nextExp;
      }

      const nextCache = new Map(this.episodeCache);
      const prefix = `${folderName}::`;
      for (const key of nextCache.keys()) {
        if (key.startsWith(prefix)) nextCache.delete(key);
      }
      this.episodeCache = nextCache;
      this.invalidateBookIllustrations(folderName);

      await this.loadTreeSummary();
      void appStore.refreshTelemetry();
      return true;
    } catch (err) {
      toast.show(`폴더 삭제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    }
  }

  async renameEpisodeTitle(url: string, newTitle: string) {
    const clean = newTitle.trim();
    if (!clean) return false;
    try {
      await apiPut('/translations/url_title', { url, title: clean });
      toast.show('회차 제목이 수정되었습니다.', 'success');
      this.mutateEpisodeMeta(url, (ep) => {
        ep.title = clean;
      });
      return true;
    } catch (err) {
      toast.show(`회차 제목 수정 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    }
  }

  async toggleApplyUrl(url: string) {
    const key = normalizeUrlKey(url);
    const nextApply = !this.appliedUrlsSet.has(key);
    const prev = this.appliedUrlsSet;
    const optimistic = new Set(prev);
    if (nextApply) optimistic.add(key);
    else optimistic.delete(key);
    this.appliedUrlsSet = optimistic;

    try {
      await apiPost('/api/urls/apply', { url, apply: nextApply });
      toast.show(nextApply ? '적용됨으로 표시했습니다.' : '적용 표시를 해제했습니다.', 'success');
    } catch (err) {
      this.appliedUrlsSet = prev;
      toast.show(`적용 상태 변경 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  private recordEditHistory(item: EpisodeItem, before: string, after: string) {
    if (before === after) return;
    this.undoStack = [{ item: { ...item }, before, after, ts: Date.now() }, ...this.undoStack].slice(
      0,
      30
    );
    const nextDiff = new Map(this.lastDiffMap);
    nextDiff.set(item.id, { before, after });
    this.lastDiffMap = nextDiff;
  }

  async saveItemTranslation(item: EpisodeItem, newTranslated: string) {
    const before = item.translated || '';
    const payload = {
      url: item.url,
      pid: item.pid,
      original: item.original,
      translated: newTranslated,
      timestamp: item.timestamp || Math.floor(Date.now() / 1000),
      folderName: item.folderName,
      title: item.title,
      toc_sort_order: item.toc_sort_order,
    };
    await apiPost('/translations/upsert', [payload]);
    this.recordEditHistory(item, before, newTranslated);
    this.mutateItem(item.id, (target) => {
      target.translated = newTranslated;
      target.timestamp = payload.timestamp;
    });
    toast.show('저장되었습니다.', 'success');
  }

  async retranslateItem(
    item: EpisodeItem,
    engine: RetranslateEngine = 'gemini'
  ): Promise<string | null> {
    const before = item.translated || '';
    const data = await apiPost<{ translations?: Array<{ id: string; translated: string }> }>('/translate', {
      items: [{ id: String(item.pid || item.id), text: item.original }],
      url: item.url || '',
      is_retranslation: true,
      force_hdtrans: engine === 'hdtrans',
    });
    const nextText = data.translations?.[0]?.translated;
    if (!nextText) {
      throw new Error('재번역 결과를 받지 못했습니다.');
    }
    const payload = {
      url: item.url,
      pid: item.pid,
      original: item.original,
      translated: nextText,
      timestamp: item.timestamp || Math.floor(Date.now() / 1000),
      folderName: item.folderName,
      title: item.title,
      toc_sort_order: item.toc_sort_order,
    };
    await apiPost('/translations/upsert', [payload]);
    this.recordEditHistory(item, before, nextText);
    this.mutateItem(item.id, (target) => {
      target.translated = nextText;
    });
    toast.show(
      engine === 'hdtrans'
        ? 'hdTrans(0 RPD)로 재번역 및 저장되었습니다.'
        : '고성능 모델로 재번역 및 저장되었습니다.',
      'success'
    );
    return nextText;
  }

  async undoLastEdit() {
    const entry = this.undoStack[0];
    if (!entry) return;
    await this.applyUndoEntry(entry, 0);
  }

  async undoItemDiff(itemId: number) {
    const idx = this.undoStack.findIndex((e) => e.item.id === itemId);
    if (idx !== -1) {
      await this.applyUndoEntry(this.undoStack[idx], idx);
      return;
    }
    const diff = this.lastDiffMap.get(itemId);
    const targetItem = this.findItemById(itemId);
    if (!diff || !targetItem) return;
    await this.applyUndoEntry({ item: targetItem, before: diff.before, after: diff.after, ts: Date.now() }, -1);
  }

  private async applyUndoEntry(entry: UndoEntry, stackIndex: number) {
    const { item, before } = entry;
    const payload = {
      url: item.url,
      pid: item.pid,
      original: item.original,
      translated: before,
      timestamp: item.timestamp || Math.floor(Date.now() / 1000),
      folderName: item.folderName,
      title: item.title,
      toc_sort_order: item.toc_sort_order,
    };
    try {
      await apiPost('/translations/upsert', [payload]);
      this.mutateItem(item.id, (target) => {
        target.translated = before;
      });
      if (stackIndex >= 0) {
        this.undoStack = this.undoStack.filter((_, i) => i !== stackIndex);
      }
      const nextDiff = new Map(this.lastDiffMap);
      nextDiff.delete(item.id);
      this.lastDiffMap = nextDiff;
      toast.show('이전 번역으로 되돌렸습니다.', 'info');
    } catch (err) {
      toast.show(`되돌리기 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    }
  }

  applySimilarToActiveEdit(text: string): boolean {
    if (this.activeEditItemId === null) return false;
    this.applySeq += 1;
    this.pendingApplyText = { itemId: this.activeEditItemId, text, seq: this.applySeq };
    return true;
  }

  openNextParagraphEdit(currentItemId: number, orderedItems: EpisodeItem[]) {
    const idx = orderedItems.findIndex((it) => it.id === currentItemId);
    if (idx >= 0 && idx + 1 < orderedItems.length) {
      const next = orderedItems[idx + 1];
      this.activeEditItemId = next.id;
      this.pendingHighlightPid = next.pid;
    } else {
      this.activeEditItemId = null;
      toast.show('이 회차의 마지막 단락입니다.', 'info');
    }
  }

  async deleteItems(ids: number[]) {
    if (ids.length === 0) return;
    await apiPost('/translations/delete', { ids });
    this.removeItemsFromLocal(new Set(ids));
    toast.show(`${ids.length}개의 항목이 삭제되었습니다.`, 'success');
  }

  async excludeItems(ids: number[]) {
    if (ids.length === 0) return;
    await apiPost('/translations/exclude', { ids });
    this.removeItemsFromLocal(new Set(ids));
    toast.show(`${ids.length}개 문장이 영구 제외되었습니다.`, 'success');
    void appStore.refreshTelemetry();
  }

  async whitelistAbnormalItems(ids: number[]) {
    if (ids.length === 0) return;
    const res = await apiPost<{ message?: string }>('/translations/abnormal_whitelist/add', { ids });
    this.removeItemsFromLocal(new Set(ids));
    toast.show(res.message || '이상번역 검사에서 제외되었습니다.', 'success');
    void appStore.refreshTelemetry();
  }

  async moveToCleanup(ids: number[]) {
    if (ids.length === 0) return;
    const res = await apiPost<{ message?: string }>('/translations/move_to_cleanup', { ids });
    this.removeItemsFromLocal(new Set(ids));
    toast.show(res.message || '원문 정리 대기열로 이동했습니다.', 'success');
  }

  async deleteCleanupItems(opts: { ids?: number[]; allQueue?: boolean }) {
    const res = await apiPost<{ message?: string }>('/translations/cleanup_queue/delete', {
      ids: opts.ids,
      all_queue: opts.allQueue ?? false,
    });
    toast.show(res.message || '정리 항목이 삭제되어 휴지통에 보관되었습니다.', 'success');
    this.clearSelection();
    await this.loadCleanupQueue();
    void appStore.refreshTelemetry();
  }

  async moveItemsToFolder(ids: number[], targetFolder: string) {
    if (ids.length === 0 || !targetFolder) return;
    const folderForApi = targetFolder === '__no_folder__' ? null : targetFolder;
    await apiPut('/translations/move', { ids, folder_name: folderForApi });
    toast.show(
      targetFolder === '__no_folder__'
        ? `${ids.length}개 항목이 미분류 보관함으로 이동되었습니다.`
        : `${ids.length}개 항목이 '${targetFolder}' 폴더로 이동되었습니다.`,
      'success'
    );
    this.clearSelection();
    this.episodeCache = new Map();
    await this.loadTreeSummary();
    void appStore.refreshTelemetry();
  }

  async bulkRetranslateSelected(engine: RetranslateEngine = 'gemini') {
    const targets = this.getSelectedItems();
    if (targets.length === 0) return;

    const byUrl = new Map<string, EpisodeItem[]>();
    for (const it of targets) {
      const u = it.url || '';
      const arr = byUrl.get(u);
      if (arr) arr.push(it);
      else byUrl.set(u, [it]);
    }

    const CHUNK = 10;
    let ok = 0;
    let fail = 0;
    for (const [epUrl, group] of byUrl.entries()) {
      for (let i = 0; i < group.length; i += CHUNK) {
        const chunk = group.slice(i, i + CHUNK);
        try {
          const res = await apiPost<{ translations?: Array<{ id: string; translated: string }> }>(
            '/translate',
            {
              items: chunk.map((it) => ({ id: String(it.pid || it.id), text: it.original })),
              url: epUrl,
              is_retranslation: true,
              force_hdtrans: engine === 'hdtrans',
            }
          );
          const list = res.translations || [];
          const upsertPayload = [];
          for (const t of list) {
            const matched = chunk.find((it) => String(it.pid || it.id) === String(t.id));
            if (matched) {
              const before = matched.translated || '';
              upsertPayload.push({
                url: matched.url,
                pid: matched.pid,
                original: matched.original,
                translated: t.translated,
                timestamp: matched.timestamp || Math.floor(Date.now() / 1000),
                folderName: matched.folderName,
                title: matched.title,
                toc_sort_order: matched.toc_sort_order,
              });
              this.recordEditHistory(matched, before, t.translated);
              this.mutateItem(matched.id, (target) => {
                target.translated = t.translated;
              });
              ok++;
            }
          }
          if (upsertPayload.length > 0) {
            await apiPost('/translations/upsert', upsertPayload);
          }
        } catch {
          fail += chunk.length;
        }
      }
    }
    this.clearSelection();
    toast.show(
      `${engine === 'hdtrans' ? 'hdTrans ' : ''}일괄 재번역 완료: ${ok}건 성공${fail > 0 ? `, ${fail}건 실패` : ''}`,
      ok > 0 ? 'success' : 'error'
    );
  }

  toggleSelectId(id: number) {
    const next = new Set(this.selectedIds);
    if (next.has(id)) {
      next.delete(id);
      this.selectedItemsCache.delete(id);
    } else {
      next.add(id);
      const found = this.findItemById(id);
      if (found) this.selectedItemsCache.set(id, found);
    }
    this.selectedIds = next;
  }

  toggleSelectAllCurrent(itemsOverride?: EpisodeItem[]) {
    const items = itemsOverride ?? this.currentEpisodeItems;
    const allSelected = items.length > 0 && items.every((it) => this.selectedIds.has(it.id));
    const next = new Set(this.selectedIds);
    for (const it of items) {
      if (allSelected) {
        next.delete(it.id);
        this.selectedItemsCache.delete(it.id);
      } else {
        next.add(it.id);
        this.selectedItemsCache.set(it.id, it);
      }
    }
    this.selectedIds = next;
  }

  clearSelection() {
    this.selectedIds = new Set();
    this.selectedItemsCache.clear();
  }

  applyFindReplaceLocal(params: {
    findText: string;
    replaceText: string;
    conditionText: string;
    folderScope: string;
    useRegex: boolean;
    caseSensitive: boolean;
    targetIds: number[] | null;
  }) {
    const flags = params.caseSensitive ? 'g' : 'gi';
    const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    let regex: RegExp;
    try {
      regex = new RegExp(params.useRegex ? params.findText : esc(params.findText), flags);
    } catch {
      return;
    }

    const idSet = params.targetIds ? new Set(params.targetIds) : null;
    const checkItem = (it: EpisodeItem) => {
      if (idSet && !idSet.has(it.id)) return;
      if (
        !idSet &&
        params.folderScope !== '__all__' &&
        params.folderScope !== '__selected__' &&
        it.folderName !== params.folderScope
      ) {
        return;
      }
      if (params.conditionText) {
        const ori = params.caseSensitive ? it.original : it.original.toLowerCase();
        const cond = params.caseSensitive ? params.conditionText : params.conditionText.toLowerCase();
        if (!ori.includes(cond)) return;
      }
      if (it.translated) {
        it.translated = it.translated.replace(regex, () => params.replaceText);
      }
    };

    const nextCache = new Map(this.episodeCache);
    for (const [k, items] of nextCache.entries()) {
      const updated = items.map((it) => {
        const clone = { ...it };
        checkItem(clone);
        return clone;
      });
      nextCache.set(k, updated);
    }
    this.episodeCache = nextCache;

    for (const map of [this.abnormalFolders, this.cleanupFolders]) {
      for (const eps of Object.values(map)) {
        for (const ep of eps) {
          if (Array.isArray(ep.items)) {
            ep.items = ep.items.map((it) => {
              const clone = { ...it };
              checkItem(clone);
              return clone;
            });
          }
        }
      }
    }
    if (this.viewMode === 'abnormal') this.abnormalFolders = { ...this.abnormalFolders };
    if (this.viewMode === 'cleanup') this.cleanupFolders = { ...this.cleanupFolders };

    for (const [id, cachedItem] of this.selectedItemsCache.entries()) {
      const clone = { ...cachedItem };
      checkItem(clone);
      this.selectedItemsCache.set(id, clone);
    }
  }

  async openSimilarForKeyword(
    keyword: string,
    folder: string,
    keywords: string[],
    targetItemId: number | null,
    excludeId?: number
  ) {
    this.similarDock = {
      ...this.similarDock,
      open: true,
      loading: true,
      keyword,
      keywords: keywords.length > 0 ? keywords : [keyword],
      folder,
      targetItemId,
    };

    try {
      const params = new URLSearchParams({
        keyword,
        folder,
        limit: '8',
      });
      if (excludeId) params.set('exclude_id', String(excludeId));
      const data = await apiGet<{ examples?: SimilarExample[] }>(
        `/translations/similar_examples?${params.toString()}`
      );
      this.similarDock = {
        ...this.similarDock,
        loading: false,
        examples: data.examples || [],
      };
    } catch {
      this.similarDock = {
        ...this.similarDock,
        loading: false,
        examples: [],
      };
    }
  }

  async jumpToHighlight(bookName: string, url: string, pid: string) {
    this.viewMode = 'all';
    const isCensored = this.censoredSet.has(bookName);
    this.showCensored = isCensored;
    this.pendingHighlightPid = pid;
    if (Object.keys(this.treeFolders).length === 0) {
      await this.loadTreeSummary();
    }
    await this.selectEpisode(bookName, url, false);
  }

  private findItemById(id: number): EpisodeItem | undefined {
    const cur = this.currentEpisodeItems.find((it) => it.id === id);
    if (cur) return cur;
    const cached = this.selectedItemsCache.get(id);
    if (cached) return cached;
    for (const list of this.episodeCache.values()) {
      const hit = list.find((it) => it.id === id);
      if (hit) return hit;
    }
    for (const map of [this.abnormalFolders, this.cleanupFolders]) {
      for (const eps of Object.values(map)) {
        for (const ep of eps) {
          const hit = ep.items?.find((it) => it.id === id);
          if (hit) return hit;
        }
      }
    }
    return undefined;
  }

  private mutateEpisodeMeta(url: string, fn: (ep: EpisodeSummary) => void) {
    for (const map of [this.treeFolders, this.searchFolders]) {
      if (!map) continue;
      for (const eps of Object.values(map)) {
        const target = eps.find((e) => e.url === url);
        if (target) fn(target);
      }
    }
    this.treeFolders = { ...this.treeFolders };
  }

  private mutateItem(id: number, fn: (item: EpisodeItem) => void) {
    const nextCache = new Map(this.episodeCache);
    for (const [k, list] of nextCache.entries()) {
      const idx = list.findIndex((it) => it.id === id);
      if (idx !== -1) {
        const updated = [...list];
        const copy = { ...updated[idx] };
        fn(copy);
        updated[idx] = copy;
        nextCache.set(k, updated);
      }
    }
    this.episodeCache = nextCache;

    const cachedSel = this.selectedItemsCache.get(id);
    if (cachedSel) {
      const copy = { ...cachedSel };
      fn(copy);
      this.selectedItemsCache.set(id, copy);
    }

    for (const map of [this.abnormalFolders, this.cleanupFolders]) {
      for (const eps of Object.values(map)) {
        for (const ep of eps) {
          if (Array.isArray(ep.items)) {
            const it = ep.items.find((row) => row.id === id);
            if (it) fn(it);
          }
        }
      }
    }
    if (this.viewMode === 'abnormal') this.abnormalFolders = { ...this.abnormalFolders };
    if (this.viewMode === 'cleanup') this.cleanupFolders = { ...this.cleanupFolders };
  }

  private removeItemsFromLocal(idSet: Set<number>) {
    const nextSelected = new Set(this.selectedIds);
    for (const id of idSet) {
      nextSelected.delete(id);
      this.selectedItemsCache.delete(id);
    }
    this.selectedIds = nextSelected;

    const nextCache = new Map(this.episodeCache);
    for (const [k, list] of nextCache.entries()) {
      nextCache.set(
        k,
        list.filter((it) => !idSet.has(it.id))
      );
    }
    this.episodeCache = nextCache;

    for (const map of [this.abnormalFolders, this.cleanupFolders]) {
      for (const eps of Object.values(map)) {
        for (const ep of eps) {
          if (Array.isArray(ep.items)) {
            ep.items = ep.items.filter((row) => !idSet.has(row.id));
            ep.item_count = ep.items.length;
          }
        }
      }
    }
    if (this.viewMode === 'abnormal') this.abnormalFolders = { ...this.abnormalFolders };
    if (this.viewMode === 'cleanup') this.cleanupFolders = { ...this.cleanupFolders };
  }
}

export const translationsStore = new TranslationsStore();
