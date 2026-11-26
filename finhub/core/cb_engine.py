"""可转债：条款解析、纯债价值、YTM、强赎进度、双低、条款富化。

纯函数；口径与旧 grid-screener/app/cb.py 一致（见《可转债网格手册》）：
  §3.3 纯债价值（债底）  §3.4 双低  §3.5 强赎进度  §3.9 到期收益率
条目口径：
  - 票息取「票面利率说明」里逐年票息；利息按 20% 计税（税后更保守）
  - 到期赎回价「含最后一期年度利息」，所以最后一年不再单独加票息
  - 债底折现率按评级给（见 screen_config.DISCOUNT_RATE_BY_RATING）
  - 东财已提供「纯债价值」，优先用东财值；缺失时才按上述口径自算
"""
from __future__ import annotations

import datetime as _dt
import json
import math
import re
from typing import Any, Sequence

from . import screen_config as config

_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

_COUPON_RE = re.compile(r"第([一二三四五六七八九十]+)年(?:为)?\s*([0-9]+(?:\.[0-9]+)?)\s*[%％]")
_COUPON_PCT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*[%％]")
_MATURITY_RE = re.compile(r"(?:期满|到期)[^。；;]{0,120}?面值的\s*([0-9]+(?:\.[0-9]+)?)\s*[%％]")
_MATURITY_ANY_RE = re.compile(r"面值的\s*([0-9]+(?:\.[0-9]+)?)\s*[%％]")


def parse_coupons(text: str | None) -> list[float]:
    """解析票面利率说明，返回逐年票息（%，如 0.2 表示 0.20%）。"""
    if not text:
        return []
    pairs = _COUPON_RE.findall(text)
    if pairs:
        out: dict[int, float] = {}
        for cn, val in pairs:
            idx = _CN_NUM.get(cn)
            if idx and idx not in out:
                try:
                    out[idx] = float(val)
                except ValueError:
                    pass
        if out:
            return [out[i] for i in sorted(out)]
    # 兜底：从「票面利率」后的片段里按出现顺序取百分比
    seg = text
    for marker in ("票面利率", "利率设定为", "利率为"):
        if marker in text:
            seg = text[text.index(marker):]
            break
    values = [float(v) for v in _COUPON_PCT_RE.findall(seg)]
    return values[:10]


def parse_maturity_price(text: str | None) -> float | None:
    """解析到期赎回价（元/张，面值 100）。"""
    if not text:
        return None
    m = _MATURITY_RE.search(text)
    if not m:
        m = _MATURITY_ANY_RE.search(text)
    if not m:
        return None
    try:
        pct = float(m.group(1))
    except ValueError:
        return None
    if 80 <= pct <= 200:
        return pct  # 面值 100 时，113% -> 113 元
    return None


_RATING_RE = re.compile(r"^(AAA|AA\+|AA-|AA|A\+|A-|A|BBB\+|BBB-|BBB|BB\+|BB-|BB|B\+|B-|B|CCC|CC|C|D)")


def rating_rank(rating: str | None) -> int | None:
    """把东财评级字符串归一化后映射成数值（容忍 AA+sti / AA- 这类后缀）。"""
    if not rating:
        return None
    text = rating.strip().upper().replace(" ", "")
    match = _RATING_RE.match(text)
    key = match.group(1) if match else text
    return config.RATING_RANK.get(key)


def discount_rate(rating: str | None) -> float:
    if rating:
        rate = config.DISCOUNT_RATE_BY_RATING.get(rating.strip().upper())
        if rate is not None:
            return rate
    return config.DEFAULT_DISCOUNT_RATE


def _cash_flows(coupons: Sequence[float], maturity_price: float, years_left: float,
                term_years: float | None = None) -> list[tuple[float, float]]:
    """剩余现金流 [(t 年, 税后金额)]，最后一年用到期赎回价（已含最后一期利息）。

    term_years 是债券总期限（年）。票息表通常与期限等长；若票息表更短
    （例如手册里给出的 4 段票息 + 5 年期限），缺失年份沿用最后一段票息。
    """
    if years_left <= 0.02 or not coupons:
        return []
    term = float(term_years or len(coupons))
    elapsed = max(term - years_left, 0.0)
    flows: list[tuple[float, float]] = []
    for year in range(1, int(math.ceil(term)) + 1):
        t = year - elapsed
        if t <= 0.02:
            continue
        coupon = coupons[year - 1] if year <= len(coupons) else coupons[-1]
        if year >= term - 0.01:
            amount = maturity_price - coupon * config.COUPON_TAX_RATE
        else:
            amount = coupon * (1.0 - config.COUPON_TAX_RATE)
        flows.append((t, amount))
    if not flows:
        return []
    # 保证最后一笔一定存在（有些转债的票息说明比实际期限短）
    if flows[-1][0] < years_left - 0.02:
        flows.append((years_left, maturity_price * (1.0 - config.COUPON_TAX_RATE)))
    return flows


