import { useEffect, useMemo, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronDown, Play, Search, Sliders } from 'lucide-react';
import { api } from '@/lib/api';
import { arr, firstNum, firstValue, int, isNum, isObj, obj } from '@/lib/format';
import { memoryFor, saveValue } from '@/lib/memory';
import { useToast } from '@/components/ToastProvider';
import { Badge } from '@/components/ui/Badge';
import { SectionCard } from '@/components/ui/Card';
import {
  BT_INPUT_CLS,
  BT_LABEL_CLS,
  DATA_NOTE,
  DEFAULTS,
  FEATURE_NOTE,
  LONG_CODES,
} from '@/components/backtest/constants';
import { asOptionalNum, parseStops, plainCode } from '@/components/backtest/helpers';
import { validateOptimize, validatePlateau, validateRun } from '@/components/backtest/validators';
import { useBacktestRunner } from '@/components/backtest/useBacktestRunner';
import { BacktestSinglePanel } from '@/components/backtest/BacktestSinglePanel';
import { BacktestPlateauPanel } from '@/components/backtest/BacktestPlateauPanel';
import { BacktestOptimizePanel } from '@/components/backtest/BacktestOptimizePanel';

export interface SharedGridParams {
  readonly code: string;
  readonly fee: number;
  readonly min_fee: number;
  readonly stamp_tax_pct: number;
  readonly transfer_fee_pct: number;
  readonly lower: number | null;
  readonly upper: number | null;
  readonly band_mode: string;
  readonly stop_loss_pct: number;
}

export interface BacktestWorkspaceProps {
  readonly embedded?: boolean;
  readonly initialCode?: string;
  readonly externalCode?: string;
  readonly getSharedParams?: () => SharedGridParams;
  readonly onResult?: (result: { kind: 'run' | 'plateau' | 'optimize'; data: Record<string, unknown> }) => void;
}

