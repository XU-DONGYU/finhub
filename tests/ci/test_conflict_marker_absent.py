"""QA 要求：冲突解决后所有文件不得残留 Git 冲突标记。

PR #82 保留该回归文件以复核 PR #73 的覆盖。"""
from __future__ import annotations

import pytest

from finhub.ci.conflict_resolution import (
    find_conflict_markers,
    validate_resolution,
)


@pytest.mark.parametrize(
    ("text", "expected_line"),
    [
        ("<<<<<<< HEAD\n", 1),
        ("=======\n", 1),
        (">>>>>>> origin/main\n", 1),
        ("||||||| base\n", 1),
        ("x = 1\n<<<<<<< HEAD\n", 2),
        ("x = 1\r\n=======\r\n", 2),
    ],
)
def test_conflict_markers_are_detected(text: str, expected_line: int) -> None:
    issues = find_conflict_markers("src/foo.py", text)
    assert len(issues) == 1
    assert issues[0].code == "conflict-marker"
    assert issues[0].path == "src/foo.py"
    assert issues[0].line == expected_line


def test_clean_file_has_no_markers() -> None:
    text = "def foo(a, b=1):\n    return a + b\n"
    assert find_conflict_markers("src/foo.py", text) == ()


def test_validate_resolution_rejects_marker_even_if_python_compiles() -> None:
    # 冲突标记在字符串字面量里时 compile 仍通过，但必须被独立检查拦住。
    sources = {
        "src/foo.py": 'MARKER = """\n<<<<<<< HEAD\nleft\n=======\nright\n>>>>>>> main\n"""\n'
    }
    issues = validate_resolution(
        sources,
        changed_paths=sources,
        allowed_paths=sources,
        check_call_arity=False,
    )
    codes = [issue.code for issue in issues]
    assert codes.count("conflict-marker") == 3
    assert "syntax-error" not in codes


def test_validate_resolution_accepts_clean_conflict_file() -> None:
    sources = {
        "src/foo.py": (
            "def foo(a, b=1):\n"
            "    return a + b\n\n"
            "result = foo(1, 2)\n"
        )
    }
    assert (
        validate_resolution(
            sources,
            changed_paths=sources,
            allowed_paths=sources,
        )
        == ()
    )


def test_marker_detection_does_not_match_longer_decoration() -> None:
    # 7 个等号是冲突标记；普通 Markdown 分隔线如果超过 7 个等号也会命中，
    # 因此冲突文件必须显式白名单，不能对全仓库无差别扫描。
    assert find_conflict_markers("README.md", "Title\n=====\n") == ()
    assert len(find_conflict_markers("README.md", "========\n")) == 1
