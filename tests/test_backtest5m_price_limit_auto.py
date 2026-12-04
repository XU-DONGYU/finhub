"""``price_limit_pct`` 自动推导 / 显式关闭 / 显式覆盖的契约测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import default_bundle  # noqa: E402

from finhub.backtest5m import data, router, service  # noqa: E402


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        # 主板 / 中小板 / 普通 ETF
        ("sh.600000", 9.9),
        ("sz.000001", 9.9),
        ("sz.002541", 9.9),
        ("sh.510300", 9.9),
        ("sz.159915", 9.9),
        # 创业板 / 科创板 / 科创 ETF
        ("sz.300001", 19.9),
        ("sz.300750", 19.9),
        ("sh.688001", 19.9),
        ("sh.588000", 19.9),
        # 可转债：沪 11xxxx / 深 12xxxx（含科创可转债）
        ("sh.113050", 19.9),
        ("sh.118061", 19.9),
        ("sz.123001", 19.9),
        ("sz.128001", 19.9),
        # 北交所：4 / 8 / 92 开头
        ("bj.430001", 29.9),
        ("bj.830799", 29.9),
        ("bj.920001", 29.9),
        # 无法识别 / 非标准代码：保守回退主板 9.9%
        ("sz.999999", 9.9),
        ("not-a-code", 9.9),
        ("", 9.9),
        # 不同代码写法不影响判定
        ("600000", 9.9),
        ("sh600000", 9.9),
        ("600000.SH", 9.9),
        ("300750.SZ", 19.9),
    ],
)
def test_default_price_limit_by_code(code, expected):
    assert service._default_price_limit_pct(code) == expected
    assert service._instrument_trade_rules(code)["default_limit_pct"] == expected


def test_stock_rules_keep_asset_specific_fees_and_t_plus():
    etf = service._instrument_trade_rules("sh.510300")
    assert etf["asset"] == "etf" and etf["stamp_tax_rate"] == 0.0
    cb = service._instrument_trade_rules("sz.123001")
    assert cb["asset"] == "cb" and cb["t_plus"] == 0
    stock = service._instrument_trade_rules("sh.600519")
    assert stock["asset"] == "stock" and stock["t_plus"] == 1


@pytest.mark.parametrize(
    ("code", "expected"),
    [("sh.600000", 9.9), ("sz.300001", 19.9)],
)
def test_run_single_fills_resolved_limit(tmp_path, monkeypatch, code, expected):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code=code)
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    result = service.run_single(code)
    assert result["context"]["price_limit_pct"] == expected
    assert result["config"]["price_limit_pct"] == expected


@pytest.mark.parametrize("explicit", [0.0, 5.0, 15.0, 50.0])
def test_run_single_keeps_explicit_limit(tmp_path, monkeypatch, explicit):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3", code="sz.300001")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    result = service.run_single("sz.300001", {"price_limit_pct": explicit})
    assert result["context"]["price_limit_pct"] == explicit
    assert result["config"]["price_limit_pct"] == explicit


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, None), ("", None), (0, 0.0), ("0", 0.0), (15, 15.0), (50, 50.0)],
)
def test_resolve_run_params_optional_limit(raw, expected):
    config = service.resolve_run_params({"price_limit_pct": raw})
    assert config["price_limit_pct"] == expected


@pytest.mark.parametrize("raw", [-1, 50.1, "nan", "inf", "not-a-number"])
def test_resolve_run_params_rejects_out_of_range(raw):
    with pytest.raises(service.BacktestError, match="price_limit_pct"):
        service.resolve_run_params({"price_limit_pct": raw})


def test_router_models_use_none_default_for_all_entry_points():
    for request_cls in (
        router.RunRequest,
        router.PlateauRequest,
        router.OptimizeRequest,
        router.ReportRequest,
    ):
        request = request_cls(code="300001")
        assert request.price_limit_pct is None
        assert request_cls(code="300001", price_limit_pct=0).price_limit_pct == 0
        assert request_cls(code="300001", price_limit_pct=50).price_limit_pct == 50
