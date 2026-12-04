"""QA 要求：pr_number 只接受纯数字，拒绝命令注入/空串。

PR #82 保留该回归文件以复核 PR #73 的覆盖。"""
from __future__ import annotations

import pytest

from finhub.ci.conflict_resolution import (
    is_bot_actor,
    is_valid_pr_number,
    main,
    resolve_target_pr,
    should_run,
    validate_pr_number,
)


@pytest.mark.parametrize("value", ["1", "68", "9999999999", 1, 68])
def test_valid_pr_numbers(value) -> None:
    assert is_valid_pr_number(value) is True
    assert validate_pr_number(value) == str(value)


@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "abc",
        "1; rm -rf /",
        "1 && rm -rf /",
        "1/2",
        "0",
        "-1",
        "+1",
        "01",
        "1.0",
        "1 2",
        "1\n",
        None,
        True,
        0,
        -1,
        10_000_000_000,
    ],
)
def test_invalid_pr_numbers(value) -> None:
    assert is_valid_pr_number(value) is False
    with pytest.raises(ValueError):
        validate_pr_number(value)


def test_resolve_target_pr_allows_empty_scan_all() -> None:
    assert resolve_target_pr(None) == ""
    assert resolve_target_pr("") == ""
    assert resolve_target_pr("68") == "68"
    with pytest.raises(ValueError):
        resolve_target_pr("1; rm -rf /")


@pytest.mark.parametrize(
    ("event_name", "ref", "actor", "bot_login", "expected"),
    [
        ("workflow_dispatch", "refs/heads/main", "XU-DONGYU", "", True),
        ("push", "refs/heads/main", "XU-DONGYU", "", True),
        ("push", "refs/heads/feature", "XU-DONGYU", "", False),
        ("pull_request", "refs/heads/main", "XU-DONGYU", "", False),
        ("push", "refs/heads/main", "github-actions[bot]", "", False),
        ("push", "refs/heads/main", "finhub-dev-bot", "finhub-dev-bot", False),
        ("workflow_dispatch", "refs/heads/main", "", "", False),
    ],
)
def test_trigger_gate(event_name, ref, actor, bot_login, expected) -> None:
    assert (
        should_run(
            event_name=event_name,
            ref=ref,
            actor=actor,
            owner="XU-DONGYU",
            bot_login=bot_login,
        )
        is expected
    )


def test_is_bot_actor() -> None:
    assert is_bot_actor("github-actions[bot]") is True
    assert is_bot_actor("dependabot[bot]") is True
    assert is_bot_actor("custom-bot", bot_login="custom-bot") is True
    assert is_bot_actor("XU-DONGYU") is False


@pytest.mark.parametrize(
    "raw",
    ["abc", "1; rm -rf /", "0", "-1", "01"],
)
def test_main_rejects_invalid_target_pr(raw: str) -> None:
    logs: list[str] = []
    rc = main(
        environ={
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_ACTOR": "XU-DONGYU",
            "GITHUB_REPOSITORY_OWNER": "XU-DONGYU",
            "TARGET_PR": raw,
        },
        out=logs.append,
    )
    assert rc == 2
    assert any("非法 PR 编号" in line for line in logs)


def test_main_rejects_bot_trigger() -> None:
    logs: list[str] = []
    rc = main(
        environ={
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_ACTOR": "github-actions[bot]",
            "GITHUB_REPOSITORY_OWNER": "XU-DONGYU",
        },
        out=logs.append,
    )
    assert rc == 2
    assert any("触发门禁未通过" in line for line in logs)


def test_main_prints_plan_for_valid_dispatch() -> None:
    logs: list[str] = []
    rc = main(
        environ={
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_ACTOR": "XU-DONGYU",
            "GITHUB_REPOSITORY_OWNER": "XU-DONGYU",
            "TARGET_PR": "68",
            "PR_LABELS": "dev-conflict-round-1,needs-human-decision",
        },
        out=logs.append,
    )
    assert rc == 0
    assert any("target=68" in line and "rounds=1" in line for line in logs)
