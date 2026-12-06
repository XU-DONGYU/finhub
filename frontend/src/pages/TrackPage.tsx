import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Search } from 'lucide-react';
import { api } from '@/lib/api';
import { arr, dateFull, int, isNum, isObj, MISSING, obj, sharesYi, signedRatioPct } from '@/lib/format';
import { memoryFor } from '@/lib/memory';
import { useGlobalState } from '@/hooks/useGlobalState';
import { Badge, BadgeTone } from '@/components/ui/Badge';
import { SectionCard, SourceFoot } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { ForceDef, MainForceTrendChart } from '@/components/charts/MainForceTrendChart';

export interface TrackPageProps {
  readonly title?: string;
}

const RANGE_OPTIONS = [
  { key: 20, label: '近 20 日' },
  { key: 60, label: '近 60 日' },
  { key: 120, label: '近 120 日' },
];

const SYNC_EMPTY_HINT =
  '当前数据库还没有 ETF 份额或龙虎榜同步记录。请前往「数据与任务」（#/ops）执行「主力追踪同步 / 全量同步」，或在命令行运行 python -m finhub.cli sync track 后刷新。';

function signedYi(value: unknown): string {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + (value / 1e8).toFixed(2);
}

function toneTextCls(value: unknown): string {
  if (!isNum(value)) return '';
  return value > 0 ? 'text-up' : value < 0 ? 'text-down' : '';
}

function statusTone(tag: string): BadgeTone {
  if (!tag) return 'idle';
  if (/护盘|净买|积极|活跃|流入|申购/.test(tag)) return 'up';
  if (/流出|赎回|净卖|减仓|撤离/.test(tag)) return 'down';
  return 'idle';
}

function nationalTeamGuidance(tag: string, winNet: unknown): { label: string; tone: BadgeTone; desc: string } {
  const net = isNum(winNet) ? Number(winNet) : 0;
  if (/护盘|净买|积极|流入|申购/.test(tag) || net > 5e8) {
    return {
      label: '承接偏强 · 适合维持/建网',
      tone: 'good',
      desc: '核心宽基 ETF 呈净申购托底，网格下沿承接力较强，可按正常节奏维持或逢低分批建仓。',
    };
  }
  if (/流出|赎回|净卖|减仓|撤离/.test(tag) || net < -5e8) {
    return {
      label: '资金偏流出 · 控仓留缓冲',
      tone: 'warn',
      desc: '核心宽基 ETF 阶段性净赎回，宜适当放宽下沿或控制底仓，防单边阴跌连续吃格。',
    };
  }
  return {
    label: '动向平稳 · 看标的水位',
    tone: 'info',
    desc: '国家队申赎处于常态区间，按标的自身波动率、网格间距与当前分位执行即可。',
  };
}

