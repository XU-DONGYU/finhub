import { humanizeKey, isNum } from '@/lib/format';
import { FIELD_LABELS } from './constants';
import { formatScalar } from './helpers';

export function KvList({ source, skip = [] }: { readonly source: Record<string, unknown>; readonly skip?: readonly string[] }) {
  const keys = Object.keys(source)
    .filter((k) => !skip.includes(k))
    .filter((k) => {
      const v = source[k];
      return isNum(v) || typeof v === 'string' || typeof v === 'boolean';
    });
  if (!keys.length) return <p className="text-xs text-ink-3">该区块没有可展示的标量字段。</p>;
  return (
    <dl className="grid grid-cols-1 gap-x-4 gap-y-1.5 sm:grid-cols-2 text-xs">
      {keys.map((k) => {
        const v = source[k];
        const disp = isNum(v) ? formatScalar(v) : typeof v === 'boolean' ? (v ? '是' : '否') : String(v);
        return (
          <div key={k} className="flex items-baseline justify-between gap-2 border-b border-border/50 py-1">
            <dt className="text-ink-2">
              {FIELD_LABELS[k] || humanizeKey(k)}
              <span className="ml-1 font-mono text-[10px] text-ink-3">{k}</span>
            </dt>
            <dd className="font-mono font-medium text-ink">{disp}</dd>
          </div>
        );
      })}
    </dl>
  );
}
