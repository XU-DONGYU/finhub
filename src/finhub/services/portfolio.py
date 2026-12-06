"""多标的低重叠 ETF 组合回测用例编排。

本层负责把 ``bar_daily(qfq)`` 与指数重叠物化结果接到纯计算内核
:mod:`finhub.core.portfolio`，不复制任何回测公式：

- 标的元数据来自 ``repos.track.etf_universe()``（``etf_profile.group_id`` 即指数归属）；
- 日线优先读本地 qfq；不足最小窗口时才按 ``prefer_live`` 回退行情源并写库；
- 重叠摘要来自 ``overlap_pair``，空库/权重未同步时降级为 ``overlap=None``，
  绝不阻断组合回测本身。
"""
from __future__ import annotations

import datetime as dt
import logging
import math
from itertools import combinations
from typing import Any

from ..core import portfolio as portfolio_core
from ..db.repositories import Repos
from ..errors import DataUnavailableError, NotFoundError, ValidationError
from ..parsing.symbols import normalize_code
from . import market
from .tracking import GROUP_NAMES, INDEX_NAMES, MATRIX_CODES

log = logging.getLogger(__name__)

PORTFOLIO_BARS = 300
REQUIRED_BARS = portfolio_core.MIN_CALIBRATION_DAYS + portfolio_core.DEFAULT_BACKTEST_DAYS
HIGH_SIGMA_MIN = 0.60
HIGH_JACCARD = 0.60
DEFAULTS = {
    "capital": 100_000.0,
    "fee_pct": 0.025,
    "min_fee": 0.0,
    "stop_loss_pct": 5.0,
    "init_position": 0.0,
    "backtest_days": portfolio_core.DEFAULT_BACKTEST_DAYS,
    "history_days": PORTFOLIO_BARS,
}
TZ8 = dt.timezone(dt.timedelta(hours=8))


def _index_name(code: str | None) -> str | None:
    if not code:
        return None
    return INDEX_NAMES.get(str(code), str(code))


def etf_options(repos: Repos) -> dict[str, Any]:
    """返回可参与组合回测的追踪池 ETF 及指数归属。

    只返回已配置 ``etf_profile.group_id`` 的追踪标的；无归属 ETF 不进入组合候选，
    但仍可通过其它页面单独分析。空库返回 200 空列表，不抛错。
    """
    universe = repos.track.etf_universe()
    items: list[dict[str, Any]] = []
    for row in universe:
        group_id = str(row.get("group_id") or "").strip()
        if not group_id:
            continue
        code = str(row.get("code") or "")
        if not code:
            continue
        instrument_id = row.get("id")
        latest = repos.bar.latest_date(int(instrument_id), adjust="qfq") if instrument_id else None
        items.append({
            "code": code,
            "name": row.get("name") or code,
            "manager": row.get("manager"),
            "exchange": row.get("exchange"),
            "group_id": group_id,
            "group_name": GROUP_NAMES.get(group_id, INDEX_NAMES.get(group_id, group_id)),
            "index_name": GROUP_NAMES.get(group_id, INDEX_NAMES.get(group_id, group_id)),
            "in_matrix": group_id in MATRIX_CODES,
            "bar_end": latest,
            "data_end": latest,
            "has_bars": bool(latest),
        })
    items.sort(key=lambda item: (not item["has_bars"], item["code"]))
    dates = repos.track.overlap_dates()
    indices: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        group_id = item.get("group_id")
        if group_id and group_id not in seen:
            seen.add(group_id)
            indices.append({
                "code": group_id,
                "name": GROUP_NAMES.get(group_id, INDEX_NAMES.get(group_id, group_id)),
            })
    return {
        "has_data": bool(items),
        "total": len(items),
        "count": len(items),
        "items": items,
        "etfs": items,
        "indices": indices,
        "overlap_ready": bool(dates),
        "weight_date": dates[0] if dates else None,
        "defaults": dict(DEFAULTS),
        "limits": {
            "min_legs": portfolio_core.MIN_LEGS,
            "max_legs": portfolio_core.MAX_LEGS,
        },
        "min_history": portfolio_core.MIN_CALIBRATION_DAYS,
        "min_backtest_days": portfolio_core.MIN_BACKTEST_DAYS,
        "default_backtest_days": portfolio_core.DEFAULT_BACKTEST_DAYS,
    }


def _load_etf_bars(
    repos: Repos,
    code: str,
    instrument_id: int,
    *,
    days: int = PORTFOLIO_BARS,
    required: int = REQUIRED_BARS,
) -> tuple[list[dict], str]:
    rows = repos.bar.load(instrument_id, days, adjust="qfq")
    if len(rows) >= required:
        return rows, "bar_daily:qfq"
    try:
        live = market.fetch_bars(code, days, "etf", repos=repos, prefer_live=True)
    except Exception as exc:  # noqa: BLE001 - 上游失败时继续用本地已有数据判定
        log.warning("portfolio bars fallback failed %s: %s", code, type(exc).__name__)
        live = []
    fresh = repos.bar.load(instrument_id, days, adjust="qfq")
    if len(fresh) > len(rows):
        rows = fresh
    if len(rows) >= required:
        return rows, "bar_daily:qfq"
    if live and len(live) > len(rows):
        return list(live), "market:live"
    if rows:
        return rows, "bar_daily:qfq"
    raise DataUnavailableError(
        f"{code} 暂无前复权日线，至少需要 {REQUIRED_BARS} 根；"
        "请先运行 python -m finhub.cli sync screen 补全日线"
    )


