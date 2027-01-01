"""命令行入口：初始化、迁移、同步、任务、备份、启动。"""
from __future__ import annotations

import argparse
import json
import sys
import traceback

from .config import ensure_bind_allowed, get_settings
from .errors import FinHubError
from .logging import configure_logging
from .runtime import get_db, get_repos
from .services import jobs as job_service
from .services import ops as ops_service, screening, sync, tracking

SYNC_TARGETS = ("screen", "track", "overlap", "dragon", "universe", "all")


def _print_json(payload: object) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _sync_screen(db, repos) -> dict:
    """CLI screen：先补齐已入库日 K，再重算全市场筛选（对齐 run_job）。"""
    live = sync.sync_live_bars(db, repos)
    result = screening.run_screen(repos, trigger="cli")
    if isinstance(result, dict):
        result["live_bars"] = live
    return result


def _sync_track(repos) -> dict:
    """CLI track：拉取交易所 ETF 份额、净值、指数日线与权重后重建 ETF 申赎与重叠物化结果。"""
    track_data = tracking.sync_track_data(repos)
    weights = tracking.sync_overlap_weights(repos)
    result = tracking.rebuild_all(repos)
    if isinstance(result, dict):
        result["track_data"] = track_data
        result["overlap_weights"] = weights
    return result


def _sync_overlap(repos) -> dict:
    """CLI overlap：只同步指数权重并重建重叠矩阵。"""
    weights = tracking.sync_overlap_weights(repos)
    result = tracking.rebuild_overlap(repos)
    if isinstance(result, dict):
        result["overlap_weights"] = weights
    return result


