from __future__ import annotations

import datetime as dt

import pytest

from finhub.core.market_compare import (
    BUCKET_DEFS,
    LOOKBACK_TRADING_DAYS,
    build_presets,
    compute_market_compare,
    empty_market_compare,
    infer_board,
    resolve_date_window,
    slice_group_drilldown,
)
from finhub.errors import ValidationError


def test_infer_board_rules():
    assert infer_board("600519", "SH") == "main"
    assert infer_board("000001", "SZ") == "main"
    assert infer_board("002415", "SZ") == "main"
    assert infer_board("300750", "SZ") == "chinext"
    assert infer_board("301001", "SZ") == "chinext"
    assert infer_board("688981", "SH") == "star"
    assert infer_board("689009", "SH") == "star"
    assert infer_board("830799", "BJ") == "bse"
    assert infer_board("920001", "BJ") == "bse"
    assert infer_board("123456", market="科创板") == "star"


def test_resolve_date_window_alignment_and_validation():
    trading_dates = [
        "2025-12-31",
        "2026-01-02",
        "2026-01-05",
        "2026-01-06",
        "2026-01-09",  # Friday
    ]
    win = resolve_date_window(trading_dates, start="2026-01-03", end="2026-01-11")
    assert win["effective_from"] == "2026-01-02"
    assert win["effective_to"] == "2026-01-09"
    assert win["from_candidates"] == ["2026-01-02", "2025-12-31"]
    assert win["to_candidates"][0] == "2026-01-09"

    presets = build_presets(trading_dates)
    assert any(p["key"] == "ytd" and p["start"] == "2025-12-31" for p in presets)

    with pytest.raises(ValidationError):
        resolve_date_window(trading_dates, start="2026/01/02", end="2026-01-09")
    with pytest.raises(ValidationError):
        resolve_date_window(trading_dates, start="2026-01-09", end="2026-01-02")
    with pytest.raises(ValidationError):
        resolve_date_window(trading_dates, start="2025-12-01", end="2026-01-09")
    # 周六与周日同时向前对齐到同一个周五 -> effective_from == effective_to
    with pytest.raises(ValidationError):
        resolve_date_window(trading_dates, start="2026-01-10", end="2026-01-11")


def test_compute_market_compare_basic_and_exclusions():
    instruments = [
        {"id": 1, "code": "600000", "name": "浦发银行", "exchange": "SH", "sector": "银行", "is_st": 0, "listing_date": "1999-11-10"},
        {"id": 2, "code": "300750", "name": "宁德时代", "exchange": "SZ", "sector": "", "is_st": 0, "listing_date": "2018-06-11"},
        {"id": 3, "code": "000002", "name": "*ST万科", "exchange": "SZ", "sector": "", "is_st": 0, "listing_date": "1991-01-29"},
        {"id": 4, "code": "688001", "name": "平盘测试", "exchange": "SH", "sector": "", "is_st": 0, "listing_date": "2019-07-22"},
        {"id": 5, "code": "600001", "name": "次新股", "exchange": "SH", "sector": "", "is_st": 0, "listing_date": "2026-01-06T00:00:00"},
        {"id": 6, "code": "600002", "name": "停牌零成交", "exchange": "SH", "sector": "", "is_st": 0, "listing_date": "2010-01-01"},
        {"id": 7, "code": "600003", "name": "跨端日期碰撞", "exchange": "SH", "sector": "", "is_st": 0, "listing_date": "2010-01-01"},
    ]
    start_bars = {
        1: {"date": "2026-01-05", "close": 10.0, "volume": 100, "amount": 1000},
        2: {"date": "2026-01-02", "close": 200.0, "volume": 200, "amount": 40000},  # 回溯起算
        3: {"date": "2026-01-05", "close": 10.0, "volume": 50, "amount": 500},
        4: {"date": "2026-01-05", "close": 50.0, "volume": 100, "amount": 5000},
        5: {"date": "2026-01-05", "close": 20.0, "volume": 10, "amount": 200},
        6: {"date": "2026-01-05", "close": 10.0, "volume": 0, "amount": 0},  # 零成交停牌
        7: {"date": "2026-01-05", "close": 10.0, "volume": 10, "amount": 100},
    }
    end_bars = {
        1: {"date": "2026-01-15", "close": 11.2, "volume": 100, "amount": 11200},   # +12.00%
        2: {"date": "2026-01-15", "close": 180.0, "volume": 300, "amount": 54000},  # -10.00%
        3: {"date": "2026-01-15", "close": 9.8, "volume": 50, "amount": 490},      # -2.00%
        4: {"date": "2026-01-15", "close": 50.0, "volume": 100, "amount": 5000},    # 0.00%
        5: {"date": "2026-01-15", "close": 30.0, "volume": 10, "amount": 300},
        6: {"date": "2026-01-15", "close": 10.0, "volume": 100, "amount": 1000},
        7: {"date": "2026-01-05", "close": 10.0, "volume": 10, "amount": 100},      # end_bar <= start_bar
    }

    res = compute_market_compare(
        instruments,
        start_bars,
        end_bars,
        effective_from="2026-01-05",
        effective_to="2026-01-15",
        requested_start="2026-01-05",
        requested_end="2026-01-16",
    )
    assert res["has_data"] is True
    assert res["default_group_by"] == "board"
    assert res["sector_coverage_pct"] == 25.0
    summary = res["summary"]
    assert summary["total_active"] == 7
    assert summary["matched_count"] == 4
    assert summary["newly_listed_count"] == 1
    assert summary["missing_bar_count"] == 2
    assert summary["fallback_count"] == 1
    assert summary["up_count"] == 1
    assert summary["flat_count"] == 1
    assert summary["down_count"] == 2

    by_code = {it["code"]: it for it in res["items"]}
    assert by_code["600000"]["return_pct"] == 12.0
    assert by_code["300750"]["return_pct"] == -10.0
    assert by_code["300750"]["is_fallback"] is True
    assert by_code["000002"]["is_st"] is True
    assert len(res["buckets"]) == len(BUCKET_DEFS) == 11
    assert sum(b["count"] for b in res["buckets"]) == summary["matched_count"]


