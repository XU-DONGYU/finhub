"""旧系统数据迁移：grid-screener SQLite + ashare SQLite → finhub SQLite。

在服务器上运行（读本地旧库，不联网）：
    python -m finhub.cli migrate \
        --screener-db /srv/grid-screener/data/grid_screener.db \
        --ashare-db /srv/ashare/state/ashare.db \
        --ashare-www /srv/ashare/www/ashare/data
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3
from pathlib import Path

from .db.connection import Database
from .db.repositories import dumps, now_iso

log = logging.getLogger(__name__)

BATCH = 50_000

ETF_META = {
    "510300": ("沪深300ETF华泰柏瑞", "华泰柏瑞", "000300", "SH"),
    "510310": ("沪深300ETF易方达", "易方达", "000300", "SH"),
    "510330": ("沪深300ETF华夏", "华夏", "000300", "SH"),
    "159919": ("沪深300ETF嘉实", "嘉实", "000300", "SZ"),
    "510050": ("上证50ETF华夏", "华夏", "000016", "SH"),
    "510100": ("上证50ETF易方达", "易方达", "000016", "SH"),
    "510500": ("中证500ETF南方", "南方", "000905", "SH"),
    "512500": ("中证500ETF华夏", "华夏", "000905", "SH"),
    "159922": ("中证500ETF嘉实", "嘉实", "000905", "SZ"),
    "512100": ("中证1000ETF南方", "南方", "000852", "SH"),
    "560010": ("中证1000ETF广发", "广发", "000852", "SH"),
    "159845": ("中证1000ETF华夏", "华夏", "000852", "SZ"),
    "159629": ("中证1000ETF富国", "富国", "000852", "SZ"),
    "588000": ("科创50ETF华夏", "华夏", "000688", "SH"),
    "588080": ("科创50ETF易方达", "易方达", "000688", "SH"),
    "588050": ("科创50ETF工银", "工银瑞信", "000688", "SH"),
    "159915": ("创业板ETF易方达", "易方达", "399006", "SZ"),
    "159952": ("创业板ETF广发", "广发", "399006", "SZ"),
    "159977": ("创业板ETF天弘", "天弘", "399006", "SZ"),
    "563360": ("A500ETF华泰柏瑞", "华泰柏瑞", "000510", "SH"),
    "512050": ("A500ETF华夏", "华夏", "000510", "SH"),
    "563800": ("A500ETF广发", "广发", "000510", "SH"),
    "159338": ("中证A500ETF国泰", "国泰", "000510", "SZ"),
    "159352": ("A500ETF南方", "南方", "000510", "SZ"),
    "159361": ("A500ETF易方达", "易方达", "000510", "SZ"),
    "159351": ("A500ETF嘉实", "嘉实", "000510", "SZ"),
}


def _open_ro(path: str | Path) -> sqlite3.Connection:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(path)
    conn = sqlite3.connect(f"file:{p.as_posix()}?mode=ro", uri=True, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _instrument_id(conn: sqlite3.Connection, asset: str, code: str) -> int | None:
    row = conn.execute("SELECT id FROM instrument WHERE asset=? AND code=?", (asset, code)).fetchone()
    return int(row["id"]) if row else None


def _upsert_instrument(conn: sqlite3.Connection, asset: str, code: str, name: str,
                       exchange: str | None = None, market: str | None = None,
                       listing_date: str | None = None, sector: str | None = None,
                       extra: dict | None = None) -> int:
    conn.execute(
        """INSERT INTO instrument(asset, code, name, exchange, market, listing_date,
               sector, is_st, is_active, extra, updated_at)
           VALUES(?,?,?,?,?,?,?,0,1,?,?)
           ON CONFLICT(asset, code) DO UPDATE SET
               name=excluded.name,
               exchange=COALESCE(excluded.exchange, instrument.exchange),
               market=COALESCE(excluded.market, instrument.market),
               listing_date=COALESCE(excluded.listing_date, instrument.listing_date),
               sector=COALESCE(excluded.sector, instrument.sector),
               extra=COALESCE(excluded.extra, instrument.extra),
               updated_at=excluded.updated_at""",
        (asset, code, name, exchange, market, listing_date, sector, dumps(extra), now_iso()))
    row = conn.execute("SELECT id FROM instrument WHERE asset=? AND code=?", (asset, code)).fetchone()
    return int(row["id"])


def migrate_screener(db: Database, path: str | Path) -> dict:
    old = _open_ro(path)
    asset_rows = {r["asset"]: int(r["n"]) for r in old.execute(
        "SELECT asset, COUNT(*) AS n FROM symbols GROUP BY asset")}
    id_map: dict[int, int] = {}
    sid_asset: dict[int, str] = {}
    run_stats = {}
    meta = {r["key"]: r["value"] for r in old.execute("SELECT key, value FROM meta")}
    with db.write() as conn:
        for r in old.execute("SELECT * FROM symbols ORDER BY symbol_id"):
            d = dict(r)
            extra = json.loads(d["extra"]) if d.get("extra") else None
            market = str(d["market"]) if d.get("market") is not None else None
            iid = _upsert_instrument(conn, d["asset"], d["code"], d["name"],
                                     exchange=d.get("exchange"), market=market,
                                     listing_date=d.get("listing_date"),
                                     sector=d.get("sector"), extra=extra)
            id_map[int(d["symbol_id"])] = iid
            sid_asset[int(d["symbol_id"])] = d["asset"]
        log.info("migrated instruments: %s", len(id_map))

        # 日 K
        cur = old.execute("SELECT symbol_id, date, open, high, low, close, volume, amount FROM prices")
        batch = []
        total = 0
        for r in cur:
            iid = id_map.get(int(r["symbol_id"]))
            if not iid:
                continue
            asset = sid_asset.get(int(r["symbol_id"]), "stock")
            adjust = "none" if asset == "cb" else "qfq"
            batch.append((iid, r["date"], r["open"], r["high"], r["low"], r["close"],
                          r["volume"], r["amount"], adjust, now_iso()))
            if len(batch) >= BATCH:
                conn.executemany(
                    """INSERT OR IGNORE INTO bar_daily(instrument_id, date, open, high, low,
                           close, volume, amount, adjust, source, ingested_at)
                       VALUES(?,?,?,?,?,?,?,?,?, 'legacy', ?)""", batch)
                total += len(batch)
                batch.clear()
                conn.commit()
        if batch:
            conn.executemany(
                """INSERT OR IGNORE INTO bar_daily(instrument_id, date, open, high, low,
                       close, volume, amount, adjust, source, ingested_at)
                   VALUES(?,?,?,?,?,?,?,?,?, 'legacy', ?)""", batch)
            total += len(batch)
        conn.commit()
        log.info("migrated bars: %s", total)

        # 指标
        cols = ["symbol_id", "asset", "as_of", "start_date", "n_days", "close", "prev_close",
                "change_pct", "vol_ann", "atr", "atr_pct", "amp20", "adf_tau", "adf_p",
                "adf_p_resid", "hurst", "ar1_b", "half_life", "adx", "p20", "p50", "p80",
                "ch_width", "crossings", "slope_ann", "avg_amount", "amount_min20", "turnover",
                "limit_ratio", "suspend_ratio", "extra"]
        for r in old.execute("SELECT * FROM metrics"):
            d = dict(r)
            iid = id_map.get(int(d["symbol_id"]))
            if not iid:
                continue
            conn.execute(
                f"""INSERT OR REPLACE INTO metric(instrument_id, {','.join(cols[1:])}, updated_at)
                    VALUES(?,{','.join('?' for _ in cols[1:])},?)""",
                [iid] + [d.get(c) for c in cols[1:]] + [now_iso()])

        # 可转债条款
        cb_cols = ["symbol_id", "stock_code", "stock_name", "conv_price", "conv_value",
                   "premium_rate", "pure_bond_value", "pure_bond_premium", "double_low",
                   "redeem_trig_price", "put_trig_price", "maturity_price", "remain_years",
                   "issue_scale", "rating", "rating_rank", "redeem_days", "redeem_need",
                   "redeem_progress", "redeem_triggered", "redeem_note", "ytm",
                   "start_convert_date", "expire_date", "coupon_json", "extra"]
        for r in old.execute("SELECT * FROM cb_info"):
            d = dict(r)
            iid = id_map.get(int(d["symbol_id"]))
            if not iid:
                continue
            conn.execute(
                f"""INSERT OR REPLACE INTO cb_profile(instrument_id, {','.join(cb_cols[1:])}, updated_at)
                    VALUES(?,{','.join('?' for _ in cb_cols[1:])},?)""",
                [iid] + [d.get(c) for c in cb_cols[1:]] + [now_iso()])

        # 最近一次筛选结果：新建一个 run，复制 screen
        run = old.execute("SELECT * FROM runs WHERE status='done' ORDER BY run_id DESC LIMIT 1").fetchone()
        started = run["started_at"] if run else now_iso()
        finished = run["finished_at"] if run else now_iso()
        run_stats = json.loads(run["stats"]) if run and run["stats"] else {}
        cur = conn.execute(
            "INSERT INTO screen_run(started_at, finished_at, status, trigger, message, stats, data_as_of) "
            "VALUES(?,?, 'success', 'legacy', '', ?, ?)",
            (started, finished, dumps(run_stats),
             max((meta.get(f"as_of_{a}") or "" for a in ("stock", "etf", "cb", "us_etf")), default=None)))
        new_run_id = int(cur.lastrowid)
        rows = []
        for r in old.execute("SELECT * FROM screen"):
            d = dict(r)
            iid = id_map.get(int(d["symbol_id"]))
            if not iid:
                continue
            rows.append((new_run_id, iid, d["asset"], d["passed"], d["score"], d["grade"],
                         d["fail_reasons"], d["reasons"], d["flags"], d["checks"],
                         d["plan"], d["score_detail"]))
        conn.executemany(
            """INSERT OR REPLACE INTO screen_result(run_id, instrument_id, asset, passed,
                   score, grade, fail_reasons, reasons, flags, checks, plan, score_detail)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        for asset in ("stock", "etf", "cb", "us_etf"):
            conn.execute(
                """INSERT OR REPLACE INTO screen_state(asset, run_id, as_of, updated_at)
                   VALUES(?,?,?,?)""",
                (asset, new_run_id, meta.get(f"as_of_{asset}"), now_iso()))
        conn.commit()
    old.close()
    return {"instruments": len(id_map), "bars": total, "assets": asset_rows,
            "screen_run_id": new_run_id, "screen_results": len(rows)}


