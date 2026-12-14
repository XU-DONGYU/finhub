"""独立的网格设计：ATR14（Wilder）、60 日高低点区间、固定锚定、等比档位。

不 import ``finhub.core``；只使用标准库与本包 ``engine`` 的佣金函数。
输入都是日线 K 线（dict：open/high/low/close/date 或 trading_day），
输出是 :func:`finhub.backtest5m.engine.run_backtest` 直接可用的 grid dict。

设计口径（与旧 grid 项目一致）：

- 间距目标 = ``k × ATR14%``（ATR14 用 Wilder 平滑、含跳空）；
- 区间 = 最近 60 日最高/最低，各留 0.15% 缓冲（×1.02 / ×0.98）；
- 区间过窄（<15%）时退回中轴 ±8%；
- 锚定价固定为测试窗开始前的最后一个日线收盘价，回测期间不重新锚定；
- 等比档位；最高档不买入；每格默认 100 股整数倍；
- 资金不足一手时按“最多可买档位数”反推最小间距并标记 ``capital_constrained``。
"""
from __future__ import annotations

import math
import statistics

from .engine import STAMP_TAX, commission, round_trip_cost_pct

BUFFER = 0.0015
MAIN_GAP_CAP = 0.08
RANGE_DAYS = 60
ATR_PERIOD = 14
LOT_SIZE = 100


def _bar_day(bar: dict) -> str:
    return str(bar.get("trading_day") or bar.get("date") or "")


def _bar_low(bar: dict) -> float:
    return float(bar["low"])


def _bar_high(bar: dict) -> float:
    return float(bar["high"])


def compute_atr(klines: list[dict], period: int = ATR_PERIOD) -> float:
    """Wilder ATR，含跳空缺口（与旧 grid 项目公式一致）。"""
    if not klines:
        return 0.0
    if len(klines) == 1:
        return float(klines[0]["high"]) - float(klines[0]["low"])
    trs: list[float] = []
    prev_close = float(klines[0]["close"])
    for bar in klines[1:]:
        high = float(bar["high"])
        low = float(bar["low"])
        tr = max(high - low, abs(high - prev_close), abs(low - prev_close))
        trs.append(tr)
        prev_close = float(bar["close"])
    if not trs:
        return 0.0
    n = min(max(int(period), 1), len(trs))
    atr = sum(trs[:n]) / n
    for tr in trs[n:]:
        atr = (atr * (n - 1) + tr) / n
    return atr


def compute_axis(closes: list[float]) -> dict:
    """中轴：60 日中位数（区间兜底时使用）。"""
    if not closes:
        raise ValueError("历史收盘价为空，无法计算中轴")
    n60 = closes[-min(RANGE_DAYS, len(closes)):]
    n20 = closes[-min(20, len(closes)):]
    return {
        "median60": statistics.median(n60),
        "mean60": sum(n60) / len(n60),
        "ma20": sum(n20) / len(n20),
        "ma60": sum(n60) / len(n60),
    }


def _snap_tick(price: float, tick_size: float) -> float:
    if tick_size <= 0:
        return round(price, 3)
    decimals = max(0, min(6, int(round(-math.log10(tick_size)))))
    return round(round(price / tick_size) * tick_size, decimals)


