import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface OverlapSetBarProps {
  readonly aName?: string;
  readonly bName?: string;
  readonly onlyA?: number | null;
  readonly inter?: number | null;
  readonly onlyB?: number | null;
}

export function OverlapSetBar({
  aName = 'A',
  bName = 'B',
  onlyA = 0,
  inter = 0,
  onlyB = 0,
}: Readonly<OverlapSetBarProps>) {
  const a = isNum(onlyA) ? Math.max(0, onlyA) : 0;
  const i = isNum(inter) ? Math.max(0, inter) : 0;
  const b = isNum(onlyB) ? Math.max(0, onlyB) : 0;
  const total = a + i + b;

  if (!total) {
    return <div className="text-xs text-ink-3 py-2">暂无集合构成数据</div>;
  }

  const pctA = (a / total) * 100;
  const pctI = (i / total) * 100;
  const pctB = (b / total) * 100;

  return (
    <div
      className="space-y-2 pt-1"
      role="img"
      aria-label={`集合比例：仅 ${aName} ${a} 只，交集 ${i} 只，仅 ${bName} ${b} 只`}
    >
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-surface-2">
        {a > 0 && (
          <div
            style={{ width: `${pctA.toFixed(2)}%`, backgroundColor: '#60A5FA' }}
            className="transition-all"
            title={`仅 ${aName}：${a.toLocaleString('zh-CN')} 只 (${pctA.toFixed(1)}%)`}
          />
        )}
        {i > 0 && (
          <div
            style={{ width: `${pctI.toFixed(2)}%`, backgroundColor: '#1D4ED8' }}
            className="transition-all"
            title={`交集：${i.toLocaleString('zh-CN')} 只 (${pctI.toFixed(1)}%)`}
          />
        )}
        {b > 0 && (
          <div
            style={{ width: `${pctB.toFixed(2)}%`, backgroundColor: '#F59E0B' }}
            className="transition-all"
            title={`仅 ${bName}：${b.toLocaleString('zh-CN')} 只 (${pctB.toFixed(1)}%)`}
          />
        )}
      </div>
      <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#60A5FA' }} />
          仅 {aName} <b className="font-mono text-ink">{a.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctA.toFixed(1)}%)</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#1D4ED8' }} />
          交集 <b className="font-mono text-ink">{i.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctI.toFixed(1)}%)</span>
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#F59E0B' }} />
          仅 {bName} <b className="font-mono text-ink">{b.toLocaleString('zh-CN')}</b>
          <span className="font-mono text-ink-3">({pctB.toFixed(1)}%)</span>
        </span>
      </div>
    </div>
  );
}

export interface BoardItem {
  readonly board: string;
  readonly only_a?: number;
  readonly inter?: number;
  readonly only_b?: number;
}

export interface BoardCompareChartProps {
  readonly items?: readonly BoardItem[];
  readonly aName?: string;
  readonly bName?: string;
  readonly height?: number;
}

