"""组合回测服务编排：ETF 元数据、日线读取、重叠诊断与安全降级。"""
from __future__ import annotations

import datetime as dt
import math

import pytest


def _bars(n: int = 200, *, base: float = 4.0, amp: float = 0.18,
          period: float = 5.0, phase: float = 0.0) -> list[dict]:
    start = dt.date(2024, 1, 1)
    out = []
    for i in range(n):
        price = base + math.sin(i / period + phase) * amp
        date = (start + dt.timedelta(days=i)).isoformat()
        out.append({
            "date": date, "open": price * 0.998, "high": price * 1.012,
            "low": price * 0.985, "close": price, "volume": 1_000_000,
            "amount": 100_000_000,
        })
    return out


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import get_db, get_repos, reset_state

    get_settings.cache_clear()
    reset_state()
    get_db().init()
    repo = get_repos()
    for code, name, group, exchange, kwargs in (
        ("510300", "沪深300ETF", "000300", "SH", {"base": 4.0, "phase": 0.0}),
        ("510500", "中证500ETF", "000905", "SH", {"base": 6.0, "phase": 1.0, "period": 7.0}),
        ("159915", "创业板ETF", "399006", "SZ", {"base": 3.0, "phase": 2.0, "period": 9.0}),
    ):
        iid = repo.instrument.upsert("etf", code, name, exchange=exchange)
        repo.track.upsert_etf_profile(iid, {
            "manager": "测试基金", "group_id": group, "exchange": exchange,
        })
        repo.bar.upsert_many(iid, _bars(**kwargs), adjust="qfq", source="test")
    return repo


def test_etf_options_lists_tracked_etfs_and_index_attribution(repos):
    from finhub.services import portfolio

    data = portfolio.etf_options(repos)

    assert data["has_data"] is True
    assert data["total"] == 3
    assert data["count"] == 3
    assert data["overlap_ready"] is False
    assert data["limits"] == {"min_legs": 2, "max_legs": 3}
    assert data["defaults"]["capital"] == 100_000
    by_code = {item["code"]: item for item in data["items"]}
    assert set(by_code) == {"510300", "510500", "159915"}
    assert by_code["510300"]["group_id"] == "000300"
    assert by_code["510300"]["index_name"] == "沪深300"
    assert by_code["510300"]["group_name"] == "沪深300"
    assert by_code["510300"]["data_end"] == "2024-07-18"
    assert by_code["510300"]["in_matrix"] is True
    assert by_code["510300"]["has_bars"] is True
    assert by_code["510300"]["bar_end"] == "2024-07-18"
    assert {row["code"] for row in data["indices"]} == {"000300", "000905", "399006"}


def test_service_backtest_returns_overlap_null_without_materialized_pairs(repos):
    from finhub.services import portfolio

    result = portfolio.run_portfolio_backtest(
        repos, ["510300", "510500"], capital=200_000, weights=[0.5, 0.5],
    )

    assert result["codes"] == ["510300", "510500"]
    assert result["weights"] == pytest.approx({"510300": 0.5, "510500": 0.5})
    assert result["lookahead_free"] is True
    assert result["stamp_tax_rate"] == 0.0
    assert result["overlap"] is None
    assert result["bars_source"] == {
        "510300": "bar_daily:qfq",
        "510500": "bar_daily:qfq",
    }
    assert {leg["name"] for leg in result["legs"]} == {"沪深300ETF", "中证500ETF"}
    assert result["as_of"] == result["end_date"]


def test_service_backtest_attaches_overlap_and_high_overlap_warning(repos):
    from finhub.services import portfolio

    repos.track.save_overlap(
        "2026-10-30",
        [{
            "a": "000300", "b": "000905", "status": "ok", "inter": 10,
            "only_a": 2, "only_b": 3, "cov_a_b": 0.8, "cov_b_a": 0.75,
            "jaccard": 0.85, "sigma_min": 0.82,
        }],
        {"smin": {"codes": ["000300", "000905"], "values": [[1.0, 0.82], [0.82, 1.0]]}},
    )

    result = portfolio.run_portfolio_backtest(
        repos, ["510300", "510500"], capital=200_000, weights=[0.5, 0.5],
    )

    overlap = result["overlap"]
    assert overlap["weight_date"] == "2026-10-30"
    assert len(overlap["pairs"]) == 1
    pair = overlap["pairs"][0]
    assert (pair["a"], pair["b"]) == ("000300", "000905")
    assert pair["a_name"] == "沪深300"
    assert pair["index_a"] == "000300"
    assert pair["index_b"] == "000905"
    assert pair["sigma_min"] == pytest.approx(0.82)
    assert pair["jaccard"] == pytest.approx(0.85)
    assert overlap["high_overlap"] is True
    assert overlap["warnings"]
    assert "重叠" in overlap["warning"]


def test_service_rejects_unknown_duplicate_and_invalid_weights(repos):
    from finhub.errors import ValidationError
    from finhub.services import portfolio

    with pytest.raises(ValidationError, match="2~3"):
        portfolio.run_portfolio_backtest(repos, ["510300"])
    with pytest.raises(ValidationError, match="重复"):
        portfolio.run_portfolio_backtest(repos, ["510300", "sh510300"])
    with pytest.raises(ValidationError, match="追踪池"):
        portfolio.run_portfolio_backtest(repos, ["510300", "588000"])
    with pytest.raises(ValidationError, match="权重数量"):
        portfolio.run_portfolio_backtest(repos, ["510300", "510500"], weights=[1.0])
    with pytest.raises(ValidationError, match="必须为正"):
        portfolio.run_portfolio_backtest(
            repos, ["510300", "510500"], weights=[1.2, -0.2],
        )
    with pytest.raises(ValidationError, match="之和必须为 1"):
        portfolio.run_portfolio_backtest(
            repos, ["510300", "510500"], weights=[0.2, 0.2],
        )


def test_service_warns_when_etfs_track_same_index(repos):
    from finhub.services import portfolio

    iid = repos.instrument.upsert("etf", "510330", "沪深300ETF华夏", exchange="SH")
    repos.track.upsert_etf_profile(iid, {"group_id": "000300", "exchange": "SH"})
    repos.bar.upsert_many(iid, _bars(base=4.1, phase=0.4), adjust="qfq", source="test")
    repos.track.save_overlap(
        "2026-10-30",
        [{"a": "000016", "b": "000688", "status": "ok", "inter": 1,
          "jaccard": 0.1, "sigma_min": 0.1}],
        {"smin": {"codes": ["000016", "000688"], "values": [[1.0, 0.1], [0.1, 1.0]]}},
    )

    result = portfolio.run_portfolio_backtest(
        repos, ["510300", "510330"], weights=[0.5, 0.5], capital=200_000,
    )

    overlap = result["overlap"]
    assert overlap is not None
    assert overlap["pairs"] == []
    assert "同一指数" in overlap["warning"]
