"""``finhub.cli sync`` 契约（QA PR #78 P0-3 / Issue #75）。

Issue #75 已修复：``sync screen`` 必须退出码 0，且 ``cli.py`` 只引用
``services/sync.py`` 中真实存在的函数。这里用内存替身避免联网，锁定最小
CLI 契约；完整分支回归见 ``tests/test_cli_sync.py``。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

from finhub import cli
from finhub.services import sync as sync_service

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "src" / "finhub" / "cli.py"


def test_cli_sync_screen_exit_zero(monkeypatch, capsys):
    db = object()
    repos = object()
    calls: dict[str, str] = {}
    monkeypatch.setattr(
        cli,
        "get_settings",
        lambda: SimpleNamespace(log_level="INFO", db_path="/tmp/finhub-test.db"),
    )
    monkeypatch.setattr(cli, "configure_logging", lambda level: None)
    monkeypatch.setattr(cli, "get_db", lambda: db)
    monkeypatch.setattr(cli, "get_repos", lambda: repos)

    def fake_live_bars(db_arg, repos_arg):
        calls["live"] = "sync_live_bars"
        return {"stock": {"rows": 8}}

    def fake_run_screen(repos_arg, *, trigger):
        calls["screen"] = trigger
        return {"status": "success"}

    monkeypatch.setattr(cli.sync, "sync_live_bars", fake_live_bars)
    monkeypatch.setattr(cli.screening, "run_screen", fake_run_screen)

    assert cli.main(["sync", "screen"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "success"
    assert payload["live_bars"]["stock"]["rows"] == 8
    assert calls == {"live": "sync_live_bars", "screen": "cli"}


def test_cli_sync_branch_references_only_existing_service_functions():
    source = CLI.read_text(encoding="utf-8")
    referenced = set(re.findall(r"\bsync\.([A-Za-z_]\w*)\s*\(", source))
    missing = sorted(name for name in referenced if not hasattr(sync_service, name))
    assert not missing, f"cli.py 调用了 services/sync.py 不存在的函数: {missing}"


def test_sync_service_exposes_documented_entrypoints():
    for name in ("sync_live_bars", "sync_all"):
        assert callable(getattr(sync_service, name, None)), name
