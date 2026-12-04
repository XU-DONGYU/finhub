"""周报空态语义：空库（尚未筛选）≠ 筛选后没有标的通过。

`screen_run` 是唯一事实来源；Top 0 本身不能说明筛选是否跑过。这些用例全部
使用临时 SQLite，不访问网络，也不依赖开发者机器上的缓存。
"""
from __future__ import annotations

import sqlite3

import pytest

from finhub.db.connection import Database
from finhub.db.repositories import (
    BarRepository,
    InstrumentRepository,
    MetricRepository,
    OpsRepository,
    Repos,
    ScreenRepository,
    TrackRepository,
)
from finhub.services import notify


def _repos(path) -> tuple[Database, Repos]:
    db = Database(path)
    db.init()
    return db, Repos(
        instrument=InstrumentRepository(db),
        bar=BarRepository(db),
        metric=MetricRepository(db),
        screen=ScreenRepository(db),
        ops=OpsRepository(db),
        track=TrackRepository(db),
    )


def _digest_text(repos: Repos, assets=("etf", "stock")) -> str:
    digest = notify.build_weekly_digest(repos, assets=assets, top_n=5)
    return notify.format_digest_markdown(digest)


def test_empty_initdb_says_screen_not_run(tmp_path):
    """1. initdb 后未跑筛选：只能写「尚未执行筛选」。"""
    _db, repos = _repos(tmp_path / "empty.db")

    text = _digest_text(repos)

    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_successful_run_with_no_picks_says_no_qualified_targets(tmp_path):
    """2. 跑过筛选但结果为空：写「暂无通过筛选的标的」。"""
    _db, repos = _repos(tmp_path / "screened-empty.db")
    run_id = repos.screen.start_run("test")
    repos.screen.finish_run(run_id, "success", stats={}, data_as_of="2026-11-26")
    repos.screen.activate(run_id, ["etf", "stock"], "2026-11-26")

    text = _digest_text(repos)

    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text


def test_successful_run_with_picks_shows_top_n(tmp_path):
    """3. 跑过筛选且有结果：正常 Top N，两种空态文案都不出现。"""
    _db, repos = _repos(tmp_path / "screened.db")
    run_id = repos.screen.start_run("test")
    iid = repos.instrument.upsert("etf", "510300", "沪深300ETF")
    repos.screen.save_results(
        run_id,
        "etf",
        [
            {
                "instrument_id": iid,
                "passed": True,
                "score": 84.5,
                "grade": "A",
                "plan": {
                    "lower": 3.50,
                    "upper": 4.10,
                    "step_pct": 0.012,
                    "lot_affordable": True,
                },
            }
        ],
    )
    repos.screen.finish_run(run_id, "success", stats={"etf": {"total": 1}},
                            data_as_of="2026-11-26")
    repos.screen.activate(run_id, ["etf"], "2026-11-26")

    text = _digest_text(repos, assets=("etf",))

    assert "510300" in text
    assert "沪深300ETF" in text
    assert "暂无通过筛选的标的" not in text
    assert "尚未执行筛选" not in text


def test_legacy_database_without_screen_run_degrades(tmp_path):
    """4a. 旧库没有 screen_run 表：不得抛异常，降级为「尚未执行筛选」。"""
    db, repos = _repos(tmp_path / "legacy-no-run-table.db")
    with db.connect() as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("DROP TABLE screen_run")
        conn.commit()

    text = _digest_text(repos)

    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_legacy_run_with_null_started_at_degrades(tmp_path):
    """4b. 运行记录存在但 started_at 为 NULL：同样降级，不能当成跑过筛选。"""
    db, repos = _repos(tmp_path / "legacy-null-run-at.db")
    with db.connect() as conn:
        conn.execute("PRAGMA foreign_keys=OFF")
        conn.execute("DROP TABLE screen_run")
        conn.execute(
            """CREATE TABLE screen_run (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   started_at TEXT,
                   finished_at TEXT,
                   status TEXT,
                   trigger TEXT,
                   message TEXT,
                   stats TEXT,
                   data_as_of TEXT
               )"""
        )
        conn.execute(
            "INSERT INTO screen_run(started_at, finished_at, status) "
            "VALUES(NULL, '2026-11-26T10:00:00+08:00', 'success')"
        )
        conn.commit()

    text = _digest_text(repos)

    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_latest_success_run_ignores_failed_and_running_runs(tmp_path):
    """失败/进行中的 run 不算「跑过筛选」；成功 run 才切换空态文案。"""
    _db, repos = _repos(tmp_path / "run-status.db")
    failed = repos.screen.start_run("test")
    repos.screen.finish_run(failed, "failed", message="boom")
    running = repos.screen.start_run("test")

    assert repos.screen.latest_success_run() is None
    assert "尚未执行筛选" in _digest_text(repos)

    repos.screen.finish_run(running, "success", stats={})
    assert repos.screen.latest_success_run()["id"] == running
    assert "暂无通过筛选的标的" in _digest_text(repos)


def test_screen_status_is_read_only_and_does_not_create_run(tmp_path):
    """读周报不能为了让空态「好看」而写入一条运行记录。"""
    db, repos = _repos(tmp_path / "readonly.db")

    with pytest.raises(sqlite3.OperationalError):
        with db.read() as conn:
            conn.execute("INSERT INTO screen_run(started_at, status) VALUES('x', 'success')")

    assert repos.screen.latest_success_run() is None
