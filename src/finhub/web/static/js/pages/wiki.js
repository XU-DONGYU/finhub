/**
 * #/wiki 网格百科：按实盘决策顺序组织的纯前端知识页。
 *
 * 页面只读本地常量，不请求 API；正文公式与阈值以 docs/product/WIKI_SPEC.md
 * 为唯一事实来源，术语表同时作为全站缩写检索入口。所有交互使用
 * addEventListener 事件委托，支持 #/wiki?term=<id> 与 #/wiki?section=<id>。
 */

import { esc } from '../format.js';

const CATEGORIES = [
  { key: 'all', label: '全部' },
  { key: 'screen', label: '网格筛选' },
  { key: 'build', label: '网格构建' },
  { key: 'backtest', label: '5分钟回测' },
  { key: 'overlap', label: 'ETF重叠' },
  { key: 'track', label: '主力追踪' },
  { key: 'ops', label: '运维与风控' },
];

const GLOSSARY = [
  {
    id: 'adf', term: 'ADF / ADF p', en: 'Augmented Dickey-Fuller Test', cat: 'screen',
    zh: '增广迪基-福勒单位根检验：p < 0.05 拒绝单位根，越低越具均值回归特征。',
    pages: ['#/screener', '#/grid'], formula: 'τ = b / se(b)，maxlag=5，窗口近 250 日 lnP。',
    aliases: 'adf_tau adf_p adf_p_resid',
  },
  {
    id: 'aic', term: 'AIC', en: 'Akaike Information Criterion', cat: 'screen',
    zh: '赤池信息准则，用于 ADF 回归自动选择滞后阶数，避免主观指定 lag。',
    pages: ['#/screener'], formula: 'AIC = 2k − 2ln(L)，在 maxlag=5 内取最小。',
    aliases: 'akaike',
  },
  {
    id: 'hurst', term: 'Hurst', en: 'Hurst Exponent', cat: 'screen',
    zh: '赫斯特指数：约 0.5 为随机游走，低于 0.45 反持续（利于网格），高于 0.55 偏趋势。',
    pages: ['#/screener', '#/grid'], formula: 'H = 0.5 + (H_raw − mean(H_rw))，200 次随机游走校正。',
    aliases: 'hurst exponent 赫斯特',
  },
  {
    id: 'rs-rw', term: 'R/S / RW', en: 'Rescaled Range / Random Walk', cat: 'screen',
    zh: '重标极差法 / 随机游走；系统用 200 次 RW 模拟对简化 Hurst 做偏差校正。',
    pages: ['#/screener'], formula: 'τ(lag) = std(lnP(t+lag) − lnP(t), ddof=1)。',
    aliases: 'rescaled range random walk',
  },
  {
    id: 'ou-half-life', term: 'OU / Half-Life', en: 'Ornstein-Uhlenbeck Process', cat: 'screen',
    zh: 'OU 均值回归过程；半衰期表示偏离中枢后回到一半距离所需交易日数。',
    pages: ['#/screener', '#/grid'], formula: 'ΔlnP = a + b·lnP(−1)，θ = −b，T½ = ln2 / θ。',
    aliases: 'half_life half-life ou 半衰期 ar1_b',
  },
  {
    id: 'ar1', term: 'AR(1) / ar1_b', en: 'First-Order Autoregressive', cat: 'screen',
    zh: '一阶自回归模型；硬过滤要求回归系数 b < 0，否则视为没有回归倾向。',
    pages: ['#/screener'], formula: 'Δy(t) = a + b·y(t−1) + ε(t)。',
    aliases: 'ar1_b autoregressive',
  },
  {
    id: 'hv', term: 'HV / vol_ann', en: 'Historical Volatility', cat: 'screen',
    zh: '历史年化波动率：近 250 日对数收益标准差 × √242；股票下限 10%，ETF 下限 6%。',
    pages: ['#/screener', '#/grid'], formula: 'HV = std(ln(Ct/Ct−1), ddof=1) × √242。',
    aliases: 'vol_ann volatility 年化波动率',
  },
  {
    id: 'atr', term: 'ATR / ATR(14)%', en: 'Average True Range', cat: 'screen',
    zh: 'Wilder 14 日平均真实波幅，包含跳空缺口；ATR% 是格距 k×ATR% 的核心基准。',
    pages: ['#/screener', '#/grid', '#/backtest'], formula: 'S(t) = S(t−1) + (TR(t) − S(t−1)) / 14；ATR% = ATR14 / Close。',
    aliases: 'atr_p atr_pct average true range',
  },
  {
    id: 'tr', term: 'TR', en: 'True Range', cat: 'screen',
    zh: '真实波幅：当日高低差、与前收跳空绝对差三者中的最大值。',
    pages: ['#/screener', '#/grid'], formula: 'TR = max(H−L, |H−Cprev|, |L−Cprev|)。',
    aliases: 'true range',
  },
  {
    id: 'adx', term: 'ADX / DMI', en: 'Average Directional Index / Directional Movement Index', cat: 'screen',
    zh: 'Wilder 趋向指标；ADX 只测趋势强度不含方向，低于 20~25 视为震荡，高于 30 为强趋势。',
    pages: ['#/screener', '#/grid'], formula: 'DX = 100 × |+DI − (−DI)| / (+DI + −DI)，再作 14 日 Wilder 平滑。',
    aliases: 'adx dmi',
  },
  {
    id: 'di-dx', term: '+DI / −DI / DX', en: 'Directional Indicator / Directional Index', cat: 'screen',
    zh: '上升/下降方向指标与动向值，经两次 Wilder 平滑后生成 ADX。',
    pages: ['#/screener'], formula: '+DM 与 −DM 分别累加，除以 ATR 得到 +DI / −DI。',
    aliases: 'plus di minus di dx',
  },
  {
    id: 'ema-ma', term: 'EMA / MA', en: 'Exponential / Simple Moving Average', cat: 'screen',
    zh: '指数移动平均（权重 2/(N+1)）与简单移动平均；用于去趋势残差与通道中轴。',
    pages: ['#/grid', '#/screener'], formula: 'EMA(t) = α·P(t) + (1−α)·EMA(t−1)，α = 2/(N+1)。',
    aliases: 'ema ma moving average',
  },
  {
    id: 'boll', term: 'BOLL', en: 'Bollinger Bands', cat: 'build',
    zh: '布林带（20 日均线 ± 2σ）；带宽与 %b 用于判断价格相对通道位置。',
    pages: ['#/grid'], formula: 'mid = MA20，上/下轨 = mid ± 2σ_pop；bandwidth% = 4σ / mid。',
    aliases: 'bollinger boll bandwidth_pct',
  },
  {
    id: 'keltner', term: 'Keltner', en: 'Keltner Channel', cat: 'build',
    zh: '肯特纳通道 EMA20 ± 2×ATR14；与布林带对比判定 TTM Squeeze。',
    pages: ['#/grid'], formula: '上/下轨 = EMA20 ± 2 × ATR14。',
    aliases: 'keltner channel 肯特纳',
  },
  {
    id: 'ttm-squeeze', term: 'TTM Squeeze', en: 'Trade The Market Squeeze', cat: 'build',
    zh: '波动率极度挤压信号：布林上下轨完全落入肯特纳内部，或带宽历史分位 ≤ 10%，属于开网禁区。',
    pages: ['#/grid'], formula: 'BOLL(upper) < Keltner(upper) 且 BOLL(lower) > Keltner(lower)，或带宽分位 ≤ 10%。',
    aliases: 'squeeze ttm 挤压',
  },
  {
    id: 'vol-of-vol', term: 'vol_of_vol', en: 'Volatility of Volatility', cat: 'build',
    zh: '波动率的波动率：滚动 20 日收益标准差序列再求标准差并年化，衡量震荡转单边风险。',
    pages: ['#/grid'], formula: 'std(σ20) × √243 × 100%。',
    aliases: 'vol of vol 波动率方差',
  },
  {
    id: 'ch-width-slope', term: 'ch_width / slope_ann', en: 'Channel Width / Annualized Slope', cat: 'screen',
    zh: '250 日分位通道宽度与对数价格线性回归年化斜率；宽度理想 15%~50%，斜率绝对值小于 10%。',
    pages: ['#/screener', '#/grid'], formula: 'ch_width = (P80 − P20) / P50；slope_ann = 斜率 × 242。',
    aliases: 'ch_width slope_ann 通道宽度 趋势斜率',
  },
  {
    id: 'percentiles', term: 'P15 / P20 / P50 / P80 / P85', en: 'Price Percentiles', cat: 'screen',
    zh: '近 250 日价格分位：P15/P85 用于 pct_250 区间，P20/P80 用于通道宽度与箱体位置，P50 为中轴。',
    pages: ['#/screener', '#/grid'], formula: '按升序取对应分位，P50 即中位数。',
    aliases: 'p15 p20 p50 p80 p85 percentile 分位',
  },
  {
    id: 'st', term: 'ST', en: 'Special Treatment', cat: 'screen',
    zh: '沪深交易所特别处理风险警示股票，涨跌幅通常 5%；筛选硬过滤一票否决。',
    pages: ['#/screener'], formula: '名称含 ST 或退市整理即拒绝。',
    aliases: 'special treatment 退市',
  },
  {
    id: 'etf', term: 'ETF / US ETF', en: 'Exchange-Traded Fund', cat: 'screen',
    zh: '场内交易型开放式指数基金；A 股 ETF 免印花税、过户费为 0，美股 ETF 无涨跌停限制。',
    pages: ['#/screener', '#/grid'], formula: 'A 股 ETF 上市 ≥ 365 天、日均成交额 ≥ 1 亿元、HV ≥ 6%。',
    aliases: 'etf us_etf 场内基金',
  },
  {
    id: 'cb', term: 'CB', en: 'Convertible Bond', cat: 'screen',
    zh: '可转债：10 张为一手、T+0、无印花税；建网同时看转股溢价、纯债底与强赎进度。',
    pages: ['#/screener', '#/grid'], formula: '价格 95~125 元、双低值越低越好、评级 AA- 及以上。',
    aliases: 'convertible bond 可转债',
  },
  {
    id: 'ytm', term: 'YTM', en: 'Yield to Maturity', cat: 'screen',
    zh: '可转债税后到期收益率；按信用等级对应贴现率折现，票息税率 20%，硬过滤要求 > −3%。',
    pages: ['#/screener'], formula: '税后现金流折现值 = 转债价，反解贴现率。',
    aliases: 'yield to maturity 到期收益率',
  },
  {
    id: 'double-low', term: '双低 / double_low', en: 'Double Low', cat: 'screen',
    zh: '可转债性价比指标：转债价 + 转股溢价率 × 100，池内越低越好，不直接作为硬过滤。',
    pages: ['#/screener'], formula: 'DoubleLow = P_cb + premium_rate × 100。',
    aliases: 'double_low 双低值',
  },
  {
    id: 'credit-rating', term: 'AAA ~ D', en: 'Credit Rating', cat: 'screen',
    zh: '债券主体/债项信用评级；筛选要求 AA-（rank ≥ 6）及以上，越低债底保护越薄。',
    pages: ['#/screener'], formula: 'AAA 3.0% ~ BBB- 11.0% 的贴现率阶梯用于 YTM。',
    aliases: 'rating rating_rank 信用评级',
  },
  {
    id: 'range-score', term: 'range_score', en: 'Range Score', cat: 'screen',
    zh: '区间得分：落在理想区间得 1 分，偏离后按区间跨度线性衰减到 0。',
    pages: ['#/screener'], formula: 'span = hi − lo；偏离距离 / span 从 1 线性减到 0。',
    aliases: 'range score 区间得分',
  },
  {
    id: 'grade', term: 'A / B / C 级', en: 'Score Grade', cat: 'screen',
    zh: '综合分 100 × Σ(wᵢ × Sᵢ)；A ≥ 72 分、B ≥ 55 分，其余 C 级。只是池内相对排序，不是绝对好坏。',
    pages: ['#/screener'], formula: 'Score = 100 × Σ wᵢ·S(dim,i)。',
    aliases: 'grade 评分 分级',
  },
  {
    id: 'avg-amount', term: 'avg_amount', en: 'Average Daily Turnover', cat: 'screen',
    zh: '近 20 日均成交额；A 股 ≥ 5000 万、ETF ≥ 1 亿、美股 ETF ≥ 500 万美元、可转债 ≥ 1000 万。',
    pages: ['#/screener'], formula: 'mean(成交额, 20 日)。',
    aliases: 'amount_min20 成交额 流动性',
  },
  {
    id: 'turnover', term: 'turnover', en: 'Turnover Rate', cat: 'screen',
    zh: '换手率 = 成交量 / 流通股本；ETF 理想中枢 1.5%，A 股 3.0%。',
    pages: ['#/screener'], formula: '成交量 ÷ 流通股本。',
    aliases: '换手率',
  },
  {
    id: 'limit-ratio', term: 'limit_ratio', en: 'Limit-Hit Ratio', cat: 'screen',
    zh: '近 250 日涨跌停天数占比；A 股/ETF 硬过滤 ≤ 2%，美股无涨跌停限制。',
    pages: ['#/screener'], formula: '|r| ≥ 板块涨跌停阈值 − 0.3% 的天数 / 250。',
    aliases: '涨跌停占比',
  },
  {
    id: 'suspend-ratio', term: 'suspend_ratio', en: 'Suspension Ratio', cat: 'screen',
    zh: '近 250 个交易日历中缺失日占比；A 股/ETF 硬过滤 ≤ 1%，美股 ≤ 2%。',
    pages: ['#/screener'], formula: '缺失交易日数 / 250。',
    aliases: '停牌占比',
  },
  {
    id: 'min-listing', term: 'min_listing_days', en: 'Minimum Listing Days', cat: 'screen',
    zh: '上市天数硬门槛：A 股 730 天（2 年），ETF/美股 ETF 365 天（1 年）；详情文案按 365 天/年动态换算，避免固定写死 2 年。',
    pages: ['#/screener'], formula: '上市天数 = 今天 − listing_date；365 → 1 年，730 → 2 年。',
    aliases: '上市天数 上市满期 listing_date',
  },
  {
    id: 'min-history', term: 'min_history_days', en: 'Minimum History Samples', cat: 'screen',
    zh: '历史样本硬门槛：A 股至少 500 个交易日，ETF/美股 ETF 至少 400 个交易日。',
    pages: ['#/screener'], formula: 'n_days ≥ min_history_days。',
    aliases: '历史样本',
  },
  {
    id: 'pos-score', term: 'pos_score', en: 'Box Position Score', cat: 'screen',
    zh: '箱体位置分：pos_ratio ≤ 0.65 不扣分，高于 P80 后追高风险线性衰减。',
    pages: ['#/screener'], formula: 'pos_ratio = (C − P20) / (P80 − P20)。',
    aliases: 'pos_ratio 箱体位置',
  },
  {
    id: 'crossings', term: 'crossings', en: 'Median Crossings', cat: 'screen',
    zh: '近 250 日收盘价相对中位数 P50 的上下穿越次数；次数越多往复越充分。',
    pages: ['#/screener'], formula: '符号翻转次数；打分 clamp(crossings / 10, 0, 1)。',
    aliases: '穿越次数',
  },
  {
    id: 'liquidity-rating', term: '流动性五档', en: 'Liquidity Rating', cat: 'screen',
    zh: '按买卖价差与成交额划分的五档流动性评级，用于提示滑点与成交难度。',
    pages: ['#/screener', '#/grid'], formula: '价差越窄、成交额越大，评级越高。',
    aliases: 'liquidity 价差',
  },
  {
    id: 'fit-score', term: 'fit_score', en: 'Grid Fit Score', cat: 'build',
    zh: '网格拟合适配分（5~95），综合波动、回归、趋势与流动性给出适合网格的程度。',
    pages: ['#/grid'], formula: '各维度加权映射到 5~95 分。',
    aliases: '适配分 拟合',
  },
  {
    id: 'min-fee', term: '最低佣金 / min_fee', en: 'Minimum Commission', cat: 'build',
    zh: '单笔佣金下限：股票前端默认 5 元，ETF/可转债前端智能默认 1 元，后端 API 默认 5 元。单格金额 × 费率不足时会被最低佣金放大实际费率。',
    pages: ['#/grid', '#/backtest'], formula: '佣金 = max(成交额 × fee%, min_fee)。',
    aliases: 'min_fee 最低佣金 佣金',
  },
  {
    id: 'fee-pct', term: 'fee_pct', en: 'Commission Rate', cat: 'build',
    zh: '单边佣金率，前端默认 0.025%（万 2.5）；与最低佣金共同决定真实交易成本。',
    pages: ['#/grid'], formula: '单边佣金 = max(金额 × fee_pct / 100, min_fee)。',
    aliases: '佣金率 单边佣金',
  },
  {
    id: 'stamp-tax', term: '印花税', en: 'Stamp Duty', cat: 'build',
    zh: '仅卖出收取 0.05%；ETF 与可转债为 0，做 ETF 时须手动改为 0。',
    pages: ['#/grid', '#/backtest'], formula: '卖出金额 × 0.05%。',
    aliases: 'stamp duty tax',
  },
  {
    id: 'transfer-fee', term: '过户费', en: 'Transfer Fee', cat: 'build',
    zh: '沪深股票每边 0.001%，买入卖出各计一次；ETF 与可转债为 0。',
    pages: ['#/grid', '#/backtest'], formula: '成交金额 × 0.001% × 2（往返）。',
    aliases: 'transfer fee',
  },
  {
    id: 'slippage', term: 'slippage', en: 'Slippage', cat: 'build',
    zh: '滑点率，用于模拟下单冲击与盘口价差；往返成本中按双边计入。',
    pages: ['#/grid', '#/backtest'], formula: '买入价上浮、卖出价下压，gap 下限包含 2×slippage。',
    aliases: '滑点',
  },
  {
    id: 'band-mode', term: 'band_mode', en: 'Band Mode', cat: 'build',
    zh: '自动区间算法：pct_250（页面默认推荐）、median_atr、60d_hl（API 默认）。脚本直调 API 时应显式传 band_mode，避免与页面默认不一致。',
    pages: ['#/grid', '#/backtest'], formula: 'pct_250 / median_atr / 60d_hl 三选一。',
    aliases: '区间算法 自动区间',
  },
  {
    id: 'pct-250', term: 'pct_250', en: '250-Day Percentile Band', cat: 'build',
    zh: '近 250 日分位箱体：P15~P85 ± 0.5ATR，抗单日插针，贴合近 1 年核心震荡区间。',
    pages: ['#/grid'], formula: 'lower = max(P15 − 0.5ATR, 0.90P15)；upper = P85 + 0.5ATR。',
    aliases: '250 日分位箱体',
  },
  {
    id: 'median-atr', term: 'median_atr', en: 'Median ± 3 ATR Band', cat: 'build',
    zh: '60 日中位数 ± 3×ATR，区间宽度随当前波动率自适应。',
    pages: ['#/grid'], formula: 'lower = max(med60 − 3ATR, 0.70med60)；upper = med60 + 3ATR。',
    aliases: '中位数 atr 区间',
  },
  {
    id: '60d-hl', term: '60d_hl', en: '60-Day High/Low Band', cat: 'build',
    zh: '近 60 日高低极值内缩 2%；是后端 API 省略 band_mode 时的默认值。',
    pages: ['#/grid'], formula: 'lower = low60 × 1.02；upper = high60 × 0.98。',
    aliases: '60 日高低 高低极值',
  },
  {
    id: 'gap-k', term: 'gap / k', en: 'Grid Gap / Step Multiplier', cat: 'build',
    zh: '格距 gap 由 k×ATR% 决定，并受往返成本 + 2×滑点 + 0.15% 下限与 8% 上限保护。',
    pages: ['#/grid', '#/backtest'], formula: 'gap = min(8%, max(k × ATR%, 往返成本% + 2×slippage% + 0.15%))。',
    aliases: '格距 网格密度 k 值',
  },
  {
    id: 'anchor-price', term: 'anchor_price', en: 'Grid Anchor Price', cat: 'build',
    zh: '锚定价通常取测试窗前最后收盘价；若高于 upper / 低于 lower 会自动向外扩展区间。',
    pages: ['#/grid'], formula: 'anchor > upper 时 upper = anchor × 1.04；反向同理。',
    aliases: '锚定价 基准价',
  },
  {
    id: 'snap-tick', term: 'snap_tick', en: 'Tick Snapping', cat: 'build',
    zh: '把理论档位对齐到最小变动价位：股票 0.01 元，ETF/可转债 0.001 元。',
    pages: ['#/grid'], formula: 'round(price / tick) × tick。',
    aliases: '最小变动价位',
  },
  {
    id: 'upper-lower', term: 'upper / lower', en: 'Grid Upper / Lower Bound', cat: 'build',
    zh: '网格区间上下限；窄区间（upper/lower − 1 < 15%）会回退到 med60 ± 8%。',
    pages: ['#/grid'], formula: '窄区间保护：[0.92med60, 1.08med60]。',
    aliases: '网格上下限 区间',
  },
  {
    id: 'stop-loss', term: 'stop_loss_pct / stop_price', en: 'Stop Loss', cat: 'build',
    zh: '破网止损：仅向下破网触发，0 表示关闭；触发后按规则清仓。',
    pages: ['#/grid', '#/backtest'], formula: 'stop_price = lower × (1 − stop_loss_pct%)。',
    aliases: '止损 破网',
  },
  {
    id: 'lot-size', term: 'lot_size / 1 手', en: 'Trading Lot', cat: 'build',
    zh: '每手最小交易单位：股票与 ETF 100 股，可转债 10 张；5 分钟回测与网格资金测算都依赖该口径。',
    pages: ['#/grid', '#/backtest'], formula: 'A 股/ETF lot_size=100；可转债 lot_size=10。',
    aliases: 'lot 手 100 股 10 张',
  },
  {
    id: 'capital-constrained', term: 'capital_constrained', en: 'Capital Constrained Grid', cat: 'build',
    zh: '资金不足一手时反推最大可买档位并标记资金受限，提示不要用不足一手的资金硬建网。',
    pages: ['#/grid'], formula: '可买档位 = min(理论档位, floor(可用资金 / 单格金额))。',
    aliases: '资金受限 资金约束',
  },
  {
    id: 'base-position', term: 'base_position', en: 'Base Position', cat: 'build',
    zh: '建网时先持有的底仓比例；上方待卖、下方待买，底仓过重会放大单边下跌风险。',
    pages: ['#/grid'], formula: '默认按资产类型与区间位置给出，可手动调整。',
    aliases: '底仓 底仓格数',
  },
  {
    id: 'round-trip-cost', term: 'round_trip_cost', en: 'Round-Trip Cost', cat: 'build',
    zh: '买卖一个来回的佣金、印花税、过户费与双边滑点合计；是格距下限的核心输入。',
    pages: ['#/grid', '#/backtest'], formula: '往返成本率 = (买佣 + 卖佣 + 印花税 + 双边过户费) / 金额 × 100%。',
    aliases: '往返成本 交易成本',
  },
  {
    id: 'tick-size', term: 'tick / Tick Size', en: 'Minimum Price Increment', cat: 'build',
    zh: '最小变动价位：股票 0.01 元，ETF 与可转债 0.001 元；档位生成后必须对齐。',
    pages: ['#/grid', '#/screener'], formula: '价格必须是 tick 的整数倍。',
    aliases: '最小变动价位 tick',
  },
  {
    id: 'auto-base', term: 'auto_base_from_price', en: 'Auto Base From Price', cat: 'build',
    zh: '按当前价在区间中的位置自动决定底仓格数；5 分钟回测与参数寻优应透传该开关。',
    pages: ['#/grid', '#/backtest'], formula: '价格越靠下，底仓比例越高；靠上则降低底仓。',
    aliases: '自动底仓',
  },
  {
    id: 'single-lot', term: 'single_lot', en: 'Single-Lot Mode', cat: 'build',
    zh: '每格固定 1 手测算模式；打开后按实际档位累加资金需求，不按总资金均分。',
    pages: ['#/grid'], formula: '总需求资金 = Σ(每档 1 手金额 + 费用)。',
    aliases: '单格一手',
  },
  {
    id: 'capital', term: 'capital / 总资金', en: 'Initial Capital', cat: 'build',
    zh: '回测初始资金；总收益率、年化、暴露度与资金约束都以它为分母。',
    pages: ['#/grid', '#/backtest'], formula: 'total_return_pct = net_profit / capital × 100%。',
    aliases: '初始资金 总资金',
  },
  {
    id: 't-plus-1', term: 'T+1', en: 'Trade Date + 1 Day', cat: 'backtest',
    zh: 'A 股交收制度：当日买入当日不可卖；破网止损当日也需顺延至次交易日开盘清仓。',
    pages: ['#/grid', '#/backtest'], formula: '按 trading_day 记录买入日，卖出日必须大于买入日。',
    aliases: 't_plus t+1',
  },
  {
    id: 'ohlc', term: 'OHLC', en: 'Open, High, Low, Close', cat: 'backtest',
    zh: 'K 线四价；5 分钟回测据此近似单根 bar 内的价格路径与触发顺序。',
    pages: ['#/backtest', '#/ops'], formula: '阳线按 open → low → high → close；阴线按 open → high → low → close。',
    aliases: '开高低收',
  },
  {
    id: 'bar-path', term: '5m 路径近似', en: 'Intrabar Path Assumption', cat: 'backtest',
    zh: '单根 5 分钟 bar 内无法知道逐笔顺序，按阳线/阴线推断先触低还是先触高；跳空穿越按开盘价成交。',
    pages: ['#/backtest'], formula: '阳线 open→low→high→close；阴线 open→high→low→close。',
    aliases: 'intrabar 路径',
  },
  {
    id: 'limit-locked', term: 'limit_locked_bars', en: 'Limit-Locked Bars', cat: 'backtest',
    zh: '一字板涨跌停且 high == low 时整根 bar 锁死不撮合，计入该计数。',
    pages: ['#/backtest'], formula: 'high == low 且相对前收涨跌幅达到板块阈值。',
    aliases: '一字板 锁死',
  },
  {
    id: 'price-limit', term: 'price_limit_pct', en: 'Price Limit Percentage', cat: 'backtest',
    zh: '涨跌停阈值；留空按板块推导（主板/普通 ETF 9.9%、创业板/科创板/科创 ETF/可转债 19.9%、北交所 29.9%），传 0 关闭。',
    pages: ['#/backtest'], formula: '按代码板块 resolve_price_limit()。',
    aliases: '涨跌停阈值 涨跌停',
  },
  {
    id: 'year-days', term: '242 vs 243', en: 'Annualization Trading Days', cat: 'backtest',
    zh: '筛选指标/HV/斜率按 242 个交易日年化；5 分钟回测年化指标与旧 sigma_annual_pct 按 243 个交易日。这是刻意保留的历史口径，跨页面比较时必须注记。',
    pages: ['#/screener', '#/grid', '#/backtest'], formula: 'HV × √242；回测夏普/年化 × √243 或 243/days。',
    aliases: '242 243 trading days 年化天数',
  },
  {
    id: 'total-return', term: 'total_return_pct', en: 'Total Return', cat: 'backtest',
    zh: '总收益率：净利润 / 初始资金；含已实现与未实现盈亏。',
    pages: ['#/backtest'], formula: 'net_profit / capital × 100%。',
    aliases: '总收益率',
  },
  {
    id: 'total-annual', term: 'total_annual_pct', en: 'Total Annualized Return', cat: 'backtest',
    zh: '总年化收益（复利口径）：按 243 个交易日折算，含短窗溢出保护。',
    pages: ['#/backtest'], formula: '((final/capital)^(243/days) − 1) × 100%。',
    aliases: '总年化 年化收益',
  },
  {
    id: 'realized-annual', term: 'realized_annual_pct', en: 'Realized Annualized Return', cat: 'backtest',
    zh: '已实现年化（单利线性口径），前端默认选参主指标；后端 PlateauRequest 默认仍为 total_return_pct。',
    pages: ['#/backtest'], formula: '(realized_pnl / capital × 100%) × (243 / days)。',
    aliases: '已实现年化',
  },
  {
    id: 'mdd', term: 'MDD / max_drawdown_pct', en: 'Maximum Drawdown', cat: 'backtest',
    zh: '最大回撤：权益曲线从历史峰值回落到谷底的最大百分比；越小越好。',
    pages: ['#/backtest', '#/grid'], formula: 'max(1 − equity(t) / peak(t))。',
    aliases: '最大回撤 max drawdown',
  },
  {
    id: 'sharpe', term: 'Sharpe', en: 'Sharpe Ratio', cat: 'backtest',
    zh: '夏普比率：日均收益 / 日收益标准差 × √243；当前为未减无风险利率的简化口径。',
    pages: ['#/backtest'], formula: 'mean(r_daily) / std(r_daily) × √243。',
    aliases: '夏普 夏普比率',
  },
  {
    id: 'sortino', term: 'Sortino', en: 'Sortino Ratio', cat: 'backtest',
    zh: '索提诺比率：只把下行波动纳入风险分母，避免上涨波动被误惩罚。',
    pages: ['#/backtest'], formula: 'mean(r) / sqrt(mean(min(0, r)²)) × √243。',
    aliases: '索提诺',
  },
  {
    id: 'calmar', term: 'Calmar', en: 'Calmar Ratio', cat: 'backtest',
    zh: '卡玛比率：总年化收益 / 最大回撤，衡量收益与极端回撤的性价比。',
    pages: ['#/backtest'], formula: 'total_annual_pct / max_drawdown_pct。',
    aliases: '卡玛',
  },
  {
    id: 'win-rate', term: 'win_rate_pct', en: 'Win Rate', cat: 'backtest',
    zh: '胜率：盈利平仓次数 / 总平仓次数；需与盈亏比一起看，不能单独作为好坏结论。',
    pages: ['#/backtest'], formula: 'win_count / trade_count × 100%。',
    aliases: '胜率',
  },
  {
    id: 'profit-factor', term: 'PF / profit_factor', en: 'Profit Factor', cat: 'backtest',
    zh: '盈亏比：总盈利 / 总亏损；没有亏损交易时返回 null，避免除零。',
    pages: ['#/backtest'], formula: 'gross_profit / gross_loss。',
    aliases: '盈亏比',
  },
  {
    id: 'exposure', term: 'exposure_pct', en: 'Capital Exposure', cat: 'backtest',
    zh: '资金持仓暴露比例：最大持仓成本 / 初始总资金，反映资金占用峰值。',
    pages: ['#/backtest'], formula: 'max_position_cost / capital × 100%。',
    aliases: '持仓暴露 资金暴露',
  },
  {
    id: 'is-oos', term: 'IS / OOS', en: 'In-Sample / Out-of-Sample', cat: 'backtest',
    zh: '样本内选参（默认 70%）与样本外检验（默认 30%，至少 30 天）；用于识别过拟合。',
    pages: ['#/backtest', '#/grid'], formula: 'window_days=126，70% IS，30% OOS，min_oos_days=30。',
    aliases: 'in sample out of sample 样本内 样本外',
  },
  {
    id: 'blind-test', term: 'Blind Test / final_blind_days', en: 'Final Blind Test', cat: 'backtest',
    zh: '预留最后 63 个交易日完全隔离参数选择，只评估一次锁定参数。',
    pages: ['#/backtest', '#/grid'], formula: 'final_blind_days=63，盲测段不参与任何选参。',
    aliases: '最终盲测 盲测',
  },
  {
    id: 'tpe', term: 'TPE', en: 'Tree-structured Parzen Estimator', cat: 'backtest',
    zh: '树结构 Parzen 估计器，optuna 的贝叶斯超参搜索；默认 n_trials=40、startup_trials=8、seed=42。',
    pages: ['#/backtest', '#/grid'], formula: '在离散 (k, stop_loss) 空间采样，缺 optuna 时退化为笛卡尔积。',
    aliases: 'optuna 贝叶斯 n_trials startup_trials seed',
  },
  {
    id: 'plateau-score', term: 'plateau_score', en: 'Plateau Robustness Score', cat: 'backtest',
    zh: '跨窗口 OOS 聚合得分 mean − stdev（回撤指标取负），奖励稳定连片区而非孤立最优点。',
    pages: ['#/backtest', '#/grid'], formula: 'score = mean − stdev；max_drawdown_pct 时取 −(mean + stdev)。',
    aliases: '参数高原 稳健分',
  },
  {
    id: 'optuna', term: 'optuna', en: 'Optimization Library', cat: 'backtest',
    zh: '可选依赖；缺失或 sampler=grid 时自动退化为确定性笛卡尔积穷举，保证离线可用。',
    pages: ['#/backtest'], formula: 'import optuna 失败 → fallback_reason=optuna_missing。',
    aliases: 'sampler grid fallback',
  },
  {
    id: 'no-lookahead', term: '无未来函数', en: 'No Look-Ahead Bias', cat: 'backtest',
    zh: '单次回测只用 start 之前日线建网；滚动高原每个窗口与盲测段都用各自开始日之前的日线，严禁使用未来数据。',
    pages: ['#/backtest', '#/grid'], formula: '建网数据截止日 < 窗口开始日。',
    aliases: 'lookahead 未来函数',
  },
  {
    id: 'sigma-min', term: 'Σmin / sigma_min', en: 'Sum of Minimum Weights', cat: 'overlap',
    zh: '两只指数归一化成分权重逐股取小之和，最贴近真实底层资产敞口重合度。',
    pages: ['#/overlap'], formula: 'Σmin = Σ min(wA(c), wB(c))。',
    aliases: 'sigma_min 权重重叠 重叠度',
  },
  {
    id: 'weight-coverage', term: 'Cw / cw_a_b', en: 'Weight Coverage', cat: 'overlap',
    zh: '权重双向覆盖率：交集成分在指数 A 或 B 中所占权重之和。',
    pages: ['#/overlap'], formula: 'Cw(A|B) = Σ wA(c)，c ∈ A ∩ B。',
    aliases: 'cw_a_b coverage 覆盖率',
  },
  {
    id: 'jaccard', term: 'Jaccard', en: 'Jaccard Similarity Coefficient', cat: 'overlap',
    zh: '杰卡德相似系数：基于成分股数量的集合相似度，与权重重叠互为补充。',
    pages: ['#/overlap'], formula: '|A ∩ B| / |A ∪ B|。',
    aliases: '杰卡德 相似度',
  },
  {
    id: 'small-n', term: 'suppressed: small_n', en: 'Small-Sample Suppression', cat: 'overlap',
    zh: '小样本抑制：交集或差集仅含 1~2 只股票时相关权重指标置 null，防止反推单只成分权重。',
    pages: ['#/overlap'], formula: '若 |I| 或 |onlyA| / |onlyB| ∈ {1,2}，权重指标为 null。',
    aliases: '小样本抑制',
  },
  {
    id: 'date-mismatch', term: 'date_mismatch', en: 'Weight Date Mismatch', cat: 'overlap',
    zh: '两只指数权重日期不一致时返回该状态，不强行混合不同月份的成分权重。',
    pages: ['#/overlap'], formula: 'dateA != dateB → status=date_mismatch。',
    aliases: '日期不一致',
  },
  {
    id: 'has-sync', term: 'has_sync', en: 'Overlap Sync Exists', cat: 'overlap',
    zh: '重叠页空态标志：false 表示尚未同步指数权重，应引导前往 #/ops；真实接口异常仍走错误态。',
    pages: ['#/overlap', '#/ops'], formula: '空库 200 返回 has_sync=false，而不是伪装成 404/503。',
    aliases: '空态 尚未同步',
  },
  {
    id: 'weight-date', term: 'weight_date', en: 'Index Weight Date', cat: 'overlap',
    zh: '指数成分权重所属月份/日期；用于确认重叠矩阵的数据新鲜度。',
    pages: ['#/overlap'], formula: '取最近一次月末权重快照日期。',
    aliases: '权重日期',
  },
  {
    id: 'nav-delta-shares', term: 'NAV / ΔS', en: 'Net Asset Value / Delta Shares', cat: 'track',
    zh: '基金单位净值与 ETF 当日相对前一日定稿份额变化量；用于估算一级市场净申赎。',
    pages: ['#/track'], formula: 'F(T) = ΔS(T) × NAV(T)；r(T) = ΔS(T) / S(T−1)。',
    aliases: '净值 份额变化 申赎',
  },
  {
    id: 'mad', term: 'MAD', en: 'Median Absolute Deviation', cat: 'track',
    zh: '中位数绝对偏差：鲁棒尺度估计，乘 1.4826 对齐正态标准差，避免极端值污染。',
    pages: ['#/track'], formula: 'MAD = median(|r − median(r)|) × 1.4826。',
    aliases: '中位数绝对偏差',
  },
  {
    id: 'z-score', term: 'z-score', en: 'Robust Standardized Score', cat: 'track',
    zh: '鲁棒标准化偏离度；合格日少于 40 不判定，MAD 为 0 不触发。',
    pages: ['#/track'], formula: 'z = (r − median60) / (1.4826 × MAD60)。',
    aliases: 'zscore 鲁棒标准化',
  },
  {
    id: 'p99', term: 'P99', en: '99th Percentile', cat: 'track',
    zh: '近 250 合格日绝对变动幅度第 99 百分位；40~249 日冷启动期使用阈值 0.027。',
    pages: ['#/track'], formula: '|r| ≥ P99 且 |z| ≥ 6 且 |F| ≥ 10 亿 → L1。',
    aliases: '99 百分位 冷启动',
  },
  {
    id: 'l1-l2', term: 'L1 / L2', en: 'Level 1 / Level 2 Inference', cat: 'track',
    zh: '单只 ETF 异常放量弱推断（L1）/ 同指数组联动或组级异常放量中推断（L2）。',
    pages: ['#/track', '#/overview'], formula: 'L2：同向 L1 ≥ 2 只，或组合格日 ≥ 60 且 |z_group| ≥ 6。',
    aliases: 'level 1 level 2 推断等级',
  },
  {
    id: 'qfii', term: 'QFII', en: 'Qualified Foreign Institutional Investor', cat: 'track',
    zh: '合格境外机构投资者，归入机构席位/公募主力口径观察。',
    pages: ['#/track'], formula: '与龙虎榜机构专用席位合并归因。',
    aliases: '合格境外机构投资者',
  },
  {
    id: 'dragon-tiger', term: '龙虎榜 / 机构席位', en: 'Dragon-Tiger List / Institutional Seats', cat: 'track',
    zh: '交易所披露的异常波动买卖席位；机构专用席位与营业部席位分别归入机构、游资口径。',
    pages: ['#/track', '#/ops'], formula: '按席位类型、买卖金额与上榜原因聚合。',
    aliases: 'dragon tiger 机构专用 营业部',
  },
  {
    id: 'hot-money', term: '活跃游资', en: 'Active Hot Money', cat: 'track',
    zh: '龙虎榜营业部席位中频繁上榜、偏好短线博弈的资金；与机构席位分开统计。',
    pages: ['#/track'], formula: '按营业部历史上榜频率与净买额识别。',
    aliases: '游资 营业部',
  },
  {
    id: 'national-team', term: '国家队 / 中央汇金系', en: 'National Team / Central Huijin', cat: 'track',
    zh: '核心宽基 ETF 出现 L1/L2 脉冲，或指数下跌 ≤ −1% 时逆势净申购 ≥ 3 亿的归因标签。',
    pages: ['#/track'], formula: '核心宽基 + 逆势净申购 ≥ 3 亿。',
    aliases: '汇金 护盘',
  },
  {
    id: 'api-json', term: 'API / JSON', en: 'Application Programming Interface', cat: 'ops',
    zh: '前后端 /api/v1/* 统一 JSON 信封：成功 {ok, data, meta}，失败 {ok:false, error}。',
    pages: ['#/ops'], formula: '错误码 DATA_UNAVAILABLE / INVALID_ARGUMENT / NOT_FOUND 等。',
    aliases: 'api json 信封',
  },
  {
    id: 'csrf', term: 'CSRF / X-CSRF-Token', en: 'Cross-Site Request Forgery', cat: 'ops',
    zh: '跨站请求伪造防护令牌；所有写操作（触发同步/备份/推送）必须携带。',
    pages: ['#/ops'], formula: '页面渲染下发 token，写请求头 X-CSRF-Token 校验。',
    aliases: 'csrf token 写操作',
  },
  {
    id: 'sqlite-wal', term: 'SQLite / WAL', en: 'Write-Ahead Logging', cat: 'ops',
    zh: '嵌入式关系数据库及预写日志模式；5 分钟回测缓存以 mode=ro 只读隔离，防止写入污染。',
    pages: ['#/ops', '#/backtest'], formula: 'PRAGMA journal_mode=WAL；5m 连接 mode=ro。',
    aliases: 'sqlite wal 预写日志',
  },
  {
    id: 'ttl', term: 'TTL', en: 'Time To Live', cat: 'ops',
    zh: '行情、K 线与筛选结果的内存缓存有效期（秒）；过期后按数据源链重新取数。',
    pages: ['#/ops'], formula: 'cache.get(key) 超时后回源并刷新。',
    aliases: '缓存有效期',
  },
  {
    id: 'rate-limit', term: 'RPS / 429 / Retry-After', en: 'Requests Per Second / Too Many Requests', cat: 'ops',
    zh: 'nginx 入口限流 10r/s、burst=30、limit_conn 20；超限返回 429，客户端尊重 Retry-After 并退避。',
    pages: ['#/ops', '#/backtest'], formula: '等待 min(30, Retry-After) + 0~0.5s 抖动，最多 5 次。',
    aliases: '限流 429 retry after 退避',
  },
  {
    id: 'ssrf', term: 'SSRF', en: 'Server-Side Request Forgery', cat: 'ops',
    zh: '服务端请求伪造防护：周报 Webhook 强制 HTTPS，并阻断内网、本机与云元数据地址。',
    pages: ['#/ops'], formula: '解析目标 IP，命中私网/回环/元数据网段即拒绝。',
    aliases: 'webhook 内网 元数据',
  },
  {
    id: 'kpi-csv', term: 'KPI / CSV', en: 'Key Performance Indicator / Comma-Separated Values', cat: 'ops',
    zh: '关键指标卡片 / 筛选结果表格导出的逗号分隔文本格式；导出不包含任何密钥。',
    pages: ['#/overview', '#/screener'], formula: '前端按当前筛选与排序生成 CSV。',
    aliases: '导出 关键指标',
  },
  {
    id: 'data-providers', term: 'BaoStock / fuyao / iFinD / csindex', en: 'External Data Providers', cat: 'ops',
    zh: '仓库接入的外部行情与指数权重源；tencent 为默认免费日 K/报价源。',
    pages: ['#/ops', '#/overview'], formula: '报价/日 K：tencent → fuyao → ifind；5m：BaoStock → 东财 → 腾讯。',
    aliases: 'tencent 腾讯 数据源',
  },
  {
    id: 'allow-lan', term: 'FINHUB_ALLOW_LAN', en: 'LAN Binding Guard', cat: 'ops',
    zh: '非回环监听保护：默认只允许 127.0.0.1，确需局域网访问时必须显式设置该变量。',
    pages: ['#/ops'], formula: 'bind_host != 127.0.0.1 且未设置 → 拒绝启动。',
    aliases: '局域网 监听 安全',
  },
  {
    id: 'wal-ro', term: 'mode=ro', en: 'Read-Only SQLite Mode', cat: 'ops',
    zh: '5 分钟回测只读连接模式；既隔离写操作，也保证回测不会篡改研究数据库。',
    pages: ['#/backtest', '#/ops'], formula: 'sqlite3.connect("file:...?mode=ro", uri=True)。',
    aliases: '只读 隔离',
  },
  {
    id: 'audit-log', term: 'audit_log', en: 'Audit Log', cat: 'ops',
    zh: '记录同步、备份、推送等写操作的时间、动作与结果，便于排障与追责。',
    pages: ['#/ops'], formula: '每次 job 完成后写入动作、状态与摘要。',
    aliases: '审计日志',
  },
  {
    id: 'retry-backoff', term: 'post_with_backoff', en: 'Retry with Backoff', cat: 'ops',
    zh: '客户端复用退避：尊重 Retry-After 上限 30s，或按 1/2/4/8s 指数退避并加 0~0.5s 抖动，最多 5 次。',
    pages: ['#/ops', '#/backtest'], formula: '只重试 429/5xx/超时，不重试 400/403/404/409。',
    aliases: '退避 重试 retry',
  },
];

