"""bars 读取校验：非法价格行跳过、停牌成交量保留（AC6）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_backtest5m_helpers import write_cache  # noqa: E402

from finhub.backtest5m import data  # noqa: E402


def _bar(timestamp: str, **overrides) -> dict:
    row = {
        "code": "sh.600000",
        "trading_day": "2024-01-02",
        "timestamp": f"2024-01-02 {timestamp}",
        "open": 10.0,
        "high": 10.2,
        "low": 9.8,
        "close": 10.1,
        "volume": 1000.0,
        "amount": 10_100.0,
    }
    row.update(overrides)
    return row


def test_skip_close_nonpositive_and_high_lt_low(tmp_path, monkeypatch):
    rows = [
        _bar("09:35:00"),
        _bar("09:40:00", close=0.0),
        _bar("09:45:00", close=-1.0),
        _bar("09:50:00", high=9.0, low=9.5),  # high < low
        _bar("09:55:00", open=0.0),  # 开盘价非法同样跳过
        _bar("10:00:00", high=0.0),  # 最高价非法同样跳过
    ]
    cache = write_cache(tmp_path / "cache.sqlite3", daily_bars=[], bars_5m=rows)
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    bars = data.load_bars("600000", "5")

    assert [bar["timestamp"] for bar in bars] == ["2024-01-02 09:35:00"]


def test_volume_nonpositive_is_preserved_for_suspension_detection(tmp_path, monkeypatch):
    rows = [
        _bar("09:35:00", volume=0.0),
        _bar("09:40:00", volume=-1.0),
        _bar("09:45:00", volume=1000.0),
    ]
    cache = write_cache(tmp_path / "cache.sqlite3", daily_bars=[], bars_5m=rows)
    monkeypatch.setenv(data.ENV_CACHE, str(cache))

    bars = data.load_bars("600000", "5")

    # data.py 不替引擎决定停牌，只如实保留 volume；引擎据此跳过撮合。
    assert [bar["volume"] for bar in bars] == [0.0, -1.0, 1000.0]
