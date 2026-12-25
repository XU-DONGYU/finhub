import { ASSETS } from '@/lib/constants';
import {
  arr,
  days,
  isNum,
  isObj,
  MISSING,
  money,
  num,
  obj,
  price,
  ratioPct,
  scoreValue,
  signedPct,
} from '@/lib/format';
import { Badge, GradeBadge, PassBadge } from '@/components/ui/Badge';
import { SectionCard, SourceFoot } from '@/components/ui/Card';
import { Drawer } from '@/components/ui/Drawer';
import { StateError, StateLoading } from '@/components/ui/StatePanel';
import { PriceChannelChart } from '@/components/charts/PriceChannelChart';
import { DIM_LABELS, pctField, percentValue } from './constants';

export interface ScreenerDetailDrawerProps {
  readonly asset: string;
  readonly drawerCode: string | null;
  readonly detailItem: Record<string, unknown>;
  readonly detailSeries: Record<string, unknown>;
  readonly detailPlan: unknown;
  readonly detailChecks: Record<string, unknown>[];
  readonly detailScore: Record<string, unknown>;
  readonly meta?: { readonly as_of?: string | null; readonly source?: string | null } | null;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly error: unknown;
  readonly onClose: () => void;
  readonly onRetry: () => void;
  readonly onAnalyze: (code: string) => void;
}

