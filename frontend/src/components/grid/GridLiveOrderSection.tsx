import { ChevronDown, ChevronUp, Copy, Plus } from 'lucide-react';
import { int, isNum, MISSING, money, num, pct, price } from '@/lib/format';
import { MinFeeErosionWarning } from '@/lib/gridSummary';
import { formatBrokerParamsText, formatOrderLadderText, OrderLadderRow } from '@/lib/liveOrderCard';
import { MarketRegimeData } from '@/lib/regimeAdjust';
import { Badge, BadgeTone } from '@/components/ui/Badge';
import { KpiGrid, SectionCard } from '@/components/ui/Card';
import { InlineNotice } from '@/components/ui/StatePanel';

export interface GridLiveOrderSectionProps {
  readonly hasData: boolean;
  readonly displayCode: string;
  readonly targetName: string;
  readonly kSource: string;
  readonly kSummary: number | null;
  readonly curPrice: number | null;
  readonly midAxis: number | null;
  readonly effLower: number | null;
  readonly effUpper: number | null;
  readonly liveLower: number | null;
  readonly liveUpper: number | null;
  readonly stopPrice: number | null;
  readonly gapPct: number | null;
  readonly liveGridCount: number | null;
  readonly lotSize: number;
  readonly lotUnit: string;
  readonly lotCost: number | null;
  readonly baseGrids: number | null;
  readonly liveBaseGrids: number | null;
  readonly liveBaseShares: number | null;
  readonly estCapital: number | null;
  readonly liveEstCapital: number | null;
  readonly liveBaseEstCapital: number;
  readonly capitalSource: 'backtest' | 'geometric' | 'missing';
  readonly minFee: string;
  readonly feeWarning: MinFeeErosionWarning | null;
  readonly displayDigits: number;
  readonly regimeApplied: boolean;
  readonly regimeAppliedNote: string | null;
  readonly regimeData: MarketRegimeData | null;
  readonly ladderRows: readonly OrderLadderRow[];
  readonly showLadderTable: boolean;
  readonly onToggleLadderTable: () => void;
  readonly onAddActive: () => void;
  readonly onCopy: (text: string, okMsg: string) => void;
}

