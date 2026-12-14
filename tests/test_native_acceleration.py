"""C99 原生内核强制启用、黄金快照对齐与多资产一致性测试（Option A）。"""
from __future__ import annotations

from datetime import date, timedelta
import json
import math
import random
import sys
from pathlib import Path

import numpy as np
import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_backtest5m_equivalence import EXACT_KEYS, SNAPSHOT_PATH, _grid, scenarios  # noqa: E402
from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data as bt_data  # noqa: E402
from finhub.backtest5m import engine as bt_engine  # noqa: E402
from finhub.backtest5m import service as bt_service  # noqa: E402
from finhub.core import indicators_stats, screen_config  # noqa: E402
from finhub.services import screening as screening_svc  # noqa: E402


def _assert_metrics_close(actual: dict | None, expected: dict | None, *, label: str = "") -> None:
    if expected is None:
        assert actual is None, f"{label}: expected None"
        return
    assert actual is not None, f"{label}: expected dict, got None"
    assert set(actual) == set(expected), f"{label}: key mismatch"
    for k, exp_v in expected.items():
        act_v = actual[k]
        if exp_v is None or isinstance(exp_v, (str, bool, int)):
            assert act_v == exp_v, f"{label}.{k}: {act_v!r} != {exp_v!r}"
        elif isinstance(exp_v, float):
            assert isinstance(act_v, float), f"{label}.{k}: expected float, got {type(act_v)}"
            if math.isnan(exp_v):
                assert math.isnan(act_v), f"{label}.{k}: expected nan, got {act_v!r}"
            else:
                assert math.isclose(act_v, exp_v, rel_tol=1e-10, abs_tol=1e-10), (
                    f"{label}.{k}: {act_v!r} != {exp_v!r} (diff={abs(act_v - exp_v)})"
                )
        else:
            assert act_v == exp_v, f"{label}.{k}: {act_v!r} != {exp_v!r}"


def _make_synthetic_bars(rng: np.random.Generator, n: int, kind: str) -> list[dict]:
    t = np.arange(n, dtype=float)
    if kind == "flat":
        c = np.full(n, 10.0)
        h = np.full(n, 10.0)
        l = np.full(n, 10.0)
    elif kind == "ou":
        vals = np.zeros(n)
        vals[0] = math.log(15.0)
        mu = math.log(15.0)
        for i in range(1, n):
            vals[i] = vals[i - 1] + 0.12 * (mu - vals[i - 1]) + rng.normal(0.0, 0.015)
        c = np.exp(vals)
        h = c * (1.0 + np.abs(rng.normal(0.008, 0.004, n)))
        l = c * (1.0 - np.abs(rng.normal(0.008, 0.004, n)))
    elif kind == "trend":
        c = 10.0 * np.exp(0.0018 * t + np.cumsum(rng.normal(0.0, 0.01, n)))
        h = c * (1.0 + np.abs(rng.normal(0.01, 0.005, n)))
        l = c * (1.0 - np.abs(rng.normal(0.01, 0.005, n)))
    else:
        c = 12.0 * np.exp(np.cumsum(rng.normal(0.0, 0.018, n)))
        h = c * (1.0 + np.abs(rng.normal(0.012, 0.006, n)))
        l = c * (1.0 - np.abs(rng.normal(0.012, 0.006, n)))
    o = c.copy() if kind == "flat" else c * (1.0 + rng.normal(0.0, 0.004, n))
    amt = rng.uniform(5e6, 3e8, n)
    rows: list[dict] = []
    d0 = date(2018, 1, 1)
    for i in range(n):
        day = (d0 + timedelta(days=i)).isoformat()
        rows.append(
            {
                "date": day,
                "open": float(o[i]),
                "high": float(max(h[i], o[i], c[i])),
                "low": float(min(l[i], o[i], c[i])),
                "close": float(c[i]),
                "amount": float(amt[i]),
            }
        )
    if kind == "with_invalid" and n > 60:
        rows[5]["close"] = float("nan")
        rows[12]["close"] = 0.0
        rows[19]["amount"] = None
    return rows


