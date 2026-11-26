import datetime as dt

import pytest


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    from finhub.api.deps import reset_state
    get_settings.cache_clear()
    reset_state()
    from finhub.api.deps import get_db, get_repos
    db = get_db()
    db.init()
    repos = get_repos()
    days = []
    d = dt.date(2026, 7, 1)
    while len(days) < 90:
        if d.weekday() < 5:
            days.append(d.isoformat())
        d += dt.timedelta(days=1)
    repos.track.set_calendar(days, "test")
    for code, name, group in (("510300", "沪深300ETF", "000300"), ("510500", "中证500ETF", "000905")):
        iid = repos.track.ensure_instrument("etf", code, name, "SH")
        repos.track.upsert_etf_profile(iid, {"manager": "测试", "group_id": group,
                                             "exchange": "SH", "cross_market": True,
                                             "cross_market_source": "proxy"})
        shares = [(iid, day, 1_000_000_000 + i * 1_000_000, "final") for i, day in enumerate(days)]
        navs = [(iid, day, 4.0 + i * 0.001, None, "test") for i, day in enumerate(days)]
        repos.track.upsert_shares(shares)
        repos.track.upsert_navs(navs)
    # 两个指数，3 只交集
    a = {"600000": 0.3, "600036": 0.3, "000001": 0.2, "000002": 0.2}
    b = {"600000": 0.25, "600036": 0.25, "000001": 0.25, "300750": 0.25}
    for idx, w in (("000300", a), ("000905", b)):
        repos.track.replace_index_weights(idx, "2026-10-30",
                                          [(c, c, None, v, None) for c, v in w.items()])
    return repos


def test_rebuild_flow_and_overlap(repos):
    from finhub.services import tracking
    flow = tracking.rebuild_flow(repos)
    assert flow["rows"] > 0
    dates = repos.track.flow_dates(10)
    assert dates
    payload = tracking.flow_payload(repos, dates[-1])
    assert payload["items"] and payload["total"]["amount_est"] is not None
    ov = tracking.rebuild_overlap(repos)
    assert ov["pairs"] == 1
    pair = tracking.overlap_pair(repos, "000300", "000905")
    assert pair["status"] == "ok"
    assert pair["metrics"]["inter"] == 3
    assert pair["narrative"]
    matrix = tracking.overlap_matrix(repos, "smin")
    assert len(matrix["codes"]) == 2
    members = tracking.overlap_members(repos, "000300", "000905", "both")
    assert members["total"] == 3
    assert {x["code"] for x in members["items"]} == {"600000", "600036", "000001"}


def test_track_api(repos):
    from finhub.services import tracking
    tracking.rebuild_all(repos)
    from fastapi.testclient import TestClient
    from finhub.api.app import create_app
    c = TestClient(create_app())
    r = c.get("/api/v1/overlap/indices")
    assert r.status_code == 200
    r = c.get("/api/v1/overlap/pairs?a=000300&b=000905")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["inter"] == 3
    r = c.get("/api/v1/overlap/matrix?mode=count")
    assert r.status_code == 200
    r = c.get("/api/v1/track/etf/flow")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["items"]
