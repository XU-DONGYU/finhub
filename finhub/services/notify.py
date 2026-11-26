"""每周异常与网格标的提醒推送服务（支持飞书 / 企业微信 / 钉钉 / 通用 Webhook）。"""
from __future__ import annotations

import logging
from typing import Any, Iterable

import requests

from ..core import screen_config
from ..db.repositories import Repos, now_iso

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
        "top_picks": top_picks,
        "anomalies": anomalies[:20],
        "source_alerts": source_alerts,
    }


def format_digest_markdown(digest: dict[str, Any]) -> str:
    """将周报摘要格式化为可读文本/Markdown。"""
    lines = [f"【finhub 每周网格与异常巡检】({digest.get('generated_at', '')[:10]})", ""]
    for asset, picks in (digest.get("top_picks") or {}).items():
        label = screen_config.ASSET_LABELS.get(asset, asset)
        lines.append(f"■ {label} Top {len(picks)}：")
        if not picks:
            lines.append("  - 暂无通过筛选的标的")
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


def send_webhook(url: str, digest: dict[str, Any], *, timeout: float = 10.0) -> dict[str, Any]:
    """发送周报到 Webhook，返回发送结果。"""
    if not url or not url.strip():
        return {"ok": False, "skipped": True, "reason": "webhook url empty"}
    text = format_digest_markdown(digest)
    payload = _build_webhook_payload(url, text)
    resp = requests.post(url, json=payload, timeout=timeout)
    ok = 200 <= resp.status_code < 300
    if not ok:
        log.warning("weekly notify webhook failed: status=%s", resp.status_code)
    return {"ok": ok, "status_code": resp.status_code, "length": len(text)}