def test_backtest5m_c_matches_legacy_snapshot_and_invariants():
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    for sc in scenarios():
        expected = snapshot[sc["name"]]
        res_list = bt_engine.run_backtest(sc["bars"], sc["grid"], **sc["kwargs"])
        res_prep = bt_engine.run_backtest(
            bt_engine.prepare_bars(sc["bars"]), sc["grid"], **sc["kwargs"]
        )
        assert res_list == res_prep, f"legacy {sc['name']}: list vs prepared mismatch"
        for key in EXACT_KEYS:
            assert res_list[key] == expected[key], f"{sc['name']}::{key} mismatch"
        for key in ("min_float_pnl", "max_position_cost"):
            assert res_list[key] == pytest.approx(expected[key], rel=0, abs=1e-6)

    py_rng = random.Random(20261214)
    for idx in range(50):
        days = py_rng.choice([8, 12, 16])
        per_day = py_rng.choice([12, 24, 48])
        bars: list[dict] = []
        px = 10.0
        for b in range(days * per_day):
            d_i = b // per_day
            day = f"2025-{1 + (d_i // 28):02d}-{1 + (d_i % 28):02d}"
            step = py_rng.gauss(0.0, 0.004)
            open_p = round(px * (1.0 + py_rng.gauss(0.0, 0.001)), 4)
            close_p = round(max(1.0, px * (1.0 + step)), 4)
            high_p = round(max(open_p, close_p) * (1.0 + abs(py_rng.gauss(0.0, 0.002))), 4)
            low_p = round(min(open_p, close_p) * (1.0 - abs(py_rng.gauss(0.0, 0.002))), 4)
            vol = 0.0 if py_rng.random() < 0.01 else float(py_rng.randint(100, 50000))
            if py_rng.random() < 0.015:
                open_p = close_p = high_p = low_p
            bar = {
                "timestamp": f"{day} {9 + (b % per_day) * 5 // 60:02d}:{(b % per_day) * 5 % 60:02d}:00",
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": vol,
            }
            if idx % 2 == 0:
                bar["trading_day"] = day
            bars.append(bar)
            px = close_p

        levels = tuple(round(8.8 + k * 0.25, 2) for k in range(11))
        grid = _grid(levels=levels, gap_pct=py_rng.choice([1.0, 1.5, 2.2]), single_grid=(idx % 4 == 0))
        kwargs = {
            "fee_pct": 0.025,
            "min_fee": 5.0,
            "init_position_pct": py_rng.choice([0.0, 0.4, 0.8]),
            "stop_loss_pct": py_rng.choice([0.0, 2.5, 5.0]),
            "slippage_pct": py_rng.choice([0.0, 0.05]),
            "max_positions": py_rng.choice([2, 3, 4]),
            "price_limit_pct": 9.9,
            "stamp_tax_rate": 0.0005,
            "transfer_fee_pct": 0.001,
            "t_plus": py_rng.choice([0, 1]),
            "record_trades": py_rng.choice([True, False]),
            "daily_equity_only": py_rng.choice([True, False]),
            "auto_base_from_price": py_rng.choice([True, False]),
        }
        res_list = bt_engine.run_backtest(bars, grid, **kwargs)
        res_prep = bt_engine.run_backtest(bt_engine.prepare_bars(bars), grid, **kwargs)
        assert res_list == res_prep, f"random trial {idx} list vs prepared mismatch"
        assert res_list["end_cash"] >= -1e-6
        capital = float(grid["capital"])
        assert res_list["end_cash"] + res_list["end_holding_value"] == pytest.approx(
            capital + res_list["net_profit"], abs=0.05
        )


