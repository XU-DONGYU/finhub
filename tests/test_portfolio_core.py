"""多标的 ETF 组合回测纯计算内核（Issue #158 / Stage B3）。

不访问数据库与网络：用合成日线锁定公共交易日对齐、无未来函数建格、
ETF 零印花税、逐日权益恒等式、组合指标与相关性矩阵。
"""
from __future__ import annotations

import datetime as dt
import math

import pytest

from finhub.core import grid_engine
from finhub.core.backtest import STAMP_TAX, run_backtest
from finhub.core.portfolio import (
    align_series,
    annualized_sharpe,
    correlation_matrix,
    max_drawdown_pct,
    run_portfolio_backtest,
)


def _series(*, base: float, amp: float, period: float, phase: float = 0.0,
            drift: float = 0.0, n: int = 200) -> list[dict]:
    start = dt.date(2024, 1, 1)
    bars = []
    for i in range(n):
        price = base + math.sin(i / period + phase) * amp + i * drift
        date = (start + dt.timedelta(days=i)).isoformat()
        bars.append({
            "date": date,
            "open": price * 0.998,
            "high": price * 1.012,
            "low": price * 0.985,
            "close": price,
            "volume": 1_000_000,
            "amount": 100_000_000,
        })
    return bars


def _portfolio_series(n: int = 200) -> dict[str, list[dict]]:
    return {
        "510300": _series(base=4.0, amp=0.18, period=5, drift=0.002, n=n),
        "510500": _series(base=6.0, amp=0.35, period=7, phase=1.0, drift=-0.001, n=n),
        "159915": _series(base=3.0, amp=0.20, period=9, phase=2.0, drift=0.001, n=n),
    }


def test_align_series_uses_common_trading_dates_and_keeps_order():
    aligned, dates = align_series({
        "a": [{"date": "2024-01-03", "close": 3}, {"date": "2024-01-01", "close": 1}],
        "b": [{"date": "2024-01-02", "close": 2}, {"date": "2024-01-03", "close": 30},
              {"date": "2024-01-04", "close": 40}],
    })

    assert dates == ["2024-01-03"]
    assert [bar["close"] for bar in aligned["a"]] == [3]
    assert [bar["close"] for bar in aligned["b"]] == [30]


def test_align_series_rejects_duplicate_codes_and_short_history():
    with pytest.raises(Exception, match="不能重复"):
        align_series({"510300": [{"date": "2024-01-01", "close": 1}],
                      "510300 ": [{"date": "2024-01-01", "close": 1}]})
    with pytest.raises(Exception, match="公共交易日不足"):
        align_series({
            "510300": [{"date": f"2024-01-{i:02d}", "close": 1} for i in range(1, 10)],
            "510500": [{"date": f"2024-01-{i:02d}", "close": 1} for i in range(1, 10)],
        }, min_required=80)


def test_portfolio_equity_identity_and_daily_aggregation():
    result = run_portfolio_backtest(
        _portfolio_series(), capital=300_000, backtest_days=120,
        fee_pct=0.025, min_fee=0.0,
    )

    assert result["lookahead_free"] is True
    assert result["calibration_days"] == 80
    assert result["trading_days"] == 120
    assert result["stamp_tax_rate"] == 0.0
    assert result["transfer_fee_pct"] == 0.0
    assert len(result["legs"]) == 3
    assert result["weights"] == pytest.approx({
        "510300": 1 / 3, "510500": 1 / 3, "159915": 1 / 3,
    })
    assert result["weights_list"] == pytest.approx([1 / 3, 1 / 3, 1 / 3])
    assert result["portfolio"]["equity_curve"] == result["equity_curve"]
    assert result["correlation"]["matrix"] == result["correlation"]["values"]

    for index, point in enumerate(result["equity_curve"]):
        leg_equity = sum(leg["equity_curve"][index]["equity"] for leg in result["legs"])
        leg_cash = sum(leg["equity_curve"][index]["cash"] for leg in result["legs"])
        leg_holdings = sum(leg["equity_curve"][index]["holdings"] for leg in result["legs"])
        assert point["equity"] == pytest.approx(leg_equity, abs=1e-9)
        assert point["cash"] == pytest.approx(leg_cash, abs=1e-9)
        assert point["holdings"] == pytest.approx(leg_holdings, abs=1e-9)
        assert point["cash"] + point["holdings"] == pytest.approx(point["equity"], abs=1e-9)

    assert result["end_cash"] + result["end_holding_value"] == pytest.approx(
        result["capital"] + result["net_profit"], abs=1e-6
    )
    assert result["end_equity"] == pytest.approx(result["capital"] + result["net_profit"], abs=1e-6)


def test_grid_is_built_only_from_pre_window_history():
    base = _portfolio_series()
    first = run_portfolio_backtest(base, capital=300_000, backtest_days=120)

    # 只篡改回测窗内的数据；建格历史完全不变，档位必须逐字段一致。
    mutated = {}
    for code, bars in base.items():
        changed = [dict(bar) for bar in bars]
        for bar in changed[-120:]:
            bar["close"] = bar["close"] * 2.5
            bar["high"] = bar["high"] * 2.5
            bar["low"] = bar["low"] * 2.5
            bar["open"] = bar["open"] * 2.5
        mutated[code] = changed
    second = run_portfolio_backtest(mutated, capital=300_000, backtest_days=120)

    for left, right in zip(first["legs"], second["legs"], strict=True):
        assert left["grid"]["lower"] == right["grid"]["lower"]
        assert left["grid"]["upper"] == right["grid"]["upper"]
        assert left["grid"]["gap_pct"] == right["grid"]["gap_pct"]
        assert left["grid"]["shares_per_grid"] == right["grid"]["shares_per_grid"]
        assert left["grid"]["levels"] == right["grid"]["levels"]
    assert first["calibration_end_date"] < first["start_date"]
    assert second["calibration_end_date"] < second["start_date"]


