"""单票网格分析 / 参数扫描用例。"""
from __future__ import annotations

import datetime as dt
import statistics

from ..core import grid_engine
from ..db.repositories import Repos
from ..errors import ValidationError
from ..parsing.symbols import infer_asset, normalize_code
from . import market

# 网格分析指标/回测输入窗口：与筛选页共用 bar_daily 的前复权日 K。
ANALYSIS_BARS = 251  # 250 个对数收益需要 251 个收盘价
METRIC_WINDOW = 250
# 实时快照 source -> metric_sources 中的展示名（实时价 ≠ 收盘价，必须区分）。
PRICE_SOURCE_ALIASES = {"tencent": "tencent:realtime"}


def _price_source(quote: dict) -> str:
    raw = str(quote.get("source") or "").strip()
    if not raw:
        return "unknown"
    return PRICE_SOURCE_ALIASES.get(raw, raw)


def _resolve_asset_and_code(code: str, repos: Repos | None) -> tuple[str, str]:
    asset = infer_asset(code)
    norm_code, _exch = normalize_code(code, asset)
    if repos is not None:
        if repos.instrument.get_id(asset, norm_code):
            return asset, norm_code
        for cand in ("etf", "stock", "cb"):
            if cand != asset and repos.instrument.get_id(cand, norm_code):
                return cand, norm_code
    return asset, norm_code


def _analysis_bars(code: str, live_bars: list[dict], repos: Repos | None,
                   days: int, *, asset: str = "stock") -> tuple[list[dict], str]:
    """优先使用落库后的 qfq 日 K，保证网格分析与筛选同源；无 DB 时才用实时 bars。

    ``market.fetch_bars(..., prefer_live=True)`` 会先把实时 bars 写进 ``bar_daily``，
    因此这里重读即可拿到与筛选完全相同的 qfq 序列（含成交额等实时源缺失字段）。
    """
    if repos is not None:
        instrument_id = repos.instrument.get_id(asset, code)
        if instrument_id:
            rows = repos.bar.load(instrument_id, days, adjust="qfq")
            if len(rows) >= 30:
                # 展示口径按“250 个收益”记；实际多取 1 根收盘价给 canonical 波动率。
                label = METRIC_WINDOW if days == ANALYSIS_BARS else days
                return rows, f"bar_daily:qfq:{label}"
    return live_bars, f"market:live:{METRIC_WINDOW if days == ANALYSIS_BARS else days}"


def analyze(code: str, *, repos: Repos, capital: float = 100_000, fee_pct: float = 0.025,
            min_fee: float = 5.0, main_ratio: float = 0.7, init_position: float = 0.0,
            stop_loss_pct: float = 5.0) -> dict:
    asset, norm_code = _resolve_asset_and_code(code, repos)
    quote = market.fetch_quote(norm_code, asset, repos)
    # 指标与回测必须与筛选使用同一份落库 qfq 日 K；不要用实时 bars 覆盖历史 qfq。
    # 只有 DB 不足 30 根时才回退到实时源，并在回退时写入 DB 供后续复用。
    bars, bars_source = _analysis_bars(norm_code, [], repos, ANALYSIS_BARS, asset=asset)
    if len(bars) < 30:
        live_bars = market.fetch_bars(norm_code, ANALYSIS_BARS, asset, repos=repos,
                                      prefer_live=True)
        bars, bars_source = _analysis_bars(norm_code, live_bars, repos, ANALYSIS_BARS, asset=asset)
    if len(bars) < 30:
        raise ValidationError(f"{quote.get('name') or code} 历史 K 线不足 30 个交易日，不适合做网格分析")
    data = grid_engine.analyze_grid(
        bars, quote, capital=capital, fee_pct=fee_pct, min_fee=min_fee,
        main_ratio=main_ratio, init_position=init_position,
        stop_loss_pct=stop_loss_pct, version="1.0.0",
    )
    price_source = _price_source(quote)
    data["as_of"] = bars[-1]["date"]
    data["source"] = quote.get("source", "")
    data["metric_sources"] = {
        # 实时快照：价格 / 涨跌幅（与收盘价指标不是同一个指标）
        "price": price_source,
        "price_as_of": quote.get("ts") or None,
        "change_pct": price_source,
        # 指标与回测输入：bar_daily 前复权日 K（无 DB 时回落实时 bars）
        "bars": bars_source,
        "vol_ann": bars_source,
        "atr_pct": bars_source,
        # 历史遗留：网格间距用的简单收益年化，不用于跨页面展示
        "sigma_annual_pct": "grid-spacing:simple_return243",
        "as_of": bars[-1]["date"],
    }
    return data


