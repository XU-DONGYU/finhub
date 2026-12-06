# 待开发 Issue（Backlog）

> 本文件由 **产品经理 Agent (`pm.md`)** 定期与 GitHub Issues / 已合入 PR 对账同步。
> **实时队列不缓存为固定数字**：执行下面的命令获取；本文件只记录带时间戳的复核结论与已合入项证据，避免与 GitHub 漂移。

## 实时队列复核

```bash
gh issue list --state open --limit 100
gh issue list --state open --label ready-for-dev
gh issue list --state open --label user-feedback
```

- 2026-12-06 09:42 UTC / 2026-12-06 17:42 香港时间复核：对照 `gh pr list --state merged`（#122~#152）与 `gh issue list --state open` 对账，`#119`（PR #122）、`#120`（PR #123）、`#126`（PR #130/#131）、`#127`（PR #129）、`#133`（PR #134）及运维反馈 `#139`（PR #140）、`#141`（PR #142）均已合入关闭，同时已合入 React/Vite/ECharts 前端重构（PR #138、#143~#149）与全市场区间复盘 `#/compare`（PR #150~#152）；原开放队列无未关闭 Issue，现依据 `NORTH_STAR.md` Stage B 新增 2 项规划单：`#154`（`ready-for-dev`，B1-1 总结看板等比档位与最低佣金侵蚀警示）与 `#155`（`needs-arch`，B2 动态移网 5 分钟回测模式）。实时队列请以上述 `gh issue list` 命令输出为准。
- 2026-12-05 10:12 UTC / 2026-12-05 18:12 香港时间复核：此前主动巡检单 `#119`、`#120` 均已合入并关闭；本次围绕用户需求完成全站交叉验证与《网格百科》设计，新增 `ready-for-dev` 开发单 **2 个**（`#126`、`#127`）；另有待处理的 `user-feedback` 单 `#125`。实时队列请以上述 `gh issue list` 命令输出为准。
- 2026-12-05 02:05 UTC / 2026-12-05 10:05 香港时间复核：核对 `gh issue list -R XU-DONGYU/finhub --state open` 与近期已合入 PR（#100~#118）；PR #118 已完成 #98/#107/#108 对账，当前开放队列原无待开发 Issue，经只读核查 `src/finhub/backtest5m/` 与 `src/finhub/services/tracking.py`、`src/finhub/web/static/js/pages/overlap.js` 后新增 2 项 `ready-for-dev` Issue（`#119`、`#120`），实时队列请以上述 `gh issue list` 命令输出为准。
- 2026-12-04 16:56 UTC / 2026-12-05 00:56 香港时间复核：子单 #107（PR #110）与 #108（PR #114）及文档 PR #109 均已合入并关闭，测试证据已复跑通过，父反馈单 #98 已关闭；当时无待分诊的 `user-feedback` 与 `ready-for-dev` 开放 Issue。
- 若命令输出与本条不一致，以 GitHub 为准，更新本条时间戳与结论；**禁止沿用旧快照，禁止写死 `open=0`**。

## 当前规划项（2026-12-06 Stage B 主动规划）

- **#154**（`ready-for-dev`, `enhancement`, `user-facing`）：`#/grid` 总结看板新增「最低佣金侵蚀」实时警示并按精确等比档位对齐底仓与资金估算（Stage B1-1）；只读核查点：`frontend/src/pages/GridPage.tsx`（L284、L331–348、L593–620）与 `src/finhub/backtest5m/grid.py` / `engine.py`，含可转债 `lot_size=10` 对齐；计划测试落点与回归基线见 Issue #154。
- **#155**（`needs-arch`, `enhancement`, `user-facing`）：动态移网 / 滚动再锚定 5 分钟回测模式（Stage B2，无未来函数与平移换手成本建模）；涉及 `src/finhub/backtest5m/` 独立包、公共 API 契约与 `frontend/src/pages/BacktestWorkspace.tsx`，待首席软件架构师评审设计并放行 `ready-for-dev`；详见 Issue #155。

## 历史规划项（已关闭）

- **#133**（`CLOSED`，PR #134）：5 分钟回测引擎热循环 O(1) 状态化与 `PreparedBars` 窗口预编译（提速约 2.9x）。
- **#126**（`CLOSED`，PR #130 / #131）：新增 `#/wiki`「网格百科」纯前端页面（6 章逻辑正文、3 幅原生 SVG 原理图、可搜索全站专有名词与缩写总表）。
- **#127**（`CLOSED`，PR #129）：修复筛选规则 `screen_rules.py` ETF 上市满期年数硬编码与 `ScreenerPage` 指标提示 `× 242` / `15%–50%` 口径。
- **#119**（`CLOSED`，PR #122）：补齐 `backtest5m` 中 `run_plateau`（`grid`/`tpe`）、`_blind_test` 与 `run_optimize` 对 `lot_size`、`t_plus` 与 `auto_base_from_price` 的透传，并对齐 `data.normalize_code` 的 `11xxxx` / `92xxxx` 号段规则。
- **#120**（`CLOSED`，PR #123）：`tracking.overlap_indices` 新增 `has_sync` 空态标志，`#/overlap` 空库时渲染「尚未同步指数重叠数据」引导前往 `#/ops`。

## 已合入项与验收证据

