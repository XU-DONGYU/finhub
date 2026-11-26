"""可转债条款、债底、YTM、强赎进度、双低与条款富化单测。

对应旧 tests/test_cb.py，全部离线、确定性。
"""
from __future__ import annotations

import datetime as _dt
import math

import pytest

from finhub.core import cb_engine as cb
from finhub.core import screen_config as config

SAMPLE_COUPON = (
    "本次发行的可转债票面利率设定为第一年0.20%、第二年0.40%、第三年0.80%、"
    "第四年1.50%、第五年2.00%、第六年2.50%。"
)
SAMPLE_REDEEM = (
    "1、到期赎回条款在本次可转债期满后五个交易日内,公司将按债券面值的113%(含最后一期年度利息)的价格"
    "向本次可转债持有人赎回全部未转股的本次可转债。2、有条件赎回条款在本次可转债转股期内,如果公司股票"
    "连续三十个交易日中至少有十五个交易日的收盘价格不低于当期转股价格的130%(含130%)…"
)


# ------------------------------------------------------------------ 条款解析
def test_parse_coupons_chinese_numbering():
    coupons = cb.parse_coupons(SAMPLE_COUPON)
    assert coupons == [0.2, 0.4, 0.8, 1.5, 2.0, 2.5]


def test_parse_coupons_fallback_percentages():
    assert cb.parse_coupons("票面利率为 0.3%、0.5%、1.0%、1.5%") == [0.3, 0.5, 1.0, 1.5]
    assert cb.parse_coupons(None) == []
    assert cb.parse_coupons("") == []


def test_parse_coupons_chinese_numbering_markers():
    coupons = cb.parse_coupons(
        "票面利率：第一年0.1%、第二年0.3%、第三年0.6%、第四年1.0%、第五年1.5%、第六年2.0%。"
    )
    assert coupons == [0.1, 0.3, 0.6, 1.0, 1.5, 2.0]


def test_parse_maturity_price():
    assert cb.parse_maturity_price(SAMPLE_REDEEM) == 113.0
    assert cb.parse_maturity_price(None) is None
    assert cb.parse_maturity_price("无到期条款") is None
    assert cb.parse_maturity_price("按面值的10%") is None


def test_rating_suffix_normalization():
    """东财评级带 sti（评级观察）后缀时也要能解析。"""
    assert cb.rating_rank("AA+sti") == cb.rating_rank("AA+") == 8
    assert cb.rating_rank("AAAsti") == cb.rating_rank("AAA") == 9
    assert cb.rating_rank("AA-sti") == cb.rating_rank("AA-") == 6
    assert cb.rating_rank("BB") == config.RATING_RANK["BB"]
    assert cb.rating_rank(" aa+ ") == 8
    assert cb.rating_rank(None) is None
    assert cb.rating_rank("") is None
    assert cb.rating_rank("未知") is None


def test_discount_rate_by_rating():
    assert cb.discount_rate("AAA") < cb.discount_rate("AA")
    assert cb.discount_rate("AA") < cb.discount_rate("A+")
    assert cb.discount_rate(None) == config.DEFAULT_DISCOUNT_RATE
    assert cb.discount_rate("未知评级") == config.DEFAULT_DISCOUNT_RATE
    assert cb.rating_rank("AA-") >= config.THRESHOLDS["cb"]["min_rating_rank"]
    assert cb.rating_rank("A+") < config.THRESHOLDS["cb"]["min_rating_rank"]


# ------------------------------------------------------------------ 纯债价值 / YTM
def test_pure_bond_value_matches_manual_example(monkeypatch):
    """手册 §3.3 例子：剩余 5 年、票息 0.3/0.5/1.0/1.5、到期赎回 108、y=4% → 约 91.7 元（税前）。"""
    monkeypatch.setattr(config, "COUPON_TAX_RATE", 0.0)
    value = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, 0.04, term_years=5)
    assert value == pytest.approx(91.7, abs=0.2)


def test_pure_bond_value_accepts_rating_or_rate():
    taxed_rating = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, "AA")
    taxed_rate = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, cb.discount_rate("AA"))
    explicit = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, rate=config.DISCOUNT_RATE_BY_RATING["AA"])
    assert taxed_rating == pytest.approx(taxed_rate)
    assert taxed_rating == pytest.approx(explicit)
    # 评级越低折现率越高，债底越低
    assert cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, "AAA") > \
        cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, "A")
    assert cb.pure_bond_value([], 108.0, 5.0, "AA") is None
    assert cb.pure_bond_value([0.3], 108.0, 0.0, "AA") is None


