"""A 股 / ETF / 可转债交易规则解析（涨跌停、印花税、过户费、手数、T+N）。

独立子模块：不读取行情缓存，不 import ``core`` / ``services`` / ``sources`` / ``web``。
"""
from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from . import data, engine, grid
from .params import BacktestError, _common_params, _mapping

# 交易规则解析只校验「交易所前缀 + 6 位数字」，不要求行情缓存覆盖该标的。
# ``/backtest5m/trade-rules`` 与冒烟脚本用它验证板块推导，不需要 5 分钟数据。
_TRADE_RULE_CODE_RE = re.compile(
    r"^(?:(?P<prefix1>sh|sz|bj)[.\-]?)?(?P<digits>\d{6})(?:[.\-]?(?P<prefix2>sh|sz|bj))?$"
)


def _stock_board(digits: str) -> str:
    """按 6 位数字代码推断股票板块；无法识别时返回 ``main``。

    这里只用于「可观测性」与冒烟断言，涨跌停阈值仍由
    :func:`_instrument_trade_rules` 决定。未知代码（如 ``999999``）显式降级为
    主板 ``main``（``board_detected=False``），不会静默返回 ``None`` 或关闭规则。
    """
    if digits.startswith("30"):
        return "chinext"
    if digits.startswith("68"):
        return "star"
    if digits.startswith(("4", "8", "92")):
        return "bse"
    return "main"


def _board_detected(digits: str) -> bool:
    """代码前缀是否属于已知 A 股板块；用于暴露未知代码的降级行为。"""
    if not digits:
        return False
    return digits.startswith(
        (
            "60", "00",  # 沪深主板
            "30",        # 创业板
            "68",        # 科创板
            "4", "8", "92",  # 北交所
            "51", "52", "56", "58", "15", "16",  # ETF
            "11", "12",  # 可转债
        )
    )


def _instrument_trade_rules(code: str) -> dict[str, Any]:
    """按标的代码推断真实 A 股交易规则（印花税、每边过户费、最小变动价位、手数、T+0/T+1）。"""
    raw = str(code or "").strip().lower()
    if "." in raw:
        _exch, digits = raw.split(".", 1)
    else:
        digits = raw
    digits = "".join(ch for ch in digits if ch.isdigit())
    if digits.startswith(("51", "52", "56", "58", "15", "16")):
        return {
            "asset": "etf",
            "board": "star_etf" if digits.startswith("588") else "etf",
            "board_detected": _board_detected(digits),
            "stamp_tax_rate": 0.0,
            "transfer_fee_pct": 0.0,
            "tick_size": 0.001,
            "lot_size": 100,
            "t_plus": 1,
            "default_limit_pct": 19.9 if digits.startswith("588") else 9.9,
        }
    if digits.startswith(("11", "12")):
        return {
            "asset": "cb",
            "board": "convertible_bond",
            "board_detected": _board_detected(digits),
            "stamp_tax_rate": 0.0,
            "transfer_fee_pct": 0.0,
            "tick_size": 0.001,
            "lot_size": 10,
            "t_plus": 0,
            "default_limit_pct": 19.9,
        }
    default_limit = (
        29.9
        if digits.startswith(("4", "8", "92"))
        else (19.9 if digits.startswith(("30", "68")) else 9.9)
    )
    return {
        "asset": "stock",
        "board": _stock_board(digits),
        "board_detected": _board_detected(digits),
        "stamp_tax_rate": engine.STAMP_TAX,
        "transfer_fee_pct": 0.001,
        "tick_size": 0.01,
        "lot_size": 100,
        "t_plus": 1,
        "default_limit_pct": default_limit,
    }


def _effective_trade_rules(code: str, config: Mapping[str, Any]) -> dict[str, Any]:
    """合并标的默认规则与用户显式覆盖，并解析最终涨跌停阈值。"""
    rules = _instrument_trade_rules(code)
    if config.get("stamp_tax_pct") is not None:
        rules["stamp_tax_rate"] = float(config["stamp_tax_pct"]) / 100.0
    if config.get("transfer_fee_pct") is not None:
        rules["transfer_fee_pct"] = float(config["transfer_fee_pct"])
    configured_limit = config.get("price_limit_pct")
    # 未指定（None）时按标的板块自动推导；显式 0 仍表示关闭，不能被默认值覆盖。
    rules["price_limit_pct"] = float(
        rules["default_limit_pct"] if configured_limit is None else configured_limit
    )
    return rules


def _apply_resolved_trade_rules(
    config: dict[str, Any], trade_rules: Mapping[str, Any]
) -> None:
    """把按标的解析后的涨跌停阈值写回配置，供回测与响应复用。"""
    config["price_limit_pct"] = float(trade_rules["price_limit_pct"])


