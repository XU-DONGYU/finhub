# finhub API（v1）

基础路径：`/api/v1`（`https://reversion.top/api/v1`；兼容反代前缀 `/hub/api/v1`；开发直连 `http://127.0.0.1:8200/api/v1`）。
所有成功响应：

```json
{"ok": true, "data": {}, "meta": {"schema_version": 1, "generated_at": "...", "as_of": null, "source": null}}
```

错误响应：

```json
{"ok": false, "error": {"code": "NOT_FOUND", "message": "..."}}
```

错误码：`INVALID_ARGUMENT`(400) / `UNAUTHORIZED`(401) / `FORBIDDEN`(403) / `NOT_FOUND`(404) / `CONFLICT`(409) /
`RATE_LIMITED`(429) / `SOURCE_RATE_LIMITED`(429) / `SOURCE_ERROR`(502) / `DATA_UNAVAILABLE`(503) / `INTERNAL`(500)。

参数校验失败（FastAPI/Pydantic `RequestValidationError`）统一由 `api/app.py` 转换为
HTTP 400 + `INVALID_ARGUMENT`：

```json
{"ok": false, "error": {"code": "INVALID_ARGUMENT", "message": "参数校验失败：代码不能为空"}}
```

- `message` 用中文指出第一个不合法字段与可读原因，例如「代码不能为空」「页码必须大于等于 1」；
  多个字段同时不合法时在末尾追加「（共 N 项参数不合法）」。
- 校验层响应的 `error` 只有 `code` + `message` 两个键；不包含 Pydantic `errors()` 的原始结构
  （`type`/`loc`/`input`/`ctx`），也不返回 `detail` 字段。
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
| GET | `/compare?start=&end=` | 全市场双时点区间涨跌对比（`qfq` 前复权；省略起止日期默认近 20 个股票交易日；非交易日向前对齐，停牌回溯上限 15 个交易日；结合 `stock_cap` 股本快照计算 `end_market_cap` 映射 Treemap 面积；依托 `idx_bar_date_adj_cov` 覆盖索引、跳跃扫描日历与预序列化 JSON 缓存加速）。空库返回 `has_data: false`，但仍保留 11 档全零 `buckets`、零值 `summary` 与空 `items`/`presets`。`start==end` 单日窗口、非法日期格式、起止倒挂、早于本地起始日或结束日不足两个交易日均返回 400 `INVALID_ARGUMENT` |
| GET | `/market/regime` | A 股市场环境判定器（300s TTL 缓存，日线或 ETF 追踪同步后自动失效）。融合近 20 个交易日全市场区间强弱（`median_return_pct`、`up_ratio_pct`）与近 5 个交易日国家队宽基 ETF 资金流（`net_amount`、`has_counter`、`has_signal`、`max_z`），输出 5 档状态 `code`（`support_bottom` 护盘筑底 / `range_bound` 箱体震荡 / `weak_downtrend` 弱势阴跌 / `overheated` 单边过热 / `unknown` 数据待同步）、`grid_adjustment`（上下沿非对称偏移与底仓倍率）与 `screener_filter`（推荐水位 `low` / `not_high`）；`applicable_assets` 为 `["stock","etf","cb"]` |
| GET | `/market/quote?code=&asset=` | 实时快照（腾讯优先，fuyao/iFinD 降级） |
| GET | `/market/bars?code=&days=&asset=` | 日 K（本地 DB） |
| GET | `/ops/notify/preview` | 周报预览（仅限 `root`）；`digest.screen_has_run` 与 `/health.last_screen_run` 同口径（空库为 false，此时正文写「尚未执行筛选」）；`env_configured` 表示 `root` 个人绑定或 `FINHUB_NOTIFY_WEBHOOK` 是否已配置 |
| POST | `/ops/notify/send` | 仅限 `root` + CSRF。优先向主 `root` 个人绑定 Webhook 发送，否则回退 `FINHUB_NOTIFY_WEBHOOK`。请求体里的 `webhook_url` 被忽略。地址必须是 `https`，解析结果不能是回环、链路本地、私网或云元数据。均未配置时返回 400 |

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
| GET | `/screener/items` | `asset=stock|etf|cb|us_etf`、`only_pass=true`、`q`、`sort`、`order`、`page`、`page_size`、`min_score`、`waterline=low|not_high`（可选价格水位过滤：`low` 为当前收盘在近 250 日 P20~P80 水位 ≤30%，`not_high` 为 <70%，非法值返回 400 `INVALID_ARGUMENT`） |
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
{"ok":true,"data":{"codes":[{"code":"sz.002541","name":"sz.002541","start":"2024-08-12","end":"2026-11-25","bars_5m":25712,"bars_daily":596}],"defaults":{...},"cache_available":true,"cache_path":"/srv/finhub/data/intraday.sqlite3","message":null}}
```

`cache_path` 是实际解析到的缓存路径（`FINHUB_INTRADAY_CACHE` > cwd `data/` > 项目根 `data/`），
`cache_available` 表示文件是否存在且可读。缓存缺失/不可读或没有达到 `min_bars_5m=2000`
的标的时，`codes=[]`、HTTP 仍为 200。`message` 除说明原因与当前探测路径外，必须给出
可直接复制执行的恢复步骤：

- 环境变量路径示例：`FINHUB_INTRADAY_CACHE=/path/to/intraday.sqlite3`；
- 串行补数请求示例：
  `curl -X POST http://127.0.0.1:8200/api/v1/backtest5m/ensure -H "Content-Type: application/json" -d '{"code":"600000"}'`。

