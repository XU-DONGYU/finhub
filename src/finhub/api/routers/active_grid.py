"""实盘网格账本 API（/api/v1/my-grids）。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

import os

from fastapi import APIRouter, Depends, Query, Request

from ...services import active_grid as ag_service
from ...services import daily_brief as daily_brief_service
from ...services import ops as ops_service
from ..deps import Repos, actor_label, get_current_user, get_repos
from ..helpers import envelope
from ..schemas import ActiveGridCreateRequest, ActiveGridUpdateRequest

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
    brief = daily_brief_service.build_daily_brief(
        repos,
        target_date=date,
        user_id=user.get("id"),
    )
    trade_date = str(brief["trade_date"])
    title = f"FinHub 盘后决策简报 ({trade_date})"
    template = daily_brief_service.choose_feishu_template(brief)
    text = daily_brief_service.format_daily_brief_markdown(brief, hub_url=hub_url)
    return envelope(
        {
            "title": title,
            "template": template,
            "trade_date": trade_date,
            "text": text,
            "brief": brief,
            "can_send_notify": user.get("role") == "root",
        },
        as_of=trade_date,
    )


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
