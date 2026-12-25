import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Activity, BarChart3, CheckCircle2, Clock, ExternalLink, FlaskConical, RefreshCw, XCircle } from 'lucide-react';
import { api } from '@/lib/api';
import { Badge, type BadgeTone } from '@/components/ui/Badge';
import { Drawer } from '@/components/ui/Drawer';
import { StateEmpty, StateLoading } from '@/components/ui/StatePanel';
import { BaseEChart } from '@/components/charts/BaseEChart';

type TabKey = 'results' | 'paper' | 'sim';

const ASSET_LABELS: Record<string, string> = {
  all: '全部',
  stock: 'A股',
  etf: '场内ETF',
  cb: '可转债',
};

const BATCH_STATUS_META: Record<string, { label: string; tone: BadgeTone }> = {
  pending: { label: '待 Worker 拉取', tone: 'warn' },
  running: { label: '精测运行中', tone: 'info' },
  completed: { label: '已完成', tone: 'good' },
  partial: { label: '部分完成', tone: 'warn' },
  failed: { label: '执行失败', tone: 'bad' },
};

const GRAN_LABELS: Record<string, string> = {
  '5m_60d': '5m·60日',
  '5m_available': '5m·可用区间',
  daily_60d: '日线兜底',
};

const ABLATION_GROUP_META: Record<string, { label: string; cls: string }> = {
  baseline: { label: '基准', cls: 'border-border bg-surface-2 text-ink-3' },
  基准: { label: '基准', cls: 'border-border bg-surface-2 text-ink-3' },
  factor: { label: '单因子', cls: 'border-accent/25 bg-accent-soft text-accent' },
  isolated: { label: '单因子', cls: 'border-accent/25 bg-accent-soft text-accent' },
  single_factor: { label: '单因子', cls: 'border-accent/25 bg-accent-soft text-accent' },
  单因子: { label: '单因子', cls: 'border-accent/25 bg-accent-soft text-accent' },
  profile: { label: '画像定制', cls: 'border-good/25 bg-good-soft text-good' },
  profile_custom: { label: '画像定制', cls: 'border-good/25 bg-good-soft text-good' },
  tailored: { label: '画像定制', cls: 'border-good/25 bg-good-soft text-good' },
  定制: { label: '画像定制', cls: 'border-good/25 bg-good-soft text-good' },
  画像定制: { label: '画像定制', cls: 'border-good/25 bg-good-soft text-good' },
};

function resolveGroupBadge(group: unknown, isBaseline: unknown): { label: string; cls: string } | null {
  const key = typeof group === 'string' ? group.trim() : '';
  if (key && ABLATION_GROUP_META[key]) return ABLATION_GROUP_META[key];
  if (key) return { label: key, cls: 'border-border bg-surface-2 text-ink-3' };
  if (isBaseline) return { label: '基准档', cls: 'border-transparent bg-transparent px-0 text-ink-3' };
  return null;
}

function resolveFactorVerdict(fc: Record<string, any>): { label: string; tone: BadgeTone } {
  const raw = typeof fc.verdict === 'string' ? fc.verdict.trim() : '';
  if (raw === '正贡献' || raw === 'positive') return { label: '正贡献', tone: 'good' };
  if (raw === '风控改善' || raw === 'risk_improved' || raw === 'risk_control') {
    return { label: '风控改善', tone: 'info' };
  }
  if (raw === '负拖累' || raw === 'negative' || raw === 'drag') return { label: '负拖累', tone: 'bad' };
  if (raw === '中性' || raw === 'neutral') return { label: '中性', tone: 'idle' };

  const dRet = typeof fc.delta_ret_pct === 'number' && Number.isFinite(fc.delta_ret_pct) ? fc.delta_ret_pct : null;
  const dMdd = typeof fc.delta_mdd_pct === 'number' && Number.isFinite(fc.delta_mdd_pct) ? fc.delta_mdd_pct : null;
  const dSharpe = typeof fc.delta_sharpe === 'number' && Number.isFinite(fc.delta_sharpe) ? fc.delta_sharpe : null;
  if ((dRet !== null && dRet > 0.2) || (dSharpe !== null && dSharpe > 0.05 && (dRet === null || dRet >= -0.2))) {
    return { label: '正贡献', tone: 'good' };
  }
  if (dMdd !== null && dMdd >= 0.3) return { label: '风控改善', tone: 'info' };
  if ((dRet !== null && dRet < -0.2) || (dSharpe !== null && dSharpe < -0.05)) {
    return { label: '负拖累', tone: 'bad' };
  }
  return { label: '中性', tone: 'idle' };
}

function fmtPct(v: unknown, signed = false): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  const sign = signed && v > 0 ? '+' : '';
  return `${sign}${v.toFixed(2)}%`;
}

function fmtNum(v: unknown, digits = 2): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  return v.toFixed(digits);
}

function fmtSignedNum(v: unknown, digits = 2): string {
  if (typeof v !== 'number' || !Number.isFinite(v)) return '—';
  const sign = v > 0 ? '+' : '';
  return `${sign}${v.toFixed(digits)}`;
}

function pctTone(v: unknown): string {
  if (typeof v !== 'number' || !Number.isFinite(v) || v === 0) return 'text-ink-2';
  return v > 0 ? 'text-up' : 'text-down';
}

