"""单元测试：PR 关联 Issue 解析（QA PR #38 P0-2/P2-2 回归）。"""
from __future__ import annotations

import pytest

from finhub.ci.close_linked_issues import (
    extract_candidates,
    is_not_found_error,
    parse_issue_view,
    sorted_candidates,
)


@pytest.mark.parametrize(
    ("head_ref", "title", "body", "expected"),
    [
        # 分支名：只锚定 issue-<id>，且 id 后必须是分隔符/结尾
        ("issue-42-fix", "", "", {"42"}),
        ("feat/issue-42-fix", "", "", {"42"}),
        ("issue-42", "", "", {"42"}),
        ("hotfix-issue-99", "", "", set()),
        ("issue-42foo", "", "", set()),
        ("issue-123-hotfix-issue-456", "", "", {"123"}),
        # 关键字：大小写、可选冒号、多 Issue 列表
        ("", "Closes #1, fixes #2", "", {"1", "2"}),
        ("", "RESOLVES #3", "", {"3"}),
        ("", "fixes: #3", "", {"3"}),
        ("", "", "closes #1, #2", {"1", "2"}),
        ("", "", "closes #10 and #2", {"10", "2"}),
        ("", "", "Closed #4\nFixed #5\nResolved #6", {"4", "5", "6"}),
        # 前缀不是关键字时不误匹配
        ("", "discloses #5", "", set()),
        # 前导零归一化
        ("", "closes #007", "", {"7"}),
        # GitHub squash-merge 的 PR 自身编号不得进入候选
        ("", "feat: x (#38)", "", set()),
        ("", "", "feat: x (#38)", set()),
        # 代码块/行内代码中的关键字不解析
        ("", "", "示例：\n```\ncloses #9\n```", set()),
        ("", "", "```closes #9```", set()),
        ("", "", "~~~\nfixes #9\n~~~", set()),
        ("", "", "`resolves #9`", set()),
        ("", "", "说明 `closes #9` 只是示例", set()),
        # 分支与正文合并去重
        ("issue-42-fix", "", "Closes #42, #43", {"42", "43"}),
    ],
)
def test_extract_candidates(head_ref: str, title: str, body: str, expected: set[str]) -> None:
    assert extract_candidates(head_ref, title, body) == expected


def test_extract_candidates_handles_missing_values() -> None:
    assert extract_candidates(None, None, None) == set()  # type: ignore[arg-type]


def test_unclosed_fence_swallows_trailing_closes_but_warns() -> None:
    """P1-C：未闭合围栏按设计吞掉尾部，但必须 WARN，不能静默漏关。"""
    body = "```python\nprint(1)\n\nCloses #42"  # 围栏未闭合
    messages: list[str] = []

    assert extract_candidates("", "", body, warn=messages.append) == set()
    assert any(
        "未闭合代码围栏" in message and "已忽略其后内容" in message
        for message in messages
    )


def test_unclosed_fence_warns_via_python_warning_without_callback() -> None:
    """直接调用 ``extract_candidates`` 时也不能静默。"""
    with pytest.warns(UserWarning, match="未闭合代码围栏"):
        assert extract_candidates("", "", "```\nCloses #42") == set()


def test_extract_candidates_rejects_absurdly_long_number() -> None:
    """P2-D：超长数字不得触发 int 字符串转换上限而崩溃。"""
    huge = "9" * 5000

    assert extract_candidates(f"issue-{huge}", "", "") == set()
    assert extract_candidates("", "", f"Closes #{huge}") == set()


def test_sorted_candidates_uses_numeric_order() -> None:
    assert sorted_candidates({"10", "2", "1"}) == ["1", "2", "10"]


def test_sorted_candidates_filters_absurdly_long_number() -> None:
    assert sorted_candidates({"10", "9" * 5000, "2"}) == ["2", "10"]


@pytest.mark.parametrize(
    "stderr",
    [
        "gh: Not Found (HTTP 404)",
        "could not resolve to an issue with the number 38",
        "no issue with number 38",
        "HTTP 404: Not Found",
    ],
)
def test_is_not_found_error_true(stderr: str) -> None:
    assert is_not_found_error(stderr) is True


@pytest.mark.parametrize(
    "stderr",
    [
        "API rate limit exceeded for user ID 1",
        "HTTP 401: Bad credentials",
        "dial tcp: lookup api.github.com: no such host",
        "",
    ],
)
def test_is_not_found_error_false(stderr: str) -> None:
    assert is_not_found_error(stderr) is False


def test_parse_issue_view() -> None:
    info = parse_issue_view(
        '{"number": 42, "state": "OPEN", "title": "fix", "isPullRequest": false}'
    )
    assert info.number == "42"
    assert info.state == "OPEN"
    assert info.title == "fix"
    assert info.is_pull_request is False


def test_parse_issue_view_missing_is_pull_request_is_unknown() -> None:
    """P1-B：字段缺失是“未知”，不能默认 false 后误关同编号 PR。"""
    info = parse_issue_view('{"number": 42, "state": "OPEN", "title": "fix"}')
    assert info.is_pull_request is None


@pytest.mark.parametrize("raw", ['"false"', "0", "null"])
def test_parse_issue_view_invalid_is_pull_request_is_unknown(raw: str) -> None:
    info = parse_issue_view(
        '{"number": 42, "state": "OPEN", "title": "fix", "isPullRequest": '
        f"{raw}"
        "}"
    )
    assert info.is_pull_request is None


@pytest.mark.parametrize("payload", ["", "not-json", "[]", '"str"'])
def test_parse_issue_view_rejects_invalid_payload(payload: str) -> None:
    with pytest.raises(ValueError):
        parse_issue_view(payload)
