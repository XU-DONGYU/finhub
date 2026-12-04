"""Agent 工作流辅助：PM Issue 拆单判据校验。

``issue_lint`` 只依赖 Python 标准库，不进入 ``web -> api -> services ->
core -> parsing/sources -> db`` 运行时依赖链，也不被运行时模块引用。
"""
from __future__ import annotations

from .issue_lint import (
    MAX_ACS,
    MAX_AC_ITEMS,
    LintResult,
    LintViolation,
    lint_issue_body,
    main,
)

__all__ = [
    "MAX_ACS",
    "MAX_AC_ITEMS",
    "LintResult",
    "LintViolation",
    "lint_issue_body",
    "main",
]
