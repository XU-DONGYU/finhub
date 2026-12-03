"""单票网格分析 / 参数扫描 / 行情 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...db.repositories import Repos
from ...errors import ValidationError
from ...parsing.symbols import infer_asset, normalize_code
from ...services import analysis, market
from ..deps import get_repos
from ..helpers import envelope
from ..schemas import GridAnalyzeRequest, SweepRequest

router = APIRouter(tags=["grid"])


@router.post("/grid/analyze")
def analyze(req: GridAnalyzeRequest, repos: Repos = Depends(get_repos)) -> dict:
    normalize_code(req.code, infer_asset(req.code))
    data = analysis.analyze(
        req.code, repos=repos, capital=req.capital, fee_pct=req.fee_pct,
        min_fee=req.min_fee, main_ratio=req.main_ratio,
        init_position=req.init_position, stop_loss_pct=req.stop_loss_pct,
    )
    return envelope(data, as_of=data.get("as_of"), source=data.get("source"))


@router.post("/grid/sweep")
def sweep(req: SweepRequest, repos: Repos = Depends(get_repos)) -> dict:
    normalize_code(req.code, infer_asset(req.code))
    data = analysis.sweep(
        req.code, repos=repos, capital=req.capital, fee_pct=req.fee_pct,
        min_fee=req.min_fee, history_days=req.history_days, calib_days=req.calib_days,
        test_days=req.test_days, step=req.step, gap_scales=req.gap_scales,
        stop_losses=req.stop_losses, init_positions=req.init_positions, metric=req.metric,
    )
    return envelope(data, as_of=None)


@router.get("/market/quote")
def quote(code: str = Query(..., min_length=2, max_length=12),
          asset: str = Query("stock"), repos: Repos = Depends(get_repos)) -> dict:
    if asset not in ("stock", "etf", "cb", "us_etf", "index"):
        raise ValidationError("asset 不合法")
    data = market.fetch_quote(code, asset, repos)
    return envelope(data, as_of=data.get("ts"), source=data.get("source"))


@router.get("/market/bars")
def bars(code: str = Query(..., min_length=2, max_length=12),
         days: int = Query(250, ge=5, le=1000), asset: str = Query("stock"),
         repos: Repos = Depends(get_repos)) -> dict:
    if asset not in ("stock", "etf", "cb", "us_etf", "index"):
        raise ValidationError("asset 不合法")
    data = market.fetch_bars(code, days, asset, repos=repos, prefer_live=False)
    return envelope({"code": code, "bars": data}, as_of=(data[-1]["date"] if data else None))
