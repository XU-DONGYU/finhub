import React, { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import {
  LayoutGrid,
  ArrowLeftRight,
  Filter,
  SlidersHorizontal,
  Radar,
  Layers,
  Database,
  BookOpen,
  FlaskConical,
  ChevronDown,
  Sun,
  Moon,
  Monitor,
  Menu,
  X,
  User,
  Bell,
  KeyRound,
  LogOut,
} from 'lucide-react';
import { useTheme } from '@/hooks/useTheme';
import { useGlobalState } from '@/hooks/useGlobalState';
import { useAuth } from '@/hooks/useAuth';
import { ChangePasswordModal } from '@/components/auth/ChangePasswordModal';
import { NotifySettingsModal } from '@/components/auth/NotifySettingsModal';

export interface NavRouteItem {
  readonly key: string;
  readonly path: string;
  readonly label: string;
  readonly icon: React.ComponentType<{ className?: string }>;
}

export const PRIMARY_NAV_ITEMS: readonly NavRouteItem[] = [
  { key: 'overview', path: '/overview', label: '总览', icon: LayoutGrid },
  { key: 'screener', path: '/screener', label: '网格筛选', icon: Filter },
  { key: 'grid', path: '/grid', label: '单票网格', icon: SlidersHorizontal },
];

export const SECONDARY_NAV_ITEMS: readonly NavRouteItem[] = [
  { key: 'compare', path: '/compare', label: '区间对比', icon: ArrowLeftRight },
  { key: 'track', path: '/track', label: '国家队资金', icon: Radar },
  { key: 'juejin', path: '/juejin', label: '掘金精测', icon: FlaskConical },
  { key: 'overlap', path: '/overlap', label: 'ETF 重叠', icon: Layers },
  { key: 'wiki', path: '/wiki', label: '网格百科', icon: BookOpen },
];

export const OPS_NAV_ITEM: NavRouteItem = {
  key: 'ops',
  path: '/ops',
  label: '数据与任务',
  icon: Database,
};

export const NAV_ITEMS: readonly NavRouteItem[] = [
  ...PRIMARY_NAV_ITEMS,
  ...SECONDARY_NAV_ITEMS,
  OPS_NAV_ITEM,
];

export interface AppShellProps {
  readonly children: React.ReactNode;
}

export function AppShell({ children }: Readonly<AppShellProps>) {
  const location = useLocation();
  const { mode, resolvedDark, setMode, toggleTheme } = useTheme();
  const { service } = useGlobalState();
  const { authEnabled, user, isRoot, logout } = useAuth();

  const [mobileOpen, setMobileOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [notifyOpen, setNotifyOpen] = useState(false);
  const [changePwdOpen, setChangePwdOpen] = useState(false);
  const moreRef = useRef<HTMLDivElement | null>(null);
  const userMenuRef = useRef<HTMLDivElement | null>(null);

  const activeRoute = (() => {
    const seg = location.pathname.replace(/^\/+/, '').split('/')[0].toLowerCase() || 'home';
    return seg === 'backtest' ? 'grid' : seg;
  })();

  const isSecondaryActive = SECONDARY_NAV_ITEMS.some((item) => item.key === activeRoute);

  useEffect(() => {
    setMobileOpen(false);
    setMoreOpen(false);
    setUserMenuOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!moreOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (moreRef.current && !moreRef.current.contains(e.target as Node)) {
        setMoreOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMoreOpen(false);
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [moreOpen]);

  useEffect(() => {
    if (!userMenuOpen) return;
    const onDocClick = (e: MouseEvent) => {
      if (userMenuRef.current && !userMenuRef.current.contains(e.target as Node)) {
        setUserMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setUserMenuOpen(false);
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onKey);
    };
  }, [userMenuOpen]);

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
        <div className="max-w-[1520px] mx-auto h-full px-3 sm:px-6 flex items-center justify-between gap-2 sm:gap-4">
          {/* Left: Domain wordmark as Home button */}
          <div className="flex items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              aria-label="打开导航菜单"
              className="lg:hidden rounded-control border border-border p-1.5 text-ink-2 hover:bg-surface-2 hover:text-ink"
            >
              <Menu className="h-4 w-4" />
            </button>
            <Link
              to="/"
              aria-label="reversion 主页"
              className="inline-flex items-center gap-2 text-[17px] font-bold tracking-tight text-ink hover:opacity-80 hover:no-underline transition-opacity"
            >
              <span>reversion</span>
            </Link>
          </div>

          {/* Center: Clean 3-tab primary navigation + "更多" dropdown */}
          <nav
            id="main-nav"
            aria-label="主导航"
            className="hidden lg:flex items-center gap-5 xl:gap-7 h-full whitespace-nowrap"
          >
            {PRIMARY_NAV_ITEMS.map((item) => {
              const isActive = activeRoute === item.key;
              return (
                <Link
                  key={item.key}
                  to={item.path}
                  data-route={item.key}
                  aria-current={isActive ? 'page' : undefined}
                  className={`h-full inline-flex items-center border-b-2 text-[13px] transition-colors hover:no-underline ${
                    isActive
                      ? 'border-ink text-ink font-semibold'
                      : 'border-transparent text-ink-3 hover:text-ink font-medium'
                  }`}
                >
                  {item.label}
                </Link>
              );
            })}

            <div ref={moreRef} className="relative h-full flex items-center">
              <button
                type="button"
                aria-haspopup="menu"
                aria-expanded={moreOpen}
                onClick={() => setMoreOpen((v) => !v)}
                className={`h-full inline-flex items-center gap-1 border-b-2 text-[13px] transition-colors ${
                  isSecondaryActive
                    ? 'border-ink text-ink font-semibold'
                    : 'border-transparent text-ink-3 hover:text-ink font-medium'
                }`}
              >
                <span>更多</span>
                <ChevronDown className={`h-3.5 w-3.5 transition-transform ${moreOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
              </button>
              {moreOpen && (
                <div
                  role="menu"
                  aria-label="更多工具"
                  className="absolute left-0 top-[calc(100%-2px)] z-50 w-44 rounded-card border border-border-strong bg-surface p-1.5 shadow-drawer"
                >
                  {SECONDARY_NAV_ITEMS.map((item) => {
                    const Icon = item.icon;
                    const isActive = activeRoute === item.key;
                    return (
                      <Link
                        key={item.key}
                        to={item.path}
                        role="menuitem"
                        data-route={item.key}
                        aria-current={isActive ? 'page' : undefined}
                        onClick={() => setMoreOpen(false)}
                        className={`flex items-center gap-2 rounded-[6px] px-2.5 py-2 text-xs font-medium transition-colors hover:no-underline ${
                          isActive
                            ? 'bg-accent-soft text-accent font-semibold'
                            : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                        <span>{item.label}</span>
                      </Link>
                    );
                  })}
                </div>
              )}
            </div>
          </nav>

          {/* Right: Health dot, ops icon, theme toggle, and primary CTA pill */}
          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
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

            {isRoot && (
              <Link
                to={OPS_NAV_ITEM.path}
                data-route={OPS_NAV_ITEM.key}
                aria-label={OPS_NAV_ITEM.label}
                title={OPS_NAV_ITEM.label}
                aria-current={activeRoute === OPS_NAV_ITEM.key ? 'page' : undefined}
                className={`inline-flex h-8 w-8 items-center justify-center rounded-full border transition-colors hover:no-underline ${
                  activeRoute === OPS_NAV_ITEM.key
                    ? 'border-accent bg-accent-soft text-accent'
                    : 'border-border bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink'
                }`}
              >
                <Database className="h-4 w-4" aria-hidden="true" />
              </Link>
            )}

            <button
              id="theme-toggle"
              type="button"
              onClick={toggleTheme}
              aria-pressed={resolvedDark}
              aria-label={resolvedDark ? '切换为浅色主题' : '切换为深色主题'}
              title={resolvedDark ? '切换浅色模式' : '切换深色模式'}
              className="inline-flex h-9 w-9 sm:h-8 sm:w-8 touch-manipulation cursor-pointer select-none items-center justify-center rounded-full border border-border bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
            >
              {resolvedDark ? (
                <Sun className="h-4 w-4 pointer-events-none" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4 pointer-events-none" aria-hidden="true" />
              )}
            </button>

            {authEnabled && user && (
              <div ref={userMenuRef} className="relative hidden sm:block">
                <button
                  type="button"
                  aria-haspopup="menu"
                  aria-expanded={userMenuOpen}
                  aria-label="账户菜单"
                  onClick={() => setUserMenuOpen((v) => !v)}
                  className="inline-flex h-8 items-center gap-1.5 rounded-full border border-border bg-surface px-2.5 text-xs text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
                >
                  <User className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                  <span className="max-w-[96px] truncate font-mono font-medium text-ink">{user.username}</span>
                  {user.role === 'root' && (
                    <span className="rounded bg-accent-soft px-1 py-0.5 text-[10px] font-semibold leading-none text-accent">
                      root
                    </span>
                  )}
                  <ChevronDown className={`h-3 w-3 transition-transform ${userMenuOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
                </button>
                {userMenuOpen && (
                  <div
                    role="menu"
                    aria-label="账户操作"
                    className="absolute right-0 top-[calc(100%+6px)] z-50 w-44 rounded-card border border-border-strong bg-surface p-1.5 shadow-drawer"
                  >
                    <div className="border-b border-border px-2.5 py-1.5 mb-1">
                      <div className="truncate text-xs font-semibold text-ink">{user.display_name || user.username}</div>
                      <div className="truncate font-mono text-[10px] text-ink-3">{user.username} · {user.role === 'root' ? '管理员' : '普通用户'}</div>
                    </div>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setNotifyOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-xs font-medium text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
                    >
                      <Bell className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>通知设置</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setUserMenuOpen(false);
                        setChangePwdOpen(true);
                      }}
                      className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-xs font-medium text-ink-2 hover:bg-surface-2 hover:text-ink transition-colors"
                    >
                      <KeyRound className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>修改密码</span>
                    </button>
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setUserMenuOpen(false);
                        logout();
                      }}
                      className="flex w-full items-center gap-2 rounded-[6px] px-2.5 py-2 text-left text-xs font-medium text-danger hover:bg-danger-soft transition-colors"
                    >
                      <LogOut className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                      <span>退出登录</span>
                    </button>
                  </div>
                )}
              </div>
            )}

            <Link
              to="/grid"
              className="inline-flex items-center whitespace-nowrap rounded-full bg-ink px-3 sm:px-4 py-1.5 text-xs font-semibold text-surface hover:opacity-90 active:translate-y-px transition-all hover:no-underline"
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
          <aside className="h-full w-60 border-r border-border bg-surface shadow-drawer flex flex-col justify-between">
            <div>
              <div className="flex items-center justify-between h-14 px-4 border-b border-border">
                <Link
                  to="/"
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
              <nav aria-label="移动端导航" className="p-2.5 space-y-1">
                {PRIMARY_NAV_ITEMS.map((item) => {
                  const Icon = item.icon;
                  const isActive = activeRoute === item.key;
                  return (
                    <Link
                      key={item.key}
                      to={item.path}
                      className={`flex items-center gap-2.5 rounded-[7px] px-3 py-2 text-[13px] font-medium transition-colors hover:no-underline ${
                        isActive
                          ? 'bg-accent-soft text-accent font-semibold'
                          : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      <span>{item.label}</span>
                    </Link>
                  );
                })}
                <div className="pt-2 pb-1 px-3 text-[10px] font-semibold uppercase tracking-wider text-ink-3 border-t border-border/60">
                  更多工具
                </div>
                {(isRoot ? [...SECONDARY_NAV_ITEMS, OPS_NAV_ITEM] : SECONDARY_NAV_ITEMS).map((item) => {
                  const Icon = item.icon;
                  const isActive = activeRoute === item.key;
                  return (
                    <Link
                      key={item.key}
                      to={item.path}
                      className={`flex items-center gap-2.5 rounded-[7px] px-3 py-2 text-[13px] font-medium transition-colors hover:no-underline ${
                        isActive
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
            <div className="border-t border-border">
              <div className="p-3 space-y-2">
                <div className="flex items-center justify-between text-[11px] font-medium text-ink-3">
                  <span>外观主题</span>
                  <span>{resolvedDark ? '当前：深色' : '当前：浅色'}</span>
                </div>
                <div role="group" aria-label="外观主题" className="grid grid-cols-3 gap-1">
                  {(
                    [
                      { key: 'system', label: '跟随系统', icon: Monitor },
                      { key: 'light', label: '浅色', icon: Sun },
                      { key: 'dark', label: '深色', icon: Moon },
                    ] as const
                  ).map((opt) => {
                    const Icon = opt.icon;
                    const active = mode === opt.key;
                    return (
                      <button
                        key={opt.key}
                        type="button"
                        onClick={() => setMode(opt.key)}
                        aria-pressed={active}
                        className={`flex flex-col items-center justify-center gap-1 rounded-[6px] border px-1.5 py-2 text-[11px] touch-manipulation cursor-pointer select-none transition-colors ${
                          active
                            ? 'bg-accent-soft text-accent border-accent/40 font-semibold'
                            : 'border-border bg-surface text-ink-2 hover:bg-surface-2 hover:text-ink font-medium'
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5 pointer-events-none" aria-hidden="true" />
                        <span>{opt.label}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
              {authEnabled && user && (
                <div className="border-t border-border p-3 space-y-2">
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="inline-flex items-center gap-1.5 font-mono font-semibold text-ink truncate">
                      <User className="h-3.5 w-3.5 shrink-0 text-ink-3" aria-hidden="true" />
                      {user.username}
                    </span>
                    {user.role === 'root' && (
                      <span className="rounded bg-accent-soft px-1.5 py-0.5 text-[10px] font-semibold text-accent">
                        root
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setMobileOpen(false);
                      setNotifyOpen(true);
                    }}
                    className="inline-flex w-full items-center justify-center gap-1.5 rounded-[6px] border border-border bg-surface px-2 py-1.5 text-[11px] font-medium text-ink-2 hover:bg-surface-2 hover:text-ink"
                  >
                    <Bell className="h-3 w-3" aria-hidden="true" />
                    通知设置
                  </button>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      onClick={() => {
                        setMobileOpen(false);
                        setChangePwdOpen(true);
                      }}
                      className="inline-flex items-center justify-center gap-1 rounded-[6px] border border-border bg-surface px-2 py-1.5 text-[11px] font-medium text-ink-2 hover:bg-surface-2 hover:text-ink"
                    >
                      <KeyRound className="h-3 w-3" aria-hidden="true" />
                      修改密码
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setMobileOpen(false);
                        logout();
                      }}
                      className="inline-flex items-center justify-center gap-1 rounded-[6px] border border-danger/30 bg-surface px-2 py-1.5 text-[11px] font-medium text-danger hover:bg-danger-soft"
                    >
                      <LogOut className="h-3 w-3" aria-hidden="true" />
                      退出登录
                    </button>
                  </div>
                </div>
              )}
              <div className="border-t border-border px-3 py-2.5 text-[11px] text-ink-3 font-mono">
                {service.text}
              </div>
            </div>
          </aside>
        </div>
      )}

      <NotifySettingsModal open={notifyOpen} onClose={() => setNotifyOpen(false)} />
      <ChangePasswordModal open={changePwdOpen} onClose={() => setChangePwdOpen(false)} />

      {/* Main content area */}
      <main id="view" tabIndex={-1} className="flex-1 w-full pt-14 outline-none">
        {activeRoute === 'home' ? (
          children
        ) : (
          <div className="max-w-[1520px] mx-auto px-4 sm:px-6 py-5 space-y-5">
            {children}
          </div>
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
