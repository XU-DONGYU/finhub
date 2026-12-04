"""QA P3 回归：三类返工意见并存时，按类型各取最新一条且全部进入 prompt。

对应 QA 要求的 ``tests/workflows/test_agent_dev_rework.py``。QA 用例 A：
依次评论 ``[QA-REVIEW]`` / ``[SEC-AUDIT]`` / ``[CI-FAILED]`` 后，返工 prompt
必须同时包含三条内容，而不是只保留时间最晚的 CI 失败。
"""
from __future__ import annotations

from finhub.ci.lifecycle import (
    CI_FAILED_MARKER,
    QA_REVIEW_MARKER,
    REWORK_MARKERS,
    SEC_AUDIT_MARKER,
    collect_rework_context,
    format_rework_context,
    latest_comment,
)

QA = f"{QA_REVIEW_MARKER}\n请补充 T+1 边界测试"
SEC = f"{SEC_AUDIT_MARKER}\n请修复 SQL 注入"
CI = f"{CI_FAILED_MARKER}\ngate 失败：Build & QA Coverage"


def test_three_marker_types_all_survive_aggregation() -> None:
    """QA 用例 A：三类并存时三条内容都出现。"""
    context = collect_rework_context([QA, SEC, CI])
    assert "请补充 T+1 边界测试" in context
    assert "请修复 SQL 注入" in context
    assert "gate 失败：Build & QA Coverage" in context
    # 顺序固定为 QA -> Security -> CI，便于人工比对。
    assert context.index("请补充 T+1 边界测试") < context.index("请修复 SQL 注入")
    assert context.index("请修复 SQL 注入") < context.index("gate 失败")


def test_latest_per_type_wins_not_latest_overall() -> None:
    """后到的 CI 失败不能让更早的 QA 意见消失；同类型只取最新。"""
    old_qa = f"{QA_REVIEW_MARKER}\nQA-OLD"
    new_qa = f"{QA_REVIEW_MARKER}\nQA-NEW"
    new_ci = f"{CI_FAILED_MARKER}\nCI-NEW"
    context = collect_rework_context([old_qa, SEC, new_ci, new_qa])
    assert "QA-NEW" in context
    assert "QA-OLD" not in context
    assert "请修复 SQL 注入" in context
    assert "CI-NEW" in context


def test_duplicate_marker_types_keep_latest_only() -> None:
    first = f"{CI_FAILED_MARKER}\nfirst"
    second = f"{CI_FAILED_MARKER}\nsecond"
    context = collect_rework_context([first, second])
    assert context == second
    assert "first" not in context


def test_comment_with_multiple_markers_is_not_duplicated() -> None:
    combined = f"{QA_REVIEW_MARKER}\n{CI_FAILED_MARKER}\n同一条评论含两个标记"
    context = collect_rework_context([combined])
    assert context.count("同一条评论含两个标记") == 1


def test_no_markers_returns_empty_context() -> None:
    assert collect_rework_context(["普通评论", "LGTM"]) == ""
    assert format_rework_context(["普通评论"]) == ""


def test_format_rework_context_adds_prompt_header() -> None:
    block = format_rework_context([QA, SEC, CI])
    assert block.startswith("=== 最新 QA / 安全审计 / CI 失败意见 ===")
    for text in ("请补充 T+1 边界测试", "请修复 SQL 注入", "gate 失败"):
        assert text in block


def test_prompt_assembly_contains_all_three_reviews() -> None:
    """模拟 agent-dev-rework 的 prompt 拼接，锁定三份意见都喂给 dsh。"""
    prompt = "\n".join(
        [
            "请根据上述审查或 CI 失败意见直接修改当前分支的 src/、tests/ 与 docs/technical/。",
            format_rework_context([QA, SEC, CI]),
        ]
    )
    for text in ("请补充 T+1 边界测试", "请修复 SQL 注入", "gate 失败"):
        assert text in prompt


def test_latest_comment_returns_empty_when_marker_absent() -> None:
    assert latest_comment([QA], SEC_AUDIT_MARKER) == ""
    assert latest_comment([], QA_REVIEW_MARKER) == ""


def test_rework_markers_are_exact_and_ordered() -> None:
    assert REWORK_MARKERS == (QA_REVIEW_MARKER, SEC_AUDIT_MARKER, CI_FAILED_MARKER)


class _FakeCommentsGh:
    def __init__(self, bodies: list[str]) -> None:
        import subprocess

        self._subprocess = subprocess
        self.calls: list[list[str]] = []
        self._bodies = bodies

    def __call__(self, args: list[str], **_kwargs: object):
        import json

        self.calls.append(list(args))
        stdout = ""
        if args[1:3] == ["pr", "view"]:
            stdout = json.dumps({"comments": [{"body": body} for body in self._bodies]})
        return self._subprocess.CompletedProcess(list(args), 0, stdout=stdout, stderr="")


def test_rework_context_cli_outputs_all_three_reviews() -> None:
    from finhub.ci.lifecycle import run_rework_context

    gh = _FakeCommentsGh([QA, SEC, CI])
    out: list[str] = []
    code = run_rework_context(
        repo="owner/repo",
        pr_number="89",
        runner=gh,
        out=out.append,
        err=lambda _line: None,
    )
    assert code == 0
    rendered = "\n".join(out)
    assert "请补充 T+1 边界测试" in rendered
    assert "请修复 SQL 注入" in rendered
    assert "gate 失败" in rendered


def test_rework_context_cli_returns_three_when_no_markers() -> None:
    from finhub.ci.lifecycle import run_rework_context

    gh = _FakeCommentsGh(["LGTM", "普通评论"])
    out: list[str] = []
    err: list[str] = []
    code = run_rework_context(
        repo="owner/repo",
        pr_number="89",
        runner=gh,
        out=out.append,
        err=err.append,
    )
    assert code == 3
    assert out == []
    assert any("[SKIP]" in line for line in err)


def test_rework_context_cli_rejects_invalid_pr_without_gh() -> None:
    from finhub.ci.lifecycle import run_rework_context

    gh = _FakeCommentsGh([QA])
    code = run_rework_context(
        repo="owner/repo",
        pr_number="../../etc/passwd",
        runner=gh,
        out=lambda _line: None,
        err=lambda _line: None,
    )
    assert code == 2
    assert gh.calls == []