export function ScreenerDetailDrawer({
  asset,
  drawerCode,
  detailItem,
  detailSeries,
  detailPlan,
  detailChecks,
  detailScore,
  meta,
  isLoading,
  isError,
  error,
  onClose,
  onRetry,
  onAnalyze,
}: Readonly<ScreenerDetailDrawerProps>) {
  const assetMeta = ASSETS[asset] || ASSETS.stock;

  return (
    <Drawer
      open={Boolean(drawerCode)}
      title={String(detailItem.name || drawerCode || '')}
      subtitle={`${assetMeta.full} · ${drawerCode || ''}`}
      onClose={onClose}
      foot={meta ? <SourceFoot as_of={meta.as_of} source={meta.source} /> : undefined}
    >
      {isLoading ? (
        <StateLoading mode="lines" text="正在加载标的详情…" />
      ) : isError ? (
        <StateError error={error} title="详情加载失败" onRetry={onRetry} />
      ) : (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <Badge label={assetMeta.full} tone="info" />
              <PassBadge passed={Boolean(detailItem.passed)} reasons={arr(detailItem.fail_reasons)} />
              <GradeBadge grade={String(detailItem.grade || '')} />
              {scoreValue(detailItem.score) != null && (
                <span className="font-mono text-xs font-semibold text-accent">
                  综合评分 {scoreValue(detailItem.score)!.toFixed(1)}
                </span>
              )}
            </div>
            {drawerCode && (
              <button
                type="button"
                onClick={() => onAnalyze(drawerCode)}
                className="rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover"
              >
                进入网格分析 →
              </button>
            )}
          </div>

          {/* Key Metrics */}
          <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
            {[
              ['最新价', isNum(detailItem.close) ? price(detailItem.close, assetMeta.digits) : MISSING],
              ['涨跌幅', isNum(percentValue(detailItem, 'change_pct')) ? signedPct(percentValue(detailItem, 'change_pct'), 2) : MISSING],
              ['年化波动', pctField(detailItem, 'vol_ann', 1)],
              ['ATR%', pctField(detailItem, 'atr_pct', 2)],
              ['半衰期', days(detailItem.half_life)],
              ['ADX', num(detailItem.adx, 1)],
              ['Hurst', num(detailItem.hurst, 2)],
              ['ADF p', num(detailItem.adf_p, 3)],
              ['通道宽度', pctField(detailItem, 'ch_width', 2)],
              ['20日均额', money(detailItem.avg_amount)],
              ['换手率', ratioPct(detailItem.turnover, 2)],
              ['停牌占比', ratioPct(detailItem.suspend_ratio, 2)],
            ].map(([lbl, val]) => (
              <div key={String(lbl)} className="rounded-[7px] border border-border bg-surface-2/60 p-2">
                <div className="text-[11px] text-ink-3">{lbl}</div>
                <div className="mt-0.5 font-mono text-xs font-semibold text-ink">{val}</div>
              </div>
            ))}
          </div>

          {/* Price Channel Chart */}
          <SectionCard title="价格走势" subtitle="收盘价 · MA60 · ATR 通道">
            <PriceChannelChart
              dates={arr<string>(detailSeries.dates)}
              close={arr<number | null>(detailSeries.close)}
              ma60={arr<number | null>(detailSeries.ma60)}
              atrUpper={arr<number | null>(detailSeries.atr_upper || obj(detailSeries.atr_band).upper)}
              atrLower={arr<number | null>(detailSeries.atr_lower || obj(detailSeries.atr_band).lower)}
              digits={assetMeta.digits}
              height={230}
            />
          </SectionCard>

          {/* Score Breakdown */}
          {Object.keys(detailScore).length > 0 && (
            <SectionCard title="打分构成" subtitle="池内百分位加权拆解">
              <div className="space-y-2">
                {Object.keys(detailScore)
                  .filter((k) => k !== 'total' && k !== 'weights' && isNum(detailScore[k]))
                  .map((k) => {
                    const val = scoreValue(detailScore[k]);
                    if (val == null) return null;
                    const w = obj(detailScore.weights)[k];
                    return (
                      <div key={k} className="grid grid-cols-[120px_1fr_36px] items-center gap-2 text-xs">
                        <span className="text-ink-2">
                          {DIM_LABELS[k] || k}
                          {isNum(w) && <span className="ml-1 font-mono text-[10px] text-ink-3">{Math.round(w * 100)}%</span>}
                        </span>
                        <span className="h-2 overflow-hidden rounded-full bg-surface-2">
                          <span className="block h-full rounded-full bg-accent" style={{ width: `${val.toFixed(1)}%` }} />
                        </span>
                        <span className="text-right font-mono font-semibold text-ink">{val.toFixed(0)}</span>
                      </div>
                    );
                  })}
              </div>
            </SectionCard>
          )}

          {/* Hard Filter Checks */}
          {detailChecks.length > 0 && (
            <SectionCard
              title="硬过滤检查"
              subtitle={`${detailChecks.filter((c) => Boolean(c && (c.passed ?? c.pass ?? c.ok))).length} / ${detailChecks.length} 项通过`}
            >
              <ul className="divide-y divide-border/60 text-xs">
                {detailChecks.map((c, idx) => {
                  const ok = Boolean(c && (c.passed ?? c.pass ?? c.ok));
                  return (
                    <li key={idx} className="flex items-center justify-between gap-3 py-1.5">
                      <div className="flex items-center gap-2 min-w-0">
                        <span className={ok ? 'text-good font-bold' : 'text-danger font-bold'}>{ok ? '✓' : '✕'}</span>
                        <span className="font-medium text-ink">{String(c.name || c.key || '检查项')}</span>
                        {Boolean(c.detail) && <span className="text-ink-3 truncate">{String(c.detail)}</span>}
                      </div>
                      <span className="font-mono text-ink-2 shrink-0">{c.value == null ? MISSING : String(c.value)}</span>
                    </li>
                  );
                })}
              </ul>
            </SectionCard>
          )}

          {/* Grid Plan */}
          {isObj(detailPlan) && Object.keys(detailPlan).length > 0 && (
            <SectionCard title="网格参数建议">
              <div className="grid grid-cols-3 gap-2 text-xs">
                {[
                  ['下轨', isNum(detailPlan.lower) ? price(detailPlan.lower, assetMeta.digits) : MISSING],
                  ['上轨', isNum(detailPlan.upper) ? price(detailPlan.upper, assetMeta.digits) : MISSING],
                  ['格距', ratioPct(detailPlan.step_pct, 2)],
                  ['格数', isNum(detailPlan.grids) ? `${detailPlan.grids} 格` : MISSING],
                  ['建议底仓', ratioPct(detailPlan.base_position)],
                  ['成本覆盖率', isNum(detailPlan.cost_cover) ? `${(detailPlan.cost_cover as number).toFixed(1)} 倍` : MISSING],
                  ['止损价', isNum(detailPlan.stop_loss) ? price(detailPlan.stop_loss, assetMeta.digits) : MISSING],
                ].map(([l, v]) => (
                  <div key={String(l)} className="rounded-[6px] border border-border bg-surface-2/50 p-2">
                    <div className="text-[11px] text-ink-3">{l}</div>
                    <div className="font-mono font-semibold text-ink">{v}</div>
                  </div>
                ))}
              </div>
            </SectionCard>
          )}
        </div>
      )}
    </Drawer>
  );
}
