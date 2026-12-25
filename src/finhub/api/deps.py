"""FastAPI 依赖装配适配器。

真实单例生命周期由中立的 ``finhub.runtime`` 持有；此处仅保留 FastAPI
``Depends`` 入口与向后兼容重导出，避免 ``services`` 反向依赖 ``api``。
"""
from __future__ import annotations

from ..config import Settings, get_settings
from ..db.connection import Database
from ..db.repositories import Repos
from ..runtime import (
    get_cache,
    get_db,
    get_http,
    get_registry,
    get_repos,
    reset_state,
)


def get_settings_dep() -> Settings:
    return get_settings()


__all__ = [
    "Database",
    "Repos",
    "get_cache",
    "get_db",
    "get_http",
    "get_registry",
    "get_repos",
    "get_settings_dep",
    "reset_state",
]
