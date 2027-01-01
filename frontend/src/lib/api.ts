/**
 * HTTP 封装：所有请求使用相对路径 `api/v1/...`，以便部署在 /hub/ 前缀下。
 * 统一解析 {ok, data, meta} 信封；失败抛出 ApiError。
 */

const API_BASE = 'api/v1';
const PLACEHOLDER_RE = /(__CSRF_TOKEN__|\{\{\s*CSRF_TOKEN\s*\}\})/;

let cachedCsrf = '';

const unauthorizedListeners = new Set<() => void>();

export function onUnauthorized(listener: () => void): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  unauthorizedListeners.forEach((fn) => {
    try {
      fn();
    } catch {
      // ignore listener errors
    }
  });
}

export function setCsrfToken(token: string): void {
  cachedCsrf = String(token || '').trim();
  if (typeof document !== 'undefined') {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta) meta.setAttribute('content', cachedCsrf);
    if (document.body) document.body.setAttribute('data-csrf-token', cachedCsrf);
  }
}

export class ApiError extends Error {
  code: string;
  status: number;
  detail: unknown;

  constructor(
    message: string,
    { code = 'REQUEST_FAILED', status = 0, detail = null }: { code?: string; status?: number; detail?: unknown } = {},
  ) {
    super(message || '请求失败');
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const err = error as { name?: string; code?: string };
  return err.name === 'AbortError' || err.code === 'ABORTED';
}

function readInjectedToken(): string {
  if (typeof document === 'undefined') return '';
  const meta = document.querySelector('meta[name="csrf-token"]');
  const metaToken = meta ? String(meta.getAttribute('content') || '').trim() : '';
  if (metaToken && !PLACEHOLDER_RE.test(metaToken)) return metaToken;
  const body = document.body;
  const bodyToken = body ? String(body.getAttribute('data-csrf-token') || '').trim() : '';
  if (bodyToken && !PLACEHOLDER_RE.test(bodyToken)) return bodyToken;
  return '';
}

export function csrfToken(): string {
  return cachedCsrf || readInjectedToken();
}

export function hasCsrf(): boolean {
  return csrfToken().length > 0;
}

export async function ensureCsrf(options: RequestOptions = {}): Promise<string> {
  const existing = csrfToken();
  if (existing) return existing;
  const { data } = await request<Record<string, unknown>>('csrf', { ...options, method: 'GET', timeoutMs: 15000 });
  const token =
    data && typeof data === 'object'
      ? String(data.token || data.csrf_token || data.csrfToken || '')
      : '';
  if (!token) throw new ApiError('服务端未返回 CSRF Token', { code: 'CSRF_MISSING' });
  setCsrfToken(token);
  return cachedCsrf;
}

function buildQuery(query?: Record<string, unknown> | null): string {
  if (!query) return '';
  const search = new URLSearchParams();
  Object.keys(query).forEach((key) => {
    const value = query[key];
    if (value === undefined || value === null || value === '') return;
    search.set(key, String(value));
  });
  const qs = search.toString();
  return qs ? '?' + qs : '';
}

function extractErrorMessage(payload: unknown, status: number): { message: string; code: string; detail: unknown } {
  if (payload && typeof payload === 'object') {
    const p = payload as Record<string, unknown>;
    if (p.error && typeof p.error === 'object') {
      const e = p.error as Record<string, unknown>;
      if (e.message) {
        return {
          message: String(e.message),
          code: String(e.code || 'REQUEST_FAILED'),
          detail: e.detail ?? null,
        };
      }
    }
    if (typeof p.error === 'string' && p.error) {
      return { message: p.error, code: 'REQUEST_FAILED', detail: null };
    }
    if (typeof p.detail === 'string' && p.detail) {
      return { message: p.detail, code: 'REQUEST_FAILED', detail: null };
    }
    if (Array.isArray(p.detail)) {
      const parts = p.detail.map((item) => {
        if (!item || typeof item !== 'object') return String(item);
        const d = item as { loc?: unknown[]; msg?: string };
        const loc = Array.isArray(d.loc) ? d.loc.filter((x) => x !== 'body' && x !== 'query').join('.') : '';
        return (loc ? loc + '：' : '') + (d.msg || '参数不合法');
      });
      return { message: parts.join('；') || '请求参数不合法', code: 'VALIDATION_ERROR', detail: null };
    }
    if (p.message) return { message: String(p.message), code: 'REQUEST_FAILED', detail: null };
  }
  return { message: '请求失败（HTTP ' + status + '）', code: 'HTTP_' + status, detail: null };
}

export interface RequestOptions {
  method?: string;
  query?: Record<string, unknown> | null;
  body?: unknown;
  signal?: AbortSignal | null;
  timeoutMs?: number;
}

export interface ApiResponse<T = any> {
  data: T;
  meta: Record<string, unknown>;
  status: number;
}

export async function request<T = any>(path: string, options: RequestOptions = {}): Promise<ApiResponse<T>> {
  const { method = 'GET', query = null, body = null, signal = null, timeoutMs = 20000 } = options;

  const controller = new AbortController();
  let timedOut = false;
  const timer =
    timeoutMs > 0
      ? setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, timeoutMs)
      : null;

