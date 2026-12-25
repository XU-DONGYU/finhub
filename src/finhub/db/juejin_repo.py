"""Repository for Juejin weekly funnel batches, results, paper-track, and sim snapshots."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from .connection import Database
from .common import now_iso


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode_batch(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    return {
        "batch_id": d["batch_id"],
        "status": d["status"],
        "assets": _loads(d.get("assets_json"), []),
        "config": _loads(d.get("config_json"), {}),
        "stage1_summary": _loads(d.get("stage1_summary_json"), {}),
        "candidates": _loads(d.get("candidates_json"), []),
        "worker_host": d.get("worker_host"),
        "created_at": d.get("created_at"),
        "claimed_at": d.get("claimed_at"),
        "finished_at": d.get("finished_at"),
        "error": d.get("error"),
    }


def _decode_result(row: sqlite3.Row | None, *, include_series: bool = True) -> dict[str, Any] | None:
    if row is None:
        return None
    d = dict(row)
    out: dict[str, Any] = {
        "batch_id": d["batch_id"],
        "code": d["code"],
        "asset": d["asset"],
        "name": d.get("name") or d["code"],
        "stage1_rank": d.get("stage1_rank"),
        "stage1_return_pct": d.get("stage1_return_pct"),
        "stage1_annual_pct": d.get("stage1_annual_pct"),
        "stage1_mdd_pct": d.get("stage1_mdd_pct"),
        "stage1_granularity": d.get("stage1_granularity"),
        "mdd_180d_pct": d.get("mdd_180d_pct"),
        "adx_14": d.get("adx_14"),
        "best_strategy": d.get("best_strategy"),
        "final_score": d.get("final_score"),
        "recommended": bool(d.get("recommended")),
        "reject_reasons": _loads(d.get("reject_reasons_json"), []),
        "ablation": _loads(d.get("ablation_json"), []),
        "attribution": _loads(d.get("attribution_json"), {}),
        "updated_at": d.get("updated_at"),
    }
    if include_series:
        out["equity_series"] = _loads(d.get("equity_series_json"), [])
    return out


class JuejinRepository:
    """SQLite persistence layer for finhub × Juejin integration."""

    def __init__(self, db: Database):
        self.db = db

    def create_or_replace_batch(
        self,
        *,
        batch_id: str,
        assets: list[str],
        config: dict[str, Any],
        stage1_summary: dict[str, Any],
        candidates: list[dict[str, Any]],
        status: str = "pending",
    ) -> dict[str, Any]:
        ts = now_iso()
        with self.db.write() as conn:
            existing = conn.execute(
                "SELECT batch_id FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE juejin_batch
                    SET status=?, assets_json=?, config_json=?, stage1_summary_json=?,
                        candidates_json=?, created_at=?, claimed_at=NULL,
                        finished_at=NULL, error=NULL
                    WHERE batch_id=?
                    """,
                    (
                        status,
                        _dumps(assets),
                        _dumps(config),
                        _dumps(stage1_summary),
                        _dumps(candidates),
                        ts,
                        batch_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO juejin_batch(
                        batch_id, status, assets_json, config_json,
                        stage1_summary_json, candidates_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        batch_id,
                        status,
                        _dumps(assets),
                        _dumps(config),
                        _dumps(stage1_summary),
                        _dumps(candidates),
                        ts,
                    ),
                )
            row = conn.execute(
                "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            decoded = _decode_batch(row)
            assert decoded is not None
            return decoded

    def get_batch(self, batch_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            return _decode_batch(row)

    def list_batches(self, limit: int = 20) -> list[dict[str, Any]]:
        safe_limit = max(1, min(100, int(limit)))
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT b.*,
                       (SELECT COUNT(*) FROM juejin_candidate_result r WHERE r.batch_id = b.batch_id) AS completed_count,
                       (SELECT COUNT(*) FROM juejin_candidate_result r WHERE r.batch_id = b.batch_id AND r.recommended = 1) AS recommended_count
                FROM juejin_batch b
                ORDER BY b.created_at DESC, b.batch_id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                item = _decode_batch(row)
                if item is None:
                    continue
                item["candidate_count"] = len(item.get("candidates") or [])
                item["completed_count"] = int(row["completed_count"] or 0)
                item["recommended_count"] = int(row["recommended_count"] or 0)
                out.append(item)
            return out

    def get_next_pending_batch(self, batch_id: str | None = None) -> dict[str, Any] | None:
        with self.db.read() as conn:
            if batch_id:
                row = conn.execute(
                    "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM juejin_batch
                    WHERE status IN ('pending', 'running', 'partial')
                    ORDER BY created_at DESC, batch_id DESC
                    LIMIT 1
                    """
                ).fetchone()
            batch = _decode_batch(row)
            if batch is None:
                return None
            done_rows = conn.execute(
                "SELECT code FROM juejin_candidate_result WHERE batch_id=? ORDER BY code",
                (batch["batch_id"],),
            ).fetchall()
            batch["completed_codes"] = [str(r["code"]) for r in done_rows]
            return batch

    def claim_batch(self, batch_id: str, worker_host: str) -> dict[str, Any] | None:
        ts = now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                """
                UPDATE juejin_batch
                SET status='running', worker_host=?, claimed_at=COALESCE(claimed_at, ?), error=NULL
                WHERE batch_id=?
                """,
                (worker_host.strip()[:120], ts, batch_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            return _decode_batch(row)

    def upsert_candidate_result(self, batch_id: str, item: dict[str, Any]) -> dict[str, Any]:
        ts = now_iso()
        code = str(item["code"]).strip()
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO juejin_candidate_result(
                    batch_id, code, asset, name,
                    stage1_rank, stage1_return_pct, stage1_annual_pct, stage1_mdd_pct,
                    stage1_granularity, mdd_180d_pct, adx_14,
                    best_strategy, final_score, recommended,
                    reject_reasons_json, ablation_json, attribution_json,
                    equity_series_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(batch_id, code) DO UPDATE SET
                    asset=excluded.asset,
                    name=excluded.name,
                    stage1_rank=excluded.stage1_rank,
                    stage1_return_pct=excluded.stage1_return_pct,
                    stage1_annual_pct=excluded.stage1_annual_pct,
                    stage1_mdd_pct=excluded.stage1_mdd_pct,
                    stage1_granularity=excluded.stage1_granularity,
                    mdd_180d_pct=excluded.mdd_180d_pct,
                    adx_14=excluded.adx_14,
                    best_strategy=excluded.best_strategy,
                    final_score=excluded.final_score,
                    recommended=excluded.recommended,
                    reject_reasons_json=excluded.reject_reasons_json,
                    ablation_json=excluded.ablation_json,
                    attribution_json=excluded.attribution_json,
                    equity_series_json=excluded.equity_series_json,
                    updated_at=excluded.updated_at
                """,
                (
                    batch_id,
                    code,
                    str(item.get("asset") or "stock"),
                    str(item.get("name") or code),
                    item.get("stage1_rank"),
                    item.get("stage1_return_pct"),
                    item.get("stage1_annual_pct"),
                    item.get("stage1_mdd_pct"),
                    item.get("stage1_granularity"),
                    item.get("mdd_180d_pct"),
                    item.get("adx_14"),
                    item.get("best_strategy"),
                    item.get("final_score"),
                    1 if item.get("recommended") else 0,
                    _dumps(item.get("reject_reasons") or []),
                    _dumps(item.get("ablation") or []),
                    _dumps(item.get("attribution") or {}),
                    _dumps(item.get("equity_series") or []),
                    ts,
                ),
            )
            row = conn.execute(
                "SELECT * FROM juejin_candidate_result WHERE batch_id=? AND code=?",
                (batch_id, code),
            ).fetchone()
            decoded = _decode_result(row, include_series=False)
            assert decoded is not None
            return decoded

    def list_candidate_results(
        self,
        batch_id: str,
        *,
        asset: str | None = None,
        include_series: bool = False,
    ) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            if asset:
                rows = conn.execute(
                    """
                    SELECT * FROM juejin_candidate_result
                    WHERE batch_id=? AND asset=?
                    ORDER BY recommended DESC, COALESCE(final_score, -1e9) DESC, code ASC
                    """,
                    (batch_id, asset),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM juejin_candidate_result
                    WHERE batch_id=?
                    ORDER BY recommended DESC, COALESCE(final_score, -1e9) DESC, code ASC
                    """,
                    (batch_id,),
                ).fetchall()
            return [
                r
                for r in (_decode_result(row, include_series=include_series) for row in rows)
                if r is not None
            ]

    def get_candidate_result(self, batch_id: str, code: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM juejin_candidate_result WHERE batch_id=? AND code=?",
                (batch_id, code),
            ).fetchone()
            return _decode_result(row, include_series=True)

    def complete_batch(
        self,
        batch_id: str,
        *,
        status: str = "completed",
        error: str | None = None,
    ) -> dict[str, Any] | None:
        safe_status = status if status in ("completed", "partial", "failed") else "completed"
        ts = now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                """
                UPDATE juejin_batch
                SET status=?, finished_at=?, error=?
                WHERE batch_id=?
                """,
                (safe_status, ts, error, batch_id),
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            return _decode_batch(row)

    def recent_recommendation_streaks(
        self, batch_id: str, *, window_batches: int = 4
    ) -> dict[str, int]:
        limit = max(1, min(12, int(window_batches)))
        with self.db.read() as conn:
            target = conn.execute(
                "SELECT created_at FROM juejin_batch WHERE batch_id=?", (batch_id,)
            ).fetchone()
            if not target:
                return {}
            batches = conn.execute(
                """
                SELECT batch_id FROM juejin_batch
                WHERE created_at <= ?
                ORDER BY created_at DESC, batch_id DESC
                LIMIT ?
                """,
                (target["created_at"], limit),
            ).fetchall()
            ids = [str(r["batch_id"]) for r in batches]
            if not ids:
                return {}
            placeholders = ",".join("?" for _ in ids)
            rows = conn.execute(
                f"""
                SELECT code, COUNT(DISTINCT batch_id) AS cnt
                FROM juejin_candidate_result
                WHERE batch_id IN ({placeholders}) AND recommended = 1
                GROUP BY code
                """,
                tuple(ids),
            ).fetchall()
            return {str(r["code"]): int(r["cnt"]) for r in rows}

    def list_recommended_for_paper_track(self) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT r.batch_id, r.code, r.asset, r.name, r.best_strategy,
                       b.created_at, b.candidates_json
                FROM juejin_candidate_result r
                JOIN juejin_batch b ON b.batch_id = r.batch_id
                WHERE r.recommended = 1
                ORDER BY b.created_at DESC, r.code ASC
                """
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                cands = _loads(row["candidates_json"], [])
                cand_map = {str(c.get("code")): c for c in cands if isinstance(c, dict)}
                cand = cand_map.get(str(row["code"])) or {}
                out.append(
                    {
                        "source_batch_id": str(row["batch_id"]),
                        "code": str(row["code"]),
                        "asset": str(row["asset"]),
                        "name": row["name"] or str(row["code"]),
                        "best_strategy": row["best_strategy"],
                        "batch_created_at": str(row["created_at"]),
                        "candidate": cand,
                    }
                )
            return out

    def upsert_paper_track(self, item: dict[str, Any]) -> None:
        ts = now_iso()
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO juejin_paper_track(
                    source_batch_id, code, asset, name, best_strategy,
                    rec_date, rec_price, grid_lower, grid_upper, horizon_weeks,
                    eval_date, eval_price, stock_return_pct, benchmark_return_pct,
                    excess_return_pct, hit_band_break, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_batch_id, code, horizon_weeks) DO UPDATE SET
                    eval_date=excluded.eval_date,
                    eval_price=excluded.eval_price,
                    stock_return_pct=excluded.stock_return_pct,
                    benchmark_return_pct=excluded.benchmark_return_pct,
                    excess_return_pct=excluded.excess_return_pct,
                    hit_band_break=excluded.hit_band_break,
                    status=excluded.status,
                    updated_at=excluded.updated_at
                """,
                (
                    str(item["source_batch_id"]),
                    str(item["code"]),
                    str(item.get("asset") or "stock"),
                    str(item.get("name") or item["code"]),
                    item.get("best_strategy"),
                    str(item["rec_date"]),
                    float(item["rec_price"]),
                    item.get("grid_lower"),
                    item.get("grid_upper"),
                    int(item["horizon_weeks"]),
                    item.get("eval_date"),
                    item.get("eval_price"),
                    item.get("stock_return_pct"),
                    item.get("benchmark_return_pct"),
                    item.get("excess_return_pct"),
                    1 if item.get("hit_band_break") else 0,
                    str(item.get("status") or "pending"),
                    ts,
                ),
            )

    def list_paper_track(
        self, *, horizon_weeks: int | None = None, limit: int = 120
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(500, int(limit)))
        with self.db.read() as conn:
            if horizon_weeks in (1, 4, 12):
                rows = conn.execute(
                    """
                    SELECT * FROM juejin_paper_track
                    WHERE horizon_weeks=?
                    ORDER BY rec_date DESC, source_batch_id DESC, code ASC
                    LIMIT ?
                    """,
                    (int(horizon_weeks), safe_limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM juejin_paper_track
                    ORDER BY rec_date DESC, source_batch_id DESC, horizon_weeks ASC, code ASC
                    LIMIT ?
                    """,
                    (safe_limit,),
                ).fetchall()
            out = []
            for row in rows:
                d = dict(row)
                d["hit_band_break"] = bool(d.get("hit_band_break"))
                out.append(d)
            return out

    def paper_track_summary(self) -> dict[str, Any]:
        horizons: dict[str, dict[str, Any]] = {}
        with self.db.read() as conn:
            for w in (1, 4, 12):
                rows = conn.execute(
                    """
                    SELECT stock_return_pct, excess_return_pct, hit_band_break, status
                    FROM juejin_paper_track
                    WHERE horizon_weeks=?
                    """,
                    (w,),
                ).fetchall()
                total = len(rows)
                evaluated = [r for r in rows if r["status"] == "evaluated"]
                ev_n = len(evaluated)
                rets = [float(r["stock_return_pct"]) for r in evaluated if r["stock_return_pct"] is not None]
                excs = [float(r["excess_return_pct"]) for r in evaluated if r["excess_return_pct"] is not None]
                wins = sum(1 for v in rets if v > 0)
                breaks = sum(1 for r in evaluated if r["hit_band_break"])
                horizons[f"{w}w"] = {
                    "horizon_weeks": w,
                    "total_count": total,
                    "evaluated_count": ev_n,
                    "pending_count": total - ev_n,
                    "win_rate_pct": round(wins / len(rets) * 100.0, 2) if rets else None,
                    "avg_return_pct": round(sum(rets) / len(rets), 2) if rets else None,
                    "avg_excess_pct": round(sum(excs) / len(excs), 2) if excs else None,
                    "band_break_rate_pct": round(breaks / ev_n * 100.0, 2) if ev_n else None,
                }
        return horizons

    def upsert_sim_snapshot(self, snap: dict[str, Any]) -> dict[str, Any]:
        ts = now_iso()
        key = str(snap["strategy_key"]).strip()[:80]
        status = str(snap.get("status") or "idle").lower()
        if status not in ("running", "idle", "warning", "error"):
            status = "idle"
        with self.db.write() as conn:
            conn.execute(
                """
                INSERT INTO juejin_sim_snapshot(
                    strategy_key, strategy_name, worker_host, as_of, status,
                    nav, cash, market_value, daily_pnl, total_return_pct,
                    positions_json, health_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(strategy_key) DO UPDATE SET
                    strategy_name=excluded.strategy_name,
                    worker_host=excluded.worker_host,
                    as_of=excluded.as_of,
                    status=excluded.status,
                    nav=excluded.nav,
                    cash=excluded.cash,
                    market_value=excluded.market_value,
                    daily_pnl=excluded.daily_pnl,
                    total_return_pct=excluded.total_return_pct,
                    positions_json=excluded.positions_json,
                    health_json=excluded.health_json,
                    updated_at=excluded.updated_at
                """,
                (
                    key,
                    str(snap.get("strategy_name") or key)[:160],
                    str(snap.get("worker_host") or "")[:120] or None,
                    str(snap.get("as_of") or ts),
                    status,
                    snap.get("nav"),
                    snap.get("cash"),
                    snap.get("market_value"),
                    snap.get("daily_pnl"),
                    snap.get("total_return_pct"),
                    _dumps(snap.get("positions") or []),
                    _dumps(snap.get("health") or {}),
                    ts,
                ),
            )
            row = conn.execute(
                "SELECT * FROM juejin_sim_snapshot WHERE strategy_key=?", (key,)
            ).fetchone()
            assert row is not None
            d = dict(row)
            d["positions"] = _loads(d.pop("positions_json", "[]"), [])
            d["health"] = _loads(d.pop("health_json", "{}"), {})
            return d

    def list_sim_snapshots(self) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM juejin_sim_snapshot ORDER BY updated_at DESC, strategy_key ASC"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                d = dict(row)
                d["positions"] = _loads(d.pop("positions_json", "[]"), [])
                d["health"] = _loads(d.pop("health_json", "{}"), {})
                out.append(d)
            return out

    def get_latest_recommended_candidates(
        self,
        *,
        batch_id: str | None = None,
        asset: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        safe_limit = max(1, min(100, int(limit)))
        with self.db.read() as conn:
            if batch_id:
                row = conn.execute(
                    "SELECT * FROM juejin_batch WHERE batch_id=?", (batch_id,)
                ).fetchone()
                if row is None:
                    return {
                        "batch_id": batch_id,
                        "batch_status": None,
                        "finished_at": None,
                        "items": [],
                    }
            else:
                row = conn.execute(
                    """
                    SELECT b.*
                    FROM juejin_batch b
                    WHERE b.status IN ('completed', 'partial')
                      AND EXISTS (
                          SELECT 1 FROM juejin_candidate_result r
                          WHERE r.batch_id = b.batch_id AND r.recommended = 1
                      )
                    ORDER BY b.created_at DESC, b.batch_id DESC
                    LIMIT 1
                    """
                ).fetchone()
                if row is None:
                    row = conn.execute(
                        """
                        SELECT * FROM juejin_batch
                        ORDER BY created_at DESC, batch_id DESC
                        LIMIT 1
                        """
                    ).fetchone()
                if row is None:
                    return {
                        "batch_id": None,
                        "batch_status": None,
                        "finished_at": None,
                        "items": [],
                    }

            batch = _decode_batch(row)
            assert batch is not None
            bid = batch["batch_id"]
            cand_map: dict[str, dict[str, Any]] = {
                str(c.get("code")): c
                for c in (batch.get("candidates") or [])
                if isinstance(c, dict) and c.get("code")
            }

            if asset:
                res_rows = conn.execute(
                    """
                    SELECT code, asset, name, best_strategy, final_score,
                           mdd_180d_pct, adx_14, stage1_rank,
                           stage1_return_pct, stage1_annual_pct, stage1_mdd_pct
                    FROM juejin_candidate_result
                    WHERE batch_id=? AND recommended=1 AND asset=?
                    ORDER BY COALESCE(final_score, -1e9) DESC,
                             stage1_rank IS NULL ASC, stage1_rank ASC, code ASC
                    LIMIT ?
                    """,
                    (bid, asset, safe_limit),
                ).fetchall()
            else:
                res_rows = conn.execute(
                    """
                    SELECT code, asset, name, best_strategy, final_score,
                           mdd_180d_pct, adx_14, stage1_rank,
                           stage1_return_pct, stage1_annual_pct, stage1_mdd_pct
                    FROM juejin_candidate_result
                    WHERE batch_id=? AND recommended=1
                    ORDER BY COALESCE(final_score, -1e9) DESC,
                             stage1_rank IS NULL ASC, stage1_rank ASC, code ASC
                    LIMIT ?
                    """,
                    (bid, safe_limit),
                ).fetchall()

            items: list[dict[str, Any]] = []
            for r in res_rows:
                code = str(r["code"])
                cand = cand_map.get(code) or {}
                raw_plan = cand.get("plan")
                plan = dict(raw_plan) if isinstance(raw_plan, dict) else {}
                raw_profile = cand.get("profile")
                profile = dict(raw_profile) if isinstance(raw_profile, dict) else {}
                items.append(
                    {
                        "code": code,
                        "asset": str(r["asset"]),
                        "name": r["name"] or code,
                        "best_strategy": r["best_strategy"],
                        "final_score": r["final_score"],
                        "mdd_180d_pct": r["mdd_180d_pct"],
                        "adx_14": r["adx_14"],
                        "stage1_rank": r["stage1_rank"],
                        "stage1_return_pct": r["stage1_return_pct"],
                        "stage1_annual_pct": r["stage1_annual_pct"],
                        "stage1_mdd_pct": r["stage1_mdd_pct"],
                        "plan": plan,
                        "profile": profile,
                    }
                )

            return {
                "batch_id": bid,
                "batch_status": batch["status"],
                "finished_at": batch.get("finished_at"),
                "items": items,
            }

    def delete_sim_snapshot(self, strategy_key: str) -> bool:
        key = str(strategy_key).strip()[:80]
        if not key:
            return False
        with self.db.write() as conn:
            cur = conn.execute(
                "DELETE FROM juejin_sim_snapshot WHERE strategy_key=?",
                (key,),
            )
            return cur.rowcount > 0
