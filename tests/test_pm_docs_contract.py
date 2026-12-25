"""Docs-as-Code 契约：PM 对账可测性与 #79 技术手册口径。

这些用例不访问网络，只读仓库内文档；目的是让「文档已同步」也有可复跑的
`tests/...::test_...` 证据，而不是只靠人工 review。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tools.pm.issue_lint import lint_issue_body
from tools.pm.triage import (
    AcceptanceEvidence,
    ClosureKind,
    can_close_feedback,
    dev_dispatch_allowed,
    doc_pr_closes_feedback,
)

ROOT = Path(__file__).resolve().parents[1]
PRODUCT = ROOT / "docs" / "product"
TECHNICAL = ROOT / "docs" / "technical"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_backlog_uses_live_recheck_command_and_timestamp():
    text = _read(PRODUCT / "BACKLOG.md")
    assert "gh issue list --state open" in text
    assert "ready-for-dev" in text
    # 只校验时间戳格式与「禁止写死 open=0」约束，不校验新鲜度：
    # BACKLOG 每次复核都会更新时间，校验时效会让 CI 因时间漂移 flaky。
    assert re.search(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", text)
    assert "open Issues：**0**" not in text
    assert "禁止写死 `open=0`" in text


def test_roadmap_55_has_replayable_test_evidence():
    text = _read(PRODUCT / "ROADMAP.md")
    lines = text.splitlines()
    index = next((i for i, line in enumerate(lines) if "#55" in line), None)
    assert index is not None, "ROADMAP 缺少 #55 条目"
    evidence = "\n".join(lines[index : index + 6])
    assert "[x]" in evidence
    assert "tests/" in evidence
    assert "::test_" in evidence


def test_pm_prompt_requires_coverage_gap_and_test_evidence_before_auto_close():
    text = _read(ROOT / ".agents" / "prompts" / "pm.md")
    assert "现有测试覆盖" in text
    assert "测试缺口" in text
    assert "所有 `user-feedback` 必须经 PM 裁决，禁止直接交由开发" in text
    assert "直接关闭该原 Issue" in text
    assert "自己新建独立的开发 Issue" in text
    assert "立即关闭该虚拟用户 Issue" in text
    assert "严禁直接给 `user-feedback` Issue 打 `ready-for-dev` 转开发" in text

    # 新流程不得为「立即关闭」放宽验收证据：关闭门槛必须逐 AC 留证。
    assert "关闭门槛（硬约束）" in text
    assert "每条 AC 须指向自动化测试" in text
    assert "tests/...::test_..." in text
    assert "人工：" in text
    assert "缺测试证据时保留 `OPEN`" in text
    assert "禁止仅凭文档或口头结论关闭" in text
    assert "无测试证据不得以「已实现」关闭" in text
    assert "必须写明被重复的 `#<issue_id>`" in text
    assert "未写 `Closes` 的文档 PR 不得作为关闭原反馈单的依据" in text
    assert "该关闭仅为「已裁决转交」" in text


def _workflow_if_condition() -> str:
    """读取 agent-dev.yml 的 job-level ``if`` 条件（只读，不修改受保护文件）。"""
    lines = _read(ROOT / ".github" / "workflows" / "agent-dev.yml").splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "if: >-")
    parts: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() and not line.startswith("      "):
            break
        parts.append(line.strip())
    condition = " ".join(part for part in parts if part)
    assert condition, "agent-dev.yml 缺少 dev-implement 的 if 条件"
    return condition


_ALLOWED_CONDITION_NAMES = frozenset(
    {
        "_contains",
        "actor",
        "event_name",
        "action",
        "labels",
        "label_name",
        "and",
        "or",
        "not",
    }
)
_ALLOWED_CONDITION_LITERALS = frozenset(
    {
        "XU-DONGYU",
        "user-feedback",
        "needs-arch",
        "workflow_dispatch",
        "opened",
        "labeled",
        "ready-for-dev",
    }
)
_ALLOWED_CONDITION_CHARS = re.compile(r"[A-Za-z0-9_\s.,()!=<>&|'\-]+")


def _assert_condition_translation_is_whitelisted(expression: str) -> None:
    """拒绝翻译后仍含未映射语法，避免 ``eval`` 静默失真或执行任意表达式。"""
    if not _ALLOWED_CONDITION_CHARS.fullmatch(expression):
        raise AssertionError(f"workflow 条件含未映射字符：{expression!r}")

    without_literals = re.sub(r"'[^'\n]*'", "''", expression)
    unexpected_names = (
        set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", without_literals))
        - _ALLOWED_CONDITION_NAMES
    )
    if unexpected_names:
        raise AssertionError(f"workflow 条件含未映射标识符：{sorted(unexpected_names)}")

    unexpected_literals = (
        set(re.findall(r"'([^'\n]*)'", expression)) - _ALLOWED_CONDITION_LITERALS
    )
    if unexpected_literals:
        raise AssertionError(f"workflow 条件含未映射字面量：{sorted(unexpected_literals)}")


def _eval_workflow_condition(condition: str, **event: object) -> bool:
    """把 GitHub Actions 的 ``if`` 子集翻译成 Python，验证 YAML 的真实分支。"""
    expression = condition
    for source, target in (
        ("github.event.issue.labels.*.name", "labels"),
        ("github.event.label.name", "label_name"),
        ("github.event.action", "action"),
        ("github.event_name", "event_name"),
        ("github.actor", "actor"),
        ("contains(", "_contains("),
        ("&&", " and "),
        ("||", " or "),
    ):
        expression = expression.replace(source, target)
    expression = re.sub(r"!(?!=)", " not ", expression)
    _assert_condition_translation_is_whitelisted(expression)

    namespace = {
        "_contains": lambda values, item: item in (values or ()),
        "actor": event.get("actor", ""),
        "event_name": event.get("event_name", ""),
        "action": event.get("action", ""),
        "labels": tuple(event.get("labels") or ()),
        "label_name": event.get("label_name", ""),
    }
    return bool(eval(expression, {"__builtins__": {}}, namespace))


_DEV_DISPATCH_CASES = [
    # opened 分支：PM 新建的开发单可触发，虚拟用户反馈单绝不可触发。
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "opened",
            "labels": ("ready-for-dev",),
        },
        True,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "opened",
            "labels": ("user-feedback",),
        },
        False,
    ),
    # 误给 user-feedback 打 ready-for-dev：opened / labeled 两个分支都必须拦截。
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "opened",
            "labels": ("user-feedback", "ready-for-dev"),
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "labeled",
            "labels": ("ready-for-dev",),
            "label_name": "ready-for-dev",
        },
        True,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "labeled",
            "labels": ("user-feedback", "ready-for-dev"),
            "label_name": "ready-for-dev",
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "labeled",
            "labels": ("bug",),
            "label_name": "bug",
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "workflow_dispatch",
        },
        True,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "workflow_dispatch",
            "labels": ("user-feedback",),
        },
        False,
    ),
    (
        {
            "actor": "someone-else",
            "event_name": "issues",
            "action": "opened",
            "labels": ("ready-for-dev",),
        },
        False,
    ),
    # needs-arch 架构门禁单：opened / labeled / workflow_dispatch 均不得在未移除前派单给 Dev。
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "opened",
            "labels": ("needs-arch",),
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "opened",
            "labels": ("needs-arch", "ready-for-dev"),
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "issues",
            "action": "labeled",
            "labels": ("needs-arch", "ready-for-dev"),
            "label_name": "ready-for-dev",
        },
        False,
    ),
    (
        {
            "actor": "XU-DONGYU",
            "event_name": "workflow_dispatch",
            "labels": ("needs-arch",),
        },
        False,
    ),
]


@pytest.mark.parametrize(("event", "expected"), _DEV_DISPATCH_CASES)
def test_dev_dispatch_gate_excludes_user_feedback_for_opened_and_labeled(
    event, expected
):
    """策略函数与 YAML 真实条件必须同时覆盖 opened / labeled 两分支。"""
    condition = _workflow_if_condition()

    assert dev_dispatch_allowed(**event) is expected
    assert _eval_workflow_condition(condition, **event) is expected


def test_workflow_condition_keeps_user_feedback_exclusion_global():
    condition = _workflow_if_condition()
    exclusion = "!contains(github.event.issue.labels.*.name, 'user-feedback')"

    assert exclusion in condition
    # 排除条件必须在事件分支之前，不能只在 opened 分支内生效。
    assert condition.index(exclusion) < condition.index(
        "github.event_name == 'workflow_dispatch'"
    )
    assert "github.event.action == 'opened'" in condition
    assert (
        "github.event.action == 'labeled' && github.event.label.name == 'ready-for-dev'"
        in condition
    )


def test_workflow_condition_evaluator_rejects_unmapped_syntax():
    """翻译后只允许白名单 token，未映射语法必须显式失败而不是静默失真。"""
    with pytest.raises(AssertionError, match="未映射"):
        _eval_workflow_condition(
            "github.actor == 'XU-DONGYU' && __import__('os').system('id')"
        )
    with pytest.raises(AssertionError, match="未映射"):
        _eval_workflow_condition("github.actor == 'someone-else'")


def test_dev_dispatch_gate_handles_missing_labels_and_empty_label_name():
    """``labels`` 缺失/null、``labeled`` 但 label 名为空都不得误派单。"""
    assert (
        dev_dispatch_allowed(
            actor="XU-DONGYU",
            event_name="issues",
            action="labeled",
            labels=None,
            label_name="ready-for-dev",
        )
        is True
    )
    assert (
        dev_dispatch_allowed(
            actor="XU-DONGYU",
            event_name="issues",
            action="labeled",
            labels=None,
            label_name="",
        )
        is False
    )
    assert (
        dev_dispatch_allowed(
            actor="XU-DONGYU",
            event_name="issues",
            action="labeled",
            labels=(),
            label_name="ready-for-dev",
        )
        is True
    )
    assert (
        dev_dispatch_allowed(
            actor="XU-DONGYU",
            event_name="issues",
            action="opened",
            labels=None,
        )
        is True
    )
    assert (
        dev_dispatch_allowed(
            actor="XU-DONGYU",
            event_name="workflow_dispatch",
            labels=None,
        )
        is True
    )


def _test_ref(name: str, path: str = "tests/test_pm_docs_contract.py") -> str:
    return f"{path}::{name}"


def test_feedback_close_requires_test_evidence_for_every_ac():
    denied = can_close_feedback(
        ClosureKind.RESOLVED,
        evidence=[AcceptanceEvidence("AC1")],
    )
    assert denied.allowed is False
    assert "缺测试证据" in denied.reason
    assert denied.needs_test_gap_issue is True

    allowed = can_close_feedback(
        ClosureKind.RESOLVED,
        evidence=[
            AcceptanceEvidence(
                "AC1",
                test_ref=_test_ref(
                    "test_feedback_close_requires_test_evidence_for_every_ac"
                ),
            )
        ],
    )
    assert allowed.allowed is True
    assert allowed.counts_as_resolution is True


def test_feedback_close_requires_one_evidence_per_ac_when_count_given():
    evidence = [
        AcceptanceEvidence(
            "AC1",
            test_ref=_test_ref(
                "test_feedback_close_requires_one_evidence_per_ac_when_count_given"
            ),
        )
    ]

    denied = can_close_feedback(
        ClosureKind.RESOLVED,
        evidence=evidence,
        ac_count=2,
    )
    assert denied.allowed is False
    assert "2 条 AC" in denied.reason
    assert "仅提供 1 条证据" in denied.reason
    assert denied.needs_test_gap_issue is True

    allowed = can_close_feedback(
        ClosureKind.RESOLVED,
        evidence=evidence,
        ac_count=1,
    )
    assert allowed.allowed is True


def test_acceptance_evidence_validates_ac_and_test_reference():
    with pytest.raises(ValueError):
        AcceptanceEvidence("   ")

    assert AcceptanceEvidence("AC1", test_ref="tests/test_a.py").is_valid is False
    assert (
        AcceptanceEvidence(
            "AC1", test_ref="tests/test_a.py::test_ok[param-1]"
        ).is_valid
        is True
    )
    assert AcceptanceEvidence("AC1", manual_record="人工：复核通过").is_valid is True
    assert AcceptanceEvidence("AC1", manual_record="   ").is_valid is False


def test_feedback_close_rejects_non_enum_kind_and_bad_ac_count():
    with pytest.raises(TypeError):
        can_close_feedback("resolved")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        can_close_feedback(ClosureKind.RESOLVED, ac_count=0)


def test_feedback_close_accepts_manual_acceptance_record():
    decision = can_close_feedback(
        ClosureKind.RESOLVED,
        evidence=[AcceptanceEvidence("AC1", manual_record="人工：PM 在 #/grid 复跑通过")],
    )

    assert decision.allowed is True
    assert decision.counts_as_resolution is True


def test_feedback_close_rejects_unclosed_child_issue_or_pr():
    decision = can_close_feedback(
        ClosureKind.RESOLVED,
        children_closed=False,
        evidence=[
            AcceptanceEvidence(
                "AC1",
                test_ref=_test_ref(
                    "test_feedback_close_rejects_unclosed_child_issue_or_pr"
                ),
            )
        ],
    )

    assert decision.allowed is False
    assert "CLOSED / MERGED" in decision.reason


def test_already_implemented_without_test_evidence_must_not_close():
    denied = can_close_feedback(
        ClosureKind.ALREADY_IMPLEMENTED,
        source_evidence=("tools/pm/triage.py::can_close_feedback",),
        evidence=[AcceptanceEvidence("AC1")],
    )
    assert denied.allowed is False
    assert "缺测试证据" in denied.reason
    assert denied.needs_test_gap_issue is True

    allowed = can_close_feedback(
        ClosureKind.ALREADY_IMPLEMENTED,
        source_evidence=("tools/pm/triage.py::can_close_feedback",),
        evidence=[
            AcceptanceEvidence(
                "AC1",
                test_ref=_test_ref(
                    "test_already_implemented_without_test_evidence_must_not_close"
                ),
            )
        ],
    )
    assert allowed.allowed is True


def test_already_implemented_requires_source_location():
    decision = can_close_feedback(
        ClosureKind.ALREADY_IMPLEMENTED,
        evidence=[
            AcceptanceEvidence(
                "AC1",
                test_ref=_test_ref("test_already_implemented_requires_source_location"),
            )
        ],
    )

    assert decision.allowed is False
    assert "源码定位" in decision.reason


def test_duplicate_feedback_requires_original_issue_number():
    denied = can_close_feedback(ClosureKind.DUPLICATE)
    assert denied.allowed is False
    assert "被重复的 Issue 编号" in denied.reason

    allowed = can_close_feedback(ClosureKind.DUPLICATE, duplicate_of=98)
    assert allowed.allowed is True
    assert allowed.counts_as_resolution is False


def test_not_an_issue_requires_source_or_doc_evidence():
    denied = can_close_feedback(ClosureKind.NOT_AN_ISSUE)
    assert denied.allowed is False
    assert "源码或文档依据" in denied.reason

    source_ok = can_close_feedback(
        ClosureKind.NOT_AN_ISSUE,
        source_evidence=("src/finhub/backtest5m/service.py::_effective_trade_rules",),
    )
    doc_ok = can_close_feedback(
        ClosureKind.NOT_AN_ISSUE,
        doc_evidence=("docs/product/USER_GUIDE.md#费用口径",),
    )
    assert source_ok.allowed is True
    assert doc_ok.allowed is True


def test_routed_feedback_requires_destination_and_is_not_acceptance():
    denied = can_close_feedback(ClosureKind.ROUTED)
    assert denied.allowed is False
    assert "转交关闭必须写明去向" in denied.reason

    allowed = can_close_feedback(ClosureKind.ROUTED, destination="#123")
    assert allowed.allowed is True
    assert allowed.counts_as_resolution is False
    assert "而非验收通过" in allowed.reason


def test_doc_pr_must_write_closes_before_closing_feedback():
    assert doc_pr_closes_feedback("说明\n\nCloses #98\n", 98) is True
    assert doc_pr_closes_feedback("closes #98", 98) is True
    assert doc_pr_closes_feedback("说明\n\nCloses #980\n", 98) is False
    assert doc_pr_closes_feedback("说明\n\nFixes #98\n", 98) is False
    assert doc_pr_closes_feedback("说明\n\nCloses #98\n", 99) is False

    with pytest.raises(ValueError):
        doc_pr_closes_feedback("Closes #98", 0)


def test_doc_pr_closes_feedback_matches_exact_issue_number():
    """``Closes #98`` 不得被 ``#980`` 前缀误匹配；大小写/多行混排仍可识别。"""
    assert doc_pr_closes_feedback("说明\n\nCloses #980\ncloses #98\n", 98) is True
    assert doc_pr_closes_feedback("说明\n\nCloses #980\n", 98) is False
    assert doc_pr_closes_feedback("说明\n\nCloses #9\n", 98) is False
    assert doc_pr_closes_feedback("Closes #98", 980) is False
    assert doc_pr_closes_feedback("说明\r\nCLOSES\t#98\r\n", 98) is True
    # 必须位于行首：正文中的普通提及不算关闭声明。
    assert doc_pr_closes_feedback("说明 Closes #98", 98) is False
    assert doc_pr_closes_feedback("Closes #98\nCloses #99\n", 99) is True


