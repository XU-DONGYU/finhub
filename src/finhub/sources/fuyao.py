"""fuyao（同花顺金融数据服务）适配器。

契约：GET + ``X-api-key`` + 统一信封 ``{code,message,request_id,data}``；``code=0`` 才是成功。
文档：https://fuyao.aicubes.cn/ ；本项目的 Key 来自 HITHINK_FINANCE_API_KEY。

说明：
- ``prices/snapshot`` 不返回中文名，``name`` 由调用方传入的本地名称映射补齐，缺失留空；
- ``meta/tickers/list`` 没有可转债类型，``universe("cb")`` / ``universe("us_etf")`` 返回空列表；
- ETF 历史行情固定前复权，不接受 ``adjust`` 参数。
"""
from __future__ import annotations

import datetime as dt
from typing import Callable, Mapping, Sequence

from ..errors import DataUnavailableError, ValidationError
from ..parsing.fuyao import (
    TZ8,
    check_envelope,
    parse_dragon_tiger,
    parse_etf_snapshot,
    parse_historical,
    parse_historical_batch,
    parse_snapshot,
    parse_tickers,
)
from ..parsing.symbols import normalize_code, thscode
from .base import Bar, InstrumentInfo, MarketDataSource, Quote, TrackSource, chunked
from .http import HttpClient

_SNAPSHOT_PATH = {
    "stock": "/api/a-share/prices/snapshot",
    "etf": "/api/fund/market/snapshot",
}
_HISTORICAL_PATH = {
    "stock": "/api/a-share/prices/historical",
    "etf": "/api/fund/market/historical",
}
_HISTORICAL_BATCH_PATH = {
    "stock": "/api/a-share/prices/historical-batch",
    "etf": "/api/fund/market/historical-batch",
}
_TICKERS_PATH = "/api/meta/tickers/list"
_DRAGON_TIGER_PATH = "/api/a-share/special-data/dragon-tiger-list"

_SNAPSHOT_BATCH = 100      # fund/market/snapshot 文档上限
_HISTORICAL_BATCH = 10     # historical-batch 文档上限
_TICKERS_PAGE_LIMIT = 1000
_TICKERS_MAX_PAGES = 30

_ADJUST_MAP = {
    "qfq": "forward",
    "forward": "forward",
    "hfq": "backward",
    "backward": "backward",
    "none": "none",
}

_BOARD_TYPES = frozenset({"all", "org", "hot_money"})


