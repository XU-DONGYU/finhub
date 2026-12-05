import math

import pytest
from fastapi.testclient import TestClient


def _synthetic_bars(n: int = 260) -> list[dict]:
    bars = []
    for i in range(n):
        price = 10 + math.sin(i / 10.0) * 0.7
        d = f"2025-{1 + i // 28:02d}-{1 + i % 28:02d}"
        bars.append({"date": d, "open": price * 0.998, "high": price * 1.015,
                     "low": price * 0.985, "close": price, "volume": 1e6,
                     "amount": 1e8})
    return bars


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app

    bars = _synthetic_bars(260)
    quote = {
        "name": "测试股份", "code": "600000", "market_code": "sh", "price": bars[-1]["close"],
        "prev_close": bars[-2]["close"], "change": 0.01, "change_pct": 0.1,
        "high": bars[-1]["high"], "low": bars[-1]["low"], "amount_wan": 10000,
        "turnover_pct": 1.0, "amplitude_pct": 2.0, "total_mv": 100, "float_mv": 80,
        "pe_ttm": 12, "bid": [{"p": 9.99, "v": 100}], "ask": [{"p": 10.01, "v": 100}],
        "ts": bars[-1]["date"], "source": "tencent",
    }
    from finhub.services import market
    monkeypatch.setattr(market, "fetch_quote", lambda *a, **k: quote)
    monkeypatch.setattr(market, "fetch_bars", lambda *a, **k: bars)
    return TestClient(create_app())


def test_grid_analyze_and_sweep(client):
    r = client.post("/api/v1/grid/analyze", json={"code": "600000", "capital": 100000})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    for key in ("params", "quote", "volatility", "trend", "axis", "main_grid",
                "aux_grid", "backtest", "backtest_meta", "risks", "kline_tail"):
        assert key in data
    assert data["backtest"]["main"]["equity_curve"]
    assert data["main_grid"]["levels"]

    # 波动率：canonical 年化波动（跨页面展示）+ 网格间距用的旧 sigma 同时存在
    volatility = data["volatility"]
    assert volatility["vol_ann_pct"] > 0
    assert volatility["vol_ann_source"].startswith("canonical")
    assert volatility["sigma_annual_pct"] > 0
    assert volatility["sigma_annual_source"].startswith("grid-spacing")

    from finhub.core import metrics_canonical
    from finhub.services import market
    bars = market.fetch_bars("600000", 251)
    closes = [b["close"] for b in bars]
    assert volatility["vol_ann_pct"] == pytest.approx(
        metrics_canonical.vol_ann_pct(closes), rel=1e-12)
    # ATR 用 analyze_grid 的分析窗口（最近 120 根）计算，与旧实现一致
    window = bars[-120:]
    assert volatility["atr_pct"] == pytest.approx(
        metrics_canonical.atr_pct([b["high"] for b in window],
                                  [b["low"] for b in window],
                                  [b["close"] for b in window]), rel=1e-12)

    # 没有 DB 时回落实时 bars，来源标记清楚
    sources = data["metric_sources"]
    assert sources["price"] == "tencent:realtime"
    assert sources["vol_ann"] == "market:live:250"
    assert sources["atr_pct"] == "market:live:250"
    assert sources["sigma_annual_pct"].startswith("grid-spacing")
    assert sources["as_of"] == data["as_of"]

    r = client.post("/api/v1/grid/sweep", json={
        "code": "600000", "capital": 100000, "history_days": 250,
        "calib_days": 120, "test_days": 60, "step": 60,
        "gap_scales": [0.9, 1.0], "stop_losses": [0, 5],
    })
    assert r.status_code == 200, r.text
    sweep = r.json()["data"]
    assert sweep["x_values"] == [0.9, 1.0]
    assert len(sweep["cells"]) == 2 and len(sweep["cells"][0]) == 2


