"""A 股交易规则黄金用例：T+1、费用、印花税、涨跌停、滑点。

这些用例是 RQAlpha 日线对齐前的“规则标尺”：任何引擎改动导致
T+1 / 费用 / 涨跌停语义变化，都会在这里立刻失败。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from finhub.backtest5m import engine  # noqa: E402

GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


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


def _run(bars: list[dict], **kwargs) -> dict:
    return engine.run_backtest(bars, dict(GRID), 0.025, 5.0, **kwargs)


# ---------------------------------------------------------------- T+1

def test_same_day_buy_cannot_be_sold():
    """当日买入的仓位当日不可卖出（T+1），次日才能成交。"""
    bars = [
        # 第一天：下跌击穿 100 / 95 / 90 三档 → 买入
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        # 同日随后拉起，穿越卖出价 100 / 105 → 受 T+1 限制，不允许卖
        _bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        # 次日：开盘 108 高于 105 目标价 → 可卖
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, stop_loss_pct=0.0)
    day1_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-02"
    ]
    assert day1_sells == [], "T+1 被破坏：当日买入的仓位当日被卖出"
    day2_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]
    assert day2_sells, "次日应该可以卖出"
    assert all(trade["price"] >= 100.0 for trade in day2_sells)


# ---------------------------------------------------------------- 费用

def test_commission_min_fee_and_rate():
    assert engine.commission(1_000.0, 0.025, 5.0) == 5.0, "小额按最低佣金 5 元"
    assert engine.commission(100_000.0, 0.025, 5.0) == 25.0, "大额按万 2.5"
    assert engine.commission(0.0, 0.025, 5.0) == 0.0


def test_round_trip_cost_includes_sell_stamp_tax():
    # 10 万：买入佣金 25 + 卖出佣金 25 + 印花税 50 = 100 元 → 0.1%
    assert engine.STAMP_TAX == 0.0005
    assert abs(engine.round_trip_cost_pct(100_000.0, 0.025, 5.0) - 0.1) < 1e-9


def test_buy_has_no_stamp_tax_and_sell_has_stamp_tax():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, stop_loss_pct=0.0)
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert buys and sells
    assert all(trade["stamp_tax"] == 0.0 for trade in buys)
    for trade in sells:
        expected = round(trade["amount"] * engine.STAMP_TAX, 4)
        assert abs(trade["stamp_tax"] - expected) < 1e-6


def test_min_fee_is_applied_per_trade():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
    ]
    result = _run(bars, stop_loss_pct=0.0)
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
    assert buys
    # 每格 100 股 × 100 元 = 1 万元，万 2.5 = 2.5 元 < 最低 5 元
    assert all(trade["fee"] == 5.0 for trade in buys)


# ---------------------------------------------------------------- 滑点

def test_slippage_moves_buy_and_sell_fills():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, stop_loss_pct=0.0, slippage_pct=1.0)
    buy = next(trade for trade in result["trades"] if trade["side"] == "buy")
    sell = next(trade for trade in result["trades"] if trade["side"] == "sell")
    assert buy["price"] > buy["level_price"], "买入价应加上滑点"
    # 次日开盘 108 已高于目标价，跳空按开盘价卖出；滑点后 = 108 × (1 - 1%)
    assert abs(sell["price"] - 108.0 * 0.99) < 1e-6
    assert sell["price"] < 108.0, "卖出价应扣除滑点"


# ---------------------------------------------------------------- 涨跌停

def test_limit_locked_bar_is_not_matched():
    """一字跌停（相对前收 -10% 且 high == low）当天不撮合，买单被跳过。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        # 前收 100 → 90 为 -10% 一字板
        _bar("2024-01-03", "09:35", 90.0, 90.0, 90.0, 90.0),
        _bar("2024-01-03", "09:40", 90.0, 90.0, 90.0, 90.0),
        _bar("2024-01-04", "09:35", 91.0, 92.0, 90.0, 91.0),
    ]
    result = _run(bars, stop_loss_pct=0.0, price_limit_pct=10.0)
    assert result["limit_locked_bars"] == 2
    assert result["limit_locked_days"] == ["2024-01-03"]
    day2_buys = [
        trade
        for trade in result["trades"]
        if trade["side"] == "buy" and trade["trading_day"] == "2024-01-03"
    ]
    assert day2_buys == [], "一字跌停日不应该成交"

    # 关闭涨跌停后，同样的 bar 会击穿 90 档并成交
    unlocked = _run(bars, stop_loss_pct=0.0, price_limit_pct=0.0)
    assert unlocked["limit_locked_bars"] == 0
    assert any(
        trade["side"] == "buy" and trade["trading_day"] == "2024-01-03"
        for trade in unlocked["trades"]
    ), "关闭涨跌停限制后 90 档应成交"


def test_limit_up_locked_bar_is_not_sold():
    """一字涨停日不能卖出（买盘封死），次日解锁后才能卖。"""
    buy_bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 96.0, 94.0, 95.0),
        # 涨停一字板：95 → 104.5 (+10%)
        _bar("2024-01-03", "09:35", 104.5, 104.5, 104.5, 104.5),
        _bar("2024-01-04", "09:35", 106.0, 110.0, 105.0, 109.0),
    ]
    result = _run(buy_bars, stop_loss_pct=0.0, price_limit_pct=10.0)
    day3_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]
    assert day3_sells == [], "一字涨停日不应该卖出"
    assert "2024-01-03" in result["limit_locked_days"]
