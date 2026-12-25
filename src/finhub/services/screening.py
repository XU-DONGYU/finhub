"""全市场筛选用例：读取 DB 日 K → 指标 → 硬过滤/打分 → 激活新 run。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime
import io
import logging
import math
import os
import sqlite3
import threading
import time
from typing import Iterable

from ..core import indicators_stats, metrics_canonical, screen_config, screen_rules
from ..db.repositories import BarRepository, Repos, now_iso
from ..errors import DataUnavailableError, NotFoundError, ValidationError

log = logging.getLogger(__name__)

_SCREEN_EXECUTOR_LOCK = threading.Lock()
_SCREEN_EXECUTOR: ThreadPoolExecutor | None = None


def _get_screen_executor() -> ThreadPoolExecutor:
    """Bounded worker pool for GIL-free C99 screening metrics."""
    global _SCREEN_EXECUTOR
    if _SCREEN_EXECUTOR is None:
        with _SCREEN_EXECUTOR_LOCK:
            if _SCREEN_EXECUTOR is None:
                workers = min(8, os.cpu_count() or 4)
                _SCREEN_EXECUTOR = ThreadPoolExecutor(
                    max_workers=workers, thread_name_prefix="finhub-screen"
                )
    return _SCREEN_EXECUTOR

ASSETS = screen_config.ASSETS

# 筛选从 bar_daily 读取的日 K 根数上限（与 BarRepository.stream_by_asset 一致）
SCREEN_BARS = 750


def _parse_iso_sort_key(stamp: str) -> tuple[int, float | str]:
    """生成时间戳排序键；优先按真实 UTC 时间戳比较，无法解析时退回原字符串。"""
    try:
        parsed = datetime.fromisoformat(stamp)
    except ValueError:
        return (0, stamp)
    if parsed.tzinfo is not None:
        return (1, parsed.timestamp())
    return (0, stamp)


def _pick_latest_timestamp(*stamps: str | None) -> str | None:
    """从多个非空时间字符串中选取最新时间；时间相同时保留靠前参数。"""
    candidates = [str(s).strip() for s in stamps if str(s or "").strip()]
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    best = candidates[0]
    best_key = _parse_iso_sort_key(best)
    for cand in candidates[1:]:
        cand_key = _parse_iso_sort_key(cand)
        if cand_key[0] == best_key[0]:
            if cand_key[1] > best_key[1]:
                best, best_key = cand, cand_key
        elif cand > best:
            best, best_key = cand, cand_key
    return best


def last_screen_run_at(repos: Repos) -> str | None:
    """返回最近一次筛选运行的时间戳，供 ``/health`` 与周报共用。

    这是 ``/health.last_screen_run`` 与 ``digest.screen_has_run`` 的唯一口径实现，
    调用方不得再各自重写，避免两处语义漂移。口径：

    - 同时读取最近一次成功的 ``screen`` 任务（``job_run``）与最新 ``screen_run``
      （已结束用 ``finished_at``，运行中用 ``started_at``），取时间较新者；时间相同时
      优先 ``job_run``，避免网页手动任务早于 CLI 定时任务时遮蔽最新筛选时间；
    - 空库（两者皆无）返回 ``None``；
    - 运行中或失败但已结束的 run 都算「已执行过筛选」，因此返回非空时间戳；
    - 成功任务缺少 ``finished_at`` 的脏数据按未执行处理（与历史 ``/health`` 行为
      保持一致），且不会回退到 ``screen_run``；
    - 未迁移旧库缺 ``screen_run`` / ``job_run`` 表，或 run 的 ``started_at`` /
      ``finished_at`` 都为空时降级为 ``None``（按「尚未执行筛选」处理），不让
      周报/健康检查整体失败。
    """
    try:
        last_job = repos.ops.last_success("screen")
    except sqlite3.Error:
        last_job = None
    if last_job and not str(last_job.get("finished_at") or "").strip():
        return None
    job_ts = str((last_job or {}).get("finished_at") or "").strip() or None

    try:
        run = repos.screen.latest_run()
    except sqlite3.Error:
        run = None
    run_ts: str | None = None
    if run:
        stamp = run.get("finished_at") or run.get("started_at")
        if str(stamp or "").strip():
            run_ts = str(stamp).strip()
    return _pick_latest_timestamp(job_ts, run_ts)


def screen_has_run(repos: Repos) -> bool:
    """是否已有筛选运行；与 ``/health.last_screen_run`` 同源，空库为 ``False``。"""
    return bool(last_screen_run_at(repos))


def _canonical_metric_values(rows) -> dict[str, float]:
    """用 canonical 定义重算跨页面指标（DB 存小数比例，API 层再转百分数）。

    筛选原本就在用对数收益 250 日 / 年化 242 的口径；这里改为直接调用
    :mod:`finhub.core.metrics_canonical`，与网格分析共用同一份公式实现。
    """
    closes: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    for row in rows:
        try:
            close = float(row["close"])
        except (TypeError, ValueError):
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        try:
            high = float(row["high"])
        except (TypeError, ValueError):
            high = close
        try:
            low = float(row["low"])
        except (TypeError, ValueError):
            low = close
        closes.append(close)
        highs.append(high if math.isfinite(high) else close)
        lows.append(low if math.isfinite(low) else close)
    if len(closes) < 2:
        return {}
    values = {
        "vol_ann": metrics_canonical.annualized_vol(closes),
        "atr": metrics_canonical.wilder_atr(highs, lows, closes),
        "atr_pct": metrics_canonical.atr_fraction(highs, lows, closes),
        "change_pct": metrics_canonical.change_fraction(closes),
    }
    return {key: value for key, value in values.items() if value is not None}


def _merge_item(info: dict, metrics: dict) -> dict:
    item = {
        "instrument_id": int(info["id"]),
        "symbol_id": int(info["id"]),
        "asset": info["asset"],
        "code": info["code"],
        "name": info["name"],
        "exchange": info.get("exchange"),
        "listing_date": info.get("listing_date"),
        "sector": info.get("sector"),
    }
    for k, v in metrics.items():
        if k not in ("asset",):
            item[k] = v
    return item


def _stock_context(repos: Repos) -> dict[str, dict]:
    by_code: dict[str, dict] = {}
    metrics = repos.metric.all_by_asset("stock")
    infos = {int(x["id"]): x for x in repos.instrument.list_by_asset("stock")}
    for iid, m in metrics.items():
        info = infos.get(iid)
        if info:
            by_code[info["code"]] = {"name": info["name"], **m}
    return by_code


def _compute_tuple_chunk(
    chunk: list[tuple[int, dict, float | None, float, list[tuple]]],
    asset: str,
    cal_for_asset: list[str] | None,
    cal_sorted: bool,
) -> list[tuple[int, dict, dict]]:
    out: list[tuple[int, dict, dict]] = []
    for iid, info, turnover, limit_pct, raw_rows in chunk:
        try:
            metrics = indicators_stats.compute_metrics_from_tuples(
                raw_rows,
                asset=asset,
                limit_pct=limit_pct,
                calendar_dates=cal_for_asset,
                turnover=turnover,
                canonical_override=True,
                cal_is_sorted=cal_sorted,
            )
        except Exception:  # noqa: BLE001 - 单只失败不中断
            log.exception("metrics failed %s %s", asset, info["code"])
            continue
        if metrics:
            out.append((iid, info, metrics))
    return out


def _flush_tuple_batch(
    batch: list[tuple[int, dict, float | None, float, list[tuple]]],
    asset: str,
    cal_for_asset: list[str] | None,
    cal_sorted: bool,
    items: list[dict],
    metric_rows: list[dict],
) -> None:
    if not batch:
        return
    if len(batch) < 8:
        results = _compute_tuple_chunk(batch, asset, cal_for_asset, cal_sorted)
    else:
        executor = _get_screen_executor()
        n_workers = min(len(batch), min(8, os.cpu_count() or 4))
        step = (len(batch) + n_workers - 1) // n_workers
        futures = [
            executor.submit(
                _compute_tuple_chunk,
                batch[i : i + step],
                asset,
                cal_for_asset,
                cal_sorted,
            )
            for i in range(0, len(batch), step)
        ]
        results = []
        for fut in futures:
            results.extend(fut.result())
    for iid, info, metrics in results:
        items.append(_merge_item(info, metrics))
        metric_rows.append({"instrument_id": iid, "asset": asset, **metrics})


def run_screen(repos: Repos, *, assets: Iterable[str] | None = None,
               trigger: str = "manual") -> dict:
    chosen = [a for a in (assets or ASSETS) if a in ASSETS]
    if not chosen:
        raise DataUnavailableError("没有可筛选的资产类别")
    calendar = repos.track.calendar()
    cal_list = list(calendar) if calendar else None
    cal_sorted = bool(cal_list) and all(
        cal_list[i] <= cal_list[i + 1] for i in range(len(cal_list) - 1)
    )
    use_fast_tuples = (
        type(repos.bar).stream_by_asset is BarRepository.stream_by_asset
        and hasattr(repos.bar, "stream_tuples_by_asset")
        and getattr(indicators_stats, "compute_metrics", None)
        is getattr(indicators_stats, "_ORIG_COMPUTE_METRICS", None)
    )
    if use_fast_tuples:
        indicators_stats._rw_calibration(
            screen_config.VOL_WINDOW, screen_config.HURST_LAGS
        )
    run_id = repos.screen.start_run(trigger)
    stats: dict[str, dict] = {}
    data_as_of: str | None = None
    started = time.perf_counter()
    try:
        stock_by_code = _stock_context(repos)
        for asset in chosen:
            t0 = time.perf_counter()
            infos = repos.instrument.list_by_asset(asset)
            info_by_id = {int(x["id"]): x for x in infos}
            items: list[dict] = []
            metric_rows: list[dict] = []
            min_days = 60 if asset == "cb" else 250
            adjust = "none" if asset == "cb" else "qfq"
            cal_for_asset = cal_list if asset != "us_etf" else None
            if use_fast_tuples:
                batch: list[tuple[int, dict, float | None, float, list[tuple]]] = []
                for iid, raw_rows in repos.bar.stream_tuples_by_asset(
                    asset, min_days=min_days, limit_days=750, adjust=adjust
                ):
                    info = info_by_id.get(iid)
                    if not info:
                        continue
                    extra = info.get("extra") or {}
                    turnover = extra.get("turnover") if isinstance(extra, dict) else None
                    limit_pct = screen_config.infer_limit_pct(
                        asset, info.get("code", ""), info.get("name", ""),
                    )
                    batch.append((iid, info, turnover, limit_pct, raw_rows))
                    if len(batch) >= 256:
                        _flush_tuple_batch(
                            batch, asset, cal_for_asset, cal_sorted, items, metric_rows
                        )
                        batch.clear()
                _flush_tuple_batch(
                    batch, asset, cal_for_asset, cal_sorted, items, metric_rows
                )
            else:
                for iid, rows in repos.bar.stream_by_asset(asset, min_days=min_days,
                                                           limit_days=750, adjust=adjust):
                    info = info_by_id.get(iid)
                    if not info:
                        continue
                    extra = info.get("extra") or {}
                    turnover = extra.get("turnover") if isinstance(extra, dict) else None
                    limit_pct = screen_config.infer_limit_pct(
                        asset, info.get("code", ""), info.get("name", ""),
                    )
                    try:
                        metrics = indicators_stats.compute_metrics(
                            rows, asset=asset, limit_pct=limit_pct,
                            calendar_dates=cal_for_asset,
                            turnover=turnover)
                    except Exception:  # noqa: BLE001 - 单只失败不中断
                        log.exception("metrics failed %s %s", asset, info["code"])
                        continue
                    if not metrics:
                        continue
                    # 跨页面指标统一走 canonical（对数收益 250 日 × sqrt(242)；Wilder ATR(14)%；
                    # change = close/prev_close-1），DB 仍存小数比例，由 ScreenRepository._item 转百分数。
                    metrics.update(_canonical_metric_values(rows))
                    item = _merge_item(info, metrics)
                    items.append(item)
                    metric_rows.append({"instrument_id": iid, "asset": asset, **metrics})
            if asset == "cb":
                profiles = repos.screen.cb_profiles()
                for item in items:
                    prof = profiles.get(item["instrument_id"])
                    if not prof:
                        continue
                    item["_cb"] = prof
                    for k, v in prof.items():
                        if k not in ("instrument_id",):
                            item[k] = v
                    stock = stock_by_code.get(str(item.get("stock_code") or ""))
                    if stock:
                        item["_stock_metrics"] = stock
            screen_rules.evaluate_pool(asset, items)
            if metric_rows:
                repos.metric.upsert_many(metric_rows)
            if items:
                repos.screen.save_results(run_id, asset, items)
            as_of = max((it.get("as_of") for it in items if it.get("as_of")), default=None)
            passed = sum(1 for it in items if it.get("passed"))
            stats[asset] = {
                "label": screen_config.ASSET_LABELS[asset],
                "total": len(items),
                "passed": passed,
                "scored": sum(1 for it in items if it.get("score") is not None),
                "as_of": as_of,
                "elapsed_sec": round(time.perf_counter() - t0, 1),
            }
            if as_of and (not data_as_of or as_of > data_as_of):
                data_as_of = as_of
        repos.screen.finish_run(run_id, "success", stats=stats, data_as_of=data_as_of)
        repos.screen.activate(run_id, chosen,
                              {a: (stats.get(a) or {}).get("as_of") for a in chosen})
        try:
            repos.screen.prune_runs(keep=20)
        except Exception:  # noqa: BLE001 - 清理失败不影响本次结果
            log.exception("prune screen runs failed")
        repos.ops.set_meta("last_screen_run", now_iso())
        repos.ops.set_meta("last_screen_stats", stats)
        return {"run_id": run_id, "status": "success", "stats": stats, "data_as_of": data_as_of,
                "elapsed_sec": round(time.perf_counter() - started, 1)}
    except Exception as exc:
        repos.screen.finish_run(run_id, "failed", stats=stats, message=str(exc)[:500],
                                data_as_of=data_as_of)
        raise


def validate_asset(asset: str) -> str:
    if asset not in screen_config.ASSETS:
        raise ValidationError(f"asset 必须是 {screen_config.ASSETS} 之一")
    return asset


def _validate_waterline(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned not in ("low", "not_high"):
        raise ValidationError("价格水位筛选仅支持 low 或 not_high")
    return cleaned


def asset_stats(repos: Repos) -> list[dict]:
    out = []
    for asset in ASSETS:
        stat = repos.screen.asset_stats(asset)
        stat["label"] = screen_config.ASSET_LABELS[asset]
        out.append(stat)
    return out


def assets_overview(repos: Repos) -> dict:
    run = repos.screen.latest_run() or {}
    states = [repos.screen.state(a) for a in screen_config.ASSETS]
    as_of = max((s.get("as_of") for s in states if s and s.get("as_of")), default=None)
    return {
        "run_id": run.get("id"),
        "has_run": screen_has_run(repos),
        "as_of": as_of,
        "assets": asset_stats(repos),
    }


def list_items_payload(
    repos: Repos,
    asset: str,
    *,
    only_pass: bool = True,
    q: str = "",
    sort: str = "score",
    order: str = "desc",
    page: int = 1,
    page_size: int = 50,
    min_score: float | None = None,
    waterline: str | None = None,
) -> dict:
    asset = validate_asset(asset)
    wl = _validate_waterline(waterline)
    total, rows = repos.screen.list_items(
        asset,
        only_pass=only_pass,
        q=q,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
        min_score=min_score,
        waterline=wl,
    )
    state = repos.screen.state(asset) or {}
    return {
        "asset": asset,
        "label": screen_config.ASSET_LABELS[asset],
        "run_id": state.get("run_id"),
        "has_run": screen_has_run(repos),
        "as_of": state.get("as_of"),
        "items": rows,
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": (total + page_size - 1) // page_size if page_size else 0,
    }


def export_items_csv(
    repos: Repos,
    asset: str,
    *,
    only_pass: bool = True,
    q: str = "",
    sort: str = "score",
    order: str = "desc",
    limit: int = 5000,
) -> tuple[str, str]:
    asset = validate_asset(asset)
    items = repos.screen.export_items(
        asset, only_pass=only_pass, q=q, sort=sort, order=order, limit=limit
    )
    fields = [
        "asset", "code", "name", "passed", "score", "grade", "as_of", "close",
        "change_pct", "vol_ann", "atr_pct", "amp20", "adf_p", "hurst", "half_life",
        "adx", "ch_width", "crossings", "slope_ann", "avg_amount", "turnover",
        "limit_ratio", "suspend_ratio",
    ]
    if asset == "cb":
        fields += [
            "cb_price", "premium_rate", "pure_bond_value", "pure_bond_premium",
            "double_low", "remain_years", "issue_scale", "rating", "redeem_days",
            "redeem_need", "ytm",
        ]
    fields += ["plan", "flags"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(fields)
    for it in items:
        writer.writerow([it.get(f) for f in fields])
    as_of = items[0].get("as_of") if items else "export"
    filename = f"finhub_screener_{asset}_{as_of}.csv"
    return "\ufeff" + buf.getvalue(), filename


def _atr_band(bars: list[dict]) -> tuple[list[float | None], list[float | None]]:
    import math
    import numpy as np
    if not bars:
        return [], []
    high = np.array([b["high"] for b in bars], dtype=float)
    low = np.array([b["low"] for b in bars], dtype=float)
    close = np.array([b["close"] for b in bars], dtype=float)
    atr = indicators_stats.atr_series(high, low, close)
    upper = [round(float(c + a), 4) if math.isfinite(a) else None for c, a in zip(close, atr)]
    lower = [round(float(c - a), 4) if math.isfinite(a) else None for c, a in zip(close, atr)]
    return upper, lower


def detail(repos: Repos, asset: str, code: str) -> dict:
    item = repos.screen.detail(asset, code)
    if not item:
        raise NotFoundError("未找到该标的，可能未进入本轮筛选")
    iid = repos.instrument.get_id(asset, code)
    adjust = "none" if asset == "cb" else "qfq"
    bars = repos.bar.load(iid, 330, adjust=adjust) if iid else []
    dates = [b["date"] for b in bars]
    close = [round(float(b["close"]), 4) if b["close"] is not None else None for b in bars]
    amount = [b.get("amount") for b in bars]
    ma60: list[float | None] = []
    for i in range(len(close)):
        if i < 59:
            ma60.append(None)
        else:
            window = [c for c in close[i - 59:i + 1] if c is not None]
            ma60.append(round(sum(window) / len(window), 4) if len(window) == 60 else None)
    upper, lower = _atr_band(bars)
    keep = 250
    checks = item.get("checks") or []
    metric_source = f"bar_daily:{adjust}:{SCREEN_BARS}"
    return {
        "item": item,
        "checks": checks,
        "score_detail": item.get("score_detail") or {},
        "plan": item.get("plan") or {},
        "series": {
            "dates": dates[-keep:], "close": close[-keep:], "ma60": ma60[-keep:],
            "amount": amount[-keep:], "atr_upper": upper[-keep:], "atr_lower": lower[-keep:],
        },
        "metric_sources": {
            # 筛选所有指标（含价格/涨跌幅）都来自落库后的 qfq 日 K 收盘序列，不是实时快照
            "price": metric_source,
            "change_pct": metric_source,
            "vol_ann": metric_source,
            "atr_pct": metric_source,
            "amp20": metric_source,
            "ch_width": metric_source,
            "slope_ann": metric_source,
            "as_of": item.get("as_of"),
        },
        "metric_units": {
            "change_pct": "percent",
            "vol_ann": "percent",
            "atr_pct": "percent",
            "amp20": "percent",
            "ch_width": "percent",
            "slope_ann": "percent",
        },
        "notes": [
            "股票/ETF 用前复权日 K；可转债用不复权价；指标窗口为最近 250 个交易日。",
            "年化波动率 = 近 250 日对数收益标准差 × sqrt(242)；ATR(14)% = Wilder ATR / 收盘价 × 100。",
            "ADF p 值为近似值（按 MacKinnon 常用临界值分段插值）；Hurst 用 R/S 简化法并做随机游走校正。",
            "网格参数为区间/格距建议，不构成投资建议；实盘前请自测。",
        ],
    }
