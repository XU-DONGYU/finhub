# FinHub「网格百科 (`#/wiki`)」产品规格书

> 本规格书由 **产品经理 Agent (`pm.md`)** 基于全站源码与产品手册编写，作为 Dev Agent 实现 `#/wiki` 前端页面的**唯一内容与公式事实来源**。

---

## 1. 页面定位、路由与技术约束

- **导航入口**：在 [frontend/src/components/layout/AppShell.tsx](../../frontend/src/components/layout/AppShell.tsx) 的 `SECONDARY_NAV_ITEMS`（「更多」下拉菜单与移动端抽屉）中注册：`{ key: 'wiki', path: '/wiki', label: '网格百科', icon: BookOpen }`（对应路由 `#/wiki`）。
- **前端路由**：在 [frontend/src/App.tsx](../../frontend/src/App.tsx) 的 `<Routes>` 注册 `<Route path="/wiki" element={<WikiPage />} />`，`ROUTE_TITLES` 配置 `wiki: '网格百科'`，页面组件为 `frontend/src/pages/WikiPage.tsx`，词条数据源为 `frontend/src/data/wikiData.js`。
- **锚点与参数支持**：支持 `#/wiki?term=<id>`（以及 `#/wiki?section=<sec>`），页面挂载后自动滚动并高亮对应术语卡片或章节；若 `term` 带有筛选词也自动预填到术语搜索框或精准展开。
- **离线预构建零运行时依赖约束**（受 `tests/test_web_assets.py` 与 `tests/test_wiki_page.py` 强制守卫）：
  - 前端源码使用 React 18 + TypeScript + Vite + Tailwind CSS，构建产物预编译输出至 `src/finhub/web/` 随仓库提交；生产部署与 Python CI 无需 Node.js；
  - `WikiPage.tsx` 与 `wikiData.js` 为纯静态前端模块，**严禁发起任何后端 API / `fetch` 请求**，**严禁引入任何 `http://` / `https://` 外链 CDN、MathJax/KaTeX 外部脚本或内联事件处理器**；
  - 适配 `frontend/src/index.css` 与 `frontend/src/styles/tokens.css` 的亮色 / 暗色主题变量（`--surface`、`--accent` 等）。

---

## 2. 总体布局与交互设计

1. **顶部导读区**：一句话说明页面目的（「从选标的到实盘下单的网格知识图谱、全站公式字典与术语索引」），并附全站决策主线流程条（可点击跳转到对应章或实战页 `#/screener` / `#/grid` / `#/overlap` / `#/track` / `#/ops`）。
2. **双栏 / 响应式布局**：
   - **左侧吸顶目录（移动端折叠为顶部快捷导航条）**：展示 6 大逻辑章节与小节锚点，点击平滑滚动并高亮当前章节。
   - **右侧主内容区**：按逻辑顺序展示 6 个章节卡片；每个方法/指标采用统一四段式卡片结构：
     - **为什么需要**（实盘直觉）
     - **定义与精确公式**（HTML/Unicode 数学排版 `.wiki-formula` + 变量与窗口说明）
     - **读法与代码阈值**（直接给出代码里的真实阈值/权重）
     - **口径注记 / 常见误区**（如 `242 vs 243` 年化天数、最小佣金侵蚀等）
3. **内置 SVG 原理简图（至少 3 幅，全部使用自适应 `viewBox` + CSS 主题变量）**：
   - **图 1（第一章/第三章）：等比网格档位、底仓格、现金格与破网止损示意图**（标出 `upper`、`lower`、`anchor_price`、上方待卖底仓、下方待买现金、`gap`、`stop_price`）；
   - **图 2（第二章/第三章）：250 日分位箱体（P15/P20/P50/P80/P85）与 TTM Squeeze 波动率挤压对比图**；
   - **图 3（第四章）：无未来函数滚动时间窗（70% IS / 30% OOS）+ 63 日最终盲测时间轴图**。
4. **第六章交互式「全站专有名词与缩写总表」（当前共收录 102 个词条）**：
   - 顶部提供**关键词实时搜索框**（同时匹配缩写、英文全称、中文名称、解释与「实战提示」）+ **模块筛选 chips**（`全部` / `网格筛选` / `网格构建` / `5分钟回测` / `ETF重叠` / `主力追踪` / `运维与风控` / `量化研究`）；
   - 每个术语行/卡片展示：**术语/缩写** · **英文全称** · **中文含义** · **所属页面（带 `#/...` 快捷链接）** · **核心公式或阈值**。

---

## 3. 按逻辑顺序的正文内容蓝图（必须全部覆盖）

### 第一章：网格交易本质与前置前提
1. **核心思想**：在区间震荡的资产中，不赌单边涨跌方向，而通过预设价格档位「跌买涨卖」赚取价格往复波动的价差。
2. **收益公式与隐含假设**：
   - 单格毛利 $\approx \text{格距} - \text{往返交易成本}$（佣金 + 印花税 + 过户费 + 双边滑点）；
   - **前置假设**：标的在较长周期内具备**均值回归 / 区间震荡**特征，且单格利润显著大于摩擦成本。
3. **实盘三大边界**：
   - **单边下跌风险**：不断买入直至满仓或触发破网止损；不设止损时浮亏近似随价格偏离度放大；
   - **单边上涨风险**：突破网格上限后卖光底仓踏空；
   - **A 股微观约束**：`T+1`（当日买入当日不可卖）、最小交易单位 `1 手`（股票/ETF 为 `100 股`，可转债为 `10 张`）、最小变动价位 `tick`（股票 `0.01 元`，ETF/可转债 `0.001 元`）。

---

