"""主力追踪 - ETF 申赎领域：追踪池 bootstrap、份额/净值/指数日线同步与资金流物化。"""
from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Callable
from typing import Any

from ..core import etf_flow
from ..db.repositories import Repos, now_iso
from ..errors import DataUnavailableError
from ..parsing.symbols import infer_exchange
from ..runtime import get_registry
from ..sources import track_feeds

log = logging.getLogger(__name__)

TZ8 = dt.timezone(dt.timedelta(hours=8))

GROUP_NAMES = {
    "000016": "上证50", "000300": "沪深300", "000510": "中证A500",
    "000688": "科创50", "000852": "中证1000", "000905": "中证500",
    "399006": "创业板",
}


def _ensure_tracked_etfs(repos: Repos) -> list[dict]:
    """返回已配置指数组的追踪池 ETF；空库时自动写入默认 26 只宽基 ETF 元数据。"""
    tracked = [row for row in repos.track.etf_universe() if row.get("group_id")]
    if tracked:
        return tracked
    from ..core.etf_meta import ETF_META

    for code, (name, manager, group, exchange) in ETF_META.items():
        iid = repos.track.ensure_instrument("etf", code, name, exchange)
        repos.track.upsert_etf_profile(
            iid,
            {
                "manager": manager,
                "group_id": group,
                "exchange": exchange,
                "cross_market": False,
                "cross_market_source": "proxy",
            },
        )
    return [row for row in repos.track.etf_universe() if row.get("group_id")]


def _share_status(day: dt.date, now_cn: dt.datetime) -> str:
    """交易所口径：T+1 日 08:30（北京时间）后视同定稿份额，此前为初值。"""
    cutoff = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(8, 30), tzinfo=TZ8)
    return "final" if now_cn >= cutoff else "prelim"


def sync_index_closes_and_calendar(
    repos: Repos,
    *,
    days: int = 60,
    registry: Any | None = None,
) -> dict:
    """同步 7 大核心宽基指数日线收盘与 A 股交易日历（基于行情适配器）。"""
    reg = registry or get_registry()
    close_rows: list[tuple[str, str, float]] = []
    cal_000300: set[str] = set()
    cal_union: set[str] = set()
    errors: list[str] = []

    for idx_code in GROUP_NAMES:
        try:
            bars = reg.bars(idx_code, days, asset="index", adjust="none")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"index:{idx_code}: {exc}")
            log.debug("sync_index_closes skipped %s", idx_code, exc_info=True)
            continue
        for b in bars or []:
            if not getattr(b, "date", None) or getattr(b, "close", None) is None:
                continue
            d_str = str(b.date)[:10]
            close_rows.append((idx_code, d_str, float(b.close)))
            cal_union.add(d_str)
            if idx_code == "000300":
                cal_000300.add(d_str)

    saved = repos.track.upsert_index_closes(close_rows)
    cal_days = sorted(cal_000300 or cal_union)
    if cal_days:
        repos.track.set_calendar(cal_days, "tencent:index")
    latest_day = max((r[1] for r in close_rows), default=None)
    if saved and latest_day:
        repos.ops.set_source(
            "track:index_close",
            "核心指数日线与交易日历",
            kind="market",
            data_date=latest_day,
            ok=True,
        )
    return {
        "rows": saved,
        "calendar_days": len(cal_days),
        "latest": latest_day,
        "errors": errors,
    }