export function JuejinPage() {
  const [tab, setTab] = useState<TabKey>('results');
  const [selectedBatchId, setSelectedBatchId] = useState<string>('');
  const [assetFilter, setAssetFilter] = useState<string>('all');
  const [onlyRecommended, setOnlyRecommended] = useState<boolean>(false);
  const [horizonFilter, setHorizonFilter] = useState<number>(0);
  const [drawerCode, setDrawerCode] = useState<string | null>(null);

  const batchesQ = useQuery({
    queryKey: ['juejin-batches'],
    queryFn: () => api.juejinBatches(24),
  });

  const batchItems: any[] = batchesQ.data?.data?.items || [];
  const activeBatchId = selectedBatchId || (batchItems[0]?.batch_id ?? '');

  const detailQ = useQuery({
    queryKey: ['juejin-batch-detail', activeBatchId],
    queryFn: () => api.juejinBatchDetail(activeBatchId),
    enabled: Boolean(activeBatchId),
  });

  const candQ = useQuery({
    queryKey: ['juejin-candidate-detail', activeBatchId, drawerCode],
    queryFn: () => api.juejinCandidateDetail(activeBatchId, drawerCode || ''),
    enabled: Boolean(activeBatchId && drawerCode),
  });

  const paperQ = useQuery({
    queryKey: ['juejin-paper-track', horizonFilter],
    queryFn: () => api.juejinPaperTrack(horizonFilter || undefined),
    enabled: tab === 'paper',
  });

  const simQ = useQuery({
    queryKey: ['juejin-sim-status'],
    queryFn: () => api.juejinSimStatus(),
    enabled: tab === 'sim',
  });

  const batch = detailQ.data?.data?.batch || null;
  const stats = detailQ.data?.data?.funnel_stats || {};
  const allResults: any[] = detailQ.data?.data?.results || [];
  const calibration: any[] = detailQ.data?.data?.calibration || [];

  const filteredResults = useMemo(() => {
    return allResults.filter((r) => {
      if (assetFilter !== 'all' && r.asset !== assetFilter) return false;
      if (onlyRecommended && !r.recommended) return false;
      return true;
    });
  }, [allResults, assetFilter, onlyRecommended]);

  const drawerItem = candQ.data?.data?.item || null;
  const best300 = drawerItem?.attribution?.best_300s || {};
  const best1d = drawerItem?.attribution?.best_1d || {};
  const equitySeries: any[] = drawerItem?.equity_series || [];
  const symbolProfile =
    drawerItem?.attribution?.symbol_profile &&
    typeof drawerItem.attribution.symbol_profile === 'object'
      ? drawerItem.attribution.symbol_profile
      : null;
  const factorContribs: any[] = Array.isArray(drawerItem?.attribution?.factor_contributions)
    ? drawerItem.attribution.factor_contributions
    : [];
  const ablationPlan =
    drawerItem?.attribution?.ablation_plan &&
    typeof drawerItem.attribution.ablation_plan === 'object'
      ? drawerItem.attribution.ablation_plan
      : null;
  const simItems: any[] = simQ.data?.data?.items || [];
  const simSummary: Record<string, any> = simQ.data?.data?.summary || {};

  const statusMeta = BATCH_STATUS_META[batch?.status || ''] || { label: batch?.status || '—', tone: 'idle' as BadgeTone };

  return (
    <div className="space-y-5">
      {/* Header */}
      <section className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <div className="flex items-center gap-2 text-xs font-medium text-ink-3">
            <FlaskConical className="h-3.5 w-3.5 text-accent" />
            <span>finhub × 国盛掘金双层漏斗 · 周度选品与多策略消融</span>
          </div>
          <h1 className="mt-1 text-xl font-bold tracking-tight text-ink">掘金精测工作台</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {batchItems.length > 0 && (
            <select
              aria-label="选择周度批次"
              value={activeBatchId}
              onChange={(e) => {
                setSelectedBatchId(e.target.value);
                setDrawerCode(null);
              }}
              className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-mono text-ink"
            >
              {batchItems.map((b) => (
                <option key={b.batch_id} value={b.batch_id}>
                  {b.batch_id} ({b.recommended_count ?? 0}/{b.candidate_count ?? 0} 推荐)
                </option>
              ))}
            </select>
          )}
          <button
            type="button"
            onClick={() => {
              batchesQ.refetch();
              if (activeBatchId) detailQ.refetch();
              if (tab === 'paper') paperQ.refetch();
              if (tab === 'sim') simQ.refetch();
            }}
            className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>刷新</span>
          </button>
        </div>
      </section>

      {/* Tabs */}
      <div className="flex items-center gap-1 border-b border-border">
        {[
          { key: 'results' as TabKey, label: '本周推荐与消融榜', icon: BarChart3 },
          { key: 'paper' as TabKey, label: '历史推荐复盘 (Paper-Track)', icon: Clock },
          { key: 'sim' as TabKey, label: '本地仿真挂机状态', icon: Activity },
        ].map((t) => {
          const Icon = t.icon;
          const active = tab === t.key;
          return (
            <button
              key={t.key}
              type="button"
              onClick={() => setTab(t.key)}
              className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2.5 text-xs font-semibold transition-colors ${
                active
                  ? 'border-accent text-accent'
                  : 'border-transparent text-ink-3 hover:text-ink'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>

      {/* Tab 1: Weekly Results */}
      {tab === 'results' && (
        <div className="space-y-4">
          {batchesQ.isLoading ? (
            <StateLoading mode="cards" text="正在加载周度批次…" />
          ) : !activeBatchId ? (
            <StateEmpty
              title="尚未生成任何掘金周度精测批次"
              desc="每周五收盘后系统会自动运行 finhub 60 日 5m 粗筛并生成任务单，周六由本机/小主机掘金 Worker 拉取精测回传。也可手动执行：python -m finhub.cli juejin-funnel"
            />
          ) : (
            <>
              {/* Funnel KPI Strip */}
              <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
                <div className="rounded-card border border-border bg-surface p-3.5">
                  <div className="text-[11px] text-ink-3">批次状态</div>
                  <div className="mt-1.5 flex items-center gap-2">
                    <span className="font-mono text-sm font-bold text-ink">{activeBatchId}</span>
                    <Badge label={statusMeta.label} tone={statusMeta.tone} />
                  </div>
                  <div className="mt-1 truncate text-[11px] text-ink-3 font-mono">
                    Worker: {batch?.worker_host || '等待认领'}
                  </div>
                </div>
                <div className="rounded-card border border-border bg-surface p-3.5">
                  <div className="text-[11px] text-ink-3">阶段一 · 全市场初筛</div>
                  <div className="mt-1 font-mono text-xl font-bold text-ink">{stats.screened_count ?? 0}</div>
                  <div className="mt-0.5 text-[11px] text-ink-3">每类 Top {batch?.config?.top_n ?? 10}</div>
                </div>
                <div className="rounded-card border border-border bg-surface p-3.5">
                  <div className="text-[11px] text-ink-3">60d 粗筛晋级</div>
                  <div className="mt-1 font-mono text-xl font-bold text-ink">{stats.promoted_count ?? 0}</div>
                  <div className="mt-0.5 text-[11px] text-ink-3">已回传 {stats.completed_count ?? 0} 只</div>
                </div>
                <div className="rounded-card border border-border bg-surface p-3.5">
                  <div className="text-[11px] text-ink-3">掘金推荐通过</div>
                  <div className="mt-1 font-mono text-xl font-bold text-good">{stats.recommended_count ?? 0}</div>
                  <div className="mt-0.5 text-[11px] text-ink-3">过全部 4 道风控门禁</div>
                </div>
                <div className="rounded-card border border-border bg-surface p-3.5">
                  <div className="text-[11px] text-ink-3">推荐组 300s 均校准收益</div>
                  <div className={`mt-1 font-mono text-xl font-bold ${pctTone(stats.avg_recommended_return_pct)}`}>
                    {fmtPct(stats.avg_recommended_return_pct, true)}
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-3">含国盛实盘显性费率</div>
                </div>
              </div>

              {/* Filter Bar */}
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-1.5">
                  {(['all', 'stock', 'etf', 'cb'] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() => setAssetFilter(k)}
                      className={`rounded-full border px-3 py-1 text-xs font-medium transition-colors ${
                        assetFilter === k
                          ? 'border-accent bg-accent-soft text-accent'
                          : 'border-border bg-surface text-ink-2 hover:bg-surface-2'
                      }`}
                    >
                      {ASSET_LABELS[k]}
                    </button>
                  ))}
                </div>
                <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-ink-2">
                  <input
                    type="checkbox"
                    checked={onlyRecommended}
                    onChange={(e) => setOnlyRecommended(e.target.checked)}
                    className="rounded border-border-strong accent-accent"
                  />
                  <span>仅看通过推荐</span>
                </label>
              </div>

              {/* Results Table */}
              <div className="rounded-card border border-border bg-surface overflow-hidden">
                {detailQ.isLoading ? (
                  <div className="p-4">
                    <StateLoading mode="table" text="正在加载掘金精测结果…" />
                  </div>
                ) : filteredResults.length === 0 ? (
                  <div className="p-6">
                    <StateEmpty
                      title={allResults.length === 0 ? '该批次尚无掘金回传结果' : '当前筛选条件下无匹配标的'}
                      desc={
                        allResults.length === 0
                          ? '待本地/小主机 Worker 运行 `python -m worker run-weekly` 完成多策略精测后，结果将自动出现在此处。'
                          : '可取消「仅看通过推荐」或切换资产类别查看全部精测与淘汰原因。'
                      }
                    />
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-border bg-surface-2/60 text-ink-3">
                        <tr>
                          <th className="px-3.5 py-2.5 font-semibold">标的</th>
                          <th className="px-3 py-2.5 font-semibold">类别</th>
                          <th className="px-3 py-2.5 font-semibold">最佳适配策略</th>
                          <th className="px-3 py-2.5 font-semibold text-right">粗筛 60d 收益</th>
                          <th className="px-3 py-2.5 font-semibold text-right">掘金 300s 校准收益</th>
                          <th className="px-3 py-2.5 font-semibold text-right">300s 回撤</th>
                          <th className="px-3 py-2.5 font-semibold text-right">年化 Alpha</th>
                          <th className="px-3 py-2.5 font-semibold text-right">1d 3Y 回撤 / Calmar</th>
                          <th className="px-3 py-2.5 font-semibold text-right">综合分</th>
                          <th className="px-3 py-2.5 font-semibold">结论 / 淘汰原因</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {filteredResults.map((r) => {
                          const b300 = r.attribution?.best_300s || {};
                          const b1d = r.attribution?.best_1d || {};
                          const streak = Number(r.streak_4w || 0);
                          return (
                            <tr
                              key={r.code}
                              onClick={() => setDrawerCode(r.code)}
                              className="cursor-pointer transition-colors hover:bg-surface-2/70"
                            >
                              <td className="px-3.5 py-2.5">
                                <div className="flex items-center gap-1.5">
                                  <span className="font-semibold text-ink">{r.name || r.code}</span>
                                  {streak >= 2 && <Badge label={`4周×${streak}`} tone="info" />}
                                </div>
                                <div className="font-mono text-[11px] text-ink-3">{r.code}</div>
                              </td>
                              <td className="px-3 py-2.5">
                                <Badge label={ASSET_LABELS[r.asset] || r.asset} tone="idle" />
                              </td>
                              <td className="px-3 py-2.5">
                                <div className="font-medium text-ink">{r.attribution?.best_label || r.best_strategy || '—'}</div>
                                <div className="font-mono text-[10px] text-ink-3">{r.best_strategy || ''}</div>
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono">
                                <div className={pctTone(r.stage1_return_pct)}>{fmtPct(r.stage1_return_pct, true)}</div>
                                <div className="text-[10px] text-ink-3">{GRAN_LABELS[r.stage1_granularity] || r.stage1_granularity || '—'}</div>
                              </td>
                              <td className={`px-3 py-2.5 text-right font-mono font-semibold ${pctTone(b300.adjusted_total_return_pct)}`}>
                                {fmtPct(b300.adjusted_total_return_pct, true)}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono text-down">
                                {fmtPct(b300.max_drawdown_pct)}
                              </td>
                              <td className={`px-3 py-2.5 text-right font-mono ${pctTone(b300.alpha_annualized_pct)}`}>
                                {fmtPct(b300.alpha_annualized_pct, true)}
                                {typeof b300.alpha_tstat === 'number' && (
                                  <div className="text-[10px] text-ink-3">t={fmtNum(b300.alpha_tstat)}</div>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono text-ink-2">
                                {fmtPct(b1d.max_drawdown_pct)} / {fmtNum(b1d.calmar)}
                              </td>
                              <td className="px-3 py-2.5 text-right font-mono font-semibold text-ink">
                                {fmtNum(r.final_score)}
                              </td>
                              <td className="px-3 py-2.5 max-w-[240px]">
                                {r.recommended ? (
                                  <span className="inline-flex items-center gap-1 text-good font-semibold">
                                    <CheckCircle2 className="h-3.5 w-3.5" /> 推荐
                                  </span>
                                ) : (
                                  <div className="space-y-0.5">
                                    <span className="inline-flex items-center gap-1 text-ink-3 font-medium">
                                      <XCircle className="h-3.5 w-3.5 text-danger" /> 未过门禁
                                    </span>
                                    {Array.isArray(r.reject_reasons) && r.reject_reasons.length > 0 && (
                                      <div className="truncate text-[10px] text-ink-3" title={r.reject_reasons.join('；')}>
                                        {r.reject_reasons[0]}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              {/* Calibration Card */}
              {calibration.length > 0 && (
                <div className="rounded-card border border-border bg-surface p-4">
                  <h2 className="text-sm font-semibold text-ink">粗筛 vs 精测误差校准（finhub 60d vs 掘金 300s）</h2>
                  <p className="mt-0.5 text-[11px] text-ink-3">用于长期评估粗筛漏斗是否与掘金真实撮合结果一致，辅助迭代粗筛公式。</p>
                  <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5">
                    {calibration.slice(0, 10).map((c) => (
                      <div key={c.code} className="rounded-[8px] border border-border bg-surface-2/50 p-2.5 text-xs">
                        <div className="truncate font-semibold text-ink">{c.name || c.code}</div>
                        <div className="mt-1 flex items-center justify-between font-mono text-[11px]">
                          <span className="text-ink-3">粗 {fmtPct(c.stage1_return_pct, true)}</span>
                          <span className={pctTone(c.stage2_return_pct)}>精 {fmtPct(c.stage2_return_pct, true)}</span>
                        </div>
                        <div className={`mt-0.5 font-mono text-[10px] ${pctTone(c.diff_pct)}`}>
                          差值 {fmtPct(c.diff_pct, true)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* Tab 2: Paper-Track */}
      {tab === 'paper' && (
        <div className="space-y-4">
          {paperQ.isLoading ? (
            <StateLoading mode="cards" text="正在加载历史推荐复盘…" />
          ) : (
            <>
              <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                {(['1w', '4w', '12w'] as const).map((k) => {
                  const s = paperQ.data?.data?.summary?.[k] || {};
                  return (
                    <div key={k} className="rounded-card border border-border bg-surface p-4">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-ink">{k.replace('w', ' 周后')}复盘统计</span>
                        <Badge label={`已评估 ${s.evaluated_count ?? 0} / 待评估 ${s.pending_count ?? 0}`} tone="idle" />
                      </div>
                      <div className="mt-3 grid grid-cols-2 gap-2 text-xs">
                        <div>
                          <div className="text-[11px] text-ink-3">胜率</div>
                          <div className="font-mono text-base font-bold text-ink">{fmtPct(s.win_rate_pct)}</div>
                        </div>
                        <div>
                          <div className="text-[11px] text-ink-3">平均涨跌</div>
                          <div className={`font-mono text-base font-bold ${pctTone(s.avg_return_pct)}`}>
                            {fmtPct(s.avg_return_pct, true)}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-ink-3">平均超额(vs 300)</div>
                          <div className={`font-mono text-sm font-semibold ${pctTone(s.avg_excess_pct)}`}>
                            {fmtPct(s.avg_excess_pct, true)}
                          </div>
                        </div>
                        <div>
                          <div className="text-[11px] text-ink-3">破网率</div>
                          <div className="font-mono text-sm font-semibold text-ink-2">{fmtPct(s.band_break_rate_pct)}</div>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>

              <div className="flex items-center gap-1.5">
                {[
                  { val: 0, label: '全部周期' },
                  { val: 1, label: '1 周' },
                  { val: 4, label: '4 周' },
                  { val: 12, label: '12 周' },
                ].map((opt) => (
                  <button
                    key={opt.val}
                    type="button"
                    onClick={() => setHorizonFilter(opt.val)}
                    className={`rounded-full border px-3 py-1 text-xs font-medium ${
                      horizonFilter === opt.val
                        ? 'border-accent bg-accent-soft text-accent'
                        : 'border-border bg-surface text-ink-2 hover:bg-surface-2'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="rounded-card border border-border bg-surface overflow-hidden">
                {(paperQ.data?.data?.items || []).length === 0 ? (
                  <div className="p-6">
                    <StateEmpty
                      title="暂无历史推荐复盘记录"
                      desc="首批掘金推荐标的落库后，系统将自动跟踪其 1 周、4 周、12 周后的真实涨跌、超额收益与是否破网。"
                    />
                  </div>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-border bg-surface-2/60 text-ink-3">
                        <tr>
                          <th className="px-3.5 py-2.5">来源批次</th>
                          <th className="px-3 py-2.5">标的</th>
                          <th className="px-3 py-2.5">策略</th>
                          <th className="px-3 py-2.5">周期</th>
                          <th className="px-3 py-2.5 text-right">推荐价</th>
                          <th className="px-3 py-2.5 text-right">评估价</th>
                          <th className="px-3 py-2.5 text-right">区间收益</th>
                          <th className="px-3 py-2.5 text-right">超额(vs 300)</th>
                          <th className="px-3 py-2.5">状态</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60">
                        {(paperQ.data?.data?.items || []).map((it: any) => (
                          <tr key={`${it.source_batch_id}-${it.code}-${it.horizon_weeks}`}>
                            <td className="px-3.5 py-2 font-mono text-ink-2">{it.source_batch_id}</td>
                            <td className="px-3 py-2">
                              <div className="font-medium text-ink">{it.name || it.code}</div>
                              <div className="font-mono text-[10px] text-ink-3">{it.code}</div>
                            </td>
                            <td className="px-3 py-2 font-mono text-[11px] text-ink-2">{it.best_strategy || '—'}</td>
                            <td className="px-3 py-2">{it.horizon_weeks} 周</td>
                            <td className="px-3 py-2 text-right font-mono">{fmtNum(it.rec_price, 3)}</td>
                            <td className="px-3 py-2 text-right font-mono">{fmtNum(it.eval_price, 3)}</td>
                            <td className={`px-3 py-2 text-right font-mono ${pctTone(it.stock_return_pct)}`}>
                              {fmtPct(it.stock_return_pct, true)}
                            </td>
                            <td className={`px-3 py-2 text-right font-mono ${pctTone(it.excess_return_pct)}`}>
                              {fmtPct(it.excess_return_pct, true)}
                            </td>
                            <td className="px-3 py-2">
                              {it.status === 'evaluated' ? (
                                <Badge label={it.hit_band_break ? '已评估·曾破网' : '已评估'} tone={it.hit_band_break ? 'warn' : 'good'} />
                              ) : (
                                <Badge label="跟踪中" tone="idle" />
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      )}

      {/* Tab 3: Live Simulation Status */}
      {tab === 'sim' && (
        <div className="space-y-4">
          {simQ.isLoading ? (
            <StateLoading mode="cards" text="正在加载本地仿真挂机状态…" />
          ) : simItems.length === 0 ? (
            <StateEmpty
              title="尚未收到本地掘金仿真挂机快照"
              desc="在本机或小主机执行 `python -m worker report-sim`（或安装 `install_worker.ps1` 后工作日 15:10 自动上报）即可在此汇总查看。"
            />
          ) : (
            <div className="space-y-4">
              {/* Multi-Symbol Isolated Sim Summary Strip */}
              <div className="rounded-card border border-border bg-surface p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-xs font-semibold text-ink">多标的独立仿真汇总</div>
                  {(simSummary.isolated_count ?? 0) > 0 && (
                    <Badge label="独立子账本 · 互不干扰" tone="info" />
                  )}
                </div>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                  <div className="rounded-[8px] bg-surface-2/60 p-3">
                    <div className="text-[11px] text-ink-3">运行槽位</div>
                    <div className="mt-1 font-mono text-lg font-bold text-ink">
                      {simSummary.running_count ?? 0} / {simSummary.total_slots ?? simItems.length}
                    </div>
                    <div className="mt-0.5 text-[10px] text-ink-3">
                      {(simSummary.isolated_count ?? 0) > 0
                        ? `隔离 ${simSummary.isolated_count} 槽`
                        : '传统单账户快照'}
                    </div>
                  </div>
                  <div className="rounded-[8px] bg-surface-2/60 p-3">
                    <div className="text-[11px] text-ink-3">总分配预算</div>
                    <div className="mt-1 font-mono text-lg font-bold text-ink">
                      {fmtNum(simSummary.total_allocated_cash)}
                    </div>
                  </div>
                  <div className="rounded-[8px] bg-surface-2/60 p-3">
                    <div className="text-[11px] text-ink-3">合计净值</div>
                    <div className="mt-1 font-mono text-lg font-bold text-ink">
                      {fmtNum(simSummary.total_nav)}
                    </div>
                  </div>
                  <div className="rounded-[8px] bg-surface-2/60 p-3">
                    <div className="text-[11px] text-ink-3">合计累计收益 / 盈亏</div>
                    <div className={`mt-1 font-mono text-lg font-bold ${pctTone(simSummary.total_return_pct ?? simSummary.total_pnl)}`}>
                      {fmtPct(simSummary.total_return_pct, true)}
                    </div>
                    <div className={`mt-0.5 font-mono text-[11px] ${pctTone(simSummary.total_pnl)}`}>
                      {fmtSignedNum(simSummary.total_pnl)}
                    </div>
                  </div>
                  <div className="rounded-[8px] bg-surface-2/60 p-3">
                    <div className="text-[11px] text-ink-3">合计当日盈亏</div>
                    <div className={`mt-1 font-mono text-lg font-bold ${pctTone(simSummary.total_daily_pnl)}`}>
                      {fmtSignedNum(simSummary.total_daily_pnl)}
                    </div>
                    {(typeof simSummary.total_realized_pnl === 'number' || typeof simSummary.total_fees === 'number') && (
                      <div className="mt-0.5 font-mono text-[10px] text-ink-3">
                        已实现 {fmtSignedNum(simSummary.total_realized_pnl)} · 费 {fmtNum(simSummary.total_fees)}
                      </div>
                    )}
                  </div>
                </div>
              </div>

              {/* Multi-Symbol Comparison Table */}
              {simItems.length >= 2 && (
                <div className="rounded-card border border-border bg-surface overflow-hidden">
                  <div className="border-b border-border px-4 py-2.5">
                    <h3 className="text-xs font-semibold text-ink">多标的独立仿真横向对比表</h3>
                  </div>
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-border bg-surface-2/60 text-ink-3">
                        <tr>
                          <th className="px-3.5 py-2.5 font-semibold">标的 / 槽位</th>
                          <th className="px-3 py-2.5 font-semibold">资产类型</th>
                          <th className="px-3 py-2.5 font-semibold text-right">分配资金</th>
                          <th className="px-3 py-2.5 font-semibold text-right">独立净值</th>
                          <th className="px-3 py-2.5 font-semibold text-right">累计收益%</th>
                          <th className="px-3 py-2.5 font-semibold text-right">当日盈亏</th>
                          <th className="px-3 py-2.5 font-semibold text-right">已实现盈亏</th>
                          <th className="px-3 py-2.5 font-semibold text-right">累计费用</th>
                          <th className="px-3 py-2.5 font-semibold text-right">锚点 / 成交 / 拒单</th>
                          <th className="px-3 py-2.5 font-semibold">状态</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border/60 font-mono">
                        {simItems.map((s: any) => {
                          const h: Record<string, any> = s.health && typeof s.health === 'object' ? s.health : {};
                          const assetKey = typeof h.asset === 'string' ? h.asset : '';
                          const statusLabel =
                            s.status === 'running' ? '运行中' : s.status === 'warning' ? '告警' : s.status === 'error' ? '异常' : '空闲';
                          const statusTone: BadgeTone =
                            s.status === 'running' ? 'good' : s.status === 'warning' ? 'warn' : s.status === 'error' ? 'bad' : 'idle';
                          const hasAnchorOrCounts =
                            h.anchor !== undefined || h.fill_count !== undefined || h.reject_count !== undefined;
                          return (
                            <tr key={s.strategy_key} className="hover:bg-surface-2/50">
                              <td className="px-3.5 py-2.5 font-sans">
                                <div className="font-medium text-ink">{h.symbol || s.strategy_name}</div>
                                <div className="font-mono text-[10px] text-ink-3">
                                  {s.strategy_name}{s.strategy_key !== s.strategy_name ? ` (${s.strategy_key})` : ''}
                                </div>
                              </td>
                              <td className="px-3 py-2.5 font-sans">
                                {assetKey ? (
                                  <Badge label={ASSET_LABELS[assetKey] || assetKey} tone="idle" />
                                ) : (
                                  <span className="text-ink-3">—</span>
                                )}
                              </td>
                              <td className="px-3 py-2.5 text-right text-ink-2">{fmtNum(h.allocated_cash)}</td>
                              <td className="px-3 py-2.5 text-right font-semibold text-ink">{fmtNum(s.nav)}</td>
                              <td className={`px-3 py-2.5 text-right font-semibold ${pctTone(s.total_return_pct)}`}>
                                {fmtPct(s.total_return_pct, true)}
                              </td>
                              <td className={`px-3 py-2.5 text-right ${pctTone(s.daily_pnl)}`}>{fmtSignedNum(s.daily_pnl)}</td>
                              <td className={`px-3 py-2.5 text-right ${pctTone(h.realized_pnl)}`}>{fmtSignedNum(h.realized_pnl)}</td>
                              <td className="px-3 py-2.5 text-right text-ink-2">{fmtNum(h.total_fees)}</td>
                              <td className="px-3 py-2.5 text-right text-ink-2">
                                {hasAnchorOrCounts
                                  ? `${fmtNum(h.anchor, 3)} / ${h.fill_count ?? '—'} / ${h.reject_count ?? '—'}`
                                  : '—'}
                              </td>
                              <td className="px-3 py-2.5 font-sans">
                                <div className="flex flex-wrap items-center gap-1">
                                  <Badge label={statusLabel} tone={statusTone} />
                                  {s.stale && <Badge label="陈旧" tone="warn" />}
                                </div>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}

              {/* Slot Cards */}
              <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                {simItems.map((s: any) => {
                  const h: Record<string, any> = s.health && typeof s.health === 'object' ? s.health : {};
                  const assetKey = typeof h.asset === 'string' ? h.asset : '';
                  const isIsolated = h.slot_mode === 'isolated_subledger';
                  const hasMetaTags = Boolean(h.symbol || assetKey || isIsolated || h.batch_id || h.best_strategy);
                  const hasIsolatedMetrics =
                    typeof h.allocated_cash === 'number' ||
                    typeof h.realized_pnl === 'number' ||
                    typeof h.total_fees === 'number' ||
                    typeof h.anchor === 'number' ||
                    typeof h.fill_count === 'number' ||
                    typeof h.reject_count === 'number';
                  return (
                    <div key={s.strategy_key} className="rounded-card border border-border bg-surface p-4 space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <h3 className="text-sm font-semibold text-ink">{s.strategy_name}</h3>
                          <p className="mt-0.5 font-mono text-[11px] text-ink-3">
                            主机: {s.worker_host || '—'} · 快照时间: {s.as_of}
                          </p>
                          {hasMetaTags && (
                            <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                              {isIsolated && <Badge label="独立子账本" tone="info" />}
                              {h.symbol && <Badge label={String(h.symbol)} tone="idle" />}
                              {assetKey && <Badge label={ASSET_LABELS[assetKey] || assetKey} tone="idle" />}
                              {h.batch_id && (
                                <span className="font-mono text-[10px] text-ink-3">批次 {String(h.batch_id)}</span>
                              )}
                              {h.best_strategy && (
                                <span className="font-mono text-[10px] text-ink-3">策略 {String(h.best_strategy)}</span>
                              )}
                            </div>
                          )}
                        </div>
                        <div className="flex items-center gap-1.5">
                          {s.stale && <Badge label="心跳陈旧" tone="warn" />}
                          <Badge
                            label={s.status === 'running' ? '运行中' : s.status === 'warning' ? '告警' : s.status === 'error' ? '异常' : '空闲'}
                            tone={s.status === 'running' ? 'good' : s.status === 'warning' ? 'warn' : s.status === 'error' ? 'bad' : 'idle'}
                          />
                        </div>
                      </div>
                      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 text-xs">
                        <div className="rounded-[8px] bg-surface-2/60 p-2.5">
                          <div className="text-[11px] text-ink-3">总净值</div>
                          <div className="mt-0.5 font-mono font-bold text-ink">{fmtNum(s.nav)}</div>
                        </div>
                        <div className="rounded-[8px] bg-surface-2/60 p-2.5">
                          <div className="text-[11px] text-ink-3">累计收益</div>
                          <div className={`mt-0.5 font-mono font-bold ${pctTone(s.total_return_pct)}`}>
                            {fmtPct(s.total_return_pct, true)}
                          </div>
                        </div>
                        <div className="rounded-[8px] bg-surface-2/60 p-2.5">
                          <div className="text-[11px] text-ink-3">当日盈亏</div>
                          <div className={`mt-0.5 font-mono font-bold ${pctTone(s.daily_pnl)}`}>
                            {fmtSignedNum(s.daily_pnl)}
                          </div>
                        </div>
                        <div className="rounded-[8px] bg-surface-2/60 p-2.5">
                          <div className="text-[11px] text-ink-3">可用现金</div>
                          <div className="mt-0.5 font-mono font-bold text-ink">{fmtNum(s.cash)}</div>
                        </div>
                      </div>
                      {hasIsolatedMetrics && (
                        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 rounded-[8px] border border-border/80 bg-surface-2/30 px-3 py-2 text-[11px]">
                          {typeof h.allocated_cash === 'number' && (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-ink-3">分配资金</span>
                              <span className="font-mono text-ink">{fmtNum(h.allocated_cash)}</span>
                            </div>
                          )}
                          {typeof h.realized_pnl === 'number' && (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-ink-3">已实现</span>
                              <span className={`font-mono ${pctTone(h.realized_pnl)}`}>{fmtSignedNum(h.realized_pnl)}</span>
                            </div>
                          )}
                          {typeof h.total_fees === 'number' && (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-ink-3">累计费用</span>
                              <span className="font-mono text-ink">{fmtNum(h.total_fees)}</span>
                            </div>
                          )}
                          {typeof h.anchor === 'number' && (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-ink-3">锚点价</span>
                              <span className="font-mono text-ink">{fmtNum(h.anchor, 3)}</span>
                            </div>
                          )}
                          {(typeof h.fill_count === 'number' || typeof h.reject_count === 'number') && (
                            <div className="flex items-center justify-between gap-2">
                              <span className="text-ink-3">成交 / 拒单</span>
                              <span className="font-mono text-ink">{h.fill_count ?? '—'} / {h.reject_count ?? '—'}</span>
                            </div>
                          )}
                        </div>
                      )}
                      {Array.isArray(s.positions) && s.positions.length > 0 && (
                        <div className="overflow-x-auto rounded-[8px] border border-border">
                          <table className="w-full text-left text-xs">
                            <thead className="bg-surface-2/60 text-ink-3">
                              <tr>
                                <th className="px-3 py-1.5">标的</th>
                                <th className="px-3 py-1.5">角色</th>
                                <th className="px-3 py-1.5 text-right">总持仓</th>
                                <th className="px-3 py-1.5 text-right">可用(T+1)</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-border/60 font-mono">
                              {s.positions.map((p: any, idx: number) => (
                                <tr key={idx}>
                                  <td className="px-3 py-1.5 text-ink">{p.symbol}</td>
                                  <td className="px-3 py-1.5 text-ink-3">{p.role === 'cash_etf' ? '现金管理' : '核心标的'}</td>
                                  <td className="px-3 py-1.5 text-right">{p.volume}</td>
                                  <td className="px-3 py-1.5 text-right">{p.available}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Candidate Ablation & Attribution Drawer */}
      <Drawer
        open={Boolean(drawerCode)}
        title={drawerItem ? `${drawerItem.name || drawerItem.code} · 多策略消融与归因` : '加载中…'}
        subtitle={drawerItem ? `${drawerItem.code} · 批次 ${activeBatchId} · 最佳策略: ${drawerItem.attribution?.best_label || drawerItem.best_strategy || '—'}` : undefined}
        onClose={() => setDrawerCode(null)}
        widthClass="max-w-[780px]"
        foot={
          drawerItem ? (
            <div className="flex w-full items-center justify-between gap-2">
              <span className="font-mono text-[11px] text-ink-3">
                180d 回撤 {fmtPct(drawerItem.mdd_180d_pct)} · ADX14 {fmtNum(drawerItem.adx_14, 1)}
              </span>
              <div className="flex items-center gap-2">
                <Link
                  to={`/grid?code=${encodeURIComponent(drawerItem.code)}`}
                  className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs text-ink hover:bg-surface-2 hover:no-underline"
                >
                  <span>单票网格</span>
                  <ExternalLink className="h-3 w-3" />
                </Link>
                <Link
                  to={`/backtest?code=${encodeURIComponent(drawerItem.code)}`}
                  className="inline-flex items-center gap-1 rounded-control bg-accent px-2.5 py-1 text-xs text-white hover:bg-accent-hover hover:no-underline"
                >
                  <span>5m 回测</span>
                  <ExternalLink className="h-3 w-3" />
                </Link>
              </div>
            </div>
          ) : null
        }
      >
        {candQ.isLoading ? (
          <StateLoading mode="lines" text="正在加载多策略消融与净值曲线…" />
        ) : drawerItem ? (
          <div className="space-y-4">
            {/* Symbol Profile & Custom Ablation Plan */}
            {symbolProfile && (
              <div className="rounded-[8px] border border-border bg-surface-2/40 p-3 space-y-2.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-ink">标的画像与定制消融方案</h3>
                  {ablationPlan?.preset && (
                    <Badge label={String(ablationPlan.preset)} tone="info" />
                  )}
                </div>
                {Array.isArray(symbolProfile.traits) && symbolProfile.traits.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    {symbolProfile.traits.map((tag: unknown, idx: number) => (
                      <Badge
                        key={`${String(tag)}-${idx}`}
                        label={String(tag)}
                        tone={String(tag) === 'T+0' ? 'good' : 'idle'}
                      />
                    ))}
                  </div>
                )}
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 text-[11px]">
                  <div className="rounded-[6px] border border-border/80 bg-surface px-2 py-1.5">
                    <div className="text-[10px] text-ink-3">HV</div>
                    <div className="font-mono font-semibold text-ink">{fmtPct(symbolProfile.vol_ann)}</div>
                  </div>
                  <div className="rounded-[6px] border border-border/80 bg-surface px-2 py-1.5">
                    <div className="text-[10px] text-ink-3">ATR%</div>
                    <div className="font-mono font-semibold text-ink">{fmtPct(symbolProfile.atr_pct)}</div>
                  </div>
                  <div className="rounded-[6px] border border-border/80 bg-surface px-2 py-1.5">
                    <div className="text-[10px] text-ink-3">Hurst</div>
                    <div className="font-mono font-semibold text-ink">{fmtNum(symbolProfile.hurst, 3)}</div>
                  </div>
                  <div className="rounded-[6px] border border-border/80 bg-surface px-2 py-1.5">
                    <div className="text-[10px] text-ink-3">ADX14</div>
                    <div className="font-mono font-semibold text-ink">{fmtNum(symbolProfile.adx ?? drawerItem.adx_14, 1)}</div>
                  </div>
                  <div className="rounded-[6px] border border-border/80 bg-surface px-2 py-1.5">
                    <div className="text-[10px] text-ink-3">半衰期</div>
                    <div className="font-mono font-semibold text-ink">
                      {typeof symbolProfile.half_life === 'number' && Number.isFinite(symbolProfile.half_life)
                        ? `${fmtNum(symbolProfile.half_life, 1)}d`
                        : '—'}
                    </div>
                  </div>
                </div>
                {ablationPlan?.rationale && (
                  <p className="text-[11px] leading-relaxed text-ink-2">
                    {String(ablationPlan.rationale)}
                  </p>
                )}
              </div>
            )}

            {/* Isolated Single-Factor Marginal Contribution */}
            {factorContribs.length > 0 && (
              <div className="space-y-2">
                <h3 className="text-xs font-semibold text-ink">单因子边际贡献拆解</h3>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {factorContribs.map((fc: any, idx: number) => {
                    const verdict = resolveFactorVerdict(fc && typeof fc === 'object' ? fc : {});
                    return (
                      <div
                        key={String(fc?.factor || fc?.label || idx)}
                        className="rounded-[8px] border border-border bg-surface p-2.5 space-y-1.5 text-[11px]"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="truncate font-medium text-ink">{fc?.label || fc?.factor || '—'}</span>
                          <Badge label={verdict.label} tone={verdict.tone} />
                        </div>
                        <div className="grid grid-cols-3 gap-1 font-mono text-[10px]">
                          <div>
                            <div className="text-ink-3 font-sans">Δ收益</div>
                            <div className={`font-semibold ${pctTone(fc?.delta_ret_pct)}`}>
                              {fmtPct(fc?.delta_ret_pct, true)}
                            </div>
                          </div>
                          <div>
                            <div className="text-ink-3 font-sans">Δ回撤</div>
                            <div className={`font-semibold ${pctTone(fc?.delta_mdd_pct)}`}>
                              {fmtPct(fc?.delta_mdd_pct, true)}
                            </div>
                          </div>
                          <div>
                            <div className="text-ink-3 font-sans">ΔSharpe</div>
                            <div className={`font-semibold ${pctTone(fc?.delta_sharpe)}`}>
                              {fmtSignedNum(fc?.delta_sharpe, 2)}
                            </div>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}

            {/* Multi-strategy ablation matrix */}
            <div className="space-y-2">
              <h3 className="text-xs font-semibold text-ink">多策略家族横评与消融增量 (300s / 1d)</h3>
              <div className="overflow-x-auto rounded-[8px] border border-border">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-surface-2/60 text-ink-3">
                    <tr>
                      <th className="px-2.5 py-2">策略档位</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">300s 校准收益</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">Δ收益 / Δ回撤</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">回撤</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">Sharpe</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">Alpha</th>
                      <th className="px-2 py-2 text-right whitespace-nowrap">1d Calmar</th>
                      <th className="px-2 py-2 whitespace-nowrap">门禁</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60 font-mono">
                    {(drawerItem.ablation || []).map((ab: any) => {
                      const groupBadge = resolveGroupBadge(ab.group, ab.is_baseline);
                      return (
                        <tr key={ab.variant} className={ab.variant === drawerItem.best_strategy ? 'bg-accent-soft/40' : ''}>
                          <td className="px-2.5 py-2 font-sans">
                            <div className="font-medium text-ink">{ab.label || ab.variant}</div>
                            {groupBadge && (
                              <span className={`mt-0.5 inline-block rounded border px-1.5 py-0 text-[10px] font-medium leading-tight ${groupBadge.cls}`}>
                                {groupBadge.label}
                              </span>
                            )}
                          </td>
                          {ab.status === 'failed' ? (
                            <td colSpan={7} className="px-2 py-2 text-danger font-sans">失败：{ab.error || '回测异常'}</td>
                          ) : (
                            <>
                              <td className={`px-2 py-2 text-right whitespace-nowrap ${pctTone(ab.adj_ret_300s_pct)}`}>{fmtPct(ab.adj_ret_300s_pct, true)}</td>
                              <td className="px-2 py-2 text-right whitespace-nowrap">
                                {ab.is_baseline ? (
                                  '—'
                                ) : (
                                  <div className="space-y-0.5">
                                    <div className={pctTone(ab.delta_ret_pct)}>{fmtPct(ab.delta_ret_pct, true)}</div>
                                    {typeof ab.delta_mdd_pct === 'number' && Number.isFinite(ab.delta_mdd_pct) && (
                                      <div className={`text-[10px] ${pctTone(ab.delta_mdd_pct)}`}>
                                        回撤 {fmtPct(ab.delta_mdd_pct, true)}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </td>
                              <td className="px-2 py-2 text-right whitespace-nowrap text-down">{fmtPct(ab.mdd_300s_pct)}</td>
                              <td className="px-2 py-2 text-right whitespace-nowrap">{fmtNum(ab.sharpe_300s)}</td>
                              <td className={`px-2 py-2 text-right whitespace-nowrap ${pctTone(ab.alpha_300s_pct)}`}>{fmtPct(ab.alpha_300s_pct, true)}</td>
                              <td className="px-2 py-2 text-right whitespace-nowrap">{fmtNum(ab.calmar_1d)}</td>
                              <td className="px-2 py-2 font-sans whitespace-nowrap">
                                {ab.passed_gates ? <Badge label="通过" tone="good" /> : <Badge label="淘汰" tone="idle" />}
                              </td>
                            </>
                          )}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Equity Curve Chart */}
            {equitySeries.length >= 2 && (
              <div className="space-y-2">
                <h3 className="text-xs font-semibold text-ink">最佳策略净值 vs Buy &amp; Hold（300s 日末对齐）</h3>
                <div className="rounded-[8px] border border-border p-2">
                  <BaseEChart
                    height={250}
                    ariaLabel="最佳策略与基准净值曲线"
                    buildOption={(pal) => ({
                      tooltip: { trigger: 'axis', backgroundColor: pal.tooltipBg, textStyle: { color: pal.text, fontSize: 11 } },
                      legend: { data: ['策略净值', 'Buy&Hold 基准', '回撤(%)'], textStyle: { color: pal.text2, fontSize: 11 } },
                      grid: [
                        { left: 46, right: 44, top: 30, height: '52%' },
                        { left: 46, right: 44, top: '76%', height: '16%' },
                      ],
                      xAxis: [
                        { type: 'category', data: equitySeries.map((x) => x.date), axisLabel: { show: false } },
                        { type: 'category', gridIndex: 1, data: equitySeries.map((x) => x.date), axisLabel: { color: pal.text3, fontSize: 10 } },
                      ],
                      yAxis: [
                        { type: 'value', scale: true, axisLabel: { color: pal.text3, fontSize: 10 }, splitLine: { lineStyle: { color: pal.border } } },
                        { type: 'value', gridIndex: 1, axisLabel: { color: pal.text3, fontSize: 10 }, splitLine: { lineStyle: { color: pal.border } } },
                      ],
                      series: [
                        {
                          name: '策略净值',
                          type: 'line',
                          showSymbol: false,
                          data: equitySeries.map((x) => x.strategy_nav),
                          lineStyle: { color: pal.accent, width: 2 },
                        },
                        {
                          name: 'Buy&Hold 基准',
                          type: 'line',
                          showSymbol: false,
                          data: equitySeries.map((x) => x.benchmark_nav),
                          lineStyle: { color: pal.text3, width: 1.5, type: 'dashed' },
                        },
                        {
                          name: '回撤(%)',
                          type: 'line',
                          xAxisIndex: 1,
                          yAxisIndex: 1,
                          showSymbol: false,
                          data: equitySeries.map((x) => x.drawdown_pct),
                          lineStyle: { color: pal.down, width: 1 },
                          areaStyle: { color: pal.down, opacity: 0.2 },
                        },
                      ],
                    })}
                  />
                </div>
              </div>
            )}

            {/* Real Cost Audit & Attribution */}
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded-[8px] border border-border bg-surface-2/40 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-ink">国盛掘金实盘费率精算 (300s)</div>
                <div className="flex justify-between"><span className="text-ink-3">真实佣金 (触发免5最低1元)</span><span className="font-mono">{fmtNum(best300.real_commission)} 元 ({best300.min_commission_hits ?? 0} 笔)</span></div>
                <div className="flex justify-between"><span className="text-ink-3">过户费 / 印花税</span><span className="font-mono">{fmtNum(best300.real_transfer_fee)} / {fmtNum(best300.real_stamp_duty)}</span></div>
                <div className="flex justify-between"><span className="text-ink-3">等效单边显性费率</span><span className="font-mono">万 {fmtNum(best300.effective_explicit_fee_bps, 3)}</span></div>
                <div className="flex justify-between"><span className="text-ink-3">1跳盘口点差估算</span><span className="font-mono">{fmtNum(best300.estimated_1tick_spread_cost)} 元</span></div>
                <div className="flex justify-between"><span className="text-ink-3">校准后净值 / 收益</span><span className={`font-mono font-semibold ${pctTone(best300.adjusted_total_return_pct)}`}>{fmtNum(best300.adjusted_final_nav)} ({fmtPct(best300.adjusted_total_return_pct, true)})</span></div>
              </div>

              <div className="rounded-[8px] border border-border bg-surface-2/40 p-3 text-xs space-y-1.5">
                <div className="font-semibold text-ink">Alpha / Beta 与跨周期表现</div>
                <div className="flex justify-between"><span className="text-ink-3">年化 Alpha (t / p)</span><span className="font-mono">{fmtPct(best300.alpha_annualized_pct, true)} ({fmtNum(best300.alpha_tstat)} / {fmtNum(best300.alpha_pvalue, 3)})</span></div>
                <div className="flex justify-between"><span className="text-ink-3">Beta / 信息比率 IR</span><span className="font-mono">{fmtNum(best300.beta)} / {fmtNum(best300.information_ratio)}</span></div>
                <div className="flex justify-between"><span className="text-ink-3">上涨 / 下跌日捕获率</span><span className="font-mono">{fmtNum(best300.up_market_capture)} / {fmtNum(best300.down_market_capture)}</span></div>
                <div className="flex justify-between"><span className="text-ink-3">1d 近3年收益 / 回撤</span><span className="font-mono">{fmtPct(best1d.adjusted_total_return_pct, true)} / {fmtPct(best1d.max_drawdown_pct)}</span></div>
                <div className="flex justify-between"><span className="text-ink-3">平均持仓时长 / 轮次</span><span className="font-mono">{fmtNum(best300.avg_holding_hours, 1)}h / {best300.closed_round_trips ?? 0} 笔</span></div>
              </div>
            </div>
          </div>
        ) : null}
      </Drawer>
    </div>
  );
}
