"""5 分钟回测进程内任务锁的回归测试（AC2 / AC3）。

锁是真实模块级 ``threading.Lock``：这里在后台线程持锁，再用 TestClient 打接口，
验证重复请求分别得到 400 与 409，并确认 ``plateau`` / ``optimize`` 共用同一把锁。
"""
from __future__ import annotations

import threading

from fastapi.testclient import TestClient

from finhub.api.app import create_app
from finhub.api.routers import backtest as ensure_router
from finhub.backtest5m import router as backtest5m_router


def _hold_lock(lock: threading.Lock, started: threading.Event, release: threading.Event) -> None:
    with lock:
        started.set()
        release.wait(5)


def _run_while_locked(lock: threading.Lock, request):
    started = threading.Event()
    release = threading.Event()
    thread = threading.Thread(
        target=_hold_lock, args=(lock, started, release), daemon=True
    )
    thread.start()
    assert started.wait(2), "后台线程未能取得锁"
    try:
        return request()
    finally:
        release.set()
        thread.join(timeout=2)


def test_ensure_mutex_returns_409_with_chinese_message(monkeypatch):
    monkeypatch.setattr(ensure_router, "_ENSURE_WAIT_TIMEOUT_S", 0.05)
    client = TestClient(create_app())

    response = _run_while_locked(
        ensure_router._ENSURE_LOCK,
        lambda: client.post("/api/v1/backtest5m/ensure", json={"code": "600000"}),
    )

    assert response.status_code == 409
    assert response.headers.get("Retry-After") == "5"
    payload = response.json()
    assert payload["ok"] is False
    assert payload["error"]["code"] == "CONFLICT"
    assert payload["error"]["message"] == "已有回测数据补数任务在运行，请稍后重试"


def test_plateau_and_optimize_share_lock_and_return_409(monkeypatch):
    monkeypatch.setattr(backtest5m_router, "_HEAVY_WAIT_TIMEOUT_S", 0.05)
    client = TestClient(create_app())

    def _requests():
        return [
            client.post("/api/v1/backtest5m/plateau", json={"code": "600000"}),
            client.post("/api/v1/backtest5m/optimize", json={"code": "600000"}),
        ]

    responses = _run_while_locked(backtest5m_router._HEAVY_BACKTEST_LOCK, _requests)

    for response in responses:
        assert response.status_code == 409
        assert response.headers.get("Retry-After") == "5"
        assert response.json()["detail"] == (
            "已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成"
        )
