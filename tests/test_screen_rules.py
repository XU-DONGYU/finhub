"""筛选规则单测：硬过滤边界、池内百分位打分、网格建议与成本覆盖率。

全部离线、确定性；对应旧 tests/test_rules.py，并补齐边界条件。
"""
from __future__ import annotations

import datetime as _dt
import math

import pytest

from finhub.core import screen_config as config
from finhub.core import screen_rules as rules


def _stock_item(**overrides):
    base = {
        "symbol_id": 1, "asset": "stock", "code": "600000", "name": "浦发银行",
        "listing_date": "2000-01-01", "n_days": 750, "close": 10.5, "prev_close": 10.4,
        "change_pct": 0.01, "as_of": "2026-11-17", "vol_ann": 0.26, "atr": 0.18, "atr_pct": 0.017,
        "amp20": 0.021, "adf_tau": -3.0, "adf_p": 0.03, "adf_p_resid": 0.02, "hurst": 0.42,
        "ar1_b": -0.08, "half_life": 8.6, "adx": 18.0, "p20": 9.6, "p50": 10.4, "p80": 11.2,
        "ch_width": 0.154, "crossings": 9, "slope_ann": 0.03, "avg_amount": 3.0e8,
        "amount_min20": 1.8e8, "turnover": 0.012, "limit_ratio": 0.0, "suspend_ratio": 0.0,
    }
    base.update(overrides)
    return base


def _cb_item(**overrides):
    base = {
        "symbol_id": 2, "asset": "cb", "code": "118061", "name": "测试转债",
        "listing_date": "2025-12-10", "n_days": 200, "close": 112.0, "prev_close": 111.0,
        "change_pct": 0.009, "as_of": "2026-11-17", "vol_ann": 0.32, "atr": 2.1, "atr_pct": 0.019,
        "amp20": 0.022, "adf_tau": -3.2, "adf_p": 0.02, "hurst": 0.40, "ar1_b": -0.09,
        "half_life": 7.7, "adx": 17.0, "p20": 104.0, "p50": 111.0, "p80": 118.0, "ch_width": 0.126,
        "crossings": 11, "slope_ann": 0.04, "avg_amount": 5.0e7, "amount_min20": 2.0e7,
        "turnover": 0.05, "limit_ratio": 0.004, "suspend_ratio": 0.0,
        "cb_price": 112.0, "conv_price": 10.0, "conv_value": 105.0, "premium_rate": 0.0667,
        "pure_bond_value": 96.0, "pure_bond_premium": 0.1667, "double_low": 118.7,
        "redeem_trig_price": 13.0, "put_trig_price": 7.0, "maturity_price": 110.0,
        "remain_years": 4.2, "issue_scale": 8.0, "rating": "AA", "rating_rank": 7,
        "redeem_days": 3, "redeem_need": 15, "redeem_progress": 0.2, "redeem_triggered": False,
        "redeem_note": "", "ytm": 0.012, "start_convert_date": "2026-05-27",
        "expire_date": "2031-11-21", "_stock_metrics": {"adx": 19.0, "hurst": 0.44},
    }
    base.update(overrides)
    return base


# ------------------------------------------------------------------ 硬过滤
def test_stock_passes_and_scores():
    items = rules.evaluate_pool("stock", [_stock_item()])
    it = items[0]
    assert it["passed"] is True, it["fail_reasons"]
    assert 0 <= it["score"] <= 100
    assert it["grade"] in ("A", "B", "C")
    plan = it["plan"]
    assert plan["lower"] < plan["upper"]
    assert config.GRID["stock"]["min_grids"] <= plan["grids"] <= config.GRID["stock"]["max_grids"]
    assert plan["step_pct"] >= config.GRID["stock"]["min_step"]
    assert plan["cost_cover"] > 2
    assert plan["capital"] == config.DEFAULT_CAPITAL
    assert plan["grid_amount"] == pytest.approx(
        config.DEFAULT_CAPITAL * (1 - config.GRID["stock"]["base_position"]) / plan["grids"],
        abs=1.0)
    assert it["reasons"]
    assert isinstance(it["flags"], list)


