"""标的目录定期同步（sync_universe + CLI sync universe）单元测试。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from finhub import cli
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
from finhub.services import sync


def _make_repos(tmp_path) -> tuple[Database, Repos]:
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


def test_sync_universe_adds_new_and_updates_existing(tmp_path):
    _db, repos = _make_repos(tmp_path)
    repos.instrument.upsert("stock", "600000", "浦发银行旧名", exchange="SH")

    class _Reg:
        def universe(self, asset: str):
            if asset == "stock":
                return [
                    SimpleNamespace(
                        code="600000",
                        name="浦发银行",
                        exchange="SH",
                        market="main",
                        listing_date="1999-11-10",
                        sector="银行",
                        is_st=False,
                    ),
                    SimpleNamespace(
                        code="688999",
                        name="新上市科创股",
                        exchange="SH",
                        market="star",
                        listing_date="2026-12-10",
                        sector=None,
                        is_st=False,
                    ),
                ]
            if asset == "etf":
                return [
                    SimpleNamespace(
                        code="510300",
                        name="沪深300ETF",
                        exchange="SH",
                        market=None,
                        listing_date=None,
                        sector=None,
                        is_st=False,
                    )
                ]
            raise RuntimeError("unsupported asset")

    res = sync.sync_universe(repos, assets=("stock", "etf", "cb"), registry=_Reg())
    assert res["ok"] is True
    assert res["total_upserted"] == 3
    assert res["total_added"] == 2
    assert res["assets"]["stock"] == {"fetched": 2, "upserted": 2, "added": 1}
    assert res["assets"]["etf"] == {"fetched": 1, "upserted": 1, "added": 1}
    assert "error" in res["assets"]["cb"]

    updated_stock = repos.instrument.get("stock", "600000")
    assert updated_stock is not None and updated_stock["name"] == "浦发银行"
    assert repos.instrument.get("stock", "688999") is not None
    assert repos.instrument.get("etf", "510300") is not None

    sources = {s["source_id"]: s for s in repos.ops.sources()}
    assert "fuyao:universe" in sources
    assert sources["fuyao:universe"]["stale"] is False
    assert repos.ops.get_meta("last_universe_sync")


def test_cli_sync_universe_and_initdb_prune(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))

    from finhub.api.deps import get_repos, reset_state
    from finhub.config import get_settings

    get_settings.cache_clear()
    reset_state()

    assert cli.main(["initdb"]) == 0
    init_out = json.loads(capsys.readouterr().out)
    assert init_out["ok"] is True
    assert init_out["pruned_legacy_sources"] == 0

    repos = get_repos()
    repos.ops.set_source("legacy:screener", "旧筛选器日K", kind="legacy", data_date="2026-10-01", ok=True)
    assert cli.main(["initdb"]) == 0
    init_out2 = json.loads(capsys.readouterr().out)
    assert init_out2["pruned_legacy_sources"] == 1

    monkeypatch.setattr(
        sync,
        "sync_universe",
        lambda _repos: {"ok": True, "assets": {"stock": {"fetched": 1, "upserted": 1, "added": 1}}, "total_upserted": 1, "total_added": 1},
    )
    assert cli.main(["sync", "universe"]) == 0
    sync_out = json.loads(capsys.readouterr().out)
    assert sync_out["ok"] is True
    assert sync_out["total_added"] == 1
