import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface ForceDef {
  readonly id: string;
  readonly short_name?: string;
  readonly name?: string;
  readonly color?: string;
}

export interface MainForceTrendChartProps {
  readonly dates?: readonly string[];
  readonly forces?: Record<string, readonly (number | null)[]>;
  readonly benchmark?: { readonly name?: string; readonly close?: readonly (number | null)[] } | null;
  readonly definitions?: readonly ForceDef[];
  readonly selectedForce?: string;
  readonly showBenchmark?: boolean;
  readonly height?: number;
}

const DEFAULT_DEFS: readonly ForceDef[] = [
  { id: 'national_team', short_name: '国家队/汇金', color: '#dc2626' },
  { id: 'bank_insurer', short_name: '银行/险资/社保', color: '#2563eb' },
  { id: 'institution', short_name: '机构/公募', color: '#059669' },
  { id: 'hot_money', short_name: '活跃游资', color: '#d97706' },
];

export function MainForceTrendChart({
  dates = [],
  forces = {},
  benchmark = null,
  definitions = [],
  selectedForce = 'all',
  showBenchmark = true,
  height = 310,
}: Readonly<MainForceTrendChartProps>) {
  const n = dates.length;
  const defs = definitions.length ? definitions : DEFAULT_DEFS;
  const activeDefs = selectedForce && selectedForce !== 'all' ? defs.filter((d) => d.id === selectedForce) : defs;

  const buildOption = useCallback(
    (p: ChartPalette) => {
      const series: Record<string, unknown>[] = [];
      let benchPct: (number | null)[] | null = null;
      if (showBenchmark && benchmark && Array.isArray(benchmark.close)) {
        const base = benchmark.close.find((c) => isNum(c) && c > 0);
        if (base) {
          benchPct = benchmark.close.map((c) => (isNum(c) ? Number((((c - base) / base) * 100).toFixed(2)) : null));
        }
      }

      if (activeDefs.length === 1) {
        const d = activeDefs[0];
        const raw = Array.isArray(forces[d.id]) ? forces[d.id] : [];
        let acc = 0;
        const daily: number[] = [];
        const cum: number[] = [];
        for (let i = 0; i < n; i += 1) {
          const v = isNum(raw[i]) ? Number(((raw[i] as number) / 1e8).toFixed(2)) : 0;
          daily.push(v);
          acc += v;
          cum.push(Number(acc.toFixed(2)));
        }
        series.push({
          name: '当日净流入(亿)',
          type: 'bar',
          yAxisIndex: 0,
          data: daily.map((v) => ({
            value: v,
            itemStyle: { color: v >= 0 ? p.up : p.down, opacity: 0.45 },
          })),
        });
        series.push({
          name: `${d.short_name || d.name || d.id} 累计(亿)`,
          type: 'line',
          yAxisIndex: 0,
          data: cum,
          showSymbol: false,
          lineStyle: { width: 2.2, color: d.color || p.accent },
          itemStyle: { color: d.color || p.accent },
        });
      } else {
        activeDefs.forEach((d) => {
          const raw = Array.isArray(forces[d.id]) ? forces[d.id] : [];
          let acc = 0;
          const cum: number[] = [];
          for (let i = 0; i < n; i += 1) {
            const v = isNum(raw[i]) ? (raw[i] as number) / 1e8 : 0;
            acc += v;
            cum.push(Number(acc.toFixed(2)));
          }
          series.push({
            name: d.short_name || d.name || d.id,
            type: 'line',
            yAxisIndex: 0,
            data: cum,
            showSymbol: false,
            lineStyle: { width: 2, color: d.color || p.accent },
            itemStyle: { color: d.color || p.accent },
          });
        });
      }

      if (benchPct) {
        series.push({
          name: '沪深300累计%',
          type: 'line',
          yAxisIndex: 1,
          data: benchPct,
          showSymbol: false,
          lineStyle: { width: 1.5, type: 'dashed', color: p.text3 },
          itemStyle: { color: p.text3 },
        });
      }

      return {
        animationDuration: 260,
        grid: { left: 56, right: benchPct ? 52 : 20, top: 58, bottom: 42 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: { color: p.text, fontSize: 12, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        legend: { top: 0, left: 0, type: 'scroll', textStyle: { color: p.text2, fontSize: 11 } },
        xAxis: {
          type: 'category',
          data: [...dates],
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        yAxis: [
          {
            type: 'value',
            name: '亿元',
            nameTextStyle: { color: p.text3, fontSize: 11 },
            splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
            axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
          },
          ...(benchPct
            ? [
                {
                  type: 'value',
                  name: '沪深300%',
                  nameTextStyle: { color: p.text3, fontSize: 11 },
                  splitLine: { show: false },
                  axisLabel: {
                    color: p.text3,
                    fontSize: 11,
                    fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
                    formatter: (v: number) => (v > 0 ? '+' : '') + v.toFixed(1) + '%',
                  },
                },
              ]
            : []),
        ],
        dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 6, borderColor: p.border }],
        series,
      };
    },
    [dates, forces, benchmark, activeDefs, showBenchmark, n],
  );

  if (!n) {
    return <StateEmpty title="暂无主力资金趋势数据" />;
  }

  return <BaseEChart buildOption={buildOption} height={height} ariaLabel="主力资金累计流向趋势图" />;
}
