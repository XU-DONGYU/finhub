"""主力追踪用例：ETF 申赎物化 + 指数重叠物化 + 龙虎榜。"""
from __future__ import annotations

import logging
from typing import Any

from ..api.deps import get_registry
from ..core import etf_flow, main_force, overlap
from ..db.repositories import Repos, now_iso
from ..errors import DataUnavailableError, NotFoundError

log = logging.getLogger(__name__)

GROUP_NAMES = {
    "000016": "上证50", "000300": "沪深300", "000510": "中证A500",
    "000688": "科创50", "000852": "中证1000", "000905": "中证500",
    "399006": "创业板",
}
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


def _etf_inputs(repos: Repos) -> tuple[list[etf_flow.EtfInput], dict[str, str]]:
    universe = repos.track.etf_universe()
    shares = repos.track.shares_by_instrument()
    navs = repos.track.navs("nav")
    closes = repos.track.navs("close")
    prelim = repos.track.prelim_days()
    names: dict[str, str] = {}
    etfs: list[etf_flow.EtfInput] = []
    for row in universe:
        iid = int(row["id"])
        if iid not in shares:
            continue
        group = row.get("group_id") or "000300"
        code = row["code"]
        names[code] = row["name"]
        etfs.append(etf_flow.EtfInput(
            code=code, name=row["name"], group_id=group,
            shares=shares.get(iid, {}), nav=navs.get(iid, {}),
            close=closes.get(iid, {}), prelim=prelim.get(iid, set()),
            listed_on=row.get("listing_date"),
        ))
    return etfs, names


def rebuild_flow(repos: Repos, *, max_days: int = 250) -> dict:
    etfs, _names = _etf_inputs(repos)
    if not etfs:
        raise DataUnavailableError("没有 ETF 份额数据，无法计算资金流")
    days = repos.track.calendar()
    if not days:
        raise DataUnavailableError("交易日历为空")
    engine = etf_flow.SignalEngine(
        days, etfs, group_names=GROUP_NAMES, index_close=repos.track.index_closes())
    engine.run()
    final_days = [d for d in engine.days
                  if any(r.status == "final" for r in engine.rows[d].values())][-max_days:]
    code_to_id = {row["code"]: int(row["id"]) for row in repos.track.etf_universe()}
    code_to_group = {e.code: e.group_id for e in etfs}
    flow_rows: list[tuple] = []
    for d in final_days:
        for code, r in engine.rows[d].items():
            iid = code_to_id.get(code)
            if not iid:
                continue
            group = engine.groups[d].get(code_to_group.get(code, ""))
            flow_rows.append((
                d, iid, r.status, r.s_t, r.s_prev, r.delta_s, r.r, r.nav, r.nav_source,
                r.amount, r.z, r.r_p99, r.p99_basis, r.qualified_days,
                int(r.l1), int(bool(group and group.l2)),
            ))
    signals = engine.signal_items(final_days[-60:])
    repos.track.save_flow(final_days, flow_rows, signals)
    repos.ops.set_meta("last_track_sync", now_iso())
    if final_days:
        repos.ops.set_source("finhub:flow", "ETF 申赎物化", kind="derived",
                             data_date=final_days[-1], ok=True)
    return {"days": len(final_days), "rows": len(flow_rows), "signals": len(signals)}


def sync_overlap_weights(repos: Repos, codes: tuple[str, ...] = MATRIX_CODES) -> dict:
    """从公开中证权重接口补齐新指数成分权重（单只失败跳过）。"""
    from ..sources.csindex import fetch_csi_index_weights

    updated: list[str] = []
    for code in codes:
        try:
            wdate, rows = fetch_csi_index_weights(code)
            if wdate and rows:
                repos.track.replace_index_weights(code, wdate, rows)
                updated.append(code)
        except Exception:  # noqa: BLE001
            log.debug("fetch_csi_index_weights skipped %s", code, exc_info=True)
    return {"updated": updated, "count": len(updated)}


