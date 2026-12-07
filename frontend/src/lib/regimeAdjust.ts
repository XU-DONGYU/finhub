/**
 * 市场环境判定器与单票网格参数的纯计算联动模块（无 React / DOM 依赖，Node 22+ 可直接执行）。
 */
import {
  assetKindForCode,
  buildGeometricLevels,
  estimateCapitalForLevels,
  lotSizeForCode,
} from './gridSummary.ts';
import { buildOrderLadderRows, type OrderLadderRow } from './liveOrderCard.ts';

export type RegimeCode = 'support_bottom' | 'range_bound' | 'weak_downtrend' | 'overheated' | 'unknown';
export type RegimeTone = 'good' | 'info' | 'bad' | 'warn' | 'idle';

export interface RegimeCompareEvidence {
  readonly has_data: boolean;
  readonly days: number;
  readonly effective_from: string | null;
  readonly effective_to: string | null;
  readonly median_return_pct: number | null;
  readonly up_ratio_pct: number | null;
  readonly up_count: number;
  readonly down_count: number;
  readonly matched_count: number;
}

export interface RegimeNationalEvidence {
  readonly synced: boolean;
  readonly as_of: string | null;
  readonly days: number;
  readonly net_amount: number | null;
  readonly net_amount_yi: number | null;
  readonly latest_net_amount: number | null;
  readonly has_counter: boolean;
  readonly has_signal: boolean;
  readonly max_z: number | null;
  readonly active: boolean;
}

export interface RegimeGridAdjustment {
  readonly has_adjustment: boolean;
  readonly lower_shift_pct: number;
  readonly upper_shift_pct: number;
  readonly base_ratio_scale: number;
  readonly gap_scale: number;
  readonly note: string;
}

export interface RegimeScreenerFilter {
  readonly waterline: 'low' | 'not_high' | null;
  readonly label: string | null;
}

export interface MarketRegimeData {
  readonly code: RegimeCode;
  readonly label: string;
  readonly tone: RegimeTone;
  readonly summary: string;
  readonly as_of: string | null;
  readonly applicable_assets: readonly string[];
  readonly has_data: boolean;
  readonly evidence: {
    readonly compare_20d: RegimeCompareEvidence;
    readonly national_team_5d: RegimeNationalEvidence;
  };
  readonly grid_adjustment: RegimeGridAdjustment;
  readonly screener_filter: RegimeScreenerFilter;
}

export interface RegimeGridInput {
  readonly code: string;
  readonly asset?: string | null;
  readonly lower: number | null;
  readonly upper: number | null;
  readonly currentPrice: number | null;
  readonly gapPct: number | null;
  readonly feePct: number;
  readonly minFee: number;
  readonly transferFeePct: number;
  readonly rawBaseGrids: number | null;
  readonly rawLevels: readonly number[];
  readonly rawEstCapital: number | null;
  readonly adjustment: RegimeGridAdjustment | null | undefined;
}

export interface RegimeGridResult {
  readonly applied: boolean;
  readonly lower: number | null;
  readonly upper: number | null;
  readonly levels: readonly number[];
  readonly buyLevels: readonly number[];
  readonly gridCount: number | null;
  readonly baseGrids: number | null;
  readonly baseShares: number | null;
  readonly estCapital: number | null;
  readonly baseEstCapital: number;
  readonly ladderRows: readonly OrderLadderRow[];
  readonly lowerDeltaPct: number;
  readonly upperDeltaPct: number;
  readonly baseGridsDelta: number | null;
}

function isPos(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v) && v > 0;
}

function snapPrice(value: number, digits: number): number {
  const factor = Math.pow(10, digits);
  return Math.round(value * factor) / factor;
}

/**
 * 仅对 A 股 / 场内 ETF / 可转债启用 A 股宏观环境联动；美股 ETF 不联动。
 */
export function isRegimeApplicableAsset(asset: string): boolean {
  const norm = String(asset || '').trim().toLowerCase();
  return norm === 'stock' || norm === 'etf' || norm === 'cb';
}

function pickBaseIndices(rows: readonly OrderLadderRow[], targetCount: number): Set<number> {
  const selected = new Set<number>();
  if (targetCount <= 0 || rows.length === 0) return selected;

  const aboveOrEq: number[] = [];
  const below: number[] = [];
  rows.forEach((row, idx) => {
    if (row.isBase) aboveOrEq.push(idx);
    else below.push(idx);
  });
  below.reverse();

  const ordered = [...aboveOrEq, ...below];
  for (let i = 0; i < Math.min(targetCount, ordered.length); i += 1) {
    selected.add(ordered[i]);
  }
  return selected;
}

