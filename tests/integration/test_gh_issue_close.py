"""集成测试：模拟 ``gh`` 子进程，覆盖 PR #38 的 P0/P1 回归。

全部通过 ``unittest.mock.patch("subprocess.run")`` 注入，不访问 GitHub、
不要求本机安装 ``gh``。
"""
from __future__ import annotations

import json
import runpy
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from finhub.ci.close_linked_issues import close_linked_issues, main

ROOT = Path(__file__).resolve().parents[2]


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


def test_missing_is_pull_request_field_refuses_to_close() -> None:
    """P1-B：无法确认对象类型时安全默认“不动”，并输出 WARN。"""
    calls: list[list[str]] = []

    def fake_run(command, **_kwargs):
        calls.append(command)
        return completed(
            stdout=json.dumps({"number": 42, "state": "OPEN", "title": "x"})
        )

    out = _logs()
    with patch("subprocess.run", side_effect=fake_run):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 0
    assert _subcommand(calls, "close") == []
    assert any(
        "[WARN]" in line and "isPullRequest" in line and "拒绝关闭" in line
        for line in out
    )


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


def test_view_failure_with_empty_stderr_uses_fallback_excerpt() -> None:
    """覆盖 ``_stderr_excerpt`` 的空 stderr 兜底分支。"""
    out = _logs()
    with patch("subprocess.run", return_value=completed(returncode=1, stderr="")):
        rc = close_linked_issues("issue-42", "", "", "7", out=out.append)

    assert rc == 1
    assert any("无 stderr" in line for line in out)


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


def test_unclosed_fence_warns_and_makes_no_gh_calls() -> None:
    """P1-C：未闭合围栏吞掉尾部 Closes 时，日志必须出现 WARN。"""
    with patch("subprocess.run") as run:
        out = _logs()
        rc = close_linked_issues(
            "", "", "```python\nprint(1)\n\nCloses #42", "7", out=out.append
        )

    assert rc == 0
    run.assert_not_called()
    assert any(
        "未闭合代码围栏" in line and "已忽略其后内容" in line for line in out
    )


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


def test_script_wrapper_main_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """覆盖 ``scripts/close_linked_issues.py`` 的 ``__main__`` 分支。"""

    def fake_run(command, **_kwargs):
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        return completed()

    monkeypatch.setenv("PR_NUM", "7")
    monkeypatch.setenv("HEAD_REF", "issue-42-fix")
    # 移除 pytest 注入的 src 路径，覆盖 wrapper 自己的 sys.path 引导分支。
    src_path = (ROOT / "src").resolve()
    monkeypatch.setattr(
        sys,
        "path",
        [entry for entry in sys.path if Path(entry).resolve() != src_path],
    )

    with patch("subprocess.run", side_effect=fake_run):
        with pytest.raises(SystemExit) as exc_info:
            runpy.run_path(
                str(ROOT / "scripts" / "close_linked_issues.py"),
                run_name="__main__",
            )

    assert exc_info.value.code == 0
