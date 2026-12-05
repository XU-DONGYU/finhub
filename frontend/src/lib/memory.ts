/**
 * 输入记忆：用 localStorage 持久化页面控件值，刷新 / 路由往返后恢复。
 * 键约定：`finhub.memory.v1:<route>:<id>`。
 * 安全约定：跳过 csrf / token / password / secret / api_key 类敏感控件。
 */

const PREFIX = 'finhub.memory.v1';
const SKIP_ID_RE = /(csrf|token|password|passwd|secret|api[_-]?key)/i;

function storage(): Storage | null {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function routeKey(): string {
  const raw = String((typeof location !== 'undefined' && location.hash) || '');
  const path = raw.replace(/^#\/?/, '').split('?')[0].replace(/\/+$/, '').toLowerCase();
  return path || 'overview';
}

export function memoryKey(route: string, id: string): string {
  return PREFIX + ':' + (route || routeKey()) + ':' + id;
}

export function readMemory(id: string, route = routeKey()): { v?: string; c?: boolean } | null {
  if (SKIP_ID_RE.test(id)) return null;
  const store = storage();
  if (!store) return null;
  try {
    const raw = store.getItem(memoryKey(route, id));
    if (raw == null) return null;
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? (parsed as { v?: string; c?: boolean }) : null;
  } catch {
    return null;
  }
}

export function saveValue(id: string, value: unknown, route = routeKey()): boolean {
  if (SKIP_ID_RE.test(id)) return false;
  const store = storage();
  if (!store) return false;
  try {
    store.setItem(memoryKey(route, id), JSON.stringify({ v: value == null ? '' : String(value) }));
    return true;
  } catch {
    return false;
  }
}

export function saveChecked(id: string, checked: boolean, route = routeKey()): boolean {
  if (SKIP_ID_RE.test(id)) return false;
  const store = storage();
  if (!store) return false;
  try {
    store.setItem(memoryKey(route, id), JSON.stringify({ c: !!checked }));
    return true;
  } catch {
    return false;
  }
}

export function memoryFor(route = routeKey()) {
  const scope = route;
  return {
    route: scope,
    text(id: string, fallback = ''): string {
      const parsed = readMemory(id, scope);
      if (!parsed || parsed.v == null) return fallback;
      return String(parsed.v);
    },
    number(id: string, fallback: number): number {
      const parsed = readMemory(id, scope);
      const raw = parsed && parsed.v != null && parsed.v !== '' ? Number(parsed.v) : NaN;
      return Number.isFinite(raw) ? raw : fallback;
    },
    bool(id: string, fallback = false): boolean {
      const parsed = readMemory(id, scope);
      if (!parsed) return fallback;
      if (typeof parsed.c === 'boolean') return parsed.c;
      if (parsed.v == null) return fallback;
      return parsed.v === 'true' || parsed.v === '1';
    },
    save(id: string, value: unknown) {
      return saveValue(id, value, scope);
    },
    saveChecked(id: string, checked: boolean) {
      return saveChecked(id, checked, scope);
    },
  };
}
