"""5 分钟回测热循环基准（离线、确定性）。

Issue #133 的基线为「合成 3 年 34,560 根 5m bar，单窗口 4,224 根 × 24 次试验」
产生 9,230,377 次 Python 函数调用 / 2.23s。这里用同一量级 workload 锁定：

- 函数调用数相对基线下降 ≥ 2.5x（热循环 O(1) 状态化与预编译的机械证据）；
- 24 次试验的峰值 Python 内存增量 ≤ 20MB（守住 700M 红线）；
- 墙钟耗时做宽松上限，避免不同 CI 机器造成 flaky；精确提速记录在
  ``docs/technical/backtest5m.md`` §8。
"""
from __future__ import annotations

import cProfile
import math
import pstats
import time
import tracemalloc

from finhub.backtest5m import engine

WINDOW_BARS = 4_224
TRIALS = 24
BASELINE_CALLS = 9_230_377
MAX_CALLS = int(BASELINE_CALLS / 2.5)
MAX_PEAK_MB = 20.0
WALL_TIME_SANITY_SECONDS = 3.0


def _synthetic_bars(days: int = 720, per_day: int = 48) -> list[dict]:
    bars: list[dict] = []
    base = 10.0
    for day_index in range(days):
        day = f"2024-{1 + day_index // 28:02d}-{1 + day_index % 28:02d}"
        for slot in range(per_day):
            tick = day_index * per_day + slot
            close = base * (1.0 + 0.10 * math.sin(tick / 37.0) + 0.00003 * tick)
            open_ = close * (1.0 + 0.001 * math.sin(tick / 5.0))
            high = max(open_, close) * 1.003
            low = min(open_, close) * 0.997
            bars.append(
                {
                    "timestamp": f"{day} {9 + slot * 5 // 60:02d}:{slot * 5 % 60:02d}:00",
                    "trading_day": day,
                    "date": day,
                    "open": open_,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": 100_000.0,
                }
            )
    return bars


def _grid(levels: list[float], k: float) -> dict:
    return {
        "capital": 100_000.0,
        "shares_per_grid": 100,
        "levels": [level * (0.9 + 0.02 * k) for level in levels],
        "gap_pct": 1.0,
    }


def _run_trials(prepared: engine.PreparedBars, levels: list[float]) -> None:
    for trial in range(TRIALS):
        k = 0.5 + 0.05 * (trial % 21)
        stop = (0.0, 3.0, 5.0, 8.0)[trial % 4]
        engine.run_backtest(
            prepared,
            _grid(levels, k),
            0.025,
            5.0,
            stop_loss_pct=stop,
            slippage_pct=0.05,
            max_positions=8,
            price_limit_pct=9.9,
            stamp_tax_rate=0.0005,
            transfer_fee_pct=0.001,
            t_plus=1,
            record_trades=False,
            daily_equity_only=True,
        )


def test_hot_loop_call_count_and_memory_budget():
    all_bars = _synthetic_bars()
    assert len(all_bars) == 34_560, "基准数据应为合成 3 年（720 日 × 48 根）"
    window = all_bars[:WINDOW_BARS]
    prepared = engine.prepare_bars(window)
    levels = [10.0 * (1.0 + 0.01 * index) for index in range(20)]

    profiler = cProfile.Profile()
    profiler.enable()
    _run_trials(prepared, levels)
    profiler.disable()
    stats = pstats.Stats(profiler)
    assert stats.total_calls < MAX_CALLS, (
        f"热循环函数调用 {stats.total_calls} 未达到相对基线 "
        f"{BASELINE_CALLS} 的 2.5x 降幅（上限 {MAX_CALLS}）"
    )

    tracemalloc.start()
    _run_trials(prepared, levels)
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert peak / (1024 * 1024) <= MAX_PEAK_MB, f"峰值内存增量 {peak} 字节超过 20MB"


def test_hot_loop_wall_time_sanity():
    all_bars = _synthetic_bars()
    prepared = engine.prepare_bars(all_bars[:WINDOW_BARS])
    levels = [10.0 * (1.0 + 0.01 * index) for index in range(20)]
    # 预热一次，避免把首次解释器/JIT 冷启动计入。
    _run_trials(prepared, levels)
    started = time.perf_counter()
    _run_trials(prepared, levels)
    elapsed = time.perf_counter() - started
    assert elapsed < WALL_TIME_SANITY_SECONDS, (
        f"24 次试验耗时 {elapsed:.3f}s，超过宽限上限 {WALL_TIME_SANITY_SECONDS}s"
    )
