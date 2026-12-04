"""PR #104 / Issue #103 QA：``/backtest5m/run`` 回显解析后的涨跌停口径。

覆盖两层契约：
1. ``/run`` 响应必须带 ``resolved.price_limit_pct``，并与 ``config/context``
   一致；显式值 / ``0`` 关闭必须原样回显。
2. 板块推导必须真正被引擎用于一字板判定（PRD §2.2），而不只是响应字段。
3. ``/backtest5m/trade-rules`` 在本地没有 5 分钟缓存时也能验证各板块阈值，
   这是部署冒烟不依赖缓存标的的可观测入口。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle, write_cache  # noqa: E402

from finhub.backtest5m import data, router  # noqa: E402


def _client(monkeypatch, db: Path) -> TestClient:
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    return TestClient(app)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    return _client(monkeypatch, db)


def test_run_response_echoes_resolved_board_default(client):
    response = client.post("/api/v1/backtest5m/run", json={"code": "600000"})
    assert response.status_code == 200
    result = response.json()["data"]

    resolved = result["resolved"]
    assert resolved["code"] == "sh.600000"
    assert resolved["asset"] == "stock"
    assert resolved["board"] == "main"
    assert resolved["board_detected"] is True
    assert resolved["price_limit_pct"] == 9.9
    assert resolved["price_limit_source"] == "board_default"
    assert resolved["stamp_tax_pct"] == pytest.approx(0.05)
    assert resolved["transfer_fee_pct"] == pytest.approx(0.001)
    assert resolved["tick_size"] == pytest.approx(0.01)
    assert resolved["lot_size"] == 100
    assert resolved["t_plus"] == 1

    # 三个字段必须同源，避免前端/审计读到两份不同的阈值。
    assert result["config"]["price_limit_pct"] == resolved["price_limit_pct"]
    assert result["context"]["price_limit_pct"] == resolved["price_limit_pct"]


def test_run_explicit_override_is_echoed_as_explicit(client):
    response = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "price_limit_pct": 5.0},
    )
    assert response.status_code == 200
    result = response.json()["data"]

    assert result["resolved"]["price_limit_pct"] == 5.0
    assert result["resolved"]["price_limit_source"] == "explicit"
    assert result["config"]["price_limit_pct"] == 5.0
    assert result["context"]["price_limit_pct"] == 5.0


def test_run_explicit_zero_disables_limit_and_is_echoed(client):
    response = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "price_limit_pct": 0},
    )
    assert response.status_code == 200
    result = response.json()["data"]

    assert result["resolved"]["price_limit_pct"] == 0.0
    assert result["resolved"]["price_limit_source"] == "explicit"
    assert result["config"]["price_limit_pct"] == 0.0
    assert result["context"]["price_limit_pct"] == 0.0


@pytest.mark.parametrize(
    ("code", "expected", "board"),
    [
        ("600000", 9.9, "main"),
        ("000001", 9.9, "main"),
        ("300750", 19.9, "chinext"),
        ("688981", 19.9, "star"),
        ("830799", 29.9, "bse"),
        ("430047", 29.9, "bse"),
        ("999999", 9.9, "main"),
    ],
)
def test_trade_rules_endpoint_works_without_market_cache(
    tmp_path, monkeypatch, code, expected, board
):
    # 显式指向不存在的缓存：交易规则解析不得依赖行情文件。
    client = _client(monkeypatch, tmp_path / "missing.sqlite3")

    response = client.get("/api/v1/backtest5m/trade-rules", params={"code": code})

    assert response.status_code == 200
    resolved = response.json()["data"]
    assert resolved["price_limit_pct"] == expected
    assert resolved["board"] == board
    assert resolved["price_limit_source"] == "board_default"
    if code == "999999":
        assert resolved["board_detected"] is False
        assert resolved["price_limit_pct"] > 0, "未知代码不得静默关闭规则"


def test_trade_rules_endpoint_respects_explicit_override(tmp_path, monkeypatch):
    client = _client(monkeypatch, tmp_path / "missing.sqlite3")

    response = client.get(
        "/api/v1/backtest5m/trade-rules",
        params={"code": "300750", "price_limit_pct": 5.0},
    )

    assert response.status_code == 200
    resolved = response.json()["data"]
    assert resolved["price_limit_pct"] == 5.0
    assert resolved["price_limit_source"] == "explicit"
    assert resolved["board"] == "chinext"


def test_trade_rules_endpoint_rejects_invalid_code(tmp_path, monkeypatch):
    client = _client(monkeypatch, tmp_path / "missing.sqlite3")

    response = client.get("/api/v1/backtest5m/trade-rules", params={"code": "not-a-code"})

    assert response.status_code == 400
    assert "证券代码格式错误" in response.json()["detail"]


def test_run_uses_resolved_limit_for_one_word_limit_up(tmp_path, monkeypatch):
    """PRD §2.2：主板默认 9.9% 必须真正锁死一字涨停日。

    构造 600000 的一根 +10% 全平 bar（高于 9.9% 容差阈值），默认运行应
    将该日 48 根 bar 全部标记为锁死且不成交；显式 0 关闭后同一数据不再锁死。
    """
    db, daily, bars_5m = default_bundle(tmp_path / "cache.sqlite3")
    days = sorted({str(bar["trading_day"]) for bar in bars_5m})
    target = days[30]
    previous = days[29]
    previous_close = [
        float(bar["close"]) for bar in bars_5m if str(bar["trading_day"]) == previous
    ][-1]
    limit_price = round(previous_close * 1.10, 2)
    for bar in bars_5m:
        if str(bar["trading_day"]) == target:
            bar.update(
                open=limit_price,
                high=limit_price,
                low=limit_price,
                close=limit_price,
                volume=100_000.0,
                amount=limit_price * 100_000.0,
            )
    db = write_cache(tmp_path / "one-word.sqlite3", daily_bars=daily, bars_5m=bars_5m)
    client = _client(monkeypatch, db)

    locked_response = client.post("/api/v1/backtest5m/run", json={"code": "600000"})
    assert locked_response.status_code == 200
    locked = locked_response.json()["data"]
    assert locked["resolved"]["price_limit_pct"] == 9.9
    assert locked["context"]["limit_locked_days"] == [target]
    assert locked["context"]["limit_locked_bars"] == 48
    assert all(trade["trading_day"] != target for trade in locked["trades"])

    unlocked_response = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "price_limit_pct": 0},
    )
    assert unlocked_response.status_code == 200
    unlocked = unlocked_response.json()["data"]
    assert unlocked["resolved"]["price_limit_pct"] == 0.0
    assert unlocked["context"]["limit_locked_bars"] == 0
    assert unlocked["context"]["limit_locked_days"] == []
