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


def test_ensure_symbol_receives_raw_code_without_dot_prefix(tmp_path, monkeypatch) -> None:
    repos = _seed_repos(tmp_path)
    seen_codes: list[str] = []

    class FakeIntradayRepo:
        def ensure_symbol(self, code: str, start_5m: str, start_daily: str, end_date: str):
            seen_codes.append(code)
            return [], []

    monkeypatch.setattr(juejin_funnel, "IntradayRepository", FakeIntradayRepo)
    monkeypatch.setattr(juejin_funnel.bt5m_data, "load_bars", lambda code, freq: [])

    juejin_funnel.build_weekly_batch(
        repos,
        assets=("stock",),
        top_n=2,
        promote_k=1,
        max_total=1,
        coarse_days=60,
        ensure_5m=True,
        sleep_seconds=0.0,
        batch_id="2026-W53",
    )
    assert seen_codes == ["002541"]


def test_cross_asset_backfill_fills_up_to_max_total(tmp_path, monkeypatch) -> None:
    db = Database(tmp_path / "backfill.db")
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
    base = date(2025, 1, 2)
    run_id = repos.screen.start_run("test")
    stock_rows = []
    for idx, code in enumerate(("600000", "600036", "000001", "002541")):
        iid = repos.instrument.upsert("stock", code, f"S{idx}", exchange="SH" if code.startswith("6") else "SZ")
        bars = []
        p = 10.0 + idx
        for i in range(180):
            d = (base + timedelta(days=i)).isoformat()
            p = max(5.0, p + (0.3 if i % 4 < 2 else -0.25))
            bars.append({"date": d, "open": p, "high": p + 0.3, "low": p - 0.3, "close": p, "volume": 100000, "amount": 1e6})
        repos.bar.upsert_many(iid, bars, adjust="qfq", source="test")
        stock_rows.append({"instrument_id": iid, "code": code, "name": f"S{idx}", "passed": True, "score": 80 - idx, "grade": "A", "plan": {}})
    repos.screen.save_results(run_id, "stock", stock_rows)

    iid_e = repos.instrument.upsert("etf", "510300", "E0", exchange="SH")
    ebars = [{"date": (base + timedelta(days=i)).isoformat(), "open": 4.0, "high": 4.1, "low": 3.9, "close": 4.0 + (0.05 if i % 2 == 0 else -0.04), "volume": 500000, "amount": 2e6} for i in range(180)]
    repos.bar.upsert_many(iid_e, ebars, adjust="qfq", source="test")
    repos.screen.save_results(run_id, "etf", [{"instrument_id": iid_e, "code": "510300", "name": "E0", "passed": True, "score": 75, "grade": "A", "plan": {}}])
    repos.screen.finish_run(run_id, "success")
    repos.screen.activate(run_id, ["stock", "etf", "cb"], as_of="2025-07-01")

    monkeypatch.setattr(juejin_funnel.bt5m_data, "load_bars", lambda code, freq: [])
    batch = juejin_funnel.build_weekly_batch(
        repos,
        assets=("stock", "etf", "cb"),
        top_n=5,
        promote_k=2,
        max_total=4,
        coarse_days=60,
        ensure_5m=False,
        batch_id="2026-W52-BF",
    )
    assert len(batch["candidates"]) == 4
    promoted_codes = {c["code"] for c in batch["candidates"]}
    assert "510300" in promoted_codes
    assert len([c for c in batch["candidates"] if c["asset"] == "stock"]) == 3
    pool_promoted = {r["code"] for r in batch["stage1_summary"]["screened_pool"] if r["promoted"]}
    assert pool_promoted == promoted_codes


def test_default_funnel_quotas_are_60_15_30(monkeypatch) -> None:
    from finhub.config import get_settings

    for key in ("FINHUB_JUEJIN_FUNNEL_TOP_N", "FINHUB_JUEJIN_PROMOTE_TOP_K", "FINHUB_JUEJIN_PROMOTE_MAX_TOTAL"):
        monkeypatch.delenv(key, raising=False)
    get_settings.cache_clear()
    s = get_settings()
    assert s.juejin_funnel_top_n == 60
    assert s.juejin_promote_top_k == 15
    assert s.juejin_promote_max_total == 30
    get_settings.cache_clear()