def test_architecture_lists_only_existing_triage_test_anchors():
    """ARCHITECTURE §14.3 的每个测试锚点都必须能在测试文件中找到函数体。"""
    doc = _read(TECHNICAL / "ARCHITECTURE.md")
    assert "### 14.3 测试锚点" in doc
    section = doc.split("### 14.3 测试锚点", 1)[1].split("\n## ", 1)[0]
    anchors = re.findall(r"^\| `(test_[A-Za-z0-9_]+)` \|", section, re.MULTILINE)
    source = _read(ROOT / "tests" / "test_pm_docs_contract.py")

    assert len(anchors) >= 15, f"§14.3 锚点数量异常：{len(anchors)}"
    missing = [name for name in anchors if f"def {name}(" not in source]
    assert not missing, f"文档锚点没有对应测试函数：{missing}"


def test_user_guide_transfer_fee_uses_per_side_wording():
    """USER_GUIDE 的过户费说明必须与代码/PRD 的「每边」口径一致。"""
    text = _read(PRODUCT / "USER_GUIDE.md")
    assert "每边按成交额的 0.001%" in text
    assert "单边按成交额的 0.001%" not in text


def test_pm_prompt_issue_sizing_criteria_are_mechanically_checkable():
    """拆单口径必须留下可被 CI 机械核对的判据，避免只靠主观「范围收敛」。"""
    text = _read(ROOT / ".agents" / "prompts" / "pm.md")

    assert re.search(r"1\s*[-~到至]\s*2\s*个核心文件", text) is None
    assert "AC 上限 ≤ 5 条" in text
    assert "tests/...::test_..." in text
    assert "人工：" in text
    assert "跨层必列测试清单" in text
    assert "测试文件" in text
    assert "回归影响面" in text
    assert "不得打 `ready-for-dev`" in text
    assert "lint_issue_body" in text


