"""回测指标：日权益/收益、年化、Calmar/Sharpe/Sortino、回撤、胜率、盈亏比等。

自包含实现，公式与旧 grid 项目 ``backtest/metrics.py`` 一致（年化 243 个
交易日），不 import ``finhub.core``。百分比字段为百分数值（2.2 表示 2.2%）。
"""
from __future__ import annotations

import math
from typing import Sequence

TRADING_DAYS = 243

METRIC_KEYS: tuple[str, ...] = (
    "realized_annual_pct",
    "total_annual_pct",
    "calmar",
    "sharpe",
    "sortino",
    "max_drawdown_pct",
    "win_rate_pct",
    "profit_factor",
    "stop_count",
    "exposure_pct",
)

EXTRA_KEYS: tuple[str, ...] = (
    "total_return_pct",
    "net_profit",
    "total_fees",
    "rate_commission",
    "min_fee_surcharge",
    "min_fee_trades",
    "min_fee_surcharge_pct",
    "trade_count",
    "trading_days",
    "reanchor_count",
    "reanchor_fees",
    "reanchor_turnover",
)

LOWER_IS_BETTER = frozenset({"max_drawdown_pct"})


def is_lower_better(metric_key: str) -> bool:
    """判断指标是否属于越小越好（如 max_drawdown_pct）。"""
    return str(metric_key or "") in LOWER_IS_BETTER


def daily_equity(equity_curve: list[dict]) -> list[tuple[str, float]]:
    """按交易日取最后一个权益点，返回按日期升序的 (day, equity)。"""
    if not equity_curve:
        return []
    # 快路径：引擎 daily_equity_only=True 已输出按 trading_day 严格升序去重的日末净值。
    fast: list[tuple[str, float]] = []
    prev_day = ""
    is_strictly_sorted = True
    for point in equity_curve:
        day = str(point.get("trading_day") or point.get("date") or "")
        if not day:
            continue
        eq = float(point["equity"])
        if day > prev_day:
            fast.append((day, eq))
            prev_day = day
        else:
            is_strictly_sorted = False
            break
    if is_strictly_sorted:
        return fast

    last_by_day: dict[str, float] = {}
    for point in equity_curve:
        day = str(point.get("trading_day") or point.get("date") or "")
        if day:
            last_by_day[day] = float(point["equity"])
    return sorted(last_by_day.items())


def daily_returns(equity_curve: list[dict]) -> list[float]:
    values = [equity for _, equity in daily_equity(equity_curve)]
    returns: list[float] = []
    for prev, current in zip(values, values[1:]):
        if prev > 0:
            returns.append(current / prev - 1.0)
    return returns


def annualized_return_pct(initial: float, final: float, trading_days: int) -> float:
    """年化收益（%），短窗口极端复利时做溢出保护。"""
    if initial <= 0 or trading_days <= 0:
        return 0.0
    if final <= 0:
        return -100.0
    ratio = final / initial
    exponent = TRADING_DAYS / trading_days
    try:
        value = ratio**exponent
    except OverflowError:
        return 1e12
    if not math.isfinite(value):
        return 1e12
    return (value - 1.0) * 100.0


def _fast_mean(values: Sequence[float]) -> float:
    n = len(values)
    if n == 0:
        return 0.0
    return math.fsum(values) / n


