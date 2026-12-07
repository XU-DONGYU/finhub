"""把一次 5 分钟回测结果渲染成完全自包含的 HTML 绩效报告。

设计要点：

- 默认 ``engine="builtin"`` 路径只依赖标准库（``html`` / ``string`` /
  ``datetime`` / ``pathlib`` 等），用字符串模板输出内联 CSS 与内联 SVG，
  不引用任何 CDN、外部脚本、字体或图片，``<script src=`` 与 ``http://`` /
  ``https://`` 都不会出现在产物里；
- ``engine="auto"`` / ``"quantstats"`` 会尝试导入可选的 quantstats，导入失败
  或生成失败时回退到内置引擎并把原因写进返回值的 ``warnings``；
- 所有外部字符串（代码、名称、区间来源等）都经过 HTML 转义，所有数字经
  统一格式化，缺失 / 非有限值统一显示 ``-``，因此整份 HTML 不会出现
  ``NaN`` / ``Infinity`` 文本；
- 报告默认写到 ``data.cache_path().parent / "reports"``，文件名由代码 /
  起止日期安全 slug 组成；``out_dir`` 可以是绝对或相对路径，目录会自动
  创建，并做路径穿越防护（只允许落在 ``out_dir`` 内）。

本模块不 import ``finhub.api`` / ``finhub.services`` / ``finhub.core``。
"""
from __future__ import annotations

import hashlib
import html
import importlib
import math
import os
import re
import sqlite3
import string
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from . import data, metrics

__all__ = ["ReportError", "build_report"]

DEFAULT_MAX_TRADES = 200
SUPPORTED_ENGINES: tuple[str, ...] = ("auto", "builtin", "quantstats")
REPORT_DIR_NAME = "reports"
REPORT_FILE_PREFIX = "backtest5m"

_ADJUST_LABELS = {"1": "后复权", "2": "前复权", "3": "不复权"}
_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9.]")
_SAFE_DAY_RE = re.compile(r"[^0-9A-Za-z-]")
_MULTI_DOT_RE = re.compile(r"\.{2,}")
_MULTI_DASH_RE = re.compile(r"-{2,}")
_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 防御性清理：理论上所有数字都走格式化函数，这里再把残留的 NaN/Inf 文本替掉
_NONFINITE_TEXT_RE = re.compile(
    r"(?<![0-9A-Za-z])(?:nan|inf(?:inity)?)(?![0-9A-Za-z])",
    re.IGNORECASE,
)

_SVG_WIDTH = 960
_SVG_HEIGHT = 300
_PAD_LEFT = 84
_PAD_RIGHT = 22
_PAD_TOP = 18
_PAD_BOTTOM = 34


class ReportError(ValueError):
    """报告参数或输出路径不合法。"""


class _QuantstatsUnavailable(RuntimeError):
    """quantstats 不可用（未安装 / 依赖缺失 / 输出为空），可回退内置引擎。"""


def _is_quantstats_enabled() -> bool:
    raw = os.environ.get("FINHUB_QUANTSTATS_ENABLED")
    if raw is not None and raw.strip() != "":
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    if os.environ.get("APP_ENV", "").strip().lower() == "production":
        return False
    return True


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------

