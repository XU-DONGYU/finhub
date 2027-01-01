import React, { useState } from 'react';
import { AlertCircle, Eye, EyeOff, Loader2, Moon, RefreshCw, Sun } from 'lucide-react';
import { ApiError } from '@/lib/api';
import { useAuth } from '@/hooks/useAuth';
import { useTheme } from '@/hooks/useTheme';

export interface LoginScreenProps {
  readonly initError?: string | null;
  readonly onRetry?: () => void;
}

export function LoginScreen({ initError = null, onRetry }: Readonly<LoginScreenProps>) {
  const { login } = useAuth();
  const { resolvedDark, toggleTheme } = useTheme();

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedUser = username.trim();
    if (!trimmedUser) {
      setFormError('请输入用户名');
      return;
    }
    if (!password) {
      setFormError('请输入密码');
      return;
    }
    setSubmitting(true);
    setFormError(null);
    try {
      await login(trimmedUser, password);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '登录失败，请检查用户名或密码';
      setFormError(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="relative min-h-[100dvh] flex flex-col items-center justify-center bg-canvas px-4 py-10 text-ink">
      <button
        type="button"
        onClick={toggleTheme}
        aria-pressed={resolvedDark}
        aria-label={resolvedDark ? '切换为浅色主题' : '切换为深色主题'}
        title={resolvedDark ? '切换浅色模式' : '切换深色模式'}
        className="fixed top-4 right-4 inline-flex h-9 w-9 cursor-pointer items-center justify-center rounded-full border border-border bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
      >
        {resolvedDark ? <Sun className="h-4 w-4" aria-hidden="true" /> : <Moon className="h-4 w-4" aria-hidden="true" />}
      </button>

      <div className="w-full max-w-[380px] rounded-card border border-border bg-surface p-6 sm:p-7 shadow-drawer">
        <div className="mb-6 text-center space-y-1.5">
          <div className="text-2xl font-bold tracking-tight text-ink">reversion</div>
          <p className="text-xs text-ink-3">FinHub 多用户研究与实盘网格控制台</p>
        </div>

        {initError && (
          <div
            role="alert"
            className="mb-4 rounded-control border border-danger/35 bg-danger-soft px-3 py-2.5 text-xs text-ink space-y-2"
          >
            <div className="flex items-start gap-2">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
              <span className="leading-relaxed">{initError}</span>
            </div>
            {onRetry && (
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-[11px] font-medium text-ink hover:bg-surface-2"
              >
                <RefreshCw className="h-3 w-3" aria-hidden="true" />
                重新检测连接
              </button>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="login-username" className="mb-1.5 block text-xs font-medium text-ink-2">
              用户名
            </label>
            <input
              id="login-username"
              name="username"
              type="text"
              autoComplete="username"
              autoFocus
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              disabled={submitting}
              placeholder="请输入账户用户名"
              className="h-10 w-full rounded-control border border-border-strong bg-surface px-3 text-sm text-ink placeholder:text-ink-3/70 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-60"
            />
          </div>

          <div>
            <label htmlFor="login-password" className="mb-1.5 block text-xs font-medium text-ink-2">
              密码
            </label>
            <div className="relative">
              <input
                id="login-password"
                name="password"
                type={showPassword ? 'text' : 'password'}
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
                placeholder="请输入登录密码"
                className="h-10 w-full rounded-control border border-border-strong bg-surface pl-3 pr-10 text-sm text-ink placeholder:text-ink-3/70 focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent disabled:opacity-60"
              />
              <button
                type="button"
                onClick={() => setShowPassword((v) => !v)}
                aria-label={showPassword ? '隐藏密码' : '显示密码'}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink"
              >
                {showPassword ? <EyeOff className="h-4 w-4" aria-hidden="true" /> : <Eye className="h-4 w-4" aria-hidden="true" />}
              </button>
            </div>
          </div>

          {formError && (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-control border border-danger/35 bg-danger-soft px-3 py-2 text-xs text-danger"
            >
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              <span className="leading-relaxed">{formError}</span>
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-control bg-accent px-4 text-sm font-semibold text-white hover:bg-accent-hover active:translate-y-px transition-all disabled:opacity-60"
          >
            {submitting && <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />}
            <span>{submitting ? '登录中…' : '登录'}</span>
          </button>
        </form>

        <p className="mt-5 text-center text-[11px] text-ink-3">
          账户由 root 管理员统一创建与管理
        </p>
      </div>
    </div>
  );
}
