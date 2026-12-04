/**
 * #/screener 网格筛选：资产 tabs、搜索/过滤/排序/分页、完整指标表头、详情抽屉。
 *
 * 表格约定：
 * - 列定义参考旧 screener 界面（A股 19 个指标列 + 操作列），ETF / 美股ETF / 可转债各用自
 *   己的原列；可转债保留条款列。
 * - 表头 `ⓘ` 是按钮：点击在表头下方浮动显示解释（不是只能 hover），点其他处 / Esc / 滚动关闭。
 * - 点击可排序表头立即设置排序并重新请求；排序字段与后端 `/screener/items` 的 sort 白名单一致。
 * - 表格过宽时横向滚动，代码列与操作列 sticky。
 * - 单位：后端已把 change_pct / vol_ann / atr_pct / amp20 / ch_width / slope_ann 统一为
 *   百分数（2.2 表示 2.2%），这里一律用 pct()；仅在有 close/prev_close、atr/close 可精确
 *   反推时对旧小数口径做兼容换算。turnover / limit_ratio / suspend_ratio 等仍是小数比例。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, price, pct, ratioPct, signedPct, money, days, years,
  scoreValue, dateFull, text, debounce, clamp, MISSING,
} from '../format.js';
import {
  ASSETS, ASSET_ORDER, sectionCard, stateLoading, stateEmpty, stateError, pager,
  openDrawer, setDrawerContent, closeDrawer, getDrawerBody, badge, gradeBadge, passBadge,
  setGlobalDates, sourceFoot,
} from '../ui.js';
import { priceChart } from '../charts.js';
import { memoryFor } from '../memory.js';

/** 后端 `/screener/items` 的 sort 白名单（见 db/repositories.py ScreenRepository.SORT_COLUMNS）。 */
const SORT_KEYS = new Set([
  'score', 'code', 'name', 'close', 'change_pct', 'vol_ann', 'atr_pct', 'amp20', 'adf_p',
  'hurst', 'half_life', 'adx', 'ch_width', 'crossings', 'slope_ann', 'avg_amount', 'turnover',
  'limit_ratio', 'suspend_ratio',
  'premium_rate', 'pure_bond_premium', 'double_low', 'remain_years', 'issue_scale',
  'rating_rank', 'redeem_progress', 'ytm', 'cb_price',
]);

/** 后端已统一成百分数的字段。 */
const PCT_FIELDS = new Set(['change_pct', 'vol_ann', 'atr_pct', 'amp20', 'ch_width', 'slope_ann']);

const ASC_SORTS = new Set(['half_life', 'adf_p', 'code', 'name']);

const DIM_LABELS = {
  mean_reversion: '均值回归',
  volatility: '波动性',
  stability: '区间稳定性',
  liquidity: '流动性',
  terms: '性价比（双低）',
  safety: '条款安全边际',
  stock_oscillation: '正股震荡性',
};

/** 指标解释文案：与旧 screener 界面一致，随表头 `ⓘ` 与详情抽屉展示。 */
const COLUMN_TIPS = {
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
  ch_width: '(近 250 日 P80 − P20) ÷ P50（百分数）。0.15–0.50 较理想：过窄没有利润空间，过宽多为趋势行情。',
  crossings: '近 250 日收盘价穿越中位线的次数，≥ 6 说明区间内有足够往复。',
  slope_ann: '近 250 日 lnP 对 t 回归的斜率 × 250（年化百分数）。绝对值 < 10% 说明没有明显单边趋势。',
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
  action: '「分析」会打开网格分析页并自动填代码、自动跑一次分析（不会自动跑参数高原）。',
};

function hasSort(key) {
  return SORT_KEYS.has(key);
}

/**
 * 取一个已统一为百分数的字段值。
 * 新数据直接是百分数；只有当 close/prev_close 或 atr/close 能精确反推出同一口径时，
 * 才把旧的小数比例乘 100（不做量级猜测）。
 */
function percentValue(row, key) {
  if (!row || typeof row !== 'object') return null;
  const value = row[key];
  if (!isNum(value)) return null;
  if (PCT_FIELDS.has(key)) {
    if (key === 'change_pct' && isNum(row.close) && isNum(row.prev_close) && row.prev_close > 0) {
      const actual = (row.close / row.prev_close - 1) * 100;
      if (Math.abs(value - actual) > 0.02 && Math.abs(value * 100 - actual) <= 0.02) return value * 100;
    }
    if (key === 'atr_pct' && isNum(row.atr) && isNum(row.close) && row.close > 0) {
      const actual = (row.atr / row.close) * 100;
      if (Math.abs(value - actual) > 0.001 && Math.abs(value * 100 - actual) <= 0.001) return value * 100;
    }
  }
  return value;
}

function pctField(row, key, digits = 1) {
  return pct(percentValue(row, key), digits);
}

function signedPctField(row, key, digits = 2) {
  return signedPct(percentValue(row, key), digits);
}

function changeCell(row) {
  const value = percentValue(row, 'change_pct');
  if (!isNum(value)) return '<span class="muted">' + MISSING + '</span>';
  const tone = value > 0 ? 'up' : value < 0 ? 'down' : 'flat';
  return '<span class="is-' + tone + '">' + signedPct(value, 2) + '</span>';
}

function scoreCell(row) {
  const normalized = scoreValue(row.score);
  if (normalized == null) return '<span class="muted">' + MISSING + '</span>';
  const tone = normalized >= 70 ? 'hi' : normalized >= 55 ? 'mid' : 'low';
  return '<span class="score-cell is-' + tone + '">' +
    '<span class="score-num">' + normalized.toFixed(1) + '</span>' +
    '<span class="score-track"><i style="width:' + normalized.toFixed(1) + '%"></i></span></span>';
}

function ratingBadge(rating) {
  if (!rating) return '<span class="muted">' + MISSING + '</span>';
  const value = String(rating).toUpperCase();
  let tone = 'warn';
  if (value.startsWith('AAA') || value.startsWith('AA+')) tone = 'good';
  else if (value.startsWith('AA')) tone = 'info';
  return badge(rating, tone);
}

function redeemCell(row) {
  const daysValue = row.redeem_days;
  const need = row.redeem_need;
  if (!isNum(daysValue) || !isNum(need) || need <= 0) return '<span class="muted">' + MISSING + '</span>';
  const triggered = !!row.redeem_triggered || daysValue >= need;
  return '<span class="' + (triggered ? 'is-down strong' : '') + '">' + daysValue + ' / ' + need + '</span>';
}

const NAME_CELL = (row, sub) => '<span class="name-cell">' + esc(row.name) +
  (sub ? '<small>' + esc(sub) + '</small>' : '') + '</span>';

const CODE_CELL = (row) => '<span class="mono">' + esc(row.code) + '</span>';

function actionCell(row) {
  return '<div class="row-actions">' +
    '<button type="button" class="btn btn-xs btn-primary" data-analyze="' + esc(row.code) + '" ' +
    'title="打开网格分析并自动分析 ' + esc(row.code) + '">分析</button>' +
    '<button type="button" class="btn btn-xs" data-detail="' + esc(row.code) + '" title="查看 ' + esc(row.name || row.code) + ' 详情">详情</button>' +
    '</div>';
}

function statusCell(row) {
  return passBadge(row.passed, row.fail_reasons);
}

/**
 * 各资产列定义。`sort` 为后端排序字段；`sortable: false` 表示该列不参与排序。
 * 列顺序与旧 screener 界面一致（A股恢复 19 个指标列 + 操作列）。
 */
