/**
 * `#/grid` 总结看板的纯计算口径。
 *
 * 与 `src/finhub/backtest5m/grid.py::_make_levels` / `engine.py::run_backtest`
 * 对齐：档位按 `lower × (1 + gap)^i` 精确等比生成，最高档只卖不买；
 * 底仓按 `level >= 当前价` 的买档计数；可转债按 10 张/手，A 股/ETF 按 100 股/手。
 * 已运行 5 分钟回测时优先复用回测返回的 `buy_levels` / `capital_required`。
 *
 * 本模块不依赖 React / ECharts / 浏览器 API，Node 22+ 可直接执行，
 * 便于 `tests/frontend/test_grid_summary_math.py` 真实运行并与后端口径对照。
 */

export type GridAssetKind = 'stock' | 'etf' | 'cb';

const LOT_SIZE_STOCK_ETF = 100;
const LOT_SIZE_CB = 10;
const DEFAULT_TICK_SIZE = 0.001;
const MAX_LEVELS = 500;
const EPS = 1e-9;

export interface BacktestGridSnapshot {
  readonly buyLevels?: number | null;
  readonly capitalRequired?: number | null;
  readonly levels?: readonly number[] | null;
}

export interface GridSummaryInput {
  readonly code: string;
  readonly lower: number | null;
  readonly upper: number | null;
  readonly currentPrice: number | null;
  readonly gapPct: number | null;
  readonly feePct: number;
  readonly minFee: number;
  readonly transferFeePct: number;
  /** 回测（单次 / 参数高原 / TPE）返回的网格快照，存在时优先复用。 */
  readonly backtest?: BacktestGridSnapshot | null;
  /** 后端 `/grid/analyze` 已返回的精确档位，作为没有 gap 时的兜底。 */
  readonly fallbackLevels?: readonly number[] | null;
}

export interface GridSummary {
  readonly lotSize: number;
  readonly levels: readonly number[];
  readonly buyLevels: readonly number[];
  readonly gridCount: number | null;
  readonly baseGrids: number | null;
  readonly estCapital: number | null;
  readonly gridSource: 'backtest' | 'geometric' | 'fallback' | 'missing';
  readonly capitalSource: 'backtest' | 'geometric' | 'missing';
}

export interface MinFeeErosionInput {
  readonly code: string;
  readonly currentPrice: number | null;
  readonly feePct: number;
  readonly minFee: number;
  readonly stampTaxPct: number;
  readonly transferFeePct: number;
  /** 当前网格间距（%），传入时按覆盖倍数与成本占单格毛利比判定侵蚀等级。 */
  readonly gapPct?: number | null;
}

export interface MinFeeErosionWarning {
  readonly lotSize: number;
  readonly lotCost: number;
  /** 按名义佣金率计算的单边佣金（元，未计最低佣金保底）。 */
  readonly rawOneWayCommission: number;
  /** 计入最低佣金、卖出印花税与双边过户费后的单次买卖往返总成本（元）。 */
  readonly roundTripCostAmount: number;
  /** 单格佣金刚好达到最低佣金所需的成交金额（元）。 */
  readonly thresholdAmount: number | null;
  /** 按当前每手股数折算的触发价格（元/股或元/张）。 */
  readonly thresholdPrice: number | null;
  /** 被最低佣金顶高后的实际单边佣金率（%）。 */
  readonly actualOneWayFeePct: number;
  /** 双边总成本率（%），含两次佣金、卖出印花税与双边过户费。 */
  readonly roundTripCostPct: number;
  /** 达到最低佣金门槛所需的最少每格手数。 */
  readonly suggestedLots: number | null;
  /** 覆盖双边成本 + 0.15% 缓冲所需的最小网格间距（%）。 */
  readonly suggestedGapPct: number;
  /** 当前网格间距（%）；未传入时为 null。 */
  readonly gapPct: number | null;
  /** 按当前格距估算的单格毛利金额（元）。 */
  readonly grossProfitAmount: number | null;
  /** 往返成本占单格毛利的百分比（%）。 */
  readonly costToGapRatioPct: number | null;
  /** 当前格距相对双边总成本率的覆盖倍数。 */
  readonly coverMultiple: number | null;
  /** 侵蚀严重程度：格距已充分覆盖且成本占比 ≤ 15% 时降级为 info，否则为 warn。 */
  readonly severity: 'warn' | 'info';
}

