"""腾讯行情适配器：qt.gtimg.cn 实时快照 + web.ifzq.gtimg.cn 前复权日 K。"""
from __future__ import annotations

from typing import Sequence

from ..parsing.symbols import normalize_code, tencent_symbol
from ..parsing.tencent import parse_kline_payload, parse_quote_text
from .base import Bar, InstrumentInfo, MarketDataSource, Quote, chunked
from .http import HttpClient

# 单次快照请求的代码数上限，避免 URL 过长被上游截断。
_QUOTE_BATCH_SIZE = 60

_ADJUST_MAP = {
    "qfq": "qfq",
    "forward": "qfq",
    "hfq": "hfq",
    "backward": "hfq",
    "none": "",
    "": "",
}


class TencentSource(MarketDataSource):
    id = "tencent"
    display_name = "腾讯行情"
    kind = "market"
    capabilities = frozenset({"quote", "bars"})

    def __init__(
        self,
        http: HttpClient,
        *,
        quote_url: str,
        kline_url: str,
        batch_size: int = _QUOTE_BATCH_SIZE,
    ):
        self.http = http
        self.quote_url = quote_url
        self.kline_url = kline_url
        self.batch_size = max(int(batch_size), 1)

    def _quote_url(self, query: str) -> str:
        base = self.quote_url
        if not base.endswith(("=", "?")):
            base = f"{base}="
        return f"{base}{query}"

    def quote(self, code: str, asset: str = "stock") -> Quote | None:
        quotes = self.quotes([code], asset=asset)
        return quotes[0] if quotes else None

    def quotes(self, codes: Sequence[str], asset: str = "stock") -> list[Quote]:
        entries: list[tuple[str, str]] = []
        for raw in codes:
            code, exchange = normalize_code(raw, asset)
            entries.append((tencent_symbol(code, exchange), code))
        if not entries:
            return []

        result: list[Quote] = []
        for chunk in chunked(entries, self.batch_size):
            query = ",".join(symbol for symbol, _ in chunk)
            text = self.http.get_text(self._quote_url(query), encoding="gbk")
            by_code = {quote.code: quote for quote in parse_quote_text(text, source=self.id)}
            for _symbol, code in chunk:
                quote = by_code.get(code)
                if quote is not None:
                    result.append(quote)
        return result

    def bars(
        self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq"
    ) -> list[Bar]:
        days = max(int(days), 1)
        digits, exchange = normalize_code(code, asset)
        symbol = tencent_symbol(digits, exchange)
        fq = _ADJUST_MAP.get((adjust or "").lower(), "qfq")
        param = f"{symbol},day,,,{days},{fq}"
        payload = self.http.get_json(self.kline_url, params={"param": param})
        bars = parse_kline_payload(payload, symbol, source=self.id)
        return bars[-days:]

    def universe(self, asset: str) -> list[InstrumentInfo]:
        """腾讯没有稳定的全市场目录端点，股票池由 fuyao/meta 提供。"""
        return []
