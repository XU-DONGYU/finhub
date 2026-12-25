import { dateFull, days, int, isNum, MISSING, money, num, pct, price, ratioPct, signedPct } from '@/lib/format';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid, SectionCard } from '@/components/ui/Card';
import { InlineNotice } from '@/components/ui/StatePanel';
import { GridLadderChart } from '@/components/charts/GridLadderChart';
import { GridDiagnostics } from './helpers';

export interface GridDiagnosticsSectionProps {
  readonly hasResult: boolean;
  readonly code: string;
  readonly quote: Record<string, unknown>;
  readonly row: Record<string, unknown>;
  readonly res: Record<string, unknown>;
  readonly mainGrid: Record<string, unknown>;
  readonly auxGrid: Record<string, unknown>;
  readonly klines: Record<string, unknown>[];
  readonly error: unknown;
  readonly diagnostics: GridDiagnostics;
  readonly stopPrice: number | null;
  readonly displayDigits: number;
}

export function GridDiagnosticsSection({
  hasResult,
  code,
  quote,
  row,
  res,
  mainGrid,
  auxGrid,
  klines,
  error,
  diagnostics,
  stopPrice,
  displayDigits,
}: Readonly<GridDiagnosticsSectionProps>) {
  const {
    curPrice,
    changePct,
    volAnn,
    atrPct,
    amp20,
    halfLife,
    adfP,
    hurst,
    adx,
    chWidth,
    crossings,
    slopeAnn,
    avgAmount,
    turnover,
    limitRatio,
    suspendRatio,
    lotSize,
    lotUnit,
    lotCost,
    score,
  } = diagnostics;
  return (
    <SectionCard
      title={
        hasResult ? (
          <div className="flex flex-wrap items-center gap-2">
            <span>{String(quote.name || row.name || code)}</span>
            <span className="font-mono text-xs text-accent">{String(quote.code || code)}</span>
            {Boolean(quote.exchange) && <Badge label={String(quote.exchange)} tone="idle" />}
            {Boolean(row.grade) && row.grade !== '-' && <Badge label={`${row.grade} 级`} tone={row.grade === 'A' ? 'good' : 'mid'} />}
          </div>
        ) : (
          '标的基础信息与筛选指标'
        )
      }
      subtitle={
        hasResult
          ? `现价 ${isNum(curPrice) ? price(curPrice, 3) : MISSING} · 涨跌 ${isNum(changePct) ? signedPct(changePct, 2) : MISSING} · 数据日期 ${res.as_of ? dateFull(res.as_of) : MISSING}`
          : '由后端行情与网格筛选表接口实时获取，涵盖波动率、均值回归、趋势与流动性全维指标'
      }
    >
      {Boolean(error) && (
        <InlineNotice tone="warn" className="mb-3">
          获取标的信息失败：{String((error as { message?: string })?.message || error)}
        </InlineNotice>
      )}

      {!hasResult ? (
        <p className="text-xs text-ink-3 py-6 text-center">
          在左侧输入标的代码并点击「获取标的」，右侧将展示该标的的全部基础指标与 120 日网格档位叠加图。
        </p>
      ) : (
        <div className="space-y-4">
          <KpiGrid
            items={[
              { label: '年化波动 HV', value: isNum(volAnn) ? pct(volAnn, 1) : MISSING },
              { label: 'ATR(14)%', value: isNum(atrPct) ? pct(atrPct, 2) : MISSING },
              { label: '20日振幅', value: isNum(amp20) ? pct(amp20, 2) : MISSING },
              { label: 'OU 半衰期', value: isNum(halfLife) ? days(halfLife, 1) : MISSING },
              { label: 'ADF p值', value: isNum(adfP) ? num(adfP, 3) : MISSING },
              { label: 'Hurst 指数', value: isNum(hurst) ? num(hurst, 3) : MISSING },
              { label: 'ADX 趋势', value: isNum(adx) ? num(adx, 1) : MISSING },
              { label: '通道宽度', value: isNum(chWidth) ? pct(chWidth, 1) : MISSING },
              { label: '穿越次数', value: isNum(crossings) ? `${int(crossings)} 次` : MISSING },
              { label: '年化斜率', value: isNum(slopeAnn) ? signedPct(slopeAnn, 1) : MISSING },
              { label: '20日均成交额', value: isNum(avgAmount) ? money(avgAmount) : MISSING },
              { label: '换手率', value: isNum(turnover) ? ratioPct(turnover, 2) : MISSING },
              { label: '涨跌停占比', value: isNum(limitRatio) ? ratioPct(limitRatio, 2) : MISSING },
              { label: '停牌占比', value: isNum(suspendRatio) ? ratioPct(suspendRatio, 2) : MISSING },
              { label: `1手(${lotSize}${lotUnit})金额`, value: isNum(lotCost) ? money(lotCost) : MISSING },
              { label: '适配/筛选分', value: isNum(score) ? `${num(score, 1)} 分` : MISSING },
            ]}
          />

          <div className="rounded-[8px] border border-border bg-surface-2/30 p-3">
            <h3 className="mb-2 text-xs font-semibold text-ink">120 日收盘价与网格档位叠加</h3>
            <GridLadderChart
              mainGrid={mainGrid}
              auxGrid={auxGrid}
              currentPrice={curPrice}
              stopLossPrice={stopPrice}
              klines={klines}
              digits={displayDigits}
              height={330}
            />
          </div>
        </div>
      )}
    </SectionCard>
  );
}