def _reanchor_grid_params(
    config: Mapping[str, Any],
    trade_rules: Mapping[str, Any],
    *,
    k: float,
) -> dict[str, Any]:
    """构造滚动再锚定时复用原 k / 费率 / 手数 / 区间算法的建网参数。"""
    return {
        "k": float(k),
        "fee_pct": float(config["fee"]),
        "min_fee": float(config["min_fee"]),
        "slippage_pct": float(config["slippage_pct"]),
        "stamp_tax_rate": float(trade_rules["stamp_tax_rate"]),
        "transfer_fee_pct": float(trade_rules["transfer_fee_pct"]),
        "tick_size": float(trade_rules["tick_size"]),
        "lot_size": int(trade_rules["lot_size"]),
        "single_lot": bool(config.get("single_lot", False)),
        "auto_capital": False,
        "band_mode": str(config.get("band_mode", "60d_hl")),
        "max_gap_pct": float(config.get("max_gap_pct", grid.MAIN_GAP_CAP * 100.0)),
    }


def _reanchor_engine_kwargs(
    config: Mapping[str, Any],
    trade_rules: Mapping[str, Any],
    daily: list[dict],
    *,
    k: float,
) -> dict[str, Any]:
    """静态模式零参数；``breakout`` 才把日线与建网参数传给引擎。"""
    if str(config.get("reanchor_mode") or "none") != "breakout":
        return {}
    return {
        "reanchor_mode": "breakout",
        "reanchor_days": int(config["reanchor_days"]),
        "reanchor_cooldown_days": int(config["reanchor_cooldown_days"]),
        "daily_bars": daily,
        "grid_builder_params": _reanchor_grid_params(config, trade_rules, k=k),
    }


def _resolved_trade_rules_payload(
    code: str,
    trade_rules: Mapping[str, Any],
    configured_limit: float | None,
) -> dict[str, Any]:
    """构造可在 API / 冒烟中观测的「解析后交易规则」快照。

    ``configured_limit`` 是用户原始输入（``None`` 表示未指定）。它必须与
    :func:`_apply_resolved_trade_rules` 之前的配置一致，否则无法区分「显式
    传了与板块默认相同的值」和「自动推导」。
    """
    return {
        "code": str(code),
        "asset": str(trade_rules["asset"]),
        "board": str(trade_rules["board"]),
        "board_detected": bool(trade_rules["board_detected"]),
        "price_limit_pct": float(trade_rules["price_limit_pct"]),
        "price_limit_source": (
            "board_default" if configured_limit is None else "explicit"
        ),
        "stamp_tax_pct": round(float(trade_rules["stamp_tax_rate"]) * 100.0, 6),
        "transfer_fee_pct": float(trade_rules["transfer_fee_pct"]),
        "tick_size": float(trade_rules["tick_size"]),
        "lot_size": int(trade_rules["lot_size"]),
        "t_plus": int(trade_rules["t_plus"]),
    }


def _canonical_trade_rule_code(code: str) -> str:
    """把 ``600000`` / ``sh600000`` / ``bj.830799`` 归一为可展示的代码。

    与 :func:`finhub.backtest5m.data.normalize_code` 不同，这里允许 ``bj``，
    因为交易规则推导不读取 5 分钟缓存，北交所也应可在冒烟中验证。
    """
    text = str(code or "").strip().lower()
    match = _TRADE_RULE_CODE_RE.match(text)
    if not match:
        raise BacktestError(
            f"证券代码格式错误：{code!r}；支持 600000 / sh600000 / sh.600000 / "
            "600000.SH / bj.830799"
        )
    digits = match.group("digits")
    prefix = match.group("prefix1") or match.group("prefix2")
    if prefix is None:
        prefix = data.infer_bare_prefix(digits)
    return f"{prefix}.{digits}"


def resolve_trade_rules(
    code: str, params: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """解析涨跌停/印花税/过户费等交易规则，不读取行情缓存。

    这是 ``/backtest5m/trade-rules`` 与部署冒烟的公共入口：即使本地没有该
    标的的 5 分钟数据，也能验证「按板块自动推导」口径。``params`` 只读取
    ``price_limit_pct`` / ``stamp_tax_pct`` / ``transfer_fee_pct``；其它字段
    被忽略，避免把完整回测参数误当交易规则配置。
    """
    config = _common_params(_mapping(params))
    canonical = _canonical_trade_rule_code(code)
    trade_rules = _effective_trade_rules(canonical, config)
    return _resolved_trade_rules_payload(
        canonical, trade_rules, config.get("price_limit_pct")
    )