def test_hard_filter_missing_values_fail_closed():
    items = rules.evaluate_pool("stock", [_stock_item(vol_ann=None, limit_ratio=None,
                                                      suspend_ratio=None)])
    it = items[0]
    assert it["passed"] is False
    assert any("波动率下限" in r for r in it["fail_reasons"])
    # 涨跌停/停牌缺失按「不惩罚」处理（旧口径：None 视为通过）
    assert not any("涨跌停" in r for r in it["fail_reasons"])
    assert not any("停牌" in r for r in it["fail_reasons"])


def test_stock_fails_liquidity():
    items = rules.evaluate_pool("stock", [_stock_item(avg_amount=1.0e7)])
    it = items[0]
    assert it["passed"] is False
    assert any("日均成交额" in r for r in it["fail_reasons"])


def test_liquidity_boundary():
    assert rules.evaluate_pool("stock", [_stock_item(avg_amount=5.0e7)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(avg_amount=5.0e7 - 1)])[0]["passed"] is False


def test_history_boundary():
    assert rules.evaluate_pool("stock", [_stock_item(n_days=500)])[0]["passed"] is True
    failed = rules.evaluate_pool("stock", [_stock_item(n_days=499)])[0]
    assert failed["passed"] is False
    assert any("历史样本" in r for r in failed["fail_reasons"])


def test_listing_boundary():
    today = _dt.date.today()
    old_enough = (today - _dt.timedelta(days=config.THRESHOLDS["stock"]["min_listing_days"])).isoformat()
    too_young = (today - _dt.timedelta(days=364)).isoformat()
    assert rules.evaluate_pool("stock", [_stock_item(listing_date=old_enough)])[0]["passed"] is True
    failed = rules.evaluate_pool("stock", [_stock_item(listing_date=too_young)])[0]
    assert failed["passed"] is False
    assert any("上市满期" in r for r in failed["fail_reasons"])


def _listing_check(asset: str, days: int) -> dict:
    """取「上市满期」检查项的 detail，用于断言资产阈值文案。"""
    listing = (_dt.date.today() - _dt.timedelta(days=days)).isoformat()
    item = _stock_item(asset=asset, listing_date=listing)
    if asset == "etf":
        item.update(code="510300", name="沪深300ETF", avg_amount=3.0e8)
    elif asset == "us_etf":
        item.update(code="QQQ", name="纳指100ETF", avg_amount=3.0e8)
    checks = rules.checks_for(asset, item, None, None)
    return next(check for check in checks if check["name"] == "上市满期")


def test_etf_listing_detail_shows_one_year():
    """ETF 阈值是 365 天，不能沿用 A 股的「2 年」硬编码。"""
    check = _listing_check("etf", config.THRESHOLDS["etf"]["min_listing_days"])
    assert check["pass"] is True
    assert check["detail"] == "要求 ≥ 365 天（1 年）"


def test_us_etf_listing_detail_shows_one_year():
    check = _listing_check("us_etf", config.THRESHOLDS["us_etf"]["min_listing_days"])
    assert check["pass"] is True
    assert check["detail"] == "要求 ≥ 365 天（1 年）"


def test_stock_listing_detail_keeps_two_years():
    check = _listing_check("stock", config.THRESHOLDS["stock"]["min_listing_days"])
    assert check["pass"] is True
    assert check["detail"] == "要求 ≥ 730 天（2 年）"


@pytest.mark.parametrize("asset", ["etf", "us_etf"])
def test_short_listing_detail_still_reports_threshold_years(asset):
    """未满阈值时 detail 仍应显示该资产的真实阈值，而不是上市天数或错误年数。"""
    check = _listing_check(asset, config.THRESHOLDS[asset]["min_listing_days"] - 1)
    assert check["pass"] is False
    assert check["detail"] == "要求 ≥ 365 天（1 年）"


