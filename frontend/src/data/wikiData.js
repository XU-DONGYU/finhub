export const MODULES = [
  { id: 'all', label: '全部' },
  { id: 'screener', label: '网格筛选' },
  { id: 'grid', label: '网格构建' },
  { id: 'backtest', label: '5分钟回测' },
  { id: 'overlap', label: 'ETF重叠' },
  { id: 'track', label: '主力追踪' },
  { id: 'ops', label: '运维与风控' },
  { id: 'research', label: '量化研究' },
];

export const MODULE_LABELS = MODULES.reduce((out, item) => {
  out[item.id] = item.label;
  return out;
}, { metric: '指标口径' });

export const MODULE_HREFS = {
  screener: '#/screener',
  grid: '#/grid',
  backtest: '#/grid',
  overlap: '#/overlap',
  track: '#/track',
  ops: '#/ops',
  metric: '#/wiki?section=sec-2',
  research: '#/wiki?section=sec-6',
};

export const CHAPTERS = [
  { sec: 'sec-1', label: '第一章 · 网格本质与前提', short: '本质' },
  { sec: 'sec-2', label: '第二章 · 标的筛选与打分', short: '筛选' },
  { sec: 'sec-3', label: '第三章 · 网格构建与诊断', short: '网格' },
  { sec: 'sec-4', label: '第四章 · 5 分钟回测与寻优', short: '回测' },
  { sec: 'sec-5', label: '第五章 · 组合、追踪与运维', short: '运维' },
  { sec: 'sec-6', label: '第六章 · 专有名词与缩写', short: '词典' },
];

export const SECTION_ALIASES = {
  'sec-1': 'sec-1', ch1: 'sec-1', 'chapter-1': 'sec-1', '1': 'sec-1',
  'grid-essence': 'sec-1', essence: 'sec-1', basics: 'sec-1',
  'sec-2': 'sec-2', ch2: 'sec-2', 'chapter-2': 'sec-2', '2': 'sec-2',
  screener: 'sec-2', screening: 'sec-2', score: 'sec-2',
  'sec-3': 'sec-3', ch3: 'sec-3', 'chapter-3': 'sec-3', '3': 'sec-3',
  grid: 'sec-3', bands: 'sec-3', formulas: 'sec-3',
  'sec-4': 'sec-4', ch4: 'sec-4', 'chapter-4': 'sec-4', '4': 'sec-4',
  backtest: 'sec-4', tpe: 'sec-4', plateau: 'sec-4',
  'sec-5': 'sec-5', ch5: 'sec-5', 'chapter-5': 'sec-5', '5': 'sec-5',
  overlap: 'sec-5', track: 'sec-5', ops: 'sec-5',
  'sec-6': 'sec-6', ch6: 'sec-6', 'chapter-6': 'sec-6', '6': 'sec-6',
  glossary: 'sec-6', terms: 'sec-6', dictionary: 'sec-6',
};

/**
 * 全站专有名词表。id 是 URL 稳定标识，aliases 用于搜索与 term 解析。
 * module 为展示主标签；modules 为可筛选标签集合。
 */
