# 待开发 Issue（Backlog）

> 本文件由 **产品经理 Agent (`pm.md`)** 定期与 GitHub Issues / 已合入 PR 对账同步。
> **实时队列不缓存为固定数字**：执行下面的命令获取；本文件只记录带时间戳的复核结论与已合入项证据，避免与 GitHub 漂移。

## 实时队列复核

```bash
gh issue list --state open --limit 100
gh issue list --state open --label ready-for-dev
gh issue list --state open --label user-feedback
```

- 2026-12-04 15:20 UTC / 23:20 香港时间复核：`ready-for-dev` 产品开发单为 `#74`（`#/track` 空库引导，父反馈单 `#70`）与 `#75`（`cli sync` 崩溃，父反馈单 `#70`）；`user-feedback` `#70` 待两单收口后关闭。另有 CI 返工单 `#81` 与本次 QA 返工跟踪 `#79`，不属于产品功能队列。
- 若命令输出与本条不一致，以 GitHub 为准，更新本条时间戳与结论；**禁止沿用旧快照，禁止写死 `open=0`**。

## 已合入项与验收证据

- **#55**（PR #61）：5 分钟回测未指定 `price_limit_pct` 时按标的板块自动推导 `default_limit_pct`；证据：
  `tests/test_backtest5m_limit_pct.py::test_default_limit_pct_by_board`、
  `::test_unknown_board_falls_back_to_main_board`、`::test_st_limit_requires_explicit_override`、
  `::test_explicit_zero_disables_limit_even_for_growth_board`。
- **#54 / #57 / #58**（PR #60、#62、#63）：补齐 5 分钟缓存结构、串行预热、并发互斥、429/5xx/超时退避与空缓存提示；证据：
  `tests/unit/test_backoff.py::test_retry_matrix`、`::test_retry_after_is_capped_and_jittered`、
  `::test_429_without_retry_after_uses_exponential_backoff`、`::test_max_five_attempts_even_if_caller_asks_more`、
  `tests/test_backtest5m_no_cache.py`。
- **#70**（PR #78）：空库冷启动最短路径、`ensure` 前置与返回样例、4~8 路并发 `/run` 验证脚本；剩余 `#74` / `#75` 见 ROADMAP Sprint 4。
- **PRD 3.1 的 #54 衍生口径**：默认 `min_oos_days=30`、沪深股票过户费单边 `0.001%`；证据：
  `tests/test_config_defaults.py::test_min_oos_days_default_30`、
  `tests/test_fees.py::test_transfer_fee_single_side`、`::test_transfer_fee_defaults_by_instrument`。

## 历史遗留口径追踪（本轮已修复）

- `docs/technical/backtest5m.md`、`docs/technical/API_SPEC.md` 的 `min_oos_days` 示例统一为 `30`；
- `docs/technical/TECHNICAL-MANUAL.md` 的过户费统一为「沪深股票每边 `0.001%`（往返 `0.002%`），ETF / 可转债 `0`」；
- `docs/technical/RQALPHA-CHECKLIST.md`、`TECH-ARCHITECTURE.md` 同步删除「未单列 / 未计费」旧口径；
- 回归证据：`tests/test_pm_docs_contract.py::test_technical_docs_min_oos_and_transfer_fee_are_aligned`；
- 代码默认值仍以 `finhub/backtest5m/service.py` 的 `DEFAULT_PLATEAU_PARAMS` / `DEFAULT_OPTIMIZE_PARAMS` 为唯一事实来源，手册只做引用，不复制第二套口径。
