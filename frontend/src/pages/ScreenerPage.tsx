import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, Download, Search, X } from 'lucide-react';
import { api } from '@/lib/api';
import { ASSETS, ASSET_ORDER } from '@/lib/constants';
import {
  arr,
  dateFull,
  days,
  int,
  isNum,
  isObj,
  MISSING,
  money,
  num,
  obj,
  pct,
  price,
  ratioPct,
  scoreValue,
  signedPct,
  years,
} from '@/lib/format';
import { memoryFor } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { Badge, GradeBadge, PassBadge } from '@/components/ui/Badge';
import { SectionCard, SourceFoot } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { Drawer } from '@/components/ui/Drawer';
import { Pager } from '@/components/ui/Pager';
import { RegimeBanner } from '@/components/ui/RegimeBanner';
import { StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { PriceChannelChart } from '@/components/charts/PriceChannelChart';
import { isRegimeApplicableAsset, MarketRegimeData } from '@/lib/regimeAdjust';

export interface ScreenerPageProps {
  readonly title?: string;
}

const SORT_KEYS = new Set([
  'score', 'code', 'name', 'close', 'change_pct', 'vol_ann', 'atr_pct', 'amp20', 'adf_p',
  'hurst', 'half_life', 'adx', 'ch_width', 'crossings', 'slope_ann', 'avg_amount', 'turnover',
  'limit_ratio', 'suspend_ratio',
  'premium_rate', 'pure_bond_premium', 'double_low', 'remain_years', 'issue_scale',
  'rating_rank', 'redeem_progress', 'ytm', 'cb_price',
]);

const PCT_FIELDS = new Set(['change_pct', 'vol_ann', 'atr_pct', 'amp20', 'ch_width', 'slope_ann']);
const ASC_SORTS = new Set(['half_life', 'adf_p', 'code', 'name']);

const DIM_LABELS: Record<string, string> = {
  mean_reversion: '均值回归',
  volatility: '波动性',
  stability: '区间稳定性',
  liquidity: '流动性',
  terms: '性价比（双低）',
  safety: '条款安全边际',
  stock_oscillation: '正股震荡性',
};

/** 指标解释文案：与后端公式 / 表格百分数展示同口径。 */
const COLUMN_TIPS: Record<string, string> = {
  code: '标的代码。A股 / 可转债为 6 位数字，美股ETF 为 ticker。',
  name: '标的名称；A股与可转债会附带行业或正股名。',
  score: '池内百分位加权得分 0–100：A ≥ 72、B ≥ 55，其余 C。只是同类标的中的相对排序，不是绝对好坏。',
  status: '是否通过硬过滤。未通过时可查看具体失败原因（行内看摘要，详情抽屉看逐条检查）。',
  close: '最新收盘价（股票 / ETF 为前复权）。网格区间与参数均基于该价格计算。',
  change_pct: '最新交易日涨跌幅 = 收盘价 ÷ 前收盘价 − 1（百分数）。',
  vol_ann: '近 250 日对数收益标准差 × √242（百分数）。15%–40% 有价差可赚；<15% 利润不够成本，>40% 多伴随单边行情（ETF 10%–45%、美股 ETF 10%–60%）。',
  atr_pct: 'ATR(14) ÷ 收盘价（百分数）。网格格距通常取 0.5–1×ATR%（本项目 0.7×，可转债 0.6×）。',
  half_life: 'OU 回归半衰期 ln2/θ：价格偏离中枢后回到一半距离所需交易日。股票 3–20 日、ETF / 美股ETF 3–30 日较理想；无回归倾向则淘汰。',
  adf_p: '对数价单位根检验的近似 p 值（越小越平稳）。< 0.05 拒绝单位根 → 有均值回归倾向。',
  hurst: 'Hurst 指数：≈0.5 随机游走；<0.45 反持续（利于网格）；>0.55 趋势行情（不利于网格）。',
  adx: 'Wilder 趋势强度 0–100，不含方向。< 20–25 视为震荡；> 25 说明趋势较强、网格易被套。',
  ch_width: '(近 250 日 P80 − P20) ÷ P50（百分数）。15%–50% 较理想：过窄没有利润空间，过宽多为趋势行情。',
  crossings: '近 250 日收盘价穿越中位线的次数，≥ 6 说明区间内有足够往复。',
  slope_ann: '近 250 日 lnP 对 t 回归的斜率 × 242（年化百分数）。绝对值 < 10% 说明没有明显单边趋势。',
  avg_amount: '近 20 日均成交额，流动性硬门槛：股票 > 5000 万元、场内 ETF > 1 亿元、美股 ETF > 500 万美元。',
  turnover: '最新日换手率 = 成交量 ÷ 流通股本。0.5%–10% 较合适：过低难成交、过高多为短期炒作。',
  limit_ratio: '近 250 日涨跌停天数占比，越低越好；A股 / ETF > 2% 视为卡格风险过高（美股无涨跌停限制）。',
  suspend_ratio: '近 250 日停牌天数占比，越低越好；> 1% 视为流动性 / 数据质量不达标。',
  cb_price: '可转债最新价（不复权）。硬过滤要求 95–125 元：太低债性重、太高接近强赎风险区。',
  premium_rate: '转股溢价率 = 转债价 ÷ 转股价值 − 1。> 30% 跟涨乏力、股性弱（硬过滤要求 ≤ 30%）。',
  pure_bond_premium: '纯债溢价率 = 转债价 ÷ 纯债价值 − 1。> 30% 说明债底保护变薄（硬过滤要求 ≤ 30%）。',
  double_low: '双低值 = 转债价 + 转股溢价率 × 100，越低性价比越好。用于打分排序，不是硬过滤条件。',
  remain_years: '剩余期限（年）。≥ 1.5 年可避免临近到期 / 回售；越短强赎与回售压力越大。',
  issue_scale: '发行规模（亿元），用发行规模代理剩余规模。2–20 亿较合适：过大弹性差、过小易被操纵。',
  rating: '信用评级，要求 AA- 及以上。评级越低，债底折现率越高、保护越薄。',
  redeem: '强赎进度：近 30 日收盘价 ≥ 转股价 × 130% 的天数（需 15 天）。进度 < 10/15 且未触发才安全。',
  ytm: '按税后现金流计算的到期收益率。> −3% 为硬过滤门槛，越高债底保护越厚。',
  plan_band: '建议网格运行区间 [下沿, 上沿] 及参考止损价，来自后端筛选方案（plan）。',
  plan_step: '建议单格等比间距及双边交易成本覆盖倍数；不足 1 手时会标出提醒。',
  price_level: '现价在近 250 日 P20–P80 箱体（或建议区间）中的相对水位：≤30% 低位建仓区、30%–70% 中位震荡区、≥70% 高位防追高。',
  action: '「分析」会打开网格分析页并自动填代码、自动跑一次分析（不会自动跑参数高原）。',
};

const COL_GROUPS = [
  { key: 'decision', label: '精简决策' },
  { key: 'all', label: '全部列' },
  { key: 'core', label: '核心' },
  { key: 'reversion', label: '均值回归' },
  { key: 'vol_liq', label: '波动与流动性' },
] as const;

type ColGroup = (typeof COL_GROUPS)[number]['key'];

const GROUP_KEYS: Record<Exclude<ColGroup, 'all'>, Set<string>> = {
  decision: new Set(['code', 'name', 'score', 'close', 'cb_price', 'plan_band', 'plan_step', 'price_level', 'action']),
  core: new Set(['code', 'name', 'score', 'close', 'change_pct', 'vol_ann', 'atr_pct', 'cb_price', 'double_low', 'premium_rate', 'status', 'action']),
  reversion: new Set(['code', 'name', 'score', 'adf_p', 'hurst', 'half_life', 'adx', 'ch_width', 'crossings', 'slope_ann', 'status', 'action']),
  vol_liq: new Set(['code', 'name', 'score', 'vol_ann', 'atr_pct', 'avg_amount', 'turnover', 'limit_ratio', 'suspend_ratio', 'issue_scale', 'status', 'action']),
};

function percentValue(row: Record<string, unknown>, key: string): number | null {
  const value = row[key];
  if (!isNum(value)) return null;
  if (PCT_FIELDS.has(key)) {
    if (key === 'change_pct' && isNum(row.close) && isNum(row.prev_close) && (row.prev_close as number) > 0) {
      const actual = ((row.close as number) / (row.prev_close as number) - 1) * 100;
      if (Math.abs(value - actual) > 0.02 && Math.abs(value * 100 - actual) <= 0.02) return value * 100;
    }
    if (key === 'atr_pct' && isNum(row.atr) && isNum(row.close) && (row.close as number) > 0) {
      const actual = ((row.atr as number) / (row.close as number)) * 100;
      if (Math.abs(value - actual) > 0.001 && Math.abs(value * 100 - actual) <= 0.001) return value * 100;
    }
  }
  return value;
}

function pctField(row: Record<string, unknown>, key: string, digits = 1): string {
  return pct(percentValue(row, key), digits);
}

function signedPctField(row: Record<string, unknown>, key: string, digits = 2): string {
  return signedPct(percentValue(row, key), digits);
}

export function ScreenerPage(_props: Readonly<ScreenerPageProps>) {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const { setGlobalDates } = useGlobalState();
  const store = useMemo(() => memoryFor('screener'), []);

  const urlAsset = searchParams.get('asset');
  const initAsset = urlAsset && ASSETS[urlAsset] ? urlAsset : ASSETS[store.text('asset', 'stock')] ? store.text('asset', 'stock') : 'stock';
  const savedSort = store.text('sc-sort', 'score');
  const savedSize = store.number('sc-page-size', 50);

  const [asset, setAsset] = useState<string>(initAsset);
  const [searchInput, setSearchInput] = useState<string>(() => store.text('sc-search', ''));
  const [q, setQ] = useState<string>(() => store.text('sc-search', ''));
  const [onlyPass, setOnlyPass] = useState<boolean>(() => store.bool('sc-only-pass', true));
  const [minScore, setMinScore] = useState<number>(() => {
    const v = store.number('sc-min-score', 0);
    return [0, 50, 55, 60, 65, 70, 75, 80].includes(v) ? v : 0;
  });
  const [sort, setSort] = useState<string>(() => (SORT_KEYS.has(savedSort) ? savedSort : 'score'));
  const [order, setOrder] = useState<'asc' | 'desc'>(() => (store.text('sc-order', 'desc') === 'asc' ? 'asc' : 'desc'));
  const [page, setPage] = useState<number>(1);
  const [pageSize, setPageSize] = useState<number>(() => ([25, 50, 100].includes(savedSize) ? savedSize : 50));
  const [density, setDensity] = useState<'compact' | 'standard'>(() => (store.text('sc-density', 'compact') === 'standard' ? 'standard' : 'compact'));
  const [colGroup, setColGroup] = useState<ColGroup>('decision');
  const [waterline, setWaterline] = useState<'low' | 'not_high' | null>(null);
  const [drawerCode, setDrawerCode] = useState<string | null>(null);

  useEffect(() => {
    const timer = setTimeout(() => {
      setQ(searchInput);
      setPage(1);
    }, 320);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const regimeQuery = useQuery({
    queryKey: ['market', 'regime'],
    queryFn: ({ signal }) => api.marketRegime({ signal }),
    staleTime: 300_000,
  });

  const assetsQuery = useQuery({
    queryKey: ['screener', 'assets'],
    queryFn: ({ signal }) => api.screenerAssets({ signal }),
    staleTime: 30_000,
  });

  const regimeData = (isObj(regimeQuery.data?.data) ? regimeQuery.data?.data : null) as MarketRegimeData | null;
  const regimeApplicable = isRegimeApplicableAsset(asset);
  const activeWaterline = regimeApplicable ? waterline : null;

  const itemsQuery = useQuery({
    queryKey: ['screener', 'items', asset, onlyPass, q.trim(), minScore, activeWaterline, sort, order, page, pageSize],
    queryFn: ({ signal }) =>
      api.screenerItems(
        {
          asset,
          only_pass: onlyPass ? 'true' : 'false',
          q: q.trim() || null,
          min_score: minScore || null,
          waterline: activeWaterline,
          sort,
          order,
          page,
          page_size: pageSize,
        },
        { signal },
      ),
    staleTime: 15_000,
  });

  const detailQuery = useQuery({
    queryKey: ['screener', 'detail', asset, drawerCode],
    queryFn: ({ signal }) => api.screenerDetail(asset, drawerCode!, { signal }),
    enabled: Boolean(drawerCode),
  });

  useEffect(() => {
    const asOf = assetsQuery.data?.data?.as_of || itemsQuery.data?.data?.as_of || itemsQuery.data?.meta?.as_of;
    if (asOf) setGlobalDates({ screen: String(asOf) });
  }, [assetsQuery.data, itemsQuery.data, setGlobalDates]);

  const allColumns = useMemo<TableColumn<Record<string, unknown>>[]>(() => {
    const meta = ASSETS[asset] || ASSETS.stock;
    const renderCode = (row: Record<string, unknown>) => <span className="font-mono font-medium text-accent">{String(row.code || MISSING)}</span>;
    const renderName = (subKey: string) => (row: Record<string, unknown>) => (
      <div className="leading-tight">
        <div className="font-medium text-ink">{String(row.name || MISSING)}</div>
        {Boolean(row[subKey]) && <div className="text-[11px] text-ink-3">{String(row[subKey])}</div>}
      </div>
    );
    const renderScore = (row: Record<string, unknown>) => {
      const val = scoreValue(row.score);
      if (val == null) return <span className="text-ink-3">—</span>;
      const barCls = val >= 70 ? 'bg-good' : val >= 55 ? 'bg-warn' : 'bg-ink-3';
      return (
        <div className="inline-flex items-center gap-2">
          <span className="font-mono font-semibold text-ink">{val.toFixed(1)}</span>
          <span className="h-1.5 w-10 overflow-hidden rounded-full bg-surface-3">
            <span className={`block h-full rounded-full ${barCls}`} style={{ width: `${val.toFixed(1)}%` }} />
          </span>
        </div>
      );
    };
    const renderChange = (row: Record<string, unknown>) => {
      const val = percentValue(row, 'change_pct');
      if (!isNum(val)) return <span className="text-ink-3">{MISSING}</span>;
      const cls = val > 0 ? 'text-up' : val < 0 ? 'text-down' : 'text-ink-2';
      return <span className={`font-mono ${cls}`}>{signedPct(val, 2)}</span>;
    };
    const renderAction = (row: Record<string, unknown>) => (
      <div className="inline-flex items-center gap-1.5">
        <button
          type="button"
          data-analyze={String(row.code || '')}
          onClick={() => navigate('/grid?code=' + encodeURIComponent(String(row.code || '')) + '&autorun=1')}
          className="rounded-[5px] bg-accent px-2 py-1 text-[11px] font-medium text-white hover:bg-accent-hover"
          title={`打开网格分析并自动分析 ${String(row.code || '')}`}
        >
          分析
        </button>
        <button
          type="button"
          data-detail={String(row.code || '')}
          onClick={() => setDrawerCode(String(row.code || ''))}
          className="rounded-[5px] border border-border-strong bg-surface px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface-2"
        >
          详情
        </button>
      </div>
    );
    const renderStatus = (row: Record<string, unknown>) => (
      <PassBadge passed={Boolean(row.passed)} reasons={arr(row.fail_reasons)} />
    );

    const decisionCols: TableColumn<Record<string, unknown>>[] = [
      {
        key: 'plan_band',
        label: '建议区间',
        sortable: false,
        tip: COLUMN_TIPS.plan_band,
        render: (r) => {
          const plan = obj(r.plan);
          if (!isNum(plan.lower) || !isNum(plan.upper)) return <span className="text-ink-3">{MISSING}</span>;
          return (
            <div className="leading-tight">
              <div className="font-mono text-xs font-medium text-ink">
                {price(plan.lower, meta.digits)} ~ {price(plan.upper, meta.digits)}
              </div>
              {isNum(plan.stop_loss) && (
                <div className="font-mono text-[10px] text-ink-3">止损 {price(plan.stop_loss, meta.digits)}</div>
              )}
            </div>
          );
        },
      },
      {
        key: 'plan_step',
        label: '格距与费率',
        sortable: false,
        tip: COLUMN_TIPS.plan_step,
        render: (r) => {
          const plan = obj(r.plan);
          if (!isNum(plan.step_pct)) return <span className="text-ink-3">{MISSING}</span>;
          const cover = isNum(plan.cost_cover) ? Number(plan.cost_cover) : null;
          return (
            <div className="leading-tight">
              <div className="flex items-center gap-1.5 font-mono text-xs text-ink">
                <span>{ratioPct(plan.step_pct, 2)}</span>
                {plan.lot_affordable === false && <Badge label="不足1手" tone="warn" />}
              </div>
              {cover != null && (
                <div className={`font-mono text-[10px] ${cover < 3 ? 'text-warn' : 'text-ink-3'}`}>
                  覆盖 {num(cover, 1)}×
                </div>
              )}
            </div>
          );
        },
      },
      {
        key: 'price_level',
        label: '当前水位',
        sortable: false,
        tip: COLUMN_TIPS.price_level,
        render: (r) => {
          const plan = obj(r.plan);
          const lo = isNum(r.p20) ? Number(r.p20) : isNum(plan.lower) ? Number(plan.lower) : null;
          const hi = isNum(r.p80) ? Number(r.p80) : isNum(plan.upper) ? Number(plan.upper) : null;
          const cur = isNum(r.close) ? Number(r.close) : null;
          if (lo == null || hi == null || cur == null || hi <= lo) {
            return <span className="text-ink-3">{MISSING}</span>;
          }
          const pos = (cur - lo) / (hi - lo);
          const pctText = `${Math.round(pos * 100)}%`;
          if (pos < 0) {
            return (
              <div className="inline-flex items-center gap-1.5">
                <Badge label="破下轨" tone="bad" />
                <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
              </div>
            );
          }
          if (pos <= 0.3) {
            return (
              <div className="inline-flex items-center gap-1.5">
                <Badge label="低位建仓" tone="good" />
                <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
              </div>
            );
          }
          if (pos < 0.7) {
            return (
              <div className="inline-flex items-center gap-1.5">
                <Badge label="中位震荡" tone="info" />
                <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
              </div>
            );
          }
          if (pos <= 1) {
            return (
              <div className="inline-flex items-center gap-1.5">
                <Badge label="高位慎追" tone="warn" />
                <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
              </div>
            );
          }
          return (
            <div className="inline-flex items-center gap-1.5">
              <Badge label="破上轨" tone="warn" />
              <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
            </div>
          );
        },
      },
    ];

    const commonEnd: TableColumn<Record<string, unknown>>[] = [
      { key: 'status', label: '状态', sortable: false, tip: COLUMN_TIPS.status, render: renderStatus },
      { key: 'action', label: '操作', sortable: false, sticky: 'right', width: '116px', tip: COLUMN_TIPS.action, render: renderAction },
    ];

    if (asset === 'cb') {
      return [
        { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
        { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('stock_name') },
        { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
        { key: 'cb_price', label: '转债价', sortKey: 'cb_price', tip: COLUMN_TIPS.cb_price, render: (r) => price(isNum(r.cb_price) ? r.cb_price : r.close, 3) },
        { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
        ...decisionCols,
        { key: 'premium_rate', label: '转股溢价率', sortKey: 'premium_rate', tip: COLUMN_TIPS.premium_rate, render: (r) => ratioPct(r.premium_rate, 2) },
        { key: 'pure_bond_premium', label: '纯债溢价率', sortKey: 'pure_bond_premium', tip: COLUMN_TIPS.pure_bond_premium, render: (r) => ratioPct(r.pure_bond_premium, 2) },
        { key: 'double_low', label: '双低', sortKey: 'double_low', tip: COLUMN_TIPS.double_low, render: (r) => num(r.double_low, 1) },
        { key: 'remain_years', label: '剩余期限', sortKey: 'remain_years', tip: COLUMN_TIPS.remain_years, render: (r) => years(r.remain_years) },
        { key: 'issue_scale', label: '发行规模', sortKey: 'issue_scale', tip: COLUMN_TIPS.issue_scale, render: (r) => (isNum(r.issue_scale) ? (r.issue_scale as number).toFixed(1) + ' 亿' : MISSING) },
        { key: 'rating', label: '评级', sortKey: 'rating_rank', tip: COLUMN_TIPS.rating, render: (r) => <Badge label={String(r.rating || MISSING)} tone="info" /> },
        { key: 'avg_amount', label: '日均成交额', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
        {
          key: 'redeem',
          label: '强赎进度',
          sortKey: 'redeem_progress',
          tip: COLUMN_TIPS.redeem,
          render: (r) => {
            if (!isNum(r.redeem_days) || !isNum(r.redeem_need) || (r.redeem_need as number) <= 0) return MISSING;
            const trig = Boolean(r.redeem_triggered) || (r.redeem_days as number) >= (r.redeem_need as number);
            return <span className={trig ? 'text-danger font-semibold' : ''}>{String(r.redeem_days)} / {String(r.redeem_need)}</span>;
          },
        },
        { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
        { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
        ...commonEnd,
      ];
    }

    if (asset === 'us_etf') {
      return [
        { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
        { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('') },
        { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
        { key: 'close', label: '收盘价', sortKey: 'close', tip: COLUMN_TIPS.close, render: (r) => price(r.close, meta.digits) },
        { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
        ...decisionCols,
        { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
        { key: 'atr_pct', label: 'ATR%', sortKey: 'atr_pct', tip: COLUMN_TIPS.atr_pct, render: (r) => pctField(r, 'atr_pct', 2) },
        { key: 'half_life', label: '半衰期', sortKey: 'half_life', tip: COLUMN_TIPS.half_life, render: (r) => days(r.half_life) },
        { key: 'hurst', label: 'Hurst', sortKey: 'hurst', tip: COLUMN_TIPS.hurst, render: (r) => num(r.hurst, 2) },
        { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
        { key: 'ch_width', label: '通道宽度', sortKey: 'ch_width', tip: COLUMN_TIPS.ch_width, render: (r) => pctField(r, 'ch_width', 2) },
        { key: 'avg_amount', label: '日均成交额(美元)', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
        ...commonEnd,
      ];
    }

    const base: TableColumn<Record<string, unknown>>[] = [
      { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
      { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('sector') },
      { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
      { key: 'close', label: '收盘价', sortKey: 'close', tip: COLUMN_TIPS.close, render: (r) => price(r.close, meta.digits) },
      { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
      ...decisionCols,
      { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
      { key: 'atr_pct', label: 'ATR%', sortKey: 'atr_pct', tip: COLUMN_TIPS.atr_pct, render: (r) => pctField(r, 'atr_pct', 2) },
      { key: 'adf_p', label: 'ADF p', sortKey: 'adf_p', tip: COLUMN_TIPS.adf_p, render: (r) => num(r.adf_p, 3) },
      { key: 'hurst', label: 'Hurst', sortKey: 'hurst', tip: COLUMN_TIPS.hurst, render: (r) => num(r.hurst, 2) },
      { key: 'half_life', label: '半衰期', sortKey: 'half_life', tip: COLUMN_TIPS.half_life, render: (r) => days(r.half_life) },
      { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
      { key: 'ch_width', label: '通道宽度', sortKey: 'ch_width', tip: COLUMN_TIPS.ch_width, render: (r) => pctField(r, 'ch_width', 2) },
      { key: 'crossings', label: '穿越次数', sortKey: 'crossings', tip: COLUMN_TIPS.crossings, render: (r) => int(r.crossings) },
      { key: 'slope_ann', label: '趋势斜率', sortKey: 'slope_ann', tip: COLUMN_TIPS.slope_ann, render: (r) => signedPctField(r, 'slope_ann', 1) },
      { key: 'avg_amount', label: '20日均成交额', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
    ];
    if (asset === 'stock') {
      base.push(
        { key: 'turnover', label: '换手率', sortKey: 'turnover', tip: COLUMN_TIPS.turnover, render: (r) => ratioPct(r.turnover, 2) },
        { key: 'limit_ratio', label: '涨跌停占比', sortKey: 'limit_ratio', tip: COLUMN_TIPS.limit_ratio, render: (r) => ratioPct(r.limit_ratio, 2) },
      );
    }
    base.push({ key: 'suspend_ratio', label: '停牌占比', sortKey: 'suspend_ratio', tip: COLUMN_TIPS.suspend_ratio, render: (r) => ratioPct(r.suspend_ratio, 2) });
    return [...base, ...commonEnd];
  }, [asset, navigate]);

  const visibleColumns = useMemo(() => {
    if (colGroup === 'all') return allColumns;
    const allow = GROUP_KEYS[colGroup];
    return allColumns.filter((col) => allow.has(col.key));
  }, [allColumns, colGroup]);

  const sortOptions = useMemo(
    () => allColumns.filter((c) => c.sortable !== false && SORT_KEYS.has(c.sortKey || c.key)),
    [allColumns],
  );

  const switchAsset = (nextAsset: string) => {
    if (!ASSETS[nextAsset] || nextAsset === asset) return;
    setAsset(nextAsset);
    store.save('asset', nextAsset);
    if (!isRegimeApplicableAsset(nextAsset)) {
      setWaterline(null);
    }
    setPage(1);
    setSort('score');
    setOrder('desc');
    store.save('sc-sort', 'score');
    store.save('sc-order', 'desc');
  };

  const handleSort = (key: string) => {
    if (!SORT_KEYS.has(key)) return;
    const nextOrder = sort === key ? (order === 'desc' ? 'asc' : 'desc') : ASC_SORTS.has(key) ? 'asc' : 'desc';
    setSort(key);
    setOrder(nextOrder);
    store.save('sc-sort', key);
    store.save('sc-order', nextOrder);
    setPage(1);
  };

  const assetsStatMap = useMemo(() => {
    const map: Record<string, Record<string, unknown>> = {};
    arr<Record<string, unknown>>(assetsQuery.data?.data?.assets).forEach((item) => {
      if (isObj(item) && item.asset) map[String(item.asset)] = item;
    });
    return map;
  }, [assetsQuery.data]);

  const itemsPayload = obj(itemsQuery.data?.data);
  const rows = arr<Record<string, unknown>>(itemsPayload.items || itemsPayload.rows);
  const hasRun = itemsPayload.has_run === true || itemsPayload.run_id != null;
  const totalCount = isNum(itemsPayload.total) ? itemsPayload.total : rows.length;
  const currentPage = isNum(itemsPayload.page) ? itemsPayload.page : page;

  const exportUrl = api.screenerExportUrl({
    asset,
    only_pass: onlyPass ? 'true' : 'false',
    q: q.trim(),
    sort,
    order,
    min_score: minScore || null,
  });

  const detailData = obj(detailQuery.data?.data);
  const detailItem = obj(detailData.item || detailData.row);
  const detailSeries = obj(detailData.series);
  const detailPlan = detailData.plan != null ? detailData.plan : detailItem.plan;
  const detailChecks = arr<Record<string, unknown>>(detailData.checks || detailItem.checks);
  const detailScore = obj(detailData.score_detail || detailItem.score_detail);

  const suggestedWaterline = regimeData?.screener_filter?.waterline || null;
  const suggestedWaterlineLabel = regimeData?.screener_filter?.label || null;
  const toggleSuggestedWaterline = () => {
    if (!suggestedWaterline || !regimeApplicable) return;
    setWaterline((prev) => (prev === suggestedWaterline ? null : suggestedWaterline));
    setPage(1);
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-ink">网格标的筛选</h1>
          <p className="text-xs text-ink-3">
            {assetsQuery.data?.data?.as_of ? `数据日期 ${dateFull(assetsQuery.data.data.as_of)}` : '多因子均值回归与流动性硬过滤榜单'}
          </p>
        </div>

        {/* Asset Tabs */}
        <div className="inline-flex flex-wrap rounded-[8px] border border-border bg-surface p-1 gap-1" role="tablist" aria-label="资产类别">
          {ASSET_ORDER.map((aKey) => {
            const meta = ASSETS[aKey];
            const st = assetsStatMap[aKey] || {};
            const active = aKey === asset;
            return (
              <button
                key={aKey}
                type="button"
                role="tab"
                data-asset={aKey}
                aria-selected={active}
                onClick={() => switchAsset(aKey)}
                className={`inline-flex items-center gap-1.5 rounded-[6px] px-3 py-1.5 text-xs font-medium transition-colors ${
                  active ? 'bg-accent text-white' : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                }`}
              >
                <span>{meta.label}</span>
                <span className={`font-mono text-[11px] ${active ? 'text-white/90' : 'text-ink-3'}`}>
                  {isNum(st.passed) ? st.passed : MISSING}
                  {isNum(st.total) ? `/${st.total}` : ''}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Market Regime Banner */}
      <RegimeBanner
        id="screener-regime-banner"
        regime={regimeData}
        loading={regimeQuery.isLoading}
        applicable={regimeApplicable}
        action={
          suggestedWaterline && suggestedWaterlineLabel ? (
            <button
              id="sc-regime-filter-btn"
              type="button"
              aria-pressed={activeWaterline === suggestedWaterline}
              onClick={toggleSuggestedWaterline}
              className={`rounded-control border px-2.5 py-1 text-[11px] font-medium transition-colors ${
                activeWaterline === suggestedWaterline
                  ? 'border-accent bg-accent text-white'
                  : 'border-border-strong bg-surface text-ink hover:bg-surface-2'
              }`}
            >
              {activeWaterline === suggestedWaterline ? `已启用 · ${suggestedWaterlineLabel}` : suggestedWaterlineLabel}
            </button>
          ) : null
        }
      />

      {/* Filter & Display Toolbar */}
      <SectionCard bodyClassName="space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-60">
              <label htmlFor="sc-search" className="block text-[11px] font-medium text-ink-3 mb-1">
                搜索代码 / 名称
              </label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" aria-hidden="true" />
                <input
                  id="sc-search"
                  type="search"
                  value={searchInput}
                  onChange={(e) => {
                    setSearchInput(e.target.value);
                    store.save('sc-search', e.target.value);
                  }}
                  placeholder="如 600036、510300"
                  maxLength={40}
                  className="h-8 w-full rounded-control border border-border-strong bg-surface pl-8 pr-7 text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent"
                />
                {searchInput && (
                  <button
                    type="button"
                    aria-label="清空搜索"
                    onClick={() => {
                      setSearchInput('');
                      setQ('');
                      store.save('sc-search', '');
                      setPage(1);
                    }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            <label className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-control border border-border bg-surface-2/60 px-2.5 text-xs text-ink select-none">
              <input
                id="sc-only-pass"
                type="checkbox"
                checked={onlyPass}
                onChange={(e) => {
                  setOnlyPass(e.target.checked);
                  store.saveChecked('sc-only-pass', e.target.checked);
                  setPage(1);
                }}
                className="rounded border-border-strong text-accent focus:ring-accent"
              />
              <span>只看通过</span>
            </label>

            <div>
              <label htmlFor="sc-min-score" className="block text-[11px] font-medium text-ink-3 mb-1">
                最低分
              </label>
              <select
                id="sc-min-score"
                value={minScore}
                onChange={(e) => {
                  const v = Number(e.target.value) || 0;
                  setMinScore(v);
                  store.save('sc-min-score', v);
                  setPage(1);
                }}
                className="h-8 rounded-control border border-border-strong bg-surface px-2 text-xs text-ink focus:border-accent focus:outline-none"
              >
                {[0, 50, 55, 60, 65, 70, 75, 80].map((v) => (
                  <option key={v} value={v}>
                    {v === 0 ? '不限' : `≥ ${v}`}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="sc-sort" className="block text-[11px] font-medium text-ink-3 mb-1">
                排序字段
              </label>
              <div className="inline-flex items-center gap-1">
                <select
                  id="sc-sort"
                  value={sort}
                  onChange={(e) => handleSort(e.target.value)}
                  className="h-8 rounded-control border border-border-strong bg-surface px-2 text-xs text-ink focus:border-accent focus:outline-none"
                >
                  {sortOptions.map((c) => (
                    <option key={c.sortKey || c.key} value={c.sortKey || c.key}>
                      {c.label}
                    </option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={() => {
                    const next = order === 'desc' ? 'asc' : 'desc';
                    setOrder(next);
                    store.save('sc-order', next);
                    setPage(1);
                  }}
                  aria-label="切换升序降序"
                  className="inline-flex h-8 w-8 items-center justify-center rounded-control border border-border-strong bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink"
                >
                  {order === 'desc' ? <ArrowDown className="h-3.5 w-3.5" /> : <ArrowUp className="h-3.5 w-3.5" />}
                </button>
              </div>
            </div>

            <div>
              <label htmlFor="sc-page-size" className="block text-[11px] font-medium text-ink-3 mb-1">
                每页
              </label>
              <select
                id="sc-page-size"
                value={pageSize}
                onChange={(e) => {
                  const v = Number(e.target.value) || 50;
                  setPageSize(v);
                  store.save('sc-page-size', v);
                  setPage(1);
                }}
                className="h-8 rounded-control border border-border-strong bg-surface px-2 text-xs text-ink focus:border-accent focus:outline-none"
              >
                {[25, 50, 100].map((v) => (
                  <option key={v} value={v}>
                    {v} 条/页
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Column group switcher */}
            <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-[11px]">
              {COL_GROUPS.map((g) => (
                <button
                  key={g.key}
                  type="button"
                  onClick={() => setColGroup(g.key)}
                  className={`rounded-[4px] px-2 py-1 font-medium transition-colors ${
                    colGroup === g.key ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  {g.label}
                </button>
              ))}
            </div>

            {/* Density toggle */}
            <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-[11px]">
              {(['compact', 'standard'] as const).map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => {
                    setDensity(d);
                    store.save('sc-density', d);
                  }}
                  className={`rounded-[4px] px-2 py-1 font-medium transition-colors ${
                    density === d ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  {d === 'compact' ? '紧凑' : '标准'}
                </button>
              ))}
            </div>

            <a
              id="sc-export"
              href={exportUrl}
              download
              className="inline-flex h-8 items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 text-xs font-medium text-ink hover:bg-surface-2 hover:no-underline"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              导出 CSV
            </a>
          </div>
        </div>
      </SectionCard>

      {/* Main Table Card */}
      <SectionCard
        title={
          <span className="text-xs font-normal text-ink-2">
            {(ASSETS[asset] || ASSETS.stock).full} · 共 <b className="font-mono text-ink">{int(totalCount)}</b> 条
            {' · '}
            {onlyPass ? '仅看通过' : '含未通过'}
            {activeWaterline && (
              <>
                {' · '}
                <span className="text-accent font-medium">
                  {activeWaterline === 'low' ? '低水位 ≤30%' : '排除高位 ≥70%'}
                </span>
              </>
            )}
            {' · '}
            第 <span className="font-mono">{int(currentPage)}</span> 页
          </span>
        }
        actions={<span className="text-[11px] text-ink-3">点击行查看详情抽屉 · 点击表头 ⓘ 查指标口径</span>}
        bodyClassName="p-0"
      >
        {itemsQuery.isLoading && !rows.length ? (
          <div className="p-4">
            <StateLoading mode="table" text="正在加载筛选榜单…" />
          </div>
        ) : itemsQuery.isError ? (
          <div className="p-4">
            <StateError error={itemsQuery.error} title="标的列表加载失败" onRetry={() => itemsQuery.refetch()} />
          </div>
        ) : !rows.length ? (
          <div className="p-4">
            {hasRun ? (
              <StateEmpty
                title="没有符合条件的标的"
                desc="本轮筛选已执行，但没有标的通过当前条件。试试关闭「只看通过」、清空搜索词或降低最低分。"
                actions={[
                  ...(onlyPass ? [{ label: '显示全部（含未通过）', onClick: () => setOnlyPass(false) }] : []),
                  ...(q ? [{ label: '清空搜索', onClick: () => { setSearchInput(''); setQ(''); } }] : []),
                  { label: '重新加载', onClick: () => itemsQuery.refetch(), primary: true },
                ]}
              />
            ) : (
              <StateEmpty
                title="尚未执行筛选"
                desc="当前数据库还没有筛选结果，这不等于「市场上没有合格标的」。请先运行一次筛选，再回来查看。"
                actions={[
                  { label: '前往数据与任务', onClick: () => navigate('/ops'), primary: true },
                  { label: '重新加载', onClick: () => itemsQuery.refetch() },
                ]}
              />
            )}
          </div>
        ) : (
          <>
            <DataTable
              columns={visibleColumns}
              rows={rows}
              sortKey={sort}
              sortOrder={order}
              onSort={handleSort}
              density={density}
              scrollHint
              rowKey={(r, i) => String(r.code || i)}
              onRowClick={(r) => setDrawerCode(String(r.code || ''))}
              rowClassName={(r) => (r.passed ? '' : 'opacity-80')}
            />
            <Pager
              page={currentPage}
              totalPages={itemsPayload.total_pages as number | undefined}
              total={totalCount}
              pageSize={(itemsPayload.page_size as number | undefined) || pageSize}
              unit="只"
              onPageChange={(next) => setPage(next)}
            />
          </>
        )}
      </SectionCard>

      {/* Detail Slide-over Drawer */}
      <Drawer
        open={Boolean(drawerCode)}
        title={String(detailItem.name || drawerCode || '')}
        subtitle={`${(ASSETS[asset] || ASSETS.stock).full} · ${drawerCode || ''}`}
        onClose={() => setDrawerCode(null)}
        foot={detailQuery.data?.meta ? <SourceFoot as_of={detailQuery.data.meta.as_of} source={detailQuery.data.meta.source} /> : undefined}
      >
        {detailQuery.isLoading ? (
          <StateLoading mode="lines" text="正在加载标的详情…" />
        ) : detailQuery.isError ? (
          <StateError error={detailQuery.error} title="详情加载失败" onRetry={() => detailQuery.refetch()} />
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <Badge label={(ASSETS[asset] || ASSETS.stock).full} tone="info" />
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
                  onClick={() => navigate('/grid?code=' + encodeURIComponent(drawerCode) + '&autorun=1')}
                  className="rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover"
                >
                  进入网格分析 →
                </button>
              )}
            </div>

            {/* Key Metrics */}
            <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
              {[
                ['最新价', isNum(detailItem.close) ? price(detailItem.close, (ASSETS[asset] || ASSETS.stock).digits) : MISSING],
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
                digits={(ASSETS[asset] || ASSETS.stock).digits}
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
                    ['下轨', isNum(detailPlan.lower) ? price(detailPlan.lower, (ASSETS[asset] || ASSETS.stock).digits) : MISSING],
                    ['上轨', isNum(detailPlan.upper) ? price(detailPlan.upper, (ASSETS[asset] || ASSETS.stock).digits) : MISSING],
                    ['格距', ratioPct(detailPlan.step_pct, 2)],
                    ['格数', isNum(detailPlan.grids) ? `${detailPlan.grids} 格` : MISSING],
                    ['建议底仓', ratioPct(detailPlan.base_position)],
                    ['成本覆盖率', isNum(detailPlan.cost_cover) ? `${(detailPlan.cost_cover as number).toFixed(1)} 倍` : MISSING],
                    ['止损价', isNum(detailPlan.stop_loss) ? price(detailPlan.stop_loss, (ASSETS[asset] || ASSETS.stock).digits) : MISSING],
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
    </div>
  );
}
