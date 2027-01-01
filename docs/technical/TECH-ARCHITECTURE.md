# finhub 技术架构导读

> 面向：第一次接触本项目的开发者 / 需要维护或扩展的人。
> 目标：一份文档讲清「它由哪些层组成、数据怎么流、用了哪些开源项目与外部接口、
> 以及出现的专有名词是什么意思」。
>
> 配套阅读：[MODULE-ARCHITECTURE.md](MODULE-ARCHITECTURE.md)（全局与 7 大模块下钻架构图）、
> [ARCHITECTURE.md](ARCHITECTURE.md)（设计模式与数据库细节）、
> [API_SPEC.md](API_SPEC.md)（接口契约）、[backtest5m.md](backtest5m.md)（5 分钟回测口径）、
> [DEPLOYMENT.md](DEPLOYMENT.md)（部署运维）、[RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)（规则对齐）。

---

## 0. 一分钟概览

**finhub**（当前 `v1.32.2`）是一个**模块化单体**的 A 股研究平台：把「网格标的筛选」「单票网格分析与回测」
「区间复盘（`compare`）」「主力追踪（ETF 申赎 + 龙虎榜）」「ETF 指数重叠与组合回测（`portfolio`）」
「掘金精测看板（`juejin`）」「实盘网格账本（`active_grid`）」整合进一个 FastAPI 应用，
并额外包含一个**完全独立的 5 分钟历史回测子系统**（`src/finhub/backtest5m/`，T+1、费用、涨跌停、滑点、移网、无未来函数）。

技术栈一句话：

> Python 3 · FastAPI + Pydantic v2 · SQLite(WAL) + 6 个领域 Repository · NumPy/pandas · 强制 C99 扩展（`core/_stats_c.c`、`backtest5m/_engine_c.c`）·
> React 18 + TypeScript + Vite + Tailwind CSS + ECharts 前端（`frontend/` 预构建离线静态产物至 `src/finhub/web/`，零 CDN）·
> 内置多用户认证（`scrypt` + SHA-256 会话 Cookie + RBAC + CSRF）与运维/用户飞书通知隔离 ·
> nginx TLS 反代 + systemd（业务单元统一 `User=ubuntu`）；5 分钟回测可选 optuna（TPE 参数搜索）与 quantstats（绩效报告），
> 规则校验用 RQAlpha（仅开发期，不进生产）。

设计原则（贯穿全项目）：

1. **计算可离线测试**：核心计算不依赖网络与数据库连接，夹具即可复现；
2. **依赖方向单向**：`frontend → api → services → core → parsing/sources → db`，由 `runtime.py` 中立装配根消除反向依赖，并由 `tests/test_architecture_boundaries.py` AST 守卫强制校验；
3. **失败可降级**：数据源有优先级链、超时、熔断与明确的空值语义；
4. **数据可追溯**：每次刷新写入 run/ledger，读路径只读「已激活」结果；
5. **不伪造数据**：取不到就报错或显示 `-`，不插值、不随机补造；
6. **多用户与运维严格隔离**：认证、实盘网格（`active_grid`）与个人飞书通知（`user_notify.py`）按用户隔离，运维接口与告警仅限 `root`。

---

## 1. 系统全貌

![finhub 架构图（代码分层视图）](ARCHITECTURE.png)

（矢量版：[ARCHITECTURE.svg](ARCHITECTURE.svg)；Mermaid 源码：[ARCHITECTURE.mmd](ARCHITECTURE.mmd)；
改模块后运行 `python scripts/gen_architecture.py` 重新生成。）

> 读图方式：**左列自上而下就是下面 §1.1 的 7 个代码层**（显示 → 接口 → 应用 → 核心 →
> 适配 → 解析 → 数据），三根斜线表示「外部数据源进入适配层」「backtest5m 只读数据层」
> 「backtest5m 的 router 挂载到接口层」。右列上部（外部数据源）与下部（nginx/systemd）
> 是运行支撑，**不是代码层**，所以不在 8 行分层表里。

### 1.1 分层职责

> 全局与 7 大模块内部下钻 Mermaid 图见 [MODULE-ARCHITECTURE.md](MODULE-ARCHITECTURE.md)。

| 图中位置 | 层 | 目录 | 职责 | 不做什么 |
|---|---|---|---|---|
| 左列第 1 层 | 显示层 | `frontend/` → `src/finhub/web/` | React 18 + TypeScript + Vite 预构建离线前端（8 个主导航入口 + `#/backtest` 兼容入口，共 9 条 Hash 路由语义，现已扩展 `#/` 主页、`#/compare` 区间复盘、`#/juejin` 掘金精测、`#/wiki` 百科；含内置登录页与用户菜单） | 不写业务公式、不拼 SQL |
| 左列第 2 层 | 接口层 | `src/finhub/api/` | FastAPI 11 组领域路由、Pydantic v2 契约、统一安全中间件（Session/RBAC/CSRF/CSP/GZip/静态缓存） | 不写 SQL、不做计算、不互引路由、不直连 `repos.<attr>` |
| 装配中枢 | 中立装配根 | `src/finhub/runtime.py` | DB / Repos / HTTP / Registry / Cache 运行态单例装配，供 `api`、`cli`、`services` 共用 | 不含业务规则 |
| 左列第 3 层 | 应用层 | `src/finhub/services/` | 用例编排：认证（`auth.py`）、通知隔离（`user_notify.py`）、行情、筛选、分析、追踪门面拆解、组合、掘金漏斗、5m 补数、实盘网格、任务、运维 | 不反向依赖 `api` |
| 左列第 4 层 | 核心层 | `src/finhub/core/` | 纯计算 + 强制 C99 扩展 `_stats_c.c`（Wilder/ADF/Hurst/OU/ADX）：指标、网格、筛选、可转债、ETF 申赎、重叠、组合、区间复盘、市场环境、实盘网格体检 | 不导入 FastAPI/requests/sqlite3（仅 `core/backtest.py` 单向委托 `backtest5m`） |
| 右列中部 | 独立子系统 | `src/finhub/backtest5m/` | 5 分钟回测 + 强制 C99 扩展 `_engine_c.c`、参数高原、TPE、报告 | 不 import `api/services/core/sources/parsing/db/web/migration/runtime` |
| 左列第 5 层 | 适配层 | `src/finhub/sources/` | 外部数据源协议与实现、重试/限速/熔断、5m provider 链、两所/天天基金/中证适配器 | 不写业务规则 |
| 左列第 6 层 | 解析层 | `src/finhub/parsing/` | HTTP/文件响应 → 规范化领域对象（`symbols.py`、`files.py` 等） | 不访问网络或 DB |
| 左列第 7 层 | 数据层 | `src/finhub/db/` | SQLite(WAL) 连接、幂等迁移、`schema.sql`、6 个领域 Repository（`market`/`screen`/`track`/`juejin`/`ops`/`user`）与 `Repos` 门面 | 不含业务判断 |
| 右列上部 | 支撑：外部数据源 | 第三方 HTTP/SDK | 腾讯、fuyao、iFinD、东财、BaoStock、交易所/中证/国证文件 | 不属于本仓库代码 |
| 右列下部 | 支撑：部署运行环境 | nginx / systemd / venv | TLS 反向代理（FinHub 直连内置鉴权；`/kb/` 保留 `/_kb_check`）、常驻服务与定时器（`User=ubuntu`） | 不是代码层 |

