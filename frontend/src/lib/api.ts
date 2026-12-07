export interface BookActivityMeta {
  folderName?: string;
  last_read_timestamp?: number | null;
  last_read_pid?: string | null;
  last_read_chapter_title?: string | null;
  is_completed?: number;
  is_visible?: number;
  is_bookmarked?: number;
  notes?: string | null;
  summary?: string | null;
  summary_source_url?: string | null;
  watch_updates?: number;
  auto_enqueue?: number;
  overview_url?: string | null;
  last_checked_at?: number | null;
  remote_episode_count?: number | null;
  new_episodes_count?: number;
  missing_episodes_count?: number;
  revised_episodes_count?: number;
  takedown_alert?: number;
  [key: string]: unknown;
}

export interface FolderInfo {
  name: string;
  pinned: boolean;
  tags: Array<{ id: number; name: string }>;
  activity: BookActivityMeta | null;
  chapter_count: number;
  is_visible: number;
  is_reviewed: boolean;
  is_censored: boolean;
}

export interface EpisodeSummary {
  url: string;
  title: string;
  item_count: number;
  toc_sort_order: number | null;
  min_id: number;
  items: EpisodeItem[] | null;
}

export interface EpisodeItem {
  id: number;
  url: string;
  pid: string;
  original: string;
  translated: string;
  timestamp: number;
  folderName: string | null;
  title: string | null;
  toc_sort_order: number | null;
  is_queued_for_cleanup?: boolean;
  category?: 'partial_untranslated' | 'other_language' | 'verbatim_or_empty' | 'paraphrased_jp' | 'paraphrased_zh' | 'moved';
  category_label?: string;
  untranslated_keywords?: string[];
}

export interface TreeSummaryResponse {
  folders: Record<string, EpisodeSummary[]>;
  _applied_urls: string[];
  stats: {
    total_books: number;
    total_episodes: number;
    total_count: number;
    total_length: number;
  } | null;
  search_active: boolean;
  search_query: string;
}

export interface RpdEfficiency {
  total_calls: number;
  ok_calls: number;
  error_calls: number;
  char_target: number;
  char_hard_limit: number;
  para_target: number;
  para_hard_limit: number;
  avg_jp_per_para: number;
  avg_kr_per_para: number;
  density_label: string;
  eff_pct: number | null;
  raw_eff_pct: number | null;
  char_eff_pct: number | null;
  raw_char_eff_pct: number | null;
  para_eff_pct: number | null;
  raw_para_eff_pct: number | null;
  jp_chars_per_call: number;
  kr_chars_per_call: number;
  paras_per_call: number;
  dominant_axis: 'none' | 'balanced' | 'chars' | 'paragraphs';
  dominant_axis_label: string;
  grade: 'idle' | 'optimal' | 'warn' | 'low';
  pure_eff_pct: number | null;
  pure_raw_eff_pct: number | null;
  pure_char_eff_pct: number | null;
  pure_para_eff_pct: number | null;
  pure_jp_chars_per_call: number;
  pure_kr_chars_per_call: number;
  pure_paras_per_call: number;
  error_loss_pct: number;
  remaining_rpd: number | null;
  est_remaining_jp_chars_pace: number | null;
  est_remaining_kr_chars_pace: number | null;
  est_remaining_jp_chars_max: number | null;
  est_remaining_kr_chars_max: number | null;
  est_remaining_jp_chars_hard_max: number | null;
}

export interface NotificationsSummary {
  status: string;
  is_active: boolean;
  book_title: string | null;
  current_episode_title: string | null;
  current_sentence: number;
  total_sentences: number;
  percentage: number;
  quota_percentage: number;
  episode_count: number;
  status_text: string;
  review_pending_count: number;
  api_errors: { total: number; by_type: Record<string, number>; summary_text: string };
  api_calls_today: number;
  ok_calls_today?: number;
  error_calls_today?: number;
  error_503_calls_today?: number;
  error_429_calls_today?: number;
  api_quota_limit: number;
  remaining_rpd?: number;
  quota_reset_hour: number;
  quota_window_start_ts: number;
  today_translations_count: number;
  today_episodes_count: number;
  today_kr_chars?: number;
  today_jp_chars?: number;
  rpd_efficiency?: RpdEfficiency | null;
  today_start_ts: number;
  current_rpm: number;
  updated_at: number;
}