### 第二章：标的筛选维度、指标与打分公式（对应 `#/screener`）

#### 2.1 两步漏斗筛选机制
1. **第一步：硬性风控过滤（一票否决）**：先剔除不适合做网格的标的；
2. **第二步：综合多因子打分（`0~100 分`）**：在同资产池内通过百分位排名 `_ranks` 与区间得分 `range_score` 加权打分，分级标准为 **A 级 $\ge 72$ 分**、**B 级 $\ge 55$ 分**、其余 **C 级**。

#### 2.2 A 股 / 场内 ETF / 美股 ETF 四大维度与指标

| 维度 | 权重 | 包含指标 | 精确公式与取数窗口 | 代码硬过滤 / 理想读法 |
|---|---|---|---|---|
| **1. 均值回归** | **35%** | **ADF 检验 (`adf_tau`, `adf_p`, `adf_p_resid`)** | $\Delta y_t = a + b y_{t-1} + \sum_{i=1}^{p} c_i \Delta y_{t-i} + \varepsilon_t$，$\tau = b / \text{se}(b)$；`maxlag=5` 按 AIC 选滞后阶数，分段线性插值映射为近似 `p` 值（窗口近 250 日对数价 $\ln P$；另算去趋势残差 $\ln P - \ln\text{MA}_{60}$）。 | `p < 0.05` 拒绝单位根（有均值回归倾向）；池内 `p` 越小排名越高。 |
| | | **Hurst 指数 (`hurst`)** | $\tau(\text{lag}) = \text{std}(\ln P_{t+\text{lag}} - \ln P_t, \text{ddof}=1)$，$\text{lag} \in [5, \min(50, n/5)]$；双对数 $\ln\tau \sim \ln\text{lag}$ 回归斜率为 $H_{\text{raw}}$，再经 200 次随机游走（RW）模拟校正：$H = 0.5 + (H_{\text{raw}} - \bar{H}_{\text{rw}})$。 | $\approx 0.5$ 随机游走；**$< 0.45$ 反持续（利于网格）**；$> 0.55$ 趋势延续。 |
| | | **OU 半衰期 (`half_life`, `ar1_b`)** | $\Delta \ln P_t = a + b \ln P_{t-1}$，回复速度 $\theta = -b$，半衰期 $T_{1/2} = \ln(2) / \theta$。 | 硬过滤要求 $b < 0$；半衰期范围：A 股 **3~20 日**、ETF/美股 ETF **3~30 日**（可转债 3~40 日）。 |
| **2. 波动性** | **25%** | **年化波动率 `HV` (`vol_ann`)** | $\text{HV} = \text{std}\big(\ln(C_t / C_{t-1}), \text{ddof}=1\big) \times \sqrt{242}$（近 250 交易日，至少 30 收盘价/20 对数收益）。 | 硬过滤下限：A 股 $\ge 10\%$，ETF/美股 ETF $\ge 6\%$，可转债 $\ge 8\%$；理想打分区间：A 股 `15%~40%`、ETF `10%~45%`、美股 ETF `10%~60%`。 |
| | | **平均真实波幅 `ATR(14)%`** | $\text{TR}_t = \max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|)$；Wilder 平滑：$S_t = S_{t-1} + (\text{TR}_t - S_{t-1})/14$；$\text{ATR\%} = \text{ATR}_{14} / C_{\text{last}}$。 | 理想打分区间 `0.8%~6%`（可转债 `0.5%~5%`），用于确定格距 $k \times \text{ATR\%}$。 |
| | | **20 日均振幅 (`amp20`)** | $\text{mean}\big((H_t - L_t) / C_{t-1}\big)$（近 20 日）。 | 辅助衡量日内平均波幅，不直接进打分公式。 |
| **3. 区间稳定性** | **20%** | **趋向指标 `ADX(14)`** | Wilder DMI 体系：由 $+DM/-DM$ 经 Wilder 平滑与 ATR 得到 $+DI, -DI$，计算 $DX = 100 \times |+DI - (-DI)| / (+DI + -DI)$，再对 $DX$ 做 14 日 Wilder 平滑。 | 只测趋势强度、不含方向；`< 20~25` 为震荡，`> 30` 强趋势。打分公式 `clamp((30 - ADX) / 20, 0, 1)`。 |
| | | **年化趋势斜率 (`slope_ann`)** | 近 250 日 $\ln P_t$ 对 $t$ 做最小二乘线性回归，斜率 $\times 242$。 | $\| \text{slope} \| < 10\%$ 无明显单边。打分 `clamp(1 - |slope|/0.10, 0, 1)`。 |
| | | **分位通道宽度 (`ch_width`)** | 近 250 日收盘价分位：$(P_{80} - P_{20}) / P_{50}$。 | 理想区间 **`15%~50%`**（过窄无利可图，过宽多为趋势）。 |
| | | **中位线穿越次数 (`crossings`)** | 近 250 日收盘价相对中位数 $P_{50}$ 上下穿越的符号翻转次数。 | 次数越多往复越充分；打分 `clamp(crossings / 10, 0, 1)`。 |
| | | **箱体位置分 (`pos_score`)** | $\text{pos\_ratio} = (C - P_{20}) / (P_{80} - P_{20})$。 | $\le 0.65$ 处于箱体中下沿不扣分；高于 $P_{80}$ 追高线性衰减至 0。 |
| **4. 流动性与摩擦** | **20%** | **20 日均成交额 (`avg_amount`)** | 近 20 日成交额均值（另有 `amount_min20` 作极端地量参考）。 | 硬过滤：A 股 $\ge 5000$ 万、ETF $\ge 1$ 亿、美股 ETF $\ge 500$ 万美元、可转债 $\ge 1000$ 万。 |
| | | **换手率 (`turnover`)** | 当日成交量 / 流通股本。 | 理想打分中枢：ETF `1.5%`、A 股 `3.0%`。 |
| | | **涨跌停占比 (`limit_ratio`)** | 近 250 日 $|r_t| \ge (\text{板块涨跌停阈值} - 0.3\%)$ 的天数占比。 | 硬过滤 $\le 2\%$（美股无限制）。 |
| | | **停牌占比 (`suspend_ratio`)** | 截至该标的最新数据日的近 250 个交易日历中缺失日占比。 | 硬过滤 $\le 1\%$（美股 $\le 2\%$）。 |

