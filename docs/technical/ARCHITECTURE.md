# finhub 架构说明（v1）

> 把「网格标的筛选」「单票网格参数/回测」「主力追踪（ETF 申赎 + 龙虎榜）」「ETF 指数重叠」整合为一个模块化单体应用。
> 目标：模块边界清晰、计算可离线测试、数据可追溯、失败可降级、前端只消费 API。
>
> 架构图：[ARCHITECTURE.svg](ARCHITECTURE.svg) / [ARCHITECTURE.png](ARCHITECTURE.png)
> （可用 `python scripts/gen_architecture.py` 重新生成 SVG 与 Mermaid 源码；
> PNG 为同一 SVG 的渲染快照）。Mermaid 源码见 [ARCHITECTURE.mmd](ARCHITECTURE.mmd)。
> **全景与 7 大模块内部下钻 Mermaid 架构图**见 [MODULE-ARCHITECTURE.md](MODULE-ARCHITECTURE.md)。
> 面向新人的完整导读（分层、数据流、开源项目、术语表）见
> [TECH-ARCHITECTURE.md](TECH-ARCHITECTURE.md)。

## 1. 总体分层

```
web/ (显示层)           React + Vite 预构建离线静态包（源码 frontend/，零 CDN）
   │  HTTP /hub/api/v1
api/ (接口层)           FastAPI 路由、Pydantic 契约、鉴权/限流/CSRF、错误映射
   │
services/ (应用层)      用例编排：行情、分析、筛选、追踪、同步、任务、运维
   │
core/ (核心层)          纯计算：指标、网格设计、回测、筛选规则、可转债、ETF 申赎信号、重叠
   │
sources/ (适配层)       腾讯行情 / fuyao / iFinD quantapi / 交易所与指数公司文件
   │
parsing/ (解析层)       HTTP 响应、Excel/JSON 文件 → 规范化领域对象
   │
db/ (数据库模块)        SQLite(WAL) + Repository + UnitOfWork + 迁移 + 备份
```

依赖方向只允许向下：`web → api → services → core → parsing/sources → db`。

`utils/` 是独立于运行时依赖链的客户端/脚本工具包（当前只有 `retry.py`），只依赖
Python 标准库与 `requests`；不 import 任何 `finhub.*` 模块，也不被
`web/api/services/core/parsing/sources/db` 引用，因此不会形成分层反向依赖。

> 架构图左列自上而下与上面这段分层一一对应（显示 → 接口 → 应用 → 核心 → 适配 → 解析 → 数据）；
> `backtest5m/` 是独立包，不在主依赖链上，在图中右列中部单独绘制。
`core` 不导入 FastAPI、requests、sqlite3；`api` 不写 SQL；`web` 不复制业务公式。

中立装配与叶子模块约束：
- `runtime.py` 是运行态单例装配根（DB/Repos/HTTP/Registry/Cache），供 `api/deps.py`、`cli.py` 与 `services/` 共同引用，消除服务层反向依赖 `api/`；
- `models.py`（`Quote`/`Bar`/`InstrumentInfo` DTO）、`units.py`（`fraction_to_pct` 单位换算）与 `core/etf_meta.py`（宽基 ETF 静态元数据 `ETF_META`）均为零内部 `finhub` 依赖的叶子模块，供各层复用而不引入反向依赖；
- `services/intraday_ensure.py` 承接 5 分钟回测缓存补数的 Singleflight 合流、有界排队、冷却与降级编排，`api/routers/backtest.py` 仅保留参数校验、HTTP 响应包装与兼容重导出；
- `core/` 中仅 `core/backtest.py` 允许单向委托 `backtest5m`，其余 `core/` 模块不得依赖 `backtest5m`。

分层 DAG 与边界规则由 `tests/test_architecture_boundaries.py` 通过 Python `ast` 对 `src/finhub/` 自动强制校验（覆盖 `backtest5m/`、`core/`、`db/`、`parsing/`、`services/`、`api/routers/` 禁跨层/禁路由互引/禁直连 `repos.<attr>`、`utils/` 及上述叶子模块）。

`tools/ci/` 是**工程基建辅助包**（当前为 PR 合并后关闭关联 Issue 的解析与 `gh` 编排），
只依赖 Python 标准库，不在上述运行时依赖链上，也不被 `web` / `api` / `services` 引用，不随 `finhub` 业务包打包发布；
它不操作数据库、不读取业务配置。GitHub Actions 的 YAML 仍由维护者维护，开发 Agent
按仓库宪法不得修改 `.github/workflows/`。

`tools/pm/` 是 **PM 工作流辅助包**（Issue 拆单判据的机械校验 + 反馈裁决关闭门禁），
与 `tools/ci/` 同类：只依赖 Python 标准库，不在上述运行时依赖链上，也不被
`web` / `api` / `services` 引用。它只处理 Issue 正文与事件标签（纯字符串/元组），
不读写数据库、不访问网络。PM 提示词 `.agents/prompts/pm.md` 是规则文字来源，
`tools/pm/issue_lint.py` 与 `tools/pm/triage.py` 是可执行契约；两者由
`tests/test_pm_docs_contract.py` 同时锁定，避免“提示词写了、实际 Issue 仍可
超限 / 无证据关闭”的漂移。详见 §13、§14。

## 2. 设计模式

| 模式 | 落点 | 目的 |
|---|---|---|
| Ports & Adapters（六边形） | `sources/base.py` 协议 + 三个实现 | 数据源可替换、可离线测试 |
| Strategy + Chain of Responsibility | `sources/registry.py` 能力链 | 腾讯 → fuyao → iFinD 自动降级 |
| Circuit Breaker + Retry/Backoff | `sources/http.py`、registry | 上游故障不拖垮页面 |
| Repository + Unit of Work | `db/repositories.py` | SQL 集中、事务边界明确 |
| DTO / Schema | `api/schemas.py` | 契约稳定、前端可校验 |
| Service Layer | `services/*` | 编排与纯计算分离 |
| Materialized View（物化结果） | `screen_result`、`overlap_pair`、`etf_flow_signal` | 读路径只查结果表，避免实时重算 |
| Snapshot / Run Ledger | `screen_run`、`job_run`、`source_status` | 每次刷新可追溯、可回滚 |
| Cache-Aside TTL | `services/cache.py` | 行情快照短缓存、K 线中缓存 |
| State Machine | `job_run.status` | queued/running/success/failed/skipped |
| Feature Flag / Config Object | `config.py` | 阈值、数据源开关、路径集中管理 |

## 3. 目录

```
finhub/
├─ pyproject.toml
├─ tools/                  # 工程基建辅助包（不随业务 wheel/sdist 打包发布）
│  ├─ ci/
│  │  ├─ close_linked_issues.py # PR 合并后关闭关联 Issue（纯解析 + gh 编排，标准库）
│  │  ├─ conflict_resolution.py # Dev 冲突解决：标记/保护路径/熔断/lease/输入校验
│  │  └─ rework_push.py    # Dev 返工：fetch/rebase/非 force push + 冲突回写（标准库）
│  └─ pm/
│     ├─ issue_lint.py     # PM Issue 拆单判据：AC≤5/映射/跨层测试清单/回归影响面（标准库）
│     └─ triage.py         # 反馈裁决关闭门禁 + Dev 派单门禁（标准库）
├─ src/finhub/
│  ├─ config.py            # 环境变量、路径、阈值、数据源开关
│  ├─ errors.py            # DomainError / SourceError / NotFound ...
│  ├─ logging.py
│  ├─ models.py            # 零内部依赖领域值对象 DTO（Quote/Bar/InstrumentInfo）
│  ├─ runtime.py           # 中立运行态装配根（DB/Repos/HTTP/Registry/Cache 单例）
│  ├─ units.py             # 零内部依赖纯标准库单位换算工具（fraction_to_pct）
│  ├─ utils/
│  │  └─ retry.py          # 客户端 429/5xx/超时退避（Retry-After + 指数退避 + 抖动）
│  ├─ db/
│  │  ├─ schema.sql        # 全部 DDL（唯一事实来源；作为 package-data 随安装包分发）
│  │  ├─ connection.py     # 连接、PRAGMA、事务、备份
│  │  ├─ migrations.py     # schema_version 迁移
│  │  ├─ common.py         # 共享常量与序列化/时间工具（JSON_FIELDS/PERCENT_FIELDS/now_iso/dumps/loads/row_to_dict）
│  │  ├─ market_repo.py    # Instrument/Bar/Metric 行情与指标仓库
│  │  ├─ screen_repo.py    # Screen 筛选结果与运行账本仓库
│  │  ├─ track_repo.py     # ETF 申赎、指数权重、重叠与龙虎榜仓库
│  │  ├─ user_repo.py      # 用户、Session Cookie 哈希与个人通知设置仓库
│  │  ├─ ops_repo.py       # Ops 运维/任务/锁/通知与 ActiveGrid 仓库
│  │  ├─ juejin_repo.py    # 掘金漏斗批次、结果、纸面追踪与模拟快照仓库
│  │  └─ repositories.py   # 门面与兼容重导出（Repos dataclass + 全部仓库类与共享工具）
│  ├─ parsing/
│  │  ├─ symbols.py        # 代码规范化、交易所推断、thscode
│  │  ├─ tencent.py        # 腾讯行情/K线解析
│  │  ├─ fuyao.py          # fuyao 信封/行情/龙虎榜解析
│  │  ├─ ifind.py          # iFinD quantapi 解析
│  │  └─ files.py          # 中证/国证 Excel、两所份额、净值解析
│  ├─ sources/
│  │  ├─ base.py           # Quote/Bar/Instrument、MarketDataSource、TrackSource
│  │  ├─ http.py           # 有界重试、超时、限速、脱敏日志
│  │  ├─ tencent.py
│  │  ├─ fuyao.py
│  │  ├─ ifind.py
│  │  ├─ csindex.py        # 中证指数月末 closeweight 抓取解析
│  │  ├─ track_feeds.py    # 两所 ETF 份额、天天基金单位净值、国证样本权重在线抓取
│  │  ├─ intraday.py       # 5 分钟缓存：BaoStock → 东方财富 → 腾讯 provider 链
│  │  └─ registry.py       # 能力链、熔断、源状态上报
│  ├─ core/
│  │  ├─ _stats_c.c        # 强制构建的 C99 筛选指标内核（Wilder/ADF/Hurst/OU/ADX；无 GIL；纯 Python 已归档 python-only）
│  │  ├─ indicators.py     # ATR/HV/布林/ADF/Hurst/半衰期/ADX/通道（indicators_stats.py 直接委托 _stats_c）
│  │  ├─ grid.py           # 中轴、间距、主辅网格、资金约束
│  │  ├─ backtest.py       # core 兼容层：单向委托 backtest5m.engine 与统一交易规则解析
│  │  ├─ portfolio.py      # 2~3 只 ETF 组合：公共日对齐、资金分摊、联合净值/Sharpe/相关性
│  │  ├─ plateau.py        # ATR 归一化参数高原（旧 grid 实验模块移植）
│  │  ├─ metrics_canonical.py # 跨页面唯一指标口径（波动/ATR/涨跌幅）
│  │  ├─ active_grid.py    # 实盘网格体检纯计算内核（水位/挂单/偏离/健康度）
│  │  ├─ main_force.py     # 主力追踪静态定义与归因工具
│  │  ├─ market_compare.py # 全市场双时点区间涨跌对比纯计算内核
│  │  ├─ risk.py           # 风险提示
│  │  ├─ market_regime.py  # 市场环境判定器（20日区间强弱 + 5日国家队资金流）
│  │  ├─ screen.py         # 硬过滤、打分、网格建议、理由
│  │  ├─ cb.py             # 可转债条款/债底/YTM/强赎进度/双低
│  │  ├─ etf_flow.py       # 份额变化、z 值、P99、L1/L2 信号
│  │  ├─ etf_meta.py       # 零内部依赖叶子模块：默认追踪池宽基 ETF 静态元数据
│  │  └─ overlap.py        # Σmin、覆盖率、Jaccard、矩阵、行业
│  ├─ backtest5m/          # 独立 5 分钟历史回测（不 import core/services/sources/web）
│  │  ├─ _engine_c.c       # 强制构建的 C99 回测内核（zero-dict 切片仿真、无 GIL；静态回测无 Python 回退）
│  │  ├─ data.py           # 只读 SQLite 5m/daily 缓存（含 raw tuples 快路径）
│  │  ├─ grid.py           # 独立区间/ATR/等比网格（含 precompute_context）
│  │  ├─ engine.py         # T+1、费用、印花税、涨跌停、停牌、滑点、止损、权益；PreparedBars 窗口预编译
│  │  ├─ metrics.py        # 收益/回撤/Sharpe/Calmar/胜率
│  │  ├─ optimizer.py      # optuna TPE 参数搜索（缺包退化网格）
│  │  ├─ params.py         # 环境变量开关、异常类型、参数默认值与校验/解析
│  │  ├─ cache.py          # 进程内有界结果缓存与已打包行情缓存（按水位指纹失效）
│  │  ├─ trade_rules.py    # 股票/ETF/可转债板块推导、涨跌停/税费/手数/T+N 解析与移网建网参数
│  │  ├─ plateau_runner.py # 滚动窗口参数高原运行器（K × 止损扫描、TPE 去偏补测、盲测）
│  │  ├─ optimize_runner.py # 单切分参数搜索运行器（optuna TPE / 网格穷举对照）
│  │  ├─ report_render.py  # HTML 绩效报告格式化、数据提取、内联 SVG 与模板渲染
│  │  ├─ report.py         # HTML 绩效报告门面（路径安全、quantstats 可选集成、build_report）
│  │  ├─ service.py        # 回测编排门面（run_single / 行情载入 / 钩子转发与兼容重导出）
│  │  └─ router.py         # /api/v1/backtest5m/*
│  ├─ services/
│  │  ├─ cache.py
│  │  ├─ auth.py           # 内置多用户认证（scrypt 密码/SHA-256 会话/RBAC/限流）
│  │  ├─ user_notify.py    # 按用户隔离的飞书通知订阅与分流派发
│  │  ├─ active_grid.py    # 实盘网格账本 CRUD 与健康体检编排（按 user_id 隔离）
│  │  ├─ daily_brief.py    # 每日盘后决策简报与国家队盘前快讯组装
│  │  ├─ notify.py         # Webhook SSRF/官方域名白名单校验、脱敏与卡片发送
│  │  ├─ juejin_funnel.py  # 掘金周度双层漏斗、Paper-Track 复盘与仿真汇总
│  │  ├─ backup.py         # SQLite 备份与保留清理
│  │  ├─ market.py         # 行情读取（DB 优先 + 实时补）
│  │  ├─ regime.py         # 市场环境判定编排与 300s TTL 缓存
│  │  ├─ analysis.py       # 单票分析用例
│  │  ├─ screening.py      # 全市场筛选用例
│  │  ├─ tracking_etf.py   # ETF 追踪池/份额净值同步、资金流物化与信号载荷
│  │  ├─ tracking_overlap.py # 指数成分权重同步、重叠矩阵/两两对比与成分穿透
│  │  ├─ tracking_dragon.py # 龙虎榜多榜同步、条目规范化与机构/游资席位合并
│  │  ├─ tracking_main_force.py # 主力驾驶舱聚合、总览、空态契约与四类主力融合
│  │  ├─ tracking.py       # 门面与兼容重导出（rebuild_all + tracking_* 统一编排与钩子透传）
│  │  ├─ portfolio.py      # 组合回测编排：ETF 元数据 + bar_daily:qfq + 重叠诊断
│  │  ├─ sync.py           # 行情/筛选/追踪同步管线
│  │  ├─ jobs.py           # 后台任务、锁、状态机
│  │  ├─ intraday_ensure.py # 5 分钟回测缓存补数协调（Singleflight/有界排队/冷却降级）
│  │  └─ ops.py            # 健康检查、源状态、备份
│  ├─ api/
│  │  ├─ app.py            # create_app、中间件、异常处理
│  │  ├─ deps.py           # FastAPI 依赖注入适配器（委托 runtime.py）
│  │  ├─ schemas.py        # Pydantic 契约
│  │  └─ routers/          # overview/screener/grid/backtest/track/overlap/portfolio/active_grid/juejin/auth/ops
│  └─ web/                 # Vite 构建输出目录（.gitignore 忽略，CI/CD 自动构建部署，源码在 frontend/）
├─ scripts/
│  ├─ close_linked_issues.py # CI 入口：环境变量 → tools.ci.close_linked_issues
│  ├─ rework_push.py       # CI 入口：HEAD_REF → tools.ci.rework_push
│  ├─ migrate_legacy.py    # 迁移旧 screener/ashare 数据
│  ├─ seed_offline_demo.py # 无外网生成最小演示库（finhub.db + intraday.sqlite3）
│  ├─ sync.py              # CLI 同步入口
│  └─ smoke_test.py        # 本地/线上冒烟
├─ tests/                  # 纯离线单测（fixtures）
│  └─ ci/                  # CI 自动化：冲突标记/保护路径/熔断/lease/PR 输入
└─ deploy/                 # systemd、nginx、install/backup
```

## 4. 数据库

