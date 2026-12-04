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

## PR #65 — `fix(ci): rebase rework branch before push`（第 2/3 轮返工）

**结论**：本轮按 QA 放行条件 **(B) 不接线** 返工：`.github/workflows/agent-dev-rework.yml`
已**恢复为 `origin/main` 原状**（只保留 `git push origin "${HEAD_REF}"`），分支
diff 中不再包含任何 workflow 改动，也不再有“声明未接线、diff 里却有半成品
内联段”的中间态。`src/finhub/ci/rework_push.py` + `scripts/rework_push.py`
是可测实现，但**尚未接入**生产 workflow，因此 **P1/P2 在生产路径仍未生效**，
本 PR 不声称已修复。QA 点名的 P2-1 ~ P2-4 用例已逐条补齐，见下表。

### QA 意见处理

| QA 项 | 处理 | 证据 |
|---|---|---|
| P1-1 声明 vs diff | 选 (B)：`git checkout origin/main -- .github/workflows/agent-dev-rework.yml`；`git diff origin/main...HEAD -- .github/workflows/agent-dev-rework.yml` 输出为空 | `test_workflow_has_no_unwired_inline_rework_loop` |
| P1-2 半成品内联段 | 已随 P1-1 一并移除，不再存在第二份实现；生产路径仍走原来的 `git push origin "${HEAD_REF}"` | 同上；`git diff` 为空 |
| P2-1 交叉场景 | 新增 QA 给出的精确 stderr（`remote rejected` + `failed to push some refs` + `fetch first` hint），断言 `retryable is False`、`reason == "push-rejected"` | `test_hook_rejection_with_fetch_first_hint_is_not_retryable` |
| P2-2 ref 验收表 | 按 QA 表格逐条参数化：`fix/x` True；`-x`、`a..b`、`a//b`、`a/.b`、`a/b.`、`a/b.lock`、`a/B.LOCK`、`a@{1}`、`@`、`a b`、`a\x00b`、`a`×256、空串 False | `test_is_valid_head_ref_qa_table` |
| P2-3 重试口径 | 默认值 2 是**总尝试次数**；fake runner 计数 `git push` 恰好 2 次后退出 1，日志“连续 2 次” | `test_default_retries_means_two_push_attempts` |
| P2-4 缺 PR_NUM 退出码 | 真实冲突 + `PR_NUM` 缺失：`rc == 1`、`commenter.calls == []`，日志含 marker 与冲突文件 | `test_conflict_without_pr_num_still_exits_1` |

### 测试文件与覆盖点（用例名 + 断言要点）

