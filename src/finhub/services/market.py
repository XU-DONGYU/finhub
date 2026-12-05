"""行情读取用例：本地 DB 优先、实时源补充、TTL 缓存。

对上层暴露的是 dict（与旧 grid 分析器字段兼容）和 Bar dict。
"""
from __future__ import annotations

import datetime as dt
import logging

from ..api.deps import Repos, get_cache, get_registry
from ..core.market_compare import (
    compute_market_compare,
    empty_market_compare,
    resolve_date_window,
)
from ..errors import DataUnavailableError, NotFoundError
from ..parsing.symbols import normalize_code
from ..sources.base import Bar, Quote
from .cache import TTLCache

log = logging.getLogger(__name__)

INDEX_QUOTES = (
    ("000001", "上证指数"),
    ("399001", "深证成指"),
    ("399006", "创业板指"),
    ("000300", "沪深300"),
    ("000905", "中证500"),
    ("000852", "中证1000"),
    ("000688", "科创50"),
)


def _today() -> str:
    return dt.date.today().isoformat()


def quote_to_dict(q: Quote, *, exchange: str = "") -> dict:
    return {
        "name": q.name,
        "code": q.code,
        "market_code": exchange.lower() or ("sh" if exchange == "SH" else "sz"),
        "price": q.price,
        "prev_close": q.prev_close,
        "change": q.change,
        "change_pct": q.change_pct,
        "high": q.high,
        "low": q.low,
        "amount_wan": q.amount / 1e4,
        "turnover_pct": q.turnover_pct,
        "amplitude_pct": q.amplitude_pct,
        "total_mv": (q.total_mv or 0) / 1e8,
        "float_mv": (q.float_mv or 0) / 1e8,
        "pe_ttm": q.pe_ttm if q.pe_ttm is not None else 0.0,
        "bid": [{"p": p, "v": v} for p, v in q.bid] or [{"p": 0, "v": 0}],
        "ask": [{"p": p, "v": v} for p, v in q.ask] or [{"p": 0, "v": 0}],
        "ts": q.ts,
        "source": q.source,
    }


def fetch_quote(code: str, asset: str = "stock", repos: Repos | None = None,
                *, cache_ttl: int = 30) -> dict:
    code, exchange = normalize_code(code, asset)
    cache = get_cache()
    key = f"quote:{asset}:{code}"
    cached = cache.get(key)
    if cached:
        return cached
    registry = get_registry()
    try:
        q = registry.quote(code, asset)
        out = quote_to_dict(q, exchange=exchange)
        if not out.get("name") and repos is not None:
            info = repos.instrument.get(asset, code) or {}
            out["name"] = info.get("name") or code
    except Exception as exc:  # noqa: BLE001 - 降级到本地最近收盘
        log.warning("quote failed %s: %s", code, type(exc).__name__)
        if repos is None:
            raise DataUnavailableError(f"行情源不可用：{code}") from exc
        iid = repos.instrument.get_id(asset, code)
        if not iid:
            raise NotFoundError(f"未找到标的 {code}") from exc
        bars = repos.bar.load(iid, 3)
        info = repos.instrument.get(asset, code) or {}
        if not bars:
            raise DataUnavailableError(f"暂无 {code} 的行情与历史数据") from exc
        last, prev = bars[-1], (bars[-2] if len(bars) > 1 else bars[-1])
        change = last["close"] - prev["close"]
        out = {
            "name": info.get("name") or code, "code": code,
            "market_code": exchange.lower(), "price": last["close"],
            "prev_close": prev["close"], "change": round(change, 4),
            "change_pct": round(change / prev["close"] * 100, 4) if prev["close"] else 0,
            "high": last["high"], "low": last["low"],
            "amount_wan": (last.get("amount") or 0) / 1e4,
            "turnover_pct": 0, "amplitude_pct": 0, "total_mv": 0, "float_mv": 0,
            "pe_ttm": 0, "bid": [{"p": 0, "v": 0}], "ask": [{"p": 0, "v": 0}],
            "ts": last["date"], "source": "db:last_close",
        }
    cache.set(key, out, cache_ttl)
    return out


