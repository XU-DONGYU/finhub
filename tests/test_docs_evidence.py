"""ARCHITECTURE §9.1 的证据链自检。

§9.1 是 5 分钟回测口径的唯一事实来源；本用例静态解析该表引用的
``tests/...py::test_...``，确认对应测试函数真实存在，避免文档先于
实现漂移或改名后无人发现。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ARCHITECTURE = PROJECT_ROOT / "docs" / "technical" / "ARCHITECTURE.md"

# PRD §2.2 / API_SPEC 映射表要求的 A 股规则黄金用例。
REQUIRED_RULE_TESTS = {
    "test_same_day_buy_cannot_be_sold",
    "test_limit_locked_bar_is_not_matched",
    "test_limit_up_locked_bar_is_not_sold",
    "test_limit_down_locked_flat_bar_blocks_stop_liquidation",
    "test_zero_volume_suspended_bar_does_not_trade",
    "test_zero_volume_bar_blocks_stop_liquidation",
    "test_slippage_moves_buy_and_sell_fills",
    "test_limit_down_blocks_open_stop_liquidation",
    "test_etf_sell_has_zero_stamp_tax_and_transfer_fee",
}


def _section() -> str:
    text = ARCHITECTURE.read_text(encoding="utf-8")
    return text.split("### 9.1", 1)[1].split("## 10.", 1)[0]


def _refs_in_text(text: str) -> list[tuple[str, str]]:
    """解析文档中 ``` `tests/...py::test_...` ``` 及紧邻的 `::test_...` 引用。"""
    refs: list[tuple[str, str]] = []
    current_file: str | None = None
    for token in re.findall(r"`([^`]+)`", text):
        for part in re.split(r"[、,]", token):
            part = part.strip()
            if part.startswith("tests/") and "::" in part:
                current_file, _, rest = part.partition("::")
                if "..." in current_file:
                    # 文档中的占位示例 ``tests/...::test_...``，不是真实锚点。
                    continue
                for name in rest.split("::"):
                    if name.startswith("test_") and name != "test_...":
                        refs.append((current_file, name))
            elif part.startswith("::") and current_file:
                for name in part[2:].split("::"):
                    if name.startswith("test_"):
                        refs.append((current_file, name))
    return refs


def _canonical_refs() -> list[tuple[str, str]]:
    return _refs_in_text(_section())


def _doc_files() -> list[Path]:
    """所有需要接受「文档引用 → 测试定义」反向校验的文档。"""
    files = [
        *sorted((PROJECT_ROOT / "docs" / "technical").glob("*.md")),
        *sorted((PROJECT_ROOT / "docs" / "product").glob("*.md")),
        PROJECT_ROOT / ".agents" / "prompts" / "pm.md",
    ]
    return [path for path in files if path.is_file()]


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def _missing_refs(refs: list[tuple[str, str]]) -> list[str]:
    missing: list[str] = []
    for filename, name in refs:
        path = PROJECT_ROOT / filename
        if not path.is_file():
            missing.append(f"{filename}（文件不存在）")
            continue
        if name not in _test_functions(path):
            missing.append(f"{filename}::{name}")
    return missing


def test_architecture_evidence_ids_exist():
    refs = _canonical_refs()

    assert refs, "ARCHITECTURE.md §9.1 未解析到任何测试锚点"
    missing = _missing_refs(refs)
    assert not missing, "§9.1 引用了不存在的测试：\n" + "\n".join(missing)


def test_all_doc_test_references_exist():
    """反向校验：文档引用的每个测试函数都必须能在 tests/ 中找到定义。"""
    refs: list[tuple[str, str]] = []
    for path in _doc_files():
        refs.extend(_refs_in_text(path.read_text(encoding="utf-8")))

    assert refs, "文档中未解析到任何 tests/...py::test_... 锚点"
    missing = _missing_refs(refs)
    assert not missing, "文档引用了不存在的测试：\n" + "\n".join(sorted(set(missing)))


def test_prd_rule_tests_exist_in_rules_suite():
    """PRD §2.2 的 T+1 / 一字板 / 停牌 / 滑点 / 止损证据必须可收集。"""
    names = _test_functions(PROJECT_ROOT / "tests" / "test_backtest5m_rules.py")
    missing = sorted(REQUIRED_RULE_TESTS - names)
    assert not missing, "test_backtest5m_rules.py 缺少 PRD 黄金用例：" + ", ".join(missing)


@pytest.mark.parametrize(
    ("filename", "name"),
    [
        ("tests/test_backtest5m_limit_pct.py", "test_growth_board_default_limit_blocks_flat_limit_up_bar"),
        ("tests/test_config_defaults.py", "test_router_defaults_match_service_constants"),
        ("tests/test_fees.py", "test_transfer_fee_is_not_charged_on_stamp_tax"),
        ("tests/test_backtest5m_rules.py", "test_same_day_buy_cannot_be_sold"),
        ("tests/test_backtest5m_rules.py", "test_zero_volume_suspended_bar_does_not_trade"),
        ("tests/test_backtest5m_rules.py", "test_zero_volume_bar_blocks_stop_liquidation"),
        ("tests/test_backtest5m_rules.py", "test_missing_volume_field_keeps_legacy_matching"),
        ("tests/test_backtest5m_concurrent.py", "test_ensure_endpoint_coalesces_same_code_singleflight"),
    ],
)
def test_key_evidence_is_listed_in_canonical_table(filename, name):
    assert (filename, name) in _canonical_refs()
