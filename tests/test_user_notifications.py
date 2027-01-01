"""多用户飞书通知、个人 Webhook 绑定、运维/用户隔离与历史 notify_log 迁移测试（Issue #219）。"""
from __future__ import annotations

import json
import socket
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from finhub.api import deps
from finhub.api.app import create_app
from finhub.config import get_settings
from finhub.db.connection import Database
from finhub.errors import ValidationError
from finhub.services import active_grid as ag_service
from finhub.services import auth as auth_service
from finhub.services import daily_brief as daily_brief_service
from finhub.services import notify, user_notify

ROOT_ENV_HOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/root-env-secret-9999"
ROOT_PERSONAL_HOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/root-personal-1111"
TRADER_HOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/trader-hook-abcd2345"
TRADER2_HOOK = "https://open.larksuite.com/open-apis/bot/v2/hook/trader2-hook-wxyz6789"
MUTED_HOOK = "https://open.feishu.cn/open-apis/bot/v2/hook/muted-hook-0000"


@pytest.fixture(autouse=True)
def _reset_singletons():
    auth_service.reset_rate_limiter()
    yield
    auth_service.reset_rate_limiter()
    get_settings.cache_clear()
    deps.reset_state()


def _mock_public_dns(monkeypatch: pytest.MonkeyPatch, ip: str = "1.1.1.1") -> None:
    monkeypatch.setattr(
        notify.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))],
    )


def _make_app_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    notify_webhook: str | None = None,
    juejin_webhook: str | None = None,
) -> tuple[TestClient, deps.Repos]:
    monkeypatch.setenv("FINHUB_DB", str(tmp_path / "finhub.db"))
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    monkeypatch.setenv("FINHUB_WEB_ROOT", str(tmp_path / "web"))
    monkeypatch.setenv("FINHUB_AUTH_ENABLED", "1")
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.delenv("FINHUB_ALLOW_LAN", raising=False)
    if notify_webhook is None:
        monkeypatch.delenv("FINHUB_NOTIFY_WEBHOOK", raising=False)
    else:
        monkeypatch.setenv("FINHUB_NOTIFY_WEBHOOK", notify_webhook)
    if juejin_webhook is None:
        monkeypatch.delenv("FINHUB_JUEJIN_WEBHOOK", raising=False)
    else:
        monkeypatch.setenv("FINHUB_JUEJIN_WEBHOOK", juejin_webhook)

    get_settings.cache_clear()
    deps.reset_state()
    db = deps.get_db()
    db.init()
    repos = deps.get_repos()
    app = create_app()
    client = TestClient(app)
    return client, repos


def _csrf(client: TestClient) -> str:
    r = client.get("/api/v1/csrf")
    assert r.status_code == 200
    return r.json()["data"]["token"]


