"""多标的 ETF 组合联合回测（纯计算内核）。

本模块只依赖 ``core`` 内部模块，不导入 FastAPI / sqlite3 / requests，也不读写
数据库：输入是各标的的日线序列，输出是对齐后的组合净值、逐腿明细与组合风险指标。

口径：
- 2~3 只标的先按交易日取**公共交集**，避免某一只停牌/上市较晚造成错位；
- 回测窗固定为交集最后 ``backtest_days`` 个交易日；窗口起点之前至少保留
  ``min_calibration_days``（默认 60）根日线用于建格，网格区间/档位/每格股数只
  使用这段历史，窗口内日线仅用于撮合，因而没有未来函数；
- 总资金按归一化权重分摊到各腿，每条腿独立运行
  ``grid_engine.build_grids`` + ``core.backtest.run_backtest``；
- 逐日聚合 ``portfolio_equity = sum(leg_equity)``、
  ``portfolio_cash = sum(leg_cash)``、``portfolio_holdings = sum(leg_holdings)``；
- ETF 卖出印花税默认 ``0.0``，过户费默认 ``0.0``；股票调用方仍可显式覆盖。

兼容两种输入形态：
- ``Mapping[code, bars]``（服务层按代码组装）；
- ``[{"code": ..., "name": ..., "bars": [...]}, ...]``（纯离线脚本/测试）。
"""
from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from typing import Any

from ..errors import ValidationError
from . import grid_engine
from .backtest import run_backtest
from .indicators_vol import TRADING_DAYS

MIN_LEGS = 2
MAX_LEGS = 3
MIN_HISTORY = 60
MIN_CALIBRATION_DAYS = MIN_HISTORY
MIN_BACKTEST_DAYS = 20
DEFAULT_BACKTEST_DAYS = grid_engine.BACKTEST_DAYS
DEFAULT_MIN_FEE = 0.0
DEFAULT_SPREAD_PCT = 0.0


def _date_of(bar: Mapping[str, Any]) -> str:
    return str(bar.get("date") or bar.get("trading_day") or "")[:10]


def _clean_series(bars: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for bar in bars:
        date = _date_of(bar)
        if not date:
            continue
        row = dict(bar)
        row["date"] = date
        out[date] = row
    return out


def _coerce_legs(
    series: Mapping[str, Sequence[Mapping[str, Any]]] | Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Sequence[Mapping[str, Any]]], dict[str, str]]:
    """把两种输入形态统一成 ``{code: bars}``，并返回可选的 name 映射。"""
    if isinstance(series, Mapping):
        codes = [str(code).strip() for code in series]
        if any(not code for code in codes):
            raise ValidationError("ETF 代码不能为空")
        if len(set(codes)) != len(codes):
            raise ValidationError("ETF 代码不能重复")
        if not MIN_LEGS <= len(codes) <= MAX_LEGS:
            raise ValidationError(f"组合回测需要 {MIN_LEGS}~{MAX_LEGS} 只不重复的 ETF")
        return {str(code).strip(): bars for code, bars in series.items()}, {}

    items = list(series)
    if not MIN_LEGS <= len(items) <= MAX_LEGS:
        raise ValidationError(f"组合回测需要 {MIN_LEGS}~{MAX_LEGS} 只不重复的 ETF")
    out: dict[str, Sequence[Mapping[str, Any]]] = {}
    names: dict[str, str] = {}
    for item in items:
        if not isinstance(item, Mapping):
            raise ValidationError("组合回测的每只 ETF 必须是包含 code/bars 的对象")
        code = str(item.get("code") or "").strip()
        if not code:
            raise ValidationError("ETF 代码不能为空")
        if code in out:
            raise ValidationError("ETF 代码不能重复")
        out[code] = item.get("bars") or []  # type: ignore[assignment]
        names[code] = str(item.get("name") or code)
    return out, names


