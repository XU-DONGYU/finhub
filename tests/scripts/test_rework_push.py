"""PR #65 QA 回归：返工分支 rebase + 非 force push 的静态与集成测试。

覆盖 QA 要求的三层：

* 静态：引擎 push 命令不含 force、冲突路径先收集文件再 abort 再评论；
  文档必须如实写明“尚未接线”，不得把模块测试当成生产已修复；
* 单元：push 失败分类（含 hook 拒绝 + ``fetch first`` hint 的优先级）、
  ``MAX_PUSH_RETRIES`` 解析、分支名 git ref 规则、脏工作区拒绝；
* 集成（真实 ``git init`` 临时仓库）：QA 场景 A/B/C/D，另加 fetch 失败、
  remote hook 拒绝不重试、``PR_NUM`` 缺失时只打日志。

``.github/workflows/`` 受仓库宪法保护，开发 Agent 不修改；本 PR 把编排抽到
``src/finhub/ci/rework_push.py`` + ``scripts/rework_push.py``。P1/P2 在生产
workflow 生效仍需维护者接线，测试只对模块自身行为负责。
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
# 静态 / 文档真实性断言
# ---------------------------------------------------------------------------
def test_workflow_never_force_pushes() -> None:
    """只读守卫：受保护 workflow 不得出现 force push。"""
    for line in WORKFLOW.read_text(encoding="utf-8").splitlines():
        if "git push" not in line:
            continue
        assert "--force" not in line, f"workflow 出现 force push：{line}"
        assert not re.search(r"(?:^|\s)-f(?:\s|$)", line), f"workflow 出现 -f：{line}"


def test_workflow_has_no_unwired_inline_rework_loop() -> None:
    """P1-1：workflow 必须保持 origin/main 原状，不得残留半成品内联循环。

    本轮选择 QA 放行条件 (B)：不接线，因此 workflow 与 ``origin/main`` 一致，
    只保留原来的 ``git push origin "${HEAD_REF}"``。若未来维护者接线，应改为
    调用 ``python3 scripts/rework_push.py`` 并同步更新本断言与文档。
    """
    source = WORKFLOW.read_text(encoding="utf-8")
    assert 'git push origin "${HEAD_REF}"' in source
    for marker in ("pushed=0", "for attempt in 1 2", "两次变基后"):
        assert marker not in source, f"workflow 残留未接线内联段：{marker}"


def test_engine_push_command_has_no_force_flags() -> None:
    engine = ENGINE.read_text(encoding="utf-8")
    assert '["git", "push", "origin", f"HEAD:{head_ref}"]' in engine
    assert '"--force"' not in engine
    assert '"--force-with-lease"' not in engine


def test_engine_collects_conflicts_aborts_then_comments() -> None:
    """``rebase --abort`` 之前必须收集冲突文件，之后才回写评论。"""
    engine = ENGINE.read_text(encoding="utf-8")
    conflict_branch = engine.split("if rebased.returncode != 0:", 1)[1]
    collect_at = conflict_branch.index("_conflict_files(")
    abort_at = conflict_branch.index("_abort_rebase(")
    comment_at = conflict_branch.index("_post_conflict_comment(")
    assert collect_at < abort_at < comment_at


def test_conflict_comment_contract_lives_outside_protected_workflow() -> None:
    """``.github/`` 不可改，冲突回写 PR 的契约由可测引擎提供。"""
    engine = ENGINE.read_text(encoding="utf-8")
    assert CONFLICT_COMMENT_MARKER in engine
    assert '["gh", "pr", "comment"' in engine
    assert "git rebase --abort" in engine
    wrapper = SCRIPT.read_text(encoding="utf-8")
    assert "finhub.ci.rework_push" in wrapper
    assert "rebase_and_push" in wrapper


def test_docs_state_wiring_is_pending_not_claimed_fixed() -> None:
    """P1/P2 尚未接入生产 workflow，文档必须如实标注，不能声称已修复。"""
    docs = ARCHITECTURE.read_text(encoding="utf-8")
    assert "scripts/rework_push.py" in docs
    assert "src/finhub/ci/rework_push.py" in docs
    assert "DEV-REWORK-CONFLICT" in docs
    assert "尚未接入生产 workflow" in docs
    assert "P1/P2" in docs
    assert "生产路径仍未" in docs
    assert "维护者" in docs and "接线" in docs
    # 接线时 HEAD_REF 是 shell 变量，需显式 export 或前缀注入，不能只写脚本名。
    assert "export HEAD_REF" in docs or "HEAD_REF=\"${HEAD_REF}\"" in docs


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
    "stderr",
    [
        # QA 复现用例：hook 拒绝的同时带上 fetch first hint，必须先判不可重试。
        "! [remote rejected] HEAD -> main (pre-receive hook declined)\nfetch first",
        "! [remote rejected] HEAD -> main (protected branch hook declined)\n"
        "hint: Updates were rejected because the tip of your current branch is behind",
        "remote: Permission to x/y.git denied to bot.\n! [rejected] (fetch first)",
        "fatal: unable to access 'https://github.com/x/y.git/': "
        "Could not resolve host\nfetch first",
    ],
)
def test_non_retryable_markers_win_over_non_ff_hint(stderr: str) -> None:
    failure = classify_push_failure(stderr)
    assert failure.retryable is False
    assert failure.reason == "push-rejected"


def test_hook_rejection_with_fetch_first_hint_is_not_retryable() -> None:
    """QA P2-1 精确交叉场景：同一输出同时含 remote rejected 与 fetch first。"""
    stderr = (
        "! [remote rejected] HEAD -> fix/x (pre-receive hook declined)\n"
        "error: failed to push some refs to 'origin'\n"
        "hint: Updates were rejected because the remote contains work...\n"
        "hint: See the 'Note about fast-forwards' ... fetch first\n"
    )
    result = classify_push_failure(stderr)
    assert result.retryable is False
    assert result.reason == "push-rejected"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_MAX_PUSH_RETRIES),
        ("", DEFAULT_MAX_PUSH_RETRIES),
        ("1", 1),
        ("3", 3),
        ("0", DEFAULT_MAX_PUSH_RETRIES),
        ("-1", DEFAULT_MAX_PUSH_RETRIES),
        ("-2", DEFAULT_MAX_PUSH_RETRIES),
        ("abc", DEFAULT_MAX_PUSH_RETRIES),
        (" 3 ", 3),
        ("2.0", DEFAULT_MAX_PUSH_RETRIES),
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
    [
        "",
        "-x",
        "--upload-pack=evil",
        "a b",
        "a..b",
        "a//b",
        "a/",
        "a.lock",
        "a\nb",
        # git check-ref-format 边界（QA P2）：组件首尾点、@{}、反斜杠。
        "a/.hidden",
        "a/b.",
        "a/..hidden",
        "a/b.lock",
        "a/.",
        "a@{b",
        "a@b",
        "@",
        "a/b..c",
        "a\\b",
    ],
)
def test_invalid_head_refs(ref: str) -> None:
    assert is_valid_head_ref(ref) is False


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        ("fix/x", True),
        ("-x", False),
        ("a..b", False),
        ("a//b", False),
        ("a/.b", False),
        ("a/b.", False),
        ("a/b.lock", False),
        ("a/B.LOCK", False),
        ("a@{1}", False),
        ("@", False),
        ("a b", False),
        ("a\x00b", False),
        ("a" * 256, False),
        ("", False),
    ],
)
def test_is_valid_head_ref_qa_table(ref: str, expected: bool) -> None:
    """QA P2-2 逐条验收表：git ref 规则 + 参数注入 + 长度/控制字符。"""
    assert is_valid_head_ref(ref) is expected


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


def test_status_command_failure_is_rejected_before_push() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = list(command)
        calls.append(materialized)
        if materialized[:2] in (["git", "fetch"], ["git", "rebase"]):
            return completed()
        if materialized[:3] == ["git", "status", "--porcelain"]:
            return completed(returncode=128, stderr="fatal: not a git repository")
        raise AssertionError(f"不应执行：{materialized}")

    logs: list[str] = []
    rc = rebase_and_push("main", runner=fake_run, out=logs.append)
    assert rc == 1
    assert not any(call[:2] == ["git", "push"] for call in calls)
    assert any("git status 失败" in line for line in logs)


def test_fetch_failure_exits_one_without_rebase_or_push() -> None:
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = list(command)
        calls.append(materialized)
        if materialized[:2] == ["git", "fetch"]:
            return completed(
                returncode=128,
                stderr="fatal: unable to access 'https://github.com/x/y.git/': "
                "Could not resolve host",
            )
        raise AssertionError(f"fetch 失败后不应执行：{materialized}")

    logs: list[str] = []
    rc = rebase_and_push("main", runner=fake_run, out=logs.append)
    assert rc == 1
    assert [call[:2] for call in calls] == [["git", "fetch"]]
    assert any("git fetch 失败" in line for line in logs)
    assert not any("冲突" in line for line in logs)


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


def test_conflict_without_pr_num_still_exits_1(repo, tmp_path) -> None:
    """QA P2-4：PR_NUM 缺失时只打日志、不调用 gh，但冲突必须仍让 job 失败。"""
    remote, work = repo
    other = _clone_other(remote, tmp_path / "other")
    (work / "f.txt").write_text("rework\n", encoding="utf-8")
    _commit(work, "rework")
    (other / "f.txt").write_text("conflict\n", encoding="utf-8")
    _commit(other, "conflicting remote")
    _git(other, "push", "-q", "origin", "HEAD:main")

    comments: list[tuple[str, str]] = []

    def commenter(pr_number: str, body: str) -> int:
        comments.append((pr_number, body))
        return 0

    runner = PushHookRunner(lambda _n: pytest.fail("冲突时不应 push"))
    logs: list[str] = []
    rc = rebase_and_push(
        "main",
        pr_number="",
        max_attempts=2,
        runner=runner,
        commenter=commenter,
        cwd=work,
        out=logs.append,
    )

    assert rc == 1
    assert runner.pushes == 0
    assert comments == []
    assert any(
        CONFLICT_COMMENT_MARKER in line and "f.txt" in line for line in logs
    )
    assert any("未提供 PR 编号" in line for line in logs)
    assert _git(work, "status", "--porcelain").stdout.strip() == ""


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


def test_main_invalid_max_retries_falls_back_to_default_attempts() -> None:
    """``MAX_PUSH_RETRIES=0`` 时 main() 仍按默认 2 次尝试，而不是 1 次或 0 次。"""
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = list(command)
        calls.append(materialized)
        if materialized[:2] in (["git", "fetch"], ["git", "rebase"]):
            return completed()
        if materialized[:3] == ["git", "status", "--porcelain"]:
            return completed()
        if materialized[:2] == ["git", "push"]:
            return completed(
                returncode=1,
                stderr="! [rejected] HEAD -> main (non-fast-forward)",
            )
        raise AssertionError(f"不应执行：{materialized}")

    logs: list[str] = []
    rc = main(
        environ={
            "HEAD_REF": "main",
            "PR_NUM": "65",
            "MAX_PUSH_RETRIES": "0",
        },
        runner=fake_run,
        out=logs.append,
    )

    pushes = [call for call in calls if call[:2] == ["git", "push"]]
    assert rc == 1
    assert len(pushes) == DEFAULT_MAX_PUSH_RETRIES
    assert any(f"最多 {DEFAULT_MAX_PUSH_RETRIES} 次" in line for line in logs)


def test_default_retries_means_two_push_attempts() -> None:
    """QA P2-3：默认值 2 是总尝试次数，即首推 1 次 + 重试 1 次。"""
    pushes: list[list[str]] = []

    def fake_runner(command, **kwargs):
        materialized = list(command)
        if materialized[:2] in (["git", "fetch"], ["git", "rebase"]):
            return completed()
        if materialized[:3] == ["git", "status", "--porcelain"]:
            return completed()
        if materialized[:2] == ["git", "push"]:
            pushes.append(materialized)
            return completed(
                returncode=1,
                stderr="! [rejected] HEAD -> main (non-fast-forward)",
            )
        raise AssertionError(f"不应执行：{materialized}")

    logs: list[str] = []
    rc = main(
        environ={"HEAD_REF": "main", "PR_NUM": "65"},
        runner=fake_runner,
        out=logs.append,
    )

    assert rc == 1
    assert len(pushes) == 2
    assert any("连续 2 次" in line for line in logs)


def test_script_wrapper_reexports_engine() -> None:
    sys.path.insert(0, str(ROOT))
    try:
        from scripts import rework_push as wrapper
    finally:
        sys.path.pop(0)
    assert wrapper.rebase_and_push is rebase_and_push
    assert wrapper.CONFLICT_COMMENT_MARKER == CONFLICT_COMMENT_MARKER