def test_grid_analyze_rereads_bar_daily_after_persist(client, monkeypatch):
    """实时 bars 落库后应从 bar_daily 重读 qfq 序列，与筛选同源。"""
    from finhub.api.deps import get_repos
    repos = get_repos()
    iid = repos.instrument.upsert("stock", "600000", "测试股份", exchange="SH")

    db_bars = []
    for i in range(260):
        price = 12 + math.cos(i / 7.0) * 0.5
        db_bars.append({"date": f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}",
                        "open": price * 0.997, "high": price * 1.01,
                        "low": price * 0.99, "close": price,
                        "volume": 1e6, "amount": 1e8})
    repos.bar.upsert_many(iid, db_bars, source="test")

    # 实时源只返回 30 根更“新”的 bars（与 DB 不同），用来证明分析输入来自 DB
    live_bars = [{"date": f"2026-01-{1 + i % 28:02d}", "open": 13.0, "high": 13.2,
                  "low": 12.8, "close": 13.0, "volume": 1e6, "amount": 1e8}
                 for i in range(30)]
    from finhub.services import market
    monkeypatch.setattr(market, "fetch_bars", lambda *a, **k: live_bars)

    r = client.post("/api/v1/grid/analyze", json={"code": "600000", "capital": 100000})
    assert r.status_code == 200, r.text
    data = r.json()["data"]

    from finhub.core import metrics_canonical
    closes = [b["close"] for b in db_bars[-251:]]
    assert data["as_of"] == db_bars[-1]["date"]
    assert data["kline_tail"][-1]["date"] == db_bars[-1]["date"]
    assert data["metric_sources"]["vol_ann"] == "bar_daily:qfq:250"
    assert data["metric_sources"]["atr_pct"] == "bar_daily:qfq:250"
    assert data["metric_sources"]["price"] == "tencent:realtime"
    assert data["metric_sources"]["as_of"] == db_bars[-1]["date"]
    assert data["volatility"]["vol_ann_pct"] == pytest.approx(
        metrics_canonical.vol_ann_pct(closes), rel=1e-12)


def test_grid_analyze_supports_etf_codes(client, monkeypatch):
    """输入 510300 / 159915 等 ETF 代码时，应自动识别为 etf 并正常返回分析结果。"""
    from finhub.api.deps import get_repos
    from finhub.parsing.symbols import infer_asset
    from finhub.services import market
    from finhub.sources import intraday

    assert infer_asset("510300") == "etf"
    assert infer_asset("159915") == "etf"
    assert infer_asset("118061") == "cb"
    assert infer_asset("600000") == "stock"
    assert intraday.normalize_baostock_code("510300") == "sh.510300"
    assert intraday.normalize_baostock_code("159915") == "sz.159915"
    assert intraday._eastmoney_secid("510300") == "1.510300"
    assert intraday._eastmoney_secid("159915") == "0.159915"
    assert intraday._eastmoney_secid("sh.510300") == "1.510300"

    repos = get_repos()
    iid = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")
    db_bars = [
        {"date": f"2024-{1 + i // 28:02d}-{1 + i % 28:02d}",
         "open": 3.8, "high": 3.9, "low": 3.7, "close": 3.8 + (i % 5 - 2) * 0.02,
         "volume": 1e7, "amount": 5e8}
        for i in range(60)
    ]
    repos.bar.upsert_many(iid, db_bars, source="test")
    monkeypatch.setattr(market, "fetch_quote", lambda code, asset="stock", *_a, **_k: {
        "code": code, "name": "沪深300ETF", "exchange": "SH", "price": 3.85,
        "change_pct": 0.5, "source": "tencent", "ts": "2026-11-26 15:00:00",
    })

    r = client.post("/api/v1/grid/analyze", json={"code": "510300", "capital": 100000})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["quote"]["code"] == "510300"
    assert data["quote"]["name"] == "沪深300ETF"


def test_l4_low_capital_min_fee_erosion_is_exposed_in_grid_analyze(client):
    """L4 回归：小资金单格金额被最低佣金顶高时，分析结果必须显式反映侵蚀。

    workflow 的 L4 冒烟只把 ``round_trip_cost_pct`` 打进日志；这里把
    「低资金 vs 高资金」的实际费率差固化为断言，防止最低佣金口径退化。
    """
    def analyze(capital: float) -> dict:
        response = client.post(
            "/api/v1/grid/analyze",
            json={
                "code": "510300",
                "capital": capital,
                "fee_pct": 0.025,
                "min_fee": 5.0,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["main_grid"]

    small = analyze(15_000)
    large = analyze(1_000_000)

    assert small["round_trip_cost_pct"] > large["round_trip_cost_pct"] * 3
    assert large["round_trip_cost_pct"] == pytest.approx(0.1)
    # 网格最小间距必须覆盖含最低佣金在内的往返成本。
    assert small["min_gap_pct"] >= small["round_trip_cost_pct"]
    assert large["min_gap_pct"] >= large["round_trip_cost_pct"]
