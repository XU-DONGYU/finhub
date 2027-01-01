"""多用户飞书通知配置与分流派发服务。

安全与隔离不变量：
- 非 root 用户绝不回退到环境变量 Webhook（FINHUB_NOTIFY_WEBHOOK / FINHUB_JUEJIN_WEBHOOK），
  也绝不接收运维级信息（数据源异常、Worker 主机、本地仿真挂机明细）。
- 所有返回给 API / 日志 / 审计的结果均为脱敏结构，绝不包含原始 Webhook URL。
- ``save_user_notify_settings`` 返回 ``None``，调用方如需展示须另行调用
  ``get_user_notify_settings``（仅返回脱敏值）。
"""
from __future__ import annotations

import logging
import os
from typing import Any

from ..db.repositories import Repos
from ..errors import ValidationError
from . import daily_brief, juejin_funnel, notify

log = logging.getLogger(__name__)


def _env_notify_webhook() -> str:
    return os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip()


def _env_juejin_webhook() -> str:
    return (
        os.environ.get("FINHUB_JUEJIN_WEBHOOK", "").strip()
        or _env_notify_webhook()
    )


def _env_hub_url() -> str:
    return (
        os.environ.get("FINHUB_HUB_URL", "").strip()
        or os.environ.get("FINHUB_PUBLIC_BASE_URL", "").strip()
    )


def resolve_user_webhook(repos: Repos, user: dict[str, Any], *, kind: str = "general") -> str:
    """解析目标用户实际使用的 Webhook URL（非 root 绝不回退全局环境变量）。"""
    uid = user.get("id")
    if repos.user is not None and uid is not None:
        setting = repos.user.get_notify_setting(int(uid))
        personal = str(setting.get("feishu_webhook") or "").strip()
        if personal:
            return personal
    if user.get("role") == "root":
        return _env_juejin_webhook() if kind == "juejin" else _env_notify_webhook()
    return ""


def resolve_root_ops_webhook(repos: Repos) -> str:
    """解析管理员运维通知 Webhook（优先主 root 个人绑定，其次 FINHUB_NOTIFY_WEBHOOK）。"""
    root = repos.user.get_primary_root() if repos.user is not None else None
    if root is not None:
        return resolve_user_webhook(repos, root, kind="ops")
    return _env_notify_webhook()


def get_user_notify_settings(repos: Repos, user: dict[str, Any]) -> dict[str, Any]:
    """返回脱敏后的用户通知设置视图（绝不包含原始 Webhook URL）。"""
    is_root = user.get("role") == "root"
    uid = user.get("id")
    if repos.user is not None and uid is not None:
        setting = repos.user.get_notify_setting(int(uid))
    else:
        setting = {
            "feishu_webhook": "",
            "notify_daily_brief": True,
            "notify_national_alert": True,
            "notify_juejin_weekly": True,
            "updated_at": None,
        }
    personal = str(setting.get("feishu_webhook") or "").strip()
    env_hook = _env_notify_webhook()
    using_env_fallback = bool(is_root and not personal and env_hook)
    has_personal_webhook = bool(personal)
    has_effective_webhook = bool(personal or using_env_fallback)
    if personal:
        webhook_masked = notify.mask_webhook_url(personal)
    elif using_env_fallback:
        webhook_masked = notify.mask_webhook_url(env_hook)
    else:
        webhook_masked = ""
    return {
        "has_personal_webhook": has_personal_webhook,
        "has_webhook": has_personal_webhook,
        "webhook_masked": webhook_masked,
        "using_env_fallback": using_env_fallback,
        "has_effective_webhook": has_effective_webhook,
        "notify_daily_brief": bool(setting.get("notify_daily_brief", True)),
        "notify_national_alert": bool(setting.get("notify_national_alert", True)),
        "notify_juejin_weekly": bool(setting.get("notify_juejin_weekly", True)),
        "is_root": is_root,
        "updated_at": setting.get("updated_at"),
    }


def save_user_notify_settings(
    repos: Repos,
    user_id: int,
    *,
    feishu_webhook: str | None = None,
    notify_daily_brief: bool | None = None,
    notify_national_alert: bool | None = None,
    notify_juejin_weekly: bool | None = None,
) -> None:
    """校验并保存用户通知设置；void 返回避免原始 URL 流入响应体。"""
    cleaned_hook: str | None = None
    if feishu_webhook is not None:
        raw = str(feishu_webhook).strip()
        cleaned_hook = notify.check_feishu_webhook_url(raw) if raw else ""
    if repos.user is None:
        raise ValidationError("用户存储未初始化")
    repos.user.upsert_notify_setting(
        int(user_id),
        feishu_webhook=cleaned_hook,
        notify_daily_brief=notify_daily_brief,
        notify_national_alert=notify_national_alert,
        notify_juejin_weekly=notify_juejin_weekly,
    )


