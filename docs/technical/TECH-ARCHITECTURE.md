# finhub 技术架构导读

> 面向：第一次接触本项目的开发者 / 需要维护或扩展的人。
> 目标：一份文档讲清「它由哪些层组成、数据怎么流、用了哪些开源项目与外部接口、
> 以及出现的专有名词是什么意思」。
>
> 配套阅读：[ARCHITECTURE.md](ARCHITECTURE.md)（设计模式与数据库细节）、
> [API.md](API.md)（接口契约）、[backtest5m.md](backtest5m.md)（5 分钟回测口径）、
> [OPERATIONS.md](OPERATIONS.md)（部署运维）、[RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)（规则对齐）。

---

## 0. 一分钟概览

**finhub** 是一个**模块化单体**的 A 股研究平台：把「网格标的筛选」「单票网格分析与回测」
「主力追踪（ETF 申赎 + 龙虎榜）」「ETF 指数重叠」整合进一个 FastAPI 应用，
并额外包含一个**完全独立的 5 分钟历史回测子系统**（T+1、费用、涨跌停、滑点、无未来函数）。

技术栈一句话：

> Python 3 · FastAPI + Pydantic · SQLite(WAL) · NumPy/pandas · React 18 + Vite + Tailwind CSS + ECharts 前端（预构建离线静态产物，零 CDN）·
> nginx 反向代理 + systemd；5 分钟回测可选 optuna（TPE 参数搜索）与 quantstats（绩效报告），
> 规则校验用 RQAlpha（仅开发期，不进生产）。

设计原则（贯穿全项目）：

1. **计算可离线测试**：核心计算不依赖网络与数据库连接，夹具即可复现；
2. **依赖方向单向**：`web → api → services → core → parsing/sources → db`，反向禁止；
3. **失败可降级**：数据源有优先级链、超时、熔断与明确的空值语义；
4. **数据可追溯**：每次刷新写入 run/ledger，读路径只读「已激活」结果；
5. **不伪造数据**：取不到就报错或显示 `-`，不插值、不随机补造。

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

| 图中位置 | 层 | 目录 | 职责 | 不做什么 |
|---|---|---|---|---|
| 左列第 1 层 | 显示层 | `finhub/web/` | React + Vite 预构建离线前端（源码 `frontend/`），8 个主导航页 + `#/backtest` 兼容入口（共 9 条 Hash 路由，含 `#/compare` 区间复盘与 `#/wiki` 百科） | 不写业务公式、不拼 SQL |
| 左列第 2 层 | 接口层 | `finhub/api/` | FastAPI 路由、Pydantic 契约、中间件（CSP/GZip/CSRF/静态缓存） | 不写 SQL、不做计算 |
| 左列第 3 层 | 应用层 | `finhub/services/` | 用例编排：行情、分析、筛选、追踪、同步、任务、运维 | 不实现指标公式 |
| 左列第 4 层 | 核心层 | `finhub/core/` | 纯计算：指标、网格、回测、筛选规则、可转债、ETF 申赎、重叠 | 不导入 FastAPI/requests/sqlite3 |
| 右列中部 | 独立子系统 | `finhub/backtest5m/` | 5 分钟回测、参数高原、TPE、报告 | 不 import `core/services/sources/web` |
| 左列第 5 层 | 适配层 | `finhub/sources/` | 外部数据源协议与实现、重试/限速/熔断、5m provider 链 | 不写业务规则 |
| 左列第 6 层 | 解析层 | `finhub/parsing/` | HTTP/文件响应 → 规范化领域对象 | 不访问网络 |
| 左列第 7 层 | 数据层 | `finhub/db/` | SQLite 连接、迁移、Repository/UnitOfWork | 不含业务判断 |
| 右列上部 | 支撑：外部数据源 | 第三方 HTTP/SDK | 腾讯、fuyao、iFinD、东财、BaoStock、交易所/指数文件 | 不属于本仓库代码 |
| 右列下部 | 支撑：部署运行环境 | nginx / systemd / venv | 反向代理与登录门禁、常驻服务、定时任务、数据与备份 | 不是代码层 |

