/**
 * #/grid 网格分析与 5 分钟回测工作台：
 * - 第一排：① 个人账户费用（不含在佣金内） + ② 区间上下限与止损控制；
 * - 第二排：③ 标的代码与基础信息（独立宽卡片，展示网格筛选表头全部核心指标）；
 * - 第三排：参数 K 获取工作台（直接集成 5 分钟单次回测、参数高原与 TPE 参数搜索）。
 */

import { api, isAbortError } from '../api.js';
import {
  esc, isNum, isObj, arr, obj, num, int, price, pct, ratioPct, signedPct, money, days,
  dateFull, MISSING,
} from '../format.js';
import {
  kpiGrid, badge, inlineNotice, toast, setGlobalDates,
} from '../ui.js';
import { installMemory, saveValue } from '../memory.js';
import { mount as mountBacktest } from './backtest.js';

function firstNum(source, keys) {
  if (!isObj(source)) return null;
  for (const key of keys) {
    if (isNum(source[key])) return source[key];
  }
  return null;
}

function guessAsset(code) {
  const digits = String(code || '').replace(/^[a-z]+[.:]?/i, '');
  if (/^(51|52|56|58|15|16)/.test(digits)) return 'etf';
  if (/^(11|12)/.test(digits)) return 'cb';
  return 'stock';
}

const ASSET_LABELS = { stock: '股票', etf: 'ETF', cb: '可转债' };
const ACCOUNT_PROFILES_KEY = 'finhub.account_profiles.v1';
const RECENT_CODES_KEY = 'finhub.grid_recent_codes.v1';
const RECENT_CODES_MAX = 5;

function loadRecentCodes() {
  try {
    const raw = localStorage.getItem(RECENT_CODES_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item) => item && typeof item.code === 'string' && item.code.trim())
      .slice(0, RECENT_CODES_MAX);
  } catch (_) {
    return [];
  }
}

function saveRecentCode(code, name = '') {
  const cleanCode = String(code || '').trim();
  if (!cleanCode) return loadRecentCodes();
  const norm = cleanCode.toUpperCase();
  const cleanName = String(name || '').trim();
  const prev = loadRecentCodes();
  const existing = prev.find((item) => item.code.toUpperCase() === norm);
  const next = [
    { code: cleanCode, name: cleanName || (existing && existing.name) || '' },
    ...prev.filter((item) => item.code.toUpperCase() !== norm),
  ].slice(0, RECENT_CODES_MAX);
  try {
    localStorage.setItem(RECENT_CODES_KEY, JSON.stringify(next));
  } catch (_) {}
  return next;
}

function defaultProfileFor(code) {
  const asset = guessAsset(code);
  if (asset === 'etf' || asset === 'cb') {
    return { fee_pct: 0.025, min_fee: 1, stamp_tax_pct: 0, transfer_fee_pct: 0 };
  }
  const raw = String(code || '').trim().toLowerCase();
  const isSh = raw.startsWith('sh') || raw.replace(/^[a-z]+[.:]?/i, '').startsWith('6');
  return { fee_pct: 0.025, min_fee: 5, stamp_tax_pct: 0.05, transfer_fee_pct: isSh ? 0.001 : 0 };
}

function loadAccountProfiles() {
  try {
    const raw = localStorage.getItem(ACCOUNT_PROFILES_KEY);
    const parsed = raw ? JSON.parse(raw) : null;
    return isObj(parsed) ? parsed : {};
  } catch (_) {
    return {};
  }
}

function saveAccountProfile(asset, profile) {
  try {
    const all = loadAccountProfiles();
    all[asset] = {
      fee_pct: profile.fee_pct,
      min_fee: profile.min_fee,
      stamp_tax_pct: profile.stamp_tax_pct,
      transfer_fee_pct: profile.transfer_fee_pct,
    };
    localStorage.setItem(ACCOUNT_PROFILES_KEY, JSON.stringify(all));
  } catch (_) {}
}

function pctDisplay(val, digits = 1) {
  if (!isNum(val)) return MISSING;
  return pct(val, digits);
}

function ratioDisplay(val, digits = 2) {
  if (!isNum(val)) return MISSING;
  return ratioPct(val, digits);
}

