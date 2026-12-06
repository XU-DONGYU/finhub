"""A 股交易规则黄金用例：T+1、费用、印花税、涨跌停、滑点。

这些用例是 RQAlpha 日线对齐前的“规则标尺”：任何引擎改动导致
T+1 / 费用 / 涨跌停语义变化，都会在这里立刻失败。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from finhub.backtest5m import engine  # noqa: E402

GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


def _bar(
    day: str, hhmm: str, o: float, h: float, low: float, c: float, *, volume: float = 1_000_000.0
) -> dict:
    return {
        "timestamp": f"{day} {hhmm}:00",
        "trading_day": day,
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": volume,
        "amount": 100_000_000.0,
    }


def _run(bars: list[dict], **kwargs) -> dict:
    return engine.run_backtest(bars, dict(GRID), 0.025, 5.0, **kwargs)


def _assert_t_plus_one(trades: list[dict]) -> None:
    """逐笔校验 T+1：每笔卖出的交易日必须晚于同档位最近一次买入日。

    不能只比较 ``min(buy_days)``：若 day1、day2 都有买入，day3 卖出时
    ``day3 > min(day1, day2)`` 恒成立，会掩盖「day2 买入当日卖出」的违规。
    引擎同一档位最多持有一格，因此按 ``level_index`` 找到卖出前最近一次
    同档位买入，即可定位该笔卖出对应的持仓批次。
    """
    buys_by_level: dict[int, list[dict]] = {}
    for trade in trades:
        if trade["side"] == "buy":
            buys_by_level.setdefault(trade["level_index"], []).append(trade)

    for sell in (trade for trade in trades if trade["side"] == "sell"):
        prior_buys = [
            buy
            for buy in buys_by_level.get(sell["level_index"], [])
            if buy["timestamp"] < sell["timestamp"]
        ]
        assert prior_buys, (
            f"卖出缺少同档位买入记录：level={sell['level_index']} "
            f"day={sell['trading_day']}"
        )
        latest_buy = max(prior_buys, key=lambda buy: buy["timestamp"])
        assert sell["trading_day"] > latest_buy["trading_day"], (
            "T+1 被破坏："
            f"level={sell['level_index']} 于 {latest_buy['trading_day']} 买入，"
            f"却在 {sell['trading_day']} 卖出"
        )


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
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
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
    assert buys, "应先买入再验证 T+1"
    _assert_t_plus_one(result["trades"])
    assert all(trade["price"] >= 100.0 for trade in day2_sells)


def test_t_plus_one_checker_rejects_same_day_buy_sell():
    """自检逐笔配对逻辑：同日同档位买卖必须被识别为 T+1 违规。"""
    trades = [
        {
            "side": "buy",
            "level_index": 0,
            "trading_day": "2024-01-02",
            "timestamp": "2024-01-02 09:35:00",
        },
        {
            "side": "sell",
            "level_index": 0,
            "trading_day": "2024-01-02",
            "timestamp": "2024-01-02 10:00:00",
        },
    ]
    with pytest.raises(AssertionError, match=r"T\+1 被破坏"):
        _assert_t_plus_one(trades)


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


def test_min_fee_surcharge_breakdown_and_identity():
    """按费率佣金与最低佣金补足差额可拆解，且实收佣金恒等于二者之和。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, stop_loss_pct=0.0)
    trades = [trade for trade in result["trades"] if trade["side"] in {"buy", "sell"}]
    assert trades, "该场景应有成交，才能验证费用拆解"

    fee_rate = 0.025
    expected_rate = sum(trade["amount"] * fee_rate / 100.0 for trade in trades)
    expected_surcharge = sum(
        max(trade["amount"] * fee_rate / 100.0, 5.0)
        - trade["amount"] * fee_rate / 100.0
        for trade in trades
    )
    actual_commission = sum(
        max(trade["amount"] * fee_rate / 100.0, 5.0) for trade in trades
    )

    assert result["min_fee_trades"] == len(trades), "每笔万元级成交都应触发最低佣金"
    assert result["rate_commission"] == pytest.approx(expected_rate)
    assert result["min_fee_surcharge"] == pytest.approx(expected_surcharge)
    assert actual_commission == pytest.approx(
        result["rate_commission"] + result["min_fee_surcharge"]
    )
    assert result["total_fees"] == pytest.approx(
        actual_commission
        + sum(trade["stamp_tax"] + trade["transfer_fee"] for trade in trades)
    )
    assert result["min_fee_surcharge_pct"] == pytest.approx(
        result["min_fee_surcharge"] / result["total_fees"] * 100.0
    )

    # 每格 1000 股（约 10 万元）时佣金按费率计，补足差额应为 0。
    big_grid = dict(GRID)
    big_grid["shares_per_grid"] = 1000
    big_result = engine.run_backtest(
        bars, big_grid, fee_rate, 5.0, stop_loss_pct=0.0
    )
    big_trades = [
        trade for trade in big_result["trades"] if trade["side"] in {"buy", "sell"}
    ]
    assert big_trades
    assert big_result["min_fee_surcharge"] == 0.0
    assert big_result["min_fee_trades"] == 0
    assert big_result["min_fee_surcharge_pct"] == 0.0
    assert big_result["rate_commission"] == pytest.approx(
        sum(trade["amount"] * fee_rate / 100.0 for trade in big_trades)
    )


