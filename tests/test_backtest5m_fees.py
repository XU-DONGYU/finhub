"""PR #105 返工：A 股 / ETF 费用口径与 Tick 精度的硬验收。

重点不是重复已有黄金用例，而是把「服务层实际生效并回传给前端/审计的
summary 字段」也固定下来：印花税 0.05% 仅卖出、过户费 0.001% 每边、
ETF 两者为 0、Tick 0.01/0.001。这样虚拟用户或运维脚本无需猜测
context/config 的字段位置即可核对。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, engine, service  # noqa: E402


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


def _round_trip_bars() -> list[dict]:
    return [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        _bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]


def test_stock_sell_stamp_tax_and_per_side_transfer_fee():
    result = engine.run_backtest(
        _round_trip_bars(),
        dict(GRID),
        0.025,
        5.0,
        stop_loss_pct=0.0,
        stamp_tax_rate=engine.STAMP_TAX,
        transfer_fee_pct=0.001,
    )
    buys = [trade for trade in result["trades"] if trade["side"] == "buy"]
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    assert buys and sells
    for trade in buys:
        assert trade["stamp_tax"] == 0.0
        assert trade["transfer_fee"] == pytest.approx(trade["amount"] * 0.00001)
    for trade in sells:
        assert trade["stamp_tax"] == pytest.approx(trade["amount"] * 0.0005)
        assert trade["transfer_fee"] == pytest.approx(trade["amount"] * 0.00001)


def test_etf_has_zero_stamp_tax_and_zero_transfer_fee():
    result = engine.run_backtest(
        _round_trip_bars(),
        dict(GRID),
        0.025,
        5.0,
        stop_loss_pct=0.0,
        stamp_tax_rate=0.0,
        transfer_fee_pct=0.0,
    )
    assert result["trades"]
    assert all(trade["stamp_tax"] == 0.0 for trade in result["trades"])
    assert all(trade["transfer_fee"] == 0.0 for trade in result["trades"])


def test_round_trip_cost_includes_sell_stamp_and_each_side_transfer():
    stock = engine.round_trip_cost_pct(
        100_000.0, 0.025, 5.0, stamp_tax_rate=0.0005, transfer_fee_pct=0.001
    )
    etf = engine.round_trip_cost_pct(
        100_000.0, 0.025, 5.0, stamp_tax_rate=0.0, transfer_fee_pct=0.0
    )
    assert stock == pytest.approx(0.05 + 0.002 + 0.05)
    assert etf == pytest.approx(0.05)


@pytest.mark.parametrize(
    ("code", "asset", "stamp", "transfer", "tick", "limit"),
    [
        ("sh.600000", "stock", 0.0005, 0.001, 0.01, 9.9),
        ("sz.000001", "stock", 0.0005, 0.001, 0.01, 9.9),
        ("sh.510300", "etf", 0.0, 0.0, 0.001, 9.9),
        ("sz.159915", "etf", 0.0, 0.0, 0.001, 9.9),
    ],
)
def test_service_summary_exposes_effective_trade_rules(
    tmp_path, monkeypatch, code, asset, stamp, transfer, tick, limit
):
    db, _, _ = default_bundle(tmp_path / "cache.sqlite3", code=code)
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    result = service.run_single(code, {"capital": 100_000.0, "k": 0.7})
    summary = result["summary"]

    assert summary["code"] == code
    assert summary["asset"] == asset
    assert summary["stamp_tax_rate"] == pytest.approx(stamp)
    assert summary["transfer_fee_pct"] == pytest.approx(transfer)
    assert summary["tick_size"] == pytest.approx(tick)
    assert summary["t_plus"] == 1
    assert summary["price_limit_pct"] == pytest.approx(limit)
    assert summary["return_pct"] == pytest.approx(summary["total_return_pct"])
    for key in ("total_fees", "buy_count", "sell_count", "rounds", "skipped_buys"):
        assert key in summary
