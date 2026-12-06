"""多标的低重叠 ETF 组合回测 API。"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from ...db.repositories import Repos
from ...services import portfolio
from ..deps import get_repos
from ..helpers import envelope
from ..schemas import PortfolioBacktestRequest

router = APIRouter(tags=["portfolio"])


@router.get("/portfolio/etf-options")
def etf_options(repos: Repos = Depends(get_repos)) -> dict:
    """可用追踪 ETF 列表、指数归属与最小历史窗口。"""
    data = portfolio.etf_options(repos)
    return envelope(data, as_of=data.get("weight_date"))


@router.post("/portfolio/backtest")
def backtest(req: PortfolioBacktestRequest, repos: Repos = Depends(get_repos)) -> dict:
    """2~3 只 ETF 组合联合回测 + 指数重叠诊断。"""
    data = portfolio.run_portfolio_backtest(
        repos,
        req.codes,
        weights=req.weights or None,
        capital=req.capital,
        fee_pct=req.fee_pct,
        min_fee=req.min_fee,
        stop_loss_pct=req.stop_loss_pct,
        init_position=req.init_position,
        backtest_days=req.backtest_days,
        history_days=req.history_days,
        spread_pct=req.spread_pct,
    )
    return envelope(data, as_of=data.get("as_of"), source="bar_daily:qfq+core.portfolio")
