# 待开发 Issue（Backlog）

> 本文件由 **产品经理 Agent (`pm.md`)** 定期与 GitHub Issues / 已合入 PR 对账同步。
> **实时队列不缓存为固定数字**：执行下面的命令获取；本文件只记录带时间戳的复核结论与已合入项证据，避免与 GitHub 漂移。

## 实时队列复核

```bash
gh issue list --state open --limit 100
gh issue list --state open --label ready-for-dev
gh issue list --state open --label user-feedback
```

- 2026-12-05 02:05 UTC / 2026-12-05 10:05 香港时间复核：核对 `gh issue list -R XU-DONGYU/finhub --state open` 与近期已合入 PR（#100~#118）；PR #118 已完成 #98/#107/#108 对账，当前开放队列原无待开发 Issue，经只读核查 `src/finhub/backtest5m/` 与 `src/finhub/services/tracking.py`、`src/finhub/web/static/js/pages/overlap.js` 后新增 2 项 `ready-for-dev` Issue（`#119`、`#120`），实时队列请以上述 `gh issue list` 命令输出为准。
- 历史快照（非当前队列，2026-12-04 16:56 UTC / 2026-12-05 00:56 香港时间）：子单 #107（PR #110）与 #108（PR #114）及文档 PR #109 均已合入并关闭，测试证据已复跑通过，父反馈单 #98 已关闭；当时无待分诊的 `user-feedback` 与 `ready-for-dev` 开放 Issue。
- 若命令输出与本条不一致，以 GitHub 为准，更新本条时间戳与结论；**禁止沿用旧快照，禁止写死 `open=0`**。

## 当前规划项（2026-12-05 主动巡检）

- **#119**（`ready-for-dev`, `bug`）：补齐 `backtest5m` 中 `run_plateau`（`grid`/`tpe`）、`_blind_test` 与 `run_optimize` 对 `lot_size`、`t_plus` 与 `auto_base_from_price` 的透传，并对齐 `data.normalize_code` 的 `11xxxx` / `92xxxx` 号段规则。
  - 可测 AC：可转债 `11xxxx`/`12xxxx` → `lot_size=10`、`t_plus=0`、印花税/过户费均为 0；股票 `60xxxx` → `lot_size=100`、`t_plus=1`、过户费每边 0.001%。`run_plateau` 的 grid/tpe、样本外与 `_blind_test`，以及 `run_optimize` 的样本内评估/样本外验证，都必须把同一组规则传给 `grid.build_grid` 与 `engine.run_backtest`，并在响应 `resolved` 回显。
  - 号段 AC：`11xxxx` 归一为 `sh.*`（沪市可转债）、`12xxxx` 为 `sz.*`（深市可转债）、`92xxxx` 为北交所（5 分钟缓存只覆盖沪深，显式拒绝并说明资产类别）。
  - 验证落点：`tests/test_backtest5m_service.py::test_plateau_passes_lot_size_t_plus_and_auto_base`、`tests/test_backtest5m_service.py::test_optimize_passes_lot_size_t_plus_and_auto_base`、`tests/test_backtest5m_data.py::test_normalize_code_variants`、`tests/test_backtest5m_data.py::test_normalize_code_92xxxx_is_bse_and_rejected_with_reason`。
- **#120**（`ready-for-dev`, `enhancement`, `user-facing`）：`tracking.overlap_indices` 新增 `has_sync` 空态标志，`#/overlap` 空库时渲染「尚未同步指数重叠数据」引导前往 `#/ops`。
  - 空态优先级矩阵：A 空库 → `/overlap/pairs` 与 `/overlap/matrix` 均 200 + `has_sync=false` + 空数组；B 已同步权重但无重叠物化 → 200 + `has_sync=true` + 空数组（文案「暂无重叠」）；C 真实读库/上游故障 → 503 且响应体不含 `has_sync`。未知指数或显式不存在的 `weight_date` 仍保留 404。
  - 验证落点：`tests/test_overlap_empty_state.py`、`tests/api/test_overlap_api_empty_state.py`、`tests/frontend/test_overlap_page_empty_state.py`。

## 已合入项与验收证据

> 具体测试名只维护在 `docs/technical/ARCHITECTURE.md` §9.1「测试锚点（唯一事实来源）」；
> 本节只保留高层结论并引用该表，避免同一口径在多份文档间漂移。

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
