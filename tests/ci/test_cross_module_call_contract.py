"""AC1 补强：沿 import 关系检查跨文件调用参数（Issue #72 QA 场景）。

主实现的 ``find_call_arity_issues`` 只看同一份 ``sources``；当 main 已把
``foo(a)`` 改成 ``foo(a, b=1)``、而 PR 只改调用点时，定义文件不在 diff 里，
旧检查会漏。本文件锁定新增的 ``context_sources`` 能力。
"""
from __future__ import annotations

from finhub.ci.conflict_resolution import (
    find_cross_module_call_arity_issues,
    validate_resolution,
)


def test_cross_module_from_import_missing_argument() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(
        changed,
        context_sources=context,
    )
    assert [issue.code for issue in issues] == ["call-arity"]
    assert issues[0].path == "src/pkg/app.py"
    assert "缺少必需参数 b" in issues[0].detail


def test_cross_module_module_alias_too_many_arguments() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b=1):\n    return a + b\n"}
    changed = {
        "src/pkg/app.py": "import pkg.lib as lib\n\nlib.foo(1, 2, 3)\n",
    }
    issues = find_cross_module_call_arity_issues(
        changed,
        context_sources=context,
    )
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "最多接受 2 个位置参数" in issues[0].detail


def test_cross_module_from_package_import_submodule() -> None:
    context = {"src/pkg/lib.py": "def foo(a):\n    return a\n"}
    changed = {
        "src/pkg/app.py": "from pkg import lib\n\nlib.foo()\n",
    }
    issues = find_cross_module_call_arity_issues(
        changed,
        context_sources=context,
    )
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "缺少必需参数 a" in issues[0].detail


def test_cross_module_clean_call_passes() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b=1):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1, 2)\n"}
    assert (
        find_cross_module_call_arity_issues(
            changed,
            context_sources=context,
        )
        == ()
    )


def test_local_function_shadows_import() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {
        "src/pkg/app.py": (
            "from pkg.lib import foo\n\n"
            "def foo(a):\n"
            "    return a\n\n"
            "foo(1)\n"
        )
    }
    assert (
        find_cross_module_call_arity_issues(
            changed,
            context_sources=context,
        )
        == ()
    )


def test_decorated_context_function_is_skipped() -> None:
    context = {
        "src/pkg/lib.py": (
            "def deco(fn):\n"
            "    return fn\n\n"
            "@deco\n"
            "def foo(a, b):\n"
            "    return a + b\n"
        )
    }
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n"}
    assert (
        find_cross_module_call_arity_issues(
            changed,
            context_sources=context,
        )
        == ()
    )


def test_validate_resolution_accepts_context_sources() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n"}
    issues = validate_resolution(
        changed,
        changed_paths=changed,
        allowed_paths=changed,
        context_sources=context,
    )
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "foo" in issues[0].detail


def test_validate_resolution_context_does_not_break_local_checks() -> None:
    changed = {
        "src/pkg/lib.py": "def foo(a, b=1):\n    return a + b\n",
        "src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1, 2)\n",
    }
    assert (
        validate_resolution(
            changed,
            changed_paths=changed,
            allowed_paths=changed,
            context_sources=changed,
        )
        == ()
    )


def test_cross_module_multiple_signatures_any_compatible_passes() -> None:
    context = {
        "src/pkg/lib.py": (
            "def foo(a):\n"
            "    return a\n\n"
            "def foo(a, b):\n"
            "    return a + b\n"
        )
    }
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n"}
    assert (
        find_cross_module_call_arity_issues(
            changed,
            context_sources=context,
        )
        == ()
    )