def test_etf_listing_365_and_stock_730_boundaries():
    """ETF 上市门槛是 365 天（1 年），不是股票的 730 天（2 年）。"""
    today = _dt.date.today()

    def listing(days: int) -> str:
        return (today - _dt.timedelta(days=days)).isoformat()

    etf = _stock_item(asset="etf", code="510300", name="沪深300ETF", avg_amount=2.0e8)
    assert rules.evaluate_pool("etf", [dict(etf, listing_date=listing(365))])[0]["passed"] is True
    etf_failed = rules.evaluate_pool("etf", [dict(etf, listing_date=listing(364))])[0]
    assert etf_failed["passed"] is False
    assert any("上市满期" in reason for reason in etf_failed["fail_reasons"])

    assert rules.evaluate_pool("stock", [_stock_item(listing_date=listing(730))])[0]["passed"] is True
    stock_failed = rules.evaluate_pool("stock", [_stock_item(listing_date=listing(729))])[0]
    assert stock_failed["passed"] is False
    assert any("上市满期" in reason for reason in stock_failed["fail_reasons"])


def test_listing_threshold_detail_supports_non_integer_years():
    """非整年阈值也要动态换算，不能只特判 365/730。"""
    assert rules._listing_threshold_detail(365) == "要求 ≥ 365 天（1 年）"
    assert rules._listing_threshold_detail(730) == "要求 ≥ 730 天（2 年）"
    assert rules._listing_threshold_detail(548) == "要求 ≥ 548 天（约 1.5 年）"


def test_stock_fails_st_name():
    assert rules.evaluate_pool("stock", [_stock_item(name="*ST测试")])[0]["passed"] is False
    assert rules.evaluate_pool("stock", [_stock_item(name="退市整理")])[0]["passed"] is False
    assert rules.evaluate_pool("stock", [_stock_item(name="浦发银行")])[0]["passed"] is True


def test_stock_fails_half_life():
    assert rules.evaluate_pool("stock", [_stock_item(half_life=45.0)])[0]["passed"] is False


def test_half_life_boundary():
    lo, hi = config.THRESHOLDS["stock"]["half_life_range"]
    assert rules.evaluate_pool("stock", [_stock_item(half_life=lo)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(half_life=hi)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(half_life=lo - 0.1)])[0]["passed"] is False
    assert rules.evaluate_pool("stock", [_stock_item(half_life=hi + 0.1)])[0]["passed"] is False
    # 回归系数必须为负（b >= 0 表示没有回归）
    assert rules.evaluate_pool("stock", [_stock_item(ar1_b=0.01)])[0]["passed"] is False


def test_volatility_min_boundary():
    min_vol = config.THRESHOLDS["stock"]["min_vol"]
    assert rules.evaluate_pool("stock", [_stock_item(vol_ann=min_vol)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(vol_ann=min_vol - 1e-6)])[0]["passed"] is False


def test_limit_and_suspend_boundary():
    max_lim = config.THRESHOLDS["stock"]["max_limit_ratio"]
    assert rules.evaluate_pool("stock", [_stock_item(limit_ratio=max_lim)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(limit_ratio=max_lim + 1e-6)])[0]["passed"] is False
    max_sus = config.THRESHOLDS["stock"]["max_suspend_ratio"]
    assert rules.evaluate_pool("stock", [_stock_item(suspend_ratio=max_sus)])[0]["passed"] is True
    assert rules.evaluate_pool("stock", [_stock_item(suspend_ratio=max_sus + 1e-6)])[0]["passed"] is False


def test_etf_amount_threshold_higher():
    etf = _stock_item(asset="etf", code="510300", name="沪深300ETF", avg_amount=6.0e7)
    etf.pop("turnover", None)
    items = rules.evaluate_pool("etf", [etf])
    assert items[0]["passed"] is False  # ETF 要求 1 亿以上


def test_etf_money_name_rejected():
    etf = _stock_item(asset="etf", code="511990", name="华宝货币ETF", avg_amount=5.0e8)
    items = rules.evaluate_pool("etf", [etf])
    assert items[0]["passed"] is False
    assert any("货币/现金" in r for r in items[0]["fail_reasons"])


def test_min_volatility_hard_rule():
    """类现金/超短债的低波品种要被波动率下限淘汰。"""
    low = _stock_item(symbol_id=3, code="511990", name="某短债ETF", vol_ann=0.012, atr_pct=0.001)
    items = rules.evaluate_pool("us_etf", [dict(low, asset="us_etf")])
    assert items[0]["passed"] is False
    assert any("波动率下限" in r for r in items[0]["fail_reasons"])


