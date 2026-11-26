"""网格设计：费用、档位、资金约束、主/辅网格（旧夹具数值 + 边界）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from finhub.core import grid_engine as ge

FIXTURES = Path(__file__).parent / "fixtures_grid"


def load_fixture(code: str) -> dict:
    return json.loads((FIXTURES / f"{code}.json").read_text(encoding="utf-8"))


def test_commission_and_round_trip_cost() -> None:
    assert ge.commission(100, 0.025, 5) == 5
    assert ge.commission(100_000, 0.025, 5) == 25

    cost_pct = ge.round_trip_cost_pct(10_000, 0.025, 5)
    assert cost_pct == 0.15


def test_design_grid_normal_case() -> None:
    grid = ge.design_grid(
        95,
        105,
        100,
        1_000_000,
        sigma_daily=0.015,
        atr_pct=2.5,
        spread_pct=0.05,
        fee_pct=0.025,
        gap_ratio=1.2,
        sigma_mult=1.0,
        atr_anchor=0.7,
        gap_cap=0.08,
        min_fee=5,
    )
    assert grid["shares_per_grid"] > 0
    assert grid["levels"] == sorted(grid["levels"])
    assert grid["capital_required"] <= grid["capital"]
    assert grid["capital_utilization_pct"] <= 100
    assert grid["capital_constrained"] is False

    # 旧实现同一输入的精确输出
    assert grid["gap_pct"] == pytest.approx(1.7500000000000002, abs=1e-12)
    assert grid["atr_gap_pct"] == pytest.approx(1.7500000000000002, abs=1e-12)
    assert grid["levels"] == [95, 96.663, 98.354, 100.075, 101.827, 103.609, 105]
    assert grid["shares_per_grid"] == 1600
    assert grid["grid_cost"] == 160_000
    assert grid["capital_required"] == 960_000
    assert grid["capital_utilization_pct"] == pytest.approx(96.0, abs=1e-12)
    assert grid["round_trip_cost_pct"] == pytest.approx(0.1, abs=1e-12)
    assert grid["min_gap_pct"] == pytest.approx(0.3, abs=1e-12)


def test_design_grid_auto_widens_when_capital_is_tight() -> None:
    grid = ge.design_grid(
        95.887,
        112.563,
        100,
        21_000,
        sigma_daily=0.015,
        atr_pct=2.136,
        spread_pct=0.05,
        fee_pct=0.025,
        gap_ratio=1.2,
        sigma_mult=1.0,
        atr_anchor=0.7,
        gap_cap=0.08,
        min_fee=5,
    )
    assert grid["shares_per_grid"] > 0
    assert grid["capital_constrained"] is True
    assert grid["gap_pct"] > 8.0
    assert grid["gap_pct"] == pytest.approx(8.347267777192279, abs=1e-12)
    assert grid["levels"] == [95.887, 103.891, 112.563]
    assert grid["shares_per_grid"] == 100
    assert grid["capital_required"] == 20_000


def test_design_grid_returns_zero_shares_when_one_lot_is_unaffordable() -> None:
    grid = ge.design_grid(
        95,
        105,
        100,
        10_000,
        sigma_daily=0.015,
        atr_pct=2.5,
        spread_pct=0.05,
        fee_pct=0.025,
        gap_ratio=1.2,
        sigma_mult=1.0,
        atr_anchor=0.7,
        gap_cap=0.08,
        min_fee=5,
    )
    assert grid["shares_per_grid"] == 0
    assert grid["capital_required"] == 0
    assert grid["capital_utilization_pct"] == 0


def test_design_grid_rejects_invalid_range() -> None:
    with pytest.raises(ge.ValidationError):
        ge.design_grid(
            105, 95, 100, 1_000_000, 0.015, 2.5, 0.05, 0.025, 1.2, 1.0, 0.7, 0.08, 5
        )
    with pytest.raises(ge.ValidationError):
        ge.design_grid(
            95, 105, 0, 1_000_000, 0.015, 2.5, 0.05, 0.025, 1.2, 1.0, 0.7, 0.08, 5
        )


def test_build_grids_single_mode() -> None:
    payload = load_fixture("600000")
    klines = payload["klines"][-120:]
    main, aux, axis, vol = ge.build_grids(
        klines,
        payload["quote"]["price"],
        100_000,
        single=True,
        main_ratio=1.0,
        spread_pct=0.05,
        fee_pct=0.025,
        min_fee=5,
    )
    assert main["shares_per_grid"] == 800
    assert main["lower"] == 8.473
    assert main["upper"] == 9.947
    assert aux["shares_per_grid"] == 0
    assert aux["capital"] == 0
    assert aux["grid_cost"] == 0
    assert axis["recommended"] > 0
    assert vol["atr_pct"] > 0


def test_build_grids_dual_mode() -> None:
    payload = load_fixture("002541")
    klines = payload["klines"][-120:]
    main, aux, _, _ = ge.build_grids(
        klines,
        payload["quote"]["price"],
        100_000,
        single=False,
        main_ratio=0.7,
        spread_pct=0.05,
        fee_pct=0.025,
        min_fee=5,
    )
    assert main["shares_per_grid"] == 400
    assert aux["shares_per_grid"] == 200
    assert main["lower"] <= aux["lower"] <= aux["upper"] <= main["upper"]
    assert main["capital_required"] == 56_840
    assert aux["capital_required"] == 24_360


def test_build_grids_rejects_empty_klines() -> None:
    with pytest.raises(ge.ValidationError):
        ge.build_grids([], 10.0, 100_000, True, 1.0, 0.05, 0.025, 5)


def test_gap_scale_widens_spacing() -> None:
    common = dict(
        lower=95,
        upper=105,
        price=100,
        capital=1_000_000,
        sigma_daily=0.015,
        atr_pct=2.5,
        spread_pct=0.05,
        fee_pct=0.025,
        gap_ratio=1.2,
        sigma_mult=1.0,
        atr_anchor=0.7,
        gap_cap=0.08,
        min_fee=5,
    )
    base = ge.design_grid(**common, gap_scale=1.0)
    wider = ge.design_grid(**common, gap_scale=1.2)
    assert wider["gap_pct"] > base["gap_pct"]
    assert len(wider["levels"]) <= len(base["levels"])


def test_gap_override_uses_target_gap() -> None:
    grid = ge.design_grid(
        95,
        105,
        100,
        1_000_000,
        sigma_daily=0.015,
        atr_pct=2.5,
        spread_pct=0.05,
        fee_pct=0.025,
        gap_ratio=1.2,
        sigma_mult=1.0,
        atr_anchor=0.7,
        gap_cap=0.08,
        min_fee=5,
        gap_override=0.02,
    )
    assert grid["gap_pct"] == pytest.approx(2.0)
    assert grid["gap_override_pct"] == pytest.approx(2.0)
