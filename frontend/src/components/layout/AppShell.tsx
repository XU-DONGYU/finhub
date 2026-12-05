import React, { useEffect, useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import {
  LayoutGrid,
  Filter,
  SlidersHorizontal,
  Radar,
  Layers,
  Database,
  BookOpen,
  PanelLeftClose,
  PanelLeftOpen,
  Sun,
  Moon,
  Search,
  Menu,
  X,
  AlertTriangle,
} from 'lucide-react';
import { useTheme } from '@/hooks/useTheme';
import { useGlobalState } from '@/hooks/useGlobalState';
import { dateFull } from '@/lib/format';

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

const SIDEBAR_KEY = 'finhub.sidebar_collapsed.v1';

function readCollapsed(): boolean {
  try {
    return localStorage.getItem(SIDEBAR_KEY) === '1';
  } catch {
    return false;
  }
}

export function AppShell({ children }: Readonly<AppShellProps>) {
  const location = useLocation();
  const navigate = useNavigate();
  const { resolvedDark, toggleTheme } = useTheme();
  const { dates, stale, service } = useGlobalState();

  const [collapsed, setCollapsed] = useState<boolean>(readCollapsed);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [quickCode, setQuickCode] = useState('');

  const activeRoute = (() => {
    const seg = location.pathname.replace(/^\/+/, '').split('/')[0].toLowerCase() || 'overview';
    return seg === 'backtest' ? 'grid' : seg;
  })();

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname, location.search]);

  const toggleCollapse = () => {
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_KEY, next ? '1' : '0');
      } catch {
        // ignore
      }
      return next;
    });
  };

  const handleQuickJump = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = quickCode.trim();
    if (!/^[A-Za-z0-9._-]{2,12}$/.test(cleaned)) return;
    setQuickCode('');
    navigate(`/grid?code=${encodeURIComponent(cleaned)}&autorun=1`);
  };

  const dotCls =
    service.tone === 'ok'
      ? 'bg-good'
      : service.tone === 'warn'
        ? 'bg-warn'
        : service.tone === 'bad'
          ? 'bg-danger'
          : 'bg-ink-3';

  const sidebarContent = (isMobile: boolean) => {
    const compact = !isMobile && collapsed;
    return (
      <div className="flex h-full flex-col justify-between">
        <div>
          <div className={`flex items-center border-b border-border h-11 px-2.5 ${compact ? 'justify-center' : 'justify-between'}`}>
            <Link
              to="/overview"
              aria-label="FinHub 总览"
              className="flex items-center gap-2 text-ink hover:no-underline min-w-0"
            >
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-[7px] bg-accent text-white">
                <svg viewBox="0 0 28 28" width="16" height="16" focusable="false" aria-hidden="true">
                  <rect x="2" y="2" width="24" height="24" rx="5" fill="none" stroke="currentColor" strokeWidth="1.8" />
                  <path d="M8 10h12M8 14h12M8 18h12M11 7v14M18 7v14" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" opacity=".9" />
                </svg>
              </span>
              {!compact && (
                <span className="min-w-0 leading-tight">
                  <span className="block truncate text-sm font-bold tracking-tight text-ink">FinHub</span>
                  <span className="block truncate text-[10px] font-medium text-ink-3">网格研究工作台</span>
                </span>
              )}
            </Link>
            {isMobile && (
              <button
                type="button"
                aria-label="关闭导航"
                onClick={() => setMobileOpen(false)}
                className="rounded-control p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <nav id="main-nav" aria-label="主导航" className="p-2 space-y-0.5">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive = activeRoute === item.key;
              return (
                <Link
                  key={item.key}
                  to={item.path}
                  data-route={item.key}
                  aria-current={isActive ? 'page' : undefined}
                  title={compact ? item.label : undefined}
                  className={`flex items-center gap-2 rounded-[7px] px-2.5 py-2 text-[13px] font-medium transition-colors hover:no-underline ${
                    compact ? 'justify-center px-0' : ''
                  } ${
                    isActive
                      ? 'bg-accent-soft text-accent font-semibold'
                      : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {!compact && <span className="truncate">{item.label}</span>}
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-border p-2 space-y-1.5">
          <div
            id="header-status"
            role="status"
            aria-live="polite"
            title={service.text}
            className={`flex items-center gap-2 rounded-[7px] bg-surface-2/70 px-2.5 py-1.5 text-[11px] text-ink-2 ${
              compact ? 'justify-center px-0' : ''
            }`}
          >
            <span id="service-dot" className={`h-2 w-2 shrink-0 rounded-full ${dotCls}`} aria-hidden="true" />
            {!compact && (
              <span id="service-text" className="truncate font-mono">
                {service.text}
              </span>
            )}
          </div>

          <div className={`flex items-center gap-1 ${compact ? 'flex-col' : 'justify-between'}`}>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={resolvedDark ? '切换为浅色主题' : '切换为深色主题'}
              title={resolvedDark ? '切换浅色模式' : '切换深色模式'}
              className={`flex items-center gap-2 rounded-[7px] px-2.5 py-1.5 text-xs text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors ${
                compact ? 'w-full justify-center px-0' : 'flex-1'
              }`}
            >
              {resolvedDark ? <Sun className="h-4 w-4 shrink-0" /> : <Moon className="h-4 w-4 shrink-0" />}
              {!compact && <span>{resolvedDark ? '浅色模式' : '深色模式'}</span>}
            </button>

            {!isMobile && (
              <button
                type="button"
                onClick={toggleCollapse}
                aria-label={collapsed ? '展开侧边栏' : '收起侧边栏'}
                title={collapsed ? '展开侧边栏' : '收起侧边栏'}
                className="flex items-center justify-center rounded-[7px] p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
              >
                {collapsed ? <PanelLeftOpen className="h-4 w-4" /> : <PanelLeftClose className="h-4 w-4" />}
              </button>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <div className="min-h-[100dvh] flex bg-canvas text-ink">
      <a
        href="#view"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[70] focus:rounded-control focus:bg-accent focus:px-3 focus:py-1.5 focus:text-xs focus:text-white"
      >
        跳到主要内容
      </a>

      {/* Desktop persistent collapsible sidebar */}
      <aside
        className={`hidden lg:block shrink-0 border-r border-border bg-surface sticky top-0 h-[100dvh] transition-[width] duration-200 ${
          collapsed ? 'w-16' : 'w-[172px]'
        }`}
      >
        {sidebarContent(false)}
      </aside>

      {/* Mobile slide-over drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex lg:hidden bg-black/40"
          onClick={(e) => {
            if (e.target === e.currentTarget) setMobileOpen(false);
          }}
        >
          <aside className="h-full w-52 border-r border-border bg-surface shadow-drawer">
            {sidebarContent(true)}
          </aside>
        </div>
      )}

      {/* Main content column */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Top compact freshness bar */}
        <header
          id="datebar"
          role="status"
          aria-live="polite"
          className="sticky top-0 z-30 flex min-h-[44px] flex-wrap items-center justify-between gap-2 border-b border-border bg-surface/95 px-4 py-1.5 backdrop-blur-sm"
        >
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="打开导航菜单"
              className="lg:hidden rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2"
            >
              <Menu className="h-4 w-4" />
            </button>

            <span className="text-ink-3" data-date="market">
              行情 <b className="font-mono text-ink font-semibold">{dates.market ? dateFull(dates.market) : '—'}</b>
            </span>
            <span className="text-ink-3" data-date="screen">
              筛选 <b className="font-mono text-ink font-semibold">{dates.screen ? dateFull(dates.screen) : '—'}</b>
            </span>
            <span className="text-ink-3" data-date="track">
              追踪 <b className="font-mono text-ink font-semibold">{dates.track ? dateFull(dates.track) : '—'}</b>
            </span>
            <span className="text-ink-3" data-date="overlap">
              重叠 <b className="font-mono text-ink font-semibold">{dates.overlap ? dateFull(dates.overlap) : '—'}</b>
            </span>

            {stale && (
              <span
                id="stale-badge"
                className="inline-flex items-center gap-1 rounded-[5px] border border-warn/30 bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn"
              >
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                存在过期数据
              </span>
            )}
          </div>

          <form onSubmit={handleQuickJump} className="flex items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" aria-hidden="true" />
              <input
                type="search"
                value={quickCode}
                onChange={(e) => setQuickCode(e.target.value)}
                maxLength={12}
                placeholder="代码跳转 (如 600000)"
                aria-label="输入标的代码快速跳转网格分析"
                className="h-7 w-44 sm:w-56 rounded-control border border-border bg-surface-2/70 pl-8 pr-2.5 font-mono text-xs text-ink placeholder:font-sans placeholder:text-ink-3 focus:border-accent focus:bg-surface focus:outline-none focus:ring-1 focus:ring-accent"
              />
            </div>
          </form>
        </header>

        <main id="view" tabIndex={-1} className="flex-1 w-full max-w-[1520px] mx-auto px-4 sm:px-6 py-5 space-y-5 outline-none">
          {children}
        </main>

        <footer className="border-t border-border bg-surface/60 px-4 sm:px-6 py-4 text-[11px] text-ink-3">
          <div className="max-w-[1520px] mx-auto flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
            <p className="leading-relaxed max-w-4xl">
              <strong className="text-ink-2">免责声明</strong>：本工具仅用于个人研究与学习。页面中的行情、指标、评分、网格参数与回测结果均由公开数据计算或由第三方接口提供，可能存在延迟、缺失或错误，不构成任何投资建议或交易依据。历史回测不代表未来收益，网格交易在单边行情中可能持续买入或提前卖光。请独立判断并注意风险。
            </p>
            <p className="font-mono shrink-0">FinHub · React + Vite + ECharts · 无外部 CDN</p>
          </div>
        </footer>
      </div>
    </div>
  );
}