# ------------------------------------------------------------------ 可转债硬过滤
def test_cb_passes_and_plan_bounds():
    items = rules.evaluate_pool("cb", [_cb_item()])
    it = items[0]
    assert it["passed"] is True, it["fail_reasons"]
    plan = it["plan"]
    assert plan["lower"] >= 95.0
    assert plan["upper"] <= 135.0
    assert plan["lower"] < it["close"] < plan["upper"]
    assert plan["step_pct"] >= config.GRID["cb"]["min_step"]
    assert config.GRID["cb"]["min_grids"] <= plan["grids"] <= config.GRID["cb"]["max_grids"]
    assert it["score_detail"]["terms"] >= 0
    assert any("双低值" in r for r in it["reasons"])
    assert any("评级" in r for r in it["reasons"])


def test_cb_fails_price_range():
    assert rules.evaluate_pool("cb", [_cb_item(close=140.0, cb_price=140.0)])[0]["passed"] is False
    assert rules.evaluate_pool("cb", [_cb_item(close=90.0, cb_price=90.0)])[0]["passed"] is False
    lo, hi = config.THRESHOLDS["cb"]["price_range"]
    assert rules.evaluate_pool("cb", [_cb_item(close=lo, cb_price=lo)])[0]["passed"] is True
    assert rules.evaluate_pool("cb", [_cb_item(close=hi, cb_price=hi)])[0]["passed"] is True


def test_cb_premium_boundary():
    assert rules.evaluate_pool("cb", [_cb_item(premium_rate=0.30)])[0]["passed"] is True
    failed = rules.evaluate_pool("cb", [_cb_item(premium_rate=0.45)])[0]
    assert failed["passed"] is False
    assert any("转股溢价率" in r for r in failed["fail_reasons"])


def test_cb_pure_bond_premium_boundary():
    assert rules.evaluate_pool("cb", [_cb_item(pure_bond_premium=0.30)])[0]["passed"] is True
    failed = rules.evaluate_pool("cb", [_cb_item(pure_bond_premium=0.31)])[0]
    assert any("纯债溢价率" in r for r in failed["fail_reasons"])


def test_cb_issue_scale_boundary():
    lo, hi = config.THRESHOLDS["cb"]["issue_scale_range"]
    assert rules.evaluate_pool("cb", [_cb_item(issue_scale=lo)])[0]["passed"] is True
    assert rules.evaluate_pool("cb", [_cb_item(issue_scale=hi)])[0]["passed"] is True
    assert rules.evaluate_pool("cb", [_cb_item(issue_scale=1.0)])[0]["passed"] is False
    assert rules.evaluate_pool("cb", [_cb_item(issue_scale=25.0)])[0]["passed"] is False


def test_cb_fails_rating():
    items = rules.evaluate_pool("cb", [_cb_item(rating="A+", rating_rank=5)])
    assert any("信用评级" in r for r in items[0]["fail_reasons"])
    assert rules.evaluate_pool("cb", [_cb_item(rating="AA-", rating_rank=6)])[0]["passed"] is True


def test_cb_redeem_boundary():
    max_progress = config.THRESHOLDS["cb"]["max_redeem_progress"]
    assert rules.evaluate_pool("cb", [_cb_item(redeem_progress=max_progress - 0.01)])[0]["passed"] is True
    assert rules.evaluate_pool("cb", [_cb_item(redeem_progress=max_progress)])[0]["passed"] is False
    items = rules.evaluate_pool("cb", [_cb_item(redeem_triggered=True, redeem_progress=1.0,
                                                redeem_days=15)])
    assert any("强赎" in r for r in items[0]["fail_reasons"])


def test_cb_fails_short_remain():
    items = rules.evaluate_pool("cb", [_cb_item(remain_years=0.8)])
    assert any("剩余期限" in r for r in items[0]["fail_reasons"])
    assert rules.evaluate_pool("cb", [_cb_item(remain_years=1.5)])[0]["passed"] is True