def _login(client: TestClient, username: str, password: str) -> str:
    token = _csrf(client)
    r = client.post(
        "/api/v1/auth/login",
        headers={"X-CSRF-Token": token},
        json={"username": username, "password": password},
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["csrf_token"]


def _seed_etf_bar(
    repos: deps.Repos,
    code: str,
    name: str,
    close: float,
    date: str = "2026-12-10",
) -> None:
    iid = repos.instrument.upsert("etf", code, name, exchange="SH")
    repos.bar.upsert_many(
        iid,
        [
            {"date": "2026-12-09", "open": close, "high": close + 0.05, "low": close - 0.05, "close": close, "volume": 1000, "amount": 3600},
            {"date": date, "open": close, "high": close + 0.04, "low": close - 0.04, "close": close, "volume": 1200, "amount": 4300},
        ],
        adjust="qfq",
        source="test",
    )


def _seed_juejin_batch(repos: deps.Repos, batch_id: str = "batch-2026w50") -> None:
    repos.juejin.create_or_replace_batch(
        batch_id=batch_id,
        assets=["etf"],
        config={"top_k": 5},
        stage1_summary={"screened_count": 120},
        candidates=[{"code": "510300", "asset": "etf", "name": "沪深300ETF"}],
    )
    repos.juejin.claim_batch(batch_id, worker_host="win-worker-prod-01")
    repos.juejin.upsert_candidate_result(
        batch_id,
        {
            "code": "510300",
            "asset": "etf",
            "name": "沪深300ETF",
            "stage1_rank": 1,
            "stage1_return_pct": 12.5,
            "stage1_annual_pct": 18.2,
            "stage1_mdd_pct": -6.3,
            "stage1_granularity": "5m",
            "mdd_180d_pct": -5.1,
            "adx_14": 18.0,
            "best_strategy": "atr_band",
            "final_score": 88.5,
            "recommended": True,
            "reject_reasons": [],
            "ablation": [],
            "attribution": {},
            "equity_series": [],
        },
    )
    repos.juejin.complete_batch(batch_id, status="completed")
    repos.juejin.upsert_sim_snapshot(
        {
            "strategy_key": "sim-main",
            "strategy_name": "掘金宽基仿真A",
            "worker_host": "win-worker-prod-01",
            "as_of": "2026-12-10",
            "status": "running",
            "nav": 1.052,
            "cash": 20000.0,
            "market_value": 85200.0,
            "daily_pnl": 350.0,
            "total_return_pct": 5.2,
            "positions": [],
            "health": {},
        }
    )


def _audit_actions(repos: deps.Repos) -> list[dict]:
    with repos.ops.db.read() as conn:
        rows = conn.execute("SELECT actor, action, detail FROM audit_log ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]


# ------------------------------------------------------------------ 1. URL 校验与脱敏


@pytest.mark.parametrize(
    "valid_url",
    [
        "https://open.feishu.cn/open-apis/bot/v2/hook/abc12345",
        "https://open.larksuite.com/open-apis/bot/v2/hook/xyz98765",
    ],
)
def test_check_feishu_webhook_url_accepts_official_hosts(monkeypatch, valid_url):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    assert notify.check_feishu_webhook_url(valid_url) == valid_url


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "https://example.com/open-apis/bot/v2/hook/abc",
        "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=123",
        "https://open.feishu.cn.evil.com/open-apis/bot/v2/hook/abc",
        "https://open.feishu.cn/other/path",
        "https://open.feishu.cn/open-apis/bot/v2/hook/",
        "https://open.feishu.cn/open-apis/bot/v2/hook/abc/def",
        "http://open.feishu.cn/open-apis/bot/v2/hook/abc12345",
        "https://user:pass@open.feishu.cn/open-apis/bot/v2/hook/abc12345",
        "https://open.feishu.cn/open-apis/bot/v2/hook/abc 123",
        "https://open.feishu.cn/open-apis/bot/v2/hook/abc\n123",
        "https://open.feishu.cn/open-apis/bot/v2/hook/" + ("a" * 240),
    ],
)
def test_check_feishu_webhook_url_rejects_invalid_urls(monkeypatch, bad_url):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    with pytest.raises(ValidationError):
        notify.check_feishu_webhook_url(bad_url)


@pytest.mark.parametrize("private_ip", ["127.0.0.1", "169.254.169.254"])
def test_check_feishu_webhook_url_rejects_non_public_ips(monkeypatch, private_ip):
    _mock_public_dns(monkeypatch, private_ip)
    with pytest.raises(ValidationError):
        notify.check_feishu_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/abc12345")


def test_mask_webhook_url_redacts_tokens():
    assert notify.mask_webhook_url("") == ""
    assert (
        notify.mask_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/abc12345")
        == "https://open.feishu.cn/open-apis/bot/v2/hook/****2345"
    )
    assert (
        notify.mask_webhook_url("https://open.feishu.cn/open-apis/bot/v2/hook/ab12")
        == "https://open.feishu.cn/open-apis/bot/v2/hook/****"
    )
    assert (
        notify.mask_webhook_url("https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=secret")
        == "https://qyapi.weixin.qq.com/****"
    )


# ------------------------------------------------------------------ 2. 通知设置 API


def test_notify_settings_auth_and_csrf_guards(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, notify_webhook=ROOT_ENV_HOOK)
    auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    with client:
        assert client.get("/api/v1/auth/notify-settings").status_code == 401
        assert client.put("/api/v1/auth/notify-settings", json={}).status_code == 401
        assert client.post("/api/v1/auth/notify-settings/test", json={}).status_code == 401

        _login(client, "trader", "TraderPassword1!")
        assert client.put("/api/v1/auth/notify-settings", json={"notify_daily_brief": False}).status_code == 403
        assert client.post("/api/v1/auth/notify-settings/test", json={}).status_code == 403


