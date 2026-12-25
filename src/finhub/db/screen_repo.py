"""筛选 Repository：ScreenRepository。"""
from __future__ import annotations

import sqlite3
from typing import Any, Sequence

from ..units import fraction_to_pct
from .common import PERCENT_FIELDS, dumps, loads, now_iso, row_to_dict
from .connection import Database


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
                d[key] = fraction_to_pct(d[key])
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
                     "change_pct": fraction_to_pct(r["change_pct"])}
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
