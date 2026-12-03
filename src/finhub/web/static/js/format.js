/**
 * 展示层格式化与通用小工具。
 *
 * 单位约定（见 docs/ARCHITECTURE.md §4）：
 * - 金额：元；份额：份；
 * - 字段名以 `_pct` 结尾的展示字段是百分数值（1.23 表示 1.23%），用 pct()；
 * - 其余比率字段是小数（0.0123 表示 1.23%），用 ratioPct()；
 * - 缺失一律显示 "—"，不补零。
 */

export const MISSING = '—';

export function isNum(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

export function isObj(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function clamp(value, lower, upper) {
  return Math.min(upper, Math.max(lower, value));
}

export function esc(value) {
  return String(value == null ? '' : value).replace(/[&<>"']/g, (ch) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
  ));
}

export function text(value) {
  return value == null || value === '' ? MISSING : esc(value);
}

export function num(value, digits = 1) {
  return isNum(value) ? value.toFixed(digits) : MISSING;
}

/** 兼容旧 plateau.js 的 fmt(value, digits)；不做百分比换算。 */
export function fmt(value, digits = 2) {
  return isNum(Number(value)) ? Number(value).toFixed(digits) : MISSING;
}

export function int(value) {
  if (!isNum(value)) return MISSING;
  return Math.round(value).toLocaleString('zh-CN');
}

export function price(value, digits = 2) {
  return isNum(value) ? value.toFixed(digits) : MISSING;
}

/** `_pct` 字段：已经是百分数值。 */
export function pct(value, digits = 1) {
  return isNum(value) ? value.toFixed(digits) + '%' : MISSING;
}

/** 小数字段（0.0123）→ 1.2%。 */
export function ratioPct(value, digits = 1) {
  return isNum(value) ? (value * 100).toFixed(digits) + '%' : MISSING;
}

/** 带正负号的百分比；value 已经是百分数值。 */
export function signedPct(value, digits = 1) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + value.toFixed(digits) + '%';
}

export function signedRatioPct(value, digits = 1) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + (value * 100).toFixed(digits) + '%';
}

export function signedNum(value, digits = 2) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + value.toFixed(digits);
}

/** 元 → 1.23亿 / 123.4万 / 1,234。 */
export function money(value, digits = 2) {
  if (!isNum(value)) return MISSING;
  const sign = value < 0 ? '-' : '';
  const abs = Math.abs(value);
  if (abs >= 1e8) return sign + (abs / 1e8).toFixed(digits) + '亿';
  if (abs >= 1e4) return sign + (abs / 1e4).toFixed(abs >= 1e6 ? 0 : 1) + '万';
  return sign + Math.round(abs).toLocaleString('zh-CN');
}

/** 元 → 带单位的亿元值，用于 KPI 大字。 */
export function yi(value, digits = 2) {
  if (!isNum(value)) return MISSING;
  return (value / 1e8).toFixed(digits);
}

/** 份 → 亿份。 */
export function sharesYi(value, digits = 2) {
  if (!isNum(value)) return MISSING;
  return (value / 1e8).toFixed(digits);
}

export function wan(value, digits = 1) {
  if (!isNum(value)) return MISSING;
  return (value / 1e4).toFixed(digits) + '万';
}

export function dateFull(value) {
  const match = String(value || '').match(/^\d{4}-\d{2}-\d{2}/);
  return match ? match[0] : (value ? String(value) : MISSING);
}

export function dateShort(value) {
  const match = String(value || '').match(/^\d{4}-(\d{2})-(\d{2})/);
  return match ? match[1] + '-' + match[2] : (value ? String(value) : MISSING);
}

export function dateCompact(value) {
  const match = String(value || '').match(/^\d{4}-(\d{2})-(\d{2})/);
  return match ? match[1] + match[2] : (value ? String(value) : MISSING);
}

/** ISO 时间戳 → 09-28 15:04（同日显示省略日期由调用方决定）。 */
export function stamp(value) {
  if (!value) return MISSING;
  const match = String(value).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/);
  return match ? match[2] + '-' + match[3] + ' ' + match[4] + ':' + match[5] : String(value);
}