def sweep(code: str, *, repos: Repos, capital: float = 100_000, fee_pct: float = 0.025,
          min_fee: float = 5.0, history_days: int = 250, calib_days: int = 120,
          test_days: int = 60, step: int = 60,
          gap_scales: list[float] | None = None,
          stop_losses: list[float] | None = None,
          init_positions: list[float] | None = None,
          metric: str = "plateau_score") -> dict:
    gap_scales = gap_scales or [0.8, 0.9, 1.0, 1.1, 1.2]
    stop_losses = stop_losses or [0.0, 3.0, 5.0, 8.0]
    init_positions = init_positions or [0.0]
    asset, norm_code = _resolve_asset_and_code(code, repos)
    quote = market.fetch_quote(norm_code, asset, repos)
    # 与单票分析相同：优先使用落库 qfq，避免扫描时反复覆盖历史 qfq。
    bars, _bars_source = _analysis_bars(norm_code, [], repos, history_days, asset=asset)
    if len(bars) < calib_days + test_days:
        live_bars = market.fetch_bars(norm_code, history_days, asset, repos=repos,
                                      prefer_live=True)
        bars, _bars_source = _analysis_bars(norm_code, live_bars, repos, history_days, asset=asset)
    if len(bars) < calib_days + test_days:
        raise ValidationError(f"历史数据不足：需要 {calib_days + test_days} 条，实际 {len(bars)} 条")

    windows = []
    start = calib_days
    while start + test_days <= len(bars):
        windows.append((start, start + test_days))
        start += step
    if not windows:
        raise ValidationError("没有可用的 walk-forward 窗口，请增加历史数据或减小窗口")

    calib_cache: dict[int, tuple[list[dict], list[float], float]] = {}
    test_cache: dict[tuple[int, int], list[dict]] = {}
    for calib_end, test_end in windows:
        if calib_end not in calib_cache:
            cb = bars[:calib_end]
            calib_cache[calib_end] = (cb, [b["close"] for b in cb], cb[-1]["close"])
        if (calib_end, test_end) not in test_cache:
            test_cache[(calib_end, test_end)] = bars[calib_end:test_end]
    grid_cache: dict[tuple[int, float], Any] = {}

    cells: list[list[float | None]] = []
    best: dict | None = None
    for stop in stop_losses:
        row: list[float | None] = []
        for gap in gap_scales:
            rets: list[float] = []
            drawdowns: list[float] = []
            for calib_end, test_end in windows:
                gkey = (calib_end, gap)
                if gkey not in grid_cache:
                    calib, hist_closes, base_price = calib_cache[calib_end]
                    try:
                        main, _aux, _axis, _vol = grid_engine.build_grids(
                            calib, base_price, capital, True, 1.0, 0.05,
                            fee_pct, min_fee, history_closes=hist_closes,
                            gap_scale=gap,
                        )
                        grid_cache[gkey] = main
                    except Exception:  # noqa: BLE001 - 单窗口失败不拖垮整张图
                        grid_cache[gkey] = None
                main = grid_cache[gkey]
                if main is None:
                    continue
                test = test_cache[(calib_end, test_end)]
                for init_pos in init_positions:
                    try:
                        bt = grid_engine.run_backtest(test, main, fee_pct, min_fee,
                                                      init_pos, stop)
                        rets.append(float(bt.get("return_pct") or 0.0))
                        drawdowns.append(float(bt.get("max_drawdown_pct") or 0.0))
                    except Exception:  # noqa: BLE001 - 单窗口失败不拖垮整张图
                        continue
            if not rets:
                row.append(None)
                continue
            mean = statistics.fmean(rets)
            sd = statistics.pstdev(rets) if len(rets) > 1 else 0.0
            value = {
                "plateau_score": mean - sd,
                "mean_return_pct": mean,
                "compounded_return_pct": mean,
                "worst_return_pct": min(rets),
                "max_drawdown_pct": statistics.fmean(drawdowns) if drawdowns else 0.0,
            }.get(metric, mean - sd)
            row.append(round(value, 4))
            if best is None or value > best["value"]:
                best = {"gap_scale": gap, "stop_loss_pct": stop, "value": round(value, 4),
                        "mean_return_pct": round(mean, 4), "windows": len(rets)}
        cells.append(row)

    return {
        "code": quote.get("code") or code,
        "name": quote.get("name") or code,
        "x_values": gap_scales,
        "y_values": stop_losses,
        "cells": cells,
        "metric": metric,
        "windows": len(windows),
        "best": best,
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
    }