- SQLite 单文件 `/srv/finhub/data/finhub.db`，WAL、`synchronous=NORMAL`、`busy_timeout=5000`、`foreign_keys=ON`。
- 写进程只有一个（同步 CLI / 后台任务）；Web 进程只读连接。
- 所有刷新写入「新 run」，完成后切换 `screen_state.active_run_id`，读路径永远读已激活 run，避免半成品。
- 表清单见 `finhub/db/schema.sql`；金额单位统一为元，比例统一为小数（0.0123 = 1.23%）。
  该文件不是 Python 模块，`pyproject.toml` 同时声明 `[tool.setuptools] include-package-data = true`
  与 `[tool.setuptools.package-data] finhub = ["db/schema.sql"]`：
  - wheel 内路径为 `finhub/db/schema.sql`；
  - sdist 内路径为 `finhub-<version>/src/finhub/db/schema.sql`，解包后重新构建 wheel 仍会带上该文件。
  安装后在 `site-packages/finhub/db/schema.sql` 可读；`connection.py` 仍用
  `Path(__file__).with_name("schema.sql")` 定位，源码运行与安装运行一致。
- `Database.init()` 在建立连接前读取 DDL，文件缺失会直接抛 `FileNotFoundError`，不会生成空库。
  CLI 的所有子命令在分发前统一调用 `get_db()`（内部执行一次 `db.init()`），`serve` 的 FastAPI
  lifespan 还会再走同一条 `get_db().init()` 路径，因此 `initdb`、`weekly-notify`、`serve` 的
  可运行性都依赖打包内的 schema.sql。
- 空态语义以 Run Ledger 为唯一口径：`services.screening.last_screen_run_at()` 优先取最近一次
  成功的 `screen` 任务，否则取最新 `screen_run`（已结束用 `finished_at`，运行中用 `started_at`）。
  周报的 `screen_has_run`、`/health.last_screen_run` 与筛选页的 `has_run` 都复用它：
  - 两者皆无（刚 `initdb`）→ 周报写「尚未执行筛选」；筛选页写「尚未执行筛选」，不写「没有符合条件的标的」；
  - 有筛选运行（含运行中、失败但已结束）但 Top 0 → 才写「暂无通过筛选的标的」/「没有符合条件的标的」。
  旧库缺 `screen_run`/`job_run` 表，或 run 的 `started_at`/`finished_at` 都为空时降级为
  `screen_has_run=false`，不让周报预览、健康检查或筛选页整体失败。读周报/列表不会为了
  「补齐状态」而写入新的 run。
- 主力追踪空态语义：`services.tracking.main_force_payload()` 用 `has_sync` 区分「空库尚未同步」
  与「服务异常」。`etf_flow_day` 与 `dragon_tiger_day` 都没有日期（刚 `initdb`）时不再抛
  `DATA_UNAVAILABLE`(503)，而是返回 HTTP 200 的结构化空态：`has_sync=false`、
  `sources={etf:false,dragon:false}`、`date=null`、`dates/forces/clues/etf_items/dragon_items`
  为空数组、`series` 保持空数组与四个主力的空序列，静态 `definitions` 仍保留。任一数据存在时
  返回 `has_sync=true` 与原有驾驶舱内容。
  `has_data` 为同源同值的兼容别名（Issue #76 契约），两字段同时返回，避免客户端二选一。
  单源缺失时 `sources` 对应项为 false，前端对依赖该来源的主力卡片（ETF 缺失时国家队/
  银行险资，龙虎榜缺失时活跃游资）与明细显示「数据源尚未同步」，不把缺失数据误读为 0。
  `definitions` 通过 `core.main_force.force_definitions()` 深拷贝返回，避免下游修改污染
  模块级常量。前端 `#/track` 据此渲染「尚未同步主力追踪数据」空态及 `#/ops`「主力追踪同步」
  入口，并提示可运行 `python -m finhub.cli sync track`；真正的读库/上游异常才走错误态。
  该口径与筛选页 `has_run` 一致：空库不等于业务结论（「没有数据」不是「没有主力资金」）。
- ETF 重叠空态语义：`services.tracking.overlap_indices()` 返回 `has_sync`，值为
  `overlap_dates()` 是否非空（即是否已有 `overlap_pair` 物化结果）。刚 `initdb` 时返回
  `has_sync=false`，同时保留 `weight_date=null`、`dates=[]` 与完整 `indices` 列表；
  同步指数权重并重建重叠后返回 `has_sync=true`。`overlap_pair` / `overlap_matrix` /
  `overlap_members` 在无数据时**继续**抛 `DataUnavailableError`（HTTP 503）或
  `NotFoundError`（404），不因新增 `has_sync` 改成 200 空态——空态判定责任在前端：
  `#/overlap` 先 `await loadIndices()`，`has_sync=false`（或 `dates` 为空且无
  `weight_date`）时不再请求 `/overlap/matrix`、`/overlap/pairs`，而是在
  `#ov-matrix` / `#ov-detail` 展示「尚未同步指数重叠数据」并提供 `#/ops` 与
  「重新加载」入口；只有 `/overlap/indices` 自身失败，或已同步后 matrix/pair 请求
  异常时，才显示「矩阵加载失败」「重叠对比加载失败」错误态与重试按钮。
  该口径与 `#/screener` 的 `has_run`、`#/track` 的 `has_sync` 一致。
- API 单位：为兼容旧 screener 契约，`change_pct`、`vol_ann`、`atr_pct`、`amp20`、`adx` 等字段
  仍返回小数比例，前端统一格式化；新增字段一律用 `_pct` 后缀且为百分数值。
- 时间：`YYYY-MM-DD`（交易日）或 ISO8601 带时区（时间戳）。

## 5. 数据源与降级

| 能力 | 首选 | 备选 | 说明 |
|---|---|---|---|
| 实时快照 | 腾讯 `qt.gtimg.cn` | fuyao `prices/snapshot` | 腾讯批量、低延迟；fuyao 约 0.3–5s |
| 日 K（单票分析） | 腾讯前复权 | fuyao `prices/historical` | 本地 DB 有则先用，缺失才拉 |
| 全市场日 K（筛选） | 本地 DB + 腾讯日 K/批量快照真实成交额 | fuyao `historical-batch` / iFinD `cmd_history_quotation` | `sync_live_bars` 优先合并快照/数据源真实成交额，`backfill_real_amounts` 通过 `fuyao.bars_batch` 自动回补历史估算行，`BarRepository.upsert_prefer_real_many` 保证不逆向覆盖 |
| ETF 份额 | 上交所 `COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L` / 深交所 `scsj_fund_jjgm` | — | T+1 08:30 后定稿，自动补齐缺失交易日 |
| ETF 净值与指数收盘 | 天天基金 `lsjz` / 腾讯日 K | 腾讯不复权收盘兜底 | `upsert_navs` 用 `COALESCE` 合并，避免收盘覆盖单位净值；`index_close` 同步 7 大宽基与 `trade_calendar` |
| 指数成分/权重 | 中证 `closeweight.xls` / 国证 `sample-detail/detail`（`399006` 等） | — | `load_weights_as_of` 兼容不同指数最新权重日期错期 |
| 龙虎榜 | fuyao `special-data/dragon-tiger-list`（`all`/`org`/`hot_money`） | — | `main_force_payload` 合并三榜补全 `org_net_buy` 与 `hot_money_net_buy` |
| 基本面/估值 | iFinD quantapi（可选） | fuyao 估值快照 | 默认不用于批量，节省额度 |
| 5 分钟 K（长历史） | BaoStock `frequency=5` | 东方财富 `klt=5`（近 31 个交易日）→ 腾讯 `mkline`（近 320 根） | 东财/腾讯只补尾部；成交量单位分别为股/手 |

规则：
- 每个源有 `source_status`（data_date、last_ok_at、stale、latency、error）。
- 能力链按配置顺序尝试；网络错误/5xx/限流才切换；参数错误不重试。
- 上游返回 `null` 保留为 null，不补零。
- 所有外部请求必须设超时、User-Agent、有限重试（≤3 次、指数退避）、并发上限。
- 预签名 URL、API Key、token 不写日志、不进前端、不进 Git。

## 6. API 契约（/hub/api/v1）

统一成功信封：

```json
{"ok": true, "data": {...}, "meta": {"schema_version": 1, "generated_at": "...", "as_of": "...", "source": "tencent"}}
```

统一错误：

```json
{"ok": false, "error": {"code": "NOT_FOUND", "message": "..."}}
```

参数校验失败统一由 `api/app.py` 的 `RequestValidationError` 处理器映射为 400
`INVALID_ARGUMENT`：`message` 用中文指出第一个不合法字段（如「代码不能为空」），
不把 Pydantic `errors()` 的 `type`/`loc`/`input`/`ctx` 或原始结构放进 `detail`。
查询参数、路径参数、请求体与非法 JSON 共用这条出口；校验层的 `error` 只有
`code` + `message`，业务层 `FinHubError` 的 `INVALID_ARGUMENT` 才保留 `detail`。

字段中文名集中在 `api/app.py` 的 `_FIELD_LABELS`；`fee`（`backtest5m`）与 `fee_pct`
（`grid`）都是百分比费率但分属不同接口，分别显示为「回测手续费率」「网格佣金费率」。
`backtest5m/router.py` 的请求模型在 API 边界先做与 `service` 一致的 `ge/le` 约束
（资金、K、滑点、涨跌停、印花税、过户费、止损等），非法值不再进入回测；`0` 保留为
「关闭规则」的合法语义。`price_limit_pct` 缺省为 `None`，service 按标的代码调用
`_instrument_trade_rules()` 推导真实板块阈值（主板/普通 ETF 9.9%、创业板/科创板/
科创 ETF/可转债 19.9%、北交所 29.9%），并回填到响应的 `context/config` 与新增的
`resolved`（含 `board`、`board_detected`、`price_limit_source`）；显式传 `0` 仍关闭
涨跌停判断。`GET /backtest5m/trade-rules` 复用同一解析函数但不读行情缓存，部署冒烟
可据此验证本地未缓存的创业板/北交所代码。ST 无法仅凭代码前缀识别，默认按主板
`9.9`，需要时显式传 `5.0`；未知板块同样降级为主板 `9.9`，`board_detected=false`，
不会静默关闭规则。`backtest5m` 仍只依赖自身包，不 import `core/services/sources/web`。
`run_plateau`（grid/tpe）、`run_optimize` 与 `_blind_test` 的所有建格与撮合调用都
透传同一份 `_instrument_trade_rules()`：`lot_size`（股票/ETF 100、可转债 10）、
`t_plus`（股票/ETF 1、可转债 0）与 `auto_base_from_price=config["auto_base_position"]`，
避免可转债在样本内/样本外/盲测之间出现 100 股/T+1 与 10 张/T+0 的口径分裂。
`data.normalize_code` 与 `service._canonical_trade_rule_code` 共用裸代码号段规则：
`11xxxx` → `sh`、`12xxxx` → `sz`、`92xxxx` → `bj`；缓存读取仍拒绝 `bj`。

### 6.1 多标的 ETF 组合联合回测（Stage B3）

`core/portfolio.py` 是纯计算模块，只依赖 `core` 内部实现（`grid_engine`、`backtest`、
`indicators_vol`），不导入 FastAPI / sqlite3 / requests。口径：

- 2~3 只 ETF 先取**公共交易日交集**，再按升序对齐；回测窗默认最近 120 日，
  其前至少保留 60 根日线用于建格，网格区间/档位/每格份数只由这段历史决定，
  窗口内日线仅用于撮合，`lookahead_free=true`；
- 总资金按归一化权重分摊至各腿，分别 `grid_engine.build_grids` +
  `core.backtest.run_backtest`；逐日聚合
  `portfolio_equity = Σ leg_equity`、`portfolio_cash = Σ leg_cash`、
  `portfolio_holdings = Σ leg_holdings`，并返回组合 `annual_pct`（`TRADING_DAYS=243`）、
  `sharpe`、`calmar`、`max_drawdown_pct`、标的两两日收益相关系数矩阵与分散化回撤降幅；
- ETF 腿显式传 `stamp_tax_rate=0.0`、`transfer_fee_pct=0.0`；`core/backtest.py::run_backtest`
  新增的这两个**关键字参数**默认仍是 `STAMP_TAX` 与 `0.0`，因此股票单票回测逐笔结果不变。

`services/portfolio.py` 负责编排：`repos.track.etf_universe()` 提供
`etf_profile.group_id` 与 `MATRIX_CODES` 归属，日线优先读 `bar_daily(adjust="qfq")`；
本地不足最小窗口时按 `prefer_live` 回退行情源并写库。重叠摘要取
`repos.track.overlap_dates()/overlap_pair()`，空库或物化结果缺失时返回
`overlap=null`，不阻断回测；高重叠（`sigma_min >= 0.60` 或 `jaccard >= 0.60`）
附带中文分散度警示。

`GET /api/v1/portfolio/etf-options` 返回 `items/etfs/indices/has_data`；
`POST /api/v1/portfolio/backtest` 在 API 边界校验 2~3 只不重复代码、正权重且
合计为 1（省略则等权）与费率范围，未知 ETF/非法参数统一 400 `INVALID_ARGUMENT`
（中文 message；具体重复/权重原因由服务层返回）。`api/app.py::_FIELD_LABELS`
新增「ETF 代码」「资金权重」「回测窗天数」「买卖价差」等标签。前端
`#/overlap`（`OverlapPage.tsx`）新增「低重叠 ETF 组合回测」面板，并复用
`frontend/src/components/charts/PortfolioEquityChart.tsx` 展示组合联合净值与单腿净值，由 Vite 构建输出至
`src/finhub/web/`（`.gitignore` 忽略，本地与 CI 构建后验证），仍为零外链 CDN / 零内联脚本。

回归锚点：`tests/test_portfolio_core.py`、`tests/test_portfolio_service.py`、
`tests/test_portfolio_api.py`、`tests/test_web_assets.py::test_portfolio_backtest_ui_built_assets_and_zero_cdn`。

5 分钟回测的进程内任务边界：`api/routers/backtest.py::_ENSURE_LOCK` 保证
`POST /backtest5m/ensure` 同一时刻只跑一个补数任务，重复请求返回 400
「已有回测数据补数任务在运行，请稍后重试」；`backtest5m/router.py::_HEAVY_BACKTEST_LOCK`
由 `/backtest5m/plateau` 与 `/backtest5m/optimize` 共用，重复请求返回 409
「已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成」。两把锁都是
`threading.Lock`，只在单个 uvicorn 进程内有效；多 worker 部署必须由外部脚本串行化。

客户端遇到 429/5xx/超时使用 `finhub/utils/retry.py::post_with_backoff`：只重试
429/5xx/超时，不重试 400/403/404/409；有 `Retry-After` 时等待
`min(30, Retry-After) + 0~0.5s` 抖动，否则按 `1/2/4/8s` 指数退避、单次上限 30s、
带 0~0.5s 抖动，最多尝试 5 次。该工具不属于服务端运行链路。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 存活 + DB + 最近任务 |
| GET | `/overview` | 首页聚合 |
| GET | `/screener/assets` | 四类资产统计与数据日期 |
| GET | `/screener/items` | `asset/only_pass/q/sort/order/page/page_size/min_score/waterline` |
| GET | `/screener/items/{asset}/{code}` | 详情 + 250 日序列 |
| GET | `/screener/export` | CSV |
| POST | `/grid/analyze` | 单票网格分析 + 回测 |
| POST | `/grid/sweep` | 参数扫描（gap_scale × stop_loss），返回热力图 |
| POST | `/grid/plateau` | ATR 归一化参数高原（实验）：k 扫描 + 5 分钟触线撮合 |
| GET | `/portfolio/etf-options` | 可参与组合回测的追踪 ETF、`group_id` 指数归属与最小历史窗口 |
| POST | `/portfolio/backtest` | 2~3 只 ETF 组合联合回测：公共日对齐、资金分摊、联合净值、Sharpe/回撤/相关性 + 重叠诊断 |
| GET | `/backtest5m/options` | 独立 5 分钟回测可用代码、默认参数与 `capabilities`（重计算/quantstats 开关） |
| GET | `/backtest5m/trade-rules` | 按代码解析涨跌停/费用规则（不读行情缓存，供冒烟/自检） |
| POST | `/backtest5m/run` | 独立 5 分钟单次回测（T+1/费用/涨跌停/止损/权益；回显 `resolved`） |
| POST | `/backtest5m/plateau` | 独立 5 分钟滚动参数高原（支持 `FINHUB_HEAVY_BACKTEST_ENABLED=0` 一键熔断返回 403） |
| POST | `/backtest5m/optimize` | 参数搜索（支持 `FINHUB_HEAVY_BACKTEST_ENABLED=0` 一键熔断返回 403） |
| POST | `/backtest5m/report` | 生成绩效 HTML 报告（默认 `builtin` 自包含渲染；可选 `auto`/`quantstats`） |
| GET | `/backtest5m/report/{file}` | 下载/预览报告（文件名白名单） |
| GET | `/market/quote` | 实时快照 |
| GET | `/market/regime` | A 股市场环境判定器（20 日区间对比 + 5 日国家队资金流 + 联动参数） |
| GET | `/track/main-force` | 四大主力驾驶舱；空库返回 `has_sync=false` 的 200 空态 |
| GET | `/track/etf/flow` | 某交易日 ETF 申赎明细 |
| GET | `/track/etf/series` | 分组净申赎序列 |
| GET | `/track/etf/signals` | L1/L2 推断线索 |
| GET | `/track/dragon-tiger` | 龙虎榜/机构榜/游资榜 |
| GET | `/overlap/indices` | 可用权重日期与指数清单；空库 `has_sync=false` 的 200 空态 |
| GET | `/overlap/pairs` | 两指数重叠 |
| GET | `/overlap/matrix` | 多指数矩阵 |
| GET | `/overlap/members` | 交集/差集明细（代码、名称，不含权重） |
| GET | `/ops/status` | 源状态、任务、数据日期 |
| POST | `/ops/jobs/{name}` | 触发同步（CSRF + 限流） |
| POST | `/ops/backup` | 触发 SQLite 备份 |

