import { firstNum, humanizeKey, int, isNum, MISSING, num, obj, pct } from '@/lib/format';
import { METRIC_LABELS } from './constants';

export interface BacktestAsyncState {
  readonly loading: boolean;
  readonly data: Record<string, unknown> | null;
  readonly error: unknown;
  readonly payload: Record<string, unknown> | null;
}

export interface ReportState {
  readonly engine: string;
  readonly requested: string;
  readonly maxTrades: number;
  readonly loading: boolean;
  readonly data: Record<string, unknown> | null;
  readonly error: unknown;
}

export function plainCode(code: string): string {
  return String(code || '').replace(/^[a-z]+[.:]?/i, '');
}

export function formatK(value: unknown): string {
  if (!isNum(value)) return MISSING;
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

export function metricLabel(key: string): string {
  return METRIC_LABELS[key] || humanizeKey(key);
}

export function metricText(key: string, value: unknown): string {
  if (!isNum(value)) return MISSING;
  return String(key).endsWith('_pct') ? pct(value, 2) : num(value, 2);
}

export function formatScalar(value: unknown): string {
  if (!isNum(value)) return MISSING;
  if (Number.isInteger(value)) return int(value);
  const abs = Math.abs(value);
  if (abs >= 1000) return int(value);
  if (abs >= 1) return value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
}

export function formatBytes(value: unknown): string {
  if (!isNum(value) || value < 0) return MISSING;
  if (value >= 1048576) return (value / 1048576).toFixed(2) + ' MB';
  if (value >= 1024) return (value / 1024).toFixed(1) + ' KB';
  return int(value) + ' B';
}

export function formatDurationMs(value: unknown): string {
  if (!isNum(value) || value < 0) return MISSING;
  if (value < 1000) return int(value) + ' ms';
  const seconds = value / 1000;
  if (seconds < 60) return seconds.toFixed(1) + ' 秒';
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return int(minutes) + ' 分 ' + int(rest) + ' 秒';
}

export function optimizeParamsText(params: unknown): string {
  const source = obj(params);
  const k = firstNum(source, ['k', 'k_value']);
  const stop = firstNum(source, ['stop_loss', 'stop_loss_pct']);
  const parts: string[] = [];
  if (k != null) parts.push('k ' + formatK(k));
  if (stop != null) parts.push('止损 ' + formatK(stop) + '%');
  return parts.length ? parts.join(' · ') : MISSING;
}

export function asOptionalNum(raw: string): number | null {
  const s = raw.trim();
  return s === '' ? null : Number(s);
}

export function isCacheMissingError(error: unknown): boolean {
  const msg = String((error as { message?: string })?.message || '');
  return (
    msg.includes('没有 5 分钟数据') ||
    msg.includes('5 分钟历史仅') ||
    msg.includes('缓存不存在') ||
    msg.includes('没有日线数据') ||
    msg.includes('缓存中没有')
  );
}

export function isBusyConflictError(error: unknown): boolean {
  const err = error as { status?: number; code?: string } | null;
  return Boolean(err && (err.status === 409 || err.code === 'CONFLICT'));
}

export function expectedLatestTradingDay(): string {
  // 按北京时间（UTC+8）估算最新应收盘交易日；法定节假日由后端 15 分钟冷却兜底。
  const now = new Date();
  const cstMs = now.getTime() + 8 * 3600 * 1000;
  const cst = new Date(cstMs);
  const weekday = cst.getUTCDay(); // 0=Sun, 6=Sat
  const hour = cst.getUTCHours();
  const minute = cst.getUTCMinutes();
  let deltaDays = 0;
  if (weekday === 6) deltaDays = 1;
  else if (weekday === 0) deltaDays = 2;
  else if (hour < 15 || (hour === 15 && minute < 30)) deltaDays = weekday === 1 ? 3 : 1;
  const target = new Date(cstMs - deltaDays * 86400 * 1000);
  const y = target.getUTCFullYear();
  const m = String(target.getUTCMonth() + 1).padStart(2, '0');
  const d = String(target.getUTCDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function matchAdaptableMinOos(error: unknown, currentMinOos: number): number | null {
  const msg = String((error as { message?: string })?.message || '');
  if (!msg.includes('样本外覆盖不足') && !msg.includes('样本外只有')) return null;
  const m = msg.match(/(?:仅|只有|实际)\s*(\d+)\s*个/);
  const avail = m ? Number(m[1]) : NaN;
  if (!Number.isFinite(avail) || avail < 10 || avail >= currentMinOos) return null;
  return Math.max(10, Math.min(30, avail));
}

export function parseStops(raw: string): number[] {
  return raw
    .split(/[\s,，、;；]+/)
    .map(Number)
    .filter((n) => Number.isFinite(n) && n >= 0);
}
