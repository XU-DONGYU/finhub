import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { ArrowLeftRight, ChevronDown, ChevronUp, Play, Search, ShieldCheck } from 'lucide-react';
import { api } from '@/lib/api';
import { INDEX_NAMES } from '@/lib/constants';
import { arr, dateFull, int, isNum, isObj, MISSING, money, num, obj, pct, ratioPct, signedPct } from '@/lib/format';
import { memoryFor } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { Badge } from '@/components/ui/Badge';
import { KpiGrid, SectionCard, SourceFoot } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { Pager } from '@/components/ui/Pager';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { MatrixHeatmapChart } from '@/components/charts/MatrixHeatmapChart';
import { BoardCompareChart, BoardItem, IndustryCompareChart, IndustryItem, OverlapSetBar } from '@/components/charts/OverlapCharts';
import { PortfolioEquityChart, PortfolioLegSeries } from '@/components/charts/PortfolioEquityChart';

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

      <PortfolioBacktestPanel />
    </div>
  );
}


interface EtfOption {
  readonly code: string;
  readonly name: string;
  readonly group_id?: string | null;
  readonly index_name?: string | null;
  readonly in_matrix?: boolean;
  readonly has_bars?: boolean;
}

function optionList(data: Record<string, unknown>): EtfOption[] {
  return arr<Record<string, unknown>>(data.items || data.etfs)
    .map((item) => ({
      code: String(item.code || ''),
      name: String(item.name || item.code || ''),
      group_id: item.group_id ? String(item.group_id) : null,
      index_name: item.index_name ? String(item.index_name) : null,
      in_matrix: item.in_matrix === true,
      has_bars: item.has_bars === true,
    }))
    .filter((item) => item.code);
}

