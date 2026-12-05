# finhub 产品需求文档 (PRD)

> 本文件由 **产品经理 Agent (`pm.md`)** 主责维护。

## 1. 产品愿景与目标用户
- **定位**：A 股一体化研究平台，整合 **网格标的筛选 / 单票网格参数与 5 分钟回测 / 主力追踪（ETF 申赎 + 龙虎榜）/ 指数重叠**。
- **目标用户**：个人量化研究员、网格交易实盘交易员、多标的 ETF 组合配置者。

## 2. 核心功能模块与验收标准 (AC)
1. **网格筛选 (`#/screener`)**：跨页面统一指标口径（年化波动、ATR%、涨跌幅），支持条件筛选与 CSV 导出。
2. **网格分析与 5 分钟回测 (`#/grid`；旧 `#/backtest` 自动重定向)**：支持按标的 T+1/T+0、佣金/印花税、一字板涨跌停、滑点与止损；提供 TPE 参数搜索与绩效报告。
   - 费用口径：佣金 = `max(成交额 × 费率, 最低佣金)`；印花税仅卖出 `0.05%`；过户费沪深股票**每边** `0.001%`，买入、卖出各计一次；ETF / 可转债过户费为 `0`，印花税为 `0`。
   - 交易规则与代码号段（单次回测、参数高原、TPE 寻优共用）：`11xxxx` 为沪市可转债、`12xxxx` 为深市可转债，均 **T+0**、`lot_size=10` 张/手、免印花税与过户费；`60/00/30/68xxxx` 为沪深股票，**T+1**、`lot_size=100` 股/手；`92xxxx` 为北交所股票（涨跌停 29.9%），5 分钟缓存暂只覆盖沪深，归一化时显式拒绝而不是误判为沪市。T+0 允许同一交易日买入后卖出，T+1 当日买入不可卖；一字涨停 bar 买入拒绝、一字跌停 bar 卖出拒绝。
3. **主力追踪 (`#/track`) & ETF 重叠 (`#/overlap`)**：增量同步份额/净值/权重与龙虎榜数据，生成追踪信号与成分股重叠矩阵。
4. **运维面板 (`#/ops`)**：展示外部数据源（tencent、baostock、fuyao、ifind）状态与手动/定时同步任务。

## 3. 用户反馈与高并发使用约束

### 3.1 高并发重度用户反馈 #54（2026-12-04）

- 5 分钟回测只读本地 `intraday.sqlite3`，缓存缺失时 `/run` 不自动下载；运维应通过 `POST /api/v1/backtest5m/ensure` 串行预热，单进程同一时刻只允许 1 个补数任务。
- 经 nginx 的单 IP 入口限制为 `10r/s`、`burst=30`、`limit_conn 20`，超出返回 429；应用层无全局并发配额，但 `ensure` / `plateau` / `optimize` 有进程内单任务锁，单进程建议 4~8 路并发。
- 客户端收到 429 应尊重 `Retry-After`：等待 `min(30, Retry-After) + 0~0.5s 抖动`；没有该头时按指数退避（1s→2s→4s→8s，单次上限 30s，同样加 0~0.5s 抖动），最多 5 次。只重试 429/5xx/超时，不重试 400/403/404/409；参考实现见 `finhub/utils/retry.py` 的 `post_with_backoff`。
- 手册第 4 节已补齐 `FINHUB_INTRADAY_CACHE` 路径、缓存 `bars` 表字段、串行预热脚本与退避示例，并清理过时的 #40 校验原文提示（#57）。

### 3.2 高并发重度用户反馈 #70（2026-12-04）

- **冷启动路径明晰化**：`docs/product/USER_GUIDE.md` 1.2 节补齐从 `initdb` 空库到跑通三大场景（`#/screener`、`#/grid` 的 5 分钟回测、`#/track`）的最短可执行路径：数据源凭证边界、`#/ops` / `POST /api/v1/ops/jobs/{name}`（需 `X-CSRF-Token`）/ `finhub.cli run-job` 三种同步入口分工，以及 `run-job` 与 `sync` 子命令的分工。5 分钟回测统一落在 `#/grid`，旧 `#/backtest` 仅作兼容重定向。
- **`ensure` 前置与返回样例**：明确 `POST /api/v1/backtest5m/ensure` 自动创建 `FINHUB_INTRADAY_CACHE` 父目录与表结构、无需 fuyao/iFinD Token（依赖 BaoStock 与网络），并给出 `200` / `503` / `400` 返回样例；响应字段固定为 `bars_5m` / `bars_daily`，不使用单数 `bars`。
- **并发验证脚本**：手册第 4 节给出可直接复制运行的 4~8 路并发 `/api/v1/backtest5m/run`（含 `post_with_backoff` 与 `codes` 为空时先串行预热至少 1 个代码的衔接步骤）；同一逻辑抽为 `scripts/verify_concurrency.py` 并有离线单测，确保空缓存/`ensure` 503 时不进入并发阶段。
- **空态与 CLI**：`#/track` 空库已由 #74 实现为 `has_sync: false` 结构化空态（与 `#/screener` 的 `has_run` 同口径），页面引导 `#/ops` 完成首次同步；`finhub.cli sync` 已由 #75 与 `services/sync.py` 真实签名对齐并补齐 `tests/test_cli_sync.py` 回归测试。

### 3.3 高并发重度用户反馈 #98（2026-12-04）

- **离线沙箱验证与 `verify_concurrency.py` 预期行为**：`USER_GUIDE.md` 1.2 节与第 4 节补充无外网/无凭证沙箱的替代验证手段（`tests/scripts/test_verify_concurrency.py`、`tests/integration/test_backtest5m_locks.py`、`tests/unit/test_backoff.py`），并明确 `scripts/verify_concurrency.py` 在 `codes` 为空且 `ensure` 返回 HTTP `503` 时以退出码 `1` 终止、不进入并发 `/run` 阶段的预期行为。离线一键演示数据生成脚本拆分为开发子单 #108。
- **周报空库数据源状态**：`weekly-notify` 在 `initdb` 空库且 `source_status` 表尚无任何记录时，不得输出「数据源状态：全部正常」，应区分「尚未同步（暂无状态记录）」与「全部正常」（拆分开发子单 #107）。