export interface AbnormalResponse {
  _applied_urls?: string[];
  _category_counts?: { total: number; partial_untranslated: number; other_language: number };
  [folderName: string]: EpisodeSummary[] | string[] | { total: number; partial_untranslated: number; other_language: number } | undefined;
}

export interface CleanupQueueResponse {
  _summary?: { total: number; verbatim_count: number; paraphrased_count: number; moved_count: number };
  [folderName: string]: EpisodeSummary[] | { total: number; verbatim_count: number; paraphrased_count: number; moved_count: number } | undefined;
}

export interface CleanupNotificationItem {
  id: number;
  batch_id: string;
  novel_title: string | null;
  episode_title: string | null;
  url: string;
  deleted_count: number;
  is_dismissed: boolean;
  created_at: number;
  dismissed_at: number | null;
}

export interface TrashItem {
  id: number;
  original_translation_id: number;
  url: string;
  pid: string;
  original: string;
  translated: string | null;
  timestamp: number;
  folderName: string | null;
  title: string | null;
  reason_category: string;
  deleted_at: number;
  cleanup_batch_id: string;
}

export interface WhitelistItem {
  id: number;
  translation_id: number;
  url: string;
  pid: string;
  original?: string;
  translated?: string | null;
  folderName?: string | null;
  title?: string | null;
  created_at: number;
}

export interface HighlightItem {
  id: number;
  book_name: string;
  chapter_title: string;
  url: string;
  pid: string;
  original: string;
  translated: string;
  is_resolved: number;
  created_at: number;
}

export interface UnclassifiedEpisode {
  url: string;
  title: string;
  paragraph_count: number;
  kr_chars?: number;
  jp_chars?: number;
  avg_kr_chars_per_para?: number;
  avg_jp_chars_per_para?: number;
  is_high_density?: boolean;
  min_id: number;
}

export interface UnclassifiedNovel {
  work_id: string;
  platform: string;
  work_url: string;
  novel_title: string;
  custom_folder_name: string | null;
  matched_existing_folder: string | null;
  total_episodes: number;
  total_paragraphs: number;
  total_kr_chars?: number;
  total_jp_chars?: number;
  avg_kr_chars_per_para?: number;
  avg_jp_chars_per_para?: number;
  is_high_density?: boolean;
  episodes: UnclassifiedEpisode[];
}

export interface UnclassifiedResponse {
  total_unclassified_paragraphs: number;
  total_unclassified_kr_chars?: number;
  total_unclassified_jp_chars?: number;
  total_unclassified_novels: number;
  novels: UnclassifiedNovel[];
}

export interface AppVersionInfo {
  version: string;
  base_version: string;
  build_number: number;
  has_apk: boolean;
  file_size: number;
  file_name: string;
  download_url: string;
  release_notes: string;
  updated_at: number;
}

export interface SimilarExample {
  id: number;
  folderName: string | null;
  title: string | null;
  url: string;
  pid: string | null;
  original: string;
  translated: string;
}

export interface DailyTrendItem {
  date: string;
  count: number;
  kr_chars: number;
  jp_chars?: number;
  episodes: number;
  avg_chars_per_ep?: number;
  api_calls?: number | null;
  api_ok_calls?: number | null;
  api_error_calls?: number | null;
  cum_count: number;
  cum_chars: number;
  cum_episodes: number;
  cum_api_calls?: number | null;
  ma7_count?: number;
  ma7_chars?: number;
  ma7_episodes?: number;
  ma7_api_calls?: number | null;
}

