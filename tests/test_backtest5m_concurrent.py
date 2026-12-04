"""#70 / #54：4~8 路并发回测与 ensure 串行锁的可复跑证据。

不访问真实网络：并发用例用可注入 session 模拟 429 后重试；
ensure 用例直接占用进程内锁，验证重复请求在进入补数前被拒绝；
另有上游失败（503）后锁释放、可再次进入补数的异常路径断言。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from finhub.api.app import create_app
from finhub.api.routers import backtest as backtest_api
from finhub.backtest5m import service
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


@pytest.mark.parametrize("workers", [4, 8])
def test_parallel_run_endpoint_handles_4_and_8_workers(monkeypatch, workers):
    """真实 API 层 4/8 路并发：所有请求都进入处理且全部成功。"""
    barrier = threading.Barrier(workers, timeout=10)
    guard = threading.Lock()
    active = 0
    max_active = 0
    barrier_failures: list[str] = []

    def fake_run_single(code, params=None, *, path=None):
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        try:
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                # 把「并发未达预期」转成可读断言，而不是裸 BrokenBarrierError。
                with guard:
                    barrier_failures.append(
                        f"{workers} 路请求未能在 10s 内全部到达并发屏障"
                    )
            return {"code": code, "k": params.get("k") if params else None}
        finally:
            with guard:
                active -= 1

    monkeypatch.setattr(service, "run_single", fake_run_single)
    app = create_app()

    def call(index: int):
        with TestClient(app) as client:
            return client.post(
                "/api/v1/backtest5m/run",
                json={"code": "sh.600000", "k": 0.5 + index / 100.0},
            )

    with ThreadPoolExecutor(max_workers=workers) as pool:
        responses = list(pool.map(call, range(workers)))

    assert not barrier_failures, "并发未达预期：" + "；".join(barrier_failures)
    assert [response.status_code for response in responses] == [200] * workers
    assert all(response.json()["ok"] is True for response in responses)
    assert max_active == workers, "请求必须在处理阶段真实并发，而不是串行排队"


def test_ensure_endpoint_serializes_concurrent_requests(monkeypatch):
    """真实 API 层：第一个 ensure 持锁补数时，第二个立即 400，结束后可再次补数。"""

    class _BlockingRepository:
        created = 0
        created_guard = threading.Lock()
        entered = threading.Event()
        release = threading.Event()

        def __init__(self):
            with type(self).created_guard:
                type(self).created += 1

        def get_bars(self, code, frequency, start, end):
            if frequency == "5":
                type(self).entered.set()
                if not type(self).release.wait(10):
                    raise AssertionError("测试未释放 ensure 持锁线程")
                return [
                    {"trading_day": "2024-01-02"} for _ in range(2000)
                ]
            return [{"trading_day": "2024-01-02"}]

    monkeypatch.setattr(backtest_api, "IntradayRepository", _BlockingRepository)
    app = create_app()

    def first_request():
        with TestClient(app) as client:
            return client.post(
                "/api/v1/backtest5m/ensure", json={"code": "600000"}
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(first_request)
        try:
            assert _BlockingRepository.entered.wait(10), "第一个 ensure 未进入补数"
            with TestClient(app) as client:
                second = client.post(
                    "/api/v1/backtest5m/ensure", json={"code": "600000"}
                )
            assert second.status_code == 400
            assert second.json()["error"]["code"] == "INVALID_ARGUMENT"
            assert (
                second.json()["error"]["message"]
                == "已有回测数据补数任务在运行，请稍后重试"
            )
            assert _BlockingRepository.created == 1, "第二个请求不应构造补数仓库"
        finally:
            _BlockingRepository.release.set()
        first = future.result(timeout=10)

    assert first.status_code == 200
    assert first.json()["data"]["bars_5m"] == 2000
    assert _BlockingRepository.created == 1

    with TestClient(app) as client:
        third = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})
    assert third.status_code == 200
    assert _BlockingRepository.created == 2, "锁释放后应允许新的补数任务"


def test_ensure_returns_503_when_upstream_unavailable_and_releases_lock(monkeypatch):
    """上游失败时 ensure 返回 503，且锁必须释放，后续请求可再次进入补数。"""

    class _FailingRepository:
        created = 0

        def __init__(self):
            type(self).created += 1

        def get_bars(self, code, frequency, start, end):
            raise RuntimeError("baostock timeout")

    monkeypatch.setattr(backtest_api, "IntradayRepository", _FailingRepository)
    app = create_app()

    with TestClient(app) as client:
        first = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})
        second = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})

    assert first.status_code == 503
    assert first.json()["error"]["code"] == "DATA_UNAVAILABLE"
    # 第二次仍是 503（真的进入补数后才失败），而不是锁占用的 400；
    # 这是「异常路径也必须 finally 释放锁」的可复跑证据。
    assert second.status_code == 503
    assert second.json()["error"]["code"] == "DATA_UNAVAILABLE"
    assert second.json()["error"]["code"] != "INVALID_ARGUMENT"
    assert _FailingRepository.created == 2, "锁释放后第二个请求应再次构造补数仓库"
    assert backtest_api._ENSURE_LOCK.acquire(blocking=False), "ensure 异常后锁未释放"
    backtest_api._ENSURE_LOCK.release()
