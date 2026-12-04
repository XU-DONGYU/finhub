# finhub 架构说明（v1）

> 把「网格标的筛选」「单票网格参数/回测」「主力追踪（ETF 申赎 + 龙虎榜）」「ETF 指数重叠」整合为一个模块化单体应用。
> 目标：模块边界清晰、计算可离线测试、数据可追溯、失败可降级、前端只消费 API。
>
> 架构图：[ARCHITECTURE.svg](ARCHITECTURE.svg) / [ARCHITECTURE.png](ARCHITECTURE.png)
> （可用 `python scripts/gen_architecture.py` 重新生成 SVG 与 Mermaid 源码；
> PNG 为同一 SVG 的渲染快照）。Mermaid 源码见 [ARCHITECTURE.mmd](ARCHITECTURE.mmd)。
> 面向新人的完整导读（分层、数据流、开源项目、术语表）见
> [TECH-ARCHITECTURE.md](TECH-ARCHITECTURE.md)。

## 1. 总体分层

```
web/ (显示层)           原生 HTML + ES Modules，无构建、无 CDN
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

`ci/` 是**工程基建辅助包**（PR 合并后关闭关联 Issue、Dev 返工分支 rebase/push、
合入 main 后的 SemVer 版本计算），只依赖 Python 标准库，不在上述运行时依赖链上，
也不被 `web` / `api` / `services` 引用；它不操作数据库、不读取业务配置。
GitHub Actions 的 YAML 仍由维护者维护，开发 Agent 按仓库宪法不得修改
`.github/workflows/`；因此 `ci/` 模块提供可测实现与 CLI 入口，生产接线由维护者
按 `docs/technical/RELEASE-VERSIONING.md`、`ARCHITECTURE.md` §10/§11 完成。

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
├─ finhub/
│  ├─ config.py            # 环境变量、路径、阈值、数据源开关
│  ├─ ci/
│  │  ├─ close_linked_issues.py # PR 合并后关闭关联 Issue（纯解析 + gh 编排，标准库）
│  │  ├─ release_version.py   # 合入 main 的 SemVer 判定、文件改写、tag 冲突检查
│  │  └─ rework_push.py    # Dev 返工：fetch/rebase/非 force push + 冲突回写（标准库）
│  ├─ errors.py            # DomainError / SourceError / NotFound ...
│  ├─ logging.py
│  ├─ utils/
│  │  └─ retry.py          # 客户端 429/5xx/超时退避（Retry-After + 指数退避 + 抖动）
│  ├─ db/
│  │  ├─ schema.sql        # 全部 DDL（唯一事实来源；作为 package-data 随安装包分发）
│  │  ├─ connection.py     # 连接、PRAGMA、事务、备份
│  │  ├─ migrations.py     # schema_version 迁移
│  │  └─ repositories.py   # Instrument/Bar/Metric/Screen/Track/Ops 仓库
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
│  │  ├─ intraday.py       # 5 分钟缓存：BaoStock → 东方财富 → 腾讯 provider 链
│  │  └─ registry.py       # 能力链、熔断、源状态上报
│  ├─ core/
│  │  ├─ indicators.py     # ATR/HV/布林/ADF/Hurst/半衰期/ADX/通道
│  │  ├─ grid.py           # 中轴、间距、主辅网格、资金约束
│  │  ├─ backtest.py       # 事件驱动、T+1、现金约束、止损、权益曲线
│  │  ├─ plateau.py        # ATR 归一化参数高原（旧 grid 实验模块移植）
│  │  ├─ metrics_canonical.py # 跨页面唯一指标口径（波动/ATR/涨跌幅）
│  │  ├─ risk.py           # 风险提示
│  │  ├─ screen.py         # 硬过滤、打分、网格建议、理由
│  │  ├─ cb.py             # 可转债条款/债底/YTM/强赎进度/双低
│  │  ├─ etf_flow.py       # 份额变化、z 值、P99、L1/L2 信号
│  │  └─ overlap.py        # Σmin、覆盖率、Jaccard、矩阵、行业
│  ├─ backtest5m/          # 独立 5 分钟历史回测（不 import core/services/sources/web）
│  │  ├─ data.py           # 只读 SQLite 5m/daily 缓存
│  │  ├─ grid.py           # 独立区间/ATR/等比网格
│  │  ├─ engine.py         # T+1、费用、印花税、涨跌停、停牌、滑点、止损、权益
│  │  ├─ metrics.py        # 收益/回撤/Sharpe/Calmar/胜率
│  │  ├─ optimizer.py      # optuna TPE 参数搜索（缺包退化网格）
│  │  ├─ report.py         # 自包含 HTML 绩效报告（可选 quantstats）
│  │  ├─ service.py        # run_single / run_plateau / run_optimize
│  │  └─ router.py         # /api/v1/backtest5m/*
│  ├─ services/
│  │  ├─ cache.py
│  │  ├─ market.py         # 行情读取（DB 优先 + 实时补）
│  │  ├─ analysis.py       # 单票分析用例
│  │  ├─ screening.py      # 全市场筛选用例
│  │  ├─ tracking.py       # ETF 申赎 + 龙虎榜 + 重叠发布
│  │  ├─ sync.py           # 行情/筛选/追踪同步管线
│  │  ├─ jobs.py           # 后台任务、锁、状态机
│  │  └─ ops.py            # 健康检查、源状态、备份
│  ├─ api/
│  │  ├─ app.py            # create_app、中间件、异常处理
│  │  ├─ deps.py           # 依赖注入
│  │  ├─ schemas.py        # Pydantic 契约
│  │  └─ routers/          # overview/screener/grid/track/overlap/ops
│  └─ web/                 # index.html + static/{css,js}
├─ scripts/
│  ├─ close_linked_issues.py # CI 入口：环境变量 → finhub.ci.close_linked_issues
│  ├─ compute_next_version.py # CI 入口：SemVer → finhub.ci.release_version
│  ├─ rework_push.py       # CI 入口：HEAD_REF → finhub.ci.rework_push
│  ├─ migrate_legacy.py    # 迁移旧 screener/ashare 数据
│  ├─ sync.py              # CLI 同步入口
│  └─ smoke_test.py        # 本地/线上冒烟
├─ tests/                  # 纯离线单测（fixtures）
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
- API 单位：为兼容旧 screener 契约，`change_pct`、`vol_ann`、`atr_pct`、`amp20`、`adx` 等字段
  仍返回小数比例，前端统一格式化；新增字段一律用 `_pct` 后缀且为百分数值。
- 时间：`YYYY-MM-DD`（交易日）或 ISO8601 带时区（时间戳）。

## 5. 数据源与降级

| 能力 | 首选 | 备选 | 说明 |
|---|---|---|---|
| 实时快照 | 腾讯 `qt.gtimg.cn` | fuyao `prices/snapshot` | 腾讯批量、低延迟；fuyao 约 0.3–5s |
| 日 K（单票分析） | 腾讯前复权 | fuyao `prices/historical` | 本地 DB 有则先用，缺失才拉 |
| 全市场日 K（筛选） | 本地 DB（迁移自旧 screener） | fuyao `historical-batch` / iFinD `cmd_history_quotation` | 批量限速、失败隔离 |
| ETF 快照/净值 | 腾讯/天天基金 | fuyao `fund/market/snapshot` | 份额以交易所为准 |
| ETF 份额 | 上交所/深交所公开文件 | — | 一级市场权威口径 |
| 指数成分/权重 | 中证/国证官网月末文件 | — | 重叠计算权威口径 |
| 龙虎榜 | fuyao `special-data/dragon-tiger-list` | — | 主力追踪（游资/机构） |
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
科创 ETF/可转债 19.9%、北交所 29.9%），并回填到响应的 `context/config`；显式传
`0` 仍关闭涨跌停判断。`backtest5m` 仍只依赖自身包，不 import `core/services/sources/web`。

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
| GET | `/screener/items` | `asset/only_pass/q/sort/order/page/page_size/min_score` |
| GET | `/screener/items/{asset}/{code}` | 详情 + 250 日序列 |
| GET | `/screener/export` | CSV |
| POST | `/grid/analyze` | 单票网格分析 + 回测 |
| POST | `/grid/sweep` | 参数扫描（gap_scale × stop_loss），返回热力图 |
| POST | `/grid/plateau` | ATR 归一化参数高原（实验）：k 扫描 + 5 分钟触线撮合 |
| GET | `/backtest5m/options` | 独立 5 分钟回测可用代码/默认参数 |
| POST | `/backtest5m/run` | 独立 5 分钟单次回测（T+1/费用/涨跌停/止损/权益） |
| POST | `/backtest5m/plateau` | 独立 5 分钟滚动参数高原（k × 止损；默认 TPE 采样 / grid 穷举） |
| POST | `/backtest5m/optimize` | 参数搜索（optuna TPE，缺包退化网格）+ 样本外验证 |
| POST | `/backtest5m/report` | 生成绩效 HTML 报告（内置渲染 / quantstats） |
| GET | `/backtest5m/report/{file}` | 下载/预览报告（文件名白名单） |
| GET | `/market/quote` | 实时快照 |
| GET | `/track/etf/flow` | 某交易日 ETF 申赎明细 |
| GET | `/track/etf/series` | 分组净申赎序列 |
| GET | `/track/etf/signals` | L1/L2 推断线索 |
| GET | `/track/dragon-tiger` | 龙虎榜/机构榜/游资榜 |
| GET | `/overlap/pairs` | 两指数重叠 |
| GET | `/overlap/matrix` | 多指数矩阵 |
| GET | `/overlap/members` | 交集/差集明细（代码、名称，不含权重） |
| GET | `/ops/status` | 源状态、任务、数据日期 |
| POST | `/ops/jobs/{name}` | 触发同步（CSRF + 限流） |
| POST | `/ops/backup` | 触发 SQLite 备份 |

写操作安全：
- nginx 层 `/_kb_check` 登录门禁；应用层再校验 `X-CSRF-Token`（页面渲染时下发）与 `Origin`。
- 只允许 POST 的运维路由；其余只读。
- 参数用 Pydantic 限制范围；代码用白名单正则；SQL 全部参数化。

## 7. 前端

- `/hub/` 单页应用，Hash 路由：`#/overview`、`#/screener`、`#/grid`、`#/track`、`#/overlap`、`#/ops`。
- 原生 ES Modules，无构建、无 CDN、无内联事件；SVG 自绘图表。
- 所有页面共享：顶部导航、数据日期条、加载骨架、错误提示、空状态。
- 列表统一分页（默认 50/页）、排序、搜索防抖；详情用右侧抽屉。
- 免责声明固定可见：研究工具，不构成投资建议。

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
- `finhub.service`：`uvicorn finhub.api.app:app --host 127.0.0.1 --port 8200`，`MemoryMax=700M`。
- nginx `location /hub/` 反代并剥前缀；复用 `/_kb_check` 登录。
- 每日 16:45 同步行情与筛选，每日 08:40 同步 ETF 份额/净值/龙虎榜；周一 09:30 同步指数权重。
- 旧服务（grid / screener / ashare）保留不动，作为回滚路径。