def rebuild_overlap(repos: Repos) -> dict:
    months = repos.track.weight_months()
    if not months:
        raise DataUnavailableError("没有指数权重数据")
    weight_date = months[-1]
    raw = repos.track.load_weights(weight_date)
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


def rebuild_all(repos: Repos) -> dict:
    flow = rebuild_flow(repos)
    ov = rebuild_overlap(repos)
    return {"flow": flow, "overlap": ov}


def flow_payload(repos: Repos, day: str | None = None, group: str | None = None) -> dict:
    dates = repos.track.flow_dates(260)
    if not dates:
        raise DataUnavailableError("暂无 ETF 申赎数据")
    target = day or dates[-1]
    rows = repos.track.flow_day(target)
    items = []
    groups: dict[str, dict] = {}
    for r in rows:
        gid = r.get("group_id") or "000300"
        item = {
            "code": r["code"], "name": r["name"], "manager": r.get("manager"),
            "group_id": gid, "exchange": r.get("exchange"),
            "cross_market": bool(r.get("cross_market")) if r.get("cross_market") is not None else None,
            "status": r.get("status"), "s_t": r.get("s_t"), "s_prev": r.get("s_prev"),
            "delta_s": r.get("delta_s"), "r": r.get("r"), "nav": r.get("nav"),
            "nav_source": r.get("nav_source"), "amount_est": r.get("amount_est"),
            "z": r.get("z"), "r_p99": r.get("r_p99"), "p99_basis": r.get("p99_basis"),
            "qualified_days": r.get("qualified_days"),
            "signal": "L1" if r.get("l1") else None,
            "group_l2": bool(r.get("group_l2")),
        }
        if group and gid != group:
            continue
        items.append(item)
        g = groups.setdefault(gid, {"group_id": gid, "name": GROUP_NAMES.get(gid, gid),
                                    "n": 0, "n_total": 0, "delta_s": 0,
                                    "amount_est": 0.0, "signal": None})
        g["n"] += 1
        g["n_total"] += 1
        g["delta_s"] += int(r.get("delta_s") or 0)
        g["amount_est"] += float(r.get("amount_est") or 0)
        if r.get("group_l2"):
            g["signal"] = "L2"
    total_amount = sum(float(i.get("amount_est") or 0) for i in items)
    total_delta = sum(int(i.get("delta_s") or 0) for i in items)
    return {
        "date": target, "dates": dates, "items": items,
        "groups": sorted(groups.values(), key=lambda x: x["group_id"]),
        "total": {"n": len(items), "delta_s": total_delta, "amount_est": total_amount},
        "signals": repos.track.signals(40),
    }


def flow_series(repos: Repos, days: int = 60) -> dict:
    dates = repos.track.flow_dates(max(2, days))
    if not dates:
        return {"dates": [], "groups": []}
    by_group: dict[str, dict[str, float]] = {}
    for d in dates:
        for r in repos.track.flow_day(d):
            gid = r.get("group_id") or "000300"
            node = by_group.setdefault(gid, {})
            node[d] = node.get(d, 0.0) + float(r.get("amount_est") or 0.0)
    closes = repos.track.index_closes()
    groups = []
    for gid in sorted(by_group):
        groups.append({
            "group_id": gid,
            "name": GROUP_NAMES.get(gid, gid),
            "net_flow": [round(by_group[gid].get(d, 0.0), 2) for d in dates],
            "index_close": [closes.get(gid, {}).get(d) for d in dates],
        })
    return {"dates": dates, "groups": groups}


def signal_payload(repos: Repos, limit: int = 60) -> list[dict]:
    out: list[dict] = []
    for s in repos.track.signals(limit):
        if not isinstance(s, dict):
            continue
        s = dict(s)
        s["text"] = s.get("text") or _signal_text(s)
        out.append(s)
    return out


def _signal_text(s: dict) -> str:
    if s.get("level") == "L2":
        return (f"{s.get('date')} {s.get('group_name') or s.get('group_id')} 组"
                f"估算净{'申购' if s.get('direction') == 'in' else '赎回'} "
                f"{abs(float(s.get('amount_est') or 0)) / 1e8:.2f} 亿元")
    return (f"{s.get('date')} {s.get('name') or s.get('code')} 估算净"
            f"{'申购' if s.get('direction') == 'in' else '赎回'} "
            f"{abs(float(s.get('amount_est') or 0)) / 1e8:.2f} 亿元")