def test_notify_settings_lifecycle_and_env_fallback_isolation(tmp_path, monkeypatch):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    client, repos = _make_app_env(tmp_path, monkeypatch, notify_webhook=ROOT_ENV_HOOK)
    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    sent_urls: list[str] = []
    monkeypatch.setattr(
        notify.requests,
        "post",
        lambda url, json=None, timeout=None, allow_redirects=None: (
            sent_urls.append(url) or SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        ),
    )

    with client:
        # Non-root user must NOT inherit FINHUB_NOTIFY_WEBHOOK
        trader_csrf = _login(client, "trader", "TraderPassword1!")
        trader_hdr = {"X-CSRF-Token": trader_csrf}

        r_init = client.get("/api/v1/auth/notify-settings")
        assert r_init.status_code == 200
        d_init = r_init.json()["data"]
        assert d_init["has_personal_webhook"] is False
        assert d_init["using_env_fallback"] is False
        assert d_init["has_effective_webhook"] is False
        assert d_init["webhook_masked"] == ""
        assert ROOT_ENV_HOOK not in json.dumps(d_init)

        r_test_unbound = client.post("/api/v1/auth/notify-settings/test", headers=trader_hdr, json={})
        assert r_test_unbound.status_code == 400
        assert sent_urls == []

        # Bind personal webhook & toggle subscriptions
        r_bind = client.put(
            "/api/v1/auth/notify-settings",
            headers=trader_hdr,
            json={
                "feishu_webhook": TRADER_HOOK,
                "notify_daily_brief": True,
                "notify_national_alert": False,
                "notify_juejin_weekly": True,
            },
        )
        assert r_bind.status_code == 200
        d_bind = r_bind.json()["data"]
        assert d_bind["has_personal_webhook"] is True
        assert d_bind["has_effective_webhook"] is True
        assert d_bind["using_env_fallback"] is False
        assert d_bind["webhook_masked"].endswith("****2345")
        assert TRADER_HOOK not in json.dumps(d_bind)
        assert d_bind["notify_national_alert"] is False
        assert d_bind["notify_daily_brief"] is True

        # Sending test uses personal webhook
        r_test_ok = client.post("/api/v1/auth/notify-settings/test", headers=trader_hdr, json={})
        assert r_test_ok.status_code == 200
        assert r_test_ok.json()["data"]["ok"] is True
        assert sent_urls == [TRADER_HOOK]

        # Clear personal webhook with empty string
        r_clear = client.put(
            "/api/v1/auth/notify-settings",
            headers=trader_hdr,
            json={"feishu_webhook": ""},
        )
        assert r_clear.status_code == 200
        d_clear = r_clear.json()["data"]
        assert d_clear["has_personal_webhook"] is False
        assert d_clear["has_effective_webhook"] is False
        assert d_clear["webhook_masked"] == ""

        # Audit log must record update action without raw URL
        audits = [a for a in _audit_actions(repos) if a["action"] == "auth.notify_settings.update"]
        assert len(audits) == 2
        audit_blob = json.dumps(audits, ensure_ascii=False)
        assert TRADER_HOOK not in audit_blob
        assert "trader-hook-abcd2345" not in audit_blob

        # Root without personal webhook sees env fallback
        client.cookies.clear()
        _login(client, "root", "RootPassword1!")
        r_root = client.get("/api/v1/auth/notify-settings")
        assert r_root.status_code == 200
        d_root = r_root.json()["data"]
        assert d_root["has_personal_webhook"] is False
        assert d_root["using_env_fallback"] is True
        assert d_root["has_effective_webhook"] is True
        assert d_root["webhook_masked"].endswith("****9999")
        assert ROOT_ENV_HOOK not in json.dumps(d_root)


# ------------------------------------------------------------------ 3. 简报与运维通知隔离