const columnsFor = {
  stock: [
    { key: 'code', label: '代码', sort: 'code', tip: 'code', sticky: 'left', width: '96px', render: CODE_CELL },
    { key: 'name', label: '名称', sort: 'name', tip: 'name', render: (row) => NAME_CELL(row, row.sector) },
    { key: 'score', label: '评分', align: 'right', sort: 'score', tip: 'score', render: scoreCell },
    { key: 'close', label: '收盘价', align: 'right', sort: 'close', tip: 'close', render: (row) => price(row.close, 2) },
    { key: 'change_pct', label: '涨跌幅', align: 'right', sort: 'change_pct', tip: 'change_pct', render: changeCell },
    { key: 'vol_ann', label: '年化波动', align: 'right', sort: 'vol_ann', tip: 'vol_ann', render: (row) => pctField(row, 'vol_ann', 1) },
    { key: 'atr_pct', label: 'ATR%', align: 'right', sort: 'atr_pct', tip: 'atr_pct', render: (row) => pctField(row, 'atr_pct', 2) },
    { key: 'adf_p', label: 'ADF p', align: 'right', sort: 'adf_p', tip: 'adf_p', render: (row) => num(row.adf_p, 3) },
    { key: 'hurst', label: 'Hurst', align: 'right', sort: 'hurst', tip: 'hurst', render: (row) => num(row.hurst, 2) },
    { key: 'half_life', label: '半衰期', align: 'right', sort: 'half_life', tip: 'half_life', render: (row) => days(row.half_life) },
    { key: 'adx', label: 'ADX', align: 'right', sort: 'adx', tip: 'adx', render: (row) => num(row.adx, 1) },
    { key: 'ch_width', label: '通道宽度', align: 'right', sort: 'ch_width', tip: 'ch_width', render: (row) => pctField(row, 'ch_width', 2) },
    { key: 'crossings', label: '穿越次数', align: 'right', sort: 'crossings', tip: 'crossings', render: (row) => int(row.crossings) },
    { key: 'slope_ann', label: '趋势斜率', align: 'right', sort: 'slope_ann', tip: 'slope_ann', render: (row) => signedPctField(row, 'slope_ann', 1) },
    { key: 'avg_amount', label: '20日均成交额', align: 'right', sort: 'avg_amount', tip: 'avg_amount', render: (row) => money(row.avg_amount) },
    { key: 'turnover', label: '换手率', align: 'right', sort: 'turnover', tip: 'turnover', render: (row) => ratioPct(row.turnover, 2) },
    { key: 'limit_ratio', label: '涨跌停占比', align: 'right', sort: 'limit_ratio', tip: 'limit_ratio', render: (row) => ratioPct(row.limit_ratio, 2) },
    { key: 'suspend_ratio', label: '停牌占比', align: 'right', sort: 'suspend_ratio', tip: 'suspend_ratio', render: (row) => ratioPct(row.suspend_ratio, 2) },
    { key: 'status', label: '状态', align: 'center', sortable: false, tip: 'status', render: statusCell },
    { key: 'action', label: '操作', align: 'center', sortable: false, tip: 'action', sticky: 'right', width: '132px', render: actionCell },
  ],
  etf: [
    { key: 'code', label: '代码', sort: 'code', tip: 'code', sticky: 'left', width: '96px', render: CODE_CELL },
    { key: 'name', label: '名称', sort: 'name', tip: 'name', render: (row) => NAME_CELL(row, row.sector) },
    { key: 'score', label: '评分', align: 'right', sort: 'score', tip: 'score', render: scoreCell },
    { key: 'close', label: '收盘价', align: 'right', sort: 'close', tip: 'close', render: (row) => price(row.close, 3) },
    { key: 'change_pct', label: '涨跌幅', align: 'right', sort: 'change_pct', tip: 'change_pct', render: changeCell },
    { key: 'vol_ann', label: '年化波动', align: 'right', sort: 'vol_ann', tip: 'vol_ann', render: (row) => pctField(row, 'vol_ann', 1) },
    { key: 'atr_pct', label: 'ATR%', align: 'right', sort: 'atr_pct', tip: 'atr_pct', render: (row) => pctField(row, 'atr_pct', 2) },
    { key: 'adf_p', label: 'ADF p', align: 'right', sort: 'adf_p', tip: 'adf_p', render: (row) => num(row.adf_p, 3) },
    { key: 'hurst', label: 'Hurst', align: 'right', sort: 'hurst', tip: 'hurst', render: (row) => num(row.hurst, 2) },
    { key: 'half_life', label: '半衰期', align: 'right', sort: 'half_life', tip: 'half_life', render: (row) => days(row.half_life) },
    { key: 'adx', label: 'ADX', align: 'right', sort: 'adx', tip: 'adx', render: (row) => num(row.adx, 1) },
    { key: 'ch_width', label: '通道宽度', align: 'right', sort: 'ch_width', tip: 'ch_width', render: (row) => pctField(row, 'ch_width', 2) },
    { key: 'crossings', label: '穿越次数', align: 'right', sort: 'crossings', tip: 'crossings', render: (row) => int(row.crossings) },
    { key: 'slope_ann', label: '趋势斜率', align: 'right', sort: 'slope_ann', tip: 'slope_ann', render: (row) => signedPctField(row, 'slope_ann', 1) },
    { key: 'avg_amount', label: '20日均成交额', align: 'right', sort: 'avg_amount', tip: 'avg_amount', render: (row) => money(row.avg_amount) },
    { key: 'suspend_ratio', label: '停牌占比', align: 'right', sort: 'suspend_ratio', tip: 'suspend_ratio', render: (row) => ratioPct(row.suspend_ratio, 2) },
    { key: 'status', label: '状态', align: 'center', sortable: false, tip: 'status', render: statusCell },
    { key: 'action', label: '操作', align: 'center', sortable: false, tip: 'action', sticky: 'right', width: '132px', render: actionCell },
  ],
  us_etf: [
    { key: 'code', label: '代码', sort: 'code', tip: 'code', sticky: 'left', width: '96px', render: CODE_CELL },
    { key: 'name', label: '名称', sort: 'name', tip: 'name', render: (row) => NAME_CELL(row, '') },
    { key: 'score', label: '评分', align: 'right', sort: 'score', tip: 'score', render: scoreCell },
    { key: 'close', label: '收盘价', align: 'right', sort: 'close', tip: 'close', render: (row) => price(row.close, 2) },
    { key: 'change_pct', label: '涨跌幅', align: 'right', sort: 'change_pct', tip: 'change_pct', render: changeCell },
    { key: 'vol_ann', label: '年化波动', align: 'right', sort: 'vol_ann', tip: 'vol_ann', render: (row) => pctField(row, 'vol_ann', 1) },
    { key: 'atr_pct', label: 'ATR%', align: 'right', sort: 'atr_pct', tip: 'atr_pct', render: (row) => pctField(row, 'atr_pct', 2) },
    { key: 'half_life', label: '半衰期', align: 'right', sort: 'half_life', tip: 'half_life', render: (row) => days(row.half_life) },
    { key: 'hurst', label: 'Hurst', align: 'right', sort: 'hurst', tip: 'hurst', render: (row) => num(row.hurst, 2) },
    { key: 'adx', label: 'ADX', align: 'right', sort: 'adx', tip: 'adx', render: (row) => num(row.adx, 1) },
    { key: 'ch_width', label: '通道宽度', align: 'right', sort: 'ch_width', tip: 'ch_width', render: (row) => pctField(row, 'ch_width', 2) },
    { key: 'avg_amount', label: '日均成交额(美元)', align: 'right', sort: 'avg_amount', tip: 'avg_amount', render: (row) => money(row.avg_amount) },
    { key: 'status', label: '状态', align: 'center', sortable: false, tip: 'status', render: statusCell },
    { key: 'action', label: '操作', align: 'center', sortable: false, tip: 'action', sticky: 'right', width: '132px', render: actionCell },
  ],
  cb: [
    { key: 'code', label: '代码', sort: 'code', tip: 'code', sticky: 'left', width: '96px', render: CODE_CELL },
    { key: 'name', label: '名称', sort: 'name', tip: 'name', render: (row) => NAME_CELL(row, row.stock_name) },
    { key: 'score', label: '评分', align: 'right', sort: 'score', tip: 'score', render: scoreCell },
    { key: 'cb_price', label: '转债价', align: 'right', sort: 'cb_price', tip: 'cb_price', render: (row) => price(isNum(row.cb_price) ? row.cb_price : row.close, 3) },
    { key: 'change_pct', label: '涨跌幅', align: 'right', sort: 'change_pct', tip: 'change_pct', render: changeCell },
    { key: 'premium_rate', label: '转股溢价率', align: 'right', sort: 'premium_rate', tip: 'premium_rate', render: (row) => ratioPct(row.premium_rate, 2) },
    { key: 'pure_bond_premium', label: '纯债溢价率', align: 'right', sort: 'pure_bond_premium', tip: 'pure_bond_premium', render: (row) => ratioPct(row.pure_bond_premium, 2) },
    { key: 'double_low', label: '双低', align: 'right', sort: 'double_low', tip: 'double_low', render: (row) => num(row.double_low, 1) },
    { key: 'remain_years', label: '剩余期限', align: 'right', sort: 'remain_years', tip: 'remain_years', render: (row) => years(row.remain_years) },
    { key: 'issue_scale', label: '发行规模', align: 'right', sort: 'issue_scale', tip: 'issue_scale', render: (row) => (isNum(row.issue_scale) ? row.issue_scale.toFixed(1) + ' 亿' : MISSING) },
    { key: 'rating', label: '评级', align: 'center', sort: 'rating_rank', tip: 'rating', render: (row) => ratingBadge(row.rating) },
    { key: 'avg_amount', label: '日均成交额', align: 'right', sort: 'avg_amount', tip: 'avg_amount', render: (row) => money(row.avg_amount) },
    { key: 'redeem', label: '强赎进度', align: 'right', sort: 'redeem_progress', tip: 'redeem', render: redeemCell },
    { key: 'vol_ann', label: '年化波动', align: 'right', sort: 'vol_ann', tip: 'vol_ann', render: (row) => pctField(row, 'vol_ann', 1) },
    { key: 'adx', label: 'ADX', align: 'right', sort: 'adx', tip: 'adx', render: (row) => num(row.adx, 1) },
    { key: 'status', label: '状态', align: 'center', sortable: false, tip: 'status', render: statusCell },
    { key: 'action', label: '操作', align: 'center', sortable: false, tip: 'action', sticky: 'right', width: '132px', render: actionCell },
  ],
};

