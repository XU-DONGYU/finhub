import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, isAbortError } from '@/lib/api';
import { arr, firstNum, isNum, isObj, obj } from '@/lib/format';
import { saveValue } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { useToast } from '@/components/ToastProvider';
import { RegimeBanner } from '@/components/ui/RegimeBanner';
import { ActiveGridModal } from '@/components/ActiveGridModal';
import { minFeeErosion, summarizeGrid } from '@/lib/gridSummary';
import { applyRegimeToGrid, isRegimeApplicableAsset, MarketRegimeData } from '@/lib/regimeAdjust';
import {
  guessAsset,
  loadAccountProfile,
  loadRecentCodes,
  RecentCode,
  saveAccountProfile,
  saveRecentCode,
} from '@/components/grid/constants';
import {
  copyTextToClipboard,
  extractGridDiagnostics,
  resolveAssetForRegime,
  resolveBacktestReturnMetric,
  resolveBoundTag,
  validateGridPayload,
} from '@/components/grid/helpers';
import { GridLiveOrderSection } from '@/components/grid/GridLiveOrderSection';
import { GridParamForm } from '@/components/grid/GridParamForm';
import { GridDiagnosticsSection } from '@/components/grid/GridDiagnosticsSection';
import { GridSummarySection } from '@/components/grid/GridSummarySection';
import { BacktestWorkspace, SharedGridParams } from './BacktestWorkspace';

export interface GridPageProps {
  readonly defaultMode?: string;
}