> 依赖方向由 `tests/test_architecture_boundaries.py` 通过 Python `ast` 静态扫描（含延迟导入与 `TYPE_CHECKING`）强制守卫。
> `src/finhub/models.py`、`src/finhub/units.py`、`src/finhub/core/etf_meta.py` 为零内部依赖叶子模块；
> `src/finhub/utils/retry.py` 为链外客户端退避工具，零 `finhub` 依赖。

### 1.2 请求数据流（运行时视角）

> 上图是**代码分层**（包与依赖）；本节是**运行时数据流**（一次请求经过谁）。
> 两者不是一张图：例如 nginx/systemd 只在运行时出现，`parsing` 只在代码分层里单列。

```mermaid
flowchart LR
  U[浏览器 reversion.top] --> N[nginx: TLS + 限流 + 反代]
  N --> MW[FastAPI security_middleware: Session/RBAC/CSRF]
  MW --> A[11 组领域路由 /api/v1]
  MW --> RT[runtime.py 单例装配根]
  A --> SV[services 应用层 + user_notify 隔离]
  SV --> CO[core 纯计算 + _stats_c.c]
  SV --> SO[sources 适配层]
  SO --> PA[parsing 解析层]
  SO --> EXT[(腾讯 / fuyao / iFinD / 两所 / 中证)]
  SV --> DB[(SQLite finhub.db: 6 个领域 Repo)]
  SO --> IDB[(intraday.sqlite3)]
  A --> BT[backtest5m 子系统 + _engine_c.c]
  BT --> IDB
  BT --> OPT[optimizer: optuna TPE]
  BT --> REP[report: 内置 SVG/HTML / 可选 quantstats]
  MW --> WEB[src/finhub/web 离线静态产物]
```

关键点：

- **内置鉴权取代外置门禁**：FinHub 使用内置多用户 Session Cookie（SHA-256 存储）+ RBAC + CSRF，公网直连 `https://reversion.top/`；仅 `/kb/`（及 `/capture`、`/mcp`）保留 nginx `/_kb_check` 鉴权；
- **应用层不直接碰 HTTP**：所有外部请求都经过 `sources/http.py`（超时、有限重试、退避、脱敏日志）；
- **核心层可单测且 C99 加速**：`core/*` 不 import 网络/DB/FastAPI，统计热点通过 `core/_stats_c.c`（无 GIL）执行；
- **5m 子系统只读一个 SQLite**：不联网、不写库、不依赖其他包，仿真内核由 `backtest5m/_engine_c.c` 加速；
- **写路径与读路径分离**：筛选/追踪/掘金漏斗等长任务在独立 systemd 单元里跑，完成后原子切换「激活 run」。

---

## 2. 部署拓扑

### 2.1 公网入口

```text
浏览器 ──HTTPS──▶ nginx :443（https://reversion.top/）
                   ├─ FinHub 直连：鉴权由应用内置多用户 Session + RBAC + CSRF 负责（取代原 /_kb_check）
                   ├─ /kb/（及 /capture、/mcp）仍保留 auth_request /_kb_check 门禁
                   ├─ limit_req (10r/s, burst=30) / limit_conn (20) → 超限返回 429
                   ├─ proxy_pass http://127.0.0.1:8200/
                   └─ 超时：proxy_read/send_timeout = 600s（覆盖参数高原/TPE/报告）
```

应用只监听 `127.0.0.1:8200`，公网经 nginx TLS 终止后转发。仓库内的 `deploy/nginx-finhub.conf`
保留 `/hub/` 兼容片段供旧挂载方式复用，生产主站点由 `https://reversion.top/` 直接承接 FinHub。

### 2.2 进程与定时任务

业务与定时任务单元统一以 `User=ubuntu` 运行（仅 `finhub-autodeploy.service` 自动拉取部署单元使用 `User=root`）：

| 单元 | 触发 | 运行用户 | 作用 |
|---|---|---|---|
| `finhub.service` | 常驻 | `ubuntu` | uvicorn 单进程，`MemoryMax=700M` |
| `finhub-screen.timer` | 交易日 16:52（随机延迟 ≤2 分钟） | `ubuntu` | 回填日 K → 重算四类资产筛选 |
| `finhub-daily-notify.timer` | 交易日 17:10（随机延迟 ≤60 秒） | `ubuntu` | 按用户分流推送《盘后决策简报》（含运维告警隔离） |
| `finhub-juejin-funnel.timer` | 每周五 17:30（随机延迟 ≤2 分钟） | `ubuntu` | 掘金阶段一 60 日 5m 粗筛并生成周度任务单 |
| `finhub-dragon.timer` | 交易日 19:30 | `ubuntu` | 龙虎榜（全部/机构/游资） |
| `finhub-track.timer` | 周二至周六 08:45 | `ubuntu` | ETF 份额/净值/权重 → 申赎信号与重叠 |
| `finhub-national-alert.timer` | 周二至周六 08:55（随机延迟 ≤60 秒） | `ubuntu` | 盘前国家队异动快讯（仅触发时发送） |
| `finhub-universe.timer` | 每周日 04:15（随机延迟 ≤60 秒） | `ubuntu` | 标的目录同步（A股/ETF） |
| `finhub-backup.timer` | 每天 03:40 | `ubuntu` | SQLite 备份，保留最近 `FINHUB_BACKUP_KEEP` 份（默认 7，生产设 3） |
| `finhub-autodeploy.timer` | 每约 60 秒轮询 | `root` | 自动检测 GitHub 更新并执行部署/冒烟 |