function buildScreenerMetricsView(result, screenRow, payload) {
  const quote = obj(result && result.quote);
  const vol = obj(result && result.volatility);
  const liq = obj(result && result.liquidity);
  const trend = obj(result && result.trend);
  const main = obj(result && result.main_grid);
  const row = obj(screenRow);

  const curPrice = firstNum(quote, ['price', 'close']) ?? firstNum(row, ['close']);
  const changePct = firstNum(quote, ['change_pct']) ?? firstNum(row, ['change_pct']);
  const volAnn = firstNum(vol, ['vol_ann_pct', 'vol_ann']) ?? firstNum(row, ['vol_ann']);
  const atrPct = firstNum(vol, ['atr_pct']) ?? firstNum(row, ['atr_pct']);
  const amp20 = firstNum(row, ['amp20']);
  const halfLife = firstNum(row, ['half_life']);
  const adfP = firstNum(row, ['adf_p']);
  const hurst = firstNum(row, ['hurst']) ?? firstNum(trend, ['hurst']);
  const adx = firstNum(row, ['adx']) ?? firstNum(trend, ['adx']);
  const chWidth = firstNum(row, ['ch_width']);
  const crossings = firstNum(row, ['crossings']);
  const slopeAnn = firstNum(row, ['slope_ann']);
  const avgAmount = firstNum(row, ['avg_amount']) ?? firstNum(liq, ['avg_amount']);
  const turnover = firstNum(row, ['turnover']) ?? firstNum(quote, ['turnover']);
  const limitRatio = firstNum(row, ['limit_ratio']);
  const suspendRatio = firstNum(row, ['suspend_ratio']);
  const score = firstNum(row, ['score']) ?? firstNum(result, ['fit_score']);
  const lotCost = isNum(curPrice) ? curPrice * 100 : null;
  const rangeText = isNum(main.lower) && isNum(main.upper)
    ? price(main.lower, 3) + ' ~ ' + price(main.upper, 3)
    : (isNum(row.p20) && isNum(row.p80) ? price(row.p20, 3) + ' ~ ' + price(row.p80, 3) : MISSING);

  const titleLine =
    '<div class="grid-stock-head">' +
    '  <div class="grid-stock-title">' +
    '    <h3>' + esc(quote.name || row.name || payload.code) + '</h3>' +
    '    <span class="mono">' + esc(quote.code || payload.code) + '</span>' +
    (quote.exchange ? badge(quote.exchange, 'idle') : '') +
    (row.grade && row.grade !== '-' ? badge(row.grade + ' 级', row.grade === 'A' ? 'good' : 'mid') : '') +
    (liq.grade ? badge('流动性 ' + liq.grade, liq.grade === '好' ? 'good' : liq.grade === '中' ? 'mid' : 'bad') : '') +
    '  </div>' +
    '  <div class="grid-stock-meta">' +
    '    <span>现价 <b>' + esc(isNum(curPrice) ? price(curPrice, 3) : MISSING) + '</b></span>' +
    '    <span class="' + (isNum(changePct) ? (changePct > 0 ? 'is-up' : changePct < 0 ? 'is-down' : '') : '') + '">涨跌 <b>' +
    esc(isNum(changePct) ? signedPct(changePct, 2) : MISSING) + '</b></span>' +
    '    <span>数据日期 <b>' + esc(result && result.as_of ? dateFull(result.as_of) : (row.as_of ? dateFull(row.as_of) : MISSING)) + '</b></span>' +
    '  </div>' +
    '</div>';

  const items = [
    { label: '年化波动 HV', value: pctDisplay(volAnn, 1) },
    { label: 'ATR(14)%', value: pctDisplay(atrPct, 2) },
    { label: '20日振幅', value: pctDisplay(amp20, 2) },
    { label: 'OU 半衰期', value: isNum(halfLife) ? days(halfLife, 1) : MISSING },
    { label: 'ADF p值', value: isNum(adfP) ? num(adfP, 3) : MISSING },
    { label: 'Hurst 指数', value: isNum(hurst) ? num(hurst, 3) : MISSING },
    { label: 'ADX 趋势', value: isNum(adx) ? num(adx, 1) : MISSING },
    { label: '通道宽度', value: pctDisplay(chWidth, 1) },
    { label: '穿越次数', value: isNum(crossings) ? int(crossings) + ' 次' : MISSING },
    { label: '年化斜率', value: isNum(slopeAnn) ? signedPct(slopeAnn, 1) : MISSING },
    { label: '20日均成交额', value: isNum(avgAmount) ? money(avgAmount) : MISSING },
    { label: '换手率', value: ratioDisplay(turnover, 2) },
    { label: '涨跌停占比', value: ratioDisplay(limitRatio, 2) },
    { label: '停牌占比', value: ratioDisplay(suspendRatio, 2) },
    { label: '1手(100股)金额', value: isNum(lotCost) ? money(lotCost) : MISSING },
    { label: '参考区间', value: rangeText },
    { label: '适配/筛选分', value: isNum(score) ? num(score, 1) + ' 分' : MISSING },
  ];

  return titleLine + kpiGrid(items);
}

