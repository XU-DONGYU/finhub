"""网格核心：中轴/趋势/间距/主辅网格/回测/风险/单票分析编排。

纯函数，不导入 FastAPI / requests / sqlite3。K 线统一为 dict：
``{"date": "YYYY-MM-DD", "open": float, "high": float, "low": float,
"close": float, "volume": float, "amount": float}``

金额单位元；百分比字段为百分数值（1.2 表示 1.2%）。
旧实现中的 ``HTTPException(400, ...)`` 在此映射为
:class:`finhub.errors.ValidationError`，行情缺失映射为
:class:`finhub.errors.DataUnavailableError`。
"""
from __future__ import annotations

import dataclasses
import math
import re
import statistics
from collections.abc import Mapping
from typing import Any

from ..errors import DataUnavailableError, ValidationError
from .backtest import (
    STAMP_TAX,
    commission,
    round_trip_cost_pct,
    run_backtest,
)
from .indicators_vol import (
    TRADING_DAYS,
    bollinger,
    bollinger_bandwidth_series,
    compute_atr,
    compute_volatility,
    ema,
    linreg_slope,
    percentile_rank,
)
from .risk import collect_risks

BUFFER = 0.0015
MAIN_GAP_CAP = 0.08
AUX_GAP_CAP = 0.04
BACKTEST_DAYS = 120

__all__ = [
    "AUX_GAP_CAP",
    "BACKTEST_DAYS",
    "BUFFER",
    "MAIN_GAP_CAP",
    "STAMP_TAX",
    "TRADING_DAYS",
    "analyze_grid",
    "bollinger",
    "bollinger_bandwidth_series",
    "build_grids",
    "collect_risks",
    "commission",
    "compute_atr",
    "compute_axis",
    "compute_trend",
    "compute_volatility",
    "design_grid",
    "ema",
    "fit_score",
    "linreg_slope",
    "liquidity_grade",
    "percentile_rank",
    "round_trip_cost_pct",
    "run_backtest",
]


# ---------------------------------------------------------------------------
# 指标
# ---------------------------------------------------------------------------

def compute_axis(closes: list[float]) -> dict:
    if not closes:
        raise ValidationError("历史数据为空，无法计算中轴")
    n20 = closes[-min(20, len(closes)):]
    n60 = closes[-min(60, len(closes)):]
    median60 = statistics.median(n60)
    return {
        "median60": median60,
        "mean60": sum(n60) / len(n60),
        "ma20": sum(n20) / len(n20),
        "ma60": sum(n60) / len(n60),
        "recommended": median60,
    }


def compute_trend(klines: list[dict]) -> tuple[float, float]:
    """返回 (20日趋势%, 60日趋势%)。"""
    closes = [k["close"] for k in klines]
    res = {}
    for name, n in (("t20", 20), ("t60", 60)):
        vals = closes[-min(n, len(closes)):]
        if not vals or vals[0] <= 0:
            res[name] = 0.0
            continue
        slope = linreg_slope(vals)
        res[name] = slope * (len(vals) - 1) / vals[0] * 100
    return res["t20"], res["t60"]


def fit_score(
    trend20: float,
    trend60: float,
    pct_b: float,
    atr_pct: float,
    squeeze: bool = False,
) -> int:
    score = 70
    a60 = abs(trend60)
    if a60 < 5:
        score += 15
    elif a60 <= 12:
        score += 5
    elif a60 <= 20:
        score -= 20
    else:
        score -= 35
    if 0.2 <= pct_b <= 0.8:
        score += 10
    elif pct_b < 0.05 or pct_b > 0.95:
        score -= 10
    if 1.5 <= atr_pct <= 4:
        score += 10
    elif atr_pct < 0.8:
        score -= 10
    elif atr_pct > 6:
        score -= 5
    if squeeze:
        score = min(score - 25, 45)
    return max(5, min(95, score))