def _make_issue(
    *,
    ac_count: int = 5,
    mapped: bool = True,
    regression: str = "无（仅改提示词与测试）",
    changed_layers: tuple[str, ...] = (),
    include_test_list: bool = True,
    include_new_test: bool = True,
    include_ac: bool = True,
) -> str:
    """构造一份符合 PM Issue 格式的正文，供 lint 行为级用例复用。"""
    lines = [
        "## 背景",
        "验证 PM 拆单判据可以被机械校验。",
        "",
        "## 功能描述",
        "把 AC 数量、映射、跨层测试清单与回归影响面落成纯函数。",
        "",
    ]
    if include_ac:
        lines.append("## 验收标准 (AC)")
        for index in range(1, ac_count + 1):
            mapping = (
                f" — `tests/test_pm_docs_contract.py::test_case_{index}`"
                if mapped
                else ""
            )
            lines.append(f"- AC{index}：行为 {index}{mapping}")
    if changed_layers:
        lines += ["", "## 改动范围"]
        for layer in changed_layers:
            directory = "web" if layer == "前端" else layer
            lines.append(f"- `src/finhub/{directory}/module.py`")
    if include_test_list:
        lines += ["", "## 测试清单"]
        for layer in changed_layers or ("core",):
            directory = "web" if layer == "前端" else layer
            lines.append(
                f"- {layer}: `tests/test_{directory}_contract.py::test_{directory}_regression`"
            )
        if include_new_test:
            lines.append(
                "- 新增用例：`tests/test_pm_docs_contract.py::test_new_case`"
            )
    lines += ["", "## 回归影响面", regression]
    return "\n".join(lines)


