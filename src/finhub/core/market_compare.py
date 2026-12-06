"""全市场双时点区间涨跌幅纯计算引擎。

无任何 DB / FastAPI / HTTP 依赖；所有输入为普通 list/dict，输出为可序列化字典。
"""
from __future__ import annotations

from bisect import bisect_right
import datetime as dt
import math
import statistics
from typing import Any

from ..errors import ValidationError
from .screen_rules import _name_is_st

LOOKBACK_TRADING_DAYS = 15
MAX_DRILLDOWN_VISIBLE = 120

BOARD_LABELS: dict[str, str] = {
    "main": "主板",
    "chinext": "创业板",
    "star": "科创板",
    "bse": "北交所",
    "other": "其他",
}

BUCKET_DEFS: tuple[dict[str, Any], ...] = (
    {"label": "<-20%", "lo": None, "hi": -20.0, "side": "down"},
    {"label": "-20%~-10%", "lo": -20.0, "hi": -10.0, "side": "down"},
    {"label": "-10%~-5%", "lo": -10.0, "hi": -5.0, "side": "down"},
    {"label": "-5%~-2%", "lo": -5.0, "hi": -2.0, "side": "down"},
    {"label": "-2%~0%", "lo": -2.0, "hi": 0.0, "side": "down"},
    {"label": "0%", "lo": 0.0, "hi": 0.0, "side": "flat"},
    {"label": "0%~2%", "lo": 0.0, "hi": 2.0, "side": "up"},
    {"label": "2%~5%", "lo": 2.0, "hi": 5.0, "side": "up"},
    {"label": "5%~10%", "lo": 5.0, "hi": 10.0, "side": "up"},
    {"label": "10%~20%", "lo": 10.0, "hi": 20.0, "side": "up"},
    {"label": ">20%", "lo": 20.0, "hi": None, "side": "up"},
)


