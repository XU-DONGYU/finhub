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

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ARCHITECTURE = PROJECT_ROOT / "docs" / "technical" / "ARCHITECTURE.md"


def _section() -> str:
    text = ARCHITECTURE.read_text(encoding="utf-8")
    return text.split("### 9.1", 1)[1].split("## 10.", 1)[0]


def _canonical_refs() -> list[tuple[str, str]]:
    refs: list[tuple[str, str]] = []
    current_file: str | None = None
    for token in re.findall(r"`([^`]+)`", _section()):
        for part in re.split(r"[、,]", token):
            part = part.strip()
            if "::" not in part:
                continue
            if part.startswith("tests/"):
                current_file, name = part.split("::", 1)
            elif part.startswith("::") and current_file:
                name = part[2:]
            else:
                continue
            refs.append((current_file, name))
    return refs


def _test_functions(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.name.startswith("test_")
    }


def test_architecture_evidence_ids_exist():
    refs = _canonical_refs()

    assert refs, "ARCHITECTURE.md §9.1 未解析到任何测试锚点"
    missing: list[str] = []
    for filename, name in refs:
        path = PROJECT_ROOT / filename
        if not path.is_file():
            missing.append(f"{filename}（文件不存在）")
            continue
        if name not in _test_functions(path):
            missing.append(f"{filename}::{name}")

    assert not missing, "§9.1 引用了不存在的测试：\n" + "\n".join(missing)


@pytest.mark.parametrize(
    ("filename", "name"),
    [
        ("tests/test_backtest5m_limit_pct.py", "test_growth_board_default_limit_blocks_flat_limit_up_bar"),
        ("tests/test_config_defaults.py", "test_router_defaults_match_service_constants"),
        ("tests/test_fees.py", "test_transfer_fee_is_not_charged_on_stamp_tax"),
    ],
)
def test_key_evidence_is_listed_in_canonical_table(filename, name):
    assert (filename, name) in _canonical_refs()
