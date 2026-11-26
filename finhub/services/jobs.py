"""后台任务：加锁、状态机、子进程隔离。

Web 进程只负责创建 job_run 并 spawn 一个独立 Python 进程；同步计算在子进程里跑，
避免更新峰值内存挤压 Web（服务器仅 1.6GB）。
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import subprocess
import sys
from pathlib import Path

from ..config import Settings
from ..db.repositories import Repos, now_iso
from ..errors import ConflictError, ValidationError
from . import screening, sync as sync_service, tracking

log = logging.getLogger(__name__)

JOBS = {
    "screen": "重新计算全市场筛选结果",
    "track": "重建 ETF 申赎与指数重叠",
    "dragon": "同步最近交易日龙虎榜",
    "backup": "备份 SQLite 数据库",
    "all": "同步行情后重算筛选与追踪",
}


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def request_job(name: str, *, repos: Repos, settings: Settings, trigger: str = "web") -> dict:
    if name not in JOBS:
        raise ValidationError(f"未知任务：{name}")
    running = repos.ops.running_jobs()
    if running:
        raise ConflictError(f"已有任务在运行：{running[0]['job']} #{running[0]['id']}")
    # 上一次进程被 kill 时可能留下锁；没有 running job 说明可以安全清理
    repos.ops.release_lock(f"job:{name}", "web")
    if not repos.ops.acquire_lock(f"job:{name}", "web"):
        raise ConflictError("任务锁已被占用")
    job_id = repos.ops.create_job(name, trigger)
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"job-{job_id}-{name}.log"
    env = dict(os.environ)
    env["FINHUB_JOB_ID"] = str(job_id)
    env["FINHUB_JOB_NAME"] = name
    env["PYTHONPATH"] = str(_project_root())
    try:
        log_file = open(log_path, "ab")
        try:
            proc = subprocess.Popen(
                [sys.executable, "-m", "finhub.cli", "run-job", "--id", str(job_id), "--name", name],
                cwd=str(_project_root()), env=env,
                stdout=log_file, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        finally:
            log_file.close()
    except Exception as exc:  # noqa: BLE001
        repos.ops.finish_job(job_id, "failed", error=str(exc)[:500])
        repos.ops.release_lock(f"job:{name}", "web")
        raise
    return {"job_id": job_id, "name": name, "pid": proc.pid, "log": str(log_path)}


def run_job(job_id: int, name: str, *, repos: Repos, db, settings: Settings) -> dict:
    if name not in JOBS:
        repos.ops.finish_job(job_id, "failed", error="unknown job")
        return {"ok": False, "error": "unknown job"}
    try:
        if name == "screen":
            sync_service.sync_legacy_bars(db, settings.legacy_screener_db)
            live = sync_service.sync_live_bars(db, repos)
            result = screening.run_screen(repos, trigger=f"job:{job_id}")
            result["live_bars"] = live
        elif name == "track":
            sync_service.sync_ashare(db, settings.legacy_ashare_db,
                                     settings.legacy_ashare_www, repos)
            result = tracking.rebuild_all(repos)
        elif name == "dragon":
            result = tracking.dragon_tiger_sync(repos)
        elif name == "backup":
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            dest = settings.backup_dir / f"finhub-{stamp}.db"
            db.backup(dest)
            result = {"backup": str(dest)}
        elif name == "all":
            result = sync_service.sync_all(
                db, repos, screener_db=settings.legacy_screener_db,
                ashare_db=settings.legacy_ashare_db, ashare_www=settings.legacy_ashare_www)
        else:  # pragma: no cover
            result = {"ok": False}
        repos.ops.finish_job(job_id, "success", stats=result)
        repos.ops.audit("system", f"job:{name}", {"job_id": job_id, "status": "success"})
        return {"ok": True, "result": result}
    except Exception as exc:  # noqa: BLE001
        log.exception("job failed %s", name)
        repos.ops.finish_job(job_id, "failed", error=str(exc)[:1000])
        repos.ops.audit("system", f"job:{name}", {"job_id": job_id, "status": "failed",
                                                 "error": str(exc)[:300]})
        return {"ok": False, "error": str(exc)}
    finally:
        repos.ops.release_lock(f"job:{name}", "web")
