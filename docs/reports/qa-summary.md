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
| `tests/unit/test_close_linked_issues_parsing.py` | 单元 | 分支名锚定、关键字/大小写/冒号、多 Issue、前导零、`(#38)` 不候选、代码块/行内代码忽略、数值排序、not-found 分类、JSON 解析 |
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

---

## PR #48 — `fix(ci): rework #47 owner guard and script contract tests`

**结论**：PR #47 已于 2026-12-04 合入 main（merge commit `e3839a2`），已合入 PR 无法
再更新审查状态；本 PR 在同一分支提交返工补丁。`scope: infra`：不涉及 PRD §2 的
网格筛选/回测/主力追踪/运维面板 AC，验收对象是研发流程自动化（关联 Issue 生命周期）
的授权护栏与可测性。PR #47 的 QA P0-3/P1-1/P1-2/P1-3 已在本 PR 修复；P0-2 的
workflow 注释受 `.github/` 保护，需维护者落地（策略已归档，见下）。

**第 1/3 轮返工（QA REQUEST CHANGES）**：P0-1 改为**彻底移除** `main()` 的
`labels`/`merged_by` 注入参数（非 owner 只能走 `gh pr view`）；P1-1 增加
`mergedBy.login` 类型校验与缺失/null 语义测试；P1-2 锁定 `local=True` 不绕过
owner 校验；P1-3 移除 `pytest.xfail` 改硬断言。P0-2 的 51 个脚本契约用例与覆盖率
原始输出见下；P2-1 撤销全局 `--import-mode=importlib` 并重命名同名单元测试；
P2-2 在 `ARCHITECTURE.md` §10.4 声明治理边界。

### 修改点

| 项 | 处理 |
|---|---|
| P0-1 脚本缺失 | `scripts/close_linked_issues.py` 自 #38（`fa978c7`）起已在 main；本 PR 补齐授权 API 导出，并用脚本存在性 + 真实子进程测试锁定 |
| P0-1 注入绕过 | `main()` **删除** `labels`/`merged_by` 参数；非 owner 的标签/合入者只能由 `_load_pr_metadata()` 调 `gh pr view` 获得，测试注入路径无法绕过 fail-closed |
| P0-3 越权关闭 | `authorize_close`：owner / `mergedBy == owner` / PR 带 `auto-close` 标签才允许；否则跳过，元数据读取失败 fail-closed |
| P0-2 GH_PAT | `.github/` 受保护，开发 Agent 不修改；`docs/technical/ARCHITECTURE.md` §10.5 记录 PAT 原因、最小 scope、回退与可直接粘贴的 workflow 注释 |
| P1-1 测试 | 新增 `tests/scripts/test_close_linked_issues.py`，51 个用例；严格校验 `labels` 元素与 `mergedBy.login` 类型，缺失/`null` 按未合入处理 |
| P1-2 checkout | 保留并说明：workflow 执行仓库内脚本，脚本通过 `Path(__file__)` 导入 `src/finhub/ci/...`，不 checkout 时文件不存在 |
| P1-3 权限 | 静态断言 `issues: write`、`pull-requests: read`、`contents: read`，以及 auto-merge 的 `contents: write` + `pull-requests: write` |
| P1-4 importlib | 已撤销全局 `--import-mode=importlib`；`tests/unit/test_close_linked_issues.py` 重命名为 `test_close_linked_issues_parsing.py`，默认 `prepend` 下 698 个用例全部可收集 |
| P1-5 硬断言 | 移除 `pytest.xfail` 分支，`ACTOR_GATE` 存在时直接 FAIL；新增 job `if:` 行解析测试 |

### 测试文件清单

| 文件 | 类型 | 覆盖点 |
|---|---|---|
| `tests/scripts/test_close_linked_issues.py` | 脚本契约（mock `gh pr view` + 真实子进程） | QA 7 场景、owner/`auto-close`/`mergedBy`/fail-closed 授权（真实 `_load_pr_metadata` 路径）、`main()` 无注入参数回归、metadata 边界、workflow 权限与 checkout 一致性 |
| `tests/unit/test_close_linked_issues_parsing.py` | 单元 | 候选解析、not-found 分类、JSON 解析（沿用 #38；重命名消除与 scripts 同名） |
| `tests/integration/test_gh_issue_close.py` | 集成 | `isPullRequest`/已关闭/限流/部分失败/包装 re-export（沿用 #38，main 用例补 owner 身份） |
| `tests/frontend/test_workflow_yaml.py` | 静态 | 同仓库 head 门禁、checkout + 脚本接线、最小权限、actor 门禁硬断言 |

