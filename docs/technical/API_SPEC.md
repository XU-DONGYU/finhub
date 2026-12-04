# finhub API（v1）

基础路径：`/hub/api/v1`（开发直连 `http://127.0.0.1:8200/api/v1`）。
所有成功响应：

```json
{"ok": true, "data": {}, "meta": {"schema_version": 1, "generated_at": "...", "as_of": null, "source": null}}
```

错误响应：

```json
{"ok": false, "error": {"code": "NOT_FOUND", "message": "..."}}
```

错误码：`INVALID_ARGUMENT`(400) / `FORBIDDEN`(403) / `NOT_FOUND`(404) / `CONFLICT`(409) /
`SOURCE_RATE_LIMITED`(429) / `SOURCE_ERROR`(502) / `DATA_UNAVAILABLE`(503) / `INTERNAL`(500)。

参数校验失败（FastAPI/Pydantic `RequestValidationError`）统一由 `api/app.py` 转换为
HTTP 400 + `INVALID_ARGUMENT`：

```json
{"ok": false, "error": {"code": "INVALID_ARGUMENT", "message": "参数校验失败：代码不能为空"}}
```

- `message` 用中文指出第一个不合法字段与可读原因，例如「代码不能为空」「页码必须大于等于 1」；
  多个字段同时不合法时在末尾追加「（共 N 项参数不合法）」。
- 校验层响应的 `error` 只有 `code` + `message` 两个键；不包含 Pydantic `errors()` 的原始结构
  （`type`/`loc`/`input`/`ctx`），也不返回 `detail` 字段。
- 具体到 `/backtest5m/run`，`{"code":""}` 与缺少 `code` 都返回
  `{"ok":false,"error":{"code":"INVALID_ARGUMENT","message":"参数校验失败：代码不能为空"}}`
  （#40 已由 PR #44 修复），不再出现 `string_too_short`/`loc`/`input` 原文。
- 查询参数、路径参数、请求体与非法 JSON 都走同一处理器。路径参数示例：`GET
  /ops/jobs/{job_id}/log` 的 `job_id` 非整数时返回「参数校验失败：任务编号必须是整数」。
- 字段中文名集中在 `api/app.py` 的 `_FIELD_LABELS`。`fee`（`/backtest5m/*`，百分比）标为
  「回测手续费率」，`fee_pct`（`/grid/*`，百分比）标为「网格佣金费率」，避免两套接口共用
  「手续费率」而无法定位；两者语义都是费率，不合并字段。
- 业务层的 `INVALID_ARGUMENT`（如 `asset` 白名单）仍由 `FinHubError` 处理器返回
  `message` 和可选 `detail`；这是与校验层不同的出口。

## 通用

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 存活、DB、最近任务 |
| GET | `/csrf` | 签发写操作 CSRF token（页面也会注入 meta） |
| GET | `/overview` | 首页聚合 |
| GET | `/market/quote?code=&asset=` | 实时快照（腾讯优先，fuyao/iFinD 降级） |
| GET | `/market/bars?code=&days=&asset=` | 日 K（本地 DB） |
| GET | `/ops/notify/preview` | 周报预览；`digest.screen_has_run` 与 `/health.last_screen_run` 同口径（空库为 false，此时正文写「尚未执行筛选」）；`env_configured` 表示是否配置了 `FINHUB_NOTIFY_WEBHOOK` |
| POST | `/ops/notify/send` | 只向 `FINHUB_NOTIFY_WEBHOOK` 发送。请求体里的 `webhook_url` 被忽略。地址必须是 `https`，解析结果不能是回环、链路本地、私网或云元数据。未配置环境变量时返回 400。需要 `X-CSRF-Token` |

周报筛选状态口径（`digest.screen_has_run` 与 `/health.last_screen_run`）：

- 两者共用 `services.screening.last_screen_run_at`，优先取最近一次成功的 `screen` 任务，
  否则取最新 `screen_run`（已结束用 `finished_at`，运行中用 `started_at`）。
- **运行中、失败但已结束**的 `screen_run` 都算「已执行过筛选」，对应 `screen_has_run=true`；
  仅当成功任务与 `screen_run` 都不存在（空库）时为 `false`，此时周报正文写「尚未执行筛选」。