def test_cb_ytm_boundary():
    min_ytm = config.THRESHOLDS["cb"]["min_ytm"]
    assert rules.evaluate_pool("cb", [_cb_item(ytm=min_ytm + 1e-6)])[0]["passed"] is True
    assert rules.evaluate_pool("cb", [_cb_item(ytm=min_ytm)])[0]["passed"] is False


def test_cb_stock_st_filter():
    items = rules.evaluate_pool("cb", [_cb_item(_stock_metrics={"name": "*ST正股"})])
    assert items[0]["passed"] is False
    assert any("正股非 ST" in r for r in items[0]["fail_reasons"])


def test_cb_plan_notes():
    items = rules.evaluate_pool("cb", [_cb_item()])
    assert any("纯债价值" in n for n in items[0]["plan"]["notes"])


# ------------------------------------------------------------------ 打分
def test_range_score():
    assert rules.range_score(0.25, 0.15, 0.40) == 1.0
    assert rules.range_score(0.15, 0.15, 0.40) == 1.0
    assert 0 < rules.range_score(0.10, 0.15, 0.40) < 1
    assert rules.range_score(1.0, 0.15, 0.40) == 0.0
    assert rules.range_score(None, 0.15, 0.40) == 0.5
    assert rules.range_score(float("nan"), 0.15, 0.40) == 0.5


def test_ranks_monotone_and_ties():
    ranks = rules._ranks([1.0, 2.0, 3.0, None])
    assert ranks[0] < ranks[1] < ranks[2]
    assert ranks[3] == 0.5
    assert rules._ranks([5.0, 5.0]) == [0.5, 0.5]
    assert rules._ranks([None, None]) == [0.5, 0.5]
    assert rules._ranks([]) == []


def test_build_pool_percentile():
    items = [
        {"symbol_id": 1, "adf_p": 0.01, "hurst": 0.4, "half_life": 5.0,
         "avg_amount": 1e8, "double_low": 120.0},
        {"symbol_id": 2, "adf_p": 0.10, "hurst": 0.5, "half_life": 10.0,
         "avg_amount": 2e8, "double_low": 130.0},
        {"symbol_id": 3, "adf_p": 0.05, "hurst": 0.6, "half_life": 15.0,
         "avg_amount": 3e8, "double_low": 140.0},
    ]
    pool = rules.build_pool(items)
    assert pool["avg_amount"][1] < pool["avg_amount"][2] < pool["avg_amount"][3]
    assert pool["double_low"][1] < pool["double_low"][2] < pool["double_low"][3]
    # 数值越大 rank 越大（adf_p 对均值回归是负向指标，由调用方取 1-rank）
    assert pool["adf_p"][1] == pytest.approx(0.0)
    assert pool["adf_p"][3] == pytest.approx(0.5)
    assert pool["adf_p"][2] == pytest.approx(1.0)
    assert set(pool["hurst"]) == {1, 2, 3}


def test_scores_are_relative_within_pool():
    """同一池内，波动率更合适的标的波动性得分应更高。"""
    good = _stock_item(symbol_id=1, code="600000", vol_ann=0.25)
    bad = _stock_item(symbol_id=2, code="600001", vol_ann=0.90)
    items = rules.evaluate_pool("stock", [good, bad])
    scores = {it["code"]: it["score_detail"]["volatility"] for it in items}
    assert scores["600000"] > scores["600001"]


def test_pool_uses_only_passed_items_when_enough():
    """>=3 个通过时，池内百分位只统计通过者，未通过者拿默认 0.5。"""
    passed = [
        _stock_item(symbol_id=1, code="600000", avg_amount=1e8),
        _stock_item(symbol_id=2, code="600001", avg_amount=2e8),
        _stock_item(symbol_id=3, code="600002", avg_amount=3e8),
    ]
    failed = _stock_item(symbol_id=4, code="600003", avg_amount=1e12, half_life=45.0)
    items = rules.evaluate_pool("stock", passed + [failed])
    by_code = {it["code"]: it for it in items}
    assert by_code["600001"]["score_detail"]["liquidity"] < by_code["600002"]["score_detail"]["liquidity"]
    assert by_code["600000"]["score_detail"]["liquidity"] < by_code["600001"]["score_detail"]["liquidity"]
    # 未通过者不在池内：成交额 rank 回落到默认 0.5
    turnover_score = rules.clamp(1.0 - abs(0.012 - 0.03) / 0.07, 0.0, 1.0)
    expected = round(0.7 * 0.5 + 0.3 * turnover_score, 4)
    assert by_code["600003"]["score_detail"]["liquidity"] == pytest.approx(expected, abs=1e-4)
    assert by_code["600003"]["passed"] is False
    assert by_code["600003"]["grade"] == "-"


