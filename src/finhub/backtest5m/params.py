"""5 分钟回测参数默认值、环境变量开关、异常类型与校验函数。

独立叶子模块：仅依赖标准库与 :mod:`engine` / :mod:`grid` / :mod:`metrics`
常量，不 import ``core`` / ``services`` / ``sources`` / ``web``。
"""
from __future__ import annotations

import math
import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

from . import engine, grid, metrics

MIN_BARS_5M = 2000
TRADING_DAYS = engine.TRADING_DAYS
DAILY_CONTEXT_MIN = 20
RANGE_CONTEXT_MIN = 60
K_MAX_POINTS = 101
AUTO_GRID_MAX_POINTS = 1000
RESULT_CACHE_MAX_ENTRIES = 16
SERIES_CACHE_MAX_ENTRIES = 4
OPTIMIZE_MIN_IN_SAMPLE_DAYS = 40
OPTIMIZE_MAX_GRID_COMPARE = 200
ENV_APP_ENV = "APP_ENV"
ENV_HEAVY_BACKTEST_ENABLED = "FINHUB_HEAVY_BACKTEST_ENABLED"
ENV_QUANTSTATS_ENABLED = "FINHUB_QUANTSTATS_ENABLED"
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_REANCHOR_MODES = frozenset({"none", "breakout"})