- 已有筛选运行但通过列表为空时，正文仍写「暂无通过筛选的标的」。
- 成功任务缺少 `finished_at` 的脏数据按未执行处理，且不回退到 `screen_run`（与历史 `/health` 行为一致）。
- 旧库缺 `screen_run`/`job_run` 表，或 run 的 `started_at`/`finished_at` 都为空时降级为
  `screen_has_run=false`，预览/健康检查不抛异常。

## 网格筛选

| 方法 | 路径 | 参数 |
|---|---|---|
| GET | `/screener/assets` | — |
| GET | `/screener/items` | `asset=stock|etf|cb|us_etf`、`only_pass=true`、`q`、`sort`、`order`、`page`、`page_size`、`min_score` |
| GET | `/screener/items/{asset}/{code}` | 详情 + 250 日序列 |
| GET | `/screener/export` | 同列表参数，返回 CSV（UTF-8 BOM） |

`/screener/assets` 与 `/screener/items` 额外返回 `has_run`，与周报 `digest.screen_has_run`、
`/health.last_screen_run` 共用 `services.screening.last_screen_run_at` 口径：`false` 表示空库
（`initdb` 后从未筛选），此时筛选页写「尚未执行筛选」；`true` 表示至少有一次筛选运行，此时
Top 0 才表示「筛选后没有标的通过」。旧库缺 `screen_run`/`job_run` 表或 run 的两个时间戳
都为空时降级为 `false`，不会让筛选页/周报预览整体失败。

排序字段：`score/code/name/close/change_pct/vol_ann/atr_pct/amp20/adf_p/hurst/half_life/adx/ch_width/crossings/slope_ann/avg_amount/turnover/limit_ratio/suspend_ratio`，
可转债额外 `premium_rate/pure_bond_premium/double_low/remain_years/issue_scale/rating_rank/redeem_progress/ytm/cb_price`。

> 比例口径：`change_pct`、`vol_ann`、`atr_pct`、`amp20`、`premium_rate`、`double_low` 之外的
> `*_pct` 字段为百分数值；`change_pct` / `vol_ann` / `atr_pct` 等沿用旧 screener 的小数比例
> （0.0123 = 1.23%），前端统一格式化。

## 单票网格分析

`POST /grid/analyze`

```json
{"code": "600000", "capital": 100000, "fee_pct": 0.025, "min_fee": 5,
 "main_ratio": 0.7, "init_position": 0, "stop_loss_pct": 5}
```

返回：`params/quote/liquidity/volatility/trend/axis/main_grid/aux_grid/backtest/backtest_meta/risks/kline_tail`。
`backtest.main.equity_curve` 为逐日权益；`main_grid.levels` 为档位价格。

`POST /grid/sweep`

```json
{"code": "600000", "history_days": 250, "calib_days": 120, "test_days": 60,
 "step": 60, "gap_scales": [0.8,0.9,1.0,1.1,1.2], "stop_losses": [0,3,5,8],
 "metric": "plateau_score"}
```

返回 `{code,name,x_values,y_values,cells,windows,best,metric}`。

`POST /grid/plateau` —— **ATR 归一化参数高原（实验）**（旧 grid 实验模块移植）

请求字段与旧版一致：`code/capital/shares_per_grid/max_positions/penetration_abs/fee/min_fee/spread_pct/slippage_pct/friction_pct/k_start/k_end/k_step/mode/anchor_policy/band_lower/band_upper/band_lookback_days/band_buffer_pct/reanchor_period_days/atr_period/plateau_window/plateau_stability_penalty/plateau_center_left_ratio/min_loops/open_loss_penalty/island_drop_ratio/island_min_drop_pct/front_run_thresholds/front_run_band_pct/front_run_offset_pct/pullback_sell_pct/rebound_buy_pct/price_limit_pct/min_bars_per_day/holdout_ratio/stop_loss_pct/restart_cooldown_days/compare_anchor_policies/history_days`。

返回：`context/k_values/curve/islands/plateau/prior_validation/holdout/live/summary/policy_comparison/config/data_snapshot`。
5 分钟数据来自 `data/intraday.sqlite3`（旧实验缓存）+ 腾讯最近 320 根；当前长历史缓存覆盖 `600000/601398/002026/002541/300888`，其余代码会返回 400 并列出缓存标的。

---

## 5 分钟独立回测（`/backtest5m`）

完全独立于网格核心/服务/显示层，只读 `data/intraday.sqlite3` 的 5 分钟 bars 与日线；
不联网、不写库。所有价格来自真实缓存，禁止随机/合成数据。

### `GET /backtest5m/options`

