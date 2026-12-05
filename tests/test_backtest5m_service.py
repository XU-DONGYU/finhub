from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import (  # noqa: E402
    daily_series,
    day_text,
    default_bundle,
    intraday_series,
    write_cache,
)

from finhub.backtest5m import data, service  # noqa: E402

SMALL_PLATEAU = {
    "capital": 100_000.0,
    "k_start": 0.6,
    "k_end": 1.0,
    "k_step": 0.2,
    "stop_losses": [0.0, 3.0],
    "window_days": 20,
    "in_sample_ratio": 0.7,
    "final_blind_days": 5,
    "min_oos_days": 6,
}


def _use(monkeypatch, path):
    monkeypatch.setenv(data.ENV_CACHE, str(path))


def _capture_rule_kwargs(monkeypatch):
    """记录 service → 网格/引擎的规则参数，用于验证跨阶段透传。"""
    grid_calls: list[dict] = []
    engine_calls: list[dict] = []
    real_build = service._build_grid_for
    real_run = service.engine.run_backtest

    def build(*args, **kwargs):
        grid_calls.append(dict(kwargs))
        return real_build(*args, **kwargs)

    def run(*args, **kwargs):
        engine_calls.append(dict(kwargs))
        return real_run(*args, **kwargs)

    monkeypatch.setattr(service, "_build_grid_for", build)
    monkeypatch.setattr(service.engine, "run_backtest", run)
    return grid_calls, engine_calls


def test_run_single_output_shape(tmp_path, monkeypatch):
    db, daily, bars_5m = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    result = service.run_single("600000", {"capital": 100_000, "k": 0.7})

    assert set(result) == {"context", "config", "resolved", "summary", "equity", "trades"}
    context = result["context"]
    assert context["code"] == "sh.600000"
    assert context["start"] == "2024-04-01"
    assert context["end"] == "2024-05-30"
    assert context["bars_5m"] == len(bars_5m) == 60 * 48
    assert context["trading_days"] == 60
    assert context["daily_context_bars"] == 90
    assert context["daily_context_end"] < context["start"]
    assert context["lookahead_free"] is True
    assert context["atr_pct"] > 0

    config = result["config"]
    assert config["shares_per_grid"] > 0
    assert config["grid_lower"] < config["grid_upper"]
    assert config["levels_count"] >= 2
    assert config["lookahead_free"] is True

    summary = result["summary"]
    for key in (
        "total_return_pct", "total_annual_pct", "max_drawdown_pct", "sharpe",
        "calmar", "win_rate_pct", "trade_count", "total_fees", "stop_count",
        "net_profit", "buy_count", "sell_count", "end_holding_qty", "exposure_pct",
    ):
        assert key in summary
    assert summary["trade_count"] >= 1
    assert summary["buy_count"] >= 1
    assert summary["annual_pct"] == pytest.approx(summary["total_annual_pct"])
    assert summary["annual_return_pct"] == pytest.approx(summary["total_annual_pct"])
    assert summary["stop_loss_count"] == summary["stop_count"]

    assert len(result["equity"]) == context["trading_days"]
    assert result["equity"][0]["trading_day"] == context["start"]
    assert result["equity"][-1]["trading_day"] == context["end"]
    assert "close" in result["equity"][0]
    assert result["trades"]
    first_trade = result["trades"][0]
    for key in ("timestamp", "datetime", "date", "time", "side", "price", "shares", "amount", "fee"):
        assert key in first_trade
    sells = [trade for trade in result["trades"] if trade["side"] == "sell"]
    if sells:
        assert "pnl_pct" in sells[0]
    assert {trade["side"] for trade in result["trades"]} <= {"buy", "sell"}


def test_run_single_rejects_short_history(tmp_path, monkeypatch):
    short_daily = daily_series(100)
    short_bars = intraday_series(short_daily[:6])
    db = write_cache(tmp_path / "short.sqlite3", daily_bars=short_daily, bars_5m=short_bars)
    _use(monkeypatch, db)
    with pytest.raises(service.InsufficientDataError) as excinfo:
        service.run_single("600000", {})
    message = str(excinfo.value)
    assert "288 根" in message
    assert "2000 根" in message