### 2.3 数据与日志位置（生产）

| 路径 | 内容 | 体量（实测） |
|---|---|---|
| `/srv/finhub/data/finhub.db` | 业务主库（WAL）：行情、筛选、ETF、龙虎榜、任务、源状态 | 约 953 MB |
| `/srv/finhub/data/intraday.sqlite3` | 5 分钟 + 日线缓存（供 5m 回测） | 约 52 MB |
| `/srv/finhub/data/reports/` | 绩效 HTML 报告 | 每份 50–400 KB |
| `/srv/finhub/backup/` | 数据库备份 + 代码回滚包（`code-<时间戳>.tgz`） | 自动清理/按需 |
| `journalctl -u finhub*` | 服务与任务日志 | — |

### 2.4 运行时版本（2026-11 实测）

| 组件 | 本地开发机 | 云服务器 |
|---|---|---|
| Python | 3.11.4 | **3.14.4** |
| FastAPI / Starlette / Pydantic / Uvicorn | 0.136.3 / 1.1.0 / 2.13.4 / 0.47.0 | 0.165.0 / 1.10.0 / 2.14.4 / 0.54.0 |
| NumPy / pandas | 1.26.4 / 3.0.6 | 2.5.5 / 3.1.1 |
| quantstats / optuna | 0.0.86 / 5.1.0 | 0.0.86 / 5.1.0 |
| BaoStock | 未安装（测试离线） | 0.9.4 |
| RQAlpha | 6.5.0（仅规则对齐用） | 未安装（脚本自动 SKIP） |

> 新增后端模块已用服务器 Python 3.14 解释器做过导入验证；本地 3.11 与服务器 3.14 的
> 测试/冒烟分别通过。

---

## 3. 后端模块详解（`src/finhub/`）

### 3.1 `api/` 接口层与安全门禁

- `app.py`：创建 FastAPI、注册路由、静态资源挂载、统一安全中间件 `security_middleware`：
  - **多用户认证（内置）**：除公开白名单（`/`、`/static`、`/api/v1/health`、`/api/v1/csrf`、`/api/v1/auth/me|login|logout`、`/api/v1/juejin/worker/*` Bearer Token 接口）外，均校验 Session Cookie（服务端仅保存 SHA-256 哈希）；
  - **RBAC 角色门禁**：`/api/v1/ops/*` 与 `/api/v1/auth/users*` 强制 `role == 'root'`，普通用户返回 `403 FORBIDDEN`；
  - **CSRF**：写请求路径属 `/api/v1/ops`、`/api/v1/my-grids`、`/api/v1/auth` 时校验 `X-CSRF-Token` 与同源；
  - **CSP**：`default-src 'self'`，无外链脚本/字体；`frame-ancestors 'none'`；
  - **GZip**：响应 >800B 压缩；
  - **缓存策略**：`/api/*` 一律 `no-store`；`/static/*` 强制 revalidate；
  - **中文校验错误映射**：`RequestValidationError` 经 `_FIELD_LABELS` 转为可读中文提示，不透出 pydantic 原文或堆栈。
- **11 组领域路由**（`api/routers/`）：`overview`、`screener`、`grid`、`backtest`、`track`、`overlap`、`portfolio`、`juejin`、`active_grid`、`auth`、`ops`（另由 `app.py` 直接挂载 `backtest5m.router`）；路由之间禁止互引，且禁止直接访问 `repos.<attr>`；
- `schemas.py`：Pydantic v2 请求/响应模型（字段上限、枚举约束）；
- `deps.py` / `helpers.py`：适配器转发至 `runtime.py`（中立装配根），提供 `get_current_user`、`require_root_user`、`actor_label` 与统一响应信封。

### 3.2 `services/` 应用层

| 模块 | 作用 |
|---|---|
| `auth.py` | 内置多用户认证：`scrypt` 随机盐密码哈希、SHA-256 会话 Token、防爆破登录限流、RBAC 与角色护栏 |
| `user_notify.py` | 运维与用户飞书通知隔离：按用户路由派发，绑定存 `user_notify_setting`；非 `root` 绝不回退环境变量 Webhook，也不接收运维告警/Worker 状态 |
| `daily_brief.py` | 盘后《网格决策简报》（`include_ops_alerts` 控制运维告警仅发 `root`）与盘前国家队快讯 |
| `notify.py` | 周报摘要、飞书卡片与 Webhook SSRF/官方域名校验、URL 脱敏 |
| `active_grid.py` | 实盘网格账本（`active_grid`）CRUD 与行情水位体检，严格按 `user_id` 隔离 |
| `juejin_funnel.py` | 掘金阶段一 60d 5m 粗筛、Worker 批次派发与报告推送（`root` 完整版 / 普通用户脱敏版） |
| `intraday_ensure.py` | 5 分钟缓存按需补数（Singleflight、排队与冷却降级） |
| `portfolio.py` | 2~3 只低重叠 ETF 组合联合回测与重叠诊断编排 |
| `regime.py` | 市场环境判定（20 日区间强弱 + 5 日国家队资金流，300s TTL） |
| `sync.py` | 全量增量同步管线（日 K / 标的池 / 真实成交额回补） |
| `screening.py` | 全市场筛选：硬过滤 + 打分 + 网格建议 + 原子切换 `active_run` |
| `analysis.py` | 单票分析：重读 `bar_daily`，组装指标、扫参热力图与 `metric_sources` |
| `market.py` | 实时快照、行情服务、区间对比缓存（`compare`） |
| `tracking.py`（门面） | 拆解为 `tracking_etf.py`（ETF 份额/净值/资金流）、`tracking_overlap.py`（指数权重/重叠矩阵）、`tracking_dragon.py`（龙虎榜三榜）、`tracking_main_force.py`（四大主力驾驶舱融合） |
| `jobs.py` / `ops.py` / `backup.py` | 后台子进程任务状态机、健康检查、CSRF 签发、审计与 SQLite 备份轮转 |
| `cache.py` | 进程内 TTL 缓存（行情快照 / K 线 / 区间对比） |

### 3.3 `core/` 核心计算层（零外部 I/O）

