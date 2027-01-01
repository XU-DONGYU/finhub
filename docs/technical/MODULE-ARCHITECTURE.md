# finhub 模块全景与下钻架构图（v1.32.1）

> 本文汇总 `finhub` 当前最新的**全局分层架构图**与 **7 大核心模块内部下钻架构图**（均使用原生 Mermaid 语法，可在 GitHub 直接渲染）。
> 总体矢量概览见 [ARCHITECTURE.svg](ARCHITECTURE.svg) / [ARCHITECTURE.mmd](ARCHITECTURE.mmd)，分层契约说明见 [ARCHITECTURE.md](ARCHITECTURE.md)。

## 0. AST 分层边界约束摘要

依赖方向由 `tests/test_architecture_boundaries.py` 通过 Python `ast` 自动强制校验：

- **主链单向**：`frontend -> api -> services -> core -> parsing / sources -> db`；
- **`core/` 纯计算**：禁止导入 `fastapi`、`starlette`、`requests`、`httpx`、`sqlite3`、`api`、`services`、`sources`、`parsing`、`db`、`migration`、`runtime`；仅 `core/backtest.py` 允许单向委托 `backtest5m`；
- **`backtest5m/` 完全隔离**：禁止导入 `api`、`services`、`core`、`sources`、`parsing`、`db`、`web`、`migration`、`runtime`；
- **`api/routers/` 隔离**：禁止路由互引、禁止跨层导入 `db` / `core` / `parsing` / `sources` / `migration`，且禁止直接访问 `repos.<attr>`；
- **中立装配与叶子模块**：`runtime.py` 承接运行态单例装配，消除 `services -> api` 反向依赖；`models.py`、`units.py`、`core/etf_meta.py` 零内部 `finhub` 依赖；`utils/retry.py` 零 `finhub` 依赖。

---

## 1. 全局架构图（Macro Architecture）

```mermaid
flowchart TD
    subgraph External["外部流量与上游系统"]
        Browser["浏览器 https://reversion.top"]
        Worker["本地掘金 Worker (Bearer Token)"]
        Upstreams["外部行情与官方源 (腾讯 / fuyao / iFinD / 两所 / 中证 / BaoStock)"]
        Feishu["飞书机器人 Webhook (root 运维+业务 / 普通用户个人通道)"]
    end

    subgraph Edge["边缘网关与定时调度 (deploy/)"]
        Nginx["Nginx TLS 反代 (/ 直连 FinHub, /kb /capture /mcp 保留 /_kb_check)"]
        Timers["systemd 定时器 (User=ubuntu: screen/track/dragon/universe/backup/daily-notify/national-alert/juejin-funnel)"]
    end

    subgraph App["finhub 模块化单体 (127.0.0.1:8200)"]
        FE["frontend/ 显示层 (React 18 + Vite + ECharts, 离线零 CDN)"]
        API["api/ 接口与安全层 (FastAPI + Session/RBAC/CSRF, 11 组领域路由)"]
        CLI["cli.py 命令行入口 (initdb / sync / backup / notify / user)"]
        RT["runtime.py 中立装配根 (DB / Repos / HTTP / Registry / Cache 单例)"]
        SVC["services/ 应用编排层 (用例编排 / 缓存 / 鉴权 / 通知隔离)"]
        CORE["core/ 纯计算核心层 (网格 / 筛选 / 指标 / 组合 / 主力 + C99 _stats_c.c)"]
        BT5M["backtest5m/ 独立 5 分钟回测子包 (+ C99 _engine_c.c)"]
        SRC["sources/ 外部适配层 (能力链 + 熔断 + 降级)"]
        PARSE["parsing/ 纯解析层 (代码规范化 + 报文/Excel 解析)"]
        DB["db/ 持久化层 (SQLite WAL + 6 个领域 Repository + 幂等迁移)"]
        LEAF["零内部依赖叶子模块 (models / units / core/etf_meta / errors / config)"]
    end

    subgraph Storage["本地数据存储"]
        MainDB[("finhub.db (行情/筛选/主力/掘金/用户/实盘网格)")]
        IntraDB[("intraday.sqlite3 (5 分钟与日线回测缓存)")]
    end

    subgraph Infra["独立工程外围 (不进业务运行链)"]
        Tools["utils/retry.py (客户端退避) & tools/ci/ & tools/pm/"]
    end

    Browser --> Nginx --> FE
    Nginx --> API
    Worker --> Nginx
    Timers --> CLI

    FE -->|"相对路径 api/v1/*"| API
    API --> RT
    CLI --> RT
    API --> SVC
    API -->|"直接挂载路由"| BT5M
    CLI --> SVC

    SVC --> CORE
    SVC --> SRC
    SVC --> DB
    SVC -->|"5m 补数与粗筛"| BT5M
    CORE -->|"仅 core/backtest.py 单向委托"| BT5M
    SRC --> PARSE
    SRC --> Upstreams
    SVC --> Feishu

    DB --> MainDB
    BT5M -->|"只读"| IntraDB
    SRC -->|"5m 缓存写入"| IntraDB

    API -.-> LEAF
    SVC -.-> LEAF
    CORE -.-> LEAF
    SRC -.-> LEAF
    PARSE -.-> LEAF
```

