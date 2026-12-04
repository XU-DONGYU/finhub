"""Issue #55：未指定 ``price_limit_pct`` 时按标的板块推导默认涨跌停阈值。

这些用例把「代码前缀 → 板块 → 默认阈值」的映射固化成可回归的验收锚点，
并显式覆盖 QA 关注的未知板块降级、裸代码兼容、ST 显式覆盖/关闭，以及
「阈值真正被引擎用于一字板判定」的端到端场景。
"""
from __future__ import annotations

import pytest

from finhub.backtest5m import engine, service

_GRID = {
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


@pytest.mark.parametrize("code", ["sh.999999", "sz.777777"])
def test_unknown_prefixed_code_falls_back(code):
    """带交易所前缀但板块无法识别时降级为主板 9.9%，不得返回 0（关闭）或抛错。"""
    config = service.resolve_run_params({})

    rules = service._effective_trade_rules(code, config)

    assert rules["default_limit_pct"] == 9.9
    assert rules["price_limit_pct"] == 9.9


@pytest.mark.parametrize("code", ["600000", "000001"])
def test_bare_code_handling(code):
    """无 ``sh.``/``sz.`` 前缀的裸代码按股票处理（默认 9.9%），不是「未知板块」。

    这是历史调用方兼容路径：``_instrument_trade_rules`` 在缺少前缀时仍按
    纯数字推断资产类型；显式未知前缀（``sh.999999``）才走降级路径。
    """
    config = service.resolve_run_params({})

    instrument = service._instrument_trade_rules(code)
    rules = service._effective_trade_rules(code, config)

    assert instrument["asset"] == "stock"
    assert instrument["transfer_fee_pct"] == 0.001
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


def test_st_explicit_zero_disables_limit():
    """ST 显式传 0 与成长板块一致：关闭涨跌停，同时保留主板默认值供审计。"""
    rules = service._effective_trade_rules(
        "sh.600000", service.resolve_run_params({"price_limit_pct": 0})
    )

    assert rules["default_limit_pct"] == 9.9, "显式 0 不能抹掉板块默认值"
    assert rules["price_limit_pct"] == 0.0


def test_explicit_zero_disables_limit_even_for_growth_board():
    """显式 0 仍表示关闭涨跌停，不能被标的默认阈值覆盖。"""
    rules = service._effective_trade_rules(
        "sz.300001", service.resolve_run_params({"price_limit_pct": 0})
    )

    assert rules["default_limit_pct"] == 19.9, "显式 0 不能抹掉成长板块默认值"
    assert rules["price_limit_pct"] == 0.0


def test_growth_board_default_limit_blocks_flat_limit_up_bar():
    """端到端：创业板默认 19.9% 阈值必须真正用于一字板判定。

    构造前收 100、次日 ``high == low == 119.9``（+19.9%）的创业板一字涨停；
    持有仓位时当日不得卖出。作为对照，显式关闭涨跌停后同日应正常卖出。
    """
    bars = [
        _bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        _bar("2024-01-03", "09:35", 119.9, 119.9, 119.9, 119.9),
        _bar("2024-01-04", "09:35", 120.0, 122.0, 118.0, 121.0),
    ]
    limit_pct = service._effective_trade_rules(
        "sz.300001", service.resolve_run_params({})
    )["price_limit_pct"]
    assert limit_pct == 19.9

    locked = engine.run_backtest(
        bars, _GRID, 0.025, 5.0, stop_loss_pct=0.0, price_limit_pct=limit_pct
    )
    unlocked = engine.run_backtest(
        bars, _GRID, 0.025, 5.0, stop_loss_pct=0.0, price_limit_pct=0.0
    )

    locked_day1_buys = [
        trade for trade in locked["trades"]
        if trade["side"] == "buy" and trade["trading_day"] == "2024-01-02"
    ]
    unlocked_day1_buys = [
        trade for trade in unlocked["trades"]
        if trade["side"] == "buy" and trade["trading_day"] == "2024-01-02"
    ]
    locked_day2_sells = [
        trade for trade in locked["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]
    unlocked_day2_sells = [
        trade for trade in unlocked["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]

    # 先证明两组回测在锁死日前都已建仓，排除「本来就没仓位可卖」的假阳性。
    assert locked_day1_buys, "锁死组应在 2024-01-02 建仓"
    assert unlocked_day1_buys, "对照组应在 2024-01-02 建仓"
    # 锁死组：一字涨停日不成交；对照组：同一根 bar 以 119.9 卖出，证明阈值是唯一差异。
    assert locked["limit_locked_bars"] == 1
    assert locked["limit_locked_days"] == ["2024-01-03"]
    assert locked_day2_sells == [], "创业板一字涨停日不应成交"
    assert unlocked_day2_sells, "关闭涨跌停后同一根 bar 应可卖出（证明阈值生效）"
    assert all(trade["trading_day"] == "2024-01-03" for trade in unlocked_day2_sells)
    assert all(trade["price"] == pytest.approx(119.9) for trade in unlocked_day2_sells)
