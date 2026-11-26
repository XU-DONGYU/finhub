"""稳定性与每周巡检推送单测。"""
from __future__ import annotations

import socket
import sys
from types import SimpleNamespace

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
        def sources(self):
            return [
                {"source_id": "tencent", "name": "腾讯", "stale": False, "error": None, "data_date": "2026-11-26"},
                {"source_id": "baostock", "name": "BaoStock", "stale": True, "error": "timeout", "data_date": "2026-11-20"},
            ]

    fake_repos = SimpleNamespace(screen=_FakeScreen(), ops=_FakeOps())
    digest = notify.build_weekly_digest(fake_repos, assets=("etf", "stock"), top_n=5)
    assert len(digest["top_picks"]["etf"]) == 1
    assert len(digest["anomalies"]) == 1
    assert "跌破下轨" in digest["anomalies"][0]["reasons"][0]
    assert "ADX=32.0" in digest["anomalies"][0]["reasons"][1]
    assert len(digest["source_alerts"]) == 1

    text = notify.format_digest_markdown(digest)
    assert "510300" in text
    assert "BaoStock" in text

    captured = {}

    def _fake_post(url, json=None, timeout=None):
        captured["url"] = url
        captured["json"] = json
        return SimpleNamespace(status_code=200)

    monkeypatch.setattr(notify.requests, "post", _fake_post)
    res = notify.send_webhook("https://open.feishu.cn/open-apis/bot/v2/hook/abc", digest)
    assert res["ok"] is True
    assert captured["json"]["msg_type"] == "text"
