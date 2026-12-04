"""QA 复现用例：机械合并可能编译通过但运行期参数丢失。"""
from __future__ import annotations

import pytest

from finhub.ci.conflict_resolution import (
    DEFAULT_DSH_VERSION,
    CallArityIssue,
    ResolutionRejected,
    assert_resolution_clean,
    build_dsh_prompt,
    dsh_command,
    find_call_argument_regressions,
    find_call_arity_issues,
    is_valid_dsh_version,
    validate_agent_diff,
    validate_resolution,
)


def test_qa_reproduction_missing_required_argument_is_rejected() -> None:
    # main: foo(a, b)；PR 分支调用点: foo(x, y)；机械合并只留下 foo(x)。
    sources = {
        "src/foo.py": (
            "def foo(a, b):\n"
            "    return a + b\n\n"
            "result = foo(x)\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "缺少必需参数 b" in issues[0].detail


def test_qa_reproduction_optional_default_still_detected_by_regression() -> None:
    # main: foo(a, b=1) 让 foo(x) 在语法上合法；但 PR 原本调用 foo(x, y)，
    # 机械合并丢掉 y 仍是语义回退。仅靠 AST 参数数量检查会漏，因此用前后快照比较。
    before = {"src/foo.py": "def foo(a, b=1):\n    return a + b\n\nfoo(x, y)\n"}
    after = {"src/foo.py": "def foo(a, b=1):\n    return a + b\n\nfoo(x)\n"}
    arity = find_call_arity_issues(after)
    assert arity == ()
    regressions = find_call_argument_regressions(before, after)
    assert [issue.code for issue in regressions] == ["call-argument-regression"]
    assert "参数从 2 个降为 1 个" in regressions[0].detail


def test_same_name_multiple_signatures_any_compatible_passes() -> None:
    # QA P1-2 复现：同名多签名时“任一兼容即放行”，不能因另一个签名失败误报。
    sources = {
        "src/foo.py": (
            "def foo(a):\n"
            "    return a\n\n"
            "def foo(a, b):\n"
            "    return a + b\n\n"
            "foo(1)\n"
        )
    }
    assert find_call_arity_issues(sources) == ()


def test_same_name_multiple_signatures_all_incompatible_is_reported() -> None:
    sources = {
        "src/foo.py": (
            "def foo(a):\n"
            "    return a\n\n"
            "def foo(a, b):\n"
            "    return a + b\n\n"
            "foo(1, 2, 3)\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "最多接受" in issues[0].detail


def test_staticmethod_arity_is_checked() -> None:
    # QA P1-1：staticmethod 没有隐式 self，不能整体跳过，否则漏报。
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @staticmethod\n"
            "    def bar(value):\n"
            "        return value\n\n"
            "A.bar(1, 2)\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "bar" in issues[0].detail
    assert "最多接受 1" in issues[0].detail


def test_staticmethod_valid_call_passes() -> None:
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @staticmethod\n"
            "    def bar(value):\n"
            "        return value\n\n"
            "A.bar(1)\n"
        )
    }
    assert find_call_arity_issues(sources) == ()


def test_unknown_implicit_first_argument_method_is_skipped() -> None:
    # 无法判定隐式首参（非常规命名的 classmethod）时跳过，避免误报。
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @classmethod\n"
            "    def make(klass, value):\n"
            "        return value\n\n"
            "A.make(1)\n"
        )
    }
    assert find_call_arity_issues(sources) == ()


def test_good_resolution_keeps_both_sides() -> None:
    before = {"src/foo.py": "def foo(a):\n    return a\n\nfoo(x, y)\n"}
    after = {
        "src/foo.py": (
            "def foo(a, b=1):\n"
            "    return a + b\n\n"
            "foo(x, y)\n"
        )
    }
    assert (
        validate_resolution(
            after,
            before_sources=before,
            changed_paths=after,
            allowed_paths=after,
        )
        == ()
    )


def test_validate_resolution_combines_marker_syntax_and_scope() -> None:
    sources = {
        "src/foo.py": "def foo(:\n<<<<<<< HEAD\n",
        "src/other.py": "x = 1\n",
    }
    issues = validate_resolution(
        sources,
        changed_paths=sources,
        allowed_paths=["src/foo.py"],
        check_call_arity=False,
    )
    codes = {issue.code for issue in issues}
    assert {"conflict-marker", "syntax-error", "out-of-scope"} <= codes


def test_assert_resolution_clean_raises_with_issues() -> None:
    sources = {"src/foo.py": "<<<<<<< HEAD\n"}
    with pytest.raises(ResolutionRejected) as exc:
        assert_resolution_clean(
            sources,
            changed_paths=sources,
            allowed_paths=sources,
            check_syntax=False,
            check_call_arity=False,
        )
    assert exc.value.issues[0].code == "conflict-marker"