const FLOW = [
  { href: '#/screener', label: '① 选标的', hint: '硬过滤 + 多因子打分' },
  { href: '#/grid', label: '② 建网格', hint: '区间、格距、费用' },
  { href: '#/backtest', label: '③ 做回测', hint: '5 分钟撮合 + 参数高原' },
  { href: '#/overlap', label: '④ 查重叠', hint: '避免重复持仓' },
  { href: '#/track', label: '⑤ 看资金', hint: 'ETF 申赎 + 龙虎榜' },
  { href: '#/ops', label: '⑥ 保数据', hint: '同步、备份与限流' },
];

const SECTIONS = [
  {
    id: 'essence',
    num: '01',
    title: '网格交易本质与前置前提',
    subtitle: '先理解赚的是什么钱，再决定要不要开网。',
    render: chapterEssence,
  },
  {
    id: 'screening',
    num: '02',
    title: '标的筛选维度、指标与打分',
    subtitle: '两步漏斗：硬性风控一票否决，再在同资产池内做百分位打分。',
    render: chapterScreening,
  },
  {
    id: 'construction',
    num: '03',
    title: '网格构建、区间算法与成本精算',
    subtitle: '区间、档位、格距、费用与止损，五件事共同决定网格能否覆盖摩擦。',
    render: chapterConstruction,
  },
  {
    id: 'backtest',
    num: '04',
    title: '5 分钟回测引擎与稳健性寻优',
    subtitle: '用更细的 bar 近似撮合，再用滚动样本外与盲测抵抗过拟合。',
    render: chapterBacktest,
  },
  {
    id: 'portfolio',
    num: '05',
    title: '组合分散、主力追踪与运维口径',
    subtitle: '从单标的走向组合：重叠矩阵、资金流归因与真实运行边界。',
    render: chapterPortfolio,
  },
  {
    id: 'glossary',
    num: '06',
    title: '全站专有名词与缩写总表',
    subtitle: '支持关键词搜索与模块筛选；也可用 #/wiki?term=<id> 直达某个术语。',
    render: chapterGlossary,
  },
];

