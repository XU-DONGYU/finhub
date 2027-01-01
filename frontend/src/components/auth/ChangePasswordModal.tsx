import React, { useEffect, useState } from 'react';
import { Loader2, X } from 'lucide-react';
import { api, ApiError, ensureCsrf } from '@/lib/api';
import { useToast } from '@/components/ToastProvider';

export interface ChangePasswordModalProps {
  readonly open: boolean;
  readonly onClose: () => void;
}

export function ChangePasswordModal({ open, onClose }: Readonly<ChangePasswordModalProps>) {
  const { toast } = useToast();

  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!open) return;
    setCurrentPassword('');
    setNewPassword('');
    setConfirmPassword('');
    setErrorMsg('');
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const inputCls =
    'h-9 w-full rounded-control border border-border-strong bg-surface px-3 text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
  const labelCls = 'block text-xs font-medium text-ink-2 mb-1';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');

    if (!currentPassword) {
      setErrorMsg('请输入当前密码');
      return;
    }
    if (newPassword.length < 8) {
      setErrorMsg('新密码长度至少为 8 位');
      return;
    }
    if (newPassword !== confirmPassword) {
      setErrorMsg('两次输入的新密码不一致');
      return;
    }

    setSaving(true);
    try {
      await ensureCsrf();
      await api.authChangePassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      toast('密码修改成功', 'success');
      onClose();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '修改密码失败，请稍后重试';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label="修改密码"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-sm rounded-card border border-border-strong bg-surface shadow-drawer">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">修改登录密码</h2>
            <p className="text-[11px] text-ink-3">新密码长度不少于 8 位</p>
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

        <form onSubmit={handleSubmit} className="p-4 space-y-3.5">
          <div>
            <label htmlFor="cp-current" className={labelCls}>
              当前密码
            </label>
            <input
              id="cp-current"
              type="password"
              autoComplete="current-password"
              autoFocus
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label htmlFor="cp-new" className={labelCls}>
              新密码（至少 8 位）
            </label>
            <input
              id="cp-new"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              className={inputCls}
            />
          </div>

          <div>
            <label htmlFor="cp-confirm" className={labelCls}>
              确认新密码
            </label>
            <input
              id="cp-confirm"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className={inputCls}
            />
          </div>

          {errorMsg && (
            <div role="alert" className="rounded-control border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-control bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />}
              <span>{saving ? '提交中…' : '确认修改'}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
