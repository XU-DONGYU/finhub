"""开发 Agent 行为契约：静态断言 + rebase 冲突解决的可执行样例。

对应 PR #67 QA 打回意见：

* P0：提示词必须给出「保留双方有效改动」的可验证标准。本文件除了断言关键字，
  还用临时 git 仓库真实制造一次 rebase 冲突，验证按契约解决后：
  双方改动都在、无冲突标记、无未合并文件、工作区干净。
* P1：涉及 ``backtest5m`` / ``sources`` 时必须额外运行并发锁与 429 退避用例。
* P2：提交前必须覆盖一字板 / T+1 / 停牌 / 滑点 / 止损边界用例。

测试只读 `.agents/prompts/dev.md` 与 `docs/technical/`，不依赖网络、数据库或
项目运行期配置，属于纯离线契约测试。
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROMPT = ROOT / ".agents" / "prompts" / "dev.md"
WORKFLOW_DOC = ROOT / "docs" / "technical" / "DEV_WORKFLOW.md"
ARCHITECTURE = ROOT / "docs" / "technical" / "ARCHITECTURE.md"

#: 提示词里必须点名、且必须真实存在的回归测试文件。
REFERENCED_TESTS = (
    "tests/integration/test_backtest5m_locks.py",
    "tests/unit/test_backoff.py",
    "tests/test_backtest5m_rules.py",
)


def _prompt() -> str:
    assert PROMPT.is_file(), f"缺少开发 Agent 提示词：{PROMPT}"
    return PROMPT.read_text(encoding="utf-8")


def test_workflow_doc_exists_and_is_linked_from_architecture() -> None:
    assert WORKFLOW_DOC.is_file(), f"缺少开发流程文档：{WORKFLOW_DOC}"
    architecture = ARCHITECTURE.read_text(encoding="utf-8")
    assert "[DEV_WORKFLOW.md]" in architecture
    workflow = WORKFLOW_DOC.read_text(encoding="utf-8")
    for needle in (
        "test_prompt_contract.py",
        "test_backtest5m_locks.py",
        "test_backoff.py",
        "test_rebase_conflict_resolution_keeps_both_sides",
        "Closes #<id>",
    ):
        assert needle in workflow, f"DEV_WORKFLOW.md 缺少契约说明：{needle}"


@pytest.mark.parametrize(
    "needle",
    [
        "git fetch origin main && git rebase origin/main",
        "CONFLICTING",
        "git diff --name-only --diff-filter=U",
        "git diff --check",
        "保留双方有效改动",
        "禁止粗暴覆盖",
        "git push --force-with-lease",
        "lease 过期",
        "禁止改用 `--force`",
        "不得覆盖他人",
        "Closes #<id>",
        "docs/technical/",
    ],
)
def test_prompt_contains_p0_contract_clause(needle: str) -> None:
    assert needle in _prompt(), f"dev.md 缺少 P0 契约条款：{needle}"


@pytest.mark.parametrize(
    "needle",
    [
        "backtest5m",
        "sources",
        "并发锁",
        "429",
        "Retry-After",
        "tests/integration/test_backtest5m_locks.py",
        "tests/unit/test_backoff.py",
    ],
)
def test_prompt_contains_p1_concurrency_clause(needle: str) -> None:
    assert needle in _prompt(), f"dev.md 缺少 P1 并发/限流条款：{needle}"


@pytest.mark.parametrize(
    "needle",
    ["一字板", "T+1", "停牌", "滑点", "止损", "tests/test_backtest5m_rules.py"],
)
def test_prompt_contains_p2_boundary_clause(needle: str) -> None:
    assert needle in _prompt(), f"dev.md 缺少 P2 边界用例条款：{needle}"


def test_prompt_documents_exact_verification_commands() -> None:
    text = _prompt()
    for command in (
        "python -m compileall -q src tests",
        "python -m pytest -q",
        "python -m pytest -q tests/integration/test_backtest5m_locks.py",
        "python -m pytest -q tests/unit/test_backoff.py",
        "python -m pytest -q tests/test_backtest5m_rules.py",
    ):
        assert command in text, f"dev.md 缺少可复制的验证命令：{command}"


@pytest.mark.parametrize("relative_path", REFERENCED_TESTS)
def test_referenced_regression_test_exists(relative_path: str) -> None:
    assert (ROOT / relative_path).is_file(), f"提示词引用了不存在的测试：{relative_path}"
    assert relative_path in _prompt(), f"提示词未引用回归测试：{relative_path}"


def _run_git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """在临时仓库执行 git，固定身份/编辑器，避免受宿主机全局配置影响。"""
    env = os.environ.copy()
    env.update(
        {
            "GIT_AUTHOR_NAME": "finhub-test",
            "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "finhub-test",
            "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_EDITOR": "true",
        }
    )
    result = subprocess.run(
        ["git", "-C", str(repo), *args],
        text=True,
        capture_output=True,
        env=env,
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} 失败（退出码 {result.returncode}）：\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def _commit(repo: Path, message: str) -> None:
    _run_git(repo, "add", "-A")
    _run_git(repo, "commit", "-qm", message)


def test_rebase_conflict_resolution_keeps_both_sides(tmp_path: Path) -> None:
    """P0 可执行样例：冲突解决后双方有效改动都保留，且验证项全绿。

    样例不是「用 --ours/--theirs 整文件覆盖」，而是把双方对同一行的修改合并为
    一行，并保留双方各自新增的内容；这正是 dev.md 要求的「保留双方有效改动，
    禁止粗暴覆盖」。
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _run_git(repo, "init", "-q", "-b", "main")
    _run_git(repo, "config", "user.name", "finhub-test")
    _run_git(repo, "config", "user.email", "test@example.invalid")
    _run_git(repo, "config", "commit.gpgsign", "false")

    target = repo / "rules.md"
    target.write_text("shared: base\n", encoding="utf-8")
    _commit(repo, "base")

    # feature 分支：改共享行，并新增 feature-only。
    _run_git(repo, "checkout", "-q", "-b", "feature")
    target.write_text("shared: feature\nfeature-only\n", encoding="utf-8")
    _commit(repo, "feature change")

    # main 分支：改同一行，并新增 main-only。
    _run_git(repo, "checkout", "-q", "main")
    target.write_text("shared: main\nmain-only\n", encoding="utf-8")
    _commit(repo, "main change")

    _run_git(repo, "checkout", "-q", "feature")
    conflict = _run_git(repo, "rebase", "main", check=False)
    assert conflict.returncode != 0, "样例没有制造出 rebase 冲突，测试失效"

    unmerged = _run_git(repo, "diff", "--name-only", "--diff-filter=U")
    assert unmerged.stdout.splitlines() == ["rules.md"]
    assert "<<<<<<<" in target.read_text(encoding="utf-8")

    # 契约要求的解决方式：合并双方对共享行的修改，并保留双方新增内容。
    target.write_text(
        "shared: main + feature\nmain-only\nfeature-only\n", encoding="utf-8"
    )
    _run_git(repo, "add", "rules.md")
    _run_git(repo, "-c", "core.editor=true", "rebase", "--continue")

    # 契约里的可验证标准，逐条断言。
    assert _run_git(repo, "diff", "--name-only", "--diff-filter=U").stdout == ""
    assert _run_git(repo, "diff", "--check").stdout == ""
    assert _run_git(repo, "status", "--porcelain").stdout == ""
    final = target.read_text(encoding="utf-8")
    assert "shared: main + feature" in final
    assert "main-only" in final
    assert "feature-only" in final
    assert not re.search(r"^(<<<<<<<|=======|>>>>>>>)", final, re.MULTILINE)
