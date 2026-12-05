import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import { api } from '@/lib/api';

export interface GlobalDates {
  readonly market: string | null;
  readonly screen: string | null;
  readonly track: string | null;
  readonly overlap: string | null;
}

export interface ServiceHealth {
  readonly tone: 'idle' | 'ok' | 'warn' | 'bad';
  readonly text: string;
}

interface GlobalStateContextValue {
  readonly dates: GlobalDates;
  readonly stale: boolean;
  readonly service: ServiceHealth;
  readonly setGlobalDates: (next: Partial<GlobalDates>) => void;
  readonly setStaleFlag: (flag: boolean) => void;
}

const GlobalStateContext = createContext<GlobalStateContextValue>({
  dates: { market: null, screen: null, track: null, overlap: null },
  stale: false,
  service: { tone: 'idle', text: '检查服务…' },
  setGlobalDates: () => {},
  setStaleFlag: () => {},
});

export interface GlobalStateProviderProps {
  readonly children: React.ReactNode;
}

export function GlobalStateProvider({ children }: Readonly<GlobalStateProviderProps>) {
  const [dates, setDates] = useState<GlobalDates>({
    market: null,
    screen: null,
    track: null,
    overlap: null,
  });
  const [stale, setStale] = useState(false);
  const [service, setService] = useState<ServiceHealth>({ tone: 'idle', text: '检查服务…' });

  const setGlobalDates = useCallback((next: Partial<GlobalDates>) => {
    setDates((prev) => ({
      market: next.market ?? prev.market,
      screen: next.screen ?? prev.screen,
      track: next.track ?? prev.track,
      overlap: next.overlap ?? prev.overlap,
    }));
  }, []);

  const setStaleFlag = useCallback((flag: boolean) => {
    setStale(Boolean(flag));
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function checkHealth() {
      try {
        const { data } = await api.health({ timeoutMs: 6000 });
        if (cancelled) return;
        const health = data && typeof data === 'object' ? (data as Record<string, unknown>) : {};
        const degraded = health.status === 'degraded' || health.db === false;
        const ver = health.version ? ` · v${String(health.version)}` : '';
        setService({
          tone: degraded ? 'warn' : 'ok',
          text: (degraded ? '服务降级' : '服务正常') + ver,
        });
      } catch {
        if (!cancelled) setService({ tone: 'bad', text: '服务不可达' });
      }
    }

    checkHealth();

    return () => {
      cancelled = true;
    };
  }, []);

  const value = useMemo(
    () => ({ dates, stale, service, setGlobalDates, setStaleFlag }),
    [dates, stale, service, setGlobalDates, setStaleFlag],
  );

  return <GlobalStateContext.Provider value={value}>{children}</GlobalStateContext.Provider>;
}

export function useGlobalState(): GlobalStateContextValue {
  return useContext(GlobalStateContext);
}
