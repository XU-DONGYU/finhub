"""5 分钟回测编排门面：单次回测、行情载入与子模块统一重导出。

不 import ``finhub.core`` / ``finhub.services`` / ``finhub.sources``。
行情只从 :mod:`finhub.backtest5m.data` 读取本地 SQLite。

无未来函数约定：

- 单次回测：网格区间 / ATR 只用**测试窗开始日之前**的日线；
- 参数高原：每个滚动窗口的样本内网格只用样本内开始日之前的日线，
  样本外网格只用样本外开始日之前的日线，最终盲测网格只用盲测开始日
  之前的日线；样本内与样本外区间不重叠。
"""
from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Mapping
from typing import Any

from . import (
    data,
    engine,
    grid,
    metrics,
    optimize_runner as _optimize_runner,
    plateau_runner as _plateau_runner,
)
from .cache import (
    _RESULT_CACHE,
    _RESULT_CACHE_LOCK,
    _SERIES_CACHE,
    _SERIES_CACHE_LOCK,
    _cache_get,
    _cache_put,
    _result_cache_key,
    _series_cache_get,
    _series_cache_put,
    clear_result_cache,
    peek_optimize_cache,
    peek_plateau_cache,
)
from .params import (
    ALLOWED_PRIMARY_METRICS,
    AUTO_GRID_MAX_POINTS,
    DAILY_CONTEXT_MIN,
    DEFAULT_OPTIMIZE_PARAMS,
    DEFAULT_PLATEAU_PARAMS,
    DEFAULT_RUN_PARAMS,
    ENV_APP_ENV,
    ENV_HEAVY_BACKTEST_ENABLED,
    ENV_QUANTSTATS_ENABLED,
    K_MAX_POINTS,
    MIN_BARS_5M,
    OPTIMIZE_MAX_GRID_COMPARE,
    OPTIMIZE_MIN_IN_SAMPLE_DAYS,
    PRIMARY_METRIC_ALIASES,
    RANGE_CONTEXT_MIN,
    RESULT_CACHE_MAX_ENTRIES,
    SERIES_CACHE_MAX_ENTRIES,
    TRADING_DAYS,
    BacktestError,
    InsufficientDataError,
    _DATE_RE,
    _REANCHOR_MODES,
    _bool_param,
    _common_params,
    _env_flag,
    _fee_from,
    _float_list,
    _integer,
    _mapping,
    _number,
    _optional_date,
    _optional_number,
    _reanchor_params,
    is_heavy_backtest_enabled,
    is_quantstats_enabled,
    k_values,
    resolve_optimize_params,
    resolve_plateau_params,
    resolve_run_params,
)
from .plateau_runner import (
    _PLATEAU_EXECUTOR,
    _PLATEAU_EXEC_LOCK,
    _blind_test,
    _get_plateau_executor,
    _mean,
    _metric_number,
    _rolling_windows,
    _select_plateau,
)
from .trade_rules import (
    _TRADE_RULE_CODE_RE,
    _apply_resolved_trade_rules,
    _board_detected,
    _canonical_trade_rule_code,
    _effective_trade_rules,
    _instrument_trade_rules,
    _reanchor_engine_kwargs,
    _reanchor_grid_params,
    _resolved_trade_rules_payload,
    _stock_board,
    resolve_trade_rules,
)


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


_ORIG_LOAD_SERIES = _load_series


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


# ---------------------------------------------------------------------------
# 网格构建与 JSON / 权益工具
# ---------------------------------------------------------------------------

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
# 参数高原 / 参数搜索门面转发（解析本模块全局钩子以兼容 monkeypatch）
# ---------------------------------------------------------------------------

def run_plateau(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
    use_cache: bool = True,
) -> dict:
    """滚动窗口参数高原：委托至 :mod:`finhub.backtest5m.plateau_runner`。"""
    return _plateau_runner.run_plateau(
        code,
        params,
        path=path,
        use_cache=use_cache,
        load_series_fn=_load_series,
        build_grid_fn=_build_grid_for,
        grid_config_fn=_grid_config,
        grid_signature_fn=_grid_signature,
        daily_before_fn=_daily_before,
        daily_day_index_fn=_daily_day_index,
        trim_bars_fn=_trim_bars_for_daily_context,
        effective_stop_key_min_price_fn=_effective_stop_key_min_price,
        group_bars_fn=_group_bars,
        flatten_fn=_flatten,
        jsonable_fn=_jsonable,
        sanitize_json_inplace_fn=_sanitize_json_inplace,
        allow_fast_loader=(_load_series is _ORIG_LOAD_SERIES),
    )


run_plateau._supports_result_cache = True  # type: ignore[attr-defined]


def run_optimize(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
    use_cache: bool = True,
) -> dict:
    """参数搜索：委托至 :mod:`finhub.backtest5m.optimize_runner`。"""
    return _optimize_runner.run_optimize(
        code,
        params,
        path=path,
        use_cache=use_cache,
        load_series_fn=_load_series,
        build_grid_fn=_build_grid_for,
        grid_config_fn=_grid_config,
        grid_signature_fn=_grid_signature,
        daily_before_fn=_daily_before,
        daily_day_index_fn=_daily_day_index,
        trim_bars_fn=_trim_bars_for_daily_context,
        effective_stop_key_fn=_effective_stop_key,
        group_bars_fn=_group_bars,
        flatten_fn=_flatten,
        metric_number_fn=_metric_number,
        jsonable_fn=_jsonable,
    )


run_optimize._supports_result_cache = True  # type: ignore[attr-defined]