def test_empty_backtest_exposes_zero_fee_breakdown():
    result = engine.run_backtest([], dict(GRID), 0.025, 5.0)
    assert result["rate_commission"] == 0.0
    assert result["min_fee_surcharge"] == 0.0
    assert result["min_fee_trades"] == 0
    assert result["min_fee_surcharge_pct"] == 0.0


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


def test_limit_down_locked_flat_bar_blocks_stop_liquidation():
    """一字跌停（high==low）时即使开盘已跌破止损线也不能清仓，开板后才成交。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        # 前收 95 → 85.5 为 -10% 一字跌停；开盘已在止损线 85.5 下方
        _bar("2024-01-03", "09:35", 85.5, 85.5, 85.5, 85.5),
        # 次日开板 84，低于止损线，允许清仓
        _bar("2024-01-04", "09:35", 84.0, 85.0, 83.0, 84.0),
    ]
    result = _run(bars, stop_loss_pct=5.0, price_limit_pct=10.0)
    day2_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]
    assert day2_sells == [], "一字跌停日不应触发止损清仓"
    assert "2024-01-03" in result["limit_locked_days"]
    day3_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-04"
    ]
    assert day3_sells, "开板首日应允许止损清仓"
    # 封死期间没有进入 trading_stopped，开板后按普通止损单处理。
    assert day3_sells[0]["reason"] == "stop"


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


def test_etf_sell_has_zero_stamp_tax_and_transfer_fee():
    """ETF 卖出免印花税与过户费；沪深股票按单边 0.001% 计过户费。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    etf_res = _run(bars, stop_loss_pct=0.0, stamp_tax_rate=0.0, transfer_fee_pct=0.0)
    sells = [t for t in etf_res["trades"] if t["side"] == "sell"]
    assert sells
    assert all(t["stamp_tax"] == 0.0 for t in sells)
    assert all(t["transfer_fee"] == 0.0 for t in etf_res["trades"])

    sh_res = _run(bars, stop_loss_pct=0.0, stamp_tax_rate=0.0005, transfer_fee_pct=0.001)
    assert all(t["transfer_fee"] > 0.0 for t in sh_res["trades"])


