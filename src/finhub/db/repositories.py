"""Repository 层：所有 SQL 集中在这里，API/服务层不直接写 SQL。

单元工作（Unit of Work）：写操作通过 `Database.write()` 的单一事务完成。
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Iterator, Sequence

from .connection import Database
from ..core import metrics_canonical

JSON_FIELDS = {
    "extra", "fail_reasons", "reasons", "flags", "checks", "plan", "score_detail",
    "stats", "payload", "ind_dist", "meta", "coupon_json",
}

# DB（metric 表）里存的是小数比例；API 层统一输出百分数（2.2 表示 2.2%）。
# 规范见 finhub.core.metrics_canonical；排序仍在 SQL 里按原始比例做，顺序不受换算影响。
PERCENT_FIELDS = ("change_pct", "vol_ann", "atr_pct", "amp20", "ch_width", "slope_ann")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def dumps(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}


class InstrumentRepository:
    def __init__(self, db: Database):
        self.db = db

    def upsert(self, asset: str, code: str, name: str, *, exchange: str | None = None,
               market: str | None = None, listing_date: str | None = None,
               sector: str | None = None, is_st: bool = False, is_active: bool = True,
               extra: dict | None = None) -> int:
        now = now_iso()
        with self.db.write() as conn:
            conn.execute(
                """INSERT INTO instrument(asset, code, name, exchange, market, listing_date,
                       sector, is_st, is_active, extra, updated_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(asset, code) DO UPDATE SET
                       name=excluded.name,
                       exchange=COALESCE(excluded.exchange, instrument.exchange),
                       market=COALESCE(excluded.market, instrument.market),
                       listing_date=COALESCE(excluded.listing_date, instrument.listing_date),
                       sector=COALESCE(excluded.sector, instrument.sector),
                       is_st=excluded.is_st,
                       is_active=excluded.is_active,
                       extra=COALESCE(excluded.extra, instrument.extra),
                       updated_at=excluded.updated_at""",
                (asset, code, name, exchange, market, listing_date, sector,
                 int(is_st), int(is_active), dumps(extra), now),
            )
            row = conn.execute("SELECT id FROM instrument WHERE asset=? AND code=?",
                               (asset, code)).fetchone()
            return int(row["id"])

    def upsert_many(self, items: Iterable[dict]) -> int:
        count = 0
        now = now_iso()
        with self.db.write() as conn:
            for it in items:
                conn.execute(
                    """INSERT INTO instrument(asset, code, name, exchange, market, listing_date,
                           sector, is_st, is_active, extra, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(asset, code) DO UPDATE SET
                           name=excluded.name,
                           exchange=COALESCE(excluded.exchange, instrument.exchange),
                           market=COALESCE(excluded.market, instrument.market),
                           listing_date=COALESCE(excluded.listing_date, instrument.listing_date),
                           sector=COALESCE(excluded.sector, instrument.sector),
                           is_st=excluded.is_st,
                           is_active=excluded.is_active,
                           extra=COALESCE(excluded.extra, instrument.extra),
                           updated_at=excluded.updated_at""",
                    (it["asset"], it["code"], it["name"], it.get("exchange"), it.get("market"),
                     it.get("listing_date"), it.get("sector"), int(bool(it.get("is_st"))),
                     int(it.get("is_active", True)), dumps(it.get("extra")), now),
                )
                count += 1
        return count

    def get_id(self, asset: str, code: str) -> int | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT id FROM instrument WHERE asset=? AND code=?",
                               (asset, code)).fetchone()
            return int(row["id"]) if row else None

    def get(self, asset: str, code: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM instrument WHERE asset=? AND code=?",
                               (asset, code)).fetchone()
            out = row_to_dict(row)
            if out:
                out["extra"] = loads(out.get("extra"), {})
                out["is_st"] = bool(out["is_st"])
                out["is_active"] = bool(out["is_active"])
            return out

    def list_by_asset(self, asset: str, *, active_only: bool = True) -> list[dict]:
        sql = "SELECT * FROM instrument WHERE asset=?"
        args: list[Any] = [asset]
        if active_only:
            sql += " AND is_active=1"
        sql += " ORDER BY code"
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def list_stocks_for_compare(self) -> list[dict]:
        """仅读取全市场对比所需的轻量化活跃股票元数据列，跳过 extra 大字段。"""
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT id, code, name, exchange, market, listing_date, sector, is_st
                FROM instrument
                WHERE asset='stock' AND is_active=1
                ORDER BY code
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def upsert_stock_caps(self, rows: Iterable[dict[str, Any]]) -> int:
        """批量写入或更新股票总股本与参考市值（元/股）。"""
        payload = list(rows)
        if not payload:
            return 0
        now = now_iso()
        with self.db.write() as conn:
            conn.executemany(
                """
                INSERT INTO stock_cap(
                    instrument_id, total_shares, total_mv, float_mv,
                    ref_price, as_of, source, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(instrument_id) DO UPDATE SET
                    total_shares=COALESCE(excluded.total_shares, stock_cap.total_shares),
                    total_mv=COALESCE(excluded.total_mv, stock_cap.total_mv),
                    float_mv=COALESCE(excluded.float_mv, stock_cap.float_mv),
                    ref_price=COALESCE(excluded.ref_price, stock_cap.ref_price),
                    as_of=COALESCE(excluded.as_of, stock_cap.as_of),
                    source=excluded.source,
                    updated_at=excluded.updated_at
                """,
                [
                    (
                        int(r["instrument_id"]),
                        r.get("total_shares"),
                        r.get("total_mv"),
                        r.get("float_mv"),
                        r.get("ref_price"),
                        r.get("as_of"),
                        str(r.get("source") or "tencent"),
                        now,
                    )
                    for r in payload
                ],
            )
        return len(payload)

    def load_stock_caps(self) -> dict[int, dict[str, Any]]:
        """读取全市场股票总股本与最新市值快照，按 instrument_id 索引。"""
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT instrument_id, total_shares, total_mv, float_mv, ref_price, as_of FROM stock_cap"
            ).fetchall()
            return {int(r["instrument_id"]): dict(r) for r in rows}

    def count_by_asset(self) -> dict[str, int]:
        with self.db.read() as conn:
            return {r["asset"]: int(r["n"]) for r in conn.execute(
                "SELECT asset, COUNT(*) AS n FROM instrument GROUP BY asset")}


class BarRepository:
    def __init__(self, db: Database):
        self.db = db

    def upsert_many(self, instrument_id: int, bars: Sequence[dict], *,
                    adjust: str = "qfq", source: str = "") -> int:
        if not bars:
            return 0
        now = now_iso()
        rows = [(instrument_id, b["date"], b.get("open"), b.get("high"), b.get("low"),
                 b.get("close"), b.get("volume") or 0, b.get("amount") or 0,
                 adjust, source, now) for b in bars]
        with self.db.write() as conn:
            conn.executemany(
                """INSERT INTO bar_daily(instrument_id, date, open, high, low, close,
                       volume, amount, adjust, source, ingested_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(instrument_id, date, adjust) DO UPDATE SET
                       open=excluded.open, high=excluded.high, low=excluded.low,
                       close=excluded.close, volume=excluded.volume, amount=excluded.amount,
                       source=excluded.source, ingested_at=excluded.ingested_at""",
                rows,
            )
        return len(rows)

    def insert_ignore_many(self, instrument_id: int, bars: Sequence[dict], *,
                           adjust: str = "qfq", source: str = "") -> int:
        """只补新交易日，不覆盖已有成交额（实时源不带成交额）。"""
        if not bars:
            return 0
        now = now_iso()
        rows = [(instrument_id, b["date"], b.get("open"), b.get("high"), b.get("low"),
                 b.get("close"), b.get("volume") or 0, b.get("amount") or 0,
                 adjust, source, now) for b in bars]
        with self.db.write() as conn:
            conn.executemany(
                """INSERT OR IGNORE INTO bar_daily(instrument_id, date, open, high, low,
                       close, volume, amount, adjust, source, ingested_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""", rows)
        return len(rows)

    def upsert_prefer_real_many(self, instrument_id: int, bars: Sequence[dict], *,
                                adjust: str = "qfq", source: str = "") -> int:
        """插入新日 K；若遇冲突且新行带真实成交额，仅升级估算/缺失行，绝不用估算行覆盖真实成交额。"""
        if not bars:
            return 0
        now = now_iso()
        rows = [
            (
                instrument_id,
                b["date"],
                b.get("open"),
                b.get("high"),
                b.get("low"),
                b.get("close"),
                b.get("volume") or 0,
                b.get("amount") or 0,
                adjust,
                str(b.get("source") or source),
                now,
            )
            for b in bars
        ]
        with self.db.write() as conn:
            before = conn.total_changes
            conn.executemany(
                """INSERT INTO bar_daily(instrument_id, date, open, high, low, close,
                       volume, amount, adjust, source, ingested_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(instrument_id, date, adjust) DO UPDATE SET
                       open=excluded.open,
                       high=excluded.high,
                       low=excluded.low,
                       close=excluded.close,
                       volume=excluded.volume,
                       amount=excluded.amount,
                       source=excluded.source,
                       ingested_at=excluded.ingested_at
                   WHERE excluded.source != 'tencent:est_amount'
                     AND excluded.amount > 0
                     AND (bar_daily.source = 'tencent:est_amount'
                          OR bar_daily.amount IS NULL
                          OR bar_daily.amount <= 0)""",
                rows,
            )
            return conn.total_changes - before

    def upgrade_est_amounts(self, rows: Sequence[tuple[int, str, str, float, str]]) -> int:
        """用真实成交额批量升级仍为估算/缺失的 bar_daily 行。

        rows 每项为 (instrument_id, date, adjust, amount, source)。
        """
        now = now_iso()
        payload = [
            (float(amount), str(src), now, int(iid), str(date), str(adjust))
            for iid, date, adjust, amount, src in rows
            if amount is not None and float(amount) > 0 and src and src != "tencent:est_amount"
        ]
        if not payload:
            return 0
        with self.db.write() as conn:
            before = conn.total_changes
            conn.executemany(
                """UPDATE bar_daily
                   SET amount=?, source=?, ingested_at=?
                   WHERE instrument_id=? AND date=? AND adjust=?
                     AND (source='tencent:est_amount' OR amount IS NULL OR amount <= 0)""",
                payload,
            )
            return conn.total_changes - before

    def list_est_amount_instruments(
        self,
        assets: Sequence[str] = ("stock", "etf"),
        *,
        lookback_days: int = 30,
        limit: int = 0,
    ) -> list[dict[str, Any]]:
        """列出近 N 天内仍存在估算/缺失成交额日 K 的活跃标的。"""
        clean_assets = [str(a) for a in assets if str(a).strip()]
        if not clean_assets:
            return []
        cutoff = (
            datetime.now(timezone.utc).astimezone().date()
            - timedelta(days=max(int(lookback_days), 1))
        ).isoformat()
        placeholders = ",".join("?" for _ in clean_assets)
        sql = f"""
            SELECT i.id, i.asset, i.code, COUNT(*) AS est_days, MAX(b.date) AS latest_est_date
            FROM bar_daily b
            JOIN instrument i ON i.id = b.instrument_id
            WHERE i.is_active = 1
              AND i.asset IN ({placeholders})
              AND b.adjust = CASE WHEN i.asset = 'cb' THEN 'none' ELSE 'qfq' END
              AND b.date >= ?
              AND (b.source = 'tencent:est_amount' OR b.amount IS NULL OR b.amount <= 0)
            GROUP BY i.id, i.asset, i.code
            ORDER BY latest_est_date DESC, i.code ASC
        """
        params: list[Any] = [*clean_assets, cutoff]
        if limit and int(limit) > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(sql, params)]

    def load(self, instrument_id: int, days: int = 750, adjust: str = "qfq") -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """SELECT date, open, high, low, close, volume, amount FROM (
                       SELECT * FROM bar_daily WHERE instrument_id=? AND adjust=?
                       ORDER BY date DESC LIMIT ?
                   ) ORDER BY date""",
                (instrument_id, adjust, days),
            ).fetchall()
            return [dict(r) for r in rows]

    def latest_date(self, instrument_id: int, adjust: str = "qfq") -> str | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT MAX(date) FROM bar_daily WHERE instrument_id=? AND adjust=?",
                (instrument_id, adjust),
            ).fetchone()
            return row[0] if row and row[0] else None

    def stream_by_asset(self, asset: str, *, adjust: str = "qfq",
                        min_days: int = 250, limit_days: int = 750) -> Iterator[tuple[int, list[dict]]]:
        """按 instrument_id 顺序流式产出 (instrument_id, bars)，避免一次载入全市场。"""
        with self.db.read() as conn:
            ids = [int(r["id"]) for r in conn.execute(
                "SELECT id FROM instrument WHERE asset=? AND is_active=1 ORDER BY id", (asset,))]
            cur = conn.cursor()
            for iid in ids:
                rows = cur.execute(
                    """SELECT date, open, high, low, close, volume, amount FROM (
                           SELECT * FROM bar_daily WHERE instrument_id=? AND adjust=?
                           ORDER BY date DESC LIMIT ?
                       ) ORDER BY date""",
                    (iid, adjust, limit_days),
                ).fetchall()
                if len(rows) >= min_days:
                    yield iid, [dict(r) for r in rows]

    def stream_tuples_by_asset(
        self,
        asset: str,
        *,
        adjust: str = "qfq",
        min_days: int = 250,
        limit_days: int = 750,
    ) -> Iterator[tuple[int, list[tuple]]]:
        """零 dict 流式产出 (instrument_id, [(date, open, high, low, close, amount), ...])。"""
        with self.db.read() as conn:
            ids = [int(r["id"]) for r in conn.execute(
                "SELECT id FROM instrument WHERE asset=? AND is_active=1 ORDER BY id", (asset,))]
            cur = conn.cursor()
            cur.row_factory = None
            for iid in ids:
                rows = cur.execute(
                    """SELECT date, open, high, low, close, amount FROM (
                           SELECT date, open, high, low, close, amount
                           FROM bar_daily WHERE instrument_id=? AND adjust=?
                           ORDER BY date DESC LIMIT ?
                       ) ORDER BY date""",
                    (iid, adjust, limit_days),
                ).fetchall()
                if len(rows) >= min_days:
                    yield iid, rows

    def series(self, instrument_id: int, days: int = 330) -> list[dict]:
        return self.load(instrument_id, days)

    def coverage(self) -> dict[str, Any]:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT MIN(date) AS start, MAX(date) AS end, COUNT(*) AS n, COUNT(DISTINCT instrument_id) AS symbols "
                "FROM bar_daily").fetchone()
            return {"start": row["start"], "end": row["end"], "rows": int(row["n"]),
                    "symbols": int(row["symbols"])}

    def stock_trading_dates(self, *, adjust: str = "qfq") -> list[str]:
        """返回本地全市场股票（active stock）已有日线日期，升序排列。

        使用基于 idx_bar_date 的递归跳跃扫描（Loose Index Scan）+ EXISTS 探针，
        避免按 instrument 回表全量扫描整张 bar_daily。
        """
        with self.db.read() as conn:
            rows = conn.execute(
                """
                WITH RECURSIVE d(dt) AS (
                    SELECT MIN(date) FROM bar_daily
                    UNION ALL
                    SELECT (SELECT MIN(date) FROM bar_daily WHERE date > dt)
                    FROM d
                    WHERE dt IS NOT NULL
                )
                SELECT dt
                FROM d
                WHERE dt IS NOT NULL
                  AND EXISTS (
                      SELECT 1
                      FROM bar_daily b
                      JOIN instrument i ON i.id = b.instrument_id
                      WHERE b.date = d.dt
                        AND b.adjust = ?
                        AND i.asset = 'stock'
                        AND i.is_active = 1
                  )
                ORDER BY dt ASC
                """,
                (adjust,),
            ).fetchall()
            return [str(r["dt"]) for r in rows]

    def snapshot_at_date(
        self,
        candidate_dates: list[str],
        *,
        adjust: str = "qfq",
        active_ids: set[int] | None = None,
    ) -> dict[int, dict[str, Any]]:
        """两阶段查询给定候选交易日序列中每只活跃股票最近一条日线。

        ``candidate_dates`` 应按日期降序排列（目标日排在最前）。
        Phase 1 直接通过 (date, adjust) 覆盖索引扫描目标日，避免 JOIN 与随机回表；
        Phase 2 仅为缺口个股走 PK (instrument_id, date, adjust) 范围扫描，避免临时排序。
        """
        ordered_dates = [d for d in dict.fromkeys(candidate_dates) if d]
        if not ordered_dates:
            return {}

        target_date = ordered_dates[0]
        result: dict[int, dict[str, Any]] = {}
        with self.db.read() as conn:
            if active_ids is None:
                active_rows = conn.execute(
                    "SELECT id FROM instrument WHERE asset='stock' AND is_active=1"
                ).fetchall()
                target_ids = {int(r["id"]) for r in active_rows}
            else:
                target_ids = set(active_ids)
            if not target_ids:
                return {}

            primary_rows = conn.execute(
                """
                SELECT instrument_id, date, close, volume, amount
                FROM bar_daily
                WHERE date = ? AND adjust = ?
                """,
                (target_date, adjust),
            ).fetchall()
            for r in primary_rows:
                iid = int(r["instrument_id"])
                if iid in target_ids:
                    result[iid] = {
                        "date": r["date"],
                        "close": r["close"],
                        "volume": r["volume"],
                        "amount": r["amount"],
                    }

            fallback_dates = ordered_dates[1:]
            missing_ids = sorted(target_ids - set(result.keys()))
            if missing_ids and fallback_dates:
                min_fb = min(fallback_dates)
                max_fb = max(fallback_dates)
                fallback_set = set(fallback_dates)
                chunk_size = 850
                for offset in range(0, len(missing_ids), chunk_size):
                    chunk = missing_ids[offset : offset + chunk_size]
                    id_placeholders = ",".join("?" for _ in chunk)
                    rows = conn.execute(
                        f"""
                        SELECT instrument_id, date, close, volume, amount
                        FROM bar_daily
                        WHERE instrument_id IN ({id_placeholders})
                          AND date BETWEEN ? AND ?
                          AND adjust = ?
                        """,
                        [*chunk, min_fb, max_fb, adjust],
                    ).fetchall()
                    for r in rows:
                        d = str(r["date"])
                        if d not in fallback_set:
                            continue
                        iid = int(r["instrument_id"])
                        prev = result.get(iid)
                        if prev is None or d > str(prev["date"]):
                            result[iid] = {
                                "date": d,
                                "close": r["close"],
                                "volume": r["volume"],
                                "amount": r["amount"],
                            }
        return result


class MetricRepository:
    def __init__(self, db: Database):
        self.db = db

    _COLS = ("instrument_id", "asset", "as_of", "start_date", "n_days", "close", "prev_close",
             "change_pct", "vol_ann", "atr", "atr_pct", "amp20", "adf_tau", "adf_p",
             "adf_p_resid", "hurst", "ar1_b", "half_life", "adx", "p20", "p50", "p80",
             "ch_width", "crossings", "slope_ann", "avg_amount", "amount_min20", "turnover",
             "limit_ratio", "suspend_ratio", "extra", "updated_at")

    def upsert_many(self, items: Sequence[dict]) -> int:
        if not items:
            return 0
        now = now_iso()
        rows = []
        for m in items:
            rows.append(tuple(
                dumps(m.get(c)) if c in JSON_FIELDS else m.get(c)
                for c in self._COLS[:-1]
            ) + (now,))
        placeholders = ",".join("?" for _ in self._COLS)
        updates = ",".join(f"{c}=excluded.{c}" for c in self._COLS[1:])
        with self.db.write() as conn:
            conn.executemany(
                f"INSERT INTO metric({','.join(self._COLS)}) VALUES({placeholders}) "
                f"ON CONFLICT(instrument_id) DO UPDATE SET {updates}", rows)
        return len(rows)

    def get(self, instrument_id: int) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM metric WHERE instrument_id=?", (instrument_id,)).fetchone()
            out = row_to_dict(row)
            if out:
                out["extra"] = loads(out.get("extra"), {})
            return out

    def all_by_asset(self, asset: str) -> dict[int, dict]:
        with self.db.read() as conn:
            out = {}
            for row in conn.execute("SELECT * FROM metric WHERE asset=?", (asset,)):
                d = dict(row)
                d["extra"] = loads(d.get("extra"), {})
                out[int(d["instrument_id"])] = d
            return out


class ScreenRepository:
    SORT_COLUMNS = {
        "score": "sr.score", "code": "i.code", "name": "i.name", "close": "m.close",
        "change_pct": "m.change_pct", "vol_ann": "m.vol_ann", "atr_pct": "m.atr_pct",
        "amp20": "m.amp20", "adf_p": "m.adf_p", "hurst": "m.hurst",
        "half_life": "m.half_life", "adx": "m.adx", "ch_width": "m.ch_width",
        "crossings": "m.crossings", "slope_ann": "m.slope_ann",
        "avg_amount": "m.avg_amount", "turnover": "m.turnover",
        "limit_ratio": "m.limit_ratio", "suspend_ratio": "m.suspend_ratio",
        "premium_rate": "c.premium_rate", "pure_bond_premium": "c.pure_bond_premium",
        "double_low": "c.double_low", "remain_years": "c.remain_years",
        "issue_scale": "c.issue_scale", "rating_rank": "c.rating_rank",
        "redeem_progress": "c.redeem_progress", "ytm": "c.ytm", "cb_price": "m.close",
    }

    def __init__(self, db: Database):
        self.db = db

    def start_run(self, trigger: str = "manual") -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO screen_run(started_at, status, trigger) VALUES(?, 'running', ?)",
                (now_iso(), trigger))
            return int(cur.lastrowid)

    def save_results(self, run_id: int, asset: str, items: Sequence[dict]) -> int:
        rows = [(run_id, int(it["instrument_id"]), asset, int(bool(it.get("passed"))),
                 it.get("score"), it.get("grade"), dumps(it.get("fail_reasons")),
                 dumps(it.get("reasons")), dumps(it.get("flags")), dumps(it.get("checks")),
                 dumps(it.get("plan")), dumps(it.get("score_detail"))) for it in items]
        with self.db.write() as conn:
            conn.executemany(
                """INSERT OR REPLACE INTO screen_result(
                       run_id, instrument_id, asset, passed, score, grade,
                       fail_reasons, reasons, flags, checks, plan, score_detail)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
        return len(rows)

    def finish_run(self, run_id: int, status: str, *, stats: dict | None = None,
                   message: str | None = None, data_as_of: str | None = None) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE screen_run SET finished_at=?, status=?, message=?, stats=?, data_as_of=? WHERE id=?",
                (now_iso(), status, message, dumps(stats), data_as_of, run_id))

    def activate(self, run_id: int, assets: Sequence[str],
                 as_of: str | dict[str, str | None] | None) -> None:
        now = now_iso()
        with self.db.write() as conn:
            for asset in assets:
                value = as_of.get(asset) if isinstance(as_of, dict) else as_of
                conn.execute(
                    """INSERT INTO screen_state(asset, run_id, as_of, updated_at)
                       VALUES(?,?,?,?)
                       ON CONFLICT(asset) DO UPDATE SET run_id=excluded.run_id,
                           as_of=excluded.as_of, updated_at=excluded.updated_at""",
                    (asset, run_id, value, now))

    def state(self, asset: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT ss.asset, ss.run_id, ss.as_of, ss.updated_at, sr.stats
                   FROM screen_state ss LEFT JOIN screen_run sr ON sr.id=ss.run_id
                   WHERE ss.asset=?""", (asset,)).fetchone()
            out = row_to_dict(row)
            if out:
                out["stats"] = loads(out.get("stats"), {})
            return out

    def latest_run(self) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM screen_run ORDER BY id DESC LIMIT 1").fetchone()
            out = row_to_dict(row)
            if out:
                out["stats"] = loads(out.get("stats"), {})
            return out

    def list_runs(self, limit: int = 20) -> list[dict]:
        with self.db.read() as conn:
            out = []
            for row in conn.execute("SELECT * FROM screen_run ORDER BY id DESC LIMIT ?", (limit,)):
                d = dict(row)
                d["stats"] = loads(d.get("stats"), {})
                out.append(d)
            return out

    def prune_runs(self, keep: int = 20) -> int:
        """只保留最近 N 次筛选运行，避免 screen_result 无限增长。"""
        with self.db.write() as conn:
            rows = conn.execute(
                "SELECT id FROM screen_run ORDER BY id DESC LIMIT -1 OFFSET ?", (keep,)).fetchall()
            ids = [int(r["id"]) for r in rows]
            for run_id in ids:
                conn.execute("DELETE FROM screen_result WHERE run_id=?", (run_id,))
                conn.execute("DELETE FROM screen_run WHERE id=?", (run_id,))
            return len(ids)

    def _base_sql(self, asset: str) -> str:
        return """
            SELECT i.id AS instrument_id, i.asset, i.code, i.name, i.exchange, i.sector,
                   i.listing_date,
                   sr.passed, sr.score, sr.grade, sr.fail_reasons, sr.reasons, sr.flags,
                   sr.checks, sr.plan, sr.score_detail,
                   m.as_of, m.n_days, m.close, m.prev_close, m.change_pct, m.vol_ann,
                   m.atr, m.atr_pct, m.amp20, m.adf_tau, m.adf_p, m.adf_p_resid,
                   m.hurst, m.ar1_b, m.half_life, m.adx, m.p20, m.p50, m.p80,
                   m.ch_width, m.crossings, m.slope_ann, m.avg_amount, m.amount_min20,
                   m.turnover, m.limit_ratio, m.suspend_ratio,
                   c.rating, c.rating_rank, c.conv_price, c.conv_value, c.premium_rate,
                   c.pure_bond_value, c.pure_bond_premium, c.double_low, c.redeem_trig_price,
                   c.put_trig_price, c.maturity_price, c.remain_years, c.issue_scale,
                   c.redeem_days, c.redeem_need, c.redeem_progress, c.redeem_triggered,
                   c.redeem_note, c.ytm, c.stock_code, c.stock_name, c.start_convert_date,
                   c.expire_date
            FROM screen_state ss
            JOIN screen_result sr ON sr.run_id = ss.run_id
            JOIN instrument i ON i.id = sr.instrument_id
            LEFT JOIN metric m ON m.instrument_id = i.id
            LEFT JOIN cb_profile c ON c.instrument_id = i.id
            WHERE ss.asset = ? AND sr.asset = ?
        """

    def list_items(self, asset: str, *, only_pass: bool = True, q: str = "",
                   sort: str = "score", order: str = "desc", page: int = 1,
                   page_size: int = 50, min_score: float | None = None,
                   waterline: str | None = None
                   ) -> tuple[int, list[dict]]:
        where: list[str] = []
        args: list[Any] = [asset, asset]
        if only_pass:
            where.append("sr.passed = 1")
        if q:
            where.append("(i.code LIKE ? OR i.name LIKE ?)")
            like = f"%{q.strip()}%"
            args.extend([like, like])
        if min_score is not None:
            where.append("sr.score >= ?")
            args.append(min_score)
        if waterline == "low":
            where.append(
                "m.close IS NOT NULL AND m.p20 IS NOT NULL AND m.p80 IS NOT NULL "
                "AND m.p80 > m.p20 AND ((m.close - m.p20) / (m.p80 - m.p20)) <= 0.30"
            )
        elif waterline == "not_high":
            where.append(
                "m.close IS NOT NULL AND m.p20 IS NOT NULL AND m.p80 IS NOT NULL "
                "AND m.p80 > m.p20 AND ((m.close - m.p20) / (m.p80 - m.p20)) < 0.70"
            )
        base = self._base_sql(asset)
        if where:
            base += " AND " + " AND ".join(where)
        col = self.SORT_COLUMNS.get(sort, "sr.score")
        direction = "ASC" if order.lower() == "asc" else "DESC"
        offset = max(0, (page - 1) * page_size)
        with self.db.read() as conn:
            total = int(conn.execute(f"SELECT COUNT(*) FROM ({base})", args).fetchone()[0])
            rows = conn.execute(
                f"{base} ORDER BY ({col} IS NULL), {col} {direction}, i.code LIMIT ? OFFSET ?",
                [*args, page_size, offset],
            ).fetchall()
        return total, [self._item(d) for d in rows]

    def detail(self, asset: str, code: str) -> dict | None:
        base = self._base_sql(asset) + " AND i.code = ?"
        with self.db.read() as conn:
            row = conn.execute(base, (asset, asset, code)).fetchone()
            return self._item(row) if row else None

    def export_items(self, asset: str, *, only_pass: bool = True, q: str = "",
                     sort: str = "score", order: str = "desc", limit: int = 5000) -> list[dict]:
        total, items = self.list_items(asset, only_pass=only_pass, q=q, sort=sort,
                                       order=order, page=1, page_size=min(limit, 5000))
        return items

    @staticmethod
    def _item(row: sqlite3.Row | dict) -> dict:
        d = dict(row)
        for k in ("fail_reasons", "reasons", "flags", "checks", "plan", "score_detail"):
            d[k] = loads(d.get(k), [] if k in ("fail_reasons", "reasons", "flags", "checks") else {})
        d["passed"] = bool(d.get("passed"))
        d["redeem_triggered"] = bool(d.get("redeem_triggered"))
        # DB 存小数比例（0.022），API/CSV 统一为百分数（2.2 表示 2.2%）
        for key in PERCENT_FIELDS:
            if key in d:
                d[key] = metrics_canonical.fraction_to_pct(d[key])
        if d.get("asset") == "cb":
            d["cb_price"] = d.get("close")
        return d

    def asset_stats(self, asset: str) -> dict:
        base = self._base_sql(asset)
        with self.db.read() as conn:
            row = conn.execute(
                f"""SELECT COUNT(*) AS total, SUM(passed) AS passed, AVG(score) AS avg_score
                    FROM ({base})""", (asset, asset)).fetchone()
            top = conn.execute(
                f"{base} AND sr.passed=1 ORDER BY sr.score DESC LIMIT 5",
                (asset, asset)).fetchall()
            state = conn.execute("SELECT as_of FROM screen_state WHERE asset=?", (asset,)).fetchone()
        passed = int(row["passed"] or 0)
        return {
            "asset": asset,
            "total": int(row["total"] or 0),
            "passed": passed,
            "avg_score": round(float(row["avg_score"]), 1) if row["avg_score"] is not None else None,
            "as_of": state["as_of"] if state else None,
            "top": [{"code": r["code"], "name": r["name"], "score": r["score"],
                     "close": r["close"], "grade": r["grade"],
                     "change_pct": metrics_canonical.fraction_to_pct(r["change_pct"])}
                    for r in top],
        }

    def cb_profiles(self) -> dict[int, dict]:
        with self.db.read() as conn:
            out = {}
            for row in conn.execute("SELECT * FROM cb_profile"):
                d = dict(row)
                d["redeem_triggered"] = bool(d.get("redeem_triggered"))
                out[int(d["instrument_id"])] = d
            return out


class TrackRepository:
    def __init__(self, db: Database):
        self.db = db

    def ensure_instrument(self, asset: str, code: str, name: str, exchange: str | None = None) -> int:
        with self.db.write() as conn:
            conn.execute(
                """INSERT INTO instrument(asset, code, name, exchange, updated_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(asset, code) DO UPDATE SET
                       name=excluded.name,
                       exchange=COALESCE(excluded.exchange, instrument.exchange),
                       updated_at=excluded.updated_at""",
                (asset, code, name, exchange, now_iso()))
            row = conn.execute("SELECT id FROM instrument WHERE asset=? AND code=?",
                               (asset, code)).fetchone()
            return int(row["id"])

    def upsert_etf_profile(self, instrument_id: int, data: dict) -> None:
        with self.db.write() as conn:
            conn.execute(
                """INSERT INTO etf_profile(instrument_id, manager, group_id, exchange,
                       cross_market, cross_market_source, updated_at)
                   VALUES(?,?,?,?,?,?,?)
                   ON CONFLICT(instrument_id) DO UPDATE SET
                       manager=excluded.manager, group_id=excluded.group_id,
                       exchange=excluded.exchange, cross_market=excluded.cross_market,
                       cross_market_source=excluded.cross_market_source,
                       updated_at=excluded.updated_at""",
                (instrument_id, data.get("manager"), data.get("group_id"),
                 data.get("exchange"), int(bool(data.get("cross_market"))),
                 data.get("cross_market_source"), now_iso()))

    def upsert_shares(self, rows: Sequence[tuple[int, str, int, str]]) -> int:
        if not rows:
            return 0
        now = now_iso()
        with self.db.write() as conn:
            for iid, day, shares, status in rows:
                existing = conn.execute(
                    "SELECT status FROM etf_share WHERE instrument_id=? AND day=?",
                    (iid, day)).fetchone()
                if existing and existing["status"] == "final" and status == "prelim":
                    continue
                conn.execute(
                    """INSERT INTO etf_share(instrument_id, day, shares, status, fetched_at)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(instrument_id, day) DO UPDATE SET
                           shares=excluded.shares, status=excluded.status,
                           fetched_at=excluded.fetched_at""",
                    (iid, day, int(shares), status, now))
        return len(rows)

    def upsert_navs(self, rows: Sequence[tuple[int, str, float | None, float | None, str]]) -> int:
        if not rows:
            return 0
        with self.db.write() as conn:
            conn.executemany(
                """INSERT INTO etf_nav(instrument_id, day, nav, close, source)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(instrument_id, day) DO UPDATE SET
                       nav=COALESCE(excluded.nav, etf_nav.nav),
                       close=COALESCE(excluded.close, etf_nav.close),
                       source=CASE
                           WHEN excluded.nav IS NOT NULL THEN excluded.source
                           WHEN etf_nav.nav IS NULL THEN excluded.source
                           ELSE etf_nav.source
                       END""", rows)
        return len(rows)

    def upsert_index_closes(self, rows: Sequence[tuple[str, str, float]]) -> int:
        if not rows:
            return 0
        with self.db.write() as conn:
            conn.executemany(
                """INSERT INTO index_close(index_code, day, close)
                   VALUES(?,?,?)
                   ON CONFLICT(index_code, day) DO UPDATE SET close=excluded.close""",
                [(str(code), str(day), float(close)) for code, day, close in rows],
            )
        return len(rows)

    def set_calendar(self, days: Sequence[str], ver: str) -> None:
        with self.db.write() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO trade_calendar(day, calendar_ver) VALUES(?,?)",
                [(d, ver) for d in days])

    def calendar(self) -> list[str]:
        with self.db.read() as conn:
            return [r["day"] for r in conn.execute("SELECT day FROM trade_calendar ORDER BY day")]

    def replace_index_weights(self, index_code: str, weight_date: str, rows: Sequence[tuple]) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM index_weight WHERE index_code=? AND weight_date=?",
                         (index_code, weight_date))
            conn.executemany(
                """INSERT INTO index_weight(index_code, weight_date, stock_code, name, industry, weight, mv)
                   VALUES(?,?,?,?,?,?,?)""",
                [(index_code, weight_date, *r) for r in rows])

    def replace_index_members(self, index_code: str, cons_date: str, rows: Sequence[tuple]) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM index_member WHERE index_code=? AND cons_date=?",
                         (index_code, cons_date))
            conn.executemany(
                "INSERT INTO index_member(index_code, cons_date, stock_code, name) VALUES(?,?,?,?)",
                [(index_code, cons_date, *r) for r in rows])

    def latest_weight_dates(self) -> dict[str, str]:
        with self.db.read() as conn:
            return {r["index_code"]: r["d"] for r in conn.execute(
                "SELECT index_code, MAX(weight_date) AS d FROM index_weight GROUP BY index_code")}

    def weight_months(self) -> list[str]:
        with self.db.read() as conn:
            return [r["weight_date"] for r in conn.execute(
                "SELECT DISTINCT weight_date FROM index_weight ORDER BY weight_date")]

    @staticmethod
    def _collect_weight_rows(rows) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for r in rows:
            out.setdefault(r["index_code"], {"weights": {}, "names": {}, "ind": {}, "mv": {}})
            node = out[r["index_code"]]
            node["weights"][r["stock_code"]] = float(r["weight"])
            node["names"][r["stock_code"]] = r["name"] or ""
            node["ind"][r["stock_code"]] = r["industry"]
            if r["mv"] is not None:
                node["mv"][r["stock_code"]] = float(r["mv"])
        return out

    def load_weights(self, weight_date: str) -> dict[str, dict]:
        with self.db.read() as conn:
            return self._collect_weight_rows(
                conn.execute(
                    """SELECT index_code, stock_code, name, industry, weight, mv
                       FROM index_weight WHERE weight_date=? ORDER BY index_code, stock_code""",
                    (weight_date,),
                )
            )

    def load_weights_as_of(self, weight_date: str) -> dict[str, dict]:
        """按每只指数 ``<= weight_date`` 的最新权重快照加载，兼容不同指数更新日错期。"""
        with self.db.read() as conn:
            return self._collect_weight_rows(
                conn.execute(
                    """SELECT w.index_code, w.stock_code, w.name, w.industry, w.weight, w.mv
                       FROM index_weight w
                       JOIN (
                           SELECT index_code, MAX(weight_date) AS max_d
                           FROM index_weight
                           WHERE weight_date <= ?
                           GROUP BY index_code
                       ) latest
                         ON w.index_code = latest.index_code
                        AND w.weight_date = latest.max_d
                       ORDER BY w.index_code, w.stock_code""",
                    (weight_date,),
                )
            )

    def etf_universe(self) -> list[dict]:
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT i.id, i.code, i.name, i.listing_date, p.manager, p.group_id, p.exchange,
                          p.cross_market, p.cross_market_source
                   FROM instrument i LEFT JOIN etf_profile p ON p.instrument_id=i.id
                   WHERE i.asset='etf' ORDER BY i.code""")]

    def latest_final_share_days(self) -> dict[int, str]:
        with self.db.read() as conn:
            return {
                int(r["instrument_id"]): r["d"]
                for r in conn.execute(
                    "SELECT instrument_id, MAX(day) AS d FROM etf_share WHERE status='final' GROUP BY instrument_id"
                )
                if r["d"]
            }

    def shares_by_instrument(self) -> dict[int, dict[str, int]]:
        out: dict[int, dict[str, int]] = {}
        with self.db.read() as conn:
            for r in conn.execute("SELECT instrument_id, day, shares FROM etf_share"):
                out.setdefault(int(r["instrument_id"]), {})[r["day"]] = int(r["shares"])
        return out

    def prelim_days(self) -> dict[int, set[str]]:
        out: dict[int, set[str]] = {}
        with self.db.read() as conn:
            for r in conn.execute("SELECT instrument_id, day FROM etf_share WHERE status='prelim'"):
                out.setdefault(int(r["instrument_id"]), set()).add(r["day"])
        return out

    def navs(self, column: str = "nav") -> dict[int, dict[str, float]]:
        if column not in ("nav", "close"):
            raise ValueError("column")
        out: dict[int, dict[str, float]] = {}
        with self.db.read() as conn:
            for r in conn.execute(f"SELECT instrument_id, day, {column} AS v FROM etf_nav WHERE {column} IS NOT NULL"):
                out.setdefault(int(r["instrument_id"]), {})[r["day"]] = float(r["v"])
        return out

    def index_closes(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        with self.db.read() as conn:
            for r in conn.execute("SELECT index_code, day, close FROM index_close"):
                out.setdefault(r["index_code"], {})[r["day"]] = float(r["close"])
        return out

    def save_flow(self, days: Sequence[str], rows: Sequence[tuple], signals: Sequence[dict]) -> None:
        """整体替换指定日期的物化结果。rows: (day, iid, status, s_t, s_prev, delta_s, r, nav,
        nav_source, amount, z, r_p99, p99_basis, qualified_days, l1, group_l2)"""
        days = list(days)
        if not days:
            return
        with self.db.write() as conn:
            marks = ",".join("?" for _ in days)
            conn.execute(f"DELETE FROM etf_flow_day WHERE day IN ({marks})", days)
            conn.execute(f"DELETE FROM etf_flow_signal WHERE day IN ({marks})", days)
            conn.executemany(
                """INSERT OR REPLACE INTO etf_flow_day(day, instrument_id, status, s_t, s_prev,
                       delta_s, r, nav, nav_source, amount_est, z, r_p99, p99_basis,
                       qualified_days, l1, group_l2)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", rows)
            conn.executemany(
                """INSERT OR REPLACE INTO etf_flow_signal(day, level, key, group_id, code,
                       direction, payload)
                   VALUES(?,?,?,?,?,?,?)""",
                [(s["date"], s["level"], s.get("key") or s.get("code") or s.get("group_id"),
                  s.get("group_id"), s.get("code"), s.get("direction"), dumps(s))
                 for s in signals])

    def flow_dates(self, limit: int = 260) -> list[str]:
        with self.db.read() as conn:
            return [r["day"] for r in conn.execute(
                "SELECT DISTINCT day FROM etf_flow_day ORDER BY day DESC LIMIT ?", (limit,))][::-1]

    def flow_day(self, day: str) -> list[dict]:
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(
                """SELECT f.*, i.code, i.name, p.manager, p.group_id, p.exchange, p.cross_market
                   FROM etf_flow_day f JOIN instrument i ON i.id=f.instrument_id
                   LEFT JOIN etf_profile p ON p.instrument_id=i.id
                   WHERE f.day=? ORDER BY i.code""", (day,))]

    def signals(self, limit: int = 60) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT payload FROM etf_flow_signal ORDER BY day DESC, level DESC LIMIT ?",
                (limit,)).fetchall()
            return [loads(r["payload"], {}) for r in rows]

    def save_overlap(self, weight_date: str, pairs: Sequence[dict],
                     matrices: dict[str, dict], members: dict[str, dict] | None = None) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM overlap_pair WHERE weight_date=?", (weight_date,))
            conn.executemany(
                """INSERT OR REPLACE INTO overlap_pair(weight_date, a, b, status, inter, only_a,
                       only_b, cov_a_b, cov_b_a, jaccard, sigma_min, cw_a_b, cw_b_a,
                       mv_a_b, mv_b_a, suppressed, ind_dist)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(weight_date, p.get("a"), p.get("b"), p.get("status"), p.get("inter"),
                  p.get("only_a"), p.get("only_b"), p.get("cov_a_b"), p.get("cov_b_a"),
                  p.get("jaccard"), p.get("sigma_min"), p.get("cw_a_b"), p.get("cw_b_a"),
                  p.get("mv_a_b"), p.get("mv_b_a"), p.get("suppressed"),
                  dumps(p.get("ind_dist"))) for p in pairs])
            for mode, payload in matrices.items():
                conn.execute(
                    """INSERT OR REPLACE INTO overlap_matrix(weight_date, mode, payload)
                       VALUES(?,?,?)""", (weight_date, mode, dumps(payload)))

    def overlap_dates(self) -> list[str]:
        with self.db.read() as conn:
            return [r["weight_date"] for r in conn.execute(
                "SELECT DISTINCT weight_date FROM overlap_pair ORDER BY weight_date DESC")]

    def overlap_pair(self, weight_date: str, a: str, b: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM overlap_pair WHERE weight_date=? AND a=? AND b=?",
                (weight_date, a, b)).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT * FROM overlap_pair WHERE weight_date=? AND a=? AND b=?",
                    (weight_date, b, a)).fetchone()
                if row:
                    d = dict(row)
                    d["a"], d["b"] = d["b"], d["a"]
                    d["only_a"], d["only_b"] = d.get("only_b"), d.get("only_a")
                    d["cov_a_b"], d["cov_b_a"] = d.get("cov_b_a"), d.get("cov_a_b")
                    d["cw_a_b"], d["cw_b_a"] = d.get("cw_b_a"), d.get("cw_a_b")
                    d["mv_a_b"], d["mv_b_a"] = d.get("mv_b_a"), d.get("mv_a_b")
                    ind_dist = loads(d.get("ind_dist"), [])
                    d["ind_dist"] = [
                        {**item, "a": item.get("b"), "b": item.get("a")}
                        for item in ind_dist
                    ] if isinstance(ind_dist, list) else []
                    return d
            out = dict(row) if row else None
            if out:
                out["ind_dist"] = loads(out.get("ind_dist"), [])
            return out

    def overlap_matrix(self, weight_date: str, mode: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT payload FROM overlap_matrix WHERE weight_date=? AND mode=?",
                (weight_date, mode)).fetchone()
            return loads(row["payload"], {}) if row else None

    def save_dragon_tiger(self, trade_date: str, board_type: str, data: dict) -> None:
        items = data.get("stock_items") or data.get("items") or []
        with self.db.write() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO dragon_tiger_day(trade_date, board_type, count,
                       stock_count, payload, fetched_at)
                   VALUES(?,?,?,?,?,?)""",
                (trade_date, board_type, data.get("count"), data.get("stock_count"),
                 dumps(data), now_iso()))
            conn.execute("DELETE FROM dragon_tiger_stock WHERE trade_date=? AND board_type=?",
                         (trade_date, board_type))
            conn.executemany(
                """INSERT OR REPLACE INTO dragon_tiger_stock(trade_date, board_type, code, name,
                       change, net_value, net_rate, org_net_value, hot_money_net_value, amount,
                       hot_rank, limit_reason, payload)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                [(trade_date, board_type, it.get("ticker") or it.get("code"), it.get("name"),
                  it.get("change"), it.get("net_value"), it.get("net_rate"),
                  it.get("org_net_value"), it.get("hot_money_net_value"), it.get("amount"),
                  it.get("hot_rank"), it.get("limit_reason"), dumps(it)) for it in items])

    def dragon_tiger_dates(self) -> list[str]:
        with self.db.read() as conn:
            return [r["trade_date"] for r in conn.execute(
                "SELECT DISTINCT trade_date FROM dragon_tiger_day ORDER BY trade_date DESC")]

    def dragon_tiger(self, trade_date: str | None, board_type: str = "all") -> dict | None:
        with self.db.read() as conn:
            if trade_date:
                row = conn.execute(
                    "SELECT payload FROM dragon_tiger_day WHERE trade_date=? AND board_type=?",
                    (trade_date, board_type)).fetchone()
            else:
                row = conn.execute(
                    "SELECT payload FROM dragon_tiger_day WHERE board_type=? ORDER BY trade_date DESC LIMIT 1",
                    (board_type,)).fetchone()
            return loads(row["payload"], {}) if row else None


class OpsRepository:
    def __init__(self, db: Database):
        self.db = db

    def set_source(self, source_id: str, name: str, *, kind: str | None = None,
                   data_date: str | None = None, ok: bool = True, latency_ms: int | None = None,
                   error: str | None = None, meta: dict | None = None) -> None:
        now = now_iso()
        with self.db.write() as conn:
            conn.execute(
                """INSERT INTO source_status(source_id, name, kind, data_date, last_ok_at,
                       last_attempt_at, stale, latency_ms, error, meta)
                   VALUES(?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(source_id) DO UPDATE SET
                       name=excluded.name, kind=excluded.kind,
                       data_date=COALESCE(excluded.data_date, source_status.data_date),
                       last_ok_at=COALESCE(excluded.last_ok_at, source_status.last_ok_at),
                       last_attempt_at=excluded.last_attempt_at,
                       stale=excluded.stale, latency_ms=excluded.latency_ms,
                       error=excluded.error, meta=COALESCE(excluded.meta, source_status.meta)""",
                (source_id, name, kind, data_date, now if ok else None, now,
                 0 if ok else 1, latency_ms, error, dumps(meta)))

    def sources(self) -> list[dict]:
        with self.db.read() as conn:
            out = []
            for r in conn.execute("SELECT * FROM source_status ORDER BY source_id"):
                d = dict(r)
                d["stale"] = bool(d["stale"])
                d["meta"] = loads(d.get("meta"), {})
                out.append(d)
            return out

    def delete_sources(self, source_ids: Iterable[str]) -> int:
        ids = [str(sid).strip() for sid in source_ids if str(sid or "").strip()]
        if not ids:
            return 0
        placeholders = ",".join("?" for _ in ids)
        with self.db.write() as conn:
            cur = conn.execute(
                f"DELETE FROM source_status WHERE source_id IN ({placeholders})",
                ids,
            )
            return int(cur.rowcount or 0)

    def create_job(self, job: str, trigger: str = "manual") -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO job_run(job, status, trigger, started_at) VALUES(?, 'running', ?, ?)",
                (job, trigger, now_iso()))
            return int(cur.lastrowid)

    def finish_job(self, job_id: int, status: str, *, stats: dict | None = None,
                   error: str | None = None) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE job_run SET status=?, finished_at=?, stats=?, error=? WHERE id=?",
                (status, now_iso(), dumps(stats), error, job_id))

    def jobs(self, limit: int = 30) -> list[dict]:
        with self.db.read() as conn:
            out = []
            for r in conn.execute("SELECT * FROM job_run ORDER BY id DESC LIMIT ?", (limit,)):
                d = dict(r)
                d["stats"] = loads(d.get("stats"), {})
                out.append(d)
            return out

    def running_jobs(self) -> list[dict]:
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT * FROM job_run WHERE status IN ('queued','running') ORDER BY id DESC")]

    def last_success(self, job: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM job_run WHERE job=? AND status='success' ORDER BY id DESC LIMIT 1",
                (job,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["stats"] = loads(d.get("stats"), {})
            return d

    def acquire_lock(self, name: str, owner: str, ttl_seconds: int = 6 * 3600) -> bool:
        now = now_iso()
        with self.db.write() as conn:
            row = conn.execute("SELECT owner, acquired_at FROM job_lock WHERE name=?", (name,)).fetchone()
            if row:
                from datetime import datetime, timedelta
                try:
                    acquired = datetime.fromisoformat(row["acquired_at"])
                    if datetime.now(acquired.tzinfo) - acquired < timedelta(seconds=ttl_seconds):
                        return False
                except ValueError:
                    pass
            conn.execute("INSERT OR REPLACE INTO job_lock(name, owner, acquired_at) VALUES(?,?,?)",
                         (name, owner, now))
            return True

    def release_lock(self, name: str, owner: str) -> None:
        with self.db.write() as conn:
            conn.execute("DELETE FROM job_lock WHERE name=? AND owner=?", (name, owner))

    def get_meta(self, key: str, default: Any = None) -> Any:
        with self.db.read() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            if not row:
                return default
            raw = row["value"]
            parsed = loads(raw, default)
            return raw if parsed is default and isinstance(raw, str) else parsed

    def set_meta(self, key: str, value: Any) -> None:
        with self.db.write() as conn:
            conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?,?)",
                         (key, dumps(value) if not isinstance(value, str) else value))

    def audit(self, actor: str, action: str, detail: dict | None = None) -> None:
        with self.db.write() as conn:
            conn.execute("INSERT INTO audit_log(ts, actor, action, detail) VALUES(?,?,?,?)",
                         (now_iso(), actor, action, dumps(detail)))

    def create_csrf(self, token: str, ttl_seconds: int = 3600) -> None:
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        with self.db.write() as conn:
            conn.execute("DELETE FROM csrf_token WHERE expires_at < ?", (now.isoformat(),))
            conn.execute("INSERT OR REPLACE INTO csrf_token(token, created_at, expires_at) VALUES(?,?,?)",
                         (token, now.isoformat(), (now + timedelta(seconds=ttl_seconds)).isoformat()))

    def check_csrf(self, token: str) -> bool:
        from datetime import datetime, timedelta, timezone
        if not token:
            return False
        with self.db.read() as conn:
            row = conn.execute("SELECT expires_at FROM csrf_token WHERE token=?", (token,)).fetchone()
            if not row:
                return False
            try:
                return datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)
            except ValueError:
                return False

    def has_notify_sent(self, kind: str, trade_date: str) -> bool:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT 1 FROM notify_log WHERE kind=? AND trade_date=? AND status='sent' LIMIT 1",
                (kind, trade_date),
            ).fetchone()
            return row is not None

    def record_notify(self, kind: str, trade_date: str, status: str,
                      summary: str | None = None) -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO notify_log(kind, trade_date, status, summary, created_at) VALUES(?,?,?,?,?)",
                (kind, trade_date, status, summary, now_iso()),
            )
            return int(cur.lastrowid)

    def recent_notifies(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT id, kind, trade_date, status, summary, created_at "
                "FROM notify_log ORDER BY id DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
            return [dict(r) for r in rows]


class ActiveGridRepository:
    _STATUS_ORDER = (
        "CASE status "
        "WHEN 'active' THEN 0 "
        "WHEN 'watch' THEN 1 "
        "WHEN 'paused' THEN 2 "
        "ELSE 3 END"
    )

    def __init__(self, db: Database):
        self.db = db

    def list(self, status: str | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM active_grid"
        args: list[Any] = []
        if status:
            sql += " WHERE status=?"
            args.append(status)
        sql += f" ORDER BY {self._STATUS_ORDER}, updated_at DESC, id DESC"
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def get(self, grid_id: int) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM active_grid WHERE id=?", (int(grid_id),)).fetchone()
            return row_to_dict(row)

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        now = now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                """INSERT INTO active_grid(
                       code, asset, name, status, lower_price, upper_price, step_pct,
                       base_price, lot_shares, avg_cost, note, created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    str(data["code"]),
                    str(data.get("asset") or "etf"),
                    str(data.get("name") or ""),
                    str(data.get("status") or "active"),
                    float(data["lower_price"]),
                    float(data["upper_price"]),
                    float(data["step_pct"]),
                    float(data["base_price"]) if data.get("base_price") is not None else None,
                    int(data.get("lot_shares") or 100),
                    float(data["avg_cost"]) if data.get("avg_cost") is not None else None,
                    str(data.get("note") or ""),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM active_grid WHERE id=?", (int(cur.lastrowid),)).fetchone()
            return dict(row)

    def update(self, grid_id: int, patch: dict[str, Any]) -> dict[str, Any] | None:
        allowed = (
            "code", "asset", "name", "status", "lower_price", "upper_price",
            "step_pct", "base_price", "lot_shares", "avg_cost", "note",
        )
        updates: list[str] = []
        args: list[Any] = []
        for col in allowed:
            if col in patch:
                updates.append(f"{col}=?")
                args.append(patch[col])
        if not updates:
            return self.get(grid_id)
        updates.append("updated_at=?")
        args.append(now_iso())
        args.append(int(grid_id))
        with self.db.write() as conn:
            cur = conn.execute(
                f"UPDATE active_grid SET {', '.join(updates)} WHERE id=?",
                args,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM active_grid WHERE id=?", (int(grid_id),)).fetchone()
            return row_to_dict(row)

    def delete(self, grid_id: int) -> bool:
        with self.db.write() as conn:
            cur = conn.execute("DELETE FROM active_grid WHERE id=?", (int(grid_id),))
            return cur.rowcount > 0


@dataclass
class Repos:
    instrument: InstrumentRepository
    bar: BarRepository
    metric: MetricRepository
    screen: ScreenRepository
    track: TrackRepository
    ops: OpsRepository
    active_grid: ActiveGridRepository | None = None
    juejin: "object | None" = None

    def __post_init__(self) -> None:
        if self.active_grid is None and hasattr(self.ops, "db"):
            self.active_grid = ActiveGridRepository(self.ops.db)
        if self.juejin is None and hasattr(self.ops, "db"):
            from .juejin_repo import JuejinRepository
            self.juejin = JuejinRepository(self.ops.db)