class FuyaoSource(MarketDataSource, TrackSource):
    id = "fuyao"
    display_name = "同花顺 fuyao"
    kind = "market"
    capabilities = frozenset({"quote", "bars", "universe", "dragon_tiger", "etf_snapshot"})

    def __init__(
        self,
        http: HttpClient,
        *,
        base_url: str,
        api_key: str,
        names: Mapping[str, str] | None = None,
        now: Callable[[], dt.datetime] | None = None,
    ):
        self.http = http
        self.base_url = base_url.rstrip("/")
        self.api_key = (api_key or "").strip()
        self._names = dict(names or {})
        self._now = now or (lambda: dt.datetime.now(TZ8))

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _get(self, path: str, params: dict | None = None) -> dict:
        """返回 data；code != 0 抛 SourceError（保留 code/request_id）。"""
        if not self.enabled:
            raise DataUnavailableError("fuyao 未配置 API Key")
        payload = self.http.get_json(
            self._url(path),
            params=params or {},
            headers={"X-api-key": self.api_key},
        )
        data = check_envelope(payload)
        return data if isinstance(data, dict) else {}

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _require_asset(asset: str) -> str:
        if asset in _SNAPSHOT_PATH:
            return asset
        raise DataUnavailableError(f"fuyao 适配器不支持资产类型 {asset}")

    def _window(self, days: int, *, max_years: int) -> tuple[int, int]:
        days = max(int(days), 1)
        end_dt = self._now()
        end_ms = int(end_dt.timestamp() * 1000)
        span = max(days * 2, days + 30) + 10
        span = min(span, int(max_years * 365.25))
        start_ms = end_ms - span * 86_400_000
        return start_ms, end_ms

    @staticmethod
    def _adjust(adjust: str) -> str:
        key = (adjust or "").lower()
        if key not in _ADJUST_MAP:
            raise ValidationError(f"不支持的复权方式：{adjust}（可选 qfq/hfq/none）")
        return _ADJUST_MAP[key]

    # ------------------------------------------------------------------ 行情
    def quote(self, code: str, asset: str = "stock") -> Quote | None:
        quotes = self.quotes([code], asset=asset)
        return quotes[0] if quotes else None

    def quotes(self, codes: Sequence[str], asset: str = "stock") -> list[Quote]:
        asset = self._require_asset(asset)
        entries: list[tuple[str, str]] = []
        for raw in codes:
            digits, exchange = normalize_code(raw, asset)
            entries.append((thscode(digits, exchange), digits))
        if not entries:
            return []

        # 文档：A 股快照用 thscodes（复数），场内基金快照用 thscode（单数）。
        code_param = "thscodes" if asset == "stock" else "thscode"
        result: list[Quote] = []
        for chunk in chunked(entries, _SNAPSHOT_BATCH):
            data = self._get(
                _SNAPSHOT_PATH[asset],
                {code_param: ",".join(ths for ths, _ in chunk)},
            )
            parser = parse_etf_snapshot if asset == "etf" else parse_snapshot
            by_code = {
                quote.code: quote for quote in parser(data, names=self._names, source=self.id)
            }
            for _ths, digits in chunk:
                quote = by_code.get(digits)
                if quote is not None:
                    result.append(quote)
        return result

    def bars(
        self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq"
    ) -> list[Bar]:
        asset = self._require_asset(asset)
        days = max(int(days), 1)
        digits, exchange = normalize_code(code, asset)
        params: dict = {
            "thscode": thscode(digits, exchange),
            "interval": "1d",
        }
        if asset == "stock":
            start_ms, end_ms = self._window(days, max_years=10)
            params.update({"start": start_ms, "end": end_ms, "adjust": self._adjust(adjust)})
        else:
            if (adjust or "qfq").lower() not in {"qfq", "forward"}:
                raise ValidationError("fuyao ETF 历史行情固定前复权，仅支持 adjust=qfq")
            start_ms, end_ms = self._window(days, max_years=5)
            params.update({"start": start_ms, "end": end_ms})
        data = self._get(_HISTORICAL_PATH[asset], params)
        bars = parse_historical(data, source=self.id)
        return bars[-days:]

    def bars_batch(
        self,
        codes: Sequence[str],
        days: int,
        *,
        asset: str = "stock",
        adjust: str = "qfq",
    ) -> dict[str, list[Bar]]:
        """批量日 K：单批最多 10 个代码，结果按 6 位代码归并；无记录的代码给空列表。"""
        asset = self._require_asset(asset)
        days = max(int(days), 1)
        entries: list[tuple[str, str]] = []
        result: dict[str, list[Bar]] = {}
        for raw in codes:
            digits, exchange = normalize_code(raw, asset)
            entries.append((thscode(digits, exchange), digits))
            result.setdefault(digits, [])
        if not entries:
            return result

        if asset == "stock":
            start_ms, end_ms = self._window(days, max_years=10)
            common: dict = {
                "interval": "1d",
                "start": start_ms,
                "end": end_ms,
                "adjust": self._adjust(adjust),
            }
        else:
            if (adjust or "qfq").lower() not in {"qfq", "forward"}:
                raise ValidationError("fuyao ETF 历史行情固定前复权，仅支持 adjust=qfq")
            start_ms, end_ms = self._window(days, max_years=5)
            common = {"interval": "1d", "start": start_ms, "end": end_ms}

        for chunk in chunked(entries, _HISTORICAL_BATCH):
            params = dict(common)
            params["thscodes"] = ",".join(ths for ths, _ in chunk)
            data = self._get(_HISTORICAL_BATCH_PATH[asset], params)
            groups = parse_historical_batch(data, source=self.id)
            by_thscode = {ths.upper(): digits for ths, digits in chunk}
            for group_thscode, bars in groups.items():
                digits = by_thscode.get(group_thscode.upper())
                if digits is not None:
                    result[digits] = bars[-days:]
        return result

    # ------------------------------------------------------------------ 目录
    def universe(self, asset: str) -> list[InstrumentInfo]:
        """分页拉取代码表；仅支持 A 股（stock）与 ETF，其余资产返回空列表。"""
        if asset not in {"stock", "etf"}:
            # 可转债、美股 ETF 不在 fuyao 目录类型中，明确返回空，交由上层报数据不可用。
            return []
        instruments: list[InstrumentInfo] = []
        offset = 0
        for _page in range(_TICKERS_MAX_PAGES):
            data = self._get(
                _TICKERS_PATH,
                {
                    "asset_type": "a-share" if asset == "stock" else "fund-etf",
                    "limit": _TICKERS_PAGE_LIMIT,
                    "offset": offset,
                },
            )
            rows = data.get("item") if isinstance(data, dict) else None
            rows = rows if isinstance(rows, list) else []
            instruments.extend(parse_tickers(data, asset=asset, source=self.id))
            if len(rows) < _TICKERS_PAGE_LIMIT:
                break
            offset += _TICKERS_PAGE_LIMIT
        return instruments

    # ------------------------------------------------------------------ 追踪
    def dragon_tiger(self, trade_date: str | None, board_type: str) -> dict:
        if board_type not in _BOARD_TYPES:
            raise ValidationError(f"board_type 仅支持 all/org/hot_money：{board_type}")
        params: dict = {"board_type": board_type}
        if trade_date:
            params["date"] = trade_date
        data = self._get(_DRAGON_TIGER_PATH, params)
        result = parse_dragon_tiger(data, source=self.id)
        if not result.get("trade_date") and trade_date:
            result["trade_date"] = trade_date
        return result

    def etf_snapshot(self, codes: Sequence[str]) -> list[Quote]:
        return self.quotes(list(codes), asset="etf")
