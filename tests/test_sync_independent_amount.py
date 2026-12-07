"""独立日 K 真实成交额同步与去旧依赖回归测试（纯离线）。"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from finhub.db.connection import Database
from finhub.db.repositories import (
    BarRepository,
    InstrumentRepository,
    MetricRepository,
    OpsRepository,
    Repos,
    ScreenRepository,
    TrackRepository,
)
from finhub.errors import SourceRateLimited
from finhub.services import sync as sync_service
from finhub.sources.base import Bar, Quote


def _build_repos(tmp_path: Path) -> tuple[Database, Repos]:
    db = Database(tmp_path / "finhub.db")
    db.init()
    repos = Repos(
        instrument=InstrumentRepository(db),
        bar=BarRepository(db),
        metric=MetricRepository(db),
        screen=ScreenRepository(db),
        track=TrackRepository(db),
        ops=OpsRepository(db),
    )
    return db, repos


def _query_bars(db: Database, iid: int) -> dict[str, tuple[float, str]]:
    with db.read() as conn:
        rows = conn.execute(
            "SELECT date, amount, source FROM bar_daily WHERE instrument_id=? AND adjust='qfq'",
            (iid,),
        ).fetchall()
    return {r["date"]: (float(r["amount"]), str(r["source"])) for r in rows}


def test_upsert_prefer_real_many_upgrades_est_and_protects_real(tmp_path: Path):
    db, repos = _build_repos(tmp_path)
    iid = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    d1 = "2026-12-03"
    d2 = "2026-12-04"

    # 1. 空库写入两条：d1 真实成交额，d2 估算成交额
    n1 = repos.bar.upsert_prefer_real_many(
        iid,
        [
            {"date": d1, "open": 10.0, "high": 10.5, "low": 9.9, "close": 10.35, "volume": 1000, "amount": 10350.0, "source": "fuyao"},
            {"date": d2, "open": 10.35, "high": 10.6, "low": 10.2, "close": 10.41, "volume": 2000, "amount": 20820.0, "source": "tencent:est_amount"},
        ],
    )
    assert n1 == 2

    # 2. 再次写入：估算不能覆盖 d1 真实值；真实值可以升级 d2 估算行
    n2 = repos.bar.upsert_prefer_real_many(
        iid,
        [
            {"date": d1, "open": 10.0, "high": 10.5, "low": 9.9, "close": 10.35, "volume": 1000, "amount": 99999.0, "source": "tencent:est_amount"},
            {"date": d2, "open": 10.35, "high": 10.6, "low": 10.2, "close": 10.41, "volume": 2000, "amount": 20999.5, "source": "tencent:quote"},
        ],
    )
    assert n2 == 1
    bars = _query_bars(db, iid)
    assert bars[d1] == (10350.0, "fuyao")
    assert bars[d2] == (20999.5, "tencent:quote")

    # 3. 不同真实源之间也不互相覆写（已存在真实值即锁定）
    n3 = repos.bar.upsert_prefer_real_many(
        iid,
        [{"date": d2, "open": 10.35, "high": 10.6, "low": 10.2, "close": 10.41, "volume": 2000, "amount": 30000.0, "source": "fuyao"}],
    )
    assert n3 == 0
    assert _query_bars(db, iid)[d2] == (20999.5, "tencent:quote")


def test_upgrade_est_amounts_and_list_est_amount_instruments(tmp_path: Path):
    db, repos = _build_repos(tmp_path)
    iid_a = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    iid_b = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")
    today = dt.date.today().isoformat()
    old_day = (dt.date.today() - dt.timedelta(days=45)).isoformat()

    repos.bar.upsert_prefer_real_many(
        iid_a,
        [
            {"date": today, "open": 10.0, "high": 10.5, "low": 9.9, "close": 10.4, "volume": 100, "amount": 1040.0, "source": "tencent:est_amount"},
            {"date": old_day, "open": 9.0, "high": 9.5, "low": 8.9, "close": 9.2, "volume": 100, "amount": 920.0, "source": "tencent:est_amount"},
        ],
    )
    repos.bar.upsert_prefer_real_many(
        iid_b,
        [{"date": today, "open": 4.0, "high": 4.1, "low": 3.9, "close": 4.08, "volume": 1000, "amount": 4080.0, "source": "fuyao"}],
    )

    listed = repos.bar.list_est_amount_instruments(("stock", "etf"), lookback_days=30)
    assert len(listed) == 1
    assert listed[0]["code"] == "600000"
    assert listed[0]["est_days"] == 1

    # 忽略非法 / 估算 source 的升级请求
    assert repos.bar.upgrade_est_amounts([(iid_a, today, "qfq", 1055.0, "tencent:est_amount")]) == 0
    assert repos.bar.upgrade_est_amounts([(iid_a, today, "qfq", 0.0, "tencent:quote")]) == 0
    # 真实升级
    assert repos.bar.upgrade_est_amounts([(iid_a, today, "qfq", 1055.0, "tencent:quote")]) == 1
    assert _query_bars(db, iid_a)[today] == (1055.0, "tencent:quote")
    assert repos.bar.list_est_amount_instruments(("stock", "etf"), lookback_days=30) == []


def test_sync_live_bars_merges_quotes_preserves_real_bars_and_reuses_stock_quotes(tmp_path: Path, monkeypatch):
    db, repos = _build_repos(tmp_path)
    iid_s = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    iid_e = repos.instrument.upsert("etf", "510300", "沪深300ETF", exchange="SH")

    today = dt.date.today().isoformat()
    yesterday = (dt.date.today() - dt.timedelta(days=1)).isoformat()

    # 预置昨天一条估算行，验证当日有快照时可直接升级，无快照日保留估算等待 fuyao 回补
    repos.bar.upsert_prefer_real_many(
        iid_s,
        [{"date": yesterday, "open": 10.2, "high": 10.4, "low": 10.1, "close": 10.3, "volume": 100, "amount": 1030.0, "source": "tencent:est_amount"}],
    )

    quote_calls: list[tuple[list[str], str]] = []

    class FakeRegistry:
        sources = {}

        def quotes(self, codes, asset="stock"):
            quote_calls.append((list(codes), asset))
            if asset == "stock":
                return [
                    Quote(
                        code="600000",
                        name="浦发银行",
                        price=10.41,
                        prev_close=10.35,
                        volume=78_101_900.0,
                        amount=804_850_000.0,
                        total_mv=305_500_000_000.0,
                        float_mv=305_500_000_000.0,
                        ts=f"{today} 15:00:00",
                        source="tencent",
                    )
                ]
            if asset == "etf":
                return [
                    Quote(
                        code="510300",
                        name="沪深300ETF",
                        price=4.08,
                        volume=3_880_006_600.0,
                        amount=15_892_240_000.0,
                        ts=f"{today} 15:00:00",
                        source="tencent",
                    )
                ]
            return []

        def bars(self, code, days, *, asset="stock", adjust="qfq"):
            if code == "600000":
                # 模拟腾讯日K不带成交额：today 应命中 quote 真实成交额，yesterday 保持估算
                return [
                    Bar(date=yesterday, open=10.2, high=10.4, low=10.1, close=10.3, volume=100.0, amount=0.0, source="tencent"),
                    Bar(date=today, open=10.35, high=10.5, low=10.3, close=10.41, volume=78_101_900.0, amount=0.0, source="tencent"),
                ]
            # 模拟 fuyao 等已带真实 amount 的数据源：应原样保留真实 amount 与 source
            return [
                Bar(date=today, open=4.05, high=4.10, low=4.02, close=4.08, volume=3_880_006_600.0, amount=15_892_236_000.0, source="fuyao"),
            ]

    monkeypatch.setattr(sync_service, "get_registry", lambda: FakeRegistry())
    monkeypatch.setattr(sync_service.tracking, "sync_index_closes_and_calendar", lambda repos_arg, days=30: {"saved": 0})

    res = sync_service.sync_live_bars(db, repos, assets=("stock", "etf"), backfill_est_days=0)

    # stock 快照只拉取一次，被 sync_stock_caps 直接复用
    assert [a for _codes, a in quote_calls] == ["stock", "etf"]
    assert res["stock_caps"]["updated"] == 1

    stock_bars = _query_bars(db, iid_s)
    assert stock_bars[today] == (804_850_000.0, "tencent:quote")
    assert stock_bars[yesterday] == (1030.0, "tencent:est_amount")

    etf_bars = _query_bars(db, iid_e)
    assert etf_bars[today] == (15_892_236_000.0, "fuyao")


def test_sync_live_bars_upgrades_existing_today_est_row_without_refetching_bars(tmp_path: Path, monkeypatch):
    db, repos = _build_repos(tmp_path)
    iid_s = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    today = dt.date.today().isoformat()

    # 假设早些时候已经写入了今天的估算行，因此 targets 为空，不重拉日K，但仍应由快照升级成交额
    repos.bar.upsert_prefer_real_many(
        iid_s,
        [{"date": today, "open": 10.3, "high": 10.5, "low": 10.2, "close": 10.41, "volume": 1000.0, "amount": 10410.0, "source": "tencent:est_amount"}],
    )

    class FakeRegistry:
        sources = {}

        def quotes(self, codes, asset="stock"):
            return [
                Quote(
                    code="600000",
                    name="浦发银行",
                    price=10.41,
                    amount=804_850_000.0,
                    total_mv=300_000_000_000.0,
                    ts=f"{today} 15:00:00",
                    source="tencent",
                )
            ]

        def bars(self, *args, **kwargs):
            pytest.fail("latest_map 已是今日，不应重复拉取 bars")

    monkeypatch.setattr(sync_service, "get_registry", lambda: FakeRegistry())
    monkeypatch.setattr(sync_service.tracking, "sync_index_closes_and_calendar", lambda repos_arg, days=30: {"saved": 0})

    res = sync_service.sync_live_bars(db, repos, assets=("stock",), backfill_est_days=0)
    assert res["stock"]["quote_upgraded"] == 1
    assert _query_bars(db, iid_s)[today] == (804_850_000.0, "tencent:quote")


def test_backfill_real_amounts_upgrades_est_and_stops_gracefully_on_rate_limit(tmp_path: Path):
    db, repos = _build_repos(tmp_path)
    iid_1 = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    iid_2 = repos.instrument.upsert("stock", "600001", "邯郸钢铁", exchange="SH")
    d1 = (dt.date.today() - dt.timedelta(days=2)).isoformat()
    d2 = (dt.date.today() - dt.timedelta(days=1)).isoformat()

    for iid in (iid_1, iid_2):
        repos.bar.upsert_prefer_real_many(
            iid,
            [
                {"date": d1, "open": 10.0, "high": 10.2, "low": 9.9, "close": 10.1, "volume": 100.0, "amount": 1010.0, "source": "tencent:est_amount"},
                {"date": d2, "open": 10.1, "high": 10.3, "low": 10.0, "close": 10.2, "volume": 200.0, "amount": 2040.0, "source": "tencent:est_amount"},
            ],
        )

    # 1. fuyao 未启用时优雅跳过
    no_fuyao_reg = type("Reg", (), {"sources": {}})()
    skip_res = sync_service.backfill_real_amounts(db, repos, registry=no_fuyao_reg)
    assert skip_res["skipped"] == "fuyao disabled"

    # 2. fuyao 正常回补真实成交额
    class OkFuyao:
        enabled = True

        def bars_batch(self, codes, days, *, asset="stock", adjust="qfq"):
            return {
                "600000": [
                    Bar(date=d1, open=10.0, high=10.2, low=9.9, close=10.1, volume=100.0, amount=111111.0, source="fuyao"),
                    Bar(date=d2, open=10.1, high=10.3, low=10.0, close=10.2, volume=200.0, amount=222222.0, source="fuyao"),
                ]
            }

    ok_res = sync_service.backfill_real_amounts(
        db,
        repos,
        max_symbols=10,
        workers=1,
        registry=type("Reg", (), {"sources": {"fuyao": OkFuyao()}})(),
    )
    assert ok_res["upgraded_rows"] == 2
    assert ok_res["rate_limited"] is False
    assert _query_bars(db, iid_1)[d1] == (111111.0, "fuyao")
    assert _query_bars(db, iid_1)[d2] == (222222.0, "fuyao")

    # 3. 遇 429 限流时优雅早停，不抛异常（iid_2 仍待补）
    class RateLimitedFuyao:
        enabled = True

        def bars_batch(self, codes, days, *, asset="stock", adjust="qfq"):
            raise SourceRateLimited("rate limited")

    rl_res = sync_service.backfill_real_amounts(
        db,
        repos,
        max_symbols=10,
        workers=1,
        registry=type("Reg", (), {"sources": {"fuyao": RateLimitedFuyao()}})(),
    )
    assert rl_res["rate_limited"] is True
    assert rl_res["failed_batches"] == 1
    assert _query_bars(db, iid_2)[d1][1] == "tencent:est_amount"


def test_env_example_drops_legacy_db_vars():
    env_example = Path(__file__).resolve().parents[1] / "deploy" / "finhub.env.example"
    text = env_example.read_text(encoding="utf-8")
    assert "FINHUB_LEGACY_" not in text
    assert "grid_screener.db" not in text
    assert "ashare.db" not in text
