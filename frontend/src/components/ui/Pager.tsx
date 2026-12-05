import { ChevronLeft, ChevronRight } from 'lucide-react';
import { int, isNum } from '@/lib/format';

export interface PagerProps {
  readonly page: number;
  readonly totalPages?: number;
  readonly total?: number;
  readonly pageSize: number;
  readonly unit?: string;
  readonly onPageChange: (nextPage: number) => void;
}

export function Pager({
  page,
  totalPages,
  total,
  pageSize,
  unit = '条',
  onPageChange,
}: Readonly<PagerProps>) {
  const safeTotalPages = isNum(totalPages) && totalPages > 0
    ? totalPages
    : Math.max(1, Math.ceil((total || 0) / Math.max(1, pageSize)));

  if (safeTotalPages <= 1 && (!total || total <= pageSize)) {
    return null;
  }

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border px-4 py-2.5 text-xs text-ink-2">
      <div className="font-mono">
        第 <b>{int(page)}</b> / {int(safeTotalPages)} 页
        {isNum(total) && (
          <span className="ml-2 text-ink-3">共 {int(total)} {unit}</span>
        )}
      </div>
      <div className="flex items-center gap-1.5">
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPageChange(1)}
          className="rounded-control border border-border bg-surface px-2 py-1 hover:bg-surface-2 disabled:opacity-40 disabled:pointer-events-none"
        >
          首页
        </button>
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          className="inline-flex items-center gap-0.5 rounded-control border border-border bg-surface px-2 py-1 hover:bg-surface-2 disabled:opacity-40 disabled:pointer-events-none"
        >
          <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
          上一页
        </button>
        <button
          type="button"
          disabled={page >= safeTotalPages}
          onClick={() => onPageChange(page + 1)}
          className="inline-flex items-center gap-0.5 rounded-control border border-border bg-surface px-2 py-1 hover:bg-surface-2 disabled:opacity-40 disabled:pointer-events-none"
        >
          下一页
          <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
        <button
          type="button"
          disabled={page >= safeTotalPages}
          onClick={() => onPageChange(safeTotalPages)}
          className="rounded-control border border-border bg-surface px-2 py-1 hover:bg-surface-2 disabled:opacity-40 disabled:pointer-events-none"
        >
          末页
        </button>
      </div>
    </div>
  );
}
