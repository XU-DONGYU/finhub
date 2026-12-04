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

## PR #50 — `fix(ops): adapt autodeploy to src/ layout`

**结论**：QA Request Changes 中的 P0-1/P0-2/P0-3、P1-4/P1-5/P1-6、P2-7 已修复，
新增 15 个离线回归用例覆盖部署脚本故障模式；全量 `pytest` 通过。

### 修复对照

| QA 项 | 修复 |
|---|---|
| P0-1 回滚 `git reset` 失败仍同步单元/重启 | `auto-deploy.sh` 仅在 `git reset --hard "$CUR"` 成功分支内执行 `sync_units` + 重启；失败只记录人工介入 |
| P0-2 `|| true` 吞掉 web root 预检错误 | 区分 Python 缺失（warn 后跳过）与 env 加载/配置读取失败（`FAILED=1`，不执行前向重启）；旧路径缺 `index.html` 同样失败 |
| P0-3 `pull-deploy.sh` / `deploy-remote.ps1` 单元无回滚 | 覆盖前备份旧单元，重启失败时恢复旧单元 + `daemon-reload` + 重启旧代码；`systemctl is-active` 失败也恢复 |
| P1-4 `sync_units` 无测试 | 覆盖目标缺失/相同/不同/无单元/`daemon-reload` 失败；`daemon-reload` 失败改为阻塞重启并回滚 |
| P1-5 备份排除规则无测试 | 临时仓库构造 `.git/.venv/data/backup/__pycache__/*.pyc/*.egg-info`，解包断言不泄漏且源码/单元/pyproject 存在 |
| P1-6 安装清单硬编码 | `install-autodeploy.sh` 改用与 `sync_units` 相同的 `deploy/*.service|*.timer` glob；保留 autodeploy 必需单元检查 |
| P2-7 PowerShell 编码 | `deploy-remote.ps1` 恢复 UTF-8 with BOM，用法改为 Windows PowerShell 5.1 可执行的 `powershell -NoProfile -ExecutionPolicy Bypass -File`，并注明 PowerShell 7+ 兼容；CRLF here-string 在传给 Linux bash 前归一化为 LF |
| 文档 | `docs/technical/DEPLOYMENT.md` 增加预检/单元同步失败语义与 `tests/deploy/` 测试策略 |

### 测试文件清单

| 文件 | 用例数 | 覆盖点 |
|---|---:|---|
| `tests/deploy/test_sync_units.py` | 5 | 单元缺失/相同/不同/无单元、`daemon-reload` 失败 |
| `tests/deploy/test_backup_excludes.py` | 1 | 整仓备份排除 VCS/venv/运行期/缓存目录 |
| `tests/deploy/test_web_root_precheck.py` | 4 | 旧路径、env 语法错误、Python 执行失败、Python 缺失 |
| `tests/deploy/test_auto_deploy_rollback.py` | 1 | 回滚 reset 失败不同步单元、不重启 |
| `tests/deploy/test_remote_deploy_unit_rollback.py` | 2 | `pull-deploy.sh` 与 `deploy-remote.ps1` 远端 bash 模板的单元回滚 |
| `tests/deploy/test_unit_manifest_consistency.py` | 1 | 安装清单 == `deploy/*.service|*.timer` 实际文件 |
| `tests/deploy/test_ps1_encoding.py` | 1 | UTF-8 BOM、Windows PowerShell 5.1 用法、远端 bash payload LF 归一化 |
| 合计 | **15** | |

测试不依赖 root/网络/真实 `/etc/systemd/system`：每个用例在 `tmp_path` 建 git 仓库
（本地 bare remote），通过 `FINHUB_REPO` / `FINHUB_SYSTEMD_DIR` / `FINHUB_ENV_FILE` /
`FINHUB_AUTODEPLOY_LOCK` 重定向，并用 `PATH` 前置的 fake `systemctl` / `curl` / `sleep` /
`git` 记录调用。

### 运行结果

```text
$ bash tests/deploy/run-all.sh
...............                                                          [100%]
15 passed in 4.27s

$ python -m pytest -q
658 passed, 1 skipped, 1 warning in 14.36s
```

### 覆盖率说明

部署脚本是 shell，未接入 `coverage.py`；本轮以 15 个行为用例覆盖 QA 列出的 7 类故障模式，
其中备份/单元同步/web root 预检均直接执行真实脚本而非 mock 内部函数。

### 已知限制

1. Linux CI 不执行 Windows PowerShell 本体；`deploy-remote.ps1` 只做 BOM/用法静态断言，
   其远端 bash 模板被抽取后真实执行（含单元恢复）。
2. `pull-deploy.sh` 依赖服务器已有 `origin` 配置；测试用本地 bare remote 模拟。
3. 回滚仍只回滚代码与 systemd 单元，不回滚数据库。
