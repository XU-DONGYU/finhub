"""参数搜索：optuna TPE（离散空间）+ 确定性网格兜底。

纯模块：只依赖标准库与可选的 ``optuna``，不 import ``finhub.api`` /
``finhub.services`` / ``finhub.core``，也不碰行情、回测引擎或网络。

约定：

- ``space`` 形如 ``{"k": [0.5, 0.55, ...], "stop_loss": [0.0, 3.0, 5.0]}``：
  ``{参数名: 离散候选列表}``。第一维必须是 ``k``，且必须包含 ``stop_loss``；
  可以继续追加任意键。候选值必须是有限的 int/float，重复值按首次出现稳定
  去重（所以 ``space_size`` 与网格穷举的组合数始终一致）。
- ``evaluate(candidate) -> float`` 越大越好。抛异常、返回非数字、NaN 或
  ±inf 都记为**该 trial 失败**，搜索继续，不中断。失败候选以 optuna
  ``TrialPruned`` 提交：TPE 会把 PRUNED 当作“差”的 above 样本，从而避免在
  评估不了的参数区域反复采样；返回结构里这些 trial 仍标记为 ``failed``。
- 同一候选只真正调用一次 ``evaluate``：成功与失败结果都会缓存，重复采样
  （optuna 的 ``suggest_categorical`` 会重复）直接复用缓存，``evaluated``
  只统计实际调用次数。
- 默认用 ``optuna.samplers.TPESampler(seed=seed, n_startup_trials=startup_trials)``，
  每个参数 ``suggest_categorical``；``n_trials`` / ``timeout`` 交给
  ``study.optimize``。
- ``optuna`` 不可导入或 ``sampler="grid"`` 时退化为确定性网格穷举：
  按候选列表的笛卡尔积顺序遍历全部组合，``strategy="grid"``，
  ``fallback_reason`` 说明原因，返回结构不变。

``optuna`` 只在 :func:`search` 内部延迟导入，模块导入阶段不会因缺 optuna
而失败。模块级 ``optuna`` 变量是延迟导入占位：保持占位符时每次调用现导入；
置为 ``None`` 可显式禁用 optuna（测试常这样模拟缺失），置为模块对象可注入
替身实现。
"""
from __future__ import annotations

import itertools
import math
import time
from collections.abc import Callable, Iterable, Mapping
from typing import Any

__all__ = ["OptimizerError", "search", "space_size"]

_COMPLETE = "complete"
_FAILED = "failed"

#: 模块级延迟导入占位：不是 None（None 表示调用方显式禁用 optuna）。
_OPTUNA_UNSET = object()
optuna: Any = _OPTUNA_UNSET


class OptimizerError(ValueError):
    """参数空间或搜索配置不合法。"""


# ---------------------------------------------------------------------------
# 参数空间
# ---------------------------------------------------------------------------

def _normalize_space(space: Mapping[str, Any]) -> dict[str, list[int | float]]:
    """校验并规范化参数空间；候选列表稳定去重。"""
    if not isinstance(space, Mapping):
        raise OptimizerError(f"space 必须是 dict，收到：{type(space).__name__}")
    keys = list(space)
    if not keys:
        raise OptimizerError("space 不能为空")
    if keys[0] != "k":
        raise OptimizerError("space 的第一维必须是 k")
    if "stop_loss" not in space:
        raise OptimizerError("space 必须包含 stop_loss")

    normalized: dict[str, list[int | float]] = {}
    for key in keys:
        if not isinstance(key, str) or not key:
            raise OptimizerError(f"参数名必须是非空字符串，收到：{key!r}")
        raw_values = space[key]
        if isinstance(raw_values, (str, bytes)) or not isinstance(raw_values, Iterable):
            raise OptimizerError(f"参数 {key} 的候选必须是数字列表")
        unique: list[int | float] = []
        seen: set[int | float] = set()
        for raw in raw_values:
            if isinstance(raw, bool) or not isinstance(raw, (int, float)):
                raise OptimizerError(
                    f"参数 {key} 的候选必须是 int/float，收到：{raw!r}"
                )
            if not math.isfinite(float(raw)):
                raise OptimizerError(
                    f"参数 {key} 的候选必须是有限数字，收到：{raw!r}"
                )
            if raw in seen:
                continue
            seen.add(raw)
            unique.append(raw)
        if not unique:
            raise OptimizerError(f"参数 {key} 的候选不能为空")
        normalized[key] = unique
    return normalized


