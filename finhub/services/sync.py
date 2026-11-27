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


def sync_all(db: Database, repos: Repos, *, screener_db: str | None = None, ashare_db: str,
             ashare_www: str | None, do_screen: bool = True, do_track: bool = True,
             do_dragon: bool = True) -> dict:
    out: dict = {}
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