def _make_levels(
    lower: float, upper: float, gap: float, tick_size: float = 0.001
) -> list[float]:
    levels: list[float] = []
    price = lower
    guard = 0
    while price <= upper * (1 + 1e-9) and guard < 500:
        levels.append(_snap_tick(price, tick_size))
        price *= 1 + gap
        guard += 1
    if not levels:
        raise ValueError("网格档位生成失败，请扩大区间")
    if levels[-1] < upper * (1 - 1e-9):
        levels.append(_snap_tick(upper, tick_size))
    levels = sorted(set(level for level in levels if level > 0))
    if len(levels) < 2:
        raise ValueError("网格档位不足（少于 2 档），请增大资金或放宽区间")
    return levels


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def precompute_context(
    daily_bars: list[dict],
    *,
    anchor_price: float | None = None,
    min_daily_bars: int = 20,
    lower_override: float | None = None,
    upper_override: float | None = None,
    band_mode: str = "60d_hl",
) -> dict:
    """预计算日线上下文（ATR14、区间高低点、中轴与网格上下限），供同窗口多次 K 扫描复用。"""
    if not daily_bars:
        raise ValueError("日线为空，无法构建网格")
    if len(daily_bars) < int(min_daily_bars):
        raise ValueError(
            f"测试窗之前的日线只有 {len(daily_bars)} 根，至少需要 {int(min_daily_bars)} 根"
        )
    closes = [float(bar["close"]) for bar in daily_bars]
    if not all(close > 0 for close in closes):
        raise ValueError("日线收盘价必须全部大于 0")
    last_close = closes[-1]
    anchor = float(anchor_price) if anchor_price is not None else last_close
    if anchor <= 0:
        raise ValueError(f"锚定价必须大于 0，收到：{anchor}")

    atr = compute_atr(daily_bars, ATR_PERIOD)
    atr_pct = atr / last_close * 100.0 if last_close > 0 else 0.0
    if atr_pct <= 0:
        raise ValueError("ATR14 为 0，无法计算网格间距")

    window = daily_bars[-min(RANGE_DAYS, len(daily_bars)):]
    range_low = min(_bar_low(bar) for bar in window)
    range_high = max(_bar_high(bar) for bar in window)
    axis = compute_axis(closes)
    mode = str(band_mode or "60d_hl").strip().lower()
    if mode == "pct_250":
        pct_closes = sorted(closes[-min(250, len(closes)):])
        p15 = _quantile(pct_closes, 0.15)
        p85 = _quantile(pct_closes, 0.85)
        lower = max(p15 - 0.5 * atr, p15 * 0.90)
        upper = p85 + 0.5 * atr
        range_source = "250d_p15_p85"
    elif mode == "median_atr":
        med = axis["median60"]
        lower = max(med - 3.0 * atr, med * 0.70)
        upper = med + 3.0 * atr
        range_source = "median_3atr"
    else:
        mode = "60d_hl"
        lower = range_low * 1.02
        upper = range_high * 0.98
        range_source = "60d_high_low"
    if upper / lower - 1 < 0.15:
        lower = axis["median60"] * 0.92
        upper = axis["median60"] * 1.08
        range_source = "median_band"
    if anchor > upper:
        upper = anchor * 1.04
        range_source = f"{range_source}+anchor_high"
    if anchor < lower:
        lower = anchor * 0.96
        range_source = f"{range_source}+anchor_low"
    if lower_override is not None and lower_override > 0:
        lower = float(lower_override)
        range_source = "manual"
    if upper_override is not None and upper_override > 0:
        upper = float(upper_override)
        range_source = "manual"
    if upper <= lower:
        raise ValueError("网格区间计算异常，请检查上下限或日线数据")
    return {
        "last_close": last_close,
        "anchor": anchor,
        "anchor_date": _bar_day(daily_bars[-1]),
        "atr": atr,
        "atr_pct": atr_pct,
        "range_low": range_low,
        "range_high": range_high,
        "range_source": range_source,
        "range_days": len(window),
        "lower": lower,
        "upper": upper,
        "mode": mode,
    }