def test_transfer_fee_is_charged_per_side_at_0_001_pct():
    """沪深股票过户费为单边 0.001%：买入、卖出各按成交额收一次，往返 0.002%。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(
        bars,
        stop_loss_pct=0.0,
        stamp_tax_rate=0.0005,
        transfer_fee_pct=0.001,
    )
    trades = result["trades"]
    rate = 0.001 / 100.0

    # 引擎内部：xfer = fill * shares * rate，成交明细再 round(xfer, 4)；
    # 明细 price 已按 4 位取整，测试数据无滑点，因此可以精确复算到 4 位。
    # 这里必须用精确相等（而不是 abs=1e-4 的宽近似），否则「按 amount 计费」
    # 与「按 price×shares 计费」两种口径都会被放过。
    for side in ("buy", "sell"):
        side_trades = [trade for trade in trades if trade["side"] == side]
        assert side_trades, f"应存在 {side} 侧成交"
        for trade in side_trades:
            expected = round(trade["price"] * trade["shares"] * rate, 4)
            assert trade["transfer_fee"] == expected
            assert trade["transfer_fee"] > 0.0, f"{side} 侧应按成交额计过户费"

    # 直接复现 QA 的 33333.33 元舍入场景：引擎按未取整 fill 计费后再保留 4 位，
    # 因此 33333.33×0.001% = 0.3333333 → 0.3333，不能被明细里 2 位金额带偏。
    fractional_grid = {
        "capital": 100_000.0,
        "shares_per_grid": 100,
        "levels": [300.0, 333.3333, 366.6666, 400.0],
        "gap_pct": 10.0,
    }
    fractional_res = engine.run_backtest(
        [
            _bar("2024-01-02", "09:35", 333.3333, 333.3333, 300.0, 300.0),
            _bar("2024-01-03", "09:35", 400.0, 400.0, 390.0, 395.0),
        ],
        fractional_grid,
        0.025,
        5.0,
        stop_loss_pct=0.0,
        stamp_tax_rate=0.0,
        transfer_fee_pct=0.001,
    )
    fractional_buy = next(
        trade
        for trade in fractional_res["trades"]
        if trade["side"] == "buy" and abs(trade["level_price"] - 333.3333) < 1e-6
    )
    assert fractional_buy["amount"] == pytest.approx(33_333.33, abs=0.01)
    # 33333.33 × 0.001% = 0.3333333 → 0.3333；精确断言到 4 位，避免 1e-4 宽近似。
    assert fractional_buy["transfer_fee"] == pytest.approx(0.3333, abs=1e-9)

    # 佣金 25×2 + 过户费 1×2 = 52 元 / 10 万 = 0.052%（不含印花税）。
    round_trip = engine.round_trip_cost_pct(
        100_000.0, 0.025, 5.0, stamp_tax_rate=0.0, transfer_fee_pct=0.001
    )
    assert round_trip == pytest.approx(0.052)

    # 最低佣金分支：1 万元 × 0.025% = 2.5 元 < 5 元最低，佣金取 5×2=10 元；
    # 过户费 1 万 × 0.001% × 2 = 0.2 元；合计 10.2 / 1 万 = 0.102%。
    assert engine.commission(10_000.0, 0.025, 5.0) == pytest.approx(5.0)
    min_fee_round_trip = engine.round_trip_cost_pct(
        10_000.0, 0.025, 5.0, stamp_tax_rate=0.0, transfer_fee_pct=0.001
    )
    assert min_fee_round_trip == pytest.approx(0.102)


def test_st_explicit_5pct_limit_locks_minus_5pct_one_word_bar():
    """ST 由调用方显式传 5%：-5% 一字板被锁死且不成交；主板默认 9.9% 则不锁。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", "09:35", 95.0, 95.0, 95.0, 95.0),
    ]
    st_res = _run(bars, stop_loss_pct=0.0, price_limit_pct=5.0)
    assert "2024-01-03" in st_res["limit_locked_days"]
    assert not any(
        trade["trading_day"] == "2024-01-03" for trade in st_res["trades"]
    ), "ST 一字跌停日不应产生任何成交"

    # 正反对照：同样 -5% 的一字板在主板 9.9% 阈值下不锁死，应正常击穿 100/95 档买入。
    board_res = _run(bars, stop_loss_pct=0.0, price_limit_pct=9.9)
    assert "2024-01-03" not in board_res["limit_locked_days"]
    assert any(
        trade["trading_day"] == "2024-01-03" for trade in board_res["trades"]
    ), "9.9% 阈值下 -5% 一字板不应被锁死"