def _dispatch_sync(what: str, db, repos) -> dict:
    if what == "screen":
        return _sync_screen(db, repos)
    if what == "track":
        return _sync_track(repos)
    if what == "overlap":
        return _sync_overlap(repos)
    if what == "dragon":
        return tracking.dragon_tiger_sync(repos)
    if what == "universe":
        return sync.sync_universe(repos)
    if what == "all":
        # sync_all 自身按 screen/track/dragon 分阶段隔离异常。
        return sync.sync_all(db, repos)
    raise ValueError(f"未知同步目标：{what}")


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
    """执行一个同步分支：成功打印结果，失败打印结构化错误并返回非零。

    诊断信息只写 stderr，stdout 始终是一段可直接 ``json.loads`` 的 JSON，
    便于 systemd/定时脚本消费。``sync all`` 可选地在任一阶段失败时返回 1。
    """
    try:
        result = action()
    except FinHubError as exc:
        return _sync_error(what, exc)
    except Exception as exc:  # noqa: BLE001 - CLI 边界必须可诊断，不泄漏裸 traceback
        traceback.print_exc(file=sys.stderr)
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

    p_sync = sub.add_parser(
        "sync",
        help="同步行情/筛选/追踪数据",
        description=(
            "按目标同步已入库数据并重建物化结果；空库或上游无数据时输出 "
            "JSON 错误并以非零码退出。首次导入旧库请先用 migrate 子命令。"
        ),
    )
    p_sync.add_argument("what", choices=SYNC_TARGETS,
                        help="screen=行情+筛选；track=ETF申赎+重叠；"
                             "overlap=仅指数权重+重叠；dragon=龙虎榜；"
                             "universe=标的目录(A股/ETF)；all=全部")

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

    p_daily = sub.add_parser("daily-notify")
    p_daily.add_argument("--webhook", default=None)
    p_daily.add_argument("--dry-run", action="store_true")
    p_daily.add_argument("--force", action="store_true")
    p_daily.add_argument("--date", default=None)

    p_nat = sub.add_parser("national-alert")
    p_nat.add_argument("--webhook", default=None)
    p_nat.add_argument("--dry-run", action="store_true")
    p_nat.add_argument("--force", action="store_true")
    p_nat.add_argument("--date", default=None)

    p_jf = sub.add_parser("juejin-funnel", help="执行阶段一 60 日 5m 粗筛并生成掘金周度任务单")
    p_jf.add_argument("--top-n", type=int, default=None)
    p_jf.add_argument("--promote-k", type=int, default=None)
    p_jf.add_argument("--max-total", type=int, default=None)
    p_jf.add_argument("--days", type=int, default=None)
    p_jf.add_argument("--batch-id", default=None)
    p_jf.add_argument("--no-ensure-5m", action="store_true")
    p_jf.add_argument("--sleep-seconds", type=float, default=0.8)
    p_jf.add_argument("--dry-run", action="store_true")

    sub.add_parser("juejin-paper-track", help="刷新历史推荐 1/4/12 周复盘表现")

    p_jn = sub.add_parser("juejin-notify", help="发送掘金周度精测决策简报")
    p_jn.add_argument("--batch-id", required=True)
    p_jn.add_argument("--webhook", default=None)
    p_jn.add_argument("--dry-run", action="store_true")

    p_user = sub.add_parser("user", help="管理内置多用户账号与冒烟会话")
    user_sub = p_user.add_subparsers(dest="user_cmd", required=True)

    user_sub.add_parser("list", help="列出全部用户（不含密码哈希）")

    p_ucreate = user_sub.add_parser("create", help="创建用户")
    p_ucreate.add_argument("--username", required=True)
    p_ucreate.add_argument("--role", choices=("root", "user"), default="user")
    p_ucreate.add_argument("--display-name", default="")
    p_ucreate.add_argument("--password-file", default=None)
    p_ucreate.add_argument("--password-stdin", action="store_true")
    p_ucreate.add_argument("--allow-legacy-length", action="store_true")

    p_uupsert = user_sub.add_parser("upsert", help="创建或更新用户（更新时吊销旧会话）")
    p_uupsert.add_argument("--username", required=True)
    p_uupsert.add_argument("--role", choices=("root", "user"), default="user")
    p_uupsert.add_argument("--display-name", default=None)
    p_uupsert.add_argument("--inactive", action="store_true")
    p_uupsert.add_argument("--password-file", default=None)
    p_uupsert.add_argument("--password-stdin", action="store_true")
    p_uupsert.add_argument("--allow-legacy-length", action="store_true")

    p_upwd = user_sub.add_parser("set-password", help="重置用户密码并吊销旧会话")
    p_upwd.add_argument("--username", required=True)
    p_upwd.add_argument("--password-file", default=None)
    p_upwd.add_argument("--password-stdin", action="store_true")
    p_upwd.add_argument("--allow-legacy-length", action="store_true")

    p_uact = user_sub.add_parser("set-active", help="启用或停用用户")
    p_uact.add_argument("--username", required=True)
    p_uact.add_argument("--active", required=True, choices=("0", "1", "true", "false"))

    p_usmoke = user_sub.add_parser("mint-smoke-session", help="签发短期冒烟测试会话 Token（仅输出裸 Token）")
    p_usmoke.add_argument("--username", default="root")
    p_usmoke.add_argument("--ttl", type=int, default=120)

    p_urevoke = user_sub.add_parser("revoke-session", help="吊销指定会话 Token")
    p_urevoke.add_argument("--token", default=None)
    p_urevoke.add_argument("--token-stdin", action="store_true")

    args = parser.parse_args(argv)
    settings = get_settings()
    configure_logging(settings.log_level)
    db = get_db()
    repos = get_repos()

    if args.cmd == "initdb":
        db.init()
        pruned = ops_service.prune_legacy_sources(repos)
        print(json.dumps({"ok": True, "db": str(settings.db_path),
                          "pruned_legacy_sources": pruned}))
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
        return _run_sync(
            args.what,
            lambda: _dispatch_sync(args.what, db, repos),
            fail_on_stage_error=args.what == "all",
        )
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
    if args.cmd == "daily-notify":
        import os
        from .errors import ValidationError
        from .services import daily_brief
        webhook = args.webhook or os.environ.get("FINHUB_NOTIFY_WEBHOOK", "")
        hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
        try:
            res = daily_brief.dispatch_daily_brief(
                repos,
                webhook_url=webhook,
                dry_run=args.dry_run or not webhook,
                force=args.force,
                target_date=args.date,
                hub_url=hub_url,
            )
        except ValidationError as exc:
            print(exc.message, file=sys.stderr)
            return 1
        if args.dry_run or not webhook:
            print(res.get("text", ""))
            return 0
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.cmd == "national-alert":
        import os
        from .errors import ValidationError
        from .services import daily_brief
        webhook = args.webhook or os.environ.get("FINHUB_NOTIFY_WEBHOOK", "")
        hub_url = os.environ.get("FINHUB_HUB_URL", "").strip() or None
        try:
            res = daily_brief.dispatch_national_alert(
                repos,
                webhook_url=webhook,
                dry_run=args.dry_run or not webhook,
                force=args.force,
                target_date=args.date,
                hub_url=hub_url,
            )
        except ValidationError as exc:
            print(exc.message, file=sys.stderr)
            return 1
        if args.dry_run or not webhook:
            print(res.get("text", ""))
            return 0
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1
    if args.cmd == "juejin-funnel":
        from .services import juejin_funnel
        result = juejin_funnel.build_weekly_batch(
            repos,
            top_n=args.top_n,
            promote_k=args.promote_k,
            max_total=args.max_total,
            coarse_days=args.days,
            ensure_5m=not args.no_ensure_5m,
            batch_id=args.batch_id,
            sleep_seconds=args.sleep_seconds,
            dry_run=args.dry_run,
        )
        _print_json(result)
        return 0
    if args.cmd == "juejin-paper-track":
        from .services import juejin_funnel
        _print_json(juejin_funnel.refresh_paper_track(repos))
        return 0
    if args.cmd == "juejin-notify":
        from .services import juejin_funnel
        res = juejin_funnel.send_juejin_weekly_notify(
            repos, args.batch_id, webhook=args.webhook, dry_run=args.dry_run
        )
        if args.dry_run or res.get("skipped"):
            print(res.get("text", ""))
            return 0
        _print_json(res)
        return 0 if res.get("ok") else 1
    if args.cmd == "user":
        return _run_user_cmd(args, repos)
    return 2


