"""API routes for finhub × Juejin funnel worker and unified dashboard."""
from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...config import get_settings
from ...services import juejin_funnel
from ..deps import Repos, get_repos
from ..helpers import envelope

router = APIRouter(prefix="/juejin", tags=["juejin"])

MAX_WORKER_BODY_BYTES = 5 * 1024 * 1024
SIM_STALE_HOURS = juejin_funnel.SIM_STALE_HOURS


def require_worker_token(request: Request) -> None:
    """Validate Outbound Worker Bearer token with constant-time comparison."""
    expected = (get_settings().juejin_worker_token or "").strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="掘金 Worker 接口未配置 FINHUB_JUEJIN_WORKER_TOKEN，已拒绝访问",
        )
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_WORKER_BODY_BYTES:
                raise HTTPException(status_code=413, detail="请求体超过 5MB 上限")
        except ValueError:
            raise HTTPException(status_code=400, detail="非法的 Content-Length") from None

    auth = (request.headers.get("authorization") or "").strip()
    prefix = "Bearer "
    if not auth.startswith(prefix):
        raise HTTPException(status_code=401, detail="缺少 Bearer 鉴权令牌")
    provided = auth[len(prefix) :].strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Worker 鉴权令牌无效")


class ClaimBatchRequest(BaseModel):
    worker_host: str = Field(..., min_length=1, max_length=120)


class CandidateResultPayload(BaseModel):
    code: str = Field(..., min_length=2, max_length=24)
    asset: str = Field(..., pattern="^(stock|etf|cb)$")
    name: str | None = Field(None, max_length=80)
    stage1_rank: int | None = Field(None, ge=1, le=500)
    stage1_return_pct: float | None = None
    stage1_annual_pct: float | None = None
    stage1_mdd_pct: float | None = None
    stage1_granularity: str | None = Field(None, max_length=32)
    mdd_180d_pct: float | None = None
    adx_14: float | None = None
    best_strategy: str | None = Field(None, max_length=80)
    final_score: float | None = None
    recommended: bool = False
    reject_reasons: list[str] = Field(default_factory=list, max_length=20)
    ablation: list[dict[str, Any]] = Field(default_factory=list, max_length=30)
    attribution: dict[str, Any] = Field(default_factory=dict)
    equity_series: list[dict[str, Any]] = Field(default_factory=list, max_length=1500)


class CompleteBatchRequest(BaseModel):
    status: str = Field("completed", pattern="^(completed|partial|failed)$")
    error: str | None = Field(None, max_length=1000)
    notify: bool = True


class SimSnapshotPayload(BaseModel):
    strategy_key: str = Field(..., min_length=1, max_length=80)
    strategy_name: str = Field(..., min_length=1, max_length=160)
    worker_host: str | None = Field(None, max_length=120)
    as_of: str = Field(..., min_length=10, max_length=40)
    status: str = Field("idle", pattern="^(running|idle|warning|error)$")
    nav: float | None = None
    cash: float | None = None
    market_value: float | None = None
    daily_pnl: float | None = None
    total_return_pct: float | None = None
    positions: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    health: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------- Worker 写入接口（Bearer 鉴权）

@router.get("/worker/next-batch", dependencies=[Depends(require_worker_token)])
def worker_next_batch(
    batch_id: str | None = Query(None, max_length=32),
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = juejin_funnel.get_next_pending_batch(repos, batch_id=batch_id)
    return envelope({"batch": batch})


@router.get("/worker/recommended", dependencies=[Depends(require_worker_token)])
def worker_recommended(
    batch_id: str | None = Query(None, max_length=32),
    asset: str | None = Query(None),
    limit: int = Query(20, ge=1, le=100),
    repos: Repos = Depends(get_repos),
) -> dict:
    return envelope(
        juejin_funnel.get_worker_recommended(
            repos, batch_id=batch_id, asset=asset, limit=limit
        )
    )


@router.post("/worker/batches/{batch_id}/claim", dependencies=[Depends(require_worker_token)])
def worker_claim_batch(
    batch_id: str,
    req: ClaimBatchRequest,
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = juejin_funnel.claim_batch(repos, batch_id, req.worker_host)
    if not batch:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    return envelope({"batch": batch})


@router.post("/worker/batches/{batch_id}/results", dependencies=[Depends(require_worker_token)])
def worker_submit_result(
    batch_id: str,
    req: CandidateResultPayload,
    repos: Repos = Depends(get_repos),
) -> dict:
    saved = juejin_funnel.submit_candidate_result(repos, batch_id, req.model_dump())
    if not saved:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    return envelope({"item": saved})


@router.post("/worker/batches/{batch_id}/complete", dependencies=[Depends(require_worker_token)])
def worker_complete_batch(
    batch_id: str,
    req: CompleteBatchRequest,
    repos: Repos = Depends(get_repos),
) -> dict:
    result = juejin_funnel.complete_batch(
        repos,
        batch_id,
        status=req.status,
        error=req.error,
        send_notify=req.notify,
    )
    if not result:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    return envelope(result)


@router.post("/worker/sim-snapshot", dependencies=[Depends(require_worker_token)])
def worker_submit_sim_snapshot(
    req: SimSnapshotPayload,
    repos: Repos = Depends(get_repos),
) -> dict:
    saved = juejin_funnel.upsert_sim_snapshot(repos, req.model_dump())
    return envelope({"snapshot": saved})


@router.delete("/worker/sim-snapshot/{strategy_key}", dependencies=[Depends(require_worker_token)])
def worker_delete_sim_snapshot(
    strategy_key: str,
    repos: Repos = Depends(get_repos),
) -> dict:
    deleted = juejin_funnel.delete_sim_snapshot(repos, strategy_key)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到仿真槽位 {strategy_key}")
    return envelope({"strategy_key": strategy_key, "deleted": True})


# ---------------------------------------------------------------- 看板只读接口

@router.get("/batches")
def list_juejin_batches(
    limit: int = Query(20, ge=1, le=100),
    repos: Repos = Depends(get_repos),
) -> dict:
    items = juejin_funnel.list_batches(repos, limit=limit)
    return envelope({"items": items, "total": len(items)})


@router.get("/batches/{batch_id}")
def get_juejin_batch_detail(
    batch_id: str,
    asset: str | None = Query(None),
    repos: Repos = Depends(get_repos),
) -> dict:
    detail = juejin_funnel.get_batch_detail(repos, batch_id, asset=asset)
    if not detail:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    batch = detail["batch"]
    return envelope(detail, as_of=batch.get("finished_at") or batch.get("created_at"))


@router.get("/batches/{batch_id}/candidates/{code}")
def get_juejin_candidate_detail(
    batch_id: str,
    code: str,
    repos: Repos = Depends(get_repos),
) -> dict:
    item = juejin_funnel.get_candidate_detail(repos, batch_id, code)
    if not item:
        raise HTTPException(status_code=404, detail=f"未找到标的 {code} 在批次 {batch_id} 的结果")
    return envelope({"item": item}, as_of=item.get("updated_at"))


@router.get("/paper-track")
def get_juejin_paper_track(
    horizon_weeks: int | None = Query(None),
    limit: int = Query(120, ge=1, le=500),
    repos: Repos = Depends(get_repos),
) -> dict:
    return envelope(juejin_funnel.get_paper_track(repos, horizon_weeks=horizon_weeks, limit=limit))


@router.get("/sim-status")
def get_juejin_sim_status(repos: Repos = Depends(get_repos)) -> dict:
    return envelope(juejin_funnel.list_sim_snapshots_with_staleness(repos))
