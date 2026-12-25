"""5 分钟独立回测的无缓存路径：只读本地 SQLite，不自动下载。

覆盖两件事：
1. `GET /backtest5m/options` 在缓存为空/缺失时返回空 codes，HTTP 200；
2. 指定未缓存代码运行回测时返回明确 400，并回显缓存里已有哪些代码，
   全程不调用应用层补数（IntradayRepository）。
"""
from __future__ import annotations

import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from finhub.api.routers import backtest as ensure_router
from finhub.backtest5m import data, router
from finhub.services import intraday_ensure

# 契约要求 message 中给出可直接复制的补数命令，而不是只提示「检查环境变量」。
_EXPECTED_ENSURE = (
    "curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/ensure "
    '-H "Content-Type: application/json" -d \'{"code":"600000"}\''
)


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    app.include_router(ensure_router.router, prefix="/api/v1")
    return TestClient(app)


def _write_cache(path, *, codes: tuple[str, ...] = ()) -> None:
    conn = sqlite3.connect(path)
    conn.execute(
        """CREATE TABLE bars (
               code TEXT, frequency TEXT, adjustflag TEXT,
               timestamp TEXT, trading_day TEXT,
               open REAL, high REAL, low REAL, close REAL,
               volume REAL, amount REAL,
               PRIMARY KEY (code, frequency, adjustflag, timestamp)
           )"""
    )
    for code in codes:
        conn.execute(
            "INSERT INTO bars VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (code, "5", "2", "2026-11-26 09:35:00", "2026-11-26",
             4.0, 4.1, 3.9, 4.05, 1000, 4050),
        )
    conn.commit()
    conn.close()


class _NoDownloadRepository:
    """一旦被实例化就失败：无缓存路径不允许触发任何数据源补数。"""

    def __init__(self, *args, **kwargs):
        raise AssertionError("backtest5m 无缓存路径不应构造 IntradayRepository")


@pytest.fixture()
def no_download(monkeypatch):
    monkeypatch.setattr(intraday_ensure, "IntradayRepository", _NoDownloadRepository)


def test_options_empty_cache_returns_empty_codes_without_download(tmp_path, monkeypatch,
                                                                 no_download):
    missing = tmp_path / "missing-intraday.sqlite3"
    monkeypatch.setenv(data.ENV_CACHE, str(missing))

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["codes"] == []
    assert payload["data"]["cache_available"] is False
    message = payload["data"]["message"]
    assert "缓存不存在" in message
    assert str(missing) in message, "message 应保留当前探测路径"
    assert "FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3" in message
    assert _EXPECTED_ENSURE in message, "message 应给出可复制的串行补数命令"
    assert not missing.exists(), "读 options 不应创建缓存文件"


def test_options_cache_with_no_bars_returns_empty_codes(tmp_path, monkeypatch, no_download):
    cache = tmp_path / "empty.sqlite3"
    _write_cache(cache)
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["codes"] == []
    assert payload["data"]["cache_available"] is True
    message = payload["data"]["message"]
    assert "没有 5 分钟" in message
    assert str(cache) in message, "message 应保留当前探测路径"
    assert "FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3" in message
    assert _EXPECTED_ENSURE in message, "message 应给出可复制的串行补数命令"


def test_options_unreadable_cache_keeps_recovery_hint(tmp_path, monkeypatch, no_download):
    cache = tmp_path / "broken.sqlite3"
    cache.write_text("not a sqlite database", encoding="utf-8")
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["codes"] == []
    assert payload["data"]["cache_available"] is False
    message = payload["data"]["message"]
    assert "缓存不存在" in message
    assert str(cache) in message
    assert "FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3" in message
    assert _EXPECTED_ENSURE in message


def test_run_uncached_code_fails_with_cached_code_list(tmp_path, monkeypatch, no_download):
    cache = tmp_path / "one-code.sqlite3"
    _write_cache(cache, codes=("sh.600000",))
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = _client().post("/api/v1/backtest5m/run", json={"code": "000001"})

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "缓存中没有 sz.000001 的 5 分钟数据" in detail
    assert "sh.600000" in detail, "失败信息必须回显缓存里已有哪些代码"
    assert not (tmp_path / "downloads").exists()


@pytest.mark.parametrize(
    "path",
    ["/api/v1/backtest5m/plateau", "/api/v1/backtest5m/optimize"],
)
def test_heavy_endpoints_missing_cache_do_not_download(
    tmp_path, monkeypatch, no_download, path
):
    missing = tmp_path / "missing-intraday.sqlite3"
    monkeypatch.setenv(data.ENV_CACHE, str(missing))

    response = _client().post(path, json={"code": "000001", "n_trials": 1})

    assert response.status_code == 400
    assert "缓存不存在" in response.json()["detail"]
    assert not missing.exists(), "回测/寻优不应创建缓存文件，也不应触发补数"
