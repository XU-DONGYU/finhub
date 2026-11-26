"""iFinD quantapi 适配器离线单测：token 刷新/缓存、CPS、日期换算、EOD 合成。"""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.errors import DataUnavailableError, SourceError, ValidationError  # noqa: E402
from finhub.parsing.ifind import parse_basic, parse_history, synthesize_quote  # noqa: E402
from finhub.parsing.symbols import thscode  # noqa: E402
from finhub.sources.ifind import IFindSource  # noqa: E402

TZ8 = dt.timezone(dt.timedelta(hours=8))
FIXED_NOW = lambda: dt.datetime(2026, 11, 25, 12, 0, tzinfo=TZ8)  # noqa: E731


def token_payload(token: str = "tok-1") -> dict:
    return {"errorcode": 0, "errmsg": "success", "data": {"access_token": token}}


def history_payload(rows=None, *, errorcode: int = 0, errmsg: str = "success") -> dict:
    rows = rows or [
        ("2026-11-24", 10.0, 10.5, 9.9, 10.0, 1000, 10_000),
        ("2026-11-25", 11.0, 11.5, 10.8, 11.0, 2000, 22_000),
    ]
    return {
        "errorcode": errorcode,
        "errmsg": errmsg,
        "tables": [
            {
                "thscode": "600000.SH",
                "time": [row[0] for row in rows],
                "table": {
                    "open": [row[1] for row in rows],
                    "high": [row[2] for row in rows],
                    "low": [row[3] for row in rows],
                    "close": [row[4] for row in rows],
                    "volume": [row[5] for row in rows],
                    "amount": [row[6] for row in rows],
                },
            }
        ],
    }


class FakeHttp:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls: list[dict] = []

    def post_json(self, url, payload, *, headers=None):
        self.calls.append({"url": url, "payload": payload, "headers": headers or {}})
        return self.payloads.pop(0)


def make_source(payloads, *, refresh_token="rt-test", access_token="", token_file=None, names=None):
    http = FakeHttp(payloads)
    source = IFindSource(
        http,
        base_url="https://quant.test/api/v1",
        refresh_token=refresh_token,
        access_token=access_token,
        token_file=token_file,
        names=names,
        now=FIXED_NOW,
    )
    return source, http


# ---------------------------------------------------------------- 解析
def test_parse_history_converts_dates_and_skips_empty_rows():
    payload = history_payload(rows=[
        ("2026-11-23", 9.8, 10.1, 9.7, 9.9, 900, 9_000),
        ("2026-11-24", None, None, None, None, None, None),
        ("2026-11-25", 10.0, 10.6, 9.9, 10.5, 1500, 15_000),
    ])
    bars = parse_history(payload)
    assert [bar.date for bar in bars] == ["2026-11-23", "2026-11-25"]
    assert bars[-1].close == pytest.approx(10.5)
    assert bars[-1].volume == pytest.approx(1500)
    assert bars[-1].source == "ifind:eod"
    assert parse_history({"errorcode": 0, "tables": []}) == []


def test_parse_history_raises_on_errorcode():
    with pytest.raises(SourceError) as excinfo:
        parse_history({"errorcode": -100, "errmsg": "bad"})
    assert excinfo.value.detail == "errorcode=-100"


def test_parse_basic_reads_first_value_per_indicator():
    payload = {
        "errorcode": 0,
        "tables": [
            {
                "thscode": "600000.SH",
                "table": {"roe": [12.3], "eps": [1.11], "note": "x"},
            }
        ],
    }
    assert parse_basic(payload) == {"600000.SH": {"roe": 12.3, "eps": 1.11, "note": "x"}}


def test_synthesize_quote_marks_eod_and_uses_previous_close():
    bars = parse_history(history_payload())
    quote = synthesize_quote(bars, code="600000", name="浦发银行")
    assert quote is not None
    assert quote.price == pytest.approx(11.0)
    assert quote.prev_close == pytest.approx(10.0)
    assert quote.change == pytest.approx(1.0)
    assert quote.change_pct == pytest.approx(10.0)
    assert quote.source == "ifind:eod"
    assert quote.ts == "2026-11-25"
    assert quote.name == "浦发银行"
    assert synthesize_quote([], code="600000") is None


