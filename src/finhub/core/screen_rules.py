"""硬过滤 → 打分排序 → 网格参数建议 → 理由/风险提示。

规则来源：
  - 《网格标的筛选指南.md》§4 打分卡、§5 标的池建议
  - 《可转债网格手册.md》§6.1 硬过滤、§6.2 打分卡、§7 网格参数建议

纯函数；items 为 dict（含 metric 字段与可选 _cb/_stock_metrics），原地补充结果。
口径与旧 grid-screener/app/rules.py 一致。
"""
from __future__ import annotations

import math
from typing import Any, Iterable

from . import screen_config as config


# ------------------------------------------------------------------ 通用小工具
def clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def range_score(x: float | None, low: float, high: float) -> float:
    """落在 [low, high] 得 1 分，越远越低（线性衰减到 0）。"""
    if x is None or not math.isfinite(x):
        return 0.5
    if high <= low:
        return 0.5
    if low <= x <= high:
        return 1.0
    span = high - low
    if x < low:
        return clamp(1.0 - (low - x) / span, 0.0, 1.0)
    return clamp(1.0 - (x - high) / span, 0.0, 1.0)


def _ranks(values: Iterable[float | None]) -> list[float]:
    """池内百分位（0..1），None 记 0.5。数值越大 rank 越大。"""
    vals = list(values)
    indexed = [(v, i) for i, v in enumerate(vals) if v is not None and math.isfinite(v)]
    out = [0.5] * len(vals)
    if not indexed:
        return out
    indexed.sort(key=lambda x: x[0])
    n = len(indexed)
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][0] == indexed[i][0]:
            j += 1
        # 并列取平均序位
        rank = (i + j) / 2.0 / max(n - 1, 1)
        for k in range(i, j + 1):
            out[indexed[k][1]] = rank
        i = j + 1
    return out


def mean_score(*parts: float) -> float:
    return sum(parts) / len(parts) if parts else 0.5


# ------------------------------------------------------------------ 硬过滤
def _fmt_amount(value: float | None, unit: str = "元") -> str:
    if value is None:
        return "--"
    if value >= 1e8:
        return f"{value / 1e8:.2f} 亿{unit}"
    if value >= 1e4:
        return f"{value / 1e4:.0f} 万{unit}"
    return f"{value:.0f} {unit}"