def fetch_bars(code: str, days: int = 250, asset: str = "stock", *,
               repos: Repos | None = None, prefer_live: bool = True,
               adjust: str = "qfq") -> list[dict]:
    code, exchange = normalize_code(code, asset)
    cache = get_cache()
    key = f"bars:{asset}:{code}:{days}:{adjust}"
    cached = cache.get(key)
    if cached:
        return cached
    registry = get_registry()
    bars: list[Bar] = []
    if prefer_live:
        try:
            bars = registry.bars(code, days, asset=asset, adjust=adjust)
        except Exception as exc:  # noqa: BLE001
            log.warning("live bars failed %s: %s", code, type(exc).__name__)
    if not bars and repos is not None:
        iid = repos.instrument.get_id(asset, code)
        if iid:
            rows = repos.bar.load(iid, days, adjust=adjust)
            if len(rows) >= 30:
                cache.set(key, rows, 60)
                return rows
    if not bars:
        raise DataUnavailableError(f"未获取到 {code} 的历史 K 线")
    out = [{"date": b.date, "open": b.open, "high": b.high, "low": b.low,
            "close": b.close, "volume": b.volume, "amount": b.amount} for b in bars]
    if repos is not None:
        iid = repos.instrument.get_id(asset, code)
        if iid:
            try:
                # 腾讯日 K 不带成交额：保留 DB 里已有的 amount，避免把筛选用的成交额覆盖成 0
                if any(not b.get("amount") for b in out):
                    existing = {r["date"]: r for r in repos.bar.load(iid, 30, adjust=adjust)}
                    for b in out:
                        if not b.get("amount") and b["date"] in existing:
                            b["amount"] = existing[b["date"]].get("amount") or 0
                repos.bar.upsert_many(iid, out, adjust=adjust,
                                      source=bars[0].source if bars else "live")
            except Exception:  # noqa: BLE001
                log.exception("persist bars failed %s", code)
    cache.set(key, out, 300)
    return out


def ensure_instrument(code: str, asset: str = "stock", *, repos: Repos,
                      quote: dict | None = None) -> int:
    code, exchange = normalize_code(code, asset)
    iid = repos.instrument.get_id(asset, code)
    if iid:
        return iid
    name = (quote or {}).get("name") or code
    listing = None
    return repos.instrument.upsert(asset, code, name, exchange=exchange, listing_date=listing)


def market_overview() -> dict:
    registry = get_registry()
    indices = []
    wanted = {code: name for code, name in INDEX_QUOTES}
    by_code: dict[str, Quote] = {}
    try:
        for q in registry.quotes(list(wanted), "index"):
            by_code[q.code] = q
    except Exception:  # noqa: BLE001 - 批量失败再逐只降级
        by_code = {}
    for code, name in INDEX_QUOTES:
        q = by_code.get(code)
        if q is None:
            try:
                q = registry.quote(code, "index")
            except Exception:  # noqa: BLE001
                q = None
        indices.append({"code": code, "name": name or (q.name if q else code),
                        "price": q.price if q else None,
                        "change_pct": q.change_pct if q else None,
                        "amount": q.amount if q else None})
    return {"as_of": _today(), "indices": indices}


_COMPARE_CACHE = TTLCache(maxsize=16)


def compare_market(
    repos: Repos,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """对比两个交易日之间本地全市场 A 股（qfq）的涨跌幅分布与结构。"""
    trading_dates = repos.bar.stock_trading_dates(adjust="qfq")
    if not trading_dates or (len(trading_dates) < 2 and not start and not end):
        return empty_market_compare(
            min_date=trading_dates[0] if trading_dates else None,
            max_date=trading_dates[-1] if trading_dates else None,
            requested_start=start,
            requested_end=end,
            warnings=["本地暂无足够全市场股票日线数据，请先前往数据维护同步股票日线"],
        )

    window = resolve_date_window(trading_dates, start=start, end=end)
    db_obj = repos.bar.db
    cache_key = (
        id(db_obj),
        str(getattr(db_obj, "path", "")),
        window["requested_start"],
        window["requested_end"],
        window["effective_from"],
        window["effective_to"],
        len(trading_dates),
    )

    def _build() -> dict:
        instruments = repos.instrument.list_by_asset("stock", active_only=True)
        start_bars = repos.bar.snapshot_at_date(window["from_candidates"], adjust="qfq")
        end_bars = repos.bar.snapshot_at_date(window["to_candidates"], adjust="qfq")
        return compute_market_compare(
            instruments,
            start_bars,
            end_bars,
            effective_from=window["effective_from"],
            effective_to=window["effective_to"],
            requested_start=window["requested_start"],
            requested_end=window["requested_end"],
            min_date=window["min_date"],
            max_date=window["max_date"],
            trading_dates=trading_dates,
        )

    return _COMPARE_CACHE.get_or_set(cache_key, 300, _build)