# ---------------------------------------------------------------- 凭据
def test_source_disabled_without_credentials():
    source, http = make_source([], refresh_token="")
    assert source.enabled is False
    with pytest.raises(DataUnavailableError):
        source.quote("600000")
    assert http.calls == []


def test_token_refreshed_once_then_reused():
    source, http = make_source([token_payload(), history_payload(), history_payload()])
    bars = source.bars("600000", 5)
    assert [bar.date for bar in bars] == ["2026-11-24", "2026-11-25"]

    token_call, data_call = http.calls[0], http.calls[1]
    assert token_call["url"].endswith("/get_access_token")
    assert token_call["headers"]["refresh_token"] == "rt-test"
    assert token_call["payload"] == {}
    assert data_call["url"].endswith("/cmd_history_quotation")
    assert data_call["headers"]["access_token"] == "tok-1"
    assert data_call["payload"]["functionpara"] == {"CPS": "6"}
    assert data_call["payload"]["codes"] == "600000.SH"
    assert data_call["payload"]["startdate"] < data_call["payload"]["enddate"]

    source.bars("600000", 5)
    assert len(http.calls) == 3  # 第二次不再换取 token
    assert http.calls[2]["headers"]["access_token"] == "tok-1"


def test_token_file_cache_is_used_without_refresh_call(tmp_path):
    cache = tmp_path / "ifind_access_token.json"
    cache.write_text(
        json.dumps({"access_token": "tok-cached", "expires_at": FIXED_NOW().timestamp() + 86_400}),
        encoding="utf-8",
    )
    source, http = make_source([history_payload()], token_file=cache)
    source.bars("600000", 5)
    assert len(http.calls) == 1
    assert http.calls[0]["headers"]["access_token"] == "tok-cached"


def test_expired_token_cache_triggers_refresh(tmp_path):
    cache = tmp_path / "ifind_access_token.json"
    cache.write_text(
        json.dumps({"access_token": "tok-stale", "expires_at": 1.0}),
        encoding="utf-8",
    )
    source, http = make_source([token_payload("tok-new"), history_payload()], token_file=cache)
    source.bars("600000", 5)
    assert http.calls[0]["url"].endswith("/get_access_token")
    assert http.calls[1]["headers"]["access_token"] == "tok-new"
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["access_token"] == "tok-new"
    assert "refresh_token" not in saved


def test_token_error_triggers_refresh_and_retries_data_call():
    source, http = make_source([
        token_payload("tok-1"),
        {"errorcode": -1300, "errmsg": "token expired", "tables": []},
        token_payload("tok-2"),
        history_payload(),
    ])
    bars = source.bars("600000", 5)
    assert len(bars) == 2
    assert len(http.calls) == 4
    assert http.calls[0]["url"].endswith("/get_access_token")
    assert http.calls[1]["headers"]["access_token"] == "tok-1"
    assert http.calls[2]["url"].endswith("/get_access_token")
    assert http.calls[3]["headers"]["access_token"] == "tok-2"


def test_token_error_after_refresh_raises_and_hides_token():
    source, http = make_source([
        token_payload("tok-1"),
        {"errorcode": -1300, "errmsg": "expired", "tables": []},
        token_payload("tok-secret"),
        {"errorcode": -1300, "errmsg": "still expired", "tables": []},
    ])
    with pytest.raises(SourceError) as excinfo:
        source.bars("600000", 5)
    assert "tok-secret" not in str(excinfo.value.message)
    assert "tok-secret" not in str(excinfo.value.detail or "")
    assert "刷新后仍被拒绝" in excinfo.value.message


def test_token_error_without_refresh_token_raises_clear_error():
    source, http = make_source(
        [{"errorcode": -1300, "errmsg": "expired", "tables": []}],
        refresh_token="",
        access_token="tok-preset",
    )
    with pytest.raises(SourceError) as excinfo:
        source.bars("600000", 5)
    assert "refresh_token" in excinfo.value.message
    assert len(http.calls) == 1


