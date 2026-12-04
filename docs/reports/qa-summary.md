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

## PR #60 — `fix(backtest5m): options 空缓存时给出可复制的补数命令与路径示例`

**结论**：QA 第 1/3 轮打回的 3 个阻塞项（不可读语义不可测、只读无副作用断言不完整、
未验证 options 不触发 ensure）已全部修复；新增 7 个用例，`backtest5m/router.py` 全量
行覆盖率由 92% 提升到 94%，未修改门禁或覆盖率阈值。

### 返工处理

| QA 项 | 处理 |
|---|---|
| 问题 1：不可读态语义未固化 | 新增机器可读字段 `cache_status`：`ready` / `empty` / `missing` / `unreadable`；`missing` 与 `unreadable` 不再合并，`API_SPEC.md` 给出判定表并明确前端按字段而非 `message` 文本降级；两者继续共用 `cache_available=false` 兼容旧客户端 |
| 问题 2：无副作用断言不完整 | 新增可读空缓存 mtime/size 不变、不可读缓存字节不变两条用例，并额外断言不产生 `-journal`/`-wal`/`-shm` 旁路文件 |
| 问题 3：未验证 options 不触发 ensure | 新增 `test_options_never_calls_ensure`：猴子补丁替换 `ensure_router.ensure`，断言调用列表为空且缓存文件未创建 |
| 建议 1：文案断言过脆 | 改用「关键片段 + `router._ENSURE_EXAMPLE`」断言，避免测试与实现的空格/引号双写漂移 |
| 建议 2：前缀分支未测 | 参数化覆盖 error 已含「缓存不存在」、不含关键词、error 为空三种分支 |
| 建议 3：覆盖率 | 全量 `pytest --cov=finhub.backtest5m.router` 由 92% 升至 94%，见下表 |

### 测试文件清单

| 文件 | 用例数 | 覆盖点 |
|---|---:|---|
| `tests/test_backtest5m_no_cache.py` | 11 | missing/empty/unreadable/ready 状态、恢复文案、路径、只读无副作用、options 不调用 ensure、`_cache_error_message` 前缀分支、未缓存代码回显 |
| `tests/test_backtest5m_router.py` | 原有 | 正常缓存响应新增 `cache_status=ready` 断言 |

新增 7 个用例（4 个空态/副作用/ensure + 3 个前缀参数化），全量收集数 703 → 710。

### 覆盖率（`pytest --cov=finhub.backtest5m.router --cov-branch`，全量测试）

```text
改动前（PR #60 第 1 轮 HEAD）:
Name                              Stmts   Miss Branch BrPart  Cover
src/finhub/backtest5m/router.py     144     11     14      1    92%

返工后:
Name                              Stmts   Miss Branch BrPart  Cover
src/finhub/backtest5m/router.py     150      9     18      1    94%
```

新增的 `_cache_recovery_hint` / `_cache_error_message` / `_empty_codes_message` /
`_cache_state` 均被用例覆盖；剩余未覆盖行集中在既有 `plateau` / `optimize` / `report`
错误分支，不属于本 Issue 变更。覆盖率高于改动前基线，未降低阈值。

### 回归验证

```text
$ python -m compileall -q src tests
PASS

$ python -m pytest -q
710 collected, 709 passed, 1 skipped

$ python -m pytest -q tests/test_backtest5m_no_cache.py tests/test_backtest5m_router.py
20 passed
```

- `docs/technical/API_SPEC.md`、`docs/technical/backtest5m.md` 已同步 `cache_status` 契约。
- 未修改 `.github/workflows/`、`.github/CODEOWNERS`、`AGENTS.md` 或覆盖率阈值。