### 授权退出码场景（QA P0-2 七项 + 注入回归）

| 场景 | 期望 rc | 日志关键字 | 状态 |
|---|---|---|---|
| 缺 `GITHUB_REPOSITORY` 且 `CI=true` | 1 | `缺少 GITHUB_REPOSITORY` | PASS |
| 缺 `GITHUB_REPOSITORY` 且本地 | 0 | `本地运行` | PASS |
| 协作者无标签 | 0 | `拒绝自动关闭` | PASS |
| 协作者有 `auto-close`（真实 `gh pr view`） | 0 | `允许自动关闭` | PASS |
| `gh pr view` 非零 | 1 | `本次不关闭任何 Issue` | PASS |
| `gh pr view` 非法 JSON | 1 | `解析 PR` | PASS |
| `mergedBy` 为 owner（机器人合入） | 0 | `merged_by=alice 是仓库 owner` | PASS |
| `main()` 不接受 `labels`/`merged_by` 注入 | — | `inspect.signature` 断言 | PASS |

### 覆盖率（`coverage run --branch --source=src/finhub/ci`）

```text
Name                                   Stmts   Miss Branch BrPart  Cover   Missing
----------------------------------------------------------------------------------
src/finhub/ci/__init__.py                  3      0      0      0   100%
src/finhub/ci/close_linked_issues.py     230      0     84      0   100%
----------------------------------------------------------------------------------
TOTAL                                    233      0     84      0   100%
```

新增脚本 line 230/230 = 100%，branch 84/84 = 100%（0 partial），高于 90%/80% 门槛。

### 收集数与回归验证（默认 `prepend`，无 importlib）

```text
origin/main（改动前）: 644 tests collected
本分支（改动后）:     698 tests collected
增量: 51 (tests/scripts) + 3 (tests/frontend 静态) = 54，无测试被静默丢弃
```

逐文件对比（仅新增文件/新增用例，其它文件计数不变）：

```text
-      3 tests/frontend/test_workflow_yaml.py
+      6 tests/frontend/test_workflow_yaml.py
+     51 tests/scripts/test_close_linked_issues.py
       15 tests/integration/test_gh_issue_close.py
       ... 其它文件行完全一致 ...
```

同名冲突处理：`tests/unit/test_close_linked_issues.py` 重命名为
`tests/unit/test_close_linked_issues_parsing.py`，与
`tests/scripts/test_close_linked_issues.py` 不再同名。`pyproject.toml` 对
`pytest.ini` 无净变更（`addopts = "-q"`），默认导入模式收集证据：

```text
$ python -m pytest --collect-only
698 tests collected in 0.69s

$ python -m pytest --collect-only -q tests/scripts/test_close_linked_issues.py
tests/scripts/test_close_linked_issues.py: 51
```

`from scripts import close_linked_issues` 在默认模式下解析到仓库根目录脚本，
未被测试目录遮蔽；无 “import file mismatch” 或静默丢弃。

workflow 当前内容证据（#47 合入后 actor 门禁为空）：

```text
$ grep -n "github.actor" .github/workflows/close-linked-issues.yml
(无输出)
$ git show -s --format='%H %s' e3839a2
e3839a2f83197b239313cbc7fc5e30739fe63905 Merge pull request #47 from XU-DONGYU/fix/close-linked-issues-wiring
```

- `python -m compileall -q src tests`：PASS
- `python -m pytest -q`：698 collected / 697 passed / 1 skipped
- CI：Build & QA Coverage、Docs-as-Code Sync Gate、Security SAST (CodeQL)、
  QA Async PR Review 全部 PASS

### 已知限制 / 待维护者动作

1. **GH_PAT 注释待落地**：`auto-merge.yml` 的用途/scope 注释需维护者粘贴（模板在
   `docs/technical/ARCHITECTURE.md` §10.5），并定期轮换 fine-grained PAT。