写操作安全与内置多用户认证（Issue #217）：
- **认证与 RBAC**：由应用层中间件与路由依赖统一承载（`src/finhub/services/auth.py`、`src/finhub/api/routers/auth.py`、`src/finhub/db/user_repo.py`），不再依赖 nginx `/_kb_check` 子请求。
  - **存储与加密**：`schema.sql` 新增 `users`、`user_session` 表及 `active_grid.user_id` 外键列与 `idx_active_grid_user_status` 索引。密码使用 stdlib `hashlib.scrypt`（随机 16 字节盐，`scrypt$N$r$p$salt$dk`）与 `hmac.compare_digest` 常时间校验；账号不存在/停用时对启动期随机生成的 `_DUMMY_HASH` 等时校验以防枚举；会话 Cookie 仅在库中存 SHA-256 `token_hash`。
  - **幂等旧库迁移**：`Database.init()` 在执行 `schema.sql` 前先调用 `_ensure_active_grid_user_id()` 为旧库 `active_grid` 补齐 `user_id` 列（防止 `idx_active_grid_user_status` 建索引失败）；随后 `_migrate_multi_user()` 以及首次创建/更新 `root` 用户时自动认领 `user_id IS NULL` 的历史孤立网格。
  - **fail-closed 策略**：`FINHUB_AUTH_ENABLED` 支持 `1`/`0`/`auto`。`auto` 模式下，当 `APP_ENV=production`、`FINHUB_ALLOW_LAN=1` 或 `users` 表非空时强制开启鉴权（未登录返回 `401 UNAUTHORIZED`）；仅在非生产且空库时允许本地匿名降级（`local-dev`）。
  - **Cookie 与限流**：登录签发 `HttpOnly`、`SameSite=Lax` 的 `finhub_session` Cookie，`FINHUB_COOKIE_SECURE=auto` 下依据 `X-Forwarded-Proto: https` 或请求 scheme 动态附带 `Secure`；登录失败按 `(ip, username)` 15 分钟内上限 10 次、按 IP 上限 30 次，超限返回 `429 RATE_LIMITED`。
  - **RBAC 矩阵**：公开接口仅 `/api/v1/health`、`/api/v1/csrf`、`/api/v1/auth/me`、`/api/v1/auth/login`、`/api/v1/auth/logout` 及自带 Bearer 鉴权的 `/api/v1/juejin/worker/*`；`user` 角色可访问看板/筛选/回测/个人 `/api/v1/my-grids` 与 `/api/v1/my-grids/brief`（不含 `env_configured` 与 Webhook 信息）；`/api/v1/ops/*` 与 `/api/v1/auth/users/*` 仅限 `root`（`user` 访问返回 `403 FORBIDDEN`）。
  - **CSRF 与数据隔离**：所有写操作前缀 `/api/v1/ops`、`/api/v1/my-grids`、`/api/v1/auth` 强制校验 `X-CSRF-Token` 与可选 `Origin` 白名单；`active_grid` 读写改删严格按 `user_id` 隔离，跨用户改删返回 `404 NOT_FOUND`；`services/daily_brief.py::build_daily_brief(repos, user_id=None)` 在存在用户时默认仅聚合主 `root` 账号的实盘网格，避免将普通用户网格泄露到定时飞书推送。
- **审计与输入约束**：审计日志 `audit_log.actor` 记录 `<username>@<ip>`；新增 `notify_log` 表、`core/active_grid.py` 纯计算体检内核、`services/active_grid.py` 与 `services/daily_brief.py`（飞书交互卡片推送与按日幂等去重）；其中 `services/active_grid.py` 通过 `metrics_canonical.fraction_to_pct` 将 `metric.atr_pct` 小数比例转换为百分数输出。
- 参数用 Pydantic 限制范围；代码用白名单正则；SQL 全部参数化。
- 回归锚点：`tests/test_auth_and_multiuser.py::test_unauthenticated_protected_apis_return_401_with_security_headers`、`::test_rbac_user_vs_root_permissions`、`::test_active_grid_strict_user_isolation`、`::test_legacy_db_migration_claims_orphan_grids_for_root`。

运维与用户飞书通知严格隔离与多用户订阅（Issue #219）：
- **存储与旧库迁移**：
  - `schema.sql` 新增 `user_notify_setting` 表（`user_id` 主键外键级联、`feishu_webhook`、`notify_daily_brief`、`notify_national_alert`、`notify_juejin_weekly`、`updated_at`）。
  - `notify_log` 新增 `user_id` 可空外键列，唯一索引升级为 `idx_notify_log_sent_unique ON notify_log(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent'`，支持按用户独立幂等去重；`Database.init()` 前置调用 `_ensure_notify_log_user_id()` 自动补列并重建旧版双列唯一索引。
- **Webhook 校验与脱敏**（`src/finhub/services/notify.py`）：
  - `check_feishu_webhook_url()` 在通用 SSRF 公网 IP 校验（`check_webhook_url()`）基础上强制限定飞书/Lark 官方域名白名单（`open.feishu.cn` / `open.larksuite.com`）、固定路径前缀 `/open-apis/bot/v2/hook/`、非空无斜杠 token、`<=256` 字符且无空白/控制字符。
  - `mask_webhook_url()` 对外仅返回脱敏地址（飞书保留域名与末尾 4 位，其他域名脱敏为 `scheme://netloc/****`）；`save_user_notify_settings()` 返回 `None`，避免原始 URL 流入 API 响应或审计日志（`audit_log` 仅记录 `webhook_updated` 与 `has_personal_webhook`）。
- **分流派发与隔离矩阵**（`src/finhub/services/user_notify.py`）：
  - 非 `root` 用户绝不回退到全局环境变量 `FINHUB_NOTIFY_WEBHOOK` / `FINHUB_JUEJIN_WEBHOOK`（`using_env_fallback` 恒为 `False`），未绑定个人 Webhook 时无法测试或发送个人简报（返回 `400`），定时派发时按 `no_webhook` 跳过；`root` 优先使用个人绑定，未绑定时回退环境变量。
  - `daily_brief.build_daily_brief()` 与 `format_daily_brief_markdown()` 通过 `include_ops_alerts` 隔离运维信息：非 `root` 请求/推送强制 `include_ops_alerts=False`（`source_alerts=[]`，不含「数据源异常」且不含他用户网格）；`root` 保持 `include_ops_alerts=True`。
  - `juejin_funnel.format_juejin_weekly_digest()` 通过 `include_ops_details` 输出双版本：`root` 含 `worker_host` 与「本地仿真挂机」运行态；非 `root` 仅含脱敏推荐标的与漏斗统计。
  - `dispatch_daily_brief_all_users()`、`dispatch_national_alert_all_users()`、`dispatch_juejin_weekly_all_users()` 遍历活跃用户独立派发，尊重各自订阅开关，单用户失败异常捕获不阻断其余用户，并按 `(kind, trade_date, user_id)` 独立去重。
- 回归锚点：`tests/test_user_notifications.py::test_check_feishu_webhook_url_accepts_official_hosts`、`::test_check_feishu_webhook_url_rejects_invalid_urls`、`::test_notify_settings_lifecycle_and_env_fallback_isolation`、`::test_brief_and_ops_notify_strict_isolation`、`::test_dispatch_daily_brief_all_users_isolation_resilience_and_dedup`、`::test_dispatch_juejin_weekly_all_users_sanitizes_non_root_edition`、`::test_legacy_notify_log_migration_upgrades_unique_index`。

## 7. 前端

- `/hub/` 单页应用（React 18 + TypeScript + Vite + Tailwind CSS + TanStack Query + React Router），
  源码位于 `frontend/`，由 Vite 构建离线静态产物输出至 `src/finhub/web/`（`.gitignore` 忽略，不提交入库；
  本地开发运行 `cd frontend && npm run build`，CI/CD 在 GitHub Actions Node 22 中自动构建并推送至服务器，零外部 CDN、本地打包字体，生产运行期无需 Node.js）；8 个主导航 Hash 路由：`#/overview`、`#/compare`、`#/screener`、`#/grid`、
  `#/track`、`#/overlap`、`#/ops`、`#/wiki`；`#/backtest` 作为网格分析页的
  5 分钟回测兼容入口保留（复用 `<GridPage defaultMode="5m" />`），因此共 9 条
  Hash 路由。未知路由由 `App.tsx` 回退 `#/overview`。
- 价格/布林/Keltner 通道、120 日收盘+网格档位叠加、5 分钟回测权益/回撤曲线与主力资金趋势图使用按需 tree-shaking 的 **ECharts**；
  参数高原与 `#/overlap` 指数重叠矩阵使用带悬停十字辅助线及阶梯色标的原生交互式 `<svg>` 热力图（`MatrixHeatmapChart.tsx`），
  成分板块与行业分布使用水平堆叠/对照条形图（`OverlapCharts.tsx`）；全站筛选表格全列左对齐；
  零外链 CDN、零内联 `<script>` 与内联 `on*` 事件，严格满足服务端 CSP 策略。
- `#/wiki`「网格百科」是独立知识页（`frontend/src/pages/WikiPage.tsx` + `frontend/src/data/wikiData.js`）：按
  「本质与前提 → 筛选 → 网格构建 → 5 分钟回测 → 组合/追踪/运维 → 术语表」
  六章解释全站维度、指标、方法、精确公式与缩写；内置 3 幅随主题自适应的原生 `<svg>`
  原理图。它**只读前端常量、不调用 API、不复制业务计算**，并通过
  `#/wiki?section=<sec>`（兼容 `ch1`/`chapter-1`）与 `#/wiki?term=<id>`
  定位章节/词条；第六章支持关键词实时搜索与模块标签筛选。
  `wikiData.js` 导出 `resolveSectionId()` / `resolveTermId()` / `filterGlossary()`
  纯函数，页面与测试共用；`tests/test_wiki_page.py` 既静态锁定六章、3 幅 SVG、
  102 个词条（含「量化研究」全流程术语与实战提示）与公式标识，也在 Node 可用时导入上述纯函数，覆盖 `ch1`/`chapter-1`
  别名、非法 section/term 返回 null 的降级、大小写/中文关键词、空结果与
  模块标签组合筛选。口径来源仍以 `core/`、`backtest5m/` 与
  `docs/technical/METRIC-SOURCES.md` 为准。
- 所有页面共享 `AppShell`：桌面端为顶部固定单行导航栏（`56px`，左上角 `reversion` 作为独立主页 `#/` 按钮，居中 8 个主导航带下划线指示，右侧服务健康状态、日/夜主题切换与「开始分析」入口），移动端保留含汉堡抽屉按钮与 `reversion` 标识的抽屉导航；独立主页 `#/`（`HomePage`）仅渲染全幅 3D 透视地形等高线 `ReversionKeyVisual`（HTML5 Canvas 44 层钴蓝—板岩灰回归波场与发光均衡脊，自适应浅/深色主题）与左下角定位简介，`#/overview` 保持独立的市场总览仪表盘；
  `Inter` + `tabular-nums` 等宽数字排版（`@fontsource/inter` 仅打包 Latin 400/500/600/700 四个 `.woff2` 文件，约 96 KB，剔除无用多语种与 `.woff` 子集）、健康检查版本与 `finhub.__version__` 同步、
  加载骨架、错误提示与空状态引导。空态引导与错误态严格分离：筛选页用 `has_run`、
  主力追踪页与 ETF 重叠页用 `has_sync`；空库提示「尚未执行/同步」并给出入口（`#/ops` 或重新加载），
  真实异常才显示红色错误态与重试。`#/overlap` 必须先完成 `/overlap/indices` 判定再通过
  TanStack Query `enabled` 门控决定是否请求 matrix/pairs，避免空库冷启动的 503 红字。
- 列表统一分页（默认 50/页）、排序、搜索防抖；详情用右侧抽屉；`SectionCard` 标题栏配置 `min-w-[180px]` 与可折行操作栏，防止窄屏移动端卡片标题被右侧工具条挤压为竖排单字。
- 免责声明固定可见：研究工具，不构成投资建议。
- `#/grid` 总结看板的未回测估算集中在纯计算模块 `frontend/src/lib/gridSummary.ts`
  （无 React / ECharts / 浏览器依赖，Node 可直接执行）：
  - `buildGeometricLevels()` 镜像 `backtest5m/grid.py::_make_levels` 的**精确等比档位**
    `p_i = lower × (1 + gap)^i`，按 `tick_size` 取整、最高档只卖不买；
  - `summarizeGrid()` 输出 `gridCount`（买档数）、`baseGrids`（`level >= 当前价`
    的买档数）与 `estCapital`（逐买档累计「档位价 × 每手数量 + 佣金 + 过户费」，
    佣金取 `max(金额 × fee_pct%, min_fee)`）；已运行 5 分钟单次回测 / 参数高原 /
    TPE 搜索时优先复用响应的 `buy_levels` / `capital_required`，避免前后端口径漂移；
  - `lotSizeForCode()` 对齐 `backtest5m` 交易规则：可转债 `11xxxx` / `12xxxx`
    为 10 张/手，A 股与 ETF 为 100 股/手；`minFeeErosion()` 在
    `lotCost × fee_pct% < min_fee` 时返回触发门槛金额、实际单边佣金率、
    含印花税/过户费的双边总成本率与「增手数 / 调宽 k」建议，由
    `GridPage.tsx` 在 `#grid-summary` 内渲染 `<InlineNotice tone="warn">`。
  该模块只消费前端展示数据与回测响应，不复制后端建网/撮合逻辑，也不新增 API 或
  `schema.sql` 变更；锚点见 `tests/frontend/test_grid_summary_math.py` 与
  `tests/test_web_assets.py::test_grid_summary_geometric_and_min_fee_guard`。
- **P0.2 前端信息层级精简与实盘参数卡片**：`AppShell` 桌面主导航收敛为 4 个高频入口（`网格筛选`、`单票网格`、`区间对比`、`国家队资金`），`市场总览` / `ETF 重叠` / `网格百科` 收入「更多」下拉菜单，`数据与任务`（`/ops`）置于右上角状态栏旁图标按钮，左上角 `reversion` 仍直达 `#/` 3D 地形主页；`ScreenerPage` 默认选中 `decision`（「精简决策」）列组，展示 `plan_band`、`plan_step` 与 `price_level` 行动信号（全量列与详情抽屉保留）；`TrackPage` 默认聚焦 `national_team` 并通过 `showOtherForces` 按需展开其余主力与龙虎榜；`GridPage` 顶部新增 `#grid-live-order-card`（`frontend/src/lib/liveOrderCard.ts` 提供券商参数/TSV 挂单表复制与逐档展开），原有表单、诊断与总结卡片保持不变；测试锚点见 `tests/frontend/test_p0_ui_streamline.py`。
- **页面组件模块化拆分（Issue #209）**：三大超长页面按职责拆分为单向依赖子组件目录（`pages -> components / hooks / lib / data`，`components -> hooks / lib`，严禁 `components -> pages` 反向导入）：
  - `frontend/src/components/backtest/`：`constants.ts`、`helpers.ts`、`KvList.tsx`、`BacktestSinglePanel.tsx`、`BacktestPlateauPanel.tsx`、`BacktestOptimizePanel.tsx`（由 `BacktestWorkspace.tsx` 编排）；
  - `frontend/src/components/grid/`：`constants.ts`、`GridLiveOrderSection.tsx`、`GridParamForm.tsx`、`GridDiagnosticsSection.tsx`、`GridSummarySection.tsx`（由 `GridPage.tsx` 编排）；
  - `frontend/src/components/screener/`：`constants.ts`、`ScreenerTableSection.tsx`、`ScreenerDetailDrawer.tsx`（由 `ScreenerPage.tsx` 编排）。

## 8. 部署

- 代码 `/srv/finhub`；数据 `/srv/finhub/data`；备份 `/srv/finhub/backup`；密钥 `/etc/finhub/finhub.env`（600）。
- 打包：wheel/sdist 必须包含 `finhub/db/schema.sql`（`package-data` + `include-package-data`）。
  非可编辑安装后 `python -m finhub.cli initdb` 从 `site-packages/finhub/db/schema.sql` 读取 DDL；
  `initdb`、`weekly-notify --dry-run`、`serve` 均依赖该文件，缺失会在启动时 `FileNotFoundError`。
- 打包回归（离网、无需真实发布）：
  ```bash
  python -m pytest -q tests/test_packaging.py
  ```
  该测试真实构建 wheel 与 sdist，校验产物内的 `schema.sql` 与源码逐字节一致、表清单完整
  （含 `instrument`、`bar_daily`、`metric`、`screen_*`、`etf_*`、`index_*`、`overlap_*`、
  `dragon_tiger_*`、`job_*`、`source_status`、`audit_log` 等）；用
  `pip install --no-deps --target` 安装到隔离目录，执行 `initdb`（校验输出 `ok=true`，含幂等二次初始化）、
  `weekly-notify --dry-run`（动态枚举全部业务表，逐行快照断言无 INSERT/UPDATE/DELETE），
  并启动真实 `finhub.cli serve` 子进程探测 `/api/v1/health`、空库读路径，以及
  active/draft 两条 run 下只读 active run。
  负向用例删除已安装的 `schema.sql` 后，分别验证 `initdb`、`weekly-notify --dry-run`、`serve`
  都以 `FileNotFoundError` 非零退出且不生成空库。
