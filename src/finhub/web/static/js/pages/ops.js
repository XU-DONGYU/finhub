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
  { key: 'all', label: '全量同步', primary: true, hint: '行情 + 网格筛选 + 主力追踪 + ETF 重叠' },
  { key: 'screen', label: '网格筛选同步', hint: '最新行情与网格筛选池' },
  { key: 'track', label: '主力追踪同步', hint: 'ETF 份额、净值与申赎线索' },
  { key: 'overlap', label: 'ETF 重叠同步', hint: '中证指数权重与重叠矩阵' },
  { key: 'dragon', label: '龙虎榜同步', hint: '最近交易日龙虎榜席位' },
  { key: 'backup', label: '立即备份', hint: 'SQLite 数据库备份' },
];

const ASSET_LABELS = { stock: 'A股', etf: 'ETF', cb: '可转债', us_etf: '美股ETF' };
const KIND_LABELS = { market: '行情', intraday: '5m 分钟线', track: '追踪', quote: '报价', universe: '标的池', news: '资讯', legacy: '兼容' };

function isDisabledSourceError(err) {
  return /未配置|禁用|disabled|missing.*key|no.*token/i.test(String(err || ''));
}

function sourcePriority(row) {
  if (row.error && !row.disabled) return 0;
  if (row.stale) return 1;
  if (!row.disabled) return 2;
  return 3;
}

const SUB_SOURCE_LABELS = {
  'tencent:bars:stock': '腾讯日K · A股',
  'tencent:bars:etf': '腾讯日K · ETF',
  'tencent:bars:cb': '腾讯日K · 可转债',
};

function sourceRows(sources) {
  const list = arr(sources);
  const childrenByParent = {};
  const parents = [];
  list.forEach((source) => {
    const sid = String(source.id || '');
    const colonIdx = sid.indexOf(':');
    if (colonIdx > 0) {
      const parentId = sid.slice(0, colonIdx);
      if (!childrenByParent[parentId]) childrenByParent[parentId] = [];
      childrenByParent[parentId].push(source);
    } else {
      parents.push(source);
    }
  });
  return parents.map((source) => {
    const error = source.error || '';
    const disabled = !!error && isDisabledSourceError(error);
    const children = (childrenByParent[source.id] || []).map((child) => ({
      id: child.id,
      name: SUB_SOURCE_LABELS[child.id] || child.name || child.id,
      data_date: child.data_date ? dateFull(child.data_date) : MISSING,
      last_ok_at: child.last_ok_at ? stamp(child.last_ok_at) : MISSING,
      stale: !!child.stale,
      error: child.error || '',
    }));
    let dataDate = source.data_date ? dateFull(source.data_date) : MISSING;
    let lastOkAt = source.last_ok_at ? stamp(source.last_ok_at) : MISSING;
    if (dataDate === MISSING && children.length) {
      const dates = children.map((c) => c.data_date).filter((d) => d && d !== MISSING).sort();
      if (dates.length) dataDate = dates[dates.length - 1];
    }
    if (lastOkAt === MISSING && children.length) {
      const stamps = children.map((c) => c.last_ok_at).filter((d) => d && d !== MISSING).sort();
      if (stamps.length) lastOkAt = stamps[stamps.length - 1];
    }
    return {
      id: source.id,
      name: source.name || source.id || '未知来源',
      kind: source.kind || '',
      data_date: dataDate,
      last_ok_at: lastOkAt,
      latency: isNum(source.latency_ms) ? source.latency_ms + ' ms' : MISSING,
      stale: !!source.stale,
      error,
      disabled,
      children,
    };
  }).sort((a, b) => {
    const diff = sourcePriority(a) - sourcePriority(b);
    return diff !== 0 ? diff : String(a.id || '').localeCompare(String(b.id || ''));
  });
}

