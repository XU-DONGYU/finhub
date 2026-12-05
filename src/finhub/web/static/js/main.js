/**
 * FinHub 前端入口：注册 Hash 路由（7 个主导航页 + #/backtest 兼容入口，共 8 条）、
 * 探测服务健康状态、安装全局错误兜底。
 */

import { api } from './api.js';
import { createRouter } from './router.js';
import { setServiceStatus, setGlobalDates, setStaleFlag, toast } from './ui.js';
import * as overviewPage from './pages/overview.js';
import * as screenerPage from './pages/screener.js';
import * as gridPage from './pages/grid.js';
import * as trackPage from './pages/track.js';
import * as overlapPage from './pages/overlap.js';
import * as opsPage from './pages/ops.js';
import * as wikiPage from './pages/wiki.js';

const routes = {
  overview: { title: '总览', mount: overviewPage.mount },
  screener: { title: '网格筛选', mount: screenerPage.mount },
  grid: { title: '网格分析', mount: gridPage.mount },
  backtest: {
    title: '网格分析 · 5分钟回测',
    mount: (outlet, ctx) => gridPage.mount(outlet, { ...ctx, params: { ...(ctx.params || {}), mode: '5m' } }),
  },
  track: { title: '主力追踪', mount: trackPage.mount },
  overlap: { title: 'ETF 重叠', mount: overlapPage.mount },
  ops: { title: '数据与任务', mount: opsPage.mount },
  wiki: { title: '网格百科', mount: wikiPage.mount },
};

async function checkHealth() {
  setServiceStatus('idle', '检查服务…');
  try {
    const { data } = await api.health({ timeoutMs: 6000 });
    const health = data && typeof data === 'object' ? data : {};
    const degraded = health.status === 'degraded' || health.db === false;
    setServiceStatus(degraded ? 'warn' : 'ok', degraded ? '服务降级' : '服务正常');
    if (health.version) {
      const node = document.getElementById('service-text');
      if (node) node.textContent = (degraded ? '服务降级' : '服务正常') + ' · v' + health.version;
    }
  } catch (error) {
    setServiceStatus('bad', '服务不可达');
  }
}

/**
 * 用一次 /overview 预填全站数据日期条；各页面拿到自己的 meta 后还会覆盖对应日期。
 * overview 聚合较慢或失败时，再分别请求 assets / overlap / flow 兜底，保证从任意
 * 路由直接进入（例如 #/grid）也能看到「筛选」日期。失败时静默，不阻塞当前页。
 */
async function seedHeaderDates() {
  const filled = { market: false, screen: false, track: false, overlap: false };

  // 筛选日期单独尽早取，避免 overview 聚合慢时通过 #/grid 直接进入出现「筛选 —」。
  const screenTask = api.screenerAssets({ timeoutMs: 15000 })
    .then(({ data }) => {
      if (data && data.as_of) {
        setGlobalDates({ screen: data.as_of });
        filled.screen = true;
      }
    })
    .catch(() => {});

  const overviewTask = api.overview({ timeoutMs: 12000 })
    .then(({ data }) => {
      if (!data || typeof data !== 'object') return;
      const market = data.market && typeof data.market === 'object' ? data.market : {};
      const screener = data.screener && typeof data.screener === 'object' ? data.screener : {};
      const track = data.track && typeof data.track === 'object' ? data.track : {};
      const overlap = data.overlap && typeof data.overlap === 'object' ? data.overlap : {};
      const dates = {
        market: market.as_of || market.date || market.trade_date || null,
        screen: screener.as_of || screener.date || null,
        track: track.flow_date || track.date || track.trade_date || null,
        overlap: overlap.weight_date || overlap.date || overlap.as_of || null,
      };
      setGlobalDates(dates);
      Object.keys(dates).forEach((key) => { if (dates[key]) filled[key] = true; });
      if (Array.isArray(data.sources)) {
        setStaleFlag(data.sources.some((source) => source && source.stale));
      }
    })
    .catch(() => {});

  await Promise.allSettled([screenTask, overviewTask]);

  const pending = [];
  if (!filled.screen) {
    pending.push(api.screenerAssets({ timeoutMs: 15000 })
      .then(({ data }) => { if (data && data.as_of) setGlobalDates({ screen: data.as_of }); })
      .catch(() => {}));
  }
  if (!filled.overlap) {
    pending.push(api.overlapIndices({ timeoutMs: 15000 })
      .then(({ data }) => { if (data && data.weight_date) setGlobalDates({ overlap: data.weight_date }); })
      .catch(() => {}));
  }
  if (!filled.track) {
    pending.push(api.etfFlow({}, { timeoutMs: 20000 })
      .then(({ data }) => { if (data && data.date) setGlobalDates({ track: data.date }); })
      .catch(() => {}));
  }
  if (pending.length) await Promise.allSettled(pending);
}

function installGlobalErrorHandlers() {
  window.addEventListener('unhandledrejection', (event) => {
    const reason = event.reason;
    if (reason && (reason.name === 'AbortError' || reason.code === 'ABORTED')) return;
    console.error('[finhub] unhandled rejection', reason);
    if (reason && reason.message) toast('后台请求异常：' + reason.message, 'error');
  });
  window.addEventListener('error', (event) => {
    if (event && event.message) {
      console.error('[finhub] uncaught error', event.message);
    }
  });
}

function boot() {
  installGlobalErrorHandlers();
  createRouter(routes);
  checkHealth();
  seedHeaderDates();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', boot, { once: true });
} else {
  boot();
}

export { routes };