def test_etf_sell_has_zero_stamp_tax_and_backtest_param_is_optional():
    bars = _portfolio_series()["510300"]
    calibration = bars[:80]
    window = bars[80:]
    grid, _aux, _axis, _vol = grid_engine.build_grids(
        calibration, calibration[-1]["close"], 100_000, True, 1.0, 0.05, 0.025, 0.0,
        history_closes=[bar["close"] for bar in calibration],
    )

    stock = run_backtest(window, grid, 0.025, 0.0, stamp_tax_rate=STAMP_TAX)
    etf = run_backtest(window, grid, 0.025, 0.0, stamp_tax_rate=0.0)
    assert stock["sell_count"] > 0, "合成数据应至少产生一次卖出以验证印花税"
    assert etf["total_fees"] < stock["total_fees"]
    assert etf["net_profit"] > stock["net_profit"]

    # 旧调用方式（不传新参数）默认保留股票印花税口径，逐笔结果不变。
    legacy = run_backtest(window, grid, 0.025, 0.0)
    assert legacy["total_fees"] == pytest.approx(stock["total_fees"])
    assert legacy["net_profit"] == pytest.approx(stock["net_profit"])


def test_transfer_fee_is_charged_on_both_sides_and_lowers_net_profit():
    bars = _portfolio_series()["510300"]
    calibration, window = bars[:80], bars[80:]
    grid, _aux, _axis, _vol = grid_engine.build_grids(
        calibration, calibration[-1]["close"], 100_000, True, 1.0, 0.05, 0.025, 0.0,
        history_closes=[bar["close"] for bar in calibration],
    )

    without = run_backtest(window, grid, 0.025, 0.0, stamp_tax_rate=0.0)
    with_fee = run_backtest(window, grid, 0.025, 0.0, stamp_tax_rate=0.0,
                            transfer_fee_pct=0.001)
    assert with_fee["total_fees"] > without["total_fees"]
    assert with_fee["net_profit"] < without["net_profit"]


def test_metrics_and_correlation_helpers():
    assert annualized_sharpe([0.01, 0.02, 0.015]) > 0
    assert annualized_sharpe([0.01, 0.01]) == 0.0
    assert max_drawdown_pct([100, 120, 90], initial=100) == pytest.approx(25.0)
    corr = correlation_matrix({"a": [1, 2, 3, 4], "b": [-1, -2, -3, -4], "c": [1, 1, 1, 1]})
    assert corr["codes"] == ["a", "b", "c"]
    assert corr["values"][0][1] == pytest.approx(-1.0)
    assert corr["values"][0][2] == 0.0
    assert corr["values"][0][0] == 1.0


def test_portfolio_metrics_and_overlap_input_guards():
    result = run_portfolio_backtest(_portfolio_series(), capital=300_000)
    assert math.isfinite(result["sharpe"])
    assert math.isfinite(result["calmar"])
    assert result["max_drawdown_pct"] >= 0
    assert -1 <= result["diversification"]["avg_pairwise_correlation"] <= 1
    assert result["correlation"]["values"][0][0] == 1.0

    with pytest.raises(Exception, match="2~3"):
        run_portfolio_backtest({"510300": _portfolio_series()["510300"]}, capital=100_000)
    with pytest.raises(Exception, match="权重数量"):
        run_portfolio_backtest(_portfolio_series(), capital=100_000, weights=[1.0, 1.0])
    with pytest.raises(Exception, match="权重必须为正"):
        run_portfolio_backtest(_portfolio_series(), capital=100_000, weights=[1.0, -1.0, 1.0])
    with pytest.raises(Exception, match="公共交易日不足"):
        run_portfolio_backtest(_portfolio_series(n=60), capital=100_000)


def test_accepts_leg_list_shape_and_emits_legacy_compatible_metrics():
    """兼容 `[{code,name,bars}]` 输入与 `portfolio`/`metrics`/`matrix` 输出别名。"""
    series = _portfolio_series()
    legs = [{"code": code, "name": f"ETF-{code}", "bars": bars}
            for code, bars in series.items()]
    result = run_portfolio_backtest(legs, capital=300_000, weights=[2.0, 1.0, 1.0])

    assert result["codes"] == ["510300", "510500", "159915"]
    assert result["weights"]["510300"] == pytest.approx(0.5)
    assert result["legs"][0]["name"] == "ETF-510300"
    assert result["legs"][0]["metrics"]["buy_count"] == result["legs"][0]["backtest"]["buy_count"]
    assert result["portfolio"]["net_profit"] == pytest.approx(result["net_profit"])
    assert result["portfolio"]["equity_curve"][-1]["cash"] + \
        result["portfolio"]["equity_curve"][-1]["holdings"] == pytest.approx(
            result["capital"] + result["portfolio"]["net_profit"], abs=1e-6
        )

    with pytest.raises(Exception, match="不能重复"):
        run_portfolio_backtest([legs[0], legs[0]], capital=100_000)
