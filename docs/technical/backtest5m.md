# 5 分钟独立回测与参数高原（backtest5m）

`finhub/backtest5m/` 是一个**完全独立**的 5 分钟 K 线历史回测模块。它不 import
`finhub.core` / `finhub.services` / `finhub.web` / `finhub.sources`；顶层只依赖
Python 标准库、`pydantic` 与 `fastapi`，行情只读本地 SQLite 缓存，不发起任何网络请求。
可选依赖（`optuna`、`quantstats`、`pandas`、`numpy`）一律**在函数内部延迟导入**，
未安装时自动降级（网格穷举 / 内置 HTML 渲染）。

设计目标是先把「同一套网格参数在 5 分钟成交粒度下是否稳健」讲清楚：

- 单次回测：给定代码、资金、网格密度 `k`、止损，输出完整交易、权益曲线和指标；
- 参数高原：滚动窗口扫描 `k × 破网止损`，样本内选参、样本外验证，最后锁定参数并做盲测；
- 参数搜索：样本内用 optuna TPE（缺包退化网格穷举）搜索，样本外验证，并给出与穷举的对照；
- 绩效报告：默认 `engine=auto` 优先 quantstats（Sharpe/Sortino/Calmar + 回撤 + 月度热力），
  未安装/异常时回退内置自包含 HTML；
- 所有价格来自缓存，数据不足时返回明确错误，绝不生成/伪造/随机补数据。

---

## 1. 目录与文件

```text
finhub/backtest5m/
├── __init__.py      # 包说明与版本
├── data.py          # 只读 SQLite（缓存路径、代码归一化、load_bars、可用标的）
├── grid.py          # ATR14 Wilder / 60 日区间 / 固定锚定 / 等比网格（支持 window_context 复用）
├── engine.py        # 事件驱动回测（静态模式强制委托 _engine_c；滚动移网 breakout 在独立分支）+ PreparedBars 预编译
├── _engine_c.c      # 强制构建的 C99 原生回测内核（Py_BEGIN_ALLOW_THREADS 释放 GIL、零 dict 切片指标；纯 Python 已归档 python-only）
├── metrics.py       # 日权益/收益、年化、Sharpe/Sortino/Calmar、回撤、聚合（math.fsum）
├── optimizer.py     # 参数搜索：optuna TPE（延迟导入）+ 确定性网格兜底
├── report.py        # 绩效 HTML：内置自包含渲染 + 可选 quantstats
├── service.py       # run_single / run_plateau / run_optimize 编排
└── router.py        # FastAPI APIRouter
```

测试：`tests/test_backtest5m_data.py`、`test_backtest5m_engine.py`、
`test_backtest5m_metrics.py`、`test_backtest5m_service.py`、
`test_backtest5m_router.py`、`test_backtest5m_rules.py`（A 股规则黄金用例）、
`test_backtest5m_limit_pct.py`（板块涨跌停推导）、`test_config_defaults.py`（默认值）、
`test_fees.py`（过户费口径）、`test_backtest5m_optimizer.py`、`test_backtest5m_report.py`、
`test_backtest5m_equivalence.py`（PreparedBars / 旧实现逐笔等价）、
`test_backtest5m_performance.py`（热循环调用数与内存基准）、
`test_backtest5m_prepared_service.py`（窗口级预编译复用与零重复 DB IO）、
`test_backtest5m_reanchor.py`（滚动再锚定触发/无未来函数/换手成本与 T+1）、
`test_native_acceleration.py`（`_engine_c` 与黄金快照/不变量校验及强制 C99 守卫）
（离线，使用临时 SQLite）。

---

## 2. 数据来源与表结构

### 2.1 缓存路径

只读 SQLite，路径解析顺序：

1. 环境变量 `FINHUB_INTRADAY_CACHE`（优先，生产/本地联调均可用）；
2. 当前工作目录 `data/intraday.sqlite3`（存在时）；
3. 项目根目录 `data/intraday.sqlite3`。

文件以 `mode=ro` 打开，模块内没有建表、写入或补数据逻辑。

### 2.2 表结构

```sql
CREATE TABLE bars (
    code TEXT NOT NULL,          -- 形如 sh.600000 / sz.002541
    frequency TEXT NOT NULL,     -- '5' 或 'd'
    adjustflag TEXT NOT NULL,    -- 当前缓存为 '2'（前复权）
    timestamp TEXT NOT NULL,     -- 5m: 'YYYY-MM-DD HH:MM:SS'；d: 'YYYY-MM-DD'
    trading_day TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL,
    volume REAL, amount REAL,
    PRIMARY KEY (code, frequency, adjustflag, timestamp)
);
```

读取时自动选择该标的/周期在缓存中 bar 数最多的复权标记（并优先 `'2'`）。
非法的行（`close<=0`、`high<low`）会被跳过，不会插值或补造。

### 2.3 代码归一化

支持 `600000`、`sh600000`、`SH.600000`、`600000.SH`、`sz000001` 等写法，
统一为 `sh.600000` / `sz.000001`。裸代码号段与 `service._canonical_trade_rule_code`
共用同一套规则：`11xxxx` 归沪市可转债（`sh.113050`）、`12xxxx` 归深市可转债
（`sz.128001`）、`92xxxx` 归北交所（`bj.920001`）。当前 5 分钟缓存只覆盖沪深，
`bj` 代码会明确抛 `CodeFormatError`，不会悄悄落到其他市场。

### 2.4 当前缓存覆盖（重要限制）

本模块本身只读缓存、不发起网络请求。缓存由网格分析页的 `/grid/plateau` 或离线脚本补充，
provider 链为 **BaoStock → 东方财富 → 腾讯**（`finhub/sources/intraday.py`）：

| provider | 覆盖 | 说明 |
|---|---|---|
| BaoStock | 2024-08 起长历史 | 免费、无 key，5 分钟主力来源；当日数据收盘后才齐 |
| 东方财富 `klt=5` | 最近约 31 个交易日（服务端固定 1488 根，调大 `lmt` 无效） | 免费无鉴权；字段顺序为「时间,开,收,高,低,量,额,振幅」；连续请求会被限流 |
| 腾讯 `mkline` | 最近约 320 根（6–7 个交易日） | 免费兜底，用于把缓存尾部补到最新 |

> **成交量单位注意**：BaoStock 的 5 分钟 `volume` 是「股」，东财/腾讯的口径是「手」。
> 回测引擎只用 `volume <= 0` 识别停牌/无成交 bar（跳过撮合、仅记录权益），
> 不做盘口深度或流动性过滤；若用 `volume` 做流动性过滤或量价指标，
> 必须按来源换算（×100）。同一标的的缓存可能由多个 provider 分段补齐。

当前长历史缓存覆盖（2024-08 起，约 25,000 根，48 根/日）：

