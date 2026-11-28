/**
 * #/backtest 5 分钟回测：单次回测 + k × 止损参数高原 + TPE 参数搜索 + 绩效报告。
 *
 * 独立页面：不共享 #/grid 的 DOM / 状态，只复用公共 api / ui / charts / format。
 * 后端契约（另一模块实现）：
 * - GET  api/v1/backtest5m/options  -> {code,name,start,end,bars_5m,bars_daily}[] + defaults
 * - POST api/v1/backtest5m/run      -> {context, config, summary, equity, trades}
 * - POST api/v1/backtest5m/plateau  -> {k_values, stop_losses, cells, folds, locked, summary, data_snapshot}
 * - POST api/v1/backtest5m/report   -> {path, file_name, engine, bytes, generated_at, summary, warnings}
 * - GET  api/v1/backtest5m/report/<file_name>（同源下载 / 直接打开）
 * - POST api/v1/backtest5m/optimize -> {search, best, baseline_grid, top, summary, context, data_snapshot}
 * 三个 POST 的 body 都支持可选的 price_limit_pct（涨跌停阈值%，0=关闭）。
 * 页面只展示后端数值，不做任何回测/净值计算；接口未就绪时给出可操作的提示而不是白屏。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, pct, ratioPct, money, humanizeKey, text, stamp, MISSING,
} from '../format.js';
import {
  stateLoading, stateEmpty, stateError, kpiGrid, dataTable, badge,
  inlineNotice, toast,
} from '../ui.js';
import { backtestEquityChart, heatmap } from '../charts.js';
import { installMemory, memoryFor, saveValue } from '../memory.js';

const DATA_NOTE = '5 分钟数据优先读本地缓存（data/intraday.sqlite3）；缺失时由应用层补数，provider 链为 BaoStock 长历史 → 东方财富（约 31 个交易日）→ 腾讯（约 320 根），日线用于计算网格区间与 ATR（无未来函数）。';
const FEATURE_NOTE = '涨跌停阈值用于跳过开盘即封板、无法成交的 5 分钟 bar（0 = 关闭）；绩效报告默认 auto（优先 quantstats，未安装或生成失败时自动回退内置自包含引擎）；参数搜索在样本内用 TPE（optuna 缺失时退化为网格穷举）选参，再到样本外验证；参数高原可选穷举（热力图完整）或 TPE（更快但热力图稀疏）。以上均为历史回测结果，不代表未来收益，也不构成任何投资建议。';
const CACHE_MISS_RE = /缓存(中|里)?没有|缓存不存在|没有可用.*5 分钟|5 分钟历史只有|bar 数不足|不足\s*2000\s*根/;

function isCacheMiss(error) {
  const message = String((error && error.message) || '');
  return !!error && (error.status === 400 || !error.status) && CACHE_MISS_RE.test(message);
}

const LONG_CODES = new Set(['600000', '601398', '002026', '002541', '300888']);

const DEFAULTS = {
  capital: 100000,
  fee: 0.025,
  min_fee: 5,
  k: 0.7,
  stop_loss_pct: 5,
  max_positions: 0,
  slippage_pct: 0.05,
  price_limit_pct: 9.9,
  start: '',
  end: '',
  k_start: 0.5,
  k_end: 1.5,
  k_step: 0.05,
  stop_losses: '0,3,5,8',
  window_days: 126,
  in_sample_ratio: 0.7,
  final_blind_days: 63,
  min_oos_days: 30,
  primary_metric: 'realized_annual_pct',
  optimize_min_oos_days: 30,
  // 参数高原扫描方式（后端 DEFAULT_PLATEAU_PARAMS 同名键）
  plateau_sampler: 'tpe',
  plateau_n_trials: 24,
  plateau_seed: 42,
  plateau_startup_trials: 8,
  n_trials: 40,
  seed: 42,
  sampler: 'tpe',
  startup_trials: 8,
  compare_grid: true,
  report_engine: 'auto',
  report_max_trades: 200,
};

const METRIC_LABELS = {
  realized_annual_pct: '已实现年化',
  total_annual_pct: '总年化收益',
  total_return_pct: '总收益率',
  calmar: '卡玛比率',
  sharpe: '夏普比率',
  sortino: '索提诺比率',
  max_drawdown_pct: '最大回撤',
  win_rate_pct: '胜率',
  profit_factor: '盈亏比',
  stop_count: '止损次数',
  exposure_pct: '持仓暴露',
  trade_count: '交易次数',
};

const FIELD_LABELS = {
  ...METRIC_LABELS,
  code: '标的代码',
  name: '标的名称',
  start: '开始日期',
  end: '结束日期',
  start_date: '开始日期',
  end_date: '结束日期',
  bars_5m: '5分钟K线数',
  bars_daily: '日线K线数',
  trading_days: '交易日数',
  capital: '总资金',
  fee: '单边佣金率',
  fee_pct: '单边佣金率',
  min_fee: '最低佣金',
  slippage_pct: '滑点率',
  max_positions: '最大持仓格数',
  price_limit_pct: '涨跌停阈值',
  stamp_tax_rate: '卖出印花税率',
  stamp_tax_pct: '卖出印花税率',
  transfer_fee_pct: '双边过户费率',
  tick_size: '最小变动价位',
  lot_size: '每手单位',
  single_lot: '单网格1手模式',
  auto_base_position: '自动建立底仓',
  band_mode: '区间算法',
  lower: '网格下限',
  upper: '网格上限',
  anchor_price: '锚定价格',
  shares_per_grid: '每格股数',
  gap_pct: '网格间距',
  k: '密度参数 k',
  stop_loss_pct: '破网止损',
  stop_loss: '破网止损',
  net_profit: '净利（含浮盈）',
  realized_pnl: '已实现盈亏',
  unrealized_pnl: '未实现盈亏',
  total_fees: '总交易费用',
  volatility_pct: '年化波动率',
  annual_pct: '年化收益率',
  rounds: '完整回合数',
  buy_count: '买入次数',
  sell_count: '卖出次数',
  skipped_buys: '资金不足跳过',
  limit_locked_bars: '涨跌停锁死K线',
  metrics_engine: '指标引擎',
  source: '数据来源',
  selection: '选参方式',
  plateau_score: '高原稳健分',
  atr_pct: '波动率 ATR%',
  capital_constrained: '资金受限拉宽',
  daily_context_end: '日线校准截止日',
  oos_coverage_days: '样本外覆盖天数',
  oos_coverage_months: '样本外覆盖月数',
  positive_oos_ratio: '样本外为正比例',
  fold_count: '有效窗口数',
  skipped_folds: '跳过窗口数',
  parameter_change_count: '参数变更次数',
  blind_positive: '盲测是否为正',
};

const REASON_LABELS = {
  grid: '网格成交',
  grid_gap: '跳空成交',
  stop: '破网止损',
  stop_liquidation: '止损清仓',
  auto_base: '初始底仓',
  init_base: '初始底仓',
  init: '初始建仓',
};

function fieldZh(key) {
  return FIELD_LABELS[key] || humanizeKey(key);
}

function biHtml(zh, en) {
  return '<span class="bt-bi"><span class="bt-bi-zh">' + esc(zh) + '</span>' +
    (en ? '<span class="bt-bi-en">' + esc(en) + '</span>' : '') + '</span>';
}

function reasonLabel(val) {
  const k = String(val || '').trim();
  return REASON_LABELS[k] || k || MISSING;
}

function metricLabel(key) {
  return METRIC_LABELS[key] || humanizeKey(key);
}

function metricText(key, value) {
  if (!isNum(value)) return MISSING;
  return String(key).endsWith('_pct') ? pct(value, 2) : num(value, 2);
}

function formatK(value) {
  if (!isNum(value)) return MISSING;
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
}

/** `sh.600000` -> `600000`，仅用于展示与长历史标记判断。 */
function plainCode(code) {
  return String(code || '').replace(/^[a-z]+[.:]?/i, '');
}

function firstNum(source, keys) {
  if (!isObj(source)) return null;
  for (const key of keys) {
    if (isNum(source[key])) return source[key];
  }
  return null;
}

function firstValue(source, keys) {
  if (!isObj(source)) return null;
  for (const key of keys) {
    const value = source[key];
    if (value != null && value !== '') return value;
  }
  return null;
}

function humanSide(value) {
  const key = String(value || '').toLowerCase();
  if (['buy', 'b', 'bought', '买入', '开仓'].includes(key)) return { label: '买入', tone: 'up' };
  if (['sell', 's', 'sold', '卖出', '平仓'].includes(key)) return { label: '卖出', tone: 'down' };
  return { label: value == null ? MISSING : String(value), tone: 'flat' };
}

/**
 * 按项目单位约定格式化：`_pct` 后缀 = 百分数值，其余 = 小数比例。
 * 不按量级猜测（避免 0.12 被误判成 12% 或 0.12%）。
 */
function pctBySuffix(source, pctKeys, ratioKeys, digits = 2) {
  const pctValue = firstNum(source, pctKeys);
  if (pctValue != null) return pct(pctValue, digits);
  const ratioValue = firstNum(source, ratioKeys);
  if (ratioValue != null) return ratioPct(ratioValue, digits);
  return null;
}

function formatScalar(value) {
  if (!isNum(value)) return MISSING;
  if (Number.isInteger(value)) return int(value);
  const abs = Math.abs(value);
  if (abs >= 1000) return int(value);
  if (abs >= 1) return value.toFixed(2).replace(/0+$/, '').replace(/\.$/, '');
  return value.toFixed(4).replace(/0+$/, '').replace(/\.$/, '');
}

function kvList(source, { skip = [] } = {}) {
  if (!isObj(source)) return '<p class="muted">后端未返回该区块。</p>';
  const rows = Object.keys(source)
    .filter((key) => !skip.includes(key))
    .filter((key) => {
      const value = source[key];
      return isNum(value) || typeof value === 'string' || typeof value === 'boolean';
    })
    .map((key) => {
      const value = source[key];
      const display = isNum(value)
        ? formatScalar(value)
        : (typeof value === 'boolean' ? (value ? '是' : '否') : esc(String(value)));
      return '<div class="kv-row"><dt>' + biHtml(fieldZh(key), key) + '</dt><dd>' + display + '</dd></div>';
    });
  if (!rows.length) return '<p class="muted">该区块没有可展示的标量字段。</p>';
  return '<dl class="kv-list">' + rows.join('') + '</dl>';
}

function summaryKpis(summary) {
  const totalText = pctBySuffix(summary, ['total_return_pct', 'return_pct', 'cum_return_pct'], ['total_return', 'cum_return', 'return']);
  const annualText = pctBySuffix(
    summary,
    ['total_annual_pct', 'annual_pct', 'annual_return_pct', 'annualized_pct', 'cagr_pct', 'realized_annual_pct'],
    ['annual_return', 'annualized_return', 'cagr'],
  );
  const drawdownValue = firstNum(summary, ['max_drawdown_pct', 'mdd_pct', 'drawdown_pct']);
  const drawdownRatio = firstNum(summary, ['max_drawdown', 'mdd', 'drawdown']);
  const drawdownText = drawdownValue != null ? pct(Math.abs(drawdownValue), 2)
    : drawdownRatio != null ? ratioPct(Math.abs(drawdownRatio), 2) : null;
  const sharpe = firstNum(summary, ['sharpe', 'sharpe_ratio']);
  const calmar = firstNum(summary, ['calmar', 'calmar_ratio']);
  const winText = pctBySuffix(summary, ['win_rate_pct', 'win_pct'], ['win_rate'], 1);
  const trades = firstNum(summary, ['trade_count', 'trades', 'n_trades', 'rounds']);
  const fees = firstNum(summary, ['total_fees', 'fees', 'fee_paid', 'total_fee']);
  const stops = firstNum(summary, ['stop_count', 'stops', 'stop_loss_count', 'stopped']);
  const totalRaw = firstNum(summary, ['total_return_pct', 'return_pct', 'cum_return_pct', 'total_return', 'cum_return', 'return']);
  const annualRaw = firstNum(summary, ['total_annual_pct', 'annual_pct', 'annual_return_pct', 'annualized_pct', 'cagr_pct', 'realized_annual_pct', 'annual_return', 'annualized_return', 'cagr']);
  const netProfit = firstNum(summary, ['net_profit']);
  const cards = [
    { label: '总收益', sub: '<span class="bt-en-sub">total_return_pct</span>', value: totalText == null ? '—' : totalText, tone: isNum(totalRaw) ? (totalRaw > 0 ? 'up' : totalRaw < 0 ? 'down' : '') : '' },
    { label: '年化收益', sub: '<span class="bt-en-sub">total_annual_pct</span>', value: annualText == null ? '—' : annualText, tone: isNum(annualRaw) ? (annualRaw > 0 ? 'up' : annualRaw < 0 ? 'down' : '') : '' },
    { label: '最大回撤', sub: '<span class="bt-en-sub">max_drawdown_pct</span>', value: drawdownText == null ? '—' : drawdownText },
    { label: '夏普比率', sub: '<span class="bt-en-sub">Sharpe</span>', value: sharpe == null ? '—' : num(sharpe, 2) },
    { label: '卡玛比率', sub: '<span class="bt-en-sub">Calmar</span>', value: calmar == null ? '—' : num(calmar, 2) },
    { label: '胜率', sub: '<span class="bt-en-sub">win_rate_pct</span>', value: winText == null ? '—' : winText },
    { label: '交易次数', sub: '<span class="bt-en-sub">trade_count</span>', value: trades == null ? '—' : int(trades), unit: trades == null ? '' : '次' },
    { label: '总费用', sub: '<span class="bt-en-sub">total_fees</span>', value: fees == null ? '—' : money(fees) },
    { label: '止损次数', sub: '<span class="bt-en-sub">stop_count</span>', value: stops == null ? '—' : int(stops), unit: stops == null ? '' : '次', tone: stops ? 'warn' : '' },
    { label: '净利（含浮盈）', sub: '<span class="bt-en-sub">net_profit</span>', value: netProfit == null ? '—' : money(netProfit), tone: isNum(netProfit) ? (netProfit > 0 ? 'up' : netProfit < 0 ? 'down' : '') : '' },
  ];
  return kpiGrid(cards);
}