def test_issue_lint_accepts_exactly_five_mapped_acs():
    result = lint_issue_body(_make_issue(ac_count=5))

    assert result.ok is True
    assert result.reason == "OK"
    assert result.codes == ()


def test_issue_lint_rejects_six_acs_and_requires_small_steps():
    result = lint_issue_body(_make_issue(ac_count=6))

    assert result.ok is False
    assert "AC 上限" in result.reason
    assert "拆小步" in result.reason
    assert "ac-limit" in result.codes


def test_issue_lint_rejects_acs_without_test_or_manual_mapping():
    result = lint_issue_body(_make_issue(ac_count=3, mapped=False))

    assert result.ok is False
    assert "无法映射" in result.reason
    assert "ac-unmapped" in result.codes


def test_issue_lint_accepts_manual_acceptance_step_as_mapping():
    body = _make_issue(ac_count=1, mapped=False).replace(
        "- AC1：行为 1",
        "- AC1：行为 1 — 人工：打开页面确认空态文案",
    )

    assert lint_issue_body(body).ok is True


def test_issue_lint_requires_regression_section_to_be_present_and_non_empty():
    missing = _make_issue().replace("## 回归影响面\n无（仅改提示词与测试）", "")
    empty = _make_issue(regression="")

    for body in (missing, empty):
        result = lint_issue_body(body)
        assert result.ok is False
        assert "回归影响面" in result.reason


