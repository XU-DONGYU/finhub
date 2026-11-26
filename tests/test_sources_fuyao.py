"""fuyao 信封、错误码、行情/批量/目录/龙虎榜解析的离线单测。"""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.errors import (  # noqa: E402
    DataUnavailableError,
    SourceError,
    SourceRateLimited,
    ValidationError,
)
from finhub.parsing.fuyao import (  # noqa: E402
    TZ8,
    check_envelope,
    ms_to_date,
    parse_dragon_tiger,
    parse_etf_snapshot,
    parse_historical,
    parse_historical_batch,
    parse_snapshot,
    parse_tickers,
)
from finhub.sources.fuyao import FuyaoSource  # noqa: E402


def envelope(data=None, *, code=0, message="success", request_id="rid-1") -> dict:
    return {"code": code, "message": message, "request_id": request_id, "data": data}


SNAPSHOT = {
    "timestamp": 1_784_275_991_000,
    "total": 2,
    "item": [
        {
            "thscode": "600519.SH",
            "ticker": "600519",
            "volume": 3_098_875,
            "turnover": 3_937_375_200,
            "last_price": 1277.8,
            "price_change": 21.8,
            "price_change_ratio_pct": 1.735669,
            "open_price": 1252.08,
            "high_price": 1282,
            "low_price": 1250.21,
            "prev_price": 1256,
        },
        {
            "thscode": "000001.SZ",
            "ticker": "000001",
            "volume": 1_667_967,
            "turnover": 2_057_867_049,
            "last_price": 12.4,
            "price_change": 0.1,
            "price_change_ratio_pct": 0.81,
            "open_price": 12.29,
            "high_price": 12.47,
            "low_price": 12.13,
            "prev_price": 12.3,
        },
    ],
}

ETF_SNAPSHOT = {
    "timestamp": 1_784_210_584_000,
    "item": [
        {
            "thscode": "510300.SH",
            "ticker": "510300",
            "last_price": 4.753,
            "open_price": 4.775,
            "high_price": 4.825,
            "low_price": 4.724,
            "prev_price": 4.838,
            "price_change_ratio_pct": -1.756924,
            "price_change": -0.085,
            "volume": 1_657_822_800,
            "turnover": 7_909_234_100,
            "price_amplitude_ratio_pct": 2.08764,
            "turnover_ratio_pct": 9.012068,
        }
    ],
}

HISTORICAL = {
    "timestamp": 1_747_584_000_000,
    "item": [
        {
            "date_ms": 1_716_134_400_000,
            "open_price": 1611.602,
            "high_price": 1626.602,
            "low_price": 1601.722,
            "close_price": 1602.612,
            "volume": 3_142_572.0,
            "turnover": 5_401_389_334.87,
        },
        {
            "date_ms": 1_716_220_800_000,
            "open_price": 1600.0,
            "high_price": 1620.0,
            "low_price": 1590.0,
            "close_price": 1610.0,
            "volume": 2_000_000,
            "turnover": 3_200_000_000,
        },
    ],
}

BATCH = {
    "interval": "1d",
    "adjust": "forward",
    "item": [
        {"thscode": "600519.SH", "timestamp": 1_767_110_400_000, "item": HISTORICAL["item"]},
        {"thscode": "000001.SZ", "timestamp": None, "item": []},
    ],
}

TICKERS_PAGE = {
    "timestamp": 1_716_105_600_000,
    "item": [
        {
            "thscode": "600519.SH",
            "ticker": "600519",
            "name": "贵州茅台",
            "exchange": "SH",
            "asset_type": "a-share",
            "currency": "CNY",
            "list_date": "2001-08-27",
        },
        {
            "thscode": "510300.SH",
            "ticker": "510300",
            "name": "沪深300ETF",
            "exchange": "SH",
            "asset_type": "fund-etf",
            "currency": "CNY",
            "list_date": "2012-05-28",
        },
    ],
}

