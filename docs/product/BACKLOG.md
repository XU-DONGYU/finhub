# 待开发 Issue（Backlog）

> 本文件由 **产品经理 Agent (`pm.md`)** 定期与 GitHub Issues / 已合入 PR 对账同步。实时队列以 GitHub `ready-for-dev` 标签为准。

## 当前队列状态（2026-12-04 晚间对账）
- 当前 GitHub `open` `ready-for-dev` Issues：**2**（均拆分自虚拟用户反馈 `#70`）：
  1. **#74**（`ready-for-dev`, `user-facing`）：`#/track` 空库首次使用提示「尚未同步，请先执行同步」而不是报错驾驶舱。
  2. **#75**（`ready-for-dev`）：修复 `finhub.cli sync` 子命令调用已失效函数导致的崩溃。
- 当前待闭环 `user-feedback` Issue：**1**（`#70`，待 #74 / #75 完成后关闭）。
- 最近完成：
  - **#55**（PR #61）：5 分钟回测未指定 `price_limit_pct` 时按标的板块自动推导 `default_limit_pct`。
  - **#54 / #57 / #58**（PR #62、#63）：补齐 5 分钟缓存结构、串行预热、并发互斥与 429 指数退避指引及空缓存提示。

## 历史遗留口径追踪
- 仍需确认的技术手册口径：`docs/technical/backtest5m.md`、`docs/technical/API_SPEC.md` 中的 `min_oos_days` 示例与 `docs/technical/TECHNICAL-MANUAL.md` 中的深市过户费说明应保持与代码一致（默认 `min_oos_days=30`，沪深股票过户费单边 `0.001%`）。