其中缓存文件不存在或不可读时 `cache_available=false`，`message` 保留「缓存不存在」
关键提示；缓存可读但没有达标标的时 `cache_available=true`，`message` 保留
「没有 5 分钟」关键提示。两种空态都只做本地只读探测：不创建缓存文件、不触发任何
下载；补数必须由用户/运维显式调用 `/backtest5m/ensure`，并应逐个标的串行执行，
避免并发补数冲突。空 `codes` 只表示本地缓存为空，不表示「市场上没有可回测标的」。

### `GET /backtest5m/trade-rules`

不读取 5 分钟行情缓存，直接按代码解析交易规则；用于部署冒烟、前端提示与
调用方自检。`price_limit_pct` 缺省（不传该查询参数）表示按板块自动推导，
显式 `0` 表示关闭涨跌停。该接口与 `POST /backtest5m/run` 共用
`service.resolve_trade_rules()`，因此本地未缓存的创业板/北交所代码也能验证口径。

```bash
curl 'http://127.0.0.1:8200/api/v1/backtest5m/trade-rules?code=300750'
```

```json
{"ok":true,"data":{"code":"sz.300750","asset":"stock","board":"chinext",
 "board_detected":true,"price_limit_pct":19.9,"price_limit_source":"board_default",
 "stamp_tax_pct":0.05,"transfer_fee_pct":0.001,"tick_size":0.01,
 "lot_size":100,"t_plus":1}}
```

- `price_limit_source`：`board_default`（未指定，按板块推导）或 `explicit`
  （用户显式传入，含 `0`）。
- `board`：`main` / `chinext` / `star` / `bse` / `etf` / `star_etf` /
  `convertible_bond`。
- 未知但格式合法的代码（如 `999999`）降级为主板 `main`、`board_detected=false`，
  阈值仍是 `9.9`，不会静默返回 `null` 或关闭规则；非法格式返回 HTTP 400 与可读的
  `detail` 文案（与 `/run` 的参数错误一致）。

### `POST /backtest5m/run`

单次 5 分钟回测；网格区间与 ATR 只用测试窗开始日之前的日线（无未来函数），
执行层含 T+1、现金约束、最低佣金、印花税、一字板涨跌停、滑点、破网止损。

```json
{"code":"002541","capital":100000,"fee":0.025,"min_fee":5,"k":0.7,
 "stop_loss_pct":5,"max_positions":0,"slippage_pct":0.05,
 "price_limit_pct":null,"start":null,"end":null}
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
| `price_limit_pct` | `0 ~ 50` | 涨跌停阈值百分比；**默认 `null`（未指定）按标的板块自动推导**：主板/普通 ETF `9.9`、创业板/科创板/科创 ETF/可转债 `19.9`、北交所 `29.9`。显式 `0` 关闭。ST 无法仅凭代码前缀识别，默认按主板 `9.9`，需要时显式传 `5.0`。上限 50 覆盖各板块 10%/20%/30% 及历史特殊标的，留出余量 |
| `stamp_tax_pct` / `transfer_fee_pct` | `0 ~ 1` | 卖出印花税 / **每边**过户费百分比（买入、卖出各计一次）；`null` 用标的默认（沪深股票过户费**每边** `0.001%`，ETF/可转债 `0`） |
| `lower` / `upper` | `>= 0.001` | 可选网格上下限；覆盖股票 0.01、ETF/可转债 0.001 的最小变动单位，`0.0005` 会被拒绝 |
| `start` / `end` | `YYYY-MM-DD` | 可选，`start <= end` 由 service 再校验 |
| `reanchor_mode` | `none` / `breakout` | 可选，默认 `none`（静态单次建网）；`breakout` 开启滚动再锚定。非法值返回中文 400 |
| `reanchor_days` | `1 ~ 30` | 连续脱离当前区间多少个交易日触发移网，默认 `3` |
| `reanchor_cooldown_days` | `0 ~ 60` | 两次移网之间的最小冷却交易日，默认 `5`；`0` 表示不设冷却 |

响应中的 `context.price_limit_pct` 与 `config.price_limit_pct` 始终是解析后的有效阈值
（显式值原样保留，未指定时为按标的推导的板块默认值），便于前端与审计确认本次回测口径。
`data.resolved` 是同一口径的显式回显，供调用方与部署冒烟直接断言：

```json
{"code":"sh.600000","asset":"stock","board":"main","board_detected":true,
 "price_limit_pct":9.9,"price_limit_source":"board_default",
 "stamp_tax_pct":0.05,"transfer_fee_pct":0.001,"tick_size":0.01,
 "lot_size":100,"t_plus":1}
