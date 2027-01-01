"""Stage-1 finhub funnel orchestration for the weekly Juejin backtest pipeline.

Strict boundary:
- Calls ``backtest5m`` one-way (never modifies or imports back from ``backtest5m``).
- Never aborts the whole batch if a single symbol fails 5m fetch or backtest.
- Applies 3-tier fallback for Stage-1 60-day backtests:
  ``5m_60d`` (>= 2,400 bars) -> ``5m_available`` (>= 1,000 bars) -> ``daily_60d``.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from ..backtest5m import data as bt5m_data
from ..backtest5m import engine as bt5m_engine
from ..backtest5m import grid as bt5m_grid
from ..backtest5m import metrics as bt5m_metrics
from ..backtest5m import service as bt5m_service
from ..config import get_settings
from ..core import indicators_stats, screen_config
from ..db.repositories import Repos, now_iso
from ..sources.intraday import IntradayRepository
from . import notify

log = logging.getLogger(__name__)

DEFAULT_FUNNEL_ASSETS: tuple[str, ...] = ("stock", "etf", "cb")
T0_ETF_PREFIXES: tuple[str, ...] = ("511", "513", "518")
T0_ETF_CODES: frozenset[str] = frozenset(
    {
        "159920",
        "159934",
        "159937",
        "159941",
        "159605",
        "159607",
        "159612",
        "159632",
        "159655",
        "159740",
        "159792",
    }
)
TIER1_MIN_5M_BARS = 2400
TIER2_MIN_5M_BARS = 1000
DAILY_FALLBACK_MIN_CONTEXT = 20
BENCHMARK_CODE = "000300"
SIM_STALE_HOURS = 36.0


def current_batch_id(today: date | None = None) -> str:
    d = today or date.today()
    iso_year, iso_week, _ = d.isocalendar()
    return f"{iso_year}-W{iso_week:02d}"


def _safe_float(val: Any, default: float | None = None) -> float | None:
    if val is None or isinstance(val, bool):
        return default
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    return num if math.isfinite(num) else default


def _safe_int(val: Any) -> int | None:
    num = _safe_float(val)
    return int(round(num)) if num is not None else None


def _round_opt(val: float | None, digits: int) -> float | None:
    return round(val, digits) if val is not None else None


def build_symbol_profile(
    item: dict[str, Any],
    aux: dict[str, Any],
    asset: str,
    code: str,
) -> dict[str, Any]:
    """Build a deterministic per-symbol profile from screened metrics and 180d aux stats."""
    norm_asset = str(asset or "").strip().lower()
    clean_code = str(code or "").strip()

    vol_ann = _safe_float(item.get("vol_ann"))
    atr_pct = _safe_float(item.get("atr_pct"))
    hurst = _safe_float(item.get("hurst"))
    adf_p = _safe_float(item.get("adf_p"))
    half_life = _safe_float(item.get("half_life"))
    adx = _safe_float(item.get("adx"))
    if adx is None:
        adx = _safe_float(aux.get("adx_14"))
    slope_ann = _safe_float(item.get("slope_ann"))
    ch_width = _safe_float(item.get("ch_width"))
    crossings = _safe_int(item.get("crossings"))
    avg_amount = _safe_float(item.get("avg_amount"))
    turnover = _safe_float(item.get("turnover"))
    mdd_180d_pct = _safe_float(aux.get("mdd_180d_pct"))

    cb_price: float | None = None
    double_low: float | None = None
    premium_rate: float | None = None
    redeem_days: int | None = None
    redeem_need: int | None = None
    ytm: float | None = None
    if norm_asset == "cb":
        cb_price = _safe_float(item.get("cb_price"))
        if cb_price is None:
            cb_price = _safe_float(item.get("close"))
        double_low = _safe_float(item.get("double_low"))
        premium_rate = _safe_float(item.get("premium_rate"))
        redeem_days = _safe_int(item.get("redeem_days"))
        redeem_need = _safe_int(item.get("redeem_need"))
        ytm = _safe_float(item.get("ytm"))

    if (
        (atr_pct is not None and atr_pct >= 3.0)
        or (vol_ann is not None and vol_ann >= 35.0)
        or (mdd_180d_pct is not None and mdd_180d_pct >= 22.0)
    ):
        vol_regime = "high_vol"
    elif (atr_pct is not None and atr_pct <= 1.6) or (vol_ann is not None and vol_ann <= 18.0):
        vol_regime = "low_vol"
    else:
        vol_regime = "mid_vol"

    if hurst is not None and hurst < 0.45 and (adx is None or adx < 22.0):
        structure_regime = "strong_mean_revert"
    elif (
        (adx is not None and adx >= 24.0)
        or (slope_ann is not None and abs(slope_ann) >= 12.0)
        or (hurst is not None and hurst >= 0.54)
    ):
        structure_regime = "trend_drift"
    else:
        structure_regime = "range_bound"

    t0_capable = norm_asset == "cb" or (
        norm_asset == "etf"
        and (clean_code.startswith(T0_ETF_PREFIXES) or clean_code in T0_ETF_CODES)
    )

    cb_tier: str | None = None
    if norm_asset == "cb":
        if (cb_price is not None and cb_price >= 120.0) or (
            redeem_days is not None and redeem_days >= 5
        ):
            cb_tier = "high_price_guard"
        elif double_low is not None and double_low <= 125.0 and (
            cb_price is None or cb_price <= 115.0
        ):
            cb_tier = "double_low"
        else:
            cb_tier = "balanced"

    vol_label = {"high_vol": "高波动", "low_vol": "低波动", "mid_vol": "中波动"}[vol_regime]
    structure_label = {
        "strong_mean_revert": "强均值回归",
        "trend_drift": "趋势漂移",
        "range_bound": "区间震荡",
    }[structure_regime]
    traits: list[str] = [vol_label, structure_label]
    if cb_tier == "high_price_guard":
        traits.append("高价强赎防御")
    elif cb_tier == "double_low":
        traits.append("双低债底")
    elif cb_tier == "balanced":
        traits.append("均衡转债")
    traits.append("T+0" if t0_capable else "T+1")

    profile: dict[str, Any] = {
        "vol_regime": vol_regime,
        "structure_regime": structure_regime,
        "t0_capable": t0_capable,
        "cb_tier": cb_tier,
        "traits": traits,
        "vol_ann": _round_opt(vol_ann, 2),
        "atr_pct": _round_opt(atr_pct, 2),
        "hurst": _round_opt(hurst, 4),
        "adf_p": _round_opt(adf_p, 4),
        "half_life": _round_opt(half_life, 2),
        "adx": _round_opt(adx, 2),
        "slope_ann": _round_opt(slope_ann, 2),
        "ch_width": _round_opt(ch_width, 2),
        "crossings": crossings,
        "avg_amount": _round_opt(avg_amount, 2),
        "turnover": _round_opt(turnover, 4),
        "mdd_180d_pct": _round_opt(mdd_180d_pct, 2),
    }
    if norm_asset == "cb":
        profile.update(
            {
                "cb_price": _round_opt(cb_price, 3),
                "double_low": _round_opt(double_low, 2),
                "premium_rate": _round_opt(premium_rate, 4),
                "redeem_days": redeem_days,
                "redeem_need": redeem_need,
                "ytm": _round_opt(ytm, 4),
            }
        )
    return profile


def _normalize_daily_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows or []:
        day = str(r.get("date") or r.get("trading_day") or "")[:10]
        if not day:
            continue
        close = _safe_float(r.get("close"))
        if close is None or close <= 0:
            continue
        opn = _safe_float(r.get("open"), close) or close
        high = _safe_float(r.get("high"), max(opn, close)) or max(opn, close)
        low = _safe_float(r.get("low"), min(opn, close)) or min(opn, close)
        if high < low:
            high, low = low, high
        vol = _safe_float(r.get("volume"), 0.0) or 0.0
        out.append(
            {
                "date": day,
                "timestamp": day,
                "trading_day": day,
                "open": opn,
                "high": high,
                "low": low,
                "close": close,
                "volume": vol,
            }
        )
    out.sort(key=lambda x: x["trading_day"])
    return out


def _compute_aux_180d(daily_rows: list[dict[str, Any]]) -> dict[str, Any]:
    if not daily_rows:
        return {
            "last_date": None,
            "last_close": None,
            "mdd_180d_pct": None,
            "adx_14": None,
        }
    tail = daily_rows[-180:]
    closes = [float(x["close"]) for x in tail]
    highs = [float(x["high"]) for x in tail]
    lows = [float(x["low"]) for x in tail]
    peak = closes[0]
    max_dd = 0.0
    for c in closes:
        if c > peak:
            peak = c
        if peak > 0:
            dd = (peak - c) / peak * 100.0
            if dd > max_dd:
                max_dd = dd
    adx_val: float | None = None
    if len(tail) >= 35:
        try:
            computed = indicators_stats.adx(highs, lows, closes, 14)
            adx_val = _safe_float(computed)
        except Exception:  # noqa: BLE001 - 副指标异常不阻断主流程
            adx_val = None
    return {
        "last_date": tail[-1]["trading_day"],
        "last_close": round(tail[-1]["close"], 4),
        "mdd_180d_pct": round(max_dd, 2),
        "adx_14": round(adx_val, 2) if adx_val is not None else None,
    }


def _stage1_score(
    *,
    annual_pct: float,
    calmar: float,
    mdd_pct: float,
    trade_count: int,
    stop_triggered: bool,
    screen_score: float,
) -> float:
    base = 0.45 * max(-40.0, min(80.0, annual_pct))
    base += 10.0 * max(-2.0, min(5.0, calmar))
    base -= 0.8 * max(0.0, mdd_pct)
    base += 0.25 * max(0.0, min(100.0, screen_score))
    if trade_count < 2:
        base -= 18.0
    if stop_triggered:
        base -= 12.0
    return round(base, 2)


def _run_daily_fallback(
    code: str,
    daily_rows: list[dict[str, Any]],
    *,
    capital: float,
    coarse_days: int,
    k: float = 0.7,
    stop_loss_pct: float = 5.0,
) -> dict[str, Any]:
    if len(daily_rows) < DAILY_FALLBACK_MIN_CONTEXT + 10:
        raise ValueError(
            f"日线仅 {len(daily_rows)} 根，不足以执行 60 日兜底回测"
        )
    window = daily_rows[-coarse_days:]
    start_day = window[0]["trading_day"]
    context_bars = [b for b in daily_rows if b["trading_day"] < start_day]
    if len(context_bars) < DAILY_FALLBACK_MIN_CONTEXT:
        split = max(DAILY_FALLBACK_MIN_CONTEXT, len(daily_rows) - max(20, len(daily_rows) // 3))
        context_bars = daily_rows[:split]
        window = daily_rows[split:]
    rules = bt5m_service.resolve_trade_rules(code)
    stamp_tax_rate = float(rules.get("stamp_tax_rate") if rules.get("stamp_tax_rate") is not None else float(rules.get("stamp_tax_pct") or 0.0) / 100.0)
    transfer_fee_pct = float(rules.get("transfer_fee_pct") or 0.0)
    grid_dict = bt5m_grid.build_grid(
        context_bars[-250:],
        capital=capital,
        k=k,
        fee_pct=0.025,
        min_fee=5.0,
        slippage_pct=0.05,
        min_daily_bars=DAILY_FALLBACK_MIN_CONTEXT,
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
        tick_size=float(rules["tick_size"]),
        lot_size=int(rules["lot_size"]),
    )
    if grid_dict["shares_per_grid"] <= 0:
        raise ValueError("资金不足一手，无法构建兜底日线网格")
    res = bt5m_engine.run_backtest(
        window,
        grid_dict,
        fee_pct=0.025,
        min_fee=5.0,
        init_position_pct=0.0,
        stop_loss_pct=stop_loss_pct,
        slippage_pct=0.05,
        max_positions=8,
        price_limit_pct=float(rules["price_limit_pct"]),
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
        t_plus=int(rules["t_plus"]),
        record_trades=False,
        daily_equity_only=True,
        auto_base_from_price=True,
    )
    m = bt5m_metrics.compute_metrics(res, float(grid_dict["capital"]))
    return {
        "granularity": "daily_60d",
        "bars_used": len(window),
        "trading_days": int(res.get("trading_days") or len(window)),
        "start": window[0]["trading_day"],
        "end": window[-1]["trading_day"],
        "return_pct": round(float(m.get("total_return_pct") or 0.0), 2),
        "annual_pct": round(float(m.get("total_annual_pct") or 0.0), 2),
        "mdd_pct": round(float(m.get("max_drawdown_pct") or 0.0), 2),
        "calmar": round(float(m.get("calmar") or 0.0), 2),
        "sharpe": round(float(m.get("sharpe") or 0.0), 2),
        "trade_count": int(m.get("trade_count") or 0),
        "stop_triggered": bool(res.get("stop_triggered")),
        "grid_lower": grid_dict.get("lower"),
        "grid_upper": grid_dict.get("upper"),
        "gap_pct": grid_dict.get("gap_pct"),
    }


def _run_stage1_backtest_for_symbol(
    code: str,
    daily_rows: list[dict[str, Any]],
    *,
    capital: float,
    coarse_days: int,
    ensure_5m: bool,
    intraday_repo: IntradayRepository | None,
) -> tuple[dict[str, Any], str | None]:
    warning: str | None = None
    norm_5m_code: str | None = None
    try:
        norm_5m_code = bt5m_data.normalize_code(code)
    except Exception as exc:  # noqa: BLE001 - 北交所等不支持 5m 的标的走日线兜底
        warning = f"代码不支持 5m 缓存（{exc}），已降级为日线 60 日"

    if norm_5m_code and ensure_5m and intraday_repo is not None:
        today = date.today()
        start_5m = (today - timedelta(days=int(coarse_days * 2.2) + 30)).isoformat()
        start_daily = (today - timedelta(days=400)).isoformat()
        try:
            # IntradayRepository.ensure_symbol expects raw code (e.g. "601916"), not dot-prefixed "sh.601916".
            intraday_repo.ensure_symbol(code, start_5m, start_daily, today.isoformat())
        except Exception as exc:  # noqa: BLE001 - 单只补数失败允许读已有缓存或降级日线
            warning = f"5m 增量补数失败（{type(exc).__name__}），尝试本地缓存/日线兜底"

    if norm_5m_code:
        try:
            bars_5m = bt5m_data.load_bars(norm_5m_code, "5")
        except Exception:  # noqa: BLE001
            bars_5m = []
        bar_count = len(bars_5m)
        if bar_count >= TIER2_MIN_5M_BARS:
            all_days = sorted({str(b.get("trading_day") or "") for b in bars_5m if b.get("trading_day")})
            target_days = all_days[-coarse_days:] if len(all_days) >= coarse_days else all_days
            start_day = target_days[0]
            end_day = target_days[-1]
            window_bars = [b for b in bars_5m if start_day <= str(b.get("trading_day") or "") <= end_day]
            granularity = "5m_60d" if bar_count >= TIER1_MIN_5M_BARS and len(target_days) >= coarse_days else "5m_available"
            if granularity == "5m_available":
                extra = f"5m 仅 {len(window_bars)} 根 / {len(target_days)} 日，按可用区间粗筛"
                warning = f"{warning}；{extra}" if warning else extra
            try:
                res = bt5m_service.run_single(
                    norm_5m_code,
                    {
                        "capital": capital,
                        "fee": 0.025,
                        "min_fee": 5.0,
                        "k": 0.7,
                        "stop_loss_pct": 5.0,
                        "max_positions": 8,
                        "slippage_pct": 0.05,
                        "auto_base_position": True,
                        "start": start_day,
                        "end": end_day,
                    },
                )
                s = res.get("summary") or {}
                cfg = res.get("config") or {}
                return (
                    {
                        "granularity": granularity,
                        "bars_used": len(window_bars),
                        "trading_days": int(s.get("trading_days") or len(target_days)),
                        "start": start_day,
                        "end": end_day,
                        "return_pct": round(float(s.get("total_return_pct") or 0.0), 2),
                        "annual_pct": round(float(s.get("total_annual_pct") or 0.0), 2),
                        "mdd_pct": round(float(s.get("max_drawdown_pct") or 0.0), 2),
                        "calmar": round(float(s.get("calmar") or 0.0), 2),
                        "sharpe": round(float(s.get("sharpe") or 0.0), 2),
                        "trade_count": int(s.get("trade_count") or 0),
                        "stop_triggered": bool(s.get("stop_triggered")),
                        "grid_lower": cfg.get("grid_lower"),
                        "grid_upper": cfg.get("grid_upper"),
                        "gap_pct": cfg.get("gap_pct"),
                    },
                    warning,
                )
            except Exception as exc:  # noqa: BLE001 - 5m 窗前置日线不足时优雅降级
                extra = f"5m 回测失败（{exc}），降级为日线 60 日"
                warning = f"{warning}；{extra}" if warning else extra

    fb = _run_daily_fallback(code, daily_rows, capital=capital, coarse_days=coarse_days)
    return fb, warning or "本地 5m 缓存不足 1000 根，已降级为日线 60 日"


def build_weekly_batch(
    repos: Repos,
    *,
    assets: Iterable[str] = DEFAULT_FUNNEL_ASSETS,
    top_n: int | None = None,
    promote_k: int | None = None,
    max_total: int | None = None,
    coarse_days: int | None = None,
    capital: float | None = None,
    ensure_5m: bool = True,
    batch_id: str | None = None,
    sleep_seconds: float = 0.8,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Run Stage-1 screening funnel and persist a pending Juejin worker batch."""
    settings = get_settings()
    chosen_assets = [a for a in assets if a in ("stock", "etf", "cb")]
    if not chosen_assets:
        raise ValueError("至少需要选择一个资产类别（stock/etf/cb）")

    use_top_n = max(1, int(top_n if top_n is not None else settings.juejin_funnel_top_n))
    use_promote_k = max(1, int(promote_k if promote_k is not None else settings.juejin_promote_top_k))
    use_max_total = max(1, int(max_total if max_total is not None else settings.juejin_promote_max_total))
    use_coarse_days = max(20, int(coarse_days if coarse_days is not None else settings.juejin_coarse_days))
    use_capital = float(capital if capital is not None else settings.default_capital)
    bid = (batch_id or current_batch_id()).strip()

    intraday_repo: IntradayRepository | None = None
    if ensure_5m:
        try:
            intraday_repo = IntradayRepository()
        except Exception as exc:  # noqa: BLE001
            log.warning("无法初始化 IntradayRepository，将跳过联网补 5m: %s", exc)
            intraday_repo = None

    by_asset_all: dict[str, list[dict[str, Any]]] = {}
    promoted: list[dict[str, Any]] = []
    granularity_counts: dict[str, int] = {"5m_60d": 0, "5m_available": 0, "daily_60d": 0, "failed": 0}
    total_screened = 0
    errors: list[dict[str, str]] = []

    for asset in chosen_assets:
        _total, items = repos.screen.list_items(
            asset, only_pass=True, sort="score", order="desc", page=1, page_size=use_top_n
        )
        asset_evaluated: list[dict[str, Any]] = []
        for idx, item in enumerate(items[:use_top_n]):
            total_screened += 1
            code = str(item.get("code") or "").strip()
            name = str(item.get("name") or code)
            screen_score = float(_safe_float(item.get("score"), 0.0) or 0.0)
            iid = repos.instrument.get_id(asset, code)
            daily_raw = repos.bar.load(iid, days=750, adjust="qfq") if iid is not None else []
            daily_rows = _normalize_daily_rows(daily_raw)
            aux = _compute_aux_180d(daily_rows)

            if ensure_5m and idx > 0 and sleep_seconds > 0:
                time.sleep(min(5.0, sleep_seconds))

            try:
                bt_info, warning = _run_stage1_backtest_for_symbol(
                    code,
                    daily_rows,
                    capital=use_capital,
                    coarse_days=use_coarse_days,
                    ensure_5m=ensure_5m,
                    intraday_repo=intraday_repo,
                )
            except Exception as exc:  # noqa: BLE001 - 单只失败不拖垮整批
                granularity_counts["failed"] += 1
                errors.append({"asset": asset, "code": code, "error": str(exc)})
                log.warning("stage1 backtest failed for %s %s: %s", asset, code, exc)
                continue

            gran = bt_info["granularity"]
            granularity_counts[gran] = granularity_counts.get(gran, 0) + 1
            s1_score = _stage1_score(
                annual_pct=float(bt_info["annual_pct"]),
                calmar=float(bt_info["calmar"]),
                mdd_pct=float(bt_info["mdd_pct"]),
                trade_count=int(bt_info["trade_count"]),
                stop_triggered=bool(bt_info["stop_triggered"]),
                screen_score=screen_score,
            )
            plan = item.get("plan") or {}
            profile = build_symbol_profile(item, aux, asset, code)
            asset_evaluated.append(
                {
                    "code": code,
                    "asset": asset,
                    "name": name,
                    "screen_score": round(screen_score, 2),
                    "screen_grade": item.get("grade"),
                    "stage1_score": s1_score,
                    "stage1_return_pct": bt_info["return_pct"],
                    "stage1_annual_pct": bt_info["annual_pct"],
                    "stage1_mdd_pct": bt_info["mdd_pct"],
                    "stage1_calmar": bt_info["calmar"],
                    "stage1_sharpe": bt_info["sharpe"],
                    "stage1_trade_count": bt_info["trade_count"],
                    "stage1_granularity": gran,
                    "stage1_start": bt_info["start"],
                    "stage1_end": bt_info["end"],
                    "stage1_warning": warning,
                    "mdd_180d_pct": aux["mdd_180d_pct"],
                    "adx_14": aux["adx_14"],
                    "last_date": aux["last_date"],
                    "last_close": aux["last_close"],
                    "plan": {
                        "lower": plan.get("lower") or bt_info.get("grid_lower"),
                        "upper": plan.get("upper") or bt_info.get("grid_upper"),
                        "step_pct": plan.get("step_pct"),
                    },
                    "profile": profile,
                }
            )

        asset_evaluated.sort(key=lambda x: x["stage1_score"], reverse=True)
        for rank, row in enumerate(asset_evaluated, start=1):
            row["stage1_rank"] = rank
        by_asset_all[asset] = asset_evaluated
        promoted.extend(asset_evaluated[:use_promote_k])

    # Cross-asset backfill: if one asset (e.g. cb) lacks enough valid candidates,
    # fill remaining slots up to use_max_total sorted by stage1_score DESC.
    if len(promoted) > use_max_total:
        # Keep balanced selection by rank first, then score
        promoted.sort(key=lambda x: (int(x["stage1_rank"]), -float(x["stage1_score"])))
        promoted = promoted[:use_max_total]
    elif len(promoted) < use_max_total:
        picked_keys = {(str(r["asset"]), str(r["code"])) for r in promoted}
        leftovers = [
            r
            for a in chosen_assets
            for r in by_asset_all.get(a, [])
            if (str(r["asset"]), str(r["code"])) not in picked_keys
        ]
        leftovers.sort(key=lambda x: float(x["stage1_score"]), reverse=True)
        promoted.extend(leftovers[: use_max_total - len(promoted)])

    promoted.sort(key=lambda x: (str(x["asset"]), int(x["stage1_rank"])))
    promoted_keys = {(str(r["asset"]), str(r["code"])) for r in promoted}

    stage1_summary: dict[str, Any] = {
        "generated_at": now_iso(),
        "assets": chosen_assets,
        "top_n_per_asset": use_top_n,
        "promote_k_per_asset": use_promote_k,
        "max_total": use_max_total,
        "coarse_days": use_coarse_days,
        "screened_count": total_screened,
        "evaluated_count": sum(len(v) for v in by_asset_all.values()),
        "promoted_count": len(promoted),
        "granularity_counts": granularity_counts,
        "by_asset_counts": {a: len(v) for a, v in by_asset_all.items()},
        "errors": errors,
        "screened_pool": [
            {
                "code": r["code"],
                "asset": r["asset"],
                "name": r["name"],
                "stage1_rank": r["stage1_rank"],
                "stage1_score": r["stage1_score"],
                "stage1_return_pct": r["stage1_return_pct"],
                "stage1_mdd_pct": r["stage1_mdd_pct"],
                "stage1_granularity": r["stage1_granularity"],
                "promoted": (str(r["asset"]), str(r["code"])) in promoted_keys,
            }
            for a in chosen_assets
            for r in by_asset_all.get(a, [])
        ],
    }
    config = {
        "top_n": use_top_n,
        "promote_k": use_promote_k,
        "max_total": use_max_total,
        "coarse_days": use_coarse_days,
        "capital": use_capital,
        "ensure_5m": ensure_5m,
    }

    if dry_run:
        return {
            "batch_id": bid,
            "status": "dry_run",
            "assets": chosen_assets,
            "config": config,
            "stage1_summary": stage1_summary,
            "candidates": promoted,
        }

    return repos.juejin.create_or_replace_batch(
        batch_id=bid,
        assets=chosen_assets,
        config=config,
        stage1_summary=stage1_summary,
        candidates=promoted,
        status="pending",
    )