def _space_product(normalized: Mapping[str, list[int | float]]) -> int:
    size = 1
    for values in normalized.values():
        size *= len(values)
    return size


def space_size(space: dict) -> int:
    """返回离散参数空间的总组合数（候选列表乘积，重复值先去重）。"""
    return _space_product(_normalize_space(space))


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------

def _require_int(name: str, value: Any, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise OptimizerError(f"{name} 必须是整数，收到：{value!r}")
    if minimum is not None and value < minimum:
        raise OptimizerError(f"{name} 不能小于 {minimum}，收到：{value}")
    return value


def _require_timeout(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise OptimizerError(f"timeout 必须是数字或 None，收到：{value!r}")
    seconds = float(value)
    if not math.isfinite(seconds) or seconds < 0:
        raise OptimizerError(f"timeout 必须是非负有限数字，收到：{value!r}")
    return seconds


def _require_sampler(value: Any) -> str:
    if not isinstance(value, str):
        raise OptimizerError(f"sampler 必须是字符串，收到：{value!r}")
    name = value.strip().lower()
    if name not in {"tpe", "grid"}:
        raise OptimizerError(f"sampler 只能是 'tpe' 或 'grid'，收到：{value!r}")
    return name


def _require_direction(value: Any) -> str:
    if not isinstance(value, str):
        raise OptimizerError(f"direction 必须是字符串，收到：{value!r}")
    name = value.strip().lower()
    if name not in {"maximize", "minimize"}:
        raise OptimizerError(f"direction 只能是 'maximize' 或 'minimize'，收到：{value!r}")
    return name


# ---------------------------------------------------------------------------
# optuna 延迟导入
# ---------------------------------------------------------------------------

def _load_optuna() -> Any:
    """延迟导入 optuna；不可用时返回 None，不缓存失败。"""
    if optuna is not _OPTUNA_UNSET:
        # None：调用方显式禁用；其它对象：调用方注入的模块/替身。
        return optuna
    try:
        import optuna as module  # noqa: F401  # 延迟导入，模块导入阶段不执行
    except ImportError:
        return None
    return module


# ---------------------------------------------------------------------------
# 候选缓存
# ---------------------------------------------------------------------------

class _Evaluator:
    """同一候选只真正调用一次 evaluate；成功/失败都缓存。"""

    __slots__ = ("_evaluate", "_keys", "_cache", "calls")

    def __init__(
        self,
        evaluate: Callable[[dict], float],
        keys: Iterable[str],
    ) -> None:
        self._evaluate = evaluate
        self._keys = tuple(keys)
        self._cache: dict[tuple[Any, ...], tuple[str, float | None]] = {}
        self.calls = 0

    def run(self, params: Mapping[str, Any]) -> tuple[str, float | None]:
        key = tuple(params[name] for name in self._keys)
        cached = self._cache.get(key)
        if cached is not None:
            return cached

        self.calls += 1
        try:
            raw = self._evaluate(dict(params))
        except Exception:
            outcome: tuple[str, float | None] = (_FAILED, None)
        else:
            try:
                value = float(raw)
            except (TypeError, ValueError):
                outcome = (_FAILED, None)
            else:
                outcome = (
                    (_COMPLETE, value) if math.isfinite(value) else (_FAILED, None)
                )
        self._cache[key] = outcome
        return outcome


# ---------------------------------------------------------------------------
# 两种搜索策略
# ---------------------------------------------------------------------------

def _run_grid(
    evaluate: Callable[[dict], float],
    normalized: Mapping[str, list[int | float]],
) -> tuple[list[dict], _Evaluator]:
    """按候选列表顺序做确定性笛卡尔积穷举。"""
    keys = tuple(normalized)
    evaluator = _Evaluator(evaluate, keys)
    trials: list[dict] = []
    combinations = itertools.product(*(normalized[key] for key in keys))
    for number, combination in enumerate(combinations):
        params = dict(zip(keys, combination))
        state, value = evaluator.run(params)
        trials.append(
            {
                "number": number,
                "params": params,
                "value": value,
                "state": state,
            }
        )
    return trials, evaluator


def _run_tpe(
    evaluate: Callable[[dict], float],
    normalized: Mapping[str, list[int | float]],
    *,
    n_trials: int,
    seed: int,
    startup_trials: int,
    timeout: float | None,
    direction: str,
    module: Any,
) -> tuple[list[dict], _Evaluator]:
    keys = tuple(normalized)
    evaluator = _Evaluator(evaluate, keys)
    if hasattr(module, "logging") and hasattr(module.logging, "set_verbosity"):
        try:
            module.logging.set_verbosity(module.logging.WARNING)
        except Exception:  # noqa: BLE001 - 兼容测试注入的精简 optuna stub
            pass
    sampler_obj = module.samplers.TPESampler(
        seed=seed, n_startup_trials=startup_trials
    )
    study = module.create_study(direction=direction, sampler=sampler_obj)
    # 数值有序维度优先按排序后下标做 suggest_int，保留近邻距离信息供 TPE 核密度估计使用。
    sorted_choices: dict[str, list[int | float]] = {
        key: sorted(normalized[key]) for key in keys
    }
    indexed_names: dict[str, str] = {key: f"{key}__idx" for key in keys}

    def objective(trial: Any) -> float:
        use_ordinal = hasattr(trial, "suggest_int")
        params: dict[str, int | float] = {}
        for key in keys:
            choices = sorted_choices[key]
            if use_ordinal and len(choices) > 1:
                idx = int(trial.suggest_int(indexed_names[key], 0, len(choices) - 1))
                params[key] = choices[idx]
            else:
                params[key] = trial.suggest_categorical(key, normalized[key])
        state, value = evaluator.run(params)
        if state != _COMPLETE or value is None:
            # 用 TrialPruned 而不是普通异常：TPE 会把 PRUNED trial 当作“差”的
            # above 样本，避免在评估失败的区域（例如某些 k 资金不足）无限重采。
            raise module.TrialPruned(f"候选评估失败：{params!r}")
        return value

    # TrialPruned 由 optuna 内部单独处理；catch 留空，避免吞掉真正的实现错误。
    study.optimize(objective, n_trials=n_trials, timeout=timeout, catch=())

    complete_state = module.trial.TrialState.COMPLETE
    trials: list[dict] = []
    for trial in study.trials:
        if trial.state == complete_state and trial.value is not None:
            state: str = _COMPLETE
            value: float | None = float(trial.value)
        else:
            state, value = _FAILED, None
        resolved_params: dict[str, Any] = {}
        for key in keys:
            idx_key = indexed_names[key]
            if idx_key in trial.params:
                resolved_params[key] = sorted_choices[key][int(trial.params[idx_key])]
            else:
                resolved_params[key] = trial.params[key]
        trials.append(
            {
                "number": int(trial.number),
                "params": resolved_params,
                "value": value,
                "state": state,
            }
        )
    return trials, evaluator


# ---------------------------------------------------------------------------
# 结果组装
# ---------------------------------------------------------------------------

def _best_trial(trials: list[dict], *, direction: str = "maximize") -> dict:
    """按 direction 返回得分最优的 complete trial；没有成功 trial 时 value 为 None。"""
    minimize = direction == "minimize"
    best: dict = {"params": {}, "value": None}
    for trial in trials:
        if trial["state"] != _COMPLETE or trial["value"] is None:
            continue
        val = float(trial["value"])
        if best["value"] is None or (
            val < best["value"] if minimize else val > best["value"]
        ):
            best = {"params": dict(trial["params"]), "value": val}
    return best


def _make_result(
    *,
    strategy: str,
    sampler: str,
    seed: int,
    grid_points: int,
    n_trials: int,
    evaluator: _Evaluator,
    trials: list[dict],
    started: float,
    fallback_reason: str | None,
    direction: str = "maximize",
) -> dict:
    return {
        "strategy": strategy,
        "sampler": sampler,
        "seed": seed,
        "grid_points": grid_points,
        "evaluated": evaluator.calls,
        "n_trials": n_trials,
        "best": _best_trial(trials, direction=direction),
        "trials": trials,
        "duration_ms": max(
            0, int(round((time.perf_counter() - started) * 1000.0))
        ),
        "fallback_reason": fallback_reason,
    }


# ---------------------------------------------------------------------------
# 对外入口
# ---------------------------------------------------------------------------

def search(
    evaluate: Callable[[dict], float],
    space: dict,
    *,
    n_trials: int = 40,
    seed: int = 42,
    sampler: str = "tpe",
    startup_trials: int = 8,
    timeout: float | None = None,
    direction: str = "maximize",
) -> dict:
    """在离散参数空间上做黑盒单目标搜索（支持 maximize / minimize）。

    返回 ``{"strategy", "sampler", "seed", "grid_points", "evaluated",
    "n_trials", "best", "trials", "duration_ms", "fallback_reason"}``：

    - ``strategy``：实际执行方式（``"tpe"`` / ``"grid"``）；
    - ``sampler``：调用方请求并经校验的采样器（``"tpe"`` / ``"grid"``）；
    - ``grid_points``：完整离散空间组合数（即 :func:`space_size`）；
    - ``evaluated``：真正调用 ``evaluate`` 的次数（重复候选去重后不重复计数）；
    - ``n_trials``：请求的 TPE 预算（网格分支穷举全部组合，不按此截断）；
    - ``best``：``{"params", "value"}``，无任何成功 trial 时 params 为 ``{}``、
      value 为 ``None``；
    - ``trials``：逐 trial 的 ``number`` / ``params`` / ``value`` / ``state``；
    - ``fallback_reason``：生成网格结果时说明原因，TPE 成功时为 ``None``。
    """
    if not callable(evaluate):
        raise OptimizerError(f"evaluate 必须是可调用对象，收到：{type(evaluate).__name__}")
    normalized = _normalize_space(space)
    trials_limit = _require_int("n_trials", n_trials, minimum=0)
    seed_value = _require_int("seed", seed)
    startup = _require_int("startup_trials", startup_trials, minimum=0)
    limit_seconds = _require_timeout(timeout)
    sampler_name = _require_sampler(sampler)
    direction_name = _require_direction(direction)
    grid_points = _space_product(normalized)
    started = time.perf_counter()

    if sampler_name == "grid":
        trials, evaluator = _run_grid(evaluate, normalized)
        return _make_result(
            strategy="grid",
            sampler="grid",
            seed=seed_value,
            grid_points=grid_points,
            n_trials=trials_limit,
            evaluator=evaluator,
            trials=trials,
            started=started,
            fallback_reason="sampler='grid'：按要求执行确定性网格穷举",
            direction=direction_name,
        )

    module = _load_optuna()
    if module is None:
        trials, evaluator = _run_grid(evaluate, normalized)
        return _make_result(
            strategy="grid",
            sampler="tpe",
            seed=seed_value,
            grid_points=grid_points,
            n_trials=trials_limit,
            evaluator=evaluator,
            trials=trials,
            started=started,
            fallback_reason="optuna 不可导入：已退化为确定性网格穷举",
            direction=direction_name,
        )

    trials, evaluator = _run_tpe(
        evaluate,
        normalized,
        n_trials=trials_limit,
        seed=seed_value,
        startup_trials=startup,
        timeout=limit_seconds,
        direction=direction_name,
        module=module,
    )
    return _make_result(
        strategy="tpe",
        sampler="tpe",
        seed=seed_value,
        grid_points=grid_points,
        n_trials=trials_limit,
        evaluator=evaluator,
        trials=trials,
        started=started,
        fallback_reason=None,
        direction=direction_name,
    )
