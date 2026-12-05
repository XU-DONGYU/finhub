"""离线测试 scripts/collect_telemetry.py 的只读遥测与基准采样能力。"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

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


def _load_collector():
    spec = importlib.util.spec_from_file_location("collect_telemetry_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_finhub_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    conn.executescript(
        """
        CREATE TABLE instrument (id INTEGER PRIMARY KEY, code TEXT);
        CREATE TABLE job_run (id INTEGER PRIMARY KEY, status TEXT);
        INSERT INTO instrument VALUES (1, '600000');
        INSERT INTO job_run VALUES (1, 'success'), (2, 'failed');
        """
    )
    conn.commit()
    conn.close()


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
    assert not (empty_data / "finhub.db").exists()
    assert not (empty_data / "intraday.sqlite3").exists()
    payload = json.loads(proc.stdout)
    assert payload["runtime_db"]["finhub_db"]["status"] == "offline_no_db"
    assert payload["runtime_db"]["intraday_cache"]["status"] == "offline_no_db"
    assert payload["codebase"]["backtest5m_isolated"] is True
    assert payload["engine_benchmark"]["status"] == "skipped"
    assert payload["north_star"]["status"] == "ok"
    assert payload["strategic_shift"] == {"status": "not_requested"}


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


def test_collect_telemetry_never_mutates_existing_sqlite_files(tmp_path: Path) -> None:
    """只读契约：采样前后数据库字节与 mtime 不变，且不产生 WAL/SHM 附属文件。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    finhub_db = data_dir / "finhub.db"
    _make_finhub_db(finhub_db)

    intraday = data_dir / "intraday.sqlite3"
    conn = sqlite3.connect(str(intraday))
    conn.execute(
        "CREATE TABLE bars (code TEXT, frequency TEXT, adjustflag TEXT, timestamp TEXT)"
    )
    conn.execute("INSERT INTO bars VALUES ('sh.600000', '5', '2', '2026-12-01 09:35:00')")
    conn.commit()
    conn.close()

    before = {
        path: (path.stat().st_mtime_ns, _sha256(path))
        for path in (finhub_db, intraday)
    }

    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(data_dir),
        "--skip-bench",
        "--json",
    )
    assert proc.returncode == 0, proc.stderr

    after = {
        path: (path.stat().st_mtime_ns, _sha256(path))
        for path in (finhub_db, intraday)
    }
    assert after == before, "只读遥测不得改动运行库内容或时间戳"
    assert not (data_dir / "finhub.db-wal").exists()
    assert not (data_dir / "finhub.db-shm").exists()
    assert not (data_dir / "intraday.sqlite3-wal").exists()
    assert not (data_dir / "intraday.sqlite3-shm").exists()


def test_open_ro_connection_rejects_writes(tmp_path: Path) -> None:
    """直接证明 ``_open_ro`` 使用 SQLite 只读 URI，写入必须报错。"""
    db_path = tmp_path / "finhub.db"
    _make_finhub_db(db_path)

    collector = _load_collector()
    conn = collector._open_ro(db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM instrument").fetchone()[0] == 1
        with pytest.raises(sqlite3.OperationalError, match="readonly|read-only"):
            conn.execute("INSERT INTO instrument (code) VALUES ('510300')")
    finally:
        conn.close()


def test_collect_telemetry_wal_mode_db_does_not_create_sidecars(tmp_path: Path) -> None:
    """WAL 模式库正常关闭后无 ``-wal``/``-shm``，采样不得把它们重新创建出来。"""
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db_path = data_dir / "finhub.db"

    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        """
        CREATE TABLE instrument (id INTEGER PRIMARY KEY, code TEXT);
        INSERT INTO instrument VALUES (1, '600000');
        """
    )
    conn.commit()
    conn.close()

    wal = Path(f"{db_path}-wal")
    shm = Path(f"{db_path}-shm")
    assert not wal.exists() and not shm.exists(), "前置条件：WAL 库关闭后不应残留附属文件"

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
    assert payload["runtime_db"]["finhub_db"]["status"] == "ok"
    assert payload["runtime_db"]["finhub_db"]["counts"]["instrument"] == 1
    assert not wal.exists(), "只读遥测不得为 WAL 库重新创建 -wal"
    assert not shm.exists(), "只读遥测不得为 WAL 库重新创建 -shm"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("import finhub.backtest5m.engine\n", True),
        ("from . import helpers\n", True),
        ("from finhub.backtest5m import engine\n", True),
        ("import finhub.core\n", False),
        ("from finhub.services import grid\n", False),
        ("from finhub.sources.http import HttpSource\n", False),
        ("from finhub import core\n", False),
        ("from ..core import rules\n", False),
        ("from .. import core\n", False),
        ("from ... import services as svc\n", False),
    ],
)
def test_backtest5m_isolation_detector_catches_all_forbidden_forms(
    tmp_path: Path, source: str, expected: bool
) -> None:
    pkg_dir = tmp_path / "backtest5m"
    pkg_dir.mkdir()
    (pkg_dir / "__init__.py").write_text("", encoding="utf-8")
    (pkg_dir / "mod.py").write_text(source, encoding="utf-8")

    collector = _load_collector()
    assert collector._check_backtest5m_isolation(pkg_dir) is expected