```

`resolved.price_limit_pct`、`config.price_limit_pct`、`context.price_limit_pct`
三者必须同值；显式 `price_limit_pct=5.0` 时 `price_limit_source="explicit"`。
该字段不改变已有 `context` / `config` 契约，新增字段按向后兼容处理。

动态移网（`reanchor_mode="breakout"`）与手动 `lower` / `upper` **互斥**：同时传入时
service 直接返回 400「动态移网模式下请留空区间上下限，由 band_mode 滚动重算」。
触发与执行口径：仅在交易日日末用最后有效 bar 收盘价累计连续脱离天数，达到
`reanchor_days` 且满足 `reanchor_cooldown_days` 后，在**次一交易日首根可撮合 bar
开盘前**执行；日线上下文严格为 `trading_day <= trigger_day`。停牌、一字板、
跌停封死或 T+1 未解锁时保留 pending 顺延。`/run`、`/plateau`、`/optimize`
与 `/report` 共用同一参数契约与同一引擎实现。

`/run` 的 `summary` 与 `context` 新增向后兼容诊断字段：
`reanchor_count`（移网次数）、`reanchor_fees`（移网买卖总费用）、
`reanchor_turnover`（移网换手成交额）、`reanchor_events`（事件列表，含
`trigger_day` / `exec_day` / `direction` / `old_lower` / `old_upper` /
`new_lower` / `new_upper` / `new_anchor` / `new_gap_pct` / `turnover` /
`fees` / `status`）。静态模式分别为 `0 / 0.0 / 0.0 / []`。
`/plateau` 与 `/optimize` 的 `config` 回显同一组参数，窗口指标中的
`reanchor_count` / `reanchor_fees` / `reanchor_turnover` 由
`metrics.compute_metrics` 透传；两者的 `summary` 还分别聚合样本外 /
样本内外移网次数与换手成本，便于横向比较。HTML 绩效报告新增「移网模式」与
「移网次数」摘要。

`/backtest5m/plateau` 与 `/backtest5m/optimize` 额外约束：`k_start`/`k_end >= 0.05`、
`k_step >= 0.001`、`stop_losses` 每项 `0 ~ 50` 且至少 1 项、`window_days 20 ~ 1000`、
`in_sample_ratio 0.1 ~ 0.95`、`final_blind_days 0 ~ 1000`、`min_oos_days 0 ~ 100000`、
`n_trials 1 ~ 500`、`startup_trials 1 ~ 200`、`seed >= 0`。
`min_oos_days=0` 是合法值，表示不设最低样本外覆盖；负数与 `>100000` 由 API 契约拒绝，
滚动窗口仍必须切出至少 1 天样本外。
`/backtest5m/report` 的 `ReportRequest` 继承 `RunRequest`，因此 `k`、`stop_loss_pct` 等
边界同样生效。`PlateauRequest` / `OptimizeRequest` 的 `min_oos_days` 默认值直接引用
`service.DEFAULT_PLATEAU_PARAMS` / `DEFAULT_OPTIMIZE_PARAMS`，不在 router 复制第二套
数字；契约一致性由 `ARCHITECTURE.md` §9.1 的
`test_router_defaults_match_service_constants` 守卫。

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
| 5 分钟回测模块口径（板块涨跌停、`min_oos_days`、过户费、退避等） | **完整清单只维护在 `docs/technical/ARCHITECTURE.md` §9.1「测试锚点（唯一事实来源）」**，本文不复制第二份列表 |

返回 `context/config/summary/equity/trades`；`summary` 含总收益、年化、最大回撤、Sharpe、
Calmar、胜率、交易次数、费用、止损次数等；`summary.metrics_engine` 标记指标口径：
`quantstats`（装了 quantstats，252 日年化）或 `builtin`（本引擎 243 日口径）。
`context.limit_locked_bars/limit_locked_days` 给出涨跌停锁死的 bar 数与交易日。

`summary` 另暴露 4 个向后兼容的费用拆解字段，用于区分「按费率计算佣金」与
「按最低佣金实收」：

| 字段 | 类型 | 口径 |
|---|---|---|
| `rate_commission` | number | 全部成交按比例费率计算的佣金之和（不含印花税、过户费） |
| `min_fee_surcharge` | number | 因单笔金额 × 费率低于 `min_fee` 而补足的差额之和 |
| `min_fee_trades` | int | 触发最低佣金的成交笔数（买卖各计一笔） |
| `min_fee_surcharge_pct` | number | `min_fee_surcharge / total_fees × 100`；`total_fees == 0` 时为 `0` |

`rate_commission + min_fee_surcharge` 等于全部成交的实收佣金；`total_fees` 口径不变，
仍是「实收佣金 + 卖出印花税 + 双边过户费」。`min_fee_surcharge == 0` 时
`min_fee_trades == 0` 且 `min_fee_surcharge_pct == 0`。前端 `#/grid` 的单次回测结果区据此
展示费用拆解，并在 `min_fee_surcharge > 0` 时提示最低佣金侵蚀。
上述 PRD 规则之外的模块级口径（板块推导、ST/未知板块/裸代码降级、默认值、过户费、
退避）统一以 `docs/technical/ARCHITECTURE.md` §9.1 为唯一事实来源。

