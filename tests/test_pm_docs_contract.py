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
            assert "0.001%" in text, name
            assert "每边" in text or "单边" in text, name
        for stale in ("当前未单列", "未单独计费", "深市股票、ETF 与可转债 `0.0%`"):
            assert stale not in text, (name, stale)

    api_spec = _read(TECHNICAL / "API_SPEC.md")
    plateau_doc = _read(TECHNICAL / "backtest5m.md")
    for text in (api_spec, plateau_doc):
        assert not re.search(r'"min_oos_days"\s*:\s*(?:252|126)', text)
    assert "| `min_oos_days` | 30 |" in plateau_doc
    if "min_oos_days=252" in plateau_doc:
        assert "历史实测参数" in plateau_doc and "当前默认 `30`" in plateau_doc

    # 新增的引擎级用例必须出现在可复跑验收表中，避免「有测试但文档不引用」。
    assert "test_st_explicit_5pct_limit_locks_minus_5pct_one_word_bar" in plateau_doc
    assert "test_transfer_fee_is_charged_per_side_at_0_001_pct" in plateau_doc