export interface AnalyticsResponse {
  status: string;
  scope: string;
  summary: {
    total_books: number;
    total_episodes: number;
    total_paragraphs: number;
    total_kr_chars: number;
    total_jp_chars: number;
    today_episodes: number;
    today_paragraphs: number;
    today_kr_chars: number;
    avg_chars_per_paragraph: number;
    avg_paragraphs_per_episode: number;
    avg_chars_per_episode: number;
    expansion_ratio: number;
    quota_reset_hour: number;
    reset_note: string;
  };
  activity: {
    today_episodes: number;
    today_paragraphs: number;
    today_kr_chars: number;
    daily_avg_count: number;
    daily_avg_chars: number;
    daily_avg_episodes: number;
    peak_count: number;
    peak_date: string;
    peak_episodes_count: number;
    peak_episodes_date: string;
    streak_days: number;
    last_7d_count: number;
    last_7d_chars: number;
    last_7d_episodes: number;
    daily_trends: DailyTrendItem[];
    hourly_distribution: Array<{ hour: number; count: number; chars: number; episodes: number; pct: number; is_reset_start?: boolean }>;
    peak_hour: number;
    peak_hour_count: number;
    dow_distribution: Array<{ dow: number; name: string; short_name: string; count: number; chars: number; episodes: number; pct: number }>;
    peak_dow: string;
    peak_dow_count: number;
    weekday_pct: number;
    weekend_pct: number;
  };
  efficiency: Record<string, any>;
  performance: Record<string, any>;
  quality: {
    health_score: number;
    normal_rate: number;
    empty_count: number;
    empty_rate: number;
    abnormal_rate: number;
    applied_rate: number;
    length_distribution: Array<{ tier: number; label: string; count: number; pct: number; desc: string }>;
    abnormal_total_count: number;
    whitelist_count: number;
    trash_total_count: number;
    pending_folder_count: number;
    cleansing_glossary_match_pct?: number;
    special_char_optimization_pct?: number;
    ruby_tag_cleansing_pct?: number;
    consistency_score?: number;
  };
  novels: Array<{
    rank: number;
    name: string;
    episode_count: number;
    paragraph_count: number;
    total_chars: number;
    avg_paragraphs_per_ep: number;
    share_pct: number;
    density_badge: string;
    scale_tier: string;
  }>;
  novels_meta: {
    top5_share_pct: number;
    tiers: Record<string, { count: number; label: string }>;
  };
  scale: {
    kr_chars: number;
    jp_chars: number;
    books_count: number;
    manuscript_count: number;
    reading_hours: number;
    reading_days: number;
    pace_fast_hours: number;
    pace_standard_hours: number;
    pace_slow_hours: number;
    novel_fit_badge: string;
    comparisons: Array<{ title: string; ratio: number; unit: string }>;
    physical_volume: { a4_pages: number; shelf_meters: number; weight_kg: number };
    reading_routines: { daily_30m_days: number; daily_1h_days: number; weekend_binge_weeks: number };
  };
  rpd_stats: Record<string, any>;
}

export interface NovelAnalyticsResponse {
  status: string;
  novel_name: string;
  total_episodes: number;
  applied_episodes: number;
  applied_pct: number;
  total_chars: number;
  total_paragraphs: number;
  avg_chars_per_ep: number;
  avg_paras_per_ep: number;
  max_episode: { title: string; char_count: number; index: number } | null;
  min_episode: { title: string; char_count: number; index: number } | null;
  episodes: Array<{ index: number; title: string; url: string; char_count: number; paragraph_count: number; is_applied: boolean }>;
}

export interface DecisionsAnalyticsResponse {
  summary: Record<string, any>;
  by_module: Array<Record<string, any>>;
  daily_series: Array<Record<string, any>>;
  daily_history: Array<Record<string, any>>;
  hourly_distribution: { hours: Array<Record<string, any>>; peak_hour: number | null; peak_hour_calls: number };
  dow_distribution: { days: Array<Record<string, any>>; peak_dow_label: string; weekday_pct: number; weekend_pct: number };
}