def test_compute_market_compare_price_limit_boundaries():
    """主板 ±10% 与创业板/科创板 ±20% 涨跌停边界必须落在正确的对称档位。

    分桶规则是「下界开、上界闭」：+10.00% 归入 `5%~10%`，+10.01% 才进入
    `10%~20%`；+20.00% 归入 `10%~20%`，超过 +20% 才进入 `>20%`，跌停侧同理。
    """
    cases = [
        ("600001", 10.00, "5%~10%", 8),       # 主板涨停
        ("600002", -10.00, "-10%~-5%", 2),    # 主板跌停
        ("300001", 20.00, "10%~20%", 9),      # 创业板涨停
        ("300002", -20.00, "-20%~-10%", 1),   # 创业板跌停
        ("688001", 10.00, "5%~10%", 8),       # 科创板 +10%（非涨停，仍按边界归档）
        ("688002", -20.00, "-20%~-10%", 1),   # 科创板跌停
        ("600003", 10.01, "10%~20%", 9),      # 越过主板涨停价一丝
        ("600004", -10.01, "-20%~-10%", 1),   # 越过主板跌停价一丝
        ("600005", 20.01, ">20%", 10),        # 越过 20% 上界
        ("600006", -20.01, "<-20%", 0),       # 越过 -20% 下界
        ("600007", 0.00, "0%", 5),            # 平盘
        ("600008", 20.00, "10%~20%", 9),      # 恰好 +20%
        ("600009", -20.00, "-20%~-10%", 1),   # 恰好 -20%
    ]
    instruments = [
        {
            "id": idx + 1,
            "code": code,
            "name": code,
            "exchange": "SH" if code.startswith(("6", "688")) else "SZ",
            "sector": "测试",
            "is_st": 0,
            "listing_date": "2010-01-01",
        }
        for idx, (code, _pct, _label, _bucket_idx) in enumerate(cases)
    ]
    start_bars = {
        idx + 1: {"date": "2026-01-05", "close": 100.0, "volume": 100, "amount": 10000}
        for idx in range(len(cases))
    }
    end_bars = {
        idx + 1: {
            "date": "2026-01-15",
            "close": round(100.0 * (1.0 + pct / 100.0), 4),
            "volume": 100,
            "amount": 10000,
        }
        for idx, (_code, pct, _label, _bucket_idx) in enumerate(cases)
    }

    res = compute_market_compare(
        instruments,
        start_bars,
        end_bars,
        effective_from="2026-01-05",
        effective_to="2026-01-15",
    )
    by_code = {it["code"]: it for it in res["items"]}
    labels = [b["label"] for b in res["buckets"]]
    counts = {b["label"]: b["count"] for b in res["buckets"]}

    for code, pct, label, bucket_idx in cases:
        item = by_code[code]
        assert item["return_pct"] == pct
        assert labels[bucket_idx] == label
        assert counts[label] >= 1, f"{code} 的 {pct:+.2f}% 未归入 {label}"

    expected_counts = {
        "<-20%": 1,
        "-20%~-10%": 4,
        "-10%~-5%": 1,
        "-5%~-2%": 0,
        "-2%~0%": 0,
        "0%": 1,
        "0%~2%": 0,
        "2%~5%": 0,
        "5%~10%": 2,
        "10%~20%": 3,
        ">20%": 1,
    }
    assert counts == expected_counts
    assert res["summary"]["matched_count"] == len(cases)
    assert res["summary"]["up_count"] == 6
    assert res["summary"]["flat_count"] == 1
    assert res["summary"]["down_count"] == 6
    assert by_code["600001"]["board_label"] == "主板"
    assert by_code["300001"]["board_label"] == "创业板"
    assert by_code["688001"]["board_label"] == "科创板"


