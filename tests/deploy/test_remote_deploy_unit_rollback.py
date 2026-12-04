"""P0-3: pull-deploy restores systemd units when the restart fails."""

from __future__ import annotations

import re
import subprocess
import tarfile

from conftest import REPO_ROOT, DeployRepo


def test_restart_failure_restores_previous_units(deploy_repo: DeployRepo) -> None:
    deploy_repo.commit_target(
        lambda repo: (repo.seed / "src" / "finhub" / "marker.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
    )
    old_unit = "# previous production unit\n"
    (deploy_repo.systemd / "finhub.service").write_text(old_unit, encoding="utf-8")

    result = deploy_repo.run_pull_deploy(
        FAKE_RESTART_FAIL_FIRST="1",
        FAKE_IS_ACTIVE_RC="0",
    )

    assert result.returncode == 1
    assert "恢复旧单元" in result.stderr
    assert (deploy_repo.systemd / "finhub.service").read_text(encoding="utf-8") == old_unit
    # Units that did not exist before the deploy must be removed again.
    assert {p.name for p in deploy_repo.systemd.iterdir()} == {"finhub.service"}
    assert deploy_repo.restart_count() == 2
    assert deploy_repo.daemon_reload_count() == 2


def _remote_template() -> str:
    text = (REPO_ROOT / "deploy" / "deploy-remote.ps1").read_text(encoding="utf-8-sig")
    match = re.search(r"@'\r?\n(.*?)\r?\n'@", text, re.DOTALL)
    assert match, "deploy-remote.ps1 no longer contains the remote bash here-string"
    return match.group(1)


def test_powershell_remote_script_restores_previous_units(deploy_repo: DeployRepo) -> None:
    old_unit = "# previous production unit\n"
    (deploy_repo.systemd / "finhub.service").write_text(old_unit, encoding="utf-8")

    tarball = deploy_repo.root / "payload.tgz"
    with tarfile.open(tarball, "w:gz") as tar:
        tar.add(deploy_repo.repo / "deploy", arcname="deploy")
        tar.add(deploy_repo.repo / "src", arcname="src")
        tar.add(deploy_repo.repo / "pyproject.toml", arcname="pyproject.toml")

    script = _remote_template()
    script = script.replace("__REMOTE__", str(deploy_repo.repo))
    script = script.replace("__STAMP__", "teststamp")
    script = script.replace("/tmp/finhub-deploy.tgz", str(tarball))

    env = deploy_repo.base_env()
    env["FAKE_RESTART_FAIL_FIRST"] = "1"
    result = subprocess.run(
        ["bash", "-s"],
        input=script,
        cwd=deploy_repo.repo,
        env=env,
        text=True,
        capture_output=True,
    )

    assert result.returncode == 1, result.stdout + result.stderr
    assert "恢复旧单元" in result.stderr
    assert (deploy_repo.systemd / "finhub.service").read_text(encoding="utf-8") == old_unit
    # Units that did not exist before the deploy must be removed again.
    assert {p.name for p in deploy_repo.systemd.iterdir()} == {"finhub.service"}
    assert deploy_repo.restart_count() == 2
    assert deploy_repo.daemon_reload_count() == 2
