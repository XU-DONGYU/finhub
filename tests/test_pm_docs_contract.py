"""Docs-as-Code 契约：PM 对账可测性与 #79 技术手册口径。

这些用例不访问网络，只读仓库内文档；目的是让「文档已同步」也有可复跑的
`tests/...::test_...` 证据，而不是只靠人工 review。
"""
from __future__ import annotations

import re
from pathlib import Path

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


def test_pm_prompt_issue_sizing_criteria_are_mechanically_checkable():
    """拆单口径必须留下可被 CI 机械核对的判据，避免只靠主观「范围收敛」。"""
    text = _read(ROOT / ".agents" / "prompts" / "pm.md")

    assert "1-2 个核心文件" not in text
    assert "AC 上限 ≤ 5 条" in text
    assert "tests/...::test_..." in text
    assert "人工：" in text
    assert "跨层必列测试清单" in text
    assert "测试文件" in text
    assert "回归影响面" in text
    assert "不得打 `ready-for-dev`" in text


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
