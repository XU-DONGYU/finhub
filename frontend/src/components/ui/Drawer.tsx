import React, { useEffect } from 'react';
import { X } from 'lucide-react';

export interface DrawerProps {
  readonly open: boolean;
  readonly title: string;
  readonly subtitle?: string;
  readonly onClose: () => void;
  readonly children: React.ReactNode;
  readonly foot?: React.ReactNode;
  readonly widthClass?: string;
}

export function Drawer({
  open,
  title,
  subtitle,
  onClose,
  children,
  foot,
  widthClass = 'max-w-[680px]',
}: Readonly<DrawerProps>) {
  useEffect(() => {
    if (!open) return;
    document.body.classList.add('drawer-open');
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => {
      document.body.classList.remove('drawer-open');
      window.removeEventListener('keydown', onKey);
    };
  }, [open, onClose]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label={title}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        className={`flex h-full w-full ${widthClass} flex-col border-l border-border bg-surface shadow-drawer`}
      >
        <header className="flex items-start justify-between gap-3 border-b border-border px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="truncate text-base font-semibold text-ink">{title}</h2>
            {subtitle && <p className="mt-0.5 truncate font-mono text-xs text-ink-3">{subtitle}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭抽屉"
            className="rounded-control border border-border p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </header>
        <div className="flex-1 overflow-y-auto p-5 space-y-4">{children}</div>
        {foot && (
          <footer className="flex items-center justify-between gap-2 border-t border-border bg-surface-2/60 px-5 py-2.5 text-xs text-ink-3">
            {foot}
          </footer>
        )}
      </aside>
    </div>
  );
}
