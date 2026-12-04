"""PR #65 QA 回归：返工分支 rebase + 非 force push 的静态与集成测试。

覆盖 QA 要求的三层：

* 静态断言：workflow 不含 force push、冲突路径有 ``rebase --abort`` 兜底，
  且冲突评论 marker / 引擎接线契约在受保护文件之外可实现；
* 单元：push 失败分类、``MAX_PUSH_RETRIES`` 解析、分支名校验、脏工作区拒绝；
* 集成（真实 ``git init`` 临时仓库）：QA 场景 A/B/C/D，另加 remote hook
  非 FF 错误不重试。

``.github/workflows/`` 受仓库宪法保护，开发 Agent 不修改；本 PR 把编排抽到
``src/finhub/ci/rework_push.py`` + ``scripts/rework_push.py``，由维护者接线。
因此静态断言锁定现有 workflow 的“不得 force”与“冲突必须 abort”，
冲突评论则由引擎契约测试 + 集成测试锁定。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

import pytest

from finhub.ci.rework_push import (
    CONFLICT_COMMENT_MARKER,
    DEFAULT_MAX_PUSH_RETRIES,
    PushFailure,
    classify_push_failure,
    conflict_comment_body,
    is_valid_head_ref,
    main,
    max_push_retries,
    rebase_and_push,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "agent-dev-rework.yml"
ENGINE = ROOT / "src" / "finhub" / "ci" / "rework_push.py"
SCRIPT = ROOT / "scripts" / "rework_push.py"
ARCHITECTURE = ROOT / "docs" / "technical" / "ARCHITECTURE.md"


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess(
        args=["git"], returncode=returncode, stdout=stdout, stderr=stderr
    )


def _git(
    cwd: Path | None,
    *args: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    command = ["git", *args]
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_CONFIG_NOSYSTEM": "1"},
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"{command} 在 {cwd} 失败（{result.returncode}）：{result.stderr}"
        )
    return result


def _configure(repo: Path) -> None:
    _git(repo, "config", "user.email", "qa@example.invalid")
    _git(repo, "config", "user.name", "QA")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "config", "tag.gpgsign", "false")


def _commit(repo: Path, message: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


def _remote_file(remote: Path, name: str) -> str:
    return _git(None, f"--git-dir={remote}", "show", f"main:{name}").stdout


def _remote_head(remote: Path) -> str:
    return _git(None, f"--git-dir={remote}", "rev-parse", "main").stdout.strip()


@pytest.fixture()
def repo(tmp_path: Path) -> tuple[Path, Path]:
    """返回 (bare remote, 本地 work)，已有一条初始提交在远端 main。"""
    remote = tmp_path / "remote.git"
    _git(None, "init", "-q", "--bare", "--initial-branch=main", str(remote))
    work = tmp_path / "work"
    _git(None, "clone", "-q", str(remote), str(work))
    _configure(work)
    (work / "f.txt").write_text("base\n", encoding="utf-8")
    _commit(work, "init")
    _git(work, "push", "-q", "origin", "HEAD:main")
    return remote, work


def _clone_other(remote: Path, path: Path) -> Path:
    _git(None, "clone", "-q", str(remote), str(path))
    _configure(path)
    return path


class PushHookRunner:
    """在每次 ``git push`` 真正执行前触发一个回调，模拟 TOCTOU 窗口。"""

    def __init__(self, before_push: Callable[[int], None]) -> None:
        self._before_push = before_push
        self.pushes = 0
        self.commands: list[list[str]] = []

    def __call__(self, command, **kwargs):
        materialized = [str(part) for part in command]
        self.commands.append(materialized)
        if materialized[:2] == ["git", "push"]:
            self.pushes += 1
            self._before_push(self.pushes)
        return subprocess.run(materialized, **kwargs)


# ---------------------------------------------------------------------------
# P3-1 静态断言
# ---------------------------------------------------------------------------
def test_workflow_never_force_pushes() -> None:
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        if "git push" not in line:
            continue
        assert "--force" not in line, f"workflow 出现 force push：{line}"
        assert not re.search(r"(?:^|\s)-f(?:\s|$)", line), f"workflow 出现 -f：{line}"


def test_workflow_aborts_rebase_before_failing() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "git rebase --abort" in text
    # abort 必须发生在冲突分支内，而不是注释里。
    conflict_block = text.split("git rebase", 1)[1]
    assert "rebase --abort" in conflict_block
    assert "::error::" in conflict_block


def test_conflict_comment_contract_lives_outside_protected_workflow() -> None:
    """``.github/`` 不可改，冲突回写 PR 的契约由可测引擎提供。"""
    engine = ENGINE.read_text(encoding="utf-8")
    assert CONFLICT_COMMENT_MARKER in engine
    assert '["gh", "pr", "comment"' in engine
    assert "git rebase --abort" in engine
    wrapper = SCRIPT.read_text(encoding="utf-8")
    assert "finhub.ci.rework_push" in wrapper
    assert "rebase_and_push" in wrapper


def test_docs_record_maintainer_wiring_boundary() -> None:
    docs = ARCHITECTURE.read_text(encoding="utf-8")
    assert "scripts/rework_push.py" in docs
    assert "src/finhub/ci/rework_push.py" in docs
    assert "DEV-REWORK-CONFLICT" in docs
    assert "维护者" in docs and "接线" in docs


# ---------------------------------------------------------------------------
# 单元：分类 / 配置 / 校验
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "stderr",
    [
        "! [rejected]        HEAD -> main (fetch first)",
        "! [rejected]        HEAD -> main (non-fast-forward)",
        "error: failed to push some refs\nhint: Updates were rejected because the "
        "remote contains work that you do not have locally.",
    ],
)
def test_classify_non_fast_forward_is_retryable(stderr: str) -> None:
    failure = classify_push_failure(stderr)
    assert failure.retryable is True
    assert failure.reason == "non-fast-forward"


@pytest.mark.parametrize(
    "stderr",
    [
        "! [remote rejected] HEAD -> main (pre-receive hook declined)",
        "remote: Permission to x/y.git denied to bot.\nfatal: unable to access",
        "fatal: could not read Password for 'https://github.com': terminal prompts disabled",
        "error: failed to push some refs",
    ],
)
def test_classify_other_push_errors_are_not_retryable(stderr: str) -> None:
    failure = classify_push_failure(stderr)
    assert isinstance(failure, PushFailure)
    assert failure.retryable is False
    assert failure.reason == "push-rejected"


def test_classify_does_not_treat_plain_rejected_as_non_fast_forward() -> None:
    """remote hook 也会打印 ``[rejected]``，不能据此重试。"""
    assert not classify_push_failure("! [rejected] (hook declined)").retryable


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_MAX_PUSH_RETRIES),
        ("", DEFAULT_MAX_PUSH_RETRIES),
        ("1", 1),
        ("3", 3),
        ("0", DEFAULT_MAX_PUSH_RETRIES),
        ("-2", DEFAULT_MAX_PUSH_RETRIES),
        ("abc", DEFAULT_MAX_PUSH_RETRIES),
    ],
)
def test_max_push_retries_env(raw, expected) -> None:
    environ = {} if raw is None else {"MAX_PUSH_RETRIES": raw}
    assert max_push_retries(environ) == expected


@pytest.mark.parametrize(
    "ref",
    ["main", "fix/rework-push-rebase", "feat/issue-65", "release/1.2.x"],
)
def test_valid_head_refs(ref: str) -> None:
    assert is_valid_head_ref(ref) is True


@pytest.mark.parametrize(
    "ref",
    ["", "-x", "--upload-pack=evil", "a b", "a..b", "a//b", "a/", "a.lock", "a\nb"],
)
def test_invalid_head_refs(ref: str) -> None:
    assert is_valid_head_ref(ref) is False


def test_conflict_comment_body_contains_marker_branch_and_files() -> None:
    body = conflict_comment_body("fix/x", ["src/a.py", "tests/b.py"], "CONFLICT")
    assert body.startswith(CONFLICT_COMMENT_MARKER)
    assert "origin/fix/x" in body
    assert "`src/a.py`" in body and "`tests/b.py`" in body
    assert "未推送" in body and "git rebase --abort" in body


def test_main_rejects_missing_or_unsafe_head_ref() -> None:
    logs: list[str] = []
    assert main(environ={}, out=logs.append) == 2
    assert main(environ={"HEAD_REF": "--upload-pack=x"}, out=logs.append) == 2


# ---------------------------------------------------------------------------
# 单元：脏工作区与不可重试错误不进入 push
# ---------------------------------------------------------------------------
def test_dirty_worktree_after_rebase_is_rejected_before_push() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = list(command)
        calls.append(materialized)
        if materialized[:2] == ["git", "fetch"]:
            return completed()
        if materialized[:2] == ["git", "rebase"]:
            return completed()
        if materialized[:3] == ["git", "status", "--porcelain"]:
            return completed(stdout=" M leftover.py\n")
        raise AssertionError(f"不应执行：{materialized}")

    logs: list[str] = []
    rc = rebase_and_push("main", runner=fake_run, out=logs.append)
    assert rc == 1
    assert not any(call[:2] == ["git", "push"] for call in calls)
    assert any("工作区不干净" in line for line in logs)


def test_non_retryable_push_stops_after_one_attempt(repo) -> None:
    remote, work = repo
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho denied >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")

    logs: list[str] = []
    rc = rebase_and_push("main", max_attempts=5, cwd=work, out=logs.append)
    assert rc == 1
    assert any("不是 non-fast-forward" in line for line in logs)
    assert _remote_file(remote, "f.txt") == "base\n"


# ---------------------------------------------------------------------------
# 集成：QA 场景 A/B/C/D
# ---------------------------------------------------------------------------
def test_scenario_a_push_succeeds_without_remote_change(repo) -> None:
    remote, work = repo
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")

    runner = PushHookRunner(lambda _n: None)
    logs: list[str] = []
    rc = rebase_and_push(
        "main", max_attempts=2, runner=runner, cwd=work, out=logs.append
    )

    assert rc == 0
    assert runner.pushes == 1
    assert _remote_file(remote, "f.txt") == "rework\n"
    assert not any("force" in part for call in runner.commands for part in call)


def test_scenario_b_remote_advances_between_fetch_and_push(repo, tmp_path) -> None:
    remote, work = repo
    other = _clone_other(remote, tmp_path / "other")
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")

    def before_push(attempt: int) -> None:
        if attempt == 1:
            (other / "remote.txt").write_text("remote\n", encoding="utf-8")
            _commit(other, "remote advance")
            _git(other, "push", "-q", "origin", "HEAD:main")

    runner = PushHookRunner(before_push)
    logs: list[str] = []
    rc = rebase_and_push(
        "main", max_attempts=2, runner=runner, cwd=work, out=logs.append
    )

    assert rc == 0
    assert runner.pushes == 2, logs
    assert _remote_file(remote, "f.txt") == "rework\n"
    assert _remote_file(remote, "remote.txt") == "remote\n"
    assert any("non-fast-forward" in line for line in logs)


def test_scenario_c_conflict_aborts_keeps_remote_and_comments(repo, tmp_path) -> None:
    remote, work = repo
    other = _clone_other(remote, tmp_path / "other")
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")
    (other / "f.txt").write_text("conflict\n", encoding="utf-8")
    _commit(other, "conflicting remote")
    _git(other, "push", "-q", "origin", "HEAD:main")
    remote_before = _remote_head(remote)

    comments: list[tuple[str, str]] = []

    def commenter(pr_number: str, body: str) -> int:
        comments.append((pr_number, body))
        return 0

    runner = PushHookRunner(lambda _n: pytest.fail("冲突时不应 push"))
    logs: list[str] = []
    rc = rebase_and_push(
        "main",
        pr_number="65",
        max_attempts=2,
        runner=runner,
        commenter=commenter,
        cwd=work,
        out=logs.append,
    )

    assert rc == 1
    assert runner.pushes == 0
    assert _remote_head(remote) == remote_before
    assert _remote_file(remote, "f.txt") == "conflict\n"
    assert _git(work, "status", "--porcelain").stdout.strip() == ""
    assert len(comments) == 1
    pr_number, body = comments[0]
    assert pr_number == "65"
    assert body.startswith(CONFLICT_COMMENT_MARKER)
    assert "f.txt" in body
    assert "origin/main" in body


def test_scenario_d_two_non_fast_forward_attempts_exit_one(repo, tmp_path) -> None:
    remote, work = repo
    other = _clone_other(remote, tmp_path / "other")
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")
    remote_before = _remote_head(remote)

    def before_push(attempt: int) -> None:
        name = f"advance{attempt}.txt"
        (other / name).write_text(f"remote {attempt}\n", encoding="utf-8")
        _commit(other, f"advance {attempt}")
        _git(other, "push", "-q", "origin", "HEAD:main")

    runner = PushHookRunner(before_push)
    logs: list[str] = []
    rc = rebase_and_push(
        "main", max_attempts=2, runner=runner, cwd=work, out=logs.append
    )

    assert rc == 1
    assert runner.pushes == 2
    assert _remote_head(remote) != remote_before
    # 远端只保留他人提交，返工的 f.txt 未被覆盖。
    assert _remote_file(remote, "f.txt") == "base\n"
    assert _remote_file(remote, "advance1.txt") == "remote 1\n"
    assert _remote_file(remote, "advance2.txt") == "remote 2\n"
    assert any("连续 2 次" in line for line in logs)


def test_scenario_d_respects_max_push_retries_env_one(repo, tmp_path) -> None:
    remote, work = repo
    other = _clone_other(remote, tmp_path / "other")
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")

    def before_push(attempt: int) -> None:
        name = f"env{attempt}.txt"
        (other / name).write_text("remote\n", encoding="utf-8")
        _commit(other, f"env advance {attempt}")
        _git(other, "push", "-q", "origin", "HEAD:main")

    runner = PushHookRunner(before_push)
    logs: list[str] = []
    rc = main(
        environ={
            "HEAD_REF": "main",
            "PR_NUM": "65",
            "MAX_PUSH_RETRIES": "1",
        },
        runner=runner,
        cwd=work,
        out=logs.append,
    )

    assert rc == 1
    assert runner.pushes == 1
    assert any("最多 1 次" in line for line in logs)


def test_script_wrapper_reexports_engine() -> None:
    sys.path.insert(0, str(ROOT))
    try:
        from scripts import rework_push as wrapper
    finally:
        sys.path.pop(0)
    assert wrapper.rebase_and_push is rebase_and_push
    assert wrapper.CONFLICT_COMMENT_MARKER == CONFLICT_COMMENT_MARKER
