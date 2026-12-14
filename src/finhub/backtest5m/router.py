"""FastAPI 路由：独立 5 分钟回测 / 参数高原。

不 import ``finhub.api`` / ``finhub.services`` 等模块；由 app 挂载时加
``/api/v1`` 前缀。成功响应统一为 ``{"ok": true, "data": ...}``，参数或
数据问题返回 HTTP 400（HTTPException）。
"""
from __future__ import annotations

import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import data, report, service

router = APIRouter(tags=["backtest5m"])
_HEAVY_BACKTEST_LOCK = threading.Lock()
_HEAVY_MAX_WAITERS = 2
_HEAVY_WAIT_TIMEOUT_S = 30.0


class _HeavyTaskGate:
    """重计算单并发有界排队门禁：最多 1 个执行 + ``_HEAVY_MAX_WAITERS`` 个短时等待。"""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False
        self._waiters = 0

    @contextmanager
    def slot(self):
        with self._cond:
            if self._busy:
                if self._waiters >= _HEAVY_MAX_WAITERS:
                    raise HTTPException(
                        status_code=409,
                        detail="已有 5 分钟参数高原/搜索任务在运行，排队已满，请稍后重试",
                        headers={"Retry-After": "5"},
                    )
                self._waiters += 1
                deadline = time.monotonic() + _HEAVY_WAIT_TIMEOUT_S
                try:
                    while self._busy:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise HTTPException(
                                status_code=409,
                                detail="已有 5 分钟参数高原/搜索任务在运行，等待超时，请稍后重试",
                                headers={"Retry-After": "5"},
                            )
                        self._cond.wait(timeout=remaining)
                finally:
                    self._waiters -= 1
            self._busy = True

        acquired_lock = _HEAVY_BACKTEST_LOCK.acquire(timeout=_HEAVY_WAIT_TIMEOUT_S)
        try:
            if not acquired_lock:
                raise HTTPException(
                    status_code=409,
                    detail="已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成",
                    headers={"Retry-After": "5"},
                )
            yield
        finally:
            if acquired_lock:
                _HEAVY_BACKTEST_LOCK.release()
            with self._cond:
                self._busy = False
                self._cond.notify_all()


_HEAVY_GATE = _HeavyTaskGate()

DATA_NOTE = (
    "5 分钟数据来自本地 SQLite 缓存（data/intraday.sqlite3，可用 "
    "FINHUB_INTRADAY_CACHE 覆盖）；长历史通常仅 600000/601398/002026/"
    "002541/300888 覆盖，其他标的可能不足 2000 根。"
)

# 空缓存时给用户可直接复制执行的恢复步骤。这里只生成文案，不 import 应用层、
# 不触碰缓存文件，也不触发任何联网补数。
_ENSURE_EXAMPLE = (
    "curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/ensure "
    '-H "Content-Type: application/json" '
    """-d '{"code":"600000"}'"""
)


def _cache_recovery_hint() -> str:
    """返回缓存路径设置与显式补数的可复制示例（不含网络/文件副作用）。"""
    return (
        "可用环境变量指定缓存路径（示例）："
        f"{data.ENV_CACHE}=/path/to/intraday.sqlite3；"
        "缓存补齐接口（逐个标的串行执行，示例）："
        f"{_ENSURE_EXAMPLE}"
    )


def _cache_error_message(status: dict[str, Any]) -> str:
    """缓存不可用时保留原始原因与探测路径，并追加自助恢复示例。"""
    detail = str(status.get("error") or "5 分钟行情缓存不可用").strip()
    if "缓存不存在" not in detail:
        detail = f"缓存不存在或不可读：{detail}"
    return (
        f"{detail} 当前探测路径：{status.get('path')}。"
        f"{_cache_recovery_hint()}"
    )


