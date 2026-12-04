"""前端/CI 静态断言：close-linked-issues 工作流的最小权限与 PR #47 接线回归。

不依赖 PyYAML（dev extra 未声明），只做文本级断言，避免 CI 额外安装依赖。
"""
from __future__ import annotations

from pathlib import Path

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

    PR #47 已移除该门禁，改为同仓库 head 校验；越权关闭风险由脚本侧
    ``authorize_close``（owner / auto-close label）兜底。此处必须是硬断言：
    若维护者重新加回 actor 门禁，测试应 FAIL 而不是 xfail 假通过。
    """
    text = _text()
    assert ACTOR_GATE not in text, f"workflow 重新引入了 {ACTOR_GATE} 门禁"


def test_same_repo_head_gate_is_present() -> None:
    text = _text()
    assert (
        "github.event.pull_request.head.repo.full_name == github.repository" in text
    )


def test_same_repo_head_gate_is_in_job_if_condition() -> None:
    """门禁必须出现在 ``if:`` 条件行，而不是注释/说明文字里。"""
    if_lines = [
        line.strip()
        for line in _text().splitlines()
        if line.strip().startswith("if:")
    ]
    assert any(
        "github.event.pull_request.head.repo.full_name == github.repository" in line
        for line in if_lines
    ), "同仓库 head 门禁不在 job 的 if 条件中"


def test_workflow_executes_checked_in_script() -> None:
    text = _text()
    assert "actions/checkout@v4" in text
    assert "python3 scripts/close_linked_issues.py" in text
    assert "contents: read" in text