def test_limit_down_blocks_open_stop_liquidation():
    """开盘跌停跌破止损线时无法按开盘价强平，待次日开板后再清仓。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 94.0, 95.0),
        _bar("2024-01-02", "14:55", 95.0, 96.0, 94.0, 95.0),
        # 前收 95 -> -10% 跌停价 85.5；开盘 85.5 跌停（非一字板，日内略撬板但开盘即跌停）
        _bar("2024-01-03", "09:35", 85.5, 86.0, 85.5, 85.5),
        # 次日开板回升至 87 -> 执行 stop_liquidation
        _bar("2024-01-04", "09:35", 87.0, 88.0, 86.5, 87.5),
    ]
    res = _run(bars, stop_loss_pct=3.0, price_limit_pct=10.0)
    assert res["stop_triggered"] is True
    day3_sells = [t for t in res["trades"] if t["side"] == "sell" and t["trading_day"] == "2024-01-03"]
    day4_sells = [t for t in res["trades"] if t["side"] == "sell" and t["trading_day"] == "2024-01-04"]
    assert day3_sells == [], "开盘跌停不应在当日强平"
    assert day4_sells and day4_sells[0]["reason"] == "stop_liquidation"


def test_instrument_trade_rules_inference():
    from finhub.backtest5m import service

    etf = service._instrument_trade_rules("sh.510300")
    assert etf["asset"] == "etf" and etf["stamp_tax_rate"] == 0.0 and etf["tick_size"] == 0.001
    cb = service._instrument_trade_rules("sh.118061")
    assert cb["asset"] == "cb" and cb["stamp_tax_rate"] == 0.0 and cb["tick_size"] == 0.001
    sh_stock = service._instrument_trade_rules("sh.600519")
    assert sh_stock["asset"] == "stock" and sh_stock["transfer_fee_pct"] == 0.001 and sh_stock["tick_size"] == 0.01
    sz_stock = service._instrument_trade_rules("sz.000001")
    assert sz_stock["asset"] == "stock" and sz_stock["transfer_fee_pct"] == 0.001 and sz_stock["tick_size"] == 0.01


def test_fast_trial_mode_matches_full_metrics():
    """轻量寻优模式（record_trades=False, daily_equity_only=True）指标与全量模式完全一致。"""
    from finhub.backtest5m import metrics

    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 96.0, 92.0, 94.0),
        _bar("2024-01-03", "09:35", 94.0, 108.0, 93.0, 106.0),
        _bar("2024-01-03", "14:55", 106.0, 109.0, 104.0, 107.0),
    ]
    full = _run(bars, stop_loss_pct=0.0)
    fast = _run(bars, stop_loss_pct=0.0, record_trades=False, daily_equity_only=True)
    assert fast["trades"] == []
    assert len(fast["equity_curve"]) == 2
    assert fast["net_profit"] == full["net_profit"]
    assert fast["max_drawdown_pct"] == full["max_drawdown_pct"]
    assert fast["total_fees"] == full["total_fees"]
    assert metrics.compute_metrics(fast, 100_000.0) == metrics.compute_metrics(full, 100_000.0)


def test_single_lot_auto_capital_and_auto_base_from_price():
    """单网格固定 100 股、手动上下限、按需自动算资金，以及按开盘价自动建底仓。"""
    from finhub.backtest5m import grid as grid_mod

    daily = [
        {"trading_day": f"2024-01-{i:02d}", "open": 10.0, "high": 10.4, "low": 9.6, "close": 10.0}
        for i in range(1, 25)
    ]
    g = grid_mod.build_grid(
        daily,
        capital=0.0,
        k=0.7,
        fee_pct=0.025,
        min_fee=5.0,
        lower_override=9.0,
        upper_override=11.0,
        single_lot=True,
        auto_capital=True,
        tick_size=0.01,
    )
    assert g["shares_per_grid"] == 100
    assert g["lower"] == 9.0
    assert g["upper"] == 11.0
    assert g["capital"] > 0

    bars = [
        _bar("2024-02-01", "09:35", 10.0, 10.2, 9.9, 10.1),
        _bar("2024-02-02", "09:35", 10.1, 11.1, 10.0, 11.0),
    ]
    res = engine.run_backtest(
        bars,
        g,
        0.025,
        5.0,
        stop_loss_pct=0.0,
        auto_base_from_price=True,
    )
    init_buys = [t for t in res["trades"] if t["reason"] == "init_grid"]
    expected_base_cnt = sum(1 for lv in g["levels"][:-1] if lv >= 10.0)
    assert len(init_buys) == expected_base_cnt
    assert all(t["shares"] == 100 for t in init_buys)
    sells = [t for t in res["trades"] if t["side"] == "sell"]
    assert len(sells) == expected_base_cnt


def test_band_mode_pct250_filters_outlier_and_median_atr():
    """250日分位箱体抗单日极值毛刺；中位数±3ATR 按波动自适应。"""
    from finhub.backtest5m import grid as grid_mod

    daily = [
        {"trading_day": f"2024-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
         "open": 10.0, "high": 10.5, "low": 9.5, "close": 10.0 + (i % 5 - 2) * 0.25}
        for i in range(80)
    ]
    # 注入单日极端插针毛刺
    daily[-10]["high"] = 18.0
    daily[-10]["low"] = 6.0

    g_hl = grid_mod.build_grid(daily, capital=100_000, k=0.7, band_mode="60d_hl")
    g_pct = grid_mod.build_grid(daily, capital=100_000, k=0.7, band_mode="pct_250")
    g_atr = grid_mod.build_grid(daily, capital=100_000, k=0.7, band_mode="median_atr")

    assert g_pct["band_mode"] == "pct_250"
    assert g_pct["range_source"] == "250d_p15_p85"
    assert g_pct["upper"] < g_hl["upper"], "分位箱体应不受单日极值插针影响"
    assert g_atr["band_mode"] == "median_atr"
    assert g_atr["range_source"] == "median_3atr"
    assert g_atr["lower"] < g_atr["upper"]


def test_intraday_limit_down_blocks_stop_liquidation():
    """盘中跌破止损线且 stop_price <= 跌停价时，不允许在跌停价强平，待次日开板再清算。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 94.0, 95.0),
        _bar("2024-01-02", "14:55", 95.0, 96.0, 94.0, 95.0),
        # 前收 95 -> -10% 跌停价 85.5；止损线 90*0.95=85.5 <= 85.5，盘中砸到跌停价触发止损但无法成交
        _bar("2024-01-03", "09:35", 88.0, 88.5, 85.5, 85.5),
        # 次日开板回升到 87 -> 执行 stop_liquidation
        _bar("2024-01-04", "09:35", 87.0, 88.0, 86.5, 87.5),
    ]
    res = _run(bars, stop_loss_pct=5.0, price_limit_pct=10.0)
    assert res["stop_triggered"] is True
    day3_sells = [t for t in res["trades"] if t["side"] == "sell" and t["trading_day"] == "2024-01-03"]
    day4_sells = [t for t in res["trades"] if t["side"] == "sell" and t["trading_day"] == "2024-01-04"]
    assert day3_sells == [], "盘中跌停价以下不应强平"
    assert day4_sells and day4_sells[0]["reason"] == "stop_liquidation"