def test_run_single_requires_prior_daily(tmp_path, monkeypatch):
    window_daily = daily_series(60)
    bars = intraday_series(window_daily, code="sh.600000")
    db = write_cache(tmp_path / "nodaily.sqlite3", daily_bars=window_daily, bars_5m=bars)
    _use(monkeypatch, db)
    with pytest.raises(service.InsufficientDataError, match="之前的日线仅 0 根"):
        service.run_single(
            "600000",
            {"start": window_daily[0]["trading_day"], "end": window_daily[-1]["trading_day"]},
        )


def test_run_single_ignores_future_daily_bars(tmp_path, monkeypatch):
    """把测试窗及之后的日线改成极端值，回测结果必须完全不变。"""
    daily = daily_series(160)
    window_start = 90
    bars_5m = intraday_series(daily[window_start: window_start + 60])
    normal_db = write_cache(
        tmp_path / "normal.sqlite3", daily_bars=daily, bars_5m=bars_5m
    )
    poisoned_daily = [dict(item) for item in daily]
    for index in range(window_start, 160):
        item = poisoned_daily[index]
        item["open"] = item["close"] * 0.5
        item["high"] = item["close"] * 50.0
        item["low"] = item["close"] * 0.02
    poisoned_db = write_cache(
        tmp_path / "poisoned.sqlite3",
        daily_bars=poisoned_daily,
        bars_5m=bars_5m,
    )

    params = {
        "capital": 100_000,
        "k": 0.7,
        "start": day_text(window_start),
        "end": day_text(window_start + 59),
    }
    _use(monkeypatch, normal_db)
    normal = service.run_single("600000", params)
    _use(monkeypatch, poisoned_db)
    poisoned = service.run_single("600000", params)

    assert normal["context"]["daily_context_end"] == daily[window_start - 1]["trading_day"]
    assert normal["config"] == poisoned["config"]
    assert normal["summary"] == poisoned["summary"]
    assert normal["equity"] == poisoned["equity"]
    assert normal["trades"] == poisoned["trades"]


@pytest.mark.parametrize(
    ("params", "match"),
    [
        ({"capital": 0}, "capital"),
        ({"k": 0}, "k"),
        ({"start": "2024/01/01"}, "YYYY-MM-DD"),
        ({"start": "2024-06-01", "end": "2024-05-01"}, "不能晚于"),
        ({"fee": -1}, "fee"),
    ],
)
def test_run_single_rejects_bad_params(tmp_path, monkeypatch, params, match):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    with pytest.raises(service.BacktestError, match=match):
        service.run_single("600000", params)


# ---------------------------------------------------------------------------
# 参数高原
# ---------------------------------------------------------------------------

