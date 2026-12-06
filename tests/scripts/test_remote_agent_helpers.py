"""Tests for Antigravity Remote Agent environment, helpers, specs, and rework workflow."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = ROOT / ".agents"


def _load_sleep_state_module():
    script = AGENTS_DIR / "scripts" / "architect_sleep_state.py"
    spec = importlib.util.spec_from_file_location("architect_sleep_state_under_test", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_remote_environment_manifest_and_setup_script():
    env_file = AGENTS_DIR / "environment.json"
    assert env_file.is_file()
    payload = json.loads(env_file.read_text(encoding="utf-8"))
    install_cmd = payload.get("install", "")
    assert ".agents/scripts/remote_env_setup.sh" in install_cmd

    setup_script = AGENTS_DIR / "scripts" / "remote_env_setup.sh"
    assert setup_script.is_file()
    raw = setup_script.read_bytes()
    assert b"\r" not in raw, "remote_env_setup.sh must use LF line endings"
    text = raw.decode("utf-8")
    assert 'pip install --quiet -e ".[dev]"' in text
    assert "ensure_gh_cli" in text


def test_architect_sleep_state_transitions_and_validation():
    mod = _load_sleep_state_module()

    assert mod.parse_sleep_streak(None) == 0
    assert mod.parse_sleep_streak("") == 0
    assert mod.parse_sleep_streak("abc") == 0
    assert mod.parse_sleep_streak("-3") == 0
    assert mod.parse_sleep_streak("2") == 2

    assert mod.next_sleep_streak(0, "sleep") == 1
    assert mod.next_sleep_streak(1, "sleep") == 2
    assert mod.next_sleep_streak(2, "rfc") == 0
    assert mod.next_sleep_streak(2, "strategic-proposal") == 0
    assert mod.next_sleep_streak(2, "queue-full") == 2

    with pytest.raises(ValueError):
        mod.next_sleep_streak(-1, "sleep")
    with pytest.raises(ValueError):
        mod.next_sleep_streak(0, "invalid-outcome")

    assert mod.format_last_run("sleep", now_date="2026-12-07") == "2026-12-07:sleep"
    assert (
        mod.format_last_run("rfc", "#158", now_date="2026-12-07")
        == "2026-12-07:rfc:#158"
    )
    with pytest.raises(ValueError):
        mod.format_last_run("unknown", now_date="2026-12-07")


def test_fetch_prod_telemetry_script_security_and_fallback():
    script = AGENTS_DIR / "scripts" / "fetch_prod_telemetry.sh"
    assert script.is_file()
    raw = script.read_bytes()
    assert b"\r" not in raw, "fetch_prod_telemetry.sh must use LF line endings"
    text = raw.decode("utf-8")

    for required in (
        "BatchMode=yes",
        "IdentitiesOnly=yes",
        "StrictHostKeyChecking",
        "UserKnownHostsFile",
        "chmod 600",
        "scripts/collect_telemetry.py",
    ):
        assert required in text, f"fetch_prod_telemetry.sh missing {required}"


def test_remote_automations_spec_covers_all_three_schedules_without_windows_paths():
    spec_file = AGENTS_DIR / "remote-automations" / "README.md"
    assert spec_file.is_file()
    text = spec_file.read_text(encoding="utf-8")

    for required in (
        "CRON_TZ=Asia/Shanghai",
        "0 * * * *",
        "0 10 * * *",
        "0 11 * * 1",
        "lint_issue_body",
        "architect_sleep_state.py",
        "fetch_prod_telemetry.sh",
    ):
        assert required in text, f"remote-automations/README.md missing {required}"

    assert "D:/" not in text
    assert "D:\\" not in text
    assert "housekeep_finhub_poll.ps1" not in text


def test_dev_rework_workflow_recognizes_arch_review_comments():
    rework_wf = (ROOT / ".github" / "workflows" / "agent-dev-rework.yml").read_text(
        encoding="utf-8"
    )
    assert 'contains("<!-- [ARCH-REVIEW] -->")' in rework_wf