def _overlap_sync_state(repos: Repos) -> tuple[list[str], list[str], bool]:
    """Return (pair_dates, weight_dates, has_sync) for the overlap domain.

    ``has_sync`` is the single source of truth for "empty DB, never synced" vs
    "synced but no overlap rows".  It is intentionally derived from the
    materialized tables (plus the legacy ``last_overlap`` meta marker) so a
    genuine read failure still propagates as 503 instead of being disguised as
    an empty state.
    """
    pair_dates = repos.track.overlap_dates()
    weight_dates = repos.track.weight_months()
    marker = repos.ops.get_meta("last_overlap")
    return pair_dates, weight_dates, bool(pair_dates or weight_dates or marker)


def overlap_indices(repos: Repos) -> dict:
    pair_dates, weight_dates, has_sync = _overlap_sync_state(repos)
    dates = pair_dates or list(reversed(weight_dates))
    weight_date = dates[0] if dates else None
    rows: list[dict] = []
    for code in ("000001", *MATRIX_CODES):
        rows.append({"code": code, "name": INDEX_NAMES.get(code, code),
                     "in_matrix": code in MATRIX_CODES})
    return {
        "weight_date": weight_date,
        "dates": dates,
        "indices": rows,
        "has_sync": has_sync,
    }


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
    raw = repos.track.load_weights(weight_date)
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
    pair_dates, weight_dates, has_sync = _overlap_sync_state(repos)
    target = weight_date or (
        pair_dates[0] if pair_dates else (weight_dates[-1] if weight_dates else None)
    )
    if not target:
        # 空库：HTTP 200 + has_sync=false + 空数组，由前端引导去 #/ops 同步，
        # 而不是把「尚未同步」伪装成 503 服务故障。
        return {
            "has_sync": has_sync,
            "weight_date": None,
            "a": a,
            "b": b,
            "pairs": [],
            "metrics": None,
        }
    pair = repos.track.overlap_pair(target, a, b)
    if not pair:
        # 有该期权重但未物化该组合：优先判定指数是否存在，未知指数仍是 404；
        # 已知指数但无重叠记录则返回 200 + has_sync=true + 空 pairs（场景 B）。
        weights = repos.track.load_weights(target)
        if a not in weights or b not in weights:
            raise NotFoundError(f"未找到 {a} / {b} 在 {target} 的指数权重")
        return {
            "has_sync": has_sync,
            "weight_date": target,
            "a": a,
            "b": b,
            "pairs": [],
            "metrics": None,
        }
    pair["weight_date"] = target
    pair["has_sync"] = has_sync
    pair["metrics"] = {k: pair.get(k) for k in (
        "inter", "only_a", "only_b", "cov_a_b", "cov_b_a", "jaccard",
        "sigma_min", "cw_a_b", "cw_b_a", "mv_a_b", "mv_b_a")}
    pair["board_dist"] = _board_dist(repos, target, a, b)
    pair["narrative"] = overlap.narrative(pair, INDEX_NAMES)
    return pair