function figureGrid() {
  return `
  <figure class="wiki-figure">
    <svg class="wiki-svg" viewBox="0 0 720 330" role="img" aria-labelledby="wiki-svg-grid-title wiki-svg-grid-desc">
      <title id="wiki-svg-grid-title">等比网格档位、底仓与破网止损示意</title>
      <desc id="wiki-svg-grid-desc">价格从下限到上限按等比档位排列，上方为待卖底仓，下方为待买现金，低于下限一定比例触发止损。</desc>
      <rect x="1" y="1" width="718" height="328" rx="12" fill="var(--surface-2)" stroke="var(--border)"></rect>
      <line x1="96" y1="42" x2="96" y2="282" stroke="var(--border-strong)" stroke-width="2"></line>
      <line x1="96" y1="42" x2="654" y2="42" stroke="var(--border-strong)" stroke-dasharray="5 5"></line>
      <line x1="96" y1="282" x2="654" y2="282" stroke="var(--border-strong)" stroke-dasharray="5 5"></line>
      <text x="106" y="35" fill="var(--text-2)" font-size="12">upper 上限：突破后卖光底仓，停止上卖</text>
      <text x="106" y="302" fill="var(--text-2)" font-size="12">lower 下限：继续下跌则进入破网区</text>
      <g fill="var(--accent)" opacity="0.16">
        <rect x="180" y="52" width="400" height="28" rx="4"></rect>
        <rect x="180" y="92" width="400" height="28" rx="4"></rect>
        <rect x="180" y="132" width="400" height="28" rx="4"></rect>
      </g>
      <g stroke="var(--accent)" stroke-width="1.4">
        <line x1="180" y1="66" x2="580" y2="66"></line>
        <line x1="180" y1="106" x2="580" y2="106"></line>
        <line x1="180" y1="146" x2="580" y2="146"></line>
        <line x1="180" y1="186" x2="580" y2="186"></line>
        <line x1="180" y1="226" x2="580" y2="226"></line>
        <line x1="180" y1="266" x2="580" y2="266"></line>
      </g>
      <g fill="var(--text)" font-size="11">
        <text x="592" y="70">待卖底仓</text>
        <text x="592" y="110">待卖底仓</text>
        <text x="592" y="150">anchor 锚定</text>
        <text x="592" y="190">待买现金</text>
        <text x="592" y="230">待买现金</text>
        <text x="592" y="270">待买现金</text>
      </g>
      <line x1="150" y1="226" x2="170" y2="226" stroke="var(--text-3)" stroke-width="1.4"></line>
      <text x="104" y="230" fill="var(--text-3)" font-size="11">gap</text>
      <line x1="150" y1="186" x2="170" y2="186" stroke="var(--text-3)" stroke-width="1.4"></line>
      <text x="104" y="190" fill="var(--text-3)" font-size="11">gap</text>
      <path d="M500 282 L500 314 L580 314" fill="none" stroke="var(--danger)" stroke-width="1.4" stroke-dasharray="4 4"></path>
      <text x="588" y="318" fill="var(--danger)" font-size="11">stop_price = lower × (1 − stop_loss_pct%)</text>
      <circle cx="500" cy="186" r="4" fill="var(--accent)"></circle>
      <text x="510" y="181" fill="var(--accent)" font-size="11">anchor_price</text>
    </svg>
    <figcaption>图 1：等比档位越往上格距越大；底仓在上方待卖，现金在下方待买，跌破止损价后清仓。</figcaption>
  </figure>`;
}

