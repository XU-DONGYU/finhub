import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface PortfolioEquityPoint {
  readonly date?: string;
  readonly equity?: number;
  readonly cash?: number;
  readonly holdings?: number;
}

export interface PortfolioLegSeries {
  readonly code: string;
  readonly name?: string;
  readonly equity_curve?: readonly PortfolioEquityPoint[];
}

export interface PortfolioEquityChartProps {
  readonly equity?: readonly PortfolioEquityPoint[];
  readonly legs?: readonly PortfolioLegSeries[];
  readonly capital?: number | null;
  readonly height?: number;
}

interface DailyPoint {
  readonly date: string;
  readonly portfolio: number;
  readonly legs: Record<string, number | null>;
}

function toDaily(
  equity: readonly PortfolioEquityPoint[],
  legs: readonly PortfolioLegSeries[],
): DailyPoint[] {
  const portfolioByDate = new Map<string, number>();
  equity.forEach((point, index) => {
    if (!isNum(point.equity)) return;
    const date = String(point.date || index).slice(0, 10);
    portfolioByDate.set(date, point.equity);
  });
  const legByDate = legs.map((leg) => {
    const map = new Map<string, number>();
    (leg.equity_curve || []).forEach((point, index) => {
      if (!isNum(point.equity)) return;
      map.set(String(point.date || index).slice(0, 10), point.equity);
    });
    return { code: leg.code, map };
  });
  return Array.from(portfolioByDate.entries()).map(([date, portfolio]) => {
    const values: Record<string, number | null> = {};
    legByDate.forEach(({ code, map }) => {
      values[code] = map.has(date) ? (map.get(date) as number) : null;
    });
    return { date, portfolio, legs: values };
  });
}

export function PortfolioEquityChart({
  equity = [],
  legs = [],
  capital,
  height = 320,
}: Readonly<PortfolioEquityChartProps>) {
  const daily = toDaily(equity, legs);
  const legColors = ['#C62828', '#15803D', '#B45309'];

  const buildOption = useCallback(
    (p: ChartPalette) => {
      const dates = daily.map((point) => point.date);
      const series = [
        {
          name: '组合联合净值（归一化净值）',
          type: 'line',
          data: daily.map((point) => Number(point.portfolio.toFixed(2))),
          showSymbol: false,
          smooth: false,
          lineStyle: { width: 2.4, color: p.accent },
          itemStyle: { color: p.accent },
          areaStyle: { color: p.dark ? 'rgba(96,165,250,0.12)' : 'rgba(29,78,216,0.08)' },
          markLine: isNum(capital) && capital > 0
            ? {
                silent: true,
                symbol: ['none', 'none'],
                data: [{
                  yAxis: capital,
                  lineStyle: { color: p.text3, type: 'dotted' },
                  label: { formatter: '初始资金', color: p.text3, fontSize: 10 },
                }],
              }
            : undefined,
        },
        ...legs.map((leg, index) => ({
          name: leg.name ? `${leg.code} ${leg.name}` : leg.code,
          type: 'line',
          data: dates.map((date) => {
            const value = daily.find((point) => point.date === date)?.legs[leg.code];
            return isNum(value) ? Number(value.toFixed(2)) : null;
          }),
          showSymbol: false,
          smooth: false,
          connectNulls: true,
          lineStyle: {
            width: 1.35,
            type: 'dashed',
            color: legColors[index % legColors.length],
          },
          itemStyle: { color: legColors[index % legColors.length] },
        })),
      ];
      return {
        animationDuration: 280,
        grid: { left: 68, right: 24, top: 56, bottom: 52 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: {
            color: p.text,
            fontSize: 12,
            fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
          },
          valueFormatter: (value: unknown) =>
            isNum(value) ? '¥' + Number(value).toLocaleString('zh-CN', { maximumFractionDigits: 0 }) : '—',
        },
        legend: {
          top: 0,
          left: 0,
          type: 'scroll',
          textStyle: { color: p.text2, fontSize: 11 },
        },
        xAxis: {
          type: 'category',
          data: dates,
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: {
            color: p.text3,
            fontSize: 11,
            fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
          },
        },
        yAxis: {
          type: 'value',
          name: '组合权益',
          scale: true,
          nameTextStyle: { color: p.text3, fontSize: 11 },
          splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
          axisLabel: {
            color: p.text3,
            fontSize: 11,
            fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
            formatter: (value: number) =>
              Math.abs(value) >= 1e4 ? (value / 1e4).toFixed(1) + '万' : value.toFixed(0),
          },
        },
        dataZoom: [
          { type: 'inside' },
          { type: 'slider', height: 18, bottom: 6, borderColor: p.border },
        ],
        series,
      };
    },
    [daily, legs, capital],
  );

  if (daily.length < 2) {
    return <StateEmpty title="暂无组合净值曲线" desc="请选择 2~3 只 ETF 并运行组合回测。" />;
  }
  return (
    <BaseEChart
      buildOption={buildOption}
      height={height}
      ariaLabel="ETF 组合联合净值（归一化净值）与单腿净值对比图"
    />
  );
}
