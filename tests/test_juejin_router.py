"""Offline FastAPI tests for /api/v1/juejin/* worker auth and dashboard endpoints."""
from __future__ import annotations

from fastapi.testclient import TestClient

from finhub.api import deps
from finhub.api.app import create_app
from finhub.config import get_settings


def _setup_client(tmp_path, monkeypatch, token: str = "secret-worker-token-123"):
    monkeypatch.setenv("FINHUB_DB", str(tmp_path / "juejin_api.db"))
    monkeypatch.setenv("FINHUB_JUEJIN_WORKER_TOKEN", token)
    monkeypatch.setenv("FINHUB_NOTIFY_WEBHOOK", "")
    monkeypatch.setenv("FINHUB_JUEJIN_WEBHOOK", "")
    get_settings.cache_clear()
    deps.reset_state()
    app = create_app()
    client = TestClient(app)
    return client


def test_worker_auth_503_when_token_unset(tmp_path, monkeypatch) -> None:
    client = _setup_client(tmp_path, monkeypatch, token="")
    resp = client.get("/api/v1/juejin/worker/next-batch")
    assert resp.status_code == 503


def test_worker_auth_and_end_to_end_endpoints(tmp_path, monkeypatch) -> None:
    client = _setup_client(tmp_path, monkeypatch, token="super-secret-token")

    # Missing/invalid bearer token rejected
    assert client.get("/api/v1/juejin/worker/next-batch").status_code == 401
    assert (
        client.get(
            "/api/v1/juejin/worker/next-batch",
            headers={"Authorization": "Bearer wrong-token"},
        ).status_code
        == 401
    )

    headers = {"Authorization": "Bearer super-secret-token"}

    # Empty dashboard state
    b_empty = client.get("/api/v1/juejin/batches")
    assert b_empty.status_code == 200 and b_empty.json()["data"]["items"] == []

    # Seed a batch through repo
    repos = deps.get_repos()
    repos.juejin.create_or_replace_batch(
        batch_id="2026-W52",
        assets=["stock"],
        config={"top_n": 10, "promote_k": 5},
        stage1_summary={"screened_count": 10, "evaluated_count": 10, "promoted_count": 1},
        candidates=[{"code": "002541", "asset": "stock", "name": "鸿路钢构", "stage1_rank": 1}],
    )

    # Pull next batch
    nxt = client.get("/api/v1/juejin/worker/next-batch", headers=headers)
    assert nxt.status_code == 200
    assert nxt.json()["data"]["batch"]["batch_id"] == "2026-W52"

    # Claim
    cl = client.post(
        "/api/v1/juejin/worker/batches/2026-W52/claim",
        headers=headers,
        json={"worker_host": "N150-MINI"},
    )
    assert cl.status_code == 200
    assert cl.json()["data"]["batch"]["status"] == "running"

    # Submit result
    sub = client.post(
        "/api/v1/juejin/worker/batches/2026-W52/results",
        headers=headers,
        json={
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "stage1_rank": 1,
            "stage1_return_pct": 5.2,
            "best_strategy": "grid_cash_sweep",
            "final_score": 31.4,
            "recommended": True,
            "ablation": [{"variant": "grid_base", "score": 18.0}, {"variant": "grid_cash_sweep", "score": 31.4}],
            "attribution": {"best_300s": {"adjusted_total_return_pct": 7.8, "max_drawdown_pct": -3.9}},
            "equity_series": [{"date": "2026-12-01", "strategy_nav": 1.0, "benchmark_nav": 1.0, "drawdown_pct": 0.0}],
        },
    )
    assert sub.status_code == 200

    # Complete
    comp = client.post(
        "/api/v1/juejin/worker/batches/2026-W52/complete",
        headers=headers,
        json={"status": "completed", "notify": True},
    )
    assert comp.status_code == 200
    assert comp.json()["data"]["batch"]["status"] == "completed"

    # Dashboard reads
    detail = client.get("/api/v1/juejin/batches/2026-W52")
    assert detail.status_code == 200
    d = detail.json()["data"]
    assert d["funnel_stats"]["recommended_count"] == 1
    assert len(d["calibration"]) == 1
    assert d["calibration"][0]["diff_pct"] == 2.6

    cand = client.get("/api/v1/juejin/batches/2026-W52/candidates/002541")
    assert cand.status_code == 200
    assert len(cand.json()["data"]["item"]["equity_series"]) == 1

    # Sim snapshot push + read
    ss = client.post(
        "/api/v1/juejin/worker/sim-snapshot",
        headers=headers,
        json={
            "strategy_key": "honglu_sim",
            "strategy_name": "鸿路钢构仿真",
            "worker_host": "N150-MINI",
            "as_of": "2026-12-23 15:10:00",
            "status": "running",
            "nav": 36000.0,
            "cash": 10000.0,
            "total_return_pct": 2.86,
        },
    )
    assert ss.status_code == 200
    sr = client.get("/api/v1/juejin/sim-status")
    assert sr.status_code == 200 and sr.json()["data"]["total"] == 1
