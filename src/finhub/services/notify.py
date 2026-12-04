"""每周异常与网格标的提醒推送服务（支持飞书 / 企业微信 / 钉钉 / 通用 Webhook）。"""
from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Any, Iterable
from urllib.parse import urlsplit

import requests

from ..core import screen_config
from ..db.repositories import Repos, now_iso
from ..errors import ValidationError

log = logging.getLogger(__name__)


def _screen_status(repos: Repos) -> dict[str, Any]:
    """读取筛选运行账本，区分「从未筛选」与「筛选后无标的通过」。

    读路径只依赖 `screen_run` 这一条 Run Ledger，不根据 Top 0 反推状态。
    假仓库（单测）或未迁移旧库没有该方法时保守降级为「尚未执行筛选」。
    """
    screen = getattr(repos, "screen", None)
    finder = getattr(screen, "latest_success_run", None)
    run = finder() if callable(finder) else None
    if not callable(finder) and hasattr(screen, "latest_run"):
        # 兼容只暴露 latest_run 的旧仓库 / 测试替身；仍要求成功且带开始时间。
        candidate = screen.latest_run()
        if (isinstance(candidate, dict) and candidate.get("status") == "success"
                and candidate.get("started_at")):
            run = candidate
    if not isinstance(run, dict) or not run.get("started_at"):
        return {"has_run": False, "last_run_id": None, "last_run_at": None,
                "last_run_status": None}
    return {
        "has_run": True,
        "last_run_id": run.get("id"),
        "last_run_at": run.get("finished_at") or run.get("started_at"),
        "last_run_status": run.get("status"),
    }


def build_weekly_digest(
    repos: Repos,
    *,
    assets: Iterable[str] = ("etf", "stock"),
    top_n: int = 5,
) -> dict[str, Any]:
    """汇总本周 Top 网格标的、破网/单边异动及数据源健康异常。"""
    chosen = [a for a in assets if a in screen_config.ASSETS]
    top_picks: dict[str, list[dict[str, Any]]] = {}
    anomalies: list[dict[str, Any]] = []
    screen_status = _screen_status(repos)

    for asset in chosen:
        _total, items = repos.screen.list_items(
            asset, only_pass=True, sort="score", order="desc", page=1, page_size=max(top_n, 30)
        )
        picks: list[dict[str, Any]] = []
        for it in items[:top_n]:
            plan = it.get("plan") or {}
            picks.append(
                {
                    "code": it.get("code"),
                    "name": it.get("name"),
                    "score": it.get("score"),
                    "grade": it.get("grade"),
                    "close": it.get("close"),
                    "lower": plan.get("lower"),
                    "upper": plan.get("upper"),
                    "step_pct": plan.get("step_pct"),
                    "lot_affordable": plan.get("lot_affordable", True),
                }
            )
        top_picks[asset] = picks

        for it in items:
            plan = it.get("plan") or {}
            close = it.get("close")
            lower = plan.get("lower")
            upper = plan.get("upper")
            adx = it.get("adx")
            reasons: list[str] = []
            if close is not None and lower is not None and close < lower:
                reasons.append(f"跌破下轨({close}<{lower})")
            elif close is not None and upper is not None and close > upper:
                reasons.append(f"突破上轨({close}>{upper})")
            if adx is not None and adx > 30:
                reasons.append(f"ADX={adx:.1f}走强(防单边)")
            if reasons:
                anomalies.append(
                    {
                        "asset": asset,
                        "code": it.get("code"),
                        "name": it.get("name"),
                        "score": it.get("score"),
                        "reasons": reasons,
                    }
                )

    source_alerts: list[dict[str, Any]] = []
    for src in repos.ops.sources():
        if src.get("stale") or src.get("error"):
            source_alerts.append(
                {
                    "source_id": src.get("source_id"),
                    "name": src.get("name"),
                    "stale": bool(src.get("stale")),
                    "error": src.get("error"),
                    "data_date": src.get("data_date"),
                }
            )

    return {
        "generated_at": now_iso(),
        "screen_status": screen_status,
        "top_picks": top_picks,
        "anomalies": anomalies[:20],
        "source_alerts": source_alerts,
    }


