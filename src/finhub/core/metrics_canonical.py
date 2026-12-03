"""跨模块指标唯一口径（canonical）。

同一指标在筛选页、网格分析页、CSV 导出中必须使用同一数据源、同一公式、同一单位。
本模块是这些定义的唯一实现；``indicators_vol`` / ``indicators_stats`` 的消费方
（``services.screening``、``services.analysis``）都调用这里，避免两套口径再次漂移。

单位约定
--------
- 所有 ``*_pct`` 函数/字段返回**百分数**：``2.2`` 表示 2.2%。
- ``annualized_vol`` 返回**小数比例**（0.22 表示 22%），供 DB 存储/阈值比较使用；
  API 层再用 :func:`fraction_to_pct` 转成百分数。
- ``wilder_atr`` 返回价格单位（元），不是百分比。

公式
----
- 年化波动率 ``vol_ann_pct =
  std(log(close_t / close_{t-1}) for 最近 250 个交易日, ddof=1) * sqrt(242) * 100``
- ATR(14)% ``= Wilder ATR(14) / 最新收盘价 * 100``（TR 含跳空缺口）
- 涨跌幅 ``change_pct = (close / prev_close - 1) * 100``

数据源（由 service 层写入 ``metric_sources``）
-----------------------------------------------
- 筛选（screener）：``bar_daily:qfq:750``（可转债为 ``bar_daily:none:750``），
  ``as_of`` 为该标的最后一根日 K 的日期。
- 网格分析：指标/回测输入 ``bar_daily:qfq:250``，价格/涨跌幅为实时快照
  ``tencent:realtime``（实时价与收盘价是不同指标，用字段名 + source 区分）。
"""
from __future__ import annotations

import math
from typing import Sequence

# 年化波动率：最近 250 个交易日的对数收益，一年按 242 个交易日年化。
# 注意：grid 的 ``sigma_annual_pct`` 为历史遗留的“网格间距用（简单收益，243 天）”，
# 只用于计算格距，不是本模块的 canonical 年化波动率。
VOL_WINDOW = 250
TRADING_DAYS_PER_YEAR = 242
# Wilder ATR 周期（“ATR(14)%”中的 14）。
ATR_PERIOD = 14
# 样本下限：与筛选指标保持一致（少于这些样本返回 None，不硬凑年化值）。
MIN_CLOSES = 30
MIN_RETURNS = 20

__all__ = [
    "ATR_PERIOD",
    "MIN_CLOSES",
    "MIN_RETURNS",
    "TRADING_DAYS_PER_YEAR",
    "VOL_WINDOW",
    "annualized_vol",
    "atr_fraction",
    "atr_pct",
    "change_fraction",
    "change_pct",
    "fraction_to_pct",
    "log_returns",
    "vol_ann_pct",
    "wilder_atr",
]


def _finite_floats(values: Sequence[object]) -> list[float]:
    """忽略 None/不可转换/非有限值，返回 float 列表。"""
    out: list[float] = []
    for value in values:
        try:
            number = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            out.append(number)
    return out


def _positive_closes(closes: Sequence[object]) -> list[float]:
    return [value for value in _finite_floats(closes) if value > 0]


def log_returns(closes: Sequence[object], window: int = VOL_WINDOW) -> list[float]:
    """最近 ``window`` 个交易日的对数收益（需要 window+1 个收盘价）。"""
    values = _positive_closes(closes)[-(int(window) + 1):]
    return [math.log(values[i] / values[i - 1]) for i in range(1, len(values))]


def annualized_vol(
    closes: Sequence[object],
    window: int = VOL_WINDOW,
    trading_days: int = TRADING_DAYS_PER_YEAR,
) -> float | None:
    """canonical 年化波动率，返回小数比例（0.22 表示 22%）。

    对齐筛选原有口径：至少 30 个收盘价、20 个对数收益，样本标准差（ddof=1）
    乘 ``sqrt(242)``；不足下限返回 ``None``。
    """
    values = _positive_closes(closes)[-(int(window) + 1):]
    if len(values) < MIN_CLOSES:
        return None
    returns = [math.log(values[i] / values[i - 1]) for i in range(1, len(values))]
    if len(returns) < MIN_RETURNS:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((item - mean) ** 2 for item in returns) / (len(returns) - 1)
    return math.sqrt(variance) * math.sqrt(trading_days)


def vol_ann_pct(
    closes: Sequence[object],
    window: int = VOL_WINDOW,
    trading_days: int = TRADING_DAYS_PER_YEAR,
) -> float | None:
    """canonical 年化波动率，返回百分数（22.0 表示 22%）。"""
    value = annualized_vol(closes, window=window, trading_days=trading_days)
    return None if value is None else value * 100.0


def wilder_atr(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    period: int = ATR_PERIOD,
) -> float | None:
    """Wilder ATR（TR 含跳空缺口），返回价格单位。

    前 ``period`` 个真实波幅取简单平均作为种子，之后按
    ``ATR_t = (ATR_{t-1} * (n-1) + TR_t) / n`` 平滑；样本不足 period 时用全部样本。
    无有效样本返回 ``None``。
    """
    length = min(len(highs), len(lows), len(closes))
    if length <= 0:
        return None
    high = [float(highs[i]) for i in range(length)]  # type: ignore[arg-type]
    low = [float(lows[i]) for i in range(length)]  # type: ignore[arg-type]
    close = [float(closes[i]) for i in range(length)]  # type: ignore[arg-type]
    if length == 1:
        return high[0] - low[0]
    true_ranges: list[float] = []
    previous_close = close[0]
    for i in range(1, length):
        true_ranges.append(
            max(
                high[i] - low[i],
                abs(high[i] - previous_close),
                abs(low[i] - previous_close),
            )
        )
        previous_close = close[i]
    if not true_ranges:
        return None
    span = min(max(int(period), 1), len(true_ranges))
    atr = sum(true_ranges[:span]) / span
    for true_range in true_ranges[span:]:
        atr = (atr * (span - 1) + true_range) / span
    return atr


def atr_pct(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    period: int = ATR_PERIOD,
    *,
    atr: float | None = None,
) -> float | None:
    """ATR(period)% = Wilder ATR / 最新收盘价 * 100（百分数）。

    ``atr`` 可传入已算好的 ATR，避免同一批数据重复平滑。
    """
    atr_value = wilder_atr(highs, lows, closes, period) if atr is None else float(atr)
    if atr_value is None:
        return None
    last_close: float | None = None
    for raw in reversed(closes):
        try:
            candidate = float(raw)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        if math.isfinite(candidate):
            last_close = candidate
            break
    if last_close is None or last_close <= 0:
        return None
    return atr_value / last_close * 100.0


def atr_fraction(
    highs: Sequence[object],
    lows: Sequence[object],
    closes: Sequence[object],
    period: int = ATR_PERIOD,
) -> float | None:
    """ATR% 的小数比例形式（0.022 表示 2.2%），用于 DB 存储/阈值比较。"""
    value = atr_pct(highs, lows, closes, period)
    return None if value is None else value / 100.0


def change_fraction(closes: Sequence[object]) -> float | None:
    """涨跌幅的小数比例形式：``close / prev_close - 1``。"""
    values = _finite_floats(closes)
    if len(values) < 2:
        return None
    previous, last = values[-2], values[-1]
    if previous <= 0:
        return None
    return last / previous - 1.0


def change_pct(closes: Sequence[object]) -> float | None:
    """涨跌幅（百分数）：``(close / prev_close - 1) * 100``。"""
    value = change_fraction(closes)
    return None if value is None else value * 100.0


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