---

## 2. 模块 1：`frontend/` 前端 SPA 内部架构

```mermaid
flowchart TD
    Main["main.tsx 入口"] --> App["App.tsx (QueryClient + ThemeProvider + ToastProvider + AuthProvider)"]
    App --> Gate{"AuthGate (未登录且开启鉴权?)"}
    Gate -->|"是"| Login["components/auth/LoginScreen.tsx (独立登录页)"]
    Gate -->|"否"| Shell["components/layout/AppShell.tsx (顶栏导航 + 主题切换 + 用户菜单 + root /ops 图标)"]

    subgraph Modals["用户菜单弹窗 (components/auth/)"]
        NotifyModal["NotifySettingsModal.tsx (个人飞书 Webhook + 3 项订阅 + 测试)"]
        PwdModal["ChangePasswordModal.tsx (修改自身密码)"]
    end
    Shell --> Modals

    subgraph Pages["Hash 路由页面 (pages/)"]
        P_Home["HomePage (#/) 3D Canvas 地形"]
        P_Over["OverviewPage (#/overview) 市场总览 + MyGridsPanel"]
        P_Scr["ScreenerPage (#/screener) 网格筛选"]
        P_Grid["GridPage (#/grid, #/backtest) 单票网格 + BacktestWorkspace"]
        P_Cmp["ComparePage (#/compare) 区间对比 Treemap"]
        P_Trk["TrackPage (#/track) 国家队资金与龙虎榜"]
        P_Ov["OverlapPage (#/overlap) ETF 重叠 + 组合回测"]
        P_JJ["JuejinPage (#/juejin) 掘金精测看板"]
        P_Ops["OpsPage (#/ops, 仅 root) 任务/数据源/备份 + UserManagementSection"]
        P_Wiki["WikiPage (#/wiki) 网格百科 (纯静态)"]
    end
    Shell --> Pages

    subgraph DomainComp["领域拆分组件 (禁止反向依赖 pages)"]
        C_Grid["components/grid/ (Form / LiveOrder / Diagnostics / Summary / constants)"]
        C_BT["components/backtest/ (Single / Plateau / Optimize / useBacktestRunner / validators)"]
        C_Scr["components/screener/ (TableSection / DetailDrawer / constants)"]
        C_Ops["components/ops/UserManagementSection.tsx (root 账户管理)"]
        C_My["MyGridsPanel.tsx + ActiveGridModal.tsx"]
        C_Chart["components/charts/ (BaseEChart / GridLadder / EquityCurve / MatrixHeatmap / Treemap / MainForce / Overlap / Portfolio)"]
        C_UI["components/ui/ (Card / DataTable / Drawer / Badge / Pager / StatePanel / RegimeBanner)"]
    end

    P_Over --> C_My
    P_Grid --> C_Grid
    P_Grid --> C_BT
    P_Scr --> C_Scr
    P_Ops --> C_Ops
    Pages --> C_Chart
    Pages --> C_UI

    subgraph CoreFE["状态、接口与纯计算 (hooks/ + lib/ + data/)"]
        Hooks["hooks/ (useAuth / useGlobalState / useTheme)"]
        API["lib/api.ts (统一信封 + CSRF 注入 + 401 回调)"]
        PureLib["纯计算与工具 (gridSummary / liveOrderCard / regimeAdjust / format / memory / constants)"]
        WikiData["data/wikiData.js (纯静态词条)"]
    end

    Pages --> Hooks
    Pages --> API
    C_Grid --> PureLib
    C_Grid -->|"按 username 隔离 localStorage (root 保留原键名)"| Hooks
    P_Wiki --> WikiData
```

---