def _empty_codes_message(cache_path: str) -> str:
    """缓存可读但没有达到 min_bars_5m 的标的时，给出同样的补齐示例。"""
    return (
        f"缓存中没有 5 分钟 bar 数达到 {service.MIN_BARS_5M} 的标的；"
        f"当前探测路径：{cache_path}。"
        "请补充 intraday.sqlite3 或检查 FINHUB_INTRADAY_CACHE。"
        f"{_cache_recovery_hint()}"
    )


class _CommonRequest(BaseModel):
    """单次回测 / 参数高原 / 参数搜索共用的参数与边界。

    这些约束刻意与 :func:`finhub.backtest5m.service.resolve_run_params` 等
    运行时校验保持一致：请求在 API 层就失败时，`:class:`RequestValidationError`
    处理器会返回中文文案；绕过 API 直接调用 service 仍保留原有 ValueError。
    """

    code: str = Field(..., min_length=2, max_length=16)
    capital: float = Field(100_000.0, ge=0.0)
    fee: float = Field(0.025, ge=0.0)
    min_fee: float = Field(5.0, ge=0.0)
    # 百分比口径：0 表示关闭该规则，不是「必须有涨跌停/滑点」。
    slippage_pct: float = Field(0.05, ge=0.0, le=10.0)
    max_positions: int = Field(8, ge=0)
    # None = 按标的板块自动推导（主板 9.9% / 创业板、科创板、可转债 19.9% /
    # 北交所 29.9%）；0 保留为「关闭涨跌停规则」的合法显式值。
    price_limit_pct: float | None = Field(None, ge=0.0, le=50.0)
    stamp_tax_pct: float | None = Field(None, ge=0.0, le=1.0)
    transfer_fee_pct: float | None = Field(None, ge=0.0, le=1.0)
    lower: float | None = Field(None, ge=0.001)
    upper: float | None = Field(None, ge=0.001)
    band_mode: str = "60d_hl"
    max_gap_pct: float = Field(
        service.DEFAULT_RUN_PARAMS["max_gap_pct"], ge=0.0, le=100.0
    )
    single_lot: bool = False
    auto_base_position: bool = False
    # 移网（滚动再锚定）：默认关闭，保持静态单次建网 100% 兼容。
    reanchor_mode: str = "none"
    reanchor_days: int = Field(3, ge=1, le=30)
    reanchor_cooldown_days: int = Field(5, ge=0, le=60)
    start: str | None = None
    end: str | None = None


class RunRequest(_CommonRequest):
    k: float = Field(0.7, ge=0.05, le=5.0)
    # 0 表示关闭破网止损；负值或无上限的值在 API 层直接拒绝。
    stop_loss_pct: float = Field(5.0, ge=0.0, le=50.0)
    equity_granularity: str = "daily"


# 列表项复用同一约束：pydantic 的 loc 会带上下标，文案层可显示「第 N 项」。
_StopLossPct = Annotated[float, Field(ge=0.0, le=50.0)]


class PlateauRequest(_CommonRequest):
    k_start: float = Field(0.5, ge=0.05)
    k_end: float = Field(1.5, ge=0.05)
    k_step: float = Field(0.05, ge=0.001)
    stop_losses: list[_StopLossPct] = Field(
        default_factory=lambda: [0.0, 3.0, 5.0, 8.0], min_length=1
    )
    window_days: int = Field(126, ge=20, le=1000)
    in_sample_ratio: float = Field(0.70, ge=0.1, le=0.95)
    final_blind_days: int = Field(63, ge=0, le=1000)
    # 默认值只引用 service 常量，避免 API 契约与回测实现维护第二套数字。
    min_oos_days: int = Field(
        service.DEFAULT_PLATEAU_PARAMS["min_oos_days"], ge=0, le=100_000
    )
    primary_metric: str = service.DEFAULT_PLATEAU_PARAMS["primary_metric"]
    sampler: str = service.DEFAULT_PLATEAU_PARAMS["sampler"]
    n_trials: int = Field(24, ge=1, le=500)
    seed: int = Field(42, ge=0)
    startup_trials: int = Field(8, ge=1, le=200)