返回可用代码、缓存覆盖区间、5m/日线 bar 数、默认参数与限制说明：

```json
{"ok":true,"data":{"codes":[{"code":"sz.002541","name":"sz.002541","start":"2024-08-12","end":"2026-11-25","bars_5m":25712,"bars_daily":596}],"defaults":{...},"cache_available":true}}
```

该接口不接受查询参数；`codes` 是响应字段，不是 `?codes=` 过滤条件。
`codes=[]` 时 HTTP 仍为 200，`message` 一定给出可自助修复的线索：

- 缓存文件不存在：
  `5 分钟行情缓存不存在：<path>。请把 intraday.sqlite3 放到 data/ 下，或用环境变量 FINHUB_INTRADAY_CACHE 指定路径。`
- 缓存可读但没有达到 `min_bars_5m=2000` 的标的：
  `缓存中没有 5 分钟 bar 数达到 2000 的标的；请补充 intraday.sqlite3 或检查 FINHUB_INTRADAY_CACHE。`
- 缓存损坏（缺 `bars` 表/字段）：`message` 为底层 `IntradayDataError` 原文，指出需要修复的缓存文件。

`cache_available` 只表示缓存文件存在且 `bars` 表可读，不表示一定有可用标的：文件缺失或
损坏时为 `false`；文件存在但没有合格标的时为 `true`。空 `codes` 只表示本地缓存为空，
不表示「市场上没有可回测标的」；该接口只读缓存，不会触发下载或补数。

### `POST /backtest5m/run`

单次 5 分钟回测；网格区间与 ATR 只用测试窗开始日之前的日线（无未来函数），
执行层含 T+1、现金约束、最低佣金、印花税、一字板涨跌停、滑点、破网止损。

```json
{"code":"002541","capital":100000,"fee":0.025,"min_fee":5,"k":0.7,
 "stop_loss_pct":5,"max_positions":0,"slippage_pct":0.05,
 "price_limit_pct":9.9,"start":null,"end":null}
```

请求模型在 API 边界先做与 `backtest5m.service` 运行时校验一致的约束，越界直接返回 400
中文文案，不进入回测（`0` 是「关闭规则」的合法值，不要误传负值）：

| 参数 | 范围 | 说明 |
|---|---|---|
| `capital` | `>= 0` | `0` 仅在 `single_lot=true` 自动资金模式有效 |
| `fee` / `min_fee` | `>= 0` | `fee` 为百分比（0.025 = 0.025%） |
| `k` | `0.05 ~ 5.0` | 网格密度系数 |
| `stop_loss_pct` | `0 ~ 50` | 破网止损百分比；`0` 关闭 |
| `max_positions` | `>= 0` | `0` 表示不限制 |
| `slippage_pct` | `0 ~ 10` | 单边滑点百分比；`0` 关闭 |
| `price_limit_pct` | `0 ~ 50` | 涨跌停阈值百分比；默认 `9.9`，`0` 关闭。上限 50 覆盖主板 10%、科创板/创业板 20%、北交所 30% 及历史特殊标的，留出余量 |
| `stamp_tax_pct` / `transfer_fee_pct` | `0 ~ 1` | 卖出印花税 / 双边过户费百分比；`null` 用标的默认，ETF/可转债传 `0` |
| `lower` / `upper` | `>= 0.001` | 可选网格上下限；覆盖股票 0.01、ETF/可转债 0.001 的最小变动单位，`0.0005` 会被拒绝 |
| `start` / `end` | `YYYY-MM-DD` | 可选，`start <= end` 由 service 再校验 |

`/backtest5m/plateau` 与 `/backtest5m/optimize` 额外约束：`k_start`/`k_end >= 0.05`、
`k_step >= 0.001`、`stop_losses` 每项 `0 ~ 50` 且至少 1 项、`window_days 20 ~ 1000`、
`in_sample_ratio 0.1 ~ 0.95`、`final_blind_days 0 ~ 1000`、`min_oos_days 0 ~ 100000`、
`n_trials 1 ~ 500`、`startup_trials 1 ~ 200`、`seed >= 0`。
`/backtest5m/report` 的 `ReportRequest` 继承 `RunRequest`，因此 `k`、`stop_loss_pct` 等
边界同样生效。

T+1、一字板涨跌停、停牌（`volume<=0`）不是请求参数，而是执行引擎按逐 bar 数据判断的规则。
PRD §2.2 验收项与 `tests/test_backtest5m_rules.py` 黄金用例的映射：

