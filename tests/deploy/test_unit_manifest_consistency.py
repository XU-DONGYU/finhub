"""P1-6: install-autodeploy uses the same unit glob as deploy-time sync."""

from __future__ import annotations

import subprocess

from conftest import DeployRepo


def test_installer_installs_every_unit_in_deploy_dir(deploy_repo: DeployRepo) -> None:
    result = subprocess.run(
        ["bash", "deploy/install-autodeploy.sh"],
        cwd=deploy_repo.repo,
        env=deploy_repo.base_env(),
        text=True,
        capture_output=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    installed = {p.name for p in deploy_repo.systemd.iterdir() if p.is_file()}
    assert installed == deploy_repo.expected_units()
    calls = deploy_repo.systemctl_calls()
    assert "enable --now finhub-autodeploy.timer" in calls
    assert "daemon-reload" in calls
