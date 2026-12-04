#!/usr/bin/env python3
"""生成无外网可用的最小离线演示库（``finhub.db`` + ``intraday.sqlite3``）。

用途：在无外网、无 ``HITHINK_FINANCE_API_KEY`` / ``IFIND_REFRESH_TOKEN`` 的
沙箱中，快速得到可驱动三个核心场景的确定性数据：

1. ``GET /api/v1/screener/items?asset=stock``（网格筛选）
2. ``GET /api/v1/track/main-force``（主力追踪）
3. ``POST /api/v1/backtest5m/run`` 与 ``scripts/verify_concurrency.py``（5 分钟回测）

脚本只写本地 SQLite，不访问网络、不调用任何 ``finhub.sources``。业务库通过
:class:`finhub.db.connection.Database` 建表，再经 Repository 写入；5 分钟缓存
使用与 ``backtest5m.data`` 相同的 ``bars`` 表结构。

安全边界：若目标 ``finhub.db`` 已含业务数据（``instrument`` 或 ``screen_run``
非空），未显式传 ``--force`` 时脚本以非 0 退出且不修改任何文件。``--force``
仅用于显式重建演示库；5 分钟缓存只替换演示标的的代码行，不清空其它标的。

退出码：``0`` 成功；``1`` 拒绝覆盖/参数或 SQLite 写入失败；``2`` argparse
参数错误（由 argparse 自身返回）。
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:  # 允许从仓库根目录直接执行，无需先 pip install -e .
    sys.path.insert(0, str(SRC))

from finhub.core import overlap  # noqa: E402
from finhub.db.connection import Database  # noqa: E402
from finhub.db.repositories import (  # noqa: E402
    BarRepository,
    InstrumentRepository,
    MetricRepository,
    OpsRepository,
    Repos,
    ScreenRepository,
    TrackRepository,
)

ENV_DATA_DIR = "FINHUB_DATA_DIR"
ENV_INTRADAY_CACHE = "FINHUB_INTRADAY_CACHE"
DEFAULT_DATA_DIR = Path("data")
DEFAULT_DB_NAME = "finhub.db"
DEFAULT_CACHE_NAME = "intraday.sqlite3"

# 固定演示日期：保证重复执行得到同一组行情/状态，便于测试与文档复现。
END_DAY = date(2026, 11, 27)
DAILY_DAYS = 150
WINDOW_DAYS = 60
FLOW_DAYS = 6
TIMESTAMP = f"{END_DAY.isoformat()}T16:45:00+08:00"

STOCK_CODE = "600000"
STOCK_NAME = "浦发银行"
ETF_CODE = "510300"
ETF_NAME = "沪深300ETF"
BANK_ETF_CODE = "510050"
BANK_ETF_NAME = "上证50ETF"

INTRADAY_CODES: tuple[str, ...] = ("sh.600000", "sh.510300")

_BAR_PRIMARY_KEY = (
    "PRIMARY KEY (code, frequency, adjustflag, timestamp)"
)
CACHE_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS bars (
    code TEXT NOT NULL,
    frequency TEXT NOT NULL,
    adjustflag TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    trading_day TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    amount REAL NOT NULL,
    {_BAR_PRIMARY_KEY}
);
CREATE INDEX IF NOT EXISTS idx_bars_day
    ON bars(code, frequency, adjustflag, trading_day);
CREATE TABLE IF NOT EXISTS coverage (
    code TEXT NOT NULL,
    frequency TEXT NOT NULL,
    adjustflag TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (code, frequency, adjustflag)
);
"""

