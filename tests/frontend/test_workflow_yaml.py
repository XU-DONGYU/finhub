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


def test_if_condition_does_not_gate_on_merger_identity() -> None:
    """P0-1：``github.actor`` 是点 Merge 的人，不是 PR 作者。

    仓库宪法禁止开发 Agent 修改 ``.github/workflows/``，因此该条件目前由
    维护者修复；在修复前用 xfail 明确标记，避免把已知缺陷伪装成通过。
    """
    text = _text()
    if ACTOR_GATE in text:
        pytest.xfail(
            "P0-1 待维护者修复：.github/workflows/ 受保护，需删除 "
            f"`{ACTOR_GATE}` 或改用 github.event.pull_request.merged_by"
        )
    assert ACTOR_GATE not in text
