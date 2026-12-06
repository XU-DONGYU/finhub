# FinHub 产品手册（Product Manual）

> 适用对象：个人量化研究者、网格交易使用者。
> 本文档介绍 FinHub 网格研究工作台的全部核心功能、页面操作流程、指标判读方法、参数高原与 TPE 搜索实战指南以及常见风控注意事项。

---

## 1. 产品定位

**FinHub** 是一个专为 **A 股股票、场内 ETF 与可转债** 打造的网格交易研究与决策工作台。它解决网格交易中的四个核心痛点：
1. **选什么标的？**（`网格筛选`）—— 通过量化多因子模型从全市场筛选出震荡性强、流动性好、均值回归特征明显的标的，避免选到单边阴跌股。
2. **交易成本与门槛是否真实？**（`单网格 + 真实税费`）—— 自动区分股票印花税/沪深股票过户费与 ETF 免税规则，按真实 Tick（股票 0.01 元 / ETF 0.001 元）和 100 股（1 手）最小单位测算，避免纸上富贵。
3. **区间上下限和格距（K 值）怎么定？**（`网格分析与 5 分钟回测`）—— 提供 250 日分位箱体、中位数 ± 3×ATR 等科学区间算法，并用 5 分钟历史 K 线滚动验证参数的稳健性。
4. **主力资金在买什么？**（`主力追踪` & `ETF 重叠`）—— 辅助观察 ETF 一级市场申赎资金流、龙虎榜席位动向以及多只 ETF 持仓成分重叠度，避免分散买到同一篮子股票。

### 1.1 安装后自检

安装完成后，先在终端执行：

```bash
python -m finhub.cli initdb
```

成功时打印一行 JSON，其中 `ok` 为 `true`，`db` 是数据库文件路径。这一步没成功时，不要继续打开网页或跑每周巡检。

若报错是 `FileNotFoundError`，且路径落在 `site-packages/finhub/db/schema.sql`，这是安装包没有带上数据库结构文件，不是命令填错。安装包已随 #18 修复；若仍看到这个路径，是装到了旧包，重新安装当前版本即可。

`initdb` 只创建空数据库。这时周报 Top 0、筛选页没有标的、`/api/v1/backtest5m/options` 的 `codes` 为空，都表示还没有筛选结果，也没有 5 分钟缓存，不是「市场上没有合格标的」。5 分钟回测只读本地缓存，不会在第一次点击时自动下载。

### 1.2 空库冷启动与数据准备路径

从 `initdb` 空库到跑通 **网格筛选 / 5 分钟回测 / 主力追踪** 三个核心场景，按以下最短路径准备数据。

先说明 `sync` 的边界：它是**增量同步**，会在已有标的底表/本地缓存上补齐行情、重建筛选与追踪结果，但不会凭空生成全市场标的清单。已有旧 grid-screener / ashare 数据时，先按仓库 README 的 `migrate` 命令导入；全新空库则需要先导入标的底表，再执行同步。

1. **前置环境变量与数据源说明**：
   - **免 Token（需外网可达）**：`tencent`（日线/实时行情）与 `baostock`（5 分钟长历史，默认 `FINHUB_BAOSTOCK_ENABLED=true`，需已安装 `baostock` 依赖）无需 API Token。
   - **需外部数据源凭证**：标的池（universe）与龙虎榜等扩展接口依赖 `HITHINK_FINANCE_API_KEY`（浮摇 fuyao）或 `IFIND_REFRESH_TOKEN` / `IFIND_ACCESS_TOKEN`（同花顺 iFinD）。若处于无外网或无凭据沙箱中，同步任务无法拉取线上行情，需由运维挂载预置 `finhub.db` 与 `intraday.sqlite3`。
   - **无外网 / 无凭据沙箱的替代离线验证路径**：仓库中的 `tests/fixtures_grid/600000.json`、`tests/fixtures_grid/002541.json` 仅为单元测试样例，不是可直接挂载的 SQLite 数据库。未挂载预置数据库时，`sync` 与 `/api/v1/backtest5m/ensure` 会预期返回 `503 DATA_UNAVAILABLE`；此时可先运行仓库离线契约测试集验证并发、429 退避与空库语义（无需外网或数据源凭证）：
     ```bash
     python -m pytest tests/scripts/test_verify_concurrency.py tests/integration/test_backtest5m_locks.py tests/unit/test_backoff.py tests/test_weekly_notify_empty_db.py -q
     ```
     如需在无外网环境下端到端启动服务并跑通 **网格筛选 / 5 分钟回测 / 主力追踪** 三个场景与第 4 节的并发验证脚本，仓库自带 `scripts/seed_offline_demo.py`：它不访问网络、不调用外部数据源，直接生成一份最小确定性演示库（`finhub.db` + `intraday.sqlite3`），并按第 4 节表结构为演示标的写入 2880 根 `frequency='5'` 与 150 根 `frequency='d'` 行情。默认写入 `FINHUB_DATA_DIR`（未设置时 `data/`）：
     ```bash
     # 空目录冷启动；默认 data/finhub.db + data/intraday.sqlite3
     python scripts/seed_offline_demo.py
     # 等价显式写法（便于在 CI/沙箱中隔离目录）
     python scripts/seed_offline_demo.py --data-dir /tmp/finhub-demo/data \
       --intraday-cache /tmp/finhub-demo/data/intraday.sqlite3
     ```
     成功时 stdout 输出一行 JSON，包含 `db`、`intraday`、`demo_codes`（`sh.600000`、`sh.510300`）与 `bars_5m_per_code=2880`。演示库固定以 `2026-11-27` 为数据日，写入 600000（股票）、510300/510050（ETF）的行情与筛选/主力/重叠物化结果；5 分钟缓存每只演示标的包含 2880 根 `frequency='5'` 与 150 根 `frequency='d'`，`adjustflag='2'`。

     > 安全保护：若目标 `finhub.db` 已包含业务数据（`instrument` 或 `screen_run` 非空），脚本会以非 0 退出并拒绝覆盖。确认要重建演示库时才加 `--force`；`--force` 只删除目标 `finhub.db`，5 分钟缓存只替换演示标的的 `sh.600000`/`sh.510300` 行，不清空其它标的。不要在正在使用的生产数据目录上执行 `--force`。

