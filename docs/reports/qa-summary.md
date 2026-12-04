# QA Summary

> 由测试架构师 / 返工开发按 PR 归档。仅记录可复现的离线验证结果，不代替 GitHub Checks。

## PR #38 — `feat(ci): auto-close linked issues on PR merge`

**结论**：PR #38 的关联 Issue 解析与 `gh` 编排已抽为可单测模块，P0-2/P1-1/P1-2/P2-2
修复并有回归测试；P0-1（`github.actor == github.repository_owner` 会漏关）位于
`.github/workflows/close-linked-issues.yml`，按仓库宪法开发 Agent 禁止修改
`.github/workflows/`，已用 `xfail` 明确标记，需维护者删除该条件或改用
`github.event.pull_request.merged_by` 后解除。工作流从内联 Python 切换到
`scripts/close_linked_issues.py` 也需维护者一并接线。

### 测试文件清单

| 文件 | 类型 | 覆盖点 |
|---|---|---|
| `tests/unit/test_close_linked_issues.py` | 单元 | 分支名锚定、关键字/大小写/冒号、多 Issue、前导零、`(#38)` 不候选、代码块/行内代码忽略、数值排序、not-found 分类、JSON 解析 |
| `tests/integration/test_gh_issue_close.py` | 集成（mock `subprocess.run`） | `isPullRequest=true` 不 close、`state=CLOSED` 跳过、404 跳过、限流/鉴权退出 1、关闭失败不中断后续、标签移除失败仅告警、非法 JSON、`gh` 缺失、`PR_NUM` 缺失、脚本包装 re-export |
| `tests/frontend/test_workflow_yaml.py` | 静态 | 工作流触发条件、`issues: write`、P0-1 actor 门禁（受保护文件，xfail 标记） |

### 覆盖率（仅新增模块，`coverage run --branch`）

```text
src/finhub/ci/close_linked_issues.py
  statements: 123, covered: 122, line coverage: 99%
  branches:    34, covered: 33, branch coverage: 97%
  missing:     154 (无 stderr 时的兜底分支)
```

QA 门槛（新增脚本 line ≥ 90%、branch ≥ 80%）已满足。

### 行为口径

- 候选来源只有分支名 `(?:^|/)issue-<id>` 与 `closes/fixes/resolves #N`；
  squash-merge 标题的 `(#38)` 不进入候选，`isPullRequest=true` 二次兜底拒绝关闭。
- `gh issue view` 的 not-found 才跳过；限流/鉴权/网络/非法 JSON 都让退出码为 1。
- 单个 `gh issue close` 失败不阻断后续候选，最终统一退出 1。
- `gh issue edit --remove-label in-progress` 是尽力而为，失败只告警。
- 代码块（三反引号 / 三波浪号围栏，含未闭合围栏）与行内代码中的关键字按设计不解析。

### 已知限制 / 待维护者动作

1. **P0-1 未在生产工作流修复**：`.github/workflows/` 受保护，开发侧不修改。
   当前工作流仍会因协作者/机器人合并而跳过；需维护者删除 actor 条件。
2. **工作流尚未调用新脚本**：现有内联 Python 仍保留旧逻辑；维护者接线后
   `scripts/close_linked_issues.py` 的修复才会在生产生效。接线时需
   `actions/checkout` + `contents: read`。
3. `isPullRequest` 依赖较新的 `gh`；字段缺失按 `false` 处理，建议 CI 固定/升级版本。