| 代码 | 5m bar 数 | 5m 起止 | 日线 bar 数 |
|---|---:|---|---:|
| `sh.600000` 浦发银行 | 25,392+ | 2024-08-12 ~ 2026-11-25 | 596+ |
| `sh.601398` 工商银行 | 25,392 | 2024-08-12 ~ 2026-10-21 | 596 |
| `sz.002026` 山东威达 | 25,488 | 2024-08-13 ~ 2026-10-26 | 598 |
| `sz.002541` 鸿路钢构 | 25,392+ | 2024-08-12 ~ 2026-11-25 | 596+ |
| `sz.300888` 稳健医疗 | 25,392 | 2024-08-12 ~ 2026-10-21 | 596 |
| `sh.601916` 浙商银行 | 25,392+ | 2024-09 ~ 2026-11-25 | 新增 |

日线缓存从 2024-05-08/09 开始，比 5 分钟数据早约 65 个交易日，仅够
60 日区间 + 20 日最低上下文。**如果本机还没有 `data/intraday.sqlite3`，
可把 `FINHUB_INTRADAY_CACHE` 指向已有缓存文件；否则 `/options` 返回空列表，
`/run` 会返回“缓存不存在”的错误。**

未缓存标的在运维接口 `/backtest5m/ensure` 成功拉取 BaoStock 后即会出现在本模块的 `/options` 中；
`/run` 后端接口本身只读不联网，前端工作台在用户点击回测遇到未缓存标的时会自动按需调用一次
`/backtest5m/ensure` 拉取近 3 年数据后再继续回测。

---

## 3. 网格与回测口径

### 3.1 网格（`grid.py`）

所有网格参数只用**回测窗口开始日之前**的日线计算：

- ATR14：Wilder 平滑，`TR=max(H-L, |H-PC|, |L-PC|)`，含跳空；
- 区间：最近 60 日最高/最低各留 0.15% 缓冲（`×1.02 / ×0.98`）；
- 区间过窄（<15%）时退回 60 日中轴 ±8%；
- 固定锚定：锚定价 = 窗口前最后一个日线收盘价，回测期间不重新锚定；
- 间距：`gap = max(k × ATR14%, 往返成本 + 双边滑点 + 缓冲)`，默认上限 `max_gap_pct = 8%`
  （可在高级参数调整 `0~100%`，填 `0` 表示不设上限；成本门槛更高时仍以成本门槛为准），并在返回值标记 `gap_capped`；
- 等比档位，最高档不买入；每格数量按标的 `lot_size` 取整（股票/ETF 100 股/手，
  可转债 10 张/手，见 `_instrument_trade_rules`）；
- 每格资金 = 总资金 / 可买档位数；资金不足一手时自动拉宽间距并标记
  `capital_constrained`。

### 3.2 回测（`engine.py`）

事件驱动逐 bar 撮合，日线与 5 分钟 bar 通用：

- 路径近似：开盘 → 最低/最高 → 最高/最低 → 收盘（按阳线/阴线决定中间顺序）；
- 跳空：开盘价已穿越的档位按开盘价成交，不假设能在中间价成交；
- T+0/T+1：按标的 `t_plus` 与 `trading_day` 判断；股票/ETF 为 T+1（当日买入不可卖），
  可转债为 T+0（当日买入可当日卖出）；
- 涨跌停：`price_limit_pct`（未指定/null=按标的自动，0=关闭）> 0 时，若某根 bar 高开低收完全走平
  （`high == low`）且相对**前一交易日收盘**涨跌幅达到阈值，视为一字板锁死，该 bar 不撮合，
  计入 `limit_locked_bars` / `limit_locked_days`；未指定时按标的代码自动取阈值：
  主板/普通 ETF 9.9%、创业板/科创板/科创 ETF/可转债 19.9%、北交所 29.9%；
  显式传 `0` 关闭判断，显式传其它数值可覆盖自动阈值；
- 停牌/无成交：`volume <= 0` 的 bar 只记录权益，不撮合买卖，也不会触发止损清仓；
  复牌后的 bar 恢复正常撮合；`volume` 字段缺失时按正常 bar 处理，兼容历史调用方；
- 现金约束：买入必须由可用现金支付，不足则跳过并计入 `skipped_buys`；
- 佣金：`max(金额 × fee%, min_fee)`；卖出另计印花税 `0.05%`（2023-08-28 后税率）；
- 滑点：买入 `成交价 × (1 + slippage%)`，卖出 `× (1 - slippage%)`，双边；
- 破网止损：价格跌破 `lower × (1 - stop_loss%)` 时清仓并停止新交易；
  当日买入仓位受 T+1 限制，后续交易日按开盘价继续清仓（可转债 T+0 不受此限制）；
- `auto_base_position=True` 时按当前价格自动建立底仓；单次回测、参数高原的
  样本内/样本外/盲测与参数搜索的样本内/样本外使用同一口径；
- `max_positions > 0` 时限制同时持仓格数；
- **窗口预编译（`PreparedBars` / `prepare_bars`）**：一次性解包
  `open/close/high/low/volume/trading_day/timestamp`，预计算前一交易日收盘价与
  交易日数；`run_backtest` 同时接受 `list[dict]`（内部预编译，兼容旧调用方）与
  `PreparedBars`。参数高原 / 参数搜索在每个滚动窗口只预编译样本内与样本外各一次，
  跨全部 TPE / 网格试验复用，不再按试验重复解包。预编译对象只读，调用方不得修改；
- **O(1) 持仓状态**：热循环用 `holding_shares`、`holding_cost` 标量与
  `min_sell_level` 剪枝维护权益、浮盈与高水位，只在成交时更新；每根 bar 不再
  全量遍历持仓字典或全部网格档位。`daily_equity_only=True` 时只在换日与最后一根
  bar 落盘日末净值点；
- 权益曲线每个 bar 记录一次（`daily_equity_only=False`）；不变量：
  - `cash + holdings == capital + net_profit`
  - `realized_pnl + unrealized_pnl == net_profit`
  - 已实现盈亏含买卖两边佣金与印花税；未实现盈亏为扣未平仓买入佣金后的净额。

费用、滑点、最低佣金全部显式计入，不做“零成本”假设。

### 3.3 滚动再锚定 / 动态移网（Stage B2，Issue #155）

默认 `reanchor_mode="none"`：完全保持 3.1 / 3.2 的**静态单次建网**路径，热循环
不执行日线查找、日末越界计数或额外函数调用；逐笔成交、权益曲线与旧快照
100% 等价（`test_backtest5m_equivalence.py::test_engine_matches_legacy_snapshot`）。

开启 `reanchor_mode="breakout"` 后：

- 参数：`reanchor_days`（连续脱离交易日，`1~30`，默认 `3`）、
  `reanchor_cooldown_days`（两次移网最小间隔交易日，`0~60`，默认 `5`）。
  动态移网与手动 `lower` / `upper` 互斥，API/service 直接返回中文 400；
  新区间由原 `band_mode`（`60d_hl` / `pct_250` / `median_atr`）滚动重算。