function assetMeta(asset) {
  return ASSETS[asset] || { label: asset, full: asset, digits: 2 };
}

function columnsOf(asset) {
  return columnsFor[asset] || columnsFor.stock;
}

/** 排序下拉选项直接由可见列推导，保证与后端白名单一致。 */
function sortOptionsFor(asset) {
  return columnsOf(asset)
    .filter((column) => column.sortable !== false && hasSort(column.sort || column.key))
    .map((column) => ({ value: column.sort || column.key, label: column.label }));
}

function defaultOrder(sort) {
  return ASC_SORTS.has(sort) ? 'asc' : 'desc';
}

function columnLabel(asset, key) {
  const found = columnsOf(asset).find((column) => (column.sort || column.key) === key || column.key === key);
  return found ? found.label : key;
}

function tabsHtml(assetsData) {
  const stats = arr(assetsData && assetsData.assets);
  const byAsset = {};
  stats.forEach((item) => { if (isObj(item) && item.asset) byAsset[item.asset] = item; });
  return '<div class="asset-tabs" role="tablist" aria-label="资产类别">' + ASSET_ORDER.map((asset) => {
    const meta = assetMeta(asset);
    const stat = byAsset[asset] || {};
    const passed = isNum(stat.passed) ? stat.passed : null;
    const total = isNum(stat.total) ? stat.total : null;
    return '<button type="button" class="asset-tab" role="tab" data-asset="' + asset + '" aria-selected="false">' +
      '<span class="asset-tab-label">' + esc(meta.label || meta.full) + '</span>' +
      '<span class="asset-tab-count">' + (passed == null ? '—' : passed) +
      (total == null ? '' : '<small>/' + total + '</small>') + '</span>' +
      '</button>';
  }).join('') + '</div>';
}

function searchInput() {
  return '<div class="field field-search">' +
    '<label class="field-label" for="sc-search">搜索代码 / 名称</label>' +
    '<div class="search-box"><input id="sc-search" class="input" type="search" autocomplete="off" spellcheck="false" ' +
    'placeholder="如 600036、510300、招商银行" maxlength="40">' +
    '<button type="button" class="search-clear" data-action="clear-search" aria-label="清空搜索" hidden>✕</button></div>' +
    '</div>';
}

function toolbarHtml(asset) {
  const options = sortOptionsFor(asset).map((item) => '<option value="' + esc(item.value) + '">' + esc(item.label) + '</option>').join('');
  const scores = [0, 50, 55, 60, 65, 70, 75, 80].map((value) => (
    '<option value="' + value + '">' + (value === 0 ? '不限' : '≥ ' + value) + '</option>'
  )).join('');
  const sizes = [25, 50, 100].map((value) => '<option value="' + value + '">' + value + ' 条/页</option>').join('');
  return '<div class="toolbar">' +
    searchInput() +
    '<label class="switch"><input type="checkbox" id="sc-only-pass" checked><span class="switch-track" aria-hidden="true"></span>' +
    '<span>只看通过</span></label>' +
    '<div class="field field-compact"><label class="field-label" for="sc-min-score">最低分</label>' +
    '<select id="sc-min-score" class="select">' + scores + '</select></div>' +
    '<div class="field field-compact"><label class="field-label" for="sc-sort">排序</label>' +
    '<div class="sort-group"><select id="sc-sort" class="select">' + options + '</select>' +
    '<button type="button" class="btn btn-icon" data-action="toggle-order" title="切换升序 / 降序" aria-label="切换升序降序">↓</button></div></div>' +
    '<div class="field field-compact"><label class="field-label" for="sc-page-size">每页</label>' +
    '<select id="sc-page-size" class="select">' + sizes + '</select></div>' +
    '<a class="btn" id="sc-export" href="#" download>导出 CSV</a>' +
    '</div>';
}

function shell() {
  return '<div id="sc-assets-note"></div>' +
    '<div id="sc-tabs" class="asset-tabs-wrap"></div>' +
    '<section class="card toolbar-card">' + '<div id="sc-toolbar"></div>' + '</section>' +
    '<section class="card table-card">' +
    '  <div class="table-head-bar"><div id="sc-stats" class="table-stats"></div>' +
    '    <div class="table-legend"><span class="muted">点击行查看详情 · 点击表头排序</span></div></div>' +
    '  <div id="sc-table"></div>' +
    '  <div id="sc-pager"></div>' +
    '</section>';
}

function normalizeAssetsResponse(data) {
  if (!isObj(data)) return { assets: [], as_of: null, run_id: null, has_run: false };
  return {
    assets: arr(data.assets),
    as_of: data.as_of || null,
    run_id: data.run_id != null ? data.run_id : null,
    has_run: data.has_run === true,
  };
}