> 具体测试名只维护在 `docs/technical/ARCHITECTURE.md` §9.1「测试锚点（唯一事实来源）」；
> 本节只保留高层结论并引用该表，避免同一口径在多份文档间漂移。

- **#150~#152**（PR #150、#151、#152）：全市场双时点区间复盘 `#/compare` 与结束日市值 Treemap 涨跌分布，修复科创板 `688`/`689` 成交额 100 倍单位问题与起始市值加权口径；证据：`tests/test_market_compare_core.py`、`tests/test_compare_api.py`、`tests/frontend/test_market_treemap_groups.py`。
- **#138 / #143~#149**（PR #138、#143~#149）：前端迁移至 React + Vite + ECharts，新增 `#/` 均值回归地形主视觉独立主页与 `#/overview` 总览页、移除桌面端顶栏并优化移动端排版；证据：`tests/test_web_assets.py`。
- **#133**（PR #134）：5 分钟回测热循环 O(1) 状态化与 `PreparedBars` 窗口预编译；证据见 §9.1 的 `PreparedBars` 等价、热循环预算与窗口级预编译条目。
- **#126**（PR #130、#131）：`#/wiki`「网格百科」6 章正文、3 幅 SVG 图解与全站专有名词检索；证据：`tests/test_wiki_page.py`、`tests/test_web_assets.py`。
- **#127**（PR #129）：修复 ETF 上市满期年数动态换算与筛选表头 `× 242` / `15%–50%` 口径；证据：`tests/test_screen_rules.py`、`tests/test_web_assets.py`。
- **#119**（PR #122）：`backtest5m` 参数高原与 TPE 寻优补齐 `lot_size`/`t_plus`/`auto_base_from_price` 透传与 `11xxxx`/`92xxxx` 号段归一化；证据见 §9.1 的可转债透传与 `normalize_code` 条目。
- **#120**（PR #123）：`#/overlap` 空库返回 `has_sync: false` 结构化空态并引导 `#/ops`；证据：`tests/test_overlap_empty_state.py`、`tests/api/test_overlap_empty_state.py`、`tests/frontend/test_overlap_page_empty_state.py`。
- **#55**（PR #61）：5 分钟回测未指定 `price_limit_pct` 时按标的板块自动推导 `default_limit_pct`；证据见 §9.1 的板块阈值、未知前缀降级、裸代码兼容、ST 显式覆盖/关闭及端到端一字板条目。
- **#54 / #57 / #58**（PR #60、#62、#63）：补齐 5 分钟缓存结构、串行预热、并发互斥、429/5xx/超时退避与空缓存提示；证据见 §9.1 的退避条目与 `tests/test_backtest5m_no_cache.py`。
- **#74**（PR #83）：`#/track` 空库返回 `has_sync=false` 的 HTTP 200 结构化空态，页面提示「尚未同步主力追踪数据」并引导 `#/ops`；证据见 `tests/test_track_empty_state.py`、`tests/api/test_track_main_force_empty_state.py`、`tests/frontend/test_track_page_empty_state.py`。
- **#75**（PR #87）：`finhub.cli sync` 与 `services/sync.py` 真实签名对齐，失败时返回结构化 JSON 与非零退出码；证据见 `tests/test_cli_sync.py`、`tests/cli/test_cli_sync_contract.py`。
- **#70**（PR #78）：空库冷启动最短路径、`ensure` 前置与返回样例、4~8 路并发 `/run` 验证脚本；子单 #74 / #75 均已闭环。证据：`scripts/verify_concurrency.py`、`tests/scripts/test_verify_concurrency.py`，具体测试锚点见 §9.1。
- **PRD 3.1 的 #54 衍生口径**：默认 `min_oos_days=30`、沪深股票过户费每边 `0.001%`；证据见 §9.1 的默认值/覆盖与过户费条目。

## 口径复核（2026-12-04 返工）

- `src/finhub/backtest5m/service.py` 的 `DEFAULT_PLATEAU_PARAMS` / `DEFAULT_OPTIMIZE_PARAMS` 在 `main` 上已经是 `30`，**本轮不需要修改这个数值**；为避免 API 契约复制第二套数字，`router.py` 的 `PlateauRequest` / `OptimizeRequest` 默认值改为直接引用 service 常量。
- `docs/technical/backtest5m.md`、`docs/technical/API_SPEC.md` 的 `min_oos_days` 示例统一为 `30`；性能表中的 `252` 已标注为历史实测参数。
- `docs/technical/TECHNICAL-MANUAL.md` 的过户费统一为「沪深股票每边 `0.001%`，买入、卖出各计一次；ETF / 可转债 `0`」。
- `docs/technical/RQALPHA-CHECKLIST.md`、`TECH-ARCHITECTURE.md` 同步删除「未单列 / 未计费」旧口径。
- 本节不再宣称「只改文档即修复代码」：若数值或实现未变，会明确写「代码原本已是该值」，并用可复跑测试证明。

本地复跑（2026-12-04 返工）：

```bash
python -m pytest tests/test_config_defaults.py tests/test_fees.py \
  tests/test_backtest5m_limit_pct.py tests/unit/test_backoff.py \
  tests/test_backtest5m_rules.py -q
# 88 passed（覆盖 §9.1 的板块/默认值/费用/退避 + rules 黄金用例）
```
