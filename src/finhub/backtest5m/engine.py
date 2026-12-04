"""自包含事件驱动网格回测引擎（5 分钟 / 日线 bar 通用）。

由 ``finhub/core/backtest.py`` 复制后改为本包自包含实现，不 import
``finhub.core`` / ``finhub.services`` 等模块。保持以下不变量：

- 买入不能透支现金（不足则跳过该格买单，计入 ``skipped_buys``）；
- 一字板封死导致无法撮合的买单也并入 ``skipped_buys``，并单独记录在
  ``limit_locked_buys``；封死的卖单记录在 ``limit_locked_sells``；
- T+1：按 ``trading_day`` 判断，当日买入的仓位当日不可卖出；
- 权益恒等式 ``cash + holdings == capital + net_profit``；
- 已实现盈亏 + 未实现盈亏（扣除未平仓买入佣金）== 净利润；
- 破网止损触发后清仓并停止新交易，当日买入仓位留待后续交易日；
- 最低佣金、卖出印花税（0.05%，2023-08-28 后税率）与双边滑点计入；
- 涨跌停：``price_limit_pct`` > 0 时，若某根 bar 高开低收完全走平（high == low）
  且相对**前一交易日收盘价**的涨跌幅已达到该阈值，视为一字板锁死，
  该 bar 不撮合（A 股主板 10%、创业板/科创板 20%、ST 5%）；
- 停牌/无成交：``volume <= 0`` 的 bar 只记录权益，不撮合买卖；
  ``volume`` 缺失时保持旧行为（按正常 bar 撮合），兼容历史调用方。

bar 字段：``timestamp`` / ``trading_day`` / ``open`` / ``high`` / ``low`` /
``close`` / ``volume``（日线可只有 ``date``，用 ``trading_day`` 或 ``date`` 均可）。
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right

TRADING_DAYS = 243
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
    """每格往返成本率（%）= (买入佣金 + 卖出佣金 + 卖出印花税 + 每边过户费 × 2) / 金额 × 100。"""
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
        "price_limit_pct": 0.0,
        "limit_locked_bars": 0,
        "limit_locked_days": [],
        "limit_locked_buys": 0,
        "limit_locked_sells": 0,
        "equity_curve": [],
        "trades": [],
    }


def _annualized_pct(final_equity: float, capital: float, trading_days: int) -> float:
    """年化收益率（%），对短窗口的极端复利做溢出保护。"""
    if capital <= 0 or trading_days <= 0:
        return 0.0
    if final_equity <= 0:
        return -100.0
    ratio = final_equity / capital
    exponent = TRADING_DAYS / trading_days
    try:
        value = ratio**exponent
    except OverflowError:
        return 1e12
    if not math.isfinite(value):
        return 1e12
    return (value - 1.0) * 100.0


def run_backtest(
    klines: list[dict],
    grid: dict,
    fee_pct: float,
    min_fee: float = 0.0,
    init_position_pct: float = 0.0,
    stop_loss_pct: float = 5.0,
    slippage_pct: float = 0.0,
    max_positions: int = 0,
    price_limit_pct: float = 0.0,
    stamp_tax_rate: float = STAMP_TAX,
    transfer_fee_pct: float = 0.0,
    t_plus: int = 1,
    record_trades: bool = True,
    daily_equity_only: bool = False,
    auto_base_from_price: bool = False,
) -> dict:
    """事件驱动回测。

    - ``slippage_pct``：单边滑点（%），买入成交价 ×(1+滑点)，卖出 ×(1-滑点)；
    - ``max_positions``：最大同时持仓格数（<=0 表示不限制）；
    - ``price_limit_pct``：涨跌停阈值（%），<=0 关闭；一字板锁死的 bar 不撮合；
    - ``volume``：bar 成交量为 0/负值时视为停牌/无成交，该 bar 只记权益不撮合；
    - ``stamp_tax_rate``：卖出印花税率（小数，默认 A 股股票 0.0005；ETF/可转债传 0.0）；
    - ``transfer_fee_pct``：每边过户费率（%），买入、卖出各计一次；A 股股票 0.001，
      ETF/可转债传 0.0；
    - 返回字段与 ``finhub/core/backtest.py`` 保持一致，并新增 ``trades`` 明细。

    .. versionchanged:: 参数语义明确为「单边（每边）费率」。旧调用方若按
       「双边总费率」传参，需要将费率减半，否则会重复计费一倍。
    """
    out = _empty_backtest()
    if not klines:
        return out
    limit_pct = max(float(price_limit_pct or 0.0), 0.0)
    out["price_limit_pct"] = limit_pct
    stamp_rate = max(float(stamp_tax_rate if stamp_tax_rate is not None else STAMP_TAX), 0.0)
    transfer_rate = max(float(transfer_fee_pct or 0.0), 0.0) / 100.0
    capital = float(grid.get("capital") or 0)
    shares = int(grid.get("shares_per_grid") or 0)
    levels = list(grid.get("levels") or [])
    if capital <= 0 or shares <= 0 or len(levels) < 2:
        return out

    slip = max(float(slippage_pct or 0.0), 0.0) / 100.0
    max_positions = int(max_positions or 0)
    t_plus_days = max(int(t_plus), 0)
    can_sell_day = (lambda buy_day, cur_day: (buy_day < cur_day) if t_plus_days > 0 else True)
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
    trades: list[dict] = []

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

    def _record_buy(
        idx: int,
        fill: float,
        amount: float,
        fee: float,
        transfer_fee: float,
        current_day: str,
        stamp: str,
        reason: str,
        level_price: float,
        qty: int,
    ) -> None:
        if not record_trades:
            return
        trades.append(
            {
                "timestamp": stamp,
                "trading_day": current_day,
                "side": "buy",
                "reason": reason,
                "level_index": idx,
                "level_price": round(level_price, 4),
                "price": round(fill, 4),
                "shares": qty,
                "amount": round(amount, 2),
                "fee": round(fee, 2),
                "transfer_fee": round(transfer_fee, 4),
                "stamp_tax": 0.0,
                "pnl": 0.0,
            }
        )

    def do_buy(idx: int, current_day: str, stamp: str) -> None:
        nonlocal cash, total_fees, turnover, buy_count, skipped_buys
        if idx in positions:
            return
        if max_positions > 0 and holding_count() >= max_positions:
            skipped_buys += 1
            return
        level = buyable[idx]
        fill = level * (1 + slip)
        amount = fill * shares
        fee = commission(amount, fee_pct, min_fee)
        xfer = amount * transfer_rate
        cost = amount + fee + xfer
        if cost > cash + 1e-9:
            skipped_buys += 1
            return
        cash -= cost
        total_fees += fee + xfer
        turnover += amount
        buy_count += 1
        positions[idx] = {
            "price": fill,
            "buy_day": current_day,
            "shares": shares,
            "buy_fee": fee + xfer,
        }
        _record_buy(idx, fill, amount, fee, xfer, current_day, stamp, "grid", level, shares)
        update_high_water()

    def do_sell(
        idx: int, price: float, current_day: str, stamp: str, reason: str
    ) -> None:
        nonlocal cash, total_fees, turnover, sell_count, rounds, realized_pnl
        nonlocal realized_trades, win_count, loss_count, gross_profit, gross_loss
        pos = positions.pop(idx)
        fill = price * (1 - slip)
        amount = fill * pos["shares"]
        fee = commission(amount, fee_pct, min_fee)
        stamp_tax = amount * stamp_rate
        xfer = amount * transfer_rate
        proceeds = amount - fee - stamp_tax - xfer
        cash += proceeds
        total_fees += fee + stamp_tax + xfer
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
        if record_trades:
            trades.append(
                {
                    "timestamp": stamp,
                    "trading_day": current_day,
                    "side": "sell",
                    "reason": reason,
                    "level_index": idx,
                    "price": round(fill, 4),
                    "shares": pos["shares"],
                    "amount": round(amount, 2),
                    "fee": round(fee, 2),
                    "transfer_fee": round(xfer, 4),
                    "stamp_tax": round(stamp_tax, 4),
                    "pnl": round(trade_pnl, 2),
                    "pnl_pct": (
                        round(
                            trade_pnl
                            / (pos["price"] * pos["shares"] + pos["buy_fee"])
                            * 100.0,
                            4,
                        )
                        if pos["price"] * pos["shares"] + pos["buy_fee"] > 0
                        else 0.0
                    ),
                }
            )

    def do_sell_base(
        price: float, current_day: str, stamp: str, reason: str
    ) -> None:
        nonlocal cash, total_fees, turnover, sell_count, realized_pnl, base_lot
        nonlocal realized_trades, win_count, loss_count, gross_profit, gross_loss
        if not base_lot:
            return
        lot = base_lot
        fill = price * (1 - slip)
        amount = fill * lot["shares"]
        fee = commission(amount, fee_pct, min_fee)
        stamp_tax = amount * stamp_rate
        xfer = amount * transfer_rate
        proceeds = amount - fee - stamp_tax - xfer
        cash += proceeds
        total_fees += fee + stamp_tax + xfer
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
        if record_trades:
            trades.append(
                {
                    "timestamp": stamp,
                    "trading_day": current_day,
                    "side": "sell",
                    "reason": reason,
                    "level_index": -1,
                    "price": round(fill, 4),
                    "shares": lot["shares"],
                    "amount": round(amount, 2),
                    "fee": round(fee, 2),
                    "transfer_fee": round(xfer, 4),
                    "stamp_tax": round(stamp_tax, 4),
                    "pnl": round(trade_pnl, 2),
                    "pnl_pct": (
                        round(
                            trade_pnl
                            / (lot["price"] * lot["shares"] + lot["buy_fee"])
                            * 100.0,
                            4,
                        )
                        if lot["price"] * lot["shares"] + lot["buy_fee"] > 0
                        else 0.0
                    ),
                }
            )
        base_lot = None

    def liquidate(price: float, current_day: str, stamp: str, reason: str) -> None:
        for idx in sorted(list(positions.keys())):
            if can_sell_day(positions[idx]["buy_day"], current_day):
                do_sell(idx, price, current_day, stamp, reason)
        if base_lot and can_sell_day(base_lot["buy_day"], current_day):
            do_sell_base(price, current_day, stamp, reason)

    first_open = klines[0]["open"]
    if auto_base_from_price and first_open > 0:
        # 单网格按当前价格对应的上方待卖格数自动建底仓，每格固定 shares（如 100 股）
        for idx, lv in enumerate(buyable):
            if lv >= first_open:
                if max_positions > 0 and holding_count() >= max_positions:
                    break
                fill = first_open * (1 + slip)
                amount = fill * shares
                fee = commission(amount, fee_pct, min_fee)
                xfer = amount * transfer_rate
                cost = amount + fee + xfer
                if cost > cash + 1e-9:
                    skipped_buys += 1
                    break
                cash -= cost
                total_fees += fee + xfer
                turnover += amount
                buy_count += 1
                out["init_cost"] += cost
                positions[idx] = {
                    "price": fill,
                    "buy_day": "",
                    "shares": shares,
                    "buy_fee": fee + xfer,
                }
                _record_buy(
                    idx,
                    fill,
                    amount,
                    fee,
                    xfer,
                    _bar_day(klines[0]),
                    _bar_stamp(klines[0]),
                    "init_grid",
                    lv,
                    shares,
                )
                update_high_water()
    elif init_position_pct > 0 and first_open > 0:
        budget = capital * min(init_position_pct, 1.0)
        init_shares = math.floor(
            budget / (first_open * (1 + fee_pct / 100.0)) / 100
        ) * 100
        if init_shares > 0:
            fill = first_open * (1 + slip)
            amount = fill * init_shares
            fee = commission(amount, fee_pct, min_fee)
            xfer = amount * transfer_rate
            cost = amount + fee + xfer
            if cost <= cash + 1e-9:
                cash -= cost
                total_fees += fee + xfer
                turnover += amount
                target = next(
                    (lv for lv in levels if lv >= fill * (1 + gap_frac)),
                    max(levels[-1], fill * (1 + gap_frac)),
                )
                base_lot = {
                    "price": fill,
                    "buy_day": "",
                    "shares": init_shares,
                    "buy_fee": fee + xfer,
                    "target": target,
                }
                buy_count += 1
                out["init_cost"] = cost
                _record_buy(
                    -1,
                    fill,
                    amount,
                    fee,
                    xfer,
                    _bar_day(klines[0]),
                    _bar_stamp(klines[0]),
                    "init",
                    first_open,
                    init_shares,
                )
                update_high_water()

    prev_close: float | None = None
    peak_equity = capital
    inline_mdd_pct = 0.0

    def record_bar(close: float, day: str, stamp: str) -> None:
        nonlocal min_equity_pnl, min_unrealized_pnl, peak_equity, inline_mdd_pct
        pv = position_value(close)
        equity = cash + pv
        eq_rounded = round(equity, 2)
        if eq_rounded > peak_equity:
            peak_equity = eq_rounded
        elif peak_equity > 0:
            dd = (peak_equity - eq_rounded) / peak_equity * 100.0
            if dd > inline_mdd_pct:
                inline_mdd_pct = dd
        min_equity_pnl = min(min_equity_pnl, equity - capital)
        unreal = sum((close - p["price"]) * p["shares"] for p in positions.values())
        if base_lot:
            unreal += (close - base_lot["price"]) * base_lot["shares"]
        min_unrealized_pnl = min(min_unrealized_pnl, unreal)
        if daily_equity_only:
            if equity_curve and equity_curve[-1]["trading_day"] == day:
                equity_curve[-1]["equity"] = eq_rounded
            else:
                equity_curve.append({"trading_day": day, "equity": eq_rounded})
        else:
            equity_curve.append(
                {
                    "date": stamp,
                    "timestamp": stamp,
                    "trading_day": day,
                    "equity": eq_rounded,
                    "price": close,
                    "close": close,
                    "position_value": round(pv, 2),
                }
            )
        update_high_water()

    last_day: str | None = None
    day_close: float | None = None
    prev_day_close: float | None = None
    limit_locked_bars = 0
    limit_locked_days: list[str] = []
    limit_locked_buys = 0
    limit_locked_sells = 0

    unpacked = [
        (bar["open"], bar["close"], bar["high"], bar["low"], bar.get("volume"),
         _bar_day(bar), _bar_stamp(bar))
        for bar in klines
    ]

    for o, c, h, low, volume, current_day, stamp in unpacked:

        if last_day is None:
            last_day = current_day
        elif current_day != last_day:
            if day_close is not None:
                prev_day_close = day_close
            last_day = current_day
            day_close = None
        day_close = c

        # 停牌/无成交 bar：只记录权益，不撮合。volume 缺失（历史调用方）保持兼容。
        if volume is not None and float(volume) <= 0:
            record_bar(c, current_day, stamp)
            prev_close = c
            continue

        # 涨跌停一字板：相对前一交易日收盘已到阈值且整根 bar 无振幅 → 无法撮合
        if limit_pct > 0 and prev_day_close and prev_day_close > 0:
            flat_bar = (h - low) <= 1e-9
            move_pct = abs(c / prev_day_close - 1.0) * 100.0
            if flat_bar and move_pct >= limit_pct - 1e-9:
                limit_locked_bars += 1
                if current_day not in limit_locked_days:
                    limit_locked_days.append(current_day)
                # 一字板锁死时，路径上本应触发的档位无法撮合：
                # 跌停封死会阻止买单，涨停封死会阻止卖单。两类都显式计数，
                # 其中被锁死的买单同时并入 ``skipped_buys``（与资金不足/持仓上限
                # 跳过共用同一「未成交买单」口径），避免边界只记录 bar 数却看不到
                # 真实被阻塞的委托。
                if c < prev_day_close:
                    for i, level in enumerate(buyable):
                        if i not in positions and c < level <= prev_day_close:
                            limit_locked_buys += 1
                            skipped_buys += 1
                elif c > prev_day_close:
                    for j in range(1, len(levels)):
                        i = j - 1
                        pos = positions.get(i)
                        if (
                            pos
                            and can_sell_day(pos["buy_day"], current_day)
                            and prev_day_close < levels[j] <= c
                        ):
                            limit_locked_sells += 1
                    if (
                        base_lot
                        and can_sell_day(base_lot["buy_day"], current_day)
                        and prev_day_close < base_lot["target"] <= c
                    ):
                        limit_locked_sells += 1
                record_bar(c, current_day, stamp)
                prev_close = c
                continue

        # 涨跌停价位（仅用于非一字板下的单向成交保护）
        limit_down_px = (
            prev_day_close * (1.0 - limit_pct / 100.0)
            if limit_pct > 0 and prev_day_close and prev_day_close > 0
            else None
        )

        if trading_stopped:
            if (positions or base_lot) and (limit_down_px is None or o > limit_down_px + 1e-9):
                liquidate(o, current_day, stamp, "stop_liquidation")
            record_bar(c, current_day, stamp)
            prev_close = c
            continue

        # 开盘即跌破止损线：若未封死跌停则按开盘价清仓；封死跌停则标记停牌/止损待后续开板清仓
        if stop_price is not None and o <= stop_price:
            if limit_down_px is None or o > limit_down_px + 1e-9:
                liquidate(o, current_day, stamp, "stop")
            trading_stopped = True
            stop_triggered = True
            stop_date = stamp
            stop_fill_price = o if (limit_down_px is None or o > limit_down_px + 1e-9) else 0.0
            record_bar(c, current_day, stamp)
            prev_close = c
            continue

        # 开盘时，已持有仓位的卖价若已低于开盘价（含 T+1 解锁与跳空），立即按开盘价卖出
        for i in range(len(buyable)):
            pos = positions.get(i)
            if pos and can_sell_day(pos["buy_day"], current_day) and levels[i + 1] <= o:
                do_sell(i, o, current_day, stamp, "grid_gap")
        if base_lot and can_sell_day(base_lot["buy_day"], current_day) and base_lot["target"] <= o:
            do_sell_base(o, current_day, stamp, "grid_gap")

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
                            do_buy(i, current_day, stamp)
                    can_liquidate = limit_down_px is None or stop_price > limit_down_px + 1e-9
                    if can_liquidate:
                        liquidate(stop_price, current_day, stamp, "stop")
                    trading_stopped = True
                    stop_triggered = True
                    stop_date = stamp
                    stop_fill_price = stop_price if can_liquidate else 0.0
                    stopped_today = True
                    break
                # 正常下跌：只遍历本段实际穿越的档位
                hi = bisect_right(buyable, prev)
                lo = bisect_left(buyable, p)
                for i in range(hi - 1, lo - 1, -1):
                    if i not in positions:
                        do_buy(i, current_day, stamp)
            elif p > prev:
                # 上涨段：只遍历本段实际穿越的卖价
                hi = bisect_right(levels, p)
                lo = bisect_right(levels, prev)
                for j in range(lo, hi):
                    i = j - 1
                    pos = positions.get(i)
                    if pos and can_sell_day(pos["buy_day"], current_day):
                        do_sell(i, levels[j], current_day, stamp, "grid")
                if base_lot and can_sell_day(base_lot["buy_day"], current_day):
                    target = base_lot["target"]
                    if prev < target <= p:
                        do_sell_base(target, current_day, stamp, "grid")

        record_bar(c, current_day, stamp)
        prev_close = c
        if stopped_today:
            # 当日买入的仓位受 T+1 限制，留待后续交易日清仓
            continue

    final_close = klines[-1]["close"]
    final_pv = position_value(final_close)
    final_equity = cash + final_pv
    net_profit = final_equity - capital
    trading_days = len({_bar_day(bar) for bar in klines})

    max_drawdown_pct = inline_mdd_pct

    annual_pct = _annualized_pct(final_equity, capital, trading_days)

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
            "price_limit_pct": limit_pct,
            "limit_locked_bars": limit_locked_bars,
            "limit_locked_days": limit_locked_days,
            "limit_locked_buys": limit_locked_buys,
            "limit_locked_sells": limit_locked_sells,
            "equity_curve": equity_curve,
            "trades": trades,
        }
    )
    return out