2. **触发首次筛选与主力追踪同步（场景一 & 场景三）**：
   - **方式 A（推荐，Web 运维页）**：启动服务 `python -m finhub.cli serve` 后打开 `#/ops`（「数据与任务」），点击「全量同步」，或按需分别点击「网格筛选同步」「主力追踪同步」「龙虎榜同步」。
   - **方式 B（API 脚本触发）**：先获取 CSRF Token 再触发后台任务：
     ```bash
     CSRF=$(curl -s http://127.0.0.1:8200/api/v1/csrf | python3 -c "import json,sys; print(json.load(sys.stdin)['data']['token'])")
     curl -s -X POST http://127.0.0.1:8200/api/v1/ops/jobs/all -H "X-CSRF-Token: ${CSRF}"
     ```
     支持 `{name}`：`all`（全量）、`screen`（网格筛选）、`track`（主力追踪与 ETF 重叠）、`overlap`（仅 ETF 重叠）、`dragon`（龙虎榜）、`backup`（数据库备份）。
   - **方式 C（命令行 `sync`，已随 #75 修复）**：`sync` 子命令与 Web 的 `JOBS` 对齐，首次同步可直接执行（命令在仓库根目录、已安装 finhub 的虚拟环境中执行）：
     ```bash
     python -m finhub.cli sync all       # 依次同步行情、筛选、ETF 追踪与龙虎榜
     python -m finhub.cli sync screen    # 只补行情并重算全市场筛选
     python -m finhub.cli sync track     # 只同步指数权重并重建 ETF 申赎/重叠
     python -m finhub.cli sync overlap   # 只同步指数权重并重建重叠矩阵
     python -m finhub.cli sync dragon    # 只同步最近交易日龙虎榜
     ```

     成功时 stdout 输出一段 JSON；空库/上游无数据时输出 `{"ok": false, "command": "sync", "what": "track", "error": {"code": "DATA_UNAVAILABLE", "message": "..."}}` 并以非零码退出。诊断 traceback 只写 stderr，因此 stdout 始终可直接 `json.loads`；`sync all` 若部分阶段失败，会保留各阶段 `error` 摘要并返回 1。

     若要从旧 grid-screener / ashare 系统导入历史数据，请先用 `migrate` 子命令（旧库参数只属于 `migrate`）：

     ```bash
     python -m finhub.cli migrate --screener-db /path/to/grid_screener.db
     ```

     `run-job --id ... --name ...` 是 Web 后台任务的内部入口（`--id`、`--name` 必填，离线独立执行可传 `--id 0`；`--name` 必须是 `screen|track|overlap|dragon|backup|all`），普通用户不需要手动执行。
   - 完成后可通过 `GET /api/v1/health` 确认 `last_screen_run` 与 `last_track_sync` 已非 `null`。
3. **预热 5 分钟回测本地缓存（场景二）**：
   - 调用 `POST /api/v1/backtest5m/ensure` 逐个标的串行预热（详见第 4 节）。
   - **前置与目录说明**：`ensure` 会自动创建 `FINHUB_INTRADAY_CACHE`（默认 `data/intraday.sqlite3`）的父目录并建表，**无需手工预建目录**；**不需要** `HITHINK_FINANCE_API_KEY` 或 `IFIND_REFRESH_TOKEN`；需要 `baostock` 与外网可达（东财/腾讯兜底仅覆盖约 31 个交易日 / 320 根，新标的不足回测所需的 2000 根）。
   - **`ensure` 典型返回样例**：
     - 成功（`200`）：`{"ok": true, "data": {"code": "sh.600000", "bars_5m": 14400, "bars_daily": 2650, "start": "2023-12-05", "end": "2026-12-04"}}`
     - 沙箱无网络 / BaoStock 失败 / 5 分钟 bar 数不足 2000 根（`503`）：`{"ok": false, "error": {"code": "DATA_UNAVAILABLE", "message": "600000 在 2023-12-05 ~ 2026-12-04 没有可用 5 分钟数据..."}}` 或 `"600000 的 5 分钟历史只有 1488 根，不足以做回测（至少需要 2000 根）"`
     - 并发调用 `ensure` 冲突（`400`）：`{"ok": false, "error": {"code": "INVALID_ARGUMENT", "message": "已有回测数据补数任务在运行，请稍后重试"}}`

命令行成功或失败都只会向 stdout 输出一段 JSON；外部数据源未配置凭证、网络不可用或上游返回错误时，`error.code` / `error.message` 说明原因，详细 traceback 仅写 stderr，不会污染机器可读输出。

---

## 2. 顶部固定导航、主页视觉与八大功能模块

工作台采用**顶部固定单行导航栏**（高度 `56px`，无左侧边栏）：左上角以域名标识 **`reversion`** 作为返回独立主页（`#/`）按钮，主页仅展示全幅 3D 透视「均值回归地形等高线」概念主视觉（Key Visual）与左下角定位简介，点击「进入工作台」或顶部「总览」即可进入独立的总览页（`#/overview`）；导航栏中间展示全部 8 大功能模块（当前页带底部下划线指示），右侧提供服务健康状态、日/夜间主题切换与「开始分析」快捷入口；移动端点击左上角菜单按钮可展开抽屉导航：

