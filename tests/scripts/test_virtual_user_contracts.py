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


def _empty_db_client(tmp_path: Path, monkeypatch):
    """在仓库外构造只跑过 ``initdb`` 的空库，复现 L1 冷启动真实首屏。"""
    from fastapi.testclient import TestClient

    from finhub.api.app import create_app
    from finhub.api.deps import get_db, reset_state
    from finhub.config import get_settings

    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    get_settings.cache_clear()
    reset_state()
    get_db().init()
    return TestClient(create_app())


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


def test_l1_empty_db_cold_start_has_no_misleading_no_target_message(
    tmp_path: Path, monkeypatch
) -> None:
    """L1 冷启动：空库必须用 ``has_run`` / ``has_sync`` 区分「尚未执行」与「无标的」。"""
    client = _empty_db_client(tmp_path, monkeypatch)

    responses = [
        client.get("/api/v1/health"),
        client.get("/api/v1/screener/items", params={"asset": "stock"}),
        client.get("/api/v1/screener/assets"),
        client.get("/api/v1/track/main-force"),
        client.get("/api/v1/overlap/indices"),
    ]
    for response in responses:
        assert response.status_code == 200, response.text
        assert "暂无合格标的" not in response.text, "空库不得伪装成筛选后无标的"

    assert responses[0].json()["data"]["db"] is True

    screener = responses[1].json()["data"]
    assert screener["has_run"] is False
    assert screener["run_id"] is None
    assert screener["total"] == 0
    assert screener["items"] == []

    assets = responses[2].json()["data"]
    assert assets["has_run"] is False
    assert assets["run_id"] is None
    assert all(item["total"] == 0 and item["passed"] == 0 for item in assets["assets"])

    track = responses[3].json()["data"]
    assert track["has_sync"] is False
    assert track["has_data"] is False
    assert track["forces"] == []
    assert track["clues"] == []

    overlap = responses[4].json()["data"]
    assert overlap["has_sync"] is False
    assert overlap["weight_date"] is None
    assert overlap["dates"] == []
    assert overlap["indices"], "空库仍应返回可展示的指数清单"


@pytest.mark.parametrize(
    (
        "code",
        "asset",
        "board",
        "price_limit_pct",
        "stamp_tax_pct",
        "transfer_fee_pct",
        "tick_size",
        "lot_size",
        "t_plus",
    ),
    [
        ("600000", "stock", "main", 9.9, 0.05, 0.001, 0.01, 100, 1),
        ("510300", "etf", "etf", 9.9, 0.0, 0.0, 0.001, 100, 1),
        ("300888", "stock", "chinext", 19.9, 0.05, 0.001, 0.01, 100, 1),
        ("113050", "cb", "convertible_bond", 19.9, 0.0, 0.0, 0.001, 10, 0),
    ],
)
def test_l2_a_share_rules_are_exposed_without_market_cache(
    tmp_path: Path,
    monkeypatch,
    code: str,
    asset: str,
    board: str,
    price_limit_pct: float,
    stamp_tax_pct: float,
    transfer_fee_pct: float,
    tick_size: float,
    lot_size: int,
    t_plus: int,
) -> None:
    """L2 规则回归：主板/ETF/创业板/可转债口径不依赖 5 分钟缓存是否就绪。"""
    client = _empty_db_client(tmp_path, monkeypatch)
    response = client.get("/api/v1/backtest5m/trade-rules", params={"code": code})
    assert response.status_code == 200, response.text

    rules = response.json()["data"]
    assert rules["asset"] == asset
    assert rules["board"] == board
    assert rules["price_limit_pct"] == pytest.approx(price_limit_pct)
    assert rules["stamp_tax_pct"] == pytest.approx(stamp_tax_pct)
    assert rules["transfer_fee_pct"] == pytest.approx(transfer_fee_pct)
    assert rules["tick_size"] == pytest.approx(tick_size)
    assert rules["lot_size"] == lot_size
    assert rules["t_plus"] == t_plus


def test_l2_empty_code_returns_readable_chinese_validation_message(
    tmp_path: Path, monkeypatch
) -> None:
    """L2 边界输入：空代码必须是统一信封 + 中文提示，不泄漏内部校验栈。"""
    client = _empty_db_client(tmp_path, monkeypatch)
    response = client.post("/api/v1/backtest5m/run", json={"code": ""})
    assert response.status_code == 400

    error = response.json()["error"]
    assert set(error) == {"code", "message"}
    assert error["code"] == "INVALID_ARGUMENT"
    assert error["message"].startswith("参数校验失败：")
    assert "代码" in error["message"]
    assert "不能为空" in error["message"]
    for leaked in (
        "string_too_short",
        "string_too_long",
        "greater_than_equal",
        "less_than_equal",
        "json_invalid",
        "value_error",
    ):
        assert leaked not in error["message"]
