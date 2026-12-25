"""DB 共享常量与序列化/时间工具。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

JSON_FIELDS = {
    "extra", "fail_reasons", "reasons", "flags", "checks", "plan", "score_detail",
    "stats", "payload", "ind_dist", "meta", "coupon_json",
}

# DB（metric 表）里存的是小数比例；API 层统一输出百分数（2.2 表示 2.2%）。
# 规范见 finhub.core.metrics_canonical；排序仍在 SQL 里按原始比例做，顺序不受换算影响。
PERCENT_FIELDS = ("change_pct", "vol_ann", "atr_pct", "amp20", "ch_width", "slope_ann")


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def dumps(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def loads(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {k: row[k] for k in row.keys()}
