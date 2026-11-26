/**
 * #/grid 网格分析：单票参数、档位阶梯图、回测权益曲线、ATR 归一化参数高原。
 * 所有参数、评分、风险提示均来自后端 /grid/analyze 与 /grid/plateau。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, price, pct, ratioPct, signedPct, money, wan, days,
  dateFull, stamp, humanizeKey, MISSING,
} from '../format.js';
import {
  sectionCard, stateLoading, stateEmpty, stateError, kpiGrid, dataTable, badge, statusBadge,
  sourceFoot, inlineNotice, toast, field, setGlobalDates,
} from '../ui.js';
import { gridLadder, equityChart, backtestEquityChart } from '../charts.js';
import { renderPlateau } from '../plateau.js';
import { installMemory, saveValue } from '../memory.js';
import { mount as mountBacktest } from './backtest.js';

const PLATEAU_DEFAULTS = {
  mode: 'dynamic',
  anchor_policy: 'fixed',
  k_start: 0.20,
  k_end: 2.50,
  k_step: 0.05,
  max_positions: 8,
  plateau_window: 5,
  history_days: 500,
  spread_pct: 0.05,
  penetration_abs: 0.01,
  slippage_pct: 0.02,
  price_limit_pct: 10,
  stop_loss_pct: 0,
  restart_cooldown_days: 0,
  min_loops: 10,
  open_loss_penalty: 0.5,
  holdout_ratio: 30,
  compare_anchor_policies: true,
  island_drop_ratio: 0.25,
  front_run_offset_pct: 0.20,
  band_lower: '',
  band_upper: '',
};

function valueOrDash(value, formatter) {
  return isNum(value) ? formatter(value) : MISSING;
}

function gridLevels(grid) {
  if (!grid || typeof grid !== 'object') return [];
  const raw = Array.isArray(grid.levels) ? grid.levels : [];
  return raw.map((item) => (isNum(item) ? item : (isObj(item) ? item.price ?? item.p ?? item.level : null))).filter(isNum);
}

/* ------------------------------------------------------------------ 网格内嵌 5 分钟回测 */

const BT5M_DEFAULT_K = 0.7;
const BT5M_SLIPPAGE_PCT = 0.05;
const BT5M_CACHE_MISS_RE = /缓存(中|里)?没有|缓存不存在|没有可用.*5 分钟|5 分钟历史只有|bar 数不足|不足\s*2000\s*根/;

function isBt5mCacheMiss(error) {
  const message = String((error && error.message) || '');
  return !!error && (error.status === 400 || !error.status) && BT5M_CACHE_MISS_RE.test(message);
}

function firstNum(source, keys) {
  if (!isObj(source)) return null;
  for (const key of keys) {
    if (isNum(source[key])) return source[key];
  }
  return null;
}

/**
 * 从「上方网格分析」推导 5 分钟回测参数（D 项）。
 * - 继承 code / capital / fee_pct / min_fee / stop_loss_pct；
 * - k = 主网格 gap_pct ÷ volatility.atr_pct，缺失或非法时退回 0.7；
 * - max_positions = 主网格档位数（0 = 不限）；滑点默认 0.05%。
 * 只做展示层推导，所有计算仍由后端 /backtest5m/run 完成。
 */
function deriveBt5mParams(result, payload) {
  const main = obj(result && result.main_grid);
  const volatility = obj(result && result.volatility);
  const levels = gridLevels(main);
  const gapPct = isNum(main.gap_pct) ? main.gap_pct
    : (isNum(main.atr_gap_pct) ? main.atr_gap_pct : null);
  const atrPct = isNum(volatility.atr_pct) ? volatility.atr_pct : null;
  let k = BT5M_DEFAULT_K;
  let kSource = '默认 0.70（主网格 gap% / ATR% 缺失）';
  if (isNum(gapPct) && isNum(atrPct) && atrPct > 0 && gapPct > 0) {
    k = gapPct / atrPct;
    kSource = '主网格 gap ' + pct(gapPct, 2) + ' ÷ ATR% ' + pct(atrPct, 2);
  }
  if (!Number.isFinite(k) || k <= 0) {
    k = BT5M_DEFAULT_K;
    kSource = '默认 0.70（推导值非法）';
  }
  k = Math.round(Math.min(5, Math.max(0.05, k)) * 100) / 100;
  const maxPositions = levels.length ? Math.min(50, levels.length) : 0;
  return {
    payload: {
      code: payload.code,
      capital: payload.capital,
      fee: payload.fee_pct,
      min_fee: payload.min_fee,
      k,
      stop_loss_pct: payload.stop_loss_pct,
      max_positions: maxPositions,
      slippage_pct: BT5M_SLIPPAGE_PCT,
      start: null,
      end: null,
    },
    derivation: {
      gapPct,
      atrPct,
      levelCount: levels.length,
      kSource,
    },
  };
}

function bt5mPctText(source, pctKeys, ratioKeys, digits = 2) {
  const pctValue = firstNum(source, pctKeys);
  if (pctValue != null) return pct(pctValue, digits);
  const ratioValue = firstNum(source, ratioKeys);
  if (ratioValue != null) return ratioPct(ratioValue, digits);
  return null;
}

function bt5mKpis(summary) {
  const source = obj(summary);
  const totalRaw = firstNum(source, ['total_return_pct', 'return_pct', 'cum_return_pct', 'total_return', 'cum_return', 'return']);
  const annualRaw = firstNum(source, ['total_annual_pct', 'annual_pct', 'annual_return_pct', 'annualized_pct', 'cagr_pct', 'realized_annual_pct', 'annual_return', 'annualized_return', 'cagr']);
  const totalText = bt5mPctText(source, ['total_return_pct', 'return_pct', 'cum_return_pct'], ['total_return', 'cum_return', 'return']);
  const annualText = bt5mPctText(source, ['total_annual_pct', 'annual_pct', 'annual_return_pct', 'annualized_pct', 'cagr_pct', 'realized_annual_pct'], ['annual_return', 'annualized_return', 'cagr']);
  const drawdownRaw = firstNum(source, ['max_drawdown_pct', 'mdd_pct', 'drawdown_pct']);
  const drawdownRatio = firstNum(source, ['max_drawdown', 'mdd', 'drawdown']);
  const drawdownText = drawdownRaw != null ? pct(Math.abs(drawdownRaw), 2)
    : drawdownRatio != null ? ratioPct(Math.abs(drawdownRatio), 2) : null;
  const sharpe = firstNum(source, ['sharpe', 'sharpe_ratio']);
  const calmar = firstNum(source, ['calmar', 'calmar_ratio']);
  const winText = bt5mPctText(source, ['win_rate_pct', 'win_pct'], ['win_rate'], 1);
  const trades = firstNum(source, ['trade_count', 'trades', 'n_trades', 'rounds']);
  const fees = firstNum(source, ['total_fees', 'fees', 'fee_paid', 'total_fee']);
  const stops = firstNum(source, ['stop_count', 'stops', 'stop_loss_count', 'stopped']);
  return kpiGrid([
    { label: '总收益', value: totalText == null ? '—' : totalText, tone: isNum(totalRaw) ? (totalRaw > 0 ? 'up' : totalRaw < 0 ? 'down' : '') : '' },
    { label: '年化收益', value: annualText == null ? '—' : annualText, tone: isNum(annualRaw) ? (annualRaw > 0 ? 'up' : annualRaw < 0 ? 'down' : '') : '' },
    { label: '最大回撤', value: drawdownText == null ? '—' : drawdownText },
    { label: 'Sharpe', value: sharpe == null ? '—' : num(sharpe, 2) },
    { label: 'Calmar', value: calmar == null ? '—' : num(calmar, 2) },
    { label: '胜率', value: winText == null ? '—' : winText },
    { label: '交易次数', value: trades == null ? '—' : int(trades), unit: trades == null ? '' : '次' },
    { label: '费用', value: fees == null ? '—' : money(fees) },
    { label: '止损次数', value: stops == null ? '—' : int(stops), unit: stops == null ? '' : '次', tone: stops ? 'warn' : '' },
  ]);
}

