import type { RpdEfficiency } from './api';

export const HIGH_DENSITY_JP_THRESHOLD = 34;

export type EfficiencyTone = 'idle' | 'optimal' | 'warn' | 'low';

/**
 * 글자 수를 HUD/카드에 맞게 축약 포맷합니다 (예: 0자, 3,450자, 18.4만자).
 */
export function formatCompactChars(chars: number): string {
  const safe = Number.isFinite(chars) ? Math.max(0, chars) : 0;
  if (safe <= 0) return '0자';
  if (safe >= 10000) {
    return `${Number((safe / 10000).toFixed(1))}만자`;
  }
  return `${Math.round(safe).toLocaleString()}자`;
}

/**
 * RPD 효율 등급에 따른 UI 상태 톤을 반환합니다.
 */
export function getEfficiencyTone(eff: RpdEfficiency | null | undefined): EfficiencyTone {
  if (!eff || eff.eff_pct === null || eff.total_calls <= 0) return 'idle';
  if (eff.eff_pct >= 80) return 'optimal';
  if (eff.eff_pct >= 55) return 'warn';
  return 'low';
}

/**
 * 문단당 평균 글자 수 및 고밀도 서술(원문 34자+/단락) 여부를 산출합니다.
 */
export function getDensityMeta(
  krChars: number,
  jpChars: number,
  paragraphs: number
): { avgKr: number; avgJp: number; isHighDensity: boolean } {
  const p = Math.max(0, paragraphs);
  if (p <= 0) {
    return { avgKr: 0, avgJp: 0, isHighDensity: false };
  }
  const avgKr = Number((Math.max(0, krChars) / p).toFixed(1));
  const avgJp = Number((Math.max(0, jpChars) / p).toFixed(1));
  return {
    avgKr,
    avgJp,
    isHighDensity: avgJp >= HIGH_DENSITY_JP_THRESHOLD,
  };
}
