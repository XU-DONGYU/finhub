"""打包回归测试（Issue #18）：非可编辑安装必须带上 db/schema.sql。

覆盖真实安装与失败路径：
1. wheel / sdist 内均包含 ``finhub/db/schema.sql``，与源码逐字节一致且表清单完整；
2. 用 ``pip install --no-deps --target`` 安装 wheel 到隔离 site-packages，
   不依赖仓库 ``src/`` 或可编辑安装；
3. 隔离安装后执行 ``initdb``、``weekly-notify --dry-run``，并启动真实
   ``python -m finhub.cli serve`` 子进程，通过 ``/api/v1/health`` 探测；
4. 删除安装目录的 ``schema.sql`` 后，``initdb`` / ``weekly-notify`` / ``serve``
   都必须以 ``FileNotFoundError`` 非零退出且不生成空库。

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
import textwrap
import time
import urllib.request
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ENTRY = "finhub/db/schema.sql"
SOURCE_SCHEMA_PATH = ROOT / "src" / SCHEMA_ENTRY
SOURCE_SCHEMA_TEXT = SOURCE_SCHEMA_PATH.read_text(encoding="utf-8")
BUILD_FILES = ("pyproject.toml", "MANIFEST.in", "setup.cfg", "setup.py")
BUILD_GLOBS = ("README*", "LICENSE*", "COPYING*", "CHANGELOG*")
# PRD §2.1/§2.2/§2.4 依赖的核心表；schema 被截断或替换时必须在这里失败。
KEY_TABLES = (
    "schema_version",
    "instrument",
    "bar_daily",
    "metric",
    "cb_profile",
    "screen_run",
    "screen_result",
    "screen_state",
    "etf_share",
    "etf_nav",
    "index_weight",
    "overlap_pair",
    "overlap_matrix",
    "dragon_tiger_day",
    "dragon_tiger_stock",
    "job_run",
    "job_lock",
    "source_status",
    "audit_log",
    "csrf_token",
)

_TABLE_RE = re.compile(
    r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+([A-Za-z_][A-Za-z0-9_]*)",
    re.IGNORECASE,
)
SOURCE_TABLES = tuple(_TABLE_RE.findall(SOURCE_SCHEMA_TEXT))
assert len(SOURCE_TABLES) >= len(KEY_TABLES)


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
    pytest.importorskip("setuptools", reason="dev extra 应安装 setuptools>=68")
    pytest.importorskip("wheel", reason="dev extra 应安装 wheel>=0.42")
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
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload.get("ok") is True, f"initdb 输出缺少 ok=true: {proc.stdout}"
    assert Path(payload.get("db", "")) == db_path
    return db_path


def _assert_schema_sql(sql: str) -> None:
    """构建产物中的 DDL 必须与源码逐字节一致，且核心表齐全。"""
    assert sql.rstrip("\n") == SOURCE_SCHEMA_TEXT.rstrip("\n"), (
        "构建产物中的 schema.sql 与 src/finhub/db/schema.sql 不一致"
    )
    packaged_tables = tuple(_TABLE_RE.findall(sql))
    assert packaged_tables == SOURCE_TABLES, (
        f"schema.sql 表清单不完整: packaged={packaged_tables}, source={SOURCE_TABLES}"
    )
    for table in KEY_TABLES:
        assert re.search(
            rf"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS\s+{re.escape(table)}\b",
            sql,
            re.IGNORECASE,
        ), f"schema.sql 缺少核心表 {table}"


def _all_business_tables(db_path: Path) -> tuple[str, ...]:
    """动态枚举 schema 中全部业务表，避免 dry-run 只盯四张表造成假绿。"""
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    return tuple(str(row[0]) for row in rows)


def _table_counts(
    db_path: Path, tables: tuple[str, ...] | None = None
) -> dict[str, int]:
    names = tables if tables is not None else _all_business_tables(db_path)
    with sqlite3.connect(db_path) as conn:
        return {
            table: int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in names
        }


def _table_rows(db_path: Path) -> dict[str, list[str]]:
    """全表内容快照（含已有行的更新），用于证明 dry-run 没有任何写入。"""
    with sqlite3.connect(db_path) as conn:
        return {
            table: sorted(
                repr(tuple(row)) for row in conn.execute(f"SELECT * FROM {table}")
            )
            for table in _all_business_tables(db_path)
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
    installed_schema = (installed_site / SCHEMA_ENTRY).read_text(encoding="utf-8")
    _assert_schema_sql(installed_schema)
    with sqlite3.connect(db_path) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%'"
            )
        }
        version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    assert set(KEY_TABLES).issubset(tables)
    assert tables == set(SOURCE_TABLES)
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
    watched = _all_business_tables(db_path)
    assert set(watched) == set(SOURCE_TABLES)
    assert {"instrument", "bar_daily", "metric", "etf_share", "overlap_pair"} <= set(watched)

    # 预置一行正常数据，确保快照能发现对已有行的 UPDATE，而不只是 INSERT。
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO source_status(source_id, name, kind, stale, error) "
            "VALUES('seed-source', 'Seed Source', 'test', 0, NULL)"
        )
        conn.commit()
    before_counts = _table_counts(db_path, watched)
    before_rows = _table_rows(db_path)

    proc = _run(
        [sys.executable, "-m", "finhub.cli", "weekly-notify", "--dry-run"],
        _installed_env(installed_site, home, db_path),
        tmp_path,
    )
    assert proc.returncode == 0, f"weekly-notify 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    assert "finhub 每周网格" in proc.stdout
    assert "数据源状态" in proc.stdout

    # dry-run 只预览：全部业务表的行数、已有行内容都不得变化。
    assert _table_counts(db_path, watched) == before_counts
    assert _table_rows(db_path) == before_rows


def _missing_schema_site(installed_site: Path, tmp_path: Path) -> Path:
    isolated = tmp_path / "site-packages"
    shutil.copytree(installed_site, isolated)
    (isolated / SCHEMA_ENTRY).unlink()
    return isolated


def _assert_missing_schema_failure(proc: subprocess.CompletedProcess[str], db_path: Path) -> None:
    assert proc.returncode != 0
    assert "FileNotFoundError" in proc.stderr
    assert "schema.sql" in proc.stderr
    assert not db_path.exists()


def test_missing_schema_fails_initdb(installed_site: Path, tmp_path: Path) -> None:
    isolated = _missing_schema_site(installed_site, tmp_path)
    home = tmp_path / "home"
    db_path = home / "finhub.db"
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "initdb"],
        _installed_env(isolated, home, db_path),
        tmp_path,
    )
    _assert_missing_schema_failure(proc, db_path)


def test_missing_schema_fails_weekly_notify(installed_site: Path, tmp_path: Path) -> None:
    """Issue #18 的 weekly-notify 入口同样必须在 schema 缺失时明确失败。"""
    isolated = _missing_schema_site(installed_site, tmp_path)
    home = tmp_path / "home"
    db_path = home / "finhub.db"
    proc = _run(
        [sys.executable, "-m", "finhub.cli", "weekly-notify", "--dry-run"],
        _installed_env(isolated, home, db_path),
        tmp_path,
    )
    _assert_missing_schema_failure(proc, db_path)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_missing_schema_fails_serve(installed_site: Path, tmp_path: Path) -> None:
    """serve 在进入 uvicorn 前就会初始化 DB，schema 缺失时必须非零退出。"""
    isolated = _missing_schema_site(installed_site, tmp_path)
    home = tmp_path / "home"
    db_path = home / "finhub.db"
    proc = _run(
        [
            sys.executable,
            "-m",
            "finhub.cli",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(_free_port()),
        ],
        _installed_env(isolated, home, db_path),
        tmp_path,
        timeout=60,
    )
    _assert_missing_schema_failure(proc, db_path)


