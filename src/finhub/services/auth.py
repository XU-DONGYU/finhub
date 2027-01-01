"""内置多用户认证、RBAC、会话管理与登录限流服务。"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from ..config import Settings
from ..db.repositories import Repos
from ..errors import AuthError, ConflictError, NotFoundError, RateLimitError, ValidationError

USERNAME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9._-]{1,31}$")
VALID_ROLES = ("root", "user")

_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_SCRYPT_DKLEN = 32

_RATE_LOCK = threading.Lock()
_WINDOW_SECONDS = 900.0
_MAX_PAIR_FAILS = 10
_MAX_IP_FAILS = 30
_PAIR_FAILS: dict[tuple[str, str], deque[float]] = {}
_IP_FAILS: dict[str, deque[float]] = {}

_TOUCH_INTERVAL_SECONDS = 600.0


def hash_password(password: str) -> str:
    """使用 stdlib scrypt 生成带随机盐的密码哈希。"""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """常时间校验 scrypt 密码哈希。"""
    if not isinstance(password, str) or not isinstance(stored_hash, str):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
        if n <= 1 or r <= 0 or p <= 0 or not salt or not expected:
            return False
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MAXMEM,
            dklen=len(expected),
        )
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(actual, expected)


# 启动时随机生成一次性伪哈希，用于账号不存在或停用时的等时失败校验，避免硬编码口令。
_DUMMY_HASH = hash_password(secrets.token_urlsafe(24))


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def sanitize_user(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "username": row.get("username"),
        "display_name": row.get("display_name") or "",
        "role": row.get("role"),
        "is_active": bool(row.get("is_active")),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "last_login_at": row.get("last_login_at"),
    }


def _prune_deque(bucket: deque[float], cutoff: float) -> None:
    while bucket and bucket[0] <= cutoff:
        bucket.popleft()


def reset_rate_limiter() -> None:
    with _RATE_LOCK:
        _PAIR_FAILS.clear()
        _IP_FAILS.clear()


def _check_rate_limit(ip: str, username: str) -> None:
    now = time.monotonic()
    cutoff = now - _WINDOW_SECONDS
    pair = (ip, username)
    with _RATE_LOCK:
        pair_q = _PAIR_FAILS.get(pair)
        if pair_q is not None:
            _prune_deque(pair_q, cutoff)
            if len(pair_q) >= _MAX_PAIR_FAILS:
                raise RateLimitError("登录尝试过于频繁，请 15 分钟后再试")
            if not pair_q:
                _PAIR_FAILS.pop(pair, None)
        ip_q = _IP_FAILS.get(ip)
        if ip_q is not None:
            _prune_deque(ip_q, cutoff)
            if len(ip_q) >= _MAX_IP_FAILS:
                raise RateLimitError("登录尝试过于频繁，请 15 分钟后再试")
            if not ip_q:
                _IP_FAILS.pop(ip, None)


def _record_login_failure(ip: str, username: str) -> None:
    now = time.monotonic()
    cutoff = now - _WINDOW_SECONDS
    pair = (ip, username)
    with _RATE_LOCK:
        pair_q = _PAIR_FAILS.setdefault(pair, deque())
        _prune_deque(pair_q, cutoff)
        pair_q.append(now)
        ip_q = _IP_FAILS.setdefault(ip, deque())
        _prune_deque(ip_q, cutoff)
        ip_q.append(now)


def _clear_pair_failures(ip: str, username: str) -> None:
    with _RATE_LOCK:
        _PAIR_FAILS.pop((ip, username), None)


def has_any_users(repos: Repos) -> bool:
    return repos.user is not None and repos.user.count() > 0


def is_auth_required(repos: Repos, settings: Settings) -> bool:
    raw = (settings.auth_enabled or "auto").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    if (settings.app_env or "").strip().lower() == "production":
        return True
    if os.environ.get("FINHUB_ALLOW_LAN", "").strip() == "1":
        return True
    return has_any_users(repos)


def dev_fallback_user() -> dict[str, Any]:
    return {
        "id": None,
        "username": "local-dev",
        "display_name": "本地开发模式",
        "role": "root",
        "is_active": True,
    }


def _issue_session(
    repos: Repos,
    settings: Settings,
    user_id: int,
    *,
    ip: str = "",
    user_agent: str = "",
) -> str:
    assert repos.user is not None
    ttl_days = max(1, min(365, int(settings.session_ttl_days or 30)))
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    expires_at = (datetime.now(timezone.utc) + timedelta(days=ttl_days)).isoformat()
    repos.user.create_session(
        token_hash,
        int(user_id),
        expires_at=expires_at,
        user_agent=user_agent,
        ip=ip,
    )
    return raw_token


def verify_credentials(
    repos: Repos,
    *,
    username: str,
    password: str,
    ip: str = "",
) -> dict[str, Any]:
    assert repos.user is not None
    norm_user = (username or "").strip().lower()
    norm_ip = (ip or "unknown").strip() or "unknown"
    _check_rate_limit(norm_ip, norm_user)

    row = repos.user.get_by_username(norm_user)
    if row is None or not row.get("is_active"):
        verify_password(password or "", _DUMMY_HASH)
        _record_login_failure(norm_ip, norm_user)
        raise AuthError("用户名或密码错误")

    if not verify_password(password or "", str(row.get("password_hash") or "")):
        _record_login_failure(norm_ip, norm_user)
        raise AuthError("用户名或密码错误")

    _clear_pair_failures(norm_ip, norm_user)
    uid = int(row["id"])
    repos.user.touch_login(uid)
    refreshed = repos.user.get_by_id(uid) or row
    return sanitize_user(refreshed)


def issue_session(
    repos: Repos,
    settings: Settings,
    user_id: int,
    *,
    ip: str = "",
    user_agent: str = "",
) -> str:
    return _issue_session(repos, settings, user_id, ip=ip, user_agent=user_agent)


def get_user_by_id(repos: Repos, user_id: int) -> dict[str, Any] | None:
    assert repos.user is not None
    row = repos.user.get_by_id(user_id)
    return sanitize_user(row) if row is not None else None


def get_user_by_username(repos: Repos, username: str) -> dict[str, Any] | None:
    assert repos.user is not None
    row = repos.user.get_by_username(username)
    return sanitize_user(row) if row is not None else None


def authenticate(
    repos: Repos,
    settings: Settings,
    *,
    username: str,
    password: str,
    ip: str = "",
    user_agent: str = "",
) -> tuple[str, dict[str, Any]]:
    user = verify_credentials(repos, username=username, password=password, ip=ip)
    raw_token = issue_session(
        repos,
        settings,
        int(user["id"]),
        ip=(ip or "unknown").strip() or "unknown",
        user_agent=user_agent,
    )
    return raw_token, user


def _parse_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def resolve_session(repos: Repos, raw_token: str | None) -> dict[str, Any] | None:
    if not raw_token or repos.user is None:
        return None
    token_hash = hash_session_token(raw_token)
    bundle = repos.user.get_session_with_user(token_hash)
    if bundle is None:
        return None
    session = bundle["session"]
    user = bundle["user"]
    now = datetime.now(timezone.utc)
    expires_at = _parse_utc(session.get("expires_at"))
    if expires_at is None or expires_at <= now or not user.get("is_active"):
        repos.user.delete_session(token_hash)
        return None
    last_seen = _parse_utc(session.get("last_seen_at"))
    if last_seen is None or (now - last_seen).total_seconds() >= _TOUCH_INTERVAL_SECONDS:
        repos.user.touch_session(token_hash)
    return sanitize_user(user)


def logout(repos: Repos, raw_token: str | None) -> bool:
    if not raw_token or repos.user is None:
        return False
    return repos.user.delete_session(hash_session_token(raw_token))


def validate_username(username: str) -> str:
    norm = (username or "").strip().lower()
    if not USERNAME_RE.match(norm):
        raise ValidationError("用户名必须以字母开头，长度 2~32 位，仅支持字母、数字、点、下划线和连字符")
    return norm


def validate_password(password: str, *, allow_legacy_length: bool = False) -> str:
    if not isinstance(password, str):
        raise ValidationError("密码必须是字符串")
    min_len = 1 if allow_legacy_length else 8
    if len(password) < min_len or len(password) > 128:
        if allow_legacy_length:
            raise ValidationError("密码长度必须在 1~128 位之间")
        raise ValidationError("密码长度必须在 8~128 位之间")
    return password


def _validate_role(role: str) -> str:
    norm = (role or "").strip().lower()
    if norm not in VALID_ROLES:
        raise ValidationError(f"角色必须是 {VALID_ROLES} 之一")
    return norm


def create_user(
    repos: Repos,
    *,
    username: str,
    password: str,
    role: str = "user",
    display_name: str = "",
    allow_legacy_length: bool = False,
) -> dict[str, Any]:
    assert repos.user is not None
    norm_user = validate_username(username)
    valid_pwd = validate_password(password, allow_legacy_length=allow_legacy_length)
    norm_role = _validate_role(role)
    if repos.user.get_by_username(norm_user) is not None:
        raise ConflictError(f"用户名 '{norm_user}' 已存在")
    pwd_hash = hash_password(valid_pwd)
    try:
        row = repos.user.create_user(
            norm_user,
            pwd_hash,
            role=norm_role,
            display_name=(display_name or "").strip(),
            is_active=True,
        )
    except sqlite3.IntegrityError as exc:
        raise ConflictError(f"用户名 '{norm_user}' 已存在") from exc
    if norm_role == "root":
        repos.user.claim_orphan_active_grids(int(row["id"]))
    return sanitize_user(row)


def upsert_user(
    repos: Repos,
    *,
    username: str,
    password: str,
    role: str = "user",
    display_name: str | None = None,
    is_active: bool = True,
    allow_legacy_length: bool = False,
) -> dict[str, Any]:
    assert repos.user is not None
    norm_user = validate_username(username)
    valid_pwd = validate_password(password, allow_legacy_length=allow_legacy_length)
    norm_role = _validate_role(role)
    existing = repos.user.get_by_username(norm_user)
    pwd_hash = hash_password(valid_pwd)
    row = repos.user.upsert_user(
        norm_user,
        pwd_hash,
        role=norm_role,
        display_name=display_name.strip() if display_name is not None else None,
        is_active=bool(is_active),
    )
    if existing is not None:
        repos.user.delete_user_sessions(int(row["id"]))
    if norm_role == "root":
        repos.user.claim_orphan_active_grids(int(row["id"]))
    return sanitize_user(row)


def list_users(repos: Repos) -> list[dict[str, Any]]:
    assert repos.user is not None
    return [sanitize_user(r) for r in repos.user.list_users()]


def update_user(
    repos: Repos,
    user_id: int,
    patch: dict[str, Any],
    *,
    actor_user_id: int | None = None,
) -> dict[str, Any]:
    assert repos.user is not None
    target = repos.user.get_by_id(user_id)
    if target is None:
        raise NotFoundError(f"用户 #{user_id} 不存在")

    clean: dict[str, Any] = {}
    if "display_name" in patch and patch["display_name"] is not None:
        clean["display_name"] = str(patch["display_name"]).strip()
    if "role" in patch and patch["role"] is not None:
        clean["role"] = _validate_role(str(patch["role"]))
    if "is_active" in patch and patch["is_active"] is not None:
        clean["is_active"] = bool(patch["is_active"])

    new_role = clean.get("role", target["role"])
    new_active = clean.get("is_active", target["is_active"])

    if actor_user_id is not None and int(actor_user_id) == int(user_id) and new_active is False:
        raise ValidationError("不能停用当前登录的账号")

    is_demoting_or_disabling_root = (
        target["role"] == "root"
        and bool(target["is_active"])
        and (new_role != "root" or not bool(new_active))
    )
    if is_demoting_or_disabling_root and repos.user.count_active_roots() <= 1:
        raise ValidationError("系统必须至少保留一个启用的 root 管理员")

    updated = repos.user.update_user(user_id, clean)
    if updated is None:
        raise NotFoundError(f"用户 #{user_id} 不存在")
    if not bool(updated.get("is_active")):
        repos.user.delete_user_sessions(user_id)
    return sanitize_user(updated)


def reset_user_password(
    repos: Repos,
    user_id: int,
    new_password: str,
    *,
    allow_legacy_length: bool = False,
) -> dict[str, Any]:
    assert repos.user is not None
    valid_pwd = validate_password(new_password, allow_legacy_length=allow_legacy_length)
    target = repos.user.get_by_id(user_id)
    if target is None:
        raise NotFoundError(f"用户 #{user_id} 不存在")
    repos.user.update_password(user_id, hash_password(valid_pwd))
    repos.user.delete_user_sessions(user_id)
    refreshed = repos.user.get_by_id(user_id) or target
    return sanitize_user(refreshed)


def update_own_password(
    repos: Repos,
    *,
    user_id: int,
    current_password: str,
    new_password: str,
) -> None:
    assert repos.user is not None
    target = repos.user.get_by_id(user_id)
    if target is None or not target.get("is_active"):
        raise AuthError("当前用户不存在或已停用")
    if not verify_password(current_password or "", str(target.get("password_hash") or "")):
        raise ValidationError("当前密码不正确")
    valid_pwd = validate_password(new_password, allow_legacy_length=False)
    repos.user.update_password(user_id, hash_password(valid_pwd))
    repos.user.delete_user_sessions(user_id)


def change_own_password(
    repos: Repos,
    settings: Settings,
    *,
    user_id: int,
    current_password: str,
    new_password: str,
    current_token: str | None = None,
    ip: str = "",
    user_agent: str = "",
) -> tuple[str, dict[str, Any]]:
    del current_token
    update_own_password(
        repos,
        user_id=user_id,
        current_password=current_password,
        new_password=new_password,
    )
    new_raw_token = issue_session(repos, settings, int(user_id), ip=ip, user_agent=user_agent)
    refreshed = get_user_by_id(repos, int(user_id))
    assert refreshed is not None
    return new_raw_token, refreshed


def mint_smoke_session(
    repos: Repos,
    *,
    username: str = "root",
    ttl_seconds: int = 120,
) -> str:
    assert repos.user is not None
    norm_user = (username or "root").strip().lower()
    row = repos.user.get_by_username(norm_user)
    if row is None or not row.get("is_active"):
        raise NotFoundError(f"用户 '{norm_user}' 不存在或已停用")
    ttl = max(10, min(3600, int(ttl_seconds)))
    raw_token = secrets.token_urlsafe(32)
    token_hash = hash_session_token(raw_token)
    expires_at = (datetime.now(timezone.utc) + timedelta(seconds=ttl)).isoformat()
    repos.user.create_session(
        token_hash,
        int(row["id"]),
        expires_at=expires_at,
        user_agent="finhub-smoke",
        ip="127.0.0.1",
    )
    return raw_token
