"""QA P1 回归：Gate 失败返工的 6+ 分支必须有测试保护。

对应 QA 要求的 ``tests/workflows/test_agent_gate_rework.py``。测试分两层：

1. 纯函数 ``decide_gate_rework`` 覆盖 PR 未找到 / 非 OPEN / 熔断 / 保护文件 /
   失败任务为空 / 正常派发等分支；
2. ``run_gate_rework`` 用注入 runner 断言“跳过分支没有任何写操作”，并用
   PATH 上的假 ``gh`` 走一次真实 subprocess，锁定评论与派发参数。
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from finhub.ci.lifecycle import (
    CI_FAILED_MARKER,
    REWORK_WORKFLOW,
    decide_gate_rework,
    gate_failure_comment,
    is_gate_protected_path,
    run_gate_rework,
)

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "lifecycle_guard.py"


@pytest.mark.parametrize(
    ("case", "pr_number", "pr_state", "labels", "files", "failed_jobs", "dispatch"),
    [
        # 正常流：找到 PR、OPEN、无保护文件、有失败任务 → 评论 + 派发
        ("happy", "89", "OPEN", [], ["src/a.py"], ["Build & QA Coverage"], True),
        # 边界：PR 未找到 → 跳过，不评论不派发
        ("no_pr", "", "", [], [], [], False),
        # 边界：PR 已合并/关闭 → 跳过
        ("closed", "89", "MERGED", [], ["src/a.py"], ["Build & QA Coverage"], False),
        # 熔断：needs-human-decision → 跳过
        (
            "breaker",
            "89",
            "OPEN",
            ["needs-human-decision"],
            ["src/a.py"],
            ["Build & QA Coverage"],
            False,
        ),
        # 保护文件：.github/ → 跳过
        (
            "protected_github",
            "89",
            "OPEN",
            [],
            [".github/workflows/x.yml"],
            ["Build & QA Coverage"],
            False,
        ),
        # 保护文件：pyproject.toml → 跳过
        (
            "protected_pyproject",
            "89",
            "OPEN",
            [],
            ["pyproject.toml"],
            ["Build & QA Coverage"],
            False,
        ),
        # 保护文件：AGENTS.md → 跳过
        (
            "protected_agents",
            "89",
            "OPEN",
            [],
            ["AGENTS.md"],
            ["Build & QA Coverage"],
            False,
        ),
        # docs/technical 不纳入保护：返工 Agent 被允许且要求同步文档
        (
            "docs_technical_allowed",
            "89",
            "OPEN",
            [],
            ["docs/technical/ARCHITECTURE.md"],
            ["Docs-as-Code Sync Gate"],
            True,
        ),
        # 失败任务为空 → 跳过，避免盲目返工
        ("no_failed_jobs", "89", "OPEN", [], ["src/a.py"], [], False),
        # 非法编号 / 路径回溯 → fail-closed
        ("invalid_pr", "1; rm -rf /", "OPEN", [], ["src/a.py"], ["Build"], False),
        (
            "traversal",
            "89",
            "OPEN",
            [],
            ["src/../.github/workflows/x.yml"],
            ["Build"],
            False,
        ),
    ],
)
def test_gate_rework_branches(
    case: str,
    pr_number: str,
    pr_state: str,
    labels: list[str],
    files: list[str],
    failed_jobs: list[str],
    dispatch: bool,
) -> None:
    decision = decide_gate_rework(
        pr_number=pr_number,
        pr_state=pr_state,
        labels=labels,
        files=files,
        failed_jobs=failed_jobs,
    )
    assert decision.dispatch is dispatch, case
    if dispatch:
        assert decision.pr_number == "89"
    else:
        assert decision.pr_number == ""


@pytest.mark.parametrize(
    ("path", "protected"),
    [
        (".github", True),
        (".github/", True),
        (".github/workflows/a.yml", True),
        (".GITHUB/workflows/a.yml", False),  # GitHub 路径大小写敏感
        ("AGENTS.md", True),
        ("docs/AGENTS.md", False),
        ("AGENTS.md.bak", False),
        ("pyproject.toml", True),
        ("sub/pyproject.toml", False),
        ("src/a.py", False),
        ("src/../.github/a.yml", True),
        ("src/..", True),
        ("/etc/passwd", True),
        ("C:/repo/.github/workflows/a.yml", True),
        (".github\\workflows\\a.yml", True),
        ("", True),
    ],
)
def test_gate_protected_path_boundaries(path: str, protected: bool) -> None:
    assert is_gate_protected_path(path) is protected


def test_gate_failure_comment_has_marker_jobs_and_url() -> None:
    body = gate_failure_comment("89", ["Build & QA Coverage", "Security SAST"], "https://x/1")
    assert body.startswith(CI_FAILED_MARKER)
    assert "Build & QA Coverage" in body
    assert "Security SAST" in body
    assert "https://x/1" in body


class _FakeGh:
    """记录 gh 调用并按子命令返回固定 JSON 的 runner。"""

    def __init__(
        self,
        *,
        pr_list: object = None,
        pr_view: object = None,
        run_view: object = None,
    ) -> None:
        self.calls: list[list[str]] = []
        self._pr_list = pr_list
        self._pr_view = pr_view
        self._run_view = run_view

    def __call__(self, args: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(args))
        payload: object = None
        if args[1:3] == ["pr", "list"]:
            payload = self._pr_list
        elif args[1:3] == ["pr", "view"]:
            payload = self._pr_view
        elif args[1:3] == ["run", "view"]:
            payload = self._run_view
        stdout = json.dumps(payload) if payload is not None else ""
        return subprocess.CompletedProcess(list(args), 0, stdout=stdout, stderr="")

    @property
    def writes(self) -> list[list[str]]:
        return [call for call in self.calls if call[1:3] not in (["pr", "list"], ["pr", "view"], ["run", "view"])]


def test_run_gate_rework_happy_path_dispatches_then_comments() -> None:
    gh = _FakeGh(
        pr_list=[{"number": 89, "headRefOid": "abc123"}],
        pr_view={
            "state": "OPEN",
            "labels": [],
            "files": [{"path": "src/a.py"}],
        },
        run_view={
            "jobs": [
                {"name": "Build & QA Coverage", "conclusion": "failure"},
                {"name": "Security SAST", "conclusion": "success"},
            ]
        },
    )
    lines: list[str] = []
    code = run_gate_rework(
        repo="owner/repo",
        run_id="123",
        run_url="https://github.com/owner/repo/actions/runs/123",
        head_sha="abc123",
        runner=gh,
        out=lines.append,
    )
    assert code == 0
    writes = gh.writes
    assert writes[0][1:3] == ["workflow", "run"]
    assert REWORK_WORKFLOW in writes[0]
    assert "pr_number=89" in writes[0]
    assert writes[1][1:3] == ["pr", "comment"]
    assert writes[1][3] == "89"
    assert CI_FAILED_MARKER in writes[1][-1]
    assert "Build & QA Coverage" in writes[1][-1]


def test_run_gate_rework_resolves_pr_by_head_sha() -> None:
    gh = _FakeGh(
        pr_list=[{"number": 89, "headRefOid": "abc123"}],
        pr_view={"state": "OPEN", "labels": [], "files": [{"path": "src/a.py"}]},
        run_view={"jobs": [{"name": "Build & QA Coverage", "conclusion": "failure"}]},
    )
    code = run_gate_rework(
        repo="owner/repo",
        run_id="123",
        head_sha="abc123",
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 0
    list_call = next(call for call in gh.calls if call[1:3] == ["pr", "list"])
    assert list_call[list_call.index("--state") + 1] == "open"


def test_run_gate_rework_protected_has_no_write_side_effects() -> None:
    gh = _FakeGh(
        pr_view={
            "state": "OPEN",
            "labels": [],
            "files": [{"path": "pyproject.toml"}],
        },
        run_view={"jobs": [{"name": "Build & QA Coverage", "conclusion": "failure"}]},
    )
    lines: list[str] = []
    code = run_gate_rework(
        repo="owner/repo",
        run_id="123",
        pr_number="89",
        runner=gh,
        out=lines.append,
    )
    assert code == 0
    assert gh.writes == []
    assert any("[SKIP]" in line and "受保护文件" in line for line in lines)


def test_run_gate_rework_breaker_has_no_write_side_effects() -> None:
    gh = _FakeGh(
        pr_view={
            "state": "OPEN",
            "labels": [{"name": "needs-human-decision"}],
            "files": [{"path": "src/a.py"}],
        },
        run_view={"jobs": [{"name": "Build & QA Coverage", "conclusion": "failure"}]},
    )
    code = run_gate_rework(
        repo="owner/repo",
        run_id="123",
        pr_number="89",
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 0
    assert gh.writes == []


def test_run_gate_rework_invalid_pr_number_exits_two_without_gh() -> None:
    gh = _FakeGh()
    code = run_gate_rework(
        repo="owner/repo",
        run_id="123",
        pr_number="89; rm -rf /",
        runner=gh,
        out=lambda _line: None,
    )
    assert code == 2
    assert gh.calls == []


def _write_fake_gh(tmp_path: Path) -> tuple[Path, Path]:
    """写一个假 gh：只读子命令返回固定 JSON，写命令只记日志。"""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "gh.log"
    fake = bin_dir / "gh"
    fake.write_text(
        """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args[:2] == ["pr", "list"]:
    print(json.dumps([{"number": 89, "headRefOid": "abc123"}]))
elif args[:2] == ["pr", "view"]:
    print(json.dumps({"state": "OPEN", "labels": [], "files": [{"path": "src/a.py"}]}))
elif args[:2] == ["run", "view"]:
    print(json.dumps({"jobs": [{"name": "Build & QA Coverage", "conclusion": "failure"}]}))
""",
        encoding="utf-8",
    )
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    return bin_dir, log


def test_script_gate_rework_with_fake_gh_subprocess(tmp_path: Path) -> None:
    bin_dir, log = _write_fake_gh(tmp_path)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        "FAKE_GH_LOG": str(log),
    }
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "gate-rework",
            "--repo",
            "owner/repo",
            "--run-id",
            "123",
            "--run-url",
            "https://github.com/owner/repo/actions/runs/123",
            "--head-sha",
            "abc123",
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert ["workflow", "run", REWORK_WORKFLOW, "-R", "owner/repo", "-f", "pr_number=89"] in events
    comments = [event for event in events if event[:2] == ["pr", "comment"]]
    assert len(comments) == 1
    assert CI_FAILED_MARKER in comments[0][-1]
