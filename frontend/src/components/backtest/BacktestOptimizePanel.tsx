import { ReactNode } from 'react';
import { arr, firstNum, firstValue, int, isNum, isObj, MISSING, num, obj, pct } from '@/lib/format';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { BT_INPUT_CLS, BT_LABEL_CLS, METRIC_OPTIONS } from './constants';
import {
  BacktestAsyncState,
  formatDurationMs,
  formatK,
  isBusyConflictError,
  metricLabel,
  metricText,
  optimizeParamsText,
} from './helpers';
import { KvList } from './KvList';

export interface BacktestOptimizePanelProps {
  readonly heavyEnabled: boolean;
  readonly heavyNote: string;
  readonly oKStart: string;
  readonly oKEnd: string;
  readonly oKStep: string;
  readonly oPrimary: string;
  readonly oStops: string;
  readonly oInRatio: string;
  readonly oMinOos: string;
  readonly oTrials: string;
  readonly oSeed: string;
  readonly oStartup: string;
  readonly oSampler: string;
  readonly oPriceLimit: string;
  readonly oCompare: boolean;
  readonly maxGapPct: string;
  readonly optimizeState: BacktestAsyncState;
  readonly optimizeNotice: string;
  readonly reanchorFields: ReactNode;
  readonly onSave: (key: string, value: string) => void;
  readonly onSaveChecked: (key: string, value: boolean) => void;
  readonly onChangeOKStart: (val: string) => void;
  readonly onChangeOKEnd: (val: string) => void;
  readonly onChangeOKStep: (val: string) => void;
  readonly onChangeOPrimary: (val: string) => void;
  readonly onChangeOStops: (val: string) => void;
  readonly onChangeOInRatio: (val: string) => void;
  readonly onChangeOMinOos: (val: string) => void;
  readonly onChangeOTrials: (val: string) => void;
  readonly onChangeOSeed: (val: string) => void;
  readonly onChangeOStartup: (val: string) => void;
  readonly onChangeOSampler: (val: string) => void;
  readonly onChangeOPriceLimit: (val: string) => void;
  readonly onChangeOCompare: (val: boolean) => void;
  readonly onChangeMaxGapPct: (val: string) => void;
  readonly onSubmit: () => void;
  readonly onRetry: () => void;
}

