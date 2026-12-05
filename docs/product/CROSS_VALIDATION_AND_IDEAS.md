# FinHub 全站交叉验证与未来优化建议报告

> 审计时间：2026-12-05（香港时间）
> 审计方式：产品经理基于 `src/finhub/` 源码、`src/finhub/web/` 前端实现与 `docs/product/USER_GUIDE.md` 逐项只读比对。

---

## 一、交叉验证发现清单（代码 / 前端提示 / 文档不一致）

### 1. 代码缺陷与前端误导文案（已拆开发修复单）

| 编号 | 位置 | 发现问题 | 真实口径 / 修复建议 |
|---|---|---|---|
| **CV-1** | `src/finhub/core/screen_rules.py:108-109` | `checks_for` 在「上市满期」详情中硬编码 `f"要求 ≥ {th['min_listing_days']} 天（2 年）"`；但 `etf` 与 `us_etf` 在 `screen_config.py` 中 `min_listing_days = 365`（1 年），导致 ETF 详情抽屉显示自相矛盾的 **`要求 ≥ 365 天（2 年）`**。 | 按 `min_listing_days` 动态换算年数（365 → `1 年`，730 → `2 年`），避免硬编码误导用户。 |
| **CV-2** | `src/finhub/web/static/js/pages/screener.js:68` | 表头 `ⓘ` 解释写 `slope_ann` 为「近 250 日 lnP 对 t 回归的斜率 **× 250**（年化百分数）」，但源码 `indicators_stats.py:301` 实际乘以 `config.A_SHARE_YEAR_DAYS`（**`242`**）。 | 将 `screener.js` 提示中的 `× 250` 更正为 `× 242`，与源码及 `metrics_canonical.py` 统一。 |
| **CV-3** | `src/finhub/web/static/js/pages/screener.js:66` & `L186` | `ch_width` 在表格按百分数渲染（`pctField`，如 `25.00%`），但表头提示写「`(近 250 日 P80 − P20) ÷ P50（百分数）。0.15–0.50 较理想`」，同一句话里小数与百分数口径混用。 | 将 `0.15–0.50` 更正为 **`15%–50%`**，与展示单位及 `screen_rules.py` 内部打分阈值一致。 |

### 2. 文档口径与前后端默认差异（已在产品文档与 `#/wiki` 规格中补齐注解）

| 编号 | 位置 | 发现差异 | 处置方式 |
|---|---|---|---|
| **CV-4** | `grid.js:71-74` vs `USER_GUIDE.md:137` vs `backtest5m/router.py:79` | `USER_GUIDE.md` §4 第一步写「最低佣金（元）（默认 `5`）」且后端 `RunRequest.min_fee` 默认 `5.0`，但前端 `grid.js::defaultProfileFor` 对 ETF 与可转债会智能填充 **`min_fee = 1`**（仅股票填 `5`）。 | 已在 `USER_GUIDE.md` §4 补充说明前端按品种智能填充默认最低佣金（股票 5 元 / ETF 与可转债 1 元）。 |
| **CV-5** | `grid.js:230` vs `backtest5m/router.py:90` | 页面与 `USER_GUIDE.md` 默认推荐 `pct_250`（250 日分位箱体），而后端 `RunRequest` / `grid.build_grid` 默认参数仍是 `"60d_hl"`（直接调用 API 不传 `band_mode` 时走 60 日极值）。 | 在 `WIKI_SPEC.md` 与 `USER_GUIDE.md` 明确标注脚本直调 API 与页面默认推荐的差异，提醒自动化调用显式传递 `band_mode`。 |
| **CV-6** | `grid.js:433-442` vs `backtest5m/grid.py:86-103` | `grid.js::renderSummaryBoard` 按线性比例 `(upper - curPrice) / (upper - lower)` 估算 `默认底仓格数`，并用 `((lower + upper) / 2)` 近似 `预计所需总资金`（未跑回测前）；而后端实际建网使用**等比档位**且格距受 `round_trip_cost + slippage + 0.15%` 下限保护。 | 在 `#/wiki` 中明确标注总结看板的未回测估算值为近似值，并列为后续精确化优化项。 |
| **CV-7** | `metrics_canonical.py:37` vs `backtest5m/metrics.py:11` & `backtest.js:51` vs `router.py:119` | 1）筛选指标/展示 `HV` 按 **242** 个交易日年化，而 5 分钟回测年化指标及旧网格间距 `sigma_annual_pct` 按 **243** 个交易日；2）`PlateauRequest` / `OptimizeRequest` 后端默认 `primary_metric="total_return_pct"`，而前端 `backtest.js` 默认选中 `"realized_annual_pct"`。 | 均为刻意保留的历史兼容或交互设计，已在 `#/wiki` 设「口径注记」向用户透明说明，消除理解障碍。 |

---

## 二、未来新功能与产品优化建议（纳入 `ROADMAP.md` 候选池）

1. **百科与工作台双向锚点联动（P1）**
   - 在 `#/screener` 的表头 `ⓘ` 浮层、`#/grid` 的 17 个指标卡片以及 `#/overlap` / `#/track` 的关键术语旁增加「查看公式 →」小链接，点击直达 `#/wiki?term=<key>`，形成“用中学、学中查”的闭环。
2. **「最低佣金侵蚀」实时警示（P1 · 实盘实用性高）**
   - 在 `#/grid` 总结看板中校验 `单格参考金额 × fee_pct% < min_fee`：若单格佣金被最低佣金（1 元 / 5 元）顶高导致实际单边费率远超设定费率，直接弹出醒目提示，引导用户增加每格股数（如从 1 手改 5~10 手）或增大 `k`。
3. **动态移网 / 滚动再锚定回测模式（P2）**
   - 当前回测模型在窗口起点固定锚定、不随价格迁移网格（突破上限后停止交易，见 `backtest5m.md` §9.3）。未来可新增可选模式：当价格持续脱离区间达 $N$ 个交易日时，按最新 250 日分位重新锚定并评估平移成本。
4. **多标的低重叠 ETF 组合联合回测（P2）**
   - 打通 `#/overlap` 与 `#/grid`：允许从重叠矩阵挑选 2~3 只 `Σmin` 较低的宽基/行业 ETF 组成组合，测算资金分摊效率、相关性降低后的组合最大回撤与年化 Sharpe。
5. **总结看板等比底仓与资金精确化（P2）**
   - 修改 `#/grid` 的 `renderSummaryBoard`（或在 `/grid/analyze` 直接透传等比 `levels` 计数），用精确等比档位计算 `baseGrids` 与 `estCapital`，消除与 5 分钟回测结果的微小出入。
