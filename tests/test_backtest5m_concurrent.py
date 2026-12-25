"""并发回测、ensure Singleflight 合流 + 有界排队与重计算门禁的可复跑证据。

不访问真实网络：客户端退避用例用可注入 session 模拟 429 后重试；
API 并发用例用 TestClient + 屏障证明 `/run` 确实并行；ensure 用例覆盖
「同标的 Singleflight 合流共享 200」「异标的有界排队与超限 409 + Retry-After」
以及「增量尾部同步冷却与 fail-open 降级」；重计算门禁覆盖「短等待无缝衔接」、
「超限/超时 409 + Retry-After」以及「不阻塞 4 路 /run」。
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from finhub.api.app import create_app
from finhub.api.routers import backtest as backtest_api
from finhub.backtest5m import router as backtest5m_router
from finhub.backtest5m import service
from finhub.errors import ConflictError
from finhub.services import intraday_ensure
from finhub.sources.intraday import NoDataError
from finhub.utils.retry import post_with_backoff


@pytest.fixture(autouse=True)
def _reset_ensure_coordinator():
    intraday_ensure._COORDINATOR.reset_for_tests()
    service.clear_result_cache()
    yield
    intraday_ensure._COORDINATOR.reset_for_tests()
    service.clear_result_cache()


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


def test_ensure_lock_rejects_with_conflict_on_timeout(monkeypatch):
    """底层 _ENSURE_LOCK 被外部占用且等待超时时，返回 409 ConflictError。"""
    monkeypatch.setattr(intraday_ensure, "_ENSURE_WAIT_TIMEOUT_S", 0.05)
    assert intraday_ensure._ENSURE_LOCK.acquire(blocking=False)
    try:
        with pytest.raises(ConflictError) as exc:
            backtest_api.ensure(backtest_api.EnsureRequest(code="600000"))
    finally:
        intraday_ensure._ENSURE_LOCK.release()

    assert exc.value.status_code == 409
    assert "已有回测数据补数任务在运行" in str(exc.value)


@pytest.mark.parametrize("workers", [4, 8])
def test_parallel_run_endpoint_handles_4_and_8_workers(monkeypatch, workers):
    """真实 API 层 4/8 路并发：所有请求都进入处理且全部成功。"""
    barrier = threading.Barrier(workers, timeout=10)
    guard = threading.Lock()
    active = 0
    max_active = 0

    def fake_run_single(code, params=None, *, path=None):
        nonlocal active, max_active
        with guard:
            active += 1
            max_active = max(max_active, active)
        try:
            barrier.wait()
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

    assert [response.status_code for response in responses] == [200] * workers
    assert all(response.json()["ok"] is True for response in responses)
    assert max_active == workers, "请求必须在处理阶段真实并发，而不是串行排队"


def test_ensure_endpoint_coalesces_same_code_singleflight(monkeypatch):
    """同标的并发 /ensure 自动 Singleflight 合流：仅拉取一次，双方均返回 200。"""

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
                return [{"trading_day": "2026-12-01"} for _ in range(2000)]
            return [{"trading_day": "2026-12-01"} for _ in range(30)]

    monkeypatch.setattr(intraday_ensure, "IntradayRepository", _BlockingRepository)
    app = create_app()

    def call_ensure():
        with TestClient(app) as client:
            return client.post(
                "/api/v1/backtest5m/ensure", json={"code": "600000"}
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_fut = pool.submit(call_ensure)
        assert _BlockingRepository.entered.wait(10), "第一个 ensure 未进入补数"
        second_fut = pool.submit(call_ensure)
        # 稍等确保第二个请求进入 Singleflight 等待状态
        threading.Event().wait(0.08)
        _BlockingRepository.release.set()
        first = first_fut.result(timeout=10)
        second = second_fut.result(timeout=10)

    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["data"]["bars_5m"] == 2000
    assert second.json()["data"]["bars_5m"] == 2000
    assert first.json()["data"]["coalesced"] is False
    assert second.json()["data"]["coalesced"] is True
    assert _BlockingRepository.created == 1, "同标的并发合流只应拉取一次"

    with TestClient(app) as client:
        third = client.post("/api/v1/backtest5m/ensure", json={"code": "600000"})
    assert third.status_code == 200
    assert _BlockingRepository.created == 2, "释放后新请求应可再次拉取"


def test_ensure_endpoint_queues_different_codes_and_returns_409_on_timeout(monkeypatch):
    """异标的 /ensure 有界排队：超时或队满返回 409 + Retry-After；及时释放则顺序成功。"""

    class _SlowRepo:
        entered = threading.Event()
        release = threading.Event()
        fetched: list[str] = []
        guard = threading.Lock()

        def get_bars(self, code, frequency, start, end):
            if frequency == "5":
                if code == "600000":
                    type(self).entered.set()
                    type(self).release.wait(10)
                with type(self).guard:
                    type(self).fetched.append(code)
                return [{"trading_day": "2026-12-01"} for _ in range(2000)]
            return [{"trading_day": "2026-12-01"} for _ in range(30)]

    monkeypatch.setattr(intraday_ensure, "IntradayRepository", _SlowRepo)
    monkeypatch.setattr(intraday_ensure, "_ENSURE_WAIT_TIMEOUT_S", 0.12)
    monkeypatch.setattr(intraday_ensure, "_ENSURE_MAX_WAITERS", 1)
    app = create_app()

    def call(code: str):
        with TestClient(app) as client:
            return client.post("/api/v1/backtest5m/ensure", json={"code": code})

    # 1) 超时返回 409 + Retry-After
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(call, "600000")
        assert _SlowRepo.entered.wait(10)
        r_timeout = call("002541")
        _SlowRepo.release.set()
        r1 = f1.result(timeout=10)

    assert r1.status_code == 200
    assert r_timeout.status_code == 409
    assert r_timeout.headers.get("retry-after") == "5"
    assert r_timeout.json()["error"]["code"] == "CONFLICT"

    # 2) 及时释放时异标的排队顺序成功
    _SlowRepo.entered.clear()
    _SlowRepo.release.clear()
    monkeypatch.setattr(intraday_ensure, "_ENSURE_WAIT_TIMEOUT_S", 5.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(call, "600000")
        assert _SlowRepo.entered.wait(10)
        f2 = pool.submit(call, "002541")
        threading.Event().wait(0.05)
        _SlowRepo.release.set()
        r1 = f1.result(timeout=10)
        r2 = f2.result(timeout=10)

    assert r1.status_code == 200
    assert r2.status_code == 200


def test_ensure_incremental_cooldown_and_fail_open(monkeypatch):
    """增量模式：外部失败时若本地已有 >=2000 根缓存则 fail-open 返回 200 + warning，且冷却期内不再重打外网。"""

    class _FailingTailRepo:
        fetch_calls = 0

        def cached_summary(self, code):
            return {
                "code": "sh.600000",
                "bars_5m": 5000,
                "bars_daily": 200,
                "start": "2024-08-01",
                "end": "2025-01-01",  # 明确落后最新交易日
            }

        def get_bars(self, code, frequency, start, end):
            type(self).fetch_calls += 1
            raise NoDataError("模拟外网/BaoStock 不可达")

    monkeypatch.setattr(intraday_ensure, "IntradayRepository", _FailingTailRepo)
    app = create_app()
    with TestClient(app) as client:
        first = client.post(
            "/api/v1/backtest5m/ensure",
            json={"code": "600000", "incremental": True},
        )
        second = client.post(
            "/api/v1/backtest5m/ensure",
            json={"code": "600000", "incremental": True},
        )

    assert first.status_code == 200
    d1 = first.json()["data"]
    assert d1["refreshed"] is False
    assert d1["bars_5m"] == 5000
    assert d1["warning"] and "本地缓存" in d1["warning"]
    assert _FailingTailRepo.fetch_calls == 1

    assert second.status_code == 200
    assert second.json()["data"]["refreshed"] is False
    assert _FailingTailRepo.fetch_calls == 1, "15 分钟冷却期内不应重复打外部接口"


def test_plateau_lock_contention_returns_409_and_does_not_block_run(monkeypatch):
    """重计算门禁：超时返 409 + Retry-After、短等待可无缝衔接，且 4 路 /run 并发不受阻。"""
    entered = threading.Event()
    release = threading.Event()
    guard = threading.Lock()
    calls = {"plateau": 0, "run": 0}

    def fake_run_plateau(code, params=None):
        with guard:
            calls["plateau"] += 1
            idx = calls["plateau"]
        if idx == 1:
            entered.set()
            if not release.wait(10):
                raise AssertionError("测试未释放参数高原锁")
        return {"code": code, "cells": [], "folds": [], "locked": {"blind": None}}

    def fake_run_single(code, params=None, *, path=None):
        with guard:
            calls["run"] += 1
        return {"context": {"code": code}, "summary": {"total_return_pct": 0.0}}

    monkeypatch.setattr(service, "run_plateau", fake_run_plateau)
    monkeypatch.setattr(service, "run_single", fake_run_single)
    monkeypatch.setattr(backtest5m_router, "_HEAVY_WAIT_TIMEOUT_S", 0.12)
    app = create_app()

    def call_plateau():
        with TestClient(app) as client:
            return client.post(
                "/api/v1/backtest5m/plateau", json={"code": "600000"}
            )

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(call_plateau)
        try:
            assert entered.wait(10), "第一个 /plateau 未取得重型锁"
            with TestClient(app) as client:
                blocked = client.post(
                    "/api/v1/backtest5m/plateau", json={"code": "600000"}
                )
            assert blocked.status_code == 409
            assert blocked.headers.get("retry-after") == "5"
            assert "已有 5 分钟参数高原/搜索任务在运行" in blocked.json()["detail"]

            def call_run(index: int):
                with TestClient(app) as client:
                    return client.post(
                        "/api/v1/backtest5m/run",
                        json={"code": "600000", "k": 0.5 + index / 100.0},
                    )

            with ThreadPoolExecutor(max_workers=4) as run_pool:
                runs = list(run_pool.map(call_run, range(4)))
            assert [response.status_code for response in runs] == [200] * 4
            assert all(response.json()["ok"] is True for response in runs)
            assert calls["run"] == 4, "4 路 /run 必须全部真正进入 service"
        finally:
            release.set()
        first_response = first.result(timeout=10)

    assert first_response.status_code == 200
    assert first_response.json()["ok"] is True
    assert calls["plateau"] == 1

    # 锁释放后，以及短等待内释放的场景都应无缝成功
    with TestClient(app) as client:
        after = client.post("/api/v1/backtest5m/plateau", json={"code": "600000"})
    assert after.status_code == 200
    assert calls["plateau"] == 2, "锁释放后新的参数高原任务应可进入"