class OptimizeRequest(_CommonRequest):
    """参数搜索：样本内 TPE / 网格穷举，样本外验证。"""

    k_start: float = Field(0.5, ge=0.05)
    k_end: float = Field(1.5, ge=0.05)
    k_step: float = Field(0.05, ge=0.001)
    stop_losses: list[_StopLossPct] = Field(
        default_factory=lambda: [0.0, 3.0, 5.0, 8.0], min_length=1
    )
    in_sample_ratio: float = Field(0.70, ge=0.1, le=0.95)
    min_oos_days: int = Field(
        service.DEFAULT_OPTIMIZE_PARAMS["min_oos_days"], ge=0, le=100_000
    )
    primary_metric: str = service.DEFAULT_OPTIMIZE_PARAMS["primary_metric"]
    n_trials: int = Field(40, ge=1, le=500)
    seed: int = Field(42, ge=0)
    sampler: str = service.DEFAULT_OPTIMIZE_PARAMS["sampler"]
    startup_trials: int = Field(8, ge=1, le=200)
    compare_grid: bool = True


class ReportRequest(RunRequest):
    """绩效报告：复用单次回测参数，额外指定渲染引擎。

    默认 ``builtin``（纯标准库自包含渲染，零绘图依赖）；
    ``auto`` / ``quantstats`` 在开启 ``FINHUB_QUANTSTATS_ENABLED`` 且已安装时尝试 quantstats，
    否则自动回退内置自包含渲染。
    """

    engine: str = "builtin"
    title: str | None = None
    max_trades: int = Field(200, ge=1, le=2000)


def _capabilities() -> dict[str, Any]:
    heavy_enabled = service.is_heavy_backtest_enabled()
    qs_enabled = service.is_quantstats_enabled()
    return {
        "heavy_backtest_enabled": heavy_enabled,
        "quantstats_enabled": qs_enabled,
        "heavy_backtest_note": (
            None
            if heavy_enabled
            else "当前为轻量生产模式（2C2G），已关闭在线参数高原与 TPE 寻优；请在本地开发机运行，或设置 FINHUB_HEAVY_BACKTEST_ENABLED=1 开启。"
        ),
    }


def _run_defaults() -> dict[str, Any]:
    return {
        **service.DEFAULT_RUN_PARAMS,
        "plateau": {
            **service.DEFAULT_PLATEAU_PARAMS,
            "stop_losses": list(service.DEFAULT_PLATEAU_PARAMS["stop_losses"]),
        },
        "min_bars_5m": service.MIN_BARS_5M,
        "daily_context_min": service.DAILY_CONTEXT_MIN,
        "data_note": DATA_NOTE,
    }


@router.get("/backtest5m/options")
def options() -> dict:
    """可用标的与默认参数；缓存缺失时返回空列表而不是让页面整体失败。"""
    defaults = _run_defaults()
    caps = _capabilities()
    status = data.database_status()
    if status["error"]:
        return {
            "ok": True,
            "data": {
                "codes": [],
                "defaults": defaults,
                "capabilities": caps,
                "cache_available": False,
                "cache_path": status["path"],
                "message": _cache_error_message(status),
            },
        }
    try:
        codes = data.code_coverage(min_bars=service.MIN_BARS_5M)
    except (data.IntradayDataError, ValueError) as exc:
        return {
            "ok": True,
            "data": {
                "codes": [],
                "defaults": defaults,
                "capabilities": caps,
                "cache_available": False,
                "cache_path": status["path"],
                "message": _cache_error_message(
                    {
                        **status,
                        "error": str(exc),
                    }
                ),
            },
        }
    message = None
    if not codes:
        message = _empty_codes_message(str(status["path"]))
    return {
        "ok": True,
        "data": {
            "codes": codes,
            "defaults": defaults,
            "capabilities": caps,
            "cache_available": bool(status["exists"] and not status["error"]),
            "cache_path": status["path"],
            "message": message,
        },
    }


