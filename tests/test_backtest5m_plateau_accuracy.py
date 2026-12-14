"""参数高原与参数搜索专项准确性、无损剪枝与缓存回归测试。

覆盖：
1. ``LOWER_IS_BETTER``（``max_drawdown_pct``）在 optimizer / run_optimize / run_plateau 与
   ``metrics.aggregate_metrics``（worst 取 max）的方向一致性；
2. ``sampler="auto"`` 阈值切换（<=1000 自动穷举 ``grid``，>1000 自动切 ``tpe``）；
3. TPE 参数高原全窗口去偏补测（所有参与锁定的候选均具备完整 ``fold_count``）；
4. ``single_lot=True`` 缺省 ``max_positions`` 在路由层与单次回测 100% 口径一致；
5. 无损剪枝（止损等价 + 网格签名去重）与禁用去重基线 100% 比特级等价；
6. 有界进程内 LRU 结果缓存命中与 DB 写入新数据后的水位自动失效；
7. BaoStock 单次登录批量拉取 ``ensure_symbol`` 回归。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import (  # noqa: E402
    daily_series,
    default_bundle,
    intraday_series,
    write_cache,
)

from finhub.backtest5m import data, grid, metrics, optimizer, router, service  # noqa: E402


@pytest.fixture(autouse=True)
def _clean_cache():
    service.clear_result_cache()
    yield
    service.clear_result_cache()


def test_metrics_aggregate_worst_respects_lower_is_better():
    """最大回撤的 worst 应取最大值而非最小值，收益类的 worst 仍取最小值。"""
    agg = metrics.aggregate_metrics(
        [
            {"max_drawdown_pct": 1.5, "total_annual_pct": 12.0},
            {"max_drawdown_pct": 8.2, "total_annual_pct": -3.0},
            {"max_drawdown_pct": 4.0, "total_annual_pct": 5.0},
        ]
    )
    assert agg["max_drawdown_pct"]["worst"] == pytest.approx(8.2)
    assert agg["total_annual_pct"]["worst"] == pytest.approx(-3.0)
    assert metrics.is_lower_better("max_drawdown_pct") is True
    assert metrics.is_lower_better("total_annual_pct") is False


def test_optimizer_minimize_finds_smallest_value():
    """optimizer.search(direction='minimize') 应返回最小值而非最大值。"""
    space = {"k": [0.5, 0.7, 0.9, 1.1, 1.3], "stop_loss": [0.0, 3.0, 5.0]}

    def drawdown_fn(params: dict) -> float:
        # 最小回撤 1.0 落在 k=0.9, stop_loss=3.0
        return 1.0 + abs(params["k"] - 0.9) * 10.0 + abs(params["stop_loss"] - 3.0)

    res_tpe = optimizer.search(
        drawdown_fn, space, n_trials=20, seed=42, sampler="tpe", direction="minimize"
    )
    res_grid = optimizer.search(
        drawdown_fn, space, n_trials=20, seed=42, sampler="grid", direction="minimize"
    )

    assert res_grid["best"]["params"] == {"k": 0.9, "stop_loss": 3.0}
    assert res_grid["best"]["value"] == pytest.approx(1.0)
    assert res_tpe["best"]["value"] <= 2.5
    assert res_tpe["best"]["value"] >= 1.0


def test_optimize_and_plateau_minimize_max_drawdown_pct(tmp_path):
    """选择 max_drawdown_pct 作为主指标时，optimize 与 plateau 必须最小化回撤而非最大化。"""
    db, _daily, _bars = default_bundle(tmp_path / "mdd.sqlite3")
    opt = service.run_optimize(
        "600000",
        {
            "k_start": 0.5,
            "k_end": 1.3,
            "k_step": 0.2,
            "stop_losses": [0.0, 3.0, 8.0],
            "in_sample_ratio": 0.7,
            "min_oos_days": 10,
            "primary_metric": "max_drawdown_pct",
            "sampler": "tpe",
            "n_trials": 15,
            "seed": 42,
            "compare_grid": True,
        },
        path=str(db),
    )
    baseline = opt["baseline_grid"]
    assert baseline is not None and baseline["best"] is not None
    # top 应按回撤升序排列（最小回撤在前）
    top_vals = [float(t["value"]) for t in opt["top"]]
    assert top_vals == sorted(top_vals)
    # 穷举最优回撤必须 <= 所有 trial 中的最大回撤，且 <= 样本内最优值
    all_vals = [
        float(t["value"])
        for t in opt["trials"]
        if t["state"] == "complete" and t["value"] is not None
    ]
    assert baseline["best"]["value"] <= min(all_vals) + 1e-9

    plat = service.run_plateau(
        "600000",
        {
            "k_start": 0.6,
            "k_end": 1.2,
            "k_step": 0.2,
            "stop_losses": [0.0, 3.0],
            "window_days": 20,
            "in_sample_ratio": 0.7,
            "final_blind_days": 5,
            "min_oos_days": 6,
            "primary_metric": "max_drawdown_pct",
            "sampler": "tpe",
            "n_trials": 8,
            "seed": 7,
        },
        path=str(db),
    )
    oos_mdds = [fold["oos_metrics"]["max_drawdown_pct"] for fold in plat["folds"]]
    assert plat["summary"]["oos_primary_worst"] == pytest.approx(max(oos_mdds))


def test_plateau_auto_sampler_switches_at_threshold(tmp_path):
    """sampler='auto'：<=1000 组合自动走完整穷举 grid，>1000 组合自动切 TPE。"""
    assert service.AUTO_GRID_MAX_POINTS == 1000
    small_cfg = service.resolve_plateau_params(
        {"k_start": 0.5, "k_end": 5.0, "k_step": 0.1, "stop_losses": [0, 3, 5, 8, 15]}
    )
    assert small_cfg["sampler"] == "auto"
    assert len(small_cfg["k_values"]) * len(small_cfg["stop_losses"]) == 230
    assert small_cfg["effective_sampler"] == "grid"

    large_cfg = service.resolve_plateau_params(
        {
            "k_start": 0.5,
            "k_end": 2.5,
            "k_step": 0.02,
            "stop_losses": [0, 1, 2, 3, 4, 5, 6, 7, 8, 10, 15],
        }
    )
    assert large_cfg["sampler"] == "auto"
    assert len(large_cfg["k_values"]) * len(large_cfg["stop_losses"]) > 1000
    assert large_cfg["effective_sampler"] == "tpe"

    db, _daily, _bars = default_bundle(tmp_path / "auto.sqlite3")
    res = service.run_plateau(
        "600000",
        {
            "k_start": 0.6,
            "k_end": 1.0,
            "k_step": 0.2,
            "stop_losses": [0, 3],
            "window_days": 20,
            "in_sample_ratio": 0.7,
            "final_blind_days": 5,
            "min_oos_days": 6,
            "sampler": "auto",
        },
        path=str(db),
    )
    assert res["summary"]["requested_sampler"] == "auto"
    assert res["summary"]["effective_sampler"] == "grid"
    assert res["summary"]["sampler"] == "grid"
    assert len(res["cells"]) == 6
    assert res["locked"]["grid_config"] is not None
    assert res["locked"]["grid_config"]["levels"]


def test_tpe_plateau_backfills_locked_candidates_to_full_fold_count(tmp_path):
    """TPE 参数高原对所有参与锁定的候选在缺失窗口补测，锁定组合必须覆盖全部窗口。"""
    db, _daily, _bars = default_bundle(tmp_path / "tpe_backfill.sqlite3")
    res = service.run_plateau(
        "600000",
        {
            "k_start": 0.5,
            "k_end": 1.5,
            "k_step": 0.1,
            "stop_losses": [0.0, 3.0, 5.0, 8.0],
            "window_days": 20,
            "in_sample_ratio": 0.7,
            "final_blind_days": 5,
            "min_oos_days": 6,
            "sampler": "tpe",
            "n_trials": 6,
            "startup_trials": 3,
            "seed": 42,
        },
        path=str(db),
    )
    n_folds = len(res["folds"])
    assert n_folds >= 2
    locked_k = res["locked"]["k"]
    locked_stop = res["locked"]["stop_loss"]
    locked_cell = next(
        c for c in res["cells"] if c["k"] == locked_k and c["stop_loss"] == locked_stop
    )
    assert locked_cell["fold_count"] == n_folds, "锁定参数必须经过全部滚动窗口考核"


def test_tpe_plateau_heatmap_cells_match_grid_bit_for_bit(tmp_path):
    """TPE 采样到的所有热力图格子都应补齐完整窗口，与穷举同一格子的指标与 plateau_score 完全一致。"""
    daily = daily_series(190)
    bars_5m = intraday_series(daily[90:])
    db = write_cache(tmp_path / "tpe_grid_parity.sqlite3", daily_bars=daily, bars_5m=bars_5m)
    common = {
        "k_start": 0.5,
        "k_end": 2.5,
        "k_step": 0.2,
        "stop_losses": [0.0, 3.0, 5.0, 8.0],
        "window_days": 24,
        "in_sample_ratio": 0.7,
        "final_blind_days": 5,
        "min_oos_days": 6,
        "n_trials": 10,
        "startup_trials": 4,
        "seed": 42,
    }
    grid_res = service.run_plateau("600000", {**common, "sampler": "grid"}, path=str(db), use_cache=False)
    tpe_res = service.run_plateau("600000", {**common, "sampler": "tpe"}, path=str(db), use_cache=False)

    n_folds = len(tpe_res["folds"])
    assert n_folds >= 4
    assert len(tpe_res["cells"]) < len(grid_res["cells"])

    grid_map = {(c["k"], c["stop_loss"]): c for c in grid_res["cells"]}
    for tpe_cell in tpe_res["cells"]:
        assert tpe_cell["fold_count"] == n_folds
        grid_cell = grid_map[(tpe_cell["k"], tpe_cell["stop_loss"])]
        assert tpe_cell["plateau_score"] == grid_cell["plateau_score"]
        assert tpe_cell["metrics"] == grid_cell["metrics"]
        assert tpe_cell["gap_pct"] == grid_cell["gap_pct"]
        assert tpe_cell["gap_capped"] == grid_cell["gap_capped"]


def test_configurable_max_gap_pct_unlocks_wide_grids_across_pipeline(tmp_path, monkeypatch):
    """max_gap_pct 可调：默认 8% 封顶高波动大 k 格距；设为 0（不限）或更大值时真正放开格距。"""
    base_daily = daily_series(190, base=20.0, amplitude=0.5)
    # 构造 ATR% ~ 4.0% 的高波动日线序列
    high_vol_daily = [
        {**b, "high": b["close"] * 1.022, "low": b["close"] * 0.978}
        for b in base_daily
    ]
    bars_5m = intraday_series(high_vol_daily[90:])
    db = write_cache(
        tmp_path / "max_gap.sqlite3", daily_bars=high_vol_daily, bars_5m=bars_5m
    )

    # 1) build_grid 直接验证
    ctx = grid.precompute_context(high_vol_daily[:90])
    assert ctx["atr_pct"] > 3.5
    g_default = grid.build_grid(high_vol_daily[:90], capital=100_000.0, k=4.0, _context=ctx)
    assert g_default["gap_pct"] == pytest.approx(8.0)
    assert g_default["max_gap_pct"] == pytest.approx(8.0)
    assert g_default["gap_capped"] is True

    g_wide = grid.build_grid(
        high_vol_daily[:90], capital=100_000.0, k=4.0, max_gap_pct=20.0, _context=ctx
    )
    assert g_wide["gap_pct"] == pytest.approx(ctx["atr_pct"] * 4.0)
    assert g_wide["max_gap_pct"] == pytest.approx(20.0)
    assert g_wide["gap_capped"] is False

    g_unlim = grid.build_grid(
        high_vol_daily[:90], capital=100_000.0, k=5.0, max_gap_pct=0.0, _context=ctx
    )
    assert g_unlim["gap_pct"] == pytest.approx(ctx["atr_pct"] * 5.0)
    assert g_unlim["max_gap_pct"] == pytest.approx(0.0)
    assert g_unlim["gap_capped"] is False

    # 2) run_single 与 run_plateau 全链路透传
    s_default = service.run_single("600000", {"k": 4.0}, path=str(db))
    s_unlim = service.run_single("600000", {"k": 4.0, "max_gap_pct": 0}, path=str(db))
    assert s_default["config"]["gap_capped"] is True
    assert s_default["config"]["gap_pct"] == pytest.approx(8.0)
    assert s_unlim["config"]["gap_capped"] is False
    assert s_unlim["config"]["gap_pct"] > 12.0

    p_common = {
        "k_start": 1.5,
        "k_end": 4.5,
        "k_step": 0.5,
        "stop_losses": [0.0, 5.0],
        "window_days": 24,
        "in_sample_ratio": 0.7,
        "final_blind_days": 5,
        "min_oos_days": 6,
    }
    p_def = service.run_plateau("600000", p_common, path=str(db), use_cache=False)
    p_unlim = service.run_plateau(
        "600000", {**p_common, "max_gap_pct": 0.0}, path=str(db), use_cache=False
    )
    assert p_def["summary"]["max_gap_pct"] == pytest.approx(8.0)
    assert p_def["summary"]["gap_capped_k_count"] >= 4
    assert p_unlim["summary"]["max_gap_pct"] == pytest.approx(0.0)
    assert p_unlim["summary"]["gap_capped_k_count"] == 0
    assert len({c["gap_pct"] for c in p_unlim["cells"]}) == len(p_unlim["k_values"])

    # 3) 校验边界与路由层透传
    with pytest.raises(service.BacktestError):
        service.resolve_run_params({"max_gap_pct": -1.0})
    with pytest.raises(service.BacktestError):
        service.resolve_plateau_params({"max_gap_pct": 120.0})

    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    client = TestClient(app)
    r = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "k": 4.0, "max_gap_pct": 0},
    )
    assert r.status_code == 200
    assert r.json()["data"]["config"]["max_gap_pct"] == 0.0
    assert r.json()["data"]["config"]["gap_capped"] is False


def test_series_cache_reuses_packed_bars_and_invalidates_on_db_update(tmp_path, monkeypatch):
    """不同参数调同一标的复用水位门控的打包行情缓存，DB 新增数据后自动失效。"""
    daily = daily_series(160)
    bars_5m = intraday_series(daily[100:])
    db = write_cache(tmp_path / "series_lru.sqlite3", daily_bars=daily, bars_5m=bars_5m)
    # 先确保至少 2000 根 5m bar 才能进入 _can_fast_plateau 快路径
    base_params = {
        "k_start": 0.6,
        "k_end": 1.0,
        "k_step": 0.2,
        "stop_losses": [0, 3],
        "window_days": 20,
        "in_sample_ratio": 0.7,
        "final_blind_days": 5,
        "min_oos_days": 6,
    }
    real_bundle = data.load_plateau_raw_bundle
    bundle_calls = {"n": 0}

    def spy_bundle(*args, **kwargs):
        bundle_calls["n"] += 1
        return real_bundle(*args, **kwargs)

    monkeypatch.setattr(data, "load_plateau_raw_bundle", spy_bundle)
    service.clear_result_cache()
    service.run_plateau("600000", base_params, path=str(db), use_cache=True)
    assert bundle_calls["n"] == 1

    # 修改 max_gap_pct 未命中结果缓存，但同一标的应命中 _SERIES_CACHE（不再打开 DB 读取行情）
    service.run_plateau(
        "600000", {**base_params, "max_gap_pct": 15.0}, path=str(db), use_cache=True
    )
    assert bundle_calls["n"] == 1

    # DB 写入新数据导致水位变化，必须自动失效并重新读取一次
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("sh.600000", "d", "2", "2024-06-10", "2024-06-10", 10.0, 10.2, 9.9, 10.1, 1e6, 1e7),
        )
    service.run_plateau(
        "600000", {**base_params, "max_gap_pct": 20.0}, path=str(db), use_cache=True
    )
    assert bundle_calls["n"] == 2


def test_single_lot_router_defaults_match_between_run_and_plateau(tmp_path, monkeypatch):
    """路由层 single_lot=True 省略 max_positions 时，/run 与 /plateau 均解析为 max_positions=0。"""
    db, _daily, _bars = default_bundle(tmp_path / "single_lot.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    client = TestClient(app)

    run_res = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "capital": 0, "single_lot": True, "auto_base_position": True, "k": 0.8},
    )
    assert run_res.status_code == 200
    assert run_res.json()["data"]["config"]["max_positions"] == 0

    plat_res = client.post(
        "/api/v1/backtest5m/plateau",
        json={
            "code": "600000",
            "capital": 0,
            "single_lot": True,
            "auto_base_position": True,
            "k_start": 0.6,
            "k_end": 1.0,
            "k_step": 0.2,
            "stop_losses": [0, 3],
            "window_days": 20,
            "in_sample_ratio": 0.7,
            "final_blind_days": 5,
            "min_oos_days": 6,
        },
    )
    assert plat_res.status_code == 200
    assert plat_res.json()["data"]["config"]["max_positions"] == 0


def test_lossless_dedup_matches_unpruned_grid_bit_for_bit(tmp_path, monkeypatch):
    """止损等价剪枝 + 网格签名去重的结果必须与逐一执行回测 100% 比特级一致。"""
    db, _daily, _bars = default_bundle(tmp_path / "dedup.sqlite3")
    params = {
        "k_start": 0.5,
        "k_end": 1.3,
        "k_step": 0.1,
        "stop_losses": [0.0, 3.0, 5.0, 8.0],
        "window_days": 20,
        "in_sample_ratio": 0.7,
        "final_blind_days": 5,
        "min_oos_days": 6,
        "sampler": "grid",
    }
    pruned = service.run_plateau("600000", params, path=str(db), use_cache=False)
    assert pruned["summary"]["dedup_saved_backtests"] > 0

    # 禁用去重（令每个键都唯一）作为真值对照
    counter = {"n": 0}

    def unique_sig(_grid):
        counter["n"] += 1
        return (counter["n"],)

    monkeypatch.setattr(service, "_grid_signature", unique_sig)
    unpruned = service.run_plateau("600000", params, path=str(db), use_cache=False)
    assert unpruned["summary"]["dedup_saved_backtests"] == 0

    assert pruned["locked"]["k"] == unpruned["locked"]["k"]
    assert pruned["locked"]["stop_loss"] == unpruned["locked"]["stop_loss"]
    assert pruned["locked"]["plateau_score"] == unpruned["locked"]["plateau_score"]
    assert pruned["cells"] == unpruned["cells"]
    assert pruned["folds"] == unpruned["folds"]


def test_result_lru_cache_hits_and_invalidates_on_db_update(tmp_path, monkeypatch):
    """进程内结果缓存命中时零回测执行，SQLite 新增 bar 后水位变化自动失效。"""
    daily = daily_series(160)
    bars_5m = intraday_series(daily[100:])
    db = write_cache(tmp_path / "lru.sqlite3", daily_bars=daily, bars_5m=bars_5m)
    params = {
        "k_start": 0.6,
        "k_end": 1.0,
        "k_step": 0.2,
        "stop_losses": [0, 3],
        "window_days": 20,
        "in_sample_ratio": 0.7,
        "final_blind_days": 5,
        "min_oos_days": 6,
        "sampler": "grid",
    }

    first = service.run_plateau("600000", params, path=str(db))
    assert first["summary"]["cache_hit"] is False

    # 第二次调用应直接命中缓存，绝不调用 engine.run_backtest
    real_run = service.engine.run_backtest
    calls = {"n": 0}

    def spy_run(*args, **kwargs):
        calls["n"] += 1
        return real_run(*args, **kwargs)

    monkeypatch.setattr(service.engine, "run_backtest", spy_run)
    second = service.run_plateau("600000", params, path=str(db))
    assert second["summary"]["cache_hit"] is True
    assert calls["n"] == 0

    # 往 SQLite 写入 1 根位于原末日之后的新日线，水位变化 → 缓存必须自动失效并重新计算
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO bars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("sh.600000", "d", "2", "2024-06-10", "2024-06-10", 10.0, 10.2, 9.9, 10.1, 1e6, 1e7),
        )
    third = service.run_plateau("600000", params, path=str(db))
    assert third["summary"]["cache_hit"] is False
    assert calls["n"] > 0


def test_intraday_repository_ensure_symbol_batches_single_session(tmp_path):
    """ensure_symbol 遇到 BaoStockProvider 时应合并为一次 get_bars_multi 批量拉取 5m + d。"""
    from finhub.sources.intraday import (
        BaoStockProvider,
        IntradayRepository,
        SQLiteIntradayCache,
    )

    class BatchBaoStockProvider(BaoStockProvider):
        def __init__(self) -> None:
            super().__init__()
            self.multi_calls = 0
            self.single_calls = 0

        def get_bars(self, code, frequency, start_date, end_date):
            self.single_calls += 1
            return []

        def get_bars_multi(self, code, queries):
            self.multi_calls += 1
            out = {}
            for freq, start_date, end_date in queries:
                ts = f"{end_date} 15:00:00" if freq == "5" else end_date
                out[(freq, start_date, end_date)] = [
                    {
                        "timestamp": ts,
                        "trading_day": end_date,
                        "open": 10.0,
                        "high": 10.2,
                        "low": 9.9,
                        "close": 10.1,
                        "volume": 1000.0,
                        "amount": 10100.0,
                    }
                ]
            return out

    provider = BatchBaoStockProvider()
    repo = IntradayRepository(
        cache=SQLiteIntradayCache(tmp_path / "batch.sqlite3"),
        providers=[provider],
    )
    bars_5m, bars_daily = repo.ensure_symbol(
        "600000",
        start_5m="2025-01-02",
        start_daily="2024-09-01",
        end_date="2025-01-10",
    )
    assert provider.multi_calls == 1
    assert provider.single_calls == 0
    assert len(bars_5m) == 1
    assert len(bars_daily) == 1
