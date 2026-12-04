"""P0-1: a failed rollback reset must not sync units or restart the service."""

from __future__ import annotations

from conftest import DeployRepo


def test_failed_rollback_reset_skips_unit_sync_and_restart(deploy_repo: DeployRepo) -> None:
    base_unit = (deploy_repo.seed / "deploy" / "finhub.service").read_text(encoding="utf-8")

    def change_target(repo: DeployRepo) -> None:
        path = repo.seed / "deploy" / "finhub.service"
        path.write_text(base_unit + "\n# target-only\n", encoding="utf-8")

    deploy_repo.commit_target(change_target)
    target_unit = (deploy_repo.seed / "deploy" / "finhub.service").read_text(encoding="utf-8")
    assert target_unit != base_unit

    result = deploy_repo.run_auto_deploy(
        "--force",
        FAIL_RESET_SHA=deploy_repo.base,
        SMOKE_EXIT_CODE="1",
    )

    assert result.returncode == 1
    log = deploy_repo.log_text()
    assert "回滚 git reset 失败" in log
    assert "跳过单元同步与重启" in log
    # Forward restart happened once; rollback must not restart.
    assert deploy_repo.restart_count() == 1
    # Rollback must not sync the old unit back after a failed reset.
    assert deploy_repo.daemon_reload_count() == 1
    assert (deploy_repo.systemd / "finhub.service").read_text(encoding="utf-8") == target_unit
    assert deploy_repo.head() == deploy_repo.target
    assert (deploy_repo.repo / "data" / "autodeploy.state").exists()
