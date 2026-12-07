import { useCallback, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { RefreshCw, ArrowRight } from 'lucide-react';
import { api } from '@/lib/api';
import { ASSETS, ASSET_ORDER } from '@/lib/constants';
import { arr, dateFull, firstNum, int, isNum, isObj, num, obj, ratioPct, stamp, MISSING } from '@/lib/format';
import { useGlobalState } from '@/hooks/useGlobalState';
import { Badge, StaleTag, StatusBadge } from '@/components/ui/Badge';
import { KpiGrid, KpiItem, SectionCard, SourceFoot } from '@/components/ui/Card';
import { StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { MyGridsPanel } from '@/components/MyGridsPanel';

export interface OverviewPageProps {
  readonly title?: string;
}

interface AssetStat {
  readonly asset: string;
  readonly label?: string;
  readonly total?: number | null;
  readonly passed?: number | null;
  readonly avg_score?: number | null;
}

function normalizeAssetStats(overviewData: Record<string, unknown>, assetsData: Record<string, unknown> | null): AssetStat[] {
  const fromAssets = assetsData && Array.isArray(assetsData.assets) ? (assetsData.assets as AssetStat[]) : null;
  if (fromAssets && fromAssets.length) return fromAssets;
  const screener = obj(overviewData.screener);
  if (Array.isArray(screener.assets) && screener.assets.length) return screener.assets as AssetStat[];
  const list: AssetStat[] = [];
  Object.keys(screener).forEach((key) => {
    if (!ASSETS[key]) return;
    const val = screener[key];
    if (!isObj(val)) return;
    list.push({
      asset: key,
      label: ASSETS[key].full,
      total: isNum(val.total) ? val.total : null,
      passed: isNum(val.passed) ? val.passed : null,
      avg_score: isNum(val.avg_score) ? val.avg_score : null,
    });
  });
  if (list.length) return list;
  return ASSET_ORDER.map((asset) => ({ asset, label: ASSETS[asset].full, total: null, passed: null }));
}

function pickNestedNum(source: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    const val = key.includes('.')
      ? key.split('.').reduce<unknown>((cur, part) => (isObj(cur) ? cur[part] : undefined), source)
      : source[key];
    if (isNum(val)) return val;
  }
  return null;
}

function pickNestedVal(source: Record<string, unknown>, keys: string[]): unknown {
  for (const key of keys) {
    const val = key.includes('.')
      ? key.split('.').reduce<unknown>((cur, part) => (isObj(cur) ? cur[part] : undefined), source)
      : source[key];
    if (val != null && val !== '') return val;
  }
  return null;
}

export function OverviewPage(_props: Readonly<OverviewPageProps>) {
  const { setGlobalDates, setStaleFlag } = useGlobalState();
  const queryClient = useQueryClient();

  const overviewQuery = useQuery({
    queryKey: ['overview'],
    queryFn: ({ signal }) => api.overview({ signal }),
    staleTime: 30_000,
  });

  const assetsQuery = useQuery({
    queryKey: ['screener', 'assets'],
    queryFn: ({ signal }) => api.screenerAssets({ signal }),
    staleTime: 30_000,
  });

  useEffect(() => {
    const data = obj(overviewQuery.data?.data);
    if (!Object.keys(data).length) return;
    const market = obj(data.market);
    const screener = obj(data.screener);
    const track = obj(data.track);
    const overlap = obj(data.overlap);
    const meta = obj(overviewQuery.data?.meta);
    setGlobalDates({
      market: (pickNestedVal(market, ['as_of', 'date', 'trade_date']) || pickNestedVal(meta, ['as_of']) || null) as string | null,
      screen: (pickNestedVal(screener, ['as_of', 'date']) || null) as string | null,
      track: (pickNestedVal(track, ['flow_date', 'date', 'trade_date']) || pickNestedVal(obj(track.etf), ['date']) || null) as string | null,
      overlap: (pickNestedVal(overlap, ['weight_date', 'date', 'as_of']) || null) as string | null,
    });
    const sources = arr(data.sources);
    setStaleFlag(sources.some((s) => isObj(s) && Boolean(s.stale)));
  }, [overviewQuery.data, setGlobalDates, setStaleFlag]);

  const refreshAll = useCallback(() => {
    overviewQuery.refetch();
    assetsQuery.refetch();
    queryClient.invalidateQueries({ queryKey: ['my-grids'] });
    queryClient.invalidateQueries({ queryKey: ['notify-daily-preview'] });
  }, [overviewQuery, assetsQuery, queryClient]);

  const ovData = obj(overviewQuery.data?.data);
  const ovMeta = obj(overviewQuery.data?.meta);
  const market = obj(ovData.market);
  const track = obj(ovData.track);
  const overlap = obj(ovData.overlap);
  const sources = arr<Record<string, unknown>>(ovData.sources).filter(isObj);
  const jobs = arr<Record<string, unknown>>(ovData.running_jobs).filter(isObj).slice(0, 8);
  const assetsData = (assetsQuery.data?.data && isObj(assetsQuery.data.data) ? assetsQuery.data.data : null) as Record<string, unknown> | null;

  // Market quotes extraction
  const quotes = (() => {
    for (const candidate of [market.items, market.indices, market.quotes, market.snapshot]) {
      if (Array.isArray(candidate) && candidate.length) {
        return candidate
          .filter(isObj)
          .slice(0, 4)
          .map((item) => ({
            name: String(item.name || item.label || item.code || '指数'),
            code: String(item.code || item.ticker || ''),
            price: firstNum(item, ['price', 'close', 'last', 'value']),
            changePct: firstNum(item, ['change_pct', 'pct', 'change_pct_1d', 'change']),
          }));
      }
    }
    return [];
  })();

  const marketAmount = pickNestedNum(market, ['amount', 'turnover', 'total_amount', 'amount_est']);
  const upCount = pickNestedNum(market, ['up_count', 'up', 'advance']);
  const downCount = pickNestedNum(market, ['down_count', 'down', 'decline']);
  const shIndex = pickNestedNum(market, ['sh_index', 'sh_close', 'sh.price', 'shanghai', 'index_sh']);
  const szIndex = pickNestedNum(market, ['sz_index', 'sz_close', 'sz.price', 'shenzhen', 'index_sz']);
  const marketDate = pickNestedVal(market, ['as_of', 'date', 'trade_date']) || pickNestedVal(ovMeta, ['as_of']);

  // Screener stats
  const assetStats = normalizeAssetStats(ovData, assetsData);
  const hasScreenerData = assetStats.some((s) => isNum(s.passed) || isNum(s.total));

  // Track stats
  const trackEtf = obj(track.etf);
  const trackGroups = arr<Record<string, unknown>>(track.groups).length ? arr<Record<string, unknown>>(track.groups) : arr<Record<string, unknown>>(trackEtf.groups);
  const trackSignals = arr(track.signal_items).length ? arr(track.signal_items) : arr(track.signals_items);
  const trackDate = pickNestedVal(track, ['flow_date', 'date', 'trade_date']) || pickNestedVal(trackEtf, ['date', 'flow_date']);
  const groupsAmount = trackGroups.reduce((s, g) => s + (isNum(g?.amount_est) ? (g.amount_est as number) : 0), 0);
  const netFlow =
    pickNestedNum(track, ['net_flow', 'amount_est', 'net_amount']) ??
    (trackGroups.length ? groupsAmount : null) ??
    pickNestedNum(trackEtf, ['net_flow', 'amount_est']);
  const signalCount = Array.isArray(track.signal_items)
    ? track.signal_items.length
    : Array.isArray(track.signals)
      ? track.signals.length
      : pickNestedNum(track, ['signal_count', 'signals']);

  // Overlap stats
  const weightDate = pickNestedVal(overlap, ['weight_date', 'date', 'as_of']);
  const ovIndices = arr(overlap.indices).filter((it) => !isObj(it) || it.in_matrix !== false);
  const ovMatrixCodes = arr(overlap.matrix_codes || overlap.codes);
  const ovIndexCount = ovIndices.length || ovMatrixCodes.length;
  const ovPairCount = pickNestedNum(overlap, ['pair_count', 'pairs', 'count']) ?? (Array.isArray(overlap.items) ? overlap.items.length : null);
  const maxOverlap = pickNestedNum(overlap, ['max_sigma_min', 'max_overlap', 'top_sigma_min']);
  const avgOverlap = pickNestedNum(overlap, ['avg_sigma_min', 'avg_overlap', 'mean']);

  return (
    <div className="space-y-3.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-ink">总览</h1>
          <p className="text-xs text-ink-3">我的实盘网格体检、今日宏观水温决策与全市场数据源监控</p>
        </div>
        <button
          type="button"
          onClick={refreshAll}
          disabled={overviewQuery.isFetching || assetsQuery.isFetching}
          className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 active:translate-y-px disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${overviewQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
          刷新总览
        </button>
      </div>

      {/* My Active Grids & Daily Decision */}
      <MyGridsPanel />

      {/* Top row: Market + Screener */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
        <SectionCard
          title="市场快照"
          subtitle="主要指数与全市场成交概况"
          foot={<SourceFoot as_of={marketDate} generated_at={ovMeta.generated_at} source={ovMeta.source || market.source} />}
        >
          {overviewQuery.isLoading && !overviewQuery.data ? (
            <StateLoading mode="cards" />
          ) : overviewQuery.isError && !overviewQuery.data ? (
            <StateError error={overviewQuery.error} title="总览聚合加载失败" onRetry={() => overviewQuery.refetch()} />
          ) : quotes.length > 0 ? (
            <div className="space-y-2.5">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 xl:grid-cols-2 2xl:grid-cols-4">
                {quotes.map((q) => {
                  const tone = isNum(q.changePct) ? (q.changePct > 0 ? 'text-up' : q.changePct < 0 ? 'text-down' : 'text-ink-2') : 'text-ink-2';
                  const badgeTone = isNum(q.changePct) ? (q.changePct > 0 ? 'up' : q.changePct < 0 ? 'down' : 'flat') : 'flat';
                  return (
                    <div key={q.code || q.name} className="rounded-[8px] border border-border bg-surface-2/60 px-3 py-2">
                      <div className="flex items-center justify-between gap-1 text-xs">
                        <span className="font-medium text-ink truncate">{q.name}</span>
                        {q.code && <span className="font-mono text-[10px] text-ink-3">{q.code}</span>}
                      </div>
                      <div className="mt-1 flex items-baseline justify-between gap-2">
                        <span className={`font-mono text-base font-bold ${tone}`}>
                          {isNum(q.price) ? q.price.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : MISSING}
                        </span>
                        <Badge
                          tone={badgeTone}
                          className="font-mono"
                          label={isNum(q.changePct) ? (q.changePct > 0 ? '+' : '') + q.changePct.toFixed(2) + '%' : MISSING}
                        />
                      </div>
                    </div>
                  );
                })}
              </div>
              {(marketAmount != null || upCount != null || downCount != null) && (
                <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2 pt-1">
                  {marketAmount != null && (
                    <span>
                      全市场成交额{' '}
                      <b className="font-mono text-ink">
                        {marketAmount >= 1e12 ? (marketAmount / 1e12).toFixed(2) + ' 万亿' : (marketAmount / 1e8).toFixed(0) + ' 亿元'}
                      </b>
                    </span>
                  )}
                  {(upCount != null || downCount != null) && (
                    <span>
                      上涨 <b className="font-mono text-up">{upCount == null ? MISSING : int(upCount)}</b>
                      {' · '}
                      下跌 <b className="font-mono text-down">{downCount == null ? MISSING : int(downCount)}</b>
                    </span>
                  )}
                </div>
              )}
            </div>
          ) : shIndex != null || szIndex != null || marketAmount != null ? (
            <KpiGrid
              items={[
                ...(shIndex != null ? [{ label: '上证指数', value: num(shIndex, 2) }] : []),
                ...(szIndex != null ? [{ label: '深证成指', value: num(szIndex, 2) }] : []),
                ...(marketAmount != null ? [{ label: '全市场成交额', value: (marketAmount / 1e8).toFixed(1), unit: '亿元' }] : []),
                ...(upCount != null || downCount != null
                  ? [
                      {
                        label: '上涨 / 下跌',
                        value: (
                          <>
                            <span className="text-up">{upCount == null ? MISSING : int(upCount)}</span>
                            <span className="mx-1 text-ink-3">/</span>
                            <span className="text-down">{downCount == null ? MISSING : int(downCount)}</span>
                          </>
                        ),
                      },
                    ]
                  : []),
              ]}
            />
          ) : marketDate ? (
            <div className="text-xs text-ink-2">
              数据日期 <b className="font-mono text-ink">{dateFull(marketDate)}</b> · 市场聚合字段未返回，等待同步任务填充。
            </div>
          ) : (
            <StateEmpty title="暂无市场快照" desc="最近一次行情同步尚未发布，或后端未返回市场聚合字段。" />
          )}
        </SectionCard>

        <SectionCard
          title="网格筛选概况"
          subtitle="四类资产硬过滤通过数与池内均分"
          actions={
            <Link to="/screener" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              进入筛选 <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          }
          foot={<SourceFoot as_of={assetsData?.as_of || obj(ovData.screener).as_of} />}
        >
          {assetsQuery.isLoading && !hasScreenerData ? (
            <StateLoading mode="lines" />
          ) : !hasScreenerData ? (
            <StateEmpty title="暂无筛选结果" desc="运行筛选同步后，这里会显示四类资产的通过数。" />
          ) : (
            <div className="space-y-2">
              {ASSET_ORDER.map((asset) => {
                const stat = assetStats.find((s) => s.asset === asset) || { asset };
                const meta = ASSETS[asset] || { full: asset };
                const passed = isNum(stat.passed) ? stat.passed : null;
                const total = isNum(stat.total) ? stat.total : null;
                const rate = passed != null && total ? Math.min(100, (passed / total) * 100) : null;
                return (
                  <Link
                    key={asset}
                    to={`/screener?asset=${asset}`}
                    className="grid grid-cols-[minmax(0,1fr)_auto_auto] sm:grid-cols-[96px_100px_1fr_84px] items-center gap-2 sm:gap-3 rounded-[8px] border border-border bg-surface-2/50 px-3 py-1.5 text-xs hover:border-accent/50 hover:bg-surface-2 hover:no-underline transition-colors"
                  >
                    <span className="font-semibold text-ink truncate">{stat.label || meta.full}</span>
                    <span className="font-mono text-ink whitespace-nowrap">
                      <b>{passed == null ? MISSING : int(passed)}</b>
                      <span className="text-ink-3"> / {total == null ? MISSING : int(total)}</span>
                    </span>
                    <span className="hidden sm:block h-2 overflow-hidden rounded-full bg-surface-3">
                      {rate != null && (
                        <span className="block h-full rounded-full bg-accent" style={{ width: `${rate.toFixed(1)}%` }} />
                      )}
                    </span>
                    <span className="text-right font-mono text-ink-2 whitespace-nowrap">
                      均分 {isNum(stat.avg_score) ? stat.avg_score.toFixed(1) : MISSING}
                    </span>
                  </Link>
                );
              })}
            </div>
          )}
        </SectionCard>
      </div>

      {/* Middle row: Track + Overlap */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
        <SectionCard
          title="主力追踪"
          subtitle="ETF 一级市场申赎与龙虎榜席位推断线索"
          actions={
            <Link to="/track" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              进入追踪 <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          }
          foot={<SourceFoot as_of={trackDate} />}
        >
          {overviewQuery.isLoading && !overviewQuery.data ? (
            <StateLoading mode="cards" />
          ) : overviewQuery.isError && !overviewQuery.data ? (
            <StateError error={overviewQuery.error} title="主力追踪摘要加载失败" onRetry={() => overviewQuery.refetch()} />
          ) : !trackDate && netFlow == null && signalCount == null && !trackGroups.length ? (
            <StateEmpty title="暂无追踪数据" desc="同步 ETF 份额与龙虎榜后，这里会出现最新信号。" />
          ) : (
            <KpiGrid
              className="grid-cols-2 sm:grid-cols-4"
              items={[
                { label: '最新交易日', value: trackDate ? dateFull(trackDate) : MISSING },
                {
                  label: 'ETF 估算净申赎',
                  value: netFlow == null ? MISSING : (netFlow / 1e8).toFixed(2),
                  unit: '亿元',
                  tone: isNum(netFlow) ? (netFlow > 0 ? 'up' : netFlow < 0 ? 'down' : '') : '',
                  sub: trackGroups.length ? `前 ${trackGroups.length} 组汇总` : '全市场合计',
                },
                ...(signalCount != null || trackSignals.length > 0
                  ? [
                      {
                        label: '近期推断线索',
                        value: signalCount != null ? signalCount : trackSignals.length,
                        unit: '条',
                        sub: 'L1 / L2 脉冲',
                      } as KpiItem,
                    ]
                  : []),
                ...(trackGroups.length ? [{ label: '覆盖指数组', value: trackGroups.length, unit: '组' }] : []),
              ]}
            />
          )}
        </SectionCard>

        <SectionCard
          title="ETF 重叠度"
          subtitle="月末权重口径的指数成分重叠摘要"
          actions={
            <Link to="/overlap" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              查看矩阵 <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          }
          foot={<SourceFoot as_of={weightDate} />}
        >
          {overviewQuery.isLoading && !overviewQuery.data ? (
            <StateLoading mode="cards" />
          ) : overviewQuery.isError && !overviewQuery.data ? (
            <StateError error={overviewQuery.error} title="重叠度摘要加载失败" onRetry={() => overviewQuery.refetch()} />
          ) : !weightDate && !ovIndexCount && ovPairCount == null ? (
            <StateEmpty title="暂无重叠数据" desc="同步指数月末权重后，这里会显示重叠矩阵摘要。" />
          ) : (
            <KpiGrid
              className="grid-cols-2 sm:grid-cols-4"
              items={[
                { label: '权重日期', value: weightDate ? dateFull(weightDate) : MISSING },
                ...(ovIndexCount ? [{ label: '指数数量', value: ovIndexCount, unit: '只' }] : []),
                ...(ovPairCount != null ? [{ label: '指数组合数', value: ovPairCount, unit: '对' }] : []),
                ...(maxOverlap != null ? [{ label: '最高 Σmin 重叠', value: ratioPct(maxOverlap, 1) }] : []),
                ...(avgOverlap != null ? [{ label: '平均 Σmin', value: ratioPct(avgOverlap, 1) }] : []),
              ]}
            />
          )}
        </SectionCard>
      </div>

      {/* Bottom row: Sources + Jobs */}
      <div className="grid grid-cols-1 gap-3.5 xl:grid-cols-2">
        <SectionCard
          title="数据源健康状态"
          subtitle={sources.length ? '展示各外部数据源的数据日期与过期标记' : undefined}
          actions={
            <Link to="/ops" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              运维详情 <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          }
          foot={ovMeta.generated_at ? `生成于 ${stamp(ovMeta.generated_at)}` : undefined}
        >
          {overviewQuery.isLoading && !overviewQuery.data ? (
            <StateLoading mode="table" />
          ) : overviewQuery.isError && !overviewQuery.data ? (
            <StateError error={overviewQuery.error} title="数据源状态加载失败" onRetry={() => overviewQuery.refetch()} />
          ) : !sources.length ? (
            <StateEmpty title="暂无数据源状态" desc="后端未返回 source_status。" />
          ) : (
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              {sources.map((src, idx) => {
                const failed = Boolean(src.error);
                const isStale = Boolean(src.stale);
                return (
                  <div
                    key={String(src.id || idx)}
                    className={`rounded-[8px] border p-2.5 text-xs ${
                      failed ? 'border-danger/35 bg-danger-soft/40' : isStale ? 'border-warn/35 bg-warn-soft/40' : 'border-border bg-surface-2/40'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-ink truncate">{String(src.name || src.id || '未知来源')}</span>
                      {failed ? <Badge label="异常" tone="bad" /> : isStale ? <StaleTag stale /> : <Badge label="正常" tone="good" />}
                    </div>
                    <dl className="mt-2 grid grid-cols-3 gap-2 text-[11px]">
                      <div>
                        <dt className="text-ink-3">数据日期</dt>
                        <dd className="font-mono text-ink">{dateFull(src.data_date)}</dd>
                      </div>
                      <div>
                        <dt className="text-ink-3">最近成功</dt>
                        <dd className="font-mono text-ink">{src.last_ok_at ? stamp(src.last_ok_at) : MISSING}</dd>
                      </div>
                      <div>
                        <dt className="text-ink-3">延迟</dt>
                        <dd className="font-mono text-ink">{isNum(src.latency_ms) ? `${src.latency_ms} ms` : MISSING}</dd>
                      </div>
                    </dl>
                    {Boolean(src.error) && (
                      <p className="mt-1.5 truncate text-[11px] text-danger" title={String(src.error)}>
                        {String(src.error)}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="最近任务"
          subtitle="排队 / 运行中的后台任务记录"
          actions={
            <Link to="/ops" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
              全部任务 <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          }
        >
          {overviewQuery.isLoading && !overviewQuery.data ? (
            <StateLoading mode="lines" />
          ) : overviewQuery.isError && !overviewQuery.data ? (
            <StateError error={overviewQuery.error} title="任务列表加载失败" onRetry={() => overviewQuery.refetch()} />
          ) : !jobs.length ? (
            <StateEmpty title="暂无运行中的任务" desc="最近没有排队或运行中的后台任务。" />
          ) : (
            <div className="divide-y divide-border/70">
              {jobs.map((job, idx) => (
                <div key={String(job.id || idx)} className="flex items-center justify-between gap-3 py-2 text-xs">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-mono font-medium text-ink truncate">{String(job.job || job.name || 'task')}</span>
                    <span className="font-mono text-ink-3">#{job.id == null ? MISSING : String(job.id)}</span>
                  </div>
                  <div className="flex items-center gap-2.5 shrink-0">
                    <StatusBadge status={job.status} />
                    <span className="font-mono text-[11px] text-ink-3">{job.started_at ? stamp(job.started_at) : ''}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      </div>
    </div>
  );
}
