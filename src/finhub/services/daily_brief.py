"""每日盘后网格决策简报 & 盘前国家队异动快讯服务。"""
from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from ..core import active_grid as core_ag
from ..core import screen_config
from ..db.repositories import Repos, now_iso
from . import active_grid as ag_service
from . import market as market_service
from . import notify as notify_service
from . import screening, tracking

log = logging.getLogger(__name__)

_NATIONAL_ALERT_TAGS = frozenset({"逆势护盘", "放量净申购", "放量净赎回"})


def _latest_market_date(repos: Repos) -> str | None:
    try:
        dates = repos.bar.stock_trading_dates(adjust="qfq")
        if dates:
            return str(dates[-1])
    except Exception:  # noqa: BLE001
        pass
    try:
        cov = repos.bar.coverage()
        if cov and cov.get("end"):
            return str(cov["end"])
    except Exception:  # noqa: BLE001
        pass
    return None


def _window_compare(repos: Repos, trading_dates: list[str], end_date: str, lookback_bars: int) -> dict[str, Any] | None:
    valid = [d for d in trading_dates if d <= end_date]
    if len(valid) < 2:
        return None
    end = valid[-1]
    idx = max(0, len(valid) - 1 - lookback_bars)
    start = valid[idx]
    if start >= end:
        return None
    try:
        res = market_service.compare_market(repos, start=start, end=end)
    except Exception:  # noqa: BLE001
        return None
    if not res or not res.get("has_data"):
        return None
    summary = res.get("summary") or {}
    matched = int(summary.get("matched_count") or 0)
    up = int(summary.get("up_count") or 0)
    return {
        "from": res.get("effective_from"),
        "to": res.get("effective_to"),
        "median_ret_pct": summary.get("median_return_pct"),
        "up_ratio": round(up / matched, 4) if matched > 0 else None,
        "matched_count": matched,
    }


def _extract_national_team(repos: Repos) -> dict[str, Any]:
    try:
        mf = tracking.main_force_payload(repos, days=20)
    except Exception:  # noqa: BLE001
        mf = {}
    if not mf or not mf.get("has_sync"):
        return {
            "has_sync": False,
            "date": None,
            "status_tag": None,
            "net_amount": None,
            "net_5d_amount": None,
            "has_counter": False,
            "has_signal": False,
            "clues": [],
        }
    nt = next((f for f in (mf.get("forces") or []) if f.get("id") == "national_team"), None) or {}
    clues = [
        c for c in (mf.get("clues") or [])
        if c.get("force_id") == "national_team" and c.get("date") == mf.get("date")
    ]
    return {
        "has_sync": True,
        "date": mf.get("date"),
        "status_tag": nt.get("status_tag"),
        "net_amount": nt.get("net_amount"),
        "net_5d_amount": nt.get("prev_5d_amount"),
        "has_counter": bool(nt.get("has_counter")),
        "has_signal": bool(nt.get("has_signal")),
        "clues": clues[:3],
    }


def _pick_candidates(repos: Repos, exclude_codes: set[str], limit: int = 3) -> list[dict[str, Any]]:
    if not screening.screen_has_run(repos):
        return []
    candidates: list[dict[str, Any]] = []
    for asset in ("etf", "stock"):
        _total, items = repos.screen.list_items(
            asset, only_pass=True, sort="score", order="desc", page=1, page_size=40
        )
        for it in items:
            code = str(it.get("code") or "")
            if not code or code in exclude_codes:
                continue
            plan = it.get("plan") or {}
            if not plan.get("lot_affordable", True):
                continue
            close = it.get("close")
            lower = plan.get("lower")
            upper = plan.get("upper")
            if close is None or lower is None or upper is None or float(upper) <= float(lower):
                continue
            pos_pct = (float(close) - float(lower)) / (float(upper) - float(lower)) * 100.0
            if pos_pct > 45.0:
                continue
            candidates.append({
                "asset": asset,
                "asset_label": screen_config.ASSET_LABELS.get(asset, asset),
                "code": code,
                "name": it.get("name") or code,
                "score": it.get("score"),
                "grade": it.get("grade"),
                "close": close,
                "lower": lower,
                "upper": upper,
                "step_pct": plan.get("step_pct"),
                "position_pct": round(pos_pct, 1),
            })
    candidates.sort(key=lambda x: (-float(x.get("score") or 0), float(x.get("position_pct") or 100)))
    return candidates[:limit]


