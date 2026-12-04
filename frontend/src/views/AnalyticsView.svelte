<script lang="ts">
  import { onMount } from 'svelte';
  import type { EChartsCoreOption } from 'echarts/core';
  import {
    apiGet,
    type AnalyticsResponse,
    type DailyTrendItem,
    type DecisionsAnalyticsResponse,
    type NovelAnalyticsResponse,
  } from '../lib/api';
  import { appStore } from '../stores/app.svelte';
  import { translationsStore } from '../stores/translations.svelte';
  import { router } from '../lib/router.svelte';
  import { toast } from '../lib/toast.svelte';
  import { theme } from '../lib/fx/theme.svelte';
  import { cyberDialog } from '../lib/dialog';
  import { formatCompactChars } from '../lib/formatMetrics';
  import EChart from '../components/charts/EChart.svelte';
  import DotMatrixLoader from '../lib/fx/DotMatrixLoader.svelte';

  type SourceMode = 'translation' | 'decisions';
  type AnalyticsTab = 'activity' | 'novels' | 'quality' | 'scale' | 'performance';
  type MetricType = 'count' | 'kr_chars' | 'episodes' | 'api_calls' | 'density';
  type TrendPeriod = '7' | '14' | '30' | '90' | '180' | 'all';
  type TrendMode = 'daily' | 'weekly' | 'monthly';
  type ZoomChartType = 'area' | 'bar' | 'spline' | 'step';
  type DecisionsPeriod = '7' | '30' | '90' | 'all';
  type DecisionsMetric = 'total_calls' | 'input_tokens' | 'items_processed' | 'hits_count';

  let source = $state<SourceMode>('translation');
  let activeTab = $state<AnalyticsTab>('activity');
  let selectedFolder = $state('__all__');
  let period = $state<TrendPeriod>('14');
  let metric = $state<MetricType>('count');
  let trendMode = $state<TrendMode>('daily');
  let cumulativeMode = $state(false);

  // Decisions controls
  let decisionsPeriod = $state<DecisionsPeriod>('30');
  let decisionsMetric = $state<DecisionsMetric>('total_calls');

  let loading = $state(false);
  let analytics = $state<AnalyticsResponse | null>(null);
  let decisionsAnalytics = $state<DecisionsAnalyticsResponse | null>(null);

  // Novel drilldown
  let novelFilter = $state('');
  let drilldownNovel = $state<NovelAnalyticsResponse | null>(null);
  let loadingDrilldown = $state(false);

  // Expanded Trend Chart Modal (<dialog>) & inspector
  let trendDialogEl: HTMLDialogElement | undefined = $state();
  let trendZoomOpen = $state(false);
  let zoomChartType = $state<ZoomChartType>('area');
  let showAvgLine = $state(true);
  let showPeakPoint = $state(true);
  let showWeekendBands = $state(true);
  let hoverIdx = $state<number | null>(null);

  let dailyChartComp: EChart | undefined = $state();
  let zoomChartComp: EChart | undefined = $state();

  async function loadTranslationAnalytics() {
    loading = true;
    try {
      const q = selectedFolder !== '__all__' ? `?folder_name=${encodeURIComponent(selectedFolder)}` : '';
      analytics = await apiGet<AnalyticsResponse>(`/admin/analytics${q}`);
    } catch (err) {
      toast.show(`통계 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function loadDecisionsAnalytics() {
    loading = true;
    try {
      const q = decisionsPeriod !== 'all' ? `?days=${decisionsPeriod}` : '';
      decisionsAnalytics = await apiGet<DecisionsAnalyticsResponse>(`/api/decisions/analytics${q}`);
    } catch (err) {
      toast.show(`Decisions 통계 조회 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loading = false;
    }
  }

  async function openNovelDrilldown(name: string) {
    loadingDrilldown = true;
    try {
      drilldownNovel = await apiGet<NovelAnalyticsResponse>(
        `/admin/analytics/novel?folder_name=${encodeURIComponent(name)}`
      );
    } catch (err) {
      toast.show(`작품 상세 분석 실패: ${err instanceof Error ? err.message : String(err)}`, 'error');
    } finally {
      loadingDrilldown = false;
    }
  }

  onMount(() => {
    const initialSrc = appStore.analyticsInitialSource;
    const initialFolder = appStore.analyticsInitialFolder;
    appStore.analyticsInitialSource = null;
    appStore.analyticsInitialFolder = null;

    if (initialFolder) {
      selectedFolder = initialFolder;
    }
    if (initialSrc === 'decisions') {
      source = 'decisions';
      void loadDecisionsAnalytics();
    } else {
      void loadTranslationAnalytics();
    }
    if (translationsStore.folders.length === 0) {
      void translationsStore.loadTreeSummary();
    }
  });

  $effect(() => {
    const el = trendDialogEl;
    if (!el) return;
    if (trendZoomOpen && !el.open) {
      hoverIdx = null;
      el.showModal();
    } else if (!trendZoomOpen && el.open) {
      el.close();
    }
  });

  function switchSource(next: SourceMode) {
    source = next;
    if (next === 'decisions' && !decisionsAnalytics) {
      void loadDecisionsAnalytics();
    } else if (next === 'translation' && !analytics) {
      void loadTranslationAnalytics();
    }
  }

  function rawMetricValue(d: DailyTrendItem, m: MetricType, cumulative: boolean): number {
    if (m === 'density') {
      return Number(d.avg_chars_per_ep || (d.episodes > 0 ? Math.round(d.kr_chars / d.episodes) : 0));
    }
    if (cumulative) {
      if (m === 'count') return Number(d.cum_count || 0);
      if (m === 'kr_chars') return Number(d.cum_chars || 0);
      if (m === 'episodes') return Number(d.cum_episodes || 0);
      return Number(d.cum_api_calls || 0);
    }
    if (m === 'api_calls') return Number(d.api_calls || 0);
    return Number(d[m] || 0);
  }

  interface ProcessedPoint {
    label: string;
    value: number;
    ma7: number;
    paragraphs: number;
    krChars: number;
    episodes: number;
    apiCalls: number;
    density: number;
    isWeekend: boolean;
  }

  const processedTrends = $derived.by<ProcessedPoint[]>(() => {
    const raw = analytics?.activity?.daily_trends || [];
    let sliced: DailyTrendItem[] = raw;
    if (period !== 'all') {
      sliced = raw.slice(-Number(period));
    }

    if (trendMode === 'daily') {
      return sliced.map((d) => {
        const dt = new Date(`${d.date}T00:00:00`);
        const dow = dt.getDay();
        const ma7 =
          cumulativeMode || metric === 'density'
            ? 0
            : Number(
                (metric === 'count'
                  ? d.ma7_count
                  : metric === 'kr_chars'
                    ? d.ma7_chars
                    : metric === 'episodes'
                      ? d.ma7_episodes
                      : d.ma7_api_calls) || 0
              );
        const dens = Number(d.avg_chars_per_ep || (d.episodes > 0 ? Math.round(d.kr_chars / d.episodes) : 0));
        return {
          label: d.date,
          value: rawMetricValue(d, metric, cumulativeMode),
          ma7,
          paragraphs: Number(d.count || 0),
          krChars: Number(d.kr_chars || 0),
          episodes: Number(d.episodes || 0),
          apiCalls: Number(d.api_calls || 0),
          density: dens,
          isWeekend: dow === 0 || dow === 6,
        };
      });
    }

    const buckets = new Map<
      string,
      { paragraphs: number; krChars: number; episodes: number; apiCalls: number }
    >();
    for (const d of sliced) {
      const dt = new Date(`${d.date}T00:00:00`);
      let key = d.date.slice(0, 7);
      if (trendMode === 'weekly') {
        const day = dt.getDay();
        const monday = new Date(dt);
        monday.setDate(dt.getDate() - ((day + 6) % 7));
        key = monday.toISOString().slice(0, 10);
      }
      const prev = buckets.get(key) || { paragraphs: 0, krChars: 0, episodes: 0, apiCalls: 0 };
      prev.paragraphs += Number(d.count || 0);
      prev.krChars += Number(d.kr_chars || 0);
      prev.episodes += Number(d.episodes || 0);
      prev.apiCalls += Number(d.api_calls || 0);
      buckets.set(key, prev);
    }

    let running = 0;
    return Array.from(buckets.entries()).map(([label, b]) => {
      const dens = b.episodes > 0 ? Math.round(b.krChars / b.episodes) : 0;
      const baseVal =
        metric === 'count'
          ? b.paragraphs
          : metric === 'kr_chars'
            ? b.krChars
            : metric === 'episodes'
              ? b.episodes
              : metric === 'api_calls'
                ? b.apiCalls
                : dens;
      running += baseVal;
      return {
        label,
        value: cumulativeMode && metric !== 'density' ? running : baseVal,
        ma7: 0,
        paragraphs: b.paragraphs,
        krChars: b.krChars,
        episodes: b.episodes,
        apiCalls: b.apiCalls,
        density: dens,
        isWeekend: false,
      };
    });
  });

  const hoveredPoint = $derived.by(() => {
    if (processedTrends.length === 0) return null;
    if (hoverIdx !== null && hoverIdx >= 0 && hoverIdx < processedTrends.length) {
      return processedTrends[hoverIdx];
    }
    return processedTrends[processedTrends.length - 1];
  });

  const textColor = $derived(theme.resolvedScheme === 'dark' ? '#cbd5e1' : '#334155');
  const gridLineColor = $derived(
    theme.resolvedScheme === 'dark' ? 'rgba(51, 65, 85, 0.55)' : 'rgba(148, 163, 184, 0.35)'
  );

  const metricUnitLabel = $derived(
    metric === 'count'
      ? '문단'
      : metric === 'kr_chars'
        ? '글자'
        : metric === 'episodes'
          ? '회차'
          : metric === 'api_calls'
            ? 'API 호출'
            : '밀도(자/화)'
  );

  function buildTrendOption(expanded: boolean): EChartsCoreOption {
    const labels = processedTrends.map((t) => t.label);
    const values = processedTrends.map((t) => t.value);
    const ma7s = processedTrends.map((t) => t.ma7);
    const showMa7 = trendMode === 'daily' && !cumulativeMode && metric !== 'density';

    const seriesType: 'bar' | 'line' = expanded && zoomChartType === 'bar' ? 'bar' : expanded ? 'line' : 'bar';
    const isSmooth = expanded ? zoomChartType === 'spline' || zoomChartType === 'area' : false;
    const isStep = expanded && zoomChartType === 'step';

    const weekendAreas =
      expanded && trendMode === 'daily' && showWeekendBands
        ? processedTrends
            .map((pt, i) => (pt.isWeekend ? [{ xAxis: i }, { xAxis: i }] : null))
            .filter((x): x is [{ xAxis: number }, { xAxis: number }] => x !== null)
        : [];

    const mainSeries: Record<string, unknown> = {
      name: metricUnitLabel,
      type: seriesType,
      data: values,
      smooth: isSmooth,
      step: isStep ? 'middle' : false,
      itemStyle: { color: '#00f2fe', borderRadius: seriesType === 'bar' ? [4, 4, 0, 0] : 0 },
      lineStyle: seriesType === 'line' ? { width: 2.2, color: '#00f2fe' } : undefined,
      areaStyle:
        expanded && zoomChartType === 'area'
          ? { color: 'rgba(0, 242, 254, 0.16)' }
          : undefined,
      markLine:
        expanded && showAvgLine && values.length > 0
          ? { silent: true, data: [{ type: 'average', name: '평균' }], lineStyle: { color: '#10b981', type: 'dashed' } }
          : undefined,
      markPoint:
        expanded && showPeakPoint && values.length > 0
          ? { data: [{ type: 'max', name: '최고' }], itemStyle: { color: '#f59e0b' } }
          : undefined,
      markArea:
        weekendAreas.length > 0
          ? { silent: true, itemStyle: { color: 'rgba(168, 85, 247, 0.10)' }, data: weekendAreas }
          : undefined,
    };

    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
      legend: { data: showMa7 ? [metricUnitLabel, '7일 이동평균'] : [metricUnitLabel], textStyle: { color: textColor } },
      grid: { left: 56, right: 24, top: 38, bottom: 52 },
      xAxis: {
        type: 'category',
        data: labels,
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      dataZoom: [
        { type: 'inside', start: 0, end: 100 },
        { type: 'slider', height: 18, bottom: 6 },
      ],
      series: [
        mainSeries,
        ...(showMa7
          ? [
              {
                name: '7일 이동평균',
                type: 'line',
                smooth: true,
                data: ma7s,
                lineStyle: { width: 2.2, color: '#f59e0b' },
                itemStyle: { color: '#f59e0b' },
                showSymbol: false,
              },
            ]
          : []),
      ],
    } as EChartsCoreOption;
  }

  const dailyOption = $derived(buildTrendOption(false));
  const zoomOption = $derived(buildTrendOption(true));

  const throughputOption = $derived.by<EChartsCoreOption>(() => {
    const rows = (analytics?.efficiency?.hourly_throughput as Array<{
      hour: number;
      chars_speed: number;
      eps_speed: number;
      is_peak?: boolean;
    }>) || [];
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['시간당 글자 수', '시간당 회차'], textStyle: { color: textColor } },
      grid: { left: 54, right: 44, top: 32, bottom: 30 },
      xAxis: {
        type: 'category',
        data: rows.map((r) => `${r.hour}시`),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: [
        { type: 'value', axisLabel: { color: textColor, fontSize: 11 }, splitLine: { lineStyle: { color: gridLineColor } } },
        { type: 'value', axisLabel: { color: textColor, fontSize: 11 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: '시간당 글자 수',
          type: 'bar',
          data: rows.map((r) => ({
            value: r.chars_speed,
            itemStyle: { color: r.is_peak ? '#f59e0b' : '#00f2fe', borderRadius: [3, 3, 0, 0] },
          })),
        },
        {
          name: '시간당 회차',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          data: rows.map((r) => r.eps_speed),
          itemStyle: { color: '#a855f7' },
        },
      ],
    };
  });

  const perfCurveOption = $derived.by<EChartsCoreOption>(() => {
    const rows = (analytics?.performance?.hourly_throughput as Array<{
      hour: number;
      min_speed: number;
      chars_speed: number;
    }>) || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 52, right: 18, top: 24, bottom: 30 },
      xAxis: {
        type: 'category',
        data: rows.map((r) => `${r.hour}시`),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        {
          name: '분당 처리 글자 (CPM)',
          type: 'line',
          smooth: true,
          areaStyle: { color: 'rgba(16, 185, 129, 0.16)' },
          lineStyle: { color: '#10b981', width: 2.2 },
          itemStyle: { color: '#10b981' },
          data: rows.map((r) => r.min_speed || 0),
        },
      ],
    };
  });

  const hourlyOption = $derived.by<EChartsCoreOption>(() => {
    const hours = analytics?.activity?.hourly_distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 45, right: 16, top: 20, bottom: 30 },
      xAxis: {
        type: 'category',
        data: hours.map((h) => `${h.hour}시`),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        {
          name: '번역 문단',
          type: 'bar',
          data: hours.map((h) => ({
            value: h.count,
            itemStyle: { color: h.is_reset_start ? '#f59e0b' : '#3b82f6', borderRadius: [3, 3, 0, 0] },
          })),
        },
      ],
    };
  });

  const dowOption = $derived.by<EChartsCoreOption>(() => {
    const dows = analytics?.activity?.dow_distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 45, right: 16, top: 20, bottom: 28 },
      xAxis: {
        type: 'category',
        data: dows.map((d) => d.short_name),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        {
          name: '번역 문단',
          type: 'bar',
          data: dows.map((d) => ({
            value: d.count,
            itemStyle: {
              color: d.dow === 0 || d.dow === 6 ? '#a855f7' : '#10b981',
              borderRadius: [4, 4, 0, 0],
            },
          })),
        },
      ],
    };
  });

  const healthGaugeOption = $derived.by<EChartsCoreOption>(() => {
    const score = analytics?.quality?.health_score ?? 0;
    return {
      series: [
        {
          type: 'gauge',
          startAngle: 210,
          endAngle: -30,
          min: 0,
          max: 100,
          progress: { show: true, width: 14, itemStyle: { color: score >= 90 ? '#10b981' : '#f59e0b' } },
          axisLine: { lineStyle: { width: 14, color: [[1, gridLineColor]] } },
          axisTick: { show: false },
          splitLine: { show: false },
          axisLabel: { show: false },
          pointer: { show: false },
          detail: {
            valueAnimation: true,
            fontSize: 28,
            fontWeight: 800,
            color: textColor,
            formatter: '{value}점',
          },
          data: [{ value: score }],
        },
      ],
    };
  });

  const lengthDistOption = $derived.by<EChartsCoreOption>(() => {
    const dist = analytics?.quality?.length_distribution || [];
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 52, right: 16, top: 20, bottom: 38 },
      xAxis: {
        type: 'category',
        data: dist.map((d) => d.label.split(' ')[0]),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        {
          name: '문단 수',
          type: 'bar',
          data: dist.map((d) => d.count),
          itemStyle: { color: '#a855f7', borderRadius: [4, 4, 0, 0] },
        },
      ],
    };
  });

  const novelSparklineOption = $derived.by<EChartsCoreOption>(() => {
    const eps = drilldownNovel?.episodes || [];
    const avgChars = drilldownNovel?.avg_chars_per_ep || 0;
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 52, right: 16, top: 24, bottom: 32 },
      xAxis: {
        type: 'category',
        data: eps.map((e) => `${e.index}화`),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        {
          name: '글자 수',
          type: 'bar',
          data: eps.map((e) => ({
            value: e.char_count,
            itemStyle: {
              color: e.is_applied ? '#10b981' : '#64748b',
              borderRadius: [3, 3, 0, 0],
            },
          })),
          markLine:
            avgChars > 0
              ? {
                  silent: true,
                  data: [{ yAxis: avgChars, name: '평균' }],
                  lineStyle: { color: '#00f2fe', type: 'dashed' },
                }
              : undefined,
        },
      ],
    };
  });

  const decisionsDailyOption = $derived.by<EChartsCoreOption>(() => {
    const series = decisionsAnalytics?.daily_series || [];
    const labelMap: Record<DecisionsMetric, string> = {
      total_calls: 'API 호출',
      input_tokens: '입력 토큰',
      items_processed: '처리 문항',
      hits_count: '히트 건수',
    };
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: [labelMap[decisionsMetric], 'DB 반영'], textStyle: { color: textColor } },
      grid: { left: 54, right: 44, top: 32, bottom: 30 },
      xAxis: {
        type: 'category',
        data: series.map((d) => String(d.quota_date || '')),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: [
        { type: 'value', axisLabel: { color: textColor, fontSize: 11 }, splitLine: { lineStyle: { color: gridLineColor } } },
        { type: 'value', axisLabel: { color: textColor, fontSize: 11 }, splitLine: { show: false } },
      ],
      series: [
        {
          name: labelMap[decisionsMetric],
          type: 'bar',
          data: series.map((d) => Number(d[decisionsMetric] || 0)),
          itemStyle: { color: '#00f2fe', borderRadius: [3, 3, 0, 0] },
        },
        {
          name: 'DB 반영',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          data: series.map((d) => Number(d.applied_count || 0)),
          itemStyle: { color: '#10b981' },
        },
      ],
    };
  });

  const filteredNovels = $derived.by(() => {
    const list = analytics?.novels || [];
    const q = novelFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter((n) => n.name.toLowerCase().includes(q));
  });

  const qualityGrade = $derived.by(() => {
    const s = analytics?.quality?.health_score ?? 0;
    if (s >= 95) return 'GRADE S+';
    if (s >= 85) return 'GRADE A';
    return 'GRADE B';
  });

  function exportCsv() {
    const rows = analytics?.activity?.daily_trends || [];
    if (rows.length === 0) return;
    const header = 'date,paragraphs,kr_chars,episodes,avg_chars_per_ep,api_calls\n';
    const body = rows
      .map((r) => `${r.date},${r.count},${r.kr_chars},${r.episodes},${r.avg_chars_per_ep ?? ''},${r.api_calls ?? ''}`)
      .join('\n');
    downloadTextFile(header + body, `lanovel_analytics_${new Date().toISOString().slice(0, 10)}.csv`);
  }

  function exportDecisionsCsv() {
    const rows = decisionsAnalytics?.daily_history || [];
    if (rows.length === 0) return;
    const header = 'quota_date,total_calls,usage_pct,ok_calls,error_calls,input_tokens,items_processed,hits_count,applied_count,primary_module\n';
    const body = rows
      .map(
        (r) =>
          `${r.quota_date},${r.total_calls ?? 0},${r.usage_pct ?? 0},${r.ok_calls ?? 0},${r.error_calls ?? 0},${r.input_tokens ?? 0},${r.items_processed ?? 0},${r.hits_count ?? 0},${r.applied_count ?? 0},${String(r.primary_module_title || r.primary_module || '').replace(/,/g, ' ')}`
      )
      .join('\n');
    downloadTextFile(header + body, `lanovel_decisions_${new Date().toISOString().slice(0, 10)}.csv`);
  }

  function downloadTextFile(content: string, filename: string) {
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8;' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function exportPng(comp: EChart | undefined) {
    const url = comp?.getDataUrl();
    if (!url) return;
    const a = document.createElement('a');
    a.href = url;
    a.download = `lanovel_trend_${new Date().toISOString().slice(0, 10)}.png`;
    a.click();
  }

  function jumpNovelToBrowser(bookName: string) {
    router.navigate('translations');
    void translationsStore.applyDeeplink(bookName, null);
  }