def overlap_matrix(repos: Repos, mode: str = "smin", weight_date: str | None = None) -> dict:
    pair_dates, weight_dates, has_sync = _overlap_sync_state(repos)
    target = weight_date or (
        pair_dates[0] if pair_dates else (weight_dates[-1] if weight_dates else None)
    )
    if not target:
        return {
            "has_sync": has_sync,
            "weight_date": None,
            "mode": mode,
            "codes": [],
            "values": [],
        }
    payload = repos.track.overlap_matrix(target, mode)
    if not payload:
        # 已同步权重但尚未物化该口径矩阵：200 + has_sync=true + 空矩阵；
        # 显式指定不存在的 weight_date 才保留 404，避免参数错误被洗成空态。
        known_dates = set(pair_dates) | set(weight_dates)
        if weight_date and weight_date not in known_dates:
            raise NotFoundError("未找到该口径的矩阵")
        return {
            "has_sync": has_sync,
            "weight_date": target,
            "mode": mode,
            "codes": [],
            "values": [],
        }
    codes = payload.get("codes") or list(MATRIX_CODES)
    return {"weight_date": target, "mode": mode,
            "has_sync": has_sync,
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
    raw = repos.track.load_weights(target)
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


def dragon_tiger_sync(repos: Repos, trade_date: str | None = None,
                      board_type: str = "all") -> dict:
    registry = get_registry()
    types = ("all", "org", "hot_money") if board_type == "all" else (board_type,)
    out: list[dict] = []
    for bt in types:
        data = registry.dragon_tiger(trade_date, bt)
        d = data.get("trade_date") if isinstance(data, dict) else None
        if not d:
            continue
        repos.track.save_dragon_tiger(d, bt, data)
        out.append({"trade_date": d, "board_type": bt,
                    "stock_count": data.get("stock_count"), "count": data.get("count")})
    if not out:
        raise DataUnavailableError("龙虎榜返回为空")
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


def track_overview(repos: Repos) -> dict:
    dates = repos.track.flow_dates(10)
    out: dict[str, Any] = {"flow_date": dates[-1] if dates else None,
                           "flow_dates": dates, "signals": 0, "groups": []}
    if dates:
        payload = flow_payload(repos, dates[-1])
        out["groups"] = sorted(payload["groups"],
                               key=lambda g: abs(float(g.get("amount_est") or 0)),
                               reverse=True)[:5]
        out["signals"] = len(payload.get("signals") or [])
        out["signal_items"] = payload.get("signals", [])[:3]
    ov = repos.track.overlap_dates()
    out["overlap_date"] = ov[0] if ov else None
    return out


def _index_returns_by_date(closes: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for gid, series in closes.items():
        prev_c: float | None = None
        for d in sorted(series):
            c = series[d]
            if prev_c and prev_c > 0 and c is not None:
                out.setdefault(d, {})[gid] = (float(c) - float(prev_c)) / float(prev_c)
            prev_c = float(c) if c is not None else prev_c
    return out


def _source_flags(flow_dates: list[str], dt_dates: list[str]) -> dict[str, bool]:
    """单源同步状态：``has_sync`` 表达「是否同步过任一数据源」，sources 区分来源。"""
    return {"etf": bool(flow_dates), "dragon": bool(dt_dates)}


def _empty_main_force_payload() -> dict[str, Any]:
    """空库主力驾驶舱契约：HTTP 200 + ``has_sync=false``，不伪装成服务异常。

    与 ``/screener/items`` 的 ``has_run=false`` 同口径：``initdb`` 后从未同步
    ETF 申赎/龙虎榜时，前端据此渲染「尚未同步主力追踪数据」空态引导，而不是
    把「没有数据」显示成 503 错误驾驶舱。``has_data`` 为 ``has_sync`` 的同义
    兼容字段；``sources`` 用于标记单源缺失，避免前端把空明细当成 0。
    """
    definitions = main_force.force_definitions()
    return {
        "has_sync": False,
        "has_data": False,
        "sources": {"etf": False, "dragon": False},
        "date": None,
        "dates": [],
        "definitions": definitions,
        "forces": [],
        "series": {
            "dates": [],
            "forces": {d["id"]: [] for d in definitions},
            "benchmark": {"code": "000300", "name": "沪深300", "close": [], "ret": []},
        },
        "clues": [],
        "etf_items": [],
        "dragon_items": [],
        "hot_money_items": [],
    }


def main_force_payload(repos: Repos, day: str | None = None, days: int = 60) -> dict:
    flow_dates = repos.track.flow_dates(260)
    dt_dates = repos.track.dragon_tiger_dates()
    sources = _source_flags(flow_dates, dt_dates)
    all_dates = sorted(set(flow_dates) | set(dt_dates), reverse=True)
    if not all_dates:
        # 两源均空才是「尚未同步」：返回 200 结构化空态，由前端提示先同步。
        return _empty_main_force_payload()
    target = day if day in all_dates else all_dates[0]

    # 趋势窗口：截至 target 的最近 days 个交易日（按时间升序）
    target_idx = all_dates.index(target)
    series_dates = list(reversed(all_dates[target_idx:target_idx + max(5, days)]))

    closes = repos.track.index_closes()
    rets_by_date = _index_returns_by_date(closes)
    hs300_close: dict[str, float] = dict(
        closes.get("000300") or closes.get("sh000300") or closes.get("000300.SH") or {}
    )
    # 若 index_close 缺失或未覆盖最新交易日，依次从 bar_daily(index:000300) 与 510300 ETF 净值补齐
    if any(d not in hs300_close for d in series_dates):
        idx_iid = repos.instrument.get_id("index", "000300") if repos.instrument else None
        if idx_iid and repos.bar:
            for bar in repos.bar.load(idx_iid, max(260, len(series_dates) + 30), adjust="none"):
                d_str = bar.get("date")
                if d_str and d_str not in hs300_close and bar.get("close") is not None:
                    hs300_close[d_str] = float(bar["close"])

    definitions = main_force.force_definitions()
    series_forces: dict[str, list[float]] = {d["id"]: [] for d in definitions}
    bench_close: list[float | None] = []
    bench_ret: list[float | None] = []

    target_buckets: dict[str, dict[str, Any]] | None = None
    target_etfs: list[dict[str, Any]] = []
    target_dt: list[dict[str, Any]] = []
    target_hm_items: list[dict[str, Any]] = []

    for d in series_dates:
        etf_rows = repos.track.flow_day(d)
        dt_raw = repos.track.dragon_tiger(d, "all") or {}
        dt_items = dt_raw.get("stock_items") or dt_raw.get("items") or []
        buckets, tagged_etfs, tagged_dt = main_force.summarize_day(
            etf_rows, dt_items, rets_by_date.get(d),
        )
        for fid in series_forces:
            series_forces[fid].append(buckets[fid]["net_amount"])
        if d not in hs300_close:
            proxy_row = next((r for r in etf_rows if r.get("code") == "510300" and r.get("nav")), None)
            if proxy_row:
                hs300_close[d] = float(proxy_row["nav"])
        bench_close.append(hs300_close.get(d))
        r300 = rets_by_date.get(d, {}).get("000300")
        bench_ret.append(round(r300, 6) if r300 is not None else None)
        if d == target:
            target_buckets = buckets
            target_etfs = tagged_etfs
            target_dt = tagged_dt
            target_hm_items = dt_raw.get("hot_money_items") or dt_raw.get("hot_money") or []

    if target_buckets is None:
        etf_rows = repos.track.flow_day(target)
        dt_raw = repos.track.dragon_tiger(target, "all") or {}
        dt_items = dt_raw.get("stock_items") or dt_raw.get("items") or []
        target_buckets, target_etfs, target_dt = main_force.summarize_day(
            etf_rows, dt_items, rets_by_date.get(target),
        )
        target_hm_items = dt_raw.get("hot_money_items") or dt_raw.get("hot_money") or []

    forces_summary: list[dict[str, Any]] = []
    for defn in definitions:
        fid = defn["id"]
        b = dict(target_buckets[fid])
        b["badge"] = defn["badge"]
        b["institutions"] = defn["institutions"]
        b["prev_5d_amount"] = round(sum(series_forces[fid][-5:]), 2)
        forces_summary.append(b)

    etf_items = []
    for r in target_etfs:
        gid = r.get("group_id") or "000300"
        etf_items.append({
            "code": r["code"],
            "name": r["name"],
            "group_id": gid,
            "group_name": GROUP_NAMES.get(gid, gid),
            "status": r.get("status"),
            "delta_s": r.get("delta_s"),
            "r": r.get("r"),
            "nav": r.get("nav"),
            "amount_est": r.get("amount_est"),
            "z": r.get("z"),
            "signal": "L1" if r.get("l1") else ("L2" if r.get("group_l2") else None),
            "force_id": r["force_id"],
            "force_name": r["force_name"],
            "force_reason": r["force_reason"],
        })

    # 统一异动线索流：ETF 统计异常信号 + 当日龙虎榜大额机构/游资动向
    clues: list[dict[str, Any]] = []
    for s in repos.track.signals(30):
        if not isinstance(s, dict):
            continue
        gid = str(s.get("group_id") or "000300")
        fid = "national_team" if gid in main_force.NATIONAL_CORE_GROUPS else "institution"
        clues.append({
            "date": s.get("date"),
            "source": "etf",
            "force_id": fid,
            "force_name": main_force.FORCE_BY_ID[fid]["short_name"],
            "level": s.get("level") or "L1",
            "direction": s.get("direction"),
            "title": s.get("name") or s.get("group_name") or s.get("code") or gid,
            "code": s.get("code") or gid,
            "amount": s.get("amount_est"),
            "text": s.get("text") or _signal_text(s),
            "tags": [
                f"z {s['z']:.1f}" if s.get("z") is not None else None,
                f"r {s['r'] * 100:+.2f}%" if s.get("r") is not None else None,
            ],
        })

    for row in sorted(target_dt, key=lambda x: abs(float(x.get("org_net_buy") or 0)), reverse=True)[:5]:
        org_net = float(row.get("org_net_buy") or 0)
        if abs(org_net) < 2e7:
            continue
        clues.append({
            "date": target,
            "source": "dragon",
            "force_id": "institution",
            "force_name": main_force.FORCE_BY_ID["institution"]["short_name"],
            "level": "龙虎榜机构",
            "direction": "in" if org_net > 0 else "out",
            "title": f"{row.get('name', '')} {row.get('code', '')}".strip(),
            "code": row.get("code"),
            "amount": org_net,
            "text": f"{target}，{row.get('name', '')} 机构专用席位净{'买入' if org_net > 0 else '卖出'} {abs(org_net) / 1e8:.2f} 亿元（{row.get('reason') or '龙虎榜'}）。",
            "tags": [
                f"涨跌 {float(row['change_pct']):+.2f}%" if row.get("change_pct") is not None else None,
            ],
        })

    for row in sorted(target_dt, key=lambda x: abs(float(x.get("hot_money_net_buy") or 0)), reverse=True)[:5]:
        hm_net = float(row.get("hot_money_net_buy") or 0)
        if abs(hm_net) < 2e7:
            continue
        clues.append({
            "date": target,
            "source": "dragon",
            "force_id": "hot_money",
            "force_name": main_force.FORCE_BY_ID["hot_money"]["short_name"],
            "level": "游资动向",
            "direction": "in" if hm_net > 0 else "out",
            "title": f"{row.get('name', '')} {row.get('code', '')}".strip(),
            "code": row.get("code"),
            "amount": hm_net,
            "text": f"{target}，{row.get('name', '')} 活跃游资营业部净{'买入' if hm_net > 0 else '卖出'} {abs(hm_net) / 1e8:.2f} 亿元（{row.get('reason') or '龙虎榜'}）。",
            "tags": [
                f"涨跌 {float(row['change_pct']):+.2f}%" if row.get("change_pct") is not None else None,
            ],
        })

    clues.sort(key=lambda c: (str(c.get("date") or ""), abs(float(c.get("amount") or 0))), reverse=True)
    for c in clues:
        c["tags"] = [t for t in c.get("tags", []) if t]

    return {
        "has_sync": True,
        "has_data": True,
        "sources": sources,
        "date": target,
        "dates": all_dates,
        "definitions": definitions,
        "forces": forces_summary,
        "series": {
            "dates": series_dates,
            "forces": series_forces,
            "benchmark": {"code": "000300", "name": "沪深300", "close": bench_close, "ret": bench_ret},
        },
        "clues": clues,
        "etf_items": etf_items,
        "dragon_items": target_dt,
        "hot_money_items": target_hm_items,
    }
