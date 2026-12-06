/**
 * Treemap 分组纯函数：无 React / ECharts / 浏览器依赖，便于 Node 直接单测。
 *
 * 规则与后端 `core.market_compare.slice_group_drilldown` 保持一致：
 * - 组内按末日成交额降序；
 * - 组内超过 2 只时展示头部 30%（向上取整），其余折叠为「其他（N 只）」；
 * - 小组保护：折叠后剩余不超过 1 只时全部直接展示。
 */

export const MAX_DRILLDOWN_VISIBLE = 120;

export interface CompareStockItem {
  readonly code: string;
  readonly name: string;
  readonly board: string;
  readonly board_label: string;
  readonly sector: string;
  readonly is_st: boolean;
  readonly start_date: string;
  readonly end_date: string;
  readonly start_close: number;
  readonly end_close: number;
  readonly return_pct: number;
  readonly end_amount: number;
  readonly start_market_cap?: number;
  readonly end_market_cap?: number;
  readonly is_fallback: boolean;
}

export interface TreemapOtherNode {
  readonly label: string;
  readonly count: number;
  readonly totalAmount: number;
  readonly totalMarketCap: number;
  readonly returnPct: number;
  readonly items: readonly CompareStockItem[];
}

export interface TreemapGroup {
  readonly key: string;
  readonly label: string;
  readonly count: number;
  readonly areaMetric: 'market_cap' | 'amount';
  readonly totalAmount: number;
  readonly totalMarketCap: number;
  readonly avgReturnPct: number;
  readonly visibleItems: readonly CompareStockItem[];
  readonly otherNode: TreemapOtherNode | null;
}

export function buildTreemapGroups(
  items: readonly CompareStockItem[],
  opts: {
    readonly groupBy: 'board' | 'sector';
    readonly excludeSt: boolean;
    readonly boardFilter: string;
  },
): TreemapGroup[] {
  const filtered = items.filter((it) => {
    if (opts.excludeSt && it.is_st) return false;
    if (opts.boardFilter && opts.boardFilter !== 'all' && it.board !== opts.boardFilter) {
      return false;
    }
    return true;
  });

  const useMarketCap = filtered.some((it) => (it.end_market_cap || 0) > 0);
  const weightOf = (it: CompareStockItem) => {
    const raw = useMarketCap ? it.end_market_cap || 0 : it.end_amount || 0;
    return raw > 0 ? raw : 0;
  };
  const returnWeightOf = (it: CompareStockItem) => {
    if (!useMarketCap) {
      const raw = it.end_amount || 0;
      return raw > 0 ? raw : 0;
    }
    const sm = it.start_market_cap || 0;
    if (sm > 0) return sm;
    const em = it.end_market_cap || 0;
    const rp = it.return_pct || 0;
    if (em > 0 && rp > -100) return em / (1 + rp / 100);
    return 0;
  };

  const buckets = new Map<string, { key: string; label: string; items: CompareStockItem[] }>();
  for (const it of filtered) {
    const key = opts.groupBy === 'sector' ? it.sector || '未分类' : it.board || 'other';
    const label = opts.groupBy === 'sector' ? key : it.board_label || '其他';
    let entry = buckets.get(key);
    if (!entry) {
      entry = { key, label, items: [] };
      buckets.set(key, entry);
    }
    entry.items.push(it);
  }

  const out: TreemapGroup[] = [];
  for (const entry of buckets.values()) {
    const sorted = [...entry.items].sort(
      (a, b) =>
        weightOf(b) - weightOf(a) ||
        (b.end_amount || 0) - (a.end_amount || 0) ||
        a.code.localeCompare(b.code),
    );
    const n = sorted.length;
    let topCount = n;
    if (n > 2) {
      const cand = Math.min(MAX_DRILLDOWN_VISIBLE, Math.max(1, Math.ceil(n * 0.3)));
      topCount = n - cand <= 1 ? n : cand;
    }
    const visibleItems = sorted.slice(0, topCount);
    const otherItems = sorted.slice(topCount);

    const totalAmount = sorted.reduce((acc, x) => acc + (x.end_amount > 0 ? x.end_amount : 0), 0);
    const totalMarketCap = sorted.reduce(
      (acc, x) => acc + (x.end_market_cap && x.end_market_cap > 0 ? x.end_market_cap : 0),
      0,
    );
    const totalRetWeight = sorted.reduce((acc, x) => acc + returnWeightOf(x), 0);
    const avgReturnPct =
      totalRetWeight > 0
        ? Number(
            (
              sorted.reduce((acc, x) => acc + x.return_pct * returnWeightOf(x), 0) / totalRetWeight
            ).toFixed(2),
          )
        : Number((sorted.reduce((acc, x) => acc + x.return_pct, 0) / Math.max(1, n)).toFixed(2));

    let otherNode: TreemapOtherNode | null = null;
    if (otherItems.length > 0) {
      const otherAmt = otherItems.reduce((acc, x) => acc + (x.end_amount > 0 ? x.end_amount : 0), 0);
      const otherMcap = otherItems.reduce(
        (acc, x) => acc + (x.end_market_cap && x.end_market_cap > 0 ? x.end_market_cap : 0),
        0,
      );
      const otherRetWeight = otherItems.reduce((acc, x) => acc + returnWeightOf(x), 0);
      const otherRet =
        otherRetWeight > 0
          ? Number(
              (
                otherItems.reduce((acc, x) => acc + x.return_pct * returnWeightOf(x), 0) /
                otherRetWeight
              ).toFixed(2),
            )
          : Number(
              (otherItems.reduce((acc, x) => acc + x.return_pct, 0) / otherItems.length).toFixed(2),
            );
      otherNode = {
        label: `其他（${otherItems.length} 只）`,
        count: otherItems.length,
        totalAmount: Number(otherAmt.toFixed(2)),
        totalMarketCap: Number(otherMcap.toFixed(2)),
        returnPct: otherRet,
        items: otherItems,
      };
    }

    out.push({
      key: entry.key,
      label: entry.label,
      count: n,
      areaMetric: useMarketCap ? 'market_cap' : 'amount',
      totalAmount: Number(totalAmount.toFixed(2)),
      totalMarketCap: Number(totalMarketCap.toFixed(2)),
      avgReturnPct,
      visibleItems,
      otherNode,
    });
  }

  out.sort((a, b) => {
    const wa = useMarketCap ? a.totalMarketCap : a.totalAmount;
    const wb = useMarketCap ? b.totalMarketCap : b.totalAmount;
    return wb - wa || b.count - a.count || a.key.localeCompare(b.key);
  });
  return out;
}