function bt5mSide(value) {
  const key = String(value || '').toLowerCase();
  if (['buy', 'b', 'bought', '买入', '开仓'].includes(key)) return { label: '买入', tone: 'up' };
  if (['sell', 's', 'sold', '卖出', '平仓'].includes(key)) return { label: '卖出', tone: 'down' };
  return { label: value == null ? MISSING : String(value), tone: 'flat' };
}

function bt5mTradesTable(trades) {
  const rows = arr(trades).filter(isObj);
  if (!rows.length) return stateEmpty('没有成交记录', '当前区间内没有触发撮合，或后端未返回 trades。');
  const has = (key) => rows.some((row) => row[key] != null);
  const columns = [{
    key: 'time',
    label: '时间',
    render: (row) => esc(String(row.ts || row.datetime || row.date || row.time || row.timestamp || row.trade_date || MISSING)),
  }];
  if (has('side') || has('action') || has('type')) {
    columns.push({
      key: 'side',
      label: '方向',
      align: 'center',
      render: (row) => {
        const side = bt5mSide(row.side ?? row.action ?? row.type);
        return '<span class="is-' + side.tone + '">' + esc(side.label) + '</span>';
      },
    });
  }
  if (has('level_index')) {
    columns.push({
      key: 'level_index',
      label: '档位',
      align: 'right',
      render: (row) => (isNum(row.level_index) ? '#' + (Number(row.level_index) + 1) : MISSING),
    });
  }
  if (has('price') || has('fill_price')) {
    columns.push({
      key: 'price',
      label: '价格',
      align: 'right',
      render: (row) => price(row.price ?? row.fill_price, 3),
    });
  }
  if (has('shares') || has('qty') || has('volume')) {
    columns.push({
      key: 'shares',
      label: '股数',
      align: 'right',
      render: (row) => int(row.shares ?? row.qty ?? row.volume),
    });
  }
  if (has('amount')) {
    columns.push({ key: 'amount', label: '金额', align: 'right', render: (row) => money(row.amount) });
  }
  if (has('fee')) {
    columns.push({ key: 'fee', label: '佣金', align: 'right', render: (row) => money(row.fee) });
  }
  if (has('pnl') || has('profit') || has('realized_pnl')) {
    columns.push({
      key: 'pnl',
      label: '平仓盈亏',
      align: 'right',
      render: (row) => {
        const value = firstNum(row, ['pnl', 'profit', 'realized_pnl']);
        if (value == null) return MISSING;
        return '<span class="is-' + (value > 0 ? 'up' : value < 0 ? 'down' : '') + '">' + money(value) + '</span>';
      },
    });
  }
  return dataTable(columns, rows.slice(0, 100), { emptyHtml: stateEmpty('没有成交记录') });
}

function gridCard(title, subtitle, grid) {
  if (!grid || !isObj(grid)) {
    return sectionCard({ title, body: stateEmpty('后端未返回该网格', '可能资金不足或未启用辅助网格。'), className: 'grid-card' });
  }
  const levels = gridLevels(grid);
  const rows = [
    ['网格区间', isNum(grid.lower) && isNum(grid.upper) ? price(grid.lower, 3) + ' ~ ' + price(grid.upper, 3) : MISSING],
    ['区间宽度', isNum(grid.lower) && isNum(grid.upper) && grid.lower > 0 ? ratioPct(grid.upper / grid.lower - 1, 2) : MISSING],
    ['网格间距', pct(grid.gap_pct, 2)],
    ['ATR 锚定', pct(grid.atr_gap_pct, 2)],
    ['档位数量', levels.length ? String(levels.length) + ' 个价格档' : (isNum(grid.grids) ? grid.grids + ' 格' : MISSING)],
    ['分配资金', money(grid.capital)],
    ['每格股数', isNum(grid.shares_per_grid) ? int(grid.shares_per_grid) + ' 股' : MISSING],
    ['每格金额', money(grid.grid_cost)],
    ['最低间距门槛', pct(grid.min_gap_pct, 3)],
  ];
  return sectionCard({
    title,
    subtitle,
    body: '<dl class="kv-list">' + rows.map(([label, value]) => (
      '<div class="kv-row"><dt>' + esc(label) + '</dt><dd>' + esc(value) + '</dd></div>'
    )).join('') + '</dl>' +
      (grid.capital_constrained ? inlineNotice('资金约束：为保证每格至少成交一手，后端已拉宽间距。', 'warn') : ''),
    className: 'grid-card',
  });
}

function backtestRow(name, bt) {
  if (!bt || !isObj(bt) || (!arr(bt.equity_curve).length && !isNum(bt.rounds))) {
    return { name, empty: true };
  }
  return {
    name,
    rounds: isNum(bt.rounds) ? int(bt.rounds) : MISSING,
    trades: (isNum(bt.buy_count) ? int(bt.buy_count) : '—') + ' / ' + (isNum(bt.sell_count) ? int(bt.sell_count) : '—'),
    net: isNum(bt.net_profit) ? money(bt.net_profit) : MISSING,
    netTone: isNum(bt.net_profit) ? (bt.net_profit >= 0 ? 'up' : 'down') : '',
    returnPct: isNum(bt.return_pct) ? signedPct(bt.return_pct, 2) : MISSING,
    returnTone: isNum(bt.return_pct) ? (bt.return_pct >= 0 ? 'up' : 'down') : '',
    annual: isNum(bt.annual_pct) ? signedPct(bt.annual_pct, 2) : MISSING,
    drawdown: isNum(bt.max_drawdown_pct) ? pct(bt.max_drawdown_pct, 2) : MISSING,
    maxHolding: isNum(bt.max_holding_cnt) ? int(bt.max_holding_cnt) : MISSING,
    fees: isNum(bt.total_fees) ? money(bt.total_fees) : MISSING,
    endValue: isNum(bt.end_holding_value) ? money(bt.end_holding_value) : MISSING,
    stop: bt.stop_triggered
      ? '<span class="badge badge-bad">' + esc(bt.stop_date || '已止损') + '</span>'
      : '<span class="muted">未触发</span>',
  };
}

