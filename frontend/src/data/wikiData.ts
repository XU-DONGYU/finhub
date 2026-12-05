export interface WikiModule {
  id: string;
  label: string;
}

export interface WikiChapter {
  sec: string;
  label: string;
  short: string;
}

export interface WikiGlossaryItem {
  id: string;
  term: string;
  en?: string;
  aliases?: string[];
  module: string;
  modules?: string[];
  definition: string;
  formula?: string;
  source?: string;
}

export const MODULES: WikiModule[] = [
  { id: 'all', label: '全部' },
  { id: 'screener', label: '网格筛选' },
  { id: 'grid', label: '网格构建' },
  { id: 'backtest', label: '5分钟回测' },
  { id: 'overlap', label: 'ETF重叠' },
  { id: 'track', label: '主力追踪' },
  { id: 'ops', label: '运维与风控' },
];

export const MODULE_LABELS: Record<string, string> = MODULES.reduce<Record<string, string>>((out, item) => {
  out[item.id] = item.label;
  return out;
}, { metric: '指标口径' });

export const MODULE_HREFS: Record<string, string> = {
  screener: '#/screener',
  grid: '#/grid',
  backtest: '#/grid',
  overlap: '#/overlap',
  track: '#/track',
  ops: '#/ops',
  metric: '#/wiki?section=sec-2',
};

export const CHAPTERS: WikiChapter[] = [
  { sec: 'sec-1', label: '第一章 · 网格本质与前提', short: '本质' },
  { sec: 'sec-2', label: '第二章 · 标的筛选与打分', short: '筛选' },
  { sec: 'sec-3', label: '第三章 · 网格构建与诊断', short: '网格' },
  { sec: 'sec-4', label: '第四章 · 5 分钟回测与寻优', short: '回测' },
  { sec: 'sec-5', label: '第五章 · 组合、追踪与运维', short: '运维' },
  { sec: 'sec-6', label: '第六章 · 专有名词与缩写', short: '词典' },
];

