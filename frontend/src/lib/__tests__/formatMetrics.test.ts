import { describe, expect, it } from 'vitest';
import type { RpdEfficiency } from '../../lib/api';
import { formatCompactChars, getDensityMeta, getEfficiencyTone } from '../formatMetrics';

const makeEff = (overrides: Partial<RpdEfficiency> = {}): RpdEfficiency => ({
  total_calls: 10,
  ok_calls: 10,
  error_calls: 0,
  char_target: 1840,
  char_hard_limit: 2000,
  para_target: 60,
  para_hard_limit: 75,
  avg_jp_per_para: 28,
  avg_kr_per_para: 33,
  density_label: '균형 서술',
  eff_pct: 85,
  raw_eff_pct: 85,
  char_eff_pct: 85,
  raw_char_eff_pct: 85,
  para_eff_pct: 60,
  raw_para_eff_pct: 60,
  jp_chars_per_call: 1564,
  kr_chars_per_call: 1840,
  paras_per_call: 36,
  dominant_axis: 'chars',
  dominant_axis_label: '글자',
  grade: 'optimal',
  pure_eff_pct: 85,
  pure_raw_eff_pct: 85,
  pure_char_eff_pct: 85,
  pure_para_eff_pct: 60,
  pure_jp_chars_per_call: 1564,
  pure_kr_chars_per_call: 1840,
  pure_paras_per_call: 36,
  error_loss_pct: 0,
  remaining_rpd: 490,
  est_remaining_jp_chars_pace: 766360,
  est_remaining_kr_chars_pace: 901600,
  est_remaining_jp_chars_max: 901600,
  est_remaining_kr_chars_max: 1045856,
  est_remaining_jp_chars_hard_max: 980000,
  ...overrides,
});

describe('formatMetrics', () => {
  it('formats character counts compactly across zero, under-10k, and 10k+ thresholds', () => {
    expect(formatCompactChars(0)).toBe('0자');
    expect(formatCompactChars(-50)).toBe('0자');
    expect(formatCompactChars(9999)).toBe('9,999자');
    expect(formatCompactChars(10000)).toBe('1만자');
    expect(formatCompactChars(184320)).toBe('18.4만자');
  });

  it('derives efficiency tone from total calls and eff_pct boundaries', () => {
    expect(getEfficiencyTone(null)).toBe('idle');
    expect(getEfficiencyTone(makeEff({ total_calls: 0, eff_pct: null }))).toBe('idle');
    expect(getEfficiencyTone(makeEff({ eff_pct: 80 }))).toBe('optimal');
    expect(getEfficiencyTone(makeEff({ eff_pct: 79.9 }))).toBe('warn');
    expect(getEfficiencyTone(makeEff({ eff_pct: 55 }))).toBe('warn');
    expect(getEfficiencyTone(makeEff({ eff_pct: 54.9 }))).toBe('low');
  });

  it('computes paragraph density averages and high-density threshold (>= 34 JP chars/para)', () => {
    expect(getDensityMeta(0, 0, 0)).toEqual({ avgKr: 0, avgJp: 0, isHighDensity: false });
    expect(getDensityMeta(4000, 3400, 100)).toEqual({ avgKr: 40, avgJp: 34, isHighDensity: true });
    expect(getDensityMeta(3500, 3390, 100)).toEqual({ avgKr: 35, avgJp: 33.9, isHighDensity: false });
  });
});
