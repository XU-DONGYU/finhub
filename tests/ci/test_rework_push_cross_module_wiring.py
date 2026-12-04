"""B1 回归：rework_push 冲突解决路径必须把全仓源码作为 context_sources。

QA 场景：main 上 ``lib.py`` 把 ``foo(a)`` 改成 ``foo(a, b)``，PR 只改
``app.py`` 调用点。定义文件不在冲突文件清单里，只有读取仓库其余源码才能
发现跨文件签名不匹配。
"""
from __future__ import annotations

import subprocess
from pathlib import Path

from finhub.ci import conflict_resolution
from finhub.ci.rework_push import (
    rebase_and_push,
    repo_python_sources,
    validate_resolved_conflicts,
)


def _completed(
    returncode: int = 0,
    stdout: str = "",
    stderr: str = "",
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["git"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


def _write_repo(root: Path) -> None:
    package = root / "src" / "pkg"
    package.mkdir(parents=True)
    (package / "lib.py").write_text(
        "def foo(a, b):\n    return a + b\n",
        encoding="utf-8",
    )
    (package / "app.py").write_text(
        "from pkg.lib import foo\n\nfoo(1)\n",
        encoding="utf-8",
    )


def test_repo_python_sources_is_repo_relative_and_sorted(tmp_path: Path) -> None:
    _write_repo(tmp_path)
    assert repo_python_sources(tmp_path) == (
        "src/pkg/app.py",
        "src/pkg/lib.py",
    )


def test_validate_resolved_conflicts_catches_cross_module_issue(
    tmp_path: Path,
) -> None:
    _write_repo(tmp_path)
    issues = validate_resolved_conflicts(tmp_path, ["src/pkg/app.py"])
    assert [issue.code for issue in issues] == ["call-arity"]
    assert issues[0].path == "src/pkg/app.py"
    assert "缺少必需参数 b" in issues[0].detail


def test_rework_push_passes_context_sources_to_validate_resolution(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """冲突解决主流程必须把仓库源码作为 context_sources 传入。"""
    _write_repo(tmp_path)
    captured: dict[str, object] = {}
    real = conflict_resolution.validate_resolution

    def spy(sources, **kwargs):
        captured["context_sources"] = kwargs.get("context_sources")
        captured["before_sources"] = kwargs.get("before_sources")
        return real(sources, **kwargs)

    monkeypatch.setattr(conflict_resolution, "validate_resolution", spy)

    def resolver(root: Path, conflict_files: tuple[str, ...]) -> int:
        # 解决器修复调用点：foo(1) -> foo(1, 2)。
        assert conflict_files == ("src/pkg/app.py",)
        (Path(root) / "src" / "pkg" / "app.py").write_text(
            "from pkg.lib import foo\n\nfoo(1, 2)\n",
            encoding="utf-8",
        )
        return 0

    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = [str(part) for part in command]
        calls.append(materialized)
        if materialized[:2] == ["git", "fetch"]:
            return _completed()
        if materialized[:2] == ["git", "rebase"]:
            return _completed(returncode=1, stderr="CONFLICT (content)")
        if materialized[:2] == ["git", "diff"]:
            return _completed(stdout="src/pkg/app.py\n")
        if materialized[:3] == ["git", "add", "--"]:
            return _completed()
        if materialized[:4] == [
            "git",
            "-c",
            "core.editor=true",
            "rebase",
        ]:
            return _completed()
        if materialized[:3] == ["git", "status", "--porcelain"]:
            return _completed()
        if materialized[:2] == ["git", "push"]:
            return _completed()
        raise AssertionError(f"未预期的命令：{materialized}")

    logs: list[str] = []
    rc = rebase_and_push(
        "feat/issue-72",
        max_attempts=1,
        runner=fake_run,
        resolver=resolver,
        cwd=tmp_path,
        out=logs.append,
    )

    assert rc == 0, logs
    context_sources = captured["context_sources"]
    assert context_sources is not None
    assert "src/pkg/lib.py" in context_sources  # type: ignore[operator]
    assert "src/pkg/app.py" in context_sources  # type: ignore[operator]
    # 冲突解决前的调用点必须作为 before_sources 传入，供参数回退检查。
    before_sources = captured["before_sources"]
    assert before_sources is not None
    assert "foo(1)" in before_sources["src/pkg/app.py"]
    assert any(call[:2] == ["git", "push"] for call in calls)


def test_resolver_failure_aborts_and_does_not_push(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _write_repo(tmp_path)
    comments: list[tuple[str, str]] = []

    def resolver(_root: Path, _files: tuple[str, ...]) -> int:
        return 1

    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        materialized = [str(part) for part in command]
        calls.append(materialized)
        if materialized[:2] == ["git", "fetch"]:
            return _completed()
        if materialized[:2] == ["git", "rebase"]:
            return _completed(returncode=1, stderr="CONFLICT")
        if materialized[:2] == ["git", "diff"]:
            return _completed(stdout="src/pkg/app.py\n")
        if materialized[:3] == ["git", "rebase", "--abort"]:
            return _completed()
        raise AssertionError(f"解决器失败后不应执行：{materialized}")

    logs: list[str] = []
    rc = rebase_and_push(
        "feat/issue-72",
        pr_number="92",
        max_attempts=1,
        runner=fake_run,
        commenter=lambda pr, body: comments.append((pr, body)) or 0,
        resolver=resolver,
        cwd=tmp_path,
        out=logs.append,
    )

    assert rc == 1
    assert not any(call[:2] == ["git", "push"] for call in calls)
    assert comments and "冲突解决器退出码 1" in comments[0][1]
