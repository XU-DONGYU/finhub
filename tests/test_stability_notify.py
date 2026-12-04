"""稳定性与每周巡检推送单测。"""
from __future__ import annotations

import socket
import sys
from types import SimpleNamespace

import pytest

from finhub.errors import ValidationError
from finhub.services import notify
from finhub.sources import intraday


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

    text = notify.format_digest_markdown(digest)
    assert "510300" in text
    assert "BaoStock" in text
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

        def sources(self):
            return []

    digest = notify.build_weekly_digest(
        SimpleNamespace(screen=_EmptyScreen(), ops=_EmptyOps()), assets=("etf", "stock")
    )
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
            assert job == "screen"
            return {"job": "screen", "status": "success", "finished_at": "2026-11-26T16:45:00+08:00"}

        def sources(self):
            return []

    digest = notify.build_weekly_digest(
        SimpleNamespace(screen=_EmptyScreen(), ops=_Ops()), assets=("etf",)
    )
    assert digest["screen_has_run"] is True
    text = notify.format_digest_markdown(digest)
    assert "暂无通过筛选的标的" in text
    assert "尚未执行筛选" not in text
