"""#70 / #54：4~8 路并发回测与 ensure 串行锁的可复跑证据。

不访问真实网络：并发用例用可注入 session 模拟 429 后重试；
ensure 用例直接占用进程内锁，验证重复请求在进入补数前被拒绝。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from finhub.api.routers import backtest as backtest_api
from finhub.errors import ValidationError
from finhub.utils.retry import post_with_backoff


class _Response:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}


class _FlakySession:
    """每 3 次调用返回 1 次 429，其余 200；计数线程安全。"""

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def post(self, url: str, **kwargs):
        with self._lock:
            self.calls += 1
            call = self.calls
        if call % 3 == 1:
            return _Response(429, {"Retry-After": "0"})
        return _Response(200)


def test_4_to_8_parallel_runs_with_backoff():
    """6 路并发（PRD 建议 4~8 路）全部成功，且 429 走退避后重试。"""
    session = _FlakySession()

    def run_once(index: int):
        return post_with_backoff(
            "http://example.test/backtest5m/run",
            {"code": "sh.600000", "k": 0.5 + index / 100.0},
            attempts=3,
            session=session,
            sleep=lambda _delay: None,
            jitter=lambda: 0.0,
        )

    with ThreadPoolExecutor(max_workers=6) as pool:
        responses = list(pool.map(run_once, range(6)))

    assert all(response.status_code == 200 for response in responses)
    assert session.calls >= 6, "429 后应发生额外重试"


def test_ensure_lock_rejects_concurrent():
    """ensure 进程内锁被占用时，第二个请求返回 400 文案而不是并发补数。"""
    assert backtest_api._ENSURE_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(ValidationError) as exc:
            backtest_api.ensure(backtest_api.EnsureRequest(code="600000"))
    finally:
        backtest_api._ENSURE_LOCK.release()

    assert "已有回测数据补数任务在运行" in str(exc.value)
