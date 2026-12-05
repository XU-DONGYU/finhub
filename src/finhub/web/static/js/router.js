/**
 * 极简 Hash 路由。
 * 负责：解析 `#/route?query`、切换页面、中止上一页未完成的请求、同步导航高亮与标题。
 * 查询串会解析成 `ctx.params`（如 `#/grid?code=002541&autorun=1`），供页面自动填充与联动。
 */

import { esc } from './format.js';

const ROUTE_TITLES = {
  overview: '总览',
  screener: '网格筛选',
  grid: '网格分析',
  track: '主力追踪',
  overlap: 'ETF 重叠',
  wiki: '网格百科',
  backtest: '5分钟回测',
  ops: '数据与任务',
};

/** 解析当前 hash，返回 { route, params, query }。 */
export function currentLocation() {
  const raw = String(location.hash || '').replace(/^#\/?/, '');
  const qIndex = raw.indexOf('?');
  const pathPart = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  const queryPart = qIndex >= 0 ? raw.slice(qIndex + 1) : '';
  const route = pathPart.replace(/\/+$/, '').toLowerCase() || 'overview';
  const params = {};
  if (queryPart) {
    try {
      new URLSearchParams(queryPart).forEach((value, key) => { params[key] = value; });
    } catch (error) {
      console.warn('[router] query parse failed', error);
    }
  }
  return { route, params, query: queryPart };
}

export function currentRoute() {
  return currentLocation().route;
}


function setNavActive(route) {
  document.querySelectorAll('#main-nav a[data-route]').forEach((link) => {
    const active = link.getAttribute('data-route') === route;
    link.classList.toggle('is-active', active);
    if (active) {
      link.setAttribute('aria-current', 'page');
      link.setAttribute('title', '点击刷新当前页');
    } else {
      link.removeAttribute('aria-current');
      link.removeAttribute('title');
    }
  });
}

function renderFatal(outlet, error) {
  outlet.innerHTML =
    '<div class="card state-card">' +
    '<h2>页面渲染失败</h2>' +
    '<p class="muted">' + esc(error && error.message ? error.message : '未知错误') + '</p>' +
    '<div class="state-actions"><button type="button" class="btn" data-router-reload>重新加载</button></div>' +
    '</div>';
  const btn = outlet.querySelector('[data-router-reload]');
  if (btn) btn.addEventListener('click', () => location.reload(), { once: true });
}

/**
 * @param {Record<string, {mount:(outlet:HTMLElement, ctx:object)=>({destroy?:Function}|void)}>} routes
 */
export function createRouter(routes) {
  const outlet = document.getElementById('view');
  if (!outlet) throw new Error('缺少 #view 容器');

  let active = null;
  let activeController = null;
  let lastRoute = null;
  let lastQuery = null;

  function cleanup() {
    if (active && typeof active.destroy === 'function') {
      try {
        active.destroy();
      } catch (error) {
        console.error('[router] destroy failed', error);
      }
    }
    active = null;
    if (activeController) {
      activeController.abort();
      activeController = null;
    }
  }

  function render({ initial = false } = {}) {
    const locationInfo = currentLocation();
    let route = locationInfo.route;
    if (!routes[route]) {
      location.replace('#/overview');
      route = 'overview';
    }

    cleanup();
    activeController = new AbortController();
    const ctx = {
      signal: activeController.signal,
      route,
      params: locationInfo.params,
      query: locationInfo.query,
      navigate: (target) => navigate(target),
    };

    setNavActive(route);
    document.title = 'FinHub · ' + (ROUTE_TITLES[route] || route);
    outlet.innerHTML = '';
    outlet.setAttribute('aria-busy', 'true');

    try {
      active = routes[route].mount(outlet, ctx) || null;
      outlet.setAttribute('aria-busy', 'false');
      if (!initial && (lastRoute !== route || lastQuery !== locationInfo.query)) {
        window.scrollTo({ top: 0, behavior: 'auto' });
        outlet.focus({ preventScroll: true });
      }
      lastRoute = route;
      lastQuery = locationInfo.query;
    } catch (error) {
      console.error('[router] mount failed', error);
      outlet.setAttribute('aria-busy', 'false');
      renderFatal(outlet, error);
    }
  }

  function navigate(target) {
    const next = String(target || '').replace(/^#\/?/, '');
    if (!next) {
      location.hash = '#/overview';
      return;
    }
    const current = String(location.hash || '').replace(/^#\/?/, '');
    if (current === next) {
      render();
      return;
    }
    location.hash = '#/' + next;
  }

  window.addEventListener('hashchange', () => render());

  document.addEventListener('click', (event) => {
    const link = event.target instanceof Element ? event.target.closest('a[href^="#/"]') : null;
    if (!link) return;
    if (link.target && link.target !== '_self') return;
    if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const target = link.getAttribute('href');
    if (!target) return;
    event.preventDefault();
    const isCurrentEmptyOverview = !location.hash && target === '#/overview';
    if (location.hash === target || isCurrentEmptyOverview) render();
    else location.hash = target;
  });

  render({ initial: true });

  return { navigate, refresh: () => render() };
}
