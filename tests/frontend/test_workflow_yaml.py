"""前端/CI 静态断言：close-linked-issues 工作流的最小权限与 P0-1 回归。

不依赖 PyYAML（dev extra 未声明），只做文本级断言，避免 CI 额外安装依赖。
"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "close-linked-issues.yml"
ACTOR_GATE = "github.actor == github.repository_owner"


def _text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_workflow_exists_and_triggers_on_merged_pr() -> None:
    text = _text()
    assert "pull_request:" in text
    assert "types: [closed]" in text
    assert "branches: [ main ]" in text
    assert "github.event.pull_request.merged == true" in text


def test_permissions_include_issues_write() -> None:
    text = _text()
    assert "permissions:" in text
    assert "issues: write" in text


@pytest.mark.xfail(
    strict=True,
    reason=(
        "P0-1 阻塞：.github/workflows/ 受保护，需维护者删除 "
        f"`{ACTOR_GATE}` 或改用 github.event.pull_request.merged_by。"
        "strict=True 保证修复后本标记会 XPASS 报警，提醒同步解除 xfail。"
    ),
)
def test_if_condition_does_not_gate_on_merger_identity() -> None:
    """P0-1：``github.actor`` 是点 Merge 的人，不是 PR 作者。

    仓库宪法禁止开发 Agent 修改 ``.github/workflows/``，因此该条件目前由
    维护者修复。这里用 ``xfail(strict=True)``：缺陷存在时预期失败，维护者
    意外修复后 XPASS 会让测试失败，必须回来解除标记，避免“修好了也没人知道”。
    """
    assert ACTOR_GATE not in _text()