export function BacktestWorkspace({
  embedded = false,
  initialCode = '',
  externalCode = '',
  getSharedParams,
  onResult,
}: Readonly<BacktestWorkspaceProps>) {
  const { toast } = useToast();
  const store = useMemo(() => memoryFor('backtest'), []);

  const safeUrlCode = /^[A-Za-z0-9._-]{2,12}$/.test(initialCode.trim()) ? initialCode.trim() : '';
  const [activeTab, setActiveTab] = useState<'single' | 'plateau' | 'optimize'>(() => {
    const t = store.text('active-tab', 'single');
    return t === 'plateau' || t === 'optimize' ? t : 'single';
  });
  const [advTab, setAdvTab] = useState<'plateau' | 'optimize'>('plateau');

  // Shared / Run state
  const [btCode, setBtCode] = useState(() => safeUrlCode || store.text('bt-code', '600000'));
  const [capital, setCapital] = useState(() => String(store.number('bt-capital', DEFAULTS.capital)));
  const [fee, setFee] = useState(() => String(store.number('bt-fee', DEFAULTS.fee)));
  const [minFee, setMinFee] = useState(() => String(store.number('bt-min-fee', DEFAULTS.min_fee)));
  const [kVal, setKVal] = useState(() => String(store.number('bt-k', DEFAULTS.k)));
  const [stopLoss, setStopLoss] = useState(() => String(store.number('bt-stop', DEFAULTS.stop_loss_pct)));
  const [maxPos, setMaxPos] = useState(() => String(store.number('bt-max-pos', DEFAULTS.max_positions)));
  const [slippage, setSlippage] = useState(() => String(store.number('bt-slippage', DEFAULTS.slippage_pct)));
  const [priceLimit, setPriceLimit] = useState(() => store.text('bt-price-limit', ''));
  const [maxGapPct, setMaxGapPct] = useState(() => String(store.number('bt-max-gap-pct', DEFAULTS.max_gap_pct)));
  const [heatmapScale, setHeatmapScale] = useState<'continuous' | 'row'>('continuous');
  const [reanchorMode, setReanchorMode] = useState<'none' | 'breakout'>(() =>
    store.text('bt-reanchor-mode', DEFAULTS.reanchor_mode) === 'breakout' ? 'breakout' : 'none',
  );
  const [reanchorDays, setReanchorDays] = useState(() => String(store.number('bt-reanchor-days', DEFAULTS.reanchor_days)));
  const [reanchorCooldown, setReanchorCooldown] = useState(() => String(store.number('bt-reanchor-cooldown', DEFAULTS.reanchor_cooldown_days)));
  const [startDate, setStartDate] = useState(() => store.text('bt-start', ''));
  const [endDate, setEndDate] = useState(() => store.text('bt-end', ''));

  // Plateau state
  const [pKStart, setPKStart] = useState(() => String(store.number('bt-k-start', DEFAULTS.k_start)));
  const [pKEnd, setPKEnd] = useState(() => String(store.number('bt-k-end', DEFAULTS.k_end)));
  const [pKStep, setPKStep] = useState(() => String(store.number('bt-k-step', DEFAULTS.k_step)));
  const [pPrimary, setPPrimary] = useState(() => store.text('bt-primary', DEFAULTS.primary_metric));
  const [pStops, setPStops] = useState(() => store.text('bt-stops', DEFAULTS.stop_losses));
  const [pSampler, setPSampler] = useState(() => store.text('bt-plateau-sampler', DEFAULTS.plateau_sampler));
  const [pTrials, setPTrials] = useState(() => String(store.number('bt-plateau-trials', DEFAULTS.plateau_n_trials)));
  const [pSeed, setPSeed] = useState(() => String(store.number('bt-plateau-seed', DEFAULTS.plateau_seed)));
  const [pStartup, setPStartup] = useState(() => String(store.number('bt-plateau-startup', DEFAULTS.plateau_startup_trials)));
  const [pWindow, setPWindow] = useState(() => String(store.number('bt-window', DEFAULTS.window_days)));
  const [pInRatio, setPInRatio] = useState(() => String(store.number('bt-in-ratio', DEFAULTS.in_sample_ratio)));
  const [pBlind, setPBlind] = useState(() => String(store.number('bt-blind', DEFAULTS.final_blind_days)));
  const [pMinOos, setPMinOos] = useState(() => String(store.number('bt-min-oos', DEFAULTS.min_oos_days)));
  const [pPriceLimit, setPPriceLimit] = useState(() => store.text('bt-plateau-price-limit', ''));

  // Optimize state
  const [oKStart, setOKStart] = useState(() => String(store.number('bt-opt-k-start', DEFAULTS.k_start)));
  const [oKEnd, setOKEnd] = useState(() => String(store.number('bt-opt-k-end', DEFAULTS.k_end)));
  const [oKStep, setOKStep] = useState(() => String(store.number('bt-opt-k-step', DEFAULTS.k_step)));
  const [oPrimary, setOPrimary] = useState(() => store.text('bt-opt-primary', DEFAULTS.primary_metric));
  const [oStops, setOStops] = useState(() => store.text('bt-opt-stops', DEFAULTS.stop_losses));
  const [oInRatio, setOInRatio] = useState(() => String(store.number('bt-opt-in-ratio', DEFAULTS.in_sample_ratio)));
  const [oMinOos, setOMinOos] = useState(() => String(store.number('bt-opt-min-oos', DEFAULTS.optimize_min_oos_days)));
  const [oTrials, setOTrials] = useState(() => String(store.number('bt-opt-trials', DEFAULTS.n_trials)));
  const [oSeed, setOSeed] = useState(() => String(store.number('bt-opt-seed', DEFAULTS.seed)));
  const [oStartup, setOStartup] = useState(() => String(store.number('bt-opt-startup', DEFAULTS.startup_trials)));
  const [oSampler, setOSampler] = useState(() => store.text('bt-opt-sampler', DEFAULTS.sampler));
  const [oPriceLimit, setOPriceLimit] = useState(() => store.text('bt-opt-price-limit', ''));
  const [oCompare, setOCompare] = useState(() => store.bool('bt-opt-compare', DEFAULTS.compare_grid));

  useEffect(() => {
    if (externalCode && externalCode.trim() && externalCode.trim() !== btCode) {
      setBtCode(externalCode.trim());
    }
  }, [externalCode, btCode]);

  const optionsQuery = useQuery({
    queryKey: ['backtest5m', 'options'],
    queryFn: ({ signal }) => api.backtest5mOptions({ signal }),
    staleTime: 60_000,
  });

  const optionsCodes = arr<Record<string, unknown>>(optionsQuery.data?.data?.codes);
  const caps = isObj(optionsQuery.data?.data?.capabilities)
    ? (optionsQuery.data!.data!.capabilities as Record<string, unknown>)
    : null;
  const heavyEnabled = caps ? caps.heavy_backtest_enabled !== false : true;
  const quantstatsEnabled = caps ? caps.quantstats_enabled !== false : true;
  const heavyNote = String(
    caps?.heavy_backtest_note ||
      '当前为轻量生产模式（2C2G），已关闭在线参数高原与 TPE 寻优；请在本地开发机运行，或设置 FINHUB_HEAVY_BACKTEST_ENABLED=1 开启。',
  );

  const {
    runState,
    plateauState,
    optimizeState,
    runNotice,
    plateauNotice,
    optimizeNotice,
    reportState,
    setReportState,
    runSingle,
    runPlateau,
    runOptimize,
    runReport,
  } = useBacktestRunner({
    optionsCodes,
    heavyEnabled,
    heavyNote,
    onRefetchOptions: () => {
      optionsQuery.refetch();
    },
    onAdaptPlateauMinOos: setPMinOos,
    onAdaptOptimizeMinOos: setOMinOos,
    onResult,
    toast,
  });

  useEffect(() => {
    const defaults = obj(optionsQuery.data?.data?.defaults);
    const pSrc = isObj(defaults.plateau) ? (defaults.plateau as Record<string, unknown>) : defaults;
    const codes = arr<Record<string, unknown>>(optionsQuery.data?.data?.codes);
    if (codes.length && !btCode) {
      setBtCode(String(codes[0].code || ''));
    }
    if (Object.keys(defaults).length && !store.text('bt-plateau-sampler', '')) {
      const s = firstValue(pSrc, ['sampler']);
      if (s === 'auto' || s === 'grid' || s === 'tpe') setPSampler(s);
      const nt = firstNum(pSrc, ['n_trials']);
      if (nt != null) setPTrials(String(nt));
      const sd = firstNum(pSrc, ['seed']);
      if (sd != null) setPSeed(String(sd));
      const st = firstNum(pSrc, ['startup_trials']);
      if (st != null) setPStartup(String(st));
    }
  }, [optionsQuery.data, btCode, store]);

  const mergeShared = (base: Record<string, unknown>) => {
    if (!getSharedParams) return base;
    const shared = getSharedParams();
    return {
      ...base,
      code: shared.code || base.code,
      fee: isNum(shared.fee) ? shared.fee : base.fee,
      min_fee: isNum(shared.min_fee) ? shared.min_fee : base.min_fee,
      stamp_tax_pct: isNum(shared.stamp_tax_pct) ? shared.stamp_tax_pct : null,
      transfer_fee_pct: isNum(shared.transfer_fee_pct) ? shared.transfer_fee_pct : null,
      lower: isNum(shared.lower) ? shared.lower : null,
      upper: isNum(shared.upper) ? shared.upper : null,
      band_mode: shared.band_mode || 'pct_250',
      stop_loss_pct: isNum(shared.stop_loss_pct) ? shared.stop_loss_pct : base.stop_loss_pct,
      capital: 0,
      single_lot: true,
      auto_base_position: true,
    };
  };

  const withReanchor = (payload: Record<string, unknown>) => ({
    ...payload,
    reanchor_mode: reanchorMode,
    reanchor_days: Number(reanchorDays),
    reanchor_cooldown_days: Number(reanchorCooldown),
    // 动态移网与手动区间互斥：显式清空，避免把网格页共享的上下限带进来。
    ...(reanchorMode === 'breakout' ? { lower: null, upper: null } : {}),
  });

  const buildRunPayload = () =>
    withReanchor(mergeShared({
      code: btCode.trim(),
      capital: Number(capital),
      fee: Number(fee),
      min_fee: Number(minFee),
      k: Number(kVal),
      stop_loss_pct: Number(stopLoss),
      max_positions: Number(maxPos),
      slippage_pct: Number(slippage),
      price_limit_pct: asOptionalNum(priceLimit),
      max_gap_pct: Number(maxGapPct),
      start: startDate.trim() || null,
      end: endDate.trim() || null,
    }));

  const buildPlateauPayload = () =>
    withReanchor(mergeShared({
      code: btCode.trim(),
      capital: Number(capital),
      fee: Number(fee),
      min_fee: Number(minFee),
      k_start: Number(pKStart),
      k_end: Number(pKEnd),
      k_step: Number(pKStep),
      stop_losses: parseStops(pStops),
      sampler: pSampler || DEFAULTS.plateau_sampler,
      n_trials: Number(pTrials),
      seed: Number(pSeed),
      startup_trials: Number(pStartup),
      window_days: Number(pWindow),
      in_sample_ratio: Number(pInRatio),
      final_blind_days: Number(pBlind),
      min_oos_days: Number(pMinOos),
      max_positions: Number(maxPos),
      slippage_pct: Number(slippage),
      price_limit_pct: asOptionalNum(pPriceLimit),
      max_gap_pct: Number(maxGapPct),
      primary_metric: pPrimary || DEFAULTS.primary_metric,
      start: startDate.trim() || null,
      end: endDate.trim() || null,
    }));

  const buildOptimizePayload = () =>
    withReanchor(mergeShared({
      code: btCode.trim(),
      capital: Number(capital),
      fee: Number(fee),
      min_fee: Number(minFee),
      k_start: Number(oKStart),
      k_end: Number(oKEnd),
      k_step: Number(oKStep),
      stop_losses: parseStops(oStops),
      in_sample_ratio: Number(oInRatio),
      min_oos_days: Number(oMinOos),
      primary_metric: oPrimary || DEFAULTS.primary_metric,
      n_trials: Number(oTrials),
      seed: Number(oSeed),
      sampler: oSampler || DEFAULTS.sampler,
      startup_trials: Number(oStartup),
      compare_grid: oCompare,
      max_positions: Number(maxPos),
      slippage_pct: Number(slippage),
      price_limit_pct: asOptionalNum(oPriceLimit),
      max_gap_pct: Number(maxGapPct),
      start: startDate.trim() || null,
      end: endDate.trim() || null,
    }));

  const renderReanchorFields = (prefix: string) => (
    <>
      <div>
        <label htmlFor={`${prefix}-mode`} className={BT_LABEL_CLS}>移网模式</label>
        <select
          id={`${prefix}-mode`}
          value={reanchorMode}
          onChange={(e) => { setReanchorMode(e.target.value === 'breakout' ? 'breakout' : 'none'); store.save('bt-reanchor-mode', e.target.value); }}
          className={BT_INPUT_CLS}
        >
          <option value="none">静态单次建网（默认）</option>
          <option value="breakout">滚动再锚定（连续脱离区间触发）</option>
        </select>
      </div>
      <div>
        <label htmlFor={`${prefix}-days`} className={BT_LABEL_CLS}>移网触发连续天数</label>
        <input id={`${prefix}-days`} type="number" min="1" max="30" step="1" value={reanchorDays} onChange={(e) => { setReanchorDays(e.target.value); store.save('bt-reanchor-days', e.target.value); }} className={BT_INPUT_CLS} />
      </div>
      <div>
        <label htmlFor={`${prefix}-cooldown`} className={BT_LABEL_CLS}>移网冷却交易日</label>
        <input id={`${prefix}-cooldown`} type="number" min="0" max="60" step="1" value={reanchorCooldown} onChange={(e) => { setReanchorCooldown(e.target.value); store.save('bt-reanchor-cooldown', e.target.value); }} className={BT_INPUT_CLS} />
      </div>
    </>
  );

  const onSave = (key: string, val: string) => store.save(key, val);
  const onSaveChecked = (key: string, val: boolean) => store.saveChecked(key, val);

  const renderHeavyPanels = () => (
    <>
      {((embedded && advTab === 'plateau') || (!embedded && activeTab === 'plateau')) && (
        <BacktestPlateauPanel
          heavyEnabled={heavyEnabled}
          heavyNote={heavyNote}
          pKStart={pKStart}
          pKEnd={pKEnd}
          pKStep={pKStep}
          pPrimary={pPrimary}
          pStops={pStops}
          pSampler={pSampler}
          pTrials={pTrials}
          pSeed={pSeed}
          pStartup={pStartup}
          pWindow={pWindow}
          pInRatio={pInRatio}
          pBlind={pBlind}
          pMinOos={pMinOos}
          pPriceLimit={pPriceLimit}
          maxGapPct={maxGapPct}
          heatmapScale={heatmapScale}
          plateauState={plateauState}
          plateauNotice={plateauNotice}
          reanchorFields={renderReanchorFields('bt-plateau-reanchor')}
          onSave={onSave}
          onChangePKStart={setPKStart}
          onChangePKEnd={setPKEnd}
          onChangePKStep={setPKStep}
          onChangePPrimary={setPPrimary}
          onChangePStops={setPStops}
          onChangePSampler={setPSampler}
          onChangePTrials={setPTrials}
          onChangePSeed={setPSeed}
          onChangePStartup={setPStartup}
          onChangePWindow={setPWindow}
          onChangePInRatio={setPInRatio}
          onChangePBlind={setPBlind}
          onChangePMinOos={setPMinOos}
          onChangePPriceLimit={setPPriceLimit}
          onChangeMaxGapPct={setMaxGapPct}
          onChangeHeatmapScale={setHeatmapScale}
          onSubmit={() => {
            if (plateauState.loading || !heavyEnabled) return;
            const payload = buildPlateauPayload();
            const msg = validatePlateau(payload);
            if (msg) {
              toast(msg, 'warn');
              return;
            }
            runPlateau(payload);
          }}
          onRetry={() => plateauState.payload && runPlateau(plateauState.payload)}
        />
      )}

      {((embedded && advTab === 'optimize') || (!embedded && activeTab === 'optimize')) && (
        <BacktestOptimizePanel
          heavyEnabled={heavyEnabled}
          heavyNote={heavyNote}
          oKStart={oKStart}
          oKEnd={oKEnd}
          oKStep={oKStep}
          oPrimary={oPrimary}
          oStops={oStops}
          oInRatio={oInRatio}
          oMinOos={oMinOos}
          oTrials={oTrials}
          oSeed={oSeed}
          oStartup={oStartup}
          oSampler={oSampler}
          oPriceLimit={oPriceLimit}
          oCompare={oCompare}
          maxGapPct={maxGapPct}
          optimizeState={optimizeState}
          optimizeNotice={optimizeNotice}
          reanchorFields={renderReanchorFields('bt-opt-reanchor')}
          onSave={onSave}
          onSaveChecked={onSaveChecked}
          onChangeOKStart={setOKStart}
          onChangeOKEnd={setOKEnd}
          onChangeOKStep={setOKStep}
          onChangeOPrimary={setOPrimary}
          onChangeOStops={setOStops}
          onChangeOInRatio={setOInRatio}
          onChangeOMinOos={setOMinOos}
          onChangeOTrials={setOTrials}
          onChangeOSeed={setOSeed}
          onChangeOStartup={setOStartup}
          onChangeOSampler={setOSampler}
          onChangeOPriceLimit={setOPriceLimit}
          onChangeOCompare={setOCompare}
          onChangeMaxGapPct={setMaxGapPct}
          onSubmit={() => {
            if (optimizeState.loading || !heavyEnabled) return;
            const payload = buildOptimizePayload();
            const msg = validateOptimize(payload);
            if (msg) {
              toast(msg, 'warn');
              return;
            }
            runOptimize(payload);
          }}
          onRetry={() => optimizeState.payload && runOptimize(optimizeState.payload)}
        />
      )}
    </>
  );

  return (
    <div id="bt-root" className="space-y-4">
      {!embedded && optionsCodes.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-card border border-border bg-surface px-3.5 py-2.5 text-xs">
          <span className="font-semibold text-ink">可用本地缓存代码</span>
          {optionsCodes.map((c) => {
            const pCode = plainCode(String(c.code || ''));
            const isShort = !LONG_CODES.has(pCode);
            return (
              <button
                key={String(c.code)}
                type="button"
                onClick={() => {
                  setBtCode(String(c.code || ''));
                  saveValue('bt-code', String(c.code || ''), 'backtest');
                }}
                className="inline-flex items-center gap-1 rounded-[5px] border border-border bg-surface-2 px-2 py-0.5 font-mono text-[11px] text-ink hover:border-accent"
              >
                <span>{pCode}</span>
                {Boolean(c.name) && String(c.name) !== String(c.code) && <span className="font-sans text-ink-2">{String(c.name)}</span>}
                {isNum(c.bars_5m) && <span className="text-ink-3">({int(c.bars_5m)})</span>}
                {isShort && <Badge label="短历史" tone="warn" />}
              </button>
            );
          })}
        </div>
      )}

      <SectionCard
        id="bt-shell"
        title={
          embedded ? (
            <div className="flex items-center gap-2 text-xs font-semibold text-ink">
              <Play className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              <span>① 单次回测 & 绩效报告</span>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="回测方式切换">
              {[
                { id: 'single', label: '① 单次回测 & 绩效报告', icon: Play },
                { id: 'plateau', label: '② 滚动参数高原', icon: Sliders },
                { id: 'optimize', label: '③ 参数搜索（TPE）', icon: Search },
              ].map((t) => {
                const Icon = t.icon;
                const active = activeTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => {
                      setActiveTab(t.id as 'single' | 'plateau' | 'optimize');
                      store.save('active-tab', t.id);
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-xs font-semibold transition-colors ${
                      active ? 'bg-accent text-white' : 'bg-surface-2 text-ink-2 hover:text-ink'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    {t.label}
                  </button>
                );
              })}
            </div>
          )
        }
        subtitle={
          embedded || activeTab === 'single'
            ? '使用上方账户费用、标的代码与区间上下限，跑一次 5 分钟撮合回测（单网格 · 每次 1 手 · 自动底仓）。'
            : activeTab === 'plateau'
              ? '滚动窗口：样本内选参、样本外验证，最后锁定稳健 k 与止损做最终盲测。'
              : '样本内用 TPE 寻找最优 k × 止损，再到样本外独立验证外推表现。'
        }
      >
        {(embedded || activeTab === 'single') && (
          <BacktestSinglePanel
            embedded={embedded}
            btCode={btCode}
            capital={capital}
            fee={fee}
            minFee={minFee}
            kVal={kVal}
            stopLoss={stopLoss}
            maxPos={maxPos}
            slippage={slippage}
            priceLimit={priceLimit}
            maxGapPct={maxGapPct}
            reanchorMode={reanchorMode}
            reanchorDays={reanchorDays}
            reanchorCooldown={reanchorCooldown}
            startDate={startDate}
            endDate={endDate}
            runState={runState}
            runNotice={runNotice}
            reportState={reportState}
            quantstatsEnabled={quantstatsEnabled}
            onSave={onSave}
            onChangeBtCode={setBtCode}
            onChangeCapital={setCapital}
            onChangeFee={setFee}
            onChangeMinFee={setMinFee}
            onChangeKVal={setKVal}
            onChangeStopLoss={setStopLoss}
            onChangeMaxPos={setMaxPos}
            onChangeSlippage={setSlippage}
            onChangePriceLimit={setPriceLimit}
            onChangeMaxGapPct={setMaxGapPct}
            onChangeReanchorMode={setReanchorMode}
            onChangeReanchorDays={setReanchorDays}
            onChangeReanchorCooldown={setReanchorCooldown}
            onChangeStartDate={setStartDate}
            onChangeEndDate={setEndDate}
            onSubmitRun={() => {
              if (runState.loading) return;
              const payload = buildRunPayload();
              const msg = validateRun(payload);
              if (msg) {
                toast(msg, 'warn');
                return;
              }
              runSingle(payload);
            }}
            onRetryRun={() => runState.payload && runSingle(runState.payload)}
            onChangeReportEngine={(engine) => setReportState((prev) => ({ ...prev, engine }))}
            onChangeReportMaxTrades={(maxTrades) => setReportState((prev) => ({ ...prev, maxTrades }))}
            onRunReport={runReport}
          />
        )}

        {!embedded && renderHeavyPanels()}
      </SectionCard>

      {embedded && (
        <details id="bt-advanced-verify" className="rounded-card border border-border bg-surface shadow-card">
          <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 px-4 py-3 text-xs font-semibold text-ink select-none hover:bg-surface-2/40">
            <span className="inline-flex items-center gap-2">
              <Sliders className="h-3.5 w-3.5 text-ink-2" aria-hidden="true" />
              <span>高级验证 · 滚动参数高原 & 参数搜索（TPE，重计算建议本地运行）</span>
            </span>
            <span className="inline-flex items-center gap-2">
              <Badge label={!heavyEnabled ? '生产已关闭' : '默认收起'} tone={!heavyEnabled ? 'warn' : 'idle'} />
              <ChevronDown className="h-4 w-4 text-ink-3" aria-hidden="true" />
            </span>
          </summary>
          <div className="border-t border-border p-4 space-y-4">
            <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="高级验证方式切换">
              {[
                { id: 'plateau', label: '② 滚动参数高原', icon: Sliders },
                { id: 'optimize', label: '③ 参数搜索（TPE）', icon: Search },
              ].map((t) => {
                const Icon = t.icon;
                const active = advTab === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => setAdvTab(t.id as 'plateau' | 'optimize')}
                    className={`inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-xs font-semibold transition-colors ${
                      active ? 'bg-accent text-white' : 'bg-surface-2 text-ink-2 hover:text-ink'
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                    {t.label}
                  </button>
                );
              })}
            </div>
            {renderHeavyPanels()}
          </div>
        </details>
      )}

      <p className="text-[11px] text-ink-3 leading-relaxed">
        {DATA_NOTE}
        <br />
        {FEATURE_NOTE}
      </p>
    </div>
  );
}
