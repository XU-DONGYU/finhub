"""网格回测：费用、现金约束、T+1、破网止损、权益曲线。

逐行移植旧 ``grid_analyzer/utils/finance.py`` 与 ``grid_analyzer/backtest/engine.py``，
保持不变量与字段口径一致：
- 买入不能透支现金（不足则跳过该格买单并计入 ``skipped_buys``）；
- 当日买入的仓位当日不可卖出（T+1，按 ``trading_day`` 判断）；
- 权益恒等式 ``cash + holdings == capital + net_profit``；
- 已实现盈亏 + 未实现盈亏 == 净利润；
- 破网止损触发后清仓并停止新交易，当日买入仓位留待后续交易日；
- 最低佣金与卖出印花税计入。
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right

from .indicators_vol import TRADING_DAYS

STAMP_TAX = 0.0005


def commission(amount: float, fee_pct: float, min_fee: float = 0.0) -> float:
    """单笔佣金 = max(金额 × 费率, 最低佣金)。"""
    if amount <= 0:
        return 0.0
    return max(amount * fee_pct / 100.0, min_fee)


def round_trip_cost_pct(
    amount: float,
    fee_pct: float,
    min_fee: float = 0.0,
    *,
    stamp_tax_rate: float = STAMP_TAX,
    transfer_fee_pct: float = 0.0,
) -> float:
    """每格往返成本率（%）= (买入佣金 + 卖出佣金 + 卖出印花税 + 双边过户费) / 金额 × 100。

    ``transfer_fee_pct`` 是**单边（每边）费率**（%）；本函数按买入、卖出各一次
    计费，因此往返合计为 ``transfer_fee_pct × 2``。旧调用方若按「双边总费率」
    传参，需要将费率减半。
    """
    if amount <= 0:
        return 0.0
    buy = commission(amount, fee_pct, min_fee)
    sell = commission(amount, fee_pct, min_fee)
    stamp = amount * max(float(stamp_tax_rate), 0.0)
    transfer = amount * max(float(transfer_fee_pct), 0.0) / 100.0 * 2.0
    total = buy + sell + stamp + transfer
    return total / amount * 100.0


def _bar_day(bar: dict) -> str:
    return str(bar.get("trading_day") or bar.get("date") or "")


def _bar_stamp(bar: dict) -> str:
    return str(bar.get("timestamp") or bar.get("date") or _bar_day(bar))


def _empty_backtest() -> dict:
    return {
        "rounds": 0,
        "buy_count": 0,
        "sell_count": 0,
        "net_profit": 0.0,
        "return_pct": 0.0,
        "annual_pct": 0.0,
        "max_holding_cnt": 0,
        "max_position_cost": 0.0,
        "max_drawdown_pct": 0.0,
        "end_holding": 0,
        "end_holding_qty": 0,
        "end_holding_value": 0.0,
        "end_cash": 0.0,
        "min_float_pnl": 0.0,
        "min_equity_pnl": 0.0,
        "total_fees": 0.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "skipped_buys": 0,
        "stop_triggered": False,
        "stop_date": None,
        "stop_price": 0.0,
        "stop_fill_price": 0.0,
        "init_cost": 0.0,
        "turnover": 0.0,
        "realized_trades": 0,
        "win_count": 0,
        "loss_count": 0,
        "gross_profit": 0.0,
        "gross_loss": 0.0,
        "trading_days": 0,
        "equity_curve": [],
    }


def run_backtest(
    klines: list[dict],
    grid: dict,
    fee_pct: float,
    min_fee: float = 0.0,
    init_position_pct: float = 0.0,
    stop_loss_pct: float = 5.0,
    stamp_tax_rate: float = STAMP_TAX,
    transfer_fee_pct: float = 0.0,
) -> dict:
    """
    事件驱动回测，同时支持日线和 5 分钟 bar。

    - 现金约束：买入必须由可用现金支付，现金不足则跳过该格买单
    - T+1：按 trading_day 判断，当日买入的仓位当日不可卖出
    - 跳空：以上一根 bar 收盘价为路径起点
    - 初始底仓：按首根 bar 开盘价真实扣款（默认 0）
    - 破网止损：价格击穿 lower×(1-stop_loss_pct%) 后清仓并停止交易

    ``stamp_tax_rate`` 默认保留 A 股股票卖出单边印花税口径（``STAMP_TAX``）；
    场内 ETF 免印花税，组合回测显式传 ``0.0``。``transfer_fee_pct`` 是**每边**
    费率（%），买卖各计一次，默认 ``0.0`` 保持旧调用方逐笔结果不变。
    """
    stamp_rate = max(float(stamp_tax_rate), 0.0)
    transfer_rate = max(float(transfer_fee_pct), 0.0)
    out = _empty_backtest()
    if not klines:
        return out
    capital = float(grid.get("capital") or 0)
    shares = int(grid.get("shares_per_grid") or 0)
    levels = list(grid.get("levels") or [])
    if capital <= 0 or shares <= 0 or len(levels) < 2:
        return out

    gap_frac = float(grid.get("gap_pct") or 0) / 100.0
    buyable = levels[:-1]
    cash = capital
    positions: dict[int, dict] = {}
    base_lot: dict | None = None
    total_fees = 0.0
    realized_pnl = 0.0
    realized_trades = 0
    win_count = 0
    loss_count = 0
    gross_profit = 0.0
    gross_loss = 0.0
    turnover = 0.0
    buy_count = 0
    sell_count = 0
    rounds = 0
    skipped_buys = 0
    max_holding = 0
    max_position_cost = 0.0
    min_equity_pnl = 0.0
    min_unrealized_pnl = 0.0
    stop_triggered = False
    stop_date = None
    stop_fill_price = 0.0
    trading_stopped = False
    equity_curve: list[dict] = []

    stop_price = (
        levels[0] * (1 - stop_loss_pct / 100.0)
        if stop_loss_pct and stop_loss_pct > 0
        else None
    )

    def holding_count() -> int:
        return len(positions) + (1 if base_lot else 0)

    def position_value(price: float) -> float:
        value = sum(p["shares"] * price for p in positions.values())
        if base_lot:
            value += base_lot["shares"] * price
        return value

    def cost_basis() -> float:
        value = sum(p["price"] * p["shares"] for p in positions.values())
        if base_lot:
            value += base_lot["price"] * base_lot["shares"]
        return value

    def update_high_water() -> None:
        nonlocal max_holding, max_position_cost
        max_holding = max(max_holding, holding_count())
        max_position_cost = max(max_position_cost, cost_basis())

    def do_buy(idx: int, current_day: str) -> None:
        nonlocal cash, total_fees, turnover, buy_count, skipped_buys
        if idx in positions:
            return
        lv = buyable[idx]
        amount = lv * shares
        fee = commission(amount, fee_pct, min_fee)
        transfer = amount * transfer_rate / 100.0
        cost = amount + fee + transfer
        if cost > cash + 1e-9:
            skipped_buys += 1
            return
        cash -= cost
        total_fees += fee + transfer
        turnover += amount
        buy_count += 1
        positions[idx] = {
            "price": lv,
            "buy_day": current_day,
            "shares": shares,
            "buy_fee": fee,
        }
        update_high_water()

    def do_sell(idx: int, fill: float) -> None:
        nonlocal cash, total_fees, turnover, sell_count, rounds, realized_pnl
        nonlocal realized_trades, win_count, loss_count, gross_profit, gross_loss
        pos = positions.pop(idx)
        amount = fill * pos["shares"]
        fee = commission(amount, fee_pct, min_fee)
        stamp = amount * stamp_rate
        transfer = amount * transfer_rate / 100.0
        proceeds = amount - fee - stamp - transfer
        cash += proceeds
        total_fees += fee + stamp + transfer
        turnover += amount
        sell_count += 1
        rounds += 1
        trade_pnl = proceeds - (pos["price"] * pos["shares"] + pos["buy_fee"])
        realized_pnl += trade_pnl
        realized_trades += 1
        if trade_pnl >= 0:
            win_count += 1
            gross_profit += trade_pnl
        else:
            loss_count += 1
            gross_loss += abs(trade_pnl)

    def do_sell_base(fill: float) -> None:
        nonlocal cash, total_fees, turnover, sell_count, realized_pnl, base_lot
        nonlocal realized_trades, win_count, loss_count, gross_profit, gross_loss
        if not base_lot:
            return
        lot = base_lot
        amount = fill * lot["shares"]
        fee = commission(amount, fee_pct, min_fee)
        stamp = amount * stamp_rate
        transfer = amount * transfer_rate / 100.0
        proceeds = amount - fee - stamp - transfer
        cash += proceeds
        total_fees += fee + stamp + transfer
        turnover += amount
        sell_count += 1
        trade_pnl = proceeds - (lot["price"] * lot["shares"] + lot["buy_fee"])
        realized_pnl += trade_pnl
        realized_trades += 1
        if trade_pnl >= 0:
            win_count += 1
            gross_profit += trade_pnl
        else:
            loss_count += 1
            gross_loss += abs(trade_pnl)
        base_lot = None

    def liquidate(fill: float, current_day: str) -> None:
        for idx in sorted(list(positions.keys())):
            if positions[idx]["buy_day"] < current_day:
                do_sell(idx, fill)
        if base_lot and base_lot["buy_day"] < current_day:
            do_sell_base(fill)

    first_open = klines[0]["open"]
    if init_position_pct > 0 and first_open > 0:
        budget = capital * min(init_position_pct, 1.0)
        init_shares = math.floor(
            budget / (first_open * (1 + fee_pct / 100.0)) / 100
        ) * 100
        if init_shares > 0:
            amount = first_open * init_shares
            fee = commission(amount, fee_pct, min_fee)
            transfer = amount * transfer_rate / 100.0
            cost = amount + fee + transfer
            if cost <= cash + 1e-9:
                cash -= cost
                total_fees += fee + transfer
                turnover += amount
                target = next(
                    (lv for lv in levels if lv >= first_open * (1 + gap_frac)),
                    max(levels[-1], first_open * (1 + gap_frac)),
                )
                base_lot = {
                    "price": first_open,
                    "buy_day": "",
                    "shares": init_shares,
                    "buy_fee": fee,
                    "target": target,
                }
                buy_count += 1
                out["init_cost"] = cost
                update_high_water()

    prev_close: float | None = None

    def record_bar(bar: dict) -> None:
        nonlocal min_equity_pnl, min_unrealized_pnl
        close = bar["close"]
        pv = position_value(close)
        equity = cash + pv
        min_equity_pnl = min(min_equity_pnl, equity - capital)
        unreal = sum((close - p["price"]) * p["shares"] for p in positions.values())
        if base_lot:
            unreal += (close - base_lot["price"]) * base_lot["shares"]
        min_unrealized_pnl = min(min_unrealized_pnl, unreal)
        stamp = _bar_stamp(bar)
        equity_curve.append(
            {
                "date": stamp,
                "timestamp": stamp,
                "trading_day": _bar_day(bar),
                "equity": round(equity, 2),
                "price": close,
                "position_value": round(pv, 2),
            }
        )
        update_high_water()

    for bar in klines:
        current_day = _bar_day(bar)
        o, c, h, low = bar["open"], bar["close"], bar["high"], bar["low"]

        if trading_stopped:
            if positions or base_lot:
                liquidate(o, current_day)
            record_bar(bar)
            prev_close = c
            continue

        # 开盘即跌破止损线：按开盘价清仓
        if stop_price is not None and o <= stop_price:
            liquidate(o, current_day)
            trading_stopped = True
            stop_triggered = True
            stop_date = _bar_stamp(bar)
            stop_fill_price = o
            record_bar(bar)
            prev_close = c
            continue

        # 开盘时，已持有仓位的卖价若已低于开盘价（含 T+1 解锁与跳空），立即按开盘价卖出
        for i in range(len(buyable)):
            pos = positions.get(i)
            if pos and pos["buy_day"] < current_day and levels[i + 1] <= o:
                do_sell(i, o)
        if base_lot and base_lot["buy_day"] < current_day and base_lot["target"] <= o:
            do_sell_base(o)

        start = prev_close if prev_close is not None else o
        if c >= o:
            path = [start, o, low, h, c]
        else:
            path = [start, o, h, low, c]

        stopped_today = False
        for prev, p in zip(path, path[1:]):
            if p < prev:
                # 下跌段：先处理止损线以上的买单，再触发止损
                if stop_price is not None and p <= stop_price < prev:
                    hi = bisect_right(buyable, prev)
                    lo = bisect_right(buyable, stop_price)
                    for i in range(hi - 1, lo - 1, -1):
                        if i not in positions:
                            do_buy(i, current_day)
                    liquidate(stop_price, current_day)
                    trading_stopped = True
                    stop_triggered = True
                    stop_date = _bar_stamp(bar)
                    stop_fill_price = stop_price
                    stopped_today = True
                    break
                # 正常下跌：只遍历本段实际穿越的档位
                hi = bisect_right(buyable, prev)
                lo = bisect_left(buyable, p)
                for i in range(hi - 1, lo - 1, -1):
                    if i not in positions:
                        do_buy(i, current_day)
            elif p > prev:
                # 上涨段：只遍历本段实际穿越的卖价
                hi = bisect_right(levels, p)
                lo = bisect_right(levels, prev)
                for j in range(lo, hi):
                    i = j - 1
                    pos = positions.get(i)
                    if pos and pos["buy_day"] < current_day:
                        do_sell(i, levels[j])
                if base_lot and base_lot["buy_day"] < current_day:
                    target = base_lot["target"]
                    if prev < target <= p:
                        do_sell_base(target)

        record_bar(bar)
        prev_close = c
        if stopped_today:
            # 当日买入的仓位受 T+1 限制，留待后续交易日清仓
            continue

    final_close = klines[-1]["close"]
    final_pv = position_value(final_close)
    final_equity = cash + final_pv
    net_profit = final_equity - capital
    trading_days = len({_bar_day(bar) for bar in klines})

    peak = capital
    max_drawdown_pct = 0.0
    for pt in equity_curve:
        eq = pt["equity"]
        peak = max(peak, eq)
        if peak > 0:
            max_drawdown_pct = max(max_drawdown_pct, (peak - eq) / peak * 100)

    if capital > 0 and final_equity > 0 and trading_days > 0:
        annual_pct = ((final_equity / capital) ** (TRADING_DAYS / trading_days) - 1) * 100
    else:
        annual_pct = -100.0 if final_equity <= 0 else 0.0

    out.update(
        {
            "rounds": rounds,
            "buy_count": buy_count,
            "sell_count": sell_count,
            "net_profit": net_profit,
            "return_pct": net_profit / capital * 100 if capital else 0,
            "annual_pct": annual_pct,
            "max_holding_cnt": max_holding,
            "max_position_cost": max_position_cost,
            "max_drawdown_pct": max_drawdown_pct,
            "end_holding": holding_count(),
            "end_holding_qty": sum(p["shares"] for p in positions.values())
            + (base_lot["shares"] if base_lot else 0),
            "end_holding_value": final_pv,
            "end_cash": cash,
            "min_float_pnl": min_unrealized_pnl,
            "min_equity_pnl": min_equity_pnl,
            "total_fees": total_fees,
            "realized_pnl": realized_pnl,
            "unrealized_pnl": net_profit - realized_pnl,
            "skipped_buys": skipped_buys,
            "stop_triggered": stop_triggered,
            "stop_date": stop_date,
            "stop_price": stop_price or 0.0,
            "stop_fill_price": stop_fill_price,
            "turnover": turnover,
            "realized_trades": realized_trades,
            "win_count": win_count,
            "loss_count": loss_count,
            "gross_profit": gross_profit,
            "gross_loss": gross_loss,
            "trading_days": trading_days,
            "equity_curve": equity_curve,
        }
    )
    return out
