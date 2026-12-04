"""打包回归测试（Issue #18）：非可编辑安装必须带上 db/schema.sql。

测试在临时目录复制源码后真实构建 wheel，再解压到隔离目录模拟 site-packages，
最后用该目录执行 initdb / weekly-notify --dry-run / 应用启动。全程不访问网络。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ENTRY = "finhub/db/schema.sql"


def _build_wheel(project: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    code = (
        "from setuptools import build_meta;"
        f"print(build_meta.build_wheel({str(out_dir)!r}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=project,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, (
        f"wheel 构建失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    wheels = sorted(out_dir.glob("finhub-*.whl"))
    assert wheels, f"未生成 wheel:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    return wheels[-1]


@pytest.fixture(scope="module")
def built_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("wheel-build")
    project = tmp / "project"
    project.mkdir()
    shutil.copy2(ROOT / "pyproject.toml", project / "pyproject.toml")
    shutil.copytree(
        ROOT / "src",
        project / "src",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.egg-info"),
    )
    return _build_wheel(project, tmp / "dist")


@pytest.fixture(scope="module")
def installed_site(
    built_wheel: Path, tmp_path_factory: pytest.TempPathFactory
) -> Path:
    site_packages = tmp_path_factory.mktemp("site-packages")
    with zipfile.ZipFile(built_wheel) as wheel:
        wheel.extractall(site_packages)
    # 解压 wheel 等价于纯 Python 包的 site-packages 安装结果。
    assert (site_packages / SCHEMA_ENTRY).is_file()
    return site_packages


def _installed_env(installed_site: Path, home: Path, db_path: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(installed_site),
        "FINHUB_HOME": str(home),
        "FINHUB_DB": str(db_path),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def _run(args: list[str], env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(args, env=env, cwd=cwd, capture_output=True, text=True)


def _init_db(installed_site: Path, home: Path) -> Path:
    db_path = home / "finhub.db"
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "initdb"],
        _installed_env(installed_site, home, db_path),
        home.parent,
    )
    assert proc.returncode == 0, f"initdb 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    return db_path


def test_wheel_contains_schema_sql(built_wheel: Path) -> None:
    with zipfile.ZipFile(built_wheel) as wheel:
        assert SCHEMA_ENTRY in wheel.namelist()
        sql = wheel.read(SCHEMA_ENTRY).decode("utf-8")
    assert "CREATE TABLE" in sql.upper()


def test_installed_package_initdb_creates_schema(
    installed_site: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    db_path = _init_db(installed_site, home)

    assert db_path.is_file()
    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    assert "instrument" in tables
    assert version is not None


def test_installed_package_weekly_notify_dry_run(
    installed_site: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    _init_db(installed_site, home)
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "weekly-notify", "--dry-run"],
        _installed_env(installed_site, home, home / "finhub.db"),
        tmp_path,
    )
    assert proc.returncode == 0, f"weekly-notify 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "finhub 每周网格" in proc.stdout


def test_installed_package_app_startup(installed_site: Path, tmp_path: Path) -> None:
    home = tmp_path / "home"
    db_path = home / "finhub.db"
    # 用 TestClient 触发 FastAPI lifespan（与 serve 启动走同一条 db.init 路径），
    # 但不监听真实端口，避免测试环境端口冲突。
    code = (
        "from fastapi.testclient import TestClient;"
        "from finhub.api.app import app\n"
        "with TestClient(app):\n"
        "    print('started')\n"
    )
    proc = _run(
        [sys.executable, "-c", code],
        _installed_env(installed_site, home, db_path),
        tmp_path,
    )
    assert proc.returncode == 0, f"应用启动失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert proc.stdout.strip().splitlines()[-1] == "started"
    assert db_path.is_file()