| PRD 规则 | 黄金用例 |
|---|---|
| T+1 当日买入次日才可卖 | `test_same_day_buy_cannot_be_sold` |
| 一字板跌停不撮合 | `test_limit_locked_bar_is_not_matched` |
| 一字板涨停不卖出 | `test_limit_up_locked_bar_is_not_sold` |
| 一字板跌停阻断止损清仓 | `test_limit_down_locked_flat_bar_blocks_stop_liquidation` |
| 停牌 `volume<=0` 不成交 | `test_zero_volume_suspended_bar_does_not_trade` |
| 停牌不触发止损清仓 | `test_zero_volume_bar_blocks_stop_liquidation` |
| 滑点 / 止损 / 印花税 / 过户费 | `test_slippage_moves_buy_and_sell_fills`、`test_limit_down_blocks_open_stop_liquidation`、`test_etf_sell_has_zero_stamp_tax_and_transfer_fee` |

返回 `context/config/summary/equity/trades`；`summary` 含总收益、年化、最大回撤、Sharpe、
Calmar、胜率、交易次数、费用、止损次数等；`summary.metrics_engine` 标记指标口径：
`quantstats`（装了 quantstats，252 日年化）或 `builtin`（本引擎 243 日口径）。
`context.limit_locked_bars/limit_locked_days` 给出涨跌停锁死的 bar 数与交易日。

### `POST /backtest5m/ensure`

显式补缓存接口（应用层编排；`backtest5m` 包本身仍只读）。默认补最近 3 年
5 分钟 + 2015 年以来日线，BaoStock 优先、腾讯兜底：

```json
{"code":"688767","start":null}
```

返回 `{code,bars_5m,bars_daily,start,end}`；之后 `/run` 可直接读取缓存。
该接口**不会**被独立回测页或 CLI 自动调用；页面/`/run` 在缓存缺失时直接失败并
列出已有缓存代码，由运维显式决定是否补数。对应地，`/run` 不会自动下载。

### `POST /backtest5m/plateau`

滚动窗口参数高原：k × 破网止损扫描，样本内选参、样本外验证、最终锁定参数盲测。
`sampler=tpe`（默认）每个窗口只回测 `n_trials` 个候选（optuna TPE），热力图稀疏但快
（21×4 网格约省 70% 次数）；`sampler=grid` 穷举并输出完整热力图。

```json
{"code":"002541","capital":100000,"fee":0.025,"min_fee":5,
 "k_start":0.5,"k_end":1.5,"k_step":0.05,"stop_losses":[0.0,3.0,5.0,8.0],
 "window_days":126,"in_sample_ratio":0.70,"final_blind_days":63,
 "min_oos_days":252,"primary_metric":"realized_annual_pct","slippage_pct":0.05,
 "sampler":"tpe","n_trials":24,"seed":42,"startup_trials":8}
```

返回 `k_values/stop_losses/cells/folds/parameter_stability/locked/summary/data_snapshot`；
`cells[].plateau_score` 用于热力图和参数稳定性分析；TPE 模式 `cells[].sampled=true`
且 `summary` 含 `cells_total/cells_evaluated/trials_evaluated/speedup_vs_grid`。

数据不足时返回 400，并明确提示当前 5 分钟 bar 数 / 所需 bar 数；长历史缓存通常只覆盖
`600000/601398/002026/002541/300888`。

### `POST /backtest5m/optimize`

参数搜索：把 5 分钟历史按 `in_sample_ratio` 切分，样本内用 optuna TPE
（未安装 optuna 时自动退化为确定性网格穷举）搜索 `k × stop_loss`，样本外验证：

```json
{"code":"002541","k_start":0.5,"k_end":1.5,"k_step":0.05,
 "stop_losses":[0,3,5,8],"in_sample_ratio":0.7,"min_oos_days":126,
 "n_trials":40,"seed":42,"sampler":"tpe","primary_metric":"total_return_pct"}
```

返回 `space/search/best/baseline_grid/top/trials/summary/data_snapshot`；
`search.evaluated` 是真实回测次数，`baseline_grid.matched_tpe_best` 表示 TPE 是否命中穷举最优。

### `POST /backtest5m/report` 与 `GET /backtest5m/report/{file_name}`

生成/下载绩效 HTML 报告（默认 `auto`：优先 quantstats，未安装时回退内置自包含渲染）：

