"""周报空态语义：空库（尚未筛选）≠ 筛选后没有标的通过。

`screen_run` 是筛选是否执行过的事实来源；Top 0 本身不能说明筛选是否跑过。
这些用例全部使用临时 SQLite，不访问网络，也不依赖开发者机器上的缓存。
"""
from __future__ import annotations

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


def _digest(repos: Repos, assets=("etf", "stock")):
    return notify.build_weekly_digest(repos, assets=assets, top_n=5)


def _digest_text(repos: Repos, assets=("etf", "stock")) -> str:
    return notify.format_digest_markdown(_digest(repos, assets=assets))


def test_empty_initdb_says_screen_not_run(tmp_path):
    """1. initdb 后未跑筛选：只能写「尚未执行筛选」。"""
    _db, repos = _repos(tmp_path / "empty.db")

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["screen_has_run"] is False
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_successful_run_with_no_picks_says_no_qualified_targets(tmp_path):
    """2. 跑过筛选但结果为空：写「暂无通过筛选的标的」。"""
    _db, repos = _repos(tmp_path / "screened-empty.db")
    run_id = repos.screen.start_run("test")
    repos.screen.finish_run(run_id, "success", stats={}, data_as_of="2026-11-26")
    repos.screen.activate(run_id, ["etf", "stock"], "2026-11-26")

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["screen_has_run"] is True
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

    digest = _digest(repos, assets=("etf",))
    text = notify.format_digest_markdown(digest)

    assert digest["screen_has_run"] is True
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

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["screen_has_run"] is False
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_legacy_run_with_null_timestamps_degrades(tmp_path):
    """4b. 运行记录存在但 started_at/finished_at 都为 NULL：同样降级。"""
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
            "VALUES(NULL, NULL, 'success')"
        )
        conn.commit()

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["screen_has_run"] is False
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_running_and_failed_runs_count_as_executed(tmp_path):
    """运行中、失败但已结束的 run 都算「已执行」，与 /health.last_screen_run 同口径。"""
    _db, repos = _repos(tmp_path / "run-status.db")

    running = repos.screen.start_run("test")
    digest = _digest(repos)
    assert digest["screen_has_run"] is True
    assert repos.screen.latest_run()["started_at"]
    assert "暂无通过筛选的标的" in notify.format_digest_markdown(digest)

    repos.screen.finish_run(running, "failed", message="boom")
    digest = _digest(repos)
    assert digest["screen_has_run"] is True
    assert "暂无通过筛选的标的" in notify.format_digest_markdown(digest)


def test_weekly_digest_does_not_write_a_run(tmp_path):
    """读周报不能为了让空态「好看」而写入一条运行记录。"""
    _db, repos = _repos(tmp_path / "readonly.db")

    assert _digest(repos)["screen_has_run"] is False
    assert repos.screen.latest_run() is None
    assert repos.screen.list_runs() == []


def test_format_digest_without_screen_has_run_defaults_to_executed():
    """旧摘要没有 screen_has_run 时保持向后兼容（按已运行渲染）。"""
    digest = {"generated_at": "2026-12-03T00:00:00", "top_picks": {"etf": []},
              "anomalies": [], "source_alerts": []}
    text = notify.format_digest_markdown(digest)
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text

    digest["screen_has_run"] = False
    text = notify.format_digest_markdown(digest)
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_empty_initdb_source_status_not_normal(tmp_path):
    """空库 source_status 无记录：数据源状态写「尚未同步」，不写「全部正常」。"""
    _db, repos = _repos(tmp_path / "empty-source-status.db")

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["sources_initialized"] is False
    assert "■ 数据源状态：尚未同步（暂无状态记录）" in text
    assert "尚未同步" in text
    assert "全部正常" not in text
    assert "数据源异常告警" not in text


def test_initialized_healthy_sources_show_all_normal(tmp_path):
    """source_status 至少一条记录且无告警：才写「全部正常」。"""
    _db, repos = _repos(tmp_path / "healthy-source-status.db")
    repos.ops.set_source(
        "tencent",
        "腾讯",
        kind="quote",
        data_date="2026-11-26",
        ok=True,
        latency_ms=42,
    )

    digest = _digest(repos)
    text = notify.format_digest_markdown(digest)

    assert digest["sources_initialized"] is True
    assert digest["source_alerts"] == []
    assert "■ 数据源状态：全部正常" in text
    assert "尚未同步" not in text


def test_format_digest_without_sources_initialized_defaults_healthy():
    """旧摘要缺 sources_initialized 时按已初始化渲染，不破坏既有调用方。"""
    digest = {
        "generated_at": "2026-12-03T00:00:00",
        "top_picks": {"etf": []},
        "anomalies": [],
        "source_alerts": [],
    }

    text = notify.format_digest_markdown(digest)

    assert "■ 数据源状态：全部正常" in text
    assert "尚未同步" not in text
    assert "数据源异常告警" not in text
