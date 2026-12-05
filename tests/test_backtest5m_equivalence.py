"""5 分钟回测引擎「旧实现等价性」回归测试。

Issue #133 把热循环改成 O(1) 持仓标量状态并引入窗口级 ``PreparedBars``。
本文件锁定两件事：

1. ``run_backtest(list[dict])`` 与 ``run_backtest(PreparedBars)`` 逐字段一致；
2. 优化后的输出与旧实现（Issue #133 之前的 ``engine.py``）逐笔一致。

第 2 点用 ``tests/fixtures/backtest5m_legacy_snapshot.json`` 固化旧引擎在
固定输入上的输出；快照由旧实现生成后提交，不依赖 git 历史或网络。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from finhub.backtest5m import engine

SNAPSHOT_PATH = (
    Path(__file__).resolve().parent
    / "fixtures"
    / "backtest5m_legacy_snapshot.json"
)

# 优化前后必须逐字段完全一致的验收字段（浮点诊断字段除外）。
EXACT_KEYS = (
    "net_profit",
    "max_drawdown_pct",
    "trades",
    "equity_curve",
    "limit_locked_bars",
    "limit_locked_days",
    "skipped_buys",
    "buy_count",
    "sell_count",
    "rounds",
    "end_holding",
    "end_holding_qty",
    "end_holding_value",
    "end_cash",
    "total_fees",
    "realized_pnl",
    "unrealized_pnl",
    "stop_triggered",
    "stop_date",
    "stop_fill_price",
    "turnover",
    "realized_trades",
    "win_count",
    "loss_count",
    "gross_profit",
    "gross_loss",
    "trading_days",
    "price_limit_pct",
    "init_cost",
    "max_holding_cnt",
)


def _bars(
    days: int,
    *,
    per_day: int = 24,
    base: float = 10.0,
    amplitude: float = 0.035,
    zero_volume: tuple[int, ...] = (),
) -> list[dict]:
    """确定性的 5 分钟 bar；不依赖随机数与真实日期。"""
    rows: list[dict] = []
    total = days * per_day
    for index in range(total):
        day_index = index // per_day
        day = f"2024-{1 + day_index // 28:02d}-{1 + day_index % 28:02d}"
        wave = amplitude * math.sin(index / 11.0) + 0.0004 * index
        close = base * (1.0 + wave)
        open_ = close * (1.0 + 0.002 * math.sin(index / 3.0))
        high = max(open_, close) * 1.004
        low = min(open_, close) * 0.996
        rows.append(
            {
                "timestamp": f"{day} {9 + (index % per_day) * 5 // 60:02d}:"
                f"{(index % per_day) * 5 % 60:02d}:00",
                "trading_day": day,
                "date": day,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": 0.0 if index in zero_volume else 100_000.0,
            }
        )
    return rows


def _grid(levels=(8.8, 9.2, 9.6, 10.0, 10.4, 10.8), **overrides) -> dict:
    grid = {
        "capital": 100_000.0,
        "shares_per_grid": 100,
        "levels": list(levels),
        "gap_pct": 0.8,
    }
    grid.update(overrides)
    return grid


def _limit_bars() -> list[dict]:
    """包含一字涨停锁死与停牌 bar 的固定场景。"""
    rows = _bars(4, per_day=6, base=10.0, amplitude=0.01)
    # 第 3 天第一根：相对前收 +5%，整根无振幅 → 5% 阈值下一字板锁死。
    previous_close = rows[11]["close"]
    rows[12].update(
        open=previous_close * 1.05,
        high=previous_close * 1.05,
        low=previous_close * 1.05,
        close=previous_close * 1.05,
    )
    # 第 4 天第二根：volume=0 停牌，不撮合。
    rows[19]["volume"] = 0.0
    return rows


def scenarios() -> list[dict]:
    """固定输入集合；同时用于等价性测试与旧快照生成。"""
    full_bars = _bars(5, per_day=12, amplitude=0.04)
    return [
        {
            "name": "grid_t1_gap_daily_equity",
            "bars": _bars(8, per_day=12, amplitude=0.03),
            "grid": _grid(),
            "kwargs": {
                "fee_pct": 0.025,
                "min_fee": 5.0,
                "stop_loss_pct": 5.0,
                "slippage_pct": 0.05,
                "max_positions": 3,
                "price_limit_pct": 9.9,
                "stamp_tax_rate": 0.0005,
                "transfer_fee_pct": 0.001,
                "t_plus": 1,
                "record_trades": True,
                "daily_equity_only": True,
            },
        },
        {
            "name": "auto_base_t0_no_limit",
            "bars": _bars(9, per_day=12, amplitude=0.05),
            "grid": _grid(levels=(9.0, 9.5, 10.0, 10.5, 11.0)),
            "kwargs": {
                "fee_pct": 0.025,
                "min_fee": 5.0,
                "stop_loss_pct": 0.0,
                "slippage_pct": 0.0,
                "max_positions": 0,
                "price_limit_pct": 0.0,
                "stamp_tax_rate": 0.0,
                "transfer_fee_pct": 0.0,
                "t_plus": 0,
                "record_trades": True,
                "daily_equity_only": True,
                "auto_base_from_price": True,
            },
        },
        {
            "name": "limit_locked_and_suspended",
            "bars": _limit_bars(),
            "grid": _grid(levels=(9.4, 9.7, 10.0, 10.3, 10.6)),
            "kwargs": {
                "fee_pct": 0.0,
                "min_fee": 0.0,
                "stop_loss_pct": 3.0,
                "slippage_pct": 0.02,
                "max_positions": 4,
                "price_limit_pct": 5.0,
                "stamp_tax_rate": 0.0005,
                "transfer_fee_pct": 0.001,
                "t_plus": 1,
                "record_trades": True,
                "daily_equity_only": True,
            },
        },
        {
            "name": "full_equity_curve_and_trades",
            "bars": full_bars,
            "grid": _grid(levels=(9.2, 9.6, 10.0, 10.4, 10.8), gap_pct=1.2),
            "kwargs": {
                "fee_pct": 0.025,
                "min_fee": 5.0,
                "stop_loss_pct": 4.0,
                "slippage_pct": 0.05,
                "max_positions": 2,
                "price_limit_pct": 9.9,
                "stamp_tax_rate": 0.0005,
                "transfer_fee_pct": 0.001,
                "t_plus": 1,
                "record_trades": True,
                "daily_equity_only": False,
            },
        },
        {
            "name": "init_position_base_lot",
            "bars": _bars(7, per_day=12, amplitude=0.04),
            "grid": _grid(levels=(9.0, 9.5, 10.0, 10.5, 11.0)),
            "kwargs": {
                "fee_pct": 0.025,
                "min_fee": 5.0,
                "init_position_pct": 0.6,
                "stop_loss_pct": 5.0,
                "slippage_pct": 0.05,
                "max_positions": 3,
                "price_limit_pct": 9.9,
                "stamp_tax_rate": 0.0005,
                "transfer_fee_pct": 0.001,
                "t_plus": 1,
                "record_trades": True,
                "daily_equity_only": True,
            },
        },
    ]


def _run(scenario: dict, bars) -> dict:
    return engine.run_backtest(bars, scenario["grid"], **scenario["kwargs"])


@pytest.mark.parametrize("scenario", scenarios(), ids=lambda item: item["name"])
def test_prepared_bars_matches_list_input_exactly(scenario):
    """预编译路径与旧 list[dict] 路径必须逐字段一致。"""
    bars = scenario["bars"]
    prepared = engine.prepare_bars(bars)

    assert len(prepared) == len(bars)
    assert engine.prepare_bars(prepared) is prepared, "已预编译对象应原样复用"

    list_result = _run(scenario, bars)
    prepared_result = _run(scenario, prepared)
    assert prepared_result == list_result


@pytest.mark.parametrize("scenario", scenarios(), ids=lambda item: item["name"])
def test_engine_matches_legacy_snapshot(scenario):
    """与旧实现快照对比；快照由 Issue #133 之前的 engine.py 生成。"""
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    expected = snapshot[scenario["name"]]
    result = _run(scenario, engine.prepare_bars(scenario["bars"]))
    for key in EXACT_KEYS:
        assert result[key] == expected[key], f"{scenario['name']}::{key} 与旧实现不一致"
    # 标量派生诊断存在浮点最后一位差异，用宽松容差锁定量级。
    for key in ("min_float_pnl", "max_position_cost"):
        assert result[key] == pytest.approx(expected[key], rel=0, abs=1e-6)


