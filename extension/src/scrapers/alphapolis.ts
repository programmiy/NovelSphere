// alphapolis.ts: 알파폴리스(alphapolis.co.jp) DOM 스크래퍼
import type { PlatformScraper, TocEpisodeItem } from './base.ts';

interface AlphapolisEpisodeEntry {
  episodeNo?: number | string;
  url?: string;
  mainTitle?: string;
  title?: string;
}

interface AlphapolisChapterEntry {
  episodes?: AlphapolisEpisodeEntry[];
  extraEpisode?: {
    extraEpisodeNo?: number | string;
    url?: string;
    title?: string;
  } | null;
}

interface AlphapolisCoverData {
  content?: {
    id?: number | string;
    title?: string;
    url?: string;
  };
  chapterEpisodes?: AlphapolisChapterEntry[];
  currentEpisode?: {
    episodeNo?: number | string;
    isExtraEpisode?: boolean;
  };
}

interface AlphapolisBookmarkData {
  contentTitle?: string;
  episodeTitle?: string;
  episodeId?: number | string;
}

const SITE_TITLE_SUFFIX_REGEX = /\s*\|\s*(小説投稿サイトのアルファポリス|アルファポリス).*$/i;
const GENRE_PART_REGEX = /(小説|エッセイ|ノンフィクション|詩・童話|その他)$/;

function toAbsoluteAlphapolisUrl(rawUrl: string): string {
  const clean = rawUrl.split('#')[0].trim();
  if (!clean) return '';
  if (clean.startsWith('http://') || clean.startsWith('https://')) {
    return clean;
  }
  return `https://www.alphapolis.co.jp${clean.startsWith('/') ? '' : '/'}${clean}`;
}

function createSyntheticAnchor(url: string): HTMLAnchorElement | null {
  const absUrl = toAbsoluteAlphapolisUrl(url);
  if (!absUrl) return null;
  if (typeof document !== 'undefined' && typeof document.createElement === 'function') {
    const anchor = document.createElement('a');
    anchor.href = absUrl;
    return anchor;
  }
  return { href: absUrl } as HTMLAnchorElement;
}

function parseJsonScript<T>(el: Element | null | undefined): T | null {
  if (!el || !el.textContent) return null;
  try {
    return JSON.parse(el.textContent) as T;
  } catch {
    return null;
  }
}

export class AlphapolisScraper implements PlatformScraper {
  readonly name = 'alphapolis';

  matches(_url: string, host: string): boolean {
    return host.includes('alphapolis.co.jp');
  }

  private parseAppCoverData(rootDoc: Document | Element = document): AlphapolisCoverData | null {
    if (!rootDoc || typeof rootDoc.querySelector !== 'function') return null;
    return parseJsonScript<AlphapolisCoverData>(rootDoc.querySelector('#app-cover-data'));
  }

  private parseBookmarkData(rootDoc: Document | Element = document): AlphapolisBookmarkData | null {
    if (!rootDoc || typeof rootDoc.querySelector !== 'function') return null;
    return parseJsonScript<AlphapolisBookmarkData>(
      rootDoc.querySelector('.app-episode-bookmark script[type="application/json"]')
    );
  }

  private flattenEpisodes(coverData: AlphapolisCoverData | null): Array<{ episodeNo: string; url: string; title: string; isExtra: boolean }> {
    if (!coverData || !Array.isArray(coverData.chapterEpisodes)) return [];
    const list: Array<{ episodeNo: string; url: string; title: string; isExtra: boolean }> = [];
    for (const ch of coverData.chapterEpisodes) {
      if (Array.isArray(ch.episodes)) {
        for (const ep of ch.episodes) {
          if (!ep || !ep.url) continue;
          list.push({
            episodeNo: ep.episodeNo !== undefined && ep.episodeNo !== null ? String(ep.episodeNo) : '',
            url: toAbsoluteAlphapolisUrl(ep.url),
            title: (ep.mainTitle || ep.title || '제목 없음').trim(),
            isExtra: false,
          });
        }
      }
      if (ch.extraEpisode && ch.extraEpisode.url) {
        list.push({
          episodeNo:
            ch.extraEpisode.extraEpisodeNo !== undefined && ch.extraEpisode.extraEpisodeNo !== null
              ? String(ch.extraEpisode.extraEpisodeNo)
              : '',
          url: toAbsoluteAlphapolisUrl(ch.extraEpisode.url),
          title: (ch.extraEpisode.title || '번외편').trim(),
          isExtra: true,
        });
      }
    }
    return list;
  }

