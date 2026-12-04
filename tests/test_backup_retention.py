"""备份保留策略：只保留最新 N 份，CLI 与 Web 任务共用同一实现。"""
from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path

import pytest

from finhub.config import Settings
from finhub.services.backup import create_backup, prune_backups


def _fake_backup(backup_dir: Path, name: str) -> Path:
    p = backup_dir / name
    p.write_bytes(b"x")
    return p


def _stamp_days_ago(days: int) -> str:
    return (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y%m%d-%H%M%S")


def test_prune_keeps_newest(tmp_path):
    for day in range(1, 6):
        _fake_backup(tmp_path, f"finhub-202601{day:02d}-030000.db")

    removed = prune_backups(tmp_path, "finhub-*.db", 2)

    names = sorted(p.name for p in tmp_path.glob("finhub-*.db"))
    assert removed == 3
    assert names == ["finhub-20260104-030000.db", "finhub-20260105-030000.db"]


def test_prune_noop_when_within_limit(tmp_path):
    _fake_backup(tmp_path, "finhub-20260101-030000.db")

    assert prune_backups(tmp_path, "finhub-*.db", 7) == 0
    assert len(list(tmp_path.glob("finhub-*.db"))) == 1


def test_prune_keep_larger_than_file_count_removes_nothing(tmp_path):
    for day in range(1, 4):
        _fake_backup(tmp_path, f"finhub-202601{day:02d}-030000.db")

    assert prune_backups(tmp_path, "finhub-*.db", 7) == 0
    assert len(list(tmp_path.glob("finhub-*.db"))) == 3


def test_prune_keep_one_only_newest(tmp_path):
    for day in range(1, 4):
        _fake_backup(tmp_path, f"finhub-202601{day:02d}-030000.db")

    assert prune_backups(tmp_path, "finhub-*.db", 1) == 2
    assert [p.name for p in tmp_path.glob("finhub-*.db")] == [
        "finhub-20260103-030000.db"
    ]


def test_prune_treats_zero_as_one(tmp_path):
    for day in range(1, 4):
        _fake_backup(tmp_path, f"intraday-202601{day:02d}-030000.sqlite3")

    assert prune_backups(tmp_path, "intraday-*.sqlite3", 0) == 2
    assert len(list(tmp_path.glob("intraday-*.sqlite3"))) == 1


def test_prune_ignores_non_timestamp_names(tmp_path):
    """非标准命名不参与排序/保留计数，也不会被自动删除。"""
    oldest = _fake_backup(tmp_path, "finhub-20260101-030000.db")
    middle = _fake_backup(tmp_path, "finhub-20260102-030000.db")
    newest = _fake_backup(tmp_path, "finhub-20260103-030000.db")
    manual = _fake_backup(tmp_path, "finhub-manual-restore.db")

    # 字典序里 manual 排最后；按时间戳只应删掉最旧的 20260101，保留最新两份。
    assert prune_backups(tmp_path, "finhub-*.db", 2) == 1
    assert not oldest.exists()
    assert middle.exists()
    assert newest.exists()
    assert manual.exists()


def test_prune_counts_only_successful_deletes(tmp_path, monkeypatch, caplog):
    _fake_backup(tmp_path, "finhub-20260101-030000.db")
    _fake_backup(tmp_path, "finhub-20260102-030000.db")
    _fake_backup(tmp_path, "finhub-20260103-030000.db")
    original_unlink = Path.unlink

    def flaky_unlink(self, *args, **kwargs):
        if self.name == "finhub-20260101-030000.db":
            raise OSError("file is busy")
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)
    with caplog.at_level(logging.WARNING):
        removed = prune_backups(tmp_path, "finhub-*.db", 1)

    # 两份待删：一份失败、一份成功，计数只算成功的；失败文件保留。
    assert removed == 1
    assert (tmp_path / "finhub-20260101-030000.db").exists()
    assert not (tmp_path / "finhub-20260102-030000.db").exists()
    assert (tmp_path / "finhub-20260103-030000.db").exists()
    assert "删除旧备份失败" in caplog.text


class _FakeDb:
    def backup(self, dest):
        Path(dest).write_bytes(b"db")
        return Path(dest)


class _ExplodingDb:
    def backup(self, dest):
        Path(dest).write_bytes(b"partial")
        raise OSError("disk full")


