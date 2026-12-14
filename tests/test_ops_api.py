from datetime import datetime, timedelta, timezone
import sqlite3

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def ops_client(tmp_path, monkeypatch):
    monkeypatch.setenv("FINHUB_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FINHUB_HOME", str(tmp_path))
    monkeypatch.delenv("FINHUB_NOTIFY_WEBHOOK", raising=False)
    from finhub.config import get_settings
    from finhub.api.deps import reset_state, get_db, get_repos
    from finhub.api.app import create_app

    get_settings.cache_clear()
    reset_state()

    db = get_db()
    db.init()
    repos = get_repos()
    return TestClient(create_app()), repos, get_settings()


def _csrf_headers(client: TestClient) -> dict:
    r = client.get("/api/v1/csrf")
    assert r.status_code == 200
    token = r.json()["data"]["token"]
    return {"X-CSRF-Token": token}


def test_ops_status_includes_intraday_cache(ops_client):
    client, _repos, settings = ops_client
    r = client.get("/api/v1/ops/status")
    assert r.status_code == 200
    ic = r.json()["data"]["intraday_cache"]
    assert ic["exists"] is False
    assert ic["codes_5m"] == 0

    cache_path = settings.intraday_cache_path
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(cache_path))
    conn.execute(
        "CREATE TABLE bars (code TEXT, frequency TEXT, ts TEXT, trading_day TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL)"
    )
    conn.execute(
        "INSERT INTO bars VALUES ('510300', '5', '2026-11-25 09:35:00', '2026-11-25', 4.0, 4.1, 3.9, 4.05, 1000, 4050)"
    )
    conn.execute(
        "INSERT INTO bars VALUES ('510300', '5', '2026-11-26 09:35:00', '2026-11-26', 4.05, 4.15, 4.0, 4.1, 1200, 4920)"
    )
    conn.commit()
    conn.close()

    r2 = client.get("/api/v1/ops/status")
    assert r2.status_code == 200
    ic2 = r2.json()["data"]["intraday_cache"]
    assert ic2["exists"] is True
    assert ic2["codes_5m"] == 1
    assert ic2["bars_5m"] == 2
    assert ic2["start_day"] == "2026-11-25"
    assert ic2["end_day"] == "2026-11-26"


def test_stale_job_cleanup_and_manual_reset(ops_client):
    client, repos, _settings = ops_client
    stale_id = repos.ops.create_job("sync:market", trigger="api")
    fresh_id = repos.ops.create_job("sync:screen", trigger="api")

    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=45)).isoformat()
    with repos.ops.db.connect() as conn:
        conn.execute("UPDATE job_run SET started_at = ? WHERE id = ?", (old_ts, stale_id))
        conn.commit()

    r = client.get("/api/v1/ops/status")
    assert r.status_code == 200
    jobs = {j["id"]: j for j in r.json()["data"]["jobs"]}
    assert jobs[stale_id]["status"] == "failed"
    assert "超时" in (jobs[stale_id]["error"] or "")
    assert jobs[fresh_id]["status"] == "running"

    headers = _csrf_headers(client)
    r_reset = client.post(f"/api/v1/ops/jobs/{fresh_id}/reset", headers=headers)
    assert r_reset.status_code == 200
    assert r_reset.json()["data"]["status"] == "failed"

    r_again = client.post(f"/api/v1/ops/jobs/{fresh_id}/reset", headers=headers)
    assert r_again.status_code == 400


def test_job_log_endpoint(ops_client):
    client, repos, settings = ops_client
    job_id = repos.ops.create_job("sync:market", trigger="api")
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"job-{job_id}-sync_market.log"
    log_file.write_text("line1\nline2\nline3\n", encoding="utf-8")
    repos.ops.finish_job(job_id, "success")

    r = client.get(f"/api/v1/ops/jobs/{job_id}/log?tail=2")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["exists"] is True
    assert data["total_lines"] == 3
    assert data["lines"] == ["line2", "line3"]

    r_missing = client.get("/api/v1/ops/jobs/99999/log")
    assert r_missing.status_code == 200
    assert r_missing.json()["data"]["exists"] is False