def test_backtest5m_isolation_detector_ignores_syntax_errors(tmp_path: Path) -> None:
    pkg_dir = tmp_path / "backtest5m"
    pkg_dir.mkdir()
    (pkg_dir / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    collector = _load_collector()
    assert collector._check_backtest5m_isolation(pkg_dir) is True


def test_collect_telemetry_corrupt_db_is_reported_not_raised(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "finhub.db").write_bytes(b"not a sqlite database")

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
    assert payload["runtime_db"]["finhub_db"]["status"] == "error"


def test_collect_telemetry_intraday_without_bars_table(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    conn = sqlite3.connect(str(data_dir / "intraday.sqlite3"))
    conn.execute("CREATE TABLE unrelated (id INTEGER)")
    conn.commit()
    conn.close()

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
    assert payload["runtime_db"]["intraday_cache"]["status"] == "missing_bars_table"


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


@pytest.mark.parametrize(
    ("sleeps", "completed", "remaining", "open_work", "blockers", "eligible", "reason"),
    [
        (2, 0, 3, 3, 0, True, None),
        (3, 2, 0, 0, 0, True, None),
        (1, 2, 0, 0, 0, False, "sleep-streak<2"),
        (2, 0, 3, 2, 0, False, "stage-b-not-saturated"),
        (2, 2, 0, 0, 1, False, "high-blockers-open"),
    ],
)
def test_strategic_shift_gate_requires_all_three_conditions(
    sleeps: int,
    completed: int,
    remaining: int,
    open_work: int,
    blockers: int,
    eligible: bool,
    reason: str | None,
) -> None:
    collector = _load_collector()
    decision = collector.evaluate_strategic_shift(
        consecutive_sleeps=sleeps,
        stage_b_completed=completed,
        stage_b_remaining=remaining,
        stage_b_open_work=open_work,
        high_blockers=blockers,
    )
    assert decision["eligible"] is eligible
    if reason is None:
        assert decision["reasons"] == []
    else:
        assert reason in decision["reasons"]


@pytest.mark.parametrize(
    "field",
    [
        "consecutive_sleeps",
        "stage_b_completed",
        "stage_b_remaining",
        "stage_b_open_work",
        "high_blockers",
    ],
)
def test_strategic_shift_gate_rejects_every_negative_counter(field: str) -> None:
    """QA 阻塞项：五个运行态计数任一为负都必须显式拒绝，不能被比较逻辑吞掉。"""
    collector = _load_collector()
    kwargs = {
        "consecutive_sleeps": 2,
        "stage_b_completed": 0,
        "stage_b_remaining": 0,
        "stage_b_open_work": 0,
        "high_blockers": 0,
    }
    kwargs[field] = -1
    with pytest.raises(ValueError, match=field):
        collector.evaluate_strategic_shift(**kwargs)


def test_collector_cli_surfaces_negative_counter_without_bypassing_gate(tmp_path: Path) -> None:
    """负数必须让 CLI 非零退出，禁止“异常被忽略后继续输出合格报告”。"""
    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(tmp_path / "none"),
        "--skip-bench",
        "--sleep-streak",
        "-1",
    )
    assert proc.returncode != 0
    assert "不得为负" in proc.stderr


def test_collector_markdown_exposes_strategic_shift_decision(tmp_path: Path) -> None:
    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(tmp_path / "none"),
        "--skip-bench",
        "--sleep-streak",
        "2",
        "--stage-b-open-work",
        "999",
        "--high-blockers",
        "0",
    )
    assert proc.returncode == 0, proc.stderr
    assert "### 5. Strategic Shift Gate" in proc.stdout
    assert "Eligible: `True`" in proc.stdout


