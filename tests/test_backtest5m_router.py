from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backtest5m_helpers import daily_series, default_bundle, intraday_series, write_cache  # noqa: E402

from finhub.backtest5m import data, router, service  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db, _daily, _bars = default_bundle(tmp_path / "cache.sqlite3")
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    return TestClient(app)


def test_request_defaults_match_service_defaults():
    run_request = router.RunRequest(code="600000")
    for key, expected in service.DEFAULT_RUN_PARAMS.items():
        assert getattr(run_request, key) == expected
    plateau_request = router.PlateauRequest(code="600000")
    for key, expected in service.DEFAULT_PLATEAU_PARAMS.items():
        actual = getattr(plateau_request, key)
        if isinstance(expected, tuple):
            expected = list(expected)
        assert actual == expected


def test_price_limit_defaults_to_instrument_auto():
    """三个请求模型不传 price_limit_pct 时为 None，由 service 按标的推导。"""
    for request_cls in (
        router.RunRequest,
        router.PlateauRequest,
        router.OptimizeRequest,
        router.ReportRequest,
    ):
        assert request_cls(code="300001").price_limit_pct is None
        assert request_cls(code="300001", price_limit_pct=0).price_limit_pct == 0
        assert request_cls(code="300001", price_limit_pct=19.9).price_limit_pct == 19.9


def test_options_endpoint_lists_cached_codes(client):
    response = client.get("/api/v1/backtest5m/options")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    data_payload = payload["data"]
    assert data_payload["cache_available"] is True
    assert Path(data_payload["cache_path"]).name == "cache.sqlite3"
    assert data_payload["message"] is None
    codes = data_payload["codes"]
    assert len(codes) == 1
    item = codes[0]
    assert item["code"] == "sh.600000"
    assert item["bars_5m"] == 60 * 48
    assert item["bars_daily"] == 160
    assert item["start"] == "2024-04-01"
    assert item["end"] == "2024-05-30"
    assert item["name"]

    defaults = data_payload["defaults"]
    for key in ("capital", "fee", "min_fee", "k", "stop_loss_pct", "plateau"):
        assert key in defaults
    assert defaults["min_bars_5m"] == 2000
    assert defaults["max_positions"] >= 1
    assert defaults["price_limit_pct"] is None
    assert defaults["plateau"]["price_limit_pct"] is None
    assert len(defaults["plateau"]["stop_losses"]) == 4
    assert defaults["plateau"]["primary_metric"] in {
        "total_annual_pct", "total_return_pct", "sharpe", "calmar", "annual_pct",
    }


def test_options_endpoint_without_cache_is_friendly(tmp_path, monkeypatch):
    monkeypatch.setenv(data.ENV_CACHE, str(tmp_path / "missing.sqlite3"))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    client = TestClient(app)
    response = client.get("/api/v1/backtest5m/options")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["data"]["codes"] == []
    assert payload["data"]["cache_available"] is False
    assert "缓存不存在" in payload["data"]["message"]


