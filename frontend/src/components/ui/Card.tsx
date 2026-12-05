import React from 'react';
import { dateFull, stamp } from '@/lib/format';

export interface SectionCardProps {
  readonly title?: React.ReactNode;
  readonly subtitle?: React.ReactNode;
  readonly actions?: React.ReactNode;
  readonly foot?: React.ReactNode;
  readonly children?: React.ReactNode;
  readonly className?: string;
  readonly bodyClassName?: string;
  readonly id?: string;
}

export function SectionCard({
  title,
  subtitle,
  actions,
  foot,
  children,
  className = '',
  bodyClassName = '',
  id,
}: Readonly<SectionCardProps>) {
  return (
    <section
      id={id}
      className={`flex flex-col rounded-card border border-border bg-surface shadow-card transition-colors ${className}`}
    >
      {(title || subtitle || actions) && (
        <header className="flex shrink-0 flex-wrap items-start justify-between gap-2.5 border-b border-border px-4 py-2.5">
          <div className="min-w-[180px] flex-1">
            {title && (
              <h2 className="flex flex-wrap items-center gap-2 text-[15px] font-semibold tracking-tight text-ink">
                {title}
              </h2>
            )}
            {subtitle && <p className="mt-0.5 text-xs text-ink-3 leading-relaxed">{subtitle}</p>}
          </div>
          {actions && <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">{actions}</div>}
        </header>
      )}
      {children != null && children !== '' && (
        <div className={`flex-1 p-3.5 ${bodyClassName}`}>{children}</div>
      )}
      {foot != null && foot !== '' && (
        <footer className="mt-auto shrink-0 flex flex-wrap items-center justify-between gap-2 border-t border-border bg-surface-2/50 px-4 py-1.5 text-[11px] leading-snug text-ink-3 rounded-b-card">
          {foot}
        </footer>
      )}
    </section>
  );
}

export interface KpiItem {
  readonly label: string;
  readonly value: React.ReactNode;
  readonly unit?: string;
  readonly sub?: React.ReactNode;
  readonly tone?: 'up' | 'down' | 'warn' | 'good' | 'bad' | 'info' | '';
}

export interface KpiGridProps {
  readonly items: readonly KpiItem[];
  readonly className?: string;
}

const KPI_TONE_CLS: Record<string, string> = {
  up: 'text-up',
  down: 'text-down',
  warn: 'text-warn',
  good: 'text-good',
  bad: 'text-danger',
  info: 'text-accent',
};

export function KpiGrid({ items, className = '' }: Readonly<KpiGridProps>) {
  const hasGridCols = /\bgrid-cols-/.test(className);
  return (
    <div className={`grid gap-2 ${hasGridCols ? '' : 'grid-cols-[repeat(auto-fit,minmax(140px,1fr))]'} ${className}`}>
      {items.map((item, idx) => (
        <div
          key={`${item.label}-${idx}`}
          className="flex flex-col justify-between rounded-[8px] border border-border bg-surface-2/60 px-3 py-2"
        >
          <div className="text-[11px] font-medium text-ink-3 leading-tight">{item.label}</div>
          <div className={`mt-0.5 flex items-baseline gap-1 font-mono text-[17px] font-semibold tracking-tight ${KPI_TONE_CLS[item.tone || ''] || 'text-ink'}`}>
            <span>{item.value}</span>
            {item.unit && <span className="text-[11px] font-normal text-ink-3">{item.unit}</span>}
          </div>
          {item.sub && <div className="mt-0.5 text-[11px] text-ink-3 leading-snug">{item.sub}</div>}
        </div>
      ))}
    </div>
  );
}

export interface SourceFootProps {
  readonly as_of?: unknown;
  readonly generated_at?: unknown;
  readonly source?: unknown;
  readonly extra?: React.ReactNode;
}

export function SourceFoot({ as_of, generated_at, source, extra }: Readonly<SourceFootProps>) {
  const parts: string[] = [];
  if (as_of) parts.push('数据日期 ' + dateFull(as_of));
  if (source) parts.push('来源 ' + String(source));
  if (generated_at) parts.push('更新 ' + stamp(generated_at));
  return (
    <>
      <span className="font-mono">{parts.join(' · ') || '本地物化视图'}</span>
      {extra}
    </>
  );
}
