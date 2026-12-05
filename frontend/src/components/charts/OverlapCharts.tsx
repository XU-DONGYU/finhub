import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface OverlapSetBarProps {
  readonly aName?: string;
  readonly bName?: string;
  readonly onlyA?: number | null;
  readonly inter?: number | null;
  readonly onlyB?: number | null;
}

export function OverlapSetBar({
  aName = 'A',
  bName = 'B',
  onlyA = 0,
  inter = 0,
  onlyB = 0,
}: Readonly<OverlapSetBarProps>) {
  const a = isNum(onlyA) ? Math.max(0, onlyA) : 0;
  const i = isNum(inter) ? Math.max(0, inter) : 0;
  const b = isNum(onlyB) ? Math.max(0, onlyB) : 0;
  const total = a + i + b;

  if (!total) {
    return <div className="text-xs text-ink-3 py-2">暂无集合构成数据</div>;
  }

  const pctA = (a / total) * 100;
  const pctI = (i / total) * 100;
  const pctB = (b / total) * 100;

  return (
    <div
      className="space-y-2 pt-1"
      role="img"
      aria-label={`集合比例：仅 ${aName} ${a} 只，交集 ${i} 只，仅 ${bName} ${b} 只`}
    >
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-surface-2">
        {a > 0 && (
          <div
            style={{ width: `${pctA.toFixed(2)}%` }}
            className="bg-accent transition-all"
            title={`仅 ${aName}：${a.toLocaleString('zh-CN')} 只 (${pctA.toFixed(1)}%)`}
          />
        )}
        {i > 0 && (
          <div
            style={{ width: `${pctI.toFixed(2)}%` }}
            className="bg-up transition-all"
            title={`交集：${i.toLocaleString('zh-CN')} 只 (${pctI.toFixed(1)}%)`}
          />
        )}
        {b > 0 && (
          <div
            style={{ width: `${pctB.toFixed(2)}%` }}
            className="bg-ink-3/50 transition-all"
            title={`仅 ${bName}：${b.toLocaleString('zh-CN')} 只 (${pctB.toFixed(1)}%)`}
          />
        )}
      </div>
      <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm bg-accent" />
          仅 {aName} <b className="font-mono text-ink">{a.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctA.toFixed(1)}%)</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm bg-up" />
          交集 <b className="font-mono text-ink">{i.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctI.toFixed(1)}%)</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm bg-ink-3/50" />
          仅 {bName} <b className="font-mono text-ink">{b.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctB.toFixed(1)}%)</span>
        </span>
      </div>
    </div>
  );
}

export interface BoardItem {
  readonly board: string;
  readonly only_a?: number;
  readonly inter?: number;
  readonly only_b?: number;
}

export interface BoardCompareChartProps {
  readonly items?: readonly BoardItem[];
  readonly aName?: string;
  readonly bName?: string;
  readonly height?: number;
}

export function BoardCompareChart({
  items = [],
  aName = 'A',
  bName = 'B',
  height = 260,
}: Readonly<BoardCompareChartProps>) {
  const buildOption = useCallback(
    (p: ChartPalette) => ({
      animationDuration: 240,
      grid: { left: 96, right: 24, top: 32, bottom: 26 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: p.tooltipBg,
        borderColor: p.border,
        textStyle: { color: p.text, fontSize: 12, fontFamily: 'JetBrains Mono, monospace' },
      },
      legend: { top: 2, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      xAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
        axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'JetBrains Mono, monospace' },
      },
      yAxis: {
        type: 'category',
        data: items.map((d) => d.board),
        axisLine: { lineStyle: { color: p.border } },
        axisLabel: { color: p.text2, fontSize: 11 },
      },
      series: [
        {
          name: `仅 ${aName}`,
          type: 'bar',
          stack: 'total',
          data: items.map((d) => d.only_a || 0),
          itemStyle: { color: p.accent },
        },
        {
          name: '交集',
          type: 'bar',
          stack: 'total',
          data: items.map((d) => d.inter || 0),
          itemStyle: { color: p.up },
        },
        {
          name: `仅 ${bName}`,
          type: 'bar',
          stack: 'total',
          data: items.map((d) => d.only_b || 0),
          itemStyle: { color: p.text3 },
        },
      ],
    }),
    [items, aName, bName],
  );

  if (!items.length) return <StateEmpty title="暂无板块分布数据" />;
  return <BaseEChart buildOption={buildOption} height={height} ariaLabel="成分板块分布对比图" />;
}

export interface IndustryItem {
  readonly ind: string;
  readonly a?: number | null;
  readonly b?: number | null;
}

export interface IndustryCompareChartProps {
  readonly items?: readonly IndustryItem[];
  readonly aName?: string;
  readonly bName?: string;
  readonly limit?: number;
  readonly height?: number;
}

export function IndustryCompareChart({
  items = [],
  aName = 'A',
  bName = 'B',
  limit = 12,
  height = 320,
}: Readonly<IndustryCompareChartProps>) {
  const list = items
    .filter((d) => isNum(d.a) || isNum(d.b))
    .slice()
    .sort((x, y) => Math.max(y.a || 0, y.b || 0) - Math.max(x.a || 0, x.b || 0))
    .slice(0, limit)
    .reverse();

  const buildOption = useCallback(
    (p: ChartPalette) => ({
      animationDuration: 240,
      grid: { left: 96, right: 24, top: 32, bottom: 26 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: p.tooltipBg,
        borderColor: p.border,
        textStyle: { color: p.text, fontSize: 12, fontFamily: 'JetBrains Mono, monospace' },
        valueFormatter: (v: unknown) => (isNum(v) ? v.toFixed(1) + '%' : '—'),
      },
      legend: { top: 2, left: 0, textStyle: { color: p.text2, fontSize: 11 } },
      xAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: p.border, type: 'dashed' } },
        axisLabel: {
          color: p.text3,
          fontSize: 11,
          fontFamily: 'JetBrains Mono, monospace',
          formatter: (v: number) => v + '%',
        },
      },
      yAxis: {
        type: 'category',
        data: list.map((d) => d.ind),
        axisLine: { lineStyle: { color: p.border } },
        axisLabel: { color: p.text2, fontSize: 11 },
      },
      series: [
        {
          name: aName,
          type: 'bar',
          data: list.map((d) => (isNum(d.a) ? Number((d.a * 100).toFixed(2)) : 0)),
          itemStyle: { color: p.accent, borderRadius: [0, 3, 3, 0] },
        },
        {
          name: bName,
          type: 'bar',
          data: list.map((d) => (isNum(d.b) ? Number((d.b * 100).toFixed(2)) : 0)),
          itemStyle: { color: p.warn, borderRadius: [0, 3, 3, 0] },
        },
      ],
    }),
    [list, aName, bName],
  );

  if (!list.length) return <StateEmpty title="暂无行业分布数据" />;
  return <BaseEChart buildOption={buildOption} height={height} ariaLabel="行业权重对比柱状图" />;
}