def align_series(
    series: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    min_required: int = 0,
) -> tuple[dict[str, list[dict[str, Any]]], list[str]]:
    """按交易日期取公共交集并升序对齐，返回 ``(aligned, common_dates)``。

    输入必须包含 2~3 个非空代码；每个代码的 bars 允许乱序，重复日期以后出现的
    记录为准。对齐后每条序列长度一致且日期一一对应。
    """
    codes = [str(code).strip() for code in series]
    if any(not code for code in codes):
        raise ValidationError("ETF 代码不能为空")
    if len(set(codes)) != len(codes):
        raise ValidationError("ETF 代码不能重复")
    if not MIN_LEGS <= len(codes) <= MAX_LEGS:
        raise ValidationError(f"组合回测需要 {MIN_LEGS}~{MAX_LEGS} 只不重复的 ETF")

    by_code: dict[str, dict[str, dict[str, Any]]] = {}
    for code in codes:
        raw = series.get(code)
        if raw is None:
            for key, value in series.items():
                if str(key).strip() == code:
                    raw = value
                    break
        if not raw:
            raise ValidationError(f"{code} 没有可用日线")
        by_code[code] = _clean_series(raw)
        if not by_code[code]:
            raise ValidationError(f"{code} 没有可用日线")

    common = set(by_code[codes[0]])
    for code in codes[1:]:
        common &= set(by_code[code])
    dates = sorted(common)
    if min_required and len(dates) < min_required:
        raise ValidationError(
            f"公共交易日不足：至少需要 {min_required} 根（建格历史 + 回测窗），当前 {len(dates)} 根"
        )
    aligned = {code: [by_code[code][day] for day in dates] for code in codes}
    return aligned, dates


def _normalize_weights(weights: Sequence[float] | None, count: int) -> list[float]:
    if weights is None:
        return [1.0 / count] * count
    values = [float(value) for value in weights]
    if len(values) != count:
        raise ValidationError("资金权重数量必须与 ETF 数量一致")
    if any((not math.isfinite(value)) or value <= 0 for value in values):
        raise ValidationError("资金权重必须为正数")
    total = sum(values)
    if total <= 0:
        raise ValidationError("资金权重之和必须大于 0")
    return [value / total for value in values]


def _returns(values: Sequence[float], base: float | None = None) -> list[float]:
    if not values:
        return []
    out: list[float] = []
    prev = float(base) if base and base > 0 else None
    if prev is not None:
        out.append(values[0] / prev - 1.0)
    for index in range(1, len(values)):
        prev = float(values[index - 1])
        if prev == 0:
            out.append(0.0)
        else:
            out.append(float(values[index]) / prev - 1.0)
    return out


def annualized_sharpe(returns: Sequence[float]) -> float:
    """按 ``TRADING_DAYS`` 年化的夏普比率（无风险利率按 0）。"""
    values = [float(value) for value in returns if math.isfinite(float(value))]
    if len(values) < 2:
        return 0.0
    mean = statistics.fmean(values)
    sd = statistics.stdev(values)
    if sd <= 1e-12:
        return 0.0
    return mean / sd * math.sqrt(TRADING_DAYS)


def max_drawdown_pct(equity: Sequence[float], *, initial: float | None = None) -> float:
    peak = float(initial) if initial and initial > 0 else 0.0
    worst = 0.0
    for value in equity:
        value = float(value)
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak * 100.0)
    return worst


def _pearson(left: Sequence[float], right: Sequence[float]) -> float:
    n = min(len(left), len(right))
    if n < 2:
        return 0.0
    xs = [float(left[i]) for i in range(n)]
    ys = [float(right[i]) for i in range(n)]
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 1e-18 or vy <= 1e-18:
        return 0.0
    cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    return max(-1.0, min(1.0, cov / math.sqrt(vx * vy)))


def correlation_matrix(
    returns_by_code: Mapping[str, Sequence[float]],
    codes: Sequence[str] | None = None,
) -> dict[str, Any]:
    """标的两两日收益率相关系数矩阵；样本不足或方差为 0 时记 0。"""
    order = list(codes or returns_by_code)
    values = [[1.0 if i == j else round(_pearson(returns_by_code[order[i]], returns_by_code[order[j]]), 6)
               for j in range(len(order))] for i in range(len(order))]
    return {"codes": order, "values": values, "matrix": values}