def test_issue_lint_requires_reason_when_regression_is_none():
    bare = lint_issue_body(_make_issue(regression="无"))
    with_reason = lint_issue_body(_make_issue(regression="无（仅改提示词与测试）"))

    assert bare.ok is False
    assert "回归影响面" in bare.reason and "理由" in bare.reason
    assert with_reason.ok is True


def test_issue_lint_requires_test_list_for_cross_layer_changes():
    body = _make_issue(
        changed_layers=("core", "services"), include_test_list=False
    )
    result = lint_issue_body(body)

    assert result.ok is False
    assert "跨层必列测试清单" in result.reason
    assert "测试文件" in result.reason
    assert "新增用例落点" in result.reason


def test_issue_lint_rejects_cross_layer_missing_one_layer_case():
    body = _make_issue(changed_layers=("core", "services")).replace(
        "- services: `tests/test_services_contract.py::test_services_regression`\n",
        "",
    )
    result = lint_issue_body(body)

    assert result.ok is False
    assert "以下层缺少回归用例映射" in result.reason
    assert "services" in result.reason


def test_issue_lint_rejects_cross_layer_without_new_test_location():
    body = _make_issue(
        changed_layers=("core", "services"), include_new_test=False
    )
    result = lint_issue_body(body)

    assert result.ok is False
    assert "跨层必列测试清单" in result.reason
    assert "新增用例落点" in result.reason


def test_issue_lint_accepts_cross_layer_with_per_layer_and_new_test():
    body = _make_issue(changed_layers=("core", "services", "api", "前端"))

    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_rejects_missing_ac_section():
    result = lint_issue_body(_make_issue(include_ac=False))

    assert result.ok is False
    assert "验收标准" in result.reason


def test_issue_lint_supports_numbered_and_checkbox_ac_items():
    body = """## 验收标准 (AC)
1. [ ] AC1：行为 1 — `tests/test_pm_docs_contract.py::test_case_1`
2. [x] AC2：行为 2 — 人工：打开页面确认空态文案

## 回归影响面
无（仅改提示词与测试）
"""

    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_does_not_count_nested_mapping_as_extra_ac():
    body = _make_issue(ac_count=5, mapped=False).replace(
        "- AC1：行为 1",
        "- AC1：行为 1\n  - 验证：`tests/test_pm_docs_contract.py::test_case_1`",
    )
    for index in range(2, 6):
        body = body.replace(
            f"- AC{index}：行为 {index}",
            f"- AC{index}：行为 {index} "
            f"`tests/test_pm_docs_contract.py::test_case_{index}`",
        )

    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_accepts_web_alias_for_frontend_layer():
    body = _make_issue(changed_layers=("core", "前端")).replace(
        "前端: `tests/test_web_contract.py::test_web_regression`",
        "web: `tests/test_web_contract.py::test_web_regression`",
    )

    assert lint_issue_body(body).ok is True


def test_issue_lint_rejects_max_ac_out_of_range():
    for value in (0, 6):
        with pytest.raises(ValueError):
            lint_issue_body(_make_issue(), max_ac=value)


def test_issue_lint_rejects_non_str_body():
    with pytest.raises(TypeError):
        lint_issue_body(None)  # type: ignore[arg-type]


def test_issue_lint_reports_all_violations_in_one_pass():
    body = _make_issue(ac_count=6, mapped=False, regression="无")
    result = lint_issue_body(body)

    assert result.ok is False
    assert {"ac-limit", "ac-unmapped", "regression-no-reason"} <= set(result.codes)


def test_issue_lint_counts_ac_with_mapping_on_next_line():
    """AC 标题行冒号后为空、映射在下一行时，该 AC 仍必须被计数。"""
    body = """## 验收标准 (AC)
- AC1:
  tests/test_a.py::test_a
- AC2: 回测 tests/test_b.py::test_b
- AC3: 回测 tests/test_c.py::test_c
- AC4: 回测 tests/test_d.py::test_d
- AC5: 回测 tests/test_e.py::test_e
- AC6: 回测 tests/test_f.py::test_f

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    # AC1 若被漏计，总数会变成 5 条而误放行；这里用 6 条边界反证它被计数。
    assert result.ok is False
    assert "ac-limit" in result.codes
    # AC1 的映射在缩进续行，必须归属到 AC1，不能触发 ac-unmapped。
    assert "ac-unmapped" not in result.codes


def test_issue_lint_detects_cross_layer_from_layer_declaration():
    body = """## 验收标准 (AC)
- AC1: 修改 core 与 services — `tests/test_core.py::test_a`

涉及层：core、services

