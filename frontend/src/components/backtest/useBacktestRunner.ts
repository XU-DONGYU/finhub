import { useEffect, useRef, useState } from 'react';
import { api, isAbortError } from '@/lib/api';
import { isObj } from '@/lib/format';
import { DEFAULTS } from './constants';
import {
  BacktestAsyncState,
  expectedLatestTradingDay,
  isCacheMissingError,
  matchAdaptableMinOos,
  plainCode,
  ReportState,
} from './helpers';

export interface UseBacktestRunnerOptions {
  readonly optionsCodes: Record<string, unknown>[];
  readonly heavyEnabled: boolean;
  readonly heavyNote: string;
  readonly onRefetchOptions: () => void;
  readonly onAdaptPlateauMinOos: (next: string) => void;
  readonly onAdaptOptimizeMinOos: (next: string) => void;
  readonly onResult?: (result: { kind: 'run' | 'plateau' | 'optimize'; data: Record<string, unknown> }) => void;
  readonly toast: (message: string, tone?: 'info' | 'success' | 'warn' | 'error') => void;
}

export function useBacktestRunner({
  optionsCodes,
  heavyEnabled,
  heavyNote,
  onRefetchOptions,
  onAdaptPlateauMinOos,
  onAdaptOptimizeMinOos,
  onResult,
  toast,
}: UseBacktestRunnerOptions) {
  const [runState, setRunState] = useState<BacktestAsyncState>({ loading: false, data: null, error: null, payload: null });
  const [plateauState, setPlateauState] = useState<BacktestAsyncState>({ loading: false, data: null, error: null, payload: null });
  const [optimizeState, setOptimizeState] = useState<BacktestAsyncState>({ loading: false, data: null, error: null, payload: null });
  const [runNotice, setRunNotice] = useState<string>('');
  const [plateauNotice, setPlateauNotice] = useState<string>('');
  const [optimizeNotice, setOptimizeNotice] = useState<string>('');
  const [reportState, setReportState] = useState<ReportState>({
    engine: DEFAULTS.report_engine,
    requested: DEFAULTS.report_engine,
    maxTrades: DEFAULTS.report_max_trades,
    loading: false,
    data: null,
    error: null,
  });

  const ensureInFlightRef = useRef<Map<string, Promise<Record<string, unknown> | null>>>(new Map());
  const incrementalCheckedAtRef = useRef<Map<string, number>>(new Map());
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    abortRef.current = new AbortController();
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  function findCachedCodeEntry(code: string): Record<string, unknown> | null {
    const cleanPlain = plainCode(code).toLowerCase();
    if (!cleanPlain) return null;
    return optionsCodes.find((c) => plainCode(String(c.code || '')).toLowerCase() === cleanPlain) || null;
  }

  async function ensureCodeCache(
    code: string,
    opts: { start?: string | null; incremental?: boolean; setNotice: (msg: string) => void },
  ): Promise<void> {
    const clean = String(code || '').trim();
    if (!clean) return;
    const key = `${plainCode(clean).toLowerCase()}|${opts.incremental ? 'inc' : 'full'}|${opts.start || ''}`;
    const existing = ensureInFlightRef.current.get(key);
    opts.setNotice(
      opts.incremental
        ? `检测到 ${clean} 本地 5 分钟缓存滞后于最新交易日，正在增量同步尾部数据…`
        : `本地缓存缺少 ${clean} 的 5 分钟数据，正在按需拉取近 3 年历史并写入缓存（首次约 3–10 秒）…`,
    );
    try {
      if (existing) {
        await existing;
        return;
      }
      const task = api.backtest5mEnsure(
        { code: clean, start: opts.start || null, incremental: Boolean(opts.incremental) },
        { signal: abortRef.current?.signal },
      ).then((res) => (isObj(res.data) ? (res.data as Record<string, unknown>) : null));
      ensureInFlightRef.current.set(key, task);
      try {
        const result = await task;
        if (result?.warning) {
          toast(String(result.warning), 'warn');
        } else if (result?.refreshed) {
          toast(
            opts.incremental
              ? `已增量更新 ${clean} 至 ${String(result.end || '最新交易日')}`
              : `已补齐 ${clean} 的 5 分钟缓存，正在继续执行回测`,
            'info',
          );
          onRefetchOptions();
        }
      } finally {
        if (ensureInFlightRef.current.get(key) === task) {
          ensureInFlightRef.current.delete(key);
        }
      }
    } finally {
      opts.setNotice('');
    }
  }

  async function maybeIncrementalRefresh(code: string, setNotice: (msg: string) => void): Promise<void> {
    const clean = String(code || '').trim();
    if (!clean) return;
    const entry = findCachedCodeEntry(clean);
    if (!entry) return;
    const cachedEnd = String(entry.end || '').trim();
    const targetDay = expectedLatestTradingDay();
    if (!cachedEnd || cachedEnd >= targetDay) return;
    const coolKey = `${plainCode(clean).toLowerCase()}|${targetDay}`;
    const lastChecked = incrementalCheckedAtRef.current.get(coolKey) || 0;
    if (Date.now() - lastChecked < 15 * 60 * 1000) return;
    incrementalCheckedAtRef.current.set(coolKey, Date.now());
    try {
      await ensureCodeCache(clean, { incremental: true, setNotice });
    } catch (err) {
      if (isAbortError(err)) throw err;
      // 增量同步失败自动降级继续用本地缓存，不阻断回测。
      toast(`最新增量同步暂不可用，已使用本地缓存（截至 ${cachedEnd}）继续计算`, 'warn');
    }
  }

  async function runSingle(payload: Record<string, unknown>) {
    setRunState({ loading: true, data: null, error: null, payload });
    setReportState((prev) => ({ ...prev, data: null, error: null, loading: false }));
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setRunNotice);
      let res;
      try {
        res = await api.backtest5mRun(payload, { signal: abortRef.current?.signal });
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setRunNotice,
          });
          res = await api.backtest5mRun(payload, { signal: abortRef.current?.signal });
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setRunState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'run', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setRunState({ loading: false, data: null, error, payload });
    }
  }

  async function runPlateau(payload: Record<string, unknown>) {
    if (!heavyEnabled) {
      toast(heavyNote, 'warn');
      return;
    }
    setPlateauState({ loading: true, data: null, error: null, payload });
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setPlateauNotice);
      const invokePlateau = async (reqPayload: Record<string, unknown>) => {
        try {
          return await api.backtest5mPlateau(reqPayload, { signal: abortRef.current?.signal });
        } catch (err) {
          const nextMin = matchAdaptableMinOos(err, Number(reqPayload.min_oos_days || 0));
          if (nextMin != null) {
            onAdaptPlateauMinOos(String(nextMin));
            return await api.backtest5mPlateau({ ...reqPayload, min_oos_days: nextMin }, { signal: abortRef.current?.signal });
          }
          throw err;
        }
      };
      let res;
      try {
        res = await invokePlateau(payload);
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setPlateauNotice,
          });
          res = await invokePlateau(payload);
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setPlateauState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'plateau', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setPlateauState({ loading: false, data: null, error, payload });
    }
  }

  async function runOptimize(payload: Record<string, unknown>) {
    if (!heavyEnabled) {
      toast(heavyNote, 'warn');
      return;
    }
    setOptimizeState({ loading: true, data: null, error: null, payload });
    try {
      await maybeIncrementalRefresh(String(payload.code || ''), setOptimizeNotice);
      const invokeOptimize = async (payload: Record<string, unknown>) => {
        try {
          return await api.backtest5mOptimize(payload, { signal: abortRef.current?.signal });
        } catch (err) {
          const nextMin = matchAdaptableMinOos(err, Number(payload.min_oos_days || 0));
          if (nextMin != null) {
            onAdaptOptimizeMinOos(String(nextMin));
            return await api.backtest5mOptimize({ ...payload, min_oos_days: nextMin }, { signal: abortRef.current?.signal });
          }
          throw err;
        }
      };
      let res;
      try {
        res = await invokeOptimize(payload);
      } catch (err) {
        if (!isAbortError(err) && isCacheMissingError(err)) {
          await ensureCodeCache(String(payload.code || ''), {
            start: typeof payload.start === 'string' ? payload.start : null,
            setNotice: setOptimizeNotice,
          });
          res = await invokeOptimize(payload);
        } else {
          throw err;
        }
      }
      const data = isObj(res.data) ? res.data : {};
      setOptimizeState({ loading: false, data, error: null, payload });
      onResult?.({ kind: 'optimize', data });
    } catch (error) {
      if (isAbortError(error)) return;
      setOptimizeState({ loading: false, data: null, error, payload });
    }
  }

  async function runReport() {
    if (reportState.loading) return;
    if (!runState.data || !runState.payload) {
      toast('请先运行一次单次回测，再生成报告', 'warn');
      return;
    }
    const payload = { ...runState.payload, engine: reportState.engine, title: null, max_trades: reportState.maxTrades };
    setReportState((prev) => ({ ...prev, requested: prev.engine, loading: true, error: null, data: null }));
    try {
      const res = await api.backtest5mReport(payload, { signal: abortRef.current?.signal });
      const data = isObj(res.data) ? res.data : {};
      setReportState((prev) => ({ ...prev, loading: false, data, error: null }));
      toast('绩效报告已生成，可点击「打开报告」查看', 'info');
    } catch (error) {
      if (isAbortError(error)) return;
      setReportState((prev) => ({ ...prev, loading: false, error }));
    }
  }

  return {
    runState,
    plateauState,
    optimizeState,
    runNotice,
    plateauNotice,
    optimizeNotice,
    reportState,
    setReportState,
    runSingle,
    runPlateau,
    runOptimize,
    runReport,
  };
}