def test_single_lot_unbounds_default_max_positions():
    """single_lot=True 且未显式传 max_positions 时，应默认不限制持仓格数。"""
    from finhub.backtest5m import service

    cfg = service.resolve_run_params({"single_lot": True})
    assert cfg["max_positions"] == 0
    cfg_explicit = service.resolve_run_params({"single_lot": True, "max_positions": 5})
    assert cfg_explicit["max_positions"] == 5


def test_cb_t_plus_0_and_lot_size_10():
    """可转债应遵循 T+0 当日可卖与 10 张一手规则，且免印花税与过户费。"""
    from finhub.backtest5m import service

    cb_rules = service._instrument_trade_rules("113050")
    assert cb_rules["asset"] == "cb"
    assert cb_rules["lot_size"] == 10
    assert cb_rules["t_plus"] == 0
    assert cb_rules["stamp_tax_rate"] == 0.0
    assert cb_rules["default_limit_pct"] == 19.9

    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 89.0, 92.0),
        _bar("2024-01-02", "10:00", 92.0, 101.0, 91.5, 100.5),
    ]
    grid = {
        "capital": 100_000.0,
        "shares_per_grid": 10,
        "levels": [90.0, 100.0, 110.0],
        "gap_pct": 10.0,
    }
    res_t0 = engine.run_backtest(bars, grid, 0.025, 0.0, stop_loss_pct=0.0, t_plus=0, stamp_tax_rate=0.0)
    assert res_t0["buy_count"] >= 1 and res_t0["sell_count"] >= 1, "T+0 应允许当日买入后当日卖出"
    res_t1 = engine.run_backtest(bars, grid, 0.025, 0.0, stop_loss_pct=0.0, t_plus=1, stamp_tax_rate=0.0)
    assert res_t1["sell_count"] == 0, "T+1 不应允许当日卖出"