export function BoardCompareChart({
  items = [],
  aName = 'A',
  bName = 'B',
}: Readonly<BoardCompareChartProps>) {
  if (!items.length) return <StateEmpty title="暂无板块分布数据" />;

  const maxTotal = Math.max(
    ...items.map((d) => Number(d.only_a || 0) + Number(d.inter || 0) + Number(d.only_b || 0)),
    1,
  );
  const fmtCount = (n: number) => n.toLocaleString('zh-CN');

  return (
    <div className="flex flex-col gap-2.5" role="img" aria-label="成分板块分布对比图">
      <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#60A5FA' }} />
          仅 {aName}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#1D4ED8' }} />
          交集
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#F59E0B' }} />
          仅 {bName}
        </span>
        <span className="ml-auto text-[11px] text-ink-3">右侧数值：交集 / 板块并集</span>
      </div>

      <div className="flex flex-col gap-2">
        {items.map((d) => {
          const a = Number(d.only_a || 0);
          const inter = Number(d.inter || 0);
          const b = Number(d.only_b || 0);
          const sum = a + inter + b;
          const wA = (a / maxTotal) * 100;
          const wI = (inter / maxTotal) * 100;
          const wB = (b / maxTotal) * 100;
          const tip = `${d.board}：交集 ${fmtCount(inter)} 只 · 仅${aName} ${fmtCount(a)} 只 · 仅${bName} ${fmtCount(b)} 只`;
          return (
            <div
              key={d.board}
              title={tip}
              className="grid grid-cols-[88px_minmax(0,1fr)_88px] items-center gap-2.5"
            >
              <div className="truncate text-xs font-medium text-ink-2">{d.board}</div>
              <div className="flex h-5 overflow-hidden rounded-[6px] bg-surface-2">
                {a > 0 && (
                  <div
                    style={{ width: `${wA.toFixed(2)}%`, backgroundColor: '#60A5FA' }}
                    className="flex items-center justify-center overflow-hidden font-mono text-[11px] font-semibold text-white"
                  >
                    {wA > 7 ? <span>{fmtCount(a)}</span> : null}
                  </div>
                )}
                {inter > 0 && (
                  <div
                    style={{ width: `${wI.toFixed(2)}%`, backgroundColor: '#1D4ED8' }}
                    className="flex items-center justify-center overflow-hidden font-mono text-[11px] font-semibold text-white"
                  >
                    {wI > 7 ? <span>{fmtCount(inter)}</span> : null}
                  </div>
                )}
                {b > 0 && (
                  <div
                    style={{ width: `${wB.toFixed(2)}%`, backgroundColor: '#F59E0B' }}
                    className="flex items-center justify-center overflow-hidden font-mono text-[11px] font-semibold text-white"
                  >
                    {wB > 7 ? <span>{fmtCount(b)}</span> : null}
                  </div>
                )}
              </div>
              <div className="text-right font-mono text-xs whitespace-nowrap">
                <span className="font-semibold text-accent">{fmtCount(inter)}</span>
                <span className="text-ink-3"> / {fmtCount(sum)}</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export interface IndustryItem {
  readonly ind: string;
  readonly a?: number | null;
  readonly b?: number | null;
}

export interface IndustryCompareChartProps {
  readonly items?: readonly IndustryItem[];
  readonly aName?: string;
  readonly bName?: string;
  readonly limit?: number;
  readonly height?: number;
}

export function IndustryCompareChart({
  items = [],
  aName = 'A',
  bName = 'B',
  limit = 12,
}: Readonly<IndustryCompareChartProps>) {
  const list = items
    .filter((d) => isNum(d.a) || isNum(d.b))
    .slice()
    .sort((x, y) => Math.max(y.a || 0, y.b || 0) - Math.max(x.a || 0, x.b || 0))
    .slice(0, limit);

  if (!list.length) return <StateEmpty title="暂无行业分布数据" />;

  const maxW = Math.max(...list.map((d) => Math.max(d.a || 0, d.b || 0)), 0.01);
  const pctStr = (v: number | null | undefined) => (isNum(v) ? (v * 100).toFixed(1) + '%' : '—');

  return (
    <div className="flex flex-col gap-2.5" role="img" aria-label="行业权重对比图">
      <div className="flex flex-wrap items-center gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#2563EB' }} />
          {aName}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <i className="h-2.5 w-2.5 rounded-sm" style={{ backgroundColor: '#F59E0B' }} />
          {bName}
        </span>
        <span className="ml-auto text-[11px] text-ink-3">权重占比对比（Top {list.length}）</span>
      </div>

      <div className="flex flex-col gap-2">
        {list.map((d) => {
          const wa = isNum(d.a) ? (d.a / maxW) * 100 : 0;
          const wb = isNum(d.b) ? (d.b / maxW) * 100 : 0;
          return (
            <div
              key={d.ind}
              className="grid grid-cols-[90px_minmax(0,1fr)] items-center gap-2.5"
            >
              <div className="truncate text-xs font-medium text-ink-2" title={d.ind}>
                {d.ind}
              </div>
              <div className="flex flex-col gap-1">
                <div className="flex items-center gap-2 text-[11px]">
                  <div
                    className="h-2 rounded-full transition-all"
                    style={{ width: `${wa.toFixed(2)}%`, backgroundColor: '#2563EB' }}
                  />
                  <span className="font-mono text-ink-2 shrink-0">{pctStr(d.a)}</span>
                </div>
                <div className="flex items-center gap-2 text-[11px]">
                  <div
                    className="h-2 rounded-full transition-all"
                    style={{ width: `${wb.toFixed(2)}%`, backgroundColor: '#F59E0B' }}
                  />
                  <span className="font-mono text-ink-2 shrink-0">{pctStr(d.b)}</span>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
