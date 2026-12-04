"""PM Issue 拆单判据的行为级回归测试。

这些用例直接调用 ``finhub.pm.issue_lint.lint_issue_body``，验证「6 条 AC 会被
拒绝」「AC 无映射会被拒绝」「跨层缺测试清单会被拒绝」「回归影响面写『无』
必须给理由」，而不是只检查提示词里出现了哪些字。
"""
from __future__ import annotations

import json

from finhub.pm.issue_lint import lint_issue_body, main


def _issue(
    *,
    ac_count: int = 3,
    mapped: bool = True,
    cross_layer: bool = False,
    test_list: bool = True,
    regression: str | None = "无（仅提示词与校验工具变更）",
) -> str:
    lines = ["## 背景", "验证拆单判据。", "", "## 验收标准 (AC)"]
    for index in range(ac_count):
        evidence = (
            f"`tests/test_demo.py::test_case_{index}`"
            if mapped
            else "待补测试"
        )
        lines.append(f"- [ ] AC{index + 1}：行为 {index + 1}，证据 {evidence}")

    if cross_layer:
        lines += [
            "",
            "## 改动范围",
            "- `src/finhub/core/x.py`",
            "- `src/finhub/api/y.py`",
            "- `src/finhub/web/z.js`",
        ]

    if test_list:
        lines += [
            "",
            "## 受影响测试",
            "- `tests/test_demo.py::test_case_0`",
            "- 新增 `tests/test_demo_new.py`",
        ]

    if regression is not None:
        lines += ["", "## 回归影响面", regression]

    return "\n".join(lines)


def test_exactly_five_acs_passes():
    result = lint_issue_body(_issue(ac_count=5))

    assert result.ok is True
    assert result.ac_count == 5


def test_six_acs_rejected():
    result = lint_issue_body(_issue(ac_count=6))

    assert result.ok is False
    assert result.ac_count == 6
    assert "AC 上限" in result.reason


def test_unmapped_ac_rejected():
    result = lint_issue_body(_issue(ac_count=3, mapped=False))

    assert result.ok is False
    assert "无法映射" in result.reason


def test_manual_step_counts_as_mapping():
    body = _issue(ac_count=1, mapped=False).replace("待补测试", "人工：在 #/ops 页面复核")
    result = lint_issue_body(body)

    assert result.ok is True


def test_cross_layer_without_test_list_rejected():
    result = lint_issue_body(_issue(cross_layer=True, test_list=False))

    assert result.ok is False
    assert "跨层" in result.reason
    assert "测试文件" in result.reason


def test_cross_layer_with_test_list_passes():
    result = lint_issue_body(_issue(cross_layer=True, test_list=True))

    assert result.ok is True


def test_missing_regression_section_rejected():
    result = lint_issue_body(_issue(regression=None))

    assert result.ok is False
    assert "回归影响面" in result.reason


def test_empty_regression_section_rejected():
    result = lint_issue_body(_issue(regression=""))

    assert result.ok is False
    assert "回归影响面" in result.reason
    assert "不能为空" in result.reason


def test_bare_none_regression_rejected():
    result = lint_issue_body(_issue(regression="无"))

    assert result.ok is False
    assert "理由" in result.reason


def test_none_with_reason_passes():
    result = lint_issue_body(_issue(regression="无：仅 Agent 工作流，不涉及运行时"))

    assert result.ok is True


def test_fenced_example_acs_do_not_count():
    body = """## 验收标准 (AC)
- [ ] AC1：真实条目，证据 `tests/test_demo.py::test_case_0`

```markdown
- [ ] 示例 AC 1
- [ ] 示例 AC 2
- [ ] 示例 AC 3
- [ ] 示例 AC 4
- [ ] 示例 AC 5
- [ ] 示例 AC 6
```

## 回归影响面
无：仅流程文档
"""
    result = lint_issue_body(body)

    assert result.ok is True
    assert result.ac_count == 1


def test_issue_lint_does_not_treat_regression_section_as_cross_layer():
    """只改 core 时，回归影响面提到 services 不应触发跨层测试清单。"""
    body = """## 功能描述
- 修改 `src/finhub/core/adjust.py` 的复权因子计算。

## 验收标准 (AC)
- AC1: 修正复权因子 tests/test_core_adjust.py::test_adjust_factor

## 回归影响面
- 可能影响 `src/finhub/services/backtest.py` 的调用方，需人工：跑一遍 5 分钟回测
"""

    result = lint_issue_body(body)

    assert result.ok is True, result.reason


def test_issue_lint_does_not_borrow_test_ref_from_next_layer():
    """api 层行本身没有用例时，不能借用下一行「新增用例」的测试引用。"""
    body = """## 验收标准 (AC)
- AC1: 行为 tests/test_core.py::test_a

## 改动范围
- `src/finhub/core/a.py`
- `src/finhub/services/b.py`
- `src/finhub/api/c.py`

## 测试清单
- core: `tests/test_core.py::test_a`
- services: `tests/test_services.py::test_b`
- api:
- 新增用例：`tests/test_api.py::test_new`

## 回归影响面
无（仅改测试与校验工具）
"""

    result = lint_issue_body(body)

    assert result.ok is False
    assert "cross-layer-layer-missing" in result.codes
    assert "api" in result.reason


def test_issue_lint_reason_uses_effective_max_ac():
    """max_ac 收紧到 3 时，reason 不得仍写死「≤5 条」。"""
    result = lint_issue_body(_issue(ac_count=4), max_ac=3)

    assert result.ok is False
    assert "ac-limit" in result.codes
    assert "AC 上限 ≤ 3 条" in result.reason
    assert "≤5 条" not in result.reason


def test_cli_outputs_json_and_uses_exit_code(tmp_path, capsys):
    issue_file = tmp_path / "issue.md"
    issue_file.write_text(_issue(ac_count=6), encoding="utf-8")

    assert main(["--body-file", str(issue_file)]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["ac_count"] == 6


def test_cli_missing_file_returns_2(tmp_path, capsys):
    assert main(["--body-file", str(tmp_path / "missing.md")]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
