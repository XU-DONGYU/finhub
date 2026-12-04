#!/usr/bin/env python3
"""自动 SemVer 计算的 CLI 入口（供 GitHub Actions 或本地排障调用）。

实现位于 ``src/finhub/ci/release_version.py``，本文件只做 ``sys.path``
引导，保证在未执行 ``pip install -e .`` 的 CI checkout 中也能直接运行::

    LATEST_TAG=v1.2.3 HEAD_MSG="feat(api): x" \
        python3 scripts/compute_next_version.py --write

生产 workflow（``.github/workflows/release-version.yml``）仍内联旧实现，
受 ``.github/CODEOWNERS`` 保护，需维护者按
``docs/technical/RELEASE-VERSIONING.md`` 的接线步骤替换后本入口才会被调用。

退出码：0 成功；1 非法版本/tag、tag 已存在、版本文件格式不符或 IO 失败。
默认只打印 ``NEXT_VER``，不写文件、不打 tag；``--write`` 才落盘，``--dry-run``
强制只读。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from finhub.ci.release_version import (  # noqa: E402
    BASELINE_VERSION,
    BumpKind,
    PullRequest,
    TagAlreadyExistsError,
    Version,
    classify_bump,
    commit_pull_requests_api_path,
    compute_next_version,
    compute_next_version_from_json,
    ensure_tag_available,
    is_release_commit,
    main,
    parse_pull_requests,
    release_commit_message,
    set_package_version,
    set_project_version,
    update_version_files,
)

__all__ = [
    "BASELINE_VERSION",
    "BumpKind",
    "PullRequest",
    "TagAlreadyExistsError",
    "Version",
    "classify_bump",
    "commit_pull_requests_api_path",
    "compute_next_version",
    "compute_next_version_from_json",
    "ensure_tag_available",
    "is_release_commit",
    "main",
    "parse_pull_requests",
    "release_commit_message",
    "set_package_version",
    "set_project_version",
    "update_version_files",
]

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
