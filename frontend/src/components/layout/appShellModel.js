/**
 * AppShell 的无 React/DOM 依赖模型。
 *
 * 顶栏导航的激活态、Overview 全幅布局分支、旧版侧边栏 localStorage 清理与
 * 首屏下滚锚点都收拢在这里，便于 Node 直接做行为回归；组件只负责接线与渲染。
 */

/** 旧版可折叠侧边栏持久化键，仅用于清理，不再是布局状态来源。 */
export const LEGACY_SIDEBAR_KEY = 'finhub.sidebar_collapsed.v1';

/** Landing anchor id rendered by OverviewPage below the hero. */
export const MARKET_OVERVIEW_ANCHOR = 'market-overview';

/**
 * @typedef {{ key: string, path: string, label: string }} NavRouteMeta
 */

/** @type {readonly NavRouteMeta[]} */
export const NAV_ROUTE_META = Object.freeze([
  Object.freeze({ key: 'overview', path: '/overview', label: '总览' }),
  Object.freeze({ key: 'screener', path: '/screener', label: '网格筛选' }),
  Object.freeze({ key: 'grid', path: '/grid', label: '网格分析' }),
  Object.freeze({ key: 'track', path: '/track', label: '主力追踪' }),
  Object.freeze({ key: 'overlap', path: '/overlap', label: 'ETF 重叠' }),
  Object.freeze({ key: 'ops', path: '/ops', label: '数据与任务' }),
  Object.freeze({ key: 'wiki', path: '/wiki', label: '网格百科' }),
]);

/**
 * 把任意 pathname 归一化为一级路由段。空路径、`/`、`///` 回落到 overview。
 * @param {string | null | undefined} pathname
 * @returns {string}
 */
export function normalizePathname(pathname) {
  const raw = typeof pathname === 'string' ? pathname : '';
  return raw.replace(/^\/+/, '').split('/')[0].toLowerCase() || 'overview';
}

/**
 * 解析当前激活的导航 key；`/backtest` 是 `/grid` 的 5 分钟回测别名。
 * @param {string | null | undefined} pathname
 * @returns {string}
 */
export function resolveActiveRoute(pathname) {
  const segment = normalizePathname(pathname);
  return segment === 'backtest' ? 'grid' : segment;
}

/**
 * 为每个导航项计算 `active` 与 `aria-current`，保证同一时刻至多一个激活项。
 * 自定义 items（例如带 Lucide icon 的 NAV_ITEMS）会原样透传其余字段。
 * @template {NavRouteMeta} T
 * @param {string | null | undefined} pathname
 * @param {readonly T[]} [items]
 * @returns {Array<T & { active: boolean, ariaCurrent: 'page' | undefined }>}
 */
export function buildNavState(pathname, items = NAV_ROUTE_META) {
  const activeRoute = resolveActiveRoute(pathname);
  return items.map((item) => {
    const active = item.key === activeRoute;
    return { ...item, active, ariaCurrent: active ? 'page' : undefined };
  });
}

/**
 * Overview 首屏自带全幅容器，其余页面由 AppShell 统一包裹 1520px 容器，
 * 避免 overview 出现双重内边距或其它页面缺失内边距。
 * @param {string} activeRoute
 * @returns {boolean}
 */
export function wrapsChildrenInContainer(activeRoute) {
  return activeRoute !== 'overview';
}

/**
 * 清理旧版侧边栏折叠键；存储不可用或抛错时静默降级，不影响渲染。
 * @param {{ removeItem: (key: string) => void } | null} [storage]
 * @returns {void}
 */
export function clearLegacySidebarState(storage) {
  if (storage === null) return;
  try {
    const target = storage ?? globalThis.localStorage;
    if (target && typeof target.removeItem === 'function') {
      target.removeItem(LEGACY_SIDEBAR_KEY);
    }
  } catch {
    // localStorage 可能被隐私模式/浏览器策略禁用，布局不依赖它。
  }
}

/**
 * 从 Key Visual 平滑滚动到首屏下方的 `#market-overview`。
 * 锚点缺失时返回 false，避免抛错阻断交互。
 * @param {Pick<Document, 'getElementById'> | null} [doc]
 * @returns {boolean}
 */
export function scrollToMarketOverview(doc) {
  if (doc === null) return false;
  try {
    const target = (doc ?? globalThis.document)?.getElementById?.(MARKET_OVERVIEW_ANCHOR);
    if (!target || typeof target.scrollIntoView !== 'function') return false;
    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    return true;
  } catch {
    return false;
  }
}