  detectNovelTitle(): string | null {
    if (typeof document !== 'undefined') {
      const titleSelectors = [
        '.p-novel-episode__title a',
        'h1.p-novel-episode__title',
        'h1.p-content-info__title',
        '.p-sidebar-content-info__title',
        '.p-viewer-table-of-contents__title',
        '.title a',
        '.novel-title',
        'h1.title',
        '.title',
      ];
      for (const sel of titleSelectors) {
        const el = document.querySelector<HTMLElement>(sel);
        if (el && !el.classList.contains('p-novel-episode__episode-title') && el.textContent && el.textContent.trim()) {
          return el.textContent.trim();
        }
      }

      const coverData = this.parseAppCoverData(document);
      if (coverData?.content?.title && coverData.content.title.trim()) {
        return coverData.content.title.trim();
      }

      const bookmarkData = this.parseBookmarkData(document);
      if (bookmarkData?.contentTitle && bookmarkData.contentTitle.trim()) {
        return bookmarkData.contentTitle.trim();
      }

      if (document.title) {
        const cleanedTitle = document.title.replace(SITE_TITLE_SUFFIX_REGEX, '').trim();
        const pipeParts = cleanedTitle
          .split(/\s*\|\s*/)
          .map((p) => p.trim())
          .filter(Boolean);
        if (pipeParts.length >= 2) {
          const isEpisode = typeof window !== 'undefined' && window.location?.pathname?.includes('/episode/');
          if (isEpisode) {
            return pipeParts[1];
          }
          // 마지막 파트가 장르명이면 첫 번째 파트가 소설 제목
          if (GENRE_PART_REGEX.test(pipeParts[pipeParts.length - 1])) {
            return pipeParts[0];
          }
          return pipeParts[pipeParts.length - 1];
        }
        if (pipeParts.length === 1) {
          return pipeParts[0];
        }

        const slashParts = cleanedTitle.split(/\s*[\/|-]\s*/).map((p) => p.trim()).filter(Boolean);
        if (slashParts.length > 1) {
          return slashParts[slashParts.length - 1];
        }
      }
    }
    return null;
  }

  extractEpisodeTitle(): string {
    if (typeof document !== 'undefined') {
      const epSelectors = [
        'h2.p-novel-episode__episode-title',
        '.p-novel-episode__episode-title',
        '.episode-title',
        'h2.title',
        '.novel-sub-title',
        '.sub-title',
      ];
      for (const sel of epSelectors) {
        const epEl = document.querySelector<HTMLElement>(sel);
        if (epEl && !epEl.closest('a') && epEl.textContent && epEl.textContent.trim()) {
          return epEl.textContent.trim();
        }
      }

      const bookmarkData = this.parseBookmarkData(document);
      if (bookmarkData?.episodeTitle && bookmarkData.episodeTitle.trim()) {
        return bookmarkData.episodeTitle.trim();
      }

      if (document.title) {
        const pipeParts = document.title
          .replace(SITE_TITLE_SUFFIX_REGEX, '')
          .split(/\s*\|\s*/)
          .map((p) => p.trim())
          .filter(Boolean);
        if (pipeParts.length > 0) {
          return pipeParts[0];
        }
        const parts = document.title.split(/\s*[\/|-]\s*/);
        if (parts.length > 0 && parts[0].trim()) {
          return parts[0].trim();
        }
      }
    }
    return '';
  }

  getWorkKey(url: string): string | null {
    const fullMatch = url.match(/\/novel\/(\d+)\/(\d+)/);
    if (fullMatch) {
      return `alphapolis_${fullMatch[1]}_${fullMatch[2]}`;
    }
    const fallbackMatch = url.match(/\/novel\/(\d+)/);
    return fallbackMatch ? `alphapolis_${fallbackMatch[1]}` : null;
  }

  isTocPage(_url: string, path: string): boolean {
    if (
      path.includes('/episode/') ||
      (typeof document !== 'undefined' &&
        document.querySelector('#novelBoby, #novelBody, .novel-body, #TextBody, .p-novel-episode__body'))
    ) {
      return false;
    }
    return (
      /\/novel\/\d+\/\d+\/?$/.test(path) ||
      (typeof document !== 'undefined' &&
        !!document.querySelector('.p-table-of-contents, #app-cover-episode, .content-statuses, .episode-list, .episodes'))
    );
  }

