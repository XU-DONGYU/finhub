"""筛选指标：年化波动/ATR/ADF/Hurst/半衰期/ADX/分位通道/斜率/涨跌停占比。

numpy 纯实现，不依赖 pandas/statsmodels；所有函数为纯函数。
口径必须与旧 grid-screener/app/indicators.py 一致（含 Hurst 随机游走校正）。

实现口径严格对照《网格标的筛选指南》§2：
  2.1.1 Wilder 平滑  2.1 波动性  2.2 均值回归 2.3 区间稳定性 2.4 流动性
"""
from __future__ import annotations

import math
from bisect import bisect_right
from functools import lru_cache
from typing import Any, Sequence

import numpy as np

from . import screen_config as config

try:
    from . import _stats_c
except ImportError:
    _stats_c = None  # type: ignore[assignment]


# ------------------------------------------------------------------ 基础工具
def wilder(values: np.ndarray, n: int) -> np.ndarray:
    """Wilder 平滑（一阶指数平滑，α=1/n；用前 n 项简单平均作种子）。

    对应文档 2.1.1：S_t = S_{t-1} + (X_t - S_{t-1})/n
    前面不足 n 项的位置返回 nan。
    """
    values = np.asarray(values, dtype=float)
    if _stats_c is not None and values.ndim == 1 and n > 0:
        raw = _stats_c.wilder_c(np.ascontiguousarray(values, dtype=float), int(n))
        if raw is not None:
            return np.frombuffer(raw, dtype=np.float64).copy()
    out = np.full(values.shape, np.nan, dtype=float)
    if values.size == 0:
        return out
    if values.size < n:
        return out
    seed = float(np.nanmean(values[:n]))
    out[n - 1] = seed
    for i in range(n, values.size):
        prev = out[i - 1]
        x = values[i]
        if math.isnan(x):
            out[i] = prev
        else:
            out[i] = prev + (x - prev) / n
    return out


def _safe_log(x: np.ndarray) -> np.ndarray:
    return np.log(np.where(x > 0, x, np.nan))


def _last_valid(values: np.ndarray) -> float | None:
    finite = values[np.isfinite(values)]
    return float(finite[-1]) if finite.size else None


# ------------------------------------------------------------------ 2.1 波动性
def annualized_vol(close: np.ndarray, window: int = config.VOL_WINDOW) -> float | None:
    close = np.asarray(close, dtype=float)
    seg = close[-(window + 1):]
    if seg.size < 30:
        return None
    logret = np.diff(_safe_log(seg))
    logret = logret[np.isfinite(logret)]
    if logret.size < 20:
        return None
    return float(np.std(logret, ddof=1) * math.sqrt(config.A_SHARE_YEAR_DAYS))


def atr_series(high: np.ndarray, low: np.ndarray, close: np.ndarray,
               n: int = config.ATR_WINDOW) -> np.ndarray:
    high = np.asarray(high, dtype=float)
    low = np.asarray(low, dtype=float)
    close = np.asarray(close, dtype=float)
    prev_close = np.concatenate(([np.nan], close[:-1]))
    tr = np.stack([
        high - low,
        np.abs(high - prev_close),
        np.abs(low - prev_close),
    ])
    tr = np.nanmax(tr, axis=0)
    tr[0] = high[0] - low[0]
    return wilder(tr, n)


def avg_amplitude(high: np.ndarray, low: np.ndarray, close: np.ndarray,
                  window: int = config.AMP_WINDOW) -> float | None:
    high = np.asarray(high, dtype=float)
    low = np.asarray(low, dtype=float)
    close = np.asarray(close, dtype=float)
    if close.size < window + 1:
        return None
    prev_close = close[:-1]
    amp = (high[1:] - low[1:]) / np.where(prev_close > 0, prev_close, np.nan)
    amp = amp[np.isfinite(amp)][-window:]
    return float(np.mean(amp)) if amp.size else None


# ------------------------------------------------------------------ 2.2 均值回归
_ADF_P_ANCHORS = (
    (-4.50, 0.0001), (-3.43, 0.01), (-2.86, 0.05), (-2.57, 0.10),
    (-2.20, 0.20), (-1.75, 0.35), (-1.35, 0.50), (-0.90, 0.65),
    (-0.45, 0.80), (0.00, 0.90), (0.60, 0.96), (1.20, 0.99), (2.50, 0.999),
)


