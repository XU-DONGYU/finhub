"""P1-4: ``sync_units`` installs only changed units and reloads systemd once."""

from __future__ import annotations

import shutil

from conftest import DeployRepo


def _target(repo: DeployRepo) -> None:
    (repo.seed / "src" / "finhub" / "marker.py").write_text("VALUE = 1\n", encoding="utf-8")


def test_installs_missing_units_and_reloads_once(deploy_repo: DeployRepo) -> None:
    deploy_repo.commit_target(_target)

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    expected = deploy_repo.expected_units()
    installed = {p.name for p in deploy_repo.systemd.iterdir() if p.is_file()}
    assert installed == expected
    assert deploy_repo.daemon_reload_count() == 1
    assert deploy_repo.restart_count() == 1
    assert "units synced:" in deploy_repo.log_text()


def test_identical_units_skip_install_and_daemon_reload(deploy_repo: DeployRepo) -> None:
    deploy_repo.commit_target(_target)
    for name in deploy_repo.expected_units():
        shutil.copy2(deploy_repo.repo / "deploy" / name, deploy_repo.systemd / name)

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    assert deploy_repo.daemon_reload_count() == 0
    assert "units synced:" not in deploy_repo.log_text()
    assert deploy_repo.restart_count() == 1


def test_changed_unit_is_overwritten(deploy_repo: DeployRepo) -> None:
    deploy_repo.commit_target(_target)
    target_unit = (deploy_repo.repo / "deploy" / "finhub.service").read_text(encoding="utf-8")
    (deploy_repo.systemd / "finhub.service").write_text("# stale unit\n", encoding="utf-8")

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    assert (deploy_repo.systemd / "finhub.service").read_text(encoding="utf-8") == target_unit
    assert deploy_repo.daemon_reload_count() == 1


def test_repo_without_units_is_not_an_error(deploy_repo: DeployRepo) -> None:
    def delete_units(repo: DeployRepo) -> None:
        for unit in (repo.seed / "deploy").glob("*.service"):
            unit.unlink()
        for unit in (repo.seed / "deploy").glob("*.timer"):
            unit.unlink()

    deploy_repo.commit_target(delete_units)

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    assert list(deploy_repo.systemd.iterdir()) == []
    assert deploy_repo.daemon_reload_count() == 0
    assert "units synced:" not in deploy_repo.log_text()


def test_daemon_reload_failure_fails_deploy_instead_of_restarting_stale_units(
    deploy_repo: DeployRepo,
) -> None:
    base_unit = (deploy_repo.seed / "deploy" / "finhub.service").read_text(encoding="utf-8")

    def change_unit(repo: DeployRepo) -> None:
        path = repo.seed / "deploy" / "finhub.service"
        path.write_text(path.read_text(encoding="utf-8") + "\n# target\n", encoding="utf-8")

    deploy_repo.commit_target(change_unit)

    result = deploy_repo.run_auto_deploy("--force", FAKE_DAEMON_RELOAD_RC="1")

    assert result.returncode == 1
    log = deploy_repo.log_text()
    assert "systemctl daemon-reload 失败" in log
    # Forward restart must be skipped; only the rollback restart is allowed.
    assert deploy_repo.restart_count() == 1
    # Forward sync + rollback sync both need a reload because the unit changed.
    assert deploy_repo.daemon_reload_count() == 2
    assert deploy_repo.head() == deploy_repo.base
    # Rollback reset succeeded, so the old unit must be back on disk.
    assert (deploy_repo.systemd / "finhub.service").read_text(encoding="utf-8") == base_unit
    assert (deploy_repo.repo / "data" / "autodeploy.state").exists()