| 页面 | 路由 | 核心用途 |
|---|---|---|
| **总览** | `#/overview` | 查看全市场行情概况、各资产筛选通过数与数据源健康状态 |
| **区间复盘** | `#/compare` | 对比任意两个交易日之间本地 A 股（`qfq`）涨跌幅，展示大盘 Treemap 热力矩形图（面积映射结束日总市值，下钻 30%、单屏上限 120 只 +「其他」折叠抽屉）、11 档分布直方图（±10%/±20% 涨跌停边界归入未越界的较窄档）与涨跌榜单 |
| **网格筛选** | `#/screener` | 按 A 股 / 场内 ETF / 可转债 / 美股 ETF 浏览综合打分榜单（支持列分组、核心指标卡片化排版）、硬过滤详情抽屉与一键跳转分析 |
| **网格分析** | `#/grid` | **核心研究工作台**：输入账户费率、区间与代码，查看筛选全维指标与 K 线网格档位叠加图（ECharts），运行 5 分钟单次回测、参数高原与 TPE 搜索，并汇总最终网格方案 |
| **主力追踪** | `#/track` | 定义四大主力（国家队/中央汇金、银行/险资/社保、机构席位、活跃游资），融合 ETF 每日申赎与龙虎榜席位趋势图（ECharts）追踪资金动向 |
| **ETF 重叠** | `#/overlap` | 以交互式重叠矩阵热力图（ECharts）为核心，对比指数 `Σmin` 权重重叠、数量/权重双向覆盖率与成分板块分布 |
| **数据与任务** | `#/ops` | 查看数据源新鲜度、手动触发同步/筛选任务及执行数据库备份 |
| **网格百科** | `#/wiki` | 独立知识页：按实盘决策顺序解释网格本质、筛选维度、网格/回测公式、组合/追踪/运维口径，并提供全站专有名词与缩写检索 |

*(注：主导航固定 8 个入口；旧链接 `#/backtest` 会自动重定向至网格分析工作台的 5 分钟回测模块。连同该兼容入口，共 9 条 Hash 路由。)*

### 2.1 网格百科（`#/wiki`）

「网格百科」不触发任何计算、不请求后端接口，适合在筛选或调参前快速查口径：

- **六章正文**：① 网格本质与前置前提；② 标的筛选维度、硬过滤与打分公式；③ 网格构建、三大区间算法、费用与诊断指标；④ 5 分钟回测规则、绩效公式与无未来函数寻优；⑤ 组合分散（`Σmin`/`C_w`/`Jaccard`）、主力追踪（`L1`/`L2`/稳健 `z`/`MAD`）与系统运维（数据源链/429 退避/`CSRF`/`SSRF`）；⑥ 全站专有名词与缩写总表。
- **三幅原生 SVG**：等比网格档位与止损、250 日分位箱体与挤压、滚动 IS/OOS + 63 日盲测时间轴。
- **检索与定位**：第六章支持关键词实时搜索和模块标签筛选；也可用 `#/wiki?section=sec-3` 定位章节、`#/wiki?term=adf` 定位词条并高亮。
- **口径提示**：页面会明确标注 `242`（展示年化波动）/`243`（网格间距与内置回测年化）/`252`（quantstats）的差异，以及 `min_fee` 对成本覆盖的影响；所有阈值与公式以源码和 `docs/technical/` 为准，不构成投资建议。

---

## 3. 核心功能一：网格筛选（`#/screener`）

### 3.1 筛选漏斗机制
系统每日收盘后自动运行全市场筛选，分为两步：
1. **硬性风控过滤（一票否决）**：
   - **A 股**：剔除 ST/退市股、上市不足 2 年、近 20 日均成交额不足 5000 万、年化波动率低于 10%（利润不够覆盖手续费）、无均值回归倾向（OU 半衰期不在 3~20 日或回归系数 $\ge 0$）、涨跌停/停牌频繁的标的。
   - **场内 ETF**：剔除货币/短融/现金类 ETF、上市不足 1 年、日均成交额不足 1 亿、年化波动率低于 6%、半衰期不在 3~30 日的标的。
   - **可转债**：要求价格在 95~125 元、转股/纯债溢价率 $\le 30\%$、发行规模 2~20 亿、评级 AA- 及以上且未临近强赎。
2. **综合多因子打分（0~100 分，A 级 $\ge 72$ 分、B 级 $\ge 55$ 分）**：
   - **均值回归（35%）**：ADF p 值越小、Hurst 指数越低（$< 0.45$ 最佳）、半衰期越理想，得分越高；
   - **波动性（25%）**：年化波动与 ATR% 落在适中区间得分高；
   - **区间稳定性（20%）**：ADX 越低（震荡而非单边）、年化斜率越平缓、穿越中位线次数越多，且**当前价格处于近 250 日箱体中下沿**得分越高（高于 P80 追高会扣分）；
   - **流动性（20%）**：成交额越大、换手率越健康得分越高。

### 3.2 详情抽屉与跳转联动
点击任意标的的详情或**「分析」**按钮：
- 抽屉内展示**每格股数、1 手资金门槛（可执行 / 不足 1 手提示）、最小变动价位、逐条硬过滤结果与 250 日 K 线通道图**；
- 点击「分析」自动跳转至 `#/grid?code=xxx&autorun=1` 并带入该标的。
- 表头 `ⓘ` 提示与表格口径一致：**通道宽度**按百分数展示（例如 `25.00%`），理想区间为 `15%–50%`；**趋势斜率**为近 250 日 `lnP` 回归斜率 × 242 的年化百分数，绝对值 `< 10%` 说明没有明显单边趋势；**上市满期**按资产阈值显示（A 股 `730 天（2 年）`，场内 / 美股 ETF `365 天（1 年）`）。

---

## 4. 核心功能二：网格分析与 5 分钟回测（`#/grid`）

新版网格分析页采用**「左输入、右全维指标、中回测寻优、底方案总结」**的四段式工作流：

