"""5 分钟回测离线测试用的确定性数据构造工具（不会被 pytest 采集）。"""
from __future__ import annotations

import math
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SCHEMA = """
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
    PRIMARY KEY (code, frequency, adjustflag, timestamp)
);
CREATE INDEX IF NOT EXISTS idx_bars_day ON bars(code, frequency, adjustflag, trading_day);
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

MORNING_TIMES = [
    f"{(575 + step) // 60:02d}:{(575 + step) % 60:02d}"
    for step in range(0, 120, 5)
]
AFTERNOON_TIMES = [
    f"{(785 + step) // 60:02d}:{(785 + step) % 60:02d}"
    for step in range(0, 120, 5)
]
INTRADAY_TIMES = MORNING_TIMES + AFTERNOON_TIMES
assert len(INTRADAY_TIMES) == 48
assert INTRADAY_TIMES[0] == "09:35" and INTRADAY_TIMES[-1] == "15:00"

BASE_DATE = date(2024, 1, 2)


def day_text(index: int) -> str:
    return (BASE_DATE + timedelta(days=index)).isoformat()


def daily_series(
    count: int,
    *,
    start_index: int = 0,
    base: float = 20.0,
    amplitude: float = 0.3,
    drift: float = 0.002,
    code: str = "sh.600000",
) -> list[dict]:
    """确定性的日线序列（正弦 + 缓慢漂移），不依赖随机数。"""
    rows: list[dict] = []
    for offset in range(count):
        index = offset
        close = base + amplitude * math.sin(index / 4.0) + drift * index
        high = close * 1.004
        low = close * 0.996
        open_ = close * 0.999
        rows.append(
            {
                "code": code,
                "trading_day": day_text(start_index + offset),
                "date": day_text(start_index + offset),
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": 1_000_000.0 + index,
                "amount": close * 1_000_000.0,
            }
        )
    return rows


def intraday_series(
    daily_bars: list[dict],
    *,
    code: str = "sh.600000",
    amplitude_pct: float = 0.012,
    phase_shift: float = 0.0,
) -> list[dict]:
    """为每根日线生成 48 根 5 分钟 bar，价格围绕当日基准做确定性波动。"""
    rows: list[dict] = []
    for daily in daily_bars:
        day = str(daily["trading_day"])
        base = float(daily["close"])
        points: list[float] = []
        for index in range(len(INTRADAY_TIMES) + 1):
            wave = amplitude_pct * math.sin((index + phase_shift) / 2.6)
            drift = 0.00015 * index
            points.append(base * (1.0 + wave + drift))
        for index, time_text in enumerate(INTRADAY_TIMES):
            open_ = points[index]
            close = points[index + 1]
            high = max(open_, close) * 1.0006
            low = min(open_, close) * 0.9994
            rows.append(
                {
                    "code": code,
                    "trading_day": day,
                    "timestamp": f"{day} {time_text}:00",
                    "open": open_,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": 100_000.0,
                    "amount": close * 100_000.0,
                }
            )
    return rows


def write_cache(
    path: Path | str,
    *,
    daily_bars: list[dict],
    bars_5m: list[dict],
    adjustflag: str = "2",
) -> Path:
    """把确定性 bar 写入临时 SQLite（与生产缓存表结构一致）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    conn = sqlite3.connect(target)
    try:
        conn.executescript(SCHEMA)
        payload: list[tuple] = []
        coverage: dict[tuple[str, str, str], list[str]] = {}
        for frequency, rows in (("d", daily_bars), ("5", bars_5m)):
            for bar in rows:
                code = str(bar.get("code") or "sh.600000")
                trading_day = str(bar["trading_day"])
                timestamp = str(bar.get("timestamp") or trading_day)
                payload.append(
                    (
                        code,
                        frequency,
                        adjustflag,
                        timestamp,
                        trading_day,
                        float(bar["open"]),
                        float(bar["high"]),
                        float(bar["low"]),
                        float(bar["close"]),
                        float(bar.get("volume") or 0.0),
                        float(bar.get("amount") or 0.0),
                    )
                )
                key = (code, frequency, adjustflag)
                coverage.setdefault(key, [trading_day, trading_day])
                coverage[key][0] = min(coverage[key][0], trading_day)
                coverage[key][1] = max(coverage[key][1], trading_day)
        conn.executemany(
            "INSERT OR REPLACE INTO bars (code, frequency, adjustflag, timestamp,"
            " trading_day, open, high, low, close, volume, amount)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            payload,
        )
        conn.executemany(
            "INSERT OR REPLACE INTO coverage (code, frequency, adjustflag,"
            " start_date, end_date, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            [
                (code, frequency, flag, values[0], values[1], "2026-01-01T00:00:00")
                for (code, frequency, flag), values in coverage.items()
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return target


def default_bundle(
    path: Path | str,
    *,
    prior_days: int = 90,
    window_days: int = 60,
    future_days: int = 10,
    code: str = "sh.600000",
) -> tuple[Path, list[dict], list[dict]]:
    """90 天前置日线 + 60 天 5 分钟窗口 + 10 天未来日线。"""
    daily = daily_series(prior_days + window_days + future_days, code=code)
    window_daily = daily[prior_days: prior_days + window_days]
    bars_5m = intraday_series(window_daily, code=code)
    daily_rows = [
        {**bar, "timestamp": bar["trading_day"]}
        for bar in daily
    ]
    target = write_cache(path, daily_bars=daily_rows, bars_5m=bars_5m)
    return target, daily_rows, bars_5m


def bar(
    day: str,
    time_text: str,
    open_: float,
    high: float,
    low: float,
    close: float,
) -> dict:
    """手工 bar（用于引擎精确断言）。"""
    return {
        "timestamp": f"{day} {time_text}:00",
        "trading_day": day,
        "date": day,
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "volume": 100_000.0,
        "amount": close * 100_000.0,
    }


def make_grid(
    levels: list[float],
    *,
    capital: float = 10_000.0,
    shares: int = 100,
    gap_pct: float = 10.0,
) -> dict:
    return {
        "capital": capital,
        "shares_per_grid": shares,
        "levels": levels,
        "gap_pct": gap_pct,
    }