def test_worker_recommended_and_delete_sim_snapshot_service(tmp_path) -> None:
    repos = _seed_repos(tmp_path)
    repos.juejin.create_or_replace_batch(
        batch_id="2026-W54",
        assets=["stock", "etf"],
        config={},
        stage1_summary={},
        candidates=[
            {"code": "002541", "asset": "stock", "plan": {"lower": 15.0, "upper": 21.0, "step_pct": 0.02}},
            {"code": "510300", "asset": "etf", "plan": {"lower": 3.8, "upper": 4.2, "step_pct": 0.01}},
        ],
    )
    repos.juejin.upsert_candidate_result(
        "2026-W54",
        {"code": "002541", "asset": "stock", "final_score": 21.0, "stage1_rank": 1, "recommended": True},
    )
    repos.juejin.upsert_candidate_result(
        "2026-W54",
        {"code": "510300", "asset": "etf", "final_score": 25.0, "stage1_rank": 1, "recommended": True},
    )
    repos.juejin.complete_batch("2026-W54", status="partial")

    # Invalid asset is filtered to None (returns all valid assets)
    all_rec = juejin_funnel.get_worker_recommended(repos, asset="invalid", limit=10)
    assert all_rec["batch_id"] == "2026-W54"
    assert [it["code"] for it in all_rec["items"]] == ["510300", "002541"]

    etf_only = juejin_funnel.get_worker_recommended(repos, asset="etf", limit=10)
    assert [it["code"] for it in etf_only["items"]] == ["510300"]

    repos.juejin.upsert_sim_snapshot(
        {"strategy_key": "etf_slot", "strategy_name": "ETF槽位", "as_of": "2026-12-23 15:10:00", "status": "running"}
    )
    assert juejin_funnel.delete_sim_snapshot(repos, "etf_slot") is True
    assert juejin_funnel.delete_sim_snapshot(repos, "etf_slot") is False


def test_sim_snapshots_summary_isolated_and_legacy_compat(tmp_path) -> None:
    repos = _seed_repos(tmp_path)

    # Empty state
    empty = juejin_funnel.list_sim_snapshots_with_staleness(repos)
    assert empty["total"] == 0
    assert empty["items"] == []
    assert empty["summary"] == {
        "total_slots": 0,
        "running_count": 0,
        "isolated_count": 0,
        "total_allocated_cash": None,
        "total_nav": None,
        "total_cash": None,
        "total_market_value": None,
        "total_daily_pnl": None,
        "total_realized_pnl": None,
        "total_fees": None,
        "total_pnl": None,
        "total_return_pct": None,
    }

    # Legacy single-symbol snapshot (no isolated health fields)
    repos.juejin.upsert_sim_snapshot(
        {
            "strategy_key": "legacy_slot",
            "strategy_name": "旧版仿真",
            "as_of": "2026-12-23 15:10:00",
            "status": "running",
            "nav": 36000.0,
            "cash": 12000.0,
            "market_value": 24000.0,
            "daily_pnl": 150.25,
            "total_return_pct": 2.86,
        }
    )
    leg = juejin_funnel.list_sim_snapshots_with_staleness(repos)
    assert leg["total"] == 1
    assert leg["summary"]["total_slots"] == 1
    assert leg["summary"]["running_count"] == 1
    assert leg["summary"]["isolated_count"] == 0
    assert leg["summary"]["total_allocated_cash"] is None
    assert leg["summary"]["total_nav"] == 36000.0
    assert leg["summary"]["total_pnl"] is None
    assert leg["summary"]["total_return_pct"] is None
    assert leg["summary"]["total_realized_pnl"] is None
    assert leg["summary"]["total_fees"] is None

    # Multi-slot isolated subledger math (plus stale slot excluded from running_count)
    juejin_funnel.delete_sim_snapshot(repos, "legacy_slot")
    repos.juejin.upsert_sim_snapshot(
        {
            "strategy_key": "slot_1",
            "strategy_name": "槽位1",
            "as_of": "2026-12-25 15:10:00",
            "status": "running",
            "nav": 52000.0,
            "cash": 20000.0,
            "market_value": 32000.0,
            "daily_pnl": 300.5,
            "total_return_pct": 4.0,
            "health": {
                "slot_mode": "isolated_subledger",
                "allocated_cash": 50000.0,
                "realized_pnl": 850.25,
                "total_fees": 18.4,
            },
        }
    )
    repos.juejin.upsert_sim_snapshot(
        {
            "strategy_key": "slot_2",
            "strategy_name": "槽位2",
            "as_of": "2026-12-25 15:10:00",
            "status": "running",
            "nav": 49500.0,
            "cash": 19500.0,
            "market_value": 30000.0,
            "daily_pnl": -120.25,
            "total_return_pct": -1.0,
            "health": {
                "slot_mode": "isolated_subledger",
                "allocated_cash": 50000.0,
                "realized_pnl": True,  # bool ignored safely
                "total_fees": 12.1,
            },
        }
    )
    # Mark slot_2 stale directly in DB
    with repos.juejin.db.write() as conn:
        conn.execute(
            "UPDATE juejin_sim_snapshot SET updated_at=? WHERE strategy_key=?",
            ("2020-01-01T00:00:00+00:00", "slot_2"),
        )

    res = juejin_funnel.list_sim_snapshots_with_staleness(repos)
    assert res["total"] == 2
    s = res["summary"]
    assert s["total_slots"] == 2
    assert s["running_count"] == 1
    assert s["isolated_count"] == 2
    assert s["total_allocated_cash"] == 100000.0
    assert s["total_nav"] == 101500.0
    assert s["total_cash"] == 39500.0
    assert s["total_market_value"] == 62000.0
    assert s["total_daily_pnl"] == 180.25
    assert s["total_realized_pnl"] == 850.25
    assert s["total_fees"] == 30.5
    assert s["total_pnl"] == 1500.0
    assert s["total_return_pct"] == 1.5


