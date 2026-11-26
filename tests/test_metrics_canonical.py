"""canonical 指标口径测试：年化波动 / ATR% / 涨跌幅 / 单位换算 / 跨模块一致性。"""
from __future__ import annotations

import math
import statistics

import numpy as np
import pytest

from finhub.core import indicators_stats
from finhub.core import indicators_vol as iv
from finhub.core import metrics_canonical as canonical
from finhub.db.repositories import ScreenRepository


def make_bars(closes: list[float], *, high_pad: float = 0.0, low_pad: float = 0.0) -> list[dict]:
    bars = []
    for i, close in enumerate(closes):
        bars.append({
            "date": f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}",
            "open": close,
            "high": close + high_pad,
            "low": close - low_pad,
            "close": close,
            "volume": 1e6,
            "amount": 1e8,
        })
    return bars


def make_rows(bars: list[dict]) -> list[dict]:
    return [{k: b[k] for k in ("date", "open", "high", "low", "close", "amount")} for b in bars]


# ---------------------------------------------------------------------------
# 年化波动率：近 250 日对数收益 × sqrt(242)
# ---------------------------------------------------------------------------
def test_vol_ann_uses_last_250_log_returns_and_242_days() -> None:
    closes = [100.0]
    for i in range(300):
        closes.append(closes[-1] * (1.012 if i % 2 == 0 else 0.988))

    returns = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - 250, len(closes))]
    expected_pct = statistics.stdev(returns) * math.sqrt(242) * 100.0

    assert canonical.vol_ann_pct(closes) == pytest.approx(expected_pct, rel=1e-12)
    assert canonical.annualized_vol(closes) == pytest.approx(expected_pct / 100.0, rel=1e-12)


def test_vol_ann_ignores_bars_older_than_window() -> None:
    closes = [10 + math.sin(i / 9.0) * 0.8 + i * 0.001 for i in range(400)]
    baseline = canonical.vol_ann_pct(closes)
    assert baseline is not None

    # 250 日窗口之外的旧数据不应影响结果
    changed = closes.copy()
    for i in range(len(changed) - 260):
        changed[i] = 5.0 + i * 0.01
    assert canonical.vol_ann_pct(changed) == pytest.approx(baseline, rel=1e-12)
    assert canonical.vol_ann_pct(closes[-251:]) == pytest.approx(baseline, rel=1e-12)


def test_vol_ann_uses_log_not_simple_returns() -> None:
    closes = [100.0]
    for i in range(300):
        closes.append(closes[-1] * (1.015 if i % 2 == 0 else 0.985))

    log_vol = canonical.vol_ann_pct(closes)
    simple = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 250, len(closes))]
    simple_vol = statistics.stdev(simple) * math.sqrt(242) * 100.0
    # 简单收益年化与对数收益年化不是同一个数；canonical 必须是对数收益
    assert log_vol is not None
    assert abs(log_vol - simple_vol) > 1e-3


def test_vol_ann_requires_min_samples() -> None:
    assert canonical.vol_ann_pct([100.0] * 29) is None
    assert canonical.vol_ann_pct([100.0] * 30) == pytest.approx(0.0, abs=1e-12)
    assert canonical.vol_ann_pct([]) is None


# ---------------------------------------------------------------------------
# ATR(14)%
# ---------------------------------------------------------------------------
def test_atr_pct_is_wilder_atr_over_close_times_100() -> None:
    closes = [100.0] * 30
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    bars = make_bars(closes, high_pad=1.0, low_pad=1.0)

    assert canonical.wilder_atr(highs, lows, closes) == pytest.approx(2.0, abs=1e-12)
    assert canonical.atr_pct(highs, lows, closes) == pytest.approx(2.0, abs=1e-12)
    assert canonical.atr_fraction(highs, lows, closes) == pytest.approx(0.02, abs=1e-12)
    assert iv.compute_atr(bars) == pytest.approx(2.0, abs=1e-12)

    volatility = iv.compute_volatility(bars, history_closes=closes)
    assert volatility["atr"] == pytest.approx(2.0, abs=1e-12)
    assert volatility["atr_pct"] == pytest.approx(2.0, abs=1e-12)

    # 筛选核心（DB 存小数比例）：ATR% 除以 100 后与 canonical 百分数同值
    metrics = indicators_stats.compute_metrics(
        make_rows(bars), asset="stock", limit_pct=0.10)
    assert metrics is not None
    assert metrics["atr_pct"] == pytest.approx(0.02, rel=1e-12)


def test_wilder_atr_includes_gap() -> None:
    # 第二根跳空高开：真实波幅取 max(has-lows, |has-prev_close|, ...) = 2.5
    assert canonical.wilder_atr([10.0, 12.0], [9.0, 11.0], [9.5, 11.5]) == pytest.approx(
        2.5, abs=1e-12)


def test_atr_pct_returns_none_on_invalid_price() -> None:
    assert canonical.atr_pct([1.0], [1.0], [0.0]) is None
    assert canonical.wilder_atr([], [], []) is None


