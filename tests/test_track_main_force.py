"""主力定义与归因引擎离线单测。"""
from __future__ import annotations

from finhub.core.main_force import (
    FORCE_DEFINITIONS,
    classify_etf_row,
    summarize_day,
)


def test_classify_etf_row_rules():
    # 1. 沪深300 ETF 出现 L1 异常放量 -> 国家队/汇金
    fid, tag = classify_etf_row({"group_id": "000300", "amount_est": 25e8, "l1": 1}, index_ret=0.002)
    assert fid == "national_team" and tag == "脉冲放量"

    # 2. 沪深300 ETF 在指数大跌 <= -1% 时逆势净申购 >= 3亿 -> 国家队/汇金 逆势护盘
    fid, tag = classify_etf_row({"group_id": "000300", "amount_est": 4e8, "l1": 0}, index_ret=-0.015)
    assert fid == "national_team" and tag == "逆势护盘"

    # 3. 沪深300 / 中证A500 常态温和申赎 -> 银行/险资/社保
    fid, tag = classify_etf_row({"group_id": "000510", "amount_est": 1.2e8, "l1": 0}, index_ret=0.005)
    assert fid == "bank_insurer" and tag == "价值配置"

    # 4. 科创50 / 创业板常态申赎 -> 机构席位
    fid, tag = classify_etf_row({"group_id": "000688", "amount_est": 2e8, "l1": 0}, index_ret=0.01)
    assert fid == "institution" and tag == "成长配置"


def test_summarize_day_combines_etf_and_dragon_tiger():
    etf_rows = [
        {"code": "510300", "name": "沪深300ETF", "group_id": "000300", "amount_est": 15e8, "l1": 1},
        {"code": "510050", "name": "上证50ETF", "group_id": "000016", "amount_est": 3e8, "l1": 0},
        {"code": "588000", "name": "科创50ETF", "group_id": "000688", "amount_est": 2e8, "l1": 0},
    ]
    dt_items = [
        {"code": "300750", "name": "宁德时代", "org_net_buy": 1.5e8, "hot_money_net_buy": -0.5e8},
        {"code": "002242", "name": "九阳股份", "org_net_buy": 0, "hot_money_net_buy": 2.0e8},
    ]
    buckets, tagged_etfs, tagged_dt = summarize_day(etf_rows, dt_items, {"000300": -0.012})

    assert len(FORCE_DEFINITIONS) == 4
    assert buckets["national_team"]["net_amount"] == 15e8
    assert buckets["national_team"]["has_counter"] is True
    assert buckets["bank_insurer"]["net_amount"] == 3e8
    assert buckets["institution"]["etf_amount"] == 2e8
    assert buckets["institution"]["dt_amount"] == 1.5e8
    assert buckets["institution"]["net_amount"] == 3.5e8
    assert buckets["hot_money"]["net_amount"] == 1.5e8
    assert tagged_etfs[0]["force_id"] == "national_team"
    assert set(tagged_dt[0]["force_ids"]) == {"institution", "hot_money"}