function buildAdjustedLadderRows(
  levels: readonly number[],
  currentPrice: number | null,
  lotSize: number,
  targetBaseGrids: number | null,
): OrderLadderRow[] {
  const rawRows = buildOrderLadderRows(levels, currentPrice, lotSize);
  if (targetBaseGrids == null) return rawRows;
  const baseSet = pickBaseIndices(rawRows, targetBaseGrids);
  return rawRows.map((row, idx) => ({
    ...row,
    isBase: baseSet.has(idx),
  }));
}

/**
 * 按当前市场环境微调单票网格上下沿与建议底仓（保持标的自身 ATR 格距不变）。
 */
export function applyRegimeToGrid(input: RegimeGridInput): RegimeGridResult {
  const trimmedCode = String(input.code || '').trim();
  const inferredKind = assetKindForCode(trimmedCode);
  const effectiveAsset = input.asset
    ? String(input.asset).trim().toLowerCase()
    : /^[A-Za-z][A-Za-z0-9.-]{0,9}$/.test(trimmedCode) && !/^(sh|sz|bj)/i.test(trimmedCode)
      ? 'us_etf'
      : inferredKind;
  const lotSize = lotSizeForCode(trimmedCode);
  const digits = inferredKind === 'stock' ? 2 : 3;
  const rawBuyLevels = input.rawLevels.length >= 2 ? input.rawLevels.slice(0, -1) : [];
  const baseRows = buildOrderLadderRows(input.rawLevels, input.currentPrice, lotSize);
  const baseRawCapital = baseRows.filter((r) => r.isBase).reduce((acc, r) => acc + r.estAmount, 0);

  const baseline: RegimeGridResult = {
    applied: false,
    lower: input.lower,
    upper: input.upper,
    levels: input.rawLevels,
    buyLevels: rawBuyLevels,
    gridCount: rawBuyLevels.length > 0 ? rawBuyLevels.length : null,
    baseGrids: input.rawBaseGrids,
    baseShares: input.rawBaseGrids != null ? input.rawBaseGrids * lotSize : null,
    estCapital: input.rawEstCapital,
    baseEstCapital: baseRawCapital,
    ladderRows: baseRows,
    lowerDeltaPct: 0,
    upperDeltaPct: 0,
    baseGridsDelta: 0,
  };

  const adj = input.adjustment;
  if (
    !adj ||
    !adj.has_adjustment ||
    !isRegimeApplicableAsset(effectiveAsset) ||
    !isPos(input.lower) ||
    !isPos(input.upper) ||
    input.upper <= input.lower
  ) {
    return baseline;
  }

  const candLower = snapPrice(input.lower * (1 + adj.lower_shift_pct / 100), digits);
  const candUpper = snapPrice(input.upper * (1 + adj.upper_shift_pct / 100), digits);
  if (!isPos(candLower) || !isPos(candUpper) || candUpper <= candLower) {
    return baseline;
  }

  let levels = input.rawLevels;
  if (isPos(input.gapPct)) {
    try {
      levels = buildGeometricLevels(candLower, candUpper, input.gapPct, inferredKind === 'stock' ? 0.01 : 0.001);
    } catch {
      levels = input.rawLevels;
    }
  }
  const buyLevels = levels.length >= 2 ? levels.slice(0, -1) : [];
  if (buyLevels.length === 0) {
    return baseline;
  }

  const naturalBase = isPos(input.currentPrice)
    ? buyLevels.filter((lvl) => lvl >= (input.currentPrice as number)).length
    : null;
  const refBase = input.rawBaseGrids ?? naturalBase;
  const maxAllowedBase = Math.max(1, Math.floor(buyLevels.length * 0.8));

  let adjBaseGrids: number | null = null;
  if (refBase != null) {
    if (refBase <= 0) {
      adjBaseGrids = 0;
    } else {
      adjBaseGrids = Math.min(maxAllowedBase, Math.max(1, Math.round(refBase * adj.base_ratio_scale)));
    }
  }

  const ladderRows = buildAdjustedLadderRows(levels, input.currentPrice, lotSize, adjBaseGrids);
  const estCapital = estimateCapitalForLevels(
    buyLevels,
    input.code,
    input.feePct,
    input.minFee,
    input.transferFeePct,
  );
  const baseEstCapital = ladderRows.filter((r) => r.isBase).reduce((acc, r) => acc + r.estAmount, 0);

  return {
    applied: true,
    lower: candLower,
    upper: candUpper,
    levels,
    buyLevels,
    gridCount: buyLevels.length,
    baseGrids: adjBaseGrids,
    baseShares: adjBaseGrids != null ? adjBaseGrids * lotSize : null,
    estCapital,
    baseEstCapital,
    ladderRows,
    lowerDeltaPct: adj.lower_shift_pct,
    upperDeltaPct: adj.upper_shift_pct,
    baseGridsDelta: adjBaseGrids != null && input.rawBaseGrids != null ? adjBaseGrids - input.rawBaseGrids : null,
  };
}
