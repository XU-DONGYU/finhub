"""应用层补数接口：为独立 5 分钟回测准备缓存。

``finhub.backtest5m`` 本身只读缓存、不联网，也不 import sources；这里由应用层
调用现有的 ``IntradayRepository``（BaoStock 优先、东财/腾讯兜底）把 5 分钟和日线
写入 ``data/intraday.sqlite3``，然后再由独立回测模块读取。

并发策略：
- **同标的 Singleflight 合流**：同一标的的并发补数共享同一次拉取并返回 200，
  避免单次回测与参数高原同时触发时互撞报错；
- **异标的有界排队**：不同标的串行补数，最多排队 ``_ENSURE_MAX_WAITERS`` 个且
  最长等待 ``_ENSURE_WAIT_TIMEOUT_S`` 秒；排队已满或等待超时返回 HTTP 409
  （``ConflictError``），附带 ``Retry-After``；
- **增量尾部同步（``incremental=True``）**：按北京时间最新应收盘交易日检测本地
  缓存是否滞后，带 15 分钟按标的冷却；若外部行情源抖动且本地已有 ≥2000 根缓存，
  自动 fail-open 降级继续使用本地缓存并返回 ``warning``。
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ...errors import ConflictError, DataUnavailableError, ValidationError
from ...sources.intraday import IntradayRepository, NoDataError, normalize_baostock_code

router = APIRouter(tags=["backtest5m"])
_ENSURE_LOCK = threading.Lock()
_ENSURE_MAX_WAITERS = 4
_ENSURE_WAIT_TIMEOUT_S = 45.0
_ENSURE_SINGLEFLIGHT_TIMEOUT_S = 180.0
_INCREMENTAL_COOLDOWN_S = 900.0
_MIN_BARS_5M = 2000
_MIN_BARS_DAILY = 20
_CST = timezone(timedelta(hours=8))


def latest_expected_trading_day(now: datetime | None = None) -> str:
    """估算北京时间最新应已收盘的交易日（不含法定节假日，由冷却机制兜底）。"""
    current = (now or datetime.now(_CST)).astimezone(_CST)
    day = current.date()
    weekday = day.weekday()  # 0=Mon .. 6=Sun
    if weekday == 5:  # Sat -> Fri
        day -= timedelta(days=1)
    elif weekday == 6:  # Sun -> Fri
        day -= timedelta(days=2)
    elif (current.hour, current.minute) < (15, 30):
        # 盘中/盘前：回退到上一个工作日
        day -= timedelta(days=3 if weekday == 0 else 1)
    return day.isoformat()


@dataclass
class _InflightJob:
    code: str
    start: str
    done: threading.Event = field(default_factory=threading.Event)
    result: dict[str, Any] | None = None
    error: BaseException | None = None


class _EnsureCoordinator:
    """进程内补数调度器：同标的 Singleflight 合流 + 异标的有界排队 + 增量冷却。"""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._active_code: str | None = None
        self._inflight: dict[str, _InflightJob] = {}
        self._waiters: int = 0
        self._cooldown: dict[tuple[str, str], float] = {}

    def reset_for_tests(self) -> None:
        with self._cond:
            self._active_code = None
            self._inflight.clear()
            self._waiters = 0
            self._cooldown.clear()

    def _in_cooldown(self, code: str, target_day: str) -> bool:
        with self._cond:
            ts = self._cooldown.get((code, target_day))
            if ts is None:
                return False
            return (time.monotonic() - ts) < _INCREMENTAL_COOLDOWN_S

    def _mark_cooldown(self, code: str, target_day: str) -> None:
        with self._cond:
            self._cooldown[(code, target_day)] = time.monotonic()
            # 防止长时间运行后无限膨胀
            if len(self._cooldown) > 256:
                oldest = sorted(self._cooldown.items(), key=lambda kv: kv[1])[:64]
                for key, _ in oldest:
                    self._cooldown.pop(key, None)

    @staticmethod
    def _can_coalesce(job: _InflightJob, requested_start: str) -> bool:
        return job.start <= requested_start

    @staticmethod
    def _wait_job(job: _InflightJob) -> dict[str, Any]:
        if not job.done.wait(timeout=_ENSURE_SINGLEFLIGHT_TIMEOUT_S):
            raise ConflictError("该标的补数任务仍在执行中，请稍后重试")
        if job.error is not None:
            raise job.error
        assert job.result is not None
        return {**job.result, "coalesced": True}

    def run(
        self,
        *,
        normalized: str,
        raw_code: str,
        start: str | None,
        incremental: bool,
    ) -> dict[str, Any]:
        today = date.today().isoformat()
        target_day = latest_expected_trading_day()
        effective_start = start or (date.today() - timedelta(days=1095)).isoformat()

        # 增量模式优先只读检查本地缓存：已最新或命中冷却期时零网络开销直接返回。
        cached_local: dict[str, Any] | None = None
        if incremental:
            repo_probe = IntradayRepository()
            if hasattr(repo_probe, "cached_summary"):
                try:
                    cached_local = repo_probe.cached_summary(raw_code)
                except Exception:  # noqa: BLE001 - 探测异常按无缓存继续走主流程
                    cached_local = None
            if (
                cached_local
                and cached_local["bars_5m"] >= _MIN_BARS_5M
                and cached_local["bars_daily"] >= _MIN_BARS_DAILY
                and cached_local.get("end")
                and (
                    str(cached_local["end"]) >= target_day
                    or self._in_cooldown(normalized, target_day)
                )
            ):
                return {
                    "code": normalized,
                    "bars_5m": int(cached_local["bars_5m"]),
                    "bars_daily": int(cached_local["bars_daily"]),
                    "start": cached_local["start"],
                    "end": cached_local["end"],
                    "refreshed": False,
                    "coalesced": False,
                    "warning": None,
                }

        # 1) 同标的 Singleflight 合流；2) 异标的有界排队
        join_job: _InflightJob | None = None
        own_job: _InflightJob | None = None

        with self._cond:
            existing = self._inflight.get(normalized)
            if existing is not None and self._can_coalesce(existing, effective_start):
                join_job = existing
            else:
                if self._active_code is not None:
                    if self._waiters >= _ENSURE_MAX_WAITERS:
                        raise ConflictError("回测数据补数队列繁忙，请稍后重试")
                    self._waiters += 1
                    deadline = time.monotonic() + _ENSURE_WAIT_TIMEOUT_S
                    try:
                        while self._active_code is not None:
                            existing = self._inflight.get(normalized)
                            if existing is not None and self._can_coalesce(
                                existing, effective_start
                            ):
                                join_job = existing
                                break
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                raise ConflictError(
                                    "已有回测数据补数任务在运行，等待超时，请稍后重试"
                                )
                            self._cond.wait(timeout=remaining)
                    finally:
                        self._waiters -= 1

                if join_job is None:
                    own_job = _InflightJob(code=normalized, start=effective_start)
                    self._active_code = normalized
                    self._inflight[normalized] = own_job

        if join_job is not None:
            return self._wait_job(join_job)

        assert own_job is not None
        # 兼容外部若直接持有 _ENSURE_LOCK 的场景（非阻塞探测后再按超时获取）
        acquired_legacy = _ENSURE_LOCK.acquire(timeout=_ENSURE_WAIT_TIMEOUT_S)
        try:
            if not acquired_legacy:
                raise ConflictError("已有回测数据补数任务在运行，请稍后重试")
            data_out = self._execute_fetch(
                normalized=normalized,
                raw_code=raw_code,
                effective_start=effective_start,
                today=today,
                target_day=target_day,
                incremental=incremental,
                cached_local=cached_local,
            )
            own_job.result = data_out
            return data_out
        except BaseException as exc:
            own_job.error = exc
            raise
        finally:
            if acquired_legacy:
                _ENSURE_LOCK.release()
            own_job.done.set()
            with self._cond:
                if self._inflight.get(normalized) is own_job:
                    self._inflight.pop(normalized, None)
                if self._active_code == normalized:
                    self._active_code = None
                self._cond.notify_all()

    def _execute_fetch(
        self,
        *,
        normalized: str,
        raw_code: str,
        effective_start: str,
        today: str,
        target_day: str,
        incremental: bool,
        cached_local: dict[str, Any] | None,
    ) -> dict[str, Any]:
        repository = IntradayRepository()
        if incremental and cached_local is None and hasattr(repository, "cached_summary"):
            try:
                cached_local = repository.cached_summary(raw_code)
            except Exception:  # noqa: BLE001
                cached_local = None

        try:
            if hasattr(repository, "ensure_symbol"):
                bars_5m, bars_daily = repository.ensure_symbol(
                    raw_code, effective_start, "2015-01-01", today
                )
            else:
                bars_5m = repository.get_bars(raw_code, "5", effective_start, today)
                bars_daily = repository.get_bars(raw_code, "d", "2015-01-01", today)
        except (NoDataError, RuntimeError) as exc:
            if (
                incremental
                and cached_local
                and cached_local["bars_5m"] >= _MIN_BARS_5M
                and cached_local["bars_daily"] >= _MIN_BARS_DAILY
            ):
                self._mark_cooldown(normalized, target_day)
                return {
                    "code": normalized,
                    "bars_5m": int(cached_local["bars_5m"]),
                    "bars_daily": int(cached_local["bars_daily"]),
                    "start": cached_local["start"],
                    "end": cached_local["end"],
                    "refreshed": False,
                    "coalesced": False,
                    "warning": f"最新增量同步暂不可用，已使用本地缓存（截至 {cached_local['end']}）",
                }
            raise DataUnavailableError(str(exc)) from exc

        if len(bars_5m) < _MIN_BARS_5M:
            raise DataUnavailableError(
                f"{raw_code} 的 5 分钟历史只有 {len(bars_5m)} 根，不足以做回测（至少需要 {_MIN_BARS_5M} 根）"
            )

        if incremental:
            self._mark_cooldown(normalized, target_day)
        return {
            "code": normalized,
            "bars_5m": len(bars_5m),
            "bars_daily": len(bars_daily),
            "start": bars_5m[0]["trading_day"],
            "end": bars_5m[-1]["trading_day"],
            "refreshed": True,
            "coalesced": False,
            "warning": None,
        }


_COORDINATOR = _EnsureCoordinator()


class EnsureRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=16)
    start: str | None = None
    incremental: bool = False


@router.post("/backtest5m/ensure")
def ensure(req: EnsureRequest) -> dict:
    """按需拉取某标的的 5 分钟长历史 + 日线，写入本地回测缓存。"""
    try:
        normalized = normalize_baostock_code(req.code)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc

    data_out = _COORDINATOR.run(
        normalized=normalized,
        raw_code=req.code,
        start=req.start,
        incremental=bool(req.incremental),
    )
    return {"ok": True, "data": data_out}