| 模块 | 内容 |
|---|---|
| `_stats_c.c`（强制 C99 扩展） | Wilder 平滑、ADF、Hurst、OU 半衰期、ADX 等统计热点（`setup.py` 以 `-O3 -std=c99 -ffp-contract=off` 编译，无 GIL） |
| `indicators_stats.py` / `indicators_vol.py` | 波动率、ATR、ADF、Hurst、ADX、分位通道、斜率、涨跌停占比（委托 `_stats_c`） |
| `metrics_canonical.py` | **跨页面唯一指标口径**（年化波动、ATR%、涨跌幅、单位换算） |
| `etf_meta.py` | 零内部依赖叶子模块：宽基 ETF 静态元数据 |
| `grid_engine.py` / `backtest.py` | 网格设计与日线回测（`core/backtest.py` 是 `core/` 内唯一允许单向委托 `backtest5m.engine` 的桥接） |
| `portfolio.py` | 多腿公共交易日对齐、联合净值、Sharpe/Calmar 与相关性 |
| `screen_rules.py` / `screen_config.py` | 筛选硬规则、阈值、打分权重 |
| `cb_engine.py` | 可转债条款、债底、YTM、强赎进度、双低 |
| `market_compare.py` / `market_regime.py` | 区间对比（`compare`）涨跌分位/市值加权，与市场环境判定 |
| `etf_flow.py` / `main_force.py` | ETF 份额变化、z 值、P99、L1/L2 申赎信号与四大主力归因 |
| `overlap.py` | Σmin、覆盖率、Jaccard、矩阵、行业分布 |
| `active_grid.py` / `risk.py` | 实盘网格水位/破网/最低佣金体检与单票风险提示 |

### 3.4 `parsing/` 与 `sources/` 数据接入层

- **协议**（`sources/base.py`）：`Quote` / `Bar` / `Instrument` / `MarketDataSource` / `TrackSource`；
- **HTTP 客户端**（`sources/http.py`）：超时、有限重试、指数退避、限速、日志脱敏；
- **能力链 + 熔断**（`sources/registry.py`）：按配置顺序尝试数据源，网络/5xx/限流才切换；
- 各适配器：`tencent.py`（实时快照、前复权日 K）、`fuyao.py`（同花顺金融数据 REST：日 K/快照/龙虎榜三榜/标的池）、`ifind.py`（iFinD quantapi，可选）、`csindex.py`（中证月末 `closeweight.xls`）、`track_feeds.py`（两所 ETF 份额、天天基金净值、国证权重）、`intraday.py`（5 分钟 provider 链：BaoStock → 东方财富 → 腾讯）；
- 纯解析层（`parsing/`）：`symbols.py`、`tencent.py`、`fuyao.py`、`ifind.py`、`files.py`（零网络、零 DB）。

### 3.5 `db/` 数据层（6 个领域 Repository）

- SQLite（WAL 模式）+ `schema.sql` 单一 DDL 来源（随 wheel/sdist 分发）+ `connection.py` 幂等迁移（`_ensure_active_grid_user_id`、`_ensure_notify_log_user_id`、`_migrate_multi_user`）；
- **6 个按领域拆分的 Repository**（由 `repositories.py::Repos` 门面聚合，共用 `common.py`）：
  1. `market_repo.py`（`instrument`、`bar_daily`、`stock_cap`、`metric`、`cb_profile`）；
  2. `screen_repo.py`（`screen_run`、`screen_result`、`screen_state`）；
  3. `track_repo.py`（`etf_*`、`index_*`、`overlap_*`、`dragon_tiger_*`）；
  4. `juejin_repo.py`（`juejin_batch`、`candidate_result`、`paper_track`、`sim_snapshot`）；
  5. `ops_repo.py`（`OpsRepository` + 按 `user_id` 隔离的 `ActiveGridRepository`）；
  6. `user_repo.py`（`users`、`user_session` SHA-256 哈希、`user_notify_setting`）；
- 读路径使用物化结果表；写路径通过 `screen_run` / `job_run` / `source_status` / `notify_log`（按 `(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent'` 独立去重）保证可追溯、不重复推送。

---

## 4. 5 分钟回测子系统（本项目最独立的部分）

### 4.1 设计约束

`src/finhub/backtest5m/` **完全独立**：禁止 import `api/services/core/sources/parsing/db/web/migration/runtime`，
顶层只依赖标准库 + `pydantic/fastapi` + 强制 C99 扩展 `_engine_c.c`（由 `setup.py` 以严格 IEEE-754 精度编译）；
可选依赖（`optuna/quantstats/pandas/numpy`）**在函数内部延迟导入**。
由 `tests/test_architecture_boundaries.py`（全仓库 AST 边界守卫）与 `tests/test_backtest5m_data.py` 静态扫描禁止违规 import，防止架构退化。

### 4.2 模块与流水线

```text
data.py           只读 SQLite 5m/daily bars（raw tuples 快路径；FINHUB_INTRADAY_CACHE 可覆盖）
cache.py          进程内有界结果缓存（按水位指纹失效）
params.py         环境变量开关（如 FINHUB_HEAVY_BACKTEST_ENABLED）与参数默认值
trade_rules.py    主板/创业板/科创/北交所/ETF/可转债涨跌停与费用规则解析
   ↓
grid.py           ATR14(Wilder) + 60 日/250 日分位区间 → 等比网格档位、precompute_context
   ↓
engine.py         PreparedBars 窗口预编译 + 移网/止损/撮合（委托强制 C99 _engine_c.c，无 GIL）
   ↓
metrics.py        日权益/收益、年化、Sharpe/Sortino/Calmar、最大回撤、胜率、盈亏比、聚合
   ↓
service.py        编排门面：run_single / 行情载入 / 兼容转发
plateau_runner.py 滚动窗口参数高原 + TPE 去偏 + 盲测
optimize_runner.py + optimizer.py   optuna TPE（缺包退化为确定性网格）
report.py + report_render.py        零依赖内置 SVG/HTML（默认 builtin，可选 quantstats）
   ↓
router.py         /api/v1/backtest5m/*（边界校验 + 重任务锁 + 熔断开关）
```

```mermaid
flowchart TD
  Q[POST /backtest5m/run] --> S[service.run_single]
  S --> D[data.load_bars 只读 SQLite]
  S --> G[grid.build_grid 只用窗口前日线]
  G --> E[engine.run_backtest 逐 bar 撮合]
  E --> M[metrics.compute_metrics]
  M --> QS{quantstats 可用?}
  QS -->|是| Q1[252 日口径 overlay<br/>metrics_engine=quantstats]
  QS -->|否| Q2[243 日内置口径<br/>metrics_engine=builtin]
  Q1 --> O[summary + equity + trades]
  Q2 --> O
```