function tradesTable(trades) {
  const rows = arr(trades).filter(isObj);
  if (!rows.length) return stateEmpty('没有成交记录', '当前区间内没有触发撮合，或后端未返回 trades。');
  const has = (key) => rows.some((row) => row[key] != null);
  const columns = [
    {
      key: 'time',
      label: '时间',
      render: (row) => esc(text(row.ts || row.datetime || row.date || row.time || row.timestamp || row.trade_date)),
    },
  ];
  if (has('side') || has('action') || has('type')) {
    columns.push({
      key: 'side',
      label: '方向',
      align: 'center',
      render: (row) => {
        const side = humanSide(firstValue(row, ['side', 'action', 'type']));
        return '<span class="is-' + side.tone + '">' + esc(side.label) + '</span>';
      },
    });
  }
  if (has('level_index')) {
    columns.push({
      key: 'level_index',
      label: '触发档位',
      align: 'right',
      render: (row) => (isNum(row.level_index) ? '#' + (Number(row.level_index) + 1) : MISSING),
    });
  }
  if (has('reason')) {
    columns.push({ key: 'reason', label: '触发原因', render: (row) => esc(reasonLabel(row.reason)) });
  }
  if (has('price') || has('fill_price') || has('trade_price')) {
    columns.push({
      key: 'price',
      label: '价格',
      align: 'right',
      render: (row) => num(firstValue(row, ['price', 'fill_price', 'trade_price']), 3),
    });
  }
  if (has('shares') || has('qty') || has('volume')) {
    columns.push({
      key: 'shares',
      label: '股数',
      align: 'right',
      render: (row) => int(firstValue(row, ['shares', 'qty', 'volume', 'amount_shares'])),
    });
  }
  if (has('amount')) {
    columns.push({ key: 'amount', label: '金额', align: 'right', render: (row) => money(row.amount) });
  }
  if (has('fee')) {
    columns.push({ key: 'fee', label: '佣金', align: 'right', render: (row) => money(row.fee) });
  }
  if (has('stamp_tax')) {
    columns.push({ key: 'stamp_tax', label: '印花税', align: 'right', render: (row) => money(row.stamp_tax) });
  }
  if (has('transfer_fee')) {
    columns.push({ key: 'transfer_fee', label: '过户费', align: 'right', render: (row) => money(row.transfer_fee) });
  }
  if (has('pnl') || has('profit') || has('realized_pnl')) {
    columns.push({
      key: 'pnl',
      label: '平仓盈亏',
      align: 'right',
      render: (row) => {
        const side = String(firstValue(row, ['side', 'action', 'type']) || '').toLowerCase();
        if (side === 'buy' || side === 'b') return '<span class="muted">—</span>';
        const value = firstNum(row, ['pnl', 'profit', 'realized_pnl']);
        if (value == null) return MISSING;
        return '<span class="is-' + (value > 0 ? 'up' : value < 0 ? 'down' : '') + '">' + money(value) + '</span>';
      },
    });
  }
  if (has('pnl_pct') || has('return_pct')) {
    columns.push({
      key: 'pnl_pct',
      label: '收益率',
      align: 'right',
      render: (row) => {
        const value = firstNum(row, ['pnl_pct', 'return_pct']);
        if (value == null) return MISSING;
        return '<span class="is-' + (value > 0 ? 'up' : value < 0 ? 'down' : '') + '">' + pct(value, 2) + '</span>';
      },
    });
  }
  if (columns.length === 1) {
    // 未识别出常见字段时，按后端实际键名生成通用列，方便联调定位。
    const sample = rows[0];
    Object.keys(sample).slice(0, 9).forEach((key) => {
      if (key === 'time' || columns.some((column) => column.key === key)) return;
      columns.push({
        key,
        label: key,
        align: isNum(sample[key]) ? 'right' : undefined,
        render: (row) => {
          const value = row[key];
          if (isNum(value)) return String(value);
          if (isObj(value) || Array.isArray(value)) return '<span class="muted">…</span>';
          return esc(text(value));
        },
      });
    });
  }
  return dataTable(columns, rows.slice(0, 200), {
    emptyHtml: stateEmpty('没有成交记录'),
  });
}

function foldsTable(folds, primaryMetric) {
  const rows = arr(folds).filter(isObj);
  if (!rows.length) return stateEmpty('没有窗口明细', '后端未返回 folds。');
  const metricKey = primaryMetric || 'realized_annual_pct';
  const columns = [
    { key: 'in_sample', label: '样本内区间', render: (row) => esc(text(row.in_sample_start)) + ' ~ ' + esc(text(row.in_sample_end)) },
    { key: 'oos', label: '样本外区间', render: (row) => esc(text(row.oos_start)) + ' ~ ' + esc(text(row.oos_end)) },
    { key: 'oos_days', label: 'OOS 天数', align: 'right', render: (row) => int(row.oos_days) },
    { key: 'selected_k', label: '选中 k', align: 'right', render: (row) => formatK(firstNum(row, ['selected_k', 'k'])) },
    { key: 'selected_stop', label: '选中止损', align: 'right', render: (row) => (isNum(row.selected_stop_loss) ? formatK(row.selected_stop_loss) + '%' : MISSING) },
    { key: 'atr_pct', label: 'ATR%', align: 'right', render: (row) => (isNum(row.atr_pct) ? pct(row.atr_pct, 2) : MISSING) },
    {
      key: 'in_metric',
      label: '样本内 ' + metricLabel(metricKey),
      align: 'right',
      render: (row) => metricText(metricKey, firstNum(obj(row.in_sample_metrics), [metricKey])),
    },
    {
      key: 'oos_metric',
      label: '样本外 ' + metricLabel(metricKey),
      align: 'right',
      render: (row) => {
        const value = firstNum(obj(row.oos_metrics), [metricKey]);
        if (value == null) return MISSING;
        return '<b class="' + (value > 0 ? 'is-up' : value < 0 ? 'is-down' : '') + '">' + metricText(metricKey, value) + '</b>';
      },
    },
    {
      key: 'oos_stop',
      label: '样本外止损',
      align: 'right',
      render: (row) => {
        const value = firstNum(obj(row.oos_metrics), ['stop_count']);
        return value == null ? MISSING : int(value) + ' 次';
      },
    },
  ];
  // TPE 模式下每个 fold 会带 search 对象（grid 模式为 null）：加一列显示本次选参搜索。
  if (rows.some((row) => isObj(row.search))) {
    columns.push({
      key: 'search',
      label: '本次选参搜索',
      align: 'center',
      render: (row) => {
        const search = obj(row.search);
        if (!Object.keys(search).length) return '<span class="muted">穷举</span>';
        const strategy = String(search.strategy || '').toLowerCase() === 'grid' ? '穷举' : 'TPE';
        const evaluated = isNum(search.evaluated) ? int(search.evaluated) : MISSING;
        const gridPoints = isNum(search.grid_points) ? int(search.grid_points) : MISSING;
        const label = strategy + ' ' + evaluated + '/' + gridPoints;
        const reason = search.fallback_reason ? String(search.fallback_reason) : '';
        const tip = reason ? label + '；回退原因：' + reason : label + '（实际评估 / 网格点数）';
        return '<span title="' + esc(tip) + '">' + esc(label) + '</span>';
      },
    });
  }
  if (!rows.some((row) => row.selected_k != null || row.oos_start != null)) {
    // 兜底：未知契约时按 scalar 字段生成通用表，方便联调。
    const keys = Object.keys(rows[0]).filter((key) => {
      const value = rows[0][key];
      return isNum(value) || typeof value === 'string' || typeof value === 'boolean';
    }).slice(0, 10);
    return dataTable(keys.map((key) => ({
      key,
      label: humanizeKey(key),
      align: isNum(rows[0][key]) ? 'right' : undefined,
      render: (row) => {
        const value = row[key];
        if (isNum(value)) return formatScalar(value);
        if (typeof value === 'boolean') return value ? '是' : '否';
        return esc(text(value));
      },
    })), rows);
  }
  return dataTable(columns, rows);
}

/**
 * 参数高原扫描统计：sampler、TPE 实际评估量、全网格评估量、加速比、热力图覆盖。
 * grid 模式后端 trials_evaluated=0、speedup_vs_grid=null，这里显示“全部穷举”与 —。
 */
function plateauSearchStats(summary, config) {
  const summaryObj = obj(summary);
  const configObj = obj(config);
  const sampler = String(firstValue(summaryObj, ['sampler']) || firstValue(configObj, ['sampler']) || 'grid').toLowerCase();
  const isTpe = sampler === 'tpe';
  const nTrials = firstNum(summaryObj, ['n_trials']) ?? firstNum(configObj, ['n_trials']);
  const cellsTotal = firstNum(summaryObj, ['cells_total']);
  const cellsEvaluated = firstNum(summaryObj, ['cells_evaluated']);
  const trialsEvaluated = firstNum(summaryObj, ['trials_evaluated']);
  const speedup = firstNum(summaryObj, ['speedup_vs_grid']);
  const foldCount = firstNum(summaryObj, ['fold_count']);
  const gridEvaluations = isNum(cellsTotal) && isNum(foldCount) ? cellsTotal * foldCount : null;
  const rows = [
    ['扫描方式', isTpe ? '贝叶斯采样（TPE，更快，热力图稀疏）' : '穷举（grid，热力图完整）'],
    ['n_trials（仅 TPE 生效）', isNum(nTrials) ? int(nTrials) + ' 次' : MISSING],
    ['离散网格点数（k × 止损）', isNum(cellsTotal) ? int(cellsTotal) + ' 个组合' : MISSING],
    [
      '实际评估次数',
      isTpe
        ? (isNum(trialsEvaluated) ? int(trialsEvaluated) + ' 次' : MISSING)
        : (isNum(gridEvaluations) ? int(gridEvaluations) + ' 次（全部穷举）' : MISSING),
    ],
    ['全网格评估量（窗口 × 网格点数）', isNum(gridEvaluations) ? int(gridEvaluations) + ' 次' : MISSING],
    ['加速比（相对全网格）', isTpe && isNum(speedup) ? num(speedup, 1) + '×' : MISSING],
    [
      '热力图覆盖',
      isNum(cellsEvaluated) && isNum(cellsTotal)
        ? int(cellsEvaluated) + ' / ' + int(cellsTotal) + ' 个组合'
        : MISSING,
    ],
  ];
  return {
    sampler,
    isTpe,
    sparse: isTpe && isNum(cellsEvaluated) && isNum(cellsTotal) && cellsEvaluated < cellsTotal,
    html: '<dl class="kv-list">' + rows.map(([label, value]) => (
      '<div class="kv-row"><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>'
    )).join('') + '</dl>',
  };
}

function limitationList(data) {
  const snapshot = obj(data.data_snapshot);
  const summary = obj(data.summary);
  const items = arr(snapshot.limitations).length ? arr(snapshot.limitations)
    : arr(summary.limitations).length ? arr(summary.limitations)
      : arr(data.limitations);
  const fallback = [
    '5 分钟数据优先读本地 intraday.sqlite3 缓存；缺失时补数链为 BaoStock 长历史 → 东方财富（约 31 个交易日）→ 腾讯（约 320 根），长历史通常仅 600000 / 601398 / 002026 / 002541 / 300888 覆盖。',
    '网格区间与 ATR 只用每个窗口开始日之前的日线计算（无未来函数）；5 分钟 K 线用于事件驱动撮合，最终盲测段不参与选参。',
    '撮合按 5 分钟 bar 判定触线，涨跌停阈值用于跳过开盘即封板、无法成交的 bar（0 = 关闭）。',
    '回测含双边佣金、最低佣金、卖出印花税与滑点；历史回测不代表未来收益，5 分钟撮合与实盘成交仍有差异。',
  ];
  return (items.length ? items : fallback).filter(Boolean)
    .map((item) => '<li>' + esc(String(item)) + '</li>').join('');
}

/* ------------------------------------------------------------------ 绩效报告 */