### `POST /backtest5m/ensure`

显式补缓存接口（应用层编排；`backtest5m` 包本身仍只读）。默认补最近 3 年
5 分钟 + 2015 年以来日线，BaoStock 优先、腾讯兜底：

```json
{"code":"688767","start":null}
```

返回 `{code,bars_5m,bars_daily,start,end}`；字段名固定为 `bars_5m` / `bars_daily`，
**不是**单数 `bars`（`bars` 仅指缓存 SQLite 的 `bars` 表）。之后 `/run` 可直接读取缓存。
该接口**不会**被 `/run` 或 CLI 隐式触发；前端工作台仅在用户点击运行且检测到缓存缺失时按需调用一次 `/backtest5m/ensure` 补齐近 3 年 5m 缓存。
响应字段与 200/400/503 边界由 `tests/api/test_backtest5m_ensure_contract.py` 离线锁定。

`ensure` 在应用进程内由 `api/routers/backtest.py::_EnsureCoordinator`（含底层锁 `_ENSURE_LOCK`）协调：
同标的并发补数通过 Singleflight 共享同一次上游拉取并全部返回 200；不同标的串行执行并允许最多 4 个排队等待（上限 45 秒），满队或超时返回 409 `CONFLICT`（附 `Retry-After: 5`），message 为「已有回测数据补数任务在运行，请稍后重试」。支持 `incremental=true` 增量补尾部（15 分钟冷却，外部源失败且本地已有 ≥2000 根时降级返回本地缓存与 `warning`）。协调器只在单个 uvicorn 进程内有效；
多 worker 部署时不同进程不会共享该锁。并发协调与降级语义见
`docs/technical/ARCHITECTURE.md` §9.1 的 ensure 并发条目。

空库冷启动的并发验证可运行 `python scripts/verify_concurrency.py --workers 4 --tasks 6`：
脚本先读 `/backtest5m/options`，`codes` 为空时串行调用一次 `ensure`；`ensure` 返回
非 2xx（含 503 `DATA_UNAVAILABLE`）时退出码为 1 且不发起 `/run`，全部并发请求成功
退出码为 0，任一 `/run` 失败退出码为 2。离线单测见
`tests/scripts/test_verify_concurrency.py`。

### `POST /backtest5m/plateau`

滚动窗口参数高原：k × 破网止损扫描，样本内选参、样本外验证、最终锁定参数盲测。
`sampler=tpe`（默认）每个窗口只回测 `n_trials` 个候选（optuna TPE），热力图稀疏但快
（21×4 网格约省 70% 次数）；`sampler=grid` 穷举并输出完整热力图。

```json
{"code":"002541","capital":100000,"fee":0.025,"min_fee":5,
 "k_start":0.5,"k_end":1.5,"k_step":0.05,"stop_losses":[0.0,3.0,5.0,8.0],
 "window_days":126,"in_sample_ratio":0.70,"final_blind_days":63,
 "min_oos_days":30,"primary_metric":"realized_annual_pct","slippage_pct":0.05,
 "sampler":"tpe","n_trials":24,"seed":42,"startup_trials":8}
```

返回 `k_values/stop_losses/cells/folds/parameter_stability/locked/summary/data_snapshot`；
`cells[].plateau_score` 用于热力图和参数稳定性分析；TPE 模式 `cells[].sampled=true`
且 `summary` 含 `cells_total/cells_evaluated/trials_evaluated/speedup_vs_grid`。

数据不足时返回 400，并明确提示当前 5 分钟 bar 数 / 所需 bar 数；长历史缓存通常只覆盖
`600000/601398/002026/002541/300888`。

`/plateau` 与 `/optimize` 共用 `backtest5m/router.py::_HEAVY_BACKTEST_LOCK`：同一进程内
同一时刻只允许 1 个重任务，重复请求返回 409，detail 为
「已有 5 分钟参数高原/搜索任务在运行，请等待当前任务完成」。该锁同样只在单进程内有效。
此外，当显式设置 `FINHUB_HEAVY_BACKTEST_ENABLED=0` 关闭重计算门禁时，
这两个接口会在入口直接返回 HTTP `403`（默认开启并由 `_HEAVY_BACKTEST_LOCK` 串行保护）；
可通过 `GET /backtest5m/options` 的 `data.capabilities.heavy_backtest_enabled` 探测当前状态。

### `POST /backtest5m/optimize`

参数搜索：把 5 分钟历史按 `in_sample_ratio` 切分，样本内用 optuna TPE
（未安装 optuna 时自动退化为确定性网格穷举）搜索 `k × stop_loss`，样本外验证：

```json
{"code":"002541","k_start":0.5,"k_end":1.5,"k_step":0.05,
 "stop_losses":[0,3,5,8],"in_sample_ratio":0.7,"min_oos_days":30,
 "n_trials":40,"seed":42,"sampler":"tpe","primary_metric":"total_return_pct"}
```

返回 `space/search/best/baseline_grid/top/trials/summary/data_snapshot`；
`search.evaluated` 是真实回测次数，`baseline_grid.matched_tpe_best` 表示 TPE 是否命中穷举最优。