def _find_benchmark_close_map(repos: Repos) -> dict[str, float]:
    for asset in ("etf", "stock"):
        iid = repos.instrument.get_id(asset, BENCHMARK_CODE)
        if iid is None:
            continue
        rows = _normalize_daily_rows(repos.bar.load(iid, days=750, adjust="qfq"))
        if rows:
            return {r["trading_day"]: float(r["close"]) for r in rows}
    return {}


def refresh_paper_track(repos: Repos) -> dict[str, Any]:
    """Evaluate 1w/4w/12w post-recommendation outcomes using local bar_daily."""
    recs = repos.juejin.list_recommended_for_paper_track()
    if not recs:
        return {"evaluated": 0, "pending": 0, "total_rows": 0}

    bench_map = _find_benchmark_close_map(repos)
    bench_dates = sorted(bench_map.keys())
    evaluated_cnt = 0
    pending_cnt = 0

    for rec in recs:
        code = rec["code"]
        asset = rec["asset"]
        cand = rec.get("candidate") or {}
        plan = cand.get("plan") or {}
        grid_lower = _safe_float(plan.get("lower"))
        grid_upper = _safe_float(plan.get("upper"))

        iid = repos.instrument.get_id(asset, code)
        daily_rows = _normalize_daily_rows(repos.bar.load(iid, days=750, adjust="qfq")) if iid is not None else []
        created_day = str(rec["batch_created_at"])[:10]
        rec_date = str(cand.get("last_date") or created_day)[:10]
        rec_price = _safe_float(cand.get("last_close"))

        if rec_price is None or rec_price <= 0:
            after_or_eq = [r for r in daily_rows if r["trading_day"] >= rec_date]
            if after_or_eq:
                rec_date = after_or_eq[0]["trading_day"]
                rec_price = float(after_or_eq[0]["close"])
            elif daily_rows:
                rec_date = daily_rows[-1]["trading_day"]
                rec_price = float(daily_rows[-1]["close"])
            else:
                continue

        try:
            rec_dt = date.fromisoformat(rec_date)
        except ValueError:
            rec_dt = date.today()

        forward_rows = [r for r in daily_rows if r["trading_day"] > rec_date]
        bench_base = bench_map.get(rec_date)
        if bench_base is None and bench_dates:
            le_dates = [d for d in bench_dates if d <= rec_date]
            if le_dates:
                bench_base = bench_map[le_dates[-1]]

        for weeks in (1, 4, 12):
            target_day = (rec_dt + timedelta(days=7 * weeks)).isoformat()
            reached = [r for r in forward_rows if r["trading_day"] >= target_day]
            if reached or len(forward_rows) >= weeks * 5:
                eval_row = reached[0] if reached else forward_rows[-1]
                eval_date = eval_row["trading_day"]
                eval_price = float(eval_row["close"])
                window_rows = [r for r in forward_rows if r["trading_day"] <= eval_date]
                ret_pct = round((eval_price / rec_price - 1.0) * 100.0, 2)
                bench_ret_pct: float | None = None
                excess_pct: float | None = None
                if bench_base and bench_base > 0:
                    b_le = [d for d in bench_dates if d <= eval_date]
                    if b_le:
                        b_end = bench_map[b_le[-1]]
                        bench_ret_pct = round((b_end / bench_base - 1.0) * 100.0, 2)
                        excess_pct = round(ret_pct - bench_ret_pct, 2)
                band_break = False
                if grid_lower is not None and any(float(r["low"]) < grid_lower for r in window_rows):
                    band_break = True
                if grid_upper is not None and any(float(r["high"]) > grid_upper for r in window_rows):
                    band_break = True
                status = "evaluated"
                evaluated_cnt += 1
            else:
                eval_date = forward_rows[-1]["trading_day"] if forward_rows else None
                eval_price = float(forward_rows[-1]["close"]) if forward_rows else None
                ret_pct = round((eval_price / rec_price - 1.0) * 100.0, 2) if eval_price else None
                bench_ret_pct = None
                excess_pct = None
                band_break = False
                status = "pending"
                pending_cnt += 1

            repos.juejin.upsert_paper_track(
                {
                    "source_batch_id": rec["source_batch_id"],
                    "code": code,
                    "asset": asset,
                    "name": rec["name"],
                    "best_strategy": rec["best_strategy"],
                    "rec_date": rec_date,
                    "rec_price": round(rec_price, 4),
                    "grid_lower": grid_lower,
                    "grid_upper": grid_upper,
                    "horizon_weeks": weeks,
                    "eval_date": eval_date,
                    "eval_price": round(eval_price, 4) if eval_price is not None else None,
                    "stock_return_pct": ret_pct,
                    "benchmark_return_pct": bench_ret_pct,
                    "excess_return_pct": excess_pct,
                    "hit_band_break": band_break,
                    "status": status,
                }
            )

    return {
        "evaluated": evaluated_cnt,
        "pending": pending_cnt,
        "total_rows": evaluated_cnt + pending_cnt,
    }


