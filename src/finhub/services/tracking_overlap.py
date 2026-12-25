"""主力追踪 - 指数重叠领域：成分权重同步、重叠矩阵/两两对比与成分股穿透。"""
from __future__ import annotations

import logging
from typing import Any

from ..core import overlap
from ..db.repositories import Repos
from ..errors import DataUnavailableError, NotFoundError
from ..sources import track_feeds

log = logging.getLogger(__name__)

INDEX_NAMES = {
    "000001": "上证综指",
    "000016": "上证50",
    "000300": "沪深300",
    "000510": "中证A500",
    "930050": "中证A50",
    "000905": "中证500",
    "000852": "中证1000",
    "932000": "中证2000",
    "000688": "科创50",
    "399006": "创业板指",
    "000922": "中证红利",
    "000932": "中证消费",
    "000933": "中证医药",
    "H30184": "全指半导",
    "930997": "新能源车",
    "399986": "中证银行",
    "399975": "证券公司",
}
MATRIX_CODES = (
    "000016", "000300", "000510", "930050",
    "000905", "000852", "932000", "000688",
    "399006", "000922", "000932", "000933",
    "H30184", "930997", "399986", "399975",
)


def sync_overlap_weights(
    repos: Repos,
    codes: tuple[str, ...] = MATRIX_CODES,
    *,
    session: Any | None = None,
    feeds: Any | None = None,
) -> dict:
    """从公开中证/国证接口补齐最新指数成分权重（单只失败跳过）。"""
    from ..sources.csindex import fetch_csi_index_weights

    active_feeds = feeds if feeds is not None else track_feeds
    updated: list[str] = []
    latest_date: str | None = None
    for code in codes:
        try:
            wdate: str | None = None
            rows: list = []
            if code == "399006":
                wdate, rows = active_feeds.fetch_cnindex_weights(code, session=session)
            else:
                wdate, rows = fetch_csi_index_weights(code, session=session)
                if (not wdate or not rows) and code.startswith("399"):
                    wdate, rows = active_feeds.fetch_cnindex_weights(code, session=session)
            if wdate and rows:
                repos.track.replace_index_weights(code, wdate, rows)
                updated.append(code)
                if latest_date is None or wdate > latest_date:
                    latest_date = wdate
        except Exception:  # noqa: BLE001
            log.debug("sync_overlap_weights skipped %s", code, exc_info=True)
    if updated and latest_date:
        repos.ops.set_source(
            "track:overlap_weight",
            "指数成分权重 (中证/国证)",
            kind="market",
            data_date=latest_date,
            ok=True,
        )
    return {"updated": updated, "count": len(updated), "latest_date": latest_date}


def rebuild_overlap(repos: Repos) -> dict:
    months = repos.track.weight_months()
    if not months:
        raise DataUnavailableError("没有指数权重数据")
    weight_date = months[-1]
    raw = repos.track.load_weights_as_of(weight_date)
    snaps: dict[str, overlap.Snap] = {}
    for code, node in raw.items():
        if not node["weights"]:
            continue
        snaps[code] = overlap.Snap(
            code=code, date=weight_date, weights=node["weights"],
            mv=node.get("mv") or None, ind=node.get("ind") or None,
            names=node.get("names") or {},
        )
    codes = [c for c in MATRIX_CODES if c in snaps]
    if len(codes) < 2:
        raise DataUnavailableError("指数权重不足，无法计算重叠")
    pairs = overlap.compute_pairs(snaps, codes, weight_date=weight_date)
    # count/jac 矩阵在 compute_matrix 内同时返回，拆成独立 mode 便于前端切换
    matrix = overlap.compute_matrix(snaps, pairs, codes, preserve_order=True)
    matrices = {
        "smin": {"codes": matrix["codes"], "values": matrix["smin"]},
        "count": {"codes": matrix["codes"], "values": matrix["count"]},
        "jac": {"codes": matrix["codes"], "values": matrix["jac"]},
    }
    repos.track.save_overlap(weight_date, pairs, matrices)
    repos.ops.set_meta("last_overlap", {"weight_date": weight_date, "pairs": len(pairs)})
    repos.ops.set_source("finhub:overlap", "指数重叠物化", kind="derived",
                         data_date=weight_date, ok=True)
    return {"weight_date": weight_date, "pairs": len(pairs), "codes": codes}


