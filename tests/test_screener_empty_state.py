"""筛选 API 空态契约：`has_run` 区分空库与「筛选后无标的通过」。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state, get_db, get_repos
    from finhub.api.app import create_app

    get_settings.cache_clear()
    reset_state()
    db = get_db()
    db.init()
    return TestClient(create_app()), get_repos()


def test_screener_items_has_run_false_on_empty_db(client):
    http, _repos = client
    response = http.get("/api/v1/screener/items?asset=stock&page_size=10")
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 0
    assert data["items"] == []
    assert data["run_id"] is None
    assert data["has_run"] is False

    assets = http.get("/api/v1/screener/assets").json()["data"]
    assert assets["has_run"] is False
    assert assets["run_id"] is None


def test_screener_items_has_run_true_after_empty_success(client):
    http, repos = client
    run_id = repos.screen.start_run("test")
    repos.screen.finish_run(run_id, "success", stats={}, data_as_of="2026-11-26")
    repos.screen.activate(run_id, ["stock"], "2026-11-26")

    response = http.get("/api/v1/screener/items?asset=stock&page_size=10")
    data = response.json()["data"]
    assert data["total"] == 0
    assert data["has_run"] is True
    assert data["run_id"] == run_id

    assets = http.get("/api/v1/screener/assets").json()["data"]
    assert assets["has_run"] is True
    assert assets["run_id"] == run_id
