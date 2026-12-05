import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { ArrowLeftRight, ChevronDown, ChevronUp, Search } from 'lucide-react';
import { api } from '@/lib/api';
import { INDEX_NAMES } from '@/lib/constants';
import { arr, dateFull, int, isNum, isObj, MISSING, obj, ratioPct } from '@/lib/format';
import { memoryFor } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { Badge } from '@/components/ui/Badge';
import { SectionCard, SourceFoot } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { Pager } from '@/components/ui/Pager';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { MatrixHeatmapChart } from '@/components/charts/MatrixHeatmapChart';
import { BoardCompareChart, BoardItem, IndustryCompareChart, IndustryItem, OverlapSetBar } from '@/components/charts/OverlapCharts';

export interface OverlapPageProps {
  readonly title?: string;
}

const MODES = [
  { key: 'smin', label: 'Σmin 权重' },
  { key: 'count', label: '数量口径' },
  { key: 'jac', label: 'Jaccard' },
] as const;

const BELONGS = [
  { key: 'both', label: '交集' },
  { key: 'a', label: '仅 A' },
  { key: 'b', label: '仅 B' },
  { key: 'all', label: '全部' },
] as const;

const SYNC_EMPTY_HINT =
  '当前数据库还没有指数月末权重同步记录。请前往「数据与任务」（#/ops）执行「ETF 重叠同步」，或在命令行运行 python -m finhub.cli sync overlap 后点击「重新加载」。';

function codeName(code: string): string {
  return INDEX_NAMES[code] || code;
}