### 第一步：左侧参数设置（竖向紧凑面板）
1. **① 标的代码**：输入 A 股（如 `600000`）或场内 ETF（如 `510300`、`159915`），点击**「获取标的」**。
2. **② 个人账户费用**（首次填写后自动记住并折叠，点击可随时展开修改）：
   - `单边佣金（%）`（默认 `0.025`，即万 2.5）与 `最低佣金（元）`（股票默认 `5`，**前端选填 ETF 或可转债时默认填充 `1`**；直接调用后端 API 未传时默认 `5`）；
   - `卖出印花税（%）`（不包含在佣金内：股票默认 `0.05`，**做 ETF 请手动改为 `0`**）；
   - `过户费（%）`（不包含在佣金内：股票默认 `0.001`，沪深相同；**ETF 与可转债改为 `0`**）。每边按成交额的 0.001% 收取，买入、卖出各收一次。
   - *注：本工作台固定按**单网格、每次交易 1 手**测算，无需手填总资金，系统按实际所需格数自动估算资金；A 股 / ETF 每手 100 股，可转债 `11xxxx` / `12xxxx` 每手 10 张。*
3. **③ 区间上下限与止损控制**（置于参数 K 之前）：
   - **自动区间算法**（留空上下限时生效）：
     - `近 250 日分位箱体（P15~P85 ± 0.5ATR）`（**页面默认推荐**；若直接调用后端 API 且省略 `band_mode`，接口默认仍为 `60d_hl`）：抗单日插针毛刺，贴合近 1 年核心震荡区间；
     - `60 日中位数 ± 3×ATR`：区间宽度随当前波动率自适应；
     - `近 60 日高低极值`：传统 60 日高低点内缩 2%。
   - **手动覆盖**：若你有明确心理价位，可直接填入 `网格下限` / `网格上限`。
   - **破网止损（%）**：仅指**向下**跌破网格下限一定比例后的清仓止损（`0` 表示关闭，死扛等待回归）；向上突破上限属于止盈空仓，不会触发止损。

### 第二步：右侧「标的基础信息与筛选指标」
页面初始化时即固定展示 **17 个核心指标小方块**（未查询前显示 `—`），点击「获取标的」后实时填充：
- 涵盖标的名称、现价、涨跌幅、年化波动 HV、ATR(14)%、20 日振幅、OU 半衰期、ADF p 值、Hurst 指数、ADX 趋势、通道宽度、穿越次数、年化斜率、20 日均成交额、换手率、涨跌停占比、停牌占比、1 手金额、参考区间及筛选评分。

### 第三步：参数 K 获取与 5 分钟回测工作台
三个模块均直接继承左侧账户费率、代码、区间与单网格 1 手规则。本地没有该标的的 5 分钟缓存时，回测会直接失败，并提示缓存里已有哪些代码；不会在首次运行时自动从数据源补齐。`GET /api/v1/backtest5m/options` 的 `codes` 为空时，响应里的 `message` 会说明要补本地缓存或设置 `FINHUB_INTRADAY_CACHE`。

一次只提交一个代码，没有批量回测入口。可以同时发多个「一个代码」的请求：应用本身不排队，也没有单独的并发配额；各接口的具体并发边界和 429 退避见本节后面的「缓存预热、并发与限流退避」。空的 `code` 会返回 400 与中文提示「参数校验失败：代码不能为空」，不再透出 pydantic 校验原文。

1. **① 单次回测（按当前 K 值）**：给定固定 `k`（默认 `0.7`，即格距 = `0.7 × ATR%`），输出 5 分钟逐笔撮合的收益率、Sharpe/Calmar、最大回撤、权益曲线与逐笔成交明细，并支持一键生成自包含 HTML 绩效报告。
   - **费用拆解**：结果区同时列出「按费率佣金」（`rate_commission`）、「最低佣金补足差额」（`min_fee_surcharge`）、「触发最低佣金笔数」（`min_fee_trades`）与「补足差额占总费用比例」（`min_fee_surcharge_pct`），可据此区分佣金是按比例计费还是被最低佣金顶高。
   - **最低佣金侵蚀警示**：当 `min_fee_surcharge > 0` 时显示黄色警示，写明补足差额、占总费用比例，并建议提高单格金额（增加每格手数）或减少格数（减少网格总格数），使「单格成交额 × 佣金率」不低于最低佣金；`min_fee_surcharge == 0` 时不显示警示。
2. **② 参数高原（寻找稳健 K 区间）**：
   - 在多个滚动时间窗口上测试不同 `k × 止损` 组合，寻找**“连片高原”**而非“孤立尖刺”；
   - **怎么看结果**：
     - **热力图**：展示跨窗口样本内聚合得分（`均值 - 标准差`），颜色越暖、越连片成块越稳健；避开四周很低只有单点很高的孤峰；
     - **滚动窗口样本外明细**：检验每个时期选出的参数在紧接着的新行情里是否有效；
     - **最终盲测**：用众数锁定的参数在最后预留的 63 个交易日做完全隔离验收，最接近当前实盘预期。
3. **③ 参数搜索（TPE 最优 K 寻优）**：
   - 将历史一刀切为样本内（70%）与样本外（30%），用 TPE 贝叶斯算法快速搜出样本内最优 `(k, 止损)` 并在样本外对照检验是否过拟合。
- *提示：不常调整的滑点、涨跌停阈值、滚动窗口天数、TPE 预算与随机种子默认折叠在**「高级参数」**内，需要时点击展开即可。涨跌停阈值留空时按标的板块自动推导（主板/普通 ETF 9.9%、创业板/科创板/科创 ETF/可转债 19.9%、北交所 29.9%）；填 `0` 关闭该规则，填其它数值则覆盖自动阈值。*

#### 缓存预热、并发与限流退避（高并发必读）

**一、缓存文件在哪、长什么样**

5 分钟回测只读一个 SQLite 文件，`/run`、`/plateau`、`/optimize` 都不会在首次运行时自动下载数据。路径按以下顺序解析：

1. 环境变量 `FINHUB_INTRADAY_CACHE`（推荐显式设置；仓库的生产示例为 `/srv/finhub/data/intraday.sqlite3`）；
2. 当前工作目录下 `data/intraday.sqlite3`；
3. 项目根目录下 `data/intraday.sqlite3`。

