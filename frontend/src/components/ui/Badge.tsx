import React from 'react';
import { STATUS_LABELS } from '@/lib/constants';
import { MISSING, statusTone } from '@/lib/format';

export type BadgeTone = 'idle' | 'ok' | 'good' | 'mid' | 'info' | 'warn' | 'bad' | 'up' | 'down' | 'flat';

const TONE_CLS: Record<BadgeTone, string> = {
  idle: 'bg-surface-2 text-ink-2 border-border',
  ok: 'bg-good-soft text-good border-good/25',
  good: 'bg-good-soft text-good border-good/25',
  mid: 'bg-warn-soft text-warn border-warn/25',
  info: 'bg-accent-soft text-accent border-accent/25',
  warn: 'bg-warn-soft text-warn border-warn/25',
  bad: 'bg-danger-soft text-danger border-danger/25',
  up: 'bg-up-soft text-up border-up/25',
  down: 'bg-down-soft text-down border-down/25',
  flat: 'bg-surface-2 text-ink-2 border-border',
};

export interface BadgeProps {
  readonly label: React.ReactNode;
  readonly tone?: BadgeTone;
  readonly className?: string;
  readonly title?: string;
}

export function Badge({ label, tone = 'idle', className = '', title }: Readonly<BadgeProps>) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-[5px] border px-2 py-0.5 text-[11px] font-semibold leading-tight whitespace-nowrap ${TONE_CLS[tone] || TONE_CLS.idle} ${className}`}
    >
      {label}
    </span>
  );
}

export interface StatusBadgeProps {
  readonly status: unknown;
}

export function StatusBadge({ status }: Readonly<StatusBadgeProps>) {
  const key = String(status || '').toLowerCase();
  const label = STATUS_LABELS[key] || (status ? String(status) : MISSING);
  return <Badge label={label} tone={statusTone(status)} />;
}

export interface GradeBadgeProps {
  readonly grade?: string | null;
}

export function GradeBadge({ grade }: Readonly<GradeBadgeProps>) {
  if (!grade || grade === '-') return <Badge label="—" tone="idle" />;
  const tone: BadgeTone = grade === 'A' ? 'good' : grade === 'B' ? 'mid' : 'idle';
  return <Badge label={grade} tone={tone} className="font-mono" />;
}

export interface PassBadgeProps {
  readonly passed?: boolean | null;
  readonly reasons?: unknown[];
}

export function PassBadge({ passed, reasons = [] }: Readonly<PassBadgeProps>) {
  if (passed) {
    return (
      <Badge
        tone="good"
        label={
          <>
            <span className="h-1.5 w-1.5 rounded-full bg-good" aria-hidden="true" />
            通过
          </>
        }
      />
    );
  }
  const tip = Array.isArray(reasons) && reasons.length ? reasons.map(String).join('；') : '未通过硬过滤';
  return (
    <Badge
      tone="bad"
      title={tip}
      label={
        <>
          <span className="h-1.5 w-1.5 rounded-full bg-danger" aria-hidden="true" />
          未通过
        </>
      }
    />
  );
}

export interface StaleTagProps {
  readonly stale?: boolean;
  readonly label?: string;
}

export function StaleTag({ stale, label = '数据过期' }: Readonly<StaleTagProps>) {
  if (!stale) return null;
  return (
    <Badge
      tone="warn"
      label={label}
      title="数据日期落后于交易日历，请谨慎使用"
    />
  );
}