@router.get("/backtest5m/trade-rules")
def trade_rules(code: str, price_limit_pct: float | None = None) -> dict:
    """解析标的板块交易规则；不读取 5 分钟缓存，供冒烟/调用方自检。

    ``price_limit_pct`` 缺省（``None``）表示按板块自动推导；显式 ``0`` 表示
    关闭涨跌停。该接口是 ``/run`` 响应中 ``resolved.price_limit_pct`` 的
    无行情依赖版本，因此可对本地未缓存的创业板/北交所代码做回归断言。
    """
    try:
        payload = service.resolve_trade_rules(
            code, {"price_limit_pct": price_limit_pct}
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


@router.post("/backtest5m/run")
def run(request: RunRequest) -> dict:
    """单次 5 分钟回测；响应回显解析后的 ``resolved`` 交易规则。"""
    try:
        payload = service.run_single(
            request.code, request.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


@router.post("/backtest5m/plateau")
def plateau(request: PlateauRequest) -> dict:
    """滚动窗口参数高原（K × 破网止损）。"""
    if not service.is_heavy_backtest_enabled():
        raise HTTPException(
            status_code=403,
            detail="当前环境已关闭在线参数高原/参数搜索（重计算），请在本地开发机运行或设置 FINHUB_HEAVY_BACKTEST_ENABLED=1",
        )
    params = request.model_dump(exclude_unset=True)
    if getattr(service.run_plateau, "_supports_result_cache", False):
        cached = service.peek_plateau_cache(request.code, params)
        if cached is not None:
            return {"ok": True, "data": cached}
    with _HEAVY_GATE.slot():
        try:
            payload = service.run_plateau(request.code, params)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


@router.post("/backtest5m/optimize")
def optimize(request: OptimizeRequest) -> dict:
    """参数搜索：样本内 TPE（缺 optuna 时退化为网格穷举），样本外验证。"""
    if not service.is_heavy_backtest_enabled():
        raise HTTPException(
            status_code=403,
            detail="当前环境已关闭在线参数高原/参数搜索（重计算），请在本地开发机运行或设置 FINHUB_HEAVY_BACKTEST_ENABLED=1",
        )
    params = request.model_dump(exclude_unset=True)
    if getattr(service.run_optimize, "_supports_result_cache", False):
        cached = service.peek_optimize_cache(request.code, params)
        if cached is not None:
            return {"ok": True, "data": cached}
    with _HEAVY_GATE.slot():
        try:
            payload = service.run_optimize(request.code, params)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


@router.post("/backtest5m/report")
def create_report(request: ReportRequest) -> dict:
    """生成绩效 HTML 报告：默认内置自包含渲染（零绘图依赖）。"""
    params = request.model_dump(
        exclude={"engine", "title", "max_trades"}, exclude_unset=True
    )
    try:
        result = service.run_single(request.code, params)
        payload = report.build_report(
            result,
            title=request.title,
            engine=request.engine,
            max_trades=request.max_trades,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


def _reports_dir() -> Path:
    try:
        base = data.cache_path().parent
    except Exception:  # pragma: no cover - cache_path 理论上不抛异常
        base = data.project_root() / "data"
    return (base / report.REPORT_DIR_NAME).resolve()


@router.get("/backtest5m/report/{file_name}", response_class=FileResponse)
def download_report(file_name: str) -> FileResponse:
    """下载/预览已生成的报告；文件名做白名单校验，防止路径穿越。"""
    name = (file_name or "").strip()
    if (
        not name
        or not name.lower().endswith(".html")
        or name.startswith(".")
        or Path(name).name != name
    ):
        raise HTTPException(status_code=400, detail="非法的报告文件名")
    base = _reports_dir()
    target = (base / name).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="非法的报告路径") from exc
    if not target.is_file():
        raise HTTPException(status_code=404, detail="报告不存在或已被清理")
    return FileResponse(target, media_type="text/html; charset=utf-8")