- `finhub.service`：`uvicorn finhub.api.app:app --host 127.0.0.1 --port 8200`，`MemoryMax=700M`（`User=ubuntu`，`Group=ubuntu`，`PYTHONPATH=/srv/finhub/src`）。
- nginx `reversion.top /` 直接反代至 `127.0.0.1:8200`，鉴权与 RBAC 由 finhub 内置多用户认证承载；邻近服务 `/kb`、`/capture`、`/mcp` 继续保留 `/_kb_check` 门禁。
- 8 个 systemd 定时器（详情见 `docs/technical/DEPLOYMENT.md`）：`finhub-screen.timer`（工作日 16:52）、`finhub-track.timer`（周二至周六 08:45）、`finhub-dragon.timer`（工作日 19:30）、`finhub-universe.timer`（周日 04:15）、`finhub-backup.timer`（每日 03:40）、`finhub-daily-notify.timer`（工作日 17:10）、`finhub-national-alert.timer`（周二至周六 08:55）、`finhub-juejin-funnel.timer`（每周五 17:30）。
- 已完全脱离旧服务独立运行（不再依赖 `grid` / `screener` / `ashare` 旧库或定时任务）。

### 8.1 CLI 同步与任务命令

`python -m finhub.cli sync <what>` 的 `<what>` 为 `screen|track|overlap|dragon|all`，
与 `services/jobs.py::JOBS` 对齐，且只调用 `services/sync.py`、`screening.py`、
`tracking.py` 中当前存在的函数：

| `what` | 调用链 |
|---|---|
| `screen` | `sync.sync_live_bars(db, repos)`（含腾讯批量快照真实成交额合并、核心指数日线与交易日历、市值与股本同步及 `backfill_real_amounts` 历史估算行补齐） → `screening.run_screen(repos, trigger="cli")`，结果附 `live_bars` |
| `track` | `tracking.sync_track_data(repos)` → `tracking.sync_overlap_weights(repos)` → `tracking.rebuild_all(repos)`，结果附 `track_data` 与 `overlap_weights` |
| `overlap` | `tracking.sync_overlap_weights(repos)` → `tracking.rebuild_overlap(repos)`，结果附 `overlap_weights` |
| `dragon` | `tracking.dragon_tiger_sync(repos)` |
| `all` | `sync.sync_all(db, repos)`；内部按 screen / track / dragon 分阶段隔离异常 |

`sync` 不再接受旧库参数 `--screener-db` / `--ashare-db` / `--ashare-www`；
旧 screener / ashare 数据迁移仍走 `migrate` 子命令，其同名参数保留。
目标清单由 `cli.SYNC_TARGETS` 单一维护，`python -m finhub.cli sync --help` 会列出
`screen|track|overlap|dragon|all` 及各自用途，不再暴露旧库参数。
分支成功时 stdout 输出该分支结果 JSON；领域异常（如 `SourceError`、
`DataUnavailableError`）输出
`{"ok": false, "command": "sync", "what": "<what>", "error": {"code": ..., "message": ..., "detail": ...}}`
并以退出码 1 结束，其它异常映射为 `INTERNAL_ERROR`，CLI 边界不再泄漏裸
`AttributeError` / `TypeError`。未知异常的诊断 traceback 只写 stderr，
stdout 保持为一段可直接 `json.loads` 的 JSON，便于 systemd/定时器消费。
`sync all` 在任一阶段返回 `error` 时仍输出各阶段摘要，但退出码为 1，
便于 systemd 定时器发现部分失败。

`python -m finhub.cli run-job --id <id> --name <name>` 供 Web 后台任务进程调用，
`--id` 与 `--name` 均必填，`name` 必须是 `JOBS` 之一；返回
`{"ok": true, "result": ...}` 或 `{"ok": false, "error": ...}`，失败时退出码 1。
`tests/test_cli_sync.py` 使用替身、不访问网络，覆盖：五个 `sync` 目标的路由与调用顺序；
`sync all` 只传 `(db, repos)` 且部分阶段失败返回 1；领域异常/未知异常都转成结构化
JSON（stdout 可解析、traceback 仅在 stderr）；`sync --help` 的目标清单；
以及 `run-job` 成功/失败时的返回值与退出码。

## 9. 验收

- `pytest -q` 全绿（离线，不访问真实网络）。
- A 股规则自检：`python scripts/crosscheck_rules.py` 5/5 通过（T+1、佣金、印花税、涨跌停、滑点）；
  RQAlpha 费用/T+1 数值对齐：`python scripts/crosscheck_rqalpha_daily.py` 5/5 通过
  （需 `pip install rqalpha` + `rqalpha download-bundle --confirm`）；
  对齐清单见 [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)。
- 旧 screener 5,324 只股票可迁移并复现四类资产通过数；单票分析在固定夹具上复现旧指标。
- 页面可打开 8 个主导航页（含新增 `#/compare` 区间复盘与 `#/wiki` 网格百科；连同 `#/backtest` 兼容入口共 9 条 Hash 路由）；筛选分页/排序/搜索/详情可用；区间复盘依托 `bar_daily(date, adjust, instrument_id, close, volume, amount)` 覆盖索引、跳跃扫描交易日、预序列化 JSON 缓存、`stock_cap` 结束日市值面积映射及单屏上限 120 块下钻裁剪；网格分析返回回测曲线；ETF 申赎与重叠矩阵有数据；百科六章、3 幅 SVG 与术语搜索/定位可用。
- 断网/上游失败时页面仍能读已发布数据，并显示 stale 标记。
- 安全：无密钥入库/入前端；写接口需登录 + CSRF；SQL 注入与路径穿越测试通过。
- 打包：`tests/test_packaging.py` 覆盖 wheel/sdist 内容完整性与源码一致性、隔离安装、
  `initdb` 幂等、`weekly-notify --dry-run` 全表逐行无写库、真实 `serve` 健康探测与
  active run 读路径，以及 schema 缺失时 `initdb`/`weekly-notify`/`serve` 的负向失败。
- 无外网沙箱：`python scripts/seed_offline_demo.py` 生成确定性 `finhub.db` +
  `intraday.sqlite3`，可直接驱动筛选 / 5 分钟回测 / 主力追踪与
  `scripts/verify_concurrency.py`；已有业务库未传 `--force` 时拒绝覆盖。
  工具说明见 [TECHNICAL-MANUAL.md](TECHNICAL-MANUAL.md) §5.5，测试锚点为
  `tests/scripts/test_seed_offline_demo.py`。
- CI 辅助：`tests/unit/test_close_linked_issues_parsing.py`、`tests/integration/test_gh_issue_close.py`
  覆盖关联 Issue 解析、`gh` 失败分类与部分失败退出码；`tests/scripts/test_close_linked_issues.py`
  覆盖 workflow 接线、owner/标签授权护栏、授权退出码矩阵与 7 个端到端场景；`tests/frontend/test_workflow_yaml.py`
  静态校验工作流最小权限与同仓库 head 门禁。工作流文件本身受保护，需维护者审批后修改。

### 9.1 5 分钟回测关键口径的测试锚点（唯一事实来源）

本表是 5 分钟回测「已完成」口径的**唯一证据清单**。`ROADMAP.md`、`BACKLOG.md`、
`backtest5m.md`、`API_SPEC.md` 只引用本节，不再各自维护完整测试名列表，避免同一口径
在多份文档间漂移。

**Issue #133 引擎预编译模型**：`backtest5m/engine.py` 新增只读
`PreparedBars` 与 `prepare_bars(klines)`，一次性解包 OHLCV / 交易日 / 时间戳，
预计算前一交易日收盘价与交易日数；`run_backtest` 兼容 `list[dict]`（内部预编译）
与 `PreparedBars`。热循环以 `holding_shares` / `holding_cost` 标量与
`min_sell_level` 剪枝维护权益、浮盈与高水位，只在成交时更新；开盘跳空卖出仅在
`o >= min_sell_level` 时遍历持仓键；`daily_equity_only=True` 只在换日与最后
一根 bar 写入日末净值点。`service.run_plateau` / `run_optimize` 每个滚动窗口
只预编译样本内 / 样本外各一次，跨全部 TPE / 网格试验复用；`_load_series` 通过
`data.load_bars_with_adjustflag` 一次连接带回 5m / 日线复权标记，结果组装不再
重复调用 `data.adjustflag_for`。该优化仍局限在独立包内，不新增依赖、不改响应
字段；离线合成基准（3 年 34,560 根 5m、单窗口 4,224 根 × 24 次试验）本机
0.783s → 0.268s（2.92x，-65.7%），详见 `backtest5m.md` §8.1。

| 口径 | 测试用例 |
|---|---|
| 未指定 `price_limit_pct` 时按板块推导 | `tests/test_backtest5m_limit_pct.py::test_default_limit_pct_by_board` |
| 交易规则纯解析覆盖主板/创业板/科创板/北交所/ETF/可转债与未知代码 | `tests/test_price_limit_resolve.py::test_resolve_trade_rules_by_board` |
| `/run` 回显 `resolved.price_limit_pct` 且与 `context/config` 同值 | `tests/test_backtest5m_run_price_limit.py::test_run_response_echoes_resolved_board_default` |
| 无行情缓存时 `/trade-rules` 仍可验证各板块阈值 | `tests/test_backtest5m_run_price_limit.py::test_trade_rules_endpoint_works_without_market_cache` |
| `/run` 使用解析后的板块阈值锁死一字涨停日 | `tests/test_backtest5m_run_price_limit.py::test_run_uses_resolved_limit_for_one_word_limit_up` |
| 带前缀未知板块降级为主板 9.9% | `tests/test_backtest5m_limit_pct.py::test_unknown_prefixed_code_falls_back` |
| 无 `sh.`/`sz.` 前缀的裸代码按股票兼容（同时断言 `transfer_fee_pct == 0.001`） | `tests/test_backtest5m_limit_pct.py::test_bare_code_handling` |
| ST 显式覆盖为 5.0% | `tests/test_backtest5m_limit_pct.py::test_st_limit_requires_explicit_override` |
| ST 显式 5.0% 时 -5% 一字板被引擎锁死 | `tests/test_backtest5m_rules.py::test_st_explicit_5pct_limit_locks_minus_5pct_one_word_bar` |
| ST 显式 0 关闭涨跌停，同时保留 `default_limit_pct` 供审计 | `tests/test_backtest5m_limit_pct.py::test_st_explicit_zero_disables_limit` |
| 显式 0 关闭涨跌停（成长板块），同时保留板块默认值 | `tests/test_backtest5m_limit_pct.py::test_explicit_zero_disables_limit_even_for_growth_board` |
| 板块默认阈值真正用于一字板判定（端到端） | `tests/test_backtest5m_limit_pct.py::test_growth_board_default_limit_blocks_flat_limit_up_bar` |
| 默认 `min_oos_days=30` 且可覆盖 | `tests/test_config_defaults.py::test_min_oos_days_default_30`、`::test_min_oos_days_can_be_overridden` |
| API 契约默认值直接引用 service 常量 | `tests/test_config_defaults.py::test_router_defaults_match_service_constants` |
| `min_oos_days=0` 表示不设最低覆盖；负数/超上限被 API 拒绝，service 运行时拒绝负数 | `tests/test_config_defaults.py::test_min_oos_days_zero_disables_minimum_and_invalid_values_rejected`、`::test_min_oos_days_service_rejects_negative` |
| 印花税税率锁定为 `0.0005` | `tests/test_fees.py::test_stamp_tax_rate_is_0_0005` |
| 过户费每边 0.001%、买卖各计一次；`test_transfer_fee_is_not_charged_on_stamp_tax` 显式守卫 `STAMP_TAX == 0.0005`，印花税口径变更时须同步 `0.102` 期望值 | `tests/test_fees.py::test_transfer_fee_single_side`、`::test_transfer_fee_defaults_by_instrument`、`::test_transfer_fee_is_not_charged_on_stamp_tax` |
| 逐笔成交明细按每边 0.001% 计过户费 | `tests/test_backtest5m_rules.py::test_transfer_fee_is_charged_per_side_at_0_001_pct` |
| 429/5xx/超时退避、`Retry-After`、429 无头抖动、最多 5 次 | `tests/unit/test_backoff.py::test_retry_matrix`、`::test_retry_after_is_capped_and_jittered`、`::test_429_without_retry_after_uses_exponential_backoff`、`::test_429_without_retry_after_jitter_stays_within_prd_range`、`::test_max_five_attempts_even_if_caller_asks_more` |
| 4~8 路并发 `/run` 与客户端 429 退避 | `tests/test_backtest5m_concurrent.py::test_4_to_8_parallel_runs_with_backoff`、`::test_parallel_run_endpoint_handles_4_and_8_workers` |
| `ensure` 同标的 Singleflight 合并、跨标的有界排队超时返回 409（含 `Retry-After`）、增量补数 15 分钟冷却与失败降级 | `tests/test_backtest5m_concurrent.py::test_ensure_lock_rejects_with_conflict_on_timeout`、`::test_ensure_endpoint_coalesces_same_code_singleflight`、`::test_ensure_endpoint_queues_different_codes_and_returns_409_on_timeout`、`::test_ensure_incremental_cooldown_and_fail_open` |
| 参数高原/搜索 `LOWER_IS_BETTER` 方向一致性、`sampler=auto` 阈值切换（1000 组合）、TPE 全窗口去偏补测与热力图格子和穷举比特级一致、`max_gap_pct` 可调放宽格距上限、`_SERIES_CACHE` 水位缓存、`single_lot` 路由一致、无损剪枝等价与水位 LRU 缓存 | `tests/test_backtest5m_plateau_accuracy.py::test_metrics_aggregate_worst_respects_lower_is_better`、`::test_optimizer_minimize_finds_smallest_value`、`::test_optimize_and_plateau_minimize_max_drawdown_pct`、`::test_plateau_auto_sampler_switches_at_threshold`、`::test_tpe_plateau_backfills_locked_candidates_to_full_fold_count`、`::test_tpe_plateau_heatmap_cells_match_grid_bit_for_bit`、`::test_configurable_max_gap_pct_unlocks_wide_grids_across_pipeline`、`::test_series_cache_reuses_packed_bars_and_invalidates_on_db_update`、`::test_single_lot_router_defaults_match_between_run_and_plateau`、`::test_lossless_dedup_matches_unpruned_grid_bit_for_bit`、`::test_result_lru_cache_hits_and_invalidates_on_db_update`、`::test_intraday_repository_ensure_symbol_batches_single_session` |
| T+1：当日买入不可当日卖出，逐笔按同档位最近买入日校验 | `tests/test_backtest5m_rules.py::test_same_day_buy_cannot_be_sold` |
| 可转债 `lot_size=10` / `t_plus=0` 在参数高原 grid/tpe 的样本内、样本外与盲测全链路透传 | `tests/test_backtest5m_service.py::test_plateau_propagates_cb_lot_size_and_t_plus` |
| `auto_base_position` 在参数高原 grid/tpe 的样本内、样本外与盲测口径一致 | `tests/test_backtest5m_service.py::test_plateau_grid_and_tpe_respect_auto_base_position` |
| 参数搜索样本内与样本外一致透传可转债 `lot_size=10` / `t_plus=0` | `tests/test_backtest5m_service.py::test_optimize_propagates_cb_lot_size_and_t_plus` |
| 裸代码 `11xxxx` → `sh`、`92xxxx` → `bj` 并按缓存不支持 `bj` 报错 | `tests/test_backtest5m_data.py::test_normalize_code_cb_sh_and_bj_92` |
| 停牌 `volume=0` 不撮合，仅记录权益 | `tests/test_backtest5m_rules.py::test_zero_volume_suspended_bar_does_not_trade` |
| 停牌 bar 阻断止损清仓，复牌后才清仓 | `tests/test_backtest5m_rules.py::test_zero_volume_bar_blocks_stop_liquidation` |
| `volume` 字段缺失时兼容历史调用方 | `tests/test_backtest5m_rules.py::test_missing_volume_field_keeps_legacy_matching` |
| 一字板 / 滑点 / 止损 | `tests/test_backtest5m_rules.py`（PRD 逐条映射见 `API_SPEC.md`） |
| 引擎 `PreparedBars` 与旧 `list[dict]` 逐字段等价，且与 Issue #133 前旧实现黄金快照逐笔一致 | `tests/test_backtest5m_equivalence.py::test_prepared_bars_matches_list_input_exactly`、`::test_engine_matches_legacy_snapshot` |
| 热循环函数调用数相对基线下降 ≥2.5x，峰值内存增量 ≤20MB | `tests/test_backtest5m_performance.py::test_hot_loop_call_count_and_memory_budget` |
| 移网仅在连续 N 个交易日脱离区间后、用触发日及之前日线于次日开盘前重算（零未来函数） | `tests/test_backtest5m_reanchor.py::test_reanchor_triggers_after_n_days_without_lookahead` |
| 移网换手计入全部费用、遵守 T+1 并保持权益恒等式 | `tests/test_backtest5m_reanchor.py::test_reanchor_respects_costs_t_plus_and_equity_invariant` |
| `/run` 移网参数中文 400 与 `reanchor_*` 诊断字段 | `tests/test_backtest5m_router.py::test_run_reanchor_params_validation_and_diagnostics` |
| 前端移网控件、换手成本展示与离线构建产物 | `tests/test_web_assets.py::test_backtest_page_reanchor_controls` |
| 参数高原 / 参数搜索窗口级预编译复用，结果组装零重复 `adjustflag_for` DB IO | `tests/test_backtest5m_prepared_service.py::test_plateau_precompiles_once_per_window_and_reuses_across_trials`、`::test_optimize_precompiles_in_sample_and_oos_once`、`::test_load_series_returns_adjustflags_without_extra_connection` |
| 重计算门禁（`FINHUB_HEAVY_BACKTEST_ENABLED=0` 下 `/plateau` 与 `/optimize` 返回 403，默认开启）与 `FINHUB_QUANTSTATS_ENABLED=0` 禁用 | `tests/test_backtest5m_router.py::test_production_heavy_backtest_guard_and_override`、`tests/test_backtest5m_report.py::test_quantstats_disabled_by_env_never_imports`、`tests/test_backtest5m_service.py::test_run_single_respects_quantstats_disable_in_production` |
| `core/backtest.py` 单向委托 `backtest5m/engine.py` 收敛双份引擎 | `tests/test_grid_backtest.py::test_core_backtest_converged_with_backtest5m_engine` |
| C99 `_engine_c` / `_stats_c` 强制启用验证与黄金快照等价、zero-dict 与 PreparedBars 高原一致、多资产 `compute_metrics` / tuple / `canonical_override` 一致及 `setup.py` `optional=False` 守卫（纯 Python 基线已归档 `python-only` 分支）；5,300 只×750 根筛选核心 20.50 s → 0.149 s（137.6×），300 只端到端峰值 tracemalloc 52.2 MB | `tests/test_native_acceleration.py::test_backtest5m_c_matches_legacy_snapshot_and_invariants`、`::test_backtest5m_plateau_zero_dict_matches_prepared_c`、`::test_stats_c_dict_matches_tuple_and_canonical_across_stocks`、`::test_native_c_extensions_are_mandatory` |
| §9.1 自身每条锚点都可解析到真实测试函数 | `tests/test_docs_evidence.py::test_architecture_evidence_ids_exist` |
| 文档（technical/product/pm prompt）引用的测试文件与函数均真实存在 | `tests/test_docs_evidence.py::test_all_doc_test_references_exist` |

