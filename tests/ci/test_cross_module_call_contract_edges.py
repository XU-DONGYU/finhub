"""PR #92 边界补强：相对导入 / report_paths / 动态参数 / 容错 / __init__ / 多签名反例。"""
from __future__ import annotations

from finhub.ci.conflict_resolution import find_cross_module_call_arity_issues


def test_relative_import_same_package() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from .lib import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]


def test_relative_import_parent_package() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/sub/app.py": "from ..lib import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]


def test_relative_import_beyond_root_is_skipped() -> None:
    # 即使顶层存在同名 ``lib``，越界的 ``...lib`` 也不能解析到它。
    context = {"src/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/app.py": "from ...lib import foo\n\nfoo(1)\n"}
    assert (
        find_cross_module_call_arity_issues(changed, context_sources=context)
        == ()
    )


def test_relative_import_without_package_context_is_skipped() -> None:
    # ``src/app.py`` 是顶层模块，``from .lib`` 本身非法，不能解析到顶层 lib。
    context = {"src/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/app.py": "from .lib import foo\n\nfoo(1)\n"}
    assert (
        find_cross_module_call_arity_issues(changed, context_sources=context)
        == ()
    )


def test_relative_import_from_package_init_resolves_package_itself() -> None:
    # 包内 ``from .lib`` 的 level=1 指向包自身，而不是仓库根。
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/__init__.py": "from .lib import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]


def test_report_paths_filters_unrelated_files() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {
        "src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n",
        "src/pkg/other.py": "from pkg.lib import foo\n\nfoo(1)\n",
    }
    issues = find_cross_module_call_arity_issues(
        changed,
        context_sources=context,
        report_paths=["src/pkg/app.py"],
    )
    assert {i.path for i in issues} == {"src/pkg/app.py"}


def test_star_args_call_is_skipped() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(*args)\n"}
    assert find_cross_module_call_arity_issues(changed, context_sources=context) == ()


def test_star_kwargs_call_is_skipped() -> None:
    context = {"src/pkg/lib.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(**kwargs)\n"}
    assert find_cross_module_call_arity_issues(changed, context_sources=context) == ()


def test_syntax_error_in_context_is_ignored() -> None:
    context = {
        "src/pkg/lib.py": "def foo(a, b):\n    return a + b\n",
        "src/pkg/broken.py": "def (:\n",
    }
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]


def test_init_py_module_name() -> None:
    context = {"src/pkg/__init__.py": "def foo(a, b):\n    return a + b\n"}
    changed = {"src/pkg/app.py": "from pkg import foo\n\nfoo(1)\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]


def test_cross_module_multiple_signatures_none_compatible_reports() -> None:
    context = {
        "src/pkg/lib.py": (
            "def foo(a, b):\n    return a + b\n\n"
            "def foo(a, b, c):\n    return a + b + c\n"
        )
    }
    changed = {"src/pkg/app.py": "from pkg.lib import foo\n\nfoo()\n"}
    issues = find_cross_module_call_arity_issues(changed, context_sources=context)
    assert [i.code for i in issues] == ["call-arity"]
