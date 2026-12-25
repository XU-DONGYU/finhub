import { ASSET_LABELS, GRID_INPUT_CLS, GRID_LABEL_CLS, guessAsset, RecentCode } from './constants';

export interface GridParamFormProps {
  readonly code: string;
  readonly recentCodes: readonly RecentCode[];
  readonly feePct: string;
  readonly minFee: string;
  readonly stampTaxPct: string;
  readonly transferFeePct: string;
  readonly bandMode: string;
  readonly lower: string;
  readonly upper: string;
  readonly stopLossPct: string;
  readonly loading: boolean;
  readonly onSubmit: () => void;
  readonly onCodeChange: (nextCode: string) => void;
  readonly onSelectRecent: (nextCode: string) => void;
  readonly onFeePctChange: (val: string) => void;
  readonly onMinFeeChange: (val: string) => void;
  readonly onStampTaxPctChange: (val: string) => void;
  readonly onTransferFeePctChange: (val: string) => void;
  readonly onBandModeChange: (val: string) => void;
  readonly onLowerChange: (val: string) => void;
  readonly onUpperChange: (val: string) => void;
  readonly onStopLossPctChange: (val: string) => void;
}

export function GridParamForm({
  code,
  recentCodes,
  feePct,
  minFee,
  stampTaxPct,
  transferFeePct,
  bandMode,
  lower,
  upper,
  stopLossPct,
  loading,
  onSubmit,
  onCodeChange,
  onSelectRecent,
  onFeePctChange,
  onMinFeeChange,
  onStampTaxPctChange,
  onTransferFeePctChange,
  onBandModeChange,
  onLowerChange,
  onUpperChange,
  onStopLossPctChange,
}: Readonly<GridParamFormProps>) {
  return (
    <form
      id="grid-form"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit();
      }}
      className="rounded-card border border-border bg-surface p-4 shadow-card space-y-4"
      noValidate
    >
      {/* Section 1: Code */}
      <div className="space-y-2">
        <h2 className="text-xs font-bold uppercase tracking-wider text-ink-2">① 标的代码</h2>
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <label htmlFor="g-code" className={GRID_LABEL_CLS}>标的代码</label>
            <input
              id="g-code"
              name="code"
              type="text"
              value={code}
              maxLength={12}
              placeholder="如 600000 / 510300"
              onChange={(e) => onCodeChange(e.target.value)}
              className={GRID_INPUT_CLS}
            />
          </div>
          <button
            id="g-submit"
            type="submit"
            disabled={loading}
            className="h-8 shrink-0 rounded-control bg-accent px-3.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
          >
            {loading ? '获取中…' : '获取标的'}
          </button>
        </div>
        {recentCodes.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="text-[11px] text-ink-3">最近：</span>
            {recentCodes.map((it) => {
              const active = it.code.toUpperCase() === code.trim().toUpperCase();
              return (
                <button
                  key={it.code}
                  type="button"
                  onClick={() => onSelectRecent(it.code)}
                  className={`rounded-[5px] border px-2 py-0.5 text-[11px] transition-colors ${
                    active ? 'border-accent bg-accent-soft text-accent font-medium' : 'border-border bg-surface-2 text-ink-2 hover:text-ink'
                  }`}
                >
                  {it.name ? `${it.code} ${it.name}` : it.code}
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* Section 2: Account Fees */}
      <details className="border-t border-border pt-3">
        <summary className="cursor-pointer text-xs font-bold text-ink-2 select-none">
          ② 个人账户费用
          <span className="ml-1.5 font-normal text-[11px] text-ink-3">
            （{ASSET_LABELS[guessAsset(code)]} · 佣金 {feePct}% · 最低 {minFee} 元）
          </span>
        </summary>
        <div className="mt-2.5 grid grid-cols-2 gap-2.5">
          <div>
            <label htmlFor="g-fee" className={GRID_LABEL_CLS}>单边佣金（%）</label>
            <input id="g-fee" type="number" min="0" max="0.3" step="0.005" value={feePct} onChange={(e) => onFeePctChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="g-min-fee" className={GRID_LABEL_CLS}>最低佣金（元）</label>
            <input id="g-min-fee" type="number" min="0" max="100" step="0.1" value={minFee} onChange={(e) => onMinFeeChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="g-stamp-tax" className={GRID_LABEL_CLS}>卖出印花税（%）</label>
            <input id="g-stamp-tax" type="number" min="0" max="1" step="0.01" value={stampTaxPct} onChange={(e) => onStampTaxPctChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="g-transfer-fee" className={GRID_LABEL_CLS}>单边过户费率（%）</label>
            <input id="g-transfer-fee" type="number" min="0" max="1" step="0.001" value={transferFeePct} onChange={(e) => onTransferFeePctChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
        </div>
      </details>

      {/* Section 3: Band & Stop Loss */}
      <div className="border-t border-border pt-3 space-y-2.5">
        <h2 className="text-xs font-bold uppercase tracking-wider text-ink-2">③ 区间上下限与止损控制</h2>
        <div>
          <label htmlFor="g-band-mode" className={GRID_LABEL_CLS}>自动区间算法（留空上下限时生效）</label>
          <select id="g-band-mode" value={bandMode} onChange={(e) => onBandModeChange(e.target.value)} className={GRID_INPUT_CLS}>
            <option value="pct_250">近 250 日分位箱体（P15~P85 ± 0.5ATR）</option>
            <option value="median_atr">60 日中位数 ± 3×ATR（波动率自适应）</option>
            <option value="60d_hl">近 60 日高低极值（原有算法）</option>
          </select>
        </div>
        <div className="grid grid-cols-2 gap-2.5">
          <div>
            <label htmlFor="g-lower" className={GRID_LABEL_CLS}>网格下限（元）</label>
            <input id="g-lower" type="number" min="0" step="0.01" placeholder="自动" value={lower} onChange={(e) => onLowerChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="g-upper" className={GRID_LABEL_CLS}>网格上限（元）</label>
            <input id="g-upper" type="number" min="0" step="0.01" placeholder="自动" value={upper} onChange={(e) => onUpperChange(e.target.value)} className={GRID_INPUT_CLS} />
          </div>
        </div>
        <div>
          <label htmlFor="g-stop" className={GRID_LABEL_CLS}>破网止损（%，0=关闭）</label>
          <input id="g-stop" type="number" min="0" max="50" step="1" value={stopLossPct} onChange={(e) => onStopLossPctChange(e.target.value)} className={GRID_INPUT_CLS} />
        </div>
      </div>
    </form>
  );
}