def test_prepare_bars_keeps_legacy_unpacking_semantics():
    """trading_day/date/timestamp 兜底与 volume 缺省语义保持不变。"""
    bars = [
        {
            "date": "2024-01-02",
            "open": 10.0,
            "high": 10.5,
            "low": 9.5,
            "close": 10.0,
        },
        {
            "date": "2024-01-03",
            "timestamp": "2024-01-03 09:35:00",
            "open": 10.0,
            "high": 10.2,
            "low": 9.8,
            "close": 10.1,
            "volume": 0.0,
        },
    ]
    prepared = engine.prepare_bars(bars)
    assert prepared.rows[0] == (
        10.0,
        10.0,
        10.5,
        9.5,
        None,
        "2024-01-02",
        "2024-01-02",
    )
    assert prepared.rows[1][4] == 0.0
    assert prepared.rows[1][5] == "2024-01-03"
    assert prepared.rows[1][6] == "2024-01-03 09:35:00"
    assert prepared.prev_day_close == (None, 10.0)
    assert prepared.trading_days == 2


def test_prepare_bars_empty_sequence_is_safe():
    prepared = engine.prepare_bars([])
    assert len(prepared) == 0
    assert prepared.first_open == 0.0
    assert prepared.trading_days == 0
    result = engine.run_backtest(
        prepared,
        _grid(),
        0.025,
    )
    assert result["equity_curve"] == []
    assert result["trades"] == []