def migrate_ashare(db: Database, path: str | Path, www_root: str | Path | None = None) -> dict:
    old = _open_ro(path)
    names: dict[str, dict] = {}
    if www_root:
        p = Path(www_root) / "etf" / "latest.json"
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
            for it in payload.get("items", []):
                names[it["code"]] = it
        except (OSError, json.JSONDecodeError):
            pass
    with db.write() as conn:
        etf_ids: dict[str, int] = {}
        for code, (name, manager, group, exchange) in ETF_META.items():
            meta = names.get(code, {})
            iid = _upsert_instrument(conn, "etf", code, meta.get("name") or name,
                                     exchange=meta.get("exchange") or exchange,
                                     extra={"manager": meta.get("manager") or manager})
            etf_ids[code] = iid
            conn.execute(
                """INSERT OR REPLACE INTO etf_profile(instrument_id, manager, group_id, exchange,
                       cross_market, cross_market_source, updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (iid, meta.get("manager") or manager, meta.get("group_id") or group,
                 meta.get("exchange") or exchange,
                 int(bool(meta.get("cross_market"))), meta.get("cross_market_source") or "proxy",
                 now_iso()))
        # 份额 / 净值
        shares = 0
        for r in old.execute("SELECT * FROM etf_share"):
            iid = etf_ids.get(r["code"])
            if not iid:
                continue
            conn.execute(
                """INSERT OR REPLACE INTO etf_share(instrument_id, day, shares, status, fetched_at)
                   VALUES(?,?,?,?,?)""",
                (iid, r["day"], int(r["shares"]), r["status"], r["fetched_at"] or now_iso()))
            shares += 1
        navs = 0
        for r in old.execute("SELECT * FROM etf_nav"):
            iid = etf_ids.get(r["code"])
            if not iid:
                continue
            conn.execute(
                """INSERT OR REPLACE INTO etf_nav(instrument_id, day, nav, close, source)
                   VALUES(?,?,?,?,?)""",
                (iid, r["day"], r["nav"], r["close"], "legacy:ashare"))
            navs += 1
        # 交易日历
        cal = [(r["day"], r["calendar_ver"]) for r in old.execute("SELECT day, calendar_ver FROM trade_calendar")]
        conn.executemany("INSERT OR REPLACE INTO trade_calendar(day, calendar_ver) VALUES(?,?)", cal)
        # 成分 / 权重
        members = 0
        for r in old.execute("SELECT * FROM index_cons"):
            conn.execute(
                """INSERT OR REPLACE INTO index_member(index_code, cons_date, stock_code, name)
                   VALUES(?,?,?,?)""", (r["index_code"], r["cons_date"], r["stock_code"], r["name"]))
            members += 1
        weights = 0
        for r in old.execute("SELECT * FROM index_weight"):
            conn.execute(
                """INSERT OR REPLACE INTO index_weight(index_code, weight_date, stock_code,
                       name, industry, weight, mv)
                   VALUES(?,?,?,?,?,?,?)""",
                (r["index_code"], r["weight_date"], r["stock_code"], r["name"],
                 r["industry"], r["weight"], r["mv"]))
            weights += 1
        # 指数收盘
        closes = 0
        for r in old.execute("SELECT * FROM index_close"):
            conn.execute("INSERT OR REPLACE INTO index_close(index_code, day, close) VALUES(?,?,?)",
                         (r["index_code"], r["day"], r["close"]))
            closes += 1
        conn.commit()
    old.close()
    return {"etfs": len(etf_ids), "shares": shares, "navs": navs,
            "calendar": len(cal), "members": members, "weights": weights, "index_close": closes}


def migrate_legacy(db: Database, *, screener_db: str, ashare_db: str,
                   ashare_www: str | None = None, rebuild: bool = True) -> dict:
    db.init()
    out: dict = {"screener": None, "ashare": None, "rebuild": None}
    if Path(screener_db).exists():
        out["screener"] = migrate_screener(db, screener_db)
    else:
        out["screener"] = {"skipped": f"not found: {screener_db}"}
    if Path(ashare_db).exists():
        out["ashare"] = migrate_ashare(db, ashare_db, ashare_www)
    else:
        out["ashare"] = {"skipped": f"not found: {ashare_db}"}
    if rebuild and out["ashare"] and not out["ashare"].get("skipped"):
        from .api.deps import Repos
        from .db.repositories import (BarRepository, InstrumentRepository, MetricRepository,
                                      OpsRepository, ScreenRepository, TrackRepository)
        from .services import tracking
        repos = Repos(
            instrument=InstrumentRepository(db),
            bar=BarRepository(db),
            metric=MetricRepository(db),
            screen=ScreenRepository(db),
            track=TrackRepository(db),
            ops=OpsRepository(db),
        )
        try:
            out["rebuild"] = tracking.rebuild_all(repos)
        except Exception as exc:  # noqa: BLE001
            out["rebuild"] = {"error": str(exc)}
    return out
