/**
 * #/track 主力追踪：统一主力驾驶舱。
 * 定义四大主力（国家队/中央汇金系、银行/险资/社保、机构席位、活跃游资），
 * 结合每日 ETF 一级市场申赎（含大盘下跌日逆势放量识别）与龙虎榜机构/游资席位，
 * 提供四大主力卡片联动、累计趋势与沪深300叠加图、异动线索流及标的明细下钻。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, int, ratioPct, signedRatioPct, sharesYi, dateFull, MISSING,
} from '../format.js';
import {
  sectionCard, stateLoading, stateEmpty, stateError, dataTable, badge, setGlobalDates, sourceFoot,
  inlineNotice,
} from '../ui.js';
import { mainForceTrendChart } from '../charts.js';
import { memoryFor } from '../memory.js';

const RANGE_OPTIONS = [
  { key: 20, label: '近 20 日' },
  { key: 60, label: '近 60 日' },
  { key: 120, label: '近 120 日' },
];

const DETAIL_TABS = [
  { key: 'etf', label: 'ETF 申赎归因' },
  { key: 'dragon', label: '龙虎榜席位' },
];

const SYNC_EMPTY_HINT = '当前数据库还没有 ETF 份额或龙虎榜同步记录。请前往「数据与任务」（#/ops）执行「主力追踪同步 / 全量同步」，或在命令行运行 python -m finhub.cli sync track 后刷新。';

function signedYi(value) {
  if (!isNum(value)) return MISSING;
  return (value > 0 ? '+' : '') + (value / 1e8).toFixed(2);
}

function toneClass(value) {
  if (!isNum(value)) return '';
  return value > 0 ? 'is-up' : value < 0 ? 'is-down' : '';
}

function directionBadge(direction) {
  const key = String(direction || '').toLowerCase();
  if (key === 'in') return badge('净流入', 'up');
  if (key === 'out') return badge('净流出', 'down');
  return badge('持平', 'idle');
}

function statusTone(tag) {
  if (!tag) return 'idle';
  if (tag.includes('护盘') || tag.includes('净买') || tag.includes('积极') || tag.includes('活跃') || tag.includes('流入') || tag.includes('申购')) {
    return 'up';
  }
  if (tag.includes('流出') || tag.includes('赎回') || tag.includes('净卖') || tag.includes('减仓') || tag.includes('撤离')) {
    return 'down';
  }
  return 'idle';
}

export function mount(root, ctx) {
  const store = memoryFor('track');
  const savedRange = store.number('tf-range', 60);
  const savedDetailTab = store.text('tf-detail-tab', 'etf');

  const state = {
    date: store.text('tf-date', '') || null,
    days: RANGE_OPTIONS.some((item) => item.key === savedRange) ? savedRange : 60,
    selectedForce: store.text('tf-force', 'all') || 'all',
    showBenchmark: store.text('tf-bench', '1') !== '0',
    showMethodology: store.text('tf-method', '0') === '1',
    detailTab: DETAIL_TABS.some((item) => item.key === savedDetailTab) ? savedDetailTab : 'etf',
    search: '',
    data: null,
    loading: true,
    error: null,
    seq: 0,
  };

  root.innerHTML =
    '<div id="tf-methodology"></div>' +
    '<section class="card filter-card tf-toolbar-card">' +
    '  <div class="tf-toolbar">' +
    '    <div class="tf-toolbar-left">' +
    '      <div class="field"><label class="field-label" for="tf-date">交易日</label>' +
    '        <select id="tf-date" class="select select-compact" disabled><option>加载中…</option></select></div>' +
    '      <div class="field"><span class="field-label">趋势窗口</span><div id="tf-ranges" class="segmented"></div></div>' +
    '      <div class="field"><span class="field-label">指数参照</span>' +
    '        <button type="button" class="chip" id="tf-bench-btn" data-action="toggle-bench">叠加沪深300</button></div>' +
    '    </div>' +
    '    <div class="tf-toolbar-right">' +
    '      <span id="tf-filter-status"></span>' +
    '      <button type="button" class="btn btn-sm" id="tf-method-btn" data-action="toggle-method"></button>' +
    '    </div>' +
    '  </div>' +
    '</section>' +
    '<div id="tf-forces"></div>' +
    '<div class="tf-workspace">' +
    '  <div id="tf-trend" class="tf-slot"></div>' +
    '  <div id="tf-clues" class="tf-slot"></div>' +
    '</div>' +
    '<div id="tf-details"></div>';

  const dateSelect = root.querySelector('#tf-date');
  const rangesEl = root.querySelector('#tf-ranges');
  const benchBtn = root.querySelector('#tf-bench-btn');
  const methodBtn = root.querySelector('#tf-method-btn');
  const filterStatusEl = root.querySelector('#tf-filter-status');

  function activeForceDef() {
    const defs = arr(state.data && state.data.definitions);
    return defs.find((d) => d.id === state.selectedForce) || null;
  }

  /** 空库尚未同步与真正的接口异常是两种状态，不能都渲染成红色错误态。 */
  function notSynced() {
    if (!state.data) return false;
    if (state.data.has_sync === false || state.data.has_data === false) return true;
    // 兼容旧后端：既无日期也无主力汇总时同样按未同步处理。
    return !arr(state.data.dates).length && !arr(state.data.forces).length;
  }

  // 语义别名：四个区块统一用「空态」概念，避免与接口异常混淆。
  function isEmptyMainForce() {
    return notSynced();
  }

  function syncEmptyState() {
    return stateEmpty(
      '尚未同步主力追踪数据',
      SYNC_EMPTY_HINT,
      [
        { label: '前往数据与任务', action: 'goto-ops', kind: 'primary' },
        { label: '重新加载', action: 'retry' },
      ],
    );
  }

  // 单源同步状态由后端 sources 显式给出；旧响应没有该字段时不做缺失判断。
  function sourceFlags() {
    const raw = isObj(state.data && state.data.sources) ? state.data.sources : null;
    if (!raw) return null;
    return { etf: raw.etf !== false, dragon: raw.dragon !== false };
  }

  function missingSourceLabel() {
    const flags = sourceFlags();
    if (!flags || !state.data || notSynced()) return '';
    const missing = [];
    if (!flags.etf) missing.push('ETF 份额');
    if (!flags.dragon) missing.push('龙虎榜');
    return missing.join('、');
  }

  function sourceNotice() {
    const missing = missingSourceLabel();
    if (!missing) return '';
    return inlineNotice(
      '当前仅同步了部分数据源：<b>' + esc(missing) + '</b> 尚未同步，相关主力卡片与明细可能为空，请前往「数据与任务」（#/ops）补齐同步。',
      'warn',
    );
  }

  // 仅依赖单一数据源的主力：缺失时显示未同步，而不是把 0 当成真实净流向。
  function forceSourceMissing(forceId) {
    const flags = sourceFlags();
    if (!flags) return false;
    if (forceId === 'national_team' || forceId === 'bank_insurer') return !flags.etf;
    if (forceId === 'hot_money') return !flags.dragon;
    return false;
  }

  function renderToolbar() {
    if (methodBtn) {
      methodBtn.textContent = state.showMethodology ? '收起主力定义' : '主力定义与追踪方法';
      methodBtn.classList.toggle('is-active', state.showMethodology);
    }

    if (dateSelect) {
      const dates = arr(state.data && state.data.dates);
      if (!dates.length) {
        dateSelect.innerHTML = '<option>' + (state.loading ? '加载中…' : '暂无交易日') + '</option>';
        dateSelect.disabled = true;
      } else {
        dateSelect.disabled = false;
        dateSelect.innerHTML = dates.map((d) => (
          '<option value="' + esc(d) + '"' + (d === state.data.date ? ' selected' : '') + '>' + esc(dateFull(d)) + '</option>'
        )).join('');
      }
    }

    if (rangesEl) {
      rangesEl.innerHTML = RANGE_OPTIONS.map((opt) => (
        '<button type="button" class="seg-btn' + (opt.key === state.days ? ' is-active' : '') +
        '" data-range="' + opt.key + '">' + esc(opt.label) + '</button>'
      )).join('');
    }

    if (benchBtn) {
      benchBtn.classList.toggle('is-active', state.showBenchmark);
      benchBtn.setAttribute('aria-pressed', state.showBenchmark ? 'true' : 'false');
      benchBtn.textContent = state.showBenchmark ? '✓ 叠加沪深300' : '叠加沪深300';
    }

    if (filterStatusEl) {
      const def = activeForceDef();
      if (notSynced()) {
        filterStatusEl.innerHTML = '<span class="muted tf-active-hint">尚未同步主力追踪数据，请先前往「数据与任务」执行「主力追踪同步」</span>';
      } else if (def) {
        filterStatusEl.innerHTML =
          '<span class="tf-active-pill">当前筛选：<b style="color:' + esc(def.color) + '">' + esc(def.short_name) + '</b></span>' +
          '<button type="button" class="btn btn-sm" data-action="reset-force">查看全部主力</button>';
      } else {
        filterStatusEl.innerHTML = '<span class="muted tf-active-hint">点击下方主力卡片可联动筛选图表与明细</span>';
      }
    }
  }

  function renderMethodology() {
    const el = root.querySelector('#tf-methodology');
    if (!el) return;
    if (!state.showMethodology) {
      el.innerHTML = '';
      return;
    }
    const defs = arr(state.data && state.data.definitions);
    if (!defs.length) {
      el.innerHTML = '';
      return;
    }
    const cardsHtml = '<div class="tf-method-grid">' + defs.map((d) => (
      '<div class="tf-method-item" style="--force-color:' + esc(d.color) + '">' +
      '  <div class="tf-method-head">' +
      '    <b class="tf-method-title">' + esc(d.name) + '</b>' +
      '    <span class="badge badge-idle">' + esc(d.badge) + '</span>' +
      '  </div>' +
      '  <div class="tf-method-inst"><b>代表机构：</b>' + esc(d.institutions) + '</div>' +
      '  <div class="tf-method-desc"><b>追踪方法：</b>' + esc(d.method) + '</div>' +
      '</div>'
    )).join('') + '</div>';

    el.innerHTML = sectionCard({
      title: '主力定义与公开数据归因方法',
      subtitle: '注：公开日频数据无法直接穿透持有人账户，以下分类为基于资金属性与交易行为的量化归因估算。',
      body: cardsHtml,
      className: 'tf-method-card',
    });
  }

  function renderForces() {
    const el = root.querySelector('#tf-forces');
    if (!el) return;
    if (isEmptyMainForce()) {
      el.innerHTML = sectionCard({ title: '四大主力动向总览', body: syncEmptyState() });
      return;
    }
    if (state.error && !state.data) {
      el.innerHTML = sectionCard({ title: '四大主力动向总览', body: stateError(state.error, 'main-force', '主力数据加载失败') });
      return;
    }
    if (state.loading && !state.data) {
      el.innerHTML = sectionCard({ title: '四大主力动向总览', body: stateLoading('正在归因主力资金流…', 'cards') });
      return;
    }
    const forces = arr(state.data && state.data.forces);
    if (!forces.length) {
      el.innerHTML = sectionCard({ title: '四大主力动向总览', body: stateEmpty('暂无主力追踪数据', '请先同步 ETF 份额或龙虎榜数据。') });
      return;
    }

    const cardsHtml = '<div class="tf-force-grid">' + forces.map((f) => {
      const selected = state.selectedForce === f.id;
      const sourceMissing = forceSourceMissing(f.id);
      const netCls = sourceMissing ? '' : toneClass(f.net_amount);
      const p5Cls = sourceMissing ? '' : toneClass(f.prev_5d_amount);
      const breakdownParts = [];
      if (f.id !== 'hot_money') breakdownParts.push('ETF ' + signedYi(f.etf_amount) + '亿');
      if (f.id === 'institution' || f.id === 'hot_money') breakdownParts.push('龙虎榜 ' + signedYi(f.dt_amount) + '亿');
      const statusBadge = sourceMissing
        ? badge('数据源未同步', 'warn')
        : badge(f.status_tag || '平稳', statusTone(f.status_tag));
      const netValue = sourceMissing ? MISSING : esc(signedYi(f.net_amount));
      const prevValue = sourceMissing ? MISSING : esc(signedYi(f.prev_5d_amount));
      const foot = sourceMissing
        ? '<span>需同步 ' + esc(missingSourceLabel()) + ' 后展示</span><span>—</span>'
        : '<span>' + esc(breakdownParts.join(' · ')) + '</span><span>活跃 ' + int(f.active_count || 0) + ' 标的</span>';
      return (
        '<button type="button" class="tf-force-card' + (selected ? ' is-selected' : '') +
        '" data-force="' + esc(f.id) + '" style="--force-color:' + esc(f.color) + '" aria-pressed="' + (selected ? 'true' : 'false') + '">' +
        '  <div class="tf-force-top">' +
        '    <div>' +
        '      <div class="tf-force-name">' + esc(f.name) + '</div>' +
        '      <div class="tf-force-inst">' + esc(f.institutions) + '</div>' +
        '    </div>' +
        statusBadge +
        '  </div>' +
        '  <div class="tf-force-mid">' +
        '    <div class="tf-force-val mono ' + netCls + '">' + netValue + '<span>亿元</span></div>' +
        '    <div class="tf-force-5d">近5日 <b class="mono ' + p5Cls + '">' + prevValue + '亿</b></div>' +
        '  </div>' +
        '  <div class="tf-force-foot">' + foot + '</div>' +
        '</button>'
      );
    }).join('') + '</div>';

    el.innerHTML = sourceNotice() + cardsHtml;
  }

  function renderTrend() {
    const el = root.querySelector('#tf-trend');
    if (!el) return;
    if (isEmptyMainForce()) {
      el.innerHTML = sectionCard({ title: '主力资金趋势', body: syncEmptyState() });
      return;
    }
    if (state.error && !state.data) {
      el.innerHTML = sectionCard({ title: '主力资金趋势', body: stateError(state.error, 'main-force', '趋势加载失败') });
      return;
    }
    if (state.loading && !state.data) {
      el.innerHTML = sectionCard({ title: '主力资金趋势', body: stateLoading('正在加载趋势图…', 'chart') });
      return;
    }
    const def = activeForceDef();
    if (def && forceSourceMissing(def.id)) {
      el.innerHTML = sectionCard({
        title: `${def.short_name} · 资金流向趋势`,
        body: stateEmpty('该主力数据源尚未同步', '请前往「数据与任务」（#/ops）补齐同步后刷新，避免把缺失数据误读为 0。'),
      });
      return;
    }
    const series = isObj(state.data && state.data.series) ? state.data.series : {};
    const chart = mainForceTrendChart({
      dates: arr(series.dates),
      forces: isObj(series.forces) ? series.forces : {},
      benchmark: isObj(series.benchmark) ? series.benchmark : null,
      definitions: arr(state.data && state.data.definitions),
      selectedForce: state.selectedForce,
      showBenchmark: state.showBenchmark,
    });
    el.innerHTML = sectionCard({
      title: def ? `${def.short_name} · 资金流向趋势` : '四大主力资金流向趋势',
      subtitle: def
        ? `近 ${state.days} 个交易日累计曲线与每日净流向柱`
        : `近 ${state.days} 个交易日窗口累计净流入对比（亿元）`,
      body: sourceNotice() + chart.html,
      foot: state.data && state.data.date ? sourceFoot({ as_of: state.data.date, source: 'etf_flow+fuyao' }) : '',
    });
  }

  function renderClues() {
    const el = root.querySelector('#tf-clues');
    if (!el) return;
    if (isEmptyMainForce()) {
      el.innerHTML = sectionCard({ title: '主力异动线索流', body: syncEmptyState() });
      return;
    }
    if (state.loading && !state.data) {
      el.innerHTML = sectionCard({ title: '主力异动线索流', body: stateLoading('正在整理异动线索…', 'list') });
      return;
    }
    if (state.error && !state.data) {
      el.innerHTML = sectionCard({ title: '主力异动线索流', body: stateError(state.error, 'main-force', '线索加载失败') });
      return;
    }
    const allClues = arr(state.data && state.data.clues);
    const filtered = state.selectedForce === 'all'
      ? allClues
      : allClues.filter((c) => c.force_id === state.selectedForce);
    const items = filtered.slice(0, 12);
    const def = activeForceDef();

    const missing = missingSourceLabel();
    const body = items.length
      ? '<div class="tf-clue-list">' + items.map((c) => (
        '<div class="tf-clue-item">' +
        '  <div class="tf-clue-head">' +
        '    <span class="tf-clue-force">' + esc(c.force_name || '') + '</span>' +
        '    <span class="badge badge-idle">' + esc(c.level || '线索') + '</span>' +
        '    <b class="tf-clue-title">' + esc(c.title || '') + '</b>' +
        '    <span class="tf-clue-right">' +
        '      <span class="muted mono">' + esc(dateFull(c.date)) + '</span>' +
        directionBadge(c.direction) +
        '    </span>' +
        '  </div>' +
        '  <p class="tf-clue-text">' + esc(c.text || '') + '</p>' +
        (arr(c.tags).length
          ? '<div class="tf-clue-tags">' + arr(c.tags).map((t) => '<span class="tag">' + esc(t) + '</span>').join('') + '</div>'
          : '') +
        '</div>'
      )).join('') + '</div>'
      : (missing
        ? stateEmpty('部分数据源尚未同步', `当前仅同步了部分数据源（${missing} 尚未同步），暂无可展示的异动线索。请前往 #/ops 补齐同步。`)
        : stateEmpty('当前筛选下暂无异动线索', '可点击“查看全部主力”或切换其他交易日。'));

    el.innerHTML = sectionCard({
      title: def ? `${def.short_name} · 异动线索` : '主力异动线索流',
      subtitle: `共 ${filtered.length} 条（融合 ETF 异常申赎与龙虎榜大额席位）`,
      body: sourceNotice() + body,
    });
  }

  function renderDetails() {
    const el = root.querySelector('#tf-details');
    if (!el) return;
    if (isEmptyMainForce()) {
      el.innerHTML = sectionCard({ title: '标的明细下钻', body: syncEmptyState() });
      return;
    }
    if (state.loading && !state.data) {
      el.innerHTML = sectionCard({ title: '标的明细下钻', body: stateLoading('正在加载明细…', 'table') });
      return;
    }
    if (state.error && !state.data) {
      el.innerHTML = sectionCard({ title: '标的明细下钻', body: stateError(state.error, 'main-force', '明细加载失败') });
      return;
    }
    if (!state.data) {
      el.innerHTML = '';
      return;
    }

    const kw = state.search.trim().toLowerCase();
    const tabsHtml = '<div class="chips">' + DETAIL_TABS.map((t) => (
      '<button type="button" class="chip' + (t.key === state.detailTab ? ' is-active' : '') +
      '" data-detail-tab="' + t.key + '">' + esc(t.label) + '</button>'
    )).join('') + '</div>';

    const searchHtml = '<div class="tf-detail-controls">' + tabsHtml +
      '<input type="search" id="tf-search" class="input input-sm" placeholder="搜索代码或名称…" value="' + esc(state.search) + '" /></div>';

    let tableHtml = '';
    let count = 0;
    const flags = sourceFlags();

    if (state.detailTab === 'etf') {
      let rows = arr(state.data.etf_items).slice();
      if (state.selectedForce !== 'all') {
        rows = rows.filter((r) => r.force_id === state.selectedForce);
      }
      if (kw) {
        rows = rows.filter((r) => String(r.code || '').toLowerCase().includes(kw) || String(r.name || '').toLowerCase().includes(kw));
      }
      rows.sort((a, b) => Math.abs(b.amount_est || 0) - Math.abs(a.amount_est || 0));
      count = rows.length;
      const columns = [
        { key: 'code', label: '代码', render: (r) => '<span class="mono">' + esc(r.code) + '</span>' },
        { key: 'name', label: 'ETF 名称', render: (r) => '<span class="name-cell">' + esc(r.name) + '</span>' },
        { key: 'group_name', label: '指数组', render: (r) => esc(r.group_name || r.group_id) },
        {
          key: 'force_name',
          label: '归因主力',
          render: (r) => badge(r.force_name || '—', r.force_id === 'national_team' ? 'up' : 'idle') +
            (r.force_reason ? ' <span class="muted tf-reason-tag">' + esc(r.force_reason) + '</span>' : ''),
        },
        {
          key: 'amount_est',
          label: '估算净申赎(亿)',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.amount_est) + '">' + esc(signedYi(r.amount_est)) + '</span>',
        },
        {
          key: 'delta_s',
          label: '份额变化(亿份)',
          align: 'right',
          render: (r) => '<span class="mono">' + (isNum(r.delta_s) ? (r.delta_s > 0 ? '+' : '') + sharesYi(r.delta_s, 2) : MISSING) + '</span>',
        },
        {
          key: 'r',
          label: '份额变动率',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.r) + '">' + esc(signedRatioPct(r.r, 2)) + '</span>',
        },
        {
          key: 'z',
          label: 'z-score',
          align: 'right',
          render: (r) => '<span class="mono">' + (isNum(r.z) ? r.z.toFixed(1) : MISSING) + '</span>',
        },
      ];
      tableHtml = dataTable(columns, rows, {
        emptyHtml: flags && !flags.etf
          ? stateEmpty('ETF 份额数据源尚未同步', '请前往 #/ops 执行「主力追踪同步 / 全量同步」后刷新。')
          : stateEmpty('没有符合条件的 ETF 记录', '尝试清空搜索词或切换主力筛选。'),
      });
    } else {
      let rows = arr(state.data.dragon_items).slice();
      if (state.selectedForce === 'institution' || state.selectedForce === 'hot_money') {
        rows = rows.filter((r) => arr(r.force_ids).includes(state.selectedForce));
      } else if (state.selectedForce === 'national_team' || state.selectedForce === 'bank_insurer') {
        rows = [];
      }
      if (kw) {
        rows = rows.filter((r) => String(r.code || '').toLowerCase().includes(kw) || String(r.name || '').toLowerCase().includes(kw));
      }
      rows.sort((a, b) => Math.abs(b.net_buy || 0) - Math.abs(a.net_buy || 0));
      count = rows.length;
      const columns = [
        { key: 'code', label: '代码', render: (r) => '<span class="mono">' + esc(r.code) + '</span>' },
        { key: 'name', label: '名称', render: (r) => '<span class="name-cell">' + esc(r.name) + '</span>' },
        {
          key: 'change_pct',
          label: '涨跌幅',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.change_pct) + '">' + (isNum(r.change_pct) ? (r.change_pct > 0 ? '+' : '') + r.change_pct.toFixed(2) + '%' : MISSING) + '</span>',
        },
        {
          key: 'net_buy',
          label: '龙虎榜净买(亿)',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.net_buy) + '">' + esc(signedYi(r.net_buy)) + '</span>',
        },
        {
          key: 'org_net_buy',
          label: '机构席位(亿)',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.org_net_buy) + '">' + esc(signedYi(r.org_net_buy)) + '</span>',
        },
        {
          key: 'hot_money_net_buy',
          label: '游资席位(亿)',
          align: 'right',
          render: (r) => '<span class="mono ' + toneClass(r.hot_money_net_buy) + '">' + esc(signedYi(r.hot_money_net_buy)) + '</span>',
        },
        {
          key: 'reason',
          label: '上榜原因',
          render: (r) => '<span class="muted">' + esc(r.reason || MISSING) + '</span>',
        },
      ];
      tableHtml = dataTable(columns, rows.slice(0, 60), {
        emptyHtml: flags && !flags.dragon
          ? stateEmpty('龙虎榜数据源尚未同步', '请前往 #/ops 执行「龙虎榜同步 / 全量同步」后刷新。')
          : stateEmpty(
            state.selectedForce === 'national_team' || state.selectedForce === 'bank_insurer'
              ? '国家队与银行/险资主要通过宽基 ETF 追踪，龙虎榜席位对应机构与游资。'
              : '没有符合条件的龙虎榜记录',
            '可切换至“ETF 申赎归因”标签或点击“查看全部主力”。',
          ),
      });
    }

    el.innerHTML = sectionCard({
      title: '标的明细下钻',
      subtitle: `当前展示 ${count} 条记录（按资金规模绝对值降序）`,
      actions: searchHtml,
      body: sourceNotice() + tableHtml,
    });

    const searchInput = el.querySelector('#tf-search');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        state.search = searchInput.value;
        const pos = searchInput.selectionStart;
        renderDetails();
        const nextInput = root.querySelector('#tf-search');
        if (nextInput) {
          nextInput.focus();
          if (pos != null) nextInput.setSelectionRange(pos, pos);
        }
      });
    }
  }

  function renderAll() {
    renderToolbar();
    renderMethodology();
    renderForces();
    renderTrend();
    renderClues();
    renderDetails();
  }

  async function loadMainForce() {
    const seq = ++state.seq;
    state.loading = true;
    state.error = null;
    if (!state.data) renderAll();
    try {
      const params = { days: state.days };
      if (state.date) params.date = state.date;
      const { data } = await api.trackMainForce(params, { signal: ctx.signal });
      if (seq !== state.seq) return;
      state.data = isObj(data) ? data : null;
      if (state.data && state.data.date) {
        state.date = state.data.date;
        setGlobalDates({ track: state.data.date });
      }
      state.error = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.seq) return;
      state.error = error;
    } finally {
      if (seq === state.seq) {
        state.loading = false;
        renderAll();
      }
    }
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;

    if (target.closest('[data-action="goto-ops"]')) {
      location.hash = '#/ops';
      return;
    }

    if (target.closest('[data-action="retry"]')) {
      loadMainForce();
      return;
    }

    const forceCard = target.closest('[data-force]');
    if (forceCard) {
      const fid = forceCard.getAttribute('data-force');
      state.selectedForce = state.selectedForce === fid ? 'all' : fid;
      store.save('tf-force', state.selectedForce);
      renderToolbar();
      renderForces();
      renderTrend();
      renderClues();
      renderDetails();
      return;
    }

    const rangeBtn = target.closest('[data-range]');
    if (rangeBtn) {
      const next = Number(rangeBtn.getAttribute('data-range'));
      if (!Number.isFinite(next) || next === state.days) return;
      state.days = next;
      store.save('tf-range', next);
      loadMainForce();
      return;
    }

    const tabBtn = target.closest('[data-detail-tab]');
    if (tabBtn) {
      const key = tabBtn.getAttribute('data-detail-tab');
      if (key && key !== state.detailTab) {
        state.detailTab = key;
        store.save('tf-detail-tab', key);
        renderDetails();
      }
      return;
    }

    if (target.closest('[data-action="toggle-bench"]')) {
      state.showBenchmark = !state.showBenchmark;
      store.save('tf-bench', state.showBenchmark ? '1' : '0');
      renderToolbar();
      renderTrend();
      return;
    }

    if (target.closest('[data-action="toggle-method"]')) {
      state.showMethodology = !state.showMethodology;
      store.save('tf-method', state.showMethodology ? '1' : '0');
      renderToolbar();
      renderMethodology();
      return;
    }

    if (target.closest('[data-action="reset-force"]')) {
      state.selectedForce = 'all';
      store.save('tf-force', 'all');
      renderToolbar();
      renderForces();
      renderTrend();
      renderClues();
      renderDetails();
      return;
    }

    if (target.closest('[data-retry]')) {
      loadMainForce();
    }
  });

  if (dateSelect) {
    dateSelect.addEventListener('change', () => {
      state.date = dateSelect.value || null;
      if (state.date) store.save('tf-date', state.date);
      loadMainForce();
    });
  }

  renderAll();
  loadMainForce();

  return { destroy() {} };
}
