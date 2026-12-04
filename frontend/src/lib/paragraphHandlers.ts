import type { EpisodeItem } from './api';

export type RetranslateEngine = 'gemini' | 'hdtrans';

export interface ParagraphRowHandlers {
  isSelected: (id: number) => boolean;
  onToggleSelect: (id: number) => void;
  onSave: (item: EpisodeItem, nextText: string) => Promise<void>;
  onRetranslate: (item: EpisodeItem, engine?: RetranslateEngine) => Promise<string | null>;
  onDelete: (ids: number[]) => Promise<void>;
  onExclude: (ids: number[]) => Promise<void>;
  showAbnormalActions?: boolean;
}