## 9. 验收

- `pytest -q` 全绿（离线，不访问真实网络）。
- A 股规则自检：`python scripts/crosscheck_rules.py` 5/5 通过（T+1、佣金、印花税、涨跌停、滑点）；
  RQAlpha 费用/T+1 数值对齐：`python scripts/crosscheck_rqalpha_daily.py` 5/5 通过
  （需 `pip install rqalpha` + `rqalpha download-bundle --confirm`）；
  对齐清单见 [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)。
- 旧 screener 5,324 只股票可迁移并复现四类资产通过数；单票分析在固定夹具上复现旧指标。
- 页面可打开六个页签；筛选分页/排序/搜索/详情可用；网格分析返回回测曲线；ETF 申赎与重叠矩阵有数据。
- 断网/上游失败时页面仍能读已发布数据，并显示 stale 标记。
- 安全：无密钥入库/入前端；写接口需登录 + CSRF；SQL 注入与路径穿越测试通过。
- 打包：`tests/test_packaging.py` 覆盖 wheel/sdist 内容完整性与源码一致性、隔离安装、
  `initdb` 幂等、`weekly-notify --dry-run` 全表逐行无写库、真实 `serve` 健康探测与
  active run 读路径，以及 schema 缺失时 `initdb`/`weekly-notify`/`serve` 的负向失败。
