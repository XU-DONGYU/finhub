"""网格回测兼容层：单向委托至 ``finhub.backtest5m.engine``。

为消除双份回测引擎维护成本，本模块不再独立实现撮合热循环，而是单向复用
:mod:`finhub.backtest5m.engine` 的事件驱动内核（同时保持 ``backtest5m`` 对
``core`` 零导入的独立性铁律），并保留原有公开接口与字段契约：
- 买入不能透支现金（不足则跳过该格买单并计入 ``skipped_buys``）；
- 当日买入的仓位当日不可卖出（T+1，按 ``trading_day`` 判断）；
- 权益恒等式 ``cash + holdings == capital + net_profit``；
- 已实现盈亏 + 未实现盈亏 == 净利润；
- 破网止损触发后清仓并停止新交易，当日买入仓位留待后续交易日；
- 最低佣金、卖出印花税与双边过户费计入。
"""
from __future__ import annotations

from typing import Any

from ..backtest5m import engine as _engine
from ..backtest5m import service as _bt5m_service

STAMP_TAX = _engine.STAMP_TAX
commission = _engine.commission
round_trip_cost_pct = _engine.round_trip_cost_pct


def resolve_trade_rules(code: str, price_limit_pct: float | None = None) -> dict[str, Any]:
    """按标的代码解析统一 A 股板块交易规则（涨跌停、印花税、过户费、手数、T+N）。"""
    return _bt5m_service.resolve_trade_rules(code, {"price_limit_pct": price_limit_pct})


def _empty_backtest() -> dict[str, Any]:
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


_CORE_KEYS = tuple(k for k in _empty_backtest() if k != "equity_curve")


def run_backtest(
    klines: list[dict],
    grid: dict,
    fee_pct: float,
    min_fee: float = 0.0,
    init_position_pct: float = 0.0,
    stop_loss_pct: float = 5.0,
    stamp_tax_rate: float = STAMP_TAX,
    transfer_fee_pct: float = 0.0,
) -> dict[str, Any]:
    """事件驱动回测（日线与 5 分钟通用），单向委托至 ``backtest5m.engine``。"""
    if not klines:
        return _empty_backtest()
    raw = _engine.run_backtest(
        klines,
        grid,
        fee_pct,
        min_fee=min_fee,
        init_position_pct=init_position_pct,
        stop_loss_pct=stop_loss_pct,
        slippage_pct=0.0,
        max_positions=0,
        price_limit_pct=0.0,
        stamp_tax_rate=stamp_tax_rate,
        transfer_fee_pct=transfer_fee_pct,
        t_plus=1,
        record_trades=False,
        daily_equity_only=False,
        auto_base_from_price=False,
        reanchor_mode="none",
    )
    out = _empty_backtest()
    for key in _CORE_KEYS:
        out[key] = raw[key]
    out["equity_curve"] = [
        {
            "date": pt["date"],
            "timestamp": pt["timestamp"],
            "trading_day": pt["trading_day"],
            "equity": pt["equity"],
            "price": pt["price"],
            "position_value": pt["position_value"],
        }
        for pt in raw["equity_curve"]
    ]
    return out
