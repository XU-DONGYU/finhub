"""网格指标：ATR / 布林 / HV / 趋势 / 中轴。

数值契约来自旧 grid_analyzer 实现在 tests/fixtures_grid 固定夹具上的输出
（纯离线，不访问网络、不导入旧项目）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from finhub.core import grid_engine as ge
from finhub.core import indicators_vol as iv

FIXTURES = Path(__file__).parent / "fixtures_grid"


def load_fixture(code: str) -> dict:
    return json.loads((FIXTURES / f"{code}.json").read_text(encoding="utf-8"))


def make_bars(closes: list[float], spread: float = 1.0) -> list[dict]:
    return [
        {
            "date": f"d{i}",
            "open": close,
            "close": close,
            "high": close + spread,
            "low": close - spread,
            "volume": 1000,
            "amount": 0.0,
        }
        for i, close in enumerate(closes)
    ]


def test_compute_axis_uses_available_window() -> None:
    closes = [10, 20, 30, 40, 50]
    axis = ge.compute_axis(closes)
    assert axis["median60"] == 30
    assert axis["mean60"] == 30
    assert axis["ma20"] == 30
    assert axis["ma60"] == 30
    assert axis["recommended"] == 30


def test_compute_axis_empty_raises_validation_error() -> None:
    with pytest.raises(ge.ValidationError):
        ge.compute_axis([])


def test_compute_atr_constant_range() -> None:
    bars = make_bars([10] * 20, spread=1.0)
    assert iv.compute_atr(bars, 14) == 2.0


def test_percentile_rank() -> None:
    assert iv.percentile_rank([1, 2, 3, 4], 4) == 87.5
    assert iv.percentile_rank([], 1) == 50.0


def test_bollinger_constant_price_has_zero_bandwidth() -> None:
    result = iv.bollinger([10] * 20)
    assert result["bandwidth_pct"] == 0.0
    assert result["upper"] == 10.0
    assert result["lower"] == 10.0


def test_compute_volatility_contract() -> None:
    closes = [10 + 0.4 * math.sin(i / 3) for i in range(120)]
    bars = make_bars(closes)
    vol = iv.compute_volatility(bars, history_closes=closes * 2)
    expected = {
        "sigma_daily_pct",
        "sigma_annual_pct",
        "vol_of_vol_pct",
        "atr",
        "atr_pct",
        "boll_upper",
        "boll_lower",
        "boll_width_pct",
        "boll_width_percentile",
        "squeeze",
        "ttm_squeeze",
        "keltner_upper",
        "keltner_lower",
    }
    assert expected.issubset(vol)
    assert vol["sigma_daily_pct"] > 0
    assert vol["vol_of_vol_pct"] >= 0
    assert 0 <= vol["boll_width_percentile"] <= 100
    assert isinstance(vol["squeeze"], bool)


def test_compute_trend_positive_for_rising_prices() -> None:
    closes = [100 + i for i in range(60)]
    trend20, trend60 = ge.compute_trend(make_bars(closes))
    assert trend20 > 0
    assert trend60 > 0


def test_fit_score_penalizes_squeeze() -> None:
    normal = ge.fit_score(0, 0, 0.5, 2.0, squeeze=False)
    squeezed = ge.fit_score(0, 0, 0.5, 2.0, squeeze=True)
    assert squeezed < normal
    assert squeezed <= 45


def test_liquidity_grade() -> None:
    assert ge.liquidity_grade(0.05, 50000)[0] == "好"
    assert ge.liquidity_grade(1.0, 50000)[0] == "差"


# ---------------------------------------------------------------------------
# 旧夹具数值（由旧 grid_analyzer 在同一夹具上计算得到）
# ---------------------------------------------------------------------------

def test_fixture_600000_indicators() -> None:
    payload = load_fixture("600000")
    klines = payload["klines"]
    closes = [k["close"] for k in klines]

    assert iv.compute_atr(klines, 14) == pytest.approx(0.1826627900110633, abs=1e-12)
    # 分析窗口为最近 120 根，ATR 用该窗口
    assert iv.compute_atr(klines[-120:]) == pytest.approx(0.18265615471740154, abs=1e-12)

    boll = iv.bollinger(closes, 20)
    assert boll["mid"] == pytest.approx(9.347999999999999, abs=1e-12)
    assert boll["sd"] == pytest.approx(0.2855976190376943, abs=1e-12)
    assert boll["upper"] == pytest.approx(9.919195238075387, abs=1e-12)
    assert boll["lower"] == pytest.approx(8.77680476192461, abs=1e-12)
    assert boll["bandwidth_pct"] == pytest.approx(12.220694011026707, abs=1e-12)

    # 与旧 AnalysisService 一致：sigma 用 120 根，带宽分位用完整历史
    vol = iv.compute_volatility(klines[-120:], history_closes=closes)
    assert vol["sigma_daily_pct"] == pytest.approx(1.371310020253061, abs=1e-12)
    assert vol["sigma_annual_pct"] == pytest.approx(21.376607652059473, abs=1e-12)
    assert vol["vol_of_vol_pct"] == pytest.approx(3.2478427710889934, abs=1e-9)
    assert vol["atr_pct"] == pytest.approx(1.8676498437362121, abs=1e-12)
    assert vol["boll_width_percentile"] == pytest.approx(69.82758620689656, abs=1e-9)
    assert vol["squeeze"] is False
    assert vol["ttm_squeeze"] is False
    assert vol["keltner_upper"] == pytest.approx(9.812708811097659, abs=1e-12)
    assert vol["keltner_lower"] == pytest.approx(9.082084192228054, abs=1e-12)

    axis = ge.compute_axis(closes)
    assert axis["median60"] == pytest.approx(9.21, abs=1e-12)
    assert axis["mean60"] == pytest.approx(9.255, abs=1e-12)
    assert axis["ma20"] == pytest.approx(9.347999999999999, abs=1e-12)
    assert axis["ma60"] == pytest.approx(9.255, abs=1e-12)
    assert axis["recommended"] == pytest.approx(9.21, abs=1e-12)


def test_fixture_002541_indicators() -> None:
    payload = load_fixture("002541")
    klines = payload["klines"]
    closes = [k["close"] for k in klines]

    assert iv.compute_atr(klines, 14) == pytest.approx(0.9544953450507434, abs=1e-12)
    assert iv.compute_atr(klines[-120:]) == pytest.approx(0.9544820001620902, abs=1e-12)

    boll = iv.bollinger(closes, 20)
    assert boll["mid"] == pytest.approx(18.9605, abs=1e-12)
    assert boll["sd"] == pytest.approx(0.7900346511387967, abs=1e-12)
    assert boll["upper"] == pytest.approx(20.540569302277593, abs=1e-12)
    assert boll["lower"] == pytest.approx(17.380430697722407, abs=1e-12)
    assert boll["bandwidth_pct"] == pytest.approx(16.66695817386243, abs=1e-12)

    vol = iv.compute_volatility(klines[-120:], history_closes=closes)
    assert vol["sigma_daily_pct"] == pytest.approx(3.4138319303565248, abs=1e-12)
    assert vol["sigma_annual_pct"] == pytest.approx(53.21637316690595, abs=1e-12)
    assert vol["vol_of_vol_pct"] == pytest.approx(9.325211719577455, abs=1e-9)
    assert vol["atr_pct"] == pytest.approx(4.7018817741974885, abs=1e-12)
    # 分位对浮点平局敏感；旧实现同环境输出 49.5689655（带宽序列末值与当前带宽
    # 由不同算式得到，可能相差 1 ulp，从而改变 0.5 权重的并列处理）。
    assert vol["boll_width_percentile"] == pytest.approx(49.56896551724138, abs=1e-9)
    assert vol["squeeze"] is False

    trend20, trend60 = ge.compute_trend(klines)
    assert trend20 == pytest.approx(9.805332525374943, abs=1e-12)
    assert trend60 == pytest.approx(-6.682543198936634, abs=1e-12)


def test_bollinger_bandwidth_series_matches_bollinger_last_value() -> None:
    closes = [10 + 0.4 * math.sin(i / 3) for i in range(120)]
    series = iv.bollinger_bandwidth_series(closes, 20)
    assert series
    assert series[-1] == pytest.approx(
        iv.bollinger(closes, 20)["bandwidth_pct"], abs=1e-12
    )