export function GridPage(_props: Readonly<GridPageProps>) {
  const [searchParams] = useSearchParams();
  const { setGlobalDates } = useGlobalState();
  const { toast } = useToast();

  const rawParamCode = (searchParams.get('code') || '').trim();
  const safeCode = /^[A-Za-z0-9._-]{2,12}$/.test(rawParamCode) ? rawParamCode : '';
  const autorun = searchParams.get('autorun') === '1';

  const [code, setCode] = useState<string>(() => {
    if (safeCode) {
      saveValue('g-code', safeCode, 'grid');
      return safeCode;
    }
    return '600000';
  });
  const [recentCodes, setRecentCodes] = useState<RecentCode[]>(loadRecentCodes);

  const initialProfile = useMemo(() => loadAccountProfile(safeCode || '600000'), [safeCode]);
  const [feePct, setFeePct] = useState<string>(String(initialProfile.fee_pct));
  const [minFee, setMinFee] = useState<string>(String(initialProfile.min_fee));
  const [stampTaxPct, setStampTaxPct] = useState<string>(String(initialProfile.stamp_tax_pct));
  const [transferFeePct, setTransferFeePct] = useState<string>(String(initialProfile.transfer_fee_pct));

  const [bandMode, setBandMode] = useState<string>('pct_250');
  const [lower, setLower] = useState<string>('');
  const [upper, setUpper] = useState<string>('');
  const [stopLossPct, setStopLossPct] = useState<string>('5');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [screenRow, setScreenRow] = useState<Record<string, unknown> | null>(null);
  const [btLatest, setBtLatest] = useState<{ kind: 'run' | 'plateau' | 'optimize'; data: Record<string, unknown> } | null>(null);
  const [showLadderTable, setShowLadderTable] = useState(false);
  const [addActiveOpen, setAddActiveOpen] = useState(false);
  const queryClient = useQueryClient();
  const [applyRegime, setApplyRegime] = useState(false);

  const regimeQuery = useQuery({
    queryKey: ['market', 'regime'],
    queryFn: ({ signal }) => api.marketRegime({ signal }),
    staleTime: 300_000,
  });
  const regimeData = (isObj(regimeQuery.data?.data) ? regimeQuery.data?.data : null) as MarketRegimeData | null;

  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    abortRef.current = new AbortController();
    return () => abortRef.current?.abort();
  }, []);

  const applyProfileForCode = useCallback((nextCode: string) => {
    const p = loadAccountProfile(nextCode);
    setFeePct(String(p.fee_pct));
    setMinFee(String(p.min_fee));
    setStampTaxPct(String(p.stamp_tax_pct));
    setTransferFeePct(String(p.transfer_fee_pct));
  }, []);

  useEffect(() => {
    if (safeCode && safeCode !== code) {
      setCode(safeCode);
      saveValue('g-code', safeCode, 'grid');
      applyProfileForCode(safeCode);
    }
  }, [safeCode]);

  const buildPayload = useCallback(() => {
    const rawLower = lower.trim();
    const rawUpper = upper.trim();
    return {
      code: code.trim(),
      capital: 100000,
      fee_pct: Number(feePct),
      min_fee: Number(minFee),
      stamp_tax_pct: Number(stampTaxPct),
      transfer_fee_pct: Number(transferFeePct),
      lower: rawLower === '' ? null : Number(rawLower),
      upper: rawUpper === '' ? null : Number(rawUpper),
      band_mode: bandMode || 'pct_250',
      main_ratio: 1.0,
      init_position: 0.0,
      stop_loss_pct: Number(stopLossPct),
    };
  }, [code, feePct, minFee, stampTaxPct, transferFeePct, lower, upper, bandMode, stopLossPct]);

  const getSharedParams = useCallback((): SharedGridParams => {
    const p = buildPayload();
    return {
      code: p.code,
      fee: p.fee_pct,
      min_fee: p.min_fee,
      stamp_tax_pct: p.stamp_tax_pct,
      transfer_fee_pct: p.transfer_fee_pct,
      lower: p.lower,
      upper: p.upper,
      band_mode: p.band_mode,
      stop_loss_pct: p.stop_loss_pct,
    };
  }, [buildPayload]);

  const fetchStock = useCallback(
    async (targetCode?: string) => {
      const payload = buildPayload();
      if (targetCode) payload.code = targetCode.trim();
      const msg = validateGridPayload(payload);
      if (msg) {
        toast(msg, 'warn');
        return;
      }
      saveAccountProfile(payload.code, {
        fee_pct: payload.fee_pct,
        min_fee: payload.min_fee,
        stamp_tax_pct: payload.stamp_tax_pct,
        transfer_fee_pct: payload.transfer_fee_pct,
      });
      setRecentCodes(saveRecentCode(payload.code));
      setLoading(true);
      setError(null);

      const asset = guessAsset(payload.code);
      try {
        const [analyzeRes, screenRes] = await Promise.all([
          api.gridAnalyze(payload, { signal: abortRef.current?.signal }),
          api
            .screenerItems({ asset, q: payload.code, only_pass: false, page: 1, page_size: 10 }, { signal: abortRef.current?.signal })
            .catch(() => null),
        ]);
        const nextResult = isObj(analyzeRes?.data) ? analyzeRes.data : {};
        const items = arr<Record<string, unknown>>(screenRes?.data?.items);
        const plain = payload.code.replace(/^[a-z]+[.:]?/i, '');
        const matchedRow =
          items.find((it) => String(it.code || '').replace(/^[a-z]+[.:]?/i, '') === plain) || items[0] || null;
        setResult(nextResult);
        setScreenRow(matchedRow);
        const resolvedName = String(obj(nextResult.quote).name || matchedRow?.name || '');
        setRecentCodes(saveRecentCode(payload.code, resolvedName));
        if (nextResult.as_of) setGlobalDates({ market: String(nextResult.as_of) });
      } catch (err) {
        if (isAbortError(err)) return;
        setError(err);
      } finally {
        setLoading(false);
      }
    },
    [buildPayload, setGlobalDates, toast],
  );

  useEffect(() => {
    if (autorun && safeCode) {
      fetchStock(safeCode);
    }
  }, [autorun, safeCode]);

  const res = obj(result);
  const quote = obj(res.quote);
  const axis = obj(res.axis);
  const mainGrid = obj(res.main_grid);
  const auxGrid = obj(res.aux_grid);
  const row = obj(screenRow);
  const diagnostics = useMemo(() => extractGridDiagnostics(res, row, code), [res, row, code]);
  const { curPrice, atrPct, lotSize, lotUnit, lotCost } = diagnostics;

  const btKind = btLatest?.kind || '';
  const btData = obj(btLatest?.data);
  const btCfg = obj(btData.config);
  const btLocked = obj(btData.locked);
  const btBest = obj(btData.best);
  const btBestGrid = isObj(btLocked.grid_config) ? obj(btLocked.grid_config) : obj(btData.grid_config);

  const manualLower = lower.trim() ? Number(lower) : null;
  const manualUpper = upper.trim() ? Number(upper) : null;
  const autoLower = firstNum(btCfg, ['grid_lower', 'lower']) ?? firstNum(btBestGrid, ['grid_lower', 'lower']) ?? firstNum(mainGrid, ['lower']);
  const autoUpper = firstNum(btCfg, ['grid_upper', 'upper']) ?? firstNum(btBestGrid, ['grid_upper', 'upper']) ?? firstNum(mainGrid, ['upper']);
  const effLower = isNum(manualLower) ? manualLower : autoLower;
  const effUpper = isNum(manualUpper) ? manualUpper : autoUpper;
  const boundTag = resolveBoundTag(manualLower, manualUpper, bandMode);

  const median60 = firstNum(axis, ['median60']);
  const midAxis = firstNum(axis, ['recommended', 'median60']) ?? (isNum(effLower) && isNum(effUpper) ? (effLower + effUpper) / 2 : null);

  let kSummary: number | null = null;
  let kSource = '日线默认估算';
  if (btKind === 'plateau' && isNum(btLocked.k)) {
    kSummary = btLocked.k;
    kSource = '来自参数高原锁定';
  } else if (btKind === 'optimize' && isNum(obj(btBest.params).k)) {
    kSummary = obj(btBest.params).k as number;
    kSource = '来自 TPE 参数搜索';
  } else if (btKind === 'run' && isNum(btCfg.k)) {
    kSummary = btCfg.k;
    kSource = '来自 5 分钟单次回测';
  } else if (isNum(mainGrid.gap_pct) && isNum(atrPct) && atrPct > 0) {
    kSummary = Math.round((mainGrid.gap_pct / atrPct) * 100) / 100;
  }

  const gapPct =
    firstNum(btCfg, ['gap_pct']) ??
    firstNum(btBestGrid, ['gap_pct']) ??
    (isNum(kSummary) && isNum(atrPct) ? kSummary * atrPct : firstNum(mainGrid, ['gap_pct']));

  const backtestGrid = btLatest
    ? {
        buyLevels: firstNum(btCfg, ['buy_levels']) ?? firstNum(btBestGrid, ['buy_levels']),
        capitalRequired: firstNum(btCfg, ['capital_required']) ?? firstNum(btBestGrid, ['capital_required']),
        levels:
          arr<number>(btCfg.levels).length >= 2
            ? arr<number>(btCfg.levels)
            : arr<number>(btBestGrid.levels).length >= 2
              ? arr<number>(btBestGrid.levels)
              : null,
      }
    : null;
  const summary = summarizeGrid({
    code,
    lower: effLower,
    upper: effUpper,
    currentPrice: curPrice,
    gapPct,
    feePct: Number(feePct),
    minFee: Number(minFee),
    transferFeePct: Number(transferFeePct),
    backtest: backtestGrid,
    fallbackLevels: arr<number>(mainGrid.levels),
  });
  const gridCount = summary.gridCount;
  const baseGrids = summary.baseGrids;
  const estCapital = summary.estCapital;
  const feeWarning = minFeeErosion({
    code,
    currentPrice: curPrice,
    feePct: Number(feePct),
    minFee: Number(minFee),
    stampTaxPct: Number(stampTaxPct),
    transferFeePct: Number(transferFeePct),
    gapPct: isNum(gapPct) ? gapPct : null,
  });

  const stopNum = Number(stopLossPct);
  const displayDigits = guessAsset(code) === 'stock' ? 2 : 3;
  const displayCode = String(quote.code || code);
  const targetName = String(quote.name || row.name || '');
  const resolvedAsset = resolveAssetForRegime(row, code);
  const regimeApplicable = isRegimeApplicableAsset(resolvedAsset);
  const canApplyRegime = regimeApplicable && Boolean(regimeData?.grid_adjustment?.has_adjustment);

  const regimeResult = useMemo(
    () =>
      applyRegimeToGrid({
        code,
        asset: resolvedAsset,
        lower: effLower,
        upper: effUpper,
        currentPrice: curPrice,
        gapPct: gapPct ?? null,
        feePct: Number(feePct),
        minFee: Number(minFee),
        transferFeePct: Number(transferFeePct),
        rawBaseGrids: baseGrids,
        rawLevels: summary.levels,
        rawEstCapital: estCapital,
        adjustment: applyRegime && regimeApplicable ? regimeData?.grid_adjustment : null,
      }),
    [
      code,
      resolvedAsset,
      effLower,
      effUpper,
      curPrice,
      gapPct,
      feePct,
      minFee,
      transferFeePct,
      baseGrids,
      summary.levels,
      estCapital,
      applyRegime,
      regimeApplicable,
      regimeData,
    ],
  );

  const liveLower = regimeResult.lower;
  const liveUpper = regimeResult.upper;
  const stopPrice = isNum(liveLower) && isNum(stopNum) && stopNum > 0 ? liveLower * (1 - stopNum / 100) : null;
  const regimeAppliedNote = regimeResult.applied && regimeData ? `${regimeData.label} · ${regimeData.grid_adjustment.note}` : null;

  const copyText = useCallback(
    async (text: string, okMsg: string) => {
      try {
        await copyTextToClipboard(text);
        toast(okMsg, 'success');
      } catch {
        toast('复制失败，请检查浏览器剪贴板权限', 'warn');
      }
    },
    [toast],
  );

  const { expectedAnnualPct, returnLabel } = resolveBacktestReturnMetric(btKind, btLocked, btData);

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-bold tracking-tight text-ink">网格分析与 5 分钟回测工作台</h1>
        <p className="text-xs text-ink-3">单网格 · 每次固定 1 手 · 真实税费测算与滚动样本外回测</p>
      </div>

      {/* Market Regime Banner */}
      <RegimeBanner
        id="grid-regime-banner"
        regime={regimeData}
        loading={regimeQuery.isLoading}
        applicable={regimeApplicable}
        action={
          regimeData ? (
            <button
              id="g-regime-toggle"
              type="button"
              disabled={!canApplyRegime}
              aria-pressed={applyRegime && canApplyRegime}
              title={
                canApplyRegime
                  ? `切换后联动调整实盘下单参数卡片：${regimeData.grid_adjustment.note}`
                  : regimeData.grid_adjustment.note
              }
              onClick={() => setApplyRegime((v) => !v)}
              className={`rounded-control border px-2.5 py-1 text-[11px] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-55 ${
                applyRegime && canApplyRegime
                  ? 'border-accent bg-accent text-white'
                  : 'border-border-strong bg-surface text-ink hover:bg-surface-2'
              }`}
            >
              {!canApplyRegime
                ? '当前环境无需微调'
                : applyRegime
                  ? `已应用宏观微调（${regimeData.label}）`
                  : `应用宏观微调（${regimeData.label}）`}
            </button>
          ) : null
        }
      />

      {/* Live Order Parameter Card */}
      <GridLiveOrderSection
        hasData={Boolean(result || btLatest)}
        displayCode={displayCode}
        targetName={targetName}
        kSource={kSource}
        kSummary={kSummary}
        curPrice={curPrice}
        midAxis={midAxis}
        effLower={effLower}
        effUpper={effUpper}
        liveLower={liveLower}
        liveUpper={liveUpper}
        stopPrice={stopPrice}
        gapPct={gapPct}
        liveGridCount={regimeResult.gridCount}
        lotSize={lotSize}
        lotUnit={lotUnit}
        lotCost={lotCost}
        baseGrids={baseGrids}
        liveBaseGrids={regimeResult.baseGrids}
        liveBaseShares={regimeResult.baseShares}
        estCapital={estCapital}
        liveEstCapital={regimeResult.estCapital}
        liveBaseEstCapital={regimeResult.baseEstCapital}
        capitalSource={summary.capitalSource}
        minFee={minFee}
        feeWarning={feeWarning}
        displayDigits={displayDigits}
        regimeApplied={regimeResult.applied}
        regimeAppliedNote={regimeAppliedNote}
        regimeData={regimeData}
        ladderRows={regimeResult.ladderRows}
        showLadderTable={showLadderTable}
        onToggleLadderTable={() => setShowLadderTable((v) => !v)}
        onAddActive={() => setAddActiveOpen(true)}
        onCopy={copyText}
      />

      {/* Top Hero Split: Sidebar Form + Stock Card */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[360px_1fr] items-start">
        <GridParamForm
          code={code}
          recentCodes={recentCodes}
          feePct={feePct}
          minFee={minFee}
          stampTaxPct={stampTaxPct}
          transferFeePct={transferFeePct}
          bandMode={bandMode}
          lower={lower}
          upper={upper}
          stopLossPct={stopLossPct}
          loading={loading}
          onSubmit={() => fetchStock()}
          onCodeChange={(next) => {
            setCode(next);
            saveValue('g-code', next, 'grid');
            applyProfileForCode(next);
          }}
          onSelectRecent={(next) => {
            setCode(next);
            saveValue('g-code', next, 'grid');
            applyProfileForCode(next);
            fetchStock(next);
          }}
          onFeePctChange={setFeePct}
          onMinFeeChange={setMinFee}
          onStampTaxPctChange={setStampTaxPct}
          onTransferFeePctChange={setTransferFeePct}
          onBandModeChange={setBandMode}
          onLowerChange={setLower}
          onUpperChange={setUpper}
          onStopLossPctChange={setStopLossPct}
        />

        <GridDiagnosticsSection
          hasResult={Boolean(result)}
          code={code}
          quote={quote}
          row={row}
          res={res}
          mainGrid={mainGrid}
          auxGrid={auxGrid}
          klines={arr<Record<string, unknown>>(res.kline_tail)}
          error={error}
          diagnostics={diagnostics}
          stopPrice={stopPrice}
          displayDigits={displayDigits}
        />
      </div>

      {/* Embedded 5m Backtest Workbench */}
      <div id="grid-5m-workspace">
        <BacktestWorkspace
          embedded
          initialCode={safeCode}
          externalCode={code}
          getSharedParams={getSharedParams}
          onResult={(ev) => setBtLatest(ev)}
        />
      </div>

      {/* Summary Board */}
      <GridSummarySection
        hasData={Boolean(result || btLatest)}
        hasBacktest={Boolean(btLatest)}
        titleName={String(quote.name || code)}
        kSource={kSource}
        feeWarning={feeWarning}
        feePct={feePct}
        minFee={minFee}
        lotSize={lotSize}
        lotUnit={lotUnit}
        lotCost={lotCost}
        effLower={effLower}
        effUpper={effUpper}
        boundTag={boundTag}
        stopPrice={stopPrice}
        midAxis={midAxis}
        median60={median60}
        kSummary={kSummary}
        gapPct={gapPct}
        gridCount={gridCount}
        gridSource={summary.gridSource}
        baseGrids={baseGrids}
        curPrice={curPrice}
        estCapital={estCapital}
        capitalSource={summary.capitalSource}
        returnLabel={returnLabel}
        expectedAnnualPct={expectedAnnualPct}
      />

      <ActiveGridModal
        open={addActiveOpen}
        initial={{
          code: displayCode,
          asset: guessAsset(displayCode),
          name: targetName,
          status: 'active',
          lower_price: isNum(liveLower) ? Number(liveLower.toFixed(displayDigits)) : null,
          upper_price: isNum(liveUpper) ? Number(liveUpper.toFixed(displayDigits)) : null,
          step_pct: isNum(gapPct) && gapPct > 0 ? Math.round((gapPct / 100) * 1_000_000) / 1_000_000 : 0.025,
          base_price: isNum(curPrice) ? Number(curPrice.toFixed(displayDigits)) : null,
          lot_shares: lotSize,
        }}
        onClose={() => setAddActiveOpen(false)}
        onSaved={() => {
          queryClient.invalidateQueries({ queryKey: ['my-grids'] });
          queryClient.invalidateQueries({ queryKey: ['notify-daily-preview'] });
        }}
      />
    </div>
  );
}
