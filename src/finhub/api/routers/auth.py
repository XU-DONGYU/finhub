"""多用户认证与管理员用户管理 API（/api/v1/auth/*）。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from ...config import Settings
from ...errors import ValidationError
from ...services import auth as auth_service
from ...services import ops as ops_service
from ...services import user_notify
from ..deps import Repos, actor_label, get_current_user, get_repos, get_settings_dep, require_root_user
from ..helpers import client_host, envelope
from ..schemas import (
    AuthChangePasswordRequest,
    AuthLoginRequest,
    AuthUserCreateRequest,
    AuthUserResetPasswordRequest,
    AuthUserUpdateRequest,
    NotifySettingsUpdateRequest,
)

router = APIRouter(prefix="/auth", tags=["auth"])


def _cookie_secure(request: Request, settings: Settings) -> bool:
    raw = (settings.cookie_secure or "auto").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    proto = (
        request.headers.get("X-Forwarded-Proto") or request.url.scheme or ""
    ).split(",")[0].strip().lower()
    return proto == "https"


def _set_session_cookie(
    response: Response,
    request: Request,
    settings: Settings,
    raw_token: str,
) -> None:
    ttl_days = max(1, min(365, int(settings.session_ttl_days or 30)))
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=ttl_days * 86400,
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request, settings),
        path="/",
    )


def _clear_session_cookie(
    response: Response,
    request: Request,
    settings: Settings,
) -> None:
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request, settings),
    )


@router.get("/me")
def auth_me(
    request: Request,
    repos: Repos = Depends(get_repos),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    auth_enabled = auth_service.is_auth_required(repos, settings)
    has_users = auth_service.has_any_users(repos)
    user = getattr(request.state, "user", None)
    if not isinstance(user, dict):
        raw_token = request.cookies.get(settings.session_cookie_name)
        user = auth_service.resolve_session(repos, raw_token) if raw_token else None
    if user is not None:
        return envelope({
            "authenticated": True,
            "auth_enabled": auth_enabled,
            "has_users": has_users,
            "user": user,
        })
    if not auth_enabled:
        return envelope({
            "authenticated": True,
            "auth_enabled": False,
            "has_users": has_users,
            "user": auth_service.dev_fallback_user(),
        })
    return envelope({
        "authenticated": False,
        "auth_enabled": True,
        "has_users": has_users,
        "user": None,
    })


@router.post("/login")
def auth_login(
    req: AuthLoginRequest,
    request: Request,
    response: Response,
    repos: Repos = Depends(get_repos),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    user = auth_service.verify_credentials(
        repos,
        username=req.username,
        password=req.password,
        ip=client_host(request),
    )
    session_token = auth_service.issue_session(
        repos,
        settings,
        int(user["id"]),
        ip=client_host(request),
        user_agent=request.headers.get("User-Agent", ""),
    )
    _set_session_cookie(response, request, settings, session_token)
    csrf_token = ops_service.issue_csrf_token(repos, settings.csrf_ttl_seconds)
    ops_service.record_audit(
        repos,
        actor_label(request, user),
        "auth.login",
        {"user_id": user.get("id"), "role": user.get("role")},
    )
    return envelope({"user": user, "csrf_token": csrf_token})


@router.post("/logout")
def auth_logout(
    request: Request,
    response: Response,
    repos: Repos = Depends(get_repos),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    raw_token = request.cookies.get(settings.session_cookie_name)
    auth_service.logout(repos, raw_token)
    _clear_session_cookie(response, request, settings)
    ops_service.record_audit(
        repos,
        actor_label(request, getattr(request.state, "user", None)),
        "auth.logout",
        {},
    )
    return envelope({"logged_out": True})


@router.post("/change-password")
def auth_change_password(
    req: AuthChangePasswordRequest,
    request: Request,
    response: Response,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
    settings: Settings = Depends(get_settings_dep),
) -> dict:
    uid = user.get("id")
    if uid is None:
        raise ValidationError("本地开发模式账号不支持修改密码")
    auth_service.update_own_password(
        repos,
        user_id=int(uid),
        current_password=req.current_password,
        new_password=req.new_password,
    )
    session_token = auth_service.issue_session(
        repos,
        settings,
        int(uid),
        ip=client_host(request),
        user_agent=request.headers.get("User-Agent", ""),
    )
    updated = auth_service.get_user_by_id(repos, int(uid)) or user
    _set_session_cookie(response, request, settings, session_token)
    ops_service.record_audit(
        repos,
        actor_label(request, updated),
        "auth.change_password",
        {"user_id": updated.get("id")},
    )
    return envelope({"user": updated})


@router.get("/notify-settings")
def get_notify_settings(
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    return envelope(user_notify.get_user_notify_settings(repos, user))


@router.put("/notify-settings")
def update_notify_settings(
    req: NotifySettingsUpdateRequest,
    request: Request,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    uid = user.get("id")
    if uid is None:
        raise ValidationError("本地开发模式账号不支持保存通知设置")
    user_notify.save_user_notify_settings(
        repos,
        int(uid),
        feishu_webhook=req.feishu_webhook,
        notify_daily_brief=req.notify_daily_brief,
        notify_national_alert=req.notify_national_alert,
        notify_juejin_weekly=req.notify_juejin_weekly,
    )
    saved = user_notify.get_user_notify_settings(repos, user)
    ops_service.record_audit(
        repos,
        actor_label(request, user),
        "auth.notify_settings.update",
        {
            "webhook_updated": req.feishu_webhook is not None,
            "has_personal_webhook": saved["has_personal_webhook"],
        },
    )
    return envelope(saved)


@router.post("/notify-settings/test")
def test_notify_settings(
    request: Request,
    user: dict = Depends(get_current_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    result = user_notify.send_test_notification(repos, user)
    ops_service.record_audit(
        repos,
        actor_label(request, user),
        "auth.notify_settings.test",
        {"ok": result.get("ok"), "status_code": result.get("status_code")},
    )
    return envelope(result)


@router.get("/users")
def list_users(
    _admin: dict = Depends(require_root_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    return envelope({"users": auth_service.list_users(repos)})


@router.post("/users")
def create_user(
    req: AuthUserCreateRequest,
    request: Request,
    admin: dict = Depends(require_root_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    created = auth_service.create_user(
        repos,
        username=req.username,
        password=req.password,
        role=req.role,
        display_name=req.display_name,
    )
    ops_service.record_audit(
        repos,
        actor_label(request, admin),
        "auth.user.create",
        {"target_id": created.get("id"), "username": created.get("username"), "role": created.get("role")},
    )
    return envelope({"user": created})


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    req: AuthUserUpdateRequest,
    request: Request,
    admin: dict = Depends(require_root_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    patch = req.model_dump(exclude_unset=True)
    actor_id = int(admin["id"]) if admin.get("id") is not None else None
    updated = auth_service.update_user(repos, user_id, patch, actor_user_id=actor_id)
    ops_service.record_audit(
        repos,
        actor_label(request, admin),
        "auth.user.update",
        {"target_id": user_id, "fields": sorted(patch.keys())},
    )
    return envelope({"user": updated})


@router.post("/users/{user_id}/reset-password")
def reset_user_password(
    user_id: int,
    req: AuthUserResetPasswordRequest,
    request: Request,
    admin: dict = Depends(require_root_user),
    repos: Repos = Depends(get_repos),
) -> dict:
    updated = auth_service.reset_user_password(repos, user_id, req.new_password)
    ops_service.record_audit(
        repos,
        actor_label(request, admin),
        "auth.user.reset_password",
        {"target_id": user_id},
    )
    return envelope({"user": updated})