DRAGON = {
    "timestamp": 1_782_921_600_000,
    "board_type": "all",
    "trade_date": "2026-07-01",
    "count": 80,
    "stock_count": 75,
    "stock_items": [
        {
            "thscode": "002407.SZ",
            "ticker": "002407",
            "name": "多氟多",
            "change": 0.09994,
            "net_value": 1_786_253_128.23,
            "net_rate": 0.11901893,
            "buy_value": 2_674_755_016.05,
            "sell_value": 888_501_887.82,
            "limit_reason": "涨价",
            "range_days": 3,
        }
    ],
    "hot_money_items": [{"name": "某游资", "buying": 123.4, "rows": []}],
}


class FakeHttp:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls: list[dict] = []

    def get_json(self, url, *, params=None, headers=None):
        self.calls.append({"url": url, "params": params or {}, "headers": headers or {}})
        return self.payloads.pop(0)


def make_source(payloads, *, api_key="test-key", names=None, now=None):
    http = FakeHttp(payloads)
    source = FuyaoSource(
        http,
        base_url="https://fuyao.test/",
        api_key=api_key,
        names=names,
        now=now or (lambda: dt.datetime(2026, 11, 25, 12, 0, tzinfo=TZ8)),
    )
    return source, http


# ---------------------------------------------------------------- 信封/错误码
def test_check_envelope_success_and_string_code():
    assert check_envelope(envelope({"a": 1})) == {"a": 1}
    assert check_envelope({"code": "0", "data": {"b": 2}}) == {"b": 2}


@pytest.mark.parametrize(
    "code,expected",
    [
        (4001, SourceRateLimited),
        (2001, DataUnavailableError),
        (2003, DataUnavailableError),
        (2004, DataUnavailableError),
        (1002, ValidationError),
        (1003, ValidationError),
        (3001, DataUnavailableError),
        (3004, DataUnavailableError),
        (2002, SourceError),
        (5001, SourceError),
    ],
)
def test_check_envelope_maps_error_codes(code, expected):
    with pytest.raises(expected) as excinfo:
        check_envelope(envelope(None, code=code, message="boom"))
    assert f"code={code}" in (excinfo.value.detail or "")


def test_check_envelope_rejects_non_dict():
    with pytest.raises(SourceError):
        check_envelope(["not", "a", "dict"])


# ---------------------------------------------------------------- 解析
def test_parse_snapshot_maps_fields_and_empty_name():
    quotes = parse_snapshot(SNAPSHOT)
    assert len(quotes) == 2
    first = quotes[0]
    assert first.code == "600519"
    assert first.name == ""
    assert first.price == pytest.approx(1277.8)
    assert first.prev_close == pytest.approx(1256)
    assert first.change == pytest.approx(21.8)
    assert first.change_pct == pytest.approx(1.735669)
    assert first.volume == pytest.approx(3_098_875)
    assert first.amount == pytest.approx(3_937_375_200)
    assert first.ts == "2026-07-17 16:13:11"
    assert first.source == "fuyao"
    # 振幅缺失时由 high/low/prev 推导，成交量单位保持原始股数。
    assert first.amplitude_pct == pytest.approx((1282 - 1250.21) / 1256 * 100)
    assert first.turnover_pct == 0.0


def test_parse_snapshot_uses_name_map_and_skips_invalid_prices():
    data = {
        "timestamp": SNAPSHOT["timestamp"],
        "item": [
            dict(SNAPSHOT["item"][0]),
            {"thscode": "000002.SZ", "ticker": "000002", "last_price": None},
            {"thscode": "", "last_price": 1.0},
        ],
    }
    quotes = parse_snapshot(data, names={"600519.SH": "贵州茅台"})
    assert len(quotes) == 1
    assert quotes[0].name == "贵州茅台"


