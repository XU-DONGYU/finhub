"""自包含事件驱动网格回测引擎（5 分钟 / 日线 bar 通用）。

由 ``finhub/core/backtest.py`` 复制后改为本包自包含实现，不 import
``finhub.core`` / ``finhub.services`` 等模块。保持以下不变量：

- 买入不能透支现金（不足则跳过该格买单，计入 ``skipped_buys``）；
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
import threading
from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from typing import Any

try:
    from . import _engine_c  # type: ignore[attr-defined]
except ImportError:
    _engine_c = None

_PACK_LOCK = threading.Lock()

TRADING_DAYS = 243
STAMP_TAX = 0.0005
REANCHOR_DAILY_CONTEXT_MIN = 20
REANCHOR_DAILY_CONTEXT_MAX = 250
REANCHOR_MODES = frozenset({"none", "breakout"})


def commission(amount: float, fee_pct: float, min_fee: float = 0.0) -> float:
    """单笔佣金 = max(金额 × 费率, 最低佣金)。"""
    if amount <= 0:
        return 0.0
    return max(amount * fee_pct / 100.0, min_fee)


def _commission_parts(
    amount: float, fee_pct: float, min_fee: float = 0.0
) -> tuple[float, float, float]:
    """拆解单笔佣金为 ``(实收佣金, 按费率佣金, 最低佣金补足差额)``。

    恒等式：``实收佣金 == 按费率佣金 + 补足差额``。金额为 0 时三者均为 0。
    该函数只在实际成交时调用，不进入逐 bar 热循环。
    """
    if amount <= 0:
        return 0.0, 0.0, 0.0
    rate_fee = amount * fee_pct / 100.0
    actual = rate_fee if rate_fee >= min_fee else min_fee
    return actual, rate_fee, actual - rate_fee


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


class PreparedBars:
    """一次性预编译的 bar 序列，可跨多次 :func:`run_backtest` 调用复用。

    参数高原 / 参数搜索会在同一滚动窗口内反复回测 24~84 次；每次都重新
    解包 ``list[dict]``、提取 ``trading_day`` / ``timestamp``、推导换日边界
    与前一交易日收盘价，属于纯重复劳动。``prepare_bars`` 把这些工作
    压缩成不可变元组，热循环只做数值计算。

    ``rows`` 的每个元素为
    ``(open, close, high, low, volume, trading_day, timestamp)``；
    ``prev_day_close`` 与 ``rows`` 等长，保存「前一交易日收盘价」，
    首个交易日为 ``None``。对象本身只读，调用方不得修改内部元组。
    """

    __slots__ = (
        "rows",
        "prev_day_close",
        "trading_days",
        "first_open",
        "last_close",
        "min_price",
        "max_price",
        "_c_capsule",
        "_c_days",
    )

    def __init__(
        self,
        rows: tuple[tuple[float, float, float, float, float | None, str, str], ...],
        prev_day_close: tuple[float | None, ...],
        trading_days: int,
        min_price: float = 0.0,
        max_price: float = 0.0,
    ) -> None:
        self.rows = rows
        self.prev_day_close = prev_day_close
        self.trading_days = int(trading_days)
        self.first_open = float(rows[0][0]) if rows else 0.0
        self.last_close = float(rows[-1][1]) if rows else 0.0
        self.min_price = float(min_price)
        self.max_price = float(max_price)
        self._c_capsule = None
        self._c_days = None

    def __len__(self) -> int:
        return len(self.rows)

    def __iter__(self):
        return iter(self.rows)


def prepare_bars(klines) -> PreparedBars:
    """把 ``list[dict]`` 预编译为 :class:`PreparedBars`。

    已完成预编译的对象原样返回，便于 ``run_plateau`` / ``run_optimize``
    在窗口级别只预编译一次、跨全部试验复用。解包口径与旧引擎逐字段一致：
    ``trading_day`` 优先、``date`` 兜底；``timestamp`` 优先、``date`` /
    ``trading_day`` 兜底；``volume`` 缺失保留 ``None``（兼容历史调用方）。
    """
    if isinstance(klines, PreparedBars):
        return klines
    if _engine_c is not None and isinstance(klines, (list, tuple)):
        packed = _engine_c.prepare_bars_c(klines)
        if packed is not None:
            rows_t, prev_t, td_cnt, min_p, max_p, cap, udays = packed
            obj = PreparedBars(
                rows_t,
                prev_t,
                td_cnt,
                min_price=min_p,
                max_price=max_p,
            )
            obj._c_capsule = cap
            obj._c_days = udays
            return obj
    rows: list[tuple[float, float, float, float, float | None, str, str]] = []
    prev_closes: list[float | None] = []
    days_seen: set[str] = set()
    last_day: str | None = None
    day_close: float | None = None
    prev_day_close: float | None = None
    min_price = math.inf
    max_price = -math.inf
    for bar in klines:
        day = _bar_day(bar)
        stamp = _bar_stamp(bar)
        close = bar["close"]
        open_ = bar["open"]
        high = bar["high"]
        low = bar["low"]
        volume = bar.get("volume")
        if last_day is None:
            last_day = day
        elif day != last_day:
            if day_close is not None:
                prev_day_close = day_close
            last_day = day
            day_close = None
        day_close = close
        days_seen.add(day)
        if open_ < min_price:
            min_price = open_
        if low < min_price:
            min_price = low
        if close < min_price:
            min_price = close
        if open_ > max_price:
            max_price = open_
        if high > max_price:
            max_price = high
        if close > max_price:
            max_price = close
        rows.append((open_, close, high, low, volume, day, stamp))
        prev_closes.append(prev_day_close)
    if not rows:
        min_price = 0.0
        max_price = 0.0
    return PreparedBars(
        tuple(rows),
        tuple(prev_closes),
        len(days_seen),
        min_price=min_price,
        max_price=max_price,
    )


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
        "rate_commission": 0.0,
        "min_fee_surcharge": 0.0,
        "min_fee_trades": 0,
        "min_fee_surcharge_pct": 0.0,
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
        "equity_curve": [],
        "trades": [],
        # 移网（滚动再锚定）诊断；静态模式恒为 0 / []，向后兼容旧调用方。
        "reanchor_count": 0,
        "reanchor_fees": 0.0,
        "reanchor_turnover": 0.0,
        "reanchor_events": [],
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


def _ensure_c_packed(prepared: PreparedBars) -> tuple[Any, tuple[str, ...]] | None:
    if _engine_c is None:
        return None
    cap = prepared._c_capsule
    days = prepared._c_days
    if cap is not None and days is not None:
        return cap, days
    with _PACK_LOCK:
        cap = prepared._c_capsule
        days = prepared._c_days
        if cap is None or days is None:
            cap, days = _engine_c.pack_bars(prepared.rows, prepared.prev_day_close)
            prepared._c_capsule = cap
            prepared._c_days = days
    return cap, days


def run_backtest(
    klines: list[dict] | PreparedBars,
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
    reanchor_mode: str = "none",
    reanchor_days: int = 3,
    reanchor_cooldown_days: int = 5,
    daily_bars: Sequence[dict] | None = None,
    grid_builder_params: Mapping[str, Any] | None = None,
) -> dict:
    """事件驱动回测。

    - ``slippage_pct``：单边滑点（%），买入成交价 ×(1+滑点)，卖出 ×(1-滑点)；
    - ``max_positions``：最大同时持仓格数（<=0 表示不限制）；
    - ``price_limit_pct``：涨跌停阈值（%），<=0 关闭；一字板锁死的 bar 不撮合；
    - ``volume``：bar 成交量为 0/负值时视为停牌/无成交，该 bar 只记权益不撮合；
    - ``stamp_tax_rate``：卖出印花税率（小数，默认 A 股股票 0.0005；ETF/可转债传 0.0）；
    - ``transfer_fee_pct``：每边过户费率（%），买入、卖出各计一次；A 股股票 0.001，
      ETF/可转债传 0.0；
    - ``klines`` 既接受 ``list[dict]``（内部调用 :func:`prepare_bars` 兼容旧调用方），
      也接受 :class:`PreparedBars`。参数高原 / 参数搜索应在窗口级别预编译一次，
      跨全部试验复用，避免重复解包与换日推导；
    - 返回字段与 ``finhub/core/backtest.py`` 保持一致，并新增 ``trades`` 明细；
    - ``reanchor_mode="breakout"`` 时启用滚动再锚定：仅在交易日日末确认价格连续
      ``reanchor_days`` 个交易日脱离当前网格后，于下一交易日首根可撮合 bar 的
      开盘前清旧仓、按 ``trigger_day`` 及之前的日线重算新网并重建底仓。
      默认 ``"none"`` 完全走静态快路径，不执行日线查找或日末计数，保证旧结果等价。

    .. versionchanged:: 参数语义明确为「单边（每边）费率」。旧调用方若按
       「双边总费率」传参，需要将费率减半，否则会重复计费一倍。

    .. versionchanged:: 热循环改为 O(1) 持仓标量状态；``PreparedBars``
       预编译窗口，逐笔财务结果与 ``list[dict]`` 调用完全等价。
    """
    if _engine_c is not None:
        mode = str(reanchor_mode or "none").strip().lower()
        if mode not in REANCHOR_MODES:
            raise ValueError(
                f"移网模式只能是 none（静态单次建网）或 breakout（滚动再锚定），收到：{reanchor_mode!r}"
            )
        if mode == "none":
            prepared = klines if isinstance(klines, PreparedBars) else prepare_bars(klines)
            if not prepared.rows:
                return _empty_backtest()
            limit_pct = max(float(price_limit_pct or 0.0), 0.0)
            capital = float(grid.get("capital") or 0)
            shares = int(grid.get("shares_per_grid") or 0)
            levels = tuple(grid.get("levels") or ())
            if capital <= 0 or shares <= 0 or len(levels) < 2:
                out = _empty_backtest()
                out["price_limit_pct"] = limit_pct
                return out
            packed = _ensure_c_packed(prepared)
            if packed is not None:
                capsule, unique_days = packed
                stamp_rate = max(
                    float(stamp_tax_rate if stamp_tax_rate is not None else STAMP_TAX),
                    0.0,
                )
                transfer_rate = max(float(transfer_fee_pct or 0.0), 0.0)
                gap_pct = float(grid.get("gap_pct") or 0.0)
                res = _engine_c.run_backtest_c(
                    capsule,
                    unique_days,
                    prepared.rows,
                    capital,
                    shares,
                    levels,
                    gap_pct,
                    prepared.trading_days,
                    float(fee_pct),
                    float(min_fee),
                    float(init_position_pct),
                    float(stop_loss_pct),
                    float(slippage_pct or 0.0),
                    int(max_positions or 0),
                    limit_pct,
                    stamp_rate,
                    transfer_rate,
                    int(t_plus),
                    bool(record_trades),
                    bool(daily_equity_only),
                    bool(auto_base_from_price),
                )
                if res is not None:
                    return res

    return _run_backtest_py(
        klines,
        grid,
        fee_pct,
        min_fee=min_fee,
        init_position_pct=init_position_pct,
        stop_loss_pct=stop_loss_pct,
        slippage_pct=slippage_pct,
        max_positions=max_positions,
        price_limit_pct=price_limit_pct,
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
        t_plus=t_plus,
        record_trades=record_trades,
        daily_equity_only=daily_equity_only,
        auto_base_from_price=auto_base_from_price,
        reanchor_mode=reanchor_mode,
        reanchor_days=reanchor_days,
        reanchor_cooldown_days=reanchor_cooldown_days,
        daily_bars=daily_bars,
        grid_builder_params=grid_builder_params,
    )


def _run_backtest_py(
    klines: list[dict] | PreparedBars,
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
    reanchor_mode: str = "none",
    reanchor_days: int = 3,
    reanchor_cooldown_days: int = 5,
    daily_bars: Sequence[dict] | None = None,
    grid_builder_params: Mapping[str, Any] | None = None,
) -> dict:
    out = _empty_backtest()
    prepared = prepare_bars(klines)
    rows = prepared.rows
    if not rows:
        return out
    limit_pct = max(float(price_limit_pct or 0.0), 0.0)
    out["price_limit_pct"] = limit_pct
    stamp_rate = max(float(stamp_tax_rate if stamp_tax_rate is not None else STAMP_TAX), 0.0)
    transfer_rate = max(float(transfer_fee_pct or 0.0), 0.0) / 100.0
    capital = float(grid.get("capital") or 0)
    shares = int(grid.get("shares_per_grid") or 0)
    levels = tuple(grid.get("levels") or ())
    if capital <= 0 or shares <= 0 or len(levels) < 2:
        return out

    mode = str(reanchor_mode or "none").strip().lower()
    if mode not in REANCHOR_MODES:
        raise ValueError(
            f"移网模式只能是 none（静态单次建网）或 breakout（滚动再锚定），收到：{reanchor_mode!r}"
        )
    reanchor_enabled = mode == "breakout"
    reanchor_days = max(int(reanchor_days), 1)
    reanchor_cooldown_days = max(int(reanchor_cooldown_days), 0)
    daily_rows: Sequence[dict] = ()
    daily_days: list[str] = []
    if reanchor_enabled:
        if not daily_bars:
            raise ValueError("滚动再锚定模式需要 daily_bars 日线序列")
        if not grid_builder_params:
            raise ValueError("滚动再锚定模式需要 grid_builder_params 建网参数")
        # 调用方（service）保证日线按 trading_day 升序；有序时直接复用只读视图，
        # 不做逐 bar 拷贝。仅对乱序输入做一次性排序兜底。
        daily_rows = daily_bars
        daily_days = [_bar_day(bar) for bar in daily_rows]
        if any(left > right for left, right in zip(daily_days, daily_days[1:])):
            order = sorted(range(len(daily_rows)), key=lambda index: daily_days[index])
            daily_rows = [daily_rows[index] for index in order]
            daily_days = [daily_days[index] for index in order]

    slip = max(float(slippage_pct or 0.0), 0.0) / 100.0
    max_positions = int(max_positions or 0)
    t_plus_days = max(int(t_plus), 0)
    gap_frac = float(grid.get("gap_pct") or 0) / 100.0
    buyable = levels[:-1]
    cash = capital
    positions: dict[int, dict] = {}
    base_lot: dict | None = None
    # O(1) 持仓标量：权益 / 浮盈 / 高水位不再逐 bar 遍历 positions。
    holding_shares = 0
    holding_cost = 0.0
    min_sell_level: float | None = None
    total_fees = 0.0
    rate_commission = 0.0
    min_fee_surcharge = 0.0
    min_fee_trades = 0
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

    # ------------------------------------------------------------------
    # 滚动再锚定状态机（仅在 reanchor_mode="breakout" 时参与循环）
    # ------------------------------------------------------------------
    current_lower = float(grid.get("lower") or levels[0])
    current_upper = float(grid.get("upper") or levels[-1])
    reanchor_count = 0
    reanchor_fees = 0.0
    reanchor_turnover = 0.0
    reanchor_events: list[dict] = []
    pending_reanchor: dict | None = None
    streak = 0
    streak_direction: str | None = None
    last_attempt_day: str | None = None
    last_reanchor_seq = -(10**9)
    tracked_day: str | None = None
    day_seq = -1
    day_last_valid_close: float | None = None
    day_has_valid = False

    def holding_count() -> int:
        return len(positions) + (1 if base_lot else 0)

    def update_high_water() -> None:
        nonlocal max_holding, max_position_cost
        count = len(positions) + (1 if base_lot else 0)
        if count > max_holding:
            max_holding = count
        if holding_cost > max_position_cost:
            max_position_cost = holding_cost

    def refresh_min_sell_level() -> None:
        nonlocal min_sell_level
        if positions:
            min_sell_level = min(levels[idx + 1] for idx in positions)
        else:
            min_sell_level = None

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
        nonlocal rate_commission, min_fee_surcharge, min_fee_trades
        nonlocal holding_shares, holding_cost
        if idx in positions:
            return
        if max_positions > 0 and (len(positions) + (1 if base_lot else 0)) >= max_positions:
            skipped_buys += 1
            return
        level = buyable[idx]
        fill = level * (1 + slip)
        amount = fill * shares
        fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
        xfer = amount * transfer_rate
        cost = amount + fee + xfer
        if cost > cash + 1e-9:
            skipped_buys += 1
            return
        cash -= cost
        rate_commission += rate_fee
        min_fee_surcharge += surcharge
        if surcharge > 0:
            min_fee_trades += 1
        total_fees += fee + xfer
        turnover += amount
        buy_count += 1
        positions[idx] = {
            "price": fill,
            "buy_day": current_day,
            "shares": shares,
            "buy_fee": fee + xfer,
        }
        holding_shares += shares
        holding_cost += fill * shares
        refresh_min_sell_level()
        _record_buy(idx, fill, amount, fee, xfer, current_day, stamp, "grid", level, shares)
        update_high_water()

    def do_sell(
        idx: int, price: float, current_day: str, stamp: str, reason: str
    ) -> None:
        nonlocal cash, total_fees, turnover, sell_count, rounds, realized_pnl
        nonlocal realized_trades, win_count, loss_count, gross_profit, gross_loss
        nonlocal rate_commission, min_fee_surcharge, min_fee_trades
        nonlocal holding_shares, holding_cost
        pos = positions.pop(idx)
        holding_shares -= pos["shares"]
        holding_cost -= pos["price"] * pos["shares"]
        refresh_min_sell_level()
        fill = price * (1 - slip)
        amount = fill * pos["shares"]
        fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
        rate_commission += rate_fee
        min_fee_surcharge += surcharge
        if surcharge > 0:
            min_fee_trades += 1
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
        nonlocal rate_commission, min_fee_surcharge, min_fee_trades
        nonlocal holding_shares, holding_cost
        if not base_lot:
            return
        lot = base_lot
        holding_shares -= lot["shares"]
        holding_cost -= lot["price"] * lot["shares"]
        fill = price * (1 - slip)
        amount = fill * lot["shares"]
        fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
        rate_commission += rate_fee
        min_fee_surcharge += surcharge
        if surcharge > 0:
            min_fee_trades += 1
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
            if t_plus_days <= 0 or positions[idx]["buy_day"] < current_day:
                do_sell(idx, price, current_day, stamp, reason)
        if base_lot and (t_plus_days <= 0 or base_lot["buy_day"] < current_day):
            do_sell_base(price, current_day, stamp, reason)

    first_open = prepared.first_open
    if auto_base_from_price and first_open > 0:
        # 单网格按当前价格对应的上方待卖格数自动建底仓，每格固定 shares（如 100 股）
        for idx, lv in enumerate(buyable):
            if lv >= first_open:
                if max_positions > 0 and holding_count() >= max_positions:
                    break
                fill = first_open * (1 + slip)
                amount = fill * shares
                fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
                xfer = amount * transfer_rate
                cost = amount + fee + xfer
                if cost > cash + 1e-9:
                    skipped_buys += 1
                    break
                cash -= cost
                rate_commission += rate_fee
                min_fee_surcharge += surcharge
                if surcharge > 0:
                    min_fee_trades += 1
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
                holding_shares += shares
                holding_cost += fill * shares
                refresh_min_sell_level()
                _record_buy(
                    idx,
                    fill,
                    amount,
                    fee,
                    xfer,
                    rows[0][5],
                    rows[0][6],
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
            fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
            xfer = amount * transfer_rate
            cost = amount + fee + xfer
            if cost <= cash + 1e-9:
                cash -= cost
                rate_commission += rate_fee
                min_fee_surcharge += surcharge
                if surcharge > 0:
                    min_fee_trades += 1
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
                holding_shares += init_shares
                holding_cost += fill * init_shares
                buy_count += 1
                out["init_cost"] = cost
                _record_buy(
                    -1,
                    fill,
                    amount,
                    fee,
                    xfer,
                    rows[0][5],
                    rows[0][6],
                    "init",
                    first_open,
                    init_shares,
                )
                update_high_water()

    prev_close: float | None = None
    peak_equity = capital
    inline_mdd_pct = 0.0
    daily_pending_day: str | None = None
    daily_pending_equity = 0.0

    def record_bar(close: float, day: str, stamp: str) -> None:
        nonlocal min_equity_pnl, min_unrealized_pnl, peak_equity, inline_mdd_pct
        nonlocal daily_pending_day, daily_pending_equity
        # O(1)：holding_shares / holding_cost 只在成交时维护，热循环不再遍历持仓字典。
        pv = holding_shares * close
        equity = cash + pv
        eq_rounded = round(equity, 2)
        if eq_rounded > peak_equity:
            peak_equity = eq_rounded
        elif peak_equity > 0:
            dd = (peak_equity - eq_rounded) / peak_equity * 100.0
            if dd > inline_mdd_pct:
                inline_mdd_pct = dd
        equity_pnl = equity - capital
        if equity_pnl < min_equity_pnl:
            min_equity_pnl = equity_pnl
        unreal = close * holding_shares - holding_cost
        if unreal < min_unrealized_pnl:
            min_unrealized_pnl = unreal
        if daily_equity_only:
            # 日末净值只保留每日最后一个点：换日时落盘前一天，最后统一落盘最后一天。
            if daily_pending_day is None:
                daily_pending_day = day
                daily_pending_equity = eq_rounded
            elif day == daily_pending_day:
                daily_pending_equity = eq_rounded
            else:
                equity_curve.append(
                    {"trading_day": daily_pending_day, "equity": daily_pending_equity}
                )
                daily_pending_day = day
                daily_pending_equity = eq_rounded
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

    def finalize_reanchor_day(day_close: float | None, trigger_seq: int) -> None:
        """日末确认：只用当日最后一根有效 bar 的收盘价累计连续脱离天数。"""
        nonlocal streak, streak_direction, pending_reanchor
        if day_close is None or pending_reanchor is not None:
            return
        if day_close > current_upper:
            direction = "up"
        elif day_close < current_lower:
            direction = "down"
        else:
            streak = 0
            streak_direction = None
            return
        if streak_direction == direction:
            streak += 1
        else:
            streak = 1
            streak_direction = direction
        if streak >= reanchor_days and (
            trigger_seq - last_reanchor_seq
        ) >= reanchor_cooldown_days:
            pending_reanchor = {
                "trigger_day": tracked_day,
                "direction": direction,
                "trigger_seq": trigger_seq,
            }

    def attempt_reanchor(
        exec_open: float, current_day: str, stamp: str, limit_down_px: float | None
    ) -> None:
        """在首根可撮合 bar 开盘前执行一次移网；阻塞时保留 pending 顺延。"""
        nonlocal pending_reanchor, streak, streak_direction
        nonlocal last_reanchor_seq, reanchor_count, reanchor_fees, reanchor_turnover
        nonlocal levels, buyable, shares, gap_frac, stop_price
        nonlocal current_lower, current_upper
        nonlocal cash, skipped_buys, buy_count, total_fees, turnover
        nonlocal rate_commission, min_fee_surcharge, min_fee_trades
        nonlocal holding_shares, holding_cost, min_sell_level
        nonlocal bracket_lo, bracket_hi

        info = pending_reanchor
        if info is None:
            return
        # T+1：任一当日买入未解锁仓位都不得强制卖出，顺延到下一交易日。
        if t_plus_days > 0 and (
            any(pos["buy_day"] >= current_day for pos in positions.values())
            or (base_lot is not None and base_lot["buy_day"] >= current_day)
        ):
            return
        # 跌停封死：存在待卖持仓且开盘价已在跌停价，无法成交，顺延。
        if (positions or base_lot) and limit_down_px is not None and (
            exec_open <= limit_down_px + 1e-9
        ):
            return

        old_lower, old_upper = current_lower, current_upper
        fees_before = total_fees
        turnover_before = turnover
        for idx in sorted(list(positions.keys())):
            do_sell(idx, exec_open, current_day, stamp, "reanchor_sell")
        if base_lot is not None:
            do_sell_base(exec_open, current_day, stamp, "reanchor_sell")
        fees_delta = total_fees - fees_before
        turnover_delta = turnover - turnover_before

        trigger_day = str(info["trigger_day"])
        end = bisect_right(daily_days, trigger_day)
        context = daily_rows[max(0, end - REANCHOR_DAILY_CONTEXT_MAX):end]
        skip_reason = ""
        new_grid: dict | None = None
        if len(context) < REANCHOR_DAILY_CONTEXT_MIN:
            skip_reason = (
                f"触发日 {trigger_day} 之前的日线仅 {len(context)} 根"
                f"（至少 {REANCHOR_DAILY_CONTEXT_MIN} 根）"
            )
        else:
            from . import grid as grid_module

            params = dict(grid_builder_params or {})
            params.pop("capital", None)
            try:
                new_grid = grid_module.build_grid(
                    context, capital=cash, **params
                )
            except (TypeError, ValueError) as exc:
                skip_reason = f"新网格构建失败：{exc}"
            else:
                if int(new_grid.get("shares_per_grid") or 0) <= 0:
                    skip_reason = "新网格每格资金不足一手"
                    new_grid = None

        if new_grid is None:
            reanchor_events.append(
                {
                    "trigger_day": trigger_day,
                    "exec_day": current_day,
                    "direction": info["direction"],
                    "old_lower": old_lower,
                    "old_upper": old_upper,
                    "new_lower": None,
                    "new_upper": None,
                    "new_anchor": None,
                    "new_gap_pct": None,
                    "turnover": turnover_delta,
                    "fees": fees_delta,
                    "status": "skipped",
                    "reason": skip_reason,
                }
            )
            reanchor_fees += fees_delta
            reanchor_turnover += turnover_delta
            pending_reanchor = None
            streak = 0
            streak_direction = None
            # 避免同一触发日反复尝试；冷却从本次执行窗口起重新计算。
            last_reanchor_seq = day_seq
            return

        levels = tuple(float(level) for level in new_grid["levels"])
        buyable = levels[:-1]
        bracket_lo = -math.inf
        bracket_hi = -math.inf
        shares = int(new_grid["shares_per_grid"])
        gap_frac = float(new_grid.get("gap_pct") or 0.0) / 100.0
        current_lower = float(new_grid.get("lower") or levels[0])
        current_upper = float(new_grid.get("upper") or levels[-1])
        stop_price = (
            levels[0] * (1 - stop_loss_pct / 100.0)
            if stop_loss_pct and stop_loss_pct > 0
            else None
        )
        base_bought = False
        if auto_base_from_price and exec_open > 0:
            for idx, level in enumerate(buyable):
                if level < exec_open:
                    continue
                if max_positions > 0 and holding_count() >= max_positions:
                    break
                fill = exec_open * (1 + slip)
                amount = fill * shares
                fee, rate_fee, surcharge = _commission_parts(amount, fee_pct, min_fee)
                xfer = amount * transfer_rate
                cost = amount + fee + xfer
                if cost > cash + 1e-9:
                    skipped_buys += 1
                    break
                cash -= cost
                rate_commission += rate_fee
                min_fee_surcharge += surcharge
                if surcharge > 0:
                    min_fee_trades += 1
                total_fees += fee + xfer
                turnover += amount
                buy_count += 1
                positions[idx] = {
                    "price": fill,
                    "buy_day": current_day,
                    "shares": shares,
                    "buy_fee": fee + xfer,
                }
                holding_shares += shares
                holding_cost += fill * shares
                base_bought = True
                _record_buy(
                    idx,
                    fill,
                    amount,
                    fee,
                    xfer,
                    current_day,
                    stamp,
                    "reanchor_buy",
                    level,
                    shares,
                )
        refresh_min_sell_level()
        update_high_water()
        reanchor_count += 1
        reanchor_fees += fees_delta
        reanchor_turnover += turnover_delta
        last_reanchor_seq = day_seq
        pending_reanchor = None
        streak = 0
        streak_direction = None
        reanchor_events.append(
            {
                "trigger_day": trigger_day,
                "exec_day": current_day,
                "direction": info["direction"],
                "old_lower": old_lower,
                "old_upper": old_upper,
                "new_lower": current_lower,
                "new_upper": current_upper,
                "new_anchor": float(new_grid.get("anchor_price") or 0.0),
                "new_gap_pct": float(new_grid.get("gap_pct") or 0.0),
                "turnover": turnover_delta,
                "fees": fees_delta,
                "status": "executed",
                "reason": "",
                "base_rebuilt": base_bought,
            }
        )

    limit_locked_bars = 0
    limit_locked_days: list[str] = []
    final_row = rows[-1]
    # 无触线 O(1) 快路径缓存：记录 prev_close 所在的相邻档位开区间 (bracket_lo, bracket_hi)。
    bracket_lo = -math.inf
    bracket_hi = -math.inf
    n_levels = len(levels)

    for bar_index, (o, c, h, low, volume, current_day, stamp) in enumerate(rows):
        day_prev_close = prepared.prev_day_close[bar_index]

        if reanchor_enabled and current_day != tracked_day:
            # 在下一交易日首根 bar 前结算上一交易日：严格使用日末已落定的收盘价，
            # 不使用当日盘中/未来信息；静态模式不进入该分支。
            if tracked_day is not None:
                finalize_reanchor_day(
                    day_last_valid_close if day_has_valid else None, day_seq
                )
            tracked_day = current_day
            day_seq += 1
            day_last_valid_close = None
            day_has_valid = False

        # 停牌/无成交 bar：只记录权益，不撮合。volume 缺失（历史调用方）保持兼容。
        if volume is not None and float(volume) <= 0:
            if (
                reanchor_enabled
                and pending_reanchor is not None
                and last_attempt_day != current_day
            ):
                # 当日首根 bar 即停牌：不在这根 bar 上撮合移网，顺延到下一交易日。
                last_attempt_day = current_day
            record_bar(c, current_day, stamp)
            prev_close = c
            bracket_lo = -math.inf
            bracket_hi = -math.inf
            continue

        if reanchor_enabled:
            day_last_valid_close = c
            day_has_valid = True

        # 涨跌停一字板：相对前一交易日收盘已到阈值且整根 bar 无振幅 → 无法撮合
        if limit_pct > 0 and day_prev_close and day_prev_close > 0:
            flat_bar = (h - low) <= 1e-9
            move_pct = abs(c / day_prev_close - 1.0) * 100.0
            if flat_bar and move_pct >= limit_pct - 1e-9:
                limit_locked_bars += 1
                if current_day not in limit_locked_days:
                    limit_locked_days.append(current_day)
                if (
                    reanchor_enabled
                    and pending_reanchor is not None
                    and last_attempt_day != current_day
                ):
                    # 一字板锁死无法按开盘价清旧建新，顺延到下一交易日。
                    last_attempt_day = current_day
                record_bar(c, current_day, stamp)
                prev_close = c
                continue

        # 涨跌停价位（仅用于非一字板下的单向成交保护）
        limit_down_px = (
            day_prev_close * (1.0 - limit_pct / 100.0)
            if limit_pct > 0 and day_prev_close and day_prev_close > 0
            else None
        )

        if trading_stopped:
            pending_reanchor = None
            if (positions or base_lot) and (limit_down_px is None or o > limit_down_px + 1e-9):
                liquidate(o, current_day, stamp, "stop_liquidation")
            record_bar(c, current_day, stamp)
            prev_close = c
            bracket_lo = -math.inf
            bracket_hi = -math.inf
            continue

        # 开盘即跌破止损线：若未封死跌停则按开盘价清仓；封死跌停则标记停牌/止损待后续开板清仓
        if stop_price is not None and o <= stop_price:
            # 破网止损优先级高于移网：止损触发后不再重锚定。
            pending_reanchor = None
            if limit_down_px is None or o > limit_down_px + 1e-9:
                liquidate(o, current_day, stamp, "stop")
            trading_stopped = True
            stop_triggered = True
            stop_date = stamp
            stop_fill_price = o if (limit_down_px is None or o > limit_down_px + 1e-9) else 0.0
            record_bar(c, current_day, stamp)
            prev_close = c
            bracket_lo = -math.inf
            bracket_hi = -math.inf
            continue

        if (
            reanchor_enabled
            and pending_reanchor is not None
            and last_attempt_day != current_day
        ):
            # 次一交易日首根可撮合 bar 的开盘前执行；阻塞时保留 pending 顺延。
            last_attempt_day = current_day
            attempt_reanchor(o, current_day, stamp, limit_down_px)
            n_levels = len(levels)

        # O(1) 无触线快路径：本根 bar 全部价格严格位于相邻两档之间，且既不触发止损
        # 也不触发任何持仓卖价或底仓目标价，必然零成交，直接跳过 4 段撮合循环。
        if prev_close is not None:
            b_min = prev_close if prev_close < o else o
            if low < b_min:
                b_min = low
            if c < b_min:
                b_min = c
            b_max = prev_close if prev_close > o else o
            if h > b_max:
                b_max = h
            if c > b_max:
                b_max = c
            if (
                b_min > bracket_lo
                and b_max < bracket_hi
                and (stop_price is None or b_min > stop_price)
                and (min_sell_level is None or b_max < min_sell_level)
                and (base_lot is None or b_max < base_lot["target"])
            ):
                record_bar(c, current_day, stamp)
                prev_close = c
                continue

        # 开盘时，已持有仓位的卖价若已低于开盘价（含 T+1 解锁与跳空），立即按开盘价卖出。
        # min_sell_level 剪枝：开盘价未达到任一在持格的目标价时，无需遍历持仓字典。
        if min_sell_level is not None and o >= min_sell_level:
            for i in sorted(positions):
                pos = positions.get(i)
                if (
                    pos is not None
                    and levels[i + 1] <= o
                    and (t_plus_days <= 0 or pos["buy_day"] < current_day)
                ):
                    do_sell(i, o, current_day, stamp, "grid_gap")
        if (
            base_lot
            and base_lot["target"] <= o
            and (t_plus_days <= 0 or base_lot["buy_day"] < current_day)
        ):
            do_sell_base(o, current_day, stamp, "grid_gap")

        start = prev_close if prev_close is not None else o
        # 内联 OHLC 四段路径，避免每根 bar 构造临时 path 列表与 zip 迭代器。
        if c >= o:
            point2, point3 = low, h
        else:
            point2, point3 = h, low

        stopped_today = False
        segment = 0
        segment_prev = start
        while segment < 4:
            if segment == 0:
                point = o
            elif segment == 1:
                point = point2
            elif segment == 2:
                point = point3
            else:
                point = c
            if point < segment_prev:
                # 下跌段：先处理止损线以上的买单，再触发止损
                if stop_price is not None and point <= stop_price < segment_prev:
                    hi = bisect_right(buyable, segment_prev)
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
                hi = bisect_right(buyable, segment_prev)
                lo = bisect_left(buyable, point)
                for i in range(hi - 1, lo - 1, -1):
                    if i not in positions:
                        do_buy(i, current_day, stamp)
            elif point > segment_prev:
                # 上涨段：只遍历本段实际穿越的卖价；空仓时无卖出可撮合，直接跳过。
                if positions or base_lot:
                    hi = bisect_right(levels, point)
                    lo = bisect_right(levels, segment_prev)
                    for j in range(lo, hi):
                        i = j - 1
                        pos = positions.get(i)
                        if pos is not None and (
                            t_plus_days <= 0 or pos["buy_day"] < current_day
                        ):
                            do_sell(i, levels[j], current_day, stamp, "grid")
                    if base_lot and (
                        t_plus_days <= 0 or base_lot["buy_day"] < current_day
                    ):
                        target = base_lot["target"]
                        if segment_prev < target <= point:
                            do_sell_base(target, current_day, stamp, "grid")
            segment_prev = point
            segment += 1

        record_bar(c, current_day, stamp)
        prev_close = c
        if not (bracket_lo < c < bracket_hi):
            b_idx = bisect_right(levels, c)
            bracket_lo = levels[b_idx - 1] if b_idx > 0 else -math.inf
            bracket_hi = levels[b_idx] if b_idx < n_levels else math.inf
        if stopped_today:
            # 当日买入的仓位受 T+1 限制，留待后续交易日清仓
            continue

    if daily_equity_only and daily_pending_day is not None:
        equity_curve.append(
            {"trading_day": daily_pending_day, "equity": daily_pending_equity}
        )

    final_close = final_row[1]
    # 末次持仓估值按旧口径逐项求和，保证 net_profit / end_holding_value 逐位一致。
    final_pv = sum(p["shares"] * final_close for p in positions.values())
    if base_lot:
        final_pv += base_lot["shares"] * final_close
    final_equity = cash + final_pv
    net_profit = final_equity - capital
    trading_days = prepared.trading_days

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
            "end_holding_qty": holding_shares,
            "end_holding_value": final_pv,
            "end_cash": cash,
            "min_float_pnl": min_unrealized_pnl,
            "min_equity_pnl": min_equity_pnl,
            "total_fees": total_fees,
            "rate_commission": rate_commission,
            "min_fee_surcharge": min_fee_surcharge,
            "min_fee_trades": min_fee_trades,
            "min_fee_surcharge_pct": (
                min_fee_surcharge / total_fees * 100.0 if total_fees > 0 else 0.0
            ),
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
            "equity_curve": equity_curve,
            "trades": trades,
            "reanchor_count": reanchor_count,
            "reanchor_fees": reanchor_fees,
            "reanchor_turnover": reanchor_turnover,
            "reanchor_events": reanchor_events,
        }
    )
    return out


_ORIG_PREPARE_BARS = prepare_bars
_ORIG_RUN_BACKTEST = run_backtest