### `POST /backtest5m/report` 与 `GET /backtest5m/report/{file_name}`

生成/下载绩效 HTML 报告（默认 `builtin` 零依赖内置自包含渲染；可选 `auto` / `quantstats`）：

```json
{"code":"002541","engine":"builtin","title":"鸿路钢构 5m 回测","max_trades":200}
```

返回 `{path,file_name,engine,bytes,generated_at,summary,warnings}`；
当后端开启 `FINHUB_QUANTSTATS_ENABLED` 且已安装 `quantstats` 时，传 `engine="auto"` 或
`"quantstats"` 会输出 quantstats 报告（含 Sharpe/Sortino/Calmar、回撤曲线、月度热力），
否则回退 `engine="builtin"` 并在 `warnings` 说明回退原因。
默认写到 `<数据目录>/reports/backtest5m-<code>-<start>-<end>.html`，下载接口对文件名做白名单校验。

### 客户端 429/5xx 退避（`finhub/utils/retry.py`）

入口限流（nginx `10r/s`、`burst=30`、`limit_conn 20`）返回 429 时，客户端应使用
`finhub/utils/retry.py::post_with_backoff` 或同口径逻辑：

- 只重试 `429`、`5xx` 与超时；`400/403/404/409` 立即返回；
- 有 `Retry-After` 时等待 `min(30, Retry-After) + 0~0.5s` 抖动；
- 无该响应头时按 `1s → 2s → 4s → 8s` 指数退避，单次上限 30s，同样加 0~0.5s 抖动；
- 最多尝试 5 次（含首次请求）；达到上限后返回最后一个 HTTP 响应，超时则抛出。

`post_with_backoff` 支持注入 `session` / `sleep` / `jitter`，便于离线测试，不参与
服务端运行链路。

## 主力追踪

| 方法 | 路径 | 参数 |
|---|---|---|
| GET | `/track/main-force` | `date`、`days=60` |
| GET | `/track/etf/flow` | `date`、`group` |
| GET | `/track/etf/series` | `days=60` |
| GET | `/track/etf/signals` | `limit=60` |
| GET | `/track/dragon-tiger` | `date`、`board_type=all|org|hot_money` |

`/track/main-force` 返回四大主力定义（`definitions`：`national_team` / `bank_insurer` / `institution` / `hot_money`）、流向汇总（`forces`，同时包含所选交易日单日指标与随 `days`/`date` 变动的滚动窗口累计 `window_net_amount` / `window_etf_amount` / `window_dt_amount` / `window_active_count` / `window_status_tag`）、累计趋势与沪深300基准（`series`）、截至所选交易日的统一线索流（`clues`）以及归因后的 `etf_items` / `dragon_items`。

空态契约（与 `/screener/items` 的 `has_run=false` 同口径）：

- 刚 `initdb`、`etf_flow_day` 与 `dragon_tiger_day` 都没有任何日期时，返回 **HTTP 200**
  （不再是 503 `DATA_UNAVAILABLE`），`data.has_sync=false`（`has_data` 为同义兼容字段，
  同值）、`data.sources={"etf":false,"dragon":false}`、`data.date=null`，
  `dates` / `forces` / `clues` / `etf_items` / `dragon_items` 为空数组；
  `series.dates=[]`、`series.forces.<id>=[]`、`series.benchmark.close/ret=[]`，
  `meta.as_of=null`。`definitions` 仍返回四大主力的静态定义（深拷贝，不与核心模块常量
  共享引用），便于页面展开方法论。
- 只要 `etf_flow_day` 或 `dragon_tiger_day` 任一存在数据，即返回 `has_sync=true` /
  `has_data=true`，其余字段与旧契约一致；`date` 为所选交易日或最新可用交易日。
  `data.sources` 显式标记两个来源的可用性：

  ```json
  {"has_sync": true, "has_data": true, "sources": {"etf": true, "dragon": false}}
  ```

  单源缺失时缺失来源对应的 `etf_items` 或 `dragon_items` / `hot_money_items` 为空数组；
  前端必须依据 `sources` 对仅依赖缺失来源的主力卡片（ETF 缺失时 `national_team` /
  `bank_insurer`，龙虎榜缺失时 `hot_money`）及明细 tab 显示「数据源尚未同步」，不得把
  缺失数据渲染成 `0.00 亿元` 或普通空列表。
- 前端 `#/track` 依据 `has_sync=false`（兼容 `has_data=false`）展示「尚未同步主力追踪数据」
  空态与 `#/ops` 同步入口（含 `python -m finhub.cli sync track` 指引）；只有真实的读库/
  上游异常才按区块显示「主力数据加载失败」「趋势加载失败」「线索加载失败」「明细加载失败」，
  不会把故障误写成「当前筛选下暂无异动线索」。

ETF 口径：`r=ΔS/S_prev`，估算净申赎 `ΔS×NAV`（元）；`z` 为 60 个合格日的稳健 z；
`signal=L1` 单只异动，`group_l2=true` 组异动。金额不是机构披露，只是推断线索。