</script>

<div class="analytics-view">
  <header class="analytics-topbar cyber-panel">
    <div class="source-switch">
      <button
        type="button"
        class="btn btn-sm touch-target"
        class:btn-cyber={source === 'translation'}
        onclick={() => switchSource('translation')}
      >
        📊 번역 관리 분석
      </button>
      <button
        type="button"
        class="btn btn-sm touch-target"
        class:btn-purple={source === 'decisions'}
        onclick={() => switchSource('decisions')}
      >
        ⚖️ Decisions 허브 통계
      </button>
    </div>

    {#if source === 'translation'}
      <div class="scope-controls">
        <select
          class="cyber-select scope-select"
          bind:value={selectedFolder}
          onchange={() => void loadTranslationAnalytics()}
          aria-label="통계 분석 대상 작품 선택"
        >
          <option value="__all__">전체 일반 서재</option>
          {#each translationsStore.folders.filter((f) => !f.is_censored) as f (f.name)}
            <option value={f.name}>{f.name}</option>
          {/each}
        </select>

        <div class="subtab-strip" role="tablist">
          {#each ([
            ['activity', '활동 & 추이'],
            ['novels', '작품별 분석'],
            ['quality', '품질 진단'],
            ['scale', '번역 규모'],
            ['performance', '성능 & 효율'],
          ] as Array<[AnalyticsTab, string]>) as [id, label]}
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === id}
              class="btn btn-sm touch-target"
              class:btn-cyber={activeTab === id}
              onclick={() => (activeTab = id)}
            >
              {label}
            </button>
          {/each}
        </div>
      </div>
    {:else}
      <div class="scope-controls">
        <select
          class="cyber-select mini-sel"
          bind:value={decisionsPeriod}
          onchange={() => void loadDecisionsAnalytics()}
          aria-label="Decisions 조회 기간"
        >
          <option value="7">최근 7일</option>
          <option value="30">최근 30일</option>
          <option value="90">최근 90일</option>
          <option value="all">전체 기간</option>
        </select>
        <select class="cyber-select mini-sel" bind:value={decisionsMetric} aria-label="Decisions 차트 지표">
          <option value="total_calls">API 호출</option>
          <option value="input_tokens">입력 토큰</option>
          <option value="items_processed">처리 문항</option>
          <option value="hits_count">히트 건수</option>
        </select>
        <button type="button" class="btn btn-sm" onclick={exportDecisionsCsv}>CSV</button>
        <a href="/decisions?open_stats=1" class="btn btn-sm btn-cyber">/decisions 허브 ↗</a>
      </div>
    {/if}
  </header>

  <div class="analytics-scroll">
    {#if loading && ((source === 'translation' && !analytics) || (source === 'decisions' && !decisionsAnalytics))}
      <div class="loading-wrap cyber-panel">
        <DotMatrixLoader label="통계 엔진 벡터 집계 중..." />
      </div>
    {:else if source === 'decisions' && decisionsAnalytics}
      {@const ds = decisionsAnalytics.summary}
      <div class="kpi-grid kpi-grid-4">
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">누적 API 호출</span>
          <strong class="kpi-val font-mono">{Number(ds.total_calls || 0).toLocaleString()}</strong>
          <span class="kpi-sub">성공률 {ds.success_rate_pct ?? 0}%</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">오늘 (현재 주기)</span>
          <strong class="kpi-val font-mono">{ds.current_cycle?.total_calls ?? 0} / {ds.quota_limit}</strong>
          <span class="kpi-sub">잔여 {ds.current_cycle?.remaining_rpd ?? 0} RPD</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">처리 문항 / 히트</span>
          <strong class="kpi-val font-mono">{Number(ds.total_items_processed || 0).toLocaleString()} / {Number(ds.total_hits || 0).toLocaleString()}</strong>
          <span class="kpi-sub">히트율 {ds.hit_rate_pct ?? 0}%</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">평균 응답 / 일평균 RPD</span>
          <strong class="kpi-val font-mono">{Math.round(Number(ds.avg_latency_ms || 0))}ms</strong>
          <span class="kpi-sub">일평균 {ds.avg_rpd ?? 0} RPD ({ds.active_days ?? 0}일)</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">누적 입력 토큰</span>
          <strong class="kpi-val font-mono">{Number(ds.total_input_tokens || 0).toLocaleString()}</strong>
          <span class="kpi-sub">질의 {Number(ds.total_question_count || 0).toLocaleString()}건</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">판정 DB 반영 / 대기</span>
          <strong class="kpi-val font-mono">{ds.evaluations?.applied ?? 0} / {ds.evaluations?.total ?? 0}</strong>
          <span class="kpi-sub">대기 {ds.evaluations?.pending ?? 0} · 기각 {ds.evaluations?.dismissed ?? 0}</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">안전 차단 · 오류</span>
          <strong class="kpi-val font-mono">{ds.safety_blocked_calls ?? 0} 차단</strong>
          <span class="kpi-sub">429:{ds.error_429_calls ?? 0} · 503:{ds.error_503_calls ?? 0}</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">최고 호출일</span>
          <strong class="kpi-val font-mono">{Number(ds.peak_calls || 0).toLocaleString()}회</strong>
          <span class="kpi-sub">{ds.peak_date || '-'}</span>
        </div>
      </div>

      <div class="chart-card cyber-panel">
        <h3 class="card-heading font-hud">일별 Decisions 호출 &amp; DB 반영 추이</h3>
        <EChart option={decisionsDailyOption} height={280} title="Decisions 일별 추이" />
      </div>

      <div class="table-card cyber-panel">
        <h3 class="card-heading font-hud">모듈별 성과 상세</h3>
        <div class="table-scroll">
          <table class="cyber-table">
            <thead>
              <tr>
                <th>모듈</th>
                <th>호출</th>
                <th>성공률</th>
                <th>입력 토큰</th>
                <th>처리 문항</th>
                <th>히트</th>
                <th>총 판정</th>
                <th>DB 반영</th>
                <th>평균 지연</th>
              </tr>
            </thead>
            <tbody>
              {#each decisionsAnalytics.by_module as mod}
                <tr>
                  <td><strong>{mod.module_title || mod.module_key}</strong></td>
                  <td class="font-mono">{Number(mod.calls ?? 0).toLocaleString()}</td>
                  <td class="font-mono">{mod.success_rate_pct ?? 0}%</td>
                  <td class="font-mono">{Number(mod.input_tokens ?? 0).toLocaleString()}</td>
                  <td class="font-mono">{Number(mod.items_processed ?? 0).toLocaleString()}</td>
                  <td class="font-mono">{Number(mod.hits_count ?? 0).toLocaleString()}</td>
                  <td class="font-mono">{mod.eval_total ?? 0}</td>
                  <td class="font-mono">{mod.eval_applied ?? 0}</td>
                  <td class="font-mono">{Math.round(Number(mod.avg_latency_ms ?? 0))}ms</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      </div>

      <div class="table-card cyber-panel">
        <h3 class="card-heading font-hud">Decisions 일자별 이력 ({decisionsAnalytics.daily_history.length}일)</h3>
        <div class="table-scroll">
          <table class="cyber-table">
            <thead>
              <tr>
                <th>쿼터 일자</th>
                <th>호출 (사용률)</th>
                <th>성공 / 오류</th>
                <th>입력 토큰</th>
                <th>처리 · 히트</th>
                <th>DB 반영</th>
                <th>주요 모듈</th>
              </tr>
            </thead>
            <tbody>
              {#each decisionsAnalytics.daily_history as row}
                <tr>
                  <td class="font-mono">{row.quota_date} ({row.weekday_kr || ''})</td>
                  <td class="font-mono">{row.total_calls ?? 0} ({row.usage_pct ?? 0}%)</td>
                  <td class="font-mono">{row.ok_calls ?? 0} / {row.error_calls ?? 0}</td>
                  <td class="font-mono">{Number(row.input_tokens ?? 0).toLocaleString()}</td>
                  <td class="font-mono">{Number(row.items_processed ?? 0).toLocaleString()} · {row.hits_count ?? 0}</td>
                  <td class="font-mono">{row.applied_count ?? 0}</td>
                  <td>{row.primary_module_title || row.primary_module || '-'}</td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
      </div>
    {:else if source === 'translation' && analytics}
      {#if activeTab === 'activity'}
        <div class="kpi-grid kpi-grid-5">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">누적 번역 규모</span>
            <strong class="kpi-val font-mono">{analytics.summary.total_paragraphs.toLocaleString()}</strong>
            <span class="kpi-sub">{analytics.summary.total_episodes.toLocaleString()}화 · {formatCompactChars(analytics.summary.total_kr_chars)}</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">오늘 번역 실적</span>
            <strong class="kpi-val font-mono">{analytics.summary.today_episodes}화 · {analytics.summary.today_paragraphs.toLocaleString()}</strong>
            <span class="kpi-sub">{analytics.summary.today_kr_chars.toLocaleString()}자 ({analytics.summary.reset_note})</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">연속일 · 최근 7일</span>
            <strong class="kpi-val font-mono">{analytics.activity.streak_days}일 · {analytics.activity.last_7d_episodes}화</strong>
            <span class="kpi-sub">일평균 {analytics.activity.daily_avg_count.toLocaleString()}문단</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">최고 기록일</span>
            <strong class="kpi-val font-mono">{analytics.activity.peak_count.toLocaleString()}문단</strong>
            <span class="kpi-sub">{analytics.activity.peak_date} ({analytics.activity.peak_episodes_count}화)</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">회차당 분량 밀도</span>
            <strong class="kpi-val font-mono">{analytics.summary.avg_chars_per_episode.toLocaleString()}자</strong>
            <span class="kpi-sub">{analytics.summary.avg_paragraphs_per_episode}문단/화 · {analytics.summary.avg_chars_per_paragraph}자/단락</span>
          </div>
        </div>

        {#if analytics.rpd_stats}
          <div class="rpd-deck cyber-panel">
            <div class="chart-toolbar">
              <h3 class="card-heading font-hud">확정 실측 Gemini RPD 리포트</h3>
              <a href="/rpd" class="btn btn-xs btn-cyber">/rpd 상세 이력 ↗</a>
            </div>
            <div class="kpi-grid">
              <div class="sub-metric">
                <span class="kpi-lbl">실측 누적 호출</span>
                <strong class="font-mono">{Number(analytics.rpd_stats.total_calls || 0).toLocaleString()}회</strong>
                <span class="kpi-sub">성공 {analytics.rpd_stats.ok_calls ?? 0} · 오류 {analytics.rpd_stats.error_calls ?? 0}</span>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">현재 주기 RPD</span>
                <strong class="font-mono">
                  {analytics.rpd_stats.current_cycle?.total_calls ?? 0} / {analytics.rpd_stats.quota_limit ?? 500}
                </strong>
                <span class="kpi-sub">잔여 {analytics.rpd_stats.current_cycle?.remaining_rpd ?? 0} RPD</span>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">일평균 · 피크 RPD</span>
                <strong class="font-mono">{analytics.rpd_stats.avg_rpd ?? 0} / 일</strong>
                <span class="kpi-sub">최고 {analytics.rpd_stats.peak_calls ?? 0} ({analytics.rpd_stats.peak_date || '-'})</span>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">성공률 · 추적 시작</span>
                <strong class="font-mono">{analytics.rpd_stats.success_rate_pct ?? 0}%</strong>
                <span class="kpi-sub">{analytics.rpd_stats.tracking_started_at || '-'}</span>
              </div>
            </div>
          </div>
        {/if}

        <div class="chart-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">일별 번역 활동 추이</h3>
            <div class="chart-filters">
              <select class="cyber-select mini-sel" bind:value={period}>
                <option value="7">최근 7일</option>
                <option value="14">최근 14일</option>
                <option value="30">최근 30일</option>
                <option value="90">최근 90일</option>
                <option value="180">최근 180일</option>
                <option value="all">전체 기간</option>
              </select>
              <select class="cyber-select mini-sel" bind:value={metric}>
                <option value="count">문단 수</option>
                <option value="kr_chars">글자 수</option>
                <option value="episodes">회차 수</option>
                <option value="api_calls">실측 API 호출</option>
                <option value="density">회차 밀도 (자/화)</option>
              </select>
              <select class="cyber-select mini-sel" bind:value={trendMode}>
                <option value="daily">일별</option>
                <option value="weekly">주별</option>
                <option value="monthly">월별</option>
              </select>
              <button
                type="button"
                class="btn btn-xs"
                class:btn-purple={cumulativeMode}
                disabled={metric === 'density'}
                onclick={() => (cumulativeMode = !cumulativeMode)}
              >
                누적 합계
              </button>
              <button type="button" class="btn btn-xs" onclick={() => exportPng(dailyChartComp)}>PNG</button>
              <button type="button" class="btn btn-xs" onclick={exportCsv}>CSV</button>
              <button type="button" class="btn btn-xs btn-cyber" onclick={() => (trendZoomOpen = true)}>⛶ 확대 뷰어</button>
            </div>
          </div>
          <EChart bind:this={dailyChartComp} option={dailyOption} height={290} title="일별 번역 추이" />
        </div>

        <div class="two-charts">
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">24시간 시간대별 분포 (피크: {analytics.activity.peak_hour}시)</h3>
            <EChart option={hourlyOption} height={220} title="시간대별 번역 분포" />
          </div>
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">요일별 분포 (주중 {analytics.activity.weekday_pct}% / 주말 {analytics.activity.weekend_pct}%)</h3>
            <EChart option={dowOption} height={220} title="요일별 번역 분포" />
          </div>
        </div>

        <div class="chart-card cyber-panel">
          <h3 class="card-heading font-hud">시간당 Throughput 처리량 분석</h3>
          <div class="kpi-grid kpi-grid-4">
            <div class="sub-metric">
              <span class="kpi-lbl">최고 시간당 글자</span>
              <strong class="font-mono">{Number(analytics.efficiency.peak_hourly_chars || 0).toLocaleString()}자/h</strong>
            </div>
            <div class="sub-metric">
              <span class="kpi-lbl">활동 시간 평균</span>
              <strong class="font-mono">{Number(analytics.efficiency.avg_chars_per_active_hour || 0).toLocaleString()}자/h</strong>
            </div>
            <div class="sub-metric">
              <span class="kpi-lbl">실측 콜당 수율</span>
              <strong class="font-mono">{Number(analytics.efficiency.confirmed_chars_per_call || 0).toLocaleString()}자</strong>
            </div>
            <div class="sub-metric">
              <span class="kpi-lbl">최근 7일 단행본 환산</span>
              <strong class="font-mono">{analytics.efficiency.last_7d_books_volume ?? 0}권</strong>
            </div>
          </div>
          <EChart option={throughputOption} height={230} title="24시간 Throughput" />
        </div>
      {:else if activeTab === 'novels'}
        <div class="chart-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">상위 5편 집중도 ({analytics.novels_meta.top5_share_pct}%)</h3>
            <span class="font-mono kpi-sub">기타 {(100 - analytics.novels_meta.top5_share_pct).toFixed(1)}%</span>
          </div>
          <div class="spectrum-track">
            <div class="spectrum-fill fill-cyan" style:width={`${Math.min(100, analytics.novels_meta.top5_share_pct)}%`}></div>
          </div>
          <div class="kpi-grid kpi-grid-4">
            {#each Object.entries(analytics.novels_meta.tiers || {}) as [tierKey, tier] (tierKey)}
              <div class="sub-metric">
                <span class="kpi-lbl">{tier.label}</span>
                <strong class="font-mono">{tier.count}작품</strong>
              </div>
            {/each}
          </div>
        </div>

        <div class="table-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">작품별 분량 랭킹 ({filteredNovels.length}편)</h3>
            <input
              type="search"
              class="cyber-input mini-search"
              placeholder="작품명 필터..."
              bind:value={novelFilter}
            />
          </div>
          <div class="table-scroll">
            <table class="cyber-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>작품명</th>
                  <th>티어</th>
                  <th>회차</th>
                  <th>문단</th>
                  <th>평균 문단/화</th>
                  <th>한글 글자 수</th>
                  <th>밀도</th>
                  <th>비중</th>
                  <th>작업</th>
                </tr>
              </thead>
              <tbody>
                {#each filteredNovels as n (n.name)}
                  <tr>
                    <td class="font-mono">{n.rank}</td>
                    <td><strong>{n.name}</strong></td>
                    <td><span class="cyber-badge badge-purple">{n.scale_tier}</span></td>
                    <td class="font-mono">{n.episode_count.toLocaleString()}화</td>
                    <td class="font-mono">{n.paragraph_count.toLocaleString()}</td>
                    <td class="font-mono">{n.avg_paragraphs_per_ep}</td>
                    <td class="font-mono">{n.total_chars.toLocaleString()}</td>
                    <td><span class="cyber-badge badge-cyan">{n.density_badge}</span></td>
                    <td class="font-mono">{n.share_pct}%</td>
                    <td>
                      <div class="row-btns">
                        <button type="button" class="btn btn-xs btn-cyber" onclick={() => void openNovelDrilldown(n.name)}>
                          스파크라인
                        </button>
                        <button type="button" class="btn btn-xs" onclick={() => jumpNovelToBrowser(n.name)} title="브라우저에서 열기">
                          📂 브라우저
                        </button>
                      </div>
                    </td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        </div>

        {#if loadingDrilldown}
          <div class="chart-card cyber-panel font-mono">작품 회차별 분량 분석 중...</div>
        {:else if drilldownNovel}
          <div class="chart-card cyber-panel">
            <div class="chart-toolbar">
              <h3 class="card-heading font-hud">
                [{drilldownNovel.novel_name}] 회차별 분량 분포 (적용률 {drilldownNovel.applied_pct}%)
              </h3>
              <div class="chart-filters font-mono">
                {#if drilldownNovel.min_episode}
                  <span class="cyber-badge badge-amber">
                    최소 {drilldownNovel.min_episode.index}화 ({drilldownNovel.min_episode.char_count.toLocaleString()}자)
                  </span>
                {/if}
                {#if drilldownNovel.max_episode}
                  <span class="cyber-badge badge-emerald">
                    최대 {drilldownNovel.max_episode.index}화 ({drilldownNovel.max_episode.char_count.toLocaleString()}자)
                  </span>
                {/if}
                <span>평균 {drilldownNovel.avg_chars_per_ep.toLocaleString()}자/화</span>
              </div>
            </div>
            <EChart option={novelSparklineOption} height={260} title="작품 회차 분량" />
          </div>
        {/if}
      {:else if activeTab === 'quality'}
        <div class="two-charts">
          <div class="chart-card cyber-panel">
            <div class="chart-toolbar">
              <h3 class="card-heading font-hud">종합 데이터 건강도</h3>
              <span class="cyber-badge badge-emerald font-hud">{qualityGrade}</span>
            </div>
            <EChart option={healthGaugeOption} height={220} title="건강도 게이지" />
            <div class="mini-kpi-row font-mono">
              <span>정상률 {analytics.quality.normal_rate}%</span>
              <span>빈 번역 {analytics.quality.empty_count}건</span>
              <span>적용률 {analytics.quality.applied_rate}%</span>
              <span>이상률 {analytics.quality.abnormal_rate}%</span>
            </div>
          </div>
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">단락 길이 5구간 분포</h3>
            <EChart option={lengthDistOption} height={260} title="단락 길이 분포" />
          </div>
        </div>

        <div class="two-charts">
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">일한→한국어 분량 팽창 스펙트럼 ({analytics.summary.expansion_ratio}x)</h3>
            <div class="spectrum-track">
              <div
                class="spectrum-fill fill-emerald"
                style:width={`${Math.min(100, Math.max(15, analytics.summary.expansion_ratio * 55))}%`}
              ></div>
            </div>
            <div class="kpi-grid kpi-grid-4">
              <div class="sub-metric">
                <span class="kpi-lbl">용어집 정합률</span>
                <strong class="font-mono">{analytics.quality.cleansing_glossary_match_pct ?? 98.9}%</strong>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">특수문자 최적화</span>
                <strong class="font-mono">{analytics.quality.special_char_optimization_pct ?? 99.9}%</strong>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">루비 태그 정제</span>
                <strong class="font-mono">{analytics.quality.ruby_tag_cleansing_pct ?? 100}%</strong>
              </div>
              <div class="sub-metric">
                <span class="kpi-lbl">문체 일관성</span>
                <strong class="font-mono">{analytics.quality.consistency_score ?? 96.8}%</strong>
              </div>
            </div>
          </div>

          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">품질 위생 바로가기</h3>
            <div class="hygiene-grid">
              <button
                type="button"
                class="btn btn-sm btn-amber"
                onclick={() => {
                  router.navigate('translations');
                  void translationsStore.setViewMode('abnormal');
                }}
              >
                ⚠️ 이상번역 ({analytics.quality.abnormal_total_count}건)
              </button>
              <button
                type="button"
                class="btn btn-sm btn-danger"
                onclick={() => {
                  router.navigate('translations');
                  void translationsStore.setViewMode('cleanup');
                }}
              >
                🧹 원문 정리 대기열
              </button>
              <button type="button" class="btn btn-sm btn-purple" onclick={() => router.navigate('unclassified')}>
                📦 미분류 ({analytics.quality.pending_folder_count}작품)
              </button>
              <button
                type="button"
                class="btn btn-sm btn-cyber"
                onclick={() => {
                  appStore.restoreInitialTab = 'trash';
                  router.navigate('restore');
                }}
              >
                ♻️ 휴지통 ({analytics.quality.trash_total_count}건)
              </button>
            </div>
          </div>
        </div>
      {:else if activeTab === 'scale'}
        <div class="kpi-grid kpi-grid-4">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">누적 번역 한글 (원문 JP)</span>
            <strong class="kpi-val font-mono">{analytics.scale.kr_chars.toLocaleString()}자</strong>
            <span class="kpi-sub">원문 {analytics.scale.jp_chars.toLocaleString()}자 · 원고지 {analytics.scale.manuscript_count.toLocaleString()}매</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">물리 단행본 &amp; 서가</span>
            <strong class="kpi-val font-mono">{analytics.scale.books_count}권 · {analytics.scale.physical_volume.shelf_meters}m</strong>
            <span class="kpi-sub">A4 {analytics.scale.physical_volume.a4_pages.toLocaleString()}쪽 · {analytics.scale.physical_volume.weight_kg}kg</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">독서 속도별 완독 시간</span>
            <strong class="kpi-val font-mono">{analytics.scale.pace_standard_hours}h (표준)</strong>
            <span class="kpi-sub">속독 {analytics.scale.pace_fast_hours}h · 정독 {analytics.scale.pace_slow_hours}h</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">독서 루틴 시뮬레이션</span>
            <strong class="kpi-val font-mono">1h {analytics.scale.reading_routines.daily_1h_days}일</strong>
            <span class="kpi-sub">30분 {analytics.scale.reading_routines.daily_30m_days}일 · 주말 정주행 {analytics.scale.reading_routines.weekend_binge_weeks}주</span>
          </div>
        </div>

        <div class="kpi-grid">
          {#each analytics.scale.comparisons as cmp}
            <div class="kpi-card cyber-panel">
              <span class="kpi-lbl">{cmp.title}</span>
              <strong class="kpi-val font-mono">{cmp.ratio}{cmp.unit}</strong>
              <span class="kpi-sub">{analytics.scale.novel_fit_badge}</span>
            </div>
          {/each}
        </div>
      {:else}
        <div class="kpi-grid kpi-grid-4">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">처리 속도 (CPS)</span>
            <strong class="kpi-val font-mono">{analytics.performance.chars_per_sec_avg}자/s</strong>
            <span class="kpi-sub">피크 {analytics.performance.chars_per_sec_peak}자/s · 1화 {analytics.performance.est_sec_per_ep}s</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">실측 청킹 수율</span>
            <strong class="kpi-val font-mono">{Number(analytics.efficiency.confirmed_chars_per_call || 0).toLocaleString()}자/콜</strong>
            <span class="kpi-sub">호출당 {analytics.efficiency.confirmed_paras_per_call ?? 0}문단</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">실측 오류율</span>
            <strong class="kpi-val font-mono">{analytics.performance.retry_rate_pct}%</strong>
            <span class="kpi-sub">503 {analytics.performance.error_503_calls}회 · 429 {analytics.performance.error_429_calls}회</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">파이프라인 무결성</span>
            <strong class="kpi-val font-mono">{analytics.performance.pipeline_fidelity_pct}%</strong>
            <span class="kpi-sub">{analytics.performance.rpm_safety_badge} (DB I/O {analytics.performance.db_io_overhead_pct}%)</span>
          </div>
        </div>

        <div class="chart-card cyber-panel">
          <h3 class="card-heading font-hud">24시간 분당 번역 속도 곡선 (CPM)</h3>
          <EChart option={perfCurveOption} height={240} title="24시간 분당 속도 곡선" />
        </div>

        <div class="chart-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">엔진 성능 진단 요약</h3>
            <span class="cyber-badge badge-emerald font-hud">{analytics.performance.engine_grade}</span>
          </div>
          <p class="kpi-sub">{analytics.performance.recommendation}</p>
          <div class="mini-kpi-row font-mono">
            <span>파이프라인 상태: {analytics.performance.async_pipeline_health}</span>
            <span>추정 RPM 평균: {analytics.performance.rpm_usage_est} / 피크 {analytics.performance.rpm_peak_est}</span>
            <span>1,000자 처리 소요: {analytics.performance.est_sec_per_1k}s</span>
          </div>
        </div>
      {/if}
    {/if}
  </div>
</div>

<dialog
  bind:this={trendDialogEl}
  class="cyber-dialog dialog-wide"
  closedby="any"
  aria-labelledby="trend-zoom-title"
  use:cyberDialog={{
    lightDismiss: true,
    onClose: () => {
      trendZoomOpen = false;
    },
  }}
>
  <header class="zoom-head">
    <h1 id="trend-zoom-title" class="font-hud">일별 번역 활동 추이 심층 뷰어</h1>
    <div class="zoom-actions">
      <select class="cyber-select mini-sel" bind:value={period} aria-label="확대 기간">
        <option value="7">7일</option>
        <option value="14">14일</option>
        <option value="30">30일</option>
        <option value="90">90일</option>
        <option value="180">180일</option>
        <option value="all">전체</option>
      </select>
      <select class="cyber-select mini-sel" bind:value={zoomChartType} aria-label="차트 타입">
        <option value="area">Area</option>
        <option value="bar">Bar</option>
        <option value="spline">Spline</option>
        <option value="step">Step</option>
      </select>
      <button type="button" class="btn btn-xs" class:btn-emerald={showAvgLine} onclick={() => (showAvgLine = !showAvgLine)}>
        AVG 선
      </button>
      <button type="button" class="btn btn-xs" class:btn-amber={showPeakPoint} onclick={() => (showPeakPoint = !showPeakPoint)}>
        Peak 점
      </button>
      <button type="button" class="btn btn-xs" class:btn-purple={showWeekendBands} onclick={() => (showWeekendBands = !showWeekendBands)}>
        주말 밴드
      </button>
      <button type="button" class="btn btn-sm" onclick={() => exportPng(zoomChartComp)}>PNG</button>
      <button type="button" class="btn btn-sm" onclick={exportCsv}>CSV</button>
      <!-- svelte-ignore a11y_autofocus -->
      <button type="button" class="btn btn-sm btn-ghost" autofocus onclick={() => (trendZoomOpen = false)}>닫기</button>
    </div>
  </header>
  {#if hoveredPoint}
    <div class="inspector-hud font-mono">
      <span><strong>{hoveredPoint.label}</strong></span>
      <span>문단: {hoveredPoint.paragraphs.toLocaleString()}</span>
      <span>글자: {hoveredPoint.krChars.toLocaleString()}</span>
      <span>회차: {hoveredPoint.episodes.toLocaleString()}화</span>
      <span>밀도: {hoveredPoint.density.toLocaleString()}자/화</span>
      <span>RPD: {hoveredPoint.apiCalls}</span>
    </div>
  {/if}
  <div class="zoom-body">
    {#if trendZoomOpen}
      <EChart
        bind:this={zoomChartComp}
        option={zoomOption}
        height={480}
        title="확대 일별 번역 추이"
        onAxisHover={(idx) => (hoverIdx = idx)}
      />
    {/if}
  </div>
</dialog>

<style>
  .analytics-view {
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 12px;
    overflow: hidden;
  }

  .analytics-topbar {
    padding: 10px 14px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .source-switch,
  .scope-controls,
  .subtab-strip {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .scope-select {
    width: 210px;
  }

  .analytics-scroll {
    flex: 1;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 12px;
    padding-right: 4px;
  }

  .loading-wrap {
    padding: 40px;
    display: flex;
    justify-content: center;
  }

  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 10px;
  }

  .kpi-grid-4 {
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  }

  .kpi-grid-5 {
    grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
  }

  .kpi-card {
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .sub-metric {
    padding: 10px 12px;
    border-radius: var(--radius-sm);
    background: var(--surface-tile);
    border: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    gap: 3px;
  }

  .kpi-lbl {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-muted);
  }

  .kpi-val {
    font-size: 20px;
    font-weight: 800;
    color: var(--accent-cyan);
  }

  .kpi-sub {
    font-size: 12px;
    color: var(--text-secondary);
  }

  .rpd-deck,
  .chart-card,
  .table-card {
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 10px;
  }

  .card-heading {
    font-size: 14px;
    font-weight: 700;
  }

  .chart-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .chart-filters {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-wrap: wrap;
  }

  .mini-sel {
    width: auto;
    padding: 4px 8px;
    font-size: 12px;
  }

  .mini-search {
    width: 220px;
  }

  .two-charts {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
    gap: 12px;
  }

  .spectrum-track {
    height: 10px;
    border-radius: 999px;
    background: var(--surface-original);
    border: 1px solid var(--border-subtle);
    overflow: hidden;
  }

  .spectrum-fill {
    height: 100%;
    border-radius: 999px;
  }

  .fill-cyan {
    background: linear-gradient(90deg, var(--accent-blue), var(--accent-cyan));
  }

  .fill-emerald {
    background: linear-gradient(90deg, var(--accent-cyan), var(--accent-emerald));
  }

  .hygiene-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
    gap: 8px;
  }

  .mini-kpi-row {
    display: flex;
    justify-content: space-around;
    flex-wrap: wrap;
    gap: 8px;
    font-size: 12px;
    color: var(--text-secondary);
  }

  .table-scroll {
    max-height: 420px;
    overflow: auto;
  }

  .row-btns {
    display: inline-flex;
    gap: 4px;
  }

  .cyber-table {
    width: 100%;
    border-collapse: collapse;
    font-size: 12.5px;
  }

  .cyber-table th,
  .cyber-table td {
    padding: 8px 10px;
    border-bottom: 1px solid var(--border-subtle);
    text-align: left;
  }

  .cyber-table th {
    position: sticky;
    top: 0;
    background: var(--surface-original);
    color: var(--text-muted);
  }

  .zoom-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
    padding: 14px 18px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .zoom-head h1 {
    font-size: 16px;
  }

  .zoom-actions {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 6px;
  }

  .inspector-hud {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 14px;
    padding: 8px 18px;
    background: var(--surface-tile);
    border-bottom: 1px solid var(--border-subtle);
    font-size: 12px;
    color: var(--accent-cyan);
  }

  .zoom-body {
    padding: 16px 20px;
  }
</style>
