import { ExternalLink, FileText } from 'lucide-react';
import { api } from '@/lib/api';
import { arr, firstNum, firstValue, int, MISSING, money, num, obj, pct, stamp } from '@/lib/format';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { EquityCurveChart, EquityPoint } from '@/components/charts/EquityCurveChart';
import { BT_INPUT_CLS, BT_LABEL_CLS, REASON_LABELS, REPORT_ENGINE_LABELS, REPORT_ENGINE_OPTIONS } from './constants';
import { BacktestAsyncState, formatBytes, ReportState } from './helpers';
import { KvList } from './KvList';

export interface BacktestSinglePanelProps {
  readonly embedded: boolean;
  readonly btCode: string;
  readonly capital: string;
  readonly fee: string;
  readonly minFee: string;
  readonly kVal: string;
  readonly stopLoss: string;
  readonly maxPos: string;
  readonly slippage: string;
  readonly priceLimit: string;
  readonly maxGapPct: string;
  readonly reanchorMode: 'none' | 'breakout';
  readonly reanchorDays: string;
  readonly reanchorCooldown: string;
  readonly startDate: string;
  readonly endDate: string;
  readonly runState: BacktestAsyncState;
  readonly runNotice: string;
  readonly reportState: ReportState;
  readonly quantstatsEnabled: boolean;
  readonly onSave: (key: string, value: string) => void;
  readonly onChangeBtCode: (val: string) => void;
  readonly onChangeCapital: (val: string) => void;
  readonly onChangeFee: (val: string) => void;
  readonly onChangeMinFee: (val: string) => void;
  readonly onChangeKVal: (val: string) => void;
  readonly onChangeStopLoss: (val: string) => void;
  readonly onChangeMaxPos: (val: string) => void;
  readonly onChangeSlippage: (val: string) => void;
  readonly onChangePriceLimit: (val: string) => void;
  readonly onChangeMaxGapPct: (val: string) => void;
  readonly onChangeReanchorMode: (val: 'none' | 'breakout') => void;
  readonly onChangeReanchorDays: (val: string) => void;
  readonly onChangeReanchorCooldown: (val: string) => void;
  readonly onChangeStartDate: (val: string) => void;
  readonly onChangeEndDate: (val: string) => void;
  readonly onSubmitRun: () => void;
  readonly onRetryRun: () => void;
  readonly onChangeReportEngine: (engine: string) => void;
  readonly onChangeReportMaxTrades: (maxTrades: number) => void;
  readonly onRunReport: () => void;
}