- CI 辅助：`tests/unit/test_close_linked_issues_parsing.py`、`tests/integration/test_gh_issue_close.py`
  覆盖关联 Issue 解析、`gh` 失败分类与部分失败退出码；`tests/scripts/test_close_linked_issues.py`
  覆盖 workflow 接线、owner/标签授权护栏、授权退出码矩阵与 7 个端到端场景；`tests/frontend/test_workflow_yaml.py`
  静态校验工作流最小权限与同仓库 head 门禁。工作流文件本身受保护，需维护者审批后修改。
- 发布版本：`tests/unit/test_release_version.py` 覆盖无 tag 基线、major/minor/patch、
  标签优先级、非法 tag、多行提交、版本文件改写与 CLI 退出码；
  `tests/unit/test_release_workflow_yaml.py` 静态校验 release workflow 的
  触发/权限/防递归门禁，并以 xfail 记录待维护者接线的 B1/B3/B4/B5 目标形态。

## 10. CI 辅助：PR 合并后关闭关联 Issue

实现：`src/finhub/ci/close_linked_issues.py`；CLI 包装：`scripts/close_linked_issues.py`；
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
  且该脚本通过 `Path(__file__)` 定位并导入 `src/finhub/ci/close_linked_issues.py`；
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

实现：`src/finhub/ci/rework_push.py`；CLI 包装：`scripts/rework_push.py`。