> 依赖方向只允许向下：`web → api → services → core → parsing/sources → db`。
> `backtest5m` 是独立包，只经 `data.py` 只读 `intraday.sqlite3`，其 router 由 `api` 挂载；
> 它不出现在主依赖链里，这也是图中把它放在右列且单独画斜线的原因。
> `finhub/utils/` 是链外叶子工具包（当前只有客户端退避 `retry.py`），只依赖标准库与
> `requests`，不 import 任何 `finhub.*`，也不被运行时各层引用。

### 1.2 请求数据流（运行时视角）

> 上图是**代码分层**（包与依赖）；本节是**运行时数据流**（一次请求经过谁）。
> 两者不是一张图：例如 nginx/systemd 只在运行时出现，`parsing` 只在代码分层里单列。

```mermaid
flowchart LR
  U[浏览器 /hub/] --> N[nginx: 登录门禁 + 限流 + 反代]
  N --> A[FastAPI /api/v1]
  A --> SV[services 应用层]
  SV --> CO[core 纯计算]
  SV --> PA[parsing 解析]
  SV --> SO[sources 适配层]
  SO --> EXT[(腾讯 / fuyao / iFinD / 交易所文件)]
  SV --> DB[(SQLite finhub.db)]
  SO --> IDB[(intraday.sqlite3)]
  A --> BT[backtest5m 子系统]
  BT --> IDB
  BT --> OPT[optimizer: optuna TPE]
  BT --> REP[report: quantstats / 内置]
  SV --> WEB[web 静态资源]
```

关键点：

- **应用层不直接碰 HTTP**：所有外部请求都经过 `sources/http.py`（超时、有限重试、退避、脱敏日志）；
- **核心层可单测**：`core/*` 不 import 网络/DB/FastAPI，可在 pytest 里纯函数调用；
- **5m 子系统只读一个 SQLite**：不联网、不写库、不依赖其他包，供给独立回测；
- **写路径与读路径分离**：筛选/追踪等长任务在独立 systemd 单元里跑，完成后切换「激活 run」。

---

## 2. 部署拓扑

### 2.1 公网入口

```text
浏览器 ──HTTP──▶ nginx :80（/hub/ location）
                   ├─ auth_request /_kb_check  → 未登录 302 到 /kb/login?next=/hub/
                   ├─ limit_req / limit_conn    → 限流、连接数上限
                   ├─ proxy_pass http://127.0.0.1:8200/   （剥离 /hub/ 前缀）
                   └─ 超时：proxy_read/send_timeout = 600s（覆盖参数高原/TPE/报告）
```

应用只监听 `127.0.0.1:8200`，公网只能经 nginx 的 `/hub/` 访问；旧入口
`/`、`/screener/`、`/ashare/` 保留不动，作为回滚路径。

### 2.2 进程与定时任务

| 单元 | 触发 | 作用 |
|---|---|---|
| `finhub.service` | 常驻 | uvicorn 单进程，`MemoryMax=700M`，`User=ubuntu` |
| `finhub-screen.timer` | 交易日 16:52（随机延迟 ≤2 分钟） | 回填日 K → 重算四类资产筛选 |
| `finhub-track.timer` | 周二至周六 08:45 | ETF 份额/净值/权重 → 申赎信号与重叠 |
| `finhub-dragon.timer` | 交易日 19:30 | 龙虎榜（全部/机构/游资） |
| `finhub-universe.timer` | 每周日 04:15 | 标的目录同步（A股/ETF） |
| `finhub-backup.timer` | 每天 03:40 | SQLite 备份，保留最近 `FINHUB_BACKUP_KEEP` 份（默认 7，生产设 3） |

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

## 3. 后端模块详解

### 3.1 `api/` 接口层

- `app.py`：创建 FastAPI、注册路由、静态资源挂载、中间件：
  - **CSP**：`default-src 'self'`，无外链脚本/字体；`frame-ancestors 'none'`；
  - **CSRF**：仅 `/api/v1/ops/*` 写接口校验 `X-CSRF-Token`（页面下发，8 小时有效）；
  - **GZip**：响应 >800B 压缩；
  - **缓存策略**：`/api/*` 一律 `no-store`；`/static/*` 用 `no-cache` 强制 revalidate
    （文件名不带 hash，升级后普通刷新即可生效）。