export function mount(root, ctx) {
  const params = (ctx && ctx.params) || {};
  const requestedCode = String(params.code || '').trim();
  const safeCode = /^[A-Za-z0-9._-]{2,12}$/.test(requestedCode) ? requestedCode : '';
  const autorunRequested = String(params.autorun || '') === '1' || params.autorun === true;

  const state = {
    btMounted: null,
    result: null,
    screenRow: null,
    resultError: null,
    resultLoading: false,
    lastPayload: null,
    bt5mLatest: null,
    seq: 0,
  };

  root.innerHTML =
    '<div class="page-head">' +
    '  <div><h1 class="page-title">网格分析与 5 分钟回测</h1>' +
    '  <p class="page-sub">左侧填写标的代码、账户费用与区间控制；右侧实时展示标的筛选全维指标；下方运行 5 分钟回测、参数高原与 TPE 寻优。</p></div>' +
    '</div>' +
    '<div id="grid-autorun-note"></div>' +
    '<div class="grid-hero-layout">' +
    '  <form id="grid-form" class="card form-card grid-sidebar-form" autocomplete="off" novalidate>' +
    '    <div class="grid-side-section">' +
    '      <h2 class="grid-side-title">① 标的代码</h2>' +
    '      <div class="grid-code-row">' +
    '        <div class="field field-code"><label class="field-label" for="g-code">标的代码</label>' +
    '          <input id="g-code" name="code" class="input" type="text" list="g-code-list" placeholder="如 600000 / 510300" maxlength="12" value="600000" required>' +
    '          <datalist id="g-code-list"></datalist></div>' +
    '        <div class="field field-actions"><button type="submit" class="btn btn-primary" id="g-submit">获取标的</button></div>' +
    '      </div>' +
    '      <div id="g-recent-codes" class="chips chips-sm" style="margin-top:8px"></div>' +
    '    </div>' +
    '    <div class="grid-side-section">' +
    '      <details id="g-account-details" class="grid-account-details">' +
    '        <summary class="grid-side-title grid-account-summary">② 个人账户费用 <span id="g-account-brief" class="muted"></span></summary>' +
    '        <div class="grid-group-fields grid-group-fields-2" style="margin-top:8px">' +
    '          <div class="field"><label class="field-label" for="g-fee">单边佣金（%）</label>' +
    '            <input id="g-fee" name="fee_pct" class="input" type="number" min="0" max="0.3" step="0.005" value="0.025" data-no-memory></div>' +
    '          <div class="field"><label class="field-label" for="g-min-fee">最低佣金（元）</label>' +
    '            <input id="g-min-fee" name="min_fee" class="input" type="number" min="0" max="100" step="0.1" value="5" data-no-memory></div>' +
    '          <div class="field"><label class="field-label" for="g-stamp-tax">卖出印花税（%）</label>' +
    '            <input id="g-stamp-tax" name="stamp_tax_pct" class="input" type="number" min="0" max="1" step="0.01" value="0.05" data-no-memory></div>' +
    '          <div class="field"><label class="field-label" for="g-transfer-fee">过户费（%）</label>' +
    '            <input id="g-transfer-fee" name="transfer_fee_pct" class="input" type="number" min="0" max="1" step="0.001" value="0.001" data-no-memory></div>' +
    '        </div>' +
    '      </details>' +
    '    </div>' +
    '    <div class="grid-side-section">' +
    '      <h2 class="grid-side-title">③ 区间上下限与止损控制</h2>' +
    '      <div class="grid-group-fields grid-group-fields-2">' +
    '        <div class="field grid-span-2"><label class="field-label" for="g-band-mode">自动区间算法（留空上下限时生效）</label>' +
    '          <select id="g-band-mode" name="band_mode" class="select">' +
    '            <option value="pct_250" selected>近 250 日分位箱体（P15~P85 ± 0.5ATR）</option>' +
    '            <option value="median_atr">60 日中位数 ± 3×ATR（波动率自适应）</option>' +
    '            <option value="60d_hl">近 60 日高低极值（原有算法）</option>' +
    '          </select></div>' +
    '        <div class="field"><label class="field-label" for="g-lower">网格下限（元）</label>' +
    '          <input id="g-lower" name="lower" class="input" type="number" min="0" step="0.01" placeholder="自动"></div>' +
    '        <div class="field"><label class="field-label" for="g-upper">网格上限（元）</label>' +
    '          <input id="g-upper" name="upper" class="input" type="number" min="0" step="0.01" placeholder="自动"></div>' +
    '        <div class="field grid-span-2"><label class="field-label" for="g-stop">破网止损（%，0=关闭）</label>' +
    '          <input id="g-stop" name="stop_loss_pct" class="input" type="number" min="0" max="50" step="1" value="5"></div>' +
    '      </div>' +
    '      <p class="form-hint">单网格 · 每次固定 1 手（100 股）· 底仓按现价对应格数自动配置。</p>' +
    '    </div>' +
    '  </form>' +
    '  <section class="card grid-stock-card" id="grid-stock-card">' +
    '    <header class="card-head"><div class="card-head-main">' +
    '      <h2 class="card-title">标的基础信息与筛选指标</h2>' +
    '      <p class="card-sub">由后端行情与网格筛选表接口实时获取，涵盖波动率、均值回归、趋势与流动性全维指标</p>' +
    '    </div></header>' +
    '    <div class="card-body">' +
    '      <div id="grid-stock-info" class="grid-stock-info-main">' +
    '        <span class="muted">在左侧输入标的代码并点击「获取标的」，右侧将展示该标的的全部基础指标。</span>' +
    '      </div>' +
    '    </div>' +
    '  </section>' +
    '</div>' +
    '<div id="grid-5m-workspace"></div>' +
    '<section class="card grid-summary-card" id="grid-summary"></section>';

  const form = root.querySelector('#grid-form');
  const stockInfoEl = root.querySelector('#grid-stock-info');
  const btWorkspace = root.querySelector('#grid-5m-workspace');
  const summaryEl = root.querySelector('#grid-summary');
  const submitBtn = root.querySelector('#g-submit');
  const codeInput = root.querySelector('#g-code');
  const codeListEl = root.querySelector('#g-code-list');
  const recentCodesEl = root.querySelector('#g-recent-codes');
  const accountDetails = root.querySelector('#g-account-details');
  const accountBrief = root.querySelector('#g-account-brief');

  const routeMemory = installMemory(root, { route: 'grid', pinned: safeCode ? ['g-code'] : [] });
  if (codeInput && safeCode) {
    codeInput.value = safeCode;
    saveValue('g-code', safeCode, 'grid');
  }

  const feeInput = root.querySelector('#g-fee');
  const minFeeInput = root.querySelector('#g-min-fee');
  const stampInput = root.querySelector('#g-stamp-tax');
  const transferInput = root.querySelector('#g-transfer-fee');
  function applyAccountProfile(code) {
    const asset = guessAsset(code);
    const defaults = defaultProfileFor(code);
    const saved = loadAccountProfiles()[asset];
    const profile = isObj(saved)
      ? {
        fee_pct: isNum(saved.fee_pct) ? saved.fee_pct : defaults.fee_pct,
        min_fee: isNum(saved.min_fee) ? saved.min_fee : defaults.min_fee,
        stamp_tax_pct: isNum(saved.stamp_tax_pct) ? saved.stamp_tax_pct : defaults.stamp_tax_pct,
        transfer_fee_pct: asset === 'stock'
          ? (isNum(saved.transfer_fee_pct) && saved.transfer_fee_pct !== 0.001 && saved.transfer_fee_pct !== 0 ? saved.transfer_fee_pct : defaults.transfer_fee_pct)
          : (isNum(saved.transfer_fee_pct) ? saved.transfer_fee_pct : defaults.transfer_fee_pct),
      }
      : defaults;
    if (feeInput) feeInput.value = String(profile.fee_pct);
    if (minFeeInput) minFeeInput.value = String(profile.min_fee);
    if (stampInput) stampInput.value = String(profile.stamp_tax_pct);
    if (transferInput) transferInput.value = String(profile.transfer_fee_pct);
  }
  applyAccountProfile(codeInput ? codeInput.value : safeCode);

  const ACCOUNT_DONE_KEY = 'finhub.account_configured.v1';
  function updateAccountBrief() {
    if (!accountBrief) return;
    const f = readForm();
    const label = ASSET_LABELS[guessAsset(f.code)] || '股票';
    accountBrief.textContent =
      '（' + label + ' · 佣金 ' + f.fee_pct + '% · 最低 ' + f.min_fee + '元 · 印花税 ' + f.stamp_tax_pct + '% · 过户 ' + f.transfer_fee_pct + '%）';
  }
  function renderRecentCodes() {
    const list = loadRecentCodes();
    if (codeListEl) {
      codeListEl.innerHTML = list.map((item) => (
        '<option value="' + esc(item.code) + '">' + esc(item.name ? item.code + ' ' + item.name : item.code) + '</option>'
      )).join('');
    }
    if (recentCodesEl) {
      if (!list.length) {
        recentCodesEl.innerHTML = '';
        recentCodesEl.style.display = 'none';
        return;
      }
      const currentNorm = String(codeInput ? codeInput.value : '').trim().toUpperCase();
      recentCodesEl.style.display = '';
      recentCodesEl.innerHTML = '<span class="muted" style="font-size:12px;align-self:center;">最近：</span>' + list.map((item) => {
        const active = item.code.toUpperCase() === currentNorm ? ' is-active' : '';
        const text = item.name ? item.code + ' ' + item.name : item.code;
        return '<button type="button" class="chip' + active + '" data-recent-code="' + esc(item.code) + '">' + esc(text) + '</button>';
      }).join('');
    }
  }
  renderRecentCodes();

  function markAccountConfigured() {
    try { localStorage.setItem(ACCOUNT_DONE_KEY, '1'); } catch (_) {}
  }
  if (accountDetails) {
    let configured = false;
    try { configured = localStorage.getItem(ACCOUNT_DONE_KEY) === '1'; } catch (_) {}
    accountDetails.open = !configured;
  }
  updateAccountBrief();

  function readForm() {
    const data = new FormData(form);
    const rawLower = String(data.get('lower') || '').trim();
    const rawUpper = String(data.get('upper') || '').trim();
    return {
      code: String(data.get('code') || '').trim(),
      capital: 100000,
      fee_pct: Number(data.get('fee_pct')),
      min_fee: Number(data.get('min_fee')),
      stamp_tax_pct: Number(data.get('stamp_tax_pct')),
      transfer_fee_pct: Number(data.get('transfer_fee_pct')),
      lower: rawLower === '' ? null : Number(rawLower),
      upper: rawUpper === '' ? null : Number(rawUpper),
      band_mode: String(data.get('band_mode') || 'pct_250'),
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

  function renderSummaryBoard() {
    if (!summaryEl) return;
    const current = readForm();
    const res = obj(state.result);
    const quote = obj(res.quote);
    const axis = obj(res.axis);
    const vol = obj(res.volatility);
    const main = obj(res.main_grid);

    const bt = obj(state.bt5mLatest);
    const btKind = bt.kind || '';
    const btData = obj(bt.data);
    const btCfg = obj(btData.config);
    const btLocked = obj(btData.locked);
    const btBest = obj(btData.best);
    const btBestGrid = obj(btData.grid_config);

    const curPrice = firstNum(quote, ['price', 'close']) ?? firstNum(state.screenRow, ['close']);
    const atrPct = firstNum(vol, ['atr_pct']) ?? firstNum(state.screenRow, ['atr_pct']);

    const autoLower = firstNum(btCfg, ['grid_lower', 'lower']) ?? firstNum(btBestGrid, ['grid_lower', 'lower']) ?? firstNum(main, ['lower']);
    const autoUpper = firstNum(btCfg, ['grid_upper', 'upper']) ?? firstNum(btBestGrid, ['grid_upper', 'upper']) ?? firstNum(main, ['upper']);
    const lower = isNum(current.lower) ? current.lower : autoLower;
    const upper = isNum(current.upper) ? current.upper : autoUpper;
    const boundTag = (isNum(current.lower) || isNum(current.upper))
      ? '含手动覆盖'
      : (current.band_mode === 'pct_250' ? '250日分位箱体' : current.band_mode === 'median_atr' ? '中位数±3ATR' : '60日高低极值');

    const midAxis = firstNum(axis, ['recommended', 'median60'])
      ?? ((isNum(lower) && isNum(upper)) ? (lower + upper) / 2 : null);
    const median60 = firstNum(axis, ['median60']);

    let kVal = null;
    let kSource = '日线默认估算';
    if (btKind === 'plateau' && isNum(btLocked.k)) {
      kVal = btLocked.k;
      kSource = '来自参数高原锁定';
    } else if (btKind === 'optimize' && isNum(obj(btBest.params).k)) {
      kVal = obj(btBest.params).k;
      kSource = '来自 TPE 参数搜索';
    } else if (btKind === 'run' && isNum(btCfg.k)) {
      kVal = btCfg.k;
      kSource = '来自 5 分钟单次回测';
    } else if (isNum(main.gap_pct) && isNum(atrPct) && atrPct > 0) {
      kVal = Math.round((main.gap_pct / atrPct) * 100) / 100;
    }

    const gapPct = firstNum(btCfg, ['gap_pct'])
      ?? firstNum(btBestGrid, ['gap_pct'])
      ?? (isNum(kVal) && isNum(atrPct) ? kVal * atrPct : firstNum(main, ['gap_pct']));

    let gridCount = firstNum(btCfg, ['buy_levels']) ?? firstNum(btBestGrid, ['buy_levels']);
    if (!isNum(gridCount) && isNum(lower) && isNum(upper) && upper > lower && isNum(gapPct) && gapPct > 0) {
      gridCount = Math.max(1, Math.round(Math.log(upper / lower) / Math.log(1 + gapPct / 100)));
    } else if (!isNum(gridCount)) {
      const levels = arr(main.levels);
      gridCount = levels.length > 1 ? levels.length - 1 : firstNum(main, ['grids']);
    }

    let baseGrids = null;
    if (isNum(lower) && isNum(upper) && isNum(curPrice) && isNum(gridCount) && gridCount > 0 && upper > lower) {
      const ratio = Math.min(1, Math.max(0, (upper - curPrice) / (upper - lower)));
      baseGrids = Math.round(gridCount * ratio);
    }

    const lotCost = isNum(curPrice) ? curPrice * 100 : null;
    const estCapital = firstNum(btCfg, ['capital_required'])
      ?? firstNum(btBestGrid, ['capital_required'])
      ?? (isNum(gridCount) && isNum(lower) && isNum(upper) ? gridCount * ((lower + upper) / 2) * 100 : null);
    const stopPrice = isNum(lower) && isNum(current.stop_loss_pct) && current.stop_loss_pct > 0
      ? lower * (1 - current.stop_loss_pct / 100)
      : null;

    const subtitle = (!state.result && !state.bt5mLatest)
      ? '单网格每次固定 1 手 · 获取标的或运行 5 分钟回测后自动填入数值'
      : (quote.name || current.code) + ' · ' + kSource + ' · 单网格每次 1 手';

    let expectedAnnualPct = null;
    let expectedTotalPct = null;
    let expectedMddPct = null;
    let returnLabel = '预计年化收益';
    if (btKind === 'plateau') {
      const bm = obj(obj(btLocked.blind).metrics);
      const lm = obj(btLocked.metrics);
      expectedAnnualPct = firstNum(bm, ['total_annual_pct', 'realized_annual_pct']) ?? firstNum(lm, ['total_annual_pct', 'realized_annual_pct']);
      expectedTotalPct = firstNum(bm, ['total_return_pct']) ?? firstNum(lm, ['total_return_pct']);
      expectedMddPct = firstNum(bm, ['max_drawdown_pct']) ?? firstNum(lm, ['max_drawdown_pct']);
      returnLabel = '盲测年化收益';
    } else if (btKind === 'optimize') {
      const om = obj(btData.oos_metrics);
      expectedAnnualPct = firstNum(om, ['total_annual_pct', 'realized_annual_pct']);
      expectedTotalPct = firstNum(om, ['total_return_pct']);
      expectedMddPct = firstNum(om, ['max_drawdown_pct']);
      returnLabel = '样本外年化收益';
    } else if (btKind === 'run') {
      const sm = obj(btData.summary);
      expectedAnnualPct = firstNum(sm, ['total_annual_pct', 'realized_annual_pct']);
      expectedTotalPct = firstNum(sm, ['total_return_pct']);
      expectedMddPct = firstNum(sm, ['max_drawdown_pct']);
      returnLabel = '回测年化收益';
    }
    const returnSub = isNum(expectedTotalPct)
      ? '区间总收益 ' + signedPct(expectedTotalPct, 2) + (isNum(expectedMddPct) ? ' · 最大回撤 ' + pct(Math.abs(expectedMddPct), 2) : '')
      : '运行 5 分钟回测或寻优后显示';

    const baseSub = isNum(baseGrids) && isNum(curPrice)
      ? '按最新价 ' + price(curPrice, 3) + ' 元 · 约 ' + int(baseGrids * 100) + ' 股'
      : '需先获取标的最新价';

    const kpis = [
      { label: '网格下限', value: isNum(lower) ? price(lower, 3) : MISSING, sub: boundTag },
      { label: '网格上限', value: isNum(upper) ? price(upper, 3) : MISSING, sub: stopPrice != null ? '止损线 ' + price(stopPrice, 3) : '未设止损' },
      { label: '价格中轴', value: isNum(midAxis) ? price(midAxis, 3) : MISSING, sub: isNum(median60) ? '60日中位 ' + price(median60, 3) : '' },
      { label: '参数 K（密度）', value: isNum(kVal) ? num(kVal, 2) : MISSING, sub: kSource },
      { label: '网格间距', value: isNum(gapPct) ? pct(gapPct, 2) : MISSING, sub: 'k × ATR%' },
      { label: '网格总格数', value: isNum(gridCount) ? int(gridCount) + ' 格' : MISSING, sub: '每次固定 100 股' },
      { label: '默认底仓格数', value: isNum(baseGrids) ? int(baseGrids) + ' 格' : MISSING, sub: baseSub },
      { label: '预计所需总资金', value: isNum(estCapital) ? money(estCapital) : MISSING, sub: isNum(lotCost) ? '单格 1 手 ≈ ' + money(lotCost) : '' },
      { label: returnLabel, value: isNum(expectedAnnualPct) ? signedPct(expectedAnnualPct, 2) : MISSING, sub: returnSub, tone: isNum(expectedAnnualPct) ? (expectedAnnualPct > 0 ? 'up' : expectedAnnualPct < 0 ? 'down' : '') : '' },
    ];

    summaryEl.innerHTML =
      '<header class="card-head"><div class="card-head-main">' +
      '  <h2 class="card-title">④ 网格方案总结看板</h2>' +
      '  <p class="card-sub">' + esc(subtitle) + '</p>' +
      '</div></header>' +
      '<div class="card-body">' + kpiGrid(kpis) + '</div>';
  }

  function renderStockInfo() {
    if (!stockInfoEl) return;
    if (state.resultError) {
      stockInfoEl.innerHTML = inlineNotice('获取标的信息失败：' + esc(state.resultError.message || String(state.resultError)), 'warn') +
        buildScreenerMetricsView(null, null, state.lastPayload || readForm());
      return;
    }
    const html = buildScreenerMetricsView(state.result, state.screenRow, state.lastPayload || readForm());
    stockInfoEl.innerHTML = state.resultLoading
      ? '<div class="grid-loading-bar muted">正在更新指标…</div>' + html
      : html;
  }

  async function fetchStockInfo(payload) {
    saveRecentCode(payload.code);
    renderRecentCodes();
    const seq = ++state.seq;
    state.lastPayload = payload;
    state.resultLoading = true;
    state.resultError = null;
    submitBtn.disabled = true;
    submitBtn.textContent = '获取中…';
    renderStockInfo();

    const asset = guessAsset(payload.code);
    const analyzeTask = api.gridAnalyze(payload, { signal: ctx.signal });
    const screenTask = api.screenerItems(
      { asset, q: payload.code, only_pass: false, page: 1, page_size: 10 },
      { signal: ctx.signal },
    ).catch(() => null);

    try {
      const [analyzeRes, screenRes] = await Promise.all([analyzeTask, screenTask]);
      if (seq !== state.seq) return;
      state.result = isObj(analyzeRes && analyzeRes.data) ? analyzeRes.data : {};
      const items = arr(screenRes && screenRes.data && screenRes.data.items);
      const plain = payload.code.replace(/^[a-z]+[.:]?/i, '');
      state.screenRow = items.find((it) => String(it.code || '').replace(/^[a-z]+[.:]?/i, '') === plain) || items[0] || null;
      state.resultError = null;
      const resolvedName = (state.result && state.result.quote && state.result.quote.name)
        || (state.screenRow && state.screenRow.name)
        || '';
      saveRecentCode(payload.code, resolvedName);
      renderRecentCodes();
      if (state.result.as_of) setGlobalDates({ market: state.result.as_of });
    } catch (error) {
      if (isAbortError(error) || seq !== state.seq) return;
      state.resultError = error;
    } finally {
      if (seq === state.seq) {
        state.resultLoading = false;
        submitBtn.disabled = false;
        submitBtn.textContent = '获取标的';
        renderStockInfo();
        renderSummaryBoard();
      }
    }
  }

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
      band_mode: current.band_mode,
      stop_loss_pct: current.stop_loss_pct,
    };
  }

  function syncCodeToBacktest() {
    if (!btWorkspace) return;
    const syncCode = (readForm().code || safeCode || '').trim();
    const btCodeInput = btWorkspace.querySelector('#bt-code');
    if (btCodeInput && syncCode && btCodeInput.value !== syncCode) {
      btCodeInput.value = syncCode;
      btCodeInput.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }

  if (btWorkspace) {
    state.btMounted = mountBacktest(btWorkspace, {
      ...ctx,
      embedded: true,
      getSharedParams,
      params: { ...(ctx && ctx.params ? ctx.params : {}), ...(safeCode ? { code: safeCode } : {}) },
    });
    btWorkspace.addEventListener('bt5m:result', (event) => {
      state.bt5mLatest = event && event.detail ? event.detail : null;
      renderSummaryBoard();
    });
  }

  form.addEventListener('input', renderSummaryBoard);
  form.addEventListener('change', renderSummaryBoard);
  renderStockInfo();
  renderSummaryBoard();

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const payload = readForm();
    const message = validate(payload);
    if (message) {
      toast(message, 'warn');
      return;
    }
    saveAccountProfile(guessAsset(payload.code), payload);
    markAccountConfigured();
    if (accountDetails) accountDetails.open = false;
    updateAccountBrief();
    syncCodeToBacktest();
    fetchStockInfo(payload);
  });

  if (codeInput) {
    codeInput.addEventListener('change', () => {
      applyAccountProfile(codeInput.value);
      updateAccountBrief();
      syncCodeToBacktest();
      renderRecentCodes();
      renderSummaryBoard();
    });
  }
  if (recentCodesEl) {
    recentCodesEl.addEventListener('click', (event) => {
      const btn = event.target && event.target.closest ? event.target.closest('[data-recent-code]') : null;
      if (!btn || !codeInput) return;
      const picked = btn.getAttribute('data-recent-code') || '';
      if (!picked) return;
      codeInput.value = picked;
      saveValue('g-code', picked, 'grid');
      applyAccountProfile(picked);
      updateAccountBrief();
      syncCodeToBacktest();
      const payload = readForm();
      const message = validate(payload);
      if (message) {
        toast(message, 'warn');
        return;
      }
      fetchStockInfo(payload);
    });
  }
  ['g-fee', 'g-min-fee', 'g-stamp-tax', 'g-transfer-fee'].forEach((id) => {
    const el = root.querySelector('#' + id);
    if (el) {
      el.addEventListener('change', () => {
        const current = readForm();
        saveAccountProfile(guessAsset(current.code), current);
        markAccountConfigured();
        updateAccountBrief();
      });
    }
  });

  if (autorunRequested) {
    if (!safeCode) {
      toast('链接缺少有效的 code 参数，请在表单里手动输入代码', 'warn');
    } else {
      const note = root.querySelector('#grid-autorun-note');
      if (note) {
        note.innerHTML = inlineNotice(
          '已从筛选页带入 <b>' + esc(safeCode) + '</b> 并自动获取标的基础信息。参数高原与 TPE 搜索请按需点击运行。',
          'info',
        );
      }
      const payload = readForm();
      const message = validate(payload);
      if (message) toast(message, 'warn');
      else {
        syncCodeToBacktest();
        fetchStockInfo(payload);
      }
    }
  }

  return {
    destroy() {
      routeMemory.destroy();
      if (state.btMounted && typeof state.btMounted.destroy === 'function') {
        state.btMounted.destroy();
        state.btMounted = null;
      }
    },
  };
}
