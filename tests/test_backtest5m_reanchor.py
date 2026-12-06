"""滚动再锚定（Stage B2）引擎回归：触发时机、无未来函数与换手成本。

测试只调用独立包 ``finhub.backtest5m`` 的纯引擎接口，使用确定性 bar，
不读取真实缓存，也不访问网络。
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from finhub.backtest5m import engine, grid


def _day(index: int) -> str:
    return (date(2024, 1, 1) + timedelta(days=index)).isoformat()


def _daily(count: int, *, start_index: int = 0, close: float = 10.0) -> list[dict]:
    rows: list[dict] = []
    for offset in range(count):
        day = _day(start_index + offset)
        rows.append(
            {
                "trading_day": day,
                "date": day,
                "open": close,
                "high": close * 1.01,
                "low": close * 0.99,
                "close": close,
                "volume": 1_000_000.0,
            }
        )
    return rows


def _intraday(day: str, prices: list[float], *, volume: float = 100_000.0) -> list[dict]:
    rows: list[dict] = []
    for index, price in enumerate(prices):
        rows.append(
            {
                "trading_day": day,
                "timestamp": f"{day} 09:{35 + index * 5:02d}:00",
                "open": price,
                "high": price * 1.001,
                "low": price * 0.999,
                "close": price,
                "volume": volume,
            }
        )
    return rows


def _grid(levels: list[float], *, capital: float = 100_000.0) -> dict:
    return {
        "capital": capital,
        "shares_per_grid": 100,
        "levels": levels,
        "gap_pct": 5.0,
    }


def _builder_params() -> dict:
    return {
        "k": 0.7,
        "fee_pct": 0.0,
        "min_fee": 0.0,
        "slippage_pct": 0.0,
        "stamp_tax_rate": 0.0,
        "transfer_fee_pct": 0.0,
        "tick_size": 0.01,
        "lot_size": 100,
        "band_mode": "60d_hl",
    }


def _fake_grid(levels: list[float], *, capital: float, anchor: float = 12.0) -> dict:
    return {
        "capital": capital,
        "shares_per_grid": 100,
        "levels": levels,
        "lower": levels[0],
        "upper": levels[-1],
        "gap_pct": 3.0,
        "anchor_price": anchor,
        "anchor_date": "2024-02-03",
        "atr14": 0.2,
        "atr_pct": 1.6,
        "range_low": levels[0],
        "range_high": levels[-1],
        "range_source": "test",
        "level_count": len(levels),
        "buy_levels": len(levels) - 1,
        "grid_cost": 100 * anchor,
        "capital_required": 100 * anchor * (len(levels) - 1),
        "capital_utilization_pct": 0.0,
        "capital_constrained": False,
        "round_trip_cost_pct": 0.0,
        "gap_target_pct": 3.0,
        "min_gap_pct": 0.0,
        "max_gap_pct": 8.0,
    }


def test_reanchor_triggers_after_n_days_without_lookahead(monkeypatch):
    """连续 N 个交易日脱离区间后，次日开盘前仅用触发日及之前日线重算。"""
    context = _daily(25, close=10.0)
    break_day = _day(25)
    trigger_day = _day(26)
    exec_day = _day(27)
    poison_day = _day(28)
    daily = context + [
        {**context[-1], "trading_day": break_day, "date": break_day, "close": 12.0},
        {**context[-1], "trading_day": trigger_day, "date": trigger_day, "close": 12.0},
        {**context[-1], "trading_day": exec_day, "date": exec_day, "close": 999.0},
        {**context[-1], "trading_day": poison_day, "date": poison_day, "close": 999.0},
    ]
    inside_day = _day(24)
    bars = (
        _intraday(inside_day, [10.0, 10.0])
        + _intraday(break_day, [12.0, 12.0])
        + _intraday(trigger_day, [12.0, 12.0])
        + _intraday(exec_day, [12.2, 12.4])
        + _intraday(poison_day, [12.4, 12.4])
    )
    captured: list[dict] = []

    def fake_build_grid(daily_bars, *, capital, **kwargs):
        captured.append(
            {
                "days": [str(bar["trading_day"]) for bar in daily_bars],
                "capital": capital,
                "kwargs": kwargs,
            }
        )
        return _fake_grid([10.5, 11.0, 11.5, 12.0], capital=capital)

    monkeypatch.setattr(grid, "build_grid", fake_build_grid)

    result = engine.run_backtest(
        bars,
        _grid([9.0, 10.0, 11.0]),
        0.0,
        0.0,
        stop_loss_pct=0.0,
        reanchor_mode="breakout",
        reanchor_days=2,
        reanchor_cooldown_days=0,
        daily_bars=daily,
        grid_builder_params=_builder_params(),
    )

    assert result["reanchor_count"] == 1
    assert len(captured) == 1
    used_days = captured[0]["days"]
    assert used_days[-1] == trigger_day, "新网格必须只用到触发日及之前的日线"
    assert exec_day not in used_days and poison_day not in used_days
    assert all(day <= trigger_day for day in used_days)
    assert captured[0]["capital"] > 0, "新网格预算应为移网瞬间的全部可用现金"

    event = result["reanchor_events"][0]
    assert event["status"] == "executed"
    assert event["trigger_day"] == trigger_day
    assert event["exec_day"] == exec_day
    assert event["direction"] == "up"
    assert event["old_lower"] == 9.0 and event["old_upper"] == 11.0
    assert event["new_lower"] == 10.5 and event["new_upper"] == 12.0
    assert event["new_anchor"] == pytest.approx(12.0)


def test_reanchor_respects_costs_t_plus_and_equity_invariant(monkeypatch):
    """移网清旧建新计入全部费用、遵守 T+1，并保持两条权益恒等式。"""
    context = _daily(25, close=10.0)
    trigger_day = _day(25)
    exec_day = _day(26)
    daily = context + [
        {**context[-1], "trading_day": trigger_day, "date": trigger_day, "close": 8.8},
    ]
    bars = (
        _intraday(_day(24), [10.0, 10.0, 10.0])
        # 向下脱离区间：触发日收盘 8.8 < lower=9，但未触发止损（stop_loss_pct=0）。
        + _intraday(trigger_day, [9.5, 9.1, 8.8])
        # 执行日盘中冲高：新建底仓受 T+1 限制，当日不能卖出。
        + _intraday(exec_day, [8.5, 10.0, 9.0])
    )

    def fake_build_grid(daily_bars, *, capital, **kwargs):
        return _fake_grid([8.0, 8.5, 9.0, 9.5], capital=capital, anchor=9.0)

    monkeypatch.setattr(grid, "build_grid", fake_build_grid)

    initial = _grid([9.0, 10.0, 10.5, 11.0])
    result = engine.run_backtest(
        bars,
        initial,
        0.025,
        5.0,
        stop_loss_pct=0.0,
        slippage_pct=0.05,
        stamp_tax_rate=0.0005,
        transfer_fee_pct=0.001,
        t_plus=1,
        auto_base_from_price=True,
        reanchor_mode="breakout",
        reanchor_days=1,
        reanchor_cooldown_days=0,
        daily_bars=daily,
        grid_builder_params=_builder_params(),
    )

    assert result["reanchor_count"] == 1
    event = result["reanchor_events"][0]
    assert event["status"] == "executed"
    assert event["base_rebuilt"] is True
    assert result["reanchor_fees"] > 0
    assert result["reanchor_turnover"] > 0
    assert result["reanchor_fees"] == pytest.approx(
        sum(float(item["fees"]) for item in result["reanchor_events"])
    )

    reasons = {str(trade["reason"]) for trade in result["trades"]}
    assert "reanchor_sell" in reasons
    assert "reanchor_buy" in reasons

    # T+1：执行日只能出现移网平旧仓的卖出，新建底仓当日不得卖出。
    exec_sells = [
        trade
        for trade in result["trades"]
        if trade["trading_day"] == exec_day and trade["side"] == "sell"
    ]
    assert exec_sells
    assert all(trade["reason"] == "reanchor_sell" for trade in exec_sells)

    # 权益恒等式：cash + holdings == capital + net_profit，且已实现 + 未实现 == 净利润。
    final_equity = float(result["end_cash"]) + float(result["end_holding_value"])
    assert final_equity == pytest.approx(
        float(initial["capital"]) + float(result["net_profit"]), abs=1e-6
    )
    assert float(result["realized_pnl"]) + float(result["unrealized_pnl"]) == pytest.approx(
        float(result["net_profit"]), abs=1e-6
    )


def test_reanchor_static_mode_keeps_zero_diagnostics():
    """默认静态模式不查日线、不触发移网，诊断字段为 0 / []。"""
    bars = _intraday(_day(0), [10.0, 11.0, 12.0])
    result = engine.run_backtest(bars, _grid([9.0, 10.0, 11.0]), 0.0, 0.0)
    assert result["reanchor_count"] == 0
    assert result["reanchor_fees"] == 0.0
    assert result["reanchor_turnover"] == 0.0
    assert result["reanchor_events"] == []


def test_reanchor_rejects_unknown_mode():
    with pytest.raises(ValueError, match="移网模式"):
        engine.run_backtest(
            _intraday(_day(0), [10.0]),
            _grid([9.0, 10.0, 11.0]),
            0.0,
            0.0,
            reanchor_mode="lookahead",
        )
