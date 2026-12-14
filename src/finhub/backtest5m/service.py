"""5 分钟回测编排：单次回测与参数高原。

不 import ``finhub.core`` / ``finhub.services`` / ``finhub.sources``。
行情只从 :mod:`finhub.backtest5m.data` 读取本地 SQLite。

无未来函数约定：

- 单次回测：网格区间 / ATR 只用**测试窗开始日之前**的日线；
- 参数高原：每个滚动窗口的样本内网格只用样本内开始日之前的日线，
  样本外网格只用样本外开始日之前的日线，最终盲测网格只用盲测开始日
  之前的日线；样本内与样本外区间不重叠。
"""
from __future__ import annotations

import atexit
import copy
import json
import math
import os
import re
import statistics
import threading
from bisect import bisect_left
from collections import OrderedDict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from . import data, engine, grid, metrics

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
# 交易规则解析只校验「交易所前缀 + 6 位数字」，不要求行情缓存覆盖该标的。
# ``/backtest5m/trade-rules`` 与冒烟脚本用它验证板块推导，不需要 5 分钟数据。
_TRADE_RULE_CODE_RE = re.compile(
    r"^(?:(?P<prefix1>sh|sz|bj)[.\-]?)?(?P<digits>\d{6})(?:[.\-]?(?P<prefix2>sh|sz|bj))?$"
)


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


_REANCHOR_MODES = frozenset({"none", "breakout"})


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


def _bool_param(raw: Mapping[str, Any], key: str, default: bool) -> bool:
    value = raw.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return bool(value)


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


# ---------------------------------------------------------------------------
# 进程内有界结果缓存（按标的 SQLite 水位指纹自动失效）
# ---------------------------------------------------------------------------

_RESULT_CACHE_LOCK = threading.Lock()
_RESULT_CACHE: OrderedDict[str, str] = OrderedDict()
_SERIES_CACHE_LOCK = threading.Lock()
_SERIES_CACHE: OrderedDict[tuple[Any, ...], tuple[Any, ...]] = OrderedDict()


def clear_result_cache() -> None:
    """清空进程内重计算结果缓存与已打包行情缓存（供测试或运维调用）。"""
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE.clear()
    with _SERIES_CACHE_LOCK:
        _SERIES_CACHE.clear()


def _result_cache_key(
    kind: str,
    code: str,
    config: Mapping[str, Any],
    *,
    path: str | None = None,
    watermark: tuple[Any, ...] | None = None,
) -> str | None:
    try:
        normalized = data.normalize_code(code)
        if watermark is None:
            watermark = data.code_watermark(normalized, path=path)
    except Exception:  # noqa: BLE001 - 缓存缺失或代码非法时不走缓存，让主流程报原错
        return None
    canonical = json.dumps(
        {"kind": kind, "code": normalized, "watermark": watermark, "config": config},
        sort_keys=True,
        ensure_ascii=True,
        default=str,
    )
    return canonical


def _cache_get(key: str | None) -> dict[str, Any] | None:
    if not key:
        return None
    with _RESULT_CACHE_LOCK:
        raw_json = _RESULT_CACHE.get(key)
        if raw_json is None:
            return None
        _RESULT_CACHE.move_to_end(key)
    cloned = json.loads(raw_json)
    if isinstance(cloned.get("summary"), dict):
        cloned["summary"]["cache_hit"] = True
    return cloned


def _cache_put(key: str | None, payload: dict[str, Any]) -> None:
    if not key:
        return
    try:
        raw_json = json.dumps(payload, allow_nan=False, ensure_ascii=False)
    except ValueError:
        raw_json = json.dumps(_jsonable(payload), allow_nan=False, ensure_ascii=False)
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE[key] = raw_json
        _RESULT_CACHE.move_to_end(key)
        while len(_RESULT_CACHE) > RESULT_CACHE_MAX_ENTRIES:
            _RESULT_CACHE.popitem(last=False)


def _series_cache_get(key: tuple[Any, ...] | None) -> tuple[Any, ...] | None:
    if key is None:
        return None
    with _SERIES_CACHE_LOCK:
        hit = _SERIES_CACHE.get(key)
        if hit is not None:
            _SERIES_CACHE.move_to_end(key)
        return hit


def _series_cache_put(key: tuple[Any, ...] | None, value: tuple[Any, ...]) -> None:
    if key is None:
        return
    with _SERIES_CACHE_LOCK:
        _SERIES_CACHE[key] = value
        _SERIES_CACHE.move_to_end(key)
        while len(_SERIES_CACHE) > SERIES_CACHE_MAX_ENTRIES:
            _SERIES_CACHE.popitem(last=False)


def peek_plateau_cache(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
) -> dict[str, Any] | None:
    """只读探测参数高原结果缓存，供路由层在抢重计算锁之前实现毫秒级命中。"""
    try:
        config = resolve_plateau_params(params)
        normalized = data.normalize_code(code)
        trade_rules = _effective_trade_rules(normalized, config)
        _apply_resolved_trade_rules(config, trade_rules)
    except ValueError:
        return None
    key = _result_cache_key("plateau", normalized, config, path=path)
    return _cache_get(key)


def peek_optimize_cache(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
) -> dict[str, Any] | None:
    """只读探测参数搜索结果缓存，供路由层在抢重计算锁之前实现毫秒级命中。"""
    try:
        config = resolve_optimize_params(params)
        normalized = data.normalize_code(code)
        trade_rules = _effective_trade_rules(normalized, config)
        _apply_resolved_trade_rules(config, trade_rules)
    except ValueError:
        return None
    key = _result_cache_key("optimize", normalized, config, path=path)
    return _cache_get(key)


# ---------------------------------------------------------------------------
# 行情载入与无未来函数上下文
# ---------------------------------------------------------------------------

def _load_series(
    code: str,
    *,
    start: str | None,
    end: str | None,
    path: str | None,
) -> tuple[str, list[dict], list[dict], str, str]:
    normalized = data.normalize_code(code)
    bars_5m, adjustflag_5m = data.load_bars_with_adjustflag(
        normalized, "5", start, end, path=path
    )
    if not bars_5m:
        span = f"{start or '最早'} ~ {end or '最新'}"
        raise InsufficientDataError(
            f"{normalized} 在 {span} 没有 5 分钟数据；"
            f"已缓存标的：{', '.join(data.list_available_codes(min_bars=0, path=path)[:20]) or '无'}"
        )
    if len(bars_5m) < MIN_BARS_5M:
        raise InsufficientDataError(
            f"{normalized} 的 5 分钟历史仅 {len(bars_5m)} 根，至少需要 {MIN_BARS_5M} 根"
            f"（约 42 个交易日）。可用 FINHUB_INTRADAY_CACHE 指定缓存；"
            f"当前缓存中达到 {MIN_BARS_5M} 根的标的："
            f"{', '.join(data.list_available_codes(path=path)[:20]) or '无'}"
        )
    daily, adjustflag_daily = data.load_bars_with_adjustflag(
        normalized, "d", None, None, path=path
    )
    if not daily:
        raise InsufficientDataError(
            f"{normalized} 没有日线数据，无法在不用未来数据的情况下计算区间 / ATR"
        )
    return normalized, bars_5m, daily, adjustflag_5m, adjustflag_daily


def _daily_before(
    daily: list[dict], day: str, daily_days: list[str] | None = None
) -> list[dict]:
    if daily_days is not None:
        return daily[: bisect_left(daily_days, day)]
    return [bar for bar in daily if str(bar["trading_day"]) < day]


def _daily_day_index(daily: list[dict]) -> list[str]:
    return [str(bar["trading_day"]) for bar in daily]


def _trim_bars_for_daily_context(
    bars_5m: list[dict],
    daily_days: list[str],
    *,
    explicit_start: str | None,
    preferred_context: int = RANGE_CONTEXT_MIN,
    min_context: int = DAILY_CONTEXT_MIN,
    preserve_min_bars: int = 0,
) -> list[dict]:
    """未显式指定 start 时，若开头 5m 日期缺少前置日线，则后移起点至满足前置日线的首个交易日。"""
    if explicit_start is not None or not bars_5m or not daily_days:
        return bars_5m
    first_day = str(bars_5m[0]["trading_day"])
    if bisect_left(daily_days, first_day) >= preferred_context:
        return bars_5m
    days_5m = _trading_days(bars_5m)
    for target in (preferred_context, min_context):
        eligible = next(
            (day for day in days_5m if bisect_left(daily_days, day) >= target),
            None,
        )
        if eligible and eligible > first_day:
            trimmed = [bar for bar in bars_5m if str(bar["trading_day"]) >= eligible]
            if len(trimmed) >= preserve_min_bars:
                return trimmed
    return bars_5m


def _grid_signature(grid_dict: dict) -> tuple[Any, ...]:
    """网格结构签名：用于零误差去重（不同 k 被成本门槛或 tick 截断成完全相同网格时复用）。"""
    return (
        tuple(grid_dict["levels"]),
        int(grid_dict["shares_per_grid"]),
        float(grid_dict["capital"]),
        round(float(grid_dict["gap_pct"]), 8),
    )


def _effective_stop_key_min_price(
    grid_dict: dict,
    stop: float,
    min_price: float,
    reanchor_mode: str,
) -> float:
    stop_val = float(stop)
    if stop_val <= 0.0 or reanchor_mode == "breakout":
        return 0.0 if stop_val <= 0.0 else stop_val
    levels = grid_dict.get("levels") or ()
    if not levels:
        return stop_val
    stop_price = float(levels[0]) * (1.0 - stop_val / 100.0)
    if stop_price < min_price - 1e-12:
        return 0.0
    return stop_val


def _effective_stop_key(
    grid_dict: dict,
    stop: float,
    prepared: engine.PreparedBars,
    reanchor_mode: str,
) -> float:
    """止损等价类键：静态网格下窗口最低价从未触及止损线时与 stop=0 100% 等价。"""
    return _effective_stop_key_min_price(
        grid_dict, stop, prepared.min_price, reanchor_mode
    )


def _trading_days(bars: list[dict]) -> list[str]:
    return sorted({str(bar["trading_day"]) for bar in bars})


