import {
  apiGet,
  apiPost,
  apiPut,
  type EpisodeItem,
  type UnclassifiedEpisode,
  type UnclassifiedNovel,
  type UnclassifiedResponse,
} from '../lib/api';
import {
  filterAndSortUnclassifiedNovels,
  type UnclassifiedFilterPreset,
} from '../lib/unclassifiedUtils';
import type { RetranslateEngine } from '../lib/paragraphHandlers';
import { toast } from '../lib/toast.svelte';
import { appStore } from './app.svelte';
import { translationsStore } from './translations.svelte';

const LAST_WORK_KEY = 'lanovel:last-unclassified-work-id';

class UnclassifiedStore {
  novels = $state<UnclassifiedNovel[]>([]);
  totalParagraphs = $state(0);
  totalKrChars = $state(0);
  totalJpChars = $state(0);

  searchQuery = $state('');
  filterPreset = $state<UnclassifiedFilterPreset>('all');
  episodeSearch = $state('');

  selectedWorkId = $state<string | null>(null);
  selectedEpisodeUrl = $state<string | null>(null);
  episodeParagraphs = $state<Map<string, EpisodeItem[]>>(new Map());
  selectedIds = $state<Set<number>>(new Set());

  loading = $state(false);
  loadingEpUrl = $state<string | null>(null);
  episodeError = $state<string | null>(null);
  busy = $state(false);

  presetCount = $derived(this.novels.filter((n) => Boolean(n.custom_folder_name)).length);
  matchedCount = $derived(this.novels.filter((n) => Boolean(n.matched_existing_folder)).length);

  filteredNovels = $derived.by(() =>
    filterAndSortUnclassifiedNovels(this.novels, this.searchQuery, this.filterPreset)
  );

  selectedNovel = $derived.by<UnclassifiedNovel | null>(
    () => this.novels.find((n) => n.work_id === this.selectedWorkId) ?? null
  );

  filteredEpisodes = $derived.by<UnclassifiedEpisode[]>(() => {
    const eps = this.selectedNovel?.episodes ?? [];
    const q = this.episodeSearch.trim().toLowerCase();
    if (!q) return eps;
    return eps.filter(
      (ep) =>
        (ep.title || '').toLowerCase().includes(q) || ep.url.toLowerCase().includes(q)
    );
  });

  selectedEpisode = $derived.by<UnclassifiedEpisode | null>(() => {
    if (!this.selectedNovel || !this.selectedEpisodeUrl) return null;
    return this.selectedNovel.episodes.find((e) => e.url === this.selectedEpisodeUrl) ?? null;
  });

  currentItems = $derived.by<EpisodeItem[]>(() => {
    if (!this.selectedEpisodeUrl) return [];
    return this.episodeParagraphs.get(this.selectedEpisodeUrl) ?? [];
  });