def _get_json(port: int, path: str) -> dict:
    url = f"http://127.0.0.1:{port}{path}"
    with urllib.request.urlopen(url, timeout=1.0) as response:
        assert response.status == 200
        return json.loads(response.read().decode("utf-8"))


def _wait_health(port: int, proc: subprocess.Popen[str], timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"serve 提前退出，code={proc.returncode}")
        try:
            return _get_json(port, "/api/v1/health")
        except (OSError, ValueError, AssertionError) as exc:
            last_error = exc
        time.sleep(0.1)
    raise TimeoutError(f"serve 在 {timeout:.0f} 秒内未通过 /api/v1/health: {last_error}")


_SEED_SCREEN_RUNS = textwrap.dedent(
    """
    import json

    from finhub.api.deps import get_db, get_repos

    get_db()
    repos = get_repos()

    def add(code, name, score, trigger):
        iid = repos.instrument.upsert("stock", code, name)
        run_id = repos.screen.start_run(trigger)
        repos.screen.save_results(run_id, "stock", [{
            "instrument_id": iid,
            "passed": True,
            "score": score,
            "grade": "A",
            "fail_reasons": [],
            "reasons": ["seed"],
            "flags": [],
            "checks": [],
            "plan": {"lower": 9.0, "upper": 13.0, "step_pct": 0.02},
            "score_detail": {"total": score / 100.0},
        }])
        repos.screen.finish_run(
            run_id, "success", stats={"stock": {"passed": 1}}, data_as_of="2026-01-02"
        )
        return run_id

    active_run = add("600001", "Active", 88.0, "seed-active")
    draft_run = add("600002", "Draft", 66.0, "seed-draft")
    repos.screen.activate(active_run, ["stock"], "2026-01-02")
    print(json.dumps({"active_run": active_run, "draft_run": draft_run}))
    """
)


