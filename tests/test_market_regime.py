"""市场环境判定器（core/market_regime.py + services/regime.py + API + waterline 筛选）离线测试。"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from finhub.core.market_regime import evaluate_market_regime
from finhub.services import market as market_service, regime as regime_service, tracking as tracking_service


def _cmp(median: float | None, up_count: int, matched_count: int, *, has_data: bool = True) -> dict:
    return {
        "has_data": has_data,
        "effective_from": "2026-11-06",
        "effective_to": "2026-12-04",
        "max_date": "2026-12-04",
        "summary": {
            "matched_count": matched_count,
            "up_count": up_count,
            "down_count": max(0, matched_count - up_count),
            "median_return_pct": median,
        },
    }


def test_evaluate_market_regime_all_five_states():
    # 1. unknown（数据待同步）
    unk = evaluate_market_regime({"has_data": False}, {"synced": False})
    assert unk["code"] == "unknown"
    assert unk["label"] == "数据待同步"
    assert unk["has_data"] is False
    assert unk["grid_adjustment"]["has_adjustment"] is False
    assert unk["screener_filter"]["waterline"] is None

    # 2. support_bottom（护盘筑底：20日偏弱 + 国家队放量/≥30亿；以及逆势护盘触发）
    sup = evaluate_market_regime(
        _cmp(-3.5, 1600, 5000),
        {"synced": True, "as_of": "2026-12-04", "days": 5, "net_amount": 4_200_000_000.0, "has_counter": False, "has_signal": True, "max_z": 6.5},
    )
    assert sup["code"] == "support_bottom"
    assert sup["label"] == "护盘筑底"
    assert sup["tone"] == "good"
    assert sup["grid_adjustment"]["upper_shift_pct"] == 4.0
    assert sup["grid_adjustment"]["lower_shift_pct"] == 0.0
    assert sup["grid_adjustment"]["base_ratio_scale"] == 1.25
    assert sup["screener_filter"]["waterline"] == "low"
    assert sup["evidence"]["national_team_5d"]["active"] is True

    sup_counter = evaluate_market_regime(
        _cmp(0.5, 2600, 5000),
        {"synced": True, "as_of": "2026-12-04", "days": 5, "net_amount": 500_000_000.0, "has_counter": True, "has_signal": True, "max_z": 7.1},
    )
    assert sup_counter["code"] == "support_bottom"

    # 3. overheated（单边过热）
    hot = evaluate_market_regime(
        _cmp(6.8, 3600, 5000),
        {"synced": True, "as_of": "2026-12-04", "days": 5, "net_amount": -200_000_000.0, "has_counter": False, "has_signal": False},
    )
    assert hot["code"] == "overheated"
    assert hot["label"] == "单边过热"
    assert hot["grid_adjustment"]["lower_shift_pct"] == 2.0
    assert hot["grid_adjustment"]["upper_shift_pct"] == 0.0
    assert hot["grid_adjustment"]["base_ratio_scale"] == 0.5
    assert hot["screener_filter"]["waterline"] == "not_high"

    # 4. weak_downtrend（弱势阴跌：偏弱且国家队未显著托底，含未同步降级场景）
    weak = evaluate_market_regime(_cmp(-4.2, 1400, 5000), {"synced": False})
    assert weak["code"] == "weak_downtrend"
    assert weak["label"] == "弱势阴跌"
    assert weak["grid_adjustment"]["lower_shift_pct"] == -5.0
    assert weak["grid_adjustment"]["upper_shift_pct"] == 0.0
    assert weak["grid_adjustment"]["base_ratio_scale"] == 0.5
    assert weak["screener_filter"]["waterline"] == "low"
    assert weak["evidence"]["national_team_5d"]["synced"] is False

    # 5. range_bound（箱体震荡）
    rng = evaluate_market_regime(
        _cmp(1.2, 2700, 5000),
        {"synced": True, "as_of": "2026-12-04", "days": 5, "net_amount": 200_000_000.0, "has_counter": False, "has_signal": False},
    )
    assert rng["code"] == "range_bound"
    assert rng["label"] == "箱体震荡"
    assert rng["grid_adjustment"]["has_adjustment"] is False
    assert rng["screener_filter"]["waterline"] is None


@pytest.fixture()
def regime_client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.api.deps import get_db, get_repos, reset_state
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    market_service.invalidate_compare_cache()
    regime_service.invalidate_regime_cache()

    from finhub.api.app import create_app

    get_db().init()
    client = TestClient(create_app())
    yield client, get_repos()
    market_service.invalidate_compare_cache()
    regime_service.invalidate_regime_cache()


def _seed_22_days_and_flow(repos, *, pct_change: float = -0.05, etf_delta: int = 1_500_000_000):
    base_day = dt.date(2026, 11, 2)
    dates = [(base_day + dt.timedelta(days=i)).isoformat() for i in range(22)]
    start_px = 10.0
    end_px = round(start_px * (1.0 + pct_change), 4)

    for idx, code in enumerate(("600000", "600001", "600002")):
        iid = repos.instrument.upsert("stock", code, f"测试股{idx}", exchange="SH")
        bars = []
        for i, d in enumerate(dates):
            px = start_px if i < 21 else end_px
            bars.append({"date": d, "open": px, "high": px, "low": px, "close": px, "volume": 1000, "amount": 10000})
        repos.bar.upsert_many(iid, bars, adjust="qfq", source="test")

    # 写入最近 5 天宽基 ETF 流向与指数收盘（触发逆势护盘 / 净申购）
    etf_iid = repos.track.ensure_instrument("etf", "510300", "沪深300ETF", "SH")
    repos.track.upsert_etf_profile(etf_iid, {"manager": "华泰柏瑞", "group_id": "000300", "exchange": "SH"})
    with repos.track.db.write() as conn:
        for i, d in enumerate(dates[-5:]):
            conn.execute(
                """INSERT OR REPLACE INTO etf_flow_day
                   (day, instrument_id, status, s_t, s_prev, delta_s, r, nav, nav_source, amount_est, z, l1, group_l2)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    d,
                    etf_iid,
                    "final",
                    10_000_000_000 + etf_delta,
                    10_000_000_000,
                    etf_delta,
                    0.05,
                    4.0,
                    "lsjz",
                    float(etf_delta * 4.0) if i == 4 else 100_000_000.0,
                    7.2 if i == 4 else 1.0,
                    1 if i == 4 else 0,
                    1 if i == 4 else 0,
                ),
            )
    repos.track.upsert_index_closes([("000300", dates[-2], 4000.0), ("000300", dates[-1], 3920.0)])


