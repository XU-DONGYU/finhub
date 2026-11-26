"""ETF 申赎信号引擎离线单测（对应旧 ashare/calc/signals.py 口径）。"""
from __future__ import annotations

import datetime as dt

import pytest

from finhub.core.etf_flow import (
    AMOUNT_THRESHOLD,
    P99_COLD_START,
    EtfInput,
    SignalEngine,
    p99,
    robust_z,
)


def days(n: int, start: dt.date = dt.date(2026, 1, 1)) -> list[str]:
    return [(start + dt.timedelta(days=i)).isoformat() for i in range(n)]


def make_etf(code: str, name: str, group_id: str, day_list: list[str], *,
             r_by_day: dict[str, float] | None = None,
             nav_by_day: dict[str, float] | None = None,
             s0: int = 1_000_000_000, nav: float = 10.0,
             listed_on: str | None = None,
             prelim: set[str] | None = None) -> EtfInput:
    """按日收益率反推份额序列；未指定的日期 r=0（份额不变）。"""
    r_by_day = r_by_day or {}
    nav_by_day = nav_by_day or {}
    shares = {day_list[0]: s0}
    s = s0
    for d in day_list[1:]:
        s += round(r_by_day.get(d, 0.0) * s)
        shares[d] = s
    navs = {d: nav_by_day.get(d, nav) for d in day_list}
    return EtfInput(code=code, name=name, group_id=group_id, shares=shares, nav=navs,
                    listed_on=listed_on, prelim=set(prelim or ()))


def alt_schedule(day_list: list[str], trigger_day: str | None = None,
                 trigger_r: float = 0.12, amp: float = 0.001) -> dict[str, float]:
    r = {d: (amp if i % 2 else -amp) for i, d in enumerate(day_list[1:], start=1)}
    if trigger_day is not None:
        r[trigger_day] = trigger_r
    return r


# ---------------------------------------------------------------- 基础函数
def test_robust_z_and_mad_zero():
    z, status = robust_z(3.0, [1.0, 2.0, 3.0])
    assert status == "ok"
    assert z == pytest.approx((3.0 - 2.0) / (1.4826 * 1.0))
    assert robust_z(5.0, [2.0, 2.0, 2.0]) == (None, "mad_zero")


def test_p99_uses_numpy_linear_abs():
    assert p99([float(i) for i in range(1, 101)]) == pytest.approx(99.01)
    assert p99([-1.0, 1.0]) == pytest.approx(1.0)
    assert P99_COLD_START == 0.027


# ---------------------------------------------------------------- L1 冷启动 / 触发
def test_l1_cold_start_trigger():
    day_list = days(50)
    trigger = day_list[-1]
    etf = make_etf("510300", "沪深300ETF", "000300", day_list,
                   r_by_day=alt_schedule(day_list, trigger, 0.12))
    eng = SignalEngine(day_list, [etf]).run()
    row = eng.rows[trigger]["510300"]
    assert row.status == "final"
    assert row.l1 is True
    assert row.direction == "in"
    assert row.qualified_days == 48
    assert row.r == pytest.approx(0.12, abs=1e-6)
    assert row.z is not None and row.z > 6
    assert row.r_p99 == pytest.approx(0.027)
    assert row.p99_basis == "cold_start"
    assert row.p99_basis_days is None
    assert abs(row.amount) >= AMOUNT_THRESHOLD
    # 单只 ETF 组不成 L2（分支 A 需 ≥2 只同向 L1）
    assert eng.groups[trigger]["000300"].l2 is False


def test_l1_requires_amount_threshold():
    day_list = days(50)
    trigger = day_list[-1]
    etf = make_etf("510300", "小规模ETF", "000300", day_list,
                   r_by_day=alt_schedule(day_list, trigger, 0.12), nav=1.0)
    eng = SignalEngine(day_list, [etf]).run()
    row = eng.rows[trigger]["510300"]
    assert row.z is not None and abs(row.z) >= 6
    assert row.amount is not None and abs(row.amount) < AMOUNT_THRESHOLD
    assert row.l1 is False


def test_l1_not_triggered_when_mad_zero():
    day_list = days(50)
    trigger = day_list[-1]
    # 之前合格日 r 全为 0 → MAD=0 → 不判定
    etf = make_etf("510300", "无波动ETF", "000300", day_list,
                   r_by_day={trigger: 0.12})
    eng = SignalEngine(day_list, [etf]).run()
    row = eng.rows[trigger]["510300"]
    assert row.status == "final"
    assert row.qualified_days == 48
    assert row.z is None and row.z_status == "mad_zero"
    assert row.l1 is False