# ---------------------------------------------------------------------------
# 涨跌幅
# ---------------------------------------------------------------------------
def test_change_pct_is_ratio_times_100() -> None:
    assert canonical.change_pct([100.0, 110.0]) == pytest.approx(10.0, abs=1e-12)
    assert canonical.change_fraction([100.0, 110.0]) == pytest.approx(0.1, abs=1e-12)
    assert canonical.change_pct([100.0]) is None
    assert canonical.change_pct([0.0, 10.0]) is None


# ---------------------------------------------------------------------------
# 单位换算 / API 层百分数
# ---------------------------------------------------------------------------
def test_fraction_to_pct_rounds_float_noise() -> None:
    assert canonical.fraction_to_pct(0.022) == 2.2
    assert canonical.fraction_to_pct(0.29) == 29.0
    assert canonical.fraction_to_pct(0.2) == 20.0
    assert canonical.fraction_to_pct(None) is None
    assert canonical.fraction_to_pct(float("nan")) is None


def test_screen_repository_item_converts_fraction_fields_to_percent() -> None:
    row = {
        "asset": "stock", "code": "600000", "name": "浦发银行", "passed": 1,
        "score": 80.0, "close": 11.5, "prev_close": 10.5,
        "change_pct": 0.0123, "vol_ann": 0.25, "atr": 0.2, "atr_pct": 0.018,
        "amp20": 0.03, "ch_width": 0.4, "slope_ann": 0.05,
        "fail_reasons": None, "reasons": None, "flags": None,
        "checks": None, "plan": None, "score_detail": None,
    }
    item = ScreenRepository._item(row)
    assert item["change_pct"] == pytest.approx(1.23, abs=1e-9)
    assert item["vol_ann"] == pytest.approx(25.0, abs=1e-9)
    assert item["atr_pct"] == pytest.approx(1.8, abs=1e-9)
    assert item["amp20"] == pytest.approx(3.0, abs=1e-9)
    assert item["ch_width"] == pytest.approx(40.0, abs=1e-9)
    assert item["slope_ann"] == pytest.approx(5.0, abs=1e-9)
    # 价格/成交额/Atr 原始值不是百分比字段，保持原单位
    assert item["close"] == pytest.approx(11.5)
    assert item["atr"] == pytest.approx(0.2)
    assert item["passed"] is True


def test_screen_repository_item_keeps_none_percent_fields() -> None:
    item = ScreenRepository._item({"asset": "etf", "code": "510300", "name": "沪深300ETF",
                                   "passed": 0, "change_pct": None, "vol_ann": None,
                                   "atr_pct": None, "amp20": None, "ch_width": None,
                                   "slope_ann": None})
    for key in ("change_pct", "vol_ann", "atr_pct", "amp20", "ch_width", "slope_ann"):
        assert item[key] is None


# ---------------------------------------------------------------------------
# 跨模块一致性：grid / screener / canonical 同一公式
# ---------------------------------------------------------------------------
def test_grid_volatility_exposes_canonical_and_legacy_metrics() -> None:
    closes = [10 + math.sin(i / 5.0) * 0.7 for i in range(260)]
    bars = make_bars(closes, high_pad=0.1, low_pad=0.1)

    volatility = iv.compute_volatility(bars[-120:], history_closes=closes)

    # canonical：跨页面展示用，近 250 日对数收益 × sqrt(242)
    assert volatility["vol_ann_pct"] == pytest.approx(
        canonical.vol_ann_pct(closes), rel=1e-12)
    assert volatility["vol_ann_source"].startswith("canonical")

    # 旧 sigma：网格间距用（简单收益 × sqrt(243)），保留但明确标注
    window = closes[-120:]
    simple = [window[i] / window[i - 1] - 1 for i in range(1, len(window))]
    expected_sigma = statistics.stdev(simple) * math.sqrt(243) * 100.0
    assert volatility["sigma_annual_pct"] == pytest.approx(expected_sigma, rel=1e-12)
    assert volatility["sigma_annual_source"].startswith("grid-spacing")
    assert volatility["sigma_annual_pct"] != pytest.approx(volatility["vol_ann_pct"])


def test_screener_annualized_vol_matches_canonical() -> None:
    closes = np.array([10 + math.sin(i / 7.0) * 0.6 + i * 0.0005 for i in range(400)])
    assert indicators_stats.annualized_vol(closes) == pytest.approx(
        canonical.annualized_vol(closes.tolist()), rel=1e-12)
    # 筛选核心的涨跌幅（小数比例）与 canonical 一致
    returns = indicators_stats.compute_metrics(
        [{"date": f"d{i}", "open": float(c), "high": float(c) + 0.1,
          "low": float(c) - 0.1, "close": float(c), "amount": 1e8}
         for i, c in enumerate(closes[-300:])],
        asset="stock", limit_pct=0.10,
    )
    assert returns is not None
    assert returns["change_pct"] == pytest.approx(
        canonical.change_fraction(closes[-300:].tolist()), rel=1e-12)
    assert returns["vol_ann"] == pytest.approx(
        canonical.annualized_vol(closes[-251:].tolist()), rel=1e-12)