def test_dsh_command_is_pinned_and_rejects_latest() -> None:
    command = dsh_command()
    assert command[:3] == (
        "npx",
        "--yes",
        f"@deepseek-ai/dsh@{DEFAULT_DSH_VERSION}",
    )
    assert "latest" not in " ".join(command)
    assert is_valid_dsh_version(DEFAULT_DSH_VERSION) is True
    for bad in ("latest", "^1.2.3", "~1.2.3", "1.2", "", None):
        assert is_valid_dsh_version(bad) is False
        with pytest.raises(ValueError):
            dsh_command(bad)  # type: ignore[arg-type]


def test_dsh_command_rejects_bad_package_and_profile() -> None:
    with pytest.raises(ValueError):
        dsh_command(package="--evil")
    with pytest.raises(ValueError):
        dsh_command(profile="")


def test_agent_diff_whitelist_enforced_around_dsh() -> None:
    before = {"src/foo.py": "a", "src/caller.py": "b"}
    after = {"src/foo.py": "resolved", "src/caller.py": "b"}
    assert (
        validate_agent_diff(before, after, allowed_paths=["src/foo.py"])
        == ()
    )
    after["src/caller.py"] = "agent changed me"
    issues = validate_agent_diff(before, after, allowed_paths=["src/foo.py"])
    assert [(issue.code, issue.path) for issue in issues] == [
        ("out-of-scope", "src/caller.py")
    ]


def test_build_dsh_prompt_lists_whitelist_and_protections() -> None:
    prompt = build_dsh_prompt(
        pr_number="68",
        head_ref="ci/agent-dev-conflict",
        allowed_paths=["src/foo.py", "../.github/workflows/x.yml"],
    )
    assert "src/foo.py" in prompt
    assert "../.github/workflows/x.yml" not in prompt
    assert ".github/" in prompt
    assert "AGENTS.md" in prompt
    assert "双方的有效修改" in prompt


def test_resolution_accepts_async_and_method_calls() -> None:
    sources = {
        "src/foo.py": (
            "import asyncio\n\n"
            "class Runner:\n"
            "    async def run(self, value):\n"
            "        return value\n\n"
            "async def main():\n"
            "    runner = Runner()\n"
            "    return await runner.run(1)\n"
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


def test_kwargs_does_not_cover_required_positional() -> None:
    """QA P0-A：**kwargs 只能提供关键字参数，不能放行缺失的必需参数。"""
    sources = {
        "src/foo.py": (
            "def foo(a, *, b):\n"
            "    return a + b\n\n"
            "foo(**{'b': 1})\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "a" in issues[0].detail


def test_staticmethod_call_forms_and_varargs_pass() -> None:
    """staticmethod 的默认值、关键字、实例调用与 *args 均不得误报。"""
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @staticmethod\n"
            "    def bar(x, y=1):\n"
            "        return x + y\n\n"
            "    @staticmethod\n"
            "    def baz(*args):\n"
            "        return args\n\n"
            "A.bar(1)\n"
            "A.bar(1, 2)\n"
            "A.bar(x=1, y=2)\n"
            "A().bar(1)\n"  # 回归点：实例访问 staticmethod 也不得剥离首参
            "A.baz(1, 2, 3)\n"
        )
    }
    assert find_call_arity_issues(sources) == ()


def test_staticmethod_explicit_self_is_not_stripped() -> None:
    """staticmethod 的首参只是普通形参，即使叫 self 也不能当作绑定参数剥离。"""
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @staticmethod\n"
            "    def bar(self, x):\n"
            "        return self + x\n\n"
            "A.bar(1, 2)\n"
        )
    }
    assert find_call_arity_issues(sources) == ()


def test_conventional_classmethod_arity_is_checked() -> None:
    sources = {
        "src/foo.py": (
            "class A:\n"
            "    @classmethod\n"
            "    def build(cls, x):\n"
            "        return cls, x\n\n"
            "A.build()\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    assert "缺少必需参数 x" in issues[0].detail


@pytest.mark.parametrize(
    ("call", "expected_missing", "expected_max", "expected_actual"),
    [
        # 两个签名都缺参；取第一个签名的结构化结果。
        ("foo()", ("a", "b", "c"), 3, 0),
        # 两个签名都超参；第一个签名最多 3 个位置参数。
        ("foo(1, 2, 3, 4, 5)", (), 3, 5),
    ],
)
def test_same_name_multiple_signatures_missing_and_excess_both_report(
    call: str,
    expected_missing: tuple[str, ...],
    expected_max: int,
    expected_actual: int,
) -> None:
    """同名多签名全部不兼容时，缺少实参与参数过多都必须报 call-arity。

    断言结构化字段而不是中文文案，避免实现措辞微调导致测试误红（QA B5）。
    """
    sources = {
        "src/foo.py": (
            "def foo(a, b, c):\n"
            "    return a + b + c\n\n"
            "def foo(a, b, c, d):\n"
            "    return a + b + c + d\n\n"
            f"{call}\n"
        )
    }
    issues = find_call_arity_issues(sources)
    assert [issue.code for issue in issues] == ["call-arity"]
    issue = issues[0]
    assert isinstance(issue, CallArityIssue)
    assert issue.missing_arguments == expected_missing
    assert issue.max_positional == expected_max
    assert issue.actual_positional == expected_actual