def _leg_curve(backtest: dict[str, Any], dates: Sequence[str]) -> list[dict[str, Any]]:
    curve = list(backtest.get("equity_curve") or [])
    out: list[dict[str, Any]] = []
    for index, date in enumerate(dates):
        point = curve[index] if index < len(curve) else {}
        equity = float(point.get("equity") or 0.0)
        holdings = float(point.get("position_value") or 0.0)
        out.append({
            "date": date,
            "trading_day": date,
            "equity": equity,
            "cash": equity - holdings,
            "holdings": holdings,
            "net_profit": equity - float(backtest.get("capital") or 0.0),
            "price": point.get("price"),
        })
    return out


def run_portfolio_backtest(
    series: Mapping[str, Sequence[Mapping[str, Any]]] | Sequence[Mapping[str, Any]],
    capital: float,
    weights: Sequence[float] | None = None,
    *,
    fee_pct: float = 0.025,
    min_fee: float = DEFAULT_MIN_FEE,
    stop_loss_pct: float = 5.0,
    init_position_pct: float = 0.0,
    stamp_tax_rate: float = 0.0,
    transfer_fee_pct: float = 0.0,
    spread_pct: float = DEFAULT_SPREAD_PCT,
    backtest_days: int = DEFAULT_BACKTEST_DAYS,
    min_history: int = MIN_HISTORY,
    min_calibration_days: int | None = None,
) -> dict[str, Any]:
    """运行 2~3 只 ETF 的联合网格回测。

    ``series`` 可以是 ``{code: bars}``，也可以是
    ``[{"code": ..., "name": ..., "bars": [...]}, ...]``。``weights`` 省略时等权；
    传入时按合计归一化（必须全为正数）。

    返回字段（节选）：
    - ``equity_curve`` / ``portfolio.equity_curve``：逐日组合权益、现金、持仓市值；
    - ``legs``：逐腿资金、网格、回测摘要与逐日权益；
    - ``portfolio`` / 顶层 ``sharpe`` / ``calmar`` / ``annual_pct`` / ``max_drawdown_pct``；
    - ``correlation``：标的两两日收益率相关系数矩阵（``matrix`` / ``values``）；
    - ``diversification``：组合回撤相对加权单腿最大回撤的降幅。
    """
    capital = float(capital)
    if not math.isfinite(capital) or capital <= 0:
        raise ValidationError("组合资金必须大于 0")
    if not math.isfinite(float(fee_pct)) or fee_pct < 0:
        raise ValidationError("佣金费率不能为负数")
    if not math.isfinite(float(min_fee)) or min_fee < 0:
        raise ValidationError("最低佣金不能为负数")
    if not math.isfinite(float(stop_loss_pct)) or stop_loss_pct < 0:
        raise ValidationError("破网止损比例不能为负数")
    if not 0 <= float(init_position_pct) <= 1:
        raise ValidationError("初始仓位必须在 0~1 之间")
    if not math.isfinite(float(stamp_tax_rate)) or stamp_tax_rate < 0:
        raise ValidationError("印花税税率不能为负数")
    if not math.isfinite(float(transfer_fee_pct)) or transfer_fee_pct < 0:
        raise ValidationError("过户费费率不能为负数")
    if not math.isfinite(float(spread_pct)) or spread_pct < 0:
        raise ValidationError("买卖价差不能为负数")
    if not isinstance(backtest_days, int) or backtest_days <= 0:
        raise ValidationError("回测窗天数必须为正整数")
    calibration_days = int(min_calibration_days if min_calibration_days is not None else min_history)
    if calibration_days < MIN_HISTORY:
        raise ValidationError(f"建格历史至少需要 {MIN_HISTORY} 根日线")

    raw_series, names = _coerce_legs(series)
    codes = [str(code).strip() for code in raw_series]
    aligned, common_dates = align_series(
        raw_series, min_required=calibration_days + int(backtest_days)
    )
    weight_list = _normalize_weights(weights, len(codes))
    total = len(common_dates)
    window_days = int(backtest_days)
    start_index = total - window_days
    if start_index < calibration_days:
        raise ValidationError(
            f"公共交易日不足：需要回测窗 {window_days} 日 + 窗口前 {calibration_days} 日"
            f"历史，实际 {total} 日；请补充前复权日线"
        )
    calibration_dates = common_dates[:start_index]
    window_dates = common_dates[start_index:]

    legs: list[dict[str, Any]] = []
    leg_curves: dict[str, list[dict[str, Any]]] = {}
    leg_returns: dict[str, list[float]] = {}
    for code, weight in zip(codes, weight_list, strict=True):
        bars = aligned[code]
        calibration = bars[:start_index]
        window = bars[start_index:]
        leg_capital = capital * weight
        main_grid, _aux_grid, _axis, _vol = grid_engine.build_grids(
            calibration,
            calibration[-1]["close"],
            leg_capital,
            True,
            1.0,
            spread_pct,
            fee_pct,
            min_fee,
            history_closes=[bar["close"] for bar in calibration],
        )
        if main_grid["shares_per_grid"] <= 0:
            raise ValidationError(
                f"{code} 每格资金不足一手（100 份），请增大组合资金或降低该腿权重"
            )
        backtest = run_backtest(
            window,
            main_grid,
            fee_pct,
            min_fee,
            init_position_pct,
            stop_loss_pct,
            stamp_tax_rate=stamp_tax_rate,
            transfer_fee_pct=transfer_fee_pct,
        )
        curve = _leg_curve(backtest, window_dates)
        for point in curve:
            point["net_profit"] = point["equity"] - leg_capital
        leg_curves[code] = curve
        leg_returns[code] = _returns([point["equity"] for point in curve], base=leg_capital)
        metrics = {key: value for key, value in backtest.items() if key != "equity_curve"}
        legs.append({
            "code": code,
            "name": names.get(code) or code,
            "weight": weight,
            "capital": leg_capital,
            "start_date": window_dates[0],
            "end_date": window_dates[-1],
            "grid": main_grid,
            "equity_curve": curve,
            "metrics": metrics,
            "backtest": backtest,
        })

    portfolio_curve: list[dict[str, Any]] = []
    for index, date in enumerate(window_dates):
        equity = sum(leg_curves[code][index]["equity"] for code in codes)
        holdings = sum(leg_curves[code][index]["holdings"] for code in codes)
        cash = sum(leg_curves[code][index]["cash"] for code in codes)
        portfolio_curve.append({
            "date": date,
            "trading_day": date,
            "equity": equity,
            "cash": cash,
            "holdings": holdings,
            "net_profit": equity - capital,
            # 显式别名，便于下游按验收口径直接断言组合三表。
            "portfolio_equity": equity,
            "portfolio_cash": cash,
            "portfolio_holdings": holdings,
        })

    equity_values = [point["equity"] for point in portfolio_curve]
    final_equity = equity_values[-1]
    net_profit = final_equity - capital
    # 组合逐日权益点来自各腿已发布的两点小数曲线；末日现金/持仓也取同一曲线，
    # 保证 `cash + holdings == equity` 与 `capital + net_profit` 在浮点误差内恒等。
    last_index = window_days - 1
    end_cash = sum(leg_curves[code][last_index]["cash"] for code in codes)
    end_holdings = sum(leg_curves[code][last_index]["holdings"] for code in codes)
    returns = _returns(equity_values, base=capital)
    annual_pct = (
        ((final_equity / capital) ** (TRADING_DAYS / window_days) - 1.0) * 100.0
        if final_equity > 0
        else -100.0
    )
    portfolio_dd = max_drawdown_pct(equity_values, initial=capital)
    calmar = annual_pct / portfolio_dd if portfolio_dd > 1e-12 else 0.0
    sharpe = annualized_sharpe(returns)
    corr = correlation_matrix(leg_returns, codes)
    leg_drawdowns = [
        float(leg["backtest"].get("max_drawdown_pct") or 0.0) for leg in legs
    ]
    weighted_leg_dd = sum(
        float(leg["weight"]) * dd for leg, dd in zip(legs, leg_drawdowns, strict=True)
    )
    max_leg_dd = max(leg_drawdowns, default=0.0)
    drawdown_reduction = weighted_leg_dd - portfolio_dd
    drawdown_reduction_ratio = (
        drawdown_reduction / weighted_leg_dd if weighted_leg_dd > 1e-12 else 0.0
    )
    off_diagonal = [
        corr["values"][i][j]
        for i in range(len(codes))
        for j in range(i + 1, len(codes))
    ]
    avg_corr = statistics.fmean(off_diagonal) if off_diagonal else 0.0
    weights_by_code = {code: weight for code, weight in zip(codes, weight_list, strict=True)}

    portfolio_metrics = {
        "return_pct": net_profit / capital * 100.0 if capital else 0.0,
        "net_profit": net_profit,
        "annual_pct": annual_pct,
        "sharpe": sharpe,
        "calmar": calmar,
        "max_drawdown_pct": portfolio_dd,
        "trading_days": window_days,
        "equity_curve": portfolio_curve,
    }
    return {
        "codes": codes,
        "weights": weights_by_code,
        "weights_list": weight_list,
        "capital": capital,
        "fee_pct": float(fee_pct),
        "min_fee": float(min_fee),
        "stop_loss_pct": float(stop_loss_pct),
        "init_position_pct": float(init_position_pct),
        "stamp_tax_rate": float(stamp_tax_rate),
        "transfer_fee_pct": float(transfer_fee_pct),
        "spread_pct": float(spread_pct),
        "aligned_days": total,
        "calibration_days": len(calibration_dates),
        "backtest_days": window_days,
        "calibration_start_date": calibration_dates[0],
        "calibration_end_date": calibration_dates[-1],
        "start_date": window_dates[0],
        "end_date": window_dates[-1],
        "trading_days": window_days,
        "lookahead_free": True,
        "net_profit": net_profit,
        "portfolio_net_profit": net_profit,
        "portfolio_cash": end_cash,
        "portfolio_holdings": end_holdings,
        "portfolio_equity": end_cash + end_holdings,
        "return_pct": portfolio_metrics["return_pct"],
        "annual_pct": annual_pct,
        "sharpe": sharpe,
        "calmar": calmar,
        "max_drawdown_pct": portfolio_dd,
        "end_cash": end_cash,
        "end_holding_value": end_holdings,
        "end_equity": end_cash + end_holdings,
        "equity_curve": portfolio_curve,
        "portfolio": portfolio_metrics,
        "legs": legs,
        "correlation": corr,
        "correlation_matrix": corr,
        "diversification": {
            "weighted_leg_max_drawdown_pct": weighted_leg_dd,
            "max_leg_max_drawdown_pct": max_leg_dd,
            "portfolio_max_drawdown_pct": portfolio_dd,
            "drawdown_reduction_pct": drawdown_reduction,
            "drawdown_reduction_ratio": drawdown_reduction_ratio,
            "avg_pairwise_correlation": avg_corr,
        },
    }


__all__ = [
    "DEFAULT_BACKTEST_DAYS",
    "DEFAULT_MIN_FEE",
    "DEFAULT_SPREAD_PCT",
    "MAX_LEGS",
    "MIN_BACKTEST_DAYS",
    "MIN_CALIBRATION_DAYS",
    "MIN_HISTORY",
    "MIN_LEGS",
    "TRADING_DAYS",
    "align_series",
    "annualized_sharpe",
    "correlation_matrix",
    "max_drawdown_pct",
    "run_portfolio_backtest",
]
