/**
 * #/overview 总览：市场、筛选、追踪、重叠四块 KPI + 数据源状态 + 最近任务。
 * 每个区块独立降级：任一接口失败只影响对应区块。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, money, num, int, pct, ratioPct, dateFull, stamp, arr, text, humanizeKey,
} from '../format.js';
import {
  sectionCard, kpiCard, kpiGrid, stateLoading, stateError, stateEmpty, statusBadge,
  sourceFoot, staleTag, setGlobalDates, setStaleFlag, toast, ASSETS, ASSET_ORDER,
} from '../ui.js';

const REFRESH_MS = 0;

function normalizeAssetStats(overviewData, assetsData) {
  const fromAssets = assetsData && Array.isArray(assetsData.assets) ? assetsData.assets : null;
  if (fromAssets && fromAssets.length) return fromAssets;
  const screener = isObj(overviewData && overviewData.screener) ? overviewData.screener : {};
  if (Array.isArray(screener.assets) && screener.assets.length) return screener.assets;
  const list = [];
  Object.keys(screener).forEach((key) => {
    if (!ASSETS[key]) return;
    const value = screener[key];
    if (!isObj(value)) return;
    list.push({
      asset: key,
      label: ASSETS[key].full,
      total: value.total,
      passed: value.passed,
      avg_score: value.avg_score,
      as_of: value.as_of,
      top: value.top,
    });
  });
  if (list.length) return list;
  return ASSET_ORDER.map((asset) => ({ asset, label: ASSETS[asset].full, total: null, passed: null }));
}

function assetLabel(stat) {
  const meta = ASSETS[stat.asset];
  return stat.label || (meta ? meta.full : stat.asset);
}

function pickNumber(source, keys) {
  for (const key of keys) {
    if (!isObj(source)) continue;
    const value = key.includes('.') ? key.split('.').reduce((cur, part) => (isObj(cur) ? cur[part] : undefined), source) : source[key];
    if (isNum(value)) return value;
  }
  return null;
}

function pickValue(source, keys) {
  for (const key of keys) {
    if (!isObj(source)) continue;
    const value = key.includes('.') ? key.split('.').reduce((cur, part) => (isObj(cur) ? cur[part] : undefined), source) : source[key];
    if (value != null && value !== '') return value;
  }
  return null;
}

function quoteItems(market) {
  const candidates = [market.items, market.indices, market.quotes, market.snapshot];
  for (const list of candidates) {
    if (Array.isArray(list) && list.length) {
      return list.filter((item) => isObj(item)).slice(0, 4).map((item) => ({
        name: item.name || item.label || item.code || '指数',
        code: item.code || item.ticker || '',
        price: pickNumber(item, ['price', 'close', 'last', 'value']),
        changePct: pickNumber(item, ['change_pct', 'pct', 'change_pct_1d', 'change']),
      }));
    }
  }
  return [];
}

function marketMetrics(market) {
  const quotes = quoteItems(market);
  if (quotes.length) {
    const amount = pickNumber(market, ['amount', 'turnover', 'total_amount']);
    const upCount = pickNumber(market, ['up_count', 'up', 'advance']);
    const downCount = pickNumber(market, ['down_count', 'down', 'decline']);
    const amountText = amount == null
      ? ''
      : (amount >= 1e12 ? (amount / 1e12).toFixed(2) + ' 万亿' : (amount / 1e8).toFixed(0) + ' 亿元');
    const extras = [
      amountText ? '<span>全市场成交额 <b>' + esc(amountText) + '</b></span>' : '',
      upCount != null || downCount != null
        ? '<span>上涨 <b class="is-up">' + esc(upCount == null ? '—' : int(upCount)) + '</b> · 下跌 <b class="is-down">' +
          esc(downCount == null ? '—' : int(downCount)) + '</b></span>'
        : '',
      pickValue(market, ['as_of', 'date', 'trade_date']) ? '<span>数据日期 <b>' + esc(dateFull(pickValue(market, ['as_of', 'date', 'trade_date']))) + '</b></span>' : '',
    ].filter(Boolean);
    return '<div class="quote-grid">' + quotes.map((quote) => {
      const tone = isNum(quote.changePct) ? (quote.changePct > 0 ? 'up' : quote.changePct < 0 ? 'down' : 'flat') : 'flat';
      return '<div class="quote-card">' +
        '<div class="quote-name">' + esc(quote.name) + '<small>' + esc(quote.code) + '</small></div>' +
        '<div class="quote-price">' + (isNum(quote.price) ? quote.price.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : '—') + '</div>' +
        '<div class="quote-change is-' + tone + '">' + (isNum(quote.changePct) ? (quote.changePct > 0 ? '+' : '') + quote.changePct.toFixed(2) + '%' : '—') + '</div>' +
        '</div>';
    }).join('') + '</div>' +
      (extras.length ? '<div class="mini-metrics">' + extras.join('') + '</div>' : '');
  }

  const shIndex = pickNumber(market, ['sh_index', 'sh_close', 'sh.price', 'shanghai', 'index_sh']);
  const szIndex = pickNumber(market, ['sz_index', 'sz_close', 'sz.price', 'shenzhen', 'index_sz']);
  const amount = pickNumber(market, ['amount', 'turnover', 'total_amount', 'amount_est']);
  const upCount = pickNumber(market, ['up_count', 'up', 'advance']);
  const downCount = pickNumber(market, ['down_count', 'down', 'decline']);
  const items = [];
  if (shIndex != null) items.push({ label: '上证指数', value: num(shIndex, 2) });
  if (szIndex != null) items.push({ label: '深证成指', value: num(szIndex, 2) });
  if (amount != null) items.push({ label: '全市场成交额', value: (amount / 1e8).toFixed(1), unit: '亿元' });
  if (upCount != null || downCount != null) {
    items.push({
      label: '上涨 / 下跌',
      valueHtml: '<span class="is-up">' + (upCount == null ? '—' : int(upCount)) + '</span> / <span class="is-down">' +
        (downCount == null ? '—' : int(downCount)) + '</span>',
    });
  }
  if (items.length) return kpiGrid(items);

  const date = pickValue(market, ['as_of', 'date', 'trade_date']);
  if (date) {
    return '<div class="mini-metrics"><span>数据日期 <b>' + esc(dateFull(date)) + '</b></span>' +
      '<span class="muted">市场聚合字段未返回，等待同步任务填充。</span></div>';
  }
  return stateEmpty('暂无市场快照', '最近一次行情同步尚未发布，或后端未返回市场聚合字段。');
}

function screenerBlock(data, assetsData, assetsError) {
  const stats = normalizeAssetStats(data, assetsData);
  const hasData = stats.some((stat) => isNum(stat.passed) || isNum(stat.total));
  if (!hasData) {
    return {
      body: stateEmpty('暂无筛选结果', '运行筛选同步后，这里会显示四类资产的通过数。'),
      foot: '',
    };
  }
  const rows = ASSET_ORDER.map((asset) => stats.find((stat) => stat.asset === asset) || { asset }).map((stat) => {
    const meta = ASSETS[stat.asset] || { full: stat.asset };
    const passed = isNum(stat.passed) ? stat.passed : null;
    const total = isNum(stat.total) ? stat.total : null;
    const rate = passed != null && total ? Math.min(100, (passed / total) * 100) : null;
    return '<a class="asset-row" href="#/screener">' +
      '<span class="asset-row-name">' + esc(stat.label || meta.full) + '</span>' +
      '<span class="asset-row-num">' + (passed == null ? '—' : passed.toLocaleString('zh-CN')) +
      '<small> / ' + (total == null ? '—' : total.toLocaleString('zh-CN')) + '</small></span>' +
      '<span class="asset-row-bar">' + (rate == null ? '' : '<i style="width:' + rate.toFixed(1) + '%"></i>') + '</span>' +
      '<span class="asset-row-score">均分 ' + (isNum(stat.avg_score) ? stat.avg_score.toFixed(1) : '—') + '</span>' +
      '</a>';
  }).join('');
  return {
    body: '<p class="metric-caption">通过硬过滤 / 全部标的 · 点击进入筛选页</p>' +
      '<div class="asset-list">' + rows + '</div>' +
      (assetsError && !data ? '<div class="inline-alert">资产统计接口异常，显示的是总览里的缓存口径。</div>' : ''),
    foot: sourceFoot({ as_of: (assetsData && assetsData.as_of) || pickValue(data && data.screener, ['as_of']) }),
  };
}

function trackBlock(track) {
  const source = isObj(track) ? track : {};
  const etf = isObj(source.etf) ? source.etf : {};
  const groups = arr(source.groups).length ? arr(source.groups) : arr(etf.groups);
  const signalItems = arr(source.signal_items).length ? arr(source.signal_items) : arr(source.signals_items);
  const date = pickValue(source, ['flow_date', 'date', 'trade_date']) || pickValue(etf, ['date', 'flow_date']);
  const groupsAmount = groups.reduce((sum, group) => sum + (isNum(group && group.amount_est) ? group.amount_est : 0), 0);
  const netFlow = pickNumber(source, ['net_flow', 'amount_est', 'net_amount']) ??
    (groups.length ? groupsAmount : null) ??
    pickNumber(etf, ['net_flow', 'amount_est']);
  let signalCount = null;
  if (Array.isArray(source.signal_items)) signalCount = source.signal_items.length;
  else if (Array.isArray(source.signals)) signalCount = source.signals.length;
  else signalCount = pickNumber(source, ['signal_count', 'signals']);
  const l1 = signalItems.filter((item) => item && String(item.level).toUpperCase() === 'L1').length;
  const l2 = signalItems.filter((item) => item && String(item.level).toUpperCase() === 'L2').length;
  const l2Groups = groups.filter((group) => group && String(group.signal).toUpperCase() === 'L2').length;

  const cards = [];
  cards.push({ label: '最新交易日', value: date ? dateFull(date) : '—' });
  cards.push({
    label: 'ETF 估算净申赎',
    value: netFlow == null ? '—' : (netFlow / 1e8).toFixed(2),
    unit: '亿元',
    tone: isNum(netFlow) ? (netFlow > 0 ? 'up' : netFlow < 0 ? 'down' : '') : '',
    sub: groups.length ? '按金额前 ' + groups.length + ' 组汇总' : '全市场合计',
  });
  const clueTotal = signalCount != null ? signalCount : (signalItems.length || null);
  if (clueTotal != null) {
    cards.push({
      label: '近期推断线索',
      value: clueTotal,
      unit: '条',
      sub: 'L1 弱推断 / L2 中推断',
    });
  }
  if (groups.length) {
    cards.push({ label: '覆盖指数组', value: groups.length, unit: '组' });
  }

  if (!date && netFlow == null && signalCount == null && !groups.length) {
    return { body: stateEmpty('暂无追踪数据', '同步 ETF 份额与龙虎榜后，这里会出现最新信号。'), foot: '' };
  }
  return {
    body: kpiGrid(cards),
    foot: sourceFoot({ as_of: date || (etf && etf.date) }),
  };
}

function overlapBlock(overlap) {
  const source = isObj(overlap) ? overlap : {};
  const weightDate = pickValue(source, ['weight_date', 'date', 'as_of']);
  const indices = arr(source.indices).filter((item) => !isObj(item) || item.in_matrix !== false);
  const matrixIndices = arr(source.matrix_codes || source.codes);
  const pairCount = pickNumber(source, ['pair_count', 'pairs', 'count']) ??
    (Array.isArray(source.items) ? source.items.length : null);
  const maxOverlap = pickNumber(source, ['max_sigma_min', 'max_overlap', 'top_sigma_min']);
  const avgOverlap = pickNumber(source, ['avg_sigma_min', 'avg_overlap', 'mean']);
  const cards = [];
  cards.push({ label: '权重日期', value: weightDate ? dateFull(weightDate) : '—' });
  const indexCount = indices.length || matrixIndices.length;
  if (indexCount) cards.push({ label: '指数数量', value: indexCount, unit: '只' });
  if (pairCount != null) cards.push({ label: '指数组合数', value: pairCount, unit: '对' });
  if (maxOverlap != null) cards.push({ label: '最高权重重叠 Σmin', value: ratioPct(maxOverlap, 1) });
  if (avgOverlap != null) cards.push({ label: '平均 Σmin', value: ratioPct(avgOverlap, 1) });

  if (!weightDate && !indexCount && pairCount == null) {
    return { body: stateEmpty('暂无重叠数据', '同步指数月末权重后，这里会显示重叠矩阵摘要。'), foot: '' };
  }
  return {
    body: kpiGrid(cards),
    foot: sourceFoot({ as_of: weightDate }) + '<a class="card-link" href="#/overlap">查看矩阵 →</a>',
  };
}

function sourceList(sources) {
  const list = arr(sources).filter(isObj);
  if (!list.length) return stateEmpty('暂无数据源状态', '后端未返回 source_status。');
  return '<div class="source-grid">' + list.map((source) => {
    const stale = !!source.stale;
    const failed = !!source.error;
    return '<div class="source-item' + (stale ? ' is-stale' : '') + (failed ? ' is-error' : '') + '">' +
      '<div class="source-head"><span class="source-name">' + esc(source.name || source.id || '未知来源') + '</span>' +
      (failed ? '<span class="badge badge-bad">异常</span>' : stale ? staleTag(true) : '<span class="badge badge-good">正常</span>') + '</div>' +
      '<dl class="source-meta">' +
      '<div><dt>数据日期</dt><dd title="' + esc(dateFull(source.data_date)) + '">' + esc(dateFull(source.data_date)) + '</dd></div>' +
      '<div><dt>最近成功</dt><dd title="' + esc(source.last_ok_at ? stamp(source.last_ok_at) : '') + '">' + esc(source.last_ok_at ? stamp(source.last_ok_at) : '—') + '</dd></div>' +
      '<div><dt>延迟</dt><dd>' + (isNum(source.latency_ms) ? source.latency_ms + ' ms' : '—') + '</dd></div>' +
      '</dl>' +
      (source.error ? '<p class="source-error" title="' + esc(source.error) + '">' + esc(source.error) + '</p>' : '') +
      '</div>';
  }).join('') + '</div>';
}

function jobsTable(jobs) {
  const list = arr(jobs).filter(isObj).slice(0, 8);
  if (!list.length) return stateEmpty('暂无运行中的任务', '最近没有排队或运行中的后台任务。');
  return '<div class="job-list">' + list.map((job) => (
    '<div class="job-item">' +
    '<div class="job-main"><span class="mono">' + esc(job.job || job.name || 'task') + '</span>' +
    '<span class="muted">#' + esc(job.id == null ? '—' : job.id) + '</span></div>' +
    '<div class="job-side">' + statusBadge(job.status) +
    '<span class="muted">' + esc(job.started_at ? stamp(job.started_at) : '') + '</span></div>' +
    '</div>'
  )).join('') + '</div>';
}

function genericExtras(block) {
  if (!isObj(block)) return '';
  const skip = new Set([
    'as_of', 'date', 'trade_date', 'generated_at', 'weight_date', 'flow_date',
    'items', 'indices', 'assets', 'groups', 'pair', 'signals', 'signal_items',
    'amount', 'turnover', 'total_amount', 'up_count', 'down_count', 'up', 'down', 'advance', 'decline',
  ]);
  const rows = [];
  Object.keys(block).forEach((key) => {
    if (skip.has(key)) return;
    const value = block[key];
    if (!isNum(value) && typeof value !== 'string') return;
    rows.push('<div class="mini-metric"><span>' + esc(humanizeKey(key)) + '</span><b>' +
      (isNum(value) ? num(value, 2) : esc(value)) + '</b></div>');
  });
  if (!rows.length) return '';
  return '<div class="mini-metrics">' + rows.slice(0, 6).join('') + '</div>';
}

function normalizeForGlobalDates(data) {
  const screener = isObj(data.screener) ? data.screener : {};
  const track = isObj(data.track) ? data.track : {};
  const overlap = isObj(data.overlap) ? data.overlap : {};
  const market = isObj(data.market) ? data.market : {};
  setGlobalDates({
    market: pickValue(market, ['as_of', 'date', 'trade_date']) || pickValue(data.meta || {}, ['as_of']),
    screen: pickValue(screener, ['as_of', 'date']),
    track: pickValue(track, ['flow_date', 'date', 'trade_date']) || pickValue(track.etf || {}, ['date']),
    overlap: pickValue(overlap, ['weight_date', 'date', 'as_of']),
  });
  const sources = arr(data.sources);
  setStaleFlag(sources.some((source) => source && source.stale));
}

export function mount(root, ctx) {
  const state = {
    overview: null,
    overviewError: null,
    overviewLoading: true,
    assets: null,
    assetsError: null,
    assetsLoading: true,
    seq: { overview: 0, assets: 0 },
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">总览</h1><p class="page-sub">市场温度、网格标的筛选、ETF 主力追踪与指数重叠的一站式视图</p></div>' +
    '  <div class="page-actions"><button type="button" class="btn" data-action="refresh">' +
    '    <span class="refresh-icon" aria-hidden="true">↻</span>刷新</button></div>' +
    '</div>' +
    '<div class="ov-market-row">' +
    '  <div class="ov-slot" id="ov-market"></div>' +
    '</div>' +
    '<div class="ov-row-3">' +
    '  <div class="ov-slot" id="ov-screener"></div>' +
    '  <div class="ov-slot" id="ov-track"></div>' +
    '  <div class="ov-slot" id="ov-overlap"></div>' +
    '</div>' +
    '<div class="ov-bottom">' +
    '  <div class="ov-slot" id="ov-sources"></div>' +
    '  <div class="ov-slot" id="ov-jobs"></div>' +
    '</div>' +
    '<div class="quick-links">' +
    '  <a class="quick-card" href="#/screener"><span class="quick-kicker">筛</span><b>网格筛选</b><small>四类资产硬过滤与打分</small></a>' +
    '  <a class="quick-card" href="#/grid"><span class="quick-kicker">析</span><b>网格分析</b><small>单票参数、回测与扫描</small></a>' +
    '  <a class="quick-card" href="#/backtest"><span class="quick-kicker">测</span><b>5分钟回测</b><small>5m 撮合与参数高原</small></a>' +
    '  <a class="quick-card" href="#/track"><span class="quick-kicker">追</span><b>主力追踪</b><small>ETF 申赎与龙虎榜</small></a>' +
    '  <a class="quick-card" href="#/overlap"><span class="quick-kicker">叠</span><b>ETF 重叠</b><small>指数成分与权重矩阵</small></a>' +
    '</div>';

  const marketEl = root.querySelector('#ov-market');
  const screenerEl = root.querySelector('#ov-screener');
  const trackEl = root.querySelector('#ov-track');
  const overlapEl = root.querySelector('#ov-overlap');
  const sourcesEl = root.querySelector('#ov-sources');
  const jobsEl = root.querySelector('#ov-jobs');

  function renderBlock(el, card) {
    if (!el) return;
    el.innerHTML = card;
  }

  function loadingCards() {
    [marketEl, screenerEl, trackEl, overlapEl].forEach((el) => {
      renderBlock(el, sectionCard({
        title: el === marketEl ? '市场' : el === screenerEl ? '筛选' : el === trackEl ? '主力追踪' : 'ETF 重叠',
        body: stateLoading('正在加载…', 'cards'),
      }));
    });
    renderBlock(sourcesEl, sectionCard({ title: '数据源状态', body: stateLoading('正在加载…', 'table') }));
    renderBlock(jobsEl, sectionCard({ title: '最近任务', body: stateLoading('正在加载…', 'lines') }));
  }

  function renderOverview() {
    const data = state.overview || {};
    const meta = (state.overviewMeta || {});
    const market = isObj(data.market) ? data.market : {};
    const track = isObj(data.track) ? data.track : {};
    const overlap = isObj(data.overlap) ? data.overlap : {};

    if (state.overviewError && !state.overview) {
      const msg = stateError(state.overviewError, 'overview', '总览聚合加载失败');
      [marketEl, trackEl, overlapEl].forEach((el) => renderBlock(el, sectionCard({ title: '加载失败', body: msg })));
      renderBlock(sourcesEl, sectionCard({ title: '数据源状态', body: stateError(state.overviewError, 'overview', '数据源状态加载失败') }));
      renderBlock(jobsEl, sectionCard({ title: '最近任务', body: stateError(state.overviewError, 'overview', '任务列表加载失败') }));
    } else {
      const trackView = trackBlock(track);
      const overlapView = overlapBlock(overlap);
      renderBlock(marketEl, sectionCard({
        title: '市场',
        subtitle: '指数快照与全市场成交',
        body: marketMetrics(market) + genericExtras(market),
        foot: sourceFoot({
          as_of: (meta && meta.as_of) || pickValue(market, ['as_of', 'date', 'trade_date']),
          generated_at: meta && meta.generated_at,
          source: (meta && meta.source) || pickValue(market, ['source']),
        }),
      }));

      renderBlock(trackEl, sectionCard({
        title: '主力追踪',
        subtitle: 'ETF 一级市场申赎推断线索',
        body: trackView.body,
        foot: trackView.foot,
        actions: '<a class="card-link" href="#/track">进入追踪 →</a>',
      }));

      renderBlock(overlapEl, sectionCard({
        title: 'ETF 重叠',
        subtitle: '月末权重口径的指数重叠',
        body: overlapView.body,
        foot: overlapView.foot,
      }));
    }

    // 筛选区块可独立使用 /screener/assets 兜底
    if (state.screenerFallback) {
      const block = screenerBlock(state.overview && state.overview.screener, state.assets, state.assetsError);
      renderBlock(screenerEl, sectionCard({
        title: '筛选',
        subtitle: '硬过滤通过数与池内均分',
        body: block.body,
        foot: block.foot,
        actions: '<a class="card-link" href="#/screener">进入筛选 →</a>',
      }));
    }

    if (!(state.overviewError && !state.overview)) {
      renderBlock(sourcesEl, sectionCard({
        title: '数据源状态',
        subtitle: arr(data.sources).length ? '展示各数据源的数据日期与过期标记' : '',
        body: sourceList(data.sources),
        foot: meta.generated_at ? '生成于 ' + esc(stamp(meta.generated_at)) : '',
        actions: '<a class="card-link" href="#/ops">运维详情 →</a>',
      }));
      renderBlock(jobsEl, sectionCard({
        title: '最近任务',
        subtitle: '排队 / 运行中的后台任务',
        body: jobsTable(data.running_jobs),
        actions: '<a class="card-link" href="#/ops">全部任务 →</a>',
      }));
      normalizeForGlobalDates(data);
    }
  }

  async function loadOverview() {
    const seq = ++state.seq.overview;
    state.overviewLoading = true;
    if (!state.overview) loadingCards();
    try {
      const { data, meta } = await api.overview({ signal: ctx.signal });
      if (seq !== state.seq.overview) return;
      state.overview = isObj(data) ? data : {};
      state.overviewMeta = meta;
      state.overviewError = null;
    } catch (error) {
      if (isAbortError(error)) return;
      if (seq !== state.seq.overview) return;
      state.overviewError = error;
    } finally {
      if (seq === state.seq.overview) {
        state.overviewLoading = false;
        renderOverview();
      }
    }
  }

  async function loadAssets() {
    const seq = ++state.seq.assets;
    state.assetsLoading = true;
    try {
      const { data, meta } = await api.screenerAssets({ signal: ctx.signal });
      if (seq !== state.seq.assets) return;
      state.assets = isObj(data) ? data : null;
      state.assetsError = null;
      state.screenerFallback = true;
      state.assetsMeta = meta;
    } catch (error) {
      if (isAbortError(error)) return;
      if (seq !== state.seq.assets) return;
      state.assetsError = error;
    } finally {
      if (seq === state.seq.assets) {
        state.assetsLoading = false;
        renderOverview();
      }
    }
  }

  async function refreshAll() {
    const button = root.querySelector('[data-action="refresh"]');
    if (button) {
      button.disabled = true;
      button.classList.add('is-busy');
    }
    await Promise.allSettled([loadOverview(), loadAssets()]);
    if (button) {
      button.disabled = false;
      button.classList.remove('is-busy');
    }
    if (state.overviewError && state.overview) toast('刷新失败，保留上次成功结果', 'warn');
  }

  root.addEventListener('click', (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    if (target.closest('[data-action="refresh"]')) {
      refreshAll();
      return;
    }
    const retry = target.closest('[data-retry]');
    if (retry) {
      const key = retry.getAttribute('data-retry');
      if (key === 'overview') loadOverview();
      else if (key === 'assets') loadAssets();
    }
  });

  state.screenerFallback = true;
  loadingCards();
  loadOverview();
  loadAssets();

  return { destroy() { /* 请求由路由 signal 统一中止 */ } };
}