def pure_bond_value(coupons: list[float], maturity_price: float, years: float,
                    rating: str | float | None = None, *,
                    rate: float | None = None,
                    term_years: float | None = None) -> float | None:
    """纯债价值 = Σ 税后票息/(1+y)^t + 到期赎回价/(1+y)^n。

    ``rating`` 传评级字符串时按 ``DISCOUNT_RATE_BY_RATING`` 取折现率；
    兼容旧实现把折现率数值直接放在第 4 个位置（或显式传 ``rate=``）。
    ``years`` 是剩余年限，``term_years`` 是债券总期限（票息表短于期限时用于补齐）。
    """
    if rate is None:
        if isinstance(rating, str):
            rate = discount_rate(rating)
        elif rating is not None:
            rate = float(rating)
        else:
            rate = config.DEFAULT_DISCOUNT_RATE
    flows = _cash_flows(coupons, maturity_price, years, term_years)
    if not flows:
        return None
    pv = sum(amount / (1.0 + rate) ** t for t, amount in flows)
    return float(pv)


def ytm(price: float, coupons: list[float], maturity_price: float, years: float,
        term_years: float | None = None) -> float | None:
    """到期收益率（税后现金流口径），用二分法求解。"""
    flows = _cash_flows(coupons, maturity_price, years, term_years)
    if not flows or price <= 0:
        return None

    def pv(r: float) -> float:
        return sum(amount / (1.0 + r) ** t for t, amount in flows)

    lo, hi = -0.95, 2.0
    if pv(lo) < price or pv(hi) > price:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        if pv(mid) > price:
            lo = mid
        else:
            hi = mid
    return float((lo + hi) / 2)


def years_left(expire_date: str | None, today: _dt.date | None = None) -> float | None:
    if not expire_date:
        return None
    today = today or _dt.date.today()
    try:
        end = _dt.date.fromisoformat(expire_date[:10])
    except ValueError:
        return None
    return max((end - today).days / 365.25, 0.0)


def safe_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _close_value(item: Any) -> float | None:
    """强赎序列元素：兼容旧实现的 (date, close) 元组与纯 close 数值。"""
    if isinstance(item, (tuple, list)):
        if not item:
            return None
        return safe_float(item[-1])
    return safe_float(item)


def redeem_progress(close_series: Sequence[Any], conv_price: float | None,
                    need: int = 15, window: int = 30,
                    trigger_ratio: float = 1.3) -> dict[str, Any]:
    """强赎进度：近 30 个交易日中收盘价 ≥ 转股价×130% 的天数 / 15。

    close_series 可以是收盘价列表，也可以是旧实现使用的 (date, close) 元组列表。
    """
    if not conv_price or conv_price <= 0 or not close_series:
        return {"days": 0, "need": need, "progress": 0.0, "triggered": False, "window_days": window}
    trigger = conv_price * trigger_ratio
    recent = list(close_series)[-window:]
    days = 0
    for item in recent:
        close = _close_value(item)
        if close is not None and close >= trigger:
            days += 1
    return {
        "days": int(days),
        "need": need,
        "progress": min(days / need, 1.0) if need else 0.0,
        "triggered": days >= need,
        "window_days": len(recent),
    }


def double_low(price: float | None, premium_rate: float | None) -> float | None:
    """双低 = 转债价格 + 转股溢价率×100（溢价率为小数）。"""
    if price is None or premium_rate is None:
        return None
    return float(price + premium_rate * 100.0)


def enrich_metrics(stock_closes: Sequence[tuple[str, float]], conv_price: float | None,
                   premium_rate: float | None, price: float | None) -> dict[str, Any]:
    """由正股行情 + 转债现价补齐「网格手册」里的衍生字段（旧实现口径）。"""
    redeem = redeem_progress(stock_closes, conv_price)
    triggered = bool(redeem["triggered"])
    note = ""
    if triggered:
        note = f"近{redeem['window_days']}个交易日已有 {redeem['days']} 天满足强赎条件，触发线已到"
    elif premium_rate is not None and premium_rate < 0.015 and price is not None and price >= 128:
        triggered = True
        note = "溢价率<1.5%且价格>128，疑似已公告强赎，需人工核对公告"
    return {
        "redeem_days": redeem["days"],
        "redeem_need": redeem["need"],
        "redeem_progress": redeem["progress"],
        "redeem_triggered": triggered,
        "redeem_note": note,
    }


# ------------------------------------------------------------------ 条款富化
def _first_float(*values: Any) -> float | None:
    for value in values:
        parsed = safe_float(value)
        if parsed is not None:
            return parsed
    return None


def _last_close(series: Sequence[Any]) -> float | None:
    for item in reversed(list(series)):
        parsed = _close_value(item)
        if parsed is not None:
            return parsed
    return None