function sourceColumns() {
  return [
    {
      key: 'name',
      label: '外部数据源',
      render: (row) => {
        const head = '<span class="name-cell ops-source-name">' + esc(row.name) + '<small>' + esc(row.id) + '</small></span>';
        if (!row.children || !row.children.length) return head;
        const items = row.children.map((c) => (
          '<div class="ops-subsource-item">' +
          '<span>' + esc(c.name) + '</span>' +
          '<span class="mono muted">' + esc(c.data_date) + '</span>' +
          '</div>'
        )).join('');
        return head +
          '<details class="ops-subsources">' +
          '<summary>子目录（' + row.children.length + ' 项）</summary>' +
          '<div class="ops-subsource-list">' + items + '</div>' +
          '</details>';
      },
    },
    { key: 'kind', label: '类型', align: 'center', render: (row) => badge(KIND_LABELS[row.kind] || row.kind || '—', 'idle') },
    { key: 'data_date', label: '数据日期', render: (row) => '<span class="mono">' + esc(row.data_date) + '</span>' },
    { key: 'last_ok_at', label: '最近成功', render: (row) => '<span class="mono muted">' + esc(row.last_ok_at) + '</span>' },
    { key: 'latency', label: '延迟', align: 'right', render: (row) => '<span class="mono">' + esc(row.latency) + '</span>' },
    {
      key: 'status',
      label: '状态',
      align: 'center',
      render: (row) => {
        if (row.disabled) return badge('未启用', 'idle');
        if (row.error) return badge('异常', 'bad');
        return row.stale ? staleTag(true) : badge('正常', 'good');
      },
    },
    {
      key: 'error',
      label: '说明',
      render: (row) => (row.error
        ? '<span class="ops-source-err ' + (row.disabled ? 'muted' : 'error-text') + '" title="' + esc(row.error) + '">' + esc(row.error) + '</span>'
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
    {
      key: 'ops',
      label: '操作',
      align: 'right',
      render: (row) => {
        if (row.id == null) return '<span class="muted">—</span>';
        const st = String(row.status || '').toLowerCase();
        const isRunning = st === 'running' || st === 'queued';
        return '<div class="ops-row-actions">' +
          '<button type="button" class="btn btn-sm" data-action="job-log" data-job-id="' + esc(String(row.id)) + '">查看日志</button>' +
          (isRunning
            ? '<button type="button" class="btn btn-sm btn-warn" data-action="job-reset" data-job-id="' + esc(String(row.id)) + '">强制重置</button>'
            : '') +
          '</div>';
      },
    },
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
    pollTimer: null,
    activeLog: null,
    logLoading: false,
    logError: null,
    notifyPreview: null,
    notifyLoading: false,
    notifyResult: null,
    notifyError: null,
    notifyEnvConfigured: null,
  };

  root.innerHTML =
    '<div id="ops-summary"></div>' +
    '<div id="ops-stale"></div>' +
    '<div class="ops-grid">' +
    '  <div id="ops-sources"></div>' +
    '  <div id="ops-counts"></div>' +
    '</div>' +
    '<div id="ops-jobs"></div>' +
    '<div id="ops-job-log"></div>' +
    '<div id="ops-actions"></div>';

  const summaryEl = root.querySelector('#ops-summary');
  const staleEl = root.querySelector('#ops-stale');
  const sourcesEl = root.querySelector('#ops-sources');
  const countsEl = root.querySelector('#ops-counts');
  const jobsEl = root.querySelector('#ops-jobs');
  const jobLogEl = root.querySelector('#ops-job-log');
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
    const runningJobs = jobs.filter((job) => job && ['running', 'queued'].includes(String(job.status).toLowerCase())).length;
    const ic = isObj(data.intraday_cache) ? data.intraday_cache : {};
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
        {
          label: '5 分钟缓存',
          value: ic.exists ? (isNum(ic.size_mb) ? ic.size_mb.toFixed(1) : '0.0') : '未生成',
          unit: ic.exists ? 'MB' : '',
          tone: ic.exists ? 'good' : '',
          sub: ic.exists ? (int(ic.codes_5m || 0) + ' 只标的 · ' + int(ic.bars_5m || 0) + ' 根') : '运行 5m 回测时自动构建',
        },
        { label: '数据源', value: sources.length, unit: '个', sub: staleCount ? staleCount + ' 个过期' : '全部新鲜', tone: staleCount ? 'warn' : 'good' },
        {
          label: '最近任务',
          value: jobs.length,
          unit: '条',
          sub: runningJobs ? runningJobs + ' 条运行中（自动轮询）' : (failedJobs ? failedJobs + ' 条失败' : '无失败记录'),
          tone: runningJobs ? 'info' : (failedJobs ? 'warn' : ''),
        },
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
    const errCnt = rows.filter((r) => r.error && !r.disabled).length;
    const staleCnt = rows.filter((r) => r.stale && !r.error).length;
    const disCnt = rows.filter((r) => r.disabled).length;
    const subtitleParts = ['共 ' + rows.length + ' 个'];
    if (errCnt) subtitleParts.push('异常 ' + errCnt);
    if (staleCnt) subtitleParts.push('过期 ' + staleCnt);
    if (disCnt) subtitleParts.push('未启用 ' + disCnt);
    if (!errCnt && !staleCnt) subtitleParts.push('启用源均正常');
    sourcesEl.innerHTML = sectionCard({
      title: '数据源状态',
      subtitle: subtitleParts.join(' · ') + '（异常与过期置顶）',
      body: '<div class="ops-sources-table">' + dataTable(sourceColumns(), rows, {
        emptyHtml: stateEmpty('暂无数据源状态', '同步任务尚未运行，或后端未配置数据源。'),
      }) + '</div>',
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

  function renderJobLog() {
    if (!jobLogEl) return;
    if (!state.activeLog && !state.logLoading && !state.logError) {
      jobLogEl.innerHTML = '';
      return;
    }
    const log = state.activeLog || {};
    const jobId = log.job_id;
    const lines = arr(log.lines);
    const content = lines.join('\n');
    const truncated = isNum(log.total_lines) && log.total_lines > lines.length;
    jobLogEl.innerHTML = sectionCard({
      title: '任务日志' + (jobId != null ? ' · #' + esc(String(jobId)) : ''),
      subtitle: log.file_name ? log.file_name + (isNum(log.total_lines) ? ' · 共 ' + log.total_lines + ' 行' : '') : '读取末尾 200 行输出',
      actions:
        (jobId != null ? '<button type="button" class="btn btn-sm" data-action="job-log-refresh" data-job-id="' + esc(String(jobId)) + '">刷新日志</button>' : '') +
        '<button type="button" class="btn btn-sm" data-action="job-log-close">关闭</button>',
      body:
        (state.logLoading && !state.activeLog ? stateLoading('正在读取日志…', 'lines') : '') +
        (state.logError ? inlineNotice('读取日志失败：' + esc(state.logError.message || '未知错误'), 'error') : '') +
        (state.activeLog
          ? (log.exists === false
            ? inlineNotice('日志文件尚未生成或已被清理。', 'info')
            : '<pre class="ops-log-box">' + esc(content || '（日志为空）') + '</pre>' +
              (truncated ? '<p class="metric-caption">仅展示末尾 ' + lines.length + ' 行。</p>' : ''))
          : ''),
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
      subtitle: 'POST /ops/jobs/{name} · 需要 X-CSRF-Token · 触发后将自动轮询状态',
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
          '</div>' : '') +
        '<div class="ops-notify-section">' +
        '  <div class="ops-notify-head"><b>每周巡检推送</b><span class="muted">发送到服务器已配置的钉钉 / 飞书 / 企业微信 Webhook</span></div>' +
        '  <div class="ops-notify-bar">' +
        '    <p class="metric-caption" id="ops-notify-env">' + esc(notifyEnvText()) + '</p>' +
        '    <button type="button" class="btn" data-action="notify-preview"' + (state.notifyLoading ? ' disabled' : '') + '>预览周报</button>' +
        '    <button type="button" class="btn btn-primary" data-action="notify-send"' + (state.csrf && !state.notifyLoading ? '' : ' disabled') + '>发送周报</button>' +
        '  </div>' +
        (state.notifyError ? inlineNotice('周报操作失败：' + esc(state.notifyError.message || '未知错误'), 'error') : '') +
        (state.notifyResult ? inlineNotice('周报已发送：' + (state.notifyResult.ok ? '成功' : '失败') + (state.notifyResult.status_code != null ? '（HTTP ' + esc(String(state.notifyResult.status_code)) + '）' : ''), state.notifyResult.ok ? 'info' : 'warn') : '') +
        (state.notifyPreview && state.notifyPreview.text
          ? '<pre class="ops-notify-preview" id="ops-notify-preview">' + esc(state.notifyPreview.text) + '</pre>'
          : '') +
        '</div>',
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
    renderJobLog();
    renderActions();
  }

  async function loadJobLog(jobId) {
    state.logLoading = true;
    state.logError = null;
    if (!state.activeLog || String(state.activeLog.job_id) !== String(jobId)) {
      state.activeLog = { job_id: jobId };
    }
    renderJobLog();
    try {
      const { data } = await api.opsJobLog(jobId, 200, { signal: ctx.signal });
      state.activeLog = isObj(data) ? data : { job_id: jobId, exists: false };
      state.logError = null;
    } catch (error) {
      if (isAbortError(error)) return;
      state.logError = error;
    } finally {
      state.logLoading = false;
      renderJobLog();
    }
  }

  async function resetJob(jobId) {
    if (!state.csrf) {
      toast('缺少 CSRF Token，无法重置任务', 'warn');
      return;
    }
    if (typeof window.confirm === 'function') {
      const ok = window.confirm('确认强制重置任务 #' + jobId + '？如果后台进程已挂死，此操作会将其标记为 failed。');
      if (!ok) return;
    }
    try {
      await api.opsResetJob(jobId, { signal: ctx.signal });
      toast('已强制重置任务 #' + jobId, 'success');
      loadStatus(true);
    } catch (error) {
      if (isAbortError(error)) return;
      toast('重置任务失败：' + (error.message || '未知错误'), 'error');
    }
  }

  async function previewNotify() {
    state.notifyLoading = true;
    state.notifyError = null;
    renderActions();
    try {
      const { data } = await api.opsNotifyPreview(5, { signal: ctx.signal });
      state.notifyPreview = isObj(data) ? data : null;
      if (isObj(data)) state.notifyEnvConfigured = !!data.env_configured;
      state.notifyError = null;
    } catch (error) {
      if (isAbortError(error)) return;
      state.notifyError = error;
    } finally {
      state.notifyLoading = false;
      renderActions();
    }
  }

  async function sendNotify() {
    if (!state.csrf) {
      toast('缺少 CSRF Token，无法发送周报', 'warn');
      return;
    }
    state.notifyLoading = true;
    state.notifyError = null;
    state.notifyResult = null;
    renderActions();
    try {
      const { data } = await api.opsNotifySend({ top_n: 5 }, { signal: ctx.signal });
      state.notifyResult = isObj(data) ? data : { ok: true };
      toast('周报已发送', 'success');
    } catch (error) {
      if (isAbortError(error)) return;
      state.notifyError = error;
      toast('发送周报失败：' + (error.message || '未知错误'), 'error');
    } finally {
      state.notifyLoading = false;
      renderActions();
    }
  }

  function refreshOpenRunningLog() {
    if (state.activeLog && state.activeLog.job_id != null && !state.logLoading) {
      const currentJob = arr(state.status && state.status.jobs).find((j) => j && String(j.id) === String(state.activeLog.job_id));
      if (currentJob && ['running', 'queued'].includes(String(currentJob.status).toLowerCase())) {
        loadJobLog(state.activeLog.job_id);
      }
    }
  }

  async function pollJobs() {
    if (ctx.signal.aborted) return;
    try {
      const { data } = await api.opsJobs(20, { signal: ctx.signal });
      if (ctx.signal.aborted) return;
      const nextJobs = arr(data && data.jobs);
      if (state.status) {
        state.status.jobs = nextJobs;
        renderSummary();
        renderJobs();
      }
      refreshOpenRunningLog();
      const stillActive = nextJobs.some((job) => job && ['running', 'queued'].includes(String(job.status).toLowerCase()));
      if (stillActive) {
        schedulePollIfNeeded();
      } else {
        loadStatus(true, true);
      }
    } catch (error) {
      if (isAbortError(error)) return;
      schedulePollIfNeeded();
    }
  }

  function schedulePollIfNeeded() {
    if (state.pollTimer) {
      clearTimeout(state.pollTimer);
      state.pollTimer = null;
    }
    const jobs = state.status ? arr(state.status.jobs) : [];
    const hasActive = jobs.some((job) => job && ['running', 'queued'].includes(String(job.status).toLowerCase()));
    if (hasActive && !ctx.signal.aborted) {
      state.pollTimer = setTimeout(pollJobs, 3000);
    }
  }

  async function loadStatus(silent = false, forceRefresh = false) {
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
        const query = forceRefresh ? { refresh: 1 } : null;
        const { data, meta } = await api.opsStatus({ signal: ctx.signal, timeoutMs: 60000 }, query);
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
    schedulePollIfNeeded();
    refreshOpenRunningLog();
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.closest('[data-action="refresh"]')) {
      loadStatus(false, true);
      return;
    }
    const logBtn = target.closest('[data-action="job-log"]');
    if (logBtn) {
      loadJobLog(logBtn.getAttribute('data-job-id'));
      return;
    }
    const logRefreshBtn = target.closest('[data-action="job-log-refresh"]');
    if (logRefreshBtn) {
      loadJobLog(logRefreshBtn.getAttribute('data-job-id'));
      return;
    }
    if (target.closest('[data-action="job-log-close"]')) {
      state.activeLog = null;
      state.logError = null;
      renderJobLog();
      return;
    }
    const resetBtn = target.closest('[data-action="job-reset"]');
    if (resetBtn) {
      resetJob(resetBtn.getAttribute('data-job-id'));
      return;
    }
    if (target.closest('[data-action="notify-preview"]')) {
      previewNotify();
      return;
    }
    if (target.closest('[data-action="notify-send"]')) {
      sendNotify();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'status') loadStatus();
    }
  });

  function notifyEnvText() {
    if (state.notifyEnvConfigured === true) return '服务器已配置 FINHUB_NOTIFY_WEBHOOK。页面不能改地址。';
    if (state.notifyEnvConfigured === false) return '服务器未配置 FINHUB_NOTIFY_WEBHOOK，发送会失败。';
    return '正在确认服务器是否配置了 FINHUB_NOTIFY_WEBHOOK。';
  }

  async function refreshNotifyEnv() {
    try {
      const { data } = await api.opsNotifyPreview(5, { signal: ctx.signal });
      if (!isObj(data)) return;
      state.notifyEnvConfigured = !!data.env_configured;
      if (!state.notifyPreview) state.notifyPreview = { env_configured: state.notifyEnvConfigured };
    } catch (error) {
      if (isAbortError(error)) return;
    } finally {
      renderActions();
    }
  }

  renderAll();
  if (!state.csrf) requestCsrf(false);
  loadStatus();
  refreshNotifyEnv();

  return {
    destroy() {
      routeMemory.destroy();
      if (state.refreshTimer) clearTimeout(state.refreshTimer);
      if (state.pollTimer) clearTimeout(state.pollTimer);
    },
  };
}
