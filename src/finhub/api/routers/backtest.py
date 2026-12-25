"""应用层补数接口：为独立 5 分钟回测准备缓存。

实际补数调度、Singleflight 合流、有界排队、增量冷却与 fail-open 降级逻辑位于
``finhub.services.intraday_ensure``；本路由仅负责参数校验与 HTTP 响应包装。
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...services import intraday_ensure
from ...services.intraday_ensure import (
    _COORDINATOR,
    _ENSURE_LOCK,
    latest_expected_trading_day,
)

router = APIRouter(tags=["backtest5m"])


class EnsureRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=16)
    start: str | None = None
    incremental: bool = False


@router.post("/backtest5m/ensure")
def ensure(req: EnsureRequest) -> dict:
    """按需拉取某标的的 5 分钟长历史 + 日线，写入本地回测缓存。"""
    data_out = intraday_ensure.ensure_5m_cache(
        req.code,
        start=req.start,
        incremental=bool(req.incremental),
    )
    return {"ok": True, "data": data_out}


__all__ = [
    "EnsureRequest",
    "_COORDINATOR",
    "_ENSURE_LOCK",
    "ensure",
    "latest_expected_trading_day",
    "router",
]