def test_l1_excluded_from_history_after_hit():
    day_list = days(51)
    trigger = day_list[-2]
    etf = make_etf("510300", "沪深300ETF", "000300", day_list,
                   r_by_day=alt_schedule(day_list, trigger, 0.12))
    eng = SignalEngine(day_list, [etf]).run()
    hit = eng.rows[trigger]["510300"]
    after = eng.rows[day_list[-1]]["510300"]
    assert hit.l1 is True
    assert hit.qualified_days == 48
    # Q7：命中 L1 的当日 r 不写入历史 → 次日合格日数不增
    assert after.qualified_days == 48
    assert after.l1 is False


# ---------------------------------------------------------------- 排除规则
def test_split_suspect_excluded_and_not_in_history():
    day_list = days(51)
    split_day = day_list[46]
    r = alt_schedule(day_list)
    r[split_day] = 0.5
    etf = make_etf("588050", "科创50ETF", "000688", day_list, r_by_day=r,
                   nav_by_day={split_day: 8.0})
    eng = SignalEngine(day_list, [etf]).run()
    row = eng.rows[split_day]["588050"]
    assert row.status == "split_suspect"
    assert row.l1 is False
    assert row.qualified_days == 45
    # 疑似拆分日不写入历史
    assert eng.rows[day_list[47]]["588050"].qualified_days == 45
    assert eng.rows[day_list[47]]["588050"].status == "final"


def test_new_listing_excluded_20_days():
    day_list = days(40)
    listed = day_list[5]
    r = alt_schedule(day_list)
    r[listed] = 0.12
    etf = make_etf("159915", "新ETF", "399006", day_list, r_by_day=r, listed_on=listed)
    eng = SignalEngine(day_list, [etf]).run()
    first = eng.rows[listed]["159915"]
    assert first.status == "new_listing"
    assert first.l1 is False
    # 上市日之前（序列内）与上市后 20 日均按新上市排除，不写入历史
    assert first.qualified_days == 0
    assert eng.rows[day_list[1]]["159915"].status == "new_listing"
    assert eng.rows[day_list[24]]["159915"].status == "new_listing"   # 第 20 日仍排除
    assert eng.rows[day_list[25]]["159915"].status == "final"         # 第 21 日恢复
    # 上市日早于序列起点 → 不按新上市处理
    old = make_etf("510300", "老ETF", "000300", day_list, r_by_day=r,
                   listed_on="2025-01-01")
    eng2 = SignalEngine(day_list, [old]).run()
    assert eng2.rows[day_list[1]]["510300"].status == "final"


def test_prelim_day_excluded():
    day_list = days(40)
    prelim_day = day_list[10]
    etf = make_etf("510300", "沪深300ETF", "000300", day_list,
                   r_by_day=alt_schedule(day_list, prelim_day, 0.12),
                   prelim={prelim_day})
    eng = SignalEngine(day_list, [etf]).run()
    row = eng.rows[prelim_day]["510300"]
    assert row.status == "prelim"
    assert row.l1 is False
    assert row.qualified_days == 9
    assert eng.rows[day_list[11]]["510300"].qualified_days == 9


def test_missing_share_day():
    day_list = days(10)
    etf = make_etf("510300", "沪深300ETF", "000300", day_list)
    del etf.shares[day_list[5]]
    eng = SignalEngine(day_list, [etf]).run()
    assert eng.rows[day_list[5]]["510300"].status == "missing"
    # 下一日 s_prev 缺失 → 也缺
    assert eng.rows[day_list[6]]["510300"].status == "missing"


# ---------------------------------------------------------------- L2 分支 A/B
def test_group_branch_a_and_b_trigger():
    day_list = days(71)
    trigger = day_list[-2]
    a = make_etf("510300", "沪深300ETF华泰柏瑞", "G", day_list,
                 r_by_day=alt_schedule(day_list, trigger, 0.12))
    b = make_etf("510330", "沪深300ETF华夏", "G", day_list,
                 r_by_day=alt_schedule(day_list, trigger, 0.12))
    eng = SignalEngine(day_list, [a, b], group_names={"G": "测试组"}).run()
    g = eng.groups[trigger]["G"]
    assert g.n == 2 and g.n_total == 2
    assert g.direction == "in"
    assert g.branch_a is True and g.l1_same_dir == 2
    assert g.branch_b is True and g.b_status == "ok"
    assert g.p99_basis_days == 68          # 触发日前 68 个组合计合格日
    assert g.qualified_days == 68
    assert g.direction_conflict is False
    assert g.l2 is True
    # Q7：该组 L2 当日不写入组合计历史 → 次日合格日数不增、不再误报 L2
    after = eng.groups[day_list[-1]]["G"]
    assert after.qualified_days == 68
    assert after.l2 is False

    items = eng.signal_items()
    assert items[0]["level"] == "L2"
    assert items[0]["branch"] == ["A", "B"]
    assert items[0]["m"] == 2
    assert items[0]["group_name"] == "测试组"
    assert {it["level"] for it in items} == {"L1", "L2"}
    l1 = [it for it in items if it["level"] == "L1"]
    assert [it["code"] for it in l1] == sorted(it["code"] for it in l1)
    assert all(it["amount_est"] >= AMOUNT_THRESHOLD for it in l1)


