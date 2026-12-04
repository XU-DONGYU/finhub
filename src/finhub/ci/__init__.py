"""工程基建辅助模块（不在 Web/API 运行时依赖链上）。

目前只包含 PR 合并后自动关闭关联 Issue 的纯函数与 CLI 封装。
该包只依赖 Python 标准库，不 import ``core`` / ``services`` / ``sources`` / ``web``。
"""
from __future__ import annotations

from .close_linked_issues import (
    IssueView,
    close_linked_issues,
    extract_candidates,
    is_not_found_error,
    is_pr_not_found_error,
    is_unsupported_json_field,
    main,
    parse_issue_view,
    sorted_candidates,
)

__all__ = [
    "IssueView",
    "close_linked_issues",
    "extract_candidates",
    "is_not_found_error",
    "is_pr_not_found_error",
    "is_unsupported_json_field",
    "main",
    "parse_issue_view",
    "sorted_candidates",
]