- 触发判定：只在每个交易日最后一根**有效** bar 收盘后比较 `day_close` 与当前
  `[lower, upper]`；`> upper` 记 `up`、`< lower` 记 `down`、区间内清零；
  方向反转时 `streak` 重置为 1；全天停牌（无 `volume > 0` bar）不递增。
  同方向连续 `reanchor_days` 个交易日且距上次移网已满冷却，标记
  `pending_reanchor`（记录 `trigger_day` / `direction`）。
- 执行时机：仅在**次一交易日首根可撮合 bar 的开盘前**执行，绝不在触发日盘中
  用当日收盘价重算；日线上下文严格过滤为 `trading_day <= trigger_day`，优先
  最近 250 根、至少 20 根，以 `daily_context[-1]["close"]` 为新锚点，沿用原
  `k`、`band_mode` 与全部费率/手数规则。
- 阻塞与顺延：执行 bar 停牌、一字板锁死、存在待卖持仓但开盘已封跌停，或存在
  当日买入未解锁仓位（T+1）时，保留 `pending_reanchor` 顺延到下一交易日，
  不强制成交、不违反 T+1。若已触发破网止损，止损优先，清仓后
  `trading_stopped=True`，不再移网。
- 清旧建新与成本：先按 `exec_open × (1 - slippage)` 平掉旧网格全部 `positions`
  与底仓（逐笔 `reason="reanchor_sell"`），逐笔扣除单边佣金（含 `min_fee`）、
  卖出印花税、每边过户费；再以当时全部可用现金作为新网格预算重算
  `levels` / `shares_per_grid` / `gap_pct` / `stop_price`。新网格每格不足一手
  （`shares_per_grid <= 0`）时取消本次换网并记录 `status="skipped"` 事件。
  `auto_base_position=True` 时按新价位重建底仓（`reason="reanchor_buy"`），
  同样扣除买入佣金与过户费。
- 诊断字段（静态模式为 `0 / 0.0 / 0.0 / []`）：
  `reanchor_count`、`reanchor_fees`、`reanchor_turnover`、`reanchor_events`
  （`trigger_day` / `exec_day` / `direction` / `old_lower` / `old_upper` /
  `new_lower` / `new_upper` / `new_anchor` / `new_gap_pct` / `turnover` /
  `fees` / `status` / `reason` / `base_rebuilt`）。
- 权益恒等式不变：`cash + holding_shares × price == initial_capital + net_profit`
  且 `realized_pnl + unrealized_pnl == net_profit`；新网格预算只影响仓位规模，
  不重置初始资金与收益口径。
- 性能：`PreparedBars` 仍不内嵌日线；`run_backtest` 通过 `daily_bars` +
  `grid_builder_params` 可选参数接收日线与建网参数，只有真正触发移网时才调用
  `grid.build_grid()`（通常 0~5 次），`/plateau` / `/optimize` 仍复用窗口级
  预编译 5m 序列，不产生逐 bar 拷贝。
- 测试锚点：`tests/test_backtest5m_reanchor.py::test_reanchor_triggers_after_n_days_without_lookahead`、
  `tests/test_backtest5m_reanchor.py::test_reanchor_respects_costs_t_plus_and_equity_invariant`、
  `tests/test_backtest5m_router.py::test_run_reanchor_params_validation_and_diagnostics`、
  `tests/test_web_assets.py::test_backtest_page_reanchor_controls`。

---

## 4. 无未来函数

- **单次回测**：`start` 之前的日线用于区间/ATR/锚定；`start` 及之后的日线完全不参与
  网格设计。若 `start` 前日线不足 20 根，直接报错。
- **参数高原**：
  - 每个滚动窗口的样本内网格只用**样本内开始日之前**的日线；
  - 样本外网格只用**样本外开始日之前**的日线；
  - 最终盲测网格只用**盲测开始日之前**的日线；
  - 样本内与样本外区间不重叠；样本外滚动步长 = 样本外长度；
  - 盲测段完全不参与选参，只评估一次。
- 这比旧 `services/intraday_research.py` 更严格：旧实现用样本内结束日的日线构建
  网格后同时跑样本内与样本外，会把样本内后 30% 的日线信息泄漏给样本内回测；
  本模块按窗口分别构建，因此需要日线缓存向前覆盖每个窗口开始日至少 20 个交易日
  （推荐 60+）。

---

## 5. 参数高原

默认参数（与旧研究流程一致）：

| 参数 | 默认值 | 说明 |
|---|---|---|
| `window_days` | 126 | 单窗口长度（约 6 个月） |
| `in_sample_ratio` | 0.70 | 前 70% 样本内选参，后 30% 样本外验证 |
| `final_blind_days` | 63 | 最后约 3 个月完全留作盲测 |
| `min_oos_days` | 30 | 样本外累计覆盖至少 30 个交易日（约 6 周）；可按数据量调整，`0` 表示不设最低覆盖（窗口仍须至少 1 天样本外） |
| `k_start/k_end/k_step` | 0.5 / 1.5 / 0.05 | 21 个 K 扫描点 |
| `stop_losses` | `[0, 3, 5, 8]` | 破网止损（%，0 表示不止损） |
| `primary_metric` | `total_annual_pct` | 选参主指标（与前端统一为总年化）；可选 `realized_annual_pct`、`total_return_pct`、`sharpe`、`calmar`、`max_drawdown_pct`（越小越好）等；`annual_pct` 映射为 `total_annual_pct` |
| `max_positions` | 8 | 最大同时持仓格数；0 表示不限制（`single_lot=true` 缺省时解析为 0） |
| `max_gap_pct` | 8.0 | 单格最大间距上限（%），默认 8%，可调 `0~100%`（`0` 表示不设上限）；高波动标的设宽可避免大 `k` 在上限处塌缩成相同网格 |
| `sampler` | `auto` | `auto`=自动模式（组合数 ≤1000 自动精确穷举 `grid`，>1000 自动切 `tpe`）；也支持显式指定 `grid` 或 `tpe` |
| `n_trials` | 24 | TPE 每个窗口的回测预算（仅 `sampler=tpe` 生效） |
| `seed` | 42 | TPE 随机种子（同 seed 结果可复现） |
| `startup_trials` | 8 | TPE 先随机探索的 trial 数 |

所有阶段（样本内 `grid_for` / TPE `evaluate_candidate`、样本外 `oos_grid`、
最终 `_blind_test`）都透传同一份标的交易规则：`lot_size`、`t_plus`、
`stamp_tax_rate`、`transfer_fee_pct`、`tick_size`，以及
`auto_base_from_price=config["auto_base_position"]`。因此可转债在样本内、样本外与
盲测均按 10 张/手、T+0 建格与撮合，不会出现 IS 按 100 股/T+1、OOS 按 10 张/T+0
的口径分裂；股票/ETF 仍保持 100 股/手与 T+1。