def test_resolve_date_window_lookback_is_capped_at_15_trading_days():
    """停牌回溯最多 15 个交易日；更早的行情不得进入候选序列。"""
    dates: list[str] = []
    day = dt.date(2026, 1, 1)
    while len(dates) < 45:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += dt.timedelta(days=1)

    win = resolve_date_window(dates, start=dates[30], end=dates[35])
    assert len(win["from_candidates"]) == LOOKBACK_TRADING_DAYS == 15
    assert len(win["to_candidates"]) == 15
    assert win["from_candidates"][0] == dates[30]
    assert win["from_candidates"][-1] == dates[16]
    assert dates[15] not in win["from_candidates"]
    assert win["to_candidates"][0] == dates[35]
    assert win["to_candidates"][-1] == dates[21]

    short = resolve_date_window(dates, start=dates[30], end=dates[35], lookback_days=3)
    assert short["from_candidates"] == [dates[30], dates[29], dates[28]]


def test_empty_market_compare_keeps_stable_schema():
    empty = empty_market_compare(
        min_date="2026-01-02",
        max_date="2026-01-09",
        requested_start="2026-01-02",
        requested_end="2026-01-09",
        warnings=["暂无数据"],
    )
    assert empty["has_data"] is False
    assert empty["adjust"] == "qfq"
    assert empty["default_group_by"] == "board"
    assert empty["sector_coverage_pct"] == 0.0
    assert empty["presets"] == []
    assert empty["items"] == []
    assert len(empty["buckets"]) == len(BUCKET_DEFS) == 11
    assert sum(b["count"] for b in empty["buckets"]) == 0
    assert empty["summary"] == {
        "total_active": 0,
        "matched_count": 0,
        "newly_listed_count": 0,
        "missing_bar_count": 0,
        "fallback_count": 0,
        "up_count": 0,
        "flat_count": 0,
        "down_count": 0,
        "median_return_pct": None,
        "mean_return_pct": None,
    }
    assert empty["warnings"] == ["暂无数据"]


def test_slice_group_drilldown_30_70_and_small_groups():
    items = [
        {
            "code": f"600{i:03d}",
            "name": f"样本{i}",
            "board": "main",
            "board_label": "主板",
            "sector": "银行",
            "is_st": i == 9,
            "return_pct": float(i - 4),
            "end_amount": float((10 - i) * 1000),
        }
        for i in range(10)
    ]
    # 含 ST 时 10 只：头部 30% -> 3 只，其余 7 只折叠进「其他（7 只）」
    groups = slice_group_drilldown(items, group_by="board", exclude_st=False)
    assert len(groups) == 1
    g = groups[0]
    assert len(g["visible_items"]) == 3
    assert g["other_node"] is not None
    assert g["other_node"]["count"] == 7
    assert g["other_node"]["label"] == "其他（7 只）"

    # 剔除 ST 后剩余 9 只：ceil(9 * 0.30) = 3，其余 6 只
    groups_no_st = slice_group_drilldown(items, group_by="board", exclude_st=True)
    assert groups_no_st[0]["count"] == 9
    assert len(groups_no_st[0]["visible_items"]) == 3
    assert groups_no_st[0]["other_node"]["count"] == 6

    # 小分组保护：2 只全部直接展示，不生成「其他」
    small = slice_group_drilldown(items[:2], group_by="board")
    assert len(small[0]["visible_items"]) == 2
    assert small[0]["other_node"] is None


def test_slice_group_drilldown_caps_at_120_tiles():
    large_items = [
        {
            "code": f"600{i:03d}",
            "name": f"样本{i}",
            "board": "main",
            "board_label": "主板",
            "sector": "大金融",
            "is_st": False,
            "return_pct": float((i % 21) - 10),
            "end_amount": float((500 - i) * 1000),
        }
        for i in range(500)
    ]
    groups = slice_group_drilldown(large_items, group_by="board")
    assert len(groups) == 1
    g = groups[0]
    assert len(g["visible_items"]) == 120
    assert g["other_node"] is not None
    assert g["other_node"]["count"] == 380
    assert g["other_node"]["label"] == "其他（380 只）"


