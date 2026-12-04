"""Shared harness for deploy-script regression tests.

The deploy scripts run on a server, but their failure modes are ordinary shell
control flow.  Each test builds a throwaway git repository (with a local bare
"origin"), puts recording fakes for ``systemctl``/``curl``/``sleep`` on PATH,
and runs the real script.  No root, network, or /etc/systemd access is needed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_GIT = shutil.which("git") or "/usr/bin/git"


def _git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [REAL_GIT, *args],
        cwd=cwd,
        check=check,
        capture_output=True,
        text=True,
    )


def _git_out(*args: str, cwd: Path) -> str:
    return _git(*args, cwd=cwd).stdout.strip()


def _write_exec(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


FAKE_SYSTEMCTL = """#!/usr/bin/env bash
# Recording fake: every invocation is appended to FAKE_SYSTEMCTL_LOG.
printf '%s\\n' "$*" >> "${FAKE_SYSTEMCTL_LOG:?}"
cmd="${1:-}"
shift || true
case "$cmd" in
  daemon-reload)
    exit "${FAKE_DAEMON_RELOAD_RC:-0}"
    ;;
  restart)
    if [ -n "${FAKE_RESTART_FAIL_FIRST:-}" ] && [ ! -f "${FAKE_SYSTEMCTL_LOG}.restarted-once" ]; then
      : > "${FAKE_SYSTEMCTL_LOG}.restarted-once"
      exit 1
    fi
    exit "${FAKE_RESTART_RC:-0}"
    ;;
  is-active)
    if [ "${1:-}" = "--quiet" ]; then
      exit "${FAKE_IS_ACTIVE_QUIET_RC:-1}"
    fi
    exit "${FAKE_IS_ACTIVE_RC:-0}"
    ;;
  *)
    exit 0
    ;;
esac
"""

FAKE_CURL = """#!/usr/bin/env bash
exit "${FAKE_CURL_RC:-0}"
"""

FAKE_SLEEP = """#!/usr/bin/env bash
# Keep wait_health loops fast in tests.
exit 0
"""

FAKE_GIT = """#!/usr/bin/env bash
# Delegate to the real git, but optionally make one reset target fail.
if [ "${1:-}" = "reset" ] && [ "${2:-}" = "--hard" ] && [ -n "${FAIL_RESET_SHA:-}" ] \\
   && [ "${3:-}" = "${FAIL_RESET_SHA}" ]; then
  echo "fake git: refusing reset --hard ${3}" >&2
  exit 1
fi
exec __REAL_GIT__ "$@"
"""

FAKE_PYTHON = """#!/usr/bin/env bash
if [ "${1:-}" = "-c" ]; then
  case "${2:-}" in
    *Settings.from_env*)
      if [ "${FAKE_PYTHON_FAIL:-0}" = "1" ]; then
        echo "fake python: Settings.from_env failed" >&2
        exit 1
      fi
      printf '%s\\n' "${FINHUB_WEB_ROOT:-${FAKE_WEB_ROOT:-}}"
      exit 0
      ;;
    *optuna*)
      exit 0
      ;;
  esac
