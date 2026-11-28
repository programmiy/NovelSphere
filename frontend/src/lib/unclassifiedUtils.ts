import type { UnclassifiedNovel } from './api';

export type UnclassifiedFilterPreset = 'all' | 'preset' | 'matched';
export type PlatformTone = 'cyan' | 'emerald' | 'amber' | 'purple' | 'blue';

const INVALID_RAW_TITLES = new Set(['ログイン', 'エラー', 'Error', '']);

export function getUnclassifiedRawTitle(novel: UnclassifiedNovel): string {
  const raw = (novel.novel_title || '').trim();
  if (!INVALID_RAW_TITLES.has(raw)) return raw;
  return novel.matched_existing_folder || raw || '제목 미상 소설';
}

export function getUnclassifiedDisplayTitle(novel: UnclassifiedNovel): string {
  if (novel.custom_folder_name && novel.custom_folder_name.trim()) {
    return novel.custom_folder_name.trim();
  }
  return getUnclassifiedRawTitle(novel);
}

export function getPlatformTone(platform: string): PlatformTone {
  const lower = (platform || '').toLowerCase();
  if (lower.includes('kakuyomu')) return 'cyan';
  if (lower.includes('syosetu') || lower.includes('nocturne')) return 'emerald';
  if (lower.includes('novelup')) return 'amber';
  if (lower.includes('alphapolis')) return 'purple';
  return 'blue';
}

export function filterAndSortUnclassifiedNovels(
  novels: UnclassifiedNovel[],
  query: string,
  filterPreset: UnclassifiedFilterPreset = 'all'
): UnclassifiedNovel[] {
  const q = query.trim().toLowerCase();

  const filtered = novels.filter((n) => {
    if (filterPreset === 'preset' && !n.custom_folder_name) return false;
    if (filterPreset === 'matched' && !n.matched_existing_folder) return false;
    if (!q) return true;

    return (
      (n.novel_title && n.novel_title.toLowerCase().includes(q)) ||
      (n.custom_folder_name && n.custom_folder_name.toLowerCase().includes(q)) ||
      (n.matched_existing_folder && n.matched_existing_folder.toLowerCase().includes(q)) ||
      (n.platform && n.platform.toLowerCase().includes(q)) ||
      (n.work_url && n.work_url.toLowerCase().includes(q))
    );
  });

  return [...filtered].sort((a, b) => {
    const aPreset = Boolean(a.custom_folder_name);
    const bPreset = Boolean(b.custom_folder_name);
    if (aPreset !== bPreset) return aPreset ? -1 : 1;
    return (b.total_paragraphs || 0) - (a.total_paragraphs || 0);
  });
}
