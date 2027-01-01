"""SQLite 连接、schema 初始化、事务与备份。"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self, *, readonly: bool = False) -> sqlite3.Connection:
        if readonly:
            uri = f"file:{self.path.as_posix()}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=15, check_same_thread=False)
        else:
            conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def init(self) -> None:
        sql = SCHEMA_PATH.read_text(encoding="utf-8")
        with self.connect() as conn:
            # 兼容旧库：schema.sql 含 idx_active_grid_user_status 与 notify_log(user_id) 唯一索引，需先补齐列再执行 DDL
            self._ensure_active_grid_user_id(conn)
            self._ensure_notify_log_user_id(conn)
            conn.executescript(sql)
            row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
            if not row or row[0] is None:
                conn.execute(
                    "INSERT INTO schema_version(version, applied_at) VALUES (?, datetime('now'))",
                    (SCHEMA_VERSION,),
                )
            self._repair_star_tencent_lot(conn)
            self._migrate_multi_user(conn)
            conn.commit()

    @staticmethod
    def _ensure_active_grid_user_id(conn: sqlite3.Connection) -> None:
        """若旧库已存在 active_grid 但缺少 user_id 列，先补列避免 schema.sql 建索引失败。"""
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='active_grid'"
        ).fetchone()
        if exists is None:
            return
        cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(active_grid)").fetchall()
        }
        if "user_id" not in cols:
            conn.execute(
                "ALTER TABLE active_grid ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE"
            )

    @staticmethod
    def _ensure_notify_log_user_id(conn: sqlite3.Connection) -> None:
        """若旧库已存在 notify_log 但缺少 user_id 列或旧版双列唯一索引，先行升级。"""
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='notify_log'"
        ).fetchone()
        if exists is None:
            return
        cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(notify_log)").fetchall()
        }
        if "user_id" not in cols:
            conn.execute(
                "ALTER TABLE notify_log ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE"
            )
        idx_row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_notify_log_sent_unique'"
        ).fetchone()
        if idx_row is not None and "user_id" not in str(idx_row[0] or "").lower():
            conn.execute("DROP INDEX IF EXISTS idx_notify_log_sent_unique")

    @staticmethod
    def _repair_star_tencent_lot(conn: sqlite3.Connection) -> None:
        """一次性幂等修复历史版本因腾讯 688/689 按手误乘 100 倍导致的成交量与估算成交额虚高。"""
        done = conn.execute(
            "SELECT 1 FROM meta WHERE key = 'fix_star_tencent_lot_v1'"
        ).fetchone()
        if done:
            return
        conn.execute(
            """
            UPDATE bar_daily
            SET volume = volume / 100.0,
                amount = ROUND(amount / 100.0, 2)
            WHERE source = 'tencent:est_amount'
              AND instrument_id IN (
                  SELECT id FROM instrument
                  WHERE asset = 'stock' AND (code LIKE '688%' OR code LIKE '689%')
              )
            """
        )
        conn.execute(
            """
            UPDATE bar_daily
            SET volume = volume / 100.0
            WHERE source = 'tencent'
              AND instrument_id IN (
                  SELECT id FROM instrument
                  WHERE asset = 'stock' AND (code LIKE '688%' OR code LIKE '689%')
              )
            """
        )
        conn.execute(
            "INSERT OR REPLACE INTO meta(key, value) VALUES ('fix_star_tencent_lot_v1', datetime('now'))"
        )

    @staticmethod
    def _migrate_multi_user(conn: sqlite3.Connection) -> None:
        """幂等迁移 active_grid.user_id 与历史孤立网格归属（新库零写入）。"""
        cols = {
            str(row[1])
            for row in conn.execute("PRAGMA table_info(active_grid)").fetchall()
        }
        if "user_id" not in cols:
            conn.execute(
                "ALTER TABLE active_grid ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_active_grid_user_status "
                "ON active_grid(user_id, status, code)"
            )
        has_orphan = conn.execute(
            "SELECT 1 FROM active_grid WHERE user_id IS NULL LIMIT 1"
        ).fetchone()
        if has_orphan is not None:
            root = conn.execute(
                "SELECT id FROM users WHERE role='root' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if root is not None:
                conn.execute(
                    "UPDATE active_grid SET user_id=? WHERE user_id IS NULL",
                    (int(root[0]),),
                )

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect(readonly=True)
        try:
            yield conn
        finally:
            conn.close()

    def backup(self, dest: str | Path) -> Path:
        target = Path(dest)
        target.parent.mkdir(parents=True, exist_ok=True)
        src = self.connect(readonly=True)
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return target

    def size_mb(self) -> float:
        return round(self.path.stat().st_size / 1024 / 1024, 2) if self.path.exists() else 0.0

    def counts(self) -> dict[str, int]:
        tables = ["instrument", "bar_daily", "metric", "screen_result", "etf_share",
                  "index_weight", "overlap_pair", "etf_flow_signal"]
        out: dict[str, int] = {}
        with self.read() as conn:
            for t in tables:
                try:
                    # O(1) B-tree rightmost lookup: tables >50k rows skip full-table COUNT(*) scan.
                    max_id = int(conn.execute(f"SELECT COALESCE(MAX(rowid), 0) FROM {t}").fetchone()[0])
                    if max_id <= 50_000:
                        out[t] = int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
                    else:
                        out[t] = max_id
                except sqlite3.Error:
                    out[t] = 0
        return out
