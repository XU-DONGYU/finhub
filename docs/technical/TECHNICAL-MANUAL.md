# FinHub 技术手册（Technical Manual）

> 适用对象：负责开发、维护、扩展或部署 FinHub 的工程师。
> 本文档基于最新代码库编写，涵盖系统分层架构、核心算法与交易规则、5 分钟回测子系统、数据底座、外部数据源链路、前端架构、CLI 与定时巡检、以及质量保障体系。
>
> 关联文档：[MODULE-ARCHITECTURE.md](MODULE-ARCHITECTURE.md) · [TECH-ARCHITECTURE.md](TECH-ARCHITECTURE.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [API_SPEC.md](API_SPEC.md) · [backtest5m.md](backtest5m.md) · [DEPLOYMENT.md](DEPLOYMENT.md) · [RQALPHA-CHECKLIST.md](RQALPHA-CHECKLIST.md)

---

## 1. 系统总览与设计原则

**FinHub**（当前 `v1.32.2`）是一个面向 A 股股票、场内 ETF、可转债及美股 ETF 的**模块化单体（Modular Monolith）**量化研究与网格交易分析平台。

### 1.1 技术栈
- **后端**：Python 3（本地 3.11 / 生产 3.14）· FastAPI + Starlette + Pydantic v2 + Uvicorn
- **数值与原生加速**：NumPy · pandas（解析/QuantStats 路径）· 强制 C99 原生扩展（`setup.py` 以严格 IEEE-754 浮点精度编译 `src/finhub/core/_stats_c.c` 与 `src/finhub/backtest5m/_engine_c.c`）· Optuna（TPE 贝叶斯参数搜索，可选）· QuantStats（绩效报告，可选）
- **数据存储**：SQLite（WAL 模式）：业务主库 `data/finhub.db`（6 个领域 Repository + 幂等迁移）+ 5 分钟/日线缓存库 `data/intraday.sqlite3`
- **前端**：React 18 + TypeScript + Vite + Tailwind CSS v3 + TanStack Query + React Router + 按需引入 ECharts + 本地 `@fontsource/inter` 字体；源码位于 `frontend/`，经 `vite build` 编译输出离线静态产物至 `src/finhub/web/` 随仓库提交（零外链 CDN，生产与 Python CI 无需 Node.js）
- **安全与隔离**：内置多用户认证（`scrypt` 随机盐密码哈希 + SHA-256 会话 Cookie + RBAC + CSRF + 防爆破限流），个人实盘网格（`active_grid`）与飞书通知（`user_notify.py`）严格按用户隔离，运维接口与告警仅限 `root`
- **部署与运维**：nginx TLS 反代（`https://reversion.top/` 直连 FinHub，`/kb/` 保留 `/_kb_check`；限流与 600s 超时）+ systemd（常驻服务与业务定时器统一 `User=ubuntu`，`finhub-autodeploy.service` 为 `User=root`）+ Git 自动拉取部署

### 1.2 核心设计原则
1. **依赖单向流动**：`frontend → api → services → core → parsing/sources → db`，由 `runtime.py` 中立装配根消除反向依赖，并由 `tests/test_architecture_boundaries.py` AST 守卫静态检查。
2. **核心计算纯函数化**：`src/finhub/core/` 不依赖 FastAPI、requests 或 sqlite3（仅 `core/backtest.py` 允许单向委托 `backtest5m`），支持完全离线单元测试。
3. **5 分钟回测子系统独立**：`src/finhub/backtest5m/` 禁止 import `api/services/core/sources/parsing/db/web/migration/runtime`，由 AST 测试守卫静态检查，防止架构退化。
4. **严格无未来函数（Look-Ahead Free）**：所有回测与参数寻优构建网格区间、ATR 时，只使用测试窗开始日**严格早于（`<`）**该日的历史日线。
5. **不伪造数据**：数据源缺失时明确降级、报错或显示 `—`，不做随机补造或插值。

---

## 2. 目录结构与分层职责

| 层级 | 目录 | 核心模块与职责 |
|---|---|---|
| **显示层** | `frontend/` → `src/finhub/web/` | React 18 + Vite 离线 SPA：`App.tsx`（`AuthGate` + Hash 路由）、`components/layout/AppShell.tsx`（顶栏、主题、用户菜单、`root` `/ops` 入口）、`components/auth/`（`LoginScreen` / `NotifySettingsModal` / `ChangePasswordModal`）、`pages/`（`HomePage`、`OverviewPage`、`ComparePage`、`ScreenerPage`、`GridPage`、`BacktestWorkspace`、`TrackPage`、`OverlapPage`、`JuejinPage`、`OpsPage`、`WikiPage`）、`data/wikiData.js`（102 词条纯静态百科）及 `components/{grid,backtest,screener,ops,charts,ui}/` |
| **接口层** | `src/finhub/api/` | `app.py`（内置 Session/RBAC/CSRF/CSP/GZip/中文校验错误映射）、`schemas.py`（Pydantic v2 契约）、`deps.py`、`helpers.py`、`routers/`（11 组领域路由：`overview`/`screener`/`grid`/`backtest`/`track`/`overlap`/`portfolio`/`juejin`/`active_grid`/`auth`/`ops`） |
| **中立装配根** | `src/finhub/runtime.py` | 集中装配 DB / Repos / HTTP / Registry / Cache 单例，供 `api`、`cli`、`services` 共用 |
| **应用层** | `src/finhub/services/` | `auth.py`（认证/RBAC/限流）、`user_notify.py`（按用户分流与隔离）、`daily_brief.py`（盘后简报与盘前国家队快讯）、`notify.py`（周报与 SSRF/飞书域名校验）、`active_grid.py`、`juejin_funnel.py`、`intraday_ensure.py`、`portfolio.py`、`regime.py`、`sync.py`、`screening.py`、`analysis.py`、`market.py`、`tracking.py`（门面拆解 `tracking_etf`/`tracking_overlap`/`tracking_dragon`/`tracking_main_force`）、`jobs.py`、`ops.py`、`backup.py`、`cache.py` |
| **核心层** | `src/finhub/core/` | `_stats_c.c`（强制 C99 统计加速）、`indicators_stats.py`、`indicators_vol.py`、`metrics_canonical.py`、`etf_meta.py`（叶子模块）、`grid_engine.py`、`backtest.py`（唯一桥接 `backtest5m`）、`portfolio.py`、`screen_config.py`、`screen_rules.py`、`cb_engine.py`、`etf_flow.py`、`main_force.py`、`market_compare.py`、`market_regime.py`、`overlap.py`、`active_grid.py`、`risk.py` |
| **5m 独立子系统** | `src/finhub/backtest5m/` | `_engine_c.c`（强制 C99 仿真内核）、`cache.py`（结果缓存）、`data.py`（只读 SQLite）、`params.py`、`trade_rules.py`、`grid.py`、`engine.py`、`metrics.py`、`optimizer.py`、`optimize_runner.py`、`plateau_runner.py`、`report.py`、`report_render.py`、`service.py`、`router.py` |
| **适配与解析层** | `src/finhub/sources/` & `src/finhub/parsing/` | 适配：`base.py`、`http.py`（超时/退避/脱敏）、`registry.py`（能力链+熔断）、`tencent.py`、`fuyao.py`、`ifind.py`、`csindex.py`、`track_feeds.py`、`intraday.py`（BaoStock → 东方财富 → 腾讯）；解析：`symbols.py`、`tencent.py`、`fuyao.py`、`ifind.py`、`files.py` |
| **数据层** | `src/finhub/db/` | `connection.py`（SQLite WAL + 幂等迁移）、`schema.sql`（单一 DDL）、`common.py`、`repositories.py`（`Repos` 门面）及 **6 个领域 Repository**：`market_repo.py`、`screen_repo.py`、`track_repo.py`、`juejin_repo.py`、`ops_repo.py`、`user_repo.py` |

---

## 3. 核心算法与量化口径

### 3.1 跨页面唯一指标口径（`core/metrics_canonical.py` & `core/indicators_stats.py`）
- **年化波动率（`vol_ann`）**：近 `250` 个交易日对数收益率标准差（`ddof=1`）× $\sqrt{242}$。
- **ATR(14)%**：Wilder 平滑（$\alpha = 1/14$，前 14 项简单平均作种子）计算的真实波幅均值 ÷ 最新收盘价 × 100%。
- **OU 半衰期（`half_life`）**：$\Delta \ln P_t = a + b \ln P_{t-1}$，$\theta = -b$，$\text{half\_life} = \ln 2 / \theta$（要求 $b < 0$）。
- **ADF p 值（`adf_p`）**：基于 MacKinnon 临界值分段线性插值的近似单位根检验 p 值。
- **Hurst 指数（`hurst`）**：基于对数价差标准差的简化 R/S 法，使用固定随机种子（`20261117`）运行 `HURST_CALIB_SIMS=200` 次随机游走校准至 $\approx 0.5$，`_rw_calibration` 采用 `@lru_cache(maxsize=1024)` 缓存不同样本长度的基准值。
- **ADX**：Wilder DMI 体系（14 日）趋势强度指标，用于识别并过滤单边趋势行情。

### 3.2 筛选硬过滤与多因子打分（`core/screen_config.py` & `core/screen_rules.py`）
- **分资产硬过滤**：
  - A 股个股：剔除 ST/退市、上市不满 730 天、日均成交额 $< 5000$ 万、年化波动 $< 10\%$、非均值回归（半衰期不在 `3~20` 日或 $b \ge 0$）、涨跌停占比 $> 2\%$、停牌占比 $> 1\%$。
  - 场内 ETF：剔除货币/现金/短融类、上市不满 365 天、日均成交额 $< 1$ 亿、年化波动 $< 6\%$、半衰期不在 `3~30` 日。
  - 可转债：价格 `95~125` 元、转股/纯债溢价率 $\le 30\%$、发行规模 `2~20` 亿、剩余期限 $\ge 1.5$ 年、评级 $\ge \text{AA-}$、强赎进度 $< 10/15$、YTM $> -3\%$。
- **综合多因子打分**：
  - **均值回归（35%）**：`adf_p` 池内逆序、`hurst` 池内逆序、`half_life` 区间得分；
  - **波动性（25%）**：年化波动与 `ATR%` 理想区间得分；
  - **区间稳定性（20%）**：`adx` 越低越好、`slope_ann` 绝对值越小越好、`ch_width` 通道宽度、中位线穿越次数，以及**250 日箱体位置安全分**（`close` 处于 `[P20, P80]` 中下沿得分高，高于 `P80` 追高线性惩罚）；
  - **流动性（20%）**：个股按 `0.7 × 成交额排名 + 0.3 × 换手率得分`；ETF 更侧重成交额规模（`0.85 × 成交额排名 + 0.15 × 换手率得分`）。
- **网格参数建议（`plan_for`）**：
  - 按 Tick 精度对齐（股票 `0.01` 元、ETF/可转债 `0.001` 元）；
  - 计算 `lot_size`（股票/ETF `100` 股、可转债 `10` 张）、`min_lot_cost` 与 `lot_affordable`（单格资金不足 1 手时在 `flags` 提示风险）。

---

## 4. 5 分钟回测子系统（`finhub/backtest5m/`）

### 4.1 网格构建（`grid.py`）
- **区间算法（`band_mode`）**：
  1. `pct_250`（前端默认推荐）：取测试窗前最多 250 个交易日收盘价的 15% 与 85% 分位，外扩 `0.5 × ATR14` 作为缓冲，抗单日极端插针毛刺；
  2. `median_atr`：以 60 日收盘价中位数为中心，上下各取 `± 3.0 × ATR14`；
  3. `60d_hl`（默认兜底兼容）：取前 60 日最高/最低内缩 2%。
  - 支持 `lower_override` / `upper_override` 手动覆盖；区间过窄（`< 15%`）时退回 `median60 ± 8%`，锚定价越界时自动外扩 4%。
- **格距与档位**：
  - 目标格距 `gap = k × ATR14%`，受 `min_gap`（`价差 + 2×滑点 + 往返交易成本 + 0.15% 缓冲`）和 `max_gap`（8%）约束；
  - 按 `tick_size` 对齐生成等比档位 `levels`。
- **单网格 1 手模式（`single_lot=True`）**：每格固定 `100` 股；当 `auto_capital=True` 时自动按所有可买档位所需资金累加（含佣金、过户费、滑点及 1% 缓冲）生成总资金。

### 4.2 撮合引擎与 A 股规则（`engine.py`）
- **Bar 内价格路径**：阳线（$C \ge O$）走 `prev_close → open → low → high → close`；阴线走 `prev_close → open → high → low → close`。
- **资产级交易成本**（支持前端显式覆盖，缺省按代码自动推断）：
  - **佣金**：$\max(\text{成交额} \times \text{fee\%}, \text{最低佣金})$；
  - **印花税（仅卖出）**：A 股股票默认 `0.05%`，ETF 与可转债 `0.0%`；
  - **过户费（每边）**：沪深股票默认 `0.001%`（万 0.1），买入、卖出各计一次；ETF 与可转债 `0.0%`。`transfer_fee_pct` 是每边费率，显式传 `0` 可关闭。
- **A 股约束**：
  - **T+1**：按 `trading_day` 严格限制当日买入仓位当日不可卖出；
  - **涨跌停**：一字板（`high == low` 且相对前收涨跌幅达阈值）整根 bar 不撮合；开盘即封死跌停时禁止按开盘价止损强平，延迟至后续开板再清算；
  - **自动底仓（`auto_base_from_price=True`）**：开盘按 `klines[0]["open"]` 上方待卖格数（`lv >= first_open`）自动以每格 1 手建立初始底仓。
- **寻优轻量模式**：`record_trades=False, daily_equity_only=True` 跳过成交明细 dict 分配并按日原地更新权益点，同时逐 bar 实时计算精确最大回撤，大幅降低 `run_plateau` 与 `run_optimize` 内存开销。

### 4.3 三种参数获取方法
1. **单次回测（`run_single`）**：固定 `(k, stop_loss_pct)` 逐 bar 回测，支持 QuantStats / 内置渲染 HTML 绩效报告。
2. **参数高原（`run_plateau`）**：Walk-Forward 滚动窗口（样本内扫描 `k × 止损` → 样本外独立验证 → 按众数锁定参数 → 最终盲测段验收），热力图指标为 $\text{plateau\_score} = \text{mean} - \text{stdev}$（回撤类取负）。
3. **参数搜索（`run_optimize`）**：单次样本内外切分，样本内使用 Optuna TPE 贝叶斯优化（缺失时退化为穷举）寻优，再到样本外验证，可选与穷举对照。

---

## 5. 数据接入、并发安全与每周推送

### 5.1 证券代码识别（`parsing/symbols.py`）
- `infer_asset(raw)` 自动识别前缀：`51/52/56/58/15/16` → `etf`；`11/12` → `cb`；`60/68/00/30/4/8/92` → `stock`；字母 ticker → `us_etf`。
- `routers/grid.py`、`services/analysis.py`、`sources/intraday.py`（BaoStock、东财 `secid`、腾讯 `mkline`）均基于 `infer_asset` 统一路由，完整支持股票与 ETF。

### 5.2 BaoStock 会话隔离（`sources/intraday.py`）
- `_BaoStockSession` 在进入时保存 `socket.getdefaulttimeout()`，仅在会话期间临时设为 `BAOSTOCK_SOCKET_TIMEOUT=30`，并在 `__exit__` 及登录异常路径的 `finally` 中无条件恢复原全局超时。

### 5.3 CLI、账号管理与飞书通知隔离（`cli.py`、`services/notify.py` & `services/user_notify.py`）
- 数据同步与备份：`python -m finhub.cli sync [screen|track|overlap|dragon|universe|all]`、`backup`（保留最近 `FINHUB_BACKUP_KEEP` 份，默认 7）、`initdb`。`sync` 分支与 `services/jobs.py::JOBS` 对齐；外部数据源失败时输出 `{"ok": false, "error": {...}}` 结构化 JSON 并返回非零退出码，`sync all` 保留各阶段 `error` 摘要，详见 `ARCHITECTURE.md` §8.1。
- **4 类飞书通知渠道**：
  1. `weekly-notify [--webhook URL] [--top-n 5] [--dry-run]`：每周巡检推送（HTTP `POST /api/v1/ops/notify/send` 仅 `root` 可调用且只使用环境变量 `FINHUB_NOTIFY_WEBHOOK`，忽略请求体地址；`send_webhook` 强制 `https` 并阻断回环/链路本地/私网/云元数据 IP）；
  2. `daily-notify [--webhook URL] [--dry-run] [--force] [--date YYYY-MM-DD]`：交易日 `17:10`（`finhub-daily-notify.timer`）向活跃、已订阅且已绑定 Webhook 的用户独立推送《盘后决策简报》；
  3. `national-alert [--webhook URL] [--dry-run] [--force] [--date YYYY-MM-DD]`：周二至周六 `08:55`（`finhub-national-alert.timer`）盘前国家队异动快讯（无异动静默跳过）；
  4. `juejin-notify --batch-id ID [--webhook URL] [--dry-run]`：掘金周度精测决策简报（另有 `juejin-funnel`、`juejin-paper-track` 配合 `finhub-juejin-funnel.timer` 运行）。
- **运维与用户通知隔离（`services/user_notify.py`）**：
  - 个人飞书 Webhook 与三项订阅开关保存在 `user_notify_setting`（仅允许 `open.feishu.cn` / `open.larksuite.com` 官方路径，API 返回仅含脱敏值 `webhook_masked`）；
  - `notify_log` 按 `(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent'` 独立去重；
  - 非 `root` 用户**绝不回退**服务器环境变量 `FINHUB_NOTIFY_WEBHOOK` / `FINHUB_JUEJIN_WEBHOOK`，也不接收数据源异常、过期巡检、Worker 主机或仿真挂机等运维信息（`daily_brief` 通过 `include_ops_alerts` 隔离，掘金简报对普通用户仅推送脱敏版）。
- **账号管理 CLI（`python -m finhub.cli user`）**：
  - 支持 `list`、`create`、`upsert`、`set-password`、`set-active`、`mint-smoke-session`、`revoke-session`（通过 `--password-file` / `--password-stdin` / `--token-stdin` 传入凭证，输出从不包含密码哈希）；
  - `create`/`upsert`/`set-password` 支持 `--allow-legacy-length`，修改密码/停用/更新时自动吊销目标用户旧会话。
- 周报空状态：`build_weekly_digest` 产出 `screen_has_run`，与 `GET /api/v1/health` 的 `last_screen_run` 共用 `services.screening.last_screen_run_at`——优先看最后一次成功的 `screen` 任务，否则看最新 `screen_run`（已结束用 `finished_at`，运行中用 `started_at`）。运行中、失败但已结束的 run 都算“已执行过筛选”。空库两者皆无时，各类别写「尚未执行筛选」；已有筛选运行但通过列表为空时，仍写「暂无通过筛选的标的」，避免把“还没跑筛选”误报成“筛选后没有合格标的”。成功任务缺 `finished_at` 的脏数据按未执行处理，不静默回退 `screen_run`。旧库缺 `screen_run`/`job_run` 表或 run 的 `started_at`/`finished_at` 都为空时降级为 `screen_has_run=false`，不抛异常，也不写入新 run。两份入口不再各自实现该判断，防止口径漂移。
- 数据源状态空状态：`build_weekly_digest` 一次性读取 `repos.ops.sources()`，除既有的 `source_alerts` 外新增 `sources_initialized: bool(sources)`。`format_digest_markdown` 的渲染优先级为：`source_alerts` 非空 → 「■ 数据源异常告警（N）」；否则 `sources_initialized is False` → 「■ 数据源状态：尚未同步（暂无状态记录）」；否则 → 「■ 数据源状态：全部正常」。缺省 `sources_initialized` 的旧摘要按 `True` 处理，保持向后兼容；因此空库（刚 `initdb`、`source_status` 无记录）不会再误报「全部正常」。

### 5.4 主力资金归因引擎与指数重叠增强（`core/main_force.py` & `core/overlap.py`）
- **四大主力归因（`core/main_force.py`）**：
  - `classify_etf_row(row, index_ret)`：按优先级将单只 ETF 日频申赎归因至唯一主力，避免同一笔资金重复计数——核心宽基（`000016`/`000300`/`000905`/`000852`）在触发 `L1`/`L2` 异常信号或指数跌幅 $\le -1.0\%$ 且净申购 $\ge 3$ 亿元时归为 `national_team`（国家队/中央汇金系）；价值宽基（`000016`/`000300`/`000510`）常态申赎归为 `bank_insurer`（银行/险资/社保）；其余成长宽基归为 `institution`（机构席位/公募）。
  - `summarize_day(etf_rows, dt_items, index_rets)`：联合 ETF 归因金额与龙虎榜 `org_net_buy`（归入 `institution`）、`hot_money_net_buy`（归入 `hot_money`），由 `services/tracking.py::main_force_payload` 聚合为当日摘要、窗口累计序列（附 `000300` 基准走势）与统一异动线索流。
- **指数重叠增强（`db/repositories.py` & `services/tracking.py`）**：
  - 修复 `TrackRepository.overlap_pair` 在查询反向配对 `(b, a)` 时完整交换 `only_a/only_b`、`cov_a_b/cov_b_a`、`cw_a_b/cw_b_a`、`mv_a_b/mv_b_a` 与 `ind_dist`；
  - `overlap_indices` 补充返回 `dates` 快照日期列表，`overlap_pair` 补充按证券代码前缀统计的 `board_dist` 板块分布汇总，`overlap_members` 支持 `q` 关键词过滤。

### 5.5 无外网离线演示库（`scripts/seed_offline_demo.py`）

**定位**：工程/沙箱辅助脚本，不在 `web → api → services → core → parsing/sources → db` 运行时依赖链上。它只写本地 SQLite，不访问网络、不 import `finhub.sources`，也不修改 `src/finhub/` 的同步、`ensure`、`backtest5m` 或 `verify_concurrency.py` 逻辑；生产环境仍以 `sync` / `ensure` 为准。

**CLI 契约**：

```bash
python scripts/seed_offline_demo.py [--data-dir DIR] [--intraday-cache FILE] [--force]
```

| 参数 | 默认值 | 说明 |
|---|---|---|
| `--data-dir` | `FINHUB_DATA_DIR`，否则 `data/` | 业务库目录；`finhub.db` 固定写入 `<data-dir>/finhub.db`。 |
| `--intraday-cache` | `FINHUB_INTRADAY_CACHE`，否则 `<data-dir>/intraday.sqlite3` | 5 分钟缓存路径，与 `backtest5m.data.cache_path()` 的环境变量口径一致。 |
| `--force` | 关闭 | 目标 `finhub.db` 已含业务数据时允许重建。 |

**安全保护**：脚本先以只读方式检查目标 `finhub.db` 的 `instrument` / `screen_run` 是否非空；非空且未传 `--force` 时返回退出码 `1`，stdout/stderr 给出 `DATA_EXISTS` 结构化错误，不修改业务库或缓存。目标文件不是可读 SQLite 或读取失败时按“有数据”fail-closed 处理。`--force` 只删除目标 `finhub.db` 及其 `-wal`/`-shm`；5 分钟缓存只 `DELETE` 演示代码 `sh.600000`/`sh.510300` 的旧行，保留其它标的，避免误伤已有本地缓存。

**写入内容（固定以 `2026-11-27` 为数据日，确定性生成）**：

- 业务库：`instrument`（stock `600000`、ETF `510300`/`510050`）、150 根 `bar_daily`/只、`metric`、一条成功且已激活的 `screen_run` + `screen_result` + `screen_state`（stock/etf）、`etf_share`/`etf_flow_day`/`etf_flow_signal`（最后 6 个交易日）、`dragon_tiger_day`/`dragon_tiger_stock`、`index_weight`/`overlap_pair`/`overlap_matrix`、`source_status`，以及 `meta` 中的 `last_screen_run` / `last_track_sync` / `last_overlap`。
- 5 分钟缓存：与 `backtest5m.data` 完全一致的 `bars` 表（主键 `(code, frequency, adjustflag, timestamp)`）；每只演示标的 2880 根 `frequency='5'` 与 150 根 `frequency='d'`，`adjustflag='2'`，满足 `MIN_BARS_5M=2000` 与前置日线上下文要求。若缓存已有 `coverage` 表，同时刷新演示代码的覆盖区间。

**端到端复现**：

```bash
python scripts/seed_offline_demo.py --data-dir data
export FINHUB_DATA_DIR="$PWD/data"
export FINHUB_INTRADAY_CACHE="$PWD/data/intraday.sqlite3"
python -m finhub.cli serve

# 三个场景 + 并发验证（另开终端）
curl -s http://127.0.0.1:8200/api/v1/health
curl -s 'http://127.0.0.1:8200/api/v1/screener/items?asset=stock'
curl -s http://127.0.0.1:8200/api/v1/track/main-force
curl -s http://127.0.0.1:8200/api/v1/backtest5m/options
curl -s -X POST http://127.0.0.1:8200/api/v1/backtest5m/run \
  -H 'Content-Type: application/json' -d '{"code":"600000","k":0.7,"stop_loss_pct":5.0}'
python scripts/verify_concurrency.py --workers 4 --tasks 6
```

`/backtest5m/options` 的 `codes` 已含 `sh.600000`/`sh.510300`，因此 `verify_concurrency.py` 走“已有缓存”分支，不会调用 `ensure`；stderr 输出「缓存标的 2 个」，退出码 `0`。这使空库冷启动的 503 路径与“离线演示库可直接跑通”的路径互不混淆。

**测试锚点**：`tests/scripts/test_seed_offline_demo.py` 的 4 个用例分别锁定覆盖保护、`/health`+筛选+主力 API、`/backtest5m/options`+`/run`、以及 4 路并发 `verify_concurrency.py` 跳过 `ensure`；原有 `tests/scripts/test_verify_concurrency.py` 的空缓存/`ensure` 503/已有缓存契约保持不变。

---

## 6. 质量保障与测试

运行全量测试：
```bash
python -m pytest tests -q
```
5 分钟回测口径的完整测试锚点见 `docs/technical/ARCHITECTURE.md` §9.1；关键测试守卫包括：
- `tests/test_architecture_boundaries.py`：全仓库 AST 分层边界守卫（含延迟导入与 `TYPE_CHECKING`），锁定主链单向、`core` 禁 I/O（仅 `core/backtest.py` 单向委托 `backtest5m`）、`backtest5m` 完全隔离、`api/routers` 禁互引与直连 `repos.<attr>`、`utils` 与叶子中立模块零内部依赖；
- `tests/test_native_acceleration.py`：强制 C99 扩展（`_stats_c` / `_engine_c`）加载与数值精度一致性；
- `tests/test_auth_and_multiuser.py` & `tests/test_user_notifications.py`：内置多用户认证（`scrypt`/Session/RBAC/CSRF/限流/会话吊销）、`active_grid` 按 `user_id` 隔离、个人飞书通知绑定脱敏与普通用户绝不回退 env Webhook；
- `tests/test_daily_brief.py`、`tests/test_active_grid_core.py` & `tests/test_active_grid_api.py`：盘后简报（`include_ops_alerts` 隔离）、盘前国家队快讯与实盘网格体检/CRUD；
- `tests/test_juejin_repo.py`、`tests/test_juejin_funnel.py` & `tests/test_juejin_router.py`：掘金周度粗筛、批次仓储、Worker Bearer Token 鉴权与脱敏报告；
- `tests/test_portfolio_core.py`、`tests/test_portfolio_service.py` & `tests/test_portfolio_api.py`：低重叠 ETF 组合联合回测与重叠诊断；
- `tests/test_compare_api.py`、`tests/test_market_regime.py` & `tests/test_systemd_units.py`：区间复盘、市场环境判定与 systemd 单元 `User=ubuntu` 契约校验；
- `tests/test_backtest5m_data.py`：AST 静态扫描禁止 `backtest5m` 跨包 import；
- `tests/test_backtest5m_rules.py`：T+1、佣金、ETF 免印花税、沪深股票过户费、一字板涨跌停锁死、`volume=0` 停牌不撮合且阻断止损清仓、`volume` 缺失兼容、双边滑点、跳空止损与滑点叠加、逐笔费用只计一次、轻量寻优一致性、单网格 1 手/自动底仓、`pct_250`/`median_atr` 区间算法；
- `tests/test_backtest5m_limit_pct.py`：未指定 `price_limit_pct` 时按主板/创业板/科创板/ETF/可转债/北交所推导，带前缀未知板块降级 9.9%，裸代码按股票兼容，ST 显式 5.0% / 显式 0 关闭（同时断言 `default_limit_pct` 仍在），且板块默认阈值真正参与一字板判定（端到端）；
- `tests/test_price_limit_resolve.py`：不读行情的纯解析表，覆盖主板/创业板/科创板/北交所/ETF/可转债、未知代码降级 `board_detected=false`、显式 5.0/0 覆盖与非法代码 400；
- `tests/test_backtest5m_run_price_limit.py`：`/run` 回显 `resolved.price_limit_pct` 且与 `context/config` 同值、`/trade-rules` 无缓存可测、默认板块阈值在 `/run` 中真正锁死一字涨停日；
- `tests/test_config_defaults.py`：`min_oos_days` 默认 30（service 与 API 契约一致）且可覆盖，`0` 表示不设最低覆盖、负数/超上限被拒绝；
- `tests/test_fees.py`：印花税税率锁定 0.0005，过户费每边 0.001%、买卖各计一次，并分别断言印花税/过户费两个科目；
- `tests/unit/test_backoff.py`：429/5xx/超时退避矩阵、`Retry-After` 封顶、无 `Retry-After` 时 `0~0.5s` 抖动上界、最多 5 次、4xx 不重试；
- `tests/test_docs_evidence.py`：校验 `ARCHITECTURE.md` §9.1 每条测试锚点可解析到真实测试函数，并校验 technical/product 文档与 PM prompt 中引用的测试文件、函数（含 `::test_...` 简写）均真实存在；
- `tests/test_backtest5m_concurrent.py`：4~8 路并发 `/run` + 429 退避、真实 API 4/8 路并发，以及 `ensure` 串行锁拒绝并发补数/释放后可再次补数；
- `tests/scripts/test_seed_offline_demo.py`：无外网演示库生成、已有业务库拒绝覆盖、`/health`/筛选/主力 API 非空、`/backtest5m/options`+`/run` 离线成功，以及 4 路 `verify_concurrency.py` 跳过 `ensure`；
- `tests/test_screen_rules.py` & `tests/test_metrics_canonical.py`：硬过滤边界、250 日位置安全分、Tick 对齐、1 手门槛校验与跨模块指标口径一致；
- `tests/test_grid_api.py`：股票与 ETF（`510300`/`159915`）接口与 `secid` 路由；
- `tests/test_stability_notify.py`：BaoStock 全局 socket 超时恢复、周报 Webhook 推送，以及 `screen_has_run` 与 `/health.last_screen_run` 的交叉断言（空库/运行中/失败/成功任务/脏数据、旧摘要默认值与多资产独立渲染）；
- `tests/test_weekly_notify_empty_db.py`：真实 SQLite 上的空库/筛选后无标的/有标的三种周报文案，以及旧库缺 `screen_run` 表或 `started_at` 为空时的降级；`test_empty_initdb_source_status_not_normal`、`test_initialized_healthy_sources_show_all_normal` 与 `test_format_digest_without_sources_initialized_defaults_healthy` 锁定数据源状态「尚未同步 / 全部正常 / 旧摘要兼容」三种分支；
- `tests/test_screener_empty_state.py`：`/screener/assets` 与 `/screener/items` 的 `has_run` 空态契约；
- `tests/test_backtest5m_no_cache.py`：空缓存 `options.codes=[]`、未缓存代码回测明确失败且零补数；
- `tests/test_web_assets.py` & `tests/test_web_backtest_page.py`：前端静态资源完整性、无外链/无内联事件、页面结构与路由契约检查；
- `tests/test_packaging.py`：wheel/sdist 均含与源码逐字节一致、表清单完整的 `db/schema.sql`；隔离 `pip --target` 安装后 `initdb`（幂等）、`weekly-notify --dry-run`（全部业务表逐行无写库）与真实 `serve` 健康探测（空库 + active run 读路径）；删除 schema 后 `initdb`/`weekly-notify`/`serve` 均负向失败。
