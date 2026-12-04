"""``#/track`` 空库结构化空态契约（Issue #74）。

未同步空库返回 ``200`` + ``has_sync: false``，与 ``#/screener`` 的
``has_run: false`` 同口径，而不是把 ``DataUnavailableError`` 暴露成 503
「主力数据加载失败」。主回归见 ``tests/test_track_empty_state.py``；本文件从
API 层复核最小契约，便于 QA 按 ``pytest tests/api`` 单独执行。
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


def test_track_empty_db_returns_structured_empty_state(client):
    response = client.get("/api/v1/track/main-force")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert "error" not in body
    data = body["data"]
    assert data["has_sync"] is False
    assert data["has_data"] is False
    assert data["date"] is None
    assert data["dates"] == []
    assert data["forces"] == []
    assert data["clues"] == []
    assert data["series"]["dates"] == []
    assert body["meta"]["as_of"] is None