流程（`sampler=auto` 默认自动模式，组合数 ≤1000 走 `grid`，>1000 走 `tpe`）：

**`grid` 精确穷举路径**（默认 21×4=84 组合自动走此路径）：

1. 按交易日切分 5 分钟数据；滚动窗口步长 = 样本外长度（默认 38 天），样本外不重叠；
2. 每个窗口用样本内 5 分钟 bar 跑 `k × stop` 网格，并做**无损剪枝去重**（破网止损线低于窗口内最低价的止损档归并为同一等效键，且价格网格 `levels/shares_per_grid` 完全相同的相邻 `k` 复用同一次回测结果；与逐一执行 100% 比特级等价）；
3. 对每个止损档，按 K 相邻 3 点做均值平滑，按主指标方向（`max_drawdown_pct` 为最小化，其余为最大化）选样本内最优参数；
4. 用选出的 `k` 在样本外窗口独立构建网格并验证；
5. 汇总所有窗口的样本外覆盖与正收益比例；按“被选中次数最多（并列看样本外均值，尊重主指标方向）”
   锁定参数，并附带 `locked.grid_config` 供网格页摘要预览；
6. 用锁定参数在最后 `final_blind_days` 天做一次盲测。

**`tpe` 贝叶斯采样路径**（组合数 >100 或显式传 `sampler=tpe`）：

1. 同一个窗口切分；
2. 每个窗口用 optuna TPE 在 `k × stop_loss` 离散空间里按**有序整数索引**采样 `n_trials` 个候选
   （命中同窗口去重缓存不重复回测，并按主指标方向配置 `maximize` / `minimize`），取样本内最优；
3. 滚动结束后对所有窗口选中过及 Top-5 候选组合自动补跑未覆盖窗口（**全窗口去偏补测**，`summary.backfilled_evaluations` 记录补测次数），确保锁定比较基于同一套完整窗口；
4. 其余样本外验证、锁定、盲测流程不变；`summary` 额外返回 `effective_sampler`、`unique_backtests_executed`、`dedup_saved_backtests`、`cache_hit`。

同时模块维护两级按 SQLite 水位自动失效的进程内有界 LRU 缓存：
- **打包行情缓存 `_SERIES_CACHE`**（最多 4 只标的）：通过 `load_plateau_raw_bundle` 单次只读 SQLite 连接同时加载 5m 原始行与日线并打包 C99 `master_cap`，切换 `k` / 止损 / `max_gap_pct` 重跑高原时免去重复磁盘与 SQLite 建连开销；
- **结果缓存 `_RESULT_CACHE`**（最多 16 条）：以紧凑 JSON 字符串存盘（避免全量 `deepcopy` 与嵌套 `_jsonable` 复制），命中在进入重任务队列前即可毫秒级返回。

输出：

- `k_values` / `stop_losses` / `in_sample_days` / `oos_days`；
- `cells`：`{k, stop_loss, fold_count, sampled, gap_pct, gap_capped, metrics, plateau_score}`；
  `metrics` 每个指标含 `mean/stdev/worst/count`；
  `plateau_score = mean - stdev`（回撤类指标取 `-(mean+stdev)`）；TPE 模式下只含采样组合；
- `folds`：每个窗口的样本内/样本外起止、选中参数、ATR、格距、两侧指标；
  TPE 模式额外带 `search`（strategy/evaluated/grid_points/n_trials/fallback_reason）；
- `parameter_stability`：各窗口选中参数及变化次数；
- `locked`：锁定的 `k` / `stop_loss` / `plateau_score` / `metrics` / `blind`；
  `selection` 为 `fold_selection_mode`（grid）或 `tpe_fold_selection`（tpe）；
- `summary`：`fold_count`、`skipped_folds`、`oos_coverage_days/months`、
  `positive_oos_ratio`、样本外主指标均值/最差/标准差、盲测正负，
  以及 `sampler/n_trials/cells_total/cells_evaluated/trials_evaluated/speedup_vs_grid`；
- `data_snapshot`：数据源、缓存路径、bar 数、复权标记、日期、无未来函数说明。

数据不足时返回明确错误，例如：

- `5 分钟历史仅 320 根，至少需要 2000 根`；
- `样本外覆盖不足：需要 30 个交易日，实际 ...`；
- `窗口开始前的日线只有 N 根，至少需要 20 根`。

---

## 6. API

由 `finhub/api/app.py` 以 `/api/v1` 前缀挂载；本模块 router 自身只声明
`/backtest5m/...`，不依赖 `finhub.api.deps`。以下响应示例用于说明**字段结构**，
数值随代码、参数、缓存日期变化，不是收益承诺。

### 6.1 可用标的与默认值

```bash
curl http://127.0.0.1:8200/api/v1/backtest5m/options
```

```json
{
  "ok": true,
  "data": {
    "codes": [
      {"code": "sz.002026", "name": "sz.002026", "start": "2024-08-13",
       "end": "2026-10-26", "bars_5m": 25488, "bars_daily": 598}
    ],
    "defaults": {
      "capital": 100000, "fee": 0.025, "min_fee": 5.0, "k": 0.7,
      "stop_loss_pct": 5.0, "max_positions": 8, "slippage_pct": 0.05,
      "min_bars_5m": 2000, "daily_context_min": 20,
      "plateau": {
        "k_start": 0.5, "k_end": 1.5, "k_step": 0.05,
        "stop_losses": [0, 3, 5, 8], "window_days": 126,
        "in_sample_ratio": 0.7, "final_blind_days": 63, "min_oos_days": 30,
        "primary_metric": "total_annual_pct", "sampler": "auto"
      }
    },
    "cache_available": true,
    "cache_path": "/path/to/intraday.sqlite3",
    "message": null
  }
}
```

缓存缺失/不可读时仍返回 200，`codes=[]`、`cache_available=false`、`message` 保留
「缓存不存在」并给出 `FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3` 示例与可复制的
`/api/v1/backtest5m/ensure` 串行补数命令；缓存可读但无达标标的时同样返回 200 与
`codes=[]`，`message` 保留「没有 5 分钟」并附带相同示例。该接口只读探测，不创建
缓存文件、不触发下载，方便前端降级。

### 6.1.1 交易规则解析（不读行情缓存）

```bash
curl 'http://127.0.0.1:8200/api/v1/backtest5m/trade-rules?code=300750'
```

```json
{"ok":true,"data":{"code":"sz.300750","asset":"stock","board":"chinext",
 "board_detected":true,"price_limit_pct":19.9,"price_limit_source":"board_default",
 "stamp_tax_pct":0.05,"transfer_fee_pct":0.001,"tick_size":0.01,
 "lot_size":100,"t_plus":1}}
```

