"""命令行入口：初始化、迁移、同步、任务、备份、启动。"""
from __future__ import annotations

import argparse
import json
import sys

from .api.deps import get_db, get_repos
from .config import ensure_bind_allowed, get_settings
from .logging import configure_logging
from .services import jobs as job_service
from .services import screening, sync, tracking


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
    p_sync.add_argument("what", choices=["screen", "track", "dragon", "all"])
    p_sync.add_argument("--screener-db", default="/srv/grid-screener/data/grid_screener.db")
    p_sync.add_argument("--ashare-db", default="/srv/ashare/state/ashare.db")
    p_sync.add_argument("--ashare-www", default="/srv/ashare/www/ashare/data")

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
        import datetime as dt
        import shutil
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        dest = settings.backup_dir / f"finhub-{stamp}.db"
        db.backup(dest)
        intraday = settings.intraday_cache_path
        if intraday.exists():
            shutil.copy2(intraday, settings.backup_dir / f"intraday-{stamp}.sqlite3")
        # 只保留最近 7 份，避免 900MB/份把磁盘吃满
        backups = sorted(settings.backup_dir.glob("finhub-*.db"))
        for old in backups[:-7]:
            try:
                old.unlink()
            except OSError:
                pass
        intraday_backups = sorted(settings.backup_dir.glob("intraday-*.sqlite3"))
        for old in intraday_backups[:-7]:
            try:
                old.unlink()
            except OSError:
                pass
        print(json.dumps({"ok": True, "backup": str(dest), "kept": min(len(backups), 7)}))
        return 0
    if args.cmd == "migrate":
        from .migration import migrate_legacy
        result = migrate_legacy(db, screener_db=args.screener_db,
                                ashare_db=args.ashare_db, ashare_www=args.ashare_www)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "sync":
        if args.what == "screen":
            sync.sync_legacy_bars(db, args.screener_db)
            live = sync.sync_live_bars(db, repos)
            result = screening.run_screen(repos, trigger="cli")
            result["live_bars"] = live
        elif args.what == "track":
            sync.sync_ashare(db, args.ashare_db, args.ashare_www, repos)
            tracking.sync_overlap_weights(repos)
            result = tracking.rebuild_all(repos)
        elif args.what == "dragon":
            result = tracking.dragon_tiger_sync(repos)
        else:
            result = sync.sync_all(db, repos, screener_db=args.screener_db,
                                   ashare_db=args.ashare_db, ashare_www=args.ashare_www)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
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
