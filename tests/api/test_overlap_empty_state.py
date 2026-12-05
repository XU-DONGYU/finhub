"""``GET /api/v1/overlap/indices`` 空库契约（Issue #120）。

空库（``initdb`` 后未同步指数权重）返回 ``200`` + ``has_sync: false``，
与 ``#/screener`` 的 ``has_run``、``#/track`` 的 ``has_sync`` 同口径。
本文件从 API 层复核最小契约，便于 QA 按 ``pytest tests/api`` 单独执行；
``/overlap/pairs``、``/overlap/matrix`` 在无数据时仍返回 404/503 的既有断言
保留在 ``tests/test_api_smoke.py::test_overlap_missing_is_404``。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.api.deps import get_db, get_repos, reset_state
    from finhub.api.app import create_app
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    return TestClient(create_app()), get_repos()


def test_overlap_indices_api_empty_db_returns_has_sync_false(client):
    http, _repos = client

    response = http.get("/api/v1/overlap/indices")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert "error" not in body
    data = body["data"]
    assert data["has_sync"] is False
    assert data["weight_date"] is None
    assert data["dates"] == []
    assert data["indices"]
    assert body["meta"]["as_of"] is None


def test_overlap_indices_api_synced_db_returns_has_sync_true(client):
    http, repos = client
    repos.track.save_overlap(
        "2026-10-30",
        [{"a": "000300", "b": "000905", "status": "ok", "inter": 3}],
        {"smin": {"codes": ["000300", "000905"], "values": [[1.0, 0.5], [0.5, 1.0]]}},
    )

    response = http.get("/api/v1/overlap/indices")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["has_sync"] is True
    assert data["weight_date"] == "2026-10-30"
    assert data["dates"] == ["2026-10-30"]


def test_overlap_pairs_api_still_returns_missing_data_error(client):
    """新增 has_sync 不得把 pairs 的 404/503 语义改成 200 空态。"""
    http, _repos = client

    response = http.get("/api/v1/overlap/pairs?a=000300&b=000905")

    assert response.status_code in (404, 503)
    assert response.json()["ok"] is False
