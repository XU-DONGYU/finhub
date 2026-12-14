"""稳定性与每周巡检推送单测。"""
from __future__ import annotations

import socket
import sys
from types import SimpleNamespace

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
from finhub.errors import ValidationError
from finhub.services import notify, ops, screening
from finhub.sources import intraday


class _FakeDB:
    """最小 Database 替身：只满足 ops.health 的 SELECT 1 与容量查询。"""

    class _Ctx:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, *_args, **_kwargs):
            return None

    def read(self):
        return self._Ctx()

    def size_mb(self):
        return 1.0


def _health_last_screen_run(repos):
    return ops.health(repos, _FakeDB())["last_screen_run"]


def _assert_digest_matches_health(repos, expected: bool):
    digest = notify.build_weekly_digest(repos, assets=("etf", "stock"))
    health_last_screen_run = _health_last_screen_run(repos)
    assert digest["screen_has_run"] is expected
    # 周报与 /health 必须同源：一方为 false 时另一方必须是 None，反之亦然。
    assert digest["screen_has_run"] is (health_last_screen_run is not None)
    return digest, health_last_screen_run


def test_baostock_session_restores_global_socket_timeout(monkeypatch):
    orig_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(12.5)
    try:
        fake_bs = SimpleNamespace(
            login=lambda: SimpleNamespace(error_code="0", error_msg=""),
            logout=lambda: None,
        )
        monkeypatch.setitem(sys.modules, "baostock", fake_bs)
        with intraday._BaoStockSession():
            assert socket.getdefaulttimeout() == intraday.BAOSTOCK_SOCKET_TIMEOUT
        assert socket.getdefaulttimeout() == 12.5

        # 登录失败时也必须恢复原超时
        bad_bs = SimpleNamespace(
            login=lambda: SimpleNamespace(error_code="1", error_msg="fail"),
            logout=lambda: None,
        )
        monkeypatch.setitem(sys.modules, "baostock", bad_bs)
        try:
            with intraday._BaoStockSession():
                pass
        except RuntimeError:
            pass
        assert socket.getdefaulttimeout() == 12.5
    finally:
        socket.setdefaulttimeout(orig_timeout)


def test_weekly_digest_and_webhook_payloads(monkeypatch):
    class _FakeScreen:
        def latest_run(self):
            return {"id": 1, "status": "success", "finished_at": "2026-11-26T16:45:00+08:00"}

        def list_items(self, asset, **_kw):
            if asset == "etf":
                return 1, [
                    {
                        "code": "510300",
                        "name": "沪深300ETF",
                        "score": 84.5,
                        "grade": "A",
                        "close": 3.40,
                        "adx": 32.0,
                        "plan": {"lower": 3.50, "upper": 4.10, "step_pct": 0.012, "lot_affordable": True},
                    }
                ]
            return 0, []

    class _FakeOps:
        def last_success(self, job):
            return None

        def sources(self):
            return [
                {"source_id": "tencent", "name": "腾讯", "stale": False, "error": None, "data_date": "2026-11-26"},
                {"source_id": "baostock", "name": "BaoStock", "stale": True, "error": "timeout", "data_date": "2026-11-20"},
            ]

    fake_repos = SimpleNamespace(screen=_FakeScreen(), ops=_FakeOps())
    digest = notify.build_weekly_digest(fake_repos, assets=("etf", "stock"), top_n=5)
    assert digest["screen_has_run"] is True
    assert len(digest["top_picks"]["etf"]) == 1
    assert len(digest["anomalies"]) == 1
    assert "跌破下轨" in digest["anomalies"][0]["reasons"][0]
    assert "ADX=32.0" in digest["anomalies"][0]["reasons"][1]
    assert len(digest["source_alerts"]) == 1
    assert digest["sources_initialized"] is True

    text = notify.format_digest_markdown(digest)
    assert "510300" in text
    assert "BaoStock" in text
    # 有记录且存在 stale/error：仍走异常告警分支，不能写「全部正常/尚未同步」。
    assert "■ 数据源异常告警（1）" in text
    assert "■ 数据源状态：全部正常" not in text
    assert "尚未同步" not in text
    # 已有筛选运行、股票通过数为 0：仍写“暂无通过筛选的标的”。
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text

    captured = {}

    def _fake_post(url, json=None, timeout=None, allow_redirects=None):
        captured["url"] = url
        captured["json"] = json
        captured["allow_redirects"] = allow_redirects
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(notify.requests, "post", _fake_post)
    monkeypatch.setattr(notify.socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443)),
    ])
    res = notify.send_webhook("https://open.feishu.cn/open-apis/bot/v2/hook/abc", digest)
    assert res["ok"] is True
    assert captured["json"]["msg_type"] == "text"
    assert captured["allow_redirects"] is False


