import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface GridSpecLike {
  readonly lower?: number;
  readonly upper?: number;
  readonly levels?: readonly unknown[];
  readonly prices?: readonly unknown[];
  readonly price_levels?: readonly unknown[];
}

export interface GridLadderChartProps {
  readonly mainGrid?: GridSpecLike | null;
  readonly auxGrid?: GridSpecLike | null;
  readonly currentPrice?: number | null;
  readonly stopLossPrice?: number | null;
  readonly klines?: readonly Record<string, unknown>[];
  readonly digits?: number;
  readonly height?: number;
}

function extractLevels(grid?: GridSpecLike | null): number[] {
  if (!grid || typeof grid !== 'object') return [];
  const raw = grid.levels || grid.prices || grid.price_levels;
  if (!Array.isArray(raw)) return [];
  return raw
    .map((item) => {
      if (isNum(item)) return item;
      if (item && typeof item === 'object') {
        const rec = item as Record<string, unknown>;
        for (const key of ['price', 'p', 'level', 'value', 'grid_price']) {
          if (isNum(rec[key])) return rec[key] as number;
        }
      }
      return null;
    })
    .filter((v): v is number => v !== null)
    .sort((a, b) => a - b);
}

export function GridLadderChart({
  mainGrid,
  auxGrid,
  currentPrice,
  stopLossPrice,
  klines = [],
  digits = 2,
  height = 360,
}: Readonly<GridLadderChartProps>) {
  const mainLevels = extractLevels(mainGrid);
  const auxLevels = extractLevels(auxGrid);
  const effectiveMain =
    mainLevels.length > 0
      ? mainLevels
      : isNum(mainGrid?.lower) && isNum(mainGrid?.upper)
        ? [mainGrid!.lower!, mainGrid!.upper!]
        : [];
  const effectiveAux =
    auxLevels.length > 0
      ? auxLevels
      : isNum(auxGrid?.lower) && isNum(auxGrid?.upper)
        ? [auxGrid!.lower!, auxGrid!.upper!]
        : [];

  const bars = klines
    .map((item) => {
      if (!item || typeof item !== 'object') return null;
      const closeVal = isNum(item.close) ? item.close : isNum(item.c) ? (item.c as number) : null;
      if (closeVal == null) return null;
      return {
        date: String(item.date || item.trading_day || item.day || ''),
        close: closeVal,
      };
    })
    .filter((v): v is { date: string; close: number } => v !== null)
    .slice(-120);

  const hasKlines = bars.length >= 2 && (effectiveMain.length > 0 || effectiveAux.length > 0);

  const buildOption = useCallback(
    (p: ChartPalette) => {
      if (hasKlines) {
        const domain = [
          ...bars.map((b) => b.close),
          ...effectiveMain,
          ...effectiveAux,
          ...(isNum(currentPrice) ? [currentPrice] : []),
          ...(isNum(stopLossPrice) ? [stopLossPrice] : []),
        ];
        const minV = Math.min(...domain);
        const maxV = Math.max(...domain);
        const pad = Math.max((maxV - minV) * 0.06, 0.01);

        const markLines: Record<string, unknown>[] = [];
        effectiveMain.forEach((lvl, idx) => {
          const isEdge = idx === 0 || idx === effectiveMain.length - 1;
          markLines.push({
            yAxis: lvl,
            lineStyle: {
              color: p.accent,
              type: isEdge ? 'solid' : 'dashed',
              width: isEdge ? 1.6 : 1,
              opacity: isEdge ? 0.95 : 0.65,
            },
            label: {
              show: isEdge || effectiveMain.length <= 10,
              position: 'insideEndTop',
              formatter: (isEdge ? (idx === 0 ? '下轨 ' : '上轨 ') : '') + lvl.toFixed(digits),
              color: p.accent,
              fontSize: 10,
              fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
            },
          });
        });
        effectiveAux.forEach((lvl) => {
          markLines.push({
            yAxis: lvl,
            lineStyle: { color: p.warn, type: 'dotted', width: 1, opacity: 0.7 },
            label: { show: false },
          });
        });
        if (isNum(currentPrice)) {
          markLines.push({
            yAxis: currentPrice,
            lineStyle: { color: p.up, type: 'solid', width: 2 },
            label: {
              show: true,
              position: 'insideStartTop',
              formatter: '现价 ' + currentPrice.toFixed(digits),
              color: p.up,
              fontWeight: 'bold',
              fontSize: 11,
              fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
            },
          });
        }
        if (isNum(stopLossPrice)) {
          markLines.push({
            yAxis: stopLossPrice,
            lineStyle: { color: p.down, type: 'dashed', width: 1.5 },
            label: {
              show: true,
              position: 'insideStartBottom',
              formatter: '止损 ' + stopLossPrice.toFixed(digits),
              color: p.down,
              fontSize: 10,
              fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif',
            },
          });
        }

        return {
          animationDuration: 280,
          grid: { left: 56, right: 24, top: 32, bottom: 42 },
          tooltip: {
            trigger: 'axis',
            backgroundColor: p.tooltipBg,
            borderColor: p.border,
            textStyle: { color: p.text, fontSize: 12, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
          },
          xAxis: {
            type: 'category',
            data: bars.map((b) => b.date),
            axisLine: { lineStyle: { color: p.border } },
            axisLabel: { color: p.text3, fontSize: 11, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
          },
          yAxis: {
            type: 'value',
            min: Number((minV - pad).toFixed(digits)),
            max: Number((maxV + pad).toFixed(digits)),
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
            {
              name: '120日收盘价',
              type: 'line',
              data: bars.map((b) => b.close),
              showSymbol: false,
              lineStyle: { width: 2, color: p.text },
              itemStyle: { color: p.text },
              markLine: {
                silent: true,
                symbol: ['none', 'none'],
                data: markLines,
              },
            },
          ],
        };
      }

      // Fallback: 等位阶梯图（无 klines 时展示主网格与辅网格档位分布）
      const rows = effectiveMain.map((v, i) => ({ name: `#${i + 1}`, val: v }));
      return {
        animationDuration: 240,
        grid: { left: 56, right: 32, top: 28, bottom: 32 },
        tooltip: {
          trigger: 'axis',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: { color: p.text, fontSize: 12, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
        },
        xAxis: {
          type: 'category',
          data: rows.map((r) => r.name),
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: { color: p.text3, fontSize: 11 },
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
        series: [
          {
            name: '主网格档位价',
            type: 'line',
            step: 'middle',
            data: rows.map((r) => r.val),
            symbolSize: 7,
            lineStyle: { width: 2, color: p.accent },
            itemStyle: { color: p.accent },
            markLine: isNum(currentPrice)
              ? {
                  silent: true,
                  symbol: ['none', 'none'],
                  data: [
                    {
                      yAxis: currentPrice,
                      lineStyle: { color: p.up, width: 2 },
                      label: { formatter: '现价 ' + currentPrice.toFixed(digits), color: p.up, fontFamily: 'Inter, "PingFang SC", "Microsoft YaHei UI", sans-serif' },
                    },
                  ],
                }
              : undefined,
          },
        ],
      };
    },
    [hasKlines, bars, effectiveMain, effectiveAux, currentPrice, stopLossPrice, digits],
  );

  if (!effectiveMain.length && !effectiveAux.length) {
    return <StateEmpty title="暂无网格档位" desc="后端未返回档位或区间信息。" />;
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-3">
        <div className="flex flex-wrap items-center gap-3">
          {hasKlines && (
            <span className="inline-flex items-center gap-1.5">
              <i className="inline-block h-0.5 w-3.5 bg-ink" /> 120日收盘
            </span>
          )}
          <span className="inline-flex items-center gap-1.5">
            <i className="inline-block h-0.5 w-3.5 bg-accent" /> 主网格（{effectiveMain.length} 档）
          </span>
          {effectiveAux.length > 0 && (
            <span className="inline-flex items-center gap-1.5">
              <i className="inline-block h-0.5 w-3.5 border-b border-dotted border-warn" /> 辅助网格（{effectiveAux.length} 档）
            </span>
          )}
          {isNum(currentPrice) && (
            <span className="inline-flex items-center gap-1.5 text-up font-mono">
              <i className="inline-block h-0.5 w-3.5 bg-up" /> 现价 {currentPrice.toFixed(digits)}
            </span>
          )}
        </div>
        {hasKlines && (
          <span className="font-mono">{bars[0].date} ~ {bars[bars.length - 1].date}</span>
        )}
      </div>
      <BaseEChart buildOption={buildOption} height={height} ariaLabel="120日收盘价与网格档位叠加图" />
    </div>
  );
}