## 测试清单
- core: `tests/test_core.py::test_a`
- services: `tests/test_services.py::test_b`
- 新增用例：`tests/test_new.py::test_new`

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_ignores_layer_declaration_with_none():
    body = """## 验收标准 (AC)
- AC1: 仅改 core — `tests/test_core.py::test_a`

涉及层：无

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_ignores_business_module_names_in_layer_declaration():
    body = """## 验收标准 (AC)
- AC1: 筛选页文案 — `tests/test_screener.py::test_copy`

涉及模块：core、screener、backtest

## 回归影响面
无：仅文案
"""
    result = lint_issue_body(body)

    # 「涉及模块」不是层声明；即使行内含 core，也不触发跨层测试清单。
    assert result.ok is True, result.reason


def test_issue_lint_ignores_layer_tokens_in_module_declaration():
    body = """## 验收标准 (AC)
- AC1: 筛选页文案 — `tests/test_screener.py::test_copy`

涉及模块：core、services

## 回归影响面
无：仅文案
"""
    result = lint_issue_body(body)

    # 方案 A：只认「涉及层/改动层/影响范围」；「涉及模块」行不参与跨层判定。
    assert result.ok is True, result.reason


def test_issue_lint_requires_new_test_inside_test_list_section():
    body = _make_issue(changed_layers=("core", "services"), include_new_test=False)
    body = body.replace(
        "## 回归影响面",
        "## 回归影响面\n新增用例：`tests/test_new.py::test_new`",
    )
    result = lint_issue_body(body)

    assert result.ok is False
    assert "cross-layer-new-test-missing" in result.codes


def test_issue_lint_does_not_borrow_test_ref_from_next_layer():
    body = """## 验收标准 (AC)
- AC1: 修改 core/services/api — `tests/test_core.py::test_a`

## 改动范围
- `src/finhub/core/x.py`
- `src/finhub/services/y.py`
- `src/finhub/api/z.py`

## 测试清单
- core: `tests/test_core.py::test_a`
- services: `tests/test_services.py::test_b`
- api:
- 新增用例：`tests/test_api.py::test_new`

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is False
    assert "cross-layer-layer-missing" in result.codes
    assert "api" in result.reason
    # 新增用例仍在测试清单小节内，只缺 api 层回归用例，不应再报新增落点缺失。
    assert "cross-layer-new-test-missing" not in result.codes


def test_issue_lint_does_not_treat_regression_section_as_cross_layer():
    body = """## 验收标准 (AC)
- AC1: 修正 core 复权因子 — `tests/test_core_adjust.py::test_adjust_factor`

## 回归影响面
- 可能影响 `src/finhub/services/backtest.py` 与 `src/finhub/api/routers/backtest.py`
  的调用方，需人工：跑一遍 5 分钟回测
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_rejects_stacked_none_without_reason():
    result = lint_issue_body(_make_issue(regression="无影响，无回归"))

    assert result.ok is False
    assert "regression-no-reason" in result.codes


@pytest.mark.parametrize(
    "regression",
    [
        "无影响，无回归，无风险",
        "无影响无回归无风险",
        "无影响，无回归，无",
        "无影响，无回归，无风险，无",
        "无影响，无回归，无风险，无，无",
    ],
)
def test_issue_lint_rejects_all_stacked_none_variants(regression):
    result = lint_issue_body(_make_issue(regression=regression))

    assert result.ok is False
    assert "regression-no-reason" in result.codes


@pytest.mark.parametrize(
    "regression",
    [
        "无影响，无回归，仅文档",
        "无影响，无回归，无风险，无，仅文档",
        "无（仅改提示词）",
        "无，仅文档",
    ],
)
def test_issue_lint_accepts_stacked_none_with_reason(regression):
    result = lint_issue_body(_make_issue(regression=regression))

    assert result.ok is True, result.reason


def test_issue_lint_empty_ac_without_mapping_is_unmapped():
    body = """## 验收标准 (AC)
- AC1:
- AC2: 回测 `tests/test_b.py::test_b`

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is False
    assert "ac-unmapped" in result.codes


def test_issue_lint_rejects_layer_label_after_test_path():
    body = """## 验收标准 (AC)
- AC1: 修改 core/services — `tests/test_core.py::test_a`

## 改动范围
- `src/finhub/core/x.py`
- `src/finhub/services/y.py`

## 测试清单
- `tests/test_core.py::test_a` (core)
- `tests/test_services.py::test_b` (services)
- 新增用例：`tests/test_new.py::test_new`

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is False
    assert "cross-layer-layer-missing" in result.codes


def test_issue_lint_accepts_ac_under_level_three_heading():
    body = """## 功能描述
把判据落到三级标题下的验收标准。

### 验收标准 (AC)
- AC1: 行为 — `tests/test_a.py::test_a`

## 回归影响面
无（仅测试）
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_reason_uses_effective_max_ac():
    result = lint_issue_body(_make_issue(ac_count=4), max_ac=3)

    assert result.ok is False
    assert "AC 上限 ≤ 3 条" in result.reason
    assert "≤3 条" in result.reason


def test_web_prose_plus_api_word_not_cross_layer():
    body = """## 验收标准 (AC)
- AC1: web 页面调用 api 展示文案 — `tests/test_web_copy.py::test_copy`

## 回归影响面
无：仅文案
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_fenced_checkboxes_without_ac_heading_do_not_count():
    body = """## 背景
```markdown
- [ ] 示例 1
- [ ] 示例 2
```