回归测试：`tests/test_track_empty_state.py` 覆盖 `has_sync` 的 false/true 与龙虎榜
单独有数据三种路径；`tests/api/test_track_main_force_empty_state.py` 与
`tests/frontend/test_track_page_empty_state.py` 分别从 API、前端静态层锁定
200 空态与 `#/ops` 引导入口。

## 指数重叠

| 方法 | 路径 | 参数 |
|---|---|---|
| GET | `/overlap/indices` | —（含可用权重日期列表 `dates`） |
| GET | `/overlap/pairs` | `a`、`b`（6 位指数代码）、`weight_date` |
| GET | `/overlap/matrix` | `mode=smin|count|jac`、`weight_date` |
| GET | `/overlap/members` | `a`、`b`、`belong=both|a|b|all`、`page`、`page_size`、`weight_date`、`q` |

`GET /overlap/indices` 在原有 `weight_date`、`dates`、`indices` 之外新增布尔字段
`has_sync`：`overlap_dates()` 为空（刚 `initdb`、尚未同步指数月末权重）时为 `false`，
同时 `weight_date=null`、`dates=[]`、`indices` 仍返回完整清单；已有重叠物化结果时为
`true`。该字段只用于空态判定，**不改变** `/overlap/pairs` 与 `/overlap/matrix` 的既有
契约：无重叠数据时仍返回 503 `DATA_UNAVAILABLE`（目标日期存在但 pair 不存在时返回
404 `NOT_FOUND`）。前端 `#/overlap` 依据 `has_sync=false`（或 `dates` 为空且无
`weight_date`）展示「尚未同步指数重叠数据」并引导 `#/ops`，此时不再请求 matrix/pairs；
真实故障仍显示「矩阵加载失败」「重叠对比加载失败」与重试按钮。

`sigma_min` = 权重重叠 Σmin；`cw_a_b` = A 的权重落在 B 成分里的比例；`cov_a_b` = 数量覆盖；
`jaccard` = 名单相似度。小样本（1–2 只）会置 null 并标记 `suppressed="small_n"`；
两指数权重日期不一致时 `status="date_mismatch"`，全部指标 null。

回归测试：`tests/test_overlap_empty_state.py::test_overlap_indices_reports_has_sync_flag`
锁定服务层 false/true 翻转与既有字段兼容；`tests/api/test_overlap_empty_state.py::test_overlap_indices_api_empty_db_returns_has_sync_false`
锁定 API 200 空态；`tests/frontend/test_overlap_page_empty_state.py::test_overlap_empty_state_uses_has_sync_and_guides_to_ops`
锁定前端先判定 `has_sync`、空库不发 matrix/pairs、真实故障仍显示错误态；
`tests/test_api_smoke.py::test_overlap_missing_is_404` 继续守护 pairs 的 404/503 契约。

## 多标的低重叠 ETF 组合回测（Stage B3）

| 方法 | 路径 | 参数/说明 |
|---|---|---|
| GET | `/portfolio/etf-options` | 返回追踪 ETF 列表 `items`（兼容别名 `etfs`）、`group_id`/`index_name` 指数归属、`in_matrix`、`has_bars`、`bar_end`；空库返回 `has_data=false` 的 200 空列表，不抛 503 |
| POST | `/portfolio/backtest` | 2~3 只不重复 ETF 的日线组合联合回测，附指数重叠诊断；空重叠物化结果返回 `overlap=null` 而非 500 |

`POST /portfolio/backtest` 请求体：

```json
{"codes": ["510300", "510500"], "weights": [0.5, 0.5], "capital": 200000,
 "fee_pct": 0.025, "min_fee": 0, "stop_loss_pct": 5, "init_position_pct": 0,
 "backtest_days": 120, "spread_pct": 0.05}
```

- `codes` 必须 2~3 项且去空格后不重复；`weights` 可省略（等权），传入时必须与
  `codes` 等长、每项 > 0 且合计为 `1`（容差 `1e-6`），服务端按该权重分摊 `capital`；
- `capital` 1000~1 亿、`fee_pct` 0~0.3、`min_fee` 0~100、`stop_loss_pct` 0~50、
  `init_position_pct` 0~1、`backtest_days` 20~250、`spread_pct` 0~5；
  非法数量/重复代码/非法权重/未知 ETF 返回 400 `INVALID_ARGUMENT`（中文 `message`）；
- 日线优先读 `bar_daily(adjust="qfq")`，本地不足最小窗口时按 `prefer_live` 回退并写库；
- 公共交易日交集对齐；回测窗默认最近 120 日，其前至少 60 根日线仅用于建格
  （`lookahead_free=true`，无未来函数）；ETF 卖出印花税与过户费均按 `0`；
- 返回：`codes/weights/capital/start_date/end_date/calibration_start_date/
  calibration_end_date/calibration_days/trading_days/lookahead_free/net_profit/
  return_pct/annual_pct/sharpe/calmar/max_drawdown_pct/equity_curve/legs/
  correlation/diversification/overlap/bars_source/names/generated_at`；