def test_plateau_structure_and_no_lookahead_windows(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    result = service.run_plateau("600000", SMALL_PLATEAU)

    assert result["k_values"] == [0.6, 0.8, 1.0]
    assert result["stop_losses"] == [0.0, 3.0]
    assert result["in_sample_days"] == 14
    assert result["oos_days"] == 6

    folds = result["folds"]
    assert len(folds) == 6
    for fold in folds:
        assert fold["in_sample_end"] < fold["oos_start"]
        assert fold["oos_days"] == 6
        assert fold["daily_context_end"] < fold["in_sample_start"]
        assert fold["oos_daily_context_end"] < fold["oos_start"]
        assert fold["lookahead_free"] is True
        assert fold["selected_k"] in result["k_values"]
        assert fold["selected_stop_loss"] in result["stop_losses"]
        for key in ("realized_annual_pct", "max_drawdown_pct", "sharpe", "trade_count"):
            assert key in fold["in_sample_metrics"]
            assert key in fold["oos_metrics"]

    for previous, current in zip(folds, folds[1:]):
        assert previous["oos_end"] < current["oos_start"]

    cells = result["cells"]
    assert len(cells) == len(result["k_values"]) * len(result["stop_losses"])
    for cell in cells:
        assert cell["k"] in result["k_values"]
        assert cell["stop_loss"] in result["stop_losses"]
        assert cell["fold_count"] == len(folds)
        assert isinstance(cell["plateau_score"], float)
        for metric in ("realized_annual_pct", "max_drawdown_pct", "trade_count"):
            stat = cell["metrics"][metric]
            assert {"mean", "stdev", "worst", "count"} <= set(stat)
            assert stat["count"] >= 1

    stability = result["parameter_stability"]
    assert len(stability["k_values"]) == len(folds)
    assert len(stability["stop_losses"]) == len(folds)
    assert stability["change_count"] >= 0

    locked = result["locked"]
    assert locked["k"] in result["k_values"]
    assert locked["stop_loss"] in result["stop_losses"]
    assert isinstance(locked["plateau_score"], float)
    assert "realized_annual_pct" in locked["metrics"]
    assert locked["blind"] is not None
    blind = locked["blind"]
    assert blind["days"] == 5
    assert blind["start"] > folds[-1]["oos_end"]
    assert blind["daily_context_end"] < blind["start"]
    assert "metrics" in blind

    summary = result["summary"]
    assert summary["fold_count"] == len(folds)
    assert summary["oos_coverage_days"] == 6 * len(folds)
    assert summary["primary_metric"] == "total_return_pct"
    assert summary["window_days"] == 20
    assert summary["in_sample_days"] == 14
    assert summary["oos_days"] == 6
    assert summary["final_blind_days"] == 5
    assert summary["lookahead_free"] is True

    snapshot = result["data_snapshot"]
    for key in (
        "source", "code", "start", "end", "bars_5m", "trading_days",
        "bars_daily", "adjustflag_5m", "adjustflag_daily", "daily_context_rule",
        "atr_lookahead_free", "blind_reserved_days", "generated_at",
    ):
        assert key in snapshot
    assert snapshot["bars_5m"] == 60 * 48
    assert snapshot["trading_days"] == 60
    assert snapshot["atr_lookahead_free"] is True


@pytest.mark.parametrize("sampler", ["grid", "tpe"])
def test_plateau_propagates_cb_lot_size_and_t_plus(tmp_path, monkeypatch, sampler):
    """可转债在样本内、样本外与盲测都按 10 张/手、T+0 建格与撮合。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sh.113050")
    _use(monkeypatch, db)
    grid_calls, engine_calls = _capture_rule_kwargs(monkeypatch)
    result = service.run_plateau(
        "sh.113050",
        {
            **SMALL_PLATEAU,
            "sampler": sampler,
            "n_trials": 4,
            "startup_trials": 2,
            "seed": 7,
        },
    )

    assert result["folds"]
    assert result["locked"]["blind"] is not None
    assert grid_calls
    assert all(call.get("lot_size") == 10 for call in grid_calls), grid_calls
    assert engine_calls
    assert all(call.get("t_plus") == 0 for call in engine_calls), engine_calls
    # 样本内扫描、样本外验证、最终盲测都经过同一套交易规则。
    assert len(engine_calls) >= 3


@pytest.mark.parametrize("sampler", ["grid", "tpe"])
def test_plateau_grid_and_tpe_respect_auto_base_position(
    tmp_path, monkeypatch, sampler
):
    """同一标的与参数下，grid/tpe 的样本内、样本外、盲测都使用同一自动底仓口径。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    _grid_calls, engine_calls = _capture_rule_kwargs(monkeypatch)
    result = service.run_plateau(
        "sh.600000",
        {
            **SMALL_PLATEAU,
            "sampler": sampler,
            "auto_base_position": True,
            "n_trials": 4,
            "startup_trials": 2,
            "seed": 7,
        },
    )

    assert result["folds"]
    assert result["locked"]["blind"] is not None
    assert engine_calls
    assert {call.get("auto_base_from_price") for call in engine_calls} == {True}


def test_optimize_propagates_cb_lot_size_and_t_plus(tmp_path, monkeypatch):
    """寻优样本内 metrics_for 与样本外阶段必须使用同一套可转债撮合规则。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sh.113050")
    _use(monkeypatch, db)
    grid_calls, engine_calls = _capture_rule_kwargs(monkeypatch)
    result = service.run_optimize(
        "sh.113050",
        {**SMALL_PLATEAU, "sampler": "grid"},
    )

    assert "in_sample_metrics" in result["best"]
    assert "oos_metrics" in result["best"]
    assert grid_calls
    assert all(call.get("lot_size") == 10 for call in grid_calls), grid_calls
    assert engine_calls
    assert all(call.get("t_plus") == 0 for call in engine_calls), engine_calls
    assert len(engine_calls) >= 2


def test_plateau_rejects_short_history(tmp_path, monkeypatch):
    short_daily = daily_series(100)
    short_bars = intraday_series(short_daily[:6])
    db = write_cache(tmp_path / "short.sqlite3", daily_bars=short_daily, bars_5m=short_bars)
    _use(monkeypatch, db)
    with pytest.raises(service.InsufficientDataError, match="2000 根"):
        service.run_plateau("600000", SMALL_PLATEAU)


def test_plateau_rejects_insufficient_oos_coverage(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    params = {**SMALL_PLATEAU, "min_oos_days": 1000}
    with pytest.raises(service.InsufficientDataError, match="样本外覆盖不足"):
        service.run_plateau("600000", params)


def test_plateau_rejects_invalid_primary_metric(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    with pytest.raises(service.BacktestError, match="primary_metric"):
        service.run_plateau("600000", {**SMALL_PLATEAU, "primary_metric": "nope"})


@pytest.mark.parametrize(
    ("raw_metric", "expected"),
    [
        ("annual_pct", "total_annual_pct"),
        ("total_return_pct", "total_return_pct"),
        ("sharpe", "sharpe"),
    ],
)
def test_plateau_accepts_ui_primary_metrics(tmp_path, monkeypatch, raw_metric, expected):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    result = service.run_plateau(
        "600000", {**SMALL_PLATEAU, "primary_metric": raw_metric}
    )
    assert result["summary"]["primary_metric"] == expected
    assert expected in result["cells"][0]["metrics"]
    assert expected in result["locked"]["metrics"]
    assert result["locked"]["plateau_score"] is not None

def test_plateau_tpe_mode_is_sparse_and_speeds_up(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    params = {
        **SMALL_PLATEAU,
        "sampler": "tpe",
        "n_trials": 4,
        "seed": 7,
        "startup_trials": 2,
    }
    result = service.run_plateau("600000", params)
    summary = result["summary"]
    assert summary["sampler"] == "tpe"
    assert summary["cells_total"] == 6
    assert summary["cells_evaluated"] == len(result["cells"])
    assert len(result["cells"]) <= 6
    assert summary["trials_evaluated"] > 0
    assert summary["speedup_vs_grid"] is not None
    assert all(
        fold["search"]["strategy"] in {"tpe", "grid"} for fold in result["folds"]
    )
    assert result["locked"]["selection"] == "tpe_fold_selection"
    assert result["locked"]["blind"] is not None
    assert all(
        cell["fold_count"] > 0 and cell["sampled"] is True
        for cell in result["cells"]
    )

def test_default_params_price_limit_is_auto_and_plateau_sampler():
    run_cfg = service.resolve_run_params({})
    assert run_cfg["price_limit_pct"] is None
    plateau_cfg = service.resolve_plateau_params({})
    assert plateau_cfg["price_limit_pct"] is None
    assert plateau_cfg["sampler"] == "tpe"


@pytest.mark.parametrize(
    "code,expected",
    [
        ("sh.600000", 9.9),
        ("sz.000001", 9.9),
        ("sh.510300", 9.9),
        ("sz.300001", 19.9),
        ("sh.688001", 19.9),
        ("sh.588000", 19.9),
        ("sh.113050", 19.9),
        ("sh.118061", 19.9),
    ],
)
def test_run_single_auto_price_limit_by_instrument(tmp_path, monkeypatch, code, expected):
    """未指定 price_limit_pct 时按标的板块自动使用 default_limit_pct。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code=code)
    _use(monkeypatch, db)
    result = service.run_single(code)
    assert result["context"]["price_limit_pct"] == expected
    assert result["config"]["price_limit_pct"] == expected


