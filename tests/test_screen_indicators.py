"""筛选指标单测：用可复现的合成序列校验方向性、数值口径与容错。

全部离线、固定随机种子；对应旧 tests/test_indicators.py，并补充
「趋势序列 ADF 不显著」「sqlite3.Row 风格的映射行」等性质测试。
"""
from __future__ import annotations

import math

import numpy as np
import pytest

from finhub.core import indicators_stats as ind
from finhub.core import screen_config as config


def _random_walk(n: int = 400, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    ret = rng.normal(0, 0.012, n)
    return 100.0 * np.exp(np.cumsum(ret))


def _mean_reverting(n: int = 400, seed: int = 11, theta: float = 0.12,
                    sigma: float = 0.012) -> np.ndarray:
    rng = np.random.default_rng(seed)
    x = np.zeros(n)
    for i in range(1, n):
        x[i] = x[i - 1] * (1 - theta) + rng.normal(0, sigma)
    return 100.0 * np.exp(x)


def _ohlc(close: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    high = close * 1.01
    low = close * 0.99
    return high, low


def _make_rows(close: np.ndarray, amount: np.ndarray | None = None) -> list[dict]:
    n = close.size
    high, low = _ohlc(close)
    if amount is None:
        amount = np.full(n, 1e8)
    return [
        {"date": f"2025-01-01+{i:04d}", "open": float(close[i] * 0.999), "high": float(high[i]),
         "low": float(low[i]), "close": float(close[i]), "volume": 1e5, "amount": float(amount[i])}
        for i in range(n)
    ]


class _SqliteRowLike:
    """模拟 sqlite3.Row 的最小映射接口：keys() + __getitem__，用于验证适配。"""

    def __init__(self, data: dict) -> None:
        self._data = data

    def keys(self) -> list[str]:
        return list(self._data.keys())

    def __getitem__(self, key: str):
        return self._data[key]


# ------------------------------------------------------------------ 基础 / 波动
def test_wilder_constant_and_step():
    arr = np.full(30, 5.0)
    out = ind.wilder(arr, 14)
    assert np.isnan(out[12])
    assert out[-1] == pytest.approx(5.0)
    step = np.concatenate([np.zeros(14), np.ones(16)])
    out = ind.wilder(step, 14)
    expected = 0.0
    for _ in range(16):
        expected = expected + (1.0 - expected) / 14
    assert out[-1] == pytest.approx(expected, rel=1e-9)
    assert np.isnan(ind.wilder(np.arange(5.0), 14)).all()


def test_annualized_vol_scaling():
    rng = np.random.default_rng(3)
    ret = rng.normal(0, 0.01, 300)
    close = 10 * np.exp(np.cumsum(ret))
    vol = ind.annualized_vol(close)
    assert vol is not None
    assert 0.10 < vol < 0.25
    seg = close[-(config.VOL_WINDOW + 1):]
    expected = float(np.std(np.diff(np.log(seg)), ddof=1) * math.sqrt(config.A_SHARE_YEAR_DAYS))
    assert vol == pytest.approx(expected, rel=1e-9)
    assert ind.annualized_vol(np.full(20, 10.0)) is None


def test_atr_matches_manual_definition():
    high = np.array([10.0, 11.0, 11.5, 11.0])
    low = np.array([9.0, 9.5, 10.0, 10.5])
    close = np.array([9.5, 10.8, 10.2, 10.8])
    atr = ind.atr_series(high, low, close, n=2)
    tr = np.array([1.0, max(11.0 - 9.5, 1.5, 0.0),
                   max(1.5, 0.7, 0.8), max(0.5, 0.8, 0.3)])
    seed = np.mean(tr[:2])
    expect = seed + (tr[2] - seed) / 2
    expect = expect + (tr[3] - expect) / 2
    assert atr[-1] == pytest.approx(expect)


def test_amplitude_uses_prev_close():
    high = np.array([10.0, 12.0])
    low = np.array([9.0, 10.0])
    close = np.array([9.5, 11.0])
    amp = ind.avg_amplitude(high, low, close, window=1)
    assert amp == pytest.approx((12.0 - 10.0) / 9.5)
    assert ind.avg_amplitude(high, low, close[:1], window=20) is None


# ------------------------------------------------------------------ 均值回归
def test_hurst_random_walk_near_half():
    """偏差校正后，随机游走应接近 0.5。"""
    for seed in (1, 3, 7, 11):
        close = _random_walk(750, seed=seed)
        h = ind.hurst_exponent(np.log(close[-250:]))
        assert h is not None
        assert 0.42 < h < 0.62, f"seed={seed} h={h}"


def test_hurst_mean_reverting_lower():
    close = _mean_reverting(800)
    h = ind.hurst_exponent(np.log(close[-250:]))
    assert h is not None
    assert h < 0.45


def test_hurst_needs_enough_samples_and_lags():
    assert ind.hurst_exponent(np.log(_random_walk(100))) is None
    # 可用 lag 不足 5 个时返回 None
    assert ind.hurst_exponent(np.log(_random_walk(130)), lags=(5, 6, 7)) is None


def test_half_life_recovers_theta():
    close = _mean_reverting(theta=0.12, n=800, sigma=0.01, seed=5)
    hl, b = ind.half_life(np.log(close))
    assert b < 0
    assert 2.0 < hl < 25.0
    assert hl == pytest.approx(math.log(2) / 0.12, rel=0.9)
    # 趋势加速序列（正 b）半衰期为无穷
    t = np.arange(200, dtype=float)
    log_trend = 0.001 * t + 1e-6 * t ** 2
    hl2, b2 = ind.half_life(log_trend)
    assert b2 > 0 and math.isinf(hl2)
    hl3, b3 = ind.half_life(np.log(_random_walk(30)))
    assert math.isinf(hl3) and math.isnan(b3)


def test_adf_pvalue_anchors():
    assert ind.adf_pvalue(-3.43) == pytest.approx(0.01, abs=1e-6)
    assert ind.adf_pvalue(-2.86) == pytest.approx(0.05, abs=1e-6)
    assert ind.adf_pvalue(-2.57) == pytest.approx(0.10, abs=1e-6)
    assert ind.adf_pvalue(float("nan")) == 1.0
    # 单调：τ 越负 p 越小
    assert ind.adf_pvalue(-5.0) < ind.adf_pvalue(-1.0) < ind.adf_pvalue(1.0)


def test_adf_flags_mean_reversion_and_random_walk():
    p_mr = ind.adf_pvalue(ind.adf_tau(np.log(_mean_reverting()))[0])
    p_rw = ind.adf_pvalue(ind.adf_tau(np.log(_random_walk()))[0])
    assert p_mr < 0.10
    assert p_rw > p_mr


def test_adf_trend_not_significant():
    """线性趋势 + 小噪声：ADF 不能拒绝单位根（p 不显著）。"""
    rng = np.random.default_rng(5)
    n = 400
    close = np.exp(np.linspace(5.0, 6.0, n) + rng.normal(0, 0.002, n))
    tau, lag = ind.adf_tau(np.log(close))
    assert np.isfinite(tau)
    assert 0 <= lag <= config.ADF_MAX_LAG
    assert ind.adf_pvalue(tau) > 0.20


def test_adf_tau_short_series():
    tau, lag = ind.adf_tau(np.log(_random_walk(50)))
    assert math.isnan(tau)
    assert lag == 0


def test_adx_direction():
    n = 240
    trend = np.linspace(10, 20, n) + np.sin(np.arange(n) / 8) * 0.05
    high, low = _ohlc(trend)
    adx_trend = ind.adx(high, low, trend)
    rng = np.random.default_rng(9)
    choppy = 10 + np.sin(np.arange(n) / 4) * 0.6 + rng.normal(0, 0.02, n)
    h2, l2 = _ohlc(choppy)
    adx_choppy = ind.adx(h2, l2, choppy)
    assert adx_trend is not None and adx_choppy is not None
    assert 0 <= adx_choppy <= 100
    assert adx_trend > adx_choppy
    assert ind.adx(high[:30], low[:30], trend[:30]) is None


# ------------------------------------------------------------------ 区间 / 流动性
def test_percentile_channel_and_crossings():
    n = 250
    close = 10 + 1.5 * np.sin(np.arange(n) / 9)
    chan = ind.percentile_channel(close)
    assert chan["p20"] < chan["p50"] < chan["p80"]
    assert 0 < chan["ch_width"] < 1
    assert ind.crossings(close) >= 8
    assert ind.crossings(np.linspace(10, 20, n)) <= 1
    empty = ind.percentile_channel(close[:10])
    assert empty == {"p20": None, "p50": None, "p80": None, "ch_width": None}
    assert ind.crossings(close[:10]) == 0


def test_trend_slope():
    n = 250
    close = 100 * np.exp(0.001 * np.arange(n))
    slope = ind.trend_slope(close)
    assert slope == pytest.approx(0.001 * 242, rel=0.05)
    assert ind.trend_slope(close[:30]) is None


def test_limit_ratio():
    n = 40
    close = np.full(n, 10.0)
    close[20] = 11.0   # +10% 涨停
    close[21] = 12.1   # +10% 涨停
    ratio = ind.limit_ratio(close, 0.10, window=39)
    assert ratio is not None
    assert ratio == pytest.approx(3 / 39, rel=0.2)
    assert ind.limit_ratio(close[:20], 0.10) is None


# ------------------------------------------------------------------ 汇总入口
def test_compute_metrics_smoke():
    n = 400
    rng = np.random.default_rng(42)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.012, n)))
    amount = rng.uniform(1e7, 5e8, n)
    rows = _make_rows(close, amount)
    m = ind.compute_metrics(rows, asset="stock", limit_pct=0.10,
                            calendar_dates=[r["date"] for r in rows], turnover=0.02)
    assert m is not None
    assert m["asset"] == "stock"
    assert m["n_days"] == n
    assert m["close"] == pytest.approx(close[-1])
    assert m["prev_close"] == pytest.approx(close[-2])
    assert m["change_pct"] == pytest.approx(close[-1] / close[-2] - 1.0)
    assert m["vol_ann"] > 0
    assert m["atr_pct"] > 0
    assert m["half_life"] is None or m["half_life"] >= 0
    for key in ("adf_tau", "adf_p", "adf_p_resid", "hurst", "ar1_b", "adx", "ch_width",
                "crossings", "slope_ann", "avg_amount", "amount_min20", "limit_ratio",
                "suspend_ratio", "p20", "p50", "p80", "start_date", "as_of", "turnover"):
        assert key in m
    assert m["suspend_ratio"] == pytest.approx(0.0)
    assert m["turnover"] == 0.02
    assert m["avg_amount"] == pytest.approx(float(np.mean(amount[-config.AMOUNT_WINDOW:])))
    assert m["amount_min20"] == pytest.approx(float(np.min(amount[-config.AMOUNT_WINDOW:])))


