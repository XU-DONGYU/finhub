#!/usr/bin/env python3
"""关闭 PR 关联 Issue 的 CLI 入口（供 GitHub Actions 或本地排障调用）。

实现位于 ``src/finhub/ci/close_linked_issues.py``，本文件只做 ``sys.path``
引导，保证在未执行 ``pip install -e .`` 的 CI checkout 中也能直接运行::

    PR_NUM=38 HEAD_REF=issue-42-fix PR_TITLE=... PR_BODY=... \
        python3 scripts/close_linked_issues.py

退出码：0 全部成功/无可关闭项/无权关闭而跳过；1 授权元数据读取失败、缺少
仓库身份或存在查询/关闭失败；2 缺少 ``PR_NUM``。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.ci.close_linked_issues import (  # noqa: E402
    AUTO_CLOSE_LABEL,
    CloseAuthorization,
    IssueView,
    authorize_close,
    close_linked_issues,
    extract_candidates,
    is_not_found_error,
    is_pr_not_found_error,
    is_unsupported_json_field,
    main,
    parse_issue_view,
    parse_pr_metadata,
    repository_owner,
    sorted_candidates,
)

__all__ = [
    "AUTO_CLOSE_LABEL",
    "CloseAuthorization",
    "IssueView",
    "authorize_close",
    "close_linked_issues",
    "extract_candidates",
    "is_not_found_error",
    "is_pr_not_found_error",
    "is_unsupported_json_field",
    "main",
    "parse_issue_view",
    "parse_pr_metadata",
    "repository_owner",
    "sorted_candidates",
]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
