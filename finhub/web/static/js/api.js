/**
 * HTTP 封装：所有请求使用相对路径 `api/v1/...`，以便部署在 /hub/ 前缀下。
 * 统一解析 {ok, data, meta} 信封；失败抛出 ApiError。
 */

const API_BASE = 'api/v1';
const PLACEHOLDER_RE = /(__CSRF_TOKEN__|\{\{\s*CSRF_TOKEN\s*\}\})/;

let cachedCsrf = '';

export class ApiError extends Error {
  constructor(message, { code = 'REQUEST_FAILED', status = 0, detail = null } = {}) {
    super(message || '请求失败');
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
    this.detail = detail;
  }
}

export function isAbortError(error) {
  return !!error && (error.name === 'AbortError' || error.code === 'ABORTED');
}

function readInjectedToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  const metaToken = meta ? String(meta.getAttribute('content') || '').trim() : '';
  if (metaToken && !PLACEHOLDER_RE.test(metaToken)) return metaToken;
  const body = document.body;
  const bodyToken = body ? String(body.getAttribute('data-csrf-token') || '').trim() : '';
  if (bodyToken && !PLACEHOLDER_RE.test(bodyToken)) return bodyToken;
  return '';
}

export function csrfToken() {
  return cachedCsrf || readInjectedToken();
}

export function hasCsrf() {
  return csrfToken().length > 0;
}

/**
 * 页面未注入 token 时，可通过 GET api/v1/csrf 取一个新 token（服务端限流）。
 * 成功后同步更新 meta / body 上的值，后续写请求自动携带。
 */
export async function ensureCsrf(options = {}) {
  const existing = csrfToken();
  if (existing) return existing;
  const { data } = await request('csrf', { ...options, method: 'GET', timeoutMs: 15000 });
  const token = data && typeof data === 'object'
    ? (data.token || data.csrf_token || data.csrfToken || '')
    : '';
  if (!token) throw new ApiError('服务端未返回 CSRF Token', { code: 'CSRF_MISSING' });
  cachedCsrf = String(token);
  const meta = document.querySelector('meta[name="csrf-token"]');
  if (meta) meta.setAttribute('content', cachedCsrf);
  if (document.body) document.body.setAttribute('data-csrf-token', cachedCsrf);
  return cachedCsrf;
}

