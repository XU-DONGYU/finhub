#!/usr/bin/env python3
"""Issue/PR 生命周期守护的 CLI 入口（供 GitHub Actions 或本地排障调用）。

实现位于 ``src/finhub/ci/lifecycle.py``，本文件只做 ``sys.path`` 引导，保证
在未执行 ``pip install -e .`` 的 CI checkout 中也能直接运行::

    # Gate 失败 → 评论 [CI-FAILED] 并派发 agent-dev-rework.yml
    python3 scripts/lifecycle_guard.py gate-rework \
        --repo owner/repo --run-id 123 --run-url https://... --head-sha abc123

    # Issue 失败/无改动 → 安全释放 in-progress
    python3 scripts/lifecycle_guard.py release-lock --issue 89 --trigger failure

**接线状态**：生产 workflow 受 ``.github/`` 保护，本轮返工不修改；需维护者按
``docs/technical/ARCHITECTURE.md`` §13.5 接线后本入口才会被生产路径调用。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.ci.lifecycle import (  # noqa: E402
    CI_FAILED_MARKER,
    LOCK_RELEASE_MARKER,
    QA_REVIEW_MARKER,
    REWORK_MARKERS,
    SEC_AUDIT_MARKER,
    GateReworkDecision,
    LockReleasePlan,
    collect_rework_context,
    decide_gate_rework,
    gate_failure_comment,
    is_gate_protected_path,
    lock_release_comment,
    main,
    plan_lock_release,
    run_gate_rework,
    run_lock_release,
    run_rework_context,
)

__all__ = [
    "CI_FAILED_MARKER",
    "LOCK_RELEASE_MARKER",
    "QA_REVIEW_MARKER",
    "REWORK_MARKERS",
    "SEC_AUDIT_MARKER",
    "GateReworkDecision",
    "LockReleasePlan",
    "collect_rework_context",
    "decide_gate_rework",
    "gate_failure_comment",
    "is_gate_protected_path",
    "lock_release_comment",
    "main",
    "plan_lock_release",
    "run_gate_rework",
    "run_lock_release",
    "run_rework_context",
]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