- **补充硬过滤规则**：A 股上市 $\ge 730$ 天（2 年）且非 ST/退市股；ETF/美股 ETF 上市 $\ge 365$ 天（1 年）且非货币/现金/短融 ETF；A 股/ETF 历史样本分别 $\ge 500$ / $400$ 个交易日。

#### 2.3 可转债专属五维模型（`cb`）
- **硬过滤**：价格 `95~125 元`、转股溢价率 $\le 30\%$、纯债溢价率 $\le 30\%$、发行规模 `2~20 亿`、日均成交额 $\ge 1000$ 万、年化波动 $\ge 8\%$、剩余期限 $\ge 1.5$ 年、信用评级 `AA-` 及以上、强赎进度 $< 10/15$ 天（未触发）、正股非 ST、税后到期收益率 `YTM > -3%`（按信用等级对应贴现率 `AAA 3.0% ~ BBB- 11.0%`，票息税率 `20%`）。
- **五维权重**：条款性价比 **30%**（双低值 $\text{DoubleLow} = P_{\text{cb}} + \text{转股溢价率} \times 100$ 池内越低越好）、波动性 **25%**、条款安全边际 **20%**（强赎进度/剩余期限/纯债溢价/评级）、流动性 **15%**（成交额 70% + 规模 30%）、正股震荡性 **10%**（正股 `ADX` 与 `Hurst`）。

#### 2.4 打分聚合方法
- **`range_score(x, lo, hi)`**：落在 $[lo, hi]$ 得 `1.0` 分，偏离则按区间跨度 `span = hi - lo` 线性衰减至 `0`；
- **`_ranks(values)`**：池内非空值升序排列并取平均序位，映射到 $[0, 1]$ 百分位分；
- **综合分**：$\text{Score} = 100 \times \sum_i w_i \cdot S_{\text{dim}, i}$。

---

### 第三章：网格构建、区间算法与成本精算（对应 `#/grid`）

1. **三种自动区间算法**（来自 `backtest5m/grid.py`）：
   - **`pct_250`（近 250 日分位箱体，页面默认推荐）**：
     $\text{lower} = \max(P_{15} - 0.5\times\text{ATR}_{14},\ 0.90\times P_{15})$，$\text{upper} = P_{85} + 0.5\times\text{ATR}_{14}$；
   - **`median_atr`（60 日中位数 ± 3×ATR）**：
     $\text{lower} = \max(\text{med}_{60} - 3\times\text{ATR}_{14},\ 0.70\times\text{med}_{60})$，$\text{upper} = \text{med}_{60} + 3\times\text{ATR}_{14}$；
   - **`60d_hl`（近 60 日高低极值，API 默认值）**：
     $\text{lower} = \text{low}_{60} \times 1.02$，$\text{upper} = \text{high}_{60} \times 0.98$；
   - **窄区间保护**：若 $\text{upper}/\text{lower} - 1 < 15\%$，统一回退为 $\text{med}_{60} \pm 8\%$（即 $[0.92\,\text{med}_{60}, 1.08\,\text{med}_{60}]$）；若锚定价（测试窗前最后收盘价）高于 `upper`，自动上扩为 $\text{anchor} \times 1.04$（或低于 `lower` 时下扩）。
2. **等比格距与档位生成**：
   - $\text{gap} = \min\big(8\%,\ \max(k \times \text{ATR}_{14}\%,\ \text{往返成本\%} + 2 \times \text{slippage\%} + 0.15\%)\big)$；
   - $\text{levels}_0 = \text{snap\_tick}(\text{lower})$，$\text{levels}_{i} = \text{snap\_tick}(\text{lower} \times (1 + \text{gap})^i) \le \text{upper}$；最高档不买入，可买档位数 $= \text{len}(\text{levels}) - 1$。
   - 资金约束：`single_lot=True` 时每格固定 `1 手`（100 股），总需求资金按实际档位累加；`single_lot=False` 且资金不足一手时反推最大可买档位并标记 `capital_constrained`。
3. **交易费用与止损精算**：
   - 单笔佣金 $= \max(\text{成交额} \times \text{fee\%},\ \text{min\_fee})$（注意：前端 `#/grid` 对股票默认 `min_fee=5`，对 ETF/可转债智能默认 `1`，后端接口默认 `5`；若单格金额 $\times \text{fee\%} < \text{min\_fee}$，实际费率会被最低佣金放大）；
   - 卖出印花税 $= \text{卖出金额} \times 0.05\%$（ETF/可转债为 `0`）；
   - 过户费 $= \text{成交金额} \times 0.001\%$（沪深股票**每边**收取，买卖往返 $\times 2$；ETF/可转债为 `0`）；
   - 往返成本率 $= (\text{买佣} + \text{卖佣} + \text{印花税} + \text{双边过户费}) / \text{金额} \times 100\%$；
   - 破网止损价 $= \text{lower} \times (1 - \text{stop\_loss\_pct\%})$（`0` 表示关闭；仅向下破网触发）。