```json
{"code":"002541","engine":"auto","title":"鸿路钢构 5m 回测","max_trades":200}
```

返回 `{path,file_name,engine,bytes,generated_at,summary,warnings}`；
quantstats 可用时 `engine="quantstats"`（含 Sharpe/Sortino/Calmar、回撤曲线、月度热力），
否则 `engine="builtin"` 并在 `warnings` 说明回退原因。
默认写到 `<数据目录>/reports/backtest5m-<code>-<start>-<end>.html`，下载接口对文件名做白名单校验。

### 并发、排队与限流

- `/backtest5m/run` 与 `/backtest5m/report` 不获取全局锁、不排队，也没有应用层并发配额；
  可以同时发多个「一个代码」的请求。实际并发度受 uvicorn 线程池与机器资源限制。
- `/backtest5m/plateau` 与 `/backtest5m/optimize` 共用进程内非阻塞锁
  `_HEAVY_BACKTEST_LOCK`：已有重任务时第二个请求立即返回 HTTP 409，`detail` 为
  「已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成」，不会排队等待。
  该锁是进程级；`finhub.service` 以单 uvicorn 进程运行，因此等价于实例级。若改多 worker，
  需要把重任务锁下沉到共享存储或任务队列。
- nginx 边缘限流按客户端 IP（`$binary_remote_addr`）：
  `deploy/finhub-zones.conf` 定义 `zone=finhub rate=10r/s` 与 `zone=finhub_conn`；
  `deploy/nginx-finhub.conf` 对 `/hub/` 使用 `limit_req zone=finhub burst=30 nodelay`、
  `limit_conn finhub_conn 20`，超限均返回 429。应用本身不复制这套配额。
- 契约测试：`tests/integration/test_backtest5m_options.py`（空缓存文案）、
  `tests/integration/test_backtest5m_concurrency.py`（单代码请求可并行）、
  `tests/static/test_nginx_ratelimit.py`（10r/s + burst 30 + 429）、
  `tests/test_api_smoke.py::test_backtest5m_empty_code_returns_friendly_message`
  （空 `code` 返回可读中文而非 pydantic 原文）。

## 主力追踪

| 方法 | 路径 | 参数 |
|---|---|---|
| GET | `/track/main-force` | `date`、`days=60` |
| GET | `/track/etf/flow` | `date`、`group` |
| GET | `/track/etf/series` | `days=60` |
| GET | `/track/etf/signals` | `limit=60` |
| GET | `/track/dragon-tiger` | `date`、`board_type=all|org|hot_money` |

`/track/main-force` 返回四大主力定义（`definitions`：`national_team` / `bank_insurer` / `institution` / `hot_money`）、当日流向汇总（`forces`）、累计趋势与沪深300基准（`series`）、统一线索流（`clues`）以及归因后的 `etf_items` / `dragon_items`。
ETF 口径：`r=ΔS/S_prev`，估算净申赎 `ΔS×NAV`（元）；`z` 为 60 个合格日的稳健 z；
`signal=L1` 单只异动，`group_l2=true` 组异动。金额不是机构披露，只是推断线索。

## 指数重叠

| 方法 | 路径 | 参数 |
|---|---|---|
| GET | `/overlap/indices` | —（含可用权重日期列表 `dates`） |
| GET | `/overlap/pairs` | `a`、`b`（6 位指数代码）、`weight_date` |
| GET | `/overlap/matrix` | `mode=smin|count|jac`、`weight_date` |
| GET | `/overlap/members` | `a`、`b`、`belong=both|a|b|all`、`page`、`page_size`、`weight_date`、`q` |

`sigma_min` = 权重重叠 Σmin；`cw_a_b` = A 的权重落在 B 成分里的比例；`cov_a_b` = 数量覆盖；
`jaccard` = 名单相似度。小样本（1–2 只）会置 null 并标记 `suppressed="small_n"`；
两指数权重日期不一致时 `status="date_mismatch"`，全部指标 null。

## 运维

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ops/status` | 源状态、任务、表行数、过期资产 |
| GET | `/ops/sources` | 数据源状态 |
| GET | `/ops/jobs` | 最近任务 |
| POST | `/ops/jobs/{screen|track|dragon|backup|all}` | 触发后台任务（需 `X-CSRF-Token`，限频） |
| POST | `/ops/backup` | 触发备份（同上） |

写操作在 nginx 层复用 `/_kb_check` 登录门禁，应用层再校验 CSRF；两者缺一不可。
