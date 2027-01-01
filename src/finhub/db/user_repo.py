"""用户与会话 Repository：UserRepository。"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .common import now_iso, row_to_dict
from .connection import Database


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_username(username: str) -> str:
    return (username or "").strip().lower()


def _normalize_user_row(row: Any) -> dict[str, Any] | None:
    d = row_to_dict(row)
    if d is None:
        return None
    d["is_active"] = bool(d.get("is_active"))
    return d


class UserRepository:
    _SAFE_COLS = (
        "id, username, display_name, role, is_active, "
        "created_at, updated_at, last_login_at"
    )
    _FULL_COLS = (
        "id, username, display_name, password_hash, role, is_active, "
        "created_at, updated_at, last_login_at"
    )

    def __init__(self, db: Database):
        self.db = db

    def count(self) -> int:
        with self.db.read() as conn:
            row = conn.execute("SELECT COUNT(*) FROM users").fetchone()
            return int(row[0]) if row else 0

    def count_active_roots(self) -> int:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM users WHERE role='root' AND is_active=1"
            ).fetchone()
            return int(row[0]) if row else 0

    def list_users(self) -> list[dict[str, Any]]:
        sql = (
            f"SELECT {self._SAFE_COLS} FROM users "
            "ORDER BY CASE role WHEN 'root' THEN 0 ELSE 1 END, id ASC"
        )
        with self.db.read() as conn:
            return [
                _normalize_user_row(r)  # type: ignore[misc]
                for r in conn.execute(sql).fetchall()
            ]

    def get_by_id(self, user_id: int) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                f"SELECT {self._FULL_COLS} FROM users WHERE id=?",
                (int(user_id),),
            ).fetchone()
            return _normalize_user_row(row)

    def get_by_username(self, username: str) -> dict[str, Any] | None:
        norm = _normalize_username(username)
        if not norm:
            return None
        with self.db.read() as conn:
            row = conn.execute(
                f"SELECT {self._FULL_COLS} FROM users WHERE username=?",
                (norm,),
            ).fetchone()
            return _normalize_user_row(row)

    def get_primary_root(self) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute(
                f"SELECT {self._SAFE_COLS} FROM users "
                "WHERE role='root' ORDER BY is_active DESC, id ASC LIMIT 1"
            ).fetchone()
            return _normalize_user_row(row)

    def create_user(
        self,
        username: str,
        password_hash: str,
        *,
        role: str = "user",
        display_name: str = "",
        is_active: bool = True,
    ) -> dict[str, Any]:
        norm = _normalize_username(username)
        now = now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                """INSERT INTO users(
                       username, display_name, password_hash, role, is_active,
                       created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?)""",
                (
                    norm,
                    str(display_name or "").strip(),
                    password_hash,
                    role,
                    1 if is_active else 0,
                    now,
                    now,
                ),
            )
            row = conn.execute(
                f"SELECT {self._FULL_COLS} FROM users WHERE id=?",
                (int(cur.lastrowid),),
            ).fetchone()
            return _normalize_user_row(row)  # type: ignore[return-value]

    def upsert_user(
        self,
        username: str,
        password_hash: str,
        *,
        role: str = "user",
        display_name: str | None = None,
        is_active: bool = True,
    ) -> dict[str, Any]:
        norm = _normalize_username(username)
        now = now_iso()
        with self.db.write() as conn:
            existing = conn.execute(
                "SELECT id FROM users WHERE username=?",
                (norm,),
            ).fetchone()
            if existing is None:
                cur = conn.execute(
                    """INSERT INTO users(
                           username, display_name, password_hash, role, is_active,
                           created_at, updated_at
                       ) VALUES(?,?,?,?,?,?,?)""",
                    (
                        norm,
                        str(display_name or "").strip(),
                        password_hash,
                        role,
                        1 if is_active else 0,
                        now,
                        now,
                    ),
                )
                uid = int(cur.lastrowid)
            else:
                uid = int(existing[0])
                if display_name is None:
                    conn.execute(
                        """UPDATE users
                           SET password_hash=?, role=?, is_active=?, updated_at=?
                           WHERE id=?""",
                        (password_hash, role, 1 if is_active else 0, now, uid),
                    )
                else:
                    conn.execute(
                        """UPDATE users
                           SET display_name=?, password_hash=?, role=?, is_active=?, updated_at=?
                           WHERE id=?""",
                        (
                            str(display_name).strip(),
                            password_hash,
                            role,
                            1 if is_active else 0,
                            now,
                            uid,
                        ),
                    )
            row = conn.execute(
                f"SELECT {self._FULL_COLS} FROM users WHERE id=?",
                (uid,),
            ).fetchone()
            return _normalize_user_row(row)  # type: ignore[return-value]

    def update_user(self, user_id: int, patch: dict[str, Any]) -> dict[str, Any] | None:
        updates: list[str] = []
        args: list[Any] = []
        if "display_name" in patch:
            updates.append("display_name=?")
            args.append(str(patch["display_name"] or "").strip())
        if "role" in patch:
            updates.append("role=?")
            args.append(str(patch["role"]))
        if "is_active" in patch:
            updates.append("is_active=?")
            args.append(1 if patch["is_active"] else 0)
        if not updates:
            return self.get_by_id(user_id)
        updates.append("updated_at=?")
        args.append(now_iso())
        args.append(int(user_id))
        with self.db.write() as conn:
            cur = conn.execute(
                f"UPDATE users SET {', '.join(updates)} WHERE id=?",
                args,
            )
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                f"SELECT {self._FULL_COLS} FROM users WHERE id=?",
                (int(user_id),),
            ).fetchone()
            return _normalize_user_row(row)

    def update_password(self, user_id: int, password_hash: str) -> bool:
        with self.db.write() as conn:
            cur = conn.execute(
                "UPDATE users SET password_hash=?, updated_at=? WHERE id=?",
                (password_hash, now_iso(), int(user_id)),
            )
            return cur.rowcount > 0

    def touch_login(self, user_id: int) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE users SET last_login_at=? WHERE id=?",
                (now_iso(), int(user_id)),
            )

    def claim_orphan_active_grids(self, user_id: int) -> int:
        with self.db.write() as conn:
            cur = conn.execute(
                "UPDATE active_grid SET user_id=? WHERE user_id IS NULL",
                (int(user_id),),
            )
            return int(cur.rowcount or 0)

    def create_session(
        self,
        token_hash: str,
        user_id: int,
        *,
        expires_at: str,
        user_agent: str = "",
        ip: str = "",
    ) -> None:
        now = _utc_now_iso()
        with self.db.write() as conn:
            conn.execute("DELETE FROM user_session WHERE expires_at <= ?", (now,))
            conn.execute(
                """INSERT OR REPLACE INTO user_session(
                       token_hash, user_id, created_at, expires_at, last_seen_at,
                       user_agent, ip
                   ) VALUES(?,?,?,?,?,?,?)""",
                (
                    token_hash,
                    int(user_id),
                    now,
                    expires_at,
                    now,
                    (user_agent or "")[:512],
                    (ip or "")[:128],
                ),
            )

    def get_session_with_user(self, token_hash: str) -> dict[str, Any] | None:
        if not token_hash:
            return None
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT
                       s.token_hash AS s_token_hash,
                       s.user_id AS s_user_id,
                       s.created_at AS s_created_at,
                       s.expires_at AS s_expires_at,
                       s.last_seen_at AS s_last_seen_at,
                       s.user_agent AS s_user_agent,
                       s.ip AS s_ip,
                       u.id AS u_id,
                       u.username AS u_username,
                       u.display_name AS u_display_name,
                       u.role AS u_role,
                       u.is_active AS u_is_active,
                       u.created_at AS u_created_at,
                       u.updated_at AS u_updated_at,
                       u.last_login_at AS u_last_login_at
                   FROM user_session s
                   JOIN users u ON u.id = s.user_id
                   WHERE s.token_hash = ?""",
                (token_hash,),
            ).fetchone()
            if row is None:
                return None
            return {
                "session": {
                    "token_hash": row["s_token_hash"],
                    "user_id": int(row["s_user_id"]),
                    "created_at": row["s_created_at"],
                    "expires_at": row["s_expires_at"],
                    "last_seen_at": row["s_last_seen_at"],
                    "user_agent": row["s_user_agent"],
                    "ip": row["s_ip"],
                },
                "user": {
                    "id": int(row["u_id"]),
                    "username": row["u_username"],
                    "display_name": row["u_display_name"],
                    "role": row["u_role"],
                    "is_active": bool(row["u_is_active"]),
                    "created_at": row["u_created_at"],
                    "updated_at": row["u_updated_at"],
                    "last_login_at": row["u_last_login_at"],
                },
            }

    def touch_session(self, token_hash: str) -> None:
        with self.db.write() as conn:
            conn.execute(
                "UPDATE user_session SET last_seen_at=? WHERE token_hash=?",
                (_utc_now_iso(), token_hash),
            )

    def delete_session(self, token_hash: str) -> bool:
        if not token_hash:
            return False
        with self.db.write() as conn:
            cur = conn.execute(
                "DELETE FROM user_session WHERE token_hash=?",
                (token_hash,),
            )
            return cur.rowcount > 0

    def delete_user_sessions(
        self,
        user_id: int,
        *,
        except_token_hash: str | None = None,
    ) -> int:
        with self.db.write() as conn:
            if except_token_hash:
                cur = conn.execute(
                    "DELETE FROM user_session WHERE user_id=? AND token_hash!=?",
                    (int(user_id), except_token_hash),
                )
            else:
                cur = conn.execute(
                    "DELETE FROM user_session WHERE user_id=?",
                    (int(user_id),),
                )
            return int(cur.rowcount or 0)

    def purge_expired_sessions(self, now_utc_iso: str | None = None) -> int:
        cutoff = now_utc_iso or _utc_now_iso()
        with self.db.write() as conn:
            cur = conn.execute(
                "DELETE FROM user_session WHERE expires_at <= ?",
                (cutoff,),
            )
            return int(cur.rowcount or 0)

    def get_notify_setting(self, user_id: int) -> dict[str, Any]:
        uid = int(user_id)
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT user_id, feishu_webhook, notify_daily_brief, "
                "notify_national_alert, notify_juejin_weekly, updated_at "
                "FROM user_notify_setting WHERE user_id=?",
                (uid,),
            ).fetchone()
            if row is None:
                return {
                    "user_id": uid,
                    "feishu_webhook": "",
                    "notify_daily_brief": True,
                    "notify_national_alert": True,
                    "notify_juejin_weekly": True,
                    "updated_at": None,
                }
            return {
                "user_id": int(row["user_id"]),
                "feishu_webhook": str(row["feishu_webhook"] or ""),
                "notify_daily_brief": bool(row["notify_daily_brief"]),
                "notify_national_alert": bool(row["notify_national_alert"]),
                "notify_juejin_weekly": bool(row["notify_juejin_weekly"]),
                "updated_at": row["updated_at"],
            }

    def upsert_notify_setting(
        self,
        user_id: int,
        *,
        feishu_webhook: str | None = None,
        notify_daily_brief: bool | None = None,
        notify_national_alert: bool | None = None,
        notify_juejin_weekly: bool | None = None,
    ) -> None:
        uid = int(user_id)
        now = now_iso()
        with self.db.write() as conn:
            existing = conn.execute(
                "SELECT feishu_webhook, notify_daily_brief, "
                "notify_national_alert, notify_juejin_weekly "
                "FROM user_notify_setting WHERE user_id=?",
                (uid,),
            ).fetchone()
            if existing is None:
                hook = str(feishu_webhook) if feishu_webhook is not None else ""
                daily = 1 if (True if notify_daily_brief is None else notify_daily_brief) else 0
                national = 1 if (True if notify_national_alert is None else notify_national_alert) else 0
                juejin = 1 if (True if notify_juejin_weekly is None else notify_juejin_weekly) else 0
            else:
                hook = str(feishu_webhook) if feishu_webhook is not None else str(existing["feishu_webhook"] or "")
                daily = (
                    (1 if notify_daily_brief else 0)
                    if notify_daily_brief is not None
                    else int(existing["notify_daily_brief"])
                )
                national = (
                    (1 if notify_national_alert else 0)
                    if notify_national_alert is not None
                    else int(existing["notify_national_alert"])
                )
                juejin = (
                    (1 if notify_juejin_weekly else 0)
                    if notify_juejin_weekly is not None
                    else int(existing["notify_juejin_weekly"])
                )
            conn.execute(
                """INSERT INTO user_notify_setting(
                       user_id, feishu_webhook, notify_daily_brief,
                       notify_national_alert, notify_juejin_weekly, updated_at
                   ) VALUES(?,?,?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET
                       feishu_webhook=excluded.feishu_webhook,
                       notify_daily_brief=excluded.notify_daily_brief,
                       notify_national_alert=excluded.notify_national_alert,
                       notify_juejin_weekly=excluded.notify_juejin_weekly,
                       updated_at=excluded.updated_at""",
                (uid, hook, daily, national, juejin, now),
            )

    def list_active_users_with_notify(self) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """SELECT
                       u.id,
                       u.username,
                       u.display_name,
                       u.role,
                       COALESCE(s.feishu_webhook, '') AS feishu_webhook,
                       COALESCE(s.notify_daily_brief, 1) AS notify_daily_brief,
                       COALESCE(s.notify_national_alert, 1) AS notify_national_alert,
                       COALESCE(s.notify_juejin_weekly, 1) AS notify_juejin_weekly,
                       s.updated_at
                   FROM users u
                   LEFT JOIN user_notify_setting s ON s.user_id = u.id
                   WHERE u.is_active = 1
                   ORDER BY CASE u.role WHEN 'root' THEN 0 ELSE 1 END, u.id ASC"""
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "username": r["username"],
                    "display_name": r["display_name"],
                    "role": r["role"],
                    "feishu_webhook": str(r["feishu_webhook"] or ""),
                    "notify_daily_brief": bool(r["notify_daily_brief"]),
                    "notify_national_alert": bool(r["notify_national_alert"]),
                    "notify_juejin_weekly": bool(r["notify_juejin_weekly"]),
                    "updated_at": r["updated_at"],
                }
                for r in rows
            ]
