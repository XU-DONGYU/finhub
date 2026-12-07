"""运维 API：状态、任务、备份。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query, Request

from ...config import Settings
from ...db.connection import Database
from ...db.repositories import Repos
from ...errors import ConflictError, ValidationError
from ...services import daily_brief as daily_brief_service
from ...services import jobs as job_service
from ...services import notify as notify_service
from ...services import ops as ops_service
from ..deps import get_db, get_repos, get_settings_dep
from ..helpers import envelope
from ..schemas import DailyNotifySendRequest

router = APIRouter(tags=["ops"])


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
    job_service.cleanup_stale_running_jobs(repos)
    return envelope({"jobs": repos.ops.jobs(max(1, min(limit, 100)))})


@router.post("/ops/jobs/{name}")
def run_job(name: str, request: Request, repos: Repos = Depends(get_repos),
            settings: Settings = Depends(get_settings_dep)) -> dict:
    if name not in job_service.JOBS:
        raise ValidationError(f"未知任务：{name}")
    recent = repos.ops.jobs(5)
    if recent:
        import datetime as dt
        try:
            last = dt.datetime.fromisoformat(recent[0]["started_at"])
            age = (dt.datetime.now(last.tzinfo) - last).total_seconds()
            if age < settings.job_rate_limit_seconds:
                raise ConflictError(f"任务触发过于频繁，请 {int(settings.job_rate_limit_seconds - age)} 秒后再试")
        except (ValueError, TypeError):
            pass
    result = job_service.request_job(name, repos=repos, settings=settings, trigger="web")
    repos.ops.audit(client_host(request), f"job.request:{name}", result)
    return envelope(result)


@router.post("/ops/backup")
def backup(request: Request, repos: Repos = Depends(get_repos),
           settings: Settings = Depends(get_settings_dep)) -> dict:
    recent = repos.ops.jobs(3)
    if recent and recent[0]["job"] == "backup" and recent[0]["status"] in ("queued", "running"):
        raise ConflictError("备份任务已在运行")
    result = job_service.request_job("backup", repos=repos, settings=settings, trigger="web")
    repos.ops.audit(client_host(request), "backup.request", result)
    return envelope(result)


@router.get("/ops/jobs/{job_id}/log")
def job_log(job_id: int, tail: int = Query(200, ge=1, le=500),
            settings: Settings = Depends(get_settings_dep)) -> dict:
    return envelope(job_service.read_job_log(job_id, settings=settings, tail_lines=tail))


@router.post("/ops/jobs/{job_id}/reset")
def reset_job(job_id: int, request: Request, repos: Repos = Depends(get_repos)) -> dict:
    result = job_service.force_reset_job(job_id, repos=repos)
    repos.ops.audit(client_host(request), f"job.reset:{job_id}", result)
    return envelope(result)


@router.get("/ops/notify/preview")
def notify_preview(top_n: int = Query(5, ge=1, le=20), repos: Repos = Depends(get_repos)) -> dict:
    import os
    digest = notify_service.build_weekly_digest(repos, top_n=top_n)
    text = notify_service.format_digest_markdown(digest)
    has_env = bool(os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip())
    return envelope({"digest": digest, "text": text, "env_configured": has_env})


@router.post("/ops/notify/send")
def notify_send(request: Request, body: dict | None = Body(default=None),
                repos: Repos = Depends(get_repos)) -> dict:
    import os
    payload = body if isinstance(body, dict) else {}
    webhook_url = os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip()
    if not webhook_url:
        raise ValidationError("未配置 FINHUB_NOTIFY_WEBHOOK")
    top_n = max(1, min(int(payload.get("top_n") or 5), 20))
    digest = notify_service.build_weekly_digest(repos, top_n=top_n)
    result = notify_service.send_webhook(webhook_url, digest)
    repos.ops.audit(client_host(request), "notify.send", {"ok": result.get("ok"), "status_code": result.get("status_code")})
    return envelope(result)


@router.get("/ops/notify/daily/preview")
def daily_notify_preview(
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    repos: Repos = Depends(get_repos),
) -> dict:
    import os
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    brief = daily_brief_service.build_daily_brief(repos, target_date=date)
    trade_date = str(brief["trade_date"])
    title = f"FinHub 盘后决策简报 ({trade_date})"
    text = daily_brief_service.format_daily_brief_markdown(brief, hub_url=hub_url)
    template = daily_brief_service.choose_feishu_template(brief)
    feishu_card = notify_service.build_feishu_card(title, text, template=template, hub_url=hub_url)
    has_env = bool(os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip())
    already_sent = repos.ops.has_notify_sent("daily", trade_date)
    return envelope({
        "title": title,
        "template": template,
        "trade_date": trade_date,
        "text": text,
        "brief": brief,
        "feishu_card": feishu_card,
        "env_configured": has_env,
        "already_sent": already_sent,
    })


@router.post("/ops/notify/daily/send")
def daily_notify_send(
    request: Request,
    req: DailyNotifySendRequest | None = Body(default=None),
    repos: Repos = Depends(get_repos),
) -> dict:
    import os
    webhook_url = os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip()
    if not webhook_url:
        raise ValidationError("未配置 FINHUB_NOTIFY_WEBHOOK")
    hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
    force = bool(req.force) if req else False
    target_date = req.date if req else None
    result = daily_brief_service.dispatch_daily_brief(
        repos,
        webhook_url=webhook_url,
        dry_run=False,
        force=force,
        target_date=target_date,
        hub_url=hub_url,
    )
    repos.ops.audit(
        client_host(request),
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
    has_env = bool(os.environ.get("FINHUB_NOTIFY_WEBHOOK", "").strip())
    return envelope({
        "should_send": bool(alert.get("should_send")),
        "reason": alert.get("reason"),
        "date": alert.get("date"),
        "text": text,
        "alert": alert,
        "env_configured": has_env,
    })


def client_host(request: Request) -> str:
    forwarded = request.headers.get("X-Real-IP")
    return forwarded or (request.client.host if request.client else "unknown")
