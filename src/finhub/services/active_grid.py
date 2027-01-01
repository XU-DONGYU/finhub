"""实盘网格账本服务：CRUD、代码规范化、本地行情与体检聚合。"""
from __future__ import annotations

from typing import Any

from ..core import active_grid as core_ag
from ..core import metrics_canonical
from ..db.repositories import Repos
from ..errors import NotFoundError, ValidationError
from ..parsing.symbols import infer_asset, normalize_code

VALID_STATUSES = ("active", "watch", "paused", "closed")
VALID_ASSETS = ("etf", "stock", "cb", "us_etf")


def _resolve_instrument_meta(repos: Repos, raw_code: str, asset: str | None) -> tuple[str, str, dict | None]:
    raw = (raw_code or "").strip()
    if not raw:
        raise ValidationError("代码不能为空")

    candidates = [asset] if asset in VALID_ASSETS else [infer_asset(raw), "etf", "stock", "cb", "us_etf"]
    seen: list[str] = []
    for a in candidates:
        if a and a not in seen:
            seen.append(a)

    norm_code = ""
    picked_asset = seen[0]
    first_err: ValidationError | None = None
    for a in seen:
        try:
            norm_code, _ex = normalize_code(raw, a)
            picked_asset = a
            break
        except ValidationError as exc:
            if first_err is None:
                first_err = exc
    if not norm_code:
        raise first_err or ValidationError(f"代码格式错误：{raw}")

    inst = None
    if asset in VALID_ASSETS:
        inst = repos.instrument.get(asset, norm_code)
    if inst is None:
        for a in (picked_asset, "etf", "stock", "cb", "us_etf"):
            found = repos.instrument.get(a, norm_code)
            if found is not None:
                inst = found
                picked_asset = a
                break
    return norm_code, picked_asset, inst


def _validate_bounds(lower: float, upper: float, step_pct: float, lot_shares: int, status: str) -> None:
    if lower <= 0:
        raise ValidationError("网格下沿必须大于 0")
    if upper <= lower:
        raise ValidationError("网格上沿必须严格大于下沿")
    if step_pct < 0.002 or step_pct > 0.25:
        raise ValidationError("格距比例必须在 0.2% ~ 25%（0.002 ~ 0.25）之间")
    if lot_shares < 10:
        raise ValidationError("每格股数不能少于 10")
    if status not in VALID_STATUSES:
        raise ValidationError(f"状态必须是 {VALID_STATUSES} 之一")


def create_grid(repos: Repos, payload: dict[str, Any], *, user_id: int | None = None) -> dict[str, Any]:
    raw_asset = payload.get("asset")
    code, asset, inst = _resolve_instrument_meta(repos, str(payload.get("code") or ""), raw_asset)
    name = str(payload.get("name") or "").strip() or (str(inst["name"]) if inst else "")
    status = str(payload.get("status") or "active").strip()
    lower = float(payload["lower_price"])
    upper = float(payload["upper_price"])
    step_pct = float(payload["step_pct"])
    lot_shares = int(payload.get("lot_shares") or (10 if asset == "cb" else 100))
    _validate_bounds(lower, upper, step_pct, lot_shares, status)

    row = repos.active_grid.create({
        "user_id": user_id,
        "code": code,
        "asset": asset,
        "name": name,
        "status": status,
        "lower_price": lower,
        "upper_price": upper,
        "step_pct": step_pct,
        "base_price": payload.get("base_price"),
        "lot_shares": lot_shares,
        "avg_cost": payload.get("avg_cost"),
        "note": str(payload.get("note") or "").strip(),
    })
    return evaluate_single_grid(repos, row)


def update_grid(repos: Repos, grid_id: int, payload: dict[str, Any], *, user_id: int | None = None) -> dict[str, Any]:
    existing = repos.active_grid.get(grid_id, user_id=user_id)
    if existing is None:
        raise NotFoundError(f"实盘网格 #{grid_id} 不存在")

    patch: dict[str, Any] = {}
    if "code" in payload and payload["code"] is not None:
        target_asset = payload.get("asset") or existing["asset"]
        code, asset, inst = _resolve_instrument_meta(repos, str(payload["code"]), target_asset)
        patch["code"] = code
        patch["asset"] = asset
        if "name" not in payload and inst and not existing.get("name"):
            patch["name"] = str(inst["name"])
    elif "asset" in payload and payload["asset"] is not None:
        if payload["asset"] not in VALID_ASSETS:
            raise ValidationError(f"asset 必须是 {VALID_ASSETS} 之一")
        patch["asset"] = payload["asset"]

    for key in ("name", "status", "lower_price", "upper_price", "step_pct", "base_price", "lot_shares", "avg_cost", "note"):
        if key in payload:
            val = payload[key]
            if key in ("name", "note") and val is not None:
                val = str(val).strip()
            patch[key] = val

    merged_lower = float(patch.get("lower_price", existing["lower_price"]))
    merged_upper = float(patch.get("upper_price", existing["upper_price"]))
    merged_step = float(patch.get("step_pct", existing["step_pct"]))
    merged_lots = int(patch.get("lot_shares", existing["lot_shares"]))
    merged_status = str(patch.get("status", existing["status"]))
    _validate_bounds(merged_lower, merged_upper, merged_step, merged_lots, merged_status)

    updated = repos.active_grid.update(grid_id, patch, user_id=user_id)
    if updated is None:
        raise NotFoundError(f"实盘网格 #{grid_id} 不存在")
    return evaluate_single_grid(repos, updated)


