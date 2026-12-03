"""fuyao（同花顺金融数据服务）响应解析。

契约：统一信封 ``{code, message, request_id, data}``，``code == 0`` 才算成功；
毫秒时间戳按 ``Asia/Shanghai`` 解释；``null`` 表示未披露/上游无值，不补零。
文档：https://fuyao.aicubes.cn/
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Mapping

from ..errors import DataUnavailableError, SourceError, SourceRateLimited, ValidationError
from ..sources.base import Bar, InstrumentInfo, Quote

TZ8 = dt.timezone(dt.timedelta(hours=8))

# 同一份代码表按资产类型过滤；fuyao 的 tickers/list 没有可转债类型。
_TICKER_ASSET_TYPES: dict[str, frozenset[str]] = {
    "stock": frozenset({"a-share"}),
    "etf": frozenset({"fund-etf", "fund-lof"}),
}


def _num(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _opt_num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _code_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _ms_to_datetime(value: Any) -> dt.datetime | None:
    ms = _opt_num(value)
    if ms is None or ms <= 0:
        return None
    try:
        return dt.datetime.fromtimestamp(ms / 1000.0, TZ8)
    except (OverflowError, OSError, ValueError):
        return None


def ms_to_date(value: Any) -> str | None:
    """毫秒时间戳 → ``YYYY-MM-DD``（按北京时间，避免 UTC 偏移到前一天）。"""
    moment = _ms_to_datetime(value)
    return moment.strftime("%Y-%m-%d") if moment else None


def ms_to_ts(value: Any) -> str:
    """毫秒时间戳 → ``YYYY-MM-DD HH:MM:SS``（北京时间）。"""
    moment = _ms_to_datetime(value)
    return moment.strftime("%Y-%m-%d %H:%M:%S") if moment else ""


def check_envelope(payload: Any) -> Any:
    """校验统一信封并返回 ``data``；失败按错误码映射为领域异常。"""
    if not isinstance(payload, dict):
        raise SourceError("fuyao 响应不是 JSON 对象")
    code = _code_int(payload.get("code"))
    if code == 0:
        return payload.get("data")
    message = str(payload.get("message") or "").strip()
    request_id = str(payload.get("request_id") or "").strip()
    detail = f"fuyao code={payload.get('code')}" + (f" request_id={request_id}" if request_id else "")
    if code == 4001:
        raise SourceRateLimited(message or "fuyao 限流", detail=detail)
    if code in (2001, 2003, 2004):
        raise DataUnavailableError(f"fuyao 鉴权/授权失败：{message or code}", detail=detail)
    if code is not None and 1000 <= code < 2000:
        raise ValidationError(f"fuyao 参数错误 {code}：{message}", detail=detail)
    if code is not None and 3000 <= code < 4000:
        raise DataUnavailableError(f"fuyao 无可用数据 {code}：{message}", detail=detail)
    if code is not None and 2000 <= code < 3000:
        raise SourceError(f"fuyao 调用错误 {code}：{message}", detail=detail)
    raise SourceError(f"fuyao 上游错误 {payload.get('code')}：{message}", detail=detail)


def _item_list(data: Any) -> list[dict]:
    if not isinstance(data, dict):
        return []
    items = data.get("item")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def parse_price_items(
    data: Any,
    *,
    names: Mapping[str, str] | None = None,
    etf: bool = False,
    source: str = "fuyao",
) -> list[Quote]:
    """解析 ``prices/snapshot`` 与 ``fund/market/snapshot`` 的 ``data``。"""
    name_map = names or {}
    timestamp = data.get("timestamp") if isinstance(data, dict) else None
    ts = ms_to_ts(timestamp)
    quotes: list[Quote] = []
    for item in _item_list(data):
        thscode = str(item.get("thscode") or "")
        ticker = str(item.get("ticker") or "")
        if not ticker and thscode:
            ticker = thscode.split(".")[0]
        price = _opt_num(item.get("last_price"))
        if not ticker or price is None or price <= 0:
            continue
        prev_close = _num(item.get("prev_price"))
        high = _num(item.get("high_price"))
        low = _num(item.get("low_price"))
        amplitude = _num(item.get("price_amplitude_ratio_pct"))
        if not amplitude and prev_close > 0 and high > 0 and low > 0:
            amplitude = (high - low) / prev_close * 100.0
        turnover_pct = _num(item.get("turnover_ratio_pct")) if etf else 0.0
        name = str(name_map.get(thscode) or name_map.get(ticker) or "").strip()
        quotes.append(
            Quote(
                code=ticker,
                name=name,
                price=price,
                prev_close=prev_close,
                open=_num(item.get("open_price")),
                high=high,
                low=low,
                change=_num(item.get("price_change")),
                change_pct=_num(item.get("price_change_ratio_pct")),
                volume=_num(item.get("volume")),
                amount=_num(item.get("turnover")),
                turnover_pct=turnover_pct,
                amplitude_pct=amplitude,
                ts=ts,
                source=source,
            )
        )
    return quotes


def parse_snapshot(
    data: Any, *, names: Mapping[str, str] | None = None, source: str = "fuyao"
) -> list[Quote]:
    return parse_price_items(data, names=names, etf=False, source=source)


def parse_etf_snapshot(
    data: Any, *, names: Mapping[str, str] | None = None, source: str = "fuyao"
) -> list[Quote]:
    return parse_price_items(data, names=names, etf=True, source=source)


def parse_bars(items: Any, *, source: str = "fuyao") -> list[Bar]:
    """解析单只 K 线记录列表（``date_ms`` 毫秒时间戳 → 交易日）。"""
    bars: list[Bar] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        date = ms_to_date(item.get("date_ms"))
        if not date:
            raw_date = str(item.get("date") or "")[:10]
            date = raw_date if raw_date else None
        close = _opt_num(item.get("close_price"))
        open_ = _opt_num(item.get("open_price"))
        if not date or close is None or close <= 0 or open_ is None or open_ <= 0:
            continue
        bars.append(
            Bar(
                date=date,
                open=open_,
                high=_num(item.get("high_price")),
                low=_num(item.get("low_price")),
                close=close,
                volume=_num(item.get("volume")),
                amount=_num(item.get("turnover")),
                source=source,
            )
        )
    bars.sort(key=lambda bar: bar.date)
    return bars


def parse_historical(data: Any, *, source: str = "fuyao") -> list[Bar]:
    if not isinstance(data, dict):
        return []
    return parse_bars(data.get("item"), source=source)


def parse_historical_batch(data: Any, *, source: str = "fuyao") -> dict[str, list[Bar]]:
    """批量 K 线：``{thscode: [Bar, ...]}``，合法空组保留空列表。"""
    result: dict[str, list[Bar]] = {}
    if not isinstance(data, dict):
        return result
    groups = data.get("item")
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        thscode = str(group.get("thscode") or "").strip().upper()
        if not thscode:
            continue
        result[thscode] = parse_bars(group.get("item"), source=source)
    return result


def parse_tickers(data: Any, *, asset: str = "stock", source: str = "fuyao") -> list[InstrumentInfo]:
    """解析 ``meta/tickers/list``；不支持的类型返回空列表。"""
    allowed = _TICKER_ASSET_TYPES.get(asset)
    if not allowed:
        return []
    instruments: list[InstrumentInfo] = []
    for item in _item_list(data):
        asset_type = str(item.get("asset_type") or "")
        if asset_type and asset_type not in allowed:
            continue
        ticker = str(item.get("ticker") or "")
        thscode = str(item.get("thscode") or "")
        if not ticker and thscode:
            ticker = thscode.split(".")[0]
        if not ticker:
            continue
        exchange = str(item.get("exchange") or (thscode.split(".")[1] if "." in thscode else "")).upper()
        instruments.append(
            InstrumentInfo(
                asset=asset,
                code=ticker,
                name=str(item.get("name") or ""),
                exchange=exchange,
                listing_date=item.get("list_date"),
                extra={
                    "thscode": thscode,
                    "asset_type": asset_type,
                    "currency": item.get("currency"),
                    "source": source,
                },
            )
        )
    return instruments


def parse_dragon_tiger(data: Any, *, source: str = "fuyao") -> dict:
    """解析龙虎榜：保留上游字段，统一成 ``items`` / ``hot_money`` 两个列表。"""
    if not isinstance(data, dict):
        data = {}
    stock_items = [item for item in data.get("stock_items") or [] if isinstance(item, dict)]
    hot_money = [item for item in data.get("hot_money_items") or [] if isinstance(item, dict)]
    return {
        "source": source,
        "trade_date": data.get("trade_date"),
        "board_type": data.get("board_type"),
        "count": _int(data.get("count")),
        "stock_count": _int(data.get("stock_count")),
        "items": stock_items,
        "hot_money": hot_money,
    }
