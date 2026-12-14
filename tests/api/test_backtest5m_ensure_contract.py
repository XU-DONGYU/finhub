"""``POST /backtest5m/ensure`` 响应契约（QA PR #78 P1-1）。

手册给的是 ``bars_5m`` / ``bars_daily``；``docs/product/PRD.md`` 的 ``bars``
指的是缓存 SQLite 的 ``bars`` 表。这里用离线假仓库锁定字段名，避免文档与实现
再次漂移（不联网、不写真实缓存）。
"""
from __future__ import annotations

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


def _bars(count: int, prefix: str = "2025-01") -> list[dict]:
    return [
        {"trading_day": f"{prefix}-{(index % 28) + 1:02d}", "close": 10.0 + index}
        for index in range(count)
    ]


class _FakeIntradayRepository:
    def __init__(self, bars_5m: int = 2000, bars_daily: int = 3) -> None:
        self._bars_5m = bars_5m
        self._bars_daily = bars_daily

    def get_bars(self, code: str, freq: str, start: str, end: str) -> list[dict]:
        if freq == "5":
            return _bars(self._bars_5m)
        return _bars(self._bars_daily, prefix="2015-01")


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


def test_ensure_concurrent_request_returns_409_on_timeout(monkeypatch, client):
    from finhub.api.routers import backtest as backtest_router

    monkeypatch.setattr(backtest_router, "_ENSURE_WAIT_TIMEOUT_S", 0.05)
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

    assert response.status_code == 409
    assert response.headers.get("Retry-After") == "5"
    assert response.json()["error"]["code"] == "CONFLICT"
    assert "已有回测数据补数任务在运行" in response.json()["error"]["message"]
