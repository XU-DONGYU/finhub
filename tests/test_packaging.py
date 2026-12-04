"""打包回归测试（Issue #18）：非可编辑安装必须带上 db/schema.sql。

覆盖三条真实安装路径：
1. wheel / sdist 内均包含 ``finhub/db/schema.sql``，且 DDL 关键表齐全；
2. 用 ``pip install --no-deps --target`` 安装 wheel 到隔离 site-packages，
   不依赖仓库 ``src/`` 或可编辑安装；
3. 隔离安装后执行 ``initdb``、``weekly-notify --dry-run``，并启动真实
   ``python -m finhub.cli serve`` 子进程，通过 ``/api/v1/health`` 探测。

测试只使用本机临时目录与回环端口，不访问外网。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ENTRY = "finhub/db/schema.sql"
BUILD_FILES = ("pyproject.toml", "MANIFEST.in", "setup.cfg", "setup.py")
BUILD_GLOBS = ("README*", "LICENSE*", "COPYING*", "CHANGELOG*")
# PRD §2.1/§2.2/§2.4 依赖的核心表；schema 被截断或替换时必须在这里失败。
KEY_TABLES = (
    "schema_version",
    "instrument",
    "bar_daily",
    "metric",
    "screen_run",
    "screen_result",
    "screen_state",
    "etf_share",
    "index_weight",
    "overlap_pair",
    "dragon_tiger_day",
    "job_run",
    "source_status",
    "audit_log",
)


def _stage_project(project: Path) -> None:
    """复制真实构建所需的全部仓库根文件，避免临时目录与发布路径不一致。"""
    project.mkdir(parents=True, exist_ok=True)
    for name in BUILD_FILES:
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, project / name)
    for pattern in BUILD_GLOBS:
        for source in ROOT.glob(pattern):
            if source.is_file():
                shutil.copy2(source, project / source.name)
    shutil.copytree(
        ROOT / "src",
        project / "src",
        ignore=shutil.ignore_patterns(
            "__pycache__", "*.pyc", "*.egg-info", "build", "dist", ".pytest_cache"
        ),
    )


def _build(project: Path, out_dir: Path, kind: str) -> Path:
    """用 setuptools 构建后端真实构建 wheel 或 sdist，不依赖 ``build`` 包。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    entrypoint = "build_wheel" if kind == "wheel" else "build_sdist"
    pattern = "finhub-*.whl" if kind == "wheel" else "finhub-*.tar.gz"
    code = (
        "from setuptools import build_meta;"
        f"print(build_meta.{entrypoint}({str(out_dir)!r}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=project,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, (
        f"{kind} 构建失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    artifacts = sorted(out_dir.glob(pattern))
    assert artifacts, (
        f"未生成 {kind}:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    return artifacts[-1]


@pytest.fixture(scope="module")
def build_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("project-build") / "project"
    _stage_project(project)
    return project


@pytest.fixture(scope="module")
def built_artifacts(
    build_root: Path, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Path, Path]:
    dist = tmp_path_factory.mktemp("dist")
    wheel = _build(build_root, dist / "wheel", "wheel")
    sdist = _build(build_root, dist / "sdist", "sdist")
    return wheel, sdist


@pytest.fixture(scope="module")
def installed_site(
    built_artifacts: tuple[Path, Path], tmp_path_factory: pytest.TempPathFactory
) -> Path:
    wheel, _sdist = built_artifacts
    site_packages = tmp_path_factory.mktemp("site-packages")
    env = {
        **os.environ,
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_CACHE_DIR": "1",
    }
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--no-deps",
            "--no-index",
            "--target",
            str(site_packages),
            str(wheel),
        ],
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, (
        f"pip --target 安装失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    )
    assert (site_packages / SCHEMA_ENTRY).is_file()

    # 防止 CI 的 `pip install -e .` 把仓库源码插到前面，导致测试假绿。
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            "import pathlib, finhub; print(pathlib.Path(finhub.__file__).resolve().parent)",
        ],
        env={**env, "PYTHONPATH": str(site_packages)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert probe.returncode == 0, probe.stderr
    assert Path(probe.stdout.strip()) == (site_packages / "finhub").resolve()
    return site_packages


def _installed_env(installed_site: Path, home: Path, db_path: Path) -> dict[str, str]:
    return {
        **os.environ,
        "PYTHONPATH": str(installed_site),
        "PYTHONNOUSERSITE": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        "FINHUB_HOME": str(home),
        "FINHUB_DATA_DIR": str(home / "data"),
        "FINHUB_DB": str(db_path),
        "FINHUB_HOST": "127.0.0.1",
        "FINHUB_WEB_ROOT": str(home / "web"),
    }


def _run(
    args: list[str], env: dict[str, str], cwd: Path, timeout: int = 120
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args, env=env, cwd=cwd, capture_output=True, text=True, timeout=timeout
    )


def _init_db(installed_site: Path, home: Path) -> Path:
    db_path = home / "finhub.db"
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "initdb"],
        _installed_env(installed_site, home, db_path),
        home.parent,
    )
    assert proc.returncode == 0, f"initdb 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    return db_path


def _assert_schema_sql(sql: str) -> None:
    for table in KEY_TABLES:
        assert re.search(
            rf"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+{re.escape(table)}\b",
            sql,
            re.IGNORECASE,
        ), f"schema.sql 缺少核心表 {table}"


def _table_counts(db_path: Path, tables: tuple[str, ...]) -> dict[str, int]:
    with sqlite3.connect(db_path) as conn:
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in tables
        }


