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
from . import screening

log = logging.getLogger(__name__)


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

    sources = repos.ops.sources()
    source_alerts: list[dict[str, Any]] = []
    for src in sources:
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
        "screen_has_run": screening.screen_has_run(repos),
        "top_picks": top_picks,
        "anomalies": anomalies[:20],
        "source_alerts": source_alerts,
        # 空库（source_status 无记录）≠ 所有数据源正常；供渲染层区分两种
        # 空态，缺省该字段的旧摘要按已初始化处理以保持向后兼容。
        "sources_initialized": bool(sources),
    }


def format_digest_markdown(digest: dict[str, Any]) -> str:
    """将周报摘要格式化为可读文本/Markdown。"""
    lines = [f"【finhub 每周网格与异常巡检】({digest.get('generated_at', '')[:10]})", ""]
    # 兼容没有该字段的旧摘要：默认按“已运行过筛选”渲染。
    screen_has_run = bool(digest.get("screen_has_run", True))
    for asset, picks in (digest.get("top_picks") or {}).items():
        label = screen_config.ASSET_LABELS.get(asset, asset)
        lines.append(f"■ {label} Top {len(picks)}：")
        if not picks:
            lines.append("  - 暂无通过筛选的标的" if screen_has_run else "  - 尚未执行筛选")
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
    # 兼容没有该字段的旧摘要：默认按“已初始化”渲染，不改变既有调用方行为。
    sources_initialized = bool(digest.get("sources_initialized", True))
    if alerts:
        lines.append(f"■ 数据源异常告警（{len(alerts)}）：")
        for s in alerts:
            lines.append(f"  - {s['source_id']}({s['name']})：{s.get('error') or '数据陈旧'}")
    elif not sources_initialized:
        lines.append("■ 数据源状态：尚未同步（暂无状态记录）")
    else:
        lines.append("■ 数据源状态：全部正常")
    return "\n".join(lines)


def _is_host_in_domains(url: str, domains: tuple[str, ...]) -> bool:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    if not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in domains)


def _build_webhook_payload(url: str, text: str) -> dict[str, Any]:
    if _is_host_in_domains(url, ("feishu.cn", "larksuite.com")):
        return {"msg_type": "text", "content": {"text": text}}
    if _is_host_in_domains(url, ("qyapi.weixin.qq.com",)):
        return {"msgtype": "text", "text": {"content": text}}
    if _is_host_in_domains(url, ("oapi.dingtalk.com",)):
        return {"msgtype": "text", "text": {"content": text}}
    return {"title": "finhub 每周网格与异常巡检", "text": text}


_BLOCKED_WEBHOOK_NAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata.google.com",
    "instance-data",
}
_SHARED_ADDRESS_SPACE = ipaddress.ip_network("100.64.0.0/10")

FEISHU_WEBHOOK_HOSTS = frozenset({"open.feishu.cn", "open.larksuite.com"})
FEISHU_HOOK_PATH_PREFIX = "/open-apis/bot/v2/hook/"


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


def check_feishu_webhook_url(url: str) -> str:
    """严格校验飞书/Lark 官方自定义机器人 Webhook 地址（含公网 IP SSRF 防护）。"""
    cleaned = (url or "").strip()
    if not cleaned:
        raise ValidationError("飞书 Webhook 地址为空")
    if len(cleaned) > 256:
        raise ValidationError("飞书 Webhook 地址长度不能超过 256 个字符")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise ValidationError("飞书 Webhook 地址不能包含空白或控制字符")
    target = check_webhook_url(cleaned)
    parsed = urlsplit(target)
    host = (parsed.hostname or "").lower().rstrip(".")
    path = parsed.path or ""
    token = path[len(FEISHU_HOOK_PATH_PREFIX):] if path.startswith(FEISHU_HOOK_PATH_PREFIX) else ""
    if (
        host not in FEISHU_WEBHOOK_HOSTS
        or not path.startswith(FEISHU_HOOK_PATH_PREFIX)
        or not token
        or "/" in token
    ):
        raise ValidationError(
            "仅支持飞书官方自定义机器人 Webhook 地址（open.feishu.cn 或 open.larksuite.com）"
        )
    return target


def mask_webhook_url(url: str) -> str:
    """脱敏 Webhook URL，仅保留域名与末尾 4 位，避免泄漏机器人密钥。"""
    cleaned = (url or "").strip()
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    if parsed.path.startswith(FEISHU_HOOK_PATH_PREFIX):
        token = parsed.path[len(FEISHU_HOOK_PATH_PREFIX):]
        masked_token = f"****{token[-4:]}" if len(token) > 4 else "****"
        return f"{parsed.scheme}://{parsed.netloc}{FEISHU_HOOK_PATH_PREFIX}{masked_token}"
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}/****"
    return "****"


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


def build_feishu_card(
    title: str,
    markdown_text: str,
    *,
    template: str = "blue",
    hub_url: str | None = None,
) -> dict[str, Any]:
    """构造飞书自定义机器人交互式卡片（interactive card）。"""
    tpl = template if template in ("blue", "orange", "red", "green", "wathet") else "blue"
    elements: list[dict[str, Any]] = [
        {"tag": "markdown", "content": markdown_text},
    ]
    if hub_url and hub_url.strip():
        elements.append({"tag": "hr"})
        elements.append(
            {
                "tag": "action",
                "actions": [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "打开 FinHub 工作台"},
                        "type": "primary",
                        "url": hub_url.strip(),
                    }
                ],
            }
        )
    return {
        "msg_type": "interactive",
        "card": {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": tpl,
            },
            "elements": elements,
        },
    }


def _response_ok(resp: Any, *, is_feishu: bool) -> bool:
    code = int(getattr(resp, "status_code", 0) or 0)
    if not (200 <= code < 300):
        return False
    if is_feishu and hasattr(resp, "json"):
        try:
            body = resp.json()
            if isinstance(body, dict) and "code" in body:
                return int(body["code"]) == 0
        except Exception:  # noqa: BLE001
            pass
    return True


def send_markdown_webhook(
    url: str,
    *,
    title: str,
    text: str,
    template: str = "blue",
    hub_url: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """发送 Markdown 决策消息（飞书走交互卡片，其他渠道回退标准文本结构）。"""
    if not url or not url.strip():
        return {"ok": False, "skipped": True, "reason": "webhook url empty"}
    target = check_webhook_url(url)
    is_feishu = _is_host_in_domains(target, ("feishu.cn", "larksuite.com"))
    if is_feishu:
        payload = build_feishu_card(title, text, template=template, hub_url=hub_url)
    else:
        payload = _build_webhook_payload(target, f"{title}\n\n{text}")
    resp = requests.post(target, json=payload, timeout=timeout, allow_redirects=False)
    ok = _response_ok(resp, is_feishu=is_feishu)
    if not ok:
        log.warning("markdown notify webhook failed: status=%s", getattr(resp, "status_code", None))
    return {
        "ok": ok,
        "status_code": getattr(resp, "status_code", None),
        "length": len(text),
        "channel": "feishu_card" if is_feishu else "webhook_text",
    }
