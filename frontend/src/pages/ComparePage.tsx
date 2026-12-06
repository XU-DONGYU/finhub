import React, { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeft, Calendar, ExternalLink, Search, X } from 'lucide-react';
import { api } from '@/lib/api';
import { int, signedPct, valueTone, yi } from '@/lib/format';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid, KpiItem, SectionCard, SourceFoot } from '@/components/ui/Card';
import { Drawer } from '@/components/ui/Drawer';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { BaseEChart, ChartPalette } from '@/components/charts/BaseEChart';
import { MarketTreemapChart } from '@/components/charts/MarketTreemapChart';
import {
  buildTreemapGroups,
  CompareStockItem,
} from '@/components/charts/treemapGroups';

interface CompareBucket {
  readonly label: string;
  readonly lo: number | null;
  readonly hi: number | null;
  readonly side: 'up' | 'down' | 'flat';
  readonly count: number;
}

interface ComparePreset {
  readonly key: string;
  readonly label: string;
  readonly start: string;
  readonly end: string;
}

interface ComparePayload {
  readonly has_data: boolean;
  readonly adjust: string;
  readonly requested_start?: string;
  readonly requested_end?: string;
  readonly effective_from?: string;
  readonly effective_to?: string;
  readonly min_date?: string | null;
  readonly max_date?: string | null;
  readonly default_group_by?: 'board' | 'sector';
  readonly sector_coverage_pct?: number;
  readonly cap_coverage_pct?: number;
  readonly area_metric?: 'market_cap' | 'amount';
  readonly cap_syncing?: boolean;
  readonly presets?: readonly ComparePreset[];
  readonly summary?: {
    readonly total_active: number;
    readonly matched_count: number;
    readonly newly_listed_count: number;
    readonly missing_bar_count: number;
    readonly fallback_count: number;
    readonly up_count: number;
    readonly flat_count: number;
    readonly down_count: number;
    readonly median_return_pct: number | null;
    readonly mean_return_pct: number | null;
  };
  readonly buckets?: readonly CompareBucket[];
  readonly warnings?: readonly string[];
  readonly items?: readonly CompareStockItem[];
}

const BUCKET_BOUNDARIES = [
  { label: '<-20%', side: 'down' as const },
  { label: '-20%~-10%', side: 'down' as const },
  { label: '-10%~-5%', side: 'down' as const },
  { label: '-5%~-2%', side: 'down' as const },
  { label: '-2%~0%', side: 'down' as const },
  { label: '0%', side: 'flat' as const },
  { label: '0%~2%', side: 'up' as const },
  { label: '2%~5%', side: 'up' as const },
  { label: '5%~10%', side: 'up' as const },
  { label: '10%~20%', side: 'up' as const },
  { label: '>20%', side: 'up' as const },
];

function bucketIndexFor(retPct: number): number {
  if (retPct < -20) return 0;
  if (retPct < -10) return 1;
  if (retPct < -5) return 2;
  if (retPct < -2) return 3;
  if (retPct < 0) return 4;
  if (retPct === 0) return 5;
  if (retPct <= 2) return 6;
  if (retPct <= 5) return 7;
  if (retPct <= 10) return 8;
  if (retPct <= 20) return 9;
  return 10;
}

function medianOf(nums: number[]): number | null {
  if (!nums.length) return null;
  const sorted = [...nums].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  if (sorted.length % 2 === 1) return sorted[mid];
  return Number(((sorted[mid - 1] + sorted[mid]) / 2).toFixed(2));
}

