import { useEffect, useRef } from 'react';
import * as echarts from 'echarts/core';
import { LineChart, BarChart, HeatmapChart, CustomChart, TreemapChart } from 'echarts/charts';
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  VisualMapComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { EChartsCoreOption } from 'echarts/core';
import { useTheme } from '@/hooks/useTheme';

echarts.use([
  LineChart,
  BarChart,
  HeatmapChart,
  CustomChart,
  TreemapChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  DataZoomComponent,
  MarkLineComponent,
  MarkAreaComponent,
  VisualMapComponent,
  CanvasRenderer,
]);

export interface ChartPalette {
  readonly dark: boolean;
  readonly text: string;
  readonly text2: string;
  readonly text3: string;
  readonly border: string;
  readonly surface: string;
  readonly accent: string;
  readonly up: string;
  readonly down: string;
  readonly warn: string;
  readonly tooltipBg: string;
}

export function getChartPalette(dark: boolean): ChartPalette {
  return dark
    ? {
        dark: true,
        text: '#E6EDF3',
        text2: '#B3C0CF',
        text3: '#8B949E',
        border: '#26303D',
        surface: '#151B23',
        accent: '#60A5FA',
        up: '#F87171',
        down: '#4ADE80',
        warn: '#FBBF24',
        tooltipBg: 'rgba(21, 27, 35, 0.96)',
      }
    : {
        dark: false,
        text: '#111827',
        text2: '#475569',
        text3: '#64748B',
        border: '#E2E8F0',
        surface: '#FFFFFF',
        accent: '#1D4ED8',
        up: '#C62828',
        down: '#15803D',
        warn: '#B45309',
        tooltipBg: 'rgba(255, 255, 255, 0.96)',
      };
}

export interface BaseEChartProps {
  readonly buildOption: (palette: ChartPalette) => EChartsCoreOption;
  readonly height?: number;
  readonly className?: string;
  readonly ariaLabel?: string;
  readonly onChartClick?: (params: unknown) => void;
}

export function BaseEChart({
  buildOption,
  height = 300,
  className = '',
  ariaLabel,
  onChartClick,
}: Readonly<BaseEChartProps>) {
  const { resolvedDark } = useTheme();
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const clickRef = useRef(onChartClick);
  clickRef.current = onChartClick;

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = echarts.init(el, undefined, { renderer: 'canvas' });
    instanceRef.current = chart;

    chart.on('click', (params: unknown) => {
      clickRef.current?.(params);
    });

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(el);

    return () => {
      ro.disconnect();
      chart.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = instanceRef.current;
    if (!chart) return;
    const palette = getChartPalette(resolvedDark);
    const option = buildOption(palette);
    chart.setOption(option, { notMerge: true, lazyUpdate: false });
  }, [buildOption, resolvedDark]);

  return (
    <div
      ref={containerRef}
      role="img"
      aria-label={ariaLabel}
      style={{ height: `${height}px` }}
      className={`w-full select-none ${className}`}
    />
  );
}
