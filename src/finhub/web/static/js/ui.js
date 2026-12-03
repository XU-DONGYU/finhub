/**
 * 共享 UI 组件与全局壳层状态（数据日期条、服务状态、抽屉、Toast）。
 * 本模块只做展示，不包含任何业务计算。
 */

import { esc, isNum, int, text, stamp, dateFull, MISSING, statusTone } from './format.js';

export const ASSETS = {
  stock: { label: 'A股', full: 'A股股票', digits: 2, currency: '元' },
  etf: { label: 'ETF', full: '场内 ETF', digits: 3, currency: '元' },
  cb: { label: '可转债', full: '可转债', digits: 3, currency: '元' },
  us_etf: { label: '美股ETF', full: '美股 ETF', digits: 2, currency: '美元' },
};

export const ASSET_ORDER = ['stock', 'etf', 'cb', 'us_etf'];

export const INDEX_NAMES = {
  '000001': '上证综指',
  '000016': '上证50',
  '000300': '沪深300',
  '000510': '中证A500',
  '930050': '中证A50',
  '000905': '中证500',
  '000852': '中证1000',
  '932000': '中证2000',
  '000688': '科创50',
  '399006': '创业板指',
  '000922': '中证红利',
  '000932': '中证消费',
  '000933': '中证医药',
  'H30184': '全指半导',
  '930997': '新能源车',
  '399986': '中证银行',
  '399975': '证券公司',
};

export const STATUS_LABELS = {
  queued: '排队',
  running: '运行中',
  processing: '处理中',
  success: '成功',
  ok: '正常',
  done: '完成',
  failed: '失败',
  error: '异常',
  skipped: '跳过',
  degraded: '降级',
  final: '定稿',
  prelim: '初步',
  missing: '缺失',
};

export function statusLabel(status) {
  const key = String(status || '').toLowerCase();
  return STATUS_LABELS[key] || (status ? String(status) : MISSING);
}

export function statusBadge(status) {
  return badge(statusLabel(status), statusTone(status));
}

export function badge(label, tone = 'idle', extraClass = '') {
  return '<span class="badge badge-' + esc(tone) + (extraClass ? ' ' + esc(extraClass) : '') + '">' +
    esc(label) + '</span>';
}

export function gradeBadge(grade) {
  if (!grade || grade === '-') return '<span class="badge badge-idle">—</span>';
  const tone = grade === 'A' ? 'good' : grade === 'B' ? 'mid' : 'idle';
  return badge(grade, tone, 'badge-grade');
}

export function passBadge(passed, reasons = []) {
  if (passed) return '<span class="pass-badge is-ok"><i aria-hidden="true"></i>通过</span>';
  const tip = Array.isArray(reasons) && reasons.length ? reasons.join('；') : '未通过硬过滤';
  return '<span class="pass-badge is-fail" title="' + esc(tip) + '"><i aria-hidden="true"></i>未通过</span>';
}

export function levelBadge(level) {
  const key = String(level || '').toUpperCase();
  if (key === 'L2') return badge('L2 中推断', 'warn', 'badge-level');
  if (key === 'L1') return badge('L1 弱推断', 'info', 'badge-level');
  return badge(level || '—', 'idle', 'badge-level');
}

export function staleTag(stale, label = '数据过期') {
  return stale ? '<span class="stale-tag" title="数据日期落后于交易日历，请谨慎使用">' + esc(label) + '</span>' : '';
}

export function skeleton(width = '100%', height = '14px') {
  return '<span class="skeleton" style="width:' + esc(width) + ';height:' + esc(height) + '"></span>';
}

export function skeletonLines(count = 3) {
  let out = '';
  for (let i = 0; i < count; i += 1) {
    out += '<div class="skeleton-line">' + skeleton(i === count - 1 ? '62%' : '100%', '12px') + '</div>';
  }
  return '<div class="skeleton-stack">' + out + '</div>';
}

export function skeletonCards(count = 4) {
  let out = '';
  for (let i = 0; i < count; i += 1) {
    out += '<div class="skeleton-card">' +
      '<div class="skeleton-line">' + skeleton('42%', '11px') + '</div>' +
      '<div class="skeleton-line">' + skeleton('66%', '24px') + '</div>' +
      '<div class="skeleton-line">' + skeleton('52%', '10px') + '</div>' +
      '</div>';
  }
  return '<div class="kpi-grid">' + out + '</div>';
}

