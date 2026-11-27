"""主力追踪 API：ETF 申赎、信号、龙虎榜。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...db.repositories import Repos
from ...errors import ValidationError
from ...services import tracking
from ..deps import get_repos
from ..helpers import envelope

router = APIRouter(tags=["track"])


@router.get("/track/main-force")
def main_force(day: str | None = Query(None, alias="date"),
               days: int = Query(60, ge=5, le=250),
               repos: Repos = Depends(get_repos)) -> dict:
    data = tracking.main_force_payload(repos, day, days)
    return envelope(data, as_of=data.get("date"), source="etf_flow+fuyao")


@router.get("/track/etf/flow")
def etf_flow(day: str | None = Query(None, alias="date"),
             group: str | None = Query(None), repos: Repos = Depends(get_repos)) -> dict:
    data = tracking.flow_payload(repos, day, group)
    return envelope(data, as_of=data.get("date"), source="exchange+sse/szse")


@router.get("/track/etf/series")
def etf_series(days: int = Query(60, ge=5, le=250), repos: Repos = Depends(get_repos)) -> dict:
    data = tracking.flow_series(repos, days)
    return envelope(data, as_of=(data["dates"][-1] if data.get("dates") else None))


@router.get("/track/etf/signals")
def etf_signals(limit: int = Query(60, ge=1, le=250), repos: Repos = Depends(get_repos)) -> dict:
    data = tracking.signal_payload(repos, limit)
    return envelope({"items": data}, as_of=(data[0]["date"] if data else None))


@router.get("/track/dragon-tiger")
def dragon_tiger(day: str | None = Query(None, alias="date"),
                 board_type: str = Query("all"), repos: Repos = Depends(get_repos)) -> dict:
    if board_type not in ("all", "org", "hot_money"):
        raise ValidationError("board_type 必须是 all / org / hot_money")
    data = tracking.dragon_tiger_payload(repos, day, board_type)
    return envelope(data, as_of=data.get("trade_date"), source="fuyao")
