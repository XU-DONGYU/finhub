"""Issue #55：未指定 ``price_limit_pct`` 时按标的板块推导默认涨跌停阈值。

这些用例把「代码前缀 → 板块 → 默认阈值」的映射固化成可回归的验收锚点，
并显式覆盖 QA 关注的未知板块降级与 ST 显式覆盖场景。
"""
from __future__ import annotations

import pytest

from finhub.backtest5m import service


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # 主板（沪深）
        ("sh.600000", 9.9),
        ("sz.000001", 9.9),
        # 创业板 / 科创板 / 科创 ETF
        ("sz.300001", 19.9),
        ("sh.688001", 19.9),
        ("sh.588000", 19.9),
        # 普通 ETF / 可转债
        ("sh.510300", 9.9),
        ("sh.113050", 19.9),
        ("sh.118061", 19.9),
        # 北交所
        ("bj.430001", 29.9),
        ("bj.830001", 29.9),
        ("bj.920001", 29.9),
    ],
)
def test_default_limit_pct_by_board(code, expected):
    """未指定阈值时按板块使用 default_limit_pct，并回填为有效阈值。"""
    config = service.resolve_run_params({})

    rules = service._effective_trade_rules(code, config)

    assert rules["default_limit_pct"] == expected
    assert rules["price_limit_pct"] == expected


@pytest.mark.parametrize("code", ["sh.999999", "sz.777777", "600000", "000001"])
def test_unknown_board_falls_back_to_main_board(code):
    """板块无法识别时降级为主板 9.9%，不得返回 0（关闭）或抛错。"""
    config = service.resolve_run_params({})

    rules = service._effective_trade_rules(code, config)

    assert rules["default_limit_pct"] == 9.9
    assert rules["price_limit_pct"] == 9.9


def test_st_limit_requires_explicit_override():
    """ST 无法仅凭代码前缀识别；默认按主板 9.9%，需显式传 5.0。"""
    default_rules = service._effective_trade_rules(
        "sh.600000", service.resolve_run_params({})
    )
    st_rules = service._effective_trade_rules(
        "sh.600000", service.resolve_run_params({"price_limit_pct": 5.0})
    )

    assert default_rules["price_limit_pct"] == 9.9
    assert st_rules["price_limit_pct"] == 5.0


def test_explicit_zero_disables_limit_even_for_growth_board():
    """显式 0 仍表示关闭涨跌停，不能被标的默认阈值覆盖。"""
    rules = service._effective_trade_rules(
        "sz.300001", service.resolve_run_params({"price_limit_pct": 0})
    )

    assert rules["price_limit_pct"] == 0.0
