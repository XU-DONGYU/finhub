"""单元测试：PR 关联 Issue 解析（QA PR #38 P0-2/P2-2 回归）。"""
from __future__ import annotations

import pytest

from finhub.ci.close_linked_issues import (
    extract_candidates,
    is_not_found_error,
    is_pr_not_found_error,
    is_unsupported_json_field,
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
        # 围栏未闭合时一直忽略到文末
        ("", "", "```\ncloses #9\n", set()),
        # 分支与正文合并去重
        ("issue-42-fix", "", "Closes #42, #43", {"42", "43"}),
    ],
)
def test_extract_candidates(head_ref: str, title: str, body: str, expected: set[str]) -> None:
    assert extract_candidates(head_ref, title, body) == expected


def test_extract_candidates_handles_missing_values() -> None:
    assert extract_candidates(None, None, None) == set()  # type: ignore[arg-type]


def test_sorted_candidates_uses_numeric_order() -> None:
    assert sorted_candidates({"10", "2", "1"}) == ["1", "2", "10"]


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


def test_pr_view_miss_is_not_an_issue_not_found() -> None:
    """纯 Issue 的 GraphQL 文案只说明“不是 PR”，不能混进 issue view 的 not-found。"""
    stderr = (
        'GraphQL: Could not resolve to a PullRequest with the number of 55. '
        "(repository.pullRequest)"
    )
    assert is_pr_not_found_error(stderr) is True
    assert is_not_found_error(stderr) is False


@pytest.mark.parametrize(
    "stderr",
    [
        "GraphQL: Could not resolve to a PullRequest with the number of 55.",
        "graphql: could not resolve to a pullrequest with the number of 55.",
        "COULD NOT RESOLVE TO A PULLREQUEST",
        'GraphQL: Could not resolve to a PullRequest. (repository.pullRequest)',
    ],
)
def test_pr_not_found_is_case_insensitive(stderr: str) -> None:
    assert is_pr_not_found_error(stderr) is True


@pytest.mark.parametrize(
    "stderr",
    [
        "HTTP 404: Not Found",
        "HTTP 401: Bad credentials",
        "API rate limit exceeded",
        # 带空格是另一种文案，实现故意不识别，走 fail-closed。
        "GraphQL: Could not resolve to a pull request with the number of 55.",
        "",
    ],
)
def test_pr_not_found_rejects_generic_failures(stderr: str) -> None:
    assert is_pr_not_found_error(stderr) is False


def test_unknown_json_field_is_not_a_missing_issue() -> None:
    stderr = 'Unknown JSON field: "isPullRequest"'
    assert is_unsupported_json_field(stderr) is True
    assert is_not_found_error(stderr) is False
    assert is_unsupported_json_field("API rate limit exceeded") is False
    assert is_unsupported_json_field('Unknown JSON field: "foo"') is False


@pytest.mark.parametrize(
    "stderr",
    [
        'Unknown JSON field: "isPullRequest"',
        "Unknown JSON field: isPullRequest",
        "unknown json field 'isPullRequest'",
        "UNKNOWN JSON FIELD: ISPULLREQUEST",
    ],
)
def test_unsupported_json_field_variants(stderr: str) -> None:
    """真实 gh 输出的引号/大小写变体都要命中，才能安全降级。"""
    assert is_unsupported_json_field(stderr) is True


@pytest.mark.parametrize(
    "stderr",
    [
        'Unknown JSON field: "labels"',
        "Unknown JSON field: isPullRequestCount",
        "Unknown JSON field",
        "isPullRequest is not supported",
        "",
    ],
)
def test_unsupported_json_field_requires_field_name(stderr: str) -> None:
    """只看到 ``Unknown JSON field`` 或只看到字段名都不够，避免误降级。"""
    assert is_unsupported_json_field(stderr) is False


def test_parse_issue_view() -> None:
    info = parse_issue_view(
        '{"number": 42, "state": "OPEN", "title": "fix", "isPullRequest": false}'
    )
    assert info.number == "42"
    assert info.state == "OPEN"
    assert info.title == "fix"
    assert info.is_pull_request is False


def test_parse_issue_view_defaults_missing_is_pull_request() -> None:
    info = parse_issue_view('{"number": 42, "state": "OPEN", "title": "fix"}')
    assert info.is_pull_request is False


@pytest.mark.parametrize("payload", ["", "not-json", "[]", '"str"'])
def test_parse_issue_view_rejects_invalid_payload(payload: str) -> None:
    with pytest.raises(ValueError):
        parse_issue_view(payload)