def test_notify_preview_and_send(ops_client, monkeypatch):
    client, _repos, _settings = ops_client
    r_prev = client.get("/api/v1/ops/notify/preview?top_n=3")
    assert r_prev.status_code == 200
    prev_data = r_prev.json()["data"]
    assert "digest" in prev_data
    assert "text" in prev_data
    assert prev_data["env_configured"] is False

    headers = _csrf_headers(client)
    r_no_url = client.post(
        "/api/v1/ops/notify/send",
        json={"top_n": 3, "webhook_url": "https://example.invalid/hook"},
        headers=headers,
    )
    assert r_no_url.status_code == 400

    called = {}

    def fake_send_webhook(url, digest):
        called["url"] = url
        called["digest"] = digest
        return {"ok": True, "status_code": 200}

    monkeypatch.setenv("FINHUB_NOTIFY_WEBHOOK", "https://open.feishu.cn/open-apis/bot/v2/hook/server")
    monkeypatch.setattr("finhub.services.notify.send_webhook", fake_send_webhook)
    r_send = client.post(
        "/api/v1/ops/notify/send",
        json={"top_n": 3, "webhook_url": "https://example.invalid/hook"},
        headers=headers,
    )
    assert r_send.status_code == 200
    assert r_send.json()["data"]["ok"] is True
    assert called["url"] == "https://open.feishu.cn/open-apis/bot/v2/hook/server"


def test_ops_status_filters_legacy_sources(ops_client):
    client, repos, _settings = ops_client
    repos.ops.set_source("legacy:screener", "旧筛选器日K", kind="legacy", data_date="2026-10-01", ok=True)
    repos.ops.set_source("sse_share", "上海证券交易所 ETF 份额", kind="official", data_date="2026-10-01", ok=True)
    repos.ops.set_source("csi_weight", "中证指数月末权重", kind="official", data_date="2026-10-01", ok=True)
    repos.ops.set_source("finhub:flow", "ETF 申赎物化", kind="derived", data_date="2026-11-26", ok=True)
    repos.ops.set_source("tencent:bars:us_etf", "腾讯日K us_etf", kind="market", data_date="2026-11-26", ok=True)
    repos.ops.set_source("tencent:bars:etf", "腾讯日K etf", kind="market", data_date="2026-11-26", ok=True)

    r = client.get("/api/v1/ops/status")
    assert r.status_code == 200
    ids = [s["id"] for s in r.json()["data"]["sources"]]
    assert "legacy:screener" not in ids
    assert "sse_share" not in ids
    assert "csi_weight" not in ids
    assert "finhub:flow" not in ids
    assert "tencent:bars:us_etf" not in ids
    assert "tencent:bars:etf" in ids


def test_health_prefers_newer_meta_track_sync_and_prune_legacy_sources(ops_client):
    client, repos, _settings = ops_client
    from finhub.services import ops as ops_service

    job_id = repos.ops.create_job("track", trigger="web")
    repos.ops.finish_job(job_id, "success")
    with repos.ops.db.write() as conn:
        conn.execute(
            "UPDATE job_run SET finished_at=? WHERE id=?",
            ("2026-11-28T08:45:00+08:00", job_id),
        )
    repos.ops.set_meta("last_track_sync", "2026-12-12T08:45:15+08:00")

    r_health = client.get("/api/v1/health")
    assert r_health.status_code == 200
    assert r_health.json()["data"]["last_track_sync"] == "2026-12-12T08:45:15+08:00"

    for sid in ops_service.RETIRED_LEGACY_SOURCE_IDS:
        repos.ops.set_source(sid, f"retired:{sid}", kind="legacy", data_date="2026-10-01", ok=True)
    repos.ops.set_source("tencent:bars:stock", "腾讯日K stock", kind="market", data_date="2026-12-11", ok=True)
    repos.ops.set_source("track:etf_share", "ETF 份额", kind="market", data_date="2026-12-11", ok=True)
    repos.ops.set_source("fuyao", "浮摇数据", kind="market", data_date="2026-12-10", ok=True)
    repos.ops.set_source("tencent:bars:us_etf", "腾讯日K us_etf", kind="market", data_date="2026-12-10", ok=True)

    deleted = ops_service.prune_legacy_sources(repos)
    assert deleted == len(ops_service.RETIRED_LEGACY_SOURCE_IDS)
    remaining = {s["source_id"] for s in repos.ops.sources()}
    for sid in ops_service.RETIRED_LEGACY_SOURCE_IDS:
        assert sid not in remaining
    assert {"tencent:bars:stock", "track:etf_share", "fuyao", "tencent:bars:us_etf"} <= remaining
    assert ops_service.prune_legacy_sources(repos) == 0