- `equity_curve` 逐日满足 `portfolio_equity = Σ leg_equity`、
  `portfolio_cash = Σ leg_cash`、`portfolio_holdings = Σ leg_holdings`；
  最终 `Σ leg_cash + Σ leg_holdings == capital + portfolio_net_profit`；
- `overlap` 为 `{weight_date,pairs,warnings,high_overlap,max_sigma_min,
  avg_sigma_min,avg_jaccard}`；无 `overlap_pair` 物化结果时为 `null`，不阻断回测。
  高重叠判定：`sigma_min >= 0.60` 或 `jaccard >= 0.60` 时附带中文分散度警示。

回归测试：`tests/test_portfolio_core.py`、`tests/test_portfolio_service.py`、
`tests/test_portfolio_api.py`、`tests/test_web_assets.py::test_portfolio_backtest_ui_built_assets_and_zero_cdn`。

## 多用户认证与用户管理（`/auth`）

启用鉴权后（`FINHUB_AUTH_ENABLED=1`，或 `auto` 模式下处于生产环境、`FINHUB_ALLOW_LAN=1` 或 `users` 表非空），除 `/health`、`/csrf`、`/auth/me`、`/auth/login`、`/auth/logout` 及 Bearer 鉴权的 `/juejin/worker/*` 外，其余 `/api/v1/*` 接口未登录均返回 `401 UNAUTHORIZED`（附安全响应头与 `Cache-Control: no-store`）。所有 `/auth/*` 写接口均强制校验 `X-CSRF-Token`（缺失或无效返回 `403 FORBIDDEN`）。

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/auth/me` | 公开 | 返回 `{authenticated, auth_enabled, has_users, user}`（脱敏，绝不含 `password_hash`） |
| POST | `/auth/login` | 公开+CSRF | 校验 `{username, password}`，写入 `HttpOnly`/`SameSite=Lax`（HTTPS 下含 `Secure`）Session Cookie 并返回新 `csrf_token`；账号不存在/停用/密码错误统一返回 `401 UNAUTHORIZED`「用户名或密码错误」；15 分钟内同 `(ip, username)` 失败 ≥10 次或同 IP ≥30 次返回 `429 RATE_LIMITED` |
| POST | `/auth/logout` | 公开+CSRF | 删除数据库中的当前会话并清理 Cookie，旧 Cookie 重放返回 `401` |
| POST | `/auth/change-password` | 登录用户+CSRF | 校验 `{current_password, new_password}`；当前密码错误返回 `400 INVALID_ARGUMENT`（不会踢出登录）；成功后吊销旧会话并轮换新 Session Cookie |
| GET | `/auth/notify-settings` | 登录用户 | 返回脱敏通知配置 `{has_personal_webhook, has_webhook, webhook_masked, using_env_fallback, has_effective_webhook, notify_daily_brief, notify_national_alert, notify_juejin_weekly, is_root, updated_at}`（绝不返回原始 URL；非 `root` 的 `using_env_fallback` 恒为 `false`） |
| PUT | `/auth/notify-settings` | 登录用户+CSRF | 更新个人飞书 Webhook（仅接受 `open.feishu.cn` / `open.larksuite.com` 的 `/open-apis/bot/v2/hook/<token>`；传 `""` 解绑，不传/传 `null` 保留原值）及三项订阅开关；返回脱敏视图，审计日志不落原始 URL |
| POST | `/auth/notify-settings/test` | 登录用户+CSRF | 向当前用户有效 Webhook 发送连通性测试卡片；非 `root` 未绑定个人链接时返回 `400`（即使已设置 `FINHUB_NOTIFY_WEBHOOK`） |
| GET | `/auth/users` | `root` | 列出所有用户（不含 `password_hash`）；普通用户返回 `403 FORBIDDEN` |
| POST | `/auth/users` | `root`+CSRF | 创建用户 `{username, password, display_name, role}`；重名返回 `409 CONFLICT` |
| PATCH | `/auth/users/{id}` | `root`+CSRF | 更新 `display_name` / `role` / `is_active`；禁止停用或降级最后一个启用 `root`，禁止停用当前登录管理员；停用后立即吊销该用户全部会话 |
| POST | `/auth/users/{id}/reset-password` | `root`+CSRF | 管理员重置用户密码（`new_password` 至少 8 位）并立即吊销其全部会话 |

## 运维（仅限 `root`）

以下接口均要求 `root` 角色（`user` 角色返回 `403 FORBIDDEN`）；写操作另需 `X-CSRF-Token`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/ops/status` | 源状态、任务、表行数、过期资产 |
| GET | `/ops/sources` | 数据源状态 |
| GET | `/ops/jobs` | 最近任务 |
| POST | `/ops/jobs/{screen|track|dragon|backup|all}` | 触发后台任务（需 `X-CSRF-Token`，限频） |
| POST | `/ops/backup` | 触发备份（同上） |
| GET | `/ops/notify/daily/preview` | 预览每日盘后决策简报与飞书交互卡片 |
| POST | `/ops/notify/daily/send` | 发送每日盘后简报到飞书（需 `X-CSRF-Token`，支持 `force` 去重覆盖） |
| GET | `/ops/notify/national/preview` | 预览盘前国家队异动快讯触发状态 |

