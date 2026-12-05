# finhub Product Roadmap

> 本文件由 **产品经理 Agent (`pm.md`)** 根据 `user-feedback` Issue 持续更新。
> 勾选「已完成」时必须同时给出可复跑的验收证据（测试文件::用例名或人工验收记录）。
> 5 分钟回测相关的具体测试名统一维护在 `docs/technical/ARCHITECTURE.md` §9.1；本文件只引用该表，不复制第二份列表。

## Sprint 0 (多 Agent 架构冷启动)
- [x] 将源码迁移至 `src/finhub/`，对齐 Docs-as-Code 目录规范
- [x] 接入 `AGENTS.md`、`.agents/` 并发工作流与 `.github/` 门禁
- [x] 修复基线测试中的已知漂移项（PR #4，2026-12-03 合入；`min_oos_days=30`，沪深股票过户费每边 0.001%）
- [x] 启动首次虚拟用户黑盒验收（2026-12-03 21:38 香港时间，反馈 #17）

## Sprint 1 (安全边界，先于新功能)
- [x] 周报 HTTP 接口只使用 `FINHUB_NOTIFY_WEBHOOK`，页面不再接受任意地址（PR #10）
- [x] 非回环监听必须显式设置 `FINHUB_ALLOW_LAN=1`（PR #11）
- [x] 技术手册中的 `min_oos_days` 示例与沪深股票过户费口径改成与代码一致（2026-12-04；证据：`docs/technical/ARCHITECTURE.md` §9.1 的默认值与过户费条目）
- [x] pip 安装必须带上 `finhub/db/schema.sql`（#18，PR #26）

## Sprint 2 (空库不要装成筛选结果)
- [x] 手册写明：空库不是「无合格标的」，5 分钟回测不会自动下载，也没有批量入口（#29）
- [x] 周报在没有筛选运行时写「尚未执行筛选」，不要写「暂无通过筛选的标的」（#30，PR #32）
- [x] 写明可以并行发单代码回测，应用不排队；nginx 约每秒 10 次（#39）
- [x] 参数校验失败不再把 pydantic 原文返回给客户端（#40）

## Sprint 3 (金融真实性与可靠性提升)
- [x] 按虚拟用户 #54 补齐 5 分钟缓存结构、串行预热、并发边界与 429 指数退避指引（#57）；
  证据：`docs/technical/ARCHITECTURE.md` §9.1 的退避条目、`tests/test_backtest5m_no_cache.py`
- [x] 5 分钟回测未指定 `price_limit_pct` 时按标的板块自动使用 `default_limit_pct`（#55，PR #61）；
  证据：`tests/test_backtest5m_limit_pct.py::test_default_limit_pct_by_board` 等，完整清单见 `docs/technical/ARCHITECTURE.md` §9.1 的板块阈值、未知前缀/裸代码、ST 与端到端一字板条目
- [x] 锁定默认 `min_oos_days=30` 与过户费每边 0.001% 的代码/手册一致性；
  证据：`docs/technical/ARCHITECTURE.md` §9.1 的默认值与过户费条目
- [x] 锁定 ST 显式 5% 的引擎撮合与逐笔过户费每边 0.001%（#79）；
  证据：`docs/technical/ARCHITECTURE.md` §9.1 的 ST 引擎锁死与逐笔过户费条目
- [x] 补齐空库冷启动数据准备路径、`ensure` 前置与返回样例、4~8 路并发 `/run` 验证脚本（#70，PR #78）；
  证据：`scripts/verify_concurrency.py` 与 `tests/scripts/test_verify_concurrency.py`，
  以及 `docs/technical/ARCHITECTURE.md` §9.1 的 4~8 路并发 / ensure 串行锁条目。

## Sprint 4 (冷启动体验与 CLI 对齐)
- [x] `#/track` 空库返回 `has_sync: false` 结构化空态，页面提示「尚未同步主力追踪数据」并引导 `#/ops`（#74，PR #83）；
  证据：`tests/test_track_empty_state.py::test_main_force_api_empty_db_returns_200_empty_contract`、
  `tests/api/test_track_main_force_empty_state.py::test_track_empty_db_returns_structured_empty_state`
