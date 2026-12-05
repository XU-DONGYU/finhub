import React, { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  LayoutGrid,
  Filter,
  SlidersHorizontal,
  Radar,
  Layers,
  Database,
  BookOpen,
  Sun,
  Moon,
  Menu,
  X,
} from 'lucide-react';
import { useTheme } from '@/hooks/useTheme';
import { useGlobalState } from '@/hooks/useGlobalState';
import {
  buildNavState,
  clearLegacySidebarState,
  wrapsChildrenInContainer,
} from '@/components/layout/appShellModel.js';

export interface NavRouteItem {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly icon: React.ComponentType<{ className?: string }>;
}

export const NAV_ITEMS: readonly NavRouteItem[] = [
  { key: 'overview', path: '/overview', label: '总览', icon: LayoutGrid },
  { key: 'screener', path: '/screener', label: '网格筛选', icon: Filter },
  { key: 'grid', path: '/grid', label: '网格分析', icon: SlidersHorizontal },
  { key: 'track', path: '/track', label: '主力追踪', icon: Radar },
  { key: 'overlap', path: '/overlap', label: 'ETF 重叠', icon: Layers },
  { key: 'ops', path: '/ops', label: '数据与任务', icon: Database },
  { key: 'wiki', path: '/wiki', label: '网格百科', icon: BookOpen },
];

export interface AppShellProps {
  readonly children: React.ReactNode;
}

