"""数据源注册表：能力链 + 熔断 + 状态上报。

用法：
    registry = build_registry(settings, http=HttpClient(...))
    quote = registry.quote("600000")
    bars = registry.bars("600000", 250)

降级规则：
- 只对「源级」错误切换：SourceError（含限流/熔断）、DataUnavailableError、超时/连接错误；
- 参数错误（ValidationError）、代码不存在（NotFoundError）直接抛，不浪费下一次调用；
- 上游正常但没有数据（空列表/None）不熔断，继续尝试下一个源，最终抛 DataUnavailableError。
"""
from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import Callable, Sequence

from ..config import Settings
from ..errors import ConflictError, DataUnavailableError, NotFoundError, SecurityError, SourceError, ValidationError
from .base import Bar, InstrumentInfo, Quote, SourceRegistryProtocol
from .http import CircuitBreaker, HttpClient, redact_text

log = logging.getLogger(__name__)

TZ8 = dt.timezone(dt.timedelta(hours=8))

# 这些异常说明「当前源暂时/整体不可用」，可以换下一个源。
_FAILOVER_ERRORS = (SourceError, DataUnavailableError, TimeoutError, ConnectionError, OSError)
# 这些异常说明「调用方式/标的本身有问题」，换源也没有意义。
_FATAL_ERRORS = (ValidationError, NotFoundError, ConflictError, SecurityError)

# 追踪类能力的默认顺序（只有 fuyao 提供龙虎榜；iFinD 无该能力会被自动跳过）。
_TRACK_ORDER: tuple[str, ...] = ("fuyao", "ifind")


@dataclass
class SourceState:
    source_id: str
    name: str
    kind: str
    data_date: str | None = None
    last_ok_at: str | None = None
    last_attempt_at: str | None = None
    latency_ms: int | None = None
    error: str | None = None


StatusSink = Callable[[SourceState], None]


def _now_iso() -> str:
    return dt.datetime.now(TZ8).isoformat(timespec="seconds")


def _elapsed_ms(started: float) -> int:
    return max(int((time.perf_counter() - started) * 1000), 0)


def _is_failover_error(exc: BaseException) -> bool:
    if isinstance(exc, _FATAL_ERRORS):
        return False
    return isinstance(exc, _FAILOVER_ERRORS)


def _is_empty(result: object) -> bool:
    return isinstance(result, (list, tuple, dict)) and len(result) == 0


def _error_text(exc: BaseException) -> str:
    message = getattr(exc, "message", None) or str(exc) or type(exc).__name__
    return redact_text(f"{type(exc).__name__}: {message}")


def _data_date(fn_name: str, result: object) -> str | None:
    if fn_name == "quote":
        ts = str(getattr(result, "ts", "") or "")
        return ts[:10] if len(ts) >= 10 else None
    if fn_name in {"quotes", "etf_snapshot"}:
        for quote in result or []:
            ts = str(getattr(quote, "ts", "") or "")
            if len(ts) >= 10:
                return ts[:10]
        return None
    if fn_name == "bars":
        bars = result or []
        return bars[-1].date if bars else None
    if fn_name == "dragon_tiger" and isinstance(result, dict):
        trade_date = result.get("trade_date")
        return str(trade_date)[:10] if trade_date else None
    return None