该接口不打开 `intraday.sqlite3`，只做代码 → 板块 → 交易规则的纯计算，因此
部署冒烟可以回归 `600000` / `300750` / `688981` / `830799` / `430047` 等
标的，即使冒烟机只缓存了 `600000`。`price_limit_pct` 缺省（不传该查询参数）
为 `price_limit_source="board_default"`，显式值（含 `0`）为 `explicit`；
未知格式返回 400，未知但合法的 `999999` 降级主板 `9.9` 且
`board_detected=false`。

### 6.2 单次回测

```bash
curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/run \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","capital":100000,"fee":0.025,"min_fee":5,
       "k":0.7,"stop_loss_pct":5,"max_positions":8,"slippage_pct":0.05,
       "start":"2025-01-02","end":"2025-06-30"}'
```

```json
{
  "ok": true,
  "data": {
    "context": {
      "code": "sh.600000", "name": "sh.600000", "source": "sqlite",
      "start": "2025-01-02", "end": "2025-06-30",
      "bars_5m": 5616, "trading_days": 117, "bars_daily": 596,
      "daily_context_bars": 157, "daily_context_start": "2024-05-08",
      "daily_context_end": "2024-12-31",
      "anchor_date": "2024-12-31", "anchor_price": 9.5,
      "atr14": 0.18, "atr_pct": 1.9,
      "range_low": 8.4, "range_high": 10.6,
      "min_bars_5m": 2000, "price_limit_pct": 9.9,
      "limit_locked_bars": 0, "limit_locked_days": 0,
      "lookahead_free": true
    },
    "config": {
      "code": "sh.600000", "capital": 100000, "fee": 0.025, "min_fee": 5,
      "k": 0.7, "stop_loss_pct": 5, "max_positions": 8, "slippage_pct": 0.05,
      "price_limit_pct": 9.9,
      "start": "2025-01-02", "end": "2025-06-30",
      "grid_lower": 8.4, "grid_upper": 10.6, "gap_pct": 1.4,
      "gap_target_pct": 1.33, "min_gap_pct": 0.25,
      "levels_count": 14, "buy_levels": 13, "shares_per_grid": 900,
      "capital_required": 99000, "capital_utilization_pct": 99.0,
      "capital_constrained": false, "round_trip_cost_pct": 0.13,
      "levels": [8.4, 8.52], "lookahead_free": true
    },
    "resolved": {
      "code": "sh.600000", "asset": "stock", "board": "main",
      "board_detected": true, "price_limit_pct": 9.9,
      "price_limit_source": "board_default", "stamp_tax_pct": 0.05,
      "transfer_fee_pct": 0.001, "tick_size": 0.01,
      "lot_size": 100, "t_plus": 1
    },
    "summary": {
      "total_return_pct": 3.2, "total_annual_pct": 7.1,
      "annual_pct": 7.1, "annual_return_pct": 7.1,
      "annualized_pct": 7.1, "cagr_pct": 7.1,
      "max_drawdown_pct": 1.8, "sharpe": 1.2, "sortino": 1.8, "calmar": 3.9,
      "win_rate_pct": 75.0, "profit_factor": 2.4,
      "trade_count": 20, "total_fees": 210.5,
      "stop_count": 0, "stop_loss_count": 0,
      "net_profit": 3200, "buy_count": 12, "sell_count": 12,
      "skipped_buys": 0, "end_holding_qty": 0, "end_cash": 103200,
      "realized_pnl": 3200, "unrealized_pnl": 0, "exposure_pct": 36.0,
      "trading_days": 117
    },
    "equity": [
      {"date": "2025-01-02 09:35:00", "timestamp": "2025-01-02 09:35:00",
       "trading_day": "2025-01-02", "equity": 100000, "price": 9.5,
       "close": 9.5, "position_value": 0}
    ],
    "trades": [
      {"timestamp": "2025-01-02 10:05:00", "trading_day": "2025-01-02",
       "date": "2025-01-02", "time": "10:05:00", "side": "buy", "reason": "grid",
       "level_index": 6, "level_price": 8.9, "price": 8.904,
       "shares": 900, "amount": 8013.6, "fee": 5, "stamp_tax": 0,
       "pnl": 0, "pnl_pct": 0},
      {"timestamp": "2025-01-03 09:35:00", "trading_day": "2025-01-03",
       "date": "2025-01-03", "time": "09:35:00", "side": "sell", "reason": "grid",
       "level_index": 6, "price": 9.02, "shares": 900, "amount": 8118,
       "fee": 5, "stamp_tax": 4.06, "pnl": 96.34, "pnl_pct": 1.2}
    ]
  }
}
```

说明：`equity` 每个 5 分钟 bar 一个点，含 `date/timestamp/trading_day/equity/price/close/position_value`；
`trades` 的 `reason` 取值 `grid` / `grid_gap` / `stop` / `stop_liquidation` / `init`；
`summary.metrics_engine` 为 `quantstats`（已安装，252 日年化）或 `builtin`（本引擎 243 日口径）。
`resolved` 与 `context.price_limit_pct` / `config.price_limit_pct` 同值，并额外给出
`board` / `board_detected` / `price_limit_source` 与交易成本口径（印花税、每边过户费、
最小变动价位、手数、T+0/T+1），供前端展示、审计与部署冒烟断言。
参数/数据错误返回 HTTP 400：`{"detail": "..."}`。

### 6.3 参数高原

```bash
# 默认：grid 穷举（热力图完整）
curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/plateau \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","capital":100000,"k_start":0.5,"k_end":1.5,
       "k_step":0.05,"stop_losses":[0,3,5,8],"window_days":126,
       "in_sample_ratio":0.7,"final_blind_days":63,"min_oos_days":30,
       "primary_metric":"total_return_pct"}'

# 快速模式：TPE 采样（21×4 网格约省 70% 回测次数，热力图稀疏）
curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/plateau \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.5,"k_end":1.5,"k_step":0.05,
       "stop_losses":[0,3,5,8],"sampler":"tpe","n_trials":24,"seed":42,
       "startup_trials":8,"window_days":126,"in_sample_ratio":0.7,
       "final_blind_days":63,"min_oos_days":30}'
```

响应 `data` 顶层：`context, config, k_values, stop_losses, in_sample_days,
oos_days, folds, cells, parameter_stability, locked, summary, data_snapshot`。

`locked` 示例：

```json
{
  "k": 1.25,
  "stop_loss": 0.0,
  "plateau_score": 3.42,
  "metrics": {"total_return_pct": {"mean": 7.1, "stdev": 3.7, "worst": 1.5, "count": 9}},
  "selection": "fold_selection_mode",
  "blind": {
    "start": "2026-07-17", "end": "2026-10-21", "days": 63,
    "k": 1.25, "stop_loss": 0.0, "gap_pct": 2.81,
    "daily_context_end": "2026-07-16",
    "metrics": {"total_return_pct": 9.05, "max_drawdown_pct": 0.98,
                "sharpe": 2.58, "trade_count": 6}
  },
  "blind_note": null
}
```

---

### 6.4 参数搜索（TPE / 网格对照）