def build_daily_brief(
    repos: Repos,
    *,
    target_date: str | None = None,
    top_candidates: int = 3,
    user_id: int | None = None,
    include_ops_alerts: bool = True,
) -> dict[str, Any]:
    """构建只读的每日盘后网格决策简报（不写入任何数据库表）。"""
    effective_user_id = user_id
    if effective_user_id is None and repos.user is not None:
        root = repos.user.get_primary_root()
        if root is not None and root.get("id") is not None:
            effective_user_id = int(root["id"])

    today = dt.date.today().isoformat()
    try:
        trading_dates = repos.bar.stock_trading_dates(adjust="qfq")
    except Exception:  # noqa: BLE001
        trading_dates = []
    latest_bar_date = str(trading_dates[-1]) if trading_dates else _latest_market_date(repos)
    trade_date = target_date or latest_bar_date or today
    is_today_trading_day = bool(latest_bar_date and latest_bar_date == today)

    w5 = _window_compare(repos, trading_dates, trade_date, 5)
    w20 = _window_compare(repos, trading_dates, trade_date, 20)
    nt = _extract_national_team(repos)

    regime = core_ag.classify_market_regime(
        median_ret_5d=w5["median_ret_pct"] if w5 else None,
        median_ret_20d=w20["median_ret_pct"] if w20 else None,
        up_ratio=w5["up_ratio"] if w5 else None,
        national_team_status=nt.get("status_tag"),
        national_team_net_5d=nt.get("net_5d_amount"),
    )

    grid_health = ag_service.list_grids_with_health(repos, user_id=effective_user_id)
    all_items = grid_health["items"]
    active_items = [it for it in all_items if it["status"] == "active"]
    watch_alerts = [
        it for it in all_items
        if it["status"] == "watch" and it["health_status"] in ("BREAK_DOWN", "NEAR_LOW")
    ]
    exclude_codes = {str(it["code"]) for it in all_items if it["status"] in ("active", "watch")}
    candidates = _pick_candidates(repos, exclude_codes, limit=top_candidates)

    if include_ops_alerts:
        sources = repos.ops.sources()
        source_alerts = [
            {
                "source_id": s.get("source_id"),
                "name": s.get("name"),
                "stale": bool(s.get("stale")),
                "error": s.get("error"),
            }
            for s in sources
            if s.get("stale") or s.get("error")
        ]
        sources_initialized = bool(sources)
    else:
        source_alerts = []
        sources_initialized = True

    return {
        "generated_at": now_iso(),
        "trade_date": trade_date,
        "latest_bar_date": latest_bar_date,
        "is_today_trading_day": is_today_trading_day,
        "regime": regime,
        "market_5d": w5,
        "market_20d": w20,
        "national_team": nt,
        "grid_counts": grid_health["counts"],
        "active_grids": active_items,
        "watch_alerts": watch_alerts,
        "candidates": candidates,
        "screen_has_run": screening.screen_has_run(repos),
        "source_alerts": source_alerts,
        "sources_initialized": sources_initialized,
    }


def choose_feishu_template(brief: dict[str, Any]) -> str:
    active_items = brief.get("active_grids") or []
    if any(it.get("health_status") in ("BREAK_DOWN", "BREAK_UP") for it in active_items):
        return "red"
    if any(it.get("health_status") in ("TREND_RISK", "NEAR_LOW", "NEAR_HIGH") for it in active_items):
        return "orange"
    if brief.get("source_alerts"):
        return "orange"
    return "blue"


def _status_emoji(status: str) -> str:
    return {
        "BREAK_DOWN": "🔴",
        "BREAK_UP": "🔵",
        "TREND_RISK": "⚠️",
        "NEAR_LOW": "🟠",
        "NEAR_HIGH": "🟡",
        "NO_PRICE": "⚪",
        "NORMAL": "🟢",
    }.get(status, "🟢")


