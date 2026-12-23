"""Offline tests for Stage-1 funnel 3-tier fallback, 180d tags, paper-track, and digest."""
from __future__ import annotations

from datetime import date, timedelta

from finhub.db.connection import Database
from finhub.db.juejin_repo import JuejinRepository
from finhub.db.repositories import (
    BarRepository,
    InstrumentRepository,
    MetricRepository,
    OpsRepository,
    Repos,
    ScreenRepository,
    TrackRepository,
)
from finhub.services import juejin_funnel


def _seed_repos(tmp_path) -> Repos:
    db = Database(tmp_path / "funnel.db")
    db.init()
    repos = Repos(
        instrument=InstrumentRepository(db),
        bar=BarRepository(db),
        metric=MetricRepository(db),
        screen=ScreenRepository(db),
        track=TrackRepository(db),
        ops=OpsRepository(db),
        juejin=JuejinRepository(db),
    )

    iid_s = repos.instrument.upsert("stock", "002541", "鸿路钢构", exchange="SZ")
    iid_e = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")
    iid_b = repos.instrument.upsert("etf", "000300", "沪深300", exchange="SH")

    base = date(2025, 1, 2)
    bars_s = []
    bars_e = []
    bars_b = []
    price = 20.0
    for i in range(220):
        d = (base + timedelta(days=i)).isoformat()
        wave = 0.6 if (i % 6 < 3) else -0.55
        price = max(10.0, price + wave)
        bars_s.append({"date": d, "open": price - 0.1, "high": price + 0.5, "low": price - 0.5, "close": price, "volume": 100000, "amount": 2e6})
        ep = 4.0 + (0.04 if i % 4 < 2 else -0.03)
        bars_e.append({"date": d, "open": ep, "high": ep + 0.05, "low": ep - 0.05, "close": ep, "volume": 500000, "amount": 2e6})
        bp = 3800.0 + i * 1.2
        bars_b.append({"date": d, "open": bp, "high": bp + 5, "low": bp - 5, "close": bp, "volume": 1e6, "amount": 1e9})

    repos.bar.upsert_many(iid_s, bars_s, adjust="qfq", source="test")
    repos.bar.upsert_many(iid_e, bars_e, adjust="qfq", source="test")
    repos.bar.upsert_many(iid_b, bars_b, adjust="qfq", source="test")

    run_id = repos.screen.start_run("test")
    repos.screen.save_results(
        run_id,
        "stock",
        [
            {
                "instrument_id": iid_s,
                "code": "002541",
                "name": "鸿路钢构",
                "passed": True,
                "score": 82.0,
                "grade": "A",
                "plan": {"lower": 16.0, "upper": 24.0, "step_pct": 0.025},
            }
        ],
    )
    repos.screen.save_results(
        run_id,
        "etf",
        [
            {
                "instrument_id": iid_e,
                "code": "510300",
                "name": "沪深300ETF",
                "passed": True,
                "score": 76.0,
                "grade": "A",
                "plan": {"lower": 3.7, "upper": 4.3, "step_pct": 0.015},
            }
        ],
    )
    repos.screen.finish_run(run_id, "success")
    repos.screen.activate(run_id, ["stock", "etf"], as_of="2025-08-10")
    return repos


def test_build_weekly_batch_daily_fallback_and_digest(tmp_path, monkeypatch) -> None:
    repos = _seed_repos(tmp_path)
    # Force empty 5m cache so Tier 3 daily_60d fallback is exercised cleanly
    monkeypatch.setattr(juejin_funnel.bt5m_data, "load_bars", lambda code, freq: [])

    batch = juejin_funnel.build_weekly_batch(
        repos,
        assets=("stock", "etf"),
        top_n=5,
        promote_k=2,
        coarse_days=60,
        ensure_5m=False,
        batch_id="2026-W52",
    )
    assert batch["batch_id"] == "2026-W52"
    assert batch["status"] == "pending"
    assert batch["stage1_summary"]["screened_count"] == 2
    assert batch["stage1_summary"]["granularity_counts"]["daily_60d"] == 2
    assert len(batch["candidates"]) == 2
    for c in batch["candidates"]:
        assert c["stage1_granularity"] == "daily_60d"
        assert c["mdd_180d_pct"] is not None

    # Simulate worker submitting a recommendation and evaluate Paper-Track
    repos.juejin.upsert_candidate_result(
        "2026-W52",
        {
            "code": "002541",
            "asset": "stock",
            "name": "鸿路钢构",
            "best_strategy": "grid_cash_sweep",
            "final_score": 30.0,
            "recommended": True,
            "attribution": {"best_300s": {"adjusted_total_return_pct": 8.4, "max_drawdown_pct": -4.1, "alpha_annualized_pct": 12.2}},
        },
    )
    pt_stats = juejin_funnel.refresh_paper_track(repos)
    assert pt_stats["total_rows"] == 3
    summary = repos.juejin.paper_track_summary()
    assert summary["1w"]["total_count"] == 1

    md = juejin_funnel.format_juejin_weekly_digest(repos, "2026-W52")
    assert "002541" in md
    assert "grid_cash_sweep" in md
    assert "8.4%" in md
