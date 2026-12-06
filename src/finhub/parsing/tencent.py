"""腾讯行情响应解析：qt.gtimg.cn 的 GBK 文本与 web.ifzq.gtimg.cn 的 K 线 JSON。

字段位置沿用旧实现（``grid_analyzer/data/tencent.py``），并补齐成交量单位：
腾讯成交量以「手」计，这里统一换算为「股」；成交额以「万元」计，这里换算为「元」。
"""
from __future__ import annotations

import re
from typing import Any

from ..sources.base import Bar, Quote

# ``v_sh600000="..."``，兼容 ``v_pv_none_match="1"`` 一类占位行；一行可能有多个。
_LINE_RE = re.compile(r'v_([A-Za-z0-9._-]+)\s*=\s*"([^"]*)"')
_TS_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})$")

_LOT_SIZE = 100  # 1 手 = 100 股


def _lot_size_for_code(code_or_symbol: str) -> int:
    """科创板（688/689）在腾讯接口中成交量单位直接为「股」，其余 A 股/ETF 为「手」。"""
    raw = (code_or_symbol or "").strip().lower()
    for prefix in ("sh", "sz", "bj"):
        if raw.startswith(prefix):
            raw = raw[len(prefix) :]
            break
    if raw.startswith(("688", "689")):
        return 1
    return _LOT_SIZE


def _to_float(parts: list[str], index: int, default: float = 0.0) -> float:
    try:
        raw = parts[index]
    except IndexError:
        return default
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _opt_float(parts: list[str], index: int) -> float | None:
    try:
        raw = parts[index]
    except IndexError:
        return None
    if raw is None or raw == "":
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value


def _format_ts(raw: str) -> str:
    match = _TS_RE.fullmatch((raw or "").strip())
    if not match:
        return ""
    year, month, day, hour, minute, second = match.groups()
    return f"{year}-{month}-{day} {hour}:{minute}:{second}"


def parse_quote_text(text: str, *, source: str = "tencent") -> list[Quote]:
    """解析 ``v_sh600000="..."`` 多行文本，跳过停牌/未匹配行。"""
    quotes: list[Quote] = []
    for match in _LINE_RE.finditer(text or ""):
        symbol, body = match.groups()
        parts = body.split("~")
        if len(parts) < 50:
            continue
        price = _to_float(parts, 3)
        if price <= 0:
            # 停牌、退市或代码不存在时腾讯会回 0；保留 null 语义，不补零。
            continue
        code = (parts[2] or symbol.lstrip("abcdefghijklmnopqrstuvwxyz").upper() or symbol).strip()
        if not code:
            continue
        lot_size = _lot_size_for_code(code)
        bid = tuple(
            (_to_float(parts, 9 + i * 2), _to_float(parts, 10 + i * 2) * lot_size) for i in range(5)
        )
        ask = tuple(
            (_to_float(parts, 19 + i * 2), _to_float(parts, 20 + i * 2) * lot_size) for i in range(5)
        )
        total_mv = _to_float(parts, 45) * 1e8
        float_mv = _to_float(parts, 44) * 1e8
        quotes.append(
            Quote(
                code=code,
                name=parts[1].strip(),
                price=price,
                prev_close=_to_float(parts, 4),
                open=_to_float(parts, 5),
                high=_to_float(parts, 33),
                low=_to_float(parts, 34),
                change=_to_float(parts, 31),
                change_pct=_to_float(parts, 32),
                volume=_to_float(parts, 36) * lot_size,
                amount=_to_float(parts, 37) * 1e4,
                turnover_pct=_to_float(parts, 38),
                amplitude_pct=_to_float(parts, 43),
                pe_ttm=_opt_float(parts, 39),
                total_mv=total_mv if total_mv > 0 else None,
                float_mv=float_mv if float_mv > 0 else None,
                bid=bid,
                ask=ask,
                ts=_format_ts(parts[30] if len(parts) > 30 else ""),
                source=source,
            )
        )
    return quotes


def _num(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def parse_kline_payload(payload: dict, symbol: str, *, source: str = "tencent") -> list[Bar]:
    """解析 fqkline JSON；``symbol`` 形如 ``sh600000``。优先前复权、其次不复权。"""
    if not isinstance(payload, dict):
        return []
    node = ((payload.get("data") or {}).get(symbol)) or {}
    if not isinstance(node, dict):
        return []
    rows = node.get("qfqday") or node.get("hfqday") or node.get("day") or []
    lot_size = _lot_size_for_code(symbol)
    bars: list[Bar] = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) < 6:
            continue
        date = str(row[0] or "")[:10]
        open_ = _num(row[1], 0.0)
        close = _num(row[2], 0.0)
        high = _num(row[3], 0.0)
        low = _num(row[4], 0.0)
        if not date or close <= 0 or open_ <= 0:
            continue
        amount = 0.0
        if len(row) > 6 and not isinstance(row[6], (dict, list)):
            amount = _num(row[6], 0.0)
        bars.append(
            Bar(
                date=date,
                open=open_,
                high=high,
                low=low,
                close=close,
                volume=_num(row[5], 0.0) * lot_size,
                amount=amount,
                source=source,
            )
        )
    bars.sort(key=lambda bar: bar.date)
    return bars
