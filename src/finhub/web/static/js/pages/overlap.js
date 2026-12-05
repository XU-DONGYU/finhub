/**
 * #/overlap ETF 重叠：以图形化重叠矩阵为核心的主从分栏视图，
 * 右侧展示 A/B 紧凑对比（核心指标、数量/权重双向覆盖、集合比例条、结论），
 * 底部提供成分板块/行业分布图表与可折叠搜索查股明细。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, int, ratioPct, dateFull,
} from '../format.js';
import {
  sectionCard, stateLoading, stateEmpty, stateError, dataTable, pager, badge,
  setGlobalDates, sourceFoot, inlineNotice, INDEX_NAMES,
} from '../ui.js';
import { heatmap, overlapSetBar, boardCompareChart, industryCompareChart } from '../charts.js';
import { memoryFor } from '../memory.js';

const MODES = [
  { key: 'smin', label: 'Σmin 权重', unit: '权重' },
  { key: 'count', label: '数量口径', unit: '覆盖率' },
  { key: 'jac', label: 'Jaccard', unit: '相似度' },
];

const BELONGS = [
  { key: 'both', label: '交集' },
  { key: 'a', label: '仅 A' },
  { key: 'b', label: '仅 B' },
  { key: 'all', label: '全部' },
];

const SYNC_EMPTY_HINT =
  '当前数据库还没有指数月末权重同步记录。请前往「数据与任务」（#/ops）执行「ETF 重叠同步」，' +
  '或在命令行运行 python -m finhub.cli sync overlap 后点击「重新加载」。';

const FALLBACK_CODES = [
  { code: '000016', name: '上证50' },
  { code: '000300', name: '沪深300' },
  { code: '000510', name: '中证A500' },
  { code: '930050', name: '中证A50' },
  { code: '000905', name: '中证500' },
  { code: '000852', name: '中证1000' },
  { code: '932000', name: '中证2000' },
  { code: '000688', name: '科创50' },
  { code: '399006', name: '创业板指' },
  { code: '000922', name: '中证红利' },
  { code: '000932', name: '中证消费' },
  { code: '000933', name: '中证医药' },
  { code: 'H30184', name: '全指半导' },
  { code: '930997', name: '新能源车' },
  { code: '399986', name: '中证银行' },
  { code: '399975', name: '证券公司' },
];

function codeName(code) {
  return INDEX_NAMES[code] || code;
}

function normalizeIndices(data) {
  if (!isObj(data)) return { has_sync: null, weight_date: null, dates: [], indices: [] };
  const list = arr(data.indices).map((item) => {
    if (typeof item === 'string') return { code: item, name: codeName(item) };
    return {
      code: item.code || item.index_code || '',
      name: item.name || codeName(item.code || ''),
      in_matrix: item.in_matrix !== false,
    };
  }).filter((item) => item.code);
  const dates = arr(data.dates).filter(Boolean);
  if (!dates.length && data.weight_date) dates.push(data.weight_date);
  // has_sync 由后端显式给出；旧响应没有该字段时保留 null，交由日期兜底判定。
  const hasSync = data.has_sync === true ? true : (data.has_sync === false ? false : null);
  return {
    has_sync: hasSync,
    weight_date: data.weight_date || dates[0] || null,
    dates,
    indices: list,
  };
}

function normalizeMatrix(data) {
  const source = isObj(data) ? data : {};
  const codes = arr(source.codes).map((item) => {
    if (typeof item === 'string') return { code: item, name: codeName(item) };
    return { code: item.code || item.index_code || '', name: item.name || codeName(item.code || '') };
  }).filter((item) => item.code);
  const values = arr(source.values || source[modeKey(source)] || source.matrix);
  return { weight_date: source.weight_date || null, mode: source.mode || null, codes, values };
}

function modeKey(source) {
  if (!isObj(source)) return 'smin';
  if (Array.isArray(source.smin)) return 'smin';
  if (Array.isArray(source.count)) return 'count';
  if (Array.isArray(source.jac)) return 'jac';
  return 'smin';
}

function pairMetrics(pair) {
  const source = isObj(pair) ? pair : {};
  const metrics = isObj(source.metrics) ? source.metrics : {};
  const get = (key) => (isNum(metrics[key]) ? metrics[key] : (isNum(source[key]) ? source[key] : null));
  return {
    status: source.status || 'unknown',
    inter: get('inter'),
    onlyA: get('only_a'),
    onlyB: get('only_b'),
    covAB: get('cov_a_b'),
    covBA: get('cov_b_a'),
    jaccard: get('jaccard'),
    sigmaMin: get('sigma_min'),
    cwAB: get('cw_a_b'),
    cwBA: get('cw_b_a'),
    suppressed: source.suppressed || metrics.suppressed || null,
    narrative: source.narrative || '',
    indDist: arr(source.ind_dist || metrics.ind_dist),
    boardDist: arr(source.board_dist),
  };
}

function modeLabel(mode) {
  return MODES.find((item) => item.key === mode) || MODES[0];
}

function covBarRow(label, ratio, tone) {
  const valid = isNum(ratio);
  const w = valid ? Math.max(0, Math.min(100, ratio * 100)) : 0;
  return (
    '<div class="ov-cov-item">' +
    '  <div class="ov-cov-head">' +
    '    <span class="ov-cov-label">' + esc(label) + '</span>' +
    '    <b class="ov-cov-val mono">' + (valid ? ratioPct(ratio, 1) : '—') + '</b>' +
    '  </div>' +
    '  <div class="ov-cov-track">' +
    '    <div class="ov-cov-fill ' + tone + '" style="width:' + w.toFixed(1) + '%"></div>' +
    '  </div>' +
    '</div>'
  );
}

export function mount(root, ctx) {
  const store = memoryFor('overlap');
  const savedMode = store.text('mode', 'smin');
  const savedBelong = store.text('belong', 'both');
  const state = {
    indices: [],
    dates: [],
    weightDate: null,
    indicesError: null,
    indicesLoading: true,
    indicesReady: false,
    hasSync: null,
    a: store.text('a', '000300'),
    b: store.text('b', '000510'),
    mode: MODES.some((item) => item.key === savedMode) ? savedMode : 'smin',
    breakdownTab: 'board',
    matrix: null,
    matrixError: null,
    matrixLoading: true,
    matrixSeq: 0,
    pair: null,
    pairError: null,
    pairLoading: true,
    pairSeq: 0,
    members: {
      expanded: false,
      belong: BELONGS.some((item) => item.key === savedBelong) ? savedBelong : 'both',
      q: '',
      page: 1,
      pageSize: 15,
      data: null,
      error: null,
      loading: false,
      seq: 0,
    },
  };

  let searchTimer = null;

  root.innerHTML =
    '<div class="ov-workspace">' +
    '  <div id="ov-matrix" class="ov-slot"></div>' +
    '  <div id="ov-detail" class="ov-slot"></div>' +
    '</div>' +
    '<div id="ov-breakdown"></div>' +
    '<div id="ov-members"></div>';

  function modesHtml() {
    return '<span id="ov-modes" class="ov-title-modes">' + MODES.map((mode) => (
      '<button type="button" class="ov-title-mode' + (mode.key === state.mode ? ' is-active' : '') +
      '" data-mode="' + mode.key + '" aria-pressed="' + (mode.key === state.mode ? 'true' : 'false') + '">' +
      esc(mode.label) + '</button>'
    )).join('') + '</span>';
  }

  function weightDateFoot() {
    if (state.dates.length > 1) {
      return '<label class="ov-date-inline">权重日期 <select id="ov-date" class="select select-compact">' +
        state.dates.map((d) => (
          '<option value="' + esc(d) + '"' + (d === state.weightDate ? ' selected' : '') + '>' + esc(dateFull(d)) + '</option>'
        )).join('') + '</select></label>';
    }
    return state.weightDate ? '权重日期 ' + esc(dateFull(state.weightDate)) : '';
  }

  /**
   * 空库尚未同步与真正的接口异常是两种状态，不能都渲染成红色错误态。
   * 只有 /overlap/indices 成功返回后，才信任 has_sync / dates 的空态语义。
   */
  function notSynced() {
    if (!state.indicesReady || state.indicesError) return false;
    if (state.hasSync === true) return false;
    if (state.hasSync === false) return true;
    // 兼容旧后端（无 has_sync 字段）：既无物化日期也无权重日期时按未同步处理。
    return !state.dates.length && !state.weightDate;
  }

  function syncEmptyState() {
    return stateEmpty('尚未同步指数重叠数据', SYNC_EMPTY_HINT, [
      { label: '前往数据与任务', action: 'goto-ops', kind: 'primary' },
      { label: '重新加载', action: 'reload-overlap' },
    ]);
  }

  function renderControls() {
    renderMatrix();
  }

  function renderMatrix() {
    const el = root.querySelector('#ov-matrix');
    if (!el) return;
    const titleHtml = '<span>重叠矩阵</span>' + modesHtml();
    if (state.matrixError && !state.matrix) {
      el.innerHTML = sectionCard({ title: titleHtml, className: 'ov-matrix-card', body: stateError(state.matrixError, 'matrix', '矩阵加载失败') });
      return;
    }
    if (state.matrixLoading && !state.matrix) {
      el.innerHTML = sectionCard({ title: titleHtml, className: 'ov-matrix-card', body: stateLoading('正在加载矩阵…', 'chart') });
      return;
    }
    if (notSynced()) {
      el.innerHTML = sectionCard({ title: titleHtml, className: 'ov-matrix-card', body: syncEmptyState() });
      return;
    }
    if (!state.matrix || !state.matrix.codes.length) {
      el.innerHTML = sectionCard({ title: titleHtml, className: 'ov-matrix-card', body: stateEmpty('暂无矩阵数据', '同步指数月末权重后生成。') });
      return;
    }
    const codes = state.matrix.codes;
    const aIndex = codes.findIndex((item) => item.code === state.a);
    const bIndex = codes.findIndex((item) => item.code === state.b);
    const chart = heatmap({
      xLabels: codes.map((item) => item.name || item.code),
      yLabels: codes.map((item) => item.name || item.code),
      cells: state.matrix.values,
      valueFormat: (value) => (isNum(value) ? ratioPct(value, 0) : '—'),
      ariaLabel: '指数重叠矩阵',
      minValue: 0,
      maxValue: 1,
      colorScale: 'rank',
      cellAttrs: (xi, yi, value) => {
        const xCode = codes[xi] ? codes[xi].code : '';
        const yCode = codes[yi] ? codes[yi].code : '';
        const selected = (xi === aIndex && yi === bIndex) || (xi === bIndex && yi === aIndex);
        return ' data-pair-a="' + esc(yCode) + '" data-pair-b="' + esc(xCode) + '"' +
          (selected ? ' data-selected="1"' : '') +
          (xi === yi ? ' data-self="1"' : '') +
          (isNum(value) ? '' : ' data-empty="1"');
      },
    });
    el.innerHTML = sectionCard({
      title: titleHtml,
      subtitle: '点击任意非对角线单元格切换 A / B（' + codes.length + ' 只样本指数）',
      className: 'ov-matrix-card',
      body: chart.html,
      foot: weightDateFoot(),
    });
    el.querySelectorAll('[data-pair-a]').forEach((node) => {
      node.addEventListener('click', () => {
        const a = node.getAttribute('data-pair-a');
        const b = node.getAttribute('data-pair-b');
        if (!a || !b || a === b) return;
        state.a = a;
        state.b = b;
        store.save('a', state.a);
        store.save('b', state.b);
        state.pair = null;
        renderControls();
        renderMatrix();
        renderDetail();
        renderBreakdown();
        loadPair();
        resetMembers();
      });
    });

    const svg = el.querySelector('.heatmap-chart svg');
    if (svg) {
      const clearCrossHover = () => {
        svg.querySelectorAll('.is-cross-hover, .is-cell-hover, .is-axis-hover').forEach((n) => {
          n.classList.remove('is-cross-hover', 'is-cell-hover', 'is-axis-hover');
        });
      };
      let lastKey = '';
      svg.addEventListener('mouseover', (event) => {
        const cell = event.target instanceof Element ? event.target.closest('.heat-cell[data-row][data-col]') : null;
        if (!cell) return;
        const r = cell.getAttribute('data-row');
        const c = cell.getAttribute('data-col');
        const key = `${r}|${c}`;
        if (key === lastKey) return;
        lastKey = key;
        clearCrossHover();
        svg.querySelectorAll(`.heat-cell[data-row="${r}"], .heat-cell[data-col="${c}"]`).forEach((n) => {
          n.classList.add('is-cross-hover');
        });
        cell.classList.add('is-cell-hover');
        const xAxis = svg.querySelector(`.heat-axis-text[data-axis-col="${c}"]`);
        const yAxis = svg.querySelector(`.heat-axis-text[data-axis-row="${r}"]`);
        if (xAxis) xAxis.classList.add('is-axis-hover');
        if (yAxis) yAxis.classList.add('is-axis-hover');
      });
      svg.addEventListener('mouseleave', () => {
        lastKey = '';
        clearCrossHover();
      });
    }
  }

  function renderDetail() {
    const el = root.querySelector('#ov-detail');
    if (!el) return;
    const nameA = codeName(state.a);
    const nameB = codeName(state.b);
    const title = `${nameA} vs ${nameB}`;
    const sub = `${state.a} / ${state.b}`;

    if (state.pairError && !state.pair) {
      el.innerHTML = sectionCard({ title, subtitle: sub, body: stateError(state.pairError, 'pair', '重叠对比加载失败') });
      return;
    }
    if (state.pairLoading && !state.pair) {
      el.innerHTML = sectionCard({ title, subtitle: sub, body: stateLoading('正在计算重叠…', 'cards') });
      return;
    }
    if (notSynced()) {
      el.innerHTML = sectionCard({ title, subtitle: sub, body: syncEmptyState() });
      return;
    }
    if (!state.pair) {
      el.innerHTML = sectionCard({ title, subtitle: sub, body: stateEmpty('暂无重叠数据', '请先同步指数月末权重。') });
      return;
    }

    const m = pairMetrics(state.pair);
    const unionCount = (isNum(m.inter) && isNum(m.onlyA) && isNum(m.onlyB))
      ? (m.inter + m.onlyA + m.onlyB)
      : null;

    const kpisHtml =
      '<div class="ov-detail-kpis">' +
      '  <div class="ov-kpi' + (state.mode === 'smin' ? ' is-active' : '') + '">' +
      '    <span class="ov-kpi-label">Σmin 权重重叠</span>' +
      '    <b class="ov-kpi-val mono">' + (m.sigmaMin == null ? '—' : ratioPct(m.sigmaMin, 1)) + '</b>' +
      '    <span class="ov-kpi-sub">逐股权重取小合计</span>' +
      '  </div>' +
      '  <div class="ov-kpi' + (state.mode === 'count' ? ' is-active' : '') + '">' +
      '    <span class="ov-kpi-label">交集成分</span>' +
      '    <b class="ov-kpi-val mono">' + (m.inter == null ? '—' : int(m.inter) + ' 只') + '</b>' +
      '    <span class="ov-kpi-sub">' + (unionCount == null ? '共同持有' : '并集 ' + int(unionCount) + ' 只') + '</span>' +
      '  </div>' +
      '  <div class="ov-kpi' + (state.mode === 'jac' ? ' is-active' : '') + '">' +
      '    <span class="ov-kpi-label">Jaccard 相似度</span>' +
      '    <b class="ov-kpi-val mono">' + (m.jaccard == null ? '—' : ratioPct(m.jaccard, 1)) + '</b>' +
      '    <span class="ov-kpi-sub">交集 / 并集</span>' +
      '  </div>' +
      '</div>';

    const covHtml =
      '<div class="ov-cov-section">' +
      '  <div class="ov-cov-group">' +
      '    <div class="ov-cov-group-title">数量覆盖率（共同股数 / 各自成分数）</div>' +
      covBarRow(`${nameA} 被覆盖`, m.covAB, 'is-a') +
      covBarRow(`${nameB} 被覆盖`, m.covBA, 'is-b') +
      '  </div>' +
      '  <div class="ov-cov-group">' +
      '    <div class="ov-cov-group-title">权重覆盖率 C<sub>w</sub>（共同股在各自指数中的权重占比）</div>' +
      covBarRow(`占 ${nameA} 权重`, m.cwAB, 'is-a') +
      covBarRow(`占 ${nameB} 权重`, m.cwBA, 'is-b') +
      '  </div>' +
      '</div>';

    const setBar = overlapSetBar({
      aName: nameA,
      bName: nameB,
      onlyA: m.onlyA,
      inter: m.inter,
      onlyB: m.onlyB,
    });

    const narrativeHtml = m.narrative
      ? '<p class="ov-detail-narrative">' + esc(m.narrative) + '</p>'
      : '';
    const suppressHtml = m.suppressed
      ? inlineNotice('小样本抑制：' + esc(m.suppressed), 'warn')
      : '';

    const swapBtn = '<button type="button" class="btn btn-sm" data-action="swap" title="交换 A / B">⇄ 交换</button>';
    el.innerHTML = sectionCard({
      title,
      subtitle: sub + (state.pair.status && state.pair.status !== 'ok' ? ' · ' + state.pair.status : ''),
      actions: swapBtn,
      body: kpisHtml + covHtml + setBar.html + narrativeHtml + suppressHtml,
      foot: state.weightDate ? sourceFoot({ as_of: state.weightDate }) : '',
    });
  }

  function renderBreakdown() {
    const el = root.querySelector('#ov-breakdown');
    if (!el) return;
    if (state.pairLoading && !state.pair) {
      el.innerHTML = sectionCard({ title: '成分结构分布', body: stateLoading('正在统计成分分布…', 'chart') });
      return;
    }
    if (!state.pair) {
      el.innerHTML = '';
      return;
    }
    const m = pairMetrics(state.pair);
    const hasBoard = m.boardDist.length > 0;
    const hasInd = m.indDist.length > 0;
    if (!hasBoard && !hasInd) {
      el.innerHTML = '';
      return;
    }
    if (state.breakdownTab === 'ind' && !hasInd) state.breakdownTab = 'board';
    if (state.breakdownTab === 'board' && !hasBoard && hasInd) state.breakdownTab = 'ind';

    const nameA = codeName(state.a);
    const nameB = codeName(state.b);
    const actions = (hasBoard && hasInd)
      ? '<div class="chips">' +
        '<button type="button" class="chip' + (state.breakdownTab === 'board' ? ' is-active' : '') + '" data-bview="board">板块分布</button>' +
        '<button type="button" class="chip' + (state.breakdownTab === 'ind' ? ' is-active' : '') + '" data-bview="ind">行业权重</button>' +
        '</div>'
      : '';

    const chart = state.breakdownTab === 'ind'
      ? industryCompareChart({ items: m.indDist, aName: nameA, bName: nameB })
      : boardCompareChart({ items: m.boardDist, aName: nameA, bName: nameB });

    el.innerHTML = sectionCard({
      title: state.breakdownTab === 'ind' ? '行业权重分布对比' : '成分板块分布对比',
      subtitle: state.breakdownTab === 'ind'
        ? `${nameA} 与 ${nameB} 各行业权重占比`
        : `${nameA} 与 ${nameB} 在各交易板块的仅 A / 交集 / 仅 B 数量分布`,
      actions,
      body: chart.html,
    });
  }

  function renderMembers() {
    const el = root.querySelector('#ov-members');
    if (!el) return;
    const members = state.members;
    const m = state.pair ? pairMetrics(state.pair) : null;
    const summaryText = m && isNum(m.inter)
      ? `交集 ${int(m.inter)} 只 · 仅 A ${int(m.onlyA)} 只 · 仅 B ${int(m.onlyB)} 只`
      : '仅展示代码、名称与是否属于 A/B，逐股权重不对外返回';

    const toggleBtn = '<button type="button" class="btn btn-sm" data-action="toggle-members">' +
      (members.expanded ? '收起明细' : '展开查股明细') + '</button>';

    if (!members.expanded) {
      el.innerHTML = sectionCard({
        title: '成分明细',
        subtitle: summaryText,
        actions: toggleBtn,
        body: '',
        className: 'ov-members-collapsed',
      });
      return;
    }

    const controlsHtml =
      '<div class="ov-members-bar">' +
      '  <div class="chips" id="ov-member-tabs">' + BELONGS.map((item) => (
        '<button type="button" class="chip' + (item.key === members.belong ? ' is-active' : '') +
        '" data-belong="' + item.key + '" aria-pressed="' + (item.key === members.belong ? 'true' : 'false') + '">' +
        esc(item.label) + '</button>'
      )).join('') + '</div>' +
      '  <div class="ov-members-search">' +
      '    <input type="search" id="ov-member-search" class="input input-sm" placeholder="搜索代码或名称…" value="' + esc(members.q) + '" />' +
      '  </div>' +
      '</div>';

    let body = controlsHtml;
    if (members.error) {
      body += stateError(members.error, 'members', '成分明细加载失败');
    } else if (members.loading && !members.data) {
      body += stateLoading('正在加载成分明细…', 'table');
    } else if (!members.data) {
      body += stateEmpty('暂无成分明细');
    } else {
      const columns = [
        { key: 'code', label: '代码', render: (row) => '<span class="mono">' + esc(row.code || row.ticker || '') + '</span>' },
        { key: 'name', label: '名称', render: (row) => '<span class="name-cell">' + esc(row.name || row.n || '—') + '</span>' },
        { key: 'in_a', label: '在 A', align: 'center', render: (row) => (row.in_a == null ? '—' : row.in_a ? badge('是', 'good') : '<span class="muted">否</span>') },
        { key: 'in_b', label: '在 B', align: 'center', render: (row) => (row.in_b == null ? '—' : row.in_b ? badge('是', 'good') : '<span class="muted">否</span>') },
      ];
      body += dataTable(columns, arr(members.data.items), {
        emptyHtml: stateEmpty('没有匹配的成分股', members.q ? '尝试清空搜索关键词或切换分类。' : '尝试切换交集 / 仅 A / 仅 B。'),
      }) + pager({
        page: members.data.page || members.page,
        totalPages: members.data.total_pages,
        total: members.data.total,
        pageSize: members.data.page_size || members.pageSize,
        unit: '只',
      });
    }

    el.innerHTML = sectionCard({
      title: '成分明细',
      subtitle: members.data
        ? '共 ' + int(members.data.total) + ' 只 · 权重口径 ' + (state.weightDate ? dateFull(state.weightDate) : '—')
        : summaryText,
      actions: toggleBtn,
      body,
      foot: members.data ? sourceFoot({ as_of: state.weightDate }) : '',
    });

    const searchInput = el.querySelector('#ov-member-search');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        const val = searchInput.value;
        if (searchTimer) clearTimeout(searchTimer);
        searchTimer = setTimeout(() => {
          members.q = val.trim();
          members.page = 1;
          loadMembers();
        }, 240);
      });
    }

    el.querySelectorAll('[data-belong]').forEach((button) => {
      button.addEventListener('click', () => {
        const belong = button.getAttribute('data-belong');
        if (belong === members.belong) return;
        members.belong = belong;
        store.save('belong', belong);
        members.page = 1;
        renderMembers();
        loadMembers();
      });
    });
    el.querySelectorAll('[data-page]').forEach((button) => {
      button.addEventListener('click', () => {
        const next = Number(button.getAttribute('data-page'));
        if (!Number.isFinite(next) || next < 1) return;
        members.page = next;
        loadMembers();
      });
    });
  }

  async function loadIndices() {
    state.indicesLoading = true;
    state.indicesReady = false;
    try {
      const { data } = await api.overlapIndices({ signal: ctx.signal });
      const normalized = normalizeIndices(data);
      if (normalized.indices.length) state.indices = normalized.indices;
      state.dates = normalized.dates;
      state.hasSync = normalized.has_sync;
      if (normalized.weight_date) {
        if (!state.weightDate) {
          state.weightDate = normalized.weight_date;
          setGlobalDates({ overlap: normalized.weight_date });
        }
      } else {
        state.weightDate = null;
      }
      state.indicesError = null;
      state.indicesReady = true;
      return normalized;
    } catch (error) {
      if (isAbortError(error)) return null;
      state.indicesError = error;
      state.indicesReady = false;
      return null;
    } finally {
      state.indicesLoading = false;
      renderControls();
    }
  }

  /**
   * 页面启动顺序：先取 /overlap/indices 判定是否已同步；未同步时只渲染
   * #/ops 引导空态，绝不再并发请求 matrix/pairs。接口真实失败或已同步时
   * 才继续加载矩阵与对比，错误仍由各自区块的错误态呈现。
   */
  async function bootstrap() {
    state.hasSync = null;
    state.indicesReady = false;
    state.indicesError = null;
    state.matrix = null;
    state.matrixError = null;
    state.matrixLoading = true;
    state.pair = null;
    state.pairError = null;
    state.pairLoading = true;
    renderMatrix();
    renderDetail();
    renderBreakdown();
    await loadIndices();
    if (ctx.signal && ctx.signal.aborted) return;
    if (notSynced()) {
      state.matrixLoading = false;
      state.pairLoading = false;
      renderControls();
      renderMatrix();
      renderDetail();
      renderBreakdown();
      return;
    }
    await Promise.all([loadMatrix(), loadPair()]);
  }

  function reloadOverlap() {
    bootstrap();
  }

  async function loadMatrix() {
    // 未同步空库不再请求 /overlap/matrix，避免制造 503 红字错误态。
    if (notSynced()) {
      state.matrix = null;
      state.matrixError = null;
      state.matrixLoading = false;
      renderMatrix();
      return;
    }
    const seq = ++state.matrixSeq;
    state.matrixLoading = true;
    state.matrixError = null;
    if (!state.matrix) renderMatrix();
    try {
      const { data } = await api.overlapMatrix(state.mode, { signal: ctx.signal }, state.weightDate);
      if (seq !== state.matrixSeq) return;
      const matrix = normalizeMatrix(data);
      state.matrix = matrix;
      if (matrix.weight_date && !state.weightDate) {
        state.weightDate = matrix.weight_date;
        setGlobalDates({ overlap: matrix.weight_date });
      }
      state.matrixError = null;
      if (matrix.codes.length) {
        if (!matrix.codes.some((item) => item.code === state.a)) state.a = matrix.codes[0].code;
        if (!matrix.codes.some((item) => item.code === state.b)) {
          state.b = (matrix.codes.find((item) => item.code !== state.a) || matrix.codes[0]).code;
        }
      }
    } catch (error) {
      if (isAbortError(error) || seq !== state.matrixSeq) return;
      state.matrixError = error;
    } finally {
      if (seq === state.matrixSeq) {
        state.matrixLoading = false;
        renderControls();
        renderMatrix();
        renderDetail();
      }
    }
  }

  async function loadPair() {
    // 未同步空库不再请求 /overlap/pairs，空态由 #ov-detail 统一引导。
    if (notSynced()) {
      state.pair = null;
      state.pairError = null;
      state.pairLoading = false;
      renderDetail();
      renderBreakdown();
      return;
    }
    const seq = ++state.pairSeq;
    state.pairLoading = true;
    state.pairError = null;
    if (!state.pair) {
      renderDetail();
      renderBreakdown();
    }
    try {
      const { data } = await api.overlapPairs(state.a, state.b, { signal: ctx.signal }, state.weightDate);
      if (seq !== state.pairSeq) return;
      state.pair = isObj(data) ? data : {};
      if (state.pair.weight_date && !state.weightDate) {
        state.weightDate = state.pair.weight_date;
        setGlobalDates({ overlap: state.pair.weight_date });
      }
      state.pairError = null;
    } catch (error) {
      if (isAbortError(error) || seq !== state.pairSeq) return;
      state.pairError = error;
    } finally {
      if (seq === state.pairSeq) {
        state.pairLoading = false;
        renderControls();
        renderDetail();
        renderBreakdown();
        renderMembers();
      }
    }
  }

  async function loadMembers() {
    if (!state.members.expanded) return;
    const seq = ++state.members.seq;
    const members = state.members;
    members.loading = true;
    members.error = null;
    renderMembers();
    try {
      const params = {
        a: state.a,
        b: state.b,
        belong: members.belong,
        page: members.page,
        page_size: members.pageSize,
      };
      if (state.weightDate) params.weight_date = state.weightDate;
      if (members.q) params.q = members.q;
      const { data } = await api.overlapMembers(params, { signal: ctx.signal });
      if (seq !== members.seq) return;
      members.data = isObj(data) ? data : null;
      members.error = null;
    } catch (error) {
      if (isAbortError(error) || seq !== members.seq) return;
      members.error = error;
      members.data = null;
    } finally {
      if (seq === members.seq) {
        members.loading = false;
        renderMembers();
      }
    }
  }

  function resetMembers() {
    state.members.page = 1;
    state.members.data = null;
    state.members.error = null;
    renderMembers();
    if (state.members.expanded) loadMembers();
  }

  function updatePair() {
    if (state.a === state.b) {
      const fallback = state.matrix && state.matrix.codes.find((item) => item.code !== state.a);
      state.b = fallback ? fallback.code : (state.a === '000905' ? '000300' : '000905');
    }
    store.save('a', state.a);
    store.save('b', state.b);
    state.pair = null;
    renderControls();
    renderMatrix();
    renderDetail();
    renderBreakdown();
    resetMembers();
    loadPair();
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const modeButton = target.closest('[data-mode]');
    if (modeButton) {
      const mode = modeButton.getAttribute('data-mode');
      if (mode === state.mode) return;
      state.mode = mode;
      store.save('mode', mode);
      state.matrix = null;
      state.matrixLoading = true;
      renderControls();
      renderDetail();
      loadMatrix();
      return;
    }
    const bviewButton = target.closest('[data-bview]');
    if (bviewButton) {
      const view = bviewButton.getAttribute('data-bview');
      if (view && view !== state.breakdownTab) {
        state.breakdownTab = view;
        renderBreakdown();
      }
      return;
    }
    if (target.closest('[data-action="swap"]')) {
      const a = state.a;
      state.a = state.b;
      state.b = a;
      updatePair();
      return;
    }
    if (target.closest('[data-action="toggle-members"]')) {
      state.members.expanded = !state.members.expanded;
      renderMembers();
      if (state.members.expanded && !state.members.data) {
        loadMembers();
      }
      return;
    }
    if (target.closest('[data-action="goto-ops"]')) {
      location.hash = '#/ops';
      return;
    }
    if (target.closest('[data-action="reload-overlap"]')) {
      reloadOverlap();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'pair') loadPair();
      else if (key === 'matrix') loadMatrix();
      else if (key === 'members') loadMembers();
    }
  });

  root.addEventListener('change', (event) => {
    const sel = event.target instanceof HTMLSelectElement ? event.target : null;
    if (!sel || sel.id !== 'ov-date') return;
    state.weightDate = sel.value || null;
    if (state.weightDate) setGlobalDates({ overlap: state.weightDate });
    state.matrix = null;
    state.pair = null;
    renderControls();
    renderDetail();
    renderBreakdown();
    resetMembers();
    loadMatrix();
    loadPair();
  });

  renderControls();
  renderMatrix();
  renderDetail();
  renderMembers();
  bootstrap();

  return {
    destroy() {
      if (searchTimer) clearTimeout(searchTimer);
    },
  };
}