function figurePercentile() {
  return `
  <figure class="wiki-figure">
    <svg class="wiki-svg" viewBox="0 0 720 300" role="img" aria-labelledby="wiki-svg-pct-title wiki-svg-pct-desc">
      <title id="wiki-svg-pct-title">250 日分位箱体与 TTM Squeeze 挤压对比</title>
      <desc id="wiki-svg-pct-desc">左侧为 P15 到 P85 的分位箱体与 ATR 外扩，右侧为布林带落入肯特纳通道内部的挤压状态。</desc>
      <rect x="1" y="1" width="718" height="298" rx="12" fill="var(--surface-2)" stroke="var(--border)"></rect>
      <text x="36" y="32" fill="var(--text)" font-size="13" font-weight="600">250 日分位箱体</text>
      <line x1="60" y1="230" x2="330" y2="230" stroke="var(--border-strong)"></line>
      <rect x="120" y="92" width="90" height="112" rx="5" fill="var(--accent-soft)" stroke="var(--accent-line)"></rect>
      <line x1="165" y1="78" x2="165" y2="206" stroke="var(--accent)" stroke-width="2"></line>
      <g fill="var(--text-2)" font-size="11">
        <text x="48" y="244">P15</text>
        <text x="112" y="244">P20</text>
        <text x="158" y="244">P50</text>
        <text x="204" y="244">P80</text>
        <text x="262" y="244">P85</text>
      </g>
      <g stroke="var(--text-3)" stroke-dasharray="3 3">
        <line x1="120" y1="86" x2="120" y2="210"></line>
        <line x1="210" y1="86" x2="210" y2="210"></line>
        <line x1="270" y1="86" x2="270" y2="210"></line>
      </g>
      <text x="286" y="160" fill="var(--accent)" font-size="11">P85 + 0.5ATR</text>
      <text x="286" y="174" fill="var(--text-3)" font-size="11">P15 − 0.5ATR（有下限保护）</text>
      <text x="36" y="275" fill="var(--text-3)" font-size="11">窄区间（upper/lower − 1 &lt; 15%）回退到 med60 ± 8%。</text>
      <text x="396" y="32" fill="var(--text)" font-size="13" font-weight="600">TTM Squeeze：布林带落入肯特纳</text>
      <rect x="410" y="64" width="250" height="150" rx="8" fill="var(--surface)" stroke="var(--border)"></rect>
      <path d="M430 160 C470 100, 520 210, 570 120 S630 170, 650 140" fill="none" stroke="var(--accent)" stroke-width="2"></path>
      <path d="M430 190 C480 140, 520 230, 570 155 S630 195, 650 165" fill="none" stroke="var(--chart-aux)" stroke-width="1.4" stroke-dasharray="5 4"></path>
      <path d="M430 130 C480 80, 520 170, 570 90 S630 145, 650 112" fill="none" stroke="var(--chart-aux)" stroke-width="1.4" stroke-dasharray="5 4"></path>
      <text x="430" y="238" fill="var(--text-3)" font-size="11">实线：价格；虚线：肯特纳上下轨；阴影：布林带</text>
      <text x="430" y="258" fill="var(--warn)" font-size="11">带宽分位 ≤ 10% 或 BOLL 完全落入 Keltner 内部 → 开网禁区</text>
    </svg>
    <figcaption>图 2：分位箱体决定区间，Squeeze 决定“现在是否适合开网”；两者都不是收益承诺。</figcaption>
  </figure>`;
}

