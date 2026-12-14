import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { ChevronDown, ExternalLink, FileText, Play, Search, Sliders } from 'lucide-react';
import { api, isAbortError } from '@/lib/api';
import {
  arr,
  firstNum,
  firstValue,
  humanizeKey,
  int,
  isNum,
  isObj,
  MISSING,
  money,
  num,
  obj,
  pct,
  stamp,
} from '@/lib/format';
import { memoryFor, saveValue } from '@/lib/memory';
import { useToast } from '@/components/ToastProvider';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid, SectionCard } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { EquityCurveChart, EquityPoint } from '@/components/charts/EquityCurveChart';
import { MatrixHeatmapChart } from '@/components/charts/MatrixHeatmapChart';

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

const DATA_NOTE =
  '5 分钟数据优先读取本地缓存（data/intraday.sqlite3）；首次回测未缓存标的时会自动按需调用 /backtest5m/ensure 拉取近 3 年 5 分钟历史与日线写入缓存（仅在点击运行时按需触发），后续回测直接秒级复用。日线用于计算网格区间与 ATR（无未来函数）。';
const FEATURE_NOTE =
  '涨跌停阈值用于跳过开盘即封板、无法成交的 5 分钟 bar（0 = 关闭）；绩效报告默认内置（自包含）引擎（零依赖；后端开启且选择 auto / quantstats 时优先 quantstats，未安装或生成失败时自动回退内置）；参数搜索在样本内用 TPE（optuna 缺失时退化为网格穷举）选参，再到样本外验证；参数高原可选穷举（热力图完整）或 TPE（更快但热力图稀疏）。以上均为历史回测结果，不代表未来收益，也不构成任何投资建议。';

const LONG_CODES = new Set(['600000', '601398', '002026', '002541', '300888']);

const DEFAULTS = {
  capital: 100000,
  fee: 0.025,
  min_fee: 5,
  k: 0.7,
  stop_loss_pct: 5,
  max_positions: 0,
  slippage_pct: 0.05,
  price_limit_pct: null as number | null,
  max_gap_pct: 8,
  reanchor_mode: 'none' as 'none' | 'breakout',
  reanchor_days: 3,
  reanchor_cooldown_days: 5,
  start: '',
  end: '',
  k_start: 0.5,
  k_end: 1.5,
  k_step: 0.05,
  stop_losses: '0,3,5,8',
  window_days: 126,
  in_sample_ratio: 0.7,
  final_blind_days: 63,
  min_oos_days: 30,
  primary_metric: 'total_annual_pct',
  optimize_min_oos_days: 30,
  plateau_sampler: 'auto',
  plateau_n_trials: 24,
  plateau_seed: 42,
  plateau_startup_trials: 8,
  n_trials: 40,
  seed: 42,
  sampler: 'tpe',
  startup_trials: 8,
  compare_grid: true,
  report_engine: 'builtin',
  report_max_trades: 200,
};

const METRIC_OPTIONS = [
  ['realized_annual_pct', '已实现年化'],
  ['total_annual_pct', '总年化'],
  ['total_return_pct', '总收益'],
  ['calmar', 'Calmar'],
  ['sharpe', 'Sharpe'],
  ['sortino', 'Sortino'],
  ['max_drawdown_pct', '最大回撤（越小越好）'],
  ['win_rate_pct', '胜率'],
  ['profit_factor', '盈亏比'],
] as const;

const METRIC_LABELS: Record<string, string> = {
  realized_annual_pct: '已实现年化',
  total_annual_pct: '总年化收益',
  total_return_pct: '总收益率',
  calmar: '卡玛比率',
  sharpe: '夏普比率',
  sortino: '索提诺比率',
  max_drawdown_pct: '最大回撤',
  win_rate_pct: '胜率',
  profit_factor: '盈亏比',
  stop_count: '止损次数',
  exposure_pct: '持仓暴露',
  trade_count: '交易次数',
};

const FIELD_LABELS: Record<string, string> = {
  ...METRIC_LABELS,
  code: '标的代码',
  name: '标的名称',
  start: '开始日期',
  end: '结束日期',
  start_date: '开始日期',
  end_date: '结束日期',
  bars_5m: '5分钟K线数',
  bars_daily: '日线K线数',
  trading_days: '交易日数',
  capital: '总资金',
  fee: '单边佣金率',
  fee_pct: '单边佣金率',
  min_fee: '最低佣金',
  slippage_pct: '滑点率',
  max_positions: '最大持仓格数',
  price_limit_pct: '涨跌停阈值',
  max_gap_pct: '最大格距上限',
  gap_capped: '触及格距上限',
  stamp_tax_rate: '卖出印花税率',
  stamp_tax_pct: '卖出印花税率',
  transfer_fee_pct: '单边过户费率（买卖各收一次）',
  tick_size: '最小变动价位',
  lot_size: '每手单位',
  single_lot: '单网格1手模式',
  auto_base_position: '自动建立底仓',
  reanchor_mode: '移网模式',
  reanchor_days: '移网触发连续天数',
  reanchor_cooldown_days: '移网冷却交易日',
  reanchor_count: '移网次数',
  reanchor_fees: '移网换手费用',
  reanchor_turnover: '移网换手成交额',
  band_mode: '区间算法',
  lower: '网格下限',
  upper: '网格上限',
  anchor_price: '锚定价格',
  shares_per_grid: '每格股数',
  gap_pct: '网格间距',
  k: '密度参数 k',
  stop_loss_pct: '破网止损',
  stop_loss: '破网止损',
  net_profit: '净利（含浮盈）',
  realized_pnl: '已实现盈亏',
  unrealized_pnl: '未实现盈亏',
  total_fees: '总交易费用',
  rate_commission: '按费率佣金',
  min_fee_surcharge: '最低佣金补足差额',
  min_fee_trades: '触发最低佣金笔数',
  min_fee_surcharge_pct: '补足差额占总费用',
  volatility_pct: '年化波动率',
  annual_pct: '年化收益率',
  rounds: '完整回合数',
  buy_count: '买入次数',
  sell_count: '卖出次数',
  skipped_buys: '资金不足跳过',
  limit_locked_bars: '涨跌停锁死K线',
  metrics_engine: '指标引擎',
  source: '数据来源',
  selection: '选参方式',
  plateau_score: '高原稳健分',
  atr_pct: '波动率 ATR%',
  capital_constrained: '资金受限拉宽',
  daily_context_end: '日线校准截止日',
  oos_coverage_days: '样本外覆盖天数',
  oos_coverage_months: '样本外覆盖月数',
  positive_oos_ratio: '样本外为正比例',
  fold_count: '有效窗口数',
  skipped_folds: '跳过窗口数',
  parameter_change_count: '参数变更次数',
  blind_positive: '盲测是否为正',
};