def test_main_force_payload_service(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    get_settings.cache_clear()
    from finhub.api.deps import get_db, get_repos, reset_state
    reset_state()
    from finhub.services import tracking

    db = get_db()
    db.init()
    repos = get_repos()

    repos.track.set_calendar(["2026-11-21", "2026-11-24"], "test")
    iid1 = repos.track.ensure_instrument("etf", "510300", "沪深300ETF", "SH")
    repos.track.upsert_etf_profile(iid1, {"group_id": "000300", "exchange": "SH"})
    iid2 = repos.track.ensure_instrument("etf", "588000", "科创50ETF", "SH")
    repos.track.upsert_etf_profile(iid2, {"group_id": "000688", "exchange": "SH"})

    repos.track.save_flow(
        ["2026-11-21", "2026-11-24"],
        [
            ("2026-11-21", iid1, "final", 100, 90, 10, 0.01, 4.0, "nav", 4e8, 1.0, 0.03, "cold", 60, 0, 0),
            ("2026-11-24", iid1, "final", 120, 100, 20, 0.05, 4.0, "nav", 20e8, 6.5, 0.03, "cold", 60, 1, 0),
            ("2026-11-24", iid2, "final", 60, 55, 5, 0.02, 1.0, "nav", 2e8, 1.2, 0.03, "cold", 60, 0, 0),
        ],
        [{"date": "2026-11-24", "level": "L1", "code": "510300", "name": "沪深300ETF", "group_id": "000300", "direction": "in", "amount_est": 20e8}],
    )
    repos.track.save_dragon_tiger(
        "2026-11-24",
        "all",
        {
            "trade_date": "2026-11-24",
            "stock_items": [
                {"code": "300750", "name": "宁德时代", "net_buy": 2.5e8, "org_net_buy": 1.8e8, "hot_money_net_buy": 0.7e8, "change_pct": 5.2, "reason": "日涨幅达15%"},
            ],
        },
    )

    payload = tracking.main_force_payload(repos, days=20)
    assert payload["date"] == "2026-11-24"
    assert len(payload["definitions"]) == 4
    by_id = {f["id"]: f for f in payload["forces"]}
    assert by_id["national_team"]["net_amount"] == 20e8
    assert by_id["institution"]["net_amount"] == 3.8e8
    assert by_id["hot_money"]["net_amount"] == 0.7e8
    assert payload["series"]["dates"] == ["2026-11-21", "2026-11-24"]
    assert payload["series"]["benchmark"]["close"] == [4.0, 4.0]
    assert len(payload["clues"]) >= 2
    assert len(payload["etf_items"]) == 2
    assert len(payload["dragon_items"]) == 1


def test_main_force_payload_follows_selected_date_and_window_days(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.config import get_settings
    get_settings.cache_clear()
    from finhub.api.deps import get_db, get_repos, reset_state
    reset_state()
    from fastapi.testclient import TestClient
    from finhub.api.app import create_app
    from finhub.services import tracking

    get_db().init()
    repos = get_repos()

    dates = [f"2026-11-{day:02d}" for day in range(10, 22)]  # 12 trading days
    repos.track.set_calendar(dates, "test")
    iid = repos.track.ensure_instrument("etf", "510300", "沪深300ETF", "SH")
    repos.track.upsert_etf_profile(iid, {"group_id": "000300", "exchange": "SH"})

    flow_rows = []
    for idx, d in enumerate(dates):
        # 每日申赎额逐日递增，方便区分不同交易日与不同窗口累计
        amt = float((idx + 1) * 1e8)
        flow_rows.append((d, iid, "final", 100, 90, 10, 0.01, 4.0, "nav", amt, 6.0, 0.03, "cold", 60, 1, 0))
    signals = [
        {"date": dates[2], "level": "L1", "code": "510300", "name": "沪深300ETF", "group_id": "000300", "direction": "in", "amount_est": 3e8},
        {"date": dates[-1], "level": "L1", "code": "510300", "name": "沪深300ETF", "group_id": "000300", "direction": "in", "amount_est": 12e8},
    ]
    repos.track.save_flow(dates, flow_rows, signals)

    client = TestClient(create_app())
    # 1. 切换交易日为中间日 dates[5] (amount = 6e8)，days=5 -> 仅累计到 dates[5]，不泄露后期信号
    r_mid_5 = client.get("/api/v1/track/main-force", params={"date": dates[5], "days": 5}).json()["data"]
    assert r_mid_5["date"] == dates[5]
    assert r_mid_5["window_days"] == 5
    nt_mid_5 = next(f for f in r_mid_5["forces"] if f["id"] == "national_team")
    assert nt_mid_5["net_amount"] == 6e8
    assert nt_mid_5["window_net_amount"] == sum((i + 1) * 1e8 for i in range(1, 6))  # 2+3+4+5+6 = 20e8
    assert all(str(c.get("date") or "") <= dates[5] for c in r_mid_5["clues"])

    # 2. 同交易日 dates[5] 下切换窗口 days=20 -> 包含从起点的前 6 日全部累计 (1+2+3+4+5+6 = 21e8)
    r_mid_20 = client.get("/api/v1/track/main-force", params={"date": dates[5], "days": 20}).json()["data"]
    nt_mid_20 = next(f for f in r_mid_20["forces"] if f["id"] == "national_team")
    assert nt_mid_20["window_days"] == 6
    assert nt_mid_20["window_net_amount"] == sum((i + 1) * 1e8 for i in range(0, 6))

    # 3. 切换交易日为最新日 dates[-1] (amount = 12e8)，days=5 -> 单日 12e8，5日累计 8+9+10+11+12 = 50e8
    r_last_5 = tracking.main_force_payload(repos, day=dates[-1], days=5)
    nt_last_5 = next(f for f in r_last_5["forces"] if f["id"] == "national_team")
    assert nt_last_5["net_amount"] == 12e8
    assert nt_last_5["window_net_amount"] == sum((i + 1) * 1e8 for i in range(7, 12))
    assert len(r_last_5["clues"]) >= 2