export const GLOSSARY = [
  {
    id: 'adf', term: 'ADF', en: 'Augmented Dickey-Fuller', aliases: ['ADF p', 'ADF 检验', 'adf_tau', 'adf_p', 'adf_p_resid', '单位根', '平稳性', 'p 值'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: '增广迪基-福勒单位根检验：τ 越负越拒绝单位根，价格序列越可能平稳、越适合均值回归。',
    formula: 'Δy_t = a + b·y_{t−1} + Σ c_i·Δy_{t−i} + ε；τ = b / se(b)；页面用分段线性插值给出近似 p 值。',
    source: 'core/indicators_stats.py::adf_tau / adf_pvalue',
  },
  {
    id: 'hurst', term: 'Hurst', en: 'Hurst exponent', aliases: ['Hurst 指数', 'H 指数', '反持续性', '随机游走'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: '衡量价格序列长期记忆：≈0.5 随机游走，<0.45 反持续/均值回归（利于网格），>0.55 偏趋势。',
    formula: 'τ(lag)=std(lnP[lag:]−lnP[:−lag])，对 ln τ 与 ln lag 回归取斜率，再做随机游走偏差校正：H=0.5+(raw−mean_rw)。',
    source: 'core/indicators_stats.py::hurst_exponent',
  },
  {
    id: 'ou', term: 'OU 半衰期', en: 'Ornstein-Uhlenbeck half-life', aliases: ['OU', 'Half-Life', 'Half Life', '半衰期', 'half_life', '均值回归速度', 'θ'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: '把对数价格偏离视为 OU 过程，偏离回归一半所需的天数；越短回归越快，但太短可能是噪声。',
    formula: 'Δy_t = a + b·y_{t−1}；θ = −b；half_life = ln2 / θ（b ≥ 0 记无回归）。',
    source: 'core/indicators_stats.py::half_life',
  },
  {
    id: 'atr', term: 'ATR', en: 'Average True Range', aliases: ['ATR', 'ATR14', 'ATR(14)%', '真实波幅', 'Wilder ATR', 'atr_pct'],
    module: 'metric', modules: ['screener', 'grid', 'backtest', 'metric'],
    definition: '真实波幅均值，衡量单日/单根 bar 的波动；本项目用 Wilder 平滑且 TR 含跳空缺口。',
    formula: 'TR=max(high−low, |high−prev_close|, |low−prev_close|)；种子=前 14 个 TR 均值，之后 ATR=(ATR×13+TR)/14。',
    source: 'core/metrics_canonical.py::wilder_atr',
  },
  {
    id: 'adx', term: 'ADX', en: 'Average Directional Index', aliases: ['趋势强度', 'DMI', 'ADX 趋势'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: 'Wilder DMI 体系的趋势强度：越低越震荡（利于网格），≥25 说明趋势偏强、网格易被套。',
    formula: '+DM=max(Δhigh,0) 且 >−DM；−DM=max(−Δlow,0) 且 >+DM；DX=100×|+DI−−DI|/(+DI+−DI)；ADX=Wilder(DX,14)。',
    source: 'core/indicators_stats.py::adx',
  },
  {
    id: 'ttm-squeeze', term: 'TTM Squeeze', en: 'TTM Squeeze', aliases: ['挤压', 'squeeze', '布林挤压', 'TTM', 'Trade The Market Squeeze'],
    module: 'grid', modules: ['grid', 'metric'],
    definition: '布林带完全落在 Keltner 通道内，表示波动压缩；常被视为变盘前的低波动状态。',
    formula: 'BOLL.upper < Keltner.upper 且 BOLL.lower > Keltner.lower；另有带宽百分位 ≤10% 的 squeeze 判定。',
    source: 'core/indicators_vol.py::compute_volatility',
  },
  {
    id: 'tpe', term: 'TPE', en: 'Tree-structured Parzen Estimator', aliases: ['贝叶斯优化', 'optuna', '参数搜索', 'sampler=tpe'],
    module: 'backtest', modules: ['backtest'],
    definition: 'optuna 的树结构 Parzen 估计采样器：用历史 trial 建模好/坏参数分布，优先采样更可能优秀的组合。',
    formula: '每轮用 l(x) / g(x) 密度比选择候选；startup_trials 次随机探索后进入 TPE；缺 optuna 时退化为网格搜索。',
    source: 'backtest5m/optimizer.py',
  },
  {
    id: 'is', term: 'IS', en: 'In-Sample', aliases: ['样本内', 'in-sample', '选参窗口'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: '用于选择参数的历史区间；所有 k/止损比较、TPE 搜索都只能看 IS。',
    formula: '滚动窗口前段；建格只使用窗口开始日之前的日线，禁止未来函数。',
    tip: '仅在样本内构思与调参，切忌把样本外结果反复反哺回参数微调。',
    source: 'backtest5m/service.py::_rolling_windows',
  },
  {
    id: 'oos', term: 'OOS', en: 'Out-of-Sample', aliases: ['样本外', 'out-of-sample', '验证窗口'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: '紧接 IS 之后、不参与选参的验证区间；用于检验参数是否过拟合。',
    formula: '滚动窗口后段；以 IS 选出的参数直接跑 OOS，不重新调参。',
    tip: '样本外应保持封存用于最终验收；一旦反复看 OOS 改参数，样本外即退化为样本内。',
    source: 'backtest5m/service.py::run_plateau',
  },
  {
    id: 'sharpe', term: 'Sharpe', en: 'Sharpe ratio', aliases: ['夏普', '夏普比率', 'sharpe_ratio'],
    module: 'backtest', modules: ['backtest', 'metric', 'research'],
    definition: '单位总波动的超额收益；越高说明风险调整后收益越好。',
    formula: 'Sharpe = mean(r) / std(r, ddof=1) × √243（内置口径）；quantstats 用 √252。',
    tip: '需结合最大回撤与样本长度共同评估，低波动窄窗口下的短期夏普极易虚高。',
    source: 'backtest5m/metrics.py::sharpe_ratio',
  },
  {
    id: 'sortino', term: 'Sortino', en: 'Sortino ratio', aliases: ['索提诺', '索提诺比率', '下行波动'],
    module: 'backtest', modules: ['backtest', 'metric', 'research'],
    definition: '只用下行波动作为分母的风险调整收益，不惩罚向上波动。',
    formula: 'Sortino = mean(r) / sqrt(mean(min(0,r)²)) × √243。',
    tip: '适合评估“上冲弹性大、下行回撤浅”的策略，避免把正向大涨误判为风险。',
    source: 'backtest5m/metrics.py::sortino_ratio',
  },
  {
    id: 'calmar', term: 'Calmar', en: 'Calmar ratio', aliases: ['卡玛', '卡玛比率', '收益回撤比'],
    module: 'backtest', modules: ['backtest', 'metric', 'research'],
    definition: '年化收益与最大回撤的比值，衡量每承受 1% 回撤换来多少年化收益。',
    formula: 'Calmar = total_annual_pct / |max_drawdown_pct|；回撤为 0 时记 0。',
    tip: '在震荡与网格策略上非常直观，通常 > 1.0 代表收益与极端回撤性价比较佳。',
    source: 'backtest5m/metrics.py::compute_metrics',
  },
  {
    id: 'mdd', term: 'MDD', en: 'Maximum Drawdown', aliases: ['最大回撤', 'max_drawdown', 'max_drawdown_pct', '回撤'],
    module: 'backtest', modules: ['backtest', 'metric', 'research'],
    definition: '权益曲线从历史峰值到后续谷值的最大跌幅；衡量最坏持有体验。',
    formula: 'MDD = max_t(1 − equity_t / peak_t)，结果以百分数展示（回撤为负向风险）。',
    tip: '决定实盘能否坚持到策略修复的生死线，通常应优先于纯收益率评估。',
    source: 'backtest5m/engine.py::run_backtest',
  },
  {
    id: 'pf', term: 'PF', en: 'Profit Factor', aliases: ['盈亏比', 'profit_factor', '总盈利/总亏损'],
    module: 'backtest', modules: ['backtest', 'metric', 'research'],
    definition: '总盈利与总亏损的比值；>1 表示盈利交易总额覆盖亏损交易总额。',
    formula: 'PF = gross_profit / gross_loss；没有亏损交易时返回 null（不伪造无穷大）。',
    tip: '需结合成交笔数与胜率共同评估，极少交易样本下的高盈亏比不具统计显著性。',
    source: 'backtest5m/metrics.py::compute_metrics',
  },
  {
    id: 'sigma-min', term: 'Σmin', en: 'sum of minimum weights', aliases: ['sigma min', 'sigma_min', '软重叠', '权重重叠', 'Σmin 权重'],
    module: 'overlap', modules: ['overlap', 'metric'],
    definition: '两只指数逐股权重取较小值后求和，最贴近真实敞口重合度；比单纯数量交集更能反映重叠。',
    formula: 'Σmin = Σ_{i∈A∩B} min(w_A,i, w_B,i)，计算前每只指数权重先归一化到合计 1。',
    source: 'core/overlap.py::compute_pairs',
  },
  {
    id: 'cw', term: 'C_w', en: 'weight coverage', aliases: ['Cw', '权重覆盖率', 'cw_a_b', 'cw_b_a', '双向覆盖率'],
    module: 'overlap', modules: ['overlap', 'metric'],
    definition: 'A 的交集成分占 A 全部权重的比例，反向同理；回答「A 有多大比例被 B 覆盖」。',
    formula: 'C_w(A→B)=Σ_{i∈A∩B} w_A,i；C_w(B→A)=Σ_{i∈A∩B} w_B,i。',
    source: 'core/overlap.py::compute_pairs',
  },
  {
    id: 'jaccard', term: 'Jaccard', en: 'Jaccard similarity', aliases: ['Jaccard 系数', '杰卡德', 'jac', '并集重合'],
    module: 'overlap', modules: ['overlap', 'metric'],
    definition: '交集大小除以并集大小，衡量两个成分集合的整体相似度，对只数敏感。',
    formula: 'Jaccard = |A∩B| / |A∪B|。',
    source: 'core/overlap.py::compute_pairs',
  },
  {
    id: 'nav', term: 'NAV', en: 'Net Asset Value', aliases: ['单位净值', '净值', 'nav'],
    module: 'track', modules: ['track', 'overlap', 'metric'],
    definition: '基金单位净值；ETF 申赎金额用「份额变化 × 当日 NAV」估算，NAV 缺失时才退回收盘价。',
    formula: 'amount_est = ΔS × NAV_T；nav_source 标记 nav / close。',
    source: 'core/etf_flow.py',
  },
  {
    id: 'mad', term: 'MAD', en: 'Median Absolute Deviation', aliases: ['中位绝对偏差', 'mad', '稳健离散度'],
    module: 'metric', modules: ['track', 'metric'],
    definition: '中位数绝对偏差：比标准差更抗极端值，用于计算稳健 z 分数。',
    formula: 'MAD = median(|x_i − median(x)|)；z = (x − median₆₀) / (1.4826 × MAD₆₀)。',
    source: 'core/etf_flow.py::robust_z',
  },
  {
    id: 'l1', term: 'L1', en: 'Level 1 signal', aliases: ['L1 信号', '单只 ETF 信号', '弱推断'],
    module: 'track', modules: ['track'],
    definition: '单只 ETF 的份额异动推断：变化率、P99 与金额同时达标；只说明一级市场申赎异常，不能识别投资者身份。',
    formula: '|z| ≥ 6 且 |r| ≥ P99 且 |ΔS×NAV_T| ≥ 10 亿元；方向取 r 的符号。',
    source: 'core/etf_flow.py',
  },
  {
    id: 'l2', term: 'L2', en: 'Level 2 signal', aliases: ['L2 信号', '组信号', '中推断'],
    module: 'track', modules: ['track'],
    definition: '同一指数组多只 ETF 同向异动，或组合计金额/稳健 z 同时达标的推断线索。',
    formula: '分支 A：同向 L1 只数 ≥2；分支 B：|z_group| ≥6 且 |F_group| > P99(|F_group|)（合格日 ≥60）。',
    source: 'core/etf_flow.py::SignalEngine',
  },
  {
    id: 'qfii', term: 'QFII', en: 'Qualified Foreign Institutional Investor', aliases: ['合格境外机构投资者', '外资机构', 'qfii'],
    module: 'track', modules: ['track'],
    definition: '合格境外机构投资者；在主力归因中归入「机构席位 / 公募 / QFII」这一类。',
    formula: '无独立公式；作为机构资金画像的一部分，与龙虎榜机构专用席位、成长宽基申赎一起观察。',
    source: 'core/main_force.py',
  },
  {
    id: 'ytm', term: 'YTM', en: 'Yield to Maturity', aliases: ['到期收益率', 'ytm', '税后 YTM'],
    module: 'screener', modules: ['screener', 'metric'],
    definition: '按当前价格买入并持有到期的年化收益率（税后现金流口径）；可转债筛选用它衡量债性保护。',
    formula: '求 r 使 price = Σ 税后票息/(1+r)^t + 到期赎回价/(1+r)^n；二分法求解，范围 [−0.95, 2.0]。',
    source: 'core/cb_engine.py::ytm',
  },
  {
    id: 'st', term: 'ST', en: 'Special Treatment', aliases: ['ST 股', '退市风险警示', '特别处理', '非 ST'],
    module: 'screener', modules: ['screener'],
    definition: '交易所对财务/规范异常公司实施的特别处理；A 股网格筛选硬性剔除 ST 与退市整理标的。',
    formula: '名称含 ST 或「退」即命中；涨跌停阈值默认 5%，但本系统筛选直接一票否决。',
    source: 'core/screen_rules.py::_name_is_st',
  },
  {
    id: 'etf', term: 'ETF', en: 'Exchange Traded Fund', aliases: ['场内 ETF', '交易型开放式指数基金', 'US ETF', '美股 ETF', 'etf'],
    module: 'screener', modules: ['screener', 'track', 'overlap'],
    definition: '交易所上市交易的指数基金；免印花税、无个股 ST/退市风险，是网格常用的底层标的。',
    formula: '费用：佣金双边；印花税 0；过户费 0；整手 100 份；T+1（跨境/债券 ETF 规则另计）。',
    source: 'core/screen_config.py',
  },
  {
    id: 'cb', term: 'CB', en: 'Convertible Bond', aliases: ['可转债', '转债', 'cb'],
    module: 'screener', modules: ['screener', 'grid', 'metric'],
    definition: '可转换为发行公司股票的公司债；有债底保护与股性弹性，但需防强赎与信用风险。',
    formula: '价格区间 95~125 元；转股/纯债溢价率 ≤30%；评级 ≥AA-；强赎进度 <10/15；1 手=10 张，T+0。',
    source: 'core/screen_config.py / core/cb_engine.py',
  },
  {
    id: 'csrf', term: 'CSRF', en: 'Cross-Site Request Forgery', aliases: ['跨站请求伪造', 'X-CSRF-Token', 'csrf token'],
    module: 'ops', modules: ['ops'],
    definition: '跨站请求伪造防护：写接口要求页面下发的 CSRF token 与 Origin 校验同时通过。',
    formula: '请求头 X-CSRF-Token == 页面 token；仅 /api/v1/ops/* 等写接口校验，token 8 小时有效。',
    source: 'api/app.py',
  },
  {
    id: 'wal', term: 'WAL', en: 'Write-Ahead Logging', aliases: ['预写日志', 'SQLite WAL', 'wal 模式'],
    module: 'ops', modules: ['ops'],
    definition: 'SQLite 预写日志模式：写先落 WAL 再回写主库，提升读写并发与崩溃恢复能力。',
    formula: 'PRAGMA journal_mode=WAL；synchronous=NORMAL；busy_timeout=5000；foreign_keys=ON。',
    source: 'db/connection.py',
  },
  {
    id: 'ssrf', term: 'SSRF', en: 'Server-Side Request Forgery', aliases: ['服务端请求伪造', 'webhook 校验', '内网地址'],
    module: 'ops', modules: ['ops'],
    definition: '服务端请求伪造防护：Webhook 等出站请求必须限制协议与目标地址，禁止访问内网/元数据端点。',
    formula: '只允许 https；解析结果不得是回环、链路本地、私网或云元数据地址；请求体里的 webhook_url 被忽略。',
    source: 'api/routers/ops.py',
  },
  {
    id: 'boll', term: 'BOLL', en: 'Bollinger Bands', aliases: ['布林带', '布林', 'boll_upper', 'boll_lower', '带宽'],
    module: 'grid', modules: ['grid', 'metric'],
    definition: '以移动均线为中轨、上下各 2 个标准差的波动通道；带宽压缩常用于识别低波动。',
    formula: 'mid=MA20；sd=总体标准差；upper=mid+2sd；lower=mid−2sd；bandwidth_pct=(upper−lower)/mid×100。',
    source: 'core/indicators_vol.py::bollinger',
  },
  {
    id: 'keltner', term: 'Keltner', en: 'Keltner Channel', aliases: ['肯特纳通道', 'keltner_upper', 'keltner_lower', 'EMA20'],
    module: 'grid', modules: ['grid', 'metric'],
    definition: '以 EMA20 为中轨、ATR 为宽度的通道；与布林带组合可判断波动压缩/扩张。',
    formula: 'EMA20 = 指数移动平均；upper = EMA20 + 2×ATR14；lower = EMA20 − 2×ATR14。',
    source: 'core/indicators_vol.py::compute_volatility',
  },
  {
    id: 'vol-of-vol', term: 'vol_of_vol', en: 'Volatility of Volatility', aliases: ['波动率的波动率', 'vol of vol', 'vol_of_vol_pct'],
    module: 'grid', modules: ['grid', 'metric'],
    definition: '滚动波动率序列自身的离散度，衡量波动率是否稳定；过高说明 regime 切换频繁。',
    formula: '先算滚动 20 日收益标准差序列，再取该序列标准差 × √243 × 100；不足 2 个窗口记 0。',
    source: 'core/indicators_vol.py::compute_volatility',
  },
  {
    id: 'plateau-score', term: 'plateau_score', en: 'plateau score', aliases: ['参数高原评分', '高原分', 'mean - stdev', '稳健得分'],
    module: 'backtest', modules: ['backtest'],
    definition: '参数高原的稳健性评分：偏好跨窗口均值高且波动小的参数区域，而不是孤立尖峰。',
    formula: '越大越好：mean(metric) − stdev(metric)；回撤类指标先取负：−(mean+stdev)。',
    source: 'backtest5m/metrics.py::plateau_score',
  },
  {
    id: 'pct-250', term: 'pct_250', en: '250-day percentile band', aliases: ['250 日分位箱体', 'P15', 'P85', '分位箱体', 'pct250'],
    module: 'grid', modules: ['grid'],
    definition: '用近 250 日收盘价的 15%/85% 分位构造区间，并用 0.5×ATR 外扩，抗单日插针。',
    formula: 'lower=max(P15−0.5ATR, P15×0.90)；upper=P85+0.5ATR。',
    source: 'backtest5m/grid.py::build_grid',
  },
  {
    id: 'median-atr', term: 'median_atr', en: 'median ± 3 ATR band', aliases: ['60 日中位数 ± 3×ATR', '中位数 ATR', 'median_3atr', 'median_atr'],
    module: 'grid', modules: ['grid'],
    definition: '以 60 日收盘中位数为轴、上下各 3 个 ATR 的区间；宽度随当前波动率自适应。',
    formula: 'lower=max(median60−3ATR, median60×0.70)；upper=median60+3ATR。',
    source: 'backtest5m/grid.py::build_grid',
  },
  {
    id: '60d-hl', term: '60d_hl', en: '60-day high/low band', aliases: ['近 60 日高低极值', '60 日高低点', '60d high low', 'range_low', 'range_high'],
    module: 'grid', modules: ['grid'],
    definition: '传统 60 日最高/最低点内缩 2% 的区间；对趋势和插针最敏感。',
    formula: 'lower=range_low×1.02；upper=range_high×0.98；区间宽度 <15% 时退回中轴 ±8%。',
    source: 'backtest5m/grid.py::build_grid',
  },
  {
    id: 'min-fee', term: 'min_fee', en: 'minimum commission', aliases: ['最低佣金', '最低手续费', '5 元佣金', 'min fee'],
    module: 'grid', modules: ['grid', 'backtest', 'research'],
    definition: '券商单笔最低佣金（常见 5 元）。小资金/少格数时它会显著抬高实际往返成本。',
    formula: 'commission=max(amount×fee_pct, min_fee)；成本覆盖率必须按每格金额评估，不能只看账户总资金。',
    source: 'backtest5m/engine.py::commission',
  },
  {
    id: 'p99', term: 'P99', en: '99th percentile', aliases: ['99 分位', 'p99', 'r_p99', '金额 P99'],
    module: 'track', modules: ['track', 'metric'],
    definition: '历史合格日的 99% 分位阈值；用于判断本次份额变化/金额是否显著超出常态。',
    formula: '单只 ETF：合格日 ≥250 用最近 250 日历史 P99，40~249 用冷启动 0.027；numpy.percentile(method="linear")。',
    source: 'core/etf_flow.py::p99',
  },
  {
    id: 'z-score', term: 'z-score', en: 'robust z-score', aliases: ['z 值', '稳健 z', 'robust_z', 'z_group', '标准分'],
    module: 'track', modules: ['track', 'metric'],
    definition: '用中位数与 MAD 标准化的稳健标准分；比普通 z 分数更抗极端值。',
    formula: 'z = (x − median) / (1.4826 × MAD)；MAD=0 时返回 null，不触发信号。',
    source: 'core/etf_flow.py::robust_z',
  },
  {
    id: 'double-low', term: '双低', en: 'double-low', aliases: ['双低值', 'double_low', 'Double Low', '低价低溢价'],
    module: 'screener', modules: ['screener', 'metric'],
    definition: '可转债「价格 + 转股溢价率×100」的合成指标；越低代表债性保护与股性弹性综合性价比越高。',
    formula: 'double_low = price + premium_rate × 100（premium_rate 为小数）。',
    source: 'core/cb_engine.py::double_low',
  },
  {
    id: 'pure-bond-premium', term: '纯债溢价率', en: 'pure bond premium', aliases: ['pure_bond_premium', '债底溢价', '纯债溢价'],
    module: 'screener', modules: ['screener', 'metric'],
    definition: '转债价格相对纯债价值的高估幅度；越低债底保护越厚，越高越依赖正股。',
    formula: 'pure_bond_premium = price / pure_bond_value − 1；筛选项要求 ≤30%。',
    source: 'core/cb_engine.py',
  },
  {
    id: 'redeem', term: '强赎', en: 'forced redemption', aliases: ['强制赎回', 'redeem_progress', '强赎进度', 'redeem_triggered'],
    module: 'screener', modules: ['screener'],
    definition: '正股连续达标触发发行人有条件赎回；一旦触发，转债上轨失效，应清仓移出池。',
    formula: '近 30 个交易日中收盘价 ≥ 转股价×130% 的天数 / 15；≥15 天触发，筛选要求进度 <10/15。',
    source: 'core/cb_engine.py::redeem_progress',
  },
  {
    id: 'stop-loss', term: '破网止损', en: 'stop loss', aliases: ['止损', 'stop_loss', '破网', '清仓'],
    module: 'grid', modules: ['grid', 'backtest'],
    definition: '价格跌破网格下沿一定比例后清仓并停止新交易，避免单边下跌无限补仓。',
    formula: 'stop_price = lower × (1 − stop_loss_pct/100)；0 表示关闭；触发后清仓并停止交易。',
    source: 'backtest5m/engine.py::run_backtest',
  },
  {
    id: 't-plus-1', term: 'T+1', en: 'T+1 settlement', aliases: ['T+1 交易', 'T+1 制度', 'T+1 Settlement', '当日买入不可卖', 't_plus', 'T+0'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: 'A 股/场内 ETF 当日买入的仓位当日不能卖出；可转债为 T+0。',
    formula: '按 trading_day 比较：买入日 < 当前日才可卖；可转债 lot_size=10、t_plus=0。',
    tip: 'T+1 品种下单前务必校验当日可用持仓，避免误卖当日新买入份额导致废单。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'limit-up', term: '一字板', en: 'one-word limit', aliases: ['涨跌停', '停牌', 'Suspension', 'limit up', 'limit down', 'price_limit_pct', '锁死'],
    module: 'backtest', modules: ['backtest', 'screener', 'research'],
    definition: '开盘即封死涨/跌停、全天 high==low 的 bar；回测中该 bar 不撮合，避免虚假成交。',
    formula: 'high==low 且相对前一交易日收盘涨跌幅达到 price_limit_pct（主板 9.9%、双创/可转债 19.9%、北交所 29.9%、ST 5%）。',
    tip: '回测撮合若忽略停牌与一字涨跌停，会系统性虚增抄底或止损成交收益。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'qfq', term: '前复权', en: 'forward adjustment', aliases: ['qfq', 'ADJUST_PREV', '复权', 'adjustflag=2', '复权因子'],
    module: 'screener', modules: ['screener', 'grid', 'research'],
    definition: '以当前价格为基准向前调整历史价格，消除分红送转造成的价格缺口；回测缓存优先 adjustflag=2。',
    formula: '历史价 × 复权因子；筛选/分析统一读取 bar_daily 前复权序列。',
    tip: '回测技术指标与相对价差比值时必须统一前复权口径，避免除权除息制造虚假跳空。',
    source: 'db/schema.sql / backtest5m/data.py',
  },
  {
    id: 'gap', term: '格距', en: 'grid gap', aliases: ['gap', 'gap_pct', '网格间距', '间距'],
    module: 'grid', modules: ['grid', 'backtest'],
    definition: '相邻网格档位的价格距离（%）；由 k×ATR% 与成本门槛取大，并受最大间距封顶。',
    formula: 'gap=max(k×ATR14%, min_gap)，min_gap=spread+2×slippage+round_trip_cost+0.15%；再 min(gap, max_gap_pct)。',
    source: 'backtest5m/grid.py::build_grid',
  },
  {
    id: 'cost-cover', term: '成本覆盖率', en: 'cost coverage', aliases: ['cost_cover', '覆盖倍数', '单格利润覆盖成本'],
    module: 'screener', modules: ['screener', 'grid'],
    definition: '单格价差能覆盖多少次往返成本；低于 2 倍说明扣费后利润太薄，硬过滤直接淘汰。',
    formula: 'cost_cover = step_pct / round_trip_cost_pct；阈值 min_cost_cover=2。',
    source: 'core/screen_rules.py::plan_for',
  },
  {
    id: 'plateau', term: '参数高原', en: 'parameter plateau', aliases: ['参数稳健性', '高原', '孤峰', 'Plateau vs Spike', '网格热力图', '参数扫描'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: '对 k×止损 做网格/TPE 扫描，寻找连片稳健区域，而不是只看单个最优点。',
    formula: '跨滚动窗口聚合每个 (k, stop) 的指标，用 plateau_score 排序；锁定众数参数后再做 63 日盲测。',
    tip: '实盘应选择相邻参数皆稳健的高原中心，坚决放弃仅在单一小数点尖峰盈利的孤峰极值。',
    source: 'backtest5m/service.py::run_plateau',
  },
  {
    id: 'lookahead', term: '未来函数', en: 'look-ahead bias', aliases: ['lookahead', 'Lookahead Bias', '前视偏差', '未来数据'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: '回测中使用了当时还不可知的数据，会系统性高估收益；本系统用窗口开始日之前的日线严格规避。',
    formula: '建格只用 t0 之前的日线；锚定价固定为窗口前最后收盘；OOS/盲测不重新调参。',
    tip: '实盘效果归零的头号原因；信号计算与建格务必严格使用 t−1 已收盘数据。',
    source: 'backtest5m/service.py::_blind_test',
  },
  {
    id: 'blind-test', term: 'Blind Test', en: 'holdout / blind test', aliases: ['盲测', 'holdout', 'final_blind_days', '最终盲测', '63 日盲测', 'blind'],
    module: 'backtest', modules: ['backtest', 'research'],
    definition: '最后预留、完全不参与任何参数选择的区间；用于验收参数在「未来」的真实表现。',
    formula: '默认 final_blind_days=63；锁定 k/止损后一次性跑完，不回头调参。',
    source: 'backtest5m/service.py::_blind_test',
  },
  {
    id: 'turnover', term: '换手率', en: 'turnover', aliases: ['turnover', '换手', '策略换手率', 'Portfolio Turnover', '成交额/流通市值'],
    module: 'screener', modules: ['screener', 'metric', 'research'],
    definition: '成交活跃度相对可流通规模的比值；筛选打分偏好「不太冷、不过热」的区间。',
    formula: 'turnover 为小数比例；打分理想值 ETF≈1.5%、股票≈3%，偏离越远分越低。',
    tip: '策略维度上等于周期累计成交金额除以平均净值；换手率过高意味着策略对滑点与费率极度脆弱。',
    source: 'core/screen_rules.py::_sub_scores_stock',
  },
  {
    id: 'slippage', term: '滑点', en: 'slippage', aliases: ['slippage_pct', '成交滑点', '交易摩擦', '盘口点差', 'Spread', 'Bid-Ask Spread'],
    module: 'backtest', modules: ['backtest', 'grid', 'research'],
    definition: '理论价与真实成交价的差；回测按单边百分比模拟，买入上浮、卖出下调。',
    formula: '买入成交价=价格×(1+slip)；卖出=价格×(1−slip)；同时进入 min_gap 的成本门槛。',
    tip: '包含买一卖一盘口点差与市场冲击；零滑点回测往往严重高估小格距与短线策略。',
    source: 'backtest5m/engine.py::run_backtest',
  },
  {
    id: 'year-242', term: '242', en: '242 trading days', aliases: ['√242', 'sqrt(242)', '年化波动率基准', 'A_SHARE_YEAR_DAYS'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: 'A 股年化波动率的交易日基准：筛选页与跨页面展示的 vol_ann 使用 242。',
    formula: 'vol_ann_pct = std(logret₂₅₀, ddof=1) × √242 × 100。',
    source: 'core/metrics_canonical.py',
  },
  {
    id: 'year-243', term: '243', en: '243 trading days', aliases: ['√243', 'sqrt(243)', '网格间距口径', '内置年化'],
    module: 'metric', modules: ['grid', 'backtest', 'metric'],
    definition: '历史遗留的网格间距/内置回测年化基准：sigma_annual 与 backtest5m 内置指标使用 243。',
    formula: 'sigma_annual_pct = std(simple_ret) × √243 × 100；内置 CAGR/Sharpe 也按 243 折算。',
    source: 'core/indicators_vol.py / backtest5m/metrics.py',
  },
  {
    id: 'year-252', term: '252', en: '252 trading days', aliases: ['√252', 'sqrt(252)', 'quantstats 口径', '美股年化'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: 'quantstats 默认年化基准；与内置 243 口径不同，结果需看 metrics_engine 标记。',
    formula: 'quantstats 的 CAGR/Sharpe/Volatility 默认 ×√252；装了 quantstats 时 summary.metrics_engine=quantstats。',
    source: 'backtest5m/service.py::_quantstats_summary',
  },
  {
    id: 'aic', term: 'AIC', en: 'Akaike Information Criterion', aliases: ['赤池信息准则', 'maxlag=5', '滞后阶数', 'aic'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: '赤池信息准则：在拟合优度与参数个数之间取平衡，用于 ADF 回归自动选择滞后阶数。',
    formula: 'AIC = n·ln(RSS/n) + 2k；ADF 在 0~5 阶中选 AIC 最小的滞后（maxlag=5）。',
    source: 'core/indicators_stats.py::adf_tau',
  },
  {
    id: 'rs-rw', term: 'R/S / RW', en: 'Rescaled Range / Random Walk', aliases: ['R/S', 'RW', '重标极差', '随机游走', 'random walk'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: '重标极差法 / 随机游走；系统用固定种子模拟随机游走，对简化 Hurst 估计做偏差校正。',
    formula: '200 次 RW 模拟得到 H_raw 的均值 mean_rw；校正后 H = 0.5 + (H_raw − mean_rw)。',
    source: 'core/indicators_stats.py::_rw_calibration',
  },
  {
    id: 'ar1', term: 'AR(1)', en: 'First-Order Autoregressive', aliases: ['ar1_b', '一阶自回归', '回归系数', 'AR1'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: '一阶自回归模型；回归系数 b<0 表示存在均值回归，是 OU 半衰期与筛选硬过滤的基础。',
    formula: 'Δy_t = a + b·y_{t−1}；b ≥ 0 视为无回归，half_life=ln2/(−b)。',
    source: 'core/indicators_stats.py::half_life',
  },
  {
    id: 'hv', term: 'HV', en: 'Historical Volatility', aliases: ['vol_ann', '历史年化波动率', '年化波动', '年化波动率', 'Annualized Volatility', 'historical volatility'],
    module: 'metric', modules: ['screener', 'grid', 'metric', 'research'],
    definition: '历史年化波动率：近 250 日对数收益标准差按 √242 年化；跨页面展示统一用该口径。',
    formula: 'HV = std(log(C_t/C_{t−1}), ddof=1) × √242 × 100。',
    tip: '高波动策略即便长期期望为正，中途净值剧烈起伏也容易引发心态失衡而中途弃跑。',
    source: 'core/metrics_canonical.py',
  },
  {
    id: 'tr', term: 'TR', en: 'True Range', aliases: ['真实波幅', 'true range', 'TR_t'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: '真实波幅：当日高低差与跳空缺口三者取最大，是 Wilder ATR 的输入。',
    formula: 'TR_t = max(H_t−L_t, |H_t−C_{t−1}|, |L_t−C_{t−1}|)。',
    source: 'core/metrics_canonical.py::wilder_atr',
  },
  {
    id: 'di-dx', term: '+DI / -DI / DX', en: 'Plus/Minus Directional Indicator / Directional Index', aliases: ['+DI', '-DI', 'DX', '方向指标', '动向值', 'DMI'],
    module: 'metric', modules: ['screener', 'metric'],
    definition: 'Wilder DMI 体系中的上升/下降方向指标与动向值；对 DX 再做 Wilder 平滑得到 ADX。',
    formula: '+DI=100×Wilder(+DM)/ATR；−DI=100×Wilder(−DM)/ATR；DX=100×|+DI−−DI|/(+DI+−DI)。',
    source: 'core/indicators_stats.py::adx',
  },
  {
    id: 'ema-ma', term: 'EMA / MA', en: 'Exponential / Simple Moving Average', aliases: ['EMA', 'MA', '指数移动平均', '简单移动平均'],
    module: 'metric', modules: ['grid', 'screener', 'metric'],
    definition: '指数移动平均（近期权重更高）与简单移动平均；BOLL 用 MA20，Keltner 用 EMA20。',
    formula: 'EMA_t=α·x_t+(1−α)·EMA_{t−1}，α=2/(N+1)；MA_N=最近 N 个收盘价均值。',
    source: 'core/indicators_vol.py::ema',
  },
  {
    id: 'ch-width-slope', term: 'ch_width / slope_ann', en: 'Channel Width / Annualized Slope', aliases: ['ch_width', 'slope_ann', '通道宽度', '年化斜率'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: '250 日分位通道宽度与对数价格趋势的年化斜率；前者衡量震荡空间，后者衡量单边倾向。',
    formula: 'ch_width=(P80−P20)/P50；slope_ann = polyfit(t, ln P_t, 1)[0] × 242。',
    source: 'core/indicators_stats.py',
  },
  {
    id: 'percentiles', term: 'P15 / P20 / P50 / P80 / P85', en: 'Percentiles', aliases: ['P15', 'P20', 'P50', 'P80', 'P85', '分位数', 'percentile'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: '近 250 日收盘价的历史分位：P15/P85 用于 pct_250 区间，P20/P50/P80 用于筛选箱体与中轴。',
    formula: 'P_q = percentile(close₂₅₀, q)；pct_250 用 15/85，通道宽度用 P20/P50/P80。',
    source: 'core/indicators_stats.py / backtest5m/grid.py',
  },
  {
    id: 'rating', term: 'AAA ~ D', en: 'Credit Rating', aliases: ['评级', '信用评级', 'AA-', 'rating_rank', 'credit rating'],
    module: 'screener', modules: ['screener'],
    definition: '债券主体/债项信用评级；评级越低折现率越高、债底保护越薄，筛选要求 AA- 及以上。',
    formula: 'RATING_RANK 映射 AAA=9 … AA-=6 … D=−10；硬过滤要求 rating_rank ≥ 6。',
    source: 'core/screen_config.py',
  },
  {
    id: 'ohlc', term: 'OHLC', en: 'Open, High, Low, Close', aliases: ['开高低收', 'K 线四价', 'OHLCV', 'K 线', 'open/high/low/close'],
    module: 'backtest', modules: ['backtest', 'ops', 'research'],
    definition: 'K 线四价；5 分钟回测用它近似单根 bar 内的价格路径。',
    formula: '阳线按 open→low→high→close，阴线按 open→high→low→close 推断触发顺序。',
    tip: '日线 OHLC 无法还原盘中先涨后跌还是先跌后涨的真实路径，高频/网格策略应下钻分钟线。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'tick-lot', term: 'Tick / Lot', en: 'Tick Size / Trading Lot', aliases: ['tick', 'lot', 'tick_size', 'lot_size', '最小变动价位', '整手', '一手', 'Board Lot'],
    module: 'grid', modules: ['screener', 'grid', 'backtest', 'research'],
    definition: '最小变动价位与每手最小交易单位；决定档位取整与每格可买数量。',
    formula: '股票 tick=0.01、lot=100 股；ETF/可转债 tick=0.001；可转债 lot=10 张。',
    tip: '回测不按整手取整会导致小资金实盘仓位与预期严重失真。',
    source: 'backtest5m/grid.py / core/screen_rules.py',
  },
  {
    id: 'adjustment', term: 'qfq / none', en: '前复权 / 不复权', aliases: ['qfq', 'none', '前复权', '不复权', 'adjustflag=2'],
    module: 'backtest', modules: ['backtest', 'ops', 'screener'],
    definition: '行情复权口径：股票/ETF 用前复权消除分红送转缺口；可转债用不复权。',
    formula: '缓存读取优先 adjustflag=2；历史价 × 复权因子。',
    source: 'backtest5m/data.py',
  },
  {
    id: 'k', term: 'k', en: 'Grid Step Multiplier', aliases: ['K 值', '网格密度', 'k_values', '格距系数', 'grid step multiplier'],
    module: 'grid', modules: ['grid', 'backtest'],
    definition: '网格密度系数：k 越大格距越宽、档位越少；k 越小格越密、交易越频繁。',
    formula: 'gap_target = k × ATR14%；默认 k=0.7，参数高原扫描范围 0.5~1.5。',
    source: 'backtest5m/grid.py::build_grid',
  },
  {
    id: 'exposure', term: 'exposure_pct', en: 'Capital Exposure', aliases: ['exposure', '持仓暴露', '资金暴露', 'capital exposure'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '最大持仓成本相对初始资金的比例，衡量资金使用强度而非平均仓位。',
    formula: 'exposure_pct = max_position_cost / capital × 100%。',
    source: 'backtest5m/metrics.py::compute_metrics',
  },
  {
    id: 'small-n', term: 'suppressed: small_n', en: 'Small-Sample Suppression', aliases: ['small_n', '小样本抑制', 'suppressed', 'small sample'],
    module: 'overlap', modules: ['overlap'],
    definition: '小样本抑制：交集或单边差集只有 1~2 只时隐藏权重类指标，防止反推单只成分权重。',
    formula: '交集或差集元素数 1~2 → 相关权重指标置 null，标 suppressed="small_n"。',
    source: 'core/overlap.py',
  },
  {
    id: 'delta-s', term: 'ΔS', en: 'Delta Shares', aliases: ['delta_s', '份额变化', 'ΔS_T', 'delta shares'],
    module: 'track', modules: ['track', 'metric'],
    definition: 'ETF 当日相对前一交易日定稿份额的变化量；是 L1/L2 申赎推断的起点。',
    formula: 'ΔS_T = S_T − S_{T−1}；r_T = ΔS_T/S_{T−1}；F_T = ΔS_T × NAV_T。',
    source: 'core/etf_flow.py',
  },
  {
    id: 'api-json', term: 'API / JSON', en: 'Application Programming Interface', aliases: ['API', 'JSON', 'api/v1', '统一信封', 'envelope'],
    module: 'ops', modules: ['ops'],
    definition: '前后端 HTTP 接口与 JSON 数据格式；全站统一成功/失败信封，前端只消费 API。',
    formula: '成功 {ok:true, data, meta}；失败 {ok:false, error:{code, message}}。',
    source: 'api/app.py',
  },
  {
    id: 'sqlite', term: 'SQLite', en: 'SQLite', aliases: ['sqlite3', '嵌入式数据库', 'finhub.db', 'intraday.sqlite3'],
    module: 'ops', modules: ['ops', 'backtest'],
    definition: '嵌入式关系数据库；业务主库与 5 分钟缓存库分离，后者严格只读。',
    formula: 'WAL、synchronous=NORMAL、busy_timeout=5000、foreign_keys=ON；5m 缓存 mode=ro。',
    source: 'db/connection.py',
  },
  {
    id: 'ttl', term: 'TTL', en: 'Time To Live', aliases: ['缓存有效期', 'time to live', 'ttl', 'cache ttl'],
    module: 'ops', modules: ['ops'],
    definition: '行情/K 线/筛选结果的内存缓存有效期；过期后按 cache-aside 重新拉取。',
    formula: '行情快照短 TTL、K 线中 TTL；具体秒数由 services/cache.py 与配置决定。',
    source: 'services/cache.py',
  },
  {
    id: 'rps-429', term: 'RPS / 429 / Retry-After', en: 'Requests Per Second / Too Many Requests', aliases: ['RPS', '429', 'Retry-After', '限流', '退避', 'rate limit'],
    module: 'ops', modules: ['ops', 'backtest'],
    definition: '入口限流与退避：nginx 限制每秒请求数，超限返回 429，客户端按 Retry-After 或指数退避重试。',
    formula: 'nginx 10r/s、burst=30、limit_conn=20；Retry-After 上限 30s 或 1/2/4/8s + 0~0.5s 抖动，最多 5 次。',
    source: 'sources/http.py / utils/retry.py',
  },
  {
    id: 'kpi-csv', term: 'KPI / CSV', en: 'Key Performance Indicator / Comma-Separated Values', aliases: ['KPI', 'CSV', '指标卡', '导出', 'comma separated'],
    module: 'ops', modules: ['ops', 'screener'],
    definition: '关键指标卡片与筛选结果导出格式；CSV 与页面共享同一套百分数/单位口径。',
    formula: 'KPI 卡片展示聚合指标；CSV 导出筛选结果，百分数字段以 _pct 结尾。',
    source: 'web/static/js/pages/overview.js / api/routers/screener.py',
  },
  {
    id: 'data-providers', term: 'BaoStock / fuyao / iFinD / csindex', en: 'External Data Providers', aliases: ['BaoStock', 'fuyao', 'iFinD', 'csindex', '腾讯', 'tencent', '东方财富'],
    module: 'ops', modules: ['ops'],
    definition: '仓库接入的外部行情/指数权重数据源；按能力链自动降级，上游失败不拖垮页面。',
    formula: '报价/日 K：tencent→fuyao→iFinD；5 分钟：BaoStock→东方财富→腾讯；指数权重：csindex/国证。',
    source: 'sources/registry.py',
  },
  {
    id: 'hypothesis', term: '策略假设', en: 'Hypothesis', aliases: ['交易假设', '策略逻辑', 'economics rationale'],
    module: 'research', modules: ['research', 'screener'],
    definition: '交易规则背后的经济学、市场微观结构或行为金融学逻辑（如区间均值回归、波动率收敛或动量延续）。',
    tip: '没有清晰经济逻辑支撑的历史规律，绝大多数只是数据噪声带来的巧合。',
    source: '量化研究方法论 · 策略构思',
  },
  {
    id: 'universe', term: '标的池', en: 'Universe', aliases: ['股票池', '资产池', '证券池'],
    module: 'research', modules: ['research', 'screener'],
    definition: '策略允许筛选与交易的证券集合，例如沪深 300 成分股、高流动性 ETF 池或符合条款约束的可转债池。',
    tip: '标的池流动性不足会导致实盘滑点飙升、挂单难以成交或冲击成本失控。',
    source: '量化研究方法论 · 策略构思',
  },
  {
    id: 't-plus-0', term: 'T+0 品种', en: 'T+0 Intraday', aliases: ['T+0 交易', '日内回转', '跨境 ETF', '可转债 T+0'],
    module: 'research', modules: ['research', 'grid', 'backtest'],
    definition: '支持当日买入当日卖出的场内品种，如可转债、跨境 ETF、黄金/商品 ETF 及债券/货币 ETF。',
    tip: '适合闲置资金现金管理或高流动性日内波段，但仍需严格核验最低佣金与买卖点差。',
    source: 'A 股交易制度 · 品种规则',
  },
  {
    id: 'core-position-swing', term: '底仓做 T', en: 'Core-Position Swing', aliases: ['做 T', '日内底仓回转', '高抛低吸'],
    module: 'research', modules: ['research', 'grid'],
    definition: '在 T+1 股票上预先持有一定底仓，利用昨日已可用份额配合日内波动高抛低吸，以摊低持仓成本。',
    tip: '单边牛市容易过早卖飞底仓，单边熊市则会面临底仓持续浮亏与加仓套牢风险。',
    source: '量化研究方法论 · 仓位执行',
  },
  {
    id: 'survivorship-bias', term: '幸存者偏差', en: 'Survivorship Bias', aliases: ['生存者偏差', '退市偏差', 'survivorship'],
    module: 'research', modules: ['research', 'screener', 'backtest'],
    definition: '仅使用当前仍在上市或仍在指数内的标的回测历史，遗漏历史退市、停牌清退或调出成分的标的，从而高估策略收益。',
    tip: '多标的选股与指数轮动回测应尽量使用历史时点成分快照或全市场历史样本。',
    source: '量化研究方法论 · 数据工程',
  },
  {
    id: 'baseline', term: '基线模型', en: 'Baseline', aliases: ['基准策略', '基线策略', '对照基线'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '用于横向对照的最简原始策略版本（如不加任何增强因子的固定等比网格），用来衡量后续改动的真实增量价值。',
    tip: '一切复杂模块与增强规则都必须先在样本内外稳定跑赢基线模型，才能考虑保留。',
    source: '量化研究方法论 · 成本建模',
  },
  {
    id: 'benchmark', term: '业绩基准', en: 'Benchmark', aliases: ['比较基准', '买入持有', 'Buy and Hold', 'B&H'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '衡量策略风险调整后价值的参照对象，通常取标的自身买入持有（Buy & Hold）或宽基指数（如沪深 300）。',
    tip: '如果策略长期既跑不赢简单买入持有、回撤又更大，说明策略并未创造有效价值。',
    source: '量化研究方法论 · 成本建模',
  },
  {
    id: 'explicit-costs', term: '显性交易成本', en: 'Explicit Costs', aliases: ['交易税费', '显性成本', '佣金印花税'],
    module: 'research', modules: ['research', 'grid', 'backtest'],
    definition: '结算账单明确扣除的硬性费用，包括券商买卖佣金、过户费以及 A 股股票卖出端 0.05% 印花税。',
    formula: '显性往返成本 = 买入佣金 + 卖出佣金 + 双边过户费 + 卖出印花税（股票适用）',
    tip: '重点关注最低佣金门槛（常见 1 元或 5 元），单格金额过小或交易过频极易被最低佣金吞噬利润。',
    source: '量化研究方法论 · 成本建模',
  },
  {
    id: 'backtest', term: '回测', en: 'Backtest', aliases: ['历史回测', '策略回测', 'historical simulation'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '在历史行情数据上严格按撮合与成本规则模拟执行策略，以评估收益、回撤、胜率与资金利用率。',
    tip: '历史回测通过只是策略上线的必要条件，绝不是实盘必然盈利的保证。',
    source: 'backtest5m/service.py',
  },
  {
    id: 'walk-forward', term: '滚动前推检验', en: 'Walk-Forward Analysis', aliases: ['Walk-Forward', 'WFA', '滚动窗口验证', '样本外滚动验证'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '按时间轴滚动切分多个连续窗口，每段用历史样本内选参、锁定后直接投入下一段样本外运行，模拟实盘定期迭代。',
    formula: '窗口序列 = [(IS_1 → OOS_1), (IS_2 → OOS_2), ...] + 最终盲测段',
    tip: '能有效暴露静态参数无法适应行情切换的问题，是衡量策略跨周期适应性的关键手段。',
    source: 'backtest5m/plateau_runner.py',
  },
  {
    id: 'ablation-study', term: '消融实验', en: 'Ablation Study', aliases: ['控制变量实验', '单因子消融', 'ablation'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '借鉴实验科学的控制变量法：以基线为对照，每次仅开启或关闭单个模块/因子，量化该因子的边际收益与回撤贡献。',
    formula: '因子边际贡献 Δ = Metric(Baseline + Factor_i) − Metric(Baseline)',
    tip: '严禁将多个未经拆解验证的改动一次性打包上线，否则正负效应互相掩盖、难以定位失效原因。',
    source: '量化研究方法论 · 验证与防过拟合',
  },
  {
    id: 'overfitting', term: '过拟合', en: 'Overfitting', aliases: ['过度拟合', '曲线拟合', 'curve fitting'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '策略参数过多或条件分支过于琐碎，连历史行情中的随机噪声也一并拟合，导致样本内极美而样本外大幅失效。',
    tip: '自由度越高、特例规则越多，过拟合概率呈指数级上升；优先选择结构简洁且处于参数高原的规则。',
    source: '量化研究方法论 · 验证与防过拟合',
  },
  {
    id: 'data-snooping', term: '数据窥探偏差', en: 'Data Snooping Bias', aliases: ['多重检验偏差', 'Data Snooping', 'Multiple Testing', 'p-hacking'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '在同一份历史数据上反复暴力穷举成百上千组参数或策略变体，最后只挑选表现最优的一组展示，把运气误当实力。',
    tip: '“百里挑一”的回测极值大概率只是抽中了幸运随机数，必须依赖独立样本外与最终盲测进行约束。',
    source: '量化研究方法论 · 验证与防过拟合',
  },
  {
    id: 'cagr', term: 'CAGR', en: 'Compound Annual Growth Rate', aliases: ['年化收益率', '复合年化收益率', 'annual_return_pct'],
    module: 'research', modules: ['research', 'backtest', 'metric'],
    definition: '复合年化增长率：将多期累计复利收益按交易日基准折算为一年的平均复利增速，便于不同时长策略横向比较。',
    formula: 'CAGR = (final_equity / initial_capital)^(N_year / trading_days) − 1',
    tip: '仅持续数周的短期年化极易失真放大，短周期回测或仿真应直接关注累计收益率与绝对回撤。',
    source: 'backtest5m/metrics.py',
  },
  {
    id: 'recovery-duration', term: '水下修复期', en: 'Drawdown Recovery Duration', aliases: ['最大回撤修复期', '水下天数', 'Recovery Duration', 'Underwater Period'],
    module: 'research', modules: ['research', 'backtest', 'metric'],
    definition: '净值自历史峰值回落起，直至重新创出历史新高所经历的交易日数，衡量投资者承受“水下煎熬”的时间成本。',
    formula: 'Recovery Duration = t_new_high − t_peak（尚未创新高时记为当前持续水下天数）',
    tip: '即便最终能回本，长达 1~3 年的水下修复期也足以让绝大多数个人投资者中途止损离场。',
    source: '量化研究方法论 · 绩效指标',
  },
  {
    id: 'win-rate-payoff', term: '胜率与单笔盈亏比', en: 'Win Rate & Payoff Ratio', aliases: ['胜率', '单笔盈亏比', 'Win Rate', 'Payoff Ratio', '赔率'],
    module: 'research', modules: ['research', 'backtest', 'metric'],
    definition: '胜率指盈利平仓次数占总平仓次数的比例；单笔盈亏比指平均每笔盈利金额与平均每笔亏损金额的比值，两者共同决定数学期望。',
    formula: '单笔期望 = 胜率 × 平均盈利 − (1 − 胜率) × 平均亏损；单笔盈亏比 = 平均盈利 / 平均亏损',
    tip: '高胜率策略最怕一次极端单边黑天鹅吞噬数月利润；低胜率高赔率策略最怕连续小亏消磨执行纪律。',
    source: '量化研究方法论 · 绩效指标',
  },
  {
    id: 'alpha-beta', term: 'Alpha 与 Beta', en: 'Alpha & Beta', aliases: ['Alpha', 'Beta', '超额收益', '市场暴露', 'α', 'β'],
    module: 'research', modules: ['research', 'backtest', 'metric'],
    definition: 'Beta 衡量策略随市场或标的基准波动而获得的系统性暴露收益；Alpha 是剥离 Beta 暴露后的纯策略超额收益。',
    formula: 'R_p − R_f = α + β × (R_b − R_f) + ε',
    tip: '牛市里赚到的钱如果几乎全来自 Beta，熊市来临时往往会原封不动回吐。',
    source: '量化研究方法论 · 归因分析',
  },
  {
    id: 'information-ratio', term: '信息比率 IR', en: 'Information Ratio', aliases: ['IR', '信息比率', 'Information Ratio', '跟踪误差'],
    module: 'research', modules: ['research', 'backtest', 'metric'],
    definition: '年化超额收益除以超额收益标准差（跟踪误差），衡量策略稳定跑赢业绩基准的效率。',
    formula: 'IR = (R_p − R_b)_ann / TrackingError_ann；TE = std(r_p − r_b) × √N_year',
    tip: '一般认为样本外长期 IR > 0.5 才具备较为稳健的持续超额获取能力。',
    source: '量化研究方法论 · 归因分析',
  },
  {
    id: 'fee-to-gross-profit', term: '佣金占毛利比', en: 'Fee / Gross Profit', aliases: ['费用占毛利比', '摩擦损耗率', 'Fee Ratio'],
    module: 'research', modules: ['research', 'grid', 'backtest'],
    definition: '回测或实盘周期内总交易税费（含佣金、印花税、过户费）占已实现毛盈利的百分比，用于体检策略摩擦耗损。',
    formula: 'Fee / Gross Profit = total_fees / gross_realized_profit × 100%',
    tip: '若该比例长期高于 25%，说明策略处于重度摩擦耗损区，应优先调大格距或降低交易频率。',
    source: '量化研究方法论 · 归因分析',
  },
  {
    id: 'regime-attribution', term: '行情状态归因', en: 'Regime Attribution', aliases: ['市场状态归因', '牛熊震荡归因', 'Regime'],
    module: 'research', modules: ['research', 'backtest'],
    definition: '将策略历史净值按牛市、震荡市、熊市或高/低波动状态拆段统计收益与回撤，识别策略的舒适区与天敌环境。',
    tip: '提前摸清策略在哪些行情里必然承压，实盘遭遇逆风周期时才不会误判策略永久失效。',
    source: '量化研究方法论 · 归因分析',
  },
  {
    id: 'paper-trading', term: '仿真 / 模拟盘', en: 'Paper Trading', aliases: ['仿真交易', '模拟盘', '虚拟盘', 'Sim Trading'],
    module: 'research', modules: ['research', 'ops'],
    definition: '接入真实实时行情但使用虚拟资金账户撮合的准实盘演练阶段，用于验证策略代码稳定性、定时调度与订单状态机。',
    tip: '仿真撮合通常假设盘口深度充足且排队顺畅，实盘成交体验往往比模拟盘更保守。',
    source: '量化研究方法论 · 实盘运维',
  },
  {
    id: 'reconciliation', term: '实盘回测对齐', en: 'Reconciliation', aliases: ['实盘对账', '回测对齐', '信号一致性审计'],
    module: 'research', modules: ['research', 'ops'],
    definition: '定期将实盘/仿真盘真实成交记录与同期行情重跑回测结果逐笔比对的日常审计流程。',
    tip: '若同期收益或成交点位偏差超过 1%，通常意味着复权口径、信号时序、停牌处理或滑点估计存在漏洞。',
    source: '量化研究方法论 · 实盘运维',
  },
  {
    id: 'kill-switch', term: '风控熔断', en: 'Kill Switch', aliases: ['熔断机制', '紧急停机', '最大亏损保护', '仓位硬上限'],
    module: 'research', modules: ['research', 'ops', 'grid'],
    definition: '当账户触发预设极端回撤、连续异常报单或单标的持仓上限阈值时，自动停止新开仓甚至执行风控减仓的硬闸门。',
    tip: '个人单标的网格务必配置最大持仓上限与破网熔断，防止极端连续阴跌导致仓位失控。',
    source: '量化研究方法论 · 实盘运维',
  },
];
export function moduleLabel(id) {
  return MODULE_LABELS[id] || id;
}

export function normalizeQuery(value) {
  return String(value == null ? '' : value).trim().toLowerCase();
}

function termSearchText(item) {
  return [
    item.id,
    item.term,
    item.en || '',
    (item.aliases || []).join(' '),
    item.definition,
    item.formula || '',
    item.tip || '',
    item.source || '',
  ]
    .join(' ')
    .toLowerCase();
}

/**
 * 纯函数：按关键词与模块过滤词条，供页面与 Node 侧测试共用。
 * 关键词匹配 id/中文名/英文名/别名/释义/公式/口径来源，大小写不敏感并 trim；
 * moduleId 为 'all'（或空）时不过滤模块，非法模块返回空列表而不是抛错。
 */
export function filterGlossary(query, moduleId = 'all', glossary = GLOSSARY) {
  const key = normalizeQuery(query);
  const mod = moduleId || 'all';
  return glossary.filter((item) => {
    const moduleOk = mod === 'all' || (item.modules || [item.module]).includes(mod);
    if (!moduleOk) return false;
    if (!key) return true;
    return termSearchText(item).includes(key);
  });
}

export function resolveTermId(raw) {
  const key = normalizeQuery(raw);
  if (!key) return null;
  const exact = GLOSSARY.find((item) => item.id.toLowerCase() === key);
  if (exact) return exact.id;
  const byTerm = GLOSSARY.find(
    (item) => item.term.toLowerCase() === key || (item.en || '').toLowerCase() === key,
  );
  if (byTerm) return byTerm.id;
  const byAlias = GLOSSARY.find((item) =>
    (item.aliases || []).some((alias) => alias.toLowerCase() === key),
  );
  return byAlias ? byAlias.id : null;
}

export function resolveSectionId(raw) {
  const key = normalizeQuery(raw);
  if (!key) return null;
  return SECTION_ALIASES[key] || null;
}
