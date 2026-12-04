"""``POST /backtest5m/ensure`` 响应契约（QA PR #78 P1-1）。

手册给的是 ``bars_5m`` / ``bars_daily``；``docs/product/PRD.md`` 的 ``bars``
指的是缓存 SQLite 的 ``bars`` 表。这里用离线假仓库锁定字段名，避免文档与实现
再次漂移（不联网、不写真实缓存）。
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.api.deps import get_db, reset_state
    from finhub.api.app import create_app
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    return TestClient(create_app())


def _bars(count: int, start: str = "2025-01-01") -> list[dict]:
    """生成连续且唯一的 ``trading_day``，避免去重实现让 bar 数断言失真。"""
    base = date.fromisoformat(start)
    return [
        {
            "trading_day": (base + timedelta(days=index)).isoformat(),
            "close": 10.0 + index,
        }
        for index in range(count)
    ]


class _FakeIntradayRepository:
    def __init__(self, bars_5m: int = 2000, bars_daily: int = 3) -> None:
        self._bars_5m = bars_5m
        self._bars_daily = bars_daily

    def get_bars(self, code: str, freq: str, start: str, end: str) -> list[dict]:
        if freq == "5":
            return _bars(self._bars_5m)
        return _bars(self._bars_daily, start="2015-01-01")


class _NoDataRepository:
    def get_bars(self, code: str, freq: str, start: str, end: str) -> list[dict]:
        from finhub.sources.intraday import NoDataError

        raise NoDataError("模拟无外网：BaoStock 连接失败")


def test_ensure_response_uses_bars_5m_and_bars_daily(monkeypatch, client):
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(
        backtest_router,
        "IntradayRepository",
        lambda: _FakeIntradayRepository(bars_5m=2000, bars_daily=2650),
    )

    response = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    data = body["data"]
    assert set(data) >= {"code", "bars_5m", "bars_daily", "start", "end"}
    assert "bars" not in data, "ensure 响应不应使用单数 bars 字段"
    assert data["code"] == "sh.600000"
    assert data["bars_5m"] == 2000
    assert data["bars_daily"] == 2650
    assert data["start"] and data["end"]


def test_ensure_insufficient_5m_bars_returns_503(monkeypatch, client):
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(
        backtest_router,
        "IntradayRepository",
        lambda: _FakeIntradayRepository(bars_5m=1488),
    )

    response = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "DATA_UNAVAILABLE"
    assert "2000" in error["message"]


def test_ensure_concurrent_request_returns_400(monkeypatch, client):
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(
        backtest_router,
        "IntradayRepository",
        lambda: _FakeIntradayRepository(),
    )
    assert backtest_router._ENSURE_LOCK.acquire(blocking=False)
    try:
        response = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})
    finally:
        backtest_router._ENSURE_LOCK.release()

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_ARGUMENT"
    assert "已有回测数据补数任务在运行" in response.json()["error"]["message"]

    # 锁必须在请求结束后释放，后续补数不能被永久阻塞。
    assert client.post("/api/v1/backtest5m/ensure", json={"code": "600000"}).status_code == 200


def test_ensure_normalizes_raw_code_to_exchange_prefix(monkeypatch, client):
    """入参可写裸代码，响应 ``data.code`` 统一为 BaoStock 的 ``sh./sz.`` 前缀。"""
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(
        backtest_router,
        "IntradayRepository",
        lambda: _FakeIntradayRepository(bars_5m=2000),
    )

    response = client.post("/api/v1/backtest5m/ensure", json={"code": "002541"})

    assert response.status_code == 200
    assert response.json()["data"]["code"] == "sz.002541"


def test_ensure_no_data_returns_503_data_unavailable(monkeypatch, client):
    """无外网/无数据源时由仓库抛 NoDataError，API 统一转 503 DATA_UNAVAILABLE。"""
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(backtest_router, "IntradayRepository", _NoDataRepository)

    response = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "DATA_UNAVAILABLE"
    assert "模拟无外网" in error["message"]
