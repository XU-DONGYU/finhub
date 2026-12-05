"""``/overlap/*`` 空态优先级矩阵（Issue #120，API 层）。

A. 空库 → 200 + ``has_sync=false`` + 空数组；
B. 已同步权重但无重叠物化 → 200 + ``has_sync=true`` + 空数组；
C. 真实故障 → 503 + 统一错误信封（不出现 ``has_sync``）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.api.app import create_app
    from finhub.api.deps import get_db, reset_state
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    return TestClient(create_app())


def test_overlap_indices_empty_db_returns_has_sync_false(client):
    response = client.get("/api/v1/overlap/indices")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["has_sync"] is False
    assert data["weight_date"] is None
    assert data["dates"] == []
    assert data["indices"]


def test_overlap_pairs_empty_db_returns_200_empty_contract(client):
    response = client.get("/api/v1/overlap/pairs?a=000300&b=000905")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["has_sync"] is False
    assert data["pairs"] == []
    assert data["metrics"] is None


def test_overlap_matrix_empty_db_returns_200_empty_contract(client):
    response = client.get("/api/v1/overlap/matrix?mode=smin")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["has_sync"] is False
    assert data["codes"] == [] and data["values"] == []


def test_overlap_synced_without_pairs_returns_has_sync_true(client):
    from finhub.api.deps import get_repos

    repos = get_repos()
    repos.track.replace_index_weights(
        "000300", "2026-10-30",
        [("600000", "浦发银行", None, 1.0, None)],
    )
    repos.track.replace_index_weights(
        "000905", "2026-10-30",
        [("600000", "浦发银行", None, 1.0, None)],
    )

    indices = client.get("/api/v1/overlap/indices").json()["data"]
    assert indices["has_sync"] is True
    assert indices["dates"] == ["2026-10-30"]

    pair = client.get("/api/v1/overlap/pairs?a=000300&b=000905")
    assert pair.status_code == 200
    assert pair.json()["data"]["has_sync"] is True
    assert pair.json()["data"]["pairs"] == []

    matrix = client.get("/api/v1/overlap/matrix?mode=smin")
    assert matrix.status_code == 200
    assert matrix.json()["data"]["has_sync"] is True
    assert matrix.json()["data"]["codes"] == []
