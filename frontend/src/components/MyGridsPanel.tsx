import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Bell, Edit3, Pause, Play, Plus, Send, Trash2 } from 'lucide-react';
import { api, ApiError, ensureCsrf } from '@/lib/api';
import { arr, dateFull, isNum, MISSING, obj, pct, price, signedPct } from '@/lib/format';
import { useAuth } from '@/hooks/useAuth';
import { useToast } from '@/components/ToastProvider';
import { Badge, BadgeTone } from '@/components/ui/Badge';
import { SectionCard } from '@/components/ui/Card';
import { Drawer } from '@/components/ui/Drawer';
import { StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { ActiveGridDraft, ActiveGridModal } from '@/components/ActiveGridModal';

export interface MyGridRow {
  readonly id: number;
  readonly code: string;
  readonly asset: string;
  readonly name: string;
  readonly status: 'active' | 'watch' | 'paused' | 'closed';
  readonly lower_price: number;
  readonly upper_price: number;
  readonly step_pct: number;
  readonly base_price?: number | null;
  readonly lot_shares: number;
  readonly avg_cost?: number | null;
  readonly note?: string;
  readonly as_of?: string | null;
  readonly close?: number | null;
  readonly change_pct?: number | null;
  readonly pnl_pct?: number | null;
  readonly position_pct?: number | null;
  readonly next_buy_price?: number | null;
  readonly next_sell_price?: number | null;
  readonly min_fee_warning?: boolean;
  readonly health_status: string;
  readonly health_label: string;
  readonly tone: BadgeTone;
  readonly action_hint: string;
}

const STATUS_TABS: readonly { key: string; label: string }[] = [
  { key: 'all', label: '全部' },
  { key: 'active', label: '实盘在跑' },
  { key: 'watch', label: '候选观察' },
  { key: 'paused', label: '已暂停' },
];

const RUN_STATUS_META: Record<string, { label: string; tone: BadgeTone }> = {
  active: { label: '实盘', tone: 'good' },
  watch: { label: '观察', tone: 'info' },
  paused: { label: '暂停', tone: 'idle' },
  closed: { label: '归档', tone: 'flat' },
};

export function MyGridsPanel() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isRoot } = useAuth();
  const { toast } = useToast();

  const [statusTab, setStatusTab] = useState<string>('all');
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ActiveGridDraft | null>(null);
  const [briefOpen, setBriefOpen] = useState(false);
  const [sending, setSending] = useState(false);

  const gridsQuery = useQuery({
    queryKey: ['my-grids'],
    queryFn: ({ signal }) => api.myGridsList(undefined, { signal }),
    staleTime: 30_000,
  });

  const previewQuery = useQuery({
    queryKey: ['notify-daily-preview', isRoot ? 'root' : 'user'],
    queryFn: ({ signal }) =>
      isRoot
        ? api.opsDailyNotifyPreview(undefined, { signal })
        : api.myGridsBrief(undefined, { signal }),
    staleTime: 60_000,
  });

  const gridData = obj(gridsQuery.data?.data);
  const counts = obj(gridData.counts);
  const allItems = arr<MyGridRow>(gridData.items);
  const filteredItems = useMemo(
    () => (statusTab === 'all' ? allItems : allItems.filter((it) => it.status === statusTab)),
    [allItems, statusTab],
  );

  const previewData = obj(previewQuery.data?.data);
  const brief = obj(previewData.brief);
  const regime = obj(brief.regime);
  const nt = obj(brief.national_team);
  const regimeTone = (String(regime.tone || 'idle') as BadgeTone) || 'idle';
  const canSend = isRoot
    ? Boolean(previewData.env_configured || previewData.has_webhook)
    : Boolean(previewData.can_send_notify || previewData.has_webhook);

  const refreshGrids = () => {
    queryClient.invalidateQueries({ queryKey: ['my-grids'] });
    queryClient.invalidateQueries({ queryKey: ['notify-daily-preview'] });
  };

  const handleTogglePause = async (row: MyGridRow) => {
    const nextStatus = row.status === 'paused' ? 'active' : 'paused';
    try {
      await ensureCsrf();
      await api.myGridsUpdate(row.id, { status: nextStatus });
      toast(`${row.code} 已切换为${nextStatus === 'active' ? '实盘在跑' : '已暂停'}`, 'success');
      refreshGrids();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : '切换状态失败', 'error');
    }
  };

  const handleDelete = async (row: MyGridRow) => {
    try {
      await ensureCsrf();
      await api.myGridsDelete(row.id);
      toast(`已移除 ${row.code} ${row.name || ''}`, 'success');
      refreshGrids();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : '删除失败', 'error');
    }
  };

  const handleSendTest = async (force = true) => {
    setSending(true);
    try {
      await ensureCsrf();
      const res = isRoot
        ? await api.opsDailyNotifySend({ force })
        : await api.myGridsBriefSend({ force });
      const d = obj(res.data);
      if (d.skipped) {
        toast(`已跳过推送（${String(d.reason || '已发送')}）`, 'info');
      } else if (d.ok) {
        toast('今日飞书决策简报发送成功', 'success');
      } else {
        toast('飞书推送返回异常，请检查 Webhook 地址', 'warn');
      }
      previewQuery.refetch();
    } catch (err) {
      toast(err instanceof ApiError ? err.message : '发送失败', 'error');
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      <SectionCard
        id="my-grids-panel"
        title={
          <div className="flex flex-wrap items-center gap-2">
            <span>我的实盘网格 &amp; 今日决策</span>
            {isNum(counts.active) && (
              <Badge label={`在跑 ${counts.active} 只`} tone={counts.active > 0 ? 'info' : 'idle'} />
            )}
            {isNum(counts.alert_count) && counts.alert_count > 0 && (
              <Badge label={`需关注 ${counts.alert_count} 只`} tone="warn" />
            )}
          </div>
        }
        subtitle={
          gridData.as_of
            ? `结合最新收盘价（${dateFull(gridData.as_of)}）与市场水温生成今日执行参考`
            : '登记你的实盘网格参数，盘后自动体检并推送飞书简报'
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              id="btn-daily-brief-preview"
              onClick={() => setBriefOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-2.5 py-1.5 text-xs font-medium text-ink hover:bg-surface-2"
            >
              <Bell className="h-3.5 w-3.5 text-accent" aria-hidden="true" />
              预览飞书简报
            </button>
            <button
              type="button"
              id="btn-my-grids-add"
              onClick={() => {
                setEditing(null);
                setModalOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              添加实盘网格
            </button>
          </div>
        }
      >
        {/* Macro Regime Banner */}
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2.5 rounded-[8px] border border-border bg-surface-2/60 px-3.5 py-2.5 text-xs">
          <div className="flex flex-wrap items-center gap-2 min-w-0">
            <span className="text-[11px] font-semibold text-ink-3">今日宏观水温</span>
            <Badge label={String(regime.label || '加载中…')} tone={regimeTone} />
            <span className="text-ink leading-relaxed">
              {String(regime.suggestion || '正在汇总区间强弱与国家队资金流向…')}
            </span>
          </div>
          {Boolean(nt.has_sync) && (
            <span className="font-mono text-[11px] text-ink-3 shrink-0">
              国家队：{String(nt.status_tag || '--')}
              {nt.date ? `（${dateFull(nt.date)}）` : ''}
            </span>
          )}
        </div>

        {/* Status Filter Tabs */}
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex items-center rounded-control border border-border bg-surface-2/50 p-0.5 text-xs">
            {STATUS_TABS.map((t) => {
              const active = statusTab === t.key;
              return (
                <button
                  key={t.key}
                  type="button"
                  onClick={() => setStatusTab(t.key)}
                  className={`rounded-[5px] px-2.5 py-1 text-[11px] font-medium transition-colors ${
                    active ? 'bg-surface text-ink shadow-sm' : 'text-ink-3 hover:text-ink'
                  }`}
                >
                  {t.label}
                </button>
              );
            })}
          </div>
          <span className="text-[11px] text-ink-3">
            {isRoot
              ? `共 ${filteredItems.length} 条记录 · 每日 17:10 定时推送飞书`
              : `共 ${filteredItems.length} 条记录 · 可在右上角用户菜单「通知设置」绑定个人飞书`}
          </span>
        </div>

        {gridsQuery.isLoading && !gridsQuery.data ? (
          <StateLoading mode="table" />
        ) : gridsQuery.isError && !gridsQuery.data ? (
          <StateError error={gridsQuery.error} title="实盘网格加载失败" onRetry={() => gridsQuery.refetch()} />
        ) : filteredItems.length === 0 ? (
          <StateEmpty
            title="还没有登记实盘网格"
            desc="在「单票网格」页测算参数后点击「加入我的实盘网格」，或直接点右上角「添加实盘网格」。"
            actions={[
              {
                label: '去单票网格测算',
                onClick: () => navigate('/grid'),
                primary: true,
              },
              {
                label: '手动添加一条',
                onClick: () => {
                  setEditing(null);
                  setModalOpen(true);
                },
              },
            ]}
          />
        ) : (
          <div className="overflow-x-auto rounded-[8px] border border-border">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-border bg-surface-2 text-[11px] text-ink-2">
                <tr>
                  <th className="px-3 py-2 font-semibold">标的</th>
                  <th className="px-3 py-2 font-semibold">状态</th>
                  <th className="px-3 py-2 font-semibold">现价 / 涨跌</th>
                  <th className="px-3 py-2 font-semibold min-w-[170px]">区间水位</th>
                  <th className="px-3 py-2 font-semibold">体检结论与动作建议</th>
                  <th className="px-3 py-2 font-semibold">下买 / 上卖</th>
                  <th className="px-3 py-2 font-semibold text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/70">
                {filteredItems.map((row) => {
                  const digits = row.asset === 'stock' ? 2 : 3;
                  const runMeta = RUN_STATUS_META[row.status] || { label: row.status, tone: 'idle' as BadgeTone };
                  const rawPos = isNum(row.position_pct) ? row.position_pct : null;
                  const barPct = rawPos != null ? Math.max(0, Math.min(100, rawPos)) : 0;
                  const barCls =
                    row.health_status === 'BREAK_DOWN'
                      ? 'bg-danger'
                      : row.health_status === 'BREAK_UP'
                        ? 'bg-accent'
                        : row.health_status === 'TREND_RISK' || row.health_status === 'NEAR_LOW'
                          ? 'bg-warn'
                          : 'bg-good';

                  return (
                    <tr key={row.id} className="bg-surface hover:bg-surface-2/40">
                      <td className="px-3 py-2.5 align-top">
                        <button
                          type="button"
                          onClick={() => navigate(`/grid?code=${encodeURIComponent(row.code)}`)}
                          className="text-left hover:underline"
                          title="打开单票网格分析"
                        >
                          <div className="font-mono font-semibold text-accent">{row.code}</div>
                          <div className="text-[11px] text-ink-2 truncate max-w-[120px]">{row.name || MISSING}</div>
                        </button>
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="flex flex-col gap-1 items-start">
                          <Badge label={runMeta.label} tone={runMeta.tone} />
                          <span className="font-mono text-[10px] text-ink-3">
                            格距 {pct(row.step_pct * 100, 1)} · {row.lot_shares}股
                          </span>
                        </div>
                      </td>
                      <td className="px-3 py-2.5 align-top font-mono">
                        <div className="font-semibold text-ink">
                          {isNum(row.close) ? price(row.close, digits) : MISSING}
                        </div>
                        {isNum(row.change_pct) && (
                          <div className={`text-[11px] ${row.change_pct > 0 ? 'text-up' : row.change_pct < 0 ? 'text-down' : 'text-ink-3'}`}>
                            {signedPct(row.change_pct, 2)}
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-2.5 align-top">
                        <div className="flex items-center justify-between font-mono text-[10px] text-ink-3 mb-1">
                          <span>{price(row.lower_price, digits)}</span>
                          <span className="font-semibold text-ink-2">
                            {rawPos != null ? `${rawPos.toFixed(0)}%` : MISSING}
                          </span>
                          <span>{price(row.upper_price, digits)}</span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-surface-2 overflow-hidden">
                          <div className={`h-full rounded-full transition-all ${barCls}`} style={{ width: `${barPct}%` }} />
                        </div>
                      </td>
                      <td className="px-3 py-2.5 align-top max-w-[300px]">
                        <div className="flex flex-wrap items-center gap-1.5 mb-1">
                          <Badge label={row.health_label} tone={row.tone} />
                          {row.min_fee_warning && <Badge label="低于最低佣金" tone="warn" />}
                        </div>
                        <p className="text-[11px] text-ink-2 leading-relaxed">{row.action_hint}</p>
                        {row.note && <p className="mt-0.5 text-[10px] text-ink-3">备注：{row.note}</p>}
                      </td>
                      <td className="px-3 py-2.5 align-top font-mono text-[11px] text-ink-2">
                        <div>买 {isNum(row.next_buy_price) ? price(row.next_buy_price, digits) : MISSING}</div>
                        <div>卖 {isNum(row.next_sell_price) ? price(row.next_sell_price, digits) : MISSING}</div>
                      </td>
                      <td className="px-3 py-2.5 align-top text-right">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            title="编辑参数"
                            aria-label={`编辑 ${row.code}`}
                            onClick={() => {
                              setEditing({
                                id: row.id,
                                code: row.code,
                                asset: row.asset,
                                name: row.name,
                                status: row.status,
                                lower_price: row.lower_price,
                                upper_price: row.upper_price,
                                step_pct: row.step_pct,
                                base_price: row.base_price,
                                lot_shares: row.lot_shares,
                                avg_cost: row.avg_cost,
                                note: row.note,
                              });
                              setModalOpen(true);
                            }}
                            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
                          >
                            <Edit3 className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            title={row.status === 'paused' ? '恢复运行' : '暂停监控'}
                            aria-label={`${row.status === 'paused' ? '恢复' : '暂停'} ${row.code}`}
                            onClick={() => handleTogglePause(row)}
                            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
                          >
                            {row.status === 'paused' ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
                          </button>
                          <button
                            type="button"
                            title="删除"
                            aria-label={`删除 ${row.code}`}
                            onClick={() => handleDelete(row)}
                            className="rounded-control border border-border p-1 text-ink-3 hover:border-danger/40 hover:bg-danger-soft hover:text-danger"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      <ActiveGridModal
        open={modalOpen}
        initial={editing}
        onClose={() => setModalOpen(false)}
        onSaved={refreshGrids}
      />

      <Drawer
        open={briefOpen}
        title={String(previewData.title || '今日盘后决策简报预览')}
        subtitle={
          isRoot
            ? canSend
              ? `Webhook 已就绪 · ${previewData.already_sent ? '今日已推送过' : '今日尚未推送'}`
              : '未配置飞书 Webhook（仅本地预览）'
            : canSend
              ? '已绑定个人飞书 · 仅含你的实盘网格（无运维告警）'
              : '尚未绑定个人飞书（右上角用户菜单 → 通知设置）'
        }
        onClose={() => setBriefOpen(false)}
        foot={
          isRoot ? (
            <>
              <span className="text-[11px] text-ink-3">定时任务：交易日 17:10 盘后简报 / 次日 08:55 国家队异动</span>
              <button
                type="button"
                disabled={!canSend || sending}
                onClick={() => handleSendTest(true)}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                {sending ? '发送中…' : '立即推送到飞书'}
              </button>
            </>
          ) : canSend ? (
            <>
              <span className="text-[11px] text-ink-3">个人推送：仅含你的实盘网格与市场水温（无运维告警）</span>
              <button
                type="button"
                disabled={!canSend || sending}
                onClick={() => handleSendTest(true)}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                {sending ? '发送中…' : '立即推送到飞书'}
              </button>
            </>
          ) : (
            <span className="text-[11px] text-ink-3">在右上角用户菜单「通知设置」绑定飞书后即可推送</span>
          )
        }
      >
        {previewQuery.isLoading && !previewQuery.data ? (
          <StateLoading mode="cards" />
        ) : previewQuery.isError ? (
          <StateError error={previewQuery.error} title="简报生成失败" onRetry={() => previewQuery.refetch()} />
        ) : (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <Badge label={`卡片色调：${String(previewData.template || 'blue')}`} tone={regimeTone} />
              {isRoot ? (
                <Badge
                  label={canSend ? 'Webhook 已就绪' : '未配置飞书 Webhook'}
                  tone={canSend ? 'good' : 'warn'}
                />
              ) : (
                <Badge
                  label={canSend ? '已绑定个人飞书 · 仅含你的实盘网格（无运维告警）' : '尚未绑定个人飞书（右上角用户菜单 → 通知设置）'}
                  tone={canSend ? 'good' : 'idle'}
                />
              )}
            </div>
            <pre className="whitespace-pre-wrap rounded-[8px] border border-border bg-surface-2/60 p-3.5 font-mono text-xs leading-relaxed text-ink">
              {String(previewData.text || '暂无内容')}
            </pre>
          </div>
        )}
      </Drawer>
    </>
  );
}