def test_grade_boundaries():
    assert rules.grade_for(config.GRADE_A) == "A"
    assert rules.grade_for(config.GRADE_A - 0.1) == "B"
    assert rules.grade_for(config.GRADE_B) == "B"
    assert rules.grade_for(config.GRADE_B - 0.1) == "C"


def test_score_detail_weights_and_total():
    it = rules.evaluate_pool("stock", [_stock_item()])[0]
    detail = it["score_detail"]
    assert detail["weights"] is config.SCORE_WEIGHTS["stock"]
    weighted = sum(detail[k] * detail["weights"][k] for k in detail["weights"])
    assert detail["total"] == pytest.approx(round(weighted, 4), abs=1e-4)


# ------------------------------------------------------------------ 网格建议 / 成本覆盖
def test_cost_cover_hard_rule(monkeypatch):
    """格距低于 2 倍成本时应该被淘汰（成本覆盖率是硬条件）。"""
    it = _stock_item(atr_pct=0.0005)  # ATR% 极低 -> 格距被压到下限 0.8%，仍然覆盖
    items = rules.evaluate_pool("stock", [it])
    assert items[0]["plan"]["cost_cover"] == pytest.approx(0.008 / 0.0010, rel=0.01)
    assert items[0]["passed"] is True

    monkeypatch.setitem(config.ROUND_TRIP_COST, "stock", 0.01)
    failing = _stock_item()
    items = rules.evaluate_pool("stock", [failing])
    assert items[0]["passed"] is False
    assert any("成本覆盖率" in r for r in items[0]["fail_reasons"])
    assert any(c["name"] == "成本覆盖率" and not c["pass"] for c in items[0]["checks"])
    assert items[0]["grade"] == "-"


def test_plan_for_zero_price():
    plan = rules.plan_for("stock", {"close": 0.0, "atr_pct": 0.02}, None, "无价格")
    assert plan["lower"] is None
    assert plan["grids"] == 0
    assert plan["cost_cover"] is None
    assert plan["notes"]


def test_plan_clamps_atr_step():
    low = rules.plan_for("stock", {"close": 10.0, "atr_pct": 0.0001, "p20": 9.0, "p80": 11.0},
                         None, "低波")
    assert low["step_pct"] == pytest.approx(config.GRID["stock"]["min_step"])
    # 高 ATR% 时格距先被压到上限；若区间装不下最小格数，按最小格数重算
    narrow = rules.plan_for("stock", {"close": 10.0, "atr_pct": 0.50, "p20": 9.0, "p80": 11.0},
                            None, "高波窄区间")
    assert narrow["step_pct"] == pytest.approx(0.04)
    wide = rules.plan_for("stock", {"close": 10.0, "atr_pct": 0.50, "p20": 5.0, "p80": 15.0},
                          None, "高波宽区间")
    assert wide["step_pct"] == pytest.approx(config.GRID["stock"]["max_step"])
    assert wide["grids"] == config.GRID["stock"]["max_grids"]


def test_plan_narrow_band_uses_min_grids():
    m = {"close": 10.0, "atr_pct": 0.001, "p20": 9.99, "p80": 10.01}
    plan = rules.plan_for("stock", m, None, "窄区间")
    assert plan["grids"] == config.GRID["stock"]["min_grids"]
    assert plan["per_grid_pct"] == pytest.approx(
        (1 - config.GRID["stock"]["base_position"]) / config.GRID["stock"]["min_grids"], abs=1e-6)