`GET /api/v1/backtest5m/options` 会在响应的 `data.cache_path` 中返回实际读取的路径，`data.cache_available` 表示文件是否可读。缓存以只读方式打开；通过 API 补数时，只有显式调用 `POST /api/v1/backtest5m/ensure` 才会把拉取到的 5 分钟/日线写入该文件（离线脚本直接写缓存不在此列）。

缓存内的 `bars` 表关键字段：

| 字段 | 示例 | 说明 |
|---|---|---|
| `code` | `sh.600000` | 归一化代码：`sh.` / `sz.` + 6 位数字；当前只支持沪深股票，不支持 `bj`。 |
| `frequency` | `5` / `d` | `5` 为 5 分钟线，`d` 为日线；回测需要两者。 |
| `adjustflag` | `2` | 复权标记；当前长历史缓存为 `2`（前复权），读取时优先 `2`。 |
| `timestamp` | `2026-11-26 09:35:00` | 5 分钟线为 `YYYY-MM-DD HH:MM:SS`；日线为 `YYYY-MM-DD`。 |
| `trading_day` | `2026-11-26` | 交易日；T+1 判定使用。 |
| `open` / `high` / `low` / `close` | `4.00` | 价格，单位元；`close<=0` 或 `high<low` 的行会被跳过。 |
| `volume` | `1000` | 成交量；BaoStock 单位为股，东财/腾讯为手（×100），引擎只用 `volume<=0` 识别停牌。 |
| `amount` | `4050` | 成交额，单位元。 |

主键为 `(code, frequency, adjustflag, timestamp)`。5 分钟 bar 数不足 2000 根的标的不会出现在 `/options` 的 `codes` 中，`/run` 也会直接报错并列出已缓存代码；日线至少要有回测窗口开始日之前的 20 根上下文。

**二、无外网离线演示缓存（免 `ensure`）**

若沙箱既没有外网也没有 `HITHINK_FINANCE_API_KEY` / `IFIND_REFRESH_TOKEN`，不要调用 `POST /backtest5m/ensure`（它会以 `503 DATA_UNAVAILABLE` 失败）；直接用仓库脚本生成演示业务库与 5 分钟缓存：

```bash
# 在仓库根目录执行；默认使用 FINHUB_DATA_DIR 或 data/
python scripts/seed_offline_demo.py --data-dir data
# 已有业务库且确认要重建演示数据时才加 --force
# python scripts/seed_offline_demo.py --data-dir data --force
```

脚本会生成 `data/finhub.db` 与 `data/intraday.sqlite3`。随后用同一组环境变量启动服务，即可在无网络下验证三个场景：

```bash
export FINHUB_DATA_DIR="$PWD/data"
export FINHUB_INTRADAY_CACHE="$PWD/data/intraday.sqlite3"
python -m finhub.cli serve

# 另开终端：
curl -s http://127.0.0.1:8200/api/v1/health
curl -s 'http://127.0.0.1:8200/api/v1/screener/items?asset=stock'
curl -s http://127.0.0.1:8200/api/v1/track/main-force
curl -s http://127.0.0.1:8200/api/v1/backtest5m/options
curl -s -X POST http://127.0.0.1:8200/api/v1/backtest5m/run \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k":0.7,"stop_loss_pct":5.0}'
```

`/api/v1/health` 的 `last_screen_run` 与 `last_track_sync` 均非空；`/screener/items?asset=stock` 返回 `600000`，`/track/main-force` 返回四个主力分类与 ETF/龙虎榜明细；`/backtest5m/options` 的 `codes` 包含 `sh.600000` 与 `sh.510300`，`/run` 可直接离线完成。此时再执行下面的 4 路并发验证会**跳过 `ensure`**，因为 `options.codes` 已非空：

```bash
python scripts/verify_concurrency.py --workers 4 --tasks 6
```

脚本 stderr 应显示「缓存标的 2 个」而不是「空缓存，已先串行 ensure」，退出码为 `0`。`tests/scripts/test_seed_offline_demo.py::test_seeded_intraday_supports_verify_concurrency` 用进程内 TestClient 锁定这一行为，不访问真实网络。

**三、串行预热脚本（一次只补一个代码）**

`ensure` 在应用进程内是互斥的：同一时刻只允许一个补数任务，重复请求会返回 400「已有回测数据补数任务在运行，请稍后重试」。因此不要并发预热，按下面的脚本串行执行。省略 `start` 时默认补最近 3 年的 5 分钟线，以及 2015 年以来的日线；显式指定 `start` 时仍要保证至少 2000 根 5 分钟 bar。

```bash
#!/usr/bin/env bash
# 在 finhub 服务器上执行；默认直连应用 127.0.0.1:8200。
# 走 nginx 时改成 FINHUB_API_BASE="https://<你的域名>/hub/api/v1"，并带上登录 Cookie。
set -u
BASE="${FINHUB_API_BASE:-http://127.0.0.1:8200/api/v1}"
CODES=(600000 601398 002026 002541 300888)
failed=0
for code in "${CODES[@]}"; do
  echo "==> ${code}"
  body="$(curl -sS --max-time 600 -X POST "${BASE}/backtest5m/ensure" \
    -H 'Content-Type: application/json' \
    -d "{\"code\":\"${code}\"}")" || { echo "请求失败"; failed=1; continue; }
  printf '%s\n' "${body}"
  if ! printf '%s' "${body}" | python3 -c \
    'import json,sys; raise SystemExit(0 if json.load(sys.stdin).get("ok") else 1)'; then
    failed=1
  fi
done
exit "${failed}"
```

成功时 `data` 返回 `code`、`bars_5m`、`bars_daily`、`start`、`end`；失败时看 `error.message`。脚本本身不并发，也不重试 400/409；遇到 429 按下一小节退避。

**四、各接口的并发边界与建议并发度**