def _env_flag(name: str, *, default_in_prod: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if os.environ.get(ENV_APP_ENV, "").strip().lower() == "production":
        return default_in_prod
    return True


def is_heavy_backtest_enabled() -> bool:
    """默认开启在线参数高原与 TPE 寻优（由单任务锁串行保护）；设 FINHUB_HEAVY_BACKTEST_ENABLED=0 可关闭。"""
    return _env_flag(ENV_HEAVY_BACKTEST_ENABLED, default_in_prod=True)


def is_quantstats_enabled() -> bool:
    """生产环境默认禁用 quantstats，避免拉起 matplotlib 全家桶及年化口径切换。"""
    return _env_flag(ENV_QUANTSTATS_ENABLED, default_in_prod=False)


DEFAULT_RUN_PARAMS: dict[str, Any] = {
    "capital": 100_000.0,
    "fee": 0.025,
    "min_fee": 5.0,
    "k": 0.7,
    "stop_loss_pct": 5.0,
    "max_positions": 8,
    "slippage_pct": 0.05,
    # None 表示按标的代码自动推导（主板 9.9% / 创业板与科创板 19.9% /
    # 北交所 29.9% / 可转债 19.9%）；显式传 0 表示关闭涨跌停判断。
    "price_limit_pct": None,
    "max_gap_pct": grid.MAIN_GAP_CAP * 100.0,
    # 移网（滚动再锚定）默认关闭，静态模式结果与旧版本 100% 等价。
    "reanchor_mode": "none",
    "reanchor_days": 3,
    "reanchor_cooldown_days": 5,
}

DEFAULT_PLATEAU_PARAMS: dict[str, Any] = {
    "capital": 100_000.0,
    "fee": 0.025,
    "min_fee": 5.0,
    "k_start": 0.5,
    "k_end": 1.5,
    "k_step": 0.05,
    "stop_losses": (0.0, 3.0, 5.0, 8.0),
    "window_days": 126,
    "in_sample_ratio": 0.70,
    "final_blind_days": 63,
    "min_oos_days": 30,
    "primary_metric": "total_annual_pct",
    "slippage_pct": 0.05,
    "max_positions": 8,
    "price_limit_pct": None,
    "max_gap_pct": grid.MAIN_GAP_CAP * 100.0,
    "sampler": "auto",
    "n_trials": 24,
    "seed": 42,
    "startup_trials": 8,
    # 参数高原 / 参数搜索同样支持移网；默认关闭。
    "reanchor_mode": "none",
    "reanchor_days": 3,
    "reanchor_cooldown_days": 5,
}

DEFAULT_OPTIMIZE_PARAMS: dict[str, Any] = {
    **DEFAULT_PLATEAU_PARAMS,
    "in_sample_ratio": 0.70,
    "min_oos_days": 30,
    "n_trials": 40,
    "seed": 42,
    "sampler": "tpe",
    "startup_trials": 8,
}

PRIMARY_METRIC_ALIASES = {
    "annual_pct": "total_annual_pct",
    "annual_return_pct": "total_annual_pct",
    "annualized_pct": "total_annual_pct",
    "cagr_pct": "total_annual_pct",
}
ALLOWED_PRIMARY_METRICS = tuple(metrics.METRIC_KEYS) + tuple(metrics.EXTRA_KEYS)


class BacktestError(ValueError):
    """参数或行情不满足回测条件。"""


class InsufficientDataError(BacktestError):
    """5 分钟或日线历史不足。"""


# ---------------------------------------------------------------------------
# 参数校验
# ---------------------------------------------------------------------------

def _mapping(params: Mapping[str, Any] | None) -> Mapping[str, Any]:
    if params is None:
        return {}
    if not isinstance(params, Mapping):
        raise BacktestError(f"参数必须是 dict/Mapping，收到：{type(params).__name__}")
    return params


def _number(
    params: Mapping[str, Any],
    key: str,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    raw = params.get(key, default)
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise BacktestError(f"参数 {key} 必须是数字，收到：{raw!r}") from exc
    if not math.isfinite(value):
        raise BacktestError(f"参数 {key} 必须是有限数字")
    if minimum is not None and value < minimum:
        raise BacktestError(f"参数 {key} 不能小于 {minimum}，收到：{value}")
    if maximum is not None and value > maximum:
        raise BacktestError(f"参数 {key} 不能大于 {maximum}，收到：{value}")
    return value


def _integer(
    params: Mapping[str, Any],
    key: str,
    default: int,
    *,
    minimum: int | None = None,
    maximum: int | None = None,
) -> int:
    raw = params.get(key, default)
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise BacktestError(f"参数 {key} 必须是整数，收到：{raw!r}") from exc
    if minimum is not None and value < minimum:
        raise BacktestError(f"参数 {key} 不能小于 {minimum}，收到：{value}")
    if maximum is not None and value > maximum:
        raise BacktestError(f"参数 {key} 不能大于 {maximum}，收到：{value}")
    return value


def _optional_date(params: Mapping[str, Any], key: str) -> str | None:
    raw = params.get(key)
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if not _DATE_RE.match(text):
        raise BacktestError(f"参数 {key} 必须是 YYYY-MM-DD，收到：{raw!r}")
    return text


def _float_list(raw: Any, key: str) -> list[float]:
    if isinstance(raw, (str, bytes)) or not isinstance(raw, Iterable):
        raise BacktestError(f"参数 {key} 必须是数字数组")
    values: list[float] = []
    for item in raw:
        try:
            value = float(item)
        except (TypeError, ValueError) as exc:
            raise BacktestError(f"参数 {key} 含非数字项：{item!r}") from exc
        if not math.isfinite(value):
            raise BacktestError(f"参数 {key} 含非有限数字")
        values.append(value)
    if not values:
        raise BacktestError(f"参数 {key} 不能为空")
    return sorted(set(values))


def _fee_from(params: Mapping[str, Any], default: float) -> float:
    if "fee" in params:
        raw = params["fee"]
    elif "fee_pct" in params:
        raw = params["fee_pct"]
    else:
        raw = default
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise BacktestError(f"参数 fee 必须是数字，收到：{raw!r}") from exc
    if not math.isfinite(value) or value < 0:
        raise BacktestError("参数 fee 必须是非负有限数字")
    return value


def _optional_number(
    params: Mapping[str, Any],
    key: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float | None:
    raw = params.get(key)
    if raw is None or raw == "":
        return None
    return _number(params, key, 0.0, minimum=minimum, maximum=maximum)


def _bool_param(raw: Mapping[str, Any], key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


def _reanchor_params(
    params: Mapping[str, Any], *, lower: float | None, upper: float | None
) -> dict[str, Any]:
    """校验移网模式 / 触发天数 / 冷却天数，并执行与手动区间的互斥规则。"""
    raw_mode = params.get("reanchor_mode", "none")
    mode = str(raw_mode if raw_mode is not None else "none").strip().lower()
    if mode not in _REANCHOR_MODES:
        raise BacktestError(
            "移网模式（reanchor_mode）只能是 none（静态单次建网）或 breakout"
            f"（连续脱离区间滚动再锚定），收到：{raw_mode!r}"
        )
    days = _integer(
        params, "reanchor_days", DEFAULT_RUN_PARAMS["reanchor_days"],
        minimum=1, maximum=30,
    )
    cooldown = _integer(
        params, "reanchor_cooldown_days", DEFAULT_RUN_PARAMS["reanchor_cooldown_days"],
        minimum=0, maximum=60,
    )
    if mode == "breakout" and (lower is not None or upper is not None):
        raise BacktestError(
            "动态移网模式下请留空区间上下限，由 band_mode 滚动重算"
        )
    return {
        "reanchor_mode": mode,
        "reanchor_days": days,
        "reanchor_cooldown_days": cooldown,
    }


def _common_params(params: Mapping[str, Any]) -> dict[str, Any]:
    lower = _optional_number(params, "lower", minimum=0.001)
    upper = _optional_number(params, "upper", minimum=0.001)
    if lower is not None and upper is not None and upper <= lower:
        raise BacktestError(f"网格上限（{upper}）必须大于下限（{lower}）")
    single_lot = _bool_param(params, "single_lot", False)
    raw_cap = params.get("capital")
    if single_lot and (raw_cap is None or raw_cap == "" or float(raw_cap or 0) <= 0):
        capital = 0.0
    else:
        capital = _number(params, "capital", DEFAULT_RUN_PARAMS["capital"], minimum=1.0)
    default_max_pos = 0 if (single_lot and params.get("max_positions") is None) else DEFAULT_RUN_PARAMS["max_positions"]
    reanchor = _reanchor_params(params, lower=lower, upper=upper)
    return {
        "capital": capital,
        "fee": _fee_from(params, DEFAULT_RUN_PARAMS["fee"]),
        "min_fee": _number(params, "min_fee", DEFAULT_RUN_PARAMS["min_fee"], minimum=0.0),
        "slippage_pct": _number(
            params, "slippage_pct", DEFAULT_RUN_PARAMS["slippage_pct"],
            minimum=0.0, maximum=10.0,
        ),
        "max_positions": _integer(
            params, "max_positions", default_max_pos, minimum=0
        ),
        # None/空串 = 按标的代码自动推导；0 是关闭规则的合法显式值。
        "price_limit_pct": _optional_number(
            params, "price_limit_pct", minimum=0.0, maximum=50.0
        ),
        "stamp_tax_pct": _optional_number(params, "stamp_tax_pct", minimum=0.0, maximum=1.0),
        "transfer_fee_pct": _optional_number(params, "transfer_fee_pct", minimum=0.0, maximum=1.0),
        "lower": lower,
        "upper": upper,
        "band_mode": str(params.get("band_mode") or "60d_hl").strip().lower(),
        "max_gap_pct": _number(
            params,
            "max_gap_pct",
            DEFAULT_RUN_PARAMS["max_gap_pct"],
            minimum=0.0,
            maximum=100.0,
        ),
        "single_lot": single_lot,
        "auto_base_position": _bool_param(params, "auto_base_position", False),
        **reanchor,
    }


def resolve_run_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """校验并补全单次回测参数。"""
    raw = _mapping(params)
    out = _common_params(raw)
    granularity = str(raw.get("equity_granularity") or "daily").strip().lower()
    if granularity not in {"daily", "5m"}:
        raise BacktestError(f"equity_granularity 只能是 'daily' 或 '5m'，收到：{granularity!r}")
    out.update(
        {
            "k": _number(raw, "k", DEFAULT_RUN_PARAMS["k"], minimum=0.05, maximum=5.0),
            "stop_loss_pct": _number(
                raw, "stop_loss_pct", DEFAULT_RUN_PARAMS["stop_loss_pct"],
                minimum=0.0, maximum=50.0,
            ),
            "equity_granularity": granularity,
            "start": _optional_date(raw, "start"),
            "end": _optional_date(raw, "end"),
        }
    )
    if out["start"] and out["end"] and out["start"] > out["end"]:
        raise BacktestError(f"start（{out['start']}）不能晚于 end（{out['end']}）")
    return out


def k_values(start: float = 0.5, end: float = 1.5, step: float = 0.05) -> list[float]:
    """生成 K 扫描序列（含端点，至少 2 个值）。"""
    if step <= 0:
        raise BacktestError("K 步长必须大于 0")
    if end < start:
        raise BacktestError("K 结束值不能小于开始值")
    values: list[float] = []
    current = float(start)
    guard = 0
    while current <= end + 1e-9:
        value = round(current, 6)
        if value not in values:
            values.append(value)
        guard += 1
        if guard > K_MAX_POINTS:
            raise BacktestError(f"K 扫描点过多（超过 {K_MAX_POINTS} 个），请增大步长")
        current += step
    if len(values) < 2:
        raise BacktestError("K 扫描至少需要两个值")
    return values


def resolve_plateau_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """校验并补全参数高原配置。"""
    raw = _mapping(params)
    out = _common_params(raw)
    out.update(
        {
            "k_start": _number(raw, "k_start", DEFAULT_PLATEAU_PARAMS["k_start"], minimum=0.05),
            "k_end": _number(raw, "k_end", DEFAULT_PLATEAU_PARAMS["k_end"], minimum=0.05),
            "k_step": _number(raw, "k_step", DEFAULT_PLATEAU_PARAMS["k_step"], minimum=0.001),
            "window_days": _integer(
                raw, "window_days", DEFAULT_PLATEAU_PARAMS["window_days"],
                minimum=20, maximum=1000,
            ),
            "in_sample_ratio": _number(
                raw, "in_sample_ratio", DEFAULT_PLATEAU_PARAMS["in_sample_ratio"],
                minimum=0.1, maximum=0.95,
            ),
            "final_blind_days": _integer(
                raw, "final_blind_days", DEFAULT_PLATEAU_PARAMS["final_blind_days"],
                minimum=0, maximum=1000,
            ),
            "min_oos_days": _integer(
                raw, "min_oos_days", DEFAULT_PLATEAU_PARAMS["min_oos_days"],
                minimum=0, maximum=100_000,
            ),
            "primary_metric": str(
                raw.get("primary_metric", DEFAULT_PLATEAU_PARAMS["primary_metric"])
            ).strip(),
            "stop_losses": _float_list(
                raw.get("stop_losses", DEFAULT_PLATEAU_PARAMS["stop_losses"]),
                "stop_losses",
            ),
            "start": _optional_date(raw, "start"),
            "end": _optional_date(raw, "end"),
        }
    )
    out["primary_metric"] = PRIMARY_METRIC_ALIASES.get(
        out["primary_metric"], out["primary_metric"]
    )
    if out["primary_metric"] not in ALLOWED_PRIMARY_METRICS:
        raise BacktestError(
            f"不支持的 primary_metric：{out['primary_metric']}；"
            f"可选：{', '.join(ALLOWED_PRIMARY_METRICS)}；"
            "annual_pct / annualized_pct / cagr_pct 会映射为 total_annual_pct"
        )
    for stop in out["stop_losses"]:
        if stop < 0 or stop > 50:
            raise BacktestError(f"破网止损必须在 0~50% 之间，收到：{stop}")
    in_sample_days = round(out["window_days"] * out["in_sample_ratio"])
    oos_days = out["window_days"] - in_sample_days
    if in_sample_days <= 0 or oos_days <= 0:
        raise BacktestError("窗口切分结果不合法：样本内/样本外天数必须大于 0")
    out["in_sample_days"] = in_sample_days
    out["oos_days"] = oos_days
    out["k_values"] = k_values(out["k_start"], out["k_end"], out["k_step"])
    plateau_sampler = str(
        raw.get("sampler", DEFAULT_PLATEAU_PARAMS["sampler"])
    ).strip().lower()
    if plateau_sampler not in {"auto", "grid", "tpe"}:
        raise BacktestError(
            f"参数高原不支持的 sampler：{plateau_sampler}；"
            f"可选：auto（≤{AUTO_GRID_MAX_POINTS} 组合自动穷举，否则 TPE）、grid（穷举热力图）、tpe（贝叶斯采样）"
        )
    out["sampler"] = plateau_sampler
    space_points = len(out["k_values"]) * len(out["stop_losses"])
    out["effective_sampler"] = (
        "grid"
        if plateau_sampler == "grid"
        or (plateau_sampler == "auto" and space_points <= AUTO_GRID_MAX_POINTS)
        else "tpe"
    )
    out["n_trials"] = _integer(
        raw, "n_trials", DEFAULT_PLATEAU_PARAMS["n_trials"], minimum=1, maximum=500
    )
    out["seed"] = _integer(
        raw, "seed", DEFAULT_PLATEAU_PARAMS["seed"], minimum=0, maximum=2_147_483_647
    )
    out["startup_trials"] = _integer(
        raw, "startup_trials", DEFAULT_PLATEAU_PARAMS["startup_trials"],
        minimum=1, maximum=200,
    )
    if out["start"] and out["end"] and out["start"] > out["end"]:
        raise BacktestError(f"start（{out['start']}）不能晚于 end（{out['end']}）")
    return out


def resolve_optimize_params(params: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """校验并补全参数搜索配置（复用参数高原的 K / 止损空间）。"""
    raw = _mapping(params)
    out = resolve_plateau_params(raw)
    sampler = str(raw.get("sampler", DEFAULT_OPTIMIZE_PARAMS["sampler"])).strip().lower()
    if sampler not in {"tpe", "grid"}:
        raise BacktestError(f"不支持的 sampler：{sampler}；可选：tpe（贝叶斯）、grid（穷举）")
    out.update(
        {
            "n_trials": _integer(
                raw, "n_trials", DEFAULT_OPTIMIZE_PARAMS["n_trials"],
                minimum=1, maximum=500,
            ),
            "seed": _integer(
                raw, "seed", DEFAULT_OPTIMIZE_PARAMS["seed"],
                minimum=0, maximum=2_147_483_647,
            ),
            "sampler": sampler,
            "effective_sampler": sampler,
            "startup_trials": _integer(
                raw, "startup_trials", DEFAULT_OPTIMIZE_PARAMS["startup_trials"],
                minimum=1, maximum=200,
            ),
            "compare_grid": _bool_param(raw, "compare_grid", True),
        }
    )
    return out