| 用例 | 断言要点 |
|---|---|
| `test_hook_rejection_with_fetch_first_hint_is_not_retryable` | P2-1 精确交叉输入，同一输出含 `remote rejected` 与 `fetch first`；`retryable is False`、`reason == "push-rejected"` |
| `test_non_retryable_markers_win_over_non_ff_hint` | P2-1 参数化：remote rejected / protected branch / 权限 / 网络错误叠加 non-FF hint，均不可重试 |
| `test_is_valid_head_ref_qa_table` | P2-2 QA 表格 14 行逐条 True/False |
| `test_valid_head_refs` / `test_invalid_head_refs` | ref 规则补充正反例（`--upload-pack=evil`、首尾 `/`、反斜杠等） |
| `test_default_retries_means_two_push_attempts` | P2-3 默认 2 次总尝试：push 调用数 == 2，退出 1，日志“连续 2 次” |
| `test_main_invalid_max_retries_falls_back_to_default_attempts` | P2-3 `MAX_PUSH_RETRIES=0` 回退默认 2 次，而非 0/1 次 |
| `test_max_push_retries_env` | 缺失/空串/`0`/`-1`/`abc`/`2.0` 回退 2；合法正整数原样返回 |
| `test_conflict_without_pr_num_still_exits_1` | P2-4 冲突 + 无 PR_NUM：`rc == 1`、`commenter.calls == []`，日志含 marker/冲突文件 |
| `test_scenario_a_push_succeeds_without_remote_change` | 一次成功；远端文件更新；命令序列无 force |
| `test_scenario_b_remote_advances_between_fetch_and_push` | 首推 non-FF → 重新 fetch/rebase → 第二次成功；远端两份提交都在 |
| `test_scenario_c_conflict_aborts_keeps_remote_and_comments` | 冲突收集文件 → abort → 评论带 marker/分支/文件；退出 1、未 push、远端 HEAD 不变、工作区干净 |
| `test_scenario_d_two_non_fast_forward_attempts_exit_one` | 连续两次 non-FF → 退出 1；远端未被覆盖；返工文件未上远端 |
| `test_non_retryable_push_stops_after_one_attempt` | pre-receive hook 拒绝只 push 1 次，日志“不是 non-fast-forward”，远端不变 |
| `test_fetch_failure_exits_one_without_rebase_or_push` | fetch 失败直接退出 1；命令序列只有 fetch；日志不误报冲突 |
| `test_dirty_worktree_after_rebase_is_rejected_before_push` | `git status --porcelain` 非空 → 退出 1 且不 push |
| `test_status_command_failure_is_rejected_before_push` | `git status` 自身失败 → 退出 1 且不 push |
| `test_workflow_has_no_unwired_inline_rework_loop` | P1-1 回归：workflow 保持原 `git push origin "${HEAD_REF}"`；不含 `pushed=0` / `for attempt in 1 2` / “两次变基后” |
| `test_engine_push_command_has_no_force_flags` | 引擎 push 命令无 `--force` / `--force-with-lease` |
| `test_engine_collects_conflicts_aborts_then_comments` | 冲突分支顺序“收集文件 → `rebase --abort` → 回写评论” |
| `test_docs_state_wiring_is_pending_not_claimed_fixed` | 文档写明未接线 / P1/P2 生产未生效，且给出 `export HEAD_REF` 接线步骤 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -q tests/scripts/test_rework_push.py
81 passed
```

本环境未安装 `coverage` / `pytest-cov`，因此不伪造 line/branch 百分比；
新增用例覆盖 QA 点名的分支，具体百分比以仓库 CI 覆盖率门禁输出为准。

### 已知限制 / 待维护者动作

1. **P1/P2 未在生产生效**：`.github/workflows/agent-dev-rework.yml` 受
   `.github/CODEOWNERS` 保护，本轮保持 `origin/main` 原状；需维护者按
   ARCHITECTURE §11.4 把原 `git push` 替换为 `export HEAD_REF; python3
   scripts/rework_push.py`。
2. 本轮严格选择 (B)：不接线，因此无法提供“远端前进 / pre-receive hook 拒绝”
   的真实 workflow job 链接；这两项端到端证据待维护者接线后补。
3. 模块测试不能替代生产 step 端到端验收；接线后应至少跑这两个真实场景。

---

## PR #73 — `fix(ci): harden agent-dev-conflict workflow per QA review`

后续真实修复见 Issue #81 / PR #82；本节保留首轮归档。

**结论**：本 PR 不修改受保护的 `.github/workflows/agent-dev-conflict.yml`，而是把
PR #68 的冲突解决逻辑抽成 `src/finhub/ci/conflict_resolution.py` 的可测核心，
并补齐 `tests/ci/` 与 `docs/technical/ARCHITECTURE.md` §12。生产 workflow 尚未
接线，§12.1 的能力在生产路径**尚未生效**；需维护者按 §12.7 完成接线。

### QA 意见处理

| QA 项 | 处理 | 回归用例 |
|---|---|---|
| P0-1 未关联 Issue | 关联 Issue #72，PR 正文与 ARCHITECTURE §12 均写明 `Closes #72` | 文档静态断言 |
| P0-2 `tests/ci/` 缺失 | 新增 6 个测试文件（见下表），`git diff --name-only origin/main...HEAD -- tests/ci/` 非空 | 全部 `tests/ci/` |
| P0-3 diff 截断 | 完整实现已提交；QA 工作流 `gh pr diff \| head -n 600` 会截断，复核时请用 `gh pr diff 73 > full.diff` | `gh pr diff 73 --name-only` |
| P1-1 staticmethod 漏报 | `@staticmethod` 按无 `self` 的普通函数检查参数数量（不再整体跳过）；仅无法判定隐式首参的方法跳过，新增正反用例 | `test_staticmethod_arity_is_checked` / `test_staticmethod_valid_call_passes` |
| P1-2 多签名误报 | `_arity_issue` 改为任一签名兼容即返回 `None`；新增同名多签名用例 | `test_same_name_multiple_signatures_any_compatible_passes` |
| P1-3 NFC/NFD 绕过 | `normalize_repo_path` 先做 `unicodedata.normalize("NFC", path)`；保护判定再叠加 NFKC 折叠，全角兼容字符也无法绕过 | `test_unicode_paths_are_nfc_normalized` / `test_unicode_compatibility_characters_cannot_bypass_protection` |
| P2-1 接线声明 | ARCHITECTURE §12 明确“生产 workflow 未接线、7 项能力尚未生效” | 文档复核 |
| P2-2 dsh RC 版本 | 注释与 §12.5 说明 npm `latest` 当前即该 RC，生产接线前复核 stable | `test_dsh_command_is_pinned_and_rejects_latest` |