def delete_grid(repos: Repos, grid_id: int, *, user_id: int | None = None) -> dict[str, Any]:
    existing = repos.active_grid.get(grid_id, user_id=user_id)
    if existing is None:
        raise NotFoundError(f"实盘网格 #{grid_id} 不存在")
    deleted = repos.active_grid.delete(grid_id, user_id=user_id)
    if not deleted:
        raise NotFoundError(f"实盘网格 #{grid_id} 不存在")
    return {"id": int(grid_id), "deleted": True}


def _latest_market_snapshot(repos: Repos, grid: dict[str, Any]) -> dict[str, Any]:
    """只读本地 SQLite 行情与指标快照，毫秒级返回，不发起慢速网络请求。"""
    asset = str(grid.get("asset") or "etf")
    code = str(grid["code"])
    inst = repos.instrument.get(asset, code)
    if inst is None:
        for fallback_asset in VALID_ASSETS:
            if fallback_asset != asset:
                inst = repos.instrument.get(fallback_asset, code)
                if inst is not None:
                    asset = fallback_asset
                    break
    if inst is None:
        return {"close": None, "prev_close": None, "as_of": None, "adx": None, "atr_pct": None}

    iid = int(inst["id"])
    adjust = "none" if asset == "cb" else "qfq"
    bars = repos.bar.load(iid, days=2, adjust=adjust)
    metric = repos.metric.get(iid)

    close = None
    prev_close = None
    as_of = None
    if bars:
        latest = bars[-1]
        close = latest.get("close")
        as_of = latest.get("date")
        if len(bars) >= 2:
            prev_close = bars[-2].get("close")
        elif metric and metric.get("as_of") == as_of:
            prev_close = metric.get("prev_close")
    elif metric:
        close = metric.get("close")
        prev_close = metric.get("prev_close")
        as_of = metric.get("as_of")

    adx = metric.get("adx") if metric else None
    atr_pct = metrics_canonical.fraction_to_pct(metric.get("atr_pct"), digits=2) if metric else None
    return {
        "name": inst.get("name"),
        "close": close,
        "prev_close": prev_close,
        "as_of": as_of,
        "adx": adx,
        "atr_pct": atr_pct,
    }


def evaluate_single_grid(repos: Repos, grid: dict[str, Any]) -> dict[str, Any]:
    snap = _latest_market_snapshot(repos, grid)
    diag = core_ag.evaluate_grid_position(
        grid,
        close=snap["close"],
        prev_close=snap["prev_close"],
        adx=snap["adx"],
        atr_pct=snap["atr_pct"],
    )
    out = dict(grid)
    if not out.get("name") and snap.get("name"):
        out["name"] = snap["name"]
    out["as_of"] = snap["as_of"]
    out.update(diag)
    return out


def list_grids_with_health(
    repos: Repos,
    *,
    status: str | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    if status and status not in VALID_STATUSES:
        raise ValidationError(f"status 必须是 {VALID_STATUSES} 之一")
    all_rows = repos.active_grid.list(user_id=user_id)
    evaluated_all = [evaluate_single_grid(repos, row) for row in all_rows]

    counts = {
        "total": len(evaluated_all),
        "active": sum(1 for r in evaluated_all if r["status"] == "active"),
        "watch": sum(1 for r in evaluated_all if r["status"] == "watch"),
        "paused": sum(1 for r in evaluated_all if r["status"] == "paused"),
        "closed": sum(1 for r in evaluated_all if r["status"] == "closed"),
        "alert_count": sum(
            1
            for r in evaluated_all
            if r["status"] == "active" and r["health_status"] in ("BREAK_DOWN", "BREAK_UP", "TREND_RISK", "NEAR_LOW")
        ),
    }

    filtered = [r for r in evaluated_all if not status or r["status"] == status]
    filtered.sort(
        key=lambda r: (
            core_ag.STATUS_PRIORITY.get(r["status"], 9),
            -int(r.get("severity") or 0),
            -int(r["id"]),
        )
    )
    as_of = max((str(r["as_of"]) for r in filtered if r.get("as_of")), default=None)
    return {
        "items": filtered,
        "counts": counts,
        "as_of": as_of,
    }
