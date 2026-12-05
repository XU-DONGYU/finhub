import { useMemo } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
import type { CompareStockItem, TreemapGroup } from './treemapGroups';
import { signedPct, yi } from '@/lib/format';

export type { CompareStockItem, TreemapGroup, TreemapOtherNode } from './treemapGroups';
export { buildTreemapGroups, MAX_DRILLDOWN_VISIBLE } from './treemapGroups';

function escHtml(raw: unknown): string {
  return String(raw ?? '').replace(/[&<>"']/g, (ch) => {
    switch (ch) {
      case '&':
        return '&amp;';
      case '<':
        return '&lt;';
      case '>':
        return '&gt;';
      case '"':
        return '&quot;';
      default:
        return '&#39;';
    }
  });
}

function returnTileStyle(retPct: number, dark: boolean, palette: ChartPalette) {
  if (retPct > 20) {
    return { bg: dark ? '#b91c1c' : '#dc2626', fg: '#ffffff' };
  }
  if (retPct > 10) {
    return { bg: dark ? '#dc2626' : '#ef4444', fg: '#ffffff' };
  }
  if (retPct > 5) {
    return { bg: dark ? '#c2410c' : '#f87171', fg: '#ffffff' };
  }
  if (retPct > 2) {
    return { bg: dark ? '#9a3412' : '#fca5a5', fg: dark ? '#fef2f2' : '#7f1d1d' };
  }
  if (retPct > 0) {
    return { bg: dark ? '#5c2828' : '#fee2e2', fg: dark ? '#fecaca' : '#7f1d1d' };
  }
  if (retPct === 0) {
    return { bg: dark ? '#334155' : '#e2e8f0', fg: palette.text };
  }
  if (retPct >= -2) {
    return { bg: dark ? '#1b4332' : '#dcfce7', fg: dark ? '#bbf7d0' : '#14532d' };
  }
  if (retPct >= -5) {
    return { bg: dark ? '#166534' : '#86efac', fg: dark ? '#ecfdf5' : '#14532d' };
  }
  if (retPct >= -10) {
    return { bg: dark ? '#15803d' : '#22c55e', fg: '#ffffff' };
  }
  if (retPct >= -20) {
    return { bg: dark ? '#16a34a' : '#16a34a', fg: '#ffffff' };
  }
  return { bg: dark ? '#14532d' : '#15803d', fg: '#ffffff' };
}

function fmtAmount(amount: number): string {
  if (!Number.isFinite(amount) || amount <= 0) return '0.00 亿';
  return yi(amount, 2) + ' 亿';
}

export interface MarketTreemapChartProps {
  readonly groups: readonly TreemapGroup[];
  readonly selectedGroupKey: string | null;
  readonly onSelectGroup: (key: string) => void;
  readonly onOpenOthers: (group: TreemapGroup) => void;
  readonly onSelectStock: (item: CompareStockItem) => void;
  readonly height?: number;
}