### 4.3 三种任务

| 任务 | 入口 | 说明 |
|---|---|---|
| 单次回测 | `run_single` | 固定 `k`/止损，输出交易、权益、指标 |
| 参数高原 | `run_plateau` | 滚动窗口：样本内选参 → 样本外验证 → 锁定 → 最终盲测；`sampler=grid/tpe` |
| 参数搜索 | `run_optimize` | 单次切分（in_sample_ratio）内 TPE 搜索 + 样本外验证 + 与穷举对照 |

参数高原默认 `sampler=tpe`（每个窗口只回测 24 个候选），需要完整热力图时传 `sampler=grid`。

```mermaid
flowchart LR
  W[滚动窗口] --> IS[样本内]
  IS --> OPT[optimizer.search<br/>TPE / 网格]
  OPT --> SEL[选中 k + 止损]
  SEL --> OOS[样本外独立网格]
  OOS --> LOCK[按众数锁定参数]
  LOCK --> BLIND[最后 N 天盲测]
```

### 4.4 无未来函数的三条保证

1. **网格与 ATR**：只用回测窗口开始日**之前**的日线（严格 `<`）；
2. **参数高原**：每个窗口的样本内/样本外网格分别用各自开始日之前的日线；
3. **盲测**：最终盲测段只用盲测开始日之前的日线构建网格。

测试里用一个「把未来日线改成极端值」的用例验证：结果必须完全不变。

### 4.5 A 股交易规则口径

| 规则 | 实现 |
|---|---|
| T+1 | 按 `trading_day` 判断，当日买入仓位当日不可卖 |
| 佣金 | `max(成交额 × fee%, 最低 5 元)` |
| 印花税 | 仅卖出，`0.05%`（2023-08-28 后税率） |
| 涨跌停 | `high == low` 且相对前收涨跌幅 ≥ `price_limit_pct`（未指定时按标的自动：主板/普通 ETF **9.9**、创业板/科创板/科创 ETF/可转债 **19.9**、北交所 **29.9**；0=关闭）→ 该 bar 不撮合；兼容交易所涨跌停价四舍五入边界 |
| 滑点 | 买入 ×(1+s)，卖出 ×(1−s) |
| 整手 | 每格 100 股（100 份）整数倍 |
| 年化 | `/run` summary 优先 quantstats（252 日），否则内置 243 日；`summary.metrics_engine` 标记 |

规则黄金用例在 `tests/test_backtest5m_rules.py`（9 条，纳入 pytest）；
与 RQAlpha 的数值对账在 `scripts/crosscheck_rqalpha_daily.py`（费用/T+1 5/5、
涨跌停 2/2，另登记 3 项口径差异，详见 [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)）。

### 4.6 5 分钟数据从哪来

| provider | 覆盖 | 说明 |
|---|---|---|
| BaoStock（默认首选） | 长历史（本地缓存实测 2 年+） | 免费、无 key；当日数据收盘后才齐 |
| 东方财富 `klt=5` | 最近约 31 个交易日（服务端固定 1488 根） | 免费无鉴权；字段顺序「时间,开,收,高,低,量,额,振幅」；连续请求会限流 |
| 腾讯 `mkline` | 最近约 320 根（6–7 日） | 兜底补尾部，免费 |

> 成交量单位：BaoStock 是「股」，东财/腾讯是「手」（回测不读成交量，做量价分析需换算）。

### 4.7 接口一览

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/backtest5m/options` | 可用标的、覆盖区间、默认参数 |
| GET | `/backtest5m/trade-rules` | 按代码解析涨跌停/费用规则；不读缓存，供冒烟/自检 |
| POST | `/backtest5m/run` | 单次回测；响应回显 `resolved` 交易规则 |
| POST | `/backtest5m/ensure` | 显式运维补缓存（BaoStock→腾讯）；页面/CLI 不自动调用 |
| POST | `/backtest5m/plateau` | 参数高原（默认 TPE，可 grid） |
| POST | `/backtest5m/optimize` | TPE 参数搜索 + 样本外验证 + 穷举对照 |
| POST | `/backtest5m/report` | 生成 HTML 报告（auto→quantstats） |
| GET | `/backtest5m/report/{file_name}` | 下载报告（文件名白名单） |

`backtest5m/options` 在缓存缺失/不足时返回 `codes=[]` 且 HTTP 200；`/run`、`/plateau`、`/optimize`
在未缓存标的上直接 400 并列出已缓存代码，不触发下载。`/ensure` 只是显式运维入口。
`/trade-rules` 不打开行情缓存，`price_limit_pct=null` 表示按板块推导，未知但合法的代码
降级主板 `9.9` 并返回 `board_detected=false`；`/run` 响应中的 `resolved` 与
`context/config.price_limit_pct` 同值，供前端与部署冒烟断言。

进程内锁：`/ensure` 重复请求返回 400（`已有回测数据补数任务在运行，请稍后重试`）；
`/plateau` 与 `/optimize` 共用重任务锁，重复请求返回 409
（`已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成`）。锁只在单 uvicorn 进程有效。
客户端遇到 429/5xx/超时按 `finhub/utils/retry.py::post_with_backoff` 退避：有
`Retry-After` 时 `min(30, Retry-After) + 0~0.5s` 抖动，否则 1/2/4/8s 指数退避、
单次上限 30s、最多 5 次；400/403/404/409 不重试。

完整字段见 [API_SPEC.md](API_SPEC.md) 与 [backtest5m.md](backtest5m.md)。

---

## 5. 前端（`frontend/` → `src/finhub/web/`）

- **React 18 + TypeScript + Vite 离线预构建**：前端源码位于 `frontend/`（React 18.3 + TypeScript 5.6 + Vite 6 + Tailwind CSS v3 + TanStack Query + React Router + 按需引入 ECharts + 本地 `@fontsource/inter` 字体），经 `vite build` 编译输出至 `src/finhub/web/` 并随仓库提交；零外部 CDN、零内联事件/脚本，生产部署与 Python CI 无需 Node.js；
- **认证与账户 UI**（`components/auth/`）：`AuthGate` 未登录时渲染独立 `LoginScreen.tsx`；顶栏 `AppShell.tsx` 右上角提供账号菜单（`NotifySettingsModal.tsx` 个人飞书「通知设置」、`ChangePasswordModal.tsx` 修改密码、退出登录），`#/ops` 图标仅对 `root` 管理员可见；
- **8 个主导航入口 + 1 个兼容入口（原 9 条 Hash 路由语义）**：现已包含独立 `#/` 主页（3D Canvas 地形）、`#/overview`（含 `MyGridsPanel` 实盘网格账本）、`#/compare`（区间复盘 Treemap）、`#/screener`、`#/grid`（含 5 分钟回测与 `active_grid` 入账）、`#/track`（四大主力驾驶舱）、`#/overlap`（重叠矩阵 + 低重叠 ETF 组合回测 `portfolio`）、`#/juejin`（掘金精测看板）、`#/ops`（仅 `root`，含 `UserManagementSection`）、`#/wiki`（网格百科），以及 `#/backtest` 兼容入口（重定向至 `#/grid` 5 分钟回测模式）；
- `#/wiki`「网格百科」是纯前端知识页（`frontend/src/pages/WikiPage.tsx` + `frontend/src/data/wikiData.js`）：六章正文、3 幅随主题自适应的原生 `<svg>`、102 个可搜索/筛选的词条（含「量化研究」模块标签），支持 `?section=`/`?term=` 定位；不调用 API、不复制业务公式，口径以 `core/` / `backtest5m/` 与 `METRIC-SOURCES.md` 为准；
- `#/compare` 的 Treemap 30%/70% 折叠与 ST/板块筛选逻辑抽为纯函数 `components/charts/treemapGroups.ts`（无 React/ECharts 依赖），与后端 `core.market_compare.slice_group_drilldown` 同口径；
- 公共基础设施：`lib/api.ts`（相对路径 `api/v1`、CSRF 注入、401 回调、超时/取消）、`hooks/`（`useAuth` / `useGlobalState` / `useTheme`）、`lib/gridSummary.ts`、`lib/liveOrderCard.ts`、`lib/regimeAdjust.ts`、`lib/format.ts`、`lib/memory.ts`（按 username 隔离 `localStorage`）；
- **安全**：CSP 只允许同源脚本、禁止 frame 嵌入；静态资源强制 revalidate；写操作（`/ops`、`/my-grids`、`/auth`）自动携带 `X-CSRF-Token`；
- 5 分钟回测工作台（`BacktestWorkspace.tsx`）：单次回测 / 参数高原 / 参数搜索（TPE）三张卡片；支持移网模式、最低佣金侵蚀拆解与内置零依赖 HTML 绩效报告；
- 前端测试：静态结构断言 + Node 纯函数探测（`tests/test_wiki_page.py`、`tests/frontend/test_market_treemap_groups.py`）+ 开发期真实浏览器 E2E。