ROADMAP 的「已完成」项、`BACKLOG.md` 的「已合入项」都必须引用本节；
只有文档、没有可复跑证据的条目不得勾选完成。

## 10. CI 辅助：PR 合并后关闭关联 Issue

实现：`tools/ci/close_linked_issues.py`；CLI 包装：`scripts/close_linked_issues.py`；
工作流：`.github/workflows/close-linked-issues.yml`（维护者维护，开发 Agent 不修改）。
PR #47 起 workflow 直接执行 `python3 scripts/close_linked_issues.py`，不再内联 Python；
授权护栏（owner / `auto-close` 标签）位于脚本侧，因此无需改动受保护的 workflow 即可生效。

### 10.1 输入与候选规则

工作流在 `pull_request.closed` 且 `merged == true` 时注入：

| 环境变量 | 来源 | 用途 |
|---|---|---|
| `PR_NUM` | `github.event.pull_request.number` | 关闭评论中的 PR 编号；缺失时脚本退出码 2 |
| `HEAD_REF` | `github.event.pull_request.head.ref` | 分支名候选 |
| `PR_TITLE` / `PR_BODY` | 同名事件字段 | 关键字候选 |
| `GITHUB_ACTOR` | Actions 内置 | 合入者登录名（owner 授权） |
| `GITHUB_REPOSITORY` | Actions 内置（`owner/repo`） | 解析 owner；缺失且非本地时 fail-closed |

`extract_candidates(head_ref, title, body) -> set[str]` 的规则：

1. **分支名**：`(?:^|/)issue-(\d+)(?=$|[-_/])`。`issue-42-fix`、`feat/issue-42` 命中；
   `hotfix-issue-99`、`issue-42foo`、`issue-123-hotfix-issue-456` 中的 `456` 不命中。
2. **标题/正文**：只识别 `close/closes/closed`、`fix/fixes/fixed`、
   `resolve/resolves/resolved` 后紧邻的 `#N` 列表；支持 `Closes #1, fixes #2`、
   `fixes: #3`、`closes #1, #2`、`closes #10 and #2`，大小写不敏感。
3. **不解析** `(#38)`：GitHub squash-merge 会在标题末尾放 PR 自身编号，把它当 Issue
   会误关 PR（安全缺陷 P0-2）。
4. **代码块**：三反引号 / 三波浪号围栏（含未闭合围栏）与行内反引号内容不解析，避免示例文本误关。
5. 编号去前导零后按整数排序（`{"10","2"}` → `["2","10"]`）。

### 10.2 `gh` 调用与失败语义

先做授权探测（仅当合入者不是 owner 时）：

1. `gh pr view <PR_NUM> --json labels,mergedBy`
   - `mergedBy.login == owner`（Auto-Merge 机器人替 owner 合入）→ 允许；
   - PR 带 `auto-close` 标签 → 允许；
   - 命令失败、JSON 非法或既非 owner 也无标签 → 拒绝并跳过全部 Issue；
     元数据读取失败时退出码 1（fail-closed），避免无法校验时误关。

授权通过后，对每个候选依次执行：

1. `gh issue view <n> --json number,state,title,isPullRequest`
   - `isPullRequest=true` → 跳过，绝不 `close`；
   - `state != OPEN` → 跳过；
   - 退出码非零且 stderr 属于 Issue not found（`not found` / `could not resolve to an issue` /
     `no issue with number` / HTTP 404）→ 视为非 Issue，跳过。这组标记只用于
     `gh issue view`，不用于 `gh pr view`；
   - stderr 同时含 `Unknown JSON field` 与 `isPullRequest`（GitHub-hosted runner 的
     `gh` 不认识该字段，整条命令失败，JSON 里不会出现该键）→ 用
     `number,state,title` 重试，再用 `gh pr view <n> --json number` 区分 PR：
     PR 存在则跳过；stderr 含 `could not resolve to a PullRequest` 才按普通 Issue 继续；
     `HTTP 404: Not Found`、鉴权、限流、网络或其它文案一律记失败，不关闭（fail-closed）。
     其它字段的 `Unknown JSON field` 不触发这次降级；
   - 其它非零（限流、401、网络）→ 记录失败并继续处理其余候选，最终退出码 1，
     不再静默吞掉（P1-1）。
2. `gh issue edit <n> --remove-label in-progress`：尽力而为，失败只告警，不阻断关闭。
3. `gh issue close <n> --comment "已随 PR #<num> 合入 main，自动关闭。"`
   - 单个失败不中断循环，全部处理完后汇总失败编号并退出 1（P1-2）。

退出码语义（区分“有权但无权关闭”和“无法校验授权”）：

- `0`：全部成功、无可关闭项，或**授权判断完成但合入者无权**（owner 存在、协作者无
  `auto-close` 标签）而安静跳过——协作者正常合入不应让 workflow 失败；
- `1`：**授权无法完成**（缺 `GITHUB_REPOSITORY`、`gh pr view` 非零/非法 JSON）或
  查询/解析/关闭失败；
- `2`：缺少 `PR_NUM`。

### 10.3 权限与可测性

- `close-linked-issues.yml` 的最小权限：`contents: read`（checkout）、
  `issues: write`（关闭/改标签）、`pull-requests: read`（读取标签与 mergedBy）。
  **checkout 是必需的**：workflow 执行的是仓库内的 `scripts/close_linked_issues.py`，
  且该脚本通过 `Path(__file__)` 定位并导入 `tools/ci/close_linked_issues.py`；
  不 checkout 时 runner 上没有这两个文件，直接 `FileNotFoundError`。这与旧版内联
  Python（无需 checkout）不同。
- `auto-merge.yml` 需要 `contents: write` + `pull-requests: write` 才能开启
  auto-merge；`tests/scripts/test_close_linked_issues.py` 对其做静态断言。
- 执行器可注入：`close_linked_issues(..., runner=...)`、`main(..., actor=...,
  repository=...)`，默认读环境变量 / `subprocess.run`；测试用
  `unittest.mock.patch("subprocess.run")` 模拟 `gh`，不访问网络。
- **禁止注入授权依据**：`main()` 不接受 `labels` / `merged_by` 参数；非 owner
  的标签与合入者信息只能由 `_load_pr_metadata()` 调用 `gh pr view` 获得，
  防止测试或调用方用注入值绕过 fail-closed 分支。
- `parse_pr_metadata` 严格校验 `labels` 元素（必须是字符串或含非空 `name` 的对象）
  与 `mergedBy.login` 类型；`null`/缺失 `mergedBy` 按未合入处理，其它非法类型抛
  `ValueError`，由 `_load_pr_metadata` 转为退出码 1。
- 已知限制：`isPullRequest` 依赖较新的 GitHub CLI；字段缺失时按 `false` 处理，
  因此 CI 应固定/升级 `gh` 版本。代码块内关键字按设计不解析，需在正文外的
  显式 `Closes #N` 中声明关联。

### 10.4 授权模型（PR #47 P0-3）

`authorize_close(actor=..., repository=..., labels=..., merged_by=...)` 的判定顺序：

1. `GITHUB_ACTOR` 等于 `owner` → 允许；
2. PR 的 `mergedBy` 等于 `owner` → 允许（覆盖 Auto-Merge 机器人替 owner 合入）；
3. PR 显式带 `auto-close` 标签 → 允许（协作者需显式 opt-in，便于审计）；
4. 其余拒绝；缺少 `GITHUB_REPOSITORY` 或授权元数据读取失败时 fail-closed（退出 1）。

这样即使 `close-linked-issues.yml` 的 `if` 只校验同仓库分支（不再校验
`github.actor == repo_owner`），脚本侧仍保留等价护栏：协作者在 PR 正文写
`closes #123` 不会关闭他人负责的 Issue。

本地排障仅在**未设置 `CI` 且缺少 `GITHUB_ACTOR`/`GITHUB_REPOSITORY`** 时放行并
打印“本地运行”告警；若 `CI=true` 但身份变量缺失，仍按 fail-closed 返回 1，
避免 CI 误配置时静默越权。该行为由
`test_local_troubleshooting_is_allowed_with_warning` 与
`test_ci_without_identity_fails_closed` 锁定。

`authorize_close(..., local=True)` 的 `local` 分支**只在无法从 `repository`
解析 owner 时生效**；一旦提供合法 `owner/repo`，即使 `local=True` 也必须走
owner / `mergedBy` / `auto-close` 校验，由
`test_authorize_close_local_true_with_repository_still_checks_owner` 锁定。

**治理边界（PR #48 QA P2-2）**：本节描述的 CI 授权模型属于研发流程自动化，
由本文件独立治理，PRD §2 的 AC-1～AC-4（网格筛选 / T+1 回测 / 增量同步 /
数据源状态）不覆盖、也不作为本模块的验收锚点；涉及产品功能的授权变更仍需
回到 PRD 补充 AC。

### 10.5 `GH_PAT` 策略（`auto-merge.yml`）

`auto-merge.yml` 使用 `GH_TOKEN: ${{ secrets.GH_PAT || secrets.GITHUB_TOKEN }}`：

- **为什么需要 PAT**：用 `GITHUB_TOKEN` 执行 `gh pr merge --auto` 后，由该 token
  触发的后续事件不会再次触发下游 workflow（GitHub 防止递归触发的官方限制），
  CI/通知会静默失效；因此优先使用 `GH_PAT`。
- **最小 scope**：`GH_PAT` 只授予 `contents: write`（删除合入分支）与
  `pull-requests: write`（开启 auto-merge）；不得授予 `repo` 全权限、`admin:*`
  或组织级权限。建议使用 fine-grained PAT，仅限本仓库。
- **回退**：`GH_PAT` 未配置时回退 `GITHUB_TOKEN`，auto-merge 仍可用，但下游
  workflow 可能不触发；这是可接受的降级，不应把回退当作 PAT 的替代。
- **维护者动作**：workflow 受 `.github/CODEOWNERS` 保护，开发 Agent 不修改；
  维护者需在 `auto-merge.yml` 顶部补充下述注释并定期轮换 PAT：

  ```yaml
  # PAT required to trigger downstream workflows: events created with GITHUB_TOKEN
  # never trigger another workflow. GH_PAT is fine-grained and limited to this
  # repository with contents: write + pull-requests: write only.
  env:
    GH_TOKEN: ${{ secrets.GH_PAT || secrets.GITHUB_TOKEN }}
  ```

  本节的静态断言（`tests/scripts/test_close_linked_issues.py`）会校验文档中的
  `GH_PAT`、`contents: write`、`pull-requests: write` 与“下游 workflow”说明。

## 11. CI 辅助：Dev 返工分支的安全 rebase + 非 force push

实现：`tools/ci/rework_push.py`；CLI 包装：`scripts/rework_push.py`。

**接线状态（PR #65 第 2/3 轮返工）**：本模块与测试已在 `tools/ci/`、`tests/`
落地，但**尚未接入生产 workflow**。`.github/workflows/agent-dev-rework.yml`
受 `.github/CODEOWNERS` 保护，开发 Agent 不修改；第 1 轮返工曾在其中内联
fetch/rebase 循环，本轮已将其**恢复为 `origin/main` 原状**（仅保留
`git push origin "${HEAD_REF}"`），因此分支 diff 不再包含任何 workflow
改动，也不存在“文档说未接线、diff 里却有半成品内联段”的中间态。P1/P2 在
生产路径仍未生效，本 PR 不声称已修复，需维护者按 §11.4 接线后才生效。

### 11.1 编排与重试语义

`rebase_and_push(head_ref, *, pr_number, max_attempts, runner, commenter, cwd, out) -> int`
每次尝试依次执行：

1. `git fetch origin <head_ref>`；失败立即退出 1（不把网络错误误报成冲突，
   也不进入 rebase/push）。
2. `git rebase origin/<head_ref>`；失败进入冲突分支（见 11.2）。
3. `git status --porcelain` 必须为空，否则退出 1 且**不 push**
   （防止半解决冲突/autostash 残留被提交掩盖）；`git status` 自身失败同样
   退出 1 且不 push。
4. `git push origin HEAD:<head_ref>`：命令中**没有** `--force` / `-f`；
   只有远端领先（non-fast-forward）才进入下一轮，其它错误一次即失败。

`git push` 失败分类由 `classify_push_failure(stderr, stdout)` 完成。判定
**有严格顺序**：先匹配不可重试特征，再匹配远端领先特征。原因是部分 git 版本
在 pre-receive hook 拒绝时也会附带 `fetch first` hint；若先匹配 non-FF，会把
hook 拒绝误判成可重试。

| 输出特征 | `retryable` | 处理 |
|---|---|---|
| `remote rejected` / `pre-receive hook declined` / `hook declined` / `protected branch` / `GH006` / 权限/鉴权/网络（`permission to`、`authentication failed`、`fatal: unable to access` 等） | `False` | 立即退出 1，即使同一输出里带有 `fetch first` hint |
| `non-fast-forward` / `fetch first` / `remote contains work that you do not have locally` / `tip of your current branch is behind` | `True` | 告警后重新 fetch + rebase，最多 `MAX_PUSH_RETRIES` 次 |
| 仅 `failed to push some refs` / 其它未知输出 | `False` | 立即退出 1，日志标明“不是 non-fast-forward”，不再空转 |

重试次数是**总尝试次数**（含第一次），由 `MAX_PUSH_RETRIES` 注入，默认
`DEFAULT_MAX_PUSH_RETRIES = 2`；缺失、空串、非整数、小于 1 都回退默认值。
循环耗尽后退出 1 并明确“远端持续前进，未 force 覆盖远端”。

### 11.2 冲突闭环（P1）

rebase 冲突时在 `git rebase --abort` **之前**读取
`git diff --name-only --diff-filter=U`，然后：

1. `git rebase --abort`（失败仅告警，仍继续回写评论）；
2. `gh pr comment <PR_NUM> --body <body>`，body 以
   `<!-- [DEV-REWORK-CONFLICT] -->` 开头，包含分支名、冲突文件清单、最近一次
   git 输出与“未推送、未覆盖远端”的结论；QA 可 grep 该 marker 区分“冲突”
   与“dsh 崩溃”；
3. 退出 1。评论发送失败只告警，不改变退出码（冲突本身必须让 job 失败）。

评论构造为纯函数 `conflict_comment_body(head_ref, conflict_files, detail)`，
默认 `gh` 调用可被 `commenter` 注入替换；`PR_NUM` 缺失时仅把冲突详情打印到
日志，不调用 `gh`。

### 11.3 输入、退出码与安全

`main()` 读取：

| 环境变量 | 必需 | 用途 |
|---|---|---|
| `HEAD_REF` | 是 | 分支名；缺失/非法退出 2 |
| `PR_NUM` | 冲突回写用 | `gh pr comment` 目标；缺失时只打印冲突详情 |
| `MAX_PUSH_RETRIES` | 否 | 总尝试次数，默认 2 |

`is_valid_head_ref()` 按 `git check-ref-format` 的常用规则拒绝：空值、长度
超过 255、以 `-` 开头、空白/控制字符、`~^:?*[\`、`..`、`//`、`@{`、单独的
`@`、任一组件以 `.` 开头或结尾、任一组件以 `.lock` 结尾（大小写不敏感）、
首尾 `/`。它只接受 ASCII 字母数字与 `._/-`，既防参数注入，也避免
`git fetch <非法 ref>` 报难以定位的 `invalid refspec`。退出码：