def format_daily_brief_markdown(
    brief: dict[str, Any],
    *,
    hub_url: str | None = None,
    include_ops_alerts: bool = True,
) -> str:
    """将每日简报格式化为紧凑的三段式飞书 Markdown。"""
    regime = brief.get("regime") or {}
    w5 = brief.get("market_5d")
    w20 = brief.get("market_20d")
    nt = brief.get("national_team") or {}
    active_items = brief.get("active_grids") or []
    watch_alerts = brief.get("watch_alerts") or []
    candidates = brief.get("candidates") or []
    counts = brief.get("grid_counts") or {}

    lines: list[str] = [
        f"**【1. 宏观与国家队水温】{regime.get('label', '中性观望')}**",
    ]
    if w5 or w20:
        parts = []
        if w5 and w5.get("median_ret_pct") is not None:
            up_txt = f"（上涨占比 {w5['up_ratio'] * 100:.0f}%）" if w5.get("up_ratio") is not None else ""
            parts.append(f"近5日中位数 {w5['median_ret_pct']:+.2f}%{up_txt}")
        if w20 and w20.get("median_ret_pct") is not None:
            parts.append(f"近20日中位数 {w20['median_ret_pct']:+.2f}%")
        lines.append(f"- 市场区间：{'，'.join(parts)}")
    else:
        lines.append("- 市场区间：本地全市场日线不足，暂未计算区间强弱")

    if nt.get("has_sync"):
        net5 = nt.get("net_5d_amount")
        net5_txt = f"，近5日净申赎 {net5 / 1e8:+.2f} 亿" if net5 is not None else ""
        lines.append(f"- 国家队(截至 {nt.get('date') or '--'})：{nt.get('status_tag') or '--'}{net5_txt}")
    else:
        lines.append("- 国家队：尚未同步 ETF 份额追踪数据")
    lines.append(f"- 动作倾向：{regime.get('suggestion', '')}")
    lines.append("")

    alert_n = int(counts.get("alert_count") or 0)
    lines.append(f"**【2. 我的实盘网格体检】在跑 {len(active_items)} 只 | 需关注 {alert_n} 只**")
    if not active_items:
        lines.append("- 暂未登记实盘网格，可在单票分析页一键「加入我的实盘网格」")
    else:
        for it in active_items[:12]:
            emoji = _status_emoji(str(it.get("health_status") or ""))
            close_txt = f"{it['close']}" if it.get("close") is not None else "--"
            chg_txt = f" ({it['change_pct']:+.2f}%)" if it.get("change_pct") is not None else ""
            fee_txt = " [⚠️低于最低佣金]" if it.get("min_fee_warning") else ""
            lines.append(
                f"- {emoji} **{it['code']} {it.get('name') or ''}** | 现价 {close_txt}{chg_txt} | {it.get('health_label')}{fee_txt}\n"
                f"  → {it.get('action_hint')}"
            )
    for w in watch_alerts[:3]:
        lines.append(
            f"- 👀 观察标的 **{w['code']} {w.get('name') or ''}** 进入低位（现价 {w.get('close')}，{w.get('health_label')}）"
        )
    lines.append("")

    lines.append("**【3. 候选池低位机会】**")
    if candidates:
        for c in candidates:
            step_txt = f"{float(c['step_pct']) * 100:.2f}%" if c.get("step_pct") else "--"
            lines.append(
                f"- {c['code']} {c['name']}（{c['asset_label']}）| {c['score']}分({c['grade']}) | "
                f"现价 {c['close']}（区间水位 {c['position_pct']}%）| 建议 [{c['lower']}, {c['upper']}] 格距 {step_txt}"
            )
    elif not brief.get("screen_has_run"):
        lines.append("- 尚未执行全市场筛选")
    else:
        lines.append("- 今日暂无处于低位黄金区的新候选标的")

    alerts = brief.get("source_alerts") or []
    if include_ops_alerts and alerts:
        names = "、".join(str(a.get("name") or a.get("source_id")) for a in alerts[:3])
        lines.append(f"\n⚠️ 数据源异常：{names}")
    if hub_url and hub_url.strip():
        lines.append(f"\n工作台：{hub_url.strip()}")
    return "\n".join(lines)


def build_national_team_alert(repos: Repos, *, target_date: str | None = None) -> dict[str, Any]:
    """仅当国家队触发逆势护盘或放量脉冲时返回 should_send=True。"""
    nt = _extract_national_team(repos)
    if not nt.get("has_sync"):
        return {"should_send": False, "reason": "not_synced", "date": None, "national_team": nt}
    nt_date = target_date or str(nt.get("date") or "")
    tag = str(nt.get("status_tag") or "")
    triggered = bool(nt.get("has_counter") or nt.get("has_signal") or tag in _NATIONAL_ALERT_TAGS)
    return {
        "should_send": triggered,
        "reason": "triggered" if triggered else "no_anomaly",
        "date": nt_date,
        "national_team": nt,
    }


