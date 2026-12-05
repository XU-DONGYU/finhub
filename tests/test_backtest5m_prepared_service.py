"""参数高原 / 参数搜索的窗口级预编译与零重复 DB IO 回归。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, engine, service  # noqa: E402

SMALL_PARAMS = {
    "capital": 100_000.0,
    "k_start": 0.6,
    "k_end": 1.0,
    "k_step": 0.2,
    "stop_losses": [0.0, 3.0],
    "window_days": 20,
    "in_sample_ratio": 0.7,
    "final_blind_days": 5,
    "min_oos_days": 6,
    "n_trials": 4,
    "startup_trials": 2,
    "seed": 7,
}


def _use(monkeypatch, path):
    monkeypatch.setenv(data.ENV_CACHE, str(path))


def _spy_prepare(monkeypatch):
    """记录真正从 list[dict] 预编译的次数，并记录 run_backtest 的入参类型。"""
    real_prepare = engine.prepare_bars
    real_run = engine.run_backtest
    compiled: list[int] = []
    run_inputs: list[object] = []

    def prepare_spy(klines):
        if not isinstance(klines, engine.PreparedBars):
            compiled.append(len(klines))
        return real_prepare(klines)

    def run_spy(klines, *args, **kwargs):
        run_inputs.append(klines)
        return real_run(klines, *args, **kwargs)

    monkeypatch.setattr(service.engine, "prepare_bars", prepare_spy)
    monkeypatch.setattr(service.engine, "run_backtest", run_spy)
    return compiled, run_inputs


def _fail_adjustflag(*_args, **_kwargs):
    raise AssertionError(
        "run_plateau / run_optimize 不应在结果组装阶段重复调用 data.adjustflag_for"
    )


@pytest.mark.parametrize("sampler", ["grid", "tpe"])
def test_plateau_precompiles_once_per_window_and_reuses_across_trials(
    tmp_path, monkeypatch, sampler
):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    monkeypatch.setattr(service.data, "adjustflag_for", _fail_adjustflag)
    compiled, run_inputs = _spy_prepare(monkeypatch)

    result = service.run_plateau(
        "600000", {**SMALL_PARAMS, "sampler": sampler}
    )

    assert result["folds"]
    assert compiled, "至少样本内窗口应发生一次预编译"
    # 每个窗口样本内 + 样本外各 1 次，盲测 1 次；绝不能按试验次数重复预编译。
    assert len(compiled) <= 2 * len(result["folds"]) + 1
    assert len(run_inputs) > len(compiled), "多次试验应复用同一份 PreparedBars"
    assert all(isinstance(item, engine.PreparedBars) for item in run_inputs)
    assert result["data_snapshot"]["adjustflag_5m"] == "2"
    assert result["data_snapshot"]["adjustflag_daily"] == "2"


def test_optimize_precompiles_in_sample_and_oos_once(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    _use(monkeypatch, db)
    monkeypatch.setattr(service.data, "adjustflag_for", _fail_adjustflag)
    compiled, run_inputs = _spy_prepare(monkeypatch)

    result = service.run_optimize(
        "600000", {**SMALL_PARAMS, "sampler": "tpe", "compare_grid": True}
    )

    assert result["best"]["params"]
    # 样本内、样本外各预编译一次；TPE trials / 网格对照 / 样本外验证都复用。
    assert len(compiled) == 2
    assert len(run_inputs) > 2
    assert all(isinstance(item, engine.PreparedBars) for item in run_inputs)
    assert result["data_snapshot"]["adjustflag_5m"] == "2"
    assert result["data_snapshot"]["adjustflag_daily"] == "2"


def test_load_series_returns_adjustflags_without_extra_connection(
    tmp_path, monkeypatch
):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    calls = {"load": 0, "adjustflag": 0}
    real_load = data.load_bars_with_adjustflag

    def load_spy(*args, **kwargs):
        calls["load"] += 1
        return real_load(*args, **kwargs)

    def adjustflag_spy(*args, **kwargs):
        calls["adjustflag"] += 1
        return data.adjustflag_for(*args, **kwargs)

    monkeypatch.setattr(data, "load_bars_with_adjustflag", load_spy)
    monkeypatch.setattr(data, "adjustflag_for", adjustflag_spy)

    _normalized, bars_5m, daily, flag_5m, flag_daily = service._load_series(
        "600000", start=None, end=None, path=str(db)
    )

    assert bars_5m and daily
    assert (flag_5m, flag_daily) == ("2", "2")
    assert calls == {"load": 2, "adjustflag": 0}
