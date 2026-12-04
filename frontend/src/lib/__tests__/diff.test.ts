import { describe, expect, it } from 'vitest';
import { computeInlineDiff } from '../diff';

describe('computeInlineDiff', () => {
  it('returns single equal segment for identical strings', () => {
    expect(computeInlineDiff('같은 문장입니다.', '같은 문장입니다.')).toEqual([
      { type: 'equal', text: '같은 문장입니다.' },
    ]);
    expect(computeInlineDiff('', '')).toEqual([]);
  });

  it('handles empty before or after strings', () => {
    expect(computeInlineDiff('', '새 번역')).toEqual([{ type: 'add', text: '새 번역' }]);
    expect(computeInlineDiff('기존 번역', '')).toEqual([{ type: 'del', text: '기존 번역' }]);
  });

  it('computes token-level inline diff for partial modifications', () => {
    const segs = computeInlineDiff('그는 마법 검을 뽑았다.', '그는 성스러운 검을 뽑았다.');
    const reconstructedBefore = segs
      .filter((s) => s.type !== 'add')
      .map((s) => s.text)
      .join('');
    const reconstructedAfter = segs
      .filter((s) => s.type !== 'del')
      .map((s) => s.text)
      .join('');

    expect(reconstructedBefore).toBe('그는 마법 검을 뽑았다.');
    expect(reconstructedAfter).toBe('그는 성스러운 검을 뽑았다.');
    expect(segs.some((s) => s.type === 'del' && s.text.includes('마법'))).toBe(true);
    expect(segs.some((s) => s.type === 'add' && s.text.includes('성스러운'))).toBe(true);
  });

  it('safely handles long texts exceeding MAX_LCS_TOKENS without hanging', () => {
    const a = Array.from({ length: 300 }, (_, i) => `단어${i}`).join(' ');
    const b = Array.from({ length: 300 }, (_, i) => (i === 150 ? '변경됨' : `단어${i}`)).join(' ');
    const segs = computeInlineDiff(a, b);
    const reconstructedAfter = segs
      .filter((s) => s.type !== 'del')
      .map((s) => s.text)
      .join('');
    expect(reconstructedAfter).toBe(b);
  });
});