def test_compute_metrics_accepts_sqlite_row_like_and_dict():
    rng = np.random.default_rng(7)
    close = 50 * np.exp(np.cumsum(rng.normal(0, 0.01, 260)))
    rows = _make_rows(close)
    by_dict = ind.compute_metrics(rows, asset="etf", limit_pct=0.10)
    by_row = ind.compute_metrics([_SqliteRowLike(r) for r in rows], asset="etf", limit_pct=0.10)
    assert by_dict is not None and by_row is not None
    assert by_dict == by_row


def test_compute_metrics_edge_cases():
    assert ind.compute_metrics([], asset="stock", limit_pct=0.10) is None
    rows = _make_rows(_random_walk(20))
    assert ind.compute_metrics(rows, asset="stock", limit_pct=0.10) is None
    with pytest.raises(TypeError):
        ind.compute_metrics([(1, 2, 3)], asset="stock", limit_pct=0.1)


def test_compute_metrics_suspend_ratio():
    close = _random_walk(120, seed=13)
    rows = _make_rows(close)
    dates = [r["date"] for r in rows]
    m = ind.compute_metrics(rows, asset="stock", limit_pct=0.10, calendar_dates=dates)
    assert m is not None
    assert m["suspend_ratio"] == pytest.approx(0.0)
    calendar_missing = [f"2026-01-01+{i:04d}" for i in range(50)]
    m2 = ind.compute_metrics(rows, asset="stock", limit_pct=0.10,
                             calendar_dates=calendar_missing)
    assert m2 is not None
    assert m2["suspend_ratio"] == pytest.approx(1.0)
