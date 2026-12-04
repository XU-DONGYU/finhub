# QA Summary

> 由测试架构师 / 返工开发按 PR 归档。仅记录可复现的离线验证结果，不代替 GitHub Checks。

## PR #105 — `ci(vu): 虚拟用户改为每日定时+现实性与计算核验，并增强去重`（第 1/3 轮返工）

**结论**：在不修改 `.github/` 与 `AGENTS.md` 的前提下，把 QA 指出的「可测性」缺口
前移到 `src/`、`tests/` 与 `docs/technical/`：

- `backtest5m.service.run_single` 的 `summary` 现在回传本次实际生效的
  `asset / stamp_tax_rate / transfer_fee_pct / tick_size / t_plus / price_limit_pct /
  limit_locked_* / rounds`，A 股与 ETF 的费用、Tick、涨跌停口径可直接黑盒断言；
- `engine.run_backtest` 在一字板锁死时新增 `limit_locked_buys/sells`；跌停封死导致
  无法成交的买单同时计入 `skipped_buys`，不再出现「锁死 bar 有记录但跳过买单恒为 0」
  的假绿；
- 新增 `scripts/verify_realism.py`：对运行中服务执行 A 股/ETF 与空代码边界硬断言，
  失败以非 0 退出，替代只打印不校验的 `|| true` 模式；
- `.agents/scripts/virtual_user_runner.py` 相似度阈值 `0.55 → 0.90`，增加数值令牌护栏，
  已关闭 issue 仅在关闭后 7 天内参与去重。

### 受保护文件边界

`.github/workflows/virtual-user-loop.yml` 的「构造一字板仿真行情 + 硬断言 + 恢复
`GET /` 与 `server.log` tail」仍属于维护者审批范围，本轮**未修改**。对应能力已由
`scripts/verify_realism.py` 与 `tests/test_backtest5m_limit.py` 提供，维护者接线即可；
这不算降低门禁，而是把断言逻辑从不可单测的 YAML 内联代码抽成可离线回归的脚本。

### 新增/更新测试

| 文件 | 覆盖点 |
|---|---|
| `tests/test_backtest5m_fees.py` | 股票卖出印花税 `0.0005`、每边过户费 `0.001%`、ETF 均为 0、Tick `0.01/0.001`、`summary` 规则快照 |
| `tests/test_backtest5m_limit.py` | 涨停/跌停一字板；跌停封死买单计入 `limit_locked_buys` 与 `skipped_buys`；`run_single` 端到端 |
| `tests/test_backtest5m_selfconsistency.py` | 权益/已实现+未实现盈亏恒等式、`rounds <= min(buy,sell)`、零成交零收益、费用合计 |
| `tests/test_virtual_user_runner.py` | 正负收益、股票/ETF、不同数值不误杀；旧 closed 不参与；JSON 解析边界 |
| `tests/scripts/test_verify_realism.py` | 错误印花税/ETF 过户费/零成交高收益硬失败；A 股/ETF/空代码全通过 |

### 覆盖率（`coverage run --branch`，本轮全量 `pytest -q`）

```text
scripts/verify_realism.py                     140 stmts, 2 miss, line 98%, branch 97%
src/finhub/backtest5m/engine.py               362 stmts, 62 miss, line 82%
src/finhub/backtest5m/service.py              600 stmts, 136 miss, line 73%
.agents/scripts/virtual_user_runner.py        121 stmts, 65 miss, line 47%（网络/CLI main 未单测）
TOTAL                                        2630 stmts, 429 miss, line 81%, branch 81%
```

`scripts/verify_realism.py` 超过新增脚本 line ≥ 90% 门槛；`virtual_user_runner.py`
的低覆盖集中在 `_call_deepseek`/`main` 等网络与进程编排分支，本轮新增的去重纯函数
由 `tests/test_virtual_user_runner.py` 覆盖。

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

## `feat/issue-85` — Issue #85 后续回归加固

