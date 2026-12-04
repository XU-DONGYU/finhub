"""P1-5: repo-wide backup excludes VCS/venv/runtime/cache paths."""

from __future__ import annotations

import tarfile
from pathlib import Path

from conftest import DeployRepo


def _norm(name: str) -> str:
    return name[2:] if name.startswith("./") else name


def _parts(name: str) -> tuple[str, ...]:
    return Path(_norm(name)).parts


def test_backup_is_repo_wide_and_excludes_runtime_dirs(deploy_repo: DeployRepo) -> None:
    deploy_repo.commit_target(
        lambda repo: (repo.seed / "src" / "finhub" / "marker.py").write_text(
            "VALUE = 1\n", encoding="utf-8"
        )
    )

    repo = deploy_repo.repo
    (repo / ".venv").mkdir(exist_ok=True)
    (repo / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    (repo / "data").mkdir(exist_ok=True)
    (repo / "data" / "finhub.db").write_text("db", encoding="utf-8")
    (repo / "backup").mkdir(exist_ok=True)
    (repo / "backup" / "old.tgz").write_text("old", encoding="utf-8")
    (repo / "src" / "finhub" / "__pycache__").mkdir(parents=True, exist_ok=True)
    (repo / "src" / "finhub" / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (repo / "src" / "finhub.egg-info").mkdir(exist_ok=True)
    (repo / "src" / "finhub.egg-info" / "PKG-INFO").write_text("meta", encoding="utf-8")

    result = deploy_repo.run_auto_deploy("--force")

    assert result.returncode == 0, result.stdout + result.stderr
    archive = deploy_repo.backup_archive()
    with tarfile.open(archive, "r:gz") as tar:
        members = [_norm(m.name) for m in tar.getmembers()]

    excluded_roots = {".git", ".venv", "data", "backup", ".pytest_cache", ".tmpdata"}
    for name in members:
        parts = _parts(name)
        assert not (parts and parts[0] in excluded_roots), f"excluded root leaked: {name}"
        assert "__pycache__" not in parts, f"__pycache__ leaked: {name}"
        assert not name.endswith((".pyc", ".pyo")), f"bytecode leaked: {name}"
        assert not any(part.endswith(".egg-info") for part in parts), f"egg-info leaked: {name}"

    names = set(members)
    assert "src/finhub/__init__.py" in names
    assert "deploy/finhub.service" in names
    assert "pyproject.toml" in names