4. **单票分析扩展指标与历史口径注记**：
   - **布林带 `BOLL(20)`**：$\text{mid} \pm 2\sigma_{\text{pop}}$，带宽 `bandwidth_pct` $= 4\sigma / \text{mid} \times 100\%$；
   - **肯特纳通道 `Keltner(20)`**：$\text{EMA}_{20} \pm 2\text{ATR}_{14}$；
   - **`TTM Squeeze` 挤压信号**：布林上下轨完全落在肯特纳通道内部，或带宽历史分位 $\le 10\%$（属于开网禁区，防止低波动被摩擦吞噬后遇单边突破）；
   - **波动率方差 (`vol_of_vol`)**：滚动 20 日日收益标准差序列的标准差 $\times \sqrt{243} \times 100\%$；
   - **拟合适配分 (`fit_score`, `5~95`)** 与 **五档流动性评级**（价差 + 成交额）；
   - **口径注记（242 vs 243）**：跨页面展示年化波动率 `vol_ann` 与年化斜率使用 **242** 个交易日（对数收益）；5 分钟回测年化指标及历史日线格距 `sigma_annual_pct` 沿用 **243** 个交易日（简单收益）以保持与原网格引擎一致。

---

### 第四章：5 分钟回测引擎与稳健性寻优（对应 `#/backtest` / `#/grid`）

1. **撮合与制度真实性**（`backtest5m/engine.py`）：
   - **路径近似**：单根 5 分钟 bar 按阳线（`open → low → high → close`）或阴线（`open → high → low → close`）推断触发顺序；开盘跳空直接穿越的档位按开盘价成交；
   - **T+1 约束**：按 `trading_day` 记录买入日，当日买入仓位当日不可卖出（包括破网止损当日也需顺延至次交易日开盘清仓）；
   - **一字板涨跌停**：`high == low` 且相对前收盘涨跌幅达阈值则整根 bar 锁死不撮合，计入 `limit_locked_bars`。留空 `price_limit_pct` 时按板块自动推导：主板/普通 ETF `9.9%`、创业板/科创板/科创 ETF/可转债 `19.9%`、北交所 `29.9%`；传 `0` 关闭；
   - **停牌处理**：`volume <= 0` 不撮合交易也不触发止损强平；
   - **会计恒等式**：$\text{cash} + \text{holdings} = \text{capital} + \text{net\_profit}$，$\text{realized\_pnl} + \text{unrealized\_pnl} = \text{net\_profit}$。
2. **核心绩效指标公式**（`backtest5m/metrics.py`，`TRADING_DAYS=243`）：
   - **总收益率 (`total_return_pct`)**：$\text{net\_profit} / \text{capital} \times 100\%$；
   - **总年化收益 (`total_annual_pct`)**：$\big((\text{final}/\text{capital})^{243/\text{days}} - 1\big) \times 100\%$（复利口径，含短窗溢出保护）；
   - **已实现年化 (`realized_annual_pct`)**：$(\text{realized\_pnl} / \text{capital} \times 100\%) \times (243 / \text{days})$（单利线性年化，前端默认选参主指标；后端 `PlateauRequest` 默认主指标为 `total_return_pct`）；
   - **最大回撤 (`max_drawdown_pct`, `MDD`)**：权益曲线相对历史最高水位的最大回落百分比；
   - **夏普比率 (`Sharpe`)**：$\bar{r}_{\text{daily}} / \text{std}(r_{\text{daily}}) \times \sqrt{243}$（未减无风险利率的简化日收益夏普）；
   - **索提诺比率 (`Sortino`)**：$\bar{r}_{\text{daily}} / \sqrt{\text{mean}(\min(0, r_t)^2)} \times \sqrt{243}$（仅惩罚下行波动）；
   - **卡玛比率 (`Calmar`)**：$\text{total\_annual\_pct} / \text{max\_drawdown\_pct}$；
   - **胜率 (`win_rate_pct`)** $= \text{win\_count} / \text{trade\_count} \times 100\%$；**盈亏比 (`profit_factor`)** $= \text{gross\_profit} / \text{gross\_loss}$（无亏损交易时为 `null`）；**持仓暴露 (`exposure_pct`)** $= \text{max\_position\_cost} / \text{capital} \times 100\%$。
3. **无未来函数与寻优机制**（`backtest5m/service.py` & `optimizer.py`）：
   - **严格无未来函数**：单次回测只用 `start` 之前的日线建网；参数高原中每个滚动窗口的 IS/OOS 及最终盲测均各自仅用该段开始日之前的日线建网；
   - **滚动参数高原 (`plateau`)**：预留最后 `final_blind_days=63` 天为盲测段；其余按 `window_days=126`、70% IS / 30% OOS（`min_oos_days=30`）滚动切分。每个参数格 `(k, stop_loss)` 聚合跨窗口 OOS 指标计算：
     $\text{plateau\_score} = \text{mean} - \text{stdev}$（若主指标为 `max_drawdown_pct` 则取 $-(\text{mean} + \text{stdev})$）。优先按各窗口最优参数的众数锁定，无唯一众数时取 `plateau_score` 最高的高原中心，最后在 63 天盲测段验证一次；
   - **TPE 贝叶斯寻优 (`optimize`)**：在离散网格空间上使用 `optuna.samplers.TPESampler`（默认 `n_trials=40`, `startup_trials=8`, `seed=42`），缺 `optuna` 或传 `sampler="grid"` 时退化为确定性笛卡尔积穷举。

---

### 第五章：组合分散、主力追踪与运维口径（对应 `#/overlap` · `#/track` · `#/ops`）

