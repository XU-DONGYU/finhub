import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface PriceChannelChartProps {
  readonly dates?: readonly string[];
  readonly close?: readonly (number | null)[];
  readonly ma60?: readonly (number | null)[];
  readonly atrUpper?: readonly (number | null)[];
  readonly atrLower?: readonly (number | null)[];
  readonly digits?: number;
  readonly height?: number;
}

export function PriceChannelChart({
  dates = [],
  close = [],
  ma60 = [],
  atrUpper = [],
  atrLower = [],
  digits = 2,
  height = 280,
}: Readonly<PriceChannelChartProps>) {
  const numericClose = close.filter(isNum);
  const n = Math.max(dates.length, close.length);

  const buildOption = useCallback(
    (p: ChartPalette) => {
      const hasBand = atrUpper.some(isNum) && atrLower.some(isNum);
      const bandWidth = atrUpper.map((u, idx) => {
        const l = atrLower[idx];
        return isNum(u) && isNum(l) ? Number((u - l).toFixed(digits + 2)) : null;
      });
      return {
        animationDuration: 280,
        grid: { left: 52, right: 20, top: 34, bottom: 44 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: { color: p.text, fontSize: 12, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
          valueFormatter: (val: unknown) => (isNum(val) ? val.toFixed(digits) : '—'),
        },
        legend: {
          top: 2,
          left: 0,
          textStyle: { color: p.text2, fontSize: 11 },
          itemWidth: 14,
          itemHeight: 8,
        },
        xAxis: {
          type: 'category',
          data: dates.length ? [...dates] : close.map((_, i) => String(i + 1)),
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        yAxis: {
          type: 'value',
          scale: true,
          splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
          axisLabel: {
            color: p.text3,
            fontSize: 11,
            fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
            formatter: (v: number) => v.toFixed(digits),
          },
        },
        dataZoom: [{ type: 'inside' }, { type: 'slider', height: 18, bottom: 6, borderColor: p.border }],
        series: [
          ...(hasBand
            ? [
                {
                  name: 'ATR下轨',
                  type: 'line',
                  data: [...atrLower],
                  stack: 'atr-band',
                  symbol: 'none',
                  lineStyle: { opacity: 0 },
                  tooltip: { show: false },
                  silent: true,
                },
                {
                  name: 'ATR通道',
                  type: 'line',
                  data: bandWidth,
                  stack: 'atr-band',
                  symbol: 'none',
                  lineStyle: { opacity: 0 },
                  areaStyle: { color: p.dark ? 'rgba(96,165,250,0.14)' : 'rgba(29,78,216,0.10)' },
                  tooltip: { show: false },
                  silent: true,
                },
              ]
            : []),
          ...(ma60.some(isNum)
            ? [
                {
                  name: 'MA60',
                  type: 'line',
                  data: [...ma60],
                  smooth: false,
                  symbol: 'none',
                  lineStyle: { width: 1.5, type: 'dashed', color: p.warn },
                },
              ]
            : []),
          {
            name: '收盘价',
            type: 'line',
            data: [...close],
            smooth: false,
            showSymbol: false,
            symbolSize: 5,
            lineStyle: { width: 2, color: p.accent },
            itemStyle: { color: p.accent },
          },
        ],
      };
    },
    [dates, close, ma60, atrUpper, atrLower, digits],
  );

  if (n < 2 || numericClose.length < 2) {
    return <StateEmpty title="暂无价格序列" desc="后端未返回足够的价格序列用于绘制走势图。" />;
  }

  return <BaseEChart buildOption={buildOption} height={height} ariaLabel="收盘价与 ATR 通道走势图" />;
}
