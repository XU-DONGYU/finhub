"""运维与首页聚合用例。"""
from __future__ import annotations

import datetime as dt
import json
import threading
import time

from .. import __version__
from ..config import Settings, get_settings
from ..core import screen_config
from ..db.repositories import Repos, now_iso
from ..runtime import get_registry
from . import market, screening, tracking


def health(repos: Repos, db) -> dict:
    db_ok = True
    try:
        with db.read() as conn:
            conn.execute("SELECT 1")
    except Exception:  # noqa: BLE001
        db_ok = False
    last_screen_run = screening.last_screen_run_at(repos)
    last_track = repos.ops.last_success("track")
    track_job_ts = str((last_track or {}).get("finished_at") or "").strip() or None
    track_meta = repos.ops.get_meta("last_track_sync")
    track_meta_ts = str(track_meta or "").strip() or None
    last_track_sync = screening._pick_latest_timestamp(track_job_ts, track_meta_ts)
    return {
        "status": "ok" if db_ok else "degraded",
        "version": __version__,
        "db": db_ok,
        "db_size_mb": db.size_mb(),
        "last_screen_run": last_screen_run,
        "last_track_sync": last_track_sync,
    }


RETIRED_LEGACY_SOURCE_IDS: tuple[str, ...] = (
    "legacy:screener",
    "sse_share",
    "szse_share",
    "fund_nav",
    "csi_weight",
    "cni_weight",
    "csi_cons",
)

_LEGACY_SOURCE_IDS = frozenset({
    *RETIRED_LEGACY_SOURCE_IDS,
    "tencent:bars:us_etf",
})


def prune_legacy_sources(repos: Repos) -> int:
    """清理已完成迁移/下线的历史 source_status 记录。"""
    return repos.ops.delete_sources(RETIRED_LEGACY_SOURCE_IDS)


def source_list(repos: Repos, settings: Settings | None = None) -> list[dict]:
    cfg = settings or get_settings()
    stored = {s["source_id"]: s for s in repos.ops.sources()}
    try:
        live = {s["source_id"]: s for s in get_registry().states()}
    except Exception:  # noqa: BLE001
        live = {}
    out = []
    seen: set[str] = set()
    for sid in sorted(set(stored) | set(live) | {"tencent", "fuyao", "ifind"}):
        if sid in _LEGACY_SOURCE_IDS:
            continue
        base = stored.get(sid, {})
        state = live.get(sid, {})
        kind = base.get("kind") or state.get("kind") or "market"
        if kind == "derived":
            continue
        if kind == "legacy" and sid not in live:
            continue
        name = base.get("name") or state.get("name") or sid
        error = state.get("error") or base.get("error")
        if sid == "fuyao":
            name = "浮摇数据 (fuyao)"
            if not cfg.fuyao_api_key and not error:
                error = "未配置 FINHUB_FUYAO_API_KEY"
        elif sid == "ifind":
            name = "同花顺 iFinD"
            if not (cfg.ifind_refresh_token or cfg.ifind_access_token) and not error:
                error = "未配置 FINHUB_IFIND_REFRESH_TOKEN"
        seen.add(sid)
        out.append({
            "id": sid,
            "name": name,
            "kind": kind,
            "data_date": base.get("data_date") or state.get("data_date"),
            "last_ok_at": base.get("last_ok_at") or state.get("last_ok_at"),
            "stale": bool(base.get("stale", False)),
            "latency_ms": state.get("latency_ms") or base.get("latency_ms"),
            "error": error,
        })
    ic = intraday_cache_status(cfg)
    out.append({
        "id": "baostock",
        "name": "Baostock (5分钟K线)",
        "kind": "intraday",
        "data_date": ic.get("end_day") if ic.get("exists") else None,
        "last_ok_at": None,
        "stale": False,
        "latency_ms": None,
        "error": None if cfg.baostock_enabled else "已禁用 (FINHUB_BAOSTOCK_ENABLED=false)",
    })
    return out


