"""Docs-as-Code 契约：PM 对账可测性与 #79 技术手册口径。

这些用例不访问网络，只读仓库内文档；目的是让「文档已同步」也有可复跑的
`tests/...::test_...` 证据，而不是只靠人工 review。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from finhub.pm.issue_lint import lint_issue_body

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

    close_lines = [
        line for line in text.splitlines() if "补充总结评论并关闭" in line
    ]
    assert close_lines, "pm.md 缺少自动关闭条款"
    close_line = close_lines[0]
    assert "自动化测试" in close_line
    assert "tests/" in close_line
    assert "测试证据" in close_line
    assert "缺测试证据" in close_line and "保留 `OPEN`" in close_line


def test_user_guide_transfer_fee_uses_per_side_wording():
    """USER_GUIDE 的过户费说明必须与代码/PRD 的「每边」口径一致。"""
    text = _read(PRODUCT / "USER_GUIDE.md")
    assert "每边按成交额的 0.001%" in text
    assert "单边按成交额的 0.001%" not in text


def test_pm_prompt_declares_issue_sizing_criteria():
    """提示词必须保留硬判据；行为级校验由 tests/test_pm_issue_lint.py 覆盖。"""
    text = _read(ROOT / ".agents" / "prompts" / "pm.md")

    assert re.search(r"AC 上限\s*≤\s*5\s*条", text)
    assert "不硬性限制修改文件数" in text
    assert not re.search(r"1\s*[-~到]\s*2\s*个核心文件", text)
    assert "tests/...::test_..." in text
    assert "人工：" in text
    assert "跨层必列测试清单" in text
    assert "测试文件" in text
    assert "回归影响面" in text
    assert "确认无影响时写「无」并说明理由" in text
    assert "不得打 `ready-for-dev`" in text
    assert "finhub.pm.issue_lint.lint_issue_body" in text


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


def test_issue_lint_rejects_invalid_limits_and_non_text_body():
    with pytest.raises(TypeError):
        lint_issue_body(None)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        lint_issue_body(_make_issue(), max_ac=0)
    with pytest.raises(ValueError):
        lint_issue_body(_make_issue(), max_ac=6)


def test_issue_lint_reports_all_violations_in_one_pass():
    body = _make_issue(ac_count=6, mapped=False, regression="无")
    result = lint_issue_body(body)

    assert result.ok is False
    assert {"ac-limit", "ac-unmapped", "regression-no-reason"} <= set(result.codes)


def test_technical_docs_document_pm_issue_lint_contract():
    text = _read(TECHNICAL / "ARCHITECTURE.md")

    assert "src/finhub/pm/issue_lint.py" in text
    assert "tests/test_pm_issue_lint.py" in text
    assert "lint_issue_body" in text
    assert "ac-limit" in text
    assert "回归影响面" in text
    assert "ac_count" in text
    assert "--body-file" in text
    assert (
        "test_issue_lint_rejects_six_acs_and_requires_small_steps" in text
    )
    assert "test_issue_lint_does_not_treat_regression_section_as_cross_layer" in text
    assert "test_issue_lint_does_not_borrow_test_ref_from_next_layer" in text
    assert "test_issue_lint_reason_uses_effective_max_ac" in text
    assert "只看改动声明" in text
    assert "同一行的行首标签" in text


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
    """前端字段标签必须与引擎「单边过户费率」口径一致。

    main 的 ``backtest.js`` 已经是「单边过户费率（买卖各收一次）」，
    本 PR 无需改前端；用例用于锁定文案，防止后续回退成「双边」。
    """
    js = _read(ROOT / "src" / "finhub" / "web" / "static" / "js" / "pages" / "backtest.js")
    assert "单边过户费率" in js
    assert "双边过户费率" not in js