def test_prepare_bars_single_day_window_and_prev_close_chain():
    """单交易日窗口、跨日 prev_close 推导与 volume 缺省都必须逐字段稳定。"""
    bars = [
        {
            "date": "2024-01-02",
            "open": 10.0,
            "high": 10.5,
            "low": 9.5,
            "close": 10.0,
        },
        {
            "trading_day": "2024-01-02",
            "timestamp": "2024-01-02 15:00:00",
            "open": 10.0,
            "high": 11.5,
            "low": 10.0,
            "close": 11.0,
            "volume": 100.0,
        },
        {
            "date": "2024-01-03",
            "open": 11.0,
            "high": 12.5,
            "low": 11.0,
            "close": 12.0,
            "volume": 0.0,
        },
        {
            "date": "2024-01-04",
            "open": 12.0,
            "high": 13.5,
            "low": 12.0,
            "close": 13.0,
            "volume": 200.0,
        },
    ]
    prepared = engine.prepare_bars(bars)

    assert prepared.trading_days == 3
    # 跨日 prev_close 取「上一交易日最后一根」的 close，而不是当天第一根。
    assert prepared.prev_day_close == (None, None, 11.0, 12.0)
    assert [row[4] for row in prepared.rows] == [None, 100.0, 0.0, 200.0]
    assert prepared.first_open == 10.0
    assert prepared.last_close == 13.0

    single_day = engine.prepare_bars(bars[:2])
    assert single_day.trading_days == 1
    assert single_day.prev_day_close == (None, None)
    assert single_day.first_open == 10.0
    assert single_day.last_close == 11.0


def test_prepared_bars_is_read_only_and_not_mutated_by_run():
    """PreparedBars 只读契约：字段不可改、内部元组不可变、回测不改写。"""
    prepared = engine.prepare_bars(_bars(3, per_day=4))
    rows_before = prepared.rows
    prev_before = prepared.prev_day_close
    days_before = prepared.trading_days
    first_before = prepared.first_open
    last_before = prepared.last_close

    assert isinstance(rows_before, tuple)
    assert isinstance(prev_before, tuple)
    with pytest.raises(TypeError):
        rows_before[0] = rows_before[0]
    with pytest.raises(AttributeError):
        prepared.rows = ()
    with pytest.raises(AttributeError):
        prepared.trading_days = 99
    with pytest.raises(AttributeError):
        del prepared.rows
    with pytest.raises(AttributeError):
        prepared.unexpected_attribute = 1

    scenario = scenarios()[0]
    engine.run_backtest(prepared, scenario["grid"], **scenario["kwargs"])

    assert prepared.rows is rows_before
    assert prepared.prev_day_close is prev_before
    assert prepared.trading_days == days_before
    assert prepared.first_open == first_before
    assert prepared.last_close == last_before