def test_brief_and_ops_notify_strict_isolation(tmp_path, monkeypatch):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    client, repos = _make_app_env(tmp_path, monkeypatch, notify_webhook=ROOT_ENV_HOOK)
    root = auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    _seed_etf_bar(repos, "510300", "沪深300ETF", 3.60, date="2026-12-10")
    _seed_etf_bar(repos, "159915", "创业板ETF", 2.10, date="2026-12-10")
    repos.ops.set_source("akshare", "AkShare行情", kind="market", ok=False, error="upstream timeout")

    ag_service.create_grid(
        repos,
        {"code": "510300", "lower_price": 3.4, "upper_price": 4.0, "step_pct": 0.025, "lot_shares": 1000, "status": "active"},
        user_id=int(root["id"]),
    )
    ag_service.create_grid(
        repos,
        {"code": "159915", "lower_price": 1.9, "upper_price": 2.4, "step_pct": 0.025, "lot_shares": 1000, "status": "active"},
        user_id=int(trader["id"]),
    )

    sent_calls: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        notify.requests,
        "post",
        lambda url, json=None, timeout=None, allow_redirects=None: (
            sent_calls.append((url, json or {})) or SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        ),
    )

    with client:
        trader_csrf = _login(client, "trader", "TraderPassword1!")
        trader_hdr = {"X-CSRF-Token": trader_csrf}

        # Unbound trader brief: no source alerts, no root grid, no env_configured, can_send_notify=False
        r_tb1 = client.get("/api/v1/my-grids/brief?date=2026-12-10")
        assert r_tb1.status_code == 200
        tb1 = r_tb1.json()["data"]
        assert tb1["brief"]["source_alerts"] == []
        assert "数据源异常" not in tb1["text"]
        assert "510300" not in tb1["text"]
        assert "159915" in tb1["text"]
        assert "env_configured" not in tb1
        assert tb1["can_send_notify"] is False

        # Unbound trader cannot send even when FINHUB_NOTIFY_WEBHOOK is set
        r_ts_fail = client.post("/api/v1/my-grids/brief/send", headers=trader_hdr, json={"date": "2026-12-10", "force": True})
        assert r_ts_fail.status_code == 400
        assert sent_calls == []

        # Trader strictly blocked from ops notify endpoints
        assert client.get("/api/v1/ops/notify/preview").status_code == 403
        assert client.post("/api/v1/ops/notify/send", headers=trader_hdr, json={}).status_code == 403

        # Bind trader personal webhook → can_send_notify becomes True and sends only own sanitized brief
        r_bind = client.put(
            "/api/v1/auth/notify-settings",
            headers=trader_hdr,
            json={"feishu_webhook": TRADER_HOOK},
        )
        assert r_bind.status_code == 200
        tb2 = client.get("/api/v1/my-grids/brief?date=2026-12-10").json()["data"]
        assert tb2["can_send_notify"] is True
        assert "env_configured" not in tb2

        r_ts_ok = client.post("/api/v1/my-grids/brief/send", headers=trader_hdr, json={"date": "2026-12-10", "force": True})
        assert r_ts_ok.status_code == 200
        assert r_ts_ok.json()["data"]["ok"] is True
        assert len(sent_calls) == 1
        url_t, payload_t = sent_calls[0]
        assert url_t == TRADER_HOOK
        content_t = payload_t["card"]["elements"][0]["content"]
        assert "159915" in content_t
        assert "510300" not in content_t
        assert "数据源异常" not in content_t

        # Root sees ops alerts and ONLY root's own grid
        client.cookies.clear()
        root_csrf = _login(client, "root", "RootPassword1!")
        root_hdr = {"X-CSRF-Token": root_csrf}

        rb = client.get("/api/v1/my-grids/brief?date=2026-12-10").json()["data"]
        assert "数据源异常" in rb["text"]
        assert "510300" in rb["text"]
        assert "159915" not in rb["text"]

        rp = client.get("/api/v1/ops/notify/daily/preview?date=2026-12-10").json()["data"]
        assert "数据源异常" in rp["text"]
        assert "510300" in rp["text"]
        assert "159915" not in rp["text"]

        # Root ops send falls back to FINHUB_NOTIFY_WEBHOOK when root has no personal hook
        sent_calls.clear()
        r_ops_env = client.post("/api/v1/ops/notify/send", headers=root_hdr, json={})
        assert r_ops_env.status_code == 200
        assert r_ops_env.json()["data"]["ok"] is True
        assert [c[0] for c in sent_calls] == [ROOT_ENV_HOOK]

        # When root binds a personal webhook, ops send prefers root's personal webhook
        sent_calls.clear()
        assert client.put(
            "/api/v1/auth/notify-settings",
            headers=root_hdr,
            json={"feishu_webhook": ROOT_PERSONAL_HOOK},
        ).status_code == 200
        r_ops_personal = client.post("/api/v1/ops/notify/send", headers=root_hdr, json={})
        assert r_ops_personal.status_code == 200
        assert r_ops_personal.json()["data"]["ok"] is True
        assert [c[0] for c in sent_calls] == [ROOT_PERSONAL_HOOK]