function renderBacktest(result, payload) {
  const backtest = obj(result.backtest);
  const meta = obj(result.backtest_meta);
  const main = backtestRow('主网格', backtest.main);
  const aux = backtestRow('辅助网格', backtest.aux);
  const rows = [main, aux];
  const columns = [
    { key: 'name', label: '网格' },
    { key: 'rounds', label: '完整回合', align: 'right', render: (row) => row.empty ? '<span class="muted">无有效回测</span>' : row.rounds },
    { key: 'trades', label: '买 / 卖', align: 'right', render: (row) => row.empty ? '—' : row.trades },
    { key: 'net', label: '净利(含费)', align: 'right', render: (row) => row.empty ? '—' : '<span class="is-' + row.netTone + '">' + row.net + '</span>' },
    { key: 'returnPct', label: '收益率', align: 'right', render: (row) => row.empty ? '—' : '<span class="is-' + row.returnTone + '">' + row.returnPct + '</span>' },
    { key: 'annual', label: '年化预估', align: 'right', render: (row) => row.empty ? '—' : row.annual },
    { key: 'drawdown', label: '最大回撤', align: 'right', render: (row) => row.empty ? '—' : row.drawdown },
    { key: 'maxHolding', label: '最大持仓格', align: 'right', render: (row) => row.empty ? '—' : row.maxHolding },
    { key: 'fees', label: '总费用', align: 'right', render: (row) => row.empty ? '—' : row.fees },
    { key: 'endValue', label: '期末持仓', align: 'right', render: (row) => row.empty ? '—' : row.endValue },
    { key: 'stop', label: '破网止损', align: 'center', render: (row) => row.empty ? '—' : row.stop },
  ];

  const metaParts = [];
  if (meta.used_calibration) {
    metaParts.push('回测参数以 <b>' + esc(meta.start_date || '—') + '</b> 前 <b>' + esc(String(meta.calibration_days || '—')) + '</b> 日数据校准（无未来函数）。');
    if (isNum(meta.main_lower) && isNum(meta.main_upper)) {
      metaParts.push('校准区间 <b>' + price(meta.main_lower, 3) + ' ~ ' + price(meta.main_upper, 3) + '</b>。');
    }
  } else {
    metaParts.push('<span class="is-warn">历史校准数据不足，后端可能退回当前参数回测，存在未来函数风险。</span>');
  }
  const capital = isNum(result.params && result.params.capital) ? result.params.capital : payload.capital;
  const equity = equityChart({ backtest, capital });

  return sectionCard({
    title: '历史回测',
    subtitle: '事件驱动 · T+1 · 现金约束 · 破网止损；历史表现不代表未来收益',
    body: dataTable(columns, rows, {
      emptyHtml: stateEmpty('暂无有效回测', '可能历史 K 线不足或资金无法满足一手交易。'),
    }) +
      (metaParts.length ? '<p class="metric-caption">' + metaParts.join(' ') + '</p>' : '') +
      equity.html,
    foot: '回测含双边佣金、最低佣金与卖出印花税；回测结果由后端计算，前端仅展示。',
  });
}

function risksCard(risks) {
  const list = arr(risks);
  return sectionCard({
    title: '风险提示',
    subtitle: '由后端根据波动率、趋势、流动性与资金约束生成',
    body: list.length
      ? '<ul class="risk-list">' + list.map((risk) => '<li>' + esc(risk) + '</li>').join('') + '</ul>'
      : '<p class="muted">后端未返回风险提示。网格交易在单边下跌中会持续买入，单边上涨中会提前卖光。</p>',
    className: 'risk-card',
  });
}

function summaryCard(result, payload, meta) {
  const quote = obj(result.quote);
  const liquidity = obj(result.liquidity);
  const volatility = obj(result.volatility);
  const trend = obj(result.trend);
  const axis = obj(result.axis);
  const main = obj(result.main_grid);
  const aux = obj(result.aux_grid);
  const change = isNum(quote.change_pct) ? quote.change_pct : null;
  const fit = isNum(trend.fit_score) ? trend.fit_score : null;
  const fitTone = fit == null ? '' : fit >= 75 ? 'good' : fit >= 50 ? 'mid' : 'bad';
  const levels = gridLevels(main);
  const riskCount = arr(result.risks).length;
  const volAnnPct = isNum(volatility.vol_ann_pct)
    ? volatility.vol_ann_pct
    : (isNum(volatility.vol_ann) ? volatility.vol_ann : null);
  const metricSources = obj(result.metric_sources);
  const sourceKeys = ['price', 'price_as_of', 'change_pct', 'vol_ann', 'atr_pct', 'as_of'];
  const sourceChips = sourceKeys
    .filter((key) => metricSources[key] != null && metricSources[key] !== '')
    .map((key) => '<span><b>' + esc(key) + '</b> ' + esc(String(metricSources[key])) + '</span>')
    .join('<span class="source-sep" aria-hidden="true">·</span>');

  const header =
    '<div class="quote-head">' +
    '<div class="quote-title"><h2>' + esc(quote.name || payload.code) + '</h2>' +
    '<span class="mono">' + esc(quote.code || payload.code) + '</span>' +
    (quote.exchange ? badge(quote.exchange, 'idle') : '') +
    (liquidity.grade ? badge('流动性 ' + liquidity.grade, liquidity.grade === '好' ? 'good' : liquidity.grade === '中' ? 'mid' : 'bad') : '') +
    '</div>' +
    '<div class="quote-price-block"><span class="quote-price">' + valueOrDash(quote.price, (v) => price(v, 3)) + '</span>' +
    '<span class="quote-change is-' + (change == null ? 'flat' : change > 0 ? 'up' : change < 0 ? 'down' : 'flat') + '">' +
    (change == null ? '—' : (change > 0 ? '+' : '') + change.toFixed(2) + '%') + '</span></div>' +
    '</div>' +
    '<div class="quote-meta">' +
    '<span>数据源 ' + esc(result.source || meta.source || '—') + '</span>' +
    '<span>数据日期 ' + esc(result.as_of || meta.as_of ? dateFull(result.as_of || meta.as_of) : '—') + '</span>' +
    (isNum(quote.amount) ? '<span>成交额 ' + money(quote.amount) + '</span>' : '') +
    (isNum(quote.turnover_pct) ? '<span>换手 ' + pct(quote.turnover_pct, 2) + '</span>' : '') +
    '</div>' +
    (sourceChips ? '<p class="metric-caption source-chips">指标来源：' + sourceChips + '</p>' : '');

  const kpis = [
    { label: '推荐中轴', value: valueOrDash(axis.recommended, (v) => price(v, 3)), sub: isNum(axis.median60) ? '60日中位 ' + price(axis.median60, 3) : '' },
    {
      label: '年化波动 HV',
      value: volAnnPct == null ? '—' : pct(volAnnPct, 1),
      sub: volatility.vol_ann_source ? esc(String(volatility.vol_ann_source)) : '对数收益 · 250 日 · ×√242',
    },
    { label: 'ATR%', value: valueOrDash(volatility.atr_pct, (v) => pct(v, 2)), sub: isNum(volatility.atr) ? 'ATR ' + price(volatility.atr, 3) : '' },
    {
      label: '主网格区间',
      valueHtml: isNum(main.lower) && isNum(main.upper)
        ? '<span class="kpi-value-sm" title="' + esc(price(main.lower, 3) + ' ~ ' + price(main.upper, 3)) + '">' +
          esc(price(main.lower, 3) + ' ~ ' + price(main.upper, 3)) + '</span>'
        : '',
      sub: isNum(main.gap_pct) ? '格距 ' + pct(main.gap_pct, 2) : '',
    },
    { label: '档位数量', value: levels.length ? levels.length : (isNum(main.grids) ? main.grids : '—'), unit: levels.length || isNum(main.grids) ? '档' : '' },
    { label: '每格股数', value: valueOrDash(main.shares_per_grid, (v) => int(v)), unit: isNum(main.shares_per_grid) ? '股' : '' },
    { label: '资金占用', value: isNum(main.capital) ? money(main.capital) : '—', sub: isNum(payload.capital) ? '总资金 ' + money(payload.capital) : '' },
    { label: '适配评分', value: fit == null ? '—' : String(Math.round(fit)), unit: fit == null ? '' : '/100', tone: fit == null ? '' : fitTone },
    { label: '风险提示', value: riskCount ? String(riskCount) + ' 条' : '无', tone: riskCount ? 'warn' : 'good' },
  ];

  return sectionCard({
    title: '分析结果',
    subtitle: '中轴、波动率与网格参数均为后端实时计算',
    body: '<div class="quote-card-detail">' + header + kpiGrid(kpis) +
      (fit != null ? '<div class="fit-bar"><div class="fit-track"><i class="fit-' + fitTone + '" style="width:' + Math.max(0, Math.min(100, fit)).toFixed(1) + '%"></i></div>' +
        '<span class="fit-label ' + 'fit-' + fitTone + '">' + (fit >= 75 ? '适合网格' : fit >= 50 ? '尚可，注意仓位' : '不适合，建议观望') + '</span></div>' : '') +
      '</div>',
    foot: sourceFoot(meta || {}),
    className: 'result-summary',
  });
}

