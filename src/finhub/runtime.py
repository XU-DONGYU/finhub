"""中立运行态装配根（Composition Root）：数据库、仓库、数据源、缓存单例。

供 FastAPI 依赖适配器（``finhub.api.deps``）、CLI（``finhub.cli``）以及
``finhub.services`` 共同引用，避免服务层反向依赖 ``api`` 层。
"""
from __future__ import annotations

import threading

from .config import get_settings
from .db.connection import Database
from .db.juejin_repo import JuejinRepository
from .db.repositories import (ActiveGridRepository, BarRepository, InstrumentRepository,
                              MetricRepository, OpsRepository, Repos,
                              ScreenRepository, TrackRepository, UserRepository)
from .services.cache import TTLCache
from .sources.http import HttpClient
from .sources.registry import SourceRegistry, build_registry

_lock = threading.Lock()
_state: dict[str, object] = {}


def get_db() -> Database:
    db = _state.get("db")
    if db is None:
        with _lock:
            db = _state.get("db")
            if db is None:
                settings = get_settings()
                db = Database(settings.db_path)
                db.init()
                _state["db"] = db
    return db  # type: ignore[return-value]


def get_repos() -> Repos:
    repos = _state.get("repos")
    if repos is None:
        db = get_db()
        repos = Repos(
            instrument=InstrumentRepository(db),
            bar=BarRepository(db),
            metric=MetricRepository(db),
            screen=ScreenRepository(db),
            track=TrackRepository(db),
            ops=OpsRepository(db),
            active_grid=ActiveGridRepository(db),
            juejin=JuejinRepository(db),
            user=UserRepository(db),
        )
        _state["repos"] = repos
    return repos  # type: ignore[return-value]


def get_http() -> HttpClient:
    http = _state.get("http")
    if http is None:
        http = HttpClient(timeout=get_settings().request_timeout)
        _state["http"] = http
    return http  # type: ignore[return-value]


def get_registry() -> SourceRegistry:
    registry = _state.get("registry")
    if registry is None:
        settings = get_settings()
        registry = build_registry(settings, http=get_http())
        _state["registry"] = registry
    return registry  # type: ignore[return-value]


def get_cache() -> TTLCache:
    cache = _state.get("cache")
    if cache is None:
        cache = TTLCache()
        _state["cache"] = cache
    return cache  # type: ignore[return-value]


def reset_state() -> None:
    """测试用：清空单例。"""
    with _lock:
        _state.clear()
