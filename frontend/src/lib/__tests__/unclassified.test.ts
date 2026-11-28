import { describe, expect, it } from 'vitest';
import type { UnclassifiedNovel } from '../../lib/api';
import {
  filterAndSortUnclassifiedNovels,
  getPlatformTone,
  getUnclassifiedDisplayTitle,
  getUnclassifiedRawTitle,
} from '../unclassifiedUtils';

const makeNovel = (overrides: Partial<UnclassifiedNovel>): UnclassifiedNovel => ({
  work_id: 'w1',
  platform: 'Kakuyomu',
  work_url: 'https://kakuyomu.jp/works/1',
  novel_title: '테스트 소설',
  custom_folder_name: null,
  matched_existing_folder: null,
  total_episodes: 3,
  total_paragraphs: 30,
  episodes: [],
  ...overrides,
});

describe('unclassifiedUtils', () => {
  it('places preset novels above non-preset novels and sorts by paragraphs descending', () => {
    const list = [
      makeNovel({ work_id: 'a', total_paragraphs: 200 }),
      makeNovel({ work_id: 'b', custom_folder_name: '예약폴더', total_paragraphs: 10 }),
      makeNovel({ work_id: 'c', custom_folder_name: '예약폴더2', total_paragraphs: 50 }),
    ];
    const sorted = filterAndSortUnclassifiedNovels(list, '', 'all');
    expect(sorted.map((n) => n.work_id)).toEqual(['c', 'b', 'a']);
  });

  it('filters by preset, matched, url, and custom_folder_name', () => {
    const list = [
      makeNovel({ work_id: 'a', custom_folder_name: '모험기', work_url: 'https://kakuyomu.jp/works/99' }),
      makeNovel({ work_id: 'b', matched_existing_folder: '기존소설' }),
    ];
    expect(filterAndSortUnclassifiedNovels(list, '모험기', 'all').map((n) => n.work_id)).toEqual(['a']);
    expect(filterAndSortUnclassifiedNovels(list, 'works/99', 'all').map((n) => n.work_id)).toEqual(['a']);
    expect(filterAndSortUnclassifiedNovels(list, '', 'matched').map((n) => n.work_id)).toEqual(['b']);
  });

  it('falls back from invalid raw titles and prefers custom_folder_name', () => {
    const loginNovel = makeNovel({
      novel_title: 'ログイン',
      matched_existing_folder: '정상폴더',
    });
    expect(getUnclassifiedRawTitle(loginNovel)).toBe('정상폴더');
    expect(getUnclassifiedDisplayTitle({ ...loginNovel, custom_folder_name: '직접예약' })).toBe('직접예약');
  });

  it('maps platforms to expected cyber badge tones', () => {
    expect(getPlatformTone('Kakuyomu')).toBe('cyan');
    expect(getPlatformTone('Syosetu')).toBe('emerald');
    expect(getPlatformTone('NovelUp+')).toBe('amber');
    expect(getPlatformTone('Alphapolis')).toBe('purple');
  });
});