def format_digest_markdown(digest: dict[str, Any]) -> str:
    """将周报摘要格式化为可读文本/Markdown。

    空 Top 有两种语义：从未跑过筛选（空库）写「尚未执行筛选」；确实跑过筛选
    但没有标的通过才写「暂无通过筛选的标的」。两者不能互相代替。
    """
    lines = [f"【finhub 每周网格与异常巡检】({digest.get('generated_at', '')[:10]})", ""]
    screen_ran = bool((digest.get("screen_status") or {}).get("has_run"))
    for asset, picks in (digest.get("top_picks") or {}).items():
        label = screen_config.ASSET_LABELS.get(asset, asset)
        lines.append(f"■ {label} Top {len(picks)}：")
        if not picks:
            lines.append("  - 暂无通过筛选的标的" if screen_ran else "  - 尚未执行筛选")
        for p in picks:
            step = f"{p['step_pct'] * 100:.2f}%" if p.get("step_pct") else "--"
            lot_tag = "" if p.get("lot_affordable", True) else " [不足1手]"
            lines.append(
                f"  - {p['code']} {p['name']} | {p['score']}分({p['grade']}) | "
                f"现价 {p.get('close')} | 区间 [{p.get('lower')}, {p.get('upper')}] | 格距 {step}{lot_tag}"
            )
        lines.append("")

    anomalies = digest.get("anomalies") or []
    lines.append(f"■ 破网/趋势异动预警（共 {len(anomalies)} 条）：")
    if not anomalies:
        lines.append("  - 无异常")
    for a in anomalies[:10]:
        lines.append(f"  - [{a['asset']}] {a['code']} {a['name']}：{', '.join(a['reasons'])}")
    lines.append("")

    alerts = digest.get("source_alerts") or []
    if alerts:
        lines.append(f"■ 数据源异常告警（{len(alerts)}）：")
        for s in alerts:
            lines.append(f"  - {s['source_id']}({s['name']})：{s.get('error') or '数据陈旧'}")
    else:
        lines.append("■ 数据源状态：全部正常")
    return "\n".join(lines)


def _build_webhook_payload(url: str, text: str) -> dict[str, Any]:
    lower = url.lower()
    if "feishu.cn" in lower or "larksuite.com" in lower:
        return {"msg_type": "text", "content": {"text": text}}
    if "qyapi.weixin.qq.com" in lower:
        return {"msgtype": "text", "text": {"content": text}}
    if "oapi.dingtalk.com" in lower:
        return {"msgtype": "text", "text": {"content": text}}
    return {"title": "finhub 每周网格与异常巡检", "text": text}


_BLOCKED_WEBHOOK_NAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.google.com",
    "instance-data",
}
_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")


def _blocked_ip(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return True
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if any((
        ip.is_private,
        ip.is_loopback,
        ip.is_link_local,
        ip.is_multicast,
        ip.is_reserved,
        ip.is_unspecified,
    )):
        return True
    return isinstance(ip, ipaddress.IPv4Address) and ip in _SHARED_ADDRESS_SPACE


def check_webhook_url(url: str) -> str:
    """只接受解析到公网地址的 https Webhook。"""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValidationError("Webhook 地址为空")
    parsed = urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValidationError("Webhook 只接受 https 地址")
    if parsed.username or parsed.password:
        raise ValidationError("Webhook 地址不能包含账号")
    host = parsed.hostname.lower().rstrip(".")
    if host in _BLOCKED_WEBHOOK_NAMES or host.endswith((".localhost", ".local", ".internal")):
        raise ValidationError("Webhook 地址不能指向本机或云元数据")
    port = parsed.port or 443
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValidationError("Webhook 主机名无法解析") from exc
    addresses = [item[4][0] for item in infos if item[4]]
    if not addresses or any(_blocked_ip(addr) for addr in addresses):
        raise ValidationError("Webhook 地址不能指向回环、链路本地、私网或云元数据")
    return cleaned


def send_webhook(url: str, digest: dict[str, Any], *, timeout: float = 10.0) -> dict[str, Any]:
    """发送周报到 Webhook，返回发送结果。"""
    if not url or not url.strip():
        return {"ok": False, "skipped": True, "reason": "webhook url empty"}
    target = check_webhook_url(url)
    text = format_digest_markdown(digest)
    payload = _build_webhook_payload(target, text)
    resp = requests.post(target, json=payload, timeout=timeout, allow_redirects=False)
    ok = 200 <= resp.status_code < 300
    if not ok:
        log.warning("weekly notify webhook failed: status=%s", resp.status_code)
    return {"ok": ok, "status_code": resp.status_code, "length": len(text)}