  async loadNovels(opts: { clearCache?: boolean } = {}) {
    if (opts.clearCache) {
      this.episodeParagraphs = new Map();
      this.selectedIds = new Set();
    }
    this.loading = true;
    try {
      const res = await apiGet<UnclassifiedResponse>(`/api/unclassified_novels?t=${Date.now()}`);
      this.novels = res.novels || [];
      this.totalParagraphs = res.total_unclassified_paragraphs || 0;
      this.totalKrChars =
        res.total_unclassified_kr_chars ??
        this.novels.reduce((sum, n) => sum + (n.total_kr_chars || 0), 0);
      this.totalJpChars =
        res.total_unclassified_jp_chars ??
        this.novels.reduce((sum, n) => sum + (n.total_jp_chars || 0), 0);
      appStore.unclassifiedCount = res.total_unclassified_novels ?? this.novels.length;
      void appStore.refreshSummaryLight();

      const stillExists =
        this.selectedWorkId && this.novels.some((n) => n.work_id === this.selectedWorkId);
      if (stillExists) {
        const refreshed = this.novels.find((n) => n.work_id === this.selectedWorkId)!;
        const epStillExists =
          this.selectedEpisodeUrl &&
          refreshed.episodes.some((ep) => ep.url === this.selectedEpisodeUrl);
        if (epStillExists && this.selectedEpisodeUrl) {
          await this.selectEpisode(this.selectedEpisodeUrl, Boolean(opts.clearCache));
        } else if (refreshed.episodes.length > 0) {
          await this.selectEpisode(refreshed.episodes[0].url, Boolean(opts.clearCache));
        } else {
          this.selectedEpisodeUrl = null;
        }
        return;
      }

      let savedId: string | null = null;
      try {
        savedId = localStorage.getItem(LAST_WORK_KEY);
      } catch {
        // ignore
      }
      const sorted = filterAndSortUnclassifiedNovels(this.novels, '', 'all');
      const target =
        (savedId ? sorted.find((n) => n.work_id === savedId) : null) ?? sorted[0] ?? null;

      if (target) {
        await this.selectNovel(target.work_id);
      } else {
        this.selectedWorkId = null;
        this.selectedEpisodeUrl = null;
      }
    } catch (err) {
      toast.show(
        `미분류 목록 조회 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
    } finally {
      this.loading = false;
    }
  }

  async selectNovel(workId: string) {
    this.selectedWorkId = workId;
    this.episodeSearch = '';
    this.selectedIds = new Set();
    this.episodeError = null;
    try {
      localStorage.setItem(LAST_WORK_KEY, workId);
    } catch {
      // ignore
    }

    const novel = this.novels.find((n) => n.work_id === workId);
    if (novel && novel.episodes.length > 0) {
      await this.selectEpisode(novel.episodes[0].url, false);
    } else {
      this.selectedEpisodeUrl = null;
    }
  }

  async selectEpisode(url: string, forceReload = false) {
    this.selectedEpisodeUrl = url;
    this.episodeError = null;
    this.selectedIds = new Set();

    if (!forceReload && this.episodeParagraphs.has(url)) {
      return;
    }

    this.loadingEpUrl = url;
    try {
      const res = await apiGet<{ items?: EpisodeItem[] }>(
        `/api/unclassified_novels/paragraphs?url=${encodeURIComponent(url)}`
      );
      const next = new Map(this.episodeParagraphs);
      next.set(url, Array.isArray(res.items) ? res.items : []);
      this.episodeParagraphs = next;
    } catch (err) {
      this.episodeError = err instanceof Error ? err.message : String(err);
    } finally {
      if (this.loadingEpUrl === url) this.loadingEpUrl = null;
    }
  }

  async renameNovel(workId: string, newTitle: string): Promise<boolean> {
    const clean = newTitle.trim();
    if (!clean) return false;
    this.busy = true;
    try {
      const res = await apiPost<{ novel_title: string }>('/api/unclassified_novels/rename', {
        work_id: workId,
        new_title: clean,
      });
      this.novels = this.novels.map((n) =>
        n.work_id === workId ? { ...n, novel_title: res.novel_title } : n
      );
      toast.show('원제가 수정되었습니다.', 'success');
      return true;
    } catch (err) {
      toast.show(
        `제목 수정 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
      return false;
    } finally {
      this.busy = false;
    }
  }

  async saveCustomFolderName(
    workId: string,
    workUrl: string,
    customName: string
  ): Promise<boolean> {
    const val = customName.trim();
    this.busy = true;
    try {
      const res = await apiPost<{ custom_folder_name: string | null; message?: string }>(
        '/api/unclassified_novels/save_custom_folder',
        {
          work_id: workId,
          custom_folder_name: val,
          work_url: workUrl,
        }
      );
      this.novels = this.novels.map((n) =>
        n.work_id === workId ? { ...n, custom_folder_name: res.custom_folder_name } : n
      );
      toast.show(res.message || '예약 저장 상태가 업데이트되었습니다.', 'success');
      return true;
    } catch (err) {
      toast.show(
        `예약 저장 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
      return false;
    } finally {
      this.busy = false;
    }
  }

  async assignFolder(workId: string, workUrl: string, targetFolder: string): Promise<boolean> {
    const clean = targetFolder.trim();
    if (!clean) return false;
    this.busy = true;
    try {
      const res = await apiPost<{ message?: string }>('/api/unclassified_novels/assign_folder', {
        work_id: workId,
        target_folder: clean,
        work_url: workUrl,
      });
      toast.show(res.message || '폴더 귀속이 완료되었습니다.', 'success');
      this.selectedWorkId = null;
      this.selectedEpisodeUrl = null;
      await Promise.all([
        this.loadNovels({ clearCache: true }),
        translationsStore.loadTreeSummary(),
        appStore.refreshTelemetry(),
      ]);
      return true;
    } catch (err) {
      toast.show(
        `폴더 귀속 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
      return false;
    } finally {
      this.busy = false;
    }
  }

  async deleteNovel(workId: string, workUrl: string): Promise<boolean> {
    this.busy = true;
    try {
      const res = await apiPost<{ message?: string }>('/api/unclassified_novels/delete', {
        work_id: workId,
        work_url: workUrl,
      });
      toast.show(res.message || '미분류 소설이 삭제되었습니다.', 'success');
      this.selectedWorkId = null;
      this.selectedEpisodeUrl = null;
      await Promise.all([this.loadNovels({ clearCache: true }), appStore.refreshTelemetry()]);
      return true;
    } catch (err) {
      toast.show(`삭제 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
      return false;
    } finally {
      this.busy = false;
    }
  }

  async renameEpisodeTitle(url: string, newTitle: string): Promise<boolean> {
    const clean = newTitle.trim();
    if (!clean) return false;
    try {
      await apiPut('/translations/url_title', { url, title: clean });
      this.novels = this.novels.map((n) => ({
        ...n,
        episodes: n.episodes.map((ep) => (ep.url === url ? { ...ep, title: clean } : ep)),
      }));
      const cached = this.episodeParagraphs.get(url);
      if (cached) {
        const nextMap = new Map(this.episodeParagraphs);
        nextMap.set(
          url,
          cached.map((it) => ({ ...it, title: clean }))
        );
        this.episodeParagraphs = nextMap;
      }
      toast.show('회차 제목이 수정되었습니다.', 'success');
      return true;
    } catch (err) {
      toast.show(
        `회차 제목 수정 실패: ${err instanceof Error ? err.message : String(err)}`,
        'error'
      );
      return false;
    }
  }

  async saveParagraph(item: EpisodeItem, newTranslated: string) {
    const payload = {
      url: item.url,
      pid: item.pid,
      original: item.original,
      translated: newTranslated,
      timestamp: item.timestamp || Math.floor(Date.now() / 1000),
      folderName: item.folderName || null,
      title: item.title,
      toc_sort_order: item.toc_sort_order,
    };
    await apiPost('/translations/upsert', [payload]);
    this.mutateParagraph(item.id, (target) => {
      target.translated = newTranslated;
      target.timestamp = payload.timestamp;
    });
    toast.show('저장되었습니다.', 'success');
  }

  async retranslateParagraph(
    item: EpisodeItem,
    engine: RetranslateEngine = 'gemini'
  ): Promise<string | null> {
    const data = await apiPost<{ translations?: Array<{ id: string; translated: string }> }>(
      '/translate',
      {
        items: [{ id: String(item.pid || item.id), text: item.original }],
        url: item.url || '',
        is_retranslation: true,
        force_hdtrans: engine === 'hdtrans',
      }
    );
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
      folderName: item.folderName || null,
      title: item.title,
      toc_sort_order: item.toc_sort_order,
    };
    await apiPost('/translations/upsert', [payload]);
    this.mutateParagraph(item.id, (target) => {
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

  async deleteParagraphs(ids: number[]) {
    if (ids.length === 0) return;
    await apiPost('/translations/delete', { ids });
    await this.removeParagraphsLocal(new Set(ids));
    toast.show(`${ids.length}개의 항목이 삭제되었습니다.`, 'success');
  }

  async excludeParagraphs(ids: number[]) {
    if (ids.length === 0) return;
    await apiPost('/translations/exclude', { ids });
    await this.removeParagraphsLocal(new Set(ids));
    toast.show(`${ids.length}개 문장이 영구 제외되었습니다.`, 'success');
  }

  async moveParagraphsToFolder(ids: number[], targetFolder: string) {
    if (ids.length === 0 || !targetFolder) return;
    const folderForApi = targetFolder === '__no_folder__' ? null : targetFolder;
    await apiPut('/translations/move', { ids, folder_name: folderForApi });
    await this.removeParagraphsLocal(new Set(ids));
    toast.show(`${ids.length}개 항목이 '${targetFolder}' 폴더로 이동되었습니다.`, 'success');
    void translationsStore.loadTreeSummary();
  }

  async bulkRetranslateSelected(engine: RetranslateEngine = 'gemini') {
    const idSet = this.selectedIds;
    const targets = this.currentItems.filter((it) => idSet.has(it.id));
    if (targets.length === 0) return;

    const CHUNK = 10;
    let ok = 0;
    let fail = 0;
    for (let i = 0; i < targets.length; i += CHUNK) {
      const chunk = targets.slice(i, i + CHUNK);
      try {
        const res = await apiPost<{ translations?: Array<{ id: string; translated: string }> }>(
          '/translate',
          {
            items: chunk.map((it) => ({ id: String(it.pid || it.id), text: it.original })),
            url: chunk[0].url || '',
            is_retranslation: true,
            force_hdtrans: engine === 'hdtrans',
          }
        );
        const list = res.translations || [];
        const upsertPayload = [];
        for (const t of list) {
          const matched = chunk.find((it) => String(it.pid || it.id) === String(t.id));
          if (matched) {
            upsertPayload.push({
              url: matched.url,
              pid: matched.pid,
              original: matched.original,
              translated: t.translated,
              timestamp: matched.timestamp || Math.floor(Date.now() / 1000),
              folderName: matched.folderName || null,
              title: matched.title,
              toc_sort_order: matched.toc_sort_order,
            });
            this.mutateParagraph(matched.id, (target) => {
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
    this.selectedIds = new Set();
    toast.show(
      `${engine === 'hdtrans' ? 'hdTrans ' : ''}일괄 재번역 완료: ${ok}건 성공${fail > 0 ? `, ${fail}건 실패` : ''}`,
      ok > 0 ? 'success' : 'error'
    );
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
    if (params.folderScope !== '__all__' && params.folderScope !== '__selected__') {
      return;
    }
    const flags = params.caseSensitive ? 'g' : 'gi';
    const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    let regex: RegExp;
    try {
      regex = new RegExp(params.useRegex ? params.findText : esc(params.findText), flags);
    } catch {
      return;
    }

    const idSet = params.targetIds ? new Set(params.targetIds) : null;
    const nextMap = new Map(this.episodeParagraphs);
    for (const [url, list] of nextMap.entries()) {
      const updated = list.map((it) => {
        if (idSet && !idSet.has(it.id)) return it;
        if (params.conditionText) {
          const ori = params.caseSensitive ? it.original || '' : (it.original || '').toLowerCase();
          const cond = params.caseSensitive ? params.conditionText : params.conditionText.toLowerCase();
          if (!ori.includes(cond)) return it;
        }
        if (!it.translated) return it;
        const nextTrans = it.translated.replace(regex, () => params.replaceText);
        if (nextTrans === it.translated) return it;
        return { ...it, translated: nextTrans };
      });
      nextMap.set(url, updated);
    }
    this.episodeParagraphs = nextMap;
  }

  toggleSelectId(id: number) {
    const next = new Set(this.selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    this.selectedIds = next;
  }

  toggleSelectAllCurrent() {
    const items = this.currentItems;
    const allSelected = items.length > 0 && items.every((it) => this.selectedIds.has(it.id));
    const next = new Set(this.selectedIds);
    for (const it of items) {
      if (allSelected) next.delete(it.id);
      else next.add(it.id);
    }
    this.selectedIds = next;
  }

  clearSelection() {
    this.selectedIds = new Set();
  }

  private mutateParagraph(id: number, fn: (item: EpisodeItem) => void) {
    let targetUrl: string | null = null;
    let krDelta = 0;
    let jpDelta = 0;

    const nextMap = new Map(this.episodeParagraphs);
    for (const [url, list] of nextMap.entries()) {
      const idx = list.findIndex((it) => it.id === id);
      if (idx !== -1) {
        const updated = [...list];
        const prev = updated[idx];
        const copy = { ...prev };
        fn(copy);
        krDelta = (copy.translated?.length ?? 0) - (prev.translated?.length ?? 0);
        jpDelta = (copy.original?.length ?? 0) - (prev.original?.length ?? 0);
        targetUrl = url;
        updated[idx] = copy;
        nextMap.set(url, updated);
        break;
      }
    }
    this.episodeParagraphs = nextMap;

    if (targetUrl && (krDelta !== 0 || jpDelta !== 0)) {
      this.totalKrChars = Math.max(0, this.totalKrChars + krDelta);
      this.totalJpChars = Math.max(0, this.totalJpChars + jpDelta);
      this.novels = this.novels.map((n) => {
        if (!n.episodes.some((ep) => ep.url === targetUrl)) return n;
        const eps = n.episodes.map((ep) => {
          if (ep.url !== targetUrl) return ep;
          const nextKr = Math.max(0, (ep.kr_chars ?? 0) + krDelta);
          const nextJp = Math.max(0, (ep.jp_chars ?? 0) + jpDelta);
          const pCnt = Math.max(1, ep.paragraph_count);
          const avgJp = Number((nextJp / pCnt).toFixed(1));
          return {
            ...ep,
            kr_chars: nextKr,
            jp_chars: nextJp,
            avg_kr_chars_per_para: Number((nextKr / pCnt).toFixed(1)),
            avg_jp_chars_per_para: avgJp,
            is_high_density: avgJp >= 34,
          };
        });
        const nextTotalKr = Math.max(0, (n.total_kr_chars ?? 0) + krDelta);
        const nextTotalJp = Math.max(0, (n.total_jp_chars ?? 0) + jpDelta);
        const wCnt = Math.max(1, n.total_paragraphs);
        const workAvgJp = Number((nextTotalJp / wCnt).toFixed(1));
        return {
          ...n,
          episodes: eps,
          total_kr_chars: nextTotalKr,
          total_jp_chars: nextTotalJp,
          avg_kr_chars_per_para: Number((nextTotalKr / wCnt).toFixed(1)),
          avg_jp_chars_per_para: workAvgJp,
          is_high_density: workAvgJp >= 34,
        };
      });
    }
  }

  private async removeParagraphsLocal(idSet: Set<number>) {
    const nextSel = new Set(this.selectedIds);
    for (const id of idSet) nextSel.delete(id);
    this.selectedIds = nextSel;

    const removedPerUrl = new Map<string, number>();
    const removedKrPerUrl = new Map<string, number>();
    const removedJpPerUrl = new Map<string, number>();
    const nextMap = new Map(this.episodeParagraphs);
    for (const [url, list] of nextMap.entries()) {
      const removedItems = list.filter((it) => idSet.has(it.id));
      if (removedItems.length > 0) {
        const filtered = list.filter((it) => !idSet.has(it.id));
        removedPerUrl.set(url, removedItems.length);
        removedKrPerUrl.set(
          url,
          removedItems.reduce((sum, it) => sum + (it.translated?.length ?? 0), 0)
        );
        removedJpPerUrl.set(
          url,
          removedItems.reduce((sum, it) => sum + (it.original?.length ?? 0), 0)
        );
        nextMap.set(url, filtered);
      }
    }
    this.episodeParagraphs = nextMap;

    let totalRemoved = 0;
    let totalRemovedKr = 0;
    let totalRemovedJp = 0;
    for (const diff of removedPerUrl.values()) totalRemoved += diff;
    for (const diff of removedKrPerUrl.values()) totalRemovedKr += diff;
    for (const diff of removedJpPerUrl.values()) totalRemovedJp += diff;
    if (totalRemoved > 0) {
      this.totalParagraphs = Math.max(0, this.totalParagraphs - totalRemoved);
    }
    if (totalRemovedKr > 0) {
      this.totalKrChars = Math.max(0, this.totalKrChars - totalRemovedKr);
    }
    if (totalRemovedJp > 0) {
      this.totalJpChars = Math.max(0, this.totalJpChars - totalRemovedJp);
    }

    let selectedNovelEmpty = false;
    let nextEpToLoad: string | null = null;

    this.novels = this.novels
      .map((n) => {
        let novelDelta = 0;
        let novelKrDelta = 0;
        let novelJpDelta = 0;
        const eps = n.episodes
          .map((ep) => {
            const delta = removedPerUrl.get(ep.url) || 0;
            const krDelta = removedKrPerUrl.get(ep.url) || 0;
            const jpDelta = removedJpPerUrl.get(ep.url) || 0;
            novelDelta += delta;
            novelKrDelta += krDelta;
            novelJpDelta += jpDelta;
            if (delta <= 0) return ep;
            const nextPara = Math.max(0, ep.paragraph_count - delta);
            const nextKr = Math.max(0, (ep.kr_chars ?? 0) - krDelta);
            const nextJp = Math.max(0, (ep.jp_chars ?? 0) - jpDelta);
            const avgJp = nextPara > 0 ? Number((nextJp / nextPara).toFixed(1)) : 0;
            return {
              ...ep,
              paragraph_count: nextPara,
              kr_chars: nextKr,
              jp_chars: nextJp,
              avg_kr_chars_per_para: nextPara > 0 ? Number((nextKr / nextPara).toFixed(1)) : 0,
              avg_jp_chars_per_para: avgJp,
              is_high_density: nextPara > 0 && avgJp >= 34,
            };
          })
          .filter((ep) => ep.paragraph_count > 0);
        const totalParas = Math.max(0, n.total_paragraphs - novelDelta);
        const totalKr = Math.max(0, (n.total_kr_chars ?? 0) - novelKrDelta);
        const totalJp = Math.max(0, (n.total_jp_chars ?? 0) - novelJpDelta);
        const workAvgJp = totalParas > 0 ? Number((totalJp / totalParas).toFixed(1)) : 0;
        if (n.work_id === this.selectedWorkId) {
          if (totalParas === 0) {
            selectedNovelEmpty = true;
          } else if (this.selectedEpisodeUrl && !eps.some((e) => e.url === this.selectedEpisodeUrl)) {
            nextEpToLoad = eps[0]?.url ?? null;
          }
        }
        return {
          ...n,
          episodes: eps,
          total_episodes: eps.length,
          total_paragraphs: totalParas,
          total_kr_chars: totalKr,
          total_jp_chars: totalJp,
          avg_kr_chars_per_para: totalParas > 0 ? Number((totalKr / totalParas).toFixed(1)) : 0,
          avg_jp_chars_per_para: workAvgJp,
          is_high_density: totalParas > 0 && workAvgJp >= 34,
        };
      })
      .filter((n) => n.total_paragraphs > 0);

    appStore.unclassifiedCount = this.novels.length;
    void appStore.refreshSummaryLight();

    if (selectedNovelEmpty) {
      this.selectedWorkId = null;
      this.selectedEpisodeUrl = null;
      await this.loadNovels({ clearCache: true });
    } else if (nextEpToLoad) {
      await this.selectEpisode(nextEpToLoad, false);
    }
  }
}

export const unclassifiedStore = new UnclassifiedStore();
