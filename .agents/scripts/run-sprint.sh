#!/usr/bin/env bash
set -euo pipefail

ISSUE_ID="${1:?用法: ./run-sprint.sh <ISSUE_ID>}"
BASE_DIR="$(pwd)"
REPO_NAME="$(basename "${BASE_DIR}")"
WT_ROOT="${WT_ROOT:-${BASE_DIR}/../${REPO_NAME}-worktrees}"
LOG_DIR="${BASE_DIR}/.agents/logs/issue-${ISSUE_ID}"
AGENT_CLI="${AGENT_CLI:-deepseek-harness}"
MAX_FIX_ROUNDS="${MAX_FIX_ROUNDS:-3}"
RUN_LOCAL_SEC="${RUN_LOCAL_SEC:-0}"
mkdir -p "${LOG_DIR}"

if ! command -v "${AGENT_CLI}" >/dev/null 2>&1; then
  echo "[ERROR] 未找到 AGENT_CLI=${AGENT_CLI}。请安装对应 CLI 或通过 AGENT_CLI=<cmd> 指定（如 deepseek-harness / gemini / claude）。" >&2
  exit 1
fi

run_agent() {
  local role="$1"
  local model="$2"
  local workdir="${WT_ROOT}/wt-${role}"
  local prompt_file="${BASE_DIR}/.agents/prompts/${role}.md"
  local issue_json
  issue_json="$(gh issue view "${ISSUE_ID}" --json title,body,labels)"

  (
    cd "${workdir}"
    git fetch origin main && git rebase origin/main
    "${AGENT_CLI}" --model "${model}" \
      --system-prompt "${prompt_file}" \
      --prompt "请处理 Issue #${ISSUE_ID}：${issue_json}。最大返工轮次 MAX_FIX_ROUNDS=${MAX_FIX_ROUNDS}；完成后提交 commit 并执行 gh pr create --fill。" \
      > "${LOG_DIR}/${role}.log" 2>&1
  )
}

# 阶段 1：开发与测试架构根据同一份 Issue 验收标准并行启动（TDD/契约并行）
run_agent "dev" "${MODEL_DEV:-deepseek-coder}" &
PID_DEV=$!
run_agent "qa-architect" "${MODEL_QA:-deepseek-chat}" &
PID_QA=$!

wait "${PID_DEV}" "${PID_QA}"
echo "开发与测试架构 PR 已就绪，日志见 ${LOG_DIR}"

# 阶段 2：安全审计与重大 PR 架构复核（默认交由本地 wt-security / wt-architect 审查，设 RUN_LOCAL_SEC=1 可改为 CLI 自动安全审查）
if [ "${RUN_LOCAL_SEC}" = "1" ]; then
  run_agent "security" "${MODEL_SEC:-deepseek-reasoner}"
  echo "安全审计已完成，请查看 GitHub PR Review 状态。"
else
  echo "[NEXT] 请在本地打开 ${WT_ROOT}/wt-security（引用 .agents/prompts/security.md）及跨层/重大 PR 时打开 ${WT_ROOT}/wt-architect（引用 .agents/prompts/architect.md），对 Issue #${ISSUE_ID} 关联的 PR 执行审查。"
fi
