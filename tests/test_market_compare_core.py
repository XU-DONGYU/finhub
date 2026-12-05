from __future__ import annotations

import pytest

from finhub.core.market_compare import (
    BUCKET_DEFS,
    build_presets,
    compute_market_compare,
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
