"""运维 API：状态、任务、备份。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request

from ...config import Settings
from ...errors import ValidationError
from ...services import daily_brief as daily_brief_service
from ...services import jobs as job_service
from ...services import notify as notify_service
from ...services import ops as ops_service
from ...services import user_notify
from ..deps import Database, Repos, actor_label, get_db, get_repos, get_settings_dep, require_root_user
from ..helpers import envelope
from ..schemas import DailyNotifySendRequest

router = APIRouter(tags=["ops"], dependencies=[Depends(require_root_user)])


@router.get("/ops/status")
def status(refresh: bool = Query(False), repos: Repos = Depends(get_repos), db: Database = Depends(get_db),
           settings: Settings = Depends(get_settings_dep)) -> dict:
    job_service.cleanup_stale_running_jobs(repos)
    return envelope(ops_service.status(repos, db, settings=settings, refresh=refresh))


@router.get("/ops/sources")
def sources(repos: Repos = Depends(get_repos)) -> dict:
    return envelope({"sources": ops_service.source_list(repos)})


@router.get("/ops/jobs")
def jobs(limit: int = 20, repos: Repos = Depends(get_repos)) -> dict:
    return envelope({"jobs": job_service.list_jobs(repos, limit)})


@router.post("/ops/jobs/{name}")
def run_job(name: str, request: Request, repos: Repos = Depends(get_repos),
            settings: Settings = Depends(get_settings_dep)) -> dict:
    if name not in job_service.JOBS:
        raise ValidationError(f"未知任务：{name}")
    job_service.check_job_rate_limit(repos, settings)
    result = job_service.request_job(name, repos=repos, settings=settings, trigger="web")
    ops_service.record_audit(repos, actor_label(request, getattr(request.state, "user", None)), f"job.request:{name}", result)
    return envelope(result)


@router.post("/ops/backup")
def backup(request: Request, repos: Repos = Depends(get_repos),
           settings: Settings = Depends(get_settings_dep)) -> dict:
    job_service.check_backup_not_running(repos)
    result = job_service.request_job("backup", repos=repos, settings=settings, trigger="web")
    ops_service.record_audit(repos, actor_label(request, getattr(request.state, "user", None)), "backup.request", result)
    return envelope(result)


@router.get("/ops/jobs/{job_id}/log")
def job_log(job_id: int, tail: int = Query(200, ge=1, le=500),
            settings: Settings = Depends(get_settings_dep)) -> dict:
    return envelope(job_service.read_job_log(job_id, settings=settings, tail_lines=tail))


@router.post("/ops/jobs/{job_id}/reset")
def reset_job(job_id: int, request: Request, repos: Repos = Depends(get_repos)) -> dict:
    result = job_service.force_reset_job(job_id, repos=repos)
    ops_service.record_audit(repos, actor_label(request, getattr(request.state, "user", None)), f"job.reset:{job_id}", result)
    return envelope(result)


@router.get("/ops/notify/preview")
def notify_preview(top_n: int = Query(5, ge=1, le=20), repos: Repos = Depends(get_repos)) -> dict:
    digest = notify_service.build_weekly_digest(repos, top_n=top_n)
    text = notify_service.format_digest_markdown(digest)
    has_hook = bool(user_notify.resolve_root_ops_webhook(repos))
    return envelope({"digest": digest, "text": text, "env_configured": has_hook})


@router.post("/ops/notify/send")
def notify_send(request: Request, body: dict | None = Body(default=None),
                repos: Repos = Depends(get_repos)) -> dict:
    payload = body if isinstance(body, dict) else {}
    webhook_url = user_notify.resolve_root_ops_webhook(repos)
    if not webhook_url:
        raise ValidationError("未配置管理员飞书 Webhook 或 FINHUB_NOTIFY_WEBHOOK")
    top_n = max(1, min(int(payload.get("top_n") or 5), 20))
    digest = notify_service.build_weekly_digest(repos, top_n=top_n)
    result = notify_service.send_webhook(webhook_url, digest)
    ops_service.record_audit(
        repos,
        actor_label(request, getattr(request.state, "user", None)),
        "notify.send",
        {"ok": result.get("ok"), "status_code": result.get("status_code")},
    )
    return envelope(result)


@router.get("/ops/notify/daily/preview")
def daily_notify_preview(
    request: Request,
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    repos: Repos = Depends(get_repos),
) -> dict:
    import os
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    user = getattr(request.state, "user", None)
    uid = user.get("id") if isinstance(user, dict) else None
    brief = daily_brief_service.build_daily_brief(
        repos,
        target_date=date,
        user_id=uid,
        include_ops_alerts=True,
    )
    trade_date = str(brief["trade_date"])
    title = f"FinHub 盘后决策简报 ({trade_date})"
    text = daily_brief_service.format_daily_brief_markdown(
        brief,
        hub_url=hub_url,
        include_ops_alerts=True,
    )
    template = daily_brief_service.choose_feishu_template(brief)
    feishu_card = notify_service.build_feishu_card(title, text, template=template, hub_url=hub_url)
    has_hook = bool(user_notify.resolve_root_ops_webhook(repos))
    already_sent = daily_brief_service.has_daily_notify_sent(repos, trade_date, user_id=uid)
    return envelope({
        "title": title,
        "template": template,
        "trade_date": trade_date,
        "text": text,
        "brief": brief,
        "feishu_card": feishu_card,
        "env_configured": has_hook,
        "already_sent": already_sent,
    })


@router.post("/ops/notify/daily/send")
def daily_notify_send(
    request: Request,
    req: DailyNotifySendRequest | None = Body(default=None),
    repos: Repos = Depends(get_repos),
) -> dict:
    import os
    webhook_url = user_notify.resolve_root_ops_webhook(repos)
    if not webhook_url:
        raise ValidationError("未配置管理员飞书 Webhook 或 FINHUB_NOTIFY_WEBHOOK")
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    user = getattr(request.state, "user", None)
    uid = user.get("id") if isinstance(user, dict) else None
    force = bool(req.force) if req else False
    target_date = req.date if req else None
    result = daily_brief_service.dispatch_daily_brief(
        repos,
        webhook_url=webhook_url,
        dry_run=False,
        force=force,
        target_date=target_date,
        hub_url=hub_url,
        user_id=uid,
        include_ops_alerts=True,
    )
    ops_service.record_audit(
        repos,
        actor_label(request, user),
        "notify.daily.send",
        {"ok": result.get("ok"), "skipped": result.get("skipped"), "trade_date": result.get("trade_date")},
    )
    return envelope(result)


@router.get("/ops/notify/national/preview")
def national_alert_preview(
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    repos: Repos = Depends(get_repos),
) -> dict:
    import os
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    alert = daily_brief_service.build_national_team_alert(repos, target_date=date)
    text = daily_brief_service.format_national_alert_markdown(alert, hub_url=hub_url)
    has_hook = bool(user_notify.resolve_root_ops_webhook(repos))
    return envelope({
        "should_send": bool(alert.get("should_send")),
        "reason": alert.get("reason"),
        "date": alert.get("date"),
        "text": text,
        "alert": alert,
        "env_configured": has_hook,
    })