export function ComparePage() {
  const navigate = useNavigate();

  const [queryWindow, setQueryWindow] = useState<{ start?: string; end?: string }>({});
  const [startDraft, setStartDraft] = useState('');
  const [endDraft, setEndDraft] = useState('');
  const [groupByOverride, setGroupByOverride] = useState<'board' | 'sector' | null>(null);
  const [excludeSt, setExcludeSt] = useState(false);
  const [boardFilter, setBoardFilter] = useState<string>('all');
  const [searchText, setSearchText] = useState('');
  const [selectedGroupKey, setSelectedGroupKey] = useState<string | null>(null);
  const [drawerGroupKey, setDrawerGroupKey] = useState<string | null>(null);

  const compareQuery = useQuery({
    queryKey: ['market-compare', queryWindow.start || '', queryWindow.end || ''],
    queryFn: ({ signal }) => api.compare(queryWindow, { signal }),
    staleTime: 60_000,
    refetchInterval: (query) => {
      const p = (query.state.data?.data || null) as ComparePayload | null;
      return p?.cap_syncing ? 4000 : false;
    },
  });

  const payload = (compareQuery.data?.data || null) as ComparePayload | null;
  const meta = compareQuery.data?.meta || {};

  useEffect(() => {
    if (!payload?.has_data) return;
    if (payload.effective_from && !queryWindow.start) {
      setStartDraft(payload.effective_from);
    }
    if (payload.effective_to && !queryWindow.end) {
      setEndDraft(payload.effective_to);
    }
  }, [payload?.has_data, payload?.effective_from, payload?.effective_to, queryWindow.start, queryWindow.end]);

  const activeGroupBy: 'board' | 'sector' =
    groupByOverride || payload?.default_group_by || 'board';

  const allItems = useMemo(() => payload?.items || [], [payload?.items]);

  const filteredItems = useMemo(
    () =>
      allItems.filter((it) => {
        if (excludeSt && it.is_st) return false;
        if (boardFilter !== 'all' && it.board !== boardFilter) return false;
        return true;
      }),
    [allItems, excludeSt, boardFilter],
  );

  const groups = useMemo(
    () =>
      buildTreemapGroups(allItems, {
        groupBy: activeGroupBy,
        excludeSt,
        boardFilter,
      }),
    [allItems, activeGroupBy, excludeSt, boardFilter],
  );

  const selectedGroup = useMemo(
    () => (selectedGroupKey ? groups.find((g) => g.key === selectedGroupKey) || null : null),
    [groups, selectedGroupKey],
  );

  const drawerGroup = useMemo(
    () => (drawerGroupKey ? groups.find((g) => g.key === drawerGroupKey) || null : null),
    [groups, drawerGroupKey],
  );

  useEffect(() => {
    if (selectedGroupKey && !selectedGroup) {
      setSelectedGroupKey(null);
    }
  }, [selectedGroupKey, selectedGroup]);

  useEffect(() => {
    if (drawerGroupKey && !drawerGroup) {
      setDrawerGroupKey(null);
    }
  }, [drawerGroupKey, drawerGroup]);

  const isFiltered = excludeSt || boardFilter !== 'all';

  const activeStats = useMemo(() => {
    if (!payload?.has_data || !payload.summary) return null;
    if (!isFiltered && payload.buckets) {
      return {
        matched: payload.summary.matched_count,
        up: payload.summary.up_count,
        flat: payload.summary.flat_count,
        down: payload.summary.down_count,
        median: payload.summary.median_return_pct,
        mean: payload.summary.mean_return_pct,
        buckets: payload.buckets.map((b) => ({ label: b.label, side: b.side, count: b.count })),
      };
    }
    let up = 0;
    let flat = 0;
    let down = 0;
    const counts = BUCKET_BOUNDARIES.map(() => 0);
    const rets: number[] = [];
    for (const it of filteredItems) {
      if (it.return_pct > 0) up += 1;
      else if (it.return_pct < 0) down += 1;
      else flat += 1;
      counts[bucketIndexFor(it.return_pct)] += 1;
      rets.push(it.return_pct);
    }
    const mean =
      rets.length > 0 ? Number((rets.reduce((a, b) => a + b, 0) / rets.length).toFixed(2)) : null;
    return {
      matched: filteredItems.length,
      up,
      flat,
      down,
      median: medianOf(rets),
      mean,
      buckets: BUCKET_BOUNDARIES.map((b, idx) => ({ ...b, count: counts[idx] })),
    };
  }, [payload, isFiltered, filteredItems]);

  const topGainers = useMemo(
    () =>
      [...filteredItems]
        .sort((a, b) => b.return_pct - a.return_pct || b.end_amount - a.end_amount)
        .slice(0, 10),
    [filteredItems],
  );

  const topLosers = useMemo(
    () =>
      [...filteredItems]
        .sort((a, b) => a.return_pct - b.return_pct || b.end_amount - a.end_amount)
        .slice(0, 10),
    [filteredItems],
  );

  const otherCodeSet = useMemo(() => {
    const s = new Set<string>();
    for (const g of groups) {
      if (g.otherNode) {
        for (const it of g.otherNode.items) s.add(it.code);
      }
    }
    return s;
  }, [groups]);

  const searchResults = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    if (!q) return [];
    return filteredItems
      .filter((it) => it.code.toLowerCase().includes(q) || it.name.toLowerCase().includes(q))
      .slice(0, 10);
  }, [filteredItems, searchText]);

  const histogramOption = useMemo(() => {
    const list = activeStats?.buckets || [];
    return (palette: ChartPalette) => ({
      animationDurationUpdate: 240,
      grid: { left: 40, right: 16, top: 28, bottom: 52 },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: palette.tooltipBg,
        borderColor: palette.border,
        textStyle: { color: palette.text, fontSize: 12 },
      },
      xAxis: {
        type: 'category',
        data: list.map((b) => b.label),
        axisLine: { lineStyle: { color: palette.border } },
        axisLabel: { color: palette.text2, fontSize: 11, rotate: 28 },
      },
      yAxis: {
        type: 'value',
        splitLine: { lineStyle: { color: palette.border, type: 'dashed' } },
        axisLabel: { color: palette.text3, fontSize: 11 },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 34,
          data: list.map((b) => ({
            value: b.count,
            itemStyle: {
              borderRadius: [3, 3, 0, 0],
              color: b.side === 'up' ? palette.up : b.side === 'down' ? palette.down : palette.text3,
            },
          })),
          label: {
            show: true,
            position: 'top',
            color: palette.text2,
            fontSize: 10,
          },
        },
      ],
    });
  }, [activeStats]);

  const handleApplyRange = (e: React.FormEvent) => {
    e.preventDefault();
    setQueryWindow({
      start: startDraft || undefined,
      end: endDraft || undefined,
    });
  };

  const handleSelectPreset = (preset: ComparePreset) => {
    setStartDraft(preset.start);
    setEndDraft(preset.end);
    setQueryWindow({ start: preset.start, end: preset.end });
  };

  const kpiItems: KpiItem[] = useMemo(() => {
    if (!payload?.has_data || !payload.summary || !activeStats) return [];
    const s = payload.summary;
    const totalShown = Math.max(1, activeStats.matched);
    const upRatio = ((activeStats.up / totalShown) * 100).toFixed(1);
    const downRatio = ((activeStats.down / totalShown) * 100).toFixed(1);
    const medTone =
      activeStats.median == null ? '' : valueTone(activeStats.median);
    const meanTone =
      activeStats.mean == null ? '' : valueTone(activeStats.mean);

    const filteredFallback = isFiltered
      ? filteredItems.filter((it) => it.is_fallback).length
      : s.fallback_count;

    return [
      {
        label: isFiltered ? '筛选后参与对比' : '全市场匹配股票',
        value: int(activeStats.matched),
        unit: '只',
        sub: isFiltered
          ? `筛选内回溯 ${int(filteredFallback)} · 全市场匹配 ${int(s.matched_count)} / 活跃 ${int(s.total_active)}`
          : `活跃 ${int(s.total_active)} · 新股排除 ${int(s.newly_listed_count)} · 回溯 ${int(s.fallback_count)} · 缺口 ${int(s.missing_bar_count)}`,
      },
      {
        label: '上涨家数',
        value: int(activeStats.up),
        unit: `只 (${upRatio}%)`,
        tone: 'up',
      },
      {
        label: '平盘家数',
        value: int(activeStats.flat),
        unit: '只',
      },
      {
        label: '下跌家数',
        value: int(activeStats.down),
        unit: `只 (${downRatio}%)`,
        tone: 'down',
      },
      {
        label: '中位涨跌幅',
        value: activeStats.median == null ? '--' : signedPct(activeStats.median, 2),
        tone: medTone === 'up' || medTone === 'down' ? medTone : '',
      },
      {
        label: '算术平均涨跌幅',
        value: activeStats.mean == null ? '--' : signedPct(activeStats.mean, 2),
        tone: meanTone === 'up' || meanTone === 'down' ? meanTone : '',
      },
    ];
  }, [payload, activeStats, isFiltered]);

  const drawerSortedItems = useMemo(() => {
    if (!drawerGroup?.otherNode) return [];
    return [...drawerGroup.otherNode.items].sort(
      (a, b) => b.return_pct - a.return_pct || b.end_amount - a.end_amount,
    );
  }, [drawerGroup]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-ink">区间复盘 · 全市场涨跌分布</h1>
          <p className="mt-1 text-xs text-ink-2">
            对比任意两个交易日之间本地 A 股（前复权 qfq）涨跌幅，矩形面积映射结束日总市值，红涨绿跌。
          </p>
        </div>
        {payload?.has_data && payload.effective_from && payload.effective_to && (
          <div className="flex items-center gap-2 text-xs text-ink-2 font-mono">
            <Calendar className="h-3.5 w-3.5 text-ink-3" aria-hidden="true" />
            <span>
              对齐区间：{payload.effective_from} → {payload.effective_to}
            </span>
          </div>
        )}
      </div>

      {/* Controls */}
      <SectionCard>
        <div className="space-y-3">
          <form onSubmit={handleApplyRange} className="flex flex-wrap items-end gap-2.5">
            <label className="flex flex-col gap-1 text-[11px] font-medium text-ink-3">
              <span>开始日期</span>
              <input
                type="date"
                value={startDraft}
                min={payload?.min_date || undefined}
                max={payload?.max_date || undefined}
                onChange={(e) => setStartDraft(e.target.value)}
                className="h-8 rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-[11px] font-medium text-ink-3">
              <span>结束日期</span>
              <input
                type="date"
                value={endDraft}
                min={payload?.min_date || undefined}
                max={payload?.max_date || undefined}
                onChange={(e) => setEndDraft(e.target.value)}
                className="h-8 rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink"
              />
            </label>
            <button
              type="submit"
              disabled={compareQuery.isFetching}
              className="h-8 rounded-control bg-accent px-3.5 text-xs font-medium text-white hover:bg-accent-hover disabled:opacity-60 transition"
            >
              {compareQuery.isFetching ? '计算中…' : '对比'}
            </button>

            {payload?.presets && payload.presets.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 pl-1">
                {payload.presets.map((p) => {
                  const isActive =
                    payload.effective_from === p.start && payload.effective_to === p.end;
                  return (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => handleSelectPreset(p)}
                      className={`h-8 rounded-control border px-2.5 text-xs transition ${
                        isActive
                          ? 'border-accent bg-accent-soft text-accent font-semibold'
                          : 'border-border bg-surface-2/60 text-ink-2 hover:bg-surface-2 hover:text-ink'
                      }`}
                    >
                      {p.label}
                    </button>
                  );
                })}
              </div>
            )}
          </form>

          <div className="flex flex-wrap items-center justify-between gap-2.5 border-t border-border pt-2.5">
            <div className="flex flex-wrap items-center gap-2.5">
              <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setGroupByOverride('board');
                    setSelectedGroupKey(null);
                  }}
                  className={`rounded-[5px] px-2.5 py-1 transition ${
                    activeGroupBy === 'board'
                      ? 'bg-surface font-semibold text-ink shadow-sm'
                      : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  按板块
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setGroupByOverride('sector');
                    setSelectedGroupKey(null);
                  }}
                  className={`rounded-[5px] px-2.5 py-1 transition ${
                    activeGroupBy === 'sector'
                      ? 'bg-surface font-semibold text-ink shadow-sm'
                      : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  按行业
                </button>
              </div>

              <label className="inline-flex items-center gap-1.5 text-xs text-ink-2 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={excludeSt}
                  onChange={(e) => setExcludeSt(e.target.checked)}
                  className="rounded border-border-strong"
                />
                <span>剔除 ST / 退市整理</span>
              </label>

              <select
                aria-label="筛选上市板块"
                value={boardFilter}
                onChange={(e) => {
                  setBoardFilter(e.target.value);
                  setSelectedGroupKey(null);
                }}
                className="h-8 rounded-control border border-border bg-surface px-2.5 text-xs text-ink"
              >
                <option value="all">全部板块</option>
                <option value="main">主板</option>
                <option value="chinext">创业板</option>
                <option value="star">科创板</option>
                <option value="bse">北交所</option>
              </select>
            </div>

            <div className="relative min-w-[220px] flex-1 max-w-xs">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3"
                aria-hidden="true"
              />
              <input
                type="search"
                value={searchText}
                onChange={(e) => setSearchText(e.target.value)}
                placeholder="全市场搜索代码或名称（含「其他」）…"
                className="h-8 w-full rounded-control border border-border-strong bg-surface pl-8 pr-7 text-xs text-ink placeholder:text-ink-3"
              />
              {searchText && (
                <button
                  type="button"
                  aria-label="清空搜索"
                  onClick={() => setSearchText('')}
                  className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          </div>

          {searchText.trim() !== '' && (
            <div className="rounded-[8px] border border-border bg-surface-2/50 p-2.5">
              <div className="mb-1.5 flex items-center justify-between text-[11px] text-ink-3">
                <span>搜索结果（匹配全市场，不受 30% 折叠限制，最多显示前 10 只）</span>
                <span className="font-mono">{searchResults.length} 条</span>
              </div>
              {searchResults.length === 0 ? (
                <div className="py-2 text-center text-xs text-ink-3">未找到匹配的股票</div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-1.5">
                  {searchResults.map((it) => {
                    const tone = valueTone(it.return_pct);
                    const gKey = activeGroupBy === 'sector' ? it.sector : it.board;
                    const inOthers = otherCodeSet.has(it.code);
                    return (
                      <div
                        key={it.code}
                        className="flex items-center justify-between gap-2 rounded-[6px] border border-border bg-surface px-2.5 py-1.5 text-xs"
                      >
                        <div className="min-w-0">
                          <div className="flex items-center gap-1.5">
                            <span className="font-semibold text-ink truncate">{it.name}</span>
                            <span className="font-mono text-[11px] text-ink-3">{it.code}</span>
                            <Badge label={it.board_label} />
                            {inOthers && <Badge label="其他汇总内" tone="warn" />}
                          </div>
                          <div className="mt-0.5 font-mono text-[11px] text-ink-3">
                            {it.start_close.toFixed(2)} → {it.end_close.toFixed(2)} ·{' '}
                            {it.end_market_cap && it.end_market_cap > 0
                              ? `市值 ${yi(it.end_market_cap, 2)}亿`
                              : `成交 ${it.end_amount > 0 ? `${yi(it.end_amount, 2)}亿` : '--'}`}
                          </div>
                        </div>
                        <div className="flex items-center gap-2 shrink-0">
                          <span
                            className={`font-mono font-semibold ${
                              tone === 'up'
                                ? 'text-up'
                                : tone === 'down'
                                  ? 'text-down'
                                  : 'text-ink-2'
                            }`}
                          >
                            {signedPct(it.return_pct, 2)}
                          </span>
                          <button
                            type="button"
                            onClick={() => setSelectedGroupKey(gKey)}
                            className="rounded border border-border px-1.5 py-0.5 text-[11px] text-ink-2 hover:bg-surface-2 hover:text-ink"
                          >
                            分组
                          </button>
                          <Link
                            to={`/grid?code=${encodeURIComponent(it.code)}&autorun=1`}
                            className="inline-flex items-center gap-0.5 rounded bg-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-accent hover:no-underline"
                          >
                            分析
                            <ExternalLink className="h-2.5 w-2.5" />
                          </Link>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}
        </div>
      </SectionCard>

      {compareQuery.isLoading && <StateLoading mode="chart" text="正在计算全市场区间涨跌矩阵…" />}

      {compareQuery.isError && (
        <StateError
          error={compareQuery.error}
          title="区间复盘加载失败"
          hint="请确认开始日期不晚于结束日期，且日期不早于本地股票日线起始日。"
          onRetry={() => compareQuery.refetch()}
        />
      )}

      {!compareQuery.isLoading && !compareQuery.isError && payload && !payload.has_data && (
        <StateEmpty
          title="本地暂无足够全市场股票日线数据"
          desc={
            payload.warnings?.[0] ||
            '至少需要 2 个股票交易日才可对比区间涨跌幅，请先同步股票日线行情。'
          }
          actions={[
            {
              label: '前往数据与任务同步',
              onClick: () => navigate('/ops'),
              primary: true,
            },
          ]}
        />
      )}

      {!compareQuery.isLoading && !compareQuery.isError && payload?.has_data && (
        <>
          {payload.warnings && payload.warnings.length > 0 && (
            <InlineNotice tone="warn">
              <div className="flex flex-wrap gap-x-4 gap-y-1">
                {payload.warnings.map((w, idx) => (
                  <span key={idx}>• {w}</span>
                ))}
              </div>
            </InlineNotice>
          )}

          {/* Market Treemap */}
          <SectionCard
            title={
              selectedGroup
                ? `全市场涨跌热力矩阵 · ${selectedGroup.label}`
                : '全市场涨跌热力矩阵（Treemap）'
            }
            subtitle={
              selectedGroup
                ? `共 ${selectedGroup.count} 只：已展示${
                    selectedGroup.areaMetric === 'market_cap' ? '结束日市值' : '末日成交额'
                  }前 30%${
                    selectedGroup.otherNode ? '（单屏上限 120 只）' : ''
                  }（${selectedGroup.visibleItems.length} 只）${
                    selectedGroup.otherNode
                      ? `，其余 ${selectedGroup.otherNode.count} 只折叠为「其他」`
                      : ''
                  }`
                : `点击任意${activeGroupBy === 'sector' ? '行业' : '板块'}矩形下钻；下钻后展示${
                    payload.area_metric === 'amount' ? '末日成交额' : '结束日市值'
                  }前 30% 个股（单屏上限 120 只），其余折叠为「其他」汇总块`
            }
            actions={
              selectedGroup ? (
                <div className="flex flex-wrap items-center gap-2">
                  {selectedGroup.otherNode && (
                    <button
                      type="button"
                      onClick={() => setDrawerGroupKey(selectedGroup.key)}
                      className="rounded-control border border-warn/40 bg-warn-soft px-2.5 py-1 text-xs font-medium text-warn hover:opacity-90"
                    >
                      查看{selectedGroup.otherNode.label}明细
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => setSelectedGroupKey(null)}
                    className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-2"
                  >
                    <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                    返回全市场
                  </button>
                </div>
              ) : (
                <span className="text-[11px] font-mono text-ink-3">
                  行业覆盖率 {payload.sector_coverage_pct?.toFixed(1) ?? '0.0'}% · 市值覆盖{' '}
                  {payload.cap_coverage_pct?.toFixed(1) ?? '0.0'}%
                </span>
              )
            }
            foot={
              <SourceFoot
                as_of={payload.effective_to}
                generated_at={meta.generated_at}
                source="local_db (qfq)"
                extra={<span>点击个股可直接进入网格分析</span>}
              />
            }
          >
            {groups.length === 0 ? (
              <StateEmpty title="当前筛选条件下无匹配股票" desc="请尝试取消勾选 ST 过滤或切换为「全部板块」。" />
            ) : (
              <MarketTreemapChart
                groups={groups}
                selectedGroupKey={selectedGroupKey}
                onSelectGroup={(key) => setSelectedGroupKey(key)}
                onOpenOthers={(grp) => setDrawerGroupKey(grp.key)}
                onSelectStock={(item) =>
                  navigate(`/grid?code=${encodeURIComponent(item.code)}&autorun=1`)
                }
                height={520}
              />
            )}
          </SectionCard>

          {/* Breadth KPI Strip */}
          {kpiItems.length > 0 && <KpiGrid items={kpiItems} />}

          {/* Return Distribution Histogram */}
          <SectionCard
            title="区间涨跌幅分布直方图（11 档对称分桶）"
            subtitle="统计区间内各涨跌幅区间的股票家数分布，红涨绿跌"
          >
            <BaseEChart buildOption={histogramOption} height={240} ariaLabel="全市场区间涨跌幅分布直方图" />
          </SectionCard>

          {/* Top 10 Gainers & Losers */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3.5">
            <SectionCard title="区间涨幅榜 Top 10" subtitle="点击任意标的跳转网格分析">
              <div className="divide-y divide-border/70">
                {topGainers.map((it, idx) => (
                  <div
                    key={it.code}
                    className="flex items-center justify-between gap-2 py-2 text-xs"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="w-5 text-right font-mono text-[11px] text-ink-3">
                        {idx + 1}
                      </span>
                      <span className="font-semibold text-ink truncate">{it.name}</span>
                      <span className="font-mono text-[11px] text-ink-3">{it.code}</span>
                      <Badge label={it.board_label} />
                    </div>
                    <div className="flex items-center gap-3 shrink-0">
                      <span className="hidden sm:inline font-mono text-[11px] text-ink-3">
                        {it.start_close.toFixed(2)} → {it.end_close.toFixed(2)}
                      </span>
                      <span className="w-16 text-right font-mono font-semibold text-up">
                        {signedPct(it.return_pct, 2)}
                      </span>
                      <Link
                        to={`/grid?code=${encodeURIComponent(it.code)}&autorun=1`}
                        className="text-[11px] text-accent hover:underline"
                      >
                        分析
                      </Link>
                    </div>
                  </div>
                ))}
                {topGainers.length === 0 && (
                  <div className="py-4 text-center text-xs text-ink-3">暂无数据</div>
                )}
              </div>
            </SectionCard>

            <SectionCard title="区间跌幅榜 Top 10" subtitle="点击任意标的跳转网格分析">
              <div className="divide-y divide-border/70">
                {topLosers.map((it, idx) => (
                  <div
                    key={it.code}
                    className="flex items-center justify-between gap-2 py-2 text-xs"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="w-5 text-right font-mono text-[11px] text-ink-3">
                        {idx + 1}
                      </span>
                      <span className="font-semibold text-ink truncate">{it.name}</span>
                      <span className="font-mono text-[11px] text-ink-3">{it.code}</span>
                      <Badge label={it.board_label} />
                    </div>
                    <div className="flex items-center gap-3 shrink-0">
                      <span className="hidden sm:inline font-mono text-[11px] text-ink-3">
                        {it.start_close.toFixed(2)} → {it.end_close.toFixed(2)}
                      </span>
                      <span className="w-16 text-right font-mono font-semibold text-down">
                        {signedPct(it.return_pct, 2)}
                      </span>
                      <Link
                        to={`/grid?code=${encodeURIComponent(it.code)}&autorun=1`}
                        className="text-[11px] text-accent hover:underline"
                      >
                        分析
                      </Link>
                    </div>
                  </div>
                ))}
                {topLosers.length === 0 && (
                  <div className="py-4 text-center text-xs text-ink-3">暂无数据</div>
                )}
              </div>
            </SectionCard>
          </div>
        </>
      )}

      {/* Drawer for collapsed "其他（N 只）" items */}
      <Drawer
        open={Boolean(drawerGroup?.otherNode)}
        onClose={() => setDrawerGroupKey(null)}
        title={
          drawerGroup?.otherNode
            ? `${drawerGroup.label} · ${drawerGroup.otherNode.label}`
            : '其余个股明细'
        }
        subtitle={
          drawerGroup?.otherNode
            ? `区间加权涨跌 ${signedPct(drawerGroup.otherNode.returnPct, 2)} · ${
                drawerGroup.areaMetric === 'market_cap' && drawerGroup.otherNode.totalMarketCap > 0
                  ? `结束日总市值合计 ${yi(drawerGroup.otherNode.totalMarketCap, 2)} 亿`
                  : `末日成交额合计 ${yi(drawerGroup.otherNode.totalAmount, 2)} 亿`
              }`
            : undefined
        }
      >
        <div className="divide-y divide-border/70">
          {drawerSortedItems.map((it) => {
            const tone = valueTone(it.return_pct);
            return (
              <div
                key={it.code}
                className="flex items-center justify-between gap-2 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-semibold text-ink truncate">{it.name}</span>
                    <span className="font-mono text-[11px] text-ink-3">{it.code}</span>
                    <Badge label={it.board_label} />
                    {it.is_fallback && <Badge label="回溯" tone="warn" />}
                  </div>
                  <div className="mt-0.5 font-mono text-[11px] text-ink-3">
                    {it.start_date} ({it.start_close.toFixed(2)}) → {it.end_date} (
                    {it.end_close.toFixed(2)}) ·{' '}
                    {it.end_market_cap && it.end_market_cap > 0
                      ? `市值 ${yi(it.end_market_cap, 2)}亿`
                      : `成交 ${it.end_amount > 0 ? `${yi(it.end_amount, 2)}亿` : '--'}`}
                  </div>
                </div>
                <div className="flex items-center gap-2.5 shrink-0">
                  <span
                    className={`font-mono font-semibold ${
                      tone === 'up'
                        ? 'text-up'
                        : tone === 'down'
                          ? 'text-down'
                          : 'text-ink-2'
                    }`}
                  >
                    {signedPct(it.return_pct, 2)}
                  </span>
                  <Link
                    to={`/grid?code=${encodeURIComponent(it.code)}&autorun=1`}
                    className="rounded border border-border px-2 py-0.5 text-[11px] text-accent hover:bg-surface-2 hover:no-underline"
                  >
                    网格分析
                  </Link>
                </div>
              </div>
            );
          })}
        </div>
      </Drawer>
    </div>
  );
}
