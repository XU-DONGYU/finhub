"""FastAPI 应用：中间件、异常映射、静态资源、路由装配。"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..config import ensure_bind_allowed, get_settings
from ..errors import FinHubError
from ..logging import configure_logging
from ..services import auth as auth_service
from ..services import ops as ops_service
from .deps import get_db, get_repos
from ..backtest5m import router as backtest5m_router
from .routers import backtest as backtest_ensure
from .routers import active_grid, auth, grid, juejin, ops, overlap, overview, portfolio, screener, track

log = logging.getLogger(__name__)

# 参数校验错误的对外文案：只暴露字段中文名与可读原因，不把 pydantic 的
# type/loc/input/ctx 原样回给客户端。字段名来自路由与 schemas，集中在这里便于统一维护。
_FIELD_LABELS: dict[str, str] = {
    "code": "代码",
    "asset": "资产类型",
    "only_pass": "仅看通过",
    "q": "搜索关键词",
    "sort": "排序字段",
    "order": "排序方向",
    "page": "页码",
    "page_size": "每页数量",
    "min_score": "最低评分",
    "waterline": "价格水位筛选",
    "capital": "资金",
    # fee（backtest5m，百分比）与 fee_pct（grid，百分比）语义相近但属于不同接口；
    # 用接口限定词区分，避免用户在两套页面之间看到同一个「手续费率」而无法定位。
    "fee": "回测手续费率",
    "fee_pct": "网格佣金费率",
    "min_fee": "最低佣金",
    "k": "网格系数",
    "stop_loss_pct": "破网止损比例",
    "max_positions": "最大持仓数",
    "slippage_pct": "滑点比例",
    "price_limit_pct": "涨跌停比例",
    "stamp_tax_pct": "印花税比例",
    "transfer_fee_pct": "过户费比例",
    "lower": "区间下限",
    "upper": "区间上限",
    "band_mode": "区间模式",
    "single_lot": "单笔整手",
    "auto_base_position": "自动底仓",
    "reanchor_mode": "移网模式",
    "reanchor_days": "移网触发连续天数",
    "reanchor_cooldown_days": "移网冷却交易日",
    "max_gap_pct": "最大格距上限",
    "equity_granularity": "权益粒度",
    "start": "开始日期",
    "end": "结束日期",
    "k_start": "K 起始值",
    "k_end": "K 结束值",
    "k_step": "K 步长",
    "stop_losses": "破网止损列表",
    "window_days": "滚动窗口天数",
    "in_sample_ratio": "样本内比例",
    "final_blind_days": "最终盲测天数",
    "min_oos_days": "最少样本外天数",
    "primary_metric": "主指标",
    "sampler": "采样方式",
    "n_trials": "试验次数",
    "seed": "随机种子",
    "startup_trials": "预热试验次数",
    "compare_grid": "对比网格",
    "engine": "渲染引擎",
    "title": "报告标题",
    "max_trades": "最大交易数",
    "main_ratio": "主网格资金比例",
    "init_position": "初始仓位",
    "force_refresh": "强制刷新",
    "history_days": "历史天数",
    "calib_days": "校准天数",
    "test_days": "测试天数",
    "step": "步长",
    "gap_scales": "格距缩放列表",
    "init_positions": "初始仓位列表",
    "metric": "评价指标",
    "days": "天数",
    "date": "日期",
    "group": "分组",
    "limit": "数量",
    "board_type": "榜单类型",
    "mode": "模式",
    "weight_date": "权重日期",
    "a": "指数 A",
    "b": "指数 B",
    "belong": "归属范围",
    "refresh": "刷新",
    "tail": "日志行数",
    "job_id": "任务编号",
    "top_n": "前 N 项",
    "codes": "ETF 代码",
    "weights": "资金权重",
    "backtest_days": "回测窗天数",
    "spread_pct": "买卖价差",
    "init_position_pct": "初始仓位",
    "lower_price": "网格下沿",
    "upper_price": "网格上沿",
    "step_pct": "等比格距",
    "base_price": "基准价格",
    "lot_shares": "每格股数",
    "avg_cost": "参考成本价",
    "status": "运行状态",
    "note": "策略备注",
    "force": "强制发送",
    "batch_id": "批次编号",
    "worker_host": "Worker 主机",
    "horizon_weeks": "复盘周期(周)",
    "strategy_key": "策略标识",
    "strategy_name": "策略名称",
    "username": "用户名",
    "password": "密码",
    "current_password": "当前密码",
    "new_password": "新密码",
    "display_name": "显示名称",
    "role": "角色",
    "is_active": "启用状态",
    "feishu_webhook": "飞书 Webhook 地址",
    "notify_daily_brief": "每日盘后网格简报订阅",
    "notify_national_alert": "盘前国家队异动快讯订阅",
    "notify_juejin_weekly": "掘金周度精测报告订阅",
}

_LOCATION_LABELS = {
    "body": "请求体",
    "query": "查询参数",
    "path": "路径参数",
    "header": "请求头",
    "cookie": "Cookie",
}


def _ctx_number(ctx: object, key: str) -> str | None:
    """安全读取 pydantic 约束里的数值，避免把任意 ctx 对象带进响应。"""
    if not isinstance(ctx, dict):
        return None
    value = ctx.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return f"{value:g}" if isinstance(value, float) else str(value)


def _field_label(loc: object) -> str:
    """把 pydantic 的 location 转成中文/字段名，不输出 ``loc`` 本身。"""
    if not isinstance(loc, (tuple, list)) or not loc:
        return "参数"
    parts = [part for part in loc if part not in _LOCATION_LABELS]
    if not parts:
        return _LOCATION_LABELS.get(str(loc[0]), "参数")
    leaf = parts[-1]
    if isinstance(leaf, int):
        parent = str(parts[-2]) if len(parts) >= 2 and not isinstance(parts[-2], int) else ""
        base = _FIELD_LABELS.get(parent, parent or "参数")
        return f"{base}第 {leaf + 1} 项"
    name = str(leaf)
    return _FIELD_LABELS.get(name, name)


def _reason(error: dict) -> str:
    """将 pydantic 的错误类型翻译成一句可读原因，不输出原始 msg/input。"""
    etype = str(error.get("type") or "")
    ctx = error.get("ctx")
    raw_input = error.get("input")
    if etype == "missing":
        return "不能为空"
    if etype == "string_too_short":
        if isinstance(raw_input, str) and not raw_input.strip():
            return "不能为空"
        minimum = _ctx_number(ctx, "min_length")
        if minimum not in (None, "0", "1"):
            return f"长度不能少于 {minimum} 个字符"
        return "不能为空"
    if etype == "string_too_long":
        maximum = _ctx_number(ctx, "max_length")
        return f"长度不能超过 {maximum} 个字符" if maximum else "长度超出限制"
    if etype == "too_short":
        minimum = _ctx_number(ctx, "min_length")
        return f"至少需要 {minimum} 项" if minimum else "数量太少"
    if etype == "too_long":
        maximum = _ctx_number(ctx, "max_length")
        return f"最多允许 {maximum} 项" if maximum else "数量超出限制"
    if etype == "greater_than_equal":
        bound = _ctx_number(ctx, "ge")
        return f"必须大于等于 {bound}" if bound is not None else "小于允许的最小值"
    if etype == "greater_than":
        bound = _ctx_number(ctx, "gt")
        return f"必须大于 {bound}" if bound is not None else "小于允许的最小值"
    if etype == "less_than_equal":
        bound = _ctx_number(ctx, "le")
        return f"必须小于等于 {bound}" if bound is not None else "大于允许的最大值"
    if etype == "less_than":
        bound = _ctx_number(ctx, "lt")
        return f"必须小于 {bound}" if bound is not None else "大于允许的最大值"
    if etype == "multiple_of":
        bound = _ctx_number(ctx, "multiple_of")
        return f"必须是 {bound} 的倍数" if bound is not None else "取值不合法"
    if etype == "string_pattern_mismatch":
        return "格式不正确"
    if etype in {"string_type", "bytes_type"}:
        return "必须是字符串"
    if etype in {"int_type", "int_parsing", "int_from_float"}:
        return "必须是整数"
    if etype in {"float_type", "float_parsing", "decimal_type", "decimal_parsing"}:
        return "必须是数字"
    if etype in {"bool_type", "bool_parsing"}:
        return "必须是布尔值"
    if etype in {"list_type", "tuple_type", "set_type"}:
        return "必须是数组"
    if etype in {"dict_type", "model_type", "model_attributes_type"}:
        return "必须是对象"
    if etype in {"enum", "enum_member", "literal_error"}:
        return "取值不在允许范围内"
    if etype in {"date_type", "date_parsing", "datetime_type", "datetime_parsing"}:
        return "必须是合法日期"
    if etype == "value_error":
        return "取值不合法"
    return "不合法"


def _join_field(field: str, reason: str) -> str:
    """中文标签直接拼接；以英文/数字结尾的标签（如「指数 A」）补一个空格。"""
    if field and field[-1].isascii() and field[-1].isalnum():
        return f"{field} {reason}"
    return f"{field}{reason}"


def _describe_validation_error(error: object) -> str:
    if not isinstance(error, dict):
        return "参数不合法"
    if str(error.get("type") or "") == "json_invalid":
        return "请求体不是合法的 JSON"
    return _join_field(_field_label(error.get("loc")), _reason(error))


def validation_error_message(exc: RequestValidationError) -> str:
    """把 ``RequestValidationError`` 压成一句中文说明，供 400 响应使用。"""
    try:
        errors = list(exc.errors())
    except Exception:  # noqa: BLE001 - 错误处理本身不能再次抛错
        errors = []
    if not errors:
        return "参数校验失败：请求参数不合法"
    first = _describe_validation_error(errors[0])
    suffix = f"（共 {len(errors)} 项参数不合法）" if len(errors) > 1 else ""
    return f"参数校验失败：{first}{suffix}"


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; "
        "base-uri 'self'; form-action 'self'"
    ),
}


def _index_html(token: str) -> str:
    settings = get_settings()
    path = settings.web_root / "index.html"
    if not path.exists():
        return (
            "<!doctype html><meta charset='utf-8'><title>finhub</title>"
            "<h1>finhub 后端已启动</h1><p>前端资源尚未安装："
            f"<code>{path}</code></p>"
        )
    html = path.read_text(encoding="utf-8")
    html = html.replace("{{CSRF_TOKEN}}", token).replace("__CSRF_TOKEN__", token)
    html = html.replace('<meta name="csrf-token" content="">',
                        f'<meta name="csrf-token" content="{token}">')
    if 'name="csrf-token"' not in html and "name='csrf-token'" not in html:
        html = html.replace("</head>", f"<meta name='csrf-token' content='{token}'></head>")
    return html


_PUBLIC_API_PATHS = frozenset({
    "/api/v1/health",
    "/api/v1/csrf",
    "/api/v1/auth/me",
    "/api/v1/auth/login",
    "/api/v1/auth/logout",
})
_PUBLIC_API_PREFIXES = ("/api/v1/juejin/worker/",)
_ROOT_ONLY_PREFIXES = ("/api/v1/ops", "/api/v1/auth/users")
_CSRF_PREFIXES = ("/api/v1/ops", "/api/v1/my-grids", "/api/v1/auth")


def _apply_response_headers(response: Response, path: str) -> Response:
    for k, v in SECURITY_HEADERS.items():
        response.headers.setdefault(k, v)
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/"):
        # 无构建步骤，文件名不带 hash：必须每次 revalidate，否则升级后浏览器会用旧 JS/CSS
        response.headers["Cache-Control"] = "no-cache"
    return response


def _error_response(status_code: int, code: str, message: str, path: str) -> JSONResponse:
    resp = JSONResponse(
        status_code=status_code,
        content={"ok": False, "error": {"code": code, "message": message}},
    )
    return _apply_response_headers(resp, path)  # type: ignore[return-value]


def create_app() -> FastAPI:
    settings = get_settings()
    ensure_bind_allowed(settings.host)
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        get_db().init()
        log.info("finhub %s started, db=%s", __version__, settings.db_path)
        yield

    app = FastAPI(title="finhub", version=__version__, docs_url="/api/docs",
                  openapi_url="/api/openapi.json", lifespan=lifespan)
    app.add_middleware(GZipMiddleware, minimum_size=800)

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        path = request.url.path

        # 认证与 RBAC：除健康检查/CSRF/登录登出/Worker Bearer 接口外，其余 /api/v1/* 按配置鉴权
        if path.startswith("/api/v1/"):
            is_public = path in _PUBLIC_API_PATHS or path.startswith(_PUBLIC_API_PREFIXES)
            raw_token = request.cookies.get(settings.session_cookie_name)
            if is_public:
                if path in ("/api/v1/auth/me", "/api/v1/auth/logout") and raw_token:
                    try:
                        resolved = auth_service.resolve_session(get_repos(), raw_token)
                    except Exception:  # noqa: BLE001
                        resolved = None
                    if resolved is not None:
                        request.state.user = resolved
            else:
                repos = get_repos()
                auth_required = auth_service.is_auth_required(repos, settings)
                if auth_required:
                    user = auth_service.resolve_session(repos, raw_token) if raw_token else None
                    if user is None:
                        return _error_response(401, "UNAUTHORIZED", "请先登录", path)
                    request.state.user = user
                    if path.startswith(_ROOT_ONLY_PREFIXES) and user.get("role") != "root":
                        return _error_response(403, "FORBIDDEN", "需要 root 管理员权限", path)
                else:
                    resolved = auth_service.resolve_session(repos, raw_token) if raw_token else None
                    request.state.user = resolved or auth_service.dev_fallback_user()

        # CSRF + Origin：写接口必须带页面下发的 token
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and path.startswith(_CSRF_PREFIXES):
            token = request.headers.get("X-CSRF-Token", "")
            try:
                ok = get_repos().ops.check_csrf(token)
            except Exception:  # noqa: BLE001
                ok = False
            if not ok:
                return _error_response(403, "FORBIDDEN", "CSRF token 无效或已过期", path)
            origin = request.headers.get("Origin")
            if origin and settings.allowed_origins:
                if origin not in settings.allowed_origins:
                    return _error_response(403, "FORBIDDEN", "Origin 不被允许", path)

        response = await call_next(request)
        return _apply_response_headers(response, path)

    static_dir = settings.web_root / "static"
    app.mount("/static", StaticFiles(directory=str(static_dir), check_dir=False), name="static")

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        repos = get_repos()
        token = ops_service.issue_csrf_token(repos, settings.csrf_ttl_seconds)
        return HTMLResponse(_index_html(token), headers={"Cache-Control": "no-store"})

    @app.get("/favicon.ico")
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/v1/csrf")
    def csrf() -> dict:
        token = ops_service.issue_csrf_token(get_repos(), settings.csrf_ttl_seconds)
        return {"ok": True, "data": {"token": token}}

    app.include_router(overview.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(screener.router, prefix="/api/v1")
    app.include_router(grid.router, prefix="/api/v1")
    app.include_router(track.router, prefix="/api/v1")
    app.include_router(overlap.router, prefix="/api/v1")
    app.include_router(portfolio.router, prefix="/api/v1")
    app.include_router(active_grid.router, prefix="/api/v1")
    app.include_router(juejin.router, prefix="/api/v1")
    app.include_router(ops.router, prefix="/api/v1")
    app.include_router(backtest_ensure.router, prefix="/api/v1")
    app.include_router(backtest5m_router.router, prefix="/api/v1")

    @app.exception_handler(FinHubError)
    async def domain_error(request: Request, exc: FinHubError):
        log.warning("%s %s -> %s: %s", request.method, request.url.path, exc.code, exc.message)
        headers = {"Retry-After": "5"} if exc.status_code == 409 else None
        return JSONResponse(status_code=exc.status_code, headers=headers, content={
            "ok": False,
            "error": {"code": exc.code, "message": exc.message, "detail": exc.detail},
        })

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # 只回传可读 message；不返回 errors() 原始结构，避免 string_too_short/loc 等内部细节泄漏。
        return JSONResponse(status_code=400, content={
            "ok": False,
            "error": {"code": "INVALID_ARGUMENT", "message": validation_error_message(exc)},
        })

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={
            "ok": False,
            "error": {"code": "INTERNAL", "message": "服务内部错误"},
        })

    return app


app = create_app()