export function skeletonTable(rows = 6, cols = 6) {
  let head = '';
  for (let c = 0; c < cols; c += 1) head += '<span>' + skeleton('80%', '10px') + '</span>';
  let body = '';
  for (let r = 0; r < rows; r += 1) {
    let row = '';
    for (let c = 0; c < cols; c += 1) row += '<span>' + skeleton(c === 0 ? '46%' : '64%', '11px') + '</span>';
    body += '<div class="skeleton-row">' + row + '</div>';
  }
  return '<div class="skeleton-table" aria-hidden="true"><div class="skeleton-row is-head">' + head + '</div>' + body + '</div>';
}

export function skeletonChart(height = 220) {
  return '<div class="skeleton-chart" style="height:' + esc(String(height)) + 'px" aria-hidden="true">' +
    '<span class="skeleton" style="width:100%;height:100%"></span></div>';
}

export function stateLoading(label = '加载中…', variant = 'lines') {
  let placeholder = skeletonLines(4);
  if (variant === 'table') placeholder = skeletonTable(6, 6);
  else if (variant === 'cards') placeholder = skeletonCards(4);
  else if (variant === 'chart') placeholder = skeletonChart(220);
  return '<div class="state-panel is-loading" role="status">' +
    '<div class="state-loading-label"><span class="spinner" aria-hidden="true"></span>' + esc(label) + '</div>' +
    placeholder + '</div>';
}

export function stateEmpty(title, message = '', actions = []) {
  let actionsHtml = '';
  if (Array.isArray(actions) && actions.length) {
    actionsHtml = '<div class="state-actions">' + actions.map((item) => {
      const action = item.action ? ' data-action="' + esc(item.action) + '"' : '';
      const value = item.value != null ? ' data-value="' + esc(item.value) + '"' : '';
      const kind = item.kind === 'primary' ? ' btn-primary' : '';
      return '<button type="button" class="btn btn-sm' + kind + '"' + action + value + '>' + esc(item.label) + '</button>';
    }).join('') + '</div>';
  }
  return '<div class="state-panel is-empty">' +
    '<div class="state-mark" aria-hidden="true">◇</div>' +
    '<h3 class="state-title">' + esc(title) + '</h3>' +
    (message ? '<p class="state-msg">' + esc(message) + '</p>' : '') +
    actionsHtml + '</div>';
}

export function stateError(error, retryKey = 'retry', title = '加载失败', hint = '') {
  const message = error && error.message ? error.message : String(error || '未知错误');
  const code = error && error.code ? String(error.code) : '';
  let extraHint = hint;
  if (!extraHint && (code === 'NETWORK_ERROR' || code === 'TIMEOUT')) {
    extraHint = '请确认 FastAPI 服务与反向代理可用；已有旧数据时页面仍会保留其他区块。';
  }
  return '<div class="state-panel is-error" role="alert">' +
    '<div class="state-mark" aria-hidden="true">!</div>' +
    '<h3 class="state-title">' + esc(title) + '</h3>' +
    '<p class="state-msg">' + esc(message) + '</p>' +
    (extraHint ? '<p class="state-hint">' + esc(extraHint) + '</p>' : '') +
    (retryKey ? '<div class="state-actions"><button type="button" class="btn btn-sm" data-retry="' +
      esc(retryKey) + '">重试</button></div>' : '') +
    '</div>';
}

export function sectionCard({ id = '', title = '', subtitle = '', actions = '', body = '', foot = '', className = '' }) {
  return '<section class="card' + (className ? ' ' + esc(className) : '') + '"' + (id ? ' id="' + esc(id) + '"' : '') + '>' +
    (title || actions
      ? '<header class="card-head"><div class="card-head-main">' +
        (title ? '<h2 class="card-title">' + title + '</h2>' : '') +
        (subtitle ? '<p class="card-sub">' + subtitle + '</p>' : '') +
        '</div>' + (actions ? '<div class="card-actions">' + actions + '</div>' : '') + '</header>'
      : '') +
    '<div class="card-body">' + body + '</div>' +
    (foot ? '<footer class="card-foot">' + foot + '</footer>' : '') +
    '</section>';
}