def _pair_value(pair: dict[str, Any] | None, key: str) -> float | None:
    if not pair:
        return None
    value = pair.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _overlap_summary(
    repos: Repos,
    codes: list[str],
    meta: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """所选 ETF 对应指数间的重叠摘要；无物化结果时安全返回 ``None``。"""
    groups: list[str] = []
    for code in codes:
        group_id = str(meta[code].get("group_id") or "").strip()
        if group_id and group_id not in groups:
            groups.append(group_id)
    if not groups:
        return None
    try:
        dates = repos.track.overlap_dates()
    except Exception:  # noqa: BLE001 - 重叠物化缺失不能阻断组合回测
        log.warning("overlap_dates unavailable for portfolio", exc_info=True)
        return None
    if not dates:
        return None
    weight_date = dates[0]
    index_groups = [
        {"code": group, "name": GROUP_NAMES.get(group, INDEX_NAMES.get(group, group))}
        for group in groups
    ]
    if len(groups) == 1:
        name = index_groups[0]["name"]
        warning = (
            f"所选 ETF 均追踪同一指数（{name}），组合无法分散该指数风险；"
            "请选择不同宽基指数。"
        )
        return {
            "weight_date": weight_date,
            "index_groups": index_groups,
            "pairs": [],
            "warnings": [warning],
            "warning": warning,
            "high_overlap": True,
            "max_sigma_min": None,
            "avg_sigma_min": None,
            "avg_jaccard": None,
        }

    code_by_group: dict[str, str] = {}
    for code in codes:
        group = str(meta[code].get("group_id") or "").strip()
        code_by_group.setdefault(group, code)
    pairs: list[dict[str, Any]] = []
    for group_a, group_b in combinations(groups, 2):
        try:
            pair = repos.track.overlap_pair(weight_date, group_a, group_b)
        except Exception:  # noqa: BLE001
            log.warning("overlap_pair failed %s/%s", group_a, group_b, exc_info=True)
            pair = None
        if not pair:
            continue
        pairs.append({
            # 指数代码/名称：与既有 /overlap/pairs 契约一致。
            "a": group_a,
            "b": group_b,
            "a_name": GROUP_NAMES.get(group_a, INDEX_NAMES.get(group_a, group_a)),
            "b_name": GROUP_NAMES.get(group_b, INDEX_NAMES.get(group_b, group_b)),
            "status": pair.get("status"),
            "inter": pair.get("inter"),
            "sigma_min": _pair_value(pair, "sigma_min"),
            "jaccard": _pair_value(pair, "jaccard"),
            "cov_a_b": _pair_value(pair, "cov_a_b"),
            "cov_b_a": _pair_value(pair, "cov_b_a"),
            # 组合诊断额外附带对应 ETF 代码，便于前端把指数对映射回腿。
            "code_a": code_by_group.get(group_a),
            "code_b": code_by_group.get(group_b),
            "index_a": group_a,
            "index_b": group_b,
            "index_a_name": GROUP_NAMES.get(group_a, INDEX_NAMES.get(group_a, group_a)),
            "index_b_name": GROUP_NAMES.get(group_b, INDEX_NAMES.get(group_b, group_b)),
        })
    if not pairs:
        return None

    warnings: list[str] = []
    sigmas = [pair["sigma_min"] for pair in pairs if pair["sigma_min"] is not None]
    jaccards = [pair["jaccard"] for pair in pairs if pair["jaccard"] is not None]
    if sigmas and max(sigmas) >= HIGH_SIGMA_MIN:
        warnings.append(
            f"所选指数软重叠较高（Σmin 最高 {max(sigmas):.1%}），组合分散效果可能有限。"
        )
    if jaccards and max(jaccards) >= HIGH_JACCARD:
        warnings.append(
            f"所选指数成分相似度较高（Jaccard 最高 {max(jaccards):.2f}），请考虑低重叠宽基。"
        )
    warning = " ".join(warnings)
    return {
        "weight_date": weight_date,
        "index_groups": index_groups,
        "pairs": pairs,
        "warnings": warnings,
        "warning": warning,
        "high_overlap": bool(warnings),
        "max_sigma_min": max(sigmas) if sigmas else None,
        "avg_sigma_min": sum(sigmas) / len(sigmas) if sigmas else None,
        "avg_jaccard": sum(jaccards) / len(jaccards) if jaccards else None,
    }


def run_portfolio_backtest(
    repos: Repos,
    codes: list[str],
    *,
    weights: list[float] | None = None,
    capital: float = DEFAULTS["capital"],
    fee_pct: float = DEFAULTS["fee_pct"],
    min_fee: float = DEFAULTS["min_fee"],
    stop_loss_pct: float = DEFAULTS["stop_loss_pct"],
    init_position_pct: float = DEFAULTS["init_position"],
    init_position: float | None = None,
    backtest_days: int = DEFAULTS["backtest_days"],
    history_days: int = DEFAULTS["history_days"],
    spread_pct: float = portfolio_core.DEFAULT_SPREAD_PCT,
) -> dict[str, Any]:
    """读取 2~3 只追踪池 ETF 日线，运行组合回测并附加指数重叠诊断。"""
    if not isinstance(codes, list) or not portfolio_core.MIN_LEGS <= len(codes) <= portfolio_core.MAX_LEGS:
        raise ValidationError(
            f"组合回测需要 {portfolio_core.MIN_LEGS}~{portfolio_core.MAX_LEGS} 只不重复的 ETF"
        )
    normalized: list[str] = []
    for raw in codes:
        code, _exchange = normalize_code(str(raw), "etf")
        if code in normalized:
            raise ValidationError("ETF 代码不能重复")
        normalized.append(code)
    if len(normalized) != len(codes):
        raise ValidationError("ETF 代码不能重复")

    universe = {
        str(row.get("code")): row
        for row in repos.track.etf_universe()
        if str(row.get("group_id") or "").strip()
    }
    missing = [code for code in normalized if code not in universe]
    if missing:
        raise ValidationError(
            "以下 ETF 不在追踪池或尚未配置指数归属：" + "、".join(missing)
            + "；请先在 #/ops 同步 ETF 追踪数据"
        )

    if weights is None:
        normalized_weights = [1.0 / len(normalized)] * len(normalized)
    else:
        if len(weights) != len(normalized):
            raise ValidationError("资金权重数量必须与 ETF 数量一致")
        if any(float(value) <= 0 for value in weights):
            raise ValidationError("资金权重必须为正数")
        total = sum(float(value) for value in weights)
        if abs(total - 1.0) > 1e-6:
            raise ValidationError("资金权重之和必须为 1")
        normalized_weights = [float(value) for value in weights]

    required = int(backtest_days) + portfolio_core.MIN_CALIBRATION_DAYS
    load_days = max(int(history_days), required)
    series: dict[str, list[dict]] = {}
    bars_source: dict[str, str] = {}
    meta: dict[str, dict[str, Any]] = {}
    shortfalls: list[str] = []
    for code in normalized:
        row = universe[code]
        instrument_id = int(row["id"])
        bars, source = _load_etf_bars(
            repos, code, instrument_id, days=load_days, required=required
        )
        series[code] = bars
        bars_source[code] = source
        meta[code] = row
        if len(bars) < required:
            shortfalls.append(f"{code}（{len(bars)} 日）")
    if shortfalls:
        raise ValidationError(
            f"日线不足：组合回测需要每只 ETF 至少 {required} 个交易日，当前 "
            + "、".join(shortfalls) + "；请先同步日线缓存"
        )

    result = portfolio_core.run_portfolio_backtest(
        series,
        capital=capital,
        weights=normalized_weights,
        fee_pct=fee_pct,
        min_fee=min_fee,
        stop_loss_pct=stop_loss_pct,
        init_position_pct=(
            float(init_position) if init_position is not None else float(init_position_pct)
        ),
        stamp_tax_rate=0.0,
        transfer_fee_pct=0.0,
        spread_pct=spread_pct,
        backtest_days=int(backtest_days),
        min_calibration_days=portfolio_core.MIN_CALIBRATION_DAYS,
    )
    for leg in result["legs"]:
        row = meta[leg["code"]]
        leg["name"] = row.get("name") or leg["code"]
        leg["group_id"] = row.get("group_id")
        leg["index_name"] = GROUP_NAMES.get(
            str(row.get("group_id")), INDEX_NAMES.get(str(row.get("group_id")), row.get("group_id"))
        )
    result["codes"] = normalized
    result["names"] = {code: meta[code].get("name") or code for code in normalized}
    result["bars_source"] = bars_source
    result["metric_sources"] = [
        {"code": code, "bars": bars_source[code]} for code in normalized
    ]
    result["overlap"] = _overlap_summary(repos, normalized, meta)
    result["as_of"] = result["end_date"]
    result["generated_at"] = dt.datetime.now(TZ8).isoformat(timespec="seconds")
    result["disclaimer"] = "组合回测为历史研究，不构成投资建议；ETF 卖出按 0 印花税口径。"
    return result


__all__ = [
    "DEFAULTS",
    "HIGH_JACCARD",
    "HIGH_SIGMA_MIN",
    "PORTFOLIO_BARS",
    "REQUIRED_BARS",
    "etf_options",
    "run_portfolio_backtest",
]