- `0`：推送成功；
- `1`：fetch 失败/rebase 冲突/push 失败/工作区脏/`git status` 失败；
- `2`：缺少或非法 `HEAD_REF`。

### 11.4 测试覆盖与维护者接线

**测试覆盖（只证明模块自身行为，不代表生产已修复）**。测试文件为
`tests/scripts/test_rework_push.py`，QA 点名的 P2-1 ~ P2-4 与场景 A/B/C/D
逐条对应如下（用例名可直接 `pytest -k` 复跑）：

| 用例 | 断言要点 |
|---|---|
| `test_hook_rejection_with_fetch_first_hint_is_not_retryable` | P2-1 精确交叉输入：同一 stderr 同时含 `! [remote rejected] ... (pre-receive hook declined)`、`failed to push some refs` 与 `fetch first` hint；断言 `retryable is False` 且 `reason == "push-rejected"` |
| `test_non_retryable_markers_win_over_non_ff_hint` | P2-1 参数化扩展：remote rejected / protected branch / 权限拒绝 / 网络错误分别叠加 `fetch first` 或 `tip ... behind`，均不可重试 |
| `test_is_valid_head_ref_qa_table` | P2-2 参数化验收表：`fix/x` True；`-x`、`a..b`、`a//b`、`a/.b`、`a/b.`、`a/b.lock`、`a/B.LOCK`、`a@{1}`、`@`、`a b`、`a\x00b`、`a`×256、空串全部 False |
| `test_valid_head_refs` / `test_invalid_head_refs` | ref 规则的补充正反例（含 `--upload-pack=evil`、首尾 `/`、反斜杠等） |
| `test_default_retries_means_two_push_attempts` | P2-3 默认 `MAX_PUSH_RETRIES`（2）是总尝试次数：fake runner 记录 `git push` 恰好 2 次后退出 1，日志含“连续 2 次” |
| `test_main_invalid_max_retries_falls_back_to_default_attempts` | P2-3 `MAX_PUSH_RETRIES=0` 时 `main()` 仍按默认 2 次 push，不是 0 次或 1 次 |
| `test_max_push_retries_env` | `MAX_PUSH_RETRIES` 缺失/空串/`0`/`-1`/`abc`/`2.0` 回退 2，合法正整数原样返回 |
| `test_conflict_without_pr_num_still_exits_1` | P2-4 真实冲突且 `PR_NUM` 缺失：退出码仍为 1，`commenter.calls == []`，日志含 marker 与冲突文件 |
| `test_scenario_a_push_succeeds_without_remote_change` | 场景 A：一次 fetch/rebase/push 成功，远端文件更新，命令序列无 force |
| `test_scenario_b_remote_advances_between_fetch_and_push` | 场景 B：首推 non-FF 后重新 fetch/rebase，第二次推送成功，远端两份提交都在 |
| `test_scenario_c_conflict_aborts_keeps_remote_and_comments` | 场景 C：冲突时收集文件 → `rebase --abort` → 评论带 marker/分支/文件；退出 1，远端 HEAD 不变，未 push，工作区干净 |
| `test_scenario_d_two_non_fast_forward_attempts_exit_one` | 场景 D：连续两次 non-FF 后退出 1，远端未被覆盖，返工文件未上远端 |
| `test_non_retryable_push_stops_after_one_attempt` | pre-receive hook 拒绝只 push 1 次，日志“不是 non-fast-forward”，远端不变 |
| `test_fetch_failure_exits_one_without_rebase_or_push` | fetch 失败直接退出 1，命令序列只有 fetch，不进入 rebase/push，日志不误报冲突 |
| `test_dirty_worktree_after_rebase_is_rejected_before_push` | rebase 后 `git status --porcelain` 非空时退出 1 且不 push |
| `test_status_command_failure_is_rejected_before_push` | `git status` 自身失败同样退出 1 且不 push |
| `test_workflow_has_no_unwired_inline_rework_loop` | P1-1 回归：workflow 保持 `origin/main` 原状（含原 `git push origin "${HEAD_REF}"`），不含 `pushed=0` / `for attempt in 1 2` / “两次变基后”等半成品内联段 |
| `test_engine_push_command_has_no_force_flags` | 引擎 push 命令不含 `--force` / `--force-with-lease` |
| `test_engine_collects_conflicts_aborts_then_comments` | 冲突分支顺序为“收集文件 → `rebase --abort` → 回写评论” |
| `test_docs_state_wiring_is_pending_not_claimed_fixed` | 文档必须写明未接线 / P1/P2 生产未生效，并给出带 `export HEAD_REF` 的维护者接线步骤 |

**维护者接线（P1/P2 生效前提）**：在该 step 中把内联
`git fetch` / `git rebase` / `git push` 段替换为下面两行。注意 `HEAD_REF`
当前是 shell 变量，脚本读取的是环境变量，必须 `export`（或写成
`HEAD_REF="${HEAD_REF}" python3 scripts/rework_push.py`）；`PR_NUM` 与
`GH_TOKEN` 已在该 step 的 env 中。

```bash
HEAD_REF="$(gh pr view "${PR_NUM}" --json headRefName --jq '.headRefName')"
export HEAD_REF
python3 scripts/rework_push.py
```

接线后应保留原有的成功评论（`<!-- [DEV-REWORK] -->`）；脚本只负责推送与
冲突评论。模块测试不能替代生产 step 的端到端验收：维护者接线后应至少用
“远端前进”和“pre-receive hook 拒绝”两种场景跑一次真实 workflow。


## 12. CI 辅助：Dev 冲突解决的可测核心

实现：`tools/ci/conflict_resolution.py`；测试：`tests/ci/`。本 PR 关联并关闭 Issue #72。

**接线状态（PR #73 第 1/3 轮返工，承接 PR #68 QA 意见）**：生产工作流
`.github/workflows/agent-dev-conflict.yml` 受 `.github/CODEOWNERS` 与仓库宪法
保护，开发 Agent **不修改** 它。本轮不把“模块测试通过”写成“生产已修复”；
工作流仍需维护者按 §12.7 接线，接线后 §12.1 的 7 项能力才会在生产路径生效。

### 12.1 QA 意见与实现映射

| QA 项 | 实现 | 测试 |
|---|---|---|
| 问题 1：PR 未关联 Issue | 流程门禁：PR 正文写 `Closes #72`，验收标准见 Issue #72（CI 基础设施 AC，不伪造 PRD §2 功能关联）；代码侧用 `validate_pr_number` 保证编号是纯数字。 | `test_pr_number_validation.py` |
| 问题 2：只跑 compileall/pytest 不足 | `find_conflict_markers` 检查 `<<<<<<<` / `=======` / `>>>>>>>` / `|||||||`；`validate_resolution` 同时检查语法、调用点参数数量、调用参数回退；提供 `context_sources` 时 `find_cross_module_call_arity_issues` 沿 import 检查跨文件签名；`assert_resolution_clean` 抛 `ResolutionRejected`。 | `test_conflict_marker_absent.py`、`test_conflict_resolution.py`、`test_cross_module_call_contract.py` |
| 问题 3：评论计数漂移 | 轮次改用 `dev-conflict-round-N` label 持久化；`parse_conflict_round` 取最大 N，`reserve_conflict_round` 在尝试前先写 label，评论失败不影响计数。 | `test_circuit_breaker.py` |
| 问题 4：lease push 失败静默 | `push_with_lease` 只在 `--force-with-lease` 下推送；`classify_lease_failure` 区分 `stale-lease` / `push-denied` / `unknown`，失败回写带 `<!-- [DEV-CONFLICT-PUSH] -->` 的人类可读评论并返回 1。 | `test_push_lease_failure.py` |
| 问题 5：dsh 供应链/prompt injection | `dsh_command` 锁定 `@deepseek-ai/dsh@<精确版本>` 并拒绝 `latest`/范围版本；`validate_agent_diff` 在 dsh 前后做快照 diff，只允许冲突文件白名单，受保护路径直接拒绝。 | `test_conflict_resolution.py`、`test_protected_paths.py` |
| 问题 6：保护文件 TOCTOU/边界 | `normalize_repo_path` 做 NFC 归一化并拒绝绝对路径、盘符、反斜杠、`.`/`..`、空组件；`is_protected_path` 对 NFC 结果再做 NFKC + casefold 后严格匹配 `.github`、`.github/`、根 `AGENTS.md`，`AGENTS.md.bak` 与 `docs/AGENTS.md` 不受保护；前后快照各校验一次。 | `test_protected_paths.py` |
| 问题 7：触发过宽/输入注入 | `should_run` 只允许 `workflow_dispatch` 或 `refs/heads/main` push，并排除 `[bot]`/`finhub-dev-bot`；`pr_number` 仅接受 `^[1-9][0-9]{0,9}$`，拒绝空串、`abc`、`1; rm -rf /`。 | `test_pr_number_validation.py` |

### 12.2 冲突结果校验

`validate_resolution(sources, *, before_sources=None, changed_paths=None,
allowed_paths=None, context_sources=None, check_syntax=True,
check_call_arity=True, check_call_regressions=True)
-> tuple[ResolutionIssue, ...]`：

1. **路径**：先做 Unicode **NFC** 归一化（macOS 可能返回 NFD），再拒绝绝对
   路径、盘符、反斜杠、`.`/`..`；不可规范化、受保护、不在冲突文件白名单分别
   报 `invalid-path` / `protected-path` / `out-of-scope`；重复路径报
   `duplicate-path`。`is_protected_path` 在 NFC 结果上再做 **NFKC** 折叠，
   使全角 `．ｇｉｔｈｕｂ` 之类的兼容字符也无法绕过保护。
2. **标记**：逐行匹配 7 个及以上 `<` / `=` / `>` / `|`，报
   `conflict-marker` 并带行号；字符串字面量里的标记也不会漏。
3. **语法**：`.py` 用 `compile()` 检查，报 `syntax-error`。
4. **调用参数**：`find_call_arity_issues` 收集同文件 `def`/`async def` 签名，
   对 `Name` 调用匹配顶层函数、对 `Attribute` 调用匹配方法；缺少必需参数
   报 `call-arity`。带 `*args` 的调用跳过；`**kwargs` 不视为覆盖必需参数；
   `@staticmethod`
   按无 `self` 的普通函数检查（不再整体跳过），无法判定隐式首参的方法
   （非常规命名的 `classmethod`）才跳过。同名多签名只要**任一**签名兼容
   即放行，不会因另一个签名不兼容而误报。
   传入 `context_sources`（仓库其余 Python 源码）时，额外调用
   `find_cross_module_call_arity_issues`：沿 `from pkg.mod import foo` /
   `import pkg.mod as m` / `from pkg import mod` 解析调用目标，即使函数定义
   文件不在本次 diff 中也能发现 main 改签名、分支改调用点的参数不匹配。
   同名本地函数、装饰器函数、动态参数和无法唯一解析的别名跳过。
5. **语义回退**：提供 `before_sources` 时，`find_call_argument_regressions`
   比较同文件同名调用参数个数；解决后变少报 `call-argument-regression`。
   这是启发式兜底：即使新签名给参数默认值、AST 参数检查通过，机械合并丢掉
   PR 侧实参仍会被要求人工确认。

`validate_agent_diff(before, after, *, allowed_paths, allow_deletions=False)`
用于 dsh 执行前后快照：值可以是内容或摘要；新增/修改/删除中任何受保护路径、
白名单外路径、整文件删除都会被拒绝。`read_text_sources` 负责从工作区读取
白名单文本，跳过二进制、缺失与越界路径。

### 12.3 熔断状态机

轮次**只**由 label 决定，评论正文不参与计数：

| 已存在 label | `current_round` | `tripped`（默认 `MAX_CONFLICT_ROUNDS=2`） | 动作 |
|---|---|---|---|
| 无 | 0 | false | 预留 `dev-conflict-round-1` 后尝试 |
| `dev-conflict-round-1` | 1 | false | 预留 `dev-conflict-round-2` 后尝试 |
| `dev-conflict-round-2` | 2 | true | 不再 rebase；加 `needs-human-decision` 并回写熔断评论 |

`reserve_conflict_round` 在尝试解决**之前**写 label：即使 dsh 崩溃或 PR 评论
因限流失败，轮次也已持久化，不会无限循环。写 label 失败抛
`CircuitBreakerError`（fail-closed），不允许“没有计数也继续跑”。旧 label
清理是尽力而为，失败只告警；`parse_conflict_round` 取最大值，因此旧 label
残留不会让计数回退。`post_pr_comment` 对评论失败只告警并返回 `False`，调用方
仍按原退出码失败。

### 12.4 `--force-with-lease` 失败

`push_with_lease(head_ref, *, pr_number, runner, commenter, cwd, out) -> int`
只执行：

```bash
git push --force-with-lease origin HEAD:<head_ref>
```

失败分类：

| 输出特征 | `reason` | 处理 |
|---|---|---|
| `stale info` / `cannot lock ref` / `failed to update ref` / `remote ref updated since checkout` | `stale-lease` | 评论说明远端在 rebase 期间前进；不自动重试、不覆盖 |
| `remote rejected` / `protected branch` / hook declined / `GH006` / 权限/鉴权/网络 | `push-denied` | 评论检查 PAT、branch protection、hook；不重试 |
| 其它 | `unknown` | 评论要求人工看 job 日志 |

所有失败都返回 1 并尽力回写评论；评论失败只告警。退出码 2 保留给非法
`HEAD_REF` / `PR_NUM`，此时不执行 git。

### 12.5 dsh 供应链与 diff 白名单

- `DEFAULT_DSH_VERSION` 是精确版本；npm 当前 `latest` 亦指向该 RC。
  `dsh_command` 生成 `npx --yes @deepseek-ai/dsh@<version> --profile headless
  --json`，拒绝 `latest`、`^`/`~` 范围与非法包名。当前锁定值
  **`0.2.2-rc.5`（预发布 RC）** 仅用于内部测试：发布到 npm 后内容不可变，
  但上游仍可能撤回或由 stable 取代；生产接线前必须复核并升级到 stable，
  同步修改常量、本节与测试，不能把 RC 当作长期供应链基线。
- `build_dsh_prompt` 把冲突文件白名单、保护路径、双方有效修改要求写入
  prompt；`validate_agent_diff` 在执行前后各做一次快照校验，覆盖 QA 指出的
  rebase 中间态 TOCTOU：agent 即使在冲突解决阶段改了 `.github/`，也会被
  前后快照拦截，而不是只看最终 `git diff origin/main...HEAD`。
- 冲突文件之外的调用点确实可能需要同步修改；此时白名单应显式加入该文件，
  不能放宽为“允许所有 `src/`”。这是有意的 fail-closed 取舍。

### 12.6 触发与输入

`should_run(event_name, ref, actor, owner, bot_login)`：

- `workflow_dispatch`：允许（仍需 GitHub 权限控制）；
- `push`：仅 `refs/heads/main`；
- `actor` 为空、等于 `bot_login`、属于 `*[bot]` 或 `finhub-dev-bot`：拒绝；
- 其它事件/分支：拒绝。

`is_valid_pr_number` / `validate_pr_number` / `resolve_target_pr` 只接受
`^[1-9][0-9]{0,9}$`；空串仅用于“扫描全部 Open PR”的可选输入，不进入
`gh pr view` 参数。这样 `pr_number=1; rm -rf /`、`abc`、`0`、前导零与空白
都会在调用 `gh` 前被拒绝。

### 12.7 维护者接线（生产生效前提）

工作流受保护，本轮不修改。维护者接线时应把原内联脚本替换为对本模块的调用，
并保留 `contents: write` / `pull-requests: write` 的最小权限。推荐顺序：

1. **门禁**：`should_run(...)` 不通过则退出 0；`resolve_target_pr` 非法则退出 2。
2. **轮次**：读取 PR labels，`plan_conflict_round`；`tripped` 时加
   `needs-human-decision`、`circuit_breaker_comment`，不再 rebase。
3. **预留**：`reserve_conflict_round` 写 `dev-conflict-round-N`；失败即 fail-closed。
4. **dsh 前后快照**：`read_text_sources` 读取冲突文件；调用 `dsh_command`；
   用 `validate_agent_diff` 比较前后快照；用 `validate_resolution` 检查标记、
   语法、参数契约。跨文件签名检查传入 `context_sources=read_text_sources(...)`
   读取的仓库源码（定义文件可以不在 diff 内）。
5. **验证**：`python -m compileall -q src tests` + `python -m pytest -q`。
6. **推送**：`push_with_lease`；失败自动评论并退出 1，成功后再评论本轮结果。

接线后应至少用 QA 的场景 A/B/C 跑一次真实 workflow：冲突标记残留、评论被
删除后计数仍前进、`--force-with-lease` stale 失败留下评论。模块测试不能替代
生产 step 的端到端验收。

### 12.8 测试覆盖

`tests/ci/` 全部离线，不访问 GitHub/网络：

