<script lang="ts">
  import { onMount } from 'svelte';
  import * as echarts from 'echarts/core';
  import { BarChart, LineChart, GaugeChart } from 'echarts/charts';
  import {
    GridComponent,
    TooltipComponent,
    LegendComponent,
    DataZoomComponent,
    MarkLineComponent,
    MarkAreaComponent,
    MarkPointComponent,
  } from 'echarts/components';
  import { CanvasRenderer } from 'echarts/renderers';
  import type { EChartsCoreOption, EChartsType } from 'echarts/core';
  import { theme } from '../../lib/fx/theme.svelte';

  echarts.use([
    BarChart,
    LineChart,
    GaugeChart,
    GridComponent,
    TooltipComponent,
    LegendComponent,
    DataZoomComponent,
    MarkLineComponent,
    MarkAreaComponent,
    MarkPointComponent,
    CanvasRenderer,
  ]);

  let {
    option,
    height = 240,
    title = 'chart',
    onAxisHover,
  }: {
    option: EChartsCoreOption;
    height?: number;
    title?: string;
    onAxisHover?: (dataIndex: number | null) => void;
  } = $props();

  let containerEl: HTMLDivElement | undefined = $state();
  let chart: EChartsType | null = null;

  export function getDataUrl(): string | null {
    if (!chart) return null;
    return chart.getDataURL({
      type: 'png',
      pixelRatio: 2,
      backgroundColor: theme.resolvedScheme === 'dark' ? '#080c16' : '#f8fafc',
    });
  }

  onMount(() => {
    const el = containerEl;
    if (!el) return;

    const initChart = () => {
      if (chart) chart.dispose();
      chart = echarts.init(el, undefined, { renderer: 'canvas' });
      chart.setOption(option, true);
      chart.on('updateAxisPointer', (event: unknown) => {
        const ev = event as { axesInfo?: Array<{ value?: number }> };
        const idx = ev?.axesInfo?.[0]?.value;
        onAxisHover?.(typeof idx === 'number' && Number.isFinite(idx) ? idx : null);
      });
      chart.on('globalout', () => {
        onAxisHover?.(null);
      });
    };

    initChart();

    const ro = new ResizeObserver(() => {
      chart?.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart?.dispose();
      chart = null;
    };
  });

  $effect(() => {
    void theme.resolvedScheme;
    if (chart && option) {
      chart.setOption(option, true);
    }
  });
</script>

<div
  bind:this={containerEl}
  class="echart-box"
  style:height={`${height}px`}
  role="img"
  aria-label={title}
></div>

<style>
  .echart-box {
    width: 100%;
    min-width: 0;
  }
</style>
