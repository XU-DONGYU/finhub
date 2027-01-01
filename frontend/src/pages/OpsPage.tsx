import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { RefreshCw, Play, Send, Eye, ShieldCheck, RotateCcw } from 'lucide-react';
import { api, ensureCsrf, hasCsrf } from '@/lib/api';
import { arr, dateFull, duration, humanizeKey, int, isNum, isObj, MISSING, obj, stamp } from '@/lib/format';
import { useGlobalState } from '@/hooks/useGlobalState';
import { useAuth } from '@/hooks/useAuth';
import { useToast } from '@/components/ToastProvider';
import { Badge, StaleTag, StatusBadge } from '@/components/ui/Badge';
import { KpiGrid, SectionCard, SourceFoot } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { Drawer } from '@/components/ui/Drawer';
import { InlineNotice, StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { UserManagementSection } from '@/components/ops/UserManagementSection';

export interface OpsPageProps {
  readonly title?: string;
}

const JOB_ACTIONS = [
  { key: 'all', label: '全量同步', primary: true, hint: '行情 + 网格筛选 + 主力追踪 + ETF 重叠' },
  { key: 'screen', label: '网格筛选同步', hint: '最新行情与网格筛选池' },
  { key: 'track', label: '主力追踪同步', hint: 'ETF 份额、净值与申赎线索' },
  { key: 'overlap', label: 'ETF 重叠同步', hint: '中证指数权重与重叠矩阵' },
  { key: 'dragon', label: '龙虎榜同步', hint: '最近交易日龙虎榜席位' },
  { key: 'backup', label: '立即备份', hint: 'SQLite 数据库备份' },
] as const;

const ASSET_LABELS: Record<string, string> = { stock: 'A股', etf: 'ETF', cb: '可转债', us_etf: '美股ETF' };
const KIND_LABELS: Record<string, string> = {
  market: '行情',
  intraday: '5m 分钟线',
  track: '追踪',
  quote: '报价',
  universe: '标的池',
  news: '资讯',
  legacy: '兼容',
};

function isDisabledSourceError(err: string) {
  return /未配置|禁用|disabled|missing.*key|no.*token/i.test(err);
}

export function OpsPage(_props: Readonly<OpsPageProps>) {
  const navigate = useNavigate();
  const { isRoot } = useAuth();
  const { setGlobalDates, setStaleFlag } = useGlobalState();
  const { toast } = useToast();

  const [csrfReady, setCsrfReady] = useState<boolean>(hasCsrf);
  const [csrfError, setCsrfError] = useState<string | null>(null);
  const [actionLoading, setActionLoading] = useState(false);
  const [actionResult, setActionResult] = useState<Record<string, unknown> | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [activeLogJobId, setActiveLogJobId] = useState<string | number | null>(null);
  const [notifyPreview, setNotifyPreview] = useState<Record<string, unknown> | null>(null);
  const [notifyLoading, setNotifyLoading] = useState(false);
  const [notifyResult, setNotifyResult] = useState<Record<string, unknown> | null>(null);

  const statusQuery = useQuery({
    queryKey: ['ops', 'status'],
    queryFn: ({ signal }) => api.opsStatus({ signal, timeoutMs: 60_000 }),
    enabled: isRoot,
    refetchInterval: (q) => {
      const jobs = arr<Record<string, unknown>>(q.state.data?.data?.jobs);
      const running = jobs.some((j) => ['running', 'queued'].includes(String(j?.status || '').toLowerCase()));
      return running ? 3000 : false;
    },
  });

  const logQuery = useQuery({
    queryKey: ['ops', 'jobLog', activeLogJobId],
    queryFn: ({ signal }) => api.opsJobLog(activeLogJobId!, 200, { signal }),
    enabled: isRoot && activeLogJobId != null,
  });

  useEffect(() => {
    if (!isRoot) return;
    if (!csrfReady) {
      ensureCsrf()
        .then(() => {
          setCsrfReady(true);
          setCsrfError(null);
        })
        .catch((err) => setCsrfError((err as { message?: string })?.message || '获取失败'));
    }
    api
      .opsNotifyPreview(5)
      .then(({ data }) => {
        if (isObj(data)) setNotifyPreview(data);
      })
      .catch(() => {});
  }, [isRoot, csrfReady]);

  const status = obj(statusQuery.data?.data);
  const sourcesRaw = arr<Record<string, unknown>>(status.sources);
  const jobsRaw = arr<Record<string, unknown>>(status.jobs);

  useEffect(() => {
    if (!sourcesRaw.length) return;
    const byId: Record<string, Record<string, unknown>> = {};
    sourcesRaw.forEach((s) => {
      if (s?.id) byId[String(s.id)] = s;
    });
    const qSrc = byId.tencent || byId.fuyao || byId.ifind;
    const sSrc = byId.sse_share || byId.szse_share || byId.fund_nav;
    const wSrc = byId.csi_weight || byId.cni_weight;
    setGlobalDates({
      ...(qSrc?.data_date ? { market: String(qSrc.data_date) } : {}),
      ...(sSrc?.data_date ? { track: String(sSrc.data_date) } : {}),
      ...(wSrc?.data_date ? { overlap: String(wSrc.data_date) } : {}),
    });
    setStaleFlag(sourcesRaw.some((s) => Boolean(s?.stale)));
  }, [sourcesRaw, setGlobalDates, setStaleFlag]);

  const sourceRows = (() => {
    const childrenMap: Record<string, Record<string, unknown>[]> = {};
    const parents: Record<string, unknown>[] = [];
    sourcesRaw.forEach((s) => {
      const sid = String(s.id || '');
      const idx = sid.indexOf(':');
      if (idx > 0) {
        const pid = sid.slice(0, idx);
        if (!childrenMap[pid]) childrenMap[pid] = [];
        childrenMap[pid].push(s);
      } else {
        parents.push(s);
      }
    });
    return parents.map((s) => {
      const err = String(s.error || '');
      const disabled = Boolean(err) && isDisabledSourceError(err);
      const children = childrenMap[String(s.id || '')] || [];
      return {
        ...s,
        disabled,
        children,
      };
    });
  })();

  const handleRequestCsrf = async () => {
    try {
      await ensureCsrf();
      setCsrfReady(true);
      setCsrfError(null);
      toast('CSRF Token 已就绪', 'success');
    } catch (err) {
      const msg = (err as { message?: string })?.message || '未知错误';
      setCsrfError(msg);
      toast('CSRF Token 获取失败：' + msg, 'error');
    }
  };

  const handleTriggerJob = async (name: string) => {
    if (!csrfReady) {
      toast('缺少 CSRF Token，无法触发写操作', 'warn');
      return;
    }
    if (name === 'all' && typeof window.confirm === 'function') {
      if (!window.confirm('确认触发全量同步？这会运行多个后台任务，可能持续数分钟。')) return;
    }
    setActionLoading(true);
    setActionError(null);
    setActionResult(null);
    try {
      const { data } = await api.triggerJob(name);
      setActionResult(isObj(data) ? data : { name });
      toast(`已提交任务：${String(data?.name || name)}`, 'success');
      setTimeout(() => statusQuery.refetch(), 1200);
    } catch (err) {
      const msg = (err as { message?: string })?.message || '未知错误';
      setActionError(msg);
      toast('任务触发失败：' + msg, 'error');
    } finally {
      setActionLoading(false);
    }
  };

  const handleResetJob = async (jobId: string | number) => {
    if (!csrfReady) {
      toast('缺少 CSRF Token，无法重置任务', 'warn');
      return;
    }
    if (typeof window.confirm === 'function' && !window.confirm(`确认强制重置任务 #${jobId}？`)) return;
    try {
      await api.opsResetJob(jobId);
      toast(`已强制重置任务 #${jobId}`, 'success');
      statusQuery.refetch();
    } catch (err) {
      toast('重置任务失败：' + ((err as { message?: string })?.message || '未知错误'), 'error');
    }
  };

  const handlePreviewNotify = async () => {
    setNotifyLoading(true);
    try {
      const { data } = await api.opsNotifyPreview(5);
      if (isObj(data)) setNotifyPreview(data);
    } catch (err) {
      toast('预览周报失败：' + ((err as { message?: string })?.message || '未知错误'), 'error');
    } finally {
      setNotifyLoading(false);
    }
  };

  const handleSendNotify = async () => {
    if (!csrfReady) {
      toast('缺少 CSRF Token，无法发送周报', 'warn');
      return;
    }
    setNotifyLoading(true);
    try {
      const { data } = await api.opsNotifySend({ top_n: 5 });
      setNotifyResult(isObj(data) ? data : { ok: true });
      toast('周报已发送', 'success');
    } catch (err) {
      toast('发送周报失败：' + ((err as { message?: string })?.message || '未知错误'), 'error');
    } finally {
      setNotifyLoading(false);
    }
  };

  const ic = obj(status.intraday_cache);
  const staleAssets = arr<string>(status.stale_assets);
  const counts = obj(status.counts);

  const sourceCols: TableColumn<Record<string, unknown>>[] = [
    {
      key: 'name',
      label: '外部数据源',
      render: (r) => (
        <div className="space-y-1">
          <div className="font-medium text-ink">{String(r.name || r.id || '未知来源')} <span className="font-mono text-[11px] text-ink-3">{String(r.id || '')}</span></div>
          {arr<Record<string, unknown>>(r.children).length > 0 && (
            <details className="text-[11px] text-ink-2">
              <summary className="cursor-pointer text-accent">子目录（{arr(r.children).length} 项）</summary>
              <div className="mt-1 space-y-0.5 pl-2 border-l border-border">
                {arr<Record<string, unknown>>(r.children).map((c) => (
                  <div key={String(c.id)} className="flex justify-between gap-3">
                    <span>{String(c.name || c.id)}</span>
                    <span className="font-mono text-ink-3">{c.data_date ? dateFull(c.data_date) : MISSING}</span>
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>
      ),
    },
    { key: 'kind', label: '类型', align: 'center', render: (r) => <Badge label={KIND_LABELS[String(r.kind || '')] || String(r.kind || MISSING)} tone="idle" /> },
    { key: 'data_date', label: '数据日期', render: (r) => <span className="font-mono">{r.data_date ? dateFull(r.data_date) : MISSING}</span> },
    { key: 'last_ok_at', label: '最近成功', render: (r) => <span className="font-mono text-ink-3">{r.last_ok_at ? stamp(r.last_ok_at) : MISSING}</span> },
    { key: 'latency_ms', label: '延迟', align: 'right', render: (r) => <span className="font-mono">{isNum(r.latency_ms) ? `${r.latency_ms} ms` : MISSING}</span> },
    {
      key: 'status',
      label: '状态',
      align: 'center',
      render: (r) => (r.disabled ? <Badge label="未启用" tone="idle" /> : r.error ? <Badge label="异常" tone="bad" /> : r.stale ? <StaleTag stale /> : <Badge label="正常" tone="good" />),
    },
    { key: 'error', label: '说明', render: (r) => (r.error ? <span className={r.disabled ? 'text-ink-3' : 'text-danger'}>{String(r.error)}</span> : <span className="text-ink-3">{MISSING}</span>) },
  ];

  const jobCols: TableColumn<Record<string, unknown>>[] = [
    { key: 'id', label: 'ID', align: 'right', render: (r) => `#${r.id == null ? MISSING : String(r.id)}` },
    { key: 'job', label: '任务', render: (r) => <span className="font-mono font-medium">{String(r.job || r.name || MISSING)}</span> },
    { key: 'status', label: '状态', align: 'center', render: (r) => <StatusBadge status={r.status} /> },
    { key: 'trigger', label: '触发', render: (r) => String(r.trigger || MISSING) },
    { key: 'started_at', label: '开始', render: (r) => <span className="font-mono">{r.started_at ? stamp(r.started_at) : MISSING}</span> },
    { key: 'elapsed', label: '耗时', align: 'right', render: (r) => <span className="font-mono">{duration(r.started_at, r.finished_at)}</span> },
    {
      key: 'ops',
      label: '操作',
      align: 'right',
      render: (r) => {
        if (r.id == null) return MISSING;
        const active = ['running', 'queued'].includes(String(r.status || '').toLowerCase());
        return (
          <div className="inline-flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setActiveLogJobId(r.id as string | number)}
              className="rounded-[5px] border border-border-strong bg-surface px-2 py-0.5 text-[11px] font-medium text-ink hover:bg-surface-2"
            >
              查看日志
            </button>
            {active && (
              <button
                type="button"
                onClick={() => handleResetJob(r.id as string | number)}
                className="inline-flex items-center gap-1 rounded-[5px] border border-warn/40 bg-warn-soft px-2 py-0.5 text-[11px] font-medium text-warn"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                强制重置
              </button>
            )}
          </div>
        );
      },
    },
  ];

  if (!isRoot) {
    return (
      <div className="py-6">
        <StateEmpty
          title="无权限访问运维控制台"
          desc="仅 root 管理员可访问数据运维与账户管理。"
          actions={[
            {
              label: '返回总览',
              onClick: () => navigate('/overview'),
              primary: true,
            },
          ]}
        />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-bold tracking-tight text-ink">数据运维与后台任务控制台</h1>
          <p className="text-xs text-ink-3">实时监控多源行情同步、数据库资产盘点、数据源健康度与备份操作</p>
        </div>
        <button
          type="button"
          onClick={() => statusQuery.refetch()}
          disabled={statusQuery.isFetching}
          className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${statusQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
          刷新状态
        </button>
      </div>

      {/* Summary KPI */}
      <SectionCard
        title="系统运行状态"
        subtitle={status.server_time ? `服务器时间 ${stamp(status.server_time)}` : undefined}
        foot={statusQuery.data?.meta ? <SourceFoot as_of={statusQuery.data.meta.as_of} source={statusQuery.data.meta.source} /> : undefined}
      >
        {statusQuery.isLoading && !statusQuery.data ? (
          <StateLoading mode="cards" text="正在加载运维状态…" />
        ) : statusQuery.isError && !statusQuery.data ? (
          <StateError error={statusQuery.error} title="运维状态加载失败" onRetry={() => statusQuery.refetch()} />
        ) : (
          <KpiGrid
            items={[
              { label: '数据库', value: status.db_ok ? '正常' : '异常', tone: status.db_ok ? 'good' : 'bad', sub: isNum(status.db_size_mb) ? `大小 ${status.db_size_mb.toFixed(1)} MB` : undefined },
              {
                label: '5 分钟缓存',
                value: ic.exists ? (isNum(ic.size_mb) ? ic.size_mb.toFixed(1) : '0.0') : '未生成',
                unit: ic.exists ? 'MB' : '',
                tone: ic.exists ? 'good' : '',
                sub: ic.exists ? `${int(ic.codes_5m || 0)} 只标的 · ${int(ic.bars_5m || 0)} 根` : '运行 5m 回测时读取',
              },
              { label: '数据源', value: sourcesRaw.length, unit: '个', tone: sourcesRaw.some((s) => s.stale) ? 'warn' : 'good' },
              { label: '最近任务', value: jobsRaw.length, unit: '条' },
              { label: '过期资产', value: staleAssets.length, unit: '项', tone: staleAssets.length ? 'warn' : 'good' },
            ]}
          />
        )}
      </SectionCard>

      {staleAssets.length > 0 && (
        <InlineNotice tone="warn">
          以下数据日期落后于交易日历，请谨慎使用：{staleAssets.map((k) => ASSET_LABELS[k] || k).join('、')}
        </InlineNotice>
      )}

      {/* Actions & Weekly Notify */}
      <SectionCard
        title="同步与备份操作"
        subtitle="POST /ops/jobs/{name} · 需要 X-CSRF-Token · 触发后将自动轮询状态"
        actions={
          <div className="flex items-center gap-2">
            <Badge
              tone={csrfReady ? 'good' : csrfError ? 'bad' : 'idle'}
              label={
                <>
                  <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                  {csrfReady ? 'CSRF 已就绪' : csrfError ? 'CSRF 获取失败' : 'CSRF 未就绪'}
                </>
              }
            />
            {!csrfReady && (
              <button type="button" onClick={handleRequestCsrf} className="rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs text-ink hover:bg-surface-2">
                获取 Token
              </button>
            )}
          </div>
        }
      >
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          {JOB_ACTIONS.map((act) => (
            <button
              key={act.key}
              type="button"
              disabled={!csrfReady || actionLoading}
              onClick={() => handleTriggerJob(act.key)}
              title={act.hint}
              className={`flex flex-col items-start justify-between rounded-[8px] border p-3 text-left transition-all disabled:opacity-50 ${
                'primary' in act && act.primary
                  ? 'border-accent bg-accent text-white hover:bg-accent-hover'
                  : 'border-border-strong bg-surface-2/60 text-ink hover:border-accent hover:bg-surface'
              }`}
            >
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold">
                <Play className="h-3 w-3" aria-hidden="true" />
                {act.label}
              </span>
              <span className={`mt-1 text-[11px] leading-snug ${'primary' in act && act.primary ? 'text-white/85' : 'text-ink-3'}`}>
                {act.hint}
              </span>
            </button>
          ))}
        </div>

        {actionError && <InlineNotice tone="error" className="mt-3">操作失败：{actionError}</InlineNotice>}
        {actionResult && (
          <InlineNotice tone="good" className="mt-3">
            已提交任务：<b>{String(actionResult.name || '任务')}</b>
            {actionResult.job_id != null && ` · job #${actionResult.job_id}`}
            {actionResult.pid != null && ` · pid ${actionResult.pid}`}
          </InlineNotice>
        )}

        <div className="mt-4 pt-4 border-t border-border flex flex-wrap items-center justify-between gap-3">
          <div className="text-xs">
            <b className="text-ink">每周巡检推送</b>
            <span className="ml-2 text-ink-3">
              {notifyPreview?.env_configured === true
                ? '服务器已配置 FINHUB_NOTIFY_WEBHOOK'
                : notifyPreview?.env_configured === false
                  ? '服务器未配置 FINHUB_NOTIFY_WEBHOOK，发送会失败'
                  : '检查 Webhook 配置中…'}
            </span>
          </div>
          <div className="flex items-center gap-2">
            <button type="button" disabled={notifyLoading} onClick={handlePreviewNotify} className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2">
              <Eye className="h-3.5 w-3.5" aria-hidden="true" />
              预览周报
            </button>
            <button type="button" disabled={!csrfReady || notifyLoading} onClick={handleSendNotify} className="inline-flex items-center gap-1 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover disabled:opacity-50">
              <Send className="h-3.5 w-3.5" aria-hidden="true" />
              发送周报
            </button>
          </div>
        </div>
        {notifyResult && (
          <InlineNotice tone={notifyResult.ok ? 'good' : 'warn'} className="mt-2">
            周报发送结果：{notifyResult.ok ? '成功' : '失败'}
          </InlineNotice>
        )}
        {Boolean(notifyPreview?.text) && (
          <pre className="mt-3 max-h-56 overflow-auto rounded-[8px] border border-border bg-surface-2 p-3 font-mono text-[11px] text-ink whitespace-pre-wrap">
            {String(notifyPreview!.text)}
          </pre>
        )}
      </SectionCard>

      {/* User Management (root only) */}
      <UserManagementSection />

      {/* Sources + Counts */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[1.5fr_1fr]">
        <SectionCard title="数据源健康状态" subtitle={`共 ${sourceRows.length} 个数据源`} bodyClassName="p-0">
          <DataTable columns={sourceCols} rows={sourceRows} density="compact" empty={<div className="p-4"><StateEmpty title="暂无数据源状态" /></div>} />
        </SectionCard>

        <SectionCard title="数据资产盘点" subtitle="数据库中的标的、K 线与结果计数">
          {!Object.keys(counts).length ? (
            <StateEmpty title="暂无计数信息" />
          ) : (
            <div className="grid grid-cols-2 gap-2.5 text-xs">
              {Object.keys(counts).map((k) => {
                const v = counts[k];
                const disp = isNum(v) ? int(v) : isObj(v) ? Object.keys(v).map((sk) => `${humanizeKey(sk)} ${int(v[sk])}`).join(' · ') : String(v);
                return (
                  <div key={k} className={`rounded-[8px] border border-border bg-surface-2/50 p-2.5 ${isObj(v) ? 'col-span-2' : ''}`}>
                    <div className="text-[11px] text-ink-3">{humanizeKey(k)}</div>
                    <div className="mt-0.5 font-mono font-semibold text-ink">{disp}</div>
                  </div>
                );
              })}
            </div>
          )}
        </SectionCard>
      </div>

      {/* Job History */}
      <SectionCard title="后台任务执行历史" subtitle="任务状态由后端 job_run 状态机维护" bodyClassName="p-0">
        <DataTable columns={jobCols} rows={jobsRaw} density="compact" empty={<div className="p-4"><StateEmpty title="暂无任务记录" /></div>} />
      </SectionCard>

      {/* Job Log Drawer */}
      <Drawer
        open={activeLogJobId != null}
        title={`任务执行日志 · #${activeLogJobId ?? ''}`}
        subtitle={logQuery.data?.data?.file_name ? String(logQuery.data.data.file_name) : '读取末尾 200 行输出'}
        onClose={() => setActiveLogJobId(null)}
      >
        <div className="flex justify-end">
          <button
            type="button"
            onClick={() => logQuery.refetch()}
            className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-2"
          >
            <RefreshCw className={`h-3 w-3 ${logQuery.isFetching ? 'animate-spin' : ''}`} aria-hidden="true" />
            刷新日志
          </button>
        </div>
        {logQuery.isLoading ? (
          <StateLoading mode="lines" text="正在读取日志…" />
        ) : logQuery.isError ? (
          <StateError error={logQuery.error} title="读取日志失败" onRetry={() => logQuery.refetch()} />
        ) : logQuery.data?.data?.exists === false ? (
          <InlineNotice tone="info">日志文件尚未生成或已被清理。</InlineNotice>
        ) : (
          <pre className="max-h-[75vh] overflow-auto rounded-[8px] border border-border bg-surface-2 p-3 font-mono text-[11px] text-ink whitespace-pre-wrap">
            {arr<string>(logQuery.data?.data?.lines).join('\n') || '（日志为空）'}
          </pre>
        )}
      </Drawer>
    </div>
  );
}
