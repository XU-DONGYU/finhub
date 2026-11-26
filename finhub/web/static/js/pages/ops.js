/**
 * #/ops 数据与任务：数据源状态、任务列表、数据资产计数、触发同步 / 备份。
 * 写操作必须携带 X-CSRF-Token；token 由服务端注入 meta，缺失时可向 api/v1/csrf 申请。
 */

import { api, isAbortError, hasCsrf, ensureCsrf } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, dateFull, stamp, duration, humanizeKey, MISSING,
} from '../format.js';
import {
  sectionCard, stateLoading, stateEmpty, stateError, kpiGrid, dataTable, statusBadge,
  badge, staleTag, setGlobalDates, setStaleFlag, sourceFoot, inlineNotice, toast,
} from '../ui.js';
import { installMemory } from '../memory.js';

const JOB_ACTIONS = [
  { key: 'all', label: '全量同步', primary: true, hint: '行情 + 筛选 + 追踪 + 龙虎榜' },
  { key: 'screen', label: '筛选同步', hint: '行情与筛选结果' },
  { key: 'track', label: '追踪同步', hint: 'ETF 份额、净值与重叠' },
  { key: 'dragon', label: '龙虎榜同步', hint: '当日龙虎榜' },
  { key: 'backup', label: '立即备份', hint: 'SQLite 备份' },
];

const ASSET_LABELS = { stock: 'A股', etf: 'ETF', cb: '可转债', us_etf: '美股ETF' };

function sourceRows(sources) {
  return arr(sources).map((source) => ({
    id: source.id,
    name: source.name || source.id || '未知来源',
    kind: source.kind || '—',
    data_date: source.data_date ? dateFull(source.data_date) : MISSING,
    last_ok_at: source.last_ok_at ? stamp(source.last_ok_at) : MISSING,
    latency: isNum(source.latency_ms) ? source.latency_ms + ' ms' : MISSING,
    stale: !!source.stale,
    error: source.error || '',
  }));
}

function sourceColumns() {
  return [
    { key: 'name', label: '数据源', render: (row) => '<span class="name-cell">' + esc(row.name) + '<small>' + esc(row.id) + '</small></span>' },
    { key: 'kind', label: '类型', render: (row) => esc(row.kind) },
    { key: 'data_date', label: '数据日期', render: (row) => esc(row.data_date) },
    { key: 'last_ok_at', label: '最近成功', render: (row) => esc(row.last_ok_at) },
    { key: 'latency', label: '延迟', align: 'right', render: (row) => esc(row.latency) },
    {
      key: 'status',
      label: '状态',
      align: 'center',
      render: (row) => {
        if (row.error) {
          const disabled = /未配置|禁用|disabled/i.test(row.error);
          return badge(disabled ? '禁用' : '异常', disabled ? 'warn' : 'bad');
        }
        return row.stale ? staleTag(true) : badge('正常', 'good');
      },
    },
    {
      key: 'error',
      label: '错误',
      render: (row) => (row.error
        ? '<span class="error-text" title="' + esc(row.error) + '">' + esc(row.error) + '</span>'
        : '<span class="muted">—</span>'),
    },
  ];
}

function jobRows(jobs) {
  return arr(jobs).filter(isObj).map((job) => ({
    id: job.id,
    job: job.job || job.name || '—',
    status: job.status,
    trigger: job.trigger || '—',
    started: job.started_at ? stamp(job.started_at) : MISSING,
    finished: job.finished_at ? stamp(job.finished_at) : MISSING,
    elapsed: duration(job.started_at, job.finished_at),
    error: job.error || '',
  }));
}

function jobColumns() {
  return [
    { key: 'id', label: 'ID', align: 'right', render: (row) => '#' + esc(row.id == null ? '—' : row.id) },
    { key: 'job', label: '任务', render: (row) => '<span class="mono">' + esc(row.job) + '</span>' },
    { key: 'status', label: '状态', align: 'center', render: (row) => statusBadge(row.status) },
    { key: 'trigger', label: '触发', render: (row) => esc(row.trigger) },
    { key: 'started', label: '开始', render: (row) => esc(row.started) },
    { key: 'finished', label: '结束', render: (row) => esc(row.finished) },
    { key: 'elapsed', label: '耗时', align: 'right', render: (row) => esc(row.elapsed) },
    { key: 'error', label: '错误', render: (row) => (row.error ? '<span class="error-text" title="' + esc(row.error) + '">' + esc(row.error) + '</span>' : '<span class="muted">—</span>') },
  ];
}