def test_zero_volume_suspended_bar_does_not_trade():
    """停牌/无成交 bar（volume=0）只记录权益，不撮合买卖。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        # 若按价格路径撮合，这根 bar 会从 95 拉到 110，触发 100/105 两档卖出；
        # volume=0 表示停牌，必须跳过。
        _bar("2024-01-03", "09:35", 95.0, 110.0, 95.0, 108.0, volume=0.0),
        _bar("2024-01-04", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, stop_loss_pct=0.0)
    day2_trades = [
        trade for trade in result["trades"] if trade["trading_day"] == "2024-01-03"
    ]
    assert day2_trades == [], "停牌日不应产生成交"
    assert result["buy_count"] == 3
    assert result["sell_count"] == 3
    assert result["equity_curve"][1]["trading_day"] == "2024-01-03"
    assert any(
        trade["side"] == "sell" and trade["trading_day"] == "2024-01-04"
        for trade in result["trades"]
    ), "复牌次日应恢复撮合"


def test_zero_volume_bar_blocks_stop_liquidation():
    """停牌 bar 即使开盘已跌破止损线，也不能撮合；复牌后才允许清仓。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        # 开盘 80 已低于止损线 85.5（网格下轨 90 × 95%），但 volume=0 必须跳过。
        _bar("2024-01-03", "09:35", 80.0, 81.0, 79.0, 80.0, volume=0.0),
        _bar("2024-01-04", "09:35", 80.0, 81.0, 79.0, 80.0),
    ]
    result = _run(bars, stop_loss_pct=5.0)
    day2_trades = [
        trade for trade in result["trades"] if trade["trading_day"] == "2024-01-03"
    ]
    assert day2_trades == [], "停牌日不应触发止损清仓"
    day3_sells = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-04"
    ]
    assert len(day3_sells) == 3, "复牌首日应清掉 3 格持仓"
    assert all(trade["reason"] == "stop" for trade in day3_sells)
    assert all(trade["price"] == pytest.approx(80.0) for trade in day3_sells)


def test_missing_volume_field_keeps_legacy_matching():
    """历史调用方不传 volume 时保持原有撮合行为，不能被停牌判断误伤。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 95.0, 110.0, 95.0, 108.0),
    ]
    for bar in bars:
        bar.pop("volume")
    result = _run(bars, stop_loss_pct=0.0)
    assert result["buy_count"] == 3
    assert any(
        trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
        for trade in result["trades"]
    ), "缺省 volume 时应按正常 bar 撮合"


def test_stop_liquidation_applies_slippage_once():
    """跳空跌破止损线时，止损价与滑点同时生效，且每笔只计一次费用。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        # 止损线锚定网格下轨 90 × (1-5%) = 85.5；次日开盘 80 直接跳空破网。
        _bar("2024-01-03", "09:35", 80.0, 81.0, 79.0, 80.0),
    ]
    result = _run(bars, stop_loss_pct=5.0, slippage_pct=1.0)
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert len(buys) == 3 and len(sells) == 3, "应有 3 格买入、3 格止损卖出"
    assert all(trade["reason"] == "stop" for trade in sells)
    # 卖出参考价 80，滑点 1% 后成交 79.2；stop_fill_price 记录滑点前参考价。
    assert all(trade["price"] == pytest.approx(80.0 * 0.99) for trade in sells)
    assert all(trade["shares"] == 100 for trade in sells)
    assert result["stop_fill_price"] == pytest.approx(80.0)

    # 每笔卖出金额 79.2 × 100 = 7920：佣金 5（最低）、印花税 3.96、过户费 0。
    sell_fee = engine.commission(7920.0, 0.025, 5.0)
    sell_stamp = 7920.0 * engine.STAMP_TAX
    assert sell_fee == pytest.approx(5.0)
    assert all(trade["fee"] == pytest.approx(sell_fee) for trade in sells)
    assert all(trade["stamp_tax"] == pytest.approx(sell_stamp) for trade in sells)
    assert all(trade["transfer_fee"] == 0.0 for trade in sells)
    # 买入 3×5 元 + 卖出 3×(5+3.96) 元，费用只能在成交时累计一次。
    assert result["total_fees"] == pytest.approx(3 * 5.0 + 3 * (sell_fee + sell_stamp))
