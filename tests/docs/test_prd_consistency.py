"""PRD / BACKLOG / ROADMAP 文档一致性（PR #78 QA 返工 P0-1/P0-2）。

这些断言只读文本，防止：
* PRD 同一小节被复制成两份、子单编号互相冲突；
* ROADMAP 对同一 Issue 同时出现 ``[ ]`` 与 ``[x]``；
* 三份产品文档对 #70 子单编号（#74/#75）各说各话；
* 「5 分钟回测」在 PRD 中被写成不存在的独立路由。
"""
from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRODUCT = PROJECT_ROOT / "docs" / "product"


def _read(name: str) -> str:
    return (PRODUCT / name).read_text(encoding="utf-8")


def test_prd_no_duplicate_section_headers():
    text = _read("PRD.md")
    headers = re.findall(r"^###\s+3\.2\s+.*$", text, re.M)
    assert len(headers) == 1, f"PRD 3.2 章节重复: {headers}"


def test_issue_numbers_consistent_across_docs():
    documents = {
        "PRD": _read("PRD.md"),
        "BACKLOG": _read("BACKLOG.md"),
        "ROADMAP": _read("ROADMAP.md"),
    }
    for name, text in documents.items():
        assert "#74" in text, f"{name} 缺少 track 空态子单 #74"
        assert "#75" in text, f"{name} 缺少 CLI sync 子单 #75"
        assert "#76" not in text, f"{name} 残留旧编号 #76"
        assert "#77" not in text, f"{name} 残留旧编号 #77"


def test_roadmap_no_conflicting_status_for_same_issue():
    text = _read("ROADMAP.md")
    for issue in ("#70", "#74", "#75"):
        lines = [line for line in text.splitlines() if issue in line]
        states = {line.strip().startswith("- [x]") for line in lines}
        assert len(states) <= 1, f"{issue} 状态冲突: {lines}"


def test_prd_scenario_routes_match_user_guide():
    """5 分钟回测落在 #/grid；#/backtest 只作兼容重定向。"""
    prd = _read("PRD.md")
    guide = _read("USER_GUIDE.md")

    assert "`#/grid` 的 5 分钟回测" in prd
    assert "旧 `#/backtest` 仅作兼容重定向" in prd
    assert "旧链接 `#/backtest` 会自动重定向" in guide
    # 三大场景必须都能在手册导航表里找到。
    for route in ("`#/screener`", "`#/grid`", "`#/track`"):
        assert route in guide, f"USER_GUIDE 缺少场景路由 {route}"
