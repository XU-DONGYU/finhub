"""QA 要求：--force-with-lease 失败要分类、评论并失败退出，不能静默。

PR #82 保留该回归文件以复核 PR #73 的覆盖。"""
from __future__ import annotations

import subprocess

import pytest

from finhub.ci.conflict_resolution import (
    PUSH_COMMENT_MARKER,
    classify_lease_failure,
    lease_failure_comment,
    push_with_lease,
)


def completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(
        args=["git"], returncode=returncode, stdout=stdout, stderr=stderr
    )


@pytest.mark.parametrize(
    ("stderr", "reason"),
    [
        (
            "! [rejected]        ci/agent-dev-conflict -> ci/agent-dev-conflict "
            "(stale info)\nerror: failed to push some refs",
            "stale-lease",
        ),
        (
            "error: cannot lock ref 'refs/heads/ci/agent-dev-conflict': "
            "is at 123 but expected 456",
            "stale-lease",
        ),
        (
            "! [remote rejected] HEAD -> main (protected branch hook declined)",
            "push-denied",
        ),
        (
            "fatal: unable to access 'https://github.com/x/y.git/': "
            "Could not resolve host: github.com",
            "push-denied",
        ),
        ("error: failed to push some refs", "unknown"),
    ],
)
def test_classify_lease_failure(stderr: str, reason: str) -> None:
    failure = classify_lease_failure(stderr)
    assert failure.reason == reason
    assert failure.human_action


def test_push_with_lease_success_uses_lease_flag() -> None:
    commands: list[list[str]] = []

    def runner(command, **kwargs):
        commands.append(list(command))
        return completed()

    logs: list[str] = []
    rc = push_with_lease("ci/agent-dev-conflict", runner=runner, out=logs.append)
    assert rc == 0
    assert commands == [
        [
            "git",
            "push",
            "--force-with-lease",
            "origin",
            "HEAD:ci/agent-dev-conflict",
        ]
    ]
    assert not any("--force" == part for part in commands[0])


def test_stale_lease_failure_comments_and_exits_nonzero() -> None:
    commands: list[list[str]] = []
    comments: list[tuple[str, str]] = []

    def runner(command, **kwargs):
        commands.append(list(command))
        return completed(
            returncode=1,
            stderr=(
                "! [rejected]        ci/agent-dev-conflict -> "
                "ci/agent-dev-conflict (stale info)\n"
                "error: failed to push some refs"
            ),
        )

    def commenter(pr_number: str, body: str) -> int:
        comments.append((pr_number, body))
        return 0

    logs: list[str] = []
    rc = push_with_lease(
        "ci/agent-dev-conflict",
        pr_number="68",
        runner=runner,
        commenter=commenter,
        out=logs.append,
    )
    assert rc == 1
    assert commands[0][:3] == ["git", "push", "--force-with-lease"]
    assert len(comments) == 1
    pr_number, body = comments[0]
    assert pr_number == "68"
    assert body.startswith(PUSH_COMMENT_MARKER)
    assert "stale-lease" in body
    assert "未覆盖远端" in body
    assert any("--force-with-lease 推送失败" in line for line in logs)


def test_comment_failure_is_logged_but_push_still_fails() -> None:
    def runner(command, **kwargs):
        return completed(returncode=1, stderr="! [rejected] (stale info)")

    def commenter(_pr: str, _body: str) -> int:
        raise OSError("gh 限流")

    logs: list[str] = []
    rc = push_with_lease(
        "ci/agent-dev-conflict",
        pr_number="68",
        runner=runner,
        commenter=commenter,
        out=logs.append,
    )
    assert rc == 1
    assert any("PR 评论发送失败" in line for line in logs)


@pytest.mark.parametrize(
    ("head_ref", "pr_number"),
    [
        ("--upload-pack=evil", ""),
        ("ci/agent-dev-conflict", "1; rm -rf /"),
        ("ci/agent-dev-conflict", "abc"),
    ],
)
def test_invalid_inputs_exit_two_without_running_git(
    head_ref: str, pr_number: str
) -> None:
    calls: list[list[str]] = []

    def runner(command, **kwargs):
        calls.append(list(command))
        return completed()

    logs: list[str] = []
    rc = push_with_lease(
        head_ref,
        pr_number=pr_number,
        runner=runner,
        out=logs.append,
    )
    assert rc == 2
    assert calls == []


def test_lease_comment_without_pr_is_human_readable() -> None:
    failure = classify_lease_failure("! [rejected] (stale info)")
    body = lease_failure_comment("ci/x", failure)
    assert body.startswith(PUSH_COMMENT_MARKER)
    assert "PR #" not in body
    assert "ci/x" in body
