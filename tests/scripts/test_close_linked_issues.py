"""PR #47 QA 回归：``scripts/close_linked_issues.py`` 的脚本契约与授权护栏。

对应 QA Review 的修改清单：

* P0-1：workflow 引用的脚本必须真实存在且可执行（本文件用真实子进程验证）；
* P0-3：非 owner 合入不能关闭他人 Issue（owner / ``auto-close`` 标签 / fail-closed）；
* P1-1：覆盖 QA 表格中的分支名、大小写、误匹配 PR、重复引用、已关闭、空 body 场景；
* P1-2：checkout 与脚本依赖仓库文件的静态一致性；
* P1-3：`close-linked-issues.yml` 与 `auto-merge.yml` 的最小权限断言。

``(#67)`` 场景与 QA 表格的期望不同：GitHub squash-merge 会把 PR 自身编号放在
标题尾部，解析它会误关 PR（PR #38 P0-2），因此本仓库明确不解析该形式，
测试断言其“不产生候选”并在 ``docs/technical/ARCHITECTURE.md`` §10.1 记录。
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from finhub.ci.close_linked_issues import (
    AUTO_CLOSE_LABEL,
    authorize_close,
    close_linked_issues,
    extract_candidates,
    main,
    parse_pr_metadata,
    repository_owner,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "close_linked_issues.py"
WORKFLOW = ROOT / ".github" / "workflows" / "close-linked-issues.yml"
AUTO_MERGE = ROOT / ".github" / "workflows" / "auto-merge.yml"
ARCHITECTURE = ROOT / "docs" / "technical" / "ARCHITECTURE.md"

OWNER_ENV = {
    "PR_NUM": "47",
    "HEAD_REF": "",
    "PR_TITLE": "",
    "PR_BODY": "",
    "GITHUB_ACTOR": "alice",
    "GITHUB_REPOSITORY": "alice/finhub",
    "CI": "true",
}
COLLABORATOR_ENV = {**OWNER_ENV, "GITHUB_ACTOR": "bob"}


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


def pr_json(*, labels=(), merged_by: str = "alice") -> str:
    return json.dumps(
        {
            "labels": [{"name": name} for name in labels],
            "mergedBy": {"login": merged_by} if merged_by else None,
        }
    )


def fake_runner(
    calls: list[list[str]],
    *,
    state: str = "OPEN",
    is_pr: bool = False,
    labels=(),
    merged_by: str = "alice",
    view_rc: int = 0,
    pr_view_rc: int = 0,
    pr_view_stdout: str | None = None,
    pr_view_stderr: str = "HTTP 403: Resource not accessible",
):
    """模拟 ``gh``，同时记录调用顺序；默认 Issue 为 OPEN 且合入者是 owner。"""

    def run(command, **_kwargs):
        calls.append(list(command))
        if command[:3] == ["gh", "issue", "view"]:
            if view_rc != 0:
                return completed(
                    returncode=view_rc, stderr="gh: Not Found (HTTP 404)"
                )
            return completed(stdout=issue_json(command[3], state=state, is_pr=is_pr))
        if command[:3] == ["gh", "pr", "view"]:
            if pr_view_stdout is not None:
                return completed(stdout=pr_view_stdout)
            if pr_view_rc != 0:
                return completed(returncode=pr_view_rc, stderr=pr_view_stderr)
            return completed(stdout=pr_json(labels=labels, merged_by=merged_by))
        if command[:2] == ["gh", "issue"] and command[2] in {"edit", "close"}:
            return completed()
        raise AssertionError(f"unexpected command: {command}")

    return run


def run_main(env, *, runner_calls=None, out=None, **gh_kwargs):
    """只通过环境变量驱动 ``main()``；``gh_kwargs`` 仅配置 fake ``gh`` 输出。

    注意：``labels`` / ``merged_by`` 不会注入 ``main()``，而是作为 fake
    ``gh pr view`` 的返回值，确保测试覆盖真实的 ``_load_pr_metadata`` 路径。
    """
    calls: list[list[str]] = runner_calls if runner_calls is not None else []
    logs: list[str] = out if out is not None else []
    with patch("subprocess.run", side_effect=fake_runner(calls, **gh_kwargs)):
        rc = main([], environ=env, out=logs.append)
    return rc, calls, logs


def closed(calls: list[list[str]]) -> list[str]:
    return [call[3] for call in calls if call[:3] == ["gh", "issue", "close"]]


def viewed(calls: list[list[str]]) -> list[str]:
    return [call[3] for call in calls if call[:3] == ["gh", "issue", "view"]]


def pr_viewed(calls: list[list[str]]) -> bool:
    return any(call[:3] == ["gh", "pr", "view"] for call in calls)


# ---------------------------------------------------------------------------
# P0-1：workflow 引用的脚本必须存在，并与 workflow 接线一致
# ---------------------------------------------------------------------------


def test_workflow_referenced_script_exists() -> None:
    assert SCRIPT.is_file(), "workflow 引用的 scripts/close_linked_issues.py 不存在"
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "python3 scripts/close_linked_issues.py" in workflow
    assert "finhub.ci.close_linked_issues" in SCRIPT.read_text(encoding="utf-8")


def test_script_wrapper_exposes_authorization_api() -> None:
    from scripts import close_linked_issues as wrapper

    assert wrapper.AUTO_CLOSE_LABEL == AUTO_CLOSE_LABEL
    assert wrapper.main is main
    assert wrapper.authorize_close is authorize_close


# ---------------------------------------------------------------------------
# P1-1：QA 表格中的 7 个解析/执行场景
# ---------------------------------------------------------------------------


def test_branch_name_issue_123_is_closed() -> None:
    rc, calls, _ = run_main({**OWNER_ENV, "HEAD_REF": "fix/issue-123"})

    assert rc == 0
    assert viewed(calls) == ["123"]
    assert closed(calls) == ["123"]


def test_mixed_case_keyword_closes_45() -> None:
    rc, calls, _ = run_main({**OWNER_ENV, "PR_BODY": "Closes #45"})

    assert rc == 0
    assert closed(calls) == ["45"]


def test_title_tail_parenthesized_number_is_not_a_candidate() -> None:
    """``(#67)`` 是 squash-merge 的 PR 编号，不能当 Issue 关闭。"""
    assert extract_candidates("", "feat: xxx (#67)", "") == set()

    rc, calls, logs = run_main({**OWNER_ENV, "PR_TITLE": "feat: xxx (#67)"})

    assert rc == 0
    assert calls == []
    assert any("未在分支名" in line for line in logs)


def test_plain_hash_reference_is_not_closed() -> None:
    """``see #99`` 没有 closes/fixes/resolves 关键字，不应进入候选。"""
    assert extract_candidates("", "", "see #99") == set()

    rc, calls, _ = run_main({**OWNER_ENV, "PR_BODY": "see #99"})

    assert rc == 0
    assert calls == []


def test_invalid_issue_number_is_skipped() -> None:
    """候选指向不存在的编号（可能是 PR）时，404 应 SKIP 而不是崩溃。"""
    rc, calls, logs = run_main(
        {**OWNER_ENV, "PR_BODY": "closes #999"},
        view_rc=1,
    )

    assert rc == 0
    assert closed(calls) == []
    assert any("[SKIP]" in line for line in logs)


def test_pull_request_number_is_skipped() -> None:
    rc, calls, logs = run_main(
        {**OWNER_ENV, "PR_BODY": "closes #99"},
        is_pr=True,
    )

    assert rc == 0
    assert closed(calls) == []
    assert any("Pull Request" in line for line in logs)


def test_duplicate_references_close_only_once() -> None:
    rc, calls, _ = run_main(
        {**OWNER_ENV, "HEAD_REF": "fix/issue-1", "PR_BODY": "closes #1"}
    )

    assert rc == 0
    assert viewed(calls) == ["1"]
    assert closed(calls) == ["1"]


def test_already_closed_issue_is_skipped() -> None:
    rc, calls, logs = run_main(
        {**OWNER_ENV, "HEAD_REF": "fix/issue-123"},
        state="CLOSED",
    )

    assert rc == 0
    assert closed(calls) == []
    assert any("CLOSED" in line for line in logs)


def test_empty_body_does_not_crash() -> None:
    rc, calls, _ = run_main(
        {**OWNER_ENV, "HEAD_REF": "fix/issue-123", "PR_BODY": "", "PR_TITLE": ""}
    )

    assert rc == 0
    assert closed(calls) == ["123"]


# ---------------------------------------------------------------------------
# P0-3：owner / auto-close 标签 / fail-closed 授权护栏
# ---------------------------------------------------------------------------


def test_owner_merge_closes_without_pr_lookup() -> None:
    rc, calls, _ = run_main({**OWNER_ENV, "HEAD_REF": "fix/issue-123"})

    assert rc == 0
    assert not pr_viewed(calls)
    assert closed(calls) == ["123"]


def test_non_owner_without_label_cannot_close_issue() -> None:
    """协作者合入 PR 不应关闭他人 Issue（QA P0-3 复现用例）。"""
    rc, calls, logs = run_main(
        {**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
        merged_by="bob",
    )

    assert rc == 0
    assert pr_viewed(calls)
    assert closed(calls) == []
    assert any("拒绝自动关闭" in line for line in logs)


def test_non_owner_with_auto_close_label_can_close() -> None:
    """真实 ``gh pr view`` 路径：标签由 fake gh 返回，不向 ``main()`` 注入。"""
    rc, calls, logs = run_main(
        {**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
        labels=[AUTO_CLOSE_LABEL],
        merged_by="",  # mergedBy 为 null，只能靠标签授权
    )

    assert rc == 0
    assert pr_viewed(calls)
    assert closed(calls) == ["123"]
    assert any("允许自动关闭" in line for line in logs)


def test_bot_merge_whose_merged_by_is_owner_can_close() -> None:
    """Auto-Merge 机器人替 owner 合入时，mergedBy 仍是 owner。"""
    rc, calls, logs = run_main(
        {**OWNER_ENV, "GITHUB_ACTOR": "github-actions[bot]", "HEAD_REF": "fix/issue-123"},
        merged_by="alice",
    )

    assert rc == 0
    assert closed(calls) == ["123"]
    assert any("merged_by=alice 是仓库 owner" in line for line in logs)


def test_pr_metadata_failure_fails_closed() -> None:
    """``pr_view_rc`` 实际触发：gh pr view 非零退出时不得关闭任何 Issue。"""
    rc, calls, logs = run_main(
        {**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
        pr_view_rc=1,
    )

    assert rc == 1
    assert closed(calls) == []
    assert any("本次不关闭任何 Issue" in line for line in logs)


def test_pr_metadata_invalid_json_fails_closed() -> None:
    rc, calls, logs = run_main(
        {**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
        pr_view_stdout="not json",
    )

    assert rc == 1
    assert closed(calls) == []
    assert any("解析 PR" in line for line in logs)


def test_missing_repository_fails_closed() -> None:
    env = {**OWNER_ENV}
    env.pop("GITHUB_REPOSITORY")

    rc, calls, logs = run_main(env)

    assert rc == 1
    assert closed(calls) == []
    assert any("GITHUB_REPOSITORY" in line for line in logs)


def test_local_troubleshooting_is_allowed_with_warning() -> None:
    env = {"PR_NUM": "47", "HEAD_REF": "fix/issue-123"}

    rc, calls, logs = run_main(env)

    assert rc == 0
    assert closed(calls) == ["123"]
    assert any("本地运行" in line for line in logs)


def test_ci_without_identity_fails_closed() -> None:
    """``CI=true`` 时即使本地导出也 fail-closed，避免 CI 误配置下越权。"""
    env = {"PR_NUM": "47", "HEAD_REF": "fix/issue-123", "CI": "true"}

    rc, calls, logs = run_main(env)

    assert rc == 1
    assert closed(calls) == []
    assert any("缺少 GITHUB_REPOSITORY" in line for line in logs)


def test_pr_view_failure_without_stderr_uses_fallback() -> None:
    rc, calls, logs = run_main(
        {**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
        pr_view_rc=1,
        pr_view_stderr="",
    )

    assert rc == 1
    assert closed(calls) == []
    assert any("无 stderr" in line for line in logs)


@pytest.mark.parametrize(
    ("repository", "expected"),
    [
        ("alice/finhub", "alice"),
        ("alice/", ""),
        ("/finhub", ""),
        ("a/b/c", ""),
        ("alice", ""),
        ("", ""),
    ],
)
def test_repository_owner_edges(repository: str, expected: str) -> None:
    assert repository_owner(repository) == expected


def test_main_does_not_accept_authorization_injection() -> None:
    """P0-1 回归：main() 不接受 labels/merged_by，非 owner 必须走 gh pr view。"""
    params = inspect.signature(main).parameters

    assert "labels" not in params
    assert "merged_by" not in params


def test_authorization_is_pure_and_case_insensitive() -> None:
    allowed = authorize_close(
        actor="ALICE", repository="alice/finhub", labels=()
    )
    denied = authorize_close(actor="bob", repository="alice/finhub", labels=())

    assert allowed.allowed is True
    assert denied.allowed is False


def test_authorize_close_local_true_with_repository_still_checks_owner() -> None:
    """``local=True`` 仅在 repository 缺失时生效，不能绕过已提供仓库的 owner 校验。"""
    authorization = authorize_close(
        actor="collaborator",
        repository="owner/repo",
        labels=(),
        merged_by="",
        local=True,
    )

    assert authorization.allowed is False


def test_parse_pr_metadata_accepts_labels_and_merged_by() -> None:
    labels, merged_by = parse_pr_metadata(pr_json(labels=["auto-close"], merged_by="alice"))

    assert labels == frozenset({"auto-close"})
    assert merged_by == "alice"


def test_parse_pr_metadata_accepts_string_merged_by() -> None:
    """兼容部分 gh/API 版本把 mergedBy 序列化为登录名字符串。"""
    labels, merged_by = parse_pr_metadata('{"labels": [], "mergedBy": "alice"}')

    assert labels == frozenset()
    assert merged_by == "alice"


def test_parse_pr_metadata_accepts_string_labels() -> None:
    """兼容部分 gh/API 版本把 labels 序列化为字符串数组。"""
    labels, merged_by = parse_pr_metadata('{"labels": ["auto-close"], "mergedBy": null}')

    assert labels == frozenset({"auto-close"})
    assert merged_by == ""


def test_parse_pr_metadata_rejects_malformed_payload() -> None:
    with pytest.raises(ValueError):
        parse_pr_metadata("not-json")
    with pytest.raises(ValueError):
        parse_pr_metadata('{"labels": "oops"}')


def test_parse_pr_metadata_tolerates_null_merged_by_login() -> None:
    labels, merged_by = parse_pr_metadata('{"labels": [], "mergedBy": {"login": null}}')

    assert labels == frozenset()
    assert merged_by == ""


def test_parse_pr_metadata_missing_and_null_merged_by_are_both_unmerged() -> None:
    """字段缺失与显式 null 都按“未合入”处理；缺失时退回标签授权，不放行。"""
    for payload in ('{"labels": []}', '{"labels": [], "mergedBy": null}'):
        labels, merged_by = parse_pr_metadata(payload)

        assert labels == frozenset()
        assert merged_by == ""


@pytest.mark.parametrize(
    "payload",
    [
        '{"labels": [null], "mergedBy": null}',  # labels 元素非 dict/str
        '{"labels": [{"name": 123}], "mergedBy": null}',  # name 非 str
        '{"labels": [{"name": ""}], "mergedBy": null}',  # name 空串
        '{"labels": [], "mergedBy": {"login": 123}}',  # login 非 str
        '{"labels": [], "mergedBy": 42}',  # mergedBy 类型非法
        "[]",  # 顶层非 dict
        "",  # 空串
    ],
)
def test_parse_pr_metadata_rejects_invalid_edge_cases(payload: str) -> None:
    with pytest.raises(ValueError):
        parse_pr_metadata(payload)


def test_missing_identity_is_denied() -> None:
    authorization = authorize_close(actor="", repository="alice/finhub", labels=())

    assert authorization.allowed is False
    assert "GITHUB_ACTOR" in authorization.reason


def test_pr_metadata_oserror_fails_closed() -> None:
    def run(command, **_kwargs):
        if command[:3] == ["gh", "pr", "view"]:
            raise FileNotFoundError("gh missing")
        raise AssertionError(f"unexpected command: {command}")

    logs: list[str] = []
    with patch("subprocess.run", side_effect=run):
        rc = main(
            [],
            environ={**COLLABORATOR_ENV, "PR_BODY": "closes #123"},
            out=logs.append,
        )

    assert rc == 1
    assert any("无法执行 gh pr view" in line for line in logs)


# ---------------------------------------------------------------------------
# P1-2 / P1-3：checkout、权限与 GH_PAT 文档
# ---------------------------------------------------------------------------


def test_checkout_matches_script_repository_dependency() -> None:
    """脚本与 ``src/`` 模块都在仓库里，therefore checkout 是运行前置条件。"""
    workflow = WORKFLOW.read_text(encoding="utf-8")
    script = SCRIPT.read_text(encoding="utf-8")

    needs_repo_files = "Path(__file__)" in script and "finhub.ci.close_linked_issues" in script
    has_checkout = "actions/checkout@v4" in workflow

    assert needs_repo_files is True
    assert has_checkout is True
    assert "contents: read" in workflow


def test_close_linked_issues_permissions_are_minimal() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")

    assert "issues: write" in workflow
    assert "pull-requests: read" in workflow
    assert "contents: read" in workflow


def test_auto_merge_permissions_include_pull_requests_write() -> None:
    workflow = AUTO_MERGE.read_text(encoding="utf-8")

    assert "contents: write" in workflow
    assert "pull-requests: write" in workflow


def test_pat_scope_is_documented() -> None:
    """QA P0-2：GH_PAT 的用途与最小 scope 必须有文档，避免维护者误删。"""
    text = ARCHITECTURE.read_text(encoding="utf-8")

    assert "GH_PAT" in text
    assert "contents: write" in text
    assert "pull-requests: write" in text
    assert "下游 workflow" in text


# ---------------------------------------------------------------------------
# 端到端：真实子进程执行脚本（fake gh 在 PATH 中）
# ---------------------------------------------------------------------------


@pytest.mark.skipif(os.name == "nt", reason="POSIX shebang / chmod")
def test_script_runs_end_to_end_with_fake_gh(tmp_path: Path) -> None:
    call_log = tmp_path / "gh-calls.jsonl"
    fake_gh = tmp_path / "gh"
    fake_gh.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "args = sys.argv[1:]\n"
        "with open(os.environ['GH_CALL_LOG'], 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(args) + '\\n')\n"
        "if args[:2] == ['issue', 'view']:\n"
        "    print(json.dumps({'number': int(args[2]), 'state': 'OPEN',"
        " 'title': 't', 'isPullRequest': False}))\n"
        "elif args[:2] == ['pr', 'view']:\n"
        "    print(json.dumps({'labels': [], 'mergedBy': {'login': 'alice'}}))\n",
        encoding="utf-8",
    )
    fake_gh.chmod(0o755)

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{tmp_path}{os.pathsep}{env.get('PATH', '')}",
            "GH_CALL_LOG": str(call_log),
            "GH_TOKEN": "fake-token",
            "CI": "true",
            "GITHUB_ACTOR": "alice",
            "GITHUB_REPOSITORY": "alice/finhub",
            "PR_NUM": "47",
            "HEAD_REF": "fix/issue-123",
            "PR_TITLE": "feat: x",
            "PR_BODY": "",
        }
    )
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in call_log.read_text(encoding="utf-8").splitlines()]
    assert ["issue", "close", "123"] == calls[-1][:3]
    assert any(call[:3] == ["issue", "edit", "123"] for call in calls)


def test_close_linked_issues_still_works_without_authorization_layer() -> None:
    """底层 orchestration 保持纯函数语义，授权只在 CLI/main 层执行。"""
    calls: list[list[str]] = []

    def run(command, **_kwargs):
        calls.append(list(command))
        if command[:3] == ["gh", "issue", "view"]:
            return completed(stdout=issue_json(command[3]))
        return completed()

    rc = close_linked_issues("", "", "closes #42", "7", runner=run, out=lambda _line: None)

    assert rc == 0
    assert closed(calls) == ["42"]
