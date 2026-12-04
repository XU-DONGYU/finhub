"""P0-2: web-root precheck must fail closed on config/execution errors."""

from __future__ import annotations

from conftest import DeployRepo


def _target(repo: DeployRepo) -> None:
    (repo.seed / "src" / "finhub" / "marker.py").write_text("VALUE = 1\n", encoding="utf-8")


def test_missing_index_html_fails_before_forward_restart(deploy_repo: DeployRepo) -> None:
    deploy_repo.install_fake_python()
    deploy_repo.set_web_root(deploy_repo.root / "old-layout" / "finhub" / "web")
    deploy_repo.commit_target(_target)

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 1
    assert "web root 预检失败" in deploy_repo.log_text()
    # Only the rollback restart may run; the forward path must not restart.
    assert deploy_repo.restart_count() == 1
    assert deploy_repo.head() == deploy_repo.base


def test_env_file_syntax_error_fails_closed(deploy_repo: DeployRepo) -> None:
    deploy_repo.install_fake_python()
    deploy_repo.env_file.write_text(
        f"FINHUB_WEB_ROOT={deploy_repo.root / 'web'}\n"
        "THIS LINE HAS NO EQUALS AND IS INVALID\n",
        encoding="utf-8",
    )
    deploy_repo.commit_target(_target)

    result = deploy_repo.run_auto_deploy("--force", FAKE_PYTHON_FAIL="1")

    assert result.returncode == 1
    log = deploy_repo.log_text()
    assert "无法加载" in log and "web root 预检失败" in log
    assert deploy_repo.restart_count() == 1
    assert deploy_repo.head() == deploy_repo.base


def test_python_import_failure_fails_closed(deploy_repo: DeployRepo) -> None:
    deploy_repo.install_fake_python()
    deploy_repo.commit_target(_target)
    web = deploy_repo.root / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>\n", encoding="utf-8")
    deploy_repo.set_web_root(web)

    result = deploy_repo.run_auto_deploy("--force", FAKE_PYTHON_FAIL="1")

    assert result.returncode == 1
    assert "读取 FINHUB_WEB_ROOT 失败" in deploy_repo.log_text()
    assert deploy_repo.restart_count() == 1
    assert deploy_repo.head() == deploy_repo.base


def test_missing_python_skips_precheck_with_warning(deploy_repo: DeployRepo) -> None:
    assert not (deploy_repo.repo / ".venv" / "bin" / "python").exists()
    deploy_repo.commit_target(_target)

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "跳过 web root 预检" in deploy_repo.log_text()
    assert deploy_repo.restart_count() == 1
    assert deploy_repo.head() == deploy_repo.target
