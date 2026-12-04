"""5 分钟缓存路径解析优先级（AC5）。

优先级：``FINHUB_INTRADAY_CACHE`` > cwd ``data/`` > 项目根 ``data/``。
测试全部使用临时目录，不读取开发者机器上的真实缓存。
"""
from __future__ import annotations

from pathlib import Path

from finhub.backtest5m import data


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


def test_env_var_wins_even_when_other_candidates_exist(tmp_path, monkeypatch):
    env_cache = _touch(tmp_path / "env" / "intraday.sqlite3")
    cwd = tmp_path / "cwd"
    _touch(cwd / "data" / "intraday.sqlite3")
    root = tmp_path / "root"
    _touch(root / "data" / "intraday.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(env_cache))
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(data, "project_root", lambda: root)

    assert data.cache_path() == env_cache.resolve()


def test_blank_env_var_is_ignored(tmp_path, monkeypatch):
    monkeypatch.setenv(data.ENV_CACHE, "   ")
    cwd = tmp_path / "cwd"
    cwd_cache = _touch(cwd / "data" / "intraday.sqlite3")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(data, "project_root", lambda: tmp_path / "missing-root")

    assert data.cache_path() == cwd_cache.resolve()


def test_cwd_data_wins_over_project_root(tmp_path, monkeypatch):
    monkeypatch.delenv(data.ENV_CACHE, raising=False)
    cwd = tmp_path / "cwd"
    cwd_cache = _touch(cwd / "data" / "intraday.sqlite3")
    root = tmp_path / "root"
    _touch(root / "data" / "intraday.sqlite3")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(data, "project_root", lambda: root)

    assert data.cache_path() == cwd_cache.resolve()


def test_project_root_is_final_fallback(tmp_path, monkeypatch):
    monkeypatch.delenv(data.ENV_CACHE, raising=False)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    root = tmp_path / "root"
    root_cache = _touch(root / "data" / "intraday.sqlite3")
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(data, "project_root", lambda: root)

    assert data.cache_path() == root_cache.resolve()


def test_missing_everywhere_returns_project_root_path_without_creating_it(
    tmp_path, monkeypatch
):
    monkeypatch.delenv(data.ENV_CACHE, raising=False)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    root = tmp_path / "root"
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(data, "project_root", lambda: root)

    resolved = data.cache_path()

    assert resolved == (root / "data" / "intraday.sqlite3").resolve()
    assert not resolved.exists()
