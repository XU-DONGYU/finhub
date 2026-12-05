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
    assert body["data"]["has_data"] is False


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