const REPORT_ENGINE_OPTIONS = [
  ['auto', '自动（优先 quantstats）'],
  ['builtin', '内置（自包含）'],
  ['quantstats', 'quantstats（需后端安装）'],
];

const REPORT_ENGINE_LABELS = {
  auto: '自动（优先 quantstats）',
  builtin: '内置（自包含）',
  quantstats: 'quantstats',
};

function engineLabel(value) {
  const key = String(value || '').toLowerCase();
  return REPORT_ENGINE_LABELS[key] || (value ? String(value) : MISSING);
}

function formatBytes(value) {
  if (!isNum(value) || value < 0) return MISSING;
  if (value >= 1048576) return (value / 1048576).toFixed(2) + ' MB';
  if (value >= 1024) return (value / 1024).toFixed(1) + ' KB';
  return int(value) + ' B';
}

function formatDurationMs(value) {
  if (!isNum(value) || value < 0) return MISSING;
  if (value < 1000) return int(value) + ' ms';
  const seconds = value / 1000;
  if (seconds < 60) return seconds.toFixed(1) + ' 秒';
  const minutes = Math.floor(seconds / 60);
  const rest = Math.round(seconds % 60);
  return int(minutes) + ' 分 ' + int(rest) + ' 秒';
}

/**
 * 绩效报告区块：引擎选择 + 生成按钮 + 结果 / 告警 / 同源下载链接。
 * 只消费页面状态快照，不直接访问网络，便于在 loading / error / success 之间重绘。
 */
function reportPanelHtml({ engine = 'auto', maxTrades = 200, loading = false, error = null, data = null, requestedEngine = '' } = {}) {
  const controls =
    '<div class="bt-report-controls">' +
    '<div class="field"><label class="field-label" for="bt-report-engine">报告引擎</label>' +
    '<select id="bt-report-engine" class="select"' + (loading ? ' disabled' : '') + '>' +
    REPORT_ENGINE_OPTIONS.map(([key, label]) => (
      '<option value="' + esc(key) + '"' + (key === engine ? ' selected' : '') + '>' + esc(label) + '</option>'
    )).join('') +
    '</select></div>' +
    '<div class="field"><label class="field-label" for="bt-report-max-trades">成交明细上限（笔）</label>' +
    '<input id="bt-report-max-trades" class="input" type="number" min="1" max="2000" step="1" value="' +
    esc(String(maxTrades)) + '"' + (loading ? ' disabled' : '') + '></div>' +
    '<div class="field field-actions"><button type="button" class="btn btn-primary" id="bt-report-submit" data-action="bt-report-run"' +
    (loading ? ' disabled' : '') + '>' + (loading ? '生成中…' : '生成绩效报告') + '</button></div>' +
    '</div>';
  let output = '';
  if (error) {
    output = stateError(
      error, 'bt-report', '绩效报告生成失败',
      '若提示 5 分钟历史不足，请稍后重试或先补充该标的缓存；quantstats 不可用时后端会自动回退内置自包含引擎。',
    );
  } else if (loading) {
    output = stateLoading('正在按最近一次回测参数重新回测并渲染自包含 HTML 报告…', 'lines');
  } else if (data) {
    const warnings = arr(data.warnings);
    const usedEngine = String(data.engine || '');
    const requested = String(requestedEngine || '');
    const fellBackToBuiltin = usedEngine === 'builtin'
      && (requested === 'quantstats' || requested === 'auto');
    const fallbackNotice = !fellBackToBuiltin
      ? ''
      : requested === 'quantstats'
        ? inlineNotice(
          'quantstats 引擎不可用或生成失败，后端已回退内置自包含引擎。若需要 quantstats 报告，请在运行后端的 Python 环境安装 ' +
          '<span class="mono">quantstats</span> 与 <span class="mono">pandas</span> 后重试。',
          'warn',
        )
        : inlineNotice(
          'auto 优先 quantstats，当前后端环境未安装或无法使用 quantstats，已自动回退内置自包含引擎；' +
          '安装 <span class="mono">quantstats</span> 与 <span class="mono">pandas</span> 后重新生成即可得到 quantstats 报告。',
          'info',
        );
    const fileName = data.file_name == null ? '' : String(data.file_name);
    const href = fileName ? api.backtest5mReportUrl(fileName) : '';
    output =
      '<div class="bt-report-meta">' +
      '<span class="chip is-static">引擎 <b>' + esc(engineLabel(usedEngine)) + '</b></span>' +
      '<span class="chip is-static">生成时间 <b>' + esc(stamp(data.generated_at)) + '</b></span>' +
      '<span class="chip is-static">大小 <b>' + esc(formatBytes(firstNum(data, ['bytes']))) + '</b></span>' +
      '<span class="chip is-static">文件 <b class="mono">' + esc(fileName || MISSING) + '</b></span>' +
      '</div>' +
      fallbackNotice +
      (warnings.length
        ? inlineNotice(
          '<b>报告提示</b><ul class="risk-list">' + warnings.map((item) => '<li>' + esc(String(item)) + '</li>').join('') + '</ul>',
          'warn',
        )
        : '') +
      (href
        ? '<div class="bt-report-actions">' +
          '<a class="btn btn-sm btn-primary" href="' + esc(href) + '" target="_blank" rel="noopener">打开报告 →</a>' +
          '<span class="metric-caption">报告为服务端生成的自包含 HTML，同源打开，可直接打印或另存。</span>' +
          '</div>'
        : '');
  } else {
    output = '<p class="metric-caption">默认 auto：优先 quantstats，未安装或生成失败时自动回退内置（自包含）引擎；切换引擎不会自动生成，需点击「生成绩效报告」。回退原因会显示在 warnings / 提示中。</p>';
  }
  return controls + '<div id="bt-report-output" class="bt-report-output">' + output + '</div>';
}

/* ------------------------------------------------------------------ 参数搜索（TPE） */

const COMPARE_METRIC_ROWS = [
  { key: 'total_return_pct', label: '总收益率', kind: 'pct', tone: true },
  { key: 'total_annual_pct', label: '总年化收益', kind: 'pct', tone: true },
  { key: 'max_drawdown_pct', label: '最大回撤', kind: 'drawdown' },
  { key: 'sharpe', label: '夏普比率', kind: 'num', tone: true },
  { key: 'calmar', label: '卡玛比率', kind: 'num', tone: true },
  { key: 'win_rate_pct', label: '胜率', kind: 'pct' },
];

const TRIAL_STATE_LABELS = {
  complete: '完成',
  pruned: '剪枝',
  fail: '失败',
  running: '运行中',
  waiting: '等待中',
};

const TRIAL_STATE_TONES = {
  complete: 'good',
  pruned: 'mid',
  fail: 'bad',
  running: 'warn',
  waiting: 'idle',
};

function samplerLabel(value) {
  return String(value || '').toLowerCase() === 'grid' ? '网格穷举' : 'TPE（Optuna）';
}

function trialStateBadge(state) {
  const key = String(state || '').toLowerCase();
  return badge(TRIAL_STATE_LABELS[key] || (state ? String(state) : MISSING), TRIAL_STATE_TONES[key] || 'idle');
}

function optimizeParamsText(params) {
  const source = obj(params);
  const k = firstNum(source, ['k', 'k_value']);
  const stop = firstNum(source, ['stop_loss', 'stop_loss_pct']);
  const parts = [];
  if (k != null) parts.push('k ' + formatK(k));
  if (stop != null) parts.push('止损 ' + formatK(stop) + '%');
  return parts.length ? parts.join(' · ') : MISSING;
}

function metricCell(item, metrics) {
  const value = firstNum(metrics, [item.key]);
  if (value == null) return MISSING;
  const display = item.kind === 'drawdown'
    ? pct(Math.abs(value), 2)
    : item.kind === 'pct' ? pct(value, 2) : num(value, 2);
  if (!item.tone) return esc(display);
  const tone = value > 0 ? 'is-up' : value < 0 ? 'is-down' : '';
  return '<span class="' + tone + '">' + esc(display) + '</span>';
}

function metricsCompareTable(inMetrics, oosMetrics) {
  const columns = [
    { key: 'label', label: '指标', render: (row) => row.labelHtml },
    { key: 'in_sample', label: '样本内', align: 'right', render: (row) => row.inHtml },
    { key: 'oos', label: '样本外', align: 'right', render: (row) => row.oosHtml },
  ];
  const rows = COMPARE_METRIC_ROWS.map((item) => ({
    labelHtml: biHtml(item.label, item.key),
    inHtml: metricCell(item, inMetrics),
    oosHtml: metricCell(item, oosMetrics),
  }));
  return dataTable(columns, rows);
}

function optimizeTrialsTable(trials, primaryMetric) {
  const rows = arr(trials).filter(isObj).slice(0, 5);
  if (!rows.length) {
    return stateEmpty('没有可展示的 trial', '后端未返回 top，或本次搜索没有成功完成的 trial。');
  }
  const columns = [
    {
      key: 'number',
      label: '编号',
      align: 'right',
      render: (row) => (isNum(row.number) ? '#' + int(row.number) : MISSING),
    },
    {
      key: 'params',
      label: '参数',
      render: (row) => esc(optimizeParamsText(row.params)),
    },
    {
      key: 'value',
      label: '分数（' + metricLabel(primaryMetric) + '）',
      align: 'right',
      render: (row) => (isNum(row.value) ? metricText(primaryMetric, row.value) : MISSING),
    },
    {
      key: 'state',
      label: '状态',
      align: 'center',
      render: (row) => trialStateBadge(row.state),
    },
  ];
  return dataTable(columns, rows);
}

function baselineCompareBody(baseline, primaryMetric) {
  if (!isObj(baseline)) {
    return inlineNotice(
      '本次未运行网格穷举对照（compare_grid 关闭，或离散组合数超过后端对照上限）。',
      'info',
    );
  }
  const best = obj(baseline.best);
  const canMatch = isObj(baseline.best);
  const rows = [
    ['对照策略', '网格穷举'],
    [
      '网格点数 / 实际评估',
      (isNum(baseline.grid_points) ? int(baseline.grid_points) : MISSING) + ' / ' +
      (isNum(baseline.evaluated) ? int(baseline.evaluated) : MISSING) + ' 组',
    ],
    ['穷举最优参数', canMatch ? optimizeParamsText(best.params) : MISSING],
    ['穷举最优主指标', canMatch && isNum(best.value) ? metricText(primaryMetric, best.value) : MISSING],
    ['是否命中同一最优', canMatch ? (baseline.matched_tpe_best ? '是' : '否') : MISSING],
  ];
  return '<dl class="kv-list">' + rows.map(([label, value]) => (
    '<div class="kv-row"><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>'
  )).join('') + '</dl>' +
    (canMatch
      ? '<p class="metric-caption">' + esc(
        baseline.matched_tpe_best
          ? '网格穷举与主搜索命中同一最优（按主指标比较），说明 TPE 在本次离散空间中找到了与全枚举一致的参数。'
          : '网格穷举与主搜索的最优分数不同：可能是 TPE 预算不足或采样未覆盖穷举最优点，建议结合参数高原判断稳健性。',
      ) + '</p>'
      : '<p class="metric-caption">网格穷举没有产生成功评估的参数组合。</p>');
}