function buildQuery(query) {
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

function extractErrorMessage(payload, status) {
  if (payload && typeof payload === 'object') {
    if (payload.error && typeof payload.error === 'object' && payload.error.message) {
      return { message: payload.error.message, code: payload.error.code || 'REQUEST_FAILED', detail: payload.error.detail || null };
    }
    if (typeof payload.error === 'string' && payload.error) {
      return { message: payload.error, code: 'REQUEST_FAILED', detail: null };
    }
    if (typeof payload.detail === 'string' && payload.detail) {
      return { message: payload.detail, code: 'REQUEST_FAILED', detail: null };
    }
    if (Array.isArray(payload.detail)) {
      const parts = payload.detail.map((item) => {
        if (!item || typeof item !== 'object') return String(item);
        const loc = Array.isArray(item.loc) ? item.loc.filter((x) => x !== 'body' && x !== 'query').join('.') : '';
        return (loc ? loc + '：' : '') + (item.msg || '参数不合法');
      });
      return { message: parts.join('；') || '请求参数不合法', code: 'VALIDATION_ERROR', detail: null };
    }
    if (payload.message) return { message: payload.message, code: 'REQUEST_FAILED', detail: null };
  }
  return { message: '请求失败（HTTP ' + status + '）', code: 'HTTP_' + status, detail: null };
}

/**
 * 发起一次请求。
 * @param {string} path 相对 api/v1 的路径，例如 'overview'
 * @param {object} options {method, query, body, signal, timeoutMs}
 * @returns {Promise<{data:any, meta:object, status:number}>}
 */
export async function request(path, options = {}) {
  const {
    method = 'GET',
    query = null,
    body = null,
    signal = null,
    timeoutMs = 20000,
  } = options;

  const controller = new AbortController();
  let timedOut = false;
  const timer = timeoutMs > 0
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

  const headers = { Accept: 'application/json' };
  const init = { method, headers, cache: 'no-store', signal: controller.signal };
  if (body !== null && body !== undefined) {
    headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  if (method !== 'GET') {
    const token = csrfToken();
    if (token) headers['X-CSRF-Token'] = token;
  }

  const url = API_BASE + '/' + path.replace(/^\/+/, '') + buildQuery(query);

  let response;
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

  let payload = null;
  try {
    payload = await response.json();
  } catch (error) {
    if (isAbortError(error) && timedOut) throw new ApiError('请求超时，请稍后重试', { code: 'TIMEOUT' });
    payload = null;
  }

  if (!response.ok) {
    const info = extractErrorMessage(payload, response.status);
    throw new ApiError(info.message, { code: info.code, status: response.status, detail: info.detail });
  }

  if (payload && typeof payload === 'object' && payload.ok === false) {
    const info = extractErrorMessage(payload, response.status);
    throw new ApiError(info.message, { code: info.code, status: response.status, detail: info.detail });
  }

  if (!payload || typeof payload !== 'object' || payload.ok !== true) {
    throw new ApiError('接口返回格式异常（缺少 ok/data 信封）', { code: 'BAD_ENVELOPE', status: response.status });
  }

  return {
    data: payload.data == null ? null : payload.data,
    meta: payload.meta && typeof payload.meta === 'object' ? payload.meta : {},
    status: response.status,
  };
}

function get(path, query, options = {}) {
  return request(path, { ...options, method: 'GET', query });
}

function post(path, body, options = {}) {
  return request(path, { ...options, method: 'POST', body: body || {} });
}

export const api = {
  health(options) {
    return get('health', null, options);
  },

  overview(options) {
    return get('overview', null, options);
  },

  screenerAssets(options) {
    return get('screener/assets', null, options);
  },

  screenerItems(params, options) {
    return get('screener/items', params, options);
  },

  screenerDetail(asset, code, options) {
    return get('screener/items/' + encodeURIComponent(asset) + '/' + encodeURIComponent(code), null, options);
  },

  screenerExportUrl(params) {
    return API_BASE + '/screener/export' + buildQuery(params);
  },

  gridAnalyze(payload, options) {
    return post('grid/analyze', payload, { timeoutMs: 60000, ...options });
  },

  gridSweep(payload, options) {
    return post('grid/sweep', payload, { timeoutMs: 180000, ...options });
  },

  gridPlateau(payload, options) {
    return post('grid/plateau', payload, { timeoutMs: 300000, ...options });
  },

  backtest5mOptions(options) {
    return get('backtest5m/options', null, { timeoutMs: 60000, ...options });
  },

  backtest5mRun(payload, options) {
    return post('backtest5m/run', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mEnsure(payload, options) {
    return post('backtest5m/ensure', payload, { timeoutMs: 300000, ...options });
  },

  backtest5mPlateau(payload, options) {
    return post('backtest5m/plateau', payload, { timeoutMs: 900000, ...options });
  },

  backtest5mReport(payload, options) {
    return post('backtest5m/report', payload, { timeoutMs: 180000, ...options });
  },

  backtest5mOptimize(payload, options) {
    return post('backtest5m/optimize', payload, { timeoutMs: 900000, ...options });
  },

  /** 同源相对下载 URL（部署在 /hub/ 前缀下也能直接 <a href> 打开）。 */
  backtest5mReportUrl(fileName) {
    return API_BASE + '/backtest5m/report/' + encodeURIComponent(String(fileName == null ? '' : fileName));
  },

  trackMainForce(params, options) {
    return get('track/main-force', params, options);
  },

  etfFlow(params, options) {
    return get('track/etf/flow', params, options);
  },

  etfSeries(params, options) {
    return get('track/etf/series', params, options);
  },

  etfSignals(params, options) {
    return get('track/etf/signals', params, options);
  },

  dragonTiger(params, options) {
    return get('track/dragon-tiger', params, options);
  },

  overlapIndices(options) {
    return get('overlap/indices', null, options);
  },

  overlapPairs(a, b, options, weightDate) {
    const params = { a, b };
    if (weightDate) params.weight_date = weightDate;
    return get('overlap/pairs', params, options);
  },

  overlapMatrix(mode, options, weightDate) {
    const params = { mode };
    if (weightDate) params.weight_date = weightDate;
    return get('overlap/matrix', params, options);
  },

  overlapMembers(params, options) {
    return get('overlap/members', params, options);
  },

  opsStatus(options, query) {
    return get('ops/status', query || null, { timeoutMs: 60000, ...options });
  },

  opsJobs(limit = 20, options) {
    return get('ops/jobs', { limit }, { timeoutMs: 15000, ...options });
  },

  triggerJob(name, options) {
    return post('ops/jobs/' + encodeURIComponent(name), {}, { timeoutMs: 30000, ...options });
  },

  opsJobLog(jobId, tail = 200, options) {
    return get('ops/jobs/' + encodeURIComponent(jobId) + '/log', { tail }, { timeoutMs: 15000, ...options });
  },

  opsResetJob(jobId, options) {
    return post('ops/jobs/' + encodeURIComponent(jobId) + '/reset', {}, { timeoutMs: 15000, ...options });
  },

  opsNotifyPreview(topN = 5, options) {
    return get('ops/notify/preview', { top_n: topN }, { timeoutMs: 30000, ...options });
  },

  opsNotifySend(payload = {}, options) {
    return post('ops/notify/send', payload, { timeoutMs: 30000, ...options });
  },

  backup(options) {
    return post('ops/jobs/backup', {}, { timeoutMs: 60000, ...options });
  },
};