def _fast_stdev(values: Sequence[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    m = math.fsum(values) / n
    ss = math.fsum((x - m) * (x - m) for x in values)
    return math.sqrt(ss / (n - 1))


def sharpe_ratio(returns: list[float], periods: int = TRADING_DAYS) -> float:
    n = len(returns)
    if n < 2:
        return 0.0
    m = math.fsum(returns) / n
    ss = math.fsum((x - m) * (x - m) for x in returns)
    stdev = math.sqrt(ss / (n - 1))
    if stdev <= 0:
        return 0.0
    value = m / stdev * math.sqrt(periods)
    return value if math.isfinite(value) else 0.0


def sortino_ratio(returns: list[float], periods: int = TRADING_DAYS) -> float:
    n = len(returns)
    if n < 2:
        return 0.0
    m = math.fsum(returns) / n
    downside_ss = math.fsum(x * x for x in returns if x < 0.0)
    downside_dev = math.sqrt(downside_ss / n)
    if downside_dev <= 0:
        return 0.0
    value = m / downside_dev * math.sqrt(periods)
    return value if math.isfinite(value) else 0.0


def _finite(value: object, default: float | None = 0.0) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def compute_metrics(backtest: dict, capital: float) -> dict:
    """从 ``run_backtest`` 结果计算指标。

    ``profit_factor`` 在没有任何亏损交易时为 ``None``（而不是 inf），
    保证 JSON 可序列化。
    """
    capital = float(capital or 0)
    trading_days = int(backtest.get("trading_days") or 0)
    realized_pnl = float(backtest.get("realized_pnl") or 0.0)
    net_profit = float(backtest.get("net_profit") or 0.0)
    realized_return_pct = realized_pnl / capital * 100.0 if capital > 0 else 0.0
    realized_annual_pct = (
        realized_return_pct * TRADING_DAYS / trading_days if trading_days > 0 else 0.0
    )
    max_drawdown_pct = float(backtest.get("max_drawdown_pct") or 0.0)
    total_annual_pct = _finite(backtest.get("annual_pct"), 0.0) or 0.0
    calmar = total_annual_pct / max_drawdown_pct if max_drawdown_pct > 0 else 0.0

    returns = daily_returns(backtest.get("equity_curve") or [])
    realized_trades = int(backtest.get("realized_trades") or 0)
    win_count = int(backtest.get("win_count") or 0)
    gross_profit = float(backtest.get("gross_profit") or 0.0)
    gross_loss = float(backtest.get("gross_loss") or 0.0)
    total_fees = float(backtest.get("total_fees") or 0.0)
    rate_commission = float(backtest.get("rate_commission") or 0.0)
    min_fee_surcharge = float(backtest.get("min_fee_surcharge") or 0.0)
    min_fee_trades = int(backtest.get("min_fee_trades") or 0)
    min_fee_surcharge_pct = (
        min_fee_surcharge / total_fees * 100.0 if total_fees > 0 else 0.0
    )

    return {
        "realized_annual_pct": _finite(realized_annual_pct, 0.0) or 0.0,
        "total_annual_pct": total_annual_pct,
        "calmar": _finite(calmar, 0.0) or 0.0,
        "sharpe": sharpe_ratio(returns),
        "sortino": sortino_ratio(returns),
        "max_drawdown_pct": max_drawdown_pct,
        "win_rate_pct": win_count / realized_trades * 100.0 if realized_trades else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else None,
        "stop_count": 1 if backtest.get("stop_triggered") else 0,
        "exposure_pct": (
            float(backtest.get("max_position_cost") or 0.0) / capital * 100.0
            if capital > 0
            else 0.0
        ),
        "total_return_pct": net_profit / capital * 100.0 if capital > 0 else 0.0,
        "net_profit": net_profit,
        "total_fees": total_fees,
        "rate_commission": rate_commission,
        "min_fee_surcharge": min_fee_surcharge,
        "min_fee_trades": min_fee_trades,
        "min_fee_surcharge_pct": min_fee_surcharge_pct,
        "trade_count": realized_trades,
        "trading_days": trading_days,
        # 移网诊断；静态模式为 0 / 0.0 / 0.0，向后兼容旧调用方。
        "reanchor_count": int(backtest.get("reanchor_count") or 0),
        "reanchor_fees": float(backtest.get("reanchor_fees") or 0.0),
        "reanchor_turnover": float(backtest.get("reanchor_turnover") or 0.0),
    }


def aggregate_metrics(metrics_list: list[dict]) -> dict:
    """聚合多个窗口的指标：每个键返回 mean / stdev / worst / count。"""
    keys = METRIC_KEYS + EXTRA_KEYS
    if not metrics_list:
        return {
            key: {"mean": 0.0, "stdev": 0.0, "worst": 0.0, "count": 0}
            for key in keys
        }
    result: dict[str, dict] = {}
    for key in keys:
        values: list[float] = []
        for item in metrics_list:
            raw = item.get(key)
            if raw is None:
                continue
            try:
                number = float(raw)
            except (TypeError, ValueError):
                continue
            if math.isfinite(number):
                values.append(number)
        if values:
            worst = max(values) if key in LOWER_IS_BETTER else min(values)
            result[key] = {
                "mean": _fast_mean(values),
                "stdev": _fast_stdev(values) if len(values) > 1 else 0.0,
                "worst": worst,
                "count": len(values),
            }
        else:
            result[key] = {"mean": 0.0, "stdev": 0.0, "worst": 0.0, "count": 0}
    return result


def plateau_score(aggregated: dict, primary_metric: str) -> float:
    """参数高原评分：越大越好；回撤类指标先取负。"""
    stat = aggregated.get(primary_metric) or {}
    mean = float(stat.get("mean") or 0.0)
    stdev = float(stat.get("stdev") or 0.0)
    if primary_metric in LOWER_IS_BETTER:
        return -(mean + stdev)
    return mean - stdev


_ORIG_COMPUTE_METRICS = compute_metrics
