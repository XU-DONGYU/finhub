"""HttpClient / CircuitBreaker 离线单测：重试、退避、限速、熔断、脱敏。

不访问真实网络：所有响应来自 FakeSession。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from finhub.errors import SourceError, SourceRateLimited  # noqa: E402
from finhub.sources.http import (  # noqa: E402
    CircuitBreaker,
    HttpClient,
    RetryPolicy,
    backoff_delay,
    redact_text,
    redact_url,
)


class FakeResponse:
    def __init__(self, status_code: int = 200, *, text: str = "", payload=None, headers=None):
        self.status_code = status_code
        self.text = text
        self._payload = payload
        self.headers = headers or {}
        self.encoding = None

    def json(self):
        if self._payload is None:
            raise ValueError("no json body")
        return self._payload


class FakeSession:
    """按顺序吐出预置响应或异常，并记录调用。"""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.headers: dict = {}

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError("FakeSession 响应已用尽")
        item = self.responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True


class FakeClock:
    def __init__(self, start: float = 100.0):
        self.now = start

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(autouse=True)
def stop_random_jitter(monkeypatch):
    # 让退避延迟可预期：抖动固定为 1.0 倍。
    monkeypatch.setattr("finhub.sources.http.random.uniform", lambda low, high: high)


def test_get_text_retries_on_500_then_succeeds():
    session = FakeSession([FakeResponse(500), FakeResponse(200, text="payload")])
    sleeps = []
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=3, base_delay=0.4, max_delay=2.0),
        sleep=sleeps.append,
    )
    assert client.get_text("https://example.test/q") == "payload"
    assert len(session.calls) == 2
    assert sleeps == [0.4]


def test_retry_exhausted_raises_source_error():
    session = FakeSession([FakeResponse(503), FakeResponse(503), FakeResponse(503)])
    sleeps = []
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=3, base_delay=0.4, max_delay=2.0),
        sleep=sleeps.append,
    )
    with pytest.raises(SourceError) as excinfo:
        client.get_text("https://example.test/q")
    assert "503" in excinfo.value.message
    assert len(session.calls) == 3
    assert sleeps == [0.4, 0.8]


def test_timeout_retries_then_raises_source_error():
    session = FakeSession([requests.Timeout("slow"), requests.Timeout("slow"), requests.Timeout("slow")])
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=3, base_delay=0.01, max_delay=0.02),
        sleep=lambda _s: None,
    )
    with pytest.raises(SourceError) as excinfo:
        client.get_json("https://example.test/q")
    assert "超时" in excinfo.value.message
    assert len(session.calls) == 3


def test_4xx_is_not_retried():
    session = FakeSession([FakeResponse(400, text="bad")])
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=60.0)
    client = HttpClient(session=session, breaker=breaker)
    with pytest.raises(SourceError):
        client.get_text("https://example.test/q")
    assert len(session.calls) == 1
    assert breaker.is_open is False  # 参数错误不算上游故障


def test_429_exhausted_raises_rate_limited():
    session = FakeSession([FakeResponse(429), FakeResponse(429)])
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=2, base_delay=0.01, max_delay=0.02),
        sleep=lambda _s: None,
    )
    with pytest.raises(SourceRateLimited):
        client.get_text("https://example.test/q")
    assert len(session.calls) == 2


def test_429_honours_retry_after_header():
    session = FakeSession([FakeResponse(429, headers={"Retry-After": "2"}), FakeResponse(200, text="ok")])
    sleeps = []
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=2, base_delay=0.01, max_delay=8.0),
        sleep=sleeps.append,
    )
    assert client.get_text("https://example.test/q") == "ok"
    assert sleeps == [2.0]


def test_backoff_delay_is_exponential_and_capped():
    policy = RetryPolicy(attempts=5, base_delay=0.5, max_delay=4.0)
    delays = [backoff_delay(attempt, policy) for attempt in range(1, 7)]
    assert delays == [0.5, 1.0, 2.0, 4.0, 4.0, 4.0]


def test_min_interval_throttles_between_requests():
    clock = FakeClock()
    session = FakeSession([FakeResponse(200, text="a"), FakeResponse(200, text="b")])
    client = HttpClient(session=session, min_interval=0.2, clock=clock, sleep=clock.sleep)
    assert client.get_text("https://example.test/q") == "a"
    assert client.get_text("https://example.test/q") == "b"
    assert clock.now == pytest.approx(100.2)


def test_post_json_forwards_payload_and_headers():
    session = FakeSession([FakeResponse(200, payload={"ok": True})])
    client = HttpClient(session=session)
    result = client.post_json(
        "https://example.test/api", {"codes": "600000.SH"}, headers={"X-api-key": "k"}
    )
    assert result == {"ok": True}
    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["json"] == {"codes": "600000.SH"}
    assert call["headers"]["X-api-key"] == "k"


def test_invalid_json_raises_source_error():
    session = FakeSession([FakeResponse(200, text="<html>")])
    client = HttpClient(session=session)
    with pytest.raises(SourceError):
        client.get_json("https://example.test/api")


def test_circuit_breaker_opens_and_recovers_half_open():
    clock = FakeClock(start=0.0)
    breaker = CircuitBreaker(failure_threshold=2, cooldown_seconds=10.0, _clock=clock)
    assert breaker.allow() is True
    breaker.failure()
    assert breaker.is_open is False
    breaker.failure()
    assert breaker.is_open is True
    assert breaker.allow() is False

    clock.now = 11.0
    assert breaker.allow() is True  # 半开探测
    breaker.failure()               # 探测失败，立即重新打开
    assert breaker.allow() is False

    clock.now = 22.0
    assert breaker.allow() is True
    breaker.success()
    assert breaker.is_open is False
    assert breaker.allow() is True


def test_open_circuit_blocks_requests_without_calling_session():
    clock = FakeClock(start=0.0)
    breaker = CircuitBreaker(failure_threshold=1, cooldown_seconds=60.0, _clock=clock)
    session = FakeSession([FakeResponse(500)])
    client = HttpClient(
        session=session,
        breaker=breaker,
        retry=RetryPolicy(attempts=1, base_delay=0.01),
        sleep=lambda _s: None,
    )
    with pytest.raises(SourceError):
        client.get_text("https://example.test/q")
    with pytest.raises(SourceError) as excinfo:
        client.get_text("https://example.test/q")
    assert "熔断" in excinfo.value.message
    assert len(session.calls) == 1


def test_redact_url_and_text_hide_credentials():
    url = "https://api.test/v1?api_key=SECRET123&symbol=600000&access_token=tok-abc"
    redacted = redact_url(url)
    assert "SECRET123" not in redacted
    assert "tok-abc" not in redacted
    assert "api_key=***" in redacted
    assert "symbol=600000" in redacted
    assert "refresh_token=SECRET" not in redact_text("boom refresh_token=SECRET123 end")
    assert redact_text("api_key=SECRET123&x=1") == "api_key=***&x=1"


def test_logs_never_contain_secret(caplog):
    caplog.set_level(logging.DEBUG, logger="finhub.sources.http")
    session = FakeSession([FakeResponse(500), FakeResponse(200, text="ok")])
    client = HttpClient(
        session=session,
        retry=RetryPolicy(attempts=2, base_delay=0.01, max_delay=0.02),
        sleep=lambda _s: None,
    )
    client.get_text("https://example.test/q?api_key=SECRET123&symbol=sh600000")
    assert "SECRET123" not in caplog.text
    assert "api_key=***" in caplog.text
