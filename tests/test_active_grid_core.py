"""实盘网格纯计算内核单测：6 级健康状态、等比挂单档位、最低佣金侵蚀、4 态宏观水温。"""
from __future__ import annotations

from finhub.core.active_grid import (
    build_geometric_levels,
    classify_market_regime,
    evaluate_grid_position,
)


def _base_grid(**overrides):
    g = {
        "id": 1,
        "code": "510300",
        "asset": "etf",
        "name": "沪深300ETF",
        "status": "active",
        "lower_price": 3.50,
        "upper_price": 4.20,
        "step_pct": 0.025,
        "lot_shares": 1000,
        "avg_cost": 3.80,
    }
    g.update(overrides)
    return g


def test_build_geometric_levels_respects_bounds():
    levels = build_geometric_levels(3.50, 4.20, 0.025)
    assert len(levels) >= 7
    assert levels[0] == 3.5
    assert levels[-1] <= 4.2001
    assert all(levels[i] < levels[i + 1] for i in range(len(levels) - 1))


def test_evaluate_grid_position_six_health_states():
    g = _base_grid()

    # 1. 无行情
    no_px = evaluate_grid_position(g, close=None)
    assert no_px["health_status"] == "NO_PRICE"
    assert no_px["severity"] == 1

    # 2. 破下沿
    bd = evaluate_grid_position(g, close=3.40, prev_close=3.55, adx=22.0)
    assert bd["health_status"] == "BREAK_DOWN"
    assert bd["severity"] == 6
    assert bd["next_buy_price"] is None

    # 3. 破上沿
    bu = evaluate_grid_position(g, close=4.25, prev_close=4.15, adx=20.0)
    assert bu["health_status"] == "BREAK_UP"
    assert bu["severity"] == 5
    assert bu["next_sell_price"] is None

    # 4. 单边趋势风险 (ADX >= 30)
    tr = evaluate_grid_position(g, close=3.85, prev_close=3.80, adx=33.5)
    assert tr["health_status"] == "TREND_RISK"
    assert tr["severity"] == 4

    # 5. 逼近下沿 (<= 15%)
    nl = evaluate_grid_position(g, close=3.55, prev_close=3.58, adx=18.0)
    assert nl["health_status"] == "NEAR_LOW"
    assert nl["severity"] == 3
    assert nl["next_buy_price"] is not None and nl["next_buy_price"] < 3.55
    assert nl["next_sell_price"] is not None and nl["next_sell_price"] > 3.55

    # 6. 逼近上沿 (>= 85%)
    nh = evaluate_grid_position(g, close=4.12, prev_close=4.08, adx=18.0)
    assert nh["health_status"] == "NEAR_HIGH"
    assert nh["severity"] == 2

    # 7. 正常运行
    norm = evaluate_grid_position(g, close=3.85, prev_close=3.82, adx=21.0)
    assert norm["health_status"] == "NORMAL"
    assert norm["severity"] == 0
    assert norm["next_buy_price"] < 3.85 < norm["next_sell_price"]
    assert norm["pnl_pct"] is not None and norm["pnl_pct"] > 0


def test_evaluate_grid_position_detects_min_fee_erosion():
    # 100 股 * 3.85 = 385 元，按万1 = 0.0385 元 < 5 元最低佣金
    g = _base_grid(lot_shares=100)
    res = evaluate_grid_position(g, close=3.85, fee_pct=0.0001, min_fee=5.0)
    assert res["min_fee_warning"] is True
    assert res["effective_fee_pct"] > 1.0


def test_classify_market_regime_four_states():
    sup = classify_market_regime(
        median_ret_5d=-1.2,
        median_ret_20d=-3.5,
        up_ratio=0.40,
        national_team_status="逆势护盘",
        national_team_net_5d=45e8,
    )
    assert sup["code"] == "SUPPORT_BOTTOM"
    assert sup["label"] == "护盘筑底"

    hot = classify_market_regime(
        median_ret_5d=4.8,
        median_ret_20d=10.5,
        up_ratio=0.80,
        national_team_status="平稳观望",
        national_team_net_5d=0.0,
    )
    assert hot["code"] == "OVERHEATED"

    weak = classify_market_regime(
        median_ret_5d=-3.2,
        median_ret_20d=-8.1,
        up_ratio=0.20,
        national_team_status="平稳观望",
        national_team_net_5d=0.0,
    )
    assert weak["code"] == "WEAK_DRIFT"

    rng = classify_market_regime(
        median_ret_5d=0.6,
        median_ret_20d=1.2,
        up_ratio=0.51,
        national_team_status="平稳观望",
        national_team_net_5d=2e8,
    )
    assert rng["code"] == "RANGE_BOUND"
    assert rng["label"] == "箱体震荡"