# ------------------------------------------------------------------ 4. 多用户分流派发


def test_dispatch_daily_brief_all_users_isolation_resilience_and_dedup(tmp_path, monkeypatch):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    monkeypatch.setenv("FINHUB_NOTIFY_WEBHOOK", ROOT_ENV_HOOK)
    _client, repos = _make_app_env(tmp_path, monkeypatch, notify_webhook=ROOT_ENV_HOOK)

    root = auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader_bound = auth_service.create_user(repos, username="trader_bound", password="TraderPassword1!", role="user")
    trader_unbound = auth_service.create_user(repos, username="trader_unbound", password="TraderPassword1!", role="user")
    trader_muted = auth_service.create_user(repos, username="trader_muted", password="TraderPassword1!", role="user")
    trader_later = auth_service.create_user(repos, username="trader_later", password="TraderPassword1!", role="user")

    user_notify.save_user_notify_settings(repos, int(trader_bound["id"]), feishu_webhook=TRADER_HOOK)
    user_notify.save_user_notify_settings(repos, int(trader_muted["id"]), feishu_webhook=MUTED_HOOK, notify_daily_brief=False)
    user_notify.save_user_notify_settings(repos, int(trader_later["id"]), feishu_webhook=TRADER2_HOOK, notify_daily_brief=False)

    _seed_etf_bar(repos, "510300", "沪深300ETF", 3.60, date="2026-12-10")
    _seed_etf_bar(repos, "159915", "创业板ETF", 2.10, date="2026-12-10")
    _seed_etf_bar(repos, "510500", "中证500ETF", 5.80, date="2026-12-10")
    repos.ops.set_source("akshare", "AkShare行情", kind="market", ok=False, error="stale")

    ag_service.create_grid(
        repos,
        {"code": "510300", "lower_price": 3.4, "upper_price": 4.0, "step_pct": 0.025, "lot_shares": 1000, "status": "active"},
        user_id=int(root["id"]),
    )
    ag_service.create_grid(
        repos,
        {"code": "159915", "lower_price": 1.9, "upper_price": 2.4, "step_pct": 0.025, "lot_shares": 1000, "status": "active"},
        user_id=int(trader_bound["id"]),
    )
    ag_service.create_grid(
        repos,
        {"code": "510500", "lower_price": 5.5, "upper_price": 6.2, "step_pct": 0.025, "lot_shares": 1000, "status": "active"},
        user_id=int(trader_unbound["id"]),
    )

    sent: list[tuple[str, str]] = []
    fail_root_once = {"flag": False}

    def _fake_post(url, json=None, timeout=None, allow_redirects=None):
        content = json["card"]["elements"][0]["content"]
        if url == ROOT_ENV_HOOK and fail_root_once["flag"]:
            raise RuntimeError("boom")
        sent.append((url, content))
        return SimpleNamespace(status_code=200, json=lambda: {"code": 0})

    monkeypatch.setattr(notify.requests, "post", _fake_post)

    # First run: root fails transiently, trader_bound STILL succeeds!
    fail_root_once["flag"] = True
    res1 = user_notify.dispatch_daily_brief_all_users(repos, target_date="2026-12-10")
    assert res1["ok"] is False
    assert res1["failed"] == 1
    assert res1["sent"] == 1
    assert [u for u, _ in sent] == [TRADER_HOOK]
    tb_content = sent[0][1]
    assert "159915" in tb_content
    assert "510300" not in tb_content
    assert "数据源异常" not in tb_content

    # Second run: root recovers & receives full brief; trader_bound is deduplicated
    fail_root_once["flag"] = False
    sent.clear()
    res2 = user_notify.dispatch_daily_brief_all_users(repos, target_date="2026-12-10")
    assert res2["ok"] is True
    assert res2["sent"] == 1
    assert [u for u, _ in sent] == [ROOT_ENV_HOOK]
    root_content = sent[0][1]
    assert "510300" in root_content
    assert "159915" not in root_content
    assert "510500" not in root_content
    assert "数据源异常" in root_content

    # Third run: newly-enabled trader_later receives brief without resending to root or trader_bound
    user_notify.save_user_notify_settings(repos, int(trader_later["id"]), notify_daily_brief=True)
    sent.clear()
    res3 = user_notify.dispatch_daily_brief_all_users(repos, target_date="2026-12-10")
    assert res3["ok"] is True
    assert res3["sent"] == 1
    assert [u for u, _ in sent] == [TRADER2_HOOK]
    by_user = {r["username"]: r for r in res3["results"]}
    assert by_user["root"]["reason"] == "already_sent"
    assert by_user["trader_bound"]["reason"] == "already_sent"
    assert by_user["trader_unbound"]["reason"] == "no_webhook"
    assert by_user["trader_muted"]["reason"] == "unsubscribed"