## 3. 模块 2：`src/finhub/api/` 接口与安全门禁内部架构

```mermaid
flowchart TD
    Req["HTTP 请求"] --> GZip["GZipMiddleware"]
    GZip --> SecMW["app.py::security_middleware"]

    subgraph Guard["统一安全门禁"]
        PubCheck{"公开白名单? (/, /static, /health, /csrf, /auth/me|login|logout, /juejin/worker/*)"}
        PubCheck -->|"否"| AuthGate{"is_auth_required? (Session Cookie SHA-256 校验)"}
        AuthGate -->|"失败"| R401["401 UNAUTHORIZED + 安全头 + no-store"]
        AuthGate -->|"成功"| RoleGate{"/ops/* 或 /auth/users* 且 role != root?"}
        RoleGate -->|"是"| R403R["403 FORBIDDEN"]
        PubCheck -->|"是"| CsrfGate
        RoleGate -->|"否"| CsrfGate{"写方法且路径属 /ops, /my-grids, /auth?"}
        CsrfGate -->|"CSRF 或 Origin 失败"| R403C["403 FORBIDDEN"]
    end

    CsrfGate -->|"放行"| Deps["deps.py 依赖注入 (get_repos / get_db / get_current_user / require_root_user / actor_label)"]

    subgraph Routers["11 组完全隔离的领域路由 (routers/ + backtest5m)"]
        R_Auth["auth.py (登录/登出/改密/通知设置 + root 用户管理)"]
        R_AG["active_grid.py (/my-grids 按 user_id 隔离 + /brief + /brief/send)"]
        R_Ops["ops.py (强制 require_root_user: 状态/任务/日志/备份/运维通知)"]
        R_Biz["业务路由 (overview / screener / grid / track / overlap / portfolio / backtest)"]
        R_JJ["juejin.py (看板只读 + Worker Bearer Token 写接口)"]
        R_BT["backtest5m/router.py (独立挂载 /backtest5m/*)"]
    end

    Deps --> Routers
    Routers --> Schemas["schemas.py (Pydantic v2) & helpers.py (envelope / paginate)"]
    Schemas -->|"RequestValidationError"| ErrMap["app.py 中文异常映射 (_FIELD_LABELS, 不泄漏堆栈)"]
    Routers -->|"FinHubError"| ErrMap
```

---

## 4. 模块 3：`src/finhub/services/` 应用编排层内部架构

```mermaid
flowchart LR
    subgraph AuthNotify["认证与通知隔离域"]
        S_Auth["auth.py (scrypt 哈希 + 防爆破限流 + Session + 角色护栏)"]
        S_UN["user_notify.py (按用户路由与独立分发, env 仅 root 回退)"]
        S_DB["daily_brief.py (盘后简报 include_ops_alerts + 盘前国家队快讯)"]
        S_Ntf["notify.py (周报 + 飞书卡片 + SSRF/官方域名校验 + 脱敏)"]
        S_AG["active_grid.py (实盘网格 CRUD + 行情体检, 按 user_id 隔离)"]
    end

    subgraph MarketScreen["行情、筛选与分析域"]
        S_Mkt["market.py (DB 优先 + 实时补齐 + 区间对比缓存)"]
        S_Reg["regime.py (市场环境判定 + 300s TTL)"]
        S_Scr["screening.py (全市场指标重算 + 原子切换 active_run)"]
        S_Ana["analysis.py (单票网格分析 + 扫参热力图)"]
        S_Port["portfolio.py (2~3 只 ETF 组合联合回测 + 重叠诊断)"]
        S_Cache["cache.py (进程内 TTL 缓存)"]
    end

    subgraph TrackDomain["主力追踪与重叠域 (门面拆解)"]
        S_Trk["tracking.py (统一门面)"]
        S_TEtf["tracking_etf.py (ETF 份额/净值同步 + 资金流物化)"]
        S_TOv["tracking_overlap.py (指数权重同步 + 重叠矩阵/穿透)"]
        S_TDrg["tracking_dragon.py (龙虎榜多榜同步与席位合并)"]
        S_TMF["tracking_main_force.py (四大主力驾驶舱融合与空态契约)"]
        S_Trk --> S_TEtf
        S_Trk --> S_TOv
        S_Trk --> S_TDrg
        S_Trk --> S_TMF
    end

    subgraph QuantOps["掘金、5m 补数与运维域"]
        S_JJ["juejin_funnel.py (60d 5m 粗筛 + Worker 批次 + 完整版/脱敏版报告)"]
        S_Ens["intraday_ensure.py (5m 缓存补数 Singleflight + 排队 + 冷却降级)"]
        S_Sync["sync.py (全量同步管线 + 真实成交额回补)"]
        S_Jobs["jobs.py (后台子进程任务 + 锁 + 超时回收)"]
        S_Ops["ops.py + backup.py (健康检查 / CSRF 签发 / 审计 / 备份轮转)"]
    end

    S_UN --> S_DB
    S_UN --> S_Ntf
    S_UN --> S_JJ
    S_DB --> S_AG
    S_DB --> S_Mkt
    S_DB --> S_Trk
    S_DB --> S_Scr
    S_JJ --> S_Ens
    S_Sync --> S_Scr
    S_Sync --> S_Trk
    S_Jobs --> S_Ops
```