- `routers/`：`overview`、`screener`、`grid`、`backtest`、`track`、`overlap`、`ops`；
- `schemas.py`：Pydantic 请求/响应模型（字段上限、枚举约束）；
- `deps.py` / `helpers.py`：依赖注入与统一响应信封。

### 3.2 `services/` 应用层

| 模块 | 作用 |
|---|---|
| `sync.py` | 增量同步日 K / ETF 份额净值 / 指数权重 / 龙虎榜，写入 run/ledger |
| `screening.py` | 全市场筛选：硬过滤 + 打分 + 网格建议 + 理由 |
| `analysis.py` | 单票分析：重读 `bar_daily`，组装指标与 `metric_sources` |
| `market.py` | 实时快照、行情服务、数据源状态 |
| `plateau.py` | ATR 归一化参数高原（旧实验模块迁移，任务化执行） |
| `tracking.py` | 主力追踪：ETF 申赎信号、龙虎榜聚合 |
| `jobs.py` / `ops.py` | 任务状态机、运维检查、备份 |
| `cache.py` | 行情快照 TTL 缓存、K 线中缓存（Cache-Aside） |

### 3.3 `core/` 核心计算层

| 模块 | 内容 |
|---|---|
| `indicators_stats.py` / `indicators_vol.py` | 波动率、ATR、ADF、Hurst、ADX、分位通道、斜率、涨跌停占比 |
| `metrics_canonical.py` | **跨页面唯一指标口径**（年化波动、ATR%、涨跌幅、单位换算） |
| `grid_engine.py` / `backtest.py` | 网格设计与日线事件驱动回测（T+1、现金约束、止损） |
| `plateau.py` | 滚动窗口参数高原（旧实验：ATR 归一、孤岛剔除、先验带、留出验证） |
| `screen_rules.py` / `screen_config.py` | 筛选硬规则、阈值、打分权重 |
| `cb_engine.py` | 可转债条款、债底、YTM、强赎进度、双低 |
| `etf_flow.py` | ETF 份额变化、z 值、P99、L1/L2 申赎信号 |
| `overlap.py` | Σmin、覆盖率、Jaccard、矩阵、行业分布 |
| `risk.py` | 风险提示（波动、回撤、流动性） |

### 3.4 `parsing/` 与 `sources/` 数据接入层

- **协议**（`sources/base.py`）：`Quote` / `Bar` / `Instrument` / `MarketDataSource` / `TrackSource`；
- **HTTP 客户端**（`sources/http.py`）：超时、有限重试、指数退避、限速、日志脱敏；
- **能力链 + 熔断**（`sources/registry.py`）：按配置顺序尝试数据源，网络/5xx/限流才切换；
- 各实现：
  - `tencent.py`：实时快照、日 K（前复权）；
  - `fuyao.py`：同花顺金融数据 REST（日 K、快照、龙虎榜）；
  - `ifind.py`：iFinD quantapi（日 K、财务，可选）；
  - `intraday.py`：5 分钟 **provider 链**：BaoStock → 东方财富 → 腾讯。

### 3.5 `db/` 数据层

- SQLite（WAL 模式）+ `schema.sql` 单一 DDL 来源 + `migrations.py` 版本迁移；
- Repository / UnitOfWork：SQL 集中、事务边界明确；
- 读路径使用物化结果表（`screen_result`、`overlap_pair`、`etf_flow_signal` 等）；
- 写路径通过 `screen_run` / `job_run` / `source_status` 记录每次刷新，可追溯、可回滚；
  周报与筛选页空态也读 `screen_run` 成功 run，不以 Top 0 反推是否跑过筛选。

---

## 4. 5 分钟回测子系统（本项目最独立的部分）

### 4.1 设计约束

