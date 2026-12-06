# 指标来源与口径（跨界面唯一标准）

> 本文件是 finhub 的指标口径审计记录。原则：**同一指标、同一数据源、同一公式、同一单位**；
> 不同指标（例如实时价与收盘价）必须用不同字段名和 `metric_sources` 明确区分，不能混用。

## 1. 统一单位

- API / CSV 中所有 `*_pct` 字段以及下列字段均为**百分数**：`2.2` 表示 `2.2%`。
- DB `screen_metrics` 仍存**小数比例**（`0.022`），避免改变筛选阈值、池内百分位和历史数据；
  只在 API/CSV 出口通过 `metrics_canonical.fraction_to_pct` 转换。
- 百分比字段：`change_pct`、`vol_ann`、`atr_pct`、`amp20`、`ch_width`、`slope_ann`。
- 筛选 `slope_ann` = 近 250 日 `lnP` 对 `t` 的 OLS 斜率 × `A_SHARE_YEAR_DAYS`
  （`screen_config.A_SHARE_YEAR_DAYS = 242`）；年化常数不是 250，前端表头提示必须写 `× 242`。
- `ch_width` = `(P80 − P20) ÷ P50`：DB / `screen_metrics` 存小数比例（`0.154`），
  API / CSV / 前端表格为百分数（`15.4` 表示 15.4%）。表头提示的理想区间按展示单位写作
  `15%–50%`，不能与小数区间 `0.15–0.50` 混用。
- 上市满期阈值来自 `THRESHOLDS[asset]["min_listing_days"]`：A 股 730 天（2 年）、
  场内 ETF 与美股 ETF 365 天（1 年）；详情文案按阈值动态显示年数，不硬编码「2 年」。
- 非百分比：`close`（元）、`avg_amount`（元）、`turnover`（小数比例，UI 用 `ratioPct`）、
  `plan.step_pct` / `per_grid_pct` / `base_position`（小数比例，沿用旧 screener 契约）。

## 2. canonical 公式（`finhub/core/metrics_canonical.py`）

| 指标 | 公式 | 单位 |
|---|---|---|
| 年化波动率 `vol_ann_pct` | 最近 250 个交易日对数收益 `std(ddof=1) × sqrt(242) × 100` | % |
| ATR(14)% `atr_pct` | Wilder ATR(14)（TR 含跳空）/ 最新收盘价 × 100 | % |
| 涨跌幅 `change_pct` | `(close / prev_close − 1) × 100` | % |

补充：
- 年化波动率样本下限：≥30 个收盘价、≥20 个收益，否则返回 `null`，不硬凑。
- ATR 种子为前 14 个 TR 的简单平均，之后 `ATR=(ATR×13+TR)/14`。
- 网格间距仍使用历史遗留的 `sigma_annual_pct`（简单收益 × sqrt(243)），
  它只在 grid 内部用于算格距，**不用于跨页面展示**；`volatility.sigma_annual_source` 已标注。

## 3. 各页面指标来源

