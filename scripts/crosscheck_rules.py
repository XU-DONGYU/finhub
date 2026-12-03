"""A 股交易规则对齐脚本（RQAlpha 可选）。

用途：把 ``finhub.backtest5m.engine`` 的 A 股撮合语义（T+1、最低佣金、
卖出印花税、滑点方向、涨跌停一字板）用可执行的黄金用例核对一遍，
并在安装了 RQAlpha 且存在回测数据包时给出下一步对齐命令。

用法::

    python scripts/crosscheck_rules.py            # 仅内置规则核对
    python scripts/crosscheck_rules.py --rqalpha  # 额外检测 RQAlpha 可用性

退出码：0 表示全部规则通过；1 表示存在规则回归（可直接接 CI）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.backtest5m import engine  # noqa: E402

GRID = {
    "capital": 100_000.0,
    "shares_per_grid": 100,
    "levels": [90.0, 95.0, 100.0, 105.0, 110.0],
    "gap_pct": 5.0,
    "anchor_price": 100.0,
}


def bar(day: str, hhmm: str, o: float, h: float, low: float, c: float) -> dict:
    return {
        "timestamp": f"{day} {hhmm}:00",
        "trading_day": day,
        "open": o,
        "high": h,
        "low": low,
        "close": c,
        "volume": 1_000_000.0,
        "amount": 100_000_000.0,
    }


def run(bars: list[dict], **kwargs) -> dict:
    return engine.run_backtest(bars, dict(GRID), 0.025, 5.0, **kwargs)


def check_t_plus_1() -> tuple[bool, str]:
    bars = [
        bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        bar("2024-01-02", "10:00", 95.0, 110.0, 95.0, 108.0),
        bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = run(bars, stop_loss_pct=0.0)
    same_day = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-02"
    ]
    next_day = [
        trade
        for trade in result["trades"]
        if trade["side"] == "sell" and trade["trading_day"] == "2024-01-03"
    ]
    ok = not same_day and bool(next_day)
    return ok, f"当日卖出 {len(same_day)} 笔（应为 0）｜次日卖出 {len(next_day)} 笔（应 >0）"


def check_commission() -> tuple[bool, str]:
    small = engine.commission(1_000.0, 0.025, 5.0)
    large = engine.commission(100_000.0, 0.025, 5.0)
    ok = small == 5.0 and abs(large - 25.0) < 1e-9
    return ok, f"1 万元佣金 {small:.2f}（应 5.00）｜10 万元佣金 {large:.2f}（应 25.00）"


def check_stamp_tax() -> tuple[bool, str]:
    rt = engine.round_trip_cost_pct(100_000.0, 0.025, 5.0)
    bars = [
        bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = run(bars, stop_loss_pct=0.0)
    buys = [t for t in result["trades"] if t["side"] == "buy"]
    sells = [t for t in result["trades"] if t["side"] == "sell"]
    buy_clean = all(t["stamp_tax"] == 0.0 for t in buys)
    sell_ok = all(
        abs(t["stamp_tax"] - round(t["amount"] * engine.STAMP_TAX, 4)) < 1e-6
        for t in sells
    )
    ok = abs(rt - 0.1) < 1e-9 and buy_clean and sell_ok and bool(buys and sells)
    return ok, (
        f"往返成本 {rt:.4f}%（应 0.1%）｜买入印花税为 0={buy_clean}｜"
        f"卖出印花税按 0.05%={sell_ok}"
    )


def check_price_limit() -> tuple[bool, str]:
    bars = [
        bar("2024-01-02", "09:35", 100.0, 100.0, 100.0, 100.0),
        bar("2024-01-03", "09:35", 90.0, 90.0, 90.0, 90.0),
        bar("2024-01-03", "09:40", 90.0, 90.0, 90.0, 90.0),
        bar("2024-01-04", "09:35", 91.0, 92.0, 90.0, 91.0),
    ]
    locked = run(bars, stop_loss_pct=0.0, price_limit_pct=10.0)
    unlocked = run(bars, stop_loss_pct=0.0, price_limit_pct=0.0)
    day2_buys_locked = [
        t for t in locked["trades"] if t["side"] == "buy" and t["trading_day"] == "2024-01-03"
    ]
    day2_buys_unlocked = [
        t
        for t in unlocked["trades"]
        if t["side"] == "buy" and t["trading_day"] == "2024-01-03"
    ]
    ok = (
        locked["limit_locked_bars"] == 2
        and not day2_buys_locked
        and bool(day2_buys_unlocked)
    )
    return ok, (
        f"一字板 bar {locked['limit_locked_bars']} 根（应 2）｜"
        f"锁死日成交 {len(day2_buys_locked)} 笔（应 0）｜"
        f"关闭限制后成交 {len(day2_buys_unlocked)} 笔（应 >0）"
    )


def check_slippage() -> tuple[bool, str]:
    bars = [
        bar("2024-01-02", "09:35", 100.0, 100.0, 90.0, 95.0),
        bar("2024-01-03", "09:35", 108.0, 110.0, 107.0, 109.0),
    ]
    result = run(bars, stop_loss_pct=0.0, slippage_pct=1.0)
    buy = next(t for t in result["trades"] if t["side"] == "buy")
    sell = next(t for t in result["trades"] if t["side"] == "sell")
    ok = (
        buy["price"] > buy["level_price"]
        and abs(sell["price"] - 108.0 * 0.99) < 1e-6
    )
    return ok, (
        f"买入价 {buy['price']:.3f} > 档位 {buy['level_price']:.3f}｜"
        f"卖出价 {sell['price']:.3f} = 108×0.99"
    )


def probe_rqalpha() -> None:
    print("\n[RQAlpha 对齐检测]")
    try:
        import rqalpha  # type: ignore

        print(f"  rqalpha 已安装：{getattr(rqalpha, '__version__', '?')}")
    except Exception as exc:  # noqa: BLE001 - 仅探测
        print(f"  rqalpha 不可用（{type(exc).__name__}: {exc}）")
        print("  安装：pip install rqalpha；数据包：rqalpha download-bundle")
        print("  说明：官方免费数据包仅 A 股日线，5 分钟需自建数据源（见 docs/RQALPHA-CHECKLIST.md）")
        return
    bundle = Path.home() / ".rqalpha" / "bundle"
    print(f"  数据包目录：{bundle}（存在={bundle.exists()}）")
    if bundle.exists():
        print("  下一步：把同一网格策略的日线版本写成 rqalpha 策略，对比交易日期/费用/回撤")
    else:
        print("  下一步：rqalpha download-bundle 后再做日线版本对齐")


def main() -> int:
    parser = argparse.ArgumentParser(description="A 股规则黄金用例核对")
    parser.add_argument("--rqalpha", action="store_true", help="额外检测 RQAlpha 可用性")
    args = parser.parse_args()

    checks = [
        ("T+1 当日买入不可卖出", check_t_plus_1),
        ("佣金（万 2.5，最低 5 元）", check_commission),
        ("卖出印花税 0.05%（2023-08-28 后）", check_stamp_tax),
        ("涨跌停一字板不撮合", check_price_limit),
        ("双边滑点方向", check_slippage),
    ]
    failures = 0
    print("A 股规则核对（finhub.backtest5m.engine）")
    print("-" * 78)
    for name, func in checks:
        try:
            ok, detail = func()
        except Exception as exc:  # noqa: BLE001 - 报告而不是崩溃
            ok, detail = False, f"{type(exc).__name__}: {exc}"
        failures += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] {name}\n       {detail}")
    print("-" * 78)
    print(f"结论：{len(checks) - failures}/{len(checks)} 项通过")

    if args.rqalpha:
        probe_rqalpha()
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