| 文件 | 覆盖 |
|---|---|
| `test_conflict_marker_absent.py` | 四类标记、行号、CRLF、字符串内标记、干净文件放行 |
| `test_protected_paths.py` | `.github`/`.github/`/`AGENTS.md` 与 `.githubx`、`AGENTS.md.bak`、`docs/AGENTS.md` 边界；NFC/NFD 归一化、全角兼容字符与全角路径分隔符；NFKC 后的边界路径不得误判；非法路径 fail-closed；agent diff 白名单/删除/越界 |
| `test_circuit_breaker.py` | label 计数、评论删除、评论失败、写 label 失败、旧 label 清理、熔断评论 |
| `test_push_lease_failure.py` | stale/拒绝/未知分类、lease 命令、失败评论、评论失败仍退出 1、非法输入不执行 git |
| `test_pr_number_validation.py` | 纯数字/注入/空串/前导零、触发门禁、bot 排除、`main()` 计划输出 |
| `test_conflict_resolution.py` | QA 的 `foo(a,b)` / `foo(x)` 复现、默认参数下的参数回退、同名多签名“任一兼容即放行”与“全部不兼容仍报错”、`@staticmethod` 参数检查（含显式 `self`、关键字、实例调用、`*args`）、常规/非常规 `classmethod`、标记/语法/越界组合、dsh 锁版本、prompt 白名单 |
| `test_cross_module_call_contract.py` | main 改签名/分支改调用点的跨文件 import 解析；clean/本地同名/装饰器跳过；`validate_resolution(context_sources=...)` 接线 |

```bash
python -m compileall -q src tests
python -m pytest -q tests/ci
python -m pytest -q
```

> **Issue #85 后续回归加固**：#86 已合入 AC1～AC3 的实现；本分支 rebase 后保留该实现，
> 并补充上述边界回归（`staticmethod` 显式 `self`、常规 `classmethod`、全角路径分隔符、
> NFKC 后的 `.githubx` / `AGENTS.md.bak` / `docs/AGENTS.md`）。这些用例只加强
> 回归覆盖，不改变 §12.2 的判定语义。

## 13. 工程辅助：PM Issue 拆单的机械校验

实现：`tools/pm/issue_lint.py`；测试：`tests/test_pm_docs_contract.py`。
本模块承接 PR #99 的 QA 返工：原实现只断言 PM 提示词里“出现过”判据字样，
无法拦截一个写了 8 条 AC 的 Issue；现在把判据落成纯函数，测试针对函数行为，
而不是提示词文本。

`tools/pm/` 与 `tools/ci/` 一样属于工程基建：只依赖 Python 标准库，不在
`api -> services -> core -> parsing/sources -> db` 运行时依赖链上，不读写
数据库、不访问网络，也不被 `web` / `api` / `services` 引用。

### 13.1 API

```python
from tools.pm.issue_lint import lint_issue_body

result = lint_issue_body(issue_body)   # issue_body: str
result.ok          # bool
result.reason      # "OK" 或全部不合格原因的拼接（含判据关键词）
result.violations  # tuple[LintViolation, ...]，每项有 code / message
result.codes       # tuple[str, ...]，便于 CI 做稳定断言
```

`lint_issue_body(body, *, max_ac=5)` 只接受 `str`；`max_ac` 必须在 `1..5`，
越界抛 `ValueError`，非字符串抛 `TypeError`。`max_ac` 仅供调用方收紧，不得
放大到破坏仓库约定。

### 13.2 判据与错误码

| 判据 | 错误码 | `reason` 关键词 / 语义 |
|---|---|---|
| 必须有非空「验收标准 (AC)」小节 | `ac-missing` / `ac-empty` | 「验收标准」；无列表项时判空 |
| AC 不超过 5 条 | `ac-limit` | 「AC 上限」「拆小步」；超限即视为未拆小步 |
| 每条 AC 映射到用例或人工步骤 | `ac-unmapped` | 「无法映射」；逐条列出缺映射的 AC 序号 |
| 跨层必须有测试清单 | `cross-layer-tests` | 「跨层必列测试清单」「测试文件」「新增用例落点」 |
| 每个被改层至少一条回归用例 | `cross-layer-layer-missing` | 列出缺用例的层 |
| 写明新增用例落点 | `cross-layer-new-test-missing` | 必须有「新增」+ `tests/...::test_...` |
| 必须有「回归影响面」小节 | `regression-missing` / `regression-empty` | 「回归影响面」；空小节同样拒绝 |
| 写「无」必须附理由 | `regression-no-reason` | 仅 `无` / `无影响` 不通过；`无（仅改提示词与测试）` 通过 |

一次调用会返回全部不合格项，不会在第一个错误处短路；`ok=False` 时
`reason` 用「；」拼接，CI 可直接打印，测试可按关键词或 `codes` 断言。

### 13.3 解析口径

- 标题按 Markdown `#`～`######` 切分；「验收标准」/「AC」标题下的**最外层**
  列表项计为 AC，支持 `-` / `*` / `+` / `1.` / `1、` / `AC1:`，以及
  `- [ ]` 复选框；缩进续行并入所属 AC，因此映射可写在下一行。列表项标题行
  冒号后允许为空（如 `- AC1:`），空内容也计为一条 AC，避免漏检后放行超限单。
- 测试映射识别 `tests/<path>::test_<name>`（含参数化 `[...]`）；人工映射识别
  `人工：` / `人工:`。嵌套的验证子项不会被误算成额外 AC。
- 跨层判定只看改动声明：正文出现两个及以上 `src/finhub/{core,services,api,web}/`
  路径，或「涉及层 / 改动层 / 影响范围 / 影响文件：」行声明多个层。
  **「涉及模块：」不是层声明**，即使该行出现 `core`/`services` 字样也不触发
  跨层判定；业务模块名（screener / grid / track / ops）同样不参与。
  **「回归影响面」小节不参与跨层判定**，避免把“可能影响 services 调用方”
  误读为本次改 services。`web` 路径对外归并为「前端」；裸词 `web` 不作为层 token。
- 跨层测试清单标题识别「测试清单 / 受影响测试 / 测试文件 / 回归测试 /
  新增用例」；层标签与 `tests/...::test_...` 必须同一行，且层标签必须在测试
  路径之前，避免相邻层串味或 `test_api.py` 反推 api 层已覆盖。
- 「回归影响面」会去掉标题、HTML 注释、列表符号与加粗后再判空；只写
  `无` / `无影响` / `无回归` / `无风险`（或它们的堆叠，含句末标点）视为缺理由；
  `无，仅文档` 这类带理由的写法放行。
- linter 的「层」是代码分层（`core` / `services` / `api` / 前端），不是 PRD 的
  业务模块（`screener` / `grid` / `track` / `ops`）；业务模块回归覆盖由 Issue 的
  「回归影响面」承担，不由跨层测试清单强制。

### 13.4 与提示词、CI 的关系

`.agents/prompts/pm.md` 第 3 条是判据的文字来源；本模块是其可执行版本，
`tests/test_pm_docs_contract.py` 同时断言提示词包含判据、且 `lint_issue_body`
在边界输入上的行为正确（恰好 5 条通过、6 条拒绝、无映射拒绝、跨层缺清单
拒绝、回归影响面为「无」+理由通过）。

当前 PR **不修改** `.github/workflows/`（受保护），因此 linter 已可被 CI
调用但尚未接入生产 workflow；接线时应在 Issue 打 `ready-for-dev` 标签前调用
`lint_issue_body`，`ok=False` 时直接拒绝并打印 `reason`。在该接线完成前，
`tests/test_pm_docs_contract.py` 是防止判据回退的离线门禁，并不宣称生产
Issue 已被强制拦截。

### 13.5 测试锚点

| 用例 | 断言要点 |
|---|---|
| `test_issue_lint_accepts_exactly_five_mapped_acs` | 边界：恰好 5 条且全部映射 → 通过 |
| `test_issue_lint_rejects_six_acs_and_requires_small_steps` | 6 条 → `ac-limit`，含「AC 上限」「拆小步」 |
| `test_issue_lint_rejects_acs_without_test_or_manual_mapping` | 无映射 → `ac-unmapped`，含「无法映射」 |
| `test_issue_lint_accepts_manual_acceptance_step_as_mapping` | `人工：` 可作为合法映射 |
| `test_issue_lint_requires_regression_section_to_be_present_and_non_empty` | 缺失/空「回归影响面」均拒绝 |
| `test_issue_lint_requires_reason_when_regression_is_none` | 仅「无」拒绝；「无（理由）」通过 |
| `test_issue_lint_requires_test_list_for_cross_layer_changes` | 跨层无「测试清单」→ 拒绝 |
| `test_issue_lint_rejects_cross_layer_missing_one_layer_case` | 跨层少列一个层的用例 → 拒绝并点名该层 |
| `test_issue_lint_rejects_cross_layer_without_new_test_location` | 缺「新增用例」落点 → 拒绝 |
| `test_issue_lint_supports_numbered_and_checkbox_ac_items` | `1. [ ]` / `2. [x]` 与 `人工：` 均可解析 |
| `test_issue_lint_accepts_cross_layer_with_per_layer_and_new_test` | 四个层各有回归用例 + 新增落点 → 通过 |
| `test_issue_lint_reports_all_violations_in_one_pass` | 一次返回 AC 超限、无映射、无理由三类问题 |
| `test_issue_lint_counts_ac_with_mapping_on_next_line` | AC 标题行冒号后为空、映射在下一行时仍计为一条 AC；6 条边界反证不漏检 |
| `test_issue_lint_detects_cross_layer_from_layer_declaration` | 「涉及层：core、services」可触发跨层并要求逐层测试清单 |
| `test_issue_lint_ignores_layer_declaration_with_none` | 「涉及层：无」不触发跨层 |
| `test_issue_lint_ignores_business_module_names_in_layer_declaration` | 业务模块名（screener/backtest）不被当作层 token |
| `test_issue_lint_ignores_layer_tokens_in_module_declaration` | 「涉及模块：core、services」不触发跨层（模块声明与层声明分离） |
| `test_issue_lint_requires_new_test_inside_test_list_section` | 「新增用例」只写在回归影响面不满足跨层新增落点 |
| `test_issue_lint_does_not_borrow_test_ref_from_next_layer` | 下一行的测试引用不能补上一层的缺用例 |
| `test_issue_lint_does_not_treat_regression_section_as_cross_layer` | 回归影响面提到 services/api 路径不触发跨层 |
| `test_issue_lint_rejects_stacked_none_without_reason` | 「无影响，无回归」这类堆叠仍视为缺理由 |
| `test_issue_lint_rejects_all_stacked_none_variants` | 5 种纯「无/无影响/无回归/无风险」堆叠全部拒绝 |
| `test_issue_lint_accepts_stacked_none_with_reason` | 堆叠后带「仅文档」等理由时放行 |
| `test_issue_lint_empty_ac_without_mapping_is_unmapped` | 空 AC 标题行无映射 → `ac-unmapped` |
| `test_issue_lint_rejects_layer_label_after_test_path` | 层标签在 `tests/` 之后不算该层已覆盖 |
| `test_issue_lint_accepts_ac_under_level_three_heading` | `### 验收标准` 三级标题下仍能识别 AC |
| `test_issue_lint_reason_uses_effective_max_ac` | `max_ac=3` 时 reason 同步写「≤3 条」而非硬编码 5 |
| `test_web_prose_plus_api_word_not_cross_layer` | 裸词 web/api 的散文描述不触发跨层 |
| `test_fenced_checkboxes_without_ac_heading_do_not_count` | 无 AC 标题时围栏内复选框不被当作 AC |
| `test_subheading_regression_not_counted_as_ac` | `### 回归影响面` 子标题内容不误算进 AC |
| `test_pm_prompt_issue_sizing_criteria_are_mechanically_checkable` | 提示词仍保留判据；旧「1-2 个核心文件」用正则防回退 |


## 14. 工程辅助：PM 反馈裁决与 Dev 派单门禁

实现：`tools/pm/triage.py`；测试：`tests/test_pm_docs_contract.py`。
本模块把 `.agents/prompts/pm.md` 第 1 条落成可执行契约，承接 PR #116 的 QA
返工：原改动在引入「情况 A/B 立即关闭」时删除了「每条 AC 须有测试证据」的
关闭门槛。现在把两类关闭显式区分，并用行为测试锁定：

- **验收性关闭**（`ClosureKind.RESOLVED` / `ClosureKind.ALREADY_IMPLEMENTED`）：
  必须满足关联子单与 PR 均已 `CLOSED` / `MERGED`，且每条 AC 都有
  `tests/...::test_...` 或 `人工：...` 证据；缺证据时返回 `allowed=False`、
  `needs_test_gap_issue=True`，对应「保留 `OPEN` 并补开测试缺口子单」。
- **裁决性关闭**（`ClosureKind.NOT_AN_ISSUE` / `ClosureKind.DUPLICATE` /
  `ClosureKind.ROUTED`）：分别要求源码或文档依据、被重复 Issue 编号、转交
  去向；这类关闭的 `counts_as_resolution=False`，不得当作验收通过。

### 14.1 API

```python
from tools.pm.triage import (
    AcceptanceEvidence,
    ClosureKind,
    can_close_feedback,
    dev_dispatch_allowed,
    doc_pr_closes_feedback,
)

can_close_feedback(
    ClosureKind.RESOLVED,
    evidence=[AcceptanceEvidence("AC1", test_ref="tests/...::test_...")],
    children_closed=True,
)
dev_dispatch_allowed(
    actor="XU-DONGYU",
    event_name="issues",
    action="labeled",
    labels=("user-feedback", "ready-for-dev"),
    label_name="ready-for-dev",
)  # False
```

`can_close_feedback` 返回
`ClosureDecision(allowed, reason, counts_as_resolution, needs_test_gap_issue)`。
验收性关闭可选传入 `ac_count`，要求证据条数不少于 AC 数，防止只给一条测试
就关闭多条 AC 的反馈单。`AcceptanceEvidence` 要求 AC 非空，`test_ref` 必须
匹配 `tests/...::test_...`，或提供非空 `manual_record`。仅改产品文档的路径
用 `doc_pr_closes_feedback(pr_body, feedback_id)` 校验 PR 正文行首的
`Closes #<id>`；未写或编号不符时 PM 不得关闭原反馈单。`dev_dispatch_allowed`
与 `agent-dev.yml` 的 job-level `if` 保持同一真值表：仅 `XU-DONGYU`，
`workflow_dispatch` / `opened` / `labeled(ready-for-dev)` 可触发，且任意
事件、任意分支都全局排除 `user-feedback` 与 `needs-arch`。`labels` 允许为 `None`（事件未携带
标签列表），按「无标签」处理；`labeled` 事件的 `label_name` 为空时不派单。

### 14.2 与 workflow 的关系

`.github/workflows/agent-dev.yml` 仍由人类维护者维护，开发 Agent 只读不写。
测试通过 `_workflow_if_condition()` 提取真实 `if` 条件并做受限表达式求值，
对 `opened` / `labeled` 两分支同时验证「PM 开发单可触发、`user-feedback` 与
`needs-arch` 即使误打 `ready-for-dev` 也不触发」，避免 YAML 与策略函数漂移。

翻译后的表达式还会经过 `_assert_condition_translation_is_whitelisted()`：
字符集、标识符与字面量均限定在白名单内（`actor` / `event_name` / `action` /
`labels` / `label_name` / `_contains` / `and` / `or` / `not` 与已知字面量），
YAML 出现未映射语法时测试显式失败，而不是被 `eval` 静默求值成错误真值。

### 14.3 测试锚点

| 用例 | 断言要点 |
|---|---|
| `test_pm_prompt_requires_coverage_gap_and_test_evidence_before_auto_close` | 新流程仍保留逐 AC 测试/人工证据门槛、缺证据保留 `OPEN` |
| `test_feedback_close_requires_test_evidence_for_every_ac` | 无证据拒绝关闭并标记测试缺口；有测试证据才允许验收关闭 |
| `test_feedback_close_requires_one_evidence_per_ac_when_count_given` | 传入 `ac_count` 时证据不足拒绝关闭 |
| `test_acceptance_evidence_validates_ac_and_test_reference` | 空 AC、非 `tests/...::test_...` 引用与空人工记录均判无效 |
| `test_feedback_close_rejects_non_enum_kind_and_bad_ac_count` | 非法关闭类型/`ac_count` 直接报错 |
| `test_feedback_close_accepts_manual_acceptance_record` | `人工：...` 可作为合法验收证据 |
| `test_feedback_close_rejects_unclosed_child_issue_or_pr` | 子单/PR 未全部关闭或合并时拒绝关闭 |
| `test_already_implemented_without_test_evidence_must_not_close` | 已实现但无测试证据不得关闭；补证据后放行 |
| `test_already_implemented_requires_source_location` | 「已实现」必须给出源码定位 |
| `test_duplicate_feedback_requires_original_issue_number` | 重复反馈必须写明被重复 Issue 编号 |
| `test_not_an_issue_requires_source_or_doc_evidence` | 非问题/无需改动必须有源码或文档依据 |
| `test_routed_feedback_requires_destination_and_is_not_acceptance` | 转交关闭必须有去向，且不计为验收通过 |
| `test_doc_pr_must_write_closes_before_closing_feedback` | 文档 PR 未写 `Closes #<id>` 或编号不符时不得关闭原反馈单 |
| `test_doc_pr_closes_feedback_matches_exact_issue_number` | `#98` 不被 `#980` 前缀误匹配；多行/大小写/制表符混排与行首约束 |
| `test_dev_dispatch_gate_excludes_user_feedback_for_opened_and_labeled` | 策略函数与 YAML 真值表同时覆盖 opened/labeled 及全局排除 |
| `test_dev_dispatch_gate_handles_missing_labels_and_empty_label_name` | `labels=None`、空标签列表、`labeled` 但 `label_name` 为空均不误派单 |
| `test_workflow_condition_keeps_user_feedback_exclusion_global` | YAML 排除条件位于事件分支之前，防止只保护 opened |
| `test_workflow_condition_keeps_needs_arch_exclusion_global` | YAML 全局排除 `needs-arch` 标签，防止未完成架构评审即派单给 Dev |
| `test_workflow_condition_evaluator_rejects_unmapped_syntax` | 受限求值只接受白名单 token，未映射标识符/字面量显式失败 |
| `test_architecture_lists_only_existing_triage_test_anchors` | §14.3 每个测试锚点都能在测试文件中找到真实函数体 |
| `test_architect_prompt_contract_and_sleep_guard` | 首席软件架构师提示词、`NO_HIGH_IMPACT_PROPOSAL` 休眠与六角色协作契约 |
| `test_self_evolving_loop_contracts` | 北极星战略换挡、遥测采样接入与四级渐进式虚拟用户契约 |
| `test_qa_workflow_prioritizes_tests_diff_and_guards_truncation` | QA 审查优先展示完整文件/测试函数列表并防 Diff 截断误报熔断 |

