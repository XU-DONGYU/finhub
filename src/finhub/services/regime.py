"""市场环境判定编排服务：聚合 20 日全市场区间对比与 5 日国家队资金流，带 300s TTL 缓存。"""
from __future__ import annotations

from typing import Any

from ..core import main_force, market_regime as regime_core
from ..db.repositories import Repos
from . import market as market_service, tracking as tracking_service
from .cache import TTLCache

_REGIME_TTL_SECONDS = 300.0
_REGIME_CACHE = TTLCache(maxsize=64)


def invalidate_regime_cache() -> None:
    """日线或 ETF 追踪数据更新后失效市场环境缓存。"""
    _REGIME_CACHE.clear()


def _db_cache_key(repos: Repos) -> tuple[int, str]:
    db_obj = getattr(repos.bar, "db", None)
    return id(db_obj), str(getattr(db_obj, "path", ""))


def _summarize_national_team_5d(repos: Repos) -> dict[str, Any]:
    """仅读取近 5 个交易日 ETF 申赎流向与指数日涨幅，计算国家队 5 日口径。"""
    dates = repos.track.flow_dates(regime_core.REGIME_LOOKBACK_FLOW_DAYS + 5)
    if not dates:
        return {"synced": False}

    recent_dates = dates[-regime_core.REGIME_LOOKBACK_FLOW_DAYS :]
    closes = repos.track.index_closes()
    rets_by_date = tracking_service._index_returns_by_date(closes)  # noqa: SLF001

    net_amount = 0.0
    latest_net_amount: float | None = None
    has_counter = False
    has_signal = False
    max_abs_z: float | None = None

    for day in recent_dates:
        etf_rows = repos.track.flow_day(day)
        buckets, _tagged_etfs, _tagged_dt = main_force.summarize_day(
            etf_rows,
            [],
            rets_by_date.get(day),
        )
        nt = buckets.get("national_team") or {}
        day_net = float(nt.get("net_amount") or 0.0)
        net_amount += day_net
        latest_net_amount = day_net
        if nt.get("has_counter"):
            has_counter = True
        if nt.get("has_signal"):
            has_signal = True

        for row in etf_rows:
            gid = str(row.get("group_id") or "")
            if gid not in main_force.NATIONAL_CORE_GROUPS:
                continue
            z_val = row.get("z")
            if z_val is None:
                continue
            try:
                az = abs(float(z_val))
            except (TypeError, ValueError):
                continue
            if max_abs_z is None or az > max_abs_z:
                max_abs_z = az

    return {
        "synced": True,
        "as_of": recent_dates[-1],
        "days": len(recent_dates),
        "net_amount": net_amount,
        "latest_net_amount": latest_net_amount,
        "has_counter": has_counter,
        "has_signal": has_signal,
        "max_z": max_abs_z,
    }


def _build_regime(repos: Repos) -> dict[str, Any]:
    trading_dates = market_service._cached_stock_trading_dates(repos, adjust="qfq")  # noqa: SLF001
    if len(trading_dates) > regime_core.REGIME_LOOKBACK_COMPARE_DAYS:
        end_date = trading_dates[-1]
        start_date = trading_dates[-1 - regime_core.REGIME_LOOKBACK_COMPARE_DAYS]
        compare_summary = market_service.compare_market(repos, start=start_date, end=end_date)
    else:
        compare_summary = {"has_data": False}

    national_flow = _summarize_national_team_5d(repos)
    return regime_core.evaluate_market_regime(compare_summary, national_flow)


def market_regime(repos: Repos) -> dict[str, Any]:
    """获取当前 A 股市场环境判定结果（300s TTL 缓存）。"""
    key = _db_cache_key(repos)
    return _REGIME_CACHE.get_or_set(key, _REGIME_TTL_SECONDS, lambda: _build_regime(repos))
