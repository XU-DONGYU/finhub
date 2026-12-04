"""#40 回归：空 code 返回 400 + 中文文案，不透出 pydantic 原文（AC8）。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from finhub.api.app import create_app


def test_empty_code_returns_400_chinese_message_without_pydantic_internals():
    client = TestClient(create_app())

    response = client.post("/api/v1/backtest5m/run", json={"code": ""})

    assert response.status_code == 400
    payload = response.json()
    assert payload["ok"] is False
    assert set(payload["error"]) == {"code", "message"}
    assert payload["error"]["code"] == "INVALID_ARGUMENT"
    assert payload["error"]["message"] == "参数校验失败：代码不能为空"
    lowered = response.text.lower()
    assert "pydantic" not in lowered
    for leaked in (
        "string_too_short",
        "min_length",
        "loc",
        "input",
        "ctx",
    ):
        assert leaked not in lowered


def test_missing_code_uses_same_friendly_message():
    client = TestClient(create_app())

    response = client.post("/api/v1/backtest5m/run", json={})

    assert response.status_code == 400
    assert response.json()["error"]["message"] == "参数校验失败：代码不能为空"