def format_national_alert_markdown(alert: dict[str, Any], *, hub_url: str | None = None) -> str:
    nt = alert.get("national_team") or {}
    d = alert.get("date") or nt.get("date") or "--"
    net = nt.get("net_amount")
    net5 = nt.get("net_5d_amount")
    net_txt = f"{net / 1e8:+.2f} 亿元" if net is not None else "--"
    net5_txt = f"{net5 / 1e8:+.2f} 亿元" if net5 is not None else "--"
    lines = [
        f"**国家队资金触发异动信号（数据日 {d}）**",
        f"- 归因状态：**{nt.get('status_tag') or '--'}**",
        f"- 当日净申赎：{net_txt}（近 5 日累计 {net5_txt}）",
    ]
    for c in (nt.get("clues") or [])[:3]:
        if c.get("text"):
            lines.append(f"- 线索：{c['text']}")
    if hub_url and hub_url.strip():
        lines.append(f"\n详情：{hub_url.strip()}")
    return "\n".join(lines)


def has_daily_notify_sent(
    repos: Repos,
    trade_date: str,
    *,
    user_id: int | None = None,
) -> bool:
    """检查指定交易日的盘后决策简报是否已推送。"""
    return repos.ops.has_notify_sent("daily", trade_date, user_id=user_id)


def dispatch_daily_brief(
    repos: Repos,
    *,
    webhook_url: str,
    dry_run: bool = False,
    force: bool = False,
    target_date: str | None = None,
    hub_url: str | None = None,
    user_id: int | None = None,
    include_ops_alerts: bool = True,
) -> dict[str, Any]:
    brief = build_daily_brief(
        repos,
        target_date=target_date,
        user_id=user_id,
        include_ops_alerts=include_ops_alerts,
    )
    trade_date = str(brief["trade_date"])
    title = f"FinHub 盘后决策简报 ({trade_date})"
    text = format_daily_brief_markdown(
        brief,
        hub_url=hub_url,
        include_ops_alerts=include_ops_alerts,
    )
    template = choose_feishu_template(brief)

    if dry_run or not (webhook_url or "").strip():
        return {
            "ok": True,
            "dry_run": True,
            "trade_date": trade_date,
            "title": title,
            "template": template,
            "text": text,
            "brief": brief,
        }

    if not force and not target_date and not brief.get("is_today_trading_day"):
        return {
            "ok": True,
            "skipped": True,
            "reason": "non_trading_day",
            "trade_date": trade_date,
            "latest_bar_date": brief.get("latest_bar_date"),
        }

    if not force and repos.ops.has_notify_sent("daily", trade_date, user_id=user_id):
        return {
            "ok": True,
            "skipped": True,
            "reason": "already_sent",
            "trade_date": trade_date,
        }

    res = notify_service.send_markdown_webhook(
        webhook_url,
        title=title,
        text=text,
        template=template,
        hub_url=hub_url,
    )
    status = "sent" if res.get("ok") else "failed"
    repos.ops.record_notify(
        "daily",
        trade_date,
        status,
        summary=f"status={res.get('status_code')}",
        user_id=user_id,
    )
    return {"trade_date": trade_date, "title": title, "template": template, **res}


def dispatch_national_alert(
    repos: Repos,
    *,
    webhook_url: str,
    dry_run: bool = False,
    force: bool = False,
    target_date: str | None = None,
    hub_url: str | None = None,
    user_id: int | None = None,
) -> dict[str, Any]:
    alert = build_national_team_alert(repos, target_date=target_date)
    trade_date = str(alert.get("date") or dt.date.today().isoformat())
    title = f"FinHub 盘前国家队异动快讯 ({trade_date})"
    text = format_national_alert_markdown(alert, hub_url=hub_url)

    if dry_run or not (webhook_url or "").strip():
        return {
            "ok": True,
            "dry_run": True,
            "should_send": bool(alert.get("should_send")),
            "reason": alert.get("reason"),
            "trade_date": trade_date,
            "title": title,
            "text": text,
            "alert": alert,
        }

    if not force and not alert.get("should_send"):
        return {
            "ok": True,
            "skipped": True,
            "reason": alert.get("reason") or "no_anomaly",
            "trade_date": trade_date,
        }

    if not force and repos.ops.has_notify_sent("national_alert", trade_date, user_id=user_id):
        return {
            "ok": True,
            "skipped": True,
            "reason": "already_sent",
            "trade_date": trade_date,
        }

    nt_tag = str((alert.get("national_team") or {}).get("status_tag") or "")
    tpl = "red" if nt_tag == "逆势护盘" else "orange"
    res = notify_service.send_markdown_webhook(
        webhook_url,
        title=title,
        text=text,
        template=tpl,
        hub_url=hub_url,
    )
    status = "sent" if res.get("ok") else "failed"
    repos.ops.record_notify(
        "national_alert",
        trade_date,
        status,
        summary=f"tag={nt_tag}",
        user_id=user_id,
    )
    return {"trade_date": trade_date, "title": title, **res}
