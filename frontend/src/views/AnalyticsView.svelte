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
  import { translationsStore } from '../stores/translations.svelte';
  import { toast } from '../lib/toast.svelte';
  import { theme } from '../lib/fx/theme.svelte';
  import { cyberDialog } from '../lib/dialog';
  import EChart from '../components/charts/EChart.svelte';
  import DotMatrixLoader from '../lib/fx/DotMatrixLoader.svelte';

  type SourceMode = 'translation' | 'decisions';
  type AnalyticsTab = 'activity' | 'novels' | 'quality' | 'scale' | 'performance';
  type MetricType = 'count' | 'kr_chars' | 'episodes' | 'api_calls';
  type TrendPeriod = '7' | '14' | '30' | '90' | 'all';
  type TrendMode = 'daily' | 'weekly' | 'monthly';

  let source = $state<SourceMode>('translation');
  let activeTab = $state<AnalyticsTab>('activity');
  let selectedFolder = $state('__all__');
  let period = $state<TrendPeriod>('14');
  let metric = $state<MetricType>('count');
  let trendMode = $state<TrendMode>('daily');

  let loading = $state(false);
  let analytics = $state<AnalyticsResponse | null>(null);
  let decisionsAnalytics = $state<DecisionsAnalyticsResponse | null>(null);

  // Novel drilldown
  let novelFilter = $state('');
  let drilldownNovel = $state<NovelAnalyticsResponse | null>(null);
  let loadingDrilldown = $state(false);

  // Expanded Trend Chart Modal (<dialog>)
  let trendDialogEl: HTMLDialogElement | undefined = $state();
  let trendZoomOpen = $state(false);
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
      decisionsAnalytics = await apiGet<DecisionsAnalyticsResponse>('/api/decisions/analytics');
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
    void loadTranslationAnalytics();
    if (translationsStore.folders.length === 0) {
      void translationsStore.loadTreeSummary();
    }
  });

  $effect(() => {
    const el = trendDialogEl;
    if (!el) return;
    if (trendZoomOpen && !el.open) el.showModal();
    else if (!trendZoomOpen && el.open) el.close();
  });

  function switchSource(next: SourceMode) {
    source = next;
    if (next === 'decisions' && !decisionsAnalytics) {
      void loadDecisionsAnalytics();
    } else if (next === 'translation' && !analytics) {
      void loadTranslationAnalytics();
    }
  }

  // Aggregated trend rows
  const processedTrends = $derived.by(() => {
    const raw = analytics?.activity?.daily_trends || [];
    let sliced: DailyTrendItem[] = raw;
    if (period !== 'all') {
      const n = Number(period);
      sliced = raw.slice(-n);
    }
    if (trendMode === 'daily') {
      return sliced.map((d) => ({
        label: d.date,
        value: Number((metric === 'api_calls' ? d.api_calls : d[metric]) || 0),
        ma7: Number(
          (metric === 'count'
            ? d.ma7_count
            : metric === 'kr_chars'
              ? d.ma7_chars
              : metric === 'episodes'
                ? d.ma7_episodes
                : d.ma7_api_calls) || 0
        ),
      }));
    }

    const buckets = new Map<string, number>();
    for (const d of sliced) {
      const dt = new Date(`${d.date}T00:00:00`);
      let key = d.date.slice(0, 7);
      if (trendMode === 'weekly') {
        const day = dt.getDay();
        const monday = new Date(dt);
        monday.setDate(dt.getDate() - ((day + 6) % 7));
        key = monday.toISOString().slice(0, 10);
      }
      const val = Number((metric === 'api_calls' ? d.api_calls : d[metric]) || 0);
      buckets.set(key, (buckets.get(key) || 0) + val);
    }
    return Array.from(buckets.entries()).map(([label, value]) => ({
      label,
      value,
      ma7: value,
    }));
  });

  const textColor = $derived(theme.resolvedScheme === 'dark' ? '#cbd5e1' : '#334155');
  const gridLineColor = $derived(
    theme.resolvedScheme === 'dark' ? 'rgba(51, 65, 85, 0.55)' : 'rgba(148, 163, 184, 0.35)'
  );

  const dailyOption = $derived.by<EChartsCoreOption>(() => {
    const labels = processedTrends.map((t) => t.label);
    const values = processedTrends.map((t) => t.value);
    const ma7s = processedTrends.map((t) => t.ma7);
    const unitLabel =
      metric === 'count' ? '문단' : metric === 'kr_chars' ? '글자' : metric === 'episodes' ? '회차' : 'API 호출';

    return {
      tooltip: { trigger: 'axis', axisPointer: { type: 'cross' } },
      legend: { data: [unitLabel, '7일 이동평균'], textStyle: { color: textColor } },
      grid: { left: 52, right: 20, top: 34, bottom: 52 },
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
        {
          name: unitLabel,
          type: 'bar',
          data: values,
          itemStyle: { color: '#00f2fe', borderRadius: [4, 4, 0, 0] },
        },
        ...(trendMode === 'daily'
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
    return {
      tooltip: { trigger: 'axis' },
      grid: { left: 50, right: 16, top: 18, bottom: 32 },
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
          type: 'line',
          smooth: true,
          areaStyle: { color: 'rgba(0, 242, 254, 0.14)' },
          lineStyle: { color: '#00f2fe', width: 2 },
          data: eps.map((e) => e.char_count),
        },
      ],
    };
  });

  const decisionsDailyOption = $derived.by<EChartsCoreOption>(() => {
    const series = decisionsAnalytics?.daily_series || [];
    return {
      tooltip: { trigger: 'axis' },
      legend: { data: ['API 호출', '히트 건수', 'DB 반영'], textStyle: { color: textColor } },
      grid: { left: 48, right: 18, top: 32, bottom: 30 },
      xAxis: {
        type: 'category',
        data: series.map((d) => String(d.quota_date || '')),
        axisLabel: { color: textColor, fontSize: 11 },
      },
      yAxis: {
        type: 'value',
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: gridLineColor } },
      },
      series: [
        { name: 'API 호출', type: 'bar', data: series.map((d) => Number(d.total_calls || 0)), itemStyle: { color: '#00f2fe' } },
        { name: '히트 건수', type: 'bar', data: series.map((d) => Number(d.hits_count || 0)), itemStyle: { color: '#f59e0b' } },
        { name: 'DB 반영', type: 'line', smooth: true, data: series.map((d) => Number(d.applied_count || 0)), itemStyle: { color: '#10b981' } },
      ],
    };
  });

  const filteredNovels = $derived.by(() => {
    const list = analytics?.novels || [];
    const q = novelFilter.trim().toLowerCase();
    if (!q) return list;
    return list.filter((n) => n.name.toLowerCase().includes(q));
  });

  function exportCsv() {
    const rows = analytics?.activity?.daily_trends || [];
    if (rows.length === 0) return;
    const header = 'date,paragraphs,kr_chars,episodes,api_calls\n';
    const body = rows
      .map((r) => `${r.date},${r.count},${r.kr_chars},${r.episodes},${r.api_calls ?? ''}`)
      .join('\n');
    const blob = new Blob([header + body], { type: 'text/csv;charset=utf-8;' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `lanovel_analytics_${new Date().toISOString().slice(0, 10)}.csv`;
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
    {/if}
  </header>

  <div class="analytics-scroll">
    {#if loading && ((source === 'translation' && !analytics) || (source === 'decisions' && !decisionsAnalytics))}
      <div class="loading-wrap cyber-panel">
        <DotMatrixLoader label="통계 엔진 벡터 집계 중..." />
      </div>
    {:else if source === 'decisions' && decisionsAnalytics}
      {@const ds = decisionsAnalytics.summary}
      <div class="kpi-grid">
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">누적 API 호출</span>
          <strong class="kpi-val font-mono">{Number(ds.total_calls || 0).toLocaleString()}</strong>
          <span class="kpi-sub">성공률 {ds.success_rate_pct}%</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">오늘 (현재 주기)</span>
          <strong class="kpi-val font-mono">{ds.current_cycle?.total_calls ?? 0} / {ds.quota_limit}</strong>
          <span class="kpi-sub">잔여 {ds.current_cycle?.remaining_rpd ?? 0} RPD</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">처리 문항 / 히트</span>
          <strong class="kpi-val font-mono">{Number(ds.total_items_processed || 0).toLocaleString()} / {Number(ds.total_hits || 0).toLocaleString()}</strong>
          <span class="kpi-sub">히트율 {ds.hit_rate_pct}%</span>
        </div>
        <div class="kpi-card cyber-panel">
          <span class="kpi-lbl">평균 응답 속도</span>
          <strong class="kpi-val font-mono">{Math.round(Number(ds.avg_latency_ms || 0))}ms</strong>
          <span class="kpi-sub">DB 반영 {ds.evaluations?.applied ?? 0}건</span>
        </div>
      </div>

      <div class="chart-card cyber-panel">
        <h3 class="card-heading font-hud">일별 Decisions 호출 &amp; DB 반영 추이</h3>
        <EChart option={decisionsDailyOption} height={280} title="Decisions 일별 추이" />
      </div>

      <div class="table-card cyber-panel">
        <h3 class="card-heading font-hud">모듈별 성과 요약</h3>
        <table class="cyber-table">
          <thead>
            <tr>
              <th>모듈</th>
              <th>총 판정</th>
              <th>히트</th>
              <th>DB 반영</th>
              <th>대기</th>
            </tr>
          </thead>
          <tbody>
            {#each decisionsAnalytics.by_module as mod}
              <tr>
                <td><strong>{mod.module_title || mod.module_key}</strong></td>
                <td class="font-mono">{mod.total_evaluations ?? 0}</td>
                <td class="font-mono">{mod.hits ?? 0}</td>
                <td class="font-mono">{mod.applied ?? 0}</td>
                <td class="font-mono">{mod.pending ?? 0}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else if source === 'translation' && analytics}
      {#if activeTab === 'activity'}
        <div class="kpi-grid">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">오늘 번역 실적</span>
            <strong class="kpi-val font-mono">{analytics.summary.today_episodes}화 · {analytics.summary.today_paragraphs.toLocaleString()}</strong>
            <span class="kpi-sub">{analytics.summary.today_kr_chars.toLocaleString()}자 ({analytics.summary.reset_note})</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">최근 7일 / 연속일</span>
            <strong class="kpi-val font-mono">{analytics.activity.last_7d_episodes}화 · {analytics.activity.streak_days}일 연속</strong>
            <span class="kpi-sub">{analytics.activity.last_7d_chars.toLocaleString()}자</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">최고 기록일</span>
            <strong class="kpi-val font-mono">{analytics.activity.peak_count.toLocaleString()}문단</strong>
            <span class="kpi-sub">{analytics.activity.peak_date} ({analytics.activity.peak_episodes_count}화)</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">확정 실측 RPD 누적</span>
            <strong class="kpi-val font-mono">{Number(analytics.rpd_stats?.total_calls || 0).toLocaleString()}회</strong>
            <span class="kpi-sub">일평균 {analytics.rpd_stats?.avg_rpd ?? 0} RPD · 성공률 {analytics.rpd_stats?.success_rate_pct ?? 0}%</span>
          </div>
        </div>

        <div class="chart-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">일별 번역 활동 추이</h3>
            <div class="chart-filters">
              <select class="cyber-select mini-sel" bind:value={period}>
                <option value="7">최근 7일</option>
                <option value="14">최근 14일</option>
                <option value="30">최근 30일</option>
                <option value="90">최근 90일</option>
                <option value="all">전체 기간</option>
              </select>
              <select class="cyber-select mini-sel" bind:value={metric}>
                <option value="count">문단 수</option>
                <option value="kr_chars">글자 수</option>
                <option value="episodes">회차 수</option>
                <option value="api_calls">실측 API 호출</option>
              </select>
              <select class="cyber-select mini-sel" bind:value={trendMode}>
                <option value="daily">일별</option>
                <option value="weekly">주별</option>
                <option value="monthly">월별</option>
              </select>
              <button type="button" class="btn btn-xs" onclick={() => exportPng(dailyChartComp)}>PNG</button>
              <button type="button" class="btn btn-xs" onclick={exportCsv}>CSV</button>
              <button type="button" class="btn btn-xs btn-cyber" onclick={() => (trendZoomOpen = true)}>⛶ 크게 보기</button>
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
      {:else if activeTab === 'novels'}
        <div class="table-card cyber-panel">
          <div class="chart-toolbar">
            <h3 class="card-heading font-hud">작품별 분량 랭킹 (상위 5편 비중 {analytics.novels_meta.top5_share_pct}%)</h3>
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
                  <th>한글 글자 수</th>
                  <th>비중</th>
                  <th>드릴다운</th>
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
                    <td class="font-mono">{n.total_chars.toLocaleString()}</td>
                    <td class="font-mono">{n.share_pct}%</td>
                    <td>
                      <button type="button" class="btn btn-xs btn-cyber" onclick={() => void openNovelDrilldown(n.name)}>
                        스파크라인
                      </button>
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
                [{drilldownNovel.novel_name}] 회차별 분량 스파크라인 (적용률 {drilldownNovel.applied_pct}%)
              </h3>
              <span class="font-mono">평균 {drilldownNovel.avg_chars_per_ep.toLocaleString()}자 / 화</span>
            </div>
            <EChart option={novelSparklineOption} height={240} title="작품 회차 분량" />
          </div>
        {/if}
      {:else if activeTab === 'quality'}
        <div class="two-charts">
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">종합 데이터 건강도</h3>
            <EChart option={healthGaugeOption} height={230} title="건강도 게이지" />
            <div class="mini-kpi-row font-mono">
              <span>정상률 {analytics.quality.normal_rate}%</span>
              <span>빈 번역 {analytics.quality.empty_count}건</span>
              <span>적용률 {analytics.quality.applied_rate}%</span>
              <span>휴지통 {analytics.quality.trash_total_count}건</span>
            </div>
          </div>
          <div class="chart-card cyber-panel">
            <h3 class="card-heading font-hud">단락 길이 5구간 분포</h3>
            <EChart option={lengthDistOption} height={260} title="단락 길이 분포" />
          </div>
        </div>
      {:else if activeTab === 'scale'}
        <div class="kpi-grid">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">누적 번역 한글</span>
            <strong class="kpi-val font-mono">{analytics.scale.kr_chars.toLocaleString()}자</strong>
            <span class="kpi-sub">원고지 {analytics.scale.manuscript_count.toLocaleString()}매 · 단행본 {analytics.scale.books_count}권</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">표준 정독 소요 시간</span>
            <strong class="kpi-val font-mono">{analytics.scale.reading_hours}시간</strong>
            <span class="kpi-sub">하루 1시간 기준 {analytics.scale.reading_routines.daily_1h_days}일</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">물리 책장 환산</span>
            <strong class="kpi-val font-mono">{analytics.scale.physical_volume.shelf_meters}m</strong>
            <span class="kpi-sub">A4 {analytics.scale.physical_volume.a4_pages.toLocaleString()}쪽 · {analytics.scale.physical_volume.weight_kg}kg</span>
          </div>
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">회차당 분량 밀도</span>
            <strong class="kpi-val font-mono">{analytics.summary.avg_chars_per_episode.toLocaleString()}자</strong>
            <span class="kpi-sub">{analytics.scale.novel_fit_badge}</span>
          </div>
        </div>

        <div class="kpi-grid">
          {#each analytics.scale.comparisons as cmp}
            <div class="kpi-card cyber-panel">
              <span class="kpi-lbl">{cmp.title}</span>
              <strong class="kpi-val font-mono">{cmp.ratio}{cmp.unit}</strong>
            </div>
          {/each}
        </div>
      {:else}
        <div class="kpi-grid">
          <div class="kpi-card cyber-panel">
            <span class="kpi-lbl">엔진 등급</span>
            <strong class="kpi-val font-mono">{analytics.performance.engine_grade}</strong>
            <span class="kpi-sub">평균 {analytics.performance.chars_per_sec_avg}자/s · 피크 {analytics.performance.chars_per_sec_peak}자/s</span>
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
            <span class="kpi-lbl">오늘 평균 수율</span>
            <strong class="kpi-val font-mono">{Number(analytics.efficiency.today_chars_per_call || 0).toLocaleString()}자/콜</strong>
            <span class="kpi-sub">오늘 API {analytics.efficiency.today_api_calls ?? 0}회</span>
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
      <button type="button" class="btn btn-sm" onclick={() => exportPng(zoomChartComp)}>PNG 저장</button>
      <button type="button" class="btn btn-sm" onclick={exportCsv}>CSV 저장</button>
      <button type="button" class="btn btn-sm btn-ghost" onclick={() => (trendZoomOpen = false)}>닫기</button>
    </div>
  </header>
  <div class="zoom-body">
    {#if trendZoomOpen}
      <EChart bind:this={zoomChartComp} option={dailyOption} height={500} title="확대 일별 번역 추이" />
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
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 10px;
  }

  .kpi-card {
    padding: 14px 16px;
    display: flex;
    flex-direction: column;
    gap: 4px;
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
    padding: 14px 18px;
    border-bottom: 1px solid var(--border-cyber);
    background: var(--surface-original);
  }

  .zoom-head h1 {
    font-size: 16px;
  }

  .zoom-actions {
    display: flex;
    gap: 8px;
  }

  .zoom-body {
    padding: 16px 20px;
  }
</style>
