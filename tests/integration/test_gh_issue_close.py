"""集成测试：模拟 ``gh`` 子进程，覆盖 PR #38 的 P0/P1 回归。

全部通过 ``unittest.mock.patch("subprocess.run")`` 注入，不访问 GitHub、
不要求本机安装 ``gh``。
"""
from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

import pytest

from finhub.ci.close_linked_issues import close_linked_issues, main


def completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(
        args=["gh"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def issue_json(number: str, *, state: str = "OPEN", is_pr: bool = False) -> str:
    return json.dumps(
        {
            "number": int(number),
            "state": state,
            "title": f"Issue {number}",
            "isPullRequest": is_pr,
        }
    )


def _logs() -> list[str]:
    return []


def _subcommand(calls: list[list[str]], name: str) -> list[list[str]]:
    return [call for call in calls if len(call) > 2 and call[2] == name]


def test_pull_request_number_is_never_closed() -> None:
    """P0-2：即使候选指向 PR 编号，也必须因 isPullRequest 被跳过。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return completed(stdout=issue_json("38", is_pr=True))

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("", "", "Closes #38", "38", out=out.append)

    assert rc == 0
    assert len(calls) == 1
    assert calls[0][:3] == ["gh", "issue", "view"]
    assert _subcommand(calls, "close") == []
    assert any("Pull Request" in line for line in out)


def test_squash_merge_title_number_is_not_a_candidate() -> None:
    """P0-2：标题末尾 (#38) 是 PR 自身编号，不能触发任何 gh 调用。"""
    with patch("subprocess.run") as run:
        out = _logs()
        rc = close_linked_issues("", "feat: add x (#38)", "", "38", out=out.append)

    assert rc == 0
    run.assert_not_called()
    assert any("未在分支名" in line for line in out)


def test_closed_issue_is_skipped() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return completed(stdout=issue_json("42", state="CLOSED"))

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert _subcommand(calls, "close") == []
    assert any("CLOSED" in line for line in out)


def test_view_not_found_is_skipped() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return completed(returncode=1, stderr="gh: Not Found (HTTP 404)")

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("", "", "Closes #999", "7", out=out.append)

    assert rc == 0
    assert _subcommand(calls, "close") == []
    assert any("[SKIP]" in line for line in out)


_UNKNOWN_FIELD = 'Unknown JSON field: "isPullRequest"'
_PR_NOT_FOUND = (
    "GraphQL: Could not resolve to a PullRequest with the number of 42. "
    "(repository.pullRequest)"
)


def test_unsupported_is_pull_request_field_retries_and_closes_issue() -> None:
    """runner 上的 gh 拒绝 isPullRequest 时，不能把整次关闭打成失败。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            return completed(returncode=1, stderr=_PR_NOT_FOUND)
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert [cmd[5] for cmd in calls if cmd[:3] == ["gh", "issue", "view"]] == [
        "number,state,title,isPullRequest",
        "number,state,title",
    ]
    assert [cmd[3] for cmd in _subcommand(calls, "close")] == ["42"]
    assert any("不支持 isPullRequest" in line for line in out)


def test_unsupported_field_still_skips_pull_request() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            return completed(stdout=json.dumps({"number": int(command[3])}))
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("", "", "Closes #38", "38", out=out.append)

    assert rc == 0
    assert _subcommand(calls, "close") == []
    assert any("Pull Request" in line for line in out)


def test_other_unknown_field_does_not_trigger_compat_path() -> None:
    """非 isPullRequest 的 Unknown JSON field 应走普通失败路径，不降级、不关闭。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            return completed(returncode=1, stderr='Unknown JSON field: "labels"')
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    # 只应查询一次：不能去掉字段重试，更不能进入 gh pr view 兼容分支。
    assert [cmd[5] for cmd in calls if cmd[:3] == ["gh", "issue", "view"]] == [
        "number,state,title,isPullRequest"
    ]
    assert not any(cmd[:3] == ["gh", "pr", "view"] for cmd in calls)
    assert any("查询 Issue #42 失败" in line for line in out)


def test_unsupported_field_pr_probe_graphql_miss_closes_issue() -> None:
    """兼容路径下 pr view 返回 GraphQL “not a PR”文案时，应正常关闭 Issue。

    这里用全小写文案，额外锁定实现的大小写不敏感行为。
    """
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            return completed(
                returncode=1,
                stderr="graphql: could not resolve to a pullrequest with the number of 42.",
            )
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert [cmd[3] for cmd in _subcommand(calls, "close")] == ["42"]
    assert any("不支持 isPullRequest" in line for line in out)


def test_unsupported_field_pr_probe_404_gateway_does_not_close() -> None:
    """网关/代理的 HTTP 404 不是 GraphQL 的“不是 Pull Request”，不能关闭。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            return completed(returncode=1, stderr="HTTP 404: Not Found")
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    assert any("无法判断" in line for line in out)


def test_unsupported_field_pr_probe_oserror_does_not_close() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            raise OSError("gh: command not found")
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    assert any("无法判断" in line for line in out)


def test_unsupported_field_compat_view_rate_limit_does_not_close() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(returncode=1, stderr="API rate limit exceeded for user ID 1")
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    assert any("限流" in line for line in out)


def test_unsupported_field_pr_probe_failure_does_not_close() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            if "isPullRequest" in command[5]:
                return completed(returncode=1, stderr=_UNKNOWN_FIELD)
            return completed(stdout=issue_json(command[3]))
        if command[:3] == ["gh", "pr", "view"]:
            return completed(returncode=1, stderr="HTTP 401: Bad credentials")
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    assert any("无法判断" in line for line in out)


def test_view_rate_limit_fails_loudly() -> None:
    """P1-1：限流不能被当成“不是 Issue”静默跳过。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return completed(returncode=1, stderr="API rate limit exceeded for user ID 1")

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("", "", "Closes #42", "7", out=out.append)

    assert rc == 1
    assert _subcommand(calls, "close") == []
    assert any("限流" in line for line in out)


def test_close_failure_does_not_stop_later_issues() -> None:
    """P1-2：第 1 个 Issue 关闭失败，第 2 个仍需处理，最终退出码非零。"""
    calls: list[list[str]] = []
    closed: list[str] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        if command[2] == "edit":
            return completed()
        if command[2] == "close":
            closed.append(command[3])
            if command[3] == "1":
                return completed(returncode=1, stderr="HTTP 500: Internal Server Error")
            return completed()
        raise AssertionError(f"unexpected command: {command}")

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("", "Closes #1, #2", "", "7", out=out.append)

    assert rc == 1
    assert closed == ["1", "2"]
    assert any("[FAIL]" in line and "#1" in line for line in out)


def test_label_removal_failure_is_best_effort() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        if command[2] == "edit":
            return completed(returncode=1, stderr="label not found")
        return completed()

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert [cmd[3] for cmd in _subcommand(calls, "close")] == ["42"]
    assert any("[WARN]" in line and "in-progress" in line for line in out)


def test_malformed_view_json_fails_loudly() -> None:
    with patch("subprocess.run", return_value=completed(stdout="not-json")):
        out = _logs()
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert any("非法 JSON" in line for line in out)


def test_missing_gh_binary_fails_loudly() -> None:
    with patch("subprocess.run", side_effect=FileNotFoundError("gh not found")):
        out = _logs()
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert any("无法执行 gh" in line for line in out)


def test_close_oserror_is_aggregated() -> None:
    def fake_run(command, **_kwargs):
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        if command[2] == "edit":
            return completed()
        raise OSError("gh disappeared")

    with patch("subprocess.run", side_effect=fake_run):
        out = _logs()
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert any("关闭 Issue #42 失败" in line for line in out)


def test_edit_oserror_is_warning_only() -> None:
    def fake_run(command, **_kwargs):
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        if command[2] == "edit":
            raise OSError("edit failed")
        return completed()

    with patch("subprocess.run", side_effect=fake_run):
        out = _logs()
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert any("[WARN]" in line for line in out)


def test_no_candidates_is_noop() -> None:
    with patch("subprocess.run") as run:
        out = _logs()
        rc = close_linked_issues("", "", "普通说明", "7", out=out.append)

    assert rc == 0
    run.assert_not_called()
    assert any("未在分支名" in line for line in out)


def test_main_reads_github_actions_env() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        if command[2] == "edit":
            return completed()
        return completed()

    env = {
        "PR_NUM": "7",
        "HEAD_REF": "issue-42-fix",
        "PR_TITLE": "feat: fix",
        "PR_BODY": "Closes #43",
        # PR #47 P0-3：main() 现在要求 owner 身份，Actions 会自动注入这两个变量。
        "GITHUB_ACTOR": "alice",
        "GITHUB_REPOSITORY": "alice/finhub",
        "CI": "true",
    }
    with patch("subprocess.run", side_effect=fake_run):
        rc = main(["ignored"], environ=env, out=_logs().append)

    assert rc == 0
    assert [cmd[3] for cmd in _subcommand(calls, "close")] == ["42", "43"]


def test_main_requires_pr_number() -> None:
    with patch("subprocess.run") as run:
        out = _logs()
        rc = main([], environ={"HEAD_REF": "issue-42"}, out=out.append)

    assert rc == 2
    run.assert_not_called()
    assert any("PR_NUM" in line for line in out)


def test_script_wrapper_reexports_public_api() -> None:
    from scripts import close_linked_issues as wrapper

    assert wrapper.extract_candidates("issue-42", "", "") == {"42"}
    assert wrapper.main is main