export function OverlapPage(_props: Readonly<OverlapPageProps>) {
  const navigate = useNavigate();
  const { setGlobalDates } = useGlobalState();
  const store = useMemo(() => memoryFor('overlap'), []);

  const [mode, setMode] = useState<string>(() => {
    const m = store.text('mode', 'smin');
    return MODES.some((it) => it.key === m) ? m : 'smin';
  });
  const [weightDate, setWeightDate] = useState<string | null>(null);
  const [a, setA] = useState<string>(() => store.text('a', '000300'));
  const [b, setB] = useState<string>(() => store.text('b', '000510'));
  const [breakdownTab, setBreakdownTab] = useState<'board' | 'ind'>('board');
  const [membersExpanded, setMembersExpanded] = useState(false);
  const [belong, setBelong] = useState<string>(() => {
    const bl = store.text('belong', 'both');
    return BELONGS.some((it) => it.key === bl) ? bl : 'both';
  });
  const [memberSearch, setMemberSearch] = useState('');
  const [memberQ, setMemberQ] = useState('');
  const [memberPage, setMemberPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => {
      setMemberQ(memberSearch.trim());
      setMemberPage(1);
    }, 240);
    return () => clearTimeout(t);
  }, [memberSearch]);

  const indicesQuery = useQuery({
    queryKey: ['overlap', 'indices'],
    queryFn: ({ signal }) => api.overlapIndices({ signal }),
    staleTime: 60_000,
  });

  const idxData = obj(indicesQuery.data?.data);
  const dates = useMemo(() => {
    const ds = arr<string>(idxData.dates).filter(Boolean);
    if (!ds.length && idxData.weight_date) ds.push(String(idxData.weight_date));
    return ds;
  }, [idxData.dates, idxData.weight_date]);

  const effectiveWeightDate = weightDate || (idxData.weight_date ? String(idxData.weight_date) : dates[0] || null);
  const hasSyncFlag = idxData.has_sync === true ? true : idxData.has_sync === false ? false : null;
  const indicesReady = indicesQuery.isSuccess && !indicesQuery.isError;
  const notSynced = indicesReady && (hasSyncFlag === false || (!dates.length && !effectiveWeightDate));

  useEffect(() => {
    if (effectiveWeightDate) setGlobalDates({ overlap: effectiveWeightDate });
  }, [effectiveWeightDate, setGlobalDates]);

  const matrixQuery = useQuery({
    queryKey: ['overlap', 'matrix', mode, effectiveWeightDate],
    queryFn: ({ signal }) => api.overlapMatrix(mode, { signal }, effectiveWeightDate),
    enabled: indicesReady && !notSynced,
    staleTime: 60_000,
  });

  const matrixRaw = obj(matrixQuery.data?.data);
  const matrixCodes = useMemo(
    () =>
      arr<unknown>(matrixRaw.codes)
        .map((item) => {
          if (typeof item === 'string') return { code: item, name: codeName(item) };
          const rec = obj(item);
          const code = String(rec.code || rec.index_code || '');
          return { code, name: String(rec.name || codeName(code)) };
        })
        .filter((it) => it.code),
    [matrixRaw.codes],
  );
  const matrixValues = useMemo(
    () => (arr<unknown>(matrixRaw.values).length ? arr<(number | null)[]>(matrixRaw.values) : arr<(number | null)[]>(matrixRaw[mode] || matrixRaw.matrix)),
    [matrixRaw, mode],
  );

  useEffect(() => {
    if (!matrixCodes.length) return;
    if (!matrixCodes.some((c) => c.code === a)) setA(matrixCodes[0].code);
    if (!matrixCodes.some((c) => c.code === b)) {
      setB((matrixCodes.find((c) => c.code !== a) || matrixCodes[0]).code);
    }
  }, [matrixCodes, a, b]);

  const validPairReady =
    matrixQuery.isSuccess &&
    matrixCodes.some((c) => c.code === a) &&
    matrixCodes.some((c) => c.code === b);

  const pairQuery = useQuery({
    queryKey: ['overlap', 'pairs', a, b, effectiveWeightDate],
    queryFn: ({ signal }) => api.overlapPairs(a, b, { signal }, effectiveWeightDate),
    enabled: indicesReady && !notSynced && validPairReady,
    staleTime: 60_000,
  });

  const membersQuery = useQuery({
    queryKey: ['overlap', 'members', a, b, belong, memberPage, memberQ, effectiveWeightDate],
    queryFn: ({ signal }) =>
      api.overlapMembers(
        {
          a,
          b,
          belong,
          page: memberPage,
          page_size: 15,
          ...(effectiveWeightDate ? { weight_date: effectiveWeightDate } : {}),
          ...(memberQ ? { q: memberQ } : {}),
        },
        { signal },
      ),
    enabled: indicesReady && !notSynced && validPairReady && membersExpanded,
    staleTime: 30_000,
  });

  const pairRaw = obj(pairQuery.data?.data);
  const metricsSrc = isObj(pairRaw.metrics) ? (pairRaw.metrics as Record<string, unknown>) : pairRaw;
  const getMetric = (k: string) => (isNum(metricsSrc[k]) ? (metricsSrc[k] as number) : isNum(pairRaw[k]) ? (pairRaw[k] as number) : null);

  const inter = getMetric('inter');
  const onlyA = getMetric('only_a');
  const onlyB = getMetric('only_b');
  const covAB = getMetric('cov_a_b');
  const covBA = getMetric('cov_b_a');
  const jaccard = getMetric('jaccard');
  const sigmaMin = getMetric('sigma_min');
  const cwAB = getMetric('cw_a_b');
  const cwBA = getMetric('cw_b_a');
  const suppressed = pairRaw.suppressed || metricsSrc.suppressed;
  const narrative = String(pairRaw.narrative || '');
  const boardDist = arr<BoardItem>(pairRaw.board_dist);
  const indDist = arr<IndustryItem>(pairRaw.ind_dist || metricsSrc.ind_dist);

  const aIndex = matrixCodes.findIndex((c) => c.code === a);
  const bIndex = matrixCodes.findIndex((c) => c.code === b);
  const nameA = codeName(a);
  const nameB = codeName(b);

  const syncEmptyPanel = (
    <StateEmpty
      title="尚未同步指数重叠数据"
      desc={SYNC_EMPTY_HINT}
      actions={[
        { label: '前往数据与任务', onClick: () => navigate('/ops'), primary: true },
        { label: '重新加载', onClick: () => indicesQuery.refetch() },
      ]}
    />
  );

  const membersData = obj(membersQuery.data?.data);
  const memberCols: TableColumn<Record<string, unknown>>[] = [
    { key: 'code', label: '代码', render: (r) => <span className="font-mono text-accent">{String(r.code || r.ticker || MISSING)}</span> },
    { key: 'name', label: '名称', render: (r) => <span className="font-medium text-ink">{String(r.name || r.n || MISSING)}</span> },
    { key: 'in_a', label: `在 ${nameA}`, align: 'center', render: (r) => (r.in_a == null ? MISSING : r.in_a ? <Badge label="是" tone="good" /> : <span className="text-ink-3">否</span>) },
    { key: 'in_b', label: `在 ${nameB}`, align: 'center', render: (r) => (r.in_b == null ? MISSING : r.in_b ? <Badge label="是" tone="good" /> : <span className="text-ink-3">否</span>) },
  ];

  const CovRow = ({ label, ratio, barCls }: { label: string; ratio: number | null; barCls: string }) => {
    const pctW = isNum(ratio) ? Math.max(0, Math.min(100, ratio * 100)) : 0;
    return (
      <div className="space-y-1">
        <div className="flex items-center justify-between text-xs">
          <span className="text-ink-2">{label}</span>
          <b className="font-mono text-ink">{isNum(ratio) ? ratioPct(ratio, 1) : MISSING}</b>
        </div>
        <div className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
          <div className={`h-full rounded-full transition-all ${barCls}`} style={{ width: `${pctW.toFixed(1)}%` }} />
        </div>
      </div>
    );
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-ink">ETF 指数重叠度与组合分散分析</h1>
          <p className="text-xs text-ink-3">Σmin 软权重重叠 · 数量/权重双向覆盖率 · 成分板块与行业分布</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {dates.length > 0 && (
            <label className="inline-flex items-center gap-1.5 text-xs text-ink-2">
              <span>权重日期</span>
              <select
                id="ov-date"
                value={effectiveWeightDate || ''}
                onChange={(e) => setWeightDate(e.target.value || null)}
                className="h-8 rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink"
              >
                {dates.map((d) => (
                  <option key={d} value={d}>{dateFull(d)}</option>
                ))}
              </select>
            </label>
          )}
          <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-xs">
            {MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                aria-pressed={mode === m.key}
                onClick={() => {
                  setMode(m.key);
                  store.save('mode', m.key);
                }}
                className={`rounded-[4px] px-2.5 py-1 font-medium transition-colors ${
                  mode === m.key ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                }`}
              >
                {m.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* Master-Detail Split */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1.85fr)_minmax(0,1fr)] items-stretch">
        <SectionCard
          title="指数重叠矩阵热力图"
          subtitle={matrixCodes.length ? `点击任意非对角线单元格切换 A / B（${matrixCodes.length} 只样本指数）` : '月末权重口径'}
          bodyClassName="p-2.5 sm:p-3"
          foot={effectiveWeightDate ? <SourceFoot as_of={effectiveWeightDate} /> : undefined}
        >
          {indicesQuery.isLoading || (matrixQuery.isLoading && !matrixCodes.length) ? (
            <StateLoading mode="chart" text="正在加载重叠矩阵…" />
          ) : matrixQuery.isError ? (
            <StateError error={matrixQuery.error} title="矩阵加载失败" onRetry={() => matrixQuery.refetch()} />
          ) : notSynced ? (
            syncEmptyPanel
          ) : !matrixCodes.length ? (
            <StateEmpty title="暂无矩阵数据" desc="同步指数月末权重后生成。" />
          ) : (
            <MatrixHeatmapChart
              xLabels={matrixCodes.map((c) => c.name)}
              yLabels={matrixCodes.map((c) => c.name)}
              getValue={(xi, yi) => {
                const row = matrixValues[yi];
                const v = row ? row[xi] : null;
                return isNum(v) ? v : null;
              }}
              valueFormat={(v) => (isNum(v) ? ratioPct(v, 0) : MISSING)}
              minValue={0}
              maxValue={1}
              colorScale="rank"
              symmetricSelect
              hideZeroLabel
              highlightCell={aIndex >= 0 && bIndex >= 0 ? { xi: bIndex, yi: aIndex } : null}
              onCellClick={(xi, yi) => {
                const codeA = matrixCodes[yi]?.code;
                const codeB = matrixCodes[xi]?.code;
                if (!codeA || !codeB || codeA === codeB) return;
                setA(codeA);
                setB(codeB);
                store.save('a', codeA);
                store.save('b', codeB);
                setMemberPage(1);
              }}
            />
          )}
        </SectionCard>

        <SectionCard
          title={`${nameA} vs ${nameB}`}
          subtitle={`${a} / ${b}`}
          actions={
            <button
              type="button"
              onClick={() => {
                setA(b);
                setB(a);
                store.save('a', b);
                store.save('b', a);
                setMemberPage(1);
              }}
              className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-2"
            >
              <ArrowLeftRight className="h-3.5 w-3.5" aria-hidden="true" />
              交换 A/B
            </button>
          }
          foot={effectiveWeightDate ? <SourceFoot as_of={effectiveWeightDate} /> : undefined}
        >
          {pairQuery.isLoading && !Object.keys(pairRaw).length ? (
            <StateLoading mode="cards" text="正在计算重叠…" />
          ) : pairQuery.isError ? (
            <StateError error={pairQuery.error} title="重叠对比加载失败" onRetry={() => pairQuery.refetch()} />
          ) : notSynced ? (
            syncEmptyPanel
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-3 gap-2.5">
                <div className={`rounded-[8px] border p-2.5 ${mode === 'smin' ? 'border-accent bg-accent-soft/50' : 'border-border bg-surface-2/60'}`}>
                  <div className="text-[11px] text-ink-3">Σmin 权重重叠</div>
                  <div className="mt-1 font-mono text-lg font-bold text-ink">{sigmaMin == null ? MISSING : ratioPct(sigmaMin, 1)}</div>
                  <div className="text-[10px] text-ink-3">逐股权重取小合计</div>
                </div>
                <div className={`rounded-[8px] border p-2.5 ${mode === 'count' ? 'border-accent bg-accent-soft/50' : 'border-border bg-surface-2/60'}`}>
                  <div className="text-[11px] text-ink-3">交集成分</div>
                  <div className="mt-1 font-mono text-lg font-bold text-ink">{inter == null ? MISSING : `${int(inter)} 只`}</div>
                  <div className="text-[10px] text-ink-3">
                    {inter != null && onlyA != null && onlyB != null ? `并集 ${int(inter + onlyA + onlyB)} 只` : '共同持有'}
                  </div>
                </div>
                <div className={`rounded-[8px] border p-2.5 ${mode === 'jac' ? 'border-accent bg-accent-soft/50' : 'border-border bg-surface-2/60'}`}>
                  <div className="text-[11px] text-ink-3">Jaccard 相似度</div>
                  <div className="mt-1 font-mono text-lg font-bold text-ink">{jaccard == null ? MISSING : ratioPct(jaccard, 1)}</div>
                  <div className="text-[10px] text-ink-3">交集 / 并集</div>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="space-y-2 rounded-[8px] border border-border bg-surface-2/40 p-3">
                  <div className="text-[11px] font-semibold text-ink-2">数量覆盖率</div>
                  <CovRow label={`${nameA} 被覆盖`} ratio={covAB} barCls="bg-accent" />
                  <CovRow label={`${nameB} 被覆盖`} ratio={covBA} barCls="bg-up" />
                </div>
                <div className="space-y-2 rounded-[8px] border border-border bg-surface-2/40 p-3">
                  <div className="text-[11px] font-semibold text-ink-2">权重覆盖率 C_w</div>
                  <CovRow label={`占 ${nameA} 权重`} ratio={cwAB} barCls="bg-accent" />
                  <CovRow label={`占 ${nameB} 权重`} ratio={cwBA} barCls="bg-up" />
                </div>
              </div>

              <OverlapSetBar aName={nameA} bName={nameB} onlyA={onlyA} inter={inter} onlyB={onlyB} />

              {narrative && <p className="rounded-[8px] border border-border bg-surface-2/50 px-3 py-2 text-xs text-ink-2 leading-relaxed">{narrative}</p>}
              {Boolean(suppressed) && <InlineNotice tone="warn">小样本抑制：{String(suppressed)}</InlineNotice>}
            </div>
          )}
        </SectionCard>
      </div>

      {/* Breakdown Chart */}
      {!notSynced && (boardDist.length > 0 || indDist.length > 0) && (
        <SectionCard
          title={breakdownTab === 'ind' ? '行业权重分布对比' : '成分板块分布对比'}
          subtitle={breakdownTab === 'ind' ? `${nameA} 与 ${nameB} 各行业权重占比` : `${nameA} 与 ${nameB} 在各交易板块的数量分布`}
          actions={
            boardDist.length > 0 && indDist.length > 0 ? (
              <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setBreakdownTab('board')}
                  className={`rounded-[4px] px-2.5 py-1 font-medium ${breakdownTab === 'board' ? 'bg-surface text-ink shadow-sm' : 'text-ink-3'}`}
                >
                  板块分布
                </button>
                <button
                  type="button"
                  onClick={() => setBreakdownTab('ind')}
                  className={`rounded-[4px] px-2.5 py-1 font-medium ${breakdownTab === 'ind' ? 'bg-surface text-ink shadow-sm' : 'text-ink-3'}`}
                >
                  行业权重
                </button>
              </div>
            ) : undefined
          }
        >
          {breakdownTab === 'ind' && indDist.length > 0 ? (
            <IndustryCompareChart items={indDist} aName={nameA} bName={nameB} />
          ) : (
            <BoardCompareChart items={boardDist} aName={nameA} bName={nameB} />
          )}
        </SectionCard>
      )}

      {/* Collapsible Member Constituents */}
      {!notSynced && (
        <SectionCard
          title="成分股明细与权重要素"
          subtitle={
            inter != null && onlyA != null && onlyB != null
              ? `交集 ${int(inter)} 只 · 仅 ${nameA} ${int(onlyA)} 只 · 仅 ${nameB} ${int(onlyB)} 只`
              : '仅展示代码、名称与是否属于 A/B'
          }
          actions={
            <button
              type="button"
              onClick={() => setMembersExpanded((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-3 py-1 text-xs font-medium text-ink hover:bg-surface-2"
            >
              {membersExpanded ? (
                <>
                  收起明细 <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                </>
              ) : (
                <>
                  展开查股明细 <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                </>
              )}
            </button>
          }
          bodyClassName={membersExpanded ? 'space-y-3' : 'hidden'}
        >
          {membersExpanded && (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-xs">
                  {BELONGS.map((item) => (
                    <button
                      key={item.key}
                      type="button"
                      onClick={() => {
                        setBelong(item.key);
                        store.save('belong', item.key);
                        setMemberPage(1);
                      }}
                      className={`rounded-[4px] px-2.5 py-1 font-medium ${belong === item.key ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'}`}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" aria-hidden="true" />
                  <input
                    type="search"
                    value={memberSearch}
                    onChange={(e) => setMemberSearch(e.target.value)}
                    placeholder="搜索代码或名称…"
                    className="h-8 w-48 rounded-control border border-border-strong bg-surface pl-8 pr-2.5 text-xs text-ink"
                  />
                </div>
              </div>

              {membersQuery.isLoading ? (
                <StateLoading mode="table" text="正在加载成分明细…" />
              ) : membersQuery.isError ? (
                <StateError error={membersQuery.error} title="成分明细加载失败" onRetry={() => membersQuery.refetch()} />
              ) : (
                <>
                  <DataTable
                    columns={memberCols}
                    rows={arr<Record<string, unknown>>(membersData.items)}
                    density="compact"
                    empty={<StateEmpty title="没有匹配的成分股" desc="尝试清空搜索关键词或切换交集/仅A/仅B。" />}
                  />
                  <Pager
                    page={Number(membersData.page || memberPage)}
                    totalPages={membersData.total_pages as number | undefined}
                    total={membersData.total as number | undefined}
                    pageSize={Number(membersData.page_size || 15)}
                    unit="只"
                    onPageChange={setMemberPage}
                  />
                </>
              )}
            </>
          )}
        </SectionCard>
      )}
    </div>
  );
}