function isNum(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

function isPositive(value: unknown): value is number {
  return isNum(value) && value > 0;
}

/** 去掉 `sh.` / `sz` 等前缀后的裸代码。 */
export function bareCode(code: string): string {
  return String(code || '').replace(/^[a-z]+[.:]?/i, '');
}

/** 可转债 `11xxxx` / `12xxxx` 为 10 张/手，其余 A 股 / ETF 为 100 股/手。 */
export function lotSizeForCode(code: string): number {
  return /^(11|12)/.test(bareCode(code)) ? LOT_SIZE_CB : LOT_SIZE_STOCK_ETF;
}

export function assetKindForCode(code: string): GridAssetKind {
  const digits = bareCode(code);
  if (/^(11|12)/.test(digits)) return 'cb';
  if (/^(51|52|56|58|15|16)/.test(digits)) return 'etf';
  return 'stock';
}

/** 单格 1 手参考金额（元）。 */
export function singleLotAmount(code: string, currentPrice: number | null): number | null {
  return isPositive(currentPrice) ? currentPrice * lotSizeForCode(code) : null;
}

function snapTick(price: number, tickSize: number): number {
  if (!isPositive(tickSize)) return Math.round(price * 1000) / 1000;
  const decimals = Math.max(0, Math.min(6, Math.round(-Math.log10(tickSize))));
  return Number((Math.round(price / tickSize) * tickSize).toFixed(decimals));
}

/**
 * 精确等比档位，镜像 `backtest5m/grid.py::_make_levels`：
 * 从下限开始按 `(1 + gap)` 递推，最高档之后补上 upper，去重升序；
 * 非法区间 / 不足 2 档时抛错（调用方可用 `summarizeGrid` 获得 null 降级）。
 */
export function buildGeometricLevels(
  lower: number,
  upper: number,
  gapPct: number,
  tickSize = DEFAULT_TICK_SIZE,
): number[] {
  if (!isPositive(lower) || !isPositive(upper) || upper <= lower) {
    throw new Error('网格区间无效：需满足 0 < lower < upper');
  }
  if (!isPositive(gapPct)) {
    throw new Error('网格间距无效：gap 必须大于 0');
  }
  const gap = gapPct / 100;
  const raw: number[] = [];
  let price = lower;
  let guard = 0;
  while (price <= upper * (1 + EPS) && guard < MAX_LEVELS) {
    raw.push(snapTick(price, tickSize));
    price *= 1 + gap;
    guard += 1;
  }
  if (raw.length === 0) throw new Error('网格档位生成失败，请扩大区间');
  if (raw[raw.length - 1] < upper * (1 - EPS)) raw.push(snapTick(upper, tickSize));
  const levels = Array.from(new Set(raw.filter((level) => level > 0))).sort((a, b) => a - b);
  if (levels.length < 2) throw new Error('网格档位不足（少于 2 档），请增大资金或放宽区间');
  return levels;
}

function safeGeometricLevels(
  lower: number | null,
  upper: number | null,
  gapPct: number | null,
): number[] | null {
  if (!isPositive(lower) || !isPositive(upper) || !isPositive(gapPct)) return null;
  try {
    return buildGeometricLevels(lower, upper, gapPct);
  } catch {
    return null;
  }
}

function cleanLevels(levels: readonly number[] | null | undefined): number[] | null {
  if (!Array.isArray(levels)) return null;
  const cleaned = levels
    .filter((level): level is number => isPositive(level))
    .slice(0, MAX_LEVELS);
  if (cleaned.length < 2) return null;
  return cleaned.slice().sort((a, b) => a - b);
}

/** 单笔买入佣金，与 `backtest5m/engine.py::commission` 一致：max(金额 × 费率, 最低佣金)。 */
export function buyCommission(amount: number, feePct: number, minFee: number): number {
  if (!isPositive(amount)) return 0;
  const rate = isNum(feePct) && feePct > 0 ? feePct / 100 : 0;
  const floor = isNum(minFee) && minFee > 0 ? minFee : 0;
  return Math.max(amount * rate, floor);
}

export function estimateCapitalForLevels(
  buyLevels: readonly number[],
  code: string,
  feePct: number,
  minFee: number,
  transferFeePct: number,
): number {
  const lotSize = lotSizeForCode(code);
  const transferRate = isNum(transferFeePct) && transferFeePct > 0 ? transferFeePct / 100 : 0;
  let total = 0;
  for (const level of buyLevels) {
    const amount = level * lotSize;
    total += amount + buyCommission(amount, feePct, minFee) + amount * transferRate;
  }
  return total;
}

/**
 * 总结看板统一口径：网格总格数、默认底仓格数与预计所需总资金。
 *
 * 优先级：回测 `buy_levels` / `capital_required` > 精确等比档位 > 后端返回档位。
 */
export function summarizeGrid(input: GridSummaryInput): GridSummary {
  const lotSize = lotSizeForCode(input.code);
  const bt = input.backtest || null;
  const btLevels = cleanLevels(bt?.levels);
  const fallback = cleanLevels(input.fallbackLevels);
  const geometric = safeGeometricLevels(input.lower, input.upper, input.gapPct);
  const levels = btLevels || geometric || fallback || [];
  const buyLevels = levels.length >= 2 ? levels.slice(0, -1) : [];
  const hasLevels = buyLevels.length > 0;

  const btBuyLevels = isPositive(bt?.buyLevels) ? Math.round(bt.buyLevels as number) : null;
  const gridCount = btBuyLevels ?? (hasLevels ? buyLevels.length : null);
  const gridSource: GridSummary['gridSource'] = btBuyLevels
    ? 'backtest'
    : geometric
      ? 'geometric'
      : fallback
        ? 'fallback'
        : 'missing';

  const baseGrids =
    hasLevels && isPositive(input.currentPrice)
      ? buyLevels.filter((level) => level >= (input.currentPrice as number)).length
      : null;

  const btCapital =
    isNum(bt?.capitalRequired) && (bt?.capitalRequired as number) >= 0
      ? (bt?.capitalRequired as number)
      : null;
  const estCapital =
    btCapital ??
    (hasLevels
      ? estimateCapitalForLevels(buyLevels, input.code, input.feePct, input.minFee, input.transferFeePct)
      : null);

  return {
    lotSize,
    levels,
    buyLevels,
    gridCount,
    baseGrids,
    estCapital,
    gridSource,
    capitalSource: btCapital != null ? 'backtest' : hasLevels ? 'geometric' : 'missing',
  };
}

/**
 * 最低佣金侵蚀判定：`lotCost × fee_pct% < min_fee` 时返回警示数据，否则返回 null。
 *
 * 返回的 `thresholdAmount` / `thresholdPrice` 是「单格佣金刚好等于最低佣金」的
 * 成交金额与价格；`actualOneWayFeePct` 是实际单边佣金率；`roundTripCostPct`
 * 还包含卖出印花税与双边过户费。
 */
export function minFeeErosion(input: MinFeeErosionInput): MinFeeErosionWarning | null {
  const amount = singleLotAmount(input.code, input.currentPrice);
  const feePct = input.feePct;
  const minFee = input.minFee;
  if (amount == null || !isNum(feePct) || feePct < 0 || !isNum(minFee) || minFee <= 0) return null;

  const rawCommission = amount * (feePct / 100);
  if (rawCommission + 1e-9 >= minFee) return null;

  const stampTaxPct = isNum(input.stampTaxPct) && input.stampTaxPct > 0 ? input.stampTaxPct : 0;
  const transferFeePct =
    isNum(input.transferFeePct) && input.transferFeePct > 0 ? input.transferFeePct : 0;
  const actualOneWayFeePct = (minFee / amount) * 100;
  const roundTripCostPct = actualOneWayFeePct * 2 + stampTaxPct + transferFeePct * 2;
  const roundTripCostAmount = minFee * 2 + (amount * (stampTaxPct + transferFeePct * 2)) / 100;
  const lotSize = lotSizeForCode(input.code);
  const thresholdAmount = feePct > 0 ? (minFee * 100) / feePct : null;
  const thresholdPrice = thresholdAmount != null ? thresholdAmount / lotSize : null;
  const suggestedLots = thresholdAmount != null ? Math.max(2, Math.ceil(thresholdAmount / amount)) : null;
  const suggestedGapPct = roundTripCostPct + 0.15;

  const gapPct = isPositive(input.gapPct) ? input.gapPct : null;
  const grossProfitAmount = gapPct != null ? (amount * gapPct) / 100 : null;
  const costToGapRatioPct =
    gapPct != null ? (roundTripCostPct / gapPct) * 100 : null;
  const coverMultiple =
    gapPct != null && roundTripCostPct > 0 ? gapPct / roundTripCostPct : null;
  const severity: 'warn' | 'info' =
    gapPct != null &&
    gapPct >= suggestedGapPct &&
    costToGapRatioPct != null &&
    costToGapRatioPct <= 15
      ? 'info'
      : 'warn';

  return {
    lotSize,
    lotCost: amount,
    rawOneWayCommission: rawCommission,
    roundTripCostAmount,
    thresholdAmount,
    thresholdPrice,
    actualOneWayFeePct,
    roundTripCostPct,
    suggestedLots,
    suggestedGapPct,
    gapPct,
    grossProfitAmount,
    costToGapRatioPct,
    coverMultiple,
    severity,
  };
}
