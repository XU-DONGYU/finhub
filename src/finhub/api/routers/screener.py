"""网格筛选 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response

from ...services import screening
from ..deps import Repos, get_repos
from ..helpers import envelope

router = APIRouter(tags=["screener"])


@router.get("/screener/assets")
def assets(repos: Repos = Depends(get_repos)) -> dict:
    return envelope(screening.assets_overview(repos))


@router.get("/screener/export")
def export(asset: str = Query("stock"), only_pass: bool = Query(True),
           q: str = Query("", max_length=40), sort: str = Query("score"),
           order: str = Query("desc"), repos: Repos = Depends(get_repos)) -> Response:
    content, filename = screening.export_items_csv(
        repos, asset, only_pass=only_pass, q=q, sort=sort, order=order,
    )
    return Response(content=content, media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/screener/items")
def items(asset: str = Query("stock"), only_pass: bool = Query(True),
          q: str = Query("", max_length=40), sort: str = Query("score"),
          order: str = Query("desc"), page: int = Query(1, ge=1),
          page_size: int = Query(50, ge=10, le=200),
          min_score: float | None = Query(None, ge=0, le=100),
          waterline: str | None = Query(None),
          repos: Repos = Depends(get_repos)) -> dict:
    data = screening.list_items_payload(
        repos,
        asset,
        only_pass=only_pass,
        q=q,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
        min_score=min_score,
        waterline=waterline,
    )
    return envelope(data, as_of=data.get("as_of"))


@router.get("/screener/items/{asset}/{code}")
def detail(asset: str, code: str, repos: Repos = Depends(get_repos)) -> dict:
    asset = screening.validate_asset(asset)
    data = screening.detail(repos, asset, code)
    return envelope(data, as_of=(data.get("item") or {}).get("as_of"))
