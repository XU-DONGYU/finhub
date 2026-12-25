import { int, isNum, MISSING, money, num, pct, price, signedPct } from '@/lib/format';
import { MinFeeErosionWarning } from '@/lib/gridSummary';
import { KpiGrid, SectionCard } from '@/components/ui/Card';
import { InlineNotice } from '@/components/ui/StatePanel';

export interface GridSummarySectionProps {
  readonly hasData: boolean;
  readonly hasBacktest: boolean;
  readonly titleName: string;
  readonly kSource: string;
  readonly feeWarning: MinFeeErosionWarning | null;
  readonly feePct: string;
  readonly minFee: string;
  readonly lotSize: number;
  readonly lotUnit: string;
  readonly lotCost: number | null;
  readonly effLower: number | null;
  readonly effUpper: number | null;
  readonly boundTag: string;
  readonly stopPrice: number | null;
  readonly midAxis: number | null;
  readonly median60: number | null;
  readonly kSummary: number | null;
  readonly gapPct: number | null;
  readonly gridCount: number | null;
  readonly gridSource: 'backtest' | 'geometric' | 'fallback' | 'missing';
  readonly baseGrids: number | null;
  readonly curPrice: number | null;
  readonly estCapital: number | null;
  readonly capitalSource: 'backtest' | 'geometric' | 'missing';
  readonly returnLabel: string;
  readonly expectedAnnualPct: number | null;
}

export function GridSummarySection({
  hasData,
  hasBacktest,
  titleName,
  kSource,
  feeWarning,
  feePct,
  minFee,
  lotSize,
  lotUnit,
  lotCost,
  effLower,
  effUpper,
  boundTag,
  stopPrice,
  midAxis,
  median60,
  kSummary,
  gapPct,
  gridCount,
  gridSource,
  baseGrids,
  curPrice,
  estCapital,
  capitalSource,
  returnLabel,
  expectedAnnualPct,
}: Readonly<GridSummarySectionProps>) {
  return (
    <SectionCard
      id="grid-summary"
      title="④ 网格方案总结看板"
      subtitle={
        !hasData
          ? '单网格每次固定 1 手 · 获取标的或运行 5 分钟回测后自动填入数值'
          : `${titleName} · ${kSource} · 单网格每次 1 手`
      }
    >
      {feeWarning && (
        <InlineNotice tone={feeWarning.severity} className="mb-3">
          <div className="space-y-1">
            <div className="font-semibold">
              {feeWarning.severity === 'warn' ? '最低佣金侵蚀警示' : '最低佣金提示（当前格距已充分覆盖）'}
            </div>
            <p>
              单格 1 手（{feeWarning.lotSize} {lotUnit}）金额约 <span className="font-mono">{money(feeWarning.lotCost)}</span> 元，
              按 {num(Number(feePct), 3)}% 计算的名义单边佣金约{' '}
              <span className="font-mono">{num(feeWarning.rawOneWayCommission, 2)}</span> 元，低于最低佣金{' '}
              <span className="font-mono">{num(Number(minFee), 2)}</span> 元；实际单边佣金率约{' '}
              <span className="font-mono">{pct(feeWarning.actualOneWayFeePct, 3)}</span>，买卖往返总成本约{' '}
              <span className="font-mono">{num(feeWarning.roundTripCostAmount, 2)}</span> 元（双边总成本率约{' '}
              <span className="font-mono">{pct(feeWarning.roundTripCostPct, 3)}</span>，含卖出印花税与双边过户费）。
            </p>
            {feeWarning.severity === 'info' ? (
              <p>
                当前网格间距 <span className="font-mono">{pct(feeWarning.gapPct, 2)}</span>（单格毛利约{' '}
                <span className="font-mono">{num(feeWarning.grossProfitAmount, 2)}</span> 元），往返成本仅占单格毛利约{' '}
                <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span>（覆盖{' '}
                <span className="font-mono">{num(feeWarning.coverMultiple, 1)}</span> 倍），实际影响较小。
                免最低佣金阈值：单格金额 ≥ <span className="font-mono">{int(feeWarning.thresholdAmount)}</span> 元
                （约 <span className="font-mono">{price(feeWarning.thresholdPrice, 3)}</span> 元/{lotUnit}，对应{' '}
                <span className="font-mono">{feeWarning.suggestedLots ?? MISSING}</span> 手）时按费率实收。
              </p>
            ) : (
              <p>
                {feeWarning.costToGapRatioPct != null && (
                  <>
                    当前网格间距 <span className="font-mono">{pct(feeWarning.gapPct, 2)}</span>，往返成本占单格毛利约{' '}
                    <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span>；
                  </>
                )}
                触发门槛：单格金额需 ≥ <span className="font-mono">{int(feeWarning.thresholdAmount)}</span> 元
                （约 <span className="font-mono">{price(feeWarning.thresholdPrice, 3)}</span> 元/{lotUnit}）；
                建议将每格手数提高至至少 <span className="font-mono">{feeWarning.suggestedLots ?? MISSING}</span> 手，
                或将网格间距 k 调宽到使单格间距 ≥ <span className="font-mono">{pct(feeWarning.suggestedGapPct, 2)}</span>
                （覆盖双边成本并留 0.15% 缓冲）。
              </p>
            )}
          </div>
        </InlineNotice>
      )}
      <KpiGrid
        items={[
          { label: '网格下限', value: isNum(effLower) ? price(effLower, 3) : MISSING, sub: boundTag },
          { label: '网格上限', value: isNum(effUpper) ? price(effUpper, 3) : MISSING, sub: stopPrice != null ? `止损线 ${price(stopPrice, 3)}` : '未设止损' },
          { label: '价格中轴', value: isNum(midAxis) ? price(midAxis, 3) : MISSING, sub: isNum(median60) ? `60日中位 ${price(median60, 3)}` : undefined },
          { label: '参数 K（密度）', value: isNum(kSummary) ? num(kSummary, 2) : MISSING, sub: kSource },
          { label: '网格间距', value: isNum(gapPct) ? pct(gapPct, 2) : MISSING, sub: '精确等比档位 · k × ATR%' },
          { label: '网格总格数', value: isNum(gridCount) ? `${int(gridCount)} 格` : MISSING, sub: gridSource === 'backtest' ? '来自 5 分钟回测 buy_levels' : `每次固定 ${lotSize} ${lotUnit}` },
          { label: '默认底仓格数', value: isNum(baseGrids) ? `${int(baseGrids)} 格` : MISSING, sub: isNum(baseGrids) && isNum(curPrice) ? `按最新价 ${price(curPrice, 3)} 元的上方待卖档位` : undefined },
          { label: '预计所需总资金', value: isNum(estCapital) ? money(estCapital) : MISSING, sub: isNum(lotCost) ? `单格 1 手 ≈ ${money(lotCost)}${capitalSource === 'backtest' ? ' · 回测 capital_required' : ' · 含佣金与过户费'}` : undefined },
          {
            label: returnLabel,
            value: isNum(expectedAnnualPct) ? signedPct(expectedAnnualPct, 2) : MISSING,
            tone: isNum(expectedAnnualPct) ? (expectedAnnualPct > 0 ? 'up' : expectedAnnualPct < 0 ? 'down' : '') : '',
            sub: hasBacktest ? '来自 5 分钟回测引擎' : '运行 5 分钟回测或寻优后显示',
          },
        ]}
      />
    </SectionCard>
  );
}