/* ------------------------------------------------------------------ 表头解释浮层 */

let tipEl = null;
let tipOwner = null;

function ensureTipEl() {
  if (tipEl && document.body.contains(tipEl)) return tipEl;
  tipEl = document.createElement('div');
  tipEl.className = 'th-tip';
  tipEl.setAttribute('role', 'tooltip');
  tipEl.hidden = true;
  document.body.appendChild(tipEl);
  return tipEl;
}

function closeHeaderTip() {
  if (tipOwner) {
    tipOwner.setAttribute('aria-expanded', 'false');
    tipOwner = null;
  }
  if (!tipEl) return;
  tipEl.classList.remove('is-visible');
  tipEl.hidden = true;
}

function openHeaderTip(button, asset) {
  const key = button.getAttribute('data-tip-key');
  const explanation = COLUMN_TIPS[key];
  if (!explanation) return;
  if (tipOwner === button) {
    closeHeaderTip();
    return;
  }
  closeHeaderTip();
  const el = ensureTipEl();
  el.innerHTML = '<div class="th-tip-head">' + esc(columnLabel(asset, key)) +
    '<button type="button" class="th-tip-close" aria-label="关闭解释">✕</button></div>' +
    '<p>' + esc(explanation) + '</p>';
  el.hidden = false;
  el.style.left = '0px';
  el.style.top = '0px';
  const rect = button.getBoundingClientRect();
  const margin = 8;
  const width = el.offsetWidth;
  const height = el.offsetHeight;
  const left = clamp(rect.left + rect.width / 2 - width / 2, margin, Math.max(margin, window.innerWidth - width - margin));
  let top = rect.bottom + 7;
  if (top + height > window.innerHeight - margin) top = Math.max(margin, rect.top - height - 7);
  el.style.left = Math.round(left) + 'px';
  el.style.top = Math.round(top) + 'px';
  el.classList.add('is-visible');
  button.setAttribute('aria-expanded', 'true');
  tipOwner = button;
  const closeButton = el.querySelector('.th-tip-close');
  if (closeButton) closeButton.addEventListener('click', closeHeaderTip);
}

/* ------------------------------------------------------------------ 页面 */