2. `isPullRequest` 依赖较新的 `gh`；字段缺失按 `false` 处理，建议 CI 固定/升级版本。
3. `(#N)` 仍按设计不解析（squash-merge 的 PR 编号误关风险），需在正文用显式
   `Closes #N` 声明关联。
4. **PRD 未覆盖 CI 授权模型（P2-2）**：本 PR 的 `scope: infra` 由
   `docs/technical/ARCHITECTURE.md` §10.4 独立治理，PRD §2 不覆盖；需 PM 在 PRD
   中补充“研发流程自动化 AC”或书面声明豁免。

---

## PR #65 — `fix(ci): rebase rework branch before push`（第 1/3 轮返工）

**结论**：QA 指出的 P1 接线问题**未通过修改受保护 workflow 解决**，本轮按
仓库宪法**如实降级声明**：`src/finhub/ci/rework_push.py` + `scripts/rework_push.py`
是可测实现，但**尚未接入** `.github/workflows/agent-dev-rework.yml`，因此
**P1/P2 在生产路径仍未生效**，本 PR 不声称已修复。P2 的
`classify_push_failure` 优先级、`is_valid_head_ref` git ref 规则与 QA 要求的
边界测试已补齐。

### QA 意见处理

| QA 项 | 处理 | 证据 |
|---|---|---|
| P1 接线 | `.github/` 禁止修改，本轮不接线；ARCHITECTURE §11 首段明确“尚未接入生产 workflow / P1/P2 未生效”，并给出维护者接线步骤（含 `export HEAD_REF`） | `test_docs_state_wiring_is_pending_not_claimed_fixed` |
| P2 hook 误判 | `classify_push_failure` 改为**先判不可重试特征**（`remote rejected` / hook / 权限 / 网络），再判 non-FF；hook 拒绝即使带 `fetch first` hint 也不重试 | `test_non_retryable_markers_win_over_non_ff_hint` |
| P2 ref 校验 | `is_valid_head_ref` 拒绝组件首尾 `.`、`@{`、`@`、`.lock` 组件、空白/控制字符、`..`、`//` 等 | `test_invalid_head_refs` |
| P2 缺测试 | 补 fetch 失败、`git status` 非空/命令失败、`MAX_PUSH_RETRIES` 边界、`PR_NUM` 缺失、hook 拒绝只尝试一次 | 见下表 |
| P3 可测性 | 引擎静态断言无 force、冲突处理顺序“收集文件 → abort → 评论”；不再把 workflow 内联段当作修复证据 | `test_engine_*` |

### 测试文件与覆盖点

| 文件 | 用例数 | 覆盖点 |
|---|---:|---|
| `tests/scripts/test_rework_push.py` | 64 | 单元：失败分类优先级、ref 规则、重试配置、冲突评论 body；集成：真实 bare 仓库场景 A/B/C/D、fetch 失败、脏工作区、status 失败、missing `PR_NUM`、hook 拒绝不重试；静态：无 force、冲突处理顺序、文档真实性 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -q tests/scripts/test_rework_push.py
64 passed
```

本环境未安装 `coverage` / `pytest-cov`，因此不伪造 line/branch 百分比；
新增用例覆盖 QA 点名的分支，具体百分比以仓库 CI 覆盖率门禁输出为准。

### 已知限制 / 待维护者动作

1. **P1/P2 未在生产生效**：`.github/workflows/agent-dev-rework.yml` 受
   `.github/CODEOWNERS` 保护，本轮未修改；需维护者按 ARCHITECTURE §11.4
   把内联 `fetch/rebase/push` 段替换为 `python3 scripts/rework_push.py`。
2. PR #65 早期提交在 workflow 内联的 fetch/rebase 循环仍留在分支 diff 中；
   该内联段缺少冲突回写且不区分 hook/权限错误，按仓库规则不会自动合入。
   维护者接线时应以本模块替换并丢弃该内联段，避免生产继续走半成品逻辑。
3. 接线后至少用“远端前进”和“pre-receive hook 拒绝”两个真实 workflow
   场景验收；模块测试不能替代生产 step 的端到端验证。
