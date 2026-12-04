"""PR #105 返工：回测输出必须满足金融数学自洽性。"""
from __future__ import annotations

import math

import pytest

from finhub.backtest5m import engine, metrics


def _bar(day: str, hhmm: str, o: float, h: float, low: float, c: float) -> dict:
    return {
        "timestamp": f"{day} {hhmm}:00",
        "trading_day": day,
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": 1_000_000.0,
        "amount": 100_000_000.0,
    }


GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


def test_equity_and_pnl_identities_hold_with_open_position():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 100.0, 102.0),
    ]
    result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        stamp_tax_rate=0.0005, transfer_fee_pct=0.001,
    )
    final_equity = result["end_cash"] + result["end_holding_value"]
    assert final_equity == pytest.approx(GRID["capital"] + result["net_profit"], abs=0.02)
    assert result["realized_pnl"] + result["unrealized_pnl"] == pytest.approx(
        result["net_profit"], abs=0.02
    )
    assert result["total_fees"] >= 0
    assert result["rounds"] <= min(result["buy_count"], result["sell_count"])
    assert math.isfinite(result["return_pct"])
    assert 0 <= result["max_drawdown_pct"] <= 100


def test_empty_backtest_is_all_zero_and_metrics_self_consistent():
    result = engine.run_backtest([], dict(GRID), 0.025, 5.0)
    assert result["return_pct"] == 0.0
    assert result["total_fees"] == 0.0
    assert result["buy_count"] == result["sell_count"] == result["rounds"] == 0
    assert result["limit_locked_bars"] == 0

    summary = metrics.compute_metrics(result, 100_000.0)
    assert summary["total_return_pct"] == 0.0
    assert summary["net_profit"] == 0.0
    assert summary["total_fees"] == 0.0
    assert summary["max_drawdown_pct"] == 0.0


def test_trade_sum_of_fees_matches_total():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        stamp_tax_rate=0.0005, transfer_fee_pct=0.001,
    )
    trade_fees = sum(
        trade["fee"] + trade["stamp_tax"] + trade["transfer_fee"]
        for trade in result["trades"]
    )
    assert result["total_fees"] == pytest.approx(trade_fees, abs=0.05)
