#!/usr/bin/env bash
set -euo pipefail

# 前提：已在主仓库根目录执行，且已登录 gh auth login
BASE_DIR="$(pwd)"
REPO_NAME="$(basename "${BASE_DIR}")"
WT_ROOT="${WT_ROOT:-${BASE_DIR}/../${REPO_NAME}-worktrees}"
mkdir -p "${WT_ROOT}"

git fetch origin main

# 为 5 类需要写仓库/文档的 Agent 建立独立分支与物理目录（虚拟用户单独在干净容器/临时目录运行）
declare -A AGENTS=(
  ["pm"]="docs/sprint-plan"
  ["architect"]="arch/rfc-design"
  ["dev"]="feat/sprint-impl"
  ["qa-architect"]="test/sprint-suite"
  ["security"]="chore/security-audit"
)

for role in "${!AGENTS[@]}"; do
  branch="${AGENTS[$role]}"
  target="${WT_ROOT}/wt-${role}"
  if [ ! -d "${target}" ]; then
    git worktree add -B "${branch}" "${target}" origin/main
    echo "[OK] 已创建 ${role} 工作区: ${target} (分支: ${branch})"
  else
    echo "[SKIP] 工作区已存在: ${target}"
  fi
done

git worktree list