export const SECTION_ALIASES: Record<string, string> = {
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
export const GLOSSARY: WikiGlossaryItem[] = [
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
    module: 'backtest', modules: ['backtest'],
    definition: '用于选择参数的历史区间；所有 k/止损比较、TPE 搜索都只能看 IS。',
    formula: '滚动窗口前段；建格只使用窗口开始日之前的日线，禁止未来函数。',
    source: 'backtest5m/service.py::_rolling_windows',
  },
  {
    id: 'oos', term: 'OOS', en: 'Out-of-Sample', aliases: ['样本外', 'out-of-sample', '验证窗口'],
    module: 'backtest', modules: ['backtest'],
    definition: '紧接 IS 之后、不参与选参的验证区间；用于检验参数是否过拟合。',
    formula: '滚动窗口后段；以 IS 选出的参数直接跑 OOS，不重新调参。',
    source: 'backtest5m/service.py::run_plateau',
  },
  {
    id: 'sharpe', term: 'Sharpe', en: 'Sharpe ratio', aliases: ['夏普', '夏普比率', 'sharpe_ratio'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '单位总波动的超额收益；越高说明风险调整后收益越好。',
    formula: 'Sharpe = mean(r) / std(r, ddof=1) × √243（内置口径）；quantstats 用 √252。',
    source: 'backtest5m/metrics.py::sharpe_ratio',
  },
  {
    id: 'sortino', term: 'Sortino', en: 'Sortino ratio', aliases: ['索提诺', '索提诺比率', '下行波动'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '只用下行波动作为分母的风险调整收益，不惩罚向上波动。',
    formula: 'Sortino = mean(r) / sqrt(mean(min(0,r)²)) × √243。',
    source: 'backtest5m/metrics.py::sortino_ratio',
  },
  {
    id: 'calmar', term: 'Calmar', en: 'Calmar ratio', aliases: ['卡玛', '卡玛比率', '收益回撤比'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '年化收益与最大回撤的比值，衡量每承受 1% 回撤换来多少年化收益。',
    formula: 'Calmar = total_annual_pct / |max_drawdown_pct|；回撤为 0 时记 0。',
    source: 'backtest5m/metrics.py::compute_metrics',
  },
  {
    id: 'mdd', term: 'MDD', en: 'Maximum Drawdown', aliases: ['最大回撤', 'max_drawdown', 'max_drawdown_pct', '回撤'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '权益曲线从历史峰值到后续谷值的最大跌幅；衡量最坏持有体验。',
    formula: 'MDD = max_t(1 − equity_t / peak_t)，结果以百分数展示（回撤为负向风险）。',
    source: 'backtest5m/engine.py::run_backtest',
  },
  {
    id: 'pf', term: 'PF', en: 'Profit Factor', aliases: ['盈亏比', 'profit_factor', '总盈利/总亏损'],
    module: 'backtest', modules: ['backtest', 'metric'],
    definition: '总盈利与总亏损的比值；>1 表示盈利交易总额覆盖亏损交易总额。',
    formula: 'PF = gross_profit / gross_loss；没有亏损交易时返回 null（不伪造无穷大）。',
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
    module: 'grid', modules: ['grid', 'backtest'],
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
    id: 't-plus-1', term: 'T+1', en: 'T+1 settlement', aliases: ['T+1 交易', '当日买入不可卖', 't_plus', 'T+0'],
    module: 'backtest', modules: ['backtest'],
    definition: 'A 股/场内 ETF 当日买入的仓位当日不能卖出；可转债为 T+0。',
    formula: '按 trading_day 比较：买入日 < 当前日才可卖；可转债 lot_size=10、t_plus=0。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'limit-up', term: '一字板', en: 'one-word limit', aliases: ['涨跌停', 'limit up', 'limit down', 'price_limit_pct', '锁死'],
    module: 'backtest', modules: ['backtest', 'screener'],
    definition: '开盘即封死涨/跌停、全天 high==low 的 bar；回测中该 bar 不撮合，避免虚假成交。',
    formula: 'high==low 且相对前一交易日收盘涨跌幅达到 price_limit_pct（主板 9.9%、双创/可转债 19.9%、北交所 29.9%、ST 5%）。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'qfq', term: '前复权', en: 'forward adjustment', aliases: ['qfq', '复权', 'adjustflag=2', '复权因子'],
    module: 'screener', modules: ['screener', 'grid'],
    definition: '以当前价格为基准向前调整历史价格，消除分红送转造成的价格缺口；回测缓存优先 adjustflag=2。',
    formula: '历史价 × 复权因子；筛选/分析统一读取 bar_daily 前复权序列。',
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
    id: 'plateau', term: '参数高原', en: 'parameter plateau', aliases: ['参数稳健性', '高原', '网格热力图', '参数扫描'],
    module: 'backtest', modules: ['backtest'],
    definition: '对 k×止损 做网格/TPE 扫描，寻找连片稳健区域，而不是只看单个最优点。',
    formula: '跨滚动窗口聚合每个 (k, stop) 的指标，用 plateau_score 排序；锁定众数参数后再做 63 日盲测。',
    source: 'backtest5m/service.py::run_plateau',
  },
  {
    id: 'lookahead', term: '未来函数', en: 'look-ahead bias', aliases: ['lookahead', '前视偏差', '未来数据'],
    module: 'backtest', modules: ['backtest'],
    definition: '回测中使用了当时还不可知的数据，会系统性高估收益；本系统用窗口开始日之前的日线严格规避。',
    formula: '建格只用 t0 之前的日线；锚定价固定为窗口前最后收盘；OOS/盲测不重新调参。',
    source: 'backtest5m/service.py::_blind_test',
  },
  {
    id: 'blind-test', term: 'Blind Test', en: 'holdout / blind test', aliases: ['盲测', 'holdout', 'final_blind_days', '最终盲测', '63 日盲测', 'blind'],
    module: 'backtest', modules: ['backtest'],
    definition: '最后预留、完全不参与任何参数选择的区间；用于验收参数在「未来」的真实表现。',
    formula: '默认 final_blind_days=63；锁定 k/止损后一次性跑完，不回头调参。',
    source: 'backtest5m/service.py::_blind_test',
  },
  {
    id: 'turnover', term: '换手率', en: 'turnover', aliases: ['turnover', '换手', '成交额/流通市值'],
    module: 'screener', modules: ['screener', 'metric'],
    definition: '成交活跃度相对可流通规模的比值；筛选打分偏好「不太冷、不过热」的区间。',
    formula: 'turnover 为小数比例；打分理想值 ETF≈1.5%、股票≈3%，偏离越远分越低。',
    source: 'core/screen_rules.py::_sub_scores_stock',
  },
  {
    id: 'slippage', term: '滑点', en: 'slippage', aliases: ['slippage_pct', '成交滑点', '交易摩擦'],
    module: 'backtest', modules: ['backtest', 'grid'],
    definition: '理论价与真实成交价的差；回测按单边百分比模拟，买入上浮、卖出下调。',
    formula: '买入成交价=价格×(1+slip)；卖出=价格×(1−slip)；同时进入 min_gap 的成本门槛。',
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
    id: 'hv', term: 'HV', en: 'Historical Volatility', aliases: ['vol_ann', '历史年化波动率', '年化波动', 'historical volatility'],
    module: 'metric', modules: ['screener', 'grid', 'metric'],
    definition: '历史年化波动率：近 250 日对数收益标准差按 √242 年化；跨页面展示统一用该口径。',
    formula: 'HV = std(log(C_t/C_{t−1}), ddof=1) × √242 × 100。',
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
    id: 'ohlc', term: 'OHLC', en: 'Open, High, Low, Close', aliases: ['开高低收', 'K 线四价', 'open/high/low/close'],
    module: 'backtest', modules: ['backtest', 'ops'],
    definition: 'K 线四价；5 分钟回测用它近似单根 bar 内的价格路径。',
    formula: '阳线按 open→low→high→close，阴线按 open→high→low→close 推断触发顺序。',
    source: 'backtest5m/engine.py',
  },
  {
    id: 'tick-lot', term: 'Tick / Lot', en: 'Tick Size / Trading Lot', aliases: ['tick', 'lot', 'tick_size', 'lot_size', '最小变动价位', '整手'],
    module: 'grid', modules: ['screener', 'grid', 'backtest'],
    definition: '最小变动价位与每手最小交易单位；决定档位取整与每格可买数量。',
    formula: '股票 tick=0.01、lot=100 股；ETF/可转债 tick=0.001；可转债 lot=10 张。',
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
];

export function moduleLabel(id: string): string {
  return MODULE_LABELS[id] || id;
}
export function normalizeQuery(value: unknown): string {
  return String(value == null ? '' : value).trim().toLowerCase();
}

function termSearchText(item: WikiGlossaryItem): string {
  return [
    item.id,
    item.term,
    item.en || '',
    (item.aliases || []).join(' '),
    item.definition,
    item.formula || '',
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
export function filterGlossary(
  query: unknown,
  moduleId: string = 'all',
  glossary: WikiGlossaryItem[] = GLOSSARY
): WikiGlossaryItem[] {
  const key = normalizeQuery(query);
  const mod = moduleId || 'all';
  return glossary.filter((item) => {
    const moduleOk = mod === 'all' || (item.modules || [item.module]).includes(mod);
    if (!moduleOk) return false;
    if (!key) return true;
    return termSearchText(item).includes(key);
  });
}

export function resolveTermId(raw: unknown): string | null {
  const key = normalizeQuery(raw);
  if (!key) return null;
  const exact = GLOSSARY.find((item) => item.id.toLowerCase() === key);
  if (exact) return exact.id;
  const byTerm = GLOSSARY.find(
    (item) => item.term.toLowerCase() === key || (item.en || '').toLowerCase() === key
  );
  if (byTerm) return byTerm.id;
  const byAlias = GLOSSARY.find((item) =>
    (item.aliases || []).some((alias) => alias.toLowerCase() === key)
  );
  return byAlias ? byAlias.id : null;
}

export function resolveSectionId(raw: unknown): string | null {
  const key = normalizeQuery(raw);
  if (!key) return null;
  return SECTION_ALIASES[key] || null;
}