function figureWalkForward() {
  return `
  <figure class="wiki-figure">
    <svg class="wiki-svg" viewBox="0 0 720 250" role="img" aria-labelledby="wiki-svg-wf-title wiki-svg-wf-desc">
      <title id="wiki-svg-wf-title">无未来函数滚动时间窗与 63 日盲测</title>
      <desc id="wiki-svg-wf-desc">历史区间按 126 日滚动切分，每段前 70% 为样本内、后 30% 为样本外，最后 63 个交易日完全隔离为盲测。</desc>
      <rect x="1" y="1" width="718" height="248" rx="12" fill="var(--surface-2)" stroke="var(--border)"></rect>
      <line x1="50" y1="90" x2="680" y2="90" stroke="var(--border-strong)" stroke-width="2"></line>
      <g>
        <rect x="50" y="72" width="140" height="36" rx="4" fill="var(--accent-soft)" stroke="var(--accent-line)"></rect>
        <rect x="190" y="72" width="60" height="36" rx="4" fill="var(--accent)" opacity="0.55"></rect>
        <rect x="250" y="72" width="140" height="36" rx="4" fill="var(--accent-soft)" stroke="var(--accent-line)"></rect>
        <rect x="390" y="72" width="60" height="36" rx="4" fill="var(--accent)" opacity="0.55"></rect>
        <rect x="450" y="72" width="140" height="36" rx="4" fill="var(--accent-soft)" stroke="var(--accent-line)"></rect>
        <rect x="590" y="72" width="60" height="36" rx="4" fill="var(--accent)" opacity="0.55"></rect>
      </g>
      <g fill="var(--text-2)" font-size="11">
        <text x="66" y="66">窗口 1 · IS 70%</text>
        <text x="196" y="66">OOS 30%</text>
        <text x="266" y="66">窗口 2 · IS 70%</text>
        <text x="396" y="66">OOS 30%</text>
        <text x="466" y="66">窗口 3 · IS 70%</text>
        <text x="596" y="66">OOS 30%</text>
      </g>
      <rect x="650" y="126" width="30" height="36" rx="4" fill="var(--warn-soft)" stroke="var(--warn)"></rect>
      <text x="560" y="150" fill="var(--warn)" font-size="11">最后 63 日盲测，只评估一次</text>
      <line x1="50" y1="144" x2="680" y2="144" stroke="var(--border-strong)" stroke-dasharray="5 5"></line>
      <text x="50" y="176" fill="var(--text-3)" font-size="11">每个窗口只用“该段开始日之前”的日线建网：建网数据截止 &lt; 窗口起点，严禁未来函数。</text>
      <text x="50" y="198" fill="var(--text-3)" font-size="11">window_days=126；70% IS / 30% OOS（min_oos_days=30）；plateau_score = mean − stdev。</text>
      <text x="50" y="220" fill="var(--text-3)" font-size="11">最终参数先在滚动窗口锁定众数/高原中心，再进入 63 日盲测段验证。</text>
    </svg>
    <figcaption>图 3：滚动样本外 + 最终盲测的时间轴；任何窗口都不得读取起点之后的数据。</figcaption>
  </figure>`;
}