def test_parse_etf_snapshot_reads_amplitude_and_turnover_ratio():
    quotes = parse_etf_snapshot(ETF_SNAPSHOT)
    assert len(quotes) == 1
    quote = quotes[0]
    assert quote.code == "510300"
    assert quote.price == pytest.approx(4.753)
    assert quote.amplitude_pct == pytest.approx(2.08764)
    assert quote.turnover_pct == pytest.approx(9.012068)


def test_parse_historical_converts_ms_to_beijing_date():
    bars = parse_historical(HISTORICAL)
    assert [bar.date for bar in bars] == ["2024-05-20", "2024-05-21"]
    assert bars[0].open == pytest.approx(1611.602)
    assert bars[0].close == pytest.approx(1602.612)
    assert bars[0].volume == pytest.approx(3_142_572)
    assert bars[0].amount == pytest.approx(5_401_389_334.87)
    assert bars[0].source == "fuyao"
    assert ms_to_date(1_716_134_400_000) == "2024-05-20"


def test_parse_historical_batch_keeps_empty_groups():
    groups = parse_historical_batch(BATCH)
    assert set(groups) == {"600519.SH", "000001.SZ"}
    assert [bar.date for bar in groups["600519.SH"]] == ["2024-05-20", "2024-05-21"]
    assert groups["000001.SZ"] == []


def test_parse_tickers_filters_asset_type_and_maps_instrument():
    stocks = parse_tickers(TICKERS_PAGE, asset="stock")
    assert [item.code for item in stocks] == ["600519"]
    assert stocks[0].name == "贵州茅台"
    assert stocks[0].exchange == "SH"
    assert stocks[0].listing_date == "2001-08-27"
    assert stocks[0].extra["asset_type"] == "a-share"

    etfs = parse_tickers(TICKERS_PAGE, asset="etf")
    assert [item.code for item in etfs] == ["510300"]
    assert parse_tickers(TICKERS_PAGE, asset="cb") == []


def test_parse_dragon_tiger_normalises_lists():
    result = parse_dragon_tiger(DRAGON)
    assert result["trade_date"] == "2026-07-01"
    assert result["board_type"] == "all"
    assert result["count"] == 80
    assert result["stock_count"] == 75
    assert result["items"][0]["name"] == "多氟多"
    assert result["items"][0]["net_value"] == pytest.approx(1_786_253_128.23)
    assert result["hot_money"][0]["name"] == "某游资"
    assert result["source"] == "fuyao"


# ---------------------------------------------------------------- 适配器
def test_source_disabled_without_api_key():
    source, http = make_source([], api_key="")
    assert source.enabled is False
    with pytest.raises(DataUnavailableError):
        source.quote("600000")
    assert http.calls == []


def test_source_quotes_sends_api_key_and_parses_order():
    source, http = make_source([envelope(SNAPSHOT)])
    quotes = source.quotes(["600519", "000001"], asset="stock")
    assert [quote.code for quote in quotes] == ["600519", "000001"]
    call = http.calls[0]
    assert call["url"] == "https://fuyao.test/api/a-share/prices/snapshot"
    assert call["params"] == {"thscodes": "600519.SH,000001.SZ"}
    assert call["headers"] == {"X-api-key": "test-key"}


def test_source_quote_etf_uses_fund_endpoint_and_singular_param():
    source, http = make_source([envelope(ETF_SNAPSHOT)])
    quote = source.quote("510300", asset="etf")
    assert quote is not None and quote.code == "510300"
    call = http.calls[0]
    assert call["url"] == "https://fuyao.test/api/fund/market/snapshot"
    assert call["params"] == {"thscode": "510300.SH"}


def test_source_quote_unsupported_asset_raises():
    source, http = make_source([])
    with pytest.raises(DataUnavailableError):
        source.quote("AAPL", asset="us_etf")
    assert http.calls == []


