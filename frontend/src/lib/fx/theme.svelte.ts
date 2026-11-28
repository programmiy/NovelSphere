/**
 * Dark mode & FX level store following Modern Web Guidance (`dark-mode-toggle`):
 * - Uses `<meta name="color-scheme">` (`light dark` | `dark` | `light`) as CSS source of truth
 * - 2-state toggle removes the stored override when matching current OS scheme
 * - Syncs across tabs via `window` `storage` event without stripping stored value on `matchMedia` change
 */
export type ColorSchemePreference = 'system' | 'dark' | 'light';
export type FxLevel = 'full' | 'balanced' | 'minimal';

const SCHEME_KEY = 'lanovel_v2_color_scheme';
const LEGACY_DARK_KEY = 'lanovel_dark_mode';
const FX_KEY = 'lanovel_v2_fx_level';

function readStoredScheme(): ColorSchemePreference {
  if (typeof window === 'undefined') return 'system';
  try {
    const val = localStorage.getItem(SCHEME_KEY);
    if (val === 'dark' || val === 'light') return val;
    if (val === null && localStorage.getItem(LEGACY_DARK_KEY) === 'true') return 'dark';
  } catch {
    // ignore storage errors
  }
  return 'system';
}

function readStoredFx(): FxLevel {
  if (typeof window === 'undefined') return 'balanced';
  try {
    const val = localStorage.getItem(FX_KEY);
    if (val === 'full' || val === 'balanced' || val === 'minimal') return val;
  } catch {
    // ignore
  }
  return 'balanced';
}

export function getSystemScheme(): 'dark' | 'light' {
  if (typeof window === 'undefined' || !window.matchMedia) return 'dark';
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyMetaColorScheme(pref: ColorSchemePreference) {
  if (typeof document === 'undefined') return;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) {
    meta.setAttribute('content', pref === 'system' ? 'light dark' : pref);
  }
}

export function computeNextTwoStateScheme(
  currentRendered: 'dark' | 'light',
  systemScheme: 'dark' | 'light'
): ColorSchemePreference {
  const target: 'dark' | 'light' = currentRendered === 'dark' ? 'light' : 'dark';
  return target === systemScheme ? 'system' : target;
}

class ThemeStore {
  preference = $state<ColorSchemePreference>(readStoredScheme());
  systemScheme = $state<'dark' | 'light'>(getSystemScheme());
  fxLevel = $state<FxLevel>(readStoredFx());

  resolvedScheme = $derived<'dark' | 'light'>(
    this.preference === 'system' ? this.systemScheme : this.preference
  );

  constructor() {
    if (typeof window !== 'undefined') {
      applyMetaColorScheme(this.preference);

      const mql = window.matchMedia('(prefers-color-scheme: dark)');
      mql.addEventListener('change', (e) => {
        // Never remove stored override when OS changes to match it
        this.systemScheme = e.matches ? 'dark' : 'light';
      });

      window.addEventListener('storage', (e) => {
        if (e.key === SCHEME_KEY) {
          this.preference = e.newValue === 'dark' || e.newValue === 'light' ? e.newValue : 'system';
          applyMetaColorScheme(this.preference);
        } else if (e.key === FX_KEY) {
          if (e.newValue === 'full' || e.newValue === 'balanced' || e.newValue === 'minimal') {
            this.fxLevel = e.newValue;
          }
        }
      });
    }
  }

  toggleScheme() {
    const next = computeNextTwoStateScheme(this.resolvedScheme, this.systemScheme);
    this.setScheme(next);
  }

  setScheme(next: ColorSchemePreference) {
    this.preference = next;
    applyMetaColorScheme(next);
    try {
      if (next === 'system') {
        localStorage.removeItem(SCHEME_KEY);
      } else {
        localStorage.setItem(SCHEME_KEY, next);
      }
      localStorage.setItem(LEGACY_DARK_KEY, this.resolvedScheme === 'dark' ? 'true' : 'false');
    } catch {
      // ignore
    }
  }

  cycleFxLevel() {
    const order: FxLevel[] = ['full', 'balanced', 'minimal'];
    const next = order[(order.indexOf(this.fxLevel) + 1) % order.length];
    this.setFxLevel(next);
  }

  setFxLevel(level: FxLevel) {
    this.fxLevel = level;
    try {
      localStorage.setItem(FX_KEY, level);
    } catch {
      // ignore
    }
  }
}

export const theme = new ThemeStore();