def adf_pvalue(tau: float) -> float:
    """把 ADF 的 τ 统计量近似映射为 p 值。

    说明：真正按 MacKinnon 响应面算 p 需要查表，本程序用「常数项、大样本」
    的常用临界值做分段线性插值（τ=-3.43→1%、-2.86→5%、-2.57→10%），
    足够用于筛选用途；结果在页面标注为「近似 p 值」。
    """
    if tau is None or not np.isfinite(tau):
        return 1.0
    xs = np.array([a for a, _ in _ADF_P_ANCHORS])
    ys = np.array([b for _, b in _ADF_P_ANCHORS])
    return float(np.interp(tau, xs, ys, left=ys[0], right=ys[-1]))


def _ols(y: np.ndarray, X: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """最小二乘：返回 beta、标准误、残差平方和。"""
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(X.shape[0] - X.shape[1], 1)
    sigma2 = float(resid @ resid) / dof
    try:
        cov = sigma2 * np.linalg.inv(X.T @ X)
        se = np.sqrt(np.maximum(np.diag(cov), 0.0))
    except np.linalg.LinAlgError:
        se = np.full(beta.shape, np.nan)
    return beta, se, float(resid @ resid)


def adf_tau(series: np.ndarray, maxlag: int = config.ADF_MAX_LAG) -> tuple[float, int]:
    """增广迪基-福勒检验的 τ 统计量（带常数、按 AIC 选滞后阶数）。

    回归：Δy_t = a + b·y_{t-1} + Σ c_i·Δy_{t-i} + ε，τ = b / se(b)。
    """
    y = np.asarray(series, dtype=float)
    y = y[np.isfinite(y)]
    if y.size < 60:
        return float("nan"), 0
    if _stats_c is not None:
        res = _stats_c.adf_tau_c(np.ascontiguousarray(y, dtype=float), int(maxlag))
        if res is not None:
            return float(res[0]), int(res[1])
    dy = np.diff(y)
    best: tuple[float, int, float] | None = None
    for lag in range(0, maxlag + 1):
        rows = y.size - lag - 1
        if rows < 30:
            continue
        # 自变量矩阵：常数、y_{t-1}、Δy_{t-1..t-lag}
        start = lag + 1
        Y = dy[lag:]
        cols = [np.ones(Y.size), y[start - 1: y.size - 1]]
        for j in range(1, lag + 1):
            cols.append(dy[lag - j: dy.size - j])
        X = np.column_stack(cols)
        beta, se, rss = _ols(Y, X)
        n_obs = Y.size
        aic = n_obs * math.log(max(rss / n_obs, 1e-12)) + 2 * X.shape[1]
        tau = float(beta[1] / se[1]) if se[1] and np.isfinite(se[1]) and se[1] > 0 else float("nan")
        if best is None or aic < best[2]:
            best = (tau, lag, aic)
    if best is None:
        return float("nan"), 0
    return best[0], best[1]


def _hurst_raw(log_price: np.ndarray, lags: Sequence[int]) -> float | None:
    """指南 §2.2 的简化估计：tau(lag)=std(lnP[lag:]−lnP[:-lag])，双对数斜率。

    注意：tau ∝ lag^H，随机游走的斜率本身就是 H≈0.5（指南里「斜率×2」是笔误，
    若照抄会把随机游走算成 1.0），所以这里直接用斜率作为 H 的原始估计。
    单条路径上该估计有偏、噪声大，外层 hurst_exponent 会做随机游走偏差校正。
    """
    x = np.asarray(log_price, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 60:
        return None
    if _stats_c is not None:
        return _stats_c.hurst_raw_c(np.ascontiguousarray(x, dtype=float), tuple(int(v) for v in lags))
    usable = [lag for lag in lags if 3 <= lag <= x.size // 5]
    if len(usable) < 5:
        return None
    taus = np.array([np.std(x[lag:] - x[:-lag], ddof=1) for lag in usable], dtype=float)
    if np.any(~np.isfinite(taus)) or np.any(taus <= 0):
        taus = np.maximum(np.nan_to_num(taus, nan=1e-12, posinf=1e-12), 1e-12)
    return float(np.polyfit(np.log(np.array(usable, dtype=float)), np.log(taus), 1)[0])


@lru_cache(maxsize=1024)
def _rw_calibration(n: int, lags: tuple[int, ...]) -> tuple[float, float]:
    """模拟随机游走，得到同一长度 / 同一 lag 集合下 H 原始估计的均值与标准差。

    用于把 H 校正到「随机游走 ≈ 0.5」的可解释口径（固定种子，结果确定）。
    """
    rng = np.random.default_rng(20261117)
    vals: list[float] = []
    for _ in range(config.HURST_CALIB_SIMS):
        x = np.cumsum(rng.normal(0.0, 0.01, n))
        h = _hurst_raw(x, lags)
        if h is not None and np.isfinite(h):
            vals.append(h)
    if not vals:
        return 0.5, 0.1
    return float(np.mean(vals)), float(np.std(vals) or 0.1)


def hurst_exponent(log_price: np.ndarray, lags: Sequence[int] | None = None) -> float | None:
    """Hurst 指数（R/S 简化口径，已校正随机游走偏差）。

    读法：≈0.5 随机游走；< 0.45 反持续 / 均值回归（利于网格）；> 0.55 趋势。
    """
    x = np.asarray(log_price, dtype=float)
    x = x[np.isfinite(x)]
    if x.size < 120:
        return None
    lags = tuple(lags) if lags is not None else config.HURST_LAGS
    raw = _hurst_raw(x, lags)
    if raw is None:
        return None
    mean_rw, _sd_rw = _rw_calibration(int(x.size), tuple(lags))
    return float(0.5 + (raw - mean_rw))


def half_life(log_price: np.ndarray) -> tuple[float, float]:
    """OU 半衰期：Δy = a + b·y_{t-1}，θ=-b，half_life=ln2/θ。返回 (half_life, b)。"""
    y = np.asarray(log_price, dtype=float)
    y = y[np.isfinite(y)]
    if y.size < 40:
        return float("inf"), float("nan")
    if _stats_c is not None:
        res = _stats_c.half_life_c(np.ascontiguousarray(y, dtype=float))
        return float(res[0]), float(res[1])
    dy = np.diff(y)
    lag = y[:-1]
    b = float(np.polyfit(lag, dy, 1)[0])
    if not np.isfinite(b) or b >= 0:
        return float("inf"), b
    theta = -b
    return math.log(2.0) / theta, b


def adx(high: np.ndarray, low: np.ndarray, close: np.ndarray,
        n: int = config.ATR_WINDOW) -> float | None:
    """Wilder DMI 体系的 ADX（对 DX 再做一次 Wilder 平滑）。"""
    high = np.asarray(high, dtype=float)
    low = np.asarray(low, dtype=float)
    close = np.asarray(close, dtype=float)
    if close.size < n * 3:
        return None
    up = np.diff(high, prepend=np.nan)
    dn = -np.diff(low, prepend=np.nan)
    up[0] = dn[0] = np.nan
    plus_dm = np.where((up > dn) & (up > 0), up, 0.0)
    minus_dm = np.where((dn > up) & (dn > 0), dn, 0.0)
    prev_close = np.concatenate(([np.nan], close[:-1]))
    tr = np.nanmax(np.stack([
        high - low,
        np.abs(high - prev_close),
        np.abs(low - prev_close),
    ]), axis=0)
    tr[0] = high[0] - low[0]
    atr = wilder(tr, n)
    with np.errstate(invalid="ignore", divide="ignore"):
        pdi = 100.0 * wilder(plus_dm, n) / atr
        mdi = 100.0 * wilder(minus_dm, n) / atr
        dx = 100.0 * np.abs(pdi - mdi) / (pdi + mdi)
    dx = np.where(np.isfinite(dx), dx, np.nan)
    out = wilder(dx[~np.isnan(dx)] if np.isnan(dx).any() else dx, n)
    return _last_valid(out)


# ------------------------------------------------------------------ 2.3 区间稳定性
def percentile_channel(close: np.ndarray,
                       window: int = config.VOL_WINDOW) -> dict[str, float | None]:
    close = np.asarray(close, dtype=float)
    seg = close[-window:]
    seg = seg[np.isfinite(seg)]
    if seg.size < 60:
        return {"p20": None, "p50": None, "p80": None, "ch_width": None}
    p20, p50, p80 = (float(v) for v in np.percentile(seg, [20, 50, 80]))
    width = (p80 - p20) / p50 if p50 > 0 else None
    return {"p20": p20, "p50": p50, "p80": p80, "ch_width": width}


def crossings(close: np.ndarray, window: int = config.CROSS_WINDOW) -> int:
    """价格穿越中位线的次数（近 window 日，中位线取该窗口的 50 分位）。"""
    close = np.asarray(close, dtype=float)
    seg = close[-window:]
    seg = seg[np.isfinite(seg)]
    if seg.size < 60:
        return 0
    med = float(np.median(seg))
    side = np.sign(seg - med)
    side = side[side != 0]
    if side.size < 2:
        return 0
    return int(np.sum(side[1:] != side[:-1]))


def trend_slope(close: np.ndarray, window: int = config.VOL_WINDOW) -> float | None:
    close = np.asarray(close, dtype=float)
    seg = close[-window:]
    seg = seg[np.isfinite(seg) & (seg > 0)]
    if seg.size < 60:
        return None
    t = np.arange(seg.size, dtype=float)
    slope = float(np.polyfit(t, np.log(seg), 1)[0])
    return slope * config.A_SHARE_YEAR_DAYS


# ------------------------------------------------------------------ 2.4 流动性 / 摩擦
def limit_ratio(close: np.ndarray, limit_pct: float,
                window: int = config.LIMIT_WINDOW) -> float | None:
    """近 window 日触及涨跌停的天数占比（用收盘对前收的涨跌幅近似）。"""
    close = np.asarray(close, dtype=float)
    if close.size < 30:
        return None
    seg = close[-(window + 1):]
    prev = seg[:-1]
    ret = seg[1:] / np.where(prev > 0, prev, np.nan) - 1.0
    ret = ret[np.isfinite(ret)]
    if ret.size == 0:
        return None
    # 涨停/跌停判定留 0.3 个百分点容差（价格舍入）
    thr = limit_pct - 0.003
    hit = np.abs(ret) >= thr
    return float(np.mean(hit))


# ------------------------------------------------------------------ 汇总入口
def _compute_suspend_ratio(
    tail_dates: Sequence[str],
    calendar_dates: Sequence[str] | None,
    *,
    cal_is_sorted: bool = False,
) -> float | None:
    if not calendar_dates or not tail_dates:
        return None
    as_of_day = tail_dates[-1]
    if cal_is_sorted:
        idx = bisect_right(calendar_dates, as_of_day)
        if idx > 0:
            window = calendar_dates[max(0, idx - config.LIMIT_WINDOW):idx]
        else:
            window = calendar_dates[-config.LIMIT_WINDOW:]
    else:
        cal = [d for d in calendar_dates if d <= as_of_day]
        if not cal:
            cal = list(calendar_dates)
        window = cal[-config.LIMIT_WINDOW:]
    if not window:
        return None
    have = set(tail_dates[-config.LIMIT_WINDOW:])
    missing = sum(1 for d in window if d not in have)
    return missing / len(window)


def _compute_metrics_py(
    rows: Sequence[Any],
    *,
    asset: str,
    limit_pct: float,
    calendar_dates: Sequence[str] | None = None,
    turnover: float | None = None,
) -> dict[str, Any] | None:
    """纯 Python/NumPy 参考实现：rows 为 sqlite3.Row / dict 升序序列。"""
    if not rows:
        return None
    if hasattr(rows[0], "keys"):
        dates = [str(r["date"]) for r in rows]
        o = np.array([r["open"] for r in rows], dtype=float)
        h = np.array([r["high"] for r in rows], dtype=float)
        l = np.array([r["low"] for r in rows], dtype=float)
        c = np.array([r["close"] for r in rows], dtype=float)
        amt = np.array([r["amount"] for r in rows], dtype=float)
    else:
        raise TypeError("compute_metrics 的行必须是 sqlite3.Row 或 dict")
    valid = np.isfinite(c) & (c > 0)
    if valid.sum() < 30:
        return None
    dates = [d for d, v in zip(dates, valid) if v]
    o, h, l, c, amt = (arr[valid] for arr in (o, h, l, c, amt))
    n = c.size
    log_close = _safe_log(c)

    vol = annualized_vol(c)
    atr_vals = atr_series(h, l, c)
    atr_last = _last_valid(atr_vals)
    atr_pct = (atr_last / c[-1]) if atr_last and c[-1] > 0 else None
    amp20 = avg_amplitude(h, l, c)

    adf_tau_v, _lag = adf_tau(log_close[-config.VOL_WINDOW:])
    adf_p = adf_pvalue(adf_tau_v) if np.isfinite(adf_tau_v) else None
    # 去趋势残差口径：lnP - MA60
    resid_tau = float("nan")
    if n >= 120:
        ma60 = np.convolve(c, np.ones(60) / 60, mode="valid")
        resid = log_close[59:] - np.log(ma60)
        resid = resid[-config.VOL_WINDOW:]
        resid_tau, _ = adf_tau(resid)
    adf_p_resid = adf_pvalue(resid_tau) if np.isfinite(resid_tau) else None

    hurst = hurst_exponent(log_close[-config.VOL_WINDOW:])
    hl, ar1_b = half_life(log_close[-config.VOL_WINDOW:])
    adx_v = adx(h[-config.VOL_WINDOW:], l[-config.VOL_WINDOW:], c[-config.VOL_WINDOW:])
    chan = percentile_channel(c)
    cross = crossings(c)
    slope = trend_slope(c)

    amt_seg = amt[-config.AMOUNT_WINDOW:]
    amt_seg = amt_seg[np.isfinite(amt_seg)]
    avg_amount = float(np.mean(amt_seg)) if amt_seg.size else None
    min_amount = float(np.min(amt_seg)) if amt_seg.size else None

    lim = limit_ratio(c, limit_pct)

    suspend = None
    if calendar_dates:
        # 只统计到该标的最后一个数据日：数据源滞后的日子不是停牌，否则会把整批标的误判为停牌
        as_of_day = dates[-1]
        cal = [d for d in calendar_dates if d <= as_of_day]
        if not cal:
            # 交易日历整体晚于该标的样本（如测试用小日历）：退回原口径
            cal = list(calendar_dates)
        window = cal[-config.LIMIT_WINDOW:]
        have = set(dates[-config.LIMIT_WINDOW:])
        missing = sum(1 for d in window if d not in have)
        suspend = missing / len(window) if window else None

    prev_close = float(c[-2]) if n >= 2 else None
    change_pct = (float(c[-1] / c[-2] - 1.0)) if n >= 2 and c[-2] > 0 else None

    return {
        "asset": asset,
        "as_of": dates[-1],
        "start_date": dates[0],
        "n_days": int(n),
        "close": float(c[-1]),
        "prev_close": prev_close,
        "change_pct": change_pct,
        "vol_ann": vol,
        "atr": atr_last,
        "atr_pct": atr_pct,
        "amp20": amp20,
        "adf_tau": float(adf_tau_v) if np.isfinite(adf_tau_v) else None,
        "adf_p": adf_p,
        "adf_p_resid": adf_p_resid,
        "hurst": hurst,
        "ar1_b": float(ar1_b) if np.isfinite(ar1_b) else None,
        "half_life": float(hl) if np.isfinite(hl) else None,
        "adx": adx_v,
        "p20": chan["p20"],
        "p50": chan["p50"],
        "p80": chan["p80"],
        "ch_width": chan["ch_width"],
        "crossings": cross,
        "slope_ann": slope,
        "avg_amount": avg_amount,
        "amount_min20": min_amount,
        "turnover": turnover,
        "limit_ratio": lim,
        "suspend_ratio": suspend,
    }


def compute_metrics(
    rows: Sequence[Any],
    *,
    asset: str,
    limit_pct: float,
    calendar_dates: Sequence[str] | None = None,
    turnover: float | None = None,
) -> dict[str, Any] | None:
    """对单只标的日线序列计算全部筛选指标（<=250 日窗口，最长吃 750 日供预热）。

    rows 需要按日期升序，元素为 sqlite3.Row / dict（键：date/open/high/low/close/amount）。
    """
    if not rows:
        return None
    if _stats_c is not None:
        n_raw = len(rows)
        hurst_win = min(n_raw, config.VOL_WINDOW)
        rw_mean = (
            _rw_calibration(hurst_win, config.HURST_LAGS)[0]
            if hurst_win >= 120
            else float("nan")
        )
        res = _stats_c.compute_from_dicts_c(
            rows,
            asset,
            turnover,
            float(limit_pct),
            float(rw_mean),
            config.VOL_WINDOW,
            config.ATR_WINDOW,
            config.AMP_WINDOW,
            config.ADF_MAX_LAG,
            config.HURST_LAGS,
            config.CROSS_WINDOW,
            config.AMOUNT_WINDOW,
            config.LIMIT_WINDOW,
            float(config.A_SHARE_YEAR_DAYS),
            0,
        )
        if res is not None:
            out, tail_dates = res
            n_days = out["n_days"]
            if out["hurst"] is not None and n_days < config.VOL_WINDOW and n_days != n_raw:
                rw_new = _rw_calibration(n_days, config.HURST_LAGS)[0]
                out["hurst"] = float(out["hurst"] + rw_mean - rw_new)
            out["suspend_ratio"] = _compute_suspend_ratio(tail_dates, calendar_dates)
            return out
    return _compute_metrics_py(
        rows,
        asset=asset,
        limit_pct=limit_pct,
        calendar_dates=calendar_dates,
        turnover=turnover,
    )


_ORIG_COMPUTE_METRICS = compute_metrics


def compute_metrics_from_tuples(
    raw_rows: Sequence[tuple[Any, ...]],
    *,
    asset: str,
    limit_pct: float,
    calendar_dates: Sequence[str] | None = None,
    turnover: float | None = None,
    canonical_override: bool = False,
    cal_is_sorted: bool = False,
) -> dict[str, Any] | None:
    """从 SQLite raw tuples ``(date, open, high, low, close, amount)`` 零 dict 解包计算全部指标。"""
    if not raw_rows:
        return None
    if _stats_c is not None:
        n_raw = len(raw_rows)
        hurst_win = min(n_raw, config.VOL_WINDOW)
        rw_mean = (
            _rw_calibration(hurst_win, config.HURST_LAGS)[0]
            if hurst_win >= 120
            else float("nan")
        )
        res = _stats_c.compute_from_tuples_c(
            raw_rows,
            asset,
            turnover,
            float(limit_pct),
            float(rw_mean),
            config.VOL_WINDOW,
            config.ATR_WINDOW,
            config.AMP_WINDOW,
            config.ADF_MAX_LAG,
            config.HURST_LAGS,
            config.CROSS_WINDOW,
            config.AMOUNT_WINDOW,
            config.LIMIT_WINDOW,
            float(config.A_SHARE_YEAR_DAYS),
            1 if canonical_override else 0,
        )
        if res is not None:
            out, tail_dates = res
            n_days = out["n_days"]
            if out["hurst"] is not None and n_days < config.VOL_WINDOW and n_days != n_raw:
                rw_new = _rw_calibration(n_days, config.HURST_LAGS)[0]
                out["hurst"] = float(out["hurst"] + rw_mean - rw_new)
            out["suspend_ratio"] = _compute_suspend_ratio(
                tail_dates, calendar_dates, cal_is_sorted=cal_is_sorted
            )
            return out

    dict_rows = [
        {"date": r[0], "open": r[1], "high": r[2], "low": r[3], "close": r[4], "amount": r[5]}
        for r in raw_rows
    ]
    out = _compute_metrics_py(
        dict_rows,
        asset=asset,
        limit_pct=limit_pct,
        calendar_dates=calendar_dates,
        turnover=turnover,
    )
    if out is not None and canonical_override:
        from . import metrics_canonical

        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        for r in raw_rows:
            try:
                cv = float(r[4])
            except (TypeError, ValueError):
                continue
            if not math.isfinite(cv) or cv <= 0:
                continue
            try:
                hv = float(r[2])
            except (TypeError, ValueError):
                hv = cv
            try:
                lv = float(r[3])
            except (TypeError, ValueError):
                lv = cv
            closes.append(cv)
            highs.append(hv if math.isfinite(hv) else cv)
            lows.append(lv if math.isfinite(lv) else cv)
        if len(closes) >= 2:
            canon = {
                "vol_ann": metrics_canonical.annualized_vol(closes),
                "atr": metrics_canonical.wilder_atr(highs, lows, closes),
                "atr_pct": metrics_canonical.atr_fraction(highs, lows, closes),
                "change_pct": metrics_canonical.change_fraction(closes),
            }
            out.update({k: v for k, v in canon.items() if v is not None})
    return out
