# QA Summary

> 由测试架构师 / 返工开发按 PR 归档。仅记录可复现的离线验证结果，不代替 GitHub Checks。

## 产品功能验收

对应 PRD §2 的四个产品模块（screener / grid+backtest / track+overlap / ops）。

**本 PR 不涉及产品功能**：PR #41 只返工 CI 辅助脚本（PR 合并后关闭关联 Issue），
没有修改 `api/`、`services/`、`core/`、`sources/`、`parsing/`、`db/`、`web/`，
因此本 PR 的 PRD 功能 AC 覆盖率为 0，这是范围声明而非漏做。产品功能验收结论仍以
既有 PR / 测试为准，不在本文件用 CI 脚本内容混淆。

## 工程基建

### PR #41 — `fix(ci): rework linked-issue closing per PR #38 QA`

**结论**：PR #38 的关联 Issue 解析与 `gh` 编排已抽为可单测模块，P0-2/P1-1/P1-2/P2-2
修复并有回归测试。PR #41 按 QA 打回意见补齐 P0-A、P1-B、P1-C、P2-D 与覆盖率口径：

- **P0-A**：工作流 P0-1 测试改为 `xfail(strict=True)`，维护者意外修复后 XPASS
  会让 CI 报警，不会出现“未修复/已修复都显示绿色”。
- **P1-B**：`isPullRequest` 字段缺失/类型异常时不再默认 `false`，而是 WARN 并拒绝关闭。
- **P1-C**：未闭合代码围栏仍按设计吞掉其后内容，但会输出 WARN，提示可能漏关。
- **P2-D**：超过 18 位的 Issue 编号直接忽略，超长分支名/正文不会让 `int` 转换崩溃。
- **覆盖率**：`scripts/close_linked_issues.py` 的 `main(sys.argv[1:])` 与
  `sys.path` 引导分支已由集成测试覆盖；`stderr=""` 兜底分支也已覆盖。

### 测试文件清单

| 文件 | 类型 | 覆盖点 |
|---|---|---|
| `tests/unit/test_close_linked_issues.py` | 单元 | 分支名锚定、关键字/大小写/冒号、多 Issue、前导零、`(#38)` 不候选、代码块/行内代码忽略、未闭合围栏 WARN/吞尾、超长编号忽略、数值排序、not-found 分类、JSON 解析、`isPullRequest` 缺失/非布尔为未知 |
| `tests/integration/test_gh_issue_close.py` | 集成（mock `subprocess.run`） | `isPullRequest=true` 不 close、字段缺失 WARN 且不 close、`state=CLOSED` 跳过、404 跳过、限流/鉴权退出 1、`stderr=""` 兜底、关闭失败不中断后续、标签移除失败仅告警、非法 JSON、`gh` 缺失、`PR_NUM` 缺失、未闭合围栏 WARN、脚本包装 re-export/`__main__`/`sys.path` 引导 |
| `tests/frontend/test_workflow_yaml.py` | 静态 | 工作流触发条件、`issues: write`、P0-1 actor 门禁（受保护文件，`xfail(strict=True)`） |

### 覆盖率（仅新增 CI 代码，`coverage run --branch`）

```text
Name                                   Stmts   Miss Branch BrPart  Cover   Missing
----------------------------------------------------------------------------------
scripts/close_linked_issues.py            11      0      4      0   100%
src/finhub/ci/__init__.py                  3      0      0      0   100%
src/finhub/ci/close_linked_issues.py     144      0     46      0   100%
----------------------------------------------------------------------------------
TOTAL                                    158      0     50      0   100%
```

命令：`coverage run --branch --source=src/finhub/ci,scripts -m pytest -q
tests/unit/test_close_linked_issues.py tests/integration/test_gh_issue_close.py`。
QA 门槛（新增脚本 line ≥ 90%、branch ≥ 80%）已满足。

### 行为口径

- 候选来源只有分支名 `(?:^|/)issue-<id>` 与 `closes/fixes/resolves #N`；
  squash-merge 标题的 `(#38)` 不进入候选，`isPullRequest=true` 二次兜底拒绝关闭。
- `gh issue view` 的 not-found 才跳过；限流/鉴权/网络/非法 JSON 都让退出码为 1。
- `isPullRequest` 字段缺失或不是布尔值 → 视为“未知”，输出 WARN 并拒绝关闭
  （安全默认值：不确定就不动），退出码保持 0，避免误关同编号 PR。
- 未闭合代码围栏 → 输出 `[WARN] 检测到未闭合代码围栏，已忽略其后内容`；
  围栏之后的 `Closes #N` 按设计仍不解析，需修复正文围栏。
- 单个 `gh issue close` 失败不阻断后续候选，最终统一退出 1。
- `gh issue edit --remove-label in-progress` 是尽力而为，失败只告警。
- 超过 18 位的编号（分支名或 `#N`）忽略；`sorted_candidates` 同样过滤，避免崩溃。

### 已知限制 / 待维护者动作

> 🔴 **P0-1（阻塞，未修复）**：`.github/workflows/close-linked-issues.yml` 仍含
> `github.actor == github.repository_owner`。协作者/机器人合并时 job 会被跳过，
> 关联 Issue 漏关。`.github/workflows/` 受保护，开发侧不得修改；测试已改为
> `xfail(strict=True)`，修复后 XPASS 会报警。需维护者删除该条件，或改用
> `github.event.pull_request.merged_by.login`。

1. **工作流尚未调用新脚本**：现有内联 Python 仍保留旧逻辑；维护者接线后
   `scripts/close_linked_issues.py` 的修复才会在生产生效。接线时需
   `actions/checkout` + `contents: read`。
2. **`gh` 版本**：`isPullRequest` 依赖较新的 GitHub CLI；字段缺失时脚本会 WARN
   并拒绝关闭（不会误关，但会漏关），建议 CI 固定/升级 `gh`（≥ 2.40）。
3. **产品 AC 不在本 PR 范围**：PR #41 是工程基建返工，不阻塞 PRD §2 产品验收；
   产品功能由后续 PR 按 AC 补齐。