def test_webhook_rejects_unsafe_targets(monkeypatch):
    digest = {"generated_at": "2026-12-03T00:00:00", "top_picks": {}, "anomalies": [], "source_alerts": []}

    def _refuse_post(*_args, **_kwargs):
        raise AssertionError("unsafe webhook must not be posted")

    monkeypatch.setattr(notify.requests, "post", _refuse_post)
    for url in (
        "http://open.feishu.cn/open-apis/bot/v2/hook/abc",
        "https://127.0.0.1/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://10.1.2.3/hook",
        "https://localhost/hook",
    ):
        with pytest.raises(ValidationError):
            notify.send_webhook(url, digest)

    monkeypatch.setattr(notify.socket, "getaddrinfo", lambda *args, **kwargs: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.0.8", 443)),
    ])
    with pytest.raises(ValidationError):
        notify.send_webhook("https://hooks.example/hook", digest)


def test_weekly_digest_empty_db_marks_screen_not_run():
    """空库没有任何 screen_run 时，周报不能写成“暂无通过筛选的标的”。"""

    class _EmptyScreen:
        def latest_run(self):
            return None

        def list_items(self, _asset, **_kw):
            return 0, []

    class _EmptyOps:
        def last_success(self, _job):
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_EmptyScreen(), ops=_EmptyOps())
    digest, health_last_screen_run = _assert_digest_matches_health(repos, False)
    assert health_last_screen_run is None
    assert digest["screen_has_run"] is False

    text = notify.format_digest_markdown(digest)
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_weekly_digest_successful_job_marks_screen_has_run():
    """有成功 screen 任务但 latest_run 为空时，仍视为已执行过筛选。"""

    class _EmptyScreen:
        def latest_run(self):
            return None

        def list_items(self, _asset, **_kw):
            return 0, []

    class _Ops:
        def last_success(self, job):
            if job != "screen":
                return None
            return {"job": "screen", "status": "success", "finished_at": "2026-11-26T16:45:00+08:00"}

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_EmptyScreen(), ops=_Ops())
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == "2026-11-26T16:45:00+08:00"

    text = notify.format_digest_markdown(digest)
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text


def test_weekly_digest_running_run_matches_health():
    """最新 screen_run 仍在运行（只有 started_at）时，周报与 /health 都视为已执行。"""
    started = "2026-11-27T09:00:00+08:00"

    class _Screen:
        def latest_run(self):
            return {"id": 2, "status": "running", "started_at": started, "finished_at": None}

        def list_items(self, _asset, **_kw):
            return 0, []

    class _Ops:
        def last_success(self, _job):
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_Screen(), ops=_Ops())
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == started

    text = notify.format_digest_markdown(digest)
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text


def test_weekly_digest_failed_run_matches_health():
    """失败但已结束的 screen_run 仍算“已执行过筛选”，与 /health 保持一致。"""
    finished = "2026-11-27T09:30:00+08:00"

    class _Screen:
        def latest_run(self):
            return {
                "id": 3,
                "status": "failed",
                "started_at": "2026-11-27T09:00:00+08:00",
                "finished_at": finished,
            }

        def list_items(self, _asset, **_kw):
            return 0, []

    class _Ops:
        def last_success(self, _job):
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_Screen(), ops=_Ops())
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == finished


def test_weekly_digest_dirty_success_job_matches_health():
    """成功任务缺 finished_at 的脏数据按未执行处理，且不回退到 screen_run。"""
    started = "2026-11-27T09:00:00+08:00"
    finished = "2026-11-27T09:30:00+08:00"

    class _Screen:
        def latest_run(self):
            return {"id": 4, "status": "success", "started_at": started, "finished_at": finished}

        def list_items(self, _asset, **_kw):
            return 0, []

    class _Ops:
        def last_success(self, job):
            if job == "screen":
                return {"job": "screen", "status": "success", "finished_at": None}
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_Screen(), ops=_Ops())
    digest, health_last_screen_run = _assert_digest_matches_health(repos, False)
    assert health_last_screen_run is None

    text = notify.format_digest_markdown(digest)
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_format_digest_without_screen_has_run_defaults_to_run():
    """旧缓存摘要没有 screen_has_run 时按“已运行”渲染，保持向后兼容。"""
    digest = {
        "generated_at": "2026-12-03T00:00:00",
        "top_picks": {"etf": []},
        "anomalies": [],
        "source_alerts": [],
    }
    text = notify.format_digest_markdown(digest)
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text

    digest["screen_has_run"] = False
    text = notify.format_digest_markdown(digest)
    assert "尚未执行筛选" in text
    assert "暂无通过筛选的标的" not in text


