# 开发 Agent 提交流程与冲突解决契约

> 适用对象：按 `.agents/prompts/dev.md` 工作的开发 Agent，以及审查返工 PR 的 QA。
> 可执行契约：`tests/unit/test_prompt_contract.py`。本文档记录 PR #67 第 1/3 轮
> 返工对 QA P0/P1/P2 的落地口径，不改变 `src/finhub/` 的运行时分层或接口。

## 1. 范围与不变式

- 本契约只约束「提交前 rebase / `CONFLICTING` 冲突解决 / 验证命令 / 边界用例」，
  不新增业务功能。
- 当前变更不修改 `src/finhub/`，因此**不改变**并发任务锁、`backtest5m` 5 分钟
  回测或数据源 429 退避的运行时基线；这些行为仍由现有测试锁定。
- 继续遵守模块分层：`api -> services -> core -> parsing/sources -> db`；
  `backtest5m/` 保持独立，不 import `core` / `services` / `sources` / `web`。
- 禁止修改 `.github/workflows/`、`.github/CODEOWNERS`、门禁规则或降低测试覆盖率阈值。

## 2. 提交 PR 前

```bash
git fetch origin main && git rebase origin/main
python -m compileall -q src tests
python -m pytest -q
```

若本次改动涉及 `backtest5m` 或 `sources`，还必须额外运行并发锁与 429 退避用例：

```bash
python -m pytest -q tests/integration/test_backtest5m_locks.py
python -m pytest -q tests/unit/test_backoff.py
```

QA 建议的 `tests/integration/test_backtest5m_concurrency.py` 已由 PR #63 落盘为
`tests/integration/test_backtest5m_locks.py`（实际文件名），本契约引用实际文件。
其中：

| 用例 | 覆盖点 |
|---|---|
| `tests/integration/test_backtest5m_locks.py::test_ensure_mutex_returns_400_with_chinese_message` | `ensure` 补数单任务锁被占用时返回 400，不并发补数 |
| `tests/integration/test_backtest5m_locks.py::test_plateau_and_optimize_share_lock_and_return_409` | `plateau` / `optimize` 共用 `_HEAVY_BACKTEST_LOCK`，重复请求返回 409 |
| `tests/unit/test_backoff.py::test_backoff_sequence_is_exponential_capped_and_jittered` | 客户端退避 `1→2→4→8→16→30s`，上限封顶 + 0~0.5s 抖动 |
| `tests/unit/test_backoff.py::test_retry_after_is_capped_and_jittered` | 429 响应优先遵守 `Retry-After`，封顶 30s 后叠加抖动 |

服务端 `sources/http.py` 的 429 退避仍由 `tests/test_sources_http.py` 锁定；
`utils/retry.py` 是客户端/脚本批量调用工具，两者互不替代。

提交前还要确认 A 股边界用例通过：

```bash
python -m pytest -q tests/test_backtest5m_rules.py
```

该文件覆盖一字板涨跌停、T+1、停牌（`volume<=0`）、双边滑点、破网止损与
止损清仓边界。若改动涉及 `backtest5m`，不得只跑全量 `pytest -q` 而不确认这些
夹具仍然通过。

PR 正文必须：

1. 写明 `Closes #<id>`（一个 PR 只解决一个 Issue）；
2. 勾选文档同步检查项；修改 `src/` 时必须同步 `docs/technical/`；
3. 写明本次运行过的验证命令与结果。

## 3. `CONFLICTING` 冲突解决契约

当 PR 处于 `CONFLICTING` 时，在对应分支上执行：

```bash
git fetch origin main && git rebase origin/main
```

解决冲突时必须**保留双方有效改动**，禁止用 `git checkout --ours` / `--theirs`
整文件覆盖，也禁止用 `--force` 跳过验证。冲突解决后的验收标准：