export function AppShell({ children }: Readonly<AppShellProps>) {
  const location = useLocation();
  const { resolvedDark, toggleTheme } = useTheme();
  const { service } = useGlobalState();

  const [mobileOpen, setMobileOpen] = useState(false);

  const navState = buildNavState(location.pathname, NAV_ITEMS);
  const activeRoute = navState.find((item) => item.active)?.key ?? 'overview';

  // 旧版侧边栏折叠键已废弃：清掉残留值，避免 localStorage 里长期留下过时 UI 状态。
  useEffect(() => {
    clearLegacySidebarState();
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, location.search]);

  // 移动端抽屉支持 Esc 关闭，键盘用户不必精确点到遮罩或关闭按钮。
  useEffect(() => {
    if (!mobileOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setMobileOpen(false);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [mobileOpen]);

  const dotCls =
    service.tone === 'ok'
      ? 'bg-good'
      : service.tone === 'warn'
        ? 'bg-warn'
        : service.tone === 'bad'
          ? 'bg-danger'
          : 'bg-ink-3';

  return (
    <div className="min-h-[100dvh] flex flex-col bg-canvas text-ink">
      <a
        href="#view"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[70] focus:rounded-control focus:bg-accent focus:px-3 focus:py-1.5 focus:text-xs focus:text-white"
      >
        跳到主要内容
      </a>

      {/* Fixed minimalist single-row top navigation bar */}
      <header className="fixed top-0 left-0 right-0 z-40 h-14 border-b border-border bg-surface/95 backdrop-blur-sm">
        <div className="max-w-[1520px] mx-auto h-full px-4 sm:px-6 flex items-center justify-between gap-4">
          {/* Left: Domain wordmark as Home button */}
          <div className="flex items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="打开导航菜单"
              aria-expanded={mobileOpen}
              aria-controls="mobile-nav"
              className="lg:hidden rounded-control border border-border p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
            >
              <Menu className="h-4 w-4" />
            </button>
            <Link
              to="/overview"
              aria-label="reversion 首页"
              className="inline-flex items-center gap-2 text-[17px] font-bold tracking-tight text-ink hover:opacity-80 hover:no-underline transition-opacity"
            >
              <span>reversion</span>
            </Link>
          </div>

          {/* Center: Clean horizontal text navigation with active underline */}
          <nav
            id="main-nav"
            aria-label="主导航"
            className="hidden lg:flex items-center gap-7 h-full"
          >
            {navState.map((item) => {
              return (
                <Link
                  key={item.key}
                  to={item.path}
                  data-route={item.key}
                  aria-current={item.ariaCurrent}
                  className={`h-full inline-flex items-center border-b-2 text-[13px] transition-colors hover:no-underline ${
                    item.active
                      ? 'border-ink text-ink font-semibold'
                      : 'border-transparent text-ink-3 hover:text-ink font-medium'
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}
          </nav>

          {/* Right: Health dot, theme toggle, and primary CTA pill */}
          <div className="flex items-center gap-2.5 shrink-0">
            <div
              id="header-status"
              role="status"
              aria-live="polite"
              title={service.text}
              className="hidden sm:inline-flex items-center gap-1.5 rounded-full border border-border bg-surface-2/60 px-2.5 py-1 text-[11px] text-ink-2"
            >
              <span id="service-dot" className={`h-2 w-2 shrink-0 rounded-full ${dotCls}`} aria-hidden="true" />
              <span id="service-text" className="font-mono max-w-[110px] truncate">
                {service.text}
              </span>
            </div>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={resolvedDark ? '切换为浅色主题' : '切换为深色主题'}
              title={resolvedDark ? '切换浅色模式' : '切换深色模式'}
              className="inline-flex h-8 w-8 items-center justify-center rounded-full border border-border bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
            >
              {resolvedDark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>

            <Link
              to="/grid"
              className="inline-flex items-center rounded-full bg-ink px-4 py-1.5 text-xs font-semibold text-surface hover:opacity-90 active:translate-y-px transition-all hover:no-underline"
            >
              开始分析
            </Link>
          </div>
        </div>
      </header>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex lg:hidden bg-black/40"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMobileOpen(false);
          }}
        >
          <aside
            role="dialog"
            aria-modal="true"
            aria-label="导航菜单"
            className="h-full w-60 border-r border-border bg-surface shadow-drawer flex flex-col justify-between"
          >
            <div>
              <div className="flex items-center justify-between h-14 px-4 border-b border-border">
                <Link
                  to="/overview"
                  onClick={() => setMobileOpen(false)}
                  className="text-base font-bold tracking-tight text-ink hover:no-underline"
                >
                  reversion
                </Link>
                <button
                  type="button"
                  aria-label="关闭导航"
                  onClick={() => setMobileOpen(false)}
                  className="rounded-control p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <nav id="mobile-nav" aria-label="移动端导航" className="p-2.5 space-y-1">
                {navState.map((item) => {
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.key}
                      to={item.path}
                      aria-current={item.ariaCurrent}
                      className={`flex items-center gap-2.5 rounded-[7px] px-3 py-2 text-[13px] font-medium transition-colors hover:no-underline ${
                        item.active
                          ? 'bg-accent-soft text-accent font-semibold'
                          : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
              </nav>
            </div>
            <div className="border-t border-border p-3 text-[11px] text-ink-3 font-mono">
              {service.text}
            </div>
          </aside>
        </div>
      )}

      {/* Main content area */}
      <main id="view" tabIndex={-1} className="flex-1 w-full pt-14 outline-none">
        {wrapsChildrenInContainer(activeRoute) ? (
          <div className="max-w-[1520px] mx-auto px-4 sm:px-6 py-5 space-y-5">
            {children}
          </div>
        ) : (
          children
        )}
      </main>

      <footer className="border-t border-border bg-surface/60 px-4 sm:px-6 py-4 text-[11px] text-ink-3">
        <div className="max-w-[1520px] mx-auto flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
          <p className="leading-relaxed max-w-4xl">
            <strong className="text-ink-2">免责声明</strong>：本工具仅用于个人研究与学习。页面中的行情、指标、评分、网格参数与回测结果均由公开数据计算或由第三方接口提供，可能存在延迟、缺失或错误，不构成任何投资建议或交易依据。历史回测不代表未来收益，网格交易在单边行情中可能持续买入或提前卖光。请独立判断并注意风险。
          </p>
          <p className="font-mono shrink-0">reversion · FinHub · React + Vite + ECharts · 无外部 CDN</p>
        </div>
      </footer>
    </div>
  );
}