def sync_track_data(
    repos: Repos,
    *,
    lookback_days: int = 20,
    max_backfill_days: int = 35,
    now: dt.datetime | None = None,
    session: Any | None = None,
    registry: Any | None = None,
    feeds: Any | None = None,
    sync_index_fn: Callable[..., dict] | None = None,
) -> dict:
    """在线同步 ETF 份额、单位净值/收盘价、核心指数日线与交易日历。"""
    now_cn = (
        now.astimezone(TZ8)
        if now and now.tzinfo
        else (now.replace(tzinfo=TZ8) if now else dt.datetime.now(TZ8))
    )
    today_str = now_cn.date().isoformat()

    tracked = _ensure_tracked_etfs(repos)
    reg = registry or get_registry()
    active_feeds = feeds if feeds is not None else track_feeds
    index_sync = sync_index_fn if sync_index_fn is not None else sync_index_closes_and_calendar
    idx_res = index_sync(
        repos,
        days=max(60, max_backfill_days + 10),
        registry=reg,
    )

    cal = [d for d in repos.track.calendar() if d <= today_str]
    recent_window = cal[-max_backfill_days:] if cal else []
    latest_final = repos.track.latest_final_share_days()
    prelim_map = repos.track.prelim_days()

    etf_missing: dict[int, list[str]] = {}
    sh_etfs: dict[str, int] = {}
    sz_etfs: dict[str, int] = {}
    for row in tracked:
        iid = int(row["id"])
        code = str(row["code"])
        ex = (row.get("exchange") or "").upper()
        if not ex:
            try:
                ex = infer_exchange(code, "etf")
            except Exception:  # noqa: BLE001
                ex = "SH" if code.startswith(("51", "56", "58")) else "SZ"
        if ex == "SH":
            sh_etfs[code] = iid
        else:
            sz_etfs[code] = iid

        last_fin = latest_final.get(iid)
        prelim_set = {d for d in prelim_map.get(iid, set()) if d <= today_str}
        if recent_window:
            if last_fin:
                missing = sorted(
                    {d for d in recent_window if d > last_fin}
                    | (prelim_set & set(recent_window))
                )
            else:
                missing = recent_window[-lookback_days:]
        elif last_fin is None:
            missing = [today_str]
        else:
            missing = []
        etf_missing[iid] = missing

    share_rows: list[tuple[int, str, int, str]] = []
    errors: list[str] = list(idx_res.get("errors") or [])

    sse_days = sorted(
        {d for iid in sh_etfs.values() for d in etf_missing.get(iid, ())}
    )
    sh_code_set = set(sh_etfs)
    for day in sse_days:
        try:
            fetched = active_feeds.fetch_sse_etf_shares(
                day, codes=sh_code_set, session=session
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"sse:{day}: {exc}")
            log.debug("fetch_sse_etf_shares failed day=%s", day, exc_info=True)
            continue
        for code, (stat_d, shares, _etf_type) in fetched.items():
            iid = sh_etfs.get(code)
            if iid is not None:
                share_rows.append(
                    (iid, stat_d.isoformat(), shares, _share_status(stat_d, now_cn))
                )

    for code, iid in sorted(sz_etfs.items()):
        days_needed = etf_missing.get(iid, [])
        if not days_needed:
            continue
        try:
            fetched_sz = active_feeds.fetch_szse_etf_shares(
                code, days_needed[0], days_needed[-1], session=session
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"szse:{code}: {exc}")
            log.debug("fetch_szse_etf_shares failed code=%s", code, exc_info=True)
            continue
        for stat_d, shares in fetched_sz.items():
            share_rows.append(
                (iid, stat_d.isoformat(), shares, _share_status(stat_d, now_cn))
            )

    shares_saved = repos.track.upsert_shares(share_rows)

    max_missing = max((len(v) for v in etf_missing.values()), default=0)
    nav_fetch_days = min(max(max_missing + 10, lookback_days + 5, 25), 60)
    nav_rows: list[tuple[int, str, float | None, float | None, str]] = []
    close_rows: list[tuple[int, str, float | None, float | None, str]] = []

    for row in tracked:
        iid = int(row["id"])
        code = str(row["code"])
        try:
            nav_map = active_feeds.fetch_em_etf_navs(
                code, page_size=nav_fetch_days, session=session
            )
            for nav_d, nav_val in nav_map.items():
                if nav_d.isoformat() <= today_str:
                    nav_rows.append(
                        (iid, nav_d.isoformat(), nav_val, None, "eastmoney:lsjz")
                    )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"nav:{code}: {exc}")
            log.debug("fetch_em_etf_navs failed code=%s", code, exc_info=True)

        try:
            bars = reg.bars(code, nav_fetch_days, asset="etf", adjust="none")
            for b in bars or []:
                if getattr(b, "date", None) and getattr(b, "close", None) is not None:
                    d_str = str(b.date)[:10]
                    if d_str <= today_str:
                        close_rows.append(
                            (iid, d_str, None, float(b.close), "tencent:close")
                        )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"close:{code}: {exc}")
            log.debug("etf bars fallback failed code=%s", code, exc_info=True)

    navs_saved = repos.track.upsert_navs(nav_rows)
    closes_saved = repos.track.upsert_navs(close_rows)

    share_latest = max((r[1] for r in share_rows), default=None)
    nav_latest = max([r[1] for r in nav_rows] + [r[1] for r in close_rows], default=None)

    if shares_saved and share_latest:
        repos.ops.set_source(
            "track:etf_share",
            "交易所 ETF 份额 (上交所/深交所)",
            kind="market",
            data_date=share_latest,
            ok=True,
        )
    if (navs_saved or closes_saved) and nav_latest:
        repos.ops.set_source(
            "track:etf_nav",
            "ETF 单位净值 (天天基金/腾讯)",
            kind="market",
            data_date=nav_latest,
            ok=True,
        )

    return {
        "index_close": idx_res,
        "shares": shares_saved,
        "navs": navs_saved,
        "closes": closes_saved,
        "share_latest": share_latest,
        "nav_latest": nav_latest,
        "errors": errors,
    }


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
