"""单票分析 analyze_grid：完整复现旧 AnalysisService.analyze 的输出字段与数值。"""
from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from finhub.core import grid_engine as ge
from finhub.sources.base import Quote

FIXTURES = Path(__file__).parent / "fixtures_grid"

TOP_LEVEL_KEYS = {
    "params",
    "quote",
    "liquidity",
    "volatility",
    "trend",
    "axis",
    "main_grid",
    "aux_grid",
    "round_trip_cost_pct",
    "min_gap_pct",
    "backtest",
    "backtest_meta",
    "risks",
    "kline_tail",
    "version",
}


def load_fixture(code: str) -> dict:
    return json.loads((FIXTURES / f"{code}.json").read_text(encoding="utf-8"))


def analyze(payload: dict, **kwargs) -> dict:
    params = dict(
        capital=100_000,
        fee_pct=0.025,
        min_fee=5.0,
        main_ratio=0.7,
        init_position=0.0,
        stop_loss_pct=5.0,
    )
    params.update(kwargs)
    return ge.analyze_grid(payload["klines"], payload["quote"], **params)


def test_analyze_002541_snapshot() -> None:
    data = analyze(load_fixture("002541"))

    assert set(data) == TOP_LEVEL_KEYS
    assert data["params"] == {
        "capital": 100_000,
        "fee_pct": 0.025,
        "min_fee": 5.0,
        "main_ratio": 0.7,
        "single_grid": False,
        "init_position_pct": 0.0,
        "stop_loss_pct": 5.0,
        "backtest_days": 120,
    }
    assert data["quote"] == {
        "name": "鸿路钢构",
        "code": "002541",
        "market_code": "sz",
        "price": 20.3,
        "change": 0.15,
        "change_pct": 0.74,
        "amount_wan": 23739.0,
        "turnover_pct": 2.05,
        "amplitude_pct": 5.01,
        "high": 20.9,
        "low": 19.89,
        "high_52w": 24.971,
        "low_52w": 15.071,
        "total_mv": 153.87,
        "pe_ttm": 19.69,
    }
    assert data["liquidity"]["grade"] == "中"
    assert data["liquidity"]["grade_reason"] == "价差好 / 成交额中"
    assert data["liquidity"]["spread_pct"] == pytest.approx(0.1476741324144602, abs=1e-12)
    assert data["liquidity"]["bid_depth_yuan"] == pytest.approx(1_871_359.0, abs=1e-6)

    assert data["volatility"]["vol_of_vol_pct"] == pytest.approx(9.325211719577455, abs=1e-9)
    assert data["volatility"]["boll_width_percentile"] == pytest.approx(
        49.56896551724138, abs=1e-9
    )
    assert data["volatility"]["squeeze"] is False
    assert data["volatility"]["atr_pct"] == pytest.approx(4.7018817741974885, abs=1e-12)

    assert data["trend"]["trend20_pct"] == pytest.approx(9.805332525374943, abs=1e-12)
    assert data["trend"]["trend60_pct"] == pytest.approx(-6.682543198936634, abs=1e-12)
    assert data["trend"]["pct_b"] == pytest.approx(0.9238738130249025, abs=1e-12)
    assert data["trend"]["regime"] == "短期趋势"
    assert data["trend"]["fit_score"] == 75

    assert data["axis"]["recommended"] == pytest.approx(19.795, abs=1e-12)
    assert data["main_grid"]["lower"] == 18.125
    assert data["main_grid"]["upper"] == 22.295
    assert data["main_grid"]["gap_pct"] == pytest.approx(3.4138319303565248, abs=1e-12)
    assert data["main_grid"]["shares_per_grid"] == 400
    assert data["main_grid"]["capital_required"] == 56_840
    assert data["main_grid"]["capital_constrained"] is False
    assert data["main_grid"]["levels"] == [
        18.125, 18.744, 19.384, 20.046, 20.73, 21.438, 22.17, 22.295,
    ]

    meta = data["backtest_meta"]
    assert meta["used_calibration"] is True
    assert meta["calibration_days"] == 131
    assert meta["start_date"] == "2026-04-21"
    assert meta["end_date"] == "2026-10-19"
    assert meta["main_lower"] == 19.391
    assert meta["main_upper"] == 24.472
    assert meta["main_gap_pct"] == pytest.approx(3.4657451139767583, abs=1e-12)
    assert meta["main_shares_per_grid"] == 500
    assert meta["lookahead_free"] is True

    main = data["backtest"]["main"]
    assert main["rounds"] == 4
    assert main["buy_count"] == 4
    assert main["sell_count"] == 4
    assert main["return_pct"] == pytest.approx(-1.1613673035714185, abs=1e-9)
    assert main["net_profit"] == pytest.approx(-812.957112499993, abs=1e-6)
    assert main["stop_triggered"] is True
    assert main["stop_date"] == "2026-05-13"
    assert main["stop_fill_price"] == pytest.approx(18.421449999999997, abs=1e-12)
    assert main["trading_days"] == 120
    assert len(main["equity_curve"]) == 120
    assert main["equity_curve"][0]["date"] == "2026-04-21"
    assert main["equity_curve"][-1]["date"] == "2026-10-19"
    # 权益恒等式以回测网格自身资金为基准（双网格时主网格为总资金的 70%）
    grid_capital = data["main_grid"]["capital"]
    assert grid_capital == 70_000
    assert abs(
        (main["end_cash"] + main["end_holding_value"]) - (grid_capital + main["net_profit"])
    ) < 1e-6

    aux = data["backtest"]["aux"]
    assert aux is not None
    assert aux["rounds"] == 2
    assert aux["stop_date"] == "2026-04-23"

    assert data["risks"] == [
        "近20日短期趋势明显（+9.8%），注意区间可能被击穿",
        "主网格在回测期内触发破网止损（2026-05-13，成交价 18.42），"
        "说明区间下沿曾被击穿，实盘需复核区间与止损阈值",
        "辅助网格在回测期内触发破网止损（2026-04-23，成交价 18.84），"
        "说明区间下沿曾被击穿，实盘需复核区间与止损阈值",
    ]
    assert len(data["kline_tail"]) == 120
    assert data["kline_tail"][0]["date"] == "2026-04-21"
    assert data["kline_tail"][-1]["date"] == "2026-10-19"