fi
exit 0
"""

FAKE_PIP = """#!/usr/bin/env bash
exit "${FAKE_PIP_RC:-0}"
"""


@dataclass
class DeployRepo:
    root: Path
    seed: Path
    repo: Path
    remote: Path
    fake_bin: Path
    systemd: Path
    env_file: Path
    systemctl_log: Path
    base: str = ""
    target: str = ""
    extra_env: dict[str, str] = field(default_factory=dict)

    # ---- construction -------------------------------------------------
    @classmethod
    def create(cls, tmp_path: Path) -> "DeployRepo":
        root = tmp_path / "deploy-test"
        seed = root / "seed"
        remote = root / "remote.git"
        repo = root / "repo"
        fake_bin = root / "bin"
        systemd = root / "systemd"
        env_file = root / "finhub.env"
        systemctl_log = root / "systemctl.log"
        root.mkdir(parents=True)
        fake_bin.mkdir()
        systemd.mkdir()
        env_file.write_text("FINHUB_WEB_ROOT=/srv/finhub/src/finhub/web\n", encoding="utf-8")

        seed.mkdir()
        _git("init", "-b", "main", cwd=seed)
        _git("config", "user.name", "deploy-test", cwd=seed)
        _git("config", "user.email", "deploy-test@example.invalid", cwd=seed)
        cls._copy_deploy_tree(seed)
        cls._write_minimal_project(seed)
        cls._commit_all(seed, "base")

        _git("init", "--bare", str(remote), cwd=root)
        _git("remote", "add", "origin", str(remote), cwd=seed)
        _git("push", "-u", "origin", "main", cwd=seed)
        _git("symbolic-ref", "HEAD", "refs/heads/main", cwd=remote)
        _git("clone", str(remote), str(repo), cwd=root)
        _git("config", "user.name", "deploy-test", cwd=repo)
        _git("config", "user.email", "deploy-test@example.invalid", cwd=repo)

        obj = cls(
            root=root,
            seed=seed,
            repo=repo,
            remote=remote,
            fake_bin=fake_bin,
            systemd=systemd,
            env_file=env_file,
            systemctl_log=systemctl_log,
        )
        obj.base = _git_out("rev-parse", "HEAD", cwd=repo)
        obj._install_fakes()
        return obj

    @staticmethod
    def _copy_deploy_tree(seed: Path) -> None:
        shutil.copytree(
            REPO_ROOT / "deploy",
            seed / "deploy",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        # Replace the real smoke test with a controllable one; deploy scripts only
        # care about its exit status.
        smoke = seed / "deploy" / "smoke-deploy.sh"
        smoke.write_text("#!/usr/bin/env bash\nexit \"${SMOKE_EXIT_CODE:-0}\"\n", encoding="utf-8")
        smoke.chmod(0o755)

    @staticmethod
    def _write_minimal_project(seed: Path) -> None:
        pkg = seed / "src" / "finhub"
        (pkg / "web").mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "web" / "index.html").write_text("<html>ok</html>\n", encoding="utf-8")
        (seed / "pyproject.toml").write_text("[project]\nname='finhub'\n", encoding="utf-8")
        (seed / "README.md").write_text("# finhub\n", encoding="utf-8")
        (seed / "docs" / "technical").mkdir(parents=True)
        (seed / "docs" / "technical" / "DEPLOYMENT.md").write_text("# deploy\n", encoding="utf-8")

    @staticmethod
    def _commit_all(seed: Path, message: str) -> None:
        _git("add", "-A", cwd=seed)
        _git("commit", "-m", message, cwd=seed)

    def _install_fakes(self) -> None:
        _write_exec(self.fake_bin / "systemctl", FAKE_SYSTEMCTL)
        _write_exec(self.fake_bin / "curl", FAKE_CURL)
        _write_exec(self.fake_bin / "sleep", FAKE_SLEEP)
        _write_exec(
            self.fake_bin / "git",
            FAKE_GIT.replace("__REAL_GIT__", REAL_GIT),
        )

    # ---- mutations ----------------------------------------------------
    def commit_target(self, mutator: Callable[["DeployRepo"], None] | None = None) -> str:
        """Create a new commit in the seed clone and push it to origin/main.

        The test repo stays on the base commit, so auto-deploy sees a real
        "HEAD behind origin/main" situation.
        """
        if mutator is not None:
            mutator(self)
        _git("add", "-A", cwd=self.seed)
        _git("commit", "--allow-empty", "-m", "target", cwd=self.seed)
        _git("push", "origin", "main", cwd=self.seed)
        self.target = _git_out("rev-parse", "HEAD", cwd=self.seed)
        return self.target

    def install_fake_python(self) -> Path:
        bin_dir = self.repo / ".venv" / "bin"
        _write_exec(bin_dir / "python", FAKE_PYTHON)
        _write_exec(bin_dir / "pip", FAKE_PIP)
        return bin_dir / "python"

    def set_web_root(self, web_root: Path) -> None:
        self.env_file.write_text(f"FINHUB_WEB_ROOT={web_root}\n", encoding="utf-8")

    # ---- execution ----------------------------------------------------
    def base_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{self.fake_bin}{os.pathsep}{env.get('PATH', '')}",
                "FINHUB_REPO": str(self.repo),
                "FINHUB_ENV_FILE": str(self.env_file),
                "FINHUB_SYSTEMD_DIR": str(self.systemd),
                "FINHUB_AUTODEPLOY_LOCK": str(self.root / "autodeploy.lock"),
                "FINHUB_HEALTH_URL": "http://127.0.0.1:1/api/v1/health",
                "FAKE_SYSTEMCTL_LOG": str(self.systemctl_log),
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        env.update(self.extra_env)
        return env

    def run_auto_deploy(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        run_env = self.base_env()
        run_env.update({k: str(v) for k, v in env.items()})
        return subprocess.run(
            ["bash", "deploy/auto-deploy.sh", *args],
            cwd=self.repo,
            env=run_env,
            text=True,
            capture_output=True,
        )

    def run_pull_deploy(self, **env: str) -> subprocess.CompletedProcess[str]:
        run_env = self.base_env()
        run_env.update({k: str(v) for k, v in env.items()})
        return subprocess.run(
            ["bash", "deploy/pull-deploy.sh"],
            cwd=self.repo,
            env=run_env,
            text=True,
            capture_output=True,
        )

    # ---- assertions helpers ------------------------------------------
    def log_text(self) -> str:
        log = self.repo / "data" / "logs" / "autodeploy.log"
        return log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""

    def systemctl_calls(self) -> list[str]:
        if not self.systemctl_log.exists():
            return []
        return [line for line in self.systemctl_log.read_text(encoding="utf-8").splitlines() if line]

    def restart_count(self) -> int:
        return sum(1 for c in self.systemctl_calls() if c.split()[:2] == ["restart", "finhub"])

    def daemon_reload_count(self) -> int:
        return sum(1 for c in self.systemctl_calls() if c.split()[:1] == ["daemon-reload"])

    def head(self) -> str:
        return _git_out("rev-parse", "HEAD", cwd=self.repo)

    def backup_archive(self) -> Path:
        matches = sorted((self.repo / "backup").glob("code-*-autodeploy.tgz"))
        assert matches, "auto-deploy did not create a backup archive"
        return matches[-1]

    def expected_units(self) -> set[str]:
        deploy = self.repo / "deploy"
        return {p.name for p in deploy.glob("*.service")} | {p.name for p in deploy.glob("*.timer")}


@pytest.fixture
def deploy_repo(tmp_path: Path) -> DeployRepo:
    return DeployRepo.create(tmp_path)
