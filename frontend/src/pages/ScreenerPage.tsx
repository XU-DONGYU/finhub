import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowDown, ArrowUp, Download, Search, X } from 'lucide-react';
import { api } from '@/lib/api';
import { ASSETS, ASSET_ORDER } from '@/lib/constants';
import { arr, dateFull, isNum, isObj, MISSING, obj } from '@/lib/format';
import { memoryFor } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { SectionCard } from '@/components/ui/Card';
import { RegimeBanner } from '@/components/ui/RegimeBanner';
import { isRegimeApplicableAsset, MarketRegimeData } from '@/lib/regimeAdjust';
import { ASC_SORTS, COL_GROUPS, ColGroup, GROUP_KEYS, SORT_KEYS } from '@/components/screener/constants';
import { buildScreenerColumns, ScreenerTableSection } from '@/components/screener/ScreenerTableSection';
import { ScreenerDetailDrawer } from '@/components/screener/ScreenerDetailDrawer';

export interface ScreenerPageProps {
  readonly title?: string;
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

  const handleAnalyze = useCallback(
    (code: string) => {
      navigate('/grid?code=' + encodeURIComponent(code) + '&autorun=1');
    },
    [navigate],
  );

  const allColumns = useMemo(
    () => buildScreenerColumns(asset, { onAnalyze: handleAnalyze, onOpenDetail: setDrawerCode }),
    [asset, handleAnalyze],
  );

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
      <ScreenerTableSection
        asset={asset}
        onlyPass={onlyPass}
        activeWaterline={activeWaterline}
        q={q}
        rows={rows}
        visibleColumns={visibleColumns}
        sort={sort}
        order={order}
        density={density}
        hasRun={hasRun}
        totalCount={totalCount}
        currentPage={currentPage}
        totalPages={itemsPayload.total_pages as number | undefined}
        pageSize={(itemsPayload.page_size as number | undefined) || pageSize}
        isLoading={itemsQuery.isLoading}
        isError={itemsQuery.isError}
        error={itemsQuery.error}
        onSort={handleSort}
        onRowClick={setDrawerCode}
        onPageChange={setPage}
        onShowAll={() => setOnlyPass(false)}
        onClearSearch={() => {
          setSearchInput('');
          setQ('');
        }}
        onRetry={() => itemsQuery.refetch()}
        onGoOps={() => navigate('/ops')}
      />

      {/* Detail Slide-over Drawer */}
      <ScreenerDetailDrawer
        asset={asset}
        drawerCode={drawerCode}
        detailItem={detailItem}
        detailSeries={detailSeries}
        detailPlan={detailPlan}
        detailChecks={detailChecks}
        detailScore={detailScore}
        meta={detailQuery.data?.meta}
        isLoading={detailQuery.isLoading}
        isError={detailQuery.isError}
        error={detailQuery.error}
        onClose={() => setDrawerCode(null)}
        onRetry={() => detailQuery.refetch()}
        onAnalyze={handleAnalyze}
      />
    </div>
  );
}
