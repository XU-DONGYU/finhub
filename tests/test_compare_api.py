from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def empty_client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app
    from finhub.api.deps import get_db

    get_db().init()
    return TestClient(create_app())


def test_compare_endpoint_empty_db_returns_has_data_false(empty_client):
    resp = empty_client.get("/api/v1/compare")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["has_data"] is False
    assert data["adjust"] == "qfq"
    assert data["default_group_by"] == "board"
    assert data["sector_coverage_pct"] == 0.0
    assert data["items"] == []
    assert data["presets"] == []
    # 空态仍需提供稳定的 11 档桶与 summary 计数骨架，前端无需单独分支。
    assert len(data["buckets"]) == 11
    assert sum(b["count"] for b in data["buckets"]) == 0
    assert data["summary"] == {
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
    assert data["warnings"]


def test_compare_endpoint_happy_path_and_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app
    from finhub.api.deps import get_db, get_repos

    get_db().init()
    repos = get_repos()
    repos.instrument.upsert_many([
        {"asset": "stock", "code": "600000", "name": "浦发银行", "exchange": "SH", "sector": "银行", "listing_date": "1999-11-10"},
        {"asset": "stock", "code": "300750", "name": "宁德时代", "exchange": "SZ", "sector": "电池", "listing_date": "2018-06-11"},
        {"asset": "stock", "code": "688981", "name": "*ST芯测试", "exchange": "SH", "sector": "半导体", "listing_date": "2020-07-16"},
        {"asset": "stock", "code": "000009", "name": "停牌回溯股", "exchange": "SZ", "sector": "", "listing_date": "2010-01-01"},
        {"asset": "stock", "code": "601999", "name": "新股排除", "exchange": "SH", "sector": "", "listing_date": "2026-01-08"},
        {"asset": "etf", "code": "510300", "name": "沪深300ETF", "exchange": "SH", "listing_date": "2012-05-04"},
    ])
    ids = {
        code: repos.instrument.get_id("stock", code)
        for code in ("600000", "300750", "688981", "000009", "601999")
    }
    etf_id = repos.instrument.get_id("etf", "510300")

    repos.bar.upsert_many(ids["600000"], [
        {"date": "2026-01-02", "open": 10, "high": 10.2, "low": 9.9, "close": 10.0, "volume": 1000, "amount": 100000},
        {"date": "2026-01-05", "open": 10.1, "high": 10.3, "low": 10.0, "close": 10.0, "volume": 1200, "amount": 120000},
        {"date": "2026-01-09", "open": 10.5, "high": 11.1, "low": 10.4, "close": 11.0, "volume": 1500, "amount": 1650000},
    ], adjust="qfq", source="test")
    # hfq 数据不得污染 qfq 交易日与快照
    repos.bar.upsert_many(ids["600000"], [
        {"date": "2026-01-20", "open": 20, "high": 20, "low": 20, "close": 20.0, "volume": 100, "amount": 2000},
    ], adjust="hfq", source="test")
    repos.bar.upsert_many(ids["300750"], [
        {"date": "2026-01-05", "open": 200, "high": 202, "low": 198, "close": 200.0, "volume": 500, "amount": 1000000},
        {"date": "2026-01-09", "open": 190, "high": 192, "low": 180, "close": 180.0, "volume": 800, "amount": 1440000},
    ], adjust="qfq", source="test")
    repos.bar.upsert_many(ids["688981"], [
        {"date": "2026-01-05", "open": 20, "high": 21, "low": 19.8, "close": 20.0, "volume": 100, "amount": 0},
        {"date": "2026-01-09", "open": 21, "high": 22, "low": 20.5, "close": 22.0, "volume": 120, "amount": 0},
    ], adjust="qfq", source="test")
    # 000009 在 2026-01-09 缺行情，向前回溯使用 2026-01-06
    repos.bar.upsert_many(ids["000009"], [
        {"date": "2026-01-05", "open": 10, "high": 10, "low": 10, "close": 10.0, "volume": 100, "amount": 1000},
        {"date": "2026-01-06", "open": 10.4, "high": 10.6, "low": 10.3, "close": 10.5, "volume": 110, "amount": 1155},
    ], adjust="qfq", source="test")
    repos.bar.upsert_many(etf_id, [
        {"date": "2026-01-12", "open": 4, "high": 4, "low": 4, "close": 4.0, "volume": 100, "amount": 400},
    ], adjust="qfq", source="test")

    # 两阶段仓库方法直接验证
    dates = repos.bar.stock_trading_dates(adjust="qfq")
    assert dates == ["2026-01-02", "2026-01-05", "2026-01-06", "2026-01-09"]
    snap = repos.bar.snapshot_at_date(["2026-01-09", "2026-01-06", "2026-01-05"], adjust="qfq")
    assert snap[ids["000009"]]["date"] == "2026-01-06"
    assert snap[ids["600000"]]["date"] == "2026-01-09"

    client = TestClient(create_app())
    r = client.get("/api/v1/compare", params={"start": "2026-01-05", "end": "2026-01-11"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["has_data"] is True
    assert data["effective_from"] == "2026-01-05"
    assert data["effective_to"] == "2026-01-09"
    assert data["default_group_by"] == "sector"
    assert data["summary"]["matched_count"] == 4
    assert data["summary"]["newly_listed_count"] == 1
    assert data["summary"]["fallback_count"] == 1

    # 默认无参请求
    r_default = client.get("/api/v1/compare")
    assert r_default.status_code == 200
    assert r_default.json()["data"]["has_data"] is True

    # 起止倒挂校验 -> 400 INVALID_ARGUMENT
    bad = client.get("/api/v1/compare", params={"start": "2026-01-09", "end": "2026-01-05"})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_ARGUMENT"

    # 早于本地起始日 -> 400
    too_early = client.get("/api/v1/compare", params={"start": "2025-12-01", "end": "2026-01-09"})
    assert too_early.status_code == 400
    assert too_early.json()["error"]["code"] == "INVALID_ARGUMENT"

    # start == end 单日窗口无法构成双时点区间 -> 400
    same_day = client.get("/api/v1/compare", params={"start": "2026-01-05", "end": "2026-01-05"})
    assert same_day.status_code == 400
    assert same_day.json()["error"]["code"] == "INVALID_ARGUMENT"

    # 非法日期格式（斜杠）在 API 层同样返回 400 INVALID_ARGUMENT
    bad_format = client.get(
        "/api/v1/compare", params={"start": "2026/01/02", "end": "2026-01-09"}
    )
    assert bad_format.status_code == 400
    assert bad_format.json()["error"]["code"] == "INVALID_ARGUMENT"


def test_compare_endpoint_caps_suspension_lookback_at_15_trading_days(empty_client):
    """停牌起点超过 15 个交易日时不再回溯，区间内缺行情计入 missing_bar_count。"""
    import datetime as dt

    from finhub.api.deps import get_repos

    dates: list[str] = []
    day = dt.date(2026, 1, 1)
    while len(dates) < 25:
        if day.weekday() < 5:
            dates.append(day.isoformat())
        day += dt.timedelta(days=1)

    repos = get_repos()
    repos.instrument.upsert_many([
        {"asset": "stock", "code": "600000", "name": "全勤股", "exchange": "SH", "listing_date": "2010-01-01"},
        {"asset": "stock", "code": "600001", "name": "超长停牌", "exchange": "SH", "listing_date": "2010-01-01"},
        {"asset": "stock", "code": "600002", "name": "窗口内停牌", "exchange": "SH", "listing_date": "2010-01-01"},
    ])
    anchor_id = repos.instrument.get_id("stock", "600000")
    stale_id = repos.instrument.get_id("stock", "600001")
    fallback_id = repos.instrument.get_id("stock", "600002")

    def bar(date: str, close: float) -> dict:
        return {
            "date": date,
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": 100,
            "amount": close * 100,
        }

    # 全勤股提供完整交易日历；超长停牌股只有 25 日窗口之前与结束日行情。
    repos.bar.upsert_many(anchor_id, [bar(d, 10.0) for d in dates], adjust="qfq", source="test")
    repos.bar.upsert_many(
        stale_id,
        [bar(dates[0], 10.0), bar(dates[-1], 11.0)],
        adjust="qfq",
        source="test",
    )
    # 窗口内停牌股仍可回溯 10 个交易日，计 fallback。
    repos.bar.upsert_many(
        fallback_id,
        [bar(dates[10], 20.0), bar(dates[-1], 22.0)],
        adjust="qfq",
        source="test",
    )

    resp = empty_client.get(
        "/api/v1/compare", params={"start": dates[20], "end": dates[24]}
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    summary = data["summary"]
    assert summary["total_active"] == 3
    assert summary["matched_count"] == 2
    assert summary["missing_bar_count"] == 1
    assert summary["fallback_count"] == 1

    by_code = {it["code"]: it for it in data["items"]}
    assert "600001" not in by_code, "超过 15 个交易日的停牌起点不应再被回溯"
    assert by_code["600002"]["start_date"] == dates[10]
    assert by_code["600002"]["is_fallback"] is True
    assert by_code["600002"]["return_pct"] == 10.0


def test_compare_covering_index_preserialized_json_and_cache_invalidation(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app
    from finhub.api.deps import get_db, get_repos
    from finhub.services import market as market_service

    db = get_db()
    db.init()
    with db.read() as conn:
        indexes = [r["name"] for r in conn.execute("PRAGMA index_list('bar_daily')")]
        assert "idx_bar_date_adj_cov" in indexes

    repos = get_repos()
    repos.instrument.upsert_many([
        {"asset": "stock", "code": "600000", "name": "浦发银行", "exchange": "SH", "sector": "银行", "listing_date": "1999-11-10"},
        {"asset": "stock", "code": "000001", "name": "平安银行", "exchange": "SZ", "sector": "银行", "listing_date": "1991-04-03"},
        {"asset": "etf", "code": "510300", "name": "沪深300ETF", "exchange": "SH", "listing_date": "2012-05-04"},
    ])
    id_a = repos.instrument.get_id("stock", "600000")
    id_b = repos.instrument.get_id("stock", "000001")
    etf_id = repos.instrument.get_id("etf", "510300")

    repos.bar.upsert_many(id_a, [
        {"date": "2026-01-05", "open": 10, "high": 10, "low": 10, "close": 10.0, "volume": 100, "amount": 1000},
        {"date": "2026-01-09", "open": 11, "high": 11, "low": 11, "close": 11.0, "volume": 100, "amount": 1100},
    ], adjust="qfq", source="test")
    repos.bar.upsert_many(id_b, [
        {"date": "2026-01-05", "open": 20, "high": 20, "low": 20, "close": 20.0, "volume": 100, "amount": 2000},
        {"date": "2026-01-06", "open": 21, "high": 21, "low": 21, "close": 21.0, "volume": 100, "amount": 2100},
    ], adjust="qfq", source="test")
    # 非股票或 hfq 日期不可混入 stock_trading_dates
    repos.bar.upsert_many(etf_id, [
        {"date": "2026-01-12", "open": 4, "high": 4, "low": 4, "close": 4.0, "volume": 100, "amount": 400},
    ], adjust="qfq", source="test")
    repos.bar.upsert_many(id_a, [
        {"date": "2026-01-15", "open": 12, "high": 12, "low": 12, "close": 12.0, "volume": 100, "amount": 1200},
    ], adjust="hfq", source="test")

    assert repos.bar.stock_trading_dates(adjust="qfq") == ["2026-01-05", "2026-01-06", "2026-01-09"]

    # active_ids + Phase 2 BETWEEN 回溯验证
    snap = repos.bar.snapshot_at_date(
        ["2026-01-09", "2026-01-06", "2026-01-05"],
        adjust="qfq",
        active_ids={id_a, id_b},
    )
    assert snap[id_a]["date"] == "2026-01-09"
    assert snap[id_b]["date"] == "2026-01-06"

    market_service.invalidate_compare_cache()
    client = TestClient(create_app())
    r1 = client.get("/api/v1/compare")
    assert r1.status_code == 200
    b1 = r1.json()
    assert b1["ok"] is True
    assert b1["meta"]["source"] == "local_db"
    assert b1["data"]["max_date"] == "2026-01-09"

    # 新增交易日后调用 invalidate_compare_cache 应立即刷新
    repos.bar.upsert_many(id_a, [
        {"date": "2026-01-13", "open": 12, "high": 12, "low": 12, "close": 12.0, "volume": 100, "amount": 1200},
    ], adjust="qfq", source="test")
    market_service.invalidate_compare_cache()
    r2 = client.get("/api/v1/compare")
    assert r2.status_code == 200
    assert r2.json()["data"]["max_date"] == "2026-01-13"

    # 写入 stock_cap 股本后，/api/v1/compare 应计算 end_market_cap = total_shares * end_close 并切换 area_metric="market_cap"
    repos.instrument.upsert_stock_caps([
        {"instrument_id": id_a, "total_shares": 1e9, "total_mv": 1e10, "ref_price": 10.0, "as_of": "2026-01-13", "source": "test"},
        {"instrument_id": id_b, "total_shares": 2e9, "total_mv": 4e10, "ref_price": 20.0, "as_of": "2026-01-13", "source": "test"},
    ])
    market_service.invalidate_compare_cache()
    r3 = client.get("/api/v1/compare")
    assert r3.status_code == 200
    d3 = r3.json()["data"]
    assert d3["area_metric"] == "market_cap"
    assert d3["cap_coverage_pct"] == 100.0
    by_code = {it["code"]: it for it in d3["items"]}
    # id_a 在 2026-01-13 收盘 12.0 -> 市值 120 亿
    assert by_code["600000"]["end_market_cap"] == 12e9
    # id_b 末日回溯 2026-01-06 收盘 21.0 -> 市值 420 亿
    assert by_code["000001"]["end_market_cap"] == 42e9


def test_db_init_repairs_star_tencent_100x_lot_idempotently(tmp_path, monkeypatch):
    """Database.init() 对存量 688/689 的 tencent:est_amount 与 tencent 脏数据做一次性 1/100 幂等修复。"""
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.deps import get_db, get_repos

    db = get_db()
    db.init()
    repos = get_repos()
    repos.instrument.upsert_many([
        {"asset": "stock", "code": "688981", "name": "中芯国际", "exchange": "SH", "listing_date": "2020-07-16"},
        {"asset": "stock", "code": "689009", "name": "九号公司", "exchange": "SH", "listing_date": "2020-10-29"},
        {"asset": "stock", "code": "600000", "name": "浦发银行", "exchange": "SH", "listing_date": "1999-11-10"},
    ])
    id_688 = repos.instrument.get_id("stock", "688981")
    id_689 = repos.instrument.get_id("stock", "689009")
    id_600 = repos.instrument.get_id("stock", "600000")

    # 模拟旧版写入的 100x 脏数据（并清除修复标记以模拟旧库升级首次 init）
    repos.bar.upsert_many(id_688, [
        {"date": "2026-12-04", "open": 130, "high": 132, "low": 127, "close": 129.25, "volume": 5822508900.0, "amount": 752559000000.0},
    ], adjust="qfq", source="tencent:est_amount")
    repos.bar.upsert_many(id_689, [
        {"date": "2026-12-04", "open": 30, "high": 31, "low": 29, "close": 30.0, "volume": 1000000.0, "amount": 300000.0},
    ], adjust="qfq", source="tencent")
    repos.bar.upsert_many(id_600, [
        {"date": "2026-12-04", "open": 10, "high": 10.5, "low": 10, "close": 10.41, "volume": 78101900.0, "amount": 813040779.0},
    ], adjust="qfq", source="tencent:est_amount")

    with db.write() as conn:
        conn.execute("DELETE FROM meta WHERE key = 'fix_star_tencent_lot_v1'")

    db.init()
    b688 = repos.bar.load(id_688, days=5)[0]
    b689 = repos.bar.load(id_689, days=5)[0]
    b600 = repos.bar.load(id_600, days=5)[0]
    assert b688["volume"] == 58225089.0
    assert b688["amount"] == 7525590000.0
    assert b689["volume"] == 10000.0
    assert b689["amount"] == 300000.0  # source='tencent' 的真实成交额不改
    assert b600["volume"] == 78101900.0  # 主板 600000 维持不变

    # 二次 init 必须幂等，不可再除 100
    db.init()
    assert repos.bar.load(id_688, days=5)[0]["amount"] == 7525590000.0
