"""#55：未指定 ``price_limit_pct`` 时按标的板块使用 ``default_limit_pct``。

覆盖口径：

- 主板 / 创业板 / 科创板 / 北交所 / ETF / 可转债的默认涨跌停阈值；
- 显式传值（含 ``0``）优先于板块默认，不能被覆盖；
- 非法的负值 / 超过 50% 的值在 service 层被拒绝；
- 默认值确实进入回测引擎：主板 +10% 一字板锁死，创业板 +10% 不应锁死，
  创业板 +20% 才锁死；显式 ``price_limit_pct=9.9`` 可让创业板按 9.9 判定；
- 5 分钟缓存没有 ST 名称/元数据，ST 的 5% 必须显式传入，测试锁定该文档口径。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, engine, service  # noqa: E402

GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


def _bar(day: str, o: float, h: float, low: float, c: float) -> dict:
    return {
        "timestamp": f"{day} 09:35:00",
        "trading_day": day,
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": 1_000_000.0,
        "amount": 100_000_000.0,
    }


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # 沪深主板（含中小板历史代码）：9.9 覆盖交易所涨跌停价四舍五入边界
        ("sh.600000", 9.9),
        ("sz.000001", 9.9),
        ("sz.002541", 9.9),
        # 创业板 / 科创板：19.9
        ("sz.300750", 19.9),
        ("sz.301001", 19.9),
        ("sh.688981", 19.9),
        ("sh.689009", 19.9),
        # ETF：常规 9.9，科创 ETF 588xxx 为 19.9
        ("sh.510300", 9.9),
        ("sz.159915", 9.9),
        ("sh.588000", 19.9),
        # 可转债：19.9
        ("sh.113050", 19.9),
        ("sz.123001", 19.9),
        # 北交所：29.9（当前 5m 缓存只支持沪深，映射规则保留给独立引擎/后续缓存）
        ("bj.830799", 29.9),
        ("bj.430047", 29.9),
        ("bj.920001", 29.9),
    ],
)
def test_default_limit_pct_by_board_and_asset(code: str, expected: float) -> None:
    config = service._apply_price_limit_default(code, {"price_limit_pct": None})
    assert config["price_limit_pct"] == expected
    assert config["price_limit_source"] == "instrument_default"


def test_unknown_stock_prefix_falls_back_to_main_board_default() -> None:
    """代码可识别但不在已知板块前缀时，回退主板 9.9，而不是拒绝回测。"""
    config = service._apply_price_limit_default("sh.700001", {"price_limit_pct": None})
    assert config["price_limit_pct"] == 9.9
    assert config["price_limit_source"] == "instrument_default"


@pytest.mark.parametrize("explicit", [0.0, 5.0, 9.9, 19.9, 30.0])
def test_explicit_price_limit_overrides_board_default(explicit: float) -> None:
    config = service._apply_price_limit_default(
        "sz.300750", {"price_limit_pct": explicit}
    )
    assert config["price_limit_pct"] == explicit
    assert config["price_limit_source"] == "explicit"


def test_st_limit_requires_explicit_override() -> None:
    """5m 缓存无 ST 元数据：默认按主板 9.9，ST 的 5% 必须显式传。"""
    auto = service._apply_price_limit_default("sh.600000", {"price_limit_pct": None})
    assert auto["price_limit_pct"] == 9.9
    explicit = service._apply_price_limit_default(
        "sh.600000", {"price_limit_pct": 5.0}
    )
    assert explicit["price_limit_pct"] == 5.0
    assert explicit["price_limit_source"] == "explicit"


@pytest.mark.parametrize("value", [-0.01, -1, 50.01, 100])
def test_invalid_price_limit_is_rejected(value: float) -> None:
    with pytest.raises(service.BacktestError, match="price_limit_pct"):
        service.resolve_run_params({"price_limit_pct": value})


@pytest.mark.parametrize("value", [None, ""])
def test_unspecified_price_limit_stays_none_until_code_is_known(value) -> None:
    config = service.resolve_run_params({"price_limit_pct": value})
    assert config["price_limit_pct"] is None


def test_zero_is_preserved_as_disable_rule() -> None:
    config = service.resolve_run_params({"price_limit_pct": 0})
    assert config["price_limit_pct"] == 0.0
    resolved = service._apply_price_limit_default("sz.300750", config)
    assert resolved["price_limit_pct"] == 0.0
    assert resolved["price_limit_source"] == "explicit"


def test_board_default_changes_one_word_limit_lock_in_engine() -> None:
    """同一根 +10% 一字板：主板默认 9.9 锁死，创业板默认 19.9 正常撮合。"""
    bars = [
        _bar("2024-01-02", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", 110.0, 110.0, 110.0, 110.0),
    ]
    main_default = service._apply_price_limit_default(
        "sh.600000", {"price_limit_pct": None}
    )["price_limit_pct"]
    gem_default = service._apply_price_limit_default(
        "sz.300750", {"price_limit_pct": None}
    )["price_limit_pct"]

    main_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=main_default,
    )
    gem_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=gem_default,
    )
    gem_explicit = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=9.9,
    )

    assert main_result["limit_locked_bars"] == 1
    assert gem_result["limit_locked_bars"] == 0, "创业板 +10% 不是涨停，不能锁死"
    assert gem_explicit["limit_locked_bars"] == 1, "显式 9.9 应覆盖板块默认"


def test_main_board_limit_down_one_word_bar_blocks_buys() -> None:
    """主板默认 9.9 下，-10% 一字跌停 bar 不能买入；创业板默认 19.9 不锁死。"""
    bars = [
        _bar("2024-01-02", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", 90.0, 90.0, 90.0, 90.0),
    ]
    main_default = service._apply_price_limit_default(
        "sh.600000", {"price_limit_pct": None}
    )["price_limit_pct"]
    gem_default = service._apply_price_limit_default(
        "sz.300750", {"price_limit_pct": None}
    )["price_limit_pct"]

    main_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=main_default,
    )
    gem_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=gem_default,
    )
    assert main_result["limit_locked_bars"] == 1
    assert main_result["buy_count"] == 0, "一字跌停日不应成交买入"
    assert gem_result["limit_locked_bars"] == 0
    assert gem_result["buy_count"] >= 1, "创业板 -10% 不是跌停，应允许买入"


def test_main_board_limit_up_one_word_bar_blocks_sells() -> None:
    """主板默认 9.9 下，+10% 一字涨停 bar 不能卖出；创业板默认 19.9 不锁死。"""
    bars = [
        # 第一天跌破 95/90 两档 → 建仓，收盘 90
        _bar("2024-01-02", 100.0, 100.0, 90.0, 90.0),
        # 次日相对前收 90 涨 10% 到 99，一字走平；持有仓位的目标价已被穿越
        _bar("2024-01-03", 99.0, 99.0, 99.0, 99.0),
    ]
    main_default = service._apply_price_limit_default(
        "sh.600000", {"price_limit_pct": None}
    )["price_limit_pct"]
    gem_default = service._apply_price_limit_default(
        "sz.300750", {"price_limit_pct": None}
    )["price_limit_pct"]

    main_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=main_default,
    )
    gem_result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=gem_default,
    )
    assert main_result["limit_locked_bars"] == 1
    assert main_result["sell_count"] == 0, "一字涨停日不应成交卖出"
    assert gem_result["limit_locked_bars"] == 0
    assert gem_result["sell_count"] >= 1, "创业板 +10% 不是涨停，应允许卖出"


def test_chinext_twenty_percent_one_word_bar_is_locked() -> None:
    bars = [
        _bar("2024-01-02", 100.0, 100.0, 100.0, 100.0),
        _bar("2024-01-03", 120.0, 120.0, 120.0, 120.0),
    ]
    gem_default = service._apply_price_limit_default(
        "sz.300750", {"price_limit_pct": None}
    )["price_limit_pct"]
    result = engine.run_backtest(
        bars, dict(GRID), 0.025, 5.0, stop_loss_pct=0.0,
        price_limit_pct=gem_default,
    )
    assert result["limit_locked_bars"] == 1


def test_run_single_applies_board_default_and_explicit_override(
    tmp_path, monkeypatch
) -> None:
    db, _daily, _bars = default_bundle(tmp_path / "gem.sqlite3", code="sz.300750")
    monkeypatch.setenv(data.ENV_CACHE, str(db))

    auto = service.run_single("300750", {"capital": 100_000, "k": 0.7})
    assert auto["context"]["price_limit_pct"] == 19.9
    assert auto["context"]["price_limit_source"] == "instrument_default"
    assert auto["config"]["price_limit_pct"] == 19.9

    explicit = service.run_single(
        "300750", {"capital": 100_000, "k": 0.7, "price_limit_pct": 9.9}
    )
    assert explicit["context"]["price_limit_pct"] == 9.9
    assert explicit["context"]["price_limit_source"] == "explicit"
    assert explicit["config"]["price_limit_source"] == "explicit"
