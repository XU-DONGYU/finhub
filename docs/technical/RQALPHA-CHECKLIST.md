# RQAlpha 对齐清单（A 股规则校验）

> 目的：把 `finhub.backtest5m.engine` 的 A 股撮合语义（T+1、费用、印花税、
> 涨跌停、滑点）与业界成熟的 RQAlpha 口径对齐，避免自研引擎在“看起来对”的
> 细节上系统性高估收益。
>
> 结论先行：**规则层已用黄金用例锁定并通过（5/5）**；**RQAlpha 费用/T+1 数值层已实测对齐
> （5/5）**；**一字板涨跌停撮合已用真实样本实证（2/2 必需场景通过，另有 3 项已登记口径差异，
> 见 §2.1 / §2.2）**。剩下的「同一策略 5 分钟口径整体对照」受限于 RQAlpha 免费数据包只有
> 日线（5 分钟需自建数据源），属于后续可选项。

## 1. 为什么不能直接跑 RQAlpha 对照 5 分钟策略

| 限制 | 说明 |
|---|---|
| 免费数据包仅日线 | 官方文档：RQAlpha 支持不同周期，但“目前只免费开放 A 股市场日线数据”，分钟回测需在 Ricequant 平台或自建数据源（[官方文档](https://rqalpha.readthedocs.io/zh_CN/latest/intro/overview.html)） |
| 分钟数据源要自己接 | 社区有 `rqalpha-futu-datasource` 与自建 `MinuteDataSource` 的实践，但需要额外行情源与 bundle 转换 |
| 本机安装 | 已实测可行：`rqalpha 6.5.0` 为 sdist，Windows 上 `pip install rqalpha` 本地构建成功；`rqalpha download-bundle --confirm` 可下载 `rqbundle_202611`（stocks/indexes 约 1.2GB+） |

因此分两层校验：

1. **规则层（已完成）**：`tests/test_backtest5m_rules.py` 用可执行黄金用例锁定
   T+1 / 最低佣金 / 卖出印花税 / 一字板涨跌停 / 双边滑点；`scripts/crosscheck_rules.py`
   可独立运行并接 CI。
2. **数值层（部分完成）**：费用/T+1 与一字板涨跌停已实测对齐（见 §2.1、§2.2）；
   剩下的「同一网格策略」整体 P&L 对照，需先把 5 分钟数据源接进 RQAlpha。

## 2. 规则矩阵

| 规则 | A 股口径 | finhub 实现位置 | 校验用例 | RQAlpha 对应 |
|---|---|---|---|---|
| T+1 | 当日买入的股票/场内 ETF 当日不可卖 | `backtest5m/engine.py`：卖出判断 `pos["buy_day"] < current_day` | `test_same_day_buy_cannot_be_sold` | `sys_accounts` 股票账户 T+1 规则 |
| 佣金 | 万 2.5 左右，单笔最低 5 元 | `engine.commission()`：`max(amount × 费率, min_fee)` | `test_commission_min_fee_and_rate` | `base.commission_multiplier` + 券商默认费率 |
| 印花税 | 仅卖出，2023-08-28 起 0.05% | `engine.STAMP_TAX = 0.0005`，仅 `do_sell` 计入 | `test_buy_has_no_stamp_tax_and_sell_has_stamp_tax` | `sys_accounts` 印花税模块 |
| 涨跌停 | 主板 10%、创业板/科创板 20%、ST 5%；一字板无法成交 | `engine.run_backtest(price_limit_pct=...)`：`high == low` 且相对前收达阈值 → 该 bar 不撮合 | `test_limit_locked_bar_is_not_matched`、`test_limit_up_locked_bar_is_not_sold` | `sys_simulation.price_limit`：涨停拒买、跌停拒卖（实测，见 §2.1；差异见 §2.2） |
| 滑点 | 买入上滑、卖出下滑 | `slippage_pct`：买 ×(1+s)，卖 ×(1−s) | `test_slippage_moves_buy_and_sell_fills` | `sys_simulation` 滑点配置 |
| 整手 | 100 股/100 份 | `grid.build_grid`：`shares_per_grid` 向下取整到 100 | `test_backtest5m_data.py` / `grid` 测试 | `LOT_SIZE` 约束 |
| 过户费 | 沪深股票每边万 0.1（0.001%，往返 0.002%）；ETF/可转债免 | `engine.run_backtest(transfer_fee_pct=...)` 按成交额每边计费；service 默认股票 `0.001`、ETF/可转债 `0` | `test_transfer_fee_is_charged_per_side_at_0_001_pct` | 当前对齐脚本未显式加过户费，差额 ≤ 0.002%/往返 |

> 已知差异（有意保留，记录在案）：
> - 过户费已在 5 分钟引擎按单边 0.001% 计费（沪深股票，往返 0.002%）；RQAlpha 日线对齐脚本尚未显式加过户费，差额约 0.002%/往返，量级低于滑点。
> - 印花税固定 0.05%，跨 2023-08-28 之前的历史区间会低估成本。
> - 涨跌停只按“一字板”识别，未覆盖“盘中触及后打开”的情形。
> - 涨跌停是“整根 bar 跳过”，而 RQAlpha/真实市场只拦“涨停买、跌停卖”；方向性差异
>   与固定 10% 阈值的精度差异见 §2.2（2026-11-26 实测发现）。

## 2.1 实测对齐结果（2026-11-26，RQAlpha 6.5.0 + rqbundle_202611）

`python scripts/crosscheck_rqalpha_daily.py`（600000，2024-06-03 起，单笔 10,000 股，
RQAlpha 佣金默认 0.08% × 倍数 0.3125 = 万 2.5）：

| 检查项 | RQAlpha | 本引擎 | 结果 |
|---|---|---|---|
| T+1 当日卖出 | 被拒绝（总成交 2 笔） | 当日不可卖 | PASS |
| 买入佣金（82,800 元） | 20.70 | 20.70 | PASS |
| 卖出佣金（83,200 元） | 20.80 | 20.80 | PASS |
| 卖出印花税 | 41.60 | 41.60（0.05%） | PASS |
| 期末权益 | 1,000,316.90 | 1,000,316.90（价差 − 费用） | PASS |
| 一字涨停日买入（600030.XSHG 2024-10-08） | `REJECTED`，成交 0 笔，持仓 0 | 该 bar 不撮合 | PASS |
| 一字跌停日卖出（000882.XSHE 2025-02-05） | `REJECTED`，成交 0 笔，仍持仓 10,000 股 | 该 bar 不撮合 | PASS |

结论：费用模型（佣金费率/最低 5 元/印花税）与 T+1 语义和 RQAlpha 一致；
涨跌停两个必需场景也同向（RQAlpha 拒单，本引擎不撮合）。

涨跌停样本与复跑方式（`python scripts/crosscheck_rqalpha_daily.py --limit-check`）：

> 执行环境（2026-11-26）：实测在 Windows 本机 Python 3.11.4 + rqalpha 6.5.0 +
> `rqbundle_202611` 上完成。服务器 `/srv/finhub/.venv` 实际为 Python 3.14.4 且**未安装
> rqalpha**，`/srv/finhub/.venv/bin/python scripts/crosscheck_rqalpha_daily.py --limit-check`
> 按设计输出 `[SKIP]` 并以 0 退出（服务器上另建的隔离 venv 已能 `import rqalpha 6.5.0`，
> 但 1.05GB 数据包未在本次时间盒内下完；装好 bundle 后同一命令即可在服务器复跑）。

- 样本先在服务器 `/srv/finhub/data/finhub.db` 的 `bar_daily`（`adjust='qfq'`）里筛：
  `high == low`、成交量 > 0、`close / 前一交易日 close - 1 >= +10%`（涨停）或
  `<= -10%`（跌停）、主板 10% 标的（600/601/603/605/000/001/002）、2023–2025 年、非 ST；
  再用 RQAlpha bundle（`rqbundle_202611`）同名日线复核为交易所涨跌停价：
  - 涨停 **600030.XSHG（中信证券）2024-10-08**：前收 27.20 → 29.92（+10.00%），
    `high == low == 29.92`，成交量 147,521,340 股；
  - 跌停 **000882.XSHE（华联股份）2025-02-05**：前收 3.38 → 3.04（-10.06%），
    `high == low == 3.04`，成交量 101,539,400 股（建仓日 2025-01-15）。
- RQAlpha 行为：日线市价单的成交价（默认 `CURRENT_BAR_CLOSE`）触及 `limit_up`（买）/
  `limit_down`（卖）时直接置为 `REJECTED`，日志例如
  `订单被拒单：[600030.XSHG] 已触及涨跌停价：limit_up。` / `...limit_down。`。
  关闭 `sys_simulation.price_limit` 后同一笔委托分别以 29.92 / 3.04 成交，
  证明拦截来自涨跌停规则，而不是停牌或无成交量。
- 与本引擎一致性：两个场景均为「该 bar 不撮合」，方向一致（PASS 2/2）。
  但本引擎是“整根 bar 跳过”、且用固定 10% 阈值，与 RQAlpha 存在两类已登记差异，
  见 §2.2；`--limit-check` 会同时输出这三个差异样本的实测结果。

## 2.2 已登记口径差异（2026-11-26 实测发现，未改引擎）

1. **方向性**：RQAlpha 的涨跌停检查是分方向的——只拒“涨停买 / 跌停卖”，
   允许“涨停卖 / 跌停买”；本引擎在 `high == low` 且幅度达阈值时整根 bar 跳过，
   双向都不撮合。实测反向样本：
   - 600030.XSHG 2024-10-08（一字涨停）卖出：RQAlpha 成交 @29.92；
   - 000882.XSHE 2025-02-05（一字跌停）买入：RQAlpha 成交 @3.04。
   影响：本引擎在封板日双向零成交，比 RQAlpha 更保守；对网格策略意味着漏掉
   “涨停止盈”和“跌停补仓”两类成交，P&L 偏差方向取决于后续走势，不能一概说偏保守。
   由于真实 A 股一字板也允许卖涨停/买跌停（对手盘分别是被封住的买盘/卖盘），
   本引擎的简化是已知的保守近似。

2. **阈值精度**：RQAlpha 用交易所涨跌停价（`round(前收 × 1.1, 2)` 等），
   因此真实一字板的日涨跌幅可能是 -9.91%、-10.06% 等（两位小数四舍五入）；
   本引擎按固定 `price_limit_pct`（默认 10%）判断 `abs(close/prev_close - 1)`，
   会漏掉“幅度略小于 10%”的一字板。实测边界样本：
   - 601212.XSHG 2025-09-11：前收 4.24 → 3.82（-9.91%），`high == low`，
     RQAlpha 按 `limit_down = 3.82` 拒单（`REJECTED`）；
     本引擎按 10% 阈值判定 `9.91% < 10%` → 不拦，该 bar 可撮合卖出。
   影响：本引擎可能在一字跌停日卖出、一字涨停日买入，属于乐观偏差。
   缓解：`price_limit_pct` 未指定时按标的板块自动取阈值（主板/普通 ETF **9.9**，
   覆盖交易所涨跌停价四舍五入边界；创业板/科创板/科创 ETF/可转债 **19.9**；
   北交所 **29.9**），601212 的 -9.91% 一字板现会被识别；显式传值可覆盖自动阈值。
   也可改为直接比较交易所涨跌停价。本次不改引擎，按“已知差异”登记。

3. **粒度**：RQAlpha 免费 bundle 只有日线，`price_limit` 判断落在日线成交价上；
   本引擎是 5 分钟逐 bar 判断。日线“收盘触及涨跌停”与 5 分钟“该 5 分钟 bar 一字锁死”
   并不等价（例如盘中触及后打开的日子），这一层差异要等 5 分钟数据源接入 RQAlpha
   后才能量化。

## 3. 数值层对齐步骤（已完成费用/T+1、涨跌停部分）

```bash
# 1) 安装框架（Windows 需 MSVC Build Tools；纯规则校验可跳过）
python -m pip install rqalpha
python scripts/crosscheck_rules.py --rqalpha

# 2) 下载官方免费日线数据包（股票 / 指数 / 场内基金 / 期货，月初更新）
rqalpha download-bundle

# 3) 费用 / T+1 数值对齐（SKIP 时退出码 0；失败退出 1）
python scripts/crosscheck_rqalpha_daily.py

# 4) 一字板涨跌停撮合实证 + 口径差异输出（真实样本，样本画像写死在脚本注释）
python scripts/crosscheck_rqalpha_daily.py --limit-check
```

日线版网格策略（示意，RQAlpha 策略 API）：

```python
# rqalpha_grid_daily.py —— 与 backtest5m 的日线聚合口径对齐
from rqalpha.api import order_target_percent, history_bars

LEVELS = [0.90, 0.95, 1.00, 1.05, 1.10]   # 相对锚定价的网格档位

def init(context):
    context.code = "600000.XSHG"
    context.anchor = None
    context.holding = 0

def handle_bar(context, bar_dict):
    price = bar_dict[context.code].close
    if context.anchor is None:
        context.anchor = price
        return
    ratio = price / context.anchor
    target = sum(1 for level in LEVELS if ratio <= level) / len(LEVELS)
    if target != context.holding:
        order_target_percent(context.code, target * 0.8)
        context.holding = target
```

对照检查项（误差容忍建议：金额 ≤ 0.01 元、收益率 ≤ 1e-6）：

1. 每笔成交的 `trading_day` 集合是否一致（验证 T+1 与跳空撮合）；
2. 单笔佣金是否等于 `max(amount × 0.025%, 5)`；
3. 卖出印花税是否等于 `amount × 0.05%`（RQAlpha 6.5 默认 0.0005，`pit_tax` 可切历史税率）；
4. 期末权益、最大回撤、换手率；
5. 差异 ≥ 0.1% 时必须定位到具体规则，并在本文档登记。

## 4. 当前状态

- [x] 规则黄金用例 5/5 通过：`python scripts/crosscheck_rules.py`
- [x] 规则用例接入 pytest：`tests/test_backtest5m_rules.py`
- [x] RQAlpha 6.5.0 安装（Windows sdist 本地构建成功）
- [x] `rqalpha download-bundle --confirm` 下载 `rqbundle_202611`
- [x] 费用 / T+1 数值对齐 5/5：`python scripts/crosscheck_rqalpha_daily.py`
- [x] 涨跌停一字板实测对齐 2/2：`python scripts/crosscheck_rqalpha_daily.py --limit-check`
      （一字涨停日买入、一字跌停日卖出均 `REJECTED`；方向性/阈值/粒度 3 项差异见 §2.2）
- [ ] 网格策略移植到 RQAlpha 日线 API，做整体 P&L / 回撤对照（可选项；
      5 分钟口径仍需自建 `MinuteDataSource`）