export interface ExcludedListItem {
  id: number;
  url: string;
  original: string;
  pid: string | null;
  translated: string | null;
  folderName: string | null;
  title: string | null;
  deleted_at: number | null;
  reason_category: string;
  cleanup_batch_id: string | null;
  has_trash_backup: boolean;
}

export interface ExcludedListResponse {
  total: number;
  items: ExcludedListItem[];
}

export interface SeparatorSettingResponse {
  novel_title: string;
  is_custom: boolean;
  use_defaults: boolean;
  custom_separators: string[];
  effective_separators: string[];
  global_defaults: string[];
  presets: string[];
  updated_at: number | null;
}

export interface SeparatorSaveResponse {
  message: string;
  novel_title: string;
  custom_separators: string[];
  use_defaults: boolean;
  effective_separators: string[];
  retro_excluded_count: number;
  retro_episodes_affected: number;
  retro_batch_id: string | null;
  updated_at: number;
}

export interface SeparatorRetroBatch {
  batch_id: string;
  folderName: string;
  episode_count: number;
  paragraph_count: number;
  deleted_at: number;
  sample_original: string;
  sample_title: string;
}

export interface IllustrationItem {
  id: number;
  book_name: string;
  chapter_url: string;
  chapter_title: string;
  after_pid: string;
  sort_order: number;
  caption: string | null;
  image_url: string;
  width?: number | null;
  height?: number | null;
  created_at?: number | null;
}

export interface DictionaryLookupResponse {
  keyword: string;
  total_occurrences: number;
  novel_count: number;
  frequency_level: string;
  dictionary_links: {
    naver?: string;
    weblio?: string;
    jisho?: string;
    goo?: string;
  };
  candidate_terms: string[];
  examples: SimilarExample[];
}

export interface IntegrityDriftItem {
  id: number;
  folderName: string;
  url: string;
  title: string;
  pid: string;
  original: string;
  translated: string;
  severity: 'critical' | 'high' | 'medium';
  drift_type: string;
  reason: string;
  original_numbers: string[];
  translated_numbers: string[];
}

export interface IntegrityShiftEpisode {
  folderName: string;
  url: string;
  title: string;
  toc_sort_order?: number | null;
  is_shifted: boolean;
  recommended_offset: number;
  base_dlg_acc: number;
  best_dlg_acc: number;
  base_avg_struct: number;
  best_avg_struct: number;
  strong_mismatches: number;
  start_idx: number;
  total_rows: number;
}

export interface IntegrityScanResponse {
  scanned_rows: number;
  scanned_chapters: number;
  scan_ms: number;
  summary: {
    total_drifts: number;
    critical: number;
    high: number;
    medium: number;
    shifted_episodes: number;
  };
  filtered_total: number;
  drifts: IntegrityDriftItem[];
  shifted_chapters: IntegrityShiftEpisode[];
}

export interface ShiftEvalStats {
  offset: number;
  valid_pairs: number;
  dlg_total: number;
  dlg_match: number;
  dlg_acc: number;
  avg_struct: number;
  strong_bad: number;
}

export interface ShiftPreviewRow {
  index: number;
  id: number;
  pid: string;
  original: string;
  before_translated: string;
  after_translated: string;
}

export interface ShiftPreviewResponse {
  folder_name: string;
  url: string;
  title: string;
  offset: number;
  is_reviewed: boolean;
  before_stats: ShiftEvalStats;
  after_stats: ShiftEvalStats;
  total_rows: number;
  preview_rows: ShiftPreviewRow[];
}

export interface ShiftApplyResponse {
  success: boolean;
  batch_id: string;
  folder_name: string;
  url: string;
  offset: number;
  changed_count: number;
}

export interface IntegrityUndoBatch {
  batch_id: string;
  action_type: 'pid_shift' | 'delta_retranslate' | string;
  folder_name: string;
  chapter_url: string;
  summary: string;
  created_at: number;
}