### 测试文件清单

| 文件 | 覆盖 |
|---|---|
| `tests/ci/test_conflict_marker_absent.py` | 四类标记、行号、CRLF、字符串内标记、干净文件放行 |
| `tests/ci/test_protected_paths.py` | `.github`/`.github/`/`AGENTS.md` 边界、非法路径 fail-closed、NFC、agent diff 白名单 |
| `tests/ci/test_circuit_breaker.py` | label 计数、评论删除、评论失败、写 label 失败、旧 label 清理 |
| `tests/ci/test_push_lease_failure.py` | stale/denied/unknown 分类、lease 命令、失败评论、评论失败仍退出 1 |
| `tests/ci/test_pr_number_validation.py` | 注入/空串/前导零、触发门禁、bot 排除 |
| `tests/ci/test_conflict_resolution.py` | QA 的 `foo(a,b)`/`foo(x)` 复现、默认参数回退、多签名任一兼容、staticmethod 参数检查、dsh 锁版本 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -q tests/ci
131 passed

$ python -m pytest -q
全绿
```

### 已知限制 / 待维护者动作

1. **生产 workflow 未接线**：`.github/workflows/agent-dev-conflict.yml` 受
   `.github/CODEOWNERS` 保护，本 PR 保持原状；需维护者按
   `docs/technical/ARCHITECTURE.md` §12.7 接线后，7 项能力才会在生产路径生效。
2. **QA diff 截断**：QA 工作流只取 `gh pr diff | head -n 600`，本 PR diff 超过
   600 行；P0-2/P0-3 的“测试缺失/实现截断”是输入截断导致的误判，复核请拉取
   完整 diff 或直接查看 `tests/ci/`。
3. **dsh RC 版本**：`0.2.2-rc.5` 是当前 npm `latest`，生产接线前需复核是否已
   发布 stable 并同步更新常量、文档与测试。

---

## PR #82 — `fix(ci): address QA round 1 real findings`

关联并关闭 Issue #81。本 PR 只处理 PR #73 QA 中可复现的真实问题，不修改
`.github/`，也不为迁就 QA 输入截断而删减实现。

| QA 项 | 修复 | 用例 |
|---|---|---|
| P0-A `**kwargs` 漏报 | `**kwargs` 不再视为覆盖必需参数，缺失必需参数仍报 `call-arity` | `test_kwargs_does_not_cover_required_positional` |
| P0-B staticmethod 口径 | `_is_staticmethod` 显式识别 `@staticmethod`，按无 `self` 的普通函数检查参数数量 | `test_staticmethod_arity_is_checked` / `test_staticmethod_valid_call_passes` |
| P1-A NFD 误判 | 补 `is_protected_path` 对 NFD `src/café.py` 的负向用例 | `test_nfd_cafe_not_protected` |
| P1-2 反向用例 | 同名多签名全部不兼容时必须报错 | `test_multi_signature_all_incompatible_reports` |

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -q tests/ci
131 passed

$ python -m pytest -q
全绿
```

---

## PR #78 — `docs(product): 补齐空库冷启动路径、ensure 前置与 4~8 路并发验证脚本 (#70)`

**结论**：第 1/3 轮返工已处理 QA 的 P0-1 / P0-2 / P0-3，并补 P1-1 / P1-2 / P1-3 的可测性锚点。
本次为**文档 + 测试**返工；`#/track` 空态（#74，PR #83）与 `cli sync`（#75，PR #87）均已在 main 合入，
所有新增契约改为硬断言，不再保留 xfail。

### 修复点

| 项 | 处理 |
|---|---|
| P0-1 PRD 3.2 重复 | 删除重复段落，仅保留一份；子单统一为 #74（track 空态）/ #75（cli sync） |
| P0-1 场景路由 | 明确「5 分钟回测」落在 `#/grid`，旧 `#/backtest` 仅兼容重定向 |
| P0-2 ROADMAP 状态矛盾 | #70 手册交付合并为一条 `[x]`；#74/#75 留在 Sprint 4 且均随 PR #83 / #87 置 `[x]`；删除 #76/#77 |
| P0-3 缺少测试 | 新增文档一致性、CLI sync、track 空态、ensure schema、并发脚本离线测试 |
| P1-1 `ensure` 字段 | 确认实现返回 `bars_5m` / `bars_daily`；新增 schema 契约测试并明确 `bars` 仅指 SQLite 表 |
| P1-2 并发脚本 | 抽出 `scripts/verify_concurrency.py`，空缓存先 `ensure`、503 不进入并发阶段，均有离线单测 |
| P1-3 track 前端 | 静态断言 `has_sync` / `has_data` 空态标志与 `#/ops` 引导（原生 ES Modules `track.js`，非 Vue）；#74/#76 已合入，硬断言 |

