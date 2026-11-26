/**
 * #/overlap ETF 重叠：指数 A/B、口径切换（Σmin / 数量 / Jaccard）、韦恩图、
 * KPI、矩阵热力图、交集 / 仅 A / 仅 B 明细分页。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, ratioPct, pct, dateFull, MISSING,
} from '../format.js';
import {
  sectionCard, stateLoading, stateEmpty, stateError, kpiGrid, dataTable, pager, badge,
  setGlobalDates, sourceFoot, inlineNotice, INDEX_NAMES,
} from '../ui.js';
import { vennDiagram, heatmap } from '../charts.js';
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

const FALLBACK_CODES = [
  { code: '000016', name: '上证50' },
  { code: '000300', name: '沪深300' },
  { code: '000510', name: '中证A500' },
  { code: '000688', name: '科创50' },
  { code: '000852', name: '中证1000' },
  { code: '000905', name: '中证500' },
  { code: '399006', name: '创业板指' },
];

function codeName(code) {
  return INDEX_NAMES[code] || code;
}

function normalizeIndices(data) {
  if (!isObj(data)) return { weight_date: null, indices: [] };
  const list = arr(data.indices).map((item) => {
    if (typeof item === 'string') return { code: item, name: codeName(item) };
    return {
      code: item.code || item.index_code || '',
      name: item.name || codeName(item.code || ''),
      in_matrix: item.in_matrix !== false,
    };
  }).filter((item) => item.code);
  return { weight_date: data.weight_date || null, indices: list };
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
    sigmaMinAB: get('cw_a_b') != null ? get('cw_a_b') : get('sigma_min'),
    cwAB: get('cw_a_b'),
    cwBA: get('cw_b_a'),
    suppressed: source.suppressed || metrics.suppressed || null,
    narrative: source.narrative || '',
    indDist: arr(source.ind_dist || metrics.ind_dist),
  };
}

function modeValue(pairMetricsValue, mode) {
  const m = pairMetricsValue;
  if (mode === 'count') return m.covAB;
  if (mode === 'jac') return m.jaccard;
  return m.sigmaMin;
}

function modeLabel(mode) {
  return MODES.find((item) => item.key === mode) || MODES[0];
}

export function mount(root, ctx) {
  const store = memoryFor('overlap');
  const savedMode = store.text('mode', 'smin');
  const savedBelong = store.text('belong', 'both');
  const state = {
    indices: [],
    weightDate: null,
    indicesError: null,
    indicesLoading: true,
    a: store.text('a', '000300'),
    b: store.text('b', '000510'),
    mode: MODES.some((item) => item.key === savedMode) ? savedMode : 'smin',
    matrix: null,
    matrixError: null,
    matrixLoading: true,
    matrixSeq: 0,
    pair: null,
    pairError: null,
    pairLoading: true,
    pairSeq: 0,
    members: {
      belong: BELONGS.some((item) => item.key === savedBelong) ? savedBelong : 'both',
      page: 1,
      pageSize: 50,
      data: null,
      error: null,
      loading: true,
      seq: 0,
    },
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">ETF 重叠</h1>' +
    '  <p class="page-sub">按月末指数权重比较成分重叠；Σmin 表示两只指数逐股权重取小后的合计，更接近真实敞口重合度。</p></div>' +
    '</div>' +
    '<section class="card filter-card">' +
    '  <div class="filters">' +
    '    <div class="field"><label class="field-label" for="ov-a">指数 A</label><select id="ov-a" class="select"></select></div>' +
    '    <div class="field field-swap"><button type="button" class="btn btn-icon" data-action="swap" title="交换 A / B" aria-label="交换 A / B">⇄</button></div>' +
    '    <div class="field"><label class="field-label" for="ov-b">指数 B</label><select id="ov-b" class="select"></select></div>' +
    '    <div class="field field-grow"><span class="field-label">重叠口径</span><div id="ov-modes" class="segmented"></div></div>' +
    '    <div class="field field-actions"><span class="field-label">权重日期</span><b id="ov-weight-date" class="inline-strong">—</b></div>' +
    '  </div>' +
    '</section>' +
    '<div id="ov-kpis"></div>' +
    '<div class="ov-analytics">' +
    '  <div id="ov-venn"></div>' +
    '  <div id="ov-matrix"></div>' +
    '</div>' +
    '<div id="ov-narrative"></div>' +
    '<div id="ov-members"></div>';

  const aSelect = root.querySelector('#ov-a');
  const bSelect = root.querySelector('#ov-b');
  const modesEl = root.querySelector('#ov-modes');
  const weightDateEl = root.querySelector('#ov-weight-date');

  function indexOptions() {
    if (state.matrix && state.matrix.codes.length) {
      return state.matrix.codes.map((item) => ({ code: item.code, name: item.name || codeName(item.code) }));
    }
    const list = state.indices.length ? state.indices : FALLBACK_CODES;
    return list
      .filter((item) => item.in_matrix !== false)
      .map((item) => ({ code: item.code, name: item.name || codeName(item.code) }));
  }

  function renderControls() {
    const options = indexOptions();
    const html = options.map((item) => (
      '<option value="' + esc(item.code) + '">' + esc(item.code + ' ' + (item.name || '')) + '</option>'
    )).join('');
    if (aSelect) {
      aSelect.innerHTML = html;
      aSelect.value = state.a;
    }
    if (bSelect) {
      bSelect.innerHTML = html;
      bSelect.value = state.b;
    }
    if (weightDateEl) weightDateEl.textContent = state.weightDate ? dateFull(state.weightDate) : '—';
    if (modesEl) {
      modesEl.innerHTML = MODES.map((mode) => (
        '<button type="button" class="seg-btn' + (mode.key === state.mode ? ' is-active' : '') +
        '" data-mode="' + mode.key + '" aria-pressed="' + (mode.key === state.mode ? 'true' : 'false') + '">' +
        esc(mode.label) + '</button>'
      )).join('');
    }
  }

  function renderKpis() {
    const el = root.querySelector('#ov-kpis');
    if (!el) return;
    if (state.pairError && !state.pair) {
      el.innerHTML = sectionCard({ title: '重叠指标', body: stateError(state.pairError, 'pair', '重叠指标加载失败') });
      return;
    }
    if (state.pairLoading && !state.pair) {
      el.innerHTML = sectionCard({ title: '重叠指标', body: stateLoading('正在计算重叠…', 'cards') });
      return;
    }
    if (!state.pair) {
      el.innerHTML = sectionCard({ title: '重叠指标', body: stateEmpty('暂无重叠数据', '请先同步指数月末权重。') });
      return;
    }
    const m = pairMetrics(state.pair);
    const matrices = state.matrix;
    const cards = [
      {
        label: '交集成分',
        value: m.inter == null ? '—' : int(m.inter),
        unit: m.inter == null ? '' : '只',
        sub: '两只指数共同持有的股票数',
      },
      {
        label: 'A 覆盖率',
        value: m.covAB == null ? '—' : ratioPct(m.covAB, 1),
        sub: '交集 / A 成分数',
      },
      {
        label: 'B 覆盖率',
        value: m.covBA == null ? '—' : ratioPct(m.covBA, 1),
        sub: '交集 / B 成分数',
      },
      {
        label: 'Jaccard',
        value: m.jaccard == null ? '—' : ratioPct(m.jaccard, 1),
        sub: '交集 / 并集',
        tone: state.mode === 'jac' ? 'active' : '',
      },
      {
        label: 'Σmin 权重重叠',
        value: m.sigmaMin == null ? '—' : ratioPct(m.sigmaMin, 1),
        sub: '逐股权重取小后合计',
        tone: state.mode === 'smin' ? 'active' : '',
      },
    ];
    if (matrices && matrices.weight_date) {
      cards.push({ label: '矩阵样本', value: matrices.codes.length, unit: '只', sub: '最新月末权重快照' });
    }
    el.innerHTML = sectionCard({
      title: '重叠指标',
      subtitle: '权重口径为月末快照；覆盖率与 Jaccard 基于成分数量',
      body: kpiGrid(cards),
    });
  }

  function renderVenn() {
    const el = root.querySelector('#ov-venn');
    if (!el) return;
    if (state.pairError && !state.pair) {
      el.innerHTML = sectionCard({ title: '集合关系', body: stateError(state.pairError, 'pair', '韦恩图加载失败') });
      return;
    }
    if (state.pairLoading && !state.pair) {
      el.innerHTML = sectionCard({ title: '集合关系', body: stateLoading('正在加载集合关系…', 'chart') });
      return;
    }
    if (!state.pair) {
      el.innerHTML = sectionCard({ title: '集合关系', body: stateEmpty('暂无集合数据') });
      return;
    }
    const m = pairMetrics(state.pair);
    if (m.inter == null && m.onlyA == null && m.onlyB == null) {
      el.innerHTML = sectionCard({
        title: '集合关系',
        subtitle: '当前口径不返回成分数量',
        body: stateEmpty('缺少成分数量', '后端未返回 inter / only_a / only_b，无法绘制韦恩图。'),
      });
      return;
    }
    const chart = vennDiagram({
      aLabel: 'A',
      bLabel: 'B',
      aText: state.a + ' ' + codeName(state.a),
      bText: state.b + ' ' + codeName(state.b),
      inter: m.inter,
      onlyA: m.onlyA,
      onlyB: m.onlyB,
    });
    el.innerHTML = sectionCard({
      title: '集合关系',
      subtitle: (state.a + ' ' + codeName(state.a) + '  vs ' + state.b + ' ' + codeName(state.b)),
      body: chart.html +
        (m.suppressed ? inlineNotice('小样本抑制：' + esc(m.suppressed), 'warn') : ''),
      foot: state.pair && state.pair.status && state.pair.status !== 'ok'
        ? '<span class="is-warn">状态：' + esc(state.pair.status) + '</span>'
        : '',
    });
  }

  function matrixValuesForMode() {
    if (!state.matrix) return null;
    return state.matrix.values;
  }

  function renderMatrix() {
    const el = root.querySelector('#ov-matrix');
    if (!el) return;
    if (state.matrixError && !state.matrix) {
      el.innerHTML = sectionCard({ title: '重叠矩阵', body: stateError(state.matrixError, 'matrix', '矩阵加载失败') });
      return;
    }
    if (state.matrixLoading && !state.matrix) {
      el.innerHTML = sectionCard({ title: '重叠矩阵', body: stateLoading('正在加载矩阵…', 'chart') });
      return;
    }
    if (!state.matrix || !state.matrix.codes.length) {
      el.innerHTML = sectionCard({ title: '重叠矩阵', body: stateEmpty('暂无矩阵数据', '同步指数月末权重后生成。') });
      return;
    }
    const codes = state.matrix.codes;
    const aIndex = codes.findIndex((item) => item.code === state.a);
    const bIndex = codes.findIndex((item) => item.code === state.b);
    const chart = heatmap({
      xLabels: codes.map((item) => item.code),
      yLabels: codes.map((item) => item.name || item.code),
      cells: matrixValuesForMode(),
      valueFormat: (value) => (isNum(value) ? ratioPct(value, 0) : '—'),
      ariaLabel: '指数重叠矩阵',
      minValue: 0,
      maxValue: 1,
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
      title: '重叠矩阵 · ' + modeLabel(state.mode).label,
      subtitle: '点击单元格切换 A / B；对角线为自身（100%）',
      body: chart.html,
      foot: state.weightDate ? '权重日期 ' + esc(dateFull(state.weightDate)) : '',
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
        renderKpis();
        renderVenn();
        renderMatrix();
        renderNarrative();
        loadPair();
        resetMembers();
      });
    });
  }

  function renderNarrative() {
    const el = root.querySelector('#ov-narrative');
    if (!el) return;
    const m = state.pair ? pairMetrics(state.pair) : null;
    if (!m || (!m.narrative && !m.suppressed)) {
      el.innerHTML = '';
      return;
    }
    el.innerHTML = sectionCard({
      title: '解读',
      body: (m.narrative ? '<p class="narrative">' + esc(m.narrative) + '</p>' : '') +
        (m.suppressed ? inlineNotice('数据被抑制：' + esc(m.suppressed), 'warn') : ''),
      className: 'narrative-card',
    });
  }

  function renderMembers() {
    const el = root.querySelector('#ov-members');
    if (!el) return;
    const members = state.members;
    const tabsHtml = '<div class="chips" id="ov-member-tabs">' + BELONGS.map((item) => (
      '<button type="button" class="chip' + (item.key === members.belong ? ' is-active' : '') +
      '" data-belong="' + item.key + '" aria-pressed="' + (item.key === members.belong ? 'true' : 'false') + '">' +
      esc(item.label) + '</button>'
    )).join('') + '</div>';

    let body = '';
    if (members.error) {
      body = stateError(members.error, 'members', '成分明细加载失败');
    } else if (members.loading && !members.data) {
      body = stateLoading('正在加载成分明细…', 'table');
    } else if (!members.data) {
      body = stateEmpty('暂无成分明细');
    } else {
      const columns = [
        { key: 'code', label: '代码', render: (row) => '<span class="mono">' + esc(row.code || row.ticker || '') + '</span>' },
        { key: 'name', label: '名称', render: (row) => '<span class="name-cell">' + esc(row.name || row.n || '—') + '</span>' },
        { key: 'in_a', label: '在 A', align: 'center', render: (row) => (row.in_a == null ? '—' : row.in_a ? badge('是', 'good') : '<span class="muted">否</span>') },
        { key: 'in_b', label: '在 B', align: 'center', render: (row) => (row.in_b == null ? '—' : row.in_b ? badge('是', 'good') : '<span class="muted">否</span>') },
      ];
      body = dataTable(columns, arr(members.data.items), {
        emptyHtml: stateEmpty('该分类下没有成分', '尝试切换交集 / 仅 A / 仅 B。'),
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
        : '仅展示代码、名称与是否属于 A/B，逐股权重不对外返回',
      actions: tabsHtml,
      body,
      foot: members.data ? sourceFoot({ as_of: state.weightDate }) : '',
    });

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
    try {
      const { data } = await api.overlapIndices({ signal: ctx.signal });
      const normalized = normalizeIndices(data);
      if (normalized.indices.length) state.indices = normalized.indices;
      if (normalized.weight_date) {
        state.weightDate = normalized.weight_date;
        setGlobalDates({ overlap: normalized.weight_date });
      }
      state.indicesError = null;
    } catch (error) {
      if (isAbortError(error)) return;
      state.indicesError = error;
    } finally {
      state.indicesLoading = false;
      renderControls();
    }
  }

  async function loadMatrix() {
    const seq = ++state.matrixSeq;
    state.matrixLoading = true;
    state.matrixError = null;
    if (!state.matrix) renderMatrix();
    try {
      const { data } = await api.overlapMatrix(state.mode, { signal: ctx.signal });
      if (seq !== state.matrixSeq) return;
      const matrix = normalizeMatrix(data);
      state.matrix = matrix;
      if (matrix.weight_date) {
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
        renderKpis();
      }
    }
  }

  async function loadPair() {
    const seq = ++state.pairSeq;
    state.pairLoading = true;
    state.pairError = null;
    if (!state.pair) {
      renderKpis();
      renderVenn();
    }
    try {
      const { data } = await api.overlapPairs(state.a, state.b, { signal: ctx.signal });
      if (seq !== state.pairSeq) return;
      state.pair = isObj(data) ? data : {};
      if (state.pair.weight_date) {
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
        renderKpis();
        renderVenn();
        renderNarrative();
      }
    }
  }

  async function loadMembers() {
    const seq = ++state.members.seq;
    const members = state.members;
    members.loading = true;
    members.error = null;
    try {
      const { data } = await api.overlapMembers({
        a: state.a,
        b: state.b,
        belong: members.belong,
        page: members.page,
        page_size: members.pageSize,
      }, { signal: ctx.signal });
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
    loadMembers();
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
    renderKpis();
    renderVenn();
    renderMatrix();
    renderNarrative();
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
      renderKpis();
      loadMatrix();
      return;
    }
    if (target.closest('[data-action="swap"]')) {
      const a = state.a;
      state.a = state.b;
      state.b = a;
      updatePair();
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

  aSelect.addEventListener('change', () => {
    state.a = aSelect.value;
    updatePair();
  });
  bSelect.addEventListener('change', () => {
    state.b = bSelect.value;
    updatePair();
  });

  renderControls();
  renderKpis();
  renderVenn();
  renderMatrix();
  renderMembers();
  loadIndices();
  loadMatrix();
  loadPair();
  loadMembers();

  return { destroy() { /* 路由 signal 负责中止请求 */ } };
}
