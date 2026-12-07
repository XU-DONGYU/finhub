"""市场环境判定器（Regime Tag）：融合 20 日全市场区间强弱与 5 日国家队资金流向。

纯计算模块，无任何 DB / FastAPI / HTTP 依赖；输出结构化状态标签、依据及网格联动参数。
"""
from __future__ import annotations

import math
from typing import Any

APPLICABLE_ASSETS: tuple[str, ...] = ("stock", "etf", "cb")
REGIME_LOOKBACK_COMPARE_DAYS = 20
REGIME_LOOKBACK_FLOW_DAYS = 5
NATIONAL_ACTIVE_NET_THRESHOLD = 3_000_000_000.0  # 近 5 日国家队累计净申购 ≥ 30 亿元

# 4 档判定阈值（均可在常量区集中调整）
SUPPORT_MEDIAN_MAX = -3.0
SUPPORT_UP_RATIO_MAX = 40.0
SUPPORT_COUNTER_MEDIAN_MAX = 1.0

OVERHEATED_MEDIAN_MIN = 6.0
OVERHEATED_UP_RATIO_MIN = 65.0
OVERHEATED_STRONG_MEDIAN_MIN = 10.0

WEAK_MEDIAN_MAX = -3.0
WEAK_UP_RATIO_MAX = 35.0


def _opt_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _opt_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _build_grid_adjustment(
    *,
    lower_shift_pct: float,
    upper_shift_pct: float,
    base_ratio_scale: float,
    note: str,
) -> dict[str, Any]:
    has_adj = (
        abs(lower_shift_pct) > 1e-9
        or abs(upper_shift_pct) > 1e-9
        or abs(base_ratio_scale - 1.0) > 1e-9
    )
    return {
        "has_adjustment": has_adj,
        "lower_shift_pct": float(lower_shift_pct),
        "upper_shift_pct": float(upper_shift_pct),
        "base_ratio_scale": float(base_ratio_scale),
        "gap_scale": 1.0,
        "note": note,
    }


