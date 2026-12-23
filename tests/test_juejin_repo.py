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
