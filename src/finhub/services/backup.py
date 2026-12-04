"""SQLite 备份：写主库 + 5m 缓存快照，并按 ``FINHUB_BACKUP_KEEP`` 清理旧快照。

CLI（每日 ``finhub-backup.timer``）和 Web 后台任务（``/ops/backup``）共用同一套
"创建 + 清理" 逻辑，避免 Web 触发的备份无限累积把磁盘吃满。
"""
from __future__ import annotations

import datetime as dt
import logging
import shutil
from pathlib import Path

from ..config import Settings

log = logging.getLogger(__name__)

DB_GLOB = "finhub-*.db"
INTRADAY_GLOB = "intraday-*.sqlite3"


def prune_backups(backup_dir: Path, pattern: str, keep: int) -> int:
    """按文件名（含时间戳，天然有序）只保留最新 ``keep`` 份，返回删除数量。"""
    keep = max(1, int(keep))
    files = sorted(backup_dir.glob(pattern))
    removed = 0
    for old in files[:-keep]:
        try:
            old.unlink()
            removed += 1
        except OSError:  # pragma: no cover - 文件被占用/权限异常时不影响本次备份
            log.warning("删除旧备份失败: %s", old)
    return removed


def create_backup(db, settings: Settings) -> dict:
    """备份主库与 5m 缓存，然后保留最新 ``settings.backup_keep`` 份。"""
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = settings.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)

    dest = db.backup(backup_dir / f"finhub-{stamp}.db")

    intraday_dest: Path | None = None
    intraday = settings.intraday_cache_path
    if intraday.exists():
        intraday_dest = backup_dir / f"intraday-{stamp}.sqlite3"
        shutil.copy2(intraday, intraday_dest)

    keep = max(1, int(settings.backup_keep))
    pruned = prune_backups(backup_dir, DB_GLOB, keep)
    pruned += prune_backups(backup_dir, INTRADAY_GLOB, keep)
    return {
        "backup": str(dest),
        "intraday": str(intraday_dest) if intraday_dest else None,
        "keep": keep,
        "pruned": pruned,
    }