def evaluate_market_regime(
    compare_summary: dict[str, Any] | None,
    national_flow: dict[str, Any] | None,
) -> dict[str, Any]:
    """根据近 20 日全市场区间统计与近 5 日国家队资金流，输出市场环境判定结果。"""
    comp = compare_summary if isinstance(compare_summary, dict) else {}
    summary_node = comp.get("summary") if isinstance(comp.get("summary"), dict) else comp

    comp_has_data = bool(comp.get("has_data"))
    matched_count = _opt_int(summary_node.get("matched_count"), 0)
    up_count = _opt_int(summary_node.get("up_count"), 0)
    down_count = _opt_int(summary_node.get("down_count"), 0)
    median_ret = _opt_float(summary_node.get("median_return_pct"))
    effective_from = comp.get("effective_from")
    effective_to = comp.get("effective_to")
    max_date = comp.get("max_date")
    up_ratio_pct = round(up_count / matched_count * 100.0, 1) if matched_count > 0 else None

    nf = national_flow if isinstance(national_flow, dict) else {}
    flow_synced = bool(nf.get("synced"))
    flow_as_of = nf.get("as_of")
    flow_days = max(1, _opt_int(nf.get("days"), REGIME_LOOKBACK_FLOW_DAYS))
    net_amount = _opt_float(nf.get("net_amount")) or 0.0
    latest_net_amount = _opt_float(nf.get("latest_net_amount"))
    has_counter = bool(nf.get("has_counter")) if flow_synced else False
    has_signal = bool(nf.get("has_signal")) if flow_synced else False
    max_z = _opt_float(nf.get("max_z")) if flow_synced else None
    national_active = flow_synced and (
        has_counter
        or (has_signal and net_amount > 0.0)
        or (net_amount >= NATIONAL_ACTIVE_NET_THRESHOLD)
    )
    net_amount_yi = round(net_amount / 1e8, 2) if flow_synced else None

    compare_evidence = {
        "has_data": comp_has_data and matched_count > 0 and median_ret is not None,
        "days": REGIME_LOOKBACK_COMPARE_DAYS,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "median_return_pct": median_ret,
        "up_ratio_pct": up_ratio_pct,
        "up_count": up_count,
        "down_count": down_count,
        "matched_count": matched_count,
    }
    national_evidence = {
        "synced": flow_synced,
        "as_of": flow_as_of,
        "days": flow_days,
        "net_amount": round(net_amount, 2) if flow_synced else None,
        "net_amount_yi": net_amount_yi,
        "latest_net_amount": round(latest_net_amount, 2) if (flow_synced and latest_net_amount is not None) else None,
        "has_counter": has_counter,
        "has_signal": has_signal,
        "max_z": round(max_z, 2) if max_z is not None else None,
        "active": national_active,
    }

    as_of = effective_to or max_date or flow_as_of
    flow_tail = (
        f"国家队近{flow_days}日净流 {'+' if net_amount_yi >= 0 else ''}{net_amount_yi:.1f} 亿"
        if flow_synced and net_amount_yi is not None
        else "国家队数据待同步"
    )

    if not compare_evidence["has_data"] or median_ret is None or up_ratio_pct is None:
        code = "unknown"
        label = "数据待同步"
        tone = "idle"
        has_data = False
        summary = "本地股票日线不足 20 个交易日，暂无法判定市场环境；请先同步全市场日线。"
        grid_adj = _build_grid_adjustment(
            lower_shift_pct=0.0,
            upper_shift_pct=0.0,
            base_ratio_scale=1.0,
            note="数据待同步，保持基准网格参数不变",
        )
        screener_filter = {"waterline": None, "label": None}
    elif (
        ((median_ret <= SUPPORT_MEDIAN_MAX or up_ratio_pct < SUPPORT_UP_RATIO_MAX) and national_active)
        or (has_counter and median_ret <= SUPPORT_COUNTER_MEDIAN_MAX)
    ):
        code = "support_bottom"
        label = "护盘筑底"
        tone = "good"
        has_data = True
        summary = (
            f"近20日中位数 {median_ret:+.2f}%（上涨占比 {up_ratio_pct:.1f}%），{flow_tail}"
            f"{'且触发逆势护盘' if has_counter else '托底活跃'}：适合低水位建仓，上沿适度放宽防反弹卖飞。"
        )
        grid_adj = _build_grid_adjustment(
            lower_shift_pct=0.0,
            upper_shift_pct=4.0,
            base_ratio_scale=1.25,
            note="上沿 +4%，建议底仓 ×1.25（保持 ATR 格距不变）",
        )
        screener_filter = {"waterline": "low", "label": "按环境筛选：只看低水位 ≤30%"}
    elif (median_ret >= OVERHEATED_MEDIAN_MIN and up_ratio_pct >= OVERHEATED_UP_RATIO_MIN) or (
        median_ret >= OVERHEATED_STRONG_MEDIAN_MIN
    ):
        code = "overheated"
        label = "单边过热"
        tone = "warn"
        has_data = True
        summary = (
            f"近20日中位数 {median_ret:+.2f}%（上涨占比 {up_ratio_pct:.1f}%），市场显著走强过热"
            f"（{flow_tail}）：谨防高位追涨被套，建议底仓减半、下沿略抬升防摊薄。"
        )
        grid_adj = _build_grid_adjustment(
            lower_shift_pct=2.0,
            upper_shift_pct=0.0,
            base_ratio_scale=0.5,
            note="下沿 +2%，建议底仓 ×0.50（保持 ATR 格距不变）",
        )
        screener_filter = {"waterline": "not_high", "label": "按环境筛选：排除高位 ≥70%"}
    elif (median_ret <= WEAK_MEDIAN_MAX or up_ratio_pct < WEAK_UP_RATIO_MAX) and not national_active:
        code = "weak_downtrend"
        label = "弱势阴跌"
        tone = "bad"
        has_data = True
        summary = (
            f"近20日中位数 {median_ret:+.2f}%（上涨占比 {up_ratio_pct:.1f}%），且{flow_tail}未显著托底："
            "严防单边阴跌接飞刀，建议下沿下拓 -5%、底仓减半保留现金。"
        )
        grid_adj = _build_grid_adjustment(
            lower_shift_pct=-5.0,
            upper_shift_pct=0.0,
            base_ratio_scale=0.5,
            note="下沿 -5%，建议底仓 ×0.50（保持 ATR 格距不变）",
        )
        screener_filter = {"waterline": "low", "label": "按环境筛选：只看低水位 ≤30%"}
    else:
        code = "range_bound"
        label = "箱体震荡"
        tone = "info"
        has_data = True
        summary = (
            f"近20日中位数 {median_ret:+.2f}%（上涨占比 {up_ratio_pct:.1f}%），{flow_tail}："
            "整体处于典型震荡区间，适合按标准对称参数正常开网运行。"
        )
        grid_adj = _build_grid_adjustment(
            lower_shift_pct=0.0,
            upper_shift_pct=0.0,
            base_ratio_scale=1.0,
            note="箱体震荡黄金期，维持标准基准区间与底仓",
        )
        screener_filter = {"waterline": None, "label": None}

    return {
        "code": code,
        "label": label,
        "tone": tone,
        "summary": summary,
        "as_of": as_of,
        "applicable_assets": list(APPLICABLE_ASSETS),
        "has_data": has_data,
        "evidence": {
            "compare_20d": compare_evidence,
            "national_team_5d": national_evidence,
        },
        "grid_adjustment": grid_adj,
        "screener_filter": screener_filter,
    }
