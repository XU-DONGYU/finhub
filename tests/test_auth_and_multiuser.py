"""内置多用户认证、RBAC、会话安全、实盘网格隔离、历史迁移与 CLI 回归测试（Issue #217）。"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from finhub import cli
from finhub.api import deps
from finhub.api.app import SECURITY_HEADERS, create_app
from finhub.config import get_settings
from finhub.db.connection import Database
from finhub.errors import ValidationError
from finhub.services import active_grid as ag_service
from finhub.services import auth as auth_service
from finhub.services import daily_brief as daily_brief_service


@pytest.fixture(autouse=True)
def _reset_auth_rate_limiter():
    auth_service.reset_rate_limiter()
    yield
    auth_service.reset_rate_limiter()
    get_settings.cache_clear()
    deps.reset_state()


def _make_app_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    auth_enabled: str = "1",
    app_env: str = "development",
    cookie_secure: str = "auto",
    worker_token: str | None = None,
    notify_webhook: str | None = None,
) -> tuple[TestClient, deps.Repos]:
    monkeypatch.setenv("FINHUB_DB", str(tmp_path / "finhub.db"))
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    monkeypatch.setenv("FINHUB_WEB_ROOT", str(tmp_path / "web"))
    monkeypatch.setenv("FINHUB_AUTH_ENABLED", auth_enabled)
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("FINHUB_COOKIE_SECURE", cookie_secure)
    monkeypatch.delenv("FINHUB_ALLOW_LAN", raising=False)
    if worker_token is None:
        monkeypatch.delenv("FINHUB_JUEJIN_WORKER_TOKEN", raising=False)
    else:
        monkeypatch.setenv("FINHUB_JUEJIN_WORKER_TOKEN", worker_token)
    if notify_webhook is None:
        monkeypatch.delenv("FINHUB_NOTIFY_WEBHOOK", raising=False)
    else:
        monkeypatch.setenv("FINHUB_NOTIFY_WEBHOOK", notify_webhook)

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


def _login(
    client: TestClient,
    username: str,
    password: str,
    *,
    csrf_token: str | None = None,
    headers: dict[str, str] | None = None,
):
    token = csrf_token or _csrf(client)
    hdrs = {"X-CSRF-Token": token}
    if headers:
        hdrs.update(headers)
    return client.post(
        "/api/v1/auth/login",
        headers=hdrs,
        json={"username": username, "password": password},
    )


def _seed_stock_bar(repos: deps.Repos, code: str = "510300", name: str = "沪深300ETF", close: float = 3.60) -> None:
    iid = repos.instrument.upsert("etf", code, name, exchange="SH")
    repos.bar.upsert_many(
        iid,
        [
            {"date": "2026-12-04", "open": close, "high": close + 0.05, "low": close - 0.05, "close": close, "volume": 1000, "amount": 3600},
            {"date": "2026-12-05", "open": close, "high": close + 0.04, "low": close - 0.04, "close": close, "volume": 1200, "amount": 4300},
        ],
        adjust="qfq",
        source="test",
    )


def test_unauthenticated_protected_apis_return_401_with_security_headers(tmp_path, monkeypatch):
    client, _repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    with client:
        for path in (
            "/api/v1/screener/assets",
            "/api/v1/my-grids",
            "/api/v1/ops/status",
            "/api/v1/auth/users",
        ):
            r = client.get(path)
            assert r.status_code == 401, path
            body = r.json()
            assert body["ok"] is False
            assert body["error"]["code"] == "UNAUTHORIZED"
            assert r.headers.get("Cache-Control") == "no-store"
            for hdr, expected in SECURITY_HEADERS.items():
                assert r.headers.get(hdr) == expected, f"{path} missing header {hdr}"


def test_public_endpoints_accessible_without_session(tmp_path, monkeypatch):
    client, _repos = _make_app_env(
        tmp_path,
        monkeypatch,
        auth_enabled="1",
        worker_token="unit-test-worker-token",
    )
    with client:
        r_health = client.get("/api/v1/health")
        assert r_health.status_code == 200
        assert r_health.json()["ok"] is True

        r_csrf = client.get("/api/v1/csrf")
        assert r_csrf.status_code == 200
        assert r_csrf.json()["data"]["token"]

        r_me = client.get("/api/v1/auth/me")
        assert r_me.status_code == 200
        me = r_me.json()["data"]
        assert me["authenticated"] is False
        assert me["auth_enabled"] is True
        assert me["has_users"] is False
        assert me["user"] is None

        # Worker 接口不被 Session 拦截，仍由 Bearer Token 独立鉴权
        r_worker_no_bearer = client.get("/api/v1/juejin/worker/next-batch")
        assert r_worker_no_bearer.status_code == 401
        r_worker_ok = client.get(
            "/api/v1/juejin/worker/next-batch",
            headers={"Authorization": "Bearer unit-test-worker-token"},
        )
        assert r_worker_ok.status_code == 200
        assert r_worker_ok.json()["ok"] is True


def test_auth_auto_mode_dev_fallback_user_flip_and_prod_fail_closed(tmp_path, monkeypatch):
    # development + auto + empty users -> 允许匿名（local-dev）
    client, repos = _make_app_env(tmp_path / "dev", monkeypatch, auth_enabled="auto", app_env="development")
    with client:
        r = client.get("/api/v1/screener/assets")
        assert r.status_code == 200
        me = client.get("/api/v1/auth/me").json()["data"]
        assert me["authenticated"] is True
        assert me["auth_enabled"] is False
        assert me["user"]["username"] == "local-dev"

        # 创建首个用户后自动切换为需要登录
        auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
        r_after = client.get("/api/v1/screener/assets")
        assert r_after.status_code == 401
        assert r_after.json()["error"]["code"] == "UNAUTHORIZED"

    # production + auto + empty users -> fail-closed (401)
    prod_client, _prod_repos = _make_app_env(
        tmp_path / "prod",
        monkeypatch,
        auth_enabled="auto",
        app_env="production",
    )
    with prod_client:
        r_prod = prod_client.get("/api/v1/screener/assets")
        assert r_prod.status_code == 401
        assert r_prod.json()["error"]["code"] == "UNAUTHORIZED"
        prod_me = prod_client.get("/api/v1/auth/me").json()["data"]
        assert prod_me["auth_enabled"] is True
        assert prod_me["authenticated"] is False


def test_auth_write_endpoints_enforce_csrf(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    with client:
        assert client.post("/api/v1/auth/login", json={"username": "root", "password": "RootPassword1!"}).status_code == 403
        assert client.post("/api/v1/auth/logout", json={}).status_code == 403

        r_login = _login(client, "root", "RootPassword1!")
        assert r_login.status_code == 200

        assert client.post(
            "/api/v1/auth/change-password",
            json={"current_password": "RootPassword1!", "new_password": "NewPassword2!"},
        ).status_code == 403
        assert client.post(
            "/api/v1/auth/users",
            json={"username": "bob", "password": "BobPassword1!", "role": "user"},
        ).status_code == 403


def test_login_cookie_attributes_me_and_logout_revocation(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1", cookie_secure="auto")
    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root", display_name="管理员")
    auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user", display_name="交易员")

    with client:
        # Plain HTTP under cookie_secure=auto -> Secure omitted
        r_plain = _login(client, "root", "RootPassword1!")
        assert r_plain.status_code == 200
        set_cookie_plain = r_plain.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie_plain
        assert "SameSite=lax" in set_cookie_plain or "SameSite=Lax" in set_cookie_plain
        assert "; Secure" not in set_cookie_plain
        login_data = r_plain.json()["data"]
        assert login_data["csrf_token"]
        assert login_data["user"]["username"] == "root"
        assert "password_hash" not in login_data["user"]

        old_cookie = r_plain.cookies.get("finhub_session")
        assert old_cookie

        r_me = client.get("/api/v1/auth/me")
        assert r_me.status_code == 200
        me_user = r_me.json()["data"]["user"]
        assert me_user["username"] == "root"
        assert "password_hash" not in me_user

        # Logout invalidates session in DB; replaying old cookie fails with 401
        r_out = client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": login_data["csrf_token"]}, json={})
        assert r_out.status_code == 200
        assert r_out.json()["data"]["logged_out"] is True

        replay = client.get("/api/v1/screener/assets", cookies={"finhub_session": old_cookie})
        assert replay.status_code == 401

        # HTTPS via X-Forwarded-Proto -> Secure flag included
        r_tls = _login(
            client,
            "trader",
            "TraderPassword1!",
            headers={"X-Forwarded-Proto": "https"},
        )
        assert r_tls.status_code == 200
        set_cookie_tls = r_tls.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie_tls
        assert "SameSite=lax" in set_cookie_tls or "SameSite=Lax" in set_cookie_tls
        assert "Secure" in set_cookie_tls
        assert r_tls.json()["data"]["user"]["role"] == "user"


def test_expired_session_rejected_and_deleted(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    user = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")
    raw_token = "expired-test-token-123456"
    token_hash = auth_service.hash_session_token(raw_token)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    repos.user.create_session(token_hash, int(user["id"]), expires_at=past, user_agent="pytest", ip="127.0.0.1")

    with client:
        r = client.get("/api/v1/screener/assets", cookies={"finhub_session": raw_token})
        assert r.status_code == 401
        assert repos.user.get_session_with_user(token_hash) is None


def test_password_hashing_scrypt_and_legacy_length():
    h1 = auth_service.hash_password("StrongPass123!")
    h2 = auth_service.hash_password("StrongPass123!")
    assert h1.startswith("scrypt$")
    assert h2.startswith("scrypt$")
    assert h1 != h2  # 随机盐
    assert auth_service.verify_password("StrongPass123!", h1) is True
    assert auth_service.verify_password("WrongPass!", h1) is False
    assert auth_service.verify_password("StrongPass123!", "not-a-valid-hash") is False

    with pytest.raises(ValidationError):
        auth_service.validate_password("short", allow_legacy_length=False)
    assert auth_service.validate_password("short", allow_legacy_length=True) == "short"


def test_login_rate_limit_and_uniform_error_message(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    auth_service.create_user(repos, username="alice", password="AlicePassword1!", role="user")
    with client:
        csrf_token = _csrf(client)
        # 不存在的用户与错误密码返回完全一致文案，避免枚举
        r_unknown = _login(client, "nosuchuser", "WrongPass1!", csrf_token=csrf_token)
        assert r_unknown.status_code == 401
        assert r_unknown.json()["error"]["message"] == "用户名或密码错误"

        for _ in range(10):
            r_fail = _login(client, "alice", "WrongPass1!", csrf_token=csrf_token)
            assert r_fail.status_code == 401
            assert r_fail.json()["error"]["message"] == "用户名或密码错误"

        r_blocked = _login(client, "alice", "AlicePassword1!", csrf_token=csrf_token)
        assert r_blocked.status_code == 429
        assert r_blocked.json()["error"]["code"] == "RATE_LIMITED"


def test_rbac_user_vs_root_permissions(tmp_path, monkeypatch):
    client, repos = _make_app_env(
        tmp_path,
        monkeypatch,
        auth_enabled="1",
        notify_webhook="https://open.feishu.cn/open-apis/bot/v2/hook/secret-hook",
    )
    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    with client:
        # 普通用户登录
        r_login = _login(client, "trader", "TraderPassword1!")
        assert r_login.status_code == 200
        trader_csrf = r_login.json()["data"]["csrf_token"]
        trader_headers = {"X-CSRF-Token": trader_csrf}

        for allowed in (
            "/api/v1/screener/assets",
            "/api/v1/overview",
            "/api/v1/my-grids",
            "/api/v1/backtest5m/options",
            "/api/v1/juejin/batches",
        ):
            r = client.get(allowed)
            assert r.status_code == 200, f"trader should access {allowed}"

        r_brief = client.get("/api/v1/my-grids/brief")
        assert r_brief.status_code == 200
        brief_data = r_brief.json()["data"]
        assert brief_data["can_send_notify"] is False
        assert "env_configured" not in brief_data
        assert "feishu_card" not in brief_data
        assert "secret-hook" not in json.dumps(brief_data, ensure_ascii=False)

        for forbidden_get in (
            "/api/v1/ops/status",
            "/api/v1/ops/notify/daily/preview",
            "/api/v1/auth/users",
        ):
            r = client.get(forbidden_get)
            assert r.status_code == 403, f"trader should get 403 on {forbidden_get}"
            assert r.json()["error"]["code"] == "FORBIDDEN"

        assert client.post("/api/v1/ops/backup", headers=trader_headers, json={}).status_code == 403
        assert client.post(
            "/api/v1/auth/users",
            headers=trader_headers,
            json={"username": "evil", "password": "EvilPassword1!", "role": "root"},
        ).status_code == 403
        assert client.patch(
            f"/api/v1/auth/users/{trader['id']}",
            headers=trader_headers,
            json={"role": "root"},
        ).status_code == 403
        assert client.post(
            f"/api/v1/auth/users/{trader['id']}/reset-password",
            headers=trader_headers,
            json={"new_password": "NewPassword1!"},
        ).status_code == 403

        # 切换到 root
        client.cookies.clear()
        r_root = _login(client, "root", "RootPassword1!")
        assert r_root.status_code == 200
        assert client.get("/api/v1/ops/status").status_code == 200
        r_users = client.get("/api/v1/auth/users")
        assert r_users.status_code == 200
        assert all("password_hash" not in u for u in r_users.json()["data"]["users"])


def test_active_grid_strict_user_isolation(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    _seed_stock_bar(repos, "510300", "沪深300ETF", 3.60)
    _seed_stock_bar(repos, "510500", "中证500ETF", 5.80)
    auth_service.create_user(repos, username="alice", password="AlicePassword1!", role="user")
    auth_service.create_user(repos, username="bob", password="BobPassword1!", role="user")

    with client:
        # Alice 创建网格
        r_a = _login(client, "alice", "AlicePassword1!")
        alice_token = r_a.json()["data"]["csrf_token"]
        r_create = client.post(
            "/api/v1/my-grids",
            headers={"X-CSRF-Token": alice_token},
            json={
                "code": "510300",
                "lower_price": 3.40,
                "upper_price": 4.00,
                "step_pct": 0.025,
                "lot_shares": 1000,
                "status": "active",
            },
        )
        assert r_create.status_code == 200
        alice_grid_id = r_create.json()["data"]["item"]["id"]

        # Bob 登录：列表与简报不可见 Alice 的网格，改删返回 404
        client.cookies.clear()
        r_b = _login(client, "bob", "BobPassword1!")
        bob_token = r_b.json()["data"]["csrf_token"]

        bob_list = client.get("/api/v1/my-grids").json()["data"]["items"]
        assert bob_list == []

        bob_brief = client.get("/api/v1/my-grids/brief").json()["data"]["text"]
        assert "510300" not in bob_brief

        r_patch = client.patch(
            f"/api/v1/my-grids/{alice_grid_id}",
            headers={"X-CSRF-Token": bob_token},
            json={"note": "tampered"},
        )
        assert r_patch.status_code == 404
        assert r_patch.json()["error"]["code"] == "NOT_FOUND"

        r_del = client.delete(
            f"/api/v1/my-grids/{alice_grid_id}",
            headers={"X-CSRF-Token": bob_token},
        )
        assert r_del.status_code == 404
        assert r_del.json()["error"]["code"] == "NOT_FOUND"

        # 校验 Alice 网格未被改动
        still_there = repos.active_grid.get(alice_grid_id)
        assert still_there is not None
        assert still_there["note"] == ""


def test_legacy_db_migration_claims_orphan_grids_for_root(tmp_path, monkeypatch):
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """CREATE TABLE active_grid (
               id INTEGER PRIMARY KEY AUTOINCREMENT,
               code TEXT NOT NULL,
               asset TEXT NOT NULL DEFAULT 'etf',
               name TEXT NOT NULL DEFAULT '',
               status TEXT NOT NULL DEFAULT 'active',
               lower_price REAL NOT NULL,
               upper_price REAL NOT NULL,
               step_pct REAL NOT NULL,
               base_price REAL,
               lot_shares INTEGER NOT NULL DEFAULT 1000,
               avg_cost REAL,
               note TEXT NOT NULL DEFAULT '',
               created_at TEXT NOT NULL,
               updated_at TEXT NOT NULL
           )"""
    )
    conn.execute(
        """INSERT INTO active_grid(
               code, asset, name, status, lower_price, upper_price, step_pct,
               lot_shares, note, created_at, updated_at
           ) VALUES('510300', 'etf', '历史遗留网格', 'active', 3.4, 4.1, 0.025,
                    1000, 'legacy', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')"""
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("FINHUB_DB", str(db_path))
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    deps.reset_state()

    db = Database(db_path)
    db.init()
    with db.read() as rconn:
        cols = {row[1] for row in rconn.execute("PRAGMA table_info(active_grid)").fetchall()}
        assert "user_id" in cols
        indexes = {row[1] for row in rconn.execute("PRAGMA index_list(active_grid)").fetchall()}
        assert "idx_active_grid_user_status" in indexes
        row = rconn.execute("SELECT id, code, user_id FROM active_grid WHERE code='510300'").fetchone()
        assert row is not None
        assert row["user_id"] is None

    repos = deps.get_repos()
    root = auth_service.upsert_user(repos, username="root", password="RootPassword1!", role="root")
    trader = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    root_grids = ag_service.list_grids_with_health(repos, user_id=int(root["id"]))["items"]
    trader_grids = ag_service.list_grids_with_health(repos, user_id=int(trader["id"]))["items"]
    assert [g["code"] for g in root_grids] == ["510300"]
    assert root_grids[0]["user_id"] == root["id"]
    assert trader_grids == []


def test_daily_brief_defaults_to_primary_root_grids(tmp_path, monkeypatch):
    _client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    _seed_stock_bar(repos, "510300", "沪深300ETF", 3.60)
    _seed_stock_bar(repos, "159915", "创业板ETF", 2.10)
    root = auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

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

    brief = daily_brief_service.build_daily_brief(repos, user_id=None)
    text = daily_brief_service.format_daily_brief_markdown(brief)
    assert "510300" in text
    assert "159915" not in text


def test_user_management_safeguards_and_change_password_rotation(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    root = auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    trader = auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    with client:
        # 1. Trader 登录拿到旧会话 cookie
        r_trader = _login(client, "trader", "TraderPassword1!")
        trader_cookie = r_trader.cookies.get("finhub_session")
        assert trader_cookie

        # 2. Root 登录
        client.cookies.clear()
        r_root = _login(client, "root", "RootPassword1!")
        root_token = r_root.json()["data"]["csrf_token"]
        root_headers = {"X-CSRF-Token": root_token}

        # 重复用户名 -> 409
        r_dup = client.post(
            "/api/v1/auth/users",
            headers=root_headers,
            json={"username": "trader", "password": "AnotherPassword1!", "role": "user"},
        )
        assert r_dup.status_code == 409
        assert r_dup.json()["error"]["code"] == "CONFLICT"

        # 不能停用或降级最后一个启用 root
        assert client.patch(
            f"/api/v1/auth/users/{root['id']}",
            headers=root_headers,
            json={"is_active": False},
        ).status_code == 400
        assert client.patch(
            f"/api/v1/auth/users/{root['id']}",
            headers=root_headers,
            json={"role": "user"},
        ).status_code == 400

        # 新增第二个 root 后仍不能停用当前登录的管理员账号
        r_root2 = client.post(
            "/api/v1/auth/users",
            headers=root_headers,
            json={"username": "root2", "password": "Root2Password1!", "role": "root"},
        )
        assert r_root2.status_code == 200
        assert client.patch(
            f"/api/v1/auth/users/{root['id']}",
            headers=root_headers,
            json={"is_active": False},
        ).status_code == 400

        # 重置 trader 密码 -> 立即吊销 trader 旧会话
        r_reset = client.post(
            f"/api/v1/auth/users/{trader['id']}/reset-password",
            headers=root_headers,
            json={"new_password": "TraderResetPassword1!"},
        )
        assert r_reset.status_code == 200
        assert client.get("/api/v1/screener/assets", cookies={"finhub_session": trader_cookie}).status_code == 401

        # trader 用新密码重新登录，然后停用 trader -> 会话立即失效
        client.cookies.clear()
        r_trader2 = _login(client, "trader", "TraderResetPassword1!")
        assert r_trader2.status_code == 200
        trader_cookie2 = r_trader2.cookies.get("finhub_session")
        trader_token2 = r_trader2.json()["data"]["csrf_token"]

        # 修改自己密码：旧密码错误必须返回 400，不能踢出登录
        r_bad_cp = client.post(
            "/api/v1/auth/change-password",
            headers={"X-CSRF-Token": trader_token2},
            json={"current_password": "WrongOldPassword!", "new_password": "TraderNewPassword2!"},
        )
        assert r_bad_cp.status_code == 400
        assert r_bad_cp.json()["error"]["code"] == "INVALID_ARGUMENT"

        # 修改自己密码成功 -> 轮换 cookie 并吊销旧 cookie
        r_ok_cp = client.post(
            "/api/v1/auth/change-password",
            headers={"X-CSRF-Token": trader_token2},
            json={"current_password": "TraderResetPassword1!", "new_password": "TraderNewPassword2!"},
        )
        assert r_ok_cp.status_code == 200
        new_trader_cookie = r_ok_cp.cookies.get("finhub_session")
        assert new_trader_cookie and new_trader_cookie != trader_cookie2
        assert client.get("/api/v1/screener/assets", cookies={"finhub_session": trader_cookie2}).status_code == 401
        assert client.get("/api/v1/screener/assets", cookies={"finhub_session": new_trader_cookie}).status_code == 200

        # 管理员停用 trader -> new_trader_cookie 立即失效
        client.cookies.clear()
        r_root_again = _login(client, "root", "RootPassword1!")
        r_disable = client.patch(
            f"/api/v1/auth/users/{trader['id']}",
            headers={"X-CSRF-Token": r_root_again.json()["data"]["csrf_token"]},
            json={"is_active": False},
        )
        assert r_disable.status_code == 200
        assert client.get("/api/v1/screener/assets", cookies={"finhub_session": new_trader_cookie}).status_code == 401


def test_audit_log_records_username_actor(tmp_path, monkeypatch):
    client, repos = _make_app_env(tmp_path, monkeypatch, auth_enabled="1")
    _seed_stock_bar(repos, "510300", "沪深300ETF", 3.60)
    auth_service.create_user(repos, username="root", password="RootPassword1!", role="root")
    auth_service.create_user(repos, username="trader", password="TraderPassword1!", role="user")

    with client:
        r_t = _login(client, "trader", "TraderPassword1!")
        t_token = r_t.json()["data"]["csrf_token"]
        r_grid = client.post(
            "/api/v1/my-grids",
            headers={"X-CSRF-Token": t_token},
            json={"code": "510300", "lower_price": 3.4, "upper_price": 4.0, "step_pct": 0.025, "lot_shares": 1000},
        )
        assert r_grid.status_code == 200

        client.cookies.clear()
        r_r = _login(client, "root", "RootPassword1!")
        r_token = r_r.json()["data"]["csrf_token"]
        client.post(
            "/api/v1/auth/users",
            headers={"X-CSRF-Token": r_token},
            json={"username": "viewer", "password": "ViewerPassword1!", "role": "user"},
        )

    with repos.ops.db.read() as conn:
        rows = conn.execute("SELECT actor, action FROM audit_log ORDER BY id ASC").fetchall()
    actors_by_action = [(r["action"], r["actor"]) for r in rows]
    assert any(a == "my_grid.create" and actor.startswith("trader@") for a, actor in actors_by_action)
    assert any(a == "auth.user.create" and actor.startswith("root@") for a, actor in actors_by_action)


def test_cli_user_subcommands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("FINHUB_DB", str(tmp_path / "cli.db"))
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    deps.reset_state()

    pwd_file = tmp_path / "pwd.txt"
    pwd_file.write_text("StrongPass1!\n", encoding="utf-8")
    legacy_pwd_file = tmp_path / "legacy_pwd.txt"
    legacy_pwd_file.write_text("1234\n", encoding="utf-8")
    new_pwd_file = tmp_path / "new_pwd.txt"
    new_pwd_file.write_text("UpdatedPass2!\n", encoding="utf-8")

    # create
    rc = cli.main(["user", "create", "--username", "trader", "--role", "user", "--password-file", str(pwd_file)])
    assert rc == 0
    out_create = json.loads(capsys.readouterr().out)
    assert out_create["ok"] is True
    assert out_create["user"]["username"] == "trader"
    assert "password_hash" not in out_create["user"]

    # upsert with --allow-legacy-length
    rc = cli.main([
        "user", "upsert", "--username", "root", "--role", "root",
        "--password-file", str(legacy_pwd_file), "--allow-legacy-length",
    ])
    assert rc == 0
    out_upsert = json.loads(capsys.readouterr().out)
    assert out_upsert["ok"] is True
    assert out_upsert["user"]["role"] == "root"

    # list never prints password_hash
    rc = cli.main(["user", "list"])
    assert rc == 0
    raw_list = capsys.readouterr().out
    assert "password_hash" not in raw_list
    assert "scrypt$" not in raw_list
    parsed_list = json.loads(raw_list)
    assert {u["username"] for u in parsed_list["users"]} == {"root", "trader"}

    # set-password
    rc = cli.main(["user", "set-password", "--username", "trader", "--password-file", str(new_pwd_file)])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # set-active false / true
    rc = cli.main(["user", "set-active", "--username", "trader", "--active", "false"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["user"]["is_active"] is False
    rc = cli.main(["user", "set-active", "--username", "trader", "--active", "true"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["user"]["is_active"] is True

    # mint-smoke-session outputs only raw token
    rc = cli.main(["user", "mint-smoke-session", "--username", "root", "--ttl", "120"])
    assert rc == 0
    smoke_token = capsys.readouterr().out.strip()
    assert smoke_token
    assert "\n" not in smoke_token
    assert not smoke_token.startswith("{")
    repos = deps.get_repos()
    assert auth_service.resolve_session(repos, smoke_token)["username"] == "root"

    # revoke-session
    rc = cli.main(["user", "revoke-session", "--token", smoke_token])
    assert rc == 0
    out_revoke = json.loads(capsys.readouterr().out)
    assert out_revoke == {"ok": True, "revoked": True}
    assert auth_service.resolve_session(repos, smoke_token) is None