**接线状态（PR #65 第 2/3 轮返工）**：本模块与测试已在 `src/`、`tests/`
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

## 12. CI 辅助：合入 main 自动递增 SemVer

实现：`src/finhub/ci/release_version.py`；CLI 包装：`scripts/compute_next_version.py`；
详细规则、验收表与接线步骤见 [RELEASE-VERSIONING.md](RELEASE-VERSIONING.md)。

**接线状态（PR #69 第 1/3 轮返工）**：工作流
`.github/workflows/release-version.yml` 受 `.github/CODEOWNERS` 保护，开发 Agent
不修改；本轮返工未修改 YAML。模块与测试已落地，但**不代表生产已修复**：旧内联脚本
仍存在 B1（`gh pr list --search <sha>` 取不到 PR 标签）、B2（首发 `v1.0.1`）、
B3（push main 失败被吞）、B4（重复 tag 冲突）、B5（依赖 GitHub 不识别
`[skip ci]`），需维护者按 RELEASE-VERSIONING.md §8 接线后生效。本仓库的
`v1.0.0` 基线 tag 由维护者在合并前手工创建，所以首轮 `v1.0.1` 属于正常
patch；无历史 tag 的新仓库仍会命中 B2 的 off-by-one。

判定语义（与模块/测试一致）：

- 无 tag（`None`/空串）→ `1.0.0`，不 bump；
- `major` / `breaking` 标签、`BREAKING CHANGE`、`type!:` → MAJOR；
- `minor` / `enhancement` 标签、`feat:` / `feat(scope):` → MINOR；
- 其余 → PATCH；任一 major 信号优先，`major` 标签不会被 `fix:` 提交降级；
- 版本文件只改 `[project].version` 与 `__init__.__version__`；
- 打 tag 前用 `git rev-parse -q --verify refs/tags/<tag>` 检查，push main
  失败必须 `exit 1`，不得先打 tag；
- 发布提交前缀 `chore(release):` 由 job 级 `if` 防递归，不再拼 `[skip ci]`。

测试：`tests/unit/test_release_version.py`（70+ 用例，R1–R5/B1–B5 可测部分）与
`tests/unit/test_release_workflow_yaml.py`（现有结构硬断言 + 待接线项 xfail）。