**结论**：Issue #85 已由合并的 PR #86（`ci/agent-dev-conflict`）关闭；本分支在
`git fetch origin main && git rebase origin/main` 后保留 #86 的实现，不重复改代码，
只补充 #86 未覆盖的边界回归，避免为“抢 Issue”而回退 main 上已有的
`**kwargs` fail-closed 修复。

### 新增回归

| 用例 | 断言要点 |
|---|---|
| `test_staticmethod_call_forms_and_varargs_pass` | staticmethod 的默认值、关键字、实例调用与 `*args` 均不误报 |
| `test_staticmethod_explicit_self_is_not_stripped` | staticmethod 显式首参即使名为 `self` 也不得按绑定参数剥离 |
| `test_conventional_classmethod_arity_is_checked` | 常规 `classmethod(cls, x)` 缺参仍报 `call-arity`；仅非常规首参跳过 |
| `test_same_name_multiple_signatures_missing_and_excess_both_report` | 同名多签名全部不兼容时，缺少实参与参数过多都报错 |
| `test_nfkc_fullwidth_solidus_and_casefold_are_protected` | 全角路径分隔符 `／` 与全角小写 `ａｇｅｎｔｓ．ｍｄ` 经 NFKC + casefold 后受保护 |
| `test_nfkc_compatibility_boundaries_stay_unprotected` | NFKC 后的 `.githubx`、`AGENTS.md.bak`、`docs/AGENTS.md` 不得误判为受保护 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest tests/ci
149 passed

$ python -m pytest
1086 passed, 1 skipped
```

### 边界

- 不修改 `.github/`、`.github/CODEOWNERS`、`AGENTS.md` 或覆盖率阈值。
- 生产 `.github/workflows/agent-dev-conflict.yml` 仍未接线；需维护者按
  `docs/technical/ARCHITECTURE.md` §12.7 接入后能力才在生产路径生效。

---

## PR #106 — `fix(pm): add behavioral issue-sizing linter for QA rework`

**结论**：PR #106 承接 PR #101 的第 1/3 轮 QA 打回意见。原先
`test_pm_prompt_issue_sizing_criteria_are_mechanically_checkable` 只断言提示词
文本里“出现过”判据，无法拦截 6 条 AC 或未映射 AC 的 Issue；本轮把判据落成
标准库纯函数 `finhub.pm.issue_lint::lint_issue_body`，并新增行为级单测。
提示词存在性断言保留，用于防止 `pm.md` 回退。

### QA 意见与修复映射

| QA 项 | 修复 | 行为级证据 |
|---|---|---|
| P1 仅字符串存在性断言 | 新增 `src/finhub/pm/issue_lint.py`；`lint_issue_body` 返回 `ok/reason/violations/codes`，一次返回全部不合格项 | `test_issue_lint_rejects_six_acs_and_requires_small_steps`、`test_issue_lint_rejects_acs_without_test_or_manual_mapping`、`test_issue_lint_reports_all_violations_in_one_pass` |
| P1 边界：恰好 5 条 / 6 条 / 无映射 | AC 解析支持 `-`、`1.`、`AC1:` 与缩进续行；只计最外层 AC | `test_issue_lint_accepts_exactly_five_mapped_acs`、`test_issue_lint_does_not_count_nested_mapping_as_extra_ac` |
| P1 「回归影响面」判据 | 小节缺失/为空/只写「无」均拒绝；`无（理由）` 通过 | `test_issue_lint_requires_regression_section_to_be_present_and_non_empty`、`test_issue_lint_requires_reason_when_regression_is_none` |
| P2 脆弱的旧文案否定断言 | 改为正则 `1\s*[-~到至]\s*2\s*个核心文件`，语义不变不再误判 | `test_pm_prompt_issue_sizing_criteria_are_mechanically_checkable` |
| P2 跨层测试清单 | 两个及以上 `src/finhub/{core,services,api,web}/` 路径或「涉及层」声明视为跨层；要求每层用例 + 新增用例落点 | `test_issue_lint_requires_test_list_for_cross_layer_changes`、`test_issue_lint_rejects_cross_layer_without_new_test_location`、`test_issue_lint_accepts_cross_layer_with_per_layer_and_new_test` |
| 大需求拆小步 | 超限 `ac-limit` 的 `reason` 明确要求拆成小步迭代 | `test_issue_lint_rejects_six_acs_and_requires_small_steps` |
| 文档同步 | `ARCHITECTURE.md` §13 记录 API、错误码、解析口径、CI 接线状态与测试锚点；`pm.md` 第 3 条写明可解析格式 | `test_technical_docs_document_pm_issue_lint_contract` |

> 完整测试锚点（含本节未逐条列出的边界用例）见 `docs/technical/ARCHITECTURE.md`
> §13.5；本节只列 QA 阻塞项的直接证据，避免两份文档各自维护一份用例清单。

### 覆盖率（判据维度）

| 判据 | 行为级覆盖 |
|---|---|
| AC ≤ 5 | ✅ 5 条通过 / 6 条拒绝 / 嵌套映射不重复计数 |
| 每条 AC 映射测试或人工步骤 | ✅ 无映射拒绝 / `人工：` 通过 |
| 跨层必列测试清单 | ✅ 缺清单拒绝 / 缺层拒绝（由逐层检查覆盖）/ 缺新增落点拒绝 / 完整通过 |
| 回归影响面存在且非空 | ✅ 缺失、空、仅「无」、`无（理由）` 四种边界 |
| 大需求拆小步 | ✅ 超限原因含「AC 上限」与「拆小步」 |
| 旧「1-2 个核心文件」移除 | ✅ 正则防回退，不依赖精确旧措辞 |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -q tests/test_pm_docs_contract.py
25 passed

$ python -m pytest -q
1134 tests collected，1 skipped，无 failed
```