| 页面/接口 | 指标 | 字段 | 来源 | 窗口 |
|---|---|---|---|---|
| 网格筛选 `/screener/items` | 年化波动 | `vol_ann` | `bar_daily`（前复权） | 750 日 |
| | ATR% | `atr_pct` | `bar_daily` | 750 日递推 |
| | 涨跌幅 | `change_pct` | `bar_daily` 收盘/前收 | 750 日 |
| | 趋势斜率 | `slope_ann` | `bar_daily` 收盘，250 日 `lnP` 对 `t` 回归斜率 × 242 | 250 日 |
| | 通道宽度 | `ch_width` | `bar_daily` 收盘，`(P80 − P20) ÷ P50`；DB 小数、API 百分数 | 250 日 |
| | 上市满期 | 检查项 `detail` | `THRESHOLDS.min_listing_days`（stock 730 天 / ETF 365 天） | — |
| | 价格 | `close` | `bar_daily` 收盘 | — |
| | 评分 | `score` | 池内百分位（A股池） | 本轮筛选 |
| 网格分析 `/grid/analyze` | 年化波动 | `volatility.vol_ann_pct` | `bar_daily:qfq:250` | 250 日 |
| | ATR% | `volatility.atr_pct` | `bar_daily:qfq:250` | 250 日 |
| | 实时价/实时涨跌 | `quote.price` / `quote.change_pct` | `tencent:realtime` | 快照 |
| | 网格间距 σ | `volatility.sigma_annual_pct` | 简单收益 × sqrt(243)，仅间距 | 250 日 |
| | 适配分 | `trend.fit_score` | 固定规则启发式（非池内排名） | 当前 250 日 |
| 5 分钟回测 `/backtest5m/*` | 所有价格/权益 | 独立 SQLite 5m bars | `data/intraday.sqlite3` | 缓存区间 |
| | 年化收益/Sharpe/Sortino/Calmar/回撤/波动 | `summary.*` | 装了 quantstats 时由其计算（252 日年化），否则回退 `backtest5m/metrics.py`（243 日） | 缓存区间 |
| | 指标口径 | `summary.metrics_engine` | `quantstats` / `builtin`，用于区分数值口径 | — |
| 总览 `/overview` | 指数/市场 | 腾讯实时 | 实时 | — |
| 区间复盘 `/compare` | 全市场区间涨跌幅 `return_pct` / 结束日市值 `end_market_cap` / `end_amount` | `bar_daily`（`adjust='qfq'`）+ `instrument` + `stock_cap` | `effective_from` → `effective_to`（停牌最多向前回溯 15 交易日） | 全活跃 A 股，`round((end_close/start_close - 1) * 100, 2)`，`end_market_cap = total_shares * end_close`（无股本数据时自动回退 `end_amount` 并后台异步补全 `stock_cap`）；Treemap 矩形面积映射 `end_market_cap`，分组与「其他」加权涨跌幅按期初总市值 `start_market_cap` 加权（等价 `(Σend_mcap - Σstart_mcap) / Σstart_mcap`，消除胜者膨胀偏差）；腾讯 `688`/`689` 科创板日 K/行情成交量按 1 股（非 100 股手）解析且 `Database.init()` 含一次性幂等修复 `fix_star_tencent_lot_v1`；11 档以 `±5% / ±10% / ±20%` 为界，下界开、上界闭，故恰好 `+10% / +20%`（主板/创业板、科创板涨跌停价）归入未越界的较窄档，超过才进入下一档；空库 `has_data=false` 仍返回全零 `summary` 与 11 档 `buckets` |
| 主力追踪 `/track` | ETF 申赎/资金流 | fuyao/交易所文件 | 各自数据日 | — |
| ETF 重叠 `/overlap` | 指数权重/成员 | 指数公司文件 | 最新权重日 | — |

## 4. 不能合并的“同名/近名”指标

| A | B | 为什么不能当同一个 |
|---|---|---|
| 筛选 `score`（池内百分位） | 分析 `fit_score`（固定 70 分启发式） | 一个是相对排名，一个是绝对规则分 |
| 筛选 `close`（收盘价） | 分析 `quote.price`（实时价） | 不同时点；`metric_sources.price` 区分 |
| 筛选 `change_pct`（EOD） | 分析 `quote.change_pct`（实时） | 不同时点；字段/来源区分 |
| 筛选 `vol_ann`（log 250×√242） | 分析 `sigma_annual_pct`（simple 250×√243，仅格距） | 公式/用途不同；跨页面展示只用 `vol_ann_pct` |
| 筛选 plan（P20/P80） | 分析 main_grid（60 日高低点） | 参数建议口径不同，不是同一个指标 |
| 回测年化（quantstats 252 / builtin 243） | 展示年化波动（242） | 年化收益 vs 年化波动，用途不同；且回测 summary 已标注 `metrics_engine` |

## 5. 代码审计入口

- `finhub/core/metrics_canonical.py`：唯一公式实现。
- `finhub/core/indicators_vol.py`：grid `vol_ann_pct`、`atr_pct`、`sigma_annual_pct`。
- `finhub/core/indicators_stats.py`：screener 指标调用 canonical。
- `finhub/services/analysis.py`：分析指标从 `bar_daily` 重读，`metric_sources`。
- `finhub/services/screening.py`：筛选 detail 的 `metric_sources` / `metric_units`。
- `finhub/db/repositories.py`：`PERCENT_FIELDS`，API/CSV 出口换算。
- `finhub/backtest5m/`：完全独立，只读 5m SQLite，不引用上述模块。
- `finhub/backtest5m/service.py::_quantstats_summary`：可选 quantstats 口径
  （sharpe/sortino/calmar/max_drawdown/cagr/volatility，252 日年化）；
  导入失败时回退 `metrics.py`（243 日），`summary.metrics_engine` 标记实际口径。

## 6. 变更后验证

```powershell
python -m pytest tests/test_metrics_canonical.py tests/test_api_smoke.py tests/test_grid_api.py -q
```

运行时应确认：
- 同一标的的 `vol_ann`（screener）与 `volatility.vol_ann_pct`（grid）在相同数据日/窗口下一致；
- `atr_pct` 两页一致；
- `metric_sources` 能解释价格/涨跌幅的实时 vs 收盘差异；
- CSV 导出与页面显示单位一致。
