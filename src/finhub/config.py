"""集中配置：路径、数据源、阈值、缓存与安全参数。

所有可变项都可用环境变量覆盖；密钥只从环境变量或 /etc/finhub/finhub.env 读取，
不写默认值、不进日志、不进前端。
"""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


def ensure_bind_allowed(host: str) -> None:
    """非回环监听必须显式打开。应用本身没有登录。"""
    if os.environ.get("FINHUB_ALLOW_LAN", "").strip() == "1":
        return
    raw = (host or "").strip()
    normalized = raw.strip("[]").lower()
    reason = (
        f"拒绝启动：监听地址 {raw or '(空)'} 不是回环地址。"
        "应用没有登录，只允许 127.0.0.1、localhost 或 ::1。"
        "若确需对局域网开放，设置 FINHUB_ALLOW_LAN=1。"
    )
    if normalized in {"localhost", "127.0.0.1", "::1"}:
        return
    try:
        ip = ipaddress.ip_address(normalized)
    except ValueError as exc:
        raise SystemExit(reason) from exc
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_loopback:
        raise SystemExit(reason)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8200
    log_level: str = "INFO"

    data_dir: Path = Path("data")
    db_path: Path = Path("data/finhub.db")
    backup_dir: Path = Path("data/backup")
    backup_keep: int = 7
    web_root: Path = Path("finhub/web")

    request_timeout: float = 12.0
    quote_cache_ttl: int = 30
    kline_cache_ttl: int = 300
    screen_cache_ttl: int = 120
    intraday_cache_path: Path = Path("data/intraday.sqlite3")
    baostock_adjustflag: str = "2"
    baostock_enabled: bool = True

    # 数据源开关与顺序（能力链，逗号分隔）
    quote_sources: tuple[str, ...] = ("tencent", "fuyao", "ifind")
    bar_sources: tuple[str, ...] = ("tencent", "fuyao", "ifind")
    universe_sources: tuple[str, ...] = ("fuyao", "ifind")

    tencent_quote_url: str = "https://qt.gtimg.cn/q="
    tencent_kline_url: str = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
    fuyao_base_url: str = "https://fuyao.aicubes.cn"
    ifind_base_url: str = "https://quantapi.51ifind.com/api/v1"

    fuyao_api_key: str = field(default="", repr=False)
    ifind_refresh_token: str = field(default="", repr=False)
    ifind_access_token: str = field(default="", repr=False)

    # 写接口安全与多用户认证
    allowed_origins: tuple[str, ...] = ()
    csrf_ttl_seconds: int = 28800
    job_rate_limit_seconds: int = 60
    auth_enabled: str = "auto"
    session_ttl_days: int = 30
    cookie_secure: str = "auto"
    session_cookie_name: str = "finhub_session"

    # 展示/分析默认值
    default_capital: float = 100_000.0
    default_fee_pct: float = 0.025
    default_min_fee: float = 5.0
    default_main_ratio: float = 0.7
    default_stop_loss_pct: float = 5.0
    default_page_size: int = 50

    # 掘金双层漏斗与 Worker 鉴权（Token 只从环境变量读取，不进日志/前端）
    juejin_worker_token: str = field(default="", repr=False)
    juejin_funnel_top_n: int = 60
    juejin_promote_top_k: int = 15
    juejin_promote_max_total: int = 30
    juejin_coarse_days: int = 60
    juejin_notify_webhook: str = field(default="", repr=False)
    public_base_url: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        base = Path(_env("FINHUB_HOME", ".")).resolve()
        data_dir = Path(_env("FINHUB_DATA_DIR", str(base / "data"))).resolve()
        return cls(
            app_env=_env("APP_ENV", "development"),
            host=_env("FINHUB_HOST", "127.0.0.1"),
            port=_env_int("FINHUB_PORT", 8200),
            log_level=_env("LOG_LEVEL", "INFO").upper(),
            data_dir=data_dir,
            db_path=Path(_env("FINHUB_DB", str(data_dir / "finhub.db"))).resolve(),
            backup_dir=Path(_env("FINHUB_BACKUP_DIR", str(data_dir / "backup"))).resolve(),
            backup_keep=max(1, _env_int("FINHUB_BACKUP_KEEP", 7)),
            web_root=Path(_env("FINHUB_WEB_ROOT", str(base / "finhub" / "web"))).resolve(),
            request_timeout=_env_float("FINHUB_REQUEST_TIMEOUT", 12.0),
            quote_cache_ttl=_env_int("FINHUB_QUOTE_TTL", 30),
            kline_cache_ttl=_env_int("FINHUB_KLINE_TTL", 300),
            screen_cache_ttl=_env_int("FINHUB_SCREEN_TTL", 120),
            intraday_cache_path=Path(_env("FINHUB_INTRADAY_CACHE",
                                          str(data_dir / "intraday.sqlite3"))).resolve(),
            baostock_adjustflag=_env("BAOSTOCK_ADJUSTFLAG", "2"),
            baostock_enabled=_env_bool("FINHUB_BAOSTOCK_ENABLED", True),
            quote_sources=tuple(x.strip() for x in _env(
                "FINHUB_QUOTE_SOURCES", "tencent,fuyao,ifind").split(",") if x.strip()),
            bar_sources=tuple(x.strip() for x in _env(
                "FINHUB_BAR_SOURCES", "tencent,fuyao,ifind").split(",") if x.strip()),
            universe_sources=tuple(x.strip() for x in _env(
                "FINHUB_UNIVERSE_SOURCES", "fuyao,ifind").split(",") if x.strip()),
            fuyao_api_key=_env("HITHINK_FINANCE_API_KEY"),
            ifind_refresh_token=_env("IFIND_REFRESH_TOKEN"),
            ifind_access_token=_env("IFIND_ACCESS_TOKEN"),
            allowed_origins=tuple(x.strip() for x in _env("FINHUB_ALLOWED_ORIGINS").split(",") if x.strip()),
            csrf_ttl_seconds=_env_int("FINHUB_CSRF_TTL", 28800),
            job_rate_limit_seconds=_env_int("FINHUB_JOB_RATE_LIMIT", 60),
            auth_enabled=_env("FINHUB_AUTH_ENABLED", "auto").lower() or "auto",
            session_ttl_days=max(1, min(365, _env_int("FINHUB_SESSION_TTL_DAYS", 30))),
            cookie_secure=_env("FINHUB_COOKIE_SECURE", "auto").lower() or "auto",
            session_cookie_name=_env("FINHUB_SESSION_COOKIE_NAME", "finhub_session") or "finhub_session",
            default_capital=_env_float("FINHUB_DEFAULT_CAPITAL", 100_000.0),
            default_fee_pct=_env_float("FINHUB_DEFAULT_FEE_PCT", 0.025),
            default_min_fee=_env_float("FINHUB_DEFAULT_MIN_FEE", 5.0),
            default_main_ratio=_env_float("FINHUB_DEFAULT_MAIN_RATIO", 0.7),
            default_stop_loss_pct=_env_float("FINHUB_DEFAULT_STOP_LOSS", 5.0),
            default_page_size=_env_int("FINHUB_DEFAULT_PAGE_SIZE", 50),
            juejin_worker_token=_env("FINHUB_JUEJIN_WORKER_TOKEN"),
            juejin_funnel_top_n=max(1, min(120, _env_int("FINHUB_JUEJIN_FUNNEL_TOP_N", 60))),
            juejin_promote_top_k=max(1, min(50, _env_int("FINHUB_JUEJIN_PROMOTE_TOP_K", 15))),
            juejin_promote_max_total=max(1, min(80, _env_int("FINHUB_JUEJIN_PROMOTE_MAX_TOTAL", 30))),
            juejin_coarse_days=max(20, min(250, _env_int("FINHUB_JUEJIN_COARSE_DAYS", 60))),
            juejin_notify_webhook=_env("FINHUB_JUEJIN_WEBHOOK") or _env("FINHUB_NOTIFY_WEBHOOK"),
            public_base_url=_env("FINHUB_PUBLIC_BASE_URL") or _env("FINHUB_HUB_URL"),
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
