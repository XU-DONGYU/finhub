"""离线测试 scripts/collect_telemetry.py 的只读遥测与基准采样能力。"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "collect_telemetry.py"


def _run_collector(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


def test_collect_telemetry_offline_no_db_returns_clean_json(tmp_path: Path) -> None:
    empty_data = tmp_path / "empty_data"
    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(empty_data),
        "--skip-bench",
        "--json",
    )
    assert proc.returncode == 0, proc.stderr
    assert not empty_data.exists(), "只读采样器不得自动创建空目录或空库"
    payload = json.loads(proc.stdout)
    assert payload["runtime_db"]["finhub_db"]["status"] == "offline_no_db"
    assert payload["runtime_db"]["intraday_cache"]["status"] == "offline_no_db"
    assert payload["codebase"]["backtest5m_isolated"] is True
    assert payload["engine_benchmark"]["status"] == "skipped"
    assert payload["north_star"]["status"] == "ok"


def test_collect_telemetry_reads_sqlite_health_and_jobs(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)

    f_conn = sqlite3.connect(str(data_dir / "finhub.db"))
    f_conn.executescript(
        """
        CREATE TABLE instrument (id INTEGER PRIMARY KEY, code TEXT);
        CREATE TABLE bar_daily (id INTEGER PRIMARY KEY, code TEXT);
        CREATE TABLE screen_run (id INTEGER PRIMARY KEY, status TEXT);
        CREATE TABLE job_run (id INTEGER PRIMARY KEY, status TEXT);
        CREATE TABLE source_status (name TEXT PRIMARY KEY, ok INTEGER, last_error TEXT);
        INSERT INTO instrument VALUES (1, '600000'), (2, '510300');
        INSERT INTO bar_daily VALUES (1, '600000');
        INSERT INTO screen_run VALUES (1, 'success');
        INSERT INTO job_run VALUES (1, 'success'), (2, 'failed'), (3, 'success');
        INSERT INTO source_status VALUES ('tencent', 1, ''), ('fuyao', 0, 'HTTP 502 timeout');
        """
    )
    f_conn.commit()
    f_conn.close()

    i_conn = sqlite3.connect(str(data_dir / "intraday.sqlite3"))
    i_conn.executescript(
        """
        CREATE TABLE bars (code TEXT, frequency TEXT, adjustflag TEXT, timestamp TEXT);
        INSERT INTO bars VALUES
          ('sh.600000', '5', '2', '2026-12-01 09:35:00'),
          ('sh.600000', '5', '2', '2026-12-01 09:40:00'),
          ('sh.510300', '5', '2', '2026-12-01 09:35:00'),
          ('sh.600000', 'd', '2', '2026-12-01');
        """
    )
    i_conn.commit()
    i_conn.close()

    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(data_dir),
        "--skip-bench",
        "--json",
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    fdb = payload["runtime_db"]["finhub_db"]
    assert fdb["status"] == "ok"
    assert fdb["counts"]["instrument"] == 2
    assert fdb["recent_jobs"] == {"recent_total": 3, "failed": 1, "success": 2}
    assert len(fdb["unhealthy_sources"]) == 1
    assert fdb["unhealthy_sources"][0]["name"] == "fuyao"

    icache = payload["runtime_db"]["intraday_cache"]
    assert icache["status"] == "ok"
    assert icache["distinct_5m_codes"] == 2
    assert icache["total_bars"] == 4


def test_collect_telemetry_benchmark_and_markdown_output(tmp_path: Path) -> None:
    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(tmp_path / "none"),
    )
    assert proc.returncode == 0, proc.stderr
    out = proc.stdout
    assert "## Runtime Telemetry & Codebase Snapshot" in out
    assert "### 2. Offline 5m Engine Micro-Benchmark" in out
    assert "est. 14-fold TPE:" in out
    assert "Python peak tracemalloc:" in out