## 我的实盘网格账本（`/my-grids`）

按当前登录用户的 `user_id` 严格隔离；跨用户 `PATCH`/`DELETE` 返回 `404 NOT_FOUND`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/my-grids` | 获取当前用户的实盘/观察网格列表（只读本地最新日线与指标计算水位/挂单/健康度，按严重度排序） |
| GET | `/my-grids/brief` | 获取当前用户的个人盘后决策简报预览；返回 `has_webhook`、`can_send_notify`、`already_sent`。非 `root` 强制 `source_alerts=[]`、正文不含「数据源异常」及他人网格，且不暴露 `env_configured` / 环境变量回退 |
| POST | `/my-grids/brief/send` | 推送当前用户本人的盘后决策简报（需 `X-CSRF-Token`，支持 `force`、`date`）；非 `root` 未绑定个人 Webhook 返回 `400`（不回退环境变量），内容不含运维告警与他用户网格 |
| POST | `/my-grids` | 新增实盘网格（需 `X-CSRF-Token`） |
| PATCH | `/my-grids/{id}` | 修改网格参数、备注或切换运行状态（需 `X-CSRF-Token`） |
| DELETE | `/my-grids/{id}` | 删除网格记录（需 `X-CSRF-Token`） |

鉴权与写操作安全均由应用层内置多用户 Session + RBAC + CSRF 统一校验。


## 掘金双层漏斗、精测回写与统一看板（`/juejin`）

### Worker 写入接口（需 `Authorization: Bearer <FINHUB_JUEJIN_WORKER_TOKEN>`）

未配置 `FINHUB_JUEJIN_WORKER_TOKEN` 时返回 HTTP `503`；令牌缺失或错误返回 `401`；请求体超过 `5MB` 返回 `413`。

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/juejin/worker/next-batch` | 拉取最新 `pending/running/partial` 批次及已完成标的列表 `completed_codes`（支持 `?batch_id=`）；`candidates[].profile` 附带阶段一确定性标的画像（`vol_regime`、`structure_regime`、`t0_capable`、`cb_tier`、`traits` 及波动/回归/流动性指标，可转债额外含 `cb_price`/`double_low`/`premium_rate`/`redeem_days`/`redeem_need`/`ytm`） |
| GET | `/juejin/worker/recommended` | 拉取最新 `completed/partial` 含推荐批次（或指定 `?batch_id=`）中 `recommended=1` 的精测标的，并合并阶段一 `plan` 与 `profile` 参数（支持 `?asset=stock|etf|cb&limit=1..100`；无批次时返回 `batch_id: null, items: []`） |
| POST | `/juejin/worker/batches/{batch_id}/claim` | 标记 Worker 已认领（`worker_host`）并进入 `running` |
| POST | `/juejin/worker/batches/{batch_id}/results` | 逐只标的幂等提交多策略消融、归因与净值序列（支持断点续跑）；向后兼容支持可选 `attribution.symbol_profile`、`attribution.ablation_plan`（`preset`/`rationale`）、`attribution.factor_contributions[]`（`factor`/`label`/`delta_ret_pct`/`delta_mdd_pct`/`delta_sharpe`/`verdict`）及 `ablation[].group`/`factor`/`delta_mdd_pct` |
| POST | `/juejin/worker/batches/{batch_id}/complete` | 完成批次（`completed/partial/failed`），自动触发 Paper-Track 复盘与可选 Webhook 周报推送 |
| POST | `/juejin/worker/sim-snapshot` | 上报本地掘金仿真挂机净值、盈亏、持仓与健康快照 |
| DELETE | `/juejin/worker/sim-snapshot/{strategy_key}` | 按 `strategy_key` 删除仿真槽位快照（不存在返回 HTTP `404`） |

### 看板只读接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/juejin/batches` | 列出历史周度批次摘要（含候选数、回传数、推荐数） |
| GET | `/juejin/batches/{batch_id}` | 批次详情、漏斗统计（默认每类 Top 60 → 每类 Top 15、总量上限 30 含跨类补位）、精测结果列表（含近 4 周蝉联次数 `streak_4w`）及粗筛 vs 精测校准对照 |
| GET | `/juejin/batches/{batch_id}/candidates/{code}` | 单只标的完整多策略消融矩阵（含可选 `group`/`factor`/`delta_mdd_pct`）、Alpha/Beta、可选画像与定制消融方案（`attribution.symbol_profile`、`attribution.ablation_plan`）、单因子边际贡献拆解（`attribution.factor_contributions`）、国盛实盘费率精算与日末净值曲线 |
| GET | `/juejin/paper-track` | 历史推荐 1/4/12 周复盘统计汇总与明细（支持 `?horizon_weeks=`） |
| GET | `/juejin/sim-status` | 本地仿真挂机最新状态与持仓（含 `stale` 陈旧判定及多槽位聚合 `summary`：`total_slots`、`running_count`、`isolated_count`、`total_allocated_cash`、`total_nav`、`total_cash`、`total_market_value`、`total_daily_pnl`、`total_realized_pnl`、`total_fees`、`total_pnl`、`total_return_pct`） |