def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _first_value(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> Any:
    """按顺序返回第一个非空值。"""
    for key in keys:
        value = mapping.get(key)
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        return value
    return None


def _text(value: Any, default: str = "-") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _esc(value: Any, default: str = "-") -> str:
    """HTML 转义（含属性引号）；None 或空白显示 ``-``。"""
    return html.escape(_text(value, default), quote=True)


def _finite(value: Any) -> float | None:
    """把值转成有限 float；``None`` / 非数字 / NaN / Inf 返回 None。"""
    if value is None or isinstance(value, (str, bytes, bool)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value: Any) -> int | None:
    number = _finite(value)
    return int(round(number)) if number is not None else None


def _fmt_number(
    value: Any, digits: int = 2, *, signed: bool = False
) -> str:
    """千分位数字；缺失 / 非有限显示 ``-``。"""
    number = _finite(value)
    if number is None:
        return "-"
    magnitude = f"{abs(number):,.{digits}f}"
    if number < 0:
        return "-" + magnitude
    if signed and number > 0:
        return "+" + magnitude
    return magnitude


def _fmt_pct(value: Any, digits: int = 2, *, signed: bool = False) -> str:
    if _finite(value) is None:
        return "-"
    return _fmt_number(value, digits, signed=signed) + "%"


def _fmt_money(value: Any, digits: int = 2, *, signed: bool = False) -> str:
    return _fmt_number(value, digits, signed=signed)


def _fmt_int(value: Any) -> str:
    number = _int_or_none(value)
    return "-" if number is None else f"{number:,d}"


def _fmt_price(value: Any) -> str:
    return _fmt_number(value, 4)


def _fmt_ratio(value: Any) -> str:
    return _fmt_number(value, 2)


def _sign_class(value: Any) -> str:
    number = _finite(value)
    if number is None:
        return ""
    if number > 0:
        return "up"
    if number < 0:
        return "down"
    return "flat"


def _trade_count(summary: Mapping[str, Any]) -> Any:
    value = summary.get("trade_count")
    if _finite(value) is not None:
        return value
    buys = _finite(summary.get("buy_count"))
    sells = _finite(summary.get("sell_count"))
    if buys is None and sells is None:
        return None
    return (buys or 0.0) + (sells or 0.0)


def _stop_count(summary: Mapping[str, Any]) -> Any:
    for key in ("stop_loss_count", "stop_count"):
        if summary.get(key) is not None:
            return summary.get(key)
    return None


def _slug(value: Any, default: str = "unknown") -> str:
    """代码安全 slug：只保留字母、数字和点，且不让文件名以点开头。"""
    text = "" if value is None else str(value)
    cleaned = _SAFE_SLUG_RE.sub("", text)
    cleaned = _MULTI_DOT_RE.sub(".", cleaned).strip(".")
    if not cleaned:
        return default
    return cleaned[:64]


def _day_slug(value: Any, default: str = "unknown") -> str:
    """区间日期 slug：保留数字、字母和连字符（如 ``2024-04-01``），去掉路径分隔符。"""
    text = "" if value is None else str(value)
    cleaned = _SAFE_DAY_RE.sub("", text)
    cleaned = _MULTI_DASH_RE.sub("-", cleaned).strip("-")
    if not cleaned:
        return default
    return cleaned[:40]


def _normalize_day(value: Any) -> str:
    text = _text(value, "")
    if not text:
        return ""
    if _DATE_RE.match(text[:10]):
        return text[:10]
    return text


# ---------------------------------------------------------------------------
# 数据提取
# ---------------------------------------------------------------------------

def _daily_points(equity: Any) -> list[tuple[str, float]]:
    """把逐 bar 权益曲线压成按交易日升序的 ``(day, equity)`` 列表。"""
    if not isinstance(equity, (list, tuple)):
        return []
    last: dict[str, float] = {}
    for raw in equity:
        if not isinstance(raw, Mapping):
            continue
        day = _normalize_day(
            raw.get("trading_day") or raw.get("date") or raw.get("timestamp")
        )
        if not day:
            continue
        value = _finite(raw.get("equity"))
        if value is None:
            continue
        last[day] = value
    return sorted(last.items())


def _drawdown_points(
    points: list[tuple[str, float]], capital: float | None
) -> list[tuple[str, float]]:
    """由日权益序列计算回撤百分比（正数表示回撤幅度）。"""
    if not points:
        return []
    peak = capital if capital is not None and capital > 0 else points[0][1]
    if peak <= 0:
        peak = points[0][1]
    series: list[tuple[str, float]] = []
    for day, equity in points:
        if peak <= 0:
            break
        peak = max(peak, equity)
        drawdown = (peak - equity) / peak * 100.0
        if not math.isfinite(drawdown):
            drawdown = 0.0
        series.append((day, max(drawdown, 0.0)))
    return series


def _monthly_returns(
    points: list[tuple[str, float]],
) -> tuple[dict[tuple[int, int], float], dict[int, float]]:
    """按自然月聚合：返回 ``{(年, 月): 收益率%}`` 与 ``{年: 年度收益率%}``。"""
    month_end: dict[str, float] = {}
    for day, equity in points:
        key = day[:7]
        if not _MONTH_RE.match(key):
            continue
        month_end[key] = equity
    if not month_end:
        return {}, {}

    first_equity = points[0][1]
    monthly: dict[tuple[int, int], float] = {}
    yearly: dict[int, float] = {}
    previous = first_equity
    year_end: dict[int, float] = {}
    for key in sorted(month_end):
        year = int(key[:4])
        month = int(key[5:7])
        current = month_end[key]
        if previous > 0:
            value = (current / previous - 1.0) * 100.0
            if math.isfinite(value):
                monthly[(year, month)] = value
        previous = current
        year_end[year] = current

    previous = first_equity
    for year in sorted(year_end):
        current = year_end[year]
        if previous > 0:
            value = (current / previous - 1.0) * 100.0
            if math.isfinite(value):
                yearly[year] = value
        previous = current
    return monthly, yearly


def _heat_style(value: Any) -> str:
    number = _finite(value)
    if number is None or number == 0:
        return ""
    magnitude = abs(number)
    if magnitude < 1:
        alpha = 0.10
    elif magnitude < 2:
        alpha = 0.18
    elif magnitude < 5:
        alpha = 0.28
    else:
        alpha = 0.40
    color = "192,57,43" if number > 0 else "30,126,81"
    return f"background:rgba({color},{alpha:.2f});"


def _adjust_label(flag: Any) -> str:
    text = _text(flag, "")
    if not text:
        return "-"
    if text in _ADJUST_LABELS:
        return _ADJUST_LABELS[text]
    return _esc(f"复权标记 {text}")


def _adjustflag_text(context: Mapping[str, Any], config: Mapping[str, Any]) -> str:
    """尽力从上下文或缓存里解析复权口径，缓存不可读时降级为 ``-``。"""
    direct = _first_value(
        context, ("adjustflag_5m", "adjustflag", "adjust")
    ) or _first_value(config, ("adjustflag_5m", "adjustflag", "adjust"))
    if direct is not None:
        return _adjust_label(direct)

    code = _first_value(context, ("code",)) or _first_value(config, ("code",))
    if code is None:
        return "-"
    flags: dict[str, str] = {}
    for frequency in ("5", "d"):
        try:
            flags[frequency] = str(data.adjustflag_for(str(code), frequency))
        except (ValueError, OSError, sqlite3.Error):
            flags[frequency] = ""
    minute_flag = flags.get("5", "")
    daily_flag = flags.get("d", "")
    if minute_flag and daily_flag:
        if minute_flag == daily_flag:
            return f"{_adjust_label(minute_flag)}（5 分钟与日线一致）"
        return (
            f"5 分钟 {_adjust_label(minute_flag)} / "
            f"日线 {_adjust_label(daily_flag)}"
        )
    if minute_flag:
        return _adjust_label(minute_flag)
    if daily_flag:
        return f"日线 {_adjust_label(daily_flag)}"
    return "-"


# ---------------------------------------------------------------------------
# 输出路径
# ---------------------------------------------------------------------------

def _resolve_out_dir(out_dir: str | Path | None) -> Path:
    if out_dir is None or not str(out_dir).strip():
        try:
            cache = data.cache_path()
        except Exception:  # pragma: no cover - cache_path 理论上不抛异常
            cache = data.project_root() / "data" / "intraday.sqlite3"
        base = Path(cache).expanduser().parent / REPORT_DIR_NAME
    else:
        base = Path(str(out_dir)).expanduser()
        if not base.is_absolute():
            base = Path.cwd() / base
    try:
        base = base.resolve()
        base.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ReportError(f"无法创建报告目录 {base}：{exc}") from exc
    if not base.is_dir():
        raise ReportError(f"报告输出路径不是目录：{base}")
    return base


def _target_path(
    out_dir: str | Path | None,
    code: Any,
    start: Any,
    end: Any,
) -> Path:
    base = _resolve_out_dir(out_dir)
    code_slug = _slug(code)
    start_slug = _day_slug(start)
    end_slug = _day_slug(end)
    file_name = f"{REPORT_FILE_PREFIX}-{code_slug}-{start_slug}-{end_slug}.html"
    # 只使用文件名的最后一段，确保不会带出目录分隔符
    file_name = Path(file_name).name
    target = base / file_name
    try:
        target.resolve().relative_to(base.resolve())
    except ValueError:
        digest = hashlib.sha256(
            f"{code}|{start}|{end}".encode("utf-8")
        ).hexdigest()[:12]
        target = base / f"{REPORT_FILE_PREFIX}-{digest}.html"
    return target


def _write_text(target: Path, text: str) -> None:
    try:
        target.write_text(text, encoding="utf-8", newline="\n")
    except OSError as exc:
        raise ReportError(f"写入 HTML 报告失败：{target}：{exc}") from exc
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise ReportError(f"无法读取报告文件：{target}：{exc}") from exc
    if size <= 0:
        raise ReportError(f"HTML 报告内容为空：{target}")


def _sanitize_html(text: str) -> str:
    """最后一道防线：整份 HTML 不出现 NaN / Infinity 文本。"""
    return _NONFINITE_TEXT_RE.sub("-", text)


# ---------------------------------------------------------------------------
# 图表（inline SVG，无外部依赖）
# ---------------------------------------------------------------------------

def _empty_block(message: str) -> str:
    return f'<p class="empty">{html.escape(message)}</p>'


def _render_svg_series(
    points: list[tuple[str, float]],
    *,
    series_title: str,
    stroke: str,
    fill: str,
    y_formatter: Callable[[float], str],
    invert: bool = False,
    zero_based: bool = False,
    baseline: float | None = None,
) -> str:
    clean: list[tuple[str, float]] = []
    for day, value in points:
        number = _finite(value)
        if number is not None:
            clean.append((str(day), number))
    if not clean:
        return _empty_block(f"- 无{series_title}数据")

    values = [value for _, value in clean]
    low = min(values)
    high = max(values)
    if zero_based:
        low = 0.0
        high = max(high, 0.0)
        if high <= 0:
            high = 1.0
        high *= 1.08
    else:
        base_value = _finite(baseline)
        if base_value is not None:
            low = min(low, base_value)
            high = max(high, base_value)
        span = high - low
        if not math.isfinite(span) or span <= 0:
            pad = max(abs(high), 1.0) * 0.08
            low -= pad
            high += pad
        else:
            low -= span * 0.06
            high += span * 0.06
    if not (high > low):
        high = low + 1.0

    count = len(clean)
    plot_width = _SVG_WIDTH - _PAD_LEFT - _PAD_RIGHT
    plot_height = _SVG_HEIGHT - _PAD_TOP - _PAD_BOTTOM

    def x_at(index: int) -> float:
        if count <= 1:
            return _PAD_LEFT + plot_width / 2.0
        return _PAD_LEFT + plot_width * index / (count - 1)

    def y_at(value: float) -> float:
        ratio = (value - low) / (high - low)
        ratio = min(max(ratio, 0.0), 1.0)
        if invert:
            return _PAD_TOP + plot_height * ratio
        return _PAD_TOP + plot_height * (1.0 - ratio)

    coords = [(x_at(index), y_at(value)) for index, value in enumerate(values)]
    if invert:
        base_y = y_at(0.0)
    else:
        base_y = _PAD_TOP + plot_height

    parts: list[str] = [
        f'<svg class="chart" viewBox="0 0 {_SVG_WIDTH} {_SVG_HEIGHT}" '
        f'role="img" aria-label="{_esc(series_title)}">',
        f"<title>{_esc(series_title)}</title>",
    ]

    # 横向网格与纵轴刻度
    for step in range(5):
        ratio = step / 4.0
        y = _PAD_TOP + plot_height * ratio
        tick_value = (
            low + (high - low) * ratio
            if invert
            else high - (high - low) * ratio
        )
        parts.append(
            f'<line x1="{_PAD_LEFT}" y1="{y:.2f}" '
            f'x2="{_SVG_WIDTH - _PAD_RIGHT}" y2="{y:.2f}" '
            'stroke="#e2e8f0" stroke-width="1"/>'
        )
        parts.append(
            f'<text class="axis" x="{_PAD_LEFT - 8}" y="{y + 4:.2f}" '
            f'text-anchor="end">{_esc(y_formatter(tick_value))}</text>'
        )

    # 横轴：按交易日等距
    tick_indices = sorted({0, count // 2, count - 1})
    for index in tick_indices:
        x = x_at(index)
        if count <= 1 or index == 0:
            anchor = "start" if count > 1 else "middle"
        elif index == count - 1:
            anchor = "end"
        else:
            anchor = "middle"
        parts.append(
            f'<text class="axis" x="{x:.2f}" y="{_SVG_HEIGHT - 10}" '
            f'text-anchor="{anchor}">{_esc(clean[index][0])}</text>'
        )

    if baseline is not None and not zero_based:
        base_value = _finite(baseline)
        if base_value is not None:
            y = y_at(base_value)
            parts.append(
                f'<line x1="{_PAD_LEFT}" y1="{y:.2f}" '
                f'x2="{_SVG_WIDTH - _PAD_RIGHT}" y2="{y:.2f}" '
                'stroke="#94a3b8" stroke-width="1.2" '
                'stroke-dasharray="6 5"/>'
            )

    if count >= 2:
        line_points = " ".join(f"{x:.2f},{y:.2f}" for x, y in coords)
        area = "M {:.2f} {:.2f} ".format(coords[0][0], base_y)
        area += "".join(f"L {x:.2f} {y:.2f} " for x, y in coords)
        area += "L {:.2f} {:.2f} Z".format(coords[-1][0], base_y)
        parts.append(f'<path d="{area}" fill="{fill}" stroke="none"/>')
        parts.append(
            f'<polyline points="{line_points}" fill="none" '
            f'stroke="{stroke}" stroke-width="2.2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
    else:
        x, y = coords[0]
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5" fill="{stroke}"/>')

    parts.append("</svg>")
    return "".join(parts)


def _equity_svg(points: list[tuple[str, float]], capital: float | None) -> str:
    if not points:
        return _empty_block("- 无权益数据")
    return _render_svg_series(
        points,
        series_title="权益曲线",
        stroke="#2563eb",
        fill="rgba(37,99,235,0.12)",
        y_formatter=lambda value: _fmt_money(value, 0),
        baseline=capital,
    )


def _drawdown_svg(
    points: list[tuple[str, float]], capital: float | None
) -> str:
    series = _drawdown_points(points, capital)
    if not series:
        return _empty_block("- 无回撤数据")
    return _render_svg_series(
        series,
        series_title="回撤曲线",
        stroke="#c0392b",
        fill="rgba(192,57,43,0.16)",
        y_formatter=lambda value: _fmt_pct(value),
        invert=True,
        zero_based=True,
    )


# ---------------------------------------------------------------------------
# 页面区块
# ---------------------------------------------------------------------------

def _snapshot_rows(
    context: Mapping[str, Any],
    config: Mapping[str, Any],
    summary: Mapping[str, Any],
) -> str:
    code = _text(context.get("code") or config.get("code"))
    name = _text(context.get("name") or code)
    start = _text(context.get("start") or config.get("start"))
    end = _text(context.get("end") or config.get("end"))

    lookahead = context.get("lookahead_free")
    if lookahead is True:
        lookahead_text = "是（网格区间 / ATR 仅用测试窗开始日之前的日线）"
    elif lookahead is False:
        lookahead_text = "否"
    else:
        lookahead_text = "-"

    daily_context = (
        f"{_fmt_int(context.get('daily_context_bars'))} 根"
        f"（{_esc(_text(context.get('daily_context_start')))} ~ "
        f"{_esc(_text(context.get('daily_context_end')))}）"
    )
    anchor = (
        f"{_esc(_text(context.get('anchor_date')))} / "
        f"{_fmt_price(context.get('anchor_price'))}"
    )
    atr = (
        f"{_fmt_price(context.get('atr14'))}"
        f"（{_fmt_pct(context.get('atr_pct'))}）"
    )
    day_range = (
        f"{_fmt_price(context.get('range_low'))} ~ "
        f"{_fmt_price(context.get('range_high'))}"
        f"（{_esc(_text(context.get('range_source')))}）"
    )
    fee = _fmt_number(config.get("fee"), 4)
    if fee != "-":
        fee += "%"
    slip = _fmt_number(config.get("slippage_pct"), 2)
    if slip != "-":
        slip += "%"
    fees = (
        f"费率 {fee} · 最低佣金 {_fmt_money(config.get('min_fee'))} · "
        f"单边滑点 {slip}"
    )
    stop_loss = _fmt_pct(config.get("stop_loss_pct"))
    max_positions = _fmt_int(config.get("max_positions"))
    reanchor_mode = str(config.get("reanchor_mode") or "none").lower()
    if reanchor_mode == "breakout":
        reanchor_text = (
            f"滚动再锚定（连续 {_fmt_int(config.get('reanchor_days'))} 个交易日脱离区间，"
            f"冷却 {_fmt_int(config.get('reanchor_cooldown_days'))} 个交易日；"
            "次一交易日开盘前用触发日及之前日线重算）"
        )
    else:
        reanchor_text = "静态单次建网（关闭）"

    rows = [
        ("标的代码", _esc(code)),
        ("标的名称", _esc(name)),
        ("回测区间", f"{_esc(start)} ~ {_esc(end)}"),
        ("5 分钟 K 线", f"{_fmt_int(context.get('bars_5m'))} 根"),
        (
            "交易日数",
            f"{_fmt_int(context.get('trading_days'))} 天",
        ),
        ("日线总根数", f"{_fmt_int(context.get('bars_daily'))} 根"),
        ("日线上下文", daily_context),
        ("网格锚点", anchor),
        ("ATR14", atr),
        ("区间参考", day_range),
        ("复权口径", _adjustflag_text(context, config)),
        ("初始资金", _fmt_money(config.get("capital"))),
        ("费用与滑点", fees),
        ("破网止损", f"{stop_loss} · 最大同时持仓 {max_positions} 格"),
        ("移网模式", reanchor_text),
        (
            "交易结果",
            "净利润 {0} · 已实现盈亏 {1} · 未实现盈亏 {2}".format(
                _fmt_money(summary.get("net_profit")),
                _fmt_money(summary.get("realized_pnl")),
                _fmt_money(summary.get("unrealized_pnl")),
            ),
        ),
        ("无未来函数", lookahead_text),
        (
            "年化口径",
            f"按 {metrics.TRADING_DAYS} 个交易日折算；收益为扣除佣金、"
            "印花税与滑点后的净值口径",
        ),
    ]
    return "".join(
        f'<tr><th scope="row">{label}</th><td>{value}</td></tr>'
        for label, value in rows
    )


def _kpi_cards(
    config: Mapping[str, Any],
    summary: Mapping[str, Any],
) -> str:
    capital = _finite(config.get("capital"))
    turnover = _finite(summary.get("turnover"))
    turnover_pct: float | None = None
    if capital is not None and capital > 0 and turnover is not None:
        turnover_pct = _finite(turnover / capital * 100.0)

    entries: list[str] = []

    def add(
        label: str,
        value_html: str,
        raw: Any = None,
        *,
        tone: str | None = None,
        sub: str = "",
    ) -> None:
        css_class = tone if tone is not None else _sign_class(raw)
        sub_html = f'<div class="kpi-sub">{sub}</div>' if sub else ""
        entries.append(
            '<div class="kpi">'
            f'<div class="kpi-label">{label}</div>'
            f'<div class="kpi-value {css_class}">{value_html}</div>'
            f"{sub_html}"
            "</div>"
        )

    total_return = summary.get("total_return_pct")
    annual = summary.get("total_annual_pct")
    drawdown = summary.get("max_drawdown_pct")
    win_rate = summary.get("win_rate_pct")
    profit_factor = summary.get("profit_factor")

    add("总收益", _fmt_pct(total_return), total_return)
    add("年化收益", _fmt_pct(annual), annual)
    add(
        "最大回撤",
        _fmt_pct(drawdown),
        None,
        tone="down" if _finite(drawdown) not in (None, 0) else "flat",
        sub="峰谷回撤",
    )
    add("Calmar", _fmt_ratio(summary.get("calmar")), summary.get("calmar"))
    add("Sharpe", _fmt_ratio(summary.get("sharpe")), summary.get("sharpe"))
    add("Sortino", _fmt_ratio(summary.get("sortino")), summary.get("sortino"))
    add("胜率", _fmt_pct(win_rate), None, tone="flat", sub="按已平仓交易")
    add("盈亏比", _fmt_ratio(profit_factor), None, tone="flat")
    add(
        "换手率",
        _fmt_pct(turnover_pct),
        None,
        tone="flat",
        sub="成交额 / 初始资金",
    )
    add("交易次数", _fmt_int(_trade_count(summary)), None, tone="flat")
    add("止损次数", _fmt_int(_stop_count(summary)), None, tone="flat")
    add(
        "净利润",
        _fmt_money(summary.get("net_profit"), signed=True),
        summary.get("net_profit"),
    )
    add("总手续费", _fmt_money(summary.get("total_fees")), None, tone="flat")
    add(
        "移网次数",
        _fmt_int(summary.get("reanchor_count")),
        None,
        tone="flat",
        sub=f"移网换手 {_fmt_money(summary.get('reanchor_turnover'))} · "
        f"费用 {_fmt_money(summary.get('reanchor_fees'))}",
    )
    end_qty = summary.get("end_holding_qty")
    add(
        "期末持仓",
        _fmt_int(end_qty),
        None,
        tone="flat",
        sub=f"市值 {_fmt_money(summary.get('end_holding_value'))}",
    )
    return "".join(entries)


def _monthly_table(points: list[tuple[str, float]]) -> str:
    monthly, yearly = _monthly_returns(points)
    if not monthly:
        return _empty_block("- 无月度数据")

    header = (
        "<thead><tr><th>年份</th>"
        + "".join(f"<th>{month}月</th>" for month in range(1, 13))
        + "<th>全年</th></tr></thead>"
    )
    body_rows: list[str] = []
    for year in sorted(yearly):
        cells = [f'<td class="year">{year}</td>']
        for month in range(1, 13):
            value = monthly.get((year, month))
            number = _finite(value)
            if number is None:
                cells.append('<td class="empty">-</td>')
                continue
            if number > 0:
                cell_class = "heat-up"
            elif number < 0:
                cell_class = "heat-down"
            else:
                cell_class = "heat-flat"
            cells.append(
                f'<td class="{cell_class}" style="{_heat_style(number)}">'
                f"{_fmt_pct(number, signed=True)}</td>"
            )
        year_value = _finite(yearly.get(year))
        if year_value is None:
            cells.append('<td class="empty">-</td>')
        else:
            year_class = (
                "heat-up" if year_value > 0
                else "heat-down" if year_value < 0
                else "heat-flat"
            )
            cells.append(
                f'<td class="year-total {year_class}">'
                f"{_fmt_pct(year_value, signed=True)}</td>"
            )
        body_rows.append("<tr>" + "".join(cells) + "</tr>")

    return (
        '<div class="table-wrap"><table class="heatmap">'
        + header
        + "<tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
    )


def _trades_section(
    trades: Any, max_trades: int
) -> tuple[str, str]:
    items = (
        [item for item in trades if isinstance(item, Mapping)]
        if isinstance(trades, (list, tuple))
        else []
    )
    total = len(items)
    try:
        limit = max(0, int(max_trades))
    except (TypeError, ValueError):
        limit = DEFAULT_MAX_TRADES

    if total == 0:
        note = "本区间无成交记录。"
    elif limit <= 0:
        note = f"共 {total} 笔成交；max_trades=0，未展示明细。"
    elif total > limit:
        note = f"共 {total} 笔成交，仅展示最近 {limit} 笔（按时间升序）。"
    else:
        note = f"共 {total} 笔成交，按时间升序展示。"

    shown = items[-limit:] if limit > 0 else []
    body: list[str] = []
    for item in shown:
        side = _text(item.get("side"), "").lower()
        if side == "buy":
            side_label = "买入"
            side_class = "side-buy"
        elif side == "sell":
            side_label = "卖出"
            side_class = "side-sell"
        else:
            side_label = _esc(item.get("side"))
            side_class = "side-other"

        stamp = (
            item.get("datetime")
            or item.get("timestamp")
            or " ".join(
                part
                for part in (
                    _text(item.get("date") or item.get("trading_day"), ""),
                    _text(item.get("time"), ""),
                )
                if part
            )
        )
        price = _fmt_price(item.get("price"))
        shares = _fmt_int(item.get("shares"))
        amount = _fmt_money(item.get("amount"))
        fee = _fmt_money(item.get("fee"))

        pnl = _finite(item.get("pnl"))
        if side == "sell" and pnl is not None:
            pnl_class = "up" if pnl > 0 else ("down" if pnl < 0 else "flat")
            pnl_text = (
                f'<span class="{pnl_class}">'
                f"{_fmt_money(pnl, signed=True)}</span>"
            )
            pnl_pct = _finite(item.get("pnl_pct"))
            if pnl_pct is not None:
                pnl_text += (
                    f' <small>({_fmt_pct(pnl_pct, signed=True)})</small>'
                )
        else:
            pnl_text = "-"

        body.append(
            "<tr>"
            f"<td>{_esc(stamp)}</td>"
            f'<td><span class="side {side_class}">{side_label}</span></td>'
            f'<td class="num">{price}</td>'
            f'<td class="num">{shares}</td>'
            f'<td class="num">{amount}</td>'
            f'<td class="num">{fee}</td>'
            f'<td class="num">{pnl_text}</td>'
            "</tr>"
        )

    if not body:
        body.append('<tr><td colspan="7" class="empty">-</td></tr>')

    table = (
        '<div class="table-wrap"><table class="trades">'
        "<thead><tr><th>时间</th><th>方向</th><th>价格</th><th>数量</th>"
        "<th>金额</th><th>费用</th><th>盈亏</th></tr></thead><tbody>"
        + "".join(body)
        + "</tbody></table></div>"
    )
    return note, table


def _warnings_block(warnings: list[str]) -> str:
    if not warnings:
        return ""
    items: list[str] = []
    for warning in warnings:
        # 报告要求自包含：连告警文本里的 URL scheme 也去掉，避免被误当成外链
        text = re.sub(
            r"https?://", "", _esc(warning), flags=re.IGNORECASE
        )
        items.append(f"<li>{text}</li>")
    return (
        '<section class="card warn-card">'
        "<h2>提示</h2>"
        f'<ul class="warn-list">{"".join(items)}</ul>'
        "</section>"
    )


# ---------------------------------------------------------------------------
# HTML 模板
# ---------------------------------------------------------------------------

_CSS = """
*{box-sizing:border-box}
body{margin:0;background:#eef2f8;color:#1f2937;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei","PingFang SC",sans-serif;font-size:14px;line-height:1.6;-webkit-font-smoothing:antialiased}
.page{max-width:1120px;margin:0 auto;padding:28px 20px 44px}
.hero{display:flex;flex-wrap:wrap;gap:20px;justify-content:space-between;align-items:flex-end;background:linear-gradient(135deg,#111827 0%,#1d4ed8 100%);color:#fff;border-radius:16px;padding:26px 28px;box-shadow:0 18px 34px rgba(15,23,42,.18)}
.eyebrow{margin:0 0 6px;font-size:12px;letter-spacing:.18em;text-transform:uppercase;color:#bfdbfe}
h1{margin:0;font-size:26px;line-height:1.32;font-weight:700;word-break:break-word}
.meta{margin:10px 0 0;font-size:13px;color:#dbeafe;word-break:break-word}
.meta b{color:#fff}
.badges{display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end}
.badge{background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.26);border-radius:999px;padding:4px 12px;font-size:12px;color:#eff6ff;white-space:nowrap}
.card{background:#fff;border:1px solid #e2e8f0;border-radius:14px;padding:22px 24px;margin-top:18px;box-shadow:0 6px 18px rgba(15,23,42,.05)}
.card h2{margin:0 0 14px;font-size:17px;color:#0f172a;display:flex;align-items:center;gap:9px}
.card h2::before{content:"";width:4px;height:17px;border-radius:2px;background:#2563eb;display:inline-block}
.note{margin:12px 0 0;color:#64748b;font-size:12px;line-height:1.8}
.empty{color:#94a3b8;margin:0;font-size:13px}
.snapshot th,.snapshot td{border-bottom:1px solid #eef2f7;padding:8px 10px;text-align:left;vertical-align:top;font-size:13px}
.snapshot th{width:30%;color:#475569;font-weight:600;background:#f8fafc;white-space:nowrap}
.snapshot tr:last-child th,.snapshot tr:last-child td{border-bottom:none}
.kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(148px,1fr));gap:12px}
.kpi{border:1px solid #e2e8f0;border-radius:12px;padding:12px 14px;background:#f8fafc}
.kpi-label{font-size:12px;color:#64748b}
.kpi-value{font-size:20px;font-weight:700;margin-top:4px;font-variant-numeric:tabular-nums;word-break:break-all}
.kpi-value.up{color:#c0392b}
.kpi-value.down{color:#1e7e51}
.kpi-value.flat{color:#334155}
.kpi-sub{font-size:11px;color:#94a3b8;margin-top:3px}
.up{color:#c0392b}
.down{color:#1e7e51}
.flat{color:#334155}
.chart{width:100%;height:auto;display:block;margin-top:6px}
.chart .axis{fill:#64748b;font-size:11px;font-family:inherit}
.table-wrap{overflow-x:auto}
.heatmap{width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums}
.heatmap th,.heatmap td{border:1px solid #e2e8f0;padding:6px 4px;text-align:center;white-space:nowrap}
.heatmap th{background:#f1f5f9;color:#475569;font-weight:600}
.heatmap td{min-width:48px}
.heatmap td.year{font-weight:700;background:#f8fafc;color:#334155}
.heatmap td.year-total{font-weight:700}
.heatmap td.empty{color:#cbd5e1}
.heat-up{color:#b91c1c}
.heat-down{color:#15803d}
.heat-flat{color:#64748b}
.trades{width:100%;border-collapse:collapse;font-size:13px}
.trades th,.trades td{border-bottom:1px solid #eef2f7;padding:8px 10px;text-align:left;white-space:nowrap}
.trades th{background:#f8fafc;color:#475569;font-weight:600}
.trades tbody tr:nth-child(even){background:#fbfdff}
.trades td.num{text-align:right;font-variant-numeric:tabular-nums}
.trades small{color:#94a3b8}
.side{display:inline-block;padding:1px 9px;border-radius:999px;font-size:12px;font-weight:600}
.side-buy{background:#fee2e2;color:#b91c1c}
.side-sell{background:#dcfce7;color:#15803d}
.side-other{background:#e2e8f0;color:#475569}
.warn-card{border-color:#f59e0b;background:#fffbeb}
.warn-card h2::before{background:#f59e0b}
.warn-list{margin:0;padding-left:20px;color:#92400e;font-size:13px}
.footer{margin-top:22px;padding:18px 22px;border-radius:12px;background:#0f172a;color:#cbd5e1;font-size:12px;line-height:1.9}
.footer p{margin:0}
.footer p+p{margin-top:6px}
@media print{body{background:#fff}.page{padding:0}.card,.hero{box-shadow:none}.card{break-inside:avoid}}
"""

_TEMPLATE = string.Template(
    """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${page_title}</title>
<style>
${css}
</style>
</head>
<body>
<div class="page">
<header class="hero">
<div class="hero-main">
<p class="eyebrow">5 分钟网格回测 / 绩效报告</p>
<h1>${title}</h1>
<p class="meta">${hero_meta}</p>
</div>
<div class="badges">${badges}</div>
</header>
${warnings_block}
<section class="card">
<h2>数据快照与口径</h2>
<div class="table-wrap"><table class="snapshot"><tbody>${snapshot_rows}</tbody></table></div>
<p class="note">${snapshot_note}</p>
</section>
<section class="card">
<h2>核心指标</h2>
<div class="kpi-grid">${kpi_cards}</div>
<p class="note">${kpi_note}</p>
</section>
<section class="card">
<h2>权益曲线</h2>
<div class="table-wrap">${equity_svg}</div>
<p class="note">${equity_note}</p>
</section>
<section class="card">
<h2>回撤曲线</h2>
<div class="table-wrap">${drawdown_svg}</div>
<p class="note">${drawdown_note}</p>
</section>
<section class="card">
<h2>月度收益热力表</h2>
${monthly_table}
<p class="note">${monthly_note}</p>
</section>
<section class="card">
<h2>成交明细</h2>
<p class="note">${trades_note}</p>
${trades_table}
</section>
<footer class="footer">
<p>报告引擎：${engine_label} · 生成时间 ${generated_at} · 本文件为自包含 HTML，不引用任何 CDN、外部脚本、字体或图片。</p>
<p>历史表现不代表未来收益。回测结果受行情数据、参数与交易成本假设影响，不构成任何投资建议。</p>
</footer>
</div>
</body>
</html>
"""
)


def _render_builtin_html(
    context: Mapping[str, Any],
    config: Mapping[str, Any],
    summary: Mapping[str, Any],
    points: list[tuple[str, float]],
    trades: Any,
    *,
    title: str,
    generated_at: str,
    engine_label: str,
    warnings: list[str],
    max_trades: int,
) -> str:
    code = _text(context.get("code") or config.get("code"))
    name = _text(context.get("name") or code)
    start = _text(context.get("start") or config.get("start"))
    end = _text(context.get("end") or config.get("end"))
    capital = _finite(config.get("capital"))

    badges = [
        f'<span class="badge">标的 {_esc(code)}</span>',
        f'<span class="badge">区间 {_esc(start)} ~ {_esc(end)}</span>',
        f'<span class="badge">5 分钟 K 线 {_fmt_int(context.get("bars_5m"))}</span>',
        f'<span class="badge">交易日 {_fmt_int(context.get("trading_days"))}</span>',
        f'<span class="badge">引擎 {_esc(engine_label)}</span>',
    ]
    if context.get("lookahead_free") is True:
        badges.append('<span class="badge">无未来函数</span>')
    if name != code:
        badges.insert(0, f'<span class="badge">名称 {_esc(name)}</span>')

    drawdowns = _drawdown_points(points, capital)
    max_drawdown = max((value for _, value in drawdowns), default=None)
    final_equity = points[-1][1] if points else None
    first_equity = points[0][1] if points else capital

    trades_note, trades_table = _trades_section(trades, max_trades)

    values = {
        "page_title": _esc(title),
        "css": _CSS,
        "title": _esc(title),
        "hero_meta": (
            f"标的 <b>{_esc(code)}</b> · 区间 "
            f"<b>{_esc(start)} ~ {_esc(end)}</b> · 生成时间 "
            f"<b>{_esc(generated_at)}</b>"
        ),
        "badges": "".join(badges),
        "warnings_block": _warnings_block(warnings),
        "snapshot_rows": _snapshot_rows(context, config, summary),
        "snapshot_note": (
            "口径说明：行情来自本地 SQLite 缓存（只读，不发网络请求）；"
            "网格区间与 ATR14 仅使用测试窗开始日之前的日线计算，不使用未来数据；"
            "收益为扣除佣金、印花税与单边滑点后的账户净值口径；"
            "年化按 243 个交易日折算。百分比字段保留 2 位小数，"
            "金额使用千分位，缺失或非有限数据统一显示 -。"
        ),
        "kpi_cards": _kpi_cards(config, summary),
        "kpi_note": (
            "胜率按已平仓交易统计；盈亏比 = 总盈利 / 总亏损，"
            "无亏损交易或缺失时显示 -。"
        ),
        "equity_svg": _equity_svg(points, capital),
        "equity_note": (
            "横轴按交易日等距；蓝色实线为账户权益，灰色虚线为初始资金。"
            f"期初 {_fmt_money(first_equity)}，期末 {_fmt_money(final_equity)}。"
            if points
            else "横轴按交易日等距；当前结果没有可绘制的权益数据。"
        ),
        "drawdown_svg": _drawdown_svg(points, capital),
        "drawdown_note": (
            "回撤 = (历史峰值 - 当前权益) / 历史峰值，"
            f"最大回撤 {_fmt_pct(max_drawdown)}。"
            if drawdowns
            else "当前结果没有可绘制的回撤数据。"
        ),
        "monthly_table": _monthly_table(points),
        "monthly_note": (
            "按自然月最后一个交易日的权益计算月度收益，"
            "红涨绿跌；首月以区间首日权益为基准。"
        ),
        "trades_note": trades_note,
        "trades_table": trades_table,
        "engine_label": _esc(engine_label),
        "generated_at": _esc(generated_at),
    }
    return _sanitize_html(_TEMPLATE.substitute(values))


# ---------------------------------------------------------------------------
# quantstats 可选集成
# ---------------------------------------------------------------------------

def _write_quantstats_report(
    points: list[tuple[str, float]],
    target: Path,
    title: str,
) -> None:
    """用 quantstats 生成同路径 HTML；任何不可用都抛 ``_QuantstatsUnavailable``。"""
    if len(points) < 2:
        raise _QuantstatsUnavailable("日权益点不足 2 个，quantstats 无法生成报告")
    reports = None
    import_error: Exception | None = None
    try:
        quantstats = importlib.import_module("quantstats")
        reports = getattr(quantstats, "reports", None)
    except Exception as exc:
        import_error = exc
    if reports is None:
        try:
            reports = importlib.import_module("quantstats.reports")
        except Exception as exc:
            if import_error is not None:
                raise _QuantstatsUnavailable(
                    "未安装或无法导入 quantstats（"
                    f"{type(import_error).__name__}: {import_error}）"
                ) from exc
            raise _QuantstatsUnavailable(
                f"quantstats.reports 不可用（{type(exc).__name__}: {exc}）"
            ) from exc
    html_fn = getattr(reports, "html", None)
    if not callable(html_fn):
        raise _QuantstatsUnavailable("quantstats.reports.html 不是可调用对象")

    try:
        import pandas as pd
    except Exception as exc:
        raise _QuantstatsUnavailable(
            f"quantstats 需要 pandas（{type(exc).__name__}: {exc}）"
        ) from exc

    try:
        days = [day for day, _ in points]
        values = [value for _, value in points]
        series = pd.Series(values, index=pd.to_datetime(days), dtype="float64")
        returns = series.pct_change().dropna()
        returns = returns.replace(
            [float("inf"), float("-inf")], float("nan")
        ).dropna()
    except Exception as exc:
        raise _QuantstatsUnavailable(
            f"构造日收益序列失败（{type(exc).__name__}: {exc}）"
        ) from exc
    if returns.empty:
        raise _QuantstatsUnavailable("日收益序列为空，quantstats 无法生成报告")

    try:
        html_fn(returns, title=title, output=str(target))
    except TypeError:
        # 兼容早期 quantstats 版本的关键字签名
        try:
            html_fn(returns, output=str(target))
        except Exception as exc:
            raise _QuantstatsUnavailable(
                f"quantstats.reports.html 调用失败（{type(exc).__name__}: {exc}）"
            ) from exc
    except Exception as exc:
        raise _QuantstatsUnavailable(
            f"quantstats.reports.html 调用失败（{type(exc).__name__}: {exc}）"
        ) from exc

    try:
        size = target.stat().st_size
    except OSError as exc:
        raise _QuantstatsUnavailable(f"quantstats 未写出报告文件：{exc}") from exc
    if size <= 0:
        raise _QuantstatsUnavailable("quantstats 写出的报告文件为空")


# ---------------------------------------------------------------------------
# 返回摘要
# ---------------------------------------------------------------------------

def _json_safe(value: Any) -> Any:
    """把结果转成 JSON 安全结构：非有限 float 变成 None。"""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (str, int, bool)) or value is None:
        return value
    return str(value)


def _summary_payload(
    context: Mapping[str, Any],
    config: Mapping[str, Any],
    summary: Mapping[str, Any],
    *,
    code: str,
    name: str,
    start: str,
    end: str,
) -> dict[str, Any]:
    capital = _finite(config.get("capital"))
    turnover = _finite(summary.get("turnover"))
    turnover_pct: float | None = None
    if capital is not None and capital > 0 and turnover is not None:
        turnover_pct = _finite(turnover / capital * 100.0)
    trading_days = _int_or_none(context.get("trading_days"))
    if trading_days is None:
        trading_days = _int_or_none(summary.get("trading_days"))
    # 先保留原始 summary 字段（方便调用方直接复用），再补报告口径的字段
    payload: dict[str, Any] = {
        str(key): _json_safe(value) for key, value in summary.items()
    }
    payload.update(
        {
            "code": "" if code == "-" else code,
            "name": "" if name == "-" else name,
            "start": "" if start == "-" else start,
            "end": "" if end == "-" else end,
            "bars_5m": _int_or_none(context.get("bars_5m")),
            "trading_days": trading_days,
            "total_return_pct": _finite(summary.get("total_return_pct")),
            "total_annual_pct": _finite(summary.get("total_annual_pct")),
            "max_drawdown_pct": _finite(summary.get("max_drawdown_pct")),
            "calmar": _finite(summary.get("calmar")),
            "sharpe": _finite(summary.get("sharpe")),
            "sortino": _finite(summary.get("sortino")),
            "win_rate_pct": _finite(summary.get("win_rate_pct")),
            "profit_factor": _finite(summary.get("profit_factor")),
            "turnover_pct": turnover_pct,
            "trade_count": _int_or_none(_trade_count(summary)),
            "stop_loss_count": _int_or_none(_stop_count(summary)),
            "net_profit": _finite(summary.get("net_profit")),
            "total_fees": _finite(summary.get("total_fees")),
        }
    )
    return payload


# ---------------------------------------------------------------------------
# 公开入口
# ---------------------------------------------------------------------------

def build_report(
    result: dict,
    *,
    out_dir: str | Path | None = None,
    title: str | None = None,
    engine: str = "auto",
    max_trades: int = 200,
) -> dict:
    """把一次 ``service.run_single()`` 的结果渲染成自包含 HTML 报告。

    :param result: ``run_single`` 返回的 dict（context/config/summary/equity/trades）；
                   允许字段缺失或为空，缺失项在报告里显示 ``-``。
    :param out_dir: 输出目录；``None`` 时使用 ``data.cache_path().parent/reports``，
                   相对路径按当前工作目录解析，目录不存在会自动创建。
    :param title: 报告标题；缺省为 ``"<代码> 5 分钟网格回测报告"``。
    :param engine: ``"builtin"`` 纯标准库自包含 HTML（强制内置）；
                   ``"auto"`` / ``"quantstats"`` 优先尝试 quantstats，失败回退内置。
    :param max_trades: 成交明细最多展示最近多少笔。
    :return: 含 path / file_name / engine / bytes / generated_at / summary / warnings
             的 dict。
    """
    result_map = result if isinstance(result, Mapping) else {}
    context = _as_mapping(result_map.get("context"))
    config = _as_mapping(result_map.get("config"))
    summary = _as_mapping(result_map.get("summary"))
    points = _daily_points(result_map.get("equity"))
    trades = result_map.get("trades")

    code_display = _text(
        _first_value(context, ("code",)) or _first_value(config, ("code",))
    )
    name_display = _text(
        _first_value(context, ("name",))
        or _first_value(config, ("name",))
        or code_display
    )
    start_display = _text(
        _first_value(context, ("start",))
        or _first_value(config, ("start",))
        or (points[0][0] if points else None)
    )
    end_display = _text(
        _first_value(context, ("end",))
        or _first_value(config, ("end",))
        or (points[-1][0] if points else None)
    )

    warnings: list[str] = []
    requested = str(engine or "auto").strip().lower()
    if requested not in SUPPORTED_ENGINES:
        warnings.append(f"未知报告引擎 {engine!r}，已回退内置引擎")
        requested = "builtin"

    if title is not None and str(title).strip():
        report_title = str(title).strip()
    elif code_display != "-":
        report_title = f"{code_display} 5 分钟网格回测报告"
    else:
        report_title = "5 分钟网格回测报告"

    target = _target_path(
        out_dir,
        code_display if code_display != "-" else "unknown",
        start_display if start_display != "-" else "unknown",
        end_display if end_display != "-" else "unknown",
    )
    generated_at = datetime.now().isoformat(timespec="seconds")

    engine_used = "builtin"
    if requested in ("auto", "quantstats"):
        if not _is_quantstats_enabled():
            if requested == "quantstats":
                warnings.append(
                    "当前环境已禁用 quantstats（FINHUB_QUANTSTATS_ENABLED=0），已自动回退内置引擎"
                )
        else:
            try:
                _write_quantstats_report(points, target, report_title)
                engine_used = "quantstats"
            except _QuantstatsUnavailable as exc:
                # auto 只是尝试：没装 quantstats 属于正常降级，不产生噪音告警；
                # 显式请求 quantstats 时把原因记录下来。
                if requested == "quantstats":
                    warnings.append(f"quantstats 引擎不可用，已回退内置引擎：{exc}")
            except Exception as exc:  # quantstats 内部异常（含可选依赖问题）
                warnings.append(
                    "quantstats 生成失败，已回退内置引擎："
                    f"{type(exc).__name__}: {exc}"
                )

    if engine_used == "builtin":
        engine_label = "内置引擎（纯标准库 / 自包含）"
        html_text = _render_builtin_html(
            context,
            config,
            summary,
            points,
            trades,
            title=report_title,
            generated_at=generated_at,
            engine_label=engine_label,
            warnings=warnings,
            max_trades=max_trades,
        )
        _write_text(target, html_text)

    try:
        size = target.stat().st_size
    except OSError as exc:
        raise ReportError(f"无法读取报告文件：{target}：{exc}") from exc
    if size <= 0:
        raise ReportError(f"HTML 报告内容为空：{target}")

    return {
        "path": str(target),
        "file_name": target.name,
        "engine": engine_used,
        "bytes": size,
        "generated_at": generated_at,
        "summary": _summary_payload(
            context,
            config,
            summary,
            code=code_display,
            name=name_display,
            start=start_display,
            end=end_display,
        ),
        "warnings": warnings,
    }