## 15. 六角色多 Agent 协作与首席架构师机制

系统从 5 角色升级为 6 角色，新增 **首席软件架构师**（`.agents/prompts/architect.md`，
主执行载体为 Antigravity Remote Agent 云端自动化及手动兜底 `.github/workflows/agent-architect.yml`）：

1. **职责边界（PM vs Architect）**：
   - PM 聚焦 What & Why（业务痛点、用户反馈裁决、`docs/product/` 与业务 AC）；
   - 架构师聚焦 How & Boundaries（模块分层、Schema/公共 API 契约、性能瓶颈与架构解耦），严禁直接修改 `src/`、`tests/` 或 `.github/`。
2. **分级派单（Fast-Path vs Arch-Gate）**：
   - 小修、文案调整、局部缺陷由 PM 经 `issue_lint` 自检后直通 `ready-for-dev` 交开发；
   - 新增子系统/页面、修改 `schema.sql`、变更公共 API 契约或跨层重构先打 `needs-arch`（`agent-dev.yml` 与 `triage.dev_dispatch_allowed` 全局屏蔽 `needs-arch`），由架构师补齐技术边界后再移除 `needs-arch` 并打上 `ready-for-dev` 放行。
3. **主动全局演进与强制休眠**：
   - 架构师审视全局代码库，仅当满足「核心功能跃升 / 量化性能突破 >30% / 关键架构解耦 / 核心体验重塑」至少一项时提出 `[RFC]` Issue（`rfc` 标签）；不存在重大优化点时严禁凑数，强制休眠并仅输出 `NO_HIGH_IMPACT_PROPOSAL`（`agent-architect.yml` 识别该信号后静默退出不建单）。
4. **PR 三审门禁**：
   - 常规功能与边界覆盖由 QA（`<!-- [QA-REVIEW] -->`）负责，安全与凭证合规由 Security（`<!-- [SEC-AUDIT] -->`）负责，重大/跨层 PR 由架构师补充结构合规复核（`<!-- [ARCH-REVIEW] -->`）。

### 15.1 自进化三引擎闭环（North Star + Telemetry + 4-Tier Virtual User）

为防止 6-Agent 体系在静态源码优化收敛后陷入停滞或凑数，系统引入外部演进信号与防失控战略换挡机制：

1. **阶段能力矩阵与战略换挡（`docs/product/NORTH_STAR.md`）**：
   - PM 与架构师围绕 `NORTH_STAR.md` 当前活跃阶段（`Stage B`）协同推进，严禁未经批准擅自开启下一阶段（`Stage C`）。
   - 当架构师连续 2 次主动扫描输出 `NO_HIGH_IMPACT_PROPOSAL`、`Stage B` 已全部完成或均有 OPEN Issue/PR 推进、且不存在 High 级阻塞单时，联合输出 `[STRATEGIC-PROPOSAL]`（`rfc` + `needs-human-decision`）请维护者拍板下一阶段方向；三条件由 §15.2 的确定性函数判定，提示词只负责描述行为。
   - 契约锚点：`tests/test_pm_docs_contract.py::test_self_evolving_loop_contracts`、`tests/test_pm_docs_contract.py::test_architecture_lists_existing_self_evolving_test_anchors`。
2. **只读运行态遥测采样器（`scripts/collect_telemetry.py`）**：
   - `agent-architect.yml`（`rfc` 模式）及 Antigravity Remote Agent 每周巡检前先运行 `scripts/collect_telemetry.py`（或 `.agents/scripts/fetch_prod_telemetry.sh` 经受限只读 SSH 采集生产主机遥测 + 离线 5m 引擎微基准 + `backtest5m` 隔离验证 + `Stage B` 进度统计），确保架构提案锚定真实运行压力与内存预算（`MemoryMax=700M`）。
   - 只读性由 SQLite 只读 URI 保证：库文件不存在时返回 `offline_no_db` 且不创建目录/空库；采样前后数据库字节与 mtime 必须不变，且不产生 `-wal`/`-shm` 附属文件。无附属文件时连接串叠加 `immutable=1`（避免 WAL 模式库被只读连接重新创建 `-wal`/`-shm`）；服务仍在运行、附属文件已存在时退回 `mode=ro` 以读取最新已提交数据。`backtest5m` 隔离检查覆盖绝对导入、`from finhub import core` 与 `from .. import services` 等相对导入形态。`source_status` 兼容真实 `schema.sql`（`source_id` / `data_date` / `stale` / `error`）并计算数据源滞后天数，大库跳过 `bar_daily` 全表慢计数；传入 `--include-host` 可选在 Linux 主机只读采集内存/Swap、磁盘、`systemd` 服务水位、24h 日志错误指纹及 `/hub/` 状态码分布（不泄漏 IP/密钥）。
   - 锚点：`tests/scripts/test_collect_telemetry.py::test_collect_telemetry_offline_no_db_returns_clean_json`、`tests/scripts/test_collect_telemetry.py::test_collect_telemetry_never_mutates_existing_sqlite_files`、`tests/scripts/test_collect_telemetry.py::test_collect_telemetry_wal_mode_db_does_not_create_sidecars`、`tests/scripts/test_collect_telemetry.py::test_open_ro_connection_rejects_writes`、`tests/scripts/test_collect_telemetry.py::test_backtest5m_isolation_detector_catches_all_forbidden_forms`、`tests/scripts/test_collect_telemetry.py::test_collect_telemetry_benchmark_and_markdown_output`、`tests/scripts/test_collect_telemetry.py::test_collect_telemetry_reads_real_production_schema_and_freshness_lag`、`tests/scripts/test_collect_telemetry.py::test_host_telemetry_parsers_meminfo_systemd_journal_nginx`。
3. **四级渐进式虚拟用户（`L1~L4`）**：
   - `.github/workflows/virtual-user-loop.yml` 每日轮换 `新手用户(L1)` / `边界探索者(L2)` / `高并发重度用户(L3)` / `量化组合实战员(L4)`，正确解包 `data = d.get("data")` 与传递 `slippage_pct`，并将反馈细分为 `bug`、`ux_gap` 与 `capability_gap` 回流 PM 与北极星队列。
   - 画像/层级与分类的归一化抽成 `resolve_scenario_tier` / `normalize_category` / `normalize_tier` 纯函数：非法显式层级降级 `L1`，非法分类降级 `bug`，模型回填的非法层级回退到本次真实执行层级，避免自由文本污染 Issue 元信息。
   - L1/L2 不依赖 workflow 冒烟才算验证：空库冷启动由 API 级用例断言 `has_run` / `has_sync` 与「暂无合格标的」文案不误报；A 股规则由无行情缓存依赖的 `trade-rules` 用例锁定主板/ETF/创业板/可转债口径，空代码中文提示与 T+1/停牌语义分别由 API 与引擎既有黄金用例兜底。
   - L3/L4 同样有断言级回归：L3 锁定参数高原重型锁持有时返回 409、锁释放后可再次进入，且 4 路 `/run` 不被重型锁误伤；L4 用低资金 vs 高资金网格分析锁定最低佣金侵蚀（`round_trip_cost_pct` / `min_gap_pct`）不会被静默吞掉。
   - 锚点：`tests/scripts/test_virtual_user_contracts.py::test_invalid_scenario_tier_degrades_to_l1`、`tests/scripts/test_virtual_user_contracts.py::test_category_normalization_never_leaks_unknown_values`、`tests/scripts/test_virtual_user_contracts.py::test_l1_empty_db_cold_start_has_no_misleading_no_target_message`、`tests/scripts/test_virtual_user_contracts.py::test_l2_a_share_rules_are_exposed_without_market_cache`、`tests/scripts/test_virtual_user_contracts.py::test_l2_empty_code_returns_readable_chinese_validation_message`、`tests/test_backtest5m_rules.py::test_same_day_buy_cannot_be_sold`、`tests/test_backtest5m_rules.py::test_zero_volume_suspended_bar_does_not_trade`、`tests/test_backtest5m_concurrent.py::test_plateau_lock_contention_returns_409_and_does_not_block_run`、`tests/test_grid_api.py::test_l4_low_capital_min_fee_erosion_is_exposed_in_grid_analyze`、`tests/test_pm_docs_contract.py::test_self_evolving_loop_contracts`。

### 15.2 战略换挡的确定性判定

`scripts/collect_telemetry.py` 除遥测外，还提供与提示词解耦的三条件判定函数 `evaluate_strategic_shift()`：输入连续休眠次数、`Stage B` 完成/剩余/已推进数量与 High 阻塞数，输出 `eligible`、`stage_b_saturated` 与未满足原因。CLI 通过 `--sleep-streak`、`--stage-b-open-work`、`--high-blockers` 传入运行态计数；未传 `--sleep-streak` 时报告 `strategic_shift.status=not_requested`，不干扰常规遥测。

判定规则：

- `stage_b_saturated = remaining == 0 or open_work >= remaining`；
- `eligible = consecutive_sleeps >= 2 and stage_b_saturated and high_blockers == 0`；
- 五个计数（休眠次数、Stage B 完成/剩余/已推进数、High 阻塞数）任一为负都直接抛出 `ValueError`，CLI 随之非零退出，禁止用非法状态绕过门禁。

锚点：`tests/scripts/test_collect_telemetry.py::test_strategic_shift_gate_requires_all_three_conditions`、`tests/scripts/test_collect_telemetry.py::test_strategic_shift_gate_rejects_every_negative_counter`、`tests/scripts/test_collect_telemetry.py::test_collector_cli_surfaces_negative_counter_without_bypassing_gate`、`tests/scripts/test_collect_telemetry.py::test_collector_markdown_exposes_strategic_shift_decision`。

### 15.3 QA Diff 优先切分与截断防误报机制

针对大 PR 仅截取 `gh pr diff | head -n 600` 导致按字母排在后面的 `tests/` 被截断、进而引发 QA 误报“缺失测试”并触发 `MAX_FIX_ROUNDS=3` 熔断的问题：

- `.github/workflows/agent-qa.yml` 先采集完整文件清单 `Changed Files (Complete List)` 与全量 Diff 提取的 `Test Functions Added/Modified in PR` 列表（不截断），再把正文 Diff 拆分为 `Tests Diff (Prioritized, up to 600 lines)` 与 `Non-Test Diff (up to 600 lines)`；
- `.agents/prompts/qa-architect.md` 强制要求 QA 审查前先核对上述两张完整清单，禁止因正文超过 600 行被截断而将已存在测试误判为 `Blocker`；
- 契约锁定：`tests/test_pm_docs_contract.py::test_qa_workflow_prioritizes_tests_diff_and_guards_truncation`。

### 15.4 Antigravity Remote Agents 云端托管调度架构

为消除本地 Windows 宿主机依赖，PM 反馈分诊/安全审计/架构把关（每小时）、PM 主动规划（每日 10:00 CST）与首席架构师 RFC 巡检（每周一 11:00 CST）均收敛至 **Antigravity Remote Agents** 云端隔离容器（规格见 `.agents/remote-automations/README.md`）：

- **容器冷启动环境**：`.agents/environment.json` 触发 `.agents/scripts/remote_env_setup.sh`，自动安装 `finhub[dev]`、校验/补装 `gh` CLI 并配置默认 Git 提交身份；
- **最小权限生产遥测**：`.agents/scripts/fetch_prod_telemetry.sh` 解码 `FINHUB_TELEMETRY_SSH_KEY_B64` 并校验 `FINHUB_TELEMETRY_HOST_KEY` 连接生产主机，远端 `/root/.ssh/authorized_keys` 通过 `ForceCommand` + `restrict` 锁死只读 `scripts/collect_telemetry.py --include-host`（SSH 不可用时自动降级本地离线遥测）；
- **无状态休眠计数持久化**：`.agents/scripts/architect_sleep_state.py` 通过 GitHub Repository Variables（`ARCHITECT_SLEEP_STREAK` / `ARCHITECT_LAST_RUN`）跨无状态容器持久化连续休眠计数，衔接 §15.2 战略换挡判定；
- **架构返工闭环**：`.github/workflows/agent-dev-rework.yml` 同步纳入 `<!-- [ARCH-REVIEW] -->` 意见识别，确保架构师在 PR 阶段退回修改时可自动驱动 Dev Agent 返工。
- 锚点：`tests/scripts/test_remote_agent_helpers.py::test_remote_environment_manifest_and_setup_script`、`tests/scripts/test_remote_agent_helpers.py::test_architect_sleep_state_transitions_and_validation`、`tests/scripts/test_remote_agent_helpers.py::test_fetch_prod_telemetry_script_security_and_fallback`、`tests/scripts/test_remote_agent_helpers.py::test_remote_automations_spec_covers_all_three_schedules_without_windows_paths`、`tests/scripts/test_remote_agent_helpers.py::test_dev_rework_workflow_recognizes_arch_review_comments`。




## 16. finhub × 掘金周度双层漏斗与可迁移 Worker 架构（Issue #189）

为结合 `finhub`（云端 2C2G Linux）的高速 C99 筛选/回测与本地国盛掘金终端（Windows 主机，未来平滑迁移至 N100/N150 Windows 小主机）的高仿真多策略撮合与实盘通道能力，系统采用 **Outbound HTTPS（本地 Worker 主动拉取 + 逐标的回写云端）** 解耦架构：

- **数据层**：`src/finhub/db/schema.sql` 新增 4 张向后兼容表 `juejin_batch`、`juejin_candidate_result`、`juejin_paper_track`、`juejin_sim_snapshot`，由 `src/finhub/db/juejin_repo.py`（挂载为 `repos.juejin`）统一管理；
- **阶段一漏斗服务**：`src/finhub/services/juejin_funnel.py`（单向调用 `backtest5m`、`core.indicators_stats` 与 `sources.intraday`，不反向修改 `backtest5m` 独立包）。按周对 `stock` / `etf` / `cb` 各取筛选 Top 60 → 串行低频补 5m（传递原始 6 位代码对齐 `IntradayRepository.ensure_symbol`）→ 执行严格 60 日回测（三级降级：`5m_60d` → `5m_available` → `daily_60d`）→ 附加 180 日日线抗单边副标签及确定性标的画像 `build_symbol_profile()`（`candidates[].profile`，含 `vol_regime`/`structure_regime`/`t0_capable`/`cb_tier`/`traits` 与数值特征）→ 每类晋级 Top 15、总上限 30 只（某类候选不足时自动跨类按 `stage1_score` 补位）生成待精测批次；同时提供 `refresh_paper_track()` 评估 1/4/12 周历史推荐表现与 `send_juejin_weekly_notify()` 周报推送；
- **接口与安全边界**：`src/finhub/api/routers/juejin.py` 区分 Worker 鉴权接口（`/api/v1/juejin/worker/*`，含 `GET /worker/recommended` 透传阶段一 `plan` 与 `profile`、`DELETE /worker/sim-snapshot/{strategy_key}`，强制 `Authorization: Bearer <FINHUB_JUEJIN_WORKER_TOKEN>` + `hmac.compare_digest` 常数时间校验，未配置返回 HTTP `503`，请求体上限 5MB）与看板只读接口（`/api/v1/juejin/batches*`、`/paper-track`、`/sim-status`）；路由层严禁直连 `repos.*`，全部委派 `services/juejin_funnel.py`。`/sim-status` 向后兼容返回 `items`/`total` 并附多槽位隔离汇总 `summary`（运行槽位、独立子账本计数、分配预算/净值/现金/市值/当日盈亏/已实现/费用及合计盈亏与收益率）；
- **调度**：CLI 新增 `juejin-funnel`、`juejin-paper-track`、`juejin-notify`，配套 `deploy/finhub-juejin-funnel.{service,timer}`（每周五 17:30 触发）；
- **前端看板**：新增 `#/juejin`（`frontend/src/pages/JuejinPage.tsx`），展示漏斗全链路、多策略消融抽屉（向后兼容展示 `attribution.symbol_profile` 标的画像、`attribution.ablation_plan` 定制消融方案、`attribution.factor_contributions` 单因子边际贡献拆解及 `ablation[].group`/`delta_mdd_pct` 消融分组与回撤增量）、粗筛 vs 精测误差校准、Paper-Track 复盘与本地仿真挂机状态（含多标的独立仿真汇总条、≥2 槽位横向对比表与兼容旧版单标的快照的可选隔离元数据卡片）。