def test_build_symbol_profile_classifications_and_edge_cases() -> None:
    # High-vol + strong mean-reverting stock (high_vol checked before low_vol)
    high_mr = juejin_funnel.build_symbol_profile(
        {
            "vol_ann": 16.0,  # would be low_vol alone, overridden by atr_pct >= 3.0
            "atr_pct": 3.4,
            "hurst": 0.39,
            "adf_p": 0.012,
            "half_life": 5.5,
            "adx": 18.0,
            "slope_ann": 3.0,
            "ch_width": 14.2,
            "crossings": 9,
            "avg_amount": 1.2e8,
            "turnover": 0.035,
        },
        {"mdd_180d_pct": 12.0, "adx_14": 29.0},
        "stock",
        "002541",
    )
    assert high_mr["vol_regime"] == "high_vol"
    assert high_mr["structure_regime"] == "strong_mean_revert"
    assert high_mr["t0_capable"] is False
    assert high_mr["cb_tier"] is None
    assert high_mr["traits"] == ["高波动", "强均值回归", "T+1"]
    assert "cb_price" not in high_mr
    assert high_mr["crossings"] == 9
    assert high_mr["half_life"] == 5.5

    # Low-vol + trend-drift stock (trend triggered by slope_ann / adx / hurst)
    low_trend = juejin_funnel.build_symbol_profile(
        {
            "vol_ann": 15.2,
            "atr_pct": 1.4,
            "hurst": 0.56,
            "adx": None,  # falls back to aux.adx_14
            "slope_ann": 15.8,
        },
        {"mdd_180d_pct": 9.5, "adx_14": 26.4},
        "stock",
        "600036",
    )
    assert low_trend["vol_regime"] == "low_vol"
    assert low_trend["structure_regime"] == "trend_drift"
    assert low_trend["adx"] == 26.4
    assert low_trend["t0_capable"] is False
    assert low_trend["traits"] == ["低波动", "趋势漂移", "T+1"]

    # High mdd_180d_pct alone triggers high_vol even when vol/atr are missing
    mdd_only = juejin_funnel.build_symbol_profile(
        {"hurst": 0.48, "adx": 20.0},
        {"mdd_180d_pct": 24.5},
        "stock",
        "300750",
    )
    assert mdd_only["vol_regime"] == "high_vol"
    assert mdd_only["structure_regime"] == "range_bound"

    # T+0 ETF (prefix and explicit code list) vs T+1 ETF
    etf_prefix = juejin_funnel.build_symbol_profile(
        {"vol_ann": 14.0, "atr_pct": 1.2, "hurst": 0.48, "adx": 16.0},
        {"mdd_180d_pct": 6.0},
        "etf",
        "513180",
    )
    assert etf_prefix["t0_capable"] is True
    assert etf_prefix["traits"] == ["低波动", "区间震荡", "T+0"]

    etf_explicit = juejin_funnel.build_symbol_profile(
        {"vol_ann": 22.0, "atr_pct": 2.1, "hurst": 0.50, "adx": 19.0},
        {"mdd_180d_pct": 10.0},
        "etf",
        "159941",
    )
    assert etf_explicit["vol_regime"] == "mid_vol"
    assert etf_explicit["t0_capable"] is True
    assert etf_explicit["traits"] == ["中波动", "区间震荡", "T+0"]

    etf_t1 = juejin_funnel.build_symbol_profile(
        {"vol_ann": 17.5, "atr_pct": 1.5, "hurst": 0.50, "adx": 19.0},
        {"mdd_180d_pct": 8.0},
        "etf",
        "510300",
    )
    assert etf_t1["t0_capable"] is False
    assert etf_t1["traits"] == ["低波动", "区间震荡", "T+1"]

    # CB: double_low vs high_price_guard vs balanced
    cb_dl = juejin_funnel.build_symbol_profile(
        {
            "cb_price": 109.5,
            "double_low": 122.4,
            "premium_rate": 0.129,
            "redeem_days": 0,
            "redeem_need": 15,
            "ytm": 0.018,
            "vol_ann": 12.0,
            "atr_pct": 1.1,
            "hurst": 0.49,
            "adx": 14.0,
        },
        {"mdd_180d_pct": 4.2},
        "cb",
        "113050",
    )
    assert cb_dl["t0_capable"] is True
    assert cb_dl["cb_tier"] == "double_low"
    assert cb_dl["cb_price"] == 109.5
    assert cb_dl["double_low"] == 122.4
    assert cb_dl["redeem_days"] == 0
    assert cb_dl["redeem_need"] == 15
    assert "双低债底" in cb_dl["traits"]
    assert "T+0" in cb_dl["traits"]

    cb_guard_price = juejin_funnel.build_symbol_profile(
        {"cb_price": 125.0, "double_low": 120.0, "redeem_days": 1, "vol_ann": 24.0},
        {"mdd_180d_pct": 10.0},
        "cb",
        "123100",
    )
    assert cb_guard_price["cb_tier"] == "high_price_guard"

    cb_guard_redeem = juejin_funnel.build_symbol_profile(
        {"cb_price": 112.0, "double_low": 118.0, "redeem_days": 5, "vol_ann": 20.0},
        {"mdd_180d_pct": 7.0},
        "cb",
        "123101",
    )
    assert cb_guard_redeem["cb_tier"] == "high_price_guard"

    cb_balanced = juejin_funnel.build_symbol_profile(
        {"cb_price": 117.5, "double_low": 130.0, "redeem_days": 2, "vol_ann": 20.0},
        {"mdd_180d_pct": 8.0},
        "cb",
        "123102",
    )
    assert cb_balanced["cb_tier"] == "balanced"


def test_build_weekly_batch_attaches_symbol_profile(tmp_path, monkeypatch) -> None:
    repos = _seed_repos(tmp_path)
    monkeypatch.setattr(juejin_funnel.bt5m_data, "load_bars", lambda code, freq: [])

    batch = juejin_funnel.build_weekly_batch(
        repos,
        assets=("stock", "etf"),
        top_n=5,
        promote_k=2,
        coarse_days=60,
        ensure_5m=False,
        batch_id="2026-W55",
    )
    assert len(batch["candidates"]) == 2
    by_code = {c["code"]: c for c in batch["candidates"]}
    for code in ("002541", "510300"):
        prof = by_code[code]["profile"]
        assert prof["vol_regime"] in ("high_vol", "mid_vol", "low_vol")
        assert prof["structure_regime"] in ("strong_mean_revert", "trend_drift", "range_bound")
        assert prof["t0_capable"] is False
        assert prof["cb_tier"] is None
        assert isinstance(prof["traits"], list) and len(prof["traits"]) >= 3
        assert prof["mdd_180d_pct"] == by_code[code]["mdd_180d_pct"]