---

## 5. 模块 4：`src/finhub/core/` 纯计算核心层内部架构

```mermaid
flowchart TD
    subgraph PureStats["基础统计与统一口径 (零外部 I/O)"]
        C_C99["_stats_c.c (强制 C99 扩展: Wilder / ADF / Hurst / OU / ADX, 无 GIL)"]
        C_Stats["indicators_stats.py (委托 _stats_c)"]
        C_Vol["indicators_vol.py (ATR / HV / 通道 / 振幅)"]
        C_Canon["metrics_canonical.py (跨页面唯一指标口径)"]
        C_Meta["etf_meta.py (叶子模块: 宽基 ETF 静态元数据)"]
        C_Stats --> C_C99
    end

    subgraph GridBiz["网格、筛选与组合计算"]
        C_Grid["grid_engine.py (中轴 / 间距 / 主辅网格 / 资金约束)"]
        C_BT["backtest.py (唯一单向桥接: 委托 backtest5m.engine)"]
        C_Port["portfolio.py (公共日对齐 + 多腿净值/Sharpe/相关性)"]
        C_ScrCfg["screen_config.py"]
        C_ScrRule["screen_rules.py (硬过滤 + 打分 + 网格建议)"]
        C_CB["cb_engine.py (可转债债底 / YTM / 强赎 / 双低)"]
        C_Risk["risk.py (单票风险提示)"]
        C_AG["active_grid.py (实盘网格水位/破网/最低佣金体检)"]
    end

    subgraph MarketTrack["市场与主力纯算法"]
        C_Cmp["market_compare.py (区间涨跌 / 分位 / 市值加权)"]
        C_Reg["market_regime.py (20日区间强弱 + 5日国家队资金流判定)"]
        C_Flow["etf_flow.py (份额变化 / z值 / P99 / L1-L2 信号)"]
        C_MF["main_force.py (四大主力归因与定义)"]
        C_Ov["overlap.py (SigmaMin / 覆盖率 / Jaccard / 矩阵 / 行业)"]
    end

    C_Grid --> C_Vol
    C_Port --> C_Grid
    C_Port --> C_BT
    C_Port --> C_Vol
    C_ScrRule --> C_ScrCfg
    C_ScrRule --> C_Grid
    C_ScrRule --> C_CB
    C_ScrRule --> C_Stats
    C_Flow --> C_Meta
    C_MF --> C_Flow
```

---

## 6. 模块 5：`src/finhub/backtest5m/` 独立 5 分钟回测子包内部架构

```mermaid
flowchart TD
    Router["router.py (/api/v1/backtest5m/*, 边界校验 + _HEAVY_BACKTEST_LOCK + 熔断开关)"]
    Params["params.py (环境变量开关 + 参数默认值与校验)"]
    Service["service.py (编排门面: run_single / 行情载入 / 兼容转发)"]

    subgraph Runners["计算运行器与报告"]
        R_Plateau["plateau_runner.py (滚动窗口 K x 止损高原 + TPE 去偏 + 盲测)"]
        R_Opt["optimize_runner.py + optimizer.py (Optuna TPE, 缺包退化网格)"]
        R_Rep["report.py + report_render.py (零依赖内置 SVG/HTML, 可选 quantstats)"]
    end

    subgraph Engine["仿真内核与交易规则"]
        Rules["trade_rules.py (主板/创业板/科创/北交所/ETF/可转债 规则解析)"]
        Grid5m["grid.py (区间/ATR/等比建格 + precompute_context)"]
        Eng["engine.py (PreparedBars 窗口预编译 + 移网/止损/撮合)"]
        C99["_engine_c.c (强制 C99 扩展: Zero-Dict 切片仿真, 无 GIL)"]
        Metrics["metrics.py (年化 / 回撤 / Sharpe / Calmar / 胜率)"]
    end

    subgraph DataLayer["只读数据与缓存"]
        Cache["cache.py (进程内有界结果缓存, 按水位指纹失效)"]
        Data["data.py (只读 SQLite 5m/daily, raw tuples 快路径)"]
        Intra[("intraday.sqlite3 (只读)")]
    end

    Router --> Params
    Router --> Service
    Router --> R_Plateau
    Router --> R_Opt
    Router --> R_Rep

    Service --> Cache
    Service --> Data
    R_Plateau --> Service
    R_Opt --> Service
    R_Rep --> Service

    Service --> Rules
    Service --> Grid5m
    Service --> Eng
    R_Plateau --> Eng
    R_Opt --> Eng
    Eng --> C99
    Eng --> Metrics
    Data --> Intra
```

