from __future__ import annotations

import itertools
import math
import sys

import pytest

from finhub.backtest5m import optimizer

K_VALUES = [round(0.5 + 0.05 * index, 2) for index in range(21)]
STOP_LOSSES = [0.0, 3.0, 5.0, 8.0]
SPACE = {"k": K_VALUES, "stop_loss": STOP_LOSSES}
GRID_SIZE = len(K_VALUES) * len(STOP_LOSSES)
RESULT_KEYS = {
    "strategy",
    "sampler",
    "seed",
    "grid_points",
    "evaluated",
    "n_trials",
    "best",
    "trials",
    "duration_ms",
    "fallback_reason",
}
TRIAL_KEYS = {"number", "params", "value", "state"}


def quadratic(params: dict) -> float:
    """最优值 0.0 落在 k=0.8、stop_loss=5.0。"""
    return -(params["k"] - 0.8) ** 2 - ((params["stop_loss"] - 5.0) / 10.0) ** 2


def exhaustive_best(space: dict) -> tuple[dict, float]:
    keys = list(space)
    best_params = {}
    best_value = -math.inf
    for combination in itertools.product(*(space[key] for key in keys)):
        params = dict(zip(keys, combination))
        value = quadratic(params)
        if value > best_value:
            best_params, best_value = params, value
    return best_params, best_value


def without_duration(result: dict) -> dict:
    return {key: value for key, value in result.items() if key != "duration_ms"}


def test_tpe_best_is_near_grid_optimum():
    result = optimizer.search(quadratic, SPACE, n_trials=40, seed=42)

    assert set(result) == RESULT_KEYS
    assert result["strategy"] == "tpe"
    assert result["sampler"] == "tpe"
    assert result["seed"] == 42
    assert result["grid_points"] == GRID_SIZE
    assert result["n_trials"] == 40
    assert result["fallback_reason"] is None
    assert result["evaluated"] <= result["n_trials"]
    assert isinstance(result["duration_ms"], int)

    expected_params, expected_value = exhaustive_best(SPACE)
    assert expected_params == {"k": 0.8, "stop_loss": 5.0}
    assert expected_value == pytest.approx(0.0)
    assert result["best"]["value"] >= expected_value - 0.01
    assert result["best"]["params"]["k"] == pytest.approx(0.8, abs=0.05 + 1e-12)
    assert result["best"]["params"]["stop_loss"] == pytest.approx(5.0)

    for trial in result["trials"]:
        assert set(trial) == TRIAL_KEYS
        assert trial["state"] in {"complete", "failed"}


def test_same_seed_is_deterministic():
    first = optimizer.search(quadratic, SPACE, n_trials=30, seed=7)
    second = optimizer.search(quadratic, SPACE, n_trials=30, seed=7)

    assert first["strategy"] == second["strategy"] == "tpe"
    assert without_duration(first) == without_duration(second)


def test_space_size_is_cartesian_product():
    assert optimizer.space_size(SPACE) == GRID_SIZE
    assert (
        optimizer.space_size(
            {"k": [0.5, 0.6], "stop_loss": [0.0, 3.0], "max_positions": [8, 12, 16]}
        )
        == 12
    )


def test_grid_is_exhaustive_and_matches_space_size():
    calls: list[dict] = []

    def evaluate(params: dict) -> float:
        calls.append(dict(params))
        return quadratic(params)

    result = optimizer.search(evaluate, SPACE, n_trials=40, seed=42, sampler="grid")

    assert result["strategy"] == "grid"
    assert result["sampler"] == "grid"
    assert result["fallback_reason"]
    assert result["grid_points"] == GRID_SIZE
    assert result["evaluated"] == len(calls) == GRID_SIZE
    assert len(result["trials"]) == GRID_SIZE
    assert [trial["number"] for trial in result["trials"]] == list(range(GRID_SIZE))
    assert all(trial["state"] == "complete" for trial in result["trials"])
    # 确定性穷举：首尾组合就是候选列表的笛卡尔积顺序
    assert result["trials"][0]["params"] == {
        "k": K_VALUES[0],
        "stop_loss": STOP_LOSSES[0],
    }
    assert result["trials"][-1]["params"] == {
        "k": K_VALUES[-1],
        "stop_loss": STOP_LOSSES[-1],
    }

    expected_params, expected_value = exhaustive_best(SPACE)
    assert result["best"]["params"] == expected_params
    assert result["best"]["value"] == pytest.approx(expected_value)