export function kpiCard({ label, value, unit = '', sub = '', tone = '', tip = '', valueHtml = '' }) {
  return '<div class="kpi' + (tone ? ' tone-' + esc(tone) : '') + '"' + (tip ? ' title="' + esc(tip) + '"' : '') + '>' +
    '<div class="kpi-label">' + esc(label) + '</div>' +
    '<div class="kpi-value">' + (valueHtml || esc(value == null ? MISSING : value)) +
    (unit ? '<span class="kpi-unit">' + esc(unit) + '</span>' : '') + '</div>' +
    (sub ? '<div class="kpi-sub">' + sub + '</div>' : '') +
    '</div>';
}

export function kpiGrid(items, className = '') {
  return '<div class="kpi-grid' + (className ? ' ' + esc(className) : '') + '">' + items.map(kpiCard).join('') + '</div>';
}

export function sourceFoot(meta = {}, extra = '') {
  const parts = [];
  if (meta.as_of) parts.push('数据截至 <b>' + esc(dateFull(meta.as_of)) + '</b>');
  if (meta.generated_at) parts.push('生成于 ' + esc(stamp(meta.generated_at)));
  if (meta.source) parts.push('来源 ' + esc(meta.source));
  if (extra) parts.push(extra);
  return parts.length ? parts.join('<span class="sep">·</span>') : '';
}

export function dataTable(columns, rows, options = {}) {
  const { className = '', rowAttrs = null, emptyHtml = '' } = options;
  if (!Array.isArray(rows) || rows.length === 0) {
    return emptyHtml || stateEmpty('暂无数据', '当前筛选条件下没有记录。');
  }
  const head = columns.map((col) => {
    const cls = col.align === 'right' ? ' is-num' : col.align === 'center' ? ' is-center' : '';
    const sortable = col.sortable ? ' data-sort="' + esc(col.key || '') + '"' : '';
    const tip = col.tip ? ' title="' + esc(col.tip) + '"' : '';
    const width = col.width ? ' style="width:' + esc(col.width) + '"' : '';
    return '<th class="' + cls.trim() + (col.sortable ? ' is-sortable' : '') + '"' + sortable + tip + width + '>' +
      esc(col.label) + '</th>';
  }).join('');
  const body = rows.map((row, index) => {
    const attrs = typeof rowAttrs === 'function' ? rowAttrs(row, index) : (rowAttrs || '');
    const cells = columns.map((col) => {
      const cls = col.align === 'right' ? ' is-num' : col.align === 'center' ? ' is-center' : '';
      const content = typeof col.render === 'function' ? col.render(row, index) : esc(text(row[col.key]));
      return '<td class="' + cls.trim() + (col.cellClass ? ' ' + col.cellClass : '') + '">' + content + '</td>';
    }).join('');
    return '<tr' + (attrs ? ' ' + attrs : '') + '>' + cells + '</tr>';
  }).join('');
  return '<div class="table-wrap"><p class="table-scroll-hint">左右滑动查看全部列 <span aria-hidden="true">→</span></p>' +
    '<table class="data-table' + (className ? ' ' + className : '') + '">' +
    '<thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table></div>';
}

export function pager({ page = 1, totalPages = 1, total = 0, pageSize = 50, unit = '条' } = {}) {
  const safeTotal = isNum(total) ? total : 0;
  const pages = Math.max(1, isNum(totalPages) ? totalPages : Math.ceil(safeTotal / Math.max(1, pageSize)));
  const current = Math.min(pages, Math.max(1, isNum(page) ? page : 1));
  const buttons = [];
  const pushPage = (n) => {
    buttons.push('<button type="button" class="page-btn' + (n === current ? ' is-active' : '') +
      '" data-page="' + n + '"' + (n === current ? ' aria-current="page"' : '') + '>' + n + '</button>');
  };
  const span = (label) => buttons.push('<span class="page-gap">' + label + '</span>');

  let start = Math.max(1, current - 2);
  let end = Math.min(pages, start + 4);
  start = Math.max(1, end - 4);
  if (start > 1) {
    pushPage(1);
    if (start > 2) span('…');
  }
  for (let i = start; i <= end; i += 1) pushPage(i);
  if (end < pages) {
    if (end < pages - 1) span('…');
    pushPage(pages);
  }

  return '<div class="pager">' +
    '<span class="pager-info">第 <b>' + int(current) + '</b> / ' + int(pages) + ' 页 · 共 <b>' +
    int(safeTotal) + '</b> ' + esc(unit) + '</span>' +
    '<div class="pager-actions">' +
    '<button type="button" class="btn btn-sm" data-page="' + (current - 1) + '"' + (current <= 1 ? ' disabled' : '') + '>上一页</button>' +
    buttons.join('') +
    '<button type="button" class="btn btn-sm" data-page="' + (current + 1) + '"' + (current >= pages ? ' disabled' : '') + '>下一页</button>' +
    '</div></div>';
}