def test_backtest5m_plateau_zero_dict_matches_prepared_c(tmp_path, monkeypatch):
    db_path = tmp_path / "cache.sqlite"
    default_bundle(db_path, prior_days=90, window_days=50, future_days=10, code="sh.600000")
    monkeypatch.setenv(bt_data.ENV_CACHE, str(db_path))

    base_params = {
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

    for sampler in ("grid", "tpe"):
        params = {**base_params, "sampler": sampler}
        fast_out = bt_service.run_plateau("600000", params, use_cache=False)

        orig_run = bt_engine.run_backtest
        with monkeypatch.context() as mp:
            # Force service off the zero-dict shortcut onto standard PreparedBars -> C99 path
            mp.setattr(bt_service.engine, "run_backtest", lambda *a, **kw: orig_run(*a, **kw))
            std_c_out = bt_service.run_plateau("600000", params, use_cache=False)

        assert fast_out["summary"] == std_c_out["summary"]
        assert fast_out["folds"] == std_c_out["folds"]
        assert fast_out["cells"] == std_c_out["cells"]
        assert fast_out["locked"] == std_c_out["locked"]


def test_stats_c_dict_matches_tuple_and_canonical_across_stocks():
    rng = np.random.default_rng(20261214)
    kinds = ("rw", "ou", "trend", "flat", "with_invalid")
    lengths = (35, 80, 120, 249, 250, 400, 750, 2200)

    class _RowLike:
        def __init__(self, d: dict):
            self._d = d

        def keys(self):
            return self._d.keys()

        def __getitem__(self, key):
            return self._d[key]

    for i in range(60):
        kind = kinds[i % len(kinds)]
        n = lengths[i % len(lengths)]
        rows = _make_synthetic_bars(rng, n, kind)
        asset = ("stock", "etf", "cb", "us_etf")[i % 4]
        code = {"stock": "300750", "etf": "510300", "cb": "113050", "us_etf": "513100"}[asset]
        limit_pct = screen_config.infer_limit_pct(asset, code, f"S{i}")
        cal = [r["date"] for r in rows] if i % 3 != 0 else None
        turnover = 0.025 if i % 2 == 0 else None

        got_dict = indicators_stats.compute_metrics(
            rows,
            asset=asset,
            limit_pct=limit_pct,
            calendar_dates=cal,
            turnover=turnover,
        )
        raw_tuples = [
            (r["date"], r["open"], r["high"], r["low"], r["close"], r["amount"])
            for r in rows
        ]
        got_tup = indicators_stats.compute_metrics_from_tuples(
            raw_tuples,
            asset=asset,
            limit_pct=limit_pct,
            calendar_dates=cal,
            turnover=turnover,
            canonical_override=False,
            cal_is_sorted=bool(cal),
        )
        _assert_metrics_close(got_tup, got_dict, label=f"dict_vs_tup[{i},{kind},{n}]")

        got_canon = indicators_stats.compute_metrics_from_tuples(
            raw_tuples,
            asset=asset,
            limit_pct=limit_pct,
            calendar_dates=cal,
            turnover=turnover,
            canonical_override=True,
            cal_is_sorted=bool(cal),
        )
        if got_dict is not None:
            expected_canon = {**got_dict, **screening_svc._canonical_metric_values(rows)}
            _assert_metrics_close(got_canon, expected_canon, label=f"canon[{i},{kind},{n}]")
            if kind == "flat" and got_canon is not None:
                assert got_canon["atr"] == 0.0
                assert got_canon["atr_pct"] == 0.0

        if i < 4:
            got_row = indicators_stats.compute_metrics(
                [_RowLike(r) for r in rows],
                asset=asset,
                limit_pct=limit_pct,
                calendar_dates=cal,
                turnover=turnover,
            )
            _assert_metrics_close(got_row, got_dict, label=f"rowlike[{i}]")


def test_native_c_extensions_are_mandatory():
    assert Path(bt_engine._engine_c.__file__).suffix in (".pyd", ".so")
    assert Path(indicators_stats._stats_c.__file__).suffix in (".pyd", ".so")
    assert not hasattr(bt_engine, "_run_backtest_py")
    assert not hasattr(indicators_stats, "_compute_metrics_py")

    setup_text = (ROOT_DIR / "setup.py").read_text(encoding="utf-8")
    assert "optional=True" not in setup_text
    assert "C99BuildExt" in setup_text