```bash
curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/optimize \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","k_start":0.5,"k_end":1.5,"k_step":0.05,
       "stop_losses":[0,3,5,8],"in_sample_ratio":0.7,"min_oos_days":30,
       "n_trials":40,"seed":42,"sampler":"tpe","primary_metric":"total_return_pct"}'
```

响应 `data` 顶层：`context, config, space, search, best, baseline_grid, top, trials,
summary, data_snapshot`。

- `search.strategy`：`"tpe"`（optuna 可用）或 `"grid"`（缺包/显式请求时退化），
  `search.grid_points` 是完整组合数，`search.evaluated` 是真实调用回测的次数；
- `best`：样本内最优参数 + `in_sample_metrics` + `oos_metrics`（样本外验证）；
- `baseline_grid`：组合数 ≤200 时给出穷举最优，`matched_tpe_best` 表示 TPE 是否命中同一最优值；
- 样本内网格与 ATR 只用样本内开始日之前的日线，样本外独立构建网格（无未来函数）。

### 6.5 绩效报告

```bash
# 生成（默认 builtin：零依赖纯标准库自包含 HTML）
curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/report \
  -H 'Content-Type: application/json' \
  -d '{"code":"600000","engine":"builtin","title":"浦发银行 5m 回测"}'

# 若本地开启了 quantstats（FINHUB_QUANTSTATS_ENABLED=1），可显式指定 auto / quantstats
#   -d '{"code":"600000","engine":"auto"}'

# 下载 / 预览（文件名白名单校验，防路径穿越）
curl -o report.html http://127.0.0.1:8200/api/v1/backtest5m/report/<file_name>
```

`auto` 在 `FINHUB_QUANTSTATS_ENABLED` 开启且 `quantstats` 可用时输出 quantstats 报告（性能指标表含 Sharpe/Sortino/Calmar、
回撤曲线、月度收益热力图），并把 `engine` 字段回显为 `"quantstats"`；
生产环境默认关闭 `quantstats`（`FINHUB_QUANTSTATS_ENABLED=0`），未安装、禁用或生成异常时自动回退内置渲染（`engine="builtin"`，`warnings` 说明原因）。

报告默认写到 `<数据目录>/reports/backtest5m-<code>-<start>-<end>.html`。
内置渲染包含 KPI（总收益/年化/回撤/Calmar/Sharpe/Sortino/胜率/盈亏比/换手）、
权益曲线与回撤曲线（inline SVG）、月度收益热力表、最近 200 笔成交明细与口径说明；
**不引用任何 CDN/外链**，可离线打开。

### 6.6 并发边界与客户端退避

- `GET /backtest5m/options` 返回 `data.cache_path`（实际解析路径）、
  `data.cache_available`（文件是否存在且可读）与 `data.capabilities`（含 `heavy_backtest_enabled` / `quantstats_enabled`）；`codes=[]` 时 `message` 说明补缓存
  或设置 `FINHUB_INTRADAY_CACHE`。该接口只读，不会下载。
- `POST /backtest5m/ensure` 由应用层进程内协调器 `api/routers/backtest.py::_EnsureCoordinator`（含底层锁 `_ENSURE_LOCK`）协调：
  - **同标的 Singleflight 合并**：同一标的的并发补数请求共享同一次上游拉取，全部返回 200，不再因“单次回测 + 参数高原”并发触发而互相报错；
  - **跨标的有界排队**：不同标的的补数任务串行执行，支持最多 4 个排队等待（单次排队上限 45 秒）；超出队列容量或等待超时返回 **HTTP 409**（`CONFLICT`，附带 `Retry-After: 5`），message 为「已有回测数据补数任务在运行，请稍后重试」；
  - **增量尾部刷新与降级**：支持 `incremental=true` 仅补本地缓存尾部缺失区间（BaoStock 单次会话合并拉取 5m + 日线），带 15 分钟同日冷却；外部源失败且本地已有 ≥2000 根 5m K 线时自动降级返回本地缓存与 `warning`。
- `POST /backtest5m/plateau` 与 `/backtest5m/optimize` 共用进程内门控
  `backtest5m/router.py::_HeavyTaskGate`（含兼容别名 `_HEAVY_BACKTEST_LOCK`）：
  - **缓存优先**：命中进程内结果 LRU 缓存的请求在进锁前直接返回，不阻塞队列；
  - **有界排队**：同一时刻执行 1 个重计算任务，允许最多 2 个请求排队（等待上限 30 秒）；满队或超时返回 **HTTP 409** + `Retry-After: 5`，detail 为「已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成」。
  当显式设置 `FINHUB_HEAVY_BACKTEST_ENABLED=0` 关闭重计算门禁时，两接口直接返回 403 门禁响应（默认开启）。
- 以上都是 `threading.Lock`，只在**单进程**内生效；多 worker 必须由外部脚本串行化，
  或只保留一个 worker 负责补数。
- 客户端被 nginx 限流返回 429 时，使用 `finhub/utils/retry.py::post_with_backoff`：
  只重试 429/5xx/超时；有 `Retry-After` 时等待 `min(30, Retry-After) + 0~0.5s` 抖动，
  否则 1s→2s→4s→8s 指数退避、单次上限 30s、带 0~0.5s 抖动，最多 5 次；
  400/403/404/409 不重试。

---

## 7. 测试

```bash
cd finhub
python -m pytest tests/test_backtest5m_*.py -q
python -m pytest tests -q
```

离线测试覆盖：

- 代码归一化、路径缺失/表结构错误、区间过滤、`min_bars` 过滤、只读独立性
  （AST 扫描：顶层禁止 import `finhub.*` 与非标准库模块，可选依赖必须延迟导入）；
- 缓存路径优先级（`FINHUB_INTRADAY_CACHE` > cwd `data/` > 项目根 `data/`）、
  `close<=0` / `high<low` 行跳过、`volume<=0` 原样保留供引擎识别停牌；
- 进程内任务锁：`ensure` 重复请求 400、`plateau` / `optimize` 共用锁重复请求 409；
- 客户端退避 `finhub/utils/retry.py`：429/5xx/超时重试矩阵、指数序列封顶、
  `Retry-After` 优先与封顶、抖动范围、最多 5 次；
- T+1 当日不可卖、次日跳空卖出、现金约束、最低佣金/印花税、滑点双边、
  `max_positions`、破网止损 + T+1 次日清仓、权益恒等式、指标聚合；
- **A 股规则黄金用例**（`test_backtest5m_rules.py`）：T+1、万 2.5/最低 5 元佣金、
  卖出 0.05% 印花税、一字板涨跌停不撮合、双边滑点、`volume=0` 停牌不撮合且阻断止损清仓、
  `volume` 缺失兼容、跳空止损与滑点同时生效且逐笔费用只计一次；`scripts/crosscheck_rules.py`
  可独立运行同一组用例并接 CI；
