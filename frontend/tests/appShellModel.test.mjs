import test from 'node:test';
import assert from 'node:assert/strict';

import {
  LEGACY_SIDEBAR_KEY,
  MARKET_OVERVIEW_ANCHOR,
  NAV_ROUTE_META,
  buildNavState,
  clearLegacySidebarState,
  normalizePathname,
  resolveActiveRoute,
  scrollToMarketOverview,
  wrapsChildrenInContainer,
} from '../src/components/layout/appShellModel.js';

const PRIMARY_ROUTES = ['overview', 'screener', 'grid', 'track', 'overlap', 'ops', 'wiki'];

test('顶栏暴露恰好 7 条唯一主路由', () => {
  assert.equal(NAV_ROUTE_META.length, 7);
  assert.deepEqual(
    NAV_ROUTE_META.map((item) => item.key),
    PRIMARY_ROUTES,
  );
  assert.deepEqual(
    NAV_ROUTE_META.map((item) => item.path),
    PRIMARY_ROUTES.map((key) => `/${key}`),
  );
  assert.equal(new Set(NAV_ROUTE_META.map((item) => item.key)).size, 7);
  assert.equal(new Set(NAV_ROUTE_META.map((item) => item.path)).size, 7);
});

test('pathname 归一化覆盖空路径、根路径、大小写与嵌套段', () => {
  assert.equal(normalizePathname('/overview'), 'overview');
  assert.equal(normalizePathname('/'), 'overview');
  assert.equal(normalizePathname(''), 'overview');
  assert.equal(normalizePathname(null), 'overview');
  assert.equal(normalizePathname(undefined), 'overview');
  assert.equal(normalizePathname('///'), 'overview');
  assert.equal(normalizePathname('//TRACK//signals'), 'track');
  assert.equal(normalizePathname('/Screener'), 'screener');
});

test('7 条主路由 + /backtest 别名都能解析到正确的激活项', () => {
  for (const route of PRIMARY_ROUTES) {
    assert.equal(resolveActiveRoute(`/${route}`), route);
    assert.equal(resolveActiveRoute(`/${route}/detail/42`), route);
  }
  assert.equal(resolveActiveRoute('/backtest'), 'grid');
  assert.equal(resolveActiveRoute('/backtest/5m'), 'grid');
  assert.equal(resolveActiveRoute('/unknown'), 'unknown');
});

test('每条路由有且仅有一个导航项处于激活态', () => {
  for (const route of [...PRIMARY_ROUTES, 'backtest']) {
    const nav = buildNavState(`/${route}`);
    const active = nav.filter((item) => item.active);
    assert.equal(active.length, 1, `/${route} 应只有一个激活项`);
    assert.equal(active[0].key, route === 'backtest' ? 'grid' : route);
    assert.equal(active[0].ariaCurrent, 'page');
    assert.equal(
      nav.filter((item) => item.ariaCurrent === 'page').length,
      1,
      `/${route} 的 aria-current=page 必须唯一`,
    );
  }
  const unknown = buildNavState('/not-a-route');
  assert.equal(unknown.filter((item) => item.active).length, 0);
  assert.equal(unknown.filter((item) => item.ariaCurrent).length, 0);
});

test('buildNavState 透传 icon 等自定义字段，供桌面/移动导航共用', () => {
  const icon = { name: 'LayoutGrid' };
  const items = [{ key: 'overview', path: '/overview', label: '总览', icon }];
  const [state] = buildNavState('/overview', items);
  assert.equal(state.icon, icon);
  assert.equal(state.active, true);
  assert.equal(state.ariaCurrent, 'page');
  // 不修改传入的原始导航项。
  assert.equal('active' in items[0], false);
  assert.equal('ariaCurrent' in items[0], false);
});

test('overview 使用自身全幅容器，其余页面由 AppShell 包裹', () => {
  assert.equal(wrapsChildrenInContainer('overview'), false);
  for (const route of PRIMARY_ROUTES.filter((item) => item !== 'overview')) {
    assert.equal(wrapsChildrenInContainer(route), true, `${route} 需要统一容器`);
  }
  assert.equal(wrapsChildrenInContainer('backtest'), true);
  assert.equal(wrapsChildrenInContainer('unknown'), true);
});

test('旧版侧边栏 localStorage 键会被清理且不再写回', () => {
  const removed = [];
  clearLegacySidebarState({ removeItem: (key) => removed.push(key) });
  assert.deepEqual(removed, [LEGACY_SIDEBAR_KEY]);
  assert.equal(LEGACY_SIDEBAR_KEY, 'finhub.sidebar_collapsed.v1');
});

test('localStorage 抛错或不可用时清理静默降级', () => {
  assert.doesNotThrow(() =>
    clearLegacySidebarState({
      removeItem: () => {
        throw new Error('SecurityError');
      },
    }),
  );
  assert.doesNotThrow(() => clearLegacySidebarState(null));
  assert.doesNotThrow(() => clearLegacySidebarState({}));
});

test('滚动锚点命中 #market-overview 并使用 smooth/start', () => {
  assert.equal(MARKET_OVERVIEW_ANCHOR, 'market-overview');
  const calls = [];
  const doc = {
    getElementById: (id) => {
      assert.equal(id, '#market-overview'.slice(1));
      return { scrollIntoView: (options) => calls.push(options) };
    },
  };
  assert.equal(scrollToMarketOverview(doc), true);
  assert.deepEqual(calls, [{ behavior: 'smooth', block: 'start' }]);
});

test('锚点缺失、doc 为 null 或 getElementById 抛错时安全返回 false', () => {
  assert.equal(scrollToMarketOverview({ getElementById: () => null }), false);
  assert.equal(scrollToMarketOverview({ getElementById: () => ({}) }), false);
  assert.equal(scrollToMarketOverview(null), false);
  assert.equal(
    scrollToMarketOverview({
      getElementById: () => {
        throw new Error('boom');
      },
    }),
    false,
  );
});