function plateauInput(id, label, value, { type = 'number', step = 'any', min = '', max = '', placeholder = '' } = {}) {
  return '<div class="field"><label class="field-label" for="' + id + '">' + esc(label) + '</label>' +
    '<input id="' + id + '" class="input" type="' + type + '" step="' + step + '"' +
    (min !== '' ? ' min="' + min + '"' : '') + (max !== '' ? ' max="' + max + '"' : '') +
    (placeholder ? ' placeholder="' + esc(placeholder) + '"' : '') +
    ' value="' + esc(value) + '"></div>';
}

function plateauSelect(id, label, options, value) {
  return '<div class="field"><label class="field-label" for="' + id + '">' + esc(label) + '</label>' +
    '<select id="' + id + '" class="select">' + options.map(([key, text]) =>
      '<option value="' + esc(key) + '"' + (key === value ? ' selected' : '') + '>' + esc(text) + '</option>'
    ).join('') + '</select></div>';
}

function plateauSection({ code, loading, error, data, form }) {
  const f = { ...PLATEAU_DEFAULTS, ...(form || {}) };
  const controls =
    '<div class="form-grid form-grid-3">' +
    plateauSelect('pl-mode', '步长模式', [
      ['dynamic', '动态自适应（每日 k × ATR）'],
      ['static_mean', '静态均值（k × 历史日均 ATR%）'],
    ], f.mode) +
    plateauSelect('pl-anchor', '锚定策略', [
      ['fixed', '固定区间（标准网格）'],
      ['fixed_band', '区间边界重锚'],
      ['periodic', '周期重锚'],
      ['daily_roll', '每日重锚（仅对照）'],
    ], f.anchor_policy) +
    plateauInput('pl-k-start', 'k 起点', f.k_start, { step: '0.05', min: 0.05, max: 5 }) +
    plateauInput('pl-k-end', 'k 终点', f.k_end, { step: '0.05', min: 0.1, max: 5 }) +
    plateauInput('pl-k-step', 'k 步长', f.k_step, { step: '0.01', min: 0.01, max: 0.5 }) +
    plateauInput('pl-max-positions', '最大持仓槽位', f.max_positions, { step: 1, min: 1, max: 50 }) +
    plateauInput('pl-window', '高原窗口 W', f.plateau_window, { step: 1, min: 2, max: 21 }) +
    plateauInput('pl-history', '历史交易日', f.history_days, { step: 10, min: 60, max: 3000 }) +
    '</div>';
  const advanced =
    '<details class="intraday-details"><summary>高级参数（区间 / 摩擦 / 止损 / 留出验证 / 孤岛）</summary>' +
    '<div class="form-grid form-grid-3" style="margin-top:10px">' +
    plateauInput('pl-band-lower', '区间下限（留空=自动）', f.band_lower, { step: '0.01', min: 0.01, placeholder: '自动' }) +
    plateauInput('pl-band-upper', '区间上限（留空=自动）', f.band_upper, { step: '0.01', min: 0.01, placeholder: '自动' }) +
    plateauInput('pl-spread', '历史价差代理 %', f.spread_pct, { step: '0.01', min: 0, max: 5 }) +
    plateauInput('pl-penetration', '穿透撮合（元）', f.penetration_abs, { step: '0.01', min: 0, max: 10 }) +
    plateauInput('pl-slippage', '单边滑点/冲击 %', f.slippage_pct, { step: '0.01', min: 0, max: 5 }) +
    plateauInput('pl-price-limit', '涨跌停阈值 %（0=关闭）', f.price_limit_pct, { step: 1, min: 0, max: 50 }) +
    plateauInput('pl-stop-loss', '破网止损 %（0=等待回区间）', f.stop_loss_pct, { step: 1, min: 0, max: 50 }) +
    plateauInput('pl-cooldown', '止损重启冷却（天）', f.restart_cooldown_days, { step: 1, min: 0, max: 60 }) +
    plateauInput('pl-min-loops', '高原最小闭环数', f.min_loops, { step: 1, min: 0, max: 10000 }) +
    plateauInput('pl-open-loss', '期末浮亏惩罚', f.open_loss_penalty, { step: '0.1', min: 0, max: 5 }) +
    plateauInput('pl-holdout', '留出验证比例 %', f.holdout_ratio, { step: 5, min: 0, max: 80 }) +
    plateauInput('pl-island', '孤岛陡峭度阈值', f.island_drop_ratio, { step: '0.05', min: 0, max: 2 }) +
    plateauInput('pl-front-run', '整数关口下移 %', f.front_run_offset_pct, { step: '0.05', min: 0, max: 1 }) +
    '<label class="check-field"><input id="pl-compare" type="checkbox"' + (f.compare_anchor_policies ? ' checked' : '') +
    '><span>自动对照四种锚定策略</span></label>' +
    '</div></details>';
  const button = '<div class="field field-actions"><button type="button" class="btn btn-primary" data-action="plateau"' +
    (!code || loading ? ' disabled' : '') + '>' + (loading ? '计算中…（5 分钟数据）' : '生成 ATR 归一化高原') + '</button></div>';
  let body = controls + button + advanced;
  if (!code) {
    body += '<p class="metric-caption">请先完成一次网格分析，参数高原会沿用代码、总资金、佣金和最低佣金。</p>';
  } else if (loading) {
    body += stateLoading('正在读取 5 分钟 K 线并扫描 k…首次计算可能需要 10–60 秒。', 'cards');
  } else if (error) {
    body += stateError(error, 'plateau', '参数高原计算失败',
      '5分钟历史不足/长历史拉取失败，请稍后重试或补充缓存。');
  } else if (data) {
    body += '<div id="plateau-output" class="plateau-scope"></div>';
  } else {
    body += '<p class="metric-caption">5 分钟数据优先使用本地缓存，首次遇到未缓存标的会自动通过 BaoStock 拉取长历史（失败时退回腾讯最近约 320 根）；扫描 k × ATR(14)%，默认前 70% 选参、后 30% 留出验证。</p>';
  }
  return sectionCard({
    title: 'ATR 归一化参数高原（实验）',
    subtitle: 'POST /grid/plateau · k 扫描 · 固定 100 股/格 · 5 分钟触线撮合',
    body,
    className: 'plateau-card',
  });
}