@pytest.mark.parametrize(
    "code,expected",
    [
        ("sh.600000", 9.9),
        ("sz.000001", 9.9),
        ("sh.510300", 9.9),
        ("sz.300001", 19.9),
        ("sh.688001", 19.9),
        ("sh.588000", 19.9),
        ("sh.113050", 19.9),
        ("sh.118061", 19.9),
        ("bj.430001", 29.9),
        ("bj.830001", 29.9),
        ("bj.920001", 29.9),
    ],
)
def test_effective_trade_rules_use_instrument_limit_when_unspecified(code, expected):
    """北交所等暂无 5m 缓存的标的也应能正确推导交易规则。"""
    config = service.resolve_run_params({})
    rules = service._effective_trade_rules(code, config)
    assert rules["default_limit_pct"] == expected
    assert rules["price_limit_pct"] == expected


def test_effective_trade_rules_respect_explicit_override():
    config = service.resolve_run_params({"price_limit_pct": 0})
    assert service._effective_trade_rules("sz.300001", config)["price_limit_pct"] == 0.0

    config = service.resolve_run_params({"price_limit_pct": 12.5})
    assert service._effective_trade_rules("sz.300001", config)["price_limit_pct"] == 12.5


def test_run_single_explicit_price_limit_overrides_instrument(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sz.300001")
    _use(monkeypatch, db)
    result = service.run_single("sz.300001", {"price_limit_pct": 12.5})
    assert result["context"]["price_limit_pct"] == 12.5
    assert result["config"]["price_limit_pct"] == 12.5


def test_run_single_zero_price_limit_stays_disabled(tmp_path, monkeypatch):
    """显式 0 = 关闭涨跌停判断，不能被标的默认阈值覆盖。"""
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sz.300001")
    _use(monkeypatch, db)
    result = service.run_single("sz.300001", {"price_limit_pct": 0})
    assert result["context"]["price_limit_pct"] == 0.0
    assert result["config"]["price_limit_pct"] == 0.0


def test_run_single_uses_quantstats_metrics_when_available(tmp_path, monkeypatch):
    pytest.importorskip("quantstats")
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    result = service.run_single("600000")
    summary = result["summary"]
    assert summary["metrics_engine"] == "quantstats"
    assert "volatility_pct" in summary
    assert summary["annual_pct"] == summary["total_annual_pct"]


def test_run_single_falls_back_to_builtin_metrics(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    monkeypatch.setattr(service, "_quantstats_summary", lambda equity: None)
    result = service.run_single("600000")
    assert result["summary"]["metrics_engine"] == "builtin"


def test_run_single_daily_equity_compression_and_5m_opt_in(monkeypatch, tmp_path):
    """默认按交易日压缩 equity；传 equity_granularity='5m' 可拿回全部 5 分钟点，summary 一致。"""
    db, _daily, _bars_5m = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)

    daily_res = service.run_single("sh.600000", {"capital": 100_000, "k": 0.7})
    full_res = service.run_single("sh.600000", {"capital": 100_000, "k": 0.7, "equity_granularity": "5m"})

    assert len(daily_res["equity"]) < len(full_res["equity"])
    assert len(daily_res["equity"]) == daily_res["context"]["trading_days"]
    assert len(full_res["equity"]) == full_res["context"]["bars_5m"]
    assert daily_res["summary"]["total_return_pct"] == full_res["summary"]["total_return_pct"]
    assert daily_res["summary"]["max_drawdown_pct"] == full_res["summary"]["max_drawdown_pct"]


def test_plateau_and_optimize_concurrency_lock(monkeypatch):
    """并发调用 /backtest5m/plateau 或 /backtest5m/optimize 应返回 HTTP 409。"""
    from fastapi.testclient import TestClient
    from finhub.api.app import create_app
    from finhub.backtest5m import router as bt_router

    app = create_app()
    client = TestClient(app)
    assert bt_router._HEAVY_BACKTEST_LOCK.acquire(blocking=False)
    try:
        r1 = client.post("/api/v1/backtest5m/plateau", json={"code": "600000"})
        r2 = client.post("/api/v1/backtest5m/optimize", json={"code": "600000"})
        assert r1.status_code == 409
        assert r2.status_code == 409
    finally:
        bt_router._HEAVY_BACKTEST_LOCK.release()


# ---------------------------------------------------------------------------
# 标的交易规则透传（可转债 T+0 / 10 张一手；股票 T+1 / 100 股一手）
# ---------------------------------------------------------------------------

def _capture_trade_rule_plumbing(monkeypatch):
    """替换 grid/engine 边界，记录 service 实际传入的规则参数。"""
    captured = {"lot_size": set(), "t_plus": set(), "auto_base": set()}
    real_build = service.grid.build_grid
    real_run = service.engine.run_backtest

    def spy_build(*args, **kwargs):
        captured["lot_size"].add(kwargs.get("lot_size"))
        return real_build(*args, **kwargs)

    def spy_run(*args, **kwargs):
        captured["t_plus"].add(kwargs.get("t_plus"))
        captured["auto_base"].add(kwargs.get("auto_base_from_price"))
        return real_run(*args, **kwargs)

    monkeypatch.setattr(service.grid, "build_grid", spy_build)
    monkeypatch.setattr(service.engine, "run_backtest", spy_run)
    return captured


@pytest.mark.parametrize(
    ("code", "cache_code", "asset", "lot_size", "t_plus"),
    [
        ("600000", "sh.600000", "stock", 100, 1),
        ("113050", "sh.113050", "cb", 10, 0),
    ],
)
@pytest.mark.parametrize("sampler", ["grid", "tpe"])
def test_plateau_passes_lot_size_t_plus_and_auto_base(
    tmp_path, monkeypatch, code, cache_code, asset, lot_size, t_plus, sampler
):
    """参数高原的 grid / TPE 两条路径都必须透传标的规则，不能只改 run_single。"""
    db, _daily, _bars = default_bundle(
        tmp_path / f"{code}-{sampler}.sqlite3", code=cache_code
    )
    _use(monkeypatch, db)
    captured = _capture_trade_rule_plumbing(monkeypatch)
    params = {
        **SMALL_PLATEAU,
        "sampler": sampler,
        "n_trials": 4,
        "seed": 7,
        "startup_trials": 2,
        "auto_base_position": True,
    }

    result = service.run_plateau(code, params)

    resolved = result["resolved"]
    assert resolved["asset"] == asset
    assert resolved["lot_size"] == lot_size
    assert resolved["t_plus"] == t_plus
    assert captured["lot_size"] == {lot_size}
    assert captured["t_plus"] == {t_plus}
    assert captured["auto_base"] == {True}


@pytest.mark.parametrize("sampler", ["grid", "tpe"])
def test_optimize_passes_lot_size_t_plus_and_auto_base(tmp_path, monkeypatch, sampler):
    """参数搜索的样本内评估与样本外验证都必须沿用可转债 T+0 / 10 张规则。"""
    db, _daily, _bars = default_bundle(
        tmp_path / f"opt-{sampler}.sqlite3", code="sh.113050"
    )
    _use(monkeypatch, db)
    captured = _capture_trade_rule_plumbing(monkeypatch)
    params = {
        "capital": 100_000.0,
        "k_start": 0.6,
        "k_end": 1.0,
        "k_step": 0.2,
        "stop_losses": [0.0, 3.0],
        "in_sample_ratio": 0.7,
        "min_oos_days": 6,
        "n_trials": 4,
        "seed": 7,
        "startup_trials": 2,
        "sampler": sampler,
        "auto_base_position": True,
    }

    result = service.run_optimize("113050", params)

    resolved = result["resolved"]
    assert resolved["asset"] == "cb"
    assert resolved["lot_size"] == 10
    assert resolved["t_plus"] == 0
    assert captured["lot_size"] == {10}
    assert captured["t_plus"] == {0}
    assert captured["auto_base"] == {True}
