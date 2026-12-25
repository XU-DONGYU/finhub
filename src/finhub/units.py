"""纯标准库单位换算工具（零内部依赖）。

供 ``db`` / ``core`` / ``api`` 等任意层级共享，避免 ``db -> core`` 反向依赖。
"""
from __future__ import annotations

import math

__all__ = ["fraction_to_pct"]


def fraction_to_pct(value: object, digits: int = 6) -> float | None:
    """把 DB 里的小数比例转成 API 的百分数（``0.022 -> 2.2``）。

    ``None``/非有限值原样返回 ``None``；结果按 ``digits`` 四舍五入，
    避免 ``0.29 * 100 = 28.999999999999996`` 这类浮点噪声透出到接口。
    """
    if value is None:
        return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return round(number * 100.0, int(digits))