def _daily_equity_bars() -> list[dict]:
    """3 个交易日、每日 2 根 bar；首日买入 3 格后一直持有到末日。"""
    return [
        {
            "timestamp": "2024-01-02 09:35:00",
            "trading_day": "2024-01-02",
            "open": 100.0,
            "high": 100.0,
            "low": 90.0,
            "close": 95.0,
            "volume": 1000.0,
        },
        {
            "timestamp": "2024-01-02 15:00:00",
            "trading_day": "2024-01-02",
            "open": 95.0,
            "high": 95.0,
            "low": 94.0,
            "close": 94.0,
            "volume": 1000.0,
        },
        {
            "timestamp": "2024-01-03 09:35:00",
            "trading_day": "2024-01-03",
            "open": 94.0,
            "high": 94.5,
            "low": 93.0,
            "close": 93.5,
            "volume": 1000.0,
        },
        {
            "timestamp": "2024-01-03 15:00:00",
            "trading_day": "2024-01-03",
            "open": 93.5,
            "high": 94.0,
            "low": 93.0,
            "close": 93.8,
            "volume": 1000.0,
        },
        {
            "timestamp": "2024-01-04 09:35:00",
            "trading_day": "2024-01-04",
            "open": 93.8,
            "high": 94.0,
            "low": 93.5,
            "close": 93.6,
            "volume": 1000.0,
        },
        {
            "timestamp": "2024-01-04 15:00:00",
            "trading_day": "2024-01-04",
            "open": 93.6,
            "high": 94.0,
            "low": 93.0,
            "close": 94.0,
            "volume": 1000.0,
        },
    ]


def _run_daily_equity(bars: list[dict]) -> dict:
    return engine.run_backtest(
        bars,
        {
            "capital": 100_000.0,
            "shares_per_grid": 100,
            "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
            "gap_pct": 1.0,
        },
        0.0,
        min_fee=0.0,
        stop_loss_pct=0.0,
        t_plus=1,
        record_trades=True,
        daily_equity_only=True,
    )


def test_daily_equity_only_writes_one_point_per_day_at_day_end():
    """换日时落盘前一日末点，最后一天不能丢；每点取当日最后一根 bar 的净值。"""
    result = _run_daily_equity(_daily_equity_bars())

    assert result["buy_count"] == 3
    assert result["end_holding_qty"] == 300
    assert result["equity_curve"] == [
        {"trading_day": "2024-01-02", "equity": 99_700.0},
        {"trading_day": "2024-01-03", "equity": 99_640.0},
        {"trading_day": "2024-01-04", "equity": 99_700.0},
    ]
    assert result["equity_curve"][-1]["equity"] == pytest.approx(
        result["end_cash"] + result["end_holding_value"], abs=0.01
    )


@pytest.mark.parametrize("bar_count", [1, 2])
def test_daily_equity_only_single_day_window_keeps_final_point(bar_count):
    """单日窗口（含最后一根 bar）必须落盘唯一日末点，不能因没有换日而丢失。"""
    bars = _daily_equity_bars()[:bar_count]
    result = _run_daily_equity(bars)

    assert len(result["equity_curve"]) == 1
    point = result["equity_curve"][0]
    assert point["trading_day"] == "2024-01-02"
    assert point["equity"] == pytest.approx(
        result["end_cash"] + result["end_holding_value"], abs=0.01
    )
    if bar_count == 1:
        assert point["equity"] == pytest.approx(100_000.0)
    else:
        assert point["equity"] == pytest.approx(99_700.0)
