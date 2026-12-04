"""单代码回测的并发契约：应用层不排队、无并发配额/信号量。"""
from __future__ import annotations

import asyncio
import threading

import httpx

from finhub.backtest5m import router

CODES = ("600000", "600001", "600002", "600003")


def test_parallel_single_code_requests_are_not_queued(api_client, monkeypatch):
    """4 个单代码请求必须同时在 service 层会合，证明没有应用级串行锁/队列。

    若实现加了全局锁、`max_workers=1` 或任何并发配额，先到的一次请求会在
    Barrier 上等到超时，测试直接失败；这里不依赖墙钟时间，避免 CI 抖动。
    """
    barrier = threading.Barrier(len(CODES), timeout=10)
    guard = threading.Lock()
    entered: list[str] = []
    active = 0
    peak = 0

    def fake_run_single(code: str, params: dict) -> dict:
        nonlocal active, peak
        with guard:
            entered.append(code)
            active += 1
            peak = max(peak, active)
        try:
            barrier.wait()
        finally:
            with guard:
                active -= 1
        return {
            "context": {"code": code},
            "config": {},
            "summary": {},
            "equity": [],
            "trades": [],
        }

    monkeypatch.setattr(router.service, "run_single", fake_run_single)

    async def send_all() -> list[httpx.Response]:
        transport = httpx.ASGITransport(app=api_client.app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            return await asyncio.gather(
                *(
                    client.post("/api/v1/backtest5m/run", json={"code": code})
                    for code in CODES
                )
            )

    responses = asyncio.run(send_all())

    assert [response.status_code for response in responses] == [200] * len(CODES)
    assert sorted(entered) == sorted(CODES)
    assert peak == len(CODES)
    assert all(response.json()["ok"] is True for response in responses)