def test_missing_optuna_falls_back_to_grid(monkeypatch):
    monkeypatch.setattr(optimizer, "optuna", None)
    monkeypatch.setitem(sys.modules, "optuna", None)
    space = {"k": [0.5, 0.55, 0.6], "stop_loss": [0.0, 5.0]}

    result = optimizer.search(quadratic, space, n_trials=40, seed=42)

    assert result["strategy"] == "grid"
    assert result["sampler"] == "tpe"  # 回显请求的采样器
    assert result["fallback_reason"]
    assert "optuna" in result["fallback_reason"].lower()
    assert result["grid_points"] == 6
    assert result["evaluated"] == 6
    assert result["best"]["params"] == {"k": 0.6, "stop_loss": 5.0}


def test_import_error_falls_back_to_grid(monkeypatch):
    # 模块级 optuna 仍是“尚未导入”的占位，函数内 import 会失败。
    monkeypatch.setitem(sys.modules, "optuna", None)
    space = {"k": [0.5, 0.6], "stop_loss": [0.0, 5.0]}

    result = optimizer.search(quadratic, space, n_trials=10, seed=1)

    assert result["strategy"] == "grid"
    assert result["fallback_reason"]
    assert result["evaluated"] == 4


def test_evaluate_failures_are_isolated_and_best_stays_valid():
    calls: list[dict] = []

    def evaluate(params: dict) -> float:
        calls.append(dict(params))
        if params["stop_loss"] == 0.0:
            raise RuntimeError("模拟上游回测崩溃")
        if params["k"] == 1.0:
            return math.nan
        return quadratic(params)

    result = optimizer.search(evaluate, SPACE, n_trials=40, seed=42)

    failed = [trial for trial in result["trials"] if trial["state"] == "failed"]
    complete = [trial for trial in result["trials"] if trial["state"] == "complete"]
    assert failed, "至少应有一个失败 trial"
    assert complete, "失败不应中断整个搜索"
    assert all(trial["value"] is None for trial in failed)
    assert all(
        trial["value"] is not None and math.isfinite(trial["value"])
        for trial in complete
    )
    assert result["evaluated"] == len(calls)
    assert result["evaluated"] <= result["n_trials"]
    assert math.isfinite(result["best"]["value"])
    assert result["best"]["value"] >= -0.01


def test_n_trials_caps_tpe_evaluations():
    result = optimizer.search(quadratic, SPACE, n_trials=5, seed=42)

    assert result["strategy"] == "tpe"
    assert result["n_trials"] == 5
    assert len(result["trials"]) <= 5
    assert result["evaluated"] <= 5
    assert result["best"]["value"] is not None


def test_duplicate_candidates_are_evaluated_once():
    calls: list[dict] = []

    def evaluate(params: dict) -> float:
        calls.append(dict(params))
        return 1.0

    result = optimizer.search(
        evaluate, {"k": [0.5], "stop_loss": [5.0]}, n_trials=10, seed=42
    )

    assert result["strategy"] == "tpe"
    assert len(result["trials"]) == 10
    assert result["evaluated"] == len(calls) == 1
    assert result["best"] == {"params": {"k": 0.5, "stop_loss": 5.0}, "value": 1.0}


def test_all_failures_return_empty_best_without_raising():
    def evaluate(params: dict) -> float:
        raise RuntimeError("全部失败")

    result = optimizer.search(
        evaluate,
        {"k": [0.5, 0.6, 0.7], "stop_loss": [0.0, 5.0]},
        n_trials=6,
        seed=42,
    )

    assert result["strategy"] == "tpe"
    assert result["evaluated"] <= 6
    assert all(trial["state"] == "failed" for trial in result["trials"])
    assert result["best"] == {"params": {}, "value": None}
