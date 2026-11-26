"""SourceRegistry 降级/熔断/状态上报与 build_registry 的离线单测。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.config import Settings  # noqa: E402
from finhub.errors import DataUnavailableError, SourceError, ValidationError  # noqa: E402
from finhub.sources.base import Bar, Quote  # noqa: E402
from finhub.sources.http import CircuitBreaker  # noqa: E402
from finhub.sources.registry import SourceRegistry, build_registry  # noqa: E402


def make_quote(code: str = "600000", *, ts: str = "2026-11-25 15:00:00", source_id: str = "stub") -> Quote:
    return Quote(code=code, name="测试", price=10.0, ts=ts, source=source_id)


def make_bar(date: str = "2026-11-25") -> Bar:
    return Bar(date=date, open=10.0, high=10.5, low=9.9, close=10.2, volume=1000, source="stub")


class StubSource:
    kind = "market"

    def __init__(
        self,
        source_id: str,
        *,
        quote_result=None,
        quote_fn=None,
        bars_result=None,
        bars_fn=None,
        universe_result=None,
        dragon_result=None,
        capabilities=frozenset({"quote", "bars"}),
    ):
        self.id = source_id
        self.display_name = f"stub-{source_id}"
        self.capabilities = capabilities
        self._quote_result = quote_result
        self._quote_fn = quote_fn
        self._bars_result = bars_result
        self._bars_fn = bars_fn
        self._universe_result = universe_result
        self._dragon_result = dragon_result
        self.calls: list[tuple] = []

    def _resolve(self, fn, fallback):
        return fn() if callable(fn) and not isinstance(fn, type) else fallback

    def quote(self, code: str, asset: str = "stock") -> Quote | None:
        self.calls.append(("quote", code, asset))
        if self._quote_fn is not None:
            return self._quote_fn(code, asset)
        return self._quote_result

    def quotes(self, codes, asset: str = "stock"):
        self.calls.append(("quotes", tuple(codes), asset))
        return [self._quote_result] if self._quote_result is not None else []

    def bars(self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq"):
        self.calls.append(("bars", code, days, asset, adjust))
        if self._bars_fn is not None:
            return self._bars_fn(code, days)
        return self._bars_result

    def universe(self, asset: str):
        self.calls.append(("universe", asset))
        return self._universe_result

    def dragon_tiger(self, trade_date, board_type):
        self.calls.append(("dragon_tiger", trade_date, board_type))
        return self._dragon_result


def raising(exc: Exception):
    def _raise(*_args, **_kwargs):
        raise exc
    return _raise


def test_failover_on_source_error_in_configured_order():
    first = StubSource("a", quote_fn=raising(SourceError("上游 502")))
    second = StubSource("b", quote_result=make_quote(source_id="b"))
    registry = SourceRegistry(
        {"a": first, "b": second}, order={"quote": ("a", "b"), "bars": ("a", "b")}
    )
    quote = registry.quote("600000")
    assert quote.source == "b"
    assert [call[0] for call in first.calls] == ["quote"]
    assert [call[0] for call in second.calls] == ["quote"]


def test_failover_on_timeout_and_data_unavailable():
    first = StubSource("a", quote_fn=raising(TimeoutError("slow")))
    second = StubSource("b", quote_fn=raising(DataUnavailableError("no data")))
    third = StubSource("c", quote_result=make_quote(source_id="c"))
    registry = SourceRegistry(
        {"a": first, "b": second, "c": third},
        order={"quote": ("a", "b", "c")},
    )
    assert registry.quote("600000").source == "c"


def test_parameter_error_does_not_switch_source():
    first = StubSource("a", quote_fn=raising(ValidationError("代码格式错误")))
    second = StubSource("b", quote_result=make_quote(source_id="b"))
    registry = SourceRegistry({"a": first, "b": second}, order={"quote": ("a", "b")})
    with pytest.raises(ValidationError):
        registry.quote("bad")
    assert second.calls == []


def test_all_sources_fail_raises_data_unavailable():
    first = StubSource("a", quote_fn=raising(SourceError("502")))
    second = StubSource("b", quote_fn=raising(SourceError("503")))
    registry = SourceRegistry({"a": first, "b": second}, order={"quote": ("a", "b")})
    with pytest.raises(DataUnavailableError) as excinfo:
        registry.quote("600000")
    assert "a" in (excinfo.value.detail or "") and "b" in (excinfo.value.detail or "")


def test_empty_bars_fails_over_then_succeeds():
    first = StubSource("a", bars_result=[])
    second = StubSource("b", bars_result=[make_bar("2026-11-24"), make_bar("2026-11-25")])
    registry = SourceRegistry({"a": first, "b": second}, order={"bars": ("a", "b")})
    bars = registry.bars("600000", 2)
    assert [bar.date for bar in bars] == ["2026-11-24", "2026-11-25"]
    assert [call[0] for call in first.calls] == ["bars"]
    assert [call[0] for call in second.calls] == ["bars"]


def test_empty_results_from_all_sources_raise():
    first = StubSource("a", bars_result=[])
    second = StubSource("b", bars_result=[])
    registry = SourceRegistry({"a": first, "b": second}, order={"bars": ("a", "b")})
    with pytest.raises(DataUnavailableError):
        registry.bars("600000", 2)


def test_states_report_latency_data_date_and_errors():
    good = StubSource("good", quote_result=make_quote(ts="2026-11-25 15:00:00"))
    bad = StubSource("bad", quote_fn=raising(SourceError("boom")))
    registry = SourceRegistry({"good": good, "bad": bad}, order={"quote": ("bad", "good")})
    registry.quote("600000")
    states = {row["id"]: row for row in registry.states()}
    assert states["good"]["data_date"] == "2026-11-25"
    assert states["good"]["last_ok_at"]
    assert states["good"]["last_attempt_at"]
    assert isinstance(states["good"]["latency_ms"], int)
    assert states["good"]["error"] is None
    assert states["good"]["stale"] is False
    assert states["bad"]["error"] and "SourceError" in states["bad"]["error"]
    assert states["bad"]["data_date"] is None
    assert states["bad"]["stale"] is True
    assert states["good"]["name"] == "stub-good"
    assert states["good"]["kind"] == "market"


def test_status_sink_receives_states():
    seen = []
    good = StubSource("good", quote_result=make_quote())
    registry = SourceRegistry(
        {"good": good},
        order={"quote": ("good",)},
        status_sink=seen.append,
    )
    registry.quote("600000")
    assert seen
    assert seen[-1].source_id == "good"
    assert seen[-1].data_date == "2026-11-25"


def test_circuit_breaker_opens_and_skips_failing_source():
    clock = type("Clock", (), {"now": 0.0})()
    first = StubSource("a", quote_fn=raising(SourceError("502")))
    second = StubSource("b", quote_result=make_quote(source_id="b"))
    registry = SourceRegistry(
        {"a": first, "b": second},
        order={"quote": ("a", "b")},
        breaker_factory=lambda: CircuitBreaker(
            failure_threshold=1, cooldown_seconds=3600.0, _clock=lambda: clock.now
        ),
    )
    assert registry.quote("600000").source == "b"
    assert registry.quote("600000").source == "b"
    assert len(first.calls) == 1  # 第二次被熔断跳过
    states = {row["id"]: row for row in registry.states()}
    assert states["a"]["error"] == "circuit_open"


def test_source_without_capability_is_skipped():
    no_quote = StubSource("a", capabilities=frozenset({"bars"}), bars_result=[make_bar()])
    good = StubSource("b", quote_result=make_quote(source_id="b"))
    registry = SourceRegistry({"a": no_quote, "b": good}, order={"quote": ("a", "b")})
    assert registry.quote("600000").source == "b"
    assert no_quote.calls == []


def test_quotes_and_dragon_tiger_use_their_orders():
    quote_source = StubSource("q", quote_result=make_quote(ts="2026-11-25 10:00:00"))
    track = StubSource(
        "t",
        capabilities=frozenset({"dragon_tiger"}),
        dragon_result={"trade_date": "2026-07-01", "items": [{"ticker": "002407"}]},
    )
    registry = SourceRegistry(
        {"q": quote_source, "t": track},
        order={"quote": ("q",), "dragon_tiger": ("q", "t")},
    )
    quotes = registry.quotes(["600000", "000001"])
    assert [quote.code for quote in quotes] == ["600000"]
    result = registry.dragon_tiger("2026-07-01", "org")
    assert result["trade_date"] == "2026-07-01"
    assert track.calls == [("dragon_tiger", "2026-07-01", "org")]
    states = {row["id"]: row for row in registry.states()}
    assert states["t"]["data_date"] == "2026-07-01"


def test_dragon_tiger_without_capable_source_raises():
    only_quotes = StubSource("q", quote_result=make_quote())
    registry = SourceRegistry({"q": only_quotes}, order={"dragon_tiger": ("q",)})
    with pytest.raises(DataUnavailableError):
        registry.dragon_tiger(None, "all")


def test_source_missing_batch_method_is_skipped_for_quotes():
    class QuoteOnlySource:
        kind = "market"
        display_name = "quote-only"
        capabilities = frozenset({"quote"})

        def __init__(self):
            self.calls = []

        def quote(self, code, asset="stock"):
            self.calls.append(code)
            return make_quote(source_id="quote-only")

    quote_only = QuoteOnlySource()
    good = StubSource("b", quote_result=make_quote(source_id="b"))
    registry = SourceRegistry(
        {"a": quote_only, "b": good},
        order={"quote": ("a", "b")},
    )
    quotes = registry.quotes(["600000"])
    assert [quote.source for quote in quotes] == ["b"]
    assert quote_only.calls == []


def test_empty_configured_order_disables_capability():
    source = StubSource("a", quote_result=make_quote())
    registry = SourceRegistry({"a": source}, order={"quote": ()})
    with pytest.raises(DataUnavailableError):
        registry.quote("600000")
    assert source.calls == []


# ---------------------------------------------------------------- build_registry
def test_build_registry_skips_sources_without_credentials(tmp_path):
    settings = Settings(data_dir=tmp_path, fuyao_api_key="", ifind_refresh_token="")
    registry = build_registry(settings, http=object())
    assert set(registry.sources) == {"tencent"}
    assert [row["id"] for row in registry.states()] == ["tencent"]


def test_build_registry_includes_configured_sources(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        fuyao_api_key="test-key",
        ifind_refresh_token="rt-test",
    )
    registry = build_registry(settings, http=object())
    assert set(registry.sources) == {"tencent", "fuyao", "ifind"}
    assert registry.orders["quote"] == ("tencent", "fuyao", "ifind")
    assert registry.orders["universe"] == ("fuyao", "ifind")


def test_build_registry_honours_custom_order(tmp_path):
    settings = Settings(
        data_dir=tmp_path,
        fuyao_api_key="test-key",
        quote_sources=("fuyao", "tencent"),
        bar_sources=("fuyao",),
        universe_sources=("fuyao",),
    )
    registry = build_registry(settings, http=object())
    assert registry.orders["quote"] == ("fuyao", "tencent")
    assert registry.orders["bars"] == ("fuyao",)
    assert registry.orders["dragon_tiger"] == ("fuyao", "ifind")