def overlap_indices(repos: Repos) -> dict:
    dates = repos.track.overlap_dates()
    weight_date = dates[0] if dates else None
    rows: list[dict] = []
    for code in ("000001", *MATRIX_CODES):
        rows.append({"code": code, "name": INDEX_NAMES.get(code, code),
                     "in_matrix": code in MATRIX_CODES})
    # 与 #/screener 的 has_run、#/track 的 has_sync 同口径：空库尚未同步指数
    # 权重时返回 false，让前端展示 #/ops 引导空态；pairs/matrix 仍保留原有
    # 404/503 契约，前端不得在 has_sync=false 时再请求它们。
    return {"has_sync": bool(dates), "weight_date": weight_date,
            "dates": dates, "indices": rows}


def _board_of(code: str) -> str:
    if code.startswith("68"):
        return "科创板"
    if code.startswith("30"):
        return "创业板"
    if code.startswith(("60", "688")):
        return "沪市主板"
    if code.startswith("00"):
        return "深市主板"
    return "北交所/其他"


def _board_dist(repos: Repos, weight_date: str, a: str, b: str) -> list[dict]:
    raw = repos.track.load_weights_as_of(weight_date)
    sa, sb = raw.get(a), raw.get(b)
    if not sa or not sb:
        return []
    A, B = set(sa["weights"]), set(sb["weights"])
    order = ["沪市主板", "深市主板", "创业板", "科创板", "北交所/其他"]
    counts = {k: {"board": k, "inter": 0, "only_a": 0, "only_b": 0} for k in order}
    for c in A & B:
        counts[_board_of(c)]["inter"] += 1
    for c in A - B:
        counts[_board_of(c)]["only_a"] += 1
    for c in B - A:
        counts[_board_of(c)]["only_b"] += 1
    return [counts[k] for k in order if (counts[k]["inter"] + counts[k]["only_a"] + counts[k]["only_b"]) > 0]


def overlap_pair(repos: Repos, a: str, b: str, weight_date: str | None = None) -> dict:
    dates = repos.track.overlap_dates()
    target = weight_date or (dates[0] if dates else None)
    if not target:
        raise DataUnavailableError("暂无指数重叠数据")
    pair = repos.track.overlap_pair(target, a, b)
    if not pair:
        raise NotFoundError(f"未找到 {a} / {b} 的重叠数据")
    pair["weight_date"] = target
    pair["metrics"] = {k: pair.get(k) for k in (
        "inter", "only_a", "only_b", "cov_a_b", "cov_b_a", "jaccard",
        "sigma_min", "cw_a_b", "cw_b_a", "mv_a_b", "mv_b_a")}
    pair["board_dist"] = _board_dist(repos, target, a, b)
    pair["narrative"] = overlap.narrative(pair, INDEX_NAMES)
    return pair


def overlap_matrix(repos: Repos, mode: str = "smin", weight_date: str | None = None) -> dict:
    dates = repos.track.overlap_dates()
    target = weight_date or (dates[0] if dates else None)
    if not target:
        raise DataUnavailableError("暂无指数重叠数据")
    payload = repos.track.overlap_matrix(target, mode)
    if not payload:
        raise NotFoundError("未找到该口径的矩阵")
    codes = payload.get("codes") or list(MATRIX_CODES)
    return {"weight_date": target, "mode": mode,
            "codes": [{"code": c, "name": INDEX_NAMES.get(c, c)} for c in codes],
            "values": payload.get("values", payload.get("smin", []))}


def overlap_members(repos: Repos, a: str, b: str, belong: str = "both",
                    page: int = 1, page_size: int = 50,
                    weight_date: str | None = None,
                    q: str | None = None) -> dict:
    dates = repos.track.overlap_dates()
    target = weight_date or (dates[0] if dates else None)
    if not target:
        raise DataUnavailableError("暂无指数重叠数据")
    raw = repos.track.load_weights_as_of(target)
    sa, sb = raw.get(a), raw.get(b)
    if not sa or not sb:
        raise NotFoundError("指数权重不存在")
    A, B = set(sa["weights"]), set(sb["weights"])
    if belong == "a":
        codes = sorted(A - B)
    elif belong == "b":
        codes = sorted(B - A)
    elif belong == "all":
        codes = sorted(A | B)
    else:
        codes = sorted(A & B)
    kw = (q or "").strip().lower()
    if kw:
        codes = [
            c for c in codes
            if kw in c.lower()
            or kw in (sa["names"].get(c) or sb["names"].get(c) or "").lower()
        ]
    total = len(codes)
    start = max(0, (page - 1) * page_size)
    page_codes = codes[start:start + page_size]
    items = []
    for c in page_codes:
        items.append({
            "code": c,
            "name": sa["names"].get(c) or sb["names"].get(c) or "",
            "in_a": c in A, "in_b": c in B,
        })
    return {"weight_date": target, "a": a, "b": b, "belong": belong,
            "total": total, "page": page, "page_size": page_size,
            "total_pages": (total + page_size - 1) // page_size, "items": items}