  const forwardAbort = () => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', forwardAbort, { once: true });
  }

  const headers: Record<string, string> = { Accept: 'application/json' };
  const init: RequestInit = { method, headers, cache: 'no-store', signal: controller.signal };
  if (body !== null && body !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  if (method !== 'GET') {
    const token = csrfToken();
    if (token) headers['X-CSRF-Token'] = token;
  }

  const normalizedPath = path.replace(/^\/+/, '');
  const url = API_BASE + '/' + normalizedPath + buildQuery(query);

  let response: Response;
  try {
    response = await fetch(url, init);
  } catch (error) {
    if (timedOut) throw new ApiError('请求超时，请稍后重试', { code: 'TIMEOUT' });
    if (isAbortError(error)) throw error;
    throw new ApiError('网络请求失败，请确认后端服务是否可用', { code: 'NETWORK_ERROR' });
  } finally {
    if (timer) clearTimeout(timer);
    if (signal) signal.removeEventListener('abort', forwardAbort);
  }

  let payload: unknown = null;
  try {
    payload = await response.json();
  } catch {
    if (timedOut) throw new ApiError('请求超时，请稍后重试', { code: 'TIMEOUT' });
    payload = null;
  }

  if (!response.ok) {
    if (response.status === 401 && normalizedPath !== 'auth/login' && normalizedPath !== 'auth/me') {
      notifyUnauthorized();
    }
    const info = extractErrorMessage(payload, response.status);
    throw new ApiError(info.message, { code: info.code, status: response.status, detail: info.detail });
  }

  if (payload && typeof payload === 'object' && (payload as { ok?: unknown }).ok === false) {
    const info = extractErrorMessage(payload, response.status);
    throw new ApiError(info.message, { code: info.code, status: response.status, detail: info.detail });
  }

  if (!payload || typeof payload !== 'object' || (payload as { ok?: unknown }).ok !== true) {
    throw new ApiError('接口返回格式异常（缺少 ok/data 信封）', { code: 'BAD_ENVELOPE', status: response.status });
  }

  const envelope = payload as { data?: T; meta?: Record<string, unknown> };
  return {
    data: (envelope.data == null ? null : envelope.data) as T,
    meta: envelope.meta && typeof envelope.meta === 'object' ? envelope.meta : {},
    status: response.status,
  };
}

function get<T = any>(path: string, query?: Record<string, unknown> | null, options: RequestOptions = {}) {
  return request<T>(path, { ...options, method: 'GET', query });
}

function post<T = any>(path: string, body?: unknown, options: RequestOptions = {}) {
  return request<T>(path, { ...options, method: 'POST', body: body || {} });
}

function patch<T = any>(path: string, body?: unknown, options: RequestOptions = {}) {
  return request<T>(path, { ...options, method: 'PATCH', body: body || {} });
}

function del<T = any>(path: string, options: RequestOptions = {}) {
  return request<T>(path, { ...options, method: 'DELETE' });
}