def test_market_regime_api_empty_and_populated_with_cache_invalidation(regime_client):
    client, repos = regime_client

    # 空库应返回 unknown 且 HTTP 200
    r0 = client.get("/api/v1/market/regime")
    assert r0.status_code == 200
    d0 = r0.json()["data"]
    assert d0["code"] == "unknown"
    assert d0["has_data"] is False

    # 写入 22 个交易日下跌数据 + 国家队放量护盘数据，调用 invalidate_compare_cache 后应切换为 support_bottom
    _seed_22_days_and_flow(repos, pct_change=-0.06, etf_delta=1_200_000_000)
    # 缓存未失效前仍命中旧缓存
    assert client.get("/api/v1/market/regime").json()["data"]["code"] == "unknown"

    market_service.invalidate_compare_cache()
    r1 = client.get("/api/v1/market/regime")
    assert r1.status_code == 200
    d1 = r1.json()["data"]
    assert d1["code"] == "support_bottom"
    assert d1["label"] == "护盘筑底"
    assert d1["has_data"] is True
    assert d1["evidence"]["compare_20d"]["median_return_pct"] == -6.0
    assert d1["evidence"]["national_team_5d"]["synced"] is True
    assert d1["evidence"]["national_team_5d"]["has_counter"] is True
    assert d1["screener_filter"]["waterline"] == "low"


def test_screener_items_waterline_filter_and_validation(regime_client, monkeypatch):
    client, repos = regime_client
    s_low = repos.instrument.upsert("stock", "600001", "低位股", exchange="SH")
    s_mid = repos.instrument.upsert("stock", "600002", "中位股", exchange="SH")
    s_high = repos.instrument.upsert("stock", "600003", "高位股", exchange="SH")

    # pos = (close - p20) / (p80 - p20): 0.20, 0.50, 0.85
    repos.metric.upsert_many([
        {"instrument_id": s_low, "asset": "stock", "as_of": "2026-12-04", "close": 12.0, "p20": 10.0, "p50": 15.0, "p80": 20.0},
        {"instrument_id": s_mid, "asset": "stock", "as_of": "2026-12-04", "close": 15.0, "p20": 10.0, "p50": 15.0, "p80": 20.0},
        {"instrument_id": s_high, "asset": "stock", "as_of": "2026-12-04", "close": 18.5, "p20": 10.0, "p50": 15.0, "p80": 20.0},
    ])
    run_id = repos.screen.start_run("test")
    repos.screen.save_results(run_id, "stock", [
        {"instrument_id": s_low, "passed": True, "score": 80.0, "grade": "A"},
        {"instrument_id": s_mid, "passed": True, "score": 85.0, "grade": "A"},
        {"instrument_id": s_high, "passed": True, "score": 90.0, "grade": "A"},
    ])
    repos.screen.finish_run(run_id, "success", data_as_of="2026-12-04")
    repos.screen.activate(run_id, ("stock",), "2026-12-04")

    # 无 waterline：3 条
    all_resp = client.get("/api/v1/screener/items?asset=stock")
    assert all_resp.status_code == 200
    assert all_resp.json()["data"]["total"] == 3

    # waterline=low：仅 <= 30% 的 600001
    low_resp = client.get("/api/v1/screener/items?asset=stock&waterline=low")
    assert low_resp.status_code == 200
    low_data = low_resp.json()["data"]
    assert low_data["total"] == 1
    assert [it["code"] for it in low_data["items"]] == ["600001"]

    # waterline=not_high：排除 >= 70% 的 600003，保留 600002、600001
    nh_resp = client.get("/api/v1/screener/items?asset=stock&waterline=not_high")
    assert nh_resp.status_code == 200
    nh_data = nh_resp.json()["data"]
    assert nh_data["total"] == 2
    assert [it["code"] for it in nh_data["items"]] == ["600002", "600001"]

    # 非法 waterline 返回 400 中文错误
    bad_resp = client.get("/api/v1/screener/items?asset=stock&waterline=bad_val")
    assert bad_resp.status_code == 400
    assert bad_resp.json()["ok"] is False
    assert "low" in bad_resp.json()["error"]["message"]

    # rebuild_all 也必须使 regime 缓存失效
    monkeypatch.setattr(tracking_service, "rebuild_flow", lambda r: {"rows": 0})
    monkeypatch.setattr(tracking_service, "rebuild_overlap", lambda r: {"pairs": 0})
    regime_service.market_regime(repos)
    tracking_service.rebuild_all(repos)
    assert regime_service._REGIME_CACHE.get(regime_service._db_cache_key(repos)) is None
