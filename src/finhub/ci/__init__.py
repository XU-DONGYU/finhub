"""工程基建辅助模块（不在 Web/API 运行时依赖链上）。

包含：

* ``close_linked_issues``：PR 合并后自动关闭关联 Issue；
* ``release_version``：合入 main 后按 Conventional Commits / PR 标签计算 SemVer；
* ``rework_push``：Dev 返工分支的安全 rebase + 非 force push 编排。

三个子模块都只依赖 Python 标准库，不 import ``core`` / ``services`` /
``sources`` / ``web``。``release_version`` 也可通过
``python -m finhub.ci.release_version`` 调用；生产入口是
``scripts/compute_next_version.py``。
"""
from __future__ import annotations

from .close_linked_issues import (
    IssueView,
    close_linked_issues,
    extract_candidates,
    is_not_found_error,
    main,
    parse_issue_view,
    sorted_candidates,
)
from .rework_push import (
    CONFLICT_COMMENT_MARKER,
    DEFAULT_MAX_PUSH_RETRIES,
    MAX_PUSH_RETRIES_ENV,
    PushFailure,
    classify_push_failure,
    conflict_comment_body,
    is_valid_head_ref,
    max_push_retries,
    rebase_and_push,
)

__all__ = [
    "CONFLICT_COMMENT_MARKER",
    "DEFAULT_MAX_PUSH_RETRIES",
    "IssueView",
    "MAX_PUSH_RETRIES_ENV",
    "PushFailure",
    "classify_push_failure",
    "close_linked_issues",
    "conflict_comment_body",
    "extract_candidates",
    "is_not_found_error",
    "is_valid_head_ref",
    "main",
    "max_push_retries",
    "parse_issue_view",
    "rebase_and_push",
    "sorted_candidates",
]