def send_test_notification(repos: Repos, user: dict[str, Any]) -> dict[str, Any]:
    """向当前用户已绑定的飞书 Webhook 发送一条连通性测试卡片。"""
    hook = resolve_user_webhook(repos, user, kind="general")
    if not hook:
        raise ValidationError("尚未配置飞书 Webhook 地址，请先保存后再测试")
    is_root = user.get("role") == "root"
    if is_root:
        body = (
            "这是一条来自 **FinHub** 的管理员通知连通性测试消息。\n\n"
            "当前通道可接收：\n"
            "- 系统运维告警、数据源健康状态与每周巡检\n"
            "- 个人实盘网格每日盘后简报\n"
            "- 盘前国家队异动快讯\n"
            "- 掘金周度精测报告（含 Worker 与仿真挂机明细）"
        )
    else:
        body = (
            "这是一条来自 **FinHub** 的个人通知连通性测试消息。\n\n"
            "当前通道仅接收您订阅的个人消息：\n"
            "- 个人实盘网格每日盘后简报\n"
            "- 盘前国家队异动快讯\n"
            "- 掘金周度推荐摘要（不含系统运维明细）"
        )
    hub_url = _env_hub_url() or None
    res = notify.send_markdown_webhook(
        hook,
        title="FinHub 通知连通性测试",
        text=body,
        template="green",
        hub_url=hub_url,
    )
    return {
        "ok": bool(res.get("ok")),
        "status_code": res.get("status_code"),
        "channel": res.get("channel"),
    }


def send_own_daily_brief(
    repos: Repos,
    user: dict[str, Any],
    *,
    force: bool = False,
    target_date: str | None = None,
    hub_url: str | None = None,
) -> dict[str, Any]:
    """发送当前登录用户自己的每日盘后网格简报。"""
    hook = resolve_user_webhook(repos, user, kind="general")
    if not hook:
        raise ValidationError("尚未配置飞书 Webhook 地址，请先在右上角「通知设置」中绑定")
    uid = user.get("id")
    is_root = user.get("role") == "root"
    return daily_brief.dispatch_daily_brief(
        repos,
        webhook_url=hook,
        dry_run=False,
        force=force,
        target_date=target_date,
        hub_url=hub_url or _env_hub_url() or None,
        user_id=int(uid) if uid is not None else None,
        include_ops_alerts=is_root,
    )


def _summarize_dispatch(results: list[dict[str, Any]]) -> dict[str, Any]:
    sent = sum(1 for r in results if r.get("ok") and not r.get("skipped"))
    skipped = sum(1 for r in results if r.get("skipped"))
    failed = sum(1 for r in results if not r.get("ok") and not r.get("skipped"))
    return {
        "ok": failed == 0,
        "total_targets": len(results),
        "sent": sent,
        "skipped": skipped,
        "failed": failed,
        "results": results,
    }


