import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronUp, Copy, Plus } from 'lucide-react';
import { api, isAbortError } from '@/lib/api';
import { arr, dateFull, days, firstNum, int, isNum, isObj, MISSING, money, num, obj, pct, price, ratioPct, signedPct } from '@/lib/format';
import { saveValue } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { useToast } from '@/components/ToastProvider';
import { Badge, BadgeTone } from '@/components/ui/Badge';
import { KpiGrid, SectionCard } from '@/components/ui/Card';
import { RegimeBanner } from '@/components/ui/RegimeBanner';
import { InlineNotice } from '@/components/ui/StatePanel';
import { ActiveGridModal } from '@/components/ActiveGridModal';
import { assetKindForCode, lotSizeForCode, minFeeErosion, summarizeGrid } from '@/lib/gridSummary';
import { formatBrokerParamsText, formatOrderLadderText } from '@/lib/liveOrderCard';
import { applyRegimeToGrid, isRegimeApplicableAsset, MarketRegimeData } from '@/lib/regimeAdjust';
import { GridLadderChart } from '@/components/charts/GridLadderChart';
import { BacktestWorkspace, SharedGridParams } from './BacktestWorkspace';

export interface GridPageProps {
  readonly defaultMode?: string;
}

function guessAsset(code: string): 'stock' | 'etf' | 'cb' {
  const digits = String(code || '').replace(/^[a-z]+[.:]?/i, '');
  if (/^(51|52|56|58|15|16)/.test(digits)) return 'etf';
  if (/^(11|12)/.test(digits)) return 'cb';
  return 'stock';
}

const ASSET_LABELS = { stock: '股票', etf: 'ETF', cb: '可转债' };
const ACCOUNT_PROFILES_KEY = 'finhub.account_profiles.v1';
const RECENT_CODES_KEY = 'finhub.grid_recent_codes.v1';

interface RecentCode {
  readonly code: string;
  readonly name: string;
}

