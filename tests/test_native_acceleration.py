"""C99 原生加速内核与纯 Python 参考实现的差分回归与降级测试。"""
from __future__ import annotations

from datetime import date, timedelta
import math
import random
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_backtest5m_equivalence import _grid, scenarios  # noqa: E402
from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data as bt_data  # noqa: E402
from finhub.backtest5m import engine as bt_engine  # noqa: E402
from finhub.backtest5m import service as bt_service  # noqa: E402
from finhub.core import indicators_stats, metrics_canonical, screen_config  # noqa: E402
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
    o = c * (1.0 + rng.normal(0.0, 0.004, n))
    amt = rng.uniform(5e6, 3e8, n)
    rows: list[dict] = []
    d0 = date(2023, 1, 1)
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


def test_backtest5m_c_matches_python_legacy_and_random():
    if bt_engine._engine_c is None:
        pytest.skip("_engine_c not compiled")

    for sc in scenarios():
        bars = sc["bars"]
        grid = sc["grid"]
        kwargs = sc["kwargs"]
        c_res = bt_engine.run_backtest(bars, grid, **kwargs)
        c_prep_res = bt_engine.run_backtest(bt_engine.prepare_bars(bars), grid, **kwargs)
        py_res = bt_engine._run_backtest_py(bars, grid, **kwargs)
        assert c_res == py_res, f"legacy scenario {sc['name']} list mismatch"
        assert c_prep_res == py_res, f"legacy scenario {sc['name']} prepared mismatch"

    py_rng = random.Random(20261214)
    for idx in range(55):
        days = py_rng.choice([8, 12, 16])
        per_day = py_rng.choice([12, 24, 48])
        total = days * per_day
        bars: list[dict] = []
        px = 10.0
        for b in range(total):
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
        c_res = bt_engine.run_backtest(bars, grid, **kwargs)
        c_prep = bt_engine.run_backtest(bt_engine.prepare_bars(bars), grid, **kwargs)
        py_res = bt_engine._run_backtest_py(bars, grid, **kwargs)
        assert c_res == py_res, f"random trial {idx} list mismatch"
        assert c_prep == py_res, f"random trial {idx} prepared mismatch"


def test_backtest5m_plateau_zero_dict_matches_standard(tmp_path, monkeypatch):
    if bt_engine._engine_c is None:
        pytest.skip("_engine_c not compiled")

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

        with monkeypatch.context() as mp:
            mp.setattr(bt_engine, "_engine_c", None)
            mp.setattr(bt_data, "_engine_c", None)
            py_out = bt_service.run_plateau("600000", params, use_cache=False)

        assert fast_out["summary"] == py_out["summary"]
        assert fast_out["folds"] == py_out["folds"]
        assert fast_out["cells"] == py_out["cells"]
        assert fast_out["locked"] == py_out["locked"]


def test_stats_c_matches_python_across_synthetic_stocks():
    if indicators_stats._stats_c is None:
        pytest.skip("_stats_c not compiled")

    rng = np.random.default_rng(20261214)
    kinds = ("rw", "ou", "trend", "flat", "with_invalid")
    lengths = (35, 80, 120, 249, 250, 400, 750)

    class _RowLike:
        def __init__(self, d: dict):
            self._d = d

        def keys(self):
            return self._d.keys()

        def __getitem__(self, key):
            return self._d[key]

    for i in range(100):
        kind = kinds[i % len(kinds)]
        n = lengths[i % len(lengths)]
        rows = _make_synthetic_bars(rng, n, kind)
        asset = "cb" if i % 7 == 0 else "stock"
        limit_pct = screen_config.infer_limit_pct(asset, f"{600000 + i}", f"Stock{i}")
        cal = [r["date"] for r in rows] if i % 3 != 0 else None
        turnover = 0.025 if i % 2 == 0 else None

        expected = indicators_stats._compute_metrics_py(
            rows,
            asset=asset,
            limit_pct=limit_pct,
            calendar_dates=cal,
            turnover=turnover,
        )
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
        _assert_metrics_close(got_dict, expected, label=f"dict[{i},{kind},{n}]")
        _assert_metrics_close(got_tup, expected, label=f"tup[{i},{kind},{n}]")

        if i < 5:
            row_likes = [_RowLike(r) for r in rows]
            got_row = indicators_stats.compute_metrics(
                row_likes,
                asset=asset,
                limit_pct=limit_pct,
                calendar_dates=cal,
                turnover=turnover,
            )
            _assert_metrics_close(got_row, expected, label=f"rowlike[{i}]")