export function GridLiveOrderSection({
  hasData,
  displayCode,
  targetName,
  kSource,
  kSummary,
  curPrice,
  midAxis,
  effLower,
  effUpper,
  liveLower,
  liveUpper,
  stopPrice,
  gapPct,
  liveGridCount,
  lotSize,
  lotUnit,
  lotCost,
  baseGrids,
  liveBaseGrids,
  liveBaseShares,
  estCapital,
  liveEstCapital,
  liveBaseEstCapital,
  capitalSource,
  minFee,
  feeWarning,
  displayDigits,
  regimeApplied,
  regimeAppliedNote,
  regimeData,
  ladderRows,
  showLadderTable,
  onToggleLadderTable,
  onAddActive,
  onCopy,
}: Readonly<GridLiveOrderSectionProps>) {
  return (
    <SectionCard
      id="grid-live-order-card"
      title={
        <div className="flex flex-wrap items-center gap-2">
          <span>实盘下单参数卡片</span>
          {hasData && (
            <>
              <span className="font-mono text-xs text-accent">{displayCode}</span>
              {targetName && <span className="text-xs font-medium text-ink-2">{targetName}</span>}
              <Badge label={kSource} tone="info" />
              {regimeApplied && regimeData && (
                <Badge label={`已应用宏观微调（${regimeData.label}）`} tone={(regimeData.tone || 'info') as BadgeTone} />
              )}
            </>
          )}
        </div>
      }
      subtitle={
        hasData
          ? regimeApplied && regimeData
            ? `宏观微调已生效：${regimeData.grid_adjustment.note}（仅作用于实盘参数卡片与挂单表，不改写 5 分钟回测参数）`
            : '可直接对照券商条件单 / 网格工具录入参数；运行 5 分钟回测后自动同步最新 K 与资金估算'
          : undefined
      }
      actions={
        hasData && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              id="grid-add-active"
              disabled={!isNum(liveLower) || !isNum(liveUpper)}
              onClick={onAddActive}
              className="inline-flex items-center gap-1.5 rounded-control border border-accent bg-accent-soft px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent hover:text-white disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              加入我的实盘网格
            </button>
            <button
              type="button"
              onClick={() =>
                onCopy(
                  formatBrokerParamsText({
                    code: displayCode,
                    name: targetName,
                    currentPrice: curPrice,
                    midAxis,
                    lower: liveLower,
                    upper: liveUpper,
                    stopPrice,
                    gapPct,
                    gridCount: liveGridCount,
                    lotSize,
                    lotUnit,
                    lotCost,
                    baseGrids: liveBaseGrids,
                    baseShares: liveBaseShares,
                    estCapital: liveEstCapital,
                    minFee: Number(minFee),
                    suggestedLots: feeWarning?.severity === 'warn' ? feeWarning.suggestedLots : null,
                    digits: displayDigits,
                    regimeNote: regimeAppliedNote,
                  }),
                  '已复制券商实盘参数',
                )
              }
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover"
            >
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              复制券商参数
            </button>
            <button
              type="button"
              disabled={ladderRows.length === 0}
              onClick={() =>
                onCopy(
                  formatOrderLadderText(
                    displayCode,
                    targetName,
                    ladderRows,
                    lotUnit,
                    displayDigits,
                  ),
                  `已复制 ${ladderRows.length} 档挂单表`,
                )
              }
              className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50"
            >
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              复制挂单表
            </button>
            <button
              type="button"
              disabled={ladderRows.length === 0}
              aria-expanded={showLadderTable}
              onClick={onToggleLadderTable}
              className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50"
            >
              <span>{showLadderTable ? '收起挂单表' : `展开挂单表 (${ladderRows.length} 档)`}</span>
              {showLadderTable ? <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" /> : <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />}
            </button>
          </div>
        )
      }
    >
      {!hasData ? (
        <p className="text-xs text-ink-3">
          输入标的代码并点击下方「获取标的」后，此处自动生成可直接录入券商 APP 的实盘网格参数与挂单价位表。
        </p>
      ) : (
        <div className="space-y-3">
          <KpiGrid
            className="grid-cols-2 sm:grid-cols-3 xl:grid-cols-6"
            items={[
              {
                label: '基准价（现价）',
                value: isNum(curPrice) ? price(curPrice, displayDigits) : MISSING,
                sub: isNum(midAxis) ? `参考中轴 ${price(midAxis, displayDigits)}` : undefined,
              },
              {
                label: '网格运行区间',
                value: isNum(liveLower) && isNum(liveUpper) ? `${price(liveLower, displayDigits)} ~ ${price(liveUpper, displayDigits)}` : MISSING,
                sub: regimeApplied && isNum(effLower) && isNum(effUpper)
                  ? `基准 ${price(effLower, displayDigits)} ~ ${price(effUpper, displayDigits)}${stopPrice != null ? ` · 止损 ${price(stopPrice, displayDigits)}` : ''}`
                  : stopPrice != null
                    ? `破网止损 ${price(stopPrice, displayDigits)}`
                    : '未设止损',
              },
              {
                label: '等比格距 / 总格数',
                value: `${isNum(gapPct) ? pct(gapPct, 2) : MISSING} · ${isNum(liveGridCount) ? `${int(liveGridCount)} 格` : MISSING}`,
                sub: isNum(kSummary) ? `K = ${num(kSummary, 2)} × ATR%` : kSource,
              },
              {
                label: '每格委托数量',
                value: `1 手（${lotSize} ${lotUnit}）`,
                tone: feeWarning?.severity === 'warn' ? 'warn' : '',
                sub:
                  feeWarning?.severity === 'warn'
                    ? `低于 ${num(Number(minFee), 1)} 元最低佣金，建议 ≥ ${feeWarning.suggestedLots ?? 2} 手`
                    : feeWarning?.severity === 'info'
                      ? `单格约 ${money(lotCost)} · 往返约 ${num(feeWarning.roundTripCostAmount, 2)} 元（占格距 ${pct(feeWarning.costToGapRatioPct, 1)}）`
                      : isNum(lotCost)
                        ? `单格约 ${money(lotCost)}`
                        : undefined,
              },
              {
                label: '建议初始底仓',
                value: isNum(liveBaseGrids) && isNum(liveBaseShares) ? `${int(liveBaseGrids)} 格（${int(liveBaseShares)} ${lotUnit}）` : MISSING,
                sub: regimeApplied && isNum(baseGrids)
                  ? `基准 ${int(baseGrids)} 格${liveBaseEstCapital > 0 ? ` · 底仓约 ${money(liveBaseEstCapital)}` : ''}`
                  : liveBaseEstCapital > 0
                    ? `底仓约 ${money(liveBaseEstCapital)}`
                    : undefined,
              },
              {
                label: '预计总资金上限',
                value: isNum(liveEstCapital) ? money(liveEstCapital) : MISSING,
                sub: regimeApplied && isNum(estCapital)
                  ? `基准 ${money(estCapital)}`
                  : capitalSource === 'backtest'
                    ? '来自 5 分钟回测资金占用'
                    : '含佣金与过户费估算',
              },
            ]}
          />

          {feeWarning && (
            <InlineNotice tone={feeWarning.severity}>
              {feeWarning.severity === 'warn' ? (
                <>
                  单格 1 手金额约 <span className="font-mono">{money(feeWarning.lotCost)}</span> 元，按最低佣金{' '}
                  <span className="font-mono">{num(Number(minFee), 2)}</span> 元折算往返成本约{' '}
                  <span className="font-mono">{num(feeWarning.roundTripCostAmount, 2)}</span> 元（{' '}
                  <span className="font-mono">{pct(feeWarning.roundTripCostPct, 2)}</span>
                  {feeWarning.costToGapRatioPct != null && (
                    <>，占当前格距 <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span></>
                  )}
                  ）；建议每格提高至{' '}
                  <span className="font-mono">{feeWarning.suggestedLots ?? 2}</span> 手或将格距放宽至{' '}
                  <span className="font-mono">≥ {pct(feeWarning.suggestedGapPct, 2)}</span>。
                </>
              ) : (
                <>
                  单格 1 手金额约 <span className="font-mono">{money(feeWarning.lotCost)}</span> 元，按最低佣金{' '}
                  <span className="font-mono">{num(Number(minFee), 2)}</span> 元折算往返成本约{' '}
                  <span className="font-mono">{num(feeWarning.roundTripCostAmount, 2)}</span> 元（{' '}
                  <span className="font-mono">{pct(feeWarning.roundTripCostPct, 2)}</span>），当前格距{' '}
                  <span className="font-mono">{pct(feeWarning.gapPct, 2)}</span>（覆盖{' '}
                  <span className="font-mono">{num(feeWarning.coverMultiple, 1)}</span> 倍，成本仅占单格毛利约{' '}
                  <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span>），影响较小。
                </>
              )}
            </InlineNotice>
          )}

          {showLadderTable && ladderRows.length > 0 && (
            <div className="max-h-72 overflow-y-auto rounded-[8px] border border-border">
              <table className="w-full border-collapse text-left text-xs">
                <thead className="sticky top-0 border-b border-border bg-surface-2 text-[11px] text-ink-2">
                  <tr>
                    <th className="px-3 py-2 font-semibold">档位</th>
                    <th className="px-3 py-2 font-semibold">买入价</th>
                    <th className="px-3 py-2 font-semibold">对应卖出价</th>
                    <th className="px-3 py-2 font-semibold">每格数量</th>
                    <th className="px-3 py-2 font-semibold">单格参考金额</th>
                    <th className="px-3 py-2 font-semibold">建仓状态</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/70">
                  {ladderRows.map((item) => (
                    <tr key={item.index} className={item.isBase ? 'bg-accent-soft/20' : 'bg-surface'}>
                      <td className="px-3 py-1.5 font-mono text-ink-3">#{item.index}</td>
                      <td className="px-3 py-1.5 font-mono font-medium text-ink">{price(item.buyPrice, displayDigits)}</td>
                      <td className="px-3 py-1.5 font-mono text-ink">{price(item.sellPrice, displayDigits)}</td>
                      <td className="px-3 py-1.5 font-mono text-ink-2">{item.shares} {lotUnit}</td>
                      <td className="px-3 py-1.5 font-mono text-ink-2">{money(item.estAmount)}</td>
                      <td className="px-3 py-1.5">
                        <Badge label={item.isBase ? '建议底仓(挂卖)' : '下方挂买'} tone={item.isBase ? 'info' : 'idle'} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </SectionCard>
  );
}