def _group_bars(bars: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for bar in bars:
        grouped.setdefault(str(bar["trading_day"]), []).append(bar)
    return grouped


def _flatten(grouped: dict[str, list[dict]], days: list[str]) -> list[dict]:
    return [bar for day in days for bar in grouped.get(day, [])]


def _stock_board(digits: str) -> str:
    """按 6 位数字代码推断股票板块；无法识别时返回 ``main``。

    这里只用于「可观测性」与冒烟断言，涨跌停阈值仍由
    :func:`_instrument_trade_rules` 决定。未知代码（如 ``999999``）显式降级为
    主板 ``main``（``board_detected=False``），不会静默返回 ``None`` 或关闭规则。
    """
    if digits.startswith("30"):
        return "chinext"
    if digits.startswith("68"):
        return "star"
    if digits.startswith(("4", "8", "92")):
        return "bse"
    return "main"


def _board_detected(digits: str) -> bool:
    """代码前缀是否属于已知 A 股板块；用于暴露未知代码的降级行为。"""
    if not digits:
        return False
    return digits.startswith(
        (
            "60", "00",  # 沪深主板
            "30",        # 创业板
            "68",        # 科创板
            "4", "8", "92",  # 北交所
            "51", "52", "56", "58", "15", "16",  # ETF
            "11", "12",  # 可转债
        )
    )


def _instrument_trade_rules(code: str) -> dict[str, Any]:
    """按标的代码推断真实 A 股交易规则（印花税、每边过户费、最小变动价位、手数、T+0/T+1）。"""
    raw = str(code or "").strip().lower()
    if "." in raw:
        _exch, digits = raw.split(".", 1)
    else:
        digits = raw
    digits = "".join(ch for ch in digits if ch.isdigit())
    if digits.startswith(("51", "52", "56", "58", "15", "16")):
        return {
            "asset": "etf",
            "board": "star_etf" if digits.startswith("588") else "etf",
            "board_detected": _board_detected(digits),
            "stamp_tax_rate": 0.0,
            "transfer_fee_pct": 0.0,
            "tick_size": 0.001,
            "lot_size": 100,
            "t_plus": 1,
            "default_limit_pct": 19.9 if digits.startswith("588") else 9.9,
        }
    if digits.startswith(("11", "12")):
        return {
            "asset": "cb",
            "board": "convertible_bond",
            "board_detected": _board_detected(digits),
            "stamp_tax_rate": 0.0,
            "transfer_fee_pct": 0.0,
            "tick_size": 0.001,
            "lot_size": 10,
            "t_plus": 0,
            "default_limit_pct": 19.9,
        }
    default_limit = (
        29.9
        if digits.startswith(("4", "8", "92"))
        else (19.9 if digits.startswith(("30", "68")) else 9.9)
    )
    return {
        "asset": "stock",
        "board": _stock_board(digits),
        "board_detected": _board_detected(digits),
        "stamp_tax_rate": engine.STAMP_TAX,
        "transfer_fee_pct": 0.001,
        "tick_size": 0.01,
        "lot_size": 100,
        "t_plus": 1,
        "default_limit_pct": default_limit,
    }


def _effective_trade_rules(code: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """合并标的默认规则与用户显式覆盖，并解析最终涨跌停阈值。"""
    rules = _instrument_trade_rules(code)
    if config.get("stamp_tax_pct") is not None:
        rules["stamp_tax_rate"] = float(config["stamp_tax_pct"]) / 100.0
    if config.get("transfer_fee_pct") is not None:
        rules["transfer_fee_pct"] = float(config["transfer_fee_pct"])
    configured_limit = config.get("price_limit_pct")
    # 未指定（None）时按标的板块自动推导；显式 0 仍表示关闭，不能被默认值覆盖。
    rules["price_limit_pct"] = float(
        rules["default_limit_pct"] if configured_limit is None else configured_limit
    )
    return rules


def _apply_resolved_trade_rules(
    config: dict[str, Any], trade_rules: Mapping[str, Any]
) -> None:
    """把按标的解析后的涨跌停阈值写回配置，供回测与响应复用。"""
    config["price_limit_pct"] = float(trade_rules["price_limit_pct"])


def _reanchor_grid_params(
    config: Mapping[str, Any],
    trade_rules: Mapping[str, Any],
    *,
    k: float,
) -> dict[str, Any]:
    """构造滚动再锚定时复用原 k / 费率 / 手数 / 区间算法的建网参数。"""
    return {
        "k": float(k),
        "fee_pct": float(config["fee"]),
        "min_fee": float(config["min_fee"]),
        "slippage_pct": float(config["slippage_pct"]),
        "stamp_tax_rate": float(trade_rules["stamp_tax_rate"]),
        "transfer_fee_pct": float(trade_rules["transfer_fee_pct"]),
        "tick_size": float(trade_rules["tick_size"]),
        "lot_size": int(trade_rules["lot_size"]),
        "single_lot": bool(config.get("single_lot", False)),
        "auto_capital": False,
        "band_mode": str(config.get("band_mode", "60d_hl")),
        "max_gap_pct": float(config.get("max_gap_pct", grid.MAIN_GAP_CAP * 100.0)),
    }


def _reanchor_engine_kwargs(
    config: Mapping[str, Any],
    trade_rules: Mapping[str, Any],
    daily: list[dict],
    *,
    k: float,
) -> dict[str, Any]:
    """静态模式零参数；``breakout`` 才把日线与建网参数传给引擎。"""
    if str(config.get("reanchor_mode") or "none") != "breakout":
        return {}
    return {
        "reanchor_mode": "breakout",
        "reanchor_days": int(config["reanchor_days"]),
        "reanchor_cooldown_days": int(config["reanchor_cooldown_days"]),
        "daily_bars": daily,
        "grid_builder_params": _reanchor_grid_params(config, trade_rules, k=k),
    }


def _resolved_trade_rules_payload(
    code: str,
    trade_rules: Mapping[str, Any],
    configured_limit: float | None,
) -> dict[str, Any]:
    """构造可在 API / 冒烟中观测的「解析后交易规则」快照。

    ``configured_limit`` 是用户原始输入（``None`` 表示未指定）。它必须与
    :func:`_apply_resolved_trade_rules` 之前的配置一致，否则无法区分「显式
    传了与板块默认相同的值」和「自动推导」。
    """
    return {
        "code": str(code),
        "asset": str(trade_rules["asset"]),
        "board": str(trade_rules["board"]),
        "board_detected": bool(trade_rules["board_detected"]),
        "price_limit_pct": float(trade_rules["price_limit_pct"]),
        "price_limit_source": (
            "board_default" if configured_limit is None else "explicit"
        ),
        "stamp_tax_pct": round(float(trade_rules["stamp_tax_rate"]) * 100.0, 6),
        "transfer_fee_pct": float(trade_rules["transfer_fee_pct"]),
        "tick_size": float(trade_rules["tick_size"]),
        "lot_size": int(trade_rules["lot_size"]),
        "t_plus": int(trade_rules["t_plus"]),
    }


def _canonical_trade_rule_code(code: str) -> str:
    """把 ``600000`` / ``sh600000`` / ``bj.830799`` 归一为可展示的代码。

    与 :func:`finhub.backtest5m.data.normalize_code` 不同，这里允许 ``bj``，
    因为交易规则推导不读取 5 分钟缓存，北交所也应可在冒烟中验证。
    """
    text = str(code or "").strip().lower()
    match = _TRADE_RULE_CODE_RE.match(text)
    if not match:
        raise BacktestError(
            f"证券代码格式错误：{code!r}；支持 600000 / sh600000 / sh.600000 / "
            "600000.SH / bj.830799"
        )
    digits = match.group("digits")
    prefix = match.group("prefix1") or match.group("prefix2")
    if prefix is None:
        prefix = data.infer_bare_prefix(digits)
    return f"{prefix}.{digits}"


def resolve_trade_rules(
    code: str, params: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """解析涨跌停/印花税/过户费等交易规则，不读取行情缓存。

    这是 ``/backtest5m/trade-rules`` 与部署冒烟的公共入口：即使本地没有该
    标的的 5 分钟数据，也能验证「按板块自动推导」口径。``params`` 只读取
    ``price_limit_pct`` / ``stamp_tax_pct`` / ``transfer_fee_pct``；其它字段
    被忽略，避免把完整回测参数误当交易规则配置。
    """
    config = _common_params(_mapping(params))
    canonical = _canonical_trade_rule_code(code)
    trade_rules = _effective_trade_rules(canonical, config)
    return _resolved_trade_rules_payload(
        canonical, trade_rules, config.get("price_limit_pct")
    )


_PLATEAU_EXEC_LOCK = threading.Lock()
_PLATEAU_EXECUTOR: ThreadPoolExecutor | None = None


def _get_plateau_executor() -> ThreadPoolExecutor:
    global _PLATEAU_EXECUTOR
    if _PLATEAU_EXECUTOR is None:
        with _PLATEAU_EXEC_LOCK:
            if _PLATEAU_EXECUTOR is None:
                pool = ThreadPoolExecutor(
                    max_workers=min(8, os.cpu_count() or 4),
                    thread_name_prefix="finhub-bt5m",
                )
                atexit.register(pool.shutdown, wait=False)
                _PLATEAU_EXECUTOR = pool
    return _PLATEAU_EXECUTOR


def _build_grid_for(
    daily_context: list[dict],
    *,
    capital: float,
    k: float,
    fee: float,
    min_fee: float,
    slippage: float,
    stamp_tax_rate: float = engine.STAMP_TAX,
    transfer_fee_pct: float = 0.0,
    tick_size: float = 0.001,
    lot_size: int = grid.LOT_SIZE,
    lower_override: float | None = None,
    upper_override: float | None = None,
    single_lot: bool = False,
    auto_capital: bool = False,
    band_mode: str = "60d_hl",
    max_gap_pct: float = grid.MAIN_GAP_CAP * 100,
    _context: dict | None = None,
) -> dict:
    if len(daily_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"窗口开始前的日线只有 {len(daily_context)} 根，"
            f"至少需要 {DAILY_CONTEXT_MIN} 根才能无未来函数地计算区间 / ATR"
        )
    return grid.build_grid(
        daily_context,
        capital=capital,
        k=k,
        fee_pct=fee,
        min_fee=min_fee,
        slippage_pct=slippage,
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
        tick_size=tick_size,
        lot_size=lot_size,
        lower_override=lower_override,
        upper_override=upper_override,
        single_lot=single_lot,
        auto_capital=auto_capital,
        band_mode=band_mode,
        max_gap_pct=max_gap_pct,
        _context=_context,
    )


def _grid_config(grid_dict: dict, *, include_levels: bool = True) -> dict:
    config = {
        "grid_lower": grid_dict["lower"],
        "grid_upper": grid_dict["upper"],
        "anchor_price": grid_dict["anchor_price"],
        "anchor_date": grid_dict["anchor_date"],
        "atr14": grid_dict["atr14"],
        "atr_pct": grid_dict["atr_pct"],
        "range_low": grid_dict["range_low"],
        "range_high": grid_dict["range_high"],
        "range_source": grid_dict["range_source"],
        "gap_pct": grid_dict["gap_pct"],
        "gap_target_pct": grid_dict["gap_target_pct"],
        "min_gap_pct": grid_dict["min_gap_pct"],
        "max_gap_pct": grid_dict.get("max_gap_pct"),
        "gap_capped": bool(grid_dict.get("gap_capped", False)),
        "levels_count": grid_dict["level_count"],
        "buy_levels": grid_dict["buy_levels"],
        "shares_per_grid": grid_dict["shares_per_grid"],
        "grid_cost": grid_dict["grid_cost"],
        "capital_required": grid_dict["capital_required"],
        "capital_utilization_pct": grid_dict["capital_utilization_pct"],
        "capital_constrained": grid_dict["capital_constrained"],
        "round_trip_cost_pct": grid_dict["round_trip_cost_pct"],
        "tick_size": grid_dict.get("tick_size"),
        "stamp_tax_rate": grid_dict.get("stamp_tax_rate"),
        "transfer_fee_pct": grid_dict.get("transfer_fee_pct"),
        "band_mode": grid_dict.get("band_mode"),
    }
    if include_levels:
        config["levels"] = list(grid_dict["levels"])
    return config


# ---------------------------------------------------------------------------
# JSON 安全
# ---------------------------------------------------------------------------

def _jsonable(value: Any) -> Any:
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return value


def _sanitize_json_inplace(value: Any) -> Any:
    """原地清洗非有限浮点为 None，避免大矩阵响应的递归浅/深拷贝分配开销。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, float):
                if not math.isfinite(item):
                    value[key] = None
            elif isinstance(item, dict):
                _sanitize_json_inplace(item)
            elif isinstance(item, list):
                _sanitize_json_inplace(item)
            elif isinstance(item, tuple):
                value[key] = _jsonable(item)
        return value
    if isinstance(value, list):
        for idx, item in enumerate(value):
            if isinstance(item, float):
                if not math.isfinite(item):
                    value[idx] = None
            elif isinstance(item, dict):
                _sanitize_json_inplace(item)
            elif isinstance(item, list):
                _sanitize_json_inplace(item)
            elif isinstance(item, tuple):
                value[idx] = _jsonable(item)
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, tuple):
        return _jsonable(value)
    return value


# ---------------------------------------------------------------------------
# 单次回测
# ---------------------------------------------------------------------------

def _quantstats_summary(equity_curve: list[dict]) -> dict[str, float] | None:
    """用 quantstats 计算统一口径指标（可选依赖；未安装/已禁用/数据不足返回 None）。

    仅覆盖与 quantstats 同义的字段：sharpe / sortino / calmar /
    max_drawdown_pct / total_annual_pct / volatility_pct。
    quantstats 默认按 252 个交易日年化，与 ``metrics.py`` 的 243 天口径不同，
    因此 ``summary.metrics_engine`` 会标记实际口径（quantstats / builtin）。
    """
    if not is_quantstats_enabled():
        return None
    try:
        import pandas as pd  # 延迟导入：可选依赖
        import quantstats as qs  # 延迟导入：可选依赖
    except Exception:
        return None
    returns = metrics.daily_returns(equity_curve)
    if len(returns) < 2:
        return None
    series = pd.Series(returns, dtype="float64")
    found: dict[str, float] = {}

    def capture(key: str, compute) -> None:
        try:
            value = float(compute())
        except Exception:
            return
        if math.isfinite(value):
            found[key] = value

    capture("sharpe", lambda: qs.stats.sharpe(series))
    capture("sortino", lambda: qs.stats.sortino(series))
    capture("calmar", lambda: qs.stats.calmar(series))
    capture(
        "max_drawdown_pct", lambda: abs(qs.stats.max_drawdown(series)) * 100.0
    )
    capture("total_annual_pct", lambda: qs.stats.cagr(series) * 100.0)
    capture("volatility_pct", lambda: qs.stats.volatility(series) * 100.0)
    return found or None


def _trade_payload(trade: dict) -> dict:
    item = dict(trade)
    stamp = str(item.get("timestamp") or "")
    item["date"] = item.get("trading_day") or stamp[:10]
    item["time"] = stamp[11:19] if len(stamp) > 10 else ""
    # 前端时间列优先读 datetime，避免只显示日期看不到 5 分钟时间
    item["datetime"] = stamp
    return item


def _compress_daily_equity(equity_curve: list[dict]) -> list[dict]:
    """按交易日保留每日最后一个权益点，大幅缩减响应体积，同时保留与逐 5m 曲线一致的日末净值。"""
    daily_points: list[dict] = []
    for point in equity_curve or []:
        day = str(point.get("trading_day") or point.get("date") or "")
        if not day:
            continue
        if daily_points and daily_points[-1].get("trading_day") == day:
            daily_points[-1] = point
        else:
            daily_points.append(point)
    return daily_points


def run_single(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
) -> dict:
    """单次 5 分钟回测。

    测试窗由 ``start`` / ``end`` 指定（缺省为缓存里全部 5 分钟数据）；
    网格区间与 ATR 只用测试窗开始日之前的日线计算。
    """
    config = resolve_run_params(params)
    normalized, bars_5m, daily, _adjustflag_5m, _adjustflag_daily = _load_series(
        code, start=config["start"], end=config["end"], path=path
    )

    effective_start = str(bars_5m[0]["trading_day"])
    effective_end = str(bars_5m[-1]["trading_day"])
    # 新股/次新股的 5m 缓存可能从上市首日开始，此时没有“窗口前日线”。
    # 默认全部缓存时，自动把测试起点后移到有 60 个交易日前置日线的第一天；
    # 用户显式指定 start 时不改，继续返回明确错误。
    if config["start"] is None:
        daily_days = sorted({str(day) for day in _trading_days(daily)})
        eligible = [day for day in _trading_days(bars_5m)
                    if sum(1 for item in daily_days if item < day) >= RANGE_CONTEXT_MIN]
        if eligible and eligible[0] > effective_start:
            effective_start = eligible[0]
            bars_5m = [bar for bar in bars_5m
                       if str(bar["trading_day"]) >= effective_start]
    daily_context = _daily_before(daily, effective_start)
    if len(daily_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"测试窗（{effective_start}）之前的日线仅 {len(daily_context)} 根，"
            f"至少需要 {DAILY_CONTEXT_MIN} 根；无法在不用未来数据的情况下计算区间 / ATR。"
            f"请让日线缓存向前多覆盖至少 {DAILY_CONTEXT_MIN} 个交易日。"
        )

    trade_rules = _effective_trade_rules(normalized, config)
    # 在写回解析值之前保留用户原始输入，供 resolved.price_limit_source 区分
    # 「显式 5.0」与「板块默认恰好也是 5.0」。
    configured_limit = config.get("price_limit_pct")
    _apply_resolved_trade_rules(config, trade_rules)
    grid_dict = _build_grid_for(
        daily_context,
        capital=config["capital"],
        k=config["k"],
        fee=config["fee"],
        min_fee=config["min_fee"],
        slippage=config["slippage_pct"],
        stamp_tax_rate=trade_rules["stamp_tax_rate"],
        transfer_fee_pct=trade_rules["transfer_fee_pct"],
        tick_size=trade_rules["tick_size"],
        lot_size=trade_rules["lot_size"],
        lower_override=config.get("lower"),
        upper_override=config.get("upper"),
        single_lot=config.get("single_lot", False),
        auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
        band_mode=config.get("band_mode", "60d_hl"),
        max_gap_pct=config["max_gap_pct"],
    )
    if grid_dict["shares_per_grid"] <= 0:
        raise BacktestError(
            f"主网格每格资金不足一手（100 股）约需 "
            f"{grid_dict['anchor_price'] * 100:.0f} 元/格，请增大总资金或换低价标的"
        )

    effective_capital = float(grid_dict["capital"])
    backtest = engine.run_backtest(
        bars_5m,
        grid_dict,
        config["fee"],
        config["min_fee"],
        init_position_pct=0.0,
        stop_loss_pct=config["stop_loss_pct"],
        slippage_pct=config["slippage_pct"],
        max_positions=config["max_positions"],
        price_limit_pct=config["price_limit_pct"],
        stamp_tax_rate=trade_rules["stamp_tax_rate"],
        transfer_fee_pct=trade_rules["transfer_fee_pct"],
        t_plus=trade_rules["t_plus"],
        auto_base_from_price=config.get("auto_base_position", False),
        **_reanchor_engine_kwargs(
            config, trade_rules, daily, k=float(config["k"])
        ),
    )
    summary = metrics.compute_metrics(backtest, effective_capital)
    summary.update(
        {
            "buy_count": backtest["buy_count"],
            "sell_count": backtest["sell_count"],
            "skipped_buys": backtest["skipped_buys"],
            "end_holding_qty": backtest["end_holding_qty"],
            "end_holding_value": backtest["end_holding_value"],
            "end_cash": backtest["end_cash"],
            "realized_pnl": backtest["realized_pnl"],
            "unrealized_pnl": backtest["unrealized_pnl"],
            "stop_triggered": backtest["stop_triggered"],
            "stop_date": backtest["stop_date"],
            "stop_fill_price": backtest["stop_fill_price"],
            "turnover": backtest["turnover"],
            # 费用拆解：按费率佣金 + 最低佣金补足差额 == 实收佣金；
            # total_fees 仍包含印花税与过户费，口径不变。
            "rate_commission": backtest["rate_commission"],
            "min_fee_surcharge": backtest["min_fee_surcharge"],
            "min_fee_trades": backtest["min_fee_trades"],
            "min_fee_surcharge_pct": backtest["min_fee_surcharge_pct"],
            # 移网诊断：静态模式恒为 0 / 0.0 / 0.0 / []，向后兼容旧响应。
            "reanchor_count": backtest["reanchor_count"],
            "reanchor_fees": backtest["reanchor_fees"],
            "reanchor_turnover": backtest["reanchor_turnover"],
            "reanchor_events": backtest["reanchor_events"],
        }
    )
    qs_summary = _quantstats_summary(backtest["equity_curve"])
    if qs_summary:
        summary.update(qs_summary)
        summary["metrics_engine"] = "quantstats"
    else:
        summary["metrics_engine"] = "builtin"
    # 兼容不同前端字段名：年化收益与止损次数
    for alias in (
        "annual_pct",
        "annual_return_pct",
        "annualized_pct",
        "cagr_pct",
    ):
        summary[alias] = summary["total_annual_pct"]
    summary["stop_loss_count"] = summary["stop_count"]

    context = {
        "code": normalized,
        "name": normalized,
        "source": "sqlite",
        "start": effective_start,
        "end": effective_end,
        "bars_5m": len(bars_5m),
        "trading_days": len(_trading_days(bars_5m)),
        "bars_daily": len(daily),
        "daily_context_bars": len(daily_context),
        "daily_context_start": str(daily_context[0]["trading_day"]),
        "daily_context_end": str(daily_context[-1]["trading_day"]),
        "anchor_date": grid_dict["anchor_date"],
        "anchor_price": grid_dict["anchor_price"],
        "atr14": grid_dict["atr14"],
        "atr_pct": grid_dict["atr_pct"],
        "range_low": grid_dict["range_low"],
        "range_high": grid_dict["range_high"],
        "range_source": grid_dict["range_source"],
        "min_bars_5m": MIN_BARS_5M,
        "price_limit_pct": config["price_limit_pct"],
        "limit_locked_bars": backtest["limit_locked_bars"],
        "limit_locked_days": backtest["limit_locked_days"],
        "reanchor_mode": config["reanchor_mode"],
        "reanchor_days": config["reanchor_days"],
        "reanchor_cooldown_days": config["reanchor_cooldown_days"],
        "reanchor_count": backtest["reanchor_count"],
        "reanchor_fees": backtest["reanchor_fees"],
        "reanchor_turnover": backtest["reanchor_turnover"],
        "lookahead_free": True,
    }
    output_config = {
        **config,
        "code": normalized,
        "start": effective_start,
        "end": effective_end,
        "daily_context_end": str(daily_context[-1]["trading_day"]),
        "lookahead_free": True,
        **_grid_config(grid_dict),
    }
    equity_out = (
        backtest["equity_curve"]
        if config.get("equity_granularity") == "5m"
        else _compress_daily_equity(backtest["equity_curve"])
    )
    return _jsonable(
        {
            "context": context,
            "config": output_config,
            "resolved": _resolved_trade_rules_payload(
                normalized, trade_rules, configured_limit
            ),
            "summary": summary,
            "equity": equity_out,
            "trades": [_trade_payload(item) for item in backtest["trades"]],
        }
    )


# ---------------------------------------------------------------------------
# 参数高原
# ---------------------------------------------------------------------------

def _metric_number(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) else 0.0


def _select_plateau(
    fold_metrics: dict[tuple[float, float], dict],
    k_values_list: list[float],
    stop_losses: list[float],
    primary_metric: str,
) -> tuple[float, float, float]:
    """旧 intraday_research 的邻域平滑选参：先按 K 相邻 3 点平滑，再取最优。"""
    lower_is_better = primary_metric in metrics.LOWER_IS_BETTER
    best: tuple[float, float, float] | None = None
    for stop in stop_losses:
        available = [
            (k, fold_metrics[(k, stop)])
            for k in k_values_list
            if (k, stop) in fold_metrics
        ]
        if not available:
            continue
        raw = [_metric_number(item.get(primary_metric)) for _, item in available]
        smoothed: list[float] = []
        for index in range(len(raw)):
            window = raw[max(0, index - 1): min(len(raw), index + 2)]
            smoothed.append(statistics.mean(window))
        for index, score in enumerate(smoothed):
            candidate = (available[index][0], stop, score)
            if best is None:
                best = candidate
                continue
            if lower_is_better:
                better = score < best[2] or (
                    score == best[2]
                    and (stop < best[1] or (stop == best[1] and candidate[0] < best[0]))
                )
            else:
                better = score > best[2] or (
                    score == best[2]
                    and (stop < best[1] or (stop == best[1] and candidate[0] > best[0]))
                )
            if better:
                best = candidate
    if best is None:
        raise InsufficientDataError("滚动窗口内没有可用于选择的参数组合")
    return best


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _rolling_windows(
    total_days: int, in_sample_days: int, oos_days: int
) -> list[tuple[int, int, int, int]]:
    """生成 (is_start, is_end, oos_start, oos_end) 索引；步长等于样本外长度。"""
    windows: list[tuple[int, int, int, int]] = []
    start = 0
    while start + in_sample_days + oos_days <= total_days:
        windows.append(
            (
                start,
                start + in_sample_days,
                start + in_sample_days,
                start + in_sample_days + oos_days,
            )
        )
        start += oos_days
    return windows


def _blind_test(
    daily: list[dict],
    grouped: dict[str, list[dict]],
    blind_days: list[str],
    *,
    locked_k: float,
    locked_stop: float,
    config: dict,
    trade_rules: dict[str, Any] | None = None,
    daily_days: list[str] | None = None,
) -> dict | None:
    if not blind_days:
        return None
    trade_rules = trade_rules or {
        "stamp_tax_rate": engine.STAMP_TAX,
        "transfer_fee_pct": 0.0,
        "tick_size": 0.001,
        "lot_size": grid.LOT_SIZE,
        "t_plus": 1,
    }
    daily_context = _daily_before(daily, blind_days[0], daily_days)
    if len(daily_context) < DAILY_CONTEXT_MIN:
        return None
    try:
        grid_dict = _build_grid_for(
            daily_context,
            capital=config["capital"],
            k=locked_k,
            fee=config["fee"],
            min_fee=config["min_fee"],
            slippage=config["slippage_pct"],
            stamp_tax_rate=trade_rules["stamp_tax_rate"],
            transfer_fee_pct=trade_rules["transfer_fee_pct"],
            tick_size=trade_rules["tick_size"],
            lot_size=trade_rules["lot_size"],
            lower_override=config.get("lower"),
            upper_override=config.get("upper"),
            single_lot=config.get("single_lot", False),
            auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
            band_mode=config.get("band_mode", "60d_hl"),
            max_gap_pct=config["max_gap_pct"],
        )
    except (BacktestError, ValueError):
        return None
    if grid_dict["shares_per_grid"] <= 0:
        return None
    blind_bars = _flatten(grouped, blind_days)
    backtest = engine.run_backtest(
        engine.prepare_bars(blind_bars),
        grid_dict,
        config["fee"],
        config["min_fee"],
        stop_loss_pct=locked_stop,
        slippage_pct=config["slippage_pct"],
        max_positions=config["max_positions"],
        price_limit_pct=config["price_limit_pct"],
        stamp_tax_rate=trade_rules["stamp_tax_rate"],
        transfer_fee_pct=trade_rules["transfer_fee_pct"],
        t_plus=trade_rules["t_plus"],
        record_trades=False,
        daily_equity_only=True,
        auto_base_from_price=config.get("auto_base_position", False),
        **_reanchor_engine_kwargs(config, trade_rules, daily, k=float(locked_k)),
    )
    return {
        "start": blind_days[0],
        "end": blind_days[-1],
        "days": len(blind_days),
        "k": locked_k,
        "stop_loss": locked_stop,
        "gap_pct": grid_dict["gap_pct"],
        "capital_constrained": grid_dict["capital_constrained"],
        "daily_context_end": str(daily_context[-1]["trading_day"]),
        "metrics": metrics.compute_metrics(backtest, float(grid_dict["capital"])),
    }


def run_plateau(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
    use_cache: bool = True,
) -> dict:
    """滚动窗口参数高原：K × 破网止损扫描、样本外验证、锁定 + 盲测。"""
    config = resolve_plateau_params(params)
    normalized_probe = data.normalize_code(code)
    trade_rules = _effective_trade_rules(normalized_probe, config)
    _apply_resolved_trade_rules(config, trade_rules)

    _engine_c = engine._engine_c
    _can_fast_plateau = (
        config["reanchor_mode"] == "none"
        and engine.prepare_bars is engine._ORIG_PREPARE_BARS
        and engine.run_backtest is engine._ORIG_RUN_BACKTEST
        and data.load_bars_with_adjustflag is data._ORIG_LOAD_BARS_WITH_FLAG
        and data.load_raw_bars_with_adjustflag is data._ORIG_LOAD_RAW_BARS_WITH_FLAG
        and metrics.compute_metrics is metrics._ORIG_COMPUTE_METRICS
    )

    watermark: tuple[Any, ...] | None = None
    if use_cache or _can_fast_plateau:
        try:
            watermark = data.code_watermark(normalized_probe, path=path)
        except Exception:  # noqa: BLE001 - 缓存缺失或不可读时交由主加载流程报明确错误
            watermark = None

    cache_key = (
        _result_cache_key(
            "plateau", normalized_probe, config, path=path, watermark=watermark
        )
        if use_cache
        else None
    )
    if use_cache:
        cached_payload = _cache_get(cache_key)
        if cached_payload is not None:
            return cached_payload

    master_cap = None
    day_starts: tuple[int, ...] = ()
    day_ends: tuple[int, ...] = ()
    day_mins: tuple[float, ...] = ()
    bars_5m_count = 0
    grouped: dict[str, list[dict]] = {}

    if _can_fast_plateau:
        series_cache_key = (
            (normalized_probe, config["start"], config["end"], watermark)
            if watermark is not None
            else None
        )
        cached_series = _series_cache_get(series_cache_key)
        if cached_series is not None:
            (
                master_cap,
                days_tup,
                day_starts,
                day_ends,
                day_mins,
                adjustflag_5m,
                daily,
                adjustflag_daily,
                daily_days,
            ) = cached_series
            normalized = normalized_probe
            days = list(days_tup)
            bars_5m_count = int(day_ends[-1] - day_starts[0])
        else:
            raw_5m, adjustflag_5m, daily, adjustflag_daily = data.load_plateau_raw_bundle(
                normalized_probe,
                config["start"],
                config["end"],
                path=path,
                min_bars_5m=MIN_BARS_5M,
            )
            packed_raw = (
                _engine_c.pack_raw_rows_c(raw_5m)
                if raw_5m and len(raw_5m) >= MIN_BARS_5M
                else None
            )
            if packed_raw is not None and packed_raw[3] and packed_raw[3][-1] >= MIN_BARS_5M:
                master_cap, days_tup, day_starts, day_ends, day_mins = packed_raw
                if not daily:
                    raise InsufficientDataError(
                        f"{normalized_probe} 没有日线数据，无法在不用未来数据的情况下计算区间 / ATR"
                    )
                normalized = normalized_probe
                daily_days = _daily_day_index(daily)
                if config["start"] is None and days_tup and daily_days:
                    if bisect_left(daily_days, days_tup[0]) < DAILY_CONTEXT_MIN:
                        elig = next(
                            (
                                idx
                                for idx, d in enumerate(days_tup)
                                if bisect_left(daily_days, d) >= DAILY_CONTEXT_MIN
                            ),
                            None,
                        )
                        if elig is not None and elig > 0 and (day_ends[-1] - day_starts[elig]) >= MIN_BARS_5M:
                            days_tup = days_tup[elig:]
                            day_starts = day_starts[elig:]
                            day_ends = day_ends[elig:]
                            day_mins = day_mins[elig:]
                _series_cache_put(
                    series_cache_key,
                    (
                        master_cap,
                        days_tup,
                        day_starts,
                        day_ends,
                        day_mins,
                        adjustflag_5m,
                        daily,
                        adjustflag_daily,
                        daily_days,
                    ),
                )
                days = list(days_tup)
                bars_5m_count = int(day_ends[-1] - day_starts[0])
            else:
                master_cap = None

    if master_cap is None:
        normalized, bars_5m, daily, adjustflag_5m, adjustflag_daily = _load_series(
            code, start=config["start"], end=config["end"], path=path
        )
        daily_days = _daily_day_index(daily)
        bars_5m = _trim_bars_for_daily_context(
            bars_5m,
            daily_days,
            explicit_start=config["start"],
            preferred_context=DAILY_CONTEXT_MIN,
            min_context=DAILY_CONTEXT_MIN,
            preserve_min_bars=MIN_BARS_5M,
        )
        grouped = _group_bars(bars_5m)
        days = sorted(grouped)
        bars_5m_count = len(bars_5m)
    total_days = len(days)
    in_sample_days = config["in_sample_days"]
    oos_days = config["oos_days"]

    rolling_end = total_days - config["final_blind_days"]
    if rolling_end <= 0:
        raise InsufficientDataError(
            f"5 分钟历史只有 {total_days} 个交易日，不足以预留 "
            f"{config['final_blind_days']} 天最终盲测"
        )
    windows = _rolling_windows(rolling_end, in_sample_days, oos_days)
    if not windows:
        raise InsufficientDataError(
            f"5 分钟历史只有 {total_days} 个交易日，预留 {config['final_blind_days']} 天盲测后"
            f"不足以生成 {in_sample_days}+{oos_days} 天的滚动窗口"
        )
    planned_coverage = sum(end - start for _s, _e, start, end in windows)
    if planned_coverage < config["min_oos_days"]:
        raise InsufficientDataError(
            f"样本外覆盖不足：需要 {config['min_oos_days']} 个交易日，"
            f"当前滚动窗口仅 {planned_coverage} 个；请扩大 5 分钟历史或减小 min_oos_days"
        )

    k_list = config["k_values"]
    stop_losses = config["stop_losses"]
    effective_sampler = str(config["effective_sampler"])
    lower_is_better = metrics.is_lower_better(config["primary_metric"])
    opt_direction = "minimize" if lower_is_better else "maximize"

    cell_metrics: dict[tuple[float, float], list[dict]] = {
        (k, stop): [] for k in k_list for stop in stop_losses
    }
    folds: list[dict] = []
    fold_contexts: list[dict[str, Any]] = []
    skipped_folds: list[dict] = []
    tpe_evaluated_total = 0
    unique_backtests_executed = 0
    dedup_saved_backtests = 0
    backfilled_evaluations = 0
    use_parallel_grid = (
        effective_sampler == "grid"
        and config["reanchor_mode"] == "none"
    )
    executor = _get_plateau_executor() if use_parallel_grid else None

    for window in windows:
        is_start, is_end, oos_start, oos_end = window
        in_days = days[is_start:is_end]
        oos_day_list = days[oos_start:oos_end]
        daily_is_context = _daily_before(daily, in_days[0], daily_days)
        if len(daily_is_context) < DAILY_CONTEXT_MIN:
            skipped_folds.append(
                {
                    "in_sample_start": in_days[0],
                    "reason": f"样本内开始前日线仅 {len(daily_is_context)} 根（<{DAILY_CONTEXT_MIN}）",
                }
            )
            continue
        grids: dict[float, dict] = {}
        fold_metrics: dict[tuple[float, float], dict] = {}
        eval_dedup_cache: dict[tuple[tuple[Any, ...], float], dict] = {}
        if master_cap is not None:
            in_start_bar = int(day_starts[is_start])
            in_end_bar = int(day_ends[is_end - 1])
            in_bars_len = in_end_bar - in_start_bar
            in_min_price = min(day_mins[is_start:is_end])
            prepared_in_bars = None
        else:
            in_bars = _flatten(grouped, in_days)
            in_bars_len = len(in_bars)
            # 同一窗口的 24~84 次试验共享同一份预编译 bar 序列。
            prepared_in_bars = engine.prepare_bars(in_bars)
            in_min_price = prepared_in_bars.min_price
            in_start_bar = 0
            in_end_bar = 0
        try:
            fold_daily_ctx = grid.precompute_context(
                daily_is_context,
                min_daily_bars=DAILY_CONTEXT_MIN,
                lower_override=config.get("lower"),
                upper_override=config.get("upper"),
                band_mode=config.get("band_mode", "60d_hl"),
            )
        except ValueError:
            fold_daily_ctx = None

        def grid_for(
            k_value: float,
            _grids: dict[float, dict] = grids,
            _daily_ctx: list[dict] = daily_is_context,
            _precomputed: dict | None = fold_daily_ctx,
        ) -> dict | None:
            cached = _grids.get(k_value)
            if cached is not None:
                return cached
            try:
                built = _build_grid_for(
                    _daily_ctx,
                    capital=config["capital"],
                    k=k_value,
                    fee=config["fee"],
                    min_fee=config["min_fee"],
                    slippage=config["slippage_pct"],
                    stamp_tax_rate=trade_rules["stamp_tax_rate"],
                    transfer_fee_pct=trade_rules["transfer_fee_pct"],
                    tick_size=trade_rules["tick_size"],
                    lot_size=trade_rules["lot_size"],
                    lower_override=config.get("lower"),
                    upper_override=config.get("upper"),
                    single_lot=config.get("single_lot", False),
                    auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
                    band_mode=config.get("band_mode", "60d_hl"),
                    max_gap_pct=config["max_gap_pct"],
                    _context=_precomputed,
                )
            except (BacktestError, ValueError):
                return None
            if built["shares_per_grid"] <= 0:
                return None
            _grids[k_value] = built
            return built

        def eval_in_sample(
            k_val: float,
            stop_val: float,
            *,
            _prepared: engine.PreparedBars | None = prepared_in_bars,
            _in_start: int = in_start_bar,
            _in_end: int = in_end_bar,
            _in_min: float = in_min_price,
            _grid_fn=grid_for,
            _fold_metrics: dict[tuple[float, float], dict] = fold_metrics,
            _dedup: dict[tuple[tuple[Any, ...], float], dict] = eval_dedup_cache,
        ) -> dict | None:
            nonlocal unique_backtests_executed, dedup_saved_backtests
            key = (float(k_val), float(stop_val))
            if key in _fold_metrics:
                return _fold_metrics[key]
            built = _grid_fn(key[0])
            if built is None:
                return None
            dedup_key = (
                _grid_signature(built),
                _effective_stop_key_min_price(
                    built, key[1], _in_min, config["reanchor_mode"]
                ),
            )
            cached_metric = _dedup.get(dedup_key)
            if cached_metric is not None:
                dedup_saved_backtests += 1
                _fold_metrics[key] = cached_metric
                return cached_metric
            unique_backtests_executed += 1
            if master_cap is not None:
                computed = _engine_c.run_backtest_slice_metrics_c(
                    master_cap,
                    _in_start,
                    _in_end,
                    float(built["capital"]),
                    int(built["shares_per_grid"]),
                    built["levels"],
                    float(built["gap_pct"]),
                    float(config["fee"]),
                    float(config["min_fee"]),
                    0.0,
                    float(key[1]),
                    float(config["slippage_pct"]),
                    int(config["max_positions"]),
                    float(config["price_limit_pct"]),
                    float(trade_rules["stamp_tax_rate"]),
                    float(trade_rules["transfer_fee_pct"]),
                    int(trade_rules["t_plus"]),
                    bool(config.get("auto_base_position", False)),
                )
            else:
                found = engine.run_backtest(
                    _prepared,  # type: ignore[arg-type]
                    built,
                    config["fee"],
                    config["min_fee"],
                    stop_loss_pct=key[1],
                    slippage_pct=config["slippage_pct"],
                    max_positions=config["max_positions"],
                    price_limit_pct=config["price_limit_pct"],
                    stamp_tax_rate=trade_rules["stamp_tax_rate"],
                    transfer_fee_pct=trade_rules["transfer_fee_pct"],
                    t_plus=trade_rules["t_plus"],
                    record_trades=False,
                    daily_equity_only=True,
                    auto_base_from_price=config.get("auto_base_position", False),
                    **_reanchor_engine_kwargs(
                        config, trade_rules, daily, k=float(key[0])
                    ),
                )
                computed = metrics.compute_metrics(found, float(built["capital"]))
            _dedup[dedup_key] = computed
            _fold_metrics[key] = computed
            return computed

        fold_search: dict | None = None
        if effective_sampler == "tpe":
            # TPE 快速模式：每个滚动窗口只回测 n_trials 个候选，而不是全网格。
            from . import optimizer  # 局部导入：优化器属于可选组件

            def evaluate_candidate(candidate: Mapping[str, Any]) -> float:
                found_metric = eval_in_sample(
                    float(candidate["k"]), float(candidate["stop_loss"])
                )
                if found_metric is None:
                    raise BacktestError(
                        f"k={candidate['k']} 网格不可用（资金不足一手或日线不足）"
                    )
                return _metric_number(found_metric.get(config["primary_metric"]))

            tpe_result = optimizer.search(
                evaluate_candidate,
                {"k": k_list, "stop_loss": stop_losses},
                n_trials=config["n_trials"],
                seed=config["seed"],
                sampler="tpe",
                startup_trials=config["startup_trials"],
                direction=opt_direction,
            )
            best_params = dict(tpe_result["best"]["params"])
            tpe_evaluated_total += int(tpe_result["evaluated"])
            if not best_params:
                skipped_folds.append(
                    {
                        "in_sample_start": in_days[0],
                        "reason": "TPE 未找到可行参数（全部候选失败）",
                    }
                )
                continue
            selected_k = float(best_params["k"])
            selected_stop = float(best_params["stop_loss"])
            fold_search = {
                "strategy": tpe_result["strategy"],
                "evaluated": int(tpe_result["evaluated"]),
                "grid_points": int(tpe_result["grid_points"]),
                "n_trials": int(tpe_result["n_trials"]),
                "fallback_reason": tpe_result["fallback_reason"],
            }
        elif executor is not None:
            pending_tasks: list[tuple[tuple[Any, ...], dict, float, list[tuple[float, float]]]] = []
            task_by_dedup: dict[tuple[tuple[Any, ...], float], int] = {}
            for k in k_list:
                built = grid_for(k)
                if built is None:
                    continue
                for stop in stop_losses:
                    key = (float(k), float(stop))
                    dedup_key = (
                        _grid_signature(built),
                        _effective_stop_key_min_price(
                            built, key[1], in_min_price, config["reanchor_mode"]
                        ),
                    )
                    existing_idx = task_by_dedup.get(dedup_key)
                    if existing_idx is not None:
                        dedup_saved_backtests += 1
                        pending_tasks[existing_idx][3].append(key)
                    else:
                        task_by_dedup[dedup_key] = len(pending_tasks)
                        pending_tasks.append((dedup_key, built, key[1], [key]))
                        unique_backtests_executed += 1
            if pending_tasks:
                if master_cap is not None:
                    def _run_fast_task(
                        item: tuple[tuple[Any, ...], dict, float, list[tuple[float, float]]],
                        _s: int = in_start_bar,
                        _e: int = in_end_bar,
                    ) -> dict:
                        _dkey, _built, _stop, _keys = item
                        return _engine_c.run_backtest_slice_metrics_c(
                            master_cap,
                            _s,
                            _e,
                            float(_built["capital"]),
                            int(_built["shares_per_grid"]),
                            _built["levels"],
                            float(_built["gap_pct"]),
                            float(config["fee"]),
                            float(config["min_fee"]),
                            0.0,
                            float(_stop),
                            float(config["slippage_pct"]),
                            int(config["max_positions"]),
                            float(config["price_limit_pct"]),
                            float(trade_rules["stamp_tax_rate"]),
                            float(trade_rules["transfer_fee_pct"]),
                            int(trade_rules["t_plus"]),
                            bool(config.get("auto_base_position", False)),
                        )

                    results = list(executor.map(_run_fast_task, pending_tasks))
                else:
                    engine._ensure_c_packed(prepared_in_bars)

                    def _run_grid_task(
                        item: tuple[tuple[Any, ...], dict, float, list[tuple[float, float]]],
                        _prep: engine.PreparedBars = prepared_in_bars,
                    ) -> dict:
                        _dkey, _built, _stop, _keys = item
                        found = engine.run_backtest(
                            _prep,
                            _built,
                            config["fee"],
                            config["min_fee"],
                            stop_loss_pct=_stop,
                            slippage_pct=config["slippage_pct"],
                            max_positions=config["max_positions"],
                            price_limit_pct=config["price_limit_pct"],
                            stamp_tax_rate=trade_rules["stamp_tax_rate"],
                            transfer_fee_pct=trade_rules["transfer_fee_pct"],
                            t_plus=trade_rules["t_plus"],
                            record_trades=False,
                            daily_equity_only=True,
                            auto_base_from_price=config.get("auto_base_position", False),
                        )
                        return metrics.compute_metrics(found, float(_built["capital"]))

                    results = list(executor.map(_run_grid_task, pending_tasks))
                for (dkey, _built, _stop, keys_group), computed in zip(pending_tasks, results):
                    eval_dedup_cache[dkey] = computed
                    for k_pair in keys_group:
                        fold_metrics[k_pair] = computed
        else:
            for k in k_list:
                if grid_for(k) is None:
                    continue
                for stop in stop_losses:
                    eval_in_sample(k, stop)
        if not fold_metrics:
            skipped_folds.append(
                {
                    "in_sample_start": in_days[0],
                    "reason": "样本内没有生成可行网格（资金不足一手或日线不足）",
                }
            )
            continue
        if effective_sampler == "tpe":
            pass  # selected_k / selected_stop 已由 TPE 选出；全窗口汇总阶段做去偏补测
        else:
            selected_k, selected_stop, _score = _select_plateau(
                fold_metrics, k_list, stop_losses, config["primary_metric"]
            )
        daily_oos_context = _daily_before(daily, oos_day_list[0], daily_days)
        if len(daily_oos_context) < DAILY_CONTEXT_MIN:
            skipped_folds.append(
                {
                    "in_sample_start": in_days[0],
                    "reason": f"样本外开始前日线仅 {len(daily_oos_context)} 根（<{DAILY_CONTEXT_MIN}）",
                }
            )
            continue
        try:
            oos_grid = _build_grid_for(
                daily_oos_context,
                capital=config["capital"],
                k=selected_k,
                fee=config["fee"],
                min_fee=config["min_fee"],
                slippage=config["slippage_pct"],
                stamp_tax_rate=trade_rules["stamp_tax_rate"],
                transfer_fee_pct=trade_rules["transfer_fee_pct"],
                tick_size=trade_rules["tick_size"],
                lot_size=trade_rules["lot_size"],
                lower_override=config.get("lower"),
                upper_override=config.get("upper"),
                single_lot=config.get("single_lot", False),
                auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
                band_mode=config.get("band_mode", "60d_hl"),
                max_gap_pct=config["max_gap_pct"],
            )
        except (BacktestError, ValueError) as exc:
            skipped_folds.append(
                {"in_sample_start": in_days[0], "reason": f"样本外网格失败：{exc}"}
            )
            continue
        if oos_grid["shares_per_grid"] <= 0:
            skipped_folds.append(
                {"in_sample_start": in_days[0], "reason": "样本外网格不足一手"}
            )
            continue
        if master_cap is not None:
            oos_start_bar = int(day_starts[oos_start])
            oos_end_bar = int(day_ends[oos_end - 1])
            oos_bars_len = oos_end_bar - oos_start_bar
            oos_metric = _engine_c.run_backtest_slice_metrics_c(
                master_cap,
                oos_start_bar,
                oos_end_bar,
                float(oos_grid["capital"]),
                int(oos_grid["shares_per_grid"]),
                oos_grid["levels"],
                float(oos_grid["gap_pct"]),
                float(config["fee"]),
                float(config["min_fee"]),
                0.0,
                float(selected_stop),
                float(config["slippage_pct"]),
                int(config["max_positions"]),
                float(config["price_limit_pct"]),
                float(trade_rules["stamp_tax_rate"]),
                float(trade_rules["transfer_fee_pct"]),
                int(trade_rules["t_plus"]),
                bool(config.get("auto_base_position", False)),
            )
        else:
            oos_bars = _flatten(grouped, oos_day_list)
            oos_bars_len = len(oos_bars)
            prepared_oos_bars = engine.prepare_bars(oos_bars)
            oos_backtest = engine.run_backtest(
                prepared_oos_bars,
                oos_grid,
                config["fee"],
                config["min_fee"],
                stop_loss_pct=selected_stop,
                slippage_pct=config["slippage_pct"],
                max_positions=config["max_positions"],
                price_limit_pct=config["price_limit_pct"],
                stamp_tax_rate=trade_rules["stamp_tax_rate"],
                transfer_fee_pct=trade_rules["transfer_fee_pct"],
                t_plus=trade_rules["t_plus"],
                record_trades=False,
                daily_equity_only=True,
                auto_base_from_price=config.get("auto_base_position", False),
                **_reanchor_engine_kwargs(
                    config, trade_rules, daily, k=float(selected_k)
                ),
            )
            oos_metric = metrics.compute_metrics(oos_backtest, float(oos_grid["capital"]))
        folds.append(
            {
                "in_sample_start": in_days[0],
                "in_sample_end": in_days[-1],
                "oos_start": oos_day_list[0],
                "oos_end": oos_day_list[-1],
                "oos_days": len(oos_day_list),
                "selected_k": selected_k,
                "selected_stop_loss": selected_stop,
                "atr_pct": grids[selected_k]["atr_pct"],
                "gap_pct": grids[selected_k]["gap_pct"],
                "capital_constrained": grids[selected_k]["capital_constrained"],
                "in_sample_metrics": fold_metrics[(selected_k, selected_stop)],
                "oos_metrics": oos_metric,
                "daily_context_end": str(daily_is_context[-1]["trading_day"]),
                "oos_daily_context_end": str(daily_oos_context[-1]["trading_day"]),
                "bars_in_sample": in_bars_len,
                "bars_oos": oos_bars_len,
                "search": fold_search,
                "lookahead_free": True,
            }
        )
        fold_contexts.append(
            {
                "eval_fn": eval_in_sample,
                "fold_metrics": fold_metrics,
                "grid_for": grid_for,
                "grids": grids,
                "eval_dedup_cache": eval_dedup_cache,
                "in_start_bar": in_start_bar,
                "in_end_bar": in_end_bar,
                "in_min_price": in_min_price,
            }
        )
        # 只有样本外也成功的窗口才计入 cells，保证 fold_count 与 folds 一致
        for key, fold_metric in fold_metrics.items():
            cell_metrics[key].append(fold_metric)

    if not folds:
        detail = skipped_folds[0]["reason"] if skipped_folds else "无有效窗口"
        raise InsufficientDataError(
            f"滚动窗口没有产生有效结果：{detail}。"
            "请确认日线缓存覆盖每个窗口开始日之前至少 "
            f"{DAILY_CONTEXT_MIN} 个交易日。"
        )
    actual_coverage = sum(int(fold["oos_days"]) for fold in folds)
    if actual_coverage < config["min_oos_days"]:
        raise InsufficientDataError(
            f"样本外覆盖不足：需要 {config['min_oos_days']} 个交易日，"
            f"实际 {actual_coverage} 个"
        )

    # TPE 全窗口去偏补测：对所有被至少一个窗口采样到的候选均补齐完整 fold_count，
    # 消除「部分格子仅含少数窗口均值且 stdev 虚低」造成的 plateau_score 与热力图色阶失真，
    # 确保热力图上每个已采样格子与穷举口径 100% 逐字段一致。
    if effective_sampler == "tpe" and len(fold_contexts) > 1:
        sampled_keys = sorted(
            key for key, items in cell_metrics.items() if items
        )
        if master_cap is not None and config["reanchor_mode"] == "none":
            backfill_tasks: list[
                tuple[dict[str, Any], tuple[tuple[Any, ...], float], dict, float, list[tuple[float, float]]]
            ] = []
            task_by_fold_dedup: dict[
                tuple[int, tuple[tuple[Any, ...], float]], int
            ] = {}
            for ctx in fold_contexts:
                ctx_id = id(ctx)
                ctx_dedup = ctx["eval_dedup_cache"]
                ctx_metrics = ctx["fold_metrics"]
                ctx_min = ctx["in_min_price"]
                ctx_grid_for = ctx["grid_for"]
                for cand_k, cand_stop in sampled_keys:
                    cand_key = (cand_k, cand_stop)
                    if cand_key in ctx_metrics:
                        continue
                    built = ctx_grid_for(cand_k)
                    if built is None:
                        continue
                    dkey = (
                        _grid_signature(built),
                        _effective_stop_key_min_price(
                            built, cand_stop, ctx_min, config["reanchor_mode"]
                        ),
                    )
                    cached_metric = ctx_dedup.get(dkey)
                    if cached_metric is not None:
                        dedup_saved_backtests += 1
                        ctx_metrics[cand_key] = cached_metric
                        backfilled_evaluations += 1
                        continue
                    tkey = (ctx_id, dkey)
                    existing_idx = task_by_fold_dedup.get(tkey)
                    if existing_idx is not None:
                        dedup_saved_backtests += 1
                        backfill_tasks[existing_idx][4].append(cand_key)
                        backfilled_evaluations += 1
                    else:
                        task_by_fold_dedup[tkey] = len(backfill_tasks)
                        backfill_tasks.append((ctx, dkey, built, cand_stop, [cand_key]))
                        unique_backtests_executed += 1
                        backfilled_evaluations += 1
            if backfill_tasks:
                def _run_tpe_backfill_task(
                    item: tuple[dict[str, Any], tuple[tuple[Any, ...], float], dict, float, list[tuple[float, float]]],
                ) -> dict:
                    _ctx, _dkey, _built, _stop, _keys = item
                    return _engine_c.run_backtest_slice_metrics_c(
                        master_cap,
                        _ctx["in_start_bar"],
                        _ctx["in_end_bar"],
                        float(_built["capital"]),
                        int(_built["shares_per_grid"]),
                        _built["levels"],
                        float(_built["gap_pct"]),
                        float(config["fee"]),
                        float(config["min_fee"]),
                        0.0,
                        float(_stop),
                        float(config["slippage_pct"]),
                        int(config["max_positions"]),
                        float(config["price_limit_pct"]),
                        float(trade_rules["stamp_tax_rate"]),
                        float(trade_rules["transfer_fee_pct"]),
                        int(trade_rules["t_plus"]),
                        bool(config.get("auto_base_position", False)),
                    )

                backfill_results = list(
                    _get_plateau_executor().map(_run_tpe_backfill_task, backfill_tasks)
                )
                for (ctx, dkey, _built, _stop, keys_group), computed in zip(
                    backfill_tasks, backfill_results
                ):
                    ctx["eval_dedup_cache"][dkey] = computed
                    for k_pair in keys_group:
                        ctx["fold_metrics"][k_pair] = computed
        else:
            for cand_k, cand_stop in sampled_keys:
                cand_key = (cand_k, cand_stop)
                for ctx in fold_contexts:
                    if cand_key in ctx["fold_metrics"]:
                        continue
                    filled = ctx["eval_fn"](cand_k, cand_stop)
                    if filled is not None:
                        backfilled_evaluations += 1

        for cand_key in sampled_keys:
            cell_metrics[cand_key] = [
                ctx["fold_metrics"][cand_key]
                for ctx in fold_contexts
                if cand_key in ctx["fold_metrics"]
            ]

    k_gap_mean: dict[float, float] = {}
    k_gap_capped: dict[float, bool] = {}
    for k in k_list:
        fold_grids = [
            ctx["grids"][k] for ctx in fold_contexts if k in ctx["grids"]
        ]
        if fold_grids:
            k_gap_mean[k] = round(
                sum(float(g["gap_pct"]) for g in fold_grids) / len(fold_grids),
                4,
            )
            k_gap_capped[k] = any(bool(g.get("gap_capped")) for g in fold_grids)

    cells: list[dict] = []
    cells_total = len(k_list) * len(stop_losses)
    for k in k_list:
        for stop in stop_losses:
            found = cell_metrics[(k, stop)]
            if effective_sampler == "tpe" and not found:
                continue  # TPE 只回测被采样到的组合，热力图允许稀疏
            aggregated = metrics.aggregate_metrics(found)
            cells.append(
                {
                    "k": k,
                    "stop_loss": stop,
                    "fold_count": len(found),
                    "sampled": bool(effective_sampler == "tpe"),
                    "gap_pct": k_gap_mean.get(k),
                    "gap_capped": k_gap_capped.get(k, False),
                    "metrics": aggregated,
                    "plateau_score": metrics.plateau_score(
                        aggregated, config["primary_metric"]
                    ),
                }
            )

    stability_k = [float(fold["selected_k"]) for fold in folds]
    stability_stop = [float(fold["selected_stop_loss"]) for fold in folds]
    change_count = sum(
        1
        for previous, current in zip(
            zip(stability_k, stability_stop),
            zip(stability_k[1:], stability_stop[1:]),
        )
        if previous != current
    )

    counts: dict[tuple[float, float], int] = {}
    for fold in folds:
        key = (float(fold["selected_k"]), float(fold["selected_stop_loss"]))
        counts[key] = counts.get(key, 0) + 1
    plateau_scores = {
        (float(cell["k"]), float(cell["stop_loss"])): float(cell["plateau_score"])
        for cell in cells
    }
    cell_fold_counts = {
        (float(cell["k"]), float(cell["stop_loss"])): int(cell["fold_count"])
        for cell in cells
    }
    max_count = max(counts.values())
    top_count_keys = [k for k, v in counts.items() if v == max_count]
    if max_count >= 2 and len(top_count_keys) == 1:
        locked_key = top_count_keys[0]
    else:
        # 无明显唯一众数时，在全窗口覆盖的候选里按跨窗口 plateau_score 锁定高原中心；
        # 样本外均值并列比较按指标方向对齐（回撤类取负）。
        def _oos_tie_score(key: tuple[float, float]) -> float:
            vals = [
                _metric_number(fold["oos_metrics"].get(config["primary_metric"]))
                for fold in folds
                if (float(fold["selected_k"]), float(fold["selected_stop_loss"])) == key
            ]
            avg = _mean(vals)
            return -avg if lower_is_better else avg

        locked_key = max(
            counts,
            key=lambda key: (
                cell_fold_counts.get(key, 0) >= len(folds),
                plateau_scores.get(key, float("-inf")),
                counts[key],
                _oos_tie_score(key),
            ),
        )
    locked_k, locked_stop = locked_key
    blind_days = days[rolling_end:]
    if master_cap is not None and blind_days:
        blind = None
        daily_b_ctx = _daily_before(daily, blind_days[0], daily_days)
        if len(daily_b_ctx) >= DAILY_CONTEXT_MIN:
            try:
                b_grid = _build_grid_for(
                    daily_b_ctx,
                    capital=config["capital"],
                    k=locked_k,
                    fee=config["fee"],
                    min_fee=config["min_fee"],
                    slippage=config["slippage_pct"],
                    stamp_tax_rate=trade_rules["stamp_tax_rate"],
                    transfer_fee_pct=trade_rules["transfer_fee_pct"],
                    tick_size=trade_rules["tick_size"],
                    lot_size=trade_rules["lot_size"],
                    lower_override=config.get("lower"),
                    upper_override=config.get("upper"),
                    single_lot=config.get("single_lot", False),
                    auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
                    band_mode=config.get("band_mode", "60d_hl"),
                    max_gap_pct=config["max_gap_pct"],
                )
            except (BacktestError, ValueError):
                b_grid = None
            if b_grid is not None and b_grid["shares_per_grid"] > 0:
                b_metrics = _engine_c.run_backtest_slice_metrics_c(
                    master_cap,
                    int(day_starts[rolling_end]),
                    int(day_ends[-1]),
                    float(b_grid["capital"]),
                    int(b_grid["shares_per_grid"]),
                    b_grid["levels"],
                    float(b_grid["gap_pct"]),
                    float(config["fee"]),
                    float(config["min_fee"]),
                    0.0,
                    float(locked_stop),
                    float(config["slippage_pct"]),
                    int(config["max_positions"]),
                    float(config["price_limit_pct"]),
                    float(trade_rules["stamp_tax_rate"]),
                    float(trade_rules["transfer_fee_pct"]),
                    int(trade_rules["t_plus"]),
                    bool(config.get("auto_base_position", False)),
                )
                blind = {
                    "start": blind_days[0],
                    "end": blind_days[-1],
                    "days": len(blind_days),
                    "k": locked_k,
                    "stop_loss": locked_stop,
                    "gap_pct": b_grid["gap_pct"],
                    "capital_constrained": b_grid["capital_constrained"],
                    "daily_context_end": str(daily_b_ctx[-1]["trading_day"]),
                    "metrics": b_metrics,
                }
    else:
        blind = _blind_test(
            daily,
            grouped,
            blind_days,
            locked_k=locked_k,
            locked_stop=locked_stop,
            config=config,
            trade_rules=trade_rules,
            daily_days=daily_days,
        )
    locked_cell = next(
        (
            cell
            for cell in cells
            if cell["k"] == locked_k and cell["stop_loss"] == locked_stop
        ),
        None,
    )
    # 基于最新日线预览锁定参数对应的实盘网格，供前端看板同源展示。
    locked_grid_config: dict | None = None
    try:
        if len(daily) >= DAILY_CONTEXT_MIN:
            preview_grid = _build_grid_for(
                daily,
                capital=config["capital"],
                k=locked_k,
                fee=config["fee"],
                min_fee=config["min_fee"],
                slippage=config["slippage_pct"],
                stamp_tax_rate=trade_rules["stamp_tax_rate"],
                transfer_fee_pct=trade_rules["transfer_fee_pct"],
                tick_size=trade_rules["tick_size"],
                lot_size=trade_rules["lot_size"],
                lower_override=config.get("lower"),
                upper_override=config.get("upper"),
                single_lot=config.get("single_lot", False),
                auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
                band_mode=config.get("band_mode", "60d_hl"),
                max_gap_pct=config["max_gap_pct"],
            )
            if preview_grid["shares_per_grid"] > 0:
                locked_grid_config = _grid_config(preview_grid, include_levels=True)
    except (BacktestError, ValueError):
        locked_grid_config = None

    locked = {
        "k": locked_k,
        "stop_loss": locked_stop,
        "plateau_score": (
            locked_cell["plateau_score"] if locked_cell is not None else None
        ),
        "metrics": locked_cell["metrics"] if locked_cell is not None else None,
        "grid_config": locked_grid_config,
        "selection": (
            "tpe_fold_selection"
            if effective_sampler == "tpe"
            else "fold_selection_mode"
        ),
        "blind": blind,
        "blind_note": None if blind else "盲测段无可用的日线前置上下文或资金不足一手",
    }

    oos_primary = [
        _metric_number(fold["oos_metrics"].get(config["primary_metric"]))
        for fold in folds
    ]
    oos_profit_series = (
        [
            _metric_number(fold["oos_metrics"].get("total_return_pct"))
            for fold in folds
        ]
        if lower_is_better
        else oos_primary
    )
    blind_profit_val = (
        _metric_number(
            blind["metrics"].get(
                "total_return_pct" if lower_is_better else config["primary_metric"]
            )
        )
        if blind
        else None
    )
    total_tpe_evals = tpe_evaluated_total + backfilled_evaluations
    summary = {
        "fold_count": len(folds),
        "skipped_folds": len(skipped_folds),
        "oos_coverage_days": actual_coverage,
        "oos_coverage_months": actual_coverage / 21.0,
        "positive_oos_ratio": (
            sum(1 for value in oos_profit_series if value > 0) / len(oos_profit_series)
            if oos_profit_series
            else 0.0
        ),
        "oos_primary_mean": _mean(oos_primary),
        "oos_primary_worst": (
            (max(oos_primary) if lower_is_better else min(oos_primary))
            if oos_primary
            else 0.0
        ),
        "oos_primary_stdev": (
            statistics.stdev(oos_primary) if len(oos_primary) > 1 else 0.0
        ),
        "primary_metric": config["primary_metric"],
        "window_days": config["window_days"],
        "in_sample_days": in_sample_days,
        "oos_days": oos_days,
        "final_blind_days": config["final_blind_days"],
        "blind_days": len(blind_days),
        "blind_positive": (
            (blind_profit_val > 0) if blind_profit_val is not None else None
        ),
        "parameter_change_count": change_count,
        "requested_sampler": config["sampler"],
        "effective_sampler": effective_sampler,
        "sampler": effective_sampler,
        "n_trials": config["n_trials"],
        "cells_total": cells_total,
        "cells_evaluated": len(cells),
        "trials_evaluated": total_tpe_evals,
        "backfilled_evaluations": backfilled_evaluations,
        "unique_backtests_executed": unique_backtests_executed,
        "dedup_saved_backtests": dedup_saved_backtests,
        "max_gap_pct": config["max_gap_pct"],
        "gap_capped_k_count": sum(1 for k in k_list if k_gap_capped.get(k)),
        "cache_hit": False,
        "speedup_vs_grid": (
            round(cells_total * len(folds) / total_tpe_evals, 2)
            if effective_sampler == "tpe" and total_tpe_evals > 0
            else None
        ),
        "reanchor_mode": config["reanchor_mode"],
        "reanchor_days": config["reanchor_days"],
        "reanchor_cooldown_days": config["reanchor_cooldown_days"],
        "reanchor_count": sum(
            int(fold["oos_metrics"].get("reanchor_count") or 0) for fold in folds
        ),
        "reanchor_fees": sum(
            float(fold["oos_metrics"].get("reanchor_fees") or 0.0) for fold in folds
        ),
        "reanchor_turnover": sum(
            float(fold["oos_metrics"].get("reanchor_turnover") or 0.0)
            for fold in folds
        ),
        "lookahead_free": True,
    }
    data_snapshot = {
        "source": "sqlite",
        "code": normalized,
        "name": normalized,
        "path": str(data.cache_path() if path is None else path),
        "start": days[0],
        "end": days[-1],
        "bars_5m": bars_5m_count,
        "trading_days": total_days,
        "bars_daily": len(daily),
        "daily_start": str(daily[0]["trading_day"]),
        "daily_end": str(daily[-1]["trading_day"]),
        "adjustflag_5m": adjustflag_5m,
        "adjustflag_daily": adjustflag_daily,
        "min_bars_5m": MIN_BARS_5M,
        "daily_context_min": DAILY_CONTEXT_MIN,
        "daily_context_rule": "每个窗口开始日之前的日线（严格小于窗口开始日）",
        "atr_lookahead_free": True,
        "blind_reserved_days": len(blind_days),
        "rolling_end_index": rolling_end,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    context = {
        "code": normalized,
        "name": normalized,
        "start": days[0],
        "end": days[-1],
        "trading_days": total_days,
        "bars_5m": bars_5m_count,
        "bars_daily": len(daily),
        "min_bars_5m": MIN_BARS_5M,
    }
    result_payload = _sanitize_json_inplace(
        {
            "context": context,
            "config": config,
            "k_values": k_list,
            "stop_losses": stop_losses,
            "in_sample_days": in_sample_days,
            "oos_days": oos_days,
            "folds": folds,
            "cells": cells,
            "parameter_stability": {
                "k_values": stability_k,
                "stop_losses": stability_stop,
                "change_count": change_count,
            },
            "locked": locked,
            "summary": summary,
            "data_snapshot": data_snapshot,
        }
    )
    if use_cache:
        _cache_put(cache_key, result_payload)
    return result_payload


run_plateau._supports_result_cache = True  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------
# 参数搜索（optuna TPE / 网格穷举对照）
# ---------------------------------------------------------------------------

def run_optimize(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
    use_cache: bool = True,
) -> dict:
    """参数搜索：样本内用 TPE（缺 optuna 时自动退化为穷举）选参，样本外验证。

    与 ``run_plateau`` 的滚动窗口不同：这里把全部 5 分钟历史按
    ``in_sample_ratio`` 切一刀，前段样本内搜索、后段样本外验证；
    样本内网格与 ATR 只用样本内开始日之前的日线（无未来函数）。
    """
    from . import optimizer  # 局部导入：优化器属于可选组件

    config = resolve_optimize_params(params)
    normalized_probe = data.normalize_code(code)
    trade_rules = _effective_trade_rules(normalized_probe, config)
    _apply_resolved_trade_rules(config, trade_rules)

    cache_key = (
        _result_cache_key("optimize", normalized_probe, config, path=path)
        if use_cache
        else None
    )
    if use_cache:
        cached_payload = _cache_get(cache_key)
        if cached_payload is not None:
            return cached_payload

    normalized, bars_5m, daily, adjustflag_5m, adjustflag_daily = _load_series(
        code, start=config["start"], end=config["end"], path=path
    )
    daily_days = _daily_day_index(daily)
    bars_5m = _trim_bars_for_daily_context(
        bars_5m,
        daily_days,
        explicit_start=config["start"],
        preferred_context=DAILY_CONTEXT_MIN,
        min_context=DAILY_CONTEXT_MIN,
        preserve_min_bars=MIN_BARS_5M,
    )
    grouped = _group_bars(bars_5m)
    days = sorted(grouped)
    total_days = len(days)
    in_sample_days = int(round(total_days * config["in_sample_ratio"]))
    oos_days = total_days - in_sample_days
    if in_sample_days < OPTIMIZE_MIN_IN_SAMPLE_DAYS:
        raise InsufficientDataError(
            f"样本内只有 {in_sample_days} 个交易日，至少需要 "
            f"{OPTIMIZE_MIN_IN_SAMPLE_DAYS} 天；请扩大 5 分钟历史或调高 in_sample_ratio"
        )
    if oos_days < config["min_oos_days"]:
        raise InsufficientDataError(
            f"样本外只有 {oos_days} 个交易日，至少需要 {config['min_oos_days']} 天"
        )
    is_day_list = days[:in_sample_days]
    oos_day_list = days[in_sample_days:]
    daily_is_context = _daily_before(daily, is_day_list[0], daily_days)
    if len(daily_is_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"样本内开始日之前的日线仅 {len(daily_is_context)} 根（<{DAILY_CONTEXT_MIN}）"
        )
    daily_oos_context = _daily_before(daily, oos_day_list[0], daily_days)
    if len(daily_oos_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"样本外开始日之前的日线仅 {len(daily_oos_context)} 根（<{DAILY_CONTEXT_MIN}）"
        )
    is_bars = _flatten(grouped, is_day_list)
    oos_bars = _flatten(grouped, oos_day_list)
    # 样本内所有 TPE / 网格对照试验共享同一份预编译 bar 序列。
    prepared_is_bars = engine.prepare_bars(is_bars)
    prepared_oos_bars = engine.prepare_bars(oos_bars)

    lower_is_better = metrics.is_lower_better(config["primary_metric"])
    opt_direction = "minimize" if lower_is_better else "maximize"

    grid_cache: dict[float, dict] = {}
    metric_cache: dict[tuple[float, float], dict] = {}
    eval_dedup_cache: dict[tuple[tuple[Any, ...], float], dict] = {}
    unique_backtests_executed = 0
    dedup_saved_backtests = 0
    try:
        opt_daily_ctx = grid.precompute_context(
            daily_is_context,
            min_daily_bars=DAILY_CONTEXT_MIN,
            lower_override=config.get("lower"),
            upper_override=config.get("upper"),
            band_mode=config.get("band_mode", "60d_hl"),
        )
    except ValueError:
        opt_daily_ctx = None

    def metrics_for(k: float, stop: float) -> tuple[dict, dict]:
        nonlocal unique_backtests_executed, dedup_saved_backtests
        key = (float(k), float(stop))
        if key in metric_cache:
            return metric_cache[key], grid_cache[float(k)]
        grid_dict = grid_cache.get(float(k))
        if grid_dict is None:
            grid_dict = _build_grid_for(
                daily_is_context,
                capital=config["capital"],
                k=float(k),
                fee=config["fee"],
                min_fee=config["min_fee"],
                slippage=config["slippage_pct"],
                stamp_tax_rate=trade_rules["stamp_tax_rate"],
                transfer_fee_pct=trade_rules["transfer_fee_pct"],
                tick_size=trade_rules["tick_size"],
                lot_size=trade_rules["lot_size"],
                lower_override=config.get("lower"),
                upper_override=config.get("upper"),
                single_lot=config.get("single_lot", False),
                auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
                band_mode=config.get("band_mode", "60d_hl"),
                max_gap_pct=config["max_gap_pct"],
                _context=opt_daily_ctx,
            )
            grid_cache[float(k)] = grid_dict
        if grid_dict["shares_per_grid"] <= 0:
            raise BacktestError(
                f"k={k} 时每格资金不足一手（约需 "
                f"{grid_dict['anchor_price'] * 100:.0f} 元/格）"
            )
        dedup_key = (
            _grid_signature(grid_dict),
            _effective_stop_key(
                grid_dict, float(stop), prepared_is_bars, config["reanchor_mode"]
            ),
        )
        cached_metric = eval_dedup_cache.get(dedup_key)
        if cached_metric is not None:
            dedup_saved_backtests += 1
            metric_cache[key] = cached_metric
            return cached_metric, grid_dict

        unique_backtests_executed += 1
        backtest = engine.run_backtest(
            prepared_is_bars,
            grid_dict,
            config["fee"],
            config["min_fee"],
            stop_loss_pct=float(stop),
            slippage_pct=config["slippage_pct"],
            max_positions=config["max_positions"],
            price_limit_pct=config["price_limit_pct"],
            stamp_tax_rate=trade_rules["stamp_tax_rate"],
            transfer_fee_pct=trade_rules["transfer_fee_pct"],
            t_plus=trade_rules["t_plus"],
            record_trades=False,
            daily_equity_only=True,
            auto_base_from_price=config.get("auto_base_position", False),
            **_reanchor_engine_kwargs(
                config, trade_rules, daily, k=float(k)
            ),
        )
        found = metrics.compute_metrics(backtest, float(grid_dict["capital"]))
        eval_dedup_cache[dedup_key] = found
        metric_cache[key] = found
        return found, grid_dict

    space = {"k": list(config["k_values"]), "stop_loss": list(config["stop_losses"])}

    def evaluate(candidate: Mapping[str, Any]) -> float:
        found, _grid = metrics_for(
            float(candidate["k"]), float(candidate["stop_loss"])
        )
        return _metric_number(found.get(config["primary_metric"]))

    search = optimizer.search(
        evaluate,
        space,
        n_trials=config["n_trials"],
        seed=config["seed"],
        sampler=config["sampler"],
        startup_trials=config["startup_trials"],
        direction=opt_direction,
    )
    best_params = dict(search["best"]["params"])
    if "k" not in best_params or "stop_loss" not in best_params:
        raise BacktestError(
            "参数搜索没有产生任何有效候选（可能是每格资金不足一手或样本内无法成交）"
        )
    best_k = float(best_params["k"])
    best_stop = float(best_params["stop_loss"])
    in_metrics, best_grid = metrics_for(best_k, best_stop)

    oos_grid = _build_grid_for(
        daily_oos_context,
        capital=config["capital"],
        k=best_k,
        fee=config["fee"],
        min_fee=config["min_fee"],
        slippage=config["slippage_pct"],
        stamp_tax_rate=trade_rules["stamp_tax_rate"],
        transfer_fee_pct=trade_rules["transfer_fee_pct"],
        tick_size=trade_rules["tick_size"],
        lot_size=trade_rules["lot_size"],
        lower_override=config.get("lower"),
        upper_override=config.get("upper"),
        single_lot=config.get("single_lot", False),
        auto_capital=config.get("single_lot", False) and config["capital"] <= 0,
        band_mode=config.get("band_mode", "60d_hl"),
        max_gap_pct=config["max_gap_pct"],
    )
    if oos_grid["shares_per_grid"] <= 0:
        raise BacktestError("样本外网格每格资金不足一手，请增大总资金或换低价标的")
    oos_backtest = engine.run_backtest(
        prepared_oos_bars,
        oos_grid,
        config["fee"],
        config["min_fee"],
        stop_loss_pct=best_stop,
        slippage_pct=config["slippage_pct"],
        max_positions=config["max_positions"],
        price_limit_pct=config["price_limit_pct"],
        stamp_tax_rate=trade_rules["stamp_tax_rate"],
        transfer_fee_pct=trade_rules["transfer_fee_pct"],
        t_plus=trade_rules["t_plus"],
        auto_base_from_price=config.get("auto_base_position", False),
        **_reanchor_engine_kwargs(
            config, trade_rules, daily, k=float(best_k)
        ),
    )
    oos_metrics = metrics.compute_metrics(oos_backtest, float(oos_grid["capital"]))

    baseline: dict | None = None
    grid_points = int(search["grid_points"])
    if config["compare_grid"] and grid_points <= OPTIMIZE_MAX_GRID_COMPARE:
        grid_best: dict | None = None
        grid_evaluated = 0
        for k in space["k"]:
            for stop in space["stop_loss"]:
                try:
                    found, _grid = metrics_for(float(k), float(stop))
                except BacktestError:
                    continue
                grid_evaluated += 1
                value = _metric_number(found.get(config["primary_metric"]))
                is_better = grid_best is None or (
                    value < grid_best["value"]
                    if lower_is_better
                    else value > grid_best["value"]
                )
                if is_better:
                    grid_best = {
                        "params": {"k": float(k), "stop_loss": float(stop)},
                        "value": value,
                        "in_sample_metrics": found,
                    }
        baseline = {
            "strategy": "grid",
            "grid_points": grid_points,
            "evaluated": grid_evaluated,
            "best": grid_best,
            "matched_tpe_best": bool(
                grid_best
                and abs(grid_best["value"] - float(search["best"]["value"])) <= 1e-9
            ),
        }

    complete_trials = [
        trial
        for trial in search["trials"]
        if trial.get("state") == "complete" and trial.get("value") is not None
    ]
    complete_trials.sort(
        key=lambda trial: float(trial["value"]), reverse=not lower_is_better
    )
    top = complete_trials[:5]
    evaluated = int(search["evaluated"])
    oos_profit_val = _metric_number(
        oos_metrics.get(
            "total_return_pct" if lower_is_better else config["primary_metric"]
        )
    )
    summary = {
        "primary_metric": config["primary_metric"],
        "in_sample_days": len(is_day_list),
        "oos_days": len(oos_day_list),
        "bars_in_sample": len(is_bars),
        "bars_oos": len(oos_bars),
        "grid_points": grid_points,
        "trials_requested": int(search["n_trials"]),
        "trials_evaluated": evaluated,
        "unique_backtests_executed": unique_backtests_executed,
        "dedup_saved_backtests": dedup_saved_backtests,
        "max_gap_pct": config["max_gap_pct"],
        "cache_hit": False,
        "speedup_vs_grid": round(grid_points / evaluated, 2) if evaluated else None,
        "strategy": search["strategy"],
        "fallback_reason": search["fallback_reason"],
        "best_is_oos_positive": oos_profit_val > 0,
        "reanchor_mode": config["reanchor_mode"],
        "reanchor_days": config["reanchor_days"],
        "reanchor_cooldown_days": config["reanchor_cooldown_days"],
        "reanchor_count": int(in_metrics.get("reanchor_count") or 0)
        + int(oos_metrics.get("reanchor_count") or 0),
        "reanchor_fees": float(in_metrics.get("reanchor_fees") or 0.0)
        + float(oos_metrics.get("reanchor_fees") or 0.0),
        "reanchor_turnover": float(in_metrics.get("reanchor_turnover") or 0.0)
        + float(oos_metrics.get("reanchor_turnover") or 0.0),
        "lookahead_free": True,
    }
    context = {
        "code": normalized,
        "name": normalized,
        "start": is_day_list[0],
        "end": oos_day_list[-1],
        "trading_days": total_days,
        "bars_5m": len(bars_5m),
        "bars_daily": len(daily),
        "min_bars_5m": MIN_BARS_5M,
    }
    data_snapshot = {
        "source": "sqlite",
        "code": normalized,
        "name": normalized,
        "path": str(data.cache_path() if path is None else path),
        "start": days[0],
        "end": days[-1],
        "bars_5m": len(bars_5m),
        "trading_days": total_days,
        "bars_daily": len(daily),
        "daily_start": str(daily[0]["trading_day"]),
        "daily_end": str(daily[-1]["trading_day"]),
        "adjustflag_5m": adjustflag_5m,
        "adjustflag_daily": adjustflag_daily,
        "min_bars_5m": MIN_BARS_5M,
        "daily_context_min": DAILY_CONTEXT_MIN,
        "daily_context_rule": "样本内/样本外开始日之前的日线（严格小于开始日）",
        "atr_lookahead_free": True,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    output_config = {
        **config,
        "code": normalized,
        "in_sample_days": len(is_day_list),
        "oos_days": len(oos_day_list),
        "lookahead_free": True,
        **_grid_config(best_grid, include_levels=False),
    }
    result_payload = _jsonable(
        {
            "context": context,
            "config": output_config,
            "space": space,
            "search": {
                "strategy": search["strategy"],
                "sampler": search["sampler"],
                "seed": search["seed"],
                "grid_points": grid_points,
                "requested": int(search["n_trials"]),
                "evaluated": evaluated,
                "duration_ms": search["duration_ms"],
                "fallback_reason": search["fallback_reason"],
            },
            "best": {
                "params": {"k": best_k, "stop_loss": best_stop},
                "value": search["best"]["value"],
                "in_sample_metrics": in_metrics,
                "oos_metrics": oos_metrics,
                "atr_pct": best_grid["atr_pct"],
                "gap_pct": best_grid["gap_pct"],
            },
            "baseline_grid": baseline,
            "top": top,
            "trials": search["trials"],
            "summary": summary,
            "data_snapshot": data_snapshot,
        }
    )
    if use_cache:
        _cache_put(cache_key, result_payload)
    return result_payload


run_optimize._supports_result_cache = True  # type: ignore[attr-defined]