| 检查 | 命令/断言 | 通过标准 |
|---|---|---|
| 无未合并文件 | `git diff --name-only --diff-filter=U` | 输出为空 |
| 无空白/补丁格式问题 | `git diff --check` | 输出为空 |
| 无冲突标记 | 对冲突文件检查 `^(<<<<<<<\|=======\|>>>>>>>)` | 匹配数为 0 |
| 双方改动都在 | `git diff` / `git show` / 样例 diff 断言 | 双方非冲突改动均保留，不整段覆盖 |
| 可编译 | `python -m compileall -q src tests` | 退出码 0 |
| 测试通过 | `python -m pytest -q` | 全绿 |
| 并发/限流回归 | 改动涉及 `backtest5m` / `sources` 时跑第 2 节两条命令 | 全绿 |

可执行样例在 `tests/unit/test_prompt_contract.py::test_rebase_conflict_resolution_keeps_both_sides`：
临时仓库同时修改 `rules.md` 的共享行，feature 侧新增 `feature-only`、main 侧新增
`main-only`；解决结果必须同时包含 `shared: main + feature`、`main-only` 与
`feature-only`，并断言无未合并文件、无冲突标记、工作区干净。该样例把「保留双方
有效改动」从口号变成可复跑的 diff 断言。

## 4. `--force-with-lease` 失败回滚路径

`git push --force-with-lease` 只允许用于**自己的** `feat/issue-<id>` 分支，
且必须发生在 rebase 与全部验证通过之后。禁止对 `main` 或他人分支使用。

| 失败场景 | 处理 |
|---|---|
| lease 过期/远端已前进 | 重新 `git fetch origin main && git rebase origin/main`，重跑第 2/3 节全部验证，再尝试推送；仍失败则停止并保留本地分支 |
| rebase 冲突无法安全合并 | `git rebase --abort`，保留本地分支与冲突文件清单，向 PR 报告，**不推送** |
| 验证失败 | 不推送；修复后重跑，或中止并保留本地分支 |
| hook / 权限 / 网络拒绝 | 停止，不重试 force，不覆盖远端 |

任何情况下都不得改用 `git push --force`，也不得为了推送而覆盖他人在冲突文件中的
有效改动。

> 边界说明：`src/finhub/ci/rework_push.py` 是 CI 自动返工编排，rebase 的是
> `origin/<head_ref>`，只允许 fast-forward 推送；本契约的 `--force-with-lease`
> 针对开发者本人 `feat/issue-<id>` 分支 rebase `origin/main` 后的历史重写。
> 两者场景不同，不能互相替代，也不改变 §11 的非 force 约束。

## 5. QA 意见映射

| QA 条目 | 落地位置 | 可验证方式 |
|---|---|---|
| P0 缺少 `Closes #<id>` | `.agents/prompts/dev.md` 第 3 条；PR 正文 | 静态断言 `Closes #<id>`；PR 模板关联 Issue |
| P0 冲突解决不可验证 | `.agents/prompts/dev.md` 第 4 条；本文档 §3 | `test_rebase_conflict_resolution_keeps_both_sides` 真实 rebase 冲突样例 |
| P0 force-with-lease 无回滚 | `.agents/prompts/dev.md` 第 4 条；本文档 §4 | 静态断言 lease/停止/禁止 `--force` 条款 |
| P1 并发与 429 退避缺口 | `.agents/prompts/dev.md` 第 3、4 条；本文档 §2 | 点名 `test_backtest5m_locks.py`、`test_backoff.py` 且测试文件存在 |
| P2 边界用例未纳入 | `.agents/prompts/dev.md` 第 3 条；本文档 §2 | 静态断言一字板 / T+1 / 停牌 / 滑点 / 止损关键字 |

## 6. 维护说明

- 修改 `.agents/prompts/dev.md` 的流程条款时，必须同步更新本文档与
  `tests/unit/test_prompt_contract.py`，否则静态契约测试会失败。
- 本文档不替代 `docs/technical/ARCHITECTURE.md` 的模块分层说明；涉及接口签名、
  指标口径或部署参数时，仍按仓库宪法更新对应技术文档。
- 本契约不修改任何 workflow；`.github/` 的变更仍只允许人类维护者审批。