export interface IntegrityUndoResponse {
  success: boolean;
  batch_id: string;
  folder_name: string;
  restored_count: number;
}

export interface VerifyDriftResultItem {
  translation_id: number;
  url: string;
  pid: string;
  verdict: string;
  confidence: number;
}

export interface VerifyDriftResponse {
  verified_count: number;
  results: VerifyDriftResultItem[];
}

export interface BookChapterHealthItem {
  url: string;
  title: string;
  toc_sort_order?: number | null;
  min_id: number;
  total_rows: number;
  empty_count: number;
  hdtrans_count: number;
  hdtrans_ratio: number;
  abnormal_count: number;
  drift_count: number;
  length_anomaly_count: number;
  is_shifted: boolean;
  shift_offset: number;
  health_score: number;
  grade: 'good' | 'hdtrans' | 'warn' | 'bad';
  summary_tooltip: string;
}

export interface BookChapterHealthResponse {
  book_name: string;
  chapters: BookChapterHealthItem[];
  summary: {
    total: number;
    good: number;
    hdtrans: number;
    warn: number;
    bad: number;
  };
}

export interface RevisionAlertItem {
  id: number;
  folder_name: string;
  episode_key: string;
  episode_url: string;
  remote_title: string;
  remote_updated_at?: number | null;
  is_revised: number;
  status: 'missing' | 'revised' | 'title_changed' | string;
  first_seen_at: number;
  last_seen_at: number;
  revision_ack_at?: number | null;
}

export interface RevisionBookAlert {
  folderName: string;
  takedown_alert: number;
  missing_episodes_count: number;
  revised_episodes_count: number;
  overview_url?: string | null;
  last_checked_at?: number | null;
}

export interface RevisionAlertsResponse {
  items: RevisionAlertItem[];
  book_alerts: RevisionBookAlert[];
  summary: {
    total: number;
    missing: number;
    revised: number;
    title_changed: number;
    books_affected: number;
    takedown_books: number;
  };
}

export interface DeltaDiffHunk {
  hunk_index: number;
  op: 'equal' | 'replace' | 'insert' | 'delete';
  local_id: number | null;
  local_pid: string;
  remote_pid: string;
  pid_changed: boolean;
  local_original: string;
  remote_original: string;
  local_translated: string;
  local_timestamp: number;
  similarity: number;
}

export interface DeltaDiffResponse {
  folder_name: string;
  episode_url: string;
  local_title: string;
  remote_title: string;
  is_reviewed: boolean;
  hdtrans_available: boolean;
  counts: {
    local_total: number;
    remote_total: number;
    equal: number;
    replace: number;
    insert: number;
    delete: number;
  };
  changed_jp_chars: number;
  estimated_rpd_calls: number;
  saved_ratio_pct: number;
  hunks: DeltaDiffHunk[];
}

export interface DeltaApplyResponse {
  success: boolean;
  batch_id: string;
  folder_name: string;
  episode_url: string;
  engine: string;
  updated_count: number;
  inserted_count: number;
  deleted_count: number;
  remapped_count: number;
  saved_ratio_pct: number;
}

async function handleResponse<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let msg = `HTTP ${res.status} (${res.statusText})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) msg = String(errBody.detail);
      else if (errBody?.message) msg = String(errBody.message);
    } catch {
      // ignore non-json error body
    }
    throw new Error(msg);
  }
  return res.json() as Promise<T>;
}

export async function apiGet<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal });
  return handleResponse<T>(res);
}

export async function apiPost<T>(url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, {
    method: 'POST',
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
    signal,
  });
  return handleResponse<T>(res);
}

export async function apiPut<T>(url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method: 'PUT',
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  return handleResponse<T>(res);
}

export async function apiDelete<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, {
    method: 'DELETE',
    signal,
  });
  return handleResponse<T>(res);
}
