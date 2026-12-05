"""首页聚合与健康检查。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...db.connection import Database
from ...db.repositories import Repos
from ...services import market as market_service
from ...services import ops as ops_service
from ..deps import get_db, get_repos
from ..helpers import envelope

router = APIRouter(tags=["overview"])


@router.get("/health")
def health(repos: Repos = Depends(get_repos), db: Database = Depends(get_db)) -> dict:
    return envelope(ops_service.health(repos, db))


@router.get("/overview")
def overview(repos: Repos = Depends(get_repos)) -> dict:
    return envelope(ops_service.overview(repos))


@router.get("/compare")
def market_compare(
    start: str | None = None,
    end: str | None = None,
    repos: Repos = Depends(get_repos),
) -> dict:
    data = market_service.compare_market(repos, start=start, end=end)
    return envelope(data, as_of=data.get("effective_to"), source="local_db")