def empty_market_compare(
    *,
    min_date: str | None = None,
    max_date: str | None = None,
    requested_start: str | None = None,
    requested_end: str | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """空库或行情不足时的稳定空态结构。

    即使 ``has_data=False`` 也返回完整的 ``summary`` / ``buckets`` / ``items``，
    让 API 消费方无需为冷启动单独分支即可渲染 11 档直方图与计数骨架。
    """
    return {
        "has_data": False,
        "adjust": "qfq",
        "requested_start": requested_start,
        "requested_end": requested_end,
        "effective_from": None,
        "effective_to": None,
        "min_date": min_date,
        "max_date": max_date,
        "default_group_by": "board",
        "sector_coverage_pct": 0.0,
        "cap_coverage_pct": 0.0,
        "area_metric": "market_cap",
        "cap_syncing": False,
        "presets": [],
        "summary": {
            "total_active": 0,
            "matched_count": 0,
            "newly_listed_count": 0,
            "missing_bar_count": 0,
            "fallback_count": 0,
            "up_count": 0,
            "flat_count": 0,
            "down_count": 0,
            "median_return_pct": None,
            "mean_return_pct": None,
        },
        "buckets": [{**bdef, "count": 0} for bdef in BUCKET_DEFS],
        "warnings": list(warnings or []),
        "items": [],
    }


def infer_board(code: str, exchange: str | None = None, market: str | None = None) -> str:
    """根据证券代码、交易所与 market 元数据推断 A 股板块标识。"""
    mk = (market or "").strip()
    if "科创" in mk:
        return "star"
    if "创业" in mk:
        return "chinext"
    if "北交" in mk:
        return "bse"
    if "主板" in mk:
        return "main"

    c = (code or "").strip()
    ex = (exchange or "").strip().upper()
    if c.startswith(("688", "689")):
        return "star"
    if c.startswith(("300", "301")):
        return "chinext"
    if c.startswith(("600", "601", "603", "605", "000", "001", "002", "003")):
        return "main"
    if ex == "BJ" or c.startswith(("43", "83", "87", "88", "920")):
        return "bse"
    return "other"


def _parse_iso_date(value: str, field_name: str) -> str:
    cleaned = (value or "").strip()
    if len(cleaned) != 10:
        raise ValidationError(f"{field_name} 日期格式无效（需 YYYY-MM-DD）：{value}")
    try:
        dt.date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationError(f"{field_name} 日期格式无效（需 YYYY-MM-DD）：{value}") from exc
    return cleaned


def _align_prior_index(trading_dates: list[str], target: str) -> int:
    """找到 <= target 的最后一个交易日下标；若不存在则返回 -1。"""
    return bisect_right(trading_dates, target) - 1


def build_presets(trading_dates: list[str]) -> list[dict[str, str]]:
    """基于本地已有交易日序列生成常用区间快捷预设。"""
    if len(trading_dates) < 2:
        return []
    last_idx = len(trading_dates) - 1
    end_date = trading_dates[last_idx]
    presets: list[dict[str, str]] = []
    for key, label, offset in (("5d", "近5日", 5), ("20d", "近20日", 20), ("60d", "近60日", 60)):
        start_idx = max(0, last_idx - offset)
        if start_idx < last_idx:
            presets.append({
                "key": key,
                "label": label,
                "start": trading_dates[start_idx],
                "end": end_date,
            })

    year_prefix = f"{end_date[:4]}-01-01"
    prior_idx = _align_prior_index(trading_dates, f"{int(end_date[:4]) - 1}-12-31")
    if prior_idx >= 0 and prior_idx < last_idx:
        presets.append({
            "key": "ytd",
            "label": "今年以来",
            "start": trading_dates[prior_idx],
            "end": end_date,
        })
    else:
        first_in_year = bisect_right(trading_dates, year_prefix)
        # 如果正好存在 01-01 之后的第一个交易日且早于 end_date
        for idx, d in enumerate(trading_dates):
            if d >= year_prefix and idx < last_idx:
                presets.append({
                    "key": "ytd",
                    "label": "今年以来",
                    "start": d,
                    "end": end_date,
                })
                break
        else:
            if first_in_year < last_idx:
                presets.append({
                    "key": "ytd",
                    "label": "今年以来",
                    "start": trading_dates[first_in_year],
                    "end": end_date,
                })
    return presets


def resolve_date_window(
    trading_dates: list[str],
    start: str | None = None,
    end: str | None = None,
    *,
    lookback_days: int = LOOKBACK_TRADING_DAYS,
) -> dict[str, Any]:
    """解析并校验起止日期，向前对齐交易日，并给出双端点回溯候选日序列。"""
    if not trading_dates:
        raise ValidationError("本地暂无可用股票交易日")
    min_date = trading_dates[0]
    max_date = trading_dates[-1]

    if end is not None and str(end).strip():
        end_req = _parse_iso_date(str(end), "结束日期")
    else:
        end_req = max_date

    if end_req < min_date:
        raise ValidationError(f"结束日期 {end_req} 早于本地行情起始日 {min_date}")

    end_idx = _align_prior_index(trading_dates, end_req)
    if end_idx < 1:
        raise ValidationError("结束日期前可用交易日不足，无法构成对比区间")

    if start is not None and str(start).strip():
        start_req = _parse_iso_date(str(start), "开始日期")
    else:
        default_start_idx = max(0, end_idx - 20)
        start_req = trading_dates[default_start_idx]

    if start_req > end_req:
        raise ValidationError(f"开始日期 {start_req} 不能晚于结束日期 {end_req}")
    if start_req < min_date:
        raise ValidationError(f"开始日期 {start_req} 早于本地行情起始日 {min_date}")

    start_idx = _align_prior_index(trading_dates, start_req)
    if start_idx < 0:
        raise ValidationError(f"开始日期 {start_req} 早于本地行情起始日 {min_date}")

    effective_from = trading_dates[start_idx]
    effective_to = trading_dates[end_idx]
    if effective_from >= effective_to:
        raise ValidationError(
            f"对齐交易日后开始日 {effective_from} 必须早于结束日 {effective_to}"
        )

    from_lo = max(0, start_idx - lookback_days + 1)
    to_lo = max(0, end_idx - lookback_days + 1)
    from_candidates = list(reversed(trading_dates[from_lo : start_idx + 1]))
    to_candidates = list(reversed(trading_dates[to_lo : end_idx + 1]))

    return {
        "requested_start": start_req,
        "requested_end": end_req,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "min_date": min_date,
        "max_date": max_date,
        "from_candidates": from_candidates,
        "to_candidates": to_candidates,
    }


def _assign_bucket_index(return_pct: float) -> int:
    if return_pct < -20.0:
        return 0
    if return_pct < -10.0:
        return 1
    if return_pct < -5.0:
        return 2
    if return_pct < -2.0:
        return 3
    if return_pct < 0.0:
        return 4
    if return_pct == 0.0:
        return 5
    if return_pct <= 2.0:
        return 6
    if return_pct <= 5.0:
        return 7
    if return_pct <= 10.0:
        return 8
    if return_pct <= 20.0:
        return 9
    return 10


def compute_market_compare(
    instruments: list[dict[str, Any]],
    start_bars: dict[int, dict[str, Any]],
    end_bars: dict[int, dict[str, Any]],
    *,
    effective_from: str,
    effective_to: str,
    requested_start: str | None = None,
    requested_end: str | None = None,
    min_date: str | None = None,
    max_date: str | None = None,
    trading_dates: list[str] | None = None,
    stock_caps: dict[int, dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    """计算双时点全市场股票涨跌幅、分布桶、缺失与回溯统计。"""
    items: list[dict[str, Any]] = []
    returns_raw: list[float] = []
    bucket_counts = [0] * len(BUCKET_DEFS)

    total_active = len(instruments)
    newly_listed_count = 0
    missing_bar_count = 0
    fallback_count = 0
    up_count = 0
    flat_count = 0
    down_count = 0
    has_sector_count = 0
    has_cap_count = 0
    cap_map = stock_caps or {}

    for inst in instruments:
        iid = int(inst["id"])
        code = str(inst.get("code") or "")
        name = str(inst.get("name") or code)
        is_st = bool(inst.get("is_st")) or _name_is_st(name)
        board = infer_board(code, inst.get("exchange"), inst.get("market"))
        board_label = BOARD_LABELS.get(board, "其他")
        raw_sector = str(inst.get("sector") or "").strip()
        sector = raw_sector if raw_sector else "未分类"

        listing_raw = str(inst.get("listing_date") or "").strip()[:10]
        if len(listing_raw) == 10 and listing_raw > effective_from:
            newly_listed_count += 1
            continue

        sb = start_bars.get(iid)
        eb = end_bars.get(iid)
        if not sb or not eb:
            missing_bar_count += 1
            continue

        s_close = sb.get("close")
        e_close = eb.get("close")
        s_vol = sb.get("volume")
        e_vol = eb.get("volume")
        if (
            s_close is None
            or e_close is None
            or float(s_close) <= 0.0
            or float(e_close) <= 0.0
            or (s_vol is not None and float(s_vol) <= 0.0)
            or (e_vol is not None and float(e_vol) <= 0.0)
            or str(eb.get("date") or "") <= str(sb.get("date") or "")
        ):
            missing_bar_count += 1
            continue

        raw_pct = (float(e_close) / float(s_close) - 1.0) * 100.0
        if not math.isfinite(raw_pct):
            missing_bar_count += 1
            continue

        return_pct = round(raw_pct, 2)
        is_fallback = (str(sb["date"]) != effective_from) or (str(eb["date"]) != effective_to)
        if is_fallback:
            fallback_count += 1
        if raw_sector:
            has_sector_count += 1

        if return_pct > 0.0:
            up_count += 1
        elif return_pct < 0.0:
            down_count += 1
        else:
            flat_count += 1

        returns_raw.append(return_pct)
        bucket_counts[_assign_bucket_index(return_pct)] += 1

        raw_amount = eb.get("amount")
        end_amount = float(raw_amount) if raw_amount is not None and float(raw_amount) > 0.0 else 0.0

        cap = cap_map.get(iid) or {}
        shares_val = cap.get("total_shares")
        mv_val = cap.get("total_mv")
        if shares_val is not None and float(shares_val) > 0.0:
            end_market_cap = float(shares_val) * float(e_close)
            start_market_cap = float(shares_val) * float(s_close)
        elif mv_val is not None and float(mv_val) > 0.0:
            end_market_cap = float(mv_val)
            start_market_cap = (
                end_market_cap / (1.0 + raw_pct / 100.0) if raw_pct > -100.0 else 0.0
            )
        else:
            end_market_cap = 0.0
            start_market_cap = 0.0
        if end_market_cap > 0.0:
            has_cap_count += 1

        items.append({
            "code": code,
            "name": name,
            "board": board,
            "board_label": board_label,
            "sector": sector,
            "is_st": is_st,
            "start_date": str(sb["date"]),
            "end_date": str(eb["date"]),
            "start_close": round(float(s_close), 4),
            "end_close": round(float(e_close), 4),
            "return_pct": return_pct,
            "end_amount": round(end_amount, 2),
            "start_market_cap": round(start_market_cap, 2),
            "end_market_cap": round(end_market_cap, 2),
            "is_fallback": is_fallback,
        })

    matched_count = len(items)
    sector_coverage_pct = (
        round((has_sector_count / matched_count) * 100.0, 2) if matched_count else 0.0
    )
    cap_coverage_pct = (
        round((has_cap_count / matched_count) * 100.0, 2) if matched_count else 0.0
    )
    area_metric = "market_cap" if has_cap_count > 0 else "amount"
    default_group_by = "sector" if sector_coverage_pct >= 50.0 else "board"

    median_ret = round(statistics.median(returns_raw), 2) if returns_raw else None
    mean_ret = round(statistics.mean(returns_raw), 2) if returns_raw else None

    buckets = [
        {**bdef, "count": bucket_counts[idx]}
        for idx, bdef in enumerate(BUCKET_DEFS)
    ]

    note_list = list(warnings or [])
    if requested_start and requested_start != effective_from:
        note_list.append(f"开始日 {requested_start} 非交易日，已向前对齐至 {effective_from}")
    if requested_end and requested_end != effective_to:
        note_list.append(f"结束日 {requested_end} 非交易日，已向前对齐至 {effective_to}")
    if matched_count > 0 and sector_coverage_pct < 50.0:
        note_list.append(
            f"行业元数据覆盖率 {sector_coverage_pct:.1f}%（低于 50%），默认按板块分组展示"
        )

    return {
        "has_data": True,
        "adjust": "qfq",
        "requested_start": requested_start or effective_from,
        "requested_end": requested_end or effective_to,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "min_date": min_date or effective_from,
        "max_date": max_date or effective_to,
        "default_group_by": default_group_by,
        "sector_coverage_pct": sector_coverage_pct,
        "cap_coverage_pct": cap_coverage_pct,
        "area_metric": area_metric,
        "cap_syncing": False,
        "presets": build_presets(trading_dates or []),
        "summary": {
            "total_active": total_active,
            "matched_count": matched_count,
            "newly_listed_count": newly_listed_count,
            "missing_bar_count": missing_bar_count,
            "fallback_count": fallback_count,
            "up_count": up_count,
            "flat_count": flat_count,
            "down_count": down_count,
            "median_return_pct": median_ret,
            "mean_return_pct": mean_ret,
        },
        "buckets": buckets,
        "warnings": note_list,
        "items": items,
    }


def slice_group_drilldown(
    items: list[dict[str, Any]],
    *,
    group_by: str = "board",
    exclude_st: bool = False,
    board_filter: str | None = None,
) -> list[dict[str, Any]]:
    """按行业或板块聚合并按 30% / 70%-「其他」规则切分下钻展示数据。"""
    filtered = [
        it
        for it in items
        if (not exclude_st or not it.get("is_st"))
        and (not board_filter or board_filter == "all" or it.get("board") == board_filter)
    ]

    use_mcap = any(float(it.get("end_market_cap") or 0.0) > 0.0 for it in filtered)

    def _weight(x: dict[str, Any]) -> float:
        val = float((x.get("end_market_cap") if use_mcap else x.get("end_amount")) or 0.0)
        return val if val > 0.0 else 0.0

    def _ret_weight(x: dict[str, Any]) -> float:
        if not use_mcap:
            val = float(x.get("end_amount") or 0.0)
            return val if val > 0.0 else 0.0
        sm = float(x.get("start_market_cap") or 0.0)
        if sm > 0.0:
            return sm
        em = float(x.get("end_market_cap") or 0.0)
        rp = float(x.get("return_pct") or 0.0)
        if em > 0.0 and rp > -100.0:
            return em / (1.0 + rp / 100.0)
        return 0.0

    grouped: dict[str, dict[str, Any]] = {}
    for it in filtered:
        if group_by == "sector":
            key = str(it.get("sector") or "未分类")
            label = key
        else:
            key = str(it.get("board") or "other")
            label = str(it.get("board_label") or BOARD_LABELS.get(key, "其他"))
        bucket = grouped.setdefault(key, {"key": key, "label": label, "items": []})
        bucket["items"].append(it)

    groups_out: list[dict[str, Any]] = []
    for key, g in grouped.items():
        g_items = sorted(
            g["items"],
            key=lambda x: (-_weight(x), -float(x.get("end_amount") or 0.0), str(x.get("code") or "")),
        )
        n = len(g_items)
        if n <= 2:
            top_count = n
        else:
            candidate = min(MAX_DRILLDOWN_VISIBLE, max(1, math.ceil(n * 0.30)))
            top_count = n if (n - candidate) <= 1 else candidate

        visible_items = g_items[:top_count]
        other_items = g_items[top_count:]

        total_amount = sum(max(0.0, float(x.get("end_amount") or 0.0)) for x in g_items)
        total_market_cap = sum(max(0.0, float(x.get("end_market_cap") or 0.0)) for x in g_items)
        total_ret_w = sum(_ret_weight(x) for x in g_items)
        if total_ret_w > 0.0:
            avg_return_pct = round(
                sum(float(x["return_pct"]) * _ret_weight(x) for x in g_items) / total_ret_w,
                2,
            )
        else:
            avg_return_pct = round(
                sum(float(x["return_pct"]) for x in g_items) / n,
                2,
            )

        other_node: dict[str, Any] | None = None
        if other_items:
            other_amt = sum(max(0.0, float(x.get("end_amount") or 0.0)) for x in other_items)
            other_mcap = sum(max(0.0, float(x.get("end_market_cap") or 0.0)) for x in other_items)
            other_ret_w = sum(_ret_weight(x) for x in other_items)
            if other_ret_w > 0.0:
                other_ret = round(
                    sum(float(x["return_pct"]) * _ret_weight(x) for x in other_items) / other_ret_w,
                    2,
                )
            else:
                other_ret = round(
                    sum(float(x["return_pct"]) for x in other_items) / len(other_items),
                    2,
                )
            other_node = {
                "label": f"其他（{len(other_items)} 只）",
                "count": len(other_items),
                "total_amount": round(other_amt, 2),
                "total_market_cap": round(other_mcap, 2),
                "return_pct": other_ret,
                "items": other_items,
            }

        groups_out.append({
            "key": key,
            "label": g["label"],
            "count": n,
            "area_metric": "market_cap" if use_mcap else "amount",
            "total_amount": round(total_amount, 2),
            "total_market_cap": round(total_market_cap, 2),
            "avg_return_pct": avg_return_pct,
            "visible_items": visible_items,
            "other_node": other_node,
        })

    groups_out.sort(
        key=lambda x: (
            -float(x["total_market_cap"] if use_mcap else x["total_amount"]),
            -int(x["count"]),
            x["key"],
        )
    )
    return groups_out