def test_source_bars_uses_forward_adjust_and_window():
    source, http = make_source([envelope(HISTORICAL)])
    bars = source.bars("600519", 250)
    assert len(bars) == 2
    params = http.calls[0]["params"]
    assert params["thscode"] == "600519.SH"
    assert params["interval"] == "1d"
    assert params["adjust"] == "forward"
    assert params["end"] == int(dt.datetime(2026, 11, 25, 12, 0, tzinfo=TZ8).timestamp() * 1000)
    span_days = (params["end"] - params["start"]) / 86_400_000
    assert 500 <= span_days <= 520


def test_source_bars_etf_rejects_non_forward_adjust():
    source, _http = make_source([])
    with pytest.raises(ValidationError):
        source.bars("510300", 30, asset="etf", adjust="hfq")


def test_source_bars_batch_chunks_by_ten_and_merges():
    codes = [f"60{i:04d}" for i in range(12)]
    http = FakeHttp([
        envelope({
            "interval": "1d",
            "adjust": "forward",
            "item": [
                {"thscode": "600000.SH", "item": HISTORICAL["item"]},
                {"thscode": "600001.SH", "item": []},
            ],
        }),
        envelope({
            "interval": "1d",
            "adjust": "forward",
            "item": [{"thscode": "600010.SH", "item": HISTORICAL["item"]}],
        }),
    ])
    source = FuyaoSource(
        http,
        base_url="https://fuyao.test",
        api_key="test-key",
        now=lambda: dt.datetime(2026, 11, 25, 12, 0, tzinfo=TZ8),
    )
    result = source.bars_batch(codes, 250)
    assert len(http.calls) == 2
    first_batch = http.calls[0]["params"]["thscodes"].split(",")
    second_batch = http.calls[1]["params"]["thscodes"].split(",")
    assert len(first_batch) == 10
    assert len(second_batch) == 2
    assert len(result) == 12
    assert len(result["600000"]) == 2
    assert result["600001"] == []
    assert result["600010"] == result["600000"]
    assert result["600011"] == []


def test_source_universe_paginates_until_short_page(monkeypatch):
    monkeypatch.setattr("finhub.sources.fuyao._TICKERS_PAGE_LIMIT", 2)
    page_two = {
        "timestamp": 1_716_105_600_000,
        "item": [
            {
                "thscode": "000001.SZ",
                "ticker": "000001",
                "name": "平安银行",
                "exchange": "SZ",
                "asset_type": "a-share",
            }
        ],
    }
    source, http = make_source([envelope(TICKERS_PAGE), envelope(page_two)])
    instruments = source.universe("stock")
    assert [item.code for item in instruments] == ["600519", "000001"]
    assert http.calls[0]["params"] == {"asset_type": "a-share", "limit": 2, "offset": 0}
    assert http.calls[1]["params"] == {"asset_type": "a-share", "limit": 2, "offset": 2}


def test_source_universe_unsupported_asset_returns_empty():
    source, http = make_source([])
    assert source.universe("cb") == []
    assert source.universe("us_etf") == []
    assert http.calls == []


def test_source_dragon_tiger_passes_params_and_parses():
    source, http = make_source([envelope(DRAGON)])
    result = source.dragon_tiger("2026-07-01", "org")
    assert result["items"][0]["ticker"] == "002407"
    call = http.calls[0]
    assert call["url"] == "https://fuyao.test/api/a-share/special-data/dragon-tiger-list"
    assert call["params"] == {"board_type": "org", "date": "2026-07-01"}


def test_source_dragon_tiger_rejects_bad_board_type():
    source, http = make_source([])
    with pytest.raises(ValidationError):
        source.dragon_tiger(None, "bogus")
    assert http.calls == []


def test_source_etf_snapshot_uses_fund_snapshot():
    source, http = make_source([envelope(ETF_SNAPSHOT)])
    quotes = source.etf_snapshot(["510300"])
    assert [quote.code for quote in quotes] == ["510300"]
    assert http.calls[0]["url"].endswith("/api/fund/market/snapshot")
