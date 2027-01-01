"""实盘网格账本 API（/api/v1/my-grids）。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

import os

from fastapi import APIRouter, Body, Depends, Query, Request

from ...services import active_grid as ag_service
from ...services import daily_brief as daily_brief_service
from ...services import ops as ops_service
from ...services import user_notify
from ..deps import Repos, actor_label, get_current_user, get_repos
from ..helpers import envelope
from ..schemas import ActiveGridCreateRequest, ActiveGridUpdateRequest, DailyNotifySendRequest

router = APIRouter(tags=["my-grids"])


@router.get("/my-grids")
def list_my_grids(
    status: str | None = Query(None),
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    data = ag_service.list_grids_with_health(repos, status=status, user_id=user.get("id"))
    return envelope(data, as_of=data.get("as_of"))


@router.get("/my-grids/brief")
def get_my_grid_brief(
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    is_root = user.get("role") == "root"
    brief = daily_brief_service.build_daily_brief(
        repos,
        target_date=date,
        user_id=user.get("id"),
        include_ops_alerts=is_root,
    )
    trade_date = str(brief["trade_date"])
    title = f"FinHub 盘后决策简报 ({trade_date})"
    template = daily_brief_service.choose_feishu_template(brief)
    text = daily_brief_service.format_daily_brief_markdown(
        brief,
        hub_url=hub_url,
        include_ops_alerts=is_root,
    )
    ns = user_notify.get_user_notify_settings(repos, user)
    already_sent = daily_brief_service.has_daily_notify_sent(
        repos,
        trade_date,
        user_id=user.get("id"),
    )
    return envelope(
        {
            "title": title,
            "template": template,
            "trade_date": trade_date,
            "text": text,
            "brief": brief,
            "has_webhook": ns["has_effective_webhook"],
            "already_sent": already_sent,
            "can_send_notify": ns["has_effective_webhook"],
        },
        as_of=trade_date,
    )


@router.post("/my-grids/brief/send")
def send_my_grid_brief(
    request: Request,
    req: DailyNotifySendRequest | None = Body(default=None),
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    force = bool(req.force) if req else False
    target_date = req.date if req else None
    result = user_notify.send_own_daily_brief(
        repos,
        user,
        force=force,
        target_date=target_date,
        hub_url=hub_url,
    )
    ops_service.record_audit(
        repos,
        actor_label(request, user),
        "my_grid.brief.send",
        {
            "ok": result.get("ok"),
            "skipped": result.get("skipped"),
            "trade_date": result.get("trade_date"),
        },
    )
    return envelope(result)


@router.post("/my-grids")
def create_my_grid(
    req: ActiveGridCreateRequest,
    request: Request,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    item = ag_service.create_grid(repos, req.model_dump(), user_id=user.get("id"))
    ops_service.record_audit(repos, actor_label(request, user), "my_grid.create", {"id": item["id"], "code": item["code"]})
    return envelope({"item": item}, as_of=item.get("as_of"))


@router.patch("/my-grids/{grid_id}")
def update_my_grid(
    grid_id: int,
    req: ActiveGridUpdateRequest,
    request: Request,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    patch = req.model_dump(exclude_unset=True)
    item = ag_service.update_grid(repos, grid_id, patch, user_id=user.get("id"))
    ops_service.record_audit(repos, actor_label(request, user), "my_grid.update", {"id": grid_id, "fields": sorted(patch.keys())})
    return envelope({"item": item}, as_of=item.get("as_of"))


@router.delete("/my-grids/{grid_id}")
def delete_my_grid(
    grid_id: int,
    request: Request,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    res = ag_service.delete_grid(repos, grid_id, user_id=user.get("id"))
    ops_service.record_audit(repos, actor_label(request, user), "my_grid.delete", {"id": grid_id})
    return envelope(res)