def test_collector_json_reports_strategic_shift_not_requested_by_default(tmp_path: Path) -> None:
    proc = _run_collector(
        "--repo-root",
        str(ROOT),
        "--data-dir",
        str(tmp_path / "none"),
        "--skip-bench",
        "--json",
    )
    payload = json.loads(proc.stdout)
    assert payload["strategic_shift"]["status"] == "not_requested"
    assert payload["host"] == {"status": "not_requested"}


def test_collect_telemetry_reads_real_production_schema_and_freshness_lag(tmp_path: Path) -> None:
    """对齐真实 schema.sql 中的 source_status 列，验证滞后天数的精准判定。"""
    collector = _load_collector()
    schema_sql = (ROOT / "src" / "finhub" / "db" / "schema.sql").read_text(encoding="utf-8")
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)

    conn = sqlite3.connect(str(data_dir / "finhub.db"))
    conn.executescript(schema_sql)
    conn.execute(
        "INSERT INTO screen_run(started_at, finished_at, status, trigger, data_as_of) "
        "VALUES ('2026-12-04T10:00:00', '2026-12-04T10:05:00', 'success', 'cron', '2026-12-04')"
    )
    conn.execute(
        "INSERT INTO job_run(job, status, trigger, started_at, finished_at) "
        "VALUES ('all', 'success', 'cron', '2026-12-04T10:00:00', '2026-12-04T10:05:00')"
    )
    conn.executemany(
        "INSERT INTO source_status(source_id, name, kind, data_date, last_ok_at, last_attempt_at, stale, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("tencent:bars:stock", "腾讯日K stock", "market", "2026-12-04", "2026-12-04T19:00:00", "2026-12-04T19:00:00", 0, None),
            ("sse_share", "上海证券交易所 ETF 份额", "official", "2026-11-24", "2026-11-25T20:11:10", "2026-11-25T20:11:10", 0, None),
            ("csi_weight", "中证指数月末权重", "official", "2026-10-30", "2026-11-25T20:11:10", "2026-11-25T20:11:10", 0, None),
            ("legacy:screener", "旧筛选器日K", "legacy", "2026-11-20", "2026-11-27T16:53:44", "2026-11-27T16:53:44", 0, None),
            ("fuyao:dragon", "扶摇龙虎榜", "official", "2026-12-05", "2026-12-05T18:30:00", "2026-12-05T18:30:00", 1, "HTTP 502 Bad Gateway"),
        ],
    )
    conn.commit()
    conn.close()

    report = collector.collect_all(
        ROOT,
        data_dir=data_dir,
        skip_bench=True,
        as_of_date=date(2026, 12, 6),
    )
    fdb = report["runtime_db"]["finhub_db"]
    assert fdb["status"] == "ok", fdb
    assert fdb["latest_screen_run"] == {
        "status": "success",
        "finished_at": "2026-12-04T10:05:00",
        "data_as_of": "2026-12-04",
    }
    assert len(fdb["unhealthy_sources"]) == 1
    assert fdb["unhealthy_sources"][0]["source_id"] == "fuyao:dragon"

    # tencent (2d <= 5d)、csi_weight (37d <= 40d)、legacy (忽略) 均不应误报；仅 sse_share (12d > 5d) 命中滞后告警
    stale_ids = [item["source_id"] for item in fdb["stale_sources"]]
    assert stale_ids == ["sse_share"]
    assert fdb["stale_sources"][0]["lag_days"] == 12
    assert fdb["stale_sources"][0]["threshold_days"] == 5


