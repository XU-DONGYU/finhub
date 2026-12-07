"""实盘网格体检与宏观水温决策的纯计算内核（无 IO / 无网络 / 无数据库依赖）。"""
from __future__ import annotations

from typing import Any

# 严重度从高到低：破下沿(6) > 破上沿(5) > 单边趋势风险(4) > 逼近下沿(3) > 逼近上沿(2) > 无行情(1) > 正常(0)
SEVERITY_MAP = {
    "BREAK_DOWN": 6,
    "BREAK_UP": 5,
    "TREND_RISK": 4,
    "NEAR_LOW": 3,
    "NEAR_HIGH": 2,
    "NO_PRICE": 1,
    "NORMAL": 0,
}

STATUS_PRIORITY = {
    "active": 0,
    "watch": 1,
    "paused": 2,
    "closed": 3,
}


def _round_price(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def build_geometric_levels(
    lower: float,
    upper: float,
    step_pct: float,
    *,
    max_levels: int = 200,
) -> list[float]:
    """按等比格距 lower * (1 + step_pct)^i 生成区间内网格档位。"""
    if lower <= 0 or upper <= lower or step_pct <= 0:
        return []
    levels: list[float] = []
    cur = float(lower)
    cap = float(upper) * (1.0 + 1e-9)
    ratio = 1.0 + float(step_pct)
    for _ in range(max_levels):
        if cur > cap:
            break
        levels.append(_round_price(cur))
        cur *= ratio
    return levels


def evaluate_grid_position(
    grid: dict[str, Any],
    *,
    close: float | None,
    prev_close: float | None = None,
    adx: float | None = None,
    atr_pct: float | None = None,
    fee_pct: float = 0.0001,
    min_fee: float = 5.0,
) -> dict[str, Any]:
    """评估单只网格标的最新位置、上下挂单档位、最低佣金侵蚀与操作建议。"""
    lower = float(grid["lower_price"])
    upper = float(grid["upper_price"])
    step_pct = float(grid["step_pct"])
    lot_shares = int(grid.get("lot_shares") or 100)
    avg_cost = float(grid["avg_cost"]) if grid.get("avg_cost") not in (None, "") else None
    asset = str(grid.get("asset") or "etf")
    digits = 3 if asset in ("etf", "cb") else 2

    levels = build_geometric_levels(lower, upper, step_pct)
    level_count = len(levels)

    if close is None or close <= 0:
        return {
            "close": None,
            "prev_close": prev_close,
            "change_pct": None,
            "pnl_pct": None,
            "position_pct": None,
            "adx": adx,
            "atr_pct": atr_pct,
            "level_count": level_count,
            "next_buy_price": None,
            "next_sell_price": None,
            "lot_amount": None,
            "min_fee_warning": False,
            "effective_fee_pct": None,
            "health_status": "NO_PRICE",
            "health_label": "暂无行情",
            "tone": "idle",
            "severity": SEVERITY_MAP["NO_PRICE"],
            "action_hint": "本地暂无该标的最新收盘价，请先同步行情",
        }

    c = float(close)
    change_pct = (
        round((c - float(prev_close)) / float(prev_close) * 100.0, 2)
        if prev_close is not None and float(prev_close) > 0
        else None
    )
    pnl_pct = (
        round((c - avg_cost) / avg_cost * 100.0, 2)
        if avg_cost is not None and avg_cost > 0
        else None
    )
    span = upper - lower
    position_pct = round((c - lower) / span * 100.0, 1) if span > 0 else 0.0

    eps = max(c * 1e-5, 1e-6)
    buys = [lv for lv in levels if lv < c - eps]
    sells = [lv for lv in levels if lv > c + eps]
    next_buy = round(buys[-1], digits) if buys and c >= lower else None
    next_sell = round(sells[0], digits) if sells and c <= upper else None

    lot_amount = round(c * lot_shares, 2)
    actual_fee = max(lot_amount * float(fee_pct), float(min_fee)) if lot_amount > 0 else 0.0
    effective_fee_pct = round(actual_fee / lot_amount * 100.0, 4) if lot_amount > 0 else None
    min_fee_warning = bool(min_fee > 0 and lot_amount > 0 and lot_amount * float(fee_pct) < float(min_fee))

    if c < lower:
        status = "BREAK_DOWN"
        label = "已破下沿"
        tone = "bad"
        hint = f"跌破下沿 {round(lower, digits)}，暂缓盲目补仓，观察缩量企稳或下移网格"
    elif c > upper:
        status = "BREAK_UP"
        label = "已破上沿"
        tone = "info"
        hint = f"突破上沿 {round(upper, digits)}，网格已打空，考虑止盈或上移中枢重开"
    elif adx is not None and float(adx) >= 30.0:
        status = "TREND_RISK"
        label = "单边风险"
        tone = "warn"
        hint = f"ADX={float(adx):.1f} 走强防单边失控，收紧加仓节奏"
    elif position_pct <= 15.0:
        status = "NEAR_LOW"
        label = "逼近下沿"
        tone = "warn"
        buy_txt = f"买@{next_buy}" if next_buy is not None else "靠近下轨"
        hint = f"水位 {position_pct:.0f}% 接近下沿，确认资金充足（{buy_txt}）"
    elif position_pct >= 85.0:
        status = "NEAR_HIGH"
        label = "逼近上沿"
        tone = "info"
        sell_txt = f"卖@{next_sell}" if next_sell is not None else "靠近上轨"
        hint = f"水位 {position_pct:.0f}% 接近上沿，持仓较轻留意止盈（{sell_txt}）"
    else:
        status = "NORMAL"
        label = "正常运行"
        tone = "good"
        parts = []
        if next_buy is not None:
            parts.append(f"买@{next_buy}")
        if next_sell is not None:
            parts.append(f"卖@{next_sell}")
        pair_txt = " / ".join(parts) if parts else "按档位挂单"
        hint = f"区间水位 {position_pct:.0f}%，保持预设挂单（{pair_txt}）"

    return {
        "close": round(c, digits),
        "prev_close": round(float(prev_close), digits) if prev_close is not None else None,
        "change_pct": change_pct,
        "pnl_pct": pnl_pct,
        "position_pct": position_pct,
        "adx": round(float(adx), 1) if adx is not None else None,
        "atr_pct": round(float(atr_pct), 2) if atr_pct is not None else None,
        "level_count": level_count,
        "next_buy_price": next_buy,
        "next_sell_price": next_sell,
        "lot_amount": lot_amount,
        "min_fee_warning": min_fee_warning,
        "effective_fee_pct": effective_fee_pct,
        "health_status": status,
        "health_label": label,
        "tone": tone,
        "severity": SEVERITY_MAP[status],
        "action_hint": hint,
    }


def classify_market_regime(
    *,
    median_ret_5d: float | None = None,
    median_ret_20d: float | None = None,
    up_ratio: float | None = None,
    national_team_status: str | None = None,
    national_team_net_5d: float | None = None,
) -> dict[str, str]:
    """结合市场区间涨跌中位数与国家队资金状态，输出唯一市场水温与网格操作倾向。"""
    nt_status = str(national_team_status or "").strip()
    has_nt_support = nt_status in {"逆势护盘", "放量净申购"} or (
        national_team_net_5d is not None and float(national_team_net_5d) >= 20e8
    )
    has_nt_outflow = nt_status in {"放量净赎回", "净流出"} or (
        national_team_net_5d is not None and float(national_team_net_5d) <= -20e8
    )
    has_market_data = median_ret_5d is not None or median_ret_20d is not None

    if not has_market_data and not nt_status:
        return {
            "code": "NEUTRAL",
            "label": "中性观望",
            "tone": "idle",
            "suggestion": "本地行情或国家队追踪尚未同步完整，先按既定网格纪律运行。",
        }

    r5 = float(median_ret_5d) if median_ret_5d is not None else 0.0
    r20 = float(median_ret_20d) if median_ret_20d is not None else 0.0

    if has_nt_support and r20 < 8.0:
        return {
            "code": "SUPPORT_BOTTOM",
            "label": "护盘筑底",
            "tone": "good",
            "suggestion": "国家队有托底或放量净申购信号且中期未过热，适合维持现有网格或择机建仓低位标的。",
        }
    if r20 >= 8.0 or (r5 >= 4.0 and has_nt_outflow):
        return {
            "code": "OVERHEATED",
            "label": "单边过热",
            "tone": "warn",
            "suggestion": "区间涨幅偏大谨防追高，暂缓高位新开网格，已持有网格随涨兑现利润。",
        }
    if r20 <= -6.0 and not has_nt_support:
        return {
            "code": "WEAK_DRIFT",
            "label": "弱势阴跌",
            "tone": "bad",
            "suggestion": "中期中位数走弱且缺乏护盘脉冲，防守为主，适当拉宽格距或控制单票加仓节奏。",
        }
    if up_ratio is not None and up_ratio < 0.25 and r5 <= -3.0 and not has_nt_support:
        return {
            "code": "WEAK_DRIFT",
            "label": "弱势降温",
            "tone": "warn",
            "suggestion": "短期普跌且赚钱效应偏弱，留意实盘网格下沿资金安全垫。",
        }
    return {
        "code": "RANGE_BOUND",
        "label": "箱体震荡",
        "tone": "info",
        "suggestion": "市场处于温和震荡区间，属于网格策略黄金环境，按预设格距正常高抛低吸即可。",
    }
