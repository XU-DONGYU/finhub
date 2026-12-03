/**
 * 输入记忆：用 localStorage 持久化页面控件值，刷新 / 路由往返后恢复。
 *
 * 键约定：`finhub.memory.v1:<route>:<id>`，route 取当前 hash 的页面名，
 * 避免 `#/grid` 与 `#/backtest` 的同名 id 相互覆盖。
 *
 * 安全约定：file / password / hidden / 按钮类控件不记忆；id 含
 * csrf / token / password / secret / api_key 的控件一律跳过；密钥与 CSRF
 * 不落 localStorage。页面也可用 `data-no-memory` 主动排除某个控件。
 *
 * 两种用法：
 * - `installMemory(root, { route, pinned })`：自动恢复 / 保存该容器内所有控件，
 *   适合表单型页面（网格分析、5 分钟回测、数据与任务）。`pinned` 里的 id 只保存、
 *   不从记忆恢复（例如 `#/grid?code=...` 的 URL code 必须优先）。
 * - `memoryFor(route)`：给状态型页面（筛选 / 重叠 / 主力追踪）显式读写，
 *   这些页面的控件值由内部 state 驱动，主动从 state 恢复比 DOM 自动回填更稳。
 */

const PREFIX = 'finhub.memory.v1';
const SKIP_TYPES = new Set(['file', 'password', 'hidden', 'submit', 'button', 'reset', 'image']);
const SKIP_ID_RE = /(csrf|token|password|passwd|secret|api[_-]?key)/i;

function storage() {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null;
  } catch (error) {
    return null;
  }
}

function readRaw(key) {
  const store = storage();
  if (!store) return null;
  try {
    return store.getItem(key);
  } catch (error) {
    return null;
  }
}

function writeRaw(key, value) {
  const store = storage();
  if (!store) return false;
  try {
    store.setItem(key, value);
    return true;
  } catch (error) {
    // 隐私模式 / 容量不足时静默降级：输入记忆是增强功能，不应影响页面主流程。
    return false;
  }
}

function encodeValue(value) {
  try {
    return JSON.stringify({ v: value == null ? '' : String(value) });
  } catch (error) {
    return JSON.stringify({ v: '' });
  }
}

function encodeChecked(checked) {
  return JSON.stringify({ c: !!checked });
}

