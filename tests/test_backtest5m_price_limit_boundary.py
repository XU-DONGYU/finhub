"""一字板边界与自动阈值叠加规则（主板 -9.91% / 创业板 -19.91% / ST / 停牌 / T+1）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from finhub.backtest5m import engine, service  # noqa: E402

GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [80.0, 85.0, 90.0, 95.0, 100.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


def _bar(
    day: str,
    hhmm: str,
    open_: float,
    high: float,
    low: float,
    close: float,
    *,
    volume: float = 1_000_000.0,
) -> dict:
    return {
        "timestamp": f"{day} {hhmm}:00",
        "trading_day": day,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": volume,
        "amount": close * 100_000.0,
    }


def _run(bars: list[dict], code: str, configured=None) -> dict:
    config = service.resolve_run_params({"price_limit_pct": configured})
    rules = service._effective_trade_rules(code, config)
    return engine.run_backtest(
        bars,
        dict(GRID),
        0.025,
        5.0,
        stop_loss_pct=0.0,
        price_limit_pct=rules["price_limit_pct"],
        stamp_tax_rate=rules["stamp_tax_rate"],
        transfer_fee_pct=rules["transfer_fee_pct"],
        t_plus=rules["t_plus"],
    )


def _day_trades(result: dict, day: str, side: str | None = None) -> list[dict]:
    trades = [trade for trade in result["trades"] if trade["trading_day"] == day]
    if side is not None:
        trades = [trade for trade in trades if trade["side"] == side]
    return trades


def test_main_board_minus_9_91_is_locked_by_auto_9_9():
    """601212 类边界：-9.91% 一字跌停应被 9.9% 自动阈值识别。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        # 100 × (1 - 9.91%) = 90.09，高开低收完全走平
        _bar("2024-01-03", "09:35", 90.09, 90.09, 90.09, 90.09),
        _bar("2024-01-04", "09:35", 91.0, 91.5, 90.5, 91.0),
    ]
    locked = _run(bars, "sh.601212")
    assert locked["limit_locked_bars"] == 1
    assert locked["limit_locked_days"] == ["2024-01-03"]
    assert _day_trades(locked, "2024-01-03", "buy") == []

    # 显式 0 关闭后，同一根 bar 会击穿 95 档并成交。
    unlocked = _run(bars, "sh.601212", 0)
    assert unlocked["limit_locked_bars"] == 0
    assert _day_trades(unlocked, "2024-01-03", "buy")


def test_growth_board_minus_19_91_is_locked_by_auto_19_9():
    """创业板/科创板边界：-19.91% 一字跌停应被 19.9% 自动阈值识别。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        # 100 × (1 - 19.91%) = 80.09
        _bar("2024-01-03", "09:35", 80.09, 80.09, 80.09, 80.09),
        _bar("2024-01-04", "09:35", 81.0, 81.5, 80.5, 81.0),
    ]
    auto = _run(bars, "sz.300750")
    assert auto["limit_locked_bars"] == 1
    assert auto["limit_locked_days"] == ["2024-01-03"]
    assert _day_trades(auto, "2024-01-03", "buy") == []

    # 显式 20 是更宽的覆盖值，-19.91% 未达阈值，不应锁死。
    wider = _run(bars, "sz.300750", 20)
    assert wider["limit_locked_bars"] == 0
    assert _day_trades(wider, "2024-01-03", "buy")

    disabled = _run(bars, "sz.300750", 0)
    assert disabled["limit_locked_bars"] == 0
    assert _day_trades(disabled, "2024-01-03", "buy")


def test_unknown_code_falls_back_to_main_board_9_9():
    assert service._default_price_limit_pct("sz.999999") == 9.9
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", "09:35", 90.09, 90.09, 90.09, 90.09),
    ]
    result = _run(bars, "sz.999999")
    assert result["limit_locked_days"] == ["2024-01-03"]


def test_st_5pct_requires_explicit_override():
    """ST 5% 无法从代码识别；显式 5 可精确建模，默认 9.9 不会误锁 -5.1%。"""
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", "09:35", 94.9, 94.9, 94.9, 94.9),
    ]
    auto = _run(bars, "sh.600000")
    assert auto["limit_locked_bars"] == 0
    assert _day_trades(auto, "2024-01-03", "buy")

    st = _run(bars, "sh.600000", 5)
    assert st["limit_locked_days"] == ["2024-01-03"]
    assert _day_trades(st, "2024-01-03", "buy") == []


def test_suspended_bar_with_auto_limit_does_not_trade_or_lock():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        _bar(
            "2024-01-03",
            "09:35",
            90.09,
            90.09,
            90.09,
            90.09,
            volume=0.0,
        ),
    ]
    result = _run(bars, "sh.600000")
    assert result["limit_locked_bars"] == 0
    assert _day_trades(result, "2024-01-03") == []


def test_t_plus_one_still_blocks_same_day_sell_with_auto_limit():
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = _run(bars, "sh.600000")  # 自动 9.9%，但两根 bar 都不是一字板
    assert _day_trades(result, "2024-01-02", "buy")
    assert _day_trades(result, "2024-01-02", "sell") == []
    assert _day_trades(result, "2024-01-03", "sell")
