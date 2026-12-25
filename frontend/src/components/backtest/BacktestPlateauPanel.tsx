import { ReactNode } from 'react';
import { arr, firstNum, firstValue, int, isNum, isObj, MISSING, num, obj, pct } from '@/lib/format';
import { KpiGrid } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { MatrixHeatmapChart } from '@/components/charts/MatrixHeatmapChart';
import { BT_INPUT_CLS, BT_LABEL_CLS, METRIC_OPTIONS } from './constants';
import { BacktestAsyncState, formatK, isBusyConflictError, metricLabel, metricText } from './helpers';
import { KvList } from './KvList';

export interface BacktestPlateauPanelProps {
  readonly heavyEnabled: boolean;
  readonly heavyNote: string;
  readonly pKStart: string;
  readonly pKEnd: string;
  readonly pKStep: string;
  readonly pPrimary: string;
  readonly pStops: string;
  readonly pSampler: string;
  readonly pTrials: string;
  readonly pSeed: string;
  readonly pStartup: string;
  readonly pWindow: string;
  readonly pInRatio: string;
  readonly pBlind: string;
  readonly pMinOos: string;
  readonly pPriceLimit: string;
  readonly maxGapPct: string;
  readonly heatmapScale: 'continuous' | 'row';
  readonly plateauState: BacktestAsyncState;
  readonly plateauNotice: string;
  readonly reanchorFields: ReactNode;
  readonly onSave: (key: string, value: string) => void;
  readonly onChangePKStart: (val: string) => void;
  readonly onChangePKEnd: (val: string) => void;
  readonly onChangePKStep: (val: string) => void;
  readonly onChangePPrimary: (val: string) => void;
  readonly onChangePStops: (val: string) => void;
  readonly onChangePSampler: (val: string) => void;
  readonly onChangePTrials: (val: string) => void;
  readonly onChangePSeed: (val: string) => void;
  readonly onChangePStartup: (val: string) => void;
  readonly onChangePWindow: (val: string) => void;
  readonly onChangePInRatio: (val: string) => void;
  readonly onChangePBlind: (val: string) => void;
  readonly onChangePMinOos: (val: string) => void;
  readonly onChangePPriceLimit: (val: string) => void;
  readonly onChangeMaxGapPct: (val: string) => void;
  readonly onChangeHeatmapScale: (scale: 'continuous' | 'row') => void;
  readonly onSubmit: () => void;
  readonly onRetry: () => void;
}