def test_dispatch_national_alert_all_users_toggle_and_per_user_dedup(tmp_path, monkeypatch):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    _client, repos = _make_app_env(tmp_path, monkeypatch, notify_webhook=ROOT_ENV_HOOK)

    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader_on = auth_service.create_user(repos, username="trader_on", password="TraderPassword1!", role="user")
    trader_off = auth_service.create_user(repos, username="trader_off", password="TraderPassword1!", role="user")
    auth_service.create_user(repos, username="trader_unbound", password="TraderPassword1!", role="user")

    user_notify.save_user_notify_settings(repos, int(trader_on["id"]), feishu_webhook=TRADER_HOOK, notify_national_alert=True)
    user_notify.save_user_notify_settings(repos, int(trader_off["id"]), feishu_webhook=MUTED_HOOK, notify_national_alert=False)

    monkeypatch.setattr(
        daily_brief_service.tracking,
        "main_force_payload",
        lambda *_args, **_kwargs: {
            "has_sync": True,
            "date": "2026-12-10",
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
            "clues": [{"date": "2026-12-10", "force_id": "national_team", "text": "沪深300ETF 放量护盘"}],
        },
    )

    sent_urls: list[str] = []
    monkeypatch.setattr(
        notify.requests,
        "post",
        lambda url, json=None, timeout=None, allow_redirects=None: (
            sent_urls.append(url) or SimpleNamespace(status_code=200, json=lambda: {"code": 0})
        ),
    )

    res1 = user_notify.dispatch_national_alert_all_users(repos, target_date="2026-12-10")
    assert res1["ok"] is True
    assert res1["sent"] == 2
    assert set(sent_urls) == {ROOT_ENV_HOOK, TRADER_HOOK}

    by_user = {r["username"]: r for r in res1["results"]}
    assert by_user["trader_off"]["reason"] == "unsubscribed"
    assert by_user["trader_unbound"]["reason"] == "no_webhook"

    # Second run skips both already-sent users; enabling trader_off sends only to trader_off
    user_notify.save_user_notify_settings(repos, int(trader_off["id"]), notify_national_alert=True)
    sent_urls.clear()
    res2 = user_notify.dispatch_national_alert_all_users(repos, target_date="2026-12-10")
    assert res2["ok"] is True
    assert res2["sent"] == 1
    assert sent_urls == [MUTED_HOOK]


