"""运维 API：状态、任务、备份。写操作由 app 中间件校验 CSRF。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ...config import Settings
from ...db.connection import Database
from ...db.repositories import Repos
from ...errors import ConflictError, ValidationError
from ...services import jobs as job_service
from ...services import ops as ops_service
from ..deps import get_db, get_repos, get_settings_dep
from ..helpers import envelope

router = APIRouter(tags=["ops"])


@router.get("/ops/status")
def status(repos: Repos = Depends(get_repos), db: Database = Depends(get_db)) -> dict:
    return envelope(ops_service.status(repos, db))


@router.get("/ops/sources")
def sources(repos: Repos = Depends(get_repos)) -> dict:
    return envelope({"sources": ops_service.source_list(repos)})


@router.get("/ops/jobs")
def jobs(limit: int = 20, repos: Repos = Depends(get_repos)) -> dict:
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


def client_host(request: Request) -> str:
    forwarded = request.headers.get("X-Real-IP")
    return forwarded or (request.client.host if request.client else "unknown")