  async prepareContent(): Promise<void> {
    if (typeof document === 'undefined') return;
    const bodyEl = document.querySelector<HTMLElement>('#novelBoby, #novelBody, .novel-body, .p-novel-episode__text');
    if (!bodyEl || bodyEl.dataset.lanovelPreprocessed) return;
    if (bodyEl.querySelectorAll('p[id]').length > 0) return;

    // 알파폴리스는 초기 HTML의 #novelBody가 비어 있고, AJAX(/novel/episode_body)로 비동기 주입됨
    if ((bodyEl.textContent || '').trim().length === 0 && typeof window !== 'undefined') {
      const maxAttempts = 80; // 100ms * 80 = 최대 8초 대기
      for (let i = 0; i < maxAttempts; i++) {
        const hasLoadingMarker = document.getElementById('LoadingEpisode') !== null;
        const hasBodyHtml = (bodyEl.innerHTML || '').trim().length > 0;
        const hasBodyText = (bodyEl.textContent || '').trim().length > 0;
        if (hasBodyText && !hasLoadingMarker) {
          break;
        }
        if (!hasLoadingMarker && hasBodyHtml) {
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
    }

    if ((bodyEl.innerHTML || '').trim().length === 0) {
      return;
    }

    const existingPs = bodyEl.querySelectorAll('p');
    if (existingPs.length > 1) {
      existingPs.forEach((p, idx) => {
        if (!p.id) p.id = `L${idx + 1}`;
      });
      bodyEl.dataset.lanovelPreprocessed = 'true';
      return;
    }

    const rawHtml = bodyEl.innerHTML;
    const lines = /<br\s*\/?>/i.test(rawHtml) ? rawHtml.split(/<br\s*\/?>/i) : rawHtml.split(/\r?\n/);
    if (lines.length === 0) return;
    if (lines.length === 1 && !lines[0].replace(/<[^>]*>/g, '').trim()) return;

    bodyEl.innerHTML = '';
    lines.forEach((line, index) => {
      const p = document.createElement('p');
      p.id = `L${index + 1}`;
      const trimmed = line.replace(/<[^>]*>/g, '').trim();
      if (!trimmed) {
        p.className = 'blank';
        p.innerHTML = '<br>';
      } else {
        p.innerHTML = line.trim();
      }
      bodyEl.appendChild(p);
    });
    bodyEl.dataset.lanovelPreprocessed = 'true';
  }

  private findAdjacentEpisodeFromJson(direction: 'prev' | 'next'): HTMLAnchorElement | null {
    if (typeof document === 'undefined') return null;
    const coverData = this.parseAppCoverData(document);
    const episodes = this.flattenEpisodes(coverData);
    if (!episodes.length) return null;

    let currentIdx = -1;
    const curEp = coverData?.currentEpisode;
    if (curEp && curEp.episodeNo !== undefined && curEp.episodeNo !== null) {
      const curNo = String(curEp.episodeNo);
      const isExtra = !!curEp.isExtraEpisode;
      currentIdx = episodes.findIndex((ep) => ep.episodeNo === curNo && ep.isExtra === isExtra);
      if (currentIdx === -1) {
        currentIdx = episodes.findIndex((ep) => ep.episodeNo === curNo);
      }
    }

    if (currentIdx === -1 && typeof window !== 'undefined' && window.location?.pathname) {
      const m = window.location.pathname.match(/\/episode\/(\d+)/);
      if (m) {
        currentIdx = episodes.findIndex((ep) => ep.episodeNo === m[1] || ep.url.includes(`/episode/${m[1]}`));
      }
    }

    if (currentIdx === -1) return null;
    const targetIdx = direction === 'next' ? currentIdx + 1 : currentIdx - 1;
    if (targetIdx < 0 || targetIdx >= episodes.length) return null;
    return createSyntheticAnchor(episodes[targetIdx].url);
  }

  findNextEpisodeLink(): HTMLAnchorElement | null {
    if (typeof document === 'undefined') return null;
    const direct =
      document.querySelector<HTMLAnchorElement>('a.p-novel-episode__navigation-button--next') ||
      document.querySelector<HTMLAnchorElement>('.next a') ||
      document.querySelector<HTMLAnchorElement>('a.btn-next') ||
      document.querySelector<HTMLAnchorElement>('.navigation .next a') ||
      document.querySelector<HTMLAnchorElement>('a[rel="next"]');
    if (direct && direct.href) return direct;

    const navLinks = Array.from(document.querySelectorAll<HTMLAnchorElement>('.p-novel-episode__navigation a'));
    const navMatch = navLinks.find((a) => {
      const txt = (a.textContent || '').trim();
      return (txt.includes('次の話') || txt.includes('次へ')) && !!a.href;
    });
    if (navMatch) return navMatch;

    return this.findAdjacentEpisodeFromJson('next');
  }

  findPrevEpisodeLink(): HTMLAnchorElement | null {
    if (typeof document === 'undefined') return null;
    const direct =
      document.querySelector<HTMLAnchorElement>('a.p-novel-episode__navigation-button--prev') ||
      document.querySelector<HTMLAnchorElement>('.prev a') ||
      document.querySelector<HTMLAnchorElement>('a.btn-prev') ||
      document.querySelector<HTMLAnchorElement>('.navigation .prev a') ||
      document.querySelector<HTMLAnchorElement>('a[rel="prev"]');
    if (direct && direct.href) return direct;

    const navLinks = Array.from(document.querySelectorAll<HTMLAnchorElement>('.p-novel-episode__navigation a'));
    const navMatch = navLinks.find((a) => {
      const txt = (a.textContent || '').trim();
      return (txt.includes('前の話') || txt.includes('前へ')) && !!a.href;
    });
    if (navMatch) return navMatch;

    return this.findAdjacentEpisodeFromJson('prev');
  }

  findTocLink(): HTMLAnchorElement | null {
    if (typeof document === 'undefined') return null;
    const directSelectors = [
      'h1.p-novel-episode__title a',
      'a.p-novel-episode__navigation-button--cover',
      '.p-viewer-table-of-contents__header a[href*="/novel/"]',
      '.header-novel-title a',
    ];
    for (const sel of directSelectors) {
      const el = document.querySelector<HTMLAnchorElement>(sel);
      if (el && el.href) return el;
    }

    const candidates = Array.from(document.querySelectorAll<HTMLAnchorElement>('a[href*="/novel/"]'));
    const exactNovelLink = candidates.find((a) => {
      const rawHref = (a.getAttribute('href') || a.href || '').split('?')[0].split('#')[0];
      return /\/novel\/\d+\/\d+\/?$/.test(rawHref) && !!a.href;
    });
    if (exactNovelLink) return exactNovelLink;

    const coverData = this.parseAppCoverData(document);
    if (coverData?.content?.url) {
      return createSyntheticAnchor(coverData.content.url);
    }

    if (typeof window !== 'undefined' && window.location?.pathname) {
      const pathMatch = window.location.pathname.match(/\/novel\/(\d+\/\d+)/);
      if (pathMatch) {
        return createSyntheticAnchor(`/novel/${pathMatch[1]}`);
      }
    }
    return null;
  }

  getTocEpisodes(rootDoc: Document | Element = document): TocEpisodeItem[] {
    if (!rootDoc || typeof rootDoc.querySelectorAll !== 'function') return [];

    const domElements = Array.from(
      rootDoc.querySelectorAll<HTMLAnchorElement>(
        'a.p-table-of-contents__episode-link, a.p-viewer-table-of-contents__episode-link, .episode a, .episode-list a, .episodes a, a[href*="/episode/"]'
      )
    );
    const elementMap = new Map<string, HTMLAnchorElement>();
    for (const el of domElements) {
      const rawHref = el.getAttribute('href') || el.href || '';
      const cleanHref = rawHref.split('#')[0].split('?')[0];
      const epMatch = cleanHref.match(/\/episode\/(\d+)/);
      if (epMatch && !elementMap.has(epMatch[1])) {
        elementMap.set(epMatch[1], el);
      }
    }

    // 1순위: #app-cover-data JSON 기반 전체 목차 추출 (아코디언/지연 마운트 대응)
    const coverData = this.parseAppCoverData(rootDoc);
    const jsonEpisodes = this.flattenEpisodes(coverData);
    if (jsonEpisodes.length > 0) {
      return jsonEpisodes.map((ep) => ({
        element: ep.episodeNo ? elementMap.get(ep.episodeNo) : undefined,
        url: ep.url,
        title: ep.title,
      }));
    }

    // 2순위: DOM 기반 폴백
    return domElements
      .filter((el) => {
        const rawHref = el.getAttribute('href') || el.href || '';
        return rawHref.includes('/episode/');
      })
      .map((el) => {
        const rawHref = el.getAttribute('href') || el.href || '';
        const titleEl = el.querySelector<HTMLElement>(
          '.p-table-of-contents__episode-title, .p-viewer-table-of-contents__episode-title, .title'
        );
        const titleText = titleEl && titleEl.textContent ? titleEl.textContent.trim() : (el.textContent || '').trim();
        return {
          element: el,
          url: toAbsoluteAlphapolisUrl(rawHref),
          title: titleText || '제목 없음',
        };
      });
  }
}