function buildAnalysisView(result, payload, meta) {
  return '<div class="grid-result-stack">' +
    summaryCard(result, payload, meta) +
    '<div class="grid-cards">' +
    gridCard('主网格', '核心收益 · 赚大波段', result.main_grid) +
    gridCard('辅助网格', '降本 + 防踏空', result.aux_grid) +
    '</div>' +
    sectionCard({
      title: '档位阶梯图',
      subtitle: '120 日收盘价叠加主网格实线与辅助网格虚线；无 K 线时退回等位阶梯图',
      body: gridLadder({
        mainGrid: result.main_grid,
        auxGrid: result.aux_grid,
        price: result.quote && result.quote.price,
        digits: 3,
        klines: result.kline_tail,
      }).html,
      foot: '网格档位与区间来自后端；收盘价为前复权日线，仅用于展示，不参与参数计算。',
    }) +
    renderBacktest(result, payload) +
    '<div id="grid-bt5m" class="grid-bt5m-slot"></div>' +
    risksCard(result.risks) +
    '</div>';
}

export function mount(root, ctx) {
  const params = (ctx && ctx.params) || {};
  const requestedCode = String(params.code || '').trim();
  const safeCode = /^[A-Za-z0-9._-]{2,12}$/.test(requestedCode) ? requestedCode : '';
  const autorunRequested = String(params.autorun || '') === '1' || params.autorun === true;

  const requestedMode = String(params.mode || '').toLowerCase() === '5m' ? '5m' : 'analysis';

  const state = {
    mode: requestedMode,
    btMounted: null,
    result: null,
    resultError: null,
    resultLoading: false,
    resultMeta: null,
    lastPayload: null,
    seq: 0,
    plateau: { data: null, loading: false, error: null, form: {} },
    plateauSeq: 0,
    bt5m: {
      data: null,
      error: null,
      loading: false,
      seq: 0,
      payload: null,
      derivation: null,
      stale: false,
      notice: null,
    },
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">网格分析与 5 分钟回测</h1>' +
    '  <p class="page-sub">① 个人账户费用 → ② 标的代码与基础信息 → ③ 区间上下限与参数 K 获取（单网格 · 每次固定 1 手 · 自动按现价对应格数建底仓）。</p></div>' +
    '</div>' +
    '<div id="grid-autorun-note"></div>' +
    '<section class="card form-card grid-form-card">' +
    '  <form id="grid-form" class="grid-form-layout" autocomplete="off" novalidate>' +
    '    <div class="grid-form-sections">' +
    '      <fieldset class="grid-input-group">' +
    '        <legend class="grid-group-title">① 个人账户费用（不含在佣金内）</legend>' +
    '        <div class="grid-group-fields grid-group-fields-2">' +
    '          <div class="field"><label class="field-label" for="g-fee">单边佣金（%）</label>' +
    '            <input id="g-fee" name="fee_pct" class="input" type="number" min="0" max="0.3" step="0.005" value="0.025"></div>' +
    '          <div class="field"><label class="field-label" for="g-min-fee">最低佣金（元）</label>' +
    '            <input id="g-min-fee" name="min_fee" class="input" type="number" min="0" max="100" step="1" value="5"></div>' +
    '          <div class="field"><label class="field-label" for="g-stamp-tax">卖出印花税（%）</label>' +
    '            <input id="g-stamp-tax" name="stamp_tax_pct" class="input" type="number" min="0" max="1" step="0.01" value="0.05"></div>' +
    '          <div class="field"><label class="field-label" for="g-transfer-fee">过户费（%）</label>' +
    '            <input id="g-transfer-fee" name="transfer_fee_pct" class="input" type="number" min="0" max="1" step="0.001" value="0.001"></div>' +
    '        </div>' +
    '      </fieldset>' +
    '      <fieldset class="grid-input-group">' +
    '        <legend class="grid-group-title">② 标的代码与基础信息（接口自动获取）</legend>' +
    '        <div class="grid-code-row">' +
    '          <div class="field field-code"><label class="field-label" for="g-code">标的代码</label>' +
    '            <input id="g-code" name="code" class="input" type="text" placeholder="如 600000 / 510300" maxlength="12" value="600000" required></div>' +
    '          <div class="field field-actions"><button type="submit" class="btn btn-primary" id="g-submit">获取标的 &amp; 分析</button></div>' +
    '        </div>' +
    '        <div id="grid-stock-info" class="grid-stock-info">' +
    '          <span class="muted">输入代码并点击「获取标的 &amp; 分析」，自动展示名称、现价、ATR%、波动率与 1 手资金估算。</span>' +
    '        </div>' +
    '      </fieldset>' +
    '      <fieldset class="grid-input-group">' +
    '        <legend class="grid-group-title">③ 区间上下限与止损控制</legend>' +
    '        <div class="grid-group-fields grid-group-fields-3">' +
    '          <div class="field"><label class="field-label" for="g-lower">网格下限（元，留空自动）</label>' +
    '            <input id="g-lower" name="lower" class="input" type="number" min="0" step="0.01" placeholder="自动"></div>' +
    '          <div class="field"><label class="field-label" for="g-upper">网格上限（元，留空自动）</label>' +
    '            <input id="g-upper" name="upper" class="input" type="number" min="0" step="0.01" placeholder="自动"></div>' +
    '          <div class="field"><label class="field-label" for="g-stop">破网止损（%）</label>' +
    '            <input id="g-stop" name="stop_loss_pct" class="input" type="number" min="0" max="50" step="1" value="5"></div>' +
    '        </div>' +
    '        <p class="form-hint">单网格模式 · 每次固定交易 1 手（100 股）· 自动按格数估算资金 · 底仓默认按现价对应格数配置（ETF 印花税/过户费可设为 0）。</p>' +
    '      </fieldset>' +
    '    </div>' +
    '  </form>' +
    '</section>' +
    '<div class="grid-mode-tabs" role="tablist" aria-label="参数 K 与回测工作台">' +
    '  <button type="button" class="grid-mode-tab' + (state.mode === 'analysis' ? ' is-active' : '') + '" role="tab" aria-selected="' + (state.mode === 'analysis' ? 'true' : 'false') + '" data-grid-mode="analysis">日线网格分析 &amp; 档位阶梯</button>' +
    '  <button type="button" class="grid-mode-tab' + (state.mode === '5m' ? ' is-active' : '') + '" role="tab" aria-selected="' + (state.mode === '5m' ? 'true' : 'false') + '" data-grid-mode="5m">参数 K 获取：5 分钟回测 · 参数高原 · TPE 搜索</button>' +
    '</div>' +
    '<div id="grid-analysis-pane"' + (state.mode === 'analysis' ? '' : ' hidden') + '>' +
    '  <div id="grid-result"></div>' +
    '  <div id="grid-plateau"></div>' +
    '</div>' +
    '<div id="grid-5m-workspace"' + (state.mode === '5m' ? '' : ' hidden') + '></div>';

  const analysisPane = root.querySelector('#grid-analysis-pane');
  const btWorkspace = root.querySelector('#grid-5m-workspace');
  const stockInfoEl = root.querySelector('#grid-stock-info');

  const form = root.querySelector('#grid-form');
  const resultEl = root.querySelector('#grid-result');
  const plateauEl = root.querySelector('#grid-plateau');
  const submitBtn = root.querySelector('#g-submit');
  const codeInput = root.querySelector('#g-code');

  // 输入记忆：刷新后保留网格参数与参数高原高级参数。URL 里的 code 优先级最高，
  // 因此带 code 进入时把 `g-code` 固定住，只保存不恢复。
  const routeMemory = installMemory(root, { route: 'grid', pinned: safeCode ? ['g-code'] : [] });
  if (codeInput && safeCode) {
    codeInput.value = safeCode;
    saveValue('g-code', safeCode, 'grid');
  }

  function readForm() {
    const data = new FormData(form);
    const rawLower = String(data.get('lower') || '').trim();
    const rawUpper = String(data.get('upper') || '').trim();
    const lower = rawLower === '' ? null : Number(rawLower);
    const upper = rawUpper === '' ? null : Number(rawUpper);
    const estCapital = state.result && isObj(state.result.main_grid) && isNum(state.result.main_grid.capital_required)
      ? Math.max(1000, Math.round(state.result.main_grid.capital_required))
      : 100000;
    return {
      code: String(data.get('code') || '').trim(),
      capital: estCapital,
      fee_pct: Number(data.get('fee_pct')),
      min_fee: Number(data.get('min_fee')),
      stamp_tax_pct: Number(data.get('stamp_tax_pct')),
      transfer_fee_pct: Number(data.get('transfer_fee_pct')),
      lower,
      upper,
      main_ratio: 1.0,
      init_position: 0.0,
      stop_loss_pct: Number(data.get('stop_loss_pct')),
    };
  }

  function validate(payload) {
    if (!payload.code || payload.code.length < 2 || payload.code.length > 12) return '请输入 2–12 位代码';
    if (!isNum(payload.fee_pct) || payload.fee_pct < 0 || payload.fee_pct > 0.3) return '佣金需在 0–0.3% 之间';
    if (!isNum(payload.min_fee) || payload.min_fee < 0 || payload.min_fee > 100) return '最低佣金需在 0–100 元之间';
    if (!isNum(payload.stamp_tax_pct) || payload.stamp_tax_pct < 0 || payload.stamp_tax_pct > 1) return '印花税需在 0–1% 之间';
    if (!isNum(payload.transfer_fee_pct) || payload.transfer_fee_pct < 0 || payload.transfer_fee_pct > 1) return '过户费需在 0–1% 之间';
    if (payload.lower != null && (!isNum(payload.lower) || payload.lower <= 0)) return '网格下限必须大于 0';
    if (payload.upper != null && (!isNum(payload.upper) || payload.upper <= 0)) return '网格上限必须大于 0';
    if (payload.lower != null && payload.upper != null && payload.upper <= payload.lower) return '网格上限必须大于下限';
    if (!isNum(payload.stop_loss_pct) || payload.stop_loss_pct < 0 || payload.stop_loss_pct > 50) return '止损需在 0–50% 之间';
    return '';
  }

  function renderStockInfo() {
    if (!stockInfoEl) return;
    if (state.resultLoading) {
      stockInfoEl.innerHTML = '<span class="muted">正在从接口拉取标的基础信息与波动率…</span>';
      return;
    }
    if (!state.result) {
      stockInfoEl.innerHTML = '<span class="muted">输入代码并点击「获取标的 &amp; 分析」，自动展示名称、现价、ATR%、波动率与 1 手资金估算。</span>';
      return;
    }
    const q = obj(state.result.quote);
    const v = obj(state.result.volatility);
    const m = obj(state.result.main_grid);
    const curPrice = firstNum(q, ['price', 'close']);
    const lotCost = isNum(curPrice) ? curPrice * 100 : null;
    const chg = firstNum(q, ['change_pct']);
    const chgHtml = isNum(chg) ? '<span class="' + (chg > 0 ? 'is-up' : chg < 0 ? 'is-down' : '') + '">' + esc(signedPct(chg, 2)) + '</span>' : MISSING;
    stockInfoEl.innerHTML =
      '<div class="grid-info-chips">' +
      '<span class="chip is-static"><b>' + esc(q.name || state.lastPayload?.code || MISSING) + '</b></span>' +
      '<span class="chip is-static">现价 <b>' + esc(isNum(curPrice) ? price(curPrice, 3) : MISSING) + '</b> (' + chgHtml + ')</span>' +
      '<span class="chip is-static">ATR% <b>' + esc(isNum(v.atr_pct) ? pct(v.atr_pct, 2) : MISSING) + '</b></span>' +
      '<span class="chip is-static">年化波动 <b>' + esc(isNum(v.vol_ann) ? pct(v.vol_ann, 1) : MISSING) + '</b></span>' +
      '<span class="chip is-static">1 手(100股) <b>' + esc(isNum(lotCost) ? money(lotCost) : MISSING) + '</b></span>' +
      '<span class="chip is-static">参考区间 <b>' + esc(isNum(m.lower) && isNum(m.upper) ? price(m.lower, 3) + ' ~ ' + price(m.upper, 3) : MISSING) + '</b></span>' +
      '</div>';
  }

  function resetResult() {
    resultEl.innerHTML = stateEmpty(
      '输入代码开始分析',
      '将返回中轴、ATR/HV、主辅网格区间、档位、资金占用、回测权益曲线与风险提示。',
      [],
    );
  }

  /** 上方网格表单是否已经被用户改动（与最近一次分析的快照比较）。 */
  function formDiffersFromAnalysis() {
    if (!state.lastPayload) return false;
    const current = readForm();
    return ['code', 'fee_pct', 'min_fee', 'stamp_tax_pct', 'transfer_fee_pct', 'lower', 'upper', 'stop_loss_pct']
      .some((key) => {
        const a = current[key];
        const b = state.lastPayload[key];
        if (isNum(a) && isNum(b)) return Math.abs(a - b) > 1e-9;
        return String(a) !== String(b);
      });
  }

  function bt5mParamsHtml(derived) {
    const p = derived.payload;
    const d = derived.derivation;
    const maxText = p.max_positions ? p.max_positions + ' 档' : '不限';
    return '<p class="grid-bt5m-params"><span class="inherit-label">继承参数</span>' +
      '<span class="chip is-static"><b>' + esc(p.code) + '</b></span>' +
      '<span class="chip is-static">资金 <b>' + esc(money(p.capital)) + '</b></span>' +
      '<span class="chip is-static">k <b>' + esc(p.k.toFixed(2)) + '</b>（' + esc(d.kSource) + '）</span>' +
      '<span class="chip is-static">止损 <b>' + esc(pct(p.stop_loss_pct, 0)) + '</b></span>' +
      '<span class="chip is-static">最多持仓 <b>' + esc(maxText) + '</b></span>' +
      '<span class="chip is-static">滑点 <b>' + esc(pct(p.slippage_pct, 2)) + '</b></span>' +
      '</p>';
  }

  function bt5mChartCaption(derived, data) {
    const context = obj(data.context);
    const config = obj(data.config);
    const parts = [
      context.code,
      context.name,
      isNum(config.k) ? 'k ' + config.k : '',
      context.start || context.start_date,
      context.end || context.end_date,
    ].filter(Boolean);
    const unique = Array.from(new Set(parts));
    return unique.length ? '回测上下文：' + esc(unique.join(' · ')) : '';
  }

  function renderBt5mPanel() {
    if (!resultEl) return;
    const slot = resultEl.querySelector('#grid-bt5m');
    if (!slot) return;
    if (!state.result || !state.lastPayload) {
      slot.innerHTML = '';
      return;
    }
    const derived = deriveBt5mParams(state.result, state.lastPayload);
    const p = derived.payload;
    const dirty = formDiffersFromAnalysis();
    let chart = null;
    let output = '';
    if (state.bt5m.error) {
      output = stateError(state.bt5m.error, 'bt5m', '5 分钟回测失败',
        '若提示历史不足，多为长历史拉取失败；请稍后重试，或先补充该标的的 5 分钟缓存。');
    } else if (state.bt5m.loading) {
      output = stateLoading(state.bt5m.notice || '正在读取本地 5 分钟 K 线并逐笔撮合…', 'cards');
    } else if (state.bt5m.data) {
      const data = state.bt5m.data;
      const summary = obj(data.summary);
      const equity = arr(data.equity);
      chart = backtestEquityChart({
        equity,
        capital: isNum(p.capital) ? p.capital : null,
        digits: 2,
      });
      output = '<div class="grid-bt5m-result">' +
        '<h3>结果概览</h3>' + bt5mKpis(summary) +
        (bt5mChartCaption(derived, data) ? '<p class="metric-caption">' + bt5mChartCaption(derived, data) + '</p>' : '') +
        '<h3>权益曲线</h3>' + chart.html +
        (equity.length ? '<p class="metric-caption">共 ' + int(equity.length) + ' 个 5 分钟权益点；图表按交易日取最后一点展示。</p>' : '') +
        '<h3>交易明细</h3>' + bt5mTradesTable(data.trades) +
        '</div>';
    } else if (state.bt5m.stale) {
      output = inlineNotice('参数已变化，请重新运行 5 分钟回测。', 'warn');
    } else {
      output = '<p class="metric-caption">回测不会自动运行；点击按钮后才会读取本地 5 分钟缓存并逐笔撮合。</p>';
    }

    const buttonLabel = state.bt5m.loading ? '回测中…' : '运行 5 分钟回测';
    const button = '<button type="button" class="btn btn-primary" data-action="bt5m-run"' +
      (state.bt5m.loading ? ' disabled' : '') + '>' + esc(buttonLabel) + '</button>';
    const link = '<button type="button" class="btn" data-action="switch-5m" ' +
      'title="切换到页内 5 分钟回测与参数高原工作台">打开完整 5 分钟回测 &amp; 参数高原 →</button>';
    slot.innerHTML = sectionCard({
      title: '5分钟回测（继承上方参数）',
      subtitle: 'k 由主网格 gap% ÷ ATR% 推导；参数全部继承上方分析，不会自动运行',
      body: bt5mParamsHtml(derived) +
        '<div class="grid-bt5m-actions">' + button + link + '</div>' +
        '<p id="grid-bt5m-form-note" class="grid-bt5m-note"' + (dirty ? '' : ' hidden') +
        '>上方网格参数已修改，请重新点击「开始分析」后再运行回测。</p>' +
        '<div id="grid-bt5m-output">' + output + '</div>',
      foot: '数据来自本地 5 分钟缓存；请求 POST /backtest5m/run，历史回测不代表未来收益。',
      className: 'grid-bt5m-card',
    });
    if (chart) {
      const chartWrap = slot.querySelector('.equity-chart');
      if (chartWrap) chart.mount?.(chartWrap);
    }
  }

  function updateBt5mFormNote() {
    if (!resultEl) return;
    const note = resultEl.querySelector('#grid-bt5m-form-note');
    if (!note) return;
    const dirty = formDiffersFromAnalysis();
    note.hidden = !dirty;
    note.textContent = dirty ? '上方网格参数已修改，请重新点击「开始分析」后再运行回测。' : '';
  }

  async function runBt5m() {
    if (!state.result || !state.lastPayload) {
      toast('请先完成一次网格分析', 'warn');
      return;
    }
    const derived = deriveBt5mParams(state.result, state.lastPayload);
    const seq = ++state.bt5m.seq;
    state.bt5m.payload = derived.payload;
    state.bt5m.derivation = derived.derivation;
    state.bt5m.loading = true;
    state.bt5m.error = null;
    state.bt5m.data = null;
    state.bt5m.notice = null;
    state.bt5m.stale = false;
    renderBt5mPanel();
    try {
      let data;
      try {
        data = (await api.backtest5mRun(derived.payload, { signal: ctx.signal })).data;
      } catch (error) {
        if (!isBt5mCacheMiss(error)) throw error;
        state.bt5m.notice = '本地缓存没有 ' + derived.payload.code + '，正在通过 BaoStock 拉取 5 分钟长历史…';
        renderBt5mPanel();
        await api.backtest5mEnsure({ code: derived.payload.code, start: derived.payload.start || null }, { signal: ctx.signal });
        if (seq !== state.bt5m.seq) return;
        state.bt5m.notice = '历史已补齐，正在逐笔回测…';
        renderBt5mPanel();
        data = (await api.backtest5mRun(derived.payload, { signal: ctx.signal })).data;
      }
      if (seq !== state.bt5m.seq) return;
      state.bt5m.data = isObj(data) ? data : {};
      state.bt5m.error = null;
      state.bt5m.notice = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.bt5m.seq) return;
      state.bt5m.error = error;
    } finally {
      if (seq === state.bt5m.seq) {
        state.bt5m.loading = false;
        renderBt5mPanel();
      }
    }
  }

  function readPlateauForm() {
    const read = (id) => {
      const node = plateauEl.querySelector('#' + id);
      return node ? node.value : '';
    };
    const asNum = (id) => Number(read(id));
    const bandLower = read('pl-band-lower').trim();
    const bandUpper = read('pl-band-upper').trim();
    const compare = plateauEl.querySelector('#pl-compare');
    return {
      mode: read('pl-mode') || 'dynamic',
      anchor_policy: read('pl-anchor') || 'fixed',
      k_start: asNum('pl-k-start'),
      k_end: asNum('pl-k-end'),
      k_step: asNum('pl-k-step'),
      max_positions: asNum('pl-max-positions'),
      plateau_window: asNum('pl-window'),
      history_days: asNum('pl-history'),
      band_lower: bandLower === '' ? null : Number(bandLower),
      band_upper: bandUpper === '' ? null : Number(bandUpper),
      spread_pct: asNum('pl-spread'),
      penetration_abs: asNum('pl-penetration'),
      slippage_pct: asNum('pl-slippage'),
      price_limit_pct: asNum('pl-price-limit'),
      stop_loss_pct: asNum('pl-stop-loss'),
      restart_cooldown_days: asNum('pl-cooldown'),
      min_loops: asNum('pl-min-loops'),
      open_loss_penalty: asNum('pl-open-loss'),
      holdout_ratio: asNum('pl-holdout') / 100,
      island_drop_ratio: asNum('pl-island'),
      front_run_offset_pct: asNum('pl-front-run'),
      compare_anchor_policies: !!(compare && compare.checked),
    };
  }

  function renderPlateauPanel() {
    if (!plateauEl) return;
    const code = state.result && state.lastPayload ? state.lastPayload.code : '';
    plateauEl.innerHTML = plateauSection({
      code,
      loading: state.plateau.loading,
      error: state.plateau.error,
      data: state.plateau.data,
      form: state.plateau.form,
    });
    routeMemory.restore();
    const button = plateauEl.querySelector('[data-action="plateau"]');
    if (button) {
      button.disabled = !code || state.plateau.loading;
      button.addEventListener('click', runPlateau);
    }
    if (state.plateau.data) {
      const output = plateauEl.querySelector('#plateau-output');
      if (output) {
        try {
          renderPlateau(state.plateau.data, output);
        } catch (error) {
          console.error('[grid] plateau render failed', error);
          output.innerHTML = '<div class="note">参数高原结果渲染失败：' + esc(error.message || String(error)) + '</div>';
        }
      }
    }
  }

  function renderResult() {
    if (!resultEl) return;
    if (state.resultError) {
      const status = state.resultError.status;
      const hint = status === 502 || status === 503
        ? '上游行情源暂时不可用（HTTP ' + status + '）。请稍后点击「重试」，或到「数据与任务」查看数据源状态。'
        : '';
      resultEl.innerHTML = stateError(state.resultError, 'analyze', '网格分析失败', hint);
      return;
    }
    if (state.resultLoading) {
      resultEl.innerHTML = sectionCard({ title: '分析中', body: stateLoading('正在获取行情并计算网格参数…', 'cards') });
      return;
    }
    if (!state.result) {
      resetResult();
      return;
    }
    try {
      resultEl.innerHTML = buildAnalysisView(state.result, state.lastPayload, state.resultMeta || {});
      renderBt5mPanel();
    } catch (error) {
      console.error('[grid] render failed', error);
      resultEl.innerHTML = stateError(error, 'analyze', '分析结果渲染失败');
    }
  }

  async function runAnalyze(payload) {
    const seq = ++state.seq;
    const hadBt5m = !!(state.bt5m.data || state.bt5m.payload);
    state.lastPayload = payload;
    state.resultLoading = true;
    state.resultError = null;
    state.result = null;
    state.plateau.data = null;
    state.plateau.error = null;
    state.bt5m.data = null;
    state.bt5m.error = null;
    state.bt5m.loading = false;
    state.bt5m.payload = null;
    state.bt5m.derivation = null;
    state.bt5m.stale = hadBt5m;
    state.bt5m.seq += 1;
    submitBtn.disabled = true;
    submitBtn.textContent = '分析中…';
    renderResult();
    renderPlateauPanel();
    try {
      const { data, meta } = await api.gridAnalyze(payload, { signal: ctx.signal });
      if (seq !== state.seq) return;
      state.result = isObj(data) ? data : {};
      state.resultMeta = meta;
      state.resultError = null;
      if (state.result.as_of) setGlobalDates({ market: state.result.as_of });
    } catch (error) {
      if (isAbortError(error) || seq !== state.seq) return;
      state.resultError = error;
    } finally {
      if (seq === state.seq) {
        state.resultLoading = false;
        submitBtn.disabled = false;
        submitBtn.textContent = '获取标的 & 分析';
        renderStockInfo();
        renderResult();
        renderPlateauPanel();
      }
    }
  }

  async function runPlateau() {
    if (!state.lastPayload) {
      toast('请先完成一次网格分析', 'warn');
      return;
    }
    const formValues = readPlateauForm();
    if (![formValues.k_start, formValues.k_end, formValues.k_step].every(isNum) || formValues.k_step <= 0) {
      toast('k 起点 / 终点 / 步长必须是有效数字', 'warn');
      return;
    }
    if (formValues.k_end <= formValues.k_start) {
      toast('k 终点必须大于 k 起点', 'warn');
      return;
    }
    if ((formValues.band_lower == null) !== (formValues.band_upper == null)) {
      toast('区间上下限必须同时填写或同时留空', 'warn');
      return;
    }
    const seq = ++state.plateauSeq;
    state.plateau.form = formValues;
    state.plateau.loading = true;
    state.plateau.error = null;
    state.plateau.data = null;
    renderPlateauPanel();
    try {
      const { data } = await api.gridPlateau({
        code: state.lastPayload.code,
        capital: state.lastPayload.capital,
        fee: state.lastPayload.fee_pct,
        min_fee: state.lastPayload.min_fee,
        ...formValues,
      }, { signal: ctx.signal });
      if (seq !== state.plateauSeq) return;
      state.plateau.data = isObj(data) ? data : {};
      state.plateau.error = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.plateauSeq) return;
      state.plateau.error = error;
    } finally {
      if (seq === state.plateauSeq) {
        state.plateau.loading = false;
        renderPlateauPanel();
      }
    }
  }

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const payload = readForm();
    const message = validate(payload);
    if (message) {
      toast(message, 'warn');
      return;
    }
    runAnalyze(payload);
  });

  form.addEventListener('input', updateBt5mFormNote);
  form.addEventListener('change', updateBt5mFormNote);

  function getSharedParams() {
    const current = readForm();
    return {
      code: current.code,
      fee: current.fee_pct,
      min_fee: current.min_fee,
      stamp_tax_pct: current.stamp_tax_pct,
      transfer_fee_pct: current.transfer_fee_pct,
      lower: current.lower,
      upper: current.upper,
      stop_loss_pct: current.stop_loss_pct,
    };
  }

  function ensureBacktestMounted() {
    if (!btWorkspace) return;
    const current = readForm();
    const syncCode = (current.code || safeCode || '').trim();
    if (!state.btMounted) {
      state.btMounted = mountBacktest(btWorkspace, {
        ...ctx,
        embedded: true,
        getSharedParams,
        params: { ...(ctx && ctx.params ? ctx.params : {}), ...(syncCode ? { code: syncCode } : {}) },
      });
    } else if (syncCode) {
      const btCodeInput = btWorkspace.querySelector('#bt-code, select[name="code"], input[name="code"]');
      if (btCodeInput && btCodeInput.value !== syncCode) {
        btCodeInput.value = syncCode;
        btCodeInput.dispatchEvent(new Event('change', { bubbles: true }));
      }
    }
  }

  function switchMode(mode) {
    const next = mode === '5m' ? '5m' : 'analysis';
    state.mode = next;
    root.querySelectorAll('.grid-mode-tab[data-grid-mode]').forEach((btn) => {
      const active = btn.getAttribute('data-grid-mode') === next;
      btn.classList.toggle('is-active', active);
      btn.setAttribute('aria-selected', active ? 'true' : 'false');
    });
    if (analysisPane) analysisPane.hidden = next !== 'analysis';
    if (btWorkspace) btWorkspace.hidden = next !== '5m';
    if (next === '5m') ensureBacktestMounted();
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const modeTab = target.closest('[data-grid-mode]');
    if (modeTab) {
      switchMode(modeTab.getAttribute('data-grid-mode'));
      return;
    }
    if (target.closest('[data-action="switch-5m"]')) {
      switchMode('5m');
      return;
    }
    if (target.closest('[data-action="bt5m-run"]')) {
      runBt5m();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'analyze' && state.lastPayload) runAnalyze(state.lastPayload);
      else if (key === 'plateau') runPlateau();
      else if (key === 'bt5m') runBt5m();
    }
  });

  resetResult();
  renderPlateauPanel();
  if (state.mode === '5m') {
    ensureBacktestMounted();
  }

  // #/grid?code=002541&autorun=1：自动填代码 + 自动分析一次；5 分钟回测与参数高原都需手动触发。
  if (autorunRequested) {
    if (!safeCode) {
      toast('链接缺少有效的 code 参数，请在表单里手动输入代码', 'warn');
    } else {
      const note = root.querySelector('#grid-autorun-note');
      if (note) {
        note.innerHTML = inlineNotice(
          '已从筛选页带入 <b>' + esc(safeCode) + '</b> 并自动执行一次网格分析。' +
          '页内「5分钟回测」与参数高原都需要手动点击，不会自动跑重任务。',
          'info',
        );
      }
      const payload = readForm();
      const message = validate(payload);
      if (message) toast(message, 'warn');
      else runAnalyze(payload);
    }
  }

  return {
    destroy() {
      routeMemory.destroy();
      if (state.btMounted && typeof state.btMounted.destroy === 'function') {
        state.btMounted.destroy();
        state.btMounted = null;
      }
      // 路由 signal 负责中止请求。
    },
  };
}