def format_juejin_weekly_digest(
    repos: Repos,
    batch_id: str,
    *,
    include_ops_details: bool = True,
) -> str:
    batch = repos.juejin.get_batch(batch_id)
    if not batch:
        return f"【finhub × 掘金周度精测】未找到批次 {batch_id}"

    results = repos.juejin.list_candidate_results(batch_id, include_series=False)
    streaks = repos.juejin.recent_recommendation_streaks(batch_id, window_batches=4)
    s1 = batch.get("stage1_summary") or {}
    recommended = [r for r in results if r.get("recommended")]

    header_line = (
        f"**批次**: `{batch_id}`（状态: `{batch.get('status')}` | Worker: `{batch.get('worker_host') or '-'}`）"
        if include_ops_details
        else f"**批次**: `{batch_id}`（状态: `{batch.get('status')}`）"
    )
    lines = [
        header_line,
        (
            f"**漏斗统计**: 初筛 **{s1.get('screened_count', 0)}** → "
            f"60d 粗筛晋级 **{len(batch.get('candidates') or [])}** → "
            f"已回传 **{len(results)}** → 掘金推荐通过 **{len(recommended)}**"
        ),
        "",
    ]

    if recommended:
        lines.append("**本周推荐标的 Top：**")
        for r in recommended[:10]:
            attr = r.get("attribution") or {}
            best = attr.get("best_300s") or {}
            adj_ret = _safe_float(best.get("adjusted_total_return_pct"))
            mdd = _safe_float(best.get("max_drawdown_pct"))
            alpha = _safe_float(best.get("alpha_annualized_pct"))
            streak = streaks.get(r["code"], 0)
            streak_tag = f" · 近4周×{streak}" if streak >= 2 else ""
            asset_lbl = screen_config.ASSET_LABELS.get(r["asset"], r["asset"])
            lines.append(
                f"- **[{asset_lbl}] {r['code']} {r.get('name', '')}** | 策略: `{r.get('best_strategy') or '-'}` | "
                f"300s校准收益: `{adj_ret if adj_ret is not None else '-'}%` | "
                f"回撤: `{mdd if mdd is not None else '-'}%` | "
                f"Alpha: `{alpha if alpha is not None else '-'}%`{streak_tag}"
            )
    else:
        lines.append("**本周无标的通过全部掘金精测风控门槛**，请打开看板查看淘汰原因与消融明细。")

    pt = repos.juejin.paper_track_summary()
    w4 = pt.get("4w") or {}
    if w4.get("evaluated_count"):
        lines.extend(
            [
                "",
                (
                    f"**历史推荐复盘 (4周)**: 已评估 {w4['evaluated_count']} 笔 | "
                    f"胜率 {w4.get('win_rate_pct')}% | "
                    f"均收益 {w4.get('avg_return_pct')}% | "
                    f"破网率 {w4.get('band_break_rate_pct')}%"
                ),
            ]
        )

    if include_ops_details:
        sims = repos.juejin.list_sim_snapshots()
        if sims:
            lines.append("")
            lines.append("**本地仿真挂机：**")
            for s in sims[:3]:
                ret = s.get("total_return_pct")
                ret_txt = f"{ret:+.2f}%" if isinstance(ret, (int, float)) else "-"
                lines.append(
                    f"- {s.get('strategy_name')} (`{s.get('status')}`) | 净值 {s.get('nav')} | 累计 {ret_txt}"
                )

    return "\n".join(lines)


