"""产品经理工作流的工程辅助模块（不在 Web/API 运行时依赖链上）。

目前只包含 :mod:`finhub.pm.issue_lint`：把 PM 拆单口径落成可被 CI 调用的
纯函数，校验 Issue 正文的 AC 数量、AC 到测试/人工步骤的映射、跨层测试清单
与「回归影响面」小节。该包只依赖 Python 标准库，不 import
``core`` / ``services`` / ``sources`` / ``web``，也不读写数据库。
"""
from __future__ import annotations

from .issue_lint import (
    MAX_AC_ITEMS,
    LintResult,
    LintViolation,
    lint_issue_body,
)

__all__ = [
    "MAX_AC_ITEMS",
    "LintResult",
    "LintViolation",
    "lint_issue_body",
]
