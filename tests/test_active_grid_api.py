"""实盘网格账本 API 与 CSRF 契约测试。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from finhub.api import deps
from finhub.api.app import create_app
from finhub.config import get_settings


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("FINHUB_DB", str(tmp_path / "finhub.db"))
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_WEB_ROOT", str(tmp_path / "web"))
    get_settings.cache_clear()
    deps.reset_state()
    app = create_app()
    return TestClient(app)


def _csrf(client: TestClient) -> str:
    r = client.get("/api/v1/csrf")
    assert r.status_code == 200
    return r.json()["data"]["token"]


def test_my_grids_requires_csrf_on_write(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as c:
        r = c.post(
            "/api/v1/my-grids",
            json={
                "code": "510300",
                "lower_price": 3.5,
                "upper_price": 4.2,
                "step_pct": 0.025,
                "lot_shares": 1000,
            },
        )
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "FORBIDDEN"


def test_my_grids_crud_and_health_evaluation(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as c:
        repos = deps.get_repos()
        iid_300 = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")
        repos.bar.upsert_many(
            iid_300,
            [
                {"date": "2026-12-04", "open": 3.50, "high": 3.52, "low": 3.48, "close": 3.50, "volume": 1000, "amount": 3500},
                {"date": "2026-12-05", "open": 3.49, "high": 3.50, "low": 3.41, "close": 3.42, "volume": 1200, "amount": 4100},
            ],
            adjust="qfq",
            source="test",
        )
        iid_500 = repos.instrument.upsert("etf", "510500", "中证500ETF", exchange="SH")
        repos.bar.upsert_many(
            iid_500,
            [
                {"date": "2026-12-05", "open": 5.80, "high": 5.85, "low": 5.75, "close": 5.80, "volume": 1000, "amount": 5800},
            ],
            adjust="qfq",
            source="test",
        )

        token = _csrf(c)
        headers = {"X-CSRF-Token": token}

        # 非法区间应返回 400 中文错误
        bad = c.post(
            "/api/v1/my-grids",
            headers=headers,
            json={
                "code": "510300",
                "lower_price": 4.2,
                "upper_price": 3.5,
                "step_pct": 0.025,
                "lot_shares": 1000,
            },
        )
        assert bad.status_code == 400
        assert bad.json()["error"]["code"] == "INVALID_ARGUMENT"

        # 创建正常与破下沿两条网格
        r1 = c.post(
            "/api/v1/my-grids",
            headers=headers,
            json={
                "code": "510500",
                "lower_price": 5.4,
                "upper_price": 6.2,
                "step_pct": 0.025,
                "lot_shares": 500,
                "status": "active",
            },
        )
        assert r1.status_code == 200
        it500 = r1.json()["data"]["item"]
        assert it500["name"] == "中证500ETF"
        assert it500["health_status"] == "NORMAL"

        r2 = c.post(
            "/api/v1/my-grids",
            headers=headers,
            json={
                "code": "510300",
                "lower_price": 3.5,
                "upper_price": 4.2,
                "step_pct": 0.02,
                "lot_shares": 1000,
                "status": "active",
            },
        )
        assert r2.status_code == 200
        it300 = r2.json()["data"]["item"]
        assert it300["health_status"] == "BREAK_DOWN"

        # 列表按严重度降序，510300 排第一
        lst = c.get("/api/v1/my-grids")
        assert lst.status_code == 200
        data = lst.json()["data"]
        assert data["counts"]["active"] == 2
        assert data["counts"]["alert_count"] == 1
        assert data["items"][0]["code"] == "510300"

        # 更新为暂停
        upd = c.patch(
            f"/api/v1/my-grids/{it300['id']}",
            headers=headers,
            json={"status": "paused", "note": "跌破下沿先观察"},
        )
        assert upd.status_code == 200
        assert upd.json()["data"]["item"]["status"] == "paused"

        # 删除
        dlt = c.delete(f"/api/v1/my-grids/{it300['id']}", headers=headers)
        assert dlt.status_code == 200
        assert dlt.json()["data"]["deleted"] is True

        lst2 = c.get("/api/v1/my-grids")
        assert lst2.json()["data"]["counts"]["total"] == 1


def test_my_grids_converts_metric_atr_pct_to_percent(tmp_path, monkeypatch):
    with _client(tmp_path, monkeypatch) as c:
        repos = deps.get_repos()
        iid = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")
        repos.metric.upsert_many(
            [
                {
                    "instrument_id": iid,
                    "asset": "etf",
                    "as_of": "2026-12-05",
                    "close": 3.80,
                    "prev_close": 3.75,
                    "adx": 18.5,
                    "atr_pct": 0.0225,
                }
            ]
        )

        token = _csrf(c)
        created = c.post(
            "/api/v1/my-grids",
            headers={"X-CSRF-Token": token},
            json={
                "code": "510300",
                "lower_price": 3.5,
                "upper_price": 4.2,
                "step_pct": 0.025,
                "lot_shares": 1000,
                "status": "active",
            },
        )
        assert created.status_code == 200
        assert created.json()["data"]["item"]["atr_pct"] == 2.25

        lst = c.get("/api/v1/my-grids")
        assert lst.status_code == 200
        items = lst.json()["data"]["items"]
        assert len(items) == 1
        assert items[0]["code"] == "510300"
        assert items[0]["atr_pct"] == 2.25
        assert items[0]["adx"] == 18.5
        assert items[0]["close"] == 3.8
        assert items[0]["prev_close"] == 3.75