## 回归影响面
无：仅文档
"""
    result = lint_issue_body(body)

    assert result.ok is False
    assert "验收标准" in result.reason
    # 围栏示例不得被计成 AC，因此不能出现超限或无映射违规。
    assert "ac-limit" not in result.codes
    assert "ac-unmapped" not in result.codes


def test_subheading_regression_not_counted_as_ac():
    body = """## 验收标准 (AC)
- AC1: 证据 `tests/test_a.py::test_a`

### 回归影响面
无：仅文档
"""
    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_technical_docs_document_pm_issue_lint_contract():
    text = _read(TECHNICAL / "ARCHITECTURE.md")

    assert "tools/pm/issue_lint.py" in text
    assert "lint_issue_body" in text
    assert "ac-limit" in text
    assert "回归影响面" in text
    assert (
        "test_issue_lint_rejects_six_acs_and_requires_small_steps" in text
    )


def test_technical_docs_min_oos_and_transfer_fee_are_aligned():
    for name in (
        "backtest5m.md",
        "API_SPEC.md",
        "TECHNICAL-MANUAL.md",
        "TECH-ARCHITECTURE.md",
        "RQALPHA-CHECKLIST.md",
    ):
        text = _read(TECHNICAL / name)
        if "过户费" in text:
            # 容忍「0.001%」与等价的「万 0.1」两种写法，避免字面表述差异误报。
            assert re.search(r"0\.001%|万\s*0\.1", text), name
            assert re.search(r"每边|单边", text), name
        for stale in ("当前未单列", "未单独计费", "深市股票、ETF 与可转债 `0.0%`"):
            assert stale not in text, (name, stale)

    api_spec = _read(TECHNICAL / "API_SPEC.md")
    plateau_doc = _read(TECHNICAL / "backtest5m.md")
    for text in (api_spec, plateau_doc):
        assert not re.search(r'"min_oos_days"\s*:\s*(?:252|126)', text)
    # 容忍 markdown 表格对齐空格，避免列宽调整导致契约测试误报。
    assert re.search(r"\|\s*`min_oos_days`\s*\|\s*30\s*\|", plateau_doc)
    if "min_oos_days=252" in plateau_doc:
        assert "历史实测参数" in plateau_doc and "当前默认 `30`" in plateau_doc

    # 新增的引擎级用例必须出现在 §9.1 唯一证据表中，避免「有测试但文档不引用」。
    architecture = _read(TECHNICAL / "ARCHITECTURE.md")
    for case in (
        "test_st_explicit_5pct_limit_locks_minus_5pct_one_word_bar",
        "test_transfer_fee_is_charged_per_side_at_0_001_pct",
    ):
        assert case in architecture


def test_architecture_acceptance_table_covers_t1_and_suspension():
    """PRD 边界口径必须在 §9.1 唯一证据表有具体锚点，而不是只写泛化引用。"""
    text = _read(TECHNICAL / "ARCHITECTURE.md")
    section = text.split("### 9.1", 1)[1].split("## 10.", 1)[0]
    for case in (
        "test_same_day_buy_cannot_be_sold",  # T+1：当日买入不可当日卖出
        "test_zero_volume_suspended_bar_does_not_trade",  # 停牌 bar 不撮合
        "test_zero_volume_bar_blocks_stop_liquidation",  # 停牌阻断止损清仓
        "test_missing_volume_field_keeps_legacy_matching",  # volume 缺省兼容
    ):
        assert case in section, f"ARCHITECTURE §9.1 缺少 {case}"


def test_backtest_js_transfer_fee_label_is_single_side():
    """前端字段标签必须与引擎「单边过户费率」口径一致。"""
    parts = [_read(ROOT / "frontend" / "src" / "pages" / "BacktestWorkspace.tsx")]
    bt_components = ROOT / "frontend" / "src" / "components" / "backtest"
    for path in sorted(bt_components.rglob("*")):
        if path.is_file() and path.suffix in {".ts", ".tsx"}:
            parts.append(_read(path))
    source = "\n".join(parts)
    assert "单边过户费率" in source
    assert "双边过户费率" not in source


def test_workflow_condition_keeps_needs_arch_exclusion_global():
    """needs-arch 架构门禁必须在事件分支之前全局排除，防止误触发 Dev。"""
    condition = _workflow_if_condition()
    exclusion = "!contains(github.event.issue.labels.*.name, 'needs-arch')"

    assert exclusion in condition
    assert condition.index(exclusion) < condition.index(
        "github.event_name == 'workflow_dispatch'"
    )


def test_architect_prompt_contract_and_sleep_guard():
    """六角色架构升级契约：首席软件架构师提示词、休眠机制与协作边界必须完整存在。"""
    arch = _read(ROOT / ".agents" / "prompts" / "architect.md")
    for token in (
        "首席软件架构师",
        "严禁事项",
        "准入门槛",
        "NO_HIGH_IMPACT_PROPOSAL",
        "## [RFC]",
        "needs-arch",
        "<!-- [ARCH-REVIEW] -->",
    ):
        assert token in arch, f"architect.md 缺少关键契约项：{token}"

    pm = _read(ROOT / ".agents" / "prompts" / "pm.md")
    assert "needs-arch" in pm
    assert "architect.md" in pm

    agents = _read(ROOT / "AGENTS.md")
    assert "6 类 Agent" in agents
    assert "architect.md" in agents

    workflow = _read(ROOT / ".github" / "workflows" / "agent-architect.yml")
    assert "NO_HIGH_IMPACT_PROPOSAL" in workflow
    assert "needs-arch" in workflow


def test_self_evolving_loop_contracts():
    """自进化闭环契约：北极星战略换挡、运行态遥测接入与四级渐进式虚拟用户。"""
    north_star = _read(ROOT / "docs" / "product" / "NORTH_STAR.md")
    for token in (
        "Stage A",
        "Stage B",
        "Stage C",
        "STRATEGIC-PROPOSAL",
        "needs-human-decision",
        "连续 **2 次**",
        "High",
    ):
        assert token in north_star, f"NORTH_STAR.md 缺少关键项：{token}"

    arch = _read(ROOT / ".agents" / "prompts" / "architect.md")
    for token in (
        "连续 2 次",
        "Stage B",
        "NO_HIGH_IMPACT_PROPOSAL",
        "collect_telemetry.py",
        "NORTH_STAR.md",
        "[STRATEGIC-PROPOSAL]",
        "needs-human-decision",
    ):
        assert token in arch, f"architect.md 缺少自进化契约项：{token}"

    pm = _read(ROOT / ".agents" / "prompts" / "pm.md")
    for token in ("NORTH_STAR.md", "Stage B", "Stage C", "capability_gap"):
        assert token in pm, f"pm.md 缺少北极星/能力缺口承接契约：{token}"

    vu_prompt = _read(ROOT / ".agents" / "prompts" / "virtual-user.md")
    for token in (
        "新手用户",
        "边界探索者",
        "高并发重度用户",
        "量化组合实战员",
        "L1",
        "L2",
        "L3",
        "L4",
        "bug",
        "ux_gap",
        "capability_gap",
    ):
        assert token in vu_prompt, f"virtual-user.md 缺少四级画像或分类：{token}"

    vu_wf = _read(ROOT / ".github" / "workflows" / "virtual-user-loop.yml")
    assert 'd.get("data")' in vu_wf, "虚拟用户必须解包 API 的 data 信封"
    assert '"slippage_pct"' in vu_wf, "回测必须传 slippage_pct 而不是 slippage"
    assert '"slippage":' not in vu_wf, "不得再传旧参数名 slippage"
    for token in ("新手用户", "边界探索者", "高并发重度用户", "量化组合实战员"):
        assert token in vu_wf, f"virtual-user-loop.yml 缺少画像：{token}"
    for tier in ("L1", "L2", "L3", "L4"):
        assert f'TIER="{tier}"' in vu_wf, f"virtual-user-loop.yml 缺少层级映射：{tier}"
    assert "--scenario-tier" in vu_wf, "runner 必须显式接收场景层级"
    assert "Capability Gap" in vu_wf, "L4 必须包含能力缺口探针"

    arch_wf = _read(ROOT / ".github" / "workflows" / "agent-architect.yml")
    assert "scripts/collect_telemetry.py" in arch_wf
    assert "NORTH_STAR.md" in arch_wf
    assert "[STRATEGIC-PROPOSAL]" in arch_wf

    telemetry = _read(ROOT / "scripts" / "collect_telemetry.py")
    for token in ("mode=ro", "offline_no_db", "backtest5m_isolated", "evaluate_strategic_shift"):
        assert token in telemetry, f"collect_telemetry.py 缺少只读/隔离/换挡契约：{token}"

    runner = _read(ROOT / ".agents" / "scripts" / "virtual_user_runner.py")
    for token in (
        "def resolve_scenario_tier",
        "def normalize_category",
        "def normalize_tier",
        "def build_issue_body",
    ):
        assert token in runner, f"virtual_user_runner.py 缺少可测归一化函数：{token}"


def test_architecture_lists_existing_self_evolving_test_anchors():
    """ARCHITECTURE §15.1 引用的每个测试锚点都必须真实存在。"""
    doc = _read(TECHNICAL / "ARCHITECTURE.md")
    assert "### 15.1" in doc
    tail = doc.split("### 15.1", 1)[1]
    section = re.split(r"\n#{2,3} ", tail, maxsplit=1)[0]
    refs = re.findall(r"(tests/[A-Za-z0-9_./-]+\.py)::(test_[A-Za-z0-9_]+)", section)
    assert refs, "§15.1 未引用任何测试锚点"

    missing: list[str] = []
    for filename, name in refs:
        path = ROOT / filename
        if not path.is_file():
            missing.append(f"{filename}（文件不存在）")
            continue
        if f"def {name}(" not in _read(path):
            missing.append(f"{filename}::{name}")
    assert not missing, f"§15.1 引用了不存在的测试：{missing}"


def test_qa_workflow_prioritizes_tests_diff_and_guards_truncation():
    """QA 工作流必须输出完整文件/测试函数清单并优先展示 tests diff，防止截断误报熔断。"""
    qa_wf = _read(ROOT / ".github" / "workflows" / "agent-qa.yml")
    assert 'gh pr diff "${PR_NUM}" | head -n 600' not in qa_wf
    for token in (
        "Changed Files (Complete List)",
        "Test Functions Added/Modified in PR",
        "Tests Diff (Prioritized",
        "Non-Test Diff",
    ):
        assert token in qa_wf, f"agent-qa.yml 缺少分段上下文：{token}"

    qa_prompt = _read(ROOT / ".agents" / "prompts" / "qa-architect.md")
    assert "Changed Files (Complete List)" in qa_prompt
    assert "Test Functions Added/Modified in PR" in qa_prompt


