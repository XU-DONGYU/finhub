"""指数重叠 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...db.repositories import Repos
from ...errors import ValidationError
from ...services import tracking
from ..deps import get_repos
from ..helpers import envelope

router = APIRouter(tags=["overlap"])


@router.get("/overlap/indices")
def indices(repos: Repos = Depends(get_repos)) -> dict:
    return envelope(tracking.overlap_indices(repos))


@router.get("/overlap/pairs")
def pairs(a: str = Query(..., min_length=6, max_length=6),
          b: str = Query(..., min_length=6, max_length=6),
          weight_date: str | None = Query(None),
          repos: Repos = Depends(get_repos)) -> dict:
    if a == b:
        raise ValidationError("A/B 不能是同一指数")
    data = tracking.overlap_pair(repos, a, b, weight_date)
    return envelope(data, as_of=data.get("weight_date"))


@router.get("/overlap/matrix")
def matrix(mode: str = Query("smin"), weight_date: str | None = Query(None),
           repos: Repos = Depends(get_repos)) -> dict:
    if mode not in ("smin", "count", "jac"):
        raise ValidationError("mode 必须是 smin / count / jac")
    data = tracking.overlap_matrix(repos, mode, weight_date)
    return envelope(data, as_of=data.get("weight_date"))


@router.get("/overlap/members")
def members(a: str = Query(..., min_length=6, max_length=6),
            b: str = Query(..., min_length=6, max_length=6),
            belong: str = Query("both"), page: int = Query(1, ge=1),
            page_size: int = Query(50, ge=10, le=200),
            weight_date: str | None = Query(None),
            q: str | None = Query(None, max_length=32),
            repos: Repos = Depends(get_repos)) -> dict:
    if belong not in ("both", "a", "b", "all"):
        raise ValidationError("belong 必须是 both / a / b / all")
    data = tracking.overlap_members(repos, a, b, belong, page, page_size, weight_date, q=q)
    return envelope(data, as_of=data.get("weight_date"))