def _fmt_pct(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "--"
    return f"{value * 100:.{digits}f}%"


def _name_is_st(name: str) -> bool:
    upper = (name or "").upper().replace(" ", "")
    return "ST" in upper or "退" in (name or "")


def _listing_threshold_detail(min_days: int) -> str:
    """把上市天数阈值渲染成用户可读文案（365 天 = 1 年，730 天 = 2 年）。

    阈值来自 ``screen_config.THRESHOLDS``，不能把「2 年」硬编码在文案里；
    非整年阈值展示近似年数，不足 1 年只展示天数，避免出现 365 天却写 2 年。
    """
    if min_days <= 0:
        return f"要求 ≥ {min_days} 天"
    years, remainder = divmod(min_days, 365)
    if remainder == 0:
        return f"要求 ≥ {min_days} 天（{years} 年）"
    if years >= 1:
        approx = f"{min_days / 365:.1f}".rstrip("0").rstrip(".")
        return f"要求 ≥ {min_days} 天（约 {approx} 年）"
    return f"要求 ≥ {min_days} 天"


def checks_for(asset: str, row: dict[str, Any], cb: dict[str, Any] | None,
               stock_metrics: dict[str, Any] | None) -> list[dict[str, Any]]:
    """返回硬过滤逐条结果 [{name, pass, value, detail}]。"""
    th = config.THRESHOLDS[asset]
    m = row
    name = row.get("name") or ""
    checks: list[dict[str, Any]] = []

    def add(name_: str, ok: bool, value: str, detail: str = "") -> None:
        checks.append({"name": name_, "pass": bool(ok), "value": value, "detail": detail})

    # 样本长度
    n_days = m.get("n_days") or 0
    min_hist = th.get("min_history_days", 250)
    add("历史样本充足", n_days >= min_hist, f"{n_days} 个交易日", f"要求 ≥ {min_hist} 个交易日")

    if asset in ("stock", "etf", "us_etf"):
        # 上市时长（有上市日期就按日期，否则用样本长度兜底）
        listing = row.get("listing_date")
        if listing:
            import datetime as _dt
            try:
                days = (_dt.date.today() - _dt.date.fromisoformat(listing[:10])).days
                add("上市满期", days >= th["min_listing_days"], f"上市 {days} 天",
                    _listing_threshold_detail(th["min_listing_days"]))
            except ValueError:
                pass
        if asset == "stock":
            add("非 ST / 退市整理", not _name_is_st(name), name or "--")
        # 货币/现金类 ETF 没有网格空间
        if asset in ("etf", "us_etf") and any(k in name for k in ("货币", "现金", "短融")):
            add("非货币/现金类", False, name)
        # 流动性
        add("日均成交额", (m.get("avg_amount") or 0) >= th["min_avg_amount"],
            _fmt_amount(m.get("avg_amount")), f"要求 ≥ {_fmt_amount(th['min_avg_amount'])}")
        # 波动率下限：低于阈值说明单格利润不够覆盖成本（类现金/短债品种）
        vol = m.get("vol_ann")
        min_vol = th.get("min_vol", 0.0)
        add("年化波动率下限", vol is not None and vol >= min_vol, _fmt_pct(vol),
            f"要求 ≥ {_fmt_pct(min_vol)}（低于此值利润不够覆盖成本）")
        # 均值回归：半衰期 + 回归系数
        hl = m.get("half_life")
        b = m.get("ar1_b")
        lo, hi = th["half_life_range"]
        ok_hl = hl is not None and math.isfinite(hl) and lo <= hl <= hi and (b is None or b < 0)
        add("均值回归（半衰期）", ok_hl,
            f"{hl:.1f} 日" if hl is not None and math.isfinite(hl) else "无回归",
            f"要求 {lo:g}–{hi:g} 日且回归系数 < 0")
        # 涨跌停 / 停牌
        lim = m.get("limit_ratio")
        add("涨跌停天数占比", lim is None or lim <= th["max_limit_ratio"], _fmt_pct(lim),
            f"要求 ≤ {_fmt_pct(th['max_limit_ratio'])}")
        sus = m.get("suspend_ratio")
        add("停牌天数占比", sus is None or sus <= th["max_suspend_ratio"], _fmt_pct(sus),
            f"要求 ≤ {_fmt_pct(th['max_suspend_ratio'])}")
    else:  # 可转债
        cb = cb or {}
        price = m.get("cb_price") or cb.get("cb_price") or m.get("close")
        price_lo, price_hi = th["price_range"]
        add("转债价格区间", price is not None and price_lo <= price <= price_hi,
            f"{price:.2f} 元" if price is not None else "--",
            f"要求 {price_lo:g}–{price_hi:g} 元")
        prem = m.get("premium_rate")
        add("转股溢价率", prem is not None and prem <= th["max_premium_rate"], _fmt_pct(prem),
            f"要求 ≤ {_fmt_pct(th['max_premium_rate'])}")
        pbp = m.get("pure_bond_premium")
        add("纯债溢价率", pbp is not None and pbp <= th["max_pure_bond_premium"], _fmt_pct(pbp),
            f"要求 ≤ {_fmt_pct(th['max_pure_bond_premium'])}")
        scale = m.get("issue_scale")
        s_lo, s_hi = th["issue_scale_range"]
        add("发行规模", scale is not None and s_lo <= scale <= s_hi,
            f"{scale:.2f} 亿" if scale is not None else "--", f"要求 {s_lo:g}–{s_hi:g} 亿")
        add("日均成交额", (m.get("avg_amount") or 0) >= th["min_avg_amount"],
            _fmt_amount(m.get("avg_amount")), f"要求 ≥ {_fmt_amount(th['min_avg_amount'])}")
        vol = m.get("vol_ann")
        min_vol = th.get("min_vol", 0.0)
        add("年化波动率下限", vol is not None and vol >= min_vol, _fmt_pct(vol),
            f"要求 ≥ {_fmt_pct(min_vol)}（低于此值利润不够覆盖成本）")
        remain = m.get("remain_years")
        add("剩余期限", remain is not None and remain >= th["min_remain_years"],
            f"{remain:.2f} 年" if remain is not None else "--",
            f"要求 ≥ {th['min_remain_years']:g} 年")
        rank = m.get("rating_rank")
        add("信用评级", rank is not None and rank >= th["min_rating_rank"],
            m.get("rating") or "--", "要求 AA- 及以上")
        progress = m.get("redeem_progress") or 0.0
        days = m.get("redeem_days") or 0
        need = m.get("redeem_need") or 15
        add("强赎进度", (not m.get("redeem_triggered")) and progress < th["max_redeem_progress"],
            f"{days}/{need} 天", "要求未触发强赎且进度 < 10/15")
        if stock_metrics:
            stock_name = stock_metrics.get("name") or ""
            add("正股非 ST", not _name_is_st(stock_name), stock_name or "--")
        ytm_v = m.get("ytm")
        add("到期收益率", ytm_v is None or ytm_v > th["min_ytm"],
            _fmt_pct(ytm_v, 2), f"要求 > {_fmt_pct(th['min_ytm'])}")
    return checks


# ------------------------------------------------------------------ 网格参数
def plan_for(asset: str, m: dict[str, Any], cb: dict[str, Any] | None,
             name: str, capital: float = config.DEFAULT_CAPITAL) -> dict[str, Any]:
    g = config.GRID[asset]
    close = m.get("close") or 0.0
    atr_pct = m.get("atr_pct")
    if not atr_pct or not math.isfinite(atr_pct):
        atr_pct = 0.02
    cost = config.ROUND_TRIP_COST[asset]
    notes: list[str] = []

    if asset == "cb":
        price = m.get("close") or 0.0
        bond_value = m.get("pure_bond_value")
        lower = max((bond_value or 95.0) * 1.02, 95.0)
        trig = m.get("redeem_trig_price")
        upper = min((trig or price * 1.3) * 0.98, 135.0)
        notes.append("下轨 = max(纯债价值×1.02, 95)；上轨 = min(强赎触发价×0.98, 135)")
        if price and not (lower < price < upper):
            lower = min(lower, price * 0.95)
            upper = max(upper, price * 1.08)
        step = clamp(g["atr_step_k"] * atr_pct, g["min_step"], g["max_step"])
        notes.append(f"格距 = {g['atr_step_k']:g}×ATR% 自适应，限制在 {g['min_step']*100:.1f}%–{g['max_step']*100:.1f}%")
        base_position = g["base_position"]
        stop_loss = lower
    else:
        p20, p80 = m.get("p20"), m.get("p80")
        lower = p20 if p20 else close * (1 - 2 * atr_pct)
        upper = p80 if p80 else close * (1 + 2 * atr_pct)
        notes.append("下轨/上轨取近 250 日 20% / 80% 分位（箱体）")
        if close and close < lower:
            lower = close * (1 - 2 * atr_pct)
            notes.append("现价低于 P20，下轨按现价 −2×ATR% 外扩")
        if close and close > upper:
            upper = close * (1 + 2 * atr_pct)
            notes.append("现价高于 P80，上轨按现价 +2×ATR% 外扩")
        step = clamp(g["atr_step_k"] * atr_pct, g["min_step"], g["max_step"])
        notes.append(f"格距 = {g['atr_step_k']:g}×ATR%，限制在 {g['min_step']*100:.1f}%–{g['max_step']*100:.1f}%")
        base_position = g["base_position"]
        stop_loss = lower * 0.95
        notes.append("止损价 = 下轨 × 0.95（跌破区间止损）")

    if close > 0:
        band = max(upper - lower, 0.0)
        step_price = close * step
        if step_price > 0:
            grids = int(band / step_price) if band > 0 else g["min_grids"]
            grids = int(clamp(grids, g["min_grids"], g["max_grids"]))
            # 若区间太窄装不下最小格数，按最小格数重算格距
            if band > 0 and band / step_price < g["min_grids"]:
                step = clamp(band / (g["min_grids"] * close), g["min_step"], g["max_step"])
            grids = int(clamp(round(band / (close * step)) if close * step > 0 else g["min_grids"],
                              g["min_grids"], g["max_grids"]))
        else:
            grids = g["min_grids"]
        cost_cover = step / cost if cost > 0 else None
        per_grid = (1 - base_position) / max(grids, 1)
        tick = 0.01 if asset == "stock" else 0.001
        digits = 2 if asset == "stock" else 3
        lot_size = 10 if asset == "cb" else 100
        grid_amount = round(capital * per_grid, 0)
        min_lot_cost = round(close * lot_size * (1 + cost), 2)
        shares_per_grid = (
            math.floor(grid_amount / (close * (1 + cost)) / lot_size) * lot_size
            if grid_amount > 0 and close > 0
            else 0
        )
        return {
            "lower": round(round(lower / tick) * tick, digits),
            "upper": round(round(upper / tick) * tick, digits),
            "step_pct": round(step, 5),
            "grids": grids,
            "base_position": base_position,
            "per_grid_pct": round(per_grid, 5),
            "cost_cover": round(cost_cover, 2) if cost_cover is not None else None,
            "stop_loss": round(round(stop_loss / tick) * tick, digits),
            "capital": capital,
            "grid_amount": grid_amount,
            "tick_size": tick,
            "lot_size": lot_size,
            "shares_per_grid": shares_per_grid,
            "min_lot_cost": min_lot_cost,
            "lot_affordable": bool(shares_per_grid >= lot_size),
            "notes": notes,
        }
    return {"lower": None, "upper": None, "step_pct": None, "grids": 0, "base_position": None,
            "per_grid_pct": None, "cost_cover": None, "stop_loss": None, "capital": capital,
            "grid_amount": None, "notes": notes}


# ------------------------------------------------------------------ 打分
def _rank_of(pool: dict[str, dict[int, float]], metric: str, symbol_id: int) -> float:
    return pool.get(metric, {}).get(symbol_id, 0.5)


def _sub_scores_stock(m: dict[str, Any], pool: dict[str, dict[int, float]]) -> dict[str, float]:
    sid = m["symbol_id"]
    adf_p = m.get("adf_p")
    hurst = m.get("hurst")
    hl = m.get("half_life")
    vol = m.get("vol_ann")
    atr_pct = m.get("atr_pct")
    adx = m.get("adx")
    slope = m.get("slope_ann")
    ch_width = m.get("ch_width")
    cross = m.get("crossings")
    amount = m.get("avg_amount")
    turnover = m.get("turnover")

    mean_reversion = mean_score(
        1.0 - (_rank_of(pool, "adf_p", sid) if adf_p is not None else 0.5),
        1.0 - (_rank_of(pool, "hurst", sid) if hurst is not None else 0.5),
        range_score(hl, config.THRESHOLDS[m["asset"]]["half_life_range"][0],
                    config.THRESHOLDS[m["asset"]]["half_life_range"][1]),
    )
    vol_lo, vol_hi = config.THRESHOLDS[m["asset"]]["vol_range"]
    volatility = mean_score(
        range_score(vol, vol_lo, vol_hi),
        range_score(atr_pct, 0.008, 0.06),
    )
    adx_score = clamp((30.0 - adx) / 20.0, 0.0, 1.0) if adx is not None else 0.5
    slope_score = clamp(1.0 - abs(slope) / 0.10, 0.0, 1.0) if slope is not None else 0.5
    close, p20, p80 = m.get("close"), m.get("p20"), m.get("p80")
    if (
        close is not None and p20 is not None and p80 is not None
        and math.isfinite(close) and math.isfinite(p20) and math.isfinite(p80)
        and p80 > p20
    ):
        pos_ratio = (close - p20) / (p80 - p20)
        if pos_ratio <= 0.65:
            # 处于箱体中下沿（含略低于 P20 的左侧低吸区）：不惩罚，低于 P20 过多再温和衰减
            pos_score = clamp(1.0 - max(-0.5 - pos_ratio, 0.0), 0.3, 1.0)
        elif pos_ratio <= 1.0:
            pos_score = clamp(1.0 - (pos_ratio - 0.65) / 0.35 * 0.4, 0.6, 1.0)
        else:
            # 高于 P80：追高风险随偏离度线性衰减
            pos_score = clamp(0.6 - (pos_ratio - 1.0) * 1.2, 0.0, 0.6)
    else:
        pos_score = 0.5
    stability = mean_score(
        adx_score,
        slope_score,
        range_score(ch_width, 0.15, 0.50),
        clamp((cross or 0) / 10.0, 0.0, 1.0),
        pos_score,
    )
    amount_rank = _rank_of(pool, "avg_amount", sid) if amount is not None else 0.5
    is_etf = m.get("asset") in ("etf", "us_etf")
    if turnover is not None:
        ideal_turnover = 0.015 if is_etf else 0.03
        turnover_score = clamp(1.0 - abs(turnover - ideal_turnover) / 0.07, 0.0, 1.0)
    else:
        turnover_score = 0.6
    liquidity = (
        0.85 * amount_rank + 0.15 * turnover_score
        if is_etf
        else 0.7 * amount_rank + 0.3 * turnover_score
    )
    return {
        "mean_reversion": mean_reversion,
        "volatility": volatility,
        "stability": stability,
        "liquidity": liquidity,
    }


def _sub_scores_cb(m: dict[str, Any], pool: dict[str, dict[int, float]]) -> dict[str, float]:
    sid = m["symbol_id"]
    dl = m.get("double_low")
    vol = m.get("vol_ann")
    atr_pct = m.get("atr_pct")
    progress = m.get("redeem_progress") or 0.0
    remain = m.get("remain_years")
    pbp = m.get("pure_bond_premium")
    rating_rank = m.get("rating_rank")
    amount = m.get("avg_amount")
    scale = m.get("issue_scale")
    stock = m.get("_stock_metrics") or {}

    terms = 1.0 - (_rank_of(pool, "double_low", sid) if dl is not None else 0.5)
    volatility = mean_score(
        range_score(vol, 0.12, 0.50),
        range_score(atr_pct, 0.005, 0.05),
    )
    rating_score = clamp((rating_rank or 4) / 9.0, 0.0, 1.0)
    safety = mean_score(
        1.0 - progress,
        clamp((remain or 0) / 4.0, 0.0, 1.0),
        1.0 - clamp(pbp or 0.0, 0.0, 0.5) / 0.5,
        rating_score,
    )
    amount_rank = _rank_of(pool, "avg_amount", sid) if amount is not None else 0.5
    scale_score = range_score(scale, 2.0, 20.0)
    liquidity = 0.7 * amount_rank + 0.3 * scale_score
    s_adx = stock.get("adx")
    s_hurst = stock.get("hurst")
    if s_adx is not None or s_hurst is not None:
        stock_osc = mean_score(
            clamp((30.0 - (s_adx if s_adx is not None else 20.0)) / 20.0, 0.0, 1.0),
            clamp((0.55 - (s_hurst if s_hurst is not None else 0.5)) / 0.15, 0.0, 1.0),
        )
    else:
        stock_osc = 0.5
    return {
        "terms": terms,
        "volatility": volatility,
        "safety": safety,
        "liquidity": liquidity,
        "stock_oscillation": stock_osc,
    }


def build_pool(items: list[dict[str, Any]]) -> dict[str, dict[int, float]]:
    """池内百分位排名，按 symbol_id 索引（避免下标漂移）。"""
    metrics = {
        "adf_p": [it.get("adf_p") for it in items],
        "hurst": [it.get("hurst") for it in items],
        "half_life": [it.get("half_life") for it in items],
        "avg_amount": [it.get("avg_amount") for it in items],
        "double_low": [it.get("double_low") for it in items],
    }
    ids = [int(it["symbol_id"]) for it in items]
    return {name: dict(zip(ids, _ranks(values))) for name, values in metrics.items()}


def grade_for(score: float) -> str:
    if score >= config.GRADE_A:
        return "A"
    if score >= config.GRADE_B:
        return "B"
    return "C"


# ------------------------------------------------------------------ 理由 / 提示
def build_reasons(asset: str, m: dict[str, Any]) -> list[str]:
    reasons: list[str] = []
    hl = m.get("half_life")
    if hl is not None and math.isfinite(hl):
        reasons.append(f"OU 半衰期 {hl:.1f} 日，偏离后回归速度适中")
    hurst = m.get("hurst")
    if hurst is not None:
        reasons.append(f"Hurst {hurst:.2f}，{'有反持续性' if hurst < 0.45 else ('接近随机游走' if hurst < 0.55 else '偏趋势')}")
    vol = m.get("vol_ann")
    if vol is not None:
        lo, hi = config.THRESHOLDS[asset]["vol_range"]
        reasons.append(f"年化波动率 {vol * 100:.1f}%，" + ("落在适合网格的区间" if lo <= vol <= hi else "偏离理想区间"))
    adx = m.get("adx")
    if adx is not None:
        reasons.append(f"ADX {adx:.1f}，" + ("震荡格局、趋势弱" if adx < 25 else "趋势偏强，网格易被套"))
    amount = m.get("avg_amount")
    if amount is not None:
        reasons.append(f"20 日均成交额 {_fmt_amount(amount)}，流动性" + ("充足" if amount >= config.THRESHOLDS[asset]["min_avg_amount"] * 2 else "达标"))
    if asset == "cb":
        dl = m.get("double_low")
        if dl is not None:
            reasons.append(f"双低值 {dl:.1f}，债性保护 + 股性弹性综合性价比")
        pbp = m.get("pure_bond_premium")
        bv = m.get("pure_bond_value")
        if pbp is not None and bv is not None:
            reasons.append(f"债底 {bv:.1f} 元，价格距债底 {pbp * 100:.0f}%")
        days, need = m.get("redeem_days"), m.get("redeem_need")
        if days is not None:
            reasons.append(f"强赎进度 {days}/{need} 天，上轨暂时安全")
        rating = m.get("rating")
        if rating:
            reasons.append(f"评级 {rating}，信用风险可控")
    return reasons


def build_flags(asset: str, m: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    flags: list[str] = []
    vol = m.get("vol_ann")
    if vol is not None:
        lo, hi = config.THRESHOLDS[asset]["vol_range"]
        if vol > hi:
            flags.append(f"波动率 {vol * 100:.0f}% 偏高，注意单边行情")
        if vol < lo:
            flags.append(f"波动率 {vol * 100:.0f}% 偏低，单格利润薄")
    adx = m.get("adx")
    if adx is not None and adx >= 25:
        flags.append(f"ADX {adx:.1f} 偏趋势，降低仓位")
    slope = m.get("slope_ann")
    if slope is not None and abs(slope) >= 0.10:
        flags.append(f"近 250 日年化斜率 {slope * 100:+.1f}%，区间可能被打破")
    ch_width = m.get("ch_width")
    if ch_width is not None and not (0.15 <= ch_width <= 0.50):
        flags.append(f"分位通道宽度 {ch_width:.2f} 不在 0.15–0.50 理想区间")
    lim = m.get("limit_ratio")
    if lim is not None and lim > 0:
        flags.append(f"近 250 日涨跌停占比 {lim * 100:.1f}%，注意卡格")
    if asset == "cb":
        if m.get("redeem_triggered"):
            flags.append("已触发/疑似公告强赎：上轨失效，建议清仓移出池")
        elif (m.get("redeem_progress") or 0) >= 0.5:
            flags.append("强赎进度过半，需每日盯公告")
        if (m.get("pure_bond_premium") or 0) > 0.25:
            flags.append("纯债溢价率偏高，债底保护变薄")
        if m.get("rating_rank") is not None and m["rating_rank"] < 6:
            flags.append("评级低于 AA-，注意信用风险")
    close = m.get("close")
    lower, upper = plan.get("lower"), plan.get("upper")
    if close and lower and close < lower:
        flags.append("现价已低于建议下轨，等待回区间再建仓")
    if close and upper and close > upper:
        flags.append("现价高于建议上轨，避免追高")
    if plan.get("lot_affordable") is False and plan.get("min_lot_cost") is not None:
        flags.append(
            f"单格资金 {plan.get('grid_amount', 0):.0f} 元不足 1 手（约 {plan['min_lot_cost']:.0f} 元），"
            "建议提高总资金或减少格数"
        )
    return flags


def evaluate_pool(asset: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对同资产的候选池做硬过滤 + 打分 + 网格参数。

    items 每项需包含指标字段（dict）；会原地补充：
    passed / fail_reasons / score / grade / score_detail / plan / reasons / flags / checks
    打分用的池内百分位只统计「通过硬过滤」的标的，避免被大量不可交易标的稀释。
    """
    if not items:
        return items
    for idx, it in enumerate(items):
        it["_idx"] = idx
    # 第一步：逐条硬过滤
    for it in items:
        checks = checks_for(asset, it, it.get("_cb"), it.get("_stock_metrics"))
        it["checks"] = checks
        it["passed"] = all(c["pass"] for c in checks)
        it["fail_reasons"] = [f"{c['name']}不达标（{c['value']}）" for c in checks if not c["pass"]]
    # 第二步：池内打分（只用通过硬过滤的标的建池）
    passed_items = [it for it in items if it["passed"]]
    pool_source = passed_items if len(passed_items) >= 3 else items
    pool = build_pool(pool_source)
    weights = config.SCORE_WEIGHTS[asset]
    for it in items:
        m = it
        if asset == "cb":
            sub = _sub_scores_cb(m, pool)
        else:
            sub = _sub_scores_stock(m, pool)
        sub = {k: round(clamp(v, 0.0, 1.0), 4) for k, v in sub.items()}
        weight_sum = sum(weights.get(k, 0.0) for k in sub) or 1.0
        total = sum(sub[k] * weights.get(k, 0.0) for k in sub) / weight_sum
        score = round(total * 100.0, 1)
        it["score_detail"] = {**sub, "total": round(total, 4), "weights": weights}
        # 未通过的标的也保留评分（便于看「差多少」），但等级记 -
        it["score"] = score
        it["grade"] = grade_for(it["score"]) if it["passed"] else "-"
        plan = plan_for(asset, m, it.get("_cb"), it.get("name") or "", capital=config.DEFAULT_CAPITAL)
        it["plan"] = plan
        # 成本覆盖率是硬条件之一
        if plan.get("cost_cover") is not None:
            min_cover = config.THRESHOLDS[asset].get("min_cost_cover", 2.0)
            if plan["cost_cover"] < min_cover:
                it["passed"] = False
                it["grade"] = "-"
                it["fail_reasons"].append(
                    f"成本覆盖率不足（{plan['cost_cover']:.1f} 倍 < {min_cover:g} 倍）"
                )
                it["checks"].append({
                    "name": "成本覆盖率", "pass": False,
                    "value": f"{plan['cost_cover']:.1f} 倍",
                    "detail": f"要求单格价差 / 双边成本 > {min_cover:g} 倍",
                })
        it["reasons"] = build_reasons(asset, m) if it["passed"] else []
        it["flags"] = build_flags(asset, m, plan)
    return items
