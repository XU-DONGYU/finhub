"""离线演示库脚本的端到端验收（无外网、无外部凭证）。

覆盖 Issue #108 的 4 条运行时 AC：

1. 空目录可生成 ``finhub.db`` + ``intraday.sqlite3``；已有业务数据且未传
   ``--force`` 时拒绝覆盖并返回非 0；
2. 生成库经 ``create_app()`` 提供非空筛选、主力追踪与健康状态；
3. ``/backtest5m/options`` 包含演示代码，``/backtest5m/run`` 可离线成功；
4. ``scripts/verify_concurrency.py`` 直接跳过 ``ensure`` 完成 4 路并发 ``/run``。

测试只使用临时目录与 TestClient，不启动网络服务。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
SEED_SCRIPT = ROOT / "scripts" / "seed_offline_demo.py"
VERIFY_SCRIPT = ROOT / "scripts" / "verify_concurrency.py"


def _load_script(path: Path, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def seed_module():
    return _load_script(SEED_SCRIPT, "seed_offline_demo_under_test")


def _seed(seed_module, tmp_path: Path, *extra: str) -> tuple[Path, Path]:
    data_dir = tmp_path / "data"
    cache = data_dir / "intraday.sqlite3"
    rc = seed_module.main(
        [
            "--data-dir",
            str(data_dir),
            "--intraday-cache",
            str(cache),
            *extra,
        ]
    )
    assert rc == 0
    return data_dir, cache


@pytest.fixture()
def seeded_env(tmp_path, monkeypatch, seed_module):
    data_dir, cache = _seed(seed_module, tmp_path)
    monkeypatch.setenv("FINHUB_DATA_DIR", str(data_dir))
    monkeypatch.setenv("FINHUB_INTRADAY_CACHE", str(cache))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))

    from finhub.api.deps import get_db, get_repos, reset_state
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    db = get_db()
    db.init()
    assert db.path == data_dir / "finhub.db"
    reset_state()
    yield data_dir, cache, get_repos
    reset_state()
    get_settings.cache_clear()


def test_seed_offline_demo_populates_and_guards_existing_db(
    seed_module, tmp_path, capsys
):
    data_dir, cache = _seed(seed_module, tmp_path)
    assert (data_dir / "finhub.db").is_file()
    assert cache.is_file()

    import sqlite3

    conn = sqlite3.connect(data_dir / "finhub.db")
    try:
        instruments = conn.execute(
            "SELECT asset, code FROM instrument ORDER BY asset, code"
        ).fetchall()
        run = conn.execute(
            "SELECT status, finished_at FROM screen_run ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    assert ("stock", "600000") in instruments
    assert ("etf", "510300") in instruments
    assert run and run[0] == "success" and run[1]

    cache_conn = sqlite3.connect(cache)
    try:
        counts = dict(
            cache_conn.execute(
                "SELECT code, COUNT(*) FROM bars WHERE frequency='5' GROUP BY code"
            ).fetchall()
        )
        daily = dict(
            cache_conn.execute(
                "SELECT code, COUNT(*) FROM bars WHERE frequency='d' GROUP BY code"
            ).fetchall()
        )
        flags = {
            row[0]
            for row in cache_conn.execute(
                "SELECT DISTINCT adjustflag FROM bars"
            ).fetchall()
        }
    finally:
        cache_conn.close()
    assert counts == {"sh.600000": 2880, "sh.510300": 2880}
    assert daily == {"sh.600000": 150, "sh.510300": 150}
    assert flags == {"2"}

    # 已有业务数据时拒绝覆盖，且原库内容保持不变。
    rc = seed_module.main(
        [
            "--data-dir",
            str(data_dir),
            "--intraday-cache",
            str(cache),
        ]
    )
    assert rc != 0
    err = capsys.readouterr().err
    assert "DATA_EXISTS" in err
    assert seed_module.database_has_business_data(data_dir / "finhub.db") is True

    conn = sqlite3.connect(data_dir / "finhub.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM instrument").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM screen_run").fetchone()[0] == 1
    finally:
        conn.close()

    # --force 显式重建时仍能成功，并保持演示 run 只有一条。
    assert seed_module.main(
        [
            "--data-dir",
            str(data_dir),
            "--intraday-cache",
            str(cache),
            "--force",
        ]
    ) == 0
    conn = sqlite3.connect(data_dir / "finhub.db")
    try:
        assert conn.execute("SELECT COUNT(*) FROM instrument").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM screen_run").fetchone()[0] == 1
    finally:
        conn.close()


def test_seeded_db_serves_screener_and_track_endpoints(seeded_env):
    _data_dir, _cache, get_repos = seeded_env
    from finhub.api.app import create_app

    with TestClient(create_app()) as client:
        health = client.get("/api/v1/health")
        assert health.status_code == 200
        health_data = health.json()["data"]
        assert health_data["db"] is True
        assert health_data["last_screen_run"]
        assert health_data["last_track_sync"]

        screener = client.get("/api/v1/screener/items?asset=stock")
        assert screener.status_code == 200
        screen_data = screener.json()["data"]
        assert screen_data["has_run"] is True
        assert screen_data["total"] >= 1
        assert [item["code"] for item in screen_data["items"]] == ["600000"]

        track = client.get("/api/v1/track/main-force")
        assert track.status_code == 200
        track_data = track.json()["data"]
        assert track_data["has_sync"] is True
        assert track_data["date"] == "2026-11-27"
        assert len(track_data["forces"]) == 4
        assert all(force["net_amount"] for force in track_data["forces"])
        assert track_data["etf_items"]
        assert track_data["dragon_items"]
        assert track_data["clues"]

        # repos 单例仍指向隔离临时库，避免测试间串库。
        repos = get_repos()
        assert repos.instrument.get_id("stock", "600000") is not None


def test_seeded_intraday_supports_5m_backtest_run(seeded_env):
    from finhub.api.app import create_app

    with TestClient(create_app()) as client:
        options = client.get("/api/v1/backtest5m/options")
        assert options.status_code == 200
        data = options.json()["data"]
        assert data["cache_available"] is True
        codes = {item["code"] for item in data["codes"]}
        assert {"sh.600000", "sh.510300"} <= codes

        response = client.post(
            "/api/v1/backtest5m/run",
            json={"code": "600000", "k": 0.7, "stop_loss_pct": 5.0},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["ok"] is True
        result = payload["data"]
        assert result["context"]["code"] == "sh.600000"
        assert result["context"]["bars_5m"] >= 2000
        assert result["context"]["daily_context_bars"] >= 20
        assert result["summary"]["trading_days"] > 0
        assert result["summary"]["buy_count"] >= 1
        assert result["equity"]


class _TestClientSession:
    """把 verify_concurrency 的 HTTP 调用适配到进程内 TestClient。"""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def _path(url: str) -> str:
        marker = "/api/v1/"
        return "/api/v1/" + url.split(marker, 1)[1] if marker in url else url

    def get(self, url: str, timeout: float | None = None):
        self.calls.append(("GET", url))
        return self.client.get(self._path(url))

    def post(self, url: str, json: Any = None, timeout: float | None = None,
             headers: dict[str, str] | None = None):
        self.calls.append(("POST", url))
        return self.client.post(self._path(url), json=json, headers=headers)


def test_seeded_intraday_supports_verify_concurrency(seeded_env, capsys):
    verify = _load_script(VERIFY_SCRIPT, "verify_concurrency_seed_under_test")
    from finhub.api.app import create_app

    with TestClient(create_app()) as client:
        session = _TestClientSession(client)
        rc = verify.main(
            [
                "--base-url",
                "http://testserver/api/v1",
                "--tasks",
                "6",
                "--workers",
                "4",
            ],
            session=session,
            sleep=lambda _seconds: None,
            jitter=lambda: 0.0,
        )
    assert rc == 0, capsys.readouterr().err
    posts = [url for method, url in session.calls if method == "POST"]
    assert not any(url.endswith("/backtest5m/ensure") for url in posts)
    assert len([url for url in posts if url.endswith("/backtest5m/run")]) == 6
    assert "空缓存，已先串行 ensure" not in capsys.readouterr().err
