"""启动监听地址必须是回环，除非显式放开。"""
from __future__ import annotations

import pytest

from finhub.config import ensure_bind_allowed


def test_loopback_hosts_start(monkeypatch):
    monkeypatch.delenv("FINHUB_ALLOW_LAN", raising=False)
    for host in ("127.0.0.1", "localhost", "::1", "127.0.0.2"):
        ensure_bind_allowed(host)


def test_public_bind_requires_explicit_opt_in(monkeypatch):
    monkeypatch.delenv("FINHUB_ALLOW_LAN", raising=False)
    for host in ("0.0.0.0", "::", "192.168.1.8", "example.invalid"):
        with pytest.raises(SystemExit, match="FINHUB_ALLOW_LAN=1"):
            ensure_bind_allowed(host)

    monkeypatch.setenv("FINHUB_ALLOW_LAN", "1")
    ensure_bind_allowed("0.0.0.0")
