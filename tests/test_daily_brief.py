"""每日盘后决策简报、飞书交互卡片、盘前国家队快讯与幂等去重测试。"""
from __future__ import annotations

import datetime as dt
import socket
import sqlite3
from types import SimpleNamespace

from finhub.db.connection import Database
from finhub.db.repositories import (
    ActiveGridRepository,
    BarRepository,
    InstrumentRepository,
    MetricRepository,
    OpsRepository,
    Repos,
    ScreenRepository,
    TrackRepository,
)
from finhub.services import daily_brief, notify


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
        active_grid=ActiveGridRepository(db),
    )
    return db, repos


def test_daily_brief_dry_run_writes_zero_rows_even_on_empty_db(tmp_path):
    db, repos = _make_repos(tmp_path)
    res = daily_brief.dispatch_daily_brief(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
        dry_run=True,
    )
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert "宏观与国家队水温" in res["text"]
    assert "我的实盘网格体检" in res["text"]
    assert "候选池低位机会" in res["text"]

    with sqlite3.connect(db.path) as conn:
        n_logs = conn.execute("SELECT COUNT(*) FROM notify_log").fetchone()[0]
        assert n_logs == 0


def test_daily_brief_skips_non_trading_day_and_deduplicates_when_sent(tmp_path, monkeypatch):
    _db, repos = _make_repos(tmp_path)
    iid = repos.instrument.upsert("stock", "600000", "浦发银行", exchange="SH")
    repos.bar.upsert_many(
        iid,
        [
            {"date": "2026-12-01", "open": 9.8, "high": 10.0, "low": 9.7, "close": 9.9, "volume": 1000, "amount": 9900},
            {"date": "2026-12-02", "open": 9.9, "high": 10.1, "low": 9.8, "close": 10.0, "volume": 1000, "amount": 10000},
        ],
        adjust="qfq",
        source="test",
    )
    repos.active_grid.create({
        "code": "600000",
        "asset": "stock",
        "name": "浦发银行",
        "status": "active",
        "lower_price": 10.2,
        "upper_price": 11.5,
        "step_pct": 0.02,
        "lot_shares": 200,
    })

    # 默认非交易日（最后日线 2026-12-02 != 今天）跳过
    skipped = daily_brief.dispatch_daily_brief(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
        dry_run=False,
        force=False,
    )
    assert skipped["skipped"] is True
    assert skipped["reason"] == "non_trading_day"

    # 指定 target_date 发送飞书交互卡片
    sent_payloads = []

    def _fake_post(url, json=None, timeout=None, allow_redirects=None):
        sent_payloads.append((url, json, allow_redirects))
        return SimpleNamespace(status_code=200, json=lambda: {"code": 0, "msg": "success"})

    monkeypatch.setattr(notify.requests, "post", _fake_post)
    monkeypatch.setattr(
        notify.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))],
    )

    sent = daily_brief.dispatch_daily_brief(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
        dry_run=False,
        target_date="2026-12-02",
        hub_url="http://139.224.231.53/hub/",
    )
    assert sent["ok"] is True
    assert sent["channel"] == "feishu_card"
    assert sent["template"] == "red"  # 浦发银行 10.0 < 下沿 10.2
    assert len(sent_payloads) == 1
    card = sent_payloads[0][1]
    assert card["msg_type"] == "interactive"
    assert card["card"]["header"]["template"] == "red"
    assert "600000 浦发银行" in card["card"]["elements"][0]["content"]

    # 同一天再次不带 force 发送会被幂等去重拦截
    dup = daily_brief.dispatch_daily_brief(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
        dry_run=False,
        target_date="2026-12-02",
    )
    assert dup["skipped"] is True
    assert dup["reason"] == "already_sent"
    assert len(sent_payloads) == 1


def test_national_team_alert_triggers_only_on_anomaly(tmp_path, monkeypatch):
    _db, repos = _make_repos(tmp_path)

    # 无异动（平稳观望）静默跳过
    monkeypatch.setattr(
        daily_brief.tracking,
        "main_force_payload",
        lambda *_args, **_kwargs: {
            "has_sync": True,
            "date": "2026-12-04",
            "forces": [
                {
                    "id": "national_team",
                    "status_tag": "平稳观望",
                    "net_amount": 5e7,
                    "prev_5d_amount": 1e8,
                    "has_counter": False,
                    "has_signal": False,
                }
            ],
            "clues": [],
        },
    )
    res_quiet = daily_brief.dispatch_national_alert(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
    )
    assert res_quiet["skipped"] is True
    assert res_quiet["reason"] == "no_anomaly"

    # 触发逆势护盘时发送飞书卡片
    monkeypatch.setattr(
        daily_brief.tracking,
        "main_force_payload",
        lambda *_args, **_kwargs: {
            "has_sync": True,
            "date": "2026-12-04",
            "forces": [
                {
                    "id": "national_team",
                    "status_tag": "逆势护盘",
                    "net_amount": 32e8,
                    "prev_5d_amount": 58e8,
                    "has_counter": True,
                    "has_signal": True,
                }
            ],
            "clues": [
                {
                    "date": "2026-12-04",
                    "force_id": "national_team",
                    "text": "沪深300ETF 逆势放量净申购 32.00 亿元",
                }
            ],
        },
    )
    captured = []
    monkeypatch.setattr(
        notify.requests,
        "post",
        lambda url, json=None, timeout=None, allow_redirects=None: (
            captured.append(json) or SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        ),
    )
    monkeypatch.setattr(
        notify.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))],
    )

    res_alert = daily_brief.dispatch_national_alert(
        repos,
        webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/test-key",
    )
    assert res_alert["ok"] is True
    assert len(captured) == 1
    assert captured[0]["msg_type"] == "interactive"
    assert "逆势护盘" in captured[0]["card"]["elements"][0]["content"]


def test_webhook_host_check_does_not_match_path_substring(monkeypatch):
    sent = []
    monkeypatch.setattr(
        notify.requests,
        "post",
        lambda url, json=None, timeout=None, allow_redirects=None: (
            sent.append(json) or SimpleNamespace(status_code=200)
        ),
    )
    monkeypatch.setattr(
        notify.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 443))],
    )
    res = notify.send_markdown_webhook(
        "https://evil.example/feishu.cn/larksuite.com/hook",
        title="test",
        text="body",
    )
    assert res["ok"] is True
    assert res["channel"] == "webhook_text"
    assert sent[0].get("msg_type") != "interactive"