export function MarketTreemapChart({
  groups,
  selectedGroupKey,
  onSelectGroup,
  onOpenOthers,
  onSelectStock,
  height = 520,
}: Readonly<MarketTreemapChartProps>) {
  const selectedGroup = useMemo(
    () => (selectedGroupKey ? groups.find((g) => g.key === selectedGroupKey) || null : null),
    [groups, selectedGroupKey],
  );

  const buildOption = useMemo(() => {
    return (palette: ChartPalette) => {
      const dark = palette.dark;
      let positiveSum = 0;
      let positiveCount = 0;
      if (selectedGroup) {
        for (const it of selectedGroup.visibleItems) {
          if (it.end_amount > 0) {
            positiveSum += it.end_amount;
            positiveCount += 1;
          }
        }
        if (selectedGroup.otherNode && selectedGroup.otherNode.totalAmount > 0) {
          positiveSum += selectedGroup.otherNode.totalAmount;
          positiveCount += 1;
        }
      } else {
        for (const g of groups) {
          if (g.totalAmount > 0) {
            positiveSum += g.totalAmount;
            positiveCount += 1;
          }
        }
      }
      const floorUnit = positiveCount > 0 ? Math.max(1e5, (positiveSum / positiveCount) * 0.05) : 1e6;

      const data = selectedGroup
        ? [
            ...selectedGroup.visibleItems.map((it) => {
              const style = returnTileStyle(it.return_pct, dark, palette);
              return {
                name: `${it.name} ${signedPct(it.return_pct, 2)}`,
                value: it.end_amount > 0 ? it.end_amount : floorUnit,
                nodeKind: 'stock' as const,
                stock: it,
                itemStyle: {
                  color: style.bg,
                  borderColor: palette.surface,
                  borderWidth: 1.5,
                  gapWidth: 2,
                },
                label: {
                  color: style.fg,
                  formatter: `${it.name}\n${signedPct(it.return_pct, 2)}`,
                },
              };
            }),
            ...(selectedGroup.otherNode
              ? [
                  (() => {
                    const o = selectedGroup.otherNode!;
                    const style = returnTileStyle(o.returnPct, dark, palette);
                    return {
                      name: `${o.label} ${signedPct(o.returnPct, 2)}`,
                      value: o.totalAmount > 0 ? o.totalAmount : floorUnit * Math.max(1, o.count),
                      nodeKind: 'others' as const,
                      groupKey: selectedGroup.key,
                      itemStyle: {
                        color: style.bg,
                        borderColor: palette.warn,
                        borderWidth: 2,
                        borderType: 'dashed' as const,
                        gapWidth: 2,
                      },
                      label: {
                        color: style.fg,
                        formatter: `${o.label}\n加权 ${signedPct(o.returnPct, 2)}\n点击查看明细`,
                      },
                    };
                  })(),
                ]
              : []),
          ]
        : groups.map((g) => {
            const style = returnTileStyle(g.avgReturnPct, dark, palette);
            return {
              name: g.label,
              value: g.totalAmount > 0 ? g.totalAmount : floorUnit * Math.max(1, g.count),
              nodeKind: 'group' as const,
              groupKey: g.key,
              group: g,
              itemStyle: {
                color: style.bg,
                borderColor: palette.surface,
                borderWidth: 2,
                gapWidth: 3,
              },
              label: {
                color: style.fg,
                formatter: `${g.label} (${g.count})\n${signedPct(g.avgReturnPct, 2)}`,
              },
            };
          });

      return {
        animationDurationUpdate: 280,
        tooltip: {
          trigger: 'item',
          confine: true,
          backgroundColor: palette.tooltipBg,
          borderColor: palette.border,
          borderWidth: 1,
          textStyle: { color: palette.text, fontSize: 12 },
          formatter: (params: unknown) => {
            const raw = (params as { data?: Record<string, unknown> })?.data;
            if (!raw) return '';
            if (raw.nodeKind === 'group') {
              const g = raw.group as TreemapGroup;
              return (
                `<div style="font-weight:600;margin-bottom:4px">${escHtml(g.label)}（${g.count} 只）</div>` +
                `<div>成交额加权涨跌：<b>${escHtml(signedPct(g.avgReturnPct, 2))}</b></div>` +
                `<div>末日合计成交额：${escHtml(fmtAmount(g.totalAmount))}</div>` +
                `<div style="margin-top:4px;opacity:0.75">点击下钻查看头部 30% 个股</div>`
              );
            }
            if (raw.nodeKind === 'others' && selectedGroup?.otherNode) {
              const o = selectedGroup.otherNode;
              return (
                `<div style="font-weight:600;margin-bottom:4px">${escHtml(o.label)}</div>` +
                `<div>尾部 70% 加权涨跌：<b>${escHtml(signedPct(o.returnPct, 2))}</b></div>` +
                `<div>末日合计成交额：${escHtml(fmtAmount(o.totalAmount))}</div>` +
                `<div style="margin-top:4px;opacity:0.75">点击打开完整明细抽屉</div>`
              );
            }
            if (raw.nodeKind === 'stock') {
              const s = raw.stock as CompareStockItem;
              return (
                `<div style="font-weight:600;margin-bottom:4px">${escHtml(s.name)}（${escHtml(s.code)}）</div>` +
                `<div>区间涨跌幅：<b>${escHtml(signedPct(s.return_pct, 2))}</b></div>` +
                `<div>价格：${s.start_close.toFixed(2)}（${escHtml(s.start_date)}）→ ${s.end_close.toFixed(2)}（${escHtml(s.end_date)}）</div>` +
                `<div>末日成交额：${escHtml(fmtAmount(s.end_amount))}</div>` +
                `<div>分类：${escHtml(s.board_label)} · ${escHtml(s.sector)}</div>` +
                (s.is_fallback ? `<div style="margin-top:3px;color:${palette.warn}">* 含停牌向前回溯价格</div>` : '')
              );
            }
            return '';
          },
        },
        series: [
          {
            type: 'treemap',
            left: 2,
            right: 2,
            top: 4,
            bottom: 4,
            roam: false,
            nodeClick: false,
            breadcrumb: { show: false },
            label: {
              show: true,
              fontSize: 12,
              fontWeight: 600,
              lineHeight: 17,
              overflow: 'truncate',
              ellipsis: '…',
            },
            upperLabel: { show: false },
            data,
          },
        ],
      };
    };
  }, [groups, selectedGroup]);

  return (
    <BaseEChart
      buildOption={buildOption}
      height={height}
      ariaLabel={selectedGroup ? `${selectedGroup.label} 区间涨跌幅热力矩形图` : '全市场区间涨跌幅热力矩形图'}
      onChartClick={(params) => {
        const raw = (params as { data?: Record<string, unknown> })?.data;
        if (!raw) return;
        if (raw.nodeKind === 'group' && typeof raw.groupKey === 'string') {
          onSelectGroup(raw.groupKey);
        } else if (raw.nodeKind === 'others' && selectedGroup) {
          onOpenOthers(selectedGroup);
        } else if (raw.nodeKind === 'stock' && raw.stock) {
          onSelectStock(raw.stock as CompareStockItem);
        }
      }}
    />
  );
}
