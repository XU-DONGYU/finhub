"""金融真实性：过户费每边费率与买卖双边计费口径。

代码用 ``transfer_fee_pct`` 表示**每边**费率（%），``round_trip_cost_pct``
按买入、卖出各计一次；文档中的「每边 0.001%」指的就是这个每边费率。
"""
from __future__ import annotations

import pytest

from finhub.backtest5m import engine, service


def test_stamp_tax_rate_is_0_0005():
    """锁定本文件数值断言依赖的印花税前提（2023-08-28 后卖出单边 0.05%）。"""
    assert engine.STAMP_TAX == 0.0005


def test_transfer_fee_single_side():
    """10 万元、单边 0.001% = 1 元；往返计两次 = 2 元 = 0.002%。"""
    cost = engine.round_trip_cost_pct(
        100_000.0,
        fee_pct=0.0,
        min_fee=0.0,
        stamp_tax_rate=0.0,
        transfer_fee_pct=0.001,
    )

    assert cost == pytest.approx(0.002)


def test_transfer_fee_defaults_by_instrument():
    """沪深股票默认 0.001%，ETF 与可转债为 0。"""
    assert service._instrument_trade_rules("sh.600000")["transfer_fee_pct"] == 0.001
    assert service._instrument_trade_rules("sz.000001")["transfer_fee_pct"] == 0.001
    assert service._instrument_trade_rules("sh.510300")["transfer_fee_pct"] == 0.0
    assert service._instrument_trade_rules("sh.113050")["transfer_fee_pct"] == 0.0


def test_transfer_fee_is_not_charged_on_stamp_tax():
    """过户费与印花税是两个独立科目：股票往返成本 = 佣金×2 + 印花税 + 每边过户费×2。

    本用例的硬编码期望值 ``0.102`` 依赖 ``STAMP_TAX == 0.0005``（2023-08-28 后
    的 A 股卖出印花税口径）；若印花税口径变更，必须同步更新下方显式前提断言、
    ``0.102`` 以及 ``docs/technical`` 中的费用说明，避免公式断言与数值断言互相打架。
    """
    assert engine.STAMP_TAX == 0.0005, "印花税口径已变更：请同步更新本用例与 docs/technical"
    amount = 100_000.0

    # 先把两个科目拆开断言，避免只验「合并成本 0.102%」时互相掩盖：
    # 过户费每边 0.001% → 往返 0.002%；印花税卖出单边 0.05%。
    transfer_only = engine.round_trip_cost_pct(
        amount,
        fee_pct=0.0,
        min_fee=0.0,
        stamp_tax_rate=0.0,
        transfer_fee_pct=0.001,
    )
    stamp_only = engine.round_trip_cost_pct(
        amount,
        fee_pct=0.0,
        min_fee=0.0,
        stamp_tax_rate=engine.STAMP_TAX,
        transfer_fee_pct=0.0,
    )
    assert transfer_only == pytest.approx(0.002)
    assert stamp_only == pytest.approx(0.05)

    cost = engine.round_trip_cost_pct(
        amount,
        fee_pct=0.025,
        min_fee=5.0,
        stamp_tax_rate=engine.STAMP_TAX,
        transfer_fee_pct=0.001,
    )

    commission = engine.commission(amount, 0.025, 5.0) * 2
    stamp = amount * engine.STAMP_TAX
    transfer = amount * 0.001 / 100.0 * 2

    assert cost == pytest.approx((commission + stamp + transfer) / amount * 100.0)
    # 50（佣金）+ 50（印花税）+ 2（过户费）= 102 元 → 0.102%。
    assert cost == pytest.approx(0.102)