`finhub/backtest5m/` **完全独立**：不 import `core/services/sources/web`，
顶层只依赖标准库 + `pydantic/fastapi`；可选依赖（`optuna/quantstats/pandas/numpy`）
**在函数内部延迟导入**。有一条 AST 测试（`tests/test_backtest5m_data.py`）
静态扫描禁止违规 import，防止架构退化。

### 4.2 模块与流水线

```text
data.py        只读 SQLite 5m/daily bars（路径可用 FINHUB_INTRADAY_CACHE 覆盖）
   ↓
grid.py        ATR14(Wilder) + 60 日区间 → 等比网格档位、每格 100 股、资金约束
   ↓
engine.py      事件驱动逐 bar 撮合：T+1、现金约束、佣金/最低佣金、印花税、
               一字板涨跌停、双边滑点、破网止损、权益曲线、成交明细
   ↓
metrics.py     日权益/收益、年化、Sharpe/Sortino/Calmar、最大回撤、胜率、盈亏比、聚合
   ↓
service.py     run_single / run_plateau / run_optimize 编排（无未来函数）
   ↓
router.py      /api/v1/backtest5m/*
   ├─ optimizer.py  optuna TPE（缺包退化为确定性网格）
   └─ report.py     自包含 HTML（默认 auto：优先 quantstats）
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

## 5. 前端

- **React + Vite 离线预构建**：前端源码位于 `frontend/`（React 18 + TypeScript + Tailwind CSS v3 + TanStack Query + React Router + 按需引入 ECharts + 本地 `@fontsource` 字体），经 `vite build` 编译输出至 `src/finhub/web/` 并随仓库提交；零外部 CDN、零内联事件/脚本，生产部署与 Python CI 无需 Node.js；
- **8 个主导航页 + 1 个兼容入口（共 9 条 Hash 路由）**：`#/overview`、`#/compare`、
  `#/screener`、`#/grid`、`#/track`、`#/overlap`、`#/ops`、`#/wiki`；
  `#/backtest` 是网格分析页 5 分钟回测的兼容入口，不新增独立导航页；
- `#/wiki`「网格百科」是纯前端知识页（`WikiPage.tsx` + `wikiData.js`）：六章正文、3 幅随主题自适应的原生 `<svg>`、可搜索/筛选的术语总表，支持 `?section=`/`?term=` 定位（兼容 `ch1`/`chapter-1`，
  非法值静默降级为整页展示）；不调用 API、不复制业务公式，口径以 `core/` /
  `backtest5m/` 与 `METRIC-SOURCES.md` 为准。检索/定位纯逻辑由
  `tests/test_wiki_page.py` 在 Node 可用时直接导入 `wikiData.js` 验证；
- `#/compare` 的 Treemap 30%/70% 折叠与 ST/板块筛选逻辑抽为纯函数
  `components/charts/treemapGroups.ts`（无 React/ECharts 依赖），与后端
  `core.market_compare.slice_group_drilldown` 同口径；由
  `tests/frontend/test_market_treemap_groups.py` 在 Node 可用时直接执行 TypeScript 验证；
- 公共基础设施：`lib/api.ts`（相对路径 `api/v1`、CSRF、超时/取消）、`components/layout/AppShell.tsx`（可折叠侧边栏、数据新鲜度状态条、日/夜主题切换）、`components/ui/`（loading/空态/错误/可排序数据表/抽屉/徽章）、
  `components/charts/`（ECharts 图表：价格通道、网格档位叠加、权益回撤曲线、热力图、主力趋势）、`lib/format.ts`（等宽数值格式化）、`lib/memory.ts`（输入记忆）；
- **安全**：CSP 只允许同源脚本、禁止 frame 嵌入；静态资源 `no-cache`；
  `/ops` 写操作需要 CSRF token；
- 5 分钟回测页：单次回测 / 参数高原（扫描方式 grid|tpe、n_trials/seed/startup）/
  参数搜索（TPE）三张卡片；单次结果底部可一键生成报告并按同源链接打开；
- 前端测试：静态结构断言 + 假 DOM 交互验证；开发期另用真实浏览器
  （ego-browser / headless Edge）做 E2E 与截图。

---

## 6. 数据底座

### 6.1 两个 SQLite