def send_juejin_weekly_notify(
    repos: Repos,
    batch_id: str,
    *,
    webhook: str | None = None,
    dry_run: bool = False,
    include_ops_details: bool = True,
) -> dict[str, Any]:
    settings = get_settings()
    target_hook = (webhook or settings.juejin_notify_webhook or "").strip()
    text = format_juejin_weekly_digest(
        repos,
        batch_id,
        include_ops_details=include_ops_details,
    )
    base_url = (settings.public_base_url or "").strip().rstrip("/")
    hub_url = f"{base_url}/#/juejin" if base_url else None

    if dry_run or not target_hook:
        return {"ok": True, "skipped": True, "reason": "dry_run or webhook empty", "text": text}

    return notify.send_markdown_webhook(
        target_hook,
        title=f"finhub × 掘金周度精测报告 ({batch_id})",
        text=text,
        template="blue",
        hub_url=hub_url,
    )


# ---------------------------------------------------------------- Worker & dashboard operations


def get_next_pending_batch(repos: Repos, *, batch_id: str | None = None) -> dict[str, Any] | None:
    return repos.juejin.get_next_pending_batch(batch_id=batch_id)


def claim_batch(repos: Repos, batch_id: str, worker_host: str) -> dict[str, Any] | None:
    return repos.juejin.claim_batch(batch_id, worker_host)


