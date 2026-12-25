"""主力追踪 - 主力驾驶舱领域：总览聚合、指数日涨跌、空态契约与四类主力融合。

为保持 ``tracking_*.py`` 子模块之间零互引、仅由 ``tracking.py`` 门面编排，
跨子模块的常量与辅助函数均通过显式关键字参数注入。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from ..core import main_force
from ..db.repositories import Repos


def track_overview(
    repos: Repos,
    *,
    flow_payload_fn: Callable[[Repos, str], dict[str, Any]],
) -> dict:
    dates = repos.track.flow_dates(10)
    out: dict[str, Any] = {"flow_date": dates[-1] if dates else None,
                           "flow_dates": dates, "signals": 0, "groups": []}
    if dates:
        payload = flow_payload_fn(repos, dates[-1])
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


def main_force_payload(
    repos: Repos,
    day: str | None = None,
    days: int = 60,
    *,
    group_names: Mapping[str, str],
    merge_dragon_tiger_day_fn: Callable[[Repos, str], tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    signal_text_fn: Callable[[dict[str, Any]], str],
) -> dict:
    flow_dates = repos.track.flow_dates(260)
    dt_dates = repos.track.dragon_tiger_dates()
    sources = _source_flags(flow_dates, dt_dates)
    all_dates = sorted(set(flow_dates) | set(dt_dates), reverse=True)
    if not all_dates:
        # 两源均空才是「尚未同步」：返回 200 结构化空态，由前端提示先同步。
        return _empty_main_force_payload()
    day_clean = day.strip() if isinstance(day, str) and day.strip() else None
    target = day_clean if day_clean in all_dates else all_dates[0]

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

    window_etf: dict[str, float] = {d["id"]: 0.0 for d in definitions}
    window_dt: dict[str, float] = {d["id"]: 0.0 for d in definitions}
    window_active_codes: dict[str, set[str]] = {d["id"]: set() for d in definitions}
    window_has_counter: dict[str, bool] = {d["id"]: False for d in definitions}
    window_has_signal: dict[str, bool] = {d["id"]: False for d in definitions}

    for d in series_dates:
        etf_rows = repos.track.flow_day(d)
        dt_items, day_hm_items = merge_dragon_tiger_day_fn(repos, d)
        buckets, tagged_etfs, tagged_dt = main_force.summarize_day(
            etf_rows, dt_items, rets_by_date.get(d),
        )
        for fid in series_forces:
            series_forces[fid].append(buckets[fid]["net_amount"])
            window_etf[fid] += float(buckets[fid]["etf_amount"])
            window_dt[fid] += float(buckets[fid]["dt_amount"])
            if buckets[fid].get("has_counter"):
                window_has_counter[fid] = True
            if buckets[fid].get("has_signal"):
                window_has_signal[fid] = True
        for r in tagged_etfs:
            amt = float(r.get("amount_est") or 0.0)
            if abs(amt) > 1e5 and r.get("code"):
                window_active_codes[str(r["force_id"])].add(f"etf:{r['code']}")
        for item in tagged_dt:
            c = item.get("code")
            if not c:
                continue
            for fid in item.get("force_ids") or []:
                window_active_codes[str(fid)].add(f"dt:{c}")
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
            target_hm_items = day_hm_items

    if target_buckets is None:
        etf_rows = repos.track.flow_day(target)
        dt_items, target_hm_items = merge_dragon_tiger_day_fn(repos, target)
        target_buckets, target_etfs, target_dt = main_force.summarize_day(
            etf_rows, dt_items, rets_by_date.get(target),
        )

    forces_summary: list[dict[str, Any]] = []
    window_days = len(series_dates)
    for defn in definitions:
        fid = defn["id"]
        b = dict(target_buckets[fid])
        b["badge"] = defn["badge"]
        b["institutions"] = defn["institutions"]
        b["prev_5d_amount"] = round(sum(series_forces[fid][-5:]), 2)
        w_etf = round(window_etf[fid], 2)
        w_dt = round(window_dt[fid], 2)
        w_net = round(w_etf + w_dt, 2)
        b["window_days"] = window_days
        b["window_etf_amount"] = w_etf
        b["window_dt_amount"] = w_dt
        b["window_net_amount"] = w_net
        b["window_active_count"] = len(window_active_codes[fid])
        b["window_direction"] = main_force._direction(w_net)
        b["window_status_tag"] = main_force._status_tag(
            fid,
            w_net,
            has_counter=window_has_counter[fid],
            has_signal=window_has_signal[fid],
        )
        forces_summary.append(b)

    etf_items = []
    for r in target_etfs:
        gid = r.get("group_id") or "000300"
        etf_items.append({
            "code": r["code"],
            "name": r["name"],
            "group_id": gid,
            "group_name": group_names.get(gid, gid),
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
        s_date = str(s.get("date") or "")
        if s_date and s_date > target:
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
            "text": s.get("text") or signal_text_fn(s),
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
        "days": days,
        "window_days": window_days,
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
