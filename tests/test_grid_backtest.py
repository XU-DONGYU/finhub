"""回测：T+1、现金约束、权益恒等式、破网止损、最低佣金/印花税。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from finhub.core import grid_engine as ge
from finhub.core.backtest import _empty_backtest

FIXTURES = Path(__file__).parent / "fixtures_grid"


def load_fixture(code: str) -> dict:
    return json.loads((FIXTURES / f"{code}.json").read_text(encoding="utf-8"))


def manual_grid(
    capital: float = 100_000,
    shares: int = 100,
    levels: list[float] | None = None,
) -> dict:
    levels = levels or [90.0, 100.0, 110.0]
    return {
        "capital": capital,
        "shares_per_grid": shares,
        "levels": levels,
        "gap_pct": (levels[1] / levels[0] - 1) * 100,
    }


def make_bar(date: str, open_: float, close: float, high: float, low: float) -> dict:
    return {
        "date": date,
        "open": open_,
        "close": close,
        "high": high,
        "low": low,
        "volume": 1,
        "amount": 0.0,
    }


def test_empty_backtest_contract() -> None:
    empty = _empty_backtest()
    assert empty["rounds"] == 0
    assert empty["equity_curve"] == []
    assert empty["stop_date"] is None
    # 每次调用都返回独立对象，避免调用方串改
    empty["rounds"] = 99
    assert _empty_backtest()["rounds"] == 0


def test_backtest_invariants() -> None:
    payload = load_fixture("002541")
    klines = payload["klines"][-120:]
    grid, _, _, _ = ge.build_grids(
        klines,
        payload["quote"]["price"],
        100_000,
        single=True,
        main_ratio=1.0,
        spread_pct=0.05,
        fee_pct=0.025,
        min_fee=5,
    )
    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 5.0)

    assert len(bt["equity_curve"]) == len(klines)
    assert abs((bt["end_cash"] + bt["end_holding_value"]) - (100_000 + bt["net_profit"])) < 1e-6
    assert abs((bt["realized_pnl"] + bt["unrealized_pnl"]) - bt["net_profit"]) < 1e-6
    assert bt["end_cash"] >= -1e-9
    assert 0 <= bt["max_drawdown_pct"] <= 100
    assert bt["min_equity_pnl"] <= 0
    assert bt["total_fees"] >= 0
    # 旧实现同一夹具回测快照
    assert bt["rounds"] == 9
    assert bt["return_pct"] == pytest.approx(-5.9637559125000115, abs=1e-9)
    assert bt["stop_triggered"] is True
    assert bt["stop_date"] == "2026-05-19"


def test_t_plus_one_blocks_same_day_sell() -> None:
    grid = manual_grid()
    klines = [make_bar("d0", 95, 109, 110, 90)]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 0.0)

    assert bt["buy_count"] == 1
    assert bt["rounds"] == 0
    assert bt["sell_count"] == 0
    assert bt["end_holding"] == 1
    assert bt["end_holding_qty"] == 100


def test_sell_after_t_plus_one_unlocks() -> None:
    grid = manual_grid()
    klines = [
        make_bar("d0", 95, 109, 110, 90),
        make_bar("d1", 109, 110, 111, 108),
    ]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 0.0)

    assert bt["rounds"] == 1
    assert bt["sell_count"] == 1
    assert bt["end_holding"] == 0
    assert bt["net_profit"] > 0


def test_stop_loss_liquidates_and_stops_trading() -> None:
    grid = manual_grid()
    klines = [
        make_bar("d0", 95, 95, 96, 90),
        make_bar("d1", 80, 80, 81, 79),
        make_bar("d2", 75, 75, 76, 74),
    ]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 5.0)

    assert bt["stop_triggered"] is True
    assert bt["stop_date"] == "d1"
    assert bt["stop_fill_price"] == 80
    assert bt["end_holding"] == 0
    assert bt["net_profit"] < 0
    assert bt["realized_trades"] == 1


def test_stop_loss_stops_new_trades_after_trigger() -> None:
    """止损后即使价格再次穿越买档也不再买入。"""
    grid = manual_grid()
    klines = [
        make_bar("d0", 95, 95, 96, 90),
        make_bar("d1", 80, 80, 81, 79),
        make_bar("d2", 70, 120, 121, 69),
        make_bar("d3", 120, 119, 122, 118),
    ]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 5.0)

    assert bt["stop_triggered"] is True
    assert bt["buy_count"] == 1  # 只有 d0 的买入，止损后不再新开
    assert bt["end_holding"] == 0


def test_minimum_commission_is_applied() -> None:
    grid = manual_grid(capital=100_000, shares=100, levels=[9.0, 10.0, 11.0])
    klines = [
        make_bar("d0", 9.5, 10.4, 10.4, 9),
        make_bar("d1", 10.5, 10.5, 10.6, 10.5),
    ]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 0.0)

    assert bt["rounds"] == 1
    assert bt["total_fees"] >= 10.5
    assert bt["net_profit"] == pytest.approx(139.475, abs=0.01)


def test_initial_position_cost_is_deducted() -> None:
    grid = manual_grid()
    klines = [make_bar("d0", 95, 95, 96, 90)]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.3, 0.0)

    assert bt["init_cost"] > 0
    assert abs((bt["end_cash"] + bt["end_holding_value"]) - (100_000 + bt["net_profit"])) < 1e-6


def test_zero_shares_returns_empty_backtest() -> None:
    grid = manual_grid(shares=0)
    bt = ge.run_backtest([make_bar("d0", 95, 95, 96, 90)], grid, 0.025, 5.0, 0.0, 5.0)
    assert bt["rounds"] == 0
    assert bt["equity_curve"] == []


def test_stop_loss_disabled_never_triggers() -> None:
    grid = manual_grid()
    klines = [
        make_bar("d0", 95, 95, 96, 90),
        make_bar("d1", 80, 80, 81, 79),
    ]

    bt = ge.run_backtest(klines, grid, 0.025, 5.0, 0.0, 0.0)

    assert bt["stop_triggered"] is False
    assert bt["stop_price"] == 0.0
    assert bt["end_holding"] == 1


def test_core_backtest_converged_with_backtest5m_engine() -> None:
    from finhub.backtest5m import engine as bt5m_engine
    from finhub.core import backtest as core_bt

    assert core_bt.commission is bt5m_engine.commission
    assert core_bt.round_trip_cost_pct is bt5m_engine.round_trip_cost_pct
    assert core_bt.STAMP_TAX == bt5m_engine.STAMP_TAX
    rules = core_bt.resolve_trade_rules("300750")
    assert rules["board"] == "chinext"
    assert rules["price_limit_pct"] == 19.9
