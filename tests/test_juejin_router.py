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
    assert sr.status_code == 200
    sr_data = sr.json()["data"]
    assert sr_data["total"] == 1
    assert sr_data["summary"]["total_slots"] == 1
    assert sr_data["summary"]["running_count"] == 1
    assert sr_data["summary"]["isolated_count"] == 0
    assert sr_data["summary"]["total_allocated_cash"] is None
    assert sr_data["summary"]["total_nav"] == 36000.0
    assert sr_data["summary"]["total_pnl"] is None
    assert sr_data["summary"]["total_return_pct"] is None


def test_worker_recommended_and_sim_snapshot_delete_endpoints(tmp_path, monkeypatch) -> None:
    client = _setup_client(tmp_path, monkeypatch, token="super-secret-token")
    headers = {"Authorization": "Bearer super-secret-token"}

    # Auth guard (401 without token or wrong token)
    assert client.get("/api/v1/juejin/worker/recommended").status_code == 401
    assert (
        client.get("/api/v1/juejin/worker/recommended", headers={"Authorization": "Bearer bad"}).status_code
        == 401
    )
    assert client.delete("/api/v1/juejin/worker/sim-snapshot/slot_a").status_code == 401

    # Empty DB
    empty = client.get("/api/v1/juejin/worker/recommended", headers=headers)
    assert empty.status_code == 200
    assert empty.json()["data"] == {
        "batch_id": None,
        "batch_status": None,
        "finished_at": None,
        "items": [],
    }

    # Seed batches + recommended candidates with Stage-1 plan
    repos = deps.get_repos()
    repos.juejin.create_or_replace_batch(
        batch_id="2026-W50",
        assets=["stock", "etf"],
        config={},
        stage1_summary={},
        candidates=[
            {
                "code": "002541",
                "asset": "stock",
                "name": "鸿路钢构",
                "plan": {"lower": 16.0, "upper": 22.0, "step_pct": 0.025, "k": 0.7},
            },
            {
                "code": "510300",
                "asset": "etf",
                "name": "沪深300ETF",
                "plan": {"lower": 3.7, "upper": 4.3, "step_pct": 0.015, "k": 0.8},
            },
        ],
    )
    repos.juejin.upsert_candidate_result(
        "2026-W50",
        {
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "best_strategy": "grid_cash_sweep",
            "final_score": 32.5,
            "mdd_180d_pct": 12.1,
            "adx_14": 17.3,
            "stage1_rank": 1,
            "stage1_return_pct": 6.4,
            "stage1_annual_pct": 25.0,
            "stage1_mdd_pct": 3.8,
            "recommended": True,
        },
    )
    repos.juejin.upsert_candidate_result(
        "2026-W50",
        {
            "code": "510300",
            "asset": "etf",
            "name": "沪深300ETF",
            "best_strategy": "grid_base",
            "final_score": 28.0,
            "stage1_rank": 1,
            "recommended": True,
        },
    )
    repos.juejin.complete_batch("2026-W50", status="completed")

    # Newer pending batch should not override latest completed batch with recommended rows
    repos.juejin.create_or_replace_batch(
        batch_id="2026-W51",
        assets=["stock"],
        config={},
        stage1_summary={},
        candidates=[],
        status="pending",
    )

    all_rec = client.get("/api/v1/juejin/worker/recommended", headers=headers)
    assert all_rec.status_code == 200
    d = all_rec.json()["data"]
    assert d["batch_id"] == "2026-W50"
    assert d["batch_status"] == "completed"
    assert [it["code"] for it in d["items"]] == ["002541", "510300"]
    assert d["items"][0]["plan"] == {"lower": 16.0, "upper": 22.0, "step_pct": 0.025, "k": 0.7}

    etf_rec = client.get("/api/v1/juejin/worker/recommended?asset=etf&limit=1", headers=headers)
    assert etf_rec.status_code == 200
    assert [it["code"] for it in etf_rec.json()["data"]["items"]] == ["510300"]

    lim_rec = client.get("/api/v1/juejin/worker/recommended?limit=1", headers=headers)
    assert lim_rec.status_code == 200
    assert [it["code"] for it in lim_rec.json()["data"]["items"]] == ["002541"]

    by_bid = client.get("/api/v1/juejin/worker/recommended?batch_id=2026-W51", headers=headers)
    assert by_bid.status_code == 200
    assert by_bid.json()["data"]["batch_id"] == "2026-W51"
    assert by_bid.json()["data"]["items"] == []

    miss_bid = client.get("/api/v1/juejin/worker/recommended?batch_id=2099-W99", headers=headers)
    assert miss_bid.status_code == 200
    assert miss_bid.json()["data"] == {
        "batch_id": "2099-W99",
        "batch_status": None,
        "finished_at": None,
        "items": [],
    }

    # Push two isolated sim snapshots and check summary math
    for payload in (
        {
            "strategy_key": "slot_stock",
            "strategy_name": "鸿路钢构独立仓",
            "as_of": "2026-12-25 15:10:00",
            "status": "running",
            "nav": 53000.0,
            "cash": 21000.0,
            "market_value": 32000.0,
            "daily_pnl": 420.0,
            "total_return_pct": 6.0,
            "health": {
                "slot_mode": "isolated_subledger",
                "symbol": "SZSE.002541",
                "asset": "stock",
                "allocated_cash": 50000.0,
                "realized_pnl": 900.0,
                "total_fees": 22.5,
                "anchor": 19.2,
                "fill_count": 6,
                "reject_count": 0,
            },
        },
        {
            "strategy_key": "slot_etf",
            "strategy_name": "300ETF独立仓",
            "as_of": "2026-12-25 15:10:00",
            "status": "running",
            "nav": 49000.0,
            "cash": 19000.0,
            "market_value": 30000.0,
            "daily_pnl": -120.0,
            "total_return_pct": -2.0,
            "health": {
                "slot_mode": "isolated_subledger",
                "symbol": "SHSE.510300",
                "asset": "etf",
                "allocated_cash": 50000.0,
                "realized_pnl": -100.0,
                "total_fees": 7.5,
                "anchor": 3.95,
                "fill_count": 4,
                "reject_count": 1,
            },
        },
    ):
        resp = client.post("/api/v1/juejin/worker/sim-snapshot", headers=headers, json=payload)
        assert resp.status_code == 200

    sim_resp = client.get("/api/v1/juejin/sim-status")
    assert sim_resp.status_code == 200
    sim_data = sim_resp.json()["data"]
    assert sim_data["total"] == 2
    assert sim_data["summary"] == {
        "total_slots": 2,
        "running_count": 2,
        "isolated_count": 2,
        "total_allocated_cash": 100000.0,
        "total_nav": 102000.0,
        "total_cash": 40000.0,
        "total_market_value": 62000.0,
        "total_daily_pnl": 300.0,
        "total_realized_pnl": 800.0,
        "total_fees": 30.0,
        "total_pnl": 2000.0,
        "total_return_pct": 2.0,
    }

    # Delete existing snapshot -> 200, second delete -> 404
    del_ok = client.delete("/api/v1/juejin/worker/sim-snapshot/slot_etf", headers=headers)
    assert del_ok.status_code == 200
    assert del_ok.json()["data"] == {"strategy_key": "slot_etf", "deleted": True}

    del_404 = client.delete("/api/v1/juejin/worker/sim-snapshot/slot_etf", headers=headers)
    assert del_404.status_code == 404

    after_del = client.get("/api/v1/juejin/sim-status").json()["data"]
    assert after_del["total"] == 1
    assert after_del["items"][0]["strategy_key"] == "slot_stock"
