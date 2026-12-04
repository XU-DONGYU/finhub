"""PR #105 返工：一字板涨停/跌停边界必须可触发、可计数。

QA 指出仅打印 ``limit_locked_bars`` 或 ``skipped_buys`` 而不构造真实
一字板数据会导致假绿。这里同时覆盖引擎级和 ``service.run_single``
端到端：跌停封死时，路径上本应触发的买单必须计入 ``limit_locked_buys``
并并入 ``skipped_buys``；涨停封死时 bar 不得撮合。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle, write_cache  # noqa: E402

from finhub.backtest5m import data, engine, service  # noqa: E402


def _bar(
    day: str,
    hhmm: str,
    o: float,
    h: float,
    low: float,
    c: float,
    *,
    volume: float = 1_000_000.0,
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


GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [8.0, 8.5, 9.0, 9.5, 10.0, 10.5, 11.0],
    "gap_pct": 5.0,
    "anchor_price": 10.0,
}


def _normal_day(day: str, close: float = 10.0) -> list[dict]:
    return [
        _bar(day, "09:35", close, close * 1.01, close * 0.99, close),
        _bar(day, "09:40", close, close * 1.01, close * 0.99, close),
    ]


def test_limit_down_one_word_bar_counts_blocked_buys():
    bars = [
        *_normal_day("2024-01-02", 10.0),
        # 次日一字跌停 9.00（-10%）：9.5 档本应买入，但封死无法撮合
        _bar("2024-01-03", "09:35", 9.0, 9.0, 9.0, 9.0),
        _bar("2024-01-03", "09:40", 9.0, 9.0, 9.0, 9.0),
        # 开板后恢复正常撮合
        _bar("2024-01-04", "09:35", 9.1, 9.2, 9.0, 9.1),
    ]
    result = engine.run_backtest(
        bars,
        dict(GRID),
        0.025,
        5.0,
        stop_loss_pct=0.0,
        price_limit_pct=9.9,
        stamp_tax_rate=0.0005,
        transfer_fee_pct=0.001,
    )
    assert "2024-01-03" in result["limit_locked_days"]
    assert result["limit_locked_bars"] == 2
    assert result["limit_locked_buys"] >= 1
    assert result["skipped_buys"] >= result["limit_locked_buys"]
    assert all(
        trade["trading_day"] != "2024-01-03"
        for trade in result["trades"]
    )


def test_limit_up_one_word_bar_blocks_all_matching():
    bars = [
        *_normal_day("2024-01-02", 10.0),
        # 次日一字涨停 11.00（+10%）：全天无振幅，不能撮合
        _bar("2024-01-03", "09:35", 11.0, 11.0, 11.0, 11.0),
        _bar("2024-01-03", "09:40", 11.0, 11.0, 11.0, 11.0),
    ]
    result = engine.run_backtest(
        bars,
        dict(GRID),
        0.025,
        5.0,
        stop_loss_pct=0.0,
        price_limit_pct=9.9,
        stamp_tax_rate=0.0005,
        transfer_fee_pct=0.001,
    )
    assert "2024-01-03" in result["limit_locked_days"]
    assert result["limit_locked_bars"] == 2
    assert all(trade["trading_day"] != "2024-01-03" for trade in result["trades"])


def _flat_day_bars(bars_5m: list[dict], day_index: int, ratio: float) -> tuple[list[dict], str]:
    days = sorted({str(bar["trading_day"]) for bar in bars_5m})
    target_day = days[day_index]
    previous_day = days[day_index - 1]
    previous_close = next(
        float(bar["close"])
        for bar in reversed(bars_5m)
        if str(bar["trading_day"]) == previous_day
    )
    locked = round(previous_close * ratio, 2)
    mutated = []
    for bar in bars_5m:
        if str(bar["trading_day"]) != target_day:
            mutated.append(bar)
            continue
        mutated.append(
            {
                **bar,
                "open": locked,
                "high": locked,
                "low": locked,
                "close": locked,
            }
        )
    return mutated, target_day


def test_run_single_end_to_end_limit_down_is_not_false_green(tmp_path, monkeypatch):
    _, daily, bars_5m = default_bundle(tmp_path / "limit.sqlite3")
    mutated, locked_day = _flat_day_bars(bars_5m, 20, 0.90)
    locked_close = next(
        float(bar["close"]) for bar in mutated if str(bar["trading_day"]) == locked_day
    )
    locked_daily = []
    for bar in daily:
        if str(bar["trading_day"]) == locked_day:
            locked_daily.append(
                {
                    **bar,
                    "open": locked_close,
                    "high": locked_close,
                    "low": locked_close,
                    "close": locked_close,
                }
            )
        else:
            locked_daily.append(bar)
    db = write_cache(
        tmp_path / "limit-down.sqlite3",
        daily_bars=locked_daily,
        bars_5m=mutated,
    )
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    result = service.run_single("600000", {"capital": 100_000.0, "k": 0.7})
    summary = result["summary"]

    assert locked_day in summary["limit_locked_days"]
    assert summary["limit_locked_bars"] == 48
    assert summary["limit_locked_buys"] > 0
    assert summary["skipped_buys"] > 0
    assert summary["price_limit_pct"] == pytest.approx(9.9)