function optimizeView(data) {
  const search = obj(data.search);
  const summary = obj(data.summary);
  const best = obj(data.best);
  const context = obj(data.context);
  const snapshot = obj(data.data_snapshot);
  const params = obj(best.params);
  const primary = String(firstNum(summary, ['primary_metric']) || 'realized_annual_pct');
  const strategy = String(search.strategy || '').toLowerCase();
  const fallback = search.fallback_reason ? String(search.fallback_reason) : '';
  const bestK = firstNum(params, ['k', 'k_value']);
  const bestStop = firstNum(params, ['stop_loss', 'stop_loss_pct']);

  const searchRows = [
    ['实际执行策略', strategy === 'grid' ? '网格穷举' : strategy === 'tpe' ? 'TPE（Optuna）' : (strategy || MISSING)],
    [
      '请求 / 实际评估',
      (isNum(search.requested) ? int(search.requested) : MISSING) + ' / ' +
      (isNum(search.evaluated) ? int(search.evaluated) : MISSING) + ' 次',
    ],
    ['离散网格点数', isNum(search.grid_points) ? int(search.grid_points) + ' 个组合' : MISSING],
    ['搜索耗时', formatDurationMs(firstNum(search, ['duration_ms']))],
    [
      '采样器 / 随机种子',
      samplerLabel(search.sampler) + ' · seed ' + (isNum(search.seed) ? int(search.seed) : MISSING),
    ],
  ];
  const summaryRows = [
    ['主指标', metricLabel(primary)],
    [
      '样本内 / 样本外',
      isNum(summary.in_sample_days) && isNum(summary.oos_days)
        ? int(summary.in_sample_days) + ' / ' + int(summary.oos_days) + ' 个交易日'
        : MISSING,
    ],
    [
      '样本内 / 样本外 bar',
      isNum(summary.bars_in_sample) && isNum(summary.bars_oos)
        ? int(summary.bars_in_sample) + ' / ' + int(summary.bars_oos) + ' 根 5m'
        : MISSING,
    ],
    ['样本外主指标为正', summary.best_is_oos_positive == null ? MISSING : (summary.best_is_oos_positive ? '是' : '否')],
    ['相对全网格加速', isNum(summary.speedup_vs_grid) ? num(summary.speedup_vs_grid, 1) + '×' : MISSING],
  ];
  const kvRows = (rows) => '<dl class="kv-list">' + rows.map(([label, value]) => (
    '<div class="kv-row"><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>'
  )).join('') + '</dl>';

  const oosMetrics = obj(best.oos_metrics);
  const oosVal = firstNum(oosMetrics, [primary]);
  const bestCards = [
    { label: '最优 k', sub: '<span class="bt-en-sub">best_k</span>', value: isNum(bestK) ? formatK(bestK) : MISSING },
    { label: '最优止损', sub: '<span class="bt-en-sub">stop_loss</span>', value: isNum(bestStop) ? formatK(bestStop) + '%' : MISSING },
    {
      label: '样本内主指标',
      value: isNum(best.value) ? metricText(primary, best.value) : MISSING,
      sub: esc(metricLabel(primary)) + '<span class="bt-en-sub">' + esc(primary) + '</span>',
      tone: isNum(best.value) ? (best.value > 0 ? 'up' : best.value < 0 ? 'down' : '') : '',
    },
    {
      label: '样本外主指标',
      value: isNum(oosVal) ? metricText(primary, oosVal) : MISSING,
      sub: esc(metricLabel(primary)) + '<span class="bt-en-sub">oos_' + esc(primary) + '</span>',
      tone: isNum(oosVal) ? (oosVal > 0 ? 'up' : oosVal < 0 ? 'down' : '') : '',
    },
    {
      label: '样本外为正',
      sub: '<span class="bt-en-sub">best_is_oos_positive</span>',
      value: summary.best_is_oos_positive == null ? MISSING : (summary.best_is_oos_positive ? '是' : '否'),
      tone: summary.best_is_oos_positive === true ? 'up' : (summary.best_is_oos_positive === false ? 'down' : ''),
    },
    { label: '最优参数格距', sub: '<span class="bt-en-sub">gap_pct</span>', value: isNum(best.gap_pct) ? pct(best.gap_pct, 2) : MISSING },
  ];

  const metaText = [
    context.code || snapshot.code,
    context.name && context.name !== context.code ? context.name : '',
    context.start && context.end ? context.start + ' ~ ' + context.end : '',
    isNum(context.trading_days) ? '交易日 ' + int(context.trading_days) : '',
    isNum(context.bars_5m) ? '5 分钟 ' + int(context.bars_5m) + ' 根' : '',
  ].filter(Boolean).join(' · ');

  return '<div class="bt-section">' +
    '<h3>样本内最优参数与样本外验证</h3>' +
    kpiGrid(bestCards) +
    (fallback ? inlineNotice('<b>回退说明：</b>' + esc(fallback), 'warn') : '') +
    '<p class="metric-caption">主指标「' + esc(metricLabel(primary)) + '」仅用于样本内选参；最优参数随后直接做样本外验证，不做二次调参。</p>' +
    '</div>' +
    '<div class="bt-section">' +
    '<h3>样本内 vs 样本外</h3>' +
    metricsCompareTable(obj(best.in_sample_metrics), obj(best.oos_metrics)) +
    '<p class="metric-caption">样本外区间不参与选参，用于检验参数外推能力；样本外为正不代表未来收益。</p>' +
    '</div>' +
    '<details class="bt-details bt-section">' +
    '<summary class="bt-advanced-summary">展开搜索详情（搜索统计 · 网格穷举对照 · 前 5 个 trial · 数据快照）</summary>' +
    '<div class="bt-section">' +
    '<h3>搜索统计</h3>' +
    '<div class="bt-context-grid">' +
    '<div><h4>本次搜索</h4>' + kvRows(searchRows) + '</div>' +
    '<div><h4>样本切分与主指标</h4>' + kvRows(summaryRows) + '</div>' +
    '</div>' +
    '</div>' +
    '<div class="bt-section">' +
    '<h3>与网格穷举对照</h3>' +
    baselineCompareBody(data.baseline_grid, primary) +
    (strategy === 'grid' ? inlineNotice('本次主搜索已回退为网格穷举，对照结果与主搜索同源。', 'info') : '') +
    '</div>' +
    '<div class="bt-section">' +
    '<h3>前 5 个 trial</h3>' +
    optimizeTrialsTable(data.top, primary) +
    '</div>' +
    '<div class="bt-section">' +
    '<h3>数据来源与限制</h3>' +
    '<p class="metric-caption">' + esc(metaText) + '</p>' +
    kvList(snapshot) +
    '<p class="metric-caption">' + esc(DATA_NOTE) + '</p>' +
    '</div>' +
    '</details>';
}