export function BacktestPlateauPanel({
  heavyEnabled,
  heavyNote,
  pKStart,
  pKEnd,
  pKStep,
  pPrimary,
  pStops,
  pSampler,
  pTrials,
  pSeed,
  pStartup,
  pWindow,
  pInRatio,
  pBlind,
  pMinOos,
  pPriceLimit,
  maxGapPct,
  heatmapScale,
  plateauState,
  plateauNotice,
  reanchorFields,
  onSave,
  onChangePKStart,
  onChangePKEnd,
  onChangePKStep,
  onChangePPrimary,
  onChangePStops,
  onChangePSampler,
  onChangePTrials,
  onChangePSeed,
  onChangePStartup,
  onChangePWindow,
  onChangePInRatio,
  onChangePBlind,
  onChangePMinOos,
  onChangePPriceLimit,
  onChangeMaxGapPct,
  onChangeHeatmapScale,
  onSubmit,
  onRetry,
}: Readonly<BacktestPlateauPanelProps>) {
  return (
    <div className="space-y-5">
      {!heavyEnabled && <InlineNotice tone="info">{heavyNote}</InlineNotice>}
      <form
        id="bt-plateau-form"
        onSubmit={(e) => {
          e.preventDefault();
          onSubmit();
        }}
        className="space-y-3"
        noValidate
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
          <div>
            <label htmlFor="bt-k-start" className={BT_LABEL_CLS}>k 起点</label>
            <input id="bt-k-start" type="number" min="0.05" max="5" step="0.05" value={pKStart} onChange={(e) => { onChangePKStart(e.target.value); onSave('bt-k-start', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-k-end" className={BT_LABEL_CLS}>k 终点</label>
            <input id="bt-k-end" type="number" min="0.1" max="5" step="0.05" value={pKEnd} onChange={(e) => { onChangePKEnd(e.target.value); onSave('bt-k-end', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-k-step" className={BT_LABEL_CLS}>k 步长</label>
            <input id="bt-k-step" type="number" min="0.01" max="0.5" step="0.01" value={pKStep} onChange={(e) => { onChangePKStep(e.target.value); onSave('bt-k-step', e.target.value); }} className={BT_INPUT_CLS} />
          </div>
          <div>
            <label htmlFor="bt-primary" className={BT_LABEL_CLS}>主指标</label>
            <select id="bt-primary" value={pPrimary} onChange={(e) => { onChangePPrimary(e.target.value); onSave('bt-primary', e.target.value); }} className={BT_INPUT_CLS}>
              {METRIC_OPTIONS.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="bt-plateau-sampler" className={BT_LABEL_CLS}>扫描方式</label>
            <select id="bt-plateau-sampler" value={pSampler} onChange={(e) => { onChangePSampler(e.target.value); onSave('bt-plateau-sampler', e.target.value); }} className={BT_INPUT_CLS}>
              <option value="auto">自动（≤1000 组合全穷举，推荐）</option>
              <option value="grid">穷举（热力图完整）</option>
              <option value="tpe">贝叶斯采样（更快）</option>
            </select>
          </div>
          <div className="flex items-end">
            <button
              id="bt-plateau-submit"
              type="submit"
              disabled={plateauState.loading || !heavyEnabled}
              className="h-8 w-full rounded-control bg-accent px-4 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {plateauState.loading ? '扫描中…' : !heavyEnabled ? '生产已关闭' : '运行参数高原'}
            </button>
          </div>
        </div>

        <details className="rounded-[8px] border border-border bg-surface-2/50 px-3 py-2 text-xs">
          <summary className="cursor-pointer font-medium text-ink-2 select-none">高级参数（止损列表 / TPE 预算 / 滚动窗口 / 涨跌停）</summary>
          <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
            <div>
              <label htmlFor="bt-stops" className={BT_LABEL_CLS}>止损列表（逗号分隔）</label>
              <input id="bt-stops" type="text" value={pStops} onChange={(e) => { onChangePStops(e.target.value); onSave('bt-stops', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-plateau-trials" className={BT_LABEL_CLS}>TPE 搜索预算 n_trials</label>
              <input id="bt-plateau-trials" type="number" min="1" max="500" step="1" value={pTrials} onChange={(e) => { onChangePTrials(e.target.value); onSave('bt-plateau-trials', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-plateau-seed" className={BT_LABEL_CLS}>随机种子 seed</label>
              <input id="bt-plateau-seed" type="number" min="0" step="1" value={pSeed} onChange={(e) => { onChangePSeed(e.target.value); onSave('bt-plateau-seed', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-plateau-startup" className={BT_LABEL_CLS}>启动随机试验 startup_trials</label>
              <input id="bt-plateau-startup" type="number" min="1" max="200" step="1" value={pStartup} onChange={(e) => { onChangePStartup(e.target.value); onSave('bt-plateau-startup', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-window" className={BT_LABEL_CLS}>窗口天数</label>
              <input id="bt-window" type="number" min="20" max="1000" step="1" value={pWindow} onChange={(e) => { onChangePWindow(e.target.value); onSave('bt-window', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-in-ratio" className={BT_LABEL_CLS}>样本内比例（0–1）</label>
              <input id="bt-in-ratio" type="number" min="0.3" max="0.95" step="0.05" value={pInRatio} onChange={(e) => { onChangePInRatio(e.target.value); onSave('bt-in-ratio', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-blind" className={BT_LABEL_CLS}>最终盲测天数</label>
              <input id="bt-blind" type="number" min="0" max="1000" step="1" value={pBlind} onChange={(e) => { onChangePBlind(e.target.value); onSave('bt-blind', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-min-oos" className={BT_LABEL_CLS}>最小样本外天数</label>
              <input id="bt-min-oos" type="number" min="0" max="2000" step="1" value={pMinOos} onChange={(e) => { onChangePMinOos(e.target.value); onSave('bt-min-oos', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-plateau-price-limit" className={BT_LABEL_CLS}>涨跌停阈值（%，留空自动）</label>
              <input id="bt-plateau-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={pPriceLimit} onChange={(e) => { onChangePPriceLimit(e.target.value); onSave('bt-plateau-price-limit', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            <div>
              <label htmlFor="bt-plateau-max-gap-pct" className={BT_LABEL_CLS}>最大格距上限（%，0=不限）</label>
              <input id="bt-plateau-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { onChangeMaxGapPct(e.target.value); onSave('bt-max-gap-pct', e.target.value); }} className={BT_INPUT_CLS} />
            </div>
            {reanchorFields}
          </div>
        </details>
      </form>

      {plateauState.loading && <StateLoading mode="cards" text={plateauNotice || '正在按窗口扫描 k × 止损…5 分钟数据较长，可能需要数秒至数十秒。'} />}
      {Boolean(plateauState.error) && (
        <StateError
          error={plateauState.error}
          title="参数高原计算失败"
          hint={
            isBusyConflictError(plateauState.error)
              ? '当前服务器正在处理另一项重计算或补数任务且排队已满，请稍等几秒后点击重试。'
              : '缓存缺少该标的时会自动按需联网补数；若仍失败，可能是外网/BaoStock 不可达、北交所暂不支持或上市交易日不足 2000 根 5m K 线，可点击重试。'
          }
          onRetry={onRetry}
        />
      )}

      {plateauState.data && (() => {
        const data = plateauState.data;
        const kValues = arr<number>(data.k_values).filter(isNum);
        const stopLosses = arr<number>(data.stop_losses).filter(isNum);
        const cells = arr<Record<string, unknown>>(data.cells).filter(isObj);
        const locked = obj(data.locked);
        const lockedK = firstNum(locked, ['k', 'best_k']);
        const lockedStop = firstNum(locked, ['stop_loss', 'stop_loss_pct', 'best_stop_loss']);
        const summary = obj(data.summary);
        const config = obj(data.config);
        const blind = obj(locked.blind);
        const blindMetrics = obj(blind.metrics);
        const primaryMetric = String(firstValue(summary, ['primary_metric']) || firstValue(config, ['primary_metric']) || 'total_annual_pct');
        const requestedSampler = String(firstValue(summary, ['requested_sampler']) || firstValue(config, ['sampler']) || 'auto').toLowerCase();
        const samplerUsed = String(firstValue(summary, ['effective_sampler']) || firstValue(summary, ['sampler']) || firstValue(config, ['effective_sampler']) || firstValue(config, ['sampler']) || 'grid').toLowerCase();
        const isTpe = samplerUsed === 'tpe';
        const cellsTotal = firstNum(summary, ['cells_total']);
        const cellsEvaluated = firstNum(summary, ['cells_evaluated']);
        const trialsEvaluated = firstNum(summary, ['trials_evaluated']);
        const uniqueExecuted = firstNum(summary, ['unique_backtests_executed']);
        const dedupSaved = firstNum(summary, ['dedup_saved_backtests']);
        const cacheHit = Boolean(summary.cache_hit);
        const speedup = firstNum(summary, ['speedup_vs_grid']);
        const foldCount = firstNum(summary, ['fold_count']);
        const maxGapUsed = firstNum(summary, ['max_gap_pct']) ?? firstNum(config, ['max_gap_pct']);
        const gapCappedKCount = firstNum(summary, ['gap_capped_k_count']) ?? 0;
        const gridEvals = isNum(cellsTotal) && isNum(foldCount) ? cellsTotal * foldCount : null;

        const cellMap = new Map<string, Record<string, unknown>>();
        cells.forEach((c) => {
          const k = firstNum(c, ['k', 'k_value']);
          const st = firstNum(c, ['stop_loss', 'stop_loss_pct']);
          if (k != null && st != null) cellMap.set(`${k}|${st}`, c);
        });
        const highlightXi = lockedK != null ? kValues.findIndex((k) => Math.abs(k - lockedK) < 1e-9) : -1;
        const highlightYi = lockedStop != null ? stopLosses.findIndex((s) => Math.abs(s - lockedStop) < 1e-9) : -1;

        const folds = arr<Record<string, unknown>>(data.folds).filter(isObj);
        const hasSearchCol = folds.some((r) => isObj(r.search));
        const foldCols: TableColumn<Record<string, unknown>>[] = [
          { key: 'is', label: '样本内区间', render: (r) => `${String(r.in_sample_start || MISSING)} ~ ${String(r.in_sample_end || MISSING)}` },
          { key: 'oos', label: '样本外区间', render: (r) => `${String(r.oos_start || MISSING)} ~ ${String(r.oos_end || MISSING)}` },
          { key: 'oos_days', label: 'OOS 天数', align: 'right', render: (r) => int(r.oos_days) },
          { key: 'selected_k', label: '选中 k', align: 'right', render: (r) => formatK(firstNum(r, ['selected_k', 'k'])) },
          { key: 'selected_stop', label: '选中止损', align: 'right', render: (r) => (isNum(r.selected_stop_loss) ? `${formatK(r.selected_stop_loss)}%` : MISSING) },
          { key: 'in_m', label: `样本内 ${metricLabel(primaryMetric)}`, align: 'right', render: (r) => metricText(primaryMetric, firstNum(obj(r.in_sample_metrics), [primaryMetric])) },
          {
            key: 'oos_m',
            label: `样本外 ${metricLabel(primaryMetric)}`,
            align: 'right',
            render: (r) => {
              const v = firstNum(obj(r.oos_metrics), [primaryMetric]);
              if (v == null) return MISSING;
              return <b className={v > 0 ? 'text-up' : v < 0 ? 'text-down' : ''}>{metricText(primaryMetric, v)}</b>;
            },
          },
          ...(hasSearchCol
            ? [
                {
                  key: 'search',
                  label: '本次选参搜索',
                  align: 'center' as const,
                  render: (r: Record<string, unknown>) => {
                    const s = obj(r.search);
                    if (!Object.keys(s).length) return <span className="text-ink-3">穷举</span>;
                    const st = String(s.strategy || '').toLowerCase() === 'grid' ? '穷举' : 'TPE';
                    const lbl = `${st} ${isNum(s.evaluated) ? int(s.evaluated) : MISSING}/${isNum(s.grid_points) ? int(s.grid_points) : MISSING}`;
                    const tip = s.fallback_reason ? `${lbl}；回退原因：${String(s.fallback_reason)}` : lbl;
                    return <span title={tip}>{lbl}</span>;
                  },
                },
              ]
            : []),
        ];

        const blindPrimary = firstNum(blindMetrics, [primaryMetric]);

        return (
          <div className="space-y-4 pt-2 border-t border-border">
            <KpiGrid
              items={[
                { label: '锁定 k', value: isNum(lockedK) ? formatK(lockedK) : MISSING, sub: 'locked_k' },
                { label: '锁定止损', value: isNum(lockedStop) ? `${formatK(lockedStop)}%` : MISSING, sub: 'stop_loss' },
                { label: '盲测主指标', value: isNum(blindPrimary) ? metricText(primaryMetric, blindPrimary) : MISSING, sub: metricLabel(primaryMetric), tone: isNum(blindPrimary) ? (blindPrimary > 0 ? 'up' : blindPrimary < 0 ? 'down' : '') : '' },
                { label: '盲测总收益', value: isNum(blindMetrics.total_return_pct) ? pct(blindMetrics.total_return_pct, 2) : MISSING, tone: isNum(blindMetrics.total_return_pct) ? ((blindMetrics.total_return_pct as number) > 0 ? 'up' : (blindMetrics.total_return_pct as number) < 0 ? 'down' : '') : '' },
                { label: '盲测最大回撤', value: isNum(blindMetrics.max_drawdown_pct) ? pct(Math.abs(blindMetrics.max_drawdown_pct as number), 2) : MISSING },
                { label: '样本外为正比例', value: isNum(summary.positive_oos_ratio) ? pct((summary.positive_oos_ratio as number) * 100, 1) : MISSING, tone: isNum(summary.positive_oos_ratio) ? ((summary.positive_oos_ratio as number) >= 0.5 ? 'up' : 'down') : '' },
              ]}
            />

            <div className="rounded-[8px] border border-border bg-surface-2/30 p-3 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-xs font-semibold text-ink">参数高原热力图（plateau_score）</h4>
                <div className="inline-flex items-center gap-1 rounded-control border border-border bg-surface p-0.5 text-[11px]">
                  <button
                    id="bt-heatmap-scale-continuous"
                    type="button"
                    onClick={() => onChangeHeatmapScale('continuous')}
                    className={`rounded-[4px] px-2 py-0.5 font-medium transition-colors ${
                      heatmapScale === 'continuous' ? 'bg-accent text-white' : 'text-ink-2 hover:text-ink'
                    }`}
                  >
                    全局渐变
                  </button>
                  <button
                    id="bt-heatmap-scale-row"
                    type="button"
                    onClick={() => onChangeHeatmapScale('row')}
                    className={`rounded-[4px] px-2 py-0.5 font-medium transition-colors ${
                      heatmapScale === 'row' ? 'bg-accent text-white' : 'text-ink-2 hover:text-ink'
                    }`}
                  >
                    按行对比
                  </button>
                </div>
              </div>
              <MatrixHeatmapChart
                xLabels={kValues.map((k) => 'k ' + formatK(k))}
                yLabels={stopLosses.map((s) => '止损 ' + formatK(s) + '%')}
                getValue={(xi, yi) => {
                  const c = cellMap.get(`${kValues[xi]}|${stopLosses[yi]}`);
                  return c && isNum(c.plateau_score) ? (c.plateau_score as number) : null;
                }}
                tooltipExtra={(xi, yi) => {
                  const c = cellMap.get(`${kValues[xi]}|${stopLosses[yi]}`);
                  if (!c || !isNum(c.gap_pct)) return null;
                  return `平均格距 ${pct(c.gap_pct, 2)}${c.gap_capped ? '（已触及上限）' : ''}`;
                }}
                valueFormat={(v) => (isNum(v) ? v.toFixed(1) : MISSING)}
                colorScale={heatmapScale}
                xTitle="k（× ATR%）"
                yTitle="破网止损 %"
                highlightCell={highlightXi >= 0 && highlightYi >= 0 ? { xi: highlightXi, yi: highlightYi } : null}
                height={340}
              />
              {gapCappedKCount > 0 && isNum(maxGapUsed) && maxGapUsed > 0 && (
                <InlineNotice tone="info">
                  有 {int(gapCappedKCount)} 个 k 档因「最大格距上限 {formatK(maxGapUsed)}%」封顶而生成相同网格（颜色相同）；可在「高级参数 → 最大格距上限」调大或设为 0（不限）。
                </InlineNotice>
              )}
              {isTpe && (
                <p className="text-xs font-medium text-warn">
                  TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。
                </p>
              )}
            </div>

            <details className="rounded-[8px] border border-border bg-surface-2/40 p-3 space-y-4">
              <summary className="cursor-pointer text-xs font-semibold text-ink-2">
                展开高原详情（搜索统计 · 窗口明细 folds · 数据快照）
              </summary>
              <div className="mt-3 space-y-4">
                <div>
                  <h5 className="mb-2 text-xs font-semibold text-ink">搜索统计</h5>
                  <KvList
                    source={{
                      扫描方式: `${requestedSampler === 'auto' ? '自动 → ' : ''}${isTpe ? '贝叶斯采样（TPE，更快，热力图稀疏）' : '穷举（grid，热力图完整）'}`,
                      'n_trials（仅 TPE 生效）': isNum(firstNum(summary, ['n_trials']) ?? firstNum(config, ['n_trials'])) ? `${int(firstNum(summary, ['n_trials']) ?? firstNum(config, ['n_trials']))} 次` : MISSING,
                      '离散网格点数（k × 止损）': isNum(cellsTotal) ? `${int(cellsTotal)} 个组合` : MISSING,
                      实际评估次数: isTpe ? (isNum(trialsEvaluated) ? `${int(trialsEvaluated)} 次` : MISSING) : (isNum(gridEvals) ? `${int(gridEvals)} 次（全部穷举）` : MISSING),
                      '实际执行 / 无损去重省算': isNum(uniqueExecuted) ? `${int(uniqueExecuted)} 次 / 省 ${int(dedupSaved ?? 0)} 次` : MISSING,
                      '全网格评估量（窗口 × 网格点数）': isNum(gridEvals) ? `${int(gridEvals)} 次` : MISSING,
                      '加速比（相对全网格）': isTpe && isNum(speedup) ? `${num(speedup, 1)}×` : MISSING,
                      热力图覆盖: isNum(cellsEvaluated) && isNum(cellsTotal) ? `${int(cellsEvaluated)} / ${int(cellsTotal)} 个组合` : MISSING,
                      结果缓存命中: cacheHit ? '是（毫秒复用）' : '否（本次计算）',
                    }}
                  />
                </div>
                <div>
                  <h5 className="mb-2 text-xs font-semibold text-ink">窗口明细（folds）</h5>
                  <DataTable columns={foldCols} rows={folds} density="compact" empty={<StateEmpty title="没有窗口明细" />} />
                </div>
              </div>
            </details>
          </div>
        );
      })()}
    </div>
  );
}
