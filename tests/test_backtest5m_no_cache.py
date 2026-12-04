"""5 分钟独立回测的无缓存路径：只读本地 SQLite，不自动下载。

覆盖四件事：
1. `GET /backtest5m/options` 在缓存缺失/不可读/为空时返回空 codes，HTTP 200，
   并通过 ``cache_status`` 区分 missing / unreadable / empty；
2. 只读探测不创建、不改写缓存文件，也不产生 journal/wal/shm 旁路文件；
3. options 不会隐式调用补数接口；
4. 指定未缓存代码运行回测时返回明确 400，并回显缓存里已有哪些代码，
   全程不调用应用层补数（IntradayRepository）。
"""
from __future__ import annotations

import sqlite3

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from finhub.api.routers import backtest as ensure_router
from finhub.backtest5m import data, router

_ENSURE_ENDPOINT = "/api/v1/backtest5m/ensure"
_ENSURE_CODE_FRAGMENT = """-d '{"code":"600000"}'"""
_ENV_EXAMPLE = "FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3"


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


def _sidecar_files(path):
    """返回 SQLite 可能产生的旁路文件，确认识别过程没有写入。"""
    return sorted(path.parent.glob(f"{path.name}-*"))


def _assert_recovery_hint(message: str, cache_path) -> None:
    """契约要求 message 给出可直接复制的路径示例与串行补数命令。"""
    assert str(cache_path) in message, "message 应保留当前探测路径"
    assert _ENV_EXAMPLE in message
    assert router._ENSURE_EXAMPLE in message
    assert _ENSURE_ENDPOINT in message
    assert _ENSURE_CODE_FRAGMENT in message
    assert "串行" in message


class _NoDownloadRepository:
    """一旦被实例化就失败：无缓存路径不允许触发任何数据源补数。"""

    def __init__(self, *args, **kwargs):
        raise AssertionError("backtest5m 无缓存路径不应构造 IntradayRepository")


@pytest.fixture()
def no_download(monkeypatch):
    monkeypatch.setattr(ensure_router, "IntradayRepository", _NoDownloadRepository)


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
    assert payload["data"]["cache_status"] == "missing"
    message = payload["data"]["message"]
    assert "缓存不存在" in message
    _assert_recovery_hint(message, missing)
    assert not missing.exists(), "读 options 不应创建缓存文件"
    assert _sidecar_files(missing) == []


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
    assert payload["data"]["cache_status"] == "empty"
    message = payload["data"]["message"]
    assert "没有 5 分钟" in message
    _assert_recovery_hint(message, cache)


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
    assert payload["data"]["cache_status"] == "unreadable"
    message = payload["data"]["message"]
    assert "缓存不存在" in message
    assert "缓存不存在或不可读" in message
    _assert_recovery_hint(message, cache)
    assert cache.read_text(encoding="utf-8") == "not a sqlite database"
    assert _sidecar_files(cache) == []


def test_options_readable_empty_cache_does_not_mutate_file(tmp_path, monkeypatch,
                                                           no_download):
    cache = tmp_path / "empty.sqlite3"
    _write_cache(cache)
    before = cache.stat().st_mtime_ns, cache.stat().st_size
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    after = cache.stat().st_mtime_ns, cache.stat().st_size
    assert before == after, "options 只读探测不得改写缓存文件"
    assert _sidecar_files(cache) == []


def test_options_unreadable_cache_not_rewritten(tmp_path, monkeypatch, no_download):
    cache = tmp_path / "broken.sqlite3"
    original = b"not a sqlite database"
    cache.write_bytes(original)
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    assert cache.read_bytes() == original, "不可读缓存也必须保持原样"
    assert _sidecar_files(cache) == []


def test_options_never_calls_ensure(tmp_path, monkeypatch, no_download):
    cache = tmp_path / "missing.sqlite3"
    monkeypatch.setenv(data.ENV_CACHE, str(cache))
    calls = []

    def _fail_ensure(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("options 不得隐式触发补数")

    monkeypatch.setattr(ensure_router, "ensure", _fail_ensure)

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    assert response.json()["data"]["cache_status"] == "missing"
    assert calls == [], "options 不得隐式调用 /backtest5m/ensure"
    assert not cache.exists()


def test_options_code_coverage_failure_marks_unreadable(tmp_path, monkeypatch,
                                                        no_download):
    cache = tmp_path / "cache.sqlite3"
    _write_cache(cache)
    monkeypatch.setenv(data.ENV_CACHE, str(cache))
    real_coverage = data.code_coverage
    calls = {"n": 0}

    def _flaky_coverage(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return real_coverage(*args, **kwargs)
        raise data.IntradayDataError("disk I/O error")

    monkeypatch.setattr(data, "code_coverage", _flaky_coverage)

    response = _client().get("/api/v1/backtest5m/options")

    assert response.status_code == 200
    payload = response.json()
    assert payload["data"]["codes"] == []
    assert payload["data"]["cache_available"] is False
    assert payload["data"]["cache_status"] == "unreadable"
    assert "disk I/O error" in payload["data"]["message"]
    _assert_recovery_hint(payload["data"]["message"], cache)


@pytest.mark.parametrize(
    ("error", "already_prefixed"),
    [
        ("5 分钟行情缓存不存在：{cache}", True),
        ("permission denied", False),
        (None, False),
    ],
)
def test_cache_error_message_keeps_reason_and_prefix(tmp_path, error, already_prefixed):
    cache = tmp_path / "intraday.sqlite3"
    detail = error.format(cache=cache) if error is not None else None
    message = router._cache_error_message({"path": str(cache), "error": detail})

    if already_prefixed:
        assert message.startswith(f"5 分钟行情缓存不存在：{cache}")
        assert "缓存不存在或不可读" not in message
    else:
        assert message.startswith("缓存不存在或不可读：")
    assert str(cache) in message
    assert router._ENSURE_EXAMPLE in message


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