### 边界与未接线项

- 本 PR 不修改 `.github/workflows/`、`.github/CODEOWNERS`、`AGENTS.md` 或覆盖率阈值。
- linter 已是可被 CI 调用的纯函数，但尚未接入生产 workflow；接线前由
  `tests/test_pm_docs_contract.py` 作为离线门禁，不宣称生产 Issue 已被强制拦截。
  接线方式见 `docs/technical/ARCHITECTURE.md` §13.4。
- `docs/product/USER_GUIDE.md` 无需更新：无用户可见 CLI/API/前端行为变更。

---

## PR #111 — `fix(pm): 修复 issue_lint 续行/跨层/「无」边界（PR #106 QA 返工）`

**结论**：PR #106 的 P1 漏检与 P2 边界已修复。空 AC 标题行不再被丢弃；跨层判定
不再扫描「回归影响面」，层标签与测试引用收紧到同一行；「无影响，无回归」不再
被当作有理由；`max_ac` 文案与参数一致。完整测试锚点见
`docs/technical/ARCHITECTURE.md` §13.5，本节只列阻塞项证据，避免双维护漂移。

### QA 意见与修复映射

| QA 项 | 修复 | 回归用例 |
|---|---|---|
| P1 空 AC 标题行漏计 | `- AC1:` 也计为 AC 起点，映射由缩进续行提供；空内容不再被正则丢弃 | `test_issue_lint_counts_ac_with_mapping_on_next_line` |
| P2 跨层扫描回归影响面 | 跨层判定先排除「回归影响面」小节，只看改动声明 | `test_issue_lint_does_not_treat_regression_section_as_cross_layer` |
| P2 「涉及层」口径 | 只认 `core/services/api/web/前端` token；业务模块名不触发跨层 | `test_issue_lint_detects_cross_layer_from_layer_declaration`、`test_issue_lint_ignores_layer_declaration_with_none`、`test_issue_lint_ignores_business_module_names_in_layer_declaration` |
| P2 跨层窗口串味 | 层标签与 `tests/...::test_...` 必须同一行；新增用例必须在测试清单小节内 | `test_issue_lint_does_not_borrow_test_ref_from_next_layer`、`test_issue_lint_requires_new_test_inside_test_list_section` |
| P2 「无」堆叠误放行 | 去标点后全部由「无 / 无影响 / 无回归 / 无风险」拼接而成才判缺理由 | `test_issue_lint_rejects_stacked_none_without_reason` |
| P2 `max_ac` 文案硬编码 | `ac-limit` reason 使用实际 `max_ac` | `test_issue_lint_reason_uses_effective_max_ac` |
| 补充边界 | 裸词 web/api 散文、围栏复选框、子标题归属 | `test_web_prose_plus_api_word_not_cross_layer`、`test_fenced_checkboxes_without_ac_heading_do_not_count`、`test_subheading_regression_not_counted_as_ac` |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -o addopts="" -q tests/test_pm_docs_contract.py
38 passed in 0.05s