def test_analyze_600000_snapshot() -> None:
    data = analyze(load_fixture("600000"))

    assert data["quote"]["name"] == "浦发银行"
    assert data["quote"]["market_code"] == "sh"
    assert data["quote"]["total_mv"] == pytest.approx(3257.31)
    assert data["quote"]["high_52w"] == pytest.approx(13.11)
    assert data["quote"]["low_52w"] == pytest.approx(8.07)
    assert data["liquidity"]["grade"] == "好"
    assert data["liquidity"]["spread_pct"] == pytest.approx(0.1021972406744996, abs=1e-12)

    assert data["volatility"]["vol_of_vol_pct"] == pytest.approx(3.2478427710889934, abs=1e-9)
    assert data["volatility"]["boll_width_percentile"] == pytest.approx(
        69.82758620689656, abs=1e-9
    )

    assert data["backtest_meta"]["main_lower"] == 9.19
    assert data["backtest_meta"]["main_upper"] == 10.633
    assert data["backtest_meta"]["main_gap_pct"] == pytest.approx(
        1.552108271459257, abs=1e-12
    )
    assert data["backtest_meta"]["main_shares_per_grid"] == 700

    main = data["backtest"]["main"]
    assert main["rounds"] == 2
    assert main["stop_triggered"] is True
    assert main["stop_date"] == "2026-05-07"
    assert main["return_pct"] == pytest.approx(-1.0993019285714296, abs=1e-9)
    assert len(main["equity_curve"]) == 120

    assert data["risks"] == [
        "主网格在回测期内触发破网止损（2026-05-07，成交价 8.73），"
        "说明区间下沿曾被击穿，实盘需复核区间与止损阈值",
        "辅助网格在回测期内触发破网止损（2026-05-07，成交价 8.73），"
        "说明区间下沿曾被击穿，实盘需复核区间与止损阈值",
    ]


