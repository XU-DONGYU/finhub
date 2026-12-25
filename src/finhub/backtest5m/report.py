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

HTML 渲染、SVG 图表与格式化辅助函数拆分至 :mod:`finhub.backtest5m.report_render`，
本模块保留公开入口、路径安全、quantstats 可选集成与全部兼容重导出。
本模块不 import ``finhub.api`` / ``finhub.services`` / ``finhub.core``。
"""
from __future__ import annotations

import hashlib
import importlib
import math
import os
import re
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from . import data, metrics
from .report_render import (
    DEFAULT_MAX_TRADES,
    _ADJUST_LABELS,
    _CSS,
    _DATE_RE,
    _MONTH_RE,
    _NONFINITE_TEXT_RE,
    _PAD_BOTTOM,
    _PAD_LEFT,
    _PAD_RIGHT,
    _PAD_TOP,
    _SVG_HEIGHT,
    _SVG_WIDTH,
    _TEMPLATE,
    _adjust_label,
    _adjustflag_text,
    _as_mapping,
    _daily_points,
    _drawdown_points,
    _drawdown_svg,
    _empty_block,
    _equity_svg,
    _esc,
    _finite,
    _first_value,
    _fmt_int,
    _fmt_money,
    _fmt_number,
    _fmt_pct,
    _fmt_price,
    _fmt_ratio,
    _heat_style,
    _int_or_none,
    _kpi_cards,
    _monthly_returns,
    _monthly_table,
    _normalize_day,
    _render_builtin_html,
    _render_svg_series,
    _sanitize_html,
    _sign_class,
    _snapshot_rows,
    _stop_count,
    _text,
    _trade_count,
    _trades_section,
    _warnings_block,
)

__all__ = ["ReportError", "build_report"]

SUPPORTED_ENGINES: tuple[str, ...] = ("auto", "builtin", "quantstats")
REPORT_DIR_NAME = "reports"
REPORT_FILE_PREFIX = "backtest5m"

_SAFE_SLUG_RE = re.compile(r"[^A-Za-z0-9.]")
_SAFE_DAY_RE = re.compile(r"[^0-9A-Za-z-]")
_MULTI_DOT_RE = re.compile(r"\.{2,}")
_MULTI_DASH_RE = re.compile(r"-{2,}")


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
# 输出路径与写入
# ---------------------------------------------------------------------------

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