- 单次回测只用窗口前日线（把未来日线改成极端值，结果必须完全不变）；
- 参数高原窗口切分、样本内/样本外不重叠、盲测段预留、cells/folds/locked/
  summary/data_snapshot 结构；
- 参数搜索：TPE 确定性（同 seed 同结果）、`sampler=grid` 穷举、无 optuna 退化、
  失败/NaN 候选不中断搜索、`evaluated` 去重；
- 参数高原 TPE 模式：稀疏 cells、`sampler/trials_evaluated/speedup_vs_grid` 字段、
  locked.selection 为 `tpe_fold_selection`、盲测仍有效；
- 引擎热循环：`PreparedBars` 与 `list[dict]` 逐字段等价、与旧实现黄金快照对比
  （`net_profit` / `max_drawdown_pct` / `trades` / `equity_curve` /
  `limit_locked_bars` / `skipped_buys`）；函数调用数相对基线下降 ≥2.5x、
  峰值内存增量 ≤20MB；
- 参数高原 / 参数搜索每个窗口只预编译样本内、样本外各一次，跨全部试验复用；
  结果组装不再重复调用 `data.adjustflag_for`（由 `_load_series` 随行情带回）；
- 绩效报告：自包含（无外链）、HTML 转义、空结果降级、文件名安全、quantstats 缺失回退；
- FastAPI 路由（options/run/plateau/optimize/report/下载）与 400/404 错误。

---

## 8. 性能（本机实测）

测试环境：Python 3.11，单线程，Windows；数据为 `intraday.sqlite3` 真实缓存。

| 场景 | 数据量 | 耗时 |
|---|---:|---:|
| 单次回测 `600000` 最近 126 日 | 6,048 根 5m | 约 0.04 s |
| 单次回测 `600000` 全部历史 | 25,392 根 5m / 529 日 | 约 0.18 s |
| 参数高原 `600000`（默认 21 K × 4 止损、9 窗口、342 天样本外、63 天盲测） | 25,392 根 5m | 约 13.1 s |
| 参数高原 `002541` | 25,392 根 5m | 约 13.1 s |

云服务器实测（2026-11-26，`600000`，26,592 根 5m / 554 日；21 K × 4 止损、10 窗口、
`min_oos_days=252`（历史实测参数；当前默认 `30`）、63 天盲测）：

| 扫描方式 | 回测次数 | 覆盖 cells | 墙钟耗时 | 锁定参数 |
|---|---:|---:|---:|---|
| `sampler=grid` 穷举 | 840 | 84/84 | 46.10 s | k=1.0 / 止损 0% |
| `sampler=tpe`（`n_trials=24`, seed=42） | 188 | 59/84 | **7.39 s** | k=0.95 / 止损 5% |

（注：上表为 2026-11-26 优化前的历史实测基线；2026-12 引入 O(1) 无穿越区间快路径 + 无损止损/网格去重 + LRU 结果缓存后，合成 3 年 34,560 根 5m / 14 窗口 / 21×4=84 组合本机实测：`grid` 从 **12.34 s 降至 3.98 s（3.10× 加速，去重节省 910 次回测，结果 100% 等价）**，缓存命中仅 **13.9 ms**，`tpe` 含全窗口去偏补测 **3.89 s**。因此当前默认改为 `sampler=auto`，组合数 ≤100 直接走完整 `grid`，>100 自动切 `tpe`。）
| 参数高原 `300888` | 25,392 根 5m | 约 14.3 s |

耗时随「窗口数 × K 数 × 止损数 × 每窗口 bar 数」增长；前端调用为同步请求，
默认参数下一次高原约 13–15 秒，建议接口层按需加超时/并发限制。

### 8.1 Issue #133 热循环基准（离线合成数据）

口径：合成 3 年 34,560 根 5m bar（720 日 × 48 根），取前 4,224 根作为单窗口，
固定 24 次试验（k 轮换 × 止损 0/3/5/8），`record_trades=False`、
`daily_equity_only=True`，与参数高原 TPE 热路径一致。测试锚点：
`tests/test_backtest5m_performance.py::test_hot_loop_call_count_and_memory_budget`。

| 指标 | 旧实现 | 新实现（`PreparedBars` 复用） | 变化 |
|---|---:|---:|---:|
| 墙钟耗时（本机中位数，24 次试验） | 0.783 s | 0.268 s | **2.92x（-65.7%）** |
| `cProfile` Python 函数调用 | 7,432,715 | 1,147,461 | **6.5x** |
| 峰值 Python 内存增量（`tracemalloc`） | — | < 0.1 MB | 远低于 20 MB 预算 |

> Issue #133 给出的 CI 基线为 9,230,377 次调用 / 2.23 s；不同机器绝对值不同，
> 因此测试用「调用数 < 基线 / 2.5」作为确定性门禁，墙钟只做宽限 sanity check，
> 避免 CI 机器抖动导致 flaky。普通 `list[dict]` 调用路径因每次重新预编译，
> 本机为 0.307 s（2.55x），仍满足 ≥2.5x；参数高原 / 参数搜索走 `PreparedBars`
> 复用路径。

### 8.2 强制 C99 原生内核与多核无锁基准（2026-12）

在不新增任何第三方运行时依赖的前提下，新增 C99 Python C-API 扩展
`finhub.backtest5m._engine_c`（`_engine_c.c`）。合入 `python-only` 分支归档旧版（`d4c767f`）后，
`main` 分支通过 `setup.py`（`optional=False`）**强制编译并仅保留 C99 引擎**，移除静态回测与全市场筛选的
纯 Python 兜底分支（`reanchor_mode="breakout"` 滚动移网分支暂保留在 `engine.py`）：

- 严格 IEEE-754 精度（MSVC `/O2 /fp:precise`、GCC/Clang `-O3 -std=c99 -ffp-contract=off`），通过基于 `fma`
  的 `round_scale_c` 复现 Python binary64 偶数舍入（与旧实现黄金快照逐笔一致）；
- 数值主循环 `Py_BEGIN_ALLOW_THREADS` 释放 GIL；`run_plateau` 使用 `pack_raw_rows_c` +
  `run_backtest_slice_metrics_c` 零 `dict` 切片仿真并由最多 8 线程 `ThreadPoolExecutor` 并发执行，
  且在检测到 `engine.run_backtest` / `metrics.compute_metrics` 等被 monkeypatch 时改走 `_engine_c.run_backtest_c` 兼容测试替身；
- TPE 全窗口热力图去偏：`run_plateau` 对所有被 TPE 至少采样到 1 次的 `(k, stop_loss)` 组合均通过并发去重内核补齐全部滚动窗口（`fold_count == len(folds)`），消除单窗口样本零标准差导致的热力图 `plateau_score` 虚高与色阶失真，保证每个已采样格子的指标与穷举完全一致。

本机 5 次迭代中位数实测（Python 3.11.4, MSVC 14.42 x64, 20 CPU 上限 8 线程）：

