"""主力追踪与重叠 Repository：TrackRepository。"""
from __future__ import annotations

from typing import Sequence

from .common import dumps, loads, now_iso
from .connection import Database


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
