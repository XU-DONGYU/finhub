"""实盘网格账本 API（/api/v1/my-grids）。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from ...services import active_grid as ag_service
from ...services import ops as ops_service
from ..deps import Repos, get_repos
from ..helpers import client_host, envelope
from ..schemas import ActiveGridCreateRequest, ActiveGridUpdateRequest

router = APIRouter(tags=["my-grids"])


@router.get("/my-grids")
def list_my_grids(
    status: str | None = Query(None),
    repos: Repos = Depends(get_repos),
) -> dict:
    data = ag_service.list_grids_with_health(repos, status=status)
    return envelope(data, as_of=data.get("as_of"))


@router.post("/my-grids")
def create_my_grid(
    req: ActiveGridCreateRequest,
    request: Request,
    repos: Repos = Depends(get_repos),
) -> dict:
    item = ag_service.create_grid(repos, req.model_dump())
    ops_service.record_audit(repos, client_host(request), "my_grid.create", {"id": item["id"], "code": item["code"]})
    return envelope({"item": item}, as_of=item.get("as_of"))


@router.patch("/my-grids/{grid_id}")
def update_my_grid(
    grid_id: int,
    req: ActiveGridUpdateRequest,
    request: Request,
    repos: Repos = Depends(get_repos),
) -> dict:
    patch = req.model_dump(exclude_unset=True)
    item = ag_service.update_grid(repos, grid_id, patch)
    ops_service.record_audit(repos, client_host(request), "my_grid.update", {"id": grid_id, "fields": sorted(patch.keys())})
    return envelope({"item": item}, as_of=item.get("as_of"))


@router.delete("/my-grids/{grid_id}")
def delete_my_grid(
    grid_id: int,
    request: Request,
    repos: Repos = Depends(get_repos),
) -> dict:
    res = ag_service.delete_grid(repos, grid_id)
    ops_service.record_audit(repos, client_host(request), "my_grid.delete", {"id": grid_id})
    return envelope(res)
