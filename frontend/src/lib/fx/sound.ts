export type SoundName = 'click' | 'hover' | 'powerup' | 'success' | 'warning' | 'toggle' | 'pulse';
export type AmbientTrackId = 'none' | 'arcade' | 'drone' | 'rain' | 'library' | 'fireplace';

export const AMBIENT_TRACKS: ReadonlyArray<{ id: AmbientTrackId; label: string; icon: string }> = [
  { id: 'none', label: '배경음: 끄기', icon: 'headphones' },
  { id: 'arcade', label: '사이버 아케이드', icon: 'videogame_asset' },
  { id: 'drone', label: '퀀텀 드론', icon: 'graphic_eq' },
  { id: 'rain', label: '사이버 빗소리', icon: 'water_drop' },
  { id: 'library', label: '나이트 룸', icon: 'nights_stay' },
  { id: 'fireplace', label: '따스한 불꽃', icon: 'local_fire_department' },
];

const AUDIO_PATHS: Record<SoundName | Exclude<AmbientTrackId, 'none'>, string> = {
  click: '/static/audio/cyber_click.mp3',
  hover: '/static/audio/cyber_hover.mp3',
  powerup: '/static/audio/cyber_powerup.mp3',
  success: '/static/audio/cyber_success.mp3',
  warning: '/static/audio/cyber_warning.mp3',
  toggle: '/static/audio/cyber_toggle.mp3',
  pulse: '/static/audio/cyber_notify.mp3',
  arcade: '/static/audio/cyber_arcade_bgm.mp3',
  drone: '/static/audio/cyber_drone.mp3',
  rain: '/static/audio/rain.wav',
  library: '/static/audio/library_ambient.wav',
  fireplace: '/static/audio/fireplace.wav',
};

const SFX_KEY = 'lanovel_cyber_sound';
const AMBIENT_KEY = 'lanovel_cyber_ambient_track';
const SFX_VOL_KEY = 'lanovel_cyber_sfx_vol';
const AMBIENT_VOL_KEY = 'lanovel_cyber_ambient_vol';

class LazyCyberSoundEngine {
  enabled = true;
  sfxVolume = 0.28;
  ambientTrack: AmbientTrackId = 'none';
  ambientVolume = 0.26;
  private pool = new Map<SoundName, HTMLAudioElement[]>();
  private poolIdx = new Map<SoundName, number>();
  private ambientEl: HTMLAudioElement | null = null;
  private unlocked = false;

  constructor() {
    if (typeof window === 'undefined') return;
    try {
      this.enabled = localStorage.getItem(SFX_KEY) !== 'false';
      this.sfxVolume = Number(localStorage.getItem(SFX_VOL_KEY) || '0.28');
      this.ambientVolume = Number(localStorage.getItem(AMBIENT_VOL_KEY) || '0.26');
      const savedTrack = localStorage.getItem(AMBIENT_KEY) as AmbientTrackId | null;
      if (savedTrack && AMBIENT_TRACKS.some((t) => t.id === savedTrack)) {
        this.ambientTrack = savedTrack;
      }
    } catch {
      // ignore
    }

    const unlock = () => {
      if (this.unlocked) return;
      this.unlocked = true;
      if (this.ambientTrack !== 'none') {
        this.startAmbient(this.ambientTrack);
      }
      window.removeEventListener('pointerdown', unlock, { capture: true });
      window.removeEventListener('keydown', unlock, { capture: true });
    };
    window.addEventListener('pointerdown', unlock, { capture: true, passive: true });
    window.addEventListener('keydown', unlock, { capture: true, passive: true });
  }

  play(name: SoundName) {
    if (typeof window === 'undefined' || !this.enabled || this.sfxVolume <= 0) return;
    try {
      let arr = this.pool.get(name);
      if (!arr) {
        arr = Array.from({ length: 3 }, () => {
          const el = new Audio(AUDIO_PATHS[name]);
          el.preload = 'none';
          return el;
        });
        this.pool.set(name, arr);
        this.poolIdx.set(name, 0);
      }
      const idx = this.poolIdx.get(name) ?? 0;
      const el = arr[idx % arr.length];
      this.poolIdx.set(name, (idx + 1) % arr.length);
      el.volume = Math.min(1, Math.max(0, this.sfxVolume));
      el.currentTime = 0;
      void el.play().catch(() => {});
    } catch {
      // ignore audio autoplay rejections
    }
  }

  setEnabled(val: boolean) {
    this.enabled = val;
    try {
      localStorage.setItem(SFX_KEY, val ? 'true' : 'false');
    } catch {}
    if (val) this.play('toggle');
  }

  setSfxVolume(vol: number) {
    this.sfxVolume = Math.min(1, Math.max(0, vol));
    try {
      localStorage.setItem(SFX_VOL_KEY, String(this.sfxVolume));
    } catch {}
  }

  setAmbientVolume(vol: number) {
    this.ambientVolume = Math.min(1, Math.max(0, vol));
    if (this.ambientEl) {
      this.ambientEl.volume = this.ambientVolume;
    }
    try {
      localStorage.setItem(AMBIENT_VOL_KEY, String(this.ambientVolume));
    } catch {}
  }

  startAmbient(track: AmbientTrackId) {
    this.ambientTrack = track;
    try {
      localStorage.setItem(AMBIENT_KEY, track);
    } catch {}
    if (this.ambientEl) {
      this.ambientEl.pause();
      this.ambientEl = null;
    }
    if (typeof window === 'undefined' || track === 'none') return;
    try {
      const el = new Audio(AUDIO_PATHS[track]);
      el.loop = true;
      el.volume = this.ambientVolume;
      this.ambientEl = el;
      void el.play().catch(() => {});
    } catch {
      // ignore
    }
  }

  cycleAmbient(): AmbientTrackId {
    const idx = AMBIENT_TRACKS.findIndex((t) => t.id === this.ambientTrack);
    const next = AMBIENT_TRACKS[(idx + 1) % AMBIENT_TRACKS.length].id;
    this.startAmbient(next);
    return next;
  }
}

export const cyberSound = new LazyCyberSoundEngine();
