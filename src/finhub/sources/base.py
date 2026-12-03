"""数据源端口（Ports & Adapters）。

core/services 只依赖这里的协议与 DTO，不依赖 requests、具体 URL 或响应字段。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Protocol, Sequence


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


class MarketDataSource(Protocol):
    id: str
    capabilities: frozenset[str]

    def quote(self, code: str, asset: str = "stock") -> Quote | None: ...
    def quotes(self, codes: Sequence[str], asset: str = "stock") -> list[Quote]: ...
    def bars(self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq") -> list[Bar]: ...
    def universe(self, asset: str) -> list[InstrumentInfo]: ...


class TrackSource(Protocol):
    """与行情无关的追踪数据源（龙虎榜等）。"""
    id: str

    def dragon_tiger(self, trade_date: str | None, board_type: str) -> dict: ...


class SourceRegistryProtocol(Protocol):
    def quote(self, code: str, asset: str = "stock") -> Quote: ...
    def bars(self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq") -> list[Bar]: ...
    def universe(self, asset: str) -> list[InstrumentInfo]: ...
    def dragon_tiger(self, trade_date: str | None, board_type: str = "all") -> dict: ...


def chunked(items: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]
