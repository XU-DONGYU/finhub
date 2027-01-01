import React, { useCallback, useEffect, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { Loader2, Send, Unlink, X } from 'lucide-react';
import { api, ApiError, ensureCsrf } from '@/lib/api';
import { obj } from '@/lib/format';
import { useAuth } from '@/hooks/useAuth';
import { useToast } from '@/components/ToastProvider';
import { Badge } from '@/components/ui/Badge';

export interface NotifySettingsModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

interface NotifySettingsState {
  has_personal_webhook: boolean;
  using_env_fallback: boolean;
  has_effective_webhook: boolean;
  webhook_masked: string;
  notify_daily_brief: boolean;
  notify_national_alert: boolean;
  notify_juejin_weekly: boolean;
}

const DEFAULT_STATE: NotifySettingsState = {
  has_personal_webhook: false,
  using_env_fallback: false,
  has_effective_webhook: false,
  webhook_masked: '',
  notify_daily_brief: true,
  notify_national_alert: true,
  notify_juejin_weekly: true,
};

function parseSettings(raw: unknown): NotifySettingsState {
  const d = obj(raw);
  const hasPersonal = Boolean(d.has_personal_webhook);
  const usingEnv = Boolean(d.using_env_fallback);
  const hasEffective =
    typeof d.has_effective_webhook === 'boolean'
      ? d.has_effective_webhook
      : hasPersonal || usingEnv;
  return {
    has_personal_webhook: hasPersonal,
    using_env_fallback: usingEnv,
    has_effective_webhook: hasEffective,
    webhook_masked: typeof d.webhook_masked === 'string' ? d.webhook_masked : '',
    notify_daily_brief: typeof d.notify_daily_brief === 'boolean' ? d.notify_daily_brief : true,
    notify_national_alert:
      typeof d.notify_national_alert === 'boolean' ? d.notify_national_alert : true,
    notify_juejin_weekly:
      typeof d.notify_juejin_weekly === 'boolean' ? d.notify_juejin_weekly : true,
  };
}

export function NotifySettingsModal({ open, onClose }: Readonly<NotifySettingsModalProps>) {
  const queryClient = useQueryClient();
  const { isRoot } = useAuth();
  const { toast } = useToast();

  const [settings, setSettings] = useState<NotifySettingsState>(DEFAULT_STATE);
  const [webhookInput, setWebhookInput] = useState('');
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  const applyServerState = useCallback((raw: unknown) => {
    setSettings(parseSettings(raw));
    setWebhookInput('');
  }, []);

  const loadSettings = useCallback(
    async (signal?: AbortSignal) => {
      setLoading(true);
      setErrorMsg('');
      try {
        const res = await api.notifySettingsGet({ signal });
        if (!signal?.aborted) {
          applyServerState(res.data);
        }
      } catch (err) {
        if (signal?.aborted) return;
        const msg = err instanceof ApiError ? err.message : '加载通知设置失败，请稍后重试';
        setErrorMsg(msg);
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [applyServerState],
  );

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setWebhookInput('');
    setErrorMsg('');
    loadSettings(controller.signal);

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      controller.abort();
      window.removeEventListener('keydown', onKey);
    };
  }, [open, onClose, loadSettings]);

  if (!open) return null;

  const busy = loading || saving || testing;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    setSaving(true);
    try {
      await ensureCsrf();
      const payload: {
        feishu_webhook?: string | null;
        notify_daily_brief?: boolean;
        notify_national_alert?: boolean;
        notify_juejin_weekly?: boolean;
      } = {
        notify_daily_brief: settings.notify_daily_brief,
        notify_national_alert: settings.notify_national_alert,
        notify_juejin_weekly: settings.notify_juejin_weekly,
      };
      const trimmed = webhookInput.trim();
      if (trimmed) {
        payload.feishu_webhook = trimmed;
      }
      const res = await api.notifySettingsUpdate(payload);
      applyServerState(res.data);
      queryClient.invalidateQueries({ queryKey: ['notify-daily-preview'] });
      toast('通知设置已保存', 'success');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存通知设置失败，请稍后重试';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleUnbind = async () => {
    setErrorMsg('');
    setSaving(true);
    try {
      await ensureCsrf();
      const res = await api.notifySettingsUpdate({ feishu_webhook: '' });
      applyServerState(res.data);
      queryClient.invalidateQueries({ queryKey: ['notify-daily-preview'] });
      toast('已解绑个人飞书 Webhook', 'success');
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '解绑失败，请稍后重试';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleTest = async () => {
    setErrorMsg('');
    setTesting(true);
    try {
      await ensureCsrf();
      const res = await api.notifySettingsTest();
      const d = obj(res.data);
      if (d.ok === false) {
        const msg = String(d.error || '测试消息发送失败，请检查 Webhook 地址');
        setErrorMsg(msg);
        toast(msg, 'warn');
      } else {
        toast('测试消息已发送到飞书', 'success');
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '发送测试消息失败';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setTesting(false);
    }
  };

  const inputCls =
    'h-9 w-full rounded-control border border-border-strong bg-surface px-3 text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-60';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="通知设置"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg rounded-card border border-border-strong bg-surface shadow-drawer">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">飞书通知设置</h2>
            <p className="text-[11px] text-ink-3">配置你的个人飞书群机器人与订阅偏好</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <form onSubmit={handleSave} className="p-4 space-y-4">
          {/* Status badge */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-control border border-border bg-surface-2/60 px-3 py-2 text-xs">
            <div className="flex flex-wrap items-center gap-2 min-w-0">
              {settings.has_personal_webhook ? (
                <Badge label="已绑定个人飞书" tone="good" />
              ) : settings.using_env_fallback ? (
                <Badge label="使用服务器默认 Webhook（仅 root）" tone="info" />
              ) : (
                <Badge label="尚未绑定飞书" tone="idle" />
              )}
              {settings.webhook_masked && (
                <span className="truncate font-mono text-[11px] text-ink-2" title={settings.webhook_masked}>
                  {settings.webhook_masked}
                </span>
              )}
            </div>
            {settings.has_personal_webhook && (
              <button
                type="button"
                disabled={busy}
                onClick={handleUnbind}
                className="inline-flex shrink-0 items-center gap-1 rounded-control border border-danger/30 bg-surface px-2 py-1 text-[11px] font-medium text-danger hover:bg-danger-soft disabled:opacity-50"
              >
                <Unlink className="h-3 w-3" aria-hidden="true" />
                解绑个人链接
              </button>
            )}
          </div>

          {/* Webhook input */}
          <div>
            <label htmlFor="notify-webhook" className="block text-xs font-medium text-ink-2 mb-1">
              个人飞书机器人 Webhook
            </label>
            <input
              id="notify-webhook"
              type="text"
              autoComplete="off"
              disabled={busy}
              value={webhookInput}
              onChange={(e) => setWebhookInput(e.target.value)}
              placeholder="粘贴飞书群机器人 Webhook 地址（open.feishu.cn 或 open.larksuite.com）"
              className={inputCls}
            />
            <p className="mt-1 text-[11px] leading-relaxed text-ink-3">
              仅支持飞书官方自定义机器人地址；留空并点保存可保留现有绑定，点「解绑」可清除个人链接。
            </p>
          </div>

          {/* Subscriptions */}
          <fieldset className="space-y-2.5" disabled={busy}>
            <legend className="text-xs font-medium text-ink-2 mb-1">推送订阅</legend>

            <label className="flex items-start gap-2.5 rounded-control border border-border bg-surface p-2.5 hover:bg-surface-2/40 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.notify_daily_brief}
                onChange={(e) =>
                  setSettings((prev) => ({ ...prev, notify_daily_brief: e.target.checked }))
                }
                className="mt-0.5 h-4 w-4 rounded border-border-strong accent-accent"
              />
              <span className="min-w-0">
                <span className="block text-xs font-medium text-ink">每日盘后网格决策简报</span>
                <span className="block text-[11px] leading-relaxed text-ink-3">
                  交易日 17:10 推送宏观水温、你的实盘网格体检与低位候选机会
                  {isRoot ? '（含数据源异常告警）' : '（不含运维告警）'}
                </span>
              </span>
            </label>

            <label className="flex items-start gap-2.5 rounded-control border border-border bg-surface p-2.5 hover:bg-surface-2/40 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.notify_national_alert}
                onChange={(e) =>
                  setSettings((prev) => ({ ...prev, notify_national_alert: e.target.checked }))
                }
                className="mt-0.5 h-4 w-4 rounded border-border-strong accent-accent"
              />
              <span className="min-w-0">
                <span className="block text-xs font-medium text-ink">盘前国家队异动快讯</span>
                <span className="block text-[11px] leading-relaxed text-ink-3">
                  交易日开盘前 08:55 仅在触发逆势护盘或放量脉冲时发送
                </span>
              </span>
            </label>

            <label className="flex items-start gap-2.5 rounded-control border border-border bg-surface p-2.5 hover:bg-surface-2/40 cursor-pointer">
              <input
                type="checkbox"
                checked={settings.notify_juejin_weekly}
                onChange={(e) =>
                  setSettings((prev) => ({ ...prev, notify_juejin_weekly: e.target.checked }))
                }
                className="mt-0.5 h-4 w-4 rounded border-border-strong accent-accent"
              />
              <span className="min-w-0">
                <span className="block text-xs font-medium text-ink">掘金周度精测推荐</span>
                <span className="block text-[11px] leading-relaxed text-ink-3">
                  {isRoot
                    ? '批次完成后发送完整版报告（含 Worker 与本地仿真状态）'
                    : '批次完成后发送用户脱敏版（仅含推荐标的与复盘统计）'}
                </span>
              </span>
            </label>
          </fieldset>

          {/* Subtle notice box */}
          <div className="rounded-control border border-border bg-surface-2/50 px-3 py-2 text-[11px] leading-relaxed text-ink-3">
            运维通知（每周数据源异常巡检、数据源过期告警及 Worker/仿真运行态）仅发送给 root 管理员。
          </div>

          {errorMsg && (
            <div
              role="alert"
              className="rounded-control border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              {errorMsg}
            </div>
          )}

          {/* Footer actions */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
            <button
              type="button"
              disabled={!settings.has_effective_webhook || busy}
              onClick={handleTest}
              className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 disabled:opacity-50"
            >
              {testing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <Send className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              <span>{testing ? '发送中…' : '发送测试消息'}</span>
            </button>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onClose}
                className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2"
              >
                关闭
              </button>
              <button
                type="submit"
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
              >
                {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
                <span>{saving ? '保存中…' : '保存设置'}</span>
              </button>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
}
