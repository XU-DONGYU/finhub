"""USER_GUIDE / API_SPEC 对 `/backtest5m/options` 与空 code 的可测契约。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_backtest5m_helpers import write_cache  # noqa: E402

from finhub.backtest5m import data, service  # noqa: E402


def _assert_empty_codes_message(payload: dict) -> str:
    assert payload["ok"] is True
    body = payload["data"]
    assert body["codes"] == []
    message = body["message"]
    assert isinstance(message, str) and message
    # 文案必须同时给出「补哪个文件」和「改哪个环境变量」，用户才能自助修复。
    assert "intraday.sqlite3" in message
    assert data.ENV_CACHE in message
    return message


def test_options_without_cache_explains_how_to_fix(api_client):
    response = api_client.get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["cache_available"] is False
    message = _assert_empty_codes_message(response.json())
    assert "缓存不存在" in message
    assert data.ENV_CACHE in message


def test_options_with_empty_cache_explains_min_bars(api_client, tmp_path, monkeypatch):
    # 文件存在、bars 表可读，但没有任何达到 min_bars_5m 的标的。
    cache = write_cache(tmp_path / "empty.sqlite3", daily_bars=[], bars_5m=[])
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = api_client.get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    body = response.json()["data"]
    assert body["cache_available"] is True
    message = _assert_empty_codes_message(response.json())
    assert str(service.MIN_BARS_5M) in message
    assert "缓存中没有" in message


@pytest.mark.parametrize("body", [{"code": ""}, {}])
def test_empty_code_returns_readable_validation_error(api_client, body):
    """#40 已修复：不再把 pydantic 的 type/loc/input 原文返回给客户端。"""
    response = api_client.post("/api/v1/backtest5m/run", json=body)

    assert response.status_code == 400
    payload = response.json()
    assert payload["ok"] is False
    error = payload["error"]
    assert set(error) == {"code", "message"}
    assert error["code"] == "INVALID_ARGUMENT"
    assert error["message"] == "参数校验失败：代码不能为空"
    assert "pydantic" not in response.text.lower()
    for leaked in ("string_too_short", "string_too_long", "loc", "input"):
        assert leaked not in response.text