function toNumber(value: string, fallback: number): number {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

export function PortfolioBacktestPanel() {
  const [selected, setSelected] = useState<string[]>([]);
  const [weights, setWeights] = useState<Record<string, string>>({});
  const [capital, setCapital] = useState('200000');
  const [feePct, setFeePct] = useState('0.025');
  const [minFee, setMinFee] = useState('0');
  const [stopLoss, setStopLoss] = useState('5');

  const optionsQuery = useQuery({
    queryKey: ['portfolio', 'etf-options'],
    queryFn: ({ signal }) => api.portfolioEtfOptions({ signal }),
    staleTime: 120_000,
  });
  const optionsData = obj(optionsQuery.data?.data);
  const options = useMemo(() => optionList(optionsData), [optionsData]);

  const initialized = useRef(false);
  useEffect(() => {
    if (initialized.current || options.length < 2) return;
    initialized.current = true;
    setSelected(options.slice(0, 2).map((item) => item.code));
  }, [options]);

  const mutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) => api.portfolioBacktest(payload),
  });

  const result = isObj(mutation.data?.data) ? (mutation.data?.data as Record<string, unknown>) : null;
  const curve = arr<Record<string, unknown>>(result?.equity_curve);
  const legs = arr<Record<string, unknown>>(result?.legs);
  const overlap = isObj(result?.overlap) ? (result?.overlap as Record<string, unknown>) : null;
  const diversification = isObj(result?.diversification)
    ? (result?.diversification as Record<string, unknown>)
    : {};
  const warnings = arr<string>(overlap?.warnings).filter(Boolean);
  const overlapPairs = arr<Record<string, unknown>>(overlap?.pairs);
  const legSeries: PortfolioLegSeries[] = legs.map((leg) => ({
    code: String(leg.code || ''),
    name: leg.name ? String(leg.name) : undefined,
    equity_curve: arr<Record<string, unknown>>(leg.equity_curve),
  }));

  const toggleCode = (code: string) => {
    setSelected((prev) => {
      if (prev.includes(code)) return prev.filter((item) => item !== code);
      if (prev.length >= 3) return prev;
      return [...prev, code];
    });
    setWeights((prev) => (prev[code] ? prev : { ...prev, [code]: '1' }));
  };

  const run = () => {
    if (selected.length < 2) return;
    const rawWeights = selected.map((code) => Math.max(toNumber(weights[code] ?? '1', 1), 0.0001));
    const totalWeight = rawWeights.reduce((sum, value) => sum + value, 0);
    mutation.mutate({
      codes: selected,
      // 后端要求显式权重之和为 1；页面按输入比例归一化，避免 1/1/1 被拒。
      weights: rawWeights.map((value) => value / totalWeight),
      capital: toNumber(capital, 200_000),
      fee_pct: toNumber(feePct, 0.025),
      min_fee: toNumber(minFee, 0),
      stop_loss_pct: toNumber(stopLoss, 5),
      backtest_days: 120,
    });
  };

  const loading = optionsQuery.isLoading;
  const runnable = selected.length >= 2 && selected.length <= 3;

  return (
    <SectionCard
      id="ov-portfolio"
      title="低重叠 ETF 组合回测"
      subtitle="从追踪 ETF 中选择 2~3 只，按权重分摊资金跑日线网格联合回测；附指数重叠诊断与分散化回撤降幅。"
      actions={
        <button
          id="ov-portfolio-run"
          type="button"
          disabled={!runnable || mutation.isPending}
          onClick={run}
          className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white transition hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
        >
          <Play className="h-3.5 w-3.5" aria-hidden="true" />
          {mutation.isPending ? '组合回测中…' : '运行组合回测'}
        </button>
      }
      foot={
        <span>
          日线 qfq · 建格历史 ≥60 根 · ETF 卖出印花税 0 · 研究与历史回测，不代表未来收益
        </span>
      }
    >
      {loading ? (
        <StateLoading mode="cards" text="正在读取追踪 ETF 列表…" />
      ) : optionsQuery.isError ? (
        <StateError
          error={optionsQuery.error}
          title="ETF 列表加载失败"
          onRetry={() => optionsQuery.refetch()}
        />
      ) : options.length < 2 ? (
        <StateEmpty
          title="可回测的 ETF 不足 2 只"
          desc="请先在「数据与任务」同步 ETF 元数据与日线（python -m finhub.cli sync screen / track），再回来选择 2~3 只标的。"
        />
      ) : (
        <div className="space-y-4">
          <div className="grid grid-cols-1 gap-3 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
            <div className="space-y-2" id="ov-portfolio-codes">
              <div className="text-xs font-semibold text-ink-2">
                选择标的（2~3 只，已选 {selected.length}/3）
              </div>
              <div className="grid max-h-52 grid-cols-1 gap-1.5 overflow-auto pr-1 sm:grid-cols-2">
                {options.map((item) => {
                  const checked = selected.includes(item.code);
                  const disabled = !checked && selected.length >= 3;
                  return (
                    <label
                      key={item.code}
                      className={`flex items-center justify-between gap-2 rounded-[7px] border px-2.5 py-1.5 text-xs transition ${
                        checked ? 'border-accent bg-accent-soft/45' : 'border-border bg-surface-2/40'
                      } ${disabled ? 'opacity-45' : 'cursor-pointer'}`}
                    >
                      <span className="inline-flex min-w-0 items-center gap-1.5">
                        <input
                          type="checkbox"
                          data-portfolio-code={item.code}
                          checked={checked}
                          disabled={disabled}
                          onChange={() => toggleCode(item.code)}
                          aria-label={`选择 ${item.code}`}
                        />
                        <span className="truncate font-medium text-ink">{item.name}</span>
                        <span className="font-mono text-[11px] text-ink-3">{item.code}</span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1">
                        {item.index_name && <span className="text-[10px] text-ink-3">{item.index_name}</span>}
                        {!item.has_bars && <Badge label="缺日线" tone="warn" />}
                      </span>
                    </label>
                  );
                })}
              </div>
              <div className="grid grid-cols-2 gap-2 rounded-[8px] border border-border bg-surface-2/40 p-2.5 sm:grid-cols-4">
                {selected.map((code) => (
                  <label key={code} className="space-y-1 text-[11px] text-ink-3">
                    <span>{code} 权重</span>
                    <input
                      type="number"
                      min="0.0001"
                      step="0.1"
                      data-portfolio-weight={code}
                      value={weights[code] ?? '1'}
                      onChange={(event) => {
                        const value = event.target.value;
                        setWeights((prev) => ({ ...prev, [code]: value }));
                      }}
                      className="h-8 w-full rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink"
                    />
                  </label>
                ))}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 self-start">
              <label className="space-y-1 text-[11px] text-ink-3">
                <span>总资金（元）</span>
                <input id="ov-portfolio-capital" type="number" min="1000" step="10000" value={capital}
                  onChange={(event) => setCapital(event.target.value)}
                  className="h-8 w-full rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink" />
              </label>
              <label className="space-y-1 text-[11px] text-ink-3">
                <span>佣金费率（%）</span>
                <input type="number" min="0" step="0.001" value={feePct}
                  onChange={(event) => setFeePct(event.target.value)}
                  className="h-8 w-full rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink" />
              </label>
              <label className="space-y-1 text-[11px] text-ink-3">
                <span>最低佣金（元）</span>
                <input type="number" min="0" step="0.1" value={minFee}
                  onChange={(event) => setMinFee(event.target.value)}
                  className="h-8 w-full rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink" />
              </label>
              <label className="space-y-1 text-[11px] text-ink-3">
                <span>破网止损（%）</span>
                <input type="number" min="0" max="50" step="0.5" value={stopLoss}
                  onChange={(event) => setStopLoss(event.target.value)}
                  className="h-8 w-full rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink" />
              </label>
            </div>
          </div>

          {mutation.isError && (
            <StateError error={mutation.error} title="组合回测失败" hint="请检查所选 ETF 的日线覆盖与权重。" />
          )}

          {result && (
            <div className="space-y-3">
              <KpiGrid
                items={[
                  {
                    label: '组合年化收益',
                    value: pct(result.annual_pct),
                    tone: isNum(result.annual_pct) && result.annual_pct < 0 ? 'down' : 'up',
                    sub: `${String(result.start_date || '')} ~ ${String(result.end_date || '')}`,
                  },
                  {
                    label: '组合 Sharpe',
                    value: num(result.sharpe, 2),
                    tone: isNum(result.sharpe) && result.sharpe > 0 ? 'good' : 'warn',
                    sub: `Calmar ${num(result.calmar, 2)}`,
                  },
                  {
                    label: '组合最大回撤',
                    value: pct(result.max_drawdown_pct),
                    tone: 'warn',
                    sub: `单腿最大 ${pct(diversification.max_leg_max_drawdown_pct)}`,
                  },
                  {
                    label: '分散化回撤降幅',
                    value: pct(diversification.drawdown_reduction_pct),
                    tone: 'info',
                    sub: `平均相关性 ${num(diversification.avg_pairwise_correlation, 3)}`,
                  },
                  {
                    label: '组合净收益',
                    value: money(result.net_profit),
                    tone: isNum(result.net_profit) && result.net_profit < 0 ? 'down' : 'up',
                    sub: `收益 ${signedPct(result.return_pct)}`,
                  },
                ]}
              />

              <div className="flex flex-wrap items-center gap-2 text-[11px] text-ink-3">
                <Badge label={`建格 ${int(result.calibration_days)} 日`} tone="idle" />
                <Badge label={`回测 ${int(result.trading_days)} 日`} tone="idle" />
                <Badge label={result.lookahead_free === true ? '无未来函数' : '窗口未校验'} tone={result.lookahead_free === true ? 'good' : 'warn'} />
                <Badge label="ETF 印花税 0" tone="good" />
                {legs.map((leg) => (
                  <Badge
                    key={String(leg.code)}
                    label={`${String(leg.code)} ${ratioPct(leg.weight)}`}
                    tone="info"
                  />
                ))}
              </div>

              <PortfolioEquityChart
                equity={curve}
                legs={legSeries}
                capital={isNum(result.capital) ? result.capital : null}
              />

              <div className="overflow-x-auto rounded-[8px] border border-border">
                <table className="w-full min-w-[640px] text-left text-xs">
                  <thead className="bg-surface-2/70 text-[11px] text-ink-3">
                    <tr>
                      <th className="px-3 py-2 font-medium">ETF</th>
                      <th className="px-3 py-2 font-medium">指数归属</th>
                      <th className="px-3 py-2 font-medium">权重</th>
                      <th className="px-3 py-2 font-medium">分摊资金</th>
                      <th className="px-3 py-2 font-medium">收益</th>
                      <th className="px-3 py-2 font-medium">最大回撤</th>
                      <th className="px-3 py-2 font-medium">成交</th>
                    </tr>
                  </thead>
                  <tbody>
                    {legs.map((leg) => {
                      const backtest = isObj(leg.backtest) ? leg.backtest : {};
                      return (
                        <tr key={String(leg.code)} className="border-t border-border">
                          <td className="px-3 py-2">
                            <span className="font-medium text-ink">{String(leg.name || leg.code)}</span>
                            <span className="ml-1.5 font-mono text-[11px] text-ink-3">{String(leg.code)}</span>
                          </td>
                          <td className="px-3 py-2 text-ink-2">{String(leg.index_name || MISSING)}</td>
                          <td className="px-3 py-2 font-mono text-ink-2">{ratioPct(leg.weight)}</td>
                          <td className="px-3 py-2 font-mono text-ink-2">{money(leg.capital)}</td>
                          <td className={`px-3 py-2 font-mono ${isNum(backtest.return_pct) && backtest.return_pct < 0 ? 'text-down' : 'text-up'}`}>
                            {signedPct(backtest.return_pct)}
                          </td>
                          <td className="px-3 py-2 font-mono text-warn">{pct(backtest.max_drawdown_pct)}</td>
                          <td className="px-3 py-2 font-mono text-ink-2">
                            {int(backtest.buy_count)} 买 / {int(backtest.sell_count)} 卖
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {warnings.length > 0 && (
                <InlineNotice tone="warn">
                  <div className="space-y-1">
                    {warnings.map((warning) => <p key={warning}>{warning}</p>)}
                  </div>
                </InlineNotice>
              )}
              {overlap && overlapPairs.length > 0 && (
                <div className="rounded-[8px] border border-border bg-surface-2/40 px-3 py-2 text-[11px] text-ink-2">
                  <span className="inline-flex items-center gap-1 font-semibold text-ink">
                    <ShieldCheck className="h-3.5 w-3.5 text-good" aria-hidden="true" />
                    指数重叠诊断（{String(overlap.weight_date || '')}）
                  </span>
                  <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                    {overlapPairs.map((pair, index) => (
                      <span key={`${String(pair.a)}-${String(pair.b)}-${index}`}>
                        {String(pair.a)}/{String(pair.b)}：Σmin {pair.sigma_min == null ? MISSING : ratioPct(pair.sigma_min)} · Jaccard {pair.jaccard == null ? MISSING : ratioPct(pair.jaccard)}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {!overlap && (
                <InlineNotice tone="info">
                  尚未同步指数重叠权重，本次仅返回组合回测结果；重叠诊断降级为空，不会阻断回测。
                </InlineNotice>
              )}
            </div>
          )}
        </div>
      )}
    </SectionCard>
  );
}