def liquidity_grade(spread_pct: float, amount_wan: float) -> tuple[str, str]:
    """返回 (综合评级, 评级依据)。"""
    if spread_pct <= 0.15:
        s = "好"
    elif spread_pct <= 0.5:
        s = "中"
    else:
        s = "差"
    amt = amount_wan * 1e4
    if amt >= 3e8:
        a = "好"
    elif amt >= 1e8:
        a = "中"
    else:
        a = "差"
    if s == "差" or a == "差":
        grade = "差"
    elif s == "好" and a == "好":
        grade = "好"
    else:
        grade = "中"
    return grade, f"价差{s} / 成交额{a}"


# ---------------------------------------------------------------------------
# 网格设计
# ---------------------------------------------------------------------------

def design_grid(
    lower: float,
    upper: float,
    price: float,
    capital: float,
    sigma_daily: float,
    atr_pct: float,
    spread_pct: float,
    fee_pct: float,
    gap_ratio: float,
    sigma_mult: float,
    atr_anchor: float,
    gap_cap: float,
    min_fee: float = 0.0,
    gap_scale: float = 1.0,
    gap_override: float | None = None,
) -> dict:
    """
    设计一套等比网格。

    gap_ratio: 成本门槛倍数（主1.2 / 辅1.0）
    sigma_mult: 日波动率倍数（主1.0 / 辅0.7）
    atr_anchor: ATR% 锚定倍数（主0.70 / 辅0.55，对应 file.md 的 0.65~0.80）
    """
    if upper <= lower or price <= 0 or capital <= 0:
        raise ValidationError("网格区间计算异常，数据不足或价格异常")

    # 用偏保守的每格金额估算最低成本门槛（最低佣金对小资金影响很大）
    ref_amount = max(capital / 20.0, price * 100)
    rt_pct = round_trip_cost_pct(ref_amount, fee_pct, min_fee)
    min_gap = spread_pct / 100 + rt_pct / 100 + BUFFER

    atr_gap = atr_anchor * atr_pct / 100.0
    sigma_gap = sigma_mult * sigma_daily
    if gap_override is not None:
        gap = max(gap_override, min_gap)
    else:
        gap = max(gap_ratio * min_gap, atr_gap, sigma_gap) * max(gap_scale, 0.01)
    gap = min(gap, gap_cap)
    gap = max(gap, min_gap)
    if gap <= 0:
        gap = 0.003

    def make_levels(g: float) -> list[float]:
        out: list[float] = []
        p = lower
        guard = 0
        while p <= upper * (1 + 1e-9) and guard < 500:
            out.append(round(p, 3))
            p *= (1 + g)
            guard += 1
        if not out:
            raise ValidationError("网格档位生成失败，请扩大区间")
        if out[-1] < upper * (1 - 1e-9):
            out.append(round(upper, 3))
        out = sorted(set(out))
        if len(out) < 2:
            raise ValidationError("网格档位不足，请扩大区间或放宽资金")
        return out

    levels = make_levels(gap)
    buy_cnt = len(levels) - 1  # 最高档不买入（防踏空保护）
    per_grid_budget = capital / buy_cnt
    shares = math.floor(
        per_grid_budget / (price * (1 + fee_pct / 100.0)) / 100
    ) * 100
    capital_constrained = False

    # 资金不足一手时，按“最多可买档位数”反推所需最小间距，自动拉宽
    if shares <= 0:
        lot_cost = price * 100 + commission(price * 100, fee_pct, min_fee)
        max_buy_levels = int(capital // lot_cost)
        if max_buy_levels >= 1:
            required_gap = (upper / lower) ** (1.0 / max_buy_levels) - 1
            if required_gap > gap:
                gap = max(required_gap, min_gap)
                levels = make_levels(gap)
                capital_constrained = True
                buy_cnt = len(levels) - 1
                per_grid_budget = capital / buy_cnt
                shares = math.floor(
                    per_grid_budget / (price * (1 + fee_pct / 100.0)) / 100
                ) * 100

    shares = max(shares, 0)
    grid_cost = shares * price
    capital_required = grid_cost * buy_cnt

    return {
        "lower": levels[0],
        "upper": levels[-1],
        "gap_pct": gap * 100,
        "atr_gap_pct": atr_gap * 100,
        "levels": levels,
        "capital": capital,
        "shares_per_grid": shares,
        "grid_cost": grid_cost,
        "capital_required": capital_required,
        "capital_utilization_pct": capital_required / capital * 100 if capital else 0,
        "round_trip_cost_pct": rt_pct,
        "min_gap_pct": min_gap * 100,
        "capital_constrained": capital_constrained,
        "gap_scale": gap_scale,
        "gap_override_pct": gap_override * 100 if gap_override is not None else None,
    }


def build_grids(
    klines: list[dict],
    price: float,
    capital: float,
    single: bool,
    main_ratio: float,
    spread_pct: float,
    fee_pct: float,
    min_fee: float,
    history_closes: list[float] | None = None,
    gap_scale: float = 1.0,
    gap_override: float | None = None,
) -> tuple[dict, dict, dict, dict]:
    """基于给定K线构建主/辅网格，返回 (主网格, 辅网格, 中轴, 波动率)。"""
    if not klines:
        raise ValidationError("历史数据为空，无法构建网格")
    closes = [k["close"] for k in klines]
    axis = compute_axis(closes)
    vol = compute_volatility(klines, history_closes=history_closes or closes)
    sigma_daily = vol["sigma_daily_pct"] / 100

    window60 = klines[-min(60, len(klines)):]
    low60 = min(k["low"] for k in window60)
    high60 = max(k["high"] for k in window60)
    lower = low60 * 1.02
    upper = high60 * 0.98
    if upper / lower - 1 < 0.15:
        lower, upper = axis["recommended"] * 0.92, axis["recommended"] * 1.08
    if price > upper:
        upper = price * 1.04
    if price < lower:
        lower = price * 0.96

    main_capital = capital * (1.0 if single else main_ratio)
    aux_capital = 0 if single else capital * (1 - main_ratio)

    main_grid = design_grid(
        lower,
        upper,
        price,
        main_capital,
        sigma_daily,
        vol["atr_pct"],
        spread_pct,
        fee_pct,
        1.2,
        1.0,
        0.70,
        MAIN_GAP_CAP,
        min_fee,
        gap_scale,
        gap_override,
    )

    if single:
        aux_grid = {
            **main_grid,
            "capital": 0,
            "shares_per_grid": 0,
            "grid_cost": 0,
            "capital_required": 0,
            "capital_utilization_pct": 0,
        }
    else:
        k20 = klines[-min(20, len(klines)):]
        low20 = min(k["low"] for k in k20)
        high20 = max(k["high"] for k in k20)
        al = max(axis["recommended"] * 0.92, low20 * 1.01)
        au = min(axis["recommended"] * 1.08, high20 * 0.99)
        if au / al - 1 < 0.06:
            al, au = axis["recommended"] * 0.94, axis["recommended"] * 1.06
        al = max(al, main_grid["lower"])
        au = min(au, main_grid["upper"])
        if au / al - 1 < 0.04:
            al = max(main_grid["lower"], axis["recommended"] * 0.98)
            au = min(main_grid["upper"], axis["recommended"] * 1.02)
        try:
            aux_grid = design_grid(
                al,
                au,
                price,
                aux_capital,
                sigma_daily,
                vol["atr_pct"],
                spread_pct,
                fee_pct,
                1.0,
                0.7,
                0.55,
                AUX_GAP_CAP,
                min_fee,
                gap_scale,
                gap_override,
            )
        except ValidationError:
            aux_grid = {
                **main_grid,
                "capital": aux_capital,
                "shares_per_grid": 0,
                "grid_cost": 0,
                "capital_required": 0,
                "capital_utilization_pct": 0,
            }

    return main_grid, aux_grid, axis, vol


# ---------------------------------------------------------------------------
# 单票分析编排
# ---------------------------------------------------------------------------

def _market_prefix(code: str) -> str:
    """旧 parse_code 的市场前缀规则（sh/sz/bj）。"""
    value = (code or "").strip().lower()
    m = re.match(r"^(sh|sz|bj)?(\d{6})$", value)
    if not m:
        raise ValidationError(
            "股票代码格式错误，请输入6位数字或带 sh/sz/bj 前缀，如 600000 / sz000001"
        )
    prefix, digits = m.group(1), m.group(2)
    if not prefix:
        if digits[0] in "659":
            prefix = "sh"
        elif digits[0] in "023":
            prefix = "sz"
        elif digits[0] in "48":
            prefix = "bj"
        else:
            prefix = "sh"
    return prefix


def _level_price(level: Any) -> float:
    if isinstance(level, Mapping):
        return float(level.get("p") or 0.0)
    return float(level[0]) if len(level) > 0 else 0.0


def _level_volume(level: Any) -> float:
    if isinstance(level, Mapping):
        return float(level.get("v") or 0.0)
    return float(level[1]) if len(level) > 1 else 0.0


def _normalize_quote(quote: Any) -> dict:
    """接受 dict、``sources.base.Quote`` 的 dict 形式或 Quote 实例。"""
    if isinstance(quote, Mapping):
        q = dict(quote)
    elif dataclasses.is_dataclass(quote):
        q = dataclasses.asdict(quote)
    else:
        raise ValidationError("quote 必须是 dict 或 sources.base.Quote 的 dict 形式")
    for key in ("name", "code", "price"):
        if key not in q:
            raise DataUnavailableError(f"行情快照缺少字段：{key}")
    q["bid"] = list(q.get("bid") or ())
    q["ask"] = list(q.get("ask") or ())
    if q.get("amount_wan") is None:
        # sources.base.Quote.amount 单位为元；旧系统行情字段为万元。
        q["amount_wan"] = float(q.get("amount") or 0.0) / 1e4
    return q


def _bar_dict(bar: Any) -> dict:
    if isinstance(bar, Mapping):
        return dict(bar)
    if dataclasses.is_dataclass(bar):
        return dataclasses.asdict(bar)
    raise ValidationError("K线必须是 dict（date/open/high/low/close/volume/amount）")


def analyze_grid(
    bars: list[dict],
    quote: dict,
    *,
    capital: float = 100_000,
    fee_pct: float = 0.025,
    min_fee: float = 5.0,
    main_ratio: float = 0.7,
    init_position: float = 0.0,
    stop_loss_pct: float = 5.0,
    version: str = "1.0.0",
) -> dict:
    """完整单票分析：指标 → 主/辅网格 → 校准 → 回测 → 风险。

    ``bars`` 为完整历史（服务层通常传 250 日），内部取最近
    :data:`BACKTEST_DAYS` 根做回测与展示；``history_closes`` 用完整历史，
    回测参数只用回测窗口之前的数据校准（避免未来函数）。
    """
    q = _normalize_quote(quote)
    all_klines = [_bar_dict(b) for b in bars]
    if len(all_klines) < 30:
        raise ValidationError(
            f"{q['name']} 历史K线不足30个交易日，不适合做网格分析"
        )
    single = main_ratio >= 0.999
    prefix = _market_prefix(q["code"])

    klines = all_klines[-BACKTEST_DAYS:]
    history_closes = [k["close"] for k in all_klines]
    high_52w = max(k["high"] for k in all_klines)
    low_52w = min(k["low"] for k in all_klines)

    bid = q["bid"]
    ask = q["ask"]
    ask0 = _level_price(ask[0]) if ask else 0.0
    bid0 = _level_price(bid[0]) if bid else 0.0
    mid = (ask0 + bid0) / 2 if ask0 > 0 and bid0 > 0 else q["price"]
    spread = (ask0 - bid0) / mid if (mid and ask0 > 0 and bid0 > 0) else 0.0
    spread_pct = max(spread, 0.0) * 100
    bid_depth = sum(_level_price(b) * _level_volume(b) * 100 for b in bid)
    grade, grade_reason = liquidity_grade(spread_pct, q["amount_wan"])

    main_grid, aux_grid, axis, vol = build_grids(
        klines,
        q["price"],
        capital,
        single,
        main_ratio,
        spread_pct,
        fee_pct,
        min_fee,
        history_closes=history_closes,
    )
    if main_grid["shares_per_grid"] <= 0:
        raise ValidationError(
            f"主网格每格资金不足一手（100股）约需 {100 * q['price']:.0f} 元/格，"
            "请增大总资金或换低价标的"
        )

    trend20, trend60 = compute_trend(klines)
    boll_range = vol["boll_upper"] - vol["boll_lower"]
    pct_b = (q["price"] - vol["boll_lower"]) / boll_range if boll_range > 0 else 0.5
    pct_b = max(0.0, min(1.0, pct_b))

    if abs(trend20) >= 8 and abs(trend60) >= 12 and trend20 * trend60 > 0:
        regime = "单边趋势 ⚠️"
    elif abs(trend20) >= 8:
        regime = "短期趋势"
    elif vol["squeeze"]:
        regime = "波动挤压 ⚠️"
    else:
        regime = "区间震荡 ✅"

    score = fit_score(trend20, trend60, pct_b, vol["atr_pct"], vol["squeeze"])

    # 回测参数只用回测起点之前的数据校准，避免未来函数
    bt_start_idx = max(0, len(all_klines) - len(klines))
    calib = all_klines[:bt_start_idx]
    used_calibration = len(calib) >= 60
    if used_calibration:
        bt_main_grid, bt_aux_grid, _, _ = build_grids(
            calib,
            calib[-1]["close"],
            capital,
            single,
            main_ratio,
            spread_pct,
            fee_pct,
            min_fee,
            history_closes=[k["close"] for k in calib],
        )
    else:
        bt_main_grid, bt_aux_grid = main_grid, aux_grid

    bt_main = run_backtest(
        klines, bt_main_grid, fee_pct, min_fee, init_position, stop_loss_pct
    )
    bt_aux = (
        None
        if (single or bt_aux_grid["shares_per_grid"] <= 0)
        else run_backtest(
            klines, bt_aux_grid, fee_pct, min_fee, init_position, stop_loss_pct
        )
    )
    backtest_meta = {
        "used_calibration": used_calibration,
        "calibration_days": len(calib),
        "start_date": klines[0]["date"],
        "end_date": klines[-1]["date"],
        "main_lower": bt_main_grid["lower"],
        "main_upper": bt_main_grid["upper"],
        "main_gap_pct": bt_main_grid["gap_pct"],
        "main_shares_per_grid": bt_main_grid["shares_per_grid"],
        "lookahead_free": used_calibration,
    }

    params = {
        "capital": capital,
        "fee_pct": fee_pct,
        "min_fee": min_fee,
        "main_ratio": main_ratio,
        "single_grid": single,
        "init_position_pct": init_position,
        "stop_loss_pct": stop_loss_pct,
        "backtest_days": len(klines),
    }
    data = {
        "params": params,
        "quote": {
            "name": q["name"],
            "code": q["code"],
            "market_code": prefix,
            "price": q["price"],
            "change": q.get("change", 0.0),
            "change_pct": q.get("change_pct", 0.0),
            "amount_wan": q["amount_wan"],
            "turnover_pct": q.get("turnover_pct", 0.0),
            "amplitude_pct": q.get("amplitude_pct", 0.0),
            "high": q.get("high", 0.0),
            "low": q.get("low", 0.0),
            "high_52w": high_52w,
            "low_52w": low_52w,
            "total_mv": q.get("total_mv", 0.0),
            "pe_ttm": q.get("pe_ttm", 0.0),
        },
        "liquidity": {
            "grade": grade,
            "grade_reason": grade_reason,
            "spread_pct": spread_pct,
            "bid_depth_yuan": bid_depth,
        },
        "kline_tail": klines,
        "axis": axis,
        "volatility": vol,
        "trend": {
            "trend20_pct": trend20,
            "trend60_pct": trend60,
            "pct_b": pct_b,
            "regime": regime,
            "fit_score": score,
        },
        "main_grid": main_grid,
        "aux_grid": aux_grid,
        "round_trip_cost_pct": main_grid["round_trip_cost_pct"],
        "min_gap_pct": main_grid["min_gap_pct"],
        "backtest": {"main": bt_main, "aux": bt_aux},
        "backtest_meta": backtest_meta,
        "risks": [],
        "version": version,
    }
    data["risks"] = collect_risks(data)
    return data