1. **ETF 成分重叠分析（`#/overlap`，`core/overlap.py`）**：
   - 计算前先将每只指数成分权重归一化至合计 `1`；记两只指数集合 $A, B$，交集 $I = A \cap B$：
   - **权重重叠度 (`Σmin`)**：$\Sigma\min = \sum_{c \in I} \min(w_A(c), w_B(c))$（最贴近真实资产敞口重合度）；
   - **权重双向覆盖率 (`C_w`)**：$C_w(A|B) = \sum_{c \in I} w_A(c)$；
   - **数量覆盖率**：$|I|/|A|$ 与 $|I|/|B|$；**`Jaccard` 相似度**：$|I| / |A \cup B|$；
   - **小样本抑制与日期一致**：任一发布交集或差集元素数为 `1~2` 只时相关权重指标置 `null`（防反向推断单只成分权重）；日期不匹配时返回 `date_mismatch`。
2. **主力追踪与资金归因（`#/track`，`core/etf_flow.py` & `core/main_force.py`）**：
   - **ETF 每日净申赎估算**：只用定稿份额 $r_T = \Delta S_T / S_{T-1}$，$F_T = \Delta S_T \times \text{NAV}_T$（净值缺失时用收盘价兜底）；剔除疑似拆分（$|r| > 20\%$ 且 NAV 反向变 $> 15\%$）及新上市 20 日内样本；
   - **鲁棒 $z$-score 与 $P_{99}$**：$z = (r - \text{median}_{60}) / (1.4826 \times \text{MAD}_{60})$（合格日 $< 40$ 不判定，MAD 为 0 不触发；$P_{99}$ 在 40~249 日用冷启动阈值 `0.027`，$\ge 250$ 日用历史第 99 百分位）；
   - **推断等级**：
     - **`L1` 弱推断（单只）**：$|z| \ge 6$ 且 $|r| \ge P_{99}$ 且 $|F| \ge 10$ 亿元；
     - **`L2` 中推断（指数组）**：分支 A（同向 L1 $\ge 2$ 只）或分支 B（组合格日 $\ge 60$ 且 $|z_{\text{group}}| \ge 6$ 且 $|F_{\text{group}}| > P_{99}$）；
   - **四大主力归因**：国家队/中央汇金系（核心宽基 L1/L2 脉冲，或指数跌 $\le -1\%$ 时逆势净申购 $\ge 3$ 亿）、银行/险资/社保（价值宽基常态申赎）、机构席位/公募（成长宽基 + 龙虎榜机构专用席位）、活跃游资（龙虎榜营业部席位）。
3. **系统运维、并发限流与安全守卫（`#/ops`）**：
   - **数据源链**：报价 `tencent → fuyao → ifind`；日 K `tencent → fuyao → ifind`；标的池 `fuyao → ifind`；5 分钟缓存 `BaoStock → 东财（约 31 交易日）→ 腾讯（约 320 根）`；
   - **并发与限流**：nginx 入口限流 `10r/s`、`burst=30`、`limit_conn 20`，超限返回 `429`；进程内 `threading.Lock` 保护 `/ensure`（返回 400）与 `/plateau`/`/optimize`（返回 409）；客户端复用 `post_with_backoff` 退避（尊重 `Retry-After` 上限 30s 或指数退避 `1/2/4/8s` + `0~0.5s` 抖动，最多 5 次）；
   - **安全机制**：SQLite `WAL` 模式 + 5m 只读 `mode=ro` 隔离；写操作校验 `X-CSRF-Token`；非回环监听需显式设置 `FINHUB_ALLOW_LAN=1`；Webhook 推送强制 HTTPS 且阻断内网/元数据地址（防 SSRF）。

---

### 第六章：全站专有名词与缩写总表（交互式检索字典）

Dev 需将下表完整录入 `frontend/src/data/wikiData.js` 的 `GLOSSARY` 数据源（现共收录 **102 个词条**，覆盖量化研究全生命周期），支持搜索框与分类筛选，并确保不遗漏任何页面出现的缩写/专有名词：