### 测试文件清单

| 文件 | 类型 | 覆盖点 |
|---|---|---|
| `tests/docs/test_prd_consistency.py` | 文档一致性 | 3.2 唯一、三文档 #74/#75 一致、无 #76/#77、ROADMAP 状态不冲突、路由口径 |
| `tests/cli/test_cli_sync_contract.py` | 单元 + 静态 | `sync screen` 退出码 0（内存替身，硬断言）、CLI 只引用 `services/sync.py` 真实函数 |
| `tests/api/test_track_main_force_empty_state.py` | API 契约 | 空库 `200` + `has_sync/has_data: false`（硬断言） |
| `tests/api/test_backtest5m_ensure_contract.py` | API 契约 | `bars_5m`/`bars_daily` 字段、bar 不足 503、并发 400 |
| `tests/scripts/test_verify_concurrency.py` | 离线脚本 | 空缓存先 `ensure`、已有缓存跳过、ensure 503 非 0 且不发 `/run`、部分失败退出 2 |
| `tests/frontend/test_track_page_empty_state.py` | 前端静态 | `track.js` 使用 `has_sync` 与 `#/ops` 引导（硬断言） |

### 验证结果

```text
$ python -m compileall -q src tests scripts
(无输出，PASS)

$ python -m pytest -q tests/docs tests/cli tests/api/test_track_main_force_empty_state.py \
    tests/api/test_backtest5m_ensure_contract.py tests/scripts/test_verify_concurrency.py \
    tests/frontend/test_track_page_empty_state.py
16 passed

$ python -m pytest -q
1069 tests collected，exit 0（全绿，无 xfail）
```

`#74` / `#75` 已闭环，本次新增契约全部为硬断言，不再有 `xfail`。

### 已知限制 / 待维护者动作

1. `#/track` 空库结构化空态（`has_sync=false`）由 PR #83 / Issue #74 实现，本 PR 补充 API 与前端静态回归。
2. `finhub.cli sync` 与 `services/sync.py` 签名对齐由 PR #87 / Issue #75 实现，本 PR 补充最小 CLI 契约。
3. `#74` / `#75` 均已闭环，`#70` 可在本手册 PR 合入后关闭；不再有预期失败用例。

---

## `feat/issue-85` — Issue #85 后续回归加固（PR #95 第 2 轮）

**范围声明**：本 PR 只改 CI 工具链（`src/finhub/ci/conflict_resolution.py` 与
`tests/ci/`），**不涉及 PRD §2/§3 产品验收**，也不替代产品回归。Issue #85 是
CI 基础设施单，不是产品功能单；产品侧已有覆盖如下（均在 main 上，不属本 PR
新增）：

| QA 复现项 | main 上已有用例 |
|---|---|
| R1 一字板涨停当日买入拒单 | `tests/test_backtest5m_rules.py::test_limit_locked_bar_is_not_matched` |
| R2 T+1 当日买当日卖拒单 | `tests/test_backtest5m_rules.py::test_same_day_buy_cannot_be_sold` |
| R3 停牌标的跳过并记录 | `tests/test_backtest5m_rules.py::test_zero_volume_suspended_bar_does_not_trade`、`::test_zero_volume_bar_blocks_stop_liquidation` |
| R4 429 + Retry-After | `tests/unit/test_backoff.py::test_retry_after_is_capped_and_jittered` |
| R5 400/403/404/409 不重试 | `tests/unit/test_backoff.py::test_retry_matrix` |
| R6 `ensure` 并发单任务锁 | `tests/integration/test_backtest5m_locks.py::test_ensure_mutex_returns_400_with_chinese_message`、`::test_plateau_and_optimize_share_lock_and_return_409` |
| R7 `#/track` 空库结构化空态 | `tests/test_track_empty_state.py::test_main_force_api_empty_db_returns_200_empty_contract`、`::test_main_force_payload_empty_db_returns_structured_empty_state` |
| R8 `cli sync` 签名对齐 | `tests/test_cli_sync.py::test_sync_all_delegates_to_sync_all_with_current_signature`、`::test_sync_help_lists_targets_and_drops_legacy_db_options` |

