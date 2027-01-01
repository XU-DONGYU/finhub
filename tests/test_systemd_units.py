"""静态回归测试：确保生产 systemd 服务单元的运行用户与 PYTHONPATH 一致。"""
from __future__ import annotations

from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parents[1] / "deploy"
ROOT_ONLY_SERVICES = frozenset({"finhub-autodeploy.service"})


def test_finhub_systemd_services_use_ubuntu_and_pythonpath() -> None:
    services = sorted(DEPLOY_DIR.glob("finhub*.service"))
    assert services, "deploy/ 下未找到 finhub*.service"
    app_services = [p for p in services if p.name not in ROOT_ONLY_SERVICES]
    assert app_services, "未找到应用级 systemd 服务"

    for path in app_services:
        lines = {line.strip() for line in path.read_text(encoding="utf-8").splitlines()}
        assert "User=ubuntu" in lines, f"{path.name} 缺少 User=ubuntu"
        assert "Group=ubuntu" in lines, f"{path.name} 缺少 Group=ubuntu"
        assert "Environment=PYTHONPATH=/srv/finhub/src" in lines, (
            f"{path.name} 缺少 Environment=PYTHONPATH=/srv/finhub/src"
        )
        assert "EnvironmentFile=/etc/finhub/finhub.env" in lines, (
            f"{path.name} 缺少 EnvironmentFile=/etc/finhub/finhub.env"
        )
