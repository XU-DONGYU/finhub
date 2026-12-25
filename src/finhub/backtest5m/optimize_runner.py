"""参数搜索运行器（optuna TPE / 网格穷举对照）。

不 import ``core`` / ``services`` / ``sources`` / ``web`` / ``service`` /
``plateau_runner``；可 monkeypatch 的服务层回调均由门面 ``service.py`` 注入。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from . import data, engine, grid, metrics
from .cache import _cache_get, _cache_put, _result_cache_key
from .params import (
    DAILY_CONTEXT_MIN,
    MIN_BARS_5M,
    OPTIMIZE_MAX_GRID_COMPARE,
    OPTIMIZE_MIN_IN_SAMPLE_DAYS,
    BacktestError,
    InsufficientDataError,
    resolve_optimize_params,
)
from .trade_rules import (
    _apply_resolved_trade_rules,
    _effective_trade_rules,
    _reanchor_engine_kwargs,
)


def run_optimize(
    code: str,
    params: Mapping[str, Any] | None = None,
    *,
    path: str | None = None,
    use_cache: bool = True,
    load_series_fn: Callable[..., Any],
    build_grid_fn: Callable[..., dict],
    grid_config_fn: Callable[..., dict],
    grid_signature_fn: Callable[[dict], tuple[Any, ...]],
    daily_before_fn: Callable[..., list[dict]],
    daily_day_index_fn: Callable[[list[dict]], list[str]],
    trim_bars_fn: Callable[..., list[dict]],
    effective_stop_key_fn: Callable[..., float],
    group_bars_fn: Callable[[list[dict]], dict[str, list[dict]]],
    flatten_fn: Callable[[dict[str, list[dict]], list[str]], list[dict]],
    metric_number_fn: Callable[[Any], float],
    jsonable_fn: Callable[[Any], Any],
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

    normalized, bars_5m, daily, adjustflag_5m, adjustflag_daily = load_series_fn(
        code, start=config["start"], end=config["end"], path=path
    )
    daily_days = daily_day_index_fn(daily)
    bars_5m = trim_bars_fn(
        bars_5m,
        daily_days,
        explicit_start=config["start"],
        preferred_context=DAILY_CONTEXT_MIN,
        min_context=DAILY_CONTEXT_MIN,
        preserve_min_bars=MIN_BARS_5M,
    )
    grouped = group_bars_fn(bars_5m)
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
    daily_is_context = daily_before_fn(daily, is_day_list[0], daily_days)
    if len(daily_is_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"样本内开始日之前的日线仅 {len(daily_is_context)} 根（<{DAILY_CONTEXT_MIN}）"
        )
    daily_oos_context = daily_before_fn(daily, oos_day_list[0], daily_days)
    if len(daily_oos_context) < DAILY_CONTEXT_MIN:
        raise InsufficientDataError(
            f"样本外开始日之前的日线仅 {len(daily_oos_context)} 根（<{DAILY_CONTEXT_MIN}）"
        )
    is_bars = flatten_fn(grouped, is_day_list)
    oos_bars = flatten_fn(grouped, oos_day_list)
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
            grid_dict = build_grid_fn(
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
            grid_signature_fn(grid_dict),
            effective_stop_key_fn(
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
        return metric_number_fn(found.get(config["primary_metric"]))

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

    oos_grid = build_grid_fn(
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
                value = metric_number_fn(found.get(config["primary_metric"]))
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
    oos_profit_val = metric_number_fn(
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
        **grid_config_fn(best_grid, include_levels=False),
    }
    result_payload = jsonable_fn(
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
        _cache_put(cache_key, result_payload, jsonable_fn=jsonable_fn)
    return result_payload


run_optimize._supports_result_cache = True  # type: ignore[attr-defined]