export function tabs(items, activeKey, attr = 'data-tab') {
  return '<div class="tabs" role="tablist">' + items.map((item) => {
    const active = item.key === activeKey;
    return '<button type="button" class="tab' + (active ? ' is-active' : '') + '" role="tab" aria-selected="' +
      (active ? 'true' : 'false') + '" ' + attr + '="' + esc(item.key) + '">' +
      esc(item.label) + (isNum(item.count) ? '<span class="tab-count">' + int(item.count) + '</span>' : '') +
      '</button>';
  }).join('') + '</div>';
}

export function chips(items, selected, attr = 'data-chip', { allLabel = '全部' } = {}) {
  const selectedSet = selected instanceof Set ? selected : new Set(selected || []);
  let out = '';
  if (allLabel) {
    out += '<button type="button" class="chip' + (selectedSet.size === 0 ? ' is-active' : '') +
      '" ' + attr + '="__all" aria-pressed="' + (selectedSet.size === 0 ? 'true' : 'false') + '">' + esc(allLabel) + '</button>';
  }
  out += items.map((item) => {
    const active = selectedSet.has(item.key);
    return '<button type="button" class="chip' + (active ? ' is-active' : '') + '" ' + attr + '="' + esc(item.key) +
      '" aria-pressed="' + (active ? 'true' : 'false') + '"' + (item.title ? ' title="' + esc(item.title) + '"' : '') + '>' +
      esc(item.label) + (isNum(item.count) ? '<span class="chip-count">' + int(item.count) + '</span>' : '') + '</button>';
  }).join('');
  return '<div class="chips" role="group">' + out + '</div>';
}

export function field({ id, label, hint = '', input = '', className = '' }) {
  return '<div class="field' + (className ? ' ' + esc(className) : '') + '">' +
    '<label class="field-label" for="' + esc(id) + '">' + esc(label) + '</label>' +
    input +
    (hint ? '<p class="field-hint">' + esc(hint) + '</p>' : '') +
    '</div>';
}

export function inlineNotice(message, tone = 'info') {
  if (!message) return '';
  return '<div class="notice notice-' + esc(tone) + '">' + message + '</div>';
}

export function staleNotice(staleItems = []) {
  const items = (staleItems || []).filter(Boolean);
  if (!items.length) return '';
  return '<div class="notice notice-warn"><b>数据可能过期：</b>' + items.map(esc).join('、') +
    '。请以交易所或指数公司最新披露为准。</div>';
}

export function toast(message, tone = 'info', timeout = 4200) {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const el = document.createElement('div');
  el.className = 'toast toast-' + tone;
  el.textContent = message;
  root.appendChild(el);
  while (root.children.length > 4) root.removeChild(root.firstElementChild);
  setTimeout(() => {
    el.classList.add('is-out');
    setTimeout(() => el.remove(), 260);
  }, timeout);
}

/* ------------------------------------------------------------------ 全局日期条 */

const headerState = {
  dates: { market: null, screen: null, track: null, overlap: null },
  stale: false,
};

function renderDatebar() {
  const bar = document.getElementById('datebar');
  if (!bar) return;
  Object.keys(headerState.dates).forEach((key) => {
    const slot = bar.querySelector('[data-date="' + key + '"] b');
    if (!slot) return;
    const value = headerState.dates[key];
    slot.textContent = value ? dateFull(value) : '—';
  });
  const stale = document.getElementById('stale-badge');
  if (stale) stale.hidden = !headerState.stale;
}

export function setGlobalDates(partial = {}) {
  const next = { ...headerState.dates };
  Object.keys(headerState.dates).forEach((key) => {
    if (partial[key] != null && partial[key] !== '') next[key] = partial[key];
  });
  headerState.dates = next;
  renderDatebar();
}

export function setStaleFlag(value) {
  headerState.stale = !!value;
  renderDatebar();
}

export function setServiceStatus(state, label) {
  const dot = document.getElementById('service-dot');
  const textNode = document.getElementById('service-text');
  if (dot) {
    dot.className = 'status-dot is-' + (state || 'idle');
  }
  if (textNode) textNode.textContent = label || '未知';
}

/* ------------------------------------------------------------------ 抽屉 */

let drawerEls = null;
let drawerReturnFocus = null;
let drawerOnClose = null;
let drawerOpen = false;

