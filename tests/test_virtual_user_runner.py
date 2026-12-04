"""PR #105 返工：虚拟用户本地去重与 JSON 解析边界。

QA 指出 ``difflib`` 阈值 0.55 会把「收益率为负/为正」「股票/ETF」等
真实差异误判为重复，从而静默丢弃缺陷。这里锁定 0.90 阈值、数值护栏
与「已关闭超过 7 天不再参与」三条行为。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".agents" / "scripts" / "virtual_user_runner.py"


def _load_runner():
    spec = importlib.util.spec_from_file_location("virtual_user_runner_under_test", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def runner():
    return _load_runner()


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def _issue(number: int, title: str, state: str = "OPEN", closed_at: str | None = None) -> dict:
    return {
        "number": number,
        "title": title,
        "state": state,
        "closedAt": closed_at,
    }


def test_default_threshold_is_not_too_low(runner):
    assert runner.SIMILARITY_THRESHOLD >= 0.80


def test_same_title_is_deduplicated(runner):
    issues = [_issue(7, "[VU][新手] 5 分钟回测手续费明显偏高")]
    assert runner._find_similar_issue(
        "[VU][边界] 5 分钟回测手续费明显偏高", issues, now=NOW
    ) == 7


def test_positive_and_negative_return_are_not_deduplicated(runner):
    issues = [_issue(11, "[VU][新手] 回测收益率为负")]
    assert runner._find_similar_issue(
        "[VU][新手] 回测收益率为正", issues, now=NOW
    ) is None


def test_stock_and_etf_fee_issue_are_not_deduplicated(runner):
    issues = [_issue(12, "[VU][边界] ETF 印花税错误")]
    assert runner._find_similar_issue(
        "[VU][边界] 股票印花税错误", issues, now=NOW
    ) is None


def test_numeric_difference_is_not_deduplicated(runner):
    issues = [_issue(13, "[VU][边界] ETF 印花税 0.1% 错误")]
    assert runner._find_similar_issue(
        "[VU][边界] ETF 印花税 0.05% 错误", issues, now=NOW
    ) is None


def test_recent_closed_issue_still_deduplicates(runner):
    closed_at = (NOW - timedelta(days=1)).isoformat()
    issues = [_issue(14, "[VU][新手] 回测收益率为负", "CLOSED", closed_at)]
    assert runner._find_similar_issue(
        "[VU][新手] 回测收益率为负", issues, now=NOW
    ) == 14


def test_old_closed_issue_no_longer_deduplicates(runner):
    closed_at = (NOW - timedelta(days=30)).isoformat()
    issues = [_issue(15, "[VU][新手] 回测收益率为负", "CLOSED", closed_at)]
    assert runner._find_similar_issue(
        "[VU][新手] 回测收益率为负", issues, now=NOW
    ) is None


def test_normalize_strips_persona_prefix_and_whitespace(runner):
    assert runner._normalize_issue_title("  [VU][边界]   ETF   印花税错误 ") == "etf 印花税错误"


def test_extract_json_accepts_plain_and_fenced(runner):
    assert runner._extract_json('{"has_issue": false}') == {"has_issue": False}
    assert runner._extract_json('```json\n{"has_issue": true}\n```') == {"has_issue": True}


def test_extract_json_rejects_non_json(runner):
    with pytest.raises(Exception):
        runner._extract_json("not a json")
