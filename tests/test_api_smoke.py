import os
import sqlite3

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app
    from finhub.api.deps import get_db, get_repos

    db = get_db()
    db.init()
    repos = get_repos()
    iid = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH",
                                  listing_date="1999-11-10")
    repos.bar.upsert_many(iid, [
        {"date": "2026-11-24", "open": 10, "high": 11, "low": 9.5, "close": 10.5,
         "volume": 1000, "amount": 10500},
        {"date": "2026-11-25", "open": 10.5, "high": 12, "low": 10.2, "close": 11.5,
         "volume": 2000, "amount": 23000},
    ], source="test")
    # DB 中指标存小数比例；API 层应统一成百分数（0.02 -> 2.0）。
    repos.metric.upsert_many([{
        "instrument_id": iid, "asset": "stock", "as_of": "2026-11-25",
        "n_days": 250, "close": 11.5, "prev_close": 10.5, "change_pct": 0.095,
        "vol_ann": 0.2, "atr_pct": 0.035, "amp20": 0.04, "ch_width": 0.3,
        "slope_ann": 0.02, "adf_p": 0.04, "hurst": 0.42,
        "half_life": 10, "adx": 18, "avg_amount": 1e8,
    }])
    run_id = repos.screen.start_run("test")
    repos.screen.save_results(run_id, "stock", [{
        "instrument_id": iid, "passed": True, "score": 78.5, "grade": "A",
        "fail_reasons": [], "reasons": ["ok"], "flags": [], "checks": [],
        "plan": {"lower": 9.0, "upper": 13.0}, "score_detail": {"total": 0.785},
    }])
    repos.screen.finish_run(run_id, "success", stats={"stock": {"passed": 1}}, data_as_of="2026-11-25")
    repos.screen.activate(run_id, ["stock"], "2026-11-25")
    return TestClient(create_app())


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["data"]["db"] is True


def test_screener_page_and_detail(client):
    r = client.get("/api/v1/screener/assets")
    assert r.status_code == 200
    stock = [a for a in r.json()["data"]["assets"] if a["asset"] == "stock"][0]
    assert stock["total"] == 1 and stock["passed"] == 1
    # asset_stats.top 的 change_pct 与列表口径一致，也是百分数
    assert stock["top"][0]["change_pct"] == pytest.approx(9.5)

    r = client.get("/api/v1/screener/items?asset=stock&page_size=10")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["total"] == 1
    item = data["items"][0]
    assert item["code"] == "600000"
    # API 单位统一为百分数：2.2 表示 2.2%
    assert item["change_pct"] == pytest.approx(9.5)
    assert item["vol_ann"] == pytest.approx(20.0)
    assert item["atr_pct"] == pytest.approx(3.5)
    assert item["amp20"] == pytest.approx(4.0)
    assert item["ch_width"] == pytest.approx(30.0)
    assert item["slope_ann"] == pytest.approx(2.0)

    r = client.get("/api/v1/screener/items/stock/600000")
    assert r.status_code == 200
    payload = r.json()["data"]
    assert payload["item"]["score"] == 78.5
    assert payload["item"]["vol_ann"] == pytest.approx(20.0)
    assert payload["item"]["atr_pct"] == pytest.approx(3.5)
    assert payload["series"]["dates"] == ["2026-11-24", "2026-11-25"]
    assert payload["metric_sources"]["vol_ann"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["atr_pct"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["price"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["as_of"] == "2026-11-25"
    assert payload["metric_units"]["change_pct"] == "percent"


def test_screener_export_uses_same_units(client):
    r = client.get("/api/v1/screener/export?asset=stock")
    assert r.status_code == 200
    lines = [line for line in r.text.splitlines() if line.strip()]
    header = lines[0].split(",")
    row = lines[1].split(",")
    values = dict(zip(header, row))
    assert float(values["change_pct"]) == pytest.approx(9.5)
    assert float(values["vol_ann"]) == pytest.approx(20.0)
    assert float(values["atr_pct"]) == pytest.approx(3.5)
    assert float(values["ch_width"]) == pytest.approx(30.0)
    assert float(values["slope_ann"]) == pytest.approx(2.0)


def test_ops_requires_csrf(client):
    r = client.post("/api/v1/ops/backup")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


def test_unknown_asset_is_400(client):
    r = client.get("/api/v1/screener/items?asset=nope")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_ARGUMENT"


def test_overlap_missing_is_404(client):
    r = client.get("/api/v1/overlap/pairs?a=000300&b=000905")
    assert r.status_code in (404, 503)


def _assert_friendly_validation_error(response):
    """参数校验失败必须是统一信封 + 中文说明，且不泄漏 pydantic 内部结构。"""
    assert response.status_code == 400
    payload = response.json()
    assert payload["ok"] is False
    error = payload["error"]
    assert error["code"] == "INVALID_ARGUMENT"
    assert error["message"].startswith("参数校验失败：")
    assert "detail" not in error
    for leaked in ("string_too_short", "string_too_long", "greater_than_equal",
                   "less_than_equal", "loc", "input", "ctx"):
        assert leaked not in response.text


def test_backtest5m_empty_code_returns_friendly_message(client):
    r = client.post("/api/v1/backtest5m/run", json={"code": ""})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "代码" in message
    assert "不能为空" in message


def test_query_validation_is_friendly_across_endpoints(client):
    r = client.get("/api/v1/screener/items", params={"asset": "stock", "page": 0})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "页码" in message
    assert "大于等于 1" in message


def test_body_validation_is_friendly_across_endpoints(client):
    r = client.post("/api/v1/grid/analyze", json={"code": "600000", "capital": 1})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "资金" in message
    assert "大于等于 1000" in message


def test_malformed_json_body_is_friendly(client):
    r = client.post("/api/v1/backtest5m/run", content=b"{",
                    headers={"Content-Type": "application/json"})
    _assert_friendly_validation_error(r)
    assert "JSON" in r.json()["error"]["message"]
