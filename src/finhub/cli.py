"""命令行入口：初始化、迁移、同步、任务、备份、启动。"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .api.deps import get_db, get_repos
from .config import ensure_bind_allowed, get_settings
from .errors import FinHubError
from .logging import configure_logging
from .services import jobs as job_service
from .services import screening, sync, tracking

log = logging.getLogger(__name__)


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _sync_error(what: str, exc: BaseException) -> int:
    """把同步异常转成稳定的 JSON 错误信封，避免 CLI 抛裸 traceback。"""
    if isinstance(exc, FinHubError):
        error: dict = {"code": exc.code, "message": exc.message}
        if exc.detail:
            error["detail"] = exc.detail
    else:
        error = {"code": "INTERNAL_ERROR",
                 "message": str(exc) or exc.__class__.__name__}
    _print_json({"ok": False, "command": "sync", "what": what, "error": error})
    return 1


def _run_sync(what: str, action, *, fail_on_stage_error: bool = False) -> int:
    """执行一个同步分支：成功打印结果，失败打印结构化错误并返回非零。"""
    try:
        result = action()
    except FinHubError as exc:
        return _sync_error(what, exc)
    except Exception as exc:  # noqa: BLE001 - CLI 边界必须可诊断，不泄漏裸 traceback
        log.exception("sync %s failed", what)
        return _sync_error(what, exc)
    _print_json(result)
    if fail_on_stage_error and isinstance(result, dict):
        if any(isinstance(v, dict) and v.get("error") for v in result.values()):
            return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="finhub")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("initdb")
    sub.add_parser("backup")

    p_mig = sub.add_parser("migrate")
    p_mig.add_argument("--screener-db", default="/srv/grid-screener/data/grid_screener.db")
    p_mig.add_argument("--ashare-db", default="/srv/ashare/state/ashare.db")
    p_mig.add_argument("--ashare-www", default="/srv/ashare/www/ashare/data")

    p_sync = sub.add_parser("sync")
    p_sync.add_argument("what", choices=["screen", "track", "overlap", "dragon", "all"])

    p_job = sub.add_parser("run-job")
    p_job.add_argument("--id", type=int, required=True)
    p_job.add_argument("--name", required=True)

    p_serve = sub.add_parser("serve")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)

    p_notify = sub.add_parser("weekly-notify")
    p_notify.add_argument("--webhook", default=None)
    p_notify.add_argument("--top-n", type=int, default=5)
    p_notify.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    db = get_db()
    repos = get_repos()

    if args.cmd == "initdb":
        db.init()
        print(json.dumps({"ok": True, "db": str(settings.db_path)}))
        return 0
    if args.cmd == "backup":
        from .services.backup import create_backup
        print(json.dumps({"ok": True, **create_backup(db, settings)}))
        return 0
    if args.cmd == "migrate":
        from .migration import migrate_legacy
        result = migrate_legacy(db, screener_db=args.screener_db,
                                ashare_db=args.ashare_db, ashare_www=args.ashare_www)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "sync":
        if args.what == "screen":
            def action():
                live = sync.sync_live_bars(db, repos)
                result = screening.run_screen(repos, trigger="cli")
                if isinstance(result, dict):
                    result["live_bars"] = live
                return result
        elif args.what == "track":
            def action():
                weights = tracking.sync_overlap_weights(repos)
                result = tracking.rebuild_all(repos)
                if isinstance(result, dict):
                    result["overlap_weights"] = weights
                return result
        elif args.what == "overlap":
            def action():
                weights = tracking.sync_overlap_weights(repos)
                result = tracking.rebuild_overlap(repos)
                if isinstance(result, dict):
                    result["overlap_weights"] = weights
                return result
        elif args.what == "dragon":
            def action():
                return tracking.dragon_tiger_sync(repos)
        else:
            def action():
                return sync.sync_all(db, repos)
        return _run_sync(args.what, action, fail_on_stage_error=args.what == "all")
    if args.cmd == "run-job":
        result = job_service.run_job(args.id, args.name, repos=repos, db=db, settings=settings)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("ok") else 1
    if args.cmd == "serve":
        import uvicorn
        host = args.host or settings.host
        ensure_bind_allowed(host)
        uvicorn.run("finhub.api.app:app", host=host,
                    port=args.port or settings.port, log_level=settings.log_level.lower())
        return 0
    if args.cmd == "weekly-notify":
        import os
        from .services import notify
        digest = notify.build_weekly_digest(repos, top_n=args.top_n)
        from .errors import ValidationError
        webhook = args.webhook or os.environ.get("FINHUB_NOTIFY_WEBHOOK", "")
        if args.dry_run or not webhook:
            print(notify.format_digest_markdown(digest))
            return 0
        try:
            res = notify.send_webhook(webhook, digest)
        except ValidationError as exc:
            print(exc.message, file=sys.stderr)
            return 1
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    return 2


if __name__ == "__main__":
    sys.exit(main())
