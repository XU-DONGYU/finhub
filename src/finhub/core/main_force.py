"""主力定义与资金归因：将每日 ETF 申赎与龙虎榜数据归因到四大主力分类。

四大主力定义：
1. national_team（国家队 / 中央汇金系）：
   中央汇金投资、汇金资管、证金等平准护盘资金。
   追踪逻辑：核心大盘宽基（000016 上证50、000300 沪深300、000905 中证500、000852 中证1000）
   出现 L1/L2 脉冲放量申赎，或指数当日下跌 <= -1.0% 时出现 >= 3 亿元的逆势净申购。
2. bank_insurer（银行 / 险资 / 社保）：
   国有大行理财、保险资金、社保基金及养老金等长线配置资金。
   追踪逻辑：大盘价值宽基（000016 上证50、000300 沪深300、000510 中证A500）
   排除国家队脉冲日后的常态化稳健净申赎。
3. institution（机构席位 / 公募 / QFII）：
   公募基金、券商自营/资管、QFII 等主动配置与成长型机构资金。
   追踪逻辑：成长宽基（000688 科创50、399006 创业板、000905 中证500、000852 中证1000）
   常态净申赎 + 龙虎榜机构专用席位净买入。
4. hot_money（活跃游资）：
   一线游资、活跃营业部及短线题材接力资金。
   追踪逻辑：龙虎榜游资营业部净买入与活跃度聚合。
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

NATIONAL_CORE_GROUPS = frozenset({"000016", "000300", "000905", "000852"})
BANK_INSURER_GROUPS = frozenset({"000016", "000300", "000510"})
COUNTER_MARKET_DROP = -0.01
COUNTER_MARKET_MIN_AMOUNT = 300_000_000.0  # 3 亿元

FORCE_DEFINITIONS: list[dict[str, str]] = [
    {
        "id": "national_team",
        "name": "国家队 / 中央汇金系",
        "short_name": "国家队/汇金",
        "badge": "护盘平准",
        "institutions": "中央汇金投资、汇金资管、证金公司等",
        "method": "监测上证50/沪深300/中证500/中证1000 头部宽基 ETF 的 L1/L2 脉冲放量申赎，以及大盘下跌 ≥1% 时的逆势净申购（≥3 亿元）。",
        "color": "#dc2626",
    },
    {
        "id": "bank_insurer",
        "name": "银行 / 险资 / 社保",
        "short_name": "银行/险资/社保",
        "badge": "长线配置",
        "institutions": "国有大行理财、保险机构、社保基金、养老金",
        "method": "监测上证50/沪深300/中证A500 等核心价值宽基 ETF 排除国家队脉冲日后的常态稳健净申赎。",
        "color": "#2563eb",
    },
    {
        "id": "institution",
        "name": "机构席位 / 公募",
        "short_name": "机构/公募",
        "badge": "主动配置",
        "institutions": "公募基金、券商自营/资管、QFII 外资",
        "method": "监测科创50/创业板/中证500/中证1000 成长宽基 ETF 常态申赎，叠加龙虎榜机构专用席位净买入。",
        "color": "#059669",
    },
    {
        "id": "hot_money",
        "name": "活跃游资",
        "short_name": "活跃游资",
        "badge": "短线情绪",
        "institutions": "一线游资、知名活跃券商营业部",
        "method": "监测龙虎榜游资营业部净买入、上榜标的活跃度及短线资金聚合方向。",
        "color": "#d97706",
    },
]

FORCE_BY_ID = {item["id"]: item for item in FORCE_DEFINITIONS}


def force_definitions() -> list[dict[str, str]]:
    """返回四大主力定义的深拷贝，避免下游修改污染模块级常量。"""
    return deepcopy(FORCE_DEFINITIONS)


def classify_etf_row(row: dict[str, Any], index_ret: float | None = None) -> tuple[str, str]:
    """把单只 ETF 当日申赎归因到某一类主力，返回 (force_id, reason_tag)。"""
    gid = str(row.get("group_id") or "000300")
    amount = float(row.get("amount_est") or 0.0)
    is_signal = bool(row.get("l1") or row.get("group_l2") or row.get("signal") == "L1")
    is_counter_buy = (
        index_ret is not None
        and index_ret <= COUNTER_MARKET_DROP
        and amount >= COUNTER_MARKET_MIN_AMOUNT
    )

    if gid in NATIONAL_CORE_GROUPS and (is_signal or is_counter_buy):
        tag = "逆势护盘" if is_counter_buy else "脉冲放量"
        return "national_team", tag
    if gid in BANK_INSURER_GROUPS:
        return "bank_insurer", "价值配置"
    return "institution", "成长配置"


def _direction(amount: float) -> str:
    if amount > 1e6:
        return "in"
    if amount < -1e6:
        return "out"
    return "flat"


def _status_tag(force_id: str, net_amount: float, *, has_counter: bool = False, has_signal: bool = False) -> str:
    if force_id == "national_team":
        if has_counter:
            return "逆势护盘"
        if has_signal and net_amount > 0:
            return "放量净申购"
        if has_signal and net_amount < 0:
            return "放量净赎回"
        return "平稳观望" if abs(net_amount) < 1e7 else ("净流入" if net_amount > 0 else "净流出")
    if force_id == "bank_insurer":
        if net_amount >= 5e8:
            return "积极配置"
        if net_amount <= -5e8:
            return "减仓兑现"
        return "稳健微调" if abs(net_amount) >= 1e7 else "持平"
    if force_id == "institution":
        if net_amount >= 3e8:
            return "机构净买"
        if net_amount <= -3e8:
            return "机构净卖"
        return "小幅调仓" if abs(net_amount) >= 1e7 else "观望"
    # hot_money
    if net_amount >= 1e8:
        return "游资活跃"
    if net_amount <= -1e8:
        return "游资撤离"
    return "短线分歧" if abs(net_amount) >= 1e6 else "清淡"


def summarize_day(
    etf_rows: list[dict[str, Any]],
    dt_items: list[dict[str, Any]],
    index_rets: dict[str, float | None] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """归因单日 ETF 申赎与龙虎榜，返回 (forces_map, tagged_etfs, tagged_dt)。"""
    rets = index_rets or {}
    buckets: dict[str, dict[str, Any]] = {
        fid: {
            "id": fid,
            "name": FORCE_BY_ID[fid]["name"],
            "short_name": FORCE_BY_ID[fid]["short_name"],
            "color": FORCE_BY_ID[fid]["color"],
            "etf_amount": 0.0,
            "dt_amount": 0.0,
            "net_amount": 0.0,
            "active_count": 0,
            "has_counter": False,
            "has_signal": False,
        }
        for fid in FORCE_BY_ID
    }

    tagged_etfs: list[dict[str, Any]] = []
    for row in etf_rows:
        gid = str(row.get("group_id") or "000300")
        iret = rets.get(gid)
        fid, reason = classify_etf_row(row, iret)
        amt = float(row.get("amount_est") or 0.0)
        b = buckets[fid]
        b["etf_amount"] += amt
        if abs(amt) > 1e5:
            b["active_count"] += 1
        if reason == "逆势护盘":
            b["has_counter"] = True
        if row.get("l1") or row.get("group_l2") or row.get("signal") == "L1":
            b["has_signal"] = True
        tagged_etfs.append({
            **row,
            "force_id": fid,
            "force_name": FORCE_BY_ID[fid]["short_name"],
            "force_reason": reason,
        })

    tagged_dt: list[dict[str, Any]] = []
    for item in dt_items:
        org_net = float(item.get("org_net_buy") or 0.0)
        hm_net = float(item.get("hot_money_net_buy") or 0.0)
        force_ids: list[str] = []
        if org_net != 0:
            buckets["institution"]["dt_amount"] += org_net
            buckets["institution"]["active_count"] += 1
            force_ids.append("institution")
        if hm_net != 0:
            buckets["hot_money"]["dt_amount"] += hm_net
            buckets["hot_money"]["active_count"] += 1
            force_ids.append("hot_money")
        tagged_dt.append({**item, "force_ids": force_ids})

    for fid, b in buckets.items():
        b["etf_amount"] = round(b["etf_amount"], 2)
        b["dt_amount"] = round(b["dt_amount"], 2)
        b["net_amount"] = round(b["etf_amount"] + b["dt_amount"], 2)
        b["direction"] = _direction(b["net_amount"])
        b["status_tag"] = _status_tag(
            fid, b["net_amount"],
            has_counter=b["has_counter"], has_signal=b["has_signal"],
        )

    return buckets, tagged_etfs, tagged_dt
