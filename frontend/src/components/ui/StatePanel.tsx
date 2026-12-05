import React from 'react';
import { AlertTriangle, Inbox, Info, RefreshCw } from 'lucide-react';
import { ApiError } from '@/lib/api';

export interface StateLoadingProps {
  readonly text?: string;
  readonly mode?: 'lines' | 'cards' | 'table' | 'chart';
}

export function StateLoading({ text = '正在加载…', mode = 'lines' }: Readonly<StateLoadingProps>) {
  return (
    <div className="space-y-3 py-1" role="status" aria-busy="true">
      <div className="text-xs text-ink-3">{text}</div>
      {mode === 'cards' && (
        <div className="grid grid-cols-[repeat(auto-fit,minmax(148px,1fr))] gap-2.5">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="space-y-2 rounded-[8px] border border-border bg-surface-2/50 p-3">
              <div className="skeleton-shimmer h-2.5 w-2/5 rounded" />
              <div className="skeleton-shimmer h-6 w-3/4 rounded" />
              <div className="skeleton-shimmer h-2.5 w-1/2 rounded" />
            </div>
          ))}
        </div>
      )}
      {mode === 'chart' && (
        <div className="skeleton-shimmer h-60 w-full rounded-[8px] border border-border" />
      )}
      {mode === 'table' && (
        <div className="space-y-2">
          {[0, 1, 2, 3, 4].map((r) => (
            <div key={r} className="grid grid-cols-6 gap-3 py-1.5 border-b border-border/60">
              {[0, 1, 2, 3, 4, 5].map((c) => (
                <div key={c} className="skeleton-shimmer h-3 rounded" />
              ))}
            </div>
          ))}
        </div>
      )}
      {mode === 'lines' && (
        <div className="space-y-2">
          <div className="skeleton-shimmer h-3 w-full rounded" />
          <div className="skeleton-shimmer h-3 w-5/6 rounded" />
          <div className="skeleton-shimmer h-3 w-2/3 rounded" />
        </div>
      )}
    </div>
  );
}

export interface EmptyAction {
  readonly label: string;
  readonly onClick: () => void;
  readonly primary?: boolean;
}

export interface StateEmptyProps {
  readonly title: string;
  readonly desc?: string;
  readonly actions?: readonly EmptyAction[];
}

export function StateEmpty({ title, desc, actions = [] }: Readonly<StateEmptyProps>) {
  return (
    <div className="flex flex-col items-center justify-center rounded-[8px] border border-dashed border-border-strong bg-surface-2/40 px-4 py-8 text-center">
      <Inbox className="mb-2 h-7 w-7 text-ink-3" aria-hidden="true" />
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {desc && <p className="mt-1 max-w-xl text-xs text-ink-2 leading-relaxed">{desc}</p>}
      {actions.length > 0 && (
        <div className="mt-4 flex flex-wrap justify-center gap-2">
          {actions.map((act, idx) => (
            <button
              key={idx}
              type="button"
              onClick={act.onClick}
              className={
                act.primary
                  ? 'inline-flex items-center gap-1.5 rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover active:translate-y-px transition'
                  : 'inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink hover:bg-surface-2 active:translate-y-px transition'
              }
            >
              {act.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export interface StateErrorProps {
  readonly error: unknown;
  readonly title?: string;
  readonly hint?: string;
  readonly onRetry?: () => void;
}

export function StateError({ error, title = '加载失败', hint, onRetry }: Readonly<StateErrorProps>) {
  const err = error as Partial<ApiError> & { message?: string };
  const msg = err && err.message ? err.message : String(error || '未知错误');
  const code = err && err.code ? String(err.code) : '';
  return (
    <div className="rounded-[8px] border border-danger/30 bg-danger-soft px-4 py-3.5 text-xs">
      <div className="flex items-start gap-2.5">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-danger" aria-hidden="true" />
        <div className="flex-1 min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2 font-semibold text-danger">
            <span>{title}</span>
            {code && <span className="font-mono text-[10px] opacity-80">[{code}]</span>}
          </div>
          <p className="text-ink leading-relaxed">{msg}</p>
          {hint && <p className="text-ink-2 leading-relaxed">{hint}</p>}
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 inline-flex items-center gap-1 rounded-control border border-border-strong bg-surface px-2.5 py-1 text-xs font-medium text-ink hover:bg-surface-2"
            >
              <RefreshCw className="h-3 w-3" aria-hidden="true" />
              重试
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export interface InlineNoticeProps {
  readonly children: React.ReactNode;
  readonly tone?: 'info' | 'warn' | 'error' | 'good';
  readonly className?: string;
}

export function InlineNotice({ children, tone = 'info', className = '' }: Readonly<InlineNoticeProps>) {
  const cls =
    tone === 'warn'
      ? 'border-warn/30 bg-warn-soft text-ink'
      : tone === 'error'
        ? 'border-danger/30 bg-danger-soft text-ink'
        : tone === 'good'
          ? 'border-good/30 bg-good-soft text-ink'
          : 'border-accent/25 bg-accent-soft text-ink';
  const iconCls =
    tone === 'warn' ? 'text-warn' : tone === 'error' ? 'text-danger' : tone === 'good' ? 'text-good' : 'text-accent';
  return (
    <div className={`flex items-start gap-2 rounded-[8px] border px-3 py-2 text-xs leading-relaxed ${cls} ${className}`}>
      <Info className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${iconCls}`} aria-hidden="true" />
      <div className="flex-1 min-w-0">{children}</div>
    </div>
  );
}