---

## 7. 模块 6：`src/finhub/sources/` & `parsing/` 外部适配与解析内部架构

```mermaid
flowchart LR
    Base["sources/base.py (MarketDataSource / TrackSource 协议)"]
    Reg["sources/registry.py (能力链 + 熔断器 + 源状态上报)"]
    HTTP["sources/http.py (有界重试 <=3 + 超时 + 限速 + 脱敏日志)"]

    subgraph Adapters["数据源适配器 (sources/)"]
        A_TX["tencent.py (批量快照 + 日K前复权)"]
        A_FY["fuyao.py (批量快照/日K + 龙虎榜三榜 + 标的池)"]
        A_IF["ifind.py (quantapi 历史行情与估值, 可选)"]
        A_CSI["csindex.py (中证月末 closeweight.xls)"]
        A_Trk["track_feeds.py (两所 ETF 份额 + 天天基金净值 + 国证权重)"]
        A_5m["intraday.py (BaoStock -> 东财 -> 腾讯, 写入 intraday.sqlite3)"]
    end

    subgraph Parsers["纯解析层 (parsing/, 零网络/零DB)"]
        P_Sym["symbols.py (代码规范化 / 交易所推断 / thscode)"]
        P_TX["tencent.py"]
        P_FY["fuyao.py"]
        P_IF["ifind.py"]
        P_File["files.py (Excel / 份额 / 净值解析)"]
    end

    Reg --> Base
    Reg --> A_TX
    Reg --> A_FY
    Reg --> A_IF
    A_TX --> HTTP
    A_FY --> HTTP
    A_IF --> HTTP
    A_CSI --> HTTP
    A_Trk --> HTTP

    A_TX --> P_TX
    A_FY --> P_FY
    A_IF --> P_IF
    A_CSI --> P_File
    A_Trk --> P_File
    A_5m --> P_Sym
    P_TX --> P_Sym
    P_FY --> P_Sym
    P_IF --> P_Sym
```

---

## 8. 模块 7：`src/finhub/db/` 持久化与多用户数据隔离内部架构

```mermaid
flowchart TD
    DDL["schema.sql (唯一 DDL 事实来源, 随 wheel/sdist 分发)"]
    Conn["connection.py::Database (WAL + 事务/只读/备份 + 幂等迁移)"]
    Common["common.py (JSON_FIELDS / PERCENT_FIELDS / now_iso / dumps / loads)"]
    Facade["repositories.py::Repos (聚合门面)"]

    DDL --> Conn
    Conn --> Facade

    subgraph Repos["6 个按领域拆分的 Repository"]
        R_Mkt["market_repo.py (instrument, bar_daily, stock_cap, metric, cb_profile)"]
        R_Scr["screen_repo.py (screen_run, screen_result, screen_state)"]
        R_Trk["track_repo.py (etf_*, index_*, overlap_*, dragon_tiger_*)"]
        R_JJ["juejin_repo.py (juejin_batch, candidate_result, paper_track, sim_snapshot)"]
        R_Ops["ops_repo.py (OpsRepository + ActiveGridRepository 按 user_id 隔离)"]
        R_Usr["user_repo.py (users, user_session SHA-256, user_notify_setting)"]
    end

    Facade --> Repos
    Repos --> Conn
    Repos --> Common
```

幂等迁移函数：`connection.py` 中的 `_ensure_active_grid_user_id`、`_ensure_notify_log_user_id` 与 `_migrate_multi_user`（新库零写入，`notify_log` 按 `(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent'` 独立去重）。