class SourceRegistry(SourceRegistryProtocol):
    def __init__(
        self,
        sources: dict[str, object],
        *,
        order: dict[str, Sequence[str]],
        status_sink: StatusSink | None = None,
        breaker_factory: Callable[[], CircuitBreaker] | None = None,
    ):
        self.sources = dict(sources)
        self.orders = {name: tuple(ids) for name, ids in order.items()}
        self._status_sink = status_sink
        self._breaker_factory = breaker_factory or CircuitBreaker
        self._breakers = {source_id: self._breaker_factory() for source_id in self.sources}
        self._states = {
            source_id: SourceState(
                source_id=source_id,
                name=str(getattr(source, "display_name", source_id)),
                kind=str(getattr(source, "kind", "market")),
            )
            for source_id, source in self.sources.items()
        }

    # ------------------------------------------------------------------ 内部
    def _candidates(self, capability: str):
        order = self.orders.get(capability)
        if order is None:
            order = tuple(self.sources)
        seen: set[str] = set()
        for source_id in order:
            if source_id in seen:
                continue
            seen.add(source_id)
            source = self.sources.get(source_id)
            if source is None:
                continue
            capabilities = getattr(source, "capabilities", None)
            if capabilities is not None and capability not in capabilities:
                continue
            yield source_id, source

    def _notify(self, state: SourceState) -> None:
        if self._status_sink is None:
            return
        try:
            self._status_sink(state)
        except Exception:  # pragma: no cover - 状态上报失败不能影响取数
            log.exception("source status sink 失败 source=%s", state.source_id)

    def _try(self, capability: str, fn_name: str, *args, required: bool = True, **kwargs):
        """按顺序尝试；网络/5xx/限流才切换；参数错误直接抛。"""
        errors: list[str] = []
        for source_id, source in self._candidates(capability):
            if not callable(getattr(source, fn_name, None)):
                # 能力相同但实现没有这个方法（例如 iFinD 不做批量快照），跳过。
                continue
            state = self._states[source_id]
            breaker = self._breakers[source_id]
            if not breaker.allow():
                state.error = "circuit_open"
                self._notify(state)
                errors.append(f"{source_id}: circuit_open")
                continue

            started = time.perf_counter()
            state.last_attempt_at = _now_iso()
            try:
                result = getattr(source, fn_name)(*args, **kwargs)
            except Exception as exc:
                state.latency_ms = _elapsed_ms(started)
                state.error = _error_text(exc)
                if not _is_failover_error(exc):
                    self._notify(state)
                    raise
                breaker.failure()
                self._notify(state)
                errors.append(f"{source_id}: {_error_text(exc)}")
                continue

            state.latency_ms = _elapsed_ms(started)
            if result is None or (required and _is_empty(result)):
                # 上游请求成功但没数据：不记为故障，继续找下一个源。
                state.error = "empty_result"
                self._notify(state)
                errors.append(f"{source_id}: empty_result")
                continue

            breaker.success()
            state.error = None
            state.last_ok_at = _now_iso()
            state.data_date = _data_date(fn_name, result)
            self._notify(state)
            return result

        raise DataUnavailableError(
            "所有数据源均未返回数据",
            detail="; ".join(errors[-4:]) or None,
        )

    # ------------------------------------------------------------------ 行情
    def quote(self, code: str, asset: str = "stock") -> Quote:
        return self._try("quote", "quote", code, asset=asset)

    def quotes(self, codes: Sequence[str], asset: str = "stock") -> list[Quote]:
        return self._try("quote", "quotes", codes, asset=asset)

    def bars(
        self, code: str, days: int, *, asset: str = "stock", adjust: str = "qfq"
    ) -> list[Bar]:
        return self._try("bars", "bars", code, days, asset=asset, adjust=adjust)

    def universe(self, asset: str) -> list[InstrumentInfo]:
        return self._try("universe", "universe", asset)

    def etf_snapshot(self, codes: Sequence[str]) -> list[Quote]:
        return self._try("etf_snapshot", "etf_snapshot", list(codes))

    def dragon_tiger(self, trade_date: str | None, board_type: str = "all") -> dict:
        return self._try("dragon_tiger", "dragon_tiger", trade_date, board_type)

    # ------------------------------------------------------------------ 状态
    def states(self) -> list[dict]:
        """每个源一行；``stale`` 表示还没有拿到可标注的数据日期。"""
        ordered: list[str] = []
        for capability in self.orders:
            for source_id in self.orders[capability]:
                if source_id in self.sources and source_id not in ordered:
                    ordered.append(source_id)
        for source_id in self.sources:
            if source_id not in ordered:
                ordered.append(source_id)
        rows: list[dict] = []
        for source_id in ordered:
            state = self._states[source_id]
            rows.append(
                {
                    "id": state.source_id,
                    "source_id": state.source_id,
                    "name": state.name,
                    "kind": state.kind,
                    "data_date": state.data_date,
                    "last_ok_at": state.last_ok_at,
                    "last_attempt_at": state.last_attempt_at,
                    "latency_ms": state.latency_ms,
                    "error": state.error,
                    "stale": state.data_date is None,
                }
            )
        return rows


def build_registry(
    settings: Settings,
    http: HttpClient | None = None,
    status_sink: StatusSink | None = None,
    *,
    breaker_factory: Callable[[], CircuitBreaker] | None = None,
) -> SourceRegistry:
    """按 settings 组装数据源；没有凭据的 fuyao/iFinD 自动跳过。"""
    from .fuyao import FuyaoSource
    from .ifind import IFindSource
    from .tencent import TencentSource

    client = http or HttpClient(timeout=settings.request_timeout)
    sources: dict[str, object] = {
        "tencent": TencentSource(
            client,
            quote_url=settings.tencent_quote_url,
            kline_url=settings.tencent_kline_url,
        )
    }
    fuyao = FuyaoSource(
        client,
        base_url=settings.fuyao_base_url,
        api_key=settings.fuyao_api_key,
    )
    if fuyao.enabled:
        sources["fuyao"] = fuyao
    ifind = IFindSource(
        client,
        base_url=settings.ifind_base_url,
        refresh_token=settings.ifind_refresh_token,
        access_token=settings.ifind_access_token,
        token_file=settings.data_dir / "ifind_access_token.json",
    )
    if ifind.enabled:
        sources["ifind"] = ifind

    order = {
        "quote": settings.quote_sources,
        "bars": settings.bar_sources,
        "universe": settings.universe_sources,
        "dragon_tiger": _TRACK_ORDER,
        "etf_snapshot": tuple(dict.fromkeys(("fuyao", *settings.quote_sources))),
    }
    return SourceRegistry(
        sources,
        order=order,
        status_sink=status_sink,
        breaker_factory=breaker_factory,
    )