export function TrackPage(_props: Readonly<TrackPageProps>) {
  const navigate = useNavigate();
  const { setGlobalDates } = useGlobalState();
  const store = useMemo(() => memoryFor('track'), []);

  const [date, setDate] = useState<string>(() => store.text('tf-date', ''));
  const [days, setDays] = useState<number>(() => {
    const d = store.number('tf-range', 60);
    return RANGE_OPTIONS.some((o) => o.key === d) ? d : 60;
  });
  const [showOtherForces, setShowOtherForces] = useState<boolean>(() => store.text('tf-show-others', '0') === '1');
  const [selectedForce, setSelectedForce] = useState<string>(() => store.text('tf-force', 'national_team') || 'national_team');
  const [showBenchmark, setShowBenchmark] = useState<boolean>(() => store.text('tf-bench', '1') !== '0');
  const [showMethod, setShowMethod] = useState<boolean>(() => store.text('tf-method', '0') === '1');
  const [detailTab, setDetailTab] = useState<'etf' | 'dragon'>(() => (store.text('tf-detail-tab', 'etf') === 'dragon' ? 'dragon' : 'etf'));
  const [search, setSearch] = useState('');

  const effectiveForce = showOtherForces ? selectedForce : 'national_team';
  const effectiveDetailTab: 'etf' | 'dragon' = showOtherForces ? detailTab : 'etf';

  const query = useQuery({
    queryKey: ['track', 'main-force', days, date],
    queryFn: ({ signal }) => api.trackMainForce({ days, ...(date ? { date } : {}) }, { signal }),
    staleTime: 30_000,
    placeholderData: (prev) => prev,
  });

  const data = isObj(query.data?.data) ? query.data.data : null;

  useEffect(() => {
    if (data?.date) {
      setGlobalDates({ track: String(data.date) });
    }
  }, [data?.date, setGlobalDates]);

  const notSynced = Boolean(
    data &&
      (data.has_sync === false ||
        data.has_data === false ||
        (!arr(data.dates).length && !arr(data.forces).length)),
  );

  const defs = arr<ForceDef & { institutions?: string; method?: string; badge?: string; name?: string }>(data?.definitions);
  const activeDef = defs.find((d) => d.id === effectiveForce) || null;
  const forces = arr<Record<string, unknown>>(data?.forces);
  const nationalForce = forces.find((f) => String(f.id || '') === 'national_team') || forces[0] || null;
  const otherForces = forces.filter((f) => String(f.id || '') !== String(nationalForce?.id || 'national_team'));
  const sources = isObj(data?.sources) ? (data!.sources as { etf?: boolean; dragon?: boolean }) : null;
  const etfSynced = !sources || sources.etf !== false;
  const dragonSynced = !sources || sources.dragon !== false;

  const missingSources: string[] = [];
  if (sources && !notSynced) {
    if (!etfSynced) missingSources.push('ETF 份额');
    if (!dragonSynced) missingSources.push('龙虎榜');
  }

  const forceSourceMissing = (fid: string) => {
    if (!sources) return false;
    if (fid === 'national_team' || fid === 'bank_insurer') return !etfSynced;
    if (fid === 'hot_money') return !dragonSynced;
    return false;
  };

  const syncEmptyPanel = (
    <StateEmpty
      title="尚未同步主力追踪数据"
      desc={SYNC_EMPTY_HINT}
      actions={[
        { label: '前往数据与任务', onClick: () => navigate('/ops'), primary: true },
        { label: '重新加载', onClick: () => query.refetch() },
      ]}
    />
  );

  const allClues = arr<Record<string, unknown>>(data?.clues);
  const filteredClues = effectiveForce === 'all' ? allClues : allClues.filter((c) => c.force_id === effectiveForce);
  const series = obj(data?.series);

  const kw = search.trim().toLowerCase();
  const etfRows = useMemo(() => {
    let list = arr<Record<string, unknown>>(data?.etf_items).slice();
    if (effectiveForce !== 'all') list = list.filter((r) => r.force_id === effectiveForce);
    if (kw) list = list.filter((r) => String(r.code || '').toLowerCase().includes(kw) || String(r.name || '').toLowerCase().includes(kw));
    return list.sort((a, b) => Math.abs(Number(b.amount_est || 0)) - Math.abs(Number(a.amount_est || 0)));
  }, [data?.etf_items, effectiveForce, kw]);

  const dragonRows = useMemo(() => {
    let list = arr<Record<string, unknown>>(data?.dragon_items).slice();
    if (effectiveForce === 'institution' || effectiveForce === 'hot_money') {
      list = list.filter((r) => arr(r.force_ids).includes(effectiveForce));
    } else if (effectiveForce === 'national_team' || effectiveForce === 'bank_insurer') {
      list = [];
    }
    if (kw) list = list.filter((r) => String(r.code || '').toLowerCase().includes(kw) || String(r.name || '').toLowerCase().includes(kw));
    return list.sort((a, b) => Math.abs(Number(b.net_buy || 0)) - Math.abs(Number(a.net_buy || 0)));
  }, [data?.dragon_items, effectiveForce, kw]);

  const etfCols: TableColumn<Record<string, unknown>>[] = [
    { key: 'code', label: '代码', render: (r) => <span className="font-mono text-accent">{String(r.code || MISSING)}</span> },
    { key: 'name', label: 'ETF 名称', render: (r) => <span className="font-medium text-ink">{String(r.name || MISSING)}</span> },
    { key: 'group_name', label: '指数组', render: (r) => String(r.group_name || r.group_id || MISSING) },
    {
      key: 'force_name',
      label: '归因主力',
      render: (r) => (
        <div className="flex items-center gap-1.5">
          <Badge label={String(r.force_name || MISSING)} tone={r.force_id === 'national_team' ? 'up' : 'idle'} />
          {Boolean(r.force_reason) && <span className="text-[11px] text-ink-3">{String(r.force_reason)}</span>}
        </div>
      ),
    },
    { key: 'amount_est', label: '估算净申赎(亿)', align: 'right', render: (r) => <span className={toneTextCls(r.amount_est)}>{signedYi(r.amount_est)}</span> },
    { key: 'delta_s', label: '份额变化(亿份)', align: 'right', render: (r) => (isNum(r.delta_s) ? (r.delta_s > 0 ? '+' : '') + sharesYi(r.delta_s, 2) : MISSING) },
    { key: 'r', label: '份额变动率', align: 'right', render: (r) => <span className={toneTextCls(r.r)}>{signedRatioPct(r.r, 2)}</span> },
    { key: 'z', label: 'z-score', align: 'right', render: (r) => (isNum(r.z) ? (r.z as number).toFixed(1) : MISSING) },
  ];

  const dragonCols: TableColumn<Record<string, unknown>>[] = [
    { key: 'code', label: '代码', render: (r) => <span className="font-mono text-accent">{String(r.code || MISSING)}</span> },
    { key: 'name', label: '名称', render: (r) => <span className="font-medium text-ink">{String(r.name || MISSING)}</span> },
    {
      key: 'change_pct',
      label: '涨跌幅',
      align: 'right',
      render: (r) => (isNum(r.change_pct) ? <span className={toneTextCls(r.change_pct)}>{(r.change_pct > 0 ? '+' : '') + (r.change_pct as number).toFixed(2) + '%'}</span> : MISSING),
    },
    { key: 'net_buy', label: '龙虎榜净买(亿)', align: 'right', render: (r) => <span className={toneTextCls(r.net_buy)}>{signedYi(r.net_buy)}</span> },
    { key: 'org_net_buy', label: '机构席位(亿)', align: 'right', render: (r) => <span className={toneTextCls(r.org_net_buy)}>{signedYi(r.org_net_buy)}</span> },
    { key: 'hot_money_net_buy', label: '游资席位(亿)', align: 'right', render: (r) => <span className={toneTextCls(r.hot_money_net_buy)}>{signedYi(r.hot_money_net_buy)}</span> },
    { key: 'reason', label: '上榜原因', render: (r) => <span className="text-ink-2">{String(r.reason || MISSING)}</span> },
  ];

  const datesList = arr<string>(data?.dates);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-ink">国家队资金流向</h1>
          <p className="text-xs text-ink-3">核心宽基 ETF 一级市场净申赎归因 · 默认聚焦国家队，可按需展开其余主力与龙虎榜</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-expanded={showOtherForces}
            onClick={() => {
              const next = !showOtherForces;
              setShowOtherForces(next);
              store.save('tf-show-others', next ? '1' : '0');
            }}
            className={`rounded-control border px-3 py-1.5 text-xs font-medium transition-colors ${
              showOtherForces ? 'border-accent bg-accent-soft text-accent' : 'border-border-strong bg-surface text-ink hover:bg-surface-2'
            }`}
          >
            {showOtherForces ? '收起其余主力与龙虎榜' : '展开其余主力与龙虎榜'}
          </button>
          <button
            type="button"
            onClick={() => {
              const next = !showMethod;
              setShowMethod(next);
              store.save('tf-method', next ? '1' : '0');
            }}
            className={`rounded-control border px-3 py-1.5 text-xs font-medium transition-colors ${
              showMethod ? 'border-accent bg-accent-soft text-accent' : 'border-border-strong bg-surface text-ink hover:bg-surface-2'
            }`}
          >
            {showMethod ? '收起主力定义' : '主力定义与追踪方法'}
          </button>
        </div>
      </div>

      {showMethod && defs.length > 0 && (
        <SectionCard
          title="主力定义与公开数据归因方法"
          subtitle="注：公开日频数据无法直接穿透持有人账户，以下分类为基于资金属性与交易行为的量化归因估算。"
        >
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
            {defs.map((d) => (
              <div key={d.id} className="rounded-[8px] border border-border bg-surface-2/50 p-3 text-xs space-y-1.5" style={{ borderTopWidth: '3px', borderTopColor: d.color || 'var(--accent)' }}>
                <div className="flex items-center justify-between gap-2">
                  <b className="text-ink">{d.name}</b>
                  <Badge label={d.badge || '归因'} tone="idle" />
                </div>
                <p className="text-ink-2"><b>代表机构：</b>{d.institutions}</p>
                <p className="text-ink-3 leading-relaxed"><b>追踪方法：</b>{d.method}</p>
              </div>
            ))}
          </div>
        </SectionCard>
      )}

      {/* Toolbar */}
      <SectionCard bodyClassName="flex flex-wrap items-center justify-between gap-3 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 text-xs">
            <label htmlFor="tf-date" className="font-medium text-ink-2">交易日</label>
            <select
              id="tf-date"
              disabled={!datesList.length}
              value={datesList.includes(date) ? date : String(data?.date || date)}
              onChange={(e) => {
                setDate(e.target.value);
                store.save('tf-date', e.target.value);
              }}
              className="h-8 rounded-control border border-border-strong bg-surface px-2 font-mono text-xs text-ink"
            >
              {!datesList.length ? (
                <option>{query.isLoading ? '加载中…' : '暂无交易日'}</option>
              ) : (
                datesList.map((d) => <option key={d} value={d}>{dateFull(d)}</option>)
              )}
            </select>
          </div>

          <div className="inline-flex rounded-control border border-border bg-surface-2 p-0.5 text-xs">
            {RANGE_OPTIONS.map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => {
                  setDays(opt.key);
                  store.save('tf-range', opt.key);
                }}
                className={`rounded-[4px] px-2.5 py-1 font-medium transition-colors ${
                  days === opt.key ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            aria-pressed={showBenchmark}
            onClick={() => {
              const next = !showBenchmark;
              setShowBenchmark(next);
              store.save('tf-bench', next ? '1' : '0');
            }}
            className={`h-8 rounded-control border px-3 text-xs font-medium transition-colors ${
              showBenchmark ? 'border-accent bg-accent text-white' : 'border-border-strong bg-surface text-ink-2 hover:text-ink'
            }`}
          >
            {showBenchmark ? '✓ 叠加沪深300' : '叠加沪深300'}
          </button>
        </div>

        <div className="flex items-center gap-2 text-xs">
          {!showOtherForces ? (
            <span className="text-ink-3">当前聚焦：国家队核心宽基 ETF 净申赎</span>
          ) : activeDef ? (
            <>
              <span className="text-ink-2">
                当前筛选：<b style={{ color: activeDef.color }}>{activeDef.short_name}</b>
              </span>
              <button
                type="button"
                onClick={() => {
                  setSelectedForce('all');
                  store.save('tf-force', 'all');
                }}
                className="rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-2"
              >
                查看全部主力
              </button>
            </>
          ) : (
            <span className="text-ink-3">点击下方主力卡片可联动筛选图表与明细</span>
          )}
        </div>
      </SectionCard>

      {missingSources.length > 0 && (
        <InlineNotice tone="warn">
          当前仅同步了部分数据源：<b>{missingSources.join('、')}</b> 尚未同步，相关主力卡片与明细可能为空，请前往「数据与任务」补齐同步。
        </InlineNotice>
      )}

      {/* Main Force KPI Cards: National Team Hero + optional collapsed forces */}
      {query.isLoading && !data ? (
        <SectionCard title="国家队资金动向总览"><StateLoading mode="cards" text="正在归因国家队资金流…" /></SectionCard>
      ) : query.isError && !data ? (
        <SectionCard title="国家队资金动向总览"><StateError error={query.error} title="主力数据加载失败" onRetry={() => query.refetch()} /></SectionCard>
      ) : notSynced ? (
        <SectionCard title="国家队资金动向总览">{syncEmptyPanel}</SectionCard>
      ) : (
        <div className={`space-y-3 transition-opacity ${query.isFetching ? 'opacity-75' : ''}`}>
          {nationalForce && (() => {
            const fid = String(nationalForce.id || 'national_team');
            const selected = effectiveForce === fid;
            const srcMissing = forceSourceMissing(fid);
            const winDays = Number(nationalForce.window_days || data?.window_days || days);
            const winNet = nationalForce.window_net_amount !== undefined ? nationalForce.window_net_amount : nationalForce.net_amount;
            const winCount = nationalForce.window_active_count !== undefined ? nationalForce.window_active_count : nationalForce.active_count;
            const winTag = String(nationalForce.window_status_tag || nationalForce.status_tag || '平稳');
            const guidance = nationalTeamGuidance(winTag, winNet);
            return (
              <div
                style={{ borderTopWidth: '3px', borderTopColor: String(nationalForce.color || 'var(--accent)') }}
                className={`rounded-card border bg-surface p-4 shadow-card transition-all ${
                  showOtherForces && selected ? 'border-accent ring-2 ring-accent/25' : 'border-border'
                }`}
              >
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1.2fr_1fr_1.4fr] lg:items-center">
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-base font-bold text-ink">{String(nationalForce.name || '国家队')}</span>
                      {srcMissing ? (
                        <Badge label="数据源未同步" tone="warn" />
                      ) : (
                        <Badge label={winTag} tone={statusTone(winTag)} />
                      )}
                      {showOtherForces && (
                        <button
                          type="button"
                          onClick={() => {
                            const next = selectedForce === fid ? 'all' : fid;
                            setSelectedForce(next);
                            store.save('tf-force', next);
                          }}
                          className="rounded-control border border-border-strong px-2 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-surface-2 hover:text-ink"
                        >
                          {selectedForce === fid ? '已选中（点击看全部）' : '只看国家队'}
                        </button>
                      )}
                    </div>
                    <p className="text-xs text-ink-3">{String(nationalForce.institutions || '')}</p>
                    <p className="text-[11px] text-ink-3">
                      活跃宽基 ETF <b className="font-mono text-ink">{int(winCount || 0)}</b> 只 · 截至 {dateFull(data?.date)}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-baseline gap-6">
                    <div>
                      <div className="text-[11px] text-ink-3">近 {winDays} 日累计净申赎</div>
                      <div className={`font-mono text-2xl font-bold ${srcMissing ? 'text-ink-3' : toneTextCls(winNet)}`}>
                        {srcMissing ? MISSING : signedYi(winNet)}
                        <span className="ml-1 text-xs font-normal text-ink-3">亿元</span>
                      </div>
                    </div>
                    <div>
                      <div className="text-[11px] text-ink-3">最新交易日</div>
                      <div className={`font-mono text-base font-semibold ${srcMissing ? 'text-ink-3' : toneTextCls(nationalForce.net_amount)}`}>
                        {srcMissing ? MISSING : `${signedYi(nationalForce.net_amount)} 亿`}
                      </div>
                    </div>
                  </div>

                  <div className="rounded-[8px] border border-border bg-surface-2/60 p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-ink">网格操作水温参考</span>
                      <Badge label={srcMissing ? '待同步' : guidance.label} tone={srcMissing ? 'idle' : guidance.tone} />
                    </div>
                    <p className="text-ink-2 leading-relaxed">
                      {srcMissing ? '请前往「数据与任务」同步 ETF 份额数据后再查看国家队水温提示。' : guidance.desc}
                    </p>
                  </div>
                </div>
              </div>
            );
          })()}

          {showOtherForces && otherForces.length > 0 && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {otherForces.map((f) => {
                const fid = String(f.id || '');
                const selected = selectedForce === fid;
                const srcMissing = forceSourceMissing(fid);
                const winDays = Number(f.window_days || data?.window_days || days);
                const winNet = f.window_net_amount !== undefined ? f.window_net_amount : f.net_amount;
                const winEtf = f.window_etf_amount !== undefined ? f.window_etf_amount : f.etf_amount;
                const winDt = f.window_dt_amount !== undefined ? f.window_dt_amount : f.dt_amount;
                const winCount = f.window_active_count !== undefined ? f.window_active_count : f.active_count;
                const winTag = String(f.window_status_tag || f.status_tag || '平稳');
                return (
                  <button
                    key={fid}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => {
                      const next = selected ? 'all' : fid;
                      setSelectedForce(next);
                      store.save('tf-force', next);
                    }}
                    style={{ borderTopWidth: '3px', borderTopColor: String(f.color || 'var(--accent)') }}
                    className={`text-left rounded-card border bg-surface p-4 shadow-card transition-all ${
                      selected ? 'border-accent ring-2 ring-accent/25' : 'border-border hover:border-border-strong'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-sm font-semibold text-ink">{String(f.name || '')}</div>
                        <div className="text-[11px] text-ink-3 mt-0.5">{String(f.institutions || '')}</div>
                      </div>
                      {srcMissing ? (
                        <Badge label="数据源未同步" tone="warn" />
                      ) : (
                        <Badge label={winTag} tone={statusTone(winTag)} />
                      )}
                    </div>
                    <div className="mt-3 flex items-baseline justify-between gap-2">
                      <div>
                        <div className={`font-mono text-xl font-bold ${srcMissing ? 'text-ink-3' : toneTextCls(winNet)}`}>
                          {srcMissing ? MISSING : signedYi(winNet)}
                          <span className="ml-1 text-xs font-normal text-ink-3">亿元</span>
                        </div>
                        <div className="text-[10px] text-ink-3 mt-0.5">
                          近{winDays}日累计 · 截至 {dateFull(data?.date)}
                        </div>
                      </div>
                      <div className="text-right text-[11px] text-ink-3">
                        <div>
                          当日 <b className={`font-mono ${srcMissing ? '' : toneTextCls(f.net_amount)}`}>{srcMissing ? MISSING : `${signedYi(f.net_amount)}亿`}</b>
                        </div>
                      </div>
                    </div>
                    <div className="mt-2 pt-2 border-t border-border/60 flex items-center justify-between text-[11px] text-ink-3">
                      <span>
                        {srcMissing
                          ? `需同步 ${missingSources.join('、')}`
                          : [
                              fid !== 'hot_money' ? `ETF ${signedYi(winEtf)}亿` : '',
                              fid === 'institution' || fid === 'hot_money' ? `龙虎榜 ${signedYi(winDt)}亿` : '',
                            ]
                              .filter(Boolean)
                              .join(' · ')}
                      </span>
                      <span>活跃 {int(winCount || 0)} 标的</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Middle Split: Trend Chart + Clues Feed */}
      {!notSynced && data && (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1.45fr_1fr]">
          <SectionCard
            title={activeDef ? `${activeDef.short_name} · 资金流向趋势` : '四大主力资金流向趋势'}
            subtitle={activeDef ? `近 ${days} 个交易日累计曲线与每日净流向柱` : `近 ${days} 个交易日窗口累计净流入对比（亿元）`}
            foot={data.date ? <SourceFoot as_of={data.date} source="etf_flow+fuyao" /> : undefined}
          >
            {activeDef && forceSourceMissing(activeDef.id) ? (
              <StateEmpty title="该主力数据源尚未同步" desc="请前往「数据与任务」补齐同步后刷新。" />
            ) : (
              <MainForceTrendChart
                dates={arr<string>(series.dates)}
                forces={obj(series.forces) as Record<string, (number | null)[]>}
                benchmark={isObj(series.benchmark) ? (series.benchmark as { name?: string; close?: (number | null)[] }) : null}
                definitions={defs}
                selectedForce={effectiveForce}
                showBenchmark={showBenchmark}
                height={320}
              />
            )}
          </SectionCard>

          <SectionCard
            title={activeDef ? `${activeDef.short_name} · 异动线索` : '主力异动线索流'}
            subtitle={`共 ${filteredClues.length} 条${showOtherForces ? '（融合 ETF 异常申赎与龙虎榜大额席位）' : '（核心宽基 ETF 异常申赎线索）'}`}
            bodyClassName="max-h-[380px] overflow-y-auto space-y-2.5"
          >
            {!filteredClues.length ? (
              <StateEmpty title="当前筛选下暂无异动线索" desc={showOtherForces ? '可点击「查看全部主力」或切换其他交易日。' : '近期国家队宽基 ETF 无极端异动，可切换其他交易日或展开其余主力。'} />
            ) : (
              filteredClues.slice(0, 12).map((c, idx) => {
                const dir = String(c.direction || '').toLowerCase();
                return (
                  <div key={idx} className="rounded-[8px] border border-border bg-surface-2/40 p-3 text-xs space-y-1.5">
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-wrap items-center gap-1.5 min-w-0">
                        <span className="font-semibold text-ink">{String(c.force_name || '')}</span>
                        <Badge label={String(c.level || '线索')} tone={String(c.level).toUpperCase() === 'L2' ? 'warn' : 'info'} />
                        <span className="font-medium text-ink truncate">{String(c.title || '')}</span>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        <span className="font-mono text-[11px] text-ink-3">{dateFull(c.date)}</span>
                        <Badge label={dir === 'in' ? '净流入' : dir === 'out' ? '净流出' : '持平'} tone={dir === 'in' ? 'up' : dir === 'out' ? 'down' : 'idle'} />
                      </div>
                    </div>
                    <p className="text-ink-2 leading-relaxed">{String(c.text || '')}</p>
                  </div>
                );
              })
            )}
          </SectionCard>
        </div>
      )}

      {/* Bottom Drilldown Table */}
      {!notSynced && data && (
        <SectionCard
          title={showOtherForces ? '标的明细下钻' : '国家队宽基 ETF 申赎明细'}
          subtitle={`当前展示 ${effectiveDetailTab === 'etf' ? etfRows.length : dragonRows.length} 条记录（按资金规模绝对值降序）`}
          actions={
            <div className="flex w-full min-w-0 flex-col items-start gap-2 sm:w-auto sm:flex-row sm:items-center">
              {showOtherForces && (
                <div className="inline-flex max-w-full rounded-control border border-border bg-surface-2 p-0.5 text-xs">
                  {[
                    { key: 'etf', label: 'ETF 申赎归因' },
                    { key: 'dragon', label: '龙虎榜席位' },
                  ].map((t) => (
                    <button
                      key={t.key}
                      type="button"
                      onClick={() => {
                        const next = t.key as 'etf' | 'dragon';
                        setDetailTab(next);
                        store.save('tf-detail-tab', next);
                      }}
                      className={`rounded-[4px] px-2.5 py-1 font-medium transition-colors ${
                        detailTab === t.key ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              )}
              <div className="relative w-full min-w-0 sm:w-44">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" aria-hidden="true" />
                <input
                  id="tf-search"
                  type="search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                  placeholder="搜索代码或名称…"
                  className="h-8 w-full min-w-0 rounded-control border border-border-strong bg-surface pl-8 pr-2.5 text-xs text-ink focus:border-accent focus:outline-none"
                />
              </div>
            </div>
          }
          bodyClassName="p-0"
        >
          {effectiveDetailTab === 'etf' ? (
            <DataTable
              columns={etfCols}
              rows={etfRows}
              density="compact"
              empty={
                <div className="p-4">
                  <StateEmpty
                    title={!etfSynced ? 'ETF 份额数据源尚未同步' : '没有符合条件的 ETF 记录'}
                    desc={!etfSynced ? '请前往 #/ops 执行「主力追踪同步 / 全量同步」后刷新。' : '尝试清空搜索词或切换主力筛选。'}
                  />
                </div>
              }
            />
          ) : (
            <DataTable
              columns={dragonCols}
              rows={dragonRows.slice(0, 60)}
              density="compact"
              empty={
                <div className="p-4">
                  <StateEmpty
                    title={!dragonSynced ? '龙虎榜数据源尚未同步' : '没有符合条件的龙虎榜记录'}
                    desc={!dragonSynced ? '请前往 #/ops 执行「龙虎榜同步 / 全量同步」后刷新。' : '可切换至「ETF 申赎归因」标签或点击「查看全部主力」。'}
                  />
                </div>
              }
            />
          )}
        </SectionCard>
      )}
    </div>
  );
}