function chapterEssence() {
  return `
  <div class="wiki-callout">
    <strong>一句话：</strong>网格交易不赌方向，赚的是价格在区间内往复波动时“跌买涨卖”的价差；
    它最怕的是单边趋势、流动性枯竭与摩擦成本吃掉利润。
  </div>
  <h3>1.1 核心思想</h3>
  <p>先设定一个大概率会被反复穿越的价格区间，把区间切成若干档位。价格每下跌一档买入一份，每上涨一档卖出一份；只要价格在区间内来回震荡，就能不断兑现小的价差。网格的收益来源不是“持有上涨”，而是“波动次数 × 单格净利润”。</p>
  <div class="wiki-formula">单格毛利 ≈ 格距 − 往返交易成本 = (卖出价 − 买入价) − (买佣 + 卖佣 + 印花税 + 过户费 + 双边滑点)</div>
  <h3>1.2 隐含假设</h3>
  <ul class="wiki-list">
    <li><strong>均值回归 / 区间震荡</strong>：标的在较长周期内会回到中枢，而不是持续单边。</li>
    <li><strong>单格利润显著大于摩擦</strong>：如果格距只有 0.3%，而往返佣金、印花税、过户费与滑点合计 0.2%，一次来回只剩 0.1%，任何一次滑点或踏空都会吞掉利润。</li>
    <li><strong>流动性可成交</strong>：盘口价差过大或经常停牌时，回测成交价与实盘成交价会系统性偏离。</li>
  </ul>
  <h3>1.3 实盘三大边界</h3>
  <div class="wiki-grid-3">
    <div class="wiki-mini">
      <h4>单边下跌</h4>
      <p>不断买入直至满仓，浮亏随价格偏离度放大；不设止损时可能长期被套，设止损则要接受“破网清仓”的确定性亏损。</p>
    </div>
    <div class="wiki-mini">
      <h4>单边上涨</h4>
      <p>突破 upper 后卖光底仓，后续上涨与网格无关；这是网格的“踏空成本”，不是策略失效。</p>
    </div>
    <div class="wiki-mini">
      <h4>A 股微观约束</h4>
      <p>T+1（当日买入当日不可卖）、1 手（股票/ETF 100 股，可转债 10 张）、最小变动价位（股票 0.01 元，ETF/可转债 0.001 元）。</p>
    </div>
  </div>
  <h3>1.4 先问三个问题</h3>
  <ol class="wiki-list">
    <li>这个标的过去 250 日更像震荡还是单边？用 ADX、Hurst、半衰期与斜率交叉验证。</li>
    <li>我的真实费率与最低佣金是多少？单格金额是否足以让最低佣金不成为主导？</li>
    <li>如果跌破下限，我的止损与资金计划是什么？如果突破上限，我是否接受踏空？</li>
  </ol>`;
}

function chapterScreening() {
  return `
  <h3>2.1 两步漏斗</h3>
  <div class="wiki-grid-2">
    <div class="wiki-mini"><h4>第一步：硬性风控过滤</h4><p>先剔除不适合做网格的标的：ST/退市、上市时间不足、成交额过低、波动率过低、半衰期不合理、涨跌停/停牌过多。任一硬条件不通过即一票否决。</p></div>
    <div class="wiki-mini"><h4>第二步：综合多因子打分</h4><p>通过硬过滤的标的留在同资产池内，用百分位排名与区间得分加权到 0~100 分。A 级 ≥ 72 分，B 级 ≥ 55 分，其余 C 级。</p></div>
  </div>
  <h3>2.2 四大维度与指标（股票 / 场内 ETF / 美股 ETF）</h3>
  <div class="wiki-table-wrap">
    <table class="wiki-table">
      <thead><tr><th>维度（权重）</th><th>指标</th><th>公式 / 窗口</th><th>硬过滤与理想读法</th></tr></thead>
      <tbody>
        <tr><td rowspan="3"><strong>均值回归 35%</strong></td><td>ADF / ADF p</td><td>Δy<sub>t</sub> = a + b·y<sub>t−1</sub> + Σc<sub>i</sub>Δy<sub>t−i</sub> + ε；τ = b / se(b)，maxlag=5 按 AIC 选阶</td><td>p &lt; 0.05 拒绝单位根；池内 p 越小排名越高</td></tr>
        <tr><td>Hurst</td><td>τ(lag) = std(lnP<sub>t+lag</sub> − lnP<sub>t</sub>)；双对数回归斜率经 200 次随机游走校正</td><td>≈0.5 随机游走；&lt;0.45 反持续（利于网格）；&gt;0.55 趋势</td></tr>
        <tr><td>OU 半衰期 / ar1_b</td><td>ΔlnP<sub>t</sub> = a + b·lnP<sub>t−1</sub>；θ = −b；T½ = ln2 / θ</td><td>硬过滤 b &lt; 0；A 股 3~20 日，ETF/美股 ETF 3~30 日，可转债 3~40 日</td></tr>
        <tr><td rowspan="3"><strong>波动性 25%</strong></td><td>HV / vol_ann</td><td>std(ln(C<sub>t</sub>/C<sub>t−1</sub>), ddof=1) × √242，近 250 日</td><td>下限：A 股 ≥10%、ETF ≥6%、可转债 ≥8%；理想：A 股 15%~40%、ETF 10%~45%、美股 ETF 10%~60%</td></tr>
        <tr><td>ATR(14)%</td><td>TR = max(H−L, |H−C<sub>prev</sub>|, |L−C<sub>prev</sub>|)；Wilder 平滑 14 日；ATR% = ATR / Close</td><td>理想 0.8%~6%（可转债 0.5%~5%）；格距核心基准</td></tr>
        <tr><td>amp20</td><td>mean((H<sub>t</sub> − L<sub>t</sub>) / C<sub>t−1</sub>)，近 20 日</td><td>辅助衡量日内波幅，不直接进打分</td></tr>
        <tr><td rowspan="5"><strong>区间稳定性 20%</strong></td><td>ADX(14)</td><td>+DM/−DM → ±DI → DX = 100×|+DI−(−DI)|/(+DI+−DI) → Wilder 平滑</td><td>&lt;20~25 震荡；&gt;30 强趋势；打分 clamp((30−ADX)/20, 0, 1)</td></tr>
        <tr><td>slope_ann</td><td>近 250 日 lnP 对 t 最小二乘斜率 × 242</td><td>|slope| &lt; 10% 无明显单边；打分 clamp(1−|slope|/0.10, 0, 1)</td></tr>
        <tr><td>ch_width</td><td>(P80 − P20) / P50，近 250 日</td><td>理想 <strong>15%~50%</strong>；过窄无利可图，过宽多为趋势</td></tr>
        <tr><td>crossings</td><td>收盘价相对 P50 上下穿越的符号翻转次数</td><td>越多往复越充分；打分 clamp(crossings/10, 0, 1)</td></tr>
        <tr><td>pos_score</td><td>pos_ratio = (C − P20)/(P80 − P20)</td><td>≤0.65 不扣分；高于 P80 追高线性衰减</td></tr>
        <tr><td rowspan="4"><strong>流动性与摩擦 20%</strong></td><td>avg_amount</td><td>近 20 日成交额均值；amount_min20 作极端地量参考</td><td>A 股 ≥5000 万、ETF ≥1 亿、美股 ETF ≥500 万美元、可转债 ≥1000 万</td></tr>
        <tr><td>turnover</td><td>成交量 / 流通股本</td><td>理想中枢：ETF 1.5%、A 股 3.0%</td></tr>
        <tr><td>limit_ratio</td><td>近 250 日 |r| ≥ 板块阈值−0.3% 的天数占比</td><td>硬过滤 ≤2%（美股无限制）</td></tr>
        <tr><td>suspend_ratio</td><td>近 250 交易日历中缺失日占比</td><td>硬过滤 ≤1%（美股 ≤2%）</td></tr>
      </tbody>
    </table>
  </div>
  <p class="wiki-note">补充硬过滤：A 股上市 ≥730 天（2 年）且非 ST/退市；ETF/美股 ETF 上市 ≥365 天（1 年）且非货币/现金/短融；A 股历史样本 ≥500 日，ETF ≥400 日。上市详情文案按 365 天/年动态换算，ETF 不再显示“365 天（2 年）”。</p>
  <h3>2.3 可转债专属五维模型</h3>
  <ul class="wiki-list">
    <li><strong>硬过滤</strong>：价格 95~125 元、转股溢价率 ≤30%、纯债溢价率 ≤30%、发行规模 2~20 亿、日均成交额 ≥1000 万、HV ≥8%、剩余期限 ≥1.5 年、评级 AA- 及以上、强赎进度 &lt;10/15 且未触发、正股非 ST、税后 YTM &gt; −3%。</li>
    <li><strong>条款性价比 30%</strong>：双低值 DoubleLow = 转债价 + 转股溢价率 × 100，池内越低越好。</li>
    <li><strong>波动性 25%</strong>：HV 与 ATR% 的区间得分。</li>
    <li><strong>条款安全边际 20%</strong>：强赎进度、剩余期限、纯债溢价、评级。</li>
    <li><strong>流动性 15%</strong>：成交额 70% + 发行规模 30%。</li>
    <li><strong>正股震荡性 10%</strong>：正股 ADX 与 Hurst。</li>
  </ul>
  <h3>2.4 打分聚合</h3>
  <div class="wiki-formula">range_score(x, lo, hi)：落在 [lo, hi] 得 1.0；偏离后按 span = hi − lo 线性衰减到 0。</div>
  <div class="wiki-formula">_ranks(values)：池内非空值升序取平均序位，映射到 [0, 1] 百分位分。</div>
  <div class="wiki-formula">综合分 Score = 100 × Σ w<sub>i</sub> · S<sub>dim,i</sub>；A ≥ 72，B ≥ 55，其余 C。</div>
  <p class="wiki-note">评分只是“同类标的中的相对排序”，不是绝对好坏。硬过滤不通过时，评分没有意义。</p>`;
}