function countsHtml(counts) {
  if (!isObj(counts) || !Object.keys(counts).length) {
    return '<p class="muted">后端未返回数据资产计数。</p>';
  }
  const rows = [];
  Object.keys(counts).forEach((key) => {
    const value = counts[key];
    if (isNum(value) || typeof value === 'string') {
      rows.push('<div class="count-item"><span>' + esc(humanizeKey(key)) + '</span><b>' +
        (isNum(value) ? int(value) : esc(value)) + '</b></div>');
    } else if (isObj(value)) {
      const parts = Object.keys(value).slice(0, 6).map((subKey) => {
        const subValue = value[subKey];
        return esc(humanizeKey(subKey)) + ' ' + (isNum(subValue) ? int(subValue) : esc(String(subValue)));
      });
      rows.push('<div class="count-item is-wide"><span>' + esc(humanizeKey(key)) + '</span><b class="count-multi">' + parts.join(' · ') + '</b></div>');
    }
  });
  return '<div class="count-grid">' + rows.join('') + '</div>';
}

export function mount(root, ctx) {
  const state = {
    status: null,
    statusError: null,
    statusLoading: true,
    meta: null,
    csrf: hasCsrf(),
    csrfError: null,
    actionLoading: false,
    actionError: null,
    actionResult: null,
    seq: 0,
    refreshTimer: null,
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">数据与任务</h1>' +
    '  <p class="page-sub">查看数据源新鲜度、最近任务与数据资产计数；同步与备份为写操作，需要 CSRF Token。</p></div>' +
    '  <div class="page-actions"><button type="button" class="btn" data-action="refresh" id="ops-refresh">' +
    '  <span class="refresh-icon" aria-hidden="true">↻</span>刷新状态</button></div>' +
    '</div>' +
    '<div id="ops-summary"></div>' +
    '<div id="ops-stale"></div>' +
    '<div class="ops-grid">' +
    '  <div id="ops-sources"></div>' +
    '  <div id="ops-counts"></div>' +
    '</div>' +
    '<div id="ops-jobs"></div>' +
    '<div id="ops-actions"></div>';

  const summaryEl = root.querySelector('#ops-summary');
  const staleEl = root.querySelector('#ops-stale');
  const sourcesEl = root.querySelector('#ops-sources');
  const countsEl = root.querySelector('#ops-counts');
  const jobsEl = root.querySelector('#ops-jobs');
  const actionsEl = root.querySelector('#ops-actions');
  const routeMemory = installMemory(root, { route: 'ops' });

  function renderSummary() {
    if (!summaryEl) return;
    if (state.statusError && !state.status) {
      summaryEl.innerHTML = sectionCard({
        title: '运行状态',
        body: stateError(state.statusError, 'status', '运维状态加载失败'),
      });
      return;
    }
    if (!state.status) {
      summaryEl.innerHTML = sectionCard({ title: '运行状态', body: stateLoading('正在加载运维状态…', 'cards') });
      return;
    }
    const data = state.status;
    const sources = arr(data.sources);
    const staleCount = sources.filter((source) => source && source.stale).length;
    const jobs = arr(data.jobs);
    const failedJobs = jobs.filter((job) => job && ['failed', 'error'].includes(String(job.status).toLowerCase())).length;
    summaryEl.innerHTML = sectionCard({
      title: '运行状态',
      subtitle: data.server_time ? '服务器时间 ' + stamp(data.server_time) : '',
      body: (state.statusError ? inlineNotice('刷新失败，当前显示上次成功结果：' + esc(state.statusError.message || ''), 'warn') : '') +
        kpiGrid([
        {
          label: '数据库',
          value: data.db_ok ? '正常' : '异常',
          tone: data.db_ok ? 'good' : 'bad',
          sub: isNum(data.db_size_mb) ? '大小 ' + data.db_size_mb.toFixed(1) + ' MB' : '',
        },
        { label: '数据源', value: sources.length, unit: '个', sub: staleCount ? staleCount + ' 个过期' : '全部新鲜', tone: staleCount ? 'warn' : 'good' },
        { label: '最近任务', value: jobs.length, unit: '条', sub: failedJobs ? failedJobs + ' 条失败' : '无失败记录', tone: failedJobs ? 'warn' : '' },
        {
          label: '过期资产',
          value: arr(data.stale_assets).length,
          unit: '项',
          sub: arr(data.stale_assets).length ? '见下方提示' : '未发现过期',
          tone: arr(data.stale_assets).length ? 'warn' : 'good',
        },
      ]),
      foot: state.meta ? sourceFoot(state.meta) : '',
    });
  }

  function renderStale() {
    if (!staleEl) return;
    const staleAssets = state.status ? arr(state.status.stale_assets) : [];
    staleEl.innerHTML = staleAssets.length
      ? sectionCard({
        title: '过期数据',
        body: inlineNotice('以下数据日期落后于交易日历，请谨慎使用：' +
          staleAssets.map((key) => esc(ASSET_LABELS[key] || key)).join('、'), 'warn'),
        className: 'stale-card',
      })
      : '';
  }

  function renderSources() {
    if (!sourcesEl) return;
    if (state.statusError && !state.status) {
      sourcesEl.innerHTML = sectionCard({ title: '数据源状态', body: stateError(state.statusError, 'status', '数据源加载失败') });
      return;
    }
    if (!state.status) {
      sourcesEl.innerHTML = sectionCard({ title: '数据源状态', body: stateLoading('正在加载数据源…', 'table') });
      return;
    }
    const rows = sourceRows(state.status.sources);
    sourcesEl.innerHTML = sectionCard({
      title: '数据源状态',
      subtitle: 'data_date 为数据日期；stale 表示落后于交易日历',
      body: dataTable(sourceColumns(), rows, {
        emptyHtml: stateEmpty('暂无数据源状态', '同步任务尚未运行，或后端未配置数据源。'),
      }),
    });
  }

  function renderCounts() {
    if (!countsEl) return;
    if (state.statusError && !state.status) {
      countsEl.innerHTML = sectionCard({ title: '数据资产', body: stateError(state.statusError, 'status', '计数加载失败') });
      return;
    }
    countsEl.innerHTML = sectionCard({
      title: '数据资产',
      subtitle: '数据库中的标的、K 线与结果计数',
      body: state.status ? countsHtml(state.status.counts) : stateLoading('正在加载计数…', 'lines'),
    });
  }

  function renderJobs() {
    if (!jobsEl) return;
    if (state.statusError && !state.status) {
      jobsEl.innerHTML = sectionCard({ title: '最近任务', body: stateError(state.statusError, 'status', '任务列表加载失败') });
      return;
    }
    if (!state.status) {
      jobsEl.innerHTML = sectionCard({ title: '最近任务', body: stateLoading('正在加载任务…', 'table') });
      return;
    }
    jobsEl.innerHTML = sectionCard({
      title: '最近任务',
      subtitle: '任务状态由后端 job_run 状态机维护',
      body: dataTable(jobColumns(), jobRows(state.status.jobs), {
        emptyHtml: stateEmpty('暂无任务记录', '点击下方同步按钮触发第一次任务。'),
      }),
    });
  }

  function csrfBadgeHtml() {
    if (state.csrf) return '<span class="pass-badge is-ok"><i aria-hidden="true"></i>CSRF 已就绪</span>';
    if (state.csrfError) return '<span class="pass-badge is-fail"><i aria-hidden="true"></i>CSRF 获取失败</span>';
    return '<span class="pass-badge is-idle"><i aria-hidden="true"></i>CSRF 未就绪</span>';
  }

  function renderActions() {
    if (!actionsEl) return;
    const buttons = JOB_ACTIONS.map((action) => (
      '<button type="button" class="btn' + (action.primary ? ' btn-primary' : '') + '" data-action="trigger" data-job="' +
      action.key + '" title="' + esc(action.hint) + '"' + (state.csrf && !state.actionLoading ? '' : ' disabled') + '>' +
      esc(action.label) + '</button>'
    )).join('');
    actionsEl.innerHTML = sectionCard({
      title: '操作',
      subtitle: 'POST /ops/jobs/{name} · 需要 X-CSRF-Token · 触发后请稍后刷新任务列表',
      actions: csrfBadgeHtml() + '<button type="button" class="btn btn-sm" data-action="csrf"' + (state.csrf ? ' hidden' : '') + '>获取 Token</button>',
      body:
        '<div class="action-bar">' + buttons + '</div>' +
        '<p class="metric-caption">全量同步会依次运行行情、筛选、追踪与龙虎榜任务，可能持续数分钟；备份任务会复制 SQLite 数据文件。</p>' +
        (state.csrfError ? inlineNotice('CSRF Token 获取失败：' + esc(state.csrfError.message || '未知错误') + '。请刷新页面或检查服务端配置。', 'warn') : '') +
        (!state.csrf && !state.csrfError ? inlineNotice('页面未注入 CSRF Token，写操作已禁用；可点击「获取 Token」向 api/v1/csrf 申请。', 'info') : '') +
        (state.actionError ? inlineNotice('操作失败：' + esc(state.actionError.message || '未知错误'), 'error') : '') +
        (state.actionResult ? '<div class="action-result"><b>已提交：</b>' +
          esc(state.actionResult.name || '任务') +
          (state.actionResult.job_id != null ? ' · job #' + esc(String(state.actionResult.job_id)) : '') +
          (state.actionResult.pid != null ? ' · pid ' + esc(String(state.actionResult.pid)) : '') +
          (state.actionResult.log ? '<br><span class="muted">' + esc(state.actionResult.log) + '</span>' : '') +
          '</div>' : ''),
      foot: '写操作受限流保护；重复触发可能返回 429。',
    });

    actionsEl.querySelectorAll('[data-action="trigger"]').forEach((button) => {
      button.addEventListener('click', () => triggerJob(button.getAttribute('data-job'), button));
    });
    const csrfBtn = actionsEl.querySelector('[data-action="csrf"]');
    if (csrfBtn) csrfBtn.addEventListener('click', () => requestCsrf(true));
  }

  async function requestCsrf(interactive = false) {
    state.csrfError = null;
    if (interactive) toast('正在获取 CSRF Token…', 'info');
    try {
      await ensureCsrf({ signal: ctx.signal });
      state.csrf = true;
      if (interactive) toast('CSRF Token 已就绪', 'success');
    } catch (error) {
      if (isAbortError(error)) return;
      state.csrf = false;
      state.csrfError = error;
      if (interactive) toast('CSRF Token 获取失败：' + error.message, 'error');
    } finally {
      renderActions();
    }
  }

  async function triggerJob(name, button) {
    if (!state.csrf) {
      toast('缺少 CSRF Token，无法触发写操作', 'warn');
      return;
    }
    const action = JOB_ACTIONS.find((item) => item.key === name);
    if (name === 'all' && typeof window.confirm === 'function') {
      const ok = window.confirm('确认触发全量同步？这会运行多个后台任务，可能持续数分钟。');
      if (!ok) return;
    }
    state.actionLoading = true;
    state.actionError = null;
    state.actionResult = null;
    if (button) {
      button.disabled = true;
      button.dataset.originalText = button.textContent;
      button.textContent = '提交中…';
    }
    renderActions();
    try {
      const { data } = await api.triggerJob(name, { signal: ctx.signal });
      state.actionResult = isObj(data) ? data : { name };
      toast('已提交任务：' + (state.actionResult.name || name), 'success');
      if (state.refreshTimer) clearTimeout(state.refreshTimer);
      state.refreshTimer = setTimeout(() => loadStatus(true), 1500);
    } catch (error) {
      if (isAbortError(error)) return;
      state.actionError = error;
      toast('任务触发失败：' + error.message, 'error');
    } finally {
      state.actionLoading = false;
      renderActions();
    }
  }

  function renderAll() {
    renderSummary();
    renderStale();
    renderSources();
    renderCounts();
    renderJobs();
    renderActions();
  }

  async function loadStatus(silent = false) {
    const seq = ++state.seq;
    state.statusLoading = true;
    state.statusError = null;
    if (!state.status && !silent) renderAll();

    const retryable = (error) => !!error && (
      error.code === 'TIMEOUT' ||
      error.code === 'NETWORK_ERROR' ||
      !error.status ||
      error.status >= 500
    );

    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        const { data, meta } = await api.opsStatus({ signal: ctx.signal, timeoutMs: 60000 });
        if (seq !== state.seq) return;
        state.status = isObj(data) ? data : {};
        state.meta = meta;
        state.statusError = null;
        const sources = arr(state.status.sources);
        const byId = {};
        sources.forEach((source) => { if (source && source.id) byId[source.id] = source; });
        const dates = {};
        const quoteSource = byId.tencent || byId.fuyao || byId.ifind;
        if (quoteSource && quoteSource.data_date) dates.market = quoteSource.data_date;
        const shareSource = byId.sse_share || byId.szse_share || byId.fund_nav;
        if (shareSource && shareSource.data_date) dates.track = shareSource.data_date;
        const weightSource = byId.csi_weight || byId.cni_weight;
        if (weightSource && weightSource.data_date) dates.overlap = weightSource.data_date;
        setGlobalDates(dates);
        setStaleFlag(sources.some((source) => source && source.stale));
        break;
      } catch (error) {
        if (isAbortError(error) || seq !== state.seq) return;
        // 服务器在跑筛选同步时 COUNT 大表可能超过 20s：首次超时/网络错误自动重试一次。
        if (attempt === 0 && retryable(error)) {
          await new Promise((resolve) => setTimeout(resolve, 1500));
          if (ctx.signal.aborted || seq !== state.seq) return;
          continue;
        }
        state.statusError = error;
        break;
      }
    }

    if (seq !== state.seq) return;
    state.statusLoading = false;
    renderAll();
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.closest('[data-action="refresh"]')) {
      loadStatus();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'status') loadStatus();
    }
  });

  renderAll();
  if (!state.csrf) requestCsrf(false);
  loadStatus();

  return {
    destroy() {
      routeMemory.destroy();
      if (state.refreshTimer) clearTimeout(state.refreshTimer);
    },
  };
}