def test_pure_bond_value_taxed_is_lower():
    taxed = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, 0.04, term_years=5)
    assert taxed < 91.7


def test_cash_flows_last_year_uses_maturity_price():
    """到期赎回价已含最后一期利息，最后一年不再单独加票息。"""
    flows = cb._cash_flows([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, term_years=5)
    assert len(flows) == 5
    assert flows[-1][0] == pytest.approx(5.0)
    assert flows[-1][1] == pytest.approx(108.0 - 1.5 * config.COUPON_TAX_RATE)
    assert flows[0][1] == pytest.approx(0.3 * (1 - config.COUPON_TAX_RATE))


def test_ytm_round_trip(monkeypatch):
    """用 4% 算出的债底价格反推 YTM，应该回到 4%。"""
    monkeypatch.setattr(config, "COUPON_TAX_RATE", 0.0)
    price = cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, 0.04, term_years=5)
    r = cb.ytm(price, [0.3, 0.5, 1.0, 1.5], 108.0, 5.0, term_years=5)
    assert r == pytest.approx(0.04, abs=0.005)
    assert cb.ytm(price * 2, [0.3, 0.5, 1.0, 1.5], 108.0, 5.0, term_years=5) < 0.04
    assert cb.ytm(0.0, [0.3], 108.0, 5.0) is None
    assert cb.ytm(100.0, [], 108.0, 5.0) is None


def test_years_left():
    today = _dt.date(2026, 1, 1)
    assert cb.years_left("2028-01-01", today=today) == pytest.approx(2.0, abs=0.01)
    assert cb.years_left(None) is None
    assert cb.years_left("2020-01-01", today=today) == 0.0
    assert cb.years_left("not-a-date", today=today) is None


# ------------------------------------------------------------------ 强赎 / 双低
def test_redeem_progress():
    closes = [(f"2026-01-{i:02d}", 10.0) for i in range(1, 21)]
    closes[0] = ("2026-01-01", 13.0)
    closes[1] = ("2026-01-02", 13.5)
    out = cb.redeem_progress(closes, conv_price=10.0, need=15)
    assert out["days"] == 2
    assert out["triggered"] is False
    assert out["progress"] == pytest.approx(2 / 15)
    all_high = [(f"2026-01-{i:02d}", 20.0) for i in range(1, 21)]
    out2 = cb.redeem_progress(all_high, conv_price=10.0, need=15)
    assert out2["triggered"] is True and out2["progress"] == 1.0


def test_redeem_progress_accepts_plain_closes_and_trigger_ratio():
    closes = [12.9, 13.0, 14.0, 15.0]
    out = cb.redeem_progress(closes, conv_price=10.0)
    assert out["days"] == 3 and out["window_days"] == 4
    out_loose = cb.redeem_progress(closes, conv_price=10.0, trigger_ratio=1.2)
    assert out_loose["days"] == 4
    assert cb.redeem_progress([10.0], conv_price=None)["days"] == 0
    assert cb.redeem_progress([], conv_price=10.0)["days"] == 0


def test_redeem_progress_window():
    closes = [20.0] * 20 + [10.0] * 20
    out = cb.redeem_progress(closes, conv_price=10.0, window=30)
    assert out["window_days"] == 30
    assert out["days"] == 10  # 仅最近 30 天，前 20 天中的 10 天满足
    out_tight = cb.redeem_progress(closes, conv_price=10.0, window=10)
    assert out_tight["days"] == 0


def test_double_low():
    assert cb.double_low(110.0, 0.18) == pytest.approx(128.0)
    assert cb.double_low(None, 0.18) is None
    assert cb.double_low(110.0, None) is None


def test_enrich_metrics_flags_high_premium():
    out = cb.enrich_metrics([], conv_price=10.0, premium_rate=0.005, price=135.0)
    assert out["redeem_triggered"] is True
    assert "疑似已公告强赎" in out["redeem_note"]
    normal = cb.enrich_metrics([], conv_price=10.0, premium_rate=0.2, price=110.0)
    assert normal["redeem_triggered"] is False
    assert normal["redeem_note"] == ""


