import os
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.app import create_app
    from finhub.api.deps import get_db, get_repos

    db = get_db()
    db.init()
    repos = get_repos()
    iid = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH",
                                  listing_date="1999-11-10")
    repos.bar.upsert_many(iid, [
        {"date": "2026-11-24", "open": 10, "high": 11, "low": 9.5, "close": 10.5,
         "volume": 1000, "amount": 10500},
        {"date": "2026-11-25", "open": 10.5, "high": 12, "low": 10.2, "close": 11.5,
         "volume": 2000, "amount": 23000},
    ], source="test")
    # DB 中指标存小数比例；API 层应统一成百分数（0.02 -> 2.0）。
    repos.metric.upsert_many([{
        "instrument_id": iid, "asset": "stock", "as_of": "2026-11-25",
        "n_days": 250, "close": 11.5, "prev_close": 10.5, "change_pct": 0.095,
        "vol_ann": 0.2, "atr_pct": 0.035, "amp20": 0.04, "ch_width": 0.3,
        "slope_ann": 0.02, "adf_p": 0.04, "hurst": 0.42,
        "half_life": 10, "adx": 18, "avg_amount": 1e8,
    }])
    run_id = repos.screen.start_run("test")
    repos.screen.save_results(run_id, "stock", [{
        "instrument_id": iid, "passed": True, "score": 78.5, "grade": "A",
        "fail_reasons": [], "reasons": ["ok"], "flags": [], "checks": [],
        "plan": {"lower": 9.0, "upper": 13.0}, "score_detail": {"total": 0.785},
    }])
    repos.screen.finish_run(run_id, "success", stats={"stock": {"passed": 1}}, data_as_of="2026-11-25")
    repos.screen.activate(run_id, ["stock"], "2026-11-25")
    return TestClient(create_app())


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["data"]["db"] is True


def test_index_favicon_and_static_cache_headers(client):
    index = client.get("/")
    assert index.status_code == 200
    assert "finhub" in index.text
    assert index.headers["cache-control"] == "no-store"

    assert client.get("/favicon.ico").status_code == 204

    # 静态资源即使 404 也走同一中间件分支：无构建 hash，必须 no-cache revalidate。
    static_dir = Path(os.environ["FINHUB_HOME"]) / "finhub" / "web" / "static"
    static_dir.mkdir(parents=True, exist_ok=True)
    static = client.get("/static/does-not-exist.js")
    assert static.status_code == 404
    assert static.headers["cache-control"] == "no-cache"