export const api = {
  authMe(options?: RequestOptions) {
    return get('auth/me', null, options);
  },

  authLogin(payload: { username: string; password: string }, options?: RequestOptions) {
    return post('auth/login', payload, options);
  },

  authLogout(options?: RequestOptions) {
    return post('auth/logout', {}, options);
  },

  authChangePassword(payload: { current_password: string; new_password: string }, options?: RequestOptions) {
    return post('auth/change-password', payload, options);
  },

  notifySettingsGet(options?: RequestOptions) {
    return get('auth/notify-settings', null, options);
  },

  notifySettingsUpdate(
    payload: {
      feishu_webhook?: string | null;
      notify_daily_brief?: boolean;
      notify_national_alert?: boolean;
      notify_juejin_weekly?: boolean;
    },
    options?: RequestOptions,
  ) {
    return request('auth/notify-settings', { ...options, method: 'PUT', body: payload });
  },

  notifySettingsTest(options?: RequestOptions) {
    return post('auth/notify-settings/test', {}, { timeoutMs: 30000, ...options });
  },

  authUsersList(options?: RequestOptions) {
    return get('auth/users', null, options);
  },

  authUsersCreate(
    payload: { username: string; password: string; display_name?: string; role?: 'root' | 'user' },
    options?: RequestOptions,
  ) {
    return post('auth/users', payload, options);
  },

  authUsersUpdate(
    id: number,
    payload: { display_name?: string; role?: 'root' | 'user'; is_active?: boolean },
    options?: RequestOptions,
  ) {
    return patch('auth/users/' + encodeURIComponent(String(id)), payload, options);
  },

  authUsersResetPassword(id: number, payload: { new_password: string }, options?: RequestOptions) {
    return post('auth/users/' + encodeURIComponent(String(id)) + '/reset-password', payload, options);
  },

  health(options?: RequestOptions) {
    return get('health', null, options);
  },

  overview(options?: RequestOptions) {
    return get('overview', null, options);
  },

  compare(params?: { start?: string; end?: string } | null, options?: RequestOptions) {
    return get('compare', params || null, { timeoutMs: 30000, ...options });
  },

  marketRegime(options?: RequestOptions) {
    return get('market/regime', null, { timeoutMs: 20000, ...options });
  },

  screenerAssets(options?: RequestOptions) {
    return get('screener/assets', null, options);
  },

  screenerItems(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('screener/items', params, options);
  },

  screenerDetail(asset: string, code: string, options?: RequestOptions) {
    return get('screener/items/' + encodeURIComponent(asset) + '/' + encodeURIComponent(code), null, options);
  },

  screenerExportUrl(params?: Record<string, unknown> | null): string {
    return API_BASE + '/screener/export' + buildQuery(params);
  },

  gridAnalyze(payload: unknown, options?: RequestOptions) {
    return post('grid/analyze', payload, { timeoutMs: 60000, ...options });
  },

  gridSweep(payload: unknown, options?: RequestOptions) {
    return post('grid/sweep', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mOptions(options?: RequestOptions) {
    return get('backtest5m/options', null, { timeoutMs: 60000, ...options });
  },

  backtest5mEnsure(
    payload: { code: string; start?: string | null; incremental?: boolean },
    options?: RequestOptions,
  ) {
    return post('backtest5m/ensure', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mRun(payload: unknown, options?: RequestOptions) {
    return post('backtest5m/run', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mPlateau(payload: unknown, options?: RequestOptions) {
    return post('backtest5m/plateau', payload, { timeoutMs: 900000, ...options });
  },

  backtest5mReport(payload: unknown, options?: RequestOptions) {
    return post('backtest5m/report', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mOptimize(payload: unknown, options?: RequestOptions) {
    return post('backtest5m/optimize', payload, { timeoutMs: 900000, ...options });
  },

  /** 同源相对下载 URL（部署在 /hub/ 前缀下也能直接 <a href> 打开）。 */
  backtest5mReportUrl(fileName: string | null | undefined): string {
    return API_BASE + '/backtest5m/report/' + encodeURIComponent(String(fileName == null ? '' : fileName));
  },

  trackMainForce(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('track/main-force', params, options);
  },

  etfFlow(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('track/etf/flow', params, options);
  },

  etfSeries(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('track/etf/series', params, options);
  },

  etfSignals(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('track/etf/signals', params, options);
  },

  dragonTiger(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('track/dragon-tiger', params, options);
  },

  overlapIndices(options?: RequestOptions) {
    return get('overlap/indices', null, options);
  },

  overlapPairs(a: string, b: string, options?: RequestOptions, weightDate?: string | null) {
    const params: Record<string, unknown> = { a, b };
    if (weightDate) params.weight_date = weightDate;
    return get('overlap/pairs', params, options);
  },

  overlapMatrix(mode: string, options?: RequestOptions, weightDate?: string | null) {
    const params: Record<string, unknown> = { mode };
    if (weightDate) params.weight_date = weightDate;
    return get('overlap/matrix', params, options);
  },

  overlapMembers(params?: Record<string, unknown> | null, options?: RequestOptions) {
    return get('overlap/members', params, options);
  },

  portfolioEtfOptions(options?: RequestOptions) {
    return get('portfolio/etf-options', null, { timeoutMs: 30000, ...options });
  },

  portfolioBacktest(payload: unknown, options?: RequestOptions) {
    return post('portfolio/backtest', payload, { timeoutMs: 120000, ...options });
  },

  opsStatus(options?: RequestOptions, query?: Record<string, unknown> | null) {
    return get('ops/status', query || null, { timeoutMs: 60000, ...options });
  },

  opsJobs(limit = 20, options?: RequestOptions) {
    return get('ops/jobs', { limit }, { timeoutMs: 15000, ...options });
  },

  triggerJob(name: string, options?: RequestOptions) {
    return post('ops/jobs/' + encodeURIComponent(name), {}, { timeoutMs: 30000, ...options });
  },

  opsJobLog(jobId: string | number, tail = 200, options?: RequestOptions) {
    return get('ops/jobs/' + encodeURIComponent(String(jobId)) + '/log', { tail }, { timeoutMs: 15000, ...options });
  },

  opsResetJob(jobId: string | number, options?: RequestOptions) {
    return post('ops/jobs/' + encodeURIComponent(String(jobId)) + '/reset', {}, { timeoutMs: 15000, ...options });
  },

  opsNotifyPreview(topN = 5, options?: RequestOptions) {
    return get('ops/notify/preview', { top_n: topN }, { timeoutMs: 30000, ...options });
  },

  opsNotifySend(payload: unknown = {}, options?: RequestOptions) {
    return post('ops/notify/send', payload, { timeoutMs: 30000, ...options });
  },

  opsDailyNotifyPreview(date?: string, options?: RequestOptions) {
    return get('ops/notify/daily/preview', date ? { date } : null, { timeoutMs: 30000, ...options });
  },

  opsDailyNotifySend(payload: { force?: boolean; date?: string } = {}, options?: RequestOptions) {
    return post('ops/notify/daily/send', payload, { timeoutMs: 30000, ...options });
  },

  myGridsList(status?: string, options?: RequestOptions) {
    return get('my-grids', status ? { status } : null, { timeoutMs: 15000, ...options });
  },

  myGridsCreate(payload: unknown, options?: RequestOptions) {
    return post('my-grids', payload, { timeoutMs: 15000, ...options });
  },

  myGridsUpdate(id: number, payload: unknown, options?: RequestOptions) {
    return patch('my-grids/' + encodeURIComponent(String(id)), payload, { timeoutMs: 15000, ...options });
  },

  myGridsDelete(id: number, options?: RequestOptions) {
    return del('my-grids/' + encodeURIComponent(String(id)), { timeoutMs: 15000, ...options });
  },

  myGridsBrief(date?: string, options?: RequestOptions) {
    return get('my-grids/brief', date ? { date } : null, { timeoutMs: 30000, ...options });
  },

  myGridsBriefSend(payload: { force?: boolean; date?: string } = {}, options?: RequestOptions) {
    return post('my-grids/brief/send', payload, { timeoutMs: 30000, ...options });
  },

  backup(options?: RequestOptions) {
    return post('ops/jobs/backup', {}, { timeoutMs: 60000, ...options });
  },

  juejinBatches(limit = 20, options?: RequestOptions) {
    return get('juejin/batches', { limit }, { timeoutMs: 15000, ...options });
  },

  juejinBatchDetail(batchId: string, asset?: string, options?: RequestOptions) {
    return get('juejin/batches/' + encodeURIComponent(batchId), asset ? { asset } : null, { timeoutMs: 20000, ...options });
  },

  juejinCandidateDetail(batchId: string, code: string, options?: RequestOptions) {
    return get(
      'juejin/batches/' + encodeURIComponent(batchId) + '/candidates/' + encodeURIComponent(code),
      null,
      { timeoutMs: 20000, ...options },
    );
  },

  juejinPaperTrack(horizonWeeks?: number, options?: RequestOptions) {
    return get('juejin/paper-track', horizonWeeks ? { horizon_weeks: horizonWeeks } : null, { timeoutMs: 15000, ...options });
  },

  juejinSimStatus(options?: RequestOptions) {
    return get('juejin/sim-status', null, { timeoutMs: 15000, ...options });
  },
};