function ensureDrawer() {
  if (drawerEls) return drawerEls;
  const root = document.getElementById('drawer-root');
  if (!root) return null;
  root.innerHTML =
    '<div class="drawer-overlay" data-drawer-close="1"></div>' +
    '<aside class="drawer" id="detail-drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" aria-hidden="true">' +
    '  <header class="drawer-head">' +
    '    <div class="drawer-head-main"><h2 class="drawer-title" id="drawer-title">详情</h2><p class="drawer-sub" id="drawer-sub"></p></div>' +
    '    <button type="button" class="icon-btn" data-drawer-close="1" aria-label="关闭详情">✕</button>' +
    '  </header>' +
    '  <div class="drawer-body" id="drawer-body"></div>' +
    '  <footer class="drawer-foot" id="drawer-foot" hidden></footer>' +
    '</aside>';
  drawerEls = {
    root,
    overlay: root.querySelector('.drawer-overlay'),
    drawer: root.querySelector('.drawer'),
    title: root.querySelector('#drawer-title'),
    sub: root.querySelector('#drawer-sub'),
    body: root.querySelector('#drawer-body'),
    foot: root.querySelector('#drawer-foot'),
  };

  root.addEventListener('click', (event) => {
    const closer = event.target instanceof Element ? event.target.closest('[data-drawer-close]') : null;
    if (closer) closeDrawer();
  });

  document.addEventListener('keydown', (event) => {
    if (!drawerOpen) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      closeDrawer();
      return;
    }
    if (event.key !== 'Tab' || !drawerEls) return;
    const focusables = Array.from(drawerEls.drawer.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
    )).filter((node) => node.offsetParent !== null);
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  });

  return drawerEls;
}

export function openDrawer({ title = '详情', subtitle = '', body = '', foot = '', onClose = null }) {
  const els = ensureDrawer();
  if (!els) return null;
  drawerOpen = true;
  drawerReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  drawerOnClose = typeof onClose === 'function' ? onClose : null;
  els.title.textContent = title || '详情';
  els.sub.textContent = subtitle || '';
  els.sub.hidden = !subtitle;
  els.body.innerHTML = body;
  els.foot.innerHTML = foot || '';
  els.foot.hidden = !foot;
  els.drawer.setAttribute('aria-hidden', 'false');
  els.root.classList.add('is-open');
  document.body.classList.add('drawer-open');
  const main = document.getElementById('view');
  const header = document.querySelector('.app-header');
  const footer = document.querySelector('.app-footer');
  [main, header, footer].forEach((node) => { if (node) node.setAttribute('inert', ''); });
  requestAnimationFrame(() => {
    els.drawer.classList.add('is-visible');
    const closeBtn = els.drawer.querySelector('[data-drawer-close]');
    if (closeBtn) closeBtn.focus({ preventScroll: true });
  });
  return els.body;
}

export function setDrawerContent({ title, subtitle, body, foot }) {
  const els = ensureDrawer();
  if (!els) return;
  if (title != null) els.title.textContent = title;
  if (subtitle != null) {
    els.sub.textContent = subtitle;
    els.sub.hidden = !subtitle;
  }
  if (body != null) els.body.innerHTML = body;
  if (foot != null) {
    els.foot.innerHTML = foot;
    els.foot.hidden = !foot;
  }
}

export function getDrawerBody() {
  const els = ensureDrawer();
  return els ? els.body : null;
}

export function isDrawerOpen() {
  return drawerOpen;
}

export function closeDrawer() {
  if (!drawerEls || !drawerOpen) return;
  drawerOpen = false;
  drawerEls.root.classList.remove('is-open');
  drawerEls.drawer.classList.remove('is-visible');
  drawerEls.drawer.setAttribute('aria-hidden', 'true');
  document.body.classList.remove('drawer-open');
  const main = document.getElementById('view');
  const header = document.querySelector('.app-header');
  const footer = document.querySelector('.app-footer');
  [main, header, footer].forEach((node) => { if (node) node.removeAttribute('inert'); });
  if (drawerReturnFocus && document.contains(drawerReturnFocus)) {
    try { drawerReturnFocus.focus({ preventScroll: true }); } catch (error) { /* noop */ }
  }
  drawerReturnFocus = null;
  if (typeof drawerOnClose === 'function') {
    const fn = drawerOnClose;
    drawerOnClose = null;
    fn();
  }
}