function decode(raw) {
  if (raw == null) return null;
  try {
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch (error) {
    return null;
  }
}

/** 当前 hash 的页面名（route），无 hash 时按 overview 处理。 */
export function routeKey() {
  const raw = String((typeof location !== 'undefined' && location.hash) || '');
  const path = raw.replace(/^#\/?/, '').split('?')[0].replace(/\/+$/, '').toLowerCase();
  return path || 'overview';
}

export function memoryKey(route, id) {
  return PREFIX + ':' + (route || routeKey()) + ':' + id;
}

export function readMemory(id, route = routeKey()) {
  return decode(readRaw(memoryKey(route, id)));
}

export function saveValue(id, value, route = routeKey()) {
  return writeRaw(memoryKey(route, id), encodeValue(value));
}

export function saveChecked(id, checked, route = routeKey()) {
  return writeRaw(memoryKey(route, id), encodeChecked(checked));
}

/** 给状态型页面用的 route 绑定读写器。 */
export function memoryFor(route = routeKey()) {
  const scope = route;
  return {
    route: scope,
    text(id, fallback = '') {
      const parsed = readMemory(id, scope);
      if (!parsed || parsed.v == null) return fallback;
      return String(parsed.v);
    },
    number(id, fallback) {
      const parsed = readMemory(id, scope);
      const raw = parsed && parsed.v != null ? Number(parsed.v) : NaN;
      return Number.isFinite(raw) ? raw : fallback;
    },
    bool(id, fallback = false) {
      const parsed = readMemory(id, scope);
      if (!parsed) return fallback;
      if (typeof parsed.c === 'boolean') return parsed.c;
      if (parsed.v == null) return fallback;
      return parsed.v === true || parsed.v === 'true' || parsed.v === '1';
    },
    json(id, fallback) {
      const parsed = readMemory(id, scope);
      if (!parsed || parsed.v == null) return fallback;
      try {
        return JSON.parse(String(parsed.v));
      } catch (error) {
        return fallback;
      }
    },
    save(id, value) {
      return saveValue(id, value, scope);
    },
    saveChecked(id, checked) {
      return saveChecked(id, checked, scope);
    },
  };
}

function isEligible(element) {
  if (!element || !element.tagName || !element.id) return false;
  const tag = element.tagName;
  if (tag !== 'INPUT' && tag !== 'SELECT' && tag !== 'TEXTAREA') return false;
  if (element.hasAttribute('data-no-memory')) return false;
  if (SKIP_ID_RE.test(element.id)) return false;
  if (tag === 'INPUT' && SKIP_TYPES.has(String(element.type || 'text').toLowerCase())) return false;
  return true;
}

function isCheckable(element) {
  return element.tagName === 'INPUT' && (element.type === 'checkbox' || element.type === 'radio');
}

function applySaved(element, route, pinned) {
  if (!isEligible(element) || pinned.has(element.id)) return;
  const parsed = readMemory(element.id, route);
  if (!parsed) return;
  if (isCheckable(element)) {
    if (typeof parsed.c !== 'boolean') return;
    // 单选按钮只恢复「选中」；不主动取消同组其他按钮，避免把页面默认值清掉。
    if (element.type === 'radio' && !parsed.c) return;
    if (element.checked !== parsed.c) element.checked = parsed.c;
    return;
  }
  const value = parsed.v == null ? '' : String(parsed.v);
  if (element.tagName === 'SELECT') {
    const options = Array.from(element.options || []);
    if (!options.some((option) => option.value === value)) return;
    if (element.value !== value) element.value = value;
    return;
  }
  if (element.value !== value) element.value = value;
}

function persistElement(element, route) {
  if (!isEligible(element)) return;
  if (isCheckable(element)) saveChecked(element.id, element.checked, route);
  else saveValue(element.id, element.value, route);
}

/**
 * 在容器内自动安装输入记忆。
 * @param {HTMLElement} container
 * @param {{route?:string, pinned?:string[]}} options
 * @returns {{restore:Function, destroy:Function, route:string}}
 */
export function installMemory(container, { route = routeKey(), pinned = [] } = {}) {
  if (!container) {
    return { restore() {}, destroy() {}, route };
  }
  const pinnedSet = new Set((pinned || []).filter(Boolean));

  const restore = () => {
    container.querySelectorAll('input[id],select[id],textarea[id]').forEach((element) => {
      applySaved(element, route, pinnedSet);
    });
  };

  const onInput = (event) => {
    const target = event.target;
    if (target && target.tagName) persistElement(target, route);
  };

  const observer = new MutationObserver((mutations) => {
    let needRestore = false;
    mutations.forEach((mutation) => {
      if (mutation.type !== 'childList') return;
      const mutationTarget = mutation.target;
      if (mutationTarget && mutationTarget.tagName === 'SELECT') {
        // 选项由接口动态填充后，再尝试恢复一次已保存的值。
        applySaved(mutationTarget, route, pinnedSet);
      }
      mutation.addedNodes.forEach((node) => {
        if (!node || node.nodeType !== 1) return;
        if (isEligible(node)) needRestore = true;
        else if (node.querySelector && node.querySelector('input[id],select[id],textarea[id]')) needRestore = true;
      });
    });
    if (needRestore) restore();
  });

  container.addEventListener('input', onInput, true);
  container.addEventListener('change', onInput, true);
  observer.observe(container, { childList: true, subtree: true });
  restore();

  return {
    route,
    restore,
    destroy() {
      observer.disconnect();
      container.removeEventListener('input', onInput, true);
      container.removeEventListener('change', onInput, true);
    },
  };
}
