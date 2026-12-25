"""主力追踪 - 龙虎榜领域：多榜同步、载荷读取、条目规范化与机构/游资席位合并。"""
from __future__ import annotations

from typing import Any

from ..db.repositories import Repos
from ..errors import DataUnavailableError
from ..runtime import get_registry


def dragon_tiger_sync(
    repos: Repos,
    trade_date: str | None = None,
    board_type: str = "all",
    *,
    registry: Any | None = None,
) -> dict:
    reg = registry or get_registry()
    types = ("all", "org", "hot_money") if board_type == "all" else (board_type,)
    out: list[dict] = []
    for bt in types:
        data = reg.dragon_tiger(trade_date, bt)
        d = data.get("trade_date") if isinstance(data, dict) else None
        if not d:
            continue
        repos.track.save_dragon_tiger(d, bt, data)
        out.append({"trade_date": d, "board_type": bt,
                    "stock_count": data.get("stock_count"), "count": data.get("count")})
    if not out:
        raise DataUnavailableError("龙虎榜返回为空")
    repos.ops.set_source(
        "fuyao",
        "浮摇数据 (fuyao)",
        kind="market",
        data_date=out[0]["trade_date"],
        ok=True,
    )
    return {"items": out, **out[0]}


def dragon_tiger_payload(repos: Repos, trade_date: str | None = None,
                         board_type: str = "all") -> dict:
    data = repos.track.dragon_tiger(trade_date, board_type) or {}
    dates = repos.track.dragon_tiger_dates()
    return {
        "trade_date": data.get("trade_date") or (dates[0] if dates else None),
        "board_type": board_type,
        "count": data.get("count") or 0,
        "stock_count": data.get("stock_count") or 0,
        "items": data.get("stock_items") or data.get("items") or [],
        "hot_money_items": data.get("hot_money_items") or data.get("hot_money") or [],
        "dates": dates,
    }


def _dt_item_code(item: dict[str, Any]) -> str:
    raw = item.get("code") or item.get("ticker") or ""
    if not raw and item.get("thscode"):
        raw = str(item["thscode"]).split(".")[0]
    return str(raw).strip()


def _dt_item_net_buy(item: dict[str, Any]) -> float | None:
    for key in ("net_buy", "net_value"):
        val = item.get(key)
        if val is not None and val != "":
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return None


def _dt_item_change_pct(item: dict[str, Any]) -> float | None:
    if item.get("change_pct") is not None:
        try:
            return float(item["change_pct"])
        except (TypeError, ValueError):
            return None
    if item.get("change") is not None:
        try:
            val = float(item["change"])
            return round(val * 100.0 if abs(val) <= 1.0 else val, 2)
        except (TypeError, ValueError):
            return None
    return None


def _normalize_dt_item(item: dict[str, Any], code: str) -> dict[str, Any]:
    net_buy = _dt_item_net_buy(item)
    return {
        **item,
        "code": code,
        "name": str(item.get("name") or "").strip(),
        "change_pct": _dt_item_change_pct(item),
        "net_buy": net_buy if net_buy is not None else 0.0,
        "org_net_buy": item.get("org_net_buy"),
        "hot_money_net_buy": item.get("hot_money_net_buy"),
        "reason": item.get("reason") or item.get("limit_reason") or "",
    }


def _merge_dragon_tiger_day(repos: Repos, day: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """合并单日龙虎榜 all / org / hot_money 榜单，补全机构席位与游资席位净买字段。"""
    raw_all = repos.track.dragon_tiger(day, "all") or {}
    raw_org = repos.track.dragon_tiger(day, "org") or {}
    raw_hm = repos.track.dragon_tiger(day, "hot_money") or {}

    by_code: dict[str, dict[str, Any]] = {}
    for item in raw_all.get("stock_items") or raw_all.get("items") or []:
        if not isinstance(item, dict):
            continue
        code = _dt_item_code(item)
        if not code:
            continue
        by_code[code] = _normalize_dt_item(item, code)

    for board_raw, field_name in ((raw_org, "org_net_buy"), (raw_hm, "hot_money_net_buy")):
        for item in board_raw.get("stock_items") or board_raw.get("items") or []:
            if not isinstance(item, dict):
                continue
            code = _dt_item_code(item)
            val = _dt_item_net_buy(item)
            if not code or val is None:
                continue
            existing = by_code.get(code)
            if existing is None:
                norm = _normalize_dt_item(item, code)
                norm[field_name] = val
                by_code[code] = norm
            elif existing.get(field_name) is None or (existing.get(field_name) == 0 and val != 0):
                existing[field_name] = val

    merged: list[dict[str, Any]] = []
    for entry in by_code.values():
        if entry.get("org_net_buy") is None:
            entry["org_net_buy"] = 0.0
        if entry.get("hot_money_net_buy") is None:
            entry["hot_money_net_buy"] = 0.0
        merged.append(entry)

    hm_items = (
        raw_hm.get("hot_money_items")
        or raw_hm.get("hot_money")
        or raw_all.get("hot_money_items")
        or raw_all.get("hot_money")
        or []
    )
    return merged, list(hm_items)