def test_host_telemetry_parsers_meminfo_systemd_journal_nginx() -> None:
    """主机/systemd/日志指纹/Nginx 纯解析器离线回归（确保零 IP/密钥泄漏与准确聚合）。"""
    collector = _load_collector()

    mem = collector._parse_meminfo(
        "MemTotal:        1638400 kB\n"
        "MemFree:           78848 kB\n"
        "MemAvailable:     621568 kB\n"
        "SwapTotal:       4194304 kB\n"
        "SwapFree:        3040870 kB\n"
    )
    assert mem["mem_total_mb"] == 1600.0
    assert mem["mem_available_mb"] == 607.0
    assert mem["mem_used_pct"] == 62.1
    assert mem["swap_total_mb"] == 4096.0
    assert mem["swap_used_mb"] == 1126.4

    svc = collector._parse_systemctl_show(
        "ActiveState=active\n"
        "SubState=running\n"
        "Result=success\n"
        "ExecMainStatus=0\n"
        "MemoryCurrent=284913664\n"
        "MemoryPeak=329609216\n"
        "NRestarts=0\n"
        "ExecMainExitTimestamp=Sat 2026-12-05 22:10:17 CST\n"
    )
    assert svc["active_state"] == "active"
    assert svc["exit_status"] == 0
    assert svc["memory_current_mb"] == 271.7
    assert svc["memory_peak_mb"] == 314.3
    assert svc["n_restarts"] == 0

    alerts = collector._aggregate_journal_fingerprints(
        [
            "Dec 05 22:10:31 host python[920439]: 2026-12-05T22:10:31+0800 WARNING matplotlib.font_manager findfont: Font family 'Arial' not found.",
            "Dec 05 22:10:32 host python[920440]: 2026-12-05T22:10:32+0800 WARNING matplotlib.font_manager findfont: Font family 'Arial' not found.",
            "Dec 05 16:53:56 host python[853909]: AttributeError: module 'finhub.services.sync' has no attribute 'sync_legacy_bars'",
            "Dec 05 22:10:32 host python[920439]: Trial 0 finished with value: 1.34",
        ],
        top_n=5,
    )
    assert len(alerts) == 2
    assert alerts[0]["count"] == 2
    assert "matplotlib.font_manager" in alerts[0]["fingerprint"]
    assert alerts[1]["count"] == 1
    assert "sync_legacy_bars" in alerts[1]["fingerprint"]

    nginx = collector._parse_nginx_hub_statuses(
        [
            '203.0.113.10 - - [06/Dec/2026:01:00:01 +0800] "GET /hub/api/v1/health HTTP/1.1" 200 123 "-" "UA"',
            '203.0.113.10 - - [06/Dec/2026:01:00:02 +0800] "POST /hub/api/v1/backtest5m/plateau HTTP/1.1" 409 88 "-" "UA"',
            '203.0.113.10 - - [06/Dec/2026:01:00:03 +0800] "POST /hub/api/v1/backtest5m/run HTTP/1.1" 429 44 "-" "UA"',
            '203.0.113.10 - - [06/Dec/2026:01:00:04 +0800] "GET /other/path HTTP/1.1" 502 0 "-" "UA"',
        ]
    )
    assert nginx["total_hub_requests"] == 3
    assert nginx["by_class"] == {"2xx": 1, "3xx": 0, "4xx": 2, "5xx": 0}
    assert nginx["key_errors"]["409"] == 1
    assert nginx["key_errors"]["429"] == 1
    assert nginx["key_errors"]["502"] == 0
    assert "203.0.113.10" not in json.dumps(nginx)