function loadRecentCodes(): RecentCode[] {
  try {
    const raw = localStorage.getItem(RECENT_CODES_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((it) => it && typeof it.code === 'string' && it.code.trim()).slice(0, 5);
  } catch {
    return [];
  }
}

function saveRecentCode(code: string, name = ''): RecentCode[] {
  const clean = code.trim();
  if (!clean) return loadRecentCodes();
  const norm = clean.toUpperCase();
  const prev = loadRecentCodes();
  const existing = prev.find((it) => it.code.toUpperCase() === norm);
  const next = [
    { code: clean, name: name.trim() || existing?.name || '' },
    ...prev.filter((it) => it.code.toUpperCase() !== norm),
  ].slice(0, 5);
  try {
    localStorage.setItem(RECENT_CODES_KEY, JSON.stringify(next));
  } catch {
    // ignore
  }
  return next;
}

function defaultProfileFor(code: string) {
  const asset = guessAsset(code);
  if (asset === 'etf' || asset === 'cb') {
    return { fee_pct: 0.025, min_fee: 1, stamp_tax_pct: 0, transfer_fee_pct: 0 };
  }
  return { fee_pct: 0.025, min_fee: 5, stamp_tax_pct: 0.05, transfer_fee_pct: 0.001 };
}

function loadAccountProfile(code: string) {
  const asset = guessAsset(code);
  const defaults = defaultProfileFor(code);
  try {
    const raw = localStorage.getItem(ACCOUNT_PROFILES_KEY);
    const parsed = raw ? JSON.parse(raw) : {};
    const saved = parsed && typeof parsed === 'object' ? parsed[asset] : null;
    if (saved && typeof saved === 'object') {
      return {
        fee_pct: isNum(saved.fee_pct) ? saved.fee_pct : defaults.fee_pct,
        min_fee: isNum(saved.min_fee) ? saved.min_fee : defaults.min_fee,
        stamp_tax_pct: isNum(saved.stamp_tax_pct) ? saved.stamp_tax_pct : defaults.stamp_tax_pct,
        transfer_fee_pct: isNum(saved.transfer_fee_pct) ? saved.transfer_fee_pct : defaults.transfer_fee_pct,
      };
    }
  } catch {
    // ignore
  }
  return defaults;
}

function saveAccountProfile(code: string, prof: { fee_pct: number; min_fee: number; stamp_tax_pct: number; transfer_fee_pct: number }) {
  const asset = guessAsset(code);
  try {
    const raw = localStorage.getItem(ACCOUNT_PROFILES_KEY);
    const all = raw ? JSON.parse(raw) : {};
    all[asset] = prof;
    localStorage.setItem(ACCOUNT_PROFILES_KEY, JSON.stringify(all));
  } catch {
    // ignore
  }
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

  useEffect(() => {
    if (safeCode && safeCode !== code) {
      setCode(safeCode);
      saveValue('g-code', safeCode, 'grid');
      const p = loadAccountProfile(safeCode);
      setFeePct(String(p.fee_pct));
      setMinFee(String(p.min_fee));
      setStampTaxPct(String(p.stamp_tax_pct));
      setTransferFeePct(String(p.transfer_fee_pct));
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

  const validatePayload = (p: ReturnType<typeof buildPayload>) => {
    if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
    if (!isNum(p.fee_pct) || p.fee_pct < 0 || p.fee_pct > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(p.min_fee) || p.min_fee < 0 || p.min_fee > 100) return '最低佣金需在 0–100 元之间';
    if (!isNum(p.stamp_tax_pct) || p.stamp_tax_pct < 0 || p.stamp_tax_pct > 1) return '印花税需在 0–1% 之间';
    if (!isNum(p.transfer_fee_pct) || p.transfer_fee_pct < 0 || p.transfer_fee_pct > 1) return '过户费需在 0–1% 之间';
    if (p.lower != null && (!isNum(p.lower) || p.lower <= 0)) return '网格下限必须大于 0';
    if (p.upper != null && (!isNum(p.upper) || p.upper <= 0)) return '网格上限必须大于 0';
    if (p.lower != null && p.upper != null && p.upper <= p.lower) return '网格上限必须大于下限';
    if (!isNum(p.stop_loss_pct) || p.stop_loss_pct < 0 || p.stop_loss_pct > 50) return '止损需在 0–50% 之间';
    return '';
  };

  const fetchStock = useCallback(
    async (targetCode?: string) => {
      const payload = buildPayload();
      if (targetCode) payload.code = targetCode.trim();
      const msg = validatePayload(payload);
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
  const vol = obj(res.volatility);
  const liq = obj(res.liquidity);
  const trend = obj(res.trend);
  const axis = obj(res.axis);
  const mainGrid = obj(res.main_grid);
  const auxGrid = obj(res.aux_grid);
  const row = obj(screenRow);

  const curPrice = firstNum(quote, ['price', 'close']) ?? firstNum(row, ['close']);
  const changePct = firstNum(quote, ['change_pct']) ?? firstNum(row, ['change_pct']);
  const volAnn = firstNum(vol, ['vol_ann_pct', 'vol_ann']) ?? firstNum(row, ['vol_ann']);
  const atrPct = firstNum(vol, ['atr_pct']) ?? firstNum(row, ['atr_pct']);
  const amp20 = firstNum(row, ['amp20']);
  const halfLife = firstNum(row, ['half_life']);
  const adfP = firstNum(row, ['adf_p']);
  const hurst = firstNum(row, ['hurst']) ?? firstNum(trend, ['hurst']);
  const adx = firstNum(row, ['adx']) ?? firstNum(trend, ['adx']);
  const chWidth = firstNum(row, ['ch_width']);
  const crossings = firstNum(row, ['crossings']);
  const slopeAnn = firstNum(row, ['slope_ann']);
  const avgAmount = firstNum(row, ['avg_amount']) ?? firstNum(liq, ['avg_amount']);
  const turnover = firstNum(row, ['turnover']) ?? firstNum(quote, ['turnover']);
  const limitRatio = firstNum(row, ['limit_ratio']);
  const suspendRatio = firstNum(row, ['suspend_ratio']);
  const score = firstNum(row, ['score']) ?? firstNum(res, ['fit_score']);
  const lotSize = lotSizeForCode(code);
  const lotUnit = assetKindForCode(code) === 'cb' ? '张' : '股';
  const lotCost = isNum(curPrice) ? curPrice * lotSize : null;

  // Summary board calculation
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
  const boundTag =
    isNum(manualLower) || isNum(manualUpper)
      ? '含手动覆盖'
      : bandMode === 'pct_250'
        ? '250日分位箱体'
        : bandMode === 'median_atr'
          ? '中位数±3ATR'
          : '60日高低极值';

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
  const targetName = String(quote.name || row.name || '');
  const trimmedCode = code.trim();
  const resolvedAsset =
    String(row.asset || '').trim().toLowerCase() ||
    (/^[A-Za-z][A-Za-z0-9.-]{0,9}$/.test(trimmedCode) && !/^(sh|sz|bj)/i.test(trimmedCode)
      ? 'us_etf'
      : guessAsset(trimmedCode));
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
  const liveGridCount = regimeResult.gridCount;
  const liveBaseGrids = regimeResult.baseGrids;
  const liveBaseShares = regimeResult.baseShares;
  const liveEstCapital = regimeResult.estCapital;
  const liveBaseEstCapital = regimeResult.baseEstCapital;
  const ladderRows = regimeResult.ladderRows;
  const stopPrice = isNum(liveLower) && isNum(stopNum) && stopNum > 0 ? liveLower * (1 - stopNum / 100) : null;
  const regimeAppliedNote = regimeResult.applied && regimeData ? `${regimeData.label} · ${regimeData.grid_adjustment.note}` : null;

  const copyText = useCallback(
    async (text: string, okMsg: string) => {
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(text);
        } else {
          const ta = document.createElement('textarea');
          ta.value = text;
          ta.style.position = 'fixed';
          ta.style.opacity = '0';
          document.body.appendChild(ta);
          ta.select();
          document.execCommand('copy');
          document.body.removeChild(ta);
        }
        toast(okMsg, 'success');
      } catch {
        toast('复制失败，请检查浏览器剪贴板权限', 'warn');
      }
    },
    [toast],
  );

  let expectedAnnualPct: number | null = null;
  let returnLabel = '预计年化收益';
  if (btKind === 'plateau') {
    const bm = obj(obj(btLocked.blind).metrics);
    const lm = obj(btLocked.metrics);
    expectedAnnualPct = firstNum(bm, ['total_annual_pct', 'realized_annual_pct']) ?? firstNum(lm, ['total_annual_pct', 'realized_annual_pct']);
    returnLabel = '盲测年化收益';
  } else if (btKind === 'optimize') {
    expectedAnnualPct = firstNum(obj(btData.oos_metrics), ['total_annual_pct', 'realized_annual_pct']);
    returnLabel = '样本外年化收益';
  } else if (btKind === 'run') {
    expectedAnnualPct = firstNum(obj(btData.summary), ['total_annual_pct', 'realized_annual_pct']);
    returnLabel = '回测年化收益';
  }

  const inputCls =
    'h-8 w-full rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
  const labelCls = 'block text-[11px] font-medium text-ink-2 mb-1';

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
      <SectionCard
        id="grid-live-order-card"
        title={
          <div className="flex flex-wrap items-center gap-2">
            <span>实盘下单参数卡片</span>
            {(result || btLatest) && (
              <>
                <span className="font-mono text-xs text-accent">{String(quote.code || code)}</span>
                {targetName && <span className="text-xs font-medium text-ink-2">{targetName}</span>}
                <Badge label={kSource} tone="info" />
                {regimeResult.applied && regimeData && (
                  <Badge label={`已应用宏观微调（${regimeData.label}）`} tone={(regimeData.tone || 'info') as BadgeTone} />
                )}
              </>
            )}
          </div>
        }
        subtitle={
          result || btLatest
            ? regimeResult.applied && regimeData
              ? `宏观微调已生效：${regimeData.grid_adjustment.note}（仅作用于实盘参数卡片与挂单表，不改写 5 分钟回测参数）`
              : '可直接对照券商条件单 / 网格工具录入参数；运行 5 分钟回测后自动同步最新 K 与资金估算'
            : undefined
        }
        actions={
          (result || btLatest) && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                id="grid-add-active"
                disabled={!isNum(liveLower) || !isNum(liveUpper)}
                onClick={() => setAddActiveOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-control border border-accent bg-accent-soft px-3 py-1.5 text-xs font-semibold text-accent hover:bg-accent hover:text-white disabled:opacity-50"
              >
                <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                加入我的实盘网格
              </button>
              <button
                type="button"
                onClick={() =>
                  copyText(
                    formatBrokerParamsText({
                      code: String(quote.code || code),
                      name: targetName,
                      currentPrice: curPrice,
                      midAxis,
                      lower: liveLower,
                      upper: liveUpper,
                      stopPrice,
                      gapPct,
                      gridCount: liveGridCount,
                      lotSize,
                      lotUnit,
                      lotCost,
                      baseGrids: liveBaseGrids,
                      baseShares: liveBaseShares,
                      estCapital: liveEstCapital,
                      minFee: Number(minFee),
                      suggestedLots: feeWarning?.severity === 'warn' ? feeWarning.suggestedLots : null,
                      digits: displayDigits,
                      regimeNote: regimeAppliedNote,
                    }),
                    '已复制券商实盘参数',
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover"
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                复制券商参数
              </button>
              <button
                type="button"
                disabled={ladderRows.length === 0}
                onClick={() =>
                  copyText(
                    formatOrderLadderText(
                      String(quote.code || code),
                      targetName,
                      ladderRows,
                      lotUnit,
                      displayDigits,
                    ),
                    `已复制 ${ladderRows.length} 档挂单表`,
                  )
                }
                className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50"
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                复制挂单表
              </button>
              <button
                type="button"
                disabled={ladderRows.length === 0}
                aria-expanded={showLadderTable}
                onClick={() => setShowLadderTable((v) => !v)}
                className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50"
              >
                <span>{showLadderTable ? '收起挂单表' : `展开挂单表 (${ladderRows.length} 档)`}</span>
                {showLadderTable ? <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" /> : <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />}
              </button>
            </div>
          )
        }
      >
        {!result && !btLatest ? (
          <p className="text-xs text-ink-3">
            输入标的代码并点击下方「获取标的」后，此处自动生成可直接录入券商 APP 的实盘网格参数与挂单价位表。
          </p>
        ) : (
          <div className="space-y-3">
            <KpiGrid
              className="grid-cols-2 sm:grid-cols-3 xl:grid-cols-6"
              items={[
                {
                  label: '基准价（现价）',
                  value: isNum(curPrice) ? price(curPrice, displayDigits) : MISSING,
                  sub: isNum(midAxis) ? `参考中轴 ${price(midAxis, displayDigits)}` : undefined,
                },
                {
                  label: '网格运行区间',
                  value: isNum(liveLower) && isNum(liveUpper) ? `${price(liveLower, displayDigits)} ~ ${price(liveUpper, displayDigits)}` : MISSING,
                  sub: regimeResult.applied && isNum(effLower) && isNum(effUpper)
                    ? `基准 ${price(effLower, displayDigits)} ~ ${price(effUpper, displayDigits)}${stopPrice != null ? ` · 止损 ${price(stopPrice, displayDigits)}` : ''}`
                    : stopPrice != null
                      ? `破网止损 ${price(stopPrice, displayDigits)}`
                      : '未设止损',
                },
                {
                  label: '等比格距 / 总格数',
                  value: `${isNum(gapPct) ? pct(gapPct, 2) : MISSING} · ${isNum(liveGridCount) ? `${int(liveGridCount)} 格` : MISSING}`,
                  sub: isNum(kSummary) ? `K = ${num(kSummary, 2)} × ATR%` : kSource,
                },
                {
                  label: '每格委托数量',
                  value: `1 手（${lotSize} ${lotUnit}）`,
                  tone: feeWarning?.severity === 'warn' ? 'warn' : '',
                  sub:
                    feeWarning?.severity === 'warn'
                      ? `低于 ${num(Number(minFee), 1)} 元最低佣金，建议 ≥ ${feeWarning.suggestedLots ?? 2} 手`
                      : feeWarning?.severity === 'info'
                        ? `单格约 ${money(lotCost)} · 往返约 ${num(feeWarning.roundTripCostAmount, 2)} 元（占格距 ${pct(feeWarning.costToGapRatioPct, 1)}）`
                        : isNum(lotCost)
                          ? `单格约 ${money(lotCost)}`
                          : undefined,
                },
                {
                  label: '建议初始底仓',
                  value: isNum(liveBaseGrids) && isNum(liveBaseShares) ? `${int(liveBaseGrids)} 格（${int(liveBaseShares)} ${lotUnit}）` : MISSING,
                  sub: regimeResult.applied && isNum(baseGrids)
                    ? `基准 ${int(baseGrids)} 格${liveBaseEstCapital > 0 ? ` · 底仓约 ${money(liveBaseEstCapital)}` : ''}`
                    : liveBaseEstCapital > 0
                      ? `底仓约 ${money(liveBaseEstCapital)}`
                      : undefined,
                },
                {
                  label: '预计总资金上限',
                  value: isNum(liveEstCapital) ? money(liveEstCapital) : MISSING,
                  sub: regimeResult.applied && isNum(estCapital)
                    ? `基准 ${money(estCapital)}`
                    : summary.capitalSource === 'backtest'
                      ? '来自 5 分钟回测资金占用'
                      : '含佣金与过户费估算',
                },
              ]}
            />

            {feeWarning && (
              <InlineNotice tone={feeWarning.severity}>
                {feeWarning.severity === 'warn' ? (
                  <>
                    单格 1 手金额约 <span className="font-mono">{money(feeWarning.lotCost)}</span> 元，按最低佣金{' '}
                    <span className="font-mono">{num(Number(minFee), 2)}</span> 元折算往返成本约{' '}
                    <span className="font-mono">{num(feeWarning.roundTripCostAmount, 2)}</span> 元（{' '}
                    <span className="font-mono">{pct(feeWarning.roundTripCostPct, 2)}</span>
                    {feeWarning.costToGapRatioPct != null && (
                      <>，占当前格距 <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span></>
                    )}
                    ）；建议每格提高至{' '}
                    <span className="font-mono">{feeWarning.suggestedLots ?? 2}</span> 手或将格距放宽至{' '}
                    <span className="font-mono">≥ {pct(feeWarning.suggestedGapPct, 2)}</span>。
                  </>
                ) : (
                  <>
                    单格 1 手金额约 <span className="font-mono">{money(feeWarning.lotCost)}</span> 元，按最低佣金{' '}
                    <span className="font-mono">{num(Number(minFee), 2)}</span> 元折算往返成本约{' '}
                    <span className="font-mono">{num(feeWarning.roundTripCostAmount, 2)}</span> 元（{' '}
                    <span className="font-mono">{pct(feeWarning.roundTripCostPct, 2)}</span>），当前格距{' '}
                    <span className="font-mono">{pct(feeWarning.gapPct, 2)}</span>（覆盖{' '}
                    <span className="font-mono">{num(feeWarning.coverMultiple, 1)}</span> 倍，成本仅占单格毛利约{' '}
                    <span className="font-mono">{pct(feeWarning.costToGapRatioPct, 1)}</span>），影响较小。
                  </>
                )}
              </InlineNotice>
            )}

            {showLadderTable && ladderRows.length > 0 && (
              <div className="max-h-72 overflow-y-auto rounded-[8px] border border-border">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="sticky top-0 border-b border-border bg-surface-2 text-[11px] text-ink-2">
                    <tr>
                      <th className="px-3 py-2 font-semibold">档位</th>
                      <th className="px-3 py-2 font-semibold">买入价</th>
                      <th className="px-3 py-2 font-semibold">对应卖出价</th>
                      <th className="px-3 py-2 font-semibold">每格数量</th>
                      <th className="px-3 py-2 font-semibold">单格参考金额</th>
                      <th className="px-3 py-2 font-semibold">建仓状态</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/70">
                    {ladderRows.map((item) => (
                      <tr key={item.index} className={item.isBase ? 'bg-accent-soft/20' : 'bg-surface'}>
                        <td className="px-3 py-1.5 font-mono text-ink-3">#{item.index}</td>
                        <td className="px-3 py-1.5 font-mono font-medium text-ink">{price(item.buyPrice, displayDigits)}</td>
                        <td className="px-3 py-1.5 font-mono text-ink">{price(item.sellPrice, displayDigits)}</td>
                        <td className="px-3 py-1.5 font-mono text-ink-2">{item.shares} {lotUnit}</td>
                        <td className="px-3 py-1.5 font-mono text-ink-2">{money(item.estAmount)}</td>
                        <td className="px-3 py-1.5">
                          <Badge label={item.isBase ? '建议底仓(挂卖)' : '下方挂买'} tone={item.isBase ? 'info' : 'idle'} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </SectionCard>

      {/* Top Hero Split: Sidebar Form + Stock Card */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[360px_1fr] items-start">
        <form
          id="grid-form"
          onSubmit={(e) => {
            e.preventDefault();
            fetchStock();
          }}
          className="rounded-card border border-border bg-surface p-4 shadow-card space-y-4"
          noValidate
        >
          {/* Section 1: Code */}
          <div className="space-y-2">
            <h2 className="text-xs font-bold uppercase tracking-wider text-ink-2">① 标的代码</h2>
            <div className="flex items-end gap-2">
              <div className="flex-1">
                <label htmlFor="g-code" className={labelCls}>标的代码</label>
                <input
                  id="g-code"
                  name="code"
                  type="text"
                  value={code}
                  maxLength={12}
                  placeholder="如 600000 / 510300"
                  onChange={(e) => {
                    const next = e.target.value;
                    setCode(next);
                    saveValue('g-code', next, 'grid');
                    const p = loadAccountProfile(next);
                    setFeePct(String(p.fee_pct));
                    setMinFee(String(p.min_fee));
                    setStampTaxPct(String(p.stamp_tax_pct));
                    setTransferFeePct(String(p.transfer_fee_pct));
                  }}
                  className={inputCls}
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
                      onClick={() => {
                        setCode(it.code);
                        saveValue('g-code', it.code, 'grid');
                        const p = loadAccountProfile(it.code);
                        setFeePct(String(p.fee_pct));
                        setMinFee(String(p.min_fee));
                        setStampTaxPct(String(p.stamp_tax_pct));
                        setTransferFeePct(String(p.transfer_fee_pct));
                        fetchStock(it.code);
                      }}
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
                <label htmlFor="g-fee" className={labelCls}>单边佣金（%）</label>
                <input id="g-fee" type="number" min="0" max="0.3" step="0.005" value={feePct} onChange={(e) => setFeePct(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label htmlFor="g-min-fee" className={labelCls}>最低佣金（元）</label>
                <input id="g-min-fee" type="number" min="0" max="100" step="0.1" value={minFee} onChange={(e) => setMinFee(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label htmlFor="g-stamp-tax" className={labelCls}>卖出印花税（%）</label>
                <input id="g-stamp-tax" type="number" min="0" max="1" step="0.01" value={stampTaxPct} onChange={(e) => setStampTaxPct(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label htmlFor="g-transfer-fee" className={labelCls}>单边过户费率（%）</label>
                <input id="g-transfer-fee" type="number" min="0" max="1" step="0.001" value={transferFeePct} onChange={(e) => setTransferFeePct(e.target.value)} className={inputCls} />
              </div>
            </div>
          </details>

          {/* Section 3: Band & Stop Loss */}
          <div className="border-t border-border pt-3 space-y-2.5">
            <h2 className="text-xs font-bold uppercase tracking-wider text-ink-2">③ 区间上下限与止损控制</h2>
            <div>
              <label htmlFor="g-band-mode" className={labelCls}>自动区间算法（留空上下限时生效）</label>
              <select id="g-band-mode" value={bandMode} onChange={(e) => setBandMode(e.target.value)} className={inputCls}>
                <option value="pct_250">近 250 日分位箱体（P15~P85 ± 0.5ATR）</option>
                <option value="median_atr">60 日中位数 ± 3×ATR（波动率自适应）</option>
                <option value="60d_hl">近 60 日高低极值（原有算法）</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <div>
                <label htmlFor="g-lower" className={labelCls}>网格下限（元）</label>
                <input id="g-lower" type="number" min="0" step="0.01" placeholder="自动" value={lower} onChange={(e) => setLower(e.target.value)} className={inputCls} />
              </div>
              <div>
                <label htmlFor="g-upper" className={labelCls}>网格上限（元）</label>
                <input id="g-upper" type="number" min="0" step="0.01" placeholder="自动" value={upper} onChange={(e) => setUpper(e.target.value)} className={inputCls} />
              </div>
            </div>
            <div>
              <label htmlFor="g-stop" className={labelCls}>破网止损（%，0=关闭）</label>
              <input id="g-stop" type="number" min="0" max="50" step="1" value={stopLossPct} onChange={(e) => setStopLossPct(e.target.value)} className={inputCls} />
            </div>
          </div>
        </form>

        {/* Stock Diagnostic Wide Card */}
        <SectionCard
          title={
            result ? (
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
            result
              ? `现价 ${isNum(curPrice) ? price(curPrice, 3) : MISSING} · 涨跌 ${isNum(changePct) ? signedPct(changePct, 2) : MISSING} · 数据日期 ${res.as_of ? dateFull(res.as_of) : MISSING}`
              : '由后端行情与网格筛选表接口实时获取，涵盖波动率、均值回归、趋势与流动性全维指标'
          }
        >
          {Boolean(error) && (
            <InlineNotice tone="warn" className="mb-3">
              获取标的信息失败：{String((error as { message?: string })?.message || error)}
            </InlineNotice>
          )}

          {!result ? (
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
                  klines={arr<Record<string, unknown>>(res.kline_tail)}
                  digits={guessAsset(code) === 'stock' ? 2 : 3}
                  height={330}
                />
              </div>
            </div>
          )}
        </SectionCard>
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
      <SectionCard
        id="grid-summary"
        title="④ 网格方案总结看板"
        subtitle={
          !result && !btLatest
            ? '单网格每次固定 1 手 · 获取标的或运行 5 分钟回测后自动填入数值'
            : `${String(quote.name || code)} · ${kSource} · 单网格每次 1 手`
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
            { label: '价格中轴', value: isNum(midAxis) ? price(midAxis, 3) : MISSING, sub: isNum(firstNum(axis, ['median60'])) ? `60日中位 ${price(firstNum(axis, ['median60']), 3)}` : undefined },
            { label: '参数 K（密度）', value: isNum(kSummary) ? num(kSummary, 2) : MISSING, sub: kSource },
            { label: '网格间距', value: isNum(gapPct) ? pct(gapPct, 2) : MISSING, sub: '精确等比档位 · k × ATR%' },
            { label: '网格总格数', value: isNum(gridCount) ? `${int(gridCount)} 格` : MISSING, sub: summary.gridSource === 'backtest' ? '来自 5 分钟回测 buy_levels' : `每次固定 ${lotSize} ${lotUnit}` },
            { label: '默认底仓格数', value: isNum(baseGrids) ? `${int(baseGrids)} 格` : MISSING, sub: isNum(baseGrids) && isNum(curPrice) ? `按最新价 ${price(curPrice, 3)} 元的上方待卖档位` : undefined },
            { label: '预计所需总资金', value: isNum(estCapital) ? money(estCapital) : MISSING, sub: isNum(lotCost) ? `单格 1 手 ≈ ${money(lotCost)}${summary.capitalSource === 'backtest' ? ' · 回测 capital_required' : ' · 含佣金与过户费'}` : undefined },
            {
              label: returnLabel,
              value: isNum(expectedAnnualPct) ? signedPct(expectedAnnualPct, 2) : MISSING,
              tone: isNum(expectedAnnualPct) ? (expectedAnnualPct > 0 ? 'up' : expectedAnnualPct < 0 ? 'down' : '') : '',
              sub: btLatest ? '来自 5 分钟回测引擎' : '运行 5 分钟回测或寻优后显示',
            },
          ]}
        />
      </SectionCard>

      <ActiveGridModal
        open={addActiveOpen}
        initial={{
          code: String(quote.code || code),
          asset: guessAsset(String(quote.code || code)),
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