---

## 6. 数据底座

### 6.1 两个 SQLite

| 库 | 用途 | 关键表族 |
|---|---|---|
| `data/finhub.db` | 业务主库（6 个领域 Repository） | **行情域**：`instrument`、`bar_daily`、`stock_cap`、`metric`、`cb_profile`；**筛选域**：`screen_run`、`screen_result`、`screen_state`；**追踪域**：`etf_share`、`etf_nav`、`index_weight`、`index_member`、`etf_flow_signal`、`etf_flow_day`、`overlap_pair`、`overlap_matrix`、`dragon_tiger_*`；**掘金域**：`juejin_batch`、`candidate_result`、`paper_track`、`sim_snapshot`；**运维与实盘域**：`job_run`、`source_status`、`notify_log`（含 `user_id` 独立去重）、`active_grid`（含 `user_id` 隔离）；**多用户域**：`users`、`user_session`（SHA-256 哈希）、`user_notify_setting` |
| `data/intraday.sqlite3` | 5 分钟缓存 | `bars(code,frequency,adjustflag,timestamp,…)` + `coverage` |

### 6.2 物化、迁移与台账

- 筛选/追踪结果写入「新 run」，完成后原子切换 `screen_state.active_run_id`，读路径只读已激活 run；
- `connection.py` 内置幂等迁移：`_ensure_active_grid_user_id`、`_ensure_notify_log_user_id`、`_migrate_multi_user`；
- `notify_log` 唯一索引按 `(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent'` 实现按用户独立去重；
- `job_run` 记录状态机（queued/running/success/failed/skipped）；`source_status` 记录每个源的 `data_date / last_ok_at / stale / latency / error`；
- 备份：`data/backup/finhub-YYYYMMDD-HHMMSS.db`，保留最近 `FINHUB_BACKUP_KEEP` 份（默认 7，生产设 3）。

---

## 7. 外部数据源与接口

| 能力 | 首选 | 备选/兜底 | 鉴权与额度 |
|---|---|---|---|
| 实时快照 | 腾讯 `qt.gtimg.cn` | fuyao `prices/snapshot` | 免费 / 需 Key |
| 日 K（单票） | 腾讯前复权 | fuyao `prices/historical` | 免费 / 需 Key |
| 全市场日 K | 本地 DB（迁移自旧 screener） | fuyao 批量 / iFinD `cmd_history_quotation` | iFinD 按单元格计费 |
| 5 分钟 K | BaoStock | 东方财富 `klt=5` → 腾讯 `mkline` | 免费 / 东财限流 |
| ETF 快照/净值 | 腾讯 / 天天基金 | fuyao `fund/market/snapshot` | 免费 / 需 Key |
| ETF 份额 | 上交所/深交所公开文件 | — | 免费（权威） |
| 指数成分/权重 | 中证/国证官网月末文件 | — | 免费（权威） |
| 龙虎榜 | fuyao `special-data/dragon-tiger-list` | — | 需 Key |
| 基本面/估值 | iFinD quantapi | fuyao 估值快照 | 按额度 |

同花顺相关还有两个**开发期能力**（不进生产依赖）：

- **iFinD quantapi**（HTTP）：`get_access_token` → `cmd_history_quotation` / `basic_data_service`；
- **iFinD MCP**（`ifind-finance-data` Skill）：自然语言取数、日内高频 5 分钟（仅当日）。

密钥一律只放 `/etc/finhub/finhub.env`（root 600）或本机凭据目录，不写代码/日志/前端。

---

## 8. 开源项目与工具清单

### 8.1 运行时依赖（`pyproject.toml`）

