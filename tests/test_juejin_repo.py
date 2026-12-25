"""Offline tests for JuejinRepository persistence, resume state, streaks, and paper-track."""
from __future__ import annotations

from finhub.db.connection import Database
from finhub.db.juejin_repo import JuejinRepository


def _make_repo(tmp_path) -> JuejinRepository:
    db = Database(tmp_path / "test.db")
    db.init()
    return JuejinRepository(db)


def test_batch_lifecycle_and_resume_state(tmp_path) -> None:
    repo = _make_repo(tmp_path)
    created = repo.create_or_replace_batch(
        batch_id="2026-W50",
        assets=["stock", "etf"],
        config={"top_n": 10, "promote_k": 5},
        stage1_summary={"screened_count": 20, "promoted_count": 2},
        candidates=[
            {"code": "002541", "asset": "stock", "name": "鸿路钢构"},
            {"code": "513180", "asset": "etf", "name": "恒生科技ETF"},
        ],
    )
    assert created["status"] == "pending"

    nxt = repo.get_next_pending_batch()
    assert nxt is not None and nxt["batch_id"] == "2026-W50"
    assert nxt["completed_codes"] == []

    claimed = repo.claim_batch("2026-W50", "N100-HOST")
    assert claimed is not None
    assert claimed["status"] == "running"
    assert claimed["worker_host"] == "N100-HOST"

    repo.upsert_candidate_result(
        "2026-W50",
        {
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "best_strategy": "grid_cash_sweep",
            "final_score": 25.5,
            "recommended": True,
            "ablation": [{"variant": "grid_base", "score": 10.0}],
            "attribution": {"best_300s": {"adjusted_total_return_pct": 6.2}},
            "equity_series": [{"date": "2026-12-01", "strategy_nav": 1.0, "benchmark_nav": 1.0}],
        },
    )
    # Idempotent update
    repo.upsert_candidate_result(
        "2026-W50",
        {
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "best_strategy": "grid_cash_sweep",
            "final_score": 28.0,
            "recommended": True,
            "ablation": [],
            "attribution": {"best_300s": {"adjusted_total_return_pct": 7.1}},
            "equity_series": [],
        },
    )

    nxt2 = repo.get_next_pending_batch()
    assert nxt2 is not None and nxt2["completed_codes"] == ["002541"]

    res_list = repo.list_candidate_results("2026-W50")
    assert len(res_list) == 1
    assert res_list[0]["final_score"] == 28.0

    done = repo.complete_batch("2026-W50", status="completed")
    assert done is not None and done["status"] == "completed" and done["finished_at"]
    assert repo.get_next_pending_batch() is None


def test_recommendation_streaks_and_sim_snapshot(tmp_path) -> None:
    repo = _make_repo(tmp_path)
    for bid in ("2026-W49", "2026-W50", "2026-W51"):
        repo.create_or_replace_batch(
            batch_id=bid,
            assets=["stock"],
            config={},
            stage1_summary={},
            candidates=[{"code": "002541", "asset": "stock"}],
        )
        repo.upsert_candidate_result(
            bid,
            {"code": "002541", "asset": "stock", "recommended": True, "final_score": 20.0},
        )
    streaks = repo.recent_recommendation_streaks("2026-W51", window_batches=4)
    assert streaks["002541"] == 3

    snap = repo.upsert_sim_snapshot(
        {
            "strategy_key": "honglu_live",
            "strategy_name": "鸿路钢构仿真",
            "worker_host": "WIN-LAB",
            "as_of": "2026-12-23 15:10:00",
            "status": "running",
            "nav": 36200.5,
            "cash": 12000.0,
            "market_value": 24200.5,
            "daily_pnl": 180.0,
            "total_return_pct": 3.43,
            "positions": [{"symbol": "SZSE.002541", "volume": 1200, "available": 1000}],
        }
    )
    assert snap["strategy_key"] == "honglu_live"
    listed = repo.list_sim_snapshots()
    assert len(listed) == 1 and listed[0]["positions"][0]["volume"] == 1200