def test_create_backup_uses_settings_keep(tmp_path):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    for days in range(4):
        _fake_backup(backup_dir, f"finhub-{_stamp_days_ago(days + 10)}.db")
    _fake_backup(backup_dir, f"intraday-{_stamp_days_ago(10)}.sqlite3")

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


def test_create_backup_copies_intraday_when_present(tmp_path):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    intraday = tmp_path / "intraday.sqlite3"
    intraday.write_bytes(b"intraday-cache")

    settings = Settings(
        backup_dir=backup_dir,
        backup_keep=3,
        intraday_cache_path=intraday,
    )

    result = create_backup(_FakeDb(), settings)

    assert result["intraday"] is not None
    intraday_dest = Path(result["intraday"])
    assert intraday_dest.parent == backup_dir
    assert intraday_dest.name.startswith("intraday-")
    assert intraday_dest.name.endswith(".sqlite3")
    assert intraday_dest.read_bytes() == b"intraday-cache"
    assert Path(result["backup"]).read_bytes() == b"db"


def test_create_backup_rolls_back_on_intraday_copy_failure(tmp_path, monkeypatch):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    intraday = tmp_path / "intraday.sqlite3"
    intraday.write_bytes(b"x")
    settings = Settings(
        backup_dir=backup_dir,
        backup_keep=3,
        intraday_cache_path=intraday,
    )

    def boom(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr("finhub.services.backup.shutil.copy2", boom)

    with pytest.raises(OSError):
        create_backup(_FakeDb(), settings)

    # 主库快照已落盘，但本次调用失败后必须一起清理，不能留下“半份”备份。
    assert list(backup_dir.glob("finhub-*.db")) == []
    assert list(backup_dir.glob("intraday-*.sqlite3")) == []


def test_create_backup_rolls_back_when_db_backup_fails(tmp_path):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    settings = Settings(
        backup_dir=backup_dir,
        backup_keep=3,
        intraday_cache_path=tmp_path / "missing-intraday.sqlite3",
    )

    with pytest.raises(OSError):
        create_backup(_ExplodingDb(), settings)

    # db.backup 写了一半才抛错时，也要按预定目标路径删除残留文件。
    assert list(backup_dir.glob("finhub-*.db")) == []


@pytest.mark.parametrize("raw", ["abc", "0", "-5", "1.5"])
def test_settings_backup_keep_invalid_falls_back_to_default(raw, monkeypatch, caplog):
    monkeypatch.setenv("FINHUB_BACKUP_KEEP", raw)

    with caplog.at_level(logging.WARNING):
        settings = Settings.from_env()

    assert settings.backup_keep == 7
    assert "FINHUB_BACKUP_KEEP" in caplog.text
    assert "回退默认值 7" in caplog.text


def test_settings_backup_keep_accepts_positive_value(monkeypatch):
    monkeypatch.setenv("FINHUB_BACKUP_KEEP", "3")

    assert Settings.from_env().backup_keep == 3


def test_prune_ignores_invalid_calendar_timestamp(tmp_path):
    invalid = _fake_backup(tmp_path, "finhub-20261340-030000.db")
    valid = _fake_backup(tmp_path, "finhub-20260101-030000.db")

    # 形如 20261340 的非法日期不参与排序，也不会被自动删除。
    assert prune_backups(tmp_path, "finhub-*.db", 1) == 0
    assert invalid.exists()
    assert valid.exists()


def test_prune_skips_directories_matching_glob(tmp_path):
    directory = tmp_path / "finhub-20260101-030000.db"
    directory.mkdir()
    _fake_backup(tmp_path, "finhub-20260102-030000.db")

    assert prune_backups(tmp_path, "finhub-*.db", 1) == 0
    assert directory.is_dir()


def test_create_backup_rollback_failure_is_logged(tmp_path, monkeypatch, caplog):
    backup_dir = tmp_path / "backup"
    backup_dir.mkdir()
    settings = Settings(
        backup_dir=backup_dir,
        backup_keep=3,
        intraday_cache_path=tmp_path / "missing-intraday.sqlite3",
    )

    def failing_unlink(self, *args, **kwargs):
        raise OSError("permission denied")

    monkeypatch.setattr(Path, "unlink", failing_unlink)

    with caplog.at_level(logging.WARNING):
        with pytest.raises(OSError):
            create_backup(_ExplodingDb(), settings)

    assert "回滚部分备份失败" in caplog.text
    assert list(backup_dir.glob("finhub-*.db"))