def test_screener_page_and_detail(client):
    r = client.get("/api/v1/screener/assets")
    assert r.status_code == 200
    stock = [a for a in r.json()["data"]["assets"] if a["asset"] == "stock"][0]
    assert stock["total"] == 1 and stock["passed"] == 1
    # asset_stats.top 的 change_pct 与列表口径一致，也是百分数
    assert stock["top"][0]["change_pct"] == pytest.approx(9.5)

    r = client.get("/api/v1/screener/items?asset=stock&page_size=10")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["total"] == 1
    item = data["items"][0]
    assert item["code"] == "600000"
    # API 单位统一为百分数：2.2 表示 2.2%
    assert item["change_pct"] == pytest.approx(9.5)
    assert item["vol_ann"] == pytest.approx(20.0)
    assert item["atr_pct"] == pytest.approx(3.5)
    assert item["amp20"] == pytest.approx(4.0)
    assert item["ch_width"] == pytest.approx(30.0)
    assert item["slope_ann"] == pytest.approx(2.0)

    r = client.get("/api/v1/screener/items/stock/600000")
    assert r.status_code == 200
    payload = r.json()["data"]
    assert payload["item"]["score"] == 78.5
    assert payload["item"]["vol_ann"] == pytest.approx(20.0)
    assert payload["item"]["atr_pct"] == pytest.approx(3.5)
    assert payload["series"]["dates"] == ["2026-11-24", "2026-11-25"]
    assert payload["metric_sources"]["vol_ann"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["atr_pct"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["price"] == "bar_daily:qfq:750"
    assert payload["metric_sources"]["as_of"] == "2026-11-25"
    assert payload["metric_units"]["change_pct"] == "percent"


def test_screener_export_uses_same_units(client):
    r = client.get("/api/v1/screener/export?asset=stock")
    assert r.status_code == 200
    lines = [line for line in r.text.splitlines() if line.strip()]
    header = lines[0].split(",")
    row = lines[1].split(",")
    values = dict(zip(header, row))
    assert float(values["change_pct"]) == pytest.approx(9.5)
    assert float(values["vol_ann"]) == pytest.approx(20.0)
    assert float(values["atr_pct"]) == pytest.approx(3.5)
    assert float(values["ch_width"]) == pytest.approx(30.0)
    assert float(values["slope_ann"]) == pytest.approx(2.0)


def test_ops_requires_csrf(client):
    r = client.post("/api/v1/ops/backup")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


def test_unknown_asset_is_400(client):
    r = client.get("/api/v1/screener/items?asset=nope")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_ARGUMENT"


def test_overlap_empty_db_is_structured_200(client):
    """Issue #120：空库不再返回 404/503，而是 200 + has_sync=false 空态。"""
    r = client.get("/api/v1/overlap/pairs?a=000300&b=000905")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["has_sync"] is False
    assert data["pairs"] == []


def test_overlap_missing_pair_is_404_after_sync(client):
    """已同步但请求不存在的指数组合仍是 404，不能把参数/数据错误洗成空态。"""
    from finhub.api.deps import get_repos

    repos = get_repos()
    repos.track.replace_index_weights(
        "000300", "2026-10-30", [("600000", "浦发银行", None, 1.0, None)]
    )
    r = client.get("/api/v1/overlap/pairs?a=000300&b=999999")
    assert r.status_code == 404


def _assert_friendly_validation_error(response):
    """参数校验失败必须是统一信封 + 中文说明，且不泄漏 pydantic 内部结构。"""
    assert response.status_code == 400
    payload = response.json()
    assert payload["ok"] is False
    error = payload["error"]
    # 结构化断言：校验层只允许 code + message，精确键集比子串扫描更可靠。
    assert set(error) == {"code", "message"}
    assert error["code"] == "INVALID_ARGUMENT"
    assert isinstance(error["message"], str)
    assert error["message"].startswith("参数校验失败：")
    for leaked in ("string_too_short", "string_too_long", "greater_than_equal",
                   "greater_than", "less_than_equal", "less_than", "json_invalid",
                   "int_parsing", "value_error"):
        assert leaked not in error["message"]


def test_backtest5m_empty_code_returns_friendly_message(client):
    r = client.post("/api/v1/backtest5m/run", json={"code": ""})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "代码" in message
    assert "不能为空" in message


def test_query_validation_is_friendly_across_endpoints(client):
    r = client.get("/api/v1/screener/items", params={"asset": "stock", "page": 0})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "页码" in message
    assert "大于等于 1" in message


def test_body_validation_is_friendly_across_endpoints(client):
    r = client.post("/api/v1/grid/analyze", json={"code": "600000", "capital": 1})
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "资金" in message
    assert "大于等于 1000" in message


def test_malformed_json_body_is_friendly(client):
    r = client.post("/api/v1/backtest5m/run", content=b"{",
                    headers={"Content-Type": "application/json"})
    _assert_friendly_validation_error(r)
    assert r.json()["error"]["message"] == "参数校验失败：请求体不是合法的 JSON"


def test_multiple_invalid_fields_appends_count(client):
    r = client.post("/api/v1/grid/analyze", json={"code": "", "capital": 1})
    _assert_friendly_validation_error(r)
    assert r.json()["error"]["message"] == (
        "参数校验失败：代码不能为空（共 2 项参数不合法）"
    )


def test_path_param_validation_is_friendly(client):
    # /ops/jobs/{job_id}/log 的 job_id 是 int 路径参数
    r = client.get("/api/v1/ops/jobs/not-an-int/log")
    _assert_friendly_validation_error(r)
    message = r.json()["error"]["message"]
    assert "任务编号" in message
    assert "整数" in message


def test_business_invalid_argument_keeps_detail(client):
    # 业务层 FinHubError 与校验层不同：仍保留 message + 可选 detail。
    r = client.get("/api/v1/screener/items", params={"asset": "bogus"})
    assert r.status_code == 400
    error = r.json()["error"]
    assert error["code"] == "INVALID_ARGUMENT"
    assert isinstance(error["message"], str) and error["message"]
    assert "detail" in error


@pytest.mark.parametrize("field,value,fragment", [
    ("k", 0, "网格系数"),
    ("k", 5.1, "网格系数"),
    ("stop_loss_pct", -1, "破网止损比例"),
    ("stop_loss_pct", 50.1, "破网止损比例"),
    ("slippage_pct", -0.1, "滑点比例"),
    ("slippage_pct", 10.1, "滑点比例"),
    # price_limit_pct 是百分比（未传=None 按标的自动），不是 0~1 小数；0 表示关闭。
    ("price_limit_pct", -0.1, "涨跌停比例"),
    ("price_limit_pct", 50.1, "涨跌停比例"),
    ("stamp_tax_pct", -1, "印花税比例"),
    ("stamp_tax_pct", 1.1, "印花税比例"),
    ("transfer_fee_pct", -0.1, "过户费比例"),
    ("transfer_fee_pct", 1.1, "过户费比例"),
    ("capital", -1, "资金"),
    ("fee", -0.1, "回测手续费率"),
    ("min_fee", -1, "最低佣金"),
    ("max_positions", -1, "最大持仓数"),
    ("lower", 0, "区间下限"),
    ("lower", 0.0005, "区间下限"),
    ("upper", -1, "区间上限"),
    ("upper", 0.0005, "区间上限"),
])
def test_backtest5m_boundary_params_are_friendly(client, field, value, fragment):
    r = client.post(
        "/api/v1/backtest5m/run",
        json={"code": "600000", field: value},
    )
    _assert_friendly_validation_error(r)
    assert fragment in r.json()["error"]["message"]


@pytest.mark.parametrize("field,value,fragment", [
    ("k_start", 0, "K 起始值"),
    ("k_end", -1, "K 结束值"),
    ("k_step", 0, "K 步长"),
    ("window_days", 19, "滚动窗口天数"),
    ("in_sample_ratio", 1.0, "样本内比例"),
    ("min_oos_days", -1, "最少样本外天数"),
    ("min_oos_days", 100_001, "最少样本外天数"),
    ("n_trials", 0, "试验次数"),
    ("startup_trials", 0, "预热试验次数"),
])
def test_backtest5m_plateau_boundary_params_are_friendly(client, field, value, fragment):
    r = client.post(
        "/api/v1/backtest5m/plateau",
        json={"code": "600000", field: value},
    )
    _assert_friendly_validation_error(r)
    assert fragment in r.json()["error"]["message"]


@pytest.mark.parametrize("stop_losses,fragment", [
    ([-1], "破网止损列表第 1 项"),
    ([0, -1], "破网止损列表第 2 项"),
    ([], "破网止损列表至少需要 1 项"),
])
def test_backtest5m_stop_losses_item_boundary(client, stop_losses, fragment):
    r = client.post(
        "/api/v1/backtest5m/plateau",
        json={"code": "600000", "stop_losses": stop_losses},
    )
    _assert_friendly_validation_error(r)
    assert fragment in r.json()["error"]["message"]


def test_zero_percentage_rules_are_valid_disabled_values():
    """0 是「关闭规则」的合法值，不能被边界约束误杀。"""
    from finhub.backtest5m.router import RunRequest

    req = RunRequest(
        code="600000",
        price_limit_pct=0,
        stop_loss_pct=0,
        slippage_pct=0,
    )
    assert req.price_limit_pct == 0
    assert req.stop_loss_pct == 0
    assert req.slippage_pct == 0

    # ETF/可转债显式传 0 免印花税/过户费，也必须通过边界校验。
    etf = RunRequest(code="510300", stamp_tax_pct=0, transfer_fee_pct=0)
    assert etf.stamp_tax_pct == 0
    assert etf.transfer_fee_pct == 0


def test_zero_rules_reach_service_end_to_end(client):
    """0 值必须穿过 API 校验进入 service，而不是被校验层二次拦截。"""
    r = client.post(
        "/api/v1/backtest5m/run",
        json={
            "code": "600000",
            "price_limit_pct": 0,
            "stop_loss_pct": 0,
            "slippage_pct": 0,
            "stamp_tax_pct": 0,
            "transfer_fee_pct": 0,
        },
    )
    assert r.status_code == 400
    # 无本地 5m 缓存时由 service 返回 HTTPException(detail=...)，不是校验层信封。
    assert "detail" in r.json()
    assert "参数校验失败" not in r.json()["detail"]


def test_report_request_inherits_run_constraints():
    from pydantic import ValidationError

    from finhub.backtest5m.router import ReportRequest

    with pytest.raises(ValidationError):
        ReportRequest(code="600000", k=0)
    with pytest.raises(ValidationError):
        ReportRequest(code="600000", stop_loss_pct=-1)

    valid = ReportRequest(code="600000")
    assert valid.engine == "auto"
    assert valid.max_trades == 200
