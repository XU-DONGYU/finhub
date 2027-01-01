"""运维与活跃网格 Repository：OpsRepository、ActiveGridRepository。"""
from __future__ import annotations

from typing import Any, Iterable

from .common import dumps, loads, now_iso, row_to_dict
from .connection import Database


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

    def has_notify_sent(self, kind: str, trade_date: str, *, user_id: int | None = None) -> bool:
        uid = int(user_id) if user_id is not None else 0
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT 1 FROM notify_log "
                "WHERE kind=? AND trade_date=? AND COALESCE(user_id, 0)=? AND status='sent' LIMIT 1",
                (kind, trade_date, uid),
            ).fetchone()
            return row is not None

    def record_notify(self, kind: str, trade_date: str, status: str,
                      summary: str | None = None, *, user_id: int | None = None) -> int:
        uid = int(user_id) if user_id is not None else None
        with self.db.write() as conn:
            cur = conn.execute(
                "INSERT INTO notify_log(kind, trade_date, status, summary, user_id, created_at) "
                "VALUES(?,?,?,?,?,?)",
                (kind, trade_date, status, summary, uid, now_iso()),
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

    def list(self, status: str | None = None, *, user_id: int | None = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM active_grid"
        clauses: list[str] = []
        args: list[Any] = []
        if user_id is not None:
            clauses.append("user_id=?")
            args.append(int(user_id))
        if status:
            clauses.append("status=?")
            args.append(status)
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += f" ORDER BY {self._STATUS_ORDER}, updated_at DESC, id DESC"
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(sql, args)]

    def get(self, grid_id: int, *, user_id: int | None = None) -> dict[str, Any] | None:
        sql = "SELECT * FROM active_grid WHERE id=?"
        args: list[Any] = [int(grid_id)]
        if user_id is not None:
            sql += " AND user_id=?"
            args.append(int(user_id))
        with self.db.read() as conn:
            row = conn.execute(sql, args).fetchone()
            return row_to_dict(row)

    def create(self, data: dict[str, Any]) -> dict[str, Any]:
        now = now_iso()
        raw_uid = data.get("user_id")
        uid = int(raw_uid) if raw_uid is not None else None
        with self.db.write() as conn:
            cur = conn.execute(
                """INSERT INTO active_grid(
                       user_id, code, asset, name, status, lower_price, upper_price, step_pct,
                       base_price, lot_shares, avg_cost, note, created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    uid,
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

    def update(self, grid_id: int, patch: dict[str, Any], *, user_id: int | None = None) -> dict[str, Any] | None:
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
            return self.get(grid_id, user_id=user_id)
        updates.append("updated_at=?")
        args.append(now_iso())
        where_sql = "id=?"
        args.append(int(grid_id))
        if user_id is not None:
            where_sql += " AND user_id=?"
            args.append(int(user_id))
        with self.db.write() as conn:
            cur = conn.execute(
                f"UPDATE active_grid SET {', '.join(updates)} WHERE {where_sql}",
                args,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute("SELECT * FROM active_grid WHERE id=?", (int(grid_id),)).fetchone()
            return row_to_dict(row)

    def delete(self, grid_id: int, *, user_id: int | None = None) -> bool:
        sql = "DELETE FROM active_grid WHERE id=?"
        args: list[Any] = [int(grid_id)]
        if user_id is not None:
            sql += " AND user_id=?"
            args.append(int(user_id))
        with self.db.write() as conn:
            cur = conn.execute(sql, args)
            return cur.rowcount > 0
