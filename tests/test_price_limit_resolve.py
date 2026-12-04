"""PR #104 / Issue #103 QA：按板块推导涨跌停阈值的纯函数契约。

这些用例只调用 ``service.resolve_trade_rules``，不读 SQLite 行情，因此可以
稳定覆盖主板、创业板、科创板、北交所、ETF、可转债与未知代码，且不依赖
部署机缓存了哪些标的。

QA 关注的边界：
* 主板 ``600000`` / ``000001`` → 9.9
* 创业板 ``300750``、科创板 ``688981`` → 19.9
* 北交所 ``830799`` / ``430047`` → 29.9
* 未知代码 ``999999`` → 明确降级主板 9.9（不是 ``None``、不是关闭）
* 显式 ``price_limit_pct=5.0`` / ``0`` → 尊重用户输入，不推导
"""
from __future__ import annotations

import pytest

from finhub.backtest5m import service


@pytest.mark.parametrize(
    ("code", "expected", "board", "asset", "detected"),
    [
        # 主板
        ("600000", 9.9, "main", "stock", True),
        ("000001", 9.9, "main", "stock", True),
        # 创业板 / 科创板
        ("300750", 19.9, "chinext", "stock", True),
        ("688981", 19.9, "star", "stock", True),
        # 北交所
        ("830799", 29.9, "bse", "stock", True),
        ("430047", 29.9, "bse", "stock", True),
        # ETF / 科创 ETF / 可转债
        ("sh.510300", 9.9, "etf", "etf", True),
        ("sh.588000", 19.9, "star_etf", "etf", True),
        ("sh.113050", 19.9, "convertible_bond", "cb", True),
        # 未知代码：显式降级主板，不能静默返回 None 或 0
        ("999999", 9.9, "main", "stock", False),
        ("sh.999999", 9.9, "main", "stock", False),
    ],
)
def test_resolve_trade_rules_by_board(code, expected, board, asset, detected):
    resolved = service.resolve_trade_rules(code)

    assert resolved["price_limit_pct"] == expected
    assert resolved["board"] == board
    assert resolved["asset"] == asset
    assert resolved["board_detected"] is detected
    assert resolved["price_limit_source"] == "board_default"
    # 未知代码也必须给出确定的数值，不能是 None/0（0 表示关闭规则）。
    assert resolved["price_limit_pct"] is not None
    assert resolved["price_limit_pct"] > 0


def test_resolve_trade_rules_exposes_settlement_fields():
    stock = service.resolve_trade_rules("600000")
    assert stock["stamp_tax_pct"] == pytest.approx(0.05)
    assert stock["transfer_fee_pct"] == pytest.approx(0.001)
    assert stock["tick_size"] == pytest.approx(0.01)
    assert stock["lot_size"] == 100
    assert stock["t_plus"] == 1

    etf = service.resolve_trade_rules("sh.510300")
    assert etf["stamp_tax_pct"] == 0.0
    assert etf["transfer_fee_pct"] == 0.0
    assert etf["tick_size"] == pytest.approx(0.001)
    assert etf["t_plus"] == 1

    cb = service.resolve_trade_rules("sh.113050")
    assert cb["stamp_tax_pct"] == 0.0
    assert cb["transfer_fee_pct"] == 0.0
    assert cb["lot_size"] == 10
    assert cb["t_plus"] == 0


def test_explicit_override_is_respected_and_marked_explicit():
    resolved = service.resolve_trade_rules("300750", {"price_limit_pct": 5.0})

    assert resolved["price_limit_pct"] == 5.0
    assert resolved["price_limit_source"] == "explicit"
    assert resolved["board"] == "chinext", "显式覆盖不改写板块信息"


def test_resolve_explicit_zero():
    resolved = service.resolve_trade_rules("600000", {"price_limit_pct": 0})

    assert resolved["price_limit_pct"] == 0.0
    assert resolved["price_limit_source"] == "explicit"
    assert resolved["board"] == "main"


def test_resolve_explicit_equals_board_default_keeps_explicit_source():
    # 600000 的板块默认就是 9.9；显式传同一个值仍必须标记为 explicit，
    # 不能因为数值相等就退回 board_default。
    resolved = service.resolve_trade_rules("600000", {"price_limit_pct": 9.9})

    assert resolved["price_limit_pct"] == 9.9
    assert resolved["price_limit_source"] == "explicit"


def test_empty_input_falls_back_to_board_default():
    resolved = service.resolve_trade_rules("300750", {"price_limit_pct": ""})

    assert resolved["price_limit_pct"] == 19.9
    assert resolved["price_limit_source"] == "board_default"


@pytest.mark.parametrize(
    "code",
    ["", "abc", "60000", "6000000", "xx.600000", "not-a-code", "12345", "sh.1234567", "  "],
)
def test_invalid_codes_are_rejected(code):
    with pytest.raises(service.BacktestError) as excinfo:
        service.resolve_trade_rules(code)
    assert "证券代码格式错误" in str(excinfo.value)


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("600000", "sh.600000"),
        ("sh600000", "sh.600000"),
        ("600000.SH", "sh.600000"),
        ("300750", "sz.300750"),
        ("sh.588000", "sh.588000"),
        ("830799", "bj.830799"),
        ("bj.830799", "bj.830799"),
        ("920001", "bj.920001"),
    ],
)
def test_code_formats_are_canonicalized(raw, canonical):
    resolved = service.resolve_trade_rules(raw)

    assert resolved["code"] == canonical
    assert resolved["price_limit_pct"] > 0