- [x] 修复 `finhub.cli sync` 子命令调用已失效函数导致的崩溃，补齐 CLI 同步测试（#75，PR #87）；
  证据：`tests/test_cli_sync.py::test_sync_screen_uses_live_bars_and_run_screen`、
  `tests/cli/test_cli_sync_contract.py::test_cli_sync_screen_exit_zero`

## Sprint 5 (网格百科与全站口径校准)
- [x] 完成全站维度、指标、公式与文案交叉验证并输出《网格百科产品规格书》（证据：`docs/product/WIKI_SPEC.md`、`docs/product/CROSS_VALIDATION_AND_IDEAS.md`）
- [x] 新增 `#/wiki`「网格百科」页面：逻辑体系、维度指标公式图解与全站专有名词检索表（#126）；
  证据：`tests/test_wiki_page.py::test_six_logical_sections_and_three_self_drawn_svgs`、
  `tests/frontend/test_wiki_page.py::test_term_and_section_query_params_are_honored`
- [x] 修复交叉验证发现的筛选文案与上市天数口径错误（`screen_rules.py` 与 `screener.js`，#127）；
  证据：`tests/test_wiki_page.py::test_screener_tooltips_match_source_calculations`、
  `tests/test_screen_rules.py::test_etf_listing_detail_shows_one_year`

### 候选演进池（来自全站交叉验证）
- 百科与工作台双向联动：各页面 `ⓘ` 提示点击直达 `#/wiki?term=<key>`
- `#/grid` 总结看板「最低佣金侵蚀」实时警示（单格成交额 × 费率 < 最低佣金时预警）
- 动态移网 / 滚动再锚定 5 分钟回测模式
- 多标的低重叠 ETF 组合联合回测（打通 `#/overlap` 与 `#/grid`）
- `#/grid` 总结看板底仓格数与资金估算精确等比化

## Sprint 6 (离线冷启动与空态真实性)
- [x] `weekly-notify` 空库下数据源状态区分「尚未同步」与「全部正常」（父单 #98，子单 #107，PR #110）；
  证据：`tests/test_weekly_notify_empty_db.py::test_empty_initdb_source_status_not_normal`、
  `tests/test_weekly_notify_empty_db.py::test_initialized_healthy_sources_show_all_normal`、
  `tests/test_weekly_notify_empty_db.py::test_format_digest_without_sources_initialized_defaults_healthy`
- [x] 新增 `scripts/seed_offline_demo.py` 一键生成离线演示库，打通无外网三场景与并发复现（父单 #98，子单 #108，PR #114）；
  证据：`tests/scripts/test_seed_offline_demo.py::test_seed_offline_demo_populates_and_guards_existing_db`、
  `tests/scripts/test_seed_offline_demo.py::test_seeded_db_serves_screener_and_track_endpoints`、
  `tests/scripts/test_seed_offline_demo.py::test_seeded_intraday_supports_5m_backtest_run`、
  `tests/scripts/test_seed_offline_demo.py::test_seeded_intraday_supports_verify_concurrency`

## Sprint 7 (金融真实性与空态一致性深化)
- [ ] `backtest5m` 参数高原与 TPE 寻优补齐标的 `lot_size`（可转债 10 张/手）、`t_plus`（可转债 T+0）与 `auto_base_from_price` 透传，并对齐 `11xxxx`/`92xxxx` 裸代码归一化口径（#119）；
  基线：`tests/test_backtest5m_rules.py::test_cb_t_plus_0_and_lot_size_10`、`tests/test_backtest5m_service.py::test_plateau_structure_and_no_lookahead_windows`（新增测试落点见 Issue #119）
- [ ] `#/overlap` 空库返回 `has_sync: false` 结构化空态并引导前往 `#/ops`，区分「尚未同步指数重叠数据」与真实接口异常（#120）；
  基线：`tests/test_api_smoke.py::test_overlap_missing_is_404`、`tests/frontend/test_track_page_empty_state.py::test_track_empty_state_uses_has_sync_flag`（新增测试落点见 Issue #120）
