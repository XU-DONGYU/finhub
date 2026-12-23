import { useEffect } from 'react';
import { HashRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ThemeProvider } from '@/hooks/useTheme';
import { GlobalStateProvider } from '@/hooks/useGlobalState';
import { ToastProvider } from '@/components/ToastProvider';
import { AppShell } from '@/components/layout/AppShell';
import { HomePage } from '@/pages/HomePage';
import { OverviewPage } from '@/pages/OverviewPage';
import { ComparePage } from '@/pages/ComparePage';
import { ScreenerPage } from '@/pages/ScreenerPage';
import { GridPage } from '@/pages/GridPage';
import { TrackPage } from '@/pages/TrackPage';
import { OverlapPage } from '@/pages/OverlapPage';
import { OpsPage } from '@/pages/OpsPage';
import { WikiPage } from '@/pages/WikiPage';
import { JuejinPage } from '@/pages/JuejinPage';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
      refetchOnWindowFocus: false,
    },
  },
});

const ROUTE_TITLES: Record<string, string> = {
  home: '主页',
  overview: '总览',
  compare: '区间对比',
  screener: '网格筛选',
  grid: '单票网格',
  backtest: '网格分析 · 5 分钟回测',
  track: '国家队资金',
  overlap: 'ETF 重叠分析',
  juejin: '掘金精测',
  ops: '数据与任务',
  wiki: '网格百科',
};

function TitleSync() {
  const location = useLocation();

  useEffect(() => {
    const seg = location.pathname.replace(/^\/+/, '').split('/')[0].toLowerCase() || 'home';
    const label = ROUTE_TITLES[seg] || ROUTE_TITLES.home;
    document.title = seg === 'home' ? 'reversion · FinHub' : `reversion · ${label}`;
  }, [location.pathname]);

  return null;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <GlobalStateProvider>
          <ToastProvider>
            <HashRouter>
              <TitleSync />
              <AppShell>
                <Routes>
                  <Route path="/" element={<HomePage />} />
                  <Route path="/overview" element={<OverviewPage />} />
                  <Route path="/compare" element={<ComparePage />} />
                  <Route path="/screener" element={<ScreenerPage />} />
                  <Route path="/grid" element={<GridPage />} />
                  <Route path="/backtest" element={<GridPage defaultMode="5m" />} />
                  <Route path="/track" element={<TrackPage />} />
                  <Route path="/overlap" element={<OverlapPage />} />
                  <Route path="/juejin" element={<JuejinPage />} />
                  <Route path="/ops" element={<OpsPage />} />
                  <Route path="/wiki" element={<WikiPage />} />
                  <Route path="*" element={<Navigate to="/overview" replace />} />
                </Routes>
              </AppShell>
            </HashRouter>
          </ToastProvider>
        </GlobalStateProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

export default App;
