"""CLI 同步与任务子命令的回归测试。

覆盖 Issue #75：``sync screen/track/overlap/dragon/all`` 必须调用当前
``services`` 里真实存在的函数，不再因为旧符号或旧参数抛
``AttributeError`` / ``TypeError``；外部数据源失败时返回结构化 JSON 错误。
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from finhub import cli
from finhub.errors import SourceError


@pytest.fixture()
def wired(monkeypatch):
    """隔离 CLI 的全局依赖，返回 (db, repos) 哨兵对象。"""
    db = object()
    repos = object()
    monkeypatch.setattr(cli, "get_settings",
                        lambda: SimpleNamespace(log_level="INFO", db_path="/tmp/finhub.db"))
    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    monkeypatch.setattr(cli, "get_db", lambda: db)
    monkeypatch.setattr(cli, "get_repos", lambda: repos)
    return db, repos


def _stdout_json(capsys) -> dict:
    return json.loads(capsys.readouterr().out)


def test_sync_screen_uses_live_bars_and_run_screen(wired, monkeypatch, capsys):
    db, repos = wired
    calls: dict = {}

    def fake_live_bars(db_arg, repos_arg):
        calls["live"] = (db_arg, repos_arg)
        return {"stock": {"fetched": 2, "rows": 8}}

    def fake_run_screen(repos_arg, *, trigger):
        calls["screen"] = (repos_arg, trigger)
        return {"status": "success", "stats": {"stock": {"total": 3}}}

    monkeypatch.setattr(cli.sync, "sync_live_bars", fake_live_bars)
    monkeypatch.setattr(cli.screening, "run_screen", fake_run_screen)

    assert cli.main(["sync", "screen"]) == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "success"
    assert payload["live_bars"]["stock"]["rows"] == 8
    assert calls["live"] == (db, repos)
    assert calls["screen"] == (repos, "cli")


def test_sync_track_syncs_overlap_weights_then_rebuilds_all(wired, monkeypatch, capsys):
    _, repos = wired
    calls: list = []

    def fake_track_data(repos_arg):
        calls.append(("track_data", repos_arg))
        return {"shares": 12, "navs": 20, "closes": 20}

    def fake_weights(repos_arg):
        calls.append(("weights", repos_arg))
        return {"updated": ["000300"], "count": 1}

    def fake_rebuild(repos_arg):
        calls.append(("rebuild_all", repos_arg))
        return {"flow": {"rows": 4}, "overlap": {"pairs": 2}}

    monkeypatch.setattr(cli.tracking, "sync_track_data", fake_track_data)
    monkeypatch.setattr(cli.tracking, "sync_overlap_weights", fake_weights)
    monkeypatch.setattr(cli.tracking, "rebuild_all", fake_rebuild)

    assert cli.main(["sync", "track"]) == 0
    payload = _stdout_json(capsys)
    assert payload["flow"]["rows"] == 4
    assert payload["track_data"]["shares"] == 12
    assert payload["overlap_weights"]["count"] == 1
    assert calls == [("track_data", repos), ("weights", repos), ("rebuild_all", repos)]


def test_sync_overlap_rebuilds_only_overlap(wired, monkeypatch, capsys):
    _, repos = wired
    calls: list = []

    def fake_weights(repos_arg):
        calls.append(("weights", repos_arg))
        return {"updated": [], "count": 0}

    def fake_rebuild(repos_arg):
        calls.append(("rebuild_overlap", repos_arg))
        return {"weight_date": "2025-01-31", "pairs": 3}

    monkeypatch.setattr(cli.tracking, "sync_overlap_weights", fake_weights)
    monkeypatch.setattr(cli.tracking, "rebuild_overlap", fake_rebuild)

    assert cli.main(["sync", "overlap"]) == 0
    payload = _stdout_json(capsys)
    assert payload["pairs"] == 3
    assert payload["overlap_weights"]["count"] == 0
    assert calls == [("weights", repos), ("rebuild_overlap", repos)]


def test_sync_dragon_calls_dragon_tiger_sync(wired, monkeypatch, capsys):
    _, repos = wired
    seen = []

    def fake_dragon(repos_arg):
        seen.append(repos_arg)
        return {"trade_date": "2025-02-07", "count": 9, "stock_count": 9}

    monkeypatch.setattr(cli.tracking, "dragon_tiger_sync", fake_dragon)

    assert cli.main(["sync", "dragon"]) == 0
    assert _stdout_json(capsys)["trade_date"] == "2025-02-07"
    assert seen == [repos]


def test_sync_all_delegates_to_sync_all_with_current_signature(wired, monkeypatch, capsys):
    db, repos = wired
    calls: list = []
    expected = {"live_bars": {"stock": {"rows": 1}}, "screen": {"status": "success"},
                "track": {"flow": {"rows": 1}}, "dragon": {"count": 1}}

    def fake_sync_all(db_arg, repos_arg):
        calls.append((db_arg, repos_arg))
        return expected

    monkeypatch.setattr(cli.sync, "sync_all", fake_sync_all)

    assert cli.main(["sync", "all"]) == 0
    assert _stdout_json(capsys) == expected
    assert calls == [(db, repos)]


def test_sync_all_returns_nonzero_with_per_stage_error_summary(wired, monkeypatch, capsys):
    _, _ = wired
    expected = {"screen": {"error": "fuyao 未配置凭证"},
                "track": {"flow": {"rows": 2}},
                "dragon": {"error": "network down"}}

    monkeypatch.setattr(cli.sync, "sync_all", lambda db, repos: expected)

    assert cli.main(["sync", "all"]) == 1
    payload = _stdout_json(capsys)
    assert payload["screen"]["error"] == "fuyao 未配置凭证"
    assert payload["track"]["flow"]["rows"] == 2
    assert payload["dragon"]["error"] == "network down"


def test_sync_domain_error_is_structured_json_and_nonzero(wired, monkeypatch, capsys):
    _, _ = wired

    def fail(db, repos):
        raise SourceError("fuyao 未配置凭证", detail="HITHINK_FINANCE_API_KEY")

    monkeypatch.setattr(cli.sync, "sync_live_bars", fail)
    monkeypatch.setattr(cli.screening, "run_screen",
                        lambda repos, *, trigger: pytest.fail("run_screen 不应被调用"))

    assert cli.main(["sync", "screen"]) == 1
    payload = _stdout_json(capsys)
    assert payload["ok"] is False
    assert payload["command"] == "sync"
    assert payload["what"] == "screen"
    assert payload["error"] == {
        "code": "SOURCE_ERROR",
        "message": "fuyao 未配置凭证",
        "detail": "HITHINK_FINANCE_API_KEY",
    }


def test_sync_unexpected_attribute_error_is_not_leaked(wired, monkeypatch, capsys):
    """旧实现会抛未捕获的 AttributeError；CLI 边界必须转成 JSON 错误。"""
    _, _ = wired

    def broken(db, repos):
        raise AttributeError("module 'finhub.services.sync' has no attribute "
                             "'sync_legacy_bars'")

    monkeypatch.setattr(cli.sync, "sync_live_bars", broken)

    assert cli.main(["sync", "screen"]) == 1
    payload = _stdout_json(capsys)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INTERNAL_ERROR"
    assert "sync_legacy_bars" in payload["error"]["message"]


def test_run_job_forwards_id_name_and_returns_success(wired, monkeypatch, capsys):
    db, repos = wired
    calls: dict = {}

    def fake_run_job(job_id, name, *, repos, db, settings):
        calls.update(job_id=job_id, name=name, repos=repos, db=db, settings=settings)
        return {"ok": True, "result": {"status": "success"}}

    monkeypatch.setattr(cli.job_service, "run_job", fake_run_job)

    assert cli.main(["run-job", "--id", "42", "--name", "screen"]) == 0
    payload = _stdout_json(capsys)
    assert payload == {"ok": True, "result": {"status": "success"}}
    assert calls["job_id"] == 42
    assert calls["name"] == "screen"
    assert calls["db"] is db
    assert calls["repos"] is repos
    assert calls["settings"].log_level == "INFO"


def test_run_job_failure_returns_nonzero_and_json(wired, monkeypatch, capsys):
    _, _ = wired
    monkeypatch.setattr(
        cli.job_service, "run_job",
        lambda job_id, name, *, repos, db, settings: {
            "ok": False, "error": "unknown job",
        },
    )

    assert cli.main(["run-job", "--id", "7", "--name", "nope"]) == 1
    payload = _stdout_json(capsys)
    assert payload["ok"] is False
    assert payload["error"] == "unknown job"


def test_sync_help_lists_targets_and_drops_legacy_db_options(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["sync", "--help"])

    assert exc.value.code == 0
    text = capsys.readouterr().out
    assert "{screen,track,overlap,dragon,universe,all}" in text
    assert "migrate" in text
    for obsolete in ("--screener-db", "--ashare-db", "--ashare-www"):
        assert obsolete not in text


def test_sync_unexpected_error_keeps_stdout_json_parseable(wired, monkeypatch, capsys):
    """诊断 traceback 只进 stderr；stdout 必须仍是一段可直接解析的 JSON。"""
    def broken(db, repos):
        raise AttributeError("module 'finhub.services.sync' has no attribute "
                             "'sync_legacy_bars'")

    monkeypatch.setattr(cli.sync, "sync_live_bars", broken)

    assert cli.main(["sync", "screen"]) == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "INTERNAL_ERROR"
    assert "sync_legacy_bars" in payload["error"]["message"]
    assert "Traceback" in captured.err


def test_dispatch_sync_rejects_unknown_target(wired):
    db, repos = wired
    with pytest.raises(ValueError, match="未知同步目标"):
        cli._dispatch_sync("nope", db, repos)