export function BacktestSinglePanel({
  embedded,
  btCode,
  capital,
  fee,
  minFee,
  kVal,
  stopLoss,
  maxPos,
  slippage,
  priceLimit,
  maxGapPct,
  reanchorMode,
  reanchorDays,
  reanchorCooldown,
  startDate,
  endDate,
  runState,
  runNotice,
  reportState,
  quantstatsEnabled,
  onSave,
  onChangeBtCode,
  onChangeCapital,
  onChangeFee,
  onChangeMinFee,
  onChangeKVal,
  onChangeStopLoss,
  onChangeMaxPos,
  onChangeSlippage,
  onChangePriceLimit,
  onChangeMaxGapPct,
  onChangeReanchorMode,
  onChangeReanchorDays,
  onChangeReanchorCooldown,
  onChangeStartDate,
  onChangeEndDate,
  onSubmitRun,
  onRetryRun,
  onChangeReportEngine,
  onChangeReportMaxTrades,
  onRunReport,
}: Readonly<BacktestSinglePanelProps>) {
  return (
    <div className="space-y-5">
      <form
        id="bt-run-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSubmitRun();
        }}
        className="space-y-3"
        noValidate
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
          {!embedded && (
            <>
              <div>
                <label htmlFor="bt-code" className={BT_LABEL_CLS}>代码</label>
                <input id="bt-code" type="text" value={btCode} onChange={(e) => { onChangeBtCode(e.target.value); onSave('bt-code', e.target.value); }} className={BT_INPUT_CLS} />
              </div>
              <div>
                <label htmlFor="bt-capital" className={BT_LABEL_CLS}>总资金（元）</label>
                <input id="bt-capital" type="number" value={capital} onChange={(e) => { onChangeCapital(e.target.value); onSave('bt-capital', e.target.value); }} className={BT_INPUT_CLS} />
              </div>
              <div>
                <label htmlFor="bt-fee" className={BT_LABEL_CLS}>单边佣金（%）</label>
                <input id="bt-fee" type="number" step="0.005" value={fee} onChange={(e) => { onChangeFee(e.target.value); onSave('bt-fee', e.target.value); }} className={BT_INPUT_CLS} />
              </div>
              <div>
                <label htmlFor="bt-min-fee" className={BT_LABEL_CLS}>最低佣金（元）</label>
                <input id="bt-min-fee" type="number" value={minFee} onChange={(e) => { onChangeMinFee(e.target.value); onSave('bt-min-fee', e.target.value); }} className={BT_INPUT_CLS} />
              </div>
            </>
          )}
          <div>
            <label htmlFor="bt-k" className={BT_LABEL_CLS}>参数 k（× ATR%）</label>
            <input id="bt-k" type="number" min="0.05" max="5" step="0.05" value={kVal} onChange={(e) => { onChangeKVal(e.target.value); onSave('bt-k', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          {!embedded && (
            <div>
              <label htmlFor="bt-stop" className={BT_LABEL_CLS}>破网止损（%）</label>
              <input id="bt-stop" type="number" min="0" max="50" step="1" value={stopLoss} onChange={(e) => { onChangeStopLoss(e.target.value); onSave('bt-stop', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
          )}
          <div>
            <label htmlFor="bt-price-limit" className={BT_LABEL_CLS}>涨跌停阈值（%，留空自动）</label>
            <input id="bt-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={priceLimit} onChange={(e) => { onChangePriceLimit(e.target.value); onSave('bt-price-limit', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-slippage" className={BT_LABEL_CLS}>单边滑点（%）</label>
            <input id="bt-slippage" type="number" min="0" max="5" step="0.01" value={slippage} onChange={(e) => { onChangeSlippage(e.target.value); onSave('bt-slippage', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div className="flex items-end">
            <button
              id="bt-run-submit"
              type="submit"
              disabled={runState.loading}
              className="h-8 w-full rounded-control bg-accent px-4 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {runState.loading ? '回测中…' : '运行单次回测'}
            </button>
          </div>
        </div>

        <details className="rounded-[8px] border border-border bg-surface-2/50 px-3 py-2 text-xs">
          <summary className="cursor-pointer font-medium text-ink-2 select-none">高级参数（最大持仓 / 回测起止日期）</summary>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="bt-max-pos" className={BT_LABEL_CLS}>最大持仓格（0=不限）</label>
              <input id="bt-max-pos" type="number" min="0" max="50" step="1" value={maxPos} onChange={(e) => { onChangeMaxPos(e.target.value); onSave('bt-max-pos', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-max-gap-pct" className={BT_LABEL_CLS}>最大格距上限（%，0=不限）</label>
              <input id="bt-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { onChangeMaxGapPct(e.target.value); onSave('bt-max-gap-pct', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-start" className={BT_LABEL_CLS}>开始日期（留空=全部）</label>
              <input id="bt-start" type="date" value={startDate} onChange={(e) => { onChangeStartDate(e.target.value); onSave('bt-start', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-end" className={BT_LABEL_CLS}>结束日期（留空=全部）</label>
              <input id="bt-end" type="date" value={endDate} onChange={(e) => { onChangeEndDate(e.target.value); onSave('bt-end', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-reanchor-mode" className={BT_LABEL_CLS}>移网模式</label>
              <select id="bt-reanchor-mode" value={reanchorMode} onChange={(e) => { onChangeReanchorMode(e.target.value === 'breakout' ? 'breakout' : 'none'); onSave('bt-reanchor-mode', e.target.value); }} className={BT_INPUT_CLS}>
                <option value="none">静态单次建网（默认）</option>
                <option value="breakout">滚动再锚定（连续脱离区间触发）</option>
              </select>
            </div>
            <div>
              <label htmlFor="bt-reanchor-days" className={BT_LABEL_CLS}>移网触发连续天数</label>
              <input id="bt-reanchor-days" type="number" min="1" max="30" step="1" value={reanchorDays} onChange={(e) => { onChangeReanchorDays(e.target.value); onSave('bt-reanchor-days', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-reanchor-cooldown" className={BT_LABEL_CLS}>移网冷却交易日</label>
              <input id="bt-reanchor-cooldown" type="number" min="0" max="60" step="1" value={reanchorCooldown} onChange={(e) => { onChangeReanchorCooldown(e.target.value); onSave('bt-reanchor-cooldown', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
          </div>
        </details>
      </form>

      {runState.loading && <StateLoading mode="cards" text={runNotice || '正在读取本地 5 分钟 K 线并逐笔撮合…'} />}
      {Boolean(runState.error) && (
        <StateError
          error={runState.error}
          title="单次回测失败"
          hint="缓存缺少该标的时会自动按需拉取近 3 年 5 分钟数据；若仍失败，请检查网络/BaoStock 连通性，或确认标的上市时间及沪深支持情况。"
          onRetry={onRetryRun}
        />
      )}

      {runState.data && (() => {
        const summary = obj(runState.data.summary);
        const context = obj(runState.data.context);
        const config = obj(runState.data.config);
        const equity = arr<EquityPoint>(runState.data.equity);
        const trades = arr<Record<string, unknown>>(runState.data.trades);
        const totalRet = firstNum(summary, ['total_return_pct', 'return_pct']);
        const annRet = firstNum(summary, ['total_annual_pct', 'realized_annual_pct', 'annual_pct']);
        const mdd = firstNum(summary, ['max_drawdown_pct', 'mdd_pct']);
        const sharpe = firstNum(summary, ['sharpe', 'sharpe_ratio']);
        const calmar = firstNum(summary, ['calmar', 'calmar_ratio']);
        const win = firstNum(summary, ['win_rate_pct', 'win_pct']);
        const tradeCnt = firstNum(summary, ['trade_count', 'trades', 'rounds']);
        const fees = firstNum(summary, ['total_fees', 'fees']);
        const stops = firstNum(summary, ['stop_count', 'stops']);
        const netProfit = firstNum(summary, ['net_profit']);
        const rateCommission = firstNum(summary, ['rate_commission']);
        const minFeeSurcharge = firstNum(summary, ['min_fee_surcharge']);
        const minFeeTrades = firstNum(summary, ['min_fee_trades']);
        const minFeeSurchargePct = firstNum(summary, ['min_fee_surcharge_pct']);
        const reanchorCount = firstNum(summary, ['reanchor_count']) ?? firstNum(context, ['reanchor_count']);
        const reanchorFees = firstNum(summary, ['reanchor_fees']) ?? firstNum(context, ['reanchor_fees']);
        const reanchorTurnover = firstNum(summary, ['reanchor_turnover']) ?? firstNum(context, ['reanchor_turnover']);
        const reanchorModeUsed = String(firstValue(config, ['reanchor_mode']) || firstValue(context, ['reanchor_mode']) || 'none');
        const reanchorEvents = arr<Record<string, unknown>>(summary.reanchor_events);

        const tradeCols: TableColumn<Record<string, unknown>>[] = [
          { key: 'time', label: '时间', render: (r) => <span className="font-mono">{String(r.ts || r.datetime || r.date || r.time || MISSING)}</span> },
          {
            key: 'side',
            label: '方向',
            align: 'center',
            render: (r) => {
              const s = String(firstValue(r, ['side', 'action', 'type']) || '').toLowerCase();
              const isBuy = ['buy', 'b', 'bought', '买入'].includes(s);
              const isSell = ['sell', 's', 'sold', '卖出'].includes(s);
              return <Badge label={isBuy ? '买入' : isSell ? '卖出' : String(s || MISSING)} tone={isBuy ? 'up' : isSell ? 'down' : 'idle'} />;
            },
          },
          { key: 'reason', label: '触发原因', render: (r) => REASON_LABELS[String(r.reason || '')] || String(r.reason || MISSING) },
          { key: 'price', label: '成交价', align: 'right', render: (r) => num(firstValue(r, ['price', 'fill_price']), 3) },
          { key: 'shares', label: '股数', align: 'right', render: (r) => int(firstValue(r, ['shares', 'qty', 'volume'])) },
          { key: 'amount', label: '成交额', align: 'right', render: (r) => money(r.amount) },
          {
            key: 'pnl',
            label: '平仓盈亏',
            align: 'right',
            render: (r) => {
              const v = firstNum(r, ['pnl', 'profit', 'realized_pnl']);
              if (v == null) return MISSING;
              return <span className={v > 0 ? 'text-up' : v < 0 ? 'text-down' : ''}>{money(v)}</span>;
            },
          },
        ];

        return (
          <div className="space-y-4 pt-2 border-t border-border">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-semibold text-ink">回测结果概览</h3>
              <span className="font-mono text-xs text-ink-3">
                {[context.code, context.name, config.k != null ? `k ${config.k}` : '', context.start || context.start_date, context.end || context.end_date].filter(Boolean).join(' · ')}
              </span>
            </div>

            <KpiGrid
              items={[
                { label: '总收益', value: totalRet == null ? MISSING : pct(totalRet, 2), sub: 'total_return_pct', tone: totalRet != null ? (totalRet > 0 ? 'up' : totalRet < 0 ? 'down' : '') : '' },
                { label: '年化收益', value: annRet == null ? MISSING : pct(annRet, 2), sub: 'total_annual_pct', tone: annRet != null ? (annRet > 0 ? 'up' : annRet < 0 ? 'down' : '') : '' },
                { label: '最大回撤', value: mdd == null ? MISSING : pct(Math.abs(mdd), 2), sub: 'max_drawdown_pct' },
                { label: '夏普比率', value: sharpe == null ? MISSING : num(sharpe, 2), sub: 'Sharpe' },
                { label: '卡玛比率', value: calmar == null ? MISSING : num(calmar, 2), sub: 'Calmar' },
                { label: '胜率', value: win == null ? MISSING : pct(win, 1), sub: 'win_rate_pct' },
                { label: '交易次数', value: tradeCnt == null ? MISSING : int(tradeCnt), unit: tradeCnt == null ? '' : '次', sub: 'trade_count' },
                { label: '总费用', value: fees == null ? MISSING : money(fees), sub: 'total_fees' },
                { label: '止损次数', value: stops == null ? MISSING : int(stops), unit: stops == null ? '' : '次', tone: stops ? 'warn' : '' },
                { label: '净利（含浮盈）', value: netProfit == null ? MISSING : money(netProfit), tone: netProfit != null ? (netProfit > 0 ? 'up' : netProfit < 0 ? 'down' : '') : '' },
              ]}
            />

            {/* 费用拆解：min_fee_surcharge > 0 时渲染最低佣金侵蚀警示；== 0 时隐藏。 */}
            <div id="bt-fee-breakdown" className="rounded-[8px] border border-border bg-surface-2/30 p-3 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-ink">费用拆解：按费率佣金 vs 最低佣金差额</h4>
                <span className="font-mono text-[11px] text-ink-3">rate_commission + min_fee_surcharge = 实收佣金</span>
              </div>
              <KpiGrid
                items={[
                  { label: '按费率佣金', value: rateCommission == null ? MISSING : money(rateCommission), sub: 'rate_commission' },
                  { label: '最低佣金补足', value: minFeeSurcharge == null ? MISSING : money(minFeeSurcharge), sub: 'min_fee_surcharge', tone: minFeeSurcharge ? 'warn' : '' },
                  { label: '触发最低佣金笔数', value: minFeeTrades == null ? MISSING : int(minFeeTrades), unit: minFeeTrades == null ? '' : '笔', sub: 'min_fee_trades' },
                  { label: '补足差额占总费用', value: minFeeSurchargePct == null ? MISSING : pct(minFeeSurchargePct, 2), sub: 'min_fee_surcharge_pct' },
                ]}
              />
              {minFeeSurcharge != null && minFeeSurcharge > 0 && (
                <InlineNotice tone="warn">
                  <b>最低佣金侵蚀：</b>本次回测有 {int(minFeeTrades)} 笔成交因单格金额低于最低佣金门槛而按最低佣金实收，
                  补足差额 {money(minFeeSurcharge)} 元，占总费用 {pct(minFeeSurchargePct, 2)}。
                  建议提高单格金额（增加每格手数）或减少格数（减少网格总格数），使「单格成交额 × 佣金率」不低于最低佣金。
                </InlineNotice>
              )}
            </div>

            {/* 移网（滚动再锚定）诊断：静态模式显示为关闭且计数为 0。 */}
            <div id="bt-reanchor-summary" className="rounded-[8px] border border-border bg-surface-2/30 p-3 space-y-2.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-ink">移网（滚动再锚定）诊断</h4>
                <span className="font-mono text-[11px] text-ink-3">
                  {reanchorModeUsed === 'breakout' ? 'breakout · 日末确认 / 次日开盘前重算' : 'none · 静态单次建网'}
                </span>
              </div>
              <KpiGrid
                items={[
                  { label: '移网次数', value: reanchorCount == null ? MISSING : int(reanchorCount), unit: reanchorCount == null ? '' : '次', sub: 'reanchor_count' },
                  { label: '移网换手成交额', value: reanchorTurnover == null ? MISSING : money(reanchorTurnover), sub: 'reanchor_turnover' },
                  { label: '移网换手费用', value: reanchorFees == null ? MISSING : money(reanchorFees), sub: 'reanchor_fees' },
                ]}
              />
              {reanchorModeUsed !== 'breakout' && (
                <p className="text-[11px] text-ink-3">当前为静态单次建网模式；开启「移网模式」后才会在连续脱离区间时滚动再锚定。</p>
              )}
              {reanchorEvents.length > 0 && (
                <div className="space-y-1">
                  <h5 className="text-[11px] font-semibold text-ink-2">移网事件（触发日 → 执行日）</h5>
                  <ul className="space-y-1 font-mono text-[11px] text-ink-2">
                    {reanchorEvents.slice(0, 10).map((event, index) => (
                      <li key={`reanchor-${index}`}>
                        {String(event.trigger_day || MISSING)} → {String(event.exec_day || MISSING)} · {String(event.direction || '')} · 新区间 {num(event.new_lower, 3)} ~ {num(event.new_upper, 3)} · 换手 {money(event.turnover)} · 费用 {money(event.fees)}
                        {String(event.status || 'executed') === 'skipped' ? ` · 跳过：${String(event.reason || '')}` : ''}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div className="rounded-[8px] border border-border bg-surface-2/30 p-3">
              <h4 className="mb-2 text-xs font-semibold text-ink">权益曲线</h4>
              <EquityCurveChart equity={equity} capital={Number(capital) || null} digits={2} height={290} />
            </div>

            <details className="rounded-[8px] border border-border bg-surface-2/40 p-3">
              <summary className="cursor-pointer text-xs font-semibold text-ink-2">
                展开明细（交易明细 {int(trades.length)} 笔 · 数据上下文与配置）
              </summary>
              <div className="mt-3 space-y-4">
                <DataTable columns={tradeCols} rows={trades.slice(0, 200)} density="compact" empty={<StateEmpty title="没有成交记录" />} />
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                  <div>
                    <h5 className="mb-2 text-xs font-semibold text-ink">数据上下文</h5>
                    <KvList source={context} />
                  </div>
                  <div>
                    <h5 className="mb-2 text-xs font-semibold text-ink">回测配置</h5>
                    <KvList source={config} />
                  </div>
                </div>
              </div>
            </details>

            {/* Performance Report Panel */}
            <div id="bt-report-section" className="rounded-[8px] border border-border bg-surface-2/40 p-4 space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <FileText className="h-4 w-4 text-accent" aria-hidden="true" />
                <h4 className="text-sm font-semibold text-ink">生成绩效报告</h4>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 items-end">
                <div>
                  <label htmlFor="bt-report-engine" className={BT_LABEL_CLS}>报告引擎</label>
                  <select
                    id="bt-report-engine"
                    value={reportState.engine}
                    disabled={reportState.loading}
                    onChange={(e) => onChangeReportEngine(e.target.value)}
                    className={BT_INPUT_CLS}
                  >
                    {REPORT_ENGINE_OPTIONS.map(([val, lbl]) => (
                      <option key={val} value={val}>{lbl}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="bt-report-max-trades" className={BT_LABEL_CLS}>成交明细上限（笔）</label>
                  <input
                    id="bt-report-max-trades"
                    type="number"
                    min="1"
                    max="2000"
                    step="1"
                    disabled={reportState.loading}
                    value={reportState.maxTrades}
                    onChange={(e) => {
                      const v = Number(e.target.value);
                      if (Number.isFinite(v)) onChangeReportMaxTrades(Math.min(2000, Math.max(1, Math.round(v))));
                    }}
                    className={BT_INPUT_CLS}
                  />
                </div>
                <div>
                  <button
                    id="bt-report-submit"
                    type="button"
                    disabled={reportState.loading}
                    onClick={onRunReport}
                    className="h-8 w-full rounded-control bg-accent px-4 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
                  >
                    {reportState.loading ? '生成中…' : '生成绩效报告'}
                  </button>
                </div>
              </div>

              {reportState.loading && <StateLoading mode="lines" text="正在按最近一次回测参数渲染自包含 HTML 报告…" />}
              {Boolean(reportState.error) && (
                <StateError
                  error={reportState.error}
                  title="绩效报告生成失败"
                  hint="quantstats 引擎不可用或生成失败时后端会自动回退内置自包含引擎。"
                  onRetry={onRunReport}
                />
              )}
              {reportState.data ? (
                <div className="space-y-2.5">
                  <div className="flex flex-wrap gap-2 text-xs">
                    <Badge label={`引擎 ${REPORT_ENGINE_LABELS[String(reportState.data.engine || '').toLowerCase()] || String(reportState.data.engine || MISSING)}`} tone="info" />
                    <Badge label={`生成时间 ${stamp(reportState.data.generated_at)}`} tone="idle" />
                    <Badge label={`大小 ${formatBytes(firstNum(reportState.data, ['bytes']))}`} tone="idle" />
                  </div>
                  {reportState.data.engine === 'builtin' && (reportState.requested === 'quantstats' || reportState.requested === 'auto') && (
                    <InlineNotice tone="info">
                      {reportState.requested === 'quantstats'
                        ? 'quantstats 引擎不可用或生成失败，后端已回退内置自包含引擎。'
                        : 'auto 优先 quantstats，当前环境未安装时已自动回退内置自包含引擎。'}
                    </InlineNotice>
                  )}
                  {arr(reportState.data.warnings).length > 0 && (
                    <InlineNotice tone="warn">
                      <ul className="list-disc pl-4 space-y-0.5">
                        {arr(reportState.data.warnings).map((w, idx) => (
                          <li key={idx}>{String(w)}</li>
                        ))}
                      </ul>
                    </InlineNotice>
                  )}
                  {Boolean(reportState.data.file_name) && (
                    <div className="flex flex-wrap items-center gap-3">
                      <a
                        href={api.backtest5mReportUrl(String(reportState.data.file_name))}
                        target="_blank"
                        rel="noopener"
                        className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover hover:no-underline"
                      >
                        打开报告 <ExternalLink className="h-3.5 w-3.5" aria-hidden="true" />
                      </a>
                      <span className="text-xs text-ink-3">同源打开，可直接打印或另存为 PDF。</span>
                    </div>
                  )}
                </div>
              ) : !reportState.loading && !reportState.error ? (
                <p className="text-xs text-ink-3">
                  默认内置（自包含）引擎（零依赖，适合 2C2G 生产）
                  {quantstatsEnabled
                    ? '；选 auto / quantstats 时优先 quantstats，未安装或生成失败时自动回退内置'
                    : '；当前后端已禁用 quantstats，选 auto / quantstats 也会自动回退内置'}
                  。切换引擎不会自动生成，需点击「生成绩效报告」。
                </p>
              ) : null}
            </div>
          </div>
        );
      })()}
    </div>
  );
}
