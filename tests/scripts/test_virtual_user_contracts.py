"""虚拟用户四级场景与反馈分类的确定性契约测试。

``.agents/scripts/virtual_user_runner.py`` 是 Agent 侧脚本，不随包安装；
这里用文件路径加载，专门锁住「模型回填非法值不得静默污染 Issue」的边界：
- 明显非法的 ``scenario_tier`` 必须降级到 L1；
- 非法/缺失 ``category`` 必须归为 ``bug``；
- 模型回填的非法层级回退到本次真实执行层级，而不是再次猜测。
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = ROOT / ".agents" / "scripts" / "virtual_user_runner.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("virtual_user_runner_under_test", RUNNER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return _load_runner()


@pytest.mark.parametrize(
    ("persona", "expected"),
    [
        ("新手用户", "L1"),
        ("边界探索者", "L2"),
        ("高并发重度用户", "L3"),
        ("量化组合实战员", "L4"),
    ],
)
def test_persona_maps_to_expected_tier(runner, persona: str, expected: str) -> None:
    assert runner.resolve_scenario_tier(persona, "") == expected


def test_explicit_valid_tier_overrides_persona(runner) -> None:
    assert runner.resolve_scenario_tier("新手用户", "L4") == "L4"
    assert runner.resolve_scenario_tier("量化组合实战员", " L2 ") == "L2"


@pytest.mark.parametrize("bad_tier", ["L5", "l4", "tier-3", "  L9  "])
def test_invalid_scenario_tier_degrades_to_l1(runner, bad_tier: str) -> None:
    """QA 阻塞项：非法场景层级必须显式、可断言地降级到 L1。"""
    assert runner.resolve_scenario_tier("高并发重度用户", bad_tier) == "L1"


def test_unknown_persona_without_tier_degrades_to_l1(runner) -> None:
    assert runner.resolve_scenario_tier("未知画像", "") == "L1"
    assert runner.resolve_scenario_tier("未知画像", "   ") == "L1"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("bug", "bug"),
        ("ux_gap", "ux_gap"),
        ("capability_gap", "capability_gap"),
        ("  capability_gap  ", "capability_gap"),
        ("security", "bug"),
        ("", "bug"),
        (None, "bug"),
        (123, "bug"),
    ],
)
def test_category_normalization_never_leaks_unknown_values(runner, raw, expected: str) -> None:
    """QA 阻塞项：非法分类必须归为 bug，不能把自由文本写进 Issue 元信息。"""
    assert runner.normalize_category(raw) == expected


@pytest.mark.parametrize(
    ("raw", "fallback", "expected"),
    [
        ("L2", "L3", "L2"),
        ("  L4  ", "L2", "L4"),
        ("L9", "L3", "L3"),
        ("", "L4", "L4"),
        (None, "L1", "L1"),
    ],
)
def test_model_returned_tier_falls_back_to_executed_tier(
    runner, raw, fallback: str, expected: str
) -> None:
    assert runner.normalize_tier(raw, fallback) == expected


def test_issue_body_prefixes_machine_readable_metadata(runner) -> None:
    body = runner.build_issue_body(
        tier="L4", category="capability_gap", body="### 复现步骤\n..."
    )
    assert body.startswith("> Meta: scenario_tier=`L4`, category=`capability_gap`\n\n")
    assert body.endswith("### 复现步骤\n...")


def test_extract_json_accepts_fenced_payload(runner) -> None:
    payload = runner._extract_json(
        '```json\n{"has_issue": false, "severity": "None"}\n```'
    )
    assert payload == {"has_issue": False, "severity": "None"}


def test_extract_json_accepts_plain_payload(runner) -> None:
    payload = runner._extract_json('{"has_issue": true, "severity": "High"}')
    assert payload["severity"] == "High"