def test_compute_and_drilldown_by_end_market_cap():
    instruments = [
        {"id": 1, "code": "600000", "name": "大市值银行", "exchange": "SH", "sector": "银行", "is_st": 0, "listing_date": "1999-11-10"},
        {"id": 2, "code": "600001", "name": "高换手小盘", "exchange": "SH", "sector": "银行", "is_st": 0, "listing_date": "2010-01-01"},
        {"id": 3, "code": "300750", "name": "大市值电池", "exchange": "SZ", "sector": "电池", "is_st": 0, "listing_date": "2018-06-11"},
    ]
    start_bars = {
        1: {"date": "2026-01-05", "close": 10.0, "volume": 100, "amount": 1000},
        2: {"date": "2026-01-05", "close": 20.0, "volume": 1000, "amount": 50000},
        3: {"date": "2026-01-05", "close": 100.0, "volume": 100, "amount": 10000},
    }
    end_bars = {
        1: {"date": "2026-01-15", "close": 11.0, "volume": 100, "amount": 1100},    # +10%
        2: {"date": "2026-01-15", "close": 18.0, "volume": 1000, "amount": 90000},  # -10%, 成交额大但市值小
        3: {"date": "2026-01-15", "close": 120.0, "volume": 100, "amount": 12000},  # +20%
    }
    stock_caps = {
        1: {"total_shares": 1e10, "total_mv": 1e11},  # 结束日市值 = 1100 亿
        2: {"total_shares": 1e8, "total_mv": 2e9},    # 结束日市值 = 18 亿
        3: {"total_shares": 2e9, "total_mv": 2e11},   # 结束日市值 = 2400 亿
    }
    res = compute_market_compare(
        instruments,
        start_bars,
        end_bars,
        effective_from="2026-01-05",
        effective_to="2026-01-15",
        stock_caps=stock_caps,
    )
    assert res["area_metric"] == "market_cap"
    assert res["cap_coverage_pct"] == 100.0
    by_code = {it["code"]: it for it in res["items"]}
    assert by_code["600000"]["end_market_cap"] == 1100e8
    assert by_code["600001"]["end_market_cap"] == 18e8
    assert by_code["300750"]["end_market_cap"] == 2400e8

    # 按行业分组：电池(2400亿)排在银行(1118亿)之前；银行组内大市值银行排在前面，且按期初市值加权涨跌
    groups = slice_group_drilldown(res["items"], group_by="sector")
    assert [g["key"] for g in groups] == ["电池", "银行"]
    assert groups[1]["visible_items"][0]["code"] == "600000"
    assert groups[1]["total_market_cap"] == 1118e8
    assert by_code["600000"]["start_market_cap"] == 1000e8
    assert by_code["600001"]["start_market_cap"] == 20e8
    expected_bank_avg = round((10.0 * 1000e8 + (-10.0) * 20e8) / 1020e8, 2)
    assert groups[1]["avg_return_pct"] == expected_bank_avg


def test_start_market_cap_weighted_group_return_has_no_end_weight_bias():
    """两只期初市值相等（各 100 亿）、涨跌 +100% 与 -50% 的股票，组合真实收益为 +25.00%，非期末市值加权的 +70.00%。"""
    instruments = [
        {"id": 1, "code": "689009", "name": "九号公司", "exchange": "SH", "sector": "智能出行", "is_st": 0, "listing_date": "2020-10-29"},
        {"id": 2, "code": "688001", "name": "华兴源创", "exchange": "SH", "sector": "智能出行", "is_st": 0, "listing_date": "2019-07-22"},
    ]
    start_bars = {
        1: {"date": "2026-01-05", "close": 10.0, "volume": 1000, "amount": 10000},
        2: {"date": "2026-01-05", "close": 10.0, "volume": 1000, "amount": 10000},
    }
    end_bars = {
        1: {"date": "2026-01-15", "close": 20.0, "volume": 1000, "amount": 20000},  # +100%, 期末 200亿
        2: {"date": "2026-01-15", "close": 5.0, "volume": 1000, "amount": 5000},    # -50%, 期末 50亿
    }
    stock_caps = {
        1: {"total_shares": 1e9, "total_mv": 2e10},
        2: {"total_shares": 1e9, "total_mv": 5e9},
    }
    res = compute_market_compare(
        instruments,
        start_bars,
        end_bars,
        effective_from="2026-01-05",
        effective_to="2026-01-15",
        stock_caps=stock_caps,
    )
    groups = slice_group_drilldown(res["items"], group_by="board")
    assert len(groups) == 1
    assert groups[0]["key"] == "star"
    assert groups[0]["total_market_cap"] == 250e8
    assert groups[0]["avg_return_pct"] == 25.0