INDEX_WEIGHTS: dict[str, list[tuple[str, str, str, float, float]]] = {
    "000300": [
        ("600000", "浦发银行", "银行", 0.08, 8.0e10),
        ("600519", "贵州茅台", "食品饮料", 0.07, 2.1e12),
        ("601318", "中国平安", "非银金融", 0.06, 9.0e11),
        ("000001", "平安银行", "银行", 0.05, 2.4e11),
        ("300750", "宁德时代", "电力设备", 0.05, 1.1e12),
        ("600036", "招商银行", "银行", 0.04, 9.8e11),
        ("000858", "五粮液", "食品饮料", 0.04, 6.0e11),
        ("601166", "兴业银行", "银行", 0.03, 4.2e11),
    ],
    "000905": [
        ("600000", "浦发银行", "银行", 0.06, 8.0e10),
        ("000001", "平安银行", "银行", 0.06, 2.4e11),
        ("300750", "宁德时代", "电力设备", 0.05, 1.1e12),
        ("002594", "比亚迪", "汽车", 0.05, 8.0e11),
        ("600036", "招商银行", "银行", 0.04, 9.8e11),
        ("000858", "五粮液", "食品饮料", 0.04, 6.0e11),
        ("002415", "海康威视", "电子", 0.03, 3.0e11),
        ("601012", "隆基绿能", "电力设备", 0.03, 1.6e11),
    ],
}


class SeedError(RuntimeError):
    """目标库不满足安全前提或写入失败。"""


class ExistingDataError(SeedError):
    """目标库已有业务数据，且调用方未传 ``--force``。"""


@dataclass(frozen=True)
class SeedPaths:
    data_dir: Path
    db_path: Path
    intraday_cache: Path


def _path(value: str | Path | None, default: Path) -> Path:
    if value is None or str(value).strip() == "":
        return default.expanduser().resolve()
    return Path(value).expanduser().resolve()


def resolve_paths(
    data_dir: str | Path | None = None,
    intraday_cache: str | Path | None = None,
) -> SeedPaths:
    """解析目标路径：显式参数 > 环境变量 > ``data/`` 默认值。"""
    base = _path(
        data_dir if data_dir is not None else os.environ.get(ENV_DATA_DIR),
        DEFAULT_DATA_DIR,
    )
    cache = _path(
        intraday_cache
        if intraday_cache is not None
        else os.environ.get(ENV_INTRADAY_CACHE),
        base / DEFAULT_CACHE_NAME,
    )
    return SeedPaths(data_dir=base, db_path=base / DEFAULT_DB_NAME, intraday_cache=cache)


