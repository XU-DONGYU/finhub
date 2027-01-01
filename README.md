# finhub

**A 股网格与量化研究一体化工作台** —— 网格标的筛选 / 单票网格参数与 5 分钟回测 / 掘金双层漏斗精测 / 全市场区间对比 / 主力追踪（ETF 申赎 + 龙虎榜）/ ETF 成分重叠与组合回测。

[![version](https://img.shields.io/github/v/release/XU-DONGYU/finhub?label=version&color=2563eb)](https://github.com/XU-DONGYU/finhub/releases/latest)
![backend](https://img.shields.io/badge/backend-FastAPI%20%7C%20SQLite%20WAL%20%7C%20C99-0f172a)
![frontend](https://img.shields.io/badge/frontend-React%2018%20%7C%20TypeScript%20%7C%20ECharts-0284c7)

线上入口：**<https://reversion.top/>**（应用层内置多用户登录与 RBAC 鉴权，不再依赖外部认证子请求；`/kb/` 知识库保留独立 `/kb/login` 登录门禁）。

## 界面实景

![3D 回归地形首页](docs/screenshots/home.png)

| 总览看板 | 网格筛选 |
|---|---|
| ![总览看板](docs/screenshots/overview.png) | ![网格筛选](docs/screenshots/screener.png) |

| 单票网格分析 | 5 分钟历史回测与费用拆解 |
|---|---|
| ![单票网格分析](docs/screenshots/grid.png) | ![5 分钟历史回测与费用拆解](docs/screenshots/backtest-plateau.png) |

| 全市场区间对比 Treemap | 主力追踪（ETF 申赎 + 龙虎榜） |
|---|---|
| ![全市场区间对比 Treemap](docs/screenshots/compare.png) | ![主力追踪](docs/screenshots/track.png) |

| ETF 成分重叠与组合回测 | 掘金双层漏斗与仿真看板 |
|---|---|
| ![ETF 成分重叠与组合回测](docs/screenshots/overlap.png) | ![掘金双层漏斗与仿真看板](docs/screenshots/juejin.png) |

<details>
<summary>内置多用户登录页（点击展开）</summary>

![内置多用户登录页](docs/screenshots/login.png)

</details>

## 核心架构与特性

- **后端**：FastAPI + SQLite（WAL）+ 原生 numpy 计算，位于 `src/finhub/` 的模块化单体（`runtime.py` 中立装配根，分层边界由 `tests/test_architecture_boundaries.py` 通过 AST 强制校验）。
  - **C99 原生扩展**（强制构建）：`core/_stats_c.c`（Wilder / ADF / Hurst / OU / ADX 筛选指标内核，无 GIL）与 `backtest5m/_engine_c.c`（zero-dict 切片仿真回测内核，无 GIL）。
  - **内置多用户认证与 RBAC**：`services/auth.py` + `api/routers/auth.py` + `db/user_repo.py`，采用 `scrypt` 密码哈希、SHA-256 会话 Cookie（`HttpOnly` / `SameSite=Lax` / HTTPS `Secure`）、CSRF 令牌校验与 `root` / `user` 角色隔离。
  - **运维与用户飞书通知隔离**：`daily-notify`（盘后简报）、`national-alert`（盘前国家队快讯）、`juejin-notify`（掘金周报）、`weekly-notify`（周报）；非 `root` 用户仅推送个人绑定 Webhook，绝不回退全局环境变量或泄露运维告警。
  - **实盘网格账本与核心业务模块**：`active_grid`（`core/active_grid.py` / `services/active_grid.py`）按用户严格隔离；`juejin` 双层漏斗与仿真挂机看板（`services/juejin_funnel.py` / `api/routers/juejin.py`）；`compare` 全市场区间对比 Treemap（`core/market_compare.py`）；`portfolio` 2~3 只 ETF 组合联合回测（`core/portfolio.py` / `services/portfolio.py`）。
  - **唯一指标口径**：`core/metrics_canonical.py` 统一跨页面年化波动、ATR%、涨跌幅计算，筛选 / 分析 / CSV 同源同单位。
  - **独立 5 分钟回测引擎**（`backtest5m/`）：只读本地 5m SQLite，不 import `core` / `services` / `sources` / `web`；严格对齐 A 股规则（T+1、佣金/印花税/最低佣金/过户费、一字板涨跌停、停牌、滑点、止损、动态移网、无未来函数）。
    - `optimizer.py`：optuna TPE 参数搜索（未装 optuna 自动退化为确定性网格），`/backtest5m/optimize`；参数高原支持 `sampler=auto/tpe/grid`。
    - `report.py`：绩效 HTML 报告，默认 `engine=builtin` 零依赖自包含渲染（生产禁用 `quantstats`），`/backtest5m/report`。
    - `tests/test_backtest5m_rules.py` + `scripts/crosscheck_rules.py`：A 股规则黄金用例（T+1 / 费用 / 印花税 / 涨跌停 / 滑点）。
  - **行情源降级链**：`sources/intraday.py`（BaoStock 长历史 → 东方财富最近约 31 个交易日 → 腾讯最近 320 根），主源异常自动降级。
- **前端**：源码位于 `frontend/`（React 18 + TypeScript + Vite + Tailwind CSS + ECharts + 本地字体），Vite 预构建离线静态产物输出至 `src/finhub/web/`（由 `.gitignore` 忽略、GitHub Actions Node 22 自动构建并推包部署，零外部 CDN、生产运行期无需 Node.js）。内置登录页、顶部用户菜单（飞书通知设置 / 修改密码）、仅 `root` 可见的 `/ops`（含用户管理面板）及日/夜主题切换；包含 **8 个**传统主导航入口 + `#/backtest` 兼容入口（共 **9 条**基础 Hash 路由），并新增 `#/`（3D 回归地形主页）与 `#/juejin`（掘金精测工作台）：`#/`、`#/overview`、`#/compare`、`#/screener`、`#/grid`、`#/backtest`、`#/track`、`#/overlap`、`#/juejin`、`#/ops`、`#/wiki`。
- **数据源**：腾讯行情（实时 / 日K）、fuyao（日K / 龙虎榜 / 快照）、iFinD quantapi（可选降级）、交易所与指数公司公开文件。
- **部署**：`/srv/finhub` + systemd `finhub.service` + 8 个定时任务 + Nginx 反代 `https://reversion.top/`（内置多用户登录与 RBAC）。

## 快速开始（开发）

```bash
cd finhub
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
(cd frontend && npm ci && npm run build)
.venv/bin/python -m finhub.cli initdb
.venv/bin/python -m finhub.cli serve --port 8200
# 打开 http://127.0.0.1:8200/
```

## 同步与运维命令

```bash
.venv/bin/python -m finhub.cli sync screen      # 增量日K → 重算筛选
.venv/bin/python -m finhub.cli sync track       # 增量份额/净值/权重 → 重建信号
.venv/bin/python -m finhub.cli sync overlap     # 指数权重 → 重建重叠矩阵
.venv/bin/python -m finhub.cli sync dragon      # 龙虎榜
.venv/bin/python -m finhub.cli sync all
.venv/bin/python -m finhub.cli backup
.venv/bin/python -m finhub.cli daily-notify     # 每日盘后简报推送（按用户隔离）
.venv/bin/python -m finhub.cli national-alert   # 盘前国家队异动快讯推送（按用户隔离）
.venv/bin/python -m finhub.cli juejin-funnel    # 周度掘金阶段一漏斗生成
.venv/bin/python -m finhub.cli juejin-notify --batch-id <id>
.venv/bin/python -m finhub.cli user list        # 多用户管理（list/create/upsert/set-password/set-active）
```

<details>
<summary>历史旧数据迁移命令（可选）</summary>

```bash
.venv/bin/python -m finhub.cli migrate \
  --screener-db /srv/grid-screener/data/grid_screener.db \
  --ashare-db /srv/ashare/state/ashare.db \
  --ashare-www /srv/ashare/www/ashare/data
```

</details>

## 配置与测试

- 环境变量模板见 [`deploy/finhub.env.example`](deploy/finhub.env.example)；生产放 `/etc/finhub/finhub.env`（`600`），密钥只从环境变量读取。
- 静态与回归测试：

```bash
.venv/bin/python -m pytest -q
```

## 架构 / API / 文档索引

- 产品与用户手册：[`PRD.md`](docs/product/PRD.md) · [`USER_GUIDE.md`](docs/product/USER_GUIDE.md) · [`ROADMAP.md`](docs/product/ROADMAP.md) · [`WIKI_SPEC.md`](docs/product/WIKI_SPEC.md)
- 系统架构与图解：[`ARCHITECTURE.md`](docs/technical/ARCHITECTURE.md) · [`ARCHITECTURE.svg`](docs/technical/ARCHITECTURE.svg)（重生成：`python scripts/gen_architecture.py`）· [`MODULE-ARCHITECTURE.md`](docs/technical/MODULE-ARCHITECTURE.md)（全景与 7 大模块内部下钻 Mermaid 图）
- 技术手册与契约：[`TECH-ARCHITECTURE.md`](docs/technical/TECH-ARCHITECTURE.md) · [`TECHNICAL-MANUAL.md`](docs/technical/TECHNICAL-MANUAL.md) · [`API_SPEC.md`](docs/technical/API_SPEC.md) · [`METRIC-SOURCES.md`](docs/technical/METRIC-SOURCES.md)
- 回测与部署规范：[`backtest5m.md`](docs/technical/backtest5m.md) · [`RQALPHA-CHECKLIST.md`](docs/technical/RQALPHA-CHECKLIST.md) · [`DEPLOYMENT.md`](docs/technical/DEPLOYMENT.md)
- 质量与安全报告：[`qa-summary.md`](docs/reports/qa-summary.md) · [`security-audit.md`](docs/reports/security-audit.md)
- 代码模块边界：`src/finhub/api` → `src/finhub/services` → `src/finhub/core` → `src/finhub/parsing` / `src/finhub/sources` → `src/finhub/db`。

## 免责声明

研究工具，不构成投资建议；历史回测不代表未来收益。
