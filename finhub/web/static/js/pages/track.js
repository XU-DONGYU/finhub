/**
 * #/track 主力追踪：ETF 申赎（日期/指数组、KPI、分组柱状图、L1/L2 信号、当日明细）
 * 与龙虎榜（日期、榜单类型、净买入排行、游资聚合）。
 * ETF 份额变化只反映一级市场申赎，无法识别投资者身份；金额为估算值。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, pct, ratioPct, signedRatioPct, money, sharesYi,
  dateFull, dateShort, text, uniqueBy, MISSING,
} from '../format.js';
import {
  tabs, chips, kpiCard, kpiGrid, sectionCard, stateLoading, stateEmpty, stateError,
  dataTable, badge, statusBadge, levelBadge, setGlobalDates, sourceFoot, toast, staleTag, inlineNotice,
} from '../ui.js';
import { groupBars } from '../charts.js';
import { memoryFor } from '../memory.js';

const BOARD_TYPES = [
  { key: 'all', label: '全部' },
  { key: 'org', label: '机构榜' },
  { key: 'hot_money', label: '游资榜' },
];

const RANGE_OPTIONS = [
  { key: 20, label: '近 20 日' },
  { key: 60, label: '近 60 日' },
  { key: 120, label: '近 120 日' },
];

function signedYi(value) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + (value / 1e8).toFixed(2);
}

function signedShares(value) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + sharesYi(value, 2);
}

function toneClass(value) {
  if (!isNum(value)) return '';
  return value > 0 ? 'is-up' : value < 0 ? 'is-down' : '';
}

function directionBadge(direction) {
  const key = String(direction || '').toLowerCase();
  if (key === 'in' || key === '申购' || key === 'net_in') return badge('净申购', 'up');
  if (key === 'out' || key === '赎回' || key === 'net_out') return badge('净赎回', 'down');
  return direction ? badge(direction, 'idle') : '';
}

function normalizeFlow(data) {
  const source = isObj(data) ? data : {};
  const dates = arr(source.dates).slice();
  if (source.date && !dates.includes(source.date)) dates.unshift(source.date);
  dates.sort((a, b) => String(b).localeCompare(String(a)));
  return {
    date: source.date || null,
    dates,
    items: arr(source.items),
    groups: arr(source.groups),
    total: obj(source.total),
    signals: arr(source.signals),
  };
}

function normalizeSeries(data) {
  const source = isObj(data) ? data : {};
  const dates = arr(source.dates);
  let groups = [];
  if (Array.isArray(source.groups)) {
    groups = source.groups.map((group) => ({
      group_id: group.group_id || group.id || group.code,
      name: group.name || group.group_id || '未命名组',
      net_flow: arr(group.net_flow || group.values),
      index_close: arr(group.index_close),
    }));
  } else if (isObj(source.groups)) {
    groups = Object.keys(source.groups).map((key) => {
      const group = source.groups[key] || {};
      return {
        group_id: key,
        name: group.name || key,
        net_flow: arr(group.net_flow || group.values),
        index_close: arr(group.index_close),
      };
    });
  }
  return { dates, groups };
}

function normalizeSignals(data) {
  if (Array.isArray(data)) return data;
  if (isObj(data)) return arr(data.items || data.signals);
  return [];
}

export function mount(root, ctx) {
  const store = memoryFor('track');
  const savedTab = store.text('tab', 'etf');
  const savedRange = store.number('etf-range', 60);
  const savedLevel = store.text('etf-level', 'all');
  const savedBoard = store.text('dt-board', 'all');
  const savedGroups = store.json('etf-groups', []);
  const state = {
    tab: savedTab === 'dragon' ? 'dragon' : 'etf',
    etf: {
      date: store.text('etf-date', '') || null,
      flow: null,
      series: null,
      signals: [],
      flowError: null,
      seriesError: null,
      signalsError: null,
      loading: { flow: true, series: true, signals: true },
      selectedGroups: new Set(Array.isArray(savedGroups) ? savedGroups.filter((key) => typeof key === 'string' && key) : []),
      range: RANGE_OPTIONS.some((item) => item.key === savedRange) ? savedRange : 60,
      level: ['all', 'L1', 'L2'].includes(savedLevel) ? savedLevel : 'all',
      seq: { flow: 0, series: 0, signals: 0 },
      lastLoaded: false,
    },
    dragon: {
      date: store.text('dt-date', '') || null,
      board: BOARD_TYPES.some((item) => item.key === savedBoard) ? savedBoard : 'all',
      data: null,
      loading: false,
      error: null,
      loaded: false,
      dates: [],
      seq: 0,
    },
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">主力追踪</h1>' +
    '  <p class="page-sub">ETF 一级市场申赎推断线索与龙虎榜资金流；所有信号都是基于公开数据的推断，不代表已确认的机构行为。</p></div>' +
    '</div>' +
    '<div id="track-tabs" class="page-tabs"></div>' +
    '<div id="track-panel"></div>';

  const tabsEl = root.querySelector('#track-tabs');
  const panelEl = root.querySelector('#track-panel');

  function renderTabs() {
    tabsEl.innerHTML = tabs([
      { key: 'etf', label: 'ETF 申赎' },
      { key: 'dragon', label: '龙虎榜' },
    ], state.tab, 'data-track-tab');
    tabsEl.querySelectorAll('[data-track-tab]').forEach((button) => {
      button.addEventListener('click', () => {
        const key = button.getAttribute('data-track-tab');
        if (key === state.tab) return;
        state.tab = key;
        store.save('tab', key);
        renderTabs();
        renderPanel();
      });
    });
  }

  function renderPanel() {
    if (state.tab === 'etf') renderEtfShell();
    else renderDragonShell();
  }

  /* ------------------------------------------------------------------ ETF */

  function etfShell() {
    return '<div class="track-grid">' +
      '<section class="card filter-card">' +
      '  <div class="filters">' +
      '    <div class="field"><label class="field-label" for="etf-date">交易日</label>' +
      '      <select id="etf-date" class="select" disabled><option>加载中…</option></select></div>' +
      '    <div class="field field-grow"><span class="field-label">指数组（多选，默认全部）</span>' +
      '      <div id="etf-groups" class="chips"><span class="muted">加载中…</span></div></div>' +
      '  </div>' +
      '</section>' +
      '<div id="etf-kpis"></div>' +
      '<div class="track-main">' +
      '  <div id="etf-chart"></div>' +
      '  <div id="etf-signals"></div>' +
      '</div>' +
      '<div id="etf-table"></div>' +
      '</div>';
  }

  function renderEtfShell() {
    panelEl.innerHTML = etfShell();
    renderEtfDateSelect();
    renderEtfGroups();
    renderEtfKpis();
    renderEtfChart();
    renderEtfSignals();
    renderEtfTable();
    if (!state.etf.lastLoaded) {
      state.etf.lastLoaded = true;
      loadEtfAll();
    }
  }

  function renderEtfDateSelect() {
    const select = root.querySelector('#etf-date');
    if (!select) return;
    const dates = (state.etf.flow && state.etf.flow.dates.length) ? state.etf.flow.dates : [];
    if (!dates.length) {
      select.innerHTML = '<option>' + (state.etf.loading.flow ? '加载中…' : '暂无交易日') + '</option>';
      select.disabled = true;
      return;
    }
    select.disabled = false;
    select.innerHTML = dates.map((date) => (
      '<option value="' + esc(date) + '"' + (date === state.etf.date ? ' selected' : '') + '>' + esc(dateFull(date)) + '</option>'
    )).join('');
    select.onchange = () => {
      state.etf.date = select.value;
      store.save('etf-date', state.etf.date);
      loadEtfFlow(select.value);
    };
  }

  function groupItems() {
    const flow = state.etf.flow;
    const groups = flow ? flow.groups : [];
    return groups.map((group) => ({
      key: group.group_id || group.id || group.code || group.name,
      label: group.name || group.group_id || '未命名组',
      title: isNum(group.amount_est) ? '估算净申赎 ' + signedYi(group.amount_est) + ' 亿元' : '',
      count: isNum(group.n) ? group.n : null,
    })).filter((group) => group.key);
  }

  function renderEtfGroups() {
    const el = root.querySelector('#etf-groups');
    if (!el) return;
    const items = groupItems();
    if (!items.length) {
      el.innerHTML = '<span class="muted">' + (state.etf.loading.flow ? '加载中…' : '暂无指数组') + '</span>';
      return;
    }
    const selected = state.etf.selectedGroups;
    el.innerHTML = chips(items, selected, 'data-group', { allLabel: '全部' });
    el.querySelectorAll('[data-group]').forEach((button) => {
      button.addEventListener('click', () => {
        const key = button.getAttribute('data-group');
        if (key === '__all') {
          state.etf.selectedGroups.clear();
        } else if (state.etf.selectedGroups.has(key)) {
          state.etf.selectedGroups.delete(key);
        } else {
          state.etf.selectedGroups.add(key);
        }
        store.save('etf-groups', JSON.stringify(Array.from(state.etf.selectedGroups)));
        renderEtfGroups();
        renderEtfKpis();
        renderEtfChart();
        renderEtfSignals();
        renderEtfTable();
      });
    });
  }

  function selectedGroupIds() {
    const ids = state.etf.selectedGroups;
    if (!ids.size) return null;
    return ids;
  }

  function flowGroups() {
    return state.etf.flow ? state.etf.flow.groups : [];
  }

  function visibleGroups() {
    const selected = selectedGroupIds();
    const groups = flowGroups();
    if (!selected) return groups;
    return groups.filter((group) => selected.has(group.group_id || group.id || group.code || group.name));
  }

  function visibleItems() {
    const flow = state.etf.flow;
    if (!flow) return [];
    const selected = selectedGroupIds();
    return flow.items.filter((item) => !selected || selected.has(item.group_id));
  }

  function allSignals() {
    const flowSignals = state.etf.flow ? state.etf.flow.signals : [];
    const apiSignals = state.etf.signals;
    const merged = uniqueBy([...apiSignals, ...flowSignals], (item) => {
      if (!isObj(item)) return '';
      return [item.date, item.level, item.group_id || '', item.code || '', item.text || ''].join('|');
    });
    return merged.filter(isObj);
  }

  function visibleSignals() {
    const selected = selectedGroupIds();
    const date = state.etf.date;
    let list = allSignals();
    if (date) {
      const dated = list.filter((item) => item.date);
      if (dated.length) list = dated.filter((item) => item.date === date);
    }
    if (selected) list = list.filter((item) => !item.group_id || selected.has(item.group_id));
    if (state.etf.level !== 'all') list = list.filter((item) => String(item.level).toUpperCase() === state.etf.level);
    return list.sort((a, b) => {
      if ((a.date || '') !== (b.date || '')) return String(b.date || '').localeCompare(String(a.date || ''));
      const levelRank = (item) => (String(item.level).toUpperCase() === 'L2' ? 0 : 1);
      if (levelRank(a) !== levelRank(b)) return levelRank(a) - levelRank(b);
      return (b.amount_est || 0) - (a.amount_est || 0);
    });
  }

  function etfKpiItems() {
    const flow = state.etf.flow;
    if (!flow) return [];
    const groups = visibleGroups();
    const items = visibleItems();
    const signals = visibleSignals();
    const amountSum = groups.reduce((sum, group) => sum + (isNum(group.amount_est) ? group.amount_est : 0), 0);
    const deltaSum = groups.reduce((sum, group) => sum + (isNum(group.delta_s) ? group.delta_s : 0), 0);
    const totalAmount = groups.length ? amountSum : (flow.total && isNum(flow.total.amount_est) ? flow.total.amount_est : null);
    const totalDelta = groups.length ? deltaSum : (flow.total && isNum(flow.total.delta_s) ? flow.total.delta_s : null);
    const l1 = signals.filter((item) => String(item.level).toUpperCase() === 'L1').length;
    const l2 = signals.filter((item) => String(item.level).toUpperCase() === 'L2').length;
    return [
      { label: '交易日', value: flow.date ? dateFull(flow.date) : '—' },
      {
        label: '估算净申赎',
        value: isNum(totalAmount) ? signedYi(totalAmount) : '—',
        unit: '亿元',
        tone: isNum(totalAmount) ? (totalAmount > 0 ? 'up' : totalAmount < 0 ? 'down' : '') : '',
        sub: groups.length ? '所选指数组合计' : '全市场合计',
      },
      {
        label: '份额变化',
        value: isNum(totalDelta) ? signedShares(totalDelta) : '—',
        unit: '亿份',
        tone: isNum(totalDelta) ? (totalDelta > 0 ? 'up' : totalDelta < 0 ? 'down' : '') : '',
      },
      { label: '覆盖 ETF', value: items.length, unit: '只', sub: groups.length ? '所选组内' : '全部指数组' },
      {
        label: 'L1 / L2 线索',
        value: l1 + ' / ' + l2,
        sub: signals.length ? '当前筛选下 ' + signals.length + ' 条' : '暂无推断线索',
      },
    ];
  }

  function renderEtfKpis() {
    const el = root.querySelector('#etf-kpis');
    if (!el) return;
    if (state.etf.flowError && !state.etf.flow) {
      el.innerHTML = sectionCard({ title: '汇总', body: stateError(state.etf.flowError, 'etf-flow', 'ETF 申赎数据加载失败') });
      return;
    }
    if (!state.etf.flow) {
      el.innerHTML = sectionCard({ title: '汇总', body: stateLoading('正在加载申赎数据…', 'cards') });
      return;
    }
    el.innerHTML = sectionCard({
      title: '汇总',
      subtitle: '估算净申赎 = 份额变化 × 当日单位净值；正值为净申购，负值为净赎回',
      body: (state.etf.flowError && state.etf.flow
        ? inlineNotice('最新交易日数据刷新失败，当前显示上次成功结果：' + esc(state.etf.flowError.message || ''), 'warn')
        : '') + kpiGrid(etfKpiItems()),
    });
  }

  function chartItems() {
    const flow = state.etf.flow;
    if (!flow) return [];
    const series = state.etf.series;
    const selected = selectedGroupIds();
    const groups = flowGroups().filter((group) => !selected || selected.has(group.group_id || group.id || group.code || group.name));
    const seriesUsable = !!(series && series.groups.length && series.dates.length &&
      (!state.etf.date || series.dates.includes(state.etf.date)));
    if (seriesUsable) {
      const take = Math.min(state.etf.range, series.dates.length);
      const end = series.dates.indexOf(state.etf.date);
      const finalEnd = end >= 0 ? end : series.dates.length - 1;
      const start = Math.max(0, finalEnd - take + 1);
      return groups.map((group) => {
        const gid = group.group_id || group.id || group.code;
        const seriesGroup = series.groups.find((item) => item.group_id === gid || item.name === group.name);
        let sum = 0;
        let valid = false;
        if (seriesGroup) {
          for (let i = start; i <= finalEnd; i += 1) {
            const value = seriesGroup.net_flow[i];
            if (isNum(value)) {
              sum += value;
              valid = true;
            }
          }
        }
        const value = valid ? sum / 1e8 : (isNum(group.amount_est) ? group.amount_est / 1e8 : null);
        return {
          label: group.name || gid,
          value,
          sub: isNum(group.n) ? group.n + ' 只' : '',
        };
      }).filter((item) => isNum(item.value));
    }
    return groups.map((group) => ({
      label: group.name || group.group_id,
      value: isNum(group.amount_est) ? group.amount_est / 1e8 : null,
      sub: isNum(group.n) ? group.n + ' 只' : '',
    })).filter((item) => isNum(item.value));
  }

  function renderEtfChart() {
    const el = root.querySelector('#etf-chart');
    if (!el) return;
    const rangeLabel = RANGE_OPTIONS.find((item) => item.key === state.etf.range)?.label || '近 60 日';
    const seriesDates = state.etf.series ? arr(state.etf.series.dates) : [];
    const dateInSeries = !state.etf.date || !seriesDates.length || seriesDates.includes(state.etf.date);
    const hasSeries = !!(state.etf.series && state.etf.series.groups.length && seriesDates.length && dateInSeries);
    const seriesNote = state.etf.loading.series && !hasSeries
      ? '历史序列加载中，柱状图暂用当日快照'
      : (state.etf.seriesError && state.etf.series
        ? '历史序列刷新失败，沿用上次数据'
        : (!hasSeries && state.etf.seriesError ? '历史序列加载失败，柱状图使用当日快照'
          : (!hasSeries && state.etf.series && !dateInSeries ? '所选交易日不在历史序列窗口内，柱状图使用当日快照' : '')));
    const chart = groupBars({ items: chartItems(), unit: '亿元' });
    const endLabel = state.etf.date ? '截至 ' + dateFull(state.etf.date) + ' 的' : '';
    el.innerHTML = sectionCard({
      title: '分组净申赎',
      subtitle: hasSeries
        ? endLabel + rangeLabel + '累计估算净申赎（按指数组）'
        : '当前交易日估算净申赎（按指数组）',
      actions: '<div class="segmented" id="etf-range-inline"></div>',
      body: (state.etf.seriesError && !state.etf.series
        ? stateError(state.etf.seriesError, 'etf-series', '历史序列加载失败') + chart.html
        : chart.html),
      foot: sourceFoot(state.etf.flowMeta || {}, seriesNote),
      className: 'track-chart-card',
    });
    const inline = el.querySelector('#etf-range-inline');
    if (inline) {
      inline.innerHTML = RANGE_OPTIONS.map((option) => (
        '<button type="button" class="seg-btn' + (option.key === state.etf.range ? ' is-active' : '') +
        '" data-range-inline="' + option.key + '">' + esc(option.label) + '</button>'
      )).join('');
      inline.querySelectorAll('[data-range-inline]').forEach((button) => {
        button.addEventListener('click', () => {
          state.etf.range = Number(button.getAttribute('data-range-inline')) || 60;
          store.save('etf-range', state.etf.range);
          renderEtfChart();
        });
      });
    }
  }

  function signalMetrics(signal) {
    const parts = [];
    if (isNum(signal.amount_est)) parts.push('估算 ' + signedYi(signal.amount_est) + ' 亿元');
    if (isNum(signal.delta_shares)) parts.push('份额 ' + signedShares(signal.delta_shares) + ' 亿份');
    if (isNum(signal.z)) parts.push('z ' + num(signal.z, 1));
    if (isNum(signal.r)) parts.push('r ' + signedRatioPct(signal.r, 2));
    return parts;
  }

  function renderEtfSignals() {
    const el = root.querySelector('#etf-signals');
    if (!el) return;
    const signals = visibleSignals();
    const levelFilter = '<div class="chips chips-sm" id="etf-level-filter">' +
      ['all', 'L1', 'L2'].map((level) => (
        '<button type="button" class="chip' + (state.etf.level === level ? ' is-active' : '') +
        '" data-level="' + level + '" aria-pressed="' + (state.etf.level === level ? 'true' : 'false') + '">' +
        (level === 'all' ? '全部' : level) + '</button>'
      )).join('') + '</div>';

    let body = '';
    if (state.etf.signalsError && !signals.length) {
      body = stateError(state.etf.signalsError, 'etf-signals', 'L1/L2 线索加载失败');
    } else if (!signals.length) {
      body = stateEmpty('当前筛选下没有推断线索', 'L1/L2 为弱推断，只说明份额出现异常变动，不代表确认的机构行为。');
    } else {
      body = '<div class="signal-list">' + signals.slice(0, 40).map((signal) => {
        const title = signal.group_name || signal.name || signal.code || signal.group_id || '未知标的';
        const code = signal.code && signal.name ? '<span class="mono">' + esc(signal.code) + '</span>' : '';
        const metrics = signalMetrics(signal);
        return '<article class="signal-item">' +
          '<div class="signal-head">' + levelBadge(signal.level) +
          '<span class="signal-title">' + esc(title) + '</span>' + code +
          '<span class="signal-date">' + esc(dateFull(signal.date)) + '</span>' +
          directionBadge(signal.direction) + '</div>' +
          (signal.text ? '<p class="signal-text">' + esc(signal.text) + '</p>' : '') +
          (metrics.length ? '<div class="signal-meta">' + metrics.map((item) => '<span>' + esc(item) + '</span>').join('') + '</div>' : '') +
          '</article>';
      }).join('') + '</div>';
    }
    el.innerHTML = sectionCard({
      title: 'L1 / L2 推断线索',
      subtitle: 'L1 弱推断 · L2 中推断 · 信号 ≠ 确定事实',
      actions: levelFilter,
      body: (state.etf.signalsError && signals.length
        ? inlineNotice('线索接口刷新失败，显示上次成功结果：' + esc(state.etf.signalsError.message || ''), 'warn')
        : '') + body,
      className: 'signal-card',
    });
    el.querySelectorAll('[data-level]').forEach((button) => {
      button.addEventListener('click', () => {
        state.etf.level = button.getAttribute('data-level') || 'all';
        store.save('etf-level', state.etf.level);
        renderEtfSignals();
      });
    });
  }

  function renderEtfTable() {
    const el = root.querySelector('#etf-table');
    if (!el) return;
    if (state.etf.flowError && !state.etf.flow) {
      el.innerHTML = sectionCard({ title: '当日明细', body: stateError(state.etf.flowError, 'etf-flow', '明细加载失败') });
      return;
    }
    if (!state.etf.flow) {
      el.innerHTML = sectionCard({ title: '当日明细', body: stateLoading('正在加载明细…', 'table') });
      return;
    }
    const items = visibleItems().slice().sort((a, b) => Math.abs(b.amount_est || 0) - Math.abs(a.amount_est || 0));
    const columns = [
      { key: 'code', label: '代码', render: (row) => '<span class="mono">' + esc(row.code) + '</span>' },
      { key: 'name', label: '名称', render: (row) => '<span class="name-cell">' + esc(row.name) +
        (row.manager ? '<small>' + esc(row.manager) + '</small>' : '') + '</span>' },
      { key: 'group', label: '指数组', render: (row) => esc((flowGroups().find((g) => (g.group_id || g.id) === row.group_id) || {}).name || row.group_id || MISSING) },
      { key: 'status', label: '状态', align: 'center', render: (row) => statusBadge(row.status) },
      { key: 'delta_s', label: '份额变化(亿份)', align: 'right', render: (row) => '<span class="' + toneClass(row.delta_s) + '">' + signedShares(row.delta_s) + '</span>' },
      { key: 'r', label: '份额变动率', align: 'right', render: (row) => '<span class="' + toneClass(row.r) + '">' + signedRatioPct(row.r, 2) + '</span>' },
      { key: 'amount_est', label: '估算净申赎(亿元)', align: 'right', render: (row) => '<span class="' + toneClass(row.amount_est) + '">' + signedYi(row.amount_est) + '</span>' },
      { key: 'z', label: '稳健 z', align: 'right', render: (row) => num(row.z, 1) },
      { key: 'p99', label: 'P99 基准', align: 'right', render: (row) => row.p99_basis === 'cold_start' ? '冷启动 2.7%' : (isNum(row.r_p99) ? ratioPct(row.r_p99, 2) : MISSING) },
      { key: 'signal', label: '信号', align: 'center', render: (row) => (
        row.signal || row.group_l2
          ? '<span class="signal-tags">' + (row.signal ? badge('L1', 'info') : '') + (row.group_l2 ? badge('L2组', 'warn') : '') + '</span>'
          : '<span class="muted">—</span>'
      ) },
    ];
    el.innerHTML = sectionCard({
      title: '当日明细',
      subtitle: '默认按估算净申赎绝对值降序；份额单位：亿份，金额单位：亿元',
      body: dataTable(columns, items, {
        emptyHtml: stateEmpty('当前筛选下没有 ETF 明细', '尝试切换指数组或交易日。'),
      }),
      foot: '<span>份额：交易所 T 日清算后口径；净值：第三方抓取。金额为估算值，非机构披露。</span>',
    });
  }

  async function loadEtfFlow(date) {
    const seq = ++state.etf.seq.flow;
    state.etf.loading.flow = true;
    state.etf.flowError = null;
    if (date) state.etf.date = date;
    if (!state.etf.flow) {
      renderEtfKpis();
      renderEtfTable();
    }
    try {
      const { data, meta } = await api.etfFlow(date ? { date } : {}, { signal: ctx.signal });
      if (seq !== state.etf.seq.flow) return;
      const flow = normalizeFlow(data);
      state.etf.flow = flow;
      // 恢复的指数组记忆只保留当前交易日仍存在的组，避免筛出空表。
      const validGroups = new Set(flow.groups.map((group) => group.group_id || group.id || group.code || group.name).filter(Boolean));
      if (state.etf.selectedGroups.size) {
        state.etf.selectedGroups = new Set(Array.from(state.etf.selectedGroups).filter((key) => validGroups.has(key)));
      }
      state.etf.flowMeta = meta;
      state.etf.date = flow.date || date || state.etf.date;
      if (flow.date) setGlobalDates({ track: flow.date });
      state.etf.flowError = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.etf.seq.flow) return;
      state.etf.flowError = error;
    } finally {
      if (seq === state.etf.seq.flow) {
        state.etf.loading.flow = false;
        renderEtfDateSelect();
        renderEtfGroups();
        renderEtfKpis();
        renderEtfChart();
        renderEtfSignals();
        renderEtfTable();
      }
    }
  }

  async function loadEtfSeries() {
    const seq = ++state.etf.seq.series;
    state.etf.loading.series = true;
    state.etf.seriesError = null;
    try {
      const { data, meta } = await api.etfSeries({ days: 120 }, { signal: ctx.signal });
      if (seq !== state.etf.seq.series) return;
      state.etf.series = normalizeSeries(data);
      state.etf.seriesMeta = meta;
      state.etf.seriesError = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.etf.seq.series) return;
      state.etf.seriesError = error;
    } finally {
      if (seq === state.etf.seq.series) {
        state.etf.loading.series = false;
        renderEtfChart();
      }
    }
  }

  async function loadEtfSignals() {
    const seq = ++state.etf.seq.signals;
    state.etf.loading.signals = true;
    state.etf.signalsError = null;
    try {
      const { data, meta } = await api.etfSignals({ limit: 60 }, { signal: ctx.signal });
      if (seq !== state.etf.seq.signals) return;
      state.etf.signals = normalizeSignals(data);
      state.etf.signalsMeta = meta;
      state.etf.signalsError = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.etf.seq.signals) return;
      state.etf.signalsError = error;
    } finally {
      if (seq === state.etf.seq.signals) {
        state.etf.loading.signals = false;
        renderEtfSignals();
      }
    }
  }

  async function loadEtfAll() {
    await Promise.allSettled([loadEtfFlow(state.etf.date), loadEtfSeries(), loadEtfSignals()]);
  }

  /* ------------------------------------------------------------------ 龙虎榜 */

  function dragonShell() {
    return '<div class="track-grid">' +
      '<section class="card filter-card">' +
      '  <div class="filters">' +
      '    <div class="field"><label class="field-label" for="dt-date">交易日</label>' +
      '      <select id="dt-date" class="select" disabled><option>加载中…</option></select></div>' +
      '    <div class="field"><span class="field-label">榜单类型</span><div id="dt-board" class="segmented"></div></div>' +
      '    <div class="field field-actions"><button type="button" class="btn" data-action="dt-refresh">刷新</button></div>' +
      '  </div>' +
      '</section>' +
      '<div id="dt-kpis"></div>' +
      '<div id="dt-rank"></div>' +
      '<div id="dt-hot"></div>' +
      '</div>';
  }

  function renderDragonShell() {
    panelEl.innerHTML = dragonShell();
    renderDragonBoard();
    renderDragonDate();
    renderDragonKpis();
    renderDragonRank();
    renderDragonHot();
    if (!state.dragon.loaded) loadDragon();
  }

  function renderDragonBoard() {
    const el = root.querySelector('#dt-board');
    if (!el) return;
    el.innerHTML = BOARD_TYPES.map((board) => (
      '<button type="button" class="seg-btn' + (board.key === state.dragon.board ? ' is-active' : '') +
      '" data-board="' + board.key + '" aria-pressed="' + (board.key === state.dragon.board ? 'true' : 'false') + '">' +
      esc(board.label) + '</button>'
    )).join('');
    el.querySelectorAll('[data-board]').forEach((button) => {
      button.addEventListener('click', () => {
        state.dragon.board = button.getAttribute('data-board');
        store.save('dt-board', state.dragon.board);
        renderDragonBoard();
        loadDragon(state.dragon.date);
      });
    });
  }

  function renderDragonDate() {
    const select = root.querySelector('#dt-date');
    if (!select) return;
    const dates = (state.dragon.dates && state.dragon.dates.length)
      ? state.dragon.dates.slice()
      : arr(state.dragon.data && state.dragon.data.dates);
    if (state.dragon.date && !dates.includes(state.dragon.date)) dates.unshift(state.dragon.date);
    if (!dates.length) {
      select.innerHTML = '<option>' + (state.dragon.loading ? '加载中…' : '暂无交易日') + '</option>';
      select.disabled = true;
      return;
    }
    select.disabled = false;
    select.innerHTML = dates.map((date) => (
      '<option value="' + esc(date) + '"' + (date === state.dragon.date ? ' selected' : '') + '>' + esc(dateFull(date)) + '</option>'
    )).join('');
    select.onchange = () => {
      store.save('dt-date', select.value);
      loadDragon(select.value);
    };
  }

  function dragonKpiItems() {
    const data = state.dragon.data;
    if (!data) return [];
    const items = arr(data.items);
    const netSum = items.reduce((sum, item) => sum + (isNum(item.net_value) ? item.net_value : 0), 0);
    const orgSum = items.reduce((sum, item) => sum + (isNum(item.org_net_value) ? item.org_net_value : 0), 0);
    const hotSum = items.reduce((sum, item) => sum + (isNum(item.hot_money_net_value) ? item.hot_money_net_value : 0), 0);
    return [
      { label: '交易日', value: data.trade_date ? dateFull(data.trade_date) : '—' },
      { label: '榜单类型', value: (BOARD_TYPES.find((board) => board.key === data.board_type) || {}).label || data.board_type || '—' },
      { label: '上榜记录', value: isNum(data.count) ? data.count : items.length, unit: '条' },
      { label: '去重股票', value: isNum(data.stock_count) ? data.stock_count : '—', unit: '只' },
      {
        label: '净买入合计',
        value: isNum(netSum) ? signedYi(netSum) : '—',
        unit: '亿元',
        tone: netSum > 0 ? 'up' : netSum < 0 ? 'down' : '',
      },
      {
        label: '机构 / 游资净买',
        value: (isNum(orgSum) ? signedYi(orgSum) : '—') + ' / ' + (isNum(hotSum) ? signedYi(hotSum) : '—'),
        unit: '亿元',
      },
    ];
  }

  function renderDragonKpis() {
    const el = root.querySelector('#dt-kpis');
    if (!el) return;
    if (state.dragon.error && !state.dragon.data) {
      el.innerHTML = sectionCard({ title: '汇总', body: stateError(state.dragon.error, 'dragon', '龙虎榜加载失败') });
      return;
    }
    if (!state.dragon.data) {
      el.innerHTML = sectionCard({ title: '汇总', body: stateLoading('正在加载龙虎榜…', 'cards') });
      return;
    }
    el.innerHTML = sectionCard({ title: '汇总', subtitle: state.dragon.data.board_type === 'hot_money' ? '游资榜聚合口径' : '净买入与机构/游资参与度', body: kpiGrid(dragonKpiItems()) });
  }

  function dragonColumns() {
    return [
      { key: 'rank', label: '#', align: 'right', render: (row, index) => String(index + 1) },
      { key: 'code', label: '代码', render: (row) => '<span class="mono">' + esc(row.ticker || row.code || row.thscode || '') + '</span>' },
      { key: 'name', label: '名称', render: (row) => '<span class="name-cell">' + esc(row.name || '—') + '</span>' },
      { key: 'change', label: '涨跌幅', align: 'right', render: (row) => '<span class="' + toneClass(row.change) + '">' + signedRatioPct(row.change, 2) + '</span>' },
      { key: 'net_value', label: '净买入(亿元)', align: 'right', render: (row) => '<span class="' + toneClass(row.net_value) + '">' + signedYi(row.net_value) + '</span>' },
      { key: 'net_rate', label: '净买占比', align: 'right', render: (row) => ratioPct(row.net_rate, 2) },
      { key: 'buy_value', label: '买入额(亿元)', align: 'right', render: (row) => isNum(row.buy_value) ? (row.buy_value / 1e8).toFixed(2) : MISSING },
      { key: 'sell_value', label: '卖出额(亿元)', align: 'right', render: (row) => isNum(row.sell_value) ? (row.sell_value / 1e8).toFixed(2) : MISSING },
      { key: 'org_net', label: '机构净买(亿元)', align: 'right', render: (row) => '<span class="' + toneClass(row.org_net_value) + '">' + signedYi(row.org_net_value) + '</span>' },
      { key: 'hot_net', label: '游资净买(亿元)', align: 'right', render: (row) => '<span class="' + toneClass(row.hot_money_net_value) + '">' + signedYi(row.hot_money_net_value) + '</span>' },
      { key: 'reason', label: '上榜原因', render: (row) => '<span class="reason-cell" title="' + esc(row.limit_reason || '') + '">' +
        esc(row.limit_reason || MISSING) + (isNum(row.range_days) ? ' <small>' + (row.range_days === 1 ? '当日榜' : row.range_days + '日榜') + '</small>' : '') + '</span>' },
    ];
  }

  function renderDragonRank() {
    const el = root.querySelector('#dt-rank');
    if (!el) return;
    if (state.dragon.error && !state.dragon.data) {
      el.innerHTML = sectionCard({ title: '净买入排行', body: stateError(state.dragon.error, 'dragon', '龙虎榜加载失败') });
      return;
    }
    if (!state.dragon.data) {
      el.innerHTML = sectionCard({ title: '净买入排行', body: stateLoading('正在加载排行榜…', 'table') });
      return;
    }
    const items = arr(state.dragon.data.items).slice().sort((a, b) => (b.net_value || 0) - (a.net_value || 0));
    el.innerHTML = sectionCard({
      title: '净买入排行',
      subtitle: '按龙虎榜净买入金额降序；单位：亿元',
      body: dataTable(dragonColumns(), items, {
        emptyHtml: stateEmpty('当前榜单没有记录', '该交易日或榜单类型暂无数据。'),
      }),
      foot: '<span>来源：第三方龙虎榜接口；机构与游资标签以上游口径为准，可能存在归属误差。</span>',
    });
  }

  function hotRows(rows) {
    const list = arr(rows).slice(0, 8);
    if (!list.length) return '<p class="muted">无关联个股明细。</p>';
    return '<div class="hot-rows">' + list.map((row) => (
      '<div class="hot-row"><span class="hot-row-name">' + esc(row.name || row.ticker || row.code || '—') + '</span>' +
      '<span class="mono muted">' + esc(row.ticker || row.code || '') + '</span>' +
      '<span class="' + toneClass(row.net_value) + '">' + signedYi(row.net_value) + ' 亿</span></div>'
    )).join('') + '</div>';
  }

  function renderDragonHot() {
    const el = root.querySelector('#dt-hot');
    if (!el) return;
    if (state.dragon.error && !state.dragon.data) {
      el.innerHTML = '';
      return;
    }
    if (!state.dragon.data) {
      el.innerHTML = sectionCard({ title: '游资聚合', body: stateLoading('正在加载游资聚合…', 'lines') });
      return;
    }
    const items = arr(state.dragon.data.hot_money_items);
    if (!items.length) {
      el.innerHTML = sectionCard({
        title: '游资聚合',
        subtitle: '仅游资榜提供聚合视角',
        body: stateEmpty(
          state.dragon.board === 'hot_money' ? '当前交易日暂无游资聚合' : '切换到「游资榜」查看游资聚合',
          '游资聚合按营业部/游资名称合并其当日上榜个股净买入。',
        ),
      });
      return;
    }
    const sorted = items.slice().sort((a, b) => (b.buying || 0) - (a.buying || 0));
    el.innerHTML = sectionCard({
      title: '游资聚合',
      subtitle: '同一游资关联个股合并净买入，按金额降序',
      body: '<div class="hot-grid">' + sorted.map((item) => (
        '<details class="hot-card">' +
        '<summary><span class="hot-name">' + esc(item.name || '未知游资') + '</span>' +
        '<span class="' + toneClass(item.buying) + '">' + signedYi(item.buying) + ' 亿元</span>' +
        '<span class="muted">' + arr(item.rows).length + ' 只</span></summary>' +
        hotRows(item.rows) + '</details>'
      )).join('') + '</div>',
      foot: '<span>游资归属为上游数据口径，仅作线索参考。</span>',
    });
  }

  async function loadDragon(date) {
    const seq = ++state.dragon.seq;
    state.dragon.loading = true;
    state.dragon.error = null;
    if (date) state.dragon.date = date;
    renderDragonKpis();
    renderDragonRank();
    if (!state.dragon.data) renderDragonHot();
    try {
      const { data, meta } = await api.dragonTiger({
        date: state.dragon.date || null,
        board_type: state.dragon.board,
      }, { signal: ctx.signal });
      if (seq !== state.dragon.seq) return;
      const response = isObj(data) ? data : {};
      state.dragon.data = response;
      state.dragon.meta = meta;
      state.dragon.date = response.trade_date || state.dragon.date;
      state.dragon.dates = arr(response.dates);
      state.dragon.error = null;
      state.dragon.loaded = true;
      if (response.trade_date) setGlobalDates({ track: response.trade_date });
    } catch (error) {
      if (isAbortError(error) || seq !== state.dragon.seq) return;
      state.dragon.error = error;
    } finally {
      if (seq === state.dragon.seq) {
        state.dragon.loading = false;
        renderDragonDate();
        renderDragonKpis();
        renderDragonRank();
        renderDragonHot();
      }
    }
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'etf-flow') loadEtfFlow(state.etf.date);
      else if (key === 'etf-series') loadEtfSeries();
      else if (key === 'etf-signals') loadEtfSignals();
      else if (key === 'dragon') loadDragon(state.dragon.date);
      return;
    }
    if (target.closest('[data-action="dt-refresh"]')) loadDragon(state.dragon.date);
  });

  renderTabs();
  renderPanel();

  return { destroy() { /* 路由 signal 负责中止请求 */ } };
}