| 项目 | 用途 | 在本项目的位置 |
|---|---|---|
| **FastAPI** | Web 框架、依赖注入、OpenAPI、静态挂载 | `finhub/api/app.py` |
| **Starlette** | FastAPI 底层 ASGI 工具（随 FastAPI） | 中间件/响应 |
| **Pydantic v2** | 请求/响应模型校验、字段约束 | `api/schemas.py`、`backtest5m/router.py` |
| **Uvicorn** | ASGI 服务器 | `finhub.service` 的 `ExecStart` |
| **NumPy** | 数值计算 | `core/*`、`backtest5m/grid.py` |
| **pandas** | 表格型数据处理（历史遗留 + quantstats 依赖） | `parsing`、quantstats 路径 |
| **requests** | HTTP 客户端 | `sources/http.py` 及各 provider |
| **BaoStock** | 免费 A 股日线/分钟线数据 SDK | `sources/intraday.py` |

### 8.2 可选依赖（缺失自动降级）

| 项目 | 用途 | 行为 |
|---|---|---|
| **optuna** | TPE 贝叶斯参数搜索 | `/optimize` 与 `plateau?sampler=tpe`；缺失 → 确定性网格穷举 |
| **quantstats** | 绩效统计与 HTML 报告（Sharpe/Sortino/Calmar/回撤/月度热力） | `/report` 默认 auto 优先使用；缺失/异常 → 内置自包含渲染 |
| **RQAlpha** | A 股回测框架，仅用于规则数值对账（开发期） | 不装也能跑；`scripts/crosscheck_rqalpha_daily.py` 自动 SKIP |

> RQAlpha 源码头部声明：非商业用途按 Apache-2.0，商业用途需米筐授权。
> 本项目只在开发机做规则校验，**不进入生产依赖**。

### 8.3 评估过但未采用的框架

| 框架 | 评估结论 |
|---|---|
| **backtrader** | 生态大，但 2024-08 后停更、GPL-3.0；T+1/涨跌停/整手等 A 股规则需手写，且逐 bar 慢 → 未采用 |
| **Qlib** | 微软 AI/因子平台，偏多标的选股研究，数据格式与学习成本高；不适合单标的 5 分钟网格 → 后续做选股因子时再评估 |
| **vectorbt** | 向量化参数扫描很强，但 A 股规则需自写；项目已有自研参数高原/TPE，避免重复 |
| **RQAlpha** | A 股规则最全（T+1/涨跌停/费用），但免费数据包仅日线；只用于开发期规则对账 |
| **聚宽 / 米筐 / 掘金** | 云端平台，数据与规则现成但闭源、不可本地部署 → 未采用 |

### 8.4 测试与工具

| 工具 | 用途 |
|---|---|
| **pytest** | 单元/契约/规则测试（当前 **467 passed**） |
| **httpx** | FastAPI `TestClient` 依赖 |
| **SQLite** | 两个本地库（WAL、无服务端进程） |
| **nginx** | 反向代理 `/hub/`、登录门禁、限流、600s 超时 |
| **systemd** | 常驻服务 + 4 个定时器 |
| **Let's Encrypt / certbot** | HTTPS 证书（`deploy/enable-tls.sh`，域名上线时启用） |
| **PowerShell** | 本地一键部署脚本（`deploy/deploy-remote.ps1`，绕过执行策略运行） |
| **Edge headless / ego-browser** | 前端 E2E、截图与视觉验收（开发期） |
| **Git** | 版本管理（当前工作区未初始化仓库，部署包/备份包作为回滚单位） |

---

## 9. 专有名词表

### 9.1 交易与市场

| 名词 | 含义（本项目语境） |
|---|---|
| **网格交易** | 在价格区间内按固定间距布置买卖档位，低买高卖反复吃波动 |
| **格距 / gap** | 相邻网格档位的价格距离（%），由 `k × ATR14%` 与成本门槛取大 |
| **破网止损** | 价格跌破网格下沿一定比例后清仓并停止交易 |
| **T+1** | 当日买入的 A 股/场内 ETF 当日不能卖出；回测按 `trading_day` 强制 |
| **涨跌停 / 一字板** | 主板 10%、创业板/科创板 20%、ST 5%；`high == low` 且达阈值为一字板，无法成交 |
| **前复权 / 复权因子** | 以当前价格为基准向前调整历史价格，消除分红送转缺口；缓存 `adjustflag=2` |
| **整手** | 股票/场内 ETF 以 100 股（份）为单位交易 |
| **佣金 / 最低佣金** | 券商收费，通常万 2.5、单笔最低 5 元 |
| **印花税** | 卖出单边收取，2023-08-28 后为 0.05% |
| **过户费** | 沪深股票每边按成交额万 0.1（0.001%，往返 0.002%）；ETF/可转债免；5 分钟回测按 `transfer_fee_pct` 单边计费 |
| **滑点** | 理论价与成交价的差；回测用百分比双边模拟 |
| **ETF / IOPV / 折溢价** | 场内基金、盘中参考净值、价格相对净值的偏离 |
| **申赎** | ETF 一级市场申购/赎回，份额变化用于推断资金流 |
| **龙虎榜** | 交易所披露的异动成交营业部/机构席位 |
| **指数成分 / 权重** | 指数包含的证券与占比，用于 ETF 重叠分析 |
| **集合竞价** | 开盘/收盘集中撮合阶段（本项目有竞价快照接口） |

### 9.2 回测与统计

| 名词 | 含义 |
|---|---|
| **未来函数 / look-ahead bias** | 回测中使用了当时还不可知的数据；本项目用「窗口开始日之前日线」严格规避 |
| **样本内 / 样本外** | 用于选参的区间 / 只用于验证的区间 |
| **盲测（holdout）** | 最后一段完全不参与任何选择的区间 |
| **Walk-forward** | 滚动向前切分窗口、逐段选参与验证的方法 |
| **参数高原** | 对 `k × 止损` 做网格，观察哪些参数区域稳健（不只看最优点） |
| **K / k 值** | 网格密度系数：`格距 = k × ATR14%`，K 越大格越稀 |
| **ATR / Wilder 平滑** | 真实波幅均值，衡量波动；本项目用 Wilder 递推 |
| **Sharpe / Sortino / Calmar** | 风险调整收益：总波动、下行波动、年化收益/最大回撤 |
| **最大回撤（MDD）** | 权益从峰值到谷值的最大跌幅 |
| **胜率 / 盈亏比** | 盈利交易占比 / 平均盈利 ÷ 平均亏损 |
| **换手率 / 暴露** | 成交额相对资金 / 最大持仓成本相对资金 |
| **Alpha / Beta / 信息比率** | 相对基准的超额、敏感度、超额稳定性 |
| **年化口径** | 内置 243 交易日；quantstats 默认 252 交易日（`metrics_engine` 标注） |

