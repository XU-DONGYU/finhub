"""滚动窗口参数高原运行器（K × 破网止损扫描、样本外验证、锁定 + 盲测）。

不 import ``core`` / ``services`` / ``sources`` / ``web`` / ``service`` /
``optimize_runner``；可 monkeypatch 的服务层回调均由门面 ``service.py`` 注入。
"""
from __future__ import annotations

import atexit
import math
import os
import statistics
import threading
from bisect import bisect_left
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from . import data, engine, grid, metrics
from .cache import (
    _cache_get,
    _cache_put,
    _result_cache_key,
    _series_cache_get,
    _series_cache_put,
)
from .params import (
    DAILY_CONTEXT_MIN,
    MIN_BARS_5M,
    BacktestError,
    InsufficientDataError,
    resolve_plateau_params,
)
from .trade_rules import (
    _apply_resolved_trade_rules,
    _effective_trade_rules,
    _reanchor_engine_kwargs,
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
    build_grid_fn: Callable[..., dict],
    daily_before_fn: Callable[..., list[dict]],
    flatten_fn: Callable[[dict[str, list[dict]], list[str]], list[dict]],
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
    daily_context = daily_before_fn(daily, blind_days[0], daily_days)
    if len(daily_context) < DAILY_CONTEXT_MIN:
        return None
    try:
        grid_dict = build_grid_fn(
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
    blind_bars = flatten_fn(grouped, blind_days)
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
    load_series_fn: Callable[..., Any],
    build_grid_fn: Callable[..., dict],
    grid_config_fn: Callable[..., dict],
    grid_signature_fn: Callable[[dict], tuple[Any, ...]],
    daily_before_fn: Callable[..., list[dict]],
    daily_day_index_fn: Callable[[list[dict]], list[str]],
    trim_bars_fn: Callable[..., list[dict]],
    effective_stop_key_min_price_fn: Callable[..., float],
    group_bars_fn: Callable[[list[dict]], dict[str, list[dict]]],
    flatten_fn: Callable[[dict[str, list[dict]], list[str]], list[dict]],
    jsonable_fn: Callable[[Any], Any],
    sanitize_json_inplace_fn: Callable[[Any], Any],
    allow_fast_loader: bool = True,
) -> dict:
    """滚动窗口参数高原：K × 破网止损扫描、样本外验证、锁定 + 盲测。"""
    config = resolve_plateau_params(params)
    normalized_probe = data.normalize_code(code)
    trade_rules = _effective_trade_rules(normalized_probe, config)
    _apply_resolved_trade_rules(config, trade_rules)

    _engine_c = engine._engine_c
    _can_fast_plateau = (
        allow_fast_loader
        and config["reanchor_mode"] == "none"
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
                daily_days = daily_day_index_fn(daily)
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
        daily_is_context = daily_before_fn(daily, in_days[0], daily_days)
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
            in_bars = flatten_fn(grouped, in_days)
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
                built = build_grid_fn(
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
                grid_signature_fn(built),
                effective_stop_key_min_price_fn(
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
                        grid_signature_fn(built),
                        effective_stop_key_min_price_fn(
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
        daily_oos_context = daily_before_fn(daily, oos_day_list[0], daily_days)
        if len(daily_oos_context) < DAILY_CONTEXT_MIN:
            skipped_folds.append(
                {
                    "in_sample_start": in_days[0],
                    "reason": f"样本外开始前日线仅 {len(daily_oos_context)} 根（<{DAILY_CONTEXT_MIN}）",
                }
            )
            continue
        try:
            oos_grid = build_grid_fn(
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
            oos_bars = flatten_fn(grouped, oos_day_list)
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
                        grid_signature_fn(built),
                        effective_stop_key_min_price_fn(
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
        daily_b_ctx = daily_before_fn(daily, blind_days[0], daily_days)
        if len(daily_b_ctx) >= DAILY_CONTEXT_MIN:
            try:
                b_grid = build_grid_fn(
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
            build_grid_fn=build_grid_fn,
            daily_before_fn=daily_before_fn,
            flatten_fn=flatten_fn,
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
            preview_grid = build_grid_fn(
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
                locked_grid_config = grid_config_fn(preview_grid, include_levels=True)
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
    result_payload = sanitize_json_inplace_fn(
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
        _cache_put(cache_key, result_payload, jsonable_fn=jsonable_fn)
    return result_payload


run_plateau._supports_result_cache = True  # type: ignore[attr-defined]