$ python -m pytest -o addopts="" -q
1150 passed, 1 skipped, 1 warning in 16.44s
```

### 回归影响面

无：仅 Agent 工作流校验器与文档/测试，不涉及 `src/finhub/` 运行时依赖链、API 契约、
指标口径、前端行为或 PRD §2/§3 功能 AC。

---

## PR #113 — `fix(pm): 补齐 issue_lint 堆叠「无」/模块声明/测试锚点（PR #111 QA 返工）`

**结论**：PR #111 的 3 个阻塞项与 P3 建议已处理。`涉及模块` 明确不参与跨层判定
（方案 A）；堆叠「无」补 5 条拒绝 + 4 条放行参数化用例；续行映射用例同时断言
`ac-unmapped` 不出现；空 AC、层标签位置、三级标题、围栏复选框均有反证用例。
完整测试锚点见 `docs/technical/ARCHITECTURE.md` §13.5，本节只列阻塞项证据。

### QA 意见与修复映射

| QA 项 | 修复 | 回归用例 |
|---|---|---|
| P1 堆叠「无」缺反向用例 | 5 种纯堆叠拒绝 + 4 种「堆叠 + 理由」放行 | `test_issue_lint_rejects_all_stacked_none_variants`、`test_issue_lint_accepts_stacked_none_with_reason` |
| P1 续行映射掩盖回归 | 断言 `ac-unmapped not in codes`，证明 AC1 映射归属 | `test_issue_lint_counts_ac_with_mapping_on_next_line` |
| P2 「涉及模块」口径 | 方案 A：`涉及模块` 不参与跨层；只认涉及层/改动层/影响范围/影响文件 | `test_issue_lint_ignores_layer_tokens_in_module_declaration`、`test_issue_lint_ignores_business_module_names_in_layer_declaration` |
| 空 AC 无映射 | 空标题行 AC 仍判 `ac-unmapped` | `test_issue_lint_empty_ac_without_mapping_is_unmapped` |
| 层标签在测试路径后 | 判 `cross-layer-layer-missing` | `test_issue_lint_rejects_layer_label_after_test_path` |
| 三级标题 AC | `### 验收标准` 下仍识别 AC | `test_issue_lint_accepts_ac_under_level_three_heading` |
| 重复子串误删 | `_Section` 记录 start/end，跨层扫描用偏移切片 | 代码审查 + `test_issue_lint_does_not_treat_regression_section_as_cross_layer` |

### 验证结果

```text
$ python -m compileall -q src tests
(无输出，PASS)

$ python -m pytest -o addopts="" -q tests/test_pm_docs_contract.py
51 passed in 0.06s

$ python -m pytest -o addopts="" -q
1166 passed, 1 skipped, 1 warning in 16.45s
```

### 回归影响面

无：仅 Agent 工作流校验器与文档/测试，不涉及 `src/finhub/` 运行时依赖链、API 契约、
指标口径、前端行为或 PRD §2/§3 功能 AC。
