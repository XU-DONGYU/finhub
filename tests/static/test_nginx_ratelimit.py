"""USER_GUIDE 中 nginx 限流数字的静态契约（解析仓库自带配置）。"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ZONES_CONF = ROOT / "deploy" / "finhub-zones.conf"
SITE_CONF = ROOT / "deploy" / "nginx-finhub.conf"


def _read(path: Path) -> str:
    assert path.is_file(), f"缺少 nginx 配置：{path}"
    return path.read_text(encoding="utf-8")


def test_nginx_rate_limit_matches_user_guide():
    zones = _read(ZONES_CONF)
    site = _read(SITE_CONF)

    zone = re.search(
        r"limit_req_zone\s+\$binary_remote_addr\s+zone=(\w+):\S+\s+rate=(\d+)r/s;",
        zones,
    )
    assert zone, "finhub-zones.conf 缺少 limit_req_zone"
    zone_name, rate = zone.group(1), int(zone.group(2))
    # 手册写「同一地址大约每秒 10 次、允许突发 30 次」。
    assert zone_name == "finhub"
    assert rate == 10

    request_limit = re.search(
        rf"limit_req\s+zone={re.escape(zone_name)}\s+burst=(\d+)\s+nodelay;", site
    )
    assert request_limit, "nginx-finhub.conf 缺少 limit_req burst"
    assert int(request_limit.group(1)) == 30
    assert "limit_req_status 429;" in site
    # 429 必须来自限流而不是上游错误；连接数上限也一并锁定。
    assert "limit_conn finhub_conn 20;" in site
    assert "limit_conn_status 429;" in site


def test_nginx_zone_and_site_reference_same_limit():
    zones = _read(ZONES_CONF)
    site = _read(SITE_CONF)

    zone = re.search(
        r"limit_req_zone\s+\$binary_remote_addr\s+zone=(\w+):\S+\s+rate=\d+r/s;",
        zones,
    )
    assert zone, "finhub-zones.conf 缺少 limit_req_zone"
    zone_name = zone.group(1)
    assert f"zone={zone_name}" in site
    assert "limit_conn_zone $binary_remote_addr zone=finhub_conn:10m;" in zones
