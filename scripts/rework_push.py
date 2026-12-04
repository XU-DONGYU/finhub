#!/usr/bin/env python3
"""Dev 返工分支安全推送的 CLI 入口（供 GitHub Actions 或本地排障调用）。

实现位于 ``src/finhub/ci/rework_push.py``，本文件只做 ``sys.path`` 引导，
保证在未执行 ``pip install -e .`` 的 CI checkout 中也能直接运行::

    PR_NUM=65 HEAD_REF=fix/rework-push-rebase MAX_PUSH_RETRIES=2 \
        python3 scripts/rework_push.py

退出码：0 推送成功；1 fetch/rebase/push/冲突/工作区脏；2 缺少或非法
``HEAD_REF``。冲突评论发送失败只告警，不改变退出码。生产 workflow 受
``.github/`` 保护，需维护者接线后本入口才会被调用。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.ci.rework_push import (  # noqa: E402
    CONFLICT_COMMENT_MARKER,
    DEFAULT_MAX_PUSH_RETRIES,
    MAX_PUSH_RETRIES_ENV,
    PushFailure,
    classify_push_failure,
    conflict_comment_body,
    is_valid_head_ref,
    main,
    max_push_retries,
    rebase_and_push,
    repo_python_sources,
    validate_resolved_conflicts,
)

__all__ = [
    "CONFLICT_COMMENT_MARKER",
    "DEFAULT_MAX_PUSH_RETRIES",
    "MAX_PUSH_RETRIES_ENV",
    "PushFailure",
    "classify_push_failure",
    "conflict_comment_body",
    "is_valid_head_ref",
    "main",
    "max_push_retries",
    "rebase_and_push",
    "repo_python_sources",
    "validate_resolved_conflicts",
]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