def test_stats_c_canonical_override_matches_canonical_module():
    if indicators_stats._stats_c is None:
        pytest.skip("_stats_c not compiled")

    rng = np.random.default_rng(99)
    for idx, kind in enumerate(("rw", "ou", "trend", "flat", "with_invalid")):
        rows = _make_synthetic_bars(rng, 400, kind)
        cal_sorted = sorted(r["date"] for r in rows[::1])
        cal_unsorted = list(reversed(cal_sorted))

        py_sorted = indicators_stats._compute_metrics_py(
            rows,
            asset="stock",
            limit_pct=0.10,
            calendar_dates=cal_sorted,
            turnover=0.015,
        )
        assert py_sorted is not None
        canon_vals = screening_svc._canonical_metric_values(rows)
        py_sorted.update(canon_vals)

        py_unsorted = indicators_stats._compute_metrics_py(
            rows,
            asset="stock",
            limit_pct=0.10,
            calendar_dates=cal_unsorted,
            turnover=0.015,
        )
        assert py_unsorted is not None
        py_unsorted.update(canon_vals)

        tuples = [(r["date"], r["open"], r["high"], r["low"], r["close"], r["amount"]) for r in rows]
        c_sorted = indicators_stats.compute_metrics_from_tuples(
            tuples,
            asset="stock",
            limit_pct=0.10,
            calendar_dates=cal_sorted,
            turnover=0.015,
            canonical_override=True,
            cal_is_sorted=True,
        )
        c_unsorted = indicators_stats.compute_metrics_from_tuples(
            tuples,
            asset="stock",
            limit_pct=0.10,
            calendar_dates=cal_unsorted,
            turnover=0.015,
            canonical_override=True,
            cal_is_sorted=False,
        )
        _assert_metrics_close(c_sorted, py_sorted, label=f"canon_sorted[{kind}]")
        _assert_metrics_close(c_unsorted, py_unsorted, label=f"canon_unsorted[{kind}]")

    assert c_sorted is not None
    if c_sorted["atr"] == 0.0:
        assert c_sorted["atr_pct"] == 0.0


def test_pure_python_fallback_when_c_extensions_missing(monkeypatch):
    sc = scenarios()[0]
    expected_bt = bt_engine.run_backtest(sc["bars"], sc["grid"], **sc["kwargs"])

    rng = np.random.default_rng(7)
    rows = _make_synthetic_bars(rng, 260, "ou")
    expected_st = indicators_stats.compute_metrics(rows, asset="stock", limit_pct=0.10)

    monkeypatch.setattr(bt_engine, "_engine_c", None)
    monkeypatch.setattr(bt_data, "_engine_c", None)
    monkeypatch.setattr(indicators_stats, "_stats_c", None)

    fallback_bt = bt_engine.run_backtest(bt_engine.prepare_bars(sc["bars"]), sc["grid"], **sc["kwargs"])
    fallback_st = indicators_stats.compute_metrics(rows, asset="stock", limit_pct=0.10)
    fallback_tup = indicators_stats.compute_metrics_from_tuples(
        [(r["date"], r["open"], r["high"], r["low"], r["close"], r["amount"]) for r in rows],
        asset="stock",
        limit_pct=0.10,
        canonical_override=False,
    )
    fallback_canon = indicators_stats.compute_metrics_from_tuples(
        [(r["date"], r["open"], r["high"], r["low"], r["close"], r["amount"]) for r in rows],
        asset="stock",
        limit_pct=0.10,
        canonical_override=True,
    )
    expected_canon = {**expected_st, **screening_svc._canonical_metric_values(rows)}

    assert fallback_bt == expected_bt
    _assert_metrics_close(fallback_st, expected_st, label="fallback_dict")
    _assert_metrics_close(fallback_tup, expected_st, label="fallback_tuple")
    _assert_metrics_close(fallback_canon, expected_canon, label="fallback_canon")