export function mount(root, ctx) {
  const params = (ctx && ctx.params) || {};
  const embedded = Boolean(ctx && ctx.embedded);
  const getSharedParams = (ctx && typeof ctx.getSharedParams === 'function') ? ctx.getSharedParams : null;
  const requestedCode = String(params.code || '').trim();
  const urlCode = /^[A-Za-z0-9._-]{2,12}$/.test(requestedCode) ? requestedCode : '';
  const state = {
    options: null,
    optionsError: null,
    optionsLoading: true,
    run: { data: null, error: null, loading: false, seq: 0, payload: null, notice: null },
    plateau: { data: null, error: null, loading: false, seq: 0, payload: null },
    report: {
      data: null,
      error: null,
      loading: false,
      seq: 0,
      payload: null,
      engine: DEFAULTS.report_engine,
      requested: DEFAULTS.report_engine,
      maxTrades: DEFAULTS.report_max_trades,
    },
    optimize: { data: null, error: null, loading: false, seq: 0, payload: null },
  };

  root.innerHTML =
    '<div class="bt-root' + (embedded ? ' bt-embedded' : '') + '">' +
    '<div class="page-head">' +
    '  <div><h1 class="page-title">5分钟回测</h1>' +
    '  <p class="page-sub">用 5 分钟 K 线做事件驱动网格回测（T+1 · 现金约束 · 最低佣金 · 印花税 · 破网止损 · 涨跌停过滤），支持 k × 止损参数高原、样本内 TPE 参数搜索与样本外验证，并可一键生成绩效 HTML 报告。独立于「网格分析」，只读本地 5 分钟缓存（缺失时按需补数）。</p></div>' +
    '</div>' +
    '<div id="bt-options-note"></div>' +
    '<section class="card form-card" id="bt-shell">' +
    '  <header class="card-head bt-shell-head"><div class="card-head-main">' +
    '    <div class="bt-mode-bar" id="bt-mode-tabs" role="tablist" aria-label="回测方式切换">' +
    '      <button type="button" class="bt-mode-tab" data-bt-tab="single" role="tab">① 单次回测</button>' +
    '      <button type="button" class="bt-mode-tab" data-bt-tab="plateau" role="tab">② 参数高原</button>' +
    '      <button type="button" class="bt-mode-tab" data-bt-tab="optimize" role="tab">③ 参数搜索</button>' +
    '    </div>' +
    '    <p class="card-sub" id="bt-mode-sub"></p>' +
    '  </div></header>' +
    '  <div class="bt-shell-panels">' +
    '<div class="bt-mode-pane" id="bt-single">' +
    '  <div class="card-body">' +
    '    <form id="bt-run-form" class="bt-form-wrap" autocomplete="off" novalidate>' +
    '      <div class="form-grid">' +
    '        <div class="field field-code bt-shared-field"><label class="field-label" for="bt-code">代码</label>' +
    '          <input id="bt-code" class="input" type="text" maxlength="12" list="bt-code-list" placeholder="如 002541" value="600000" required>' +
    '          <datalist id="bt-code-list"></datalist></div>' +
    '        <div class="field bt-shared-field"><label class="field-label" for="bt-capital">总资金（元）</label>' +
    '          <input id="bt-capital" class="input" type="number" min="1000" step="1000"></div>' +
    '        <div class="field bt-shared-field"><label class="field-label" for="bt-fee">单边佣金（%）</label>' +
    '          <input id="bt-fee" class="input" type="number" min="0" max="0.3" step="0.005"></div>' +
    '        <div class="field bt-shared-field"><label class="field-label" for="bt-min-fee">最低佣金（元）</label>' +
    '          <input id="bt-min-fee" class="input" type="number" min="0" step="1"></div>' +
    '        <div class="field"><label class="field-label" for="bt-k">参数 k（× ATR%）</label>' +
    '          <input id="bt-k" class="input" type="number" min="0.05" max="5" step="0.05"></div>' +
    '        <div class="field"><label class="field-label" for="bt-stop">破网止损（% ，0=关闭）</label>' +
    '          <input id="bt-stop" class="input" type="number" min="0" max="50" step="1"></div>' +
    '        <div class="field field-actions"><button type="submit" class="btn btn-primary" id="bt-run-submit">运行单次回测</button></div>' +
    '      </div>' +
    '      <details class="bt-advanced">' +
    '        <summary class="bt-advanced-summary">高级参数（最大持仓 / 滑点 / 涨跌停 / 回测起止日期）</summary>' +
    '        <div class="form-grid bt-advanced-grid">' +
    '          <div class="field"><label class="field-label" for="bt-max-pos">最大持仓格（0=不限）</label>' +
    '            <input id="bt-max-pos" class="input" type="number" min="0" max="50" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-slippage">单边滑点（%）</label>' +
    '            <input id="bt-slippage" class="input" type="number" min="0" max="5" step="0.01"></div>' +
    '          <div class="field"><label class="field-label" for="bt-price-limit">涨跌停阈值（%，0=关闭）</label>' +
    '            <input id="bt-price-limit" class="input" type="number" min="0" max="50" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-start">开始日期（留空=全部）</label>' +
    '            <input id="bt-start" class="input" type="date"></div>' +
    '          <div class="field"><label class="field-label" for="bt-end">结束日期（留空=全部）</label>' +
    '            <input id="bt-end" class="input" type="date"></div>' +
    '        </div>' +
    '      </details>' +
    '    </form>' +
    '  </div>' +
    '  <div class="card-body bt-result" id="bt-run-result"></div>' +
    '</div>' +
    '<div class="bt-mode-pane" id="bt-plateau">' +
    '  <div class="card-body">' +
    '    <form id="bt-plateau-form" class="bt-form-wrap" autocomplete="off" novalidate>' +
    '      <div class="form-grid">' +
    '        <div class="field"><label class="field-label" for="bt-k-start">k 起点</label>' +
    '          <input id="bt-k-start" class="input" type="number" min="0.05" max="5" step="0.05"></div>' +
    '        <div class="field"><label class="field-label" for="bt-k-end">k 终点</label>' +
    '          <input id="bt-k-end" class="input" type="number" min="0.1" max="5" step="0.05"></div>' +
    '        <div class="field"><label class="field-label" for="bt-k-step">k 步长</label>' +
    '          <input id="bt-k-step" class="input" type="number" min="0.01" max="0.5" step="0.01"></div>' +
    '        <div class="field"><label class="field-label" for="bt-primary">主指标</label>' +
    '          <select id="bt-primary" class="select">' +
    '            <option value="realized_annual_pct">已实现年化</option>' +
    '            <option value="total_annual_pct">总年化</option>' +
    '            <option value="total_return_pct">总收益</option>' +
    '            <option value="calmar">Calmar</option>' +
    '            <option value="sharpe">Sharpe</option>' +
    '            <option value="sortino">Sortino</option>' +
    '            <option value="max_drawdown_pct">最大回撤（越小越好）</option>' +
    '            <option value="win_rate_pct">胜率</option>' +
    '            <option value="profit_factor">盈亏比</option>' +
    '          </select></div>' +
    '        <div class="field field-actions"><button type="submit" class="btn btn-primary" id="bt-plateau-submit">运行参数高原</button></div>' +
    '      </div>' +
    '      <details class="bt-advanced">' +
    '        <summary class="bt-advanced-summary">高级参数（止损列表 / 扫描方式 / 滚动窗口 / 涨跌停）</summary>' +
    '        <div class="form-grid bt-advanced-grid">' +
    '          <div class="field"><label class="field-label" for="bt-stops">止损列表（%，逗号分隔）</label>' +
    '            <input id="bt-stops" class="input" type="text" placeholder="3,5,8,10"></div>' +
    '          <div class="field"><label class="field-label" for="bt-plateau-sampler">扫描方式</label>' +
    '            <select id="bt-plateau-sampler" class="select">' +
    '              <option value="grid">穷举（热力图完整）</option>' +
    '              <option value="tpe">贝叶斯采样（更快）</option>' +
    '            </select></div>' +
    '          <div class="field"><label class="field-label" for="bt-plateau-trials">TPE 搜索预算 n_trials</label>' +
    '            <input id="bt-plateau-trials" class="input" type="number" min="1" max="500" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-plateau-seed">随机种子 seed</label>' +
    '            <input id="bt-plateau-seed" class="input" type="number" min="0" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-plateau-startup">启动随机试验 startup_trials</label>' +
    '            <input id="bt-plateau-startup" class="input" type="number" min="1" max="200" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-window">窗口天数</label>' +
    '            <input id="bt-window" class="input" type="number" min="20" max="1000" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-in-ratio">样本内比例（0–1）</label>' +
    '            <input id="bt-in-ratio" class="input" type="number" min="0.3" max="0.95" step="0.05"></div>' +
    '          <div class="field"><label class="field-label" for="bt-blind">最终盲测天数</label>' +
    '            <input id="bt-blind" class="input" type="number" min="0" max="1000" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-min-oos">最小样本外天数</label>' +
    '            <input id="bt-min-oos" class="input" type="number" min="0" max="2000" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-plateau-price-limit">涨跌停阈值（%，0=关闭）</label>' +
    '            <input id="bt-plateau-price-limit" class="input" type="number" min="0" max="50" step="1"></div>' +
    '        </div>' +
    '      </details>' +
    '    </form>' +
    '  </div>' +
    '  <div class="card-body bt-result" id="bt-plateau-result"></div>' +
    '</div>' +
    '<div class="bt-mode-pane" id="bt-optimize">' +
    '  <div class="card-body">' +
    '    <form id="bt-optimize-form" class="bt-form-wrap" autocomplete="off" novalidate>' +
    '      <div class="form-grid">' +
    '        <div class="field"><label class="field-label" for="bt-opt-k-start">k 起点</label>' +
    '          <input id="bt-opt-k-start" class="input" type="number" min="0.05" max="5" step="0.05"></div>' +
    '        <div class="field"><label class="field-label" for="bt-opt-k-end">k 终点</label>' +
    '          <input id="bt-opt-k-end" class="input" type="number" min="0.1" max="5" step="0.05"></div>' +
    '        <div class="field"><label class="field-label" for="bt-opt-k-step">k 步长</label>' +
    '          <input id="bt-opt-k-step" class="input" type="number" min="0.01" max="0.5" step="0.01"></div>' +
    '        <div class="field"><label class="field-label" for="bt-opt-primary">主指标</label>' +
    '          <select id="bt-opt-primary" class="select">' +
    '            <option value="realized_annual_pct">已实现年化</option>' +
    '            <option value="total_annual_pct">总年化</option>' +
    '            <option value="total_return_pct">总收益</option>' +
    '            <option value="calmar">Calmar</option>' +
    '            <option value="sharpe">Sharpe</option>' +
    '            <option value="sortino">Sortino</option>' +
    '            <option value="max_drawdown_pct">最大回撤（越小越好）</option>' +
    '            <option value="win_rate_pct">胜率</option>' +
    '            <option value="profit_factor">盈亏比</option>' +
    '          </select></div>' +
    '        <div class="field field-actions"><button type="submit" class="btn btn-primary" id="bt-optimize-submit">运行参数搜索</button></div>' +
    '      </div>' +
    '      <details class="bt-advanced">' +
    '        <summary class="bt-advanced-summary">高级参数（止损列表 / 采样器 / 搜索预算 / 样本切分）</summary>' +
    '        <div class="form-grid bt-advanced-grid">' +
    '          <div class="field"><label class="field-label" for="bt-opt-stops">止损列表（%，逗号分隔）</label>' +
    '            <input id="bt-opt-stops" class="input" type="text" placeholder="0,3,5,8"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-in-ratio">样本内比例（0–1）</label>' +
    '            <input id="bt-opt-in-ratio" class="input" type="number" min="0.3" max="0.95" step="0.05"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-min-oos">最小样本外天数</label>' +
    '            <input id="bt-opt-min-oos" class="input" type="number" min="0" max="2000" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-trials">搜索预算 n_trials</label>' +
    '            <input id="bt-opt-trials" class="input" type="number" min="1" max="500" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-seed">随机种子 seed</label>' +
    '            <input id="bt-opt-seed" class="input" type="number" min="0" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-startup">启动随机试验 startup_trials</label>' +
    '            <input id="bt-opt-startup" class="input" type="number" min="1" max="200" step="1"></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-sampler">采样器</label>' +
    '            <select id="bt-opt-sampler" class="select">' +
    '              <option value="tpe">TPE（贝叶斯）</option>' +
    '              <option value="grid">网格穷举（确定性）</option>' +
    '            </select></div>' +
    '          <div class="field"><label class="field-label" for="bt-opt-price-limit">涨跌停阈值（%，0=关闭）</label>' +
    '            <input id="bt-opt-price-limit" class="input" type="number" min="0" max="50" step="1"></div>' +
    '          <label class="bt-check-field" for="bt-opt-compare">' +
    '            <input id="bt-opt-compare" type="checkbox" checked><span>同时跑网格穷举对照</span></label>' +
    '        </div>' +
    '      </details>' +
    '    </form>' +
    '    <p class="form-hint">TPE 会在样本内反复跑回测，预算越大越慢（后端超时上限约 15 分钟）；未安装 optuna 时自动退化为网格穷举，fallback_reason 会说明原因。历史表现不代表未来收益。</p>' +
    '  </div>' +
    '  <div class="card-body bt-result" id="bt-optimize-result"></div>' +
    '</div>' +
    '  </div>' +
    '</section>' +
    '<p class="page-note">' + esc(DATA_NOTE) + '<br>' + esc(FEATURE_NOTE) + '</p>' +
    '</div>';

  const runForm = root.querySelector('#bt-run-form');
  const plateauForm = root.querySelector('#bt-plateau-form');
  const optimizeForm = root.querySelector('#bt-optimize-form');
  const runResultEl = root.querySelector('#bt-run-result');
  const plateauResultEl = root.querySelector('#bt-plateau-result');
  const optimizeResultEl = root.querySelector('#bt-optimize-result');
  const optionsNoteEl = root.querySelector('#bt-options-note');
  const codeListEl = root.querySelector('#bt-code-list');
  const runSubmit = root.querySelector('#bt-run-submit');
  const plateauSubmit = root.querySelector('#bt-plateau-submit');
  const optimizeSubmit = root.querySelector('#bt-optimize-submit');
  const modeTabsEl = root.querySelector('#bt-mode-tabs');
  const singleSec = root.querySelector('#bt-single');
  const plateauSec = root.querySelector('#bt-plateau');
  const optimizeSec = root.querySelector('#bt-optimize');

  const store = memoryFor('backtest');
  let activeTab = store.text('active-tab', 'single');
  if (!['single', 'plateau', 'optimize'].includes(activeTab)) activeTab = 'single';

  const MODE_SUBS = {
    single: '使用上方账户费用、标的代码与区间上下限，跑一次 5 分钟撮合回测（单网格 · 每次 1 手 · 自动底仓）。',
    plateau: '滚动窗口：样本内选参、样本外验证，最后锁定稳健 k 与止损做最终盲测。',
    optimize: '样本内用 TPE 寻找最优 k × 止损，再到样本外独立验证外推表现。',
  };
  const modeSubEl = root.querySelector('#bt-mode-sub');

  function applyBtTab(next) {
    activeTab = ['single', 'plateau', 'optimize'].includes(next) ? next : 'single';
    store.save('active-tab', activeTab);
    if (singleSec) singleSec.classList.toggle('is-hidden', activeTab !== 'single');
    if (plateauSec) plateauSec.classList.toggle('is-hidden', activeTab !== 'plateau');
    if (optimizeSec) optimizeSec.classList.toggle('is-hidden', activeTab !== 'optimize');
    if (modeSubEl) modeSubEl.textContent = MODE_SUBS[activeTab] || '';
    if (modeTabsEl) {
      modeTabsEl.querySelectorAll('[data-bt-tab]').forEach((btn) => {
        const isOn = btn.getAttribute('data-bt-tab') === activeTab;
        btn.classList.toggle('is-active', isOn);
        btn.setAttribute('aria-selected', isOn ? 'true' : 'false');
      });
    }
  }

  if (modeTabsEl) {
    modeTabsEl.addEventListener('click', (event) => {
      const btn = event.target instanceof Element ? event.target.closest('[data-bt-tab]') : null;
      if (!btn) return;
      applyBtTab(btn.getAttribute('data-bt-tab'));
    });
  }
  applyBtTab(activeTab);
  // 的 URL 代码优先于 localStorage 旧值。
  const routeMemory = installMemory(root, { route: 'backtest', pinned: urlCode ? ['bt-code'] : [] });
  const urlCodeInput = root.querySelector('#bt-code');
  if (urlCodeInput && urlCode) {
    urlCodeInput.value = urlCode;
    saveValue('bt-code', urlCode, 'backtest');
  }

  function setValue(id, value) {
    const node = root.querySelector('#' + id);
    if (node && value != null && value !== '') node.value = String(value);
  }

  function fillDefaults(defaults) {
    const source = isObj(defaults) ? defaults : {};
    const plateauSource = isObj(source.plateau) ? source.plateau : source;
    setValue('bt-capital', firstNum(source, ['capital', 'initial_capital']) ?? DEFAULTS.capital);
    setValue('bt-fee', firstNum(source, ['fee', 'fee_pct']) ?? DEFAULTS.fee);
    setValue('bt-min-fee', firstNum(source, ['min_fee']) ?? DEFAULTS.min_fee);
    setValue('bt-k', firstNum(source, ['k', 'k_default']) ?? DEFAULTS.k);
    setValue('bt-stop', firstNum(source, ['stop_loss_pct', 'stop_loss']) ?? DEFAULTS.stop_loss_pct);
    setValue('bt-max-pos', firstNum(source, ['max_positions']) ?? DEFAULTS.max_positions);
    setValue('bt-slippage', firstNum(source, ['slippage_pct', 'slippage']) ?? DEFAULTS.slippage_pct);
    setValue('bt-price-limit', firstNum(source, ['price_limit_pct']) ?? DEFAULTS.price_limit_pct);
    setValue('bt-k-start', firstNum(plateauSource, ['k_start']) ?? DEFAULTS.k_start);
    setValue('bt-k-end', firstNum(plateauSource, ['k_end']) ?? DEFAULTS.k_end);
    setValue('bt-k-step', firstNum(plateauSource, ['k_step']) ?? DEFAULTS.k_step);
    setValue('bt-window', firstNum(plateauSource, ['window_days']) ?? DEFAULTS.window_days);
    setValue('bt-in-ratio', firstNum(plateauSource, ['in_sample_ratio']) ?? DEFAULTS.in_sample_ratio);
    setValue('bt-blind', firstNum(plateauSource, ['final_blind_days']) ?? DEFAULTS.final_blind_days);
    setValue('bt-min-oos', firstNum(plateauSource, ['min_oos_days']) ?? DEFAULTS.min_oos_days);
    setValue('bt-plateau-price-limit', firstNum(plateauSource, ['price_limit_pct']) ?? DEFAULTS.price_limit_pct);
    const stops = firstValue(plateauSource, ['stop_losses']);
    if (Array.isArray(stops) && stops.length) setValue('bt-stops', stops.join(','));
    else if (typeof stops === 'string' && stops) setValue('bt-stops', stops);
    else setValue('bt-stops', DEFAULTS.stop_losses);
    // 参数高原扫描方式：默认 tpe（贝叶斯采样；grid 为穷举，热力图完整）；其余 TPE 预算等取自 options.defaults.plateau。
    setValue('bt-plateau-sampler', firstValue(plateauSource, ['sampler']) || DEFAULTS.plateau_sampler);
    setValue('bt-plateau-trials', firstNum(plateauSource, ['n_trials']) ?? DEFAULTS.plateau_n_trials);
    setValue('bt-plateau-seed', firstNum(plateauSource, ['seed']) ?? DEFAULTS.plateau_seed);
    setValue('bt-plateau-startup', firstNum(plateauSource, ['startup_trials']) ?? DEFAULTS.plateau_startup_trials);
    const plateauSampler = root.querySelector('#bt-plateau-sampler');
    if (plateauSampler && !['grid', 'tpe'].includes(plateauSampler.value)) {
      plateauSampler.value = DEFAULTS.plateau_sampler;
    }
    setValue('bt-primary', firstValue(plateauSource, ['primary_metric']) || DEFAULTS.primary_metric);
    const primary = root.querySelector('#bt-primary');
    if (primary && ![...primary.options].some((option) => option.value === primary.value)) {
      primary.value = 'realized_annual_pct';
    }
    // 参数搜索默认值：k 网格与止损列表沿用参数高原，其余取页面默认。
    setValue('bt-opt-k-start', firstNum(plateauSource, ['k_start']) ?? DEFAULTS.k_start);
    setValue('bt-opt-k-end', firstNum(plateauSource, ['k_end']) ?? DEFAULTS.k_end);
    setValue('bt-opt-k-step', firstNum(plateauSource, ['k_step']) ?? DEFAULTS.k_step);
    setValue('bt-opt-in-ratio', firstNum(plateauSource, ['in_sample_ratio']) ?? DEFAULTS.in_sample_ratio);
    setValue('bt-opt-min-oos', DEFAULTS.optimize_min_oos_days);
    setValue('bt-opt-price-limit', firstNum(source, ['price_limit_pct']) ?? DEFAULTS.price_limit_pct);
    setValue('bt-opt-trials', DEFAULTS.n_trials);
    setValue('bt-opt-seed', DEFAULTS.seed);
    setValue('bt-opt-startup', DEFAULTS.startup_trials);
    setValue('bt-opt-sampler', DEFAULTS.sampler);
    if (Array.isArray(stops) && stops.length) setValue('bt-opt-stops', stops.join(','));
    else if (typeof stops === 'string' && stops) setValue('bt-opt-stops', stops);
    else setValue('bt-opt-stops', DEFAULTS.stop_losses);
    setValue('bt-opt-primary', firstValue(plateauSource, ['primary_metric']) || DEFAULTS.primary_metric);
    const optPrimary = root.querySelector('#bt-opt-primary');
    if (optPrimary && ![...optPrimary.options].some((option) => option.value === optPrimary.value)) {
      optPrimary.value = 'realized_annual_pct';
    }
    const optCompare = root.querySelector('#bt-opt-compare');
    if (optCompare) optCompare.checked = DEFAULTS.compare_grid;
  }

  function renderOptionsNote() {
    if (!optionsNoteEl || embedded) return;
    if (state.optionsError && !state.options) {
      optionsNoteEl.innerHTML = inlineNotice(
        '无法读取 5 分钟回测数据清单：' + esc(state.optionsError.message || String(state.optionsError)) +
        '。页面表单仍可使用，但请确认后端 <span class="mono">api/v1/backtest5m/options</span> 已挂载。' +
        '<button type="button" class="btn btn-sm btn-inline" data-retry="bt-options">重试</button>',
        'warn',
      );
      return;
    }
    if (!state.options) {
      optionsNoteEl.innerHTML = '';
      return;
    }
    const codes = arr(state.options.codes);
    optionsNoteEl.innerHTML = codes.length
      ? '<div class="data-note"><b>可用代码</b> ' + codes.map((item) => {
        const code = esc(plainCode(item.code));
        const name = item.name && String(item.name) !== String(item.code) ? ' ' + esc(String(item.name)) : '';
        const bars = isNum(item.bars_5m) ? '（5m ' + int(item.bars_5m) + ' 根）' : '';
        const longTag = LONG_CODES.has(plainCode(item.code)) ? '' : ' <span class="stale-tag" title="5 分钟历史较短">短历史</span>';
        return '<span class="data-note-item"><span class="mono">' + code + '</span>' + name + bars + longTag + '</span>';
      }).join('') + '</div>' + inlineNotice(DATA_NOTE, 'info')
      : inlineNotice(DATA_NOTE, 'info');
    if (state.options && state.options.message) {
      optionsNoteEl.innerHTML += inlineNotice(esc(String(state.options.message)), 'warn');
    }
  }

  function renderCodeList() {
    if (!codeListEl || !state.options) return;
    codeListEl.innerHTML = arr(state.options.codes).map((item) => (
      '<option value="' + esc(String(item.code || '')) + '">' + esc(plainCode(item.code) + (item.name ? ' ' + String(item.name) : '')) + '</option>'
    )).join('');
  }

  function mergeShared(base) {
    if (!getSharedParams) return base;
    const shared = getSharedParams() || {};
    return {
      ...base,
      code: shared.code || base.code,
      fee: isNum(shared.fee) ? shared.fee : base.fee,
      min_fee: isNum(shared.min_fee) ? shared.min_fee : base.min_fee,
      stamp_tax_pct: isNum(shared.stamp_tax_pct) ? shared.stamp_tax_pct : null,
      transfer_fee_pct: isNum(shared.transfer_fee_pct) ? shared.transfer_fee_pct : null,
      lower: isNum(shared.lower) ? shared.lower : null,
      upper: isNum(shared.upper) ? shared.upper : null,
      band_mode: shared.band_mode || 'pct_250',
      stop_loss_pct: isNum(shared.stop_loss_pct) ? shared.stop_loss_pct : base.stop_loss_pct,
      capital: 0,
      single_lot: true,
      auto_base_position: true,
    };
  }

  function readRunPayload() {
    const value = (id) => {
      const node = root.querySelector('#' + id);
      return node ? String(node.value || '').trim() : '';
    };
    const asNum = (id) => Number(value(id));
    return mergeShared({
      code: value('bt-code'),
      capital: asNum('bt-capital'),
      fee: asNum('bt-fee'),
      min_fee: asNum('bt-min-fee'),
      k: asNum('bt-k'),
      stop_loss_pct: asNum('bt-stop'),
      max_positions: asNum('bt-max-pos'),
      slippage_pct: asNum('bt-slippage'),
      price_limit_pct: asNum('bt-price-limit'),
      start: value('bt-start') || null,
      end: value('bt-end') || null,
    });
  }

  function readPlateauPayload() {
    const value = (id) => {
      const node = root.querySelector('#' + id);
      return node ? String(node.value || '').trim() : '';
    };
    const asNum = (id) => Number(value(id));
    const stops = value('bt-stops')
      .split(/[\s,，、;；]+/)
      .map(Number)
      .filter((item) => Number.isFinite(item) && item >= 0);
    return mergeShared({
      code: value('bt-code'),
      capital: asNum('bt-capital'),
      fee: asNum('bt-fee'),
      min_fee: asNum('bt-min-fee'),
      k_start: asNum('bt-k-start'),
      k_end: asNum('bt-k-end'),
      k_step: asNum('bt-k-step'),
      stop_losses: stops,
      sampler: value('bt-plateau-sampler') || DEFAULTS.plateau_sampler,
      n_trials: asNum('bt-plateau-trials'),
      seed: asNum('bt-plateau-seed'),
      startup_trials: asNum('bt-plateau-startup'),
      window_days: asNum('bt-window'),
      in_sample_ratio: asNum('bt-in-ratio'),
      final_blind_days: asNum('bt-blind'),
      min_oos_days: asNum('bt-min-oos'),
      price_limit_pct: asNum('bt-plateau-price-limit'),
      primary_metric: value('bt-primary') || DEFAULTS.primary_metric,
    });
  }

  function readOptimizePayload() {
    const value = (id) => {
      const node = root.querySelector('#' + id);
      return node ? String(node.value || '').trim() : '';
    };
    const asNum = (id) => Number(value(id));
    const stops = value('bt-opt-stops')
      .split(/[\s,，、;；]+/)
      .map(Number)
      .filter((item) => Number.isFinite(item) && item >= 0);
    const compare = root.querySelector('#bt-opt-compare');
    return mergeShared({
      code: value('bt-code'),
      capital: asNum('bt-capital'),
      fee: asNum('bt-fee'),
      min_fee: asNum('bt-min-fee'),
      k_start: asNum('bt-opt-k-start'),
      k_end: asNum('bt-opt-k-end'),
      k_step: asNum('bt-opt-k-step'),
      stop_losses: stops,
      in_sample_ratio: asNum('bt-opt-in-ratio'),
      min_oos_days: asNum('bt-opt-min-oos'),
      primary_metric: value('bt-opt-primary') || DEFAULTS.primary_metric,
      n_trials: asNum('bt-opt-trials'),
      seed: asNum('bt-opt-seed'),
      sampler: value('bt-opt-sampler') || DEFAULTS.sampler,
      startup_trials: asNum('bt-opt-startup'),
      compare_grid: !!(compare && compare.checked),
      price_limit_pct: asNum('bt-opt-price-limit'),
      start: value('bt-start') || null,
      end: value('bt-end') || null,
    });
  }

  function validateRun(payload) {
    if (!payload.code || payload.code.length < 2 || payload.code.length > 12) return '请输入 2–12 位代码';
    if (!payload.single_lot && (!isNum(payload.capital) || payload.capital < 1000)) return '总资金需 ≥ 1,000 元';
    if (!isNum(payload.fee) || payload.fee < 0 || payload.fee > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(payload.min_fee) || payload.min_fee < 0) return '最低佣金不能为负';
    if (!isNum(payload.k) || payload.k <= 0) return 'k 必须为正数';
    if (!isNum(payload.stop_loss_pct) || payload.stop_loss_pct < 0) return '止损不能为负';
    if (!isNum(payload.max_positions) || payload.max_positions < 0) return '最大持仓格需 ≥ 0（0 = 不限）';
    if (!isNum(payload.slippage_pct) || payload.slippage_pct < 0) return '滑点不能为负';
    if (!isNum(payload.price_limit_pct) || payload.price_limit_pct < 0 || payload.price_limit_pct > 50) return '涨跌停阈值需在 0–50% 之间（0 = 关闭）';
    return '';
  }

  function validatePlateau(payload) {
    if (!payload.code || payload.code.length < 2 || payload.code.length > 12) return '请输入 2–12 位代码';
    if (!payload.single_lot && (!isNum(payload.capital) || payload.capital < 1000)) return '总资金需 ≥ 1,000 元';
    if (!isNum(payload.fee) || payload.fee < 0 || payload.fee > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(payload.min_fee) || payload.min_fee < 0) return '最低佣金不能为负';
    if (!isNum(payload.k_start) || !isNum(payload.k_end) || !isNum(payload.k_step) || payload.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
    if (payload.k_end <= payload.k_start) return 'k 终点必须大于 k 起点';
    if (!payload.stop_losses.length) return '请至少填写一个止损值';
    if (!isNum(payload.window_days) || payload.window_days < 20) return '窗口天数需 ≥ 20';
    if (!isNum(payload.in_sample_ratio) || payload.in_sample_ratio <= 0 || payload.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
    if (!['grid', 'tpe'].includes(payload.sampler)) return '扫描方式只能是穷举（grid）或贝叶斯采样（tpe）';
    if (!isNum(payload.n_trials) || payload.n_trials < 1 || payload.n_trials > 500 || !Number.isInteger(payload.n_trials)) return 'TPE 搜索预算 n_trials 需为 1–500 的整数';
    if (!isNum(payload.seed) || payload.seed < 0 || payload.seed > 2147483647 || !Number.isInteger(payload.seed)) return '随机种子需为 0–2147483647 的整数';
    if (!isNum(payload.startup_trials) || payload.startup_trials < 1 || payload.startup_trials > 200 || !Number.isInteger(payload.startup_trials)) return '启动随机试验数需为 1–200 的整数';
    if (!isNum(payload.price_limit_pct) || payload.price_limit_pct < 0 || payload.price_limit_pct > 50) return '涨跌停阈值需在 0–50% 之间（0 = 关闭）';
    return '';
  }

  function validateOptimize(payload) {
    if (!payload.code || payload.code.length < 2 || payload.code.length > 12) return '请输入 2–12 位代码';
    if (!payload.single_lot && (!isNum(payload.capital) || payload.capital < 1000)) return '总资金需 ≥ 1,000 元';
    if (!isNum(payload.fee) || payload.fee < 0 || payload.fee > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(payload.min_fee) || payload.min_fee < 0) return '最低佣金不能为负';
    if (!isNum(payload.k_start) || !isNum(payload.k_end) || !isNum(payload.k_step) || payload.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
    if (payload.k_end <= payload.k_start) return 'k 终点必须大于 k 起点';
    if (!payload.stop_losses.length) return '请至少填写一个止损值';
    if (!isNum(payload.in_sample_ratio) || payload.in_sample_ratio <= 0 || payload.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
    if (!isNum(payload.min_oos_days) || payload.min_oos_days < 0 || !Number.isInteger(payload.min_oos_days)) return '最小样本外天数需为 ≥ 0 的整数';
    if (!isNum(payload.n_trials) || payload.n_trials < 1 || payload.n_trials > 500 || !Number.isInteger(payload.n_trials)) return '搜索预算 n_trials 需在 1–500 之间';
    if (!isNum(payload.seed) || payload.seed < 0 || !Number.isInteger(payload.seed)) return '随机种子需为 ≥ 0 的整数';
    if (!isNum(payload.startup_trials) || payload.startup_trials < 1 || payload.startup_trials > 200 || !Number.isInteger(payload.startup_trials)) return '启动随机试验数需在 1–200 之间';
    if (payload.startup_trials > payload.n_trials) return '启动随机试验数不能大于搜索预算 n_trials';
    if (!['tpe', 'grid'].includes(payload.sampler)) return '采样器只能是 TPE 或网格穷举';
    if (!isNum(payload.price_limit_pct) || payload.price_limit_pct < 0 || payload.price_limit_pct > 50) return '涨跌停阈值需在 0–50% 之间（0 = 关闭）';
    return '';
  }

  function renderRunResult() {
    if (!runResultEl) return;
    if (state.run.error) {
      const status = state.run.error.status;
      const hint = status === 404
        ? '接口返回 404，请确认后端 api/v1/backtest5m/run 已挂载；若为 5 分钟历史不足，请稍后重试或先补充该标的缓存。'
        : '';
      runResultEl.innerHTML = stateError(state.run.error, 'bt-run', '单次回测失败', hint);
      return;
    }
    if (state.run.loading) {
      runResultEl.innerHTML = '<div class="bt-section">' +
        stateLoading(state.run.notice || '正在读取本地 5 分钟 K 线并逐笔撮合…', 'cards') + '</div>';
      return;
    }
    const data = state.run.data;
    if (!data) {
      runResultEl.innerHTML = '';
      return;
    }
    const summary = obj(data.summary);
    const context = obj(data.context);
    const config = obj(data.config);
    const equity = arr(data.equity);
    const chart = backtestEquityChart({
      equity,
      capital: isNum(state.run.payload && state.run.payload.capital) ? state.run.payload.capital : null,
      digits: 2,
    });
    runResultEl.innerHTML =
      '<div class="bt-section">' +
      '<div class="bt-section-head"><h3>结果概览</h3>' +
      '<p class="metric-caption">' + esc(
        [context.code, context.name, config.k != null ? 'k ' + config.k : '', context.start || context.start_date,
          context.end || context.end_date].filter(Boolean).join(' · '),
      ) + '</p></div>' +
      summaryKpis(summary) +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>权益曲线</h3>' + chart.html +
      (equity.length ? '<p class="metric-caption">共 ' + int(equity.length) + ' 个 5 分钟权益点；图表按交易日取最后一点展示。深色实线为权益，虚线为收盘价（右轴）。</p>' : '') +
      '</div>' +
      '<details class="bt-details bt-section">' +
      '<summary class="bt-advanced-summary">展开明细（交易明细 ' + int(arr(data.trades).length) + ' 笔 · 数据上下文与配置）</summary>' +
      '<div class="bt-section">' +
      '<h3>交易明细</h3>' + tradesTable(data.trades) +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>回测上下文</h3>' +
      '<div class="bt-context-grid">' +
      '<div><h4>数据上下文</h4>' + kvList(context) + '</div>' +
      '<div><h4>回测配置</h4>' + kvList(config) + '</div>' +
      '</div>' +
      '</div>' +
      '</details>' +
      '<div class="bt-section" id="bt-report-section">' +
      '<h3>生成绩效报告</h3>' +
      reportPanelHtml({
        engine: state.report.engine,
        maxTrades: state.report.maxTrades,
        loading: state.report.loading,
        error: state.report.error,
        data: state.report.data,
        requestedEngine: state.report.requested,
      }) +
      '</div>';
    const chartWrap = runResultEl.querySelector('.equity-chart');
    if (chartWrap) chart.mount?.(chartWrap);
  }

  /** 只重绘单次回测结果卡片底部的报告区块，避免整张结果卡（含权益图）重新挂载。 */
  function updateReportPanel() {
    if (!runResultEl) return;
    const node = runResultEl.querySelector('#bt-report-section');
    if (!node) return;
    node.innerHTML = '<h3>生成绩效报告</h3>' + reportPanelHtml({
      engine: state.report.engine,
      maxTrades: state.report.maxTrades,
      loading: state.report.loading,
      error: state.report.error,
      data: state.report.data,
      requestedEngine: state.report.requested,
    });
  }

  function plateauCellKey(value) {
    return String(value);
  }

  function renderPlateauResult() {
    if (!plateauResultEl) return;
    if (state.plateau.error) {
      const status = state.plateau.error.status;
      const hint = status === 404
        ? '接口返回 404，请确认后端 api/v1/backtest5m/plateau 已挂载。'
        : '5分钟历史不足/长历史拉取失败，请稍后重试或补充缓存。';
      plateauResultEl.innerHTML = stateError(state.plateau.error, 'bt-plateau', '参数高原计算失败', hint);
      return;
    }
    if (state.plateau.loading) {
      plateauResultEl.innerHTML = '<div class="bt-section">' + stateLoading('正在按窗口扫描 k × 止损…5 分钟数据较长，可能需要数分钟。', 'cards') + '</div>';
      return;
    }
    const data = state.plateau.data;
    if (!data) {
      plateauResultEl.innerHTML = '';
      return;
    }
    const kValues = arr(data.k_values).filter(isNum);
    const stopLosses = arr(data.stop_losses).filter(isNum);
    const cells = arr(data.cells).filter(isObj);
    const locked = obj(data.locked);
    const lockedK = firstNum(locked, ['k', 'best_k']);
    const lockedStop = firstNum(locked, ['stop_loss', 'stop_loss_pct', 'best_stop_loss']);

    const cellMap = new Map();
    cells.forEach((cell) => {
      const k = firstNum(cell, ['k', 'k_value']);
      const stop = firstNum(cell, ['stop_loss', 'stop_loss_pct']);
      if (k == null || stop == null) return;
      cellMap.set(plateauCellKey(k) + '|' + plateauCellKey(stop), cell);
    });

    let heat = emptyHeat();
    if (kValues.length && stopLosses.length && cellMap.size) {
      heat = heatmap({
        xLabels: kValues.map((value) => 'k ' + formatK(value)),
        yLabels: stopLosses.map((value) => '止损 ' + formatK(value) + '%'),
        cellAt: (xi, yi) => {
          const cell = cellMap.get(plateauCellKey(kValues[xi]) + '|' + plateauCellKey(stopLosses[yi]));
          return cell && isNum(cell.plateau_score) ? cell.plateau_score : null;
        },
        valueFormat: (value) => (isNum(value) ? value.toFixed(1) : '—'),
        ariaLabel: 'k 与破网止损参数高原热力图',
        xTitle: 'k（× ATR%）',
        yTitle: '破网止损 %',
        cellAttrs: (xi, yi) => {
          const isLocked = isNum(lockedK) && isNum(lockedStop)
            && Math.abs(kValues[xi] - lockedK) < 1e-9 && Math.abs(stopLosses[yi] - lockedStop) < 1e-9;
          return isLocked ? ' data-best="1"' : '';
        },
      });
    }

    const summary = obj(data.summary);
    const snapshot = obj(data.data_snapshot);
    const config = obj(data.config);
    const context = obj(data.context);
    const blind = obj(locked.blind);
    const blindMetrics = obj(blind.metrics);
    const stability = obj(data.parameter_stability);
    const primaryMetric = String(firstValue(summary, ['primary_metric']) || firstValue(config, ['primary_metric']) || 'realized_annual_pct');
    const limitations = limitationList(data);
    const searchStats = plateauSearchStats(summary, config);

    const lockedRows = [
      ['锁定 k', isNum(lockedK) ? formatK(lockedK) : '—'],
      ['锁定止损', isNum(lockedStop) ? formatK(lockedStop) + '%' : '—'],
      ['选择方式', firstValue(locked, ['selection']) || 'fold_selection_mode'],
      ['盲测区间', blind.start && blind.end ? String(blind.start) + ' ~ ' + String(blind.end) : '—'],
      ['盲测天数', isNum(blind.days) ? int(blind.days) + ' 日' : '—'],
      ['盲测主指标', isNum(firstNum(blindMetrics, [primaryMetric])) ? metricText(primaryMetric, firstNum(blindMetrics, [primaryMetric])) : '—'],
      ['盲测总收益', isNum(blindMetrics.total_return_pct) ? pct(blindMetrics.total_return_pct, 2) : '—'],
      ['盲测最大回撤', isNum(blindMetrics.max_drawdown_pct) ? pct(Math.abs(blindMetrics.max_drawdown_pct), 2) : '—'],
      ['盲测为正', summary.blind_positive == null ? '—' : (summary.blind_positive ? '是' : '否')],
    ].filter((row) => row[1] !== '—' || row[0] === '锁定 k' || row[0] === '锁定止损');
    if (locked.blind_note) lockedRows.push(['盲测备注', String(locked.blind_note)]);

    const stabilityChips = arr(stability.k_values).map((k, index) => {
      const stop = arr(stability.stop_losses)[index];
      return '<span class="chip is-static"><b>k ' + esc(formatK(k)) + '</b> · 止损 ' + esc(formatK(stop)) + '%</span>';
    }).join('');
    const stabilityHtml =
      '<div class="kv-list">' +
      '<div class="kv-row"><dt>有效窗口数</dt><dd>' + (isNum(summary.fold_count) ? int(summary.fold_count) : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>跳过窗口</dt><dd>' + (isNum(summary.skipped_folds) ? int(summary.skipped_folds) : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>样本外覆盖</dt><dd>' + (isNum(summary.oos_coverage_days) ? int(summary.oos_coverage_days) + ' 日（约 ' + num(summary.oos_coverage_months, 1) + ' 个月）' : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>样本外为正比例</dt><dd>' + (isNum(summary.positive_oos_ratio) ? pct(summary.positive_oos_ratio * 100, 1) : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>样本外主指标均值</dt><dd>' + (isNum(summary.oos_primary_mean) ? metricText(primaryMetric, summary.oos_primary_mean) : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>样本外主指标最差</dt><dd>' + (isNum(summary.oos_primary_worst) ? metricText(primaryMetric, summary.oos_primary_worst) : '—') + '</dd></div>' +
      '<div class="kv-row"><dt>参数变更次数</dt><dd>' + (isNum(summary.parameter_change_count) ? int(summary.parameter_change_count) : '—') + '</dd></div>' +
      '</div>' +
      (stabilityChips ? '<div class="chip-block"><h4>各窗口选中参数</h4><div class="chips">' + stabilityChips + '</div></div>' : '');

    const blindPrimary = firstNum(blindMetrics, [primaryMetric]);
    const plateauCards = [
      { label: '锁定 k', sub: '<span class="bt-en-sub">locked_k</span>', value: isNum(lockedK) ? formatK(lockedK) : '—' },
      { label: '锁定止损', sub: '<span class="bt-en-sub">stop_loss</span>', value: isNum(lockedStop) ? formatK(lockedStop) + '%' : '—' },
      {
        label: '盲测主指标',
        value: isNum(blindPrimary) ? metricText(primaryMetric, blindPrimary) : '—',
        sub: esc(metricLabel(primaryMetric)) + '<span class="bt-en-sub">blind_' + esc(primaryMetric) + '</span>',
        tone: isNum(blindPrimary) ? (blindPrimary > 0 ? 'up' : blindPrimary < 0 ? 'down' : '') : '',
      },
      {
        label: '盲测总收益',
        sub: '<span class="bt-en-sub">blind_total_return_pct</span>',
        value: isNum(blindMetrics.total_return_pct) ? pct(blindMetrics.total_return_pct, 2) : '—',
        tone: isNum(blindMetrics.total_return_pct) ? (blindMetrics.total_return_pct > 0 ? 'up' : blindMetrics.total_return_pct < 0 ? 'down' : '') : '',
      },
      { label: '盲测最大回撤', sub: '<span class="bt-en-sub">blind_max_drawdown_pct</span>', value: isNum(blindMetrics.max_drawdown_pct) ? pct(Math.abs(blindMetrics.max_drawdown_pct), 2) : '—' },
      {
        label: '样本外为正比例',
        sub: '<span class="bt-en-sub">positive_oos_ratio</span>',
        value: isNum(summary.positive_oos_ratio) ? pct(summary.positive_oos_ratio * 100, 1) : '—',
        tone: isNum(summary.positive_oos_ratio) ? (summary.positive_oos_ratio >= 0.5 ? 'up' : 'down') : '',
      },
    ];

    plateauResultEl.innerHTML =
      '<div class="bt-section">' +
      '<h3>锁定参数与盲测结论</h3>' +
      kpiGrid(plateauCards) +
      (blind.start && blind.end ? '<p class="metric-caption">最终盲测区间：' + esc(String(blind.start)) + ' ~ ' + esc(String(blind.end)) + '（' + int(blind.days || 0) + ' 日）' + (locked.blind_note ? ' · ' + esc(String(locked.blind_note)) : '') + '</p>' : '') +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>参数高原热力图</h3>' +
      heat.html +
      '<p class="metric-caption">数值为稳健高原分（plateau_score，越高越稳健，主指标 ' + esc(metricLabel(primaryMetric)) + '）；绿框为最终锁定参数。' +
      (cells.length ? ' 共 ' + int(cells.length) + ' 个被评估的参数组合。' : '') + '</p>' +
      (searchStats.isTpe
        ? '<p class="metric-caption is-warn">TPE 只回测被采样组合，热力图可能不完整；需要完整热力图请用穷举。</p>'
        : '') +
      '</div>' +
      '<details class="bt-details bt-section">' +
      '<summary class="bt-advanced-summary">展开高原详情（搜索统计 · 参数稳定性 · 窗口明细 folds · 数据快照）</summary>' +
      '<div class="bt-section">' +
      '<h3>搜索统计</h3>' +
      searchStats.html +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>锁定参数与稳定性</h3>' +
      '<div class="bt-context-grid">' +
      '<div><h4>最终锁定参数</h4><dl class="kv-list">' + lockedRows.map(([label, value]) => (
        '<div class="kv-row"><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>'
      )).join('') + '</dl>' +
      (Object.keys(locked).length ? '<details class="bt-details"><summary>锁定参数原始字段</summary>' + kvList(locked, { skip: ['blind'] }) + '</details>' : '') +
      '</div>' +
      '<div><h4>参数稳定性（滚动窗口）</h4>' + stabilityHtml + '</div>' +
      '</div>' +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>窗口明细（folds）</h3>' + foldsTable(data.folds, primaryMetric) +
      '</div>' +
      '<div class="bt-section">' +
      '<h3>数据来源与限制</h3>' +
      (limitations ? '<ul class="risk-list">' + limitations + '</ul>' : '') +
      '<p class="metric-caption">' + esc(
        [context.code ? '代码 ' + context.code : '', context.start && context.end ? context.start + ' ~ ' + context.end : '',
          isNum(snapshot.bars_5m) ? '5m ' + int(snapshot.bars_5m) + ' 根' : '',
          isNum(snapshot.bars_daily) ? '日线 ' + int(snapshot.bars_daily) + ' 根' : ''].filter(Boolean).join(' · '),
      ) + '</p>' +
      kvList(snapshot) +
      '<p class="metric-caption">' + esc(DATA_NOTE) + '</p>' +
      '</div>' +
      '</details>';
  }

  function renderOptimizeResult() {
    if (!optimizeResultEl) return;
    if (state.optimize.error) {
      const status = state.optimize.error.status;
      const hint = status === 404
        ? '接口返回 404，请确认后端 api/v1/backtest5m/optimize 已挂载。'
        : '若提示样本内/样本外天数不足，请扩大 5 分钟历史、调整样本内比例或降低 min_oos_days；optuna 未安装时后端会自动退化为网格穷举。';
      optimizeResultEl.innerHTML = stateError(state.optimize.error, 'bt-optimize', '参数搜索失败', hint);
      return;
    }
    if (state.optimize.loading) {
      optimizeResultEl.innerHTML = '<div class="bt-section">' +
        stateLoading('正在样本内搜索 k × 止损并做样本外验证…TPE 会重复跑回测，可能需要数分钟。', 'cards') + '</div>';
      return;
    }
    const data = state.optimize.data;
    if (!data) {
      optimizeResultEl.innerHTML = '';
      return;
    }
    try {
      optimizeResultEl.innerHTML = optimizeView(data);
    } catch (error) {
      console.error('[backtest] optimize render failed', error);
      optimizeResultEl.innerHTML = stateError(error, 'bt-optimize', '参数搜索结果渲染失败');
    }
  }

  function emptyHeat() {
    return { html: '<div class="chart-empty"><span aria-hidden="true">∅</span><p>' + '后端未返回 k_values / stop_losses / cells，暂无法绘制高原热力图。' + '</p></div>' };
  }

  async function runSingle(payload) {
    const seq = ++state.run.seq;
    state.run.payload = payload;
    state.run.loading = true;
    state.run.error = null;
    state.run.data = null;
    state.run.notice = null;
    // 新的回测结果与旧报告不再对应：清空报告并让在途报告请求失效。
    state.report.data = null;
    state.report.error = null;
    state.report.loading = false;
    state.report.seq += 1;
    runSubmit.disabled = true;
    runSubmit.textContent = '回测中…';
    renderRunResult();
    try {
      let data;
      try {
        data = (await api.backtest5mRun(payload, { signal: ctx.signal })).data;
      } catch (error) {
        if (!isCacheMiss(error)) throw error;
        // 独立回测模块只读缓存；未缓存标的先由应用层 /ensure 通过 BaoStock 补数。
        state.run.notice = '本地缓存没有 ' + payload.code + '，正在通过 BaoStock 拉取 5 分钟长历史…';
        runSubmit.textContent = '补数中…';
        renderRunResult();
        await api.backtest5mEnsure({ code: payload.code, start: payload.start || null }, { signal: ctx.signal });
        if (seq !== state.run.seq) return;
        state.run.notice = '历史已补齐，正在逐笔回测…';
        renderRunResult();
        data = (await api.backtest5mRun(payload, { signal: ctx.signal })).data;
      }
      if (seq !== state.run.seq) return;
      state.run.data = isObj(data) ? data : {};
      state.run.error = null;
      state.run.notice = null;
      root.dispatchEvent(new CustomEvent('bt5m:result', { bubbles: true, detail: { kind: 'run', data: state.run.data } }));
    } catch (error) {
      if (isAbortError(error) || seq !== state.run.seq) return;
      state.run.error = error;
    } finally {
      if (seq === state.run.seq) {
        state.run.loading = false;
        runSubmit.disabled = false;
        runSubmit.textContent = '运行单次回测';
        renderRunResult();
      }
    }
  }

  function adaptMinOos(payload, error, inputId) {
    const msg = String((error && error.message) || '');
    const m = msg.match(/(?:仅|只有)\s*(\d+)\s*个/);
    if (!m) return null;
    const avail = Number(m[1]);
    if (!Number.isFinite(avail) || avail < 10 || avail >= Number(payload.min_oos_days || 0)) return null;
    const nextMin = Math.max(10, Math.min(30, avail));
    const input = root.querySelector('#' + inputId);
    if (input) input.value = String(nextMin);
    return { ...payload, min_oos_days: nextMin };
  }

  async function runPlateau(payload) {
    const seq = ++state.plateau.seq;
    state.plateau.payload = payload;
    state.plateau.loading = true;
    state.plateau.error = null;
    state.plateau.data = null;
    plateauSubmit.disabled = true;
    plateauSubmit.textContent = '扫描中…';
    renderPlateauResult();
    try {
      let data;
      try {
        data = (await api.backtest5mPlateau(payload, { signal: ctx.signal })).data;
      } catch (error) {
        if (isCacheMiss(error)) {
          plateauResultEl.innerHTML = stateLoading(
            '本地缓存没有 ' + esc(payload.code) + ' 的长历史，正在通过 BaoStock 自动补数…',
            'cards',
          );
          await api.backtest5mEnsure({ code: payload.code, start: payload.start || null }, { signal: ctx.signal });
          if (seq !== state.plateau.seq) return;
          plateauResultEl.innerHTML = stateLoading('历史补数完成，正在扫描参数高原…', 'cards');
          data = (await api.backtest5mPlateau(payload, { signal: ctx.signal })).data;
        } else {
          const adapted = adaptMinOos(payload, error, 'bt-min-oos');
          if (!adapted) throw error;
          state.plateau.payload = adapted;
          data = (await api.backtest5mPlateau(adapted, { signal: ctx.signal })).data;
        }
      }
      if (seq !== state.plateau.seq) return;
      state.plateau.data = isObj(data) ? data : {};
      state.plateau.error = null;
      root.dispatchEvent(new CustomEvent('bt5m:result', { bubbles: true, detail: { kind: 'plateau', data: state.plateau.data } }));
    } catch (error) {
      if (isAbortError(error) || seq !== state.plateau.seq) return;
      state.plateau.error = error;
    } finally {
      if (seq === state.plateau.seq) {
        state.plateau.loading = false;
        plateauSubmit.disabled = false;
        plateauSubmit.textContent = '运行参数高原';
        renderPlateauResult();
      }
    }
  }

  /** 生成绩效报告：复用最近一次单次回测 payload，追加 engine / title / max_trades。 */
  async function runReport() {
    if (state.report.loading) return;
    const basePayload = state.run.payload;
    if (!state.run.data || !isObj(basePayload)) {
      toast('请先运行一次单次回测，再生成报告', 'warn');
      return;
    }
    const engineNode = root.querySelector('#bt-report-engine');
    const maxNode = root.querySelector('#bt-report-max-trades');
    const engine = engineNode ? String(engineNode.value || 'builtin') : (state.report.engine || 'builtin');
    const rawMax = maxNode ? Number(maxNode.value) : state.report.maxTrades;
    const maxTrades = Number.isFinite(rawMax) ? Math.min(2000, Math.max(1, Math.round(rawMax))) : DEFAULTS.report_max_trades;
    const payload = { ...basePayload, engine, title: null, max_trades: maxTrades };
    state.report.engine = engine;
    state.report.requested = engine;
    state.report.maxTrades = maxTrades;
    state.report.payload = payload;
    const seq = ++state.report.seq;
    state.report.loading = true;
    state.report.error = null;
    state.report.data = null;
    updateReportPanel();
    try {
      const { data } = await api.backtest5mReport(payload, { signal: ctx.signal });
      if (seq !== state.report.seq) return;
      state.report.data = isObj(data) ? data : {};
      state.report.error = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.report.seq) return;
      state.report.error = error;
    } finally {
      if (seq === state.report.seq) {
        state.report.loading = false;
        updateReportPanel();
        if (state.report.data && !state.report.error) {
          toast('绩效报告已生成，可点击「打开报告」查看', 'info');
        }
      }
    }
  }

  async function runOptimize(payload) {
    const seq = ++state.optimize.seq;
    state.optimize.payload = payload;
    state.optimize.loading = true;
    state.optimize.error = null;
    state.optimize.data = null;
    optimizeSubmit.disabled = true;
    optimizeSubmit.textContent = '搜索中…';
    renderOptimizeResult();
    try {
      let data;
      try {
        data = (await api.backtest5mOptimize(payload, { signal: ctx.signal })).data;
      } catch (error) {
        if (isCacheMiss(error)) {
          optimizeResultEl.innerHTML = stateLoading(
            '本地缓存没有 ' + esc(payload.code) + ' 的长历史，正在通过 BaoStock 自动补数…',
            'cards',
          );
          await api.backtest5mEnsure({ code: payload.code, start: payload.start || null }, { signal: ctx.signal });
          if (seq !== state.optimize.seq) return;
          optimizeResultEl.innerHTML = stateLoading('历史补数完成，正在运行 TPE 参数搜索…', 'cards');
          data = (await api.backtest5mOptimize(payload, { signal: ctx.signal })).data;
        } else {
          const adapted = adaptMinOos(payload, error, 'bt-opt-min-oos');
          if (!adapted) throw error;
          state.optimize.payload = adapted;
          data = (await api.backtest5mOptimize(adapted, { signal: ctx.signal })).data;
        }
      }
      if (seq !== state.optimize.seq) return;
      state.optimize.data = isObj(data) ? data : {};
      state.optimize.error = null;
      root.dispatchEvent(new CustomEvent('bt5m:result', { bubbles: true, detail: { kind: 'optimize', data: state.optimize.data } }));
    } catch (error) {
      if (isAbortError(error) || seq !== state.optimize.seq) return;
      state.optimize.error = error;
    } finally {
      if (seq === state.optimize.seq) {
        state.optimize.loading = false;
        optimizeSubmit.disabled = false;
        optimizeSubmit.textContent = '运行参数搜索';
        renderOptimizeResult();
      }
    }
  }

  runForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (state.run.loading) return;
    const payload = readRunPayload();
    const message = validateRun(payload);
    if (message) {
      toast(message, 'warn');
      return;
    }
    runSingle(payload);
  });

  root.addEventListener('submit', (event) => {
    if (!(event.target instanceof Element)) return;
    if (event.target.id === 'bt-plateau-form') {
      event.preventDefault();
      if (state.plateau.loading) return;
      const payload = readPlateauPayload();
      const message = validatePlateau(payload);
      if (message) {
        toast(message, 'warn');
        return;
      }
      runPlateau(payload);
      return;
    }
    if (event.target.id === 'bt-optimize-form') {
      event.preventDefault();
      if (state.optimize.loading) return;
      const payload = readOptimizePayload();
      const message = validateOptimize(payload);
      if (message) {
        toast(message, 'warn');
        return;
      }
      runOptimize(payload);
    }
  });

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.closest('[data-action="bt-report-run"]')) {
      runReport();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (!retry) return;
    const key = retry.getAttribute('data-retry');
    if (key === 'bt-run' && state.run.payload) runSingle(state.run.payload);
    else if (key === 'bt-plateau' && state.plateau.payload) runPlateau(state.plateau.payload);
    else if (key === 'bt-optimize' && state.optimize.payload) runOptimize(state.optimize.payload);
    else if (key === 'bt-report') runReport();
    else if (key === 'bt-options') loadOptions();
  });

  // 报告引擎 / 成交上限在重新渲染前先存入状态，避免 loading 重绘时丢失选择。
  root.addEventListener('change', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.id === 'bt-report-engine') {
      state.report.engine = String(target.value || 'builtin');
      return;
    }
    if (target.id === 'bt-report-max-trades') {
      const value = Number(target.value);
      if (Number.isFinite(value)) state.report.maxTrades = Math.min(2000, Math.max(1, Math.round(value)));
    }
  });

  async function loadOptions() {
    state.optionsLoading = true;
    if (!state.options) renderOptionsNote();
    try {
      const { data } = await api.backtest5mOptions({ signal: ctx.signal });
      state.options = isObj(data) ? data : { codes: [], defaults: {} };
      state.optionsError = null;
      fillDefaults(state.options.defaults);
      routeMemory.restore();
      const codes = arr(state.options.codes);
      if (codes.length) {
        const codeInput = root.querySelector('#bt-code');
        if (codeInput && !codeInput.value) codeInput.value = String(codes[0].code || '');
      }
    } catch (error) {
      if (isAbortError(error)) return;
      state.optionsError = error;
    } finally {
      state.optionsLoading = false;
      renderOptionsNote();
      renderCodeList();
    }
  }

  fillDefaults({});
  routeMemory.restore();
  renderOptionsNote();
  loadOptions();

  return {
    destroy() {
      routeMemory.destroy();
      // 请求由路由 signal 统一中止；页面无全局监听。
    },
  };
}