应用本身没有全局并发队列或配额；所有 `/hub/` 请求先经过 nginx。仓库自带的 nginx 配置为 `rate=10r/s`、`burst=30`、`limit_conn 20`，超出时返回 `429`；这是按客户端 IP 统计的入口上限，不是回测引擎自己的队列。按客户端 IP 共享的入口限制如下：

| 入口限制 | 值 | 说明 |
|---|---|---|
| `limit_req` | `10r/s` | 持续速率，约每秒 10 个请求 |
| `burst` | `30` | 允许瞬时突发 30 个；超出返回 `429` |
| `limit_conn` | `20` | 同一 IP 最多 20 个并发连接 |

具体到接口：

| 接口 | 应用层行为 | 建议 |
|---|---|---|
| `POST /backtest5m/ensure` | 进程内互斥，1 个；重复请求返回 400 | 严格串行，1 路 |
| `POST /backtest5m/plateau` | 与 `/optimize` 共用重任务锁，1 个；重复请求返回 409 | 1 路，等当前任务完成 |
| `POST /backtest5m/optimize` | 同上 | 1 路 |
| `POST /backtest5m/run`、`/report`、`/grid/analyze` | 无应用层配额，CPU 密集 | 单进程 4~8 路 |
| 只读查询（`/options`、`/health` 等） | 无应用层配额 | 正常浏览，勿与回测抢满 20 个连接 |

单进程建议 **4~8 路**并发：低于 nginx 的 20 连接上限，给页面和只读请求留余量；超过 8 路时 CPU 排队会让单次回测变慢，并不会提高总吞吐。不要把并发开到 20 去压测生产。

> **单进程边界**：`ensure` / `plateau` / `optimize` 的锁是**进程内** `threading.Lock`，只在当前 uvicorn 进程内有效。仓库的 systemd 单元按单进程启动，所以上面的「1 路」成立；如果你自行改成多 worker，多个进程之间不会共享锁，而且会同时写同一个 SQLite 缓存，必须由外部脚本串行化，或只保留一个 worker 负责补数。

**五、被 nginx 返回 429 时怎么退避**

429 是入口限流，不是回测失败。建议：

- 只对 `429`、`5xx` 和网络超时重试；`400`（参数/缓存不足）、`403`、`404`、`409`（已有重任务）不要立刻重试。`409` 应等当前任务结束后再发。
- 有 `Retry-After` 响应头时等待 `min(30, Retry-After) + 0~0.5s 抖动`；nginx 默认的 429 可能没有该头，则用指数退避：第 1 次 1s、第 2 次 2s、第 3 次 4s、第 4 次 8s……单次上限 30s，并加 0~0.5s 随机抖动，最多 5 次。
- 退避期间不要新开并发；重试请求同样占用 `10r/s` 和 20 个连接配额，重试风暴会让 429 持续更久。
- 批量预热只串行；批量单次回测用 4~8 路，单路失败只重试该路。

仓库已把同一口径实现为 `finhub/utils/retry.py::post_with_backoff`，离线脚本可直接复用；下面是等价的独立示例（不依赖 finhub 包），并附 **4 路并发 `/api/v1/backtest5m/run` 验证脚本**。

> **可直接运行的仓库脚本**：同一逻辑已抽为 `scripts/verify_concurrency.py`，默认 4 路并发、6 个任务；可用 `python scripts/verify_concurrency.py --workers 4 --tasks 6` 运行。脚本在 `codes` 为空时先串行 `ensure` 至少 1 个代码（默认 `600000`）；若无外网或不足 2000 根 5 分钟 bar 导致 `ensure` 返回 HTTP `503 DATA_UNAVAILABLE`，脚本会向 stderr 打印 `FAIL: POST /backtest5m/ensure(...) 返回 HTTP 503：...` 并以**退出码 `1`** 立即终止，**不会进入并发 `/run` 阶段**（退出码约定：`0` 全部成功、`1` `options`/`ensure` 前置失败或参数错误、`2` 至少一个并发 `/run` 失败）。无外网环境下如需验证该拦截契约与 429 退避逻辑，请运行 `python -m pytest tests/scripts/test_verify_concurrency.py tests/unit/test_backoff.py -q`。

> **空库验证前置**：若 `GET /api/v1/backtest5m/options` 返回 `codes: []`，请先用上面的串行脚本对至少 1 个代码（例如 `600000`）调用 `POST /api/v1/backtest5m/ensure` 预热成功（或挂载预置 `intraday.sqlite3`），并确认 `/options` 已返回该代码后，再运行下方的并发 `/run` 脚本（可对同一已预热代码传不同 `k` 值，或对多个已预热代码并发验证）。

```python
from concurrent.futures import ThreadPoolExecutor, as_completed
import random
import time

import requests


def post_with_backoff(url, payload, attempts=5):
    for i in range(attempts):
        try:
            resp = requests.post(url, json=payload, timeout=600)
        except requests.Timeout:
            if i == attempts - 1:
                raise
            retry_after = None
        else:
            if resp.status_code != 429 and resp.status_code < 500:
                return resp
            if i == attempts - 1:
                return resp
            retry_after = resp.headers.get("Retry-After")
        base = min(30.0, float(retry_after)) if retry_after else min(30.0, 2 ** i)
        time.sleep(base + random.uniform(0, 0.5))


if __name__ == "__main__":
    base = "http://127.0.0.1:8200/api/v1"
    # 1. 先检查已有缓存标的；若为空需先串行 ensure 至少 1 个代码（如 600000）
    opts = requests.get(f"{base}/backtest5m/options", timeout=15).json()["data"]
    codes = [item["code"] for item in opts.get("codes", [])]
    if not codes:
        ensure_resp = post_with_backoff(f"{base}/backtest5m/ensure", {"code": "600000"})
        ensure_resp.raise_for_status()
        codes = [ensure_resp.json()["data"]["code"]]

    # 2. 构造 4~8 组单次回测任务并发请求（单进程建议 max_workers=4~8）
    tasks = [
        {"code": codes[i % len(codes)], "k": round(0.5 + 0.1 * i, 2), "stop_loss_pct": 5.0}
        for i in range(6)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(post_with_backoff, f"{base}/backtest5m/run", p) for p in tasks]
        for fut in as_completed(futs):
            r = fut.result()
            print(r.status_code, r.json().get("ok"))
```