function chapterConstruction() {
  return `
  <h3>3.1 三种自动区间算法</h3>
  <div class="wiki-grid-3">
    <div class="wiki-mini"><h4>pct_250（页面默认推荐）</h4><p>lower = max(P15 − 0.5×ATR, 0.90×P15)；upper = P85 + 0.5×ATR。抗单日插针，贴合近 1 年核心震荡。</p></div>
    <div class="wiki-mini"><h4>median_atr</h4><p>lower = max(med60 − 3×ATR, 0.70×med60)；upper = med60 + 3×ATR。宽度随波动率自适应。</p></div>
    <div class="wiki-mini"><h4>60d_hl（API 默认）</h4><p>lower = low60 × 1.02；upper = high60 × 0.98。传统 60 日高低点内缩 2%。</p></div>
  </div>
  <p>窄区间保护：若 upper/lower − 1 &lt; 15%，统一回退到 med60 ± 8%（[0.92med60, 1.08med60]）。若锚定价高于 upper，自动上扩为 anchor × 1.04；低于 lower 时下扩。</p>
  <p class="wiki-note"><strong>页面默认 ≠ API 默认：</strong>页面推荐 pct_250；直接调用 /api/v1/backtest5m/* 且省略 band_mode 时，后端仍按 60d_hl。自动化脚本请显式传 band_mode，避免回测口径与页面不一致。</p>
  <h3>3.2 等比档位与格距</h3>
  <div class="wiki-formula">gap = min(8%, max(k × ATR<sub>14</sub>%, 往返成本% + 2×slippage% + 0.15%))</div>
  <div class="wiki-formula">levels<sub>0</sub> = snap_tick(lower)；levels<sub>i</sub> = snap_tick(lower × (1 + gap)<sup>i</sup>) ≤ upper</div>
  <p>最高档不买入，因此可买档位数 = len(levels) − 1。single_lot=True 时每格固定 1 手（100 股），总需求资金按实际档位累加；single_lot=False 且资金不足一手时，反推最大可买档位并标记 capital_constrained。</p>
  ${figureGrid()}
  <h3>3.3 费用与止损精算</h3>
  <div class="wiki-table-wrap">
    <table class="wiki-table">
      <thead><tr><th>项目</th><th>公式</th><th>注意</th></tr></thead>
      <tbody>
        <tr><td>单笔佣金</td><td>max(成交额 × fee%, min_fee)</td><td>股票前端默认 min_fee=5；ETF/可转债前端智能默认 1；后端 API 默认 5</td></tr>
        <tr><td>卖出印花税</td><td>卖出金额 × 0.05%</td><td>ETF/可转债为 0；做 ETF 记得手动改</td></tr>
        <tr><td>过户费</td><td>成交金额 × 0.001%，每边</td><td>沪深股票买卖各一次；ETF/可转债为 0</td></tr>
        <tr><td>往返成本率</td><td>(买佣 + 卖佣 + 印花税 + 双边过户费) / 金额 × 100%</td><td>若单格金额 × fee% &lt; min_fee，最低佣金会放大实际费率</td></tr>
        <tr><td>破网止损价</td><td>lower × (1 − stop_loss_pct%)</td><td>0 表示关闭；仅向下破网触发</td></tr>
      </tbody>
    </table>
  </div>
  <div class="wiki-callout is-warn"><strong>最低佣金侵蚀：</strong>假设单格金额 1 万元、费率 0.025%，理论佣金 2.5 元；若股票最低佣金 5 元，实际单边费率被抬到 0.05%。单格金额越小、交易越频繁，侵蚀越明显。可通过增加每格股数或增大 k 缓解。</div>
  <h3>3.4 单票分析扩展指标</h3>
  <ul class="wiki-list">
    <li><strong>BOLL(20)</strong>：mid ± 2σ<sub>pop</sub>，bandwidth% = 4σ / mid × 100%。</li>
    <li><strong>Keltner(20)</strong>：EMA20 ± 2×ATR14。</li>
    <li><strong>TTM Squeeze</strong>：布林上下轨完全落在肯特纳内部，或带宽历史分位 ≤10%；属于开网禁区。</li>
    <li><strong>vol_of_vol</strong>：滚动 20 日收益标准差序列的标准差 × √243 × 100%。</li>
    <li><strong>fit_score</strong>：5~95 的拟合适配分；另有五档流动性评级（价差 + 成交额）。</li>
  </ul>
  ${figurePercentile()}
  <div class="wiki-callout"><strong>口径注记（242 vs 243）：</strong>筛选页 HV/斜率按 242 个交易日年化；5 分钟回测年化指标与历史日线 sigma_annual_pct 沿用 243 个交易日。跨页面比较时不要直接相减。</div>`;
}

function chapterBacktest() {
  return `
  <h3>4.1 撮合与制度真实性</h3>
  <ul class="wiki-list">
    <li><strong>路径近似</strong>：单根 5 分钟 bar 按阳线（open → low → high → close）或阴线（open → high → low → close）推断触发顺序；开盘跳空直接穿越的档位按开盘价成交。</li>
    <li><strong>T+1</strong>：按 trading_day 记录买入日，当日买入当日不可卖；破网止损当日也需顺延至次交易日开盘清仓。</li>
    <li><strong>一字板涨跌停</strong>：high == low 且相对前收涨跌幅达阈值时整根 bar 锁死，计入 limit_locked_bars。price_limit_pct 留空按板块推导：主板/普通 ETF 9.9%、创业板/科创板/科创 ETF/可转债 19.9%、北交所 29.9%；传 0 关闭。</li>
    <li><strong>停牌</strong>：volume ≤ 0 不撮合交易，也不触发止损强平。</li>
    <li><strong>会计恒等式</strong>：cash + holdings = capital + net_profit；realized_pnl + unrealized_pnl = net_profit。</li>
  </ul>
  <h3>4.2 核心绩效指标（TRADING_DAYS=243）</h3>
  <div class="wiki-table-wrap">
    <table class="wiki-table">
      <thead><tr><th>指标</th><th>公式</th><th>读法</th></tr></thead>
      <tbody>
        <tr><td>total_return_pct</td><td>net_profit / capital × 100%</td><td>含已实现与未实现盈亏</td></tr>
        <tr><td>total_annual_pct</td><td>((final/capital)<sup>243/days</sup> − 1) × 100%</td><td>复利口径，含短窗溢出保护</td></tr>
        <tr><td>realized_annual_pct</td><td>(realized_pnl / capital × 100%) × (243/days)</td><td>单利线性年化；前端默认选参主指标</td></tr>
        <tr><td>max_drawdown_pct / MDD</td><td>max(1 − equity(t)/peak(t))</td><td>越小越好，需与收益一起看</td></tr>
        <tr><td>Sharpe</td><td>mean(r<sub>daily</sub>) / std(r<sub>daily</sub>) × √243</td><td>未减无风险利率的简化日收益夏普</td></tr>
        <tr><td>Sortino</td><td>mean(r) / √mean(min(0,r)<sup>2</sup>) × √243</td><td>只惩罚下行波动</td></tr>
        <tr><td>Calmar</td><td>total_annual_pct / max_drawdown_pct</td><td>收益与极端回撤的性价比</td></tr>
        <tr><td>win_rate_pct / profit_factor</td><td>win_count/trade_count；gross_profit/gross_loss</td><td>无亏损交易时 profit_factor 为 null</td></tr>
        <tr><td>exposure_pct</td><td>max_position_cost / capital × 100%</td><td>资金占用峰值</td></tr>
      </tbody>
    </table>
  </div>
  <h3>4.3 无未来函数与滚动寻优</h3>
  <ul class="wiki-list">
    <li><strong>严格无未来函数</strong>：单次回测只用 start 之前的日线建网；参数高原每个滚动窗口的 IS/OOS 与最终盲测均各自仅用该段开始日之前的日线。</li>
    <li><strong>滚动参数高原</strong>：预留最后 final_blind_days=63 天为盲测段；其余按 window_days=126、70% IS / 30% OOS（min_oos_days=30）滚动切分。</li>
    <li><strong>plateau_score</strong>：跨窗口 OOS 聚合 mean − stdev；主指标为 max_drawdown_pct 时取 −(mean + stdev)。优先按各窗口最优参数的众数锁定，无唯一众数时取 plateau_score 最高的高原中心，最后在 63 天盲测段验证一次。</li>
    <li><strong>TPE 贝叶斯寻优</strong>：离散网格空间使用 optuna.samplers.TPESampler（默认 n_trials=40、startup_trials=8、seed=42）；缺 optuna 或 sampler=grid 时退化为确定性笛卡尔积穷举，并在结果里给出 fallback_reason。</li>
  </ul>
  ${figureWalkForward()}`;
}

