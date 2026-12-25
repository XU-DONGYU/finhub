"""领域值对象 DTO（零内部依赖）。

纯标准库冻结数据类，供 parsing / sources / core / services 共享，避免循环依赖。
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Quote:
    code: str                 # 6 位代码或美股 ticker
    name: str
    price: float
    prev_close: float = 0.0
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    change: float = 0.0
    change_pct: float = 0.0
    volume: float = 0.0       # 股/份
    amount: float = 0.0       # 元
    turnover_pct: float = 0.0
    amplitude_pct: float = 0.0
    pe_ttm: float | None = None
    total_mv: float | None = None   # 元
    float_mv: float | None = None   # 元
    bid: tuple[tuple[float, float], ...] = ()
    ask: tuple[tuple[float, float], ...] = ()
    ts: str = ""
    source: str = ""


@dataclass(frozen=True)
class Bar:
    date: str                 # YYYY-MM-DD
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0
    amount: float = 0.0
    source: str = ""


@dataclass(frozen=True)
class InstrumentInfo:
    asset: str                # stock / etf / cb / us_etf
    code: str
    name: str
    exchange: str = ""        # SH/SZ/BJ/US
    listing_date: str | None = None
    sector: str | None = None
    extra: dict = field(default_factory=dict)


__all__ = ["Quote", "Bar", "InstrumentInfo"]
