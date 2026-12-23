"""API routes for finhub × Juejin funnel worker and unified dashboard."""
from __future__ import annotations

import hmac
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ...config import get_settings
from ...db.repositories import Repos
from ...services import juejin_funnel
from ..deps import get_repos
from ..helpers import envelope

log = logging.getLogger(__name__)

router = APIRouter(prefix="/juejin", tags=["juejin"])

MAX_WORKER_BODY_BYTES = 5 * 1024 * 1024
SIM_STALE_HOURS = 36.0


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
    batch = repos.juejin.get_next_pending_batch(batch_id=batch_id)
    return envelope({"batch": batch})


@router.post("/worker/batches/{batch_id}/claim", dependencies=[Depends(require_worker_token)])
def worker_claim_batch(
    batch_id: str,
    req: ClaimBatchRequest,
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = repos.juejin.claim_batch(batch_id, req.worker_host)
    if not batch:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    return envelope({"batch": batch})


@router.post("/worker/batches/{batch_id}/results", dependencies=[Depends(require_worker_token)])
def worker_submit_result(
    batch_id: str,
    req: CandidateResultPayload,
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = repos.juejin.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")
    saved = repos.juejin.upsert_candidate_result(batch_id, req.model_dump())
    return envelope({"item": saved})


@router.post("/worker/batches/{batch_id}/complete", dependencies=[Depends(require_worker_token)])
def worker_complete_batch(
    batch_id: str,
    req: CompleteBatchRequest,
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = repos.juejin.complete_batch(batch_id, status=req.status, error=req.error)
    if not batch:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")

    paper_stats: dict[str, Any] | None = None
    try:
        paper_stats = juejin_funnel.refresh_paper_track(repos)
    except Exception as exc:  # noqa: BLE001 - 复盘异常不阻断批次完成
        log.warning("refresh_paper_track failed after batch %s: %s", batch_id, exc)

    notify_res: dict[str, Any] | None = None
    if req.notify:
        try:
            notify_res = juejin_funnel.send_juejin_weekly_notify(repos, batch_id)
        except Exception as exc:  # noqa: BLE001 - 推送失败不阻断落库
            log.warning("juejin notify failed for batch %s: %s", batch_id, exc)
            notify_res = {"ok": False, "error": str(exc)}

    return envelope({"batch": batch, "paper_track": paper_stats, "notify": notify_res})


@router.post("/worker/sim-snapshot", dependencies=[Depends(require_worker_token)])
def worker_submit_sim_snapshot(
    req: SimSnapshotPayload,
    repos: Repos = Depends(get_repos),
) -> dict:
    saved = repos.juejin.upsert_sim_snapshot(req.model_dump())
    return envelope({"snapshot": saved})


# ---------------------------------------------------------------- 看板只读接口

@router.get("/batches")
def list_juejin_batches(
    limit: int = Query(20, ge=1, le=100),
    repos: Repos = Depends(get_repos),
) -> dict:
    items = repos.juejin.list_batches(limit=limit)
    return envelope({"items": items, "total": len(items)})


@router.get("/batches/{batch_id}")
def get_juejin_batch_detail(
    batch_id: str,
    asset: str | None = Query(None),
    repos: Repos = Depends(get_repos),
) -> dict:
    batch = repos.juejin.get_batch(batch_id)
    if not batch:
        raise HTTPException(status_code=404, detail=f"未找到批次 {batch_id}")

    asset_filter = asset if asset in ("stock", "etf", "cb") else None
    results = repos.juejin.list_candidate_results(batch_id, asset=asset_filter, include_series=False)
    streaks = repos.juejin.recent_recommendation_streaks(batch_id, window_batches=4)
    for r in results:
        r["streak_4w"] = streaks.get(r["code"], 0)

    s1 = batch.get("stage1_summary") or {}
    recommended = [r for r in results if r.get("recommended")]
    adj_returns = []
    for r in recommended:
        best = (r.get("attribution") or {}).get("best_300s") or {}
        val = best.get("adjusted_total_return_pct")
        if isinstance(val, (int, float)):
            adj_returns.append(float(val))

    calibration_pairs = []
    for r in results:
        best = (r.get("attribution") or {}).get("best_300s") or {}
        s2_ret = best.get("adjusted_total_return_pct")
        s1_ret = r.get("stage1_return_pct")
        if isinstance(s1_ret, (int, float)) and isinstance(s2_ret, (int, float)):
            calibration_pairs.append(
                {
                    "code": r["code"],
                    "name": r.get("name"),
                    "asset": r["asset"],
                    "stage1_return_pct": s1_ret,
                    "stage2_return_pct": s2_ret,
                    "diff_pct": round(float(s2_ret) - float(s1_ret), 2),
                }
            )

    funnel_stats = {
        "screened_count": int(s1.get("screened_count") or 0),
        "evaluated_count": int(s1.get("evaluated_count") or 0),
        "promoted_count": len(batch.get("candidates") or []),
        "completed_count": len(results),
        "recommended_count": len(recommended),
        "avg_recommended_return_pct": (
            round(sum(adj_returns) / len(adj_returns), 2) if adj_returns else None
        ),
        "granularity_counts": s1.get("granularity_counts") or {},
    }
    return envelope(
        {
            "batch": batch,
            "results": results,
            "funnel_stats": funnel_stats,
            "calibration": calibration_pairs,
        },
        as_of=batch.get("finished_at") or batch.get("created_at"),
    )


@router.get("/batches/{batch_id}/candidates/{code}")
def get_juejin_candidate_detail(
    batch_id: str,
    code: str,
    repos: Repos = Depends(get_repos),
) -> dict:
    item = repos.juejin.get_candidate_result(batch_id, code)
    if not item:
        raise HTTPException(status_code=404, detail=f"未找到标的 {code} 在批次 {batch_id} 的结果")
    streaks = repos.juejin.recent_recommendation_streaks(batch_id, window_batches=4)
    item["streak_4w"] = streaks.get(item["code"], 0)
    return envelope({"item": item}, as_of=item.get("updated_at"))


@router.get("/paper-track")
def get_juejin_paper_track(
    horizon_weeks: int | None = Query(None),
    limit: int = Query(120, ge=1, le=500),
    repos: Repos = Depends(get_repos),
) -> dict:
    hw = horizon_weeks if horizon_weeks in (1, 4, 12) else None
    summary = repos.juejin.paper_track_summary()
    items = repos.juejin.list_paper_track(horizon_weeks=hw, limit=limit)
    return envelope({"summary": summary, "items": items})


def _is_snapshot_stale(updated_at: str | None) -> bool:
    if not updated_at:
        return True
    try:
        raw = str(updated_at).replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - dt.astimezone(timezone.utc)).total_seconds() / 3600.0
        return age_hours > SIM_STALE_HOURS
    except ValueError:
        return True


@router.get("/sim-status")
def get_juejin_sim_status(repos: Repos = Depends(get_repos)) -> dict:
    items = repos.juejin.list_sim_snapshots()
    for it in items:
        it["stale"] = _is_snapshot_stale(it.get("updated_at"))
    return envelope({"items": items, "total": len(items)})