def _read_secret_input(password_file: str | None, password_stdin: bool, *, label: str = "密码") -> str:
    from pathlib import Path
    from .errors import ValidationError

    if bool(password_file) == bool(password_stdin):
        raise ValidationError(f"必须且只能指定 --{label}-file 或 --{label}-stdin 之一")
    if password_file:
        raw = Path(password_file).read_text(encoding="utf-8")
    else:
        raw = sys.stdin.read()
    return raw.rstrip("\r\n")


def _run_user_cmd(args, repos) -> int:
    from .errors import NotFoundError, ValidationError
    from .services import auth as auth_service

    try:
        cmd = args.user_cmd
        if cmd == "list":
            _print_json({"ok": True, "users": auth_service.list_users(repos)})
            return 0
        if cmd == "create":
            password = _read_secret_input(args.password_file, args.password_stdin, label="password")
            auth_service.create_user(
                repos,
                username=args.username,
                password=password,
                role=args.role,
                display_name=args.display_name,
                allow_legacy_length=bool(args.allow_legacy_length),
            )
            created = auth_service.get_user_by_username(repos, args.username)
            _print_json({"ok": True, "user": created})
            return 0
        if cmd == "upsert":
            password = _read_secret_input(args.password_file, args.password_stdin, label="password")
            auth_service.upsert_user(
                repos,
                username=args.username,
                password=password,
                role=args.role,
                display_name=args.display_name,
                is_active=not bool(args.inactive),
                allow_legacy_length=bool(args.allow_legacy_length),
            )
            saved = auth_service.get_user_by_username(repos, args.username)
            _print_json({"ok": True, "user": saved})
            return 0
        if cmd == "set-password":
            password = _read_secret_input(args.password_file, args.password_stdin, label="password")
            target = repos.user.get_by_username(args.username) if repos.user else None
            if target is None:
                raise NotFoundError(f"用户 '{args.username}' 不存在")
            auth_service.reset_user_password(
                repos,
                int(target["id"]),
                password,
                allow_legacy_length=bool(args.allow_legacy_length),
            )
            saved = auth_service.get_user_by_username(repos, args.username)
            _print_json({"ok": True, "user": saved})
            return 0
        if cmd == "set-active":
            target = repos.user.get_by_username(args.username) if repos.user else None
            if target is None:
                raise NotFoundError(f"用户 '{args.username}' 不存在")
            active = args.active in ("1", "true")
            user = auth_service.update_user(repos, int(target["id"]), {"is_active": active})
            _print_json({"ok": True, "user": user})
            return 0
        if cmd == "mint-smoke-session":
            token = auth_service.mint_smoke_session(
                repos,
                username=args.username,
                ttl_seconds=args.ttl,
            )
            print(token)
            return 0
        if cmd == "revoke-session":
            if bool(args.token) == bool(args.token_stdin):
                raise ValidationError("必须且只能指定 --token 或 --token-stdin 之一")
            raw_token = args.token if args.token else sys.stdin.read().rstrip("\r\n")
            revoked = auth_service.logout(repos, raw_token)
            _print_json({"ok": True, "revoked": bool(revoked)})
            return 0
        raise ValidationError(f"未知 user 子命令：{cmd}")
    except FinHubError as exc:
        _print_json({"ok": False, "error": {"code": exc.code, "message": exc.message}})
        return 1
    except OSError as exc:
        _print_json({"ok": False, "error": {"code": "IO_ERROR", "message": str(exc)}})
        return 1


if __name__ == "__main__":
    sys.exit(main())
