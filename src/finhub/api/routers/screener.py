"""网格筛选 API。"""
from __future__ import annotations

import csv
import io

from fastapi import APIRouter, Depends, Query, Response

from ...core import screen_config
from ...db.repositories import Repos
from ...errors import ValidationError
from ...services import screening
from ..deps import get_repos
from ..helpers import envelope, paginate

router = APIRouter(tags=["screener"])


def _asset(asset: str) -> str:
    if asset not in screen_config.ASSETS:
        raise ValidationError(f"asset 必须是 {screen_config.ASSETS} 之一")
    return asset


def _waterline(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned not in ("low", "not_high"):
        raise ValidationError("价格水位筛选仅支持 low 或 not_high")
    return cleaned


@router.get("/screener/assets")
def assets(repos: Repos = Depends(get_repos)) -> dict:
    run = repos.screen.latest_run() or {}
    states = [repos.screen.state(a) for a in screen_config.ASSETS]
    as_of = max((s.get("as_of") for s in states if s and s.get("as_of")), default=None)
    return envelope({"run_id": run.get("id"), "has_run": screening.screen_has_run(repos),
                     "as_of": as_of, "assets": screening.asset_stats(repos)})


@router.get("/screener/export")
def export(asset: str = Query("stock"), only_pass: bool = Query(True),
           q: str = Query("", max_length=40), sort: str = Query("score"),
           order: str = Query("desc"), repos: Repos = Depends(get_repos)) -> Response:
    asset = _asset(asset)
    items = repos.screen.export_items(asset, only_pass=only_pass, q=q, sort=sort,
                                      order=order, limit=5000)
    fields = ["asset", "code", "name", "passed", "score", "grade", "as_of", "close",
              "change_pct", "vol_ann", "atr_pct", "amp20", "adf_p", "hurst", "half_life",
              "adx", "ch_width", "crossings", "slope_ann", "avg_amount", "turnover",
              "limit_ratio", "suspend_ratio"]
    if asset == "cb":
        fields += ["cb_price", "premium_rate", "pure_bond_value", "pure_bond_premium",
                   "double_low", "remain_years", "issue_scale", "rating", "redeem_days",
                   "redeem_need", "ytm"]
    fields += ["plan", "flags"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(fields)
    for it in items:
        writer.writerow([it.get(f) for f in fields])
    as_of = items[0].get("as_of") if items else "export"
    filename = f"finhub_screener_{asset}_{as_of}.csv"
    return Response(content="\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/screener/items")
def items(asset: str = Query("stock"), only_pass: bool = Query(True),
          q: str = Query("", max_length=40), sort: str = Query("score"),
          order: str = Query("desc"), page: int = Query(1, ge=1),
          page_size: int = Query(50, ge=10, le=200),
          min_score: float | None = Query(None, ge=0, le=100),
          waterline: str | None = Query(None),
          repos: Repos = Depends(get_repos)) -> dict:
    asset = _asset(asset)
    wl = _waterline(waterline)
    total, rows = repos.screen.list_items(
        asset, only_pass=only_pass, q=q, sort=sort, order=order,
        page=page, page_size=page_size, min_score=min_score, waterline=wl)
    state = repos.screen.state(asset) or {}
    data = {
        "asset": asset, "label": screen_config.ASSET_LABELS[asset],
        "run_id": state.get("run_id"), "has_run": screening.screen_has_run(repos),
        "as_of": state.get("as_of"),
        "items": rows, **paginate(total, page, page_size),
    }
    return envelope(data, as_of=state.get("as_of"))


@router.get("/screener/items/{asset}/{code}")
def detail(asset: str, code: str, repos: Repos = Depends(get_repos)) -> dict:
    asset = _asset(asset)
    data = screening.detail(repos, asset, code)
    return envelope(data, as_of=(data.get("item") or {}).get("as_of"))
