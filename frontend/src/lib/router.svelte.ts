export type V2Route =
  | 'translations'
  | 'analytics'
  | 'unclassified'
  | 'restore'
  | 'highlights'
  | 'integrity';

export interface InitialDeeplink {
  openStats: 'translation' | 'decisions' | null;
  folder: string | null;
  search: string | null;
  restoreTab: 'notifications' | 'trash' | 'whitelist' | 'excluded' | null;
}

const PATH_TO_ROUTE: Record<string, V2Route> = {
  '/v2': 'translations',
  '/v2/': 'translations',
  '/v2/translations': 'translations',
  '/v2/analytics': 'analytics',
  '/v2/unclassified': 'unclassified',
  '/v2/restore': 'restore',
  '/v2/highlights': 'highlights',
  '/v2/integrity': 'integrity',
};

const ROUTE_TO_PATH: Record<V2Route, string> = {
  translations: '/v2/translations',
  analytics: '/v2/analytics',
  unclassified: '/v2/unclassified',
  restore: '/v2/restore',
  highlights: '/v2/highlights',
  integrity: '/v2/integrity',
};

function parseSearchParams(): { routeOverride: V2Route | null; deeplink: InitialDeeplink } {
  const empty: InitialDeeplink = {
    openStats: null,
    folder: null,
    search: null,
    restoreTab: null,
  };
  if (typeof window === 'undefined') {
    return { routeOverride: null, deeplink: empty };
  }

  const params = new URLSearchParams(window.location.search);
  const openStatsRaw = params.get('open_stats');
  const tabRaw = params.get('tab');
  const restoreTabRaw = params.get('restore_tab');
  const folder = params.get('folder')?.trim() || null;
  const search = params.get('search')?.trim() || null;

  let openStats: 'translation' | 'decisions' | null = null;
  let routeOverride: V2Route | null = null;

  if (openStatsRaw) {
    openStats = openStatsRaw === 'decisions' ? 'decisions' : 'translation';
    routeOverride = 'analytics';
  } else if (
    tabRaw === 'translations' ||
    tabRaw === 'analytics' ||
    tabRaw === 'unclassified' ||
    tabRaw === 'restore' ||
    tabRaw === 'highlights' ||
    tabRaw === 'integrity'
  ) {
    routeOverride = tabRaw;
  }

  let restoreTab: InitialDeeplink['restoreTab'] = null;
  if (
    restoreTabRaw === 'notifications' ||
    restoreTabRaw === 'trash' ||
    restoreTabRaw === 'whitelist' ||
    restoreTabRaw === 'excluded'
  ) {
    restoreTab = restoreTabRaw;
  }

  return {
    routeOverride,
    deeplink: {
      openStats,
      folder,
      search,
      restoreTab,
    },
  };
}

function resolveInitialRoute(): V2Route {
  if (typeof window === 'undefined') return 'translations';
  const { routeOverride } = parseSearchParams();
  if (routeOverride) return routeOverride;
  const pathname = window.location.pathname.replace(/\/+$/, '') || '/v2';
  return PATH_TO_ROUTE[pathname] ?? 'translations';
}

class V2Router {
  current = $state<V2Route>(resolveInitialRoute());
  private initialDeeplink: InitialDeeplink | null = parseSearchParams().deeplink;

  constructor() {
    if (typeof window !== 'undefined') {
      window.addEventListener('popstate', () => {
        const pathname = window.location.pathname.replace(/\/+$/, '') || '/v2';
        this.current = PATH_TO_ROUTE[pathname] ?? 'translations';
      });
    }
  }

  consumeInitialDeeplink(): InitialDeeplink {
    const val = this.initialDeeplink ?? {
      openStats: null,
      folder: null,
      search: null,
      restoreTab: null,
    };
    this.initialDeeplink = null;
    return val;
  }

  navigate(route: V2Route) {
    if (this.current === route) return;
    this.current = route;
    if (typeof window !== 'undefined') {
      const target = ROUTE_TO_PATH[route];
      if (window.location.pathname !== target) {
        window.history.pushState({ route }, '', target);
      }
    }
  }
}

export const router = new V2Router();