def database_has_business_data(path: str | Path) -> bool:
    """目标库是否已有业务数据。

    ``instrument`` / ``screen_run`` 任一非空即视为业务库；文件存在但不是
    SQLite、或读取失败时按“有数据”处理（fail-closed），避免误覆盖。
    """
    target = Path(path).expanduser()
    if not target.exists() or target.stat().st_size == 0:
        return False
    try:
        conn = sqlite3.connect(f"{target.resolve().as_uri()}?mode=ro", uri=True)
        try:
            tables = {
                str(row[0])
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            for table in ("instrument", "screen_run"):
                if table not in tables:
                    continue
                row = conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                if row is not None:
                    return True
        finally:
            conn.close()
    except sqlite3.Error:
        return True
    return False


def _remove_sqlite_files(path: Path) -> None:
    """删除显式指定目标的 SQLite 主文件与 WAL/SHM 旁文件。"""
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{path}{suffix}")
        if candidate.exists():
            candidate.unlink()


def _weekdays(count: int, *, end: date = END_DAY) -> list[date]:
    days: list[date] = []
    current = end
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return list(reversed(days))


def _price_series(base: float, count: int, *, phase: float = 0.0) -> list[float]:
    """确定性的正弦 + 轻微漂移收盘价序列，不依赖随机数。"""
    return [
        base * (1.0 + 0.11 * math.sin((index + phase) / 7.0) + 0.0006 * index)
        for index in range(count)
    ]


def _round_price(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def _daily_bars(
    code: str,
    base: float,
    days: Sequence[date],
    *,
    phase: float = 0.0,
    digits: int = 2,
) -> list[dict]:
    closes = _price_series(base, len(days), phase=phase)
    bars: list[dict] = []
    for index, (day, close) in enumerate(zip(days, closes)):
        open_ = close * (1.0 + 0.0015 * math.sin(index / 3.0))
        high = max(open_, close) * 1.006
        low = min(open_, close) * 0.994
        bars.append(
            {
                "date": day.isoformat(),
                "open": _round_price(open_, digits),
                "high": _round_price(high, digits),
                "low": _round_price(low, digits),
                "close": _round_price(close, digits),
                "volume": float(8_000_000 + index * 1_000),
                "amount": _round_price(close * (8_000_000 + index * 1_000), 2),
            }
        )
    return bars


def _intraday_times() -> list[str]:
    times: list[str] = []
    for start, end in ((575, 695), (785, 905)):
        for minute in range(start, end, 5):
            times.append(f"{minute // 60:02d}:{minute % 60:02d}:00")
    return times


INTRADAY_TIMES = _intraday_times()
assert len(INTRADAY_TIMES) == 48


def _intraday_bars(code: str, daily: Sequence[dict], *, phase: float = 0.0,
                   digits: int = 2) -> list[dict]:
    """每根日线生成 48 根 5 分钟 bar（09:35~11:30、13:05~15:00）。"""
    bars: list[dict] = []
    for day_index, daily_bar in enumerate(daily):
        day = str(daily_bar["date"])
        open_ = float(daily_bar["open"])
        close = float(daily_bar["close"])
        points: list[float] = []
        for step in range(len(INTRADAY_TIMES) + 1):
            fraction = step / len(INTRADAY_TIMES)
            trend = open_ + (close - open_) * fraction
            wave = close * 0.006 * math.sin((step + phase + day_index * 0.4) / 2.8)
            points.append(trend + wave)
        points[-1] = close
        for step, time_text in enumerate(INTRADAY_TIMES):
            open_price = points[step]
            close_price = points[step + 1]
            high = max(open_price, close_price) * 1.0006
            low = min(open_price, close_price) * 0.9994
            volume = 90_000.0 + (day_index % 7) * 1_000 + step
            bars.append(
                {
                    "code": code,
                    "trading_day": day,
                    "timestamp": f"{day} {time_text}",
                    "open": _round_price(open_price, digits),
                    "high": _round_price(high, digits),
                    "low": _round_price(low, digits),
                    "close": _round_price(close_price, digits),
                    "volume": volume,
                    "amount": _round_price(close_price * volume, 2),
                }
            )
    return bars


def _repos(db: Database) -> Repos:
    return Repos(
        instrument=InstrumentRepository(db),
        bar=BarRepository(db),
        metric=MetricRepository(db),
        screen=ScreenRepository(db),
        track=TrackRepository(db),
        ops=OpsRepository(db),
    )


def _metric_row(instrument_id: int, asset: str, bars: Sequence[dict],
                *, as_of: str, vol_ann: float, atr_pct: float) -> dict:
    closes = [float(bar["close"]) for bar in bars]
    close = closes[-1]
    prev_close = closes[-2] if len(closes) > 1 else close
    change = (close - prev_close) / prev_close if prev_close else 0.0
    return {
        "instrument_id": instrument_id,
        "asset": asset,
        "as_of": as_of,
        "start_date": str(bars[0]["date"]),
        "n_days": len(bars),
        "close": close,
        "prev_close": prev_close,
        "change_pct": round(change, 6),
        "vol_ann": vol_ann,
        "atr": round(close * atr_pct, 4),
        "atr_pct": atr_pct,
        "amp20": round(atr_pct * 1.1, 6),
        "adf_tau": -0.42,
        "adf_p": 0.031,
        "adf_p_resid": 0.028,
        "hurst": 0.43,
        "ar1_b": -0.11,
        "half_life": 11.2,
        "adx": 17.5,
        "p20": round(close * 0.94, 4),
        "p50": round(close, 4),
        "p80": round(close * 1.06, 4),
        "ch_width": 0.12,
        "crossings": 19,
        "slope_ann": 0.012,
        "avg_amount": 2.0e8 if asset == "stock" else 3.5e8,
        "amount_min20": 1.2e8 if asset == "stock" else 2.4e8,
        "turnover": 0.018 if asset == "stock" else 0.026,
        "limit_ratio": 0.0,
        "suspend_ratio": 0.0,
        "extra": {"demo": True},
    }


def _screen_item(instrument_id: int, *, code: str, name: str, score: float,
                 close: float, lower: float, upper: float) -> dict:
    return {
        "instrument_id": instrument_id,
        "passed": True,
        "score": score,
        "grade": "A" if score >= 72 else "B",
        "fail_reasons": [],
        "reasons": [
            f"{code} 离线演示样本：均值回归、区间稳定性与流动性均满足",
            "数据来自 scripts/seed_offline_demo.py，仅用于本地演示",
        ],
        "flags": [],
        "checks": [
            {"name": "离线演示数据", "passed": True, "detail": "确定性仿真行情"},
            {"name": "均值回归", "passed": True, "detail": "ADF p=0.031、Hurst=0.43"},
        ],
        "plan": {
            "code": code,
            "name": name,
            "close": close,
            "lower": lower,
            "upper": upper,
            "gap_pct": 1.8,
            "levels": 8,
            "shares_per_grid": 100,
            "capital_required": round(close * 100 * 4, 2),
            "lot_size": 100,
            "tick_size": 0.01 if code == STOCK_CODE else 0.001,
        },
        "score_detail": {
            "mean_reversion": round(score * 0.35, 2),
            "volatility": round(score * 0.25, 2),
            "stability": round(score * 0.20, 2),
            "liquidity": round(score * 0.20, 2),
        },
    }


def _seed_business_db(path: Path, *, force: bool = False) -> dict:
    if path.exists() and not force and database_has_business_data(path):
        raise ExistingDataError(
            f"目标数据库已包含业务数据：{path}；为防止覆盖生产/已有本地库，"
            "未传 --force 时拒绝写入。确认要重建演示库请加 --force。"
        )
    if force:
        _remove_sqlite_files(path)

    path.parent.mkdir(parents=True, exist_ok=True)
    db = Database(path)
    db.init()
    repos = _repos(db)

    days = _weekdays(DAILY_DAYS)
    day_text = [day.isoformat() for day in days]
    window_days = day_text[-WINDOW_DAYS:]
    flow_days = day_text[-FLOW_DAYS:]

    stock_id = repos.instrument.upsert(
        "stock", STOCK_CODE, STOCK_NAME, exchange="SH", market="主板",
        listing_date="1999-11-10", sector="银行",
    )
    etf_id = repos.instrument.upsert(
        "etf", ETF_CODE, ETF_NAME, exchange="SH", listing_date="2012-05-28",
        sector="宽基ETF",
    )
    bank_etf_id = repos.instrument.upsert(
        "etf", BANK_ETF_CODE, BANK_ETF_NAME, exchange="SH",
        listing_date="2004-12-30", sector="宽基ETF",
    )
    repos.track.upsert_etf_profile(
        etf_id, {"manager": "华泰柏瑞", "group_id": "000300", "exchange": "SH"}
    )
    repos.track.upsert_etf_profile(
        bank_etf_id, {"manager": "华夏基金", "group_id": "000016", "exchange": "SH"}
    )

    stock_daily = _daily_bars(STOCK_CODE, 12.5, days, phase=0.2, digits=2)
    etf_daily = _daily_bars(ETF_CODE, 4.05, days, phase=1.1, digits=3)
    bank_etf_daily = _daily_bars(BANK_ETF_CODE, 3.15, days, phase=2.0, digits=3)
    for iid, bars in (
        (stock_id, stock_daily),
        (etf_id, etf_daily),
        (bank_etf_id, bank_etf_daily),
    ):
        repos.bar.upsert_many(iid, bars, adjust="qfq", source="offline-demo")

    repos.metric.upsert_many(
        [
            _metric_row(stock_id, "stock", stock_daily, as_of=END_DAY.isoformat(),
                        vol_ann=0.21, atr_pct=0.026),
            _metric_row(etf_id, "etf", etf_daily, as_of=END_DAY.isoformat(),
                        vol_ann=0.16, atr_pct=0.018),
            _metric_row(bank_etf_id, "etf", bank_etf_daily, as_of=END_DAY.isoformat(),
                        vol_ann=0.14, atr_pct=0.015),
        ]
    )

    repos.track.set_calendar(day_text, "offline-demo")

    # 指数收盘价：用 510300 的日线作为 000300 基准，供主力趋势图使用。
    with db.write() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO index_close(index_code, day, close) VALUES(?,?,?)",
            [("000300", bar["date"], bar["close"]) for bar in etf_daily],
        )

    # ETF 份额/净值/申赎明细：最后 6 个交易日。
    share_rows: list[tuple[int, str, int, str]] = []
    nav_rows: list[tuple[int, str, float | None, float | None, str]] = []
    flow_rows: list[tuple] = []
    etf_specs = [
        (etf_id, ETF_CODE, ETF_NAME, "000300", 10_000_000_000, 500_000_000, etf_daily, True),
        (bank_etf_id, BANK_ETF_CODE, BANK_ETF_NAME, "000016", 3_000_000_000, 50_000_000,
         bank_etf_daily, False),
    ]
    for iid, code, name, group, base_shares, target_delta, daily, is_signal in etf_specs:
        shares = base_shares
        for index, day in enumerate(flow_days):
            nav = float(daily[day_text.index(day)]["close"])
            prev_shares = shares
            if index == len(flow_days) - 1:
                delta = target_delta
            else:
                delta = (index - 2) * (target_delta // 40)
            shares = prev_shares + delta
            r = (shares - prev_shares) / prev_shares if prev_shares else 0.0
            amount = delta * nav
            share_rows.append((iid, day, int(shares), "final"))
            nav_rows.append((iid, day, nav, nav, "offline-demo"))
            flow_rows.append(
                (
                    day,
                    iid,
                    "final",
                    int(shares),
                    int(prev_shares),
                    int(delta),
                    round(r, 6),
                    nav,
                    "offline-demo",
                    round(amount, 2),
                    6.5 if is_signal and index == len(flow_days) - 1 else 0.8,
                    0.03,
                    "demo",
                    60,
                    int(bool(is_signal and index == len(flow_days) - 1)),
                    0,
                )
            )
    repos.track.upsert_shares(share_rows)
    repos.track.upsert_navs(nav_rows)

    target_amount = float(
        next(row[9] for row in flow_rows
             if row[0] == flow_days[-1] and row[1] == etf_id)
    )
    signals = [
        {
            "date": flow_days[-1],
            "level": "L1",
            "key": ETF_CODE,
            "code": ETF_CODE,
            "name": ETF_NAME,
            "group_id": "000300",
            "group_name": "沪深300",
            "direction": "in",
            "amount_est": target_amount,
            "r": 0.05,
            "z": 6.5,
            "text": f"{flow_days[-1]} 沪深300ETF 估算净申购 {target_amount / 1e8:.2f} 亿元",
        },
        {
            "date": flow_days[-1],
            "level": "L2",
            "key": "000300",
            "code": ETF_CODE,
            "name": ETF_NAME,
            "group_id": "000300",
            "group_name": "沪深300",
            "direction": "in",
            "amount_est": round(target_amount * 1.03, 2),
            "r": 0.05,
            "z": 5.8,
            "text": f"{flow_days[-1]} 沪深300 组估算净申购 {target_amount * 1.03 / 1e8:.2f} 亿元",
        },
    ]
    repos.track.save_flow(flow_days, flow_rows, signals)

    # 龙虎榜：机构与游资各留一笔，保证主力驾驶舱四个分类都有演示金额。
    dragon_item = {
        "code": STOCK_CODE,
        "name": STOCK_NAME,
        "change_pct": 3.25,
        "net_value": 2.0e8,
        "org_net_value": 1.2e8,
        "hot_money_net_value": 0.8e8,
        "org_net_buy": 1.2e8,
        "hot_money_net_buy": 0.8e8,
        "amount": 5.0e8,
        "hot_rank": 1,
        "reason": "日涨幅偏离值达 7%",
    }
    repos.track.save_dragon_tiger(
        flow_days[-1],
        "all",
        {
            "trade_date": flow_days[-1],
            "count": 1,
            "stock_count": 1,
            "stock_items": [dragon_item],
            "hot_money_items": [dragon_item],
        },
    )

    # 指数权重与重叠物化（000300 / 000905）。
    snaps: dict[str, overlap.Snap] = {}
    for index_code, rows in INDEX_WEIGHTS.items():
        repos.track.replace_index_weights(index_code, END_DAY.isoformat(), rows)
        weights = {str(row[0]): float(row[3]) for row in rows}
        names = {str(row[0]): str(row[1]) for row in rows}
        industries = {str(row[0]): str(row[2]) for row in rows}
        mv = {str(row[0]): float(row[4]) for row in rows}
        snaps[index_code] = overlap.Snap(
            code=index_code, date=END_DAY.isoformat(), weights=weights,
            names=names, ind=industries, mv=mv,
        )
    pair_codes = sorted(snaps)
    pairs = overlap.compute_pairs(snaps, pair_codes, weight_date=END_DAY.isoformat())
    matrix = overlap.compute_matrix(snaps, pairs, pair_codes, preserve_order=True)
    matrices = {
        "smin": {"codes": matrix["codes"], "values": matrix["smin"]},
        "count": {"codes": matrix["codes"], "values": matrix["count"]},
        "jac": {"codes": matrix["codes"], "values": matrix["jac"]},
    }
    repos.track.save_overlap(END_DAY.isoformat(), pairs, matrices)

    # 一次成功且已激活的筛选 run：/health.last_screen_run 与筛选页都读它。
    run_id = repos.screen.start_run("offline-demo")
    stock_item = _screen_item(
        stock_id, code=STOCK_CODE, name=STOCK_NAME, score=86.5,
        close=float(stock_daily[-1]["close"]),
        lower=round(float(stock_daily[-1]["close"]) * 0.88, 2),
        upper=round(float(stock_daily[-1]["close"]) * 1.12, 2),
    )
    etf_item = _screen_item(
        etf_id, code=ETF_CODE, name=ETF_NAME, score=81.0,
        close=float(etf_daily[-1]["close"]),
        lower=round(float(etf_daily[-1]["close"]) * 0.9, 3),
        upper=round(float(etf_daily[-1]["close"]) * 1.1, 3),
    )
    repos.screen.save_results(run_id, "stock", [stock_item])
    repos.screen.save_results(run_id, "etf", [etf_item])
    stats = {
        "stock": {"label": "A 股", "total": 1, "passed": 1, "scored": 1,
                  "as_of": END_DAY.isoformat(), "elapsed_sec": 0.0},
        "etf": {"label": "场内 ETF", "total": 1, "passed": 1, "scored": 1,
                "as_of": END_DAY.isoformat(), "elapsed_sec": 0.0},
    }
    repos.screen.finish_run(run_id, "success", stats=stats, data_as_of=END_DAY.isoformat())
    repos.screen.activate(
        run_id, ["stock", "etf"],
        {"stock": END_DAY.isoformat(), "etf": END_DAY.isoformat()},
    )
    with db.write() as conn:
        conn.execute(
            "UPDATE screen_run SET started_at=?, finished_at=? WHERE id=?",
            (TIMESTAMP, TIMESTAMP, run_id),
        )

    repos.ops.set_meta("last_screen_run", TIMESTAMP)
    repos.ops.set_meta("last_screen_stats", stats)
    repos.ops.set_meta("last_track_sync", TIMESTAMP)
    repos.ops.set_meta("last_overlap", {
        "weight_date": END_DAY.isoformat(), "pairs": len(pairs),
    })
    repos.ops.set_meta("seed_offline_demo", {
        "version": 1,
        "as_of": END_DAY.isoformat(),
        "intraday_codes": list(INTRADAY_CODES),
    })
    repos.ops.set_source(
        "offline-demo", "离线演示数据", kind="demo",
        data_date=END_DAY.isoformat(), ok=True,
        meta={"seed": "scripts/seed_offline_demo.py"},
    )
    repos.ops.set_source(
        "finhub:flow", "ETF 申赎物化", kind="derived",
        data_date=flow_days[-1], ok=True,
    )
    repos.ops.set_source(
        "finhub:overlap", "指数重叠物化", kind="derived",
        data_date=END_DAY.isoformat(), ok=True,
    )

    return {
        "db": str(path),
        "screen_run_id": run_id,
        "instruments": 3,
        "bars_daily": len(stock_daily) + len(etf_daily) + len(bank_etf_daily),
        "flow_days": len(flow_days),
        "intraday_codes": list(INTRADAY_CODES),
        "window_days": len(window_days),
    }


def _seed_intraday_cache(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    days = _weekdays(DAILY_DAYS)
    daily_all = {
        "sh.600000": _daily_bars(STOCK_CODE, 12.5, days, phase=0.2, digits=2),
        "sh.510300": _daily_bars(ETF_CODE, 4.05, days, phase=1.1, digits=3),
    }
    conn = sqlite3.connect(path)
    try:
        conn.executescript(CACHE_SCHEMA)
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        has_coverage = "coverage" in tables
        inserted = 0
        for code in INTRADAY_CODES:
            daily = daily_all[code]
            window = daily[-WINDOW_DAYS:]
            digits = 2 if code == "sh.600000" else 3
            bars_5m = _intraday_bars(code, window, phase=0.4, digits=digits)
            conn.execute("DELETE FROM bars WHERE code=?", (code,))
            daily_rows = [
                (
                    code, "d", "2", str(bar["date"]), str(bar["date"]),
                    bar["open"], bar["high"], bar["low"], bar["close"],
                    bar["volume"], bar["amount"],
                )
                for bar in daily
            ]
            intraday_rows = [
                (
                    code, "5", "2", str(bar["timestamp"]), str(bar["trading_day"]),
                    bar["open"], bar["high"], bar["low"], bar["close"],
                    bar["volume"], bar["amount"],
                )
                for bar in bars_5m
            ]
            conn.executemany(
                "INSERT OR REPLACE INTO bars(code, frequency, adjustflag, timestamp,"
                " trading_day, open, high, low, close, volume, amount)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [*daily_rows, *intraday_rows],
            )
            if has_coverage:
                conn.execute("DELETE FROM coverage WHERE code=?", (code,))
                conn.executemany(
                    "INSERT OR REPLACE INTO coverage(code, frequency, adjustflag,"
                    " start_date, end_date, updated_at) VALUES(?,?,?,?,?,?)",
                    [
                        (code, "5", "2", str(window[0]["date"]),
                         str(window[-1]["date"]), TIMESTAMP),
                        (code, "d", "2", str(daily[0]["date"]),
                         str(daily[-1]["date"]), TIMESTAMP),
                    ],
                )
            inserted += len(daily_rows) + len(intraday_rows)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {
        "intraday_cache": str(path),
        "codes": list(INTRADAY_CODES),
        "bars_written": inserted,
        "bars_5m_per_code": WINDOW_DAYS * len(INTRADAY_TIMES),
        "bars_daily_per_code": DAILY_DAYS,
    }


def seed(
    *,
    data_dir: str | Path | None = None,
    intraday_cache: str | Path | None = None,
    force: bool = False,
) -> dict:
    """生成业务库与 5 分钟缓存，返回写入摘要。"""
    paths = resolve_paths(data_dir, intraday_cache)
    business = _seed_business_db(paths.db_path, force=force)
    intraday = _seed_intraday_cache(paths.intraday_cache)
    return {
        "ok": True,
        "data_dir": str(paths.data_dir),
        "db": business,
        "intraday": intraday,
        "demo_codes": list(INTRADAY_CODES),
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="生成无外网可用的最小离线演示库（finhub.db + intraday.sqlite3）"
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help=f"业务库目录（默认取 {ENV_DATA_DIR}，否则 data/）",
    )
    parser.add_argument(
        "--intraday-cache",
        default=None,
        help=(
            f"5 分钟缓存路径（默认取 {ENV_INTRADAY_CACHE}，"
            "否则 <data-dir>/intraday.sqlite3）"
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="目标 finhub.db 已有业务数据时仍重建（会删除该 db 文件）",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        result = seed(
            data_dir=args.data_dir,
            intraday_cache=args.intraday_cache,
            force=bool(args.force),
        )
    except ExistingDataError as exc:
        payload = {"ok": False, "error": {"code": "DATA_EXISTS", "message": str(exc)}}
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 1
    except (SeedError, sqlite3.Error, OSError, ValueError) as exc:
        payload = {"ok": False, "error": {"code": "SEED_FAILED", "message": str(exc)}}
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
