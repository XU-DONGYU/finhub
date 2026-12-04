"""客户端 429/5xx 退避工具（finhub/utils/retry.py）的单元测试。"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
import requests

from finhub.utils.retry import (
    JITTER_MAX,
    MAX_ATTEMPTS,
    MAX_DELAY,
    backoff_delay,
    is_retryable_status,
    parse_retry_after,
    post_with_backoff,
)


class _Response:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


class _RecordingSession:
    """按顺序返回预设响应，并记录每次调用参数。"""

    def __init__(self, responses: list[_Response]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []

    def post(self, url: str, **kwargs) -> _Response:
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


class _TimeoutSession:
    def __init__(self) -> None:
        self.calls = 0

    def post(self, url: str, **kwargs):
        self.calls += 1
        raise requests.Timeout("simulated timeout")


def _post(session, *, sleeps: list[float] | None = None, **kwargs):
    kwargs.setdefault("jitter", lambda: 0.0)
    return post_with_backoff(
        "http://127.0.0.1:8200/api/v1/backtest5m/run",
        {"code": "600000"},
        session=session,
        sleep=(sleeps.append if sleeps is not None else (lambda _delay: None)),
        **kwargs,
    )


@pytest.mark.parametrize(
    ("status", "expected_calls", "expected_status"),
    [
        (429, 2, 200),
        (500, 2, 200),
        (502, 2, 200),
        (503, 2, 200),
        (504, 2, 200),
        (400, 1, 400),
        (403, 1, 403),
        (404, 1, 404),
        (409, 1, 409),
        (200, 1, 200),
    ],
)
def test_retry_matrix(status, expected_calls, expected_status):
    session = _RecordingSession([_Response(status), _Response(200)])

    response = _post(session)

    assert response.status_code == expected_status
    assert len(session.calls) == expected_calls


def test_backoff_sequence_is_exponential_capped_and_jittered():
    # attempt 从 1 开始：1s → 2s → 4s → 8s → 16s → 30s（32s 被封顶）。
    assert [backoff_delay(i, jitter=0.0) for i in range(1, 8)] == [
        1.0,
        2.0,
        4.0,
        8.0,
        16.0,
        MAX_DELAY,
        MAX_DELAY,
    ]
    # 抖动必须落在 [0, 0.5]，且不会突破单次上限后的额外抖动。
    for _ in range(50):
        delay = backoff_delay(1)
        assert 1.0 <= delay <= 1.0 + JITTER_MAX


def test_retry_after_is_capped_and_jittered():
    session = _RecordingSession(
        [_Response(429, {"Retry-After": "5"}), _Response(200)]
    )
    sleeps: list[float] = []

    response = post_with_backoff(
        "http://example.test/ensure",
        {"code": "600000"},
        session=session,
        sleep=sleeps.append,
        jitter=lambda: 0.25,
    )

    assert response.status_code == 200
    assert sleeps == [5.25]

    capped = _RecordingSession(
        [_Response(429, {"Retry-After": "120"}), _Response(200)]
    )
    sleeps.clear()
    post_with_backoff(
        "http://example.test/ensure",
        {"code": "600000"},
        session=capped,
        sleep=sleeps.append,
        jitter=lambda: 0.5,
    )
    assert sleeps == [MAX_DELAY + 0.5]


def test_429_without_retry_after_uses_exponential_backoff():
    """429 没有 Retry-After 时与 5xx 一样按 1/2/4/8s 退避，并叠加 0~0.5s 抖动。"""
    session = _RecordingSession([_Response(429) for _ in range(MAX_ATTEMPTS)])
    sleeps: list[float] = []

    # 注入固定 0.25s 抖动，既锁定指数底数，又验证抖动确实叠加在每次退避上。
    response = _post(session, sleeps=sleeps, jitter=lambda: 0.25)

    assert response.status_code == 429
    assert len(session.calls) == MAX_ATTEMPTS
    assert sleeps == [1.25, 2.25, 4.25, 8.25]
    for base, delay in zip([1.0, 2.0, 4.0, 8.0], sleeps):
        assert base <= delay <= base + JITTER_MAX


def test_max_five_attempts_even_if_caller_asks_more():
    session = _RecordingSession([_Response(503) for _ in range(8)])
    sleeps: list[float] = []

    response = post_with_backoff(
        "http://example.test/run",
        {"code": "600000"},
        attempts=50,
        session=session,
        sleep=sleeps.append,
        jitter=lambda: 0.0,
    )

    assert response.status_code == 503
    assert len(session.calls) == MAX_ATTEMPTS
    assert sleeps == [1.0, 2.0, 4.0, 8.0]


def test_timeouts_are_retried_and_last_one_is_raised():
    session = _TimeoutSession()
    sleeps: list[float] = []

    with pytest.raises(requests.Timeout):
        post_with_backoff(
            "http://example.test/run",
            {"code": "600000"},
            attempts=3,
            session=session,
            sleep=sleeps.append,
            jitter=lambda: 0.0,
        )

    assert session.calls == 3
    assert sleeps == [1.0, 2.0]


def test_non_timeout_request_exception_is_not_retried():
    class _BrokenSession:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, url: str, **kwargs):
            self.calls += 1
            raise requests.RequestException("bad url")

    session = _BrokenSession()
    with pytest.raises(requests.RequestException):
        _post(session)
    assert session.calls == 1


def test_retry_after_accepts_http_date():
    now = datetime(2015, 10, 21, 7, 27, 55, tzinfo=timezone.utc)
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT", now=now) == 5.0


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("5", 5.0),
        (" 2.5 ", 2.5),
        ("-3", 0.0),
        ("", None),
        (None, None),
        ("not-a-number", None),
        ("nan", None),
        ("inf", None),
        ("Wed, 32 Oct 2015 07:28:00 GMT", None),
    ],
)
def test_parse_retry_after_invalid_values(value, expected):
    assert parse_retry_after(value) == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, True),
        (500, True),
        (501, True),
        (599, True),
        (400, False),
        (403, False),
        (404, False),
        (409, False),
        (200, False),
        (None, False),
        ("500", True),
        ("oops", False),
    ],
)
def test_is_retryable_status(status, expected):
    assert is_retryable_status(status) is expected


def test_429_without_retry_after_jitter_stays_within_prd_range():
    """真实随机路径也必须满足 PRD：无 Retry-After 时基线退避 + 0~0.5s。"""
    for attempt, base in zip(range(1, 5), [1.0, 2.0, 4.0, 8.0]):
        for _ in range(50):
            delay = backoff_delay(attempt)
            assert base <= delay <= base + JITTER_MAX
