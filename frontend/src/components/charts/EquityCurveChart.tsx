import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface EquityPoint {
  readonly trading_day?: string;
  readonly date?: string;
  readonly day?: string;
  readonly dt?: string;
  readonly ts?: string;
  readonly equity?: number;
  readonly value?: number;
  readonly total?: number;
  readonly close?: number;
}

export interface EquityCurveChartProps {
  readonly equity?: readonly EquityPoint[];
  readonly capital?: number | null;
  readonly digits?: number;
  readonly height?: number;
}

function downsampleDaily(points: readonly EquityPoint[]) {
  const byDay = new Map<string, { day: string; equity: number; close: number | null }>();
  points.forEach((pt, idx) => {
    if (!pt || typeof pt !== 'object') return;
    const eq = isNum(pt.equity) ? pt.equity : isNum(pt.value) ? pt.value : isNum(pt.total) ? pt.total : null;
    if (eq == null) return;
    const rawDate = String(pt.trading_day || pt.date || pt.day || pt.dt || pt.ts || idx);
    const day = rawDate.slice(0, 10);
    const close = isNum(pt.close) ? pt.close : null;
    byDay.set(day, { day, equity: eq, close });
  });
  return Array.from(byDay.values());
}

export function EquityCurveChart({
  equity = [],
  capital,
  digits = 2,
  height = 300,
}: Readonly<EquityCurveChartProps>) {
  const daily = downsampleDaily(equity);

  const buildOption = useCallback(
    (p: ChartPalette) => {
      const hasClose = daily.some((d) => isNum(d.close));
      return {
        animationDuration: 280,
        grid: { left: 66, right: hasClose ? 54 : 20, top: 56, bottom: 44 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: { color: p.text, fontSize: 12, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        legend: {
          top: 0,
          left: 0,
          type: 'scroll',
          textStyle: { color: p.text2, fontSize: 11 },
        },
        xAxis: {
          type: 'category',
          data: daily.map((d) => d.day),
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        yAxis: [
          {
            type: 'value',
            name: '总权益',
            scale: true,
            nameTextStyle: { color: p.text3, fontSize: 11 },
            splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
            axisLabel: {
              color: p.text3,
              fontSize: 11,
              fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
              formatter: (v: number) => (Math.abs(v) >= 1e4 ? (v / 1e4).toFixed(1) + '万' : v.toFixed(0)),
            },
          },
          ...(hasClose
            ? [
                {
                  type: 'value',
                  name: '收盘价',
                  scale: true,
                  nameTextStyle: { color: p.text3, fontSize: 11 },
                  splitLine: { show: false },
                  axisLabel: {
                    color: p.text3,
                    fontSize: 11,
                    fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
                    formatter: (v: number) => v.toFixed(digits),
                  },
                },
              ]
            : []),
        ],
        dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 6, borderColor: p.border }],
        series: [
          {
            name: '策略总权益',
            type: 'line',
            yAxisIndex: 0,
            data: daily.map((d) => Number(d.equity.toFixed(2))),
            showSymbol: false,
            lineStyle: { width: 2.2, color: p.accent },
            itemStyle: { color: p.accent },
            areaStyle: {
              color: p.dark ? 'rgba(96,165,250,0.12)' : 'rgba(29,78,216,0.08)',
            },
            markLine: isNum(capital) && capital > 0
              ? {
                  silent: true,
                  symbol: ['none', 'none'],
                  data: [
                    {
                      yAxis: capital,
                      lineStyle: { color: p.text3, type: 'dotted' },
                      label: { formatter: '初始资金', color: p.text3, fontSize: 10 },
                    },
                  ],
                }
              : undefined,
          },
          ...(hasClose
            ? [
                {
                  name: '标的收盘价 (右轴)',
                  type: 'line',
                  yAxisIndex: 1,
                  data: daily.map((d) => d.close),
                  showSymbol: false,
                  lineStyle: { width: 1.5, type: 'dashed', color: p.warn },
                  itemStyle: { color: p.warn },
                },
              ]
            : []),
        ],
      };
    },
    [daily, capital, digits],
  );

  if (daily.length < 2) {
    return <StateEmpty title="暂无权益曲线" desc="后端未返回足够的权益点序列。" />;
  }

  return <BaseEChart buildOption={buildOption} height={height} ariaLabel="策略权益曲线图" />;
}