def test_wheel_contains_complete_schema(built_artifacts: tuple[Path, Path]) -> None:
    wheel, _sdist = built_artifacts
    with zipfile.ZipFile(wheel) as archive:
        assert SCHEMA_ENTRY in archive.namelist()
        sql = archive.read(SCHEMA_ENTRY).decode("utf-8")
    _assert_schema_sql(sql)


def test_sdist_contains_complete_schema(built_artifacts: tuple[Path, Path]) -> None:
    _wheel, sdist = built_artifacts
    with tarfile.open(sdist, "r:gz") as archive:
        members = [
            member
            for member in archive.getmembers()
            if member.isfile() and member.name.endswith(SCHEMA_ENTRY)
        ]
        assert members, f"sdist 缺少 {SCHEMA_ENTRY}: {archive.getnames()[:20]}"
        handle = archive.extractfile(members[0])
        assert handle is not None
        sql = handle.read().decode("utf-8")
    _assert_schema_sql(sql)


def test_sdist_rebuilds_wheel_with_schema(
    built_artifacts: tuple[Path, Path], tmp_path: Path
) -> None:
    """真实发布常从 sdist 重建 wheel；确认这条链路也不会丢 schema.sql。"""
    _wheel, sdist = built_artifacts
    unpacked = tmp_path / "unpacked"
    with tarfile.open(sdist, "r:gz") as archive:
        archive.extractall(unpacked)
    projects = [path for path in unpacked.iterdir() if path.is_dir()]
    assert len(projects) == 1, f"sdist 顶层目录异常: {projects}"
    rebuilt = _build(projects[0], tmp_path / "rebuilt", "wheel")
    with zipfile.ZipFile(rebuilt) as archive:
        assert SCHEMA_ENTRY in archive.namelist()
        sql = archive.read(SCHEMA_ENTRY).decode("utf-8")
    _assert_schema_sql(sql)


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
    assert set(KEY_TABLES).issubset(tables)
    assert version is not None


def test_initdb_is_idempotent(installed_site: Path, tmp_path: Path) -> None:
    home = tmp_path / "home"
    db_path = _init_db(installed_site, home)
    env = _installed_env(installed_site, home, db_path)

    second = _run([sys.executable, "-m", "finhub.cli", "initdb"], env, tmp_path)
    assert second.returncode == 0, (
        f"二次 initdb 失败:\nstdout={second.stdout}\nstderr={second.stderr}"
    )
    with sqlite3.connect(db_path) as conn:
        count, version = conn.execute(
            "SELECT COUNT(*), MAX(version) FROM schema_version"
        ).fetchone()
    assert count == 1
    assert version is not None


def test_installed_package_weekly_notify_dry_run(
    installed_site: Path, tmp_path: Path
) -> None:
    home = tmp_path / "home"
    db_path = _init_db(installed_site, home)
    watched = ("job_run", "screen_run", "audit_log", "schema_version")
    before = _table_counts(db_path, watched)

    proc = _run(
        [sys.executable, "-m", "finhub.cli", "weekly-notify", "--dry-run"],
        _installed_env(installed_site, home, db_path),
        tmp_path,
    )
    assert proc.returncode == 0, f"weekly-notify 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "finhub 每周网格" in proc.stdout
    assert "数据源状态" in proc.stdout

    # dry-run 只预览，不得写入任务/筛选/审计表，也不得重复写 schema_version。
    assert _table_counts(db_path, watched) == before


def test_missing_schema_fails_initdb(installed_site: Path, tmp_path: Path) -> None:
    isolated = tmp_path / "site-packages"
    shutil.copytree(installed_site, isolated)
    (isolated / SCHEMA_ENTRY).unlink()

    home = tmp_path / "home"
    db_path = home / "finhub.db"
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "initdb"],
        _installed_env(isolated, home, db_path),
        tmp_path,
    )
    assert proc.returncode != 0
    assert "FileNotFoundError" in proc.stderr or "schema.sql" in proc.stderr
    assert not db_path.exists()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _health(port: int) -> dict:
    url = f"http://127.0.0.1:{port}/api/v1/health"
    with urllib.request.urlopen(url, timeout=1.0) as response:
        assert response.status == 200
        return json.loads(response.read().decode("utf-8"))


def test_installed_package_serve_starts_real_uvicorn(
    installed_site: Path, tmp_path: Path
) -> None:
    """启动真实的 ``finhub.cli serve`` 子进程，而不是 TestClient 近似 lifespan。"""
    home = tmp_path / "home"
    db_path = home / "finhub.db"
    port = _free_port()
    env = {
        **_installed_env(installed_site, home, db_path),
        "FINHUB_PORT": str(port),
    }
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "finhub.cli",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=tmp_path,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    output = ""
    try:
        deadline = time.monotonic() + 30
        payload: dict | None = None
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            try:
                payload = _health(port)
                break
            except (OSError, ValueError, AssertionError) as exc:
                last_error = exc
            time.sleep(0.1)
        else:
            last_error = TimeoutError("serve 在 30 秒内未通过 /api/v1/health")

        if proc.poll() is not None:
            output = proc.communicate(timeout=10)[0]
            pytest.fail(f"serve 提前退出（code={proc.returncode}）:\n{output}")
        if payload is None:
            pytest.fail(f"serve 健康检查失败: {last_error}\n{output}")

        assert payload["ok"] is True
        assert payload["data"]["db"] is True
        assert db_path.is_file()
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            tail = proc.communicate(timeout=10)[0]
        except subprocess.TimeoutExpired:
            proc.kill()
            tail = proc.communicate(timeout=10)[0]
        if not output:
            output = tail or ""
