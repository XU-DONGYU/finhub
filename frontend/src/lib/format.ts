/**
 * 展示层格式化与通用小工具。
 * 单位约定：
 * - 金额：元；份额：份；
 * - 字段名以 `_pct` 结尾的展示字段是百分数值（1.23 表示 1.23%），用 pct()；
 * - 其余比率字段是小数（0.0123 表示 1.23%），用 ratioPct()；
 * - 缺失一律显示 "—"，不补零。
 */

export const MISSING = '—';

export function isNum(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

export function isObj(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function clamp(value: number, lower: number, upper: number): number {
  return Math.min(upper, Math.max(lower, value));
}

export function text(value: unknown): string {
  return value == null || value === '' ? MISSING : String(value);
}

export function num(value: unknown, digits = 1): string {
  return isNum(value) ? value.toFixed(digits) : MISSING;
}

export function fmt(value: unknown, digits = 2): string {
  const n = Number(value);
  return value != null && value !== '' && isNum(n) ? n.toFixed(digits) : MISSING;
}

export function int(value: unknown): string {
  if (!isNum(value)) return MISSING;
  return Math.round(value).toLocaleString('zh-CN');
}

export function price(value: unknown, digits = 2): string {
  return isNum(value) ? value.toFixed(digits) : MISSING;
}

export function pct(value: unknown, digits = 1): string {
  return isNum(value) ? value.toFixed(digits) + '%' : MISSING;
}

export function ratioPct(value: unknown, digits = 1): string {
  return isNum(value) ? (value * 100).toFixed(digits) + '%' : MISSING;
}

export function signedPct(value: unknown, digits = 1): string {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + value.toFixed(digits) + '%';
}

export function signedRatioPct(value: unknown, digits = 1): string {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + (value * 100).toFixed(digits) + '%';
}

export function signedNum(value: unknown, digits = 2): string {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + value.toFixed(digits);
}

export function money(value: unknown, digits = 2): string {
  if (!isNum(value)) return MISSING;
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  if (abs >= 1e8) return sign + (abs / 1e8).toFixed(digits) + '亿';
  if (abs >= 1e4) return sign + (abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1) + '万';
  return sign + Math.round(abs).toLocaleString('zh-CN');
}

export function yi(value: unknown, digits = 2): string {
  if (!isNum(value)) return MISSING;
  return (value / 1e8).toFixed(digits);
}

export function sharesYi(value: unknown, digits = 2): string {
  if (!isNum(value)) return MISSING;
  return (value / 1e8).toFixed(digits);
}

export function wan(value: unknown, digits = 1): string {
  if (!isNum(value)) return MISSING;
  return (value / 1e4).toFixed(digits) + '万';
}

export function dateFull(value: unknown): string {
  const match = String(value || '').match(/^\d{4}-\d{2}-\d{2}/);
  return match ? match[0] : value ? String(value) : MISSING;
}

export function dateShort(value: unknown): string {
  const match = String(value || '').match(/^\d{4}-(\d{2})-(\d{2})/);
  return match ? match[1] + '-' + match[2] : value ? String(value) : MISSING;
}

export function stamp(value: unknown): string {
  if (!value) return MISSING;
  const match = String(value).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
  return match ? match[2] + '-' + match[3] + ' ' + match[4] + ':' + match[5] : String(value);
}

export function duration(start: unknown, end: unknown): string {
  if (!start || !end) return MISSING;
  const a = Date.parse(String(start));
  const b = Date.parse(String(end));
  if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return MISSING;
  const seconds = Math.round((b - a) / 1000);
  if (seconds < 60) return seconds + ' 秒';
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? minutes + ' 分 ' + rest + ' 秒' : minutes + ' 分';
}

export function days(value: unknown, digits = 1): string {
  return isNum(value) ? value.toFixed(digits) + ' 日' : MISSING;
}

export function years(value: unknown): string {
  return isNum(value) ? value.toFixed(2) + ' 年' : MISSING;
}

export function scoreValue(value: unknown): number | null {
  if (!isNum(value)) return null;
  return clamp(value <= 1 ? value * 100 : value, 0, 100);
}

export function score(value: unknown, digits = 1): string {
  const normalized = scoreValue(value);
  return normalized == null ? MISSING : normalized.toFixed(digits);
}

export type Tone = 'ok' | 'bad' | 'warn' | 'idle' | 'good' | 'mid' | 'info' | 'up' | 'down' | 'flat';

export function statusTone(status: unknown): 'ok' | 'bad' | 'warn' | 'idle' {
  const key = String(status || '').toLowerCase();
  if (['success', 'ok', 'done', 'final'].includes(key)) return 'ok';
  if (['failed', 'error', 'missing'].includes(key)) return 'bad';
  if (['running', 'queued', 'processing', 'prelim'].includes(key)) return 'warn';
  return 'idle';
}

export function valueTone(value: unknown): 'up' | 'down' | 'flat' {
  if (!isNum(value) || value === 0) return 'flat';
  return value > 0 ? 'up' : 'down';
}

export function parseNumberList(raw: string): number[] {
  return String(raw || '')
    .split(/[\s,，、;；]+/)
    .map((part) => Number(part))
    .filter((value) => Number.isFinite(value));
}

export function humanizeKey(key: string): string {
  const dict: Record<string, string> = {
    as_of: '数据日期',
    data_date: '数据日期',
    generated_at: '生成时间',
    last_success_at: '最近成功',
    updated_at: '更新时间',
    weight_date: '权重日期',
    trade_date: '交易日',
    total: '合计',
    passed: '通过数',
    count: '数量',
    avg_score: '平均分',
    amount: '成交额',
    amount_est: '估算金额',
    net_flow: '净申赎',
    sigma_min: 'Σmin 权重重叠',
    jaccard: 'Jaccard',
    inter: '交集',
    only_a: '仅 A',
    only_b: '仅 B',
    cov_a_b: 'A 覆盖率',
    cov_b_a: 'B 覆盖率',
    max_drawdown_pct: '最大回撤',
    fit_score: '适配分',
    l1: 'L1',
    l2: 'L2',
    instruments: '标的数',
    bars: '日 K 条数',
    screen_results: '筛选结果',
    screen_runs: '筛选批次数',
    etf_flow_days: '申赎天数',
    etf_shares: 'ETF 份额',
    etf_navs: 'ETF 净值',
    index_weights: '指数权重',
    overlap_pairs: '重叠组合',
    job_runs: '任务运行',
    signal_items: '推断线索',
    dragon_tiger_list: '龙虎榜',
    flow_date: '申赎日期',
    update_at: '更新时间',
    source: '数据源',
    instrument: '标的',
    bar_daily: '日 K',
    metric: '指标',
    screen_run: '筛选批次',
    screen_result: '筛选结果',
    etf_share: 'ETF 份额',
    etf_nav: 'ETF 净值',
    index_weight: '指数权重',
    overlap_pair: '重叠组合',
    etf_flow_signal: '申赎信号',
    job_run: '任务记录',
    source_status: '数据源状态',
    gap_scale: '间距倍数',
    stop_loss: '止损',
    stop_loss_pct: '止损 %',
    plateau_score: '高原分',
    mean_return_pct: '平均窗口收益',
    worst_return_pct: '最差窗口收益',
    windows: '窗口数',
    value: '评估值',
  };
  if (dict[key]) return dict[key];
  return String(key || '')
    .replace(/_pct$/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

export function arr<T = unknown>(value: unknown): T[] {
  return Array.isArray(value) ? (value as T[]) : [];
}

export function obj<T extends Record<string, unknown> = Record<string, unknown>>(value: unknown): T {
  return isObj(value) ? (value as T) : ({} as T);
}

export function firstNum(source: unknown, keys: string[]): number | null {
  if (!isObj(source)) return null;
  for (const key of keys) {
    const val = source[key];
    if (isNum(val)) return val;
  }
  return null;
}

export function firstValue(source: unknown, keys: string[]): unknown {
  if (!isObj(source)) return null;
  for (const key of keys) {
    const val = source[key];
    if (val != null && val !== '') return val;
  }
  return null;
}
