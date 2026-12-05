"""主力追踪全链路在线同步（份额/净值/指数日线/国证权重/龙虎榜融合）离线单测。"""
from __future__ import annotations

import datetime as dt

import pytest

from finhub.core.main_force import summarize_day
from finhub.services import tracking
from finhub.sources import track_feeds
from finhub.sources.base import Bar


class _FakeResp:
    def __init__(self, payload, status_code: int = 200):
        self._payload = payload
        self.status_code = status_code
        self.content = b"{}" if payload is not None else b""

    def json(self):
        return self._payload


class _FakeSession:
    def __init__(self, handler):
        self._handler = handler
        self.calls: list[tuple[str, dict]] = []

    def get(self, url, *, params=None, headers=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        return self._handler(url, dict(params or {}))


@pytest.fixture()
def repos(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    from finhub.api.deps import get_db, get_repos, reset_state
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()
    db = get_db()
    db.init()
    try:
        yield get_repos()
    finally:
        reset_state()
        get_settings.cache_clear()


def test_track_feeds_parsers():
    def handler(url, params):
        if "query.sse.com.cn" in url:
            return _FakeResp(
                {
                    "result": [
                        {
                            "SEC_CODE": "510300",
                            "STAT_DATE": params["STAT_DATE"],
                            "TOT_VOL": "5,793,438.77",
                            "ETF_TYPE": "跨市",
                        },
                        {
                            "SEC_CODE": "510010",
                            "STAT_DATE": params["STAT_DATE"],
                            "TOT_VOL": "100",
                            "ETF_TYPE": "单市",
                        },
                    ]
                }
            )
        if "www.szse.cn" in url:
            page = int(params.get("PAGENO", 1))
            data_by_page = {
                1: [{"size_date": "2026-12-04", "current_size": "5,849,345.49"}],
                2: [{"size_date": "2026-12-03", "current_size": "5,781,745.49"}],
            }
            return _FakeResp(
                [
                    {
                        "metadata": {"pagecount": 2},
                        "data": data_by_page.get(page, []),
                    }
                ]
            )
        if "api.fund.eastmoney.com" in url:
            return _FakeResp(
                {
                    "Data": {
                        "LSJZList": [
                            {"FSRQ": "2026-12-04", "DWJZ": "4.0814", "LJJZ": "1.84"},
                            {"FSRQ": "2026-12-03", "DWJZ": "4.1365", "LJJZ": "1.87"},
                        ]
                    }
                }
            )
        if "www.cnindex.com.cn" in url:
            return _FakeResp(
                {
                    "code": 200,
                    "data": {
                        "total": 2,
                        "rows": [
                            {"dateStr": "2026-12-04", "seccode": "300750", "secname": "宁德时代", "weight": "60.5"},
                            {"dateStr": "2026-12-04", "seccode": "300308", "secname": "中际旭创", "weight": "39.5"},
                        ],
                    },
                }
            )
        raise AssertionError(f"unexpected url: {url}")

    sess = _FakeSession(handler)

    sse = track_feeds.fetch_sse_etf_shares("2026-12-04", codes={"510300"}, session=sess)
    assert sse == {"510300": (dt.date(2026, 12, 4), 57934387700, "跨市")}

    szse = track_feeds.fetch_szse_etf_shares("159915", "2026-12-01", "2026-12-04", session=sess)
    assert szse == {
        dt.date(2026, 12, 4): 58493454900,
        dt.date(2026, 12, 3): 57817454900,
    }

    navs = track_feeds.fetch_em_etf_navs("510300", session=sess)
    assert navs == {dt.date(2026, 12, 4): 4.0814, dt.date(2026, 12, 3): 4.1365}

    wdate, wrows = track_feeds.fetch_cnindex_weights("399006", session=sess)
    assert wdate == "2026-12-04"
    assert len(wrows) == 2
    assert wrows[0][0] == "300750"
    assert wrows[0][3] == pytest.approx(0.605)


def test_sync_track_data_backfills_after_nov24_and_respects_final_cutoff(repos):
    # 模拟旧库 11-24 为止的历史数据，之后中断到 12-04
    base_days = [
        "2026-11-20",
        "2026-11-21",
        "2026-11-24",
    ]
    all_days = base_days + [
        "2026-11-25",
        "2026-11-26",
        "2026-11-27",
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
    ]
    repos.track.set_calendar(base_days, "legacy")

    sh_id = repos.track.ensure_instrument("etf", "510300", "沪深300ETF华泰柏瑞", "SH")
    repos.track.upsert_etf_profile(sh_id, {"manager": "华泰柏瑞", "group_id": "000300", "exchange": "SH"})
    sz_id = repos.track.ensure_instrument("etf", "159915", "创业板ETF易方达", "SZ")
    repos.track.upsert_etf_profile(sz_id, {"manager": "易方达", "group_id": "399006", "exchange": "SZ"})

    # 一只未设 group_id 的 screener ETF 不应被拉取
    scr_id = repos.track.ensure_instrument("etf", "510010", "治理ETF", "SH")

    repos.track.upsert_shares([
        (sh_id, "2026-11-24", 5_500_000_000, "final"),
        (sz_id, "2026-11-24", 5_600_000_000, "final"),
    ])
    repos.track.upsert_navs([
        (sh_id, "2026-11-24", 4.00, 4.01, "legacy"),
        (sz_id, "2026-11-24", 2.40, 2.41, "legacy"),
    ])

    class _FakeReg:
        def bars(self, code, days, *, asset="stock", adjust="none"):
            if code == "159915":
                return [Bar(d, 2.4, 2.5, 2.3, 2.45, 1000, 2450) for d in all_days]
            if code == "510300":
                return [Bar(d, 4.0, 4.1, 3.9, 4.08, 1000, 4080) for d in all_days]
            base = 4000.0 if code == "000300" else 2400.0
            return [Bar(d, base, base + 10, base - 10, base + i * 5.0, 1000, 10000) for i, d in enumerate(all_days)]

    def handler(url, params):
        if "query.sse.com.cn" in url:
            sd = params["STAT_DATE"]
            if sd == "2026-11-26":
                raise ConnectionError("temporary sse timeout")
            idx = all_days.index(sd)
            return _FakeResp({
                "result": [
                    {"SEC_CODE": "510300", "STAT_DATE": sd, "TOT_VOL": f"{550000 + idx * 1000}", "ETF_TYPE": "跨市"},
                ]
            })
        if "www.szse.cn" in url:
            return _FakeResp([
                {
                    "metadata": {"pagecount": 1},
                    "data": [
                        {"size_date": d, "current_size": f"{560000 + i * 1000}"}
                        for i, d in enumerate(all_days)
                        if d > "2026-11-24"
                    ],
                }
            ])
        if "api.fund.eastmoney.com" in url:
            code = params["fundCode"]
            val = "4.0814" if code == "510300" else "2.3701"
            return _FakeResp({"Data": {"LSJZList": [{"FSRQ": d, "DWJZ": val} for d in all_days]}})
        raise AssertionError(f"unexpected url: {url}")

    sess = _FakeSession(handler)
    # 假设当前时间为 2026-12-05 07:00 CST（尚未到 12-04 定稿 cutoff 08:30）
    early_now = dt.datetime(2026, 12, 5, 7, 0, tzinfo=tracking.TZ8)
    res = tracking.sync_track_data(repos, now=early_now, session=sess, registry=_FakeReg())

    assert res["shares"] > 0
    assert res["navs"] > 0
    assert res["closes"] > 0
    assert any("sse:2026-11-26" in err for err in res["errors"])

    # 未设 group_id 的 screener ETF 不得产生份额写入
    shares_map = repos.track.shares_by_instrument()
    assert scr_id not in shares_map
    assert "2026-12-03" in shares_map[sh_id]
    assert "2026-12-04" in shares_map[sz_id]

    # 12-04 在 12-05 07:00 为 prelim，12-03 为 final
    prelim = repos.track.prelim_days()
    assert "2026-12-04" in prelim[sh_id]
    assert "2026-12-03" not in prelim.get(sh_id, set())

    # upsert_navs 必须保留东财 DWJZ，不被 tencent close=None 覆盖
    nav_only = repos.track.navs("nav")
    close_only = repos.track.navs("close")
    assert nav_only[sh_id]["2026-12-04"] == pytest.approx(4.0814)
    assert close_only[sh_id]["2026-12-04"] == pytest.approx(4.08)

    # 到 12-05 09:00 再同步一次，12-04 自动由 prelim 转成 final，且 flow_dates 推进到 12-04
    final_now = dt.datetime(2026, 12, 5, 9, 0, tzinfo=tracking.TZ8)
    tracking.sync_track_data(repos, now=final_now, session=sess, registry=_FakeReg())
    assert "2026-12-04" not in repos.track.prelim_days().get(sh_id, set())

    flow = tracking.rebuild_flow(repos)
    assert flow["rows"] > 0
    assert repos.track.flow_dates(10)[-1] == "2026-12-04"

    # source_status 不得写入旧源名，应写入 track:* 新源名
    sids = {s["source_id"]: s for s in repos.ops.sources()}
    assert sids["track:etf_share"]["data_date"] == "2026-12-04"
    assert sids["track:etf_nav"]["data_date"] == "2026-12-04"
    assert sids["track:index_close"]["data_date"] == "2026-12-04"
    assert "sse_share" not in sids


def test_sync_overlap_weights_mixed_dates_and_cnindex_fallback(repos):
    a = [("600000", "浦发银行", None, 0.5, None), ("600036", "招商银行", None, 0.5, None)]
    b = [("600000", "浦发银行", None, 0.4, None), ("000001", "平安银行", None, 0.6, None)]
    repos.track.replace_index_weights("000300", "2026-11-30", a)
    repos.track.replace_index_weights("000905", "2026-11-30", b)

    def handler(url, params):
        assert params["indexcode"] == "399006"
        return _FakeResp({
            "code": 200,
            "data": {
                "rows": [
                    {"dateStr": "2026-12-04", "seccode": "600000", "secname": "浦发银行", "weight": "30"},
                    {"dateStr": "2026-12-04", "seccode": "300750", "secname": "宁德时代", "weight": "70"},
                ]
            },
        })

    res = tracking.sync_overlap_weights(repos, codes=("399006",), session=_FakeSession(handler))
    assert res["updated"] == ["399006"]
    assert res["latest_date"] == "2026-12-04"

    ov = tracking.rebuild_overlap(repos)
    assert ov["weight_date"] == "2026-12-04"
    assert set(ov["codes"]) == {"000300", "000905", "399006"}

    pair = tracking.overlap_pair(repos, "000300", "399006")
    assert pair["metrics"]["inter"] == 1
    members = tracking.overlap_members(repos, "000300", "399006", "both")
    assert members["total"] == 1 and members["items"][0]["code"] == "600000"


def test_main_force_payload_merges_fuyao_org_and_hot_money_boards(repos):
    repos.track.save_dragon_tiger(
        "2026-12-03",
        "all",
        {
            "trade_date": "2026-12-03",
            "items": [
                {
                    "thscode": "002407.SZ",
                    "ticker": "002407",
                    "name": "多氟多",
                    "change": 0.0999,
                    "net_value": 250_000_000.0,
                    "limit_reason": "日涨幅偏离7%",
                },
            ],
            "hot_money": [{"name": "某一线游资", "buying": 1e8}],
        },
    )
    repos.track.save_dragon_tiger(
        "2026-12-03",
        "org",
        {
            "trade_date": "2026-12-03",
            "items": [
                {"thscode": "002407.SZ", "ticker": "002407", "name": "多氟多", "net_value": 180_000_000.0},
            ],
        },
    )
    repos.track.save_dragon_tiger(
        "2026-12-03",
        "hot_money",
        {
            "trade_date": "2026-12-03",
            "items": [
                {"thscode": "002407.SZ", "ticker": "002407", "name": "多氟多", "net_value": 70_000_000.0},
                {"thscode": "300750.SZ", "ticker": "300750", "name": "宁德时代", "net_value": -30_000_000.0},
            ],
            "hot_money": [{"name": "游资营业部A", "buying": 7e7}],
        },
    )

    payload = tracking.main_force_payload(repos, day="2026-12-03", days=20)
    by_id = {f["id"]: f for f in payload["forces"]}
    assert by_id["institution"]["dt_amount"] == pytest.approx(180_000_000.0)
    assert by_id["hot_money"]["net_amount"] == pytest.approx(40_000_000.0)
    assert len(payload["dragon_items"]) == 2
    first = next(x for x in payload["dragon_items"] if x["code"] == "002407")
    assert first["change_pct"] == pytest.approx(9.99)
    assert first["org_net_buy"] == pytest.approx(180_000_000.0)
    assert first["hot_money_net_buy"] == pytest.approx(70_000_000.0)
    assert first["reason"] == "日涨幅偏离7%"
    assert any(c["source"] == "dragon" and c["force_id"] == "hot_money" for c in payload["clues"])
    # verify summarize_day consumes normalized items cleanly
    b, _, _ = summarize_day([], payload["dragon_items"], {})
    assert b["hot_money"]["dt_amount"] == pytest.approx(40_000_000.0)