| 类别 | 缩写 / 术语 | 英文全称 / 源码标识 | 中文含义与说明 | 所属页面 |
|---|---|---|---|---|
| 均值回归 | `ADF` / `ADF p` | Augmented Dickey-Fuller Test | 增广迪基-福勒单位根检验，`p < 0.05` 拒绝非平稳，越低越具均值回归特征 | `#/screener`, `#/grid` |
| 均值回归 | `AIC` | Akaike Information Criterion | 赤池信息准则，用于 ADF 回归自动选择最优滞后阶数（`maxlag=5`） | `#/screener` |
| 均值回归 | `Hurst` | Hurst Exponent | 赫斯特指数，`≈0.5` 随机游走，`<0.45` 反持续利于网格，`>0.55` 趋势行情 | `#/screener`, `#/grid` |
| 均值回归 | `R/S` / `RW` | Rescaled Range / Random Walk | 重标极差法 / 随机游走；系统用 200 次 RW 模拟对简化 Hurst 做偏差校正 | `#/screener` |
| 均值回归 | `OU` / `Half-Life` | Ornstein-Uhlenbeck Process | OU 均值回归过程；半衰期 $\ln 2 / \theta$ 表示偏离中枢后回到一半距离的交易日数 | `#/screener`, `#/grid` |
| 均值回归 | `AR(1)` (`ar1_b`) | First-Order Autoregressive | 一阶自回归模型 $\Delta y_t = a + b y_{t-1}$，硬过滤要求回归系数 $b < 0$ | `#/screener` |
| 波动与趋势 | `HV` (`vol_ann`) | Historical Volatility | 历史年化波动率，近 250 日对数收益率标准差 $\times \sqrt{242}$ | `#/screener`, `#/grid` |
| 波动与趋势 | `ATR` / `ATR(14)%` | Average True Range | Wilder 14 日平均真实波幅（含跳空缺口）/ 最新收盘价，格距核心基准 | `#/screener`, `#/grid`, `#/backtest` |
| 波动与趋势 | `TR` | True Range | 真实波幅：当日高低差与前收跳空绝对差三者最大值 | `#/screener`, `#/grid` |
| 波动与趋势 | `ADX` / `DMI` | Average Directional Index / Directional Movement Index | Wilder 趋向指标，`ADX` 衡量趋势强度（不含方向），`<25` 震荡，`>30` 强趋势预警 | `#/screener`, `#/grid` |
| 波动与趋势 | `+DI` / `-DI` / `DX` | Plus/Minus Directional Indicator / Directional Index | 上升/下降方向指标与动向值，经过两次 Wilder 平滑生成 `ADX` | `#/screener` |
| 波动与趋势 | `EMA` / `MA` | Exponential / Simple Moving Average | 指数移动平均（权重 $2/(N+1)$）/ 简单移动平均 | `#/grid`, `#/screener` |
| 波动与趋势 | `BOLL` | Bollinger Bands | 布林带（20 日均线 $\pm 2\sigma$），用于衡量价格相对通道位置（`%b`）与带宽 | `#/grid` |
| 波动与趋势 | `Keltner` | Keltner Channel | 肯特纳通道（`EMA20 ± 2×ATR14`），与布林带对比判定挤压 | `#/grid` |
| 波动与趋势 | `TTM Squeeze` | Trade The Market Squeeze | 波动率极度挤压信号（布林收窄入肯特纳内部或带宽分位 $\le 10\%$），开网禁区 | `#/grid` |
| 波动与趋势 | `vol_of_vol` | Volatility of Volatility | 波动率的波动率（滚动 20 日波动率再求标准差年化），衡量震荡转单边风险 | `#/grid` |
| 波动与趋势 | `ch_width` / `slope_ann` | Channel Width / Annualized Slope | 250 日分位通道宽度 $(P_{80}-P_{20})/P_{50}$ / 对数价格 250 日线性回归年化斜率 | `#/screener`, `#/grid` |
| 波动与趋势 | `P15 / P20 / P50 / P80 / P85` | Percentiles | 第 15/20/50/80/85 历史分位数，分别用于 `pct_250` 区间、筛选通道与中轴 | `#/screener`, `#/grid` |
| 资产与可转债 | `ST` | Special Treatment | 沪深交易所特别处理风险警示股票（涨跌幅 5%），筛选硬过滤一票否决 | `#/screener` |
| 资产与可转债 | `ETF` / `US ETF` | Exchange-Traded Fund | 场内交易型开放式指数基金（免印花税、过户费 0）/ 美股 ETF（无涨跌停） | 全站 |
| 资产与可转债 | `CB` | Convertible Bond | 可转债（10 张为一手，无印花税，按强赎/纯债底保护建网） | `#/screener`, `#/grid` |
| 资产与可转债 | `YTM` | Yield to Maturity | 可转债税后到期收益率（按评级折现，票息税 20%），硬过滤要求 $> -3\%$ | `#/screener` |
| 资产与可转债 | `双低` (`double_low`) | Double Low | 可转债性价比指标：$\text{转债价} + \text{转股溢价率} \times 100$，越低越好 | `#/screener` |
| 资产与可转债 | `AAA ~ D` | Credit Rating | 债券主体/债项信用评级，筛选硬过滤要求 `AA-`（rank $\ge 6$）及以上 | `#/screener` |
| 交易与回测 | `T+1` | Trade date + 1 day | A 股交收制度：当日买入份额当日不可卖出（含触发止损时的清仓限制） | `#/grid`, `#/backtest` |
| 交易与回测 | `OHLC` | Open, High, Low, Close | K 线四价（开盘、最高、最低、收盘），5m 回测据此近似条内价格路径 | `#/backtest`, `#/ops` |
| 交易与回测 | `Tick` / `Lot` | Tick Size / Trading Lot | 最小变动价位（股 0.01 / ETF·CB 0.001）/ 每手最小交易单位（股·ETF 100 / CB 10） | `#/screener`, `#/grid` |
| 交易与回测 | `qfq` / `none` | 前复权 / 不复权 | 行情复权口径：股票与 ETF 用前复权（`adjustflag=2`），可转债用不复权 | `#/backtest`, `#/ops` |
| 交易与回测 | `k` | Grid Step Multiplier | 网格密度系数，决定格距基准 $k \times \text{ATR\%}$ | `#/grid`, `#/backtest` |
| 交易与回测 | `IS` / `OOS` | In-Sample / Out-of-Sample | 样本内（选参训练段，默认 70%）/ 样本外（检验泛化段，默认 30%，最少 30 天） | `#/backtest`, `#/grid` |
| 交易与回测 | `Blind Test` (`final_blind_days`) | 最终盲测 | 预留最后 63 个交易日完全隔离参数选择，只评估一次锁定参数 | `#/backtest`, `#/grid` |
| 交易与回测 | `TPE` | Tree-structured Parzen Estimator | 树结构 Parzen 估计器（`optuna` 贝叶斯超参搜索，加速参数寻优） | `#/backtest`, `#/grid` |
| 交易与回测 | `plateau_score` | 参数高原稳健分 | 跨窗口 OOS 聚合得分 $\text{mean} - \text{stdev}$（回撤取负），奖励稳定连片区 | `#/backtest`, `#/grid` |
| 交易与回测 | `Sharpe` | Sharpe Ratio | 夏普比率：日均收益 / 日收益标准差 $\times \sqrt{243}$，衡量单位总波动超额回报 | `#/backtest` |
| 交易与回测 | `Sortino` | Sortino Ratio | 索提诺比率：只将下行亏损纳入风险分母的风险调整收益 | `#/backtest` |
| 交易与回测 | `Calmar` | Calmar Ratio | 卡玛比率：总年化收益 / 最大回撤，衡量收益与极端回撤的性价比 | `#/backtest` |
| 交易与回测 | `MDD` (`max_drawdown_pct`) | Maximum Drawdown | 最大回撤：净值从历史峰值回落到谷底的最大幅度百分比 | `#/backtest`, `#/grid` |
| 交易与回测 | `PF` (`profit_factor`) | Profit Factor | 盈亏比：总盈利 / 总亏损（无亏损平仓时为 `null`） | `#/backtest` |
| 交易与回测 | `exposure_pct` | Capital Exposure | 资金持仓暴露比例：最大持仓成本 / 初始总资金 | `#/backtest` |
| 组合与重叠 | `Σmin` (`sigma_min`) | Sum of Minimum Weights | 指数 A/B 归一化成分权重逐股取小之和，衡量真实底层持仓重合度 | `#/overlap` |
| 组合与重叠 | `C_w` (`cw_a_b`) | Weight Coverage | 权重双向覆盖率：交集成分在指数 A（或 B）中所占权重之和 | `#/overlap` |
| 组合与重叠 | `Jaccard` | Jaccard Similarity Coefficient | 杰卡德相似系数：$|A \cap B| / |A \cup B|$，基于成分股数量的集合相似度 | `#/overlap` |
| 组合与重叠 | `suppressed: small_n` | Small-Sample Suppression | 小样本抑制：交集或差集仅含 1~2 只股票时置 `null`，防止反推个股权重 | `#/overlap` |
| 主力追踪 | `NAV` / `ΔS` | Net Asset Value / Delta Shares | 基金单位净值 / ETF 当日相对前一日定稿份额变化量 | `#/track` |
| 主力追踪 | `MAD` | Median Absolute Deviation | 中位数绝对偏差，鲁棒尺度估计 $\text{median}(|r - \text{median}|)$，乘 `1.4826` 对齐正态标准差 | `#/track` |
| 主力追踪 | `z-score` | Robust Standardized Score | 鲁棒标准化偏离度 $(r - \text{median}_{60}) / (1.4826 \times \text{MAD}_{60})$ | `#/track` |
| 主力追踪 | `P99` | 99th Percentile | 近 250 合格日（冷启动 40~249 日用 `0.027`）绝对变动幅度第 99 百分位 | `#/track` |
| 主力追踪 | `L1` / `L2` | Level 1 / Level 2 Inference | 单只 ETF 异常放量弱推断（`L1`）/ 同指数组联动或组级异常放量中推断（`L2`） | `#/track`, `#/overview` |
| 主力追踪 | `QFII` | Qualified Foreign Institutional Investor | 合格境外机构投资者，归入「机构席位 / 公募」主力口径 | `#/track` |
| 系统与运维 | `API` / `JSON` | Application Programming Interface | 前后端 `/api/v1/*` 统一 JSON 信封 `{ok, data, meta}` 或 `{ok: false, error}` | `#/ops` |
| 系统与运维 | `CSRF` (`X-CSRF-Token`) | Cross-Site Request Forgery | 跨站请求伪造防护令牌，所有写操作（触发同步/备份/推送）必填 | `#/ops` |
| 系统与运维 | `SQLite` / `WAL` | Write-Ahead Logging | 嵌入式关系数据库及预写日志模式；5m 回测缓存严格 `mode=ro` 只读隔离 | `#/ops`, `#/backtest` |
| 系统与运维 | `TTL` | Time To Live | 行情/K 线/筛选结果的内存缓存有效期（秒） | `#/ops` |
| 系统与运维 | `RPS` / `429` / `Retry-After` | Requests Per Second / Too Many Requests | nginx 入口限流 `10r/s`、`burst=30`、`limit_conn 20`；超限返回 HTTP 429 并触发退避重试 | `#/ops`, `#/backtest` |
| 系统与运维 | `SSRF` | Server-Side Request Forgery | 服务端请求伪造防护，周报 Webhook 强制 HTTPS 且拒绝内网/本机/云元数据 IP | `#/ops` |
| 系统与运维 | `KPI` / `CSV` | Key Performance Indicator / Comma-Separated Values | 关键指标卡片 / 筛选结果表格导出的逗号分隔文本格式 | `#/overview`, `#/screener` |
| 系统与运维 | `BaoStock / fuyao / iFinD / csindex` | External Data Providers | 仓库接入的四类外部行情/指数权重源（`tencent` 为默认免费日 K/报价源） | `#/ops`, `#/overview` |
| 量化研究 | `策略假设` (`hypothesis`) | Hypothesis | 交易规则背后的经济学、市场微观结构或行为金融学逻辑 | `#/wiki`, `#/screener` |
| 量化研究 | `标的池` (`universe`) | Universe | 策略允许筛选与交易的证券集合（成分股 / 高流动性 ETF / 合规转债） | `#/wiki`, `#/screener` |
| 量化研究 | `T+0 品种` (`t-plus-0`) | T+0 Intraday | 支持当日买入当日卖出的场内品种（可转债、跨境 ETF、商品/债券/货币 ETF） | `#/wiki`, `#/grid` |
| 量化研究 | `底仓做 T` (`core-position-swing`) | Core-Position Swing | 持有 T+1 底仓并利用昨日可用份额配合日内波动高抛低吸摊低成本 | `#/wiki`, `#/grid` |
| 量化研究 | `幸存者偏差` (`survivorship-bias`) | Survivorship Bias | 仅用当前存续标的回测历史、遗漏退市或调出标的导致的收益高估偏差 | `#/wiki`, `#/screener` |
| 量化研究 | `基线模型` (`baseline`) | Baseline | 用于横向对照的最简原始策略版本（如固定等比网格），衡量改动真实增量 | `#/wiki`, `#/backtest` |
| 量化研究 | `业绩基准` (`benchmark`) | Benchmark | 衡量策略风险调整价值的参照对象（如买入持有或宽基指数） | `#/wiki`, `#/backtest` |
| 量化研究 | `显性交易成本` (`explicit-costs`) | Explicit Costs | 账单明确扣除的买卖佣金、过户费及股票卖出端印花税 | `#/wiki`, `#/grid` |
| 量化研究 | `回测` (`backtest`) | Backtest | 在历史行情上按撮合与成本规则模拟策略执行以评估收益与回撤 | `#/wiki`, `#/backtest` |
| 量化研究 | `滚动前推检验` (`walk-forward`) | Walk-Forward Analysis | 按时间滚动切分多组 IS→OOS 窗口，验证策略跨周期适应性 | `#/wiki`, `#/backtest` |
| 量化研究 | `消融实验` (`ablation-study`) | Ablation Study | 控制变量法：每次仅增删单个模块或因子，量化其边际收益与回撤贡献 | `#/wiki`, `#/backtest` |
| 量化研究 | `过拟合` (`overfitting`) | Overfitting | 参数或分支过度拟合历史随机噪声，导致样本外表现显著恶化 | `#/wiki`, `#/backtest` |
| 量化研究 | `数据窥探偏差` (`data-snooping`) | Data Snooping Bias | 同一数据集反复暴力穷举只挑最优结果、将运气误判为实力的偏差 | `#/wiki`, `#/backtest` |
| 量化研究 | `CAGR` (`cagr`) | Compound Annual Growth Rate | 复合年化增长率：按交易日基准将多期复利收益折算为年均复利增速 | `#/wiki`, `#/backtest` |
| 量化研究 | `水下修复期` (`recovery-duration`) | Drawdown Recovery Duration | 净值从历史峰值回落至重新创出历史新高所经历的交易日数 | `#/wiki`, `#/backtest` |
| 量化研究 | `胜率与单笔盈亏比` (`win-rate-payoff`) | Win Rate & Payoff Ratio | 盈利平仓次数占比与平均单笔盈利/亏损比值，共同决定单笔期望 | `#/wiki`, `#/backtest` |
| 量化研究 | `Alpha 与 Beta` (`alpha-beta`) | Alpha & Beta | Beta 为随基准波动的系统性暴露，Alpha 为剥离 Beta 后的纯超额收益 | `#/wiki`, `#/backtest` |
| 量化研究 | `信息比率 IR` (`information-ratio`) | Information Ratio | 年化超额收益除以跟踪误差，衡量稳定跑赢基准的效率 | `#/wiki`, `#/backtest` |
| 量化研究 | `佣金占毛利比` (`fee-to-gross-profit`) | Fee / Gross Profit | 总交易税费占已实现毛盈利的百分比，用于体检摩擦耗损 | `#/wiki`, `#/grid` |
| 量化研究 | `行情状态归因` (`regime-attribution`) | Regime Attribution | 按牛市、震荡、熊市或波动状态拆段统计表现，识别舒适区与天敌环境 | `#/wiki`, `#/backtest` |
| 量化研究 | `仿真 / 模拟盘` (`paper-trading`) | Paper Trading | 接入实时行情但使用虚拟资金撮合的准实盘演练阶段 | `#/wiki`, `#/ops` |
| 量化研究 | `实盘回测对齐` (`reconciliation`) | Reconciliation | 将实盘/仿真成交记录与同期重跑回测逐笔比对的日常审计流程 | `#/wiki`, `#/ops` |
| 量化研究 | `风控熔断` (`kill-switch`) | Kill Switch | 触发极端回撤或仓位上限后自动停开新仓或减仓的风控硬闸门 | `#/wiki`, `#/ops` |

---

## 4. 验收标准（供 `tests/test_wiki_page.py` 与 QA 核对）

1. `frontend/src/components/layout/AppShell.tsx` 的 `SECONDARY_NAV_ITEMS` 注册 `path: '/wiki'`（「网格百科」），且 `frontend/src/App.tsx` 注册 `path="/wiki"` 与 `ROUTE_TITLES.wiki`；构建产物已同步至 `src/finhub/web/`。
2. `WikiPage.tsx` 与 `wikiData.js` 零外链 URL、零 CDN、零运行时 API / `fetch` 请求、零敏感信息（通过 `tests/test_web_assets.py` 与 `tests/test_wiki_page.py` 全部静态守卫）。
3. 页面完整渲染 6 大逻辑章节、至少 3 幅内置 `<svg>` 原理简图、所有核心维度指标与公式、以及 102 个专有名词/缩写词典（支持搜索框、量化研究等模块筛选交互，以及 `#/wiki?term=...` / `?section=...` 定位）。
4. `USER_GUIDE.md` 第 2 节导航表同步包含 `网格百科 (#/wiki)`；`docs/technical/ARCHITECTURE.md` 与 `docs/technical/TECH-ARCHITECTURE.md` 同步更新路由与模块说明。