def _coupons_from_profile(profile: dict[str, Any]) -> list[float]:
    coupons = profile.get("coupons")
    if isinstance(coupons, (list, tuple)) and coupons:
        vals = [safe_float(c) for c in coupons]
        parsed = [v for v in vals if v is not None]
        if parsed:
            return parsed
    raw = profile.get("coupon_json")
    if raw:
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
        except (TypeError, ValueError):
            data = None
        if isinstance(data, (list, tuple)) and data:
            vals = [safe_float(c) for c in data]
            parsed = [v for v in vals if v is not None]
            if parsed:
                return parsed
    for key in ("interest_rate_explain", "coupon_text", "coupon_desc"):
        text = profile.get(key)
        if text:
            parsed = parse_coupons(text)
            if parsed:
                return parsed
    return []


def enrich_cb(profile: dict[str, Any],
              stock_close: list[float] | None = None) -> dict[str, Any]:
    """条款富化：由转债条款 + 正股行情补齐衍生字段，返回新的 dict（不修改入参）。

    补齐（能算则算，已有值优先保留）：
      conv_value / premium_rate / pure_bond_value / pure_bond_premium / double_low /
      ytm / rating_rank / maturity_price / remain_years / 强赎进度与触发标记。

    profile 接受数据库 cb_profile 风格的字段名（cb_price/price/close 任一为现价，
    coupon_json 或 coupons 为票息，expire_date 或 remain_years 为剩余期限），
    stock_close 为正股收盘价序列（也可放在 profile["stock_close"]）。
    """
    out = dict(profile or {})
    price = _first_float(out.get("cb_price"), out.get("price"), out.get("close"))
    conv_price = _first_float(out.get("conv_price"))

    if stock_close is not None:
        closes = list(stock_close)
    else:
        closes = list(out.get("stock_close") or out.get("stock_closes") or [])
    stock_price = _first_float(out.get("stock_price"))
    if stock_price is None and closes:
        stock_price = _last_close(closes)

    conv_value = _first_float(out.get("conv_value"))
    if conv_value is None and conv_price and stock_price:
        conv_value = 100.0 / conv_price * stock_price
    premium = _first_float(out.get("premium_rate"))
    if premium is None and conv_value and price:
        premium = price / conv_value - 1.0

    coupons = _coupons_from_profile(out)
    maturity = _first_float(out.get("maturity_price"))
    if maturity is None:
        maturity = parse_maturity_price(out.get("redeem_clause") or out.get("redeem_clause_text"))
    term_years = _first_float(out.get("term_years"), out.get("bond_expire_years"))
    remain = _first_float(out.get("remain_years"), out.get("years_left"))
    if remain is None:
        remain = years_left(out.get("expire_date"))
    rank = out.get("rating_rank")
    if rank is None:
        rank = rating_rank(out.get("rating"))

    pure_bond = _first_float(out.get("pure_bond_value"))
    if pure_bond is None and coupons and maturity is not None and remain is not None:
        pure_bond = pure_bond_value(coupons, maturity, remain, out.get("rating"),
                                    term_years=term_years)
    pure_premium = _first_float(out.get("pure_bond_premium"))
    if pure_premium is None and pure_bond and price:
        pure_premium = price / pure_bond - 1.0

    dl = double_low(price, premium)
    ytm_v = _first_float(out.get("ytm"))
    if ytm_v is None and price and coupons and maturity is not None and remain is not None:
        ytm_v = ytm(price, coupons, maturity, remain, term_years=term_years)

    if conv_value is not None:
        out["conv_value"] = conv_value
    if premium is not None:
        out["premium_rate"] = premium
    if pure_bond is not None:
        out["pure_bond_value"] = pure_bond
    if pure_premium is not None:
        out["pure_bond_premium"] = pure_premium
    if dl is not None:
        out["double_low"] = dl
    if ytm_v is not None:
        out["ytm"] = ytm_v
    if rank is not None:
        out["rating_rank"] = rank
    if maturity is not None:
        out["maturity_price"] = maturity
    if remain is not None:
        out["remain_years"] = remain

    # 强赎进度：有正股序列则重算；否则保留已有字段，仅做「疑似公告强赎」兜底
    if closes and conv_price:
        redeem = redeem_progress(closes, conv_price)
        out["redeem_days"] = redeem["days"]
        out["redeem_need"] = redeem["need"]
        out["redeem_progress"] = redeem["progress"]
        out["redeem_triggered"] = bool(redeem["triggered"])
        if redeem["triggered"]:
            out["redeem_note"] = (
                f"近{redeem['window_days']}个交易日已有 {redeem['days']} 天满足强赎条件，触发线已到"
            )
    triggered = bool(out.get("redeem_triggered"))
    note = out.get("redeem_note") or ""
    if (not triggered) and premium is not None and premium < 0.015 \
            and price is not None and price >= 128:
        triggered = True
        note = "溢价率<1.5%且价格>128，疑似已公告强赎，需人工核对公告"
    if triggered:
        out["redeem_triggered"] = True
        if note:
            out["redeem_note"] = note
    return out
