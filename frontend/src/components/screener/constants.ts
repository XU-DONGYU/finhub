import { isNum, pct, signedPct } from '@/lib/format';

export const SORT_KEYS = new Set([
  'score', 'code', 'name', 'close', 'change_pct', 'vol_ann', 'atr_pct', 'amp20', 'adf_p',
  'hurst', 'half_life', 'adx', 'ch_width', 'crossings', 'slope_ann', 'avg_amount', 'turnover',
  'limit_ratio', 'suspend_ratio',
  'premium_rate', 'pure_bond_premium', 'double_low', 'remain_years', 'issue_scale',
  'rating_rank', 'redeem_progress', 'ytm', 'cb_price',
]);

export const PCT_FIELDS = new Set(['change_pct', 'vol_ann', 'atr_pct', 'amp20', 'ch_width', 'slope_ann']);
export const ASC_SORTS = new Set(['half_life', 'adf_p', 'code', 'name']);

export const DIM_LABELS: Record<string, string> = {
  mean_reversion: '均值回归',
  volatility: '波动性',
  stability: '区间稳定性',
  liquidity: '流动性',
  terms: '性价比（双低）',
  safety: '条款安全边际',
  stock_oscillation: '正股震荡性',
};

/** 指标解释文案：与后端公式 / 表格百分数展示同口径。 */
export const COLUMN_TIPS: Record<string, string> = {
  code: '标的代码。A股 / 可转债为 6 位数字，美股ETF 为 ticker。',
  name: '标的名称；A股与可转债会附带行业或正股名。',
  score: '池内百分位加权得分 0–100：A ≥ 72、B ≥ 55，其余 C。只是同类标的中的相对排序，不是绝对好坏。',
  status: '是否通过硬过滤。未通过时可查看具体失败原因（行内看摘要，详情抽屉看逐条检查）。',
  close: '最新收盘价（股票 / ETF 为前复权）。网格区间与参数均基于该价格计算。',
  change_pct: '最新交易日涨跌幅 = 收盘价 ÷ 前收盘价 − 1（百分数）。',
  vol_ann: '近 250 日对数收益标准差 × √242（百分数）。15%–40% 有价差可赚；<15% 利润不够成本，>40% 多伴随单边行情（ETF 10%–45%、美股 ETF 10%–60%）。',
  atr_pct: 'ATR(14) ÷ 收盘价（百分数）。网格格距通常取 0.5–1×ATR%（本项目 0.7×，可转债 0.6×）。',
  half_life: 'OU 回归半衰期 ln2/θ：价格偏离中枢后回到一半距离所需交易日。股票 3–20 日、ETF / 美股ETF 3–30 日较理想；无回归倾向则淘汰。',
  adf_p: '对数价单位根检验的近似 p 值（越小越平稳）。< 0.05 拒绝单位根 → 有均值回归倾向。',
  hurst: 'Hurst 指数：≈0.5 随机游走；<0.45 反持续（利于网格）；>0.55 趋势行情（不利于网格）。',
  adx: 'Wilder 趋势强度 0–100，不含方向。< 20–25 视为震荡；> 25 说明趋势较强、网格易被套。',
  ch_width: '(近 250 日 P80 − P20) ÷ P50（百分数）。15%–50% 较理想：过窄没有利润空间，过宽多为趋势行情。',
  crossings: '近 250 日收盘价穿越中位线的次数，≥ 6 说明区间内有足够往复。',
  slope_ann: '近 250 日 lnP 对 t 回归的斜率 × 242（年化百分数）。绝对值 < 10% 说明没有明显单边趋势。',
  avg_amount: '近 20 日均成交额，流动性硬门槛：股票 > 5000 万元、场内 ETF > 1 亿元、美股 ETF > 500 万美元。',
  turnover: '最新日换手率 = 成交量 ÷ 流通股本。0.5%–10% 较合适：过低难成交、过高多为短期炒作。',
  limit_ratio: '近 250 日涨跌停天数占比，越低越好；A股 / ETF > 2% 视为卡格风险过高（美股无涨跌停限制）。',
  suspend_ratio: '近 250 日停牌天数占比，越低越好；> 1% 视为流动性 / 数据质量不达标。',
  cb_price: '可转债最新价（不复权）。硬过滤要求 95–125 元：太低债性重、太高接近强赎风险区。',
  premium_rate: '转股溢价率 = 转债价 ÷ 转股价值 − 1。> 30% 跟涨乏力、股性弱（硬过滤要求 ≤ 30%）。',
  pure_bond_premium: '纯债溢价率 = 转债价 ÷ 纯债价值 − 1。> 30% 说明债底保护变薄（硬过滤要求 ≤ 30%）。',
  double_low: '双低值 = 转债价 + 转股溢价率 × 100，越低性价比越好。用于打分排序，不是硬过滤条件。',
  remain_years: '剩余期限（年）。≥ 1.5 年可避免临近到期 / 回售；越短强赎与回售压力越大。',
  issue_scale: '发行规模（亿元），用发行规模代理剩余规模。2–20 亿较合适：过大弹性差、过小易被操纵。',
  rating: '信用评级，要求 AA- 及以上。评级越低，债底折现率越高、保护越薄。',
  redeem: '强赎进度：近 30 日收盘价 ≥ 转股价 × 130% 的天数（需 15 天）。进度 < 10/15 且未触发才安全。',
  ytm: '按税后现金流计算的到期收益率。> −3% 为硬过滤门槛，越高债底保护越厚。',
  plan_band: '建议网格运行区间 [下沿, 上沿] 及参考止损价，来自后端筛选方案（plan）。',
  plan_step: '建议单格等比间距及双边交易成本覆盖倍数；不足 1 手时会标出提醒。',
  price_level: '现价在近 250 日 P20–P80 箱体（或建议区间）中的相对水位：≤30% 低位建仓区、30%–70% 中位震荡区、≥70% 高位防追高。',
  action: '「分析」会打开网格分析页并自动填代码、自动跑一次分析（不会自动跑参数高原）。',
};