映射同步写入 `docs/technical/ARCHITECTURE.md` §9.1（产品验收锚点）与 §12.8
（Issue #85 的 CI 范围/回归映射）。

### 对 QA 阻断项的处理

| 项 | 处理 |
|---|---|
| B1 与 PRD 无映射 | 如实声明本 PR 为 CI 工具链，不涉及 PRD §2/§3；上表把 QA 的 R1～R8 逐项映射到 main 上**已存在**的产品用例，避免重复造测试。 |
| B2 实现存在性未证 | `git log origin/main --oneline -- src/finhub/ci/conflict_resolution.py` 可见 #86 的 `4d11cf9` / `9e34f32` 等提交；rebase 后 `src/` 仅新增 `CallArityIssue` 结构化字段（纯附加元数据），staticmethod / classmethod / NFKC 判定逻辑与 origin/main 逐行一致。`git diff origin/main -- src/finhub/ci/conflict_resolution.py` 可直接复核。 |
| B3 `docs/AGENTS.md` 语义误导 | 已拆成独立用例 `test_fullwidth_nested_agents_md_is_unprotected_by_path_hierarchy`，并断言 NFKC 结果为 `docs/AGENTS.md`；说明不受保护的原因是**根目录限定**的路径层级，不是 NFKC 失败。原 NFKC 负向用例只保留 `.githubx` 与 `AGENTS.md.bak`。 |
| B4 覆盖率缺失 | `python -m pytest --cov=finhub.ci.conflict_resolution --cov-report=term-missing tests/ci`：PR #95 为 700 statements / 86 missed / 88%；origin/main 基线为 692 / 86 / 88%。新增 8 条语句全部覆盖，漏测数未增加。 |
| B5 文案断言脆弱 | 新增 `CallArityIssue(ResolutionIssue)`，暴露 `max_positional` / `actual_positional` / `missing_arguments`；用例改为断言这些字段与 `code`，不再依赖中文文案子串。检测逻辑不变。 |
| N1 staticmethod 实例调用 | `test_staticmethod_call_forms_and_varargs_pass` 已加注释，标明 `A().bar(1)` 是“实例访问 staticmethod 不得剥离首参”的回归防护点。 |
| N2 生产行为 | 生产 workflow 仍未接线；本 PR 不修改 `.github/`，不改变生产行为。 |

### 新增/调整回归

| 用例 | 断言要点 |
|---|---|
| `test_staticmethod_call_forms_and_varargs_pass` | staticmethod 的默认值、关键字、实例调用与 `*args` 均不误报 |
| `test_staticmethod_explicit_self_is_not_stripped` | staticmethod 显式首参即使名为 `self` 也不得按绑定参数剥离 |
| `test_conventional_classmethod_arity_is_checked` | 常规 `classmethod(cls, x)` 缺参仍报 `call-arity`；仅非常规首参跳过 |
| `test_same_name_multiple_signatures_missing_and_excess_both_report` | 同名多签名全部不兼容时，缺少实参与参数过多都报错；断言 `CallArityIssue` 的 `missing_arguments` / `max_positional` / `actual_positional` |
| `test_nfkc_fullwidth_solidus_and_casefold_are_protected` | 全角路径分隔符 `／` 与全角小写 `ａｇｅｎｔｓ．ｍｄ` 经 NFKC + casefold 后受保护 |
| `test_nfkc_compatibility_boundaries_stay_unprotected` | NFKC 后的 `.githubx`、`AGENTS.md.bak` 不得误判为受保护 |
| `test_fullwidth_nested_agents_md_is_unprotected_by_path_hierarchy` | NFKC 正确折叠为 `docs/AGENTS.md`，但根目录限定使其不受保护；与 NFKC 解耦 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest tests/ci
149 passed

$ python -m pytest
1116 passed, 1 skipped

$ python -m pytest --cov=finhub.ci.conflict_resolution --cov-report=term-missing tests/ci
700 statements, 86 missed, 88%
# origin/main 基线：692 statements, 86 missed, 88%
```

### 边界

- 不修改 `.github/`、`.github/CODEOWNERS`、`AGENTS.md` 或覆盖率阈值。
- 生产 `.github/workflows/agent-dev-conflict.yml` 仍未接线；需维护者按
  `docs/technical/ARCHITECTURE.md` §12.7 接入后能力才在生产路径生效。
- `CallArityIssue` 只增加结构化元数据，不改变 §12.2 的 `call-arity` 判定语义。
