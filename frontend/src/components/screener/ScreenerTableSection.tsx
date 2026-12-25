import { ASSETS } from '@/lib/constants';
import {
  arr,
  days,
  int,
  isNum,
  MISSING,
  money,
  num,
  obj,
  price,
  ratioPct,
  scoreValue,
  signedPct,
  years,
} from '@/lib/format';
import { Badge, PassBadge } from '@/components/ui/Badge';
import { SectionCard } from '@/components/ui/Card';
import { DataTable, TableColumn } from '@/components/ui/DataTable';
import { Pager } from '@/components/ui/Pager';
import { StateEmpty, StateError, StateLoading } from '@/components/ui/StatePanel';
import { COLUMN_TIPS, pctField, percentValue, signedPctField } from './constants';

export interface ScreenerColumnHandlers {
  readonly onAnalyze: (code: string) => void;
  readonly onOpenDetail: (code: string) => void;
}

export function buildScreenerColumns(
  asset: string,
  { onAnalyze, onOpenDetail }: ScreenerColumnHandlers,
): TableColumn<Record<string, unknown>>[] {
  const meta = ASSETS[asset] || ASSETS.stock;
  const renderCode = (row: Record<string, unknown>) => <span className="font-mono font-medium text-accent">{String(row.code || MISSING)}</span>;
  const renderName = (subKey: string) => (row: Record<string, unknown>) => (
    <div className="leading-tight">
      <div className="font-medium text-ink">{String(row.name || MISSING)}</div>
      {Boolean(row[subKey]) && <div className="text-[11px] text-ink-3">{String(row[subKey])}</div>}
    </div>
  );
  const renderScore = (row: Record<string, unknown>) => {
    const val = scoreValue(row.score);
    if (val == null) return <span className="text-ink-3">—</span>;
    const barCls = val >= 70 ? 'bg-good' : val >= 55 ? 'bg-warn' : 'bg-ink-3';
    return (
      <div className="inline-flex items-center gap-2">
        <span className="font-mono font-semibold text-ink">{val.toFixed(1)}</span>
        <span className="h-1.5 w-10 overflow-hidden rounded-full bg-surface-3">
          <span className={`block h-full rounded-full ${barCls}`} style={{ width: `${val.toFixed(1)}%` }} />
        </span>
      </div>
    );
  };
  const renderChange = (row: Record<string, unknown>) => {
    const val = percentValue(row, 'change_pct');
    if (!isNum(val)) return <span className="text-ink-3">{MISSING}</span>;
    const cls = val > 0 ? 'text-up' : val < 0 ? 'text-down' : 'text-ink-2';
    return <span className={`font-mono ${cls}`}>{signedPct(val, 2)}</span>;
  };
  const renderAction = (row: Record<string, unknown>) => (
    <div className="inline-flex items-center gap-1.5">
      <button
        type="button"
        data-analyze={String(row.code || '')}
        onClick={() => onAnalyze(String(row.code || ''))}
        className="rounded-[5px] bg-accent px-2 py-1 text-[11px] font-medium text-white hover:bg-accent-hover"
        title={`打开网格分析并自动分析 ${String(row.code || '')}`}
      >
        分析
      </button>
      <button
        type="button"
        data-detail={String(row.code || '')}
        onClick={() => onOpenDetail(String(row.code || ''))}
        className="rounded-[5px] border border-border-strong bg-surface px-2 py-1 text-[11px] font-medium text-ink hover:bg-surface-2"
      >
        详情
      </button>
    </div>
  );
  const renderStatus = (row: Record<string, unknown>) => (
    <PassBadge passed={Boolean(row.passed)} reasons={arr(row.fail_reasons)} />
  );

  const decisionCols: TableColumn<Record<string, unknown>>[] = [
    {
      key: 'plan_band',
      label: '建议区间',
      sortable: false,
      tip: COLUMN_TIPS.plan_band,
      render: (r) => {
        const plan = obj(r.plan);
        if (!isNum(plan.lower) || !isNum(plan.upper)) return <span className="text-ink-3">{MISSING}</span>;
        return (
          <div className="leading-tight">
            <div className="font-mono text-xs font-medium text-ink">
              {price(plan.lower, meta.digits)} ~ {price(plan.upper, meta.digits)}
            </div>
            {isNum(plan.stop_loss) && (
              <div className="font-mono text-[10px] text-ink-3">止损 {price(plan.stop_loss, meta.digits)}</div>
            )}
          </div>
        );
      },
    },
    {
      key: 'plan_step',
      label: '格距与费率',
      sortable: false,
      tip: COLUMN_TIPS.plan_step,
      render: (r) => {
        const plan = obj(r.plan);
        if (!isNum(plan.step_pct)) return <span className="text-ink-3">{MISSING}</span>;
        const cover = isNum(plan.cost_cover) ? Number(plan.cost_cover) : null;
        return (
          <div className="leading-tight">
            <div className="flex items-center gap-1.5 font-mono text-xs text-ink">
              <span>{ratioPct(plan.step_pct, 2)}</span>
              {plan.lot_affordable === false && <Badge label="不足1手" tone="warn" />}
            </div>
            {cover != null && (
              <div className={`font-mono text-[10px] ${cover < 3 ? 'text-warn' : 'text-ink-3'}`}>
                覆盖 {num(cover, 1)}×
              </div>
            )}
          </div>
        );
      },
    },
    {
      key: 'price_level',
      label: '当前水位',
      sortable: false,
      tip: COLUMN_TIPS.price_level,
      render: (r) => {
        const plan = obj(r.plan);
        const lo = isNum(r.p20) ? Number(r.p20) : isNum(plan.lower) ? Number(plan.lower) : null;
        const hi = isNum(r.p80) ? Number(r.p80) : isNum(plan.upper) ? Number(plan.upper) : null;
        const cur = isNum(r.close) ? Number(r.close) : null;
        if (lo == null || hi == null || cur == null || hi <= lo) {
          return <span className="text-ink-3">{MISSING}</span>;
        }
        const pos = (cur - lo) / (hi - lo);
        const pctText = `${Math.round(pos * 100)}%`;
        if (pos < 0) {
          return (
            <div className="inline-flex items-center gap-1.5">
              <Badge label="破下轨" tone="bad" />
              <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
            </div>
          );
        }
        if (pos <= 0.3) {
          return (
            <div className="inline-flex items-center gap-1.5">
              <Badge label="低位建仓" tone="good" />
              <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
            </div>
          );
        }
        if (pos < 0.7) {
          return (
            <div className="inline-flex items-center gap-1.5">
              <Badge label="中位震荡" tone="info" />
              <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
            </div>
          );
        }
        if (pos <= 1) {
          return (
            <div className="inline-flex items-center gap-1.5">
              <Badge label="高位慎追" tone="warn" />
              <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
            </div>
          );
        }
        return (
          <div className="inline-flex items-center gap-1.5">
            <Badge label="破上轨" tone="warn" />
            <span className="font-mono text-[11px] text-ink-3">{pctText}</span>
          </div>
        );
      },
    },
  ];

  const commonEnd: TableColumn<Record<string, unknown>>[] = [
    { key: 'status', label: '状态', sortable: false, tip: COLUMN_TIPS.status, render: renderStatus },
    { key: 'action', label: '操作', sortable: false, sticky: 'right', width: '116px', tip: COLUMN_TIPS.action, render: renderAction },
  ];

  if (asset === 'cb') {
    return [
      { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
      { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('stock_name') },
      { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
      { key: 'cb_price', label: '转债价', sortKey: 'cb_price', tip: COLUMN_TIPS.cb_price, render: (r) => price(isNum(r.cb_price) ? r.cb_price : r.close, 3) },
      { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
      ...decisionCols,
      { key: 'premium_rate', label: '转股溢价率', sortKey: 'premium_rate', tip: COLUMN_TIPS.premium_rate, render: (r) => ratioPct(r.premium_rate, 2) },
      { key: 'pure_bond_premium', label: '纯债溢价率', sortKey: 'pure_bond_premium', tip: COLUMN_TIPS.pure_bond_premium, render: (r) => ratioPct(r.pure_bond_premium, 2) },
      { key: 'double_low', label: '双低', sortKey: 'double_low', tip: COLUMN_TIPS.double_low, render: (r) => num(r.double_low, 1) },
      { key: 'remain_years', label: '剩余期限', sortKey: 'remain_years', tip: COLUMN_TIPS.remain_years, render: (r) => years(r.remain_years) },
      { key: 'issue_scale', label: '发行规模', sortKey: 'issue_scale', tip: COLUMN_TIPS.issue_scale, render: (r) => (isNum(r.issue_scale) ? (r.issue_scale as number).toFixed(1) + ' 亿' : MISSING) },
      { key: 'rating', label: '评级', sortKey: 'rating_rank', tip: COLUMN_TIPS.rating, render: (r) => <Badge label={String(r.rating || MISSING)} tone="info" /> },
      { key: 'avg_amount', label: '日均成交额', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
      {
        key: 'redeem',
        label: '强赎进度',
        sortKey: 'redeem_progress',
        tip: COLUMN_TIPS.redeem,
        render: (r) => {
          if (!isNum(r.redeem_days) || !isNum(r.redeem_need) || (r.redeem_need as number) <= 0) return MISSING;
          const trig = Boolean(r.redeem_triggered) || (r.redeem_days as number) >= (r.redeem_need as number);
          return <span className={trig ? 'text-danger font-semibold' : ''}>{String(r.redeem_days)} / {String(r.redeem_need)}</span>;
        },
      },
      { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
      { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
      ...commonEnd,
    ];
  }

  if (asset === 'us_etf') {
    return [
      { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
      { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('') },
      { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
      { key: 'close', label: '收盘价', sortKey: 'close', tip: COLUMN_TIPS.close, render: (r) => price(r.close, meta.digits) },
      { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
      ...decisionCols,
      { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
      { key: 'atr_pct', label: 'ATR%', sortKey: 'atr_pct', tip: COLUMN_TIPS.atr_pct, render: (r) => pctField(r, 'atr_pct', 2) },
      { key: 'half_life', label: '半衰期', sortKey: 'half_life', tip: COLUMN_TIPS.half_life, render: (r) => days(r.half_life) },
      { key: 'hurst', label: 'Hurst', sortKey: 'hurst', tip: COLUMN_TIPS.hurst, render: (r) => num(r.hurst, 2) },
      { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
      { key: 'ch_width', label: '通道宽度', sortKey: 'ch_width', tip: COLUMN_TIPS.ch_width, render: (r) => pctField(r, 'ch_width', 2) },
      { key: 'avg_amount', label: '日均成交额(美元)', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
      ...commonEnd,
    ];
  }

  const base: TableColumn<Record<string, unknown>>[] = [
    { key: 'code', label: '代码', sortKey: 'code', sticky: 'left', width: '92px', tip: COLUMN_TIPS.code, render: renderCode },
    { key: 'name', label: '名称', sortKey: 'name', tip: COLUMN_TIPS.name, render: renderName('sector') },
    { key: 'score', label: '评分', sortKey: 'score', tip: COLUMN_TIPS.score, render: renderScore },
    { key: 'close', label: '收盘价', sortKey: 'close', tip: COLUMN_TIPS.close, render: (r) => price(r.close, meta.digits) },
    { key: 'change_pct', label: '涨跌幅', sortKey: 'change_pct', tip: COLUMN_TIPS.change_pct, render: renderChange },
    ...decisionCols,
    { key: 'vol_ann', label: '年化波动', sortKey: 'vol_ann', tip: COLUMN_TIPS.vol_ann, render: (r) => pctField(r, 'vol_ann', 1) },
    { key: 'atr_pct', label: 'ATR%', sortKey: 'atr_pct', tip: COLUMN_TIPS.atr_pct, render: (r) => pctField(r, 'atr_pct', 2) },
    { key: 'adf_p', label: 'ADF p', sortKey: 'adf_p', tip: COLUMN_TIPS.adf_p, render: (r) => num(r.adf_p, 3) },
    { key: 'hurst', label: 'Hurst', sortKey: 'hurst', tip: COLUMN_TIPS.hurst, render: (r) => num(r.hurst, 2) },
    { key: 'half_life', label: '半衰期', sortKey: 'half_life', tip: COLUMN_TIPS.half_life, render: (r) => days(r.half_life) },
    { key: 'adx', label: 'ADX', sortKey: 'adx', tip: COLUMN_TIPS.adx, render: (r) => num(r.adx, 1) },
    { key: 'ch_width', label: '通道宽度', sortKey: 'ch_width', tip: COLUMN_TIPS.ch_width, render: (r) => pctField(r, 'ch_width', 2) },
    { key: 'crossings', label: '穿越次数', sortKey: 'crossings', tip: COLUMN_TIPS.crossings, render: (r) => int(r.crossings) },
    { key: 'slope_ann', label: '趋势斜率', sortKey: 'slope_ann', tip: COLUMN_TIPS.slope_ann, render: (r) => signedPctField(r, 'slope_ann', 1) },
    { key: 'avg_amount', label: '20日均成交额', sortKey: 'avg_amount', tip: COLUMN_TIPS.avg_amount, render: (r) => money(r.avg_amount) },
  ];
  if (asset === 'stock') {
    base.push(
      { key: 'turnover', label: '换手率', sortKey: 'turnover', tip: COLUMN_TIPS.turnover, render: (r) => ratioPct(r.turnover, 2) },
      { key: 'limit_ratio', label: '涨跌停占比', sortKey: 'limit_ratio', tip: COLUMN_TIPS.limit_ratio, render: (r) => ratioPct(r.limit_ratio, 2) },
    );
  }
  base.push({ key: 'suspend_ratio', label: '停牌占比', sortKey: 'suspend_ratio', tip: COLUMN_TIPS.suspend_ratio, render: (r) => ratioPct(r.suspend_ratio, 2) });
  return [...base, ...commonEnd];
}

export interface ScreenerTableSectionProps {
  readonly asset: string;
  readonly onlyPass: boolean;
  readonly activeWaterline: 'low' | 'not_high' | null;
  readonly q: string;
  readonly rows: Record<string, unknown>[];
  readonly visibleColumns: TableColumn<Record<string, unknown>>[];
  readonly sort: string;
  readonly order: 'asc' | 'desc';
  readonly density: 'compact' | 'standard';
  readonly hasRun: boolean;
  readonly totalCount: number;
  readonly currentPage: number;
  readonly totalPages: number | undefined;
  readonly pageSize: number;
  readonly isLoading: boolean;
  readonly isError: boolean;
  readonly error: unknown;
  readonly onSort: (key: string) => void;
  readonly onRowClick: (code: string) => void;
  readonly onPageChange: (next: number) => void;
  readonly onShowAll: () => void;
  readonly onClearSearch: () => void;
  readonly onRetry: () => void;
  readonly onGoOps: () => void;
}

export function ScreenerTableSection({
  asset,
  onlyPass,
  activeWaterline,
  q,
  rows,
  visibleColumns,
  sort,
  order,
  density,
  hasRun,
  totalCount,
  currentPage,
  totalPages,
  pageSize,
  isLoading,
  isError,
  error,
  onSort,
  onRowClick,
  onPageChange,
  onShowAll,
  onClearSearch,
  onRetry,
  onGoOps,
}: Readonly<ScreenerTableSectionProps>) {
  return (
    <SectionCard
      title={
        <span className="text-xs font-normal text-ink-2">
          {(ASSETS[asset] || ASSETS.stock).full} · 共 <b className="font-mono text-ink">{int(totalCount)}</b> 条
          {' · '}
          {onlyPass ? '仅看通过' : '含未通过'}
          {activeWaterline && (
            <>
              {' · '}
              <span className="text-accent font-medium">
                {activeWaterline === 'low' ? '低水位 ≤30%' : '排除高位 ≥70%'}
              </span>
            </>
          )}
          {' · '}
          第 <span className="font-mono">{int(currentPage)}</span> 页
        </span>
      }
      actions={<span className="text-[11px] text-ink-3">点击行查看详情抽屉 · 点击表头 ⓘ 查指标口径</span>}
      bodyClassName="p-0"
    >
      {isLoading && !rows.length ? (
        <div className="p-4">
          <StateLoading mode="table" text="正在加载筛选榜单…" />
        </div>
      ) : isError ? (
        <div className="p-4">
          <StateError error={error} title="标的列表加载失败" onRetry={onRetry} />
        </div>
      ) : !rows.length ? (
        <div className="p-4">
          {hasRun ? (
            <StateEmpty
              title="没有符合条件的标的"
              desc="本轮筛选已执行，但没有标的通过当前条件。试试关闭「只看通过」、清空搜索词或降低最低分。"
              actions={[
                ...(onlyPass ? [{ label: '显示全部（含未通过）', onClick: onShowAll }] : []),
                ...(q ? [{ label: '清空搜索', onClick: onClearSearch }] : []),
                { label: '重新加载', onClick: onRetry, primary: true },
              ]}
            />
          ) : (
            <StateEmpty
              title="尚未执行筛选"
              desc="当前数据库还没有筛选结果，这不等于「市场上没有合格标的」。请先运行一次筛选，再回来查看。"
              actions={[
                { label: '前往数据与任务', onClick: onGoOps, primary: true },
                { label: '重新加载', onClick: onRetry },
              ]}
            />
          )}
        </div>
      ) : (
        <>
          <DataTable
            columns={visibleColumns}
            rows={rows}
            sortKey={sort}
            sortOrder={order}
            onSort={onSort}
            density={density}
            scrollHint
            rowKey={(r, i) => String(r.code || i)}
            onRowClick={(r) => onRowClick(String(r.code || ''))}
            rowClassName={(r) => (r.passed ? '' : 'opacity-80')}
          />
          <Pager
            page={currentPage}
            totalPages={totalPages}
            total={totalCount}
            pageSize={pageSize}
            unit="只"
            onPageChange={onPageChange}
          />
        </>
      )}
    </SectionCard>
  );
}
