import { isNum } from '@/lib/format';

export function guessAsset(code: string): 'stock' | 'etf' | 'cb' {
  const digits = String(code || '').replace(/^[a-z]+[.:]?/i, '');
  if (/^(51|52|56|58|15|16)/.test(digits)) return 'etf';
  if (/^(11|12)/.test(digits)) return 'cb';
  return 'stock';
}

export const ASSET_LABELS = { stock: '股票', etf: 'ETF', cb: '可转债' };
export const ACCOUNT_PROFILES_KEY = 'finhub.account_profiles.v1';
export const RECENT_CODES_KEY = 'finhub.grid_recent_codes.v1';

let activeStorageUser: string | null = null;

export function setActiveStorageUser(username: string | null): void {
  const clean = typeof username === 'string' ? username.trim() : '';
  activeStorageUser = clean || null;
}

function scopedKey(baseKey: string): string {
  if (!activeStorageUser || activeStorageUser === 'root' || activeStorageUser === 'local-dev') {
    return baseKey;
  }
  return `finhub.u.${activeStorageUser}.${baseKey}`;
}

export const GRID_INPUT_CLS =
  'h-8 w-full rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
export const GRID_LABEL_CLS = 'block text-[11px] font-medium text-ink-2 mb-1';

export interface RecentCode {
  readonly code: string;
  readonly name: string;
}

export interface AccountProfile {
  readonly fee_pct: number;
  readonly min_fee: number;
  readonly stamp_tax_pct: number;
  readonly transfer_fee_pct: number;
}

export function loadRecentCodes(): RecentCode[] {
  try {
    const raw = localStorage.getItem(scopedKey(RECENT_CODES_KEY));
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((it) => it && typeof it.code === 'string' && it.code.trim()).slice(0, 5);
  } catch {
    return [];
  }
}

export function saveRecentCode(code: string, name = ''): RecentCode[] {
  const clean = code.trim();
  if (!clean) return loadRecentCodes();
  const norm = clean.toUpperCase();
  const prev = loadRecentCodes();
  const existing = prev.find((it) => it.code.toUpperCase() === norm);
  const next = [
    { code: clean, name: name.trim() || existing?.name || '' },
    ...prev.filter((it) => it.code.toUpperCase() !== norm),
  ].slice(0, 5);
  try {
    localStorage.setItem(scopedKey(RECENT_CODES_KEY), JSON.stringify(next));
  } catch {
    // ignore
  }
  return next;
}

export function defaultProfileFor(code: string): AccountProfile {
  const asset = guessAsset(code);
  if (asset === 'etf' || asset === 'cb') {
    return { fee_pct: 0.025, min_fee: 1, stamp_tax_pct: 0, transfer_fee_pct: 0 };
  }
  return { fee_pct: 0.025, min_fee: 5, stamp_tax_pct: 0.05, transfer_fee_pct: 0.001 };
}

export function loadAccountProfile(code: string): AccountProfile {
  const asset = guessAsset(code);
  const defaults = defaultProfileFor(code);
  try {
    const raw = localStorage.getItem(scopedKey(ACCOUNT_PROFILES_KEY));
    const parsed = raw ? JSON.parse(raw) : {};
    const saved = parsed && typeof parsed === 'object' ? parsed[asset] : null;
    if (saved && typeof saved === 'object') {
      return {
        fee_pct: isNum(saved.fee_pct) ? saved.fee_pct : defaults.fee_pct,
        min_fee: isNum(saved.min_fee) ? saved.min_fee : defaults.min_fee,
        stamp_tax_pct: isNum(saved.stamp_tax_pct) ? saved.stamp_tax_pct : defaults.stamp_tax_pct,
        transfer_fee_pct: isNum(saved.transfer_fee_pct) ? saved.transfer_fee_pct : defaults.transfer_fee_pct,
      };
    }
  } catch {
    // ignore
  }
  return defaults;
}

export function saveAccountProfile(code: string, prof: AccountProfile) {
  const asset = guessAsset(code);
  try {
    const raw = localStorage.getItem(scopedKey(ACCOUNT_PROFILES_KEY));
    const all = raw ? JSON.parse(raw) : {};
    all[asset] = prof;
    localStorage.setItem(scopedKey(ACCOUNT_PROFILES_KEY), JSON.stringify(all));
  } catch {
    // ignore
  }
}