export function BacktestOptimizePanel({
  heavyEnabled,
  heavyNote,
  oKStart,
  oKEnd,
  oKStep,
  oPrimary,
  oStops,
  oInRatio,
  oMinOos,
  oTrials,
  oSeed,
  oStartup,
  oSampler,
  oPriceLimit,
  oCompare,
  maxGapPct,
  optimizeState,
  optimizeNotice,
  reanchorFields,
  onSave,
  onSaveChecked,
  onChangeOKStart,
  onChangeOKEnd,
  onChangeOKStep,
  onChangeOPrimary,
  onChangeOStops,
  onChangeOInRatio,
  onChangeOMinOos,
  onChangeOTrials,
  onChangeOSeed,
  onChangeOStartup,
  onChangeOSampler,
  onChangeOPriceLimit,
  onChangeOCompare,
  onChangeMaxGapPct,
  onSubmit,
  onRetry,
}: Readonly<BacktestOptimizePanelProps>) {
  return (
    <div className="space-y-5">
      {!heavyEnabled && <InlineNotice tone="info">{heavyNote}</InlineNotice>}
      <form
        id="bt-optimize-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        className="space-y-3"
        noValidate
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
          <div>
            <label htmlFor="bt-opt-k-start" className={BT_LABEL_CLS}>k 起点</label>
            <input id="bt-opt-k-start" type="number" min="0.05" max="5" step="0.05" value={oKStart} onChange={(e) => { onChangeOKStart(e.target.value); onSave('bt-opt-k-start', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-opt-k-end" className={BT_LABEL_CLS}>k 终点</label>
            <input id="bt-opt-k-end" type="number" min="0.1" max="5" step="0.05" value={oKEnd} onChange={(e) => { onChangeOKEnd(e.target.value); onSave('bt-opt-k-end', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-opt-k-step" className={BT_LABEL_CLS}>k 步长</label>
            <input id="bt-opt-k-step" type="number" min="0.01" max="0.5" step="0.01" value={oKStep} onChange={(e) => { onChangeOKStep(e.target.value); onSave('bt-opt-k-step', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-opt-primary" className={BT_LABEL_CLS}>主指标</label>
            <select id="bt-opt-primary" value={oPrimary} onChange={(e) => { onChangeOPrimary(e.target.value); onSave('bt-opt-primary', e.target.value); }} className={BT_INPUT_CLS}>
              {METRIC_OPTIONS.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="bt-opt-sampler" className={BT_LABEL_CLS}>采样器</label>
            <select id="bt-opt-sampler" value={oSampler} onChange={(e) => { onChangeOSampler(e.target.value); onSave('bt-opt-sampler', e.target.value); }} className={BT_INPUT_CLS}>
              <option value="tpe">TPE（贝叶斯）</option>
              <option value="grid">网格穷举（确定性）</option>
            </select>
          </div>
          <div className="flex items-end">
            <button
              id="bt-optimize-submit"
              type="submit"
              disabled={optimizeState.loading || !heavyEnabled}
              className="h-8 w-full rounded-control bg-accent px-4 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {optimizeState.loading ? '搜索中…' : !heavyEnabled ? '生产已关闭' : '运行参数搜索'}
            </button>
          </div>
        </div>

        <details className="rounded-[8px] border border-border bg-surface-2/50 px-3 py-2 text-xs">
          <summary className="cursor-pointer font-medium text-ink-2 select-none">高级参数（止损列表 / 搜索预算 / 样本切分 / 涨跌停）</summary>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 items-end">
            <div>
              <label htmlFor="bt-opt-stops" className={BT_LABEL_CLS}>止损列表（逗号分隔）</label>
              <input id="bt-opt-stops" type="text" value={oStops} onChange={(e) => { onChangeOStops(e.target.value); onSave('bt-opt-stops', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-in-ratio" className={BT_LABEL_CLS}>样本内比例（0–1）</label>
              <input id="bt-opt-in-ratio" type="number" min="0.3" max="0.95" step="0.05" value={oInRatio} onChange={(e) => { onChangeOInRatio(e.target.value); onSave('bt-opt-in-ratio', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-min-oos" className={BT_LABEL_CLS}>最小样本外天数</label>
              <input id="bt-opt-min-oos" type="number" min="0" max="2000" step="1" value={oMinOos} onChange={(e) => { onChangeOMinOos(e.target.value); onSave('bt-opt-min-oos', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-trials" className={BT_LABEL_CLS}>搜索预算 n_trials</label>
              <input id="bt-opt-trials" type="number" min="1" max="500" step="1" value={oTrials} onChange={(e) => { onChangeOTrials(e.target.value); onSave('bt-opt-trials', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-seed" className={BT_LABEL_CLS}>随机种子 seed</label>
              <input id="bt-opt-seed" type="number" min="0" step="1" value={oSeed} onChange={(e) => { onChangeOSeed(e.target.value); onSave('bt-opt-seed', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-startup" className={BT_LABEL_CLS}>启动随机试验 startup_trials</label>
              <input id="bt-opt-startup" type="number" min="1" max="200" step="1" value={oStartup} onChange={(e) => { onChangeOStartup(e.target.value); onSave('bt-opt-startup', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-price-limit" className={BT_LABEL_CLS}>涨跌停阈值（%，留空自动）</label>
              <input id="bt-opt-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={oPriceLimit} onChange={(e) => { onChangeOPriceLimit(e.target.value); onSave('bt-opt-price-limit', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-opt-max-gap-pct" className={BT_LABEL_CLS}>最大格距上限（%，0=不限）</label>
              <input id="bt-opt-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { onChangeMaxGapPct(e.target.value); onSave('bt-max-gap-pct', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <label className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-control border border-border bg-surface px-2.5 text-xs text-ink">
              <input id="bt-opt-compare" type="checkbox" checked={oCompare} onChange={(e) => { onChangeOCompare(e.target.checked); onSaveChecked('bt-opt-compare', e.target.checked); }} />
              <span>同时跑网格穷举对照</span>
            </label>
            {reanchorFields}
          </div>
        </details>
        <p className="text-[11px] text-ink-3">
          TPE 会在样本内反复跑回测，预算越大越慢（后端超时上限约 15 分钟）；未安装 optuna 时自动退化为网格穷举，fallback_reason 会说明原因。历史表现不代表未来收益。
        </p>
      </form>

      {optimizeState.loading && <StateLoading mode="cards" text={optimizeNotice || '正在样本内搜索 k × 止损并做样本外验证…TPE 会重复跑回测，可能需要数秒至数十秒。'} />}
      {Boolean(optimizeState.error) && (
        <StateError
          error={optimizeState.error}
          title="参数搜索失败"
          hint={
            isBusyConflictError(optimizeState.error)
              ? '当前服务器正在处理另一项重计算或补数任务且排队已满，请稍等几秒后点击重试。'
              : '若提示样本内/样本外天数不足，请扩大 5 分钟历史或调整样本内比例；optuna 未安装时后端会自动退化为网格穷举。'
          }
          onRetry={onRetry}
        />
      )}

      {optimizeState.data && (() => {
        const data = optimizeState.data;
        const search = obj(data.search);
        const summary = obj(data.summary);
        const best = obj(data.best);
        const bestParams = obj(best.params);
        const primary = String(firstValue(summary, ['primary_metric']) || oPrimary || 'realized_annual_pct');
        const fallback = search.fallback_reason ? String(search.fallback_reason) : '';
        const bestK = firstNum(bestParams, ['k', 'k_value']);
        const bestStop = firstNum(bestParams, ['stop_loss', 'stop_loss_pct']);
        const oosMetrics = obj(best.oos_metrics);
        const inMetrics = obj(best.in_sample_metrics);
        const oosVal = firstNum(oosMetrics, [primary]);
        const baseline = isObj(data.baseline_grid) ? data.baseline_grid : null;
        const baseBest = obj(baseline?.best);

        const compareRows = [
          { key: 'total_return_pct', label: '总收益率', isPct: true },
          { key: 'total_annual_pct', label: '总年化收益', isPct: true },
          { key: 'max_drawdown_pct', label: '最大回撤', isPct: true },
          { key: 'sharpe', label: '夏普比率', isPct: false },
          { key: 'calmar', label: '卡玛比率', isPct: false },
          { key: 'win_rate_pct', label: '胜率', isPct: true },
        ];

        const topTrials = arr<Record<string, unknown>>(data.top).filter(isObj).slice(0, 5);
        const trialCols: TableColumn<Record<string, unknown>>[] = [
          { key: 'number', label: '编号', align: 'right', render: (r) => (isNum(r.number) ? `#${int(r.number)}` : MISSING) },
          { key: 'params', label: '参数', render: (r) => <span className="font-mono">{optimizeParamsText(r.params)}</span> },
          { key: 'value', label: `分数（${metricLabel(primary)}）`, align: 'right', render: (r) => metricText(primary, r.value) },
          { key: 'state', label: '状态', align: 'center', render: (r) => <Badge label={String(r.state || MISSING)} tone={String(r.state).toLowerCase() === 'complete' ? 'good' : 'idle'} /> },
        ];

        return (
          <div className="space-y-4 pt-2 border-t border-border">
            <KpiGrid
              items={[
                { label: '最优 k', value: isNum(bestK) ? formatK(bestK) : MISSING, sub: 'best_k' },
                { label: '最优止损', value: isNum(bestStop) ? `${formatK(bestStop)}%` : MISSING, sub: 'stop_loss' },
                { label: '样本内主指标', value: isNum(best.value) ? metricText(primary, best.value) : MISSING, sub: metricLabel(primary), tone: isNum(best.value) ? ((best.value as number) > 0 ? 'up' : 'down') : '' },
                { label: '样本外主指标', value: isNum(oosVal) ? metricText(primary, oosVal) : MISSING, sub: `oos_${primary}`, tone: isNum(oosVal) ? (oosVal > 0 ? 'up' : 'down') : '' },
                { label: '样本外为正', value: summary.best_is_oos_positive == null ? MISSING : summary.best_is_oos_positive ? '是' : '否' },
                { label: '最优参数格距', value: isNum(best.gap_pct) ? pct(best.gap_pct, 2) : MISSING },
              ]}
            />
            {fallback && <InlineNotice tone="warn"><b>回退说明（fallback_reason）：</b>{fallback}</InlineNotice>}

            <div className="rounded-[8px] border border-border bg-surface-2/30 p-3">
              <h4 className="mb-2 text-xs font-semibold text-ink">样本内 vs 样本外指标对照</h4>
              <DataTable
                columns={[
                  { key: 'label', label: '指标' },
                  { key: 'in_val', label: '样本内', align: 'right' },
                  { key: 'oos_val', label: '样本外', align: 'right' },
                ]}
                rows={compareRows.map((cr) => {
                  const iv = firstNum(inMetrics, [cr.key]);
                  const ov = firstNum(oosMetrics, [cr.key]);
                  return {
                    label: cr.label,
                    in_val: iv == null ? MISSING : cr.isPct ? pct(iv, 2) : num(iv, 2),
                    oos_val: ov == null ? MISSING : cr.isPct ? pct(ov, 2) : num(ov, 2),
                  };
                })}
                density="compact"
              />
            </div>

            <details className="rounded-[8px] border border-border bg-surface-2/40 p-3 space-y-4">
              <summary className="cursor-pointer text-xs font-semibold text-ink-2">
                展开搜索详情（搜索统计 · 与网格穷举对照 · 前 5 个 trial）
              </summary>
              <div className="mt-3 space-y-4">
                <KvList
                  source={{
                    '请求 / 实际评估': `${isNum(search.requested) ? int(search.requested) : MISSING} / ${isNum(search.evaluated) ? int(search.evaluated) : MISSING} 次`,
                    离散网格点数: isNum(search.grid_points) ? `${int(search.grid_points)} 个组合` : MISSING,
                    搜索耗时: formatDurationMs(firstNum(search, ['duration_ms'])),
                    ...(baseline
                      ? {
                          穷举最优参数: optimizeParamsText(baseBest.params),
                          是否命中同一最优: baseline.matched_tpe_best ? '是' : '否',
                        }
                      : {}),
                  }}
                />
                <div>
                  <h5 className="mb-2 text-xs font-semibold text-ink">前 5 个 trial</h5>
                  <DataTable columns={trialCols} rows={topTrials} density="compact" empty={<StateEmpty title="没有可展示的 trial" />} />
                </div>
              </div>
            </details>
          </div>
        );
      })()}
    </div>
  );
}
