"""行情与指标 Repository：InstrumentRepository、BarRepository、MetricRepository。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Iterator, Sequence

from .common import JSON_FIELDS, dumps, loads, now_iso, row_to_dict
from .connection import Database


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
