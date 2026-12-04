"""自动返工/审查工作流的安全护栏静态断言。

对应安全审计 #27/#28 的可测性缺口：自动返工只处理本仓库分支、拒绝外部
fork、在 push 前拦截 ``.github/`` 与 ``AGENTS.md`` 改动，且最多 3 轮后熔断。

测试只读取 workflow 文本，不执行 workflow，也不修改 ``.github/``。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
REWORK_WORKFLOW = WORKFLOWS / "agent-dev-rework.yml"


@pytest.fixture(scope="module")
def rework_text() -> str:
    assert REWORK_WORKFLOW.is_file(), f"缺少自动返工工作流: {REWORK_WORKFLOW}"
    return REWORK_WORKFLOW.read_text(encoding="utf-8")


def test_rework_is_owner_triggered_and_rejects_external_forks(rework_text: str) -> None:
    """只允许仓库主人触发；外部 fork 在 checkout/push 之前直接退出。"""
    assert "if: github.actor == github.repository_owner" in rework_text

    push = rework_text.index("git push origin")
    fork_check = rework_text.index('HEAD_OWNER="$(gh pr view')
    assert fork_check < push, "fork 检查必须发生在 push 之前"

    fork_block = rework_text[fork_check:push]
    assert "headRepositoryOwner" in fork_block
    assert '"${HEAD_OWNER}" != "${{ github.repository_owner }}"' in fork_block
    assert "禁止自动推代码" in fork_block
    assert "exit 0" in fork_block, "命中外部 fork 时必须跳过，而不是继续推送"


def test_rework_blocks_protected_files_before_commit(rework_text: str) -> None:
    """push 前检查工作区，禁止修改 .github/ 与 AGENTS.md。"""
    guard = rework_text.index("if git status --porcelain | awk")
    commit = rework_text.index("git commit -m")
    push = rework_text.index("git push origin")
    assert guard < commit < push, "保护路径检查必须在 commit/push 之前"

    guard_block = rework_text[guard:commit]
    assert ".github/" in guard_block
    assert r"AGENTS\.md" in guard_block
    assert "exit 1" in guard_block, "命中受保护路径时必须让 job 失败"


def test_rework_caps_rounds_at_three_and_escalates(rework_text: str) -> None:
    """自动返工最多 3 轮；达到上限贴 needs-human-decision 并停止。"""
    caps = re.findall(r"MAX_FIX_ROUNDS:\s*'([^']+)'", rework_text)
    assert caps, "未声明 MAX_FIX_ROUNDS"
    assert set(caps) == {"3"}, "自动返工轮次上限必须保持为 3"

    rounds_check = rework_text.index(
        '[ "${REWORK_ROUNDS}" -ge "${MAX_FIX_ROUNDS}" ]'
    )
    assert rounds_check < rework_text.index("npx --yes"), "轮次检查应在运行 dsh 之前"

    breaker_block = rework_text[rounds_check:]
    assert "needs-human-decision" in breaker_block
    assert "熔断" in breaker_block
    assert "exit 0" in breaker_block


@pytest.mark.parametrize(
    "workflow_name",
    ["agent-dev-rework.yml", "agent-qa.yml", "agent-security.yml"],
)
def test_agent_workflows_share_the_three_round_circuit_breaker(workflow_name: str) -> None:
    """返工、QA、安全审计使用同一 3 轮熔断阈值，避免任一环节无限重试。"""
    workflow = WORKFLOWS / workflow_name
    assert workflow.is_file(), f"缺少工作流: {workflow}"
    text = workflow.read_text(encoding="utf-8")
    caps = re.findall(r"MAX_FIX_ROUNDS:\s*'([^']+)'", text)
    assert caps and set(caps) == {"3"}
    assert "needs-human-decision" in text