### 9.3 参数优化

| 名词 | 含义 |
|---|---|
| **optuna** | 超参优化框架 |
| **TPE** | Tree-structured Parzen Estimator，贝叶斯优化采样器 |
| **trial** | 一次候选参数评估 |
| **参数空间（space）** | 离散候选列表，如 `k ∈ {0.5,…,1.5}`、`stop_loss ∈ {0,3,5,8}` |
| **startup_trials** | TPE 前若干次随机探索 |
| **seed** | 随机种子，保证同参数可复现 |
| **加速比（speedup）** | 全网格评估量 ÷ 实际评估量 |
| **稀疏热力图** | TPE 只评估部分组合，热力图有空格 |

### 9.4 架构与工程

| 名词 | 含义 |
|---|---|
| **模块化单体** | 单进程部署，但模块边界清晰、可独立测试 |
| **Ports & Adapters（六边形）** | `sources/base.py` 协议 + 多实现，数据源可替换 |
| **责任链 / 能力链** | 按顺序尝试数据源，失败自动切换 |
| **熔断 / 重试 / 退避** | 上游故障时不拖垮页面，有限重试 + 指数退避 |
| **Repository / Unit of Work** | 数据访问集中、事务边界明确 |
| **DTO / Schema** | 接口契约对象（Pydantic） |
| **物化视图** | 预先算好写入结果表，读路径只查结果 |
| **WAL** | SQLite Write-Ahead Logging，读写并发更稳 |
| **CSP / CSRF / HSTS** | 内容安全策略 / 跨站请求伪造防护 / 强制 HTTPS |
| **反向代理** | nginx 承接公网、剥离 `/hub/` 前缀后转发给本机 uvicorn |
| **systemd timer** | 替代 cron 的定时任务单元 |
| **venv** | Python 虚拟环境（服务器 `/srv/finhub/.venv`） |
| **延迟导入** | 可选依赖在函数内 import，避免顶层强依赖 |
| **AST 导入守卫** | 用测试静态扫描源码，禁止 `backtest5m` 跨包 import |
| **冒烟测试** | 部署后跑一遍关键接口/资源，输出 `SMOKE OK` |

---

## 10. 质量保障体系

| 层次 | 手段 | 说明 |
|---|---|---|
| 单元/契约/集成 | pytest（离线、临时 SQLite 夹具） | 覆盖筛选、网格、回测、组合、区间对比、市场环境、掘金漏斗、实盘网格、认证与通知隔离 |
| AST 架构守卫 | `tests/test_architecture_boundaries.py`、`tests/test_backtest5m_data.py` | 扫描全仓库 Python 源码（含延迟导入与 `TYPE_CHECKING`）：强制主链单向、`core` 禁 I/O、`backtest5m` 隔离、`api/routers` 禁互引与直连 `repos.<attr>`、叶子零内部依赖 |
| C99 原生扩展 | `tests/test_native_acceleration.py` | 校验 `_stats_c` / `_engine_c` 强制加载与数值一致性 |
| 认证与隔离 | `tests/test_auth_and_multiuser.py`、`tests/test_user_notifications.py`、`tests/test_active_grid_api.py` | 锁定 `scrypt`/Session/RBAC/CSRF、普通用户不回退 env Webhook、实盘网格按 `user_id` 隔离 |
| 规则黄金用例 | `tests/test_backtest5m_rules.py` | T+1/佣金/印花税/每边过户费/涨跌停/停牌/滑点/移网 |
| 文档与静态守卫 | `tests/test_docs_evidence.py`、`tests/test_wiki_page.py`、`tests/test_web_assets.py`、`tests/test_systemd_units.py` | 测试锚点反向校验、102 词条百科与零 CDN、systemd 单元契约 |
| 第三方规则对账 | `scripts/crosscheck_rules.py`、`scripts/crosscheck_rqalpha_daily.py` | 开发期规则数值对齐（RQAlpha 不进生产依赖） |
| 打包与部署 | `tests/test_packaging.py`、`deploy/smoke-deploy.sh` | wheel/sdist 含 `schema.sql` 与 `.c` 源码；部署后冒烟验证 |

---

## 11. 已知限制与取舍

1. **数据覆盖**：5 分钟长历史只有 BaoStock；东财仅 31 个交易日、腾讯仅 320 根，且有限流。
2. **TPE 代价**：默认 TPE 省时但热力图稀疏、选参可能与穷举不同；需要完整热力图传 `sampler=grid`。
3. **口径双轨**：`/run` summary 可选 quantstats（252 日），内置与参数高原评分用 243 日，以 `metrics_engine` 标记。
4. **涨跌停**：只识别「一字板」；RQAlpha 口径允许涨停卖/跌停买，本引擎双向锁，属更保守的差异。
5. **单进程 + SQLite**：适合中小规模研究；并发写与超大数据量需换 PostgreSQL/任务队列。
6. **未实现**：蒙特卡洛、逐笔撮合、盘口深度、分钟级 RQAlpha 对照（需自建 5 分钟数据源）。

---

## 12. 快速导航

| 想了解 | 看这里 |
|---|---|
| 全局与 7 大模块下钻架构图 | [MODULE-ARCHITECTURE.md](MODULE-ARCHITECTURE.md) |
| 设计模式、数据库字段与证据锚点 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 接口参数与返回 | [API_SPEC.md](API_SPEC.md) |
| 5 分钟回测口径、参数高原、TPE、报告 | [backtest5m.md](backtest5m.md) |
| 部署、回滚、定时任务 | [DEPLOYMENT.md](DEPLOYMENT.md) |
| A 股规则与 RQAlpha 对齐 | [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md) |
| 指标口径审计 | [METRIC-SOURCES.md](METRIC-SOURCES.md) |
| 架构图生成 | `python scripts/gen_architecture.py` |
| 规则自检 | `python scripts/crosscheck_rules.py` |
| RQAlpha 对账 | `python scripts/crosscheck_rqalpha_daily.py [--limit-check]` |
| 部署 | `powershell -NoProfile -ExecutionPolicy Bypass -File deploy/deploy-remote.ps1` |
| 部署冒烟 | `bash deploy/smoke-deploy.sh` |
