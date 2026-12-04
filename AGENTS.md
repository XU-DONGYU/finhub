# AGENTS.md — finhub 多 Agent 协作宪法

## 1. 仓库铁律
- 禁止直接向 `main` 分支 commit 或 push；所有改动必须通过 Pull Request。
- 每个 PR 只解决 1 个 GitHub Issue，且必须在描述中写明 `Closes #<id>`。
- 严禁在代码、测试或日志中硬编码任何 API Key、Token（如 iFinD/fuyao 凭证）或本地绝对路径。
- 禁止修改 `.github/workflows/`、`.github/CODEOWNERS` 或降低测试覆盖率阈值（仅限人类维护者审批）。
- 保持 `src/finhub/backtest5m/` 的独立性：只读本地 5m SQLite，禁止 import `core` / `services` / `sources` / `web`。

## 2. 构建与验证命令（提交 PR 前必跑）
- 安装/构建: `pip install -e ".[dev]"`（或 `make build`）
- 运行测试: `python -m pytest -q`（或 `make test`）
- 静态检查: `make lint`（字节码编译校验 `python -m compileall -q src tests`）

## 3. 文档同步契约（Docs-as-Code）
- 修改 `src/finhub/` 下的对外 CLI / API / 前端界面行为时，必须同步更新 `docs/product/USER_GUIDE.md`（若 PR 带 `user-facing` 标签，CI 将强制校验 `docs/product/` 变更）。
- 修改 `src/finhub/` 下的模块架构、接口签名、指标口径或部署参数时，必须同步更新 `docs/technical/ARCHITECTURE.md`、`docs/technical/API_SPEC.md` 或 `docs/technical/METRIC-SOURCES.md`（CI 强制校验 `src/` 变更必伴随 `docs/technical/` 更新）。
- 发布前由测试与安全 Agent 归档 `docs/reports/qa-summary.md` 与 `docs/reports/security-audit.md`。

## 4. 5 类 Agent 角色边界与执行载体
启动前请先加载 `.agents/prompts/` 中对应角色的专属提示词：
1. `pm.md`（产品经理，**Cursor 本地接管**）：在 `wt-pm` 中只写 `docs/product/` 与 GitHub Issues，禁止改 `src/` 或 `tests/`。
2. `dev.md`（开发，**GitHub Actions + DeepSeek**）：按 `ready-for-dev` Issue 独立分支 `feat/issue-<id>` 工作，写 `src/` 与 `docs/technical/`。
3. `qa-architect.md`（测试架构，**GitHub Actions + DeepSeek**）：随 PR 异步触发，写 `tests/` 与 `docs/reports/qa-summary.md`，审查 PR 验收覆盖。
4. `security.md`（安全审计，**Cursor 本地接管**）：在 `wt-security` 中只读源码 + 写 `docs/reports/security-audit.md` + 阻塞高危 PR。
5. `virtual-user.md`（虚拟用户，**GitHub Actions + DeepSeek**）：**严禁读取 `src/` 或技术手册**，仅凭 `docs/product/USER_GUIDE.md` 黑盒试用并提交 `user-feedback` Issue。
