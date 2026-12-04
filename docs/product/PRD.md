# finhub 产品需求文档 (PRD)

> 本文件由 **产品经理 Agent (`pm.md`)** 主责维护。

## 1. 产品愿景与目标用户
- **定位**：A 股一体化研究平台，整合 **网格标的筛选 / 单票网格参数与 5 分钟回测 / 主力追踪（ETF 申赎 + 龙虎榜）/ 指数重叠**。
- **目标用户**：个人量化研究员、网格交易实盘交易员、多标的 ETF 组合配置者。

## 2. 核心功能模块与验收标准 (AC)
1. **网格筛选 (`#/screener`)**：跨页面统一指标口径（年化波动、ATR%、涨跌幅），支持条件筛选与 CSV 导出。
2. **网格分析与 5 分钟回测 (`#/grid` & `#/backtest`)**：支持 T+1、佣金/印花税、一字板涨跌停、滑点与止损；提供 TPE 参数搜索与绩效报告。
3. **主力追踪 (`#/track`) & ETF 重叠 (`#/overlap`)**：增量同步份额/净值/权重与龙虎榜数据，生成追踪信号与成分股重叠矩阵。
4. **运维面板 (`#/ops`)**：展示外部数据源（tencent、baostock、fuyao、ifind）状态与手动/定时同步任务。

## 3. 用户反馈与高并发使用约束

### 3.1 高并发重度用户反馈 #54（2026-12-04）

- 5 分钟回测只读本地 `intraday.sqlite3`，缓存缺失时 `/run` 不自动下载；运维应通过 `POST /api/v1/backtest5m/ensure` 串行预热，单进程同一时刻只允许 1 个补数任务。
- 经 nginx 的单 IP 入口限制为 `10r/s`、`burst=30`、`limit_conn 20`，超出返回 429；应用层无全局并发配额，但 `ensure` / `plateau` / `optimize` 有进程内单任务锁，单进程建议 4~8 路并发。
- 客户端收到 429 应尊重 `Retry-After`：等待 `min(30, Retry-After) + 0~0.5s 抖动`；没有该头时按指数退避（1s→2s→4s→8s，单次上限 30s，同样加 0~0.5s 抖动），最多 5 次。只重试 429/5xx/超时，不重试 400/403/404/409；参考实现见 `finhub/utils/retry.py` 的 `post_with_backoff`。
- 手册第 4 节已补齐 `FINHUB_INTRADAY_CACHE` 路径、`bars` 字段、串行预热脚本与退避示例，并清理过时的 #40 校验原文提示（#57）。

### 3.2 高并发重度用户反馈 #70（2026-12-04）

- **冷启动可发现性**：`USER_GUIDE.md` 必须明确从 `initdb` 空库到跑通 `#/screener`、`#/grid` 5 分钟回测、`#/track` 三个场景的最短可执行路径，包括 `#/ops` / `POST /api/v1/ops/jobs/{name}`（需 `X-CSRF-Token`）与 `run-job` / `sync` 入口分工、`ensure` 无需收费数据源 Token 且自动建父目录、无外网/沙箱返回 HTTP 503 `DATA_UNAVAILABLE` 样例，以及「空缓存先串行 `ensure` 再发起 4~8 路并发 `/run`（含 429 退避）」的可复制脚本。
- **未同步空态一致性**：`#/track` 首次未同步空库状态应与 `#/screener`（`has_run: false`）对齐，返回结构化空态并引导同步（#76），而非直接抛出 503 显示「主力数据加载失败」。
- **CLI `sync` 可用性**：`python -m finhub.cli sync {screen,track,dragon,all}` 必须与 `services/sync.py` 真实签名对齐并具备回归测试（#77）。

### 3.2 高并发重度用户反馈 #70（2026-12-04）

- **冷启动路径明晰化**：`docs/product/USER_GUIDE.md` 1.2 节补齐从 `initdb` 空库到完成三大场景（`#/screener`、`#/backtest`、`#/track`）的数据同步入口（`#/ops` 页面、`POST /api/v1/ops/jobs/{name}`、`finhub.cli run-job`）及数据源凭证边界。
- **`ensure` 前置与返回样例**：明确 `POST /api/v1/backtest5m/ensure` 自动创建 `FINHUB_INTRADAY_CACHE` 父目录与表结构、无需 fuyao/iFinD Token（依赖 BaoStock 与网络），并给出 `200` / `503` / `400` 返回样例。
- **并发验证脚本**：手册第 4 节给出可直接复制运行的 4~8 路并发 `/api/v1/backtest5m/run`（含 `post_with_backoff` 与 `codes` 为空时先串行预热至少 1 个代码的衔接步骤）。
- **后续开发单**：`#/track` 空库首屏友好看板引导（#74）与 `finhub.cli sync` 过时函数调用修复（#75）。