export function mount(root, ctx) {
  const store = memoryFor('screener');
  const savedAsset = store.text('asset', 'stock');
  const savedSort = store.text('sc-sort', 'score');
  const savedPageSize = store.number('sc-page-size', 50);
  const state = {
    asset: ASSETS[savedAsset] ? savedAsset : 'stock',
    q: store.text('sc-search', ''),
    onlyPass: store.bool('sc-only-pass', true),
    minScore: Number.isFinite(store.number('sc-min-score', 0)) ? store.number('sc-min-score', 0) : 0,
    sort: hasSort(savedSort) ? savedSort : 'score',
    order: store.text('sc-order', 'desc') === 'asc' ? 'asc' : 'desc',
    page: 1,
    pageSize: [25, 50, 100].includes(savedPageSize) ? savedPageSize : 50,
    assets: null,
    assetsMeta: null,
    assetsError: null,
    assetsLoading: true,
    data: null,
    itemsMeta: null,
    loading: true,
    error: null,
    seq: 0,
    drawer: { asset: null, code: null, name: '', data: null, meta: null, error: null, loading: false, seq: 0, controller: null },
  };
  // 不同资产的可排序字段不同；记忆里的排序字段不在当前资产白名单时退回 score。
  if (!sortOptionsFor(state.asset).some((option) => option.value === state.sort)) {
    state.sort = 'score';
    state.order = defaultOrder(state.sort);
  }
  if (![0, 50, 55, 60, 65, 70, 75, 80].includes(state.minScore)) state.minScore = 0;

  root.innerHTML = shell();
  const tabsEl = root.querySelector('#sc-tabs');
  const toolbarEl = root.querySelector('#sc-toolbar');
  const tableEl = root.querySelector('#sc-table');
  const pagerEl = root.querySelector('#sc-pager');
  const statsEl = root.querySelector('#sc-stats');
  const noteEl = root.querySelector('#sc-assets-note');

  function syncUrl() {
    const exportLink = root.querySelector('#sc-export');
    if (exportLink) {
      exportLink.href = api.screenerExportUrl({
        asset: state.asset,
        only_pass: state.onlyPass ? 'true' : 'false',
        q: state.q.trim(),
        sort: state.sort,
        order: state.order,
        min_score: state.minScore || null,
      });
    }
  }

  function renderTabs() {
    if (!tabsEl) return;
    tabsEl.innerHTML = tabsHtml(state.assets);
    tabsEl.querySelectorAll('[data-asset]').forEach((button) => {
      const asset = button.getAttribute('data-asset');
      const active = asset === state.asset;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-selected', active ? 'true' : 'false');
      button.addEventListener('click', () => switchAsset(asset));
    });
    if (noteEl) {
      if (state.assetsError && !state.assets) {
        noteEl.innerHTML = '<div class="inline-alert">资产统计加载失败，tabs 仅显示为默认标签；列表数据不受影响。</div>';
      } else if (state.assets) {
        const asOf = state.assets.as_of ? '数据日期 ' + dateFull(state.assets.as_of) : '等待筛选同步';
        const source = state.assetsMeta && state.assetsMeta.source ? '数据源 ' + state.assetsMeta.source : '';
        noteEl.innerHTML = '<p class="metric-caption">' + esc(asOf) +
          (state.assets.run_id != null ? ' · run #' + esc(String(state.assets.run_id)) : '') +
          (source ? ' · ' + esc(source) : '') +
          ' · 通过数 / 全部标的</p>';
      } else {
        noteEl.innerHTML = '';
      }
    }
  }

  function renderToolbar() {
    if (!toolbarEl) return;
    toolbarEl.innerHTML = toolbarHtml(state.asset) + '<div class="toolbar-hint" id="sc-toolbar-hint"></div>';
    const search = toolbarEl.querySelector('#sc-search');
    const clear = toolbarEl.querySelector('[data-action="clear-search"]');
    const onlyPass = toolbarEl.querySelector('#sc-only-pass');
    const minScore = toolbarEl.querySelector('#sc-min-score');
    const sort = toolbarEl.querySelector('#sc-sort');
    const pageSize = toolbarEl.querySelector('#sc-page-size');
    const orderBtn = toolbarEl.querySelector('[data-action="toggle-order"]');

    if (search) {
      search.value = state.q;
      if (clear) clear.hidden = !state.q;
      const runSearch = debounce((value) => {
        state.q = value;
        state.page = 1;
        store.save('sc-search', value);
        if (clear) clear.hidden = !value;
        loadItems();
      }, 350);
      search.addEventListener('input', (event) => {
        const value = event.target.value;
        store.save('sc-search', value);
        if (clear) clear.hidden = !value;
        runSearch(value);
      });
      search.addEventListener('keydown', (event) => {
        if (event.key === 'Enter') {
          event.preventDefault();
          runSearch.cancel();
          state.q = search.value;
          state.page = 1;
          store.save('sc-search', state.q);
          loadItems();
        }
      });
    }
    if (onlyPass) {
      onlyPass.checked = state.onlyPass;
      onlyPass.addEventListener('change', () => {
        state.onlyPass = onlyPass.checked;
        store.saveChecked('sc-only-pass', state.onlyPass);
        state.page = 1;
        loadItems();
      });
    }
    if (minScore) {
      minScore.value = String(state.minScore);
      minScore.addEventListener('change', () => {
        state.minScore = Number(minScore.value) || 0;
        store.save('sc-min-score', state.minScore);
        state.page = 1;
        loadItems();
      });
    }
    if (sort) {
      sort.value = state.sort;
      sort.addEventListener('change', () => {
        state.sort = sort.value;
        state.order = defaultOrder(state.sort);
        store.save('sc-sort', state.sort);
        store.save('sc-order', state.order);
        updateOrderButton();
        state.page = 1;
        loadItems();
      });
    }
    if (pageSize) {
      pageSize.value = String(state.pageSize);
      pageSize.addEventListener('change', () => {
        state.pageSize = Number(pageSize.value) || 50;
        store.save('sc-page-size', state.pageSize);
        state.page = 1;
        loadItems();
      });
    }
    if (orderBtn) orderBtn.addEventListener('click', () => {
      state.order = state.order === 'desc' ? 'asc' : 'desc';
      store.save('sc-order', state.order);
      updateOrderButton();
      state.page = 1;
      loadItems();
    });
    updateOrderButton();
    syncUrl();
  }

  function updateOrderButton() {
    const orderBtn = root.querySelector('[data-action="toggle-order"]');
    if (orderBtn) {
      orderBtn.textContent = state.order === 'desc' ? '↓' : '↑';
      orderBtn.title = state.order === 'desc' ? '当前降序，点击切换升序' : '当前升序，点击切换降序';
      orderBtn.setAttribute('aria-label', orderBtn.title);
    }
    root.querySelectorAll('th[data-sort]').forEach((th) => {
      const active = th.getAttribute('data-sort') === state.sort;
      th.classList.toggle('is-sorted', active);
      th.setAttribute('aria-sort', active ? (state.order === 'desc' ? 'descending' : 'ascending') : 'none');
      const arrow = th.querySelector('.sort-arrow');
      if (arrow) arrow.textContent = active ? (state.order === 'desc' ? '↓' : '↑') : '';
    });
  }

  function renderStats() {
    if (!statsEl) return;
    if (state.error) {
      statsEl.innerHTML = '';
      return;
    }
    if (!state.data) {
      statsEl.innerHTML = '<span class="muted">' + (state.loading ? '加载中…' : '暂无数据') + '</span>';
      return;
    }
    const data = state.data;
    const total = isNum(data.total) ? data.total : arr(data.items).length;
    const page = isNum(data.page) ? data.page : state.page;
    const source = state.itemsMeta && state.itemsMeta.source ? state.itemsMeta.source : '';
    const parts = [
      assetMeta(state.asset).full,
      '共 <b>' + int(total) + '</b> 条',
      state.onlyPass ? '仅看通过' : '含未通过',
      state.q ? '搜索 “<b>' + esc(state.q) + '</b>”' : '',
      state.minScore ? '最低分 <b>' + state.minScore + '</b>' : '',
      '第 ' + int(page) + ' 页',
      '按 <b>' + esc(columnLabel(state.asset, state.sort)) + '</b> ' + (state.order === 'desc' ? '降序' : '升序'),
    ].filter(Boolean);
    const asOf = data.as_of || (state.itemsMeta && state.itemsMeta.as_of);
    statsEl.innerHTML = parts.join('<span class="sep">·</span>') +
      (asOf ? '<span class="sep">·</span>数据截止 <b>' + esc(dateFull(asOf)) + '</b>' : '') +
      (source ? '<span class="sep">·</span>来源 <b>' + esc(source) + '</b>' : '');
  }

  function emptyActions() {
    return [
      state.onlyPass ? { label: '显示全部（含未通过）', action: 'show-all' } : null,
      state.q ? { label: '清空搜索', action: 'clear-search' } : null,
      { label: '重新加载', action: 'retry-items' },
    ].filter(Boolean);
  }

  /** 渲染完整表头 + 表体：可排序表头、`ⓘ` 解释按钮、sticky 首列/操作列。 */
  function buildTable(rows) {
    const columns = columnsOf(state.asset);
    const head = columns.map((column) => {
      const sortKey = column.sort || column.key;
      const sortable = column.sortable !== false && hasSort(sortKey);
      const active = sortable && state.sort === sortKey;
      const classes = [
        column.align === 'right' ? 'is-num' : column.align === 'center' ? 'is-center' : '',
        sortable ? 'is-sortable' : '',
        column.sticky ? 'is-sticky-' + column.sticky : '',
        active ? 'is-sorted' : '',
      ].filter(Boolean).join(' ');
      const arrow = active ? '<span class="sort-arrow" aria-hidden="true">' + (state.order === 'desc' ? '↓' : '↑') + '</span>' : '<span class="sort-arrow" aria-hidden="true"></span>';
      const info = COLUMN_TIPS[column.tip || column.key]
        ? '<button type="button" class="th-info" data-tip-key="' + esc(column.tip || column.key) +
          '" aria-label="' + esc(column.label + ' 指标解释') + '" aria-expanded="false" title="' + esc(column.label + ' 指标解释（点击查看）') + '">ⓘ</button>'
        : '';
      return '<th class="' + classes + '"' +
        (sortable ? ' data-sort="' + esc(sortKey) + '" tabindex="0" aria-sort="' + (active ? (state.order === 'desc' ? 'descending' : 'ascending') : 'none') + '"' : '') +
        (column.width ? ' style="width:' + esc(column.width) + '"' : '') +
        '><span class="th-label">' + esc(column.label) + arrow + '</span>' + info + '</th>';
    }).join('');

    const body = rows.map((row) => {
      const cells = columns.map((column) => {
        const classes = [
          column.align === 'right' ? 'is-num' : column.align === 'center' ? 'is-center' : '',
          column.sticky ? 'is-sticky-' + column.sticky : '',
        ].filter(Boolean).join(' ');
        let content;
        try {
          content = typeof column.render === 'function' ? column.render(row) : esc(text(row[column.key]));
        } catch (error) {
          console.error('[screener] cell render failed', column.key, error);
          content = MISSING;
        }
        return '<td class="' + classes + '">' + content + '</td>';
      }).join('');
      return '<tr data-code="' + esc(row.code) + '" data-name="' + esc(row.name) + '" tabindex="0" role="button" ' +
        'aria-label="查看 ' + esc(row.name) + ' 详情" class="clickable-row' + (row.passed ? '' : ' row-fail') + '">' + cells + '</tr>';
    }).join('');

    return '<div class="table-wrap screener-table-wrap">' +
      '<p class="table-scroll-hint">左右滑动查看全部列 <span aria-hidden="true">→</span></p>' +
      '<table class="data-table screener-table"><thead><tr>' + head + '</tr></thead><tbody>' + body + '</tbody></table>' +
      '</div>';
  }

  function renderTable() {
    if (!tableEl) return;
    closeHeaderTip();
    if (state.error) {
      tableEl.innerHTML = stateError(state.error, 'items', '标的列表加载失败');
      renderPager();
      return;
    }
    if (!state.data) {
      tableEl.innerHTML = stateLoading('正在加载标的列表…', 'table');
      renderPager();
      return;
    }
    const rows = arr(state.data.items || state.data.rows);
    if (!rows.length) {
      // 空库与「筛选后无标的通过」是两种状态：不能把 initdb 后的 Top 0 说成没有合格标的。
      const hasRun = state.data.has_run === true || state.data.run_id != null;
      tableEl.innerHTML = hasRun
        ? stateEmpty('没有符合条件的标的', '本轮筛选已执行，但没有标的通过当前条件。试试关闭「只看通过」、清空搜索词或降低最低分。', emptyActions())
        : stateEmpty('尚未执行筛选', '当前数据库还没有筛选结果，这不等于「市场上没有合格标的」。请先运行一次筛选，再回来查看。', [{ label: '重新加载', action: 'retry-items' }]);
      renderPager();
      return;
    }
    try {
      tableEl.innerHTML = buildTable(rows);
    } catch (error) {
      console.error('[screener] table render failed', error);
      tableEl.innerHTML = stateError(error, 'items', '表格渲染失败');
      renderPager();
      return;
    }
    syncScrollHint();
    tableEl.querySelectorAll('tr[data-code]').forEach((tr) => {
      tr.addEventListener('click', (event) => {
        if (event.target instanceof Element && event.target.closest('a,button')) return;
        openDetail(tr.getAttribute('data-code'));
      });
      tr.addEventListener('keydown', (event) => {
        if (event.target instanceof Element && event.target.closest('a,button')) return;
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          openDetail(tr.getAttribute('data-code'));
        }
      });
    });
    updateOrderButton();
    renderPager();
  }

  /** 表格宽度超出容器时显示「左右滑动」提示（列数多，首列/操作列固定）。 */
  function syncScrollHint() {
    const wrap = tableEl ? tableEl.querySelector('.screener-table-wrap') : null;
    const hint = wrap ? wrap.querySelector('.table-scroll-hint') : null;
    if (!wrap || !hint) return;
    hint.classList.toggle('is-visible', wrap.scrollWidth > wrap.clientWidth + 4);
  }

  function sortBy(key) {
    if (!hasSort(key)) return;
    if (state.sort === key) state.order = state.order === 'desc' ? 'asc' : 'desc';
    else {
      state.sort = key;
      state.order = defaultOrder(key);
    }
    store.save('sc-sort', state.sort);
    store.save('sc-order', state.order);
    const sortSelect = root.querySelector('#sc-sort');
    if (sortSelect) sortSelect.value = state.sort;
    state.page = 1;
    closeHeaderTip();
    loadItems();
  }

  function renderPager() {
    if (!pagerEl) return;
    if (!state.data || state.error) {
      pagerEl.innerHTML = '';
      return;
    }
    const data = state.data;
    const page = isNum(data.page) ? data.page : state.page;
    const totalPages = isNum(data.total_pages) ? data.total_pages : Math.max(1, Math.ceil((data.total || 0) / (data.page_size || state.pageSize)));
    pagerEl.innerHTML = pager({
      page,
      totalPages,
      total: data.total,
      pageSize: data.page_size || state.pageSize,
      unit: '只',
    });
    pagerEl.querySelectorAll('[data-page]').forEach((button) => {
      button.addEventListener('click', () => {
        const next = Number(button.getAttribute('data-page'));
        if (!Number.isFinite(next) || next < 1 || next > totalPages) return;
        state.page = next;
        loadItems();
        const card = root.querySelector('.table-card');
        if (card) card.scrollIntoView({ block: 'start', behavior: 'smooth' });
      });
    });
  }

  function switchAsset(asset) {
    if (!ASSETS[asset] || asset === state.asset) return;
    state.asset = asset;
    store.save('asset', asset);
    state.page = 1;
    state.sort = 'score';
    state.order = 'desc';
    store.save('sc-sort', state.sort);
    store.save('sc-order', state.order);
    closeHeaderTip();
    renderTabs();
    renderToolbar();
    loadItems();
  }

  async function loadAssets() {
    state.assetsLoading = true;
    try {
      const { data, meta } = await api.screenerAssets({ signal: ctx.signal });
      state.assets = normalizeAssetsResponse(data);
      state.assetsMeta = meta || null;
      state.assetsError = null;
      if (state.assets.as_of) setGlobalDates({ screen: state.assets.as_of });
    } catch (error) {
      if (isAbortError(error)) return;
      state.assetsError = error;
    } finally {
      state.assetsLoading = false;
      renderTabs();
    }
  }

  async function loadItems() {
    const seq = ++state.seq;
    state.loading = true;
    state.error = null;
    state.data = state.data && state.data.asset === state.asset ? state.data : null;
    renderTable();
    renderStats();
    try {
      const { data, meta } = await api.screenerItems({
        asset: state.asset,
        only_pass: state.onlyPass ? 'true' : 'false',
        q: state.q.trim() || null,
        min_score: state.minScore || null,
        sort: state.sort,
        order: state.order,
        page: state.page,
        page_size: state.pageSize,
      }, { signal: ctx.signal });
      if (seq !== state.seq) return;
      state.data = isObj(data) ? data : { items: [], total: 0, page: 1, total_pages: 1 };
      state.itemsMeta = meta || null;
      if (!isNum(state.data.page)) state.data.page = state.page;
      state.error = null;
      const asOf = state.data.as_of || (meta && meta.as_of);
      if (asOf) setGlobalDates({ screen: asOf });
    } catch (error) {
      if (isAbortError(error) || seq !== state.seq) return;
      state.error = error;
    } finally {
      if (seq === state.seq) {
        state.loading = false;
        renderTable();
        renderStats();
        syncUrl();
      }
    }
  }

  function rowForCode(code) {
    const rows = arr(state.data && (state.data.items || state.data.rows));
    return rows.find((row) => String(row.code) === String(code)) || {};
  }

  function openDetail(code) {
    if (!code) return;
    const row = rowForCode(code);
    const drawer = state.drawer;
    if (drawer.controller) drawer.controller.abort();
    drawer.controller = new AbortController();
    const onPageAbort = () => drawer.controller.abort();
    ctx.signal.addEventListener('abort', onPageAbort, { once: true });

    drawer.asset = state.asset;
    drawer.code = code;
    drawer.name = row.name || code;
    drawer.data = null;
    drawer.error = null;
    drawer.loading = true;
    const seq = ++drawer.seq;

    openDrawer({
      title: drawer.name,
      subtitle: assetMeta(state.asset).full + ' · ' + code,
      body: stateLoading('正在加载标的详情…', 'lines'),
      onClose: () => {
        drawer.controller && drawer.controller.abort();
      },
    });

    api.screenerDetail(state.asset, code, { signal: drawer.controller.signal })
      .then(({ data, meta }) => {
        if (seq !== drawer.seq) return;
        drawer.data = isObj(data) ? data : {};
        drawer.meta = meta;
        drawer.error = null;
      })
      .catch((error) => {
        if (seq !== drawer.seq || isAbortError(error)) return;
        drawer.error = error;
      })
      .finally(() => {
        if (seq !== drawer.seq) return;
        drawer.loading = false;
        renderDrawer();
      });
  }

  function drawerShell(data, meta) {
    const item = obj(data.item || data.row);
    const series = obj(data.series);
    const plan = data.plan != null ? data.plan : item.plan;
    const checks = arr(data.checks || item.checks);
    const scoreDetail = obj(data.score_detail || item.score_detail);
    const notes = arr(data.notes);
    const reasons = arr(item.reasons || data.reasons);
    const flags = arr(item.flags || data.flags);
    const metricSources = obj(data.metric_sources || item.metric_sources);

    const changePct = percentValue(item, 'change_pct');
    const summary = [
      ['最新价', isNum(item.close) ? price(item.close, assetMeta(state.asset).digits) : MISSING],
      ['涨跌幅', isNum(changePct) ? signedPct(changePct, 2) : MISSING, isNum(changePct) ? (changePct > 0 ? 'up' : changePct < 0 ? 'down' : '') : ''],
      ['年化波动', pctField(item, 'vol_ann', 1)],
      ['ATR%', pctField(item, 'atr_pct', 2)],
      ['半衰期', days(item.half_life)],
      ['ADX', num(item.adx, 1)],
      ['Hurst', num(item.hurst, 2)],
      ['ADF p', num(item.adf_p, 3)],
      ['通道宽度', pctField(item, 'ch_width', 2)],
      ['20日均额', money(item.avg_amount)],
      ['换手率', ratioPct(item.turnover, 2)],
      ['涨跌停占比', ratioPct(item.limit_ratio, 2)],
      ['停牌占比', ratioPct(item.suspend_ratio, 2)],
      ['样本天数', isNum(item.n_days) ? int(item.n_days) + ' 日' : MISSING],
    ];
    const summaryHtml = '<div class="detail-metrics">' + summary.map(([label, value, tone]) => (
      '<div class="detail-metric"><span>' + esc(label) + '</span><b class="' + (tone ? 'is-' + tone : '') + '">' + esc(value) + '</b></div>'
    )).join('') + '</div>';

    const chartSection = (() => {
      const chart = priceChart({
        dates: series.dates,
        close: series.close,
        ma60: series.ma60,
        atr_upper: series.atr_upper,
        atr_lower: series.atr_lower,
        atrBand: series.atr_band || series.atrBand,
      }, { digits: assetMeta(state.asset).digits });
      return sectionCard({
        title: '价格走势',
        subtitle: '近 ' + (arr(series.dates).length || '—') + ' 个交易日 · MA60 · ATR 通道',
        body: chart.html,
        className: 'detail-section chart-card',
      });
    })();

    const planHtml = (() => {
      if (!plan || !isObj(plan) || Object.keys(plan).length === 0) {
        return sectionCard({
          title: '网格参数建议',
          body: '<p class="muted">该标的未通过硬过滤或后端未返回计划参数；可查看下方「硬过滤检查」。</p>',
          className: 'detail-section',
        });
      }
      const capital = isNum(plan.capital) ? plan.capital : null;
      const perGrid = isNum(plan.per_grid) ? plan.per_grid
        : (isNum(plan.per_grid_pct) && capital ? plan.per_grid_pct * capital : null);
      const items = [
        ['下轨', isNum(plan.lower) ? price(plan.lower, assetMeta(state.asset).digits) : MISSING],
        ['上轨', isNum(plan.upper) ? price(plan.upper, assetMeta(state.asset).digits) : MISSING],
        ['格距', ratioPct(plan.step_pct, 2)],
        ['格数', isNum(plan.grids) ? plan.grids + ' 格' : MISSING],
        ['建议底仓', ratioPct(plan.base_position)],
        ['每格资金', money(perGrid)],
        ['每格股数', isNum(plan.shares_per_grid) ? int(plan.shares_per_grid) + ' 股' : MISSING],
        ['一手门槛', isNum(plan.min_lot_cost) ? money(plan.min_lot_cost) + (plan.lot_affordable === false ? ' (不足1手)' : ' (可执行)') : MISSING],
        ['最小价位', isNum(plan.tick_size) ? plan.tick_size + ' 元' : MISSING],
        ['成本覆盖率', isNum(plan.cost_cover) ? plan.cost_cover.toFixed(1) + ' 倍' : MISSING],
        ['止损价', isNum(plan.stop_loss) ? price(plan.stop_loss, assetMeta(state.asset).digits) : MISSING],
      ];
      const planNotes = arr(plan.notes);
      return sectionCard({
        title: '网格参数建议',
        subtitle: capital ? '按示例资金 ' + money(capital) + ' 计算' : '',
        body: '<div class="plan-grid">' + items.map(([label, value]) => (
          '<div class="plan-item"><span>' + esc(label) + '</span><b>' + esc(value) + '</b></div>'
        )).join('') + '</div>' +
          (planNotes.length ? '<ul class="note-list">' + planNotes.map((note) => '<li>' + esc(note) + '</li>').join('') + '</ul>' : ''),
        className: 'detail-section',
      });
    })();

    const checksHtml = (() => {
      if (!checks.length) return '';
      const passed = checks.filter((check) => check && check.pass).length;
      return sectionCard({
        title: '硬过滤检查',
        subtitle: passed + ' / ' + checks.length + ' 项通过',
        body: '<ul class="check-list">' + checks.map((check) => {
          const ok = !!(check && check.pass);
          return '<li class="check-item ' + (ok ? 'is-ok' : 'is-fail') + '">' +
            '<span class="check-icon" aria-hidden="true">' + (ok ? '✓' : '✕') + '</span>' +
            '<span class="check-main"><span class="check-name">' + esc(check.name || check.key || '检查项') + '</span>' +
            (check.detail ? '<span class="check-detail">' + esc(check.detail) + '</span>' : '') + '</span>' +
            '<span class="check-value">' + esc(check.value == null ? MISSING : String(check.value)) + '</span>' +
            '</li>';
        }).join('') + '</ul>',
        className: 'detail-section',
      });
    })();

    const scoreHtml = (() => {
      const weights = obj(scoreDetail.weights);
      const keys = [];
      Object.keys(weights).forEach((key) => keys.push(key));
      Object.keys(scoreDetail).forEach((key) => {
        if (key !== 'total' && key !== 'weights' && !keys.includes(key) && isNum(scoreDetail[key])) keys.push(key);
      });
      if (!keys.length) return '';
      const total = scoreValue(scoreDetail.total);
      const rows = keys.map((key) => {
        const value = scoreValue(scoreDetail[key]);
        if (value == null) return '';
        const weight = isNum(weights[key]) ? Math.round(weights[key] * 100) : null;
        return '<div class="score-row"><span class="score-row-label">' + esc(DIM_LABELS[key] || key) +
          (weight == null ? '' : '<small>' + weight + '%</small>') + '</span>' +
          '<span class="score-row-track"><i style="width:' + value.toFixed(1) + '%"></i></span>' +
          '<span class="score-row-value">' + value.toFixed(0) + '</span></div>';
      }).join('');
      return sectionCard({
        title: '打分构成',
        subtitle: total == null ? '池内百分位加权' : total.toFixed(1) + ' / 100 综合评分',
        body: rows,
        className: 'detail-section',
      });
    })();

    const chipsHtml = (() => {
      if (!reasons.length && !flags.length) return '';
      return sectionCard({
        title: '入选理由 / 风险提示',
        body: (reasons.length ? '<div class="chip-block"><h4>入选理由</h4><div class="chips">' +
          reasons.map((reason) => '<span class="chip is-static">' + esc(reason) + '</span>').join('') + '</div></div>' : '') +
          (flags.length ? '<div class="chip-block"><h4>风险提示</h4><div class="chips">' +
            flags.map((flag) => '<span class="chip is-static is-warn">' + esc(flag) + '</span>').join('') + '</div></div>' : ''),
        className: 'detail-section',
      });
    })();

    const cbHtml = (() => {
      if (state.asset !== 'cb' && !isNum(item.cb_price)) return '';
      const rows = [
        ['转股价', isNum(item.conv_price) ? price(item.conv_price, 2) + ' 元' : MISSING],
        ['转股价值', isNum(item.conv_value) ? price(item.conv_value, 2) + ' 元' : MISSING],
        ['转股溢价率', ratioPct(item.premium_rate, 2)],
        ['纯债价值', isNum(item.pure_bond_value) ? price(item.pure_bond_value, 2) + ' 元' : MISSING],
        ['纯债溢价率', ratioPct(item.pure_bond_premium, 2)],
        ['双低值', num(item.double_low, 1)],
        ['剩余期限', years(item.remain_years)],
        ['发行规模', isNum(item.issue_scale) ? item.issue_scale.toFixed(1) + ' 亿元' : MISSING],
        ['信用评级', item.rating || MISSING],
        ['强赎进度', isNum(item.redeem_days) && isNum(item.redeem_need) ? item.redeem_days + ' / ' + item.redeem_need + ' 日' : MISSING],
        ['强赎状态', item.redeem_triggered ? '已触发 / 疑似强赎' : '未触发'],
        ['到期收益率', ratioPct(item.ytm, 2)],
        ['正股', item.stock_name ? esc(item.stock_name) + (item.stock_code ? '（' + esc(item.stock_code) + '）' : '') : MISSING],
      ];
      return sectionCard({
        title: '可转债条款',
        subtitle: '强赎条件：30 个交易日中 ≥15 日收盘 ≥ 转股价 × 130%',
        body: '<dl class="terms-grid">' + rows.map(([label, value]) => (
          '<div class="term-row"><dt>' + esc(label) + '</dt><dd>' + value + '</dd></div>'
        )).join('') + '</dl>',
        className: 'detail-section',
      });
    })();

    const sourcesHtml = (() => {
      const keys = Object.keys(metricSources);
      if (!keys.length) return '';
      return sectionCard({
        title: '指标来源',
        body: '<dl class="kv-list">' + keys.map((key) => (
          '<div class="kv-row"><dt>' + esc(key) + '</dt><dd>' + esc(String(metricSources[key])) + '</dd></div>'
        )).join('') + '</dl>',
        className: 'detail-section',
      });
    })();

    const notesHtml = notes.length
      ? sectionCard({ title: '备注', body: '<ul class="note-list">' + notes.map((note) => '<li>' + esc(note) + '</li>').join('') + '</ul>', className: 'detail-section' })
      : '';

    return '<div class="drawer-summary">' +
      '<div class="drawer-badges">' +
      badge(assetMeta(state.asset).full, 'info') +
      passBadge(item.passed, item.fail_reasons) +
      gradeBadge(item.grade) +
      (scoreValue(item.score) != null ? '<span class="drawer-score">评分 ' + scoreValue(item.score).toFixed(1) + '</span>' : '') +
      '</div>' +
      '<div class="drawer-meta-line">' +
      (item.exchange ? '<span>' + esc(item.exchange) + '</span>' : '') +
      (item.listing_date ? '<span>上市 ' + esc(item.listing_date) + '</span>' : '') +
      (item.as_of ? '<span>数据日期 ' + esc(dateFull(item.as_of)) + '</span>' : '') +
      (meta && meta.source ? '<span>来源 ' + esc(meta.source) + '</span>' : '') +
      '</div>' +
      summaryHtml +
      '</div>' +
      chartSection + planHtml + checksHtml + scoreHtml + chipsHtml + cbHtml + sourcesHtml + notesHtml;
  }

  function renderDrawer() {
    if (!getDrawerBody()) return;
    const drawer = state.drawer;
    if (drawer.error) {
      setDrawerContent({
        title: drawer.name,
        subtitle: assetMeta(drawer.asset).full + ' · ' + drawer.code,
        body: stateError(drawer.error, 'detail', '详情加载失败') +
          '<div class="drawer-retry-wrap"><button type="button" class="btn btn-sm" data-retry="detail">重新加载</button></div>',
      });
      const retry = document.querySelector('#drawer-body [data-retry="detail"]');
      if (retry) retry.addEventListener('click', () => openDetail(drawer.code));
      return;
    }
    if (!drawer.data) {
      setDrawerContent({ body: stateLoading('正在加载标的详情…', 'lines') });
      return;
    }
    const html = drawerShell(drawer.data, drawer.meta);
    setDrawerContent({
      title: drawer.name,
      subtitle: assetMeta(drawer.asset).full + ' · ' + drawer.code,
      body: html,
      foot: sourceFoot(drawer.meta || {}),
    });
    const chartWrap = document.querySelector('#drawer-body .price-chart');
    if (chartWrap) {
      const series = obj(drawer.data.series);
      priceChart({
        dates: series.dates,
        close: series.close,
        ma60: series.ma60,
        atr_upper: series.atr_upper,
        atr_lower: series.atr_lower,
        atrBand: series.atr_band || series.atrBand,
      }, { digits: assetMeta(drawer.asset).digits }).mount?.(chartWrap);
    }
  }

  /* ---------------------------------------------------------------- 事件 */

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    // 表头 `ⓘ`：点击浮动解释（阻止冒泡到排序）。
    const info = target.closest('.th-info');
    if (info) {
      event.preventDefault();
      event.stopPropagation();
      openHeaderTip(info, state.asset);
      return;
    }

    // 行内「分析」：跳转网格分析页并自动提交一次分析。
    const analyze = target.closest('[data-analyze]');
    if (analyze) {
      event.preventDefault();
      event.stopPropagation();
      const code = analyze.getAttribute('data-analyze');
      if (code) ctx.navigate('grid?code=' + encodeURIComponent(code) + '&autorun=1');
      return;
    }
    const detail = target.closest('[data-detail]');
    if (detail) {
      event.preventDefault();
      event.stopPropagation();
      openDetail(detail.getAttribute('data-detail'));
      return;
    }

    // 可排序表头（键盘 Enter / 空格同效）。
    const sortTh = target.closest('th[data-sort]');
    if (sortTh) sortBy(sortTh.getAttribute('data-sort'));

    const action = target.closest('[data-action]');
    if (action) {
      const name = action.getAttribute('data-action');
      if (name === 'show-all') {
        state.onlyPass = false;
        store.saveChecked('sc-only-pass', false);
        state.page = 1;
        const checkbox = root.querySelector('#sc-only-pass');
        if (checkbox) checkbox.checked = false;
        loadItems();
        return;
      }
      if (name === 'clear-search') {
        state.q = '';
        store.save('sc-search', '');
        state.page = 1;
        const input = root.querySelector('#sc-search');
        if (input) input.value = '';
        const clear = root.querySelector('[data-action="clear-search"]');
        if (clear) clear.hidden = true;
        loadItems();
        return;
      }
      if (name === 'retry-items') {
        loadItems();
        return;
      }
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'items') loadItems();
    }
  });

  root.addEventListener('keydown', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const th = target.closest('th[data-sort]');
    if (th && !target.closest('.th-info') && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      sortBy(th.getAttribute('data-sort'));
    }
  });

  // 点击其他位置 / Esc / 滚动 / 缩放时关闭表头解释浮层。
  const onDocumentClick = (event) => {
    if (!tipOwner) return;
    const target = event.target instanceof Element ? event.target : null;
    if (target && (target.closest('.th-info') || (tipEl && tipEl.contains(target)))) return;
    closeHeaderTip();
  };
  const onDocumentKey = (event) => {
    if (event.key === 'Escape' && tipOwner) {
      event.preventDefault();
      closeHeaderTip();
    }
  };
  const onScrollOrResize = () => {
    if (tipOwner) closeHeaderTip();
    syncScrollHint();
  };
  document.addEventListener('click', onDocumentClick);
  document.addEventListener('keydown', onDocumentKey);
  window.addEventListener('scroll', onScrollOrResize, true);
  window.addEventListener('resize', onScrollOrResize);

  renderTabs();
  renderToolbar();
  loadAssets();
  loadItems();

  return {
    destroy() {
      document.removeEventListener('click', onDocumentClick);
      document.removeEventListener('keydown', onDocumentKey);
      window.removeEventListener('scroll', onScrollOrResize, true);
      window.removeEventListener('resize', onScrollOrResize);
      closeHeaderTip();
      if (state.drawer.controller) state.drawer.controller.abort();
      closeDrawer();
    },
  };
}