function chapterPortfolio() {
  return `
  <h3>5.1 ETF 成分重叠（#/overlap）</h3>
  <p>计算前先把每只指数成分权重归一化到合计 1；记两只指数集合 A、B，交集 I = A ∩ B。</p>
  <div class="wiki-formula">Σmin = Σ<sub>c∈I</sub> min(w<sub>A</sub>(c), w<sub>B</sub>(c))</div>
  <div class="wiki-formula">C<sub>w</sub>(A|B) = Σ<sub>c∈I</sub> w<sub>A</sub>(c)；数量覆盖率 = |I|/|A| 与 |I|/|B|；Jaccard = |I|/|A∪B|</div>
  <p>小样本抑制：任一发布交集或差集元素数为 1~2 只时，相关权重指标置 null，防止反推单只成分权重；日期不匹配时返回 date_mismatch。空库返回 has_sync=false 的 200 空态，引导前往 #/ops；真实 404/503 仍走错误态。</p>
  <h3>5.2 主力追踪与资金归因（#/track）</h3>
  <ul class="wiki-list">
    <li><strong>ETF 每日净申赎估算</strong>：只用定稿份额 r<sub>T</sub> = ΔS<sub>T</sub>/S<sub>T−1</sub>，F<sub>T</sub> = ΔS<sub>T</sub>×NAV<sub>T</sub>（净值缺失用收盘价兜底）；剔除疑似拆分（|r|&gt;20% 且 NAV 反向变 &gt;15%）及新上市 20 日内样本。</li>
    <li><strong>鲁棒 z-score</strong>：z = (r − median<sub>60</sub>) / (1.4826×MAD<sub>60</sub>)；合格日 &lt;40 不判定，MAD=0 不触发。</li>
    <li><strong>P99</strong>：40~249 日冷启动阈值 0.027；≥250 日用历史第 99 百分位。</li>
    <li><strong>L1 弱推断（单只）</strong>：|z| ≥6 且 |r| ≥P99 且 |F| ≥10 亿元。</li>
    <li><strong>L2 中推断（指数组）</strong>：同向 L1 ≥2 只；或组合格日 ≥60 且 |z<sub>group</sub>| ≥6 且 |F<sub>group</sub>| &gt; P99。</li>
    <li><strong>四大主力归因</strong>：国家队/中央汇金系（核心宽基 L1/L2 脉冲，或指数跌 ≤−1% 时逆势净申购 ≥3 亿）、银行/险资/社保、机构席位/公募（含 QFII）、活跃游资（龙虎榜营业部席位）。</li>
  </ul>
  <h3>5.3 运维、限流与安全边界（#/ops）</h3>
  <div class="wiki-table-wrap">
    <table class="wiki-table">
      <thead><tr><th>主题</th><th>真实口径</th></tr></thead>
      <tbody>
        <tr><td>数据源链</td><td>报价/日 K：tencent → fuyao → ifind；标的池：fuyao → ifind；5 分钟缓存：BaoStock → 东财（约 31 交易日）→ 腾讯（约 320 根）。</td></tr>
        <tr><td>入口限流</td><td>nginx 10r/s、burst=30、limit_conn 20；超限 429，客户端尊重 Retry-After 或指数退避。</td></tr>
        <tr><td>进程内锁</td><td>/ensure 单任务锁返回 400；/plateau 与 /optimize 单任务锁返回 409。</td></tr>
        <tr><td>客户端退避</td><td>min(30, Retry-After) 或 1/2/4/8s 指数退避 + 0~0.5s 抖动，最多 5 次；只重试 429/5xx/超时。</td></tr>
        <tr><td>数据库</td><td>SQLite WAL；5 分钟回测只读 mode=ro 隔离；写操作校验 X-CSRF-Token。</td></tr>
        <tr><td>监听与 SSRF</td><td>非回环监听需显式 FINHUB_ALLOW_LAN=1；Webhook 强制 HTTPS，阻断内网/本机/云元数据地址。</td></tr>
      </tbody>
    </table>
  </div>`;
}

function chapterGlossary() {
  const chips = CATEGORIES.map((item) => (
    `<button type="button" class="chip${item.key === 'all' ? ' is-active' : ''}" data-cat="${item.key}" aria-pressed="${item.key === 'all'}">${esc(item.label)}</button>`
  )).join('');
  return `
  <div class="wiki-glossary-toolbar">
    <div class="wiki-search">
      <label class="field-label" for="wiki-search">搜索术语、英文全称、中文解释或公式</label>
      <input id="wiki-search" class="input wiki-search-input" type="search" autocomplete="off" placeholder="例如：ADF、Hurst、min_fee、Σmin、242" aria-describedby="wiki-count">
    </div>
    <div class="chips wiki-cats" id="wiki-categories" role="group" aria-label="按模块筛选术语">${chips}</div>
    <p class="wiki-count" id="wiki-count" role="status" aria-live="polite"></p>
  </div>
  <div class="wiki-notice" id="wiki-notice" hidden></div>
  <div class="wiki-terms" id="wiki-glossary-list"></div>`;
}

function glossaryHaystack(item) {
  return [
    item.id, item.term, item.en, item.zh, item.formula, item.aliases, item.cat,
  ].join(' ').toLowerCase();
}

function findGlossary(raw) {
  const key = String(raw || '').trim().toLowerCase();
  if (!key) return null;
  return GLOSSARY.find((item) => (
    [item.id, item.term, item.en, item.aliases].some((value) => String(value || '').toLowerCase() === key)
  )) || GLOSSARY.find((item) => glossaryHaystack(item).includes(key)) || null;
}

function renderSections() {
  return SECTIONS.map((section) => (
    `<article class="card wiki-section" id="wiki-${esc(section.id)}" data-wiki-section="${esc(section.id)}">
      <header class="wiki-section-head">
        <span class="wiki-section-num" aria-hidden="true">${esc(section.num)}</span>
        <div>
          <h2>${esc(section.title)}</h2>
          <p>${esc(section.subtitle)}</p>
        </div>
      </header>
      <div class="wiki-section-body">${section.render()}</div>
    </article>`
  )).join('');
}

function renderToc() {
  return SECTIONS.map((section) => (
    `<button type="button" class="wiki-toc-link" data-scroll="wiki-${esc(section.id)}">
      <span class="wiki-toc-num">${esc(section.num)}</span>${esc(section.title)}
    </button>`
  )).join('');
}

function termRow(item, highlighted) {
  const pages = item.pages.map((page) => `<a href="${esc(page)}">${esc(page)}</a>`).join('');
  return `<article class="wiki-term${highlighted ? ' is-highlight' : ''}" id="wiki-term-${esc(item.id)}" data-term-id="${esc(item.id)}" data-cat="${esc(item.cat)}">
    <div class="wiki-term-head">
      <code class="wiki-term-name">${esc(item.term)}</code>
      <span class="wiki-term-en">${esc(item.en)}</span>
      <span class="wiki-term-pages">${pages}</span>
    </div>
    <p class="wiki-term-zh">${esc(item.zh)}</p>
    ${item.formula ? `<p class="wiki-term-formula">${esc(item.formula)}</p>` : ''}
  </article>`;
}

export function mount(root, ctx) {
  const state = {
    query: '',
    category: 'all',
    highlight: null,
    visible: GLOSSARY.length,
  };
  const requestedTerm = String((ctx && ctx.params && ctx.params.term) || '').trim();
  const requestedSection = String((ctx && ctx.params && ctx.params.section) || '').trim();
  const highlighted = requestedTerm ? findGlossary(requestedTerm) : null;
  state.highlight = highlighted ? highlighted.id : null;

  root.innerHTML = `
    <div class="page-head wiki-head">
      <div>
        <h1 class="page-title">网格百科</h1>
        <p class="page-sub">从选标的到实盘下单的网格知识图谱、全站公式字典与术语索引。内容与源码阈值同步，遇到 ⓘ 看不懂时先来这里查。</p>
      </div>
      <div class="page-actions">
        <a class="btn btn-sm" href="#/screener">去筛选</a>
        <a class="btn btn-sm" href="#/grid">去建网</a>
      </div>
    </div>
    <nav class="wiki-flow" aria-label="全站决策主线">
      ${FLOW.map((item) => `<a class="wiki-flow-item" href="${esc(item.href)}"><b>${esc(item.label)}</b><span>${esc(item.hint)}</span></a>`).join('')}
    </nav>
    <div class="wiki-layout">
      <aside class="card wiki-toc" aria-label="章节目录">
        <p class="wiki-toc-title">目录</p>
        ${renderToc()}
        <p class="wiki-toc-note">支持 <code>#/wiki?term=&lt;id&gt;</code> 直达术语，例如 <a href="#/wiki?term=min_fee">min_fee</a>。</p>
      </aside>
      <div class="wiki-content">
        ${renderSections()}
      </div>
    </div>`;

  const searchInput = root.querySelector('#wiki-search');
  const list = root.querySelector('#wiki-glossary-list');
  const count = root.querySelector('#wiki-count');
  const notice = root.querySelector('#wiki-notice');
  const chips = root.querySelector('#wiki-categories');

  function updateChips() {
    if (!chips) return;
    chips.querySelectorAll('[data-cat]').forEach((button) => {
      const active = button.getAttribute('data-cat') === state.category;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function renderGlossary() {
    if (!list) return;
    const key = state.query.trim().toLowerCase();
    const rows = GLOSSARY.filter((item) => {
      if (state.category !== 'all' && item.cat !== state.category) return false;
      if (!key) return true;
      return glossaryHaystack(item).includes(key);
    });
    state.visible = rows.length;
    if (count) count.textContent = `显示 ${rows.length} / ${GLOSSARY.length} 个术语`;
    if (!rows.length) {
      list.innerHTML = `<div class="wiki-empty"><strong>没有匹配的术语</strong><p>试试更短的关键词，或切换到「全部」模块。</p></div>`;
      return;
    }
    list.innerHTML = rows.map((item) => termRow(item, item.id === state.highlight)).join('');
  }

  function scrollToNode(node) {
    if (!node || typeof node.scrollIntoView !== 'function') return;
    node.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function showTermNotice(raw) {
    if (!notice) return;
    notice.hidden = false;
    notice.innerHTML = `未找到术语「${esc(raw)}」。已保留关键词，可继续搜索，或<a href="#/wiki">查看全部术语</a>。`;
  }

  if (requestedTerm) {
    state.query = requestedTerm;
    if (searchInput) searchInput.value = requestedTerm;
    renderGlossary();
  } else {
    renderGlossary();
  }
  updateChips();

  if (requestedTerm && !highlighted) showTermNotice(requestedTerm);

  const termTarget = highlighted ? root.querySelector(`#wiki-term-${highlighted.id}`) : null;
  const sectionTarget = requestedSection
    ? root.querySelector(`#wiki-${requestedSection.replace(/^wiki-/, '')}`)
    : null;
  const frame = requestAnimationFrame(() => {
    if (termTarget) scrollToNode(termTarget);
    else if (sectionTarget) scrollToNode(sectionTarget);
  });

  if (searchInput) {
    searchInput.addEventListener('input', () => {
      state.query = searchInput.value;
      state.highlight = null;
      if (notice) notice.hidden = true;
      renderGlossary();
    });
  }

  if (chips) {
    chips.addEventListener('click', (event) => {
      const button = event.target instanceof Element ? event.target.closest('[data-cat]') : null;
      if (!button) return;
      state.category = button.getAttribute('data-cat') || 'all';
      state.highlight = null;
      updateChips();
      renderGlossary();
    });
  }

  const toc = root.querySelector('.wiki-toc');
  if (toc) {
    toc.addEventListener('click', (event) => {
      const link = event.target instanceof Element ? event.target.closest('[data-scroll]') : null;
      if (!link) return;
      const id = link.getAttribute('data-scroll');
      const target = id ? document.getElementById(id) : null;
      if (target) {
        event.preventDefault();
        scrollToNode(target);
      }
    });
  }

  let observer = null;
  if (typeof IntersectionObserver === 'function') {
    observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        const id = entry.target.getAttribute('data-wiki-section');
        root.querySelectorAll('.wiki-toc-link').forEach((link) => {
          link.classList.toggle('is-active', link.getAttribute('data-scroll') === `wiki-${id}`);
        });
      });
    }, { rootMargin: '-20% 0px -65% 0px' });
    root.querySelectorAll('[data-wiki-section]').forEach((section) => observer.observe(section));
  }

  return {
    destroy() {
      cancelAnimationFrame(frame);
      if (observer) observer.disconnect();
    },
  };
}

export { GLOSSARY, SECTIONS, CATEGORIES };