| 库 | 用途 | 关键表族 |
|---|---|---|
| `data/finhub.db` | 业务主库 | `instrument`、`bar_daily`、`metric`、`screen_run/screen_result/screen_state`、`etf_share/etf_nav`、`index_weight/index_member`、`etf_flow_signal/etf_flow_day`、`overlap_pair/overlap_matrix`、`dragon_tiger_*`、`job_run`、`source_status` |
| `data/intraday.sqlite3` | 5 分钟缓存 | `bars(code,frequency,adjustflag,timestamp,…)` + `coverage` |

### 6.2 物化与台账

- 筛选/追踪结果写入「新 run」，完成后切换 `screen_state.active_run_id`，读路径只读已激活 run；
- `job_run` 记录状态机（queued/running/success/failed/skipped）；
- `source_status` 记录每个源的 `data_date / last_ok_at / stale / latency / error`；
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

| 层次 | 手段 | 现状 |
|---|---|---|
| 单元/契约 | pytest（离线、临时 SQLite 夹具） | **467 passed** |
| 架构守卫 | AST 扫描禁止 `backtest5m` 跨包 import；前端静态检查无外链/无内联事件/相对 import 可解析 | 通过 |
| 规则黄金用例 | `tests/test_backtest5m_rules.py`：T+1/佣金/印花税/涨跌停/滑点 | 9 条通过 |
| 第三方规则对账 | `scripts/crosscheck_rules.py`（5/5）、`scripts/crosscheck_rqalpha_daily.py`（费用/T+1 5/5、涨跌停 2/2，另 3 项差异登记） | 通过 |
| 前端交互 | 假 DOM 事件流测试 + 真实浏览器 E2E（开发期） | 通过 |
| 部署 | `deploy/smoke-deploy.sh`：options/run/report(quantstats)/plateau grid+tpe/前端资源/systemd | 通过 |
| 回归 | 推送前 `python -m pytest tests`；部署脚本自动备份代码包 | — |

---

## 11. 已知限制与取舍

1. **数据覆盖**：5 分钟长历史只有 BaoStock；东财仅 31 个交易日、腾讯仅 320 根，且有限流。
2. **TPE 代价**：默认 TPE 省时但热力图稀疏、选参可能与穷举不同；需要完整热力图传 `sampler=grid`。
3. **口径双轨**：`/run` summary 优先 quantstats（252 日），参数高原评分仍用内置 243 日，
   用 `metrics_engine` 标记；跨口径比较需注意。
4. **涨跌停**：只识别「一字板」；RQAlpha 口径允许涨停卖/跌停买，本引擎双向锁，属更保守的差异。
5. **单进程 + SQLite**：适合中小规模研究；并发写与超大数据量需换 PostgreSQL/任务队列。
6. **无应用层登录**：鉴权由 nginx + 知识库门禁负责；应用只监听 127.0.0.1。
7. **未实现**：蒙特卡洛、逐笔撮合、盘口深度、分钟级 RQAlpha 对照（需自建 5 分钟数据源）。

---

## 12. 快速导航

| 想了解 | 看这里 |
|---|---|
| 设计模式、数据库字段 | [ARCHITECTURE.md](ARCHITECTURE.md) |
| 接口参数与返回 | [API.md](API.md) |
| 5 分钟回测口径、参数高原、TPE、报告 | [backtest5m.md](backtest5m.md) |
| 部署、回滚、定时任务 | [OPERATIONS.md](OPERATIONS.md) |
| A 股规则与 RQAlpha 对齐 | [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md) |
| 指标口径审计 | [METRIC-SOURCES.md](METRIC-SOURCES.md) |
| 架构图生成 | `python scripts/gen_architecture.py` |
| 规则自检 | `python scripts/crosscheck_rules.py` |
| RQAlpha 对账 | `python scripts/crosscheck_rqalpha_daily.py [--limit-check]` |
| 部署 | `powershell -NoProfile -ExecutionPolicy Bypass -File deploy/deploy-remote.ps1` |
| 部署冒烟 | `bash deploy/smoke-deploy.sh` |
