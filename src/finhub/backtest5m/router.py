"""FastAPI 路由：独立 5 分钟回测 / 参数高原。

不 import ``finhub.api`` / ``finhub.services`` 等模块；由 app 挂载时加
``/api/v1`` 前缀。成功响应统一为 ``{"ok": true, "data": ...}``，参数或
数据问题返回 HTTP 400（HTTPException）。
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import data, report, service

router = APIRouter(tags=["backtest5m"])
_HEAVY_BACKTEST_LOCK = threading.Lock()

DATA_NOTE = (
    "5 分钟数据来自本地 SQLite 缓存（data/intraday.sqlite3，可用 "
    "FINHUB_INTRADAY_CACHE 覆盖）；长历史通常仅 600000/601398/002026/"
    "002541/300888 覆盖，其他标的可能不足 2000 根。"
)


class RunRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=16)
    capital: float = 100_000.0
    fee: float = 0.025
    min_fee: float = 5.0
    k: float = 0.7
    stop_loss_pct: float = 5.0
    max_positions: int = 8
    slippage_pct: float = 0.05
    price_limit_pct: float = 9.9
    stamp_tax_pct: float | None = None
    transfer_fee_pct: float | None = None
    lower: float | None = None
    upper: float | None = None
    band_mode: str = "60d_hl"
    single_lot: bool = False
    auto_base_position: bool = False
    equity_granularity: str = "daily"
    start: str | None = None
    end: str | None = None


class PlateauRequest(BaseModel):
    code: str = Field(..., min_length=2, max_length=16)
    capital: float = 100_000.0
    fee: float = 0.025
    min_fee: float = 5.0
    k_start: float = 0.5
    k_end: float = 1.5
    k_step: float = 0.05
    stop_losses: list[float] = Field(default_factory=lambda: [0.0, 3.0, 5.0, 8.0])
    window_days: int = 126
    in_sample_ratio: float = 0.70
    final_blind_days: int = 63
    min_oos_days: int = 252
    primary_metric: str = "total_return_pct"
    slippage_pct: float = 0.05
    max_positions: int = 8
    price_limit_pct: float = 9.9
    stamp_tax_pct: float | None = None
    transfer_fee_pct: float | None = None
    lower: float | None = None
    upper: float | None = None
    band_mode: str = "60d_hl"
    single_lot: bool = False
    auto_base_position: bool = False
    sampler: str = "tpe"
    n_trials: int = Field(24, ge=1, le=500)
    seed: int = Field(42, ge=0)
    startup_trials: int = Field(8, ge=1, le=200)
    start: str | None = None
    end: str | None = None


class OptimizeRequest(BaseModel):
    """参数搜索：样本内 TPE / 网格穷举，样本外验证。"""

    code: str = Field(..., min_length=2, max_length=16)
    capital: float = 100_000.0
    fee: float = 0.025
    min_fee: float = 5.0
    k_start: float = 0.5
    k_end: float = 1.5
    k_step: float = 0.05
    stop_losses: list[float] = Field(default_factory=lambda: [0.0, 3.0, 5.0, 8.0])
    in_sample_ratio: float = 0.70
    min_oos_days: int = 126
    primary_metric: str = "total_return_pct"
    slippage_pct: float = 0.05
    max_positions: int = 8
    price_limit_pct: float = 9.9
    stamp_tax_pct: float | None = None
    transfer_fee_pct: float | None = None
    lower: float | None = None
    upper: float | None = None
    band_mode: str = "60d_hl"
    single_lot: bool = False
    auto_base_position: bool = False
    n_trials: int = Field(40, ge=1, le=500)
    seed: int = Field(42, ge=0)
    sampler: str = "tpe"
    startup_trials: int = Field(8, ge=1, le=200)
    compare_grid: bool = True
    start: str | None = None
    end: str | None = None


class ReportRequest(RunRequest):
    """绩效报告：复用单次回测参数，额外指定渲染引擎。

    ``auto`` 优先 quantstats（HTML 自带回撤曲线与月度热力），
    未安装或生成失败时自动回退内置自包含渲染。
    """

    engine: str = "auto"
    title: str | None = None
    max_trades: int = Field(200, ge=1, le=2000)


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
    status = data.database_status()
    if status["error"]:
        return {
            "ok": True,
            "data": {
                "codes": [],
                "defaults": defaults,
                "cache_available": False,
                "cache_path": status["path"],
                "message": status["error"],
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
                "cache_available": False,
                "cache_path": status["path"],
                "message": str(exc),
            },
        }
    message = None
    if not codes:
        message = (
            f"缓存中没有 5 分钟 bar 数达到 {service.MIN_BARS_5M} 的标的；"
            "请补充 intraday.sqlite3 或检查 FINHUB_INTRADAY_CACHE。"
        )
    return {
        "ok": True,
        "data": {
            "codes": codes,
            "defaults": defaults,
            "cache_available": bool(status["exists"] and not status["error"]),
            "cache_path": status["path"],
            "message": message,
        },
    }


@router.post("/backtest5m/run")
def run(request: RunRequest) -> dict:
    """单次 5 分钟回测。"""
    try:
        payload = service.run_single(request.code, request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "data": payload}


@router.post("/backtest5m/plateau")
def plateau(request: PlateauRequest) -> dict:
    """滚动窗口参数高原（K × 破网止损）。"""
    if not _HEAVY_BACKTEST_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成",
        )
    try:
        payload = service.run_plateau(request.code, request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _HEAVY_BACKTEST_LOCK.release()
    return {"ok": True, "data": payload}


@router.post("/backtest5m/optimize")
def optimize(request: OptimizeRequest) -> dict:
    """参数搜索：样本内 TPE（缺 optuna 时退化为网格穷举），样本外验证。"""
    if not _HEAVY_BACKTEST_LOCK.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成",
        )
    try:
        payload = service.run_optimize(request.code, request.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        _HEAVY_BACKTEST_LOCK.release()
    return {"ok": True, "data": payload}


@router.post("/backtest5m/report")
def create_report(request: ReportRequest) -> dict:
    """生成绩效 HTML 报告：默认内置自包含渲染，quantstats 可用时优先。"""
    params = request.model_dump(exclude={"engine", "title", "max_trades"})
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