export function timeOnly(value) {
  if (!value) return MISSING;
  const match = String(value).match(/[T ](\d{2}):(\d{2})/);
  return match ? match[1] + ':' + match[2] : String(value);
}

export function duration(start, end) {
  if (!start || !end) return MISSING;
  const a = Date.parse(start);
  const b = Date.parse(end);
  if (!Number.isFinite(a) || !Number.isFinite(b) || b < a) return MISSING;
  const seconds = Math.round((b - a) / 1000);
  if (seconds < 60) return seconds + ' 秒';
  const minutes = Math.floor(seconds / 60);
  const rest = seconds % 60;
  return rest ? minutes + ' 分 ' + rest + ' 秒' : minutes + ' 分';
}

export function days(value) {
  return isNum(value) ? value.toFixed(1) + ' 日' : MISSING;
}

export function years(value) {
  return isNum(value) ? value.toFixed(2) + ' 年' : MISSING;
}

/** 得分统一到 0–100（兼容后端返回 0–1 的小数）。 */
export function scoreValue(value) {
  if (!isNum(value)) return null;
  return clamp(value <= 1 ? value * 100 : value, 0, 100);
}

export function score(value, digits = 1) {
  const normalized = scoreValue(value);
  return normalized == null ? MISSING : normalized.toFixed(digits);
}

export function gradeClass(grade) {
  if (grade === 'A') return 'grade-a';
  if (grade === 'B') return 'grade-b';
  if (grade === 'C') return 'grade-c';
  return 'grade-none';
}

export function valueTone(value) {
  if (!isNum(value) || value === 0) return 'flat';
  return value > 0 ? 'up' : 'down';
}

export function statusTone(status) {
  const key = String(status || '').toLowerCase();
  if (['success', 'ok', 'done', 'final'].includes(key)) return 'ok';
  if (['failed', 'error', 'missing'].includes(key)) return 'bad';
  if (['running', 'queued', 'processing', 'prelim'].includes(key)) return 'warn';
  return 'idle';
}

export function debounce(fn, wait = 300) {
  let timer = null;
  const wrapped = (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, wait);
  };
  wrapped.cancel = () => {
    if (timer) clearTimeout(timer);
    timer = null;
  };
  return wrapped;
}

export function nextFrame(fn) {
  if (typeof requestAnimationFrame === 'function') requestAnimationFrame(fn);
  else setTimeout(fn, 16);
}

/** 按逗号/空白解析数字列表，用于参数扫描输入。 */
export function parseNumberList(raw) {
  return String(raw || '')
    .split(/[\s,，、;；]+/)
    .map((part) => Number(part))
    .filter((value) => Number.isFinite(value));
}

/** 把 `a_b_c` 之类后端字段名转成可读兜底标签。 */
export function humanizeKey(key) {
  const dict = {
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
    metric: '指标快照',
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
    metric: '指标',
  };
  if (dict[key]) return dict[key];
  return String(key || '')
    .replace(/_pct$/, '')
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

/** 深度读取对象路径，用于兼容后端字段微调。 */
export function pick(obj, ...keys) {
  for (const key of keys) {
    if (key == null) continue;
    if (typeof key === 'string') {
      if (obj && Object.prototype.hasOwnProperty.call(obj, key) && obj[key] != null) return obj[key];
    } else if (Array.isArray(key)) {
      let cur = obj;
      for (const part of key) {
        if (cur == null || typeof cur !== 'object') { cur = undefined; break; }
        cur = cur[part];
      }
      if (cur != null) return cur;
    }
  }
  return undefined;
}

/** 只保留有限数值，其余返回 null。 */
export function numberOrNull(value) {
  return isNum(value) ? value : null;
}

export function arr(value) {
  return Array.isArray(value) ? value : [];
}

export function obj(value) {
  return isObj(value) ? value : {};
}

export function uniqueBy(list, keyFn) {
  const seen = new Set();
  const out = [];
  for (const item of arr(list)) {
    const key = keyFn(item);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(item);
  }
  return out;
}