def test_token_request_failure_does_not_leak_refresh_token():
    source, http = make_source([{"errorcode": -1, "errmsg": "bad refresh"}])
    with pytest.raises(SourceError) as excinfo:
        source.bars("600000", 5)
    assert "rt-test" not in str(excinfo.value.message)
    assert "rt-test" not in str(excinfo.value.detail or "")


def test_non_token_error_is_not_retried():
    source, http = make_source(
        [{"errorcode": -100, "errmsg": "invalid indicator"}],
        access_token="tok-preset",
    )
    with pytest.raises(SourceError) as excinfo:
        source.bars("600000", 5)
    assert "errorcode=-100" in excinfo.value.detail
    assert len(http.calls) == 1


# ---------------------------------------------------------------- 行情
def test_bars_rejects_non_qfq_without_request():
    source, http = make_source([])
    with pytest.raises(ValidationError):
        source.bars("600000", 30, adjust="hfq")
    assert http.calls == []


def test_bars_rejects_us_etf():
    source, http = make_source([])
    with pytest.raises(DataUnavailableError):
        source.bars("AAPL", 30, asset="us_etf")
    assert http.calls == []


def test_bars_slices_to_requested_days():
    rows = [
        ("2026-11-20", 9.0, 9.5, 8.9, 9.2, 100, 1_000),
        ("2026-11-23", 9.2, 9.8, 9.1, 9.5, 110, 1_100),
        ("2026-11-24", 9.5, 10.0, 9.4, 9.9, 120, 1_200),
        ("2026-11-25", 9.9, 10.2, 9.8, 10.1, 130, 1_300),
    ]
    source, http = make_source([history_payload(rows)], access_token="tok-preset")
    bars = source.bars("600000", 2)
    assert [bar.date for bar in bars] == ["2026-11-24", "2026-11-25"]


def test_quote_composes_eod_from_recent_bars_and_local_name():
    source, http = make_source(
        [history_payload()],
        access_token="tok-preset",
        names={"600000": "浦发银行"},
    )
    quote = source.quote("600000")
    assert quote is not None
    assert quote.code == "600000"
    assert quote.name == "浦发银行"
    assert quote.source == "ifind:eod"
    assert quote.price == pytest.approx(11.0)
    assert http.calls[0]["payload"]["codes"] == thscode("600000", "SH")


def test_quote_returns_none_when_history_empty():
    empty = {"errorcode": 0, "errmsg": "success", "tables": []}
    source, _http = make_source([empty], access_token="tok-preset")
    assert source.quote("600000") is None


def test_quotes_composes_each_code():
    source, http = make_source(
        [history_payload(), history_payload()],
        access_token="tok-preset",
    )
    quotes = source.quotes(["600000", "000001"])
    assert [quote.code for quote in quotes] == ["600000", "000001"]
    assert all(quote.source == "ifind:eod" for quote in quotes)
    assert len(http.calls) == 2


def test_universe_is_empty():
    source, http = make_source([])
    assert source.universe("stock") == []
    assert http.calls == []


def test_fundamentals_builds_indipara_payload():
    payload = {
        "errorcode": 0,
        "tables": [
            {"thscode": "600000.SH", "table": {"roe": [12.3]}},
            {"thscode": "000001.SZ", "table": {"roe": [10.1]}},
        ],
    }
    source, http = make_source([payload], access_token="tok-preset")
    result = source.fundamentals(["600000", "000001"], ["roe"], "2026-09-30")
    assert result == {"600000.SH": {"roe": 12.3}, "000001.SZ": {"roe": 10.1}}
    call = http.calls[0]
    assert call["url"].endswith("/basic_data_service")
    assert call["payload"]["codes"] == "600000.SH,000001.SZ"
    assert call["payload"]["indipara"] == [{"indicator": "roe", "indiparams": ["2026-09-30"]}]
