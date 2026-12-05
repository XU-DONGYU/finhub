import React, { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, Info, X } from 'lucide-react';
import { MISSING } from '@/lib/format';

export interface TableColumn<T> {
  readonly key: string;
  readonly label: string;
  readonly align?: 'left' | 'right' | 'center';
  readonly sortable?: boolean;
  readonly sortKey?: string;
  readonly tip?: string;
  readonly sticky?: 'left' | 'right';
  readonly width?: string;
  readonly render?: (row: T, index: number) => React.ReactNode;
}

export interface DataTableProps<T> {
  readonly columns: readonly TableColumn<T>[];
  readonly rows: readonly T[];
  readonly sortKey?: string;
  readonly sortOrder?: 'asc' | 'desc';
  readonly onSort?: (key: string) => void;
  readonly onRowClick?: (row: T) => void;
  readonly rowKey?: (row: T, index: number) => string;
  readonly rowClassName?: (row: T) => string;
  readonly density?: 'compact' | 'standard';
  readonly empty?: React.ReactNode;
  readonly className?: string;
  readonly scrollHint?: boolean;
}

export function DataTable<T extends Record<string, any>>({
  columns,
  rows,
  sortKey,
  sortOrder = 'desc',
  onSort,
  onRowClick,
  rowKey,
  rowClassName,
  density = 'standard',
  empty,
  className = '',
  scrollHint = false,
}: Readonly<DataTableProps<T>>) {
  const [activeTip, setActiveTip] = useState<{ key: string; label: string; text: string; left: number; top: number } | null>(null);
  const [hasOverflow, setHasOverflow] = useState(false);
  const wrapRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const check = () => setHasOverflow(el.scrollWidth > el.clientWidth + 4);
    check();
    const ro = new ResizeObserver(check);
    ro.observe(el);
    return () => ro.disconnect();
  }, [columns, rows]);

  useEffect(() => {
    if (!activeTip) return;
    const onDocClick = (e: MouseEvent) => {
      const target = e.target as Element | null;
      if (target && (target.closest('[data-th-tip-trigger]') || target.closest('[data-th-tip-box]'))) return;
      setActiveTip(null);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setActiveTip(null);
    };
    const onScroll = () => setActiveTip(null);
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onKey);
    window.addEventListener('scroll', onScroll, true);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKey);
      window.removeEventListener('scroll', onScroll, true);
    };
  }, [activeTip]);

  if (!rows.length) {
    return <>{empty || null}</>;
  }

  const cellPad = density === 'compact' ? 'px-2.5 py-1.5 text-xs' : 'px-3 py-2 text-[13px]';
  const headPad = density === 'compact' ? 'px-2.5 py-2 text-[11px]' : 'px-3 py-2.5 text-xs';

  return (
    <div className={`relative ${className}`}>
      {scrollHint && hasOverflow && (
        <div className="flex justify-end px-3 py-1 text-[11px] text-ink-3 border-b border-border bg-surface-2/40">
          左右滑动查看全部列 →
        </div>
      )}
      <div ref={wrapRef} className="w-full overflow-x-auto">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="border-b border-border bg-surface-2 text-ink-2">
              {columns.map((col) => {
                const sKey = col.sortKey || col.key;
                const sortable = Boolean(onSort && col.sortable !== false);
                const sorted = sortable && sortKey === sKey;
                const alignCls =
                  col.align === 'right' ? 'text-right' : col.align === 'center' ? 'text-center' : 'text-left';
                const stickyCls =
                  col.sticky === 'left'
                    ? 'sticky-col-left bg-surface-2 border-r border-border'
                    : col.sticky === 'right'
                      ? 'sticky-col-right bg-surface-2 border-l border-border'
                      : '';
                return (
                  <th
                    key={col.key}
                    style={col.width ? { minWidth: col.width, width: col.width } : undefined}
                    aria-sort={sorted ? (sortOrder === 'desc' ? 'descending' : 'ascending') : 'none'}
                    className={`${headPad} ${alignCls} ${stickyCls} whitespace-nowrap font-semibold select-none ${
                      sortable ? 'cursor-pointer hover:text-ink' : ''
                    } ${sorted ? 'text-accent' : ''}`}
                    onClick={sortable ? () => onSort?.(sKey) : undefined}
                  >
                    <span className="inline-flex items-center gap-1">
                      <span>{col.label}</span>
                      {sorted && (
                        sortOrder === 'desc'
                          ? <ArrowDown className="h-3 w-3 shrink-0" aria-hidden="true" />
                          : <ArrowUp className="h-3 w-3 shrink-0" aria-hidden="true" />
                      )}
                      {col.tip && (
                        <button
                          type="button"
                          data-th-tip-trigger
                          aria-label={`${col.label} 指标解释`}
                          aria-expanded={activeTip?.key === col.key}
                          title={`${col.label} 指标解释（点击查看）`}
                          onClick={(e) => {
                            e.stopPropagation();
                            if (activeTip?.key === col.key) {
                              setActiveTip(null);
                              return;
                            }
                            const rect = e.currentTarget.getBoundingClientRect();
                            const left = Math.min(Math.max(12, rect.left - 110), Math.max(12, window.innerWidth - 292));
                            const top = rect.bottom + 8 + 140 > window.innerHeight ? Math.max(12, rect.top - 130) : rect.bottom + 8;
                            setActiveTip({ key: col.key, label: col.label, text: col.tip!, left, top });
                          }}
                          className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-ink-3 hover:bg-surface-3 hover:text-accent"
                        >
                          <Info className="h-3 w-3" aria-hidden="true" />
                        </button>
                      )}
                    </span>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody className="divide-y divide-border/70">
            {rows.map((row, rIdx) => {
              const key = rowKey ? rowKey(row, rIdx) : String(rIdx);
              const extraRowCls = rowClassName ? rowClassName(row) : '';
              return (
                <tr
                  key={key}
                  onClick={
                    onRowClick
                      ? (e) => {
                          const target = e.target as Element | null;
                          if (target && target.closest('a,button,input,select')) return;
                          onRowClick(row);
                        }
                      : undefined
                  }
                  className={`bg-surface hover:bg-surface-2/80 transition-colors ${
                    onRowClick ? 'cursor-pointer' : ''
                  } ${extraRowCls}`}
                >
                  {columns.map((col) => {
                    const alignCls =
                      col.align === 'right'
                        ? 'text-right font-mono'
                        : col.align === 'center'
                          ? 'text-center'
                          : 'text-left';
                    const stickyCls =
                      col.sticky === 'left'
                        ? 'sticky-col-left border-r border-border/80'
                        : col.sticky === 'right'
                          ? 'sticky-col-right border-l border-border/80'
                          : '';
                    const content = col.render
                      ? col.render(row, rIdx)
                      : row[col.key] == null || row[col.key] === ''
                        ? MISSING
                        : String(row[col.key]);
                    return (
                      <td key={col.key} className={`${cellPad} ${alignCls} ${stickyCls} whitespace-nowrap`}>
                        {content}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {activeTip && (
        <div
          data-th-tip-box
          role="tooltip"
          style={{ left: `${activeTip.left}px`, top: `${activeTip.top}px` }}
          className="fixed z-50 w-72 rounded-card border border-border-strong bg-surface p-3 text-xs shadow-drawer"
        >
          <div className="mb-1 flex items-center justify-between gap-2 font-semibold text-ink">
            <span>{activeTip.label}</span>
            <button
              type="button"
              aria-label="关闭解释"
              onClick={() => setActiveTip(null)}
              className="text-ink-3 hover:text-ink"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>
          <p className="text-ink-2 leading-relaxed">{activeTip.text}</p>
        </div>
      )}
    </div>
  );
}