export const COL_GROUPS = [
  { key: 'decision', label: '精简决策' },
  { key: 'all', label: '全部列' },
  { key: 'core', label: '核心' },
  { key: 'reversion', label: '均值回归' },
  { key: 'vol_liq', label: '波动与流动性' },
] as const;

export type ColGroup = (typeof COL_GROUPS)[number]['key'];

export const GROUP_KEYS: Record<Exclude<ColGroup, 'all'>, Set<string>> = {
  decision: new Set(['code', 'name', 'score', 'close', 'cb_price', 'plan_band', 'plan_step', 'price_level', 'action']),
  core: new Set(['code', 'name', 'score', 'close', 'change_pct', 'vol_ann', 'atr_pct', 'cb_price', 'double_low', 'premium_rate', 'status', 'action']),
  reversion: new Set(['code', 'name', 'score', 'adf_p', 'hurst', 'half_life', 'adx', 'ch_width', 'crossings', 'slope_ann', 'status', 'action']),
  vol_liq: new Set(['code', 'name', 'score', 'vol_ann', 'atr_pct', 'avg_amount', 'turnover', 'limit_ratio', 'suspend_ratio', 'issue_scale', 'status', 'action']),
};

export function percentValue(row: Record<string, unknown>, key: string): number | null {
  const value = row[key];
  if (!isNum(value)) return null;
  if (PCT_FIELDS.has(key)) {
    if (key === 'change_pct' && isNum(row.close) && isNum(row.prev_close) && (row.prev_close as number) > 0) {
      const actual = ((row.close as number) / (row.prev_close as number) - 1) * 100;
      if (Math.abs(value - actual) > 0.02 && Math.abs(value * 100 - actual) <= 0.02) return value * 100;
    }
    if (key === 'atr_pct' && isNum(row.atr) && isNum(row.close) && (row.close as number) > 0) {
      const actual = ((row.atr as number) / (row.close as number)) * 100;
      if (Math.abs(value - actual) > 0.001 && Math.abs(value * 100 - actual) <= 0.001) return value * 100;
    }
  }
  return value;
}

export function pctField(row: Record<string, unknown>, key: string, digits = 1): string {
  return pct(percentValue(row, key), digits);
}

export function signedPctField(row: Record<string, unknown>, key: string, digits = 2): string {
  return signedPct(percentValue(row, key), digits);
}