def test_get_latest_recommended_candidates_and_fallback(tmp_path) -> None:
    repo = _make_repo(tmp_path)
    empty = repo.get_latest_recommended_candidates()
    assert empty == {"batch_id": None, "batch_status": None, "finished_at": None, "items": []}

    missing = repo.get_latest_recommended_candidates(batch_id="2099-W01")
    assert missing == {"batch_id": "2099-W01", "batch_status": None, "finished_at": None, "items": []}

    # Batch 1: completed with recommended=1 across two assets
    repo.create_or_replace_batch(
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
                "profile": {
                    "vol_regime": "high_vol",
                    "structure_regime": "strong_mean_revert",
                    "t0_capable": False,
                    "cb_tier": None,
                    "traits": ["高波动", "强均值回归", "T+1"],
                },
            },
            {
                "code": "510300",
                "asset": "etf",
                "name": "沪深300ETF",
                "plan": {"lower": 3.7, "upper": 4.3, "step_pct": 0.015, "k": 0.8},
            },
            {
                "code": "600000",
                "asset": "stock",
                "name": "浦发银行",
                "plan": {"lower": 8.0, "upper": 10.5, "step_pct": 0.02},
            },
        ],
    )
    repo.upsert_candidate_result(
        "2026-W50",
        {
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "best_strategy": "grid_cash_sweep",
            "final_score": 30.0,
            "mdd_180d_pct": 14.2,
            "adx_14": 18.5,
            "stage1_rank": 2,
            "stage1_return_pct": 6.1,
            "stage1_annual_pct": 24.4,
            "stage1_mdd_pct": 4.2,
            "recommended": True,
        },
    )
    repo.upsert_candidate_result(
        "2026-W50",
        {
            "code": "510300",
            "asset": "etf",
            "name": "沪深300ETF",
            "best_strategy": "grid_base",
            "final_score": 30.0,
            "mdd_180d_pct": 8.0,
            "adx_14": 15.0,
            "stage1_rank": 1,
            "stage1_return_pct": 4.0,
            "stage1_annual_pct": 16.0,
            "stage1_mdd_pct": 2.1,
            "recommended": True,
        },
    )
    repo.upsert_candidate_result(
        "2026-W50",
        {
            "code": "600000",
            "asset": "stock",
            "name": "浦发银行",
            "best_strategy": "grid_base",
            "final_score": 50.0,
            "stage1_rank": 1,
            "recommended": False,
        },
    )
    repo.complete_batch("2026-W50", status="completed")

    # Batch 2: newer pending batch without results must NOT shadow completed W50
    repo.create_or_replace_batch(
        batch_id="2026-W51",
        assets=["stock"],
        config={},
        stage1_summary={},
        candidates=[],
        status="pending",
    )

    rec = repo.get_latest_recommended_candidates()
    assert rec["batch_id"] == "2026-W50"
    assert rec["batch_status"] == "completed"
    assert rec["finished_at"] is not None
    # Ordered by final_score DESC, stage1_rank ASC -> 510300 (rank 1) before 002541 (rank 2)
    assert [it["code"] for it in rec["items"]] == ["510300", "002541"]
    assert rec["items"][1]["plan"] == {"lower": 16.0, "upper": 22.0, "step_pct": 0.025, "k": 0.7}
    assert rec["items"][1]["profile"] == {
        "vol_regime": "high_vol",
        "structure_regime": "strong_mean_revert",
        "t0_capable": False,
        "cb_tier": None,
        "traits": ["高波动", "强均值回归", "T+1"],
    }
    assert rec["items"][0]["profile"] == {}
    assert rec["items"][1]["mdd_180d_pct"] == 14.2
    assert rec["items"][1]["adx_14"] == 18.5
    assert rec["items"][1]["stage1_annual_pct"] == 24.4

    # Asset & limit filters
    rec_stock = repo.get_latest_recommended_candidates(asset="stock", limit=5)
    assert [it["code"] for it in rec_stock["items"]] == ["002541"]
    rec_lim = repo.get_latest_recommended_candidates(limit=0)
    assert len(rec_lim["items"]) == 1  # clamped to min 1

    # Explicit pending batch returns empty items with that batch's metadata
    rec_w51 = repo.get_latest_recommended_candidates(batch_id="2026-W51")
    assert rec_w51["batch_id"] == "2026-W51"
    assert rec_w51["batch_status"] == "pending"
    assert rec_w51["items"] == []


def test_delete_sim_snapshot(tmp_path) -> None:
    repo = _make_repo(tmp_path)
    assert repo.delete_sim_snapshot("missing_slot") is False
    assert repo.delete_sim_snapshot("   ") is False

    repo.upsert_sim_snapshot(
        {
            "strategy_key": "slot_a",
            "strategy_name": "槽位A",
            "as_of": "2026-12-23 15:10:00",
            "status": "running",
            "nav": 50000.0,
        }
    )
    assert repo.delete_sim_snapshot("slot_a") is True
    assert repo.list_sim_snapshots() == []
    assert repo.delete_sim_snapshot("slot_a") is False
