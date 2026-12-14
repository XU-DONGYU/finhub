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

from . import _stats_c
from . import screen_config as config


# ------------------------------------------------------------------ 基础工具
def wilder(values: np.ndarray, n: int) -> np.ndarray:
    """Wilder 平滑（一阶指数平滑，α=1/n；用前 n 项简单平均作种子）。

    对应文档 2.1.1：S_t = S_{t-1} + (X_t - S_{t-1})/n
    前面不足 n 项的位置返回 nan。
    """
    arr = np.asarray(values, dtype=float)
    if arr.size == 0 or n <= 0:
        return np.full(arr.shape, np.nan, dtype=float)
    orig_shape = arr.shape
    flat = np.ascontiguousarray(arr.ravel(), dtype=float)
    raw = _stats_c.wilder_c(flat, int(n))
    out = np.frombuffer(raw, dtype=np.float64).copy()
    return out.reshape(orig_shape)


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


def adf_tau(series: np.ndarray, maxlag: int = config.ADF_MAX_LAG) -> tuple[float, int]:
    """增广迪基-福勒检验的 τ 统计量（带常数、按 AIC 选滞后阶数）。

    回归：Δy_t = a + b·y_{t-1} + Σ c_i·Δy_{t-i} + ε，τ = b / se(b)。
    """
    y = np.asarray(series, dtype=float)
    y = y[np.isfinite(y)]
    if y.size < 60:
        return float("nan"), 0
    tau, lag = _stats_c.adf_tau_c(np.ascontiguousarray(y, dtype=float), int(maxlag))
    return float(tau), int(lag)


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
    return _stats_c.hurst_raw_c(np.ascontiguousarray(x, dtype=float), tuple(int(v) for v in lags))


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
    hl, b = _stats_c.half_life_c(np.ascontiguousarray(y, dtype=float))
    return float(hl), float(b)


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
    if res is None:
        return None
    out, tail_dates = res
    n_days = out["n_days"]
    if out["hurst"] is not None and n_days < config.VOL_WINDOW and n_days != n_raw:
        rw_new = _rw_calibration(n_days, config.HURST_LAGS)[0]
        out["hurst"] = float(out["hurst"] + rw_mean - rw_new)
    out["suspend_ratio"] = _compute_suspend_ratio(tail_dates, calendar_dates)
    return out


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
    if res is None:
        return None
    out, tail_dates = res
    n_days = out["n_days"]
    if out["hurst"] is not None and n_days < config.VOL_WINDOW and n_days != n_raw:
        rw_new = _rw_calibration(n_days, config.HURST_LAGS)[0]
        out["hurst"] = float(out["hurst"] + rw_mean - rw_new)
    out["suspend_ratio"] = _compute_suspend_ratio(
        tail_dates, calendar_dates, cal_is_sorted=cal_is_sorted
    )
    return out
