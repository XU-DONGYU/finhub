"""腾讯行情解析与适配器离线单测（GBK 文本 + fqkline JSON 均为夹具）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.errors import ValidationError  # noqa: E402
from finhub.parsing.tencent import parse_kline_payload, parse_quote_text  # noqa: E402
from finhub.sources.tencent import TencentSource  # noqa: E402

_FIELDS = 88


def quote_line(
    symbol: str,
    *,
    name: str = "测试股份",
    code: str = "600000",
    price: float = 10.67,
    prev_close: float = 10.69,
    open_price: float = 10.74,
    high: float = 10.79,
    low: float = 10.52,
    volume_lots: int = 717_581,
    amount_wan: int = 76_174,
    change: float = -0.02,
    change_pct: float = -0.19,
    turnover_pct: float = 0.22,
    pe: str = "6.86",
    amplitude_pct: float = 2.53,
    float_mv_100m: float = 3553.73,
    total_mv_100m: float = 3553.73,
    ts: str = "20261125161450",
) -> str:
    parts = [""] * _FIELDS
    parts[0] = "1"
    parts[1] = name
    parts[2] = code
    parts[3] = str(price)
    parts[4] = str(prev_close)
    parts[5] = str(open_price)
    parts[6] = str(volume_lots)
    for index in range(5):
        parts[9 + index * 2] = str(round(price - 0.01 * index, 2))
        parts[10 + index * 2] = str(901)
        parts[19 + index * 2] = str(round(price + 0.01 * (index + 1), 2))
        parts[20 + index * 2] = str(646)
    parts[30] = ts
    parts[31] = str(change)
    parts[32] = str(change_pct)
    parts[33] = str(high)
    parts[34] = str(low)
    parts[35] = f"{price}/{volume_lots}/761740930"
    parts[36] = str(volume_lots)
    parts[37] = str(amount_wan)
    parts[38] = str(turnover_pct)
    parts[39] = pe
    parts[41] = str(high)
    parts[42] = str(low)
    parts[43] = str(amplitude_pct)
    parts[44] = str(float_mv_100m)
    parts[45] = str(total_mv_100m)
    return f'v_{symbol}="' + "~".join(parts) + '";'


class FakeHttp:
    def __init__(self, *, texts=None, payloads=None):
        self.texts = list(texts or [])
        self.payloads = list(payloads or [])
        self.calls: list[dict] = []

    def get_text(self, url, *, params=None, headers=None, encoding=None):
        self.calls.append({"kind": "text", "url": url, "params": params, "encoding": encoding})
        return self.texts.pop(0)

    def get_json(self, url, *, params=None, headers=None):
        self.calls.append({"kind": "json", "url": url, "params": params})
        return self.payloads.pop(0)


def test_parse_quote_text_maps_units_and_timestamp():
    text = quote_line("sh600000")
    quotes = parse_quote_text(text)
    assert len(quotes) == 1
    quote = quotes[0]
    assert quote.code == "600000"
    assert quote.name == "测试股份"
    assert quote.price == pytest.approx(10.67)
    assert quote.prev_close == pytest.approx(10.69)
    assert quote.open == pytest.approx(10.74)
    assert quote.high == pytest.approx(10.79)
    assert quote.low == pytest.approx(10.52)
    assert quote.change == pytest.approx(-0.02)
    assert quote.change_pct == pytest.approx(-0.19)
    assert quote.volume == pytest.approx(717_581 * 100)          # 手 → 股
    assert quote.amount == pytest.approx(76_174 * 10_000)         # 万元 → 元
    assert quote.turnover_pct == pytest.approx(0.22)
    assert quote.amplitude_pct == pytest.approx(2.53)
    assert quote.pe_ttm == pytest.approx(6.86)
    assert quote.total_mv == pytest.approx(3553.73e8)
    assert quote.float_mv == pytest.approx(3553.73e8)
    assert quote.bid[0] == (pytest.approx(10.67), pytest.approx(901 * 100))
    assert quote.ask[0][0] == pytest.approx(10.68)
    assert quote.ts == "2026-11-25 16:14:50"
    assert quote.source == "tencent"


def test_parse_quote_text_handles_batch_lines_and_placeholders():
    text = "\n".join([
        quote_line("sh600000"),
        quote_line("sz000001", name="平安银行", code="000001", price=12.4, prev_close=12.3),
        'v_pv_none_match="1";',
        "",
    ])
    quotes = parse_quote_text(text)
    assert [quote.code for quote in quotes] == ["600000", "000001"]
    assert quotes[1].name == "平安银行"


def test_parse_quote_text_skips_zero_price_and_short_rows():
    zero = quote_line("sz000002", price=0.0)
    short = 'v_sh600001="1~只有几个字段~600001~1.0";'
    assert parse_quote_text("\n".join([zero, short])) == []


def test_parse_quote_text_handles_multiple_entries_per_line():
    text = quote_line("sh600000") + quote_line("sz000001", code="000001")
    quotes = parse_quote_text(text)
    assert [quote.code for quote in quotes] == ["600000", "000001"]


def test_parse_quote_text_code_fallback_when_field_missing():
    line = quote_line("sh600000", code="")
    assert parse_quote_text(line)[0].code == "600000"


def _kline_payload(symbol: str, rows, *, key: str = "qfqday"):
    return {"code": 0, "msg": "", "data": {symbol: {key: rows}}}


def test_parse_kline_payload_sorts_and_converts_units():
    rows = [
        ["2026-11-25", "10.74", "10.67", "10.79", "10.52", "717581"],
        ["2026-11-24", "10.62", "10.69", "10.75", "10.45", "724504"],
        ["2026-11-23", "10.80", "10.75", "10.86", "10.64", "785263"],
    ]
    bars = parse_kline_payload(_kline_payload("sh600000", rows), "sh600000")
    assert [bar.date for bar in bars] == ["2026-11-23", "2026-11-24", "2026-11-25"]
    assert bars[-1].open == pytest.approx(10.74)
    assert bars[-1].close == pytest.approx(10.67)
    assert bars[-1].high == pytest.approx(10.79)
    assert bars[-1].low == pytest.approx(10.52)
    assert bars[-1].volume == pytest.approx(717_581 * 100)
    assert bars[-1].source == "tencent"


def test_parse_kline_payload_falls_back_to_day_and_handles_missing_node():
    payload = _kline_payload("sh600000", [["2026-11-25", "1.0", "1.1", "1.2", "0.9", "100"]], key="day")
    bars = parse_kline_payload(payload, "sh600000")
    assert len(bars) == 1
    assert bars[0].date == "2026-11-25"
    assert parse_kline_payload({"data": {}}, "sh600000") == []
    assert parse_kline_payload({"data": {"sh600000": {"qfqday": []}}}, "sh600000") == []


def test_star_688_689_uses_1_share_unit_in_quote_and_kline():
    star_quote = quote_line("sh688981", code="688981", name="中芯国际", volume_lots=58_225_089)
    cdr_quote = quote_line("sh689009", code="689009", name="九号公司", volume_lots=11_866_512)
    quotes = parse_quote_text(star_quote + "\n" + cdr_quote)
    assert quotes[0].volume == pytest.approx(58_225_089)
    assert quotes[0].bid[0][1] == pytest.approx(901)
    assert quotes[1].volume == pytest.approx(11_866_512)

    star_bars = parse_kline_payload(
        _kline_payload("sh688981", [["2026-12-04", "132.50", "129.25", "132.51", "127.01", "58225089"]]),
        "sh688981",
    )
    cdr_bars = parse_kline_payload(
        _kline_payload("sh689009", [["2026-12-04", "30.00", "30.32", "30.50", "29.90", "11866512"]]),
        "sh689009",
    )
    assert star_bars[0].volume == pytest.approx(58_225_089)
    assert cdr_bars[0].volume == pytest.approx(11_866_512)


def test_source_quotes_batches_and_keeps_request_order():
    http = FakeHttp(texts=[
        quote_line("sh600000") + "\n" + quote_line("sz000001", code="000001"),
        quote_line("sz000002", code="000002", name="万科A"),
    ])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get", batch_size=2)
    quotes = source.quotes(["600000", "000001", "000002"])
    assert [quote.code for quote in quotes] == ["600000", "000001", "000002"]
    assert http.calls[0]["url"] == "https://qt.test/q=sh600000,sz000001"
    assert http.calls[1]["url"] == "https://qt.test/q=sz000002"
    assert http.calls[0]["encoding"] == "gbk"


def test_source_quotes_omits_missing_code():
    http = FakeHttp(texts=[quote_line("sh600000")])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    quotes = source.quotes(["600000", "000001"])
    assert [quote.code for quote in quotes] == ["600000"]


def test_source_quote_returns_none_when_missing():
    http = FakeHttp(texts=['v_pv_none_match="1";'])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    assert source.quote("600000") is None


def test_source_quotes_etf_and_bj_symbols():
    http = FakeHttp(texts=[
        quote_line("sh510300", code="510300", name="沪深300ETF"),
        quote_line("bj430047", code="430047", name="诺思兰德"),
    ])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    assert source.quotes(["510300"], asset="etf")[0].code == "510300"
    assert source.quotes(["430047"])[0].code == "430047"
    assert http.calls[0]["url"].endswith("sh510300")
    assert http.calls[1]["url"].endswith("bj430047")


def test_source_quotes_rejects_invalid_code():
    http = FakeHttp()
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    with pytest.raises(ValidationError):
        source.quotes(["ABC"])


def test_source_bars_builds_qfq_param_and_slices_days():
    rows = [
        ["2026-11-18", "10.76", "10.72", "10.89", "10.68", "655271"],
        ["2026-11-19", "10.72", "10.70", "10.82", "10.61", "677634"],
        ["2026-11-20", "10.68", "10.87", "10.88", "10.60", "1008667"],
    ]
    http = FakeHttp(payloads=[_kline_payload("sh600000", rows)])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    bars = source.bars("600000", 2)
    assert [bar.date for bar in bars] == ["2026-11-19", "2026-11-20"]
    assert http.calls[0]["params"] == {"param": "sh600000,day,,,2,qfq"}


def test_source_bars_no_adjust_uses_empty_fq_and_clamps_days():
    http = FakeHttp(payloads=[_kline_payload("sh600000", [
        ["2026-11-25", "1.0", "1.1", "1.2", "0.9", "100"],
    ])])
    source = TencentSource(http, quote_url="https://qt.test/q=", kline_url="https://kline.test/get")
    source.bars("600000", 0, adjust="none")
    assert http.calls[0]["params"] == {"param": "sh600000,day,,,1,"}