def test_dispatch_juejin_weekly_all_users_sanitizes_non_root_edition(tmp_path, monkeypatch):
    _mock_public_dns(monkeypatch, "1.1.1.1")
    _client, repos = _make_app_env(tmp_path, monkeypatch, juejin_webhook=ROOT_ENV_HOOK)

    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader_bound = auth_service.create_user(repos, username="trader_bound", password="TraderPassword1!", role="user")
    auth_service.create_user(repos, username="trader_unbound", password="TraderPassword1!", role="user")
    trader_muted = auth_service.create_user(repos, username="trader_muted", password="TraderPassword1!", role="user")

    user_notify.save_user_notify_settings(repos, int(trader_bound["id"]), feishu_webhook=TRADER_HOOK, notify_juejin_weekly=True)
    user_notify.save_user_notify_settings(repos, int(trader_muted["id"]), feishu_webhook=MUTED_HOOK, notify_juejin_weekly=False)

    _seed_juejin_batch(repos, "batch-2026w50")

    sent: dict[str, str] = {}

    def _fake_post(url, json=None, timeout=None, allow_redirects=None):
        sent[url] = json["card"]["elements"][0]["content"]
        return SimpleNamespace(status_code=200, json=lambda: {"code": 0})

    monkeypatch.setattr(notify.requests, "post", _fake_post)

    res = user_notify.dispatch_juejin_weekly_all_users(repos, "batch-2026w50")
    assert res["ok"] is True
    assert res["sent"] == 2
    assert set(sent.keys()) == {ROOT_ENV_HOOK, TRADER_HOOK}

    # Root gets full ops edition
    assert "win-worker-prod-01" in sent[ROOT_ENV_HOOK]
    assert "本地仿真挂机" in sent[ROOT_ENV_HOOK]
    assert "510300" in sent[ROOT_ENV_HOOK]

    # Non-root gets sanitized edition (recommended stock only, no worker/sim ops details)
    assert "510300" in sent[TRADER_HOOK]
    assert "win-worker-prod-01" not in sent[TRADER_HOOK]
    assert "本地仿真挂机" not in sent[TRADER_HOOK]

    by_user = {r["username"]: r for r in res["results"]}
    assert by_user["trader_unbound"]["reason"] == "no_webhook"
    assert by_user["trader_muted"]["reason"] == "unsubscribed"


# ------------------------------------------------------------------ 5. 旧库 notify_log 迁移


def test_legacy_notify_log_migration_upgrades_unique_index(tmp_path):
    db_path = tmp_path / "legacy.db"
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE users (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                display_name  TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL,
                role          TEXT NOT NULL DEFAULT 'user',
                is_active     INTEGER NOT NULL DEFAULT 1,
                created_at    TEXT NOT NULL,
                updated_at    TEXT NOT NULL,
                last_login_at TEXT
            );
            INSERT INTO users(id, username, password_hash, role, created_at, updated_at)
            VALUES (1, 'root', 'hash1', 'root', '2026-01-01', '2026-01-01'),
                   (2, 'trader', 'hash2', 'user', '2026-01-01', '2026-01-01');
            CREATE TABLE notify_log (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                kind       TEXT NOT NULL,
                trade_date TEXT NOT NULL,
                status     TEXT NOT NULL CHECK (status IN ('sent','skipped','failed')),
                summary    TEXT,
                created_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX idx_notify_log_sent_unique
                ON notify_log(kind, trade_date) WHERE status = 'sent';
            """
        )
        conn.commit()

    db = Database(db_path)
    db.init()

    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(notify_log)").fetchall()}
        assert "user_id" in cols
        idx_sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name='idx_notify_log_sent_unique'"
        ).fetchone()[0]
        assert "COALESCE(user_id, 0)" in idx_sql

        # Both root and trader can record 'sent' for the same (kind, trade_date)
        conn.execute(
            "INSERT INTO notify_log(kind, trade_date, status, user_id, created_at) VALUES ('daily', '2026-12-31', 'sent', 1, '2026-12-31')"
        )
        conn.execute(
            "INSERT INTO notify_log(kind, trade_date, status, user_id, created_at) VALUES ('daily', '2026-12-31', 'sent', 2, '2026-12-31')"
        )
        conn.commit()

        # Duplicate for same user raises IntegrityError
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO notify_log(kind, trade_date, status, user_id, created_at) VALUES ('daily', '2026-12-31', 'sent', 1, '2026-12-31')"
            )