const REPORT_ENGINE_OPTIONS = [
  ['builtin', '内置（自包含，默认）'],
  ['auto', '自动（优先 quantstats）'],
  ['quantstats', 'quantstats（需后端开启）'],
] as const;

const REPORT_ENGINE_LABELS: Record<string, string> = {
  builtin: '内置（自包含）',
  auto: '自动（优先 quantstats）',
  quantstats: 'quantstats',
};

const REASON_LABELS: Record<string, string> = {
  grid: '网格成交',
  grid_gap: '跳空成交',
  stop: '破网止损',
  stop_liquidation: '止损清仓',
  reanchor_sell: '移网平旧仓',
  reanchor_buy: '移网建新底仓',
  auto_base: '初始底仓',
  init_base: '初始底仓',
  init: '初始建仓',
};

function plainCode(code: string): string {
  return String(code || '').replace(/^[a-z]+[.:]?/i, '');
}

function formatK(value: unknown): string {
  if (!isNum(value)) return MISSING;
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

function metricLabel(key: string): string {
  return METRIC_LABELS[key] || humanizeKey(key);
}

function metricText(key: string, value: unknown): string {
  if (!isNum(value)) return MISSING;
  return String(key).endsWith('_pct') ? pct(value, 2) : num(value, 2);
}

function formatScalar(value: unknown): string {
  if (!isNum(value)) return MISSING;
  if (Number.isInteger(value)) return int(value);
  const abs = Math.abs(value);
  if (abs >= 1000) return int(value);
  if (abs >= 1) return value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
}

function formatBytes(value: unknown): string {
  if (!isNum(value) || value < 0) return MISSING;
  if (value >= 1048576) return (value / 1048576).toFixed(2) + ' MB';
  if (value >= 1024) return (value / 1024).toFixed(1) + ' KB';
  return int(value) + ' B';
}

function formatDurationMs(value: unknown): string {
  if (!isNum(value) || value < 0) return MISSING;
  if (value < 1000) return int(value) + ' ms';
  const seconds = value / 1000;
  if (seconds < 60) return seconds.toFixed(1) + ' 秒';
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return int(minutes) + ' 分 ' + int(rest) + ' 秒';
}

function optimizeParamsText(params: unknown): string {
  const source = obj(params);
  const k = firstNum(source, ['k', 'k_value']);
  const stop = firstNum(source, ['stop_loss', 'stop_loss_pct']);
  const parts: string[] = [];
  if (k != null) parts.push('k ' + formatK(k));
  if (stop != null) parts.push('止损 ' + formatK(stop) + '%');
  return parts.length ? parts.join(' · ') : MISSING;
}

function asOptionalNum(raw: string): number | null {
  const s = raw.trim();
  return s === '' ? null : Number(s);
}

function isCacheMissingError(error: unknown): boolean {
  const msg = String((error as { message?: string })?.message || '');
  return (
    msg.includes('没有 5 分钟数据') ||
    msg.includes('5 分钟历史仅') ||
    msg.includes('缓存不存在') ||
    msg.includes('没有日线数据') ||
    msg.includes('缓存中没有')
  );
}

function isBusyConflictError(error: unknown): boolean {
  const err = error as { status?: number; code?: string } | null;
  return Boolean(err && (err.status === 409 || err.code === 'CONFLICT'));
}

function expectedLatestTradingDay(): string {
  // 按北京时间（UTC+8）估算最新应收盘交易日；法定节假日由后端 15 分钟冷却兜底。
  const now = new Date();
  const cstMs = now.getTime() + 8 * 3600 * 1000;
  const cst = new Date(cstMs);
  const weekday = cst.getUTCDay(); // 0=Sun, 6=Sat
  const hour = cst.getUTCHours();
  const minute = cst.getUTCMinutes();
  let deltaDays = 0;
  if (weekday === 6) deltaDays = 1;
  else if (weekday === 0) deltaDays = 2;
  else if (hour < 15 || (hour === 15 && minute < 30)) deltaDays = weekday === 1 ? 3 : 1;
  const target = new Date(cstMs - deltaDays * 86400 * 1000);
  const y = target.getUTCFullYear();
  const m = String(target.getUTCMonth() + 1).padStart(2, '0');
  const d = String(target.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function matchAdaptableMinOos(error: unknown, currentMinOos: number): number | null {
  const msg = String((error as { message?: string })?.message || '');
  if (!msg.includes('样本外覆盖不足') && !msg.includes('样本外只有')) return null;
  const m = msg.match(/(?:仅|只有|实际)\s*(\d+)\s*个/);
  const avail = m ? Number(m[1]) : NaN;
  if (!Number.isFinite(avail) || avail < 10 || avail >= currentMinOos) return null;
  return Math.max(10, Math.min(30, avail));
}

function parseStops(raw: string): number[] {
  return raw
    .split(/[\s,，、;；]+/)
    .map(Number)
    .filter((n) => Number.isFinite(n) && n >= 0);
}

function KvList({ source, skip = [] }: { readonly source: Record<string, unknown>; readonly skip?: readonly string[] }) {
  const keys = Object.keys(source)
    .filter((k) => !skip.includes(k))
    .filter((k) => {
      const v = source[k];
      return isNum(v) || typeof v === 'string' || typeof v === 'boolean';
    });
  if (!keys.length) return <p className="text-xs text-ink-3">该区块没有可展示的标量字段。</p>;
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-2 text-xs">
      {keys.map((k) => {
        const v = source[k];
        const disp = isNum(v) ? formatScalar(v) : typeof v === 'boolean' ? (v ? '是' : '否') : String(v);
        return (
          <div key={k} className="flex items-baseline justify-between gap-2 border-b border-border/50 py-1">
            <dt className="text-ink-2">
              {FIELD_LABELS[k] || humanizeKey(k)}
              <span className="ml-1 font-mono text-[10px] text-ink-3">{k}</span>
            </dt>
            <dd className="font-mono font-medium text-ink">{disp}</dd>
          </div>
        );
      })}
    </dl>
  );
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
  const [reanchorMode, setReanchorMode] = useState(() => (store.text('bt-reanchor-mode', DEFAULTS.reanchor_mode) === 'breakout' ? 'breakout' : 'none'));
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

  // Async execution states
  const [runState, setRunState] = useState<{ loading: boolean; data: Record<string, unknown> | null; error: unknown; payload: Record<string, unknown> | null }>({
    loading: false,
    data: null,
    error: null,
    payload: null,
  });
  const [plateauState, setPlateauState] = useState<{ loading: boolean; data: Record<string, unknown> | null; error: unknown; payload: Record<string, unknown> | null }>({
    loading: false,
    data: null,
    error: null,
    payload: null,
  });
  const [optimizeState, setOptimizeState] = useState<{ loading: boolean; data: Record<string, unknown> | null; error: unknown; payload: Record<string, unknown> | null }>({
    loading: false,
    data: null,
    error: null,
    payload: null,
  });
  const [runNotice, setRunNotice] = useState<string>('');
  const [plateauNotice, setPlateauNotice] = useState<string>('');
  const [optimizeNotice, setOptimizeNotice] = useState<string>('');
  const ensureInFlightRef = useRef<Map<string, Promise<Record<string, unknown> | null>>>(new Map());
  const incrementalCheckedAtRef = useRef<Map<string, number>>(new Map());
  const [reportState, setReportState] = useState<{
    engine: string;
    requested: string;
    maxTrades: number;
    loading: boolean;
    data: Record<string, unknown> | null;
    error: unknown;
  }>({
    engine: DEFAULTS.report_engine,
    requested: DEFAULTS.report_engine,
    maxTrades: DEFAULTS.report_max_trades,
    loading: false,
    data: null,
    error: null,
  });

  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => {
    abortRef.current = new AbortController();
    return () => {
      abortRef.current?.abort();
    };
  }, []);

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

  const caps = isObj(optionsQuery.data?.data?.capabilities)
    ? (optionsQuery.data!.data!.capabilities as Record<string, unknown>)
    : null;
  const heavyEnabled = caps ? caps.heavy_backtest_enabled !== false : true;
  const quantstatsEnabled = caps ? caps.quantstats_enabled !== false : true;
  const heavyNote = String(
    caps?.heavy_backtest_note ||
      '当前为轻量生产模式（2C2G），已关闭在线参数高原与 TPE 寻优；请在本地开发机运行，或设置 FINHUB_HEAVY_BACKTEST_ENABLED=1 开启。',
  );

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

  const validateReanchor = (p: Record<string, any>) => {
    if (!['none', 'breakout'].includes(String(p.reanchor_mode || 'none')))
      return '移网模式只能是静态（none）或滚动再锚定（breakout）';
    if (!Number.isInteger(p.reanchor_days) || p.reanchor_days < 1 || p.reanchor_days > 30)
      return '移网触发连续天数需为 1–30 的整数';
    if (!Number.isInteger(p.reanchor_cooldown_days) || p.reanchor_cooldown_days < 0 || p.reanchor_cooldown_days > 60)
      return '移网冷却交易日需为 0–60 的整数';
    if (p.reanchor_mode === 'breakout' && (p.lower != null || p.upper != null))
      return '动态移网模式下请留空区间上下限，由区间算法滚动重算';
    return '';
  };

  const validateRun = (p: Record<string, any>) => {
    if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
    if (!p.single_lot && (!isNum(p.capital) || p.capital < 1000)) return '总资金需 ≥ 1,000 元';
    if (!isNum(p.fee) || p.fee < 0 || p.fee > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(p.min_fee) || p.min_fee < 0) return '最低佣金不能为负';
    if (!isNum(p.k) || p.k <= 0) return 'k 必须为正数';
    if (!isNum(p.stop_loss_pct) || p.stop_loss_pct < 0) return '止损不能为负';
    if (!isNum(p.max_positions) || p.max_positions < 0) return '最大持仓格需 ≥ 0（0 = 不限）';
    if (!isNum(p.slippage_pct) || p.slippage_pct < 0) return '滑点不能为负';
    if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
      return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
    if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
      return '最大格距上限需在 0–100% 之间（0 = 不限）';
    const reanchorMsg = validateReanchor(p);
    if (reanchorMsg) return reanchorMsg;
    return '';
  };

  const validatePlateau = (p: Record<string, any>) => {
    if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
    if (!isNum(p.k_start) || !isNum(p.k_end) || !isNum(p.k_step) || p.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
    if (p.k_end <= p.k_start) return 'k 终点必须大于 k 起点';
    if (!p.stop_losses.length) return '请至少填写一个止损值';
    if (!isNum(p.window_days) || p.window_days < 20) return '窗口天数需 ≥ 20';
    if (!isNum(p.in_sample_ratio) || p.in_sample_ratio <= 0 || p.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
    if (!['auto', 'grid', 'tpe'].includes(p.sampler)) return '扫描方式只能是自动（auto）、穷举（grid）或贝叶斯采样（tpe）';
    if (!isNum(p.n_trials) || p.n_trials < 1 || p.n_trials > 500 || !Number.isInteger(p.n_trials))
      return 'TPE 搜索预算 n_trials 需为 1–500 的整数';
    if (!isNum(p.seed) || p.seed < 0 || p.seed > 2147483647 || !Number.isInteger(p.seed))
      return '随机种子需为 0–2147483647 的整数';
    if (!isNum(p.startup_trials) || p.startup_trials < 1 || p.startup_trials > 200 || !Number.isInteger(p.startup_trials))
      return '启动随机试验数需为 1–200 的整数';
    if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
      return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
    if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
      return '最大格距上限需在 0–100% 之间（0 = 不限）';
    const reanchorMsg = validateReanchor(p);
    if (reanchorMsg) return reanchorMsg;
    return '';
  };

  const validateOptimize = (p: Record<string, any>) => {
    if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
    if (!isNum(p.k_start) || !isNum(p.k_end) || !isNum(p.k_step) || p.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
    if (p.k_end <= p.k_start) return 'k 终点必须大于 k 起点';
    if (!p.stop_losses.length) return '请至少填写一个止损值';
    if (!isNum(p.in_sample_ratio) || p.in_sample_ratio <= 0 || p.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
    if (!isNum(p.min_oos_days) || p.min_oos_days < 0 || !Number.isInteger(p.min_oos_days)) return '最小样本外天数需为 ≥ 0 的整数';
    if (!isNum(p.n_trials) || p.n_trials < 1 || p.n_trials > 500 || !Number.isInteger(p.n_trials)) return '搜索预算 n_trials 需在 1–500 之间';
    if (!isNum(p.seed) || p.seed < 0 || !Number.isInteger(p.seed)) return '随机种子需为 ≥ 0 的整数';
    if (!isNum(p.startup_trials) || p.startup_trials < 1 || p.startup_trials > 200 || !Number.isInteger(p.startup_trials))
      return '启动随机试验数需在 1–200 之间';
    if (p.startup_trials > p.n_trials) return '启动随机试验数不能大于搜索预算 n_trials';
    if (!['tpe', 'grid'].includes(p.sampler)) return '采样器只能是 TPE 或网格穷举';
    if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
      return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
    if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
      return '最大格距上限需在 0–100% 之间（0 = 不限）';
    const reanchorMsg = validateReanchor(p);
    if (reanchorMsg) return reanchorMsg;
    return '';
  };

  const optionsCodes = arr<Record<string, unknown>>(optionsQuery.data?.data?.codes);

  function findCachedCodeEntry(code: string): Record<string, unknown> | null {
    const cleanPlain = plainCode(code).toLowerCase();
    if (!cleanPlain) return null;
    return optionsCodes.find((c) => plainCode(String(c.code || '')).toLowerCase() === cleanPlain) || null;
  }

  async function ensureCodeCache(
    code: string,
    opts: {
      start?: string | null;
      incremental?: boolean;
      setNotice: (msg: string) => void;
    },
  ): Promise<void> {
    const clean = String(code || '').trim();
    if (!clean) return;
    const key = `${plainCode(clean).toLowerCase()}|${opts.incremental ? 'inc' : 'full'}|${opts.start || ''}`;
    const existing = ensureInFlightRef.current.get(key);
    opts.setNotice(
      opts.incremental
        ? `检测到 ${clean} 本地 5 分钟缓存滞后于最新交易日，正在增量同步尾部数据…`
        : `本地缓存缺少 ${clean} 的 5 分钟数据，正在按需拉取近 3 年历史并写入缓存（首次约 3–10 秒）…`,
    );
    try {
      if (existing) {
        await existing;
        return;
      }
      const task = api.backtest5mEnsure(
        { code: clean, start: opts.start || null, incremental: Boolean(opts.incremental) },
        { signal: abortRef.current?.signal },
      ).then((res) => (isObj(res.data) ? (res.data as Record<string, unknown>) : null));
      ensureInFlightRef.current.set(key, task);
      try {
        const result = await task;
        if (result?.warning) {
          toast(String(result.warning), 'warn');
        } else if (result?.refreshed) {
          toast(
            opts.incremental
              ? `已增量更新 ${clean} 至 ${String(result.end || '最新交易日')}`
              : `已补齐 ${clean} 的 5 分钟缓存，正在继续执行回测`,
            'info',
          );
          optionsQuery.refetch();
        }
      } finally {
        if (ensureInFlightRef.current.get(key) === task) {
          ensureInFlightRef.current.delete(key);
        }
      }
    } finally {
      opts.setNotice('');
    }
  }

  async function maybeIncrementalRefresh(
    code: string,
    setNotice: (msg: string) => void,
  ): Promise<void> {
    const clean = String(code || '').trim();
    if (!clean) return;
    const entry = findCachedCodeEntry(clean);
    if (!entry) return;
    const cachedEnd = String(entry.end || '').trim();
    const targetDay = expectedLatestTradingDay();
    if (!cachedEnd || cachedEnd >= targetDay) return;
    const coolKey = `${plainCode(clean).toLowerCase()}|${targetDay}`;
    const lastChecked = incrementalCheckedAtRef.current.get(coolKey) || 0;
    if (Date.now() - lastChecked < 15 * 60 * 1000) return;
    incrementalCheckedAtRef.current.set(coolKey, Date.now());
    try {
      await ensureCodeCache(clean, { incremental: true, setNotice });
    } catch (err) {
      if (isAbortError(err)) throw err;
      // 增量同步失败自动降级继续用本地缓存，不阻断回测。
      toast(`最新增量同步暂不可用，已使用本地缓存（截至 ${cachedEnd}）继续计算`, 'warn');
    }
  }

  async function runSingle(payload: Record<string, unknown>) {
    setRunState({ loading: true, data: null, error: null, payload });
    setReportState((prev) => ({ ...prev, data: null, error: null, loading: false }));
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setRunNotice);
      let res;
      try {
        res = await api.backtest5mRun(payload, { signal: abortRef.current?.signal });
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setRunNotice,
          });
          res = await api.backtest5mRun(payload, { signal: abortRef.current?.signal });
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setRunState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'run', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setRunState({ loading: false, data: null, error, payload });
    }
  }

  async function runPlateau(payload: Record<string, unknown>) {
    if (!heavyEnabled) {
      toast(heavyNote, 'warn');
      return;
    }
    setPlateauState({ loading: true, data: null, error: null, payload });
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setPlateauNotice);
      let res;
      const invokePlateau = async (reqPayload: Record<string, unknown>) => {
        try {
          return await api.backtest5mPlateau(reqPayload, { signal: abortRef.current?.signal });
        } catch (err) {
          const nextMin = matchAdaptableMinOos(err, Number(reqPayload.min_oos_days || 0));
          if (nextMin != null) {
            setPMinOos(String(nextMin));
            return await api.backtest5mPlateau({ ...reqPayload, min_oos_days: nextMin }, { signal: abortRef.current?.signal });
          }
          throw err;
        }
      };
      try {
        res = await invokePlateau(payload);
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setPlateauNotice,
          });
          res = await invokePlateau(payload);
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setPlateauState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'plateau', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setPlateauState({ loading: false, data: null, error, payload });
    }
  }

  async function runOptimize(payload: Record<string, unknown>) {
    if (!heavyEnabled) {
      toast(heavyNote, 'warn');
      return;
    }
    setOptimizeState({ loading: true, data: null, error: null, payload });
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setOptimizeNotice);
      let res;
      const invokeOptimize = async (payload: Record<string, unknown>) => {
        try {
          return await api.backtest5mOptimize(payload, { signal: abortRef.current?.signal });
        } catch (err) {
          const nextMin = matchAdaptableMinOos(err, Number(payload.min_oos_days || 0));
          if (nextMin != null) {
            setOMinOos(String(nextMin));
            return await api.backtest5mOptimize({ ...payload, min_oos_days: nextMin }, { signal: abortRef.current?.signal });
          }
          throw err;
        }
      };
      try {
        res = await invokeOptimize(payload);
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setOptimizeNotice,
          });
          res = await invokeOptimize(payload);
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setOptimizeState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'optimize', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setOptimizeState({ loading: false, data: null, error, payload });
    }
  }

  async function runReport() {
    if (reportState.loading) return;
    if (!runState.data || !runState.payload) {
      toast('请先运行一次单次回测，再生成报告', 'warn');
      return;
    }
    const payload = {
      ...runState.payload,
      engine: reportState.engine,
      title: null,
      max_trades: reportState.maxTrades,
    };
    setReportState((prev) => ({ ...prev, requested: prev.engine, loading: true, error: null, data: null }));
    try {
      const res = await api.backtest5mReport(payload, { signal: abortRef.current?.signal });
      const data = isObj(res.data) ? res.data : {};
      setReportState((prev) => ({ ...prev, loading: false, data, error: null }));
      toast('绩效报告已生成，可点击「打开报告」查看', 'info');
    } catch (error) {
      if (isAbortError(error)) return;
      setReportState((prev) => ({ ...prev, loading: false, error }));
    }
  }

  const inputCls =
    'h-8 w-full rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
  const labelCls = 'block text-[11px] font-medium text-ink-2 mb-1';

  const renderReanchorFields = (prefix: string) => (
    <>
      <div>
        <label htmlFor={`${prefix}-mode`} className={labelCls}>移网模式</label>
        <select
          id={`${prefix}-mode`}
          value={reanchorMode}
          onChange={(e) => { setReanchorMode(e.target.value === 'breakout' ? 'breakout' : 'none'); store.save('bt-reanchor-mode', e.target.value); }}
          className={inputCls}
        >
          <option value="none">静态单次建网（默认）</option>
          <option value="breakout">滚动再锚定（连续脱离区间触发）</option>
        </select>
      </div>
      <div>
        <label htmlFor={`${prefix}-days`} className={labelCls}>移网触发连续天数</label>
        <input id={`${prefix}-days`} type="number" min="1" max="30" step="1" value={reanchorDays} onChange={(e) => { setReanchorDays(e.target.value); store.save('bt-reanchor-days', e.target.value); }} className={inputCls} />
      </div>
      <div>
        <label htmlFor={`${prefix}-cooldown`} className={labelCls}>移网冷却交易日</label>
        <input id={`${prefix}-cooldown`} type="number" min="0" max="60" step="1" value={reanchorCooldown} onChange={(e) => { setReanchorCooldown(e.target.value); store.save('bt-reanchor-cooldown', e.target.value); }} className={inputCls} />
      </div>
    </>
  );

  const renderHeavyPanels = () => (
    <>
      {/* Tab 2: Plateau */}
      {((embedded && advTab === 'plateau') || (!embedded && activeTab === 'plateau')) && (
        <div className="space-y-5">
          {!heavyEnabled && <InlineNotice tone="info">{heavyNote}</InlineNotice>}
          <form
            id="bt-plateau-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (plateauState.loading || !heavyEnabled) return;
              const payload = buildPlateauPayload();
              const msg = validatePlateau(payload);
              if (msg) {
                toast(msg, 'warn');
                return;
              }
              runPlateau(payload);
            }}
            className="space-y-3"
            noValidate
          >
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
              <div>
                <label htmlFor="bt-k-start" className={labelCls}>k 起点</label>
                <input id="bt-k-start" type="number" min="0.05" max="5" step="0.05" value={pKStart} onChange={(e) => { setPKStart(e.target.value); store.save('bt-k-start', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-k-end" className={labelCls}>k 终点</label>
                <input id="bt-k-end" type="number" min="0.1" max="5" step="0.05" value={pKEnd} onChange={(e) => { setPKEnd(e.target.value); store.save('bt-k-end', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-k-step" className={labelCls}>k 步长</label>
                <input id="bt-k-step" type="number" min="0.01" max="0.5" step="0.01" value={pKStep} onChange={(e) => { setPKStep(e.target.value); store.save('bt-k-step', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-primary" className={labelCls}>主指标</label>
                <select id="bt-primary" value={pPrimary} onChange={(e) => { setPPrimary(e.target.value); store.save('bt-primary', e.target.value); }} className={inputCls}>
                  {METRIC_OPTIONS.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="bt-plateau-sampler" className={labelCls}>扫描方式</label>
                <select id="bt-plateau-sampler" value={pSampler} onChange={(e) => { setPSampler(e.target.value); store.save('bt-plateau-sampler', e.target.value); }} className={inputCls}>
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
                  <label htmlFor="bt-stops" className={labelCls}>止损列表（逗号分隔）</label>
                  <input id="bt-stops" type="text" value={pStops} onChange={(e) => { setPStops(e.target.value); store.save('bt-stops', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-plateau-trials" className={labelCls}>TPE 搜索预算 n_trials</label>
                  <input id="bt-plateau-trials" type="number" min="1" max="500" step="1" value={pTrials} onChange={(e) => { setPTrials(e.target.value); store.save('bt-plateau-trials', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-plateau-seed" className={labelCls}>随机种子 seed</label>
                  <input id="bt-plateau-seed" type="number" min="0" step="1" value={pSeed} onChange={(e) => { setPSeed(e.target.value); store.save('bt-plateau-seed', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-plateau-startup" className={labelCls}>启动随机试验 startup_trials</label>
                  <input id="bt-plateau-startup" type="number" min="1" max="200" step="1" value={pStartup} onChange={(e) => { setPStartup(e.target.value); store.save('bt-plateau-startup', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-window" className={labelCls}>窗口天数</label>
                  <input id="bt-window" type="number" min="20" max="1000" step="1" value={pWindow} onChange={(e) => { setPWindow(e.target.value); store.save('bt-window', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-in-ratio" className={labelCls}>样本内比例（0–1）</label>
                  <input id="bt-in-ratio" type="number" min="0.3" max="0.95" step="0.05" value={pInRatio} onChange={(e) => { setPInRatio(e.target.value); store.save('bt-in-ratio', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-blind" className={labelCls}>最终盲测天数</label>
                  <input id="bt-blind" type="number" min="0" max="1000" step="1" value={pBlind} onChange={(e) => { setPBlind(e.target.value); store.save('bt-blind', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-min-oos" className={labelCls}>最小样本外天数</label>
                  <input id="bt-min-oos" type="number" min="0" max="2000" step="1" value={pMinOos} onChange={(e) => { setPMinOos(e.target.value); store.save('bt-min-oos', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-plateau-price-limit" className={labelCls}>涨跌停阈值（%，留空自动）</label>
                  <input id="bt-plateau-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={pPriceLimit} onChange={(e) => { setPPriceLimit(e.target.value); store.save('bt-plateau-price-limit', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-plateau-max-gap-pct" className={labelCls}>最大格距上限（%，0=不限）</label>
                  <input id="bt-plateau-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { setMaxGapPct(e.target.value); store.save('bt-max-gap-pct', e.target.value); }} className={inputCls} />
                </div>
                {renderReanchorFields('bt-plateau-reanchor')}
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
              onRetry={() => plateauState.payload && runPlateau(plateauState.payload)}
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
                        onClick={() => setHeatmapScale('continuous')}
                        className={`rounded-[4px] px-2 py-0.5 font-medium transition-colors ${
                          heatmapScale === 'continuous' ? 'bg-accent text-white' : 'text-ink-2 hover:text-ink'
                        }`}
                      >
                        全局渐变
                      </button>
                      <button
                        id="bt-heatmap-scale-row"
                        type="button"
                        onClick={() => setHeatmapScale('row')}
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
      )}

      {/* Tab 3: Optimize (TPE) */}
      {((embedded && advTab === 'optimize') || (!embedded && activeTab === 'optimize')) && (
        <div className="space-y-5">
          {!heavyEnabled && <InlineNotice tone="info">{heavyNote}</InlineNotice>}
          <form
            id="bt-optimize-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (optimizeState.loading || !heavyEnabled) return;
              const payload = buildOptimizePayload();
              const msg = validateOptimize(payload);
              if (msg) {
                toast(msg, 'warn');
                return;
              }
              runOptimize(payload);
            }}
            className="space-y-3"
            noValidate
          >
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
              <div>
                <label htmlFor="bt-opt-k-start" className={labelCls}>k 起点</label>
                <input id="bt-opt-k-start" type="number" min="0.05" max="5" step="0.05" value={oKStart} onChange={(e) => { setOKStart(e.target.value); store.save('bt-opt-k-start', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-opt-k-end" className={labelCls}>k 终点</label>
                <input id="bt-opt-k-end" type="number" min="0.1" max="5" step="0.05" value={oKEnd} onChange={(e) => { setOKEnd(e.target.value); store.save('bt-opt-k-end', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-opt-k-step" className={labelCls}>k 步长</label>
                <input id="bt-opt-k-step" type="number" min="0.01" max="0.5" step="0.01" value={oKStep} onChange={(e) => { setOKStep(e.target.value); store.save('bt-opt-k-step', e.target.value); }} className={inputCls} />
              </div>
              <div>
                <label htmlFor="bt-opt-primary" className={labelCls}>主指标</label>
                <select id="bt-opt-primary" value={oPrimary} onChange={(e) => { setOPrimary(e.target.value); store.save('bt-opt-primary', e.target.value); }} className={inputCls}>
                  {METRIC_OPTIONS.map(([val, lbl]) => <option key={val} value={val}>{lbl}</option>)}
                </select>
              </div>
              <div>
                <label htmlFor="bt-opt-sampler" className={labelCls}>采样器</label>
                <select id="bt-opt-sampler" value={oSampler} onChange={(e) => { setOSampler(e.target.value); store.save('bt-opt-sampler', e.target.value); }} className={inputCls}>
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
                  <label htmlFor="bt-opt-stops" className={labelCls}>止损列表（逗号分隔）</label>
                  <input id="bt-opt-stops" type="text" value={oStops} onChange={(e) => { setOStops(e.target.value); store.save('bt-opt-stops', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-in-ratio" className={labelCls}>样本内比例（0–1）</label>
                  <input id="bt-opt-in-ratio" type="number" min="0.3" max="0.95" step="0.05" value={oInRatio} onChange={(e) => { setOInRatio(e.target.value); store.save('bt-opt-in-ratio', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-min-oos" className={labelCls}>最小样本外天数</label>
                  <input id="bt-opt-min-oos" type="number" min="0" max="2000" step="1" value={oMinOos} onChange={(e) => { setOMinOos(e.target.value); store.save('bt-opt-min-oos', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-trials" className={labelCls}>搜索预算 n_trials</label>
                  <input id="bt-opt-trials" type="number" min="1" max="500" step="1" value={oTrials} onChange={(e) => { setOTrials(e.target.value); store.save('bt-opt-trials', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-seed" className={labelCls}>随机种子 seed</label>
                  <input id="bt-opt-seed" type="number" min="0" step="1" value={oSeed} onChange={(e) => { setOSeed(e.target.value); store.save('bt-opt-seed', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-startup" className={labelCls}>启动随机试验 startup_trials</label>
                  <input id="bt-opt-startup" type="number" min="1" max="200" step="1" value={oStartup} onChange={(e) => { setOStartup(e.target.value); store.save('bt-opt-startup', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-price-limit" className={labelCls}>涨跌停阈值（%，留空自动）</label>
                  <input id="bt-opt-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={oPriceLimit} onChange={(e) => { setOPriceLimit(e.target.value); store.save('bt-opt-price-limit', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-opt-max-gap-pct" className={labelCls}>最大格距上限（%，0=不限）</label>
                  <input id="bt-opt-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { setMaxGapPct(e.target.value); store.save('bt-max-gap-pct', e.target.value); }} className={inputCls} />
                </div>
                <label className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-control border border-border bg-surface px-2.5 text-xs text-ink">
                  <input id="bt-opt-compare" type="checkbox" checked={oCompare} onChange={(e) => { setOCompare(e.target.checked); store.saveChecked('bt-opt-compare', e.target.checked); }} />
                  <span>同时跑网格穷举对照</span>
                </label>
                {renderReanchorFields('bt-opt-reanchor')}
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
              onRetry={() => optimizeState.payload && runOptimize(optimizeState.payload)}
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
        {/* Single Backtest */}
        {(embedded || activeTab === 'single') && (
          <div className="space-y-5">
            <form
              id="bt-run-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (runState.loading) return;
                const payload = buildRunPayload();
                const msg = validateRun(payload);
                if (msg) {
                  toast(msg, 'warn');
                  return;
                }
                runSingle(payload);
              }}
              className="space-y-3"
              noValidate
            >
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6 items-end">
                {!embedded && (
                  <>
                    <div>
                      <label htmlFor="bt-code" className={labelCls}>代码</label>
                      <input id="bt-code" type="text" value={btCode} onChange={(e) => { setBtCode(e.target.value); store.save('bt-code', e.target.value); }} className={inputCls} />
                    </div>
                    <div>
                      <label htmlFor="bt-capital" className={labelCls}>总资金（元）</label>
                      <input id="bt-capital" type="number" value={capital} onChange={(e) => { setCapital(e.target.value); store.save('bt-capital', e.target.value); }} className={inputCls} />
                    </div>
                    <div>
                      <label htmlFor="bt-fee" className={labelCls}>单边佣金（%）</label>
                      <input id="bt-fee" type="number" step="0.005" value={fee} onChange={(e) => { setFee(e.target.value); store.save('bt-fee', e.target.value); }} className={inputCls} />
                    </div>
                    <div>
                      <label htmlFor="bt-min-fee" className={labelCls}>最低佣金（元）</label>
                      <input id="bt-min-fee" type="number" value={minFee} onChange={(e) => { setMinFee(e.target.value); store.save('bt-min-fee', e.target.value); }} className={inputCls} />
                    </div>
                  </>
                )}
                <div>
                  <label htmlFor="bt-k" className={labelCls}>参数 k（× ATR%）</label>
                  <input id="bt-k" type="number" min="0.05" max="5" step="0.05" value={kVal} onChange={(e) => { setKVal(e.target.value); store.save('bt-k', e.target.value); }} className={inputCls} />
                </div>
                {!embedded && (
                  <div>
                    <label htmlFor="bt-stop" className={labelCls}>破网止损（%）</label>
                    <input id="bt-stop" type="number" min="0" max="50" step="1" value={stopLoss} onChange={(e) => { setStopLoss(e.target.value); store.save('bt-stop', e.target.value); }} className={inputCls} />
                  </div>
                )}
                <div>
                  <label htmlFor="bt-price-limit" className={labelCls}>涨跌停阈值（%，留空自动）</label>
                  <input id="bt-price-limit" type="number" min="0" max="50" step="1" placeholder="自动" value={priceLimit} onChange={(e) => { setPriceLimit(e.target.value); store.save('bt-price-limit', e.target.value); }} className={inputCls} />
                </div>
                <div>
                  <label htmlFor="bt-slippage" className={labelCls}>单边滑点（%）</label>
                  <input id="bt-slippage" type="number" min="0" max="5" step="0.01" value={slippage} onChange={(e) => { setSlippage(e.target.value); store.save('bt-slippage', e.target.value); }} className={inputCls} />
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
                    <label htmlFor="bt-max-pos" className={labelCls}>最大持仓格（0=不限）</label>
                    <input id="bt-max-pos" type="number" min="0" max="50" step="1" value={maxPos} onChange={(e) => { setMaxPos(e.target.value); store.save('bt-max-pos', e.target.value); }} className={inputCls} />
                  </div>
                  <div>
                    <label htmlFor="bt-max-gap-pct" className={labelCls}>最大格距上限（%，0=不限）</label>
                    <input id="bt-max-gap-pct" type="number" min="0" max="100" step="1" value={maxGapPct} onChange={(e) => { setMaxGapPct(e.target.value); store.save('bt-max-gap-pct', e.target.value); }} className={inputCls} />
                  </div>
                  <div>
                    <label htmlFor="bt-start" className={labelCls}>开始日期（留空=全部）</label>
                    <input id="bt-start" type="date" value={startDate} onChange={(e) => { setStartDate(e.target.value); store.save('bt-start', e.target.value); }} className={inputCls} />
                  </div>
                  <div>
                    <label htmlFor="bt-end" className={labelCls}>结束日期（留空=全部）</label>
                    <input id="bt-end" type="date" value={endDate} onChange={(e) => { setEndDate(e.target.value); store.save('bt-end', e.target.value); }} className={inputCls} />
                  </div>
                  <div>
                    <label htmlFor="bt-reanchor-mode" className={labelCls}>移网模式</label>
                    <select id="bt-reanchor-mode" value={reanchorMode} onChange={(e) => { setReanchorMode(e.target.value === 'breakout' ? 'breakout' : 'none'); store.save('bt-reanchor-mode', e.target.value); }} className={inputCls}>
                      <option value="none">静态单次建网（默认）</option>
                      <option value="breakout">滚动再锚定（连续脱离区间触发）</option>
                    </select>
                  </div>
                  <div>
                    <label htmlFor="bt-reanchor-days" className={labelCls}>移网触发连续天数</label>
                    <input id="bt-reanchor-days" type="number" min="1" max="30" step="1" value={reanchorDays} onChange={(e) => { setReanchorDays(e.target.value); store.save('bt-reanchor-days', e.target.value); }} className={inputCls} />
                  </div>
                  <div>
                    <label htmlFor="bt-reanchor-cooldown" className={labelCls}>移网冷却交易日</label>
                    <input id="bt-reanchor-cooldown" type="number" min="0" max="60" step="1" value={reanchorCooldown} onChange={(e) => { setReanchorCooldown(e.target.value); store.save('bt-reanchor-cooldown', e.target.value); }} className={inputCls} />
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
                onRetry={() => runState.payload && runSingle(runState.payload)}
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
                        <label htmlFor="bt-report-engine" className={labelCls}>报告引擎</label>
                        <select
                          id="bt-report-engine"
                          value={reportState.engine}
                          disabled={reportState.loading}
                          onChange={(e) => setReportState((prev) => ({ ...prev, engine: e.target.value }))}
                          className={inputCls}
                        >
                          {REPORT_ENGINE_OPTIONS.map(([val, lbl]) => (
                            <option key={val} value={val}>{lbl}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor="bt-report-max-trades" className={labelCls}>成交明细上限（笔）</label>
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
                            if (Number.isFinite(v)) setReportState((prev) => ({ ...prev, maxTrades: Math.min(2000, Math.max(1, Math.round(v))) }));
                          }}
                          className={inputCls}
                        />
                      </div>
                      <div>
                        <button
                          id="bt-report-submit"
                          type="button"
                          disabled={reportState.loading}
                          onClick={runReport}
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
                        onRetry={runReport}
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
