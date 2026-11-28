export type V2Route =
  | 'translations'
  | 'analytics'
  | 'unclassified'
  | 'restore'
  | 'highlights';

const PATH_TO_ROUTE: Record<string, V2Route> = {
  '/v2': 'translations',
  '/v2/': 'translations',
  '/v2/translations': 'translations',
  '/v2/analytics': 'analytics',
  '/v2/unclassified': 'unclassified',
  '/v2/restore': 'restore',
  '/v2/highlights': 'highlights',
};

const ROUTE_TO_PATH: Record<V2Route, string> = {
  translations: '/v2/translations',
  analytics: '/v2/analytics',
  unclassified: '/v2/unclassified',
  restore: '/v2/restore',
  highlights: '/v2/highlights',
};

function resolveInitialRoute(): V2Route {
  if (typeof window === 'undefined') return 'translations';
  const pathname = window.location.pathname.replace(/\/+$/, '') || '/v2';
  return PATH_TO_ROUTE[pathname] ?? 'translations';
}

class V2Router {
  current = $state<V2Route>(resolveInitialRoute());

  constructor() {
    if (typeof window !== 'undefined') {
      window.addEventListener('popstate', () => {
        this.current = resolveInitialRoute();
      });
    }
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