# ------------------------------------------------------------------ 原地补充字段
def test_evaluate_pool_in_place_and_empty():
    assert rules.evaluate_pool("stock", []) == []
    items = [_stock_item()]
    out = rules.evaluate_pool("stock", items)
    assert out is items
    it = items[0]
    for key in ("passed", "fail_reasons", "checks", "score", "grade", "score_detail",
                "plan", "reasons", "flags"):
        assert key in it
    # 未通过标的：reasons 置空，但仍保留得分便于比较
    failed = rules.evaluate_pool("stock", [_stock_item(n_days=100)])[0]
    assert failed["passed"] is False
    assert failed["reasons"] == []
    assert isinstance(failed["score"], float)
    assert failed["grade"] == "-"
    assert failed["fail_reasons"]


def test_build_flags_for_trend_and_limit():
    it = _stock_item(adx=35.0, slope_ann=0.5, ch_width=0.9, limit_ratio=0.05)
    flags = rules.build_flags("stock", it, {"lower": 9.0, "upper": 11.0})
    assert any("ADX" in f for f in flags)
    assert any("斜率" in f for f in flags)
    assert any("分位通道" in f for f in flags)
    assert any("涨跌停" in f for f in flags)
    assert any("低于建议下轨" in f for f in
               rules.build_flags("stock", it, {"lower": 12.0, "upper": 13.0}))
    assert any("高于建议上轨" in f for f in
               rules.build_flags("stock", it, {"lower": 5.0, "upper": 6.0}))


def test_build_flags_for_cb():
    it = _cb_item(redeem_triggered=True, pure_bond_premium=0.40, rating_rank=4)
    flags = rules.build_flags("cb", it, {"lower": 95.0, "upper": 135.0})
    assert any("强赎" in f for f in flags)
    assert any("纯债溢价率" in f for f in flags)
    assert any("评级低于 AA-" in f for f in flags)
    half = rules.build_flags("cb", _cb_item(redeem_progress=0.6),
                             {"lower": 95.0, "upper": 135.0})
    assert any("进度过半" in f for f in half)


def test_fmt_helpers():
    assert rules._fmt_amount(3.2e8) == "3.20 亿元"
    assert rules._fmt_amount(5.0e7) == "5000 万元"
    assert rules._fmt_amount(1234) == "1234 元"
    assert rules._fmt_amount(None) == "--"
    assert rules._fmt_pct(0.123, 2) == "12.30%"
    assert rules._fmt_pct(None) == "--"
    assert rules._name_is_st("*st测试") and rules._name_is_st("退市")
    assert not rules._name_is_st("贵州茅台")
    assert math.isfinite(rules.clamp(5, 0, 1))


def test_plan_tick_alignment_and_lot_affordability():
    # 股票 0.01 元 tick 对齐 & 高价股一手资金不足提示
    high_px = _stock_item(close=200.0, p20=180.1234, p80=220.5678, atr_pct=0.02)
    items = rules.evaluate_pool("stock", [high_px])
    it = items[0]
    plan = it["plan"]
    assert plan["tick_size"] == 0.01
    assert plan["lower"] == round(plan["lower"], 2)
    assert plan["upper"] == round(plan["upper"], 2)
    assert plan["lot_size"] == 100
    assert plan["lot_affordable"] is False
    assert plan["shares_per_grid"] == 0
    assert any("不足 1 手" in f for f in it["flags"])

    # ETF 0.001 元 tick 对齐
    etf_it = _stock_item(asset="etf", code="510300", name="沪深300ETF",
                         close=3.856, p20=3.5123, p80=4.1234, avg_amount=2.0e8)
    etf_res = rules.evaluate_pool("etf", [etf_it])[0]
    assert etf_res["plan"]["tick_size"] == 0.001
    assert etf_res["plan"]["lot_affordable"] is True
    assert etf_res["plan"]["shares_per_grid"] >= 100


def test_price_position_favors_mid_low_box_over_chasing_high():
    low_pos = _stock_item(symbol_id=10, code="600001", close=10.0, p20=9.6, p80=11.2)
    high_pos = _stock_item(symbol_id=11, code="600002", close=12.2, p20=9.6, p80=11.2)
    res = rules.evaluate_pool("stock", [low_pos, high_pos])
    assert res[0]["score_detail"]["stability"] > res[1]["score_detail"]["stability"]
    assert res[0]["score"] > res[1]["score"]
