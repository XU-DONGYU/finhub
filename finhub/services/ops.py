"""运维与首页聚合用例。"""
from __future__ import annotations

import datetime as dt

from ..api.deps import get_registry
from ..core import screen_config
from ..db.repositories import Repos, now_iso
from . import market, screening, tracking


def health(repos: Repos, db) -> dict:
    db_ok = True
    try:
        with db.read() as conn:
            conn.execute("SELECT 1")
    except Exception:  # noqa: BLE001
        db_ok = False
    last_screen = repos.ops.last_success("screen")
    if not last_screen:
        run = repos.screen.latest_run()
        if run:
            last_screen = {"finished_at": run.get("finished_at") or run.get("started_at")}
    last_track = repos.ops.last_success("track")
    if not last_track:
        meta = repos.ops.get_meta("last_track_sync")
        if meta:
            last_track = {"finished_at": meta}
    return {
        "status": "ok" if db_ok else "degraded",
        "version": "1.0.0",
        "db": db_ok,
        "db_size_mb": db.size_mb(),
        "last_screen_run": (last_screen or {}).get("finished_at"),
        "last_track_sync": (last_track or {}).get("finished_at"),
    }


def source_list(repos: Repos) -> list[dict]:
    stored = {s["source_id"]: s for s in repos.ops.sources()}
    try:
        live = {s["source_id"]: s for s in get_registry().states()}
    except Exception:  # noqa: BLE001
        live = {}
    out = []
    for sid in sorted(set(stored) | set(live)):
        base = stored.get(sid, {})
        state = live.get(sid, {})
        out.append({
            "id": sid,
            "name": base.get("name") or state.get("name") or sid,
            "kind": base.get("kind") or state.get("kind"),
            "data_date": base.get("data_date") or state.get("data_date"),
            "last_ok_at": base.get("last_ok_at") or state.get("last_ok_at"),
            "stale": bool(base.get("stale", False)),
            "latency_ms": state.get("latency_ms") or base.get("latency_ms"),
            "error": state.get("error") or base.get("error"),
        })
    return out


def status(repos: Repos, db) -> dict:
    counts = db.counts()
    jobs = repos.ops.jobs(20)
    assets = {a: repos.screen.state(a) for a in screen_config.ASSETS}
    stale = []
    for asset, st in assets.items():
        if not st:
            stale.append(asset)
            continue
        as_of = st.get("as_of")
        if not as_of:
            stale.append(asset)
            continue
        try:
            age = (dt.date.today() - dt.date.fromisoformat(as_of)).days
            if age > 7:
                stale.append(asset)
        except ValueError:
            stale.append(asset)
    return {
        "server_time": now_iso(),
        "db_ok": True,
        "db_size_mb": db.size_mb(),
        "sources": source_list(repos),
        "jobs": jobs,
        "counts": counts,
        "stale_assets": stale,
    }


def overview(repos: Repos) -> dict:
    assets = screening.asset_stats(repos)
    return {
        "market": market.market_overview(),
        "screener": {"assets": assets},
        "track": tracking.track_overview(repos),
        "overlap": tracking.overlap_indices(repos),
        "sources": source_list(repos),
        "running_jobs": repos.ops.running_jobs(),
    }