def dispatch_daily_brief_all_users(
    repos: Repos,
    *,
    explicit_webhook: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    target_date: str | None = None,
    hub_url: str | None = None,
) -> dict[str, Any]:
    """向所有活跃且已订阅并绑定 Webhook 的用户派发每日盘后简报。"""
    effective_hub_url = hub_url or _env_hub_url() or None
    explicit = (explicit_webhook or "").strip()
    if explicit or repos.user is None or repos.user.count() == 0:
        return daily_brief.dispatch_daily_brief(
            repos,
            webhook_url=explicit or _env_notify_webhook(),
            dry_run=dry_run,
            force=force,
            target_date=target_date,
            hub_url=effective_hub_url,
        )
    if dry_run:
        root = repos.user.get_primary_root()
        root_id = int(root["id"]) if root and root.get("id") is not None else None
        return daily_brief.dispatch_daily_brief(
            repos,
            webhook_url="",
            dry_run=True,
            force=force,
            target_date=target_date,
            hub_url=effective_hub_url,
            user_id=root_id,
            include_ops_alerts=True,
        )

    env_hook = _env_notify_webhook()
    results: list[dict[str, Any]] = []
    for u in repos.user.list_active_users_with_notify():
        uid = int(u["id"])
        role = str(u.get("role") or "user")
        entry_base = {"user_id": uid, "username": u.get("username"), "role": role}
        if not u.get("notify_daily_brief", True):
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "unsubscribed", "trade_date": target_date})
            continue
        personal = str(u.get("feishu_webhook") or "").strip()
        hook = personal if personal else (env_hook if role == "root" else "")
        if not hook:
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "no_webhook", "trade_date": target_date})
            continue
        try:
            res = daily_brief.dispatch_daily_brief(
                repos,
                webhook_url=hook,
                dry_run=False,
                force=force,
                target_date=target_date,
                hub_url=effective_hub_url,
                user_id=uid,
                include_ops_alerts=(role == "root"),
            )
            results.append(
                {
                    **entry_base,
                    "ok": bool(res.get("ok")),
                    "skipped": bool(res.get("skipped")),
                    "reason": res.get("reason"),
                    "trade_date": res.get("trade_date"),
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单用户失败不得阻断其余用户
            log.warning("daily brief dispatch failed for user_id=%s: %s", uid, type(exc).__name__)
            results.append(
                {
                    **entry_base,
                    "ok": False,
                    "skipped": False,
                    "reason": type(exc).__name__,
                    "trade_date": target_date,
                }
            )
    return _summarize_dispatch(results)


def dispatch_national_alert_all_users(
    repos: Repos,
    *,
    explicit_webhook: str | None = None,
    dry_run: bool = False,
    force: bool = False,
    target_date: str | None = None,
    hub_url: str | None = None,
) -> dict[str, Any]:
    """向所有活跃且已订阅并绑定 Webhook 的用户派发盘前国家队异动快讯。"""
    effective_hub_url = hub_url or _env_hub_url() or None
    explicit = (explicit_webhook or "").strip()
    if explicit or repos.user is None or repos.user.count() == 0:
        return daily_brief.dispatch_national_alert(
            repos,
            webhook_url=explicit or _env_notify_webhook(),
            dry_run=dry_run,
            force=force,
            target_date=target_date,
            hub_url=effective_hub_url,
        )
    if dry_run:
        root = repos.user.get_primary_root()
        root_id = int(root["id"]) if root and root.get("id") is not None else None
        return daily_brief.dispatch_national_alert(
            repos,
            webhook_url="",
            dry_run=True,
            force=force,
            target_date=target_date,
            hub_url=effective_hub_url,
            user_id=root_id,
        )

    env_hook = _env_notify_webhook()
    results: list[dict[str, Any]] = []
    for u in repos.user.list_active_users_with_notify():
        uid = int(u["id"])
        role = str(u.get("role") or "user")
        entry_base = {"user_id": uid, "username": u.get("username"), "role": role}
        if not u.get("notify_national_alert", True):
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "unsubscribed", "trade_date": target_date})
            continue
        personal = str(u.get("feishu_webhook") or "").strip()
        hook = personal if personal else (env_hook if role == "root" else "")
        if not hook:
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "no_webhook", "trade_date": target_date})
            continue
        try:
            res = daily_brief.dispatch_national_alert(
                repos,
                webhook_url=hook,
                dry_run=False,
                force=force,
                target_date=target_date,
                hub_url=effective_hub_url,
                user_id=uid,
            )
            results.append(
                {
                    **entry_base,
                    "ok": bool(res.get("ok")),
                    "skipped": bool(res.get("skipped")),
                    "reason": res.get("reason"),
                    "trade_date": res.get("trade_date"),
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单用户失败不得阻断其余用户
            log.warning("national alert dispatch failed for user_id=%s: %s", uid, type(exc).__name__)
            results.append(
                {
                    **entry_base,
                    "ok": False,
                    "skipped": False,
                    "reason": type(exc).__name__,
                    "trade_date": target_date,
                }
            )
    return _summarize_dispatch(results)


def dispatch_juejin_weekly_all_users(
    repos: Repos,
    batch_id: str,
    *,
    explicit_webhook: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """向所有活跃且已订阅并绑定 Webhook 的用户派发掘金周度精测报告。"""
    explicit = (explicit_webhook or "").strip()
    if explicit or repos.user is None or repos.user.count() == 0:
        return juejin_funnel.send_juejin_weekly_notify(
            repos,
            batch_id,
            webhook=explicit or _env_juejin_webhook() or None,
            dry_run=dry_run,
            include_ops_details=True,
        )
    if dry_run:
        return juejin_funnel.send_juejin_weekly_notify(
            repos,
            batch_id,
            webhook="",
            dry_run=True,
            include_ops_details=True,
        )

    env_hook = _env_juejin_webhook()
    results: list[dict[str, Any]] = []
    for u in repos.user.list_active_users_with_notify():
        uid = int(u["id"])
        role = str(u.get("role") or "user")
        entry_base = {"user_id": uid, "username": u.get("username"), "role": role}
        if not u.get("notify_juejin_weekly", True):
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "unsubscribed", "trade_date": batch_id})
            continue
        personal = str(u.get("feishu_webhook") or "").strip()
        hook = personal if personal else (env_hook if role == "root" else "")
        if not hook:
            results.append({**entry_base, "ok": True, "skipped": True, "reason": "no_webhook", "trade_date": batch_id})
            continue
        try:
            res = juejin_funnel.send_juejin_weekly_notify(
                repos,
                batch_id,
                webhook=hook,
                dry_run=False,
                include_ops_details=(role == "root"),
            )
            results.append(
                {
                    **entry_base,
                    "ok": bool(res.get("ok")),
                    "skipped": bool(res.get("skipped")),
                    "reason": res.get("reason"),
                    "trade_date": batch_id,
                }
            )
        except Exception as exc:  # noqa: BLE001 - 单用户失败不得阻断其余用户
            log.warning("juejin weekly dispatch failed for user_id=%s: %s", uid, type(exc).__name__)
            results.append(
                {
                    **entry_base,
                    "ok": False,
                    "skipped": False,
                    "reason": type(exc).__name__,
                    "trade_date": batch_id,
                }
            )
    return _summarize_dispatch(results)
