"""数据源端口（Ports & Adapters）。

core/services 只依赖这里的协议与 DTO，不依赖 requests、具体 URL 或响应字段。
"""
from __future__ import annotations

from typing import Iterable, Protocol, Sequence

from ..models import Bar, InstrumentInfo, Quote

__all__ = [
    "Quote",
    "Bar",
    "InstrumentInfo",
    "MarketDataSource",
    "TrackSource",
    "SourceRegistryProtocol",
    "chunked",
]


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