def submit_candidate_result(
    repos: Repos,
    batch_id: str,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    batch = repos.juejin.get_batch(batch_id)
    if not batch:
        return None
    return repos.juejin.upsert_candidate_result(batch_id, payload)


def complete_batch(
    repos: Repos,
    batch_id: str,
    *,
    status: str = "completed",
    error: str | None = None,
    send_notify: bool = True,
) -> dict[str, Any] | None:
    batch = repos.juejin.complete_batch(batch_id, status=status, error=error)
    if not batch:
        return None

    paper_stats: dict[str, Any] | None = None
    try:
        paper_stats = refresh_paper_track(repos)
    except Exception as exc:  # noqa: BLE001 - 复盘异常不阻断批次完成
        log.warning("refresh_paper_track failed after batch %s: %s", batch_id, exc)

    notify_res: dict[str, Any] | None = None
    if send_notify:
        try:
            from . import user_notify

            notify_res = user_notify.dispatch_juejin_weekly_all_users(repos, batch_id)
        except Exception as exc:  # noqa: BLE001 - 推送失败不阻断落库
            log.warning("juejin notify failed for batch %s: %s", batch_id, exc)
            notify_res = {"ok": False, "error": str(exc)}

    return {"batch": batch, "paper_track": paper_stats, "notify": notify_res}


def upsert_sim_snapshot(repos: Repos, payload: dict[str, Any]) -> dict[str, Any]:
    return repos.juejin.upsert_sim_snapshot(payload)


def delete_sim_snapshot(repos: Repos, strategy_key: str) -> bool:
    return repos.juejin.delete_sim_snapshot(strategy_key)


def get_worker_recommended(
    repos: Repos,
    *,
    batch_id: str | None = None,
    asset: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    asset_filter = asset if asset in ("stock", "etf", "cb") else None
    bid = batch_id.strip() or None if isinstance(batch_id, str) else None
    return repos.juejin.get_latest_recommended_candidates(
        batch_id=bid,
        asset=asset_filter,
        limit=limit,
    )


def list_batches(repos: Repos, *, limit: int = 20) -> list[dict[str, Any]]:
    return repos.juejin.list_batches(limit=limit)


def get_batch_detail(
    repos: Repos,
    batch_id: str,
    *,
    asset: str | None = None,
) -> dict[str, Any] | None:
    batch = repos.juejin.get_batch(batch_id)
    if not batch:
        return None

    asset_filter = asset if asset in ("stock", "etf", "cb") else None
    results = repos.juejin.list_candidate_results(batch_id, asset=asset_filter, include_series=False)
    streaks = repos.juejin.recent_recommendation_streaks(batch_id, window_batches=4)
    for r in results:
        r["streak_4w"] = streaks.get(r["code"], 0)

    s1 = batch.get("stage1_summary") or {}
    recommended = [r for r in results if r.get("recommended")]
    adj_returns = []
    for r in recommended:
        best = (r.get("attribution") or {}).get("best_300s") or {}
        val = best.get("adjusted_total_return_pct")
        if isinstance(val, (int, float)):
            adj_returns.append(float(val))

    calibration_pairs = []
    for r in results:
        best = (r.get("attribution") or {}).get("best_300s") or {}
        s2_ret = best.get("adjusted_total_return_pct")
        s1_ret = r.get("stage1_return_pct")
        if isinstance(s1_ret, (int, float)) and isinstance(s2_ret, (int, float)):
            calibration_pairs.append(
                {
                    "code": r["code"],
                    "name": r.get("name"),
                    "asset": r["asset"],
                    "stage1_return_pct": s1_ret,
                    "stage2_return_pct": s2_ret,
                    "diff_pct": round(float(s2_ret) - float(s1_ret), 2),
                }
            )

    funnel_stats = {
        "screened_count": int(s1.get("screened_count") or 0),
        "evaluated_count": int(s1.get("evaluated_count") or 0),
        "promoted_count": len(batch.get("candidates") or []),
        "completed_count": len(results),
        "recommended_count": len(recommended),
        "avg_recommended_return_pct": (
            round(sum(adj_returns) / len(adj_returns), 2) if adj_returns else None
        ),
        "granularity_counts": s1.get("granularity_counts") or {},
    }
    return {
        "batch": batch,
        "results": results,
        "funnel_stats": funnel_stats,
        "calibration": calibration_pairs,
    }


def get_candidate_detail(repos: Repos, batch_id: str, code: str) -> dict[str, Any] | None:
    item = repos.juejin.get_candidate_result(batch_id, code)
    if not item:
        return None
    streaks = repos.juejin.recent_recommendation_streaks(batch_id, window_batches=4)
    item["streak_4w"] = streaks.get(item["code"], 0)
    return item


def get_paper_track(
    repos: Repos,
    *,
    horizon_weeks: int | None = None,
    limit: int = 120,
) -> dict[str, Any]:
    hw = horizon_weeks if horizon_weeks in (1, 4, 12) else None
    summary = repos.juejin.paper_track_summary()
    items = repos.juejin.list_paper_track(horizon_weeks=hw, limit=limit)
    return {"summary": summary, "items": items}


def _is_snapshot_stale(updated_at: str | None, *, stale_hours: float = SIM_STALE_HOURS) -> bool:
    if not updated_at:
        return True
    try:
        raw = str(updated_at).replace("Z", "+00:00")
        dt_val = datetime.fromisoformat(raw)
        if dt_val.tzinfo is None:
            dt_val = dt_val.replace(tzinfo=timezone.utc)
        age_hours = (datetime.now(timezone.utc) - dt_val.astimezone(timezone.utc)).total_seconds() / 3600.0
        return age_hours > stale_hours
    except ValueError:
        return True


def _sum_finite(values: Iterable[Any]) -> float | None:
    total = 0.0
    found = False
    for val in values:
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            continue
        f = float(val)
        if math.isfinite(f):
            total += f
            found = True
    return round(total, 2) if found else None


def list_sim_snapshots_with_staleness(
    repos: Repos,
    *,
    stale_hours: float = SIM_STALE_HOURS,
) -> dict[str, Any]:
    items = repos.juejin.list_sim_snapshots()
    for it in items:
        it["stale"] = _is_snapshot_stale(it.get("updated_at"), stale_hours=stale_hours)

    healths = [it.get("health") if isinstance(it.get("health"), dict) else {} for it in items]
    running_count = sum(1 for it in items if it.get("status") == "running" and not it.get("stale"))
    isolated_count = sum(1 for h in healths if h.get("slot_mode") == "isolated_subledger")
    total_allocated_cash = _sum_finite(h.get("allocated_cash") for h in healths)
    total_nav = _sum_finite(it.get("nav") for it in items)
    total_cash = _sum_finite(it.get("cash") for it in items)
    total_market_value = _sum_finite(it.get("market_value") for it in items)
    total_daily_pnl = _sum_finite(it.get("daily_pnl") for it in items)
    total_realized_pnl = _sum_finite(h.get("realized_pnl") for h in healths)
    total_fees = _sum_finite(h.get("total_fees") for h in healths)

    total_pnl: float | None = None
    total_return_pct: float | None = None
    if total_allocated_cash is not None and total_allocated_cash > 0 and total_nav is not None:
        total_pnl = round(total_nav - total_allocated_cash, 2)
        total_return_pct = round((total_nav / total_allocated_cash - 1.0) * 100.0, 2)

    summary: dict[str, Any] = {
        "total_slots": len(items),
        "running_count": running_count,
        "isolated_count": isolated_count,
        "total_allocated_cash": total_allocated_cash,
        "total_nav": total_nav,
        "total_cash": total_cash,
        "total_market_value": total_market_value,
        "total_daily_pnl": total_daily_pnl,
        "total_realized_pnl": total_realized_pnl,
        "total_fees": total_fees,
        "total_pnl": total_pnl,
        "total_return_pct": total_return_pct,
    }
    return {"items": items, "total": len(items), "summary": summary}