def _seed_screen_runs(
    installed_site: Path, home: Path, db_path: Path, cwd: Path
) -> dict[str, int]:
    proc = _run(
        [sys.executable, "-c", _SEED_SCREEN_RUNS],
        _installed_env(installed_site, home, db_path),
        cwd,
    )
    assert proc.returncode == 0, f"预置筛选 run 失败:\nstdout={proc.stdout}\nstderr={proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _serve_once(
    installed_site: Path, home: Path, db_path: Path, cwd: Path
) -> dict:
    """启动一次真实 serve；返回健康检查、空库读路径、active run 读路径与日志。"""
    port = _free_port()
    env = {**_installed_env(installed_site, home, db_path), "FINHUB_PORT": str(port)}
    log_path = cwd / f"serve-{port}.log"
    log_file = log_path.open("w", encoding="utf-8")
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
        cwd=cwd,
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    outcome: dict = {
        "health": None,
        "empty": None,
        "seed": None,
        "active": None,
        "error": None,
    }
    try:
        outcome["health"] = _wait_health(port, proc)
        outcome["empty"] = _get_json(
            port, "/api/v1/screener/items?asset=stock&page_size=10"
        )
        outcome["seed"] = _seed_screen_runs(installed_site, home, db_path, cwd)
        outcome["active"] = _get_json(
            port, "/api/v1/screener/items?asset=stock&page_size=10"
        )
    except Exception as exc:  # noqa: BLE001 - 失败信息带子进程日志返回给断言
        outcome["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
        log_file.close()
    outcome["returncode"] = proc.returncode
    outcome["db_exists"] = db_path.is_file()
    outcome["output"] = (
        log_path.read_text(encoding="utf-8", errors="replace")
        if log_path.exists()
        else ""
    )
    return outcome


def test_installed_package_serve_starts_real_uvicorn(
    installed_site: Path, tmp_path: Path
) -> None:
    """启动真实 ``finhub.cli serve``，并验证空库与 active run 两条读路径。"""
    failures: list[dict] = []
    outcome: dict | None = None
    for attempt in range(3):
        home = tmp_path / f"home-{attempt}"
        db_path = home / "finhub.db"
        outcome = _serve_once(installed_site, home, db_path, tmp_path)
        if outcome["error"] is None:
            break
        failures.append(outcome)
        busy = (
            "address already in use" in outcome["output"].lower()
            or "errno 98" in outcome["output"].lower()
        )
        if busy:
            continue
        pytest.fail(
            f"serve 启动/健康检查失败: {outcome['error']}\n{outcome['output']}"
        )
    else:
        logs = "\n\n".join(
            f"attempt {i}: {item['error']}\n{item['output']}" for i, item in enumerate(failures)
        )
        pytest.fail(f"serve 连续 3 次启动失败（含端口被抢占）:\n{logs}")

    assert outcome is not None
    assert outcome["error"] is None, f"{outcome['error']}\n{outcome['output']}"
    assert outcome["health"]["ok"] is True
    assert outcome["health"]["data"]["db"] is True
    assert outcome["db_exists"] is True

    empty = outcome["empty"]["data"]
    assert empty["total"] == 0
    assert empty["items"] == []

    seed = outcome["seed"]
    active = outcome["active"]["data"]
    assert active["total"] == 1
    assert active["run_id"] == seed["active_run"]
    assert [item["code"] for item in active["items"]] == ["600001"]
    assert all(item["code"] != "600002" for item in active["items"])
