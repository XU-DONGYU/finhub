"""``/api/v1/portfolio/*`` 契约：2~3 只 ETF、参数校验、重叠降级与组合指标。"""
from __future__ import annotations

import datetime as dt
import math

import pytest
from fastapi.testclient import TestClient


def _bars(n: int = 200, *, base: float = 4.0, amp: float = 0.18,
          period: float = 5.0, phase: float = 0.0) -> list[dict]:
    start = dt.date(2024, 1, 1)
    out = []
    for i in range(n):
        price = base + math.sin(i / period + phase) * amp
        date = (start + dt.timedelta(days=i)).isoformat()
        out.append({
            "date": date, "open": price * 0.998, "high": price * 1.012,
            "low": price * 0.985, "close": price, "volume": 1_000_000,
            "amount": 100_000_000,
        })
    return out


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import get_db, get_repos, reset_state

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    repos = get_repos()
    for code, name, group, exchange, kwargs in (
        ("510300", "沪深300ETF", "000300", "SH", {"base": 4.0, "phase": 0.0}),
        ("510500", "中证500ETF", "000905", "SH", {"base": 6.0, "phase": 1.0, "period": 7.0}),
    ):
        iid = repos.instrument.upsert("etf", code, name, exchange=exchange)
        repos.track.upsert_etf_profile(iid, {"group_id": group, "exchange": exchange})
        repos.bar.upsert_many(iid, _bars(**kwargs), adjust="qfq", source="test")
    from finhub.api.app import create_app

    return TestClient(create_app())


def test_etf_options_contract(client):
    response = client.get("/api/v1/portfolio/etf-options")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["has_data"] is True
    assert data["total"] == 2
    assert data["count"] == 2
    assert {item["code"] for item in data["items"]} == {"510300", "510500"}
    assert data["items"][0]["group_id"]
    assert data["overlap_ready"] is False
    assert data["limits"] == {"min_legs": 2, "max_legs": 3}
    assert data["defaults"]["fee_pct"] == 0.025
    assert data["min_history"] == 60
    assert data["min_backtest_days"] == 20


def test_backtest_returns_portfolio_metrics_and_overlap_null(client):
    response = client.post("/api/v1/portfolio/backtest", json={
        "codes": ["510300", "510500"],
        "weights": [0.5, 0.5],
        "capital": 200_000,
    })

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["codes"] == ["510300", "510500"]
    assert data["weights"] == pytest.approx({"510300": 0.5, "510500": 0.5})
    assert data["lookahead_free"] is True
    assert data["stamp_tax_rate"] == 0.0
    assert data["overlap"] is None
    assert len(data["legs"]) == 2
    assert data["equity_curve"]
    assert data["correlation"]["codes"] == ["510300", "510500"]
    assert len(data["correlation"]["matrix"]) == 2
    assert len(data["portfolio"]["equity_curve"]) == data["trading_days"]
    assert data["metric_sources"][0]["bars"].startswith("bar_daily:qfq")
    assert data["disclaimer"]
    for key in ("sharpe", "calmar", "annual_pct", "max_drawdown_pct",
                "net_profit", "calibration_days", "trading_days"):
        assert key in data
    assert body["meta"]["as_of"] == data["end_date"]
    assert body["meta"]["source"] == "bar_daily:qfq+core.portfolio"


def test_backtest_attaches_overlap_summary_when_materialized(client):
    from finhub.api.deps import get_repos

    repos = get_repos()
    repos.track.save_overlap(
        "2026-10-30",
        [{
            "a": "000300", "b": "000905", "status": "ok", "inter": 10,
            "only_a": 2, "only_b": 3, "cov_a_b": 0.8, "cov_b_a": 0.75,
            "jaccard": 0.4, "sigma_min": 0.32,
        }],
        {"smin": {"codes": ["000300", "000905"], "values": [[1.0, 0.32], [0.32, 1.0]]}},
    )

    response = client.post("/api/v1/portfolio/backtest", json={
        "codes": ["510300", "510500"],
    })

    assert response.status_code == 200, response.text
    overlap = response.json()["data"]["overlap"]
    assert overlap["weight_date"] == "2026-10-30"
    assert overlap["pairs"][0]["a"] == "000300"
    assert overlap["pairs"][0]["sigma_min"] == pytest.approx(0.32)
    assert overlap["high_overlap"] is False


@pytest.mark.parametrize(("codes", "expected"), [
    (["510300"], "至少需要 2 项"),
    (["510300", "510500", "159915", "512100"], "最多允许 3 项"),
    (["510300", "510300"], "不能重复"),
])
def test_backtest_rejects_invalid_code_count_and_duplicates(client, codes, expected):
    response = client.post("/api/v1/portfolio/backtest", json={"codes": codes})

    assert response.status_code == 400, response.text
    error = response.json()["error"]
    assert error["code"] == "INVALID_ARGUMENT"
    assert expected in error["message"]


@pytest.mark.parametrize(("weights", "expected"), [
    ([0, 1], "必须为正"),
    ([-1, 1], "必须为正"),
    ([1], "权重数量"),
    ([1, 1, 1], "权重数量"),
    ([0.2, 0.2], "之和必须为 1"),
])
def test_backtest_rejects_invalid_weights(client, weights, expected):
    response = client.post("/api/v1/portfolio/backtest", json={
        "codes": ["510300", "510500"], "weights": weights,
    })

    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
    assert expected in response.json()["error"]["message"]


def test_backtest_unknown_etf_returns_400_invalid_argument(client):
    response = client.post("/api/v1/portfolio/backtest", json={
        "codes": ["510300", "588000"],
    })

    assert response.status_code == 400, response.text
    assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
    assert "追踪池" in response.json()["error"]["message"]
