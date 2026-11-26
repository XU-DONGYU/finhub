"""同步管线：把旧系统的最新行情/份额增量搬进 finhub，再重算物化结果。

过渡期策略（旧服务仍在跑）：
- 日 K：从旧 grid-screener DB 增量复制（旧服务每天 16:40 更新）。
- ETF 份额/净值/指数权重：从旧 ashare DB 增量复制（旧服务每天 08:35 更新），再重建信号。
- 龙虎榜：fuyao 实时拉取。
长期可直接改用 sources 里的腾讯/fuyao/iFinD 适配器，服务层接口不变。
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from ..api.deps import get_registry
from ..db.connection import Database
from ..db.repositories import Repos, now_iso
from ..migration import migrate_ashare
from . import screening, tracking

log = logging.getLogger(__name__)


def _ro(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def sync_legacy_bars(db: Database, screener_db: str | Path) -> dict:
    path = Path(screener_db)
    if not path.exists():
        return {"skipped": f"not found: {path}"}
    with db.read() as conn:
        row = conn.execute("SELECT MAX(date) FROM bar_daily").fetchone()
        last = row[0] if row and row[0] else "1900-01-01"
    # 最近 30 天按旧库实际值回填：实时源只补新行、成交额为估算；
    # 旧 screener 次日写入真实成交额后，这里用 REPLACE 覆盖估算值。
    try:
        since = (dt.date.fromisoformat(last) - dt.timedelta(days=30)).isoformat()
    except ValueError:
        since = "1900-01-01"
    with db.read() as conn:
        key_to_id = {(r["asset"], r["code"]): int(r["id"]) for r in conn.execute(
            "SELECT id, asset, code FROM instrument")}
    old = _ro(path)
    rows = old.execute(
        """SELECT s.asset, s.code, p.date, p.open, p.high, p.low, p.close, p.volume, p.amount
           FROM prices p JOIN symbols s ON s.symbol_id=p.symbol_id
           WHERE p.date >= ?""", (since,))
    batch = []
    count = 0
    with db.write() as conn:
        for r in rows:
            iid = key_to_id.get((r["asset"], r["code"]))
            if not iid:
                continue
            adjust = "none" if r["asset"] == "cb" else "qfq"
            batch.append((iid, r["date"], r["open"], r["high"], r["low"], r["close"],
                          r["volume"], r["amount"], adjust, "legacy:screener", now_iso()))
            if len(batch) >= 20000:
                conn.executemany(
                    """INSERT INTO bar_daily(instrument_id, date, open, high, low,
                           close, volume, amount, adjust, source, ingested_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(instrument_id, date, adjust) DO UPDATE SET
                           open=excluded.open, high=excluded.high, low=excluded.low,
                           close=excluded.close, volume=excluded.volume,
                           amount=excluded.amount, source=excluded.source,
                           ingested_at=excluded.ingested_at""", batch)
                count += len(batch)
                batch.clear()
        if batch:
            conn.executemany(
                """INSERT INTO bar_daily(instrument_id, date, open, high, low,
                       close, volume, amount, adjust, source, ingested_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(instrument_id, date, adjust) DO UPDATE SET
                       open=excluded.open, high=excluded.high, low=excluded.low,
                       close=excluded.close, volume=excluded.volume,
                       amount=excluded.amount, source=excluded.source,
                       ingested_at=excluded.ingested_at""", batch)
            count += len(batch)
    old.close()
    log.info("synced legacy bars since %s: %s", since, count)
    if count:
        try:
            with db.read() as conn:
                newest = conn.execute("SELECT MAX(date) FROM bar_daily").fetchone()[0]
            # 通过 ops 仓库记录数据源状态（避免 sync 直接写 SQL）
            from ..db.repositories import OpsRepository
            OpsRepository(db).set_source("legacy:screener", "旧筛选器日K", kind="legacy",
                                         data_date=newest, ok=True)
        except Exception:  # noqa: BLE001
            pass
    return {"since": since, "rows": count}


def sync_live_bars(db: Database, repos: Repos, *,
                   assets: tuple[str, ...] = ("stock", "etf", "cb", "us_etf"),
                   days: int = 10, workers: int = 8) -> dict:
    """用腾讯行情补齐 ETF / 可转债 / 美股 ETF 的最近日 K。

    旧 screener 对这三类资产的日 K 偶有滞后；腾讯日 K 不带成交额，
    新交易日按 volume×close 估算 amount（仅用于流动性排序，并在 source 标注 est）。
    """
    registry = get_registry()
    out: dict[str, dict] = {}
    today = dt.date.today().isoformat()
    for asset in assets:
        infos = repos.instrument.list_by_asset(asset)
        if not infos:
            continue
        with db.read() as conn:
            latest_map = {int(r["instrument_id"]): r["d"]
                          for r in conn.execute(
                              """SELECT instrument_id, MAX(date) AS d FROM bar_daily
                                 WHERE adjust=? GROUP BY instrument_id""",
                              ("none" if asset == "cb" else "qfq",))}
        targets = [it for it in infos if (latest_map.get(int(it["id"])) or "") < today]
        adjust = "none" if asset == "cb" else "qfq"
        ok = failed = skipped = inserted = 0

        def fetch(info: dict):
            try:
                bars = registry.bars(info["code"], days, asset=asset, adjust=adjust)
                return info, bars, None
            except Exception as exc:  # noqa: BLE001
                return info, [], exc

        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(fetch, info) for info in targets]
            for fut in as_completed(futures):
                info, bars, exc = fut.result()
                if exc is not None:
                    failed += 1
                    continue
                if not bars:
                    skipped += 1
                    continue
                payload = []
                for b in bars:
                    amount = b.amount
                    if not amount and b.volume and b.close:
                        amount = round(b.volume * b.close, 2)  # 估算成交额
                    payload.append({"date": b.date, "open": b.open, "high": b.high,
                                    "low": b.low, "close": b.close,
                                    "volume": b.volume, "amount": amount})
                inserted += repos.bar.insert_ignore_many(int(info["id"]), payload,
                                                         adjust=adjust,
                                                         source=f"tencent:est_amount")
                ok += 1
        out[asset] = {"total": len(infos), "fetched": ok, "failed": failed,
                      "skipped": skipped, "rows": inserted}
        if inserted:
            try:
                with db.read() as conn:
                    newest = conn.execute(
                        """SELECT MAX(b.date) FROM bar_daily b JOIN instrument i
                           ON i.id=b.instrument_id WHERE i.asset=? AND b.adjust=?""",
                        (asset, adjust)).fetchone()[0]
                repos.ops.set_source(f"tencent:bars:{asset}", f"腾讯日K {asset}",
                                     kind="market", data_date=newest, ok=True)
            except Exception:  # noqa: BLE001
                pass
    return out


def sync_ashare(db: Database, ashare_db: str | Path, www_root: str | Path | None,
                repos: Repos | None = None) -> dict:
    if not Path(ashare_db).exists():
        return {"skipped": f"not found: {ashare_db}"}
    result = migrate_ashare(db, ashare_db, www_root)
    if repos is not None:
        with db.read() as conn:
            share = conn.execute("SELECT MAX(day) FROM etf_share WHERE status='final'").fetchone()[0]
            nav = conn.execute("SELECT MAX(day) FROM etf_nav").fetchone()[0]
            weight = conn.execute("SELECT MAX(weight_date) FROM index_weight").fetchone()[0]
            cons = conn.execute("SELECT MAX(cons_date) FROM index_member").fetchone()[0]
        for sid, name, date in (
            ("sse_share", "上海证券交易所 ETF 份额", share),
            ("szse_share", "深圳证券交易所 ETF 份额", share),
            ("fund_nav", "ETF 单位净值（第三方）", nav),
            ("csi_weight", "中证指数月末权重", weight),
            ("cni_weight", "国证指数月末权重", weight),
            ("csi_cons", "中证指数每日成分", cons),
        ):
            try:
                repos.ops.set_source(sid, name, kind="official", data_date=date, ok=bool(date))
            except Exception:  # noqa: BLE001
                pass
    return result


def sync_all(db: Database, repos: Repos, *, screener_db: str, ashare_db: str,
             ashare_www: str | None, do_screen: bool = True, do_track: bool = True,
             do_dragon: bool = True) -> dict:
    out: dict = {}
    try:
        out["bars"] = sync_legacy_bars(db, screener_db)
    except Exception as exc:  # noqa: BLE001
        out["bars"] = {"error": str(exc)}
    try:
        out["ashare"] = sync_ashare(db, ashare_db, ashare_www, repos)
    except Exception as exc:  # noqa: BLE001
        out["ashare"] = {"error": str(exc)}
    if do_screen:
        try:
            out["live_bars"] = sync_live_bars(db, repos)
            out["screen"] = screening.run_screen(repos, trigger="sync")
        except Exception as exc:  # noqa: BLE001
            out["screen"] = {"error": str(exc)}
    if do_track:
        try:
            out["track"] = tracking.rebuild_all(repos)
        except Exception as exc:  # noqa: BLE001
            out["track"] = {"error": str(exc)}
    if do_dragon:
        try:
            out["dragon"] = tracking.dragon_tiger_sync(repos)
        except Exception as exc:  # noqa: BLE001
            out["dragon"] = {"error": str(exc)}
    return out
