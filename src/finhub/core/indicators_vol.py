"""网格指标：ATR / 布林 / 波动率 / 分位 / EMA / 线性回归（纯函数）。

公式与旧 ``grid_analyzer/indicators/volatility.py``、``utils/stats.py`` 一致。
百分比字段为百分数值（1.2 表示 1.2%）；金额单位元。

跨模块口径（筛选页 / 网格分析页 / CSV 导出）统一由
:mod:`finhub.core.metrics_canonical` 定义：
- ``volatility.vol_ann_pct``：canonical 年化波动率（近 250 日对数收益 × sqrt(242)，百分数），
  跨页面展示用这个字段；
- ``volatility.sigma_annual_pct``：历史遗留的“网格间距用”波动率（简单收益 × sqrt(243)），
  只用于计算网格间距，不用于跨页面展示，保留是为了不改变旧网格参数；
- ``volatility.atr_pct``：Wilder ATR(14) / 收盘价 × 100，与筛选页 ATR% 同口径。
"""
from __future__ import annotations

import math

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from . import metrics_canonical as canonical

# 历史遗留：网格间距用的年化交易日数（简单收益 σ × sqrt(243)）。
# 跨页面的 canonical 年化波动率用 metrics_canonical.TRADING_DAYS_PER_YEAR = 242。
TRADING_DAYS = 243


def percentile_rank(series: list[float], value: float) -> float:
    """value 在 series 中的分位（0~100，平局取中位）。"""
    if not series:
        return 50.0
    below = sum(1 for x in series if x < value)
    equal = sum(1 for x in series if x == value)
    return (below + equal * 0.5) / len(series) * 100.0


def ema(values: list[float], period: int) -> float:
    if not values:
        return 0.0
    period = max(1, min(period, len(values)))
    k = 2.0 / (period + 1)
    out = values[0]
    for v in values[1:]:
        out = v * k + out * (1 - k)
    return out


def linreg_slope(vals: list[float]) -> float:
    n = len(vals)
    if n < 2:
        return 0.0
    x_mean = (n - 1) / 2
    y_mean = sum(vals) / n
    num = sum((i - x_mean) * (vals[i] - y_mean) for i in range(n))
    den = sum((i - x_mean) ** 2 for i in range(n))
    return num / den if den else 0.0


def compute_atr(klines: list[dict], period: int = 14) -> float:
    """Wilder ATR（TR 含跳空缺口）；实现委托 canonical，保证与筛选页同口径。"""
    if not klines:
        return 0.0
    value = canonical.wilder_atr(
        [k["high"] for k in klines],
        [k["low"] for k in klines],
        [k["close"] for k in klines],
        period=period,
    )
    return 0.0 if value is None else value


def bollinger(closes: list[float], period: int = 20) -> dict:
    n = min(period, len(closes))
    if n <= 0:
        return {"mid": 0.0, "sd": 0.0, "upper": 0.0, "lower": 0.0, "bandwidth_pct": 0.0}
    window = closes[-n:]
    mid = sum(window) / n
    sd = math.sqrt(math.fsum((x - mid) * (x - mid) for x in window) / n) if n > 1 else 0.0
    upper = mid + 2 * sd
    lower = mid - 2 * sd
    bandwidth_pct = (upper - lower) / mid * 100.0 if mid else 0.0
    return {
        "mid": mid,
        "sd": sd,
        "upper": upper,
        "lower": lower,
        "bandwidth_pct": bandwidth_pct,
    }


def bollinger_bandwidth_series(closes: list[float], period: int = 20) -> list[float]:
    if len(closes) < 2:
        return []
    n = min(period, len(closes))
    fsum = math.fsum
    sqrt = math.sqrt
    series: list[float] = []
    for end in range(n, len(closes) + 1):
        window = closes[end - n : end]
        mid = sum(window) / n
        if mid <= 0:
            continue
        sd = sqrt(fsum((x - mid) * (x - mid) for x in window) / n) if n > 1 else 0.0
        series.append(4 * sd / mid * 100.0)
    return series


def compute_volatility(
    klines: list[dict], history_closes: list[float] | None = None
) -> dict:
    closes = [k["close"] for k in klines]
    highs = [k["high"] for k in klines]
    lows = [k["low"] for k in klines]
    rets = [
        (closes[i] - closes[i - 1]) / closes[i - 1]
        for i in range(1, len(closes))
        if closes[i - 1] > 0
    ]
    if len(rets) > 1:
        rets_arr = np.asarray(rets, dtype=np.float64)
        sigma_daily = float(rets_arr.std(ddof=1))
    else:
        rets_arr = None
        sigma_daily = 0.0
    atr = compute_atr(klines)
    boll = bollinger(closes, 20)

    hist = history_closes or closes
    bw_series = bollinger_bandwidth_series(hist, 20)
    bw_pct = boll["bandwidth_pct"]
    bw_rank = percentile_rank(bw_series, bw_pct) if bw_series else 50.0

    if rets_arr is not None and rets_arr.size >= 21:
        roll_sigmas = sliding_window_view(rets_arr, 20).std(axis=1, ddof=1)
        vol_of_vol = (
            float(roll_sigmas.std(ddof=1)) * math.sqrt(TRADING_DAYS) * 100
            if roll_sigmas.size > 1
            else 0.0
        )
    else:
        vol_of_vol = 0.0

    ema20 = ema(closes, 20)
    atr14 = atr
    kelt_upper = ema20 + 2 * atr14
    kelt_lower = ema20 - 2 * atr14
    ttm_squeeze = bool(boll["upper"] < kelt_upper and boll["lower"] > kelt_lower)
    squeeze = bool(bw_rank <= 10.0 or ttm_squeeze)

    # canonical ATR(14)%：Wilder ATR / 最新收盘价 × 100（与筛选页一致）
    canonical_atr_pct = canonical.atr_pct(highs, lows, closes, atr=atr)
    # canonical 年化波动率（近 250 日对数收益 × sqrt(242)，百分数），跨页面展示用
    canonical_vol_ann = canonical.vol_ann_pct(hist)
    # 历史遗留：简单收益年化（sqrt(243)），只用于网格间距，不用于跨页面展示
    sigma_annual = sigma_daily * math.sqrt(TRADING_DAYS) * 100

    return {
        "sigma_daily_pct": sigma_daily * 100,
        "sigma_annual_pct": sigma_annual,
        "sigma_annual_source": "grid-spacing:simple_return243",
        "vol_ann_pct": canonical_vol_ann,
        "vol_ann_source": "canonical:logret250*sqrt242",
        "vol_of_vol_pct": vol_of_vol,
        "atr": atr,
        "atr_pct": canonical_atr_pct if canonical_atr_pct is not None else 0.0,
        "boll_upper": boll["upper"],
        "boll_lower": boll["lower"],
        "boll_width_pct": bw_pct,
        "boll_width_percentile": bw_rank,
        "squeeze": squeeze,
        "ttm_squeeze": ttm_squeeze,
        "keltner_upper": kelt_upper,
        "keltner_lower": kelt_lower,
    }
