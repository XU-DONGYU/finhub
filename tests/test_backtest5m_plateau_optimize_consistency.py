"""``/run``、``/plateau``、``/optimize`` 三入口涨跌停阈值必须一致。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, service  # noqa: E402

SMALL = {
    "capital": 100_000.0,
    "k_start": 0.6,
    "k_end": 1.0,
    "k_step": 0.2,
    "stop_losses": [0.0, 3.0],
    "window_days": 20,
    "in_sample_ratio": 0.7,
    "final_blind_days": 5,
    "min_oos_days": 6,
    "sampler": "grid",
    "n_trials": 4,
    "seed": 3,
    "startup_trials": 2,
    "compare_grid": False,
}


@pytest.fixture()
def use_cache(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sz.300001")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    return db


@pytest.mark.parametrize("configured,expected", [(None, 19.9), (0, 0.0), (15, 15.0)])
def test_all_entry_points_resolve_same_limit(use_cache, configured, expected):
    single = service.run_single("sz.300001", {"price_limit_pct": configured})
    assert single["config"]["price_limit_pct"] == expected
    assert single["context"]["price_limit_pct"] == expected

    plateau = service.run_plateau(
        "sz.300001", {**SMALL, "price_limit_pct": configured}
    )
    assert plateau["config"]["price_limit_pct"] == expected
    assert plateau["context"]["price_limit_pct"] == expected

    optimize = service.run_optimize(
        "sz.300001", {**SMALL, "price_limit_pct": configured}
    )
    assert optimize["config"]["price_limit_pct"] == expected
    assert optimize["context"]["price_limit_pct"] == expected


def test_plateau_and_optimize_persist_effective_limit_in_response(use_cache):
    plateau = service.run_plateau("sz.300001", SMALL)
    optimize = service.run_optimize("sz.300001", SMALL)

    # 响应里回填的是解析后的有效值，而不是请求中的 null。
    assert plateau["config"]["price_limit_pct"] == 19.9
    assert plateau["context"]["price_limit_pct"] == 19.9
    assert optimize["config"]["price_limit_pct"] == 19.9
    assert optimize["context"]["price_limit_pct"] == 19.9