def build_grid(
    daily_bars: list[dict],
    *,
    capital: float,
    k: float,
    fee_pct: float = 0.025,
    min_fee: float = 5.0,
    spread_pct: float = 0.0,
    slippage_pct: float = 0.0,
    anchor_price: float | None = None,
    max_gap_pct: float | None = MAIN_GAP_CAP * 100,
    min_daily_bars: int = 20,
    stamp_tax_rate: float = STAMP_TAX,
    transfer_fee_pct: float = 0.0,
    tick_size: float = 0.001,
    lot_size: int = LOT_SIZE,
    lower_override: float | None = None,
    upper_override: float | None = None,
    single_lot: bool = False,
    auto_capital: bool = False,
    band_mode: str = "60d_hl",
    _context: dict | None = None,
) -> dict:
    """根据“测试窗之前”的日线构建一套固定主网格。

    所有用到的日线必须早于回测窗口（无未来函数由调用方保证）。
    返回 dict 包含 ``engine.run_backtest`` 需要的 ``capital`` /
    ``shares_per_grid`` / ``levels`` / ``gap_pct``，以及区间、ATR 等诊断字段。
    """
    capital = float(capital)
    if capital <= 0 and not (single_lot and auto_capital):
        raise ValueError(f"资金必须大于 0，收到：{capital}")
    if k <= 0:
        raise ValueError(f"网格密度 K 必须大于 0，收到：{k}")
    if fee_pct < 0 or min_fee < 0 or spread_pct < 0 or slippage_pct < 0:
        raise ValueError("费率 / 最低佣金 / 价差 / 滑点不能为负数")

    ctx = _context if _context is not None else precompute_context(
        daily_bars,
        anchor_price=anchor_price,
        min_daily_bars=min_daily_bars,
        lower_override=lower_override,
        upper_override=upper_override,
        band_mode=band_mode,
    )
    last_close = ctx["last_close"]
    anchor = ctx["anchor"]
    anchor_date = ctx["anchor_date"]
    atr = ctx["atr"]
    atr_pct = ctx["atr_pct"]
    range_low = ctx["range_low"]
    range_high = ctx["range_high"]
    range_source = ctx["range_source"]
    range_days = ctx["range_days"]
    lower = ctx["lower"]
    upper = ctx["upper"]
    mode = ctx["mode"]

    lot = max(int(lot_size or LOT_SIZE), 1)
    ref_amount = max((capital / 20.0) if capital > 0 else 0.0, anchor * lot)
    rt_pct = round_trip_cost_pct(
        ref_amount,
        fee_pct,
        min_fee,
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
    )
    min_gap = (
        spread_pct / 100.0
        + 2.0 * slippage_pct / 100.0
        + rt_pct / 100.0
        + BUFFER
    )
    gap_target = k * atr_pct / 100.0
    gap = max(gap_target, min_gap)
    cap_pct = (
        float(max_gap_pct)
        if (max_gap_pct is not None and float(max_gap_pct) > 0.0)
        else 0.0
    )
    if cap_pct > 0.0:
        cap = cap_pct / 100.0
        gap_capped = gap_target > cap + 1e-12
        gap = min(gap, cap)
        gap = max(gap, min_gap)
    else:
        gap_capped = False
    if gap <= 0:
        raise ValueError("网格间距计算失败（<=0）")

    levels = _make_levels(lower, upper, gap, tick_size=tick_size)
    buy_count = len(levels) - 1
    capital_constrained = False
    if single_lot:
        shares = lot
        if auto_capital or capital <= 0:
            est_needed = sum(
                lv * lot * (1.0 + fee_pct / 100.0 + transfer_fee_pct / 100.0 + slippage_pct / 100.0)
                + min_fee
                for lv in levels[:-1]
            )
            capital = round(max(est_needed * 1.01, anchor * lot), 2)
    else:
        per_grid_budget = capital / buy_count if buy_count > 0 else 0.0
        shares = (
            math.floor(per_grid_budget / (anchor * (1 + fee_pct / 100.0)) / lot)
            * lot
            if per_grid_budget > 0
            else 0
        )

        # 资金不足一手：按最多可买档位数反推所需最小间距，自动拉宽
        if shares <= 0 and anchor > 0:
            lot_cost = anchor * lot + commission(
                anchor * lot, fee_pct, min_fee
            )
            max_buy_levels = int(capital // lot_cost) if lot_cost > 0 else 0
            if max_buy_levels >= 1:
                required_gap = (upper / lower) ** (1.0 / max_buy_levels) - 1
                if required_gap > gap:
                    gap = max(required_gap, min_gap)
                    levels = _make_levels(lower, upper, gap, tick_size=tick_size)
                    buy_count = len(levels) - 1
                    per_grid_budget = capital / buy_count if buy_count > 0 else 0.0
                    shares = (
                        math.floor(
                            per_grid_budget
                            / (anchor * (1 + fee_pct / 100.0))
                            / lot
                        )
                        * lot
                        if per_grid_budget > 0
                        else 0
                    )
                    capital_constrained = True

    shares = max(int(shares), 0)
    grid_cost = shares * anchor
    capital_required = grid_cost * buy_count
    return {
        "lower": levels[0],
        "upper": levels[-1],
        "anchor_price": anchor,
        "anchor_date": anchor_date,
        "last_close": last_close,
        "atr14": atr,
        "atr_pct": atr_pct,
        "atr_period": ATR_PERIOD,
        "range_low": range_low,
        "range_high": range_high,
        "range_source": range_source,
        "range_days": range_days,
        "capital": capital,
        "shares_per_grid": shares,
        "lot_size": lot,
        "grid_cost": grid_cost,
        "capital_required": capital_required,
        "capital_utilization_pct": (
            capital_required / capital * 100.0 if capital else 0.0
        ),
        "capital_constrained": capital_constrained,
        "levels": levels,
        "level_count": len(levels),
        "buy_levels": buy_count,
        "gap_pct": gap * 100.0,
        "gap_target_pct": gap_target * 100.0,
        "min_gap_pct": min_gap * 100.0,
        "max_gap_pct": cap_pct,
        "gap_capped": bool(gap_capped),
        "round_trip_cost_pct": rt_pct,
        "k": float(k),
        "fee_pct": float(fee_pct),
        "min_fee": float(min_fee),
        "spread_pct": float(spread_pct),
        "slippage_pct": float(slippage_pct),
        "stamp_tax_rate": float(stamp_tax_rate),
        "transfer_fee_pct": float(transfer_fee_pct),
        "tick_size": float(tick_size),
        "band_mode": mode,
    }