### 第四步：底部「④ 网格方案总结看板」
固定预留 **9 个核心决策指标卡片**，随上方输入与下方 5 分钟回测/寻优结果自动刷新：
- **网格下限 / 网格上限**（含止损价位）
- **价格中轴**（60 日中位数 / 推荐中轴）
- **参数 K（密度） / 网格间距（%） / 网格总格数**
- **默认底仓格数**：按**精确等比档位**计算。档位按 $p_i = lower \times (1 + gap)^i$ 递推（最高档只卖不买），底仓格数 = 当前价及以上的买档数量（`level >= 最新价`），不再使用线性比例近似；每格可转债 `11xxxx` / `12xxxx` 为 **10 张/手**，A 股与 ETF 为 **100 股/手**。
- **预计所需总资金**：未运行 5 分钟回测时，按全部买档的「档位价 × 每手数量」逐档累计，并计入单边佣金（`max(金额 × 佣金率, 最低佣金)`）与过户费；因此低价 ETF 等触发最低佣金的标的会得到更贴近实盘的资金估算，不再用 `(下限 + 上限) / 2 × 格数 × 100` 的算术中值近似。已运行 5 分钟单次回测 / 参数高原 / TPE 搜索后，看板优先复用回测返回的 `buy_levels` 与 `capital_required`。
- **最低佣金侵蚀实时警示**：当 `min_fee > 0` 且「单格 1 手金额 × 佣金率 < 最低佣金」时，`#grid-summary` 顶部显示黄色警示，列明触发门槛金额与对应价格、被最低佣金顶高后的**实际单边佣金率**、含卖出印花税与双边过户费的**双边总成本率**，并建议把每格手数提高（例如从 1 手提高到 N 手）或将网格间距 `k` 调宽到使单格间距至少覆盖「双边成本率 + 0.15% 缓冲」。`min_fee = 0`、恰好达到门槛或单格金额足够大时不显示该警示。
- **预计年化收益**（跑完单次回测 / 参数高原 / TPE 搜索后自动填入对应区间年化、总收益与最大回撤）

---

## 5. 核心功能三：主力追踪（`#/track`）与 ETF 重叠（`#/overlap`）

### 5.1 主力追踪统一驾驶舱（`#/track`）
页面首先明确“主力”的四大分类定义（可点击右上角「主力定义与追踪方法」随时展开核对），并基于每日公开数据实时归因：
1. **国家队 / 中央汇金系**（中央汇金投资、汇金资管、证金等）：追踪上证50 / 沪深300 / 中证500 / 中证1000 核心宽基 ETF 的 **L1/L2 脉冲放量申赎**，以及**大盘下跌 $\ge 1\%$ 时的逆势净申购（$\ge 3$ 亿元）**；
2. **银行 / 险资 / 社保**（国有大行理财、保险资金、社保/养老金）：追踪上证50 / 沪深300 / 中证A500 核心价值宽基排除国家队脉冲日后的**常态稳健净申赎**；
3. **机构席位 / 公募**（公募基金、券商自营/资管、QFII）：追踪科创50 / 创业板等成长宽基 ETF 常态申赎，叠加**龙虎榜机构专用席位净买入**；
4. **活跃游资**（一线游资、活跃营业部）：追踪**龙虎榜游资营业部净买入**与短线标的活跃度。

**使用方式**：
- **首次使用与增量补齐**：`initdb` 空库下 `/api/v1/health` 的 `last_track_sync` 为 `null`，前往 `#/ops` 点击「主力追踪同步」（或通过 `POST /api/v1/ops/jobs/track`、`python -m finhub.cli sync track`）即可自动从上交所/深交所抓取最新及历史缺失交易日的 ETF 份额，从天天基金/腾讯补齐单位净值、核心指数日线与交易日历，并重建信号与四大主力趋势；同步完成前 `#/track` 会展示「尚未同步主力追踪数据」空态与同步入口。
- **龙虎榜席位与游资归因**：`sync dragon` 会同时抓取 `all`、`org`、`hot_money` 三个榜单，并在主力追踪驾驶舱中自动融合计算机构专用席位与活跃游资营业部净买入。
- **四卡联动筛选**：点击任意主力卡片即可将下方的**累计资金流向趋势图**（支持叠加沪深300走势对比）、**主力异动线索流**以及底部**ETF 申赎归因 / 龙虎榜席位明细**切换为该主力的专属视角；再次点击或点「查看全部主力」恢复全景对比。
- **首次使用 / 空库引导**：刚 `initdb`、还没有同步过 ETF 申赎或龙虎榜数据时，页面不会显示「主力数据加载失败 / 趋势加载失败」的错误驾驶舱，而是在四个区块统一提示「尚未同步主力追踪数据」，并说明空库不等于「没有主力资金」。点击「前往数据与任务」（`#/ops`），在「主力追踪同步」卡片点击运行（或执行后台任务 `python -m finhub.cli sync track`）；同步完成后回到 `#/track` 点击「重新加载」，即可看到四大主力卡片、趋势图与异动线索流。若接口真的因读库或上游故障失败，对应区块会显示「线索加载失败 / 明细加载失败」并提供重试，与「尚未同步」空态明确区分，不会把故障伪装成「暂无异动线索」。
- **只同步了部分数据源时**：如果只同步了 ETF 份额、还没同步龙虎榜（或反之），页面会显示「数据源未同步」提示，并把依赖缺失来源的主力卡片与明细标记为待同步，不会把缺失数据当成 `0`。请到 `#/ops` 补齐对应同步任务后刷新。