def test_group_insufficient_history_and_direction_conflict():
    day_list = days(53)
    trigger = day_list[51]
    nav = 20.0
    r = alt_schedule(day_list)
    r_in = dict(r)
    r_in[trigger] = 0.06
    r_out = dict(r)
    r_out[trigger] = -0.2
    a = make_etf("510300", "A", "G", day_list, r_by_day=r_in, nav=nav)
    b = make_etf("510330", "B", "G", day_list, r_by_day=r_in, nav=nav)
    c = make_etf("510500", "C", "G", day_list, r_by_day=r_out, nav=nav)
    eng = SignalEngine(day_list, [a, b, c]).run()
    g = eng.groups[trigger]["G"]
    assert g.n == 3
    assert g.direction == "out"
    assert g.l1_same_dir == 1                  # 仅 C 与组合计同向
    assert g.branch_a is False
    assert g.direction_conflict is True        # Q6：两只反向 L1 → 冲突不触发
    assert g.b_status == "insufficient_history"
    assert g.l2 is False
    # Q7：冲突日含 L1 成员 → 不写入组合计历史
    assert eng.groups[day_list[52]]["G"].qualified_days == 50


def test_group_split_member_does_not_disqualify_day():
    day_list = days(10)
    split_day = day_list[5]
    r = alt_schedule(day_list)
    r[split_day] = 0.5
    a = make_etf("588050", "拆分ETF", "G", day_list, r_by_day=r,
                 nav_by_day={split_day: 8.0})
    b = make_etf("588000", "正常ETF", "G", day_list, r_by_day=alt_schedule(day_list))
    eng = SignalEngine(day_list, [a, b]).run()
    g = eng.groups[split_day]["G"]
    assert g.n == 1
    assert g.n_total == 2
    assert g.l2 is False
    # 未计入的拆分成员不使整天失格 → 该日仍写入组合计历史
    assert eng.groups[day_list[6]]["G"].qualified_days == g.qualified_days + 1


# ---------------------------------------------------------------- day_payload
def test_day_payload_shapes_and_signals():
    day_list = days(70)
    trigger = day_list[-1]
    a = make_etf("510300", "沪深300ETF华泰柏瑞", "G", day_list,
                 r_by_day=alt_schedule(day_list, trigger, 0.12))
    b = make_etf("510330", "沪深300ETF华夏", "G", day_list,
                 r_by_day=alt_schedule(day_list, trigger, 0.12))
    eng = SignalEngine(day_list, [a, b], group_names={"G": "测试组"}).run()
    payload = eng.day_payload(trigger)
    assert set(payload) == {"items", "groups", "total"}
    assert [it["code"] for it in payload["items"]] == ["510300", "510330"]
    assert all(it["status"] == "final" for it in payload["items"])
    assert all(it["signal"] == "L1" for it in payload["items"])
    assert all(it["group_l2"] is True for it in payload["items"])
    assert all(it["qualified_days"] == 68 for it in payload["items"])
    assert all(it["p99_basis"] == "cold_start" for it in payload["items"])
    assert payload["groups"][0]["group_id"] == "G"
    assert payload["groups"][0]["name"] == "测试组"
    assert payload["groups"][0]["signal"] == "L2"
    assert payload["groups"][0]["n"] == 2
    assert payload["total"]["n"] == 2
    assert payload["total"]["delta_s"] == sum(it["delta_s"] for it in payload["items"])
    assert payload["total"]["amount_est"] == sum(it["amount_est"] for it in payload["items"])

    quiet = eng.day_payload(day_list[10])
    assert quiet["total"]["n"] == 2
    assert all(it["signal"] is None for it in quiet["items"])
    assert quiet["groups"][0]["signal"] is None

    # 非引擎内日期容错返回空结构
    empty = eng.day_payload("1999-01-01")
    assert empty == {"items": [], "groups": [],
                     "total": {"n": 0, "delta_s": None, "amount_est": None}}


def test_signal_items_respects_date_filter_and_rounding():
    day_list = days(50)
    trigger = day_list[-1]
    etf = make_etf("510300", "沪深300ETF", "000300", day_list,
                   r_by_day=alt_schedule(day_list, trigger, 0.12))
    eng = SignalEngine(day_list, [etf]).run()
    assert eng.signal_items(dates=[day_list[0]]) == []
    items = eng.signal_items(dates=[trigger])
    assert len(items) == 1
    item = items[0]
    assert item["delta_shares"] is not None and isinstance(item["delta_shares"], int)
    assert item["amount_est"] == round(eng.rows[trigger]["510300"].amount)
    assert isinstance(item["r"], float) and round(item["r"], 6) == item["r"]
    raw = eng.signal_items(dates=[trigger], round_nums=False)
    assert raw[0]["z"] == eng.rows[trigger]["510300"].z
