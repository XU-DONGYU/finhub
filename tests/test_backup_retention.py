"""备份保留策略：只保留最新 N 份，CLI 与 Web 任务共用同一实现。"""
from __future__ import annotations

from pathlib import Path

from finhub.config import Settings
from finhub.services.backup import create_backup, prune_backups


def _fake_backup(backup_dir: Path, name: str) -> Path:
    p = backup_dir / name
    p.write_bytes(b"x")
    return p


def test_prune_keeps_newest(tmp_path):
    for i in range(5):
        _fake_backup(tmp_path, f"finhub-2026010{i}-030000.db")

    removed = prune_backups(tmp_path, "finhub-*.db", 2)

    names = sorted(p.name for p in tmp_path.glob("finhub-*.db"))
    assert removed == 3
    assert names == ["finhub-20260103-030000.db", "finhub-20260104-030000.db"]


def test_prune_noop_when_within_limit(tmp_path):
    _fake_backup(tmp_path, "finhub-20260101-030000.db")

    assert prune_backups(tmp_path, "finhub-*.db", 7) == 0
    assert len(list(tmp_path.glob("finhub-*.db"))) == 1


def test_prune_treats_zero_as_one(tmp_path):
    for i in range(3):
        _fake_backup(tmp_path, f"intraday-2026010{i}-030000.sqlite3")

    assert prune_backups(tmp_path, "intraday-*.sqlite3", 0) == 2
    assert len(list(tmp_path.glob("intraday-*.sqlite3"))) == 1


class _FakeDb:
    def backup(self, dest):
        Path(dest).write_bytes(b"db")
        return Path(dest)


def test_create_backup_uses_settings_keep(tmp_path):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    for i in range(4):
        _fake_backup(backup_dir, f"finhub-2026010{i}-030000.db")
    _fake_backup(backup_dir, "intraday-20260101-030000.sqlite3")

    settings = Settings(
        backup_dir=backup_dir,
        backup_keep=2,
        intraday_cache_path=tmp_path / "missing-intraday.sqlite3",
    )

    result = create_backup(_FakeDb(), settings)

    assert result["keep"] == 2
    # 4 份旧主库 + 本次 1 份 → 保留 2 份，删 3 份；intraday 只有 1 份，不删
    assert result["pruned"] == 3
    assert Path(result["backup"]).exists()
    assert len(list(backup_dir.glob("finhub-*.db"))) == 2