def test_run_endpoint_returns_full_payload(client):
    response = client.post(
        "/api/v1/backtest5m/run",
        json={
            "code": "600000",
            "capital": 100_000,
            "fee": 0.025,
            "min_fee": 5.0,
            "k": 0.7,
            "stop_loss_pct": 5.0,
            "slippage_pct": 0.05,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    result = payload["data"]
    assert set(result) == {"context", "config", "resolved", "summary", "equity", "trades"}
    assert result["context"]["code"] == "sh.600000"
    assert result["context"]["price_limit_pct"] == 9.9
    assert result["config"]["price_limit_pct"] == 9.9
    assert result["context"]["lookahead_free"] is True
    assert result["summary"]["trade_count"] >= 1
    assert len(result["equity"]) == result["context"]["trading_days"]
    assert result["trades"]


def test_options_excludes_short_history_and_run_lists_cached_codes(
    tmp_path, monkeypatch
):
    long_daily = daily_series(53)
    long_bars = intraday_series(long_daily)
    short_daily = daily_series(7, start_index=53, code="sz.000001")
    short_bars = intraday_series(short_daily, code="sz.000001")
    db = write_cache(
        tmp_path / "mixed.sqlite3",
        daily_bars=long_daily,
        bars_5m=long_bars + short_bars,
    )
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    client = TestClient(app)

    options = client.get("/api/v1/backtest5m/options").json()["data"]
    assert [item["code"] for item in options["codes"]] == ["sh.600000"]

    response = client.post("/api/v1/backtest5m/run", json={"code": "000001"})
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "5 分钟历史仅" in detail
    assert "sh.600000" in detail, "错误信息必须列出达到 2000 根的已缓存代码"
    assert "sz.000001" not in detail.split("当前缓存中达到")[-1]


def test_run_exposes_min_fee_surcharge_breakdown(client):
    """``/run`` 的 summary 向后兼容暴露按费率佣金与最低佣金补足差额。"""
    response = client.post(
        "/api/v1/backtest5m/run",
        json={
            "code": "600000",
            "capital": 100_000,
            "fee": 0.025,
            "min_fee": 5.0,
            "k": 0.7,
            "stop_loss_pct": 0.0,
        },
    )
    assert response.status_code == 200
    summary = response.json()["data"]["summary"]
    for key in (
        "rate_commission",
        "min_fee_surcharge",
        "min_fee_trades",
        "min_fee_surcharge_pct",
    ):
        assert key in summary, f"summary 缺少费用拆解字段 {key}"

    assert summary["rate_commission"] > 0
    assert summary["min_fee_surcharge"] > 0
    assert summary["min_fee_trades"] > 0
    assert isinstance(summary["min_fee_trades"], int)
    assert summary["rate_commission"] + summary["min_fee_surcharge"] <= (
        summary["total_fees"] + 1e-9
    )
    expected_pct = (
        summary["min_fee_surcharge"] / summary["total_fees"] * 100.0
        if summary["total_fees"] > 0
        else 0.0
    )
    assert summary["min_fee_surcharge_pct"] == pytest.approx(expected_pct)
    # 既有字段口径不变，仍包含印花税与过户费。
    assert summary["total_fees"] > summary["min_fee_surcharge"]


def test_run_endpoint_returns_400_for_short_history(tmp_path, monkeypatch):
    short_daily = daily_series(100)
    short_bars = intraday_series(short_daily[:6])
    db = write_cache(tmp_path / "short.sqlite3", daily_bars=short_daily, bars_5m=short_bars)
    monkeypatch.setenv(data.ENV_CACHE, str(db))
    app = FastAPI()
    app.include_router(router.router, prefix="/api/v1")
    client = TestClient(app)
    response = client.post("/api/v1/backtest5m/run", json={"code": "600000"})
    assert response.status_code == 400
    assert "2000 根" in response.json()["detail"]


def test_run_endpoint_invalid_code_returns_400(client):
    response = client.post("/api/v1/backtest5m/run", json={"code": "not-a-code"})
    assert response.status_code == 400
    assert "证券代码格式错误" in response.json()["detail"]


def test_plateau_endpoint_returns_cells_and_locked(client):
    response = client.post(
        "/api/v1/backtest5m/plateau",
        json={
            "code": "600000",
            "capital": 100_000,
            "k_start": 0.6,
            "k_end": 1.0,
            "k_step": 0.2,
            "stop_losses": [0, 3],
            "window_days": 20,
            "in_sample_ratio": 0.7,
            "final_blind_days": 5,
            "min_oos_days": 6,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    result = payload["data"]
    assert result["k_values"] == [0.6, 0.8, 1.0]
    assert result["stop_losses"] == [0.0, 3.0]
    assert len(result["cells"]) == 6
    assert len(result["folds"]) == 6
    assert result["locked"]["blind"] is not None
    assert result["summary"]["lookahead_free"] is True
    assert result["config"]["price_limit_pct"] == 9.9
    assert result["data_snapshot"]["source"] == "sqlite"
    cell = result["cells"][0]
    assert {"k", "stop_loss", "plateau_score", "metrics"} <= set(cell)
    assert "mean" in cell["metrics"]["realized_annual_pct"]


def test_optimize_endpoint_returns_search_and_oos(client):
    response = client.post(
        "/api/v1/backtest5m/optimize",
        json={
            "code": "600000",
            "k_start": 0.6,
            "k_end": 1.0,
            "k_step": 0.2,
            "stop_losses": [0, 3],
            "in_sample_ratio": 0.7,
            "min_oos_days": 10,
            "n_trials": 4,
            "seed": 3,
        },
    )
    assert response.status_code == 200
    result = response.json()["data"]
    assert set(result) >= {
        "context", "config", "space", "search", "best",
        "baseline_grid", "top", "trials", "summary", "data_snapshot",
    }
    assert result["space"]["k"] == [0.6, 0.8, 1.0]
    assert result["search"]["strategy"] in {"tpe", "grid"}
    assert result["search"]["grid_points"] == 6
    assert result["best"]["params"]["k"] in {0.6, 0.8, 1.0}
    assert result["best"]["params"]["stop_loss"] in {0.0, 3.0}
    assert "oos_metrics" in result["best"]
    assert result["summary"]["lookahead_free"] is True
    assert result["config"]["price_limit_pct"] == 9.9
    assert result["summary"]["in_sample_days"] + result["summary"]["oos_days"] == 60


def test_report_endpoint_writes_html_and_downloads(client, tmp_path):
    response = client.post(
        "/api/v1/backtest5m/report",
        json={"code": "600000", "engine": "builtin", "title": "单测报告"},
    )
    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["engine"] == "builtin"
    path = Path(payload["path"])
    assert path.is_file()
    html = path.read_text(encoding="utf-8")
    assert "单测报告" in html
    assert "600000" in html
    assert "<script src" not in html
    assert "http://" not in html and "https://" not in html

    download = client.get(f"/api/v1/backtest5m/report/{payload['file_name']}")
    assert download.status_code == 200
    assert "text/html" in download.headers["content-type"]
    assert "600000" in download.text

    assert client.get("/api/v1/backtest5m/report/missing.html").status_code == 404
    assert (
        client.get("/api/v1/backtest5m/report/..%2F..%2Fetc.html").status_code
        in {400, 404}
    )


def test_run_reanchor_params_validation_and_diagnostics(client):
    """移网参数校验（中文 400）与响应诊断字段（Issue #155 AC4）。"""
    ok = client.post(
        "/api/v1/backtest5m/run",
        json={
            "code": "600000",
            "reanchor_mode": "breakout",
            "reanchor_days": 2,
            "reanchor_cooldown_days": 0,
        },
    )
    assert ok.status_code == 200
    payload = ok.json()["data"]
    assert payload["config"]["reanchor_mode"] == "breakout"
    assert payload["config"]["reanchor_days"] == 2
    assert payload["config"]["reanchor_cooldown_days"] == 0
    assert payload["context"]["reanchor_mode"] == "breakout"
    for key in (
        "reanchor_count",
        "reanchor_fees",
        "reanchor_turnover",
        "reanchor_events",
    ):
        assert key in payload["summary"], f"summary 缺少移网诊断字段 {key}"
    assert isinstance(payload["summary"]["reanchor_events"], list)

    invalid_mode = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "reanchor_mode": "momentum"},
    )
    assert invalid_mode.status_code == 400
    assert "移网模式" in invalid_mode.json()["detail"]

    manual_band = client.post(
        "/api/v1/backtest5m/run",
        json={
            "code": "600000",
            "reanchor_mode": "breakout",
            "lower": 9.0,
            "upper": 12.0,
        },
    )
    assert manual_band.status_code == 400
    assert "请留空区间上下限" in manual_band.json()["detail"]

    bad_days = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", "reanchor_mode": "breakout", "reanchor_days": 0},
    )
    # 该测试使用裸 FastAPI，Pydantic 边界返回 422；生产 create_app 的
    # RequestValidationError 处理器会统一映射为中文 400（见 API_SPEC §5）。
    assert bad_days.status_code in {400, 422}
    if bad_days.status_code == 422:
        assert any(
            "reanchor_days" in str(item.get("loc"))
            for item in bad_days.json()["detail"]
        )

    static = client.post("/api/v1/backtest5m/run", json={"code": "600000"})
    assert static.status_code == 200
    static_summary = static.json()["data"]["summary"]
    assert static_summary["reanchor_count"] == 0
    assert static_summary["reanchor_fees"] == 0.0
    assert static_summary["reanchor_turnover"] == 0.0
    assert static_summary["reanchor_events"] == []


def test_production_heavy_backtest_guard_and_override(client, monkeypatch):
    """APP_ENV=production 默认允许 /plateau 与 /optimize 且禁用 quantstats；设 0 可关闭重计算。"""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("FINHUB_HEAVY_BACKTEST_ENABLED", raising=False)
    monkeypatch.delenv("FINHUB_QUANTSTATS_ENABLED", raising=False)

    opts = client.get("/api/v1/backtest5m/options")
    assert opts.status_code == 200
    caps = opts.json()["data"]["capabilities"]
    assert caps["heavy_backtest_enabled"] is True
    assert caps["quantstats_enabled"] is False
    assert caps["heavy_backtest_note"] is None

    run_res = client.post("/api/v1/backtest5m/run", json={"code": "600000"})
    assert run_res.status_code == 200
    assert run_res.json()["data"]["summary"]["metrics_engine"] == "builtin"

    rep_res = client.post("/api/v1/backtest5m/report", json={"code": "600000"})
    assert rep_res.status_code == 200
    assert rep_res.json()["data"]["engine"] == "builtin"

    # 显式关闭后，/plateau 与 /optimize 返回 403
    monkeypatch.setenv("FINHUB_HEAVY_BACKTEST_ENABLED", "0")
    opts_disabled = client.get("/api/v1/backtest5m/options")
    caps_disabled = opts_disabled.json()["data"]["capabilities"]
    assert caps_disabled["heavy_backtest_enabled"] is False
    assert caps_disabled["heavy_backtest_note"]

    plat_res = client.post("/api/v1/backtest5m/plateau", json={"code": "600000"})
    assert plat_res.status_code == 403
    assert "重计算" in plat_res.json()["detail"]

    opt_res = client.post("/api/v1/backtest5m/optimize", json={"code": "600000"})
    assert opt_res.status_code == 403
    assert "重计算" in opt_res.json()["detail"]

    # 显式开启后可放行重计算
    monkeypatch.setenv("FINHUB_HEAVY_BACKTEST_ENABLED", "1")
    opts_override = client.get("/api/v1/backtest5m/options")
    assert opts_override.json()["data"]["capabilities"]["heavy_backtest_enabled"] is True
    assert opts_override.json()["data"]["capabilities"]["heavy_backtest_note"] is None
