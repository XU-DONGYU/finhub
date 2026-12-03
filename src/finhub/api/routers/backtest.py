"""应用层补数接口：为独立 5 分钟回测准备缓存。

``finhub.backtest5m`` 本身只读缓存、不联网，也不 import sources；这里由应用层
调用现有的 ``IntradayRepository``（BaoStock 优先、腾讯兜底）把 5 分钟和日线
写入 ``data/intraday.sqlite3``，然后再由独立回测模块读取。
"""
from __future__ import annotations

import threading
from datetime import date, timedelta

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...errors import DataUnavailableError, ValidationError
from ...sources.intraday import IntradayRepository, NoDataError, normalize_baostock_code

router = APIRouter(tags=["backtest5m"])
_ENSURE_LOCK = threading.Lock()


class EnsureRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=16)
    start: str | None = None


@router.post("/backtest5m/ensure")
def ensure(req: EnsureRequest) -> dict:
    """按需拉取某标的的 5 分钟长历史 + 日线，写入本地回测缓存。"""
    try:
        normalized = normalize_baostock_code(req.code)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    if not _ENSURE_LOCK.acquire(blocking=False):
        raise ValidationError("已有回测数据补数任务在运行，请稍后重试")
    try:
        repository = IntradayRepository()
        end = date.today().isoformat()
        # 默认补最近 3 年 5m，避免首次未缓存标的拉取过久；用户显式指定 start 时按用户范围。
        start = req.start or (date.today() - timedelta(days=1095)).isoformat()
        try:
            bars_5m = repository.get_bars(req.code, "5", start, end)
            bars_daily = repository.get_bars(req.code, "d", "2015-01-01", end)
        except NoDataError as exc:
            raise DataUnavailableError(str(exc)) from exc
        except RuntimeError as exc:
            raise DataUnavailableError(str(exc)) from exc
    finally:
        _ENSURE_LOCK.release()

    if len(bars_5m) < 2000:
        raise DataUnavailableError(
            f"{req.code} 的 5 分钟历史只有 {len(bars_5m)} 根，不足以做回测（至少需要 2000 根）")
    return {
        "ok": True,
        "data": {
            "code": normalized,
            "bars_5m": len(bars_5m),
            "bars_daily": len(bars_daily),
            "start": bars_5m[0]["trading_day"],
            "end": bars_5m[-1]["trading_day"],
        },
    }
