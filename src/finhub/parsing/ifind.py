"""iFinD quantapi 响应解析。

契约要点（来自可用示例与官方错误码）：
- ``POST /get_access_token``：Header ``refresh_token`` → ``{errorcode, data:{access_token}}``；
- ``POST /cmd_history_quotation``：``{codes, indicators, startdate, enddate, functionpara:{CPS}}``，
  返回 ``{errorcode, errmsg, tables:[{thscode, time:[...], table:{open:[...], ...}}]}``；
- ``errorcode`` 为负数的 token 失效码（-1300/-1301/-1003/-1005/-4100）需要刷新 token。
"""
from __future__ import annotations

from typing import Any

from ..errors import SourceError
from ..sources.base import Bar, Quote

TOKEN_ERROR_CODES = frozenset({-1300, -1301, -1003, -1005, -4100})


class IFindTokenError(Exception):
    """内部信号：access_token 失效，由适配器刷新后重试，不直接暴露给上层。"""


def _code_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def is_token_error(code: Any) -> bool:
    return _code_int(code) in TOKEN_ERROR_CODES


def check_error(payload: Any) -> dict:
    """校验 ``errorcode``；成功返回 payload，失败抛领域异常。"""
    if not isinstance(payload, dict):
        raise SourceError("iFinD 响应不是 JSON 对象")
    code = _code_int(payload.get("errorcode"))
    if code is None:
        raise SourceError("iFinD 响应缺少 errorcode")
    if code == 0:
        return payload
    message = str(payload.get("errmsg") or payload.get("errmsg_zh") or "").strip()
    if code in TOKEN_ERROR_CODES:
        raise IFindTokenError(f"iFinD access_token 失效（errorcode={code}）")
    raise SourceError(f"iFinD 接口错误 errorcode={code}：{message}", detail=f"errorcode={code}")


def _num(value: Any, default: float = 0.0) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _opt_num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _at(values: Any, index: int) -> Any:
    if isinstance(values, (list, tuple)) and 0 <= index < len(values):
        return values[index]
    return None


def parse_history(payload: Any, *, source: str = "ifind:eod") -> list[Bar]:
    """解析 ``cmd_history_quotation`` 第一张表为 Bar 列表（按日期升序）。"""
    data = check_error(payload)
    tables = data.get("tables")
    if not isinstance(tables, list) or not tables:
        return []
    table_node = tables[0] if isinstance(tables[0], dict) else {}
    times = table_node.get("time")
    columns = table_node.get("table")
    times = times if isinstance(times, list) else []
    columns = columns if isinstance(columns, dict) else {}
    opens = columns.get("open") or []
    highs = columns.get("high") or []
    lows = columns.get("low") or []
    closes = columns.get("close") or []
    volumes = columns.get("volume") or []
    amounts = columns.get("amount") or []

    bars: list[Bar] = []
    for index, raw_date in enumerate(times):
        date = str(raw_date or "")[:10]
        close = _opt_num(_at(closes, index))
        open_ = _opt_num(_at(opens, index))
        if not date or close is None or open_ is None:
            # 停牌或上游空值：跳过该行，不补零。
            continue
        bars.append(
            Bar(
                date=date,
                open=open_,
                high=_num(_at(highs, index), open_),
                low=_num(_at(lows, index), open_),
                close=close,
                volume=_num(_at(volumes, index)),
                amount=_num(_at(amounts, index)),
                source=source,
            )
        )
    bars.sort(key=lambda bar: bar.date)
    return bars


def parse_basic(payload: Any) -> dict[str, dict[str, Any]]:
    """解析 ``basic_data_service``：``{thscode: {indicator: value}}``。"""
    data = check_error(payload)
    result: dict[str, dict[str, Any]] = {}
    tables = data.get("tables")
    for table_node in tables if isinstance(tables, list) else []:
        if not isinstance(table_node, dict):
            continue
        thscode = str(table_node.get("thscode") or "").strip()
        if not thscode:
            continue
        values = table_node.get("table") if isinstance(table_node.get("table"), dict) else {}
        row: dict[str, Any] = {}
        for indicator, raw in values.items():
            if isinstance(raw, (list, tuple)):
                row[indicator] = raw[0] if raw else None
            else:
                row[indicator] = raw
        result[thscode] = row
    return result


def synthesize_quote(
    bars: list[Bar],
    *,
    code: str,
    name: str = "",
    source: str = "ifind:eod",
) -> Quote | None:
    """用最近两根日 K 合成快照；``source`` 明确标注 ``ifind:eod``，不冒充实时。"""
    if not bars:
        return None
    last = bars[-1]
    previous = bars[-2] if len(bars) >= 2 else None
    prev_close = previous.close if previous is not None else last.close
    change = last.close - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close else 0.0
    return Quote(
        code=code,
        name=name,
        price=last.close,
        prev_close=prev_close,
        open=last.open,
        high=last.high,
        low=last.low,
        change=change,
        change_pct=change_pct,
        volume=last.volume,
        amount=last.amount,
        ts=last.date,
        source=source,
    )