def test_weekly_digest_mixed_assets_render_each_section_independently():
    """空库时 ETF 有通过标的、股票无通过标的：两段各自渲染，互不覆盖。"""

    class _Screen:
        def latest_run(self):
            return None

        def list_items(self, asset, **_kw):
            if asset == "etf":
                return 1, [
                    {
                        "code": "510300",
                        "name": "沪深300ETF",
                        "score": 84.5,
                        "grade": "A",
                        "close": 3.40,
                        "adx": 20.0,
                        "plan": {"lower": 3.50, "upper": 4.10, "step_pct": 0.012},
                    }
                ]
            return 0, []

    class _Ops:
        def last_success(self, _job):
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_Screen(), ops=_Ops())
    digest, _health = _assert_digest_matches_health(repos, False)
    text = notify.format_digest_markdown(digest)

    etf_part, stock_part = text.split("■ A股股票")
    stock_top = stock_part.split("■ 破网")[0]
    assert "510300" in etf_part
    assert "尚未执行筛选" not in etf_part
    assert "尚未执行筛选" in stock_top
    assert "510300" not in stock_top


def _real_repos(tmp_path) -> tuple[Database, Repos]:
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


def test_screen_has_run_matches_health_on_real_repos(tmp_path):
    """真实 SQLite 上覆盖空库、运行中、失败、成功任务四种状态。"""
    db, repos = _real_repos(tmp_path)

    digest, health_last_screen_run = _assert_digest_matches_health(repos, False)
    assert health_last_screen_run is None
    text = notify.format_digest_markdown(digest)
    assert "尚未执行筛选" in text

    run_id = repos.screen.start_run("test")
    latest = repos.screen.latest_run()
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == latest["started_at"]
    assert digest["screen_has_run"] is True

    repos.screen.finish_run(run_id, "failed", message="boom")
    latest = repos.screen.latest_run()
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == latest["finished_at"]

    job_id = repos.ops.create_job("screen", "test")
    repos.ops.finish_job(job_id, "success")
    digest, health_last_screen_run = _assert_digest_matches_health(repos, True)
    assert health_last_screen_run == repos.ops.last_success("screen")["finished_at"]


def test_shared_screen_run_helper_is_used_by_both_services():
    """口径收敛到单一实现：notify 与 ops 都直接委托 screening 的共享函数。"""
    started = "2026-11-27T09:00:00+08:00"

    class _Screen:
        def latest_run(self):
            return {"id": 5, "status": "running", "started_at": started, "finished_at": None}

        def list_items(self, _asset, **_kw):
            return 0, []

    class _Ops:
        def last_success(self, _job):
            return None

        def get_meta(self, _key):
            return None

        def sources(self):
            return []

    repos = SimpleNamespace(screen=_Screen(), ops=_Ops())
    assert screening.last_screen_run_at(repos) == started
    assert screening.screen_has_run(repos) is True
    assert _health_last_screen_run(repos) == screening.last_screen_run_at(repos)
    digest = notify.build_weekly_digest(repos, assets=("etf",))
    assert digest["screen_has_run"] is screening.screen_has_run(repos)


def test_last_screen_run_prefers_newer_cli_screen_run_over_older_job_run(tmp_path):
    """网页手动任务早于 CLI 定时筛选时，/health 与周报应取更新的 CLI screen_run 时间。"""
    _db, repos = _real_repos(tmp_path)
    old_job_id = repos.ops.create_job("screen", "web")
    repos.ops.finish_job(old_job_id, "success")
    with repos.ops.db.write() as conn:
        conn.execute(
            "UPDATE job_run SET started_at=?, finished_at=? WHERE id=?",
            ("2026-11-28T22:08:19+08:00", "2026-11-28T22:13:11+08:00", old_job_id),
        )

    cli_run_id = repos.screen.start_run("cli")
    repos.screen.finish_run(cli_run_id, "success", data_as_of="2026-12-11")
    with repos.screen.db.write() as conn:
        conn.execute(
            "UPDATE screen_run SET started_at=?, finished_at=? WHERE id=?",
            ("2026-12-11T16:57:31+08:00", "2026-12-11T16:59:16+08:00", cli_run_id),
        )

    assert screening.last_screen_run_at(repos) == "2026-12-11T16:59:16+08:00"
    assert _health_last_screen_run(repos) == "2026-12-11T16:59:16+08:00"
    digest, health_ts = _assert_digest_matches_health(repos, True)
    assert health_ts == "2026-12-11T16:59:16+08:00"
    assert digest["screen_has_run"] is True