| 场景 | 纯 Python 参考 | C99 + 无 GIL（并发） | 计算/端到端加速 |
|---|---:|---:|---:|
| 24 试验 × 4,224 根（`daily_equity_only=True`） | 129.24 ms | 2.69 ms (1T) / **1.22 ms (8T)** | 48.1× (1T) / **106.2× (8T)** |
| 651 试验 × 4,224 根（零 dict 切片核心） | 3,505.7 ms (推算) | **17.03 ms (8T)** | **205.9× (8T)** |
| 单次长回测 34,560 根（`daily_equity_only=True` / 全量 trades） | 61.30 ms | **0.99 ms** (`daily`) / 9.49 ms (全量) | **62.2×** / 6.5× |
| `run_plateau` 720 日 / 14 窗口 / `sampler=grid`（含 SQLite 读写） | 2,595.99 ms | **119.37 ms** | **21.7× (端到端)** |

---

## 9. 限制与风险

1. **数据覆盖**：本地长历史仅若干只（见 §2.4），长历史只能靠 BaoStock；东方财富只保留
   最近约 31 个交易日（1488 根），腾讯约 320 根，两者都只够补尾部，不满足 `min_bars=2000`，
   直接回测会明确报错。
2. **日线前置要求**：每个窗口开始日之前至少 20 个交易日（完整 60 日区间建议 60+）；
   日线覆盖不足时该窗口会被跳过或整体报错。
3. **固定网格**：参数只锚定窗口起点，不随行情重新锚定；长时间单边行情会离开区间，
   交易稀疏或停止，结果对 `start` 敏感。
4. **OHLC 路径近似**：只用 5 分钟 bar 的 O/H/L/C 推断成交顺序，不是逐笔撮合；
   同一 bar 内先买后卖的顺序对 T+1 边界有影响，结果与真实成交会有差异。
5. **无盘口深度/流动性约束**：按固定股数成交，不考虑盘口深度、涨跌停封单排队
   和冲击成本；停牌只按 `volume <= 0` 跳过撮合，缺 bar 的交易日不会补造；
   涨跌停仅识别「一字板」（`high == low` 且相对前收达阈值；未指定阈值时按标的板块
   自动取 9.9% / 19.9% / 29.9%，显式 0 关闭），
   盘中触及后打开的封板/开板不建模。
6. **费用口径**：佣金率、最低佣金、印花税、滑点均为用户输入常量；过户费由
   `transfer_fee_pct` 显式控制（沪深股票默认单边 `0.001%`，ETF/可转债 `0.0%`），
   买入、卖出各计一次；显式传 `transfer_fee_pct=0` 可关闭。规费、经手费等未建模；
   跨 2023-08-28 之前的历史区间会低估印花税。
7. **参数高原的统计意义有限**：默认只有 9 个滚动窗口、342 天样本外，
   且窗口互相重叠（步长 38 天），`plateau_score` 不是收益保证；
   锁定参数只是历史样本上的众数，盲测只评估一次。
8. **东财数据源限制**：`lmt` 调大也拿不到更多 5 分钟历史（服务端固定 1488 根）；
   连续请求约 9 次后可能被限流（`RemoteDisconnected`），生产环境应串行、加间隔。
9. **成交量单位不统一**：BaoStock 为「股」，东财/腾讯为「手」，缓存可能由多源分段补齐；
   回测不读成交量，但做量价分析前必须换算。
10. **不构成投资建议**：本模块只做历史研究与参数稳健性展示，不预测未来收益，
    不产生自动交易信号。

---

## 10. 与旧实现的差异

- 旧 `services/intraday_research.py` 用样本内结束日构建网格后同时跑样本内/外；
  本模块按窗口开始日分别构建，更严格地避免未来函数（因此需要日线前置覆盖）。
- 旧回测引擎不支持双边滑点与 `max_positions`；本模块显式支持。
- 旧指标 `profit_factor` 在无亏损交易时可能为 `inf`；本模块输出 `null`，
  保证 JSON 可序列化。
- 旧年化在极短窗口可能溢出；本模块做有限值保护。
- 新增长历史兜底链：BaoStock → 东方财富（近 31 个交易日）→ 腾讯（近 320 根），
  并在缓存缺失时给出可操作的错误提示。
- 新增 `price_limit_pct` 一字板涨跌停约束与 `limit_locked_bars/days` 诊断字段。
- 新增 `optimizer.py`（optuna TPE，可退化网格）与 `/optimize` 接口；
  新增 `report.py`（自包含 HTML，可选 quantstats）与 `/report` 接口。
- 新增 A 股规则黄金用例与 `scripts/crosscheck_rules.py`，
  并把 RQAlpha 对齐步骤记录在 `docs/RQALPHA-CHECKLIST.md`。

## 验收证据（可复跑）

完整证据清单以 `docs/technical/ARCHITECTURE.md` §9.1「测试锚点（唯一事实来源）」为准；
本文不复制第二份测试名列表，避免口径变更时多份文档漂移。本轮涉及的口径：

- 板块默认涨跌停阈值，以及带前缀未知板块、无前缀裸代码、ST 显式 `5.0` / 显式 `0`；
- 板块默认阈值真正参与一字板判定（端到端），以及 ST 显式 `5%` 的引擎锁死；
- `min_oos_days` 默认 `30` 且可显式覆盖；`0` 表示不设最低覆盖（窗口仍须至少 1 天样本外）；
- 过户费为每边 `0.001%`，买入、卖出各计一次；ETF / 可转债为 `0`；
- T+1 当日买入不可当日卖出；停牌 `volume=0` 不撮合且阻断止损清仓，
  `volume` 缺省时兼容历史调用方；
- 429 / 5xx / 超时退避、`Retry-After` 封顶与 `0~0.5s` 抖动。

本轮新增的引擎级锚点（ST 一字板、逐笔过户费、T+1、停牌 `volume=0`、
`volume` 缺省兼容）均已登记在 §9.1，本文不再重复测试名。

快速复跑：

```bash
python -m pytest tests/test_backtest5m_limit_pct.py tests/test_config_defaults.py \
  tests/test_fees.py tests/unit/test_backoff.py tests/test_backtest5m_concurrent.py \
  tests/test_backtest5m_rules.py tests/test_docs_evidence.py -q
```

## 口径对齐（2026-12-04 复核）

- `PlateauRequest.min_oos_days` / `OptimizeRequest.min_oos_days` 与
  `service.DEFAULT_PLATEAU_PARAMS` / `DEFAULT_OPTIMIZE_PARAMS` 统一为 `30` 个交易日；
- 本文与 `API_SPEC.md` 的示例已把过时的 `252` / `126` 改为 `30`；
- 性能表中的 `min_oos_days=252` 是当时实测参数，不代表当前默认值；
- 过户费以 `transfer_fee_pct` 为每边费率，默认口径见 §9.6 与 `TECHNICAL-MANUAL.md`。