# ------------------------------------------------------------------ 条款富化
def _profile(**overrides):
    base = {
        "cb_price": 112.0,
        "conv_price": 10.0,
        "stock_price": 11.0,
        "premium_rate": None,
        "conv_value": None,
        "pure_bond_value": None,
        "pure_bond_premium": None,
        "double_low": None,
        "ytm": None,
        "rating": "AA",
        "rating_rank": None,
        "coupons": [0.3, 0.5, 1.0, 1.5],
        "maturity_price": 108.0,
        "remain_years": 5.0,
        "term_years": 5.0,
        "redeem_days": None,
        "redeem_need": None,
        "redeem_progress": None,
        "redeem_triggered": False,
        "redeem_note": "",
        "expire_date": "2031-11-21",
    }
    base.update(overrides)
    return base


def test_enrich_cb_basic_derivations():
    profile = _profile()
    out = cb.enrich_cb(profile)
    # 不修改入参
    assert "pure_bond_value" not in profile or profile["pure_bond_value"] is None
    assert out is not profile
    assert out["conv_value"] == pytest.approx(100.0 / 10.0 * 11.0)
    assert out["premium_rate"] == pytest.approx(112.0 / 110.0 - 1.0)
    assert out["double_low"] == pytest.approx(112.0 + out["premium_rate"] * 100.0)
    assert out["rating_rank"] == 7
    assert out["pure_bond_value"] == pytest.approx(
        cb.pure_bond_value([0.3, 0.5, 1.0, 1.5], 108.0, 5.0, "AA", term_years=5.0))
    assert out["pure_bond_premium"] == pytest.approx(112.0 / out["pure_bond_value"] - 1.0)
    assert out["ytm"] is not None and out["ytm"] < 0.05


def test_enrich_cb_coupon_json_and_text():
    import json as _json
    from_json = cb.enrich_cb(_profile(coupons=None,
                                       coupon_json=_json.dumps([0.2, 0.4, 0.8, 1.2, 1.5])))
    assert from_json["pure_bond_value"] is not None
    from_text = cb.enrich_cb(_profile(coupons=None, coupon_json=None,
                                      interest_rate_explain=SAMPLE_COUPON))
    assert from_text["pure_bond_value"] is not None
    assert from_text["maturity_price"] == 108.0


def test_enrich_cb_redeem_progress_and_trigger():
    closes = [14.0] * 15 + [10.0] * 5
    out = cb.enrich_cb(_profile(redeem_triggered=None), stock_close=closes)
    assert out["redeem_days"] == 15
    assert out["redeem_need"] == 15
    assert out["redeem_progress"] == 1.0
    assert out["redeem_triggered"] is True
    assert "触发线已到" in out["redeem_note"]

    low = cb.enrich_cb(_profile(), stock_close=[10.0] * 30)
    assert low["redeem_days"] == 0
    assert low["redeem_triggered"] is False


def test_enrich_cb_suspected_redemption_note():
    out = cb.enrich_cb(_profile(cb_price=130.0, stock_price=11.0,
                                premium_rate=0.005, redeem_triggered=False))
    assert out["redeem_triggered"] is True
    assert "疑似已公告强赎" in out["redeem_note"]


def test_enrich_cb_preserves_existing_values():
    out = cb.enrich_cb(_profile(pure_bond_value=97.0, ytm=0.02, rating_rank=7,
                                redeem_days=3, redeem_need=15, redeem_progress=0.2,
                                redeem_triggered=False, redeem_note="旧备注"))
    # 已有估值不被覆盖
    assert out["pure_bond_value"] == 97.0
    assert out["ytm"] == 0.02
    assert out["redeem_days"] == 3
    assert out["redeem_progress"] == 0.2
    assert out["redeem_note"] == "旧备注"


def test_enrich_cb_missing_inputs_are_safe():
    out = cb.enrich_cb({})
    assert out == {}
    out2 = cb.enrich_cb({"cb_price": 120.0, "rating": "AAA"})
    assert out2["rating_rank"] == 9
    assert "pure_bond_value" not in out2


def test_safe_float():
    assert cb.safe_float("1.5") == 1.5
    assert cb.safe_float(None) is None
    assert cb.safe_float("abc") is None
    assert cb.safe_float(float("inf")) is None
    assert math.isfinite(cb.safe_float(3))