_CACHE_LOCK = threading.Lock()
_COUNTS_TTL_SECONDS = 300.0
_COUNTS_CACHE: dict[str, tuple[float, dict[str, int]]] = {}
_INTRADAY_CACHE: dict[str, tuple[int, int, dict]] = {}


def _cached_counts(db, *, refresh: bool = False) -> dict[str, int]:
    key = str(getattr(db, "path", "default"))
    now = time.monotonic()
    if not refresh:
        with _CACHE_LOCK:
            hit = _COUNTS_CACHE.get(key)
            if hit and (now - hit[0]) < _COUNTS_TTL_SECONDS:
                return dict(hit[1])
    counts = db.counts()
    with _CACHE_LOCK:
        _COUNTS_CACHE[key] = (time.monotonic(), dict(counts))
    return counts


def intraday_cache_status(settings: Settings | None = None, *, refresh: bool = False) -> dict:
    """读取 5 分钟回测缓存库（intraday.sqlite3）体量与覆盖概况。"""
    import sqlite3

    cfg = settings or get_settings()
    path = cfg.intraday_cache_path
    if not path.exists():
        return {"exists": False, "path": str(path), "size_mb": 0.0, "codes_5m": 0}
    stat = path.stat()
    key = str(path)
    stats_file = path.with_name(path.name + ".stats.json")
    if not refresh:
        with _CACHE_LOCK:
            hit = _INTRADAY_CACHE.get(key)
            if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
                return dict(hit[2])
        try:
            if stats_file.exists():
                saved = json.loads(stats_file.read_text(encoding="utf-8"))
                if saved.get("mtime_ns") == stat.st_mtime_ns and saved.get("size") == stat.st_size:
                    payload = dict(saved["data"])
                    with _CACHE_LOCK:
                        _INTRADAY_CACHE[key] = (stat.st_mtime_ns, stat.st_size, dict(payload))
                    return payload
        except (OSError, ValueError, KeyError, TypeError):
            pass
    size_mb = round(stat.st_size / (1024 * 1024), 2)
    codes_5m = 0
    bars_5m = 0
    min_day = None
    max_day = None
    try:
        conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        try:
            row = conn.execute(
                "SELECT COUNT(DISTINCT code), COUNT(*), MIN(trading_day), MAX(trading_day) "
                "FROM bars WHERE frequency='5'"
            ).fetchone()
            if row:
                codes_5m = int(row[0] or 0)
                bars_5m = int(row[1] or 0)
                min_day = row[2]
                max_day = row[3]
        finally:
            conn.close()
    except sqlite3.Error:
        pass
    result = {
        "exists": True,
        "path": str(path),
        "size_mb": size_mb,
        "codes_5m": codes_5m,
        "bars_5m": bars_5m,
        "start_day": min_day,
        "end_day": max_day,
    }
    with _CACHE_LOCK:
        _INTRADAY_CACHE[key] = (stat.st_mtime_ns, stat.st_size, dict(result))
    try:
        stats_file.write_text(
            json.dumps({"mtime_ns": stat.st_mtime_ns, "size": stat.st_size, "data": result}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass
    return result


def status(repos: Repos, db, settings: Settings | None = None, *, refresh: bool = False) -> dict:
    counts = _cached_counts(db, refresh=refresh)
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
        "intraday_cache": intraday_cache_status(settings, refresh=refresh),
        "sources": source_list(repos, settings=settings),
        "jobs": jobs,
        "counts": counts,
        "stale_assets": stale,
    }


def record_audit(repos: Repos, actor: str, action: str, detail: dict | None = None) -> None:
    """写入运维操作审计日志。"""
    repos.ops.audit(actor, action, detail)


def issue_csrf_token(repos: Repos, ttl_seconds: int) -> str:
    """生成并持久化一次性/短期 CSRF Token，避免路由层直连 repos.ops。"""
    import secrets

    token = secrets.token_urlsafe(24)
    repos.ops.create_csrf(token, ttl_seconds)
    return token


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
