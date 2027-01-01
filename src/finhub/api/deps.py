"""FastAPI 依赖装配适配器。

真实单例生命周期由中立的 ``finhub.runtime`` 持有；此处仅保留 FastAPI
``Depends`` 入口、鉴权依赖与向后兼容重导出，避免 ``services`` 反向依赖 ``api``。
"""
from __future__ import annotations

from typing import Any

from fastapi import Depends, Request

from ..config import Settings, get_settings
from ..db.connection import Database
from ..db.repositories import Repos
from ..errors import AuthError, SecurityError
from ..runtime import (
    get_cache,
    get_db,
    get_http,
    get_registry,
    get_repos,
    reset_state,
)
from ..services import auth as auth_service
from .helpers import client_host


def get_settings_dep() -> Settings:
    return get_settings()


def get_current_user(
    request: Request,
    repos: Repos = Depends(get_repos),
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, Any]:
    existing = getattr(request.state, "user", None)
    if isinstance(existing, dict):
        return existing
    raw_token = request.cookies.get(settings.session_cookie_name)
    resolved = auth_service.resolve_session(repos, raw_token) if raw_token else None
    if resolved is not None:
        request.state.user = resolved
        return resolved
    if auth_service.is_auth_required(repos, settings):
        raise AuthError("请先登录")
    fallback = auth_service.dev_fallback_user()
    request.state.user = fallback
    return fallback


def require_root_user(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if user.get("role") != "root":
        raise SecurityError("需要 root 管理员权限")
    return user


def actor_label(request: Request, user: dict[str, Any] | None = None) -> str:
    u = user if user is not None else getattr(request.state, "user", None)
    host = client_host(request)
    if isinstance(u, dict) and u.get("username"):
        return f"{u['username']}@{host}"
    return host


__all__ = [
    "Database",
    "Repos",
    "actor_label",
    "get_cache",
    "get_current_user",
    "get_db",
    "get_http",
    "get_registry",
    "get_repos",
    "get_settings_dep",
    "require_root_user",
    "reset_state",
]