### 5.2 ETF 重叠分析（`#/overlap`）
以**图形化重叠矩阵热力图**为核心，采用主从分栏布局：
- **左侧矩阵热力图**：支持切换 `Σmin 权重`（逐股权重取小合计，最贴近真实敞口重合度）、`数量口径`与 `Jaccard` 口径，点击任意非对角线单元格即可联动右侧分析；支持切换历史权重快照日期。
- **右侧 A/B 紧凑对比面板**：集中展示 `Σmin`、交集成分、`Jaccard`、数量/权重双向覆盖率（$C_w$）进度条、集合比例堆叠条与一句话结论。
- **底部板块分布图与可折叠查股**：以堆叠条形图呈现 `沪市主板 / 深市主板 / 创业板 / 科创板 / 北交所` 的 `仅 A / 交集 / 仅 B` 结构（若接入行业数据可切换行业权重对比）；成分明细默认折叠，展开后支持代码/名称搜索与分页查看。
- **首次使用 / 空库引导**：刚 `initdb`、还没有同步过指数月末权重时，`#/overlap` 不会直接显示「矩阵加载失败 / 重叠对比加载失败」的红字错误，而是在矩阵与右侧对比面板统一提示「尚未同步指数重叠数据」，并说明空库不等于「没有重叠」。点击「前往数据与任务」（`#/ops`）执行「ETF 重叠同步」，或在命令行运行 `python -m finhub.cli sync overlap`；完成后回到 `#/overlap` 点击「重新加载」，即可看到热力图与右侧对比面板。若接口真的因读库或上游故障失败，仍会显示「矩阵加载失败」「重叠对比加载失败」并提供重试，与「尚未同步」空态明确区分。

### 5.3 低重叠 ETF 组合联合回测（`#/overlap`）
在重叠矩阵下方新增「低重叠 ETF 组合回测」面板，把「先看重叠、再做组合」串成一条链路：
- **选择 2~3 只 ETF**：列表展示追踪 ETF 的名称、代码、指数归属与日线是否就绪；优先从 `Σmin`/`Jaccard` 较低、跟踪指数不同的标的里挑 2~3 只。最多选 3 只，每只可填写资金权重；页面按输入比例自动归一化为合计 1，省略权重则等权。
- **设置资金与费率**：填写总资金、单边佣金、最低佣金与破网止损。场内 ETF 免卖出印花税、免过户费，面板固定按 `ETF 印花税 0` 口径回测，不需要手动改税率。
- **运行组合回测**：系统先取所选 ETF 的**公共交易日**，用回测窗起点之前至少 60 根日线建格，再在窗口内逐日撮合，因此没有未来函数；总资金按权重分摊到各腿，逐日汇总为组合联合净值。
- **结果怎么看**：上方卡片给出组合年化收益、Sharpe、Calmar、最大回撤、分散化回撤降幅（组合最大回撤相对加权单腿最大回撤的收窄）与平均相关性；ECharts 曲线同时画出组合联合净值与每条腿的单腿净值；下方表格列出逐腿资金、收益、最大回撤与买卖次数。若所选 ETF 的跟踪指数重叠度较高（`Σmin ≥ 60%` 或 `Jaccard ≥ 60%`），会显示中文分散度警示——「低重叠」是组合分散的前提，不是收益保证。
- **空库/未同步重叠**：如果还没有 `overlap_pair` 物化结果，面板仍可运行组合回测，只是把指数重叠诊断降级为空并提示「不会阻断回测」；若 ETF 日线不足，会提示先到 `#/ops` 同步或运行 `python -m finhub.cli sync screen`。组合回测是历史研究工具，不代表未来收益。

---

## 6. 自动化巡检与每周推送

系统支持通过命令行或服务器定时任务生成每周网格巡检摘要，并推送至 **飞书 / 企业微信 / 钉钉 / 通用 Webhook**：
- **汇总内容**：各类别 Top 5 高分网格标的、破网（跌破下轨/突破上轨）或 ADX 走强（$> 30$ 防单边）异动预警、以及数据源陈旧/报错告警。刚 `initdb`、还没有筛选运行时，Top 0 只表示库是空的，预览会写「尚未执行筛选」；只有确实跑过筛选、且没有标的通过时才写「暂无通过筛选的标的」。
- **数据源状态空态**：刚 `initdb`、`source_status` 表还没有任何状态记录时，预览写「■ 数据源状态：尚未同步（暂无状态记录）」，不会误报「全部正常」；只有至少存在一条状态记录且没有 `stale`/`error` 时才写「■ 数据源状态：全部正常」。存在陈旧或报错的数据源时，仍显示「■ 数据源异常告警（N）」并逐条列出原因。完成一次同步（如 `python -m finhub.cli sync screen`）后即可看到真实状态。
- **使用方式**：网页「数据与任务」只发送服务器环境变量 `FINHUB_NOTIFY_WEBHOOK` 里的地址，页面不能填写。地址必须是 `https`，且不能指向本机、内网或云元数据。本机命令行可以预览，也可以向通过同一套校验的地址发送：
  ```bash
  python -m finhub.cli weekly-notify --dry-run
  python -m finhub.cli weekly-notify
  python -m finhub.cli weekly-notify --webhook "https://open.feishu.cn/open-apis/bot/v2/hook/..."
  ```

---

## 7. 风险提示与使用建议

1. **网格交易并非稳赚不赔**：在持续单边下跌行情中，网格会不断买入直至满仓或触发破网止损；在持续单边上涨中，网格会提前卖光踏空。
2. **ETF 实盘成本优势**：场内 ETF 免印花税且无单只股票退市/ST 暴雷风险，长期网格通常比个股更稳健；使用 ETF 回测时记得在左侧将「卖出印花税」和「过户费」设为 `0`。
3. **不迷信单次回测高收益**：优先通过**参数高原**确认存在连续稳健的 `k` 区间，再结合**最终盲测**和当前价格所处的 **250 日分位位置**决定是否建仓。
4. **参数填错时看提示**：页面会直接显示中文校验说明（例如「参数校验失败：代码不能为空」），按提示修正后重试即可；不会展示内部错误结构。
