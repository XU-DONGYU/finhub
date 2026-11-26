"""东方财富 5 分钟 K 线离线单测（requests.get 全部 monkeypatch，不访问网络）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.errors import ValidationError  # noqa: E402
from finhub.sources import intraday  # noqa: E402
from finhub.sources.intraday import (  # noqa: E402
    EastmoneyIntradayProvider,
    IntradayRepository,
    SQLiteIntradayCache,
)


class FakeResponse:
    """最小 requests.Response 替身：只实现 provider 用到的两个方法。"""

    def __init__(self, payload=None, *, error: Exception | None = None) -> None:
        self._payload = payload
        self._error = error

    def raise_for_status(self) -> None:
        if self._error is not None:
            raise self._error

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeGet:
    """记录请求参数并按顺序返回预置响应。"""

    def __init__(self, responses: list[FakeResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, url, *, params=None, headers=None, timeout=None):
        self.calls.append(
            {"url": url, "params": params, "headers": headers, "timeout": timeout}
        )
        return self.responses.pop(0)


def patch_requests_get(monkeypatch, fake: FakeGet) -> FakeGet:
    monkeypatch.setattr("finhub.sources.intraday.requests.get", fake)
    return fake


def eastmoney_payload(rows, *, data=None) -> dict:
    if data is None:
        data = {"code": "600519", "market": 1, "name": "贵州茅台", "klines": rows}
    return {"rc": 0, "rt": 17, "svr": 1, "data": data}


_ROWS = [
    "2026-11-24 14:55,1500.00,1502.00,1503.50,1499.10,800,120000000.00,0.29",
    "2026-11-25 09:35,1520.00,1521.50,1522.80,1518.20,1234,187654321.00,0.30",
    "2026-11-25 09:40,1521.50,1519.00,1523.00,1517.50,900,137000000.00,0.36",
]


def test_get_bars_maps_klines_open_close_high_low_order(monkeypatch):
    fake = patch_requests_get(monkeypatch, FakeGet([FakeResponse(eastmoney_payload(_ROWS))]))
    bars = EastmoneyIntradayProvider().get_bars(
        "600519", "5", "2026-11-01", "2026-11-30"
    )
    assert len(bars) == 3
    bar = bars[1]
    assert set(bar) == {
        "timestamp", "trading_day", "open", "high", "low", "close", "volume", "amount",
    }
    assert bar["timestamp"] == "2026-11-25 09:35:00"
    assert bar["trading_day"] == "2026-11-25"
    # 东财行格式是 时间,开,收,高,低,...；若误按 OHLC 解析，high/low 会错位。
    assert bar["open"] == pytest.approx(1520.00)
    assert bar["close"] == pytest.approx(1521.50)
    assert bar["high"] == pytest.approx(1522.80)
    assert bar["low"] == pytest.approx(1518.20)
    assert bar["close"] < bar["high"]
    assert bar["low"] < bar["open"] < bar["high"]
    assert bar["volume"] == pytest.approx(1234.0)
    assert bar["amount"] == pytest.approx(187654321.00)
    for key in ("open", "high", "low", "close", "volume", "amount"):
        assert isinstance(bar[key], float)
    assert fake.calls[0]["url"] == intraday.EASTMONEY_KLINE


def test_get_bars_builds_eastmoney_request(monkeypatch):
    fake = patch_requests_get(monkeypatch, FakeGet([FakeResponse(eastmoney_payload(_ROWS))]))
    EastmoneyIntradayProvider().get_bars("sh600519", "5", "2026-11-01", "2026-11-30")
    call = fake.calls[0]
    params = call["params"]
    assert params == {
        "secid": "1.600519",
        "fields1": "f1,f2,f3",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58",
        "klt": 5,
        "fqt": 1,
        "end": "20500101",
        "lmt": 5000,
    }
    assert call["headers"]["Referer"] == "https://quote.eastmoney.com/"
    assert "Mozilla" in call["headers"]["User-Agent"]
    assert call["timeout"] == 12


def test_get_bars_filters_by_trading_day(monkeypatch):
    payload = eastmoney_payload(_ROWS)
    patch_requests_get(
        monkeypatch,
        FakeGet([FakeResponse(payload), FakeResponse(payload), FakeResponse(payload)]),
    )
    provider = EastmoneyIntradayProvider()
    one_day = provider.get_bars("600519", "5", "2026-11-25", "2026-11-25")
    assert [bar["trading_day"] for bar in one_day] == ["2026-11-25", "2026-11-25"]
    assert [bar["timestamp"] for bar in one_day] == [
        "2026-11-25 09:35:00", "2026-11-25 09:40:00",
    ]
    empty = provider.get_bars("600519", "5", "2026-11-26", "2026-11-30")
    assert empty == []
    # 区间两端都包含
    boundary = provider.get_bars("600519", "5", "2026-11-24", "2026-11-25")
    assert [bar["trading_day"] for bar in boundary] == [
        "2026-11-24", "2026-11-25", "2026-11-25",
    ]


@pytest.mark.parametrize(
    "payload",
    [
        {"rc": 0, "data": None},
        {"rc": 0, "data": {"klines": []}},
        {"rc": 0, "data": {"klines": None}},
        {"rc": 0, "data": {"klines": "oops"}},
        {"rc": 0, "data": {"klines": 123}},
        {"rc": 0, "data": {}},
        {"rc": 102, "data": None},
        {},
        [],
    ],
)
def test_get_bars_returns_empty_for_empty_or_null_data(monkeypatch, payload):
    patch_requests_get(monkeypatch, FakeGet([FakeResponse(payload)]))
    assert EastmoneyIntradayProvider().get_bars(
        "600519", "5", "2026-11-01", "2026-11-30"
    ) == []


def test_get_bars_skips_malformed_klines(monkeypatch):
    rows = [
        "",
        "not-a-row",
        "2026-11-25 09:35,1,2",
        None,
        "2026-11-25 09:45,1522.00,1520.00,1524.00,1519.00,700,100000000.00,0.30",
    ]
    patch_requests_get(monkeypatch, FakeGet([FakeResponse(eastmoney_payload(rows))]))
    bars = EastmoneyIntradayProvider().get_bars(
        "600519", "5", "2026-11-01", "2026-11-30"
    )
    assert len(bars) == 1
    assert bars[0]["timestamp"] == "2026-11-25 09:45:00"


def test_get_bars_raises_on_http_error(monkeypatch):
    import requests

    patch_requests_get(
        monkeypatch, FakeGet([FakeResponse(error=requests.HTTPError("502"))])
    )
    with pytest.raises(requests.HTTPError):
        EastmoneyIntradayProvider().get_bars("600519", "5", "2026-11-01", "2026-11-30")


def test_get_bars_raises_on_invalid_json(monkeypatch):
    patch_requests_get(monkeypatch, FakeGet([FakeResponse(ValueError("bad json"))]))
    with pytest.raises(ValueError):
        EastmoneyIntradayProvider().get_bars("600519", "5", "2026-11-01", "2026-11-30")


@pytest.mark.parametrize(
    ("code", "secid"),
    [
        ("600519", "1.600519"),
        ("sh600519", "1.600519"),
        ("600519.SH", "1.600519"),
        ("sh.600519", "1.600519"),  # IntradayRepository 传入的归一化形式
        ("000001", "0.000001"),
        ("sz000001", "0.000001"),
        ("000001.SZ", "0.000001"),
    ],
)
def test_get_bars_normalizes_code_to_secid(monkeypatch, code, secid):
    fake = patch_requests_get(monkeypatch, FakeGet([FakeResponse(eastmoney_payload([]))]))
    assert EastmoneyIntradayProvider().get_bars(
        code, "5", "2026-11-01", "2026-11-30"
    ) == []
    assert fake.calls[0]["params"]["secid"] == secid


def test_get_bars_rejects_invalid_code_before_request(monkeypatch):
    fake = patch_requests_get(monkeypatch, FakeGet([]))
    with pytest.raises(ValidationError):
        EastmoneyIntradayProvider().get_bars("ABC", "5", "2026-11-01", "2026-11-30")
    assert fake.calls == []


def test_get_bars_ignores_other_frequencies(monkeypatch):
    fake = patch_requests_get(monkeypatch, FakeGet([]))
    assert EastmoneyIntradayProvider().get_bars(
        "600519", "d", "2026-11-01", "2026-11-30"
    ) == []
    assert fake.calls == []


@pytest.fixture()
def repo_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings

    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_repository_default_chain_puts_eastmoney_before_tencent(repo_settings):
    repo = IntradayRepository(
        cache=SQLiteIntradayCache(repo_settings / "intraday.sqlite3")
    )
    assert [type(provider).__name__ for provider in repo.providers] == [
        "BaoStockProvider",
        "EastmoneyIntradayProvider",
        "TencentIntradayProvider",
    ]


def test_repository_chain_without_baostock_keeps_eastmoney_first(
    repo_settings, monkeypatch
):
    monkeypatch.setenv("FINHUB_BAOSTOCK_ENABLED", "0")
    repo = IntradayRepository(
        cache=SQLiteIntradayCache(repo_settings / "intraday.sqlite3")
    )
    assert [type(provider).__name__ for provider in repo.providers] == [
        "EastmoneyIntradayProvider",
        "TencentIntradayProvider",
    ]
