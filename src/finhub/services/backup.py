"""SQLite 备份：写主库 + 5m 缓存快照，并按 ``FINHUB_BACKUP_KEEP`` 清理旧快照。

CLI（每日 ``finhub-backup.timer``）和 Web 后台任务（``/ops/backup``）共用同一套
"创建 + 清理" 逻辑，避免 Web 触发的备份无限累积把磁盘吃满。

保留策略只认本模块生成的固定命名
（``finhub-YYYYMMDD-HHMMSS.db`` / ``intraday-YYYYMMDD-HHMMSS.sqlite3``）：

- 时间戳先解析为 ``datetime`` 再排序，跨年/跨月不依赖文件名字典序；
- 非标准文件（如手工恢复的 ``finhub-manual-restore.db``）不参与保留计数，
  也不会被自动删除，避免误删人工恢复点。

这是有意的保守取舍：宁可留下一个手工文件，也不让一次自动清理删掉无法重建的数据。
"""
from __future__ import annotations

import datetime as dt
import logging
import re
import shutil
from pathlib import Path

from ..config import Settings

log = logging.getLogger(__name__)

DB_GLOB = "finhub-*.db"
INTRADAY_GLOB = "intraday-*.sqlite3"

# 定宽时间戳；解析后排序，避免把 "finhub-manual-*.db" 之类混进保留窗口。
_STANDARD_BACKUP_RE = re.compile(
    r"^(?:finhub-(?P<db_ts>\d{8}-\d{6})\.db"
    r"|intraday-(?P<intraday_ts>\d{8}-\d{6})\.sqlite3)$"
)


def _backup_timestamp(path: Path) -> dt.datetime | None:
    """返回标准备份文件名里的时间戳；非标准命名返回 ``None``。"""
    match = _STANDARD_BACKUP_RE.match(path.name)
    if match is None:
        return None
    raw = match.group("db_ts") or match.group("intraday_ts")
    try:
        return dt.datetime.strptime(raw, "%Y%m%d-%H%M%S")
    except ValueError:
        # 形如 20261340-030000 的非法日期：不参与排序，也不自动删除。
        return None


def prune_backups(backup_dir: Path, pattern: str, keep: int) -> int:
    """只保留标准命名中最新 ``keep`` 份，返回成功删除的数量。

    非标准文件不参与保留计数，也不会被删除；删除失败（占用/权限）只告警，
    不影响本次备份，返回值只统计真正删除成功的文件。
    """
    keep = max(1, int(keep))
    files: list[tuple[dt.datetime, Path]] = []
    for path in backup_dir.glob(pattern):
        if not path.is_file():
            continue
        stamp = _backup_timestamp(path)
        if stamp is not None:
            files.append((stamp, path))
    files.sort(key=lambda item: (item[0], item[1].name))

    removed = 0
    for _, old in files[:-keep]:
        try:
            old.unlink()
            removed += 1
        except OSError:  # 文件被占用/权限不足时不影响本次备份
            log.warning("删除旧备份失败: %s", old)
    return removed


def create_backup(db, settings: Settings) -> dict:
    """备份主库与 5m 缓存，然后保留最新 ``settings.backup_keep`` 份。

    任一步失败都会删除本次已写入的部分快照后重抛，避免留下“半份”备份
    或让失败重试不断累积磁盘占用。
    """
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = settings.backup_dir
    backup_dir.mkdir(parents=True, exist_ok=True)

    dest = backup_dir / f"finhub-{stamp}.db"
    intraday_dest: Path | None = None
    written: list[Path] = [dest]
    try:
        db.backup(dest)
        intraday = settings.intraday_cache_path
        if intraday.exists():
            intraday_dest = backup_dir / f"intraday-{stamp}.sqlite3"
            written.append(intraday_dest)
            shutil.copy2(intraday, intraday_dest)
    except Exception:
        for partial in reversed(written):
            try:
                partial.unlink(missing_ok=True)
            except OSError:
                log.warning("回滚部分备份失败: %s", partial)
        raise

    keep = max(1, int(settings.backup_keep))
    pruned = prune_backups(backup_dir, DB_GLOB, keep)
    pruned += prune_backups(backup_dir, INTRADAY_GLOB, keep)
    return {
        "backup": str(dest),
        "intraday": str(intraday_dest) if intraday_dest else None,
        "keep": keep,
        "pruned": pruned,
    }