def test_analyze_single_grid_mode() -> None:
    data = analyze(
        load_fixture("002541"), main_ratio=1.0, init_position=0.1, stop_loss_pct=3.0
    )

    assert data["params"]["single_grid"] is True
    assert data["main_grid"]["shares_per_grid"] == 700
    assert data["main_grid"]["capital_required"] == pytest.approx(99_470.0)
    assert data["aux_grid"]["shares_per_grid"] == 0
    assert data["aux_grid"]["capital"] == 0
    assert data["aux_grid"]["grid_cost"] == 0
    assert data["aux_grid"]["capital_required"] == 0
    assert data["aux_grid"]["capital_utilization_pct"] == 0
    # 单一网格时不再回测辅助网格
    assert data["backtest"]["aux"] is None

    main = data["backtest"]["main"]
    assert main["rounds"] == 2
    assert main["init_cost"] == pytest.approx(8_017.4, abs=1e-9)
    assert main["stop_date"] == "2026-04-23"
    assert main["return_pct"] == pytest.approx(-1.6023404484999921, abs=1e-9)
    # 单一网格提示里不出现“辅助网格”
    assert all("辅助网格" not in r for r in data["risks"])


def test_analyze_without_calibration_uses_current_grid() -> None:
    payload = load_fixture("600000")
    bars = payload["klines"][-120:]
    data = ge.analyze_grid(bars, payload["quote"], capital=100_000)

    meta = data["backtest_meta"]
    assert len(data["kline_tail"]) == 120
    assert meta["used_calibration"] is False
    assert meta["calibration_days"] == 0
    assert meta["lookahead_free"] is False
    assert meta["main_lower"] == data["main_grid"]["lower"]
    assert meta["main_upper"] == data["main_grid"]["upper"]
    assert meta["main_gap_pct"] == data["main_grid"]["gap_pct"]
    assert meta["main_shares_per_grid"] == data["main_grid"]["shares_per_grid"]


def test_analyze_rejects_short_history() -> None:
    payload = load_fixture("600000")
    with pytest.raises(ge.ValidationError) as excinfo:
        ge.analyze_grid(payload["klines"][-29:], payload["quote"])
    assert "历史K线不足30个交易日" in str(excinfo.value)


def test_analyze_rejects_unaffordable_capital() -> None:
    payload = load_fixture("002541")
    with pytest.raises(ge.ValidationError) as excinfo:
        ge.analyze_grid(payload["klines"], payload["quote"], capital=1_000)
    assert "每格资金不足一手" in str(excinfo.value)


def test_analyze_rejects_malformed_quote() -> None:
    payload = load_fixture("600000")
    quote = {"name": "浦发银行", "code": "600000"}
    with pytest.raises(ge.DataUnavailableError):
        ge.analyze_grid(payload["klines"], quote)


def _quote_from_fixture(payload: dict) -> Quote:
    q = payload["quote"]
    return Quote(
        code=q["code"],
        name=q["name"],
        price=q["price"],
        high=q["high"],
        low=q["low"],
        change=q["change"],
        change_pct=q["change_pct"],
        amount=q["amount_wan"] * 1e4,          # Quote.amount 单位为元
        turnover_pct=q["turnover_pct"],
        amplitude_pct=q["amplitude_pct"],
        pe_ttm=q["pe_ttm"],
        total_mv=q["total_mv"] * 1e8,          # Quote.total_mv 单位为元
        bid=tuple((lv["p"], lv["v"]) for lv in q["bid"]),
        ask=tuple((lv["p"], lv["v"]) for lv in q["ask"]),
    )


def test_analyze_accepts_quote_dataclass_and_dict_form() -> None:
    payload = load_fixture("600000")
    quote_obj = _quote_from_fixture(payload)

    legacy = analyze(payload)
    for candidate in (dataclasses.asdict(quote_obj), quote_obj):
        data = ge.analyze_grid(payload["klines"], candidate, capital=100_000)
        assert data["quote"]["amount_wan"] == pytest.approx(52_883.0)
        assert data["quote"]["market_code"] == "sh"
        assert data["liquidity"]["spread_pct"] == pytest.approx(
            legacy["liquidity"]["spread_pct"], abs=1e-12
        )
        assert data["liquidity"]["bid_depth_yuan"] == pytest.approx(
            legacy["liquidity"]["bid_depth_yuan"], abs=1e-6
        )
        assert data["liquidity"]["grade"] == legacy["liquidity"]["grade"]
        # Quote.total_mv 为元，按输入单位原样透传（旧腾讯行情为亿元）
        assert data["quote"]["total_mv"] == pytest.approx(3257.31 * 1e8)
