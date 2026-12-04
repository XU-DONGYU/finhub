"""QA PR #69：release workflow 静态契约（B1/B3/B4/B5）。

``.github/workflows/`` 受 ``AGENTS.md`` §1 与 ``.github/CODEOWNERS`` 保护，
开发 Agent **不修改**。因此这里的 B1/B3/B4/B5 断言分两类：

* **passing**：workflow 现有的触发/权限/并发/防递归门禁，以及文档必须如实
  写明“生产尚未接线、模块测试不代表已修复”；
* **xfail（非 strict）**：QA 要求的目标形态——用
  ``gh api .../commits/<sha>/pulls`` 取 PR、push 失败 ``exit 1``、打 tag 前
  ``git rev-parse`` 存在性检查、去掉 ``[skip ci]``、提供 ``workflow_dispatch``
  dry-run。维护者按 ``docs/technical/RELEASE-VERSIONING.md`` 接线后这些用例
  会从 xfail 变成 xpass，提示回来收紧断言；在接线前它们是**已知缺陷的可执行
  说明书**，不是假通过。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "release-version.yml"
DOC = ROOT / "docs" / "technical" / "RELEASE-VERSIONING.md"
MODULE = ROOT / "src" / "finhub" / "ci" / "release_version.py"
SCRIPT = ROOT / "scripts" / "compute_next_version.py"

WIRING_REASON = (
    "尚未接线：.github/workflows/ 受保护，开发 Agent 不修改；"
    "维护者按 docs/technical/RELEASE-VERSIONING.md 接线后此断言应转绿"
)


def _workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 现有结构（passing）
# ---------------------------------------------------------------------------
def test_workflow_exists_and_runs_on_main_push() -> None:
    text = _workflow_text()
    assert "name: Auto SemVer Release" in text
    assert "push:" in text
    assert "branches:" in text
    assert "- main" in text


def test_workflow_permissions_are_minimal_for_release() -> None:
    text = _workflow_text()
    assert "permissions:" in text
    assert "contents: write" in text
    assert "pull-requests: read" in text


def test_workflow_has_release_concurrency_and_recursion_guard() -> None:
    text = _workflow_text()
    assert "group: release-version" in text
    assert "cancel-in-progress: false" in text
    # GitHub Actions 的 job 级 if 已用发布提交前缀防递归，这是 [skip ci] 之外
    # 真正生效的护栏。
    assert "startsWith(github.event.head_commit.message, 'chore(release):')" in text


# ---------------------------------------------------------------------------
# 模块侧约束（passing）：修复逻辑必须在可测模块里，而不是继续堆在 YAML
# ---------------------------------------------------------------------------
def test_module_uses_only_stdlib() -> None:
    source = MODULE.read_text(encoding="utf-8")
    forbidden = ("import requests", "import subprocess", "from finhub.core", "from finhub.services")
    for token in forbidden:
        assert token not in source, f"release_version 不应依赖 {token}"


def test_cli_wrapper_delegates_to_module() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    assert "from finhub.ci.release_version import" in source
    assert "raise SystemExit(main(sys.argv[1:]))" in source


# ---------------------------------------------------------------------------
# QA 目标形态（xfail，等维护者接线）
# ---------------------------------------------------------------------------
@pytest.mark.xfail(reason=f"B1 {WIRING_REASON}", strict=False)
def test_b1_workflow_uses_commit_pulls_api_not_search() -> None:
    """B1：``gh pr list --search <sha>`` 恒返回空，必须走 commits/<sha>/pulls。"""
    text = _workflow_text()
    assert re.search(r"gh api\s+[\"']?repos/\$\{?GITHUB_REPOSITORY\}?/commits/", text)
    assert "/pulls" in text
    assert "gh pr list" not in text


@pytest.mark.xfail(reason=f"B3 {WIRING_REASON}", strict=False)
def test_b3_push_failure_is_fatal() -> None:
    """B3：push main 失败必须 ``exit 1``，不能只 echo 后继续打 tag。"""
    text = _workflow_text()
    assert "仅保留 tag" not in text
    assert "exit 1" in text


@pytest.mark.xfail(reason=f"B4 {WIRING_REASON}", strict=False)
def test_b4_tag_existence_check_precedes_tag_creation() -> None:
    """B4：``git tag`` 前必须 ``git rev-parse -q --verify refs/tags/<tag>``。"""
    text = _workflow_text()
    assert "rev-parse" in text
    assert "refs/tags/" in text
    assert text.index("rev-parse") < text.index("git tag -a")


@pytest.mark.xfail(reason=f"B5 {WIRING_REASON}", strict=False)
def test_b5_workflow_does_not_rely_on_skip_ci() -> None:
    """B5：GitHub Actions 不识别 ``[skip ci]``，不要用注释/提交信息误导。"""
    assert "[skip ci]" not in _workflow_text()


@pytest.mark.xfail(reason=f"dry-run {WIRING_REASON}", strict=False)
def test_workflow_dispatch_dry_run_input() -> None:
    text = _workflow_text()
    assert "workflow_dispatch:" in text
    assert "dry_run" in text


# ---------------------------------------------------------------------------
# 文档同步（passing）：必须如实说明“未接线”，不能把模块测试当生产已修复
# ---------------------------------------------------------------------------
def test_release_doc_exists_and_maps_qa_scenarios() -> None:
    text = DOC.read_text(encoding="utf-8")
    for token in ("R1", "R2", "R3", "R4", "R5", "B1", "B2", "B3", "B4", "B5"):
        assert token in text, f"RELEASE-VERSIONING.md 缺少 QA 场景 {token}"


def test_docs_state_wiring_is_pending_not_claimed_fixed() -> None:
    text = DOC.read_text(encoding="utf-8")
    for token in ("尚未接线", "维护者", "不代表生产已修复", "AGENTS.md"):
        assert token in text, f"文档必须如实写明未接线：缺少 {token}"


def test_docs_contain_maintainer_wiring_snippet() -> None:
    text = DOC.read_text(encoding="utf-8")
    assert 'gh api "repos/${GITHUB_REPOSITORY}/commits/${HEAD_SHA}/pulls"' in text
    assert "python3 scripts/compute_next_version.py" in text
    assert "git rev-parse -q --verify" in text
