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

    async function seedDates() {
      const filled = { market: false, screen: false, track: false, overlap: false };
      const screenTask = api
        .screenerAssets({ timeoutMs: 15000 })
        .then(({ data }) => {
          if (!cancelled && data && data.as_of) {
            setGlobalDates({ screen: String(data.as_of) });
            filled.screen = true;
          }
        })
        .catch(() => {});

      const overviewTask = api
        .overview({ timeoutMs: 12000 })
        .then(({ data }) => {
          if (cancelled || !data || typeof data !== 'object') return;
          const m = (data.market && typeof data.market === 'object' ? data.market : {}) as Record<string, unknown>;
          const sc = (data.screener && typeof data.screener === 'object' ? data.screener : {}) as Record<string, unknown>;
          const tr = (data.track && typeof data.track === 'object' ? data.track : {}) as Record<string, unknown>;
          const ov = (data.overlap && typeof data.overlap === 'object' ? data.overlap : {}) as Record<string, unknown>;
          const next: Partial<GlobalDates> = {
            market: (m.as_of || m.date || m.trade_date || null) as string | null,
            screen: (sc.as_of || sc.date || null) as string | null,
            track: (tr.flow_date || tr.date || tr.trade_date || null) as string | null,
            overlap: (ov.weight_date || ov.date || ov.as_of || null) as string | null,
          };
          setGlobalDates(next);
          if (next.market) filled.market = true;
          if (next.screen) filled.screen = true;
          if (next.track) filled.track = true;
          if (next.overlap) filled.overlap = true;
          if (Array.isArray(data.sources)) {
            setStale(data.sources.some((s: unknown) => !!s && typeof s === 'object' && !!(s as { stale?: boolean }).stale));
          }
        })
        .catch(() => {});

      await Promise.allSettled([screenTask, overviewTask]);
      if (cancelled) return;
      const pending: Promise<void>[] = [];
      if (!filled.screen) {
        pending.push(
          api
            .screenerAssets({ timeoutMs: 15000 })
            .then(({ data }) => {
              if (!cancelled && data && data.as_of) setGlobalDates({ screen: String(data.as_of) });
            })
            .catch(() => {}),
        );
      }
      if (!filled.overlap) {
        pending.push(
          api
            .overlapIndices({ timeoutMs: 15000 })
            .then(({ data }) => {
              if (!cancelled && data && data.weight_date) setGlobalDates({ overlap: String(data.weight_date) });
            })
            .catch(() => {}),
        );
      }
      if (!filled.track) {
        pending.push(
          api
            .etfFlow({}, { timeoutMs: 20000 })
            .then(({ data }) => {
              if (!cancelled && data && data.date) setGlobalDates({ track: String(data.date) });
            })
            .catch(() => {}),
        );
      }
      if (pending.length) await Promise.allSettled(pending);
    }

    checkHealth();
    seedDates();

    return () => {
      cancelled = true;
    };
  }, [setGlobalDates]);

  const value = useMemo(
    () => ({ dates, stale, service, setGlobalDates, setStaleFlag }),
    [dates, stale, service, setGlobalDates, setStaleFlag],
  );

  return <GlobalStateContext.Provider value={value}>{children}</GlobalStateContext.Provider>;
}

export function useGlobalState(): GlobalStateContextValue {
  return useContext(GlobalStateContext);
}
