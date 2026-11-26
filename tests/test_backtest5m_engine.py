from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import bar, make_grid  # noqa: E402

from finhub.backtest5m import engine  # noqa: E402


def run(klines, *, levels=(10.0, 11.0, 12.0), capital=10_000.0, shares=100,
        fee=0.0, min_fee=0.0, stop=0.0, slippage=0.0, max_positions=0):
    return engine.run_backtest(
        klines,
        make_grid(list(levels), capital=capital, shares=shares),
        fee,
        min_fee,
        init_position_pct=0.0,
        stop_loss_pct=stop,
        slippage_pct=slippage,
        max_positions=max_positions,
    )


TWO_DAY_BUY_AND_GAP_SELL = [
    # 第 1 天：从 10.4 跌到 10.0，在 10 元档买入
    bar("2024-01-02", "09:35", 10.4, 10.5, 9.9, 10.0),
    # 第 1 天稍后冲到 11.5，但 T+1 不允许当日卖出
    bar("2024-01-02", "10:00", 10.0, 11.5, 10.0, 11.2),
    # 第 2 天跳空高开在 11 元目标价之上，按开盘价卖出
    bar("2024-01-03", "09:35", 11.2, 11.6, 11.1, 11.4),
]


def test_t_plus_one_blocks_same_day_sell():
    day1_only = run(TWO_DAY_BUY_AND_GAP_SELL[:2])
    assert day1_only["buy_count"] == 1
    assert day1_only["sell_count"] == 0
    assert day1_only["end_holding_qty"] == 100

    full = run(TWO_DAY_BUY_AND_GAP_SELL)
    assert full["buy_count"] == 1
    assert full["sell_count"] == 1
    sells = [trade for trade in full["trades"] if trade["side"] == "sell"]
    assert len(sells) == 1
    assert sells[0]["trading_day"] == "2024-01-03"
    assert sells[0]["price"] == pytest.approx(11.2)


def test_cash_constraint_skips_unaffordable_buy():
    result = run(
        [bar("2024-01-02", "09:35", 11.5, 11.6, 9.9, 10.0)],
        capital=1_500.0,
        fee=0.025,
        min_fee=5.0,
    )
    assert result["buy_count"] == 1
    assert result["skipped_buys"] == 1
    assert result["end_cash"] >= 0
    assert result["end_cash"] == pytest.approx(1_500.0 - 1_100.0 - 5.0)


def test_min_commission_and_stamp_tax():
    result = run(
        TWO_DAY_BUY_AND_GAP_SELL,
        fee=0.025,
        min_fee=5.0,
    )
    # 买入 1000 元佣金 5；卖出 1120 元佣金 5 + 印花税 0.56
    assert result["total_fees"] == pytest.approx(10.56)
    assert result["realized_pnl"] == pytest.approx(1_120.0 - 5.0 - 0.56 - 1_000.0 - 5.0)
    assert result["realized_pnl"] == pytest.approx(109.44)
    assert result["realized_trades"] == 1
    assert result["win_count"] == 1


def test_gap_sell_uses_open_price():
    result = run(TWO_DAY_BUY_AND_GAP_SELL)
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert sells[0]["reason"] == "grid_gap"
    assert sells[0]["price"] == pytest.approx(11.2)


def test_stop_loss_intraday_respects_t_plus_one():
    bars = [
        bar("2024-01-02", "09:35", 10.4, 10.5, 9.9, 10.0),   # 买入 10
        bar("2024-01-02", "10:00", 10.05, 10.1, 9.0, 9.2),    # 盘中破 9.5 止损，当日不可卖
        bar("2024-01-03", "09:35", 9.3, 9.4, 9.2, 9.3),       # 次日开盘清仓
        bar("2024-01-04", "09:35", 9.0, 9.2, 8.0, 8.5),       # 已停止交易，不应再买
    ]
    result = run(bars, stop=5.0)
    assert result["stop_triggered"] is True
    assert result["stop_price"] == pytest.approx(9.5)
    assert result["stop_fill_price"] == pytest.approx(9.5)
    assert result["trading_days"] == 3
    assert result["buy_count"] == 1
    assert result["sell_count"] == 1
    assert result["end_holding_qty"] == 0
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert sells[0]["reason"] == "stop_liquidation"
    assert sells[0]["trading_day"] == "2024-01-03"
    assert sells[0]["price"] == pytest.approx(9.3)


def test_stop_loss_gap_open_liquidates_at_open():
    bars = [
        bar("2024-01-02", "09:35", 10.4, 10.5, 9.9, 10.0),
        bar("2024-01-03", "09:35", 9.0, 9.1, 8.9, 9.0),
        bar("2024-01-04", "09:35", 9.0, 9.2, 8.0, 8.5),
    ]
    result = run(bars, stop=5.0)
    assert result["stop_triggered"] is True
    assert result["stop_fill_price"] == pytest.approx(9.0)
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert sells[0]["price"] == pytest.approx(9.0)
    assert result["buy_count"] == 1  # 停止交易后不再买入
    assert result["sell_count"] == 1


def test_equity_identity_with_open_position():
    bars = [
        bar("2024-01-02", "09:35", 10.4, 10.5, 9.9, 10.0),  # 买入 100 @10
        bar("2024-01-03", "09:35", 10.2, 10.6, 10.1, 10.5),  # 未到 11，继续持有
    ]
    result = run(bars)
    assert result["end_holding_qty"] == 100
    assert result["end_holding_value"] == pytest.approx(1_050.0)
    assert result["end_cash"] + result["end_holding_value"] == pytest.approx(
        10_000.0 + result["net_profit"]
    )
    assert result["realized_pnl"] + result["unrealized_pnl"] == pytest.approx(
        result["net_profit"]
    )
    assert result["equity_curve"][-1]["equity"] == pytest.approx(
        result["end_cash"] + result["end_holding_value"], abs=0.01
    )
    assert result["max_drawdown_pct"] >= 0
    assert all(math.isfinite(point["equity"]) for point in result["equity_curve"])


def test_max_positions_limits_simultaneous_grids():
    result = run(
        [bar("2024-01-02", "09:35", 11.5, 11.6, 8.5, 9.0)],
        levels=(9.0, 10.0, 11.0, 12.0),
        capital=100_000.0,
        max_positions=1,
    )
    assert result["buy_count"] == 1
    assert result["max_holding_cnt"] == 1
    assert result["skipped_buys"] == 2


def test_slippage_applied_to_both_sides():
    result = run(TWO_DAY_BUY_AND_GAP_SELL, slippage=0.5)
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert buys[0]["price"] == pytest.approx(10.0 * 1.005)
    assert sells[0]["price"] == pytest.approx(11.2 * 0.995)
    assert result["net_profit"] < run(TWO_DAY_BUY_AND_GAP_SELL)["net_profit"]


def test_invalid_grid_returns_empty_result():
    result = engine.run_backtest(
        [bar("2024-01-02", "09:35", 10.0, 10.1, 9.9, 10.0)],
        make_grid([10.0], capital=10_000.0),
        0.0,
    )
    assert result["rounds"] == 0
    assert result["equity_curve"] == []
    assert result["trades"] == []
