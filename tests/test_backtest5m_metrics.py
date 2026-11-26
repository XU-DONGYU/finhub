from __future__ import annotations

import math

import pytest

from finhub.backtest5m import metrics


def test_daily_equity_and_returns_use_last_point_per_day():
    curve = [
        {"trading_day": "2024-01-02", "equity": 100.0},
        {"trading_day": "2024-01-02", "equity": 101.0},
        {"trading_day": "2024-01-03", "equity": 102.5},
        {"trading_day": "2024-01-04", "equity": 101.0},
    ]
    assert metrics.daily_equity(curve) == [
        ("2024-01-02", 101.0),
        ("2024-01-03", 102.5),
        ("2024-01-04", 101.0),
    ]
    returns = metrics.daily_returns(curve)
    assert returns == pytest.approx([102.5 / 101.0 - 1.0, 101.0 / 102.5 - 1.0])


def test_annualized_and_risk_ratios():
    assert metrics.annualized_return_pct(100.0, 110.0, 243) == pytest.approx(10.0)
    assert metrics.annualized_return_pct(100.0, 0.0, 243) == -100.0
    assert metrics.annualized_return_pct(100.0, 110.0, 0) == 0.0
    # 极短窗口的极端复利不应产生 inf
    extreme = metrics.annualized_return_pct(100.0, 200.0, 1)
    assert math.isfinite(extreme)

    returns = [0.01, -0.005, 0.02, 0.0]
    assert metrics.sharpe_ratio(returns) > 0
    assert metrics.sortino_ratio(returns) > 0
    assert metrics.sharpe_ratio([0.01]) == 0.0
    assert metrics.sortino_ratio([0.01, 0.02]) == 0.0


def test_compute_metrics_and_aggregate():
    curve = [
        {"trading_day": "2024-01-02", "equity": 100_000.0},
        {"trading_day": "2024-01-03", "equity": 101_000.0},
        {"trading_day": "2024-01-04", "equity": 100_500.0},
    ]
    backtest = {
        "trading_days": 3,
        "realized_pnl": 500.0,
        "net_profit": 500.0,
        "annual_pct": 50.0,
        "max_drawdown_pct": 0.5,
        "realized_trades": 2,
        "win_count": 1,
        "gross_profit": 300.0,
        "gross_loss": 100.0,
        "total_fees": 20.0,
        "max_position_cost": 50_000.0,
        "stop_triggered": True,
        "equity_curve": curve,
    }
    result = metrics.compute_metrics(backtest, 100_000.0)
    assert result["realized_annual_pct"] == pytest.approx(500 / 100_000 * 100 * 243 / 3)
    assert result["max_drawdown_pct"] == 0.5
    assert result["calmar"] == pytest.approx(100.0)
    assert result["win_rate_pct"] == 50.0
    assert result["profit_factor"] == pytest.approx(3.0)
    assert result["stop_count"] == 1
    assert result["exposure_pct"] == 50.0
    assert result["total_return_pct"] == pytest.approx(0.5)
    assert result["trade_count"] == 2
    assert result["total_fees"] == 20.0

    no_loss = metrics.compute_metrics(
        {**backtest, "gross_loss": 0.0, "win_count": 2}, 100_000.0
    )
    assert no_loss["profit_factor"] is None

    aggregated = metrics.aggregate_metrics([result, result])
    assert aggregated["realized_annual_pct"]["mean"] == pytest.approx(
        result["realized_annual_pct"]
    )
    assert aggregated["realized_annual_pct"]["stdev"] == 0.0
    assert aggregated["realized_annual_pct"]["worst"] == pytest.approx(
        result["realized_annual_pct"]
    )
    assert aggregated["realized_annual_pct"]["count"] == 2
    assert metrics.plateau_score(aggregated, "realized_annual_pct") == pytest.approx(
        result["realized_annual_pct"]
    )
    assert metrics.plateau_score(aggregated, "max_drawdown_pct") == pytest.approx(
        -(0.5 + 0.0)
    )
