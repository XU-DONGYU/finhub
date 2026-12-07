import React from 'react';
import { Link } from 'react-router-dom';
import { Compass } from 'lucide-react';
import { Badge, BadgeTone } from '@/components/ui/Badge';
import { isNum, signedPct } from '@/lib/format';
import { MarketRegimeData } from '@/lib/regimeAdjust';

export interface RegimeBannerProps {
  readonly regime: MarketRegimeData | null | undefined;
  readonly loading?: boolean;
  readonly applicable?: boolean;
  readonly inapplicableText?: string;
  readonly action?: React.ReactNode;
  readonly id?: string;
}

const BORDER_BY_TONE: Record<BadgeTone, string> = {
  good: 'border-good/30 bg-good-soft/20',
  warn: 'border-warn/35 bg-warn-soft/20',
  bad: 'border-danger/30 bg-danger-soft/20',
  info: 'border-accent/25 bg-accent-soft/15',
  idle: 'border-border bg-surface-2/60',
  ok: 'border-good/30 bg-good-soft/20',
  mid: 'border-warn/35 bg-warn-soft/20',
  up: 'border-up/30 bg-up-soft/20',
  down: 'border-down/30 bg-down-soft/20',
  flat: 'border-border bg-surface-2/60',
};

export function RegimeBanner({
  regime,
  loading = false,
  applicable = true,
  inapplicableText = 'A股宏观环境仅作参考，不对美股 ETF 做策略联动',
  action,
  id,
}: Readonly<RegimeBannerProps>) {
  if (loading && !regime) {
    return (
      <div
        id={id}
        className="flex items-center justify-between gap-3 rounded-card border border-border bg-surface px-3.5 py-2.5 text-xs text-ink-3"
      >
        <span className="inline-flex items-center gap-1.5">
          <Compass className="h-3.5 w-3.5 text-ink-3" aria-hidden="true" />
          正在评估当前市场环境（20日区间强弱 + 5日国家队资金）…
        </span>
      </div>
    );
  }

  if (!regime) return null;

  const tone = (regime.tone || 'idle') as BadgeTone;
  const cmp = regime.evidence?.compare_20d;
  const nt = regime.evidence?.national_team_5d;
  const boxCls = BORDER_BY_TONE[tone] || BORDER_BY_TONE.idle;

  return (
    <div
      id={id}
      className={`flex flex-wrap items-center justify-between gap-3 rounded-card border px-3.5 py-2.5 shadow-card ${boxCls}`}
    >
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-ink-2">
            <Compass className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
            市场环境
          </span>
          <Badge label={regime.label} tone={tone} />
          {!applicable && <Badge label="仅参考" tone="idle" />}
          {regime.as_of && (
            <span className="font-mono text-[11px] text-ink-3">截至 {regime.as_of}</span>
          )}
        </div>
        <p className="text-xs leading-relaxed text-ink-2">
          {applicable ? regime.summary : `${inapplicableText}（当前 A 股：${regime.label}）`}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {cmp?.has_data && (
          <Link
            to="/compare"
            title="前往区间复盘查看近 20 日全市场分布"
            className="inline-flex items-center gap-1.5 rounded-control border border-border bg-surface/90 px-2.5 py-1 text-[11px] text-ink-2 hover:border-accent hover:text-ink hover:no-underline"
          >
            <span>20日中位</span>
            <span className={`font-mono font-semibold ${isNum(cmp.median_return_pct) && cmp.median_return_pct >= 0 ? 'text-up' : 'text-down'}`}>
              {isNum(cmp.median_return_pct) ? signedPct(cmp.median_return_pct, 2) : '--'}
            </span>
            {isNum(cmp.up_ratio_pct) && (
              <span className="font-mono text-ink-3">· 涨 {cmp.up_ratio_pct.toFixed(0)}%</span>
            )}
          </Link>
        )}

        <Link
          to="/track"
          title="前往国家队资金查看宽基 ETF 申赎详情"
          className="inline-flex items-center gap-1.5 rounded-control border border-border bg-surface/90 px-2.5 py-1 text-[11px] text-ink-2 hover:border-accent hover:text-ink hover:no-underline"
        >
          <span>国家队{nt?.days || 5}日</span>
          {nt?.synced && isNum(nt.net_amount_yi) ? (
            <span className={`font-mono font-semibold ${nt.net_amount_yi >= 0 ? 'text-up' : 'text-down'}`}>
              {nt.net_amount_yi >= 0 ? '+' : ''}
              {nt.net_amount_yi.toFixed(1)} 亿
            </span>
          ) : (
            <span className="text-ink-3">待同步</span>
          )}
          {nt?.has_counter && <Badge label="逆势护盘" tone="good" />}
        </Link>

        {applicable && action}
      </div>
    </div>
  );
}
