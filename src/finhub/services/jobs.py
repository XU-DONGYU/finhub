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
from ..db.repositories import Repos
from ..errors import ConflictError, ValidationError
from . import backup as backup_service, screening, sync as sync_service, tracking

log = logging.getLogger(__name__)

JOBS = {
    "screen": "重新计算全市场筛选结果",
    "track": "重建 ETF 申赎与指数重叠",
    "overlap": "同步中证指数权重并重建 ETF 重叠矩阵",
    "dragon": "同步最近交易日龙虎榜",
    "backup": "备份 SQLite 数据库",
    "all": "同步行情后重算筛选与追踪",
}


STALE_JOB_MINUTES = 30


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def cleanup_stale_running_jobs(repos: Repos, max_age_minutes: int = STALE_JOB_MINUTES) -> int:
    """将超时卡死的 running/queued 任务自动标记为 failed 并释放锁。"""
    cleaned = 0
    now = dt.datetime.now(dt.timezone.utc)
    for job in repos.ops.running_jobs():
        started = job.get("started_at")
        if not started:
            continue
        try:
            ts = dt.datetime.fromisoformat(str(started))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt.timezone.utc)
            age_min = (now - ts).total_seconds() / 60.0
        except (ValueError, TypeError):
            continue
        if age_min >= max_age_minutes:
            jid = int(job["id"])
            jname = str(job.get("job") or "")
            repos.ops.finish_job(
                jid,
                "failed",
                error=f"任务超时（超过 {max_age_minutes} 分钟未完成），已自动重置",
            )
            if jname:
                repos.ops.release_lock(f"job:{jname}", "web")
            cleaned += 1
    return cleaned


def list_jobs(repos: Repos, limit: int = 20) -> list[dict]:
    """清理超时任务并返回最近的任务列表。"""
    cleanup_stale_running_jobs(repos)
    return repos.ops.jobs(max(1, min(limit, 100)))


def check_job_rate_limit(repos: Repos, settings: Settings) -> None:
    """校验手动触发任务的最小冷却间隔。"""
    recent = repos.ops.jobs(5)
    if recent:
        try:
            last = dt.datetime.fromisoformat(recent[0]["started_at"])
            age = (dt.datetime.now(last.tzinfo) - last).total_seconds()
            if age < settings.job_rate_limit_seconds:
                raise ConflictError(
                    f"任务触发过于频繁，请 {int(settings.job_rate_limit_seconds - age)} 秒后再试"
                )
        except (ValueError, TypeError):
            pass


def check_backup_not_running(repos: Repos) -> None:
    """防止重复提交已在排队或运行中的备份任务。"""
    recent = repos.ops.jobs(3)
    if recent and recent[0]["job"] == "backup" and recent[0]["status"] in ("queued", "running"):
        raise ConflictError("备份任务已在运行")


def force_reset_job(job_id: int, *, repos: Repos) -> dict:
    """手动强制重置卡死的 running/queued 任务并释放锁。"""
    jobs = repos.ops.jobs(100)
    target = next((j for j in jobs if int(j["id"]) == int(job_id)), None)
    if not target:
        raise ValidationError(f"未找到任务 #{job_id}")
    if target.get("status") not in ("running", "queued"):
        raise ValidationError(f"任务 #{job_id} 当前状态为 {target.get('status')}，无需重置")
    jname = str(target.get("job") or "")
    repos.ops.finish_job(int(job_id), "failed", error="运维手动强制重置")
    if jname:
        repos.ops.release_lock(f"job:{jname}", "web")
    return {"job_id": int(job_id), "job": jname, "status": "failed"}


def read_job_log(job_id: int, *, settings: Settings, tail_lines: int = 200) -> dict:
    """安全读取任务日志文件末尾内容（限制在 data_dir/logs 内）。"""
    log_dir = (settings.data_dir / "logs").resolve()
    if not log_dir.exists():
        return {"job_id": int(job_id), "exists": False, "lines": [], "total_lines": 0}
    matches = sorted(log_dir.glob(f"job-{int(job_id)}-*.log"))
    if not matches:
        return {"job_id": int(job_id), "exists": False, "lines": [], "total_lines": 0}
    target = matches[0].resolve()
    if target.parent != log_dir or not target.is_file():
        return {"job_id": int(job_id), "exists": False, "lines": [], "total_lines": 0}
    raw = target.read_bytes()
    if len(raw) > 32 * 1024:
        raw = raw[-(32 * 1024):]
    text = raw.decode("utf-8", errors="replace")
    all_lines = text.splitlines()
    keep = max(1, min(int(tail_lines), 500))
    return {
        "job_id": int(job_id),
        "exists": True,
        "file_name": target.name,
        "total_lines": len(all_lines),
        "lines": all_lines[-keep:],
    }


def request_job(name: str, *, repos: Repos, settings: Settings, trigger: str = "web") -> dict:
    if name not in JOBS:
        raise ValidationError(f"未知任务：{name}")
    cleanup_stale_running_jobs(repos)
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
    env["PYTHONPATH"] = str(_project_root() / "src")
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
            live = sync_service.sync_live_bars(db, repos)
            result = screening.run_screen(repos, trigger=f"job:{job_id}")
            result["live_bars"] = live
        elif name == "track":
            track_data = tracking.sync_track_data(repos)
            weights_res = tracking.sync_overlap_weights(repos)
            result = tracking.rebuild_all(repos)
            if isinstance(result, dict):
                result["track_data"] = track_data
                result["overlap_weights"] = weights_res
        elif name == "overlap":
            weights_res = tracking.sync_overlap_weights(repos)
            result = tracking.rebuild_overlap(repos)
            if isinstance(result, dict):
                result["overlap_weights"] = weights_res
        elif name == "dragon":
            result = tracking.dragon_tiger_sync(repos)
        elif name == "backup":
            result = backup_service.create_backup(db, settings)
        elif name == "all":
            result = sync_service.sync_all(db, repos)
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
