"""API 集成测试夹具：真实 create_app + 隔离的临时数据目录。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def api_client(tmp_path, monkeypatch):
    """启动完整 FastAPI 应用，数据库/缓存路径都落在 tmp_path。

    默认把 5 分钟缓存指向一个不存在的文件；需要真实缓存的用例可在测试体内
    再 `monkeypatch.setenv(data.ENV_CACHE, ...)` 覆盖。
    """
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    monkeypatch.setenv("FINHUB_INTRADAY_CACHE", str(tmp_path / "intraday.sqlite3"))

    from finhub.api import deps
    from finhub.config import get_settings

    get_settings.cache_clear()
    deps.reset_state()
    from finhub.api.app import create_app

    try:
        with TestClient(create_app()) as client:
            yield client
    finally:
        deps.reset_state()
        get_settings.cache_clear()